# -*- coding: utf-8 -*-
"""Regression tests for Phase 1 audit remediation fixes (version, CQR, fallback, LoD, POIs, runner)."""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, Polygon

REPO_ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.fast


def test_version_single_source_of_truth_beats_stale_dist_info(monkeypatch: pytest.MonkeyPatch) -> None:
    import river_analysis
    from river_analysis import _logging

    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'(?ms)^\[project\]\s.*?^version\s*=\s*"([^"]+)"', pyproject)
    assert m is not None
    expected_ver = m.group(1)

    assert river_analysis.__version__ == expected_ver

    # Simulate stale site-packages .dist-info reporting 1.0.0
    monkeypatch.setattr(_logging.importlib_metadata, "version", lambda _name: "1.0.0")
    info = _logging._probe_module("river_analysis")
    assert info["ok"] is True
    assert info["version"] == expected_ver


def test_cqr_horizon_bins_isolate_dt1_and_stay_monotone() -> None:
    from river_analysis.forecasting import FEATURE_NAMES, _fit_cqr_calibrator, _predict_cqr_halfwidths

    rng = np.random.default_rng(7)
    rows_x, rows_yc, rows_yw, rows_tid, rows_dt, rows_t1, rows_t2 = [], [], [], [], [], [], []
    tids = list(range(1, 31))
    # Create dt=1 (small variance) and dt=5, 10, 20 (growing variance) across enough epochs
    for t2 in range(2010, 2025):
        for dt in (1.0, 5.0, 10.0, 20.0):
            t1 = t2 - dt
            if t1 < 1996:
                continue
            for tid in tids[::3]:
                x = rng.normal(0.0, 0.5, len(FEATURE_NAMES))
                x[5] = dt  # IDX_DT
                rows_x.append(x)
                rows_yc.append(float(rng.normal(0.0, 10.0 * math.sqrt(dt))))
                # Deliberately huge width noise on long dt, tiny on dt=1
                rows_yw.append(float(rng.normal(0.0, 5.0 if dt <= 1.25 else 250.0 * (dt / 10.0))))
                rows_tid.append(tid)
                rows_dt.append(dt)
                rows_t1.append(float(t1))
                rows_t2.append(float(t2))

    state = _fit_cqr_calibrator(
        X_all=np.asarray(rows_x, dtype=np.float32),
        y_c_all=np.asarray(rows_yc, dtype=np.float32),
        y_w_err_all=np.asarray(rows_yw, dtype=np.float32),
        tids_all=np.asarray(rows_tid, dtype=np.int64),
        dt_all=np.asarray(rows_dt, dtype=np.float64),
        t1_all=np.asarray(rows_t1, dtype=np.float64),
        t2_all=np.asarray(rows_t2, dtype=np.float64),
        sorted_tids=tids,
    )
    h_bins = state["horizon_bins"]
    assert len(h_bins) >= 2
    # Single-step bin is isolated (dt_hi <= 1.25) and has strictly smaller raw sigma_w than long bin
    assert h_bins[0]["dt_hi"] <= 1.25
    assert h_bins[0]["sigma_w_cal_raw"] < h_bins[-1]["sigma_w_cal_raw"]
    # Cumulative monotonicity enforced across all bins
    q68s = [b["q68_adj"] for b in h_bins]
    q95s = [b["q95_adj"] for b in h_bins]
    sws = [b["sigma_w_cal"] for b in h_bins]
    assert all(q68s[i] <= q68s[i + 1] + 1e-9 for i in range(len(q68s) - 1))
    assert all(q95s[i] <= q95s[i + 1] + 1e-9 for i in range(len(q95s) - 1))
    assert all(sws[i] <= sws[i + 1] + 1e-9 for i in range(len(sws) - 1))

    # Prediction evaluation returns valid ordered half-widths
    X_eval = np.asarray(rows_x[:10], dtype=np.float64)
    _, h68_1, h95_1 = _predict_cqr_halfwidths(state, X_eval, dt_fut=1.0, floor_68=5.0, floor_95=10.0)
    _, h68_20, h95_20 = _predict_cqr_halfwidths(state, X_eval, dt_fut=20.0, floor_68=5.0, floor_95=10.0)
    assert np.all(h95_1 >= h68_1)
    assert float(np.mean(h95_20)) >= float(np.mean(h95_1))


def test_forecast_monotone_envelope_horizon_gating_and_persistence_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import river_analysis.forecasting as fc_mod
    from river_analysis.change import analyze_bank_change
    from river_analysis.io import write_vector

    # Build a small synthetic river (6 epochs)
    n_pts = 20
    ys = np.linspace(0.0, (n_pts - 1) * 100.0, n_pts)
    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    for k in range(6):
        yr = 2020 + k
        dt_str = f"15/10/{yr}"
        shift = 5.0 * k
        rb_geoms.append(LineString([(500.0 + shift, float(y)) for y in ys]))
        rb_recs.append({"Date": dt_str, "Uncy_m": 5.0})
        lb_geoms.append(LineString([(600.0 + shift, float(y)) for y in ys]))
        lb_recs.append({"Date": dt_str, "Uncy_m": 5.0})
    lb_p, rb_p, store = tmp_path / "lb.gpkg", tmp_path / "rb.gpkg", tmp_path / "riv.gpkg"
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

    # Inject a non-monotonic raw CQR dip at dt=25 (2050) to prove envelope enforcement fixes it
    call_idx = {"n": 0}
    dip_values = {1.0: 100.0, 15.0: 250.0, 25.0: 180.0, 50.0: 310.0}

    def _dipping_cqr(_state, X_fut, dt_fut, _f68, _f95):
        call_idx["n"] += 1
        base = dip_values.get(round(dt_fut, 1), 200.0)
        h68 = np.full(len(X_fut), base, dtype=np.float64)
        h95 = np.full(len(X_fut), 1.96 * base, dtype=np.float64)
        return np.zeros(len(X_fut)), h68, h95

    monkeypatch.setattr(fc_mod, "_predict_cqr_halfwidths", _dipping_cqr)

    # Also force negative holdout skill to verify Zero-Change Persistence fallback
    orig_tab = fc_mod.train_and_benchmark

    def _neg_skill_tab(*args, **kwargs):
        res = orig_tab(*args, **kwargs)
        res["validation_summary"]["temporal_holdout_skill_score"] = -0.0681
        return res

    monkeypatch.setattr(fc_mod, "train_and_benchmark", _neg_skill_tab)

    fc = fc_mod.forecast_migration(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        forecast_horizons="2026;2040;2050;2075",
        model_family="Conformal Quantile (CQR)",
        uncertainty_method="cqr",
        include_extended_models=True,
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    hs = fc.horizon_summary_df.set_index("Year")
    # Monotone non-decreasing even though raw dt=25 dipped from 250 -> 180
    assert list(hs["Buf_68_m"]) == sorted(list(hs["Buf_68_m"]))
    assert list(hs["Buf_95_m"]) == sorted(list(hs["Buf_95_m"]))
    assert float(hs.loc[2050, "Buf_68_m"]) >= float(hs.loc[2040, "Buf_68_m"])
    # Persistence fallback applied cleanly -> zero predicted centerline shift
    assert bool(fc.model_metadata["persistence_fallback_applied"]) is True
    assert fc.model_metadata["effective_model_name"] == fc_mod.ZERO_CHANGE_MODEL
    assert all(hs["Persistence_Fallback_Applied"])
    assert np.allclose(hs["Mean_Shift_m"].to_numpy(), 0.0, atol=1e-6)
    # Honest horizon tiering separates <= 2050 from 2075
    assert hs.loc[2026, "Horizon_Tier"] in ("Observed_Span_Indicative", "Primary_Extrapolated")
    assert hs.loc[2050, "Horizon_Tier"] in ("Observed_Span_Indicative", "Primary_Extrapolated")
    assert hs.loc[2075, "Horizon_Tier"] == "Exploratory_Speculative"
    assert "RMS_h68_m" in hs.columns
    assert "RMS_h68_m" in fc.model_metadata["holdout_vs_cqr_note"]
    assert "RMSE_m" in fc.model_metadata["holdout_vs_cqr_note"]


def test_planform_reach_label_and_sensor_pair_lod(tmp_path: Path) -> None:
    from river_analysis.io import write_vector
    from river_analysis.planform import analyze_planform_budget, compute_sensor_pair_lod_m

    assert compute_sensor_pair_lod_m(15.0, 15.0, 1.96) == pytest.approx(41.5779, rel=1e-4)
    assert compute_sensor_pair_lod_m(15.0, 10.0, 1.96) == pytest.approx(35.3344, rel=1e-4)
    assert compute_sensor_pair_lod_m(10.0, 10.0, 1.96) == pytest.approx(27.7186, rel=1e-4)

    x0, y0 = 500000.0, 2700000.0
    polys = [
        Polygon([(x0 + 20 * k, y0), (x0 + 200 + 20 * k, y0), (x0 + 200 + 20 * k, y0 + 1000), (x0 + 20 * k, y0 + 1000)])
        for k in range(3)
    ]
    gpkg = tmp_path / "sensor_pair.gpkg"
    write_vector(
        str(gpkg),
        polys,
        [{"Date": "2016-10-15"}, {"Date": "2017-10-15"}, {"Date": "2018-10-15"}],
        crs="EPSG:32645",
        layer="polys",
    )
    res = analyze_planform_budget(
        river_polygons=str(gpkg),
        polygons_layer="polys",
        reach_label="R4_Bangladesh_Jamuna",
        epoch_uncy_m={2016: 15.0, 2017: 10.0, 2018: 10.0},
        lod_multiplier=1.96,
    )
    assert set(res.epoch_metrics_df["Reach_ID"]) == {"R4_Bangladesh_Jamuna"}
    assert set(res.period_budgets_df["Reach_ID"]) == {"R4_Bangladesh_Jamuna"}
    lod_map = dict(zip(res.period_budgets_df["Period"], res.period_budgets_df["LoD_m"]))
    assert lod_map["2016_2017"] == pytest.approx(35.3344, abs=1e-3)
    assert lod_map["2017_2018"] == pytest.approx(27.7186, abs=1e-3)


def test_anomalies_reach_prefix_prevents_cross_reach_collisions() -> None:
    import pyproj
    from river_analysis.anomalies import detect_anomalies_and_pois
    from river_analysis.io import VectorLayer

    def _make_reach_vl(n: int = 12):
        geoms = [LineString([(500000.0, 2700000.0 + i * 200.0), (501000.0, 2700000.0 + i * 200.0)]) for i in range(n)]
        recs = [
            {
                "TransectID": i + 1,
                "Station_m": float(i * 200.0),
                "C_curr_m": 500.0,
                "Normal_Wetted_Width_m": 200.0,
                "Scale_Correction_k": 1.0025 if i % 2 == 0 else 1.0,  # emits QA_SCALE_K POIs
                "Cross_Bank_Flag": 0,
                "Mean_Uncy_m": 10.0,
            }
            for i in range(n)
        ]
        return VectorLayer(geoms, recs, crs=pyproj.CRS.from_epsg(32645), layer_name="T", geom_type="LineString")

    r1 = detect_anomalies_and_pois(_make_reach_vl(), reach_prefix="R1").pois_df
    r4 = detect_anomalies_and_pois(_make_reach_vl(), reach_prefix="R4").pois_df
    assert not r1.empty and not r4.empty
    combined = pd.concat([r1, r4], ignore_index=True)
    assert combined["POI_ID"].duplicated().sum() == 0
    assert set(r1["Reach_ID"]).isdisjoint(set(r4["Reach_ID"]))
    assert all(str(v).startswith("R1_") for v in r1["POI_ID"])
    assert all(str(v).startswith("R4_") for v in r4["POI_ID"])


def test_brahmaputra_4reach_runner_matches_run_config_and_dry_run() -> None:
    cfg_path = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v1" / "run_config.json"
    if not cfg_path.is_file():
        pytest.skip("Local brahmaputra run_config.json not present")
    orig_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    script_path = REPO_ROOT / "scripts" / "pipelines" / "run_brahmaputra_4reach_analytics.py"
    assert script_path.is_file()
    proc = subprocess.run(
        [sys.executable, str(script_path), "--dry-run"],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    gen_cfg = payload["config"]
    assert gen_cfg["reaches"] == orig_cfg["reaches"]
    assert gen_cfg["execution_order"] == orig_cfg["execution_order"]
    assert gen_cfg["period_pairs"] == orig_cfg["period_pairs"]
    assert gen_cfg["transect_spacing_m"] == orig_cfg["transect_spacing_m"]
    assert gen_cfg["lod_multiplier"] == orig_cfg["lod_multiplier"]
    assert gen_cfg["forecast_horizons"] == orig_cfg["forecast_horizons"]
    assert gen_cfg["primary_model"] == orig_cfg["primary_model"]
    assert payload["sensor_pair_lod_m_examples"]["landsat_landsat_15_15"] == pytest.approx(41.5779, abs=1e-3)
    assert payload["sensor_pair_lod_m_examples"]["landsat_s2_15_10"] == pytest.approx(35.3344, abs=1e-3)
    assert payload["sensor_pair_lod_m_examples"]["s2_s2_10_10"] == pytest.approx(27.7186, abs=1e-3)


def test_global_v1_scripts_have_no_banned_v1_bankfull_label() -> None:
    scripts_dir = REPO_ROOT / "experiments" / "global_v1_full_rivers" / "scripts"
    for py_file in scripts_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "V1 Bankfull" not in text, f"Found banned 'V1 Bankfull' label in {py_file}"
        assert "V1 bankfull" not in text, f"Found banned 'V1 bankfull' label in {py_file}"


def test_splice_corridor_chunks_excises_post_splice_tentacles() -> None:
    from river_analysis import _polygon_engine as pe

    x0, y0 = 500000.0, 2700000.0
    guide = LineString([(x0, y0 + s) for s in range(0, 6001, 200)])
    # Chunk 1 has a clean LB/RB from y=0..3500; chunk 2 spans y=2500..6000 with a narrow
    # lateral hairpin tentacle spur (mouth=40m, path=840m, ratio=21x > 2.8) on LB past the seam!
    lb1 = LineString([(x0 + 150.0, y0 + s) for s in range(0, 3601, 100)])
    rb1 = LineString([(x0 - 150.0, y0 + s) for s in range(0, 3601, 100)])
    cl1 = LineString([(x0, y0 + s) for s in range(0, 3601, 100)])
    p1 = Polygon([(x0 - 150, y0), (x0 + 150, y0), (x0 + 150, y0 + 3600), (x0 - 150, y0 + 3600)])

    lb2_coords = [(x0 + 150.0, y0 + s) for s in range(2500, 4201, 100)]
    lb2_coords.extend([(x0 + 550.0, y0 + 4220.0), (x0 + 150.0, y0 + 4240.0)])  # narrow hairpin spur
    lb2_coords.extend([(x0 + 150.0, y0 + s) for s in range(4300, 6001, 100)])
    lb2 = LineString(lb2_coords)
    rb2 = LineString([(x0 - 150.0, y0 + s) for s in range(2500, 6001, 100)])
    cl2 = LineString([(x0, y0 + s) for s in range(2500, 6001, 100)])
    p2 = Polygon([(x0 - 150, y0 + 2500), (x0 + 150, y0 + 2500), (x0 + 150, y0 + 6000), (x0 - 150, y0 + 6000)])

    cnt_before, _ = pe.count_utm_tentacles(lb2, guide, src_crs="EPSG:32645")
    assert cnt_before >= 1

    spliced = pe.splice_corridor_chunks(
        [
            {"polygon": p1, "left_bank": lb1, "right_bank": rb1, "centerline": cl1},
            {"polygon": p2, "left_bank": lb2, "right_bank": rb2, "centerline": cl2},
        ],
        guide_line=guide,
        seams=[3000.0],
        src_crs="EPSG:32645",
    )
    cnt_after, _ = pe.count_utm_tentacles(spliced["left_bank"], guide, src_crs="EPSG:32645")
    assert cnt_after == 0
    assert not spliced["left_bank"].intersects(spliced["right_bank"])


def test_resolve_year_tiles_dir_scopes_by_sensor_type(tmp_path: Path) -> None:
    from river_analysis.extraction import _resolve_year_tiles_dir

    out_gpkg = str(tmp_path / "run.gpkg")
    d_l8, auto_l8 = _resolve_year_tiles_dir(out_gpkg, "brahmaputra", 2017, None, sensor_type="Landsat")
    d_s2, auto_s2 = _resolve_year_tiles_dir(out_gpkg, "brahmaputra", 2017, None, sensor_type="Sentinel-2")
    d_auto, auto_a = _resolve_year_tiles_dir(
        out_gpkg, "brahmaputra", 2017, None, sensor_type="Auto (Sentinel-2 >=2016, Landsat <2016)"
    )
    d_legacy, _ = _resolve_year_tiles_dir(out_gpkg, "brahmaputra", 2017, None)
    assert auto_l8 and auto_s2 and auto_a
    assert len({d_l8, d_s2, d_auto, d_legacy}) == 4
    assert Path(d_l8).name == "brahmaputra_2017_landsat_tiles"
    assert Path(d_s2).name == "brahmaputra_2017_sentinel2_tiles"
    assert Path(d_auto).name == "brahmaputra_2017_auto_tiles"
    assert Path(d_legacy).name == "brahmaputra_2017_tiles"
    # Explicit tiles_dir is preserved unchanged
    explicit = str(tmp_path / "custom_cache")
    d_exp, auto_exp = _resolve_year_tiles_dir(out_gpkg, "brahmaputra", 2017, explicit, sensor_type="Landsat")
    assert d_exp == explicit and auto_exp is False


def test_cqr_strict_nonoverlap_winkler_and_empirical_quantile_baseline() -> None:
    from river_analysis.forecasting import (
        CQR_MODEL,
        EMPIRICAL_QUANTILE_MODEL,
        FEATURE_NAMES,
        _fit_cqr_calibrator,
        _winkler_score,
    )

    # Verify Winkler score exact algebra (alpha=0.32 -> penalty 2/0.32 = 6.25)
    ws = _winkler_score(
        y_true=np.array([0.0, 2.0, -3.0]),
        lower=np.array([-1.0, -1.0, -1.0]),
        upper=np.array([1.0, 1.0, 1.0]),
        alpha=0.32,
    )
    assert np.allclose(ws, [2.0, 2.0 + 6.25 * 1.0, 2.0 + 6.25 * 2.0], atol=1e-9)

    rng = np.random.default_rng(19)
    rows_x, rows_yc, rows_yw, rows_tid, rows_dt, rows_t1, rows_t2, rows_sw = [], [], [], [], [], [], [], []
    tids = list(range(1, 25))
    for t2 in range(2008, 2025):
        for dt in (1.0, 3.0, 6.0):
            t1 = t2 - dt
            for tid in tids:
                x = rng.normal(0.0, 1.0, len(FEATURE_NAMES))
                x[5] = dt
                # Correlated unilateral erosion: dC and dW positively correlated
                shared = rng.normal(0.0, 8.0 * math.sqrt(dt))
                rows_x.append(x)
                rows_yc.append(float(shared + rng.normal(0.0, 2.0)))
                rows_yw.append(float(1.5 * shared + rng.normal(0.0, 3.0)))
                rows_tid.append(tid)
                rows_dt.append(dt)
                rows_t1.append(float(t1))
                rows_t2.append(float(t2))
                rows_sw.append(1.0 / dt)

    state = _fit_cqr_calibrator(
        X_all=np.asarray(rows_x, dtype=np.float32),
        y_c_all=np.asarray(rows_yc, dtype=np.float32),
        y_w_err_all=np.asarray(rows_yw, dtype=np.float32),
        tids_all=np.asarray(rows_tid, dtype=np.int64),
        dt_all=np.asarray(rows_dt, dtype=np.float64),
        t1_all=np.asarray(rows_t1, dtype=np.float64),
        t2_all=np.asarray(rows_t2, dtype=np.float64),
        sorted_tids=tids,
        sample_weights=np.asarray(rows_sw, dtype=np.float64),
        compute_width_residuals=True,
    )
    assert state["temporal_strict_nonoverlap"] is True
    assert state["n_overlap_pairs"] == 0
    assert state["sigma_w_source"] == "oof_width_residual"
    assert math.isfinite(state["coverage_68_weighted"]) and math.isfinite(state["coverage_68_unweighted"])
    assert math.isfinite(state["winkler_68"]) and math.isfinite(state["winkler_95"])
    assert state["cov_asymmetry_raw"]["corr_dc_dw"] > 0.7
    assert state["cov_asymmetry_raw"]["asymmetry_ratio"] > 1.15
    assert state["bank_metrics"]
    assert state["empirical_quantile_baseline"]
    pi_df = pd.DataFrame(state["pi_coverage_rows"])
    assert {CQR_MODEL, EMPIRICAL_QUANTILE_MODEL}.issubset(set(pi_df["Method"]))
    assert {"Centerline_dC", "Left_Bank_dL", "Right_Bank_dR"}.issubset(set(pi_df["Target"]))


def test_kalman_empirical_q_var_subtracts_exact_6r_over_dt2() -> None:
    from river_analysis.forecasting import KinematicKalmanFilter

    # Constant-velocity truth with exact noise variance r=100, uniform dt=1:
    # Var(dv) = 6r/dt^2 = 600. Verify zero velocity-noise residual stays at lower bound.
    rng = np.random.default_rng(123)
    times = np.arange(0.0, 200.0, 1.0)
    r = 100.0
    r_seq = np.full(len(times), r, dtype=np.float64)
    vals = 10.0 * times + rng.normal(0.0, math.sqrt(r), len(times))
    q_est = KinematicKalmanFilter._estimate_empirical_q_var(times, vals, r_seq)
    # With true q=0 and exact 6r/dt^2 subtraction, median(dv^2 - 600) <= 0 so fallback kicks in
    # and stays far below the spurious excess 2r/dt^2 = 200 that the old 4r/dt^2 bug left behind!
    assert q_est < 120.0

    # Verify exact analytical noise-variance expectation directly on a 3-point uniform stencil
    t3 = np.array([0.0, 2.0, 4.0])
    r3 = np.array([16.0, 16.0, 16.0])
    # dv = v1 - v0 = (z2 - 2*z1 + z0)/2 -> Var(dv) = 6 * 16 / 4 = 24.0
    # Old 4r/dt^2 gave 4 * 16 / 4 = 16.0 (wrong by 33%!).
    dv_samples = []
    for _ in range(5000):
        z = rng.normal(0.0, 4.0, 3)
        v = np.diff(z) / np.diff(t3)
        dv_samples.append(v[1] - v[0])
    assert np.var(dv_samples) == pytest.approx(6.0 * 16.0 / 4.0, rel=0.08)


def test_persistence_fallback_triggers_on_st_block_cv_skill_even_with_positive_holdout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import river_analysis.forecasting as fc_mod
    from river_analysis.change import analyze_bank_change
    from river_analysis.io import write_vector

    ys = np.linspace(0.0, 1900.0, 20)
    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    for k in range(6):
        yr = 2020 + k
        dt_str = f"15/10/{yr}"
        rb_geoms.append(LineString([(500.0 + 3.0 * k, float(y)) for y in ys]))
        rb_recs.append({"Date": dt_str, "Uncy_m": 5.0})
        lb_geoms.append(LineString([(600.0 + 3.0 * k, float(y)) for y in ys]))
        lb_recs.append({"Date": dt_str, "Uncy_m": 5.0})
    lb_p, rb_p, store = tmp_path / "lb2.gpkg", tmp_path / "rb2.gpkg", tmp_path / "riv2.gpkg"
    write_vector(lb_p, lb_geoms, lb_recs, crs="EPSG:32645", layer="LB")
    write_vector(rb_p, rb_geoms, rb_recs, crs="EPSG:32645", layer="RB")
    analyze_bank_change(
        left_bank=str(lb_p), right_bank=str(rb_p), left_layer="LB", right_layer="RB",
        transect_spacing=100.0, out_transects=str(store), out_baseline=str(store), out_intersects=str(store),
        transects_layer="Transects", baseline_layer="Baseline", intersects_layer="Intersects",
    )

    orig_tab = fc_mod.train_and_benchmark

    def _r2_like_tab(*args, **kwargs):
        res = orig_tab(*args, **kwargs)
        # Mimic R2: positive 2024->2025 holdout (+0.7160), negative ST-Block CV (-0.4596)
        res["validation_summary"]["temporal_holdout_skill_score"] = 0.7160
        res["validation_summary"]["spatiotemporal_block_cv_rmse_c_skill"] = -0.4596
        res["validation_summary"]["spatiotemporal_block_cv_rmse_c_skill_median"] = -0.2100
        return res

    monkeypatch.setattr(fc_mod, "train_and_benchmark", _r2_like_tab)
    fc = fc_mod.forecast_migration(
        transects=str(store), intersects=str(store), baseline=str(store),
        forecast_horizons="2026;2030", model_family="Conformal Quantile (CQR)",
        uncertainty_method="cqr", transects_layer="Transects", intersects_layer="Intersects", baseline_layer="Baseline",
    )
    assert bool(fc.model_metadata["persistence_fallback_applied"]) is True
    assert fc.model_metadata["effective_model_name"] == fc_mod.ZERO_CHANGE_MODEL
    assert "ST-Block CV" in str(fc.model_metadata["persistence_fallback_reason"])
    assert np.allclose(fc.horizon_summary_df["Mean_Shift_m"].to_numpy(), 0.0, atol=1e-6)
    assert list(fc.horizon_summary_df.sort_values("Year")["Horizon_Tier"]) == [
        "Observed_Span_Indicative",
        "Primary_Extrapolated",
    ]


def test_planform_sliver_filter_uses_round_disk_opening() -> None:
    from river_analysis.planform import _lod_filter_slivers

    # L-shape differentiates miter (join_style=2) vs round disk (join_style=1) opening
    l_shape = Polygon([(0, 0), (50, 0), (50, 20), (20, 20), (20, 60), (0, 60)])
    lod_m = 15.0
    half = 0.5 * lod_m
    got = _lod_filter_slivers(l_shape, lod_m, validated=True)
    round_expected = l_shape.buffer(-half, join_style=1).buffer(half, join_style=1).intersection(l_shape)
    miter_ref = l_shape.buffer(-half, join_style=2).buffer(half, join_style=2).intersection(l_shape)
    assert got is not None
    assert got.area == pytest.approx(round_expected.area, rel=1e-8)
    assert abs(got.area - miter_ref.area) > 5.0


