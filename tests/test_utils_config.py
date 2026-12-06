# -*- coding: utf-8 -*-
"""
Unit tests for scripts/utils_config.py, river YAML/GeoJSON configs,
scripts/generate_gee_script.py, and scripts/gee_river_exporter.py chunking.
"""

from __future__ import annotations

import copy
import json
import os
import sys

import numpy as np
import pytest
import yaml
from osgeo import gdal, osr

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.RiverBodyExtractor import REACH_TABLE
from experiments.legacy.gee_comparison.generate_gee_script import generate_gee_script, render_gee_javascript
from experiments.legacy.gee_comparison.gee_river_exporter import (
    CANONICAL_MASK_BANDS,
    main as exporter_cli_main,
    merge_geotiff_chunks,
    plan_utm_subtile_chunks,
)
from scripts.arcpy_engines.utils_corridor import generate_corridor_tiles
from scripts.arcpy_engines.utils_config import (
    RiverConfig,
    load_river_config,
    validate_river_config_dict,
)


def _write_synthetic_utm_chunk(
    path: str,
    xmin: float,
    ymax: float,
    scale_m: float,
    width: int,
    height: int,
    epsg: int,
    fill_val: int,
) -> None:
    gdal.UseExceptions()
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(path, width, height, 10, gdal.GDT_Int16)
    ds.SetGeoTransform((xmin, scale_m, 0.0, ymax, 0.0, -scale_m))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    for b_idx, b_name in enumerate(CANONICAL_MASK_BANDS, start=1):
        band = ds.GetRasterBand(b_idx)
        band.SetDescription(b_name)
        arr = np.full((height, width), fill_val + b_idx, dtype=np.int16)
        band.WriteArray(arr)
    ds.FlushCache()
    ds = None


def test_load_ganga_config_exact_reach_table_parity():
    """Verify Ganga config.yaml matches RiverBodyExtractor.REACH_TABLE field-for-field."""
    cfg = load_river_config("ganga", repo_root=REPO_ROOT)
    assert isinstance(cfg, RiverConfig)
    assert cfg.river.id == "ganga"
    assert cfg.datum.reference_ground_length_km == pytest.approx(1770.80)
    assert cfg.datum.coordinate_systems.utm_zones == [32644, 32645]
    assert len(cfg.geomorphic_regimes) == len(REACH_TABLE) == 6

    for idx, (regime, ref) in enumerate(zip(cfg.geomorphic_regimes, REACH_TABLE)):
        assert regime.station_start_m == pytest.approx(ref.station_start_m)
        if idx < len(REACH_TABLE) - 1:
            assert regime.station_end_m == pytest.approx(ref.station_end_m)
        else:
            assert regime.station_end_km == pytest.approx(2200.0)
        assert regime.corridor_half_width_m == pytest.approx(ref.corridor_half_width_m)
        assert regime.max_braid_proximity_m == pytest.approx(ref.max_braid_proximity_m)
        assert regime.max_braid_gap_m == pytest.approx(ref.max_braid_gap_m)
        assert regime.max_braid_dist_from_guide_m == pytest.approx(ref.max_braid_dist_from_guide_m)
        assert regime.macro_loop_departure_ceiling_m == pytest.approx(ref.macro_loop_departure_ceiling_m)
        assert regime.closing_longitudinal_m == pytest.approx(ref.closing_longitudinal_m)
        assert regime.closing_lateral_m == pytest.approx(ref.closing_lateral_m)
        assert regime.bridge_width_m == pytest.approx(ref.bridge_width_m)
        assert regime.step2_max_prox_m == pytest.approx(ref.step2_max_prox_m)

    # Check get_regime_at_station parity across boundaries and beyond 2200 km
    assert cfg.get_regime_at_station(0.0).name == REACH_TABLE[0].name
    assert cfg.get_regime_at_station(449_999.0).name == REACH_TABLE[0].name
    assert cfg.get_regime_at_station(450_000.0).name == REACH_TABLE[1].name
    assert cfg.get_regime_at_station(1_550_000.0).name == REACH_TABLE[2].name
    assert cfg.get_regime_at_station(1_700_000.0).name == REACH_TABLE[3].name
    assert cfg.get_regime_at_station(1_800_000.0).name == REACH_TABLE[4].name
    assert cfg.get_regime_at_station(2_000_000.0).name == REACH_TABLE[5].name
    assert cfg.get_regime_at_station(2_500_000.0).name == REACH_TABLE[5].name

    assert os.path.exists(cfg.resolve_path(cfg.datum.centerline_geojson))
    assert os.path.exists(cfg.resolve_path(cfg.datum.stations_500m_geojson))
    assert os.path.exists(cfg.resolve_path(cfg.spatial_filters.negative_control_masks_geojson))


def test_load_brahmaputra_config_and_negative_controls():
    """Verify Brahmaputra-Jamuna config.yaml and Majuli negative control GeoJSON."""
    explicit_path = os.path.join(REPO_ROOT, "rivers", "brahmaputra_jamuna", "config.yaml")
    cfg = load_river_config(explicit_path, repo_root=REPO_ROOT)

    assert cfg.river.id == "brahmaputra_jamuna"
    assert cfg.river.expected_flow_direction_deg == pytest.approx(225.0)
    assert cfg.datum.coordinate_systems.utm_zones == [32645, 32646, 32647]
    assert len(cfg.geomorphic_regimes) == 5

    majuli_regime = cfg.get_regime_at_station(250_000.0)
    assert "Majuli" in majuli_regime.name
    assert majuli_regime.corridor_half_width_m == pytest.approx(22_000.0)
    assert majuli_regime.max_island_area_m2 == pytest.approx(50_000_000.0)
    assert majuli_regime.max_braid_gap_m == pytest.approx(15_000.0)

    assert cfg.spatial_filters.max_transect_channel_width_m == pytest.approx(25_000.0)
    assert cfg.year_defaults.season_start_mm_dd == "12-01"
    assert cfg.year_defaults.season_end_mm_dd == "02-15"
    assert cfg.year_defaults.adaptive_otsu_rails == [-0.20, 0.25]

    neg_path = cfg.resolve_path(cfg.spatial_filters.negative_control_masks_geojson)
    assert os.path.exists(neg_path)
    with open(neg_path, "r", encoding="utf-8") as f:
        neg_gj = json.load(f)
    assert neg_gj["type"] == "FeatureCollection"
    assert neg_gj["metadata"]["reference_window_wgs84_bbox"] == [94.0, 26.8, 94.5, 27.2]


def test_config_validation_rejects_invalid_schemas():
    """Ensure validator fails loudly on missing fields, bad UTM zones, gaps, and bad bounds."""
    with open(os.path.join(REPO_ROOT, "rivers", "ganga", "config.yaml"), "r", encoding="utf-8") as f:
        base_dict = yaml.safe_load(f)

    # 1. Missing top-level section
    d = copy.deepcopy(base_dict)
    del d["spatial_filters"]
    with pytest.raises(ValueError, match="spatial_filters"):
        validate_river_config_dict(d)

    # 2. Invalid UTM EPSG
    d = copy.deepcopy(base_dict)
    d["datum"]["coordinate_systems"]["utm_zones"] = [4326]
    with pytest.raises(ValueError, match="UTM EPSG"):
        validate_river_config_dict(d)

    # 3. Non-contiguous station bounds (gap between regime 0 and 1)
    d = copy.deepcopy(base_dict)
    d["geomorphic_regimes"][1]["station_start_km"] = 460.0
    with pytest.raises(ValueError, match="contiguous"):
        validate_river_config_dict(d)

    # 4. Non-positive required distance fields
    for bad_field in (
        "max_braid_proximity_m",
        "max_braid_dist_from_guide_m",
        "macro_loop_departure_ceiling_m",
        "step2_max_prox_m",
    ):
        d = copy.deepcopy(base_dict)
        d["geomorphic_regimes"][0][bad_field] = 0.0
        with pytest.raises(ValueError, match=bad_field):
            validate_river_config_dict(d)

    # 5. Boolean masquerading as int/float
    d = copy.deepcopy(base_dict)
    d["geomorphic_regimes"][0]["max_braid_proximity_m"] = True
    with pytest.raises(ValueError, match="number"):
        validate_river_config_dict(d)

    # 6. Invalid MM-DD window and Otsu rails
    d = copy.deepcopy(base_dict)
    d["year_defaults"]["season_start_mm_dd"] = "15-40"
    with pytest.raises(ValueError, match="season_start_mm_dd"):
        validate_river_config_dict(d)

    d = copy.deepcopy(base_dict)
    d["year_defaults"]["adaptive_otsu_rails"] = [0.20, -0.10]
    with pytest.raises(ValueError, match="adaptive_otsu_rails"):
        validate_river_config_dict(d)

    # 7. Support .inf on final regime while rejecting .inf on non-terminal regime
    d = copy.deepcopy(base_dict)
    d["geomorphic_regimes"][-1]["station_end_km"] = ".inf"
    cfg_inf = validate_river_config_dict(d)
    assert np.isinf(cfg_inf.geomorphic_regimes[-1].station_end_km)

    d = copy.deepcopy(base_dict)
    d["geomorphic_regimes"][0]["station_end_km"] = ".inf"
    with pytest.raises(ValueError, match="Non-terminal"):
        validate_river_config_dict(d)

    # 8. Missing file
    with pytest.raises(FileNotFoundError):
        load_river_config("nonexistent_river_xyz", repo_root=REPO_ROOT)


def test_ganga_centerline_and_500m_stations_geojson():
    """Verify exported Ganga centerline and 500m stations GeoJSON integrity."""
    cl_path = os.path.join(REPO_ROOT, "rivers", "ganga", "centerline", "ganga_centerline_wgs84.geojson")
    stn_path = os.path.join(REPO_ROOT, "rivers", "ganga", "centerline", "ganga_stations_500m.geojson")

    with open(cl_path, "r", encoding="utf-8") as f:
        cl = json.load(f)
    coords = cl["features"][0]["geometry"]["coordinates"]
    assert len(coords) == 1374
    assert 78.5 < coords[0][0] < 78.7 and 30.1 < coords[0][1] < 30.2
    assert 88.0 < coords[-1][0] < 88.1 and 24.6 < coords[-1][1] < 24.7

    with open(stn_path, "r", encoding="utf-8") as f:
        stn = json.load(f)
    feats = stn["features"]
    assert len(feats) > 3500
    assert feats[0]["properties"]["station_m"] == 0.0
    assert feats[1]["properties"]["station_m"] == 500.0
    assert feats[0]["properties"]["utm_epsg"] == 32644
    assert feats[-1]["properties"]["utm_epsg"] == 32645


def test_generate_gee_script_and_exporter_subtile_chunking(tmp_path):
    """Verify Option A JS generation and Option B 2048x2048 (128 px overlap) sub-tile chunking & merge."""
    # Option A JS generation for Ganga into tmp_path
    js_out = str(tmp_path / "RiverInputExport_ganga.js")
    written = generate_gee_script(
        "ganga", years=[2020, 2022], tile_length_km=120.0, overlap_km=10.0, out_path=js_out, repo_root=REPO_ROOT
    )
    assert written == js_out
    with open(js_out, "r", encoding="utf-8") as f:
        js_txt = f.read()
    assert "crs: 'EPSG:32644'" in js_txt
    assert "crs: 'EPSG:32645'" in js_txt
    assert "crsFor(" not in js_txt
    assert "var years = [2020, 2022];" in js_txt
    assert "var railMNDWI = [-0.08, 0.15];" in js_txt

    # Option A JS rendering for Brahmaputra proof windows
    brahma_cfg = load_river_config("brahmaputra_jamuna", repo_root=REPO_ROOT)
    brahma_reaches = [
        {"label": w.label, "bbox": [w.lon_min, w.lat_min, w.lon_max, w.lat_max]}
        for w in brahma_cfg.verification_proof_windows
    ]
    brahma_js = render_gee_javascript(brahma_cfg, brahma_reaches, years=[2022, 2024])
    assert "crs: 'EPSG:32646'" in brahma_js
    assert "crs: 'EPSG:32645'" in brahma_js
    assert "var railMNDWI = [-0.2, 0.25];" in brahma_js

    # Option B sub-tile chunk planner on wide Majuli reach (> 2048 px at 10 m)
    chunks = plan_utm_subtile_chunks(
        bbox_wgs84=[94.00, 26.80, 94.50, 27.20],
        export_crs="EPSG:32646",
        scale_m=10.0,
        max_chunk_px=2048,
        overlap_px=128,
    )
    assert len(chunks) > 4
    for ch in chunks:
        assert ch["width_px"] <= 2048
        assert ch["height_px"] <= 2048
        assert ch["utm_bounds"][0] % 10.0 == 0.0
        assert ch["utm_bounds"][1] % 10.0 == 0.0

    # Verify exact 128-px interior overlap along row 0 col 0 -> col 1
    r0_c0 = next(c for c in chunks if c["row"] == 0 and c["col"] == 0)
    r0_c1 = next(c for c in chunks if c["row"] == 0 and c["col"] == 1)
    assert r0_c0["px_bounds"][2] - r0_c1["px_bounds"][0] == 128

    # Synthetic GDAL merge across two 128-px overlapping chunks
    scale_m = 10.0
    epsg = 32646
    xmin, ymax = 600000.0, 3000000.0
    c0_path = str(tmp_path / "chunk_0.tif")
    c1_path = str(tmp_path / "chunk_1.tif")
    _write_synthetic_utm_chunk(c0_path, xmin, ymax, scale_m, 256, 128, epsg, fill_val=100)
    # Chunk 1 starts at x = xmin + (256 - 128) * 10 = xmin + 1280 (exact 128 px overlap)
    _write_synthetic_utm_chunk(c1_path, xmin + 1280.0, ymax, scale_m, 256, 128, epsg, fill_val=100)

    merged_path = str(tmp_path / "merged_reach.tif")
    target_bounds = (xmin, ymax - 1280.0, xmin + 3840.0, ymax)
    merge_geotiff_chunks(
        chunk_paths=[c0_path, c1_path],
        out_path=merged_path,
        target_crs=f"EPSG:{epsg}",
        target_bounds_utm=target_bounds,
        scale_m=scale_m,
        band_names=CANONICAL_MASK_BANDS,
    )
    ds = gdal.Open(merged_path, gdal.GA_ReadOnly)
    assert ds is not None
    assert ds.RasterXSize == 384
    assert ds.RasterYSize == 128
    assert ds.RasterCount == 10
    assert ds.GetRasterBand(4).GetDescription() == "water"
    arr_b1 = ds.GetRasterBand(1).ReadAsArray()
    assert int(arr_b1[0, 0]) == 101
    assert int(arr_b1[0, 200]) == 101
    assert int(arr_b1[0, 383]) == 101
    ds = None

    # Option B dry-run CLI check on Ganga config
    rc = exporter_cli_main(
        ["--config", "rivers/ganga/config.yaml", "--years", "2020", "2022", "--download-local", "--dry-run"]
    )
    assert rc == 0
