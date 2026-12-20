# -*- coding: utf-8 -*-
"""Regression & unit tests for Wave 1 Part 2 audit fixes (Tools 2.1-2.4, io.py, crs.py)."""
from __future__ import annotations

import datetime
import math
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
import pyproj
import pytest
from shapely.geometry import GeometryCollection, LineString, Point, Polygon

from river_analysis.change import (
    _compute_bank_rates,
    analyze_bank_change,
    calculate_custom_period_change,
    reproject_layers_if_web_mercator,
)
from river_analysis.crs import compute_local_scale_factors, resolve_corridor_metric_crs
from river_analysis.dynamics import (
    classify_channel_dynamics,
    classify_fluvial_regime,
    classify_stability_hazard,
)
from river_analysis.io import (
    VectorLayer,
    parse_date_value,
    read_vector,
    validate_field_count_for_format,
    write_vector,
)
from river_analysis.morphometrics import compute_morphometrics


def test_atomic_write_never_destroys_existing_layer_on_error(tmp_path: Path) -> None:
    """When replacement write fails mid-flight, original GPKG layer must stay intact."""
    gpkg = tmp_path / "safe.gpkg"
    orig_geoms = [Point(0.0, 0.0), Point(10.0, 0.0)]
    orig_recs = [{"ID": 1, "Tag": "keep_me"}, {"ID": 2, "Tag": "keep_me_2"}]
    write_vector(str(gpkg), orig_geoms, orig_recs, crs="EPSG:32645", layer="transects")

    # Simulate failure inside _write_layer_contents on staging layer
    with mock.patch("river_analysis.io._write_layer_contents", side_effect=RuntimeError("simulated disk error")):
        with pytest.raises(RuntimeError, match="simulated disk error"):
            write_vector(str(gpkg), [Point(99.0, 99.0)], [{"ID": 99}], crs="EPSG:32645", layer="transects")

    # Original layer must remain untouched
    vl = read_vector(str(gpkg), layer="transects")
    assert len(vl) == 2
    assert [r["Tag"] for r in vl.records] == ["keep_me", "keep_me_2"]


def test_write_vector_preserves_geodataframe_crs_and_geometry_collection(tmp_path: Path) -> None:
    """DataFrame subclass carrying .crs preserves CRS when crs=None; GeometryCollection extracts polygons."""
    class FakeGeoDF(pd.DataFrame):
        _metadata = ["crs"]

        def __init__(self, *args, crs=None, **kwargs):
            super().__init__(*args, **kwargs)
            self.crs = crs

    poly_gc = GeometryCollection([
        Polygon([(500000.0, 2700000.0), (500100.0, 2700000.0), (500100.0, 2700100.0), (500000.0, 2700100.0)]),
        LineString([(500000.0, 2700000.0), (500100.0, 2700100.0)]),
    ])
    gdf = FakeGeoDF({"ID": [1], "geometry": [poly_gc]}, crs="EPSG:32645")
    out_gpkg = tmp_path / "gdf_crs.gpkg"
    write_vector(str(out_gpkg), gdf, layer="polys")
    vl = read_vector(str(out_gpkg), layer="polys")
    assert vl.epsg == 32645
    assert len(vl) == 1
    assert vl.geometries[0] is not None and vl.geometries[0].area == pytest.approx(10000.0)


def test_validate_field_count_for_format() -> None:
    """Pre-flight column-limit check raises actionable ValueError for GPKG >1950 and SHP >250."""
    with pytest.raises(ValueError, match="Consecutive"):
        validate_field_count_for_format("out.gpkg", 1960, context="Test")
    with pytest.raises(ValueError, match="Consecutive"):
        validate_field_count_for_format("out.shp", 251, context="Test")
    # Safe counts pass
    validate_field_count_for_format("out.gpkg", 1950)
    validate_field_count_for_format("out.shp", 250)
    validate_field_count_for_format("out.gdb/lyr", 3000)


def test_compute_local_scale_factors_custom_tm() -> None:
    """Custom corridor Transverse Mercator shows measurable off-meridian linear/areal distortion."""
    tm_crs = pyproj.CRS.from_proj4(
        "+proj=tmerc +lat_0=29.20357 +lon_0=94.121565 +k=0.9998 +x_0=500000 +y_0=0 +datum=WGS84 +units=m +no_defs"
    )
    tf = pyproj.Transformer.from_crs("EPSG:4326", tm_crs, always_xy=True).transform
    p_west = Point(*tf(82.44, 30.20))   # Far west Yarlung Tsangpo (~11.7 deg off meridian)
    p_mid = Point(*tf(94.121565, 29.20357))  # Central meridian
    lk, ak = compute_local_scale_factors([p_west, p_mid], tm_crs)
    assert lk[0] > 1.015  # ~1.0155
    assert ak[0] > 1.030  # ~1.0313
    assert lk[1] == pytest.approx(0.9998, abs=1e-5)
    assert ak[1] == pytest.approx(0.9998 ** 2, abs=1e-5)

    # Geographic CRS returns 1.0 safely
    lk_g, ak_g = compute_local_scale_factors([Point(89.7, 24.5)], pyproj.CRS("EPSG:4326"))
    assert lk_g[0] == 1.0 and ak_g[0] == 1.0


def test_parse_date_value_canonical_rules() -> None:
    """DD/MM/YYYY takes precedence over MM/DD/YYYY; ISO T/Z and float years parse cleanly."""
    assert parse_date_value("05/06/2020") == datetime.date(2020, 6, 5)
    assert parse_date_value("2020-10-15T12:00:00Z") == datetime.date(2020, 10, 15)
    assert parse_date_value(1996.0) == datetime.date(1996, 1, 1)
    assert parse_date_value(2024) == datetime.date(2024, 1, 1)


def test_reproject_wide_span_uses_corridor_tmerc() -> None:
    """Spans > 6.5 deg auto-project to corridor_tmerc instead of a single UTM zone."""
    vl = VectorLayer(
        geometries=[LineString([(82.5, 29.0), (95.5, 24.0)])],
        records=[{"ID": 1}],
        crs=pyproj.CRS("EPSG:4326"),
        layer_name="corridor",
    )
    with pytest.warns(UserWarning, match="corridor_tmerc"):
        [out_vl], info = reproject_layers_if_web_mercator([vl], context_label="Test")
    assert info["metric_crs_mode"] == "corridor_tmerc"
    assert out_vl.is_projected
    assert out_vl.epsg is None


def test_bank_rates_nan_uncy_n2_r2_theilsen_hac_sce() -> None:
    """NaN uncy must not overweight 10,000x; n=2 suppresses R2; TheilSen/HAC/SCE emitted."""
    # n=2: R2 must be NaN, SCE = |120 - 100| = 20, TheilSen = 10 m/yr
    res2 = _compute_bank_rates(
        [
            {"date": datetime.date(2020, 1, 1), "ray_dist": 100.0, "uncy": float("nan")},
            {"date": datetime.date(2022, 1, 1), "ray_dist": 120.0, "uncy": 5.0},
        ],
        bank_suffix="R",
        baseline_geom=None,
        nbm_field_name="NBM_2020_2022_R_m",
        default_uncy_m=10.0,
    )
    assert math.isnan(res2["LRR_R_R2"])
    assert math.isnan(res2["WLR_R_R2"])
    assert res2["SCE_R_m"] == pytest.approx(20.0, abs=1e-6)
    assert res2["TheilSen_R_m_yr"] == pytest.approx(10.0, abs=0.05)
    assert "WLR_R_HAC_SE" in res2

    # n=4 with one NaN uncy must NOT get weight 100 (0.1^-2) vs 0.01 (10^-2)
    res4_nan = _compute_bank_rates(
        [
            {"date": datetime.date(2016, 1, 1), "ray_dist": 100.0, "uncy": float("nan")},
            {"date": datetime.date(2018, 1, 1), "ray_dist": 120.0, "uncy": 10.0},
            {"date": datetime.date(2020, 1, 1), "ray_dist": 140.0, "uncy": 10.0},
            {"date": datetime.date(2022, 1, 1), "ray_dist": 190.0, "uncy": 10.0},
        ],
        bank_suffix="R",
        baseline_geom=None,
        nbm_field_name="NBM_R",
        default_uncy_m=10.0,
    )
    res4_def = _compute_bank_rates(
        [
            {"date": datetime.date(2016, 1, 1), "ray_dist": 100.0, "uncy": 10.0},
            {"date": datetime.date(2018, 1, 1), "ray_dist": 120.0, "uncy": 10.0},
            {"date": datetime.date(2020, 1, 1), "ray_dist": 140.0, "uncy": 10.0},
            {"date": datetime.date(2022, 1, 1), "ray_dist": 190.0, "uncy": 10.0},
        ],
        bank_suffix="R",
        baseline_geom=None,
        nbm_field_name="NBM_R",
        default_uncy_m=10.0,
    )
    assert res4_nan["WLR_R_m_yr"] == pytest.approx(res4_def["WLR_R_m_yr"], abs=1e-9)
    assert math.isfinite(res4_nan["WLR_R_HAC_SE"]) and res4_nan["WLR_R_HAC_SE"] >= 0.0
    assert math.isfinite(res4_nan["LRR_R_R2"])


def test_tool21_layername_syntax_and_selected_flag_and_tool22_epr_unc(tmp_path: Path) -> None:
    """|layername= honored on out_transects; out_intersects has Selected; Tool 2.2 writes EPR_*_unc_m_yr and rejects >1950 cols."""
    ys = np.linspace(3001000.0, 3000000.0, 11)
    lb = [LineString([(500200.0 + s, float(y)) for y in ys]) for s in (0.0, 20.0, 45.0)]
    rb = [LineString([(500000.0 + s, float(y)) for y in ys]) for s in (0.0, 20.0, 45.0)]
    recs = [{"DSAS_date": f"15/10/{yr}", "DSAS_uncy": 5.0} for yr in (2016, 2019, 2022)]
    write_vector(str(tmp_path / "b.gpkg"), lb, recs, crs="EPSG:32645", layer="LB")
    write_vector(str(tmp_path / "b.gpkg"), rb, recs, crs="EPSG:32645", layer="RB")

    out_gpkg = tmp_path / "out.gpkg"
    c_res = analyze_bank_change(
        left_bank=f"{tmp_path / 'b.gpkg'}|layername=LB",
        right_bank=f"{tmp_path / 'b.gpkg'}|layername=RB",
        transect_spacing=200.0,
        out_transects=f"{out_gpkg}|layername=custom_transects",
        out_baseline=f"{out_gpkg}|layername=custom_baseline",
        out_intersects=f"{out_gpkg}|layername=custom_intersects",
    )
    t_vl = read_vector(str(out_gpkg), layer="custom_transects")
    assert len(t_vl) == c_res.n_transects
    assert "Scale_Correction_k" in t_vl.records[0]
    assert "TheilSen_R_m_yr" in t_vl.records[0]
    assert "SCE_R_m" in t_vl.records[0]
    assert "WLR_R_HAC_SE" in t_vl.records[0]

    i_vl = read_vector(str(out_gpkg), layer="custom_intersects")
    assert "Selected" in i_vl.records[0]
    assert set(r["Selected"] for r in i_vl.records).issubset({0, 1})

    # Tool 2.2 with lod_multiplier=1.96 emits EPR_*_unc_m_yr and LoD_* in fields_added
    cp_res = calculate_custom_period_change(
        transects=str(out_gpkg),
        intersects=str(out_gpkg),
        baseline=str(out_gpkg),
        transects_layer="custom_transects",
        intersects_layer="custom_intersects",
        baseline_layer="custom_baseline",
        period_mode="Consecutive",
        lod_multiplier=1.96,
    )
    assert "EPR_2016_2019_unc_m_yr" in cp_res["fields_added"]
    assert "LoD_2016_2019_L_m" in cp_res["fields_added"]
    t_df = read_vector(str(out_gpkg), layer="custom_transects").to_dataframe(include_geometry=False)
    expected_lod = math.hypot(5.0, 5.0) * 1.96
    assert float(t_df["LoD_2016_2019_R_m"].iloc[0]) == pytest.approx(expected_lod, abs=1e-4)
    assert float(t_df["EPR_2016_2019_unc_m_yr"].iloc[0]) == pytest.approx(expected_lod / 3.0, abs=0.05)


def test_tool23_write_output_false_and_p_uncy(tmp_path: Path) -> None:
    """compute_morphometrics(write_output=False) leaves input untouched and returns p_uncy, W_mean, Scale_Correction_k."""
    gpkg = tmp_path / "m_ro.gpkg"
    t_geoms = [LineString([(500000.0, float(i * 100)), (500500.0, float(i * 100))]) for i in range(1, 8)]
    t_recs = [{"TransectID": i, "Sentinel": "orig"} for i in range(1, 8)]
    write_vector(str(gpkg), t_geoms, t_recs, crs="EPSG:32645", layer="Transects")
    i_geoms, i_recs = [], []
    for tid in range(1, 8):
        y = float(tid * 100)
        for yr, shift in ((2016, 0.0), (2019, 15.0), (2022, 45.0)):
            i_geoms.append(Point(500100.0 + shift, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Right", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 4.0})
            i_geoms.append(Point(500250.0 + shift, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Left", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 4.0})
    write_vector(str(gpkg), i_geoms, i_recs, crs="EPSG:32645", layer="Intersects")

    res = compute_morphometrics(
        transects=str(gpkg),
        intersects=str(gpkg),
        transects_layer="Transects",
        intersects_layer="Intersects",
        write_output=False,
    )
    assert res["output_path"] is None
    assert "p_uncy" in res and res["p_uncy"].shape == res["p_center"].shape
    assert "W_mean" in res and res["W_mean"] > 100.0
    assert "Scale_Correction_k" in res and len(res["Scale_Correction_k"]) == 7
    assert "Accel_Speed_m_yr2" in res["extra_fields_populated"]
    assert "Reach_Planform_Hint" in res["extra_fields_populated"]
    # Input layer was NOT overwritten
    t_after = read_vector(str(gpkg), layer="Transects")
    assert set(t_after.records[0].keys()) == {"TransectID", "Sentinel"}


def test_tool24_signed_accel_lookahead_and_static_gorge_guard(tmp_path: Path) -> None:
    """Rightward accelerating attack scores positive hazard; static gorge hairpin stays Stable; no look-ahead leakage."""
    # Rightward acceleration: migration > 0, Tool 2.3 signed accel_c < 0, accel_speed > 0
    haz_right_accel = classify_stability_hazard(
        deg_w="Stable",
        deg_m="Moderate",
        accel_c=-1.5,
        vel_c=-10.0,
        migration=25.0,
        w_ref=100.0,
    )
    haz_no_accel = classify_stability_hazard(
        deg_w="Stable",
        deg_m="Moderate",
        migration=25.0,
        w_ref=100.0,
    )
    assert haz_right_accel in ("Moderate Hazard", "High Hazard")
    assert haz_right_accel != haz_no_accel or haz_right_accel == "High Hazard"

    # Static confined gorge hairpin (deg_m='Stable', planform_hint='Confined_or_Narrow') -> NOT High Hazard / Tight Bend Retardation
    haz_gorge = classify_stability_hazard(
        deg_w="Stable",
        deg_m="Stable",
        neck_w_ratio=0.8,
        hickin_rc_w=2.4,
        planform_hint="Confined_or_Narrow",
        w_ref=100.0,
    )
    assert haz_gorge == "Stable"
    reg_gorge = classify_fluvial_regime(
        "Stable", "Stable", "Stable", "Stable", 0.0, 0.0, "Stable", "Stable",
        hickin_rc_w=1.2, curv=0.02, planform_hint="Confined_or_Narrow", w_ref=100.0,
    )
    assert "Tight Bend Retardation" not in reg_gorge

    # Look-ahead leakage check: older period (1996_2000) must NOT receive latest-epoch Fluvial_Regime/Hazard
    gpkg = tmp_path / "dyn_la.gpkg"
    write_vector(
        str(gpkg),
        [LineString([(500000.0, float(i * 50)), (500300.0, float(i * 50))]) for i in range(1, 4)],
        [
            {
                "TransectID": i,
                "NBM_1996_2000_L_m": -30.0,
                "NBM_1996_2000_R_m": 30.0,
                "NBM_2020_2024_L_m": -30.0,
                "NBM_2020_2024_R_m": 30.0,
                "Hickin_Rc_W": 2.5,
                "Neck_Width_Ratio": 1.1,
                "Normal_Wetted_Width_m": 150.0,
                "Mean_Uncy_m": 5.0,
                "Reach_Planform_Hint": "Meandering",
            }
            for i in range(1, 4)
        ],
        crs="EPSG:32645",
        layer="Transects",
    )
    classify_channel_dynamics(str(gpkg), transects_layer="Transects")
    df = read_vector(str(gpkg), layer="Transects").to_dataframe(include_geometry=False)
    assert "Fluvial_Regime_2020_2024" in df.columns
    assert "Fluvial_Regime_1996_2000" not in df.columns
    assert "Process_1996_2000" in df.columns


def test_tool22_all_pairwise_30_epochs_rejected_cleanly(tmp_path: Path) -> None:
    """30-epoch All-Pairwise into GPKG raises ValueError cleanly without corrupting input layer."""
    gpkg = tmp_path / "ep30.gpkg"
    t_geoms = [LineString([(500000.0, 3000000.0), (500500.0, 3000000.0)])]
    t_recs = [{"TransectID": 1}]
    write_vector(str(gpkg), t_geoms, t_recs, crs="EPSG:32645", layer="Transects")
    write_vector(str(gpkg), [LineString([(500000.0, 2999900.0), (500000.0, 3000100.0)])], [{"Name": "BL"}], crs="EPSG:32645", layer="Baseline")
    i_geoms, i_recs = [], []
    for yr in range(1996, 2026):
        i_geoms.append(Point(500100.0, 3000000.0))
        i_recs.append({"TransectID": 1, "Bank_Side": "Right", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 10.0})
        i_geoms.append(Point(500300.0, 3000000.0))
        i_recs.append({"TransectID": 1, "Bank_Side": "Left", "DSAS_date": f"{yr}-10-15", "DSAS_uncy": 10.0})
    write_vector(str(gpkg), i_geoms, i_recs, crs="EPSG:32645", layer="Intersects")

    with pytest.raises(ValueError, match="Consecutive"):
        calculate_custom_period_change(
            transects=str(gpkg),
            intersects=str(gpkg),
            baseline=str(gpkg),
            transects_layer="Transects",
            intersects_layer="Intersects",
            baseline_layer="Baseline",
            period_mode="All Possible Pairwise Combinations",
        )
    # Original Transects layer must remain intact
    vl = read_vector(str(gpkg), layer="Transects")
    assert len(vl) == 1 and vl.records[0]["TransectID"] == 1


def test_morphometrics_vectorized_ols_wls_parity_vs_polyfit(tmp_path: Path) -> None:
    """Vectorized (N, T) masked OLS/WLS matches np.polyfit & scalar WLS to ~1e-10."""
    import datetime
    import numpy as np
    from river_analysis.morphometrics import compute_morphometrics

    crs = "EPSG:32645"
    x0, y0 = 500000.0, 2800000.0
    dates = ["2010-01-01", "2012-07-02", "2016-01-01", "2020-01-01", "2024-01-01"]
    d_objs = [datetime.date.fromisoformat(s) for s in dates]
    f_yrs = np.array([d.year + (d - datetime.date(d.year, 1, 1)).days / 365.25 for d in d_objs], dtype=np.float64)
    t_rel = f_yrs - f_yrs[0]

    t_geoms, t_recs, i_geoms, i_recs = [], [], [], []
    # Create 6 transects with known migration, varying uncertainties, and one missing middle epoch
    for i in range(6):
        tid = i + 1
        y = y0 + i * 200.0
        t_geoms.append(LineString([(x0, y), (x0 + 1000.0, y)]))
        t_recs.append({"TransectID": tid})
        for e_idx, d_str in enumerate(dates):
            if tid == 3 and e_idx == 2:
                continue  # interior gap
            drift = (5.0 + i * 1.5) * t_rel[e_idx] + 2.0 * np.sin(e_idx + i)
            uncy = 5.0 + 3.0 * e_idx
            x_r = x0 + 200.0 + drift
            x_l = x_r + 120.0 + 0.5 * i * e_idx
            i_geoms.append(Point(x_r, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Right", "Date": d_str, "Uncy_m": uncy})
            i_geoms.append(Point(x_l, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Left", "Date": d_str, "Uncy_m": uncy + 1.0})

    gpkg = tmp_path / "ols_wls.gpkg"
    write_vector(str(gpkg), t_geoms, t_recs, crs=crs, layer="Transects")
    write_vector(str(gpkg), i_geoms, i_recs, crs=crs, layer="Intersects")

    res = compute_morphometrics(
        transects=str(gpkg),
        intersects=str(gpkg),
        transects_layer="Transects",
        intersects_layer="Intersects",
        write_output=False,
    )
    assert "crs" in res and res["crs"] is not None
    assert "transects_vl" in res

    p_c = res["p_center"].to_numpy(dtype=np.float64)
    p_w = res["p_width"].to_numpy(dtype=np.float64)
    p_u = res["p_uncy"].to_numpy(dtype=np.float64)
    scale_k = res["Scale_Correction_k"]
    df_out = res["records_df"].set_index("TransectID")

    for i, tid in enumerate(res["sorted_tids"]):
        vm = np.isfinite(p_c[i]) & np.isfinite(p_w[i])
        tv = t_rel[vm]
        cv = p_c[i, vm] / scale_k[i]
        uv = np.maximum(0.1, p_u[i, vm])
        slope, intercept = np.polyfit(tv, cv, 1)
        ss_res = np.sum((cv - (slope * tv + intercept)) ** 2)
        ss_tot = np.sum((cv - np.mean(cv)) ** 2)
        r2_ref = max(0.0, 1.0 - ss_res / ss_tot)
        w = 1.0 / (uv ** 2)
        xw = np.sum(w * tv) / np.sum(w)
        yw = np.sum(w * cv) / np.sum(w)
        ws = np.sum(w * (tv - xw) * (cv - yw)) / np.sum(w * (tv - xw) ** 2)
        wi = yw - ws * xw
        w_r2_ref = 1.0 - np.sum(w * (cv - (wi + ws * tv)) ** 2) / np.sum(w * (cv - yw) ** 2)

        assert float(df_out.loc[tid, "Historical_LRR_R2"]) == pytest.approx(r2_ref, abs=1e-9)
        assert float(df_out.loc[tid, "WLR_C_m_yr"]) == pytest.approx(ws, abs=1e-9)
        assert float(df_out.loc[tid, "WLR_C_R2"]) == pytest.approx(w_r2_ref, abs=1e-9)


def test_morphometrics_and_dynamics_reach_id_isolation(tmp_path: Path) -> None:
    """When Reach_ID exists with >=2 reaches, morphometrics & dynamics isolate per reach; absent -> zero schema change."""
    import numpy as np
    from river_analysis.morphometrics import compute_morphometrics
    from river_analysis.dynamics import classify_channel_dynamics

    crs = "EPSG:32645"
    x0, y0 = 500000.0, 2800000.0
    t_geoms, t_recs, i_geoms, i_recs = [], [], [], []
    # Reach A: narrow curved gorge (W ~ 100 m); Reach B: wide straight braided (W ~ 3000 m)
    for i in range(10):
        tid = i + 1
        y = y0 + i * 100.0
        amp = 40.0 * np.sin(i * 0.8)
        t_geoms.append(LineString([(x0, y), (x0 + 500.0, y)]))
        t_recs.append({"TransectID": tid, "Reach_ID": "Gorge"})
        for d_str, shift in (("2020-01-01", 0.0), ("2022-01-01", 10.0)):
            xr = x0 + 100.0 + amp + shift
            i_geoms.extend([Point(xr, y), Point(xr + 100.0, y)])
            i_recs.extend([
                {"TransectID": tid, "Bank_Side": "Right", "Date": d_str, "Uncy_m": 2.0},
                {"TransectID": tid, "Bank_Side": "Left", "Date": d_str, "Uncy_m": 2.0},
            ])
    for i in range(10):
        tid = 11 + i
        y = y0 + 2000.0 + i * 500.0
        t_geoms.append(LineString([(x0, y), (x0 + 5000.0, y)]))
        t_recs.append({"TransectID": tid, "Reach_ID": "Braided"})
        for d_str, shift in (("2020-01-01", 0.0), ("2022-01-01", 10.0)):
            xr = x0 + 500.0 + shift
            i_geoms.extend([Point(xr, y), Point(xr + 3000.0, y)])
            i_recs.extend([
                {"TransectID": tid, "Bank_Side": "Right", "Date": d_str, "Uncy_m": 2.0},
                {"TransectID": tid, "Bank_Side": "Left", "Date": d_str, "Uncy_m": 2.0},
            ])

    gp = tmp_path / "two_reaches.gpkg"
    write_vector(str(gp), t_geoms, t_recs, crs=crs, layer="Transects")
    write_vector(str(gp), i_geoms, i_recs, crs=crs, layer="Intersects")

    m_res = compute_morphometrics(
        transects=str(gp),
        intersects=str(gp),
        transects_layer="Transects",
        intersects_layer="Intersects",
        write_output=False,
    )
    df_m = m_res["records_df"].set_index("TransectID")
    # Per-reach Norm_Width should be ~1.0 within BOTH the 100 m gorge and 3000 m braided reach!
    assert df_m.loc[5, "Norm_Width"] == pytest.approx(1.0, abs=0.2)
    assert df_m.loc[15, "Norm_Width"] == pytest.approx(1.0, abs=0.1)
    # First transect of Braided reach must NOT bleed curvature from Gorge reach
    assert abs(float(df_m.loc[11, "Curv_Lag_Up5"])) < 1e-6
    assert df_m.loc[15, "Reach_Planform_Hint"] == "Braided_or_Wide"
    assert df_m.loc[5, "Reach_Planform_Hint"] != "Braided_or_Wide"

    # Zero schema change when Reach_ID is absent
    t_recs_no_reach = [{"TransectID": r["TransectID"]} for r in t_recs]
    gp_nr = tmp_path / "no_reach.gpkg"
    write_vector(str(gp_nr), t_geoms, t_recs_no_reach, crs=crs, layer="Transects")
    write_vector(str(gp_nr), i_geoms, i_recs, crs=crs, layer="Intersects")
    m_nr = compute_morphometrics(
        transects=str(gp_nr),
        intersects=str(gp_nr),
        transects_layer="Transects",
        intersects_layer="Intersects",
        write_output=False,
    )
    assert "Reach_ID" not in m_nr["records_df"].columns

    # dynamics.py per-reach fallback width when Normal_Wetted_Width_m is missing on a transect
    d_recs = [
        {"TransectID": 1, "Reach_ID": "Gorge", "Normal_Wetted_Width_m": 100.0, "NBM_2020_2022_L_m": 20.0, "NBM_2020_2022_R_m": -20.0, "LoD_2020_2022_L_m": 2.0, "LoD_2020_2022_R_m": 2.0},
        {"TransectID": 2, "Reach_ID": "Gorge", "Normal_Wetted_Width_m": None, "NBM_2020_2022_L_m": 20.0, "NBM_2020_2022_R_m": -20.0, "LoD_2020_2022_L_m": 2.0, "LoD_2020_2022_R_m": 2.0},
        {"TransectID": 3, "Reach_ID": "Braided", "Normal_Wetted_Width_m": 3000.0, "NBM_2020_2022_L_m": 20.0, "NBM_2020_2022_R_m": -20.0, "LoD_2020_2022_L_m": 2.0, "LoD_2020_2022_R_m": 2.0},
    ]
    d_geoms = [LineString([(x0, y0), (x0 + 100.0, y0)]), LineString([(x0, y0 + 100.0), (x0 + 100.0, y0 + 100.0)]), LineString([(x0, y0 + 500.0), (x0 + 3000.0, y0 + 500.0)])]
    gp_dyn = tmp_path / "dyn_reach.gpkg"
    write_vector(str(gp_dyn), d_geoms, d_recs, crs=crs, layer="Transects")
    d_res = classify_channel_dynamics(str(gp_dyn), transects_layer="Transects", write_output=False)
    # tid=2 is in Gorge (fallback w_mean=100 m), NOT global 1550 m -> 40 m widening is clearly detected vs Stable!
    rec_by_tid = {r["TransectID"]: r for r in d_res["transects_vl"].records}
    assert rec_by_tid[2]["WidthChange_Degree_2020_2022"] == rec_by_tid[1]["WidthChange_Degree_2020_2022"]
    assert rec_by_tid[2]["Process_2020_2022"] == rec_by_tid[1]["Process_2020_2022"]
    assert rec_by_tid[2]["Process_2020_2022"] != rec_by_tid[3]["Process_2020_2022"]


def test_station_m_path_integral_varying_k() -> None:
    """Station_m integrates ds/k_seg along the baseline instead of dividing cumulative s by local k."""
    from river_analysis.change import _compute_true_baseline_stations

    # 1) Exact piecewise check (including mid-segment interpolation) with mocked varying k
    bl = LineString([(0.0, 0.0), (1000.0, 0.0), (2000.0, 0.0), (3000.0, 0.0)])
    raw_q = np.array([0.0, 500.0, 1000.0, 1500.0, 2000.0, 3000.0])
    fake_k = np.array([1.0, 1.02, 1.0])
    with mock.patch("river_analysis.change.compute_local_scale_factors", return_value=(fake_k, fake_k ** 2)):
        got = _compute_true_baseline_stations(bl, raw_q, "EPSG:32645", max_segment_length_m=0.0)
    expected = np.array([
        0.0,
        500.0 / 1.0,
        1000.0 / 1.0,
        1000.0 / 1.0 + 500.0 / 1.02,
        1000.0 / 1.0 + 1000.0 / 1.02,
        1000.0 / 1.0 + 1000.0 / 1.02 + 1000.0 / 1.0,
    ])
    np.testing.assert_allclose(got, expected, rtol=0.0, atol=1e-9)

    # 2) Continental custom TM baseline vs WGS84 geodesic length (beats old raw_s / k_local by km)
    tm_crs = pyproj.CRS.from_proj4(
        "+proj=tmerc +lat_0=29.20357 +lon_0=94.121565 +k=0.9998 +x_0=500000 +y_0=0 +datum=WGS84 +units=m +no_defs"
    )
    tf = pyproj.Transformer.from_crs("EPSG:4326", tm_crs, always_xy=True).transform
    lons = np.linspace(82.44, 94.121565, 25)
    lats = np.full_like(lons, 29.5)
    pts_xy = [tf(float(lo), float(la)) for lo, la in zip(lons, lats)]
    bl_tm = LineString(pts_xy)
    geod = pyproj.Geod(ellps="WGS84")
    geod_total_m = float(geod.line_length(lons.tolist(), lats.tolist()))

    raw_end = np.array([bl_tm.length])
    true_end = float(_compute_true_baseline_stations(bl_tm, raw_end, tm_crs)[0])
    _, _ = compute_local_scale_factors([Point(pts_xy[-1])], tm_crs)
    k_end = float(compute_local_scale_factors([Point(pts_xy[-1])], tm_crs)[0][0])
    naive_end = bl_tm.length / k_end

    # Path integral matches geodesic length within ~0.05%, while naive raw/k_local drifts by km
    assert abs(true_end - geod_total_m) < 500.0
    assert abs(naive_end - geod_total_m) > 3000.0
    assert abs(true_end - geod_total_m) < abs(naive_end - geod_total_m) * 0.1


def test_bank_rates_lrr_p_n_epochs_t_span_and_zero_variance(tmp_path: Path) -> None:
    """_compute_bank_rates and analyze_bank_change preserve LRR_*_p, N_Epochs_*, and T_Span_yr with NaN guards."""
    from scipy.stats import linregress

    # n=2: N_Epochs_R == 2, T_Span_yr ~ 2.0, LRR_R_p and LRR_R_R2 are NaN
    r2 = _compute_bank_rates(
        [
            {"date": datetime.date(2020, 1, 1), "ray_dist": 100.0, "uncy": 5.0},
            {"date": datetime.date(2022, 1, 1), "ray_dist": 120.0, "uncy": 5.0},
        ],
        bank_suffix="R",
        baseline_geom=None,
        nbm_field_name="NBM_R",
    )
    assert r2["N_Epochs_R"] == 2
    assert r2["T_Span_yr"] == pytest.approx((datetime.date(2022, 1, 1) - datetime.date(2020, 1, 1)).days / 365.25, abs=1e-9)
    assert math.isnan(r2["LRR_R_p"])
    assert math.isnan(r2["LRR_R_R2"])

    # n=4 with clear linear trend + small jitter: LRR_R_p matches scipy.stats.linregress
    dates4 = [datetime.date(2016, 1, 1), datetime.date(2018, 1, 1), datetime.date(2020, 1, 1), datetime.date(2022, 1, 1)]
    dists4 = [100.0, 118.0, 141.0, 160.0]
    t4 = [(d - dates4[0]).days / 365.25 for d in dates4]
    ref = linregress(t4, dists4)
    r4 = _compute_bank_rates(
        [{"date": d, "ray_dist": y, "uncy": 5.0} for d, y in zip(dates4, dists4)],
        bank_suffix="R",
        baseline_geom=None,
        nbm_field_name="NBM_R",
    )
    assert r4["N_Epochs_R"] == 4
    assert r4["T_Span_yr"] == pytest.approx(t4[-1], abs=1e-9)
    assert r4["LRR_R_p"] == pytest.approx(float(ref.pvalue), rel=1e-9, abs=1e-12)
    assert r4["LRR_R_R2"] == pytest.approx(float(ref.rvalue ** 2), rel=1e-9)

    # n=4 with zero variance in distances -> LRR_R_m_yr == 0, LRR_R_p and LRR_R_R2 are NaN
    r_const = _compute_bank_rates(
        [{"date": d, "ray_dist": 100.0, "uncy": 5.0} for d in dates4],
        bank_suffix="L",
        baseline_geom=None,
        nbm_field_name="NBM_L",
    )
    assert r_const["N_Epochs_L"] == 4
    assert r_const["LRR_L_m_yr"] == pytest.approx(0.0, abs=1e-12)
    assert math.isnan(r_const["LRR_L_p"])
    assert math.isnan(r_const["LRR_L_R2"])

    # End-to-end Tool 2.1 emits LRR_L_p, LRR_R_p, N_Epochs_L, N_Epochs_R, T_Span_yr
    # with Left spanning 2016-2020 (4 yr) and Right spanning 2016-2022 (6 yr)
    ys = np.linspace(3001000.0, 3000000.0, 11)
    lb = [LineString([(500200.0 + s, float(y)) for y in ys]) for s in (0.0, 15.0, 35.0)]
    l_recs = [{"DSAS_date": f"01/01/{yr}", "DSAS_uncy": 5.0} for yr in (2016, 2018, 2020)]
    rb = [LineString([(500000.0 + s, float(y)) for y in ys]) for s in (0.0, 12.0, 30.0, 48.0)]
    r_recs = [{"DSAS_date": f"01/01/{yr}", "DSAS_uncy": 5.0} for yr in (2016, 2018, 2020, 2022)]
    write_vector(str(tmp_path / "span.gpkg"), lb, l_recs, crs="EPSG:32645", layer="LB")
    write_vector(str(tmp_path / "span.gpkg"), rb, r_recs, crs="EPSG:32645", layer="RB")

    res = analyze_bank_change(
        left_bank=f"{tmp_path / 'span.gpkg'}|layername=LB",
        right_bank=f"{tmp_path / 'span.gpkg'}|layername=RB",
        transect_spacing=250.0,
        out_transects=str(tmp_path / "out_span.gpkg"),
    )
    df = res.transects_df
    for col in ("LRR_L_p", "LRR_R_p", "N_Epochs_L", "N_Epochs_R", "T_Span_yr", "Station_m"):
        assert col in df.columns
    assert (df["N_Epochs_L"] == 3).all()
    assert (df["N_Epochs_R"] == 4).all()
    assert float(df["T_Span_yr"].iloc[0]) == pytest.approx(6.0, abs=0.02)
    assert np.all(np.isfinite(df["LRR_R_p"]))


def test_hickin_peak_constants_exported_and_linked() -> None:
    """Single source of truth for Hickin curvature-ratio band in dynamics.py."""
    from river_analysis.dynamics import (
        DEFAULT_DYNAMICS_CONFIG,
        HICKIN_PEAK_MAX,
        HICKIN_PEAK_MIN,
    )

    assert HICKIN_PEAK_MIN == 2.0
    assert HICKIN_PEAK_MAX == 3.2
    assert DEFAULT_DYNAMICS_CONFIG["hickin_lower"] == HICKIN_PEAK_MIN
    assert DEFAULT_DYNAMICS_CONFIG["hickin_upper"] == HICKIN_PEAK_MAX


def test_tool22_year_only_period_combinations_resolve_non_jan1_dates(tmp_path: Path) -> None:
    """Year-only tokens resolve against unique non-Jan-1 dates; ambiguous/unmatched raise ValueError."""
    gpkg = tmp_path / "year_only.gpkg"
    t_geoms = [LineString([(500000.0, 3000000.0), (500500.0, 3000000.0)])]
    write_vector(str(gpkg), t_geoms, [{"TransectID": 1}], crs="EPSG:32645", layer="Transects")
    write_vector(
        str(gpkg),
        [LineString([(500000.0, 2999900.0), (500000.0, 3000100.0)])],
        [{"Name": "BL"}],
        crs="EPSG:32645",
        layer="Baseline",
    )
    i_geoms = [
        Point(500100.0, 3000000.0), Point(500300.0, 3000000.0),
        Point(500140.0, 3000000.0), Point(500320.0, 3000000.0),
    ]
    i_recs = [
        {"TransectID": 1, "Bank_Side": "Right", "Date": "15/10/1996", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Left", "Date": "15/10/1996", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Right", "Date": "15/10/2000", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Left", "Date": "15/10/2000", "Uncy_m": 10.0},
    ]
    write_vector(str(gpkg), i_geoms, i_recs, crs="EPSG:32645", layer="Intersects")

    res = calculate_custom_period_change(
        transects=str(gpkg),
        intersects=str(gpkg),
        baseline=str(gpkg),
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
        date_field="Date",
        period_combinations=[("1996", "2000")],
        write_output=False,
    )
    assert res["periods"] == [("1996-10-15", "2000-10-15")]
    rec = res["transects_vl"].records[0]
    for col in (
        "NBM_1996_2000_L_m",
        "NBM_1996_2000_R_m",
        "EPR_1996_2000_L_m_yr",
        "EPR_1996_2000_R_m_yr",
        "LoD_1996_2000_L_m",
        "LoD_1996_2000_R_m",
    ):
        assert col in rec and rec[col] is not None

    with pytest.raises(ValueError, match="Available survey dates"):
        calculate_custom_period_change(
            transects=str(gpkg),
            intersects=str(gpkg),
            baseline=str(gpkg),
            transects_layer="Transects",
            intersects_layer="Intersects",
            baseline_layer="Baseline",
            date_field="Date",
            period_combinations=[("1980", "1985")],
            write_output=False,
        )

    # Ambiguous year-only token when two dates exist in 2020
    gpkg_amb = tmp_path / "ambig.gpkg"
    write_vector(str(gpkg_amb), t_geoms, [{"TransectID": 1}], crs="EPSG:32645", layer="Transects")
    write_vector(
        str(gpkg_amb),
        [LineString([(500000.0, 2999900.0), (500000.0, 3000100.0)])],
        [{"Name": "BL"}],
        crs="EPSG:32645",
        layer="Baseline",
    )
    amb_geoms = [
        Point(500100.0, 3000000.0), Point(500300.0, 3000000.0),
        Point(500120.0, 3000000.0), Point(500310.0, 3000000.0),
    ]
    amb_recs = [
        {"TransectID": 1, "Bank_Side": "Right", "Date": "2020-03-15", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Left", "Date": "2020-03-15", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Right", "Date": "2020-10-15", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Left", "Date": "2020-10-15", "Uncy_m": 10.0},
    ]
    write_vector(str(gpkg_amb), amb_geoms, amb_recs, crs="EPSG:32645", layer="Intersects")
    with pytest.raises(ValueError, match="Ambiguous year-only period token"):
        calculate_custom_period_change(
            transects=str(gpkg_amb),
            intersects=str(gpkg_amb),
            baseline=str(gpkg_amb),
            transects_layer="Transects",
            intersects_layer="Intersects",
            baseline_layer="Baseline",
            date_field="Date",
            period_combinations=[("2020", "2021")],
            write_output=False,
        )


def test_tool22_to_24_in_memory_sparse_first_transect_preserves_all_periods(tmp_path: Path) -> None:
    """When Transect 1 misses a bank hit in a custom period, Tool 2.4 still discovers & classifies it in memory."""
    gpkg = tmp_path / "sparse_t1.gpkg"
    t_geoms = [
        LineString([(500000.0, 3000000.0), (500500.0, 3000000.0)]),
        LineString([(500000.0, 3000200.0), (500500.0, 3000200.0)]),
    ]
    write_vector(
        str(gpkg),
        t_geoms,
        [
            {
                "TransectID": 1,
                "NBM_1996_2025_L_m": 10.0,
                "NBM_1996_2025_R_m": 12.0,
                "Width_1996_m": 200.0,
                "Width_2000_m": 210.0,
                "Width_2025_m": 220.0,
                "Hickin_Rc_W": 2.5,
                "Reach_Planform_Hint": "Meandering",
            },
            {
                "TransectID": 2,
                "NBM_1996_2025_L_m": 15.0,
                "NBM_1996_2025_R_m": 18.0,
                "Width_1996_m": 200.0,
                "Width_2000_m": 210.0,
                "Width_2025_m": 220.0,
                "Hickin_Rc_W": 2.5,
                "Reach_Planform_Hint": "Meandering",
            },
        ],
        crs="EPSG:32645",
        layer="Transects",
    )
    write_vector(
        str(gpkg),
        [LineString([(500000.0, 2999900.0), (500000.0, 3000300.0)])],
        [{"Name": "BL"}],
        crs="EPSG:32645",
        layer="Baseline",
    )
    # Transect 1 is missing the 2000 Right bank hit; Transect 2 has all hits
    i_geoms = [
        Point(500100.0, 3000000.0), Point(500300.0, 3000000.0),
        Point(500320.0, 3000000.0),
        Point(500100.0, 3000200.0), Point(500300.0, 3000200.0),
        Point(500130.0, 3000200.0), Point(500330.0, 3000200.0),
    ]
    i_recs = [
        {"TransectID": 1, "Bank_Side": "Right", "Date": "15/10/1996", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Left", "Date": "15/10/1996", "Uncy_m": 10.0},
        {"TransectID": 1, "Bank_Side": "Left", "Date": "15/10/2000", "Uncy_m": 10.0},
        {"TransectID": 2, "Bank_Side": "Right", "Date": "15/10/1996", "Uncy_m": 10.0},
        {"TransectID": 2, "Bank_Side": "Left", "Date": "15/10/1996", "Uncy_m": 10.0},
        {"TransectID": 2, "Bank_Side": "Right", "Date": "15/10/2000", "Uncy_m": 10.0},
        {"TransectID": 2, "Bank_Side": "Left", "Date": "15/10/2000", "Uncy_m": 10.0},
    ]
    write_vector(str(gpkg), i_geoms, i_recs, crs="EPSG:32645", layer="Intersects")

    cp_res = calculate_custom_period_change(
        transects=str(gpkg),
        intersects=str(gpkg),
        baseline=str(gpkg),
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
        date_field="Date",
        period_combinations=[("1996", "2000")],
        write_output=False,
    )
    t_vl = cp_res["transects_vl"]
    # Rectangular schema: even Transect 1 has every created key initialized
    assert "NBM_1996_2000_R_m" in t_vl.records[0]
    assert t_vl.records[0]["NBM_1996_2000_R_m"] is None

    dyn_res = classify_channel_dynamics(
        transects=str(gpkg),
        period_mode="User-Specified Custom Period Pairs",
        period_combinations=[("1996", "2000")],
        date_field="Date",
        write_output=False,
        _transects_vl=t_vl,
    )
    out_vl = dyn_res["transects_vl"]
    all_keys = {k for rec in out_vl.records for k in rec.keys()}
    assert "Migration_1996_2000_m" in all_keys
    assert "Process_1996_2000" in all_keys
    assert "Fluvial_Regime_1996_2000" in all_keys
    assert "Stability_Hazard_1996_2000" in all_keys
    assert out_vl.records[1]["Fluvial_Regime_1996_2000"] is not None
