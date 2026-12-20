# -*- coding: utf-8 -*-
"""
Unit tests for global `exclude_months` filtering, STAC/M2M/CDSE segmentation,
tile cache invalidation, `local_tiles` warnings, CLI forwarding, and dynamic
epoch `survey_date_str` computation.
"""

from __future__ import annotations

import copy
import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import yaml
from click.testing import CliRunner
from osgeo import gdal, osr
from shapely.geometry import LineString

from river_analysis._stac_ingest import (
    _search_s2_stac,
    _tile_cache_matches,
    run_nogee_stac_tile,
    split_date_window_excluding_months,
)
from river_analysis.cli import main as cli_main
from river_analysis.config import (
    apply_river_config_overrides,
    load_river_config,
    months_in_season_window,
    normalize_exclude_months,
    river_config_to_dict,
    save_river_config,
    validate_river_config_dict,
)
from river_analysis.extraction import (
    CopernicusCDSEClient,
    ExtractionResult,
    USGSM2MClient,
    _collect_selected_dates_from_tiles_dir,
    _compute_epoch_survey_date_str,
    extract_banklines,
)
from river_analysis.io import parse_date_value

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_base_cfg_dict() -> Dict[str, Any]:
    raw_path = REPO_ROOT / "rivers" / "ganga" / "config.yaml"
    return yaml.safe_load(raw_path.read_text(encoding="utf-8"))


def _make_fake_s2_feature(dt_iso: str, tile: str = "T44RPR", cloud: float = 5.0) -> Dict[str, Any]:
    assets = {
        b: {"href": f"https://example.com/{tile}/{dt_iso}/{b}.tif"}
        for b in ("blue", "green", "red", "nir", "swir16", "scl")
    }
    return {
        "id": f"S2_{tile}_{dt_iso}",
        "properties": {"datetime": f"{dt_iso}T05:00:00Z", "grid:code": tile, "eo:cloud_cover": cloud},
        "assets": assets,
    }


def _make_fake_ls_feature(dt_iso: str, wrs: str = "144_042", cloud: float = 5.0) -> Dict[str, Any]:
    p, r = wrs.split("_")
    assets = {
        k: {"href": f"https://example.com/{wrs}/{dt_iso}/{k}.tif"}
        for k in ("blue", "green", "red", "nir08", "swir16", "qa_pixel")
    }
    return {
        "id": f"LS_{wrs}_{dt_iso}",
        "properties": {
            "datetime": f"{dt_iso}T04:30:00Z",
            "platform": "landsat-8",
            "landsat:wrs_path": p,
            "landsat:wrs_row": r,
            "eo:cloud_cover": cloud,
        },
        "assets": assets,
    }


def _write_tiny_mask_tif(path: Path, epsg: int = 32644) -> None:
    gdal.UseExceptions()
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(path), 8, 8, 2, gdal.GDT_Byte)
    ds.SetGeoTransform((500000.0, 10.0, 0.0, 2800000.0, 0.0, -10.0))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.zeros((8, 8), dtype=np.uint8))
    ds.GetRasterBand(2).WriteArray(np.ones((8, 8), dtype=np.uint8))
    ds.FlushCache()
    ds = None


def test_normalize_exclude_months_valid_and_invalid():
    assert normalize_exclude_months(None) == []
    assert normalize_exclude_months("") == []
    assert normalize_exclude_months("   ") == []
    assert normalize_exclude_months([]) == []
    assert normalize_exclude_months([9, 6, 8, 7, 6]) == [6, 7, 8, 9]
    assert normalize_exclude_months((12, 1, 2, 1)) == [1, 2, 12]
    assert normalize_exclude_months("9, 6, 8, 7, 6") == [6, 7, 8, 9]
    assert normalize_exclude_months("Jun, JULY, sep, august") == [6, 7, 8, 9]
    assert normalize_exclude_months(["Mar", "4", 5, "october"]) == [3, 4, 5, 10]

    for bad in (
        [0],
        [13],
        [-1],
        [True],
        [False],
        "6,,7",
        "0",
        "13",
        "foo",
        True,
        6,
        3.5,
        b"6,7",
        [6.5],
        {6, 7},
    ):
        with pytest.raises(ValueError):
            normalize_exclude_months(bad)


def test_months_in_season_window():
    assert months_in_season_window("10-15", "11-30") == [10, 11]
    assert months_in_season_window("01-01", "12-31") == list(range(1, 13))
    assert months_in_season_window("06-01", "08-31") == [6, 7, 8]
    assert months_in_season_window("12-01", "02-15") == [12, 1, 2]
    assert months_in_season_window("11-01", "02-28") == [11, 12, 1, 2]
    # Full-year wrap across same month with end day < start day
    assert months_in_season_window("03-15", "03-14") == list(range(1, 13))


def test_empty_effective_window_rejected_and_outside_noop():
    raw = _load_base_cfg_dict()
    raw["year_defaults"]["season_start_mm_dd"] = "06-01"
    raw["year_defaults"]["season_end_mm_dd"] = "08-31"
    raw["year_defaults"]["exclude_months"] = [6, 7, 8]
    with pytest.raises(ValueError, match="excludes the entire season window"):
        validate_river_config_dict(raw)

    # Excluding months outside the window is a valid no-op
    raw["year_defaults"]["exclude_months"] = [1, 2, 12]
    cfg = validate_river_config_dict(raw)
    assert cfg.year_defaults.exclude_months == [1, 2, 12]

    # Same check applies in apply_river_config_overrides
    with pytest.raises(ValueError, match="excludes the entire season window"):
        apply_river_config_overrides(cfg, season_start="01-01", season_end="02-28", exclude_months=[1, 2])


def test_yaml_round_trip_exclude_months(tmp_path: Path):
    # Omitted -> defaults to []
    raw_omitted = _load_base_cfg_dict()
    raw_omitted["year_defaults"].pop("exclude_months", None)
    cfg_omitted = validate_river_config_dict(raw_omitted)
    assert cfg_omitted.year_defaults.exclude_months == []

    # Explicit monsoon and bimodal
    for excl in ([6, 7, 8, 9], [3, 4, 5, 10, 11, 12]):
        raw = copy.deepcopy(raw_omitted)
        raw["year_defaults"]["season_start_mm_dd"] = "01-01"
        raw["year_defaults"]["season_end_mm_dd"] = "12-31"
        raw["year_defaults"]["exclude_months"] = list(excl)
        cfg = validate_river_config_dict(raw)
        assert cfg.year_defaults.exclude_months == excl
        serialized = river_config_to_dict(cfg)
        assert serialized["year_defaults"]["exclude_months"] == excl
        out_yaml = tmp_path / f"roundtrip_{len(excl)}.yaml"
        save_river_config(cfg, str(out_yaml))
        reloaded = load_river_config(str(out_yaml), repo_root=str(REPO_ROOT))
        assert reloaded.year_defaults.exclude_months == excl


def test_apply_river_config_overrides_inherit_override_clear():
    raw = _load_base_cfg_dict()
    raw["year_defaults"]["season_start_mm_dd"] = "01-01"
    raw["year_defaults"]["season_end_mm_dd"] = "12-31"
    raw["year_defaults"]["exclude_months"] = [6, 7, 8, 9]
    cfg = validate_river_config_dict(raw)

    # None inherits YAML
    c_inherit = apply_river_config_overrides(cfg, exclude_months=None)
    assert c_inherit.year_defaults.exclude_months == [6, 7, 8, 9]

    # List or string overrides
    c_list = apply_river_config_overrides(cfg, exclude_months=[12, 1, 2])
    assert c_list.year_defaults.exclude_months == [1, 2, 12]
    c_str = apply_river_config_overrides(cfg, exclude_months="mar,apr,may")
    assert c_str.year_defaults.exclude_months == [3, 4, 5]

    # [] or "" clears inherited exclusions
    assert apply_river_config_overrides(cfg, exclude_months=[]).year_defaults.exclude_months == []
    assert apply_river_config_overrides(cfg, exclude_months="").year_defaults.exclude_months == []


def test_split_date_window_excluding_months():
    # No exclusions
    assert split_date_window_excluding_months("2022-10-15", "2022-11-30", []) == [("2022-10-15", "2022-11-30")]
    # Boundary exclusion
    assert split_date_window_excluding_months("2022-05-15", "2022-08-31", [8]) == [("2022-05-15", "2022-07-31")]
    assert split_date_window_excluding_months("2022-05-15", "2022-08-31", [5]) == [("2022-06-01", "2022-08-31")]
    # Interior bimodal exclusion
    assert split_date_window_excluding_months("2022-01-01", "2022-12-31", [3, 4, 5, 10, 11, 12]) == [
        ("2022-01-01", "2022-02-28"),
        ("2022-06-01", "2022-09-30"),
    ]
    # Cross-year exclusion
    assert split_date_window_excluding_months("2022-11-15", "2023-03-10", [12, 1]) == [
        ("2022-11-15", "2022-11-30"),
        ("2023-02-01", "2023-03-10"),
    ]
    # Leap year Feb 2024 vs non-leap Feb 2023
    assert split_date_window_excluding_months("2024-02-01", "2024-03-31", [3]) == [("2024-02-01", "2024-02-29")]
    assert split_date_window_excluding_months("2023-02-01", "2023-03-31", [3]) == [("2023-02-01", "2023-02-28")]
    # All days excluded -> ValueError
    with pytest.raises(ValueError, match="No days remain"):
        split_date_window_excluding_months("2022-06-01", "2022-08-31", [6, 7, 8])


def test_search_s2_stac_queries_per_segment_and_filters_defensively():
    posted_datetimes: List[str] = []

    class _FakeResp:
        def __init__(self, features: List[Dict[str, Any]]):
            self._features = features

        def raise_for_status(self) -> None:
            return None

        def json(self) -> Dict[str, Any]:
            return {"features": self._features, "links": []}

    class _FakeSession:
        def post(self, url: str, json: Dict[str, Any], timeout: int = 30):
            posted_datetimes.append(json["datetime"])
            if json["datetime"].startswith("2022-01-01"):
                # Deliberately sneak an excluded July scene to test client-side filter
                return _FakeResp([
                    _make_fake_s2_feature("2022-02-10"),
                    _make_fake_s2_feature("2022-07-15"),
                ])
            return _FakeResp([
                _make_fake_s2_feature("2022-10-20"),
                _make_fake_s2_feature("2022-08-05"),
            ])

    res = _search_s2_stac(
        [80.0, 25.0, 81.0, 26.0],
        "2022-01-01",
        "2022-12-31",
        max_cloud_pct=60.0,
        max_dates=5,
        session=_FakeSession(),  # type: ignore[arg-type]
        exclude_months=[6, 7, 8, 9],
    )
    assert posted_datetimes == [
        "2022-01-01T00:00:00Z/2022-05-31T23:59:59Z",
        "2022-10-01T00:00:00Z/2022-12-31T23:59:59Z",
    ]
    assert sorted(res["selected_dates"]) == ["2022-02-10", "2022-10-20"]


def test_pc_landsat_queries_per_segment_filters_and_writes_provenance(tmp_path: Path):
    posted_datetimes: List[str] = []

    class _FakeResp:
        status_code = 200

        def __init__(self, features: List[Dict[str, Any]]):
            self._features = features

        def json(self) -> Dict[str, Any]:
            return {"features": self._features}

    class _FakeSession:
        def post(self, url: str, json: Dict[str, Any], headers=None, timeout: int = 30):
            posted_datetimes.append(json["datetime"])
            if json["datetime"].startswith("2014-01-01"):
                return _FakeResp([
                    _make_fake_ls_feature("2014-03-12"),
                    _make_fake_ls_feature("2014-07-04"),  # excluded
                ])
            return _FakeResp([
                _make_fake_ls_feature("2014-11-18"),
                _make_fake_ls_feature("2014-08-22"),  # excluded
            ])

    def _fake_warp(href: str, grid, alg, src_nodata=0.0, band_name=None, is_categorical=False, backpressure_flag=None):
        shape = (grid.height, grid.width)
        if band_name == "qa_pixel":
            return np.zeros(shape, dtype=np.uint16)
        return np.full(shape, 12000.0, dtype=np.float32)

    guide = LineString([(8900000.0, 2900000.0), (8902000.0, 2900000.0)])
    with patch("river_analysis._stac_ingest._get_pc_sas_token", return_value="sv=test"), patch(
        "river_analysis._stac_ingest._warp_cog_to_grid", side_effect=_fake_warp
    ):
        tif_path, csv_path = run_nogee_stac_tile(
            label="t_ls",
            bbox_wgs84=[80.0, 25.2, 80.02, 25.22],
            crs_epsg=32644,
            start_date="2014-01-01",
            end_date="2014-12-31",
            out_dir=str(tmp_path),
            year=2014,
            guide_line_3857=guide,
            raster_storage_mode="compact",
            session=_FakeSession(),  # type: ignore[arg-type]
            exclude_months=[6, 7, 8, 9],
        )

    assert Path(tif_path).exists()
    assert posted_datetimes == [
        "2014-01-01T00:00:00Z/2014-05-31T23:59:59Z",
        "2014-10-01T00:00:00Z/2014-12-31T23:59:59Z",
    ]
    with open(csv_path, "r", newline="", encoding="utf-8") as cf:
        row = next(csv.DictReader(cf))
    assert row["start_date"] == "2014-01-01"
    assert row["end_date"] == "2014-12-31"
    assert row["exclude_months"] == "6,7,8,9"
    assert row["selected_dates"] == "2014-03-12,2014-11-18"

    stats_path = tmp_path / "t_ls_2014_nogee_stats.json"
    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    assert stats["exclude_months"] == [6, 7, 8, 9]
    assert stats["selected_dates"] == ["2014-03-12", "2014-11-18"]


def test_tile_cache_guard_legacy_reuse_and_invalidation(tmp_path: Path):
    tif_p = tmp_path / "t01_2022_nogee_masks.tif"
    csv_p = tmp_path / "t01_2022_nogee_config.csv"
    _write_tiny_mask_tif(tif_p)

    # Legacy CSV lacking `exclude_months`
    with open(csv_p, "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=["system:index", "crs", "n_scenes", "missing_pct"])
        w.writeheader()
        w.writerow({"system:index": "t01_2022", "crs": "EPSG:32644", "n_scenes": 3, "missing_pct": 0.0})

    # Reused when requested exclude_months is empty
    assert _tile_cache_matches(str(csv_p), start_date="2022-10-15", end_date="2022-11-30", exclude_months=[]) is True
    # Invalidated when requested exclude_months is non-empty
    assert _tile_cache_matches(str(csv_p), start_date="2022-10-15", end_date="2022-11-30", exclude_months=[6, 7]) is False

    # New CSV with explicit exclude_months and date bounds
    with open(csv_p, "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(
            cf,
            fieldnames=["system:index", "start_date", "end_date", "exclude_months", "selected_dates"],
        )
        w.writeheader()
        w.writerow(
            {
                "system:index": "t01_2022",
                "start_date": "2022-01-01",
                "end_date": "2022-12-31",
                "exclude_months": "6,7,8,9",
                "selected_dates": "2022-02-10,2022-11-05",
            }
        )

    assert _tile_cache_matches(str(csv_p), start_date="2022-01-01", end_date="2022-12-31", exclude_months=[6, 7, 8, 9]) is True
    assert _tile_cache_matches(str(csv_p), start_date="2022-01-01", end_date="2022-12-31", exclude_months=[6, 7, 8]) is False
    assert _tile_cache_matches(str(csv_p), start_date="2022-10-15", end_date="2022-11-30", exclude_months=[6, 7, 8, 9]) is False
    assert _tile_cache_matches(str(csv_p), start_date="2022-01-01", end_date="2022-12-31", exclude_months=[]) is False

    # End-to-end cache hit when exclude_months is empty on legacy CSV (body never called)
    with open(csv_p, "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=["system:index", "crs", "n_scenes", "missing_pct"])
        w.writeheader()
        w.writerow({"system:index": "t01_2022", "crs": "EPSG:32644", "n_scenes": 3, "missing_pct": 0.0})

    guide = LineString([(8900000.0, 2900000.0), (8902000.0, 2900000.0)])
    with patch("river_analysis._stac_ingest._run_nogee_stac_tile_body") as mock_body:
        run_nogee_stac_tile(
            label="t01",
            bbox_wgs84=[80.0, 25.2, 80.02, 25.22],
            crs_epsg=32644,
            start_date="2022-10-15",
            end_date="2022-11-30",
            out_dir=str(tmp_path),
            year=2022,
            guide_line_3857=guide,
            exclude_months=[],
        )
        assert mock_body.call_count == 0

    with patch(
        "river_analysis._stac_ingest._run_nogee_stac_tile_body",
        return_value=(str(tif_p), str(csv_p)),
    ) as mock_body:
        run_nogee_stac_tile(
            label="t01",
            bbox_wgs84=[80.0, 25.2, 80.02, 25.22],
            crs_epsg=32644,
            start_date="2022-01-01",
            end_date="2022-12-31",
            out_dir=str(tmp_path),
            year=2022,
            guide_line_3857=guide,
            exclude_months=[6, 7, 8, 9],
        )
        assert mock_body.call_count == 1


def test_cli_exclude_months_forwarding_and_validation(tmp_path: Path):
    runner = CliRunner()
    fake_res = ExtractionResult(
        river_id="ganga",
        years=[2022],
        source_mode="nogee_stac",
        output_path=str(tmp_path / "out.gpkg"),
        left_bank_layer="Annual_Left_Banks",
        right_bank_layer="Annual_Right_Banks",
        centerline_layer="Annual_Centerlines",
        polygon_layer="Annual_River_Polygons",
        qa_reports={2022: {}},
    )
    with patch("river_analysis.cli.extract_banklines", return_value=fake_res) as mock_ext:
        res = runner.invoke(
            cli_main,
            [
                "extract",
                "--config",
                "ganga",
                "--start-year",
                "2022",
                "--out",
                str(tmp_path / "out.gpkg"),
                "--exclude-months",
                "6,7,8,9",
            ],
        )
        assert res.exit_code == 0, res.output
        assert mock_ext.call_args.kwargs["exclude_months"] == "6,7,8,9"

    # Bad exclude_months -> click.BadParameter (exit code 2)
    with patch("river_analysis.cli.extract_banklines", side_effect=ValueError("exclude_months month 13 out of range")):
        res_bad = runner.invoke(
            cli_main,
            [
                "extract",
                "--config",
                "ganga",
                "--start-year",
                "2022",
                "--out",
                str(tmp_path / "out.gpkg"),
                "--exclude-months",
                "13",
            ],
        )
        assert res_bad.exit_code != 0
        assert "exclude_months" in res_bad.output


def test_local_tiles_warns_when_exclude_months_nonempty(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    tiles_dir = tmp_path / "tiles"
    tiles_dir.mkdir()
    _write_tiny_mask_tif(tiles_dir / "t01_2022_nogee_masks.tif")

    fake_rep = {
        "polygon": None,
        "left_bank": LineString([(0.0, 0.0), (100.0, 0.0)]),
        "right_bank": LineString([(0.0, 50.0), (100.0, 50.0)]),
        "centerline": LineString([(0.0, 25.0), (100.0, 25.0)]),
        "metric_crs": "EPSG:32644",
        "area_utm_km2": 0.5,
        "qa_left": {"utm_len_km": 0.1},
        "qa_right": {"utm_len_km": 0.1},
    }
    with patch("river_analysis.extraction.run_9step_corridor_pure_python", return_value=fake_rep), patch(
        "river_analysis.extraction.write_vector"
    ), patch("river_analysis.extraction.logger.warning") as mock_warn:
        res = extract_banklines(
            river_config=str(REPO_ROOT / "rivers" / "ganga" / "config.yaml"),
            source_mode="local_tiles",
            start_year=2022,
            tiles_dir=str(tiles_dir),
            out_path=str(tmp_path / "out.gpkg"),
            season_start="01-01",
            season_end="12-31",
            exclude_months=[6, 7, 8, 9],
        )
    assert res.metadata["exclude_months"] == [6, 7, 8, 9]
    assert any("cannot be filtered by acquisition month" in str(c.args[0]) for c in mock_warn.call_args_list)


def test_m2m_and_cdse_exclude_months_handling(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    # USGS M2M: per-segment query + dedupe by entityId + defensive month filter
    m2m = USGSM2MClient("user", "tok")
    m2m.api_key = "key"
    seen_ranges: List[Tuple[str, str]] = []

    def _fake_m2m_post(url: str, json: Dict[str, Any], timeout: int = 60):
        acq = json["sceneFilter"]["acquisitionFilter"]
        seen_ranges.append((acq["start"], acq["end"]))
        resp = MagicMock()
        if acq["start"].startswith("2022-01"):
            resp.json.return_value = {
                "data": {
                    "results": [
                        {"entityId": "E1", "temporalCoverage": {"startDate": "2022-02-15"}},
                        {"entityId": "E_EXCL", "temporalCoverage": {"startDate": "2022-07-10"}},
                    ]
                }
            }
        else:
            resp.json.return_value = {
                "data": {
                    "results": [
                        {"entityId": "E1", "temporalCoverage": {"startDate": "2022-02-15"}},  # duplicate
                        {"entityId": "E2", "temporalCoverage": {"startDate": "2022-11-01"}},
                    ]
                }
            }
        return resp

    with patch.object(m2m.session, "post", side_effect=_fake_m2m_post):
        scenes = m2m.search_scenes(
            (80.0, 25.0, 81.0, 26.0), "2022-01-01", "2022-12-31", exclude_months=[6, 7, 8, 9]
        )
    assert seen_ranges == [("2022-01-01", "2022-05-31"), ("2022-10-01", "2022-12-31")]
    assert [s["entityId"] for s in scenes] == ["E1", "E2"]

    # CDSE: 1 segment -> rewritten range; >1 segments -> explicit warning
    cdse = CopernicusCDSEClient(username="u", password="p")
    cdse.access_token = "tok"
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.content = b"x" * 2048

    with patch.object(cdse.session, "post", return_value=ok_resp) as mock_post:
        cdse.fetch_sentinel2_process_api(
            (80.0, 25.0, 81.0, 26.0),
            "2022-05-01",
            "2022-09-30",
            str(tmp_path / "cdse1.tif"),
            exclude_months=[6, 7, 8, 9],
        )
        tr = mock_post.call_args.kwargs["json"]["input"]["data"][0]["dataFilter"]["timeRange"]
        assert tr == {"from": "2022-05-01T00:00:00Z", "to": "2022-05-31T23:59:59Z"}

    with patch.object(cdse.session, "post", return_value=ok_resp), patch(
        "river_analysis.extraction.logger.warning"
    ) as mock_warn:
        cdse.fetch_sentinel2_process_api(
            (80.0, 25.0, 81.0, 26.0),
            "2022-01-01",
            "2022-12-31",
            str(tmp_path / "cdse2.tif"),
            exclude_months=[6, 7, 8, 9],
        )
    assert any("cannot exclude interior months" in str(c.args[0]) for c in mock_warn.call_args_list)


def test_dynamic_survey_date_str_and_downstream_parsing(tmp_path: Path):
    # Odd count median actual scene date
    d_odd = _compute_epoch_survey_date_str(
        2022, "10-15", "11-30", selected_dates=["2022-11-20", "2022-10-18", "2022-11-02"]
    )
    assert d_odd == "02/11/2022"
    assert parse_date_value(d_odd).isoformat() == "2022-11-02"

    # Even count midpoint median actual scene date
    d_even = _compute_epoch_survey_date_str(
        2022, "10-15", "11-30", selected_dates=["2022-10-18", "2022-11-01", "2022-11-11", "2022-11-28"]
    )
    assert d_even == "06/11/2022"
    assert parse_date_value(d_even).isoformat() == "2022-11-06"

    # Fallback: configured same-year window midpoint (Oct 15..Nov 30 = 47 days -> day idx 23 = Nov 7)
    d_fb = _compute_epoch_survey_date_str(2022, "10-15", "11-30")
    assert d_fb == "07/11/2022"

    # Fallback: cross-year window (Dec 1, 2022..Feb 15, 2023 = 77 days -> idx 38 = Jan 8, 2023)
    d_cross = _compute_epoch_survey_date_str(2022, "12-01", "02-15")
    assert d_cross == "08/01/2023"
    assert parse_date_value(d_cross).isoformat() == "2023-01-08"

    # Fallback with exclude_months (Jan..May=151d + Oct..Dec=92d = 243d -> idx 121 = May 2)
    d_excl = _compute_epoch_survey_date_str(2022, "01-01", "12-31", exclude_months=[6, 7, 8, 9])
    assert d_excl == "02/05/2022"

    # Non-leap year 02-29 clamping
    d_leap_clamp = _compute_epoch_survey_date_str(2023, "11-01", "02-29")
    assert parse_date_value(d_leap_clamp).year in (2023, 2024)

    # Reading selected_dates from tile stats JSON & CSV
    (tmp_path / "tile_01_2022_nogee_stats.json").write_text(
        json.dumps({"selected_dates": ["2022-10-20", "2022-11-10"]}), encoding="utf-8"
    )
    with open(tmp_path / "tile_02_2022_nogee_config.csv", "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=["system:index", "selected_dates"])
        w.writeheader()
        w.writerow({"system:index": "tile_02_2022", "selected_dates": "2022-11-10,2022-11-25"})
    assert _collect_selected_dates_from_tiles_dir(str(tmp_path), 2022) == [
        "2022-10-20",
        "2022-11-10",
        "2022-11-25",
    ]
