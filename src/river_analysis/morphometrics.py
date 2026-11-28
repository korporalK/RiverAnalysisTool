# -*- coding: utf-8 -*-
"""
river_analysis.morphometrics
============================

Tool 3: Pure-Python (ZERO ArcPy) Bankline Morphometrics & Kinematics Calculator
computing all 29 morphodynamic and kinematic parameters across 7 physical families.
Fixes the `pandas.pivot()` multi-hit crash via deterministic ordered ray selection
and `pivot_table(..., aggfunc=...)`.
"""

from __future__ import annotations

import logging
import math
import warnings
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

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
    ("Curv_Grad", "DOUBLE", "Spatial Curvature Gradient"),
    ("Sinuosity_Local", "DOUBLE", "Local Sinuosity Index"),
    ("Deflect_Angle_deg", "DOUBLE", "Bend Deflection Angle (deg)"),
    ("Bend_Rel_Pos", "DOUBLE", "Relative Bend Position (0..1)"),
    ("Norm_Width", "DOUBLE", "Normalized Channel Width"),
    ("Asymmetry_Ratio", "DOUBLE", "Migration Asymmetry Ratio"),
    ("Neck_Dist_m", "DOUBLE", "Meander Neck Distance (m)"),
    ("Neck_Width_Ratio", "DOUBLE", "Neck-to-Width Ratio"),
    ("Disp_Volatility", "DOUBLE", "Displacement Volatility (m)"),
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
        k_arr[i] = (2.0 * area2) / denom if denom > 1e-4 else 0.0
    k_arr[0] = k_arr[1]
    k_arr[-1] = k_arr[-2]
    return k_arr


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
    date_field: str = "DSAS_date",
    out_transects: Optional[str] = None,
    *,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tool 3: Computes all 29 morphodynamic & kinematic fields across 7 families
    on `transects` (or writes to `out_transects`).
    """
    t_vl = read_vector(transects, layer=transects_layer)
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected Coordinate System (PCS).")
    i_vl = read_vector(intersects, layer=intersects_layer, target_crs=t_vl.crs)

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
    i_date_col = _find_col(i_cols, [date_field], date_field.lower())
    uncy_col = next((c for c in i_cols if c.lower() in ("dsas_uncy", "uncertainty", "uncy")), None)

    raw_hits: List[Dict[str, Any]] = []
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
        uncy_val = float(rec[uncy_col]) if (uncy_col and rec.get(uncy_col) is not None) else 10.0
        side_lbl = "Left" if str(side_raw).strip().upper().startswith("L") else "Right"
        raw_hits.append({
            "TransectID": tid_int,
            "Side": side_lbl,
            "Year": dt_obj.year,
            "Dist": float(dist),
            "Uncy": uncy_val,
            "X": float(pt.x),
            "Y": float(pt.y),
        })

    if not raw_hits:
        raise ValueError("No matching intersection records found for morphometrics calculation.")

    df_hits = pd.DataFrame(raw_hits)
    years = sorted(df_hits["Year"].unique().tolist())

    # Safe pivot_table with deterministic ordered ray selection (eliminates multi-hit crash!)
    df_left = df_hits[df_hits["Side"] == "Left"].sort_values(["TransectID", "Year", "Dist"], ascending=[True, True, False])
    df_right = df_hits[df_hits["Side"] == "Right"].sort_values(["TransectID", "Year", "Dist"], ascending=[True, True, True])

    p_left = df_left.pivot_table(index="TransectID", columns="Year", values="Dist", aggfunc="first").reindex(sorted_tids)
    p_right = df_right.pivot_table(index="TransectID", columns="Year", values="Dist", aggfunc="first").reindex(sorted_tids)
    p_uncy = df_hits.pivot_table(index="TransectID", columns="Year", values="Uncy", aggfunc="mean").reindex(sorted_tids)

    p_left = p_left.reindex(columns=years).interpolate(method="linear", limit_direction="both", axis=0).ffill(axis=1).bfill(axis=1)
    p_right = p_right.reindex(columns=years).interpolate(method="linear", limit_direction="both", axis=0).ffill(axis=1).bfill(axis=1)
    p_uncy = p_uncy.reindex(columns=years).interpolate(method="linear", limit_direction="both", axis=0).ffill(axis=1).bfill(axis=1)

    p_center = (p_left + p_right) / 2.0
    p_width = (p_left - p_right).abs()

    recent_yr = years[-1]
    prev_yr = years[-2] if len(years) > 1 else years[-1]
    prev2_yr = years[-3] if len(years) > 2 else prev_yr
    dt_recent = max(1.0, float(recent_yr - prev_yr))
    dt_prev = max(1.0, float(prev_yr - prev2_yr))

    c_curr_arr = p_center[recent_yr].to_numpy(dtype=np.float64)
    w_curr_arr = p_width[recent_yr].to_numpy(dtype=np.float64)

    cx_curr = np.zeros(n_transects, dtype=np.float64)
    cy_curr = np.zeros(n_transects, dtype=np.float64)
    lx_curr = np.zeros(n_transects, dtype=np.float64)
    ly_curr = np.zeros(n_transects, dtype=np.float64)
    rx_curr = np.zeros(n_transects, dtype=np.float64)
    ry_curr = np.zeros(n_transects, dtype=np.float64)

    l_curr_arr = p_left[recent_yr].to_numpy(dtype=np.float64)
    r_curr_arr = p_right[recent_yr].to_numpy(dtype=np.float64)

    for i, tid in enumerate(sorted_tids):
        t = transects_data[tid]
        cx_curr[i] = t["origin_x"] + c_curr_arr[i] * t["ux"]
        cy_curr[i] = t["origin_y"] + c_curr_arr[i] * t["uy"]
        lx_curr[i] = t["origin_x"] + l_curr_arr[i] * t["ux"]
        ly_curr[i] = t["origin_y"] + l_curr_arr[i] * t["uy"]
        rx_curr[i] = t["origin_x"] + r_curr_arr[i] * t["ux"]
        ry_curr[i] = t["origin_y"] + r_curr_arr[i] * t["uy"]

    # Family 1: Kinematics & Temporal Derivatives
    v_curr = (c_curr_arr - p_center[prev_yr].to_numpy(dtype=np.float64)) / dt_recent
    if len(years) >= 3:
        v_prev = (p_center[prev_yr].to_numpy(dtype=np.float64) - p_center[prev2_yr].to_numpy(dtype=np.float64)) / dt_prev
        accel = (v_curr - v_prev) / ((dt_recent + dt_prev) / 2.0)
    else:
        accel = np.full(n_transects, np.nan, dtype=np.float64)
    w_exp = (w_curr_arr - p_width[prev_yr].to_numpy(dtype=np.float64)) / dt_recent

    volatility = np.zeros(n_transects, dtype=np.float64)
    r2_linear = np.zeros(n_transects, dtype=np.float64)
    wlr_c = np.zeros(n_transects, dtype=np.float64)
    wlr_c_r2 = np.zeros(n_transects, dtype=np.float64)
    yr_vals = np.array(years, dtype=np.float64)

    for i in range(n_transects):
        c_series = p_center.iloc[i].to_numpy(dtype=np.float64)
        deltas = np.diff(c_series)
        volatility[i] = float(np.std(deltas)) if len(deltas) > 0 else 0.0

        if len(yr_vals) >= 2 and np.ptp(yr_vals) > 0:
            slope, intercept = np.polyfit(yr_vals, c_series, 1)
            y_pred = slope * yr_vals + intercept
            ss_res = float(np.sum((c_series - y_pred) ** 2))
            ss_tot = float(np.sum((c_series - np.mean(c_series)) ** 2))
            r2_linear[i] = max(0.0, 1.0 - (ss_res / ss_tot)) if ss_tot > 0 else 1.0
        else:
            slope = 0.0
            r2_linear[i] = 1.0

        u_series = np.maximum(0.1, p_uncy.iloc[i].to_numpy(dtype=np.float64)) if not p_uncy.empty else np.full(len(yr_vals), 10.0)
        w_vec = 1.0 / (u_series ** 2)
        w_sum = float(np.sum(w_vec))
        x_w = float(np.sum(w_vec * yr_vals)) / w_sum
        y_w = float(np.sum(w_vec * c_series)) / w_sum
        ss_xx = float(np.sum(w_vec * (yr_vals - x_w) ** 2))
        ss_xy = float(np.sum(w_vec * (yr_vals - x_w) * (c_series - y_w)))
        if ss_xx > 1e-9:
            w_slope = ss_xy / ss_xx
            w_intercept = y_w - w_slope * x_w
            wlr_c[i] = w_slope
            ss_tot_w = float(np.sum(w_vec * (c_series - y_w) ** 2))
            ss_res_w = float(np.sum(w_vec * (c_series - (w_intercept + w_slope * yr_vals)) ** 2))
            wlr_c_r2[i] = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-9 else 1.0
        else:
            wlr_c[i] = float(slope)
            wlr_c_r2[i] = float(r2_linear[i])

    is_web_mercator = (t_vl.epsg == 3857) or ("mercator" in (t_vl.crs.name or "").lower())
    scale_k = 1.0 / np.cosh(np.clip(cy_curr / 6378137.0, -1.5, 1.5)) if is_web_mercator else np.ones(n_transects, dtype=np.float64)
    if is_web_mercator:
        mean_k = float(np.mean(scale_k)) if len(scale_k) else 1.0
        warn_msg = (
            "Input transects are in EPSG:3857 (Web Mercator); metric distances, widths, and "
            f"curvatures suffer secant-latitude distortion (mean Scale_Correction_k={mean_k:.4f}). "
            "Reproject inputs to a local UTM Projected Coordinate System for true metric units."
        )
        logger.warning(warn_msg)
        warnings.warn(warn_msg, UserWarning, stacklevel=2)

    # Family 2: Menger Curvature & Hickin-Nanson Ratio
    curv_center = _compute_menger_curvature(cx_curr, cy_curr)
    curv_lb = _compute_menger_curvature(lx_curr, ly_curr)
    curv_rb = _compute_menger_curvature(rx_curr, ry_curr)

    radius_rc = np.zeros(n_transects, dtype=np.float64)
    hickin_rc_w = np.zeros(n_transects, dtype=np.float64)
    for i in range(n_transects):
        abs_k = abs(curv_center[i])
        rc = 1.0 / abs_k if abs_k > 1e-6 else 50000.0
        radius_rc[i] = min(50000.0, rc)
        w = max(10.0, w_curr_arr[i])
        hickin_rc_w[i] = min(50.0, radius_rc[i] / w)

    # Family 3: Upstream Lags & Curvature Gradient
    lag_up1 = np.roll(curv_center, 1)
    lag_up2 = np.roll(curv_center, 2)
    lag_up3 = np.roll(curv_center, 3)
    lag_up4 = np.roll(curv_center, 4)
    lag_up5 = np.roll(curv_center, 5)
    lag_up1[0] = curv_center[0]
    lag_up2[: min(2, n_transects)] = curv_center[0]
    lag_up3[: min(3, n_transects)] = curv_center[0]
    lag_up4[: min(4, n_transects)] = curv_center[0]
    lag_up5[: min(5, n_transects)] = curv_center[0]
    curv_grad = np.gradient(curv_center) if n_transects >= 2 else np.zeros(n_transects, dtype=np.float64)

    # Family 4: Local Sinuosity & Bend Position
    sinuosity_local = np.ones(n_transects, dtype=np.float64)
    deflect_angle = np.zeros(n_transects, dtype=np.float64)
    k_win = 5
    for i in range(n_transects):
        i_min = max(0, i - k_win)
        i_max = min(n_transects - 1, i + k_win)
        seg_lens = [math.hypot(cx_curr[j + 1] - cx_curr[j], cy_curr[j + 1] - cy_curr[j]) for j in range(i_min, i_max)]
        c_len = sum(seg_lens)
        chord_len = math.hypot(cx_curr[i_max] - cx_curr[i_min], cy_curr[i_max] - cy_curr[i_min])
        sinuosity_local[i] = c_len / max(chord_len, 1.0)
        v1x, v1y = cx_curr[i] - cx_curr[i_min], cy_curr[i] - cy_curr[i_min]
        v2x, v2y = cx_curr[i_max] - cx_curr[i], cy_curr[i_max] - cy_curr[i]
        m1, m2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if m1 > 0 and m2 > 0:
            cos_a = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (m1 * m2)))
            deflect_angle[i] = math.degrees(math.acos(cos_a))

    bend_rel_pos = np.full(n_transects, 0.5, dtype=np.float64)
    inflections = [0] + [j for j in range(1, n_transects) if (curv_center[j] * curv_center[j - 1] < 0)] + [n_transects - 1]
    for b in range(len(inflections) - 1):
        i0, i1 = inflections[b], inflections[b + 1]
        blen = max(1, i1 - i0)
        for j in range(i0, i1 + 1):
            bend_rel_pos[j] = (j - i0) / blen

    # Family 5: Normalized Width & Asymmetry Ratio
    mean_w = float(np.mean(w_curr_arr))
    norm_width = w_curr_arr / max(mean_w, 1.0)
    delta_l = p_left[recent_yr].to_numpy(dtype=np.float64) - p_left[prev_yr].to_numpy(dtype=np.float64)
    delta_r = p_right[recent_yr].to_numpy(dtype=np.float64) - p_right[prev_yr].to_numpy(dtype=np.float64)
    asymmetry_ratio = np.clip((delta_l + delta_r) / (np.abs(delta_l) + np.abs(delta_r) + 1e-3), -1.0, 1.0)

    # Family 6: Meander Neck Proximity & Neck-to-Width Ratio
    neck_dist = np.full(n_transects, 10000.0, dtype=np.float64)
    neck_width_ratio = np.full(n_transects, 50.0, dtype=np.float64)
    pts = np.column_stack([cx_curr, cy_curr])
    for i in range(n_transects):
        valid_idx = [j for j in range(n_transects) if abs(i - j) > 15]
        if valid_idx:
            diffs = pts[valid_idx] - pts[i]
            min_d = float(np.min(np.hypot(diffs[:, 0], diffs[:, 1])))
            neck_dist[i] = min_d
            neck_width_ratio[i] = min(50.0, min_d / max(w_curr_arr[i], 10.0))

    # Family 7: Spatial Variance of Velocity
    spatial_var = np.zeros(n_transects, dtype=np.float64)
    for i in range(n_transects):
        spatial_var[i] = float(np.var(v_curr[max(0, i - k_win) : min(n_transects, i + k_win + 1)]))

    # Write all 29 fields onto transect records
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

    target = out_transects or transects
    out_lyr = transects_layer or t_vl.layer_name
    written = write_vector(target, t_vl, layer=out_lyr)

    return {
        "output_path": written,
        "n_transects": n_transects,
        "years": years,
        "fields_populated": list(arrays.keys()),
        "p_center": p_center,
        "p_width": p_width,
        "p_left": p_left,
        "p_right": p_right,
        "transects_data": transects_data,
        "sorted_tids": sorted_tids,
        "c_curr_arr": c_curr_arr,
        "w_curr_arr": w_curr_arr,
        "v_curr": v_curr,
        "accel": accel,
        "curv_center": curv_center,
        "hickin_rc_w": hickin_rc_w,
        "sinuosity_local": sinuosity_local,
        "neck_dist": neck_dist,
        "neck_width_ratio": neck_width_ratio,
        "records_df": pd.DataFrame(t_vl.records),
    }
