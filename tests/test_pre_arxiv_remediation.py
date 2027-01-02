# -*- coding: utf-8 -*-
"""
tests/test_pre_arxiv_remediation.py
===================================
Focused regression tests for GitHub tickets #32, #34, #43, and #44:
  - True local-UTM projection inside `count_branch_spurs` / `excise_branch_spurs`
  - Explicit `lod_multiplier` (`LoD_95 = 1.96 * sigma_pair`) in `anomalies.py`
    for both `QA_SYSTEMIC_SHIFT` and Detector C abrupt jumps
  - Actual configured NDVI core/edge thresholds written by `_stac_ingest.py`
  - Adaptive resolution uncertainty floor in `_estimate_bank_uncertainty_m()`
  - Opt-in `save_stage_rasters` debug export (`raw_rgb`, `scl_qa`, `n_obs`,
    `hls_infill_mask`, `mndwi`, `ndwi`, `ndvi`, `swir16`, `awei_sh`,
    `otsu_global`, `otsu_clamped`)
  - Canonical sequential Phase 2 layer names (`step01_raw_water` .. `step10_smooth_snap_clean`)
    and legacy read aliases
  - Backward-compatible `active_water_polys` / `step1_water` and `_make_w_median_model`
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pyproj
import pytest
from osgeo import gdal
from shapely.geometry import LineString, Point, Polygon

from river_analysis import _polygon_engine as pe
from river_analysis import _stac_ingest as stac
from river_analysis import extraction as ext
from river_analysis.anomalies import detect_anomalies_and_pois

pytestmark = pytest.mark.fast


def test_count_branch_spurs_reprojects_non_utm_crs_to_local_utm() -> None:
    """`count_branch_spurs` must project EPSG:3857/tmerc geometries into true local UTM (not skip via AttributeError)."""
    # At lat ~45N, Web Mercator stretches lengths by 1/cos(45 deg) ~= 1.4142x.
    # Build a spur whose Web Mercator mouth is 410 m (> 350 m threshold in 3857),
    # while true local UTM mouth is ~290 m (<= 350 m threshold -> detected ONLY when reprojected!).
    tf_4326_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    tf_32632_3857 = pyproj.Transformer.from_crs("EPSG:32632", "EPSG:3857", always_xy=True).transform

    # Origin near 9E, 45N in UTM 32N
    x0, y0 = 500000.0, 4982000.0
    guide_utm = LineString([(x0, y0 + s) for s in range(0, 3001, 200)])
    # Spur with true UTM mouth = 290 m (410 m in EPSG:3857!) and path ~= 1490 m (ratio > 5x)
    lb_utm = LineString([
        (x0 + 100.0, y0 + 0.0),
        (x0 + 100.0, y0 + 800.0),
        (x0 + 700.0, y0 + 800.0),
        (x0 + 700.0, y0 + 1090.0),
        (x0 + 100.0, y0 + 1090.0),
        (x0 + 100.0, y0 + 3000.0),
    ])
    guide_3857 = LineString([tf_32632_3857(x, y) for x, y in guide_utm.coords])
    lb_3857 = LineString([tf_32632_3857(x, y) for x, y in lb_utm.coords])

    # Sanity check: in raw EPSG:3857 coords, mouth > 350 m
    p_a, p_b = lb_3857.coords[1], lb_3857.coords[4]
    assert math.hypot(p_b[0] - p_a[0], p_b[1] - p_a[1]) > 390.0

    cnt, hits = pe.count_branch_spurs(lb_3857, guide_3857, src_crs="EPSG:3857", max_mouth_m=350.0)
    assert cnt == 1
    assert 270.0 <= hits[0]["mouth_m"] <= 310.0

    # Legacy alias stays identical
    assert pe.count_utm_tentacles is pe.count_branch_spurs
    assert pe.excise_utm_tentacles is pe.excise_branch_spurs

    cleaned, n_exc = pe.excise_branch_spurs(lb_3857, guide_3857, src_crs="EPSG:3857", max_mouth_m=350.0)
    assert n_exc == 1
    assert pe.count_branch_spurs(cleaned, guide_3857, src_crs="EPSG:3857", max_mouth_m=350.0)[0] == 0


def test_anomalies_systemic_shift_and_jump_use_lod_multiplier() -> None:
    """`QA_SYSTEMIC_SHIFT` (1.0 * LoD) and Jump detector (3.0 * LoD) must multiply `sigma_pair` by `lod_multiplier`."""
    # u1 = u2 = 10.0 -> sigma_pair = 14.142 m, LoD_95 = 1.96 * 14.142 = 27.719 m
    n_t = 12
    t_rows = []
    i_rows = []
    for i in range(n_t):
        tid = i + 1
        t_rows.append({
            "TransectID": tid,
            "Station_m": float(i * 200),
            "Reach_ID": "R1",
            "geometry": LineString([(0.0, i * 200.0), (100.0, i * 200.0)]),
        })
        # 3 epochs so transects pass QA_LOW_N (>= 3 epochs); 2020->2021 shifts 20.0 m
        # (> 14.142 sigma_pair at 1.0x, < 27.719 LoD_95 at 1.96x!)
        i_rows.append({"TransectID": tid, "Bank_Side": "Left", "Date": "01/01/2019", "Distance": 100.0, "Uncy_m": 10.0, "Selected": 1, "geometry": Point(100.0, i * 200.0)})
        i_rows.append({"TransectID": tid, "Bank_Side": "Left", "Date": "01/01/2020", "Distance": 100.0, "Uncy_m": 10.0, "Selected": 1, "geometry": Point(100.0, i * 200.0)})
        i_rows.append({"TransectID": tid, "Bank_Side": "Left", "Date": "01/01/2021", "Distance": 120.0, "Uncy_m": 10.0, "Selected": 1, "geometry": Point(120.0, i * 200.0)})

    df_t = pd.DataFrame(t_rows)
    df_i = pd.DataFrame(i_rows)

    res_95 = detect_anomalies_and_pois(df_t, intersects=df_i, lod_multiplier=1.96, n_permutations=49)
    assert "L:2020-01-01_2021-01-01" not in res_95.systemic_shift_intervals

    res_1sig = detect_anomalies_and_pois(df_t, intersects=df_i, lod_multiplier=1.0, n_permutations=49)
    assert "L:2020-01-01_2021-01-01" in res_1sig.systemic_shift_intervals

    # Detector C abrupt jump test: single outlier of 65 m
    # sigma_pair = 14.142 -> 3.0 * sigma_pair = 42.4 m (< 65 m -> flagged at 1.0x)
    # LoD_95 = 27.719 -> 3.0 * LoD_95 = 83.2 m (> 65 m -> NOT flagged at 1.96x!)
    i_jump = []
    for i in range(n_t):
        tid = i + 1
        delta = 65.0 if i == n_t // 2 else (1.0 if i % 2 == 0 else -1.0)
        i_jump.append({"TransectID": tid, "Bank_Side": "Left", "Date": "01/01/2019", "Distance": 100.0, "Uncy_m": 10.0, "Selected": 1, "geometry": Point(100.0, i * 200.0)})
        i_jump.append({"TransectID": tid, "Bank_Side": "Left", "Date": "01/01/2020", "Distance": 100.0, "Uncy_m": 10.0, "Selected": 1, "geometry": Point(100.0, i * 200.0)})
        i_jump.append({"TransectID": tid, "Bank_Side": "Left", "Date": "01/01/2021", "Distance": 100.0 + delta, "Uncy_m": 10.0, "Selected": 1, "geometry": Point(100.0 + delta, i * 200.0)})
    df_j = pd.DataFrame(i_jump)

    r_jump_95 = detect_anomalies_and_pois(df_t, intersects=df_j, lod_multiplier=1.96, n_permutations=49)
    r_jump_1s = detect_anomalies_and_pois(df_t, intersects=df_j, lod_multiplier=1.0, n_permutations=49)
    n_95 = int((r_jump_95.pois_df["POI_Category"] == "Abrupt Single-Interval Bank Jump").sum()) if not r_jump_95.pois_df.empty else 0
    n_1s = int((r_jump_1s.pois_df["POI_Category"] == "Abrupt Single-Interval Bank Jump").sum()) if not r_jump_1s.pois_df.empty else 0
    assert n_95 == 0
    assert n_1s >= 1


def test_estimate_bank_uncertainty_respects_adaptive_resolution() -> None:
    """`adaptive` resolves to 20 m (10 m floor) on narrow tiles and 40 m (20 m floor) on >=4 km tiles."""
    assert ext._estimate_bank_uncertainty_m(2022, "adaptive", "Sentinel-2", tile_half_width_m=2000.0) == 10.0
    assert ext._estimate_bank_uncertainty_m(2022, "adaptive", "Sentinel-2", tile_half_width_m=5000.0) == 20.0
    assert ext._estimate_bank_uncertainty_m(2022, 10.0, "Sentinel-2") == 5.0
    assert ext._estimate_bank_uncertainty_m(2015, "adaptive", "Auto") == 15.0


def test_canonical_intermediate_layers_and_legacy_aliases() -> None:
    assert ext.INTERMEDIATE_STEP_LAYERS == (
        "step01_raw_water",
        "step02_reach_filter",
        "step03_island_filter",
        "step04_terrain_barrier",
        "step05_bridge_weld",
        "step06_belt_closing",
        "step07_voronoi_banks",
        "step08_terminal_trim",
        "step09_loop_pruning",
        "step10_smooth_snap_clean",
    )
    assert ext.resolve_intermediate_layer_name("Step4b_Topographic_Barrier") == "step04_terrain_barrier"
    assert ext.resolve_intermediate_layer_name("Step4_Unified_Corridor_Envelope") == "step05_bridge_weld"
    assert ext.resolve_intermediate_layer_name("Step8_Smoothed_Left_Bank") == "step10_smooth_snap_clean"
    assert ext.resolve_intermediate_layer_name("step04_terrain_barrier") == "step04_terrain_barrier"


def test_active_water_polys_param_and_legacy_kwarg() -> None:
    guide = LineString([(0.0, 0.0), (0.0, 5000.0)])
    bank = LineString([(100.0, 0.0), (100.0, 5000.0)])
    water = [Polygon([(50.0, 0.0), (150.0, 0.0), (150.0, 5000.0), (50.0, 5000.0)])]
    out_new, _ = pe.prune_dimensionless_confluence_loops(bank, guide, active_water_polys=water)
    out_old, _ = pe.prune_dimensionless_confluence_loops(bank, guide, step1_water=water)
    assert out_new.equals(out_old)


def test_stac_save_stage_rasters_default_off_and_writes_expected_keys(tmp_path: Path) -> None:
    """Default `save_stage_rasters=False` writes no stage folder; `True` persists all 11 expected rasters and actual NDVI thresholds."""
    guide_3857 = LineString([(9_900_000.0, 2_800_000.0), (9_900_000.0, 2_810_000.0)])
    h, w = 24, 24

    def _fake_search(*args, **kwargs):
        return {
            "selected_dates": ["2022-11-10"],
            "scenes_by_date": {
                "2022-11-10": [{
                    "id": "S2_FAKE",
                    "properties": {"datetime": "2022-11-10T04:00:00Z", "eo:cloud_cover": 2.0, "s2:processing_baseline": "04.00"},
                    "assets": {
                        "scl": {"href": "https://example.invalid/scl.tif"},
                        "blue": {"href": "https://example.invalid/b2.tif"},
                        "green": {"href": "https://example.invalid/b3.tif"},
                        "red": {"href": "https://example.invalid/b4.tif"},
                        "nir": {"href": "https://example.invalid/b8.tif"},
                        "swir16": {"href": "https://example.invalid/b11.tif"},
                    },
                }],
            },
        }

    def _fake_warp(href, grid, alg, src_nodata=0.0, band_name="", **kwargs):
        if band_name == "scl":
            return np.full((grid.height, grid.width), 6, dtype=np.uint8)
        arr = np.full((grid.height, grid.width), 1500.0, dtype=np.float32)
        if band_name == "green":
            arr[:, 8:16] = 2800.0
        elif band_name == "swir16":
            arr[:, 8:16] = 1100.0
        elif band_name == "nir":
            arr[:, 8:16] = 1200.0
        return arr

    out_off = tmp_path / "off"
    out_on = tmp_path / "on"
    with patch.object(stac, "_search_s2_stac", side_effect=_fake_search), \
         patch.object(stac, "_warp_cog_to_grid", side_effect=_fake_warp):
        # Default OFF
        _, csv_off = stac.run_nogee_stac_tile(
            label="t1",
            bbox_wgs84=(88.9, 24.3, 89.0, 24.4),
            crs_epsg=32645,
            start_date="2022-11-01",
            end_date="2022-11-30",
            out_dir=str(out_off),
            year=2022,
            guide_line_3857=guide_3857,
            target_resolution_m=500.0,
            enable_landsat_infill=False,
            raster_storage_mode="compact",
        )
        assert not (out_off / "t1_2022_stages").exists()
        with open(csv_off, "r", encoding="utf-8") as f:
            row = next(csv.DictReader(f))
        assert float(row["ndvi_threshold_used"]) == pytest.approx(0.20)
        assert float(row["ndvi_edge_threshold_used"]) == pytest.approx(0.18)

        # Opt-in ON
        stac.run_nogee_stac_tile(
            label="t1",
            bbox_wgs84=(88.9, 24.3, 89.0, 24.4),
            crs_epsg=32645,
            start_date="2022-11-01",
            end_date="2022-11-30",
            out_dir=str(out_on),
            year=2022,
            guide_line_3857=guide_3857,
            target_resolution_m=500.0,
            enable_landsat_infill=False,
            raster_storage_mode="compact",
            save_stage_rasters=True,
        )
        stage_dir = out_on / "t1_2022_stages"
        assert stage_dir.is_dir()
        manifest = json.loads((stage_dir / "t1_2022_stage_manifest.json").read_text(encoding="utf-8"))
        expected_keys = (
            "raw_rgb",
            "scl_qa",
            "n_obs",
            "hls_infill_mask",
            "mndwi",
            "ndwi",
            "ndvi",
            "swir16",
            "awei_sh",
            "otsu_global",
            "otsu_clamped",
        )
        assert set(stac.STAGE_RASTER_KEYS) == set(expected_keys)
        for key in stac.STAGE_RASTER_KEYS:
            assert key in manifest["rasters"]
            tif_p = stage_dir / manifest["rasters"][key]
            assert tif_p.is_file()
            ds = gdal.Open(str(tif_p), gdal.GA_ReadOnly)
            assert ds is not None
            assert ds.RasterXSize > 0 and ds.RasterYSize > 0
            ds = None
        assert manifest["ndvi_threshold_used"] == pytest.approx(0.20)
        assert manifest["ndvi_edge_threshold_used"] == pytest.approx(0.18)


def test_stac_save_stage_rasters_mosaics_partial_multitile_scenes(tmp_path: Path) -> None:
    """`raw_rgb` and `scl_qa` must mosaic across partial overlapping scenes (not stop at scene 1)."""
    guide_3857 = LineString([(9_900_000.0, 2_800_000.0), (9_900_000.0, 2_810_000.0)])

    def _mk_scene(sid: str):
        return {
            "id": sid,
            "properties": {"datetime": "2023-02-09T04:00:00Z", "eo:cloud_cover": 2.0, "s2:processing_baseline": "04.00"},
            "assets": {
                k: {"href": f"https://example.invalid/{sid}_{k}.tif"}
                for k in ("scl", "blue", "green", "red", "nir", "swir16")
            },
        }

    def _fake_search(*args, **kwargs):
        return {"selected_dates": ["2023-02-09"], "scenes_by_date": {"2023-02-09": [_mk_scene("LEFT"), _mk_scene("RIGHT")]}}

    def _fake_warp(href, grid, alg, src_nodata=0.0, band_name="", **kwargs):
        is_left = "LEFT" in href
        sl = slice(0, grid.width // 2) if is_left else slice(grid.width // 2, grid.width)
        if band_name == "scl":
            arr = np.zeros((grid.height, grid.width), dtype=np.uint8)
            arr[:, sl] = 6
            return arr
        arr = np.zeros((grid.height, grid.width), dtype=np.float32)
        arr[:, sl] = 1500.0
        if band_name == "green":
            arr[:, sl] = 2800.0
        elif band_name == "swir16":
            arr[:, sl] = 1100.0
        elif band_name == "nir":
            arr[:, sl] = 1200.0
        return arr

    with patch.object(stac, "_search_s2_stac", side_effect=_fake_search), \
         patch.object(stac, "_warp_cog_to_grid", side_effect=_fake_warp):
        stac.run_nogee_stac_tile(
            label="mt",
            bbox_wgs84=(88.9, 24.3, 89.0, 24.4),
            crs_epsg=32645,
            start_date="2023-02-01",
            end_date="2023-02-20",
            out_dir=str(tmp_path),
            year=2023,
            guide_line_3857=guide_3857,
            target_resolution_m=500.0,
            enable_landsat_infill=False,
            raster_storage_mode="compact",
            save_stage_rasters=True,
        )
    stage_dir = tmp_path / "mt_2023_stages"
    ds_rgb = gdal.Open(str(stage_dir / "mt_2023_raw_rgb.tif"), gdal.GA_ReadOnly)
    rgb = np.stack([ds_rgb.GetRasterBand(i + 1).ReadAsArray() for i in range(3)], axis=0)
    ds_rgb = None
    ds_scl = gdal.Open(str(stage_dir / "mt_2023_scl_qa.tif"), gdal.GA_ReadOnly)
    scl = ds_scl.GetRasterBand(1).ReadAsArray()
    ds_scl = None
    assert np.all(np.isfinite(rgb)), "raw_rgb must cover 100% across LEFT+RIGHT partial tiles"
    assert np.all(scl == 6), "scl_qa must cover 100% across LEFT+RIGHT partial tiles"
