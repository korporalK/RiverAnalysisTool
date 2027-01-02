# -*- coding: utf-8 -*-
"""
river_analysis.forecasting
==========================

Tool 3.1: Pure-Python (ZERO ArcPy) River Channel Migration Forecasting &
Comparative Benchmarking Engine.
Implements:
  - Vectorized causal multi-interval training matrix (`strict_causal_features=True`
    default, translation-invariant displacement/curvature/width features with
    `Vel_C_x_dt` interaction, `Has_Prior_Vel` indicator, `inverse_dt_overlap`
    sample weighting, optional log-width parameterization `Delta ln W`, and
    horizon-stratified pair cap for continental-scale corridors).
  - 8-model base hindcast benchmark (`Zero-Change Persistence`,
    `Velocity Extrapolation (1-Step)`, `CMZ Historical Envelope (HMZ)`,
    `Ridge Regression`, `Random Forest`, `Gradient Boosting (HistGBR)`,
    `Kinematic Kalman Filter (KF)`, `Multi-Layer Perceptron (MLP)`) with
    optional extended models (`Conformal Quantile (CQR)`,
    `EKF-Hybrid (KF + HistGBR)`), plus Forecast Skill Score vs. zero-change.
  - O(N log N) `cKDTree` bilateral Left + Right bank error, Modified Hausdorff
    (Dubuisson & Jain, 1994), and per-epoch Polygon IoU metrics.
  - Multi-step Spatio-Temporal Blocked Cross-Validation with width-scaled
    physical buffer gap (Roberts et al., 2017) and rolling-origin horizons
    `h in (1, 3, 5, 10, 15)` years bounded by available span.
  - Non-exchangeable, horizon-stratified Conformalized Quantile Regression (CQR)
    prediction intervals (Romano et al., 2019; Barber et al., 2023; Xu & Xie,
    2021/2023) with quantile rearrangement, combined centerline+width variance
    for bankline PIs, honest small-N NaN reporting, and `forecast_diagnostics.json`
    persistence for standalone reporting/plotting.
"""

from __future__ import annotations

import inspect
import json
import logging
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union

from river_analysis._resources import compute_analytics_worker_plan, scoped_thread_limits
from river_analysis.io import read_vector, split_vector_target, write_table, write_vector
from river_analysis.morphometrics import (
    _compute_menger_curvature,
    _cumulative_arc_length,
    compute_morphometrics,
)

try:
    from river_analysis.morphometrics import _compute_smoothed_spline_curvature
except ImportError:  # pragma: no cover - backward guard
    _compute_smoothed_spline_curvature = None

logger = logging.getLogger(__name__)

DIAGNOSTICS_FILENAME = "forecast_diagnostics.json"

MORPH_FIELDS: List[str] = [
    "Curv_Center_1_m", "Radius_Rc_m", "Hickin_Rc_W", "Curv_LB_1_m", "Curv_RB_1_m",
    "Curv_Lag_Up1", "Curv_Lag_Up2", "Curv_Lag_Up3", "Curv_Lag_Up4", "Curv_Lag_Up5",
    "Curv_Grad", "Sinuosity_Local", "Deflect_Angle_deg", "Bend_Rel_Pos",
    "Norm_Width", "Asymmetry_Ratio", "Neck_Dist_m", "Neck_Width_Ratio",
    "Disp_Volatility", "Historical_LRR_R2", "Spatial_Var_Disp",
]

# Translation-invariant core features (raw absolute C_curr / C_up1 / C_dn1 removed)
CORE_FEATURE_NAMES: List[str] = [
    "C_rel_up1",
    "C_rel_dn1",
    "W_curr",
    "Vel_C",
    "Vel_W",
    "Horizon_dt",
    "Vel_C_x_dt",
    "C_curv",
    "W_up1_rel",
    "W_dn1_rel",
]

FEATURE_NAMES: List[str] = CORE_FEATURE_NAMES + MORPH_FIELDS + ["Has_Prior_Vel"]

IDX_C_REL_UP1 = 0
IDX_C_REL_DN1 = 1
IDX_W_CURR = 2
IDX_VEL_C = 3
IDX_VEL_W = 4
IDX_DT = 5
IDX_VEL_C_X_DT = 6
IDX_C_CURV = 7
IDX_W_UP1_REL = 8
IDX_W_DN1_REL = 9

ZERO_CHANGE_MODEL = "Zero-Change Persistence"
VEL_EXTRAP_MODEL = "Velocity Extrapolation (1-Step)"
HMZ_MODEL = "CMZ Historical Envelope (HMZ)"
RIDGE_MODEL = "Ridge Regression"
RF_MODEL = "Random Forest"
HISTGBR_MODEL = "Gradient Boosting (HistGBR)"
KF_MODEL = "Kinematic Kalman Filter (KF)"
MLP_MODEL = "Multi-Layer Perceptron (MLP)"
CQR_MODEL = "Conformal Quantile (CQR)"
EKF_HYBRID_MODEL = "EKF-Hybrid (KF + HistGBR)"
EMPIRICAL_QUANTILE_MODEL = "Empirical_Quantile_Null"

BASE_MODEL_NAMES: Tuple[str, ...] = (
    ZERO_CHANGE_MODEL,
    VEL_EXTRAP_MODEL,
    HMZ_MODEL,
    RIDGE_MODEL,
    RF_MODEL,
    HISTGBR_MODEL,
    KF_MODEL,
    MLP_MODEL,
)

EXTENDED_MODEL_NAMES: Tuple[str, ...] = (
    CQR_MODEL,
    EKF_HYBRID_MODEL,
)

MODEL_ALIASES: Dict[str, str] = {
    "Persistence (Velocity Extrapolation)": VEL_EXTRAP_MODEL,
    "Persistence": ZERO_CHANGE_MODEL,
    "Zero-Change": ZERO_CHANGE_MODEL,
    "HMZ": HMZ_MODEL,
    "CMZ": HMZ_MODEL,
    "Ridge": RIDGE_MODEL,
    "HistGBR": HISTGBR_MODEL,
    "KF": KF_MODEL,
    "MLP": MLP_MODEL,
    "CQR": CQR_MODEL,
    "EKF-Hybrid": EKF_HYBRID_MODEL,
}

BASELINE_MODEL_SET = frozenset({ZERO_CHANGE_MODEL, VEL_EXTRAP_MODEL, HMZ_MODEL})
VALID_MODEL_NAMES = frozenset(BASE_MODEL_NAMES + EXTENDED_MODEL_NAMES)

PREDICTABILITY_LIMITS: List[str] = [
    (
        "Extreme monsoon flood peaks and interannual discharge/sediment-wave shocks "
        "(e.g., seismic sediment pulses; Sarker et al., 2014) are not predictable from "
        "annual optical banklines alone."
    ),
    (
        "Sudden bar/anabranch switching and full-belt avulsions on braided/anabranching "
        "rivers (Bristow, 1987; Thorne et al., 1993; Kleinhans, 2010) represent regime "
        "jumps outside smooth extrapolation or historical residual variance."
    ),
    (
        "Future human interventions (revetments, spurs, guide bunds, dredging, upstream "
        "dams or diversions) alter boundary conditions abruptly and are unmodeled."
    ),
    (
        "Stage-dependent wetted-edge fluctuations in satellite imagery may introduce "
        "apparent bankline shifts unrelated to true bankfull erosion or accretion."
    ),
    (
        "Single-bend meander migration theory (Ikeda et al., 1981; Howard & Knutson, 1984; "
        "Sylvester et al., 2019) degrades rapidly beyond a few years on multi-thread "
        "braided corridors; multi-decade corridors are indicative screen-level envelopes "
        "only and require hydraulic, geotechnical, and embankment review."
    ),
]

MULTISTEP_HORIZON_TARGETS: Tuple[int, ...] = (1, 3, 5, 10, 15)


def resolve_model_name(model_family: str) -> str:
    """Normalizes known aliases and raises a clear ValueError for unrecognized model names."""
    raw = str(model_family or "").strip()
    if raw in VALID_MODEL_NAMES:
        return raw
    if raw in MODEL_ALIASES:
        return MODEL_ALIASES[raw]
    valid_list = ", ".join(BASE_MODEL_NAMES + EXTENDED_MODEL_NAMES)
    raise ValueError(f"Unknown model_family={model_family!r}. Valid options: {valid_list}.")


def parse_forecast_horizons(
    forecast_horizons: Union[str, Sequence[int]],
    recent_year: Optional[float] = None,
) -> List[int]:
    """Parses forecast horizon years strictly, raising clear ValueError on malformed or past-only inputs."""
    if isinstance(forecast_horizons, str):
        tokens = [tok.strip() for tok in forecast_horizons.replace(",", ";").split(";") if tok.strip()]
        if not tokens:
            raise ValueError("forecast_horizons cannot be empty.")
        parsed: List[int] = []
        invalid: List[str] = []
        for tok in tokens:
            try:
                val = int(tok)
            except ValueError:
                invalid.append(tok)
                continue
            if val < 1900 or val > 2500:
                invalid.append(tok)
                continue
            parsed.append(val)
        if invalid:
            raise ValueError(
                f"Invalid forecast horizon token(s): {invalid}. "
                "Provide semicolon- or comma-separated calendar years (e.g., '2026;2030;2040')."
            )
    else:
        parsed = []
        for item in forecast_horizons:
            try:
                val = int(item)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid forecast horizon value: {item!r}") from exc
            if val < 1900 or val > 2500:
                raise ValueError(f"Forecast horizon year out of range [1900, 2500]: {val}")
            parsed.append(val)
        if not parsed:
            raise ValueError("forecast_horizons cannot be empty.")

    horizons = sorted(set(parsed))
    if recent_year is not None:
        future_only = [yr for yr in horizons if float(yr) > float(recent_year)]
        if not future_only:
            raise ValueError(
                f"All requested forecast horizons {horizons} are <= most recent survey year ({recent_year}). "
                "Provide at least one future calendar year."
            )
        horizons = future_only
    return horizons


def _extract_valid_polygon(geom: Any) -> Polygon:
    """Repairs invalid polygons and extracts polygonal area from MultiPolygon/GeometryCollection safely."""
    if geom is None or geom.is_empty:
        return Polygon()
    if not geom.is_valid:
        geom = geom.buffer(0)
    if geom is None or geom.is_empty:
        return Polygon()
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom
    polys: List[Any] = []
    if hasattr(geom, "geoms"):
        for part in geom.geoms:
            if isinstance(part, (Polygon, MultiPolygon)) and not part.is_empty and part.area > 0.0:
                polys.append(part)
    if not polys:
        return Polygon()
    merged = unary_union(polys)
    if not merged.is_valid:
        merged = merged.buffer(0)
    return merged if isinstance(merged, (Polygon, MultiPolygon)) else Polygon()


def _safe_quantile(values: np.ndarray, q: float, method: str = "higher") -> float:
    """Version-safe numpy quantile compatible with NumPy < 1.22 and >= 1.22."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return float("nan")
    q_clip = min(1.0, max(0.0, float(q)))
    try:
        return float(np.quantile(arr, q_clip, method=method))
    except TypeError:
        return float(np.quantile(arr, q_clip, interpolation=method))


def _weighted_conformal_quantile(
    scores: np.ndarray,
    alpha: float,
    weights: Optional[np.ndarray] = None,
) -> float:
    """
    Computes finite-sample (optionally weighted) conformal quantile at level `1 - alpha`
    (Romano et al., 2019; Barber et al., 2023).
    """
    s = np.asarray(scores, dtype=np.float64)
    valid = np.isfinite(s)
    if not np.any(valid):
        return float("nan")
    s = s[valid]
    m = len(s)
    if weights is None:
        level = min(1.0, math.ceil((m + 1) * (1.0 - alpha)) / float(m))
        return _safe_quantile(s, level, method="higher")
    w = np.asarray(weights, dtype=np.float64)[valid]
    w = np.where(np.isfinite(w) & (w > 0.0), w, 0.0)
    w_sum = float(np.sum(w))
    if w_sum <= 1e-12:
        level = min(1.0, math.ceil((m + 1) * (1.0 - alpha)) / float(m))
        return _safe_quantile(s, level, method="higher")
    # Include +inf-equivalent unit mass 1.0 (normalized by mean weight) per Barber et al. (2023)
    w_mean = w_sum / float(m)
    w_norm = w / (w_sum + w_mean)
    order = np.argsort(s)
    s_sorted = s[order]
    cdf = np.cumsum(w_norm[order])
    target = 1.0 - float(alpha)
    idx = int(np.searchsorted(cdf, target, side="left"))
    if idx >= m:
        return float(s_sorted[-1])
    return float(s_sorted[idx])


def _winkler_score(
    y_true: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    alpha: float,
) -> np.ndarray:
    """Proper interval score (Winkler, 1972) for a (1 - alpha) PI [lower, upper]. Lower is better."""
    width = np.maximum(0.0, upper - lower)
    below = np.maximum(0.0, lower - y_true)
    above = np.maximum(0.0, y_true - upper)
    return width + (2.0 / float(alpha)) * (below + above)


def _weighted_mean(values: np.ndarray, weights: Optional[np.ndarray]) -> float:
    """Returns weighted mean when valid positive weights exist, else unweighted mean."""
    v = np.asarray(values, dtype=np.float64)
    fin = np.isfinite(v)
    if not np.any(fin):
        return float("nan")
    if weights is None:
        return float(np.mean(v[fin]))
    w = np.asarray(weights, dtype=np.float64)
    ok = fin & np.isfinite(w) & (w > 0.0)
    if not np.any(ok):
        return float(np.mean(v[fin]))
    w_sum = float(np.sum(w[ok]))
    if w_sum <= 1e-12:
        return float(np.mean(v[fin]))
    return float(np.sum(w[ok] * v[ok]) / w_sum)


def _compute_cov_asymmetry_stats(dc: np.ndarray, dw: np.ndarray) -> Dict[str, float]:
    """Quantifies empirical Cov(dC, dW), Corr(dC, dW), and unilateral-erosion variance factor."""
    c_arr = np.asarray(dc, dtype=np.float64)
    w_arr = np.asarray(dw, dtype=np.float64)
    ok = np.isfinite(c_arr) & np.isfinite(w_arr)
    if int(ok.sum()) < 3:
        return {
            "cov_dc_dw": float("nan"),
            "corr_dc_dw": float("nan"),
            "var_dc": float("nan"),
            "var_dw": float("nan"),
            "asymmetry_ratio": float("nan"),
        }
    c_ok = c_arr[ok]
    w_ok = w_arr[ok]
    var_c = float(np.var(c_ok, ddof=1))
    var_w = float(np.var(w_ok, ddof=1))
    cov_cw = float(np.cov(c_ok, w_ok, ddof=1)[0, 1])
    denom = math.sqrt(max(0.0, var_c * var_w))
    corr_cw = (cov_cw / denom) if denom > 1e-12 else 0.0
    quad_sym = var_c + 0.25 * var_w
    quad_asym = quad_sym + abs(cov_cw)
    asym_ratio = math.sqrt(quad_asym / quad_sym) if quad_sym > 1e-12 else 1.0
    return {
        "cov_dc_dw": round(cov_cw, 4),
        "corr_dc_dw": round(corr_cw, 4),
        "var_dc": round(var_c, 4),
        "var_dw": round(var_w, 4),
        "asymmetry_ratio": round(asym_ratio, 4),
    }


def _summarize_pi_metrics(
    target_name: str,
    method_name: str,
    horizon_bin: str,
    y_true: np.ndarray,
    lo68: np.ndarray,
    hi68: np.ndarray,
    lo95: np.ndarray,
    hi95: np.ndarray,
    weights: Optional[np.ndarray],
) -> Dict[str, Any]:
    """Summarizes weighted/unweighted coverage, Winkler scores, and mean half-widths."""
    n = int(len(y_true))
    if n == 0:
        return {
            "Method": method_name,
            "Target": target_name,
            "Horizon_Bin": horizon_bin,
            "N": 0,
            "Cov68_Weighted": float("nan"),
            "Cov95_Weighted": float("nan"),
            "Cov68_Unweighted": float("nan"),
            "Cov95_Unweighted": float("nan"),
            "Winkler_68": float("nan"),
            "Winkler_95": float("nan"),
            "Mean_HW68_m": float("nan"),
            "Mean_HW95_m": float("nan"),
        }
    in68 = ((y_true >= lo68) & (y_true <= hi68)).astype(np.float64)
    in95 = ((y_true >= lo95) & (y_true <= hi95)).astype(np.float64)
    ws68 = _winkler_score(y_true, lo68, hi68, alpha=0.32)
    ws95 = _winkler_score(y_true, lo95, hi95, alpha=0.05)
    hw68 = 0.5 * (hi68 - lo68)
    hw95 = 0.5 * (hi95 - lo95)
    return {
        "Method": method_name,
        "Target": target_name,
        "Horizon_Bin": horizon_bin,
        "N": n,
        "Cov68_Weighted": round(_weighted_mean(in68, weights), 4),
        "Cov95_Weighted": round(_weighted_mean(in95, weights), 4),
        "Cov68_Unweighted": round(float(np.mean(in68)), 4),
        "Cov95_Unweighted": round(float(np.mean(in95)), 4),
        "Winkler_68": round(_weighted_mean(ws68, weights), 2),
        "Winkler_95": round(_weighted_mean(ws95, weights), 2),
        "Mean_HW68_m": round(float(np.mean(hw68)), 2),
        "Mean_HW95_m": round(float(np.mean(hw95)), 2),
    }


def _json_sanitize(obj: Any) -> Any:
    """Recursively converts NaN/Inf and NumPy scalars into valid JSON primitives."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        fv = float(obj)
        return fv if math.isfinite(fv) else None
    if isinstance(obj, dict):
        return {str(k): _json_sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_sanitize(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [_json_sanitize(v) for v in obj.tolist()]
    if isinstance(obj, pd.DataFrame):
        return _json_sanitize(obj.to_dict(orient="records"))
    return str(obj)


@dataclass
class ForecastResult:
    """Structured output returned by `forecast_migration` (Tool 3.1)."""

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
    out_diagnostics_json: Optional[str] = None
    figures: Dict[str, str] = field(default_factory=dict)
    forecast_outputs: Dict[int, Dict[str, Any]] = field(default_factory=dict, repr=False)
    train_scores: List[float] = field(default_factory=list, repr=False)
    val_scores: List[float] = field(default_factory=list, repr=False)
    spatial_cv_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    horizon_cv_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    validation_summary: Dict[str, Any] = field(default_factory=dict)
    model_metadata: Dict[str, Any] = field(default_factory=dict)
    predictability_limits: List[str] = field(default_factory=list)
    uncertainty_method: str = "cqr"
    min_width_used_m: float = 1.0
    holdout_y_true: List[float] = field(default_factory=list, repr=False)
    holdout_y_pred: List[float] = field(default_factory=list, repr=False)
    holdout_tids: List[int] = field(default_factory=list, repr=False)
    feature_importance_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    spatial_ablation_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    pi_coverage_df: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)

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
    """
    1D Kinematic State-Space Kalman Filter tracking [position, velocity]^T.
    Uses Joseph-form covariance updates for numerical stability across long records,
    deduplicates same-timestamp measurements safely, supports empirical innovation-based
    process noise (`q_var=None`), and exposes `fit_state` / `propagate_state` so each
    transect is filtered once and propagated across all forecast horizons.
    """

    def __init__(self, q_var: Optional[float] = None, r_var: float = 400.0):
        self.q_var = float(q_var) if q_var is not None else None
        self.r_var = max(0.25, float(r_var))

    @staticmethod
    def _estimate_empirical_q_var(
        times: np.ndarray,
        values: np.ndarray,
        r_seq: np.ndarray,
    ) -> float:
        """Estimates continuous white-noise acceleration spectral density q_var from series innovations."""
        n = len(times)
        if n < 3:
            return 3.0
        dts = np.diff(times)
        valid_dt = dts > 1e-6
        if valid_dt.sum() < 2:
            return 3.0
        vels = np.diff(values)[valid_dt] / dts[valid_dt]
        if len(vels) < 2:
            return 3.0
        dt_v = dts[valid_dt]
        dt_pair = 0.5 * (dt_v[1:] + dt_v[:-1])
        dv = np.diff(vels)
        # Exact expected measurement-noise variance of dv = v_{k+1} - v_k.
        # For adjacent intervals sharing middle observation z_{i+1}:
        #   Var(dv) = r_i / dt0^2 + r_{i+1} * (1/dt0 + 1/dt1)^2 + r_{i+2} / dt1^2
        # which reduces to 6r/dt^2 for constant r and uniform dt (not 4r/dt^2).
        idx_v = np.flatnonzero(valid_dt)
        i0 = idx_v[:-1]
        i1 = idx_v[1:]
        dt0 = np.maximum(dt_v[:-1], 1e-2)
        dt1 = np.maximum(dt_v[1:], 1e-2)
        adj = i1 == (i0 + 1)
        var_adj = (
            r_seq[i0] / (dt0 ** 2)
            + r_seq[i0 + 1] * ((1.0 / dt0 + 1.0 / dt1) ** 2)
            + r_seq[i1 + 1] / (dt1 ** 2)
        )
        var_nonadj = (
            (r_seq[i0] + r_seq[i0 + 1]) / (dt0 ** 2)
            + (r_seq[i1] + r_seq[i1 + 1]) / (dt1 ** 2)
        )
        dv_var_noise = float(np.mean(np.where(adj, var_adj, var_nonadj)))
        q_est_arr = (dv ** 2 - dv_var_noise) / np.maximum(dt_pair, 0.25)
        med_q = float(np.median(q_est_arr)) if len(q_est_arr) > 0 else 3.0
        if not math.isfinite(med_q) or med_q <= 0.0:
            # Fallback to robust lower-bound empirical velocity variance per unit time
            raw_q = float(np.median((dv ** 2) / np.maximum(dt_pair, 0.25))) * 0.25
            med_q = raw_q if (math.isfinite(raw_q) and raw_q > 0.0) else 3.0
        return float(np.clip(med_q, 0.1, 1e6))

    @staticmethod
    def _clean_observations(
        times: Sequence[float],
        measurements: Sequence[float],
        r_vars: Optional[Sequence[float]],
        default_r: float,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        t_raw = np.asarray(times, dtype=np.float64)
        z_raw = np.asarray(measurements, dtype=np.float64)
        if r_vars is not None and len(r_vars) == len(t_raw):
            r_raw = np.array([max(0.25, float(r)) if math.isfinite(float(r)) else default_r for r in r_vars], dtype=np.float64)
        else:
            r_raw = np.full(len(t_raw), default_r, dtype=np.float64)

        finite = np.isfinite(t_raw) & np.isfinite(z_raw)
        if not np.any(finite):
            return np.zeros(0), np.zeros(0), np.zeros(0)
        t_f = t_raw[finite]
        z_f = z_raw[finite]
        r_f = r_raw[finite]

        order = np.argsort(t_f, kind="mergesort")
        t_f, z_f, r_f = t_f[order], z_f[order], r_f[order]

        # Collapse duplicate timestamps via inverse-variance weighted mean (no fake dt=0.25)
        t_out: List[float] = []
        z_out: List[float] = []
        r_out: List[float] = []
        i = 0
        m = len(t_f)
        while i < m:
            j = i + 1
            while j < m and abs(t_f[j] - t_f[i]) <= 1e-9:
                j += 1
            if j == i + 1:
                t_out.append(float(t_f[i]))
                z_out.append(float(z_f[i]))
                r_out.append(float(r_f[i]))
            else:
                w = 1.0 / np.maximum(r_f[i:j], 0.25)
                w_sum = float(np.sum(w))
                t_out.append(float(t_f[i]))
                z_out.append(float(np.sum(w * z_f[i:j]) / w_sum))
                r_out.append(max(0.25, 1.0 / w_sum))
            i = j
        return np.asarray(t_out, dtype=np.float64), np.asarray(z_out, dtype=np.float64), np.asarray(r_out, dtype=np.float64)

    def fit_state(
        self,
        times: Sequence[float],
        measurements: Sequence[float],
        r_vars: Optional[Sequence[float]] = None,
    ) -> Tuple[np.ndarray, np.ndarray, float]:
        """Filters observation sequence once and returns `(x_state, P_cov, effective_q_var)`."""
        t_arr, z_arr, r_seq = self._clean_observations(times, measurements, r_vars, self.r_var)
        n = len(t_arr)
        q_eff = self.q_var if self.q_var is not None else self._estimate_empirical_q_var(t_arr, z_arr, r_seq)
        if n == 0:
            return np.array([0.0, 0.0], dtype=np.float64), np.diag([self.r_var, 50.0]), q_eff
        if n == 1:
            return np.array([float(z_arr[0]), 0.0], dtype=np.float64), np.diag([float(r_seq[0]), 50.0]), q_eff

        dt0 = max(float(t_arr[1] - t_arr[0]), 1e-3)
        v0 = (float(z_arr[1]) - float(z_arr[0])) / dt0
        x = np.array([float(z_arr[1]), v0], dtype=np.float64)
        vel_var0 = max(50.0, (float(r_seq[0]) + float(r_seq[1])) / (dt0 * dt0))
        P = np.diag([float(r_seq[1]), vel_var0]).astype(np.float64)

        eye2 = np.eye(2, dtype=np.float64)
        H = np.array([[1.0, 0.0]], dtype=np.float64)

        # Start assimilation at index 2 so measurements[1] is never double-counted.
        for k in range(2, n):
            dt = float(t_arr[k] - t_arr[k - 1])
            if dt <= 1e-9:
                continue
            F = np.array([[1.0, dt], [0.0, 1.0]], dtype=np.float64)
            Q = q_eff * np.array(
                [[dt ** 3 / 3.0, dt ** 2 / 2.0], [dt ** 2 / 2.0, dt]],
                dtype=np.float64,
            )
            x_pred = F @ x
            P_pred = F @ P @ F.T + Q

            z = float(z_arr[k])
            r_k = float(r_seq[k])
            y = z - float((H @ x_pred)[0])
            S = max(1e-9, float((H @ P_pred @ H.T)[0, 0] + r_k))
            K = (P_pred @ H.T) / S
            x = x_pred + (K * y).reshape(2)
            # Joseph-form covariance update (guarantees symmetry & positive semi-definiteness)
            I_KH = eye2 - K @ H
            P = I_KH @ P_pred @ I_KH.T + (K * r_k) @ K.T
            P = 0.5 * (P + P.T)

        return x, P, q_eff

    @staticmethod
    def propagate_state(
        x: np.ndarray,
        P: np.ndarray,
        q_eff: float,
        forecast_dt: float,
    ) -> Tuple[float, float, float]:
        """Propagates a filtered `(x, P)` state forward by `forecast_dt` years."""
        dt_f = max(float(forecast_dt), 0.0)
        F_fore = np.array([[1.0, dt_f], [0.0, 1.0]], dtype=np.float64)
        Q_fore = float(q_eff) * np.array(
            [[dt_f ** 3 / 3.0, dt_f ** 2 / 2.0], [dt_f ** 2 / 2.0, dt_f]],
            dtype=np.float64,
        )
        x_fore = F_fore @ x
        P_fore = F_fore @ P @ F_fore.T + Q_fore
        return float(x_fore[0]), float(x_fore[1]), math.sqrt(max(float(P_fore[0, 0]), 1.0))

    def filter_and_forecast(
        self,
        times: Sequence[float],
        measurements: Sequence[float],
        forecast_dt: float,
        r_vars: Optional[Sequence[float]] = None,
    ) -> Tuple[float, float, float]:
        if len(times) == 0 or len(measurements) == 0:
            return 0.0, 0.0, math.sqrt(max(self.r_var, 1.0))
        x, P, q_eff = self.fit_state(times, measurements, r_vars=r_vars)
        return self.propagate_state(x, P, q_eff, forecast_dt)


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
    """Computes scale-relative (68%, 95%) corridor buffer floors."""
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


def _estimate_transect_spacing_m(t_data: Dict[int, Dict[str, Any]], sorted_tids: Sequence[int]) -> float:
    """Computes median physical distance between consecutive transect origins."""
    if len(sorted_tids) < 2:
        return 100.0
    xs = np.array([float(t_data[tid]["origin_x"]) for tid in sorted_tids], dtype=np.float64)
    ys = np.array([float(t_data[tid]["origin_y"]) for tid in sorted_tids], dtype=np.float64)
    diffs = np.hypot(np.diff(xs), np.diff(ys))
    valid = diffs[np.isfinite(diffs) & (diffs > 1e-6)]
    return float(np.median(valid)) if len(valid) > 0 else 100.0


def _compute_effective_spatial_buffer(
    requested_buf: int,
    n_t: int,
    n_folds: int,
    spacing_m: float,
    w_values: np.ndarray,
) -> Tuple[int, int]:
    """
    Computes width-scaled physical buffer gap `max(requested, ceil(5 * W_med / spacing))`
    (Roberts et al., 2017), bounded safely when reach length is shorter than 5*W multiples.
    Returns `(applied_buffer_transects, physical_target_transects)`.
    """
    w_arr = np.asarray(w_values, dtype=np.float64)
    w_valid = w_arr[np.isfinite(w_arr) & (w_arr > 0.0)]
    w_med = float(np.median(w_valid)) if len(w_valid) > 0 else 0.0
    phys_target = int(math.ceil(5.0 * w_med / max(spacing_m, 1e-3))) if w_med > 0.0 else int(requested_buf)
    raw_buf = max(int(requested_buf), phys_target)

    if n_t < 25:
        applied = max(1, min(int(requested_buf), max(1, n_t // 8)))
    else:
        # Guarantee each training fold retains substantial reach samples even on short wide braided patches
        max_safe = max(int(requested_buf), n_t // max(4, 2 * n_folds))
        applied = max(int(requested_buf), min(raw_buf, max_safe))
    return applied, max(int(requested_buf), phys_target)


def _extract_reach_ids_from_morph(
    morph_res: Dict[str, Any],
    sorted_tids: Sequence[int],
) -> Optional[np.ndarray]:
    """
    Extracts per-transect `Reach_ID` string array aligned with `sorted_tids`
    ONLY when `Reach_ID` exists in `morph_res["records_df"]` with >= 2 unique
    non-empty reaches. Returns `None` otherwise for zero overhead / parity.
    """
    records_df = morph_res.get("records_df")
    if records_df is None or records_df.empty or "Reach_ID" not in records_df.columns:
        return None
    n_t = len(sorted_tids)
    if n_t == 0:
        return None

    reach_arr = np.full(n_t, "", dtype=object)
    raw_rids = records_df["Reach_ID"]
    if "TransectID" in records_df.columns:
        tid_to_pos = {int(tid): i for i, tid in enumerate(sorted_tids)}
        rec_tids = pd.to_numeric(records_df["TransectID"], errors="coerce").to_numpy()
        for tv, rv in zip(rec_tids, raw_rids.tolist()):
            if np.isfinite(tv) and rv is not None and not (isinstance(rv, float) and math.isnan(rv)):
                s_val = str(rv).strip()
                if s_val:
                    pos = tid_to_pos.get(int(tv))
                    if pos is not None:
                        reach_arr[pos] = s_val
    elif len(records_df) == n_t:
        for i, rv in enumerate(raw_rids.tolist()):
            if rv is not None and not (isinstance(rv, float) and math.isnan(rv)):
                reach_arr[i] = str(rv).strip()
    else:
        return None

    uniq = {v for v in reach_arr.tolist() if v}
    if len(uniq) < 2:
        return None
    return np.where(reach_arr == "", "_default_", reach_arr)


def _vectorized_ols_slope_and_r2(
    c_mat: np.ndarray,
    yrs_arr: np.ndarray,
    *,
    compute_r2: bool = False,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """
    Closed-form vectorized masked OLS across `(N, T)` trajectories.
    Returns `(slope, r2)` where `r2` is computed only when `compute_r2=True`.
    """
    n_t, n_y = c_mat.shape
    if n_t == 0 or n_y < 2:
        r2_empty = np.ones(n_t, dtype=np.float64) if compute_r2 else None
        return np.zeros(n_t, dtype=np.float64), r2_empty

    yrs = np.asarray(yrs_arr, dtype=np.float64)
    yr_finite = np.isfinite(yrs)
    if not np.any(yr_finite):
        r2_empty = np.ones(n_t, dtype=np.float64) if compute_r2 else None
        return np.zeros(n_t, dtype=np.float64), r2_empty

    t0 = float(yrs[yr_finite][0])
    t_shifted = np.where(yr_finite, yrs - t0, 0.0)

    valid = np.isfinite(c_mat) & yr_finite[None, :]
    cnt = valid.sum(axis=1)
    denom_cnt = np.maximum(cnt, 1).astype(np.float64)

    t_v = np.where(valid, t_shifted[None, :], 0.0)
    c_v = np.where(valid, c_mat, 0.0)

    t_mean = t_v.sum(axis=1) / denom_cnt
    c_mean = c_v.sum(axis=1) / denom_cnt

    dt_m = np.where(valid, t_v - t_mean[:, None], 0.0)
    dc_m = np.where(valid, c_v - c_mean[:, None], 0.0)

    ss_xx = np.einsum("ij,ij->i", dt_m, dt_m)
    ss_xy = np.einsum("ij,ij->i", dt_m, dc_m)
    ok_slope = (cnt >= 2) & (ss_xx > 1e-12)
    slope = np.where(ok_slope, ss_xy / np.maximum(ss_xx, 1e-12), 0.0)

    if not compute_r2:
        return slope, None

    ss_yy = np.einsum("ij,ij->i", dc_m, dc_m)
    r2 = np.ones(n_t, dtype=np.float64)
    ok_r2 = (cnt >= 3) & (ss_xx > 1e-12) & (ss_yy > 1e-12)
    if np.any(ok_r2):
        r2_vals = (ss_xy[ok_r2] * ss_xy[ok_r2]) / (ss_xx[ok_r2] * ss_yy[ok_r2])
        r2[ok_r2] = np.clip(r2_vals, 0.0, 1.0)
    return slope, r2


def _compute_bend_rel_pos_with_deadband(
    curv_c: np.ndarray,
    s_mono: np.ndarray,
    mean_w: float,
    *,
    min_bend_curv_w: float = 0.01,
    min_bend_arc_w: float = 0.5,
) -> np.ndarray:
    """
    Computes arc-length normalized relative bend position between curvature
    inflections using `morphometrics.py`'s dimensionless deadband so tiny
    floating-point / GDB quantization noise (~1e-13) cannot flip 0.0 <-> 1.0.
    """
    n_s = len(curv_c)
    bend_rel = np.full(n_s, 0.5, dtype=np.float64)
    if n_s < 2:
        return bend_rel

    curv_deadband = float(min_bend_curv_w) / max(mean_w, 1e-3)
    min_bend_m = float(min_bend_arc_w) * mean_w
    inflections = [0]
    last_sig_sign = 0
    last_sig_idx = 0
    for j in range(n_s):
        kj = float(curv_c[j])
        if abs(kj) >= curv_deadband:
            sgn = 1 if kj > 0.0 else -1
            if last_sig_sign != 0 and sgn != last_sig_sign:
                bracket = range(last_sig_idx, j + 1)
                j_inf = min(bracket, key=lambda idx_k: abs(float(curv_c[idx_k])))
                if (s_mono[j_inf] - s_mono[inflections[-1]]) >= min_bend_m and (
                    s_mono[-1] - s_mono[j_inf]
                ) >= min_bend_m:
                    inflections.append(j_inf)
            last_sig_sign = sgn
            last_sig_idx = j
    inflections.append(n_s - 1)
    for b in range(len(inflections) - 1):
        i0, i1 = inflections[b], inflections[b + 1]
        s_span = max(float(s_mono[i1] - s_mono[i0]), 1e-3)
        bend_rel[i0 : i1 + 1] = (s_mono[i0 : i1 + 1] - s_mono[i0]) / s_span
    return bend_rel


def _compute_causal_morph_features(
    morph_res: Dict[str, Any],
    up_to_year: Any,
) -> np.ndarray:
    """
    Computes the 21 `MORPH_FIELDS` strictly using epochs `<= up_to_year` as a
    `(n_transects, 21)` float64 NumPy array.
    Aligned with `morphometrics.py` (smoothed spline curvature with `1.0 * W`
    window, deadband-filtered `Bend_Rel_Pos`, W-normalized lags, sinuosity, neck
    distance via `cKDTree`, `Disp_Volatility` in m/yr, dynamic caps) with zero
    cross-transect `axis=0` interpolation and zero future `bfill(axis=1)`.
    When `Reach_ID` exists with >= 2 unique reaches, spatial/width-scaled
    windows and `mean_w` are isolated per reach.
    """
    years_all = morph_res["years"]
    years_sub = [yr for yr in years_all if yr <= up_to_year]
    sorted_tids = list(morph_res["sorted_tids"])
    t_data = morph_res["transects_data"]
    n_t = len(sorted_tids)
    n_m = len(MORPH_FIELDS)
    if n_t == 0 or not years_sub:
        return np.zeros((n_t, n_m), dtype=np.float64)

    p_c = morph_res["p_center"][years_sub]
    p_w = morph_res["p_width"][years_sub]
    p_l = morph_res["p_left"][years_sub]
    p_r = morph_res["p_right"][years_sub]

    # Forward-fill strictly within each transect (past -> present only; zero axis=0 leakage, zero bfill!)
    c_ff = p_c.ffill(axis=1)
    w_ff = p_w.ffill(axis=1)
    l_ff = p_l.ffill(axis=1)
    r_ff = p_r.ffill(axis=1)

    yr_last = years_sub[-1]
    yr_prev = years_sub[-2] if len(years_sub) > 1 else yr_last
    dt_r = max(1.0 / 365.25, float(yr_last - yr_prev)) if yr_last != yr_prev else 1.0

    c_arr = pd.to_numeric(c_ff[yr_last], errors="coerce").to_numpy(dtype=np.float64)
    w_arr = pd.to_numeric(w_ff[yr_last], errors="coerce").to_numpy(dtype=np.float64)
    l_arr = pd.to_numeric(l_ff[yr_last], errors="coerce").to_numpy(dtype=np.float64)
    r_arr = pd.to_numeric(r_ff[yr_last], errors="coerce").to_numpy(dtype=np.float64)
    c_prev_arr = pd.to_numeric(c_ff[yr_prev], errors="coerce").to_numpy(dtype=np.float64)
    l_prev_arr = pd.to_numeric(l_ff[yr_prev], errors="coerce").to_numpy(dtype=np.float64)
    r_prev_arr = pd.to_numeric(r_ff[yr_prev], errors="coerce").to_numpy(dtype=np.float64)

    ox = np.array([float(t_data[tid]["origin_x"]) for tid in sorted_tids], dtype=np.float64)
    oy = np.array([float(t_data[tid]["origin_y"]) for tid in sorted_tids], dtype=np.float64)
    ux = np.array([float(t_data[tid]["ux"]) for tid in sorted_tids], dtype=np.float64)
    uy = np.array([float(t_data[tid]["uy"]) for tid in sorted_tids], dtype=np.float64)

    # Vectorized velocity volatility in m/yr and historical linearity R^2 (per-transect, reach-independent)
    c_mat_sub = p_c.to_numpy(dtype=np.float64)
    yr_vals = np.asarray(years_sub, dtype=np.float64)
    _, r2_lin = _vectorized_ols_slope_and_r2(c_mat_sub, yr_vals, compute_r2=True)
    assert r2_lin is not None

    vol = np.zeros(n_t, dtype=np.float64)
    if len(yr_vals) >= 2:
        yr_finite = np.isfinite(yr_vals)
        valid_c = np.isfinite(c_mat_sub) & yr_finite[None, :]
        all_ok = valid_c.all(axis=1)
        if np.any(all_ok):
            step_dts_all = np.maximum(1.0 / 365.25, np.diff(yr_vals))
            step_vels_all = np.diff(c_mat_sub[all_ok], axis=1) / step_dts_all[None, :]
            if step_vels_all.shape[1] > 0:
                vol[all_ok] = np.std(step_vels_all, axis=1)
        if not np.all(all_ok):
            for i in np.flatnonzero(~all_ok):
                vc_mask = valid_c[i]
                if vc_mask.sum() >= 2:
                    cs = c_mat_sub[i, vc_mask]
                    yrs_c = yr_vals[vc_mask]
                    step_dts = np.maximum(1.0 / 365.25, np.diff(yrs_c))
                    step_vels = np.diff(cs) / step_dts
                    vol[i] = float(np.std(step_vels)) if len(step_vels) > 0 else 0.0

    def _compute_segment_features(idx_sel: np.ndarray) -> np.ndarray:
        n_s = len(idx_sel)
        w_seg = w_arr[idx_sel]
        c_seg = c_arr[idx_sel]
        l_seg = l_arr[idx_sel]
        r_seg = r_arr[idx_sel]
        c_prev_seg = c_prev_arr[idx_sel]
        l_prev_seg = l_prev_arr[idx_sel]
        r_prev_seg = r_prev_arr[idx_sel]

        finite_w_vals = w_seg[np.isfinite(w_seg) & (w_seg > 0.0)]
        mean_w = max(1.0, float(np.mean(finite_w_vals)) if len(finite_w_vals) > 0 else 50.0)
        rc_cap = 50.0 * mean_w
        neck_cap = 50.0 * mean_w

        c_safe = np.where(np.isfinite(c_seg), c_seg, 0.0)
        w_safe = np.maximum(1e-3, np.where(np.isfinite(w_seg) & (w_seg > 0.0), w_seg, mean_w))
        l_safe = np.where(np.isfinite(l_seg), l_seg, c_safe + 0.5 * w_safe)
        r_safe = np.where(np.isfinite(r_seg), r_seg, c_safe - 0.5 * w_safe)
        c_prev_safe = np.where(np.isfinite(c_prev_seg), c_prev_seg, c_safe)
        l_prev_safe = np.where(np.isfinite(l_prev_seg), l_prev_seg, l_safe)
        r_prev_safe = np.where(np.isfinite(r_prev_seg), r_prev_seg, r_safe)

        v_seg = (c_safe - c_prev_safe) / dt_r

        ox_s, oy_s = ox[idx_sel], oy[idx_sel]
        ux_s, uy_s = ux[idx_sel], uy[idx_sel]
        cx = ox_s + c_safe * ux_s
        cy = oy_s + c_safe * uy_s
        lx = ox_s + l_safe * ux_s
        ly = oy_s + l_safe * uy_s
        rx = ox_s + r_safe * ux_s
        ry = oy_s + r_safe * uy_s

        # Aligned with morphometrics.py default curvature_smooth_window_w=1.0
        smooth_win_m = 1.0 * mean_w
        if _compute_smoothed_spline_curvature is not None and n_s >= 5:
            curv_c = _compute_smoothed_spline_curvature(cx, cy, smooth_win_m)
            curv_l = _compute_smoothed_spline_curvature(lx, ly, smooth_win_m)
            curv_r = _compute_smoothed_spline_curvature(rx, ry, smooth_win_m)
        else:
            curv_c = _compute_menger_curvature(cx, cy)
            curv_l = _compute_menger_curvature(lx, ly)
            curv_r = _compute_menger_curvature(rx, ry)

        abs_k = np.abs(curv_c)
        rc = np.where(abs_k > 1e-9, np.minimum(rc_cap, 1.0 / np.maximum(abs_k, 1e-9)), rc_cap)
        hickin = np.minimum(50.0, rc / np.maximum(1.0, w_safe))

        s_arc = _cumulative_arc_length(cx, cy)
        ds_med = float(np.median(np.diff(s_arc))) if n_s >= 2 else mean_w
        ds_med = max(1e-3, ds_med)

        lags = [np.interp(np.maximum(0.0, s_arc - float(k) * mean_w), s_arc, curv_c) for k in range(1, 6)]
        if n_s >= 2:
            s_mono = s_arc.copy()
            for i in range(1, n_s):
                if s_mono[i] <= s_mono[i - 1]:
                    s_mono[i] = s_mono[i - 1] + 1e-6
            curv_grad = np.gradient(curv_c, s_mono)
        else:
            s_mono = s_arc.copy()
            curv_grad = np.zeros(n_s, dtype=np.float64)

        sinu_half_m = max(ds_med, 2.5 * mean_w)
        i0_arr = np.searchsorted(s_arc, np.maximum(0.0, s_arc - sinu_half_m), side="left")
        i1_arr = np.minimum(n_s - 1, np.searchsorted(s_arc, s_arc + sinu_half_m, side="right"))

        seg_len = s_arc[i1_arr] - s_arc[i0_arr]
        ch_len = np.hypot(cx[i1_arr] - cx[i0_arr], cy[i1_arr] - cy[i0_arr])
        sinuosity = np.where(ch_len > 1.0, seg_len / np.maximum(ch_len, 1.0), 1.0)

        v1x = cx - cx[i0_arr]
        v1y = cy - cy[i0_arr]
        v2x = cx[i1_arr] - cx
        v2y = cy[i1_arr] - cy
        m1 = np.hypot(v1x, v1y)
        m2 = np.hypot(v2x, v2y)
        denom_d = m1 * m2
        cos_a = np.where(
            denom_d > 1e-9,
            np.clip((v1x * v2x + v1y * v2y) / np.maximum(denom_d, 1e-9), -1.0, 1.0),
            1.0,
        )
        deflect = np.degrees(np.arccos(cos_a))

        bend_rel = _compute_bend_rel_pos_with_deadband(curv_c, s_mono, mean_w)

        norm_w = w_safe / mean_w
        dl = l_safe - l_prev_safe
        dr = r_safe - r_prev_safe
        asym = np.clip((dl + dr) / (np.abs(dl) + np.abs(dr) + 1e-3), -1.0, 1.0)

        neck_d = np.full(n_s, neck_cap, dtype=np.float64)
        neck_r = np.full(n_s, 50.0, dtype=np.float64)
        min_neck_arc = max(3.0 * mean_w, 5.0 * ds_med)
        if n_s >= 4 and float(s_arc[-1]) > min_neck_arc:
            pts = np.column_stack([cx, cy])
            tree = cKDTree(pts)
            k_query = min(n_s, max(16, int(math.ceil(2.0 * min_neck_arc / ds_med)) + 8))
            dists, idxs = tree.query(pts, k=k_query)
            if dists.ndim == 1:
                dists = dists[:, None]
                idxs = idxs[:, None]
            arc_sep = np.abs(s_arc[idxs] - s_arc[:, None])
            valid_neck = arc_sep > min_neck_arc
            has_valid = np.any(valid_neck, axis=1)
            if np.any(has_valid):
                masked_d = np.where(valid_neck, dists, np.inf)
                md_arr = np.min(masked_d, axis=1)
                good = has_valid & np.isfinite(md_arr)
                neck_d[good] = np.minimum(neck_cap, md_arr[good])
                neck_r[good] = np.minimum(50.0, neck_d[good] / np.maximum(w_safe[good], 1.0))

        sp_var = np.zeros(n_s, dtype=np.float64)
        for i in range(n_s):
            lo, hi = int(i0_arr[i]), int(i1_arr[i]) + 1
            if hi > lo:
                sp_var[i] = float(np.var(v_seg[lo:hi]))

        return np.column_stack([
            curv_c, rc, hickin, curv_l, curv_r,
            lags[0], lags[1], lags[2], lags[3], lags[4],
            curv_grad, sinuosity, deflect, bend_rel,
            norm_w, asym, neck_d, neck_r,
            vol[idx_sel], r2_lin[idx_sel], sp_var,
        ]).astype(np.float64)

    reach_ids = _extract_reach_ids_from_morph(morph_res, sorted_tids)
    if reach_ids is None:
        feat_mat = _compute_segment_features(np.arange(n_t, dtype=np.int64))
    else:
        feat_mat = np.zeros((n_t, n_m), dtype=np.float64)
        for r_val in sorted(set(reach_ids.tolist())):
            r_idx = np.flatnonzero(reach_ids == r_val)
            if len(r_idx) > 0:
                feat_mat[r_idx] = _compute_segment_features(r_idx)

    return np.nan_to_num(feat_mat, nan=0.0, posinf=0.0, neginf=0.0)


def _select_epoch_pairs(
    n_years: int,
    skip_idx0: bool,
    max_pairs: Optional[int],
) -> Tuple[List[Tuple[int, int]], bool]:
    """
    Returns `(selected_pairs, cap_applied)` where each pair is `(idx1, idx2)`.
    Preserves ALL 1-step pairs first and uniformly strides longer horizons when
    capping large multi-decade datasets (e.g., 30 epochs x 15k transects).
    """
    all_pairs: List[Tuple[int, int]] = []
    start_i = 1 if skip_idx0 else 0
    for idx1 in range(start_i, n_years):
        for idx2 in range(idx1 + 1, n_years):
            all_pairs.append((idx1, idx2))

    if max_pairs is None or max_pairs <= 0 or len(all_pairs) <= max_pairs:
        return all_pairs, False

    one_step = [(i1, i2) for i1, i2 in all_pairs if (i2 - i1) == 1]
    multi_step = [(i1, i2) for i1, i2 in all_pairs if (i2 - i1) > 1]

    if len(one_step) >= max_pairs:
        sel_idx = np.linspace(0, len(one_step) - 1, max_pairs, dtype=int)
        return [one_step[k] for k in sorted(set(sel_idx.tolist()))], True

    # Keep all 1-step pairs, then allocate remaining budget evenly across span buckets
    remaining = max_pairs - len(one_step)
    by_span: Dict[int, List[Tuple[int, int]]] = {}
    for pair in multi_step:
        by_span.setdefault(pair[1] - pair[0], []).append(pair)

    spans_sorted = sorted(by_span.keys())
    selected: List[Tuple[int, int]] = list(one_step)
    # Round-robin pick from multi-step spans prioritizing shorter/medium/long coverage
    quota_left = remaining
    picked_per_span: Dict[int, int] = {sp: 0 for sp in spans_sorted}
    # First guarantee every span up to 15 steps gets at least 1 pair if budget allows
    for sp in spans_sorted:
        if quota_left <= 0:
            break
        if by_span[sp]:
            picked_per_span[sp] += 1
            quota_left -= 1
    while quota_left > 0:
        progressed = False
        for sp in spans_sorted:
            if quota_left <= 0:
                break
            if picked_per_span[sp] < len(by_span[sp]):
                picked_per_span[sp] += 1
                quota_left -= 1
                progressed = True
        if not progressed:
            break

    for sp in spans_sorted:
        k_pick = picked_per_span[sp]
        grp = by_span[sp]
        if k_pick <= 0:
            continue
        if k_pick >= len(grp):
            selected.extend(grp)
        else:
            sel_idx = np.linspace(0, len(grp) - 1, k_pick, dtype=int)
            selected.extend(grp[k] for k in sorted(set(sel_idx.tolist())))

    selected.sort()
    return selected, True


def _extract_X_matrix(df_samples: pd.DataFrame, dtype: Any = np.float32) -> np.ndarray:
    """Extracts `(N, F)` design matrix (default `float32`) cleanly from flat columns or legacy `'X'` column."""
    if all(col in df_samples.columns for col in FEATURE_NAMES):
        arr = df_samples[FEATURE_NAMES].to_numpy(dtype=dtype, copy=False)
        if not np.all(np.isfinite(arr)):
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        return arr
    if "X" in df_samples.columns:
        arr = np.asarray(df_samples["X"].tolist(), dtype=dtype)
        if not np.all(np.isfinite(arr)):
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        return arr
    raise KeyError("df_samples does not contain expected FEATURE_NAMES columns or legacy 'X' column.")


def build_training_matrix(
    morph_res: Dict[str, Any],
    records_df: pd.DataFrame,
    strict_causal_features: bool = True,
    include_initial_zero_vel: bool = False,
    max_training_pairs_per_transect: Optional[int] = 120,
    *,
    causal_cache: Optional[Dict[Any, np.ndarray]] = None,
) -> pd.DataFrame:
    """
    Vectorized assembly of multi-interval training matrix across historical epoch
    pairs `(t1 -> t2)` stored as flat NumPy-backed columns (no list-of-dicts RAM spike).

    Uses translation-invariant core features (`C_rel_up1`, `C_rel_dn1`, `W_curr`,
    `Vel_C`, `Vel_W`, `Horizon_dt`, `Vel_C_x_dt`, `C_curv`, `W_up1_rel`, `W_dn1_rel`)
    plus the 21 `MORPH_FIELDS` and `Has_Prior_Vel`.
    Stores `FEATURE_NAMES`, `dt`, `y_c`, `y_w`, `y_log_w`, `hmz_lrr_c` as `float32`,
    `has_prior_vel` as `uint8`, and `TransectID` as `int32` when `< 2e9`, while
    keeping coordinates/positions/widths/dates (`c1`, `c2`, `w1`, `w2`, `t1`, `t2`)
    in `float64`.
    """
    p_center = morph_res["p_center"]
    p_width = morph_res["p_width"]
    years = list(morph_res["years"])
    sorted_tids = list(p_center.index)
    tids_raw = np.asarray(sorted_tids, dtype=np.int64)
    tid_dtype = np.int32 if (len(tids_raw) == 0 or int(np.max(np.abs(tids_raw))) < 2_000_000_000) else np.int64
    tids_arr = tids_raw.astype(tid_dtype, copy=False)
    n_t = len(sorted_tids)
    n_y = len(years)
    n_m = len(MORPH_FIELDS)

    if n_t == 0 or n_y < 2:
        return pd.DataFrame()

    c_mat = p_center.to_numpy(dtype=np.float64)
    w_mat = p_width.to_numpy(dtype=np.float64)
    yrs_arr = np.asarray(years, dtype=np.float64)

    static_morph = np.zeros((n_t, n_m), dtype=np.float64)
    if not strict_causal_features and records_df is not None and not records_df.empty:
        tid_to_idx = {int(tid): i for i, tid in enumerate(sorted_tids)}
        if "TransectID" in records_df.columns:
            rec_tids = pd.to_numeric(records_df["TransectID"], errors="coerce").to_numpy()
            rec_vals = np.zeros((len(records_df), n_m), dtype=np.float64)
            for j, fname in enumerate(MORPH_FIELDS):
                if fname in records_df.columns:
                    rec_vals[:, j] = pd.to_numeric(records_df[fname], errors="coerce").to_numpy(dtype=np.float64)
            rec_vals = np.nan_to_num(rec_vals, nan=0.0, posinf=0.0, neginf=0.0)
            for r_i, tid_v in enumerate(rec_tids):
                if np.isfinite(tid_v):
                    idx_pos = tid_to_idx.get(int(tid_v))
                    if idx_pos is not None:
                        static_morph[idx_pos] = rec_vals[r_i]

    skip_idx0 = (not include_initial_zero_vel) and (n_y >= 4)
    pairs, cap_applied = _select_epoch_pairs(n_y, skip_idx0, max_training_pairs_per_transect)
    if not pairs:
        return pd.DataFrame()

    # Pre-allocate per-pair arrays for zero Python-dict overhead
    idx_up = np.maximum(0, np.arange(n_t) - 1)
    idx_dn = np.minimum(n_t - 1, np.arange(n_t) + 1)

    shared_causal_cache: Dict[Any, np.ndarray] = causal_cache if causal_cache is not None else {}

    chunks_tid: List[np.ndarray] = []
    chunks_t1: List[np.ndarray] = []
    chunks_t2: List[np.ndarray] = []
    chunks_dt: List[np.ndarray] = []
    chunks_i1: List[np.ndarray] = []
    chunks_i2: List[np.ndarray] = []
    chunks_span: List[np.ndarray] = []
    chunks_hpv: List[np.ndarray] = []
    chunks_X: List[np.ndarray] = []
    chunks_yc: List[np.ndarray] = []
    chunks_yw: List[np.ndarray] = []
    chunks_ylogw: List[np.ndarray] = []
    chunks_c1: List[np.ndarray] = []
    chunks_c2: List[np.ndarray] = []
    chunks_w1: List[np.ndarray] = []
    chunks_w2: List[np.ndarray] = []
    chunks_lrr_c: List[np.ndarray] = []

    # Cache per-idx1 precomputed features
    per_i1_cache: Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}

    for idx1, idx2 in pairs:
        t1 = years[idx1]
        t2 = years[idx2]
        dt = float(t2 - t1)
        if not math.isfinite(dt) or dt <= 0.0:
            continue

        if idx1 not in per_i1_cache:
            if strict_causal_features:
                if t1 not in shared_causal_cache:
                    shared_causal_cache[t1] = _compute_causal_morph_features(morph_res, t1)
                morph_t1 = shared_causal_cache[t1]
            else:
                morph_t1 = static_morph

            c1_all = c_mat[:, idx1]
            w1_all = w_mat[:, idx1]
            if idx1 > 0:
                dt_p = max(1.0 / 365.25, float(t1 - years[idx1 - 1]))
                cp_all = c_mat[:, idx1 - 1]
                wp_all = w_mat[:, idx1 - 1]
                ok_p = np.isfinite(c1_all) & np.isfinite(w1_all) & np.isfinite(cp_all) & np.isfinite(wp_all)
                vc_all = np.where(ok_p, (c1_all - cp_all) / dt_p, 0.0)
                vw_all = np.where(ok_p, (w1_all - wp_all) / dt_p, 0.0)
                hpv_all = ok_p.astype(np.uint8)
            else:
                vc_all = np.zeros(n_t, dtype=np.float64)
                vw_all = np.zeros(n_t, dtype=np.float64)
                hpv_all = np.zeros(n_t, dtype=np.uint8)

            c_up_raw = c1_all[idx_up]
            c_dn_raw = c1_all[idx_dn]
            c_up = np.where(np.isfinite(c_up_raw), c_up_raw, c1_all)
            c_dn = np.where(np.isfinite(c_dn_raw), c_dn_raw, c1_all)
            c_rel_up1 = c_up - c1_all
            c_rel_dn1 = c_dn - c1_all
            c_curv = c1_all - 0.5 * (c_up + c_dn)

            w_up_raw = w1_all[idx_up]
            w_dn_raw = w1_all[idx_dn]
            w_up = np.where(np.isfinite(w_up_raw), w_up_raw, w1_all)
            w_dn = np.where(np.isfinite(w_dn_raw), w_dn_raw, w1_all)
            w_safe = np.maximum(1e-3, np.where(np.isfinite(w1_all), w1_all, 1.0))
            w_up1_rel = (w_up - w1_all) / w_safe
            w_dn1_rel = (w_dn - w1_all) / w_safe

            # Strictly causal historical LRR (<= t1) for CMZ/HMZ baseline (vectorized OLS)
            if idx1 >= 1:
                lrr_c, _ = _vectorized_ols_slope_and_r2(c_mat[:, : idx1 + 1], yrs_arr[: idx1 + 1], compute_r2=False)
            else:
                lrr_c = np.zeros(n_t, dtype=np.float64)

            per_i1_cache[idx1] = (
                morph_t1, vc_all, vw_all, hpv_all,
                c_rel_up1, c_rel_dn1, c_curv, w_up1_rel, w_dn1_rel, lrr_c,
                np.column_stack([c1_all, w1_all]),
            )

        (
            morph_t1, vc_all, vw_all, hpv_all,
            c_rel_up1, c_rel_dn1, c_curv, w_up1_rel, w_dn1_rel, lrr_c,
            cw1_all,
        ) = per_i1_cache[idx1]

        c1_all = cw1_all[:, 0]
        w1_all = cw1_all[:, 1]
        c2_all = c_mat[:, idx2]
        w2_all = w_mat[:, idx2]
        valid = (
            np.isfinite(c1_all)
            & np.isfinite(w1_all)
            & np.isfinite(c2_all)
            & np.isfinite(w2_all)
            & (w1_all > 0.0)
            & (w2_all > 0.0)
        )
        m_v = int(np.sum(valid))
        if m_v == 0:
            continue

        c1_v = c1_all[valid]
        w1_v = w1_all[valid]
        c2_v = c2_all[valid]
        w2_v = w2_all[valid]
        vc_v = vc_all[valid]
        vw_v = vw_all[valid]
        hpv_v = hpv_all[valid]
        dt_vec_f32 = np.full(m_v, dt, dtype=np.float32)

        X_chunk = np.empty((m_v, len(FEATURE_NAMES)), dtype=np.float32)
        X_chunk[:, IDX_C_REL_UP1] = c_rel_up1[valid].astype(np.float32, copy=False)
        X_chunk[:, IDX_C_REL_DN1] = c_rel_dn1[valid].astype(np.float32, copy=False)
        X_chunk[:, IDX_W_CURR] = w1_v.astype(np.float32, copy=False)
        X_chunk[:, IDX_VEL_C] = vc_v.astype(np.float32, copy=False)
        X_chunk[:, IDX_VEL_W] = vw_v.astype(np.float32, copy=False)
        X_chunk[:, IDX_DT] = dt_vec_f32
        X_chunk[:, IDX_VEL_C_X_DT] = (vc_v * dt).astype(np.float32, copy=False)
        X_chunk[:, IDX_C_CURV] = c_curv[valid].astype(np.float32, copy=False)
        X_chunk[:, IDX_W_UP1_REL] = w_up1_rel[valid].astype(np.float32, copy=False)
        X_chunk[:, IDX_W_DN1_REL] = w_dn1_rel[valid].astype(np.float32, copy=False)
        X_chunk[:, len(CORE_FEATURE_NAMES) : len(CORE_FEATURE_NAMES) + n_m] = morph_t1[valid].astype(np.float32, copy=False)
        X_chunk[:, -1] = hpv_v.astype(np.float32, copy=False)
        if not np.all(np.isfinite(X_chunk)):
            X_chunk = np.nan_to_num(X_chunk, nan=0.0, posinf=0.0, neginf=0.0)

        chunks_tid.append(tids_arr[valid])
        chunks_t1.append(np.full(m_v, t1, dtype=np.float64))
        chunks_t2.append(np.full(m_v, t2, dtype=np.float64))
        chunks_dt.append(dt_vec_f32)
        chunks_i1.append(np.full(m_v, idx1, dtype=np.int32))
        chunks_i2.append(np.full(m_v, idx2, dtype=np.int32))
        chunks_span.append(np.full(m_v, idx2 - idx1, dtype=np.int32))
        chunks_hpv.append(hpv_v)
        chunks_X.append(X_chunk)
        chunks_yc.append((c2_v - c1_v).astype(np.float32))
        chunks_yw.append((w2_v - w1_v).astype(np.float32))
        chunks_ylogw.append(np.log(np.maximum(w2_v, 1e-3) / np.maximum(w1_v, 1e-3)).astype(np.float32))
        chunks_c1.append(c1_v)
        chunks_c2.append(c2_v)
        chunks_w1.append(w1_v)
        chunks_w2.append(w2_v)
        chunks_lrr_c.append(lrr_c[valid].astype(np.float32))

    if not chunks_tid:
        return pd.DataFrame()

    data: Dict[str, Any] = {
        "TransectID": np.concatenate(chunks_tid),
        "t1": np.concatenate(chunks_t1),
        "t2": np.concatenate(chunks_t2),
        "dt": np.concatenate(chunks_dt),
        "idx1": np.concatenate(chunks_i1),
        "idx2": np.concatenate(chunks_i2),
        "span_steps": np.concatenate(chunks_span),
        "has_prior_vel": np.concatenate(chunks_hpv),
        "y_c": np.concatenate(chunks_yc),
        "y_w": np.concatenate(chunks_yw),
        "y_log_w": np.concatenate(chunks_ylogw),
        "c1": np.concatenate(chunks_c1),
        "c2": np.concatenate(chunks_c2),
        "w1": np.concatenate(chunks_w1),
        "w2": np.concatenate(chunks_w2),
        "hmz_lrr_c": np.concatenate(chunks_lrr_c),
    }
    # Concatenate feature columns individually to avoid vstack peak-RAM doubling
    for j, fname in enumerate(FEATURE_NAMES):
        data[fname] = np.concatenate([chunk[:, j] for chunk in chunks_X])
    chunks_X.clear()

    df_out = pd.DataFrame(data)
    df_out.attrs["training_pair_cap_applied"] = bool(cap_applied)
    df_out.attrs["n_epoch_pairs_used"] = int(len(pairs))
    return df_out


def build_prediction_features(
    morph_res: Dict[str, Any],
    causal_recent: Union[np.ndarray, Dict[int, Sequence[float]]],
    dt_fut: float,
    w_floor: float,
) -> np.ndarray:
    """
    Shared translation-invariant feature builder at `t = recent_yr` for both
    `forecasting.py` and `scripts/arcpy_engines/RiverMigrationForecaster.py`.
    """
    sorted_tids = list(morph_res["sorted_tids"])
    n_t = len(sorted_tids)
    years = morph_res["years"]
    recent_yr = years[-1]
    prev_yr = years[-2] if len(years) > 1 else recent_yr
    c_curr = np.asarray(morph_res["c_curr_arr"], dtype=np.float64)
    w_curr = np.maximum(w_floor, np.asarray(morph_res["w_curr_arr"], dtype=np.float64))
    v_curr = np.nan_to_num(np.asarray(morph_res["v_curr"], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)

    if len(years) > 1 and prev_yr in morph_res["p_width"].columns:
        w_prev = pd.to_numeric(morph_res["p_width"][prev_yr], errors="coerce").to_numpy(dtype=np.float64)
        dt_r = max(1.0 / 365.25, float(recent_yr - prev_yr))
        vw = np.where(np.isfinite(w_prev) & (w_prev > 0.0), (w_curr - w_prev) / dt_r, 0.0)
    else:
        vw = np.zeros(n_t, dtype=np.float64)

    c_safe = np.nan_to_num(c_curr, nan=0.0, posinf=0.0, neginf=0.0)
    idx_up = np.maximum(0, np.arange(n_t) - 1)
    idx_dn = np.minimum(n_t - 1, np.arange(n_t) + 1)
    c_up = c_safe[idx_up]
    c_dn = c_safe[idx_dn]
    w_up = w_curr[idx_up]
    w_dn = w_curr[idx_dn]

    if isinstance(causal_recent, np.ndarray):
        morph_arr = causal_recent
    else:
        morph_arr = np.array(
            [list(causal_recent.get(tid, [0.0] * len(MORPH_FIELDS))) for tid in sorted_tids],
            dtype=np.float64,
        )

    dt_vec = np.full(n_t, float(dt_fut), dtype=np.float64)
    has_pv = np.full(n_t, 1.0 if len(years) >= 2 else 0.0, dtype=np.float64)
    X_arr = np.empty((n_t, len(FEATURE_NAMES)), dtype=np.float64)
    X_arr[:, IDX_C_REL_UP1] = c_up - c_safe
    X_arr[:, IDX_C_REL_DN1] = c_dn - c_safe
    X_arr[:, IDX_W_CURR] = w_curr
    X_arr[:, IDX_VEL_C] = v_curr
    X_arr[:, IDX_VEL_W] = vw
    X_arr[:, IDX_DT] = dt_vec
    X_arr[:, IDX_VEL_C_X_DT] = v_curr * dt_vec
    X_arr[:, IDX_C_CURV] = c_safe - 0.5 * (c_up + c_dn)
    X_arr[:, IDX_W_UP1_REL] = (w_up - w_curr) / np.maximum(w_curr, 1e-3)
    X_arr[:, IDX_W_DN1_REL] = (w_dn - w_curr) / np.maximum(w_curr, 1e-3)
    X_arr[:, len(CORE_FEATURE_NAMES) : len(CORE_FEATURE_NAMES) + len(MORPH_FIELDS)] = morph_arr
    X_arr[:, -1] = has_pv
    return np.nan_to_num(X_arr, nan=0.0, posinf=0.0, neginf=0.0)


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
        raise ValueError(
            f"Unsupported sample_weight_mode={mode!r}. Expected 'inverse_dt_overlap', 'inverse_dt', or 'uniform'."
        )
    mean_w = float(np.mean(w))
    return w / mean_w if mean_w > 0 else np.ones(n, dtype=np.float64)


def _fit_with_optional_weight(
    estimator: Any,
    X: np.ndarray,
    y: np.ndarray,
    sample_weight: Optional[np.ndarray],
) -> Any:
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


def _compute_hmz_predictions(
    c_init: np.ndarray,
    w_init: np.ndarray,
    dt: np.ndarray,
    lrr_c: np.ndarray,
    w_floor: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    CMZ-style Historical Migration Envelope (HMZ) baseline (Rapp & Abbe, 2003;
    Lagasse et al., 2004): extrapolates strictly causal historical LRR trend with
    constant channel width.
    """
    c_pred = c_init + lrr_c * dt
    w_pred = np.maximum(w_floor, w_init)
    return c_pred, w_pred


def _compute_latest_historical_lrr(morph_res: Dict[str, Any]) -> np.ndarray:
    """Computes strictly historical OLS centerline migration rate (m/yr) per transect."""
    p_c = morph_res["p_center"]
    years = np.asarray(morph_res["years"], dtype=np.float64)
    c_mat = p_c.to_numpy(dtype=np.float64)
    lrr, _ = _vectorized_ols_slope_and_r2(c_mat, years, compute_r2=False)
    return lrr


def _fit_blocked_ridge(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    sw_tr: Optional[np.ndarray],
    group_ids: Optional[np.ndarray] = None,
    alphas: Sequence[float] = (1.0, 10.0, 100.0, 500.0),
) -> Any:
    """Selects Ridge alpha using spatial-block holdout CV instead of i.i.d. GCV."""
    from sklearn.linear_model import Ridge

    n = len(X_tr)
    if n < 12 or group_ids is None:
        m = Ridge(alpha=10.0)
        _fit_with_optional_weight(m, X_tr, y_tr, sw_tr)
        return m

    uniq_g = np.unique(group_ids)
    if len(uniq_g) < 3:
        m = Ridge(alpha=10.0)
        _fit_with_optional_weight(m, X_tr, y_tr, sw_tr)
        return m

    # Contiguous block folds on sorted group_ids (TransectIDs)
    k_folds = min(4, len(uniq_g))
    edges = np.linspace(0, len(uniq_g), k_folds + 1, dtype=int)
    best_alpha = 10.0
    best_mse = float("inf")
    for alpha in alphas:
        mses: List[float] = []
        for f_idx in range(k_folds):
            val_groups = set(uniq_g[edges[f_idx] : edges[f_idx + 1]].tolist())
            va_m = np.isin(group_ids, list(val_groups))
            tr_m = ~va_m
            if tr_m.sum() < 4 or va_m.sum() < 1:
                continue
            reg = Ridge(alpha=float(alpha))
            _fit_with_optional_weight(reg, X_tr[tr_m], y_tr[tr_m], sw_tr[tr_m] if sw_tr is not None else None)
            pred = reg.predict(X_tr[va_m])
            mses.append(float(np.mean((y_tr[va_m] - pred) ** 2)))
        if mses:
            mean_mse = float(np.mean(mses))
            if mean_mse < best_mse:
                best_mse = mean_mse
                best_alpha = float(alpha)

    model = Ridge(alpha=best_alpha)
    _fit_with_optional_weight(model, X_tr, y_tr, sw_tr)
    return model


def _build_mlp_estimator(n_tr: int) -> Any:
    """Builds a well-conditioned MLPRegressor with zero ConvergenceWarnings across sample sizes."""
    from sklearn.compose import TransformedTargetRegressor
    from sklearn.neural_network import MLPRegressor
    from sklearn.preprocessing import StandardScaler

    if n_tr < 150:
        layers = (16,) if n_tr < 60 else (32, 16)
        mlp = MLPRegressor(
            hidden_layer_sizes=layers,
            alpha=2.0,
            solver="lbfgs",
            max_iter=1500,
            tol=1e-2,
            random_state=42,
        )
    else:
        mlp = MLPRegressor(
            hidden_layer_sizes=(64, 32),
            alpha=1.0,
            solver="adam",
            learning_rate_init=1e-3,
            max_iter=600,
            tol=1e-3,
            early_stopping=False,
            random_state=42,
        )
    return TransformedTargetRegressor(regressor=mlp, transformer=StandardScaler())


def _compute_polygon_iou_single(
    pts_tl: np.ndarray,
    pts_tr: np.ndarray,
    pts_pl: np.ndarray,
    pts_pr: np.ndarray,
    tids: np.ndarray,
) -> float:
    if len(tids) < 2:
        return 0.0
    order = np.argsort(tids.astype(np.int64))
    tl = [tuple(pts_tl[k]) for k in order]
    tr = [tuple(pts_tr[k]) for k in order]
    pl = [tuple(pts_pl[k]) for k in order]
    pr = [tuple(pts_pr[k]) for k in order]
    try:
        g_true = _extract_valid_polygon(Polygon(tl + tr[::-1]))
        g_pred = _extract_valid_polygon(Polygon(pl + pr[::-1]))
        if g_true.is_empty or g_pred.is_empty:
            return 0.0
        union_area = float(g_true.union(g_pred).area)
        if union_area > 0.0:
            return float(g_true.intersection(g_pred).area / union_area)
    except Exception:
        return 0.0
    return 0.0


def _compute_bilateral_metrics(
    c_true: np.ndarray,
    w_true: np.ndarray,
    c_pred: np.ndarray,
    w_pred: np.ndarray,
    tids: Sequence[int],
    t_data: Dict[int, Dict[str, Any]],
    epochs: Optional[Sequence[Any]] = None,
) -> Dict[str, float]:
    """
    Computes bilateral Left+Right bank errors, exact Hausdorff, O(N log N) `cKDTree`
    Modified Hausdorff (Dubuisson & Jain, 1994), and per-epoch Channel Polygon IoU.
    """
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

    c_true = np.asarray(c_true, dtype=np.float64)
    w_true = np.asarray(w_true, dtype=np.float64)
    c_pred = np.asarray(c_pred, dtype=np.float64)
    w_pred = np.asarray(w_pred, dtype=np.float64)
    tids_arr = np.asarray(tids, dtype=np.int64)

    valid = np.isfinite(c_true) & np.isfinite(w_true) & np.isfinite(c_pred) & np.isfinite(w_pred)
    if not np.any(valid):
        return {
            "Centerline_RMSE_m": float("nan"),
            "Centerline_MAE_m": float("nan"),
            "Centerline_R2": float("nan"),
            "Width_RMSE_m": float("nan"),
            "Width_MAE_m": float("nan"),
            "Width_R2": float("nan"),
            "Bankline_Mean_Error_m": float("nan"),
            "Left_Bank_RMSE_m": float("nan"),
            "Right_Bank_RMSE_m": float("nan"),
            "Hausdorff_Distance_m": float("nan"),
            "Modified_Hausdorff_m": float("nan"),
            "Polygon_IoU": float("nan"),
        }

    c_true = c_true[valid]
    w_true = w_true[valid]
    c_pred = c_pred[valid]
    w_pred = w_pred[valid]
    tids_v = tids_arr[valid]
    ep_v = np.asarray(epochs)[valid] if epochs is not None else None

    rmse_c = math.sqrt(mean_squared_error(c_true, c_pred))
    mae_c = float(mean_absolute_error(c_true, c_pred))
    r2_c = float(r2_score(c_true, c_pred)) if len(c_true) > 1 and np.ptp(c_true) > 1e-12 else 0.0
    rmse_w = math.sqrt(mean_squared_error(w_true, w_pred))
    mae_w = float(mean_absolute_error(w_true, w_pred))
    r2_w = float(r2_score(w_true, w_pred)) if len(w_true) > 1 and np.ptp(w_true) > 1e-12 else 0.0

    ox = np.array([float(t_data[int(t)]["origin_x"]) for t in tids_v], dtype=np.float64)
    oy = np.array([float(t_data[int(t)]["origin_y"]) for t in tids_v], dtype=np.float64)
    ux = np.array([float(t_data[int(t)]["ux"]) for t in tids_v], dtype=np.float64)
    uy = np.array([float(t_data[int(t)]["uy"]) for t in tids_v], dtype=np.float64)

    dl_t = c_true + 0.5 * w_true
    dl_p = c_pred + 0.5 * w_pred
    dr_t = c_true - 0.5 * w_true
    dr_p = c_pred - 0.5 * w_pred

    pts_true_l = np.column_stack([ox + dl_t * ux, oy + dl_t * uy])
    pts_pred_l = np.column_stack([ox + dl_p * ux, oy + dl_p * uy])
    pts_true_r = np.column_stack([ox + dr_t * ux, oy + dr_t * uy])
    pts_pred_r = np.column_stack([ox + dr_p * ux, oy + dr_p * uy])

    err_l = np.hypot(pts_pred_l[:, 0] - pts_true_l[:, 0], pts_pred_l[:, 1] - pts_true_l[:, 1])
    err_r = np.hypot(pts_pred_r[:, 0] - pts_true_r[:, 0], pts_pred_r[:, 1] - pts_true_r[:, 1])
    mean_bank_err = float(0.5 * (np.mean(err_l) + np.mean(err_r)))
    rmse_bank_l = math.sqrt(float(np.mean(err_l ** 2)))
    rmse_bank_r = math.sqrt(float(np.mean(err_r ** 2)))

    # O(N log N) cKDTree for BOTH Exact Hausdorff and Modified Hausdorff (eliminates >112 GB OOM!)
    tree_tl = cKDTree(pts_true_l)
    tree_pl = cKDTree(pts_pred_l)
    dl_pt = tree_tl.query(pts_pred_l, k=1)[0]
    dl_tp = tree_pl.query(pts_true_l, k=1)[0]
    hd_l = max(float(np.max(dl_pt)), float(np.max(dl_tp)))
    mhd_l = max(float(np.mean(dl_pt)), float(np.mean(dl_tp)))

    tree_tr = cKDTree(pts_true_r)
    tree_pr = cKDTree(pts_pred_r)
    dr_pt = tree_tr.query(pts_pred_r, k=1)[0]
    dr_tp = tree_pr.query(pts_true_r, k=1)[0]
    hd_r = max(float(np.max(dr_pt)), float(np.max(dr_tp)))
    mhd_r = max(float(np.mean(dr_pt)), float(np.mean(dr_tp)))

    hausdorff_bilateral = max(hd_l, hd_r)
    mhd_bilateral = 0.5 * (mhd_l + mhd_r)

    # Per-epoch Polygon IoU to avoid concatenating duplicate TransectIDs into self-intersecting rings
    poly_iou = 0.0
    if ep_v is not None and len(np.unique(ep_v)) > 1:
        ious: List[float] = []
        for ep_val in np.unique(ep_v):
            em = ep_v == ep_val
            if int(np.sum(em)) < 2:
                continue
            sub_tids = tids_v[em]
            # Deduplicate any repeated TransectID within an epoch deterministically
            _, uniq_idx = np.unique(sub_tids, return_index=True)
            if len(uniq_idx) < 2:
                continue
            sel = np.flatnonzero(em)[uniq_idx]
            ious.append(
                _compute_polygon_iou_single(
                    pts_true_l[sel], pts_true_r[sel], pts_pred_l[sel], pts_pred_r[sel], tids_v[sel]
                )
            )
        poly_iou = float(np.mean(ious)) if ious else 0.0
    else:
        _, uniq_idx = np.unique(tids_v, return_index=True)
        if len(uniq_idx) >= 2:
            poly_iou = _compute_polygon_iou_single(
                pts_true_l[uniq_idx],
                pts_true_r[uniq_idx],
                pts_pred_l[uniq_idx],
                pts_pred_r[uniq_idx],
                tids_v[uniq_idx],
            )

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


def _get_uncy_series(morph_data_res: Dict[str, Any], tid: int, years_seq: Sequence[Any]) -> List[float]:
    """Returns per-epoch centerline measurement variance `R_C = sigma_C^2` (m^2)."""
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
        out.append(max(0.25, u * u))
    return out


def _fit_cqr_calibrator(
    X_all: np.ndarray,
    y_c_all: np.ndarray,
    y_w_err_all: Optional[np.ndarray],
    tids_all: np.ndarray,
    dt_all: np.ndarray,
    t1_all: np.ndarray,
    t2_all: np.ndarray,
    sorted_tids: Sequence[int],
    sample_weights: Optional[np.ndarray] = None,
    n_blocks: int = 4,
    spatial_buffer_transects: int = 5,
    *,
    compute_width_residuals: bool = False,
) -> Dict[str, Any]:
    """
    Fits non-exchangeable, horizon-aware Conformalized Quantile Regression (CQR)
    strictly on **non-overlapping out-of-time & spatially buffered** residuals
    (Romano et al., 2019; Barber et al., 2023; Xu & Xie, 2021/2023).

    - Enforces `t1_all >= t_cut_cal` and `t2_all > t_cut_cal` when splitting
      temporally so zero calibration pairs span the train/cal cut.
    - When `compute_width_residuals=True`, fits blocked OOF width models so
      `sigma_w_cal` reflects true width residuals `W - W_hat` (not raw `dW`).
    - Evaluates matched-weighted AND unweighted strictly out-of-sample (leave-one-
      spatial-block-out) coverage & Winkler scores for centerline (`dC`) and
      banklines (`d_L`, `d_R`), benchmarked against `Empirical_Quantile_Null`.
    - Logs empirical `Cov(dC, dW)` and unilateral-erosion asymmetry factor.
    - Never fabricates 0.68 / 0.95 coverage when `n < 8` or `n_cal < 8` (emits NaN + warning).
    """
    from sklearn.ensemble import HistGradientBoostingRegressor

    n = len(X_all)
    dt_max_all = max(1.0, float(np.max(dt_all))) if n > 0 else 4.0
    if n < 8:
        logger.warning(
            "CQR calibration skipped: only %d sample(s) (< 8). Emitting NaN coverage metrics.", n
        )
        scale_fb = max(1.0, float(np.std(y_c_all)) if n > 1 else 10.0)
        return {
            "fitted": False,
            "dt_cal_max": dt_max_all,
            "strict_cal_dt_max": float("nan"),
            "q68_adj": scale_fb,
            "q95_adj": 1.96 * scale_fb,
            "horizon_bins": [],
            "sigma_w_cal": 0.0,
            "sigma_w_source": "skipped_small_n",
            "coverage_68": float("nan"),
            "coverage_95": float("nan"),
            "coverage_68_weighted": float("nan"),
            "coverage_95_weighted": float("nan"),
            "coverage_68_unweighted": float("nan"),
            "coverage_95_unweighted": float("nan"),
            "coverage_68_insample": float("nan"),
            "coverage_95_insample": float("nan"),
            "winkler_68": float("nan"),
            "winkler_95": float("nan"),
            "n_cal": 0,
            "n_overlap_pairs": 0,
            "weighted": False,
            "temporal_blocked": False,
            "temporal_strict_nonoverlap": False,
            "empirical_quantile_baseline": {},
            "pi_coverage_rows": [],
            "cov_asymmetry_raw": {},
            "cov_asymmetry_resid": {},
        }

    n_t = len(sorted_tids)
    eff_blocks = min(n_blocks, max(2, n_t // 4))
    tid_to_pos = {int(tid): idx for idx, tid in enumerate(sorted_tids)}
    pos_arr = np.array([tid_to_pos.get(int(t), 0) for t in tids_all], dtype=np.int64)
    block_edges = np.linspace(0, n_t, eff_blocks + 1, dtype=int)
    buf = max(0, int(spatial_buffer_transects)) if n_t >= 25 else max(0, min(int(spatial_buffer_transects), n_t // 8))

    # Strict temporal split: hold out latest epoch window with t1 >= t_cut_cal when >= 4 unique t2 exist
    uniq_t2 = np.sort(np.unique(t2_all))
    use_temporal_cal = len(uniq_t2) >= 4
    t_cut_cal = float(uniq_t2[max(1, int(math.floor(0.7 * len(uniq_t2))) - 1)]) if use_temporal_cal else float("inf")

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
            early_stopping=False,
            random_state=42,
        )

    def _make_w_median_model(n_tr: int) -> HistGradientBoostingRegressor:
        """Conditional median width regressor (L1 ``loss='absolute_error'``)."""
        min_leaf = min(25, max(2, n_tr // 10))
        return HistGradientBoostingRegressor(
            loss="absolute_error",
            learning_rate=0.06,
            max_iter=120,
            max_leaf_nodes=15,
            min_samples_leaf=min_leaf,
            l2_regularization=5.0,
            early_stopping=False,
            random_state=42,
        )

    _make_w_mean_model = _make_w_median_model  # backward-compatible internal alias

    y_w_arr_in = (
        np.asarray(y_w_err_all, dtype=np.float64)
        if (y_w_err_all is not None and len(y_w_err_all) == n)
        else None
    )
    do_w_resid = bool(compute_width_residuals and y_w_arr_in is not None)
    oof_preds: Dict[float, np.ndarray] = {tau: np.full(n, np.nan, dtype=np.float64) for tau in taus}
    oof_w_hat = np.full(n, np.nan, dtype=np.float64)
    oof_block_id = np.full(n, -1, dtype=np.int32)
    block_slices: List[Tuple[int, np.ndarray, np.ndarray, np.ndarray, Optional[np.ndarray], Optional[np.ndarray], np.ndarray]] = []
    for b in range(eff_blocks):
        i0, i1 = int(block_edges[b]), int(block_edges[b + 1])
        if i1 <= i0:
            continue
        in_block = (pos_arr >= i0) & (pos_arr < i1)
        in_buf = (pos_arr >= max(0, i0 - buf)) & (pos_arr < min(n_t, i1 + buf))
        if use_temporal_cal:
            # STRICT non-overlapping temporal cut: ZERO calibration pairs span across t_cut_cal
            cal_mask = in_block & (t1_all >= t_cut_cal) & (t2_all > t_cut_cal)
            tr_mask = (~in_buf) & (t2_all <= t_cut_cal)
            if tr_mask.sum() < 4:
                tr_mask = (~in_block) & (t2_all <= t_cut_cal)
        else:
            cal_mask = in_block
            tr_mask = ~in_buf
            if tr_mask.sum() < 4:
                tr_mask = ~in_block
        if tr_mask.sum() < 4 or cal_mask.sum() < 1:
            continue
        X_tr_b = X_all[tr_mask]
        y_tr_b = y_c_all[tr_mask]
        yw_tr_b = y_w_arr_in[tr_mask] if do_w_resid and y_w_arr_in is not None else None
        sw_tr_b = sample_weights[tr_mask] if sample_weights is not None else None
        X_ca_b = X_all[cal_mask]
        block_slices.append((b, cal_mask, X_tr_b, y_tr_b, yw_tr_b, sw_tr_b, X_ca_b))

    temporal_strict_nonoverlap = bool(use_temporal_cal)
    if block_slices:
        cqr_jobs = [(bi, tau) for bi in range(len(block_slices)) for tau in taus]
        plan_blk = compute_analytics_worker_plan(n_tasks=1, n_rows=n, mode="ml_cv")

        def _fit_block_tau(job: Tuple[int, float]) -> Tuple[int, float, np.ndarray]:
            bi, tau = job
            _, _, X_tr_b, y_tr_b, _, sw_tr_b, X_ca_b = block_slices[bi]
            qm = _make_q_model(tau, len(X_tr_b))
            _fit_with_optional_weight(qm, X_tr_b, y_tr_b, sw_tr_b)
            return bi, tau, qm.predict(X_ca_b)

        with scoped_thread_limits(plan_blk.inner_threads):
            # Serial under capped OMP threads avoids Windows/Conda dual-OpenMP deadlock.
            blk_results = [_fit_block_tau(j) for j in cqr_jobs]
            if do_w_resid:
                for bi in range(len(block_slices)):
                    _, cal_m, X_tr_b, _, yw_tr_b, sw_tr_b, X_ca_b = block_slices[bi]
                    if yw_tr_b is not None:
                        ok_w = np.isfinite(yw_tr_b)
                        if int(ok_w.sum()) >= 4:
                            wm = _make_w_median_model(int(ok_w.sum()))
                            sw_w = sw_tr_b[ok_w] if sw_tr_b is not None else None
                            _fit_with_optional_weight(wm, X_tr_b[ok_w], yw_tr_b[ok_w], sw_w)
                            oof_w_hat[cal_m] = wm.predict(X_ca_b)

        for bi, tau, preds in blk_results:
            cal_m = block_slices[bi][1]
            oof_preds[tau][cal_m] = preds
            oof_block_id[cal_m] = block_slices[bi][0]

    valid_cal = np.isfinite(oof_preds[0.025]) & np.isfinite(oof_preds[0.975])
    if valid_cal.sum() < 8:
        # Strict chronological fallback (never random i.i.d. split)
        order_t = np.argsort(t2_all, kind="mergesort")
        split_k = max(4, int(0.7 * n))
        if split_k < n:
            tr_idx = order_t[:split_k]
            ca_idx = order_t[split_k:]
            t2_tr_max = float(np.max(t2_all[tr_idx]))
            ca_strict = ca_idx[t1_all[ca_idx] >= t2_tr_max]
            if len(ca_strict) >= 4:
                use_ca = ca_strict
                t_cut_cal = t2_tr_max
                temporal_strict_nonoverlap = True
            else:
                use_ca = ca_idx
                t_cut_cal = t2_tr_max
                temporal_strict_nonoverlap = False
            X_tr_fb = X_all[tr_idx]
            y_tr_fb = y_c_all[tr_idx]
            sw_tr_fb = sample_weights[tr_idx] if sample_weights is not None else None
            X_ca_fb = X_all[use_ca]
            plan_fb = compute_analytics_worker_plan(n_tasks=1, n_rows=len(X_tr_fb), mode="ml_cv")

            def _fit_fb_tau(tau: float) -> Tuple[float, np.ndarray]:
                qm = _make_q_model(tau, len(X_tr_fb))
                _fit_with_optional_weight(qm, X_tr_fb, y_tr_fb, sw_tr_fb)
                return tau, qm.predict(X_ca_fb)

            with scoped_thread_limits(plan_fb.inner_threads):
                fb_results = [_fit_fb_tau(tau) for tau in taus]
                if do_w_resid and y_w_arr_in is not None:
                    yw_tr_fb = y_w_arr_in[tr_idx]
                    ok_w = np.isfinite(yw_tr_fb)
                    if int(ok_w.sum()) >= 4:
                        wm = _make_w_median_model(int(ok_w.sum()))
                        sw_w = sw_tr_fb[ok_w] if sw_tr_fb is not None else None
                        _fit_with_optional_weight(wm, X_tr_fb[ok_w], yw_tr_fb[ok_w], sw_w)
                        oof_w_hat[use_ca] = wm.predict(X_ca_fb)
            for tau, preds in fb_results:
                oof_preds[tau][use_ca] = preds
                oof_block_id[use_ca] = np.arange(len(use_ca), dtype=np.int32) % 2
            valid_cal = np.isfinite(oof_preds[0.025]) & np.isfinite(oof_preds[0.975])

    n_cal = int(valid_cal.sum())
    n_overlap_pairs = (
        int(np.sum(t1_all[valid_cal] < t_cut_cal))
        if (use_temporal_cal and math.isfinite(t_cut_cal) and n_cal > 0)
        else 0
    )
    strict_cal_dt_max = float(np.max(dt_all[valid_cal])) if n_cal > 0 else float("nan")

    # Compute residual width uncertainty (W - W_hat) when available
    sigma_w_cal = 0.0
    sigma_w_source = "none"
    w_cal_arr: Optional[np.ndarray] = None
    w_hat_cal: Optional[np.ndarray] = None
    w_raw_cal: Optional[np.ndarray] = None
    if y_w_arr_in is not None:
        if n_cal > 0:
            w_raw_cal = y_w_arr_in[valid_cal]
            if do_w_resid and np.any(np.isfinite(oof_w_hat[valid_cal])):
                w_hat_cal = np.where(np.isfinite(oof_w_hat[valid_cal]), oof_w_hat[valid_cal], 0.0)
                w_cal_arr = w_raw_cal - w_hat_cal
                sigma_w_source = "oof_width_residual"
            else:
                w_hat_cal = np.zeros_like(w_raw_cal)
                w_cal_arr = w_raw_cal
                sigma_w_source = "provided_y_w_err"
            w_valid = w_cal_arr[np.isfinite(w_cal_arr)]
        else:
            w_valid = y_w_arr_in[np.isfinite(y_w_arr_in)]
            sigma_w_source = "provided_y_w_err"
        if len(w_valid) > 1:
            sigma_w_cal = float(np.std(w_valid))

    def _build_dt_bins(dt_vec: np.ndarray) -> List[Tuple[str, float, float, np.ndarray]]:
        m_len = len(dt_vec)
        uniq_d = np.sort(np.unique(dt_vec))
        bins: List[Tuple[str, float, float, np.ndarray]] = []
        if len(uniq_d) < 2 or m_len < 24:
            return bins
        short_mask = dt_vec <= 1.25
        rest_mask = ~short_mask
        if int(short_mask.sum()) >= 8 and int(rest_mask.sum()) >= 8:
            lo_s, hi_s = float(np.min(dt_vec[short_mask])), float(np.max(dt_vec[short_mask]))
            bins.append((f"dt={lo_s:.0f}yr" if abs(hi_s - lo_s) < 0.25 else f"dt={lo_s:.1f}-{hi_s:.1f}yr", lo_s, hi_s, short_mask))
            rest_dt = dt_vec[rest_mask]
            n_rest_bins = min(3, max(1, int(rest_mask.sum()) // 16))
            if len(np.unique(rest_dt)) >= 2 and n_rest_bins >= 2:
                r_edges = np.quantile(rest_dt, np.linspace(0.0, 1.0, n_rest_bins + 1))
                for bi in range(n_rest_bins):
                    lo, hi = float(r_edges[bi]), float(r_edges[bi + 1])
                    bm = rest_mask & (dt_vec >= lo) & (dt_vec <= hi if bi == n_rest_bins - 1 else dt_vec < hi)
                    if int(bm.sum()) >= 8:
                        bins.append((f"dt={lo:.0f}-{hi:.0f}yr", lo, hi, bm))
            else:
                lo_r, hi_r = float(np.min(rest_dt)), float(np.max(rest_dt))
                bins.append((f"dt={lo_r:.0f}-{hi_r:.0f}yr", lo_r, hi_r, rest_mask))
        else:
            n_bins = min(3, max(2, m_len // 16))
            edges = np.quantile(dt_vec, np.linspace(0.0, 1.0, n_bins + 1))
            for bi in range(n_bins):
                lo, hi = float(edges[bi]), float(edges[bi + 1])
                bm = (dt_vec >= lo) & (dt_vec <= hi if bi == n_bins - 1 else dt_vec < hi)
                if int(bm.sum()) >= 8:
                    bins.append((f"dt={lo:.0f}-{hi:.0f}yr", lo, hi, bm))
        return bins

    horizon_bins: List[Dict[str, float]] = []
    pi_coverage_rows: List[Dict[str, Any]] = []
    emp_baseline_summary: Dict[str, Any] = {}
    cov_asym_raw: Dict[str, float] = {}
    cov_asym_resid: Dict[str, float] = {}
    cov_68_in = cov_95_in = float("nan")
    cov_68_w = cov_95_w = cov_68_u = cov_95_u = float("nan")
    winkler_68_c = winkler_95_c = float("nan")
    bank_metrics: Dict[str, float] = {}

    if n_cal >= 8:
        yc_cal = y_c_all[valid_cal]
        dt_cal = dt_all[valid_cal]
        sw_cal = sample_weights[valid_cal] if sample_weights is not None else None
        blk_cal = oof_block_id[valid_cal]
        q_mat = np.sort(
            np.column_stack([oof_preds[tau][valid_cal] for tau in taus]),
            axis=1,
        )
        e95 = np.maximum(q_mat[:, 0] - yc_cal, yc_cal - q_mat[:, 4])
        e68 = np.maximum(q_mat[:, 1] - yc_cal, yc_cal - q_mat[:, 3])
        q95_adj = _weighted_conformal_quantile(e95, alpha=0.05, weights=sw_cal)
        q68_adj = _weighted_conformal_quantile(e68, alpha=0.32, weights=sw_cal)
        in_95_in = (yc_cal >= (q_mat[:, 0] - q95_adj)) & (yc_cal <= (q_mat[:, 4] + q95_adj))
        in_68_in = (yc_cal >= (q_mat[:, 1] - q68_adj)) & (yc_cal <= (q_mat[:, 3] + q68_adj))
        cov_95_in = round(float(np.mean(in_95_in)), 4)
        cov_68_in = round(float(np.mean(in_68_in)), 4)

        # Quantify unilateral-erosion Cov(dC, dW) asymmetry on BOTH raw and residual pairs
        if w_raw_cal is not None and w_cal_arr is not None:
            cov_asym_raw = _compute_cov_asymmetry_stats(yc_cal, w_raw_cal)
            cov_asym_resid = _compute_cov_asymmetry_stats(yc_cal - q_mat[:, 2], w_cal_arr)
            logger.info(
                "CQR unilateral asymmetry (%s, n_cal=%d, overlap=%d): "
                "raw Cov(dC,dW)=%.1f Corr=%.3f asym_ratio=%.3f | "
                "resid Cov(eC,eW)=%.1f Corr=%.3f asym_ratio=%.3f sigma_w_resid=%.1f m",
                sigma_w_source,
                n_cal,
                n_overlap_pairs,
                cov_asym_raw.get("cov_dc_dw", float("nan")),
                cov_asym_raw.get("corr_dc_dw", float("nan")),
                cov_asym_raw.get("asymmetry_ratio", float("nan")),
                cov_asym_resid.get("cov_dc_dw", float("nan")),
                cov_asym_resid.get("corr_dc_dw", float("nan")),
                cov_asym_resid.get("asymmetry_ratio", float("nan")),
                sigma_w_cal,
            )

        # Build horizon-stratified bins for production CQR adjustments (monotone isotonic)
        raw_bin_specs = _build_dt_bins(dt_cal)
        for _, lo, hi, bm in raw_bin_specs:
            sw_b = sw_cal[bm] if sw_cal is not None else None
            q68_raw = _weighted_conformal_quantile(e68[bm], alpha=0.32, weights=sw_b)
            q95_raw = _weighted_conformal_quantile(e95[bm], alpha=0.05, weights=sw_b)
            if w_cal_arr is not None:
                wb = w_cal_arr[bm]
                wb = wb[np.isfinite(wb)]
                # Note: unweighted population SD (ddof=0) per horizon bin; q68/q95 use inverse_dt_overlap weights.
                sw_bin_raw = float(np.std(wb)) if len(wb) > 1 else sigma_w_cal
            else:
                sw_bin_raw = sigma_w_cal
            horizon_bins.append({
                "dt_lo": lo,
                "dt_hi": hi,
                "dt_ref": max(1.0, float(np.median(dt_cal[bm]))),
                "q68_adj_raw": float(q68_raw),
                "q95_adj_raw": float(q95_raw),
                "sigma_w_cal_raw": float(sw_bin_raw),
                "q68_adj": float(q68_raw),
                "q95_adj": float(q95_raw),
                "sigma_w_cal": float(sw_bin_raw),
                "n": int(bm.sum()),
            })
        horizon_bins.sort(key=lambda b: (b["dt_ref"], b["dt_lo"]))
        run_q68 = -float("inf")
        run_q95 = -float("inf")
        run_sw = -float("inf")
        for b in horizon_bins:
            if math.isfinite(b["q68_adj"]):
                run_q68 = max(run_q68, b["q68_adj"])
                b["q68_adj"] = run_q68
            if math.isfinite(b["q95_adj"]):
                run_q95 = max(run_q95, b["q95_adj"])
                b["q95_adj"] = run_q95
            if math.isfinite(b["sigma_w_cal"]):
                run_sw = max(run_sw, b["sigma_w_cal"])
                b["sigma_w_cal"] = run_sw

        # Strictly out-of-sample leave-one-spatial-block-out evaluation inside valid_cal
        # for BOTH CQR (Eq. 6 half-widths) and Empirical_Quantile_Null (non-ML zero-centered).
        uniq_blks = sorted(np.unique(blk_cal).tolist())
        if len(uniq_blks) < 2:
            blk_eval = np.arange(n_cal, dtype=np.int32) % 2
            uniq_blks = [0, 1]
        else:
            blk_eval = blk_cal

        cqr_c_lo68 = np.full(n_cal, np.nan)
        cqr_c_hi68 = np.full(n_cal, np.nan)
        cqr_c_lo95 = np.full(n_cal, np.nan)
        cqr_c_hi95 = np.full(n_cal, np.nan)
        emp_c_hw68 = np.full(n_cal, np.nan)
        emp_c_hw95 = np.full(n_cal, np.nan)

        has_bank = (w_raw_cal is not None) and (w_hat_cal is not None) and (w_cal_arr is not None)
        if has_bank:
            dl_true = yc_cal + 0.5 * w_raw_cal
            dr_true = yc_cal - 0.5 * w_raw_cal
            dl_ctr = q_mat[:, 2] + 0.5 * w_hat_cal
            dr_ctr = q_mat[:, 2] - 0.5 * w_hat_cal
            cqr_b_hw68 = np.full(n_cal, np.nan)
            cqr_b_hw95 = np.full(n_cal, np.nan)
            emp_dl_hw68 = np.full(n_cal, np.nan)
            emp_dl_hw95 = np.full(n_cal, np.nan)
            emp_dr_hw68 = np.full(n_cal, np.nan)
            emp_dr_hw95 = np.full(n_cal, np.nan)
        else:
            dl_true = dr_true = dl_ctr = dr_ctr = None
            cqr_b_hw68 = cqr_b_hw95 = emp_dl_hw68 = emp_dl_hw95 = emp_dr_hw68 = emp_dr_hw95 = None

        for ub in uniq_blks:
            te_m = blk_eval == ub
            tr_m = ~te_m
            if int(tr_m.sum()) < 4 or int(te_m.sum()) < 1:
                continue
            sw_tr_c = sw_cal[tr_m] if sw_cal is not None else None
            # Global fallback conformal & empirical quantiles from held-in blocks
            q68_g = _weighted_conformal_quantile(e68[tr_m], alpha=0.32, weights=sw_tr_c)
            q95_g = _weighted_conformal_quantile(e95[tr_m], alpha=0.05, weights=sw_tr_c)
            emp_c68_g = _weighted_conformal_quantile(np.abs(yc_cal[tr_m]), alpha=0.32, weights=sw_tr_c)
            emp_c95_g = _weighted_conformal_quantile(np.abs(yc_cal[tr_m]), alpha=0.05, weights=sw_tr_c)
            sw_res_g = float(np.nanstd(w_cal_arr[tr_m])) if (has_bank and w_cal_arr is not None and int(np.isfinite(w_cal_arr[tr_m]).sum()) > 1) else sigma_w_cal
            if has_bank and dl_true is not None and dr_true is not None:
                emp_dl68_g = _weighted_conformal_quantile(np.abs(dl_true[tr_m]), alpha=0.32, weights=sw_tr_c)
                emp_dl95_g = _weighted_conformal_quantile(np.abs(dl_true[tr_m]), alpha=0.05, weights=sw_tr_c)
                emp_dr68_g = _weighted_conformal_quantile(np.abs(dr_true[tr_m]), alpha=0.32, weights=sw_tr_c)
                emp_dr95_g = _weighted_conformal_quantile(np.abs(dr_true[tr_m]), alpha=0.05, weights=sw_tr_c)
            else:
                emp_dl68_g = emp_dl95_g = emp_dr68_g = emp_dr95_g = float("nan")

            # Vectorized per-(block, horizon_bin) conformal & empirical quantiles (O(K log N), never per-row!)
            bin_specs_eval: List[Tuple[np.ndarray, np.ndarray]] = []
            if raw_bin_specs:
                matched_any = np.zeros(n_cal, dtype=bool)
                for _, _, _, bm_all in raw_bin_specs:
                    te_bm = te_m & bm_all
                    if np.any(te_bm):
                        tr_bm = tr_m & bm_all
                        bin_specs_eval.append((te_bm, tr_bm if int(tr_bm.sum()) >= 8 else tr_m))
                        matched_any |= te_bm
                leftover = te_m & (~matched_any)
                if np.any(leftover):
                    bin_specs_eval.append((leftover, tr_m))
            else:
                bin_specs_eval.append((te_m, tr_m))

            for te_bm, use_m in bin_specs_eval:
                sw_u = sw_cal[use_m] if sw_cal is not None else None
                if use_m is tr_m:
                    q68_i, q95_i = q68_g, q95_g
                    emp_c68_i, emp_c95_i = emp_c68_g, emp_c95_g
                    sw_res_i = sw_res_g
                    e_dl68, e_dl95, e_dr68, e_dr95 = emp_dl68_g, emp_dl95_g, emp_dr68_g, emp_dr95_g
                else:
                    q68_i = _weighted_conformal_quantile(e68[use_m], alpha=0.32, weights=sw_u)
                    q95_i = _weighted_conformal_quantile(e95[use_m], alpha=0.05, weights=sw_u)
                    emp_c68_i = _weighted_conformal_quantile(np.abs(yc_cal[use_m]), alpha=0.32, weights=sw_u)
                    emp_c95_i = _weighted_conformal_quantile(np.abs(yc_cal[use_m]), alpha=0.05, weights=sw_u)
                    sw_res_i = (
                        float(np.nanstd(w_cal_arr[use_m]))
                        if (has_bank and w_cal_arr is not None and int(np.isfinite(w_cal_arr[use_m]).sum()) > 1)
                        else sw_res_g
                    )
                    if has_bank and dl_true is not None and dr_true is not None:
                        e_dl68 = _weighted_conformal_quantile(np.abs(dl_true[use_m]), alpha=0.32, weights=sw_u)
                        e_dl95 = _weighted_conformal_quantile(np.abs(dl_true[use_m]), alpha=0.05, weights=sw_u)
                        e_dr68 = _weighted_conformal_quantile(np.abs(dr_true[use_m]), alpha=0.32, weights=sw_u)
                        e_dr95 = _weighted_conformal_quantile(np.abs(dr_true[use_m]), alpha=0.05, weights=sw_u)
                    else:
                        e_dl68 = e_dl95 = e_dr68 = e_dr95 = float("nan")

                cqr_c_lo68[te_bm] = q_mat[te_bm, 1] - q68_i
                cqr_c_hi68[te_bm] = q_mat[te_bm, 3] + q68_i
                cqr_c_lo95[te_bm] = q_mat[te_bm, 0] - q95_i
                cqr_c_hi95[te_bm] = q_mat[te_bm, 4] + q95_i
                emp_c_hw68[te_bm] = emp_c68_i
                emp_c_hw95[te_bm] = emp_c95_i
                if has_bank and cqr_b_hw68 is not None and cqr_b_hw95 is not None:
                    raw_c68_v = np.maximum(1.0, 0.5 * (q_mat[te_bm, 3] - q_mat[te_bm, 1]) + q68_i)
                    raw_c95_v = np.maximum(2.0, 0.5 * (q_mat[te_bm, 4] - q_mat[te_bm, 0]) + q95_i)
                    bh68_v = np.hypot(raw_c68_v, 0.5 * sw_res_i)
                    bh95_v = np.maximum(bh68_v * 1.25, np.hypot(raw_c95_v, 0.5 * 1.96 * sw_res_i))
                    cqr_b_hw68[te_bm] = bh68_v
                    cqr_b_hw95[te_bm] = bh95_v
                    emp_dl_hw68[te_bm] = e_dl68
                    emp_dl_hw95[te_bm] = e_dl95
                    emp_dr_hw68[te_bm] = e_dr68
                    emp_dr_hw95[te_bm] = e_dr95

        # Compute pooled & dt-stratified OOS summary rows
        eval_slices: List[Tuple[str, np.ndarray]] = [("All_StrictOOS", np.isfinite(cqr_c_lo68))]
        for label_b, _, _, bm_b in raw_bin_specs:
            eval_slices.append((label_b, bm_b & np.isfinite(cqr_c_lo68)))

        for h_label, sm in eval_slices:
            if int(sm.sum()) < 4:
                continue
            sw_s = sw_cal[sm] if sw_cal is not None else None
            r_cqr_c = _summarize_pi_metrics(
                "Centerline_dC", CQR_MODEL, h_label,
                yc_cal[sm], cqr_c_lo68[sm], cqr_c_hi68[sm], cqr_c_lo95[sm], cqr_c_hi95[sm], sw_s,
            )
            r_emp_c = _summarize_pi_metrics(
                "Centerline_dC", EMPIRICAL_QUANTILE_MODEL, h_label,
                yc_cal[sm], -emp_c_hw68[sm], emp_c_hw68[sm], -emp_c_hw95[sm], emp_c_hw95[sm], sw_s,
            )
            pi_coverage_rows.extend([r_cqr_c, r_emp_c])
            if h_label == "All_StrictOOS":
                cov_68_w = r_cqr_c["Cov68_Weighted"]
                cov_95_w = r_cqr_c["Cov95_Weighted"]
                cov_68_u = r_cqr_c["Cov68_Unweighted"]
                cov_95_u = r_cqr_c["Cov95_Unweighted"]
                winkler_68_c = r_cqr_c["Winkler_68"]
                winkler_95_c = r_cqr_c["Winkler_95"]
                emp_baseline_summary = {
                    "centerline_cov68_weighted": r_emp_c["Cov68_Weighted"],
                    "centerline_cov95_weighted": r_emp_c["Cov95_Weighted"],
                    "centerline_cov68_unweighted": r_emp_c["Cov68_Unweighted"],
                    "centerline_cov95_unweighted": r_emp_c["Cov95_Unweighted"],
                    "centerline_winkler_68": r_emp_c["Winkler_68"],
                    "centerline_winkler_95": r_emp_c["Winkler_95"],
                }
            if has_bank and dl_true is not None and dr_true is not None and dl_ctr is not None and dr_ctr is not None:
                r_cqr_l = _summarize_pi_metrics(
                    "Left_Bank_dL", CQR_MODEL, h_label,
                    dl_true[sm], dl_ctr[sm] - cqr_b_hw68[sm], dl_ctr[sm] + cqr_b_hw68[sm],
                    dl_ctr[sm] - cqr_b_hw95[sm], dl_ctr[sm] + cqr_b_hw95[sm], sw_s,
                )
                r_emp_l = _summarize_pi_metrics(
                    "Left_Bank_dL", EMPIRICAL_QUANTILE_MODEL, h_label,
                    dl_true[sm], -emp_dl_hw68[sm], emp_dl_hw68[sm], -emp_dl_hw95[sm], emp_dl_hw95[sm], sw_s,
                )
                r_cqr_r = _summarize_pi_metrics(
                    "Right_Bank_dR", CQR_MODEL, h_label,
                    dr_true[sm], dr_ctr[sm] - cqr_b_hw68[sm], dr_ctr[sm] + cqr_b_hw68[sm],
                    dr_ctr[sm] - cqr_b_hw95[sm], dr_ctr[sm] + cqr_b_hw95[sm], sw_s,
                )
                r_emp_r = _summarize_pi_metrics(
                    "Right_Bank_dR", EMPIRICAL_QUANTILE_MODEL, h_label,
                    dr_true[sm], -emp_dr_hw68[sm], emp_dr_hw68[sm], -emp_dr_hw95[sm], emp_dr_hw95[sm], sw_s,
                )
                pi_coverage_rows.extend([r_cqr_l, r_emp_l, r_cqr_r, r_emp_r])
                if h_label == "All_StrictOOS":
                    bank_metrics = {
                        "bank_l_coverage_68_weighted": r_cqr_l["Cov68_Weighted"],
                        "bank_l_coverage_95_weighted": r_cqr_l["Cov95_Weighted"],
                        "bank_l_coverage_68_unweighted": r_cqr_l["Cov68_Unweighted"],
                        "bank_l_coverage_95_unweighted": r_cqr_l["Cov95_Unweighted"],
                        "bank_l_winkler_68": r_cqr_l["Winkler_68"],
                        "bank_l_winkler_95": r_cqr_l["Winkler_95"],
                        "bank_r_coverage_68_weighted": r_cqr_r["Cov68_Weighted"],
                        "bank_r_coverage_95_weighted": r_cqr_r["Cov95_Weighted"],
                        "bank_r_coverage_68_unweighted": r_cqr_r["Cov68_Unweighted"],
                        "bank_r_coverage_95_unweighted": r_cqr_r["Cov95_Unweighted"],
                        "bank_r_winkler_68": r_cqr_r["Winkler_68"],
                        "bank_r_winkler_95": r_cqr_r["Winkler_95"],
                    }
                    emp_baseline_summary.update({
                        "bank_l_cov68_weighted": r_emp_l["Cov68_Weighted"],
                        "bank_l_cov95_weighted": r_emp_l["Cov95_Weighted"],
                        "bank_l_winkler_68": r_emp_l["Winkler_68"],
                        "bank_l_winkler_95": r_emp_l["Winkler_95"],
                        "bank_r_cov68_weighted": r_emp_r["Cov68_Weighted"],
                        "bank_r_cov95_weighted": r_emp_r["Cov95_Weighted"],
                        "bank_r_winkler_68": r_emp_r["Winkler_68"],
                        "bank_r_winkler_95": r_emp_r["Winkler_95"],
                    })

        cov_68 = cov_68_w if (sample_weights is not None and math.isfinite(cov_68_w)) else cov_68_u
        cov_95 = cov_95_w if (sample_weights is not None and math.isfinite(cov_95_w)) else cov_95_u
    else:
        logger.warning(
            "Insufficient blocked OOF calibration residuals (n_cal=%d < 8). "
            "Reporting NaN empirical PI coverage instead of fabricated nominal values.",
            n_cal,
        )
        raw_std = max(1.0, float(np.std(y_c_all)) if n > 1 else 10.0)
        q68_adj, q95_adj = raw_std, 1.96 * raw_std
        cov_95, cov_68 = float("nan"), float("nan")

    # Fit final production quantile models on 100% of available samples
    plan_final = compute_analytics_worker_plan(n_tasks=1, n_rows=n, mode="ml_cv")

    def _fit_final_tau(tau: float) -> Tuple[float, HistGradientBoostingRegressor]:
        qm = _make_q_model(tau, n)
        _fit_with_optional_weight(qm, X_all, y_c_all, sample_weights)
        return tau, qm

    with scoped_thread_limits(plan_final.inner_threads):
        final_pairs = [_fit_final_tau(tau) for tau in taus]
    q_models: Dict[float, HistGradientBoostingRegressor] = dict(final_pairs)

    return {
        "fitted": True,
        "q_models": q_models,
        "q68_adj": float(q68_adj) if math.isfinite(q68_adj) else 0.0,
        "q95_adj": float(q95_adj) if math.isfinite(q95_adj) else 0.0,
        "horizon_bins": horizon_bins,
        "sigma_w_cal": float(sigma_w_cal),
        "sigma_w_source": sigma_w_source,
        "coverage_68": cov_68,
        "coverage_95": cov_95,
        "coverage_68_weighted": cov_68_w,
        "coverage_95_weighted": cov_95_w,
        "coverage_68_unweighted": cov_68_u,
        "coverage_95_unweighted": cov_95_u,
        "coverage_68_insample": cov_68_in,
        "coverage_95_insample": cov_95_in,
        "winkler_68": winkler_68_c,
        "winkler_95": winkler_95_c,
        "bank_metrics": bank_metrics,
        "empirical_quantile_baseline": emp_baseline_summary,
        "pi_coverage_rows": pi_coverage_rows,
        "cov_asymmetry_raw": cov_asym_raw,
        "cov_asymmetry_resid": cov_asym_resid,
        "dt_cal_max": dt_max_all,
        "strict_cal_dt_max": strict_cal_dt_max,
        "t_cut_cal": float(t_cut_cal) if math.isfinite(t_cut_cal) else float("nan"),
        "n_cal": n_cal,
        "n_overlap_pairs": int(n_overlap_pairs),
        "weighted": sample_weights is not None,
        "spatial_buffer_transects": int(buf),
        "temporal_blocked": bool(use_temporal_cal),
        "temporal_strict_nonoverlap": bool(temporal_strict_nonoverlap),
    }


def _predict_cqr_halfwidths(
    cqr_state: Dict[str, Any],
    X_fut: np.ndarray,
    dt_fut: float,
    floor_68: float,
    floor_95: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Evaluates rearranged CQR quantile models at `X_fut` using horizon-stratified
    conformal adjustments, combines centerline + width variance for bankline PIs
    (`sqrt(sigma_C^2 + 0.25 * sigma_W^2)`), and propagates diffusive scaling
    `(dt_fut / dt_ref)^0.5` beyond observed calibration spans.
    """
    n = len(X_fut)
    dt_cal_max = max(1.0, float(cqr_state.get("dt_cal_max", 4.0)))
    horizon_scale = math.sqrt(float(dt_fut) / dt_cal_max) if dt_fut > dt_cal_max else 1.0
    eff_floor_68 = floor_68 * horizon_scale
    eff_floor_95 = floor_95 * horizon_scale
    sigma_w = max(0.0, float(cqr_state.get("sigma_w_cal", 0.0)))

    # Select horizon-specific conformal adjustment when available
    q68_adj = float(cqr_state.get("q68_adj", 0.0))
    q95_adj = float(cqr_state.get("q95_adj", 0.0))
    h_bins = cqr_state.get("horizon_bins") or []
    if h_bins:
        matched = next((b for b in h_bins if b["dt_lo"] <= dt_fut <= b["dt_hi"]), None)
        if matched is None:
            matched = h_bins[0] if dt_fut < h_bins[0]["dt_lo"] else h_bins[-1]
        if math.isfinite(matched["q68_adj"]) and math.isfinite(matched["q95_adj"]):
            q68_adj = float(matched["q68_adj"])
            q95_adj = float(matched["q95_adj"])
        if "sigma_w_cal" in matched and math.isfinite(matched["sigma_w_cal"]):
            sigma_w = max(0.0, float(matched["sigma_w_cal"]))

    if not cqr_state.get("fitted", False):
        scale = math.sqrt(max(0.25, float(dt_fut) / dt_cal_max))
        c68 = max(1.0, q68_adj * scale)
        c95 = max(2.0, q95_adj * scale)
        b68 = math.hypot(c68, 0.5 * sigma_w * scale)
        b95 = math.hypot(c95, 0.5 * 1.96 * sigma_w * scale)
        h68 = np.broadcast_to(np.maximum(eff_floor_68, b68), (n,)).astype(np.float64, copy=True)
        h95 = np.broadcast_to(np.maximum(eff_floor_95, np.maximum(h68 * 1.25, b95)), (n,)).astype(np.float64, copy=True)
        return np.zeros(n, dtype=np.float64), h68, h95

    X_eval = X_fut.copy()
    if dt_fut > dt_cal_max:
        X_eval[:, IDX_DT] = dt_cal_max
        X_eval[:, IDX_VEL_C_X_DT] = X_eval[:, IDX_VEL_C] * dt_cal_max

    q_models = cqr_state["q_models"]
    taus = (0.025, 0.16, 0.50, 0.84, 0.975)
    # Quantile rearrangement guarantees q025 <= q16 <= q50 <= q84 <= q975 (zero crossing)
    q_mat = np.sort(np.column_stack([q_models[tau].predict(X_eval) for tau in taus]), axis=1)
    q025, q16, q50, q84, q975 = q_mat[:, 0], q_mat[:, 1], q_mat[:, 2], q_mat[:, 3], q_mat[:, 4]

    raw_c68 = np.maximum(1.0, 0.5 * (q84 - q16) + q68_adj) * horizon_scale
    raw_c95 = np.maximum(2.0, 0.5 * (q975 - q025) + q95_adj) * horizon_scale
    # Propagate width variance into bankline PI half-widths: sqrt(sigma_C^2 + 0.25 * sigma_W^2)
    w_term_68 = 0.5 * sigma_w * horizon_scale
    w_term_95 = 0.5 * 1.96 * sigma_w * horizon_scale
    h68 = np.maximum(eff_floor_68, np.hypot(raw_c68, w_term_68))
    h95 = np.maximum(eff_floor_95, np.maximum(h68 * 1.25, np.hypot(raw_c95, w_term_95)))
    return q50, h68, h95


def _build_cv_estimator(chosen_model_name: str, n_tr: int, *, n_jobs: int = 1) -> Tuple[Any, Any, bool]:
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    from sklearn.linear_model import Ridge

    eff_jobs = max(1, int(n_jobs))
    key = chosen_model_name
    if key == RIDGE_MODEL:
        return Ridge(alpha=10.0), Ridge(alpha=10.0), True
    if key == RF_MODEL:
        leaf = max(2, min(10, n_tr // 20))
        return (
            RandomForestRegressor(n_estimators=80, max_depth=8, min_samples_leaf=leaf, random_state=42, n_jobs=eff_jobs),
            RandomForestRegressor(n_estimators=80, max_depth=8, min_samples_leaf=leaf, random_state=42, n_jobs=eff_jobs),
            False,
        )
    if key == MLP_MODEL:
        return _build_mlp_estimator(n_tr), _build_mlp_estimator(n_tr), True
    min_leaf = min(30, max(2, n_tr // 8))
    return (
        HistGradientBoostingRegressor(
            learning_rate=0.06, max_iter=200, max_leaf_nodes=15,
            min_samples_leaf=min_leaf, l2_regularization=10.0,
            early_stopping=False, random_state=42,
        ),
        HistGradientBoostingRegressor(
            learning_rate=0.06, max_iter=200, max_leaf_nodes=15,
            min_samples_leaf=min_leaf, l2_regularization=10.0,
            early_stopping=False, random_state=42,
        ),
        False,
    )


def _predict_fold_baseline_arrays(
    model_name: str,
    c_init: np.ndarray,
    w_init: np.ndarray,
    dt: np.ndarray,
    hmz_lrr_c: Optional[np.ndarray],
    X_te: np.ndarray,
    w_floor_fold: float,
) -> Tuple[np.ndarray, np.ndarray]:
    if model_name == ZERO_CHANGE_MODEL:
        return c_init.copy(), np.maximum(w_floor_fold, w_init)
    if model_name == VEL_EXTRAP_MODEL:
        return (
            c_init + X_te[:, IDX_VEL_C].astype(np.float64, copy=False) * dt,
            np.maximum(w_floor_fold, w_init + X_te[:, IDX_VEL_W].astype(np.float64, copy=False) * dt),
        )
    if model_name == HMZ_MODEL:
        lrr_c = hmz_lrr_c if hmz_lrr_c is not None else X_te[:, IDX_VEL_C].astype(np.float64, copy=False)
        return _compute_hmz_predictions(c_init, w_init, dt, lrr_c, w_floor_fold)
    raise ValueError(f"Unsupported baseline model: {model_name}")


def _can_use_thread_pool_ml(chosen_model_name: str) -> bool:
    """
    Returns True only when a ThreadPoolExecutor over sklearn estimators will not
    trigger Windows/Conda dual-OpenMP (`vcomp140.dll` + `libiomp5md.dll`) thread
    deadlock/thrashing. Single-OpenMP platforms (e.g. Linux conda-forge) parallelize
    safely; dual-OpenMP or Windows runs serially with capped `OMP_NUM_THREADS`.
    """
    import sys

    if chosen_model_name in (HISTGBR_MODEL, CQR_MODEL, EKF_HYBRID_MODEL, RF_MODEL):
        return False
    if sys.platform == "win32":
        return False
    try:
        from threadpoolctl import threadpool_info  # type: ignore

        omp_prefixes = {
            d.get("prefix")
            for d in threadpool_info()
            if d.get("user_api") == "openmp"
        }
        if len(omp_prefixes) > 1:
            return False
    except Exception:
        pass
    return True


def _compute_multistep_horizon_cv(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    chosen_model_name: str,
    *,
    min_width_m: Optional[float],
    min_width_ratio: float,
    use_log_width: bool,
    sample_weight_mode: str,
    horizon_targets: Sequence[int] = MULTISTEP_HORIZON_TARGETS,
) -> pd.DataFrame:
    """
    Rolling-origin multi-step horizon evaluation for `h in (1, 3, 5, 10, 15)` years
    bounded by available historical span. Reports RMSE, MAE, Zero-Change RMSE,
    and Forecast Skill Score (`1 - MSE_model / MSE_zero_change`).
    """
    from sklearn.preprocessing import StandardScaler

    sorted_years = sorted(morph_data_res["years"])
    t_data = morph_data_res["transects_data"]
    if len(sorted_years) < 3 or df_samples.empty:
        return pd.DataFrame()

    # Extract arrays ONCE outside all horizon/origin folds (zero repeated DataFrame copies)
    X_all = _extract_X_matrix(df_samples, dtype=np.float32)
    y_c_all = df_samples["y_c"].to_numpy(dtype=np.float32, copy=False)
    w_col = "y_log_w" if (use_log_width and "y_log_w" in df_samples.columns) else "y_w"
    y_w_all = df_samples[w_col].to_numpy(dtype=np.float32, copy=False)
    c1_all = df_samples["c1"].to_numpy(dtype=np.float64, copy=False)
    c2_all = df_samples["c2"].to_numpy(dtype=np.float64, copy=False)
    w1_all = df_samples["w1"].to_numpy(dtype=np.float64, copy=False)
    w2_all = df_samples["w2"].to_numpy(dtype=np.float64, copy=False)
    dt_vals = df_samples["dt"].to_numpy(dtype=np.float64, copy=False)
    t1_vals = df_samples["t1"].to_numpy(dtype=np.float64, copy=False)
    t2_vals = df_samples["t2"].to_numpy(dtype=np.float64, copy=False)
    tids_all = df_samples["TransectID"].to_numpy(dtype=np.int64, copy=False)
    hmz_all = (
        df_samples["hmz_lrr_c"].to_numpy(dtype=np.float64, copy=False)
        if "hmz_lrr_c" in df_samples.columns
        else None
    )
    sw_all = _compute_sample_weights(df_samples, sample_weight_mode)
    is_uniform_sw = str(sample_weight_mode or "inverse_dt_overlap").strip().lower() == "uniform"

    # Thread-safe NumPy backing tables for KF evaluation
    p_c_df = morph_data_res["p_center"]
    p_w_df = morph_data_res["p_width"]
    p_c_mat = p_c_df.to_numpy(dtype=np.float64)
    p_w_mat = p_w_df.to_numpy(dtype=np.float64)
    tid_to_row = {int(tid): i for i, tid in enumerate(p_c_df.index)}
    yr_to_col = {yr: j for j, yr in enumerate(p_c_df.columns)}

    dt_max_avail = float(np.max(dt_vals))
    jobs: List[Tuple[int, float, np.ndarray, np.ndarray]] = []
    for h_target in horizon_targets:
        if h_target > dt_max_avail + 0.5:
            continue
        tol = max(0.6, 0.25 * float(h_target))
        h_mask = np.abs(dt_vals - float(h_target)) <= tol
        if not np.any(h_mask):
            continue
        t1_cuts = np.sort(np.unique(t1_vals[h_mask]))
        if len(t1_cuts) > 5:
            sel_i = np.linspace(0, len(t1_cuts) - 1, 5, dtype=int)
            t1_cuts = t1_cuts[sorted(set(sel_i.tolist()))]
        for t_cut in t1_cuts:
            tr_mask = t2_vals <= t_cut
            te_mask = h_mask & (t1_vals == t_cut)
            if int(tr_mask.sum()) >= 4 and int(te_mask.sum()) >= 2:
                jobs.append((int(h_target), float(t_cut), tr_mask, te_mask))

    if not jobs:
        return pd.DataFrame()

    use_thread_pool_h = _can_use_thread_pool_ml(chosen_model_name)
    plan = compute_analytics_worker_plan(
        n_tasks=len(jobs) if use_thread_pool_h else 1, n_rows=len(X_all), mode="ml_cv"
    )

    def _run_horizon_job(job: Tuple[int, float, np.ndarray, np.ndarray]) -> Optional[Tuple[int, float, float, float, float, float, int]]:
        h_target, t_cut, tr_mask, te_mask = job
        w_floor_fold = _resolve_min_width_m(min_width_m, min_width_ratio, w1_all[tr_mask])
        X_te = X_all[te_mask]
        c_true = c2_all[te_mask]
        w_true = w2_all[te_mask]
        c_init = c1_all[te_mask]
        w_init = w1_all[te_mask]
        dt_te = dt_vals[te_mask]
        tids_te = tids_all[te_mask]

        if chosen_model_name in BASELINE_MODEL_SET:
            hmz_te = hmz_all[te_mask] if hmz_all is not None else None
            c_pred, w_pred = _predict_fold_baseline_arrays(
                chosen_model_name, c_init, w_init, dt_te, hmz_te, X_te, w_floor_fold
            )
        elif chosen_model_name == KF_MODEL:
            hist_yrs = [yr for yr in sorted_years if float(yr) <= t_cut]
            hist_cols = [yr_to_col[yr] for yr in hist_yrs if yr in yr_to_col]
            kf_c = KinematicKalmanFilter(q_var=None, r_var=400.0)
            kf_w = KinematicKalmanFilter(q_var=None, r_var=1600.0)
            cp_list, wp_list = [], []
            for j, tid in enumerate(tids_te):
                tid_i = int(tid)
                r_c = _get_uncy_series(morph_data_res, tid_i, hist_yrs)
                r_w = [4.0 * r for r in r_c]
                r_idx = tid_to_row[tid_i]
                mc = p_c_mat[r_idx, hist_cols]
                mw = p_w_mat[r_idx, hist_cols]
                cp, _, _ = kf_c.filter_and_forecast(hist_yrs, mc, float(dt_te[j]), r_vars=r_c)
                wp, _, _ = kf_w.filter_and_forecast(hist_yrs, mw, float(dt_te[j]), r_vars=r_w)
                cp_list.append(cp)
                wp_list.append(max(w_floor_fold, wp))
            c_pred = np.asarray(cp_list, dtype=np.float64)
            w_pred = np.asarray(wp_list, dtype=np.float64)
        else:
            X_tr = X_all[tr_mask]
            y_c_tr = y_c_all[tr_mask]
            y_w_tr = y_w_all[tr_mask]
            if is_uniform_sw:
                sw = np.ones(len(X_tr), dtype=np.float64)
            else:
                sw_raw = sw_all[tr_mask]
                sw_mean = float(np.mean(sw_raw))
                sw = (sw_raw / sw_mean) if sw_mean > 0.0 else np.ones(len(X_tr), dtype=np.float64)
            m_c, m_w, need_scale = _build_cv_estimator(
                chosen_model_name, len(X_tr), n_jobs=plan.inner_threads
            )
            if need_scale:
                sc = StandardScaler()
                X_tr_u = sc.fit_transform(X_tr)
                X_te_u = sc.transform(X_te)
            else:
                X_tr_u, X_te_u = X_tr, X_te
            if chosen_model_name == RIDGE_MODEL:
                grp = tids_all[tr_mask]
                m_c = _fit_blocked_ridge(X_tr_u, y_c_tr, sw, grp)
                m_w = _fit_blocked_ridge(X_tr_u, y_w_tr, sw, grp)
            else:
                _fit_with_optional_weight(m_c, X_tr_u, y_c_tr, sw)
                _fit_with_optional_weight(m_w, X_tr_u, y_w_tr, sw)
            c_pred = c_init + m_c.predict(X_te_u)
            w_pred = _reconstruct_width(w_init, m_w.predict(X_te_u), w_floor_fold, use_log_width)

        bm = _compute_bilateral_metrics(c_true, w_true, c_pred, w_pred, tids_te, t_data)
        rmse_z = math.sqrt(float(np.mean((c_true - c_init) ** 2)))
        if math.isfinite(bm["Centerline_RMSE_m"]):
            return (
                h_target,
                bm["Centerline_RMSE_m"],
                bm["Centerline_MAE_m"],
                rmse_z,
                bm["Bankline_Mean_Error_m"],
                float(np.mean(dt_te)),
                int(len(c_true)),
            )
        return None

    with scoped_thread_limits(plan.inner_threads):
        if use_thread_pool_h and plan.outer_workers > 1 and len(jobs) > 1:
            with ThreadPoolExecutor(max_workers=plan.outer_workers) as pool:
                job_results = list(pool.map(_run_horizon_job, jobs))
        else:
            job_results = [_run_horizon_job(j) for j in jobs]

    grouped_res: Dict[int, List[Tuple[float, float, float, float, float, int]]] = {}
    for res in job_results:
        if res is not None:
            ht = res[0]
            grouped_res.setdefault(ht, []).append(res[1:])

    rows: List[Dict[str, Any]] = []
    for h_target in horizon_targets:
        items = grouped_res.get(int(h_target))
        if not items:
            continue
        fold_rmses = [it[0] for it in items]
        fold_maes = [it[1] for it in items]
        fold_zero_rmses = [it[2] for it in items]
        fold_bank_errs = [it[3] for it in items]
        fold_dts = [it[4] for it in items]
        total_te_n = sum(it[5] for it in items)
        mean_rmse = float(np.mean(fold_rmses))
        mean_zero = float(np.mean(fold_zero_rmses))
        skill = 1.0 - ((mean_rmse ** 2) / (mean_zero ** 2)) if mean_zero > 1e-9 else 0.0
        rows.append({
            "Horizon_Target_yr": int(h_target),
            "Mean_dt_yr": round(float(np.mean(fold_dts)), 2),
            "N_Folds": len(fold_rmses),
            "N_Samples": int(total_te_n),
            "Centerline_RMSE_m": round(mean_rmse, 2),
            "Centerline_RMSE_Std_m": round(float(np.std(fold_rmses)), 2),
            "Centerline_MAE_m": round(float(np.mean(fold_maes)), 2),
            "ZeroChange_RMSE_m": round(mean_zero, 2),
            "Skill_Score_vs_ZeroChange": round(skill, 4),
            "Bankline_Mean_Error_m": round(float(np.mean(fold_bank_errs)), 2),
        })

    return pd.DataFrame(rows)


def run_spatiotemporal_cv(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    *,
    chosen_model_name: str = HISTGBR_MODEL,
    min_width_m: Optional[float] = None,
    min_width_ratio: float = 0.10,
    use_log_width: bool = True,
    sample_weight_mode: str = "inverse_dt_overlap",
    spatial_cv_folds: int = 5,
    spatial_buffer_transects: int = 5,
    max_temporal_folds: Optional[int] = 8,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Executes mandatory Spatio-Temporal Blocked Cross-Validation:
      1. Spatial Block CV: contiguous reach blocks along `sorted_tids` with
         width-scaled physical buffer gap `max(spatial_buffer_transects, ceil(5*W/spacing))`.
      2. Rolling-Origin Temporal CV: expanding-window `t2 <= t_cut -> (t_cut -> t_next)`,
         evenly strided to `max_temporal_folds` (default `8`) to bound runtime on
         multi-decade histories while spanning the full record.
      3. Spatio-Temporal Blocked CV: simultaneous spatial block + buffer + temporal split.
    """
    from sklearn.preprocessing import StandardScaler

    chosen_model_name = resolve_model_name(chosen_model_name)
    sorted_tids = list(morph_data_res["sorted_tids"])
    sorted_years = sorted(morph_data_res["years"])
    t_data = morph_data_res["transects_data"]
    n_t = len(sorted_tids)
    spacing_m = _estimate_transect_spacing_m(t_data, sorted_tids)
    w_ref = df_samples["w1"].to_numpy(dtype=np.float64, copy=False) if "w1" in df_samples.columns else np.array([50.0])

    n_folds = min(max(2, int(spatial_cv_folds)), max(2, n_t // 4)) if n_t >= 8 else 2
    buf_gap, phys_buf_target = _compute_effective_spatial_buffer(
        spatial_buffer_transects, n_t, n_folds, spacing_m, w_ref
    )

    # Extract arrays ONCE across all CV folds (eliminates per-fold DataFrame slicing & copy storms)
    X_all = _extract_X_matrix(df_samples, dtype=np.float32)
    y_c_all = df_samples["y_c"].to_numpy(dtype=np.float32, copy=False)
    w_col = "y_log_w" if (use_log_width and "y_log_w" in df_samples.columns) else "y_w"
    y_w_all = df_samples[w_col].to_numpy(dtype=np.float32, copy=False)
    c1_all = df_samples["c1"].to_numpy(dtype=np.float64, copy=False)
    c2_all = df_samples["c2"].to_numpy(dtype=np.float64, copy=False)
    w1_all = df_samples["w1"].to_numpy(dtype=np.float64, copy=False)
    w2_all = df_samples["w2"].to_numpy(dtype=np.float64, copy=False)
    dt_all = df_samples["dt"].to_numpy(dtype=np.float64, copy=False)
    t1_all = df_samples["t1"].to_numpy(dtype=np.float64, copy=False)
    t2_all = df_samples["t2"].to_numpy(dtype=np.float64, copy=False)
    tids_all = df_samples["TransectID"].to_numpy(dtype=np.int64, copy=False)
    span_all = df_samples["span_steps"].to_numpy(copy=False) if "span_steps" in df_samples.columns else None
    hmz_all = (
        df_samples["hmz_lrr_c"].to_numpy(dtype=np.float64, copy=False)
        if "hmz_lrr_c" in df_samples.columns
        else None
    )
    sw_all = _compute_sample_weights(df_samples, sample_weight_mode)
    is_uniform_sw = str(sample_weight_mode or "inverse_dt_overlap").strip().lower() == "uniform"

    # Integer position mapping for O(N) spatial block masking (avoids Python set .isin)
    tid_to_pos = {int(tid): idx for idx, tid in enumerate(sorted_tids)}
    pos_arr = np.array([tid_to_pos.get(int(t), -1) for t in tids_all], dtype=np.int64)

    p_c_df = morph_data_res["p_center"]
    p_w_df = morph_data_res["p_width"]
    p_c_mat = p_c_df.to_numpy(dtype=np.float64)
    p_w_mat = p_w_df.to_numpy(dtype=np.float64)
    tid_to_row = {int(tid): i for i, tid in enumerate(p_c_df.index)}
    yr_to_col = {yr: j for j, yr in enumerate(p_c_df.columns)}

    fold_specs: List[Tuple[str, str, np.ndarray, np.ndarray]] = []

    # 1. Spatial Block CV (with width-scaled physical buffer gap)
    block_edges = np.linspace(0, n_t, n_folds + 1, dtype=int)
    for f_idx in range(n_folds):
        i0, i1 = int(block_edges[f_idx]), int(block_edges[f_idx + 1])
        if i1 <= i0:
            continue
        buf_lo, buf_hi = max(0, i0 - buf_gap), min(n_t, i1 + buf_gap)
        tr_mask = ~((pos_arr >= buf_lo) & (pos_arr < buf_hi))
        te_mask = (pos_arr >= i0) & (pos_arr < i1)
        if span_all is not None:
            te_span1 = te_mask & (span_all == 1)
            if np.any(te_span1):
                te_mask = te_span1
        fold_specs.append(("Spatial_Block_CV", f"Block_{f_idx + 1} (gap={buf_gap})", tr_mask, te_mask))

    # 2. Rolling-Origin Temporal CV (filter empty early origins before striding to max_temporal_folds)
    if len(sorted_years) >= 3:
        k_vals = [
            k for k in range(1, len(sorted_years) - 1)
            if int((t2_all <= float(sorted_years[k])).sum()) >= 4
        ]
        if max_temporal_folds is not None and max_temporal_folds > 0 and len(k_vals) > int(max_temporal_folds):
            sel_i = np.linspace(0, len(k_vals) - 1, int(max_temporal_folds), dtype=int)
            k_vals = [k_vals[idx] for idx in sorted(set(sel_i.tolist()))]
        for k in k_vals:
            t_cut = sorted_years[k]
            t_next = sorted_years[k + 1]
            tr_mask = t2_all <= float(t_cut)
            te_mask = (t1_all == float(t_cut)) & (t2_all == float(t_next))
            if not np.any(te_mask):
                te_mask = t2_all == float(t_next)
            fold_specs.append(("Rolling_Temporal_CV", f"{t_cut}->{t_next}", tr_mask, te_mask))

        # 3. Spatio-Temporal Blocked CV
        t_cut = sorted_years[-2]
        t_next = sorted_years[-1]
        for f_idx in range(n_folds):
            i0, i1 = int(block_edges[f_idx]), int(block_edges[f_idx + 1])
            if i1 <= i0:
                continue
            buf_lo, buf_hi = max(0, i0 - buf_gap), min(n_t, i1 + buf_gap)
            in_buf = (pos_arr >= buf_lo) & (pos_arr < buf_hi)
            in_blk = (pos_arr >= i0) & (pos_arr < i1)
            tr_mask = (t2_all <= float(t_cut)) & (~in_buf)
            te_mask = (t1_all == float(t_cut)) & (t2_all == float(t_next)) & in_blk
            if not np.any(te_mask):
                te_mask = (t2_all == float(t_next)) & in_blk
            fold_specs.append(("SpatioTemporal_Block_CV", f"Block_{f_idx + 1}@{t_cut}->{t_next}", tr_mask, te_mask))

    use_thread_pool_cv = _can_use_thread_pool_ml(chosen_model_name)
    plan = compute_analytics_worker_plan(
        n_tasks=max(1, len(fold_specs)) if use_thread_pool_cv else 1, n_rows=len(X_all), mode="ml_cv"
    )

    def _eval_fold_spec(spec: Tuple[str, str, np.ndarray, np.ndarray]) -> Optional[Dict[str, Any]]:
        cv_axis, fold_lbl, tr_mask, te_mask = spec
        n_tr = int(tr_mask.sum())
        n_te = int(te_mask.sum())
        if n_tr < 4 or n_te < 2:
            return None
        # Compute w_floor strictly inside train fold (zero look-ahead)
        w_floor_fold = _resolve_min_width_m(min_width_m, min_width_ratio, w1_all[tr_mask])
        X_te = X_all[te_mask]
        c_init = c1_all[te_mask]
        w_init = w1_all[te_mask]
        c_true = c2_all[te_mask]
        w_true = w2_all[te_mask]
        dt_te = dt_all[te_mask]
        tids_te = tids_all[te_mask]

        if chosen_model_name in BASELINE_MODEL_SET:
            hmz_te = hmz_all[te_mask] if hmz_all is not None else None
            c_pred, w_pred = _predict_fold_baseline_arrays(
                chosen_model_name, c_init, w_init, dt_te, hmz_te, X_te, w_floor_fold
            )
        elif chosen_model_name == KF_MODEL:
            c_pred = np.zeros(n_te, dtype=np.float64)
            w_pred = np.zeros(n_te, dtype=np.float64)
            kf_c = KinematicKalmanFilter(q_var=None, r_var=400.0)
            kf_w = KinematicKalmanFilter(q_var=None, r_var=1600.0)
            t1_te = t1_all[te_mask]
            for j in range(n_te):
                tid_i = int(tids_te[j])
                h_yrs = [yr for yr in sorted_years if float(yr) <= t1_te[j]] or sorted_years[:1]
                h_cols = [yr_to_col[yr] for yr in h_yrs if yr in yr_to_col]
                r_c = _get_uncy_series(morph_data_res, tid_i, h_yrs)
                r_w = [4.0 * r for r in r_c]
                r_idx = tid_to_row[tid_i]
                mc = p_c_mat[r_idx, h_cols]
                mw = p_w_mat[r_idx, h_cols]
                cp, _, _ = kf_c.filter_and_forecast(h_yrs, mc, float(dt_te[j]), r_vars=r_c)
                wp, _, _ = kf_w.filter_and_forecast(h_yrs, mw, float(dt_te[j]), r_vars=r_w)
                c_pred[j] = cp
                w_pred[j] = max(w_floor_fold, wp)
        else:
            X_tr = X_all[tr_mask]
            y_c_tr = y_c_all[tr_mask]
            y_w_tr = y_w_all[tr_mask]
            if is_uniform_sw:
                sw = np.ones(n_tr, dtype=np.float64)
            else:
                sw_raw = sw_all[tr_mask]
                sw_mean = float(np.mean(sw_raw))
                sw = (sw_raw / sw_mean) if sw_mean > 0.0 else np.ones(n_tr, dtype=np.float64)
            m_c, m_w, need_scale = _build_cv_estimator(
                chosen_model_name, n_tr, n_jobs=plan.inner_threads
            )
            if need_scale:
                sc = StandardScaler()
                X_tr_u = sc.fit_transform(X_tr)
                X_te_u = sc.transform(X_te)
            else:
                X_tr_u, X_te_u = X_tr, X_te

            if chosen_model_name == RIDGE_MODEL:
                grp = tids_all[tr_mask]
                m_c = _fit_blocked_ridge(X_tr_u, y_c_tr, sw, grp)
                m_w = _fit_blocked_ridge(X_tr_u, y_w_tr, sw, grp)
            else:
                _fit_with_optional_weight(m_c, X_tr_u, y_c_tr, sw)
                _fit_with_optional_weight(m_w, X_tr_u, y_w_tr, sw)

            c_pred = c_init + m_c.predict(X_te_u)
            w_pred = _reconstruct_width(w_init, m_w.predict(X_te_u), w_floor_fold, use_log_width)

        ep_arr = t2_all[te_mask]
        metrics = _compute_bilateral_metrics(
            c_true, w_true, c_pred, w_pred, tids_te, t_data, epochs=ep_arr
        )
        zero_rmse = math.sqrt(float(np.mean((c_true - c_init) ** 2)))
        skill_z = (
            1.0 - ((metrics["Centerline_RMSE_m"] ** 2) / (zero_rmse ** 2))
            if (math.isfinite(metrics["Centerline_RMSE_m"]) and zero_rmse > 1e-9)
            else 0.0
        )
        return {
            "CV_Axis": cv_axis,
            "Fold": fold_lbl,
            "Train_N": n_tr,
            "Test_N": n_te,
            "ZeroChange_RMSE_m": round(zero_rmse, 2),
            "Skill_Score_vs_ZeroChange": round(skill_z, 4),
            **metrics,
        }

    with scoped_thread_limits(plan.inner_threads):
        if use_thread_pool_cv and plan.outer_workers > 1 and len(fold_specs) > 1:
            with ThreadPoolExecutor(max_workers=plan.outer_workers) as pool:
                raw_rows = list(pool.map(_eval_fold_spec, fold_specs))
        else:
            raw_rows = [_eval_fold_spec(sp) for sp in fold_specs]

    cv_rows = [r for r in raw_rows if r is not None]
    df_cv = pd.DataFrame(cv_rows)
    summary: Dict[str, Any] = {
        "spatial_buffer_transects": int(buf_gap),
        "physical_buffer_target_transects": int(phys_buf_target),
        "transect_spacing_median_m": round(spacing_m, 2),
        "spatial_cv_folds": int(n_folds),
    }
    for axis_key, out_key in (
        ("Spatial_Block_CV", "spatial_block_cv_rmse_c"),
        ("Rolling_Temporal_CV", "rolling_temporal_cv_rmse_c"),
        ("SpatioTemporal_Block_CV", "spatiotemporal_block_cv_rmse_c"),
    ):
        if not df_cv.empty and (df_cv["CV_Axis"] == axis_key).any():
            sub = df_cv[df_cv["CV_Axis"] == axis_key]
            summary[out_key] = round(float(sub["Centerline_RMSE_m"].mean()), 2)
            summary[f"{out_key}_std"] = round(float(sub["Centerline_RMSE_m"].std(ddof=0)), 2)
            summary[f"{out_key}_zero_change"] = round(float(sub["ZeroChange_RMSE_m"].mean()), 2)
            summary[f"{out_key}_skill"] = round(float(sub["Skill_Score_vs_ZeroChange"].mean()), 4)
            summary[f"{out_key}_skill_median"] = round(float(sub["Skill_Score_vs_ZeroChange"].median()), 4)
            summary[f"{out_key}_bank_err"] = round(float(sub["Bankline_Mean_Error_m"].mean()), 2)
            summary[f"{out_key}_iou"] = round(float(sub["Polygon_IoU"].mean()), 4)
    return df_cv, summary


def _evaluate_long_horizon_pi_benchmarks(
    X_all: np.ndarray,
    y_c_all: np.ndarray,
    y_w_all: np.ndarray,
    tids_all: np.ndarray,
    dt_all: np.ndarray,
    t1_all: np.ndarray,
    t2_all: np.ndarray,
    sorted_tids: Sequence[int],
    sample_weights: Optional[np.ndarray],
    spatial_buffer_transects: int,
    horizon_targets: Sequence[int] = MULTISTEP_HORIZON_TARGETS,
) -> List[Dict[str, Any]]:
    """
    Strictly out-of-sample rolling-origin PI coverage & Winkler evaluation for
    multi-step horizons (1, 3, 5, 10, 15 yr where available), comparing CQR
    against `Empirical_Quantile_Null` on centerline (`dC`) and banklines (`d_L`, `d_R`).
    """
    from sklearn.ensemble import HistGradientBoostingRegressor

    uniq_yrs = np.sort(np.unique(np.concatenate([t1_all, t2_all])))
    if len(uniq_yrs) < 12:
        return []
    max_yr = float(uniq_yrs[-1])
    # Choose latest origin allowing the longest available horizon (e.g. 2009 -> 2024 for h=15)
    t_origin = None
    for h_pref in (15, 10, 5):
        cand_origins = uniq_yrs[(uniq_yrs <= max_yr - h_pref) & (uniq_yrs >= uniq_yrs[0] + 6.0)]
        if len(cand_origins) > 0:
            t_origin = float(cand_origins[-1])
            break
    if t_origin is None:
        return []

    tr_mask = t2_all <= t_origin
    if int(tr_mask.sum()) < 24:
        return []
    sw_tr = sample_weights[tr_mask] if sample_weights is not None else None
    cqr_hist = _fit_cqr_calibrator(
        X_all=X_all[tr_mask],
        y_c_all=y_c_all[tr_mask],
        y_w_err_all=y_w_all[tr_mask],
        tids_all=tids_all[tr_mask],
        dt_all=dt_all[tr_mask],
        t1_all=t1_all[tr_mask],
        t2_all=t2_all[tr_mask],
        sorted_tids=sorted_tids,
        sample_weights=sw_tr,
        spatial_buffer_transects=spatial_buffer_transects,
        compute_width_residuals=True,
    )
    if not cqr_hist.get("fitted", False):
        return []

    # Fit simple non-ML Empirical_Quantile_Null strictly on historical training slice (t2 <= t_origin)
    yc_tr = y_c_all[tr_mask]
    yw_tr = y_w_all[tr_mask]
    dt_tr = dt_all[tr_mask]
    dl_tr = yc_tr + 0.5 * yw_tr
    dr_tr = yc_tr - 0.5 * yw_tr
    dt_ref_emp = max(1.0, float(np.median(dt_tr)))
    # Fit quick robust median width model on t2 <= t_origin so bankline CQR centers match production behavior
    w_hat_model = HistGradientBoostingRegressor(
        loss="absolute_error",
        learning_rate=0.06,
        max_iter=120,
        max_leaf_nodes=15,
        min_samples_leaf=min(25, max(2, int(tr_mask.sum()) // 10)),
        l2_regularization=5.0,
        early_stopping=False,
        random_state=42,
    )
    plan_lh = compute_analytics_worker_plan(n_tasks=1, n_rows=int(tr_mask.sum()), mode="ml_cv")
    with scoped_thread_limits(plan_lh.inner_threads):
        _fit_with_optional_weight(w_hat_model, X_all[tr_mask], yw_tr, sw_tr)

    rows: List[Dict[str, Any]] = []
    for h_target in horizon_targets:
        tol = max(0.6, 0.25 * float(h_target))
        te_m = (np.abs(t1_all - t_origin) <= 0.5) & (np.abs(dt_all - float(h_target)) <= tol)
        if int(te_m.sum()) < 4:
            continue
        X_te = X_all[te_m]
        yc_te = y_c_all[te_m]
        yw_te = y_w_all[te_m]
        dl_te = yc_te + 0.5 * yw_te
        dr_te = yc_te - 0.5 * yw_te
        dt_h = float(np.median(dt_all[te_m]))

        q50_te, h68_te, h95_te = _predict_cqr_halfwidths(cqr_hist, X_te, dt_h, floor_68=0.0, floor_95=0.0)
        # Re-evaluate centerline quantile interval cleanly for Centerline_dC
        dt_cap = min(dt_h, float(cqr_hist.get("dt_cal_max", dt_h)))
        h_scale = math.sqrt(dt_h / max(1.0, float(cqr_hist.get("dt_cal_max", dt_h)))) if dt_h > float(cqr_hist.get("dt_cal_max", dt_h)) else 1.0
        X_ev = X_te.copy()
        if dt_h > dt_cap:
            X_ev[:, IDX_DT] = dt_cap
            X_ev[:, IDX_VEL_C_X_DT] = X_ev[:, IDX_VEL_C] * dt_cap
        taus = (0.025, 0.16, 0.50, 0.84, 0.975)
        qm_te = np.sort(np.column_stack([cqr_hist["q_models"][tau].predict(X_ev) for tau in taus]), axis=1)
        q68_a = float(cqr_hist.get("q68_adj", 0.0))
        q95_a = float(cqr_hist.get("q95_adj", 0.0))
        for hb in cqr_hist.get("horizon_bins") or []:
            if hb["dt_lo"] <= dt_h <= hb["dt_hi"]:
                q68_a, q95_a = float(hb["q68_adj"]), float(hb["q95_adj"])
                break
        else:
            hbs = cqr_hist.get("horizon_bins") or []
            if hbs:
                pick = hbs[0] if dt_h < hbs[0]["dt_lo"] else hbs[-1]
                q68_a, q95_a = float(pick["q68_adj"]), float(pick["q95_adj"])
        c_lo68 = qm_te[:, 2] - np.maximum(1.0, 0.5 * (qm_te[:, 3] - qm_te[:, 1]) + q68_a) * h_scale
        c_hi68 = qm_te[:, 2] + np.maximum(1.0, 0.5 * (qm_te[:, 3] - qm_te[:, 1]) + q68_a) * h_scale
        c_lo95 = qm_te[:, 2] - np.maximum(2.0, 0.5 * (qm_te[:, 4] - qm_te[:, 0]) + q95_a) * h_scale
        c_hi95 = qm_te[:, 2] + np.maximum(2.0, 0.5 * (qm_te[:, 4] - qm_te[:, 0]) + q95_a) * h_scale

        with scoped_thread_limits(plan_lh.inner_threads):
            # Evaluate conditional median width on the same dt-capped X_ev matrix as cqr_hist quantiles
            w_hat_te = w_hat_model.predict(X_ev)
        dl_ctr = q50_te + 0.5 * w_hat_te
        dr_ctr = q50_te - 0.5 * w_hat_te

        # Match historical horizon bin for Empirical_Quantile_Null; diffusive sqrt(dt) scale beyond max observed
        hm_tr = np.abs(dt_tr - dt_h) <= tol
        if int(hm_tr.sum()) >= 8:
            use_emp = hm_tr
            emp_scale = 1.0
        else:
            use_emp = np.ones(len(dt_tr), dtype=bool)
            emp_scale = math.sqrt(max(0.25, dt_h / dt_ref_emp))
        sw_emp = sw_tr[use_emp] if sw_tr is not None else None
        ec68 = _weighted_conformal_quantile(np.abs(yc_tr[use_emp]), alpha=0.32, weights=sw_emp) * emp_scale
        ec95 = _weighted_conformal_quantile(np.abs(yc_tr[use_emp]), alpha=0.05, weights=sw_emp) * emp_scale
        el68 = _weighted_conformal_quantile(np.abs(dl_tr[use_emp]), alpha=0.32, weights=sw_emp) * emp_scale
        el95 = _weighted_conformal_quantile(np.abs(dl_tr[use_emp]), alpha=0.05, weights=sw_emp) * emp_scale
        er68 = _weighted_conformal_quantile(np.abs(dr_tr[use_emp]), alpha=0.32, weights=sw_emp) * emp_scale
        er95 = _weighted_conformal_quantile(np.abs(dr_tr[use_emp]), alpha=0.05, weights=sw_emp) * emp_scale

        h_lbl = f"OOS_h{int(h_target)}yr@{int(round(t_origin))}->{int(round(t_origin + dt_h))}"
        ones_n = np.ones(len(yc_te), dtype=np.float64)
        rows.extend([
            _summarize_pi_metrics("Centerline_dC", CQR_MODEL, h_lbl, yc_te, c_lo68, c_hi68, c_lo95, c_hi95, None),
            _summarize_pi_metrics("Centerline_dC", EMPIRICAL_QUANTILE_MODEL, h_lbl, yc_te, -ec68 * ones_n, ec68 * ones_n, -ec95 * ones_n, ec95 * ones_n, None),
            _summarize_pi_metrics("Left_Bank_dL", CQR_MODEL, h_lbl, dl_te, dl_ctr - h68_te, dl_ctr + h68_te, dl_ctr - h95_te, dl_ctr + h95_te, None),
            _summarize_pi_metrics("Left_Bank_dL", EMPIRICAL_QUANTILE_MODEL, h_lbl, dl_te, -el68 * ones_n, el68 * ones_n, -el95 * ones_n, el95 * ones_n, None),
            _summarize_pi_metrics("Right_Bank_dR", CQR_MODEL, h_lbl, dr_te, dr_ctr - h68_te, dr_ctr + h68_te, dr_ctr - h95_te, dr_ctr + h95_te, None),
            _summarize_pi_metrics("Right_Bank_dR", EMPIRICAL_QUANTILE_MODEL, h_lbl, dr_te, -er68 * ones_n, er68 * ones_n, -er95 * ones_n, er95 * ones_n, None),
        ])
    return rows


def train_and_benchmark(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    chosen_model_name: str = HISTGBR_MODEL,
    *,
    min_width_m: Optional[float] = None,
    min_width_ratio: float = 0.10,
    use_log_width: bool = True,
    sample_weight_mode: str = "inverse_dt_overlap",
    spatial_cv_folds: int = 5,
    spatial_buffer_transects: int = 5,
    include_extended_models: bool = False,
    max_temporal_folds: Optional[int] = 8,
) -> Dict[str, Any]:
    """
    Executes the 8-model (10 with extended) comparative hindcast benchmark,
    multi-step Spatio-Temporal CV, non-exchangeable CQR calibration, and fits
    the exact requested production model (never silently substituting HistGBR).
    """
    chosen_model_name = resolve_model_name(chosen_model_name)

    if df_samples.empty:
        raise ValueError("No multi-epoch training samples available for forecasting.")

    def _finite_col(col_name: str) -> np.ndarray:
        col = df_samples[col_name]
        if pd.api.types.is_numeric_dtype(col):
            return np.isfinite(col.to_numpy(copy=False))
        return np.isfinite(pd.to_numeric(col, errors="coerce").to_numpy(dtype=np.float64))

    finite_sample_mask = (
        _finite_col("y_c")
        & _finite_col("y_w")
        & _finite_col("c1")
        & _finite_col("c2")
        & _finite_col("w1")
        & _finite_col("w2")
        & _finite_col("dt")
    )
    if not finite_sample_mask.all():
        df_samples = df_samples[finite_sample_mask].reset_index(drop=True)
    if df_samples.empty:
        raise ValueError("No finite multi-epoch training samples available after filtering NaN rows.")

    try:
        from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
        from sklearn.inspection import permutation_importance
        from sklearn.linear_model import Ridge
        from sklearn.preprocessing import StandardScaler
    except ImportError as exc:
        raise ImportError(
            "Tool 3.1 (`forecast_migration`) requires scikit-learn. Install via `pip install river-analysis[ml]`."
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

    # Compute w_floor strictly inside the training split (zero holdout look-ahead)
    w_floor_train = _resolve_min_width_m(min_width_m, min_width_ratio, df_train["w1"].to_numpy(dtype=np.float64))
    w_floor_full = _resolve_min_width_m(min_width_m, min_width_ratio, df_samples["w1"].to_numpy(dtype=np.float64))

    X_train = _extract_X_matrix(df_train, dtype=np.float32)
    y_c_train = df_train["y_c"].to_numpy(dtype=np.float32, copy=False)
    w_target_col = "y_log_w" if (use_log_width and "y_log_w" in df_train.columns) else "y_w"
    y_w_train = df_train[w_target_col].to_numpy(dtype=np.float32, copy=False)
    sw_train = _compute_sample_weights(df_train, sample_weight_mode)
    grp_train = df_train["TransectID"].to_numpy(dtype=np.int64, copy=False)

    X_test = _extract_X_matrix(df_test, dtype=np.float32)
    c_true_test = df_test["c2"].to_numpy(dtype=np.float64, copy=False)
    w_true_test = df_test["w2"].to_numpy(dtype=np.float64, copy=False)
    c_init_test = df_test["c1"].to_numpy(dtype=np.float64, copy=False)
    w_init_test = df_test["w1"].to_numpy(dtype=np.float64, copy=False)
    dt_test = df_test["dt"].to_numpy(dtype=np.float64, copy=False)
    lrr_c_test = (
        df_test["hmz_lrr_c"].to_numpy(dtype=np.float64, copy=False)
        if "hmz_lrr_c" in df_test.columns
        else X_test[:, IDX_VEL_C].astype(np.float64, copy=False)
    )

    plan_bench = compute_analytics_worker_plan(n_tasks=1, n_rows=len(X_train), mode="ml_cv")
    bench_jobs = max(1, int(plan_bench.inner_threads))

    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)

    min_leaf = min(30, max(2, len(X_train) // 8))
    rf_leaf = max(2, min(10, len(X_train) // 20))

    models: Dict[str, Dict[str, Any]] = {
        ZERO_CHANGE_MODEL: {
            "type": "baseline",
            "predict": lambda X, c_init, w_init, dt: (c_init.copy(), np.maximum(w_floor_train, w_init)),
        },
        VEL_EXTRAP_MODEL: {
            "type": "baseline",
            "predict": lambda X, c_init, w_init, dt: (
                c_init + X[:, IDX_VEL_C].astype(np.float64, copy=False) * dt,
                np.maximum(w_floor_train, w_init + X[:, IDX_VEL_W].astype(np.float64, copy=False) * dt),
            ),
        },
        HMZ_MODEL: {
            "type": "baseline",
            "predict": lambda X, c_init, w_init, dt: _compute_hmz_predictions(
                c_init, w_init, dt, lrr_c_test, w_floor_train
            ),
        },
        RIDGE_MODEL: {
            "type": "ridge_blocked",
            "model_c": Ridge(alpha=10.0),
            "model_w": Ridge(alpha=10.0),
            "use_scaled": True,
        },
        RF_MODEL: {
            "type": "sklearn",
            "model_c": RandomForestRegressor(n_estimators=100, max_depth=8, min_samples_leaf=rf_leaf, random_state=42, n_jobs=bench_jobs),
            "model_w": RandomForestRegressor(n_estimators=100, max_depth=8, min_samples_leaf=rf_leaf, random_state=42, n_jobs=bench_jobs),
            "use_scaled": False,
        },
        HISTGBR_MODEL: {
            "type": "sklearn",
            "model_c": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0,
                early_stopping=False, random_state=42,
            ),
            "model_w": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0,
                early_stopping=False, random_state=42,
            ),
            "use_scaled": False,
        },
        KF_MODEL: {"type": "kalman"},
        MLP_MODEL: {
            "type": "sklearn",
            "model_c": _build_mlp_estimator(len(X_train)),
            "model_w": _build_mlp_estimator(len(X_train)),
            "use_scaled": True,
        },
    }

    if include_extended_models or chosen_model_name in EXTENDED_MODEL_NAMES:
        models[CQR_MODEL] = {
            "type": "sklearn",
            "model_c": HistGradientBoostingRegressor(
                loss="quantile", quantile=0.50, learning_rate=0.06, max_iter=250,
                max_leaf_nodes=15, min_samples_leaf=min_leaf, l2_regularization=10.0,
                early_stopping=False, random_state=42,
            ),
            "model_w": HistGradientBoostingRegressor(
                loss="quantile", quantile=0.50, learning_rate=0.06, max_iter=250,
                max_leaf_nodes=15, min_samples_leaf=min_leaf, l2_regularization=10.0,
                early_stopping=False, random_state=42,
            ),
            "use_scaled": False,
        }
        models[EKF_HYBRID_MODEL] = {
            "type": "ekf_hybrid",
            "model_c": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0,
                early_stopping=False, random_state=42,
            ),
            "model_w": HistGradientBoostingRegressor(
                learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
                min_samples_leaf=min_leaf, l2_regularization=10.0,
                early_stopping=False, random_state=42,
            ),
        }

    benchmark_results: List[Dict[str, Any]] = []
    tids = df_test["TransectID"].to_numpy(dtype=np.int64)
    ep_test = df_test["t2"].to_numpy() if "t2" in df_test.columns else None
    t_data = morph_data_res["transects_data"]
    y_c_test_resid = c_true_test - c_init_test
    train_scores: List[float] = []
    val_scores: List[float] = []
    holdout_c_pred_chosen: Optional[np.ndarray] = None
    chosen_fitted_c: Any = None
    chosen_use_scaled = False
    chosen_w_resid: Optional[np.ndarray] = None

    hist_years = [yr for yr in sorted_years if yr <= t_test_start] or sorted_years[:1]
    kf_c_pred_test: Optional[np.ndarray] = None
    kf_w_pred_test: Optional[np.ndarray] = None

    def _run_kf_test() -> Tuple[np.ndarray, np.ndarray]:
        nonlocal kf_c_pred_test, kf_w_pred_test
        if kf_c_pred_test is not None and kf_w_pred_test is not None:
            return kf_c_pred_test, kf_w_pred_test
        kf_c = KinematicKalmanFilter(q_var=None, r_var=400.0)
        kf_w = KinematicKalmanFilter(q_var=None, r_var=1600.0)
        cp_arr = np.zeros(len(tids), dtype=np.float64)
        wp_arr = np.zeros(len(tids), dtype=np.float64)
        state_cache: Dict[int, Tuple[Tuple[np.ndarray, np.ndarray, float], Tuple[np.ndarray, np.ndarray, float]]] = {}
        p_c_df = morph_data_res["p_center"]
        p_w_df = morph_data_res["p_width"]
        for j, tid in enumerate(tids):
            tid_i = int(tid)
            if tid_i not in state_cache:
                r_c = _get_uncy_series(morph_data_res, tid_i, hist_years)
                r_w = [4.0 * r for r in r_c]
                raw_c = p_c_df.loc[tid_i, hist_years].to_numpy(dtype=np.float64)
                raw_w = p_w_df.loc[tid_i, hist_years].to_numpy(dtype=np.float64)
                sc_c = kf_c.fit_state(hist_years, raw_c, r_vars=r_c)
                sc_w = kf_w.fit_state(hist_years, raw_w, r_vars=r_w)
                state_cache[tid_i] = (sc_c, sc_w)
            (xc, pc, qc), (xw, pw, qw) = state_cache[tid_i]
            cp, _, _ = kf_c.propagate_state(xc, pc, qc, float(dt_test[j]))
            wp, _, _ = kf_w.propagate_state(xw, pw, qw, float(dt_test[j]))
            cp_arr[j] = cp
            wp_arr[j] = max(w_floor_train, wp)
        kf_c_pred_test, kf_w_pred_test = cp_arr, wp_arr
        return cp_arr, wp_arr

    zero_change_mse: Optional[float] = None
    histgbr_c_ml_test: Optional[np.ndarray] = None
    histgbr_w_ml_test: Optional[np.ndarray] = None
    histgbr_fitted_c: Any = None
    histgbr_fitted_w: Any = None
    with scoped_thread_limits(bench_jobs):
        for name, cfg in models.items():
            t0 = time.time()
            if cfg["type"] == "baseline":
                c_pred, w_pred = cfg["predict"](X_test, c_init_test, w_init_test, dt_test)
                train_time = 0.001
                epochs = 1
            elif cfg["type"] == "kalman":
                c_pred, w_pred = _run_kf_test()
                train_time = time.time() - t0
                epochs = 1
            elif cfg["type"] == "ridge_blocked":
                m_c = _fit_blocked_ridge(X_train_scaled, y_c_train, sw_train, grp_train)
                m_w = _fit_blocked_ridge(X_train_scaled, y_w_train, sw_train, grp_train)
                cfg["model_c"] = m_c
                cfg["model_w"] = m_w
                train_time = time.time() - t0
                c_pred = c_init_test + m_c.predict(X_test_scaled)
                w_pred = _reconstruct_width(w_init_test, m_w.predict(X_test_scaled), w_floor_train, use_log_width)
                epochs = 1
                if name == chosen_model_name:
                    chosen_fitted_c = m_c
                    chosen_use_scaled = True
            elif cfg["type"] == "ekf_hybrid":
                c_kf, w_kf = _run_kf_test()
                if (
                    histgbr_fitted_c is not None
                    and histgbr_fitted_w is not None
                    and histgbr_c_ml_test is not None
                    and histgbr_w_ml_test is not None
                ):
                    # Reuse identical HistGBR fit & holdout predictions (saves 2 redundant fits!)
                    cfg["model_c"] = histgbr_fitted_c
                    cfg["model_w"] = histgbr_fitted_w
                    c_ml = histgbr_c_ml_test
                    w_ml = histgbr_w_ml_test
                else:
                    _fit_with_optional_weight(cfg["model_c"], X_train, y_c_train, sw_train)
                    _fit_with_optional_weight(cfg["model_w"], X_train, y_w_train, sw_train)
                    c_ml = c_init_test + cfg["model_c"].predict(X_test)
                    w_ml = _reconstruct_width(w_init_test, cfg["model_w"].predict(X_test), w_floor_train, use_log_width)
                c_pred = 0.5 * (c_kf + c_ml)
                w_pred = np.maximum(w_floor_train, 0.5 * (w_kf + w_ml))
                train_time = time.time() - t0
                epochs = int(getattr(cfg["model_c"], "n_iter_", 1) or 1)
                if name == chosen_model_name:
                    chosen_fitted_c = cfg["model_c"]
                    chosen_use_scaled = False
            else:
                X_tr = X_train_scaled if cfg["use_scaled"] else X_train
                X_te = X_test_scaled if cfg["use_scaled"] else X_test
                _fit_with_optional_weight(cfg["model_c"], X_tr, y_c_train, sw_train)
                _fit_with_optional_weight(cfg["model_w"], X_tr, y_w_train, sw_train)
                train_time = time.time() - t0
                c_pred = c_init_test + cfg["model_c"].predict(X_te)
                w_pred = _reconstruct_width(w_init_test, cfg["model_w"].predict(X_te), w_floor_train, use_log_width)
                if name == HISTGBR_MODEL:
                    histgbr_fitted_c = cfg["model_c"]
                    histgbr_fitted_w = cfg["model_w"]
                    histgbr_c_ml_test = c_pred
                    histgbr_w_ml_test = w_pred
                reg_c = getattr(cfg["model_c"], "regressor_", cfg["model_c"])
                epochs = int(getattr(reg_c, "n_iter_", 1) or 1)
                if hasattr(reg_c, "staged_predict") and (name == chosen_model_name or not train_scores):
                    train_scores = [float(np.mean((y_c_train - p) ** 2)) for p in reg_c.staged_predict(X_tr)]
                    val_scores = [float(np.mean((y_c_test_resid - p) ** 2)) for p in reg_c.staged_predict(X_te)]
                if name == chosen_model_name or (chosen_fitted_c is None and name == HISTGBR_MODEL):
                    chosen_fitted_c = cfg["model_c"]
                    chosen_use_scaled = bool(cfg["use_scaled"])

            if name == chosen_model_name or holdout_c_pred_chosen is None:
                holdout_c_pred_chosen = c_pred - c_init_test
                chosen_w_resid = w_pred - w_true_test

            bm = _compute_bilateral_metrics(c_true_test, w_true_test, c_pred, w_pred, tids, t_data, epochs=ep_test)
            if name == ZERO_CHANGE_MODEL and math.isfinite(bm["Centerline_RMSE_m"]):
                zero_change_mse = bm["Centerline_RMSE_m"] ** 2
            benchmark_results.append({
                "Model": name,
                "Train_Time_s": round(train_time, 3),
                "Epochs": epochs,
                **bm,
            })

    # Attach Forecast Skill Score vs Zero-Change Persistence (`1 - MSE_model / MSE_zero_change`)
    for row in benchmark_results:
        rmse_v = row.get("Centerline_RMSE_m", float("nan"))
        if zero_change_mse is not None and zero_change_mse > 1e-9 and math.isfinite(rmse_v):
            row["Skill_Score_vs_ZeroChange"] = round(1.0 - ((rmse_v ** 2) / zero_change_mse), 4)
        else:
            row["Skill_Score_vs_ZeroChange"] = 0.0 if (zero_change_mse == 0.0 and rmse_v == 0.0) else float("nan")

    df_benchmark = pd.DataFrame(benchmark_results)

    # Genuine Permutation Feature Importance on holdout — keep NEGATIVE importances (no clipping to 0.0!)
    feat_imp_df = pd.DataFrame()
    if chosen_fitted_c is not None and len(X_test) >= 4:
        try:
            X_perm = X_test_scaled if chosen_use_scaled else X_test
            with scoped_thread_limits(bench_jobs):
                perm = permutation_importance(
                    chosen_fitted_c, X_perm, y_c_test_resid,
                    n_repeats=5, random_state=42, scoring="neg_mean_squared_error",
                )
            n_f = min(len(FEATURE_NAMES), len(perm.importances_mean))
            feat_imp_df = pd.DataFrame({
                "Feature": FEATURE_NAMES[:n_f],
                "Importance_Mean": perm.importances_mean[:n_f],
                "Importance_Std": perm.importances_std[:n_f],
            }).sort_values("Importance_Mean", ascending=False).reset_index(drop=True)
        except Exception:
            feat_imp_df = pd.DataFrame()

    # Run Spatio-Temporal Blocked CV & Multi-Step Horizon CV
    spatial_cv_df, val_summary = run_spatiotemporal_cv(
        df_samples=df_samples,
        morph_data_res=morph_data_res,
        chosen_model_name=chosen_model_name,
        min_width_m=min_width_m,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
        max_temporal_folds=max_temporal_folds,
    )
    horizon_cv_df = _compute_multistep_horizon_cv(
        df_samples=df_samples,
        morph_data_res=morph_data_res,
        chosen_model_name=chosen_model_name,
        min_width_m=min_width_m,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
    )

    # Fit production model + non-exchangeable CQR on 100% of available training matrix
    X_full = _extract_X_matrix(df_samples, dtype=np.float32)
    y_c_full = df_samples["y_c"].to_numpy(dtype=np.float32, copy=False)
    y_w_full = df_samples[w_target_col].to_numpy(dtype=np.float32, copy=False)
    sw_full = _compute_sample_weights(df_samples, sample_weight_mode)
    grp_full = df_samples["TransectID"].to_numpy(dtype=np.int64, copy=False)

    is_baseline = chosen_model_name in BASELINE_MODEL_SET
    is_kalman = chosen_model_name == KF_MODEL
    is_ekf_hybrid = chosen_model_name == EKF_HYBRID_MODEL

    use_scaled = False
    if chosen_model_name == RIDGE_MODEL:
        use_scaled = True
    elif chosen_model_name in models and models[chosen_model_name]["type"] in ("sklearn", "ekf_hybrid"):
        use_scaled = bool(models[chosen_model_name].get("use_scaled", False))

    # Fit StandardScaler on X_full ONLY when the chosen production model requires scaling (saves ~1.5 GB on HistGBR/RF!)
    scaler_full = StandardScaler()
    X_full_scaled: Optional[np.ndarray] = scaler_full.fit_transform(X_full) if use_scaled else None

    prod_model_c: Any = None
    prod_model_w: Any = None
    plan_prod = compute_analytics_worker_plan(n_tasks=1, n_rows=len(X_full), mode="ml_cv")
    prod_jobs = max(1, int(plan_prod.inner_threads))

    with scoped_thread_limits(prod_jobs):
        if is_baseline or is_kalman:
            pass
        elif chosen_model_name == RIDGE_MODEL:
            assert X_full_scaled is not None
            prod_model_c = _fit_blocked_ridge(X_full_scaled, y_c_full, sw_full, grp_full)
            prod_model_w = _fit_blocked_ridge(X_full_scaled, y_w_full, sw_full, grp_full)
        elif chosen_model_name in models and models[chosen_model_name]["type"] in ("sklearn", "ekf_hybrid"):
            prod_model_c = models[chosen_model_name]["model_c"]
            prod_model_w = models[chosen_model_name]["model_w"]
            if chosen_model_name == RF_MODEL:
                prod_model_c.set_params(n_jobs=prod_jobs)
                prod_model_w.set_params(n_jobs=prod_jobs)
            X_final = X_full_scaled if (use_scaled and X_full_scaled is not None) else X_full
            _fit_with_optional_weight(prod_model_c, X_final, y_c_full, sw_full)
            _fit_with_optional_weight(prod_model_w, X_final, y_w_full, sw_full)
        else:
            raise ValueError(f"Unrecognized or non-fittable production model: {chosen_model_name!r}")

    # Align raw width-change array to df_samples; CQR fits blocked OOF width residuals (W - W_hat)
    y_w_raw_full = df_samples["y_w"].to_numpy(dtype=np.float32, copy=False)
    t1_full = df_samples["t1"].to_numpy(dtype=np.float64, copy=False)
    t2_full = df_samples["t2"].to_numpy(dtype=np.float64, copy=False)
    dt_full = df_samples["dt"].to_numpy(dtype=np.float64, copy=False)
    buf_eff = val_summary.get("spatial_buffer_transects", spatial_buffer_transects)
    cqr_state = _fit_cqr_calibrator(
        X_all=X_full,
        y_c_all=y_c_full,
        y_w_err_all=y_w_raw_full,
        tids_all=grp_full,
        dt_all=dt_full,
        t1_all=t1_full,
        t2_all=t2_full,
        sorted_tids=morph_data_res["sorted_tids"],
        sample_weights=sw_full,
        spatial_buffer_transects=buf_eff,
        compute_width_residuals=True,
    )
    lh_pi_rows = _evaluate_long_horizon_pi_benchmarks(
        X_all=X_full,
        y_c_all=y_c_full,
        y_w_all=y_w_raw_full,
        tids_all=grp_full,
        dt_all=dt_full,
        t1_all=t1_full,
        t2_all=t2_full,
        sorted_tids=morph_data_res["sorted_tids"],
        sample_weights=sw_full,
        spatial_buffer_transects=buf_eff,
    )
    all_pi_rows = list(cqr_state.get("pi_coverage_rows") or []) + lh_pi_rows
    pi_coverage_df = pd.DataFrame(all_pi_rows) if all_pi_rows else pd.DataFrame()

    best_row = df_benchmark.loc[df_benchmark["Model"] == chosen_model_name]
    if best_row.empty:
        raise ValueError(f"Chosen model {chosen_model_name!r} missing from benchmark results.")
    best_rmse_val = float(best_row["Centerline_RMSE_m"].iloc[0])
    val_summary["temporal_holdout_rmse_c"] = best_rmse_val
    val_summary["temporal_holdout_zero_change_rmse_c"] = round(math.sqrt(zero_change_mse), 2) if zero_change_mse is not None else float("nan")
    val_summary["temporal_holdout_skill_score"] = float(best_row["Skill_Score_vs_ZeroChange"].iloc[0])
    val_summary["cqr_empirical_coverage_95"] = cqr_state["coverage_95"]
    val_summary["cqr_empirical_coverage_68"] = cqr_state["coverage_68"]
    val_summary["cqr_coverage_68_weighted"] = cqr_state.get("coverage_68_weighted", float("nan"))
    val_summary["cqr_coverage_95_weighted"] = cqr_state.get("coverage_95_weighted", float("nan"))
    val_summary["cqr_coverage_68_unweighted"] = cqr_state.get("coverage_68_unweighted", float("nan"))
    val_summary["cqr_coverage_95_unweighted"] = cqr_state.get("coverage_95_unweighted", float("nan"))
    val_summary["cqr_coverage_68_insample"] = cqr_state.get("coverage_68_insample", float("nan"))
    val_summary["cqr_coverage_95_insample"] = cqr_state.get("coverage_95_insample", float("nan"))
    val_summary["cqr_winkler_68"] = cqr_state.get("winkler_68", float("nan"))
    val_summary["cqr_winkler_95"] = cqr_state.get("winkler_95", float("nan"))
    val_summary["cqr_bank_metrics"] = cqr_state.get("bank_metrics", {})
    val_summary["empirical_quantile_baseline"] = cqr_state.get("empirical_quantile_baseline", {})
    val_summary["cqr_cov_asymmetry_raw"] = cqr_state.get("cov_asymmetry_raw", {})
    val_summary["cqr_cov_asymmetry_resid"] = cqr_state.get("cov_asymmetry_resid", {})
    val_summary["cqr_sigma_w_source"] = cqr_state.get("sigma_w_source", "none")
    val_summary["cqr_strict_cal_dt_max"] = cqr_state.get("strict_cal_dt_max", float("nan"))
    val_summary["cqr_t_cut_cal"] = cqr_state.get("t_cut_cal", float("nan"))
    val_summary["cqr_n_overlap_pairs"] = int(cqr_state.get("n_overlap_pairs", 0))
    val_summary["cqr_temporal_strict_nonoverlap"] = bool(cqr_state.get("temporal_strict_nonoverlap", False))
    val_summary["cqr_n_cal"] = int(cqr_state.get("n_cal", 0))
    val_summary["cqr_weighted"] = bool(cqr_state.get("weighted", False))
    val_summary["cqr_temporal_blocked"] = bool(cqr_state.get("temporal_blocked", False))
    val_summary["mlp_sample_weight_policy"] = (
        "unweighted (sklearn MLPRegressor does not accept sample_weight)"
        if sample_weight_mode != "uniform"
        else "uniform"
    )

    return {
        "benchmark_df": df_benchmark,
        "prod_model_c": prod_model_c,
        "prod_model_w": prod_model_w,
        "scaler": scaler_full,
        "use_scaled": use_scaled,
        "is_baseline": is_baseline,
        "is_kalman": is_kalman,
        "is_ekf_hybrid": is_ekf_hybrid,
        "effective_model_name": chosen_model_name,
        "best_rmse_c": best_rmse_val,
        "w_floor": w_floor_full,
        "use_log_width": use_log_width,
        "train_scores": train_scores,
        "val_scores": val_scores,
        "cqr_state": cqr_state,
        "spatial_cv_df": spatial_cv_df,
        "horizon_cv_df": horizon_cv_df,
        "pi_coverage_df": pi_coverage_df,
        "validation_summary": val_summary,
        "holdout_y_true": [float(v) for v in y_c_test_resid],
        "holdout_y_pred": [float(v) for v in (holdout_c_pred_chosen if holdout_c_pred_chosen is not None else np.zeros_like(y_c_test_resid))],
        "holdout_tids": [int(t) for t in tids],
        "feature_importance_df": feat_imp_df,
        "training_pair_cap_applied": bool(df_samples.attrs.get("training_pair_cap_applied", False)),
        "n_training_samples": int(len(df_samples)),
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
    """Assembles an anisotropic per-transect corridor polygon along transect rays safely."""
    if len(sorted_tids) < 2:
        min_pad = max(1.0, float(np.min(hw_arr))) if len(hw_arr) > 0 else 1.0
        return _extract_valid_polygon(poly_geom.buffer(min_pad)) if not poly_geom.is_empty else Polygon()

    pts_lb_out: List[Tuple[float, float]] = []
    pts_rb_out: List[Tuple[float, float]] = []
    for i, tid in enumerate(sorted_tids):
        dc = float(c_future[i])
        dw = float(w_future[i])
        pad = float(hw_arr[i])
        if not (math.isfinite(dc) and math.isfinite(dw) and math.isfinite(pad)):
            continue
        pad = max(1.0, pad)
        t = t_data[tid]
        dl = dc + 0.5 * dw + pad
        dr = dc - 0.5 * dw - pad
        pts_lb_out.append((t["origin_x"] + dl * t["ux"], t["origin_y"] + dl * t["uy"]))
        pts_rb_out.append((t["origin_x"] + dr * t["ux"], t["origin_y"] + dr * t["uy"]))

    if len(pts_lb_out) < 2:
        min_pad = max(1.0, float(np.min(hw_arr))) if len(hw_arr) > 0 else 1.0
        return _extract_valid_polygon(poly_geom.buffer(min_pad)) if not poly_geom.is_empty else Polygon()

    aniso = _extract_valid_polygon(Polygon(pts_lb_out + pts_rb_out[::-1]))
    min_pad = max(1.0, float(np.nanmin(hw_arr))) if len(hw_arr) > 0 else 1.0
    parts = [g for g in (poly_geom, aniso, poly_geom.buffer(min_pad) if not poly_geom.is_empty else None) if g is not None and not g.is_empty]
    if not parts:
        return Polygon()
    return _extract_valid_polygon(unary_union(parts))


def _resolve_diagnostics_json_path(
    out_figures_dir: Optional[str],
    out_metrics_table: Optional[str],
    out_forecast_banklines: Optional[str],
    out_hazard_corridor: Optional[str],
) -> Optional[str]:
    for cand in (out_figures_dir,):
        if cand:
            return os.path.join(cand, DIAGNOSTICS_FILENAME)
    for cand in (out_metrics_table, out_forecast_banklines, out_hazard_corridor):
        if cand:
            container, _, driver = split_vector_target(cand)
            base_dir = os.path.dirname(os.path.abspath(container if driver in ("GPKG", "OpenFileGDB") else cand))
            return os.path.join(base_dir, DIAGNOSTICS_FILENAME)
    return None


def _save_forecast_diagnostics_json(path: str, payload: Dict[str, Any]) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(_json_sanitize(payload), f, indent=2)
    os.replace(tmp_path, path)
    return path


def forecast_migration(
    transects: str,
    intersects: str,
    baseline: Optional[str] = None,
    date_field: str = "Date",
    forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
    model_family: str = HISTGBR_MODEL,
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
    max_training_pairs_per_transect: Optional[int] = 120,
    max_temporal_folds: Optional[int] = 8,
    apply_persistence_fallback: bool = True,
    primary_max_horizon_year: int = 2050,
    enforce_monotone_envelope: bool = True,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
    morph_res: Optional[Dict[str, Any]] = None,
    transects_crs: Optional[Any] = None,
    causal_cache: Optional[Dict[Any, np.ndarray]] = None,
) -> ForecastResult:
    """
    Tool 3.1: Pure-Python River Channel Migration Forecaster.
    Never overwrites input `transects` in place (`write_output=False`).
    """
    canonical_model = resolve_model_name(model_family)

    if min_width_m is not None and float(min_width_m) < 0.0:
        raise ValueError(f"min_width_m must be >= 0.0, got {min_width_m}")
    if min_buffer_m is not None and float(min_buffer_m) < 0.0:
        raise ValueError(f"min_buffer_m must be >= 0.0, got {min_buffer_m}")

    u_method = str(uncertainty_method or "cqr").strip().lower()
    if u_method not in ("cqr", "ekf_hybrid", "empirical"):
        raise ValueError(
            f"uncertainty_method must be 'cqr', 'ekf_hybrid', or 'empirical', got {uncertainty_method!r}"
        )

    # Validate horizon token syntax early before heavy I/O
    parsed_horizons = parse_forecast_horizons(forecast_horizons)

    logger.info(
        "Tool 3.1 forecast_migration starting: model=%r (canonical=%r) horizons=%r uncertainty=%s strict_causal=%s",
        model_family,
        canonical_model,
        parsed_horizons,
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

    if transects_crs is not None:
        crs = transects_crs
    elif morph_res is not None and "crs" in morph_res:
        crs = morph_res["crs"]
    else:
        t_vl = read_vector(transects, layer=transects_layer)
        crs = t_vl.crs

    if morph_res is None:
        # NEVER overwrite user input transects in place
        morph_sig = inspect.signature(compute_morphometrics)
        morph_kwargs: Dict[str, Any] = {
            "transects": transects,
            "intersects": intersects,
            "baseline": baseline,
            "date_field": date_field,
            "out_transects": None,
            "transects_layer": transects_layer,
            "intersects_layer": intersects_layer,
            "baseline_layer": baseline_layer,
        }
        if "write_output" in morph_sig.parameters:
            morph_kwargs["write_output"] = False
        morph_res = compute_morphometrics(**morph_kwargs)
        if crs is None and "crs" in morph_res:
            crs = morph_res["crs"]

    records_df = morph_res["records_df"]
    sorted_tids = list(morph_res["sorted_tids"])
    n_transects = len(sorted_tids)
    if n_transects < 2:
        raise ValueError(f"forecast_migration requires at least 2 transects, got {n_transects}.")
    years = morph_res["years"]
    recent_yr = years[-1]

    # Validate that at least one requested horizon lies strictly in the future
    horizons = parse_forecast_horizons(parsed_horizons, recent_year=recent_yr)

    c_curr_arr = np.asarray(morph_res["c_curr_arr"], dtype=np.float64)
    w_curr_arr = np.asarray(morph_res["w_curr_arr"], dtype=np.float64)
    v_curr_arr = np.nan_to_num(np.asarray(morph_res["v_curr"], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)

    w_floor = _resolve_min_width_m(min_width_m, min_width_ratio, w_curr_arr)
    floor_68, floor_95 = _resolve_min_buffer_floors(min_buffer_m, min_buffer_ratio, w_curr_arr)

    # Low-risk per-Reach_ID floor isolation when Reach_ID exists with >= 2 reaches
    reach_ids = _extract_reach_ids_from_morph(morph_res, sorted_tids)
    if reach_ids is not None:
        w_floor_arr = np.full(n_transects, w_floor, dtype=np.float64)
        floor_68_arr = np.full(n_transects, floor_68, dtype=np.float64)
        floor_95_arr = np.full(n_transects, floor_95, dtype=np.float64)
        for r_val in sorted(set(reach_ids.tolist())):
            r_mask = reach_ids == r_val
            w_sub = w_curr_arr[r_mask]
            w_floor_arr[r_mask] = _resolve_min_width_m(min_width_m, min_width_ratio, w_sub)
            f68_r, f95_r = _resolve_min_buffer_floors(min_buffer_m, min_buffer_ratio, w_sub)
            floor_68_arr[r_mask] = f68_r
            floor_95_arr[r_mask] = f95_r
        w_floor_use: Union[float, np.ndarray] = w_floor_arr
        floor_68_use: Union[float, np.ndarray] = floor_68_arr
        floor_95_use: Union[float, np.ndarray] = floor_95_arr
    else:
        w_floor_use = w_floor
        floor_68_use = floor_68
        floor_95_use = floor_95

    shared_causal_cache: Dict[Any, np.ndarray] = causal_cache if causal_cache is not None else {}

    df_samples = build_training_matrix(
        morph_res,
        records_df,
        strict_causal_features=strict_causal_features,
        include_initial_zero_vel=include_initial_zero_vel,
        max_training_pairs_per_transect=max_training_pairs_per_transect,
        causal_cache=shared_causal_cache,
    )
    fit_res = train_and_benchmark(
        df_samples,
        morph_res,
        chosen_model_name=canonical_model,
        min_width_m=min_width_m,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
        include_extended_models=include_extended_models,
        max_temporal_folds=max_temporal_folds,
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

    spatial_cv_df = fit_res.get("spatial_cv_df", pd.DataFrame())
    horizon_cv_df = fit_res.get("horizon_cv_df", pd.DataFrame())
    if not spatial_cv_df.empty and (
        out_forecast_banklines or (out_metrics_table and not out_metrics_table.lower().endswith((".csv", ".json")))
    ):
        cv_target = (
            out_metrics_table
            if (out_metrics_table and not out_metrics_table.lower().endswith((".csv", ".json")))
            else out_forecast_banklines
        )
        if cv_target:
            c_path, _, c_drv = split_vector_target(cv_target)
            if c_drv in ("GPKG", "OpenFileGDB"):
                write_table(spatial_cv_df, c_path, layer="Spatial_Temporal_CV_Metrics")
                if not horizon_cv_df.empty:
                    write_table(horizon_cv_df, c_path, layer="Multi_Horizon_CV_Metrics")

    t_data = morph_res["transects_data"]
    prev_yr = years[-2] if len(years) > 1 else recent_yr

    if strict_causal_features:
        if recent_yr not in shared_causal_cache:
            shared_causal_cache[recent_yr] = _compute_causal_morph_features(morph_res, recent_yr)
        causal_recent: Union[np.ndarray, Dict[int, Sequence[float]]] = shared_causal_cache[recent_yr]
    else:
        cr_mat = np.zeros((n_transects, len(MORPH_FIELDS)), dtype=np.float64)
        tid_to_i = {int(tid): i for i, tid in enumerate(sorted_tids)}
        if "TransectID" in records_df.columns:
            for j, fname in enumerate(MORPH_FIELDS):
                if fname in records_df.columns:
                    vals = pd.to_numeric(records_df[fname], errors="coerce").to_numpy(dtype=np.float64)
                    tids_r = pd.to_numeric(records_df["TransectID"], errors="coerce").to_numpy()
                    for rv, tv in zip(vals, tids_r):
                        if np.isfinite(tv) and np.isfinite(rv) and int(tv) in tid_to_i:
                            cr_mat[tid_to_i[int(tv)], j] = float(rv)
        causal_recent = cr_mat

    # Pre-filter Kalman states ONCE per transect (never re-filtering across 5 horizons!)
    need_kf = bool(fit_res["is_kalman"] or fit_res.get("is_ekf_hybrid") or u_method == "ekf_hybrid")
    kf_states_c: List[Tuple[np.ndarray, np.ndarray, float]] = []
    kf_states_w: List[Tuple[np.ndarray, np.ndarray, float]] = []
    kf_engine_c = KinematicKalmanFilter(q_var=None, r_var=400.0)
    kf_engine_w = KinematicKalmanFilter(q_var=None, r_var=1600.0)
    if need_kf:
        p_c_df = morph_res["p_center"]
        p_w_df = morph_res["p_width"]
        for tid in sorted_tids:
            tid_i = int(tid)
            r_c = _get_uncy_series(morph_res, tid_i, years)
            r_w = [4.0 * r for r in r_c]
            raw_c = p_c_df.loc[tid_i, years].to_numpy(dtype=np.float64)
            raw_w = p_w_df.loc[tid_i, years].to_numpy(dtype=np.float64)
            kf_states_c.append(kf_engine_c.fit_state(years, raw_c, r_vars=r_c))
            kf_states_w.append(kf_engine_w.fit_state(years, raw_w, r_vars=r_w))

    lrr_latest = _compute_latest_historical_lrr(morph_res) if canonical_model == HMZ_MODEL else np.zeros(n_transects)
    w_prev_arr = (
        pd.to_numeric(morph_res["p_width"][prev_yr], errors="coerce").to_numpy(dtype=np.float64)
        if (len(years) > 1 and prev_yr in morph_res["p_width"].columns)
        else w_curr_arr
    )
    dt_r_latest = max(1.0 / 365.25, float(recent_yr - prev_yr)) if recent_yr != prev_yr else 1.0
    vw_curr_arr = np.where(np.isfinite(w_prev_arr) & (w_prev_arr > 0.0), (w_curr_arr - w_prev_arr) / dt_r_latest, 0.0)

    forecast_outputs: Dict[int, Dict[str, Any]] = {}
    horizon_rows: List[Dict[str, Any]] = []
    base_rmse = float(fit_res["best_rmse_c"])
    dt_ref = max(1.0, float(recent_yr - prev_yr)) if len(years) > 1 else 4.0
    cqr_state = fit_res["cqr_state"]
    dt_cal_max_meta = max(1.0, float(cqr_state.get("dt_cal_max", dt_ref)))
    val_summary_pre = fit_res.get("validation_summary", {})
    holdout_skill_val = val_summary_pre.get("temporal_holdout_skill_score")
    holdout_skill_f = float(holdout_skill_val) if (holdout_skill_val is not None and math.isfinite(float(holdout_skill_val))) else float("nan")
    st_skill_mean_val = val_summary_pre.get("spatiotemporal_block_cv_rmse_c_skill")
    st_skill_med_val = val_summary_pre.get("spatiotemporal_block_cv_rmse_c_skill_median")
    st_skill_mean_f = float(st_skill_mean_val) if (st_skill_mean_val is not None and math.isfinite(float(st_skill_mean_val))) else float("nan")
    st_skill_med_f = float(st_skill_med_val) if (st_skill_med_val is not None and math.isfinite(float(st_skill_med_val))) else float("nan")
    persistence_fallback_applied = False
    persistence_fallback_reason: Optional[str] = None
    effective_forecast_model = canonical_model
    fallback_triggers: List[str] = []
    if math.isfinite(holdout_skill_f) and holdout_skill_f <= 0.0:
        fallback_triggers.append(f"holdout Skill_Score_vs_ZeroChange={holdout_skill_f:.4f} <= 0")
    if math.isfinite(st_skill_mean_f) and st_skill_mean_f <= 0.0:
        fallback_triggers.append(f"ST-Block CV mean skill={st_skill_mean_f:.4f} <= 0")
    if math.isfinite(st_skill_med_f) and st_skill_med_f <= 0.0:
        fallback_triggers.append(f"ST-Block CV median skill={st_skill_med_f:.4f} <= 0")
    if apply_persistence_fallback and canonical_model not in BASELINE_MODEL_SET and fallback_triggers:
        persistence_fallback_applied = True
        effective_forecast_model = ZERO_CHANGE_MODEL
        persistence_fallback_reason = (
            f"Requested model {canonical_model!r} triggered Zero-Change Persistence fallback ("
            + "; ".join(fallback_triggers)
            + "); reverting point predictions to Zero-Change Persistence while retaining calibrated uncertainty corridors."
        )
        logger.warning(persistence_fallback_reason)

    c_curr_safe = np.nan_to_num(c_curr_arr, nan=0.0, posinf=0.0, neginf=0.0)
    w_curr_safe = np.maximum(w_floor_use, np.nan_to_num(w_curr_arr, nan=w_floor, posinf=w_floor, neginf=w_floor))
    prev_h68_arr: Optional[np.ndarray] = None
    prev_h95_arr: Optional[np.ndarray] = None
    primary_horizons: List[int] = []
    exploratory_horizons: List[int] = []

    for fut_yr in horizons:
        dt_fut = float(fut_yr - recent_yr)
        if dt_fut <= 0:
            continue

        X_arr = build_prediction_features(morph_res, causal_recent, dt_fut, w_floor)

        kf_c_arr = np.zeros(n_transects, dtype=np.float64)
        kf_w_arr = np.zeros(n_transects, dtype=np.float64)
        kf_std_arr = np.zeros(n_transects, dtype=np.float64)
        if need_kf:
            for i in range(n_transects):
                xc, pc, qc = kf_states_c[i]
                xw, pw, qw = kf_states_w[i]
                cp, _, c_std = kf_engine_c.propagate_state(xc, pc, qc, dt_fut)
                wp, _, _ = kf_engine_w.propagate_state(xw, pw, qw, dt_fut)
                kf_c_arr[i] = cp
                wf_i = float(w_floor_use[i]) if isinstance(w_floor_use, np.ndarray) else w_floor_use
                kf_w_arr[i] = max(wf_i, wp)
                kf_std_arr[i] = c_std

        if persistence_fallback_applied or canonical_model == ZERO_CHANGE_MODEL:
            c_future, w_future = c_curr_safe.copy(), w_curr_safe.copy()
        elif canonical_model == VEL_EXTRAP_MODEL:
            c_future = c_curr_safe + v_curr_arr * dt_fut
            w_future = np.maximum(w_floor_use, w_curr_safe + vw_curr_arr * dt_fut)
        elif canonical_model == HMZ_MODEL:
            c_future, w_future = _compute_hmz_predictions(
                c_curr_safe, w_curr_safe, np.full(n_transects, dt_fut), lrr_latest, w_floor
            )
            w_future = np.maximum(w_floor_use, w_future)
        elif fit_res["is_kalman"]:
            c_future, w_future = kf_c_arr, kf_w_arr
        else:
            X_eval = fit_res["scaler"].transform(X_arr) if fit_res["use_scaled"] else X_arr
            c_ml = c_curr_safe + fit_res["prod_model_c"].predict(X_eval)
            w_ml = _reconstruct_width(w_curr_safe, fit_res["prod_model_w"].predict(X_eval), w_floor, use_log_width)
            w_ml = np.maximum(w_floor_use, w_ml)
            if fit_res.get("is_ekf_hybrid"):
                c_future = 0.5 * (kf_c_arr + c_ml)
                w_future = np.maximum(w_floor_use, 0.5 * (kf_w_arr + w_ml))
            else:
                c_future, w_future = c_ml, w_ml

        c_future = np.where(np.isfinite(c_future), c_future, c_curr_safe)
        w_future = np.maximum(w_floor_use, np.where(np.isfinite(w_future), w_future, w_curr_safe))

        pts_c: List[Tuple[float, float]] = []
        pts_lb: List[Tuple[float, float]] = []
        pts_rb: List[Tuple[float, float]] = []
        for i, tid in enumerate(sorted_tids):
            t = t_data[tid]
            dc, dw = float(c_future[i]), float(w_future[i])
            pts_c.append((t["origin_x"] + dc * t["ux"], t["origin_y"] + dc * t["uy"]))
            dl = dc + 0.5 * dw
            dr = dc - 0.5 * dw
            pts_lb.append((t["origin_x"] + dl * t["ux"], t["origin_y"] + dl * t["uy"]))
            pts_rb.append((t["origin_x"] + dr * t["ux"], t["origin_y"] + dr * t["uy"]))

        shift = np.abs(c_future - c_curr_safe)

        # Unclipped physical uncertainty scaling (NO 1.30 freeze at >= 13.2 yr!)
        diffusive_rmse = max(1.0, base_rmse if math.isfinite(base_rmse) else 10.0) * math.sqrt(max(0.25, dt_fut / dt_ref))
        if u_method == "cqr":
            _, h68_arr, h95_arr = _predict_cqr_halfwidths(cqr_state, X_arr, dt_fut, floor_68_use, floor_95_use)
        elif u_method == "ekf_hybrid":
            kf_scale = max(0.5, base_rmse / max(1.0, float(np.mean(kf_std_arr)))) if (math.isfinite(base_rmse) and base_rmse > 0) else 1.0
            h68_arr = np.maximum(floor_68_use, kf_std_arr * min(2.0, kf_scale))
            h95_arr = np.maximum(floor_95_use, 1.96 * h68_arr)
        else:
            rmse_h = diffusive_rmse
            h68_arr = np.broadcast_to(np.maximum(floor_68_use, 1.0 * rmse_h), (n_transects,)).astype(np.float64, copy=True)
            h95_arr = np.broadcast_to(np.maximum(floor_95_use, 1.96 * rmse_h), (n_transects,)).astype(np.float64, copy=True)

        # Enforce cumulative non-decreasing uncertainty envelope across ordered ascending horizons
        if enforce_monotone_envelope:
            if prev_h68_arr is not None:
                h68_arr = np.maximum(prev_h68_arr, h68_arr)
            if prev_h95_arr is not None:
                h95_arr = np.maximum(prev_h95_arr, np.maximum(h68_arr * 1.25, h95_arr))
            prev_h68_arr = h68_arr.copy()
            prev_h95_arr = h95_arr.copy()

        rmse_h = float(np.sqrt(np.mean(h68_arr ** 2)))
        buf_68 = float(np.mean(h68_arr))
        buf_dist = float(np.mean(h95_arr))

        if int(fut_yr) <= int(primary_max_horizon_year):
            horizon_tier = "Observed_Span_Indicative" if dt_fut <= dt_cal_max_meta else "Primary_Extrapolated"
            primary_horizons.append(int(fut_yr))
        else:
            horizon_tier = "Exploratory_Speculative"
            exploratory_horizons.append(int(fut_yr))

        poly_geom = _extract_valid_polygon(Polygon(pts_lb + pts_rb[::-1])) if len(pts_lb) >= 2 else Polygon()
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
            "horizon_tier": horizon_tier,
        }
        horizon_rows.append({
            "Year": int(fut_yr),
            "Horizon_dt": float(dt_fut),
            "Mean_Width_m": round(float(np.mean(w_future)), 2),
            "Std_Width_m": round(float(np.std(w_future)), 2),
            "Mean_Shift_m": round(float(np.mean(shift)), 2),
            "Max_Shift_m": round(float(np.max(shift)), 2),
            # Planar work-CRS area (UTM/corridor_tmerc); differs from ellipsoidal area by k_area (~0.04-0.45% on wide corridors)
            "Chan_Area_sqkm": round(float(poly_geom.area) / 1e6, 2),
            "RMS_h68_m": round(rmse_h, 1),
            "RMSE_m": round(rmse_h, 1),
            "Buf_68_m": round(buf_68, 1),
            "Buf_95_m": round(buf_dist, 1),
            "Corr_Area_sqkm": round(float(corr_geom.area) / 1e6, 2),
            "Uncertainty_Method": u_method.upper(),
            "Horizon_Tier": horizon_tier,
            "Persistence_Fallback_Applied": bool(persistence_fallback_applied),
            "Holdout_Skill_Score": round(holdout_skill_f, 4) if math.isfinite(holdout_skill_f) else float("nan"),
        })

    horizon_summary_df = pd.DataFrame(horizon_rows)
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
                "Hazard_Zone": f"95% Prediction Interval (PI) Hazard Corridor ({fut_yr})",
            })
        if all_bufs:
            master_env = _extract_valid_polygon(unary_union(all_bufs))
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
                "Hazard_Zone": f"Cumulative Maximum Indicative Corridor ({min(forecast_outputs.keys())}-{max_yr_env})",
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
                {
                    "Tier_Level": 1,
                    "Tier_Name": "Tier 1: Projected Wetted Channel",
                    "Buffer_m": 0.0,
                    "Area_sqkm": round(tier1.area / 1e6, 2),
                    "Description": f"Projected outer wetted channel boundary for {max_yr}.",
                },
                {
                    "Tier_Level": 2,
                    "Tier_Name": "Tier 2: 1-Sigma Moderate Hazard (68% PI)",
                    "Buffer_m": round(buf_68, 1),
                    "Area_sqkm": round(tier2.area / 1e6, 2),
                    "Description": f"Indicative moderate lateral erosion zone (68% Prediction Interval) by {max_yr}.",
                },
                {
                    "Tier_Level": 3,
                    "Tier_Name": "Tier 3: 2-Sigma Indicative Corridor (95% PI)",
                    "Buffer_m": round(buf_95, 1),
                    "Area_sqkm": round(tier3.area / 1e6, 2),
                    "Description": (
                        f"Indicative migration corridor (screen-level; requires hydraulic/geotechnical "
                        f"& embankment review) by {max_yr}."
                    ),
                },
            ],
            crs=crs,
        )

    val_summary = fit_res.get("validation_summary", {})
    model_metadata: Dict[str, Any] = {
        "chosen_model_name": model_family,
        "requested_model_name": canonical_model,
        "effective_model_name": effective_forecast_model,
        "persistence_fallback_applied": bool(persistence_fallback_applied),
        "persistence_fallback_reason": persistence_fallback_reason,
        "recent_year": float(recent_yr),
        "horizons": horizons,
        "primary_max_horizon_year": int(primary_max_horizon_year),
        "primary_horizons": primary_horizons,
        "exploratory_horizons": exploratory_horizons,
        "monotone_envelope_enforced": bool(enforce_monotone_envelope),
        "uncertainty_method": u_method,
        "cqr_sigma_w_pooled_m": round(float(cqr_state.get("sigma_w_cal", 0.0)), 2),
        "cqr_sigma_w_source": cqr_state.get("sigma_w_source", "none"),
        "cqr_horizon_bins": cqr_state.get("horizon_bins", []),
        "cqr_eq6_formula": (
            "h_p = max(floor_p, sqrt((max(c_floor, 0.5*(q_hi - q_lo) + q_adj_p) * horizon_scale)^2 "
            "+ (0.5 * z_p * sigma_w_resid_bin * horizon_scale)^2)), h95 >= 1.25 * h68"
        ),
        "cov_asymmetry_raw": cqr_state.get("cov_asymmetry_raw", {}),
        "cov_asymmetry_resid": cqr_state.get("cov_asymmetry_resid", {}),
        "empirical_quantile_baseline": cqr_state.get("empirical_quantile_baseline", {}),
        "holdout_vs_cqr_note": (
            "horizon_summary_df.RMS_h68_m (and backward-compatible alias RMSE_m) is the RMS "
            "of bankline 68% PI half-widths (sqrt(mean(h68^2)), combining quantile half-width "
            "0.5*(q84-q16), conformal residual adjustment q68_adj, and horizon-binned "
            "0.5*sigma_w_resid across strictly non-overlapping blocked OOF years), NOT the "
            "single-year latest holdout centerline RMSE."
        ),
        "sample_weight_mode": sample_weight_mode,
        "strict_causal_features": bool(strict_causal_features),
        "use_log_width": bool(use_log_width),
        "min_width_used_m": round(w_floor, 3),
        "transect_spacing_median_m": val_summary.get("transect_spacing_median_m"),
        "physical_buffer_target_transects": val_summary.get("physical_buffer_target_transects"),
        "applied_buffer_transects": val_summary.get("spatial_buffer_transects"),
        "n_transects": int(n_transects),
        "n_epochs": int(len(years)),
        "n_training_samples": int(fit_res.get("n_training_samples", len(df_samples))),
        "training_pair_cap_applied": bool(fit_res.get("training_pair_cap_applied", False)),
        "mlp_sample_weight_policy": val_summary.get("mlp_sample_weight_policy", "uniform"),
        "train_loss_label": "Holdout MSE Trajectory",
        "disclaimer": (
            "Indicative migration corridor (screen-level; requires hydraulic/geotechnical "
            "& embankment review). Not a statutory setback determination."
        ),
    }

    diag_path_target = _resolve_diagnostics_json_path(
        out_figures_dir, out_metrics_table, out_forecast_banklines, out_hazard_corridor
    )
    diag_written: Optional[str] = None
    pi_coverage_df = fit_res.get("pi_coverage_df", pd.DataFrame())
    if diag_path_target:
        diag_payload = {
            "schema_version": "1.1",
            "benchmark_df": df_benchmark,
            "horizon_summary_df": horizon_summary_df,
            "cv_df": spatial_cv_df,
            "horizon_cv_df": horizon_cv_df,
            "pi_coverage_df": pi_coverage_df,
            "train_scores": list(fit_res.get("train_scores") or []),
            "val_scores": list(fit_res.get("val_scores") or []),
            "feature_importances": fit_res.get("feature_importance_df", pd.DataFrame()),
            "holdout_y_true": list(fit_res.get("holdout_y_true") or []),
            "holdout_y_pred": list(fit_res.get("holdout_y_pred") or []),
            "holdout_tids": list(fit_res.get("holdout_tids") or []),
            "validation_summary": val_summary,
            "model_metadata": model_metadata,
            "predictability_limits": PREDICTABILITY_LIMITS,
        }
        try:
            diag_written = _save_forecast_diagnostics_json(diag_path_target, diag_payload)
        except Exception as exc:
            logger.warning("Could not save %s to %s: %s", DIAGNOSTICS_FILENAME, diag_path_target, exc)

    result = ForecastResult(
        benchmark_df=df_benchmark,
        horizon_summary_df=horizon_summary_df,
        horizons=horizons,
        model_family=canonical_model,
        best_rmse_c=base_rmse,
        out_forecast_banklines=bank_written,
        out_forecast_centerlines=center_written,
        out_forecast_polygons=poly_written,
        out_hazard_corridor=haz_written,
        out_risk_zoning=risk_written,
        out_metrics_table=metrics_written,
        out_diagnostics_json=diag_written,
        figures={},
        forecast_outputs=forecast_outputs,
        train_scores=list(fit_res.get("train_scores") or []),
        val_scores=list(fit_res.get("val_scores") or []),
        spatial_cv_df=spatial_cv_df,
        horizon_cv_df=horizon_cv_df,
        validation_summary=val_summary,
        model_metadata=model_metadata,
        predictability_limits=list(PREDICTABILITY_LIMITS),
        uncertainty_method=u_method,
        min_width_used_m=round(w_floor, 3),
        holdout_y_true=list(fit_res.get("holdout_y_true") or []),
        holdout_y_pred=list(fit_res.get("holdout_y_pred") or []),
        holdout_tids=list(fit_res.get("holdout_tids") or []),
        feature_importance_df=fit_res.get("feature_importance_df", pd.DataFrame()),
        pi_coverage_df=pi_coverage_df,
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
        "Tool 3.1 forecast_migration complete: model=%r best_rmse_c=%.3f m, horizons=%s -> %s",
        canonical_model,
        base_rmse,
        horizons,
        bank_written,
    )
    return result
