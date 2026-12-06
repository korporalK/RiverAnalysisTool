# -*- coding: utf-8 -*-
"""
river_analysis.forecasting
==========================

Tool 5: Pure-Python (ZERO ArcPy) River Channel Migration Forecasting &
Comparative Benchmarking Engine.
Implements:
  - Causal multi-interval training matrix (`strict_causal_features=True` default,
    `has_prior_vel` indicator, `inverse_dt_overlap` sample weighting, optional
    log-width parameterization `Delta ln W` with scale-relative width floor).
  - 6-model hindcast benchmark (`Persistence`, `Ridge Regression`, `Random Forest`,
    `Gradient Boosting (HistGBR)`, `Kinematic Kalman Filter (KF)`,
    `Multi-Layer Perceptron (MLP)`) with optional extended models
    (`Conformal Quantile (CQR)`, `EKF-Hybrid (KF + HistGBR)`).
  - Bilateral Left + Right bank error, Modified Hausdorff, and Polygon IoU metrics.
  - Spatio-Temporal Blocked Cross-Validation (reach-block CV with spatial buffer
    gap >= 5 transects + rolling-origin temporal CV).
  - Conformalized Quantile Regression (CQR) & adaptive horizon uncertainty with
    anisotropic per-transect hazard corridors and 3-tier planning risk zoning.
"""

from __future__ import annotations

import inspect
import logging
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from scipy.spatial.distance import directed_hausdorff
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from river_analysis.io import read_vector, split_vector_target, write_table, write_vector
from river_analysis.morphometrics import _compute_menger_curvature, compute_morphometrics

logger = logging.getLogger(__name__)

MORPH_FIELDS: List[str] = [
    "Curv_Center_1_m", "Radius_Rc_m", "Hickin_Rc_W", "Curv_LB_1_m", "Curv_RB_1_m",
    "Curv_Lag_Up1", "Curv_Lag_Up2", "Curv_Lag_Up3", "Curv_Lag_Up4", "Curv_Lag_Up5",
    "Curv_Grad", "Sinuosity_Local", "Deflect_Angle_deg", "Bend_Rel_Pos",
    "Norm_Width", "Asymmetry_Ratio", "Neck_Dist_m", "Neck_Width_Ratio",
    "Disp_Volatility", "Historical_LRR_R2", "Spatial_Var_Disp",
]

FEATURE_NAMES: List[str] = (
    ["C_curr", "W_curr", "Vel_C", "Vel_W", "Horizon_dt", "C_up1", "C_dn1", "C_curv", "W_up1", "W_dn1"]
    + MORPH_FIELDS
    + ["Has_Prior_Vel"]
)


@dataclass
class ForecastResult:
    """Structured output returned by `forecast_migration` (Tool 5)."""

    benchmark_df: pd.DataFrame
    horizon_summary_df: pd.DataFrame
    horizons: List[int]
    model_family: str
    best_rmse_c: float
    out_forecast_banklines: Optional[str] = None
    out_forecast_centerlines: Optional[str] = None
    out_forecast_polygons: Optional[str] = None
    out_hazard_corridor: Optional[str] = None
    out_risk_zoning: Optional[str] = None
    out_metrics_table: Optional[str] = None
    figures: Dict[str, str] = field(default_factory=dict)
    forecast_outputs: Dict[int, Dict[str, Any]] = field(default_factory=dict, repr=False)
    train_scores: List[float] = field(default_factory=list, repr=False)
    val_scores: List[float] = field(default_factory=list, repr=False)
    spatial_cv_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    validation_summary: Dict[str, Any] = field(default_factory=dict)
    uncertainty_method: str = "cqr"
    min_width_used_m: float = 1.0
    holdout_y_true: List[float] = field(default_factory=list, repr=False)
    holdout_y_pred: List[float] = field(default_factory=list, repr=False)
    holdout_tids: List[int] = field(default_factory=list, repr=False)
    feature_importance_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    spatial_ablation_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)

    @property
    def horizon_years(self) -> List[int]:
        return self.horizons

    @property
    def banklines_path(self) -> Optional[str]:
        return self.out_forecast_banklines

    @property
    def centerlines_path(self) -> Optional[str]:
        return self.out_forecast_centerlines

    @property
    def polygons_path(self) -> Optional[str]:
        return self.out_forecast_polygons

    @property
    def hazard_corridor_path(self) -> Optional[str]:
        return self.out_hazard_corridor

    @property
    def risk_zoning_path(self) -> Optional[str]:
        return self.out_risk_zoning

    @property
    def metrics_table_path(self) -> Optional[str]:
        return self.out_metrics_table


class KinematicKalmanFilter:
    """1D Kinematic State-Space Kalman Filter tracking [position, velocity]^T."""

    def __init__(self, q_var: float = 3.0, r_var: float = 400.0):
        self.q_var = float(q_var)
        self.r_var = float(r_var)

    def filter_and_forecast(
        self,
        times: Sequence[float],
        measurements: Sequence[float],
        forecast_dt: float,
        r_vars: Optional[Sequence[float]] = None,
    ) -> Tuple[float, float, float]:
        n = len(times)
        if n < 2:
            return float(measurements[-1]), 0.0, math.sqrt(max(self.r_var, 1.0))

        r_seq = [max(0.25, float(r)) for r in r_vars] if (r_vars is not None and len(r_vars) == n) else [self.r_var] * n
        dt0 = max(float(times[1] - times[0]), 0.5)
        v0 = (float(measurements[1]) - float(measurements[0])) / dt0
        x = np.array([float(measurements[1]), v0], dtype=np.float64)
        vel_var0 = max(50.0, (r_seq[0] + r_seq[1]) / (dt0 * dt0))
        P = np.diag([r_seq[1], vel_var0])

        # Start assimilation at index 2 so measurements[1] is never double-counted.
        for k in range(2, n):
            dt = max(float(times[k] - times[k - 1]), 0.25)
            F = np.array([[1.0, dt], [0.0, 1.0]], dtype=np.float64)
            Q = self.q_var * np.array([[dt ** 3 / 3.0, dt ** 2 / 2.0], [dt ** 2 / 2.0, dt]], dtype=np.float64)
            x_pred = F @ x
            P_pred = F @ P @ F.T + Q

            z = float(measurements[k])
            H = np.array([[1.0, 0.0]], dtype=np.float64)
            y = z - (H @ x_pred)[0]
            S = float((H @ P_pred @ H.T)[0, 0] + r_seq[k])
            K = (P_pred @ H.T) / S
            x = x_pred + (K * y).flatten()
            P = (np.eye(2) - K @ H) @ P_pred

        dt_f = max(float(forecast_dt), 0.0)
        F_fore = np.array([[1.0, dt_f], [0.0, 1.0]], dtype=np.float64)
        Q_fore = self.q_var * np.array(
            [[dt_f ** 3 / 3.0, dt_f ** 2 / 2.0], [dt_f ** 2 / 2.0, dt_f]],
            dtype=np.float64,
        )
        x_fore = F_fore @ x
        P_fore = F_fore @ P @ F_fore.T + Q_fore
        return float(x_fore[0]), float(x_fore[1]), math.sqrt(max(float(P_fore[0, 0]), 1.0))


def _resolve_min_width_m(
    min_width_m: Optional[float],
    min_width_ratio: float,
    w_values: np.ndarray,
) -> float:
    """Computes scale-relative minimum channel width floor unless overridden."""
    ratio = float(min_width_ratio)
    if ratio < 0.0 or ratio > 1.0:
        raise ValueError(f"min_width_ratio must be in [0.0, 1.0], got {min_width_ratio}")
    if min_width_m is not None:
        val = float(min_width_m)
        if val < 0.0:
            raise ValueError(f"min_width_m must be >= 0.0, got {min_width_m}")
        if val > 0.0:
            return val
    arr = np.asarray(w_values, dtype=np.float64)
    valid = arr[np.isfinite(arr) & (arr > 0.0)]
    w_p05 = float(np.percentile(valid, 5)) if len(valid) > 0 else 10.0
    return max(1.0, ratio * w_p05)


def _resolve_min_buffer_floors(
    min_buffer_m: Optional[float],
    min_buffer_ratio: float,
    w_values: np.ndarray,
) -> Tuple[float, float]:
    """Computes scale-relative (68%, 95%) setback buffer floors."""
    ratio = float(min_buffer_ratio)
    if ratio < 0.0:
        raise ValueError(f"min_buffer_ratio must be >= 0.0, got {min_buffer_ratio}")
    if min_buffer_m is not None:
        val = float(min_buffer_m)
        if val < 0.0:
            raise ValueError(f"min_buffer_m must be >= 0.0, got {min_buffer_m}")
        if val > 0.0:
            return max(1.0, val / 1.96), max(1.0, val)
    arr = np.asarray(w_values, dtype=np.float64)
    valid = arr[np.isfinite(arr) & (arr > 0.0)]
    w_med = float(np.median(valid)) if len(valid) > 0 else 50.0
    floor_68 = max(1.0, ratio * w_med)
    floor_95 = max(2.0, 1.96 * ratio * w_med)
    return floor_68, floor_95


def _compute_causal_morph_features(
    morph_res: Dict[str, Any],
    up_to_year: int,
) -> Dict[int, List[float]]:
    """Computes the 21 `MORPH_FIELDS` strictly using epochs `<= up_to_year`."""
    years_sub = [yr for yr in morph_res["years"] if yr <= up_to_year]
    sorted_tids = morph_res["sorted_tids"]
    t_data = morph_res["transects_data"]
    n_t = len(sorted_tids)
    p_c = morph_res["p_center"][years_sub]
    p_w = morph_res["p_width"][years_sub]
    p_l = morph_res["p_left"][years_sub]
    p_r = morph_res["p_right"][years_sub]

    yr_last = years_sub[-1]
    yr_prev = years_sub[-2] if len(years_sub) > 1 else yr_last
    dt_r = max(1.0 / 365.25, float(yr_last - yr_prev)) if yr_last != yr_prev else 1.0

    def _finite_series_arr(df_mat: pd.DataFrame, col_key: Any, fallback_df: pd.DataFrame) -> np.ndarray:
        s = pd.to_numeric(df_mat[col_key], errors="coerce")
        if s.isna().any():
            s = pd.to_numeric(fallback_df.ffill(axis=1).bfill(axis=1)[col_key], errors="coerce")
        return s.interpolate(method="linear", limit_direction="both").fillna(0.0).to_numpy(dtype=np.float64)

    c_arr = _finite_series_arr(p_c, yr_last, p_c)
    w_arr = np.maximum(1e-3, _finite_series_arr(p_w, yr_last, p_w))
    l_arr = _finite_series_arr(p_l, yr_last, p_l)
    r_arr = _finite_series_arr(p_r, yr_last, p_r)
    c_prev_arr = _finite_series_arr(p_c, yr_prev, p_c)
    l_prev_arr = _finite_series_arr(p_l, yr_prev, p_l)
    r_prev_arr = _finite_series_arr(p_r, yr_prev, p_r)
    v_arr = (c_arr - c_prev_arr) / dt_r

    cx = np.array([t_data[tid]["origin_x"] + c_arr[i] * t_data[tid]["ux"] for i, tid in enumerate(sorted_tids)])
    cy = np.array([t_data[tid]["origin_y"] + c_arr[i] * t_data[tid]["uy"] for i, tid in enumerate(sorted_tids)])
    lx = np.array([t_data[tid]["origin_x"] + l_arr[i] * t_data[tid]["ux"] for i, tid in enumerate(sorted_tids)])
    ly = np.array([t_data[tid]["origin_y"] + l_arr[i] * t_data[tid]["uy"] for i, tid in enumerate(sorted_tids)])
    rx = np.array([t_data[tid]["origin_x"] + r_arr[i] * t_data[tid]["ux"] for i, tid in enumerate(sorted_tids)])
    ry = np.array([t_data[tid]["origin_y"] + r_arr[i] * t_data[tid]["uy"] for i, tid in enumerate(sorted_tids)])

    curv_c = _compute_menger_curvature(cx, cy)
    curv_l = _compute_menger_curvature(lx, ly)
    curv_r = _compute_menger_curvature(rx, ry)
    rc = np.array([min(50000.0, 1.0 / abs(k) if abs(k) > 1e-6 else 50000.0) for k in curv_c])
    hickin = np.array([min(50.0, rc[i] / max(1.0, w_arr[i])) for i in range(n_t)])

    lags = [np.roll(curv_c, k) for k in range(1, 6)]
    for k, lag in enumerate(lags, start=1):
        lag[: min(k, n_t)] = curv_c[0]
    curv_grad = np.gradient(curv_c) if n_t >= 2 else np.zeros(n_t)

    sinuosity = np.ones(n_t)
    deflect = np.zeros(n_t)
    k_win = 5
    for i in range(n_t):
        i0, i1 = max(0, i - k_win), min(n_t - 1, i + k_win)
        seg = sum(math.hypot(cx[j + 1] - cx[j], cy[j + 1] - cy[j]) for j in range(i0, i1))
        ch = math.hypot(cx[i1] - cx[i0], cy[i1] - cy[i0])
        sinuosity[i] = seg / max(ch, 1.0)
        v1 = (cx[i] - cx[i0], cy[i] - cy[i0])
        v2 = (cx[i1] - cx[i], cy[i1] - cy[i])
        m1, m2 = math.hypot(*v1), math.hypot(*v2)
        if m1 > 0 and m2 > 0:
            deflect[i] = math.degrees(math.acos(max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (m1 * m2)))))

    bend_rel = np.full(n_t, 0.5)
    infl = [0] + [j for j in range(1, n_t) if curv_c[j] * curv_c[j - 1] < 0] + [n_t - 1]
    for b in range(len(infl) - 1):
        i0, i1 = infl[b], infl[b + 1]
        bl = max(1, i1 - i0)
        for j in range(i0, i1 + 1):
            bend_rel[j] = (j - i0) / bl

    mean_w = max(1.0, float(np.mean(w_arr)))
    norm_w = w_arr / mean_w
    dl = l_arr - l_prev_arr
    dr = r_arr - r_prev_arr
    asym = np.clip((dl + dr) / (np.abs(dl) + np.abs(dr) + 1e-3), -1.0, 1.0)

    neck_d = np.full(n_t, 10000.0)
    neck_r = np.full(n_t, 50.0)
    pts = np.column_stack([cx, cy])
    for i in range(n_t):
        val_idx = [j for j in range(n_t) if abs(i - j) > 15]
        if val_idx:
            md = float(np.min(np.hypot(*(pts[val_idx] - pts[i]).T)))
            neck_d[i] = md
            neck_r[i] = min(50.0, md / max(w_arr[i], 1.0))

    vol = np.zeros(n_t)
    r2_lin = np.ones(n_t)
    yr_vals = np.array(years_sub, dtype=np.float64)
    for i in range(n_t):
        cs_raw = p_c.iloc[i].to_numpy(dtype=np.float64)
        valid_c = np.isfinite(cs_raw) & np.isfinite(yr_vals)
        cs = cs_raw[valid_c]
        yrs_c = yr_vals[valid_c]
        deltas = np.diff(cs)
        vol[i] = float(np.std(deltas)) if len(deltas) > 0 else 0.0
        if len(yrs_c) >= 2 and np.ptp(yrs_c) > 0:
            sl, ic = np.polyfit(yrs_c, cs, 1)
            yp = sl * yrs_c + ic
            ssr = float(np.sum((cs - yp) ** 2))
            sst = float(np.sum((cs - np.mean(cs)) ** 2))
            r2_lin[i] = max(0.0, 1.0 - ssr / sst) if sst > 0 else 1.0

    sp_var = np.array([float(np.var(v_arr[max(0, i - k_win) : min(n_t, i + k_win + 1)])) for i in range(n_t)])

    out: Dict[int, List[float]] = {}
    for i, tid in enumerate(sorted_tids):
        vals = [
            float(curv_c[i]), float(rc[i]), float(hickin[i]), float(curv_l[i]), float(curv_r[i]),
            float(lags[0][i]), float(lags[1][i]), float(lags[2][i]), float(lags[3][i]), float(lags[4][i]),
            float(curv_grad[i]), float(sinuosity[i]), float(deflect[i]), float(bend_rel[i]),
            float(norm_w[i]), float(asym[i]), float(neck_d[i]), float(neck_r[i]),
            float(vol[i]), float(r2_lin[i]), float(sp_var[i]),
        ]
        out[tid] = [v if math.isfinite(v) else 0.0 for v in vals]
    return out


def build_training_matrix(
    morph_res: Dict[str, Any],
    records_df: pd.DataFrame,
    strict_causal_features: bool = True,
    include_initial_zero_vel: bool = False,
) -> pd.DataFrame:
    """
    Assembles multi-interval training matrix across historical epoch pairs `(t1 -> t2)`.

    Defaults to `strict_causal_features=True` (computing all 21 morphometrics
    strictly from epochs `<= t1`) and `include_initial_zero_vel=False` (excluding
    `idx1 == 0` rows without observed prior velocity when `len(years) >= 4`, while
    always including the `has_prior_vel` indicator in the 32-feature vector).
    """
    p_center = morph_res["p_center"]
    p_width = morph_res["p_width"]
    years = morph_res["years"]
    sorted_tids = list(p_center.index)
    n_transects = len(sorted_tids)

    static_morph: Dict[int, List[float]] = {}
    if not strict_causal_features:
        for _, row in records_df.iterrows():
            tid = int(row["TransectID"])
            vals = []
            for f in MORPH_FIELDS:
                raw = row.get(f, 0.0)
                try:
                    fv = float(raw) if raw is not None else 0.0
                except (TypeError, ValueError):
                    fv = 0.0
                vals.append(fv if math.isfinite(fv) else 0.0)
            static_morph[tid] = vals

    # Keep idx1 == 0 only when requested or when <= 3 epochs exist (otherwise train split would be empty).
    skip_idx0 = (not include_initial_zero_vel) and (len(years) >= 4)

    causal_cache: Dict[int, Dict[int, List[float]]] = {}
    records: List[Dict[str, Any]] = []

    for idx1 in range(len(years)):
        if skip_idx0 and idx1 == 0:
            continue
        t1 = years[idx1]
        if strict_causal_features and t1 not in causal_cache:
            causal_cache[t1] = _compute_causal_morph_features(morph_res, t1)
        morph_t1 = causal_cache[t1] if strict_causal_features else static_morph

        for idx2 in range(idx1 + 1, len(years)):
            t2 = years[idx2]
            dt = float(t2 - t1)
            if not math.isfinite(dt) or dt <= 0.0:
                continue
            span_steps = int(idx2 - idx1)
            for i, tid in enumerate(sorted_tids):
                c1 = float(p_center.loc[tid, t1])
                w1 = float(p_width.loc[tid, t1])
                c2 = float(p_center.loc[tid, t2])
                w2 = float(p_width.loc[tid, t2])
                if not (
                    math.isfinite(c1)
                    and math.isfinite(w1)
                    and math.isfinite(c2)
                    and math.isfinite(w2)
                    and w1 > 0.0
                    and w2 > 0.0
                ):
                    continue
                if idx1 > 0:
                    t_prior = years[idx1 - 1]
                    dt_p = max(1.0 / 365.25, float(t1 - t_prior))
                    c_prior = float(p_center.loc[tid, t_prior])
                    w_prior = float(p_width.loc[tid, t_prior])
                    if math.isfinite(c_prior) and math.isfinite(w_prior):
                        vc = (c1 - c_prior) / dt_p
                        vw = (w1 - w_prior) / dt_p
                        has_prior_vel = 1.0
                    else:
                        vc, vw = 0.0, 0.0
                        has_prior_vel = 0.0
                else:
                    vc, vw = 0.0, 0.0
                    has_prior_vel = 0.0

                i_up1 = max(0, i - 1)
                i_dn1 = min(n_transects - 1, i + 1)
                c_up1_raw = float(p_center.iloc[i_up1][t1])
                c_dn1_raw = float(p_center.iloc[i_dn1][t1])
                c_up1 = c_up1_raw if math.isfinite(c_up1_raw) else c1
                c_dn1 = c_dn1_raw if math.isfinite(c_dn1_raw) else c1
                c_curv = c1 - (c_up1 + c_dn1) / 2.0
                w_up1_raw = float(p_width.iloc[i_up1][t1])
                w_dn1_raw = float(p_width.iloc[i_dn1][t1])
                w_up1 = w_up1_raw if math.isfinite(w_up1_raw) else w1
                w_dn1 = w_dn1_raw if math.isfinite(w_dn1_raw) else w1
                m_feats = morph_t1.get(tid, [0.0] * len(MORPH_FIELDS))

                log_w_ratio = math.log(max(w2, 1e-3) / max(w1, 1e-3))
                feature_vec = [c1, w1, vc, vw, dt, c_up1, c_dn1, c_curv, w_up1, w_dn1] + m_feats + [has_prior_vel]
                feature_vec = [float(v) if math.isfinite(float(v)) else 0.0 for v in feature_vec]
                records.append({
                    "TransectID": tid,
                    "t1": t1,
                    "t2": t2,
                    "dt": dt,
                    "idx1": idx1,
                    "idx2": idx2,
                    "span_steps": span_steps,
                    "has_prior_vel": has_prior_vel,
                    "X": feature_vec,
                    "y_c": c2 - c1,
                    "y_w": w2 - w1,
                    "y_log_w": log_w_ratio,
                    "c1": c1,
                    "c2": c2,
                    "w1": w1,
                    "w2": w2,
                })

    return pd.DataFrame(records)


def _compute_sample_weights(df_sub: pd.DataFrame, mode: str = "inverse_dt_overlap") -> np.ndarray:
    n = len(df_sub)
    if n == 0:
        return np.ones(0, dtype=np.float64)
    m = str(mode or "inverse_dt_overlap").strip().lower()
    if m == "uniform":
        return np.ones(n, dtype=np.float64)
    dt = np.maximum(1.0, df_sub["dt"].to_numpy(dtype=np.float64))
    if m == "inverse_dt":
        w = 1.0 / dt
    elif m == "inverse_dt_overlap":
        steps = (
            np.maximum(1.0, df_sub["span_steps"].to_numpy(dtype=np.float64))
            if "span_steps" in df_sub.columns
            else np.ones(n, dtype=np.float64)
        )
        w = 1.0 / (dt * steps)
    else:
        raise ValueError(f"Unsupported sample_weight_mode={mode!r}. Expected 'inverse_dt_overlap', 'inverse_dt', or 'uniform'.")
    mean_w = float(np.mean(w))
    return w / mean_w if mean_w > 0 else np.ones(n, dtype=np.float64)


def _fit_with_optional_weight(estimator: Any, X: np.ndarray, y: np.ndarray, sample_weight: Optional[np.ndarray]) -> Any:
    if sample_weight is None:
        return estimator.fit(X, y)
    target_est = getattr(estimator, "regressor", estimator)
    try:
        sig = inspect.signature(target_est.fit)
        supports_sw = "sample_weight" in sig.parameters
    except (TypeError, ValueError):
        supports_sw = False
    if supports_sw:
        try:
            return estimator.fit(X, y, sample_weight=sample_weight)
        except TypeError:
            pass
    return estimator.fit(X, y)


def _compute_bilateral_metrics(
    c_true: np.ndarray,
    w_true: np.ndarray,
    c_pred: np.ndarray,
    w_pred: np.ndarray,
    tids: Sequence[int],
    t_data: Dict[int, Dict[str, Any]],
) -> Dict[str, float]:
    """Computes bilateral Left+Right bank errors, Hausdorff, Modified Hausdorff, and Polygon IoU."""
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

    c_true = np.asarray(c_true, dtype=np.float64)
    w_true = np.asarray(w_true, dtype=np.float64)
    c_pred = np.asarray(c_pred, dtype=np.float64)
    w_pred = np.asarray(w_pred, dtype=np.float64)
    tids_arr = np.asarray(tids)

    valid = np.isfinite(c_true) & np.isfinite(w_true) & np.isfinite(c_pred) & np.isfinite(w_pred)
    if not np.any(valid):
        return {
            "Centerline_RMSE_m": 0.0,
            "Centerline_MAE_m": 0.0,
            "Centerline_R2": 0.0,
            "Width_RMSE_m": 0.0,
            "Width_MAE_m": 0.0,
            "Width_R2": 0.0,
            "Bankline_Mean_Error_m": 0.0,
            "Left_Bank_RMSE_m": 0.0,
            "Right_Bank_RMSE_m": 0.0,
            "Hausdorff_Distance_m": 0.0,
            "Modified_Hausdorff_m": 0.0,
            "Polygon_IoU": 0.0,
        }
    c_true = c_true[valid]
    w_true = w_true[valid]
    c_pred = c_pred[valid]
    w_pred = w_pred[valid]
    tids = tids_arr[valid]

    rmse_c = math.sqrt(mean_squared_error(c_true, c_pred))
    mae_c = float(mean_absolute_error(c_true, c_pred))
    r2_c = float(r2_score(c_true, c_pred)) if len(c_true) > 1 else 0.0
    rmse_w = math.sqrt(mean_squared_error(w_true, w_pred))
    mae_w = float(mean_absolute_error(w_true, w_pred))
    r2_w = float(r2_score(w_true, w_pred)) if len(w_true) > 1 else 0.0

    n = len(tids)
    pts_true_l = np.zeros((n, 2), dtype=np.float64)
    pts_pred_l = np.zeros((n, 2), dtype=np.float64)
    pts_true_r = np.zeros((n, 2), dtype=np.float64)
    pts_pred_r = np.zeros((n, 2), dtype=np.float64)

    for j, tid in enumerate(tids):
        t = t_data[int(tid)]
        dl_t = c_true[j] + 0.5 * w_true[j]
        dl_p = c_pred[j] + 0.5 * w_pred[j]
        dr_t = c_true[j] - 0.5 * w_true[j]
        dr_p = c_pred[j] - 0.5 * w_pred[j]
        pts_true_l[j] = [t["origin_x"] + dl_t * t["ux"], t["origin_y"] + dl_t * t["uy"]]
        pts_pred_l[j] = [t["origin_x"] + dl_p * t["ux"], t["origin_y"] + dl_p * t["uy"]]
        pts_true_r[j] = [t["origin_x"] + dr_t * t["ux"], t["origin_y"] + dr_t * t["uy"]]
        pts_pred_r[j] = [t["origin_x"] + dr_p * t["ux"], t["origin_y"] + dr_p * t["uy"]]

    err_l = np.hypot(pts_pred_l[:, 0] - pts_true_l[:, 0], pts_pred_l[:, 1] - pts_true_l[:, 1])
    err_r = np.hypot(pts_pred_r[:, 0] - pts_true_r[:, 0], pts_pred_r[:, 1] - pts_true_r[:, 1])
    mean_bank_err = float(0.5 * (np.mean(err_l) + np.mean(err_r))) if n > 0 else 0.0
    rmse_bank_l = math.sqrt(float(np.mean(err_l ** 2))) if n > 0 else 0.0
    rmse_bank_r = math.sqrt(float(np.mean(err_r ** 2))) if n > 0 else 0.0

    hd_l = max(float(directed_hausdorff(pts_pred_l, pts_true_l)[0]), float(directed_hausdorff(pts_true_l, pts_pred_l)[0])) if n > 0 else 0.0
    hd_r = max(float(directed_hausdorff(pts_pred_r, pts_true_r)[0]), float(directed_hausdorff(pts_true_r, pts_pred_r)[0])) if n > 0 else 0.0
    hausdorff_bilateral = max(hd_l, hd_r)

    # Modified Hausdorff Distance (Dubuisson & Jain, 1994) averaged over L+R
    if n > 0:
        d_mat_l = np.hypot(pts_pred_l[:, 0:1] - pts_true_l[None, :, 0], pts_pred_l[:, 1:2] - pts_true_l[None, :, 1])
        d_mat_r = np.hypot(pts_pred_r[:, 0:1] - pts_true_r[None, :, 0], pts_pred_r[:, 1:2] - pts_true_r[None, :, 1])
        mhd_l = max(float(np.mean(np.min(d_mat_l, axis=1))), float(np.mean(np.min(d_mat_l, axis=0))))
        mhd_r = max(float(np.mean(np.min(d_mat_r, axis=1))), float(np.mean(np.min(d_mat_r, axis=0))))
        mhd_bilateral = 0.5 * (mhd_l + mhd_r)
    else:
        mhd_bilateral = 0.0

    # Channel Polygon IoU (requires ordered >= 2 transects)
    poly_iou = 0.0
    if n >= 2:
        order = np.argsort(np.asarray(tids, dtype=np.int64))
        tl = [tuple(pts_true_l[k]) for k in order]
        tr = [tuple(pts_true_r[k]) for k in order]
        pl = [tuple(pts_pred_l[k]) for k in order]
        pr = [tuple(pts_pred_r[k]) for k in order]
        try:
            g_true = Polygon(tl + tr[::-1])
            g_pred = Polygon(pl + pr[::-1])
            if not g_true.is_valid:
                g_true = g_true.buffer(0)
            if not g_pred.is_valid:
                g_pred = g_pred.buffer(0)
            union_area = float(g_true.union(g_pred).area)
            if union_area > 0.0:
                poly_iou = float(g_true.intersection(g_pred).area / union_area)
        except Exception:
            poly_iou = 0.0

    return {
        "Centerline_RMSE_m": round(rmse_c, 2),
        "Centerline_MAE_m": round(mae_c, 2),
        "Centerline_R2": round(r2_c, 4),
        "Width_RMSE_m": round(rmse_w, 2),
        "Width_MAE_m": round(mae_w, 2),
        "Width_R2": round(r2_w, 4),
        "Bankline_Mean_Error_m": round(mean_bank_err, 2),
        "Left_Bank_RMSE_m": round(rmse_bank_l, 2),
        "Right_Bank_RMSE_m": round(rmse_bank_r, 2),
        "Hausdorff_Distance_m": round(hausdorff_bilateral, 2),
        "Modified_Hausdorff_m": round(mhd_bilateral, 2),
        "Polygon_IoU": round(poly_iou, 4),
    }


def _reconstruct_width(
    w_init: np.ndarray,
    raw_w_pred: np.ndarray,
    w_floor: float,
    use_log_width: bool,
) -> np.ndarray:
    if use_log_width:
        return np.maximum(w_floor, w_init * np.exp(np.clip(raw_w_pred, -3.0, 3.0)))
    return np.maximum(w_floor, w_init + raw_w_pred)


def _get_uncy_series(morph_data_res: Dict[str, Any], tid: int, years_seq: Sequence[int]) -> List[float]:
    p_uncy = morph_data_res.get("p_uncy")
    if p_uncy is None or p_uncy.empty or tid not in p_uncy.index:
        return [400.0] * len(years_seq)
    out: List[float] = []
    for yr in years_seq:
        try:
            u = float(p_uncy.loc[tid, yr]) if yr in p_uncy.columns else 10.0
            u = u if math.isfinite(u) and u > 0.0 else 10.0
        except Exception:
            u = 10.0
        out.append(max(1.0, u * u))
    return out


def _fit_cqr_calibrator(
    X_all: np.ndarray,
    y_c_all: np.ndarray,
    tids_all: np.ndarray,
    dt_all: np.ndarray,
    sorted_tids: Sequence[int],
    sample_weights: Optional[np.ndarray] = None,
    n_blocks: int = 4,
) -> Dict[str, Any]:
    """
    Fits Split/Blocked-OOF Conformalized Quantile Regression (Romano et al., 2019)
    using HistGradientBoostingRegressor(loss='quantile') at taus {0.025, 0.16, 0.50, 0.84, 0.975}.
    """
    from sklearn.ensemble import HistGradientBoostingRegressor

    n = len(X_all)
    if n < 8:
        scale_fb = max(1.0, float(np.std(y_c_all)) if n > 1 else 10.0)
        return {
            "fitted": False,
            "dt_cal_max": float(np.max(dt_all)) if n > 0 else 4.0,
            "q68_adj": scale_fb,
            "q95_adj": 1.96 * scale_fb,
            "coverage_68": 0.68,
            "coverage_95": 0.95,
        }

    # Build spatially blocked calibration folds along sorted_tids so calibration scores
    # never leak adjacent transects.
    n_t = len(sorted_tids)
    eff_blocks = min(n_blocks, max(2, n_t // 4))
    tid_to_block = {int(tid): min(eff_blocks - 1, int((idx * eff_blocks) // max(1, n_t))) for idx, tid in enumerate(sorted_tids)}
    blocks = np.array([tid_to_block.get(int(t), 0) for t in tids_all], dtype=np.int64)
    uniq_blocks = np.unique(blocks)

    taus = (0.025, 0.16, 0.50, 0.84, 0.975)

    def _make_q_model(tau: float, n_tr: int) -> HistGradientBoostingRegressor:
        min_leaf = min(25, max(2, n_tr // 10))
        return HistGradientBoostingRegressor(
            loss="quantile",
            quantile=tau,
            learning_rate=0.06,
            max_iter=180,
            max_leaf_nodes=15,
            min_samples_leaf=min_leaf,
            l2_regularization=5.0,
            random_state=42,
        )

    oof_preds: Dict[float, np.ndarray] = {tau: np.full(n, np.nan, dtype=np.float64) for tau in taus}
    if len(uniq_blocks) >= 2:
        for b in uniq_blocks:
            cal_mask = blocks == b
            tr_mask = ~cal_mask
            if tr_mask.sum() < 4 or cal_mask.sum() < 1:
                continue
            sw_tr = sample_weights[tr_mask] if sample_weights is not None else None
            for tau in taus:
                qm = _make_q_model(tau, int(tr_mask.sum()))
                _fit_with_optional_weight(qm, X_all[tr_mask], y_c_all[tr_mask], sw_tr)
                oof_preds[tau][cal_mask] = qm.predict(X_all[cal_mask])

    valid_cal = np.isfinite(oof_preds[0.025]) & np.isfinite(oof_preds[0.975])
    if valid_cal.sum() < 4:
        # Small-N fallback: single split
        split_idx = max(4, int(0.7 * n))
        if split_idx < n:
            sw_tr = sample_weights[:split_idx] if sample_weights is not None else None
            for tau in taus:
                qm = _make_q_model(tau, split_idx)
                _fit_with_optional_weight(qm, X_all[:split_idx], y_c_all[:split_idx], sw_tr)
                oof_preds[tau][split_idx:] = qm.predict(X_all[split_idx:])
            valid_cal = np.isfinite(oof_preds[0.025]) & np.isfinite(oof_preds[0.975])

    def _conformal_quantile(scores: np.ndarray, alpha: float) -> float:
        m = len(scores)
        if m == 0:
            return 0.0
        level = min(1.0, math.ceil((m + 1) * (1.0 - alpha)) / float(m))
        return float(np.quantile(scores, level, method="higher") if hasattr(np, "quantile") else np.percentile(scores, level * 100.0))

    if valid_cal.sum() >= 3:
        yc_cal = y_c_all[valid_cal]
        e95 = np.maximum(oof_preds[0.025][valid_cal] - yc_cal, yc_cal - oof_preds[0.975][valid_cal])
        e68 = np.maximum(oof_preds[0.16][valid_cal] - yc_cal, yc_cal - oof_preds[0.84][valid_cal])
        q95_adj = _conformal_quantile(e95, alpha=0.05)
        q68_adj = _conformal_quantile(e68, alpha=0.32)
        in_95 = (yc_cal >= (oof_preds[0.025][valid_cal] - q95_adj)) & (yc_cal <= (oof_preds[0.975][valid_cal] + q95_adj))
        in_68 = (yc_cal >= (oof_preds[0.16][valid_cal] - q68_adj)) & (yc_cal <= (oof_preds[0.84][valid_cal] + q68_adj))
        cov_95 = float(np.mean(in_95))
        cov_68 = float(np.mean(in_68))
    else:
        q95_adj, q68_adj = 0.0, 0.0
        cov_95, cov_68 = 0.95, 0.68

    # Fit final production quantile models on 100% of available samples
    q_models: Dict[float, HistGradientBoostingRegressor] = {}
    for tau in taus:
        qm = _make_q_model(tau, n)
        _fit_with_optional_weight(qm, X_all, y_c_all, sample_weights)
        q_models[tau] = qm

    return {
        "fitted": True,
        "q_models": q_models,
        "q68_adj": float(q68_adj),
        "q95_adj": float(q95_adj),
        "coverage_68": round(cov_68, 4),
        "coverage_95": round(cov_95, 4),
        "dt_cal_max": max(1.0, float(np.max(dt_all))) if len(dt_all) > 0 else 4.0,
        "n_cal": int(valid_cal.sum()),
    }


def _predict_cqr_halfwidths(
    cqr_state: Dict[str, Any],
    X_fut: np.ndarray,
    dt_fut: float,
    floor_68: float,
    floor_95: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Evaluates CQR quantile models at X_fut (clamping tree dt input to dt_cal_max and
    propagating diffusive growth (dt_fut / dt_cal_max)^0.5 beyond observed spans so
    intervals grow physically across 2030/2040/2050 without freezing).
    Returns (median_dc, halfwidth_68_arr, halfwidth_95_arr).
    """
    n = len(X_fut)
    dt_cal_max = max(1.0, float(cqr_state.get("dt_cal_max", 4.0)))
    horizon_scale = math.sqrt(float(dt_fut) / dt_cal_max) if dt_fut > dt_cal_max else 1.0
    eff_floor_68 = floor_68 * horizon_scale
    eff_floor_95 = floor_95 * horizon_scale

    if not cqr_state.get("fitted", False):
        scale = math.sqrt(max(0.25, float(dt_fut) / dt_cal_max))
        h68 = np.full(n, max(eff_floor_68, float(cqr_state["q68_adj"]) * scale), dtype=np.float64)
        h95 = np.full(n, max(eff_floor_95, float(cqr_state["q95_adj"]) * scale), dtype=np.float64)
        return np.zeros(n, dtype=np.float64), h68, h95

    X_eval = X_fut.copy()
    if dt_fut > dt_cal_max:
        X_eval[:, 4] = dt_cal_max

    q_models = cqr_state["q_models"]
    q025 = q_models[0.025].predict(X_eval)
    q16 = q_models[0.16].predict(X_eval)
    q50 = q_models[0.50].predict(X_eval)
    q84 = q_models[0.84].predict(X_eval)
    q975 = q_models[0.975].predict(X_eval)

    raw_h68 = np.maximum(0.0, 0.5 * (q84 - q16)) + float(cqr_state["q68_adj"])
    raw_h95 = np.maximum(0.0, 0.5 * (q975 - q025)) + float(cqr_state["q95_adj"])
    h68 = np.maximum(eff_floor_68, np.maximum(1.0, raw_h68) * horizon_scale)
    h95 = np.maximum(eff_floor_95, np.maximum(h68 * 1.25, np.maximum(2.0, raw_h95) * horizon_scale))
    return q50, h68, h95


def run_spatiotemporal_cv(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    *,
    chosen_model_name: str = "Gradient Boosting (HistGBR)",
    min_width_m: Optional[float] = None,
    min_width_ratio: float = 0.10,
    use_log_width: bool = True,
    sample_weight_mode: str = "inverse_dt_overlap",
    spatial_cv_folds: int = 5,
    spatial_buffer_transects: int = 5,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Executes mandatory Spatio-Temporal Blocked Cross-Validation:
      1. Spatial Block CV: contiguous reach blocks along `sorted_tids` with a
         spatial buffer gap (>= `spatial_buffer_transects`) to sever spatial lag leakage.
      2. Rolling-Origin Temporal CV: expanding-window `t2 <= t_cut -> (t_cut -> t_next)`.
      3. Spatio-Temporal Blocked CV: simultaneous spatial block + buffer + temporal split.
    """
    from sklearn.compose import TransformedTargetRegressor
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    from sklearn.linear_model import Ridge, RidgeCV
    from sklearn.neural_network import MLPRegressor
    from sklearn.preprocessing import StandardScaler

    sorted_tids = list(morph_data_res["sorted_tids"])
    sorted_years = sorted(morph_data_res["years"])
    t_data = morph_data_res["transects_data"]
    n_t = len(sorted_tids)
    w_curr_arr = morph_data_res.get("w_curr_arr", df_samples["w1"].to_numpy(dtype=np.float64))
    w_floor = _resolve_min_width_m(min_width_m, min_width_ratio, w_curr_arr)

    def _build_est(n_tr: int) -> Tuple[Any, Any, bool]:
        key = chosen_model_name
        if key == "Ridge Regression":
            m_c = RidgeCV(alphas=(1.0, 10.0, 100.0, 500.0)) if n_tr >= 8 else Ridge(alpha=10.0)
            m_w = RidgeCV(alphas=(1.0, 10.0, 100.0, 500.0)) if n_tr >= 8 else Ridge(alpha=10.0)
            return m_c, m_w, True
        if key == "Random Forest":
            leaf = max(2, min(10, n_tr // 20))
            return (
                RandomForestRegressor(n_estimators=80, max_depth=8, min_samples_leaf=leaf, random_state=42, n_jobs=-1),
                RandomForestRegressor(n_estimators=80, max_depth=8, min_samples_leaf=leaf, random_state=42, n_jobs=-1),
                False,
            )
        if key == "Multi-Layer Perceptron (MLP)":
            return (
                TransformedTargetRegressor(
                    regressor=MLPRegressor(
                        hidden_layer_sizes=(64, 32), alpha=1.0, max_iter=350,
                        early_stopping=n_tr >= 150, random_state=42,
                    ),
                    transformer=StandardScaler(),
                ),
                TransformedTargetRegressor(
                    regressor=MLPRegressor(
                        hidden_layer_sizes=(64, 32), alpha=1.0, max_iter=350,
                        early_stopping=n_tr >= 150, random_state=42,
                    ),
                    transformer=StandardScaler(),
                ),
                True,
            )
        min_leaf = min(30, max(2, n_tr // 8))
        return (
            HistGradientBoostingRegressor(learning_rate=0.06, max_iter=200, max_leaf_nodes=15, min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42),
            HistGradientBoostingRegressor(learning_rate=0.06, max_iter=200, max_leaf_nodes=15, min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42),
            False,
        )

    def _eval_fold(cv_axis: str, fold_lbl: str, df_tr: pd.DataFrame, df_te: pd.DataFrame) -> Optional[Dict[str, Any]]:
        if len(df_tr) < 4 or len(df_te) < 2:
            return None
        X_tr = np.nan_to_num(np.array(list(df_tr["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        X_te = np.nan_to_num(np.array(list(df_te["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        y_c_tr = df_tr["y_c"].to_numpy(dtype=np.float64)
        w_col = "y_log_w" if use_log_width else "y_w"
        y_w_tr = df_tr[w_col].to_numpy(dtype=np.float64)
        sw = _compute_sample_weights(df_tr, sample_weight_mode)

        m_c, m_w, need_scale = _build_est(len(X_tr))
        if need_scale:
            sc = StandardScaler()
            X_tr_u = sc.fit_transform(X_tr)
            X_te_u = sc.transform(X_te)
        else:
            X_tr_u, X_te_u = X_tr, X_te

        _fit_with_optional_weight(m_c, X_tr_u, y_c_tr, sw)
        _fit_with_optional_weight(m_w, X_tr_u, y_w_tr, sw)

        c_init = df_te["c1"].to_numpy(dtype=np.float64)
        w_init = df_te["w1"].to_numpy(dtype=np.float64)
        c_true = df_te["c2"].to_numpy(dtype=np.float64)
        w_true = df_te["w2"].to_numpy(dtype=np.float64)
        c_pred = c_init + m_c.predict(X_te_u)
        w_pred = _reconstruct_width(w_init, m_w.predict(X_te_u), w_floor, use_log_width)

        metrics = _compute_bilateral_metrics(c_true, w_true, c_pred, w_pred, df_te["TransectID"].to_numpy(), t_data)
        return {
            "CV_Axis": cv_axis,
            "Fold": fold_lbl,
            "Train_N": int(len(df_tr)),
            "Test_N": int(len(df_te)),
            **metrics,
        }

    cv_rows: List[Dict[str, Any]] = []
    n_folds = min(max(2, int(spatial_cv_folds)), max(2, n_t // 4)) if n_t >= 8 else 2
    buf_gap = int(spatial_buffer_transects) if n_t >= 25 else max(1, min(int(spatial_buffer_transects), n_t // 8))

    # 1. Spatial Block CV (with >= buf_gap transect buffer around held-out block)
    block_edges = np.linspace(0, n_t, n_folds + 1, dtype=int)
    for f_idx in range(n_folds):
        i0, i1 = int(block_edges[f_idx]), int(block_edges[f_idx + 1])
        if i1 <= i0:
            continue
        test_tids = set(sorted_tids[i0:i1])
        buf_lo, buf_hi = max(0, i0 - buf_gap), min(n_t, i1 + buf_gap)
        excl_tids = set(sorted_tids[buf_lo:buf_hi])
        df_tr = df_samples[~df_samples["TransectID"].isin(excl_tids)]
        df_te = df_samples[df_samples["TransectID"].isin(test_tids)]
        # Evaluate on single-step intervals if available to avoid duplicate horizon weight
        if "span_steps" in df_te.columns and (df_te["span_steps"] == 1).any():
            df_te = df_te[df_te["span_steps"] == 1]
        row = _eval_fold("Spatial_Block_CV", f"Block_{f_idx + 1} (gap={buf_gap})", df_tr, df_te)
        if row:
            cv_rows.append(row)

    # 2. Rolling-Origin Temporal CV
    if len(sorted_years) >= 3:
        for k in range(1, len(sorted_years) - 1):
            t_cut = sorted_years[k]
            t_next = sorted_years[k + 1]
            df_tr = df_samples[df_samples["t2"] <= t_cut]
            df_te = df_samples[(df_samples["t1"] == t_cut) & (df_samples["t2"] == t_next)]
            if df_te.empty:
                df_te = df_samples[df_samples["t2"] == t_next]
            row = _eval_fold("Rolling_Temporal_CV", f"{t_cut}->{t_next}", df_tr, df_te)
            if row:
                cv_rows.append(row)

        # 3. Spatio-Temporal Blocked CV (leave reach block + buffer AND future horizon out)
        t_cut = sorted_years[-2]
        t_next = sorted_years[-1]
        for f_idx in range(n_folds):
            i0, i1 = int(block_edges[f_idx]), int(block_edges[f_idx + 1])
            if i1 <= i0:
                continue
            test_tids = set(sorted_tids[i0:i1])
            buf_lo, buf_hi = max(0, i0 - buf_gap), min(n_t, i1 + buf_gap)
            excl_tids = set(sorted_tids[buf_lo:buf_hi])
            df_tr = df_samples[(df_samples["t2"] <= t_cut) & (~df_samples["TransectID"].isin(excl_tids))]
            df_te = df_samples[(df_samples["t1"] == t_cut) & (df_samples["t2"] == t_next) & (df_samples["TransectID"].isin(test_tids))]
            if df_te.empty:
                df_te = df_samples[(df_samples["t2"] == t_next) & (df_samples["TransectID"].isin(test_tids))]
            row = _eval_fold("SpatioTemporal_Block_CV", f"Block_{f_idx + 1}@{t_cut}->{t_next}", df_tr, df_te)
            if row:
                cv_rows.append(row)

    df_cv = pd.DataFrame(cv_rows)
    summary: Dict[str, Any] = {"spatial_buffer_transects": buf_gap, "spatial_cv_folds": n_folds}
    for axis_key, out_key in (
        ("Spatial_Block_CV", "spatial_block_cv_rmse_c"),
        ("Rolling_Temporal_CV", "rolling_temporal_cv_rmse_c"),
        ("SpatioTemporal_Block_CV", "spatiotemporal_block_cv_rmse_c"),
    ):
        if not df_cv.empty and (df_cv["CV_Axis"] == axis_key).any():
            sub = df_cv[df_cv["CV_Axis"] == axis_key]
            summary[out_key] = round(float(sub["Centerline_RMSE_m"].mean()), 2)
            summary[f"{out_key}_bank_err"] = round(float(sub["Bankline_Mean_Error_m"].mean()), 2)
            summary[f"{out_key}_iou"] = round(float(sub["Polygon_IoU"].mean()), 4)
    return df_cv, summary


def train_and_benchmark(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    chosen_model_name: str = "Gradient Boosting (HistGBR)",
    *,
    min_width_m: Optional[float] = None,
    min_width_ratio: float = 0.10,
    use_log_width: bool = True,
    sample_weight_mode: str = "inverse_dt_overlap",
    spatial_cv_folds: int = 5,
    spatial_buffer_transects: int = 5,
    include_extended_models: bool = False,
) -> Dict[str, Any]:
    """Executes the comparative hindcast benchmark, Spatio-Temporal CV, CQR calibration, and fits production model."""
    if df_samples.empty:
        raise ValueError("No multi-epoch training samples available for forecasting.")
    finite_sample_mask = (
        np.isfinite(pd.to_numeric(df_samples["y_c"], errors="coerce"))
        & np.isfinite(pd.to_numeric(df_samples["y_w"], errors="coerce"))
        & np.isfinite(pd.to_numeric(df_samples["c1"], errors="coerce"))
        & np.isfinite(pd.to_numeric(df_samples["c2"], errors="coerce"))
        & np.isfinite(pd.to_numeric(df_samples["w1"], errors="coerce"))
        & np.isfinite(pd.to_numeric(df_samples["w2"], errors="coerce"))
        & np.isfinite(pd.to_numeric(df_samples["dt"], errors="coerce"))
    )
    if not finite_sample_mask.all():
        df_samples = df_samples[finite_sample_mask].reset_index(drop=True)
    if df_samples.empty:
        raise ValueError("No finite multi-epoch training samples available after filtering NaN rows.")

    w_curr_ref = morph_data_res.get("w_curr_arr", df_samples["w1"].to_numpy(dtype=np.float64))
    w_floor = _resolve_min_width_m(min_width_m, min_width_ratio, w_curr_ref)

    try:
        from sklearn.compose import TransformedTargetRegressor
        from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
        from sklearn.inspection import permutation_importance
        from sklearn.linear_model import Ridge, RidgeCV
        from sklearn.neural_network import MLPRegressor
        from sklearn.preprocessing import StandardScaler
    except ImportError as exc:
        raise ImportError(
            "Tool 5 (`forecast_migration`) requires scikit-learn. Install via `pip install river-analysis[ml]`."
        ) from exc

    sorted_years = sorted(morph_data_res["years"])
    if len(sorted_years) >= 3:
        t_test_end = sorted_years[-1]
        t_test_start = sorted_years[-2]
        train_mask = df_samples["t2"] <= t_test_start
        test_mask = (df_samples["t2"] == t_test_end) & (df_samples["t1"] == t_test_start)
        if test_mask.sum() == 0:
            test_mask = df_samples["t2"] == t_test_end
    else:
        n_samples = len(df_samples)
        train_mask = np.zeros(n_samples, dtype=bool)
        train_mask[: max(1, int(0.7 * n_samples))] = True
        test_mask = ~train_mask
        t_test_start = sorted_years[0]

    if train_mask.sum() == 0 or test_mask.sum() == 0:
        n_samples = len(df_samples)
        train_mask = np.zeros(n_samples, dtype=bool)
        train_mask[: max(1, int(0.7 * n_samples))] = True
        test_mask = ~train_mask
        t_test_start = sorted_years[0]

    df_train = df_samples[train_mask]
    df_test = df_samples[test_mask]

    X_train = np.nan_to_num(np.array(list(df_train["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    y_c_train = df_train["y_c"].to_numpy(dtype=np.float64)
    w_target_col = "y_log_w" if (use_log_width and "y_log_w" in df_train.columns) else "y_w"
    y_w_train = df_train[w_target_col].to_numpy(dtype=np.float64)
    sw_train = _compute_sample_weights(df_train, sample_weight_mode)

    X_test = np.nan_to_num(np.array(list(df_test["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    c_true_test = df_test["c2"].to_numpy(dtype=np.float64)
    w_true_test = df_test["w2"].to_numpy(dtype=np.float64)
    c_init_test = df_test["c1"].to_numpy(dtype=np.float64)
    w_init_test = df_test["w1"].to_numpy(dtype=np.float64)
    dt_test = df_test["dt"].to_numpy(dtype=np.float64)

    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)

    min_leaf = min(30, max(2, len(X_train) // 8))
    rf_leaf = max(2, min(10, len(X_train) // 20))
    models: Dict[str, Dict[str, Any]] = {
        "Persistence (Velocity Extrapolation)": {
            "type": "baseline",
            "predict": lambda X, c_init, dt: (c_init + X[:, 2] * dt, np.maximum(w_floor, X[:, 1] + X[:, 3] * dt)),
        },
        "Ridge Regression": {
            "type": "sklearn",
            "model_c": RidgeCV(alphas=(1.0, 10.0, 100.0, 500.0)) if len(X_train) >= 8 else Ridge(alpha=10.0),
            "model_w": RidgeCV(alphas=(1.0, 10.0, 100.0, 500.0)) if len(X_train) >= 8 else Ridge(alpha=10.0),
            "use_scaled": True,
        },
        "Random Forest": {
            "type": "sklearn",
            "model_c": RandomForestRegressor(n_estimators=100, max_depth=8, min_samples_leaf=rf_leaf, random_state=42, n_jobs=-1),
            "model_w": RandomForestRegressor(n_estimators=100, max_depth=8, min_samples_leaf=rf_leaf, random_state=42, n_jobs=-1),
            "use_scaled": False,
        },
        "Gradient Boosting (HistGBR)": {
            "type": "sklearn",
            "model_c": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
            ),
            "model_w": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
            ),
            "use_scaled": False,
        },
        "Kinematic Kalman Filter (KF)": {"type": "kalman"},
        "Multi-Layer Perceptron (MLP)": {
            "type": "sklearn",
            "model_c": TransformedTargetRegressor(
                regressor=MLPRegressor(
                    hidden_layer_sizes=(64, 32),
                    alpha=1.0,
                    max_iter=350,
                    early_stopping=len(X_train) >= 150,
                    random_state=42,
                ),
                transformer=StandardScaler(),
            ),
            "model_w": TransformedTargetRegressor(
                regressor=MLPRegressor(
                    hidden_layer_sizes=(64, 32),
                    alpha=1.0,
                    max_iter=350,
                    early_stopping=len(X_train) >= 150,
                    random_state=42,
                ),
                transformer=StandardScaler(),
            ),
            "use_scaled": True,
        },
    }

    if include_extended_models or chosen_model_name in ("Conformal Quantile (CQR)", "EKF-Hybrid (KF + HistGBR)"):
        models["Conformal Quantile (CQR)"] = {
            "type": "sklearn",
            "model_c": HistGradientBoostingRegressor(
                loss="quantile", quantile=0.50, learning_rate=0.06, max_iter=250,
                max_leaf_nodes=15, min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
            ),
            "model_w": HistGradientBoostingRegressor(
                loss="quantile", quantile=0.50, learning_rate=0.06, max_iter=250,
                max_leaf_nodes=15, min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
            ),
            "use_scaled": False,
        }
        models["EKF-Hybrid (KF + HistGBR)"] = {
            "type": "ekf_hybrid",
            "model_c": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
            ),
            "model_w": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
            ),
        }

    benchmark_results: List[Dict[str, Any]] = []
    tids = df_test["TransectID"].to_numpy()
    t_data = morph_data_res["transects_data"]
    y_c_test_resid = c_true_test - c_init_test
    train_scores: List[float] = []
    val_scores: List[float] = []
    holdout_c_pred_chosen: Optional[np.ndarray] = None
    chosen_fitted_c: Any = None
    chosen_use_scaled = False

    hist_years = [yr for yr in sorted_years if yr <= t_test_start] or sorted_years[:1]
    kf_c_pred_test: Optional[np.ndarray] = None
    kf_w_pred_test: Optional[np.ndarray] = None

    def _run_kf_test() -> Tuple[np.ndarray, np.ndarray]:
        nonlocal kf_c_pred_test, kf_w_pred_test
        if kf_c_pred_test is not None and kf_w_pred_test is not None:
            return kf_c_pred_test, kf_w_pred_test
        kf_c = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
        kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
        cp_arr = np.zeros(len(tids), dtype=np.float64)
        wp_arr = np.zeros(len(tids), dtype=np.float64)
        for j, tid in enumerate(tids):
            tid_i = int(tid)
            r_seq_all = _get_uncy_series(morph_data_res, tid_i, hist_years)
            raw_c = [float(morph_data_res["p_center"].loc[tid_i, yr]) for yr in hist_years]
            raw_w = [float(morph_data_res["p_width"].loc[tid_i, yr]) for yr in hist_years]
            valid_kf = [
                (yr, mc, mw, rv)
                for yr, mc, mw, rv in zip(hist_years, raw_c, raw_w, r_seq_all)
                if math.isfinite(mc) and math.isfinite(mw)
            ]
            if valid_kf:
                ky, kc_seq, kw_seq, kr_seq = zip(*valid_kf)
                cp, _, _ = kf_c.filter_and_forecast(list(ky), list(kc_seq), float(dt_test[j]), r_vars=list(kr_seq))
                wp, _, _ = kf_w.filter_and_forecast(list(ky), list(kw_seq), float(dt_test[j]), r_vars=list(kr_seq))
            else:
                cp = float(c_init_test[j])
                wp = float(w_init_test[j])
            cp_arr[j] = cp
            wp_arr[j] = max(w_floor, wp)
        kf_c_pred_test, kf_w_pred_test = cp_arr, wp_arr
        return cp_arr, wp_arr

    for name, cfg in models.items():
        t0 = time.time()
        if cfg["type"] == "baseline":
            c_pred, w_pred = cfg["predict"](X_test, c_init_test, dt_test)
            train_time = 0.001
            epochs = 1
        elif cfg["type"] == "kalman":
            c_pred, w_pred = _run_kf_test()
            train_time = time.time() - t0
            epochs = 1
        elif cfg["type"] == "ekf_hybrid":
            c_kf, w_kf = _run_kf_test()
            _fit_with_optional_weight(cfg["model_c"], X_train, y_c_train, sw_train)
            _fit_with_optional_weight(cfg["model_w"], X_train, y_w_train, sw_train)
            c_ml = c_init_test + cfg["model_c"].predict(X_test)
            w_ml = _reconstruct_width(w_init_test, cfg["model_w"].predict(X_test), w_floor, use_log_width)
            c_pred = 0.5 * (c_kf + c_ml)
            w_pred = np.maximum(w_floor, 0.5 * (w_kf + w_ml))
            train_time = time.time() - t0
            epochs = int(getattr(cfg["model_c"], "n_iter_", 1) or 1)
        else:
            X_tr = X_train_scaled if cfg["use_scaled"] else X_train
            X_te = X_test_scaled if cfg["use_scaled"] else X_test
            _fit_with_optional_weight(cfg["model_c"], X_tr, y_c_train, sw_train)
            _fit_with_optional_weight(cfg["model_w"], X_tr, y_w_train, sw_train)
            train_time = time.time() - t0
            c_pred = c_init_test + cfg["model_c"].predict(X_te)
            w_pred = _reconstruct_width(w_init_test, cfg["model_w"].predict(X_te), w_floor, use_log_width)
            reg_c = getattr(cfg["model_c"], "regressor_", cfg["model_c"])
            epochs = int(getattr(reg_c, "n_iter_", 1) or 1)
            if hasattr(reg_c, "staged_predict") and (name == chosen_model_name or not train_scores):
                train_scores = [float(np.mean((y_c_train - p) ** 2)) for p in reg_c.staged_predict(X_tr)]
                val_scores = [float(np.mean((y_c_test_resid - p) ** 2)) for p in reg_c.staged_predict(X_te)]
            if name == chosen_model_name or (chosen_fitted_c is None and name == "Gradient Boosting (HistGBR)"):
                chosen_fitted_c = cfg["model_c"]
                chosen_use_scaled = bool(cfg["use_scaled"])

        if name == chosen_model_name or holdout_c_pred_chosen is None:
            holdout_c_pred_chosen = c_pred - c_init_test

        bm = _compute_bilateral_metrics(c_true_test, w_true_test, c_pred, w_pred, tids, t_data)
        benchmark_results.append({
            "Model": name,
            "Train_Time_s": round(train_time, 3),
            "Epochs": epochs,
            **bm,
        })

    df_benchmark = pd.DataFrame(benchmark_results)

    # Compute genuine Permutation Feature Importance on holdout for XAI (Fig. 5)
    feat_imp_df = pd.DataFrame()
    if chosen_fitted_c is not None and len(X_test) >= 4:
        try:
            X_perm = X_test_scaled if chosen_use_scaled else X_test
            perm = permutation_importance(chosen_fitted_c, X_perm, y_c_test_resid, n_repeats=5, random_state=42, scoring="neg_mean_squared_error")
            n_f = min(len(FEATURE_NAMES), len(perm.importances_mean))
            feat_imp_df = pd.DataFrame({
                "Feature": FEATURE_NAMES[:n_f],
                "Importance_Mean": np.maximum(0.0, perm.importances_mean[:n_f]),
                "Importance_Std": perm.importances_std[:n_f],
            }).sort_values("Importance_Mean", ascending=False).reset_index(drop=True)
        except Exception:
            feat_imp_df = pd.DataFrame()

    # Run Spatio-Temporal Blocked Cross-Validation
    spatial_cv_df, val_summary = run_spatiotemporal_cv(
        df_samples=df_samples,
        morph_data_res=morph_data_res,
        chosen_model_name=chosen_model_name,
        min_width_m=w_floor,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
    )

    # Fit production models + CQR on 100% of available training matrix
    X_full = np.nan_to_num(np.array(list(df_samples["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    y_c_full = df_samples["y_c"].to_numpy(dtype=np.float64)
    y_w_full = df_samples[w_target_col].to_numpy(dtype=np.float64)
    sw_full = _compute_sample_weights(df_samples, sample_weight_mode)
    scaler_full = StandardScaler()
    X_full_scaled = scaler_full.fit_transform(X_full)

    is_kalman = chosen_model_name == "Kinematic Kalman Filter (KF)"
    is_ekf_hybrid = chosen_model_name == "EKF-Hybrid (KF + HistGBR)"
    if is_kalman:
        prod_model_c, prod_model_w, use_scaled = None, None, False
    else:
        target_key = chosen_model_name if (chosen_model_name in models and models[chosen_model_name]["type"] in ("sklearn", "ekf_hybrid")) else "Gradient Boosting (HistGBR)"
        use_scaled = bool(models[target_key].get("use_scaled", False))
        prod_model_c = models[target_key]["model_c"]
        prod_model_w = models[target_key]["model_w"]
        X_final = X_full_scaled if use_scaled else X_full
        _fit_with_optional_weight(prod_model_c, X_final, y_c_full, sw_full)
        _fit_with_optional_weight(prod_model_w, X_final, y_w_full, sw_full)

    cqr_state = _fit_cqr_calibrator(
        X_all=X_full,
        y_c_all=y_c_full,
        tids_all=df_samples["TransectID"].to_numpy(dtype=np.int64),
        dt_all=df_samples["dt"].to_numpy(dtype=np.float64),
        sorted_tids=morph_data_res["sorted_tids"],
        sample_weights=sw_full,
    )

    best_key = chosen_model_name if chosen_model_name in df_benchmark["Model"].values else "Gradient Boosting (HistGBR)"
    best_rmse_val = float(df_benchmark.loc[df_benchmark["Model"] == best_key, "Centerline_RMSE_m"].iloc[0])
    val_summary["temporal_holdout_rmse_c"] = best_rmse_val
    val_summary["cqr_empirical_coverage_95"] = cqr_state["coverage_95"]
    val_summary["cqr_empirical_coverage_68"] = cqr_state["coverage_68"]

    return {
        "benchmark_df": df_benchmark,
        "prod_model_c": prod_model_c,
        "prod_model_w": prod_model_w,
        "scaler": scaler_full,
        "use_scaled": use_scaled,
        "is_kalman": is_kalman,
        "is_ekf_hybrid": is_ekf_hybrid,
        "best_rmse_c": best_rmse_val,
        "w_floor": w_floor,
        "use_log_width": use_log_width,
        "train_scores": train_scores,
        "val_scores": val_scores,
        "cqr_state": cqr_state,
        "spatial_cv_df": spatial_cv_df,
        "validation_summary": val_summary,
        "holdout_y_true": [float(v) for v in y_c_test_resid],
        "holdout_y_pred": [float(v) for v in (holdout_c_pred_chosen if holdout_c_pred_chosen is not None else np.zeros_like(y_c_test_resid))],
        "holdout_tids": [int(t) for t in tids],
        "feature_importance_df": feat_imp_df,
    }


def _resolve_companion_layer(primary_out: str, companion_layer_name: str) -> str:
    container, _, driver = split_vector_target(primary_out)
    if driver in ("GPKG", "OpenFileGDB"):
        return os.path.join(container, companion_layer_name)
    parent = os.path.dirname(os.path.abspath(primary_out))
    ext = os.path.splitext(primary_out)[1] or ".gpkg"
    return os.path.join(parent, f"{companion_layer_name}{ext}")


def _assemble_anisotropic_corridor(
    t_data: Dict[int, Dict[str, Any]],
    sorted_tids: Sequence[int],
    c_future: np.ndarray,
    w_future: np.ndarray,
    hw_arr: np.ndarray,
    poly_geom: Polygon,
) -> Polygon:
    """Assembles an anisotropic per-transect hazard corridor along transect rays."""
    pts_lb_out, pts_rb_out = [], []
    for i, tid in enumerate(sorted_tids):
        t = t_data[tid]
        dc = float(c_future[i])
        dw = float(w_future[i])
        pad = max(1.0, float(hw_arr[i]))
        dl = dc + 0.5 * dw + pad
        dr = dc - 0.5 * dw - pad
        pts_lb_out.append((t["origin_x"] + dl * t["ux"], t["origin_y"] + dl * t["uy"]))
        pts_rb_out.append((t["origin_x"] + dr * t["ux"], t["origin_y"] + dr * t["uy"]))

    aniso = Polygon(pts_lb_out + pts_rb_out[::-1])
    if not aniso.is_valid:
        aniso = aniso.buffer(0)
    min_pad = max(1.0, float(np.min(hw_arr))) if len(hw_arr) > 0 else 1.0
    end_cap = poly_geom.buffer(min_pad)
    corr = unary_union([poly_geom, aniso, end_cap])
    if not corr.is_valid:
        corr = corr.buffer(0)
    return corr


def forecast_migration(
    transects: str,
    intersects: str,
    baseline: Optional[str] = None,
    date_field: str = "Date",
    forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
    model_family: str = "Gradient Boosting (HistGBR)",
    out_forecast_banklines: Optional[str] = None,
    out_forecast_centerlines: Optional[str] = None,
    out_forecast_polygons: Optional[str] = None,
    out_hazard_corridor: Optional[str] = None,
    out_metrics_table: Optional[str] = None,
    out_figures_dir: Optional[str] = None,
    *,
    strict_causal_features: bool = True,
    min_width_m: Optional[float] = None,
    min_width_ratio: float = 0.10,
    min_buffer_m: Optional[float] = None,
    min_buffer_ratio: float = 0.10,
    use_log_width: bool = True,
    sample_weight_mode: str = "inverse_dt_overlap",
    include_initial_zero_vel: bool = False,
    uncertainty_method: str = "cqr",
    spatial_cv_folds: int = 5,
    spatial_buffer_transects: int = 5,
    include_extended_models: bool = False,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
) -> ForecastResult:
    """
    Tool 5: Pure-Python River Channel Migration Forecaster.
    """
    if min_width_m is not None and float(min_width_m) < 0.0:
        raise ValueError(f"min_width_m must be >= 0.0, got {min_width_m}")
    if min_buffer_m is not None and float(min_buffer_m) < 0.0:
        raise ValueError(f"min_buffer_m must be >= 0.0, got {min_buffer_m}")

    u_method = str(uncertainty_method or "cqr").strip().lower()
    if u_method not in ("cqr", "ekf_hybrid", "empirical"):
        raise ValueError(f"uncertainty_method must be 'cqr', 'ekf_hybrid', or 'empirical', got {uncertainty_method!r}")
    logger.info(
        "Tool 3.1 forecast_migration starting: model=%r horizons=%r uncertainty=%s strict_causal=%s",
        model_family,
        forecast_horizons,
        u_method,
        strict_causal_features,
    )

    def _target_for(path: Optional[Union[str, os.PathLike]], default_layer: str) -> Optional[str]:
        if not path:
            return None
        p_str = os.fspath(path)
        container, explicit_layer, driver = split_vector_target(p_str)
        if explicit_layer is None and driver in ("GPKG", "OpenFileGDB", "SQLite"):
            return os.path.join(container, default_layer)
        return p_str

    out_forecast_banklines = _target_for(out_forecast_banklines, "Forecast_Banklines")
    out_forecast_centerlines = _target_for(out_forecast_centerlines, "Forecast_Centerlines")
    out_forecast_polygons = _target_for(out_forecast_polygons, "Forecast_River_Polygons")
    out_hazard_corridor = _target_for(out_hazard_corridor, "Forecast_Uncertainty_Corridors")
    out_metrics_table = os.fspath(out_metrics_table) if out_metrics_table else None
    out_figures_dir = os.fspath(out_figures_dir) if out_figures_dir else None

    if isinstance(forecast_horizons, str):
        horizons = [int(h.strip()) for h in forecast_horizons.replace(",", ";").split(";") if h.strip().isdigit()]
    else:
        horizons = [int(h) for h in forecast_horizons]
    horizons = sorted(set(horizons))

    t_vl = read_vector(transects, layer=transects_layer)
    crs = t_vl.crs

    morph_res = compute_morphometrics(
        transects=transects,
        intersects=intersects,
        baseline=baseline,
        date_field=date_field,
        out_transects=None,
        transects_layer=transects_layer,
        intersects_layer=intersects_layer,
        baseline_layer=baseline_layer,
    )
    records_df = morph_res["records_df"]
    sorted_tids = morph_res["sorted_tids"]
    n_transects = len(sorted_tids)
    years = morph_res["years"]
    recent_yr = years[-1]

    c_curr_arr = morph_res["c_curr_arr"]
    w_curr_arr = morph_res["w_curr_arr"]
    v_curr_arr = morph_res["v_curr"]

    w_floor = _resolve_min_width_m(min_width_m, min_width_ratio, w_curr_arr)
    floor_68, floor_95 = _resolve_min_buffer_floors(min_buffer_m, min_buffer_ratio, w_curr_arr)

    df_samples = build_training_matrix(
        morph_res,
        records_df,
        strict_causal_features=strict_causal_features,
        include_initial_zero_vel=include_initial_zero_vel,
    )
    fit_res = train_and_benchmark(
        df_samples,
        morph_res,
        chosen_model_name=model_family,
        min_width_m=w_floor,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
        include_extended_models=include_extended_models,
    )
    df_benchmark = fit_res["benchmark_df"]

    metrics_written: Optional[str] = None
    if out_metrics_table:
        if out_metrics_table.lower().endswith((".csv", ".json")):
            metrics_written = write_table(df_benchmark, out_metrics_table)
        else:
            metrics_written = write_table(df_benchmark, out_metrics_table, layer="Model_Comparative_Benchmark_Metrics")
    elif out_forecast_banklines:
        container, _, driver = split_vector_target(out_forecast_banklines)
        if driver in ("GPKG", "OpenFileGDB"):
            metrics_written = write_table(df_benchmark, container, layer="Model_Comparative_Benchmark_Metrics")

    # Persist Spatial-Temporal Blocked CV table alongside GPKG/GDB outputs
    spatial_cv_df = fit_res.get("spatial_cv_df", pd.DataFrame())
    if not spatial_cv_df.empty and (out_forecast_banklines or (out_metrics_table and not out_metrics_table.lower().endswith((".csv", ".json")))):
        cv_target = out_metrics_table if (out_metrics_table and not out_metrics_table.lower().endswith((".csv", ".json"))) else out_forecast_banklines
        if cv_target:
            c_path, _, c_drv = split_vector_target(cv_target)
            if c_drv in ("GPKG", "OpenFileGDB"):
                write_table(spatial_cv_df, c_path, layer="Spatial_Temporal_CV_Metrics")

    t_data = morph_res["transects_data"]
    prev_yr = years[-2] if len(years) > 1 else recent_yr

    def _safe_float(val: Any) -> float:
        if val is None:
            return 0.0
        try:
            fval = float(val)
        except (TypeError, ValueError):
            return 0.0
        return fval if math.isfinite(fval) else 0.0

    # At prediction time (t = recent_yr), use causal morphometrics computed strictly <= recent_yr
    causal_recent = _compute_causal_morph_features(morph_res, recent_yr) if strict_causal_features else {
        int(row["TransectID"]): [_safe_float(row.get(f)) for f in MORPH_FIELDS]
        for _, row in records_df.iterrows()
    }

    forecast_outputs: Dict[int, Dict[str, Any]] = {}
    horizon_rows: List[Dict[str, Any]] = []
    base_rmse = float(fit_res["best_rmse_c"])
    dt_ref = max(1.0, float(recent_yr - prev_yr)) if len(years) > 1 else 4.0
    cqr_state = fit_res["cqr_state"]

    for fut_yr in horizons:
        dt_fut = float(fut_yr - recent_yr)
        if dt_fut <= 0:
            continue

        X_pred = []
        for i, tid in enumerate(sorted_tids):
            c1 = _safe_float(c_curr_arr[i])
            w1 = max(w_floor, _safe_float(w_curr_arr[i]))
            vc = _safe_float(v_curr_arr[i])
            w_prev_raw = _safe_float(morph_res["p_width"][prev_yr].iloc[i])
            vw = (w1 - w_prev_raw) / max(1.0 / 365.25, float(recent_yr - prev_yr)) if (recent_yr != prev_yr and w_prev_raw > 0.0) else 0.0
            i_up1, i_dn1 = max(0, i - 1), min(n_transects - 1, i + 1)
            c_up1, c_dn1 = _safe_float(c_curr_arr[i_up1]), _safe_float(c_curr_arr[i_dn1])
            c_curv = c1 - (c_up1 + c_dn1) / 2.0
            w_up1, w_dn1 = max(w_floor, _safe_float(w_curr_arr[i_up1])), max(w_floor, _safe_float(w_curr_arr[i_dn1]))
            has_pv = 1.0 if len(years) >= 2 else 0.0
            feat = [c1, w1, vc, vw, dt_fut, c_up1, c_dn1, c_curv, w_up1, w_dn1] + causal_recent.get(tid, [0.0] * len(MORPH_FIELDS)) + [has_pv]
            X_pred.append([float(v) if math.isfinite(float(v)) else 0.0 for v in feat])

        X_arr = np.array(X_pred, dtype=np.float64)

        # Compute KF forecasts & P_fore stds (used for KF, EKF-Hybrid, and ekf_hybrid uncertainty)
        kf_c_arr = np.zeros(n_transects, dtype=np.float64)
        kf_w_arr = np.zeros(n_transects, dtype=np.float64)
        kf_std_arr = np.zeros(n_transects, dtype=np.float64)
        if fit_res["is_kalman"] or fit_res.get("is_ekf_hybrid") or u_method == "ekf_hybrid":
            kf_c = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            for i, tid in enumerate(sorted_tids):
                r_seq_all = _get_uncy_series(morph_res, int(tid), years)
                raw_c = [float(morph_res["p_center"].loc[tid, yr]) for yr in years]
                raw_w = [float(morph_res["p_width"].loc[tid, yr]) for yr in years]
                valid_kf = [
                    (yr, mc, mw, rv)
                    for yr, mc, mw, rv in zip(years, raw_c, raw_w, r_seq_all)
                    if math.isfinite(mc) and math.isfinite(mw)
                ]
                if valid_kf:
                    ky, kc_seq, kw_seq, kr_seq = zip(*valid_kf)
                    cp, _, c_std = kf_c.filter_and_forecast(list(ky), list(kc_seq), dt_fut, r_vars=list(kr_seq))
                    wp, _, _ = kf_w.filter_and_forecast(list(ky), list(kw_seq), dt_fut, r_vars=list(kr_seq))
                else:
                    cp = _safe_float(c_curr_arr[i])
                    wp = _safe_float(w_curr_arr[i])
                    c_std = max(1.0, base_rmse)
                kf_c_arr[i] = cp
                kf_w_arr[i] = max(w_floor, wp)
                kf_std_arr[i] = c_std

        if fit_res["is_kalman"]:
            c_future, w_future = kf_c_arr, kf_w_arr
        else:
            X_eval = fit_res["scaler"].transform(X_arr) if fit_res["use_scaled"] else X_arr
            c_ml = c_curr_arr + fit_res["prod_model_c"].predict(X_eval)
            w_ml = _reconstruct_width(w_curr_arr, fit_res["prod_model_w"].predict(X_eval), w_floor, use_log_width)
            if fit_res.get("is_ekf_hybrid"):
                c_future = 0.5 * (kf_c_arr + c_ml)
                w_future = np.maximum(w_floor, 0.5 * (kf_w_arr + w_ml))
            else:
                c_future, w_future = c_ml, w_ml

        pts_c, pts_lb, pts_rb = [], [], []
        for i, tid in enumerate(sorted_tids):
            t = t_data[tid]
            dc, dw = float(c_future[i]), float(w_future[i])
            pts_c.append((t["origin_x"] + dc * t["ux"], t["origin_y"] + dc * t["uy"]))
            dl = dc + 0.5 * dw
            dr = dc - 0.5 * dw
            pts_lb.append((t["origin_x"] + dl * t["ux"], t["origin_y"] + dl * t["uy"]))
            pts_rb.append((t["origin_x"] + dr * t["ux"], t["origin_y"] + dr * t["uy"]))

        shift = np.abs(c_future - c_curr_arr)

        # Unclipped physical uncertainty scaling (NO 1.30 freeze at >= 13.2 yr!)
        diffusive_rmse = max(1.0, base_rmse) * math.sqrt(max(0.25, dt_fut / dt_ref))
        if u_method == "cqr":
            _, h68_arr, h95_arr = _predict_cqr_halfwidths(cqr_state, X_arr, dt_fut, floor_68, floor_95)
            rmse_h = float(np.sqrt(np.mean(h68_arr ** 2)))
            buf_68 = float(np.mean(h68_arr))
            buf_dist = float(np.mean(h95_arr))
        elif u_method == "ekf_hybrid":
            # Propagate state-space KF covariance P_fore calibrated against holdout RMSE
            kf_scale = max(0.5, base_rmse / max(1.0, float(np.mean(kf_std_arr)))) if base_rmse > 0 else 1.0
            h68_arr = np.maximum(floor_68, kf_std_arr * min(2.0, kf_scale))
            h95_arr = np.maximum(floor_95, 1.96 * h68_arr)
            rmse_h = float(np.sqrt(np.mean(h68_arr ** 2)))
            buf_68 = float(np.mean(h68_arr))
            buf_dist = float(np.mean(h95_arr))
        else:
            rmse_h = diffusive_rmse
            buf_68 = max(floor_68, 1.0 * rmse_h)
            buf_dist = max(floor_95, 1.96 * rmse_h)
            h68_arr = np.full(n_transects, buf_68, dtype=np.float64)
            h95_arr = np.full(n_transects, buf_dist, dtype=np.float64)

        poly_geom = Polygon(pts_lb + pts_rb[::-1])
        if not poly_geom.is_valid:
            poly_geom = poly_geom.buffer(0)
        corr_geom = _assemble_anisotropic_corridor(t_data, sorted_tids, c_future, w_future, h95_arr, poly_geom)

        forecast_outputs[fut_yr] = {
            "dt": dt_fut,
            "c_future": c_future,
            "w_future": w_future,
            "pts_c": pts_c,
            "pts_lb": pts_lb,
            "pts_rb": pts_rb,
            "poly_geom": poly_geom,
            "corr_geom": corr_geom,
            "rmse_h": rmse_h,
            "buf_68": buf_68,
            "buf_dist": buf_dist,
            "h68_arr": h68_arr,
            "h95_arr": h95_arr,
        }
        horizon_rows.append({
            "Year": int(fut_yr),
            "Horizon_dt": float(dt_fut),
            "Mean_Width_m": round(float(np.mean(w_future)), 2),
            "Std_Width_m": round(float(np.std(w_future)), 2),
            "Mean_Shift_m": round(float(np.mean(shift)), 2),
            "Max_Shift_m": round(float(np.max(shift)), 2),
            "Chan_Area_sqkm": round(float(poly_geom.area) / 1e6, 2),
            "RMSE_m": round(rmse_h, 1),
            "Buf_68_m": round(buf_68, 1),
            "Buf_95_m": round(buf_dist, 1),
            "Corr_Area_sqkm": round(float(corr_geom.area) / 1e6, 2),
            "Uncertainty_Method": u_method.upper(),
        })

    bank_written = center_written = poly_written = haz_written = risk_written = None

    if out_forecast_banklines and forecast_outputs:
        b_geoms, b_recs = [], []
        for fut_yr, d in forecast_outputs.items():
            gl = LineString(d["pts_lb"])
            gr = LineString(d["pts_rb"])
            b_geoms.extend([gl, gr])
            b_recs.extend([
                {"Year": int(fut_yr), "Bank_Side": "Left", "Length_m": float(gl.length)},
                {"Year": int(fut_yr), "Bank_Side": "Right", "Length_m": float(gr.length)},
            ])
        bank_written = write_vector(out_forecast_banklines, b_geoms, b_recs, crs=crs)

    if out_forecast_centerlines and forecast_outputs:
        c_geoms = [LineString(d["pts_c"]) for d in forecast_outputs.values()]
        c_recs = [{"Year": int(yr), "Length_m": float(g.length)} for yr, g in zip(forecast_outputs.keys(), c_geoms)]
        center_written = write_vector(out_forecast_centerlines, c_geoms, c_recs, crs=crs)

    if out_forecast_polygons and forecast_outputs:
        p_geoms = [d["poly_geom"] for d in forecast_outputs.values()]
        p_recs = [{"Year": int(yr), "Area_sqkm": round(float(g.area) / 1e6, 2)} for yr, g in zip(forecast_outputs.keys(), p_geoms)]
        poly_written = write_vector(out_forecast_polygons, p_geoms, p_recs, crs=crs)

    if out_hazard_corridor and forecast_outputs:
        h_geoms, h_recs = [], []
        all_bufs = []
        for fut_yr, d in forecast_outputs.items():
            cg = d["corr_geom"]
            all_bufs.append(cg)
            h_geoms.append(cg)
            h_recs.append({
                "Year": int(fut_yr),
                "Horizon_dt": float(d["dt"]),
                "RMSE_m": round(float(d["rmse_h"]), 1),
                "Buffer_m": round(float(d["buf_dist"]), 1),
                "Area_sqkm": round(float(cg.area) / 1e6, 2),
                "Hazard_Zone": f"95% Confidence Interval Hazard Corridor ({fut_yr})",
            })
        if all_bufs:
            master_env = unary_union(all_bufs)
            h_geoms.append(master_env)
            max_yr_env = max(forecast_outputs.keys())
            max_rmse_env = max(float(d["rmse_h"]) for d in forecast_outputs.values())
            max_buf_env = max(float(d["buf_dist"]) for d in forecast_outputs.values())
            h_recs.append({
                "Year": int(max_yr_env),
                "Horizon_dt": float(max_yr_env - recent_yr),
                "RMSE_m": round(max_rmse_env, 1),
                "Buffer_m": round(max_buf_env, 1),
                "Area_sqkm": round(float(master_env.area) / 1e6, 2),
                "Hazard_Zone": f"Cumulative Maximum Setback Envelope ({min(forecast_outputs.keys())}-{max_yr_env})",
            })
        haz_written = write_vector(out_hazard_corridor, h_geoms, h_recs, crs=crs)

        max_yr = max(forecast_outputs.keys())
        d_max = forecast_outputs[max_yr]
        poly_max = d_max["poly_geom"]
        tier1 = poly_max
        tier2 = _assemble_anisotropic_corridor(t_data, sorted_tids, d_max["c_future"], d_max["w_future"], d_max["h68_arr"], poly_max)
        tier3 = d_max["corr_geom"]
        buf_68 = float(d_max["buf_68"])
        buf_95 = float(d_max["buf_dist"])
        risk_target = _resolve_companion_layer(out_hazard_corridor, f"MultiTier_Risk_Zoning_{max_yr}")
        risk_written = write_vector(
            risk_target,
            [tier1, tier2, tier3],
            [
                {"Tier_Level": 1, "Tier_Name": "Tier 1: Active Predicted Channel", "Buffer_m": 0.0, "Area_sqkm": round(tier1.area / 1e6, 2), "Description": f"Projected active wetted channel boundary for {max_yr}."},
                {"Tier_Level": 2, "Tier_Name": "Tier 2: 1-Sigma Moderate Hazard (68% CI)", "Buffer_m": round(buf_68, 1), "Area_sqkm": round(tier2.area / 1e6, 2), "Description": f"High probability of bank failure and lateral erosion by {max_yr}."},
                {"Tier_Level": 3, "Tier_Name": "Tier 3: 2-Sigma Regulatory Setback (95% CI)", "Buffer_m": round(buf_95, 1), "Area_sqkm": round(tier3.area / 1e6, 2), "Description": f"Statutory setback corridor where permanent construction should be restricted by {max_yr}."},
            ],
            crs=crs,
        )

    result = ForecastResult(
        benchmark_df=df_benchmark,
        horizon_summary_df=pd.DataFrame(horizon_rows),
        horizons=horizons,
        model_family=model_family,
        best_rmse_c=base_rmse,
        out_forecast_banklines=bank_written,
        out_forecast_centerlines=center_written,
        out_forecast_polygons=poly_written,
        out_hazard_corridor=haz_written,
        out_risk_zoning=risk_written,
        out_metrics_table=metrics_written,
        figures={},
        forecast_outputs=forecast_outputs,
        train_scores=list(fit_res.get("train_scores") or []),
        val_scores=list(fit_res.get("val_scores") or []),
        spatial_cv_df=spatial_cv_df,
        validation_summary=fit_res.get("validation_summary", {}),
        uncertainty_method=u_method,
        min_width_used_m=round(w_floor, 3),
        holdout_y_true=list(fit_res.get("holdout_y_true") or []),
        holdout_y_pred=list(fit_res.get("holdout_y_pred") or []),
        holdout_tids=list(fit_res.get("holdout_tids") or []),
        feature_importance_df=fit_res.get("feature_importance_df", pd.DataFrame()),
    )

    if out_figures_dir:
        from river_analysis.reporting import generate_insight_plots

        result.figures = generate_insight_plots(
            out_figures_dir=out_figures_dir,
            benchmark_df=df_benchmark,
            forecast_result=result,
            transects_df=records_df,
            train_scores=result.train_scores or None,
            val_scores=result.val_scores or None,
        )

    logger.info(
        "Tool 3.1 forecast_migration complete: best_rmse_c=%.3f m, horizons=%s -> %s",
        base_rmse,
        horizons,
        bank_written,
    )
    return result
