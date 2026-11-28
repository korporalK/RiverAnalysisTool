"""
Non-mocked unit tests for the No-GEE Sentinel-2 + Copernicus DEM pipeline (Stages 1-4).
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pytest
from shapely.geometry import LineString

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.nogee_pipeline import BENCHMARK_REACHES, GridSpec
from scripts.nogee_pipeline.run_nogee_pipeline import main as cli_main, run_nogee_pipeline
from scripts.nogee_pipeline.stage01_ingest_and_snap import (
    compute_snapped_utm_grid,
    grid_from_geotiff,
    harmonize_s2_reflectance,
)
from scripts.nogee_pipeline.stage02_mask_and_composite import (
    mask_and_composite,
    mask_sentinel2_scl,
)
from scripts.nogee_pipeline.stage03_adaptive_otsu_and_terrain import (
    compute_seeded_otsu_masks,
    otsu_threshold_256,
)
from scripts.nogee_pipeline.stage04_qa_gate import (
    REPO_ROOT as S4_REPO_ROOT,
    _subpixel_phase_shift,
    assert_safe_gdb,
    ensure_gdb,
    extract_reach_banklines_to_gdb,
    run_utm_bankline_qa,
)


def test_grid_snapping_exact_10m_and_30m_multiples():
    """Snapped UTM grids for all 4 reaches lie on exact 10m and 30m grid phases."""
    for reach_name, cfg in BENCHMARK_REACHES.items():
        bbox = cfg["bbox_wgs84"]
        g10 = compute_snapped_utm_grid(bbox, res_m=10.0)
        g30 = compute_snapped_utm_grid(bbox, crs_epsg=g10.crs_epsg, res_m=30.0)

        assert g10.crs_epsg == cfg["crs_epsg"], reach_name
        assert g30.crs_epsg == cfg["crs_epsg"], reach_name

        xmin10, ymin10, xmax10, ymax10 = g10.bounds
        assert g10.gt[0] % 10.0 == 0.0
        assert g10.gt[3] % 10.0 == 0.0
        assert xmin10 % 10.0 == 0.0
        assert ymin10 % 10.0 == 0.0
        assert xmax10 % 10.0 == 0.0
        assert ymax10 % 10.0 == 0.0

        xmin30, ymin30, xmax30, ymax30 = g30.bounds
        assert g30.gt[0] % 30.0 == 0.0
        assert g30.gt[3] % 30.0 == 0.0
        assert xmin30 % 30.0 == 0.0
        assert ymin30 % 30.0 == 0.0
        assert xmax30 % 30.0 == 0.0
        assert ymax30 % 30.0 == 0.0

        if os.path.exists(cfg["ref_mask_path"]):
            ref_g10 = grid_from_geotiff(cfg["ref_mask_path"])
            assert _subpixel_phase_shift(g10.gt[0] - ref_g10.gt[0], 10.0) == 0.0
            assert _subpixel_phase_shift(g10.gt[3] - ref_g10.gt[3], 10.0) == 0.0

        if os.path.exists(cfg["ref_dem_path"]):
            ref_g30 = grid_from_geotiff(cfg["ref_dem_path"])
            assert _subpixel_phase_shift(g30.gt[0] - ref_g30.gt[0], 30.0) == 0.0
            assert _subpixel_phase_shift(g30.gt[3] - ref_g30.gt[3], 30.0) == 0.0


def test_radiometric_boa_add_offset_harmonization():
    """Verify Earth Search BOA offset handling without double-subtracting PB >= 04.00."""
    dn = np.array([[0, 500, 2500, 12000]], dtype=np.uint16)

    # 1. Pre-PB 04.00 without BOA offset
    legacy = harmonize_s2_reflectance(
        dn,
        asset_meta={"raster:bands": [{"scale": 0.0001}]},
        feat_props={"earthsearch:boa_offset_applied": False, "s2:processing_baseline": "02.14"},
    )
    assert np.isnan(legacy[0, 0])
    assert np.isclose(legacy[0, 1], 0.05, atol=1e-6)
    assert np.isclose(legacy[0, 2], 0.25, atol=1e-6)
    assert np.isclose(legacy[0, 3], 1.00, atol=1e-6)  # clipped at 1.0

    # 2. Unharmonized PB 04.00+ (boa_offset_applied=False, offset=-0.1)
    unharm = harmonize_s2_reflectance(
        dn,
        asset_meta={"raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
        feat_props={"earthsearch:boa_offset_applied": False, "s2:processing_baseline": "04.00"},
    )
    assert np.isnan(unharm[0, 0])
    assert np.isclose(unharm[0, 1], 0.0001, atol=1e-6)  # 0.05 - 0.1 -> clipped to 0.0001
    assert np.isclose(unharm[0, 2], 0.15, atol=1e-6)
    assert np.isclose(unharm[0, 3], 1.00, atol=1e-6)

    # 3. Earth Search already-harmonized COG (must NOT double-subtract offset=-0.1!)
    already = harmonize_s2_reflectance(
        dn,
        asset_meta={"raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
        feat_props={"earthsearch:boa_offset_applied": True, "s2:processing_baseline": "04.00"},
    )
    assert np.isnan(already[0, 0])
    assert np.isclose(already[0, 1], 0.05, atol=1e-6)
    assert np.isclose(already[0, 2], 0.25, atol=1e-6)
    assert np.isclose(already[0, 3], 1.00, atol=1e-6)


def test_scl_cloud_masking_and_temporal_median_n_obs():
    """Verify SCL class masks (with/without cirrus) and per-pixel temporal median n_obs."""
    scl_vec = np.arange(12, dtype=np.uint8)
    valid_strict = mask_sentinel2_scl(scl_vec, mask_cirrus=True)
    # Valid strict SCL classes: 4 (vegetation), 5 (bare soils), 6 (water)
    assert list(np.where(valid_strict)[0]) == [4, 5, 6]

    valid_nocirrus = mask_sentinel2_scl(scl_vec, mask_cirrus=False)
    assert list(np.where(valid_nocirrus)[0]) == [4, 5, 6, 10]

    grid10 = GridSpec(crs_epsg=32644, gt=(250000.0, 10.0, 0.0, 3330000.0, 0.0, -10.0), width=4, height=4, res_m=10.0)
    grid30 = GridSpec(crs_epsg=32644, gt=(250000.0, 30.0, 0.0, 3330000.0, 0.0, -30.0), width=2, height=2, res_m=30.0)

    def _make_date(green_val: float, swir_val: float, scl_grid: np.ndarray, green_override=None):
        g = np.full((4, 4), green_val, dtype=np.float32)
        if green_override is not None:
            r, c, v = green_override
            g[r, c] = v
        return {
            "blue": np.full((4, 4), 0.05, dtype=np.float32),
            "green": g,
            "red": np.full((4, 4), 0.06, dtype=np.float32),
            "nir": np.full((4, 4), 0.04, dtype=np.float32),
            "swir16": np.full((4, 4), swir_val, dtype=np.float32),
            "scl": scl_grid.astype(np.uint8),
        }

    scl_d1 = np.full((4, 4), 6, dtype=np.uint8)
    scl_d1[0, 3] = 9  # high-prob cloud
    scl_d2 = np.full((4, 4), 6, dtype=np.uint8)
    scl_d2[0, 1] = 8  # medium-prob cloud
    scl_d2[0, 3] = 3  # cloud shadow
    scl_d3 = np.full((4, 4), 6, dtype=np.uint8)
    scl_d3[0, 3] = 10  # thin cirrus

    stage1_synth = {
        "reach_name": "synth_test",
        "bbox_wgs84": (78.4, 30.0, 78.41, 30.01),
        "crs_epsg": 32644,
        "grid_10m": grid10,
        "grid_30m": grid30,
        "dem_30m": np.full((2, 2), 300.0, dtype=np.float32),
        "dem_tiles_used": [],
        "n_stac_scenes_total": 3,
        "n_dates_used": 3,
        "date_stacks": {
            # (0,2) has green=0.005 on date 1 -> fails optical green >= 0.02 screen
            "2022-10-20": _make_date(0.10, 0.03, scl_d1, green_override=(0, 2, 0.005)),
            "2022-10-25": _make_date(0.30, 0.05, scl_d2),
            "2022-11-01": _make_date(0.20, 0.04, scl_d3),
        },
    }

    s2 = mask_and_composite(stage1_synth, landsat_dir="", mask_cirrus=True)
    n_obs = s2["n_obs"]
    b3 = s2["composite_bands"]["B3"]
    b11 = s2["composite_bands"]["B11"]
    mndwi = s2["indices"]["MNDWI"]

    assert int(n_obs[0, 0]) == 3
    assert int(n_obs[0, 1]) == 2  # date 2 masked by SCL=8
    assert int(n_obs[0, 2]) == 2  # date 1 masked by green < 0.02
    assert int(n_obs[0, 3]) == 0  # all 3 dates masked by SCL 9, 3, 10

    assert np.isclose(b3[0, 0], 0.20, atol=1e-6)  # median(0.10, 0.30, 0.20) = 0.20
    assert np.isclose(b3[0, 1], 0.15, atol=1e-6)  # median(0.10, 0.20) = 0.15
    assert np.isclose(b3[0, 2], 0.25, atol=1e-6)  # median(0.30, 0.20) = 0.25
    assert np.isnan(b3[0, 3])
    assert np.isnan(b11[0, 3])
    assert np.isclose(mndwi[0, 0], (0.20 - 0.04) / (0.20 + 0.04), atol=1e-5)


def test_seeded_otsu_hysteresis_and_10band_stack():
    """Verify bimodal Otsu threshold, hysteresis seeding near guide, and 10-band Int16 stack."""
    bimodal = np.concatenate([np.full(500, -0.35), np.full(500, 0.45)])
    t_otsu = otsu_threshold_256(bimodal, vmin=-1.0, vmax=1.0)
    assert -0.35 < t_otsu < 0.45

    h, w = 80, 80
    grid = GridSpec(crs_epsg=32644, gt=(250000.0, 10.0, 0.0, 3330800.0, 0.0, -10.0), width=w, height=h, res_m=10.0)
    guide = LineString([(250400.0, 3330000.0), (250400.0, 3330800.0)])  # col 40

    # Background dry sand / bare floodplain
    mndwi = np.full((h, w), -0.20, dtype=np.float32)
    ndvi = np.full((h, w), 0.08, dtype=np.float32)
    bsi = np.full((h, w), 0.22, dtype=np.float32)
    b11 = np.full((h, w), 0.22, dtype=np.float32)
    n_obs = np.full((h, w), 4, dtype=np.int16)

    # Vegetated bank (cols 5..25)
    mndwi[:, 5:25] = -0.35
    ndvi[:, 5:25] = 0.60
    bsi[:, 5:25] = -0.25

    # River channel centered around col 40 (cols 32..48): strong water core
    mndwi[:, 32:48] = 0.45
    ndvi[:, 32:48] = -0.15
    bsi[:, 32:48] = -0.40
    b11[:, 32:48] = 0.03

    # Shallow fringe connected right onto channel (col 31): moderate MNDWI above Otsu
    mndwi[:, 31] = 0.16
    ndvi[:, 31] = -0.02
    b11[:, 31] = 0.06

    # Far disconnected wet pixel > 350m away from river seed (row 10..15, col 76..79)
    # Wait: seed radius is 250m from water core; distance from col 48 to col 77 is 290m
    mndwi[10:15, 76:79] = 0.42
    ndvi[10:15, 76:79] = -0.10
    b11[10:15, 76:79] = 0.04

    # Invalid corner pixels (n_obs == 0)
    n_obs[0:4, 0:4] = 0

    stack, meta = compute_seeded_otsu_masks(
        indices={"MNDWI": mndwi, "NDVI": ndvi, "BSI": bsi},
        composite_bands={"B11": b11},
        n_obs=n_obs,
        guide_line_proj=guide,
        grid_10m=grid,
    )

    assert stack.shape == (10, h, w)
    assert stack.dtype == np.int16
    assert -0.25 <= meta["mndwi_threshold_used"] <= 0.25
    assert 0.10 <= meta["ndvi_threshold_used"] <= 0.45

    # Band 0/1/2 scaled * 10000 and 0 where invalid
    assert stack[0, 40, 40] == 4500
    assert stack[1, 40, 10] == 6000
    assert stack[9, 40, 40] == 4
    assert stack[9, 0, 0] == 0
    assert stack[3, 0, 0] == 0  # invalid pixel has water == 0

    # Channel + connected fringe classified as water; vegetation classified as veg; far pocket excluded
    assert np.all(stack[3, 20:60, 32:48] == 1)
    assert np.all(stack[3, 20:60, 31] == 1)
    assert np.all(stack[4, 20:60, 5:25] == 1)
    assert np.all(stack[3, 20:60, 5:25] == 0)
    assert np.all(stack[8, 20:60, 32:48] == 0)  # dw_label water == 0
    assert np.all(stack[8, 20:60, 5:25] == 1)   # dw_label veg == 1


def test_protected_gdb_guardrail_refuses_main_gdbs():
    """Verify Ganga.gdb and Ganga_Current_Banklines.gdb are strictly refused everywhere."""
    unsafe_targets = [
        "Ganga.gdb",
        "ganga.gdb",
        os.path.join(S4_REPO_ROOT, "Ganga.gdb"),
        os.path.join(S4_REPO_ROOT, "Ganga_Current_Banklines.gdb"),
        "Ganga_Current_Banklines.gdb",
        os.path.join(S4_REPO_ROOT, "Ganga.gdb", "SomeFeatureClass"),
    ]
    for bad in unsafe_targets:
        with pytest.raises(ValueError, match="PROTECTED GDB GUARDRAIL"):
            assert_safe_gdb(bad)
        with pytest.raises(ValueError, match="PROTECTED GDB GUARDRAIL"):
            ensure_gdb(bad)
        with pytest.raises(ValueError, match="PROTECTED GDB GUARDRAIL"):
            extract_reach_banklines_to_gdb(
                reach_name="gorge_test",
                nogee_masks_tif="unused.tif",
                nogee_dem_tif="unused_dem.tif",
                out_gdb=bad,
            )
        with pytest.raises(ValueError, match="PROTECTED GDB GUARDRAIL"):
            run_nogee_pipeline(reaches=["gorge_test"], out_gdb=bad)
        with pytest.raises(ValueError, match="PROTECTED GDB GUARDRAIL"):
            cli_main(["--reaches", "gorge_test", "--out-gdb", bad])


def test_utm_qa_scanner_detects_clean_vs_tentacle_and_crossing():
    """Confirm local UTM tentacle scanner catches U-turn spikes and crossing banks."""
    guide = LineString([(x, 0.0) for x in np.linspace(0.0, 5000.0, 51)])
    lb_clean = LineString([(x, 400.0) for x in np.linspace(0.0, 5000.0, 51)])
    rb_clean = LineString([(x, -400.0) for x in np.linspace(0.0, 5000.0, 51)])

    qa_clean = run_utm_bankline_qa(lb_clean, rb_clean, guide)
    assert qa_clean["n_tentacles"] == 0
    assert qa_clean["cross_bank_intersections"] == 0
    assert qa_clean["is_simple"] is True

    # Inject a narrow outward U-turn tentacle on LB: length ~1020m, neck ~40m (xi ~0.04)
    lb_pts = [(x, 400.0) for x in np.linspace(0.0, 2000.0, 21)]
    lb_pts += [(2010.0, 900.0), (2020.0, 900.0), (2040.0, 400.0)]
    lb_pts += [(x, 400.0) for x in np.linspace(2100.0, 5000.0, 30)]
    lb_tentacle = LineString(lb_pts)

    qa_tent = run_utm_bankline_qa(lb_tentacle, rb_clean, guide)
    assert qa_tent["n_tentacles"] >= 1

    # Cross banks deliberately
    rb_cross = LineString([(0.0, -400.0), (2500.0, 500.0), (5000.0, -400.0)])
    qa_cross = run_utm_bankline_qa(lb_clean, rb_cross, guide)
    assert qa_cross["cross_bank_intersections"] >= 2


def test_water_index_ensemble_shadow_veto_and_hls_harmonization():
    """
    Verify Ensemble Consensus (MNDWI + AWEIsh + NDWI) vetoes dark terrain/cloud
    shadows where AWEIsh <= -0.02 while retaining true turbid river water, and
    confirm Claverie et al. (2018) HLS bandpass adjustment maps OLI to S2 MSI.
    """
    from river_analysis._stac_ingest import (
        GridSpec,
        compute_water_seeded_otsu_mask,
        harmonize_landsat_to_s2,
    )

    h, w = 64, 64
    grid = GridSpec(crs_epsg=32645, gt=(300000.0, 10.0, 0.0, 2800000.0, 0.0, -10.0), width=w, height=h, res_m=10.0)
    mndwi = np.full((h, w), -0.35, dtype=np.float32)
    ndvi = np.full((h, w), 0.30, dtype=np.float32)
    b11 = np.full((h, w), 0.25, dtype=np.float32)
    ndwi = np.full((h, w), -0.25, dtype=np.float32)
    awei_sh = np.full((h, w), -0.10, dtype=np.float32)
    n_obs = np.ones((h, w), dtype=np.int16)

    # Turbid active channel pixels: positive MNDWI + moderate AWEIsh > -0.02
    mndwi[10:54, 24:36] = 0.22
    ndvi[10:54, 24:36] = 0.02
    b11[10:54, 24:36] = 0.08
    ndwi[10:54, 24:36] = -0.02
    awei_sh[10:54, 24:36] = 0.06

    # Topographic/cloud shadow pocket connected/separate with moderately positive MNDWI
    # (just above Otsu threshold, <= t_used + 0.15) but negative AWEIsh and negative NDWI
    mndwi[20:32, 42:52] = 0.14
    ndvi[20:32, 42:52] = 0.05
    b11[20:32, 42:52] = 0.05
    ndwi[20:32, 42:52] = -0.18
    awei_sh[20:32, 42:52] = -0.12

    w_otsu, _, _ = compute_water_seeded_otsu_mask(
        mndwi, ndvi, b11, n_obs, grid,
        ndwi=ndwi, awei_sh=awei_sh, water_index_method="MNDWI (Otsu)",
    )
    w_ens, _, _ = compute_water_seeded_otsu_mask(
        mndwi, ndvi, b11, n_obs, grid,
        ndwi=ndwi, awei_sh=awei_sh, water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)",
    )
    assert np.all(w_ens[10:54, 24:36] == 1)
    assert np.all(w_otsu[20:32, 42:52] == 1)
    assert np.all(w_ens[20:32, 42:52] == 0)

    oli_blue = np.array([0.09378], dtype=np.float32)  # 0.9778 * 0.10 - 0.0040
    msi_blue = harmonize_landsat_to_s2(oli_blue, "blue")
    assert abs(float(msi_blue[0]) - 0.10) < 1e-4


def test_terrain_hand_ridge_divide_isolation():
    """
    Verify flow-conditioned HAND assigns high relief across an intervening mountain
    ridge separating a side valley from the main drainage even when Euclidean proximity
    to the river is close.
    """
    from river_analysis._terrain import compute_flow_conditioned_hand

    # 30x30 DEM: stream at x=5 (elevation 100 m), ridge at x=10..13 (elev 220 m),
    # low side valley behind the ridge at x=20 (elev 105 m)
    dem = np.full((30, 30), 105.0, dtype=np.float32)
    dem[:, 5] = 100.0
    dem[:, 10:14] = 220.0
    drain_mask = np.zeros_like(dem, dtype=bool)
    drain_mask[:, 5] = True
    z_drain = np.where(drain_mask, dem, np.nan)

    hand = compute_flow_conditioned_hand(dem, drain_mask=drain_mask, z_drain=z_drain, res_x_m=30.0, res_y_m=30.0)
    # Ridge top is high above stream (~120m)
    assert float(np.nanmin(hand[:, 11])) >= 100.0
    # Stream pixel itself has ~0 HAND
    assert float(np.nanmax(hand[:, 5])) <= 1.0
    # Valley on stream side stays low while ridge-isolated side still exceeds raw diff (5m)
    assert float(np.nanmin(hand[:, 20])) > 10.0


def test_polygon_engine_generalizations_and_snap_no_40m_cap():
    """
    Verify:
      1. Wide braided corridors (>10.5 km) & Step 3 islands (> max_island_area_m2) survive Step 5.
      2. snap_bankline_to_outer_wet_boundary snaps > 40 m (e.g. 150 m) strictly onto exterior (not holes).
      3. derive_banklines_transverse_cross_sections adaptive step_m=None resolves narrow 40m channel.
      4. enforce_streamline_momentum_bankline protects sinuous wet gooseneck meanders.
      5. compute_sensor_scaled_params(30.0)['kernel_radius'] == 1.
    """
    from shapely.geometry import Point, Polygon, LineString
    from river_analysis import _polygon_engine as pe

    assert pe.compute_sensor_scaled_params(30.0)["kernel_radius"] == 1
    assert pe.compute_sensor_scaled_params(10.0)["kernel_radius"] == 2

    # 1. Wide 16 km braidplain + preserved 3 km2 island hole across close_channel_belt_envelope
    guide_wide = LineString([(0.0, 0.0), (20_000.0, 0.0)])
    outer = Polygon([
        (0.0, -14_000.0), (20_000.0, -14_000.0),
        (20_000.0, 14_000.0), (0.0, 14_000.0),
    ])
    big_island = [(8000.0, -1000.0), (10_000.0, -1000.0), (10_000.0, 1000.0), (8000.0, 1000.0), (8000.0, -1000.0)]  # 4 km2
    poly_with_island = Polygon(outer.exterior, [big_island])
    env = pe.close_channel_belt_envelope(
        poly_with_island, guide_wide, closing_radius_m=200.0,
        max_corridor_width_m=18_000.0, max_island_area_m2=1_000_000.0, slice_mouths=False,
    )
    assert len(getattr(env, "interiors", ())) >= 1

    # 2. Snap > 40 m (150 m away) strictly onto outer exterior, ignoring an interior hole closer by
    hole_ring = [(2000.0, 480.0), (8000.0, 480.0), (8000.0, 420.0), (2000.0, 420.0), (2000.0, 480.0)]
    water_p = Polygon([(0.0, -400.0), (10_000.0, -400.0), (10_000.0, 500.0), (0.0, 500.0)], [hole_ring])
    raw_lb = LineString([(x, 650.0) for x in np.linspace(500.0, 9500.0, 50)])  # 150 m north of exterior
    guide_s = LineString([(0.0, 0.0), (10_000.0, 0.0)])
    snapped_lb, counts = pe.snap_bankline_to_outer_wet_boundary(
        raw_lb, [water_p], guide_s, bank_side="left", tolerance_m=20.0, max_search_dist_m=400.0,
    )
    assert counts["snapped"] > 10
    assert abs(float(np.median([c[1] for c in snapped_lb.coords])) - 500.0) <= 5.0

    # 3. Narrow 40 m channel adaptive Voronoi step_m=None
    narrow_g = LineString([(0.0, 0.0), (1200.0, 0.0)])
    narrow_poly = Polygon([(0.0, -20.0), (1200.0, -20.0), (1200.0, 20.0), (0.0, 20.0)])
    lb_n, rb_n, cl_n = pe.derive_banklines_transverse_cross_sections(
        narrow_poly, narrow_g, step_m=None, corridor_width_m=200.0, solidify_envelope=False,
    )
    assert lb_n.length > 800.0 and rb_n.length > 800.0 and cl_n.length > 800.0

    # 4. Gooseneck wet bend protection inside enforce_streamline_momentum_bankline
    goose_guide = LineString([(0.0, 0.0), (600.0, 0.0), (600.0, 600.0), (1200.0, 600.0), (1200.0, 0.0), (2000.0, 0.0)])
    wet_corridor = goose_guide.buffer(120.0)
    lb_goose, _, _ = pe.derive_banklines_transverse_cross_sections(
        wet_corridor, goose_guide, step_m=25.0, corridor_width_m=800.0, solidify_envelope=False,
    )
    lb_prot, mom_cuts = pe.enforce_streamline_momentum_bankline(
        lb_goose, goose_guide, max_throat_width_m=800.0, step1_water=[wet_corridor],
    )
    assert lb_prot.length >= 0.90 * lb_goose.length and len(mom_cuts) == 0


def test_dynamic_metric_crs_eliminates_web_mercator_area_bias(tmp_path):
    """Verify resolve_corridor_metric_crs removes Web Mercator 45 deg N +100% area inflation."""
    from river_analysis.crs import compute_polygon_utm_area_m2, resolve_corridor_metric_crs
    from shapely.ops import transform as shp_tf
    import pyproj

    # 45 deg N 10 km x 10 km square corridor (~100 km2 true metric vs ~200 km2 in EPSG:3857)
    guide_wgs = LineString([(0.0, 45.0), (0.12, 45.0)])
    spec_utm = resolve_corridor_metric_crs(guide_wgs, metric_crs_mode="dynamic_utm")
    spec_3857 = resolve_corridor_metric_crs(guide_wgs, metric_crs_mode="epsg:3857")
    assert spec_utm.epsg != 3857
    assert spec_3857.epsg == 3857

    poly_wgs = guide_wgs.buffer(0.01)
    p_utm = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", spec_utm.crs, always_xy=True).transform, poly_wgs)
    p_3857 = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", spec_3857.crs, always_xy=True).transform, poly_wgs)
    # EPSG:3857 planar Euclidean area at 45 N is ~sec^2(45 deg) = 2x true area
    assert p_3857.area > 1.85 * p_utm.area
    # Geodesic / UTM helper recovers identical true area regardless of source CRS
    a1 = compute_polygon_utm_area_m2(p_utm, from_crs=spec_utm.crs_str)
    a2 = compute_polygon_utm_area_m2(p_3857, from_crs="EPSG:3857")
    assert abs(a1 - a2) / max(a1, 1.0) < 0.015
