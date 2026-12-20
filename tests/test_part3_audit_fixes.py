# -*- coding: utf-8 -*-
"""
Targeted regression and verification tests for Part 3 (Tools 3.1 & 3.2) audit fixes
and scientific upgrades (Decision A3).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, MultiLineString, Polygon

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
ENGINES_DIR = REPO_ROOT / "scripts" / "arcpy_engines"


def _make_synthetic_river_gpkg(tmp_path: Path, n_epochs: int = 6, n_pts: int = 35, width: float = 100.0):
    """Creates a clean synthetic river bankline dataset in UTM and runs Tool 2.1."""
    from river_analysis.change import analyze_bank_change
    from river_analysis.io import write_vector

    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    ys = np.linspace(0.0, (n_pts - 1) * 100.0, n_pts)
    start_yr = 2024 - (n_epochs - 1)
    for k in range(n_epochs):
        yr = start_yr + k
        dt_str = f"15/10/{yr}"
        shift = 8.0 * k + 2.0 * (k % 2)
        bend = 20.0 * np.sin(ys / 500.0)
        rb_geoms.append(LineString([(500.0 + shift + bend[i], float(ys[i])) for i in range(n_pts)]))
        rb_recs.append({"Date": dt_str, "Uncy_m": 4.0 + (k % 3)})
        lb_geoms.append(LineString([(500.0 + width + shift + bend[i], float(ys[i])) for i in range(n_pts)]))
        lb_recs.append({"Date": dt_str, "Uncy_m": 4.0 + (k % 3)})

    lb_p = tmp_path / "lb.gpkg"
    rb_p = tmp_path / "rb.gpkg"
    store = tmp_path / "river.gpkg"
    write_vector(lb_p, lb_geoms, lb_recs, crs="EPSG:32645", layer="LB")
    write_vector(rb_p, rb_geoms, rb_recs, crs="EPSG:32645", layer="RB")

    analyze_bank_change(
        left_bank=str(lb_p),
        right_bank=str(rb_p),
        left_layer="LB",
        right_layer="RB",
        transect_spacing=100.0,
        out_transects=str(store),
        out_baseline=str(store),
        out_intersects=str(store),
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )
    return store


def test_ckdtree_bilateral_metrics_and_per_epoch_iou() -> None:
    from river_analysis.forecasting import _compute_bilateral_metrics

    n_t = 40
    t_data = {
        tid: {"origin_x": 0.0, "origin_y": tid * 100.0, "ux": 1.0, "uy": 0.0}
        for tid in range(1, n_t + 1)
    }
    # Concatenate two epochs with duplicate TransectIDs — must NOT crash or create bowtie IoU
    tids = list(range(1, n_t + 1)) * 2
    epochs = [2020] * n_t + [2021] * n_t
    c_true = np.full(len(tids), 200.0)
    w_true = np.full(len(tids), 100.0)
    c_pred = c_true.copy()
    w_pred = w_true.copy()

    bm = _compute_bilateral_metrics(c_true, w_true, c_pred, w_pred, tids, t_data, epochs=epochs)
    assert bm["Centerline_RMSE_m"] == 0.0
    assert bm["Modified_Hausdorff_m"] == 0.0
    assert bm["Polygon_IoU"] == pytest.approx(1.0, abs=1e-4)

    # Slightly shifted predictions
    bm2 = _compute_bilateral_metrics(c_true, w_true, c_true + 10.0, w_true, tids, t_data, epochs=epochs)
    assert bm2["Modified_Hausdorff_m"] == pytest.approx(10.0, abs=0.5)
    assert 0.5 < bm2["Polygon_IoU"] < 1.0


def test_kalman_joseph_empty_duplicate_and_empirical_q() -> None:
    from river_analysis.forecasting import KinematicKalmanFilter

    kf_auto = KinematicKalmanFilter(q_var=None, r_var=400.0)

    # Empty guard (no IndexError)
    pos0, vel0, std0 = kf_auto.filter_and_forecast([], [], forecast_dt=5.0)
    assert pos0 == 0.0 and vel0 == 0.0 and std0 == pytest.approx(20.0, abs=1e-6)

    # Duplicate timestamps must not fabricate dt=0.25 or blow up velocity
    times = [2018.0, 2018.0, 2019.0, 2020.0, 2021.0, 2022.0]
    vals = [100.0, 102.0, 111.0, 121.0, 130.0, 141.0]
    r_vars = [16.0, 16.0, 16.0, 16.0, 16.0, 16.0]
    x, P, q_eff = kf_auto.fit_state(times, vals, r_vars=r_vars)
    assert np.all(np.isfinite(x))
    assert np.allclose(P, P.T, atol=1e-10)
    assert np.all(np.linalg.eigvalsh(P) >= -1e-9)
    assert 0.1 <= q_eff <= 1e6

    # Filter once, propagate across multiple horizons
    p1, v1, s1 = kf_auto.propagate_state(x, P, q_eff, 1.0)
    p5, v5, s5 = kf_auto.propagate_state(x, P, q_eff, 5.0)
    assert s5 > s1
    assert abs((p5 - p1) - 4.0 * v1) < 1e-6
    assert abs(v5 - v1) < 1e-9

    # Over 40 noisy epochs with tiny R, Joseph update stays symmetric PSD
    rng = np.random.default_rng(7)
    t_long = np.arange(1985.0, 2025.0)
    z_long = 500.0 + 12.0 * (t_long - 1985.0) + rng.normal(0.0, 0.5, len(t_long))
    _, P_long, _ = kf_auto.fit_state(t_long, z_long, r_vars=[0.25] * len(t_long))
    assert np.allclose(P_long, P_long.T, atol=1e-10)
    assert np.all(np.linalg.eigvalsh(P_long) >= -1e-10)


def test_model_name_and_horizon_validation(tmp_path: Path) -> None:
    from river_analysis.forecasting import (
        VEL_EXTRAP_MODEL,
        forecast_migration,
        parse_forecast_horizons,
        resolve_model_name,
    )

    assert resolve_model_name("Persistence (Velocity Extrapolation)") == VEL_EXTRAP_MODEL
    with pytest.raises(ValueError, match="Unknown model_family"):
        resolve_model_name("Extended Kalman Filter (EKF)")

    with pytest.raises(ValueError, match="Invalid forecast horizon"):
        parse_forecast_horizons("2030;abc")
    with pytest.raises(ValueError, match="empty"):
        parse_forecast_horizons("   ")
    with pytest.raises(ValueError, match="<="):
        parse_forecast_horizons("2020;2022", recent_year=2024)

    store = _make_synthetic_river_gpkg(tmp_path, n_epochs=4, n_pts=20, width=80.0)
    with pytest.raises(ValueError, match="Unknown model_family"):
        forecast_migration(
            transects=str(store),
            intersects=str(store),
            baseline=str(store),
            model_family="NonExistentModel",
            transects_layer="Transects",
            intersects_layer="Intersects",
            baseline_layer="Baseline",
        )


def test_non_mutation_of_input_transects_and_diagnostics_roundtrip(tmp_path: Path) -> None:
    from river_analysis.forecasting import (
        BASE_MODEL_NAMES,
        ZERO_CHANGE_MODEL,
        forecast_migration,
    )
    from river_analysis.io import read_vector
    from river_analysis.reporting import (
        generate_insight_plots,
        generate_summary_statistics,
        load_forecast_diagnostics,
    )

    store = _make_synthetic_river_gpkg(tmp_path, n_epochs=6, n_pts=35, width=100.0)
    cols_before = list(read_vector(str(store), layer="Transects").to_dataframe(include_geometry=False).columns)
    assert "Curv_Center_1_m" not in cols_before

    fc_store = tmp_path / "fc.gpkg"
    fig_dir = tmp_path / "figs"
    csv_dir = tmp_path / "csv"

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fc_res = forecast_migration(
            transects=str(store),
            intersects=str(store),
            baseline=str(store),
            forecast_horizons="2026;2029;2034",
            model_family="Gradient Boosting (HistGBR)",
            out_forecast_banklines=str(fc_store),
            out_forecast_centerlines=str(fc_store),
            out_forecast_polygons=str(fc_store),
            out_hazard_corridor=str(fc_store),
            out_figures_dir=str(fig_dir),
            transects_layer="Transects",
            intersects_layer="Intersects",
            baseline_layer="Baseline",
        )

    # Zero MLP ConvergenceWarnings
    mlp_warns = [w for w in caught if "ConvergenceWarning" in w.category.__name__ or "did not converge" in str(w.message).lower()]
    assert not mlp_warns, f"Unexpected convergence warnings: {[str(w.message) for w in mlp_warns]}"

    # Input transects MUST NOT be overwritten in place
    cols_after = list(read_vector(str(store), layer="Transects").to_dataframe(include_geometry=False).columns)
    assert cols_after == cols_before

    # All 8 base models + Skill Score present
    assert set(BASE_MODEL_NAMES).issubset(set(fc_res.benchmark_df["Model"].tolist()))
    assert "Skill_Score_vs_ZeroChange" in fc_res.benchmark_df.columns
    zc_skill = float(fc_res.benchmark_df.loc[fc_res.benchmark_df["Model"] == ZERO_CHANGE_MODEL, "Skill_Score_vs_ZeroChange"].iloc[0])
    assert zc_skill == pytest.approx(0.0, abs=1e-4)

    # Multi-step horizon CV populated
    assert not fc_res.horizon_cv_df.empty
    assert "Skill_Score_vs_ZeroChange" in fc_res.horizon_cv_df.columns

    # Honest PI labels (no "Statutory setback" or "95% Confidence Interval")
    risk_df = read_vector(str(fc_store), layer="MultiTier_Risk_Zoning_2034").to_dataframe(include_geometry=False)
    desc_blob = " ".join(risk_df["Description"].astype(str).tolist() + risk_df["Tier_Name"].astype(str).tolist())
    assert "Prediction Interval" in desc_blob or "PI" in desc_blob
    assert "Statutory setback" not in desc_blob
    assert "Confidence Interval" not in desc_blob

    # Diagnostics JSON round-trip enables ALL 8 standalone figures!
    assert fc_res.out_diagnostics_json is not None and Path(fc_res.out_diagnostics_json).exists()
    diag = load_forecast_diagnostics(str(fig_dir))
    assert diag is not None
    assert diag.get("predictability_limits")
    assert len(diag.get("benchmark_df", [])) == 8
    assert diag.get("model_metadata", {}).get("train_loss_label") == "Holdout MSE Trajectory"

    standalone_figs = generate_insight_plots(out_figures_dir=str(fig_dir))
    assert len(standalone_figs) == 8
    for png in standalone_figs.values():
        assert Path(png).exists() and Path(png).stat().st_size > 2000

    # Baseline production model actually runs Zero-Change (Δc=0, Δw=0), NOT HistGBR!
    fc_zc = forecast_migration(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        forecast_horizons="2028",
        model_family=ZERO_CHANGE_MODEL,
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert fc_zc.model_family == ZERO_CHANGE_MODEL
    assert float(fc_zc.horizon_summary_df["Mean_Shift_m"].iloc[0]) == pytest.approx(0.0, abs=1e-6)

    # Summary statistics table checks (gross/abs mobility, NaN safety, dynamic caps)
    tables = generate_summary_statistics(
        transects=str(store),
        out_tables_path=str(fc_store),
        out_csv_dir=str(csv_dir),
        transects_layer="Transects",
        forecast_result=None,
    )
    assert "Mean_Abs" in tables["rates_widths"].columns
    assert "P90_Abs" in tables["rates_widths"].columns
    assert not tables["forecast"].empty
    assert "Buf_68_m" in tables["forecast"].columns
    assert "Uncertainty_Method" in tables["forecast"].columns


def test_cqr_small_n_honesty_and_feature_translation_invariance() -> None:
    from river_analysis.forecasting import (
        FEATURE_NAMES,
        _fit_cqr_calibrator,
        _predict_cqr_halfwidths,
    )

    # Raw absolute coordinates must be dropped
    for forbidden in ("C_curr", "C_up1", "C_dn1"):
        assert forbidden not in FEATURE_NAMES
    assert "Vel_C_x_dt" in FEATURE_NAMES

    # Small N < 8 must emit NaN coverage (NEVER fabricate 0.68 / 0.95!)
    X_small = np.zeros((5, len(FEATURE_NAMES)), dtype=np.float64)
    y_small = np.array([1.0, -2.0, 3.0, -1.0, 2.0])
    state = _fit_cqr_calibrator(
        X_all=X_small,
        y_c_all=y_small,
        y_w_err_all=np.array([0.5, 1.0, 0.5, 1.0, 0.5]),
        tids_all=np.array([1, 2, 3, 4, 5]),
        dt_all=np.array([1.0, 1.0, 1.0, 1.0, 1.0]),
        t1_all=np.array([2020.0] * 5),
        t2_all=np.array([2021.0] * 5),
        sorted_tids=[1, 2, 3, 4, 5],
    )
    assert math.isnan(state["coverage_68"])
    assert math.isnan(state["coverage_95"])
    _, h68, h95 = _predict_cqr_halfwidths(state, X_small, dt_fut=5.0, floor_68=5.0, floor_95=10.0)
    assert np.all(h95 >= h68)


def test_reporting_nan_safety_dynamic_caps_and_multilinestring(tmp_path: Path) -> None:
    from river_analysis.reporting import (
        _build_dynamic_censor_caps,
        _extract_line_parts,
        _safe_int_year,
        compute_distribution_metrics,
    )

    empty_m = compute_distribution_metrics(pd.Series([], dtype=float), "EPR_L_m_yr", "EPR L", "Rate", "m/yr")
    assert empty_m["Count_N"] == 0
    assert math.isnan(empty_m["Mean_Val"])
    assert math.isnan(empty_m["Mean_Abs"])
    assert math.isnan(empty_m["Std_Dev"])

    df_w = pd.DataFrame({"Normal_Wetted_Width_m": [200.0, 300.0, 400.0]})
    caps = _build_dynamic_censor_caps(df_w)
    assert caps["Radius_Rc_m"] == pytest.approx(50.0 * 300.0)
    assert caps["Neck_Dist_m"] == pytest.approx(50.0 * 300.0)

    assert _safe_int_year(None) is None
    assert _safe_int_year(float("nan")) is None
    assert _safe_int_year(2030.0) == 2030

    ml = MultiLineString([LineString([(0, 0), (1, 0)]), LineString([(10, 10), (11, 10)])])
    parts = _extract_line_parts(ml)
    assert len(parts) == 2


def test_arcpy_engine_no_undefined_scripts_dir() -> None:
    """Static + AST check confirming `_SCRIPTS_DIR` NameError crash is eliminated."""
    src_path = ENGINES_DIR / "RiverMigrationForecaster.py"
    text = src_path.read_text(encoding="utf-8")
    assert "_SCRIPTS_DIR" not in text
    ast.parse(text, filename=str(src_path))

    # Also verify RiverSummaryStatistics & ModelInsightPlotter parse cleanly & have no global Agg mutation at import
    for fname in ("RiverSummaryStatistics.py", "ModelInsightPlotter.py"):
        p = ENGINES_DIR / fname
        t = p.read_text(encoding="utf-8")
        ast.parse(t, filename=str(p))
        assert 'matplotlib.use("Agg")' not in t
