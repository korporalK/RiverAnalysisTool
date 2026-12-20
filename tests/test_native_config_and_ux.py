# -*- coding: utf-8 -*-
"""
Unit tests for native inline River Configuration parameters, YAML export/round-trip,
exclusion polygon vector loading, source-mode label normalization, and CLI UX.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from unittest import mock

import numpy as np
import pyproj
import pytest


@pytest.fixture(autouse=True)
def _restore_river_analysis_logger():
    """Prevent CLI `configure_logging()` calls from leaking `propagate=False` to other test modules."""
    logger = logging.getLogger("river_analysis")
    prev_propagate = logger.propagate
    prev_level = logger.level
    prev_handlers = list(logger.handlers)
    try:
        yield
    finally:
        for h in list(logger.handlers):
            if h not in prev_handlers:
                logger.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        logger.propagate = prev_propagate
        logger.setLevel(prev_level)
from click.testing import CliRunner
from osgeo import gdal, osr
from shapely.geometry import LineString, Polygon

import river_analysis
from river_analysis.cli import main as cli_main
from river_analysis.config import (
    RiverConfig,
    apply_river_config_overrides,
    load_river_config,
    save_river_config,
)
from river_analysis.extraction import (
    ExtractionResult,
    _build_ad_hoc_river_config,
    _load_neg_controls,
    extract_banklines,
    normalize_source_mode,
)
from river_analysis.io import write_vector


def _make_synthetic_guide_and_tile(tmp_path: Path):
    """Create a small synthetic river guide polyline and matching UTM water mask GeoTIFF."""
    guide_path = tmp_path / "guide.geojson"
    # ~6 km east-west channel near (83.0E, 25.5N) -> UTM 44N (EPSG:32644)
    guide_wgs = LineString([(83.00, 25.50), (83.06, 25.50)])
    write_vector(str(guide_path), [guide_wgs], [{"Name": "Synthetic_River"}], crs="EPSG:4326")

    tf = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True).transform
    x0, y0 = tf(83.00, 25.50)
    x1, y1 = tf(83.06, 25.50)

    res = 20.0
    pad_x = 400.0
    pad_y = 600.0
    xmin = min(x0, x1) - pad_x
    xmax = max(x0, x1) + pad_x
    ymin = min(y0, y1) - pad_y
    ymax = max(y0, y1) + pad_y
    cols = int(round((xmax - xmin) / res))
    rows = int(round((ymax - ymin) / res))

    water = np.zeros((rows, cols), dtype=np.uint8)
    # 200m wide river channel centered on y0
    cy = int(round((ymax - y0) / res))
    water[max(0, cy - 5) : min(rows, cy + 5), 5 : max(6, cols - 5)] = 1

    tiles_dir = tmp_path / "tiles"
    tiles_dir.mkdir(parents=True, exist_ok=True)
    tif_path = tiles_dir / "tile_01_nogee_masks.tif"

    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(tif_path), cols, rows, 1, gdal.GDT_Byte)
    ds.SetGeoTransform((xmin, res, 0.0, ymax, 0.0, -res))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32644)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetDescription("water")
    band.WriteArray(water)
    band.FlushCache()
    ds = None

    return str(guide_path), str(tiles_dir)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("nogee_stac", "nogee_stac"),
        ("cloud_stac", "nogee_stac"),
        ("stac", "nogee_stac"),
        ("Cloud STAC (Sentinel-2 & Landsat)", "nogee_stac"),
        ("Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)", "nogee_stac"),
        ("m2m_download", "m2m_download"),
        ("direct_download", "m2m_download"),
        ("Direct Download (Copernicus CDSE + USGS M2M)", "m2m_download"),
        ("local_tiles", "local_tiles"),
        ("local", "local_tiles"),
        ("Local Imagery Folder", "local_tiles"),
        ("Local Pre-Downloaded Imagery", "local_tiles"),
        ("Local Pre-Downloaded Imagery Folder", "local_tiles"),
    ],
)
def test_normalize_source_mode_labels_and_aliases(raw: str, expected: str):
    assert normalize_source_mode(raw) == expected


def test_normalize_source_mode_rejects_gee_and_unknown():
    with pytest.raises(ValueError, match="archived"):
        normalize_source_mode("gee")
    with pytest.raises(ValueError, match="archived"):
        normalize_source_mode("Google Earth Engine")
    with pytest.raises(ValueError, match="Unsupported source_mode"):
        normalize_source_mode("ftp_magic_mode")


def test_apply_overrides_and_yaml_round_trip(tmp_path: Path):
    guide_path = tmp_path / "guide.geojson"
    write_vector(
        str(guide_path),
        [LineString([(83.00, 25.50), (83.10, 25.50)])],
        [{"Name": "Test"}],
        crs="EPSG:4326",
    )
    base_cfg, _, _ = _build_ad_hoc_river_config(str(guide_path), buffer_km=8.0)
    assert base_cfg.year_defaults.season_start_mm_dd == "10-15"
    assert base_cfg.year_defaults.season_end_mm_dd == "11-30"
    assert base_cfg.year_defaults.max_cloud_cover_pct == 60.0
    assert base_cfg.year_defaults.adaptive_otsu_rails == [-0.08, 0.15]
    assert base_cfg.spatial_filters.min_channel_clearance_m == 30.0

    excl_path = str(tmp_path / "lakes.gpkg")
    updated = apply_river_config_overrides(
        base_cfg,
        season_start="01-15",
        season_end="03-31",
        max_cloud_cover_pct=35.0,
        otsu_rail_min=-0.12,
        otsu_rail_max=0.20,
        exclusion_polygons=excl_path,
        min_channel_clearance_m=45.0,
        geomorphic_regimes=[
            {"name": "Upper Gorge", "station_start_km": 0.0, "station_end_km": 4.0, "confinement_type": "confined", "corridor_half_width_m": 2500.0},
            {"name": "Lower Plain", "station_start_km": 4.0, "station_end_km": float("inf"), "confinement_type": "alluvial", "corridor_half_width_m": 6000.0},
        ],
    )

    assert updated.year_defaults.season_start_mm_dd == "01-15"
    assert updated.year_defaults.season_end_mm_dd == "03-31"
    assert updated.year_defaults.max_cloud_cover_pct == 35.0
    assert updated.year_defaults.adaptive_otsu_rails == [-0.12, 0.20]
    assert updated.spatial_filters.min_channel_clearance_m == 45.0
    assert updated.spatial_filters.negative_control_masks_geojson == excl_path
    assert len(updated.geomorphic_regimes) == 2
    assert updated.geomorphic_regimes[0].is_mountain_gorge is True
    assert updated.geomorphic_regimes[1].is_mountain_gorge is False

    out_yaml = tmp_path / "exported" / "river_config.yaml"
    saved = save_river_config(updated, str(out_yaml))
    assert os.path.isfile(saved)

    reloaded = load_river_config(saved)
    assert isinstance(reloaded, RiverConfig)
    assert reloaded.year_defaults.season_start_mm_dd == "01-15"
    assert reloaded.year_defaults.season_end_mm_dd == "03-31"
    assert reloaded.year_defaults.max_cloud_cover_pct == 35.0
    assert reloaded.year_defaults.adaptive_otsu_rails == [-0.12, 0.20]
    assert reloaded.spatial_filters.min_channel_clearance_m == 45.0
    assert reloaded.spatial_filters.negative_control_masks_geojson == excl_path
    assert len(reloaded.geomorphic_regimes) == 2
    assert np.isinf(reloaded.geomorphic_regimes[-1].station_end_km)


def test_apply_overrides_validation_errors(tmp_path: Path):
    guide_path = tmp_path / "guide.geojson"
    write_vector(
        str(guide_path),
        [LineString([(83.00, 25.50), (83.05, 25.50)])],
        [{"Name": "Test"}],
        crs="EPSG:4326",
    )
    base_cfg, _, _ = _build_ad_hoc_river_config(str(guide_path))

    with pytest.raises(ValueError, match="MM-DD"):
        apply_river_config_overrides(base_cfg, season_start="2024-10-15")
    with pytest.raises(ValueError, match="max_cloud_cover_pct"):
        apply_river_config_overrides(base_cfg, max_cloud_cover_pct=120.0)
    with pytest.raises(ValueError, match="otsu_rail_min"):
        apply_river_config_overrides(base_cfg, otsu_rail_min=0.25, otsu_rail_max=0.10)
    with pytest.raises(ValueError, match="min_channel_clearance_m"):
        apply_river_config_overrides(base_cfg, min_channel_clearance_m=-5.0)


def test_load_neg_controls_supports_gpkg_and_geojson(tmp_path: Path):
    guide_path = tmp_path / "guide.geojson"
    write_vector(
        str(guide_path),
        [LineString([(83.00, 25.50), (83.05, 25.50)])],
        [{"Name": "Test"}],
        crs="EPSG:4326",
    )
    base_cfg, _, _ = _build_ad_hoc_river_config(str(guide_path))
    tf = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True).transform

    # 1. GeoPackage layer path (container/layer syntax)
    gpkg_path = tmp_path / "exclusions.gpkg"
    lake = Polygon([(83.01, 25.51), (83.02, 25.51), (83.02, 25.52), (83.01, 25.52)])
    write_vector(str(gpkg_path), [lake], [{"name": "Oxbow_1"}], crs="EPSG:4326", layer="lakes")

    cfg_gpkg = apply_river_config_overrides(base_cfg, exclusion_polygons=f"{gpkg_path}/lakes")
    ncs, excl_u = _load_neg_controls(cfg_gpkg, tf)
    assert len(ncs) == 1
    assert ncs[0]["name"] == "Oxbow_1"
    assert excl_u is not None and not excl_u.is_empty

    # 2. GeoJSON with exclude_water=False feature skipped
    gj_path = tmp_path / "exclusions.geojson"
    gj_payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "SkipMe", "exclude_water": False},
                "geometry": lake.__geo_interface__,
            },
            {
                "type": "Feature",
                "properties": {"name": "MaskMe", "exclude_water": True},
                "geometry": lake.__geo_interface__,
            },
        ],
    }
    gj_path.write_text(json.dumps(gj_payload), encoding="utf-8")
    cfg_gj = apply_river_config_overrides(base_cfg, exclusion_polygons=str(gj_path))
    ncs_gj, _ = _load_neg_controls(cfg_gj, tf)
    assert [nc["name"] for nc in ncs_gj] == ["MaskMe"]


def test_extract_banklines_inline_config_and_export_yaml(tmp_path: Path):
    guide_path, tiles_dir = _make_synthetic_guide_and_tile(tmp_path)
    out_gpkg = tmp_path / "out.gpkg"
    export_yaml = tmp_path / "saved_config.yaml"

    res = extract_banklines(
        guide_polyline=guide_path,
        source_mode="Local Pre-Downloaded Imagery",
        start_year=2023,
        end_year=2023,
        buffer_km=2.0,
        min_area_ha=0.5,
        out_path=str(out_gpkg),
        tiles_dir=tiles_dir,
        write_intermediate_layers=False,
        season_start="02-01",
        season_end="04-15",
        max_cloud_cover_pct=25.0,
        otsu_rail_min=-0.10,
        otsu_rail_max=0.18,
        min_channel_clearance_m=20.0,
        export_config_yaml=str(export_yaml),
    )

    assert res.source_mode == "local_tiles"
    assert res.years == [2023]
    assert os.path.isfile(str(out_gpkg))
    assert os.path.isfile(str(export_yaml))
    assert res.metadata["season_start"] == "02-01"
    assert res.metadata["season_end"] == "04-15"
    assert res.metadata["max_cloud_cover_pct"] == 25.0
    assert res.metadata["adaptive_otsu_rails"] == [-0.10, 0.18]
    assert res.metadata["min_channel_clearance_m"] == 20.0
    assert res.metadata["exported_config_yaml"] == os.path.abspath(str(export_yaml))

    # Reload exported YAML and override one field inline to confirm override precedence
    out_gpkg_2 = tmp_path / "out_override.gpkg"
    res2 = extract_banklines(
        river_config=str(export_yaml),
        source_mode="local_tiles",
        start_year=2023,
        end_year=2023,
        min_area_ha=0.5,
        out_path=str(out_gpkg_2),
        tiles_dir=tiles_dir,
        write_intermediate_layers=False,
        max_cloud_cover_pct=50.0,
    )
    assert res2.metadata["season_start"] == "02-01"
    assert res2.metadata["max_cloud_cover_pct"] == 50.0


def test_cli_help_clean_and_exposes_native_config_flags():
    runner = CliRunner()
    commands = [
        [],
        ["extract"],
        ["change"],
        ["custom-period"],
        ["morphometrics"],
        ["dynamics"],
        ["forecast"],
        ["summarize"],
        ["doctor"],
        ["check-credentials"],
    ]
    for cmd in commands:
        result = runner.invoke(cli_main, [*cmd, "--help"])
        assert result.exit_code == 0, f"{cmd} --help failed: {result.output}"
        assert not re.search(r"\bArticle\s+[123]\b", result.output, re.IGNORECASE), (
            f"Found internal Article reference in {' '.join(cmd)} --help"
        )

    extract_help = runner.invoke(cli_main, ["extract", "--help"]).output
    for flag in (
        "--season-start",
        "--season-end",
        "--max-cloud-cover-pct",
        "--otsu-rail-min",
        "--otsu-rail-max",
        "--exclusion-polygons",
        "--min-channel-clearance-m",
        "--export-config-yaml",
    ):
        assert flag in extract_help, f"Missing CLI flag {flag} in extract --help"


def test_cli_extract_accepts_gui_mode_label_and_forwards_inline_config(tmp_path: Path):
    runner = CliRunner()
    fake_result = ExtractionResult(
        river_id="custom_river",
        years=[2023],
        source_mode="local_tiles",
        output_path=str(tmp_path / "out.gpkg"),
        left_bank_layer="Annual_Left_Banks",
        right_bank_layer="Annual_Right_Banks",
        centerline_layer="Annual_Centerlines",
        polygon_layer="Annual_River_Polygons",
        qa_reports={},
        metadata={"exported_config_yaml": str(tmp_path / "cfg.yaml")},
    )
    with mock.patch("river_analysis.cli.extract_banklines", return_value=fake_result) as m_extract:
        res = runner.invoke(
            cli_main,
            [
                "extract",
                "--guide",
                "guide.geojson",
                "--source-mode",
                "Cloud STAC (Sentinel-2 & Landsat)",
                "--start-year",
                "2023",
                "--out",
                str(tmp_path / "out.gpkg"),
                "--season-start",
                "11-01",
                "--season-end",
                "12-15",
                "--max-cloud-cover-pct",
                "45",
                "--otsu-rail-min",
                "-0.05",
                "--otsu-rail-max",
                "0.12",
                "--exclusion-polygons",
                "lakes.gpkg/lakes",
                "--min-channel-clearance-m",
                "25",
                "--export-config-yaml",
                str(tmp_path / "cfg.yaml"),
            ],
        )
        assert res.exit_code == 0, res.output
        kwargs = m_extract.call_args.kwargs
        assert kwargs["source_mode"] == "nogee_stac"
        assert kwargs["season_start"] == "11-01"
        assert kwargs["season_end"] == "12-15"
        assert kwargs["max_cloud_cover_pct"] == 45.0
        assert kwargs["otsu_rail_min"] == -0.05
        assert kwargs["otsu_rail_max"] == 0.12
        assert kwargs["exclusion_polygons"] == "lakes.gpkg/lakes"
        assert kwargs["min_channel_clearance_m"] == 25.0
        assert kwargs["export_config_yaml"] == str(tmp_path / "cfg.yaml")
        parsed = json.loads(res.output)
        assert parsed["exported_config_yaml"] == str(tmp_path / "cfg.yaml")


def test_cli_validation_errors():
    runner = CliRunner()
    res_mode = runner.invoke(
        cli_main,
        ["extract", "--source-mode", "gee", "--out", "out.gpkg"],
    )
    assert res_mode.exit_code == 2
    assert "archived" in res_mode.output.lower()

    res_res = runner.invoke(
        cli_main,
        ["extract", "--resolution-m", "bad_value", "--out", "out.gpkg"],
    )
    assert res_res.exit_code == 2

    res_per = runner.invoke(
        cli_main,
        [
            "custom-period",
            "--transects",
            "t.gpkg",
            "--intersects",
            "i.gpkg",
            "--baseline",
            "b.gpkg",
            "--period",
            "2013-2022",
        ],
    )
    assert res_per.exit_code == 2


def test_top_level_exports():
    for symbol in (
        "RiverConfig",
        "GeomorphicRegimeConfig",
        "load_river_config",
        "save_river_config",
        "apply_river_config_overrides",
        "normalize_source_mode",
    ):
        assert hasattr(river_analysis, symbol), f"Missing top-level export: {symbol}"


def test_pipeline_run_post_extraction_suite_in_memory_handoff(tmp_path: Path):
    import pandas as pd
    from river_analysis.change import BankChangeResult
    from river_analysis.io import VectorLayer
    from river_analysis.pipeline import RiverPipeline

    pipe = RiverPipeline(workspace_dir=str(tmp_path / "suite"), output_format="gpkg")
    t1 = VectorLayer(geometries=[], records=[{"TransectID": 1}], crs=pyproj.CRS.from_epsg(32644), layer_name="river_change_statistics")
    t2 = VectorLayer(geometries=[], records=[{"TransectID": 1, "step": 2}], crs=t1.crs, layer_name="river_change_statistics")
    t3 = VectorLayer(geometries=[], records=[{"TransectID": 1, "step": 3}], crs=t1.crs, layer_name="river_change_statistics")
    t4 = VectorLayer(geometries=[], records=[{"TransectID": 1, "step": 4}], crs=t1.crs, layer_name="river_change_statistics")
    iv = VectorLayer(geometries=[], records=[{"TransectID": 1}], crs=t1.crs, layer_name="intersects")
    bv = VectorLayer(geometries=[], records=[{"id": 1}], crs=t1.crs, layer_name="baseline")

    fake_change = BankChangeResult(
        transects_path=str(tmp_path / "suite" / "river_analysis.gpkg" / "river_change_statistics"),
        baseline_path=str(tmp_path / "suite" / "river_analysis.gpkg" / "baseline"),
        intersects_path=str(tmp_path / "suite" / "river_analysis.gpkg" / "intersects"),
        n_transects=1,
        years=[2020, 2022],
        crs_epsg=32644,
        morphometry={},
        transects_vl=t1,
        intersects_vl=iv,
        baseline_vl=bv,
    )
    fake_morph = {"transects_vl": t3, "crs": t3.crs, "records_df": pd.DataFrame(t3.records)}
    fake_fc = mock.MagicMock(benchmark_df=pd.DataFrame(), out_diagnostics_json=None)

    with (
        mock.patch("river_analysis.pipeline.analyze_bank_change", return_value=fake_change),
        mock.patch("river_analysis.pipeline.calculate_custom_period_change", return_value={"transects_vl": t2}) as m_custom,
        mock.patch("river_analysis.pipeline.compute_morphometrics", return_value=fake_morph) as m_morph,
        mock.patch("river_analysis.pipeline.classify_channel_dynamics", return_value={"transects_vl": t4}) as m_dyn,
        mock.patch("river_analysis.pipeline.forecast_migration", return_value=fake_fc) as m_fc,
        mock.patch("river_analysis.pipeline.generate_summary_statistics", return_value={"t1": pd.DataFrame()}) as m_stats,
        mock.patch("river_analysis.pipeline.generate_insight_plots", return_value={"f1": "a.png"}) as m_plots,
        mock.patch("river_analysis.io.read_vector", side_effect=AssertionError("unexpected disk read_vector")),
    ):
        pipe.run_post_extraction_suite(
            left_bank="left.gpkg",
            right_bank="right.gpkg",
            out_csv_dir=str(tmp_path / "tables"),
            out_figures_dir=str(tmp_path / "figures"),
        )

    assert m_custom.call_args.kwargs["write_output"] is False
    assert m_custom.call_args.kwargs["_transects_vl"] is t1
    assert m_custom.call_args.kwargs["_intersects_vl"] is iv
    assert m_custom.call_args.kwargs["_baseline_vl"] is bv

    assert m_morph.call_args.kwargs["write_output"] is False
    assert m_morph.call_args.kwargs["_transects_vl"] is t2
    assert m_morph.call_args.kwargs["_intersects_vl"] is iv

    assert m_dyn.call_args.kwargs["write_output"] is True
    assert m_dyn.call_args.kwargs["_transects_vl"] is t3
    assert m_dyn.call_args.kwargs["_intersects_vl"] is iv

    assert m_fc.call_args.kwargs["morph_res"] is fake_morph
    assert isinstance(m_fc.call_args.kwargs["causal_cache"], dict)

    df_stats = m_stats.call_args.kwargs["transects_df"]
    df_plots = m_plots.call_args.kwargs["transects_df"]
    assert df_stats is df_plots
    assert df_stats["step"].iloc[0] == 4


def test_cli_summarize_reads_transects_once(tmp_path: Path):
    import pandas as pd

    df_expected = pd.DataFrame([{"TransectID": 1, "EPR_L_m_yr": 2.5}])
    fake_vl = mock.MagicMock()
    fake_vl.to_dataframe.return_value = df_expected

    runner = CliRunner()
    with (
        mock.patch("river_analysis.cli.read_vector", return_value=fake_vl) as m_read,
        mock.patch("river_analysis.cli.generate_summary_statistics", return_value={"t1": df_expected}) as m_stats,
        mock.patch("river_analysis.cli.generate_insight_plots", return_value={"f1": "a.png"}) as m_plots,
    ):
        res = runner.invoke(
            cli_main,
            [
                "summarize",
                "--transects",
                "dummy.gpkg",
                "--out-csv-dir",
                str(tmp_path / "tables"),
                "--out-figures-dir",
                str(tmp_path / "figures"),
            ],
        )

    assert res.exit_code == 0, res.output
    assert m_read.call_count == 1
    assert m_stats.call_args.kwargs["transects_df"] is df_expected
    assert m_plots.call_args.kwargs["transects_df"] is df_expected
