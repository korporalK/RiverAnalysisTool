"""Phase 6-7 verification tests: Ganga 2020 DEM/GEE prep and Brahmaputra-Jamuna static datum."""

import json
import os
import re
import sys

import pytest
from osgeo import gdal
from shapely.geometry import shape

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from experiments.legacy.stage0_worldcover_datum.generate_river_static_datum import (
    BRAHMAPUTRA_SPEC,
    validate_centerline_qa,
)
from scripts.arcpy_engines.utils_config import load_river_config
from scripts.arcpy_engines.utils_corridor import generate_corridor_tiles
from scripts.arcpy_engines.utils_crs import enforce_upstream_to_downstream


def _open_vrt_bounds(vrt_path: str):
    """Returns `(min_lon, min_lat, max_lon, max_lat)` and dimensions from a GDAL VRT."""
    ds = gdal.Open(vrt_path, gdal.GA_ReadOnly)
    assert ds is not None, f"Failed to open VRT: {vrt_path}"
    gt = ds.GetGeoTransform()
    x_size, y_size = ds.RasterXSize, ds.RasterYSize
    assert x_size > 0 and y_size > 0
    ds = None
    min_lon = gt[0]
    max_lon = gt[0] + x_size * gt[1]
    max_lat = gt[3]
    min_lat = gt[3] + y_size * gt[5]
    return min_lon, min_lat, max_lon, max_lat, x_size, y_size


def test_ganga_2020_dem_vrt_and_gee_script():
    """Verify local Copernicus GLO-30 VRT covers all 17 Ganga 2020 tiles and Option A JS skips terrain."""
    cfg = load_river_config(os.path.join(REPO_ROOT, "rivers", "ganga", "config.yaml"))
    tiles = generate_corridor_tiles(
        cfg=cfg,
        tile_length_km=120.0,
        overlap_km=10.0,
    )
    assert len(tiles) == 17

    vrt_2020 = os.path.join(REPO_ROOT, "data", "ganga", "2020", "dem", "ganga_corridor_dem_30m.vrt")
    if not os.path.exists(vrt_2020):
        pytest.skip(f"Local DEM VRT not present (raw data purged/not installed): {vrt_2020}")
    vmin_lon, vmin_lat, vmax_lon, vmax_lat, _, _ = _open_vrt_bounds(vrt_2020)

    for tile in tiles:
        tmin_lon, tmin_lat, tmax_lon, tmax_lat = tile["bbox"]
        assert vmin_lon <= tmin_lon and tmax_lon <= vmax_lon, f"{tile['label']} X outside VRT bounds"
        assert vmin_lat <= tmin_lat and tmax_lat <= vmax_lat, f"{tile['label']} Y outside VRT bounds"

    js_path = os.path.join(REPO_ROOT, "experiments", "legacy", "gee_comparison", "RiverInputExport_ganga.js")
    assert os.path.exists(js_path)
    with open(js_path, "r", encoding="utf-8") as f:
        js_text = f.read()

    assert "var riverId = 'ganga';" in js_text
    assert "var years = [2020];" in js_text
    assert "var seasonStart = '10-15';" in js_text
    assert "var seasonEnd   = '11-30';" in js_text
    assert "var exportTerrain = false;" in js_text
    assert len(re.findall(r"label: 'tile_\d{2}_stn", js_text)) == 17
    assert "driveFolder = 'river_inputs_ganga_' + year;" in js_text


def test_brahmaputra_centerline_qa_and_majuli_exclusion():
    """Verify Brahmaputra centerline invariants, flow orientation, and Majuli south-channel routing."""
    cl_path = os.path.join(REPO_ROOT, BRAHMAPUTRA_SPEC.centerline_out_rel)
    neg_path = os.path.join(REPO_ROOT, BRAHMAPUTRA_SPEC.neg_ctrl_out_rel)
    dem_vrt = os.path.join(REPO_ROOT, BRAHMAPUTRA_SPEC.dem_vrt_rel)

    if not os.path.exists(dem_vrt):
        pytest.skip(f"Local Brahmaputra DEM VRT not present: {dem_vrt}")
    assert os.path.exists(cl_path)
    assert os.path.exists(neg_path)

    with open(cl_path, "r", encoding="utf-8") as f:
        cl_fc = json.load(f)
    with open(neg_path, "r", encoding="utf-8") as f:
        neg_fc = json.load(f)

    assert len(cl_fc["features"]) == 1
    centerline = shape(cl_fc["features"][0]["geometry"])

    qa = validate_centerline_qa(centerline, BRAHMAPUTRA_SPEC, neg_fc)
    assert qa["is_simple"] is True
    assert qa["is_valid"] is True
    assert qa["max_step_m"] <= 500.0
    assert qa["start_offset_km"] <= 2.0
    assert qa["end_offset_km"] <= 2.0
    assert qa["majuli_south_max_lat_obs"] < 27.08
    assert qa["majuli_mask_area_km2"] > 100.0

    # Confirm upstream-to-downstream orientation against Copernicus GLO-30 DEM and SW flow vector
    coords = [(float(c[0]), float(c[1])) for c in centerline.coords]
    oriented = enforce_upstream_to_downstream(
        coords,
        dem_vrt_path=dem_vrt,
        expected_flow_vector=BRAHMAPUTRA_SPEC.expected_flow_vector,
    )
    assert oriented[0] == coords[0] and oriented[-1] == coords[-1]


def test_brahmaputra_stations_and_dem_vrts():
    """Verify monotonic 500 m stations across UTM 45N/46N and complete DEM VRT coverage."""
    cfg = load_river_config(os.path.join(REPO_ROOT, "rivers", "brahmaputra_jamuna", "config.yaml"))
    st_path = os.path.join(REPO_ROOT, cfg.datum.stations_500m_geojson)
    assert os.path.exists(st_path)

    with open(st_path, "r", encoding="utf-8") as f:
        st_fc = json.load(f)

    feats = st_fc["features"]
    assert len(feats) > 1500
    st_ms = [f["properties"]["station_m"] for f in feats]
    assert st_ms[0] == 0.0
    assert all(st_ms[i] < st_ms[i + 1] for i in range(len(st_ms) - 1))

    zones = {f["properties"]["utm_zone"] for f in feats}
    epsgs = {f["properties"]["utm_epsg"] for f in feats}
    assert zones == {45, 46}
    assert epsgs == {32645, 32646}

    # Verify config length was synced cleanly to measured UTM length
    measured_km = feats[-1]["properties"]["station_km"]
    assert abs(cfg.datum.reference_ground_length_km - measured_km) <= 1.0

    # Verify all Brahmaputra DEM VRTs open and span every tile
    tiles = generate_corridor_tiles(
        cfg=cfg,
        tile_length_km=150.0,
        overlap_km=15.0,
    )
    assert len(tiles) == 7

    unified_dem = os.path.join(REPO_ROOT, "data", "dem", "brahmaputra_dem_mosaic.vrt")
    legacy_dem = os.path.join(REPO_ROOT, "DEM_Cache", "brahmaputra_dem_mosaic.vrt")
    dem_mosaic = unified_dem if os.path.exists(unified_dem) else legacy_dem
    vrt_list = [
        dem_mosaic,
        os.path.join(REPO_ROOT, "data", "brahmaputra_jamuna", "2022", "dem", "brahmaputra_corridor_dem_30m.vrt"),
        os.path.join(REPO_ROOT, "data", "brahmaputra_jamuna", "2024", "dem", "brahmaputra_corridor_dem_30m.vrt"),
    ]
    if not all(os.path.exists(rv) for rv in vrt_list):
        pytest.skip("Local Brahmaputra DEM VRTs not present (raw data purged/not installed)")
    for vrt_abs in vrt_list:
        vmin_lon, vmin_lat, vmax_lon, vmax_lat, _, _ = _open_vrt_bounds(vrt_abs)
        for tile in tiles:
            tmin_lon, tmin_lat, tmax_lon, tmax_lat = tile["bbox"]
            assert vmin_lon <= tmin_lon and tmax_lon <= vmax_lon
            assert vmin_lat <= tmin_lat and tmax_lat <= vmax_lat


def test_brahmaputra_option_a_gee_script():
    """Verify generated Option A GEE script for Brahmaputra-Jamuna 2022 & 2024 requires zero manual edits."""
    js_path = os.path.join(REPO_ROOT, "experiments", "legacy", "gee_comparison", "RiverInputExport_brahmaputra_jamuna.js")
    assert os.path.exists(js_path)
    with open(js_path, "r", encoding="utf-8") as f:
        js_text = f.read()

    assert "var riverId = 'brahmaputra_jamuna';" in js_text
    assert "var years = [2022, 2024];" in js_text
    assert "var seasonStart = '12-01';" in js_text
    assert "var seasonEnd   = '02-15';" in js_text
    assert "var railMNDWI = [-0.2, 0.25];" in js_text
    assert "var seedRadiusM = 1000;" in js_text
    assert "var exportTerrain = true;" in js_text
    assert "EPSG:32646" in js_text and "EPSG:32645" in js_text
    assert len(re.findall(r"label: 'tile_\d{2}_stn", js_text)) == 7
    assert "driveFolder = 'river_inputs_brahmaputra_jamuna_' + year;" in js_text
    assert "folder: 'river_inputs_' + riverId + '_dem'" in js_text


# ---------------------------------------------------------------------------
# Version 1 Part 2 Scientific Defensibility & Scale-Invariance Tests
# ---------------------------------------------------------------------------


def test_part2_epsg3857_auto_reprojection_at_45n(tmp_path):
    """Verify Tools 2.1-2.4 auto-reproject EPSG:3857 at 45N to local UTM (eliminating +41.4% bias)."""
    import math
    import numpy as np
    import pyproj
    import pytest
    import shapely
    from shapely.geometry import LineString
    from river_analysis import (
        analyze_bank_change,
        calculate_custom_period_change,
        classify_channel_dynamics,
        compute_morphometrics,
    )
    from river_analysis.io import read_vector, write_vector

    tf = pyproj.Transformer.from_crs("EPSG:32631", "EPSG:3857", always_xy=True).transform
    ys = np.linspace(4985000.0, 4982000.0, 31)  # upstream (+Y) to downstream (-Y)
    rb_lines = [LineString([(500000.0 + s, float(y)) for y in ys]) for s in (0.0, 40.0, 80.0)]
    lb_lines = [LineString([(500200.0 + s, float(y)) for y in ys]) for s in (0.0, 40.0, 80.0)]
    recs = [{"DSAS_date": f"15/10/{yr}", "DSAS_uncy": 3.0} for yr in (2016, 2020, 2024)]

    results = {}
    for tag, crs_str, use_tf in (("utm", "EPSG:32631", False), ("wm", "EPSG:3857", True)):
        lb_p = tmp_path / f"{tag}_lb.gpkg"
        rb_p = tmp_path / f"{tag}_rb.gpkg"
        out_p = tmp_path / f"{tag}_out.gpkg"
        lg = [shapely.transform(lb_lines[i], lambda coords: np.column_stack(tf(coords[:, 0], coords[:, 1]))) if use_tf else lb_lines[i] for i in range(3)]
        rg = [shapely.transform(rb_lines[i], lambda coords: np.column_stack(tf(coords[:, 0], coords[:, 1]))) if use_tf else rb_lines[i] for i in range(3)]
        write_vector(lb_p, lg, recs, crs=crs_str, layer="LB")
        write_vector(rb_p, rg, recs, crs=crs_str, layer="RB")

        if use_tf:
            with pytest.warns(UserWarning, match="3857"):
                c_res = analyze_bank_change(
                    left_bank=str(lb_p), right_bank=str(rb_p),
                    left_layer="LB", right_layer="RB",
                    transect_spacing=200.0,
                    out_transects=str(out_p), out_baseline=str(out_p), out_intersects=str(out_p),
                    transects_layer="Transects", baseline_layer="Baseline", intersects_layer="Intersects",
                )
            assert c_res.reprojected_from_3857 is True
        else:
            c_res = analyze_bank_change(
                left_bank=str(lb_p), right_bank=str(rb_p),
                left_layer="LB", right_layer="RB",
                transect_spacing=200.0,
                out_transects=str(out_p), out_baseline=str(out_p), out_intersects=str(out_p),
                transects_layer="Transects", baseline_layer="Baseline", intersects_layer="Intersects",
            )
        assert c_res.crs_epsg == 32631
        calculate_custom_period_change(
            transects=str(out_p), intersects=str(out_p), baseline=str(out_p),
            transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
        )
        m_res = compute_morphometrics(
            transects=str(out_p), intersects=str(out_p), baseline=str(out_p),
            transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
        )
        classify_channel_dynamics(transects=str(out_p), transects_layer="Transects")
        df = read_vector(str(out_p), layer="Transects").to_dataframe(include_geometry=False)
        results[tag] = df
        # True local UTM scale factor at central meridian is ~0.9996 (not naive 1.0)
        assert np.allclose(df["Scale_Correction_k"].to_numpy(), 0.9996, atol=1e-3)

    assert abs(float(results["wm"]["Mean_Width_m"].mean()) - 200.0) < 0.1
    assert abs(float(results["wm"]["Mean_Width_m"].mean()) - float(results["utm"]["Mean_Width_m"].mean())) < 1e-3
    assert abs(float(results["wm"]["Vel_C_m_yr"].mean()) - float(results["utm"]["Vel_C_m_yr"].mean())) < 1e-3


def test_part2_narrow_40m_meandering_scale_invariance(tmp_path):
    """Verify scale-invariant morphometry, normal width, smoothed curvature, and arc-length lags on a 40 m river."""
    import math
    import numpy as np
    from shapely.geometry import LineString
    from river_analysis import analyze_bank_change, classify_channel_dynamics, compute_morphometrics
    from river_analysis.io import read_vector, write_vector

    xs = np.linspace(0.0, 1600.0, 161)
    amp, wl = 100.0, 480.0
    lb_geoms, rb_geoms, recs = [], [], []
    for yr, shift in ((2016, 0.0), (2019, 6.0), (2022, 12.0)):
        cy = 3000000.0 + amp * np.sin(2.0 * math.pi * xs / wl) + shift
        dy_dx = (2.0 * math.pi * amp / wl) * np.cos(2.0 * math.pi * xs / wl)
        norm = np.hypot(1.0, dy_dx)
        nx, ny = -dy_dx / norm, 1.0 / norm
        lb_geoms.append(LineString(list(zip(500000.0 + xs + 20.0 * nx, cy + 20.0 * ny))))
        rb_geoms.append(LineString(list(zip(500000.0 + xs - 20.0 * nx, cy - 20.0 * ny))))
        recs.append({"DSAS_date": f"15/10/{yr}", "DSAS_uncy": 1.0})

    lb_p = tmp_path / "n40_lb.gpkg"
    rb_p = tmp_path / "n40_rb.gpkg"
    res_p = tmp_path / "n40_res.gpkg"
    write_vector(lb_p, lb_geoms, recs, crs="EPSG:32644", layer="LB")
    write_vector(rb_p, rb_geoms, recs, crs="EPSG:32644", layer="RB")

    c_res = analyze_bank_change(
        left_bank=str(lb_p), right_bank=str(rb_p),
        left_layer="LB", right_layer="RB",
        transect_spacing=25.0,
        out_transects=str(res_p), out_baseline=str(res_p), out_intersects=str(res_p),
        transects_layer="Transects", baseline_layer="Baseline", intersects_layer="Intersects",
    )
    assert 35.0 <= c_res.morphometry["w_mean"] <= 45.0
    assert c_res.morphometry["offset"] < 100.0
    assert c_res.morphometry["t_smooth"] < 1000.0

    m_res = compute_morphometrics(
        transects=str(res_p), intersects=str(res_p), baseline=str(res_p),
        transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
        curvature_smooth_window_w=1.0,
        neck_min_arc_w=4.0,
    )
    classify_channel_dynamics(transects=str(res_p), transects_layer="Transects")
    df = read_vector(str(res_p), layer="Transects").to_dataframe(include_geometry=False)
    assert "Normal_Wetted_Width_m" in df.columns
    assert 38.0 <= float(df["Normal_Wetted_Width_m"].mean()) <= 42.0
    assert float(df["Sinuosity_Local"].mean()) > 1.05
    assert float(df["Curv_Center_1_m"].abs().max()) > 0.005
    assert float(df["Neck_Dist_m"].min()) < 300.0


def test_part2_omega_multihit_and_bank_orientation_guard(tmp_path):
    """Verify deterministic omega multi-hit parity across Tools 2.1-2.3 and automatic vertex-order reversal guard."""
    import numpy as np
    import pytest
    import shapely
    from shapely.geometry import LineString, Point
    from river_analysis import analyze_bank_change, calculate_custom_period_change, compute_morphometrics
    from river_analysis.io import read_vector, write_vector

    # 1. Unified omega-bend multi-hit consistency across Tool 2.2 & Tool 2.3
    om_p = tmp_path / "omega.gpkg"
    t_geoms = [LineString([(0.0, i * 50.0), (500.0, i * 50.0)]) for i in range(1, 8)]
    t_recs = [{"TransectID": i} for i in range(1, 8)]
    write_vector(om_p, t_geoms, t_recs, crs="EPSG:32644", layer="Transects")
    write_vector(om_p, [LineString([(0.0, 0.0), (0.0, 400.0)])], [{"Name": "BL"}], crs="EPSG:32644", layer="Baseline")

    i_geoms, i_recs = [], []
    for tid in range(1, 8):
        y = tid * 50.0
        for yr in (2016, 2022):
            dx = 0.0 if yr == 2016 else 20.0
            i_geoms.append(Point(100.0 + dx, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Right", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 3.0})
            if tid == 4:
                for lx in (200.0 + dx, 350.0 + dx, 420.0 + dx):
                    i_geoms.append(Point(lx, y))
                    i_recs.append({"TransectID": tid, "Bank_Side": "Left", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 3.0})
            else:
                i_geoms.append(Point(200.0 + dx, y))
                i_recs.append({"TransectID": tid, "Bank_Side": "Left", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 3.0})
    write_vector(om_p, i_geoms, i_recs, crs="EPSG:32644", layer="Intersects")

    calculate_custom_period_change(
        transects=str(om_p), intersects=str(om_p), baseline=str(om_p),
        transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
    )
    compute_morphometrics(
        transects=str(om_p), intersects=str(om_p), baseline=str(om_p),
        transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
    )
    df = read_vector(str(om_p), layer="Transects").to_dataframe(include_geometry=False)
    tid4 = df[df["TransectID"] == 4].iloc[0]
    k4 = float(tid4["Scale_Correction_k"])
    assert 0.999 <= k4 <= 1.01
    assert abs(float(tid4["NBM_2016_2022_L_m"]) - (-20.0 / k4)) < 1e-4
    assert abs(float(tid4["W_curr_m"]) - (100.0 / k4)) < 1e-4
    assert abs(float(tid4["C_curr_m"]) - (170.0 / k4)) < 1e-4
    assert tid4["Historical_LRR_R2"] is None or np.isnan(tid4["Historical_LRR_R2"])
    assert tid4["Accel_C_m_yr2"] is None or np.isnan(tid4["Accel_C_m_yr2"])

    # 2. Automatic bank vertex-ordering guard when right/left banks are digitized downstream-to-upstream
    ys_dn = np.linspace(3001000.0, 3000000.0, 21)
    rb_fwd = [LineString([(500000.0 + s, float(y)) for y in ys_dn]) for s in (0.0, 15.0, 30.0)]
    lb_fwd = [LineString([(500100.0 + s, float(y)) for y in ys_dn]) for s in (0.0, 15.0, 30.0)]
    recs_o = [{"DSAS_date": f"15/10/{yr}", "DSAS_uncy": 3.0} for yr in (2016, 2019, 2022)]

    write_vector(tmp_path / "fwd_l.gpkg", lb_fwd, recs_o, crs="EPSG:32644", layer="LB")
    write_vector(tmp_path / "fwd_r.gpkg", rb_fwd, recs_o, crs="EPSG:32644", layer="RB")
    write_vector(tmp_path / "rev_l.gpkg", [shapely.reverse(g) for g in lb_fwd], recs_o, crs="EPSG:32644", layer="LB")
    write_vector(tmp_path / "rev_r.gpkg", [shapely.reverse(g) for g in rb_fwd], recs_o, crs="EPSG:32644", layer="RB")

    res_fwd = analyze_bank_change(
        left_bank=str(tmp_path / "fwd_l.gpkg"), right_bank=str(tmp_path / "fwd_r.gpkg"),
        left_layer="LB", right_layer="RB", transect_spacing=100.0,
        out_transects=str(tmp_path / "fwd_out.gpkg"), transects_layer="Transects",
    )
    with pytest.warns(UserWarning, match="downstream-to-upstream"):
        res_rev = analyze_bank_change(
            left_bank=str(tmp_path / "rev_l.gpkg"), right_bank=str(tmp_path / "rev_r.gpkg"),
            left_layer="LB", right_layer="RB", transect_spacing=100.0,
            out_transects=str(tmp_path / "rev_out.gpkg"), transects_layer="Transects",
        )
    assert res_rev.orientation_info["right_reversed"] is True
    assert abs(float(res_fwd.transects_df["LRR_R_m_yr"].mean()) - float(res_rev.transects_df["LRR_R_m_yr"].mean())) < 1e-4


def test_part2_fractional_dates_lod_narrowing_and_scripts_parity(tmp_path, monkeypatch):
    """Verify full datetime.date fractional years, LoD threshold, narrowing exclusion, and scripts parity."""
    import datetime
    import math
    import numpy as np
    from shapely.geometry import LineString, Point
    from river_analysis import analyze_bank_change, classify_channel_dynamics, compute_morphometrics
    from river_analysis.dynamics import classify_fluvial_regime, classify_stability_hazard
    from river_analysis.io import read_vector, write_vector

    # Sub-annual + irregular dates: 2020-03-01, 2020-11-01, 2022-05-01
    ys = np.linspace(3001000.0, 3000000.0, 11)
    dates = [datetime.date(2020, 3, 1), datetime.date(2020, 11, 1), datetime.date(2022, 5, 1)]
    lb_geoms, rb_geoms, recs = [], [], []
    for d in dates:
        dt_yr = (d - dates[0]).days / 365.25
        shift = 10.0 * dt_yr  # exact 10 m/yr velocity
        rb_geoms.append(LineString([(500000.0 + shift, float(y)) for y in ys]))
        lb_geoms.append(LineString([(500100.0 + shift, float(y)) for y in ys]))
        recs.append({"DSAS_date": d.strftime("%Y-%m-%d"), "DSAS_uncy": 2.0})

    write_vector(tmp_path / "sub_l.gpkg", lb_geoms, recs, crs="EPSG:32644", layer="LB")
    write_vector(tmp_path / "sub_r.gpkg", rb_geoms, recs, crs="EPSG:32644", layer="RB")
    sub_out = tmp_path / "sub_out.gpkg"
    c_res = analyze_bank_change(
        left_bank=str(tmp_path / "sub_l.gpkg"), right_bank=str(tmp_path / "sub_r.gpkg"),
        left_layer="LB", right_layer="RB", transect_spacing=100.0,
        out_transects=str(sub_out), out_baseline=str(sub_out), out_intersects=str(sub_out),
        transects_layer="Transects", baseline_layer="Baseline", intersects_layer="Intersects",
    )
    assert len(c_res.dates) == 3
    m_res = compute_morphometrics(
        transects=str(sub_out), intersects=str(sub_out), baseline=str(sub_out),
        transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
    )
    assert len(m_res["dates"]) == 3
    df = read_vector(str(sub_out), layer="Transects").to_dataframe(include_geometry=False)
    k_sub = df["Scale_Correction_k"].to_numpy(dtype=np.float64)
    assert np.allclose(df["EPR_R_m_yr"].to_numpy() * k_sub, 10.0, atol=1e-3)
    assert np.allclose(df["Vel_C_m_yr"].to_numpy() * k_sub, 10.0, atol=1e-2)
    assert np.allclose(df["Disp_Volatility"].to_numpy(), 0.0, atol=1e-2)

    # Tool 2.4: Narrowing excluded from positive erosion-hazard points + renamed label + physical LoD
    haz_narrow = classify_stability_hazard(
        deg_w="High", deg_m="Stable", width_change=-50.0, w_ref=200.0
    )
    haz_widen = classify_stability_hazard(
        deg_w="High", deg_m="Stable", width_change=+50.0, w_ref=200.0
    )
    assert haz_narrow == "Stable"
    assert haz_widen == "Moderate Hazard"
    reg_narrow = classify_fluvial_regime(
        "Accreting", "Accreting", "Moderate", "Moderate", -30.0, 0.0, "Moderate", "Stable", w_ref=200.0
    )
    assert "Narrowing / Constriction" in reg_narrow
    assert "Incision" not in reg_narrow

    # Physical LoD check: 2.0 m uncertainty -> LoD = hypot(2, 2) = 2.828 m -> 2.0 m shift must be Stable
    t_lod = tmp_path / "lod.gpkg"
    write_vector(
        t_lod,
        [LineString([(0.0, float(i * 50)), (200.0, float(i * 50))]) for i in range(1, 5)],
        [
            {"TransectID": 1, "NBM_2018_2022_L_m": -2.0, "NBM_2018_2022_R_m": 2.0, "Mean_Width_m": 100.0, "Mean_Uncy_m": 2.0},
            {"TransectID": 2, "NBM_2018_2022_L_m": -2.0, "NBM_2018_2022_R_m": 2.0, "Mean_Width_m": 100.0, "Mean_Uncy_m": 2.0},
            {"TransectID": 3, "NBM_2018_2022_L_m": 20.0, "NBM_2018_2022_R_m": 20.0, "Mean_Width_m": 100.0, "Mean_Uncy_m": 2.0},
            {"TransectID": 4, "NBM_2018_2022_L_m": 20.0, "NBM_2018_2022_R_m": 20.0, "Mean_Width_m": 100.0, "Mean_Uncy_m": 2.0},
        ],
        crs="EPSG:32644",
        layer="Transects",
    )
    d_res = classify_channel_dynamics(transects=str(t_lod), transects_layer="Transects")
    assert abs(d_res["lod_by_period_m"]["2018_2022"] - math.hypot(2.0, 2.0)) < 1e-6
    df_lod = read_vector(str(t_lod), layer="Transects").to_dataframe(include_geometry=False).sort_values("TransectID")
    assert df_lod.iloc[0]["Process_2018_2022"] == "Stable Channel"
    assert "Narrowing" in df_lod.iloc[2]["Process_2018_2022"]

    # Scripts parity check (ChannelDynamicsCalculator standalone period_mode & RiverAnalysisTool WLR_SE)
    from scripts.arcpy_engines import utils_arcpy_shim as shim
    monkeypatch.setitem(sys.modules, "arcpy", shim)
    import importlib
    import scripts.arcpy_engines.ChannelDynamicsCalculator as cdc_script
    import scripts.arcpy_engines.RiverAnalysisTool as rat_script
    importlib.reload(cdc_script)
    importlib.reload(rat_script)

    cdc_gdb = tmp_path / "cdc_parity.gdb"
    write_vector(
        cdc_gdb,
        [LineString([(0.0, float(i * 50)), (200.0, float(i * 50))]) for i in range(1, 5)],
        [
            {
                "TransectID": i,
                "NBM_2014_2018_L_m": -20.0, "NBM_2014_2018_R_m": 20.0,
                "NBM_2018_2022_L_m": -20.0, "NBM_2018_2022_R_m": 20.0,
                "NBM_2014_2022_L_m": -40.0, "NBM_2014_2022_R_m": 40.0,
                "Mean_Width_m": 100.0, "Mean_Uncy_m": 2.0,
            }
            for i in range(1, 5)
        ],
        crs="EPSG:32644",
        layer="Transects",
    )
    cdc_script.calculate_channel_dynamics(f"{cdc_gdb}/Transects", param_mode="All Consecutive Periods (Step-by-Step)")
    cdc_df = read_vector(str(cdc_gdb), layer="Transects").to_dataframe(include_geometry=False)
    assert "Process_2014_2018" in cdc_df.columns
    assert "Process_2018_2022" in cdc_df.columns
    assert "Process_2014_2022" not in cdc_df.columns

    # Verify BanklineMorphometrics.py does not crash on omega multi-hit and computes Normal_Wetted_Width_m
    import scripts.arcpy_engines.BanklineMorphometrics as bm_script
    importlib.reload(bm_script)
    om_gdb = tmp_path / "bm_omega.gdb"
    write_vector(
        om_gdb,
        [LineString([(0.0, float(i * 50)), (500.0, float(i * 50))]) for i in range(1, 8)],
        [{"TransectID": i} for i in range(1, 8)],
        crs="EPSG:32644",
        layer="Transects",
    )
    bm_i_geoms, bm_i_recs = [], []
    for tid in range(1, 8):
        y = float(tid * 50)
        for yr in (2016, 2022):
            dx = 0.0 if yr == 2016 else 20.0
            bm_i_geoms.append(Point(100.0 + dx, y))
            bm_i_recs.append({"TransectID": tid, "Bank_Side": "Right", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 3.0})
            if tid == 4:
                for lx in (200.0 + dx, 350.0 + dx, 420.0 + dx):
                    bm_i_geoms.append(Point(lx, y))
                    bm_i_recs.append({"TransectID": tid, "Bank_Side": "Left", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 3.0})
            else:
                bm_i_geoms.append(Point(200.0 + dx, y))
                bm_i_recs.append({"TransectID": tid, "Bank_Side": "Left", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 3.0})
    write_vector(om_gdb, bm_i_geoms, bm_i_recs, crs="EPSG:32644", layer="Intersects")
    bm_res = bm_script.calculate_bankline_morphometrics(f"{om_gdb}/Transects", f"{om_gdb}/Intersects", None)
    assert abs(float(bm_res["w_curr_arr"][3]) - 100.0) < 1e-3
    assert abs(float(bm_res["normal_width_m"][3]) - 100.0) < 1e-3

    # Verify RiverAnalysisTool.process_bank_rates WLR_SE is scale-invariant (m/yr)
    from scipy.stats import linregress
    bl_shp = LineString([(0.0, 0.0), (0.0, 1000.0)])
    sr_32644 = shim.SpatialReference(32644)
    bl_arc = shim.Polyline(shim.Array([shim.Point(*c) for c in bl_shp.coords]), sr_32644)
    dates_t = [datetime.date(2014, 1, 1), datetime.date(2016, 1, 1), datetime.date(2018, 1, 1), datetime.date(2020, 1, 1)]
    dists_t = [100.0, 125.0, 130.0, 165.0]
    flds = ["NBM_2014_2020_R_m", "EPR_R_m_yr", "LRR_R_m_yr", "LRR_R_R2", "WLR_R_m_yr", "WLR_R_R2", "WLR_R_SE"]
    row_a = [None] * len(flds)
    row_b = [None] * len(flds)
    ints_a = [{"date": d, "point": shim._BaseGeometry(Point(x, 500.0), sr_32644), "uncy": 10.0} for d, x in zip(dates_t, dists_t)]
    ints_b = [{"date": d, "point": shim._BaseGeometry(Point(x, 500.0), sr_32644), "uncy": 50.0} for d, x in zip(dates_t, dists_t)]
    rat_script.process_bank_rates(row_a, ints_a, "R", flds, linregress, bl_arc, "NBM_2014_2020_R_m")
    rat_script.process_bank_rates(row_b, ints_b, "R", flds, linregress, bl_arc, "NBM_2014_2020_R_m")
    ols = linregress([d.toordinal() for d in dates_t], dists_t)
    assert abs(row_a[6] - ols.stderr * 365.25) < 1e-6
    assert abs(row_a[6] - row_b[6]) < 1e-9


