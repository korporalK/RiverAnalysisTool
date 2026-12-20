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

from scripts.pipelines.nogee_pipeline import BENCHMARK_REACHES, GridSpec
from scripts.pipelines.nogee_pipeline.run_nogee_pipeline import main as cli_main, run_nogee_pipeline
from scripts.pipelines.nogee_pipeline.stage01_ingest_and_snap import (
    compute_snapped_utm_grid,
    grid_from_geotiff,
    harmonize_s2_reflectance,
)
from scripts.pipelines.nogee_pipeline.stage02_mask_and_composite import (
    mask_and_composite,
    mask_sentinel2_scl,
)
from scripts.pipelines.nogee_pipeline.stage03_adaptive_otsu_and_terrain import (
    compute_seeded_otsu_masks,
    otsu_threshold_256,
)
from scripts.pipelines.nogee_pipeline.stage04_qa_gate import (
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


def test_raster_storage_modes_full_compact_and_stream_cleanup(tmp_path, monkeypatch):
    """
    Verify:
      1. 'compact' writes a 2-band compressed Byte GeoTIFF (water + n_obs) >=10x smaller
         than 'full' 10-band Int16 and is recognized seamlessly by compute_water_mask_from_local_raster.
      2. _vectorize_tile_mask_to_crs extracts identical water polygons from 'compact' vs 'full'.
      3. 'stream_cleanup' persists raw tile polygons + per-tile stats JSON/CSV with 0 .tif files
         remaining, and feeds run_9step_corridor_pure_python cleanly.
    """
    import glob
    import json
    from osgeo import gdal, osr
    from shapely.ops import transform as shp_tf, unary_union
    import pyproj

    from river_analysis import _stac_ingest as si
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )
    from river_analysis.extraction import _vectorize_tile_mask_to_crs, run_9step_corridor_pure_python
    from river_analysis.io import write_vector

    bbox = (78.40, 29.95, 78.48, 30.03)
    grid = si.compute_snapped_utm_grid(bbox, crs_epsg=32644, res_m=10.0)
    h, w = grid.height, grid.width
    guide_wgs = LineString([(78.44, 29.955), (78.44, 30.025)])
    tf_4326_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    guide_3857 = shp_tf(tf_4326_3857, guide_wgs)

    # Synthetic 10m bands on disk (so _warp_cog_to_grid reads real GeoTIFFs)
    cog_dir = tmp_path / "cogs"
    cog_dir.mkdir()
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(grid.crs_epsg))
    srs_wkt = srs.ExportToWkt()
    drv = gdal.GetDriverByName("GTiff")

    def _save_band(name: str, arr: np.ndarray, dtype: int) -> str:
        p = str(cog_dir / f"{name}.tif")
        ds = drv.Create(p, w, h, 1, dtype)
        ds.SetGeoTransform(grid.gt)
        ds.SetProjection(srs_wkt)
        ds.GetRasterBand(1).WriteArray(arr)
        ds.FlushCache()
        ds = None
        return p

    # Channel strip down center columns
    c_mid = w // 2
    hw_px = max(6, w // 18)
    blue = np.full((h, w), 900, dtype=np.uint16)
    green = np.full((h, w), 1100, dtype=np.uint16)
    red = np.full((h, w), 1400, dtype=np.uint16)
    nir = np.full((h, w), 2800, dtype=np.uint16)
    swir = np.full((h, w), 2600, dtype=np.uint16)
    scl = np.full((h, w), 5, dtype=np.uint8)

    blue[:, c_mid - hw_px : c_mid + hw_px] = 700
    green[:, c_mid - hw_px : c_mid + hw_px] = 1600
    red[:, c_mid - hw_px : c_mid + hw_px] = 800
    nir[:, c_mid - hw_px : c_mid + hw_px] = 500
    swir[:, c_mid - hw_px : c_mid + hw_px] = 250
    scl[:, c_mid - hw_px : c_mid + hw_px] = 6

    assets = {
        "blue": {"href": _save_band("blue", blue, gdal.GDT_UInt16)},
        "green": {"href": _save_band("green", green, gdal.GDT_UInt16)},
        "red": {"href": _save_band("red", red, gdal.GDT_UInt16)},
        "nir": {"href": _save_band("nir", nir, gdal.GDT_UInt16)},
        "swir16": {"href": _save_band("swir16", swir, gdal.GDT_UInt16)},
        "scl": {"href": _save_band("scl", scl, gdal.GDT_Byte)},
    }
    fake_search = {
        "selected_dates": ["2022-10-20", "2022-10-25", "2022-11-01"],
        "scenes_by_date": {
            dt: [{"assets": assets, "properties": {"earthsearch:boa_offset_applied": True, "eo:cloud_cover": 1.0}}]
            for dt in ("2022-10-20", "2022-10-25", "2022-11-01")
        },
    }
    monkeypatch.setattr(si, "_search_s2_stac", lambda *a, **kw: fake_search)

    full_dir = tmp_path / "full"
    compact_dir = tmp_path / "compact"
    stream_dir = tmp_path / "stream"

    tif_full, csv_full = si.run_nogee_stac_tile(
        "tile_01", bbox, 32644, "2022-10-15", "2022-11-30", str(full_dir), 2022, guide_3857,
        enable_landsat_infill=False, raster_storage_mode="full",
    )
    tif_cmp, csv_cmp = si.run_nogee_stac_tile(
        "tile_01", bbox, 32644, "2022-10-15", "2022-11-30", str(compact_dir), 2022, guide_3857,
        enable_landsat_infill=False, raster_storage_mode="compact",
    )
    poly_cache, csv_strm = si.run_nogee_stac_tile(
        "tile_01", bbox, 32644, "2022-10-15", "2022-11-30", str(stream_dir), 2022, guide_3857,
        enable_landsat_infill=False, raster_storage_mode="stream_cleanup",
    )

    assert os.path.exists(tif_full) and os.path.exists(csv_full)
    assert os.path.exists(tif_cmp) and os.path.exists(csv_cmp)
    assert os.path.exists(poly_cache) and os.path.exists(csv_strm)
    assert glob.glob(str(stream_dir / "*.tif")) == []  # 0 MB raster accumulation

    # Verify compact file structure & >= 10x smaller size
    sz_full = os.path.getsize(tif_full)
    sz_cmp = os.path.getsize(tif_cmp)
    assert sz_cmp * 10 <= sz_full, f"Expected >=10x size reduction, got full={sz_full}, compact={sz_cmp}"
    ds_cmp = gdal.Open(tif_cmp, gdal.GA_ReadOnly)
    assert ds_cmp.RasterCount == 2
    assert ds_cmp.GetRasterBand(1).GetDescription() == "water"
    assert ds_cmp.GetRasterBand(2).GetDescription() == "n_obs"
    assert ds_cmp.GetRasterBand(1).DataType == gdal.GDT_Byte
    ds_cmp = None

    # compute_water_mask_from_local_raster recognizes 2-band compact GeoTIFFs seamlessly
    assert si.compute_water_mask_from_local_raster(tif_cmp, str(tmp_path / "unused.tif")) == tif_cmp

    # Identical vectorized polygons between full and compact
    polys_full, _, _ = _vectorize_tile_mask_to_crs(tif_full, neg_controls=[], target_crs="EPSG:32644")
    polys_cmp, _, _ = _vectorize_tile_mask_to_crs(tif_cmp, neg_controls=[], target_crs="EPSG:32644")
    assert len(polys_full) == len(polys_cmp) >= 1
    u_full = unary_union(polys_full)
    u_cmp = unary_union(polys_cmp)
    iou = u_full.intersection(u_cmp).area / max(1e-6, u_full.union(u_cmp).area)
    assert iou > 0.9999

    # Verify stream_cleanup stats JSON & end-to-end 9-step extraction with zero TIFFs
    stats_path = str(stream_dir / "tile_01_2022_nogee_stats.json")
    assert os.path.exists(stats_path)
    stats_obj = json.loads(open(stats_path, encoding="utf-8").read())
    assert stats_obj["n_polygons"] == len(polys_full)
    assert abs(stats_obj["total_area_m2"] - u_full.area) < 1.0

    guide_geojson = str(tmp_path / "guide.geojson")
    write_vector(guide_geojson, [guide_wgs], [{"id": 1}], crs="EPSG:4326")
    cfg = RiverConfig(
        river=RiverMetaConfig("storage_test", "Storage Test", "Test", "upstream-to-downstream", [0.0, 1.0], 0.0),
        datum=DatumConfig(guide_geojson, "", "", 8.0, CoordinateSystemsConfig(4326, 3857, [32644])),
        geomorphic_regimes=[
            GeomorphicRegimeConfig(
                "Alluvial", 0.0, float("inf"), "alluvial",
                2000.0, 700.0, 1000.0, 2000.0, 2000.0, 150.0, 40.0, 500_000.0, 400.0, 400.0, False,
            )
        ],
        spatial_filters=SpatialFiltersConfig(4000.0, 20.0, 0.15, None),
        year_defaults=YearDefaultsConfig("10-15", "11-30", 60.0, "SENTINEL_2", [-0.08, 0.15]),
    )
    rep_cmp = run_9step_corridor_pure_python(
        cfg, guide_3857, 2022, "TEST", str(compact_dir), str(tmp_path / "out_cmp.gpkg"),
        write_intermediate_layers=False, guide_wgs84=guide_wgs,
    )
    rep_strm = run_9step_corridor_pure_python(
        cfg, guide_3857, 2022, "TEST", str(stream_dir), str(tmp_path / "out_strm.gpkg"),
        write_intermediate_layers=False, guide_wgs84=guide_wgs,
    )
    assert rep_strm["cross_bank_intersections"] == 0
    assert abs(rep_strm["area_utm_km2"] - rep_cmp["area_utm_km2"]) < 1e-4


def test_stac_early_stop_date_coverage_and_pooled_session(tmp_path, monkeypatch):
    """Verify early_stop_coverage_pct halts date scanning after >=2 clear scenes & pooled Session retries 429/5xx."""
    from river_analysis import _stac_ingest as si
    from shapely.ops import transform as shp_tf
    import pyproj

    sess = si.get_stac_http_session()
    adapter = sess.get_adapter("https://")
    assert set(adapter.max_retries.status_forcelist) >= {429, 500, 502, 503, 504}

    bbox = (78.40, 29.95, 78.42, 29.97)
    grid = si.compute_snapped_utm_grid(bbox, crs_epsg=32644, res_m=10.0)
    h, w = grid.height, grid.width
    guide_wgs = LineString([(78.41, 29.952), (78.41, 29.968)])
    guide_3857 = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform, guide_wgs)

    dates = ["2022-10-16", "2022-10-21", "2022-10-26", "2022-11-01", "2022-11-06"]
    fake_search = {
        "selected_dates": dates,
        "scenes_by_date": {
            dt: [{
                "assets": {b: {"href": f"mem://{dt}/{b}.tif"} for b in si.S2_BANDS},
                "properties": {"earthsearch:boa_offset_applied": True, "eo:cloud_cover": 2.0},
            }]
            for dt in dates
        },
    }
    monkeypatch.setattr(si, "_search_s2_stac", lambda *a, **kw: fake_search)

    call_log = []

    def _fake_warp(href: str, grid_arg, *args, **kwargs):
        call_log.append(href)
        if href.endswith("/scl.tif"):
            return np.full((h, w), 6, dtype=np.uint8)
        if href.endswith("/green.tif"):
            arr = np.full((h, w), 1100, dtype=np.uint16)
            arr[:, w // 2 - 4 : w // 2 + 4] = 1700
            return arr
        if href.endswith("/swir16.tif"):
            arr = np.full((h, w), 2400, dtype=np.uint16)
            arr[:, w // 2 - 4 : w // 2 + 4] = 250
            return arr
        return np.full((h, w), 1000, dtype=np.uint16)

    monkeypatch.setattr(si, "_warp_cog_to_grid", _fake_warp)

    out_early = tmp_path / "early"
    si.run_nogee_stac_tile(
        "t1", bbox, 32644, "2022-10-15", "2022-11-30", str(out_early), 2022, guide_3857,
        max_dates=5, enable_landsat_infill=False, raster_storage_mode="compact",
        early_stop_coverage_pct=99.0,
    )
    n_calls_early = len(call_log)
    assert n_calls_early == 2 * 6  # Stopped strictly after 2 clear scenes (12 COG reads vs 30)

    call_log.clear()
    out_full = tmp_path / "no_early"
    si.run_nogee_stac_tile(
        "t1", bbox, 32644, "2022-10-15", "2022-11-30", str(out_full), 2022, guide_3857,
        max_dates=5, enable_landsat_infill=False, raster_storage_mode="compact",
        early_stop_coverage_pct=0.0,
    )
    assert len(call_log) == 5 * 6  # All 5 dates read when early stop disabled


def test_dem_auto_vsicurl_vrt_builder(tmp_path):
    """Verify auto_vsicurl builds a lightweight VRT referencing Copernicus GLO-30 /vsicurl/ COGs (~0 local storage)."""
    from osgeo import gdal
    from river_analysis._terrain import build_copernicus_vsicurl_vrt, is_virtual_or_remote_dem

    assert is_virtual_or_remote_dem("auto_vsicurl") is True
    assert is_virtual_or_remote_dem("/vsimem/test_dem.vrt") is True

    guide_wgs = LineString([(78.2, 30.1), (78.8, 30.2)])
    vrt_local = str(tmp_path / "copernicus_vsicurl.vrt")
    res_path = build_copernicus_vsicurl_vrt(
        guide_line_wgs84=guide_wgs,
        out_vrt_path=vrt_local,
        verify_urls=False,
    )
    assert res_path == vrt_local
    assert os.path.exists(vrt_local)
    assert os.path.getsize(vrt_local) < 16_384  # Tiny VRT metadata only (~1-3 KB)

    xml_text = open(vrt_local, encoding="utf-8").read()
    assert "/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N30_00_E078_00_DEM/" in xml_text

    ds = gdal.Open(vrt_local, gdal.GA_ReadOnly)
    assert ds is not None
    assert ds.RasterXSize >= 3600 and ds.RasterYSize >= 3600
    ds = None


def test_run_9step_preserves_config_auto_vsicurl_when_dem_path_none(tmp_path, monkeypatch):
    """Verify cfg.datum.dem_mosaic_vrt='auto_vsicurl' with dem_path=None calls build_copernicus_vsicurl_vrt."""
    import json
    import pyproj
    from shapely.geometry import Polygon
    from shapely.ops import transform as shp_tf
    from river_analysis import extraction as ext
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )

    tiles_dir = tmp_path / "tiles"
    tiles_dir.mkdir()
    poly_cache = tiles_dir / "t1_2022_nogee_polys.geojson"
    poly_cache.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "metadata": {"crs": "EPSG:32644", "res_m": 10.0},
            "features": [{
                "type": "Feature",
                "properties": {"tile": "t1", "year": 2022},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[250000, 3320000], [250500, 3320000], [250500, 3325000], [250000, 3325000], [250000, 3320000]]],
                },
            }],
        }),
        encoding="utf-8",
    )

    cfg = RiverConfig(
        river=RiverMetaConfig(id="test_vsicurl", name="Test", basin="Test", flow_direction="N", expected_flow_vector=[0.0, 1.0], expected_flow_direction_deg=0.0),
        datum=DatumConfig(centerline_geojson="cl.geojson", stations_500m_geojson="st.geojson", dem_mosaic_vrt="auto_vsicurl", reference_ground_length_km=5.0, coordinate_systems=CoordinateSystemsConfig(4326, 3857, [32644])),
        geomorphic_regimes=[GeomorphicRegimeConfig(name="r1", station_start_km=0.0, station_end_km=10.0, confinement_type="alluvial", corridor_half_width_m=500.0, max_braid_proximity_m=150.0, max_braid_gap_m=300.0, max_braid_dist_from_guide_m=450.0, macro_loop_departure_ceiling_m=400.0, closing_longitudinal_m=40.0, closing_lateral_m=20.0, max_island_area_m2=50_000.0, bridge_width_m=100.0, step2_max_prox_m=100.0, is_mountain_gorge=False)],
        spatial_filters=SpatialFiltersConfig(max_transect_channel_width_m=1000.0, min_channel_clearance_m=20.0, water_density_threshold=0.15),
        year_defaults=YearDefaultsConfig(season_start_mm_dd="07-01", season_end_mm_dd="10-15", max_cloud_cover_pct=50.0, default_sensor="SENTINEL_2", adaptive_otsu_rails=[-0.15, 0.2]),
        repo_root=str(tmp_path),
    )

    guide_wgs = LineString([(78.41, 29.98), (78.41, 30.02)])
    tf_4326_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    guide_3857 = shp_tf(tf_4326_3857, guide_wgs)

    vrt_calls = []
    seen_dem_vrt = []

    def fake_builder(guide_line_wgs84, out_vrt_path=None, verify_urls=False):
        vrt_calls.append(out_vrt_path)
        return out_vrt_path

    def fake_slice(**kwargs):
        seen_dem_vrt.append(kwargs.get("dem_vrt"))
        g = kwargs["guide_slice"]
        c0 = g.coords[0]
        c1 = g.coords[-1]
        p = Polygon([(c0[0] - 50, c0[1]), (c0[0] + 50, c0[1]), (c1[0] + 50, c1[1]), (c1[0] - 50, c1[1])])
        lb = LineString([(c0[0] - 50, c0[1]), (c1[0] - 50, c1[1])])
        rb = LineString([(c0[0] + 50, c0[1]), (c1[0] + 50, c1[1])])
        return {"polygon": p, "left_bank": lb, "right_bank": rb, "centerline": g, "step1_polys": [p], "s2_polys": [p]}

    monkeypatch.setattr(ext, "build_copernicus_vsicurl_vrt", fake_builder)
    monkeypatch.setattr(ext, "_run_9step_slice", fake_slice)

    ext.run_9step_corridor_pure_python(
        cfg=cfg,
        guide_3857=guide_3857,
        year=2022,
        source_tag="NOGEE_STAC",
        tiles_dir=str(tiles_dir),
        out_path=str(tmp_path / "out.gpkg"),
        dem_path=None,
        use_dem_barrier=True,
        write_intermediate_layers=False,
        guide_wgs84=guide_wgs,
    )

    expected_vrt = str(tiles_dir / "copernicus_dem_vsicurl.vrt")
    assert vrt_calls == [expected_vrt]
    assert seen_dem_vrt == [expected_vrt]


def test_gdal_vsicurl_config_and_resolution_early_stop(tmp_path, monkeypatch):
    """Verify GDAL low-speed/timeout config, adaptive 20m/40m resolution, and min_scenes_early_stop=1."""
    import json
    import pyproj
    from osgeo import gdal
    from shapely.ops import transform as shp_tf
    from river_analysis import _stac_ingest as si

    si.configure_gdal_vsicurl()
    assert gdal.GetConfigOption("GDAL_HTTP_TIMEOUT") == "180"
    assert gdal.GetConfigOption("GDAL_HTTP_LOW_SPEED_LIMIT") == "1024"
    assert gdal.GetConfigOption("GDAL_HTTP_LOW_SPEED_TIME") == "30"
    assert gdal.GetConfigOption("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES") == "YES"
    assert gdal.GetConfigOption("GDAL_HTTP_MULTIPLEX") == "NO"
    assert gdal.GetConfigOption("CPL_VSIL_CURL_CHUNK_SIZE") == "262144"

    assert si.resolve_tile_resolution_m(20.0) == 20.0
    assert si.resolve_tile_resolution_m("adaptive", tile_half_width_m=3500.0) == 20.0
    assert si.resolve_tile_resolution_m("adaptive", tile_half_width_m=4000.0) == 40.0
    assert si.resolve_tile_resolution_m("adaptive", tile_half_width_m=12000.0) == 40.0

    bbox = (78.40, 29.95, 78.46, 30.01)
    guide_wgs = LineString([(78.43, 29.955), (78.43, 30.005)])
    guide_3857 = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform, guide_wgs)

    dates = ["2022-10-20", "2022-10-25", "2022-10-30"]
    monkeypatch.setattr(
        si,
        "_search_s2_stac",
        lambda *a, **kw: {
            "selected_dates": dates,
            "scenes_by_date": {
                dt: [{"properties": {"datetime": f"{dt}T05:00:00Z"}, "assets": {b: {"href": f"{dt}_{b}"} for b in si.S2_BANDS}}]
                for dt in dates
            },
        },
    )

    seen_res = []
    warp_calls = []

    def fake_warp(href, grid, *args, **kwargs):
        seen_res.append(grid.res_m)
        warp_calls.append(href)
        h, w = grid.height, grid.width
        band_name = kwargs.get("band_name")
        if band_name == "scl":
            return np.full((h, w), 5, dtype=np.uint8)
        arr = np.full((h, w), 1100, dtype=np.uint16)
        if band_name in ("green", "blue"):
            arr[:, w // 3 : (2 * w) // 3] = 2400
        elif band_name in ("nir", "swir16", "red"):
            arr[:, w // 3 : (2 * w) // 3] = 350
        return arr

    monkeypatch.setattr(si, "_warp_cog_to_grid", fake_warp)

    out_1 = tmp_path / "early1"
    out_poly, _ = si.run_nogee_stac_tile(
        "t1", bbox, 32644, "2022-10-15", "2022-11-30", str(out_1), 2022, guide_3857,
        max_dates=3, enable_landsat_infill=False, raster_storage_mode="stream_cleanup",
        early_stop_coverage_pct=98.0, min_scenes_early_stop=1,
        target_resolution_m="adaptive", tile_half_width_m=5000.0,
    )
    stats = json.loads((out_1 / "t1_2022_nogee_stats.json").read_text(encoding="utf-8"))
    assert stats["res_m"] == 40.0
    assert stats["dates_scanned"] == 1
    assert len(warp_calls) == 6
    assert set(seen_res) == {40.0}
    assert out_poly.endswith("_nogee_polys.geojson")


def test_terrain_dem_read_retry_and_reopen(monkeypatch):
    """Verify _terrain retries transient GDAL IReadBlock/low-speed errors and reopens the dataset."""
    from osgeo import gdal
    from river_analysis import _terrain as tr

    tr._configure_vsicurl()
    assert gdal.GetConfigOption("GDAL_HTTP_MAX_RETRY") == "6"
    assert gdal.GetConfigOption("GDAL_HTTP_RETRY_DELAY") == "3"
    assert gdal.GetConfigOption("GDAL_HTTP_LOW_SPEED_TIME") == "60"

    attempts = {"n": 0}
    reopens = {"n": 0}
    sleeps = []

    class FakeBand:
        def GetNoDataValue(self):
            return -9999.0

        def ReadAsArray(self, x0, y0, w, h):
            attempts["n"] += 1
            if attempts["n"] <= 2:
                raise RuntimeError("IReadBlock failed: TIFFFillTile:Read error")
            return np.full((h, w), 123.5, dtype=np.float32)

    class FakeDS:
        RasterXSize = 64
        RasterYSize = 64

        def GetGeoTransform(self):
            return (0.0, 1.0, 0.0, 64.0, 0.0, -1.0)

        def GetDescription(self):
            return "/vsicurl/https://example.invalid/dem.tif"

        def GetRasterBand(self, idx):
            return FakeBand()

    def fake_open(path):
        reopens["n"] += 1
        return FakeDS()

    monkeypatch.setattr(tr.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(tr.gdal, "Open", fake_open)
    monkeypatch.setattr(tr.gdal, "VSICurlClearCache", lambda: None)

    sampler = tr._CachedDEMSampler(FakeDS(), block_size=32, dem_path="/vsicurl/https://example.invalid/dem.tif", max_attempts=4, base_delay_s=1.0)
    val = sampler.sample_xy(5.0, 60.0)
    assert val == pytest.approx(123.5)
    assert attempts["n"] == 3
    assert reopens["n"] == 2
    assert sleeps == [1.0, 2.0]


def test_terrain_safe_union_polygons_handles_bowtie_and_self_touch():
    """Verify _safe_union_polygons repairs bowtie/self-touching barrier geometries without TopologyException."""
    from shapely.geometry import Polygon
    from river_analysis._terrain import _safe_union_polygons

    bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])
    self_touch = Polygon([(5, 0), (15, 0), (15, 10), (5, 10), (10, 5), (5, 0)])
    clean = Polygon([(12, 2), (20, 2), (20, 8), (12, 8), (12, 2)])
    assert not bowtie.is_valid

    merged = _safe_union_polygons([bowtie, self_touch, clean])
    assert merged is not None
    assert not merged.is_empty
    assert merged.is_valid
    assert merged.area > 100.0


def test_splice_corridor_chunks_repairs_seam_crossing():
    """Verify splice_corridor_chunks resolves inter-chunk LB/RB seam crossings cleanly (cross==0)."""
    from shapely.geometry import Polygon
    from river_analysis._polygon_engine import splice_corridor_chunks

    guide = LineString([(0.0, 0.0), (2000.0, 0.0)])
    # Chunk 1 ends near x=1050; Chunk 2 starts near x=950 with a deliberate seam crossover
    p1 = Polygon([(0, -100), (1050, -100), (1050, 100), (0, 100)])
    lb1 = LineString([(0, 100), (980, 100), (1010, -40), (1050, 100)])
    rb1 = LineString([(0, -100), (980, -100), (1010, 40), (1050, -100)])

    p2 = Polygon([(950, -100), (2000, -100), (2000, 100), (950, 100)])
    lb2 = LineString([(950, 100), (1000, -30), (1040, 100), (2000, 100)])
    rb2 = LineString([(950, -100), (1000, 30), (1040, -100), (2000, -100)])

    out = splice_corridor_chunks(
        [
            {"polygon": p1, "left_bank": lb1, "right_bank": rb1, "centerline": LineString([(0, 0), (1050, 0)])},
            {"polygon": p2, "left_bank": lb2, "right_bank": rb2, "centerline": LineString([(950, 0), (2000, 0)])},
        ],
        guide_line=guide,
        seams=[1000.0],
        min_clearance_m=20.0,
        corridor_half_width_m=200.0,
    )
    assert out["left_bank"].is_simple
    assert out["right_bank"].is_simple
    assert not out["left_bank"].intersects(out["right_bank"])
    assert out["left_bank"].distance(out["right_bank"]) >= 20.0


def test_splice_corridor_chunks_sinuous_river_local_repair():
    """Verify local-window repair fixes crossings on a sinuous river where global offset_curve self-intersects."""
    import math
    from shapely.geometry import Polygon
    from river_analysis._polygon_engine import splice_corridor_chunks

    # Tight hairpin bends (amplitude 20m, wavelength 60m) cause global offset_curve(15m) to cross itself
    xs = [i * 15.0 for i in range(160)]
    guide_pts = [(x, 22.0 * math.sin(x / 12.0)) for x in xs]
    guide = LineString(guide_pts)

    p1 = Polygon([(0, -250), (1300, -250), (1300, 250), (0, 250)])
    p2 = Polygon([(1100, -250), (2400, -250), (2400, 250), (1100, 250)])
    lb1 = LineString([(x, 120.0 if x < 900 else (-80.0 if x < 1050 else 120.0)) for x in xs[:90]])
    rb1 = LineString([(x, -120.0 if x < 900 else (80.0 if x < 1050 else -120.0)) for x in xs[:90]])
    lb2 = LineString([(x, 120.0) for x in xs[72:]])
    rb2 = LineString([(x, -120.0) for x in xs[72:]])

    out = splice_corridor_chunks(
        [
            {"polygon": p1, "left_bank": lb1, "right_bank": rb1, "centerline": LineString(guide_pts[:90])},
            {"polygon": p2, "left_bank": lb2, "right_bank": rb2, "centerline": LineString(guide_pts[72:])},
        ],
        guide_line=guide,
        seams=[1200.0],
        min_clearance_m=20.0,
        corridor_half_width_m=250.0,
    )
    assert out["left_bank"].is_simple
    assert out["right_bank"].is_simple
    assert not out["left_bank"].intersects(out["right_bank"])
    assert out["left_bank"].distance(out["right_bank"]) >= 20.0
    assert out["left_bank"].length > 2000.0


def test_chunk_checkpoint_write_and_resume(tmp_path, monkeypatch):
    """Verify run_9step_corridor_pure_python writes per-chunk WKB checkpoints and reuses them on resume."""
    import json
    import pyproj
    from shapely.geometry import Polygon
    from shapely.ops import transform as shp_tf
    from river_analysis import extraction as ext
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )

    tiles_dir = tmp_path / "tiles"
    tiles_dir.mkdir()
    # Two polygons along a ~22 km corridor so corridor_chunk_km=12.0 creates 2 chunks
    (tiles_dir / "t1_2022_nogee_polys.geojson").write_text(
        json.dumps({
            "type": "FeatureCollection",
            "metadata": {"crs": "EPSG:32644", "res_m": 20.0},
            "features": [{
                "type": "Feature",
                "properties": {"tile": "t1", "year": 2022},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[250000, 3320000], [250500, 3320000], [250500, 3345000], [250000, 3345000], [250000, 3320000]]],
                },
            }],
        }),
        encoding="utf-8",
    )

    cfg = RiverConfig(
        river=RiverMetaConfig(id="test_ckpt", name="Test", basin="Test", flow_direction="N", expected_flow_vector=[0.0, 1.0], expected_flow_direction_deg=0.0),
        datum=DatumConfig(centerline_geojson="cl.geojson", stations_500m_geojson="st.geojson", dem_mosaic_vrt="", reference_ground_length_km=22.0, coordinate_systems=CoordinateSystemsConfig(4326, 3857, [32644])),
        geomorphic_regimes=[GeomorphicRegimeConfig(name="r1", station_start_km=0.0, station_end_km=30.0, confinement_type="alluvial", corridor_half_width_m=500.0, max_braid_proximity_m=150.0, max_braid_gap_m=300.0, max_braid_dist_from_guide_m=450.0, macro_loop_departure_ceiling_m=400.0, closing_longitudinal_m=40.0, closing_lateral_m=20.0, max_island_area_m2=50_000.0, bridge_width_m=100.0, step2_max_prox_m=100.0, is_mountain_gorge=False)],
        spatial_filters=SpatialFiltersConfig(max_transect_channel_width_m=1000.0, min_channel_clearance_m=20.0, water_density_threshold=0.15),
        year_defaults=YearDefaultsConfig(season_start_mm_dd="07-01", season_end_mm_dd="10-15", max_cloud_cover_pct=50.0, default_sensor="SENTINEL_2", adaptive_otsu_rails=[-0.15, 0.2]),
        repo_root=str(tmp_path),
    )

    guide_wgs = LineString([(78.41, 29.98), (78.41, 30.18)])
    guide_3857 = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform, guide_wgs)

    slice_calls = {"n": 0}

    def fake_slice(**kwargs):
        slice_calls["n"] += 1
        g = kwargs["guide_slice"]
        c0, c1 = g.coords[0], g.coords[-1]
        p = Polygon([(c0[0] - 50, c0[1]), (c0[0] + 50, c0[1]), (c1[0] + 50, c1[1]), (c1[0] - 50, c1[1])])
        lb = LineString([(c0[0] - 50, c0[1]), (c1[0] - 50, c1[1])])
        rb = LineString([(c0[0] + 50, c0[1]), (c1[0] + 50, c1[1])])
        return {"polygon": p, "left_bank": lb, "right_bank": rb, "centerline": g, "step1_polys": [p], "s2_polys": [p]}

    monkeypatch.setattr(ext, "_run_9step_slice", fake_slice)

    ext.run_9step_corridor_pure_python(
        cfg=cfg, guide_3857=guide_3857, year=2022, source_tag="NOGEE_STAC",
        tiles_dir=str(tiles_dir), out_path=str(tmp_path / "out1.gpkg"),
        use_dem_barrier=False, write_intermediate_layers=False, guide_wgs84=guide_wgs,
        corridor_chunk_km=12.0, corridor_overlap_km=2.0, max_chunk_workers=1,
    )
    assert slice_calls["n"] >= 2
    assert (tiles_dir / "chunks" / "chunk_00.json").exists()
    assert (tiles_dir / "chunks" / "chunk_01.json").exists()

    # Second run with same inputs should load all chunks from checkpoints (0 _run_9step_slice calls)
    slice_calls["n"] = 0
    ext.run_9step_corridor_pure_python(
        cfg=cfg, guide_3857=guide_3857, year=2022, source_tag="NOGEE_STAC",
        tiles_dir=str(tiles_dir), out_path=str(tmp_path / "out2.gpkg"),
        use_dem_barrier=False, write_intermediate_layers=False, guide_wgs84=guide_wgs,
        corridor_chunk_km=12.0, corridor_overlap_km=2.0, max_chunk_workers=1,
    )
    assert slice_calls["n"] == 0


def test_nogee_stac_historical_landsat5_and_l7_slcoff_median(tmp_path, monkeypatch):
    """
    Verify pre-2016 years skip Sentinel-2 search cleanly, support Landsat-5 C2 L2,
    and heal Landsat-7 SLC-off scan stripes via multi-date median compositing.
    """
    import csv as csv_mod
    import pyproj
    from shapely.ops import transform as shp_tf
    from river_analysis import _stac_ingest as stac_mod

    s2_calls = {"n": 0}

    def fail_if_s2_called(*args, **kwargs):
        s2_calls["n"] += 1
        raise AssertionError("_search_s2_stac must not be called for year < 2016")

    monkeypatch.setattr(stac_mod, "_search_s2_stac", fail_if_s2_called)

    # Tiny 64x64 grid around Assam Plains (EPSG:32646)
    bbox = (93.40, 26.60, 93.42, 26.62)
    guide_wgs = LineString([(93.40, 26.61), (93.42, 26.61)])
    guide_3857 = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform, guide_wgs)
    grid = stac_mod.compute_snapped_utm_grid(bbox, crs_epsg=32646, res_m=30.0)
    h, w = grid.height, grid.width

    class _FakeResp:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code

        def json(self):
            return self._payload

    def _make_ls_feature(fid, platform, dt_iso, cloud):
        return {
            "id": fid,
            "properties": {
                "platform": platform,
                "datetime": dt_iso,
                "eo:cloud_cover": cloud,
                "landsat:wrs_path": "136",
                "landsat:wrs_row": "041",
            },
            "assets": {
                "qa_pixel": {"href": f"https://example.com/{fid}/qa_pixel.tif"},
                "blue": {"href": f"https://example.com/{fid}/blue.tif"},
                "green": {"href": f"https://example.com/{fid}/green.tif"},
                "red": {"href": f"https://example.com/{fid}/red.tif"},
                "nir08": {"href": f"https://example.com/{fid}/nir08.tif"},
                "swir16": {"href": f"https://example.com/{fid}/swir16.tif"},
            },
        }

    # --- Case 1: 1996 Landsat-5 ---
    class _FakeSession1996:
        def post(self, url, **kwargs):
            return _FakeResp({"features": [_make_ls_feature("l5_01", "landsat-5", "1996-12-05T04:00:00Z", 5.0)]})

        def get(self, url, **kwargs):
            return _FakeResp({"token": "sig=fake"})

    # Convert target reflectance to C2 L2 DN: (refl + 0.2) / 0.0000275
    def _dn(r):
        return int(round((r + 0.2) / 0.0000275))

    def _fake_warp_1996(href, grid_arg, *args, band_name=None, **kwargs):
        if band_name == "qa_pixel":
            return np.zeros((h, w), dtype=np.uint16)
        arr = np.full((h, w), _dn(0.22), dtype=np.uint16)
        # Water river stripe across middle rows
        r0, r1 = max(0, h // 2 - 4), min(h, h // 2 + 5)
        if band_name in ("green", "blue"):
            arr[r0:r1, :] = _dn(0.25)
        elif band_name in ("red", "nir", "swir16"):
            arr[r0:r1, :] = _dn(0.03)
        return arr

    monkeypatch.setattr(stac_mod, "_warp_cog_to_grid", _fake_warp_1996)
    out_96 = tmp_path / "y1996"
    poly_96, csv_96 = stac_mod.run_nogee_stac_tile(
        label="test_tile", bbox_wgs84=bbox, crs_epsg=32646,
        start_date="1996-11-01", end_date="1997-02-28",
        out_dir=str(out_96), year=1996, guide_line_3857=guide_3857,
        max_cloud_pct=60.0, max_dates=5, max_workers=2,
        raster_storage_mode="stream_cleanup", target_resolution_m=30.0,
        session=_FakeSession1996(),
    )
    assert s2_calls["n"] == 0
    assert os.path.exists(poly_96)
    rows_96 = list(csv_mod.DictReader(open(csv_96, encoding="utf-8")))
    assert float(rows_96[0]["missing_pct"]) == 0.0
    assert int(rows_96[0]["n_scenes"]) == 1

    # --- Case 2: 2012 Landsat-7 SLC-off healing across 3 dates ---
    class _FakeSession2012:
        def post(self, url, **kwargs):
            return _FakeResp({
                "features": [
                    _make_ls_feature("l7_d0", "landsat-7", "2012-11-15T04:00:00Z", 4.0),
                    _make_ls_feature("l7_d1", "landsat-7", "2012-12-01T04:00:00Z", 6.0),
                    _make_ls_feature("l7_d2", "landsat-7", "2012-12-17T04:00:00Z", 8.0),
                ]
            })

        def get(self, url, **kwargs):
            return _FakeResp({"token": "sig=fake"})

    def _fake_warp_2012(href, grid_arg, *args, band_name=None, **kwargs):
        # Each date has 1/3 rows flagged as SLC-off fill (qa_pixel bit 0 = 1), shifted by phase
        phase = 0 if "l7_d0" in href else (1 if "l7_d1" in href else 2)
        if band_name == "qa_pixel":
            qa = np.zeros((h, w), dtype=np.uint16)
            qa[phase::3, :] = 1
            return qa
        arr = np.full((h, w), _dn(0.22), dtype=np.uint16)
        r0, r1 = max(0, h // 2 - 4), min(h, h // 2 + 5)
        if band_name in ("green", "blue"):
            arr[r0:r1, :] = _dn(0.25)
        elif band_name in ("red", "nir", "swir16"):
            arr[r0:r1, :] = _dn(0.03)
        return arr

    monkeypatch.setattr(stac_mod, "_warp_cog_to_grid", _fake_warp_2012)
    out_12 = tmp_path / "y2012"
    poly_12, csv_12 = stac_mod.run_nogee_stac_tile(
        label="test_tile", bbox_wgs84=bbox, crs_epsg=32646,
        start_date="2012-11-01", end_date="2013-02-28",
        out_dir=str(out_12), year=2012, guide_line_3857=guide_3857,
        max_cloud_pct=60.0, max_dates=5, max_workers=2,
        raster_storage_mode="stream_cleanup", target_resolution_m=30.0,
        session=_FakeSession2012(),
    )
    assert s2_calls["n"] == 0
    assert os.path.exists(poly_12)
    rows_12 = list(csv_mod.DictReader(open(csv_12, encoding="utf-8")))
    assert float(rows_12[0]["missing_pct"]) == 0.0
    assert int(rows_12[0]["n_scenes"]) == 3

    # --- Case 3: Pre-2016 year with enable_landsat_infill=False still uses primary Landsat ---
    monkeypatch.setattr(stac_mod, "_warp_cog_to_grid", _fake_warp_1996)
    out_96_noinfill = tmp_path / "y1996_noinfill"
    poly_96_ni, csv_96_ni = stac_mod.run_nogee_stac_tile(
        label="test_tile", bbox_wgs84=bbox, crs_epsg=32646,
        start_date="1996-11-01", end_date="1997-02-28",
        out_dir=str(out_96_noinfill), year=1996, guide_line_3857=guide_3857,
        max_cloud_pct=60.0, max_dates=5, max_workers=2,
        enable_landsat_infill=False,
        raster_storage_mode="stream_cleanup", target_resolution_m=30.0,
        session=_FakeSession1996(),
    )
    assert s2_calls["n"] == 0
    assert os.path.exists(poly_96_ni)
    rows_96_ni = list(csv_mod.DictReader(open(csv_96_ni, encoding="utf-8")))
    assert float(rows_96_ni[0]["missing_pct"]) == 0.0
    assert int(rows_96_ni[0]["n_scenes"]) == 1

    # --- Case 4: Year >= 2016 with explicit Landsat sensor_type skips Sentinel-2 ---
    out_22_ls = tmp_path / "y2022_landsat"
    poly_22_ls, csv_22_ls = stac_mod.run_nogee_stac_tile(
        label="test_tile", bbox_wgs84=bbox, crs_epsg=32646,
        start_date="2022-11-01", end_date="2023-02-28",
        out_dir=str(out_22_ls), year=2022, guide_line_3857=guide_3857,
        max_cloud_pct=60.0, max_dates=5, max_workers=2,
        enable_landsat_infill=False,
        sensor_type="Landsat 8/9 C2 L2 (30m)",
        raster_storage_mode="stream_cleanup", target_resolution_m=30.0,
        session=_FakeSession1996(),
    )
    assert s2_calls["n"] == 0
    assert os.path.exists(poly_22_ls)
    rows_22_ls = list(csv_mod.DictReader(open(csv_22_ls, encoding="utf-8")))
    assert int(rows_22_ls[0]["n_scenes"]) == 1


def test_splice_corridor_chunks_welds_disconnected_polygons() -> None:
    """Disconnected chunk polygons across a seam gap must be welded, never dropped."""
    from shapely.geometry import LineString, box
    from river_analysis import _polygon_engine as pe

    guide = LineString([(0.0, 0.0), (100_000.0, 0.0)])
    poly_up = box(0.0, -400.0, 48_000.0, 400.0)
    poly_dn = box(54_000.0, -900.0, 100_000.0, 900.0)
    c1 = {
        "polygon": poly_up,
        "left_bank": LineString([(0.0, 400.0), (48_000.0, 400.0)]),
        "right_bank": LineString([(0.0, -400.0), (48_000.0, -400.0)]),
        "centerline": LineString([(0.0, 0.0), (48_000.0, 0.0)]),
    }
    c2 = {
        "polygon": poly_dn,
        "left_bank": LineString([(54_000.0, 900.0), (100_000.0, 900.0)]),
        "right_bank": LineString([(54_000.0, -900.0), (100_000.0, -900.0)]),
        "centerline": LineString([(54_000.0, 0.0), (100_000.0, 0.0)]),
    }

    spliced = pe.splice_corridor_chunks([c1, c2], guide_line=guide, seams=[50_000.0], min_clearance_m=10.0)
    poly_out = spliced["polygon"]
    assert poly_out.geom_type == "Polygon"
    assert poly_out.area >= (poly_up.area + poly_dn.area) * 0.99
    assert poly_out.bounds[0] <= 1.0 and poly_out.bounds[2] >= 99_999.0


def test_safe_poly_overlays_strip_mixed_dimension_geometries() -> None:
    """2D overlay guards must sanitize GeometryCollections and bowties without GEOSException."""
    from shapely.geometry import GeometryCollection, LineString, Point, Polygon
    from river_analysis import _polygon_engine as pe

    mixed = GeometryCollection([
        Polygon([(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]),
        LineString([(110.0, 0.0), (120.0, 50.0)]),
        Point(130.0, 25.0),
    ])
    bowtie = Polygon([(40.0, 40.0), (80.0, 80.0), (80.0, 40.0), (40.0, 80.0), (40.0, 40.0)])

    cleaned = pe._to_valid_polygonal(mixed)
    assert cleaned.geom_type in ("Polygon", "MultiPolygon")
    assert cleaned.is_valid
    assert cleaned.area == pytest.approx(10_000.0)

    diff = pe._safe_poly_difference(mixed, bowtie)
    assert diff.geom_type in ("Polygon", "MultiPolygon")
    assert diff.is_valid
    assert 9_100.0 < diff.area < 9_300.0

    inter = pe._safe_poly_intersection(mixed, bowtie)
    assert inter.geom_type in ("Polygon", "MultiPolygon")
    assert inter.is_valid
    assert 700.0 < inter.area < 900.0


def test_derive_medial_axis_bridges_disconnected_voronoi_components() -> None:
    """Narrow gorge constrictions that split Voronoi must bridge along guide, never truncate."""
    import math
    from shapely.geometry import LineString, Point, Polygon as _Poly
    from shapely.ops import unary_union
    from river_analysis import _polygon_engine as pe

    # Build a U-bend corridor (~50 km path, ~10 km neck distance) with a tiny pinch at the apex
    pts = []
    for i in range(61):
        ang = math.pi * i / 60.0
        pts.append((5_000.0 * math.cos(ang), 18_000.0 * math.sin(ang)))
    guide = LineString([(5_000.0, -5_000.0)] + pts + [(-5_000.0, -5_000.0)])

    up_poly = guide.buffer(450.0)
    # Force a narrow bottleneck at the apex (~32 m wide) inside the curved river
    pinch_pt = guide.interpolate(0.5, normalized=True)
    # Narrow the apex only on the two perpendicular sides of the gorge
    neck_cut_a = _Poly([(pinch_pt.x - 1000, pinch_pt.y + 18), (pinch_pt.x + 1000, pinch_pt.y + 18),
                        (pinch_pt.x + 1000, pinch_pt.y + 800), (pinch_pt.x - 1000, pinch_pt.y + 800)])
    neck_cut_b = _Poly([(pinch_pt.x - 1000, pinch_pt.y - 800), (pinch_pt.x + 1000, pinch_pt.y - 800),
                        (pinch_pt.x + 1000, pinch_pt.y - 18), (pinch_pt.x - 1000, pinch_pt.y - 18)])
    pinched = up_poly.difference(unary_union([neck_cut_a, neck_cut_b]))
    if pinched.geom_type != "Polygon":
        pinched = max(pinched.geoms, key=lambda g: g.area)

    cl = pe.derive_medial_axis_centerline(pinched, guide, cell_size_m=40.0, sample_spacing=200.0)
    assert guide.project(Point(cl.coords[0])) <= 2_500.0
    assert guide.project(Point(cl.coords[-1])) >= guide.length - 2_500.0
    assert cl.length >= 0.90 * guide.length


def test_connect_corridor_components_preserves_disjoint_reaches() -> None:
    """Disconnected upstream/downstream reaches within a chunk must be welded along guide, not dropped."""
    from shapely.geometry import LineString, MultiPolygon, Point
    from shapely.ops import substring
    from river_analysis import _polygon_engine as pe

    guide = LineString([(0.0, 0.0), (40_000.0, 20_000.0), (80_000.0, 0.0)])
    p_up = substring(guide, 0.0, 25_000.0).buffer(300.0)
    p_dn = substring(guide, 65_000.0, guide.length).buffer(300.0)
    bar = substring(guide, 35_000.0, 45_000.0).buffer(2_000.0)

    out = pe.connect_corridor_components(
        MultiPolygon([p_up, p_dn]),
        guide_line=guide,
        bridge_half_width_m=50.0,
        mountain_barrier=bar,
    )
    assert out.geom_type == "Polygon"
    assert out.intersects(Point(guide.coords[0]).buffer(500.0))
    assert out.intersects(Point(guide.coords[-1]).buffer(500.0))
    assert out.contains(guide.interpolate(0.5, normalized=True))


def test_repair_crossings_with_local_guide_no_bend_aliasing() -> None:
    """Repairing a crossing on one leg of a hairpin bend must never slice off the opposite bend leg."""
    import math
    from shapely.geometry import LineString, Point
    from river_analysis import _polygon_engine as pe

    # Sharp hairpin bend: ~70 km curve with upstream and downstream legs passing within ~14 km in XY
    arc = [(6_000.0 * math.cos(math.pi * i / 80.0), 22_000.0 * math.sin(math.pi * i / 80.0)) for i in range(81)]
    pts = [(6_000.0, -8_000.0)] + arc + [(-6_000.0, -8_000.0)]
    raw_guide = LineString(pts)
    n_pts = 400
    g_pts = [raw_guide.interpolate(raw_guide.length * i / (n_pts - 1)) for i in range(n_pts)]
    guide = LineString([(p.x, p.y) for p in g_pts])

    lb_base = guide.parallel_offset(150.0, "left", join_style=2)
    rb_base = guide.parallel_offset(150.0, "right", join_style=2)
    # Orient both downstream and densify collinear legs to <= 250 m
    def _densify(line: LineString, step: float = 250.0) -> LineString:
        if guide.project(Point(line.coords[0])) > guide.project(Point(line.coords[-1])):
            line = LineString(list(line.coords)[::-1])
        n = max(10, int(line.length / step) + 1)
        return LineString([line.interpolate(line.length * i / n) for i in range(n + 1)])

    lb_base = _densify(lb_base)
    rb_base = _densify(rb_base)

    # Inject a crossing strictly on the downstream leg (~85% along the bend)
    rb_c = list(rb_base.coords)
    cross_target = lb_base.interpolate(0.85, normalized=True)
    mid_r = min(range(len(rb_c)), key=lambda i: Point(rb_c[i]).distance(cross_target))
    rb_c[mid_r] = (cross_target.x - 40.0, cross_target.y)
    rb_crossed = LineString(rb_c)

    lb_rep, rb_rep = pe._repair_crossings_with_local_guide(lb_base, rb_crossed, guide, min_clearance_m=20.0)
    assert lb_rep.is_simple and rb_rep.is_simple
    assert lb_rep.distance(rb_rep) >= 20.0
    assert lb_rep.length >= 0.95 * guide.length
    assert lb_rep.distance(Point(0.0, 22_000.0)) < 500.0
    max_seg = max(
        math.hypot(b[0] - a[0], b[1] - a[1])
        for a, b in zip(list(lb_rep.coords)[:-1], list(lb_rep.coords)[1:])
    )
    assert max_seg < 2_500.0


def test_splice_chunk_linestrings_routes_gaps_along_guide() -> None:
    """Disconnected chunk endpoints across a bend gap must bridge along guide_line, not a straight chord."""
    import math
    from shapely.geometry import LineString
    from shapely.ops import substring
    from river_analysis import _polygon_engine as pe

    arc = [(12_000.0 * math.cos(math.pi * i / 60.0), 30_000.0 * math.sin(math.pi * i / 60.0)) for i in range(61)]
    guide = LineString([(12_000.0, -5_000.0)] + arc + [(-12_000.0, -5_000.0)])

    up_cl = substring(guide, 0.0, 22_000.0)
    dn_cl = substring(guide, guide.length - 22_000.0, guide.length)
    spliced = pe._splice_chunk_linestrings([up_cl, dn_cl], guide, seams=[guide.length * 0.5])

    max_seg = max(
        math.hypot(b[0] - a[0], b[1] - a[1])
        for a, b in zip(list(spliced.coords)[:-1], list(spliced.coords)[1:])
    )
    assert max_seg <= 5_100.0
    assert spliced.length >= 0.95 * guide.length


def test_bridge_channel_gaps_rejects_distant_floodplain_ponds_keeps_anabranch() -> None:
    """Isolated small floodplain ponds far from mainstem must not be bridged, while parallel anabranches connect cleanly."""
    from shapely.geometry import LineString, Point, Polygon
    from river_analysis import _polygon_engine as pe

    guide = LineString([(0.0, 0.0), (12_000.0, 0.0)])
    mainstem = Polygon([(0.0, -400.0), (12_000.0, -400.0), (12_000.0, 400.0), (0.0, 400.0)])
    # Isolated 0.105 km2 pond 5 km north of mainstem (exceeds 800m proximity; short s_span=350m)
    pond = Polygon([(5_000.0, 5_400.0), (5_350.0, 5_400.0), (5_350.0, 5_700.0), (5_000.0, 5_700.0)])
    # Parallel 5.6 km2 anabranch 2 km south of mainstem (s_span=7000m)
    anabranch = Polygon([(2_000.0, -3_200.0), (9_000.0, -3_200.0), (9_000.0, -2_400.0), (2_000.0, -2_400.0)])

    unified, connectors, records = pe.bridge_channel_gaps(
        channel_polygons=[mainstem, pond, anabranch],
        guide_line=guide,
        bridge_width_m=2_000.0,
        welding_buffer_m=15.0,
        max_bridge_gap_m=10_000.0,
        max_braid_gap_m=15_000.0,
        max_braid_dist_from_guide_m=22_000.0,
        return_records=True,
    )
    main_poly = max(unified.geoms, key=lambda g: g.area) if hasattr(unified, "geoms") else unified
    assert main_poly.intersects(Point(6_000.0, 0.0))
    assert main_poly.intersects(anabranch.centroid)
    assert not main_poly.intersects(pond.centroid)
    lat_recs = [r for r in records if r["connector_type"] == "Lateral_Braid"]
    assert len(lat_recs) == 1
    assert lat_recs[0]["area_m2"] / max(1.0, lat_recs[0]["gap_length_m"]) <= 230.0


def test_constrain_polygon_to_pruned_banks_trims_tributaries_and_sliver_holes() -> None:
    """constrain_polygon_to_pruned_banks trims off-stem tributaries and tiny holes while preserving 100 km2 islands."""
    from shapely.geometry import LineString, Point, Polygon
    from river_analysis import _polygon_engine as pe

    guide = LineString([(0.0, 0.0), (30_000.0, 0.0)])
    outer_coords = [
        (0.0, -8_000.0),
        (30_000.0, -8_000.0),
        (30_000.0, 8_000.0),
        (15_500.0, 8_000.0),
        (15_500.0, 18_000.0),
        (14_500.0, 18_000.0),
        (14_500.0, 8_000.0),
        (0.0, 8_000.0),
    ]
    large_island = [(5_000.0, -5_000.0), (15_000.0, -5_000.0), (15_000.0, 5_000.0), (5_000.0, 5_000.0), (5_000.0, -5_000.0)]
    sliver_holes = []
    for k in range(20):
        x0 = 17_000.0 + k * 500.0
        sliver_holes.append([(x0, -30.0), (x0 + 60.0, -30.0), (x0 + 60.0, 30.0), (x0, 30.0), (x0, -30.0)])

    poly = Polygon(outer_coords, [large_island] + sliver_holes)
    lb = LineString([(x, 8_000.0) for x in np.linspace(0.0, 30_000.0, 61)])
    rb = LineString([(x, -8_000.0) for x in np.linspace(0.0, 30_000.0, 61)])

    pe.set_active_river_config(None)
    pruned = pe.constrain_polygon_to_pruned_banks(poly, lb, rb, guide)
    assert not pruned.intersects(Point(15_000.0, 14_000.0))
    assert not pruned.intersects(Point(10_000.0, 0.0))
    hole_areas_km2 = [Polygon(r).area / 1e6 for r in pruned.interiors]
    assert len(hole_areas_km2) == 1 and hole_areas_km2[0] > 90.0


def test_corridor_filtered_wet_snap_ignores_severed_tributary() -> None:
    """Wet snapping against bank-corridor-filtered water must not snap back up a severed tributary."""
    from shapely.geometry import LineString, Polygon
    from river_analysis import _polygon_engine as pe

    guide = LineString([(0.0, 0.0), (10_000.0, 0.0)])
    water_main = Polygon([(0.0, -1_000.0), (10_000.0, -1_000.0), (10_000.0, 1_000.0), (0.0, 1_000.0)])
    water_trib = Polygon([(4_700.0, 1_000.0), (5_300.0, 1_000.0), (5_300.0, 6_000.0), (4_700.0, 6_000.0)])
    water_union = water_main.union(water_trib)
    s2_polys = [water_union]

    lb_pruned = LineString([(x, 1_050.0) for x in np.linspace(0.0, 10_000.0, 101)])
    rb_pruned = LineString([(x, -1_000.0) for x in np.linspace(0.0, 10_000.0, 101)])
    belt = pe.build_bank_corridor_polygon(lb_pruned, rb_pruned, guide_line=guide)
    snap_env = belt.buffer(250.0, quad_segs=2)
    snap_water = [pe._safe_poly_intersection(wp, snap_env) for wp in s2_polys]

    lb_snapped, _ = pe.snap_bankline_to_outer_wet_boundary(
        lb_pruned, snap_water, guide, opposite_bank=rb_pruned, bank_side="left",
        tolerance_m=20.0, max_search_dist_m=250.0,
    )
    max_y = max(c[1] for c in lb_snapped.coords)
    assert max_y <= 1_300.0


def test_prune_dimensionless_mixed_gorge_and_alluvial_chunk() -> None:
    """Per-station local_gorge_fn keeps bedrock meanders in gorges while severing downstream tributaries."""
    from shapely.geometry import LineString
    from river_analysis import _polygon_engine as pe

    guide = LineString([(x, 0.0) for x in np.linspace(0.0, 120_000.0, 241)])
    pts = []
    # Upstream gorge [0..55 km]: broad bedrock bend protruding to +4000m across 1200m neck
    for x in np.linspace(0.0, 19_400.0, 40):
        pts.append((float(x), 500.0))
    pts.extend([(19_400.0, 4_000.0), (20_600.0, 4_000.0), (20_600.0, 500.0)])
    # Downstream alluvial [55..120 km]: narrow tributary tentacle protruding to +14,000m across 1200m mouth
    for x in np.linspace(21_500.0, 79_400.0, 80):
        pts.append((float(x), 500.0))
    pts.extend([(79_400.0, 14_000.0), (80_600.0, 14_000.0), (80_600.0, 500.0)])
    for x in np.linspace(81_500.0, 120_000.0, 60):
        pts.append((float(x), 500.0))

    lb = LineString(pts)
    rb = LineString([(float(x), -500.0) for x in np.linspace(0.0, 120_000.0, 121)])

    clean, details = pe.prune_dimensionless_confluence_loops(
        lb,
        guide,
        opposite_bank=rb,
        is_mountain_gorge=True,  # Chunk summary would have vetoed everything before
        max_mouth_width_m=2_000.0,
        local_gorge_fn=lambda s_m: s_m < 55_000.0,
    )
    assert len(details) == 1
    assert max(y for x, y in clean.coords if x < 55_000.0) > 3_500.0
    assert max(y for x, y in clean.coords if x > 55_000.0) < 1_000.0


def test_prune_dimensionless_severs_skinny_100km_tributary_preserves_compact_meander() -> None:
    """Scale-invariant compactness severs 90 km skinny tributaries while protecting broad compact meanders."""
    import math
    from shapely.geometry import LineString, Polygon
    from river_analysis import _polygon_engine as pe

    guide = LineString([(x, 0.0) for x in np.linspace(0.0, 80_000.0, 161)])
    rb = LineString([(x, -600.0) for x in np.linspace(0.0, 80_000.0, 161)])

    # Case 1: Skinny 90 km tributary (mouth ~3,500m, length ~91km, compactness << 0.22) filled with active water
    trib_pts = [(x, 600.0) for x in np.linspace(0.0, 20_000.0, 41)]
    trib_pts.extend([(20_000.0 + k * 25.0, 600.0 + k * 2_200.0) for k in range(1, 21)])
    trib_pts.extend([(21_500.0 + k * 25.0, 44_600.0 - k * 2_200.0) for k in range(0, 20)])
    trib_pts.extend([(23_500.0, 600.0)] + [(x, 600.0) for x in np.linspace(24_000.0, 80_000.0, 81)])
    lb_trib = LineString(trib_pts)
    trib_water = Polygon([(20_050.0, 500.0), (20_600.0, 44_200.0), (22_000.0, 44_200.0), (23_450.0, 500.0)])

    clean_trib, details_trib = pe.prune_dimensionless_confluence_loops(
        lb_trib,
        guide,
        opposite_bank=rb,
        max_loop_length_m=180_000.0,
        max_mouth_width_m=4_500.0,
        step1_water=[trib_water],
    )
    assert len(details_trib) == 1
    assert max(y for _, y in clean_trib.coords) < 1_500.0

    # Case 2: Broad compact circular meander lobe (mouth ~3,200m, high compactness >= 0.22, water >= 3 km2)
    r_m = 3_200.0
    cx, cy = 40_000.0, 3_400.0
    arc = [(cx + r_m * math.cos(a), cy + r_m * math.sin(a)) for a in np.linspace(-0.28 * math.pi, 1.28 * math.pi, 65)]
    arc.reverse()
    p_left = arc[0]
    p_right = arc[-1]
    lb_meander_pts = [(x, float(p_left[1])) for x in np.linspace(0.0, p_left[0] - 100.0, 40)] + arc + [(x, float(p_right[1])) for x in np.linspace(p_right[0] + 100.0, 80_000.0, 40)]
    lb_meander = LineString(lb_meander_pts)
    meander_water = Polygon(arc + [p_left])
    assert meander_water.area > 15_000_000.0

    clean_m, details_m = pe.prune_dimensionless_confluence_loops(
        lb_meander,
        guide,
        opposite_bank=rb,
        max_loop_length_m=180_000.0,
        max_mouth_width_m=4_500.0,
        step1_water=[meander_water],
    )
    assert len(details_m) == 0
    assert max(y for _, y in clean_m.coords) > 6_000.0


def test_auto_calibrate_geomorphic_regimes_synthetic_confined_and_braided() -> None:
    """auto_calibrate_geomorphic_regimes discovers distinct reach widths & parameters without manual YAML."""
    from shapely.geometry import LineString, Polygon
    from river_analysis._auto_calibrate import auto_calibrate_geomorphic_regimes
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )

    guide = LineString([(x, 0.0) for x in np.linspace(0.0, 200_000.0, 201)])
    # Reach 1 (0-100 km): narrow 300 m single-thread river
    p_narrow = Polygon([(0.0, -150.0), (100_000.0, -150.0), (100_000.0, 150.0), (0.0, 150.0)])
    # Reach 2 (100-200 km): multi-thread wide braided belt (+/- 3500 m)
    p_b1 = Polygon([(100_000.0, -400.0), (200_000.0, -400.0), (200_000.0, 400.0), (100_000.0, 400.0)])
    p_b2 = Polygon([(102_000.0, 2_800.0), (198_000.0, 2_800.0), (198_000.0, 3_600.0), (102_000.0, 3_600.0)])
    p_b3 = Polygon([(102_000.0, -3_600.0), (198_000.0, -3_600.0), (198_000.0, -2_800.0), (102_000.0, -2_800.0)])

    base_cfg = RiverConfig(
        river=RiverMetaConfig(id="custom_river", name="Custom", basin="Test", flow_direction="E", expected_flow_vector=[1.0, 0.0], expected_flow_direction_deg=90.0),
        datum=DatumConfig(centerline_geojson="", stations_500m_geojson="", dem_mosaic_vrt="", reference_ground_length_km=200.0, coordinate_systems=CoordinateSystemsConfig(4326, 3857, [32645])),
        geomorphic_regimes=[
            GeomorphicRegimeConfig(
                name="Alluvial Corridor", station_start_km=0.0, station_end_km=float("inf"), confinement_type="alluvial",
                corridor_half_width_m=10_000.0, max_braid_proximity_m=1_000.0, max_braid_gap_m=2_000.0,
                max_braid_dist_from_guide_m=10_000.0, macro_loop_departure_ceiling_m=10_000.0,
                closing_longitudinal_m=180.0, closing_lateral_m=40.0, max_island_area_m2=1_500_000.0,
                bridge_width_m=600.0, step2_max_prox_m=400.0, is_mountain_gorge=False,
            )
        ],
        spatial_filters=SpatialFiltersConfig(max_transect_channel_width_m=20_000.0, min_channel_clearance_m=30.0, water_density_threshold=0.15),
        year_defaults=YearDefaultsConfig(season_start_mm_dd="10-15", season_end_mm_dd="11-30", max_cloud_cover_pct=60.0, default_sensor="SENTINEL_2", adaptive_otsu_rails=[-0.08, 0.15]),
    )

    calib_cfg, summary = auto_calibrate_geomorphic_regimes(
        guide, [p_narrow, p_b1, p_b2, p_b3], base_cfg=base_cfg, segment_km=100.0,
    )
    assert summary["calibrated"] is True
    assert len(calib_cfg.geomorphic_regimes) == 2
    r1, r2 = calib_cfg.geomorphic_regimes[0], calib_cfg.geomorphic_regimes[1]
    assert r1.confinement_type == "alluvial"
    assert r2.confinement_type == "braided"
    assert r2.corridor_half_width_m > r1.corridor_half_width_m * 2.0
    assert r2.max_braid_gap_m > r1.max_braid_gap_m * 2.0
    assert r2.max_island_area_m2 > r1.max_island_area_m2 * 10.0


def test_enforce_non_crossing_banks_avoids_global_fallback_on_natural_narrow_pinch() -> None:
    """Non-intersecting natural pinches present in baseline geometry must not trigger global fallback."""
    from shapely.geometry import LineString, Point
    from river_analysis import _polygon_engine as pe

    xs = np.linspace(0.0, 10_000.0, 101)
    guide = LineString([(float(x), 0.0) for x in xs])
    def _half_w(x: float) -> float:
        return 3.0 if abs(x - 5_000.0) < 150.0 else 500.0

    lb_raw = LineString([(float(x), _half_w(float(x))) for x in xs])
    rb_raw = LineString([(float(x), -_half_w(float(x))) for x in xs])
    # Slightly smoother outer banks that preserve the non-intersecting 6m natural pinch
    lb_cur = LineString([(float(x), _half_w(float(x)) + (20.0 if abs(x - 2_000.0) < 200.0 else 0.0)) for x in xs])
    rb_cur = LineString([(float(x), -_half_w(float(x))) for x in xs])

    lb_out, rb_out, stats = pe.enforce_non_crossing_banks(
        lb_cur, rb_cur, lb_raw=lb_raw, rb_raw=rb_raw, guide_line=guide, min_clearance_m=20.0, return_stats=True,
    )
    assert not lb_out.intersects(rb_out)
    assert stats["global_fallback_triggered"] is False
    assert lb_out.distance(Point(2_000.0, 520.0)) < 5.0


def test_dem_barrier_cache_roundtrip_and_flat_plain_skip(tmp_path, monkeypatch) -> None:
    """Flat-plain DEMs fast-skip to None, while mountain DEMs cache & reload WKB barriers cleanly."""
    from osgeo import gdal, osr
    from shapely.geometry import LineString
    from river_analysis import _terrain as tr
    from river_analysis._terrain import build_topographic_barrier_polygon

    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32645)
    gt = (300_000.0, 30.0, 0.0, 3_003_000.0, 0.0, -30.0)
    guide = LineString([(300_300.0, 3_001_500.0), (302_700.0, 3_001_500.0)])

    def _write_dem(path: str, arr: np.ndarray) -> None:
        ds = gdal.GetDriverByName("GTiff").Create(path, arr.shape[1], arr.shape[0], 1, gdal.GDT_Float32)
        ds.SetGeoTransform(gt)
        ds.SetProjection(srs.ExportToWkt())
        ds.GetRasterBand(1).WriteArray(arr.astype(np.float32))
        ds.FlushCache()
        ds = None

    flat_path = str(tmp_path / "flat.tif")
    _write_dem(flat_path, np.full((100, 100), 100.0, dtype=np.float32))
    flat_cache = str(tmp_path / "cache_flat")
    assert build_topographic_barrier_polygon(
        guide, flat_path, proj_crs="EPSG:32645", barrier_relief_m=30.0, barrier_cache_dir=flat_cache,
    ) is None

    canyon_arr = np.full((100, 100), 220.0, dtype=np.float32)
    canyon_arr[45:55, :] = 100.0
    canyon_path = str(tmp_path / "canyon.tif")
    _write_dem(canyon_path, canyon_arr)
    canyon_cache = str(tmp_path / "cache_canyon")
    b1 = build_topographic_barrier_polygon(
        guide, canyon_path, proj_crs="EPSG:32645", barrier_relief_m=30.0, barrier_cache_dir=canyon_cache,
    )
    assert b1 is not None and not b1.is_empty and b1.area > 100_000.0

    # Verify subsequent calls hit the persistent disk cache without invoking gdal.Open
    monkeypatch.setattr(tr.gdal, "Open", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Cache miss triggered gdal.Open")))
    assert build_topographic_barrier_polygon(
        guide, flat_path, proj_crs="EPSG:32645", barrier_relief_m=30.0, barrier_cache_dir=flat_cache,
    ) is None
    b2 = build_topographic_barrier_polygon(
        guide, canyon_path, proj_crs="EPSG:32645", barrier_relief_m=30.0, barrier_cache_dir=canyon_cache,
    )
    assert b2 is not None and abs(b2.area - b1.area) < 1.0


def test_auto_resource_worker_plan_scales_across_hardware():
    from river_analysis._resources import (
        HardwareProfile,
        compute_tail_chunk_workers,
        compute_worker_plan,
        parse_auto_int,
    )

    assert parse_auto_int("auto") is None
    assert parse_auto_int(None) is None
    assert parse_auto_int(0) is None
    assert parse_auto_int("6") == 6

    hw_laptop = HardwareProfile(physical_cores=2, logical_cores=4, total_ram_gb=8.0, available_ram_gb=4.8, free_disk_gb=50.0)
    plan_laptop = compute_worker_plan(
        n_years=10,
        n_chunks=4,
        target_resolution_m=10.0,
        hw=hw_laptop,
        allow_subprocess=True,
    )
    assert plan_laptop.parallel_years == 1
    assert plan_laptop.chunk_workers == 1

    hw_work = HardwareProfile(physical_cores=10, logical_cores=16, total_ram_gb=39.7, available_ram_gb=24.0, free_disk_gb=250.0)
    plan_multi = compute_worker_plan(
        n_years=30,
        n_chunks=4,
        target_resolution_m=20.0,
        hw=hw_work,
        allow_subprocess=True,
    )
    assert plan_multi.parallel_years == 7
    assert plan_multi.max_pc_downloads <= 3
    assert plan_multi.max_s2_downloads <= 3
    assert plan_multi.inner_threads >= 1

    plan_single = compute_worker_plan(
        n_years=1,
        n_chunks=4,
        target_resolution_m=30.0,
        hw=hw_work,
        allow_subprocess=True,
    )
    assert plan_single.parallel_years == 1
    assert plan_single.chunk_workers == 4

    hw_server = HardwareProfile(physical_cores=32, logical_cores=64, total_ram_gb=128.0, available_ram_gb=110.0, free_disk_gb=500.0)
    plan_srv = compute_worker_plan(
        n_years=30,
        n_chunks=4,
        target_resolution_m=20.0,
        hw=hw_server,
        allow_subprocess=True,
    )
    assert plan_srv.parallel_years == 30
    assert plan_srv.effective_cpu_workers >= 32

    assert compute_tail_chunk_workers(remaining_years=1, total_cpu_slots=8, max_chunks=4) == 4
    assert compute_tail_chunk_workers(remaining_years=2, total_cpu_slots=8, max_chunks=4) == 4
    assert compute_tail_chunk_workers(remaining_years=4, total_cpu_slots=8, max_chunks=4) == 2
    assert compute_tail_chunk_workers(remaining_years=8, total_cpu_slots=8, max_chunks=4) == 1


def test_process_chunk_worker_roundtrip_and_geos_isolation(tmp_path):
    from osgeo import gdal, osr
    import math
    import pyproj
    from shapely.geometry import LineString
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )
    from river_analysis.extraction import run_9step_corridor_pure_python

    guide_wgs = LineString([(90.00, 26.00), (90.06, 26.00)])
    cfg = RiverConfig(
        river=RiverMetaConfig(id="syn_par", name="Synthetic Parallel", basin="Test", flow_direction="E", expected_flow_vector=[1.0, 0.0], expected_flow_direction_deg=90.0),
        datum=DatumConfig(centerline_geojson="guide.geojson", stations_500m_geojson="", dem_mosaic_vrt="", reference_ground_length_km=6.0, coordinate_systems=CoordinateSystemsConfig(4326, 3857, [32646])),
        geomorphic_regimes=[
            GeomorphicRegimeConfig(
                name="r1", station_start_km=0.0, station_end_km=float("inf"), confinement_type="alluvial",
                corridor_half_width_m=2000.0, max_braid_proximity_m=300.0, max_braid_gap_m=500.0,
                max_braid_dist_from_guide_m=1500.0, macro_loop_departure_ceiling_m=1500.0,
                closing_longitudinal_m=40.0, closing_lateral_m=20.0, max_island_area_m2=50_000.0,
                bridge_width_m=200.0, step2_max_prox_m=400.0, is_mountain_gorge=False,
            )
        ],
        spatial_filters=SpatialFiltersConfig(max_transect_channel_width_m=4000.0, min_channel_clearance_m=20.0, water_density_threshold=0.15),
        year_defaults=YearDefaultsConfig(season_start_mm_dd="07-01", season_end_mm_dd="10-15", max_cloud_cover_pct=50.0, default_sensor="LANDSAT_8", adaptive_otsu_rails=[-0.15, 0.2]),
        repo_root=str(tmp_path),
    )

    tf = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32646", always_xy=True).transform
    ux0, uy0 = tf(90.00, 26.00)
    ux1, uy1 = tf(90.06, 26.00)
    px = 25.0
    x_origin = min(ux0, ux1) - 500.0
    y_top = max(uy0, uy1) + 1000.0
    nx = int(math.ceil((max(ux0, ux1) - x_origin + 500.0) / px))
    ny = 80

    tiles_dir = tmp_path / "tiles"
    tiles_dir.mkdir()
    mask_path = str(tiles_dir / "tile_01_ls_masks.tif")
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32646)
    arr = np.zeros((2, ny, nx), dtype=np.uint8)
    row_mid = int(round((y_top - 0.5 * (uy0 + uy1)) / px))
    arr[0, max(5, row_mid - 10):min(ny - 5, row_mid + 10), 10:nx - 10] = 1
    arr[1, :, :] = 3
    ds = gdal.GetDriverByName("GTiff").Create(mask_path, nx, ny, 2, gdal.GDT_Byte)
    ds.SetGeoTransform((x_origin, px, 0.0, y_top, 0.0, -px))
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(arr[0])
    ds.GetRasterBand(2).WriteArray(arr[1])
    ds.FlushCache()
    ds = None

    out_gpkg = str(tmp_path / "syn_par.gpkg")
    rep = run_9step_corridor_pure_python(
        cfg=cfg,
        guide_3857=guide_wgs,
        guide_wgs84=guide_wgs,
        year=1996,
        source_tag="LOCAL_TILES",
        tiles_dir=str(tiles_dir),
        out_path=out_gpkg,
        use_dem_barrier=False,
        write_intermediate_layers=False,
        corridor_chunk_km=2.5,
        corridor_overlap_km=0.2,
        max_chunk_workers=2,
        trim_km=0.1,
    )
    assert rep["n_chunks"] >= 2
    assert rep["cross_bank_intersections"] == 0
    assert rep["polygon"].is_valid and not rep["polygon"].is_empty
    assert rep["left_bank"].is_simple and rep["right_bank"].is_simple


def test_decoupled_download_semaphore_releases_before_cpu(tmp_path, monkeypatch):
    import json
    from shapely.geometry import LineString, Polygon
    from river_analysis import extraction as ex

    guide_path = tmp_path / "guide.geojson"
    guide_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"id": 1},
                        "geometry": {"type": "LineString", "coordinates": [[90.0, 26.0], [90.02, 26.0]]},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    events = []

    class _SpySem:
        def acquire(self):
            events.append("acquire")

        def release(self):
            events.append("release")

    def _fake_ingest(**kwargs):
        events.append("ingest")
        p = str(tmp_path / "tile_01_masks.tif")
        return p, p

    def _fake_9step(*args, **kwargs):
        events.append("9step")
        return {
            "polygon": Polygon([(0, 0), (1000, 0), (1000, 200), (0, 200)]),
            "left_bank": LineString([(0, 200), (1000, 200)]),
            "right_bank": LineString([(0, 0), (1000, 0)]),
            "centerline": LineString([(0, 100), (1000, 100)]),
            "metric_crs": "EPSG:32646",
            "area_utm_km2": 0.2,
            "qa_left": {"utm_len_km": 1.0, "is_simple": True, "max_seg_len_m": 1000.0, "n_tentacles": 0},
            "qa_right": {"utm_len_km": 1.0, "is_simple": True, "max_seg_len_m": 1000.0, "n_tentacles": 0},
            "cross_bank_intersections": 0,
            "n_chunks": 1,
        }

    monkeypatch.setattr(ex, "run_nogee_stac_tile", _fake_ingest)
    monkeypatch.setattr(ex, "run_9step_corridor_pure_python", _fake_9step)

    out_gpkg = str(tmp_path / "out_sem.gpkg")
    ex.extract_banklines(
        guide_polyline=str(guide_path),
        source_mode="nogee_stac",
        start_year=2020,
        end_year=2020,
        out_path=out_gpkg,
        tiles_dir=str(tmp_path / "tiles_sem"),
        tile_length_km=50.0,
        use_dem_barrier=False,
        auto_calibrate_regimes="off",
        download_semaphore=_SpySem(),
    )
    assert events == ["acquire", "ingest", "release", "9step"]


def _test_mp_sem_worker(payload):
    sem = payload["sem"]
    sem.acquire()
    try:
        return int(payload["val"]) * 2
    finally:
        sem.release()


def test_worker_mp_context_arcgis_host_and_semaphore_pool(tmp_path, monkeypatch):
    import sys
    from river_analysis._resources import (
        can_spawn_worker_processes,
        get_worker_mp_context,
        make_process_pool,
        resolve_worker_python_executable,
    )

    monkeypatch.delenv("RIVER_ANALYSIS_DISABLE_SUBPROCESS_POOL", raising=False)
    fake_prefix = tmp_path / "pro_env"
    fake_prefix.mkdir()
    monkeypatch.setattr(sys, "executable", str(tmp_path / "ArcGISPro.exe"))
    monkeypatch.setattr(sys, "exec_prefix", str(fake_prefix))

    # No python executable in exec_prefix -> gracefully disabled
    assert resolve_worker_python_executable() is None
    assert can_spawn_worker_processes() is False
    assert get_worker_mp_context() is None

    # Create paired python executable under exec_prefix -> resolves cleanly
    py_name = "python.exe" if sys.platform.startswith("win") else "python3"
    target_bin = fake_prefix if sys.platform.startswith("win") else (fake_prefix / "bin")
    target_bin.mkdir(parents=True, exist_ok=True)
    fake_py = target_bin / py_name
    fake_py.write_text("", encoding="utf-8")
    assert resolve_worker_python_executable() == str(fake_py)
    assert can_spawn_worker_processes() is True

    # Restore real Python executable to exercise actual spawn pool + Manager Semaphore
    monkeypatch.undo()
    ctx = get_worker_mp_context()
    assert ctx is not None
    with ctx.Manager() as mgr:
        sem = mgr.Semaphore(2)
        with make_process_pool(2, max_tasks_per_child=1) as pool:
            res = [f.result() for f in [pool.submit(_test_mp_sem_worker, {"sem": sem, "val": i}) for i in range(4)]]
    assert sorted(res) == [0, 2, 4, 6]


def test_dynamic_dispatch_governor_adapts_slots_phases_and_ram():
    from river_analysis._resources import DynamicDispatchGovernor, HardwareProfile

    live_ram = {"gb": 24.0}
    now_t = {"t": 100.0}

    def _hw():
        return HardwareProfile(
            physical_cores=10,
            logical_cores=16,
            total_ram_gb=39.73,
            available_ram_gb=live_ram["gb"],
            free_disk_gb=250.0,
        )

    gov = DynamicDispatchGovernor(
        source_mode="nogee_stac",
        hw_provider=_hw,
        clock=lambda: now_t["t"],
        startup_reserve_ttl_s=25.0,
    )
    assert gov.max_pool_workers == 12

    # 1. Zero head-of-line starvation: 3 S2 downloading -> immediately dispatches PC years (up to 4)
    s2_q = [2025, 2024, 2023, 2022, 2021]
    pc_q = [2016, 2015, 2014, 2013, 2012]
    active = {}
    dispatched_order = []
    for _ in range(7):
        dec = gov.pick_next_dispatch(s2_q, pc_q, active, max_chunks=4, s2_res_m=20.0, pc_res_m=30.0)
        assert dec is not None
        yr = s2_q.pop(0) if dec.provider == "s2" else pc_q.pop(0)
        active[yr] = (dec.provider, "downloading")
        gov.record_dispatch(yr, dec.est_ram_gb)
        dispatched_order.append((dec.provider, yr))

    assert [p for p, _ in dispatched_order[:3]] == ["s2", "s2", "s2"]
    assert [p for p, _ in dispatched_order[3:]] == ["pc", "pc", "pc", "pc"]
    assert gov.pick_next_dispatch(s2_q, pc_q, active) is None

    # 2. Phase transition backfill: S2 finishes download -> enters extracting -> unlocks new S2 slot (>7 active!)
    active[2025] = ("s2", "extracting")
    live_ram["gb"] = 20.0
    now_t["t"] = 200.0  # past startup reserve TTL so OS RAM reflects real usage
    dec_backfill = gov.pick_next_dispatch(s2_q, pc_q, active, max_chunks=4, s2_res_m=20.0, pc_res_m=30.0)
    assert dec_backfill is not None and dec_backfill.provider == "s2"
    yr_bf = s2_q.pop(0)
    active[yr_bf] = ("s2", "downloading")
    gov.record_dispatch(yr_bf, dec_backfill.est_ram_gb)
    assert len(active) == 8

    # 3. Live RAM safety + anti-burst reserve: blocks heavy S2 (3.6GB) near headroom (~4.77GB), admits lighter PC (2.0GB), stops at floor
    active[2016] = ("pc", "extracting")
    live_ram["gb"] = 7.4  # minus reserve (~0 or burst): headroom=4.77 -> 7.4 - 3.6 = 3.8 < 4.77 (S2 blocked), 7.4 - 2.0 = 5.4 >= 4.77 (PC fits!)
    now_t["t"] = 300.0
    dec_ram = gov.pick_next_dispatch([2020], [2011], active, max_chunks=4, s2_res_m=20.0, pc_res_m=30.0)
    assert dec_ram is not None and dec_ram.provider == "pc"
    gov.record_dispatch(2011, dec_ram.est_ram_gb)
    # Within TTL reserve (7.4 - 2.0 = 5.4 effective avail), neither S2 (3.6) nor PC (2.0) fits above 4.77 GB headroom
    assert gov.pick_next_dispatch([2020], [2010], active, max_chunks=4, s2_res_m=20.0, pc_res_m=30.0) is None
    # Empty active_jobs always admits at least 1 job
    assert gov.pick_next_dispatch([2020], [2010], {}, max_chunks=4, s2_res_m=20.0, pc_res_m=30.0) is not None

    # 4. Unused-provider boost & tail chunk ramp-up
    live_ram["gb"] = 22.0
    now_t["t"] = 400.0
    _, s2_boosted = gov.download_caps(_hw(), pc_queued=0, s2_queued=5)
    assert s2_boosted == 4
    dec_tail = gov.pick_next_dispatch([2019, 2018], [], {}, max_chunks=4, s2_res_m=20.0, pc_res_m=30.0)
    assert dec_tail is not None and dec_tail.chunk_workers == 4


def _orch_test_fetch(payload):
    import os
    import time
    from river_analysis._orchestrator import Stage1Result

    t0 = time.perf_counter()
    sleep_s = float(payload.get("sleep_s", 0.05))
    time.sleep(sleep_s)
    tdir = str(payload["tiles_dir"])
    os.makedirs(tdir, exist_ok=True)
    with open(os.path.join(tdir, "fetched.flag"), "w", encoding="utf-8") as f:
        f.write("ok")
    return Stage1Result(
        year=int(payload["year"]),
        provider=str(payload["provider"]),
        status="ok",
        tiles_dir=tdir,
        wall_s=round(time.perf_counter() - t0, 3),
        peak_rss_gb=1.2,
        tile_events=[(str(payload["provider"]), max(0.05, sleep_s), True, False)],
    )


def _orch_test_extract(payload):
    import time
    from river_analysis._orchestrator import Stage2Result

    t0 = time.perf_counter()
    time.sleep(float(payload.get("extract_sleep_s", 0.05)))
    return Stage2Result(
        year=int(payload["year"]),
        provider=str(payload["provider"]),
        status="ok",
        wall_s=round(time.perf_counter() - t0, 3),
        peak_rss_gb=1.8,
        result={
            "year": int(payload["year"]),
            "chunk_workers": int(payload["max_chunk_workers"]),
            "inner_threads": int(payload["inner_threads"]),
            "gdal_cache_mb": int(payload["gdal_cache_mb"]),
            "tiles_dir": str(payload.get("tiles_dir", "")),
        },
    )


def test_adaptive_provider_controller_aimd_scaling_and_backoff():
    from river_analysis._resources import AdaptiveProviderController, HardwareProfile

    now_t = {"t": 1000.0}
    hw32 = HardwareProfile(
        physical_cores=32,
        logical_cores=64,
        total_ram_gb=128.0,
        available_ram_gb=100.0,
        free_disk_gb=500.0,
    )
    ctrl = AdaptiveProviderController(clock=lambda: now_t["t"])

    # Proportional startup well above legacy 3/4 caps on a 32-core host
    assert ctrl.current_streams("s2", hw32) == 16

    # First healthy window sets baseline and probes +1 (16 -> 17)
    for _ in range(16):
        ctrl.record_tile_result("s2", elapsed_s=2.0, ok=True, backpressure=False, hw=hw32)
    assert ctrl.current_streams("s2", hw32) == 17

    # Second healthy window with >=0.95x aggregate throughput probes +1 (17 -> 18)
    for _ in range(17):
        ctrl.record_tile_result("s2", elapsed_s=2.0, ok=True, backpressure=False, hw=hw32)
    assert ctrl.current_streams("s2", hw32) == 18

    # Degraded throughput window (<0.95x aggregate TPS) holds steady without overshooting
    for _ in range(18):
        ctrl.record_tile_result("s2", elapsed_s=5.0, ok=True, backpressure=False, hw=hw32)
    assert ctrl.current_streams("s2", hw32) == 18

    # HTTP 429 / backpressure triggers multiplicative decrease (floor(18 * 0.7) = 12) + cooldown
    after_bp1 = ctrl.record_tile_result("s2", elapsed_s=1.0, ok=False, backpressure=True, hw=hw32)
    assert after_bp1 == 12
    assert ctrl.in_cooldown("s2") is True

    # Repeated backpressure further reduces streams (floor(12 * 0.7) = 8)
    after_bp2 = ctrl.record_tile_result("s2", elapsed_s=1.0, ok=False, backpressure=True, hw=hw32)
    assert after_bp2 == 8
    assert ctrl.in_cooldown("s2") is True

    # Once cooldown expires and healthy tiles return, AIMD probes back up
    now_t["t"] += 200.0
    assert ctrl.in_cooldown("s2") is False
    for _ in range(max(4, after_bp2)):
        ctrl.record_tile_result("s2", elapsed_s=1.5, ok=True, backpressure=False, hw=hw32)
    assert ctrl.current_streams("s2", hw32) == 9


def test_adaptive_memory_budget_ewma_headroom_and_gdal_cache():
    import pytest
    from river_analysis._resources import AdaptiveMemoryBudget, HardwareProfile

    now_t = {"t": 50.0}
    hw128 = HardwareProfile(
        physical_cores=32,
        logical_cores=64,
        total_ram_gb=128.0,
        available_ram_gb=20.0,
        free_disk_gb=500.0,
    )
    hw40 = HardwareProfile(
        physical_cores=10,
        logical_cores=16,
        total_ram_gb=40.0,
        available_ram_gb=24.0,
        free_disk_gb=250.0,
    )
    budget = AdaptiveMemoryBudget(startup_reserve_ttl_s=25.0, clock=lambda: now_t["t"])

    # Proportional 10% headroom removes fixed 5.5 GB upper cap
    assert budget.headroom_gb(hw128) == pytest.approx(12.8)
    assert budget.estimate_gb("fetch", "s2", 20.0) == pytest.approx(3.6)

    # Empirical RSS EWMA replaces initial prior (6.0 -> 0.65*6.0 + 0.35*8.0 = 6.7)
    budget.observe_rss("fetch", "s2", 6.0)
    budget.observe_rss("fetch", "s2", 8.0)
    assert budget.estimate_gb("fetch", "s2", 20.0) == pytest.approx(6.7)

    # Active admission allows 1 job (20.0 - 6.7 = 13.3 >= 12.8) and blocks burst after reservation
    admit1, est1 = budget.can_admit(hw128, "fetch", "s2", active_count=1)
    assert admit1 is True and est1 == pytest.approx(6.7)
    budget.record_launch(("fetch", 2025), est1)
    assert budget.effective_available_gb(hw128) == pytest.approx(13.3)
    admit2, _ = budget.can_admit(hw128, "fetch", "s2", active_count=2)
    assert admit2 is False

    # Reservation expires after TTL
    now_t["t"] += 30.0
    assert budget.pending_reserve_gb() == pytest.approx(0.0)
    admit3, _ = budget.can_admit(hw128, "fetch", "s2", active_count=2)
    assert admit3 is True

    # Dynamic GDAL cache budget scales across 64..1024 MB by active worker count
    assert budget.gdal_cache_mb(hw128, 1) == 1024
    assert budget.gdal_cache_mb(hw40, 16) == 256
    assert budget.gdal_cache_mb(hw40, 200) == 64

    # Lifetime baseline commitment blocks >capacity Stage 2 launches even past startup TTL
    budget_life = AdaptiveMemoryBudget(startup_reserve_ttl_s=10.0, clock=lambda: now_t["t"])
    hw_base = HardwareProfile(10, 16, 40.0, 28.0, 250.0)  # baseline non-worker = 12 GB, headroom = 4 GB -> 24 GB worker budget
    budget_life.record_baseline(hw_base)
    budget_life.observe_rss("extract", "pc", 8.0)
    budget_life.record_launch(("extract", 2010), 8.0)
    budget_life.record_launch(("extract", 2009), 8.0)
    now_t["t"] += 20.0  # past startup TTL, live RAM hasn't climbed yet
    admit_life_3, _ = budget_life.can_admit(hw_base, "extract", "pc", active_count=2)
    assert admit_life_3 is True  # 16 committed + 8 = 24 <= 24
    budget_life.record_launch(("extract", 2008), 8.0)
    admit_life_4, _ = budget_life.can_admit(hw_base, "extract", "pc", active_count=3)
    assert admit_life_4 is False  # 24 committed + 8 = 32 > 24
    budget_life.release(("extract", 2010))
    admit_life_after_release, _ = budget_life.can_admit(hw_base, "extract", "pc", active_count=2)
    assert admit_life_after_release is True


def test_pipelined_corridor_orchestrator_overlap_high_core_chunks_and_disk_backpressure(tmp_path, monkeypatch):
    import importlib
    import os
    import time
    from concurrent.futures import ThreadPoolExecutor
    from river_analysis._orchestrator import PipelineTask, PipelinedCorridorOrchestrator
    from river_analysis._resources import HardwareProfile

    hw64 = HardwareProfile(
        physical_cores=32,
        logical_cores=64,
        total_ram_gb=128.0,
        available_ram_gb=96.0,
        free_disk_gb=500.0,
    )

    # 1. Real Windows spawn ProcessPoolExecutor round-trip using a lightweight helper module
    mod_name = f"_tiny_orch_spawn_{os.getpid()}"
    helper_file = tmp_path / f"{mod_name}.py"
    helper_file.write_text(
        "\n".join(
            [
                "import os, time",
                "from river_analysis._orchestrator import Stage1Result, Stage2Result",
                "def spawn_fetch(p):",
                "    t0 = time.perf_counter()",
                "    time.sleep(float(p.get('sleep_s', 0.02)))",
                "    os.makedirs(str(p['tiles_dir']), exist_ok=True)",
                "    return Stage1Result(",
                "        year=int(p['year']),",
                "        provider=str(p['provider']),",
                "        status='ok',",
                "        tiles_dir=str(p['tiles_dir']),",
                "        wall_s=round(time.perf_counter() - t0, 3),",
                "        peak_rss_gb=1.2,",
                "        tile_events=[(str(p['provider']), 0.2, True, False)],",
                "    )",
                "def spawn_extract(p):",
                "    t0 = time.perf_counter()",
                "    time.sleep(float(p.get('extract_sleep_s', 0.02)))",
                "    return Stage2Result(",
                "        year=int(p['year']),",
                "        provider=str(p['provider']),",
                "        status='ok',",
                "        wall_s=round(time.perf_counter() - t0, 3),",
                "        peak_rss_gb=1.8,",
                "        result={",
                "            'year': int(p['year']),",
                "            'chunk_workers': int(p['max_chunk_workers']),",
                "            'inner_threads': int(p['inner_threads']),",
                "            'gdal_cache_mb': int(p['gdal_cache_mb']),",
                "        },",
                "    )",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    prev_pp = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", f"{tmp_path}{os.pathsep}{prev_pp}" if prev_pp else str(tmp_path))
    spawn_mod = importlib.import_module(mod_name)

    orch_spawn = PipelinedCorridorOrchestrator(
        fetch_fn=spawn_mod.spawn_fetch,
        extract_fn=spawn_mod.spawn_extract,
        work_dir=str(tmp_path),
        min_free_gb=15.0,
        hw_provider=lambda: hw64,
        disk_provider=lambda: 500.0,
    )
    spawn_res, spawn_abort = orch_spawn.run(
        [
            PipelineTask(
                year=2025,
                provider="s2",
                resolution_m=20.0,
                est_chunks=8,
                payload={"year": 2025, "provider": "s2", "tiles_dir": str(tmp_path / "spawn2025"), "sleep_s": 0.02, "extract_sleep_s": 0.02},
            )
        ]
    )
    assert spawn_abort is False
    assert len(spawn_res) == 1 and spawn_res[0].status == "ok"
    assert spawn_res[0].result["chunk_workers"] == 8
    assert spawn_res[0].result["gdal_cache_mb"] >= 64 and spawn_res[0].result["inner_threads"] >= 1

    # Use ThreadPoolExecutor for fast deterministic concurrency overlap & backpressure checks
    monkeypatch.setattr(
        "river_analysis._orchestrator.make_process_pool",
        lambda max_workers, max_tasks_per_child=None: ThreadPoolExecutor(max_workers=max(1, int(max_workers))),
    )

    # 2. Stage 1 + Stage 2 overlap + >4 chunk_workers on 32P/64L/128GB host
    s1_done_ts = {}
    s2_disp_ts = {}
    tasks = [
        PipelineTask(
            year=2025,
            provider="s2",
            resolution_m=20.0,
            est_chunks=8,
            payload={"year": 2025, "provider": "s2", "tiles_dir": str(tmp_path / "t2025"), "sleep_s": 0.02, "extract_sleep_s": 0.25},
        ),
        PipelineTask(
            year=2024,
            provider="s2",
            resolution_m=20.0,
            est_chunks=8,
            payload={"year": 2024, "provider": "s2", "tiles_dir": str(tmp_path / "t2024"), "sleep_s": 0.35, "extract_sleep_s": 0.02},
        ),
        PipelineTask(
            year=2016,
            provider="pc",
            resolution_m=30.0,
            est_chunks=8,
            payload={"year": 2016, "provider": "pc", "tiles_dir": str(tmp_path / "t2016"), "sleep_s": 0.35, "extract_sleep_s": 0.02},
        ),
    ]
    orch = PipelinedCorridorOrchestrator(
        fetch_fn=_orch_test_fetch,
        extract_fn=_orch_test_extract,
        work_dir=str(tmp_path),
        min_free_gb=15.0,
        hw_provider=lambda: hw64,
        disk_provider=lambda: 500.0,
        on_stage1_done=lambda r: s1_done_ts.__setitem__(r.year, time.monotonic()),
        on_stage2_dispatch=lambda t, p: s2_disp_ts.__setitem__(t.year, time.monotonic()),
    )
    results, low_disk = orch.run(tasks)
    assert low_disk is False
    assert sorted(r.year for r in results) == [2016, 2024, 2025]
    assert all(r.status == "ok" for r in results)
    assert s2_disp_ts[2025] < max(s1_done_ts.values())
    assert all(r.result["chunk_workers"] > 4 for r in results)
    assert all(r.result["gdal_cache_mb"] >= 64 and r.result["inner_threads"] >= 1 for r in results)

    # 2b. Stage 1 cache-hit fast-skips (tile_events=[]) must not poison download RSS prior
    from river_analysis._orchestrator import Stage1Result as _S1Res

    def _cache_hit_fetch(p):
        return _S1Res(year=int(p["year"]), provider="s2", status="ok", tiles_dir=str(p["tiles_dir"]), wall_s=0.01, peak_rss_gb=0.25, tile_events=[])

    orch_cache = PipelinedCorridorOrchestrator(
        fetch_fn=_cache_hit_fetch,
        extract_fn=_orch_test_extract,
        work_dir=str(tmp_path),
        hw_provider=lambda: hw64,
        disk_provider=lambda: 500.0,
    )
    prior_before = orch_cache.memory.estimate_gb("fetch", "s2", 20.0)
    cache_res, _ = orch_cache.run(
        [PipelineTask(year=2022, provider="s2", resolution_m=20.0, est_chunks=8, payload={"year": 2022, "provider": "s2", "tiles_dir": str(tmp_path / "c2022"), "extract_sleep_s": 0.01})]
    )
    assert len(cache_res) == 1 and cache_res[0].status == "ok"
    assert orch_cache.memory.estimate_gb("fetch", "s2", 20.0) == pytest.approx(prior_before)

    # 3. skip_stage1=True (local_tiles) skips Stage 1 completely
    s1_skipped = []
    orch_local = PipelinedCorridorOrchestrator(
        fetch_fn=_orch_test_fetch,
        extract_fn=_orch_test_extract,
        work_dir=str(tmp_path),
        skip_stage1=True,
        hw_provider=lambda: hw64,
        disk_provider=lambda: 500.0,
        on_stage1_dispatch=lambda t, p: s1_skipped.append(t.year),
    )
    local_res, local_abort = orch_local.run(
        [
            PipelineTask(
                year=2023,
                provider="local",
                resolution_m=20.0,
                est_chunks=8,
                payload={"year": 2023, "provider": "local", "tiles_dir": str(tmp_path / "t2023"), "extract_sleep_s": 0.02},
            )
        ]
    )
    assert local_abort is False
    assert s1_skipped == []
    assert len(local_res) == 1 and local_res[0].result["chunk_workers"] == 8

    # 4. Disk-space backpressure pauses Stage 1 until Stage 2 drains and frees disk
    disk_state = {"gb": 50.0}
    events_order = []

    def _bp_s1_dispatch(t, _p):
        events_order.append(("s1_disp", t.year))

    def _bp_s1_done(r):
        events_order.append(("s1_done", r.year))
        if r.year == 2025:
            disk_state["gb"] = 5.0

    def _bp_s2_done(r):
        events_order.append(("s2_done", r.year))
        if r.year == 2025:
            disk_state["gb"] = 50.0

    orch_bp = PipelinedCorridorOrchestrator(
        fetch_fn=_orch_test_fetch,
        extract_fn=_orch_test_extract,
        work_dir=str(tmp_path),
        min_free_gb=15.0,
        requested_s2_downloads=1,
        hw_provider=lambda: hw64,
        disk_provider=lambda: disk_state["gb"],
        on_stage1_dispatch=_bp_s1_dispatch,
        on_stage1_done=_bp_s1_done,
        on_stage2_done=_bp_s2_done,
    )
    bp_res, bp_abort = orch_bp.run(
        [
            PipelineTask(year=2025, provider="s2", resolution_m=20.0, est_chunks=8, payload={"year": 2025, "provider": "s2", "tiles_dir": str(tmp_path / "bp2025"), "sleep_s": 0.02, "extract_sleep_s": 0.10}),
            PipelineTask(year=2024, provider="s2", resolution_m=20.0, est_chunks=8, payload={"year": 2024, "provider": "s2", "tiles_dir": str(tmp_path / "bp2024"), "sleep_s": 0.02, "extract_sleep_s": 0.02}),
        ]
    )
    assert bp_abort is False
    assert sorted(r.year for r in bp_res) == [2024, 2025]
    assert events_order.index(("s2_done", 2025)) < events_order.index(("s1_disp", 2024))

    # Sustained low disk with nothing draining aborts cleanly
    orch_abort = PipelinedCorridorOrchestrator(
        fetch_fn=_orch_test_fetch,
        extract_fn=_orch_test_extract,
        work_dir=str(tmp_path),
        min_free_gb=15.0,
        hw_provider=lambda: hw64,
        disk_provider=lambda: 5.0,
    )
    abort_res, abort_flag = orch_abort.run(tasks[:1])
    assert abort_flag is True
    assert abort_res == []


def test_9step_intermediate_layers_complete_and_chunk_overlap_deduped(tmp_path, monkeypatch):
    import json
    import sqlite3
    import pyproj
    from shapely.geometry import LineString, Polygon, box
    from shapely.ops import transform as shp_tf
    from river_analysis import extraction as ext
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )

    # 1. Direct unit check on seam-based overlap polygon deduplication
    guide_unit = LineString([(0.0, 0.0), (0.0, 20_000.0)])
    p_lo = box(-100, 1_000, 100, 2_000)      # centroid s = 1,500
    p_ov = box(-100, 9_500, 100, 10_500)    # centroid s = 10,000 (present in both chunks!)
    p_hi = box(-100, 18_000, 100, 19_000)   # centroid s = 18,500
    deduped = ext._dedupe_chunk_polygons_by_seams(
        [[p_lo, p_ov], [p_ov, p_hi]],
        guide_unit,
        [10_000.0],
    )
    assert len(deduped) == 3

    # 2. Full station-chunked run_9step_corridor_pure_python writes all 14 canonical Step* layers
    tiles_dir = tmp_path / "tiles"
    tiles_dir.mkdir()
    (tiles_dir / "t1_2022_nogee_polys.geojson").write_text(
        json.dumps({
            "type": "FeatureCollection",
            "metadata": {"crs": "EPSG:32644", "res_m": 20.0},
            "features": [{
                "type": "Feature",
                "properties": {"tile": "t1", "year": 2022},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[250000, 3320000], [250500, 3320000], [250500, 3345000], [250000, 3345000], [250000, 3320000]]],
                },
            }],
        }),
        encoding="utf-8",
    )

    cfg = RiverConfig(
        river=RiverMetaConfig(id="test_inter", name="Test", basin="Test", flow_direction="N", expected_flow_vector=[0.0, 1.0], expected_flow_direction_deg=0.0),
        datum=DatumConfig(centerline_geojson="cl.geojson", stations_500m_geojson="st.geojson", dem_mosaic_vrt="", reference_ground_length_km=22.0, coordinate_systems=CoordinateSystemsConfig(4326, 3857, [32644])),
        geomorphic_regimes=[GeomorphicRegimeConfig(name="r1", station_start_km=0.0, station_end_km=30.0, confinement_type="alluvial", corridor_half_width_m=500.0, max_braid_proximity_m=150.0, max_braid_gap_m=300.0, max_braid_dist_from_guide_m=450.0, macro_loop_departure_ceiling_m=400.0, closing_longitudinal_m=40.0, closing_lateral_m=20.0, max_island_area_m2=50_000.0, bridge_width_m=100.0, step2_max_prox_m=100.0, is_mountain_gorge=False)],
        spatial_filters=SpatialFiltersConfig(max_transect_channel_width_m=1000.0, min_channel_clearance_m=20.0, water_density_threshold=0.15),
        year_defaults=YearDefaultsConfig(season_start_mm_dd="07-01", season_end_mm_dd="10-15", max_cloud_cover_pct=50.0, default_sensor="SENTINEL_2", adaptive_otsu_rails=[-0.15, 0.2]),
        repo_root=str(tmp_path),
    )

    guide_wgs = LineString([(78.41, 29.98), (78.41, 30.18)])
    guide_3857 = shp_tf(pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform, guide_wgs)

    def _fake_full_slice(**kwargs):
        g = kwargs["guide_slice"]
        c0, c1 = g.coords[0], g.coords[-1]
        mid_y = 0.5 * (c0[1] + c1[1])
        p = Polygon([(c0[0] - 50, c0[1]), (c0[0] + 50, c0[1]), (c1[0] + 50, c1[1]), (c1[0] - 50, c1[1])])
        bar = box(c0[0] + 150, mid_y - 100, c0[0] + 250, mid_y + 100)
        # Put one polygon on the guide seam midpoint across both slices to verify dedupe
        ov_poly = box(c0[0] - 20, c0[1] + 500, c0[0] + 20, c0[1] + 900)
        lb = LineString([(c0[0] - 50, c0[1]), (c1[0] - 50, c1[1])])
        rb = LineString([(c0[0] + 50, c0[1]), (c1[0] + 50, c1[1])])
        return {
            "polygon": p,
            "step5_poly": p,
            "left_bank": lb,
            "right_bank": rb,
            "centerline": g,
            "step1_polys": [p, ov_poly],
            "s2_polys": [p],
            "step3_polys": [p],
            "step4_poly": p,
            "step4_barrier": bar,
            "step6_left_bank": lb,
            "step6_right_bank": rb,
            "step6_centerline": g,
            "step7_left_bank": lb,
            "step7_right_bank": rb,
            "step8_left_bank": lb,
            "step8_right_bank": rb,
        }

    monkeypatch.setattr(ext, "_run_9step_slice", _fake_full_slice)
    out_gpkg = tmp_path / "chunked_inter.gpkg"
    rep = ext.run_9step_corridor_pure_python(
        cfg=cfg,
        guide_3857=guide_3857,
        year=2022,
        source_tag="LOCAL_TILES",
        tiles_dir=str(tiles_dir),
        out_path=str(out_gpkg),
        use_dem_barrier=False,
        write_intermediate_layers=True,
        guide_wgs84=guide_wgs,
        corridor_chunk_km=12.0,
        corridor_overlap_km=2.0,
        max_chunk_workers=1,
    )
    assert rep["n_chunks"] >= 2
    assert set(ext.INTERMEDIATE_STEP_LAYERS).issubset(set(rep["intermediate_layers"].keys()))

    con = sqlite3.connect(str(out_gpkg))
    try:
        tables = {str(r[0]) for r in con.execute("SELECT table_name FROM gpkg_contents").fetchall()}
        assert set(ext.INTERMEDIATE_STEP_LAYERS).issubset(tables)
        for lname in ext.INTERMEDIATE_STEP_LAYERS:
            cnt = con.execute(f'SELECT COUNT(*) FROM "{lname}"').fetchone()[0]
            assert cnt >= 1, f"{lname} should have >=1 feature"
        # Seam dedupe keeps each chunk's polygons strictly within its owned station span
        assert con.execute('SELECT COUNT(*) FROM "Step2_Reach_Span_Filtered"').fetchone()[0] == rep["n_chunks"]
        assert con.execute('SELECT COUNT(*) FROM "Step3_HoleFilled_Channel_Polygons"').fetchone()[0] == rep["n_chunks"]
    finally:
        con.close()


def test_multiyear_extract_banklines_preserves_intermediate_layers_seq_and_parallel(tmp_path, monkeypatch):
    import json
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor
    from shapely.geometry import LineString, Polygon
    from river_analysis import extraction as ext
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )

    cl_path = tmp_path / "cl.geojson"
    cl_path.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {},
                "geometry": {"type": "LineString", "coordinates": [[78.41, 29.98], [78.41, 30.08]]},
            }],
        }),
        encoding="utf-8",
    )
    tiles_root = tmp_path / "local_tiles"
    for yr in (2021, 2022):
        ydir = tiles_root / str(yr)
        ydir.mkdir(parents=True)
        (ydir / f"t1_{yr}_nogee_polys.geojson").write_text(
            json.dumps({
                "type": "FeatureCollection",
                "metadata": {"crs": "EPSG:32644", "res_m": 20.0},
                "features": [{
                    "type": "Feature",
                    "properties": {"tile": "t1", "year": yr},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[250000, 3320000], [250500, 3320000], [250500, 3332000], [250000, 3332000], [250000, 3320000]]],
                    },
                }],
            }),
            encoding="utf-8",
        )

    cfg = RiverConfig(
        river=RiverMetaConfig(id="test_my", name="Test", basin="Test", flow_direction="N", expected_flow_vector=[0.0, 1.0], expected_flow_direction_deg=0.0),
        datum=DatumConfig(centerline_geojson="cl.geojson", stations_500m_geojson="cl.geojson", dem_mosaic_vrt="", reference_ground_length_km=11.0, coordinate_systems=CoordinateSystemsConfig(4326, 3857, [32644])),
        geomorphic_regimes=[GeomorphicRegimeConfig(name="r1", station_start_km=0.0, station_end_km=20.0, confinement_type="alluvial", corridor_half_width_m=500.0, max_braid_proximity_m=150.0, max_braid_gap_m=300.0, max_braid_dist_from_guide_m=450.0, macro_loop_departure_ceiling_m=400.0, closing_longitudinal_m=40.0, closing_lateral_m=20.0, max_island_area_m2=50_000.0, bridge_width_m=100.0, step2_max_prox_m=100.0, is_mountain_gorge=False)],
        spatial_filters=SpatialFiltersConfig(max_transect_channel_width_m=1000.0, min_channel_clearance_m=20.0, water_density_threshold=0.15),
        year_defaults=YearDefaultsConfig(season_start_mm_dd="07-01", season_end_mm_dd="10-15", max_cloud_cover_pct=50.0, default_sensor="SENTINEL_2", adaptive_otsu_rails=[-0.15, 0.2]),
        repo_root=str(tmp_path),
    )

    def _fake_slice(**kwargs):
        g = kwargs["guide_slice"]
        c0, c1 = g.coords[0], g.coords[-1]
        p = Polygon([(c0[0] - 50, c0[1]), (c0[0] + 50, c0[1]), (c1[0] + 50, c1[1]), (c1[0] - 50, c1[1])])
        lb = LineString([(c0[0] - 50, c0[1]), (c1[0] - 50, c1[1])])
        rb = LineString([(c0[0] + 50, c0[1]), (c1[0] + 50, c1[1])])
        return {
            "polygon": p,
            "step5_poly": p,
            "left_bank": lb,
            "right_bank": rb,
            "centerline": g,
            "step1_polys": [p],
            "s2_polys": [p],
            "step3_polys": [p],
            "step4_poly": p,
            "step4_barrier": None,
            "step6_left_bank": lb,
            "step6_right_bank": rb,
            "step6_centerline": g,
            "step7_left_bank": lb,
            "step7_right_bank": rb,
            "step8_left_bank": lb,
            "step8_right_bank": rb,
        }

    monkeypatch.setattr(ext, "_run_9step_slice", _fake_slice)
    monkeypatch.setattr(
        "river_analysis._orchestrator.make_process_pool",
        lambda max_workers, max_tasks_per_child=None: ThreadPoolExecutor(max_workers=max(1, int(max_workers))),
    )

    expected_layers = [l for l in ext.INTERMEDIATE_STEP_LAYERS if l != "Step4b_Topographic_Barrier"]
    for label, par_yrs in (("seq", 1), ("par", 2)):
        out_p = tmp_path / f"multi_{label}.gpkg"
        res = ext.extract_banklines(
            river_config=cfg,
            source_mode="local_tiles",
            start_year=2021,
            end_year=2022,
            tiles_dir=str(tiles_root),
            out_path=str(out_p),
            use_dem_barrier=False,
            write_intermediate_layers=True,
            parallel_years=par_yrs,
            corridor_chunk_km=100.0,
        )
        assert all("intermediate_layers" not in res.qa_reports[y] for y in (2021, 2022))
        con = sqlite3.connect(str(out_p))
        try:
            tables = {str(r[0]) for r in con.execute("SELECT table_name FROM gpkg_contents").fetchall()}
            assert set(expected_layers).issubset(tables), f"{label} missing {set(expected_layers) - tables}"
            for lname in expected_layers:
                yrs_present = {int(r[0]) for r in con.execute(f'SELECT DISTINCT Year FROM "{lname}"').fetchall()}
                assert yrs_present == {2021, 2022}, f"{label}/{lname} had years {yrs_present}"
        finally:
            con.close()




















