# -*- coding: utf-8 -*-
"""
Unit tests for all 7 `reporting.py` bug fixes and `src/river_analysis/anomalies.py`
zero-fabrication POI & Anomaly detection engine.
"""
from __future__ import annotations

import ast
import json
import math
from pathlib import Path
from typing import List

import numpy as np
import pandas as pd
import pyproj
import pytest
from click.testing import CliRunner
from shapely.geometry import LineString

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_PKG_DIR = REPO_ROOT / "src" / "river_analysis"


def _make_transects_vl(
    n_transects: int = 80,
    spacing_m: float = 100.0,
    extra_cols: dict | None = None,
):
    from river_analysis.io import VectorLayer

    geoms: List[LineString] = []
    recs: List[dict] = []
    for i in range(n_transects):
        y = float(i) * spacing_m
        geoms.append(LineString([(500000.0, 2700000.0 + y), (501000.0, 2700000.0 + y)]))
        rec = {
            "TransectID": i + 1,
            "Station_m": y,
            "C_curr_m": 500.0,
            "Normal_Wetted_Width_m": 200.0,
            "Mean_Width_m": 200.0,
            "Width_2024_m": 200.0,
            "Scale_Correction_k": 1.0,
            "Cross_Bank_Flag": 0,
            "Mean_Uncy_m": 5.0,
        }
        if extra_cols:
            for k, v in extra_cols.items():
                rec[k] = v[i] if isinstance(v, (list, np.ndarray)) else v
        recs.append(rec)
    return VectorLayer(
        geometries=geoms,
        records=recs,
        crs=pyproj.CRS.from_epsg(32645),
        layer_name="Transects",
        geom_type="LineString",
    )


def _make_intersects_df(
    n_transects: int = 80,
    years: List[int] | None = None,
    slope_r: np.ndarray | None = None,
    slope_l: np.ndarray | None = None,
    noise_sd: float = 2.0,
    uncy_m: float = 5.0,
    systemic_year_idx: int | None = None,
    systemic_shift_m: float = 40.0,
    jump_tid: int | None = None,
    jump_year_idx: int | None = None,
    jump_m: float = 80.0,
    seed: int = 123,
) -> pd.DataFrame:
    yrs = years if years is not None else list(range(2013, 2025))
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_transects):
        tid = i + 1
        sr = float(slope_r[i]) if slope_r is not None else 0.0
        sl = float(slope_l[i]) if slope_l is not None else 0.0
        for yi, yr in enumerate(yrs):
            dt = yi
            sys_off = systemic_shift_m if (systemic_year_idx is not None and yi >= systemic_year_idx) else 0.0
            jmp_off = jump_m if (jump_tid == tid and jump_year_idx is not None and yi >= jump_year_idx) else 0.0
            # Right bank: +dist = channelward (accretion)
            r_dist = 400.0 + sr * dt + sys_off + jmp_off + float(rng.normal(0.0, noise_sd))
            # Left bank: ray_dist negated in change.py/anomalies.py so -sl moves toward +ray_dist
            l_dist = 600.0 - sl * dt + float(rng.normal(0.0, noise_sd))
            rows.append({
                "TransectID": tid,
                "Bank_Side": "Right",
                "Date": f"15/10/{yr}",
                "ray_dist": r_dist,
                "Uncy_m": uncy_m,
                "Selected": 1,
            })
            rows.append({
                "TransectID": tid,
                "Bank_Side": "Left",
                "Date": f"15/10/{yr}",
                "ray_dist": l_dist,
                "Uncy_m": uncy_m,
                "Selected": 1,
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 1. All 7 reporting.py bug fixes
# ---------------------------------------------------------------------------


def test_reporting_all_seven_bug_fixes(tmp_path: Path) -> None:
    from river_analysis.reporting import (
        _adaptive_round,
        _get_hickin_peak_band,
        generate_insight_plots,
        generate_summary_statistics,
    )

    # Bug 2: Adaptive rounding preserves tiny curvature / gradient magnitudes
    assert _adaptive_round(0.00034567) == pytest.approx(0.0003457, rel=1e-4)
    assert _adaptive_round(1.23456e-6) > 0.0
    assert _adaptive_round(1.23456e-6) == pytest.approx(1.235e-6, rel=1e-3)
    assert _adaptive_round(12.3456) == pytest.approx(12.346, abs=1e-6)

    # Bug 4: Single Hickin band constant imported directly from river_analysis.dynamics
    from river_analysis.dynamics import HICKIN_PEAK_MAX, HICKIN_PEAK_MIN

    h_min, h_max = _get_hickin_peak_band()
    assert h_min == pytest.approx(HICKIN_PEAK_MIN, abs=1e-9)
    assert h_max == pytest.approx(HICKIN_PEAK_MAX, abs=1e-9)

    # Synthetic dataframe covering Bugs 1, 2, 3, 6, 7
    df = pd.DataFrame({
        "TransectID": [1, 2, 3, 4, 5],
        "EPR_L_m_yr": [-5.0, -2.0, 1.0, 0.0, 3.0],
        "EPR_R_m_yr": [-4.0, 2.0, 1.0, -1.0, 0.0],
        "NBM_2020_2024_L_m": [-20.0, -8.0, 4.0, 0.0, 12.0],
        "NBM_2020_2024_R_m": [-16.0, 8.0, 4.0, -4.0, 0.0],
        "Migration_2020_2024_m": [-10.0, -5.0, 15.0, 0.0, 20.0],
        "WidthChange_2020_2024_m": [2.0, -1.0, 3.0, 0.0, 1.0],
        "Curv_Center_1_m": [0.00025, 0.00035, 0.00015, 0.00045, 0.00020],
        "Curv_Grad": [1.5e-6, 2.5e-6, -1.2e-6, 3.1e-6, -0.8e-6],
        "Hickin_Rc_W": [2.2, 2.8, 3.1, 4.5, 5.0],
        "Vel_C_m_yr": [-2.5, -1.2, 3.7, 0.0, 5.0],
        "Normal_Wetted_Width_m": [200.0] * 5,
        "Stability_Hazard_2020_2024": ["High", "Critical", "Low", "Low", "Insufficient Data"],
        "Fluvial_Regime_2020_2024": ["Critical Meander Cut-off Geometry", "Stable", "Stable", "Stable", "Insufficient Data"],
    })
    tables = generate_summary_statistics(transects="unused.gpkg", transects_df=df)

    # Bug 2 in Table 2
    t2 = tables["morphometrics"]
    curv_mean = float(t2.loc[t2["Metric_Field"] == "Curv_Center_1_m", "Mean_Val"].iloc[0])
    grad_mean = float(t2.loc[t2["Metric_Field"] == "Curv_Grad", "Mean_Val"].iloc[0])
    assert curv_mean == pytest.approx(0.00028, rel=1e-2)
    assert grad_mean != 0.0

    # Bug 1 in Table 3: Leftward_Shift_Pct / Rightward_Shift_Pct + separate bank retreat shares
    t3 = tables["regimes_hazards"]
    assert "Erosion_Pct" not in t3.columns
    assert "Accretion_Pct" not in t3.columns
    assert "Leftward_Shift_Pct" in t3.columns
    assert "Rightward_Shift_Pct" in t3.columns
    assert "Left_Bank_Retreat_Pct" in t3.columns
    assert "Right_Bank_Retreat_Pct" in t3.columns

    # Bug 3, 6, 7 in Table 5
    t5 = tables["executive"]
    assert "Spread_Type" in t5.columns
    assert "Insufficient_Data_Count" in t5.columns
    # No "Avulsion" overclaim anywhere
    assert not t5["Key_Indicator"].astype(str).str.contains("Avulsion", case=False).any()
    assert t5["Key_Indicator"].astype(str).str.contains("Meander Neck-Constriction Candidate Share").any()
    # Spread_Type distinguishes IQR vs SD
    h_row = t5.loc[t5["Key_Indicator"].str.contains("Hickin-Nanson")].iloc[0]
    assert h_row["Spread_Type"] == "IQR"
    epr_row = t5.loc[t5["Key_Indicator"].str.contains("Left Bankline Migration Rate")].iloc[0]
    assert epr_row["Spread_Type"] == "SD"
    # Migration executive row must NOT put lateral shift under Erosion_Mean/Accretion_Mean
    mig_row = t5.loc[t5["Key_Indicator"].str.contains("Centerline Lateral Shift")].iloc[0]
    assert math.isnan(float(mig_row["Erosion_Mean"]))
    assert math.isnan(float(mig_row["Accretion_Mean"]))
    assert math.isfinite(float(mig_row["Leftward_Shift_Mean"]))
    # Hazard denominator excludes "Insufficient Data" (2/4 = 50.0%, NOT 2/5 = 40.0%)
    hz_row = t5.loc[t5["Key_Indicator"].str.contains("High & Critical Stability Hazard")].iloc[0]
    assert float(hz_row["Value_Mean_or_Total"]) == pytest.approx(50.0, abs=0.1)
    assert int(hz_row["Insufficient_Data_Count"]) == 1
    assert hz_row["Unit"] == "% of classifiable"
    # Neck-constriction share denominator excludes "Insufficient Data" (1/4 = 25.0%, NOT 1/5 = 20.0%)
    nc_row = t5.loc[t5["Key_Indicator"].str.contains("Meander Neck-Constriction Candidate Share")].iloc[0]
    assert float(nc_row["Value_Mean_or_Total"]) == pytest.approx(25.0, abs=0.1)
    assert int(nc_row["Insufficient_Data_Count"]) == 1

    # Bug 5: Fig 7 works both with real PI95 half-widths and with honest fallback
    fig_pi = generate_insight_plots(
        out_figures_dir=str(tmp_path / "figs_pi"),
        transects_df=df,
        forecast_result=None,
        diagnostics_json_path=None,
        exp_json_path=None,
        pi95_halfwidths=10.0,
    )
    assert Path(fig_pi["fig6"]).exists() and Path(fig_pi["fig7"]).exists()


# ---------------------------------------------------------------------------
# 2. anomalies.py statistical & QA verification
# ---------------------------------------------------------------------------


def test_anomalies_synthetic_hotspot_and_mk_recovery(tmp_path: Path) -> None:
    from river_analysis.anomalies import VALID_EVIDENCE_LEVELS, VALID_POI_CLASSES, detect_anomalies_and_pois

    n_t = 80
    slope_r = np.zeros(n_t)
    # Inject a strong 10-transect hotspot moving at -25 m/yr
    slope_r[35:45] = -25.0
    vl = _make_transects_vl(n_transects=n_t)
    idf = _make_intersects_df(n_transects=n_t, slope_r=slope_r, noise_sd=1.5, uncy_m=4.0, seed=7)

    out_gpkg = tmp_path / "anom.gpkg"
    out_gj = tmp_path / "anom.geojson"
    out_csv = tmp_path / "csv"
    res = detect_anomalies_and_pois(
        transects=vl,
        intersects=idf,
        out_gpkg=str(out_gpkg),
        out_geojson=str(out_gj),
        out_csv_dir=str(out_csv),
        n_permutations=499,
        seed=42,
    )
    pdf = res.pois_df
    assert not pdf.empty
    assert set(pdf["POI_Class"]).issubset(VALID_POI_CLASSES)
    assert set(pdf["Evidence_Level"]).issubset(VALID_EVIDENCE_LEVELS)

    # MK/Sen trend recovery inside injected cluster
    mk_hits = pdf[
        (pdf["POI_Class"] == "GEOMORPHIC_POI")
        & (pdf["POI_Category"].str.contains("Significant Bank Trend"))
        & (pdf["Bank_Side"] == "Right")
    ]
    mk_tids = set(mk_hits["Transect_ID"].astype(int).tolist())
    assert len(mk_tids & set(range(36, 46))) >= 8

    # Gi* hotspot recovery inside injected cluster
    gi_hits = pdf[pdf["POI_Category"] == "Spatial Migration Hotspot (Gi*)"]
    gi_tids = set(gi_hits["Transect_ID"].astype(int).tolist())
    assert len(gi_tids & set(range(36, 46))) >= 5
    assert (gi_hits["p_FDR"] < 0.05).all()

    # Check persisted outputs: CSV, GPKG, EPSG:4326 GeoJSON
    assert out_gpkg.exists()
    assert out_gj.exists()
    assert (out_csv / "Summary_Stats_POIs_And_Anomalies.csv").exists()
    assert (out_csv / "QA_Flag_Summary.csv").exists()
    gj_data = json.loads(out_gj.read_text(encoding="utf-8"))
    assert gj_data["type"] == "FeatureCollection"
    assert len(gj_data["features"]) > 0
    props0 = gj_data["features"][0]["properties"]
    for req in (
        "Lat", "Lon", "Station_km", "Reach_ID", "POI_Class", "POI_Category",
        "Evidence_Level", "Metric_Name", "Metric_Value", "Robust_Z",
        "Gi_Star_Z", "p_raw", "p_FDR", "Epoch_or_Period",
        "Data_Quality_Flag", "Confidence_Caveat",
    ):
        assert req in props0


def test_anomalies_null_fdr_control() -> None:
    from river_analysis.anomalies import detect_anomalies_and_pois

    n_t = 80
    vl = _make_transects_vl(n_transects=n_t)
    idf = _make_intersects_df(n_transects=n_t, noise_sd=3.0, uncy_m=5.0, seed=99)

    res = detect_anomalies_and_pois(
        transects=vl,
        intersects=idf,
        fdr_q=0.05,
        n_permutations=299,
        seed=42,
    )
    pdf = res.pois_df
    if pdf.empty:
        return
    # Pure noise: FDR-flagged Gi* stations should stay <= ~q*n (allow generous finite-sample slack)
    gi_n = int(pdf["POI_Category"].str.contains(r"Gi\*").sum())
    assert gi_n <= 8, f"Too many false-positive Gi* flags on pure noise: {gi_n}/{n_t}"
    mk_n = int(pdf["POI_Category"].str.contains("Significant Bank Trend").sum())
    assert mk_n <= 8, f"Too many false-positive MK flags on pure noise: {mk_n}/{n_t}"


def test_anomalies_cross_bank_isolation_and_systemic_suppression() -> None:
    from river_analysis.anomalies import detect_anomalies_and_pois

    n_t = 50
    cb = [1 if i == 10 else 0 for i in range(n_t)]
    slope_r = np.zeros(n_t)
    slope_r[10] = -40.0  # extreme trend on cross-bank transect must NOT become a geomorphic POI!
    vl = _make_transects_vl(n_transects=n_t, extra_cols={"Cross_Bank_Flag": cb})

    # Inject a systemic reach-wide shift of +40 m in year index 5 (LoD ~ 7 m)
    idf = _make_intersects_df(
        n_transects=n_t,
        slope_r=slope_r,
        noise_sd=1.0,
        uncy_m=5.0,
        systemic_year_idx=5,
        systemic_shift_m=40.0,
        jump_tid=25,
        jump_year_idx=5,
        jump_m=50.0,
        seed=11,
    )
    res = detect_anomalies_and_pois(transects=vl, intersects=idf, n_permutations=199, seed=42)
    pdf = res.pois_df

    # Transect 11 (index 10) must appear ONLY as QA_ANOMALY, never GEOMORPHIC_POI
    t11 = pdf[pdf["Transect_ID"] == 11]
    assert not t11.empty
    assert (t11["POI_Class"] == "QA_ANOMALY").all()
    assert (t11["POI_Category"] == "QA_CROSS_BANK").any()

    # Systemic shift interval must be flagged and suppress jumps in that interval
    assert len(res.systemic_shift_intervals) >= 1
    assert (pdf["POI_Category"] == "QA_SYSTEMIC_SHIFT").any()
    sys_period = res.systemic_shift_intervals[0].split(":", 1)[1]
    jumps_in_sys = pdf[
        (pdf["POI_Category"] == "Abrupt Single-Interval Bank Jump")
        & (pdf["Epoch_or_Period"] == sys_period)
    ]
    assert jumps_in_sys.empty


def test_anomalies_pettitt_and_reproducibility_and_model_diag() -> None:
    from river_analysis.anomalies import detect_anomalies_and_pois

    n_t = 40
    slope_r = np.zeros(n_t)
    slope_r[15:22] = -20.0
    vl = _make_transects_vl(
        n_transects=n_t,
        extra_cols={
            "Reach_Planform_Hint": ["Meandering"] * n_t,
            "Neck_Width_Ratio": [1.0 if i == 5 else 10.0 for i in range(n_t)],
        },
    )
    idf = _make_intersects_df(n_transects=n_t, slope_r=slope_r, noise_sd=1.5, uncy_m=4.0, seed=17)

    # 16-epoch planform series with an unmistakable step change in Effective_Width_m
    ep_df = pd.DataFrame({
        "Reach_ID": ["R1"] * 16,
        "Date": [f"{2008 + k}-10-15" for k in range(16)],
        "Effective_Width_m": [200.0 + (k % 2) for k in range(8)] + [450.0 + (k % 2) for k in range(8)],
    })
    fc_diag = {
        "holdout_y_true": [0.0, 5.0, 100.0],
        "holdout_y_pred": [1.0, 4.0, 10.0],
        "holdout_tids": [1, 2, 3],
        "horizon_summary_df": [{"Year": 2026, "Buf_95_m": 25.0}],
    }

    r1 = detect_anomalies_and_pois(
        transects=vl,
        intersects=idf,
        planform_budget=ep_df,
        forecast_result=fc_diag,
        n_permutations=199,
        seed=42,
    )
    r2 = detect_anomalies_and_pois(
        transects=vl,
        intersects=idf,
        planform_budget=ep_df,
        forecast_result=fc_diag,
        n_permutations=199,
        seed=42,
    )
    pd.testing.assert_frame_equal(r1.pois_df, r2.pois_df)

    # Pettitt break detected
    pet = r1.pois_df[r1.pois_df["POI_Category"] == "Reach-Scale Structural Break (Pettitt)"]
    assert not pet.empty
    assert float(pet["p_FDR"].iloc[0]) < 0.05

    # Heuristic neck constriction candidate detected on unconfined Meandering reach
    neck = r1.pois_df[r1.pois_df["POI_Category"].str.contains("Meander Neck-Constriction")]
    assert not neck.empty
    assert (neck["Evidence_Level"] == "HEURISTIC_RULE").all()
    assert 6 in neck["Transect_ID"].astype(int).tolist()

    # Model diagnostic detected (Transect 3 error 90m > PI95 25m)
    md = r1.pois_df[r1.pois_df["POI_Class"] == "MODEL_DIAGNOSTIC"]
    assert len(md) == 1
    assert int(md["Transect_ID"].iloc[0]) == 3
    assert md["POI_Category"].iloc[0] == "MODEL_FORECAST_OUTSIDE_PI"


def test_cli_anomalies_help_and_zero_arcpy() -> None:
    from river_analysis.cli import main

    runner = CliRunner()
    res = runner.invoke(main, ["anomalies", "--help"])
    assert res.exit_code == 0
    assert "--transects" in res.output
    assert "--out-geojson" in res.output

    anom_src = (SRC_PKG_DIR / "anomalies.py").read_text(encoding="utf-8")
    tree = ast.parse(anom_src, filename="anomalies.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                assert not (a.name == "arcpy" or a.name.startswith("arcpy."))
        elif isinstance(node, ast.ImportFrom):
            m = node.module or ""
            assert not (m == "arcpy" or m.startswith("arcpy."))


def test_anomalies_tool21_geometry_ray_dist_and_tool25_canonical_pettitt(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Tool 2.1 Intersects (no distance col) projects ray_dist; Tool 2.5 canonical cols feed Pettitt."""
    import logging
    from shapely.geometry import Point
    from river_analysis.anomalies import detect_anomalies_and_pois
    from river_analysis.io import VectorLayer
    from river_analysis.planform import PlanformBudgetResult

    n_t = 30
    vl = _make_transects_vl(n_transects=n_t)
    # Build Tool 2.1-schema Intersects VectorLayer with NO Distance column (only geometry)
    geoms, recs = [], []
    rng = np.random.default_rng(123)
    for yr in range(2010, 2022):
        for i in range(n_t):
            y = float(i * 200.0)
            # Right bank retreats steadily on transects 10..15; abrupt jump at 2018 on transect 25
            dx_r = -18.0 * (yr - 2010) if 10 <= i <= 15 else 0.0
            if i == 25 and yr >= 2018:
                dx_r -= 200.0
            x_r = 200.0 + dx_r + float(rng.normal(0.0, 1.5))
            x_l = 600.0 + float(rng.normal(0.0, 1.5))
            geoms.append(Point(x_r, y))
            recs.append({"TransectID": i + 1, "Bank_Side": "Right", "Date": f"{yr}-10-15", "Uncy_m": 4.0, "Selected": 1})
            geoms.append(Point(x_l, y))
            recs.append({"TransectID": i + 1, "Bank_Side": "Left", "Date": f"{yr}-10-15", "Uncy_m": 4.0, "Selected": 1})
            # Unselected decoy hit far away must be ignored
            geoms.append(Point(5000.0, y))
            recs.append({"TransectID": i + 1, "Bank_Side": "Right", "Date": f"{yr}-10-15", "Uncy_m": 4.0, "Selected": 0})
    i_vl = VectorLayer(geometries=geoms, records=recs, crs=vl.crs, layer_name="Intersects", geom_type="Point")

    # Tool 2.5 canonical columns + mixed-span bg_df (consecutive + 5-yr sharing Start_Date)
    ep_df = pd.DataFrame({
        "Reach_ID": ["R1"] * 16,
        "Date": [f"{2008 + k}-10-15" for k in range(16)],
        "Mean_Effective_Width_m": [200.0 + (k % 2) for k in range(8)] + [480.0 + (k % 2) for k in range(8)],
        "Braiding_Intensity_Index": [1.5] * 16,
        "Wetted_Water_Area_km2": [10.0] * 8 + [24.0] * 8,
    })
    bg_rows = []
    for k in range(15):
        bg_rows.append({
            "Reach_ID": "R1",
            "Period": f"{2008 + k}_{2009 + k}",
            "Start_Date": f"{2008 + k}-10-15",
            "dt_years": 1.0,
            "Mean_Lateral_Mobility_m_yr": 10.0 if k < 7 else 95.0,
        })
    # Multi-year row sharing Start_Date=2008-10-15 should be deduplicated out in favor of dt_years=1.0
    bg_rows.append({
        "Reach_ID": "R1",
        "Period": "2008_2018",
        "Start_Date": "2008-10-15",
        "dt_years": 10.0,
        "Mean_Lateral_Mobility_m_yr": 500.0,
    })
    pf_res = PlanformBudgetResult(epoch_metrics_df=ep_df, period_budgets_df=pd.DataFrame(bg_rows))

    with caplog.at_level(logging.WARNING, logger="river_analysis.anomalies"):
        caplog.clear()
        res = detect_anomalies_and_pois(
            transects=vl,
            intersects=i_vl,
            planform_budget=pf_res,
            n_permutations=199,
            seed=42,
        )

    assert not any("skipping MK/jump detectors" in r.message for r in caplog.records)
    pdf = res.pois_df
    cats = set(pdf["POI_Category"].astype(str))
    assert any("Mann-Kendall" in c for c in cats) or any("Trend" in c for c in cats)
    assert "Abrupt Single-Interval Bank Jump" in cats
    pet = pdf[pdf["POI_Category"] == "Reach-Scale Structural Break (Pettitt)"]
    assert not pet.empty
    pet_metrics = set(pet["Metric_Name"].astype(str))
    assert "Mean_Effective_Width_m_Median_Shift" in pet_metrics
    assert "Mean_Lateral_Mobility_m_yr_Median_Shift" in pet_metrics
