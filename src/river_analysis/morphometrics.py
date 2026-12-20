# -*- coding: utf-8 -*-
"""
river_analysis.morphometrics
============================

Tool 3: Pure-Python (ZERO ArcPy) Bankline Morphometrics & Kinematics Calculator
computing all 29 canonical morphodynamic/kinematic parameters across 7 physical
families plus true orthogonal bank-to-bank wetted width (`Normal_Wetted_Width_m`).

Version 1 upgrades:
  - Auto-reprojects `EPSG:3857` (Web Mercator) inputs to local UTM via
    `DynamicUTMTransformer` (`Scale_Correction_k = 1.0` in true UTM).
  - Preserves exact `datetime.date` fractional years (`(d - d_0).days / 365.25`)
    and computes velocity volatility (`std(dC / dt)`).
  - Uses unified deterministic omega-bend multi-hit disambiguation (`disambiguate_bank_hits`)
    and `pivot_table(..., aggfunc="first")` (zero `.pivot()` crashes).
  - Suppresses both `Accel_C_m_yr2` and `Historical_LRR_R2` (`NaN`/`None`) when `< 3` epochs.
  - Replaces raw unsmoothed Menger curvature, index lags (`Lag_Up1..5`), index
    `k_win = 5`, and `|i - j| > 15` neck checks with scale-invariant arc-length
    and channel-width (`W_mean`) normalized geometry (`curvature_smooth_window_w`,
    `lag_w_multiples`, `sinuosity_window_w`, `neck_min_arc_w`, `Normal_Wetted_Width_m`).
"""

from __future__ import annotations

import datetime
import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from shapely.geometry import LineString, Point

from river_analysis.change import (
    disambiguate_bank_hits,
    pair_complementary_bank_dates,
    reproject_layers_if_web_mercator,
    resolve_date_field,
    resolve_uncy_field,
)
from river_analysis.io import parse_date_value, read_vector, write_vector

logger = logging.getLogger(__name__)

MORPHOMETRIC_FIELDS: List[Tuple[str, str, str]] = [
    ("C_curr_m", "DOUBLE", "Current Centerline Distance"),
    ("W_curr_m", "DOUBLE", "Current Channel Width"),
    ("Vel_C_m_yr", "DOUBLE", "Migration Velocity (m/yr)"),
    ("Accel_C_m_yr2", "DOUBLE", "Migration Acceleration (m/yr2)"),
    ("Vel_W_m_yr", "DOUBLE", "Width Expansion Rate (m/yr)"),
    ("Curv_Center_1_m", "DOUBLE", "Centerline Curvature (1/m)"),
    ("Radius_Rc_m", "DOUBLE", "Curvature Radius Rc (m)"),
    ("Hickin_Rc_W", "DOUBLE", "Hickin-Nanson Ratio (Rc/W)"),
    ("Curv_LB_1_m", "DOUBLE", "Left Bank Curvature (1/m)"),
    ("Curv_RB_1_m", "DOUBLE", "Right Bank Curvature (1/m)"),
    ("Curv_Lag_Up1", "DOUBLE", "Curvature Lag Upstream 1"),
    ("Curv_Lag_Up2", "DOUBLE", "Curvature Lag Upstream 2"),
    ("Curv_Lag_Up3", "DOUBLE", "Curvature Lag Upstream 3"),
    ("Curv_Lag_Up4", "DOUBLE", "Curvature Lag Upstream 4"),
    ("Curv_Lag_Up5", "DOUBLE", "Curvature Lag Upstream 5"),
    ("Curv_Grad", "DOUBLE", "Spatial Curvature Gradient (1/m2)"),
    ("Sinuosity_Local", "DOUBLE", "Local Sinuosity Index"),
    ("Deflect_Angle_deg", "DOUBLE", "Bend Deflection Angle (deg)"),
    ("Bend_Rel_Pos", "DOUBLE", "Relative Bend Position (0..1)"),
    ("Norm_Width", "DOUBLE", "Normalized Channel Width"),
    ("Asymmetry_Ratio", "DOUBLE", "Migration Asymmetry Ratio"),
    ("Neck_Dist_m", "DOUBLE", "Meander Neck Distance (m)"),
    ("Neck_Width_Ratio", "DOUBLE", "Neck-to-Width Ratio"),
    ("Disp_Volatility", "DOUBLE", "Velocity Volatility (m/yr)"),
    ("Historical_LRR_R2", "DOUBLE", "Historical Linearity R2"),
    ("Spatial_Var_Disp", "DOUBLE", "Spatial Variance of Velocity"),
    ("WLR_C_m_yr", "DOUBLE", "Weighted Centerline Migration Rate (m/yr)"),
    ("WLR_C_R2", "DOUBLE", "Weighted Migration Linearity R2"),
    ("Scale_Correction_k", "DOUBLE", "Geodetic Metric Scale Factor"),
]


def _compute_menger_curvature(x_arr: np.ndarray, y_arr: np.ndarray) -> np.ndarray:
    n = len(x_arr)
    k_arr = np.zeros(n, dtype=np.float64)
    if n < 3:
        return k_arr
    for i in range(1, n - 1):
        p1 = (x_arr[i - 1], y_arr[i - 1])
        p2 = (x_arr[i], y_arr[i])
        p3 = (x_arr[i + 1], y_arr[i + 1])
        area2 = (p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0])
        d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
        d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
        denom = d12 * d23 * d31
        k_arr[i] = (2.0 * area2) / denom if denom > 1e-9 else 0.0
    k_arr[0] = k_arr[1]
    k_arr[-1] = k_arr[-2]
    return k_arr


def _cumulative_arc_length(x_arr: np.ndarray, y_arr: np.ndarray) -> np.ndarray:
    n = len(x_arr)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    s = np.zeros(n, dtype=np.float64)
    if n == 1:
        return s
    diffs = np.hypot(np.diff(x_arr), np.diff(y_arr))
    s[1:] = np.cumsum(diffs)
    return s


def _compute_smoothed_spline_curvature(
    x_arr: np.ndarray,
    y_arr: np.ndarray,
    smooth_window_m: float,
) -> np.ndarray:
    """
    Resamples polyline `(x_arr, y_arr)` onto a uniform arc-length grid, applies
    physical arc-length Gaussian smoothing (`sigma_s = 0.25 * smooth_window_m`),
    and computes analytical parametric curvature `(x'y'' - y'x'') / (x'^2 + y'^2)^(3/2)`
    interpolated back to the original arc-length stations `s`.
    """
    n = len(x_arr)
    if n < 3:
        return np.zeros(n, dtype=np.float64)
    s = _cumulative_arc_length(x_arr, y_arr)
    total_len = float(s[-1])
    if n < 5 or total_len <= 1e-6:
        return _compute_menger_curvature(x_arr, y_arr)

    # Ensure strictly monotonic arc length for interpolation
    s_mono = s.copy()
    for i in range(1, n):
        if s_mono[i] <= s_mono[i - 1]:
            s_mono[i] = s_mono[i - 1] + 1e-6

    ds_med = float(np.median(np.diff(s_mono)))
    target_ds = max(total_len / 5000.0, min(ds_med * 0.5, max(1e-3, smooth_window_m * 0.1) if smooth_window_m > 0 else ds_med * 0.5))
    target_ds = max(1e-3, target_ds)
    n_u = max(25, min(6000, int(math.ceil(total_len / target_ds)) + 1))
    s_u = np.linspace(0.0, s_mono[-1], n_u)
    ds_u = float(s_u[1] - s_u[0])

    xu = np.interp(s_u, s_mono, x_arr)
    yu = np.interp(s_u, s_mono, y_arr)

    if smooth_window_m > 0.0:
        sigma_s = max(ds_u, 0.25 * float(smooth_window_m))
        sigma_steps = sigma_s / ds_u
        k_half = min(n_u // 3, max(1, int(round(3.0 * sigma_steps))))
        if k_half >= 1:
            kx = np.arange(-k_half, k_half + 1, dtype=np.float64)
            kernel = np.exp(-0.5 * (kx / sigma_steps) ** 2)
            kernel /= kernel.sum()
            pad_x = np.pad(xu, (k_half, k_half), mode="edge")
            pad_y = np.pad(yu, (k_half, k_half), mode="edge")
            xu = np.convolve(pad_x, kernel, mode="valid")
            yu = np.convolve(pad_y, kernel, mode="valid")

    xp = np.gradient(xu, ds_u)
    yp = np.gradient(yu, ds_u)
    xpp = np.gradient(xp, ds_u)
    ypp = np.gradient(yp, ds_u)

    speed2 = xp * xp + yp * yp
    denom = np.power(np.maximum(speed2, 1e-12), 1.5)
    kappa_u = (xp * ypp - yp * xpp) / denom
    # Clamp boundary finite-difference edge artifacts
    if len(kappa_u) >= 4:
        kappa_u[0] = kappa_u[1]
        kappa_u[-1] = kappa_u[-2]

    return np.interp(s_mono, s_u, kappa_u)


def _compute_local_normal_widths(
    cx: np.ndarray,
    cy: np.ndarray,
    lx: np.ndarray,
    ly: np.ndarray,
    rx: np.ndarray,
    ry: np.ndarray,
    w_ray: np.ndarray,
) -> np.ndarray:
    """
    Computes orthogonal bank-to-bank wetted width (`Normal_Wetted_Width_m`) at each
    station by projecting normal rays perpendicular to the local centerline
    tangent to intersect the contemporary Left and Right bank polylines.
    """
    n = len(cx)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    if n == 1:
        return w_ray.copy()

    lb_line = LineString(list(zip(lx.tolist(), ly.tolist())))
    rb_line = LineString(list(zip(rx.tolist(), ry.tolist())))
    s_c = _cumulative_arc_length(cx, cy)
    s_mono = s_c.copy()
    for i in range(1, n):
        if s_mono[i] <= s_mono[i - 1]:
            s_mono[i] = s_mono[i - 1] + 1e-6

    tx = np.gradient(cx, s_mono)
    ty = np.gradient(cy, s_mono)
    normal_w = np.zeros(n, dtype=np.float64)

    for i in range(n):
        tn = math.hypot(float(tx[i]), float(ty[i]))
        if tn <= 1e-9:
            normal_w[i] = max(float(w_ray[i]), 1e-3)
            continue
        ux = float(tx[i]) / tn
        uy = float(ty[i]) / tn
        # Unit normal perpendicular to centerline
        nx, ny = -uy, ux
        span = max(float(w_ray[i]) * 2.5, 10.0)
        p_c = Point(float(cx[i]), float(cy[i]))
        p_neg = (float(cx[i]) - span * nx, float(cy[i]) - span * ny)
        p_pos = (float(cx[i]) + span * nx, float(cy[i]) + span * ny)
        norm_ray = LineString([p_neg, p_pos])

        def _nearest_hit_dist(bank_line: LineString) -> float:
            inter = norm_ray.intersection(bank_line)
            if not inter.is_empty:
                if inter.geom_type == "Point":
                    return float(p_c.distance(inter))
                if inter.geom_type in ("MultiPoint", "GeometryCollection"):
                    pts = [g for g in inter.geoms if g.geom_type == "Point"]
                    if pts:
                        return float(min(p_c.distance(pt) for pt in pts))
                if inter.geom_type == "LineString" and len(inter.coords) > 0:
                    return float(p_c.distance(Point(inter.coords[len(inter.coords) // 2])))
            return float(p_c.distance(bank_line))

        dl = _nearest_hit_dist(lb_line)
        dr = _nearest_hit_dist(rb_line)
        w_n = dl + dr
        # Normal width should not exceed oblique ray width except tiny numerical margin
        if w_ray[i] > 0:
            w_n = min(w_n, float(w_ray[i]) * 1.05)
        normal_w[i] = max(w_n, 1e-3)

    return normal_w


def _find_col(cols: Sequence[str], candidates: Sequence[str], fallback_sub: str) -> str:
    cmap = {c.lower(): c for c in cols}
    for cand in candidates:
        if cand.lower() in cmap:
            return cmap[cand.lower()]
    for col in cols:
        if fallback_sub in col.lower():
            return col
    raise ValueError(f"Could not find column matching {candidates} in {list(cols)}")


def compute_morphometrics(
    transects: str,
    intersects: str,
    baseline: Optional[str] = None,
    date_field: str = "Date",
    out_transects: Optional[str] = None,
    *,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
    curvature_smooth_window_w: float = 1.0,
    lag_w_multiples: Sequence[float] = (0.5, 1.0, 2.0, 3.0, 5.0),
    sinuosity_window_w: float = 10.0,
    spatial_var_window_w: float = 5.0,
    neck_min_arc_w: float = 4.0,
    min_bend_arc_w: float = 0.5,
    min_bend_curv_w: float = 0.01,
    max_rc_w_cap: float = 50.0,
    multi_hit_policy: str = "continuity",
    default_uncy_m: float = 10.0,
    epoch_pair_tolerance_days: int = 30,
) -> Dict[str, Any]:
    """
    Tool 3: Computes all 29 canonical morphodynamic & kinematic fields across 7
    families plus `Normal_Wetted_Width_m` on `transects` (or writes to `out_transects`).
    """
    t_vl = read_vector(transects, layer=transects_layer)
    i_vl = read_vector(intersects, layer=intersects_layer, target_crs=t_vl.crs)

    [t_vl, i_vl], crs_info = reproject_layers_if_web_mercator(
        [t_vl, i_vl], context_label="Tool 2.3 (compute_morphometrics)"
    )
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected or Geographic Coordinate System.")

    t_cols = list(t_vl.records[0].keys()) if t_vl.records else []
    t_tid_col = _find_col(t_cols, ["TransectID", "Transect_ID", "TransectId"], "transect")

    transects_data: Dict[int, Dict[str, Any]] = {}
    for geom, rec in zip(t_vl.geometries, t_vl.records):
        if geom is None or geom.is_empty:
            continue
        tid = rec.get(t_tid_col)
        if tid is None:
            continue
        coords = list(geom.geoms[0].coords if hasattr(geom, "geoms") else geom.coords)
        if len(coords) < 2:
            continue
        x0, y0 = coords[0][0], coords[0][1]
        x1, y1 = coords[-1][0], coords[-1][1]
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        ux = dx / length if length > 0 else 1.0
        uy = dy / length if length > 0 else 0.0
        transects_data[int(tid)] = {
            "geom": geom,
            "origin_x": float(x0),
            "origin_y": float(y0),
            "ux": float(ux),
            "uy": float(uy),
            "length": float(length),
        }

    sorted_tids = sorted(transects_data.keys())
    n_transects = len(sorted_tids)
    if n_transects == 0:
        raise ValueError("No valid transect geometries found.")

    i_cols = list(i_vl.records[0].keys()) if i_vl.records else []
    i_tid_col = _find_col(i_cols, ["TransectID", "Transect_ID", "TransectId"], "transect")
    i_bank_col = _find_col(i_cols, ["Bank_Side", "Bank Side", "Bank", "Side"], "bank")
    i_date_col = resolve_date_field(i_cols, date_field)
    uncy_col = resolve_uncy_field(i_cols)

    raw_hit_items: List[Dict[str, Any]] = []
    for geom, rec in zip(i_vl.geometries, i_vl.records):
        if geom is None or geom.is_empty:
            continue
        tid_raw = rec.get(i_tid_col)
        dt_obj = parse_date_value(rec.get(i_date_col))
        side_raw = rec.get(i_bank_col)
        if tid_raw is None or dt_obj is None or side_raw is None:
            continue
        tid_int = int(tid_raw)
        if tid_int not in transects_data:
            continue
        pt = geom.centroid if geom.geom_type != "Point" else geom
        td = transects_data[tid_int]
        dist = (pt.x - td["origin_x"]) * td["ux"] + (pt.y - td["origin_y"]) * td["uy"]
        uncy_val = float(rec[uncy_col]) if (uncy_col and rec.get(uncy_col) is not None) else float(default_uncy_m)
        side_code = "L" if str(side_raw).strip().upper().startswith("L") else "R"
        raw_hit_items.append({
            "tid": tid_int,
            "date": dt_obj,
            "side": side_code,
            "Side": "Left" if side_code == "L" else "Right",
            "dist": float(dist),
            "Uncy": uncy_val,
            "X": float(pt.x),
            "Y": float(pt.y),
        })

    if not raw_hit_items:
        raise ValueError("No matching intersection records found for morphometrics calculation.")

    date_map, epoch_frac_map, paired_groups = pair_complementary_bank_dates(
        raw_hit_items, tolerance_days=epoch_pair_tolerance_days
    )
    if paired_groups:
        logger.info(
            "Paired %d complementary single-bank survey group(s) in morphometrics: %s",
            len(paired_groups),
            [(str(rep), [str(x) for x in grp]) for rep, grp in paired_groups],
        )
    for item in raw_hit_items:
        item["date"] = date_map.get(item["date"], item["date"])

    # Unified deterministic multi-hit disambiguation shared with Tools 2.1 and 2.2
    resolved_hits = disambiguate_bank_hits(raw_hit_items, sorted_tids=sorted_tids, policy=multi_hit_policy)
    clean_records = []
    dates_set = set()
    for (tid_int, dt_obj, side_code), item in resolved_hits.items():
        dates_set.add(dt_obj)
        clean_records.append({
            "TransectID": tid_int,
            "Side": "Left" if side_code == "L" else "Right",
            "Date": dt_obj,
            "Year": dt_obj.year,
            "Dist": float(item["dist"]),
            "Uncy": float(item["Uncy"]),
        })

    dates_sorted = sorted(dates_set)
    f_0 = epoch_frac_map.get(dates_sorted[0], float(dates_sorted[0].year))
    t_rel_arr = np.array(
        [
            epoch_frac_map.get(d, d.year + (d - datetime.date(d.year, 1, 1)).days / 365.25) - f_0
            for d in dates_sorted
        ],
        dtype=np.float64,
    )
    raw_years = [d.year for d in dates_sorted]
    years_unique = len(raw_years) == len(set(raw_years))
    if years_unique:
        col_keys: List[Any] = raw_years
    else:
        col_keys = [
            round(epoch_frac_map.get(d, d.year + (d - datetime.date(d.year, 1, 1)).days / 365.25), 4)
            for d in dates_sorted
        ]
    date_to_col = dict(zip(dates_sorted, col_keys))

    df_hits = pd.DataFrame(clean_records)
    df_hits["EpochKey"] = df_hits["Date"].map(date_to_col)

    df_left = df_hits[df_hits["Side"] == "Left"].sort_values(["TransectID", "EpochKey", "Dist"], ascending=[True, True, False])
    df_right = df_hits[df_hits["Side"] == "Right"].sort_values(["TransectID", "EpochKey", "Dist"], ascending=[True, True, True])

    # Safe pivot_table with deterministic single-value aggregation (no .pivot() crash)
    p_left = df_left.pivot_table(index="TransectID", columns="EpochKey", values="Dist", aggfunc="first").reindex(sorted_tids)
    p_right = df_right.pivot_table(index="TransectID", columns="EpochKey", values="Dist", aggfunc="first").reindex(sorted_tids)
    p_uncy_l = df_left.pivot_table(index="TransectID", columns="EpochKey", values="Uncy", aggfunc="first").reindex(sorted_tids)
    p_uncy_r = df_right.pivot_table(index="TransectID", columns="EpochKey", values="Uncy", aggfunc="first").reindex(sorted_tids)

    p_left = p_left.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)
    p_right = p_right.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)
    p_uncy_l = p_uncy_l.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)
    p_uncy_r = p_uncy_r.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)

    # Error-propagated midpoint uncertainty: sigma_C = 0.5 * sqrt(sigma_L^2 + sigma_R^2)
    ul_filled = p_uncy_l.fillna(p_uncy_r).fillna(float(default_uncy_m))
    ur_filled = p_uncy_r.fillna(p_uncy_l).fillna(float(default_uncy_m))
    p_uncy = 0.5 * np.sqrt(ul_filled.pow(2) + ur_filled.pow(2))

    p_center = (p_left + p_right) / 2.0
    p_width = (p_left - p_right).abs()

    recent_key = col_keys[-1]
    prev_key = col_keys[-2] if len(col_keys) > 1 else col_keys[-1]
    prev2_key = col_keys[-3] if len(col_keys) > 2 else prev_key
    dt_recent = max(1.0 / 365.25, float(t_rel_arr[-1] - t_rel_arr[-2])) if len(t_rel_arr) > 1 else 1.0
    dt_prev = max(1.0 / 365.25, float(t_rel_arr[-2] - t_rel_arr[-3])) if len(t_rel_arr) > 2 else 1.0

    # For latest snapshot spatial arrays, fall back across epochs only if a specific transect lacks recent_key
    c_curr_arr = p_center.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)
    w_curr_arr = p_width.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)
    l_curr_arr = p_left.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)
    r_curr_arr = p_right.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)

    cx_curr = np.zeros(n_transects, dtype=np.float64)
    cy_curr = np.zeros(n_transects, dtype=np.float64)
    lx_curr = np.zeros(n_transects, dtype=np.float64)
    ly_curr = np.zeros(n_transects, dtype=np.float64)
    rx_curr = np.zeros(n_transects, dtype=np.float64)
    ry_curr = np.zeros(n_transects, dtype=np.float64)

    for i, tid in enumerate(sorted_tids):
        t = transects_data[tid]
        cx_curr[i] = t["origin_x"] + c_curr_arr[i] * t["ux"]
        cy_curr[i] = t["origin_y"] + c_curr_arr[i] * t["uy"]
        lx_curr[i] = t["origin_x"] + l_curr_arr[i] * t["ux"]
        ly_curr[i] = t["origin_y"] + l_curr_arr[i] * t["uy"]
        rx_curr[i] = t["origin_x"] + r_curr_arr[i] * t["ux"]
        ry_curr[i] = t["origin_y"] + r_curr_arr[i] * t["uy"]

    # True local bank-normal channel width
    normal_width_arr = _compute_local_normal_widths(
        cx_curr, cy_curr, lx_curr, ly_curr, rx_curr, ry_curr, w_curr_arr
    )
    finite_nw = normal_width_arr[np.isfinite(normal_width_arr)]
    w_mean = max(float(np.mean(finite_nw)) if len(finite_nw) > 0 else 100.0, 1e-3)

    # Family 1: Kinematics & Temporal Derivatives (fractional-year dt, no fake ffill zeros)
    v_curr = np.full(n_transects, np.nan, dtype=np.float64)
    accel = np.full(n_transects, np.nan, dtype=np.float64)
    w_exp = np.full(n_transects, np.nan, dtype=np.float64)
    volatility = np.zeros(n_transects, dtype=np.float64)
    r2_linear = np.full(n_transects, np.nan, dtype=np.float64)
    wlr_c = np.zeros(n_transects, dtype=np.float64)
    wlr_c_r2 = np.full(n_transects, np.nan, dtype=np.float64)
    delta_l = np.full(n_transects, np.nan, dtype=np.float64)
    delta_r = np.full(n_transects, np.nan, dtype=np.float64)

    c_mat = p_center.to_numpy(dtype=np.float64)
    w_mat = p_width.to_numpy(dtype=np.float64)
    l_mat = p_left.to_numpy(dtype=np.float64)
    r_mat = p_right.to_numpy(dtype=np.float64)
    u_mat = p_uncy.to_numpy(dtype=np.float64)

    for i in range(n_transects):
        valid_mask = np.isfinite(c_mat[i]) & np.isfinite(w_mat[i])
        t_v = t_rel_arr[valid_mask]
        c_v = c_mat[i, valid_mask]
        w_v = w_mat[i, valid_mask]
        l_v = l_mat[i, valid_mask]
        r_v = r_mat[i, valid_mask]
        u_v = np.maximum(0.1, u_mat[i, valid_mask])

        if len(t_v) >= 2:
            dt_last = max(1.0 / 365.25, float(t_v[-1] - t_v[-2]))
            v_curr[i] = (c_v[-1] - c_v[-2]) / dt_last
            w_exp[i] = (w_v[-1] - w_v[-2]) / dt_last
            delta_l[i] = l_v[-1] - l_v[-2]
            delta_r[i] = r_v[-1] - r_v[-2]
            step_dts = np.maximum(1.0 / 365.25, np.diff(t_v))
            step_vels = np.diff(c_v) / step_dts
            volatility[i] = float(np.std(step_vels)) if len(step_vels) > 0 else 0.0
        else:
            v_curr[i] = 0.0
            w_exp[i] = 0.0
            delta_l[i] = 0.0
            delta_r[i] = 0.0
            volatility[i] = 0.0

        if len(t_v) >= 3:
            dt_last = max(1.0 / 365.25, float(t_v[-1] - t_v[-2]))
            dt_prev_i = max(1.0 / 365.25, float(t_v[-2] - t_v[-3]))
            v_prev_i = (c_v[-2] - c_v[-3]) / dt_prev_i
            accel[i] = (v_curr[i] - v_prev_i) / (0.5 * (dt_last + dt_prev_i))

        if len(t_v) >= 2 and np.ptp(t_v) > 0:
            slope, intercept = np.polyfit(t_v, c_v, 1)
            if len(t_v) >= 3:
                y_pred = slope * t_v + intercept
                ss_res = float(np.sum((c_v - y_pred) ** 2))
                ss_tot = float(np.sum((c_v - np.mean(c_v)) ** 2))
                r2_linear[i] = max(0.0, 1.0 - (ss_res / ss_tot)) if ss_tot > 1e-12 else 1.0
        else:
            slope = 0.0

        if len(t_v) >= 2:
            w_vec = 1.0 / (u_v ** 2)
            w_sum = float(np.sum(w_vec))
            x_w = float(np.sum(w_vec * t_v)) / w_sum
            y_w = float(np.sum(w_vec * c_v)) / w_sum
            ss_xx = float(np.sum(w_vec * (t_v - x_w) ** 2))
            ss_xy = float(np.sum(w_vec * (t_v - x_w) * (c_v - y_w)))
            if ss_xx > 1e-12:
                w_slope = ss_xy / ss_xx
                w_intercept = y_w - w_slope * x_w
                wlr_c[i] = float(w_slope)
                if len(t_v) >= 3:
                    ss_tot_w = float(np.sum(w_vec * (c_v - y_w) ** 2))
                    ss_res_w = float(np.sum(w_vec * (c_v - (w_intercept + w_slope * t_v)) ** 2))
                    wlr_c_r2[i] = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-12 else 1.0
            else:
                wlr_c[i] = float(slope)
                if len(t_v) >= 3:
                    wlr_c_r2[i] = r2_linear[i]
        else:
            wlr_c[i] = 0.0

    # After Web Mercator -> UTM auto-reprojection, linear scale factor is unity (1.0)
    scale_k = np.ones(n_transects, dtype=np.float64)

    # Family 2: Arc-length / Spline-Smoothed Curvature & Hickin-Nanson Ratio
    smooth_win_m = max(0.0, float(curvature_smooth_window_w) * w_mean)
    curv_center = _compute_smoothed_spline_curvature(cx_curr, cy_curr, smooth_win_m)
    curv_lb = _compute_smoothed_spline_curvature(lx_curr, ly_curr, smooth_win_m)
    curv_rb = _compute_smoothed_spline_curvature(rx_curr, ry_curr, smooth_win_m)

    rc_cap = float(max_rc_w_cap) * w_mean
    min_k = 1.0 / max(rc_cap, 1e-6)
    radius_rc = np.zeros(n_transects, dtype=np.float64)
    hickin_rc_w = np.zeros(n_transects, dtype=np.float64)
    for i in range(n_transects):
        abs_k = abs(float(curv_center[i]))
        rc = (1.0 / abs_k) if abs_k > min_k else rc_cap
        radius_rc[i] = min(rc_cap, rc)
        w_i = max(float(normal_width_arr[i]), 1e-3)
        hickin_rc_w[i] = min(float(max_rc_w_cap), radius_rc[i] / w_i)

    # Family 3: Physical Arc-Length Upstream Lags & Streamwise Curvature Gradient (1/m^2)
    s_center = _cumulative_arc_length(cx_curr, cy_curr)
    s_mono = s_center.copy()
    for i in range(1, n_transects):
        if s_mono[i] <= s_mono[i - 1]:
            s_mono[i] = s_mono[i - 1] + 1e-3

    lags_m = [float(mult) * w_mean for mult in lag_w_multiples]
    while len(lags_m) < 5:
        lags_m.append((lags_m[-1] + w_mean) if lags_m else w_mean)
    lag_arrays = [
        np.interp(np.maximum(s_mono[0], s_mono - lm), s_mono, curv_center)
        for lm in lags_m[:5]
    ]
    lag_up1, lag_up2, lag_up3, lag_up4, lag_up5 = lag_arrays

    if n_transects >= 2 and s_mono[-1] > s_mono[0]:
        curv_grad = np.gradient(curv_center, s_mono)
    else:
        curv_grad = np.zeros(n_transects, dtype=np.float64)

    # Family 4: Arc-Length Scaled Local Sinuosity, Deflection Angle & Bend Position
    sinuosity_local = np.ones(n_transects, dtype=np.float64)
    deflect_angle = np.zeros(n_transects, dtype=np.float64)
    half_sin_m = 0.5 * float(sinuosity_window_w) * w_mean
    for i in range(n_transects):
        s_lo = max(s_mono[0], s_mono[i] - half_sin_m)
        s_hi = min(s_mono[-1], s_mono[i] + half_sin_m)
        arc_span = s_hi - s_lo
        if arc_span <= 1e-6:
            continue
        x_lo = float(np.interp(s_lo, s_mono, cx_curr))
        y_lo = float(np.interp(s_lo, s_mono, cy_curr))
        x_hi = float(np.interp(s_hi, s_mono, cx_curr))
        y_hi = float(np.interp(s_hi, s_mono, cy_curr))
        chord_len = math.hypot(x_hi - x_lo, y_hi - y_lo)
        sinuosity_local[i] = max(1.0, arc_span / max(chord_len, 1e-3))

        v1x, v1y = float(cx_curr[i]) - x_lo, float(cy_curr[i]) - y_lo
        v2x, v2y = x_hi - float(cx_curr[i]), y_hi - float(cy_curr[i])
        m1, m2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if m1 > 1e-6 and m2 > 1e-6:
            cos_a = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (m1 * m2)))
            deflect_angle[i] = math.degrees(math.acos(cos_a))

    # Inflections filtered by dimensionless curvature deadband (|k|*W >= min_bend_curv_w)
    # and minimum bend arc length, then interpolated by physical arc length.
    bend_rel_pos = np.full(n_transects, 0.5, dtype=np.float64)
    curv_deadband = float(min_bend_curv_w) / max(w_mean, 1e-3)
    min_bend_m = float(min_bend_arc_w) * w_mean
    inflections = [0]
    last_sig_sign = 0
    last_sig_idx = 0
    for j in range(n_transects):
        kj = float(curv_center[j])
        if abs(kj) >= curv_deadband:
            sgn = 1 if kj > 0.0 else -1
            if last_sig_sign != 0 and sgn != last_sig_sign:
                bracket = range(last_sig_idx, j + 1)
                j_inf = min(bracket, key=lambda idx_k: abs(float(curv_center[idx_k])))
                if (s_mono[j_inf] - s_mono[inflections[-1]]) >= min_bend_m and (s_mono[-1] - s_mono[j_inf]) >= min_bend_m:
                    inflections.append(j_inf)
            last_sig_sign = sgn
            last_sig_idx = j
    inflections.append(n_transects - 1)
    for b in range(len(inflections) - 1):
        i0, i1 = inflections[b], inflections[b + 1]
        s_span = max(float(s_mono[i1] - s_mono[i0]), 1e-3)
        for j in range(i0, i1 + 1):
            bend_rel_pos[j] = float(s_mono[j] - s_mono[i0]) / s_span

    # Family 5: Normalized Width & Asymmetry Ratio
    norm_width = normal_width_arr / w_mean
    asymmetry_ratio = np.clip((delta_l + delta_r) / (np.abs(delta_l) + np.abs(delta_r) + 1e-3), -1.0, 1.0)

    # Family 6: Physical Arc-Length Meander Neck Proximity & Neck-to-Width Ratio
    min_neck_arc_m = float(neck_min_arc_w) * w_mean
    default_neck_m = float(max_rc_w_cap) * w_mean
    neck_dist = np.full(n_transects, default_neck_m, dtype=np.float64)
    neck_width_ratio = np.full(n_transects, float(max_rc_w_cap), dtype=np.float64)
    pts = np.column_stack([cx_curr, cy_curr])
    for i in range(n_transects):
        valid_mask = np.abs(s_mono - s_mono[i]) > min_neck_arc_m
        if np.any(valid_mask):
            diffs = pts[valid_mask] - pts[i]
            min_d = float(np.min(np.hypot(diffs[:, 0], diffs[:, 1])))
            neck_dist[i] = min_d
            neck_width_ratio[i] = min(float(max_rc_w_cap), min_d / max(float(normal_width_arr[i]), 1e-3))

    # Family 7: Arc-Length Scaled Spatial Variance of Velocity
    half_var_m = 0.5 * float(spatial_var_window_w) * w_mean
    spatial_var = np.zeros(n_transects, dtype=np.float64)
    for i in range(n_transects):
        win_mask = np.abs(s_mono - s_mono[i]) <= half_var_m
        if np.sum(win_mask) < 2:
            lo = max(0, i - 1)
            hi = min(n_transects, i + 2)
            spatial_var[i] = float(np.nanvar(v_curr[lo:hi]))
        else:
            spatial_var[i] = float(np.nanvar(v_curr[win_mask]))

    # Write all 29 canonical fields + Normal_Wetted_Width_m onto transect records
    tid_to_idx = {tid: i for i, tid in enumerate(sorted_tids)}
    arrays = {
        "C_curr_m": c_curr_arr,
        "W_curr_m": w_curr_arr,
        "Vel_C_m_yr": v_curr,
        "Accel_C_m_yr2": accel,
        "Vel_W_m_yr": w_exp,
        "Curv_Center_1_m": curv_center,
        "Radius_Rc_m": radius_rc,
        "Hickin_Rc_W": hickin_rc_w,
        "Curv_LB_1_m": curv_lb,
        "Curv_RB_1_m": curv_rb,
        "Curv_Lag_Up1": lag_up1,
        "Curv_Lag_Up2": lag_up2,
        "Curv_Lag_Up3": lag_up3,
        "Curv_Lag_Up4": lag_up4,
        "Curv_Lag_Up5": lag_up5,
        "Curv_Grad": curv_grad,
        "Sinuosity_Local": sinuosity_local,
        "Deflect_Angle_deg": deflect_angle,
        "Bend_Rel_Pos": bend_rel_pos,
        "Norm_Width": norm_width,
        "Asymmetry_Ratio": asymmetry_ratio,
        "Neck_Dist_m": neck_dist,
        "Neck_Width_Ratio": neck_width_ratio,
        "Disp_Volatility": volatility,
        "Historical_LRR_R2": r2_linear,
        "Spatial_Var_Disp": spatial_var,
        "WLR_C_m_yr": wlr_c,
        "WLR_C_R2": wlr_c_r2,
        "Scale_Correction_k": scale_k,
    }
    extra_arrays = {
        "Normal_Wetted_Width_m": normal_width_arr,
    }

    for rec in t_vl.records:
        tid_raw = rec.get(t_tid_col)
        if tid_raw is None:
            continue
        i = tid_to_idx.get(int(tid_raw))
        if i is None:
            continue
        for fname, arr in arrays.items():
            val = float(arr[i])
            rec[fname] = None if math.isnan(val) else val
        for fname, arr in extra_arrays.items():
            val = float(arr[i])
            rec[fname] = None if math.isnan(val) else val

    target = out_transects or transects
    out_lyr = transects_layer or t_vl.layer_name
    written = write_vector(target, t_vl, layer=out_lyr)

    return {
        "output_path": written,
        "n_transects": n_transects,
        "years": col_keys,
        "dates": dates_sorted,
        "fields_populated": list(arrays.keys()),
        "extra_fields_populated": list(extra_arrays.keys()),
        "p_center": p_center,
        "p_width": p_width,
        "p_left": p_left,
        "p_right": p_right,
        "transects_data": transects_data,
        "sorted_tids": sorted_tids,
        "c_curr_arr": c_curr_arr,
        "w_curr_arr": w_curr_arr,
        "normal_width_m": normal_width_arr,
        "v_curr": v_curr,
        "accel": accel,
        "curv_center": curv_center,
        "hickin_rc_w": hickin_rc_w,
        "sinuosity_local": sinuosity_local,
        "neck_dist": neck_dist,
        "neck_width_ratio": neck_width_ratio,
        "reprojected_from_3857": bool(crs_info.get("reprojected_from_3857", False)),
        "source_crs_epsg": crs_info.get("source_crs_epsg"),
        "crs_epsg": crs_info.get("crs_epsg"),
        "pre_reprojection_scale_k": float(crs_info.get("pre_reprojection_scale_k", 1.0)),
        "records_df": pd.DataFrame(t_vl.records),
    }
