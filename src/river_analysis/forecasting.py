# -*- coding: utf-8 -*-
"""
river_analysis.forecasting
==========================

Tool 5: Pure-Python (ZERO ArcPy) River Channel Migration Forecasting &
Comparative Benchmarking Engine.
Implements the 6-model hindcast benchmark (`Persistence`, `Ridge`, `RandomForest`,
`HistGBR`, `KinematicKalmanFilter`, `MLP`), coupled Centerline + Width multi-horizon
projections with zero bankline inversions, 95% CI hazard corridors, and 3-tier
planning risk zoning.
"""

from __future__ import annotations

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

MORPH_FIELDS: List[str] = [
    "Curv_Center_1_m", "Radius_Rc_m", "Hickin_Rc_W", "Curv_LB_1_m", "Curv_RB_1_m",
    "Curv_Lag_Up1", "Curv_Lag_Up2", "Curv_Lag_Up3", "Curv_Lag_Up4", "Curv_Lag_Up5",
    "Curv_Grad", "Sinuosity_Local", "Deflect_Angle_deg", "Bend_Rel_Pos",
    "Norm_Width", "Asymmetry_Ratio", "Neck_Dist_m", "Neck_Width_Ratio",
    "Disp_Volatility", "Historical_LRR_R2", "Spatial_Var_Disp",
]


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

    def __init__(self, q_var: float = 4.0, r_var: float = 400.0):
        self.q_var = float(q_var)
        self.r_var = float(r_var)

    def filter_and_forecast(
        self, times: Sequence[float], measurements: Sequence[float], forecast_dt: float
    ) -> Tuple[float, float, float]:
        n = len(times)
        if n < 2:
            return float(measurements[-1]), 0.0, 100.0

        dt0 = max(float(times[1] - times[0]), 0.5)
        v0 = (float(measurements[1]) - float(measurements[0])) / dt0
        x = np.array([float(measurements[1]), v0], dtype=np.float64)
        vel_var0 = max(50.0, 2.0 * self.r_var / (dt0 * dt0))
        P = np.diag([self.r_var, vel_var0])

        # Start assimilation at index 2 so measurements[1] is never double-counted.
        for k in range(2, n):
            dt = float(times[k] - times[k - 1])
            F = np.array([[1.0, dt], [0.0, 1.0]], dtype=np.float64)
            Q = self.q_var * np.array([[dt ** 3 / 3.0, dt ** 2 / 2.0], [dt ** 2 / 2.0, dt]], dtype=np.float64)
            x_pred = F @ x
            P_pred = F @ P @ F.T + Q

            z = float(measurements[k])
            H = np.array([[1.0, 0.0]], dtype=np.float64)
            y = z - (H @ x_pred)[0]
            S = float((H @ P_pred @ H.T)[0, 0] + self.r_var)
            K = (P_pred @ H.T) / S
            x = x_pred + (K * y).flatten()
            P = (np.eye(2) - K @ H) @ P_pred

        F_fore = np.array([[1.0, forecast_dt], [0.0, 1.0]], dtype=np.float64)
        Q_fore = self.q_var * np.array(
            [[forecast_dt ** 3 / 3.0, forecast_dt ** 2 / 2.0], [forecast_dt ** 2 / 2.0, forecast_dt]],
            dtype=np.float64,
        )
        x_fore = F_fore @ x
        P_fore = F_fore @ P @ F_fore.T + Q_fore
        return float(x_fore[0]), float(x_fore[1]), math.sqrt(max(float(P_fore[0, 0]), 1.0))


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
    dt_r = max(1.0, float(yr_last - yr_prev))

    c_arr = p_c[yr_last].to_numpy(dtype=np.float64)
    w_arr = p_w[yr_last].to_numpy(dtype=np.float64)
    l_arr = p_l[yr_last].to_numpy(dtype=np.float64)
    r_arr = p_r[yr_last].to_numpy(dtype=np.float64)
    v_arr = (c_arr - p_c[yr_prev].to_numpy(dtype=np.float64)) / dt_r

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
    hickin = np.array([min(50.0, rc[i] / max(10.0, w_arr[i])) for i in range(n_t)])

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
    dl = l_arr - p_l[yr_prev].to_numpy(dtype=np.float64)
    dr = r_arr - p_r[yr_prev].to_numpy(dtype=np.float64)
    asym = np.clip((dl + dr) / (np.abs(dl) + np.abs(dr) + 1e-3), -1.0, 1.0)

    neck_d = np.full(n_t, 10000.0)
    neck_r = np.full(n_t, 50.0)
    pts = np.column_stack([cx, cy])
    for i in range(n_t):
        val_idx = [j for j in range(n_t) if abs(i - j) > 15]
        if val_idx:
            md = float(np.min(np.hypot(*(pts[val_idx] - pts[i]).T)))
            neck_d[i] = md
            neck_r[i] = min(50.0, md / max(w_arr[i], 10.0))

    vol = np.zeros(n_t)
    r2_lin = np.ones(n_t)
    yr_vals = np.array(years_sub, dtype=np.float64)
    for i in range(n_t):
        cs = p_c.iloc[i].to_numpy(dtype=np.float64)
        deltas = np.diff(cs)
        vol[i] = float(np.std(deltas)) if len(deltas) > 0 else 0.0
        if len(yr_vals) >= 2 and np.ptp(yr_vals) > 0:
            sl, ic = np.polyfit(yr_vals, cs, 1)
            yp = sl * yr_vals + ic
            ssr = float(np.sum((cs - yp) ** 2))
            sst = float(np.sum((cs - np.mean(cs)) ** 2))
            r2_lin[i] = max(0.0, 1.0 - ssr / sst) if sst > 0 else 1.0

    sp_var = np.array([float(np.var(v_arr[max(0, i - k_win) : min(n_t, i + k_win + 1)])) for i in range(n_t)])

    out: Dict[int, List[float]] = {}
    for i, tid in enumerate(sorted_tids):
        out[tid] = [
            float(curv_c[i]), float(rc[i]), float(hickin[i]), float(curv_l[i]), float(curv_r[i]),
            float(lags[0][i]), float(lags[1][i]), float(lags[2][i]), float(lags[3][i]), float(lags[4][i]),
            float(curv_grad[i]), float(sinuosity[i]), float(deflect[i]), float(bend_rel[i]),
            float(norm_w[i]), float(asym[i]), float(neck_d[i]), float(neck_r[i]),
            float(vol[i]), float(r2_lin[i]), float(sp_var[i]),
        ]
    return out


def build_training_matrix(
    morph_res: Dict[str, Any],
    records_df: pd.DataFrame,
    strict_causal_features: bool = False,
) -> pd.DataFrame:
    """Assembles multi-interval training matrix across historical epoch pairs `(t1 -> t2)`."""
    p_center = morph_res["p_center"]
    p_width = morph_res["p_width"]
    years = morph_res["years"]
    sorted_tids = list(p_center.index)
    n_transects = len(sorted_tids)

    static_morph: Dict[int, List[float]] = {}
    if not strict_causal_features:
        for _, row in records_df.iterrows():
            tid = int(row["TransectID"])
            static_morph[tid] = [float(row.get(f, 0.0) or 0.0) for f in MORPH_FIELDS]

    causal_cache: Dict[int, Dict[int, List[float]]] = {}
    records: List[Dict[str, Any]] = []

    for idx1 in range(len(years)):
        t1 = years[idx1]
        if strict_causal_features and t1 not in causal_cache:
            causal_cache[t1] = _compute_causal_morph_features(morph_res, t1)
        morph_t1 = causal_cache[t1] if strict_causal_features else static_morph

        for idx2 in range(idx1 + 1, len(years)):
            t2 = years[idx2]
            dt = float(t2 - t1)
            for i, tid in enumerate(sorted_tids):
                c1 = float(p_center.loc[tid, t1])
                w1 = float(p_width.loc[tid, t1])
                if idx1 > 0:
                    t_prior = years[idx1 - 1]
                    dt_p = float(t1 - t_prior)
                    vc = (c1 - float(p_center.loc[tid, t_prior])) / dt_p
                    vw = (w1 - float(p_width.loc[tid, t_prior])) / dt_p
                else:
                    vc, vw = 0.0, 0.0

                i_up1 = max(0, i - 1)
                i_dn1 = min(n_transects - 1, i + 1)
                c_up1 = float(p_center.iloc[i_up1][t1])
                c_dn1 = float(p_center.iloc[i_dn1][t1])
                c_curv = c1 - (c_up1 + c_dn1) / 2.0
                w_up1 = float(p_width.iloc[i_up1][t1])
                w_dn1 = float(p_width.iloc[i_dn1][t1])
                m_feats = morph_t1.get(tid, [0.0] * len(MORPH_FIELDS))

                c2 = float(p_center.loc[tid, t2])
                w2 = float(p_width.loc[tid, t2])
                feature_vec = [c1, w1, vc, vw, dt, c_up1, c_dn1, c_curv, w_up1, w_dn1] + m_feats
                records.append({
                    "TransectID": tid,
                    "t1": t1,
                    "t2": t2,
                    "dt": dt,
                    "X": feature_vec,
                    "y_c": c2 - c1,
                    "y_w": w2 - w1,
                    "c1": c1,
                    "c2": c2,
                    "w1": w1,
                    "w2": w2,
                })

    return pd.DataFrame(records)


def train_and_benchmark(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    chosen_model_name: str = "Gradient Boosting (HistGBR)",
    *,
    min_width_m: float = 100.0,
) -> Dict[str, Any]:
    """Executes the 6-model comparative hindcast benchmark and fits production model."""
    w_floor = float(min_width_m)
    if w_floor < 0.0:
        raise ValueError(f"min_width_m must be >= 0.0, got {min_width_m}")
    try:
        from sklearn.compose import TransformedTargetRegressor
        from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
        from sklearn.linear_model import Ridge
        from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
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

    X_train = np.array(list(df_train["X"]), dtype=np.float64)
    y_c_train = df_train["y_c"].to_numpy(dtype=np.float64)
    y_w_train = df_train["y_w"].to_numpy(dtype=np.float64)

    X_test = np.array(list(df_test["X"]), dtype=np.float64)
    c_true_test = df_test["c2"].to_numpy(dtype=np.float64)
    w_true_test = df_test["w2"].to_numpy(dtype=np.float64)
    c_init_test = df_test["c1"].to_numpy(dtype=np.float64)
    w_init_test = df_test["w1"].to_numpy(dtype=np.float64)
    dt_test = df_test["dt"].to_numpy(dtype=np.float64)

    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)

    min_leaf = min(50, max(5, len(X_train) // 4))
    models: Dict[str, Dict[str, Any]] = {
        "Persistence (Velocity Extrapolation)": {
            "type": "baseline",
            "predict": lambda X, c_init, dt: (c_init + X[:, 2] * dt, np.maximum(w_floor, X[:, 1] + X[:, 3] * dt)),
        },
        "Ridge Regression": {
            "type": "sklearn",
            "model_c": Ridge(alpha=10.0),
            "model_w": Ridge(alpha=10.0),
            "use_scaled": True,
        },
        "Random Forest": {
            "type": "sklearn",
            "model_c": RandomForestRegressor(n_estimators=100, max_depth=8, random_state=42, n_jobs=-1),
            "model_w": RandomForestRegressor(n_estimators=100, max_depth=8, random_state=42, n_jobs=-1),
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
                    max_iter=250,
                    early_stopping=len(X_train) >= 20,
                    random_state=42,
                ),
                transformer=StandardScaler(),
            ),
            "model_w": TransformedTargetRegressor(
                regressor=MLPRegressor(
                    hidden_layer_sizes=(64, 32),
                    max_iter=250,
                    early_stopping=len(X_train) >= 20,
                    random_state=42,
                ),
                transformer=StandardScaler(),
            ),
            "use_scaled": True,
        },
    }

    benchmark_results: List[Dict[str, Any]] = []
    tids = df_test["TransectID"].to_numpy()
    t_data = morph_data_res["transects_data"]
    y_c_test_resid = c_true_test - c_init_test
    train_scores: List[float] = []
    val_scores: List[float] = []

    for name, cfg in models.items():
        t0 = time.time()
        if cfg["type"] == "baseline":
            c_pred, w_pred = cfg["predict"](X_test, c_init_test, dt_test)
            train_time = 0.001
            epochs = 1
        elif cfg["type"] == "kalman":
            kf_c = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            hist_years = [yr for yr in sorted_years if yr <= t_test_start] or sorted_years[:1]
            c_pred = np.zeros(len(tids), dtype=np.float64)
            w_pred = np.zeros(len(tids), dtype=np.float64)
            for j, tid in enumerate(tids):
                meas_c = [float(morph_data_res["p_center"].loc[tid, yr]) for yr in hist_years]
                meas_w = [float(morph_data_res["p_width"].loc[tid, yr]) for yr in hist_years]
                cp, _, _ = kf_c.filter_and_forecast(hist_years, meas_c, float(dt_test[j]))
                wp, _, _ = kf_w.filter_and_forecast(hist_years, meas_w, float(dt_test[j]))
                c_pred[j] = cp
                w_pred[j] = max(w_floor, wp)
            train_time = time.time() - t0
            epochs = 1
        else:
            X_tr = X_train_scaled if cfg["use_scaled"] else X_train
            X_te = X_test_scaled if cfg["use_scaled"] else X_test
            cfg["model_c"].fit(X_tr, y_c_train)
            cfg["model_w"].fit(X_tr, y_w_train)
            train_time = time.time() - t0
            c_pred = c_init_test + cfg["model_c"].predict(X_te)
            w_pred = np.maximum(w_floor, w_init_test + cfg["model_w"].predict(X_te))
            reg_c = getattr(cfg["model_c"], "regressor_", cfg["model_c"])
            epochs = int(getattr(reg_c, "n_iter_", 1) or 1)
            if hasattr(reg_c, "staged_predict") and (name == chosen_model_name or not train_scores):
                train_scores = [float(np.mean((y_c_train - p) ** 2)) for p in reg_c.staged_predict(X_tr)]
                val_scores = [float(np.mean((y_c_test_resid - p) ** 2)) for p in reg_c.staged_predict(X_te)]

        rmse_c = math.sqrt(mean_squared_error(c_true_test, c_pred))
        mae_c = float(mean_absolute_error(c_true_test, c_pred))
        r2_c = float(r2_score(c_true_test, c_pred)) if len(c_true_test) > 1 else 0.0
        rmse_w = math.sqrt(mean_squared_error(w_true_test, w_pred))
        mae_w = float(mean_absolute_error(w_true_test, w_pred))
        r2_w = float(r2_score(w_true_test, w_pred)) if len(w_true_test) > 1 else 0.0

        pts_true_l = np.zeros((len(tids), 2), dtype=np.float64)
        pts_pred_l = np.zeros((len(tids), 2), dtype=np.float64)
        for j, tid in enumerate(tids):
            t = t_data[int(tid)]
            dl_t = c_true_test[j] + 0.5 * w_true_test[j]
            dl_p = c_pred[j] + 0.5 * w_pred[j]
            pts_true_l[j] = [t["origin_x"] + dl_t * t["ux"], t["origin_y"] + dl_t * t["uy"]]
            pts_pred_l[j] = [t["origin_x"] + dl_p * t["ux"], t["origin_y"] + dl_p * t["uy"]]

        hausdorff_l = max(
            float(directed_hausdorff(pts_pred_l, pts_true_l)[0]),
            float(directed_hausdorff(pts_true_l, pts_pred_l)[0]),
        )
        mean_bank_err = float(np.mean(np.hypot(pts_pred_l[:, 0] - pts_true_l[:, 0], pts_pred_l[:, 1] - pts_true_l[:, 1])))

        benchmark_results.append({
            "Model": name,
            "Train_Time_s": round(train_time, 3),
            "Epochs": epochs,
            "Centerline_RMSE_m": round(rmse_c, 2),
            "Centerline_MAE_m": round(mae_c, 2),
            "Centerline_R2": round(r2_c, 4),
            "Width_RMSE_m": round(rmse_w, 2),
            "Width_MAE_m": round(mae_w, 2),
            "Width_R2": round(r2_w, 4),
            "Bankline_Mean_Error_m": round(mean_bank_err, 2),
            "Hausdorff_Distance_m": round(hausdorff_l, 2),
        })

    df_benchmark = pd.DataFrame(benchmark_results)

    X_full = np.array(list(df_samples["X"]), dtype=np.float64)
    y_c_full = df_samples["y_c"].to_numpy(dtype=np.float64)
    y_w_full = df_samples["y_w"].to_numpy(dtype=np.float64)
    scaler_full = StandardScaler()
    X_full_scaled = scaler_full.fit_transform(X_full)

    is_kalman = chosen_model_name == "Kinematic Kalman Filter (KF)"
    if is_kalman:
        prod_model_c, prod_model_w, use_scaled = None, None, False
    else:
        target_key = chosen_model_name if (chosen_model_name in models and models[chosen_model_name]["type"] == "sklearn") else "Gradient Boosting (HistGBR)"
        use_scaled = bool(models[target_key]["use_scaled"])
        prod_model_c = models[target_key]["model_c"]
        prod_model_w = models[target_key]["model_w"]
        X_final = X_full_scaled if use_scaled else X_full
        prod_model_c.fit(X_final, y_c_full)
        prod_model_w.fit(X_final, y_w_full)

    best_key = chosen_model_name if chosen_model_name in df_benchmark["Model"].values else "Gradient Boosting (HistGBR)"
    best_rmse_val = float(df_benchmark.loc[df_benchmark["Model"] == best_key, "Centerline_RMSE_m"].iloc[0])

    return {
        "benchmark_df": df_benchmark,
        "prod_model_c": prod_model_c,
        "prod_model_w": prod_model_w,
        "scaler": scaler_full,
        "use_scaled": use_scaled,
        "is_kalman": is_kalman,
        "best_rmse_c": best_rmse_val,
        "train_scores": train_scores,
        "val_scores": val_scores,
    }


def _resolve_companion_layer(primary_out: str, companion_layer_name: str) -> str:
    container, _, driver = split_vector_target(primary_out)
    if driver in ("GPKG", "OpenFileGDB"):
        return os.path.join(container, companion_layer_name)
    parent = os.path.dirname(os.path.abspath(primary_out))
    ext = os.path.splitext(primary_out)[1] or ".gpkg"
    return os.path.join(parent, f"{companion_layer_name}{ext}")


def forecast_migration(
    transects: str,
    intersects: str,
    baseline: Optional[str] = None,
    date_field: str = "DSAS_date",
    forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
    model_family: str = "Gradient Boosting (HistGBR)",
    out_forecast_banklines: Optional[str] = None,
    out_forecast_centerlines: Optional[str] = None,
    out_forecast_polygons: Optional[str] = None,
    out_hazard_corridor: Optional[str] = None,
    out_metrics_table: Optional[str] = None,
    out_figures_dir: Optional[str] = None,
    *,
    strict_causal_features: bool = False,
    min_width_m: float = 100.0,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
) -> ForecastResult:
    """
    Tool 5: Pure-Python River Channel Migration Forecaster.
    """
    w_floor = float(min_width_m)
    if w_floor < 0.0:
        raise ValueError(f"min_width_m must be >= 0.0, got {min_width_m}")
    def _target_for(path: Optional[Union[str, os.PathLike]], default_layer: str) -> Optional[str]:
        if not path:
            return None
        p_str = os.fspath(path)
        container, explicit_layer, driver = split_vector_target(p_str)
        if explicit_layer is None and driver in ("GPKG", "OpenFileGDB"):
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

    # Ensure morphometrics are populated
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

    df_samples = build_training_matrix(morph_res, records_df, strict_causal_features=strict_causal_features)
    fit_res = train_and_benchmark(df_samples, morph_res, chosen_model_name=model_family, min_width_m=w_floor)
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

    t_data = morph_res["transects_data"]
    c_curr_arr = morph_res["c_curr_arr"]
    w_curr_arr = morph_res["w_curr_arr"]
    v_curr_arr = morph_res["v_curr"]
    prev_yr = years[-2] if len(years) > 1 else recent_yr

    def _safe_float(val: Any) -> float:
        if val is None:
            return 0.0
        fval = float(val)
        return fval if math.isfinite(fval) else 0.0

    static_morph = {
        int(row["TransectID"]): [_safe_float(row.get(f)) for f in MORPH_FIELDS]
        for _, row in records_df.iterrows()
    }

    forecast_outputs: Dict[int, Dict[str, Any]] = {}
    horizon_rows: List[Dict[str, Any]] = []
    base_rmse = float(fit_res["best_rmse_c"])

    for fut_yr in horizons:
        dt_fut = float(fut_yr - recent_yr)
        if dt_fut <= 0:
            continue

        X_pred = []
        for i, tid in enumerate(sorted_tids):
            c1, w1, vc = float(c_curr_arr[i]), float(w_curr_arr[i]), float(v_curr_arr[i])
            vw = (w1 - float(morph_res["p_width"][prev_yr].iloc[i])) / max(1.0, float(recent_yr - prev_yr))
            i_up1, i_dn1 = max(0, i - 1), min(n_transects - 1, i + 1)
            c_up1, c_dn1 = float(c_curr_arr[i_up1]), float(c_curr_arr[i_dn1])
            c_curv = c1 - (c_up1 + c_dn1) / 2.0
            w_up1, w_dn1 = float(w_curr_arr[i_up1]), float(w_curr_arr[i_dn1])
            X_pred.append([c1, w1, vc, vw, dt_fut, c_up1, c_dn1, c_curv, w_up1, w_dn1] + static_morph.get(tid, [0.0] * len(MORPH_FIELDS)))

        if fit_res["is_kalman"]:
            kf_c, kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0), KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            c_future = np.zeros(n_transects, dtype=np.float64)
            w_future = np.zeros(n_transects, dtype=np.float64)
            for i, tid in enumerate(sorted_tids):
                cp, _, _ = kf_c.filter_and_forecast(years, [float(morph_res["p_center"].loc[tid, yr]) for yr in years], dt_fut)
                wp, _, _ = kf_w.filter_and_forecast(years, [float(morph_res["p_width"].loc[tid, yr]) for yr in years], dt_fut)
                c_future[i] = cp
                w_future[i] = max(w_floor, wp)
        else:
            X_arr = np.array(X_pred, dtype=np.float64)
            X_eval = fit_res["scaler"].transform(X_arr) if fit_res["use_scaled"] else X_arr
            c_future = c_curr_arr + fit_res["prod_model_c"].predict(X_eval)
            w_future = np.maximum(w_floor, w_curr_arr + fit_res["prod_model_w"].predict(X_eval))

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
        rmse_h = base_rmse * min(1.30, max(0.70, (dt_fut / 4.0) ** 0.22))
        buf_dist = max(300.0, 1.96 * rmse_h)
        poly_geom = Polygon(pts_lb + pts_rb[::-1])
        if not poly_geom.is_valid:
            poly_geom = poly_geom.buffer(0)
        corr_geom = poly_geom.buffer(buf_dist)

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
            "buf_dist": buf_dist,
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
            "Buf_95_m": round(buf_dist, 1),
            "Corr_Area_sqkm": round(float(corr_geom.area) / 1e6, 2),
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
        rmse_max = d_max["rmse_h"]
        buf_68 = max(150.0, 1.0 * rmse_max)
        buf_95 = max(300.0, 1.96 * rmse_max)
        tier1, tier2, tier3 = poly_max, poly_max.buffer(buf_68), poly_max.buffer(buf_95)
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

    return result
