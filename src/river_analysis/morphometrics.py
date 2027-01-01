# -*- coding: utf-8 -*-
"""
river_analysis.morphometrics
============================

Tool 2A.3 (Track 2A Transects): Pure-Python (ZERO ArcPy) Bankline Morphometrics & Kinematics Calculator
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
import shapely
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiLineString, Point
from shapely.strtree import STRtree

from river_analysis.change import (
    _chunk_linestrings_with_owner,
    disambiguate_bank_hits,
    pair_complementary_bank_dates,
    reproject_layers_if_web_mercator,
    resolve_date_field,
    resolve_uncy_field,
)
from river_analysis.crs import compute_local_scale_factors
from river_analysis.io import VectorLayer, parse_date_value, read_vector, reproject_geometries, write_vector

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
    p1x, p1y = x_arr[:-2], y_arr[:-2]
    p2x, p2y = x_arr[1:-1], y_arr[1:-1]
    p3x, p3y = x_arr[2:], y_arr[2:]
    area2 = (p2x - p1x) * (p3y - p1y) - (p2y - p1y) * (p3x - p1x)
    d12 = np.hypot(p2x - p1x, p2y - p1y)
    d23 = np.hypot(p3x - p2x, p3y - p2y)
    d31 = np.hypot(p1x - p3x, p1y - p3y)
    denom = d12 * d23 * d31
    ok = denom > 1e-9
    k_arr[1:-1] = np.where(ok, (2.0 * area2) / np.where(ok, denom, 1.0), 0.0)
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
    max_n_u = min(max(6000, int(total_len / 50.0)), 60000)
    target_ds = max(total_len / float(max(max_n_u - 1, 1)), min(ds_med * 0.5, max(1e-3, smooth_window_m * 0.1) if smooth_window_m > 0 else ds_med * 0.5))
    target_ds = max(1e-3, target_ds)
    n_u = max(25, min(max_n_u, int(math.ceil(total_len / target_ds)) + 1))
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
    left_bank_lines: Optional[Sequence[LineString]] = None,
    right_bank_lines: Optional[Sequence[LineString]] = None,
) -> np.ndarray:
    """
    Computes orthogonal bank-to-bank wetted width (`Normal_Wetted_Width_m`) at each
    station by projecting normal rays perpendicular to the local centerline
    tangent to intersect the contemporary Left and Right bank polylines, accelerated
    with chunked `STRtree` spatial indices.
    """
    n = len(cx)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    if n == 1:
        return w_ray.copy()

    def _build_bank_index(
        fallback_x: np.ndarray,
        fallback_y: np.ndarray,
        explicit_lines: Optional[Sequence[LineString]],
    ) -> Tuple[List[LineString], Optional[STRtree]]:
        if explicit_lines:
            raw_parts: List[LineString] = []
            for g in explicit_lines:
                if g is None or g.is_empty:
                    continue
                if isinstance(g, MultiLineString):
                    raw_parts.extend(p for p in g.geoms if not p.is_empty)
                elif isinstance(g, LineString):
                    raw_parts.append(g)
            if raw_parts:
                chunks, _ = _chunk_linestrings_with_owner(raw_parts, max_verts=64)
                if chunks:
                    return chunks, STRtree(chunks)
        fin = np.isfinite(fallback_x) & np.isfinite(fallback_y)
        if np.count_nonzero(fin) < 2:
            return [], None
        line = LineString(list(zip(fallback_x[fin].tolist(), fallback_y[fin].tolist())))
        chunks, _ = _chunk_linestrings_with_owner([line], max_verts=64)
        return chunks, STRtree(chunks) if chunks else None

    lb_chunks, lb_tree = _build_bank_index(lx, ly, left_bank_lines)
    rb_chunks, rb_tree = _build_bank_index(rx, ry, right_bank_lines)

    fin_c = np.isfinite(cx) & np.isfinite(cy)
    normal_w = np.full(n, np.nan, dtype=np.float64)
    if np.count_nonzero(fin_c) < 2:
        return np.where(np.isfinite(w_ray) & (w_ray > 0), w_ray, np.nan)

    c_idx = np.flatnonzero(fin_c)
    cx_f, cy_f = cx[c_idx], cy[c_idx]
    s_c = _cumulative_arc_length(cx_f, cy_f)
    s_mono = s_c.copy()
    for k in range(1, len(s_mono)):
        if s_mono[k] <= s_mono[k - 1]:
            s_mono[k] = s_mono[k - 1] + 1e-6

    tx_f = np.gradient(cx_f, s_mono)
    ty_f = np.gradient(cy_f, s_mono)

    def _bulk_nearest_hit_dists(
        norm_rays: np.ndarray,
        p_cs: np.ndarray,
        chunks: List[LineString],
        tree: Optional[STRtree],
    ) -> np.ndarray:
        m = len(norm_rays)
        best_d = np.full(m, np.inf, dtype=np.float64)
        if tree is None or not chunks or m == 0:
            return np.full(m, np.nan, dtype=np.float64)
        chunk_arr = np.asarray(chunks, dtype=object)
        pair_ray, pair_chk = tree.query(norm_rays, predicate="intersects")
        if len(pair_ray) > 0:
            inters = shapely.intersection(norm_rays[pair_ray], chunk_arr[pair_chk])
            non_empty = ~shapely.is_empty(inters)
            if np.any(non_empty):
                pr_ne = pair_ray[non_empty]
                in_ne = inters[non_empty]
                type_ids = shapely.get_type_id(in_ne)
                # Fast vectorized path for Point intersections (type_id == 0)
                pt_mask = type_ids == 0
                if np.any(pt_mask):
                    d_pts = shapely.distance(p_cs[pr_ne[pt_mask]], in_ne[pt_mask])
                    np.minimum.at(best_d, pr_ne[pt_mask], d_pts)
                # Fallback loop only for rare MultiPoint / LineString / GeometryCollection hits
                other_idx = np.flatnonzero(~pt_mask)
                for oi in other_idx:
                    r_i = int(pr_ne[oi])
                    g = in_ne[oi]
                    pc = p_cs[r_i]
                    gt = g.geom_type
                    if gt in ("MultiPoint", "GeometryCollection"):
                        for sub in g.geoms:
                            if sub.geom_type == "Point":
                                d = float(pc.distance(sub))
                                if d < best_d[r_i]:
                                    best_d[r_i] = d
                            elif sub.geom_type == "LineString" and len(sub.coords) > 0:
                                d = float(pc.distance(Point(sub.coords[len(sub.coords) // 2])))
                                if d < best_d[r_i]:
                                    best_d[r_i] = d
                    elif gt == "LineString" and len(g.coords) > 0:
                        d = float(pc.distance(Point(g.coords[len(g.coords) // 2])))
                        if d < best_d[r_i]:
                            best_d[r_i] = d

        miss_mask = ~np.isfinite(best_d)
        if np.any(miss_mask):
            nearest_idx = tree.nearest(p_cs[miss_mask])
            best_d[miss_mask] = shapely.distance(p_cs[miss_mask], chunk_arr[nearest_idx])
        return best_d

    w_c = w_ray[c_idx]
    fin_w = np.isfinite(w_c)
    tn = np.hypot(tx_f, ty_f)
    good_tan = fin_w & (tn > 1e-9)
    degenerate = fin_w & (tn <= 1e-9)
    if np.any(degenerate):
        normal_w[c_idx[degenerate]] = np.maximum(np.abs(w_c[degenerate]), 1e-3)

    if np.any(good_tan):
        g_loc = np.flatnonzero(good_tan)
        g_orig = c_idx[g_loc]
        tn_g = tn[g_loc]
        ux = tx_f[g_loc] / tn_g
        uy = ty_f[g_loc] / tn_g
        nx, ny = -uy, ux
        w_g = w_c[g_loc]
        span = np.maximum(np.abs(w_g) * 2.5, 10.0)
        cx_g = cx[g_orig]
        cy_g = cy[g_orig]

        p_cs = shapely.points(cx_g, cy_g)
        ray_coords = np.empty((len(g_loc), 2, 2), dtype=np.float64)
        ray_coords[:, 0, 0] = cx_g - span * nx
        ray_coords[:, 0, 1] = cy_g - span * ny
        ray_coords[:, 1, 0] = cx_g + span * nx
        ray_coords[:, 1, 1] = cy_g + span * ny
        norm_rays = shapely.linestrings(ray_coords)

        dl = _bulk_nearest_hit_dists(norm_rays, p_cs, lb_chunks, lb_tree)
        dr = _bulk_nearest_hit_dists(norm_rays, p_cs, rb_chunks, rb_tree)
        both_ok = np.isfinite(dl) & np.isfinite(dr)
        abs_w = np.abs(w_g)
        w_sum = dl + dr
        w_sum = np.where(abs_w > 0.0, np.minimum(w_sum, abs_w * 1.05), w_sum)
        normal_w[g_orig] = np.maximum(np.where(both_ok, w_sum, abs_w), 1e-3)

    return normal_w


def _compute_neck_distances_kdtree(
    cx: np.ndarray,
    cy: np.ndarray,
    s_mono: np.ndarray,
    min_neck_arc_m: float,
    default_neck_m: float,
) -> np.ndarray:
    """Fast `cKDTree`-based meander neck distance excluding stations within `min_neck_arc_m`."""
    n = len(cx)
    neck_dist = np.full(n, float(default_neck_m), dtype=np.float64)
    fin = np.isfinite(cx) & np.isfinite(cy) & np.isfinite(s_mono)
    fin_idx = np.flatnonzero(fin)
    m = len(fin_idx)
    if m < 2:
        return neck_dist

    pts = np.column_stack([cx[fin_idx], cy[fin_idx]])
    s_f = s_mono[fin_idx]
    tree = cKDTree(pts)
    k_init = min(m, 64)
    k_max = min(m, 512)

    # First batch query handles the vast majority of stations in C
    dists_b, idxs_b = tree.query(pts, k=k_init)
    if k_init == 1:
        return neck_dist

    for loc_i in range(m):
        orig_i = fin_idx[loc_i]
        si = s_f[loc_i]
        d_row = dists_b[loc_i]
        j_row = idxs_b[loc_i]
        arc_ok = np.abs(s_f[j_row] - si) > min_neck_arc_m
        if np.any(arc_ok):
            neck_dist[orig_i] = float(d_row[np.argmax(arc_ok)])
            continue
        if k_max > k_init:
            d_ext, j_ext = tree.query(pts[loc_i], k=k_max)
            arc_ok_ext = np.abs(s_f[j_ext] - si) > min_neck_arc_m
            if np.any(arc_ok_ext):
                neck_dist[orig_i] = float(d_ext[np.argmax(arc_ok_ext)])
                continue
        # Rare tight-coil fallback for single station
        valid_mask = np.abs(s_f - si) > min_neck_arc_m
        if np.any(valid_mask):
            diffs = pts[valid_mask] - pts[loc_i]
            neck_dist[orig_i] = float(np.min(np.hypot(diffs[:, 0], diffs[:, 1])))
    return neck_dist


def _compute_spatial_velocity_variance(
    s_mono: np.ndarray,
    v_curr: np.ndarray,
    half_var_m: float,
) -> np.ndarray:
    """`O(N log N)` window variance of velocity using `searchsorted` + prefix sums."""
    n = len(s_mono)
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return out

    fin = np.isfinite(v_curr)
    v_zero = np.where(fin, v_curr, 0.0)
    c_pref = np.concatenate(([0.0], np.cumsum(fin.astype(np.float64))))
    s1_pref = np.concatenate(([0.0], np.cumsum(v_zero)))
    s2_pref = np.concatenate(([0.0], np.cumsum(v_zero * v_zero)))

    lo_idx = np.searchsorted(s_mono, s_mono - half_var_m, side="left")
    hi_idx = np.searchsorted(s_mono, s_mono + half_var_m, side="right")

    cnt = c_pref[hi_idx] - c_pref[lo_idx]
    idx_arr = np.arange(n)
    lo = np.where(cnt < 2, np.maximum(0, idx_arr - 1), lo_idx)
    hi = np.where(cnt < 2, np.minimum(n, idx_arr + 2), hi_idx)
    c_i = c_pref[hi] - c_pref[lo]
    valid_c = c_i >= 1.0
    safe_c = np.where(valid_c, c_i, 1.0)
    s1 = s1_pref[hi] - s1_pref[lo]
    s2 = s2_pref[hi] - s2_pref[lo]
    mean = s1 / safe_c
    out = np.where(valid_c, np.maximum(0.0, (s2 / safe_c) - mean * mean), np.nan)
    return out


def _classify_planform_hint(
    sinuosity_local: np.ndarray,
    normal_width_arr: np.ndarray,
    w_mean: float,
) -> List[str]:
    """
    Classifies reach planform regime hint per transect from local sinuosity and
    local channel width so downstream tools can honestly gate meandering-only
    diagnostics (`Hickin_Rc_W`, neck-cutoff warnings).
    """
    n = len(sinuosity_local)
    fin_sin = sinuosity_local[np.isfinite(sinuosity_local)]
    reach_sin = float(np.nanmedian(fin_sin)) if len(fin_sin) > 0 else 1.0
    fin_w = normal_width_arr[np.isfinite(normal_width_arr) & (normal_width_arr > 0)]
    w_med = float(np.median(fin_w)) if len(fin_w) > 0 else w_mean
    w_cv = (float(np.std(fin_w, ddof=1)) / w_med) if len(fin_w) > 2 and w_med > 0 else 0.0

    hints: List[str] = []
    for i in range(n):
        si = float(sinuosity_local[i]) if math.isfinite(sinuosity_local[i]) else reach_sin
        wi = float(normal_width_arr[i]) if math.isfinite(normal_width_arr[i]) else w_med
        if wi >= 2000.0 or (w_med >= 1200.0 and w_cv >= 0.35 and si < 1.35):
            hints.append("Braided_or_Wide")
        elif si >= 1.15:
            hints.append("Meandering")
        else:
            hints.append("Confined_or_Narrow")
    return hints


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
    left_banks: Optional[str] = None,
    right_banks: Optional[str] = None,
    left_banks_layer: Optional[str] = None,
    right_banks_layer: Optional[str] = None,
    _transects_vl: Optional[VectorLayer] = None,
    _intersects_vl: Optional[VectorLayer] = None,
    _left_banks_vl: Optional[VectorLayer] = None,
    _right_banks_vl: Optional[VectorLayer] = None,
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
    write_output: bool = True,
) -> Dict[str, Any]:
    """
    Tool 3: Computes all 29 canonical morphodynamic & kinematic fields across 7
    families plus `Normal_Wetted_Width_m`, `Accel_Speed_m_yr2`, `Cross_Bank_Flag`,
    and `Reach_Planform_Hint` on `transects` (or writes to `out_transects`).
    Set `write_output=False` for read-only callers (e.g. `forecast_migration()`).
    """
    t_vl = _transects_vl if _transects_vl is not None else read_vector(transects, layer=transects_layer)
    if _intersects_vl is not None:
        i_vl = _intersects_vl
        if i_vl.crs != t_vl.crs:
            i_vl = VectorLayer(
                geometries=reproject_geometries(i_vl.geometries, i_vl.crs, t_vl.crs),
                records=i_vl.records,
                crs=t_vl.crs,
                layer_name=i_vl.layer_name,
                geom_type=i_vl.geom_type,
            )
    else:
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
        if length <= 1e-9:
            continue
        ux = dx / length
        uy = dy / length
        transects_data[int(tid)] = {
            "geom": geom,
            "origin_x": float(x0),
            "origin_y": float(y0),
            "ux": float(ux),
            "uy": float(uy),
            "length": float(length),
        }

    # Map optional existing Reach_ID column (strictly zero schema change when absent)
    t_reach_col = next((c for c in t_cols if c.lower() == "reach_id"), None)
    tid_to_reach: Dict[int, str] = {}
    if t_reach_col is not None:
        for rec in t_vl.records:
            tid_raw = rec.get(t_tid_col)
            if tid_raw is None:
                continue
            r_raw = rec.get(t_reach_col)
            if r_raw is None or (isinstance(r_raw, float) and math.isnan(r_raw)):
                r_key = "__unassigned__"
            else:
                r_s = str(r_raw).strip()
                r_key = r_s if r_s else "__unassigned__"
            tid_to_reach[int(tid_raw)] = r_key

    sorted_tids = sorted(transects_data.keys())
    n_transects = len(sorted_tids)
    if n_transects == 0:
        raise ValueError("No valid transect geometries found.")

    reach_keys_ordered: List[str] = [tid_to_reach.get(tid, "__unassigned__") for tid in sorted_tids]
    unique_named_reaches = sorted({rk for rk in reach_keys_ordered if rk != "__unassigned__"})
    use_multi_reach = (t_reach_col is not None) and (len(unique_named_reaches) >= 2)
    if use_multi_reach:
        reach_groups: List[Tuple[str, np.ndarray]] = []
        seen_rk: Dict[str, List[int]] = {}
        for idx_t, rk in enumerate(reach_keys_ordered):
            seen_rk.setdefault(rk, []).append(idx_t)
        for rk, idxs in seen_rk.items():
            reach_groups.append((rk, np.asarray(idxs, dtype=np.intp)))
    else:
        reach_groups = [("__all__", np.arange(n_transects, dtype=np.intp))]

    # True local linear projection scale factor k per transect (handles custom TM / UTM / Web Mercator)
    ordered_t_geoms = [transects_data[tid]["geom"] for tid in sorted_tids]
    scale_k, _ = compute_local_scale_factors(ordered_t_geoms, t_vl.crs)
    scale_k = np.where(np.isfinite(scale_k) & (scale_k > 1e-6), scale_k, 1.0)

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
        raw_u = rec.get(uncy_col) if uncy_col else None
        try:
            u_cand = float(raw_u) if raw_u is not None else float("nan")
        except (TypeError, ValueError):
            u_cand = float("nan")
        uncy_val = u_cand if (math.isfinite(u_cand) and u_cand > 0.0) else float(default_uncy_m)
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
    p_left_raw = df_left.pivot_table(index="TransectID", columns="EpochKey", values="Dist", aggfunc="first").reindex(sorted_tids).reindex(columns=col_keys)
    p_right_raw = df_right.pivot_table(index="TransectID", columns="EpochKey", values="Dist", aggfunc="first").reindex(sorted_tids).reindex(columns=col_keys)
    p_uncy_l_raw = df_left.pivot_table(index="TransectID", columns="EpochKey", values="Uncy", aggfunc="first").reindex(sorted_tids).reindex(columns=col_keys)
    p_uncy_r_raw = df_right.pivot_table(index="TransectID", columns="EpochKey", values="Uncy", aggfunc="first").reindex(sorted_tids).reindex(columns=col_keys)

    # Interpolate only tiny interior single/double-station gaps (no cross-gap or endpoint leakage)
    p_left = p_left_raw.interpolate(method="linear", limit=2, limit_area="inside", axis=0)
    p_right = p_right_raw.interpolate(method="linear", limit=2, limit_area="inside", axis=0)
    p_uncy_l = p_uncy_l_raw.interpolate(method="linear", limit=2, limit_area="inside", axis=0)
    p_uncy_r = p_uncy_r_raw.interpolate(method="linear", limit=2, limit_area="inside", axis=0)

    # Error-propagated midpoint uncertainty: sigma_C = 0.5 * sqrt(sigma_L^2 + sigma_R^2)
    ul_filled = p_uncy_l.fillna(p_uncy_r).fillna(float(default_uncy_m))
    ur_filled = p_uncy_r.fillna(p_uncy_l).fillna(float(default_uncy_m))
    p_uncy = 0.5 * np.sqrt(ul_filled.pow(2) + ur_filled.pow(2))

    # Preserve signed width so cross-bank inversions (L < R) are flagged honestly, never masked by .abs()
    p_width_signed = p_left - p_right
    cross_bank_any = (p_width_signed < 0.0).any(axis=1).to_numpy(dtype=np.float64)
    p_center = (p_left + p_right) / 2.0
    p_width = p_width_signed.copy()

    recent_key = col_keys[-1]

    # Do NOT mix epochs via ffill/bfill(axis=1) before curvature; keep strictly recent_key snapshot!
    c_curr_raw = p_center[recent_key].to_numpy(dtype=np.float64)
    w_curr_raw = p_width[recent_key].to_numpy(dtype=np.float64)
    l_curr_raw = p_left[recent_key].to_numpy(dtype=np.float64)
    r_curr_raw = p_right[recent_key].to_numpy(dtype=np.float64)

    cx_curr = np.full(n_transects, np.nan, dtype=np.float64)
    cy_curr = np.full(n_transects, np.nan, dtype=np.float64)
    lx_curr = np.full(n_transects, np.nan, dtype=np.float64)
    ly_curr = np.full(n_transects, np.nan, dtype=np.float64)
    rx_curr = np.full(n_transects, np.nan, dtype=np.float64)
    ry_curr = np.full(n_transects, np.nan, dtype=np.float64)

    for i, tid in enumerate(sorted_tids):
        t = transects_data[tid]
        if math.isfinite(c_curr_raw[i]):
            cx_curr[i] = t["origin_x"] + c_curr_raw[i] * t["ux"]
            cy_curr[i] = t["origin_y"] + c_curr_raw[i] * t["uy"]
        if math.isfinite(l_curr_raw[i]):
            lx_curr[i] = t["origin_x"] + l_curr_raw[i] * t["ux"]
            ly_curr[i] = t["origin_y"] + l_curr_raw[i] * t["uy"]
        if math.isfinite(r_curr_raw[i]):
            rx_curr[i] = t["origin_x"] + r_curr_raw[i] * t["ux"]
            ry_curr[i] = t["origin_y"] + r_curr_raw[i] * t["uy"]

    # Optional full-resolution contemporary bank polylines for normal width computation
    latest_date = dates_sorted[-1]
    lb_full_lines: Optional[List[LineString]] = None
    rb_full_lines: Optional[List[LineString]] = None
    if _left_banks_vl is not None or left_banks:
        try:
            if _left_banks_vl is not None:
                lb_vl = _left_banks_vl
                if lb_vl.crs != t_vl.crs:
                    lb_vl = VectorLayer(
                        geometries=reproject_geometries(lb_vl.geometries, lb_vl.crs, t_vl.crs),
                        records=lb_vl.records,
                        crs=t_vl.crs,
                        layer_name=lb_vl.layer_name,
                        geom_type=lb_vl.geom_type,
                    )
            else:
                lb_vl = read_vector(left_banks, layer=left_banks_layer, target_crs=t_vl.crs)  # type: ignore[arg-type]
            lb_dcol = resolve_date_field(list(lb_vl.records[0].keys()), date_field) if lb_vl.records else date_field
            matched = [g for g, r in zip(lb_vl.geometries, lb_vl.records) if g is not None and not g.is_empty and parse_date_value(r.get(lb_dcol)) == latest_date]
            lb_full_lines = matched if matched else [g for g in lb_vl.geometries if g is not None and not g.is_empty]
        except Exception as exc:
            logger.warning("Could not load full-resolution left_banks (%s); falling back to hit polyline: %s", left_banks, exc)
    if _right_banks_vl is not None or right_banks:
        try:
            if _right_banks_vl is not None:
                rb_vl = _right_banks_vl
                if rb_vl.crs != t_vl.crs:
                    rb_vl = VectorLayer(
                        geometries=reproject_geometries(rb_vl.geometries, rb_vl.crs, t_vl.crs),
                        records=rb_vl.records,
                        crs=t_vl.crs,
                        layer_name=rb_vl.layer_name,
                        geom_type=rb_vl.geom_type,
                    )
            else:
                rb_vl = read_vector(right_banks, layer=right_banks_layer, target_crs=t_vl.crs)  # type: ignore[arg-type]
            rb_dcol = resolve_date_field(list(rb_vl.records[0].keys()), date_field) if rb_vl.records else date_field
            matched = [g for g, r in zip(rb_vl.geometries, rb_vl.records) if g is not None and not g.is_empty and parse_date_value(r.get(rb_dcol)) == latest_date]
            rb_full_lines = matched if matched else [g for g in rb_vl.geometries if g is not None and not g.is_empty]
        except Exception as exc:
            logger.warning("Could not load full-resolution right_banks (%s); falling back to hit polyline: %s", right_banks, exc)

    # True local bank-normal channel width (projected m -> divided by local linear scale k)
    normal_width_raw = _compute_local_normal_widths(
        cx_curr, cy_curr, lx_curr, ly_curr, rx_curr, ry_curr, w_curr_raw,
        left_bank_lines=lb_full_lines,
        right_bank_lines=rb_full_lines,
    )
    normal_width_arr = normal_width_raw / scale_k
    c_curr_arr = c_curr_raw / scale_k
    w_curr_arr = w_curr_raw / scale_k

    finite_nw = normal_width_arr[np.isfinite(normal_width_arr) & (normal_width_arr > 0)]
    w_mean = max(float(np.mean(finite_nw)) if len(finite_nw) > 0 else 100.0, 1e-3)

    # Family 1: Kinematics & Temporal Derivatives (fractional-year dt, local scale k, NaN for <2 epochs)
    v_curr = np.full(n_transects, np.nan, dtype=np.float64)
    accel = np.full(n_transects, np.nan, dtype=np.float64)
    accel_speed = np.full(n_transects, np.nan, dtype=np.float64)
    w_exp = np.full(n_transects, np.nan, dtype=np.float64)
    volatility = np.full(n_transects, np.nan, dtype=np.float64)
    r2_linear = np.full(n_transects, np.nan, dtype=np.float64)
    wlr_c = np.full(n_transects, np.nan, dtype=np.float64)
    wlr_c_r2 = np.full(n_transects, np.nan, dtype=np.float64)
    delta_l = np.full(n_transects, np.nan, dtype=np.float64)
    delta_r = np.full(n_transects, np.nan, dtype=np.float64)

    c_mat = p_center.to_numpy(dtype=np.float64)
    w_mat = p_width.to_numpy(dtype=np.float64)
    l_mat = p_left.to_numpy(dtype=np.float64)
    r_mat = p_right.to_numpy(dtype=np.float64)
    u_mat = p_uncy.to_numpy(dtype=np.float64)

    # Vectorized closed-form masked (N, T) OLS & WLS regression
    valid_mat = np.isfinite(c_mat) & np.isfinite(w_mat)
    n_valid = np.sum(valid_mat, axis=1)
    inv_k = 1.0 / scale_k[:, None]
    c_scaled = np.where(valid_mat, c_mat * inv_k, 0.0)
    t_mat = np.where(valid_mat, t_rel_arr[None, :], 0.0)
    t_for_ptp = np.where(valid_mat, t_rel_arr[None, :], np.nan)
    with np.errstate(all="ignore"):
        t_ptp = np.nanmax(t_for_ptp, axis=1) - np.nanmin(t_for_ptp, axis=1)
    reg_ok = (n_valid >= 2) & np.isfinite(t_ptp) & (t_ptp > 0.0)

    if np.any(reg_ok):
        vm = valid_mat[reg_ok]
        nv = n_valid[reg_ok].astype(np.float64)
        tv = t_mat[reg_ok]
        cv = c_scaled[reg_ok]
        t_mean = np.sum(tv, axis=1) / nv
        c_mean = np.sum(cv, axis=1) / nv
        dt_m = np.where(vm, tv - t_mean[:, None], 0.0)
        dc_m = np.where(vm, cv - c_mean[:, None], 0.0)
        ss_xx_ols = np.sum(dt_m * dt_m, axis=1)
        ss_xy_ols = np.sum(dt_m * dc_m, axis=1)
        ols_ok = ss_xx_ols > 1e-12
        slope_ols = np.where(ols_ok, ss_xy_ols / np.where(ols_ok, ss_xx_ols, 1.0), 0.0)
        inter_ols = c_mean - slope_ols * t_mean

        ge3 = n_valid[reg_ok] >= 3
        if np.any(ge3):
            res_ols = np.where(vm, cv - (slope_ols[:, None] * tv + inter_ols[:, None]), 0.0)
            ss_res_ols = np.sum(res_ols * res_ols, axis=1)
            ss_tot_ols = np.sum(dc_m * dc_m, axis=1)
            r2_sub = np.where(ss_tot_ols > 1e-12, np.maximum(0.0, 1.0 - (ss_res_ols / np.where(ss_tot_ols > 1e-12, ss_tot_ols, 1.0))), 1.0)
            reg_idx = np.flatnonzero(reg_ok)
            r2_linear[reg_idx[ge3]] = r2_sub[ge3]

        u_raw_sub = u_mat[reg_ok]
        u_clean_sub = np.where(np.isfinite(u_raw_sub) & (u_raw_sub > 0.0), u_raw_sub, float(default_uncy_m))
        u_v_sub = np.maximum(0.1, u_clean_sub)
        w_vec = np.where(vm, 1.0 / (u_v_sub * u_v_sub), 0.0)
        w_sum = np.sum(w_vec, axis=1)
        safe_wsum = np.where(w_sum > 0.0, w_sum, 1.0)
        x_w = np.sum(w_vec * tv, axis=1) / safe_wsum
        y_w = np.sum(w_vec * cv, axis=1) / safe_wsum
        dt_w = np.where(vm, tv - x_w[:, None], 0.0)
        dc_w = np.where(vm, cv - y_w[:, None], 0.0)
        ss_xx_w = np.sum(w_vec * dt_w * dt_w, axis=1)
        ss_xy_w = np.sum(w_vec * dt_w * dc_w, axis=1)
        w_ok = ss_xx_w > 1e-12
        w_slope = np.where(w_ok, ss_xy_w / np.where(w_ok, ss_xx_w, 1.0), slope_ols)
        w_inter = y_w - w_slope * x_w
        wlr_c[reg_ok] = w_slope

        if np.any(ge3):
            ss_tot_w = np.sum(w_vec * dc_w * dc_w, axis=1)
            res_w = np.where(vm, cv - (w_inter[:, None] + w_slope[:, None] * tv), 0.0)
            ss_res_w = np.sum(w_vec * res_w * res_w, axis=1)
            w_r2 = np.where(
                ss_tot_w > 1e-12,
                np.clip(1.0 - (ss_res_w / np.where(ss_tot_w > 1e-12, ss_tot_w, 1.0)), 0.0, 1.0),
                1.0,
            )
            reg_idx = np.flatnonzero(reg_ok)
            w_r2_final = np.where(w_ok, w_r2, r2_linear[reg_ok])
            wlr_c_r2[reg_idx[ge3]] = w_r2_final[ge3]

    # Kinematic differences, acceleration, and volatility
    n_epochs = len(t_rel_arr)
    for i in range(n_transects):
        nv_i = int(n_valid[i])
        if nv_i < 2:
            continue
        k_i = float(scale_k[i])
        vm_i = valid_mat[i]
        t_v = t_rel_arr[vm_i]
        c_v = c_mat[i, vm_i] / k_i
        w_v = w_mat[i, vm_i] / k_i
        l_v = l_mat[i, vm_i] / k_i
        r_v = r_mat[i, vm_i] / k_i
        dt_last = max(1.0 / 365.25, float(t_v[-1] - t_v[-2]))
        v_curr[i] = (c_v[-1] - c_v[-2]) / dt_last
        w_exp[i] = (w_v[-1] - w_v[-2]) / dt_last
        delta_l[i] = l_v[-1] - l_v[-2]
        delta_r[i] = r_v[-1] - r_v[-2]
        if nv_i >= 3:
            step_dts = np.maximum(1.0 / 365.25, np.diff(t_v))
            step_vels = np.diff(c_v) / step_dts
            volatility[i] = float(np.std(step_vels, ddof=1))
            dt_prev_i = max(1.0 / 365.25, float(t_v[-2] - t_v[-3]))
            v_prev_i = (c_v[-2] - c_v[-3]) / dt_prev_i
            dt_mid = 0.5 * (dt_last + dt_prev_i)
            accel[i] = (v_curr[i] - v_prev_i) / dt_mid
            accel_speed[i] = (abs(v_curr[i]) - abs(v_prev_i)) / dt_mid

    # Families 2-7 & planform hint: grouped strictly per Reach_ID when >= 2 named reaches exist
    curv_center = np.full(n_transects, np.nan, dtype=np.float64)
    curv_lb = np.full(n_transects, np.nan, dtype=np.float64)
    curv_rb = np.full(n_transects, np.nan, dtype=np.float64)
    radius_rc = np.full(n_transects, np.nan, dtype=np.float64)
    hickin_rc_w = np.full(n_transects, np.nan, dtype=np.float64)
    s_mono = np.full(n_transects, np.nan, dtype=np.float64)
    lag_up1 = np.full(n_transects, np.nan, dtype=np.float64)
    lag_up2 = np.full(n_transects, np.nan, dtype=np.float64)
    lag_up3 = np.full(n_transects, np.nan, dtype=np.float64)
    lag_up4 = np.full(n_transects, np.nan, dtype=np.float64)
    lag_up5 = np.full(n_transects, np.nan, dtype=np.float64)
    curv_grad = np.full(n_transects, np.nan, dtype=np.float64)
    sinuosity_local = np.full(n_transects, np.nan, dtype=np.float64)
    deflect_angle = np.full(n_transects, np.nan, dtype=np.float64)
    bend_rel_pos = np.full(n_transects, 0.5, dtype=np.float64)
    norm_width = np.full(n_transects, np.nan, dtype=np.float64)
    neck_dist = np.full(n_transects, np.nan, dtype=np.float64)
    neck_width_ratio = np.full(n_transects, np.nan, dtype=np.float64)
    spatial_var = np.full(n_transects, np.nan, dtype=np.float64)
    planform_hints: List[str] = ["Confined_or_Narrow"] * n_transects

    asymmetry_ratio = np.clip((delta_l + delta_r) / (np.abs(delta_l) + np.abs(delta_r) + 1e-3), -1.0, 1.0)

    def _masked_curv_group(px: np.ndarray, py: np.ndarray, g_idx: np.ndarray, smooth_win_m: float) -> np.ndarray:
        sub_x = px[g_idx]
        sub_y = py[g_idx]
        sub_k = scale_k[g_idx]
        out_k = np.full(len(g_idx), np.nan, dtype=np.float64)
        fin = np.isfinite(sub_x) & np.isfinite(sub_y)
        if np.count_nonzero(fin) >= 3:
            k_sub = _compute_smoothed_spline_curvature(sub_x[fin], sub_y[fin], smooth_win_m)
            # Multiply curvature by local linear scale k (true kappa = k_proj * scale_k)
            out_k[fin] = k_sub * sub_k[fin]
        return out_k

    for _, g_idx in reach_groups:
        g_nw = normal_width_arr[g_idx]
        g_fin_nw = g_nw[np.isfinite(g_nw) & (g_nw > 0)]
        w_reach = max(float(np.mean(g_fin_nw)) if len(g_fin_nw) > 0 else w_mean, 1e-3)

        # Family 2: Arc-length / Spline-Smoothed Curvature & Hickin-Nanson Ratio (strictly recent_key)
        smooth_win_m = max(0.0, float(curvature_smooth_window_w) * w_reach)
        kc_g = _masked_curv_group(cx_curr, cy_curr, g_idx, smooth_win_m)
        kl_g = _masked_curv_group(lx_curr, ly_curr, g_idx, smooth_win_m)
        kr_g = _masked_curv_group(rx_curr, ry_curr, g_idx, smooth_win_m)
        curv_center[g_idx] = kc_g
        curv_lb[g_idx] = kl_g
        curv_rb[g_idx] = kr_g

        rc_cap = float(max_rc_w_cap) * w_reach
        min_k = 1.0 / max(rc_cap, 1e-6)
        fin_kc = np.isfinite(kc_g)
        abs_k = np.abs(np.where(fin_kc, kc_g, 0.0))
        rc_vals = np.where(abs_k > min_k, 1.0 / np.where(abs_k > min_k, abs_k, 1.0), rc_cap)
        rc_vals = np.where(fin_kc, np.minimum(rc_cap, rc_vals), np.nan)
        radius_rc[g_idx] = rc_vals
        abs_nw = np.abs(g_nw)
        ok_hn = fin_kc & np.isfinite(g_nw) & (abs_nw > 1e-3)
        hickin_rc_w[g_idx] = np.where(
            ok_hn,
            np.minimum(float(max_rc_w_cap), rc_vals / np.where(ok_hn, abs_nw, 1.0)),
            np.nan,
        )

        # Family 3 & 4: Physical Arc-Length Upstream Lags, Gradient, Sinuosity & Deflection
        fin_cg = np.isfinite(cx_curr[g_idx]) & np.isfinite(cy_curr[g_idx])
        c_idx_local = np.flatnonzero(fin_cg)
        c_idx = g_idx[c_idx_local]
        if len(c_idx) >= 2:
            cx_f, cy_f = cx_curr[c_idx], cy_curr[c_idx]
            s_raw = _cumulative_arc_length(cx_f, cy_f)
            seg_ds = np.diff(s_raw)
            seg_k = 0.5 * (scale_k[c_idx[:-1]] + scale_k[c_idx[1:]])
            s_true = np.zeros(len(c_idx), dtype=np.float64)
            s_true[1:] = np.cumsum(seg_ds / seg_k)
            s_mono_f = s_true.copy()
            for k in range(1, len(s_mono_f)):
                if s_mono_f[k] <= s_mono_f[k - 1]:
                    s_mono_f[k] = s_mono_f[k - 1] + 1e-3
            s_mono[c_idx] = s_mono_f

            lags_m = [float(mult) * w_reach for mult in lag_w_multiples]
            while len(lags_m) < 5:
                lags_m.append((lags_m[-1] + w_reach) if lags_m else w_reach)
            kc_f = curv_center[c_idx]
            lag_arrays_f = [
                np.interp(np.maximum(s_mono_f[0], s_mono_f - lm), s_mono_f, kc_f)
                for lm in lags_m[:5]
            ]
            lag_up1[c_idx], lag_up2[c_idx], lag_up3[c_idx], lag_up4[c_idx], lag_up5[c_idx] = lag_arrays_f

            if s_mono_f[-1] > s_mono_f[0]:
                curv_grad[c_idx] = np.gradient(kc_f, s_mono_f)

            half_sin_m = 0.5 * float(sinuosity_window_w) * w_reach
            s_lo = np.maximum(s_mono_f[0], s_mono_f - half_sin_m)
            s_hi = np.minimum(s_mono_f[-1], s_mono_f + half_sin_m)
            arc_span = s_hi - s_lo

            x_lo = np.interp(s_lo, s_mono_f, cx_f)
            y_lo = np.interp(s_lo, s_mono_f, cy_f)
            x_hi = np.interp(s_hi, s_mono_f, cx_f)
            y_hi = np.interp(s_hi, s_mono_f, cy_f)

            chord_true = np.hypot(x_hi - x_lo, y_hi - y_lo) / scale_k[c_idx]
            sin_f = np.where(arc_span > 1e-6, np.maximum(1.0, arc_span / np.maximum(chord_true, 1e-3)), 1.0)
            sinuosity_local[c_idx] = sin_f

            v1x, v1y = cx_f - x_lo, cy_f - y_lo
            v2x, v2y = x_hi - cx_f, y_hi - cy_f
            m1 = np.hypot(v1x, v1y)
            m2 = np.hypot(v2x, v2y)
            ok_ang = (arc_span > 1e-6) & (m1 > 1e-6) & (m2 > 1e-6)
            cos_a = np.zeros(len(c_idx), dtype=np.float64)
            cos_a[ok_ang] = np.clip(
                (v1x[ok_ang] * v2x[ok_ang] + v1y[ok_ang] * v2y[ok_ang]) / (m1[ok_ang] * m2[ok_ang]),
                -1.0,
                1.0,
            )
            def_f = np.zeros(len(c_idx), dtype=np.float64)
            def_f[ok_ang] = np.degrees(np.arccos(cos_a[ok_ang]))
            deflect_angle[c_idx] = def_f

            # Inflections filtered by dimensionless curvature deadband
            curv_deadband = float(min_bend_curv_w) / max(w_reach, 1e-3)
            min_bend_m = float(min_bend_arc_w) * w_reach
            inflections = [0]
            last_sig_sign = 0
            last_sig_idx = 0
            for j in range(len(c_idx)):
                kj = float(kc_f[j])
                if abs(kj) >= curv_deadband:
                    sgn = 1 if kj > 0.0 else -1
                    if last_sig_sign != 0 and sgn != last_sig_sign:
                        bracket = range(last_sig_idx, j + 1)
                        j_inf = min(bracket, key=lambda idx_k: abs(float(kc_f[idx_k])))
                        if (s_mono_f[j_inf] - s_mono_f[inflections[-1]]) >= min_bend_m and (s_mono_f[-1] - s_mono_f[j_inf]) >= min_bend_m:
                            inflections.append(j_inf)
                    last_sig_sign = sgn
                    last_sig_idx = j
            inflections.append(len(c_idx) - 1)
            for b in range(len(inflections) - 1):
                i0, i1 = inflections[b], inflections[b + 1]
                s_span = max(float(s_mono_f[i1] - s_mono_f[i0]), 1e-3)
                bend_rel_pos[c_idx[i0 : i1 + 1]] = (s_mono_f[i0 : i1 + 1] - s_mono_f[i0]) / s_span

        # Family 5: Normalized Width
        norm_width[g_idx] = g_nw / w_reach

        # Family 6: cKDTree Physical Arc-Length Meander Neck Proximity & Neck-to-Width Ratio
        min_neck_arc_m = float(neck_min_arc_w) * w_reach
        default_neck_m = float(max_rc_w_cap) * w_reach
        g_scale = scale_k[g_idx]
        neck_dist_raw = _compute_neck_distances_kdtree(
            cx_curr[g_idx], cy_curr[g_idx], s_mono[g_idx], min_neck_arc_m, default_neck_m * float(np.median(g_scale))
        )
        nd_g = np.minimum(default_neck_m, neck_dist_raw / g_scale)
        neck_dist[g_idx] = nd_g
        ok_nwr = np.isfinite(g_nw) & (abs_nw > 1e-3)
        neck_width_ratio[g_idx] = np.where(
            ok_nwr,
            np.minimum(float(max_rc_w_cap), nd_g / np.maximum(np.where(ok_nwr, abs_nw, 1.0), 1e-3)),
            np.nan,
        )

        # Family 7: O(N log N) Prefix-Sum Spatial Variance of Velocity
        half_var_m = 0.5 * float(spatial_var_window_w) * w_reach
        if len(c_idx) >= 1:
            spatial_var[c_idx] = _compute_spatial_velocity_variance(s_mono[c_idx], v_curr[c_idx], half_var_m)

        # Reach planform regime hint for downstream meandering-only gates
        g_hints = _classify_planform_hint(sinuosity_local[g_idx], g_nw, w_reach)
        for pos_g, hint_val in zip(g_idx, g_hints):
            planform_hints[int(pos_g)] = hint_val

    # Write all 29 canonical fields + extra fields onto transect records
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
        "Accel_Speed_m_yr2": accel_speed,
        "Cross_Bank_Flag": cross_bank_any,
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
            rec[fname] = None if not math.isfinite(val) else val
        for fname, arr in extra_arrays.items():
            val = float(arr[i])
            rec[fname] = None if not math.isfinite(val) else val
        rec["Reach_Planform_Hint"] = planform_hints[i]

    written: Optional[str] = None
    if write_output:
        target = out_transects or transects
        out_lyr = transects_layer or t_vl.layer_name
        written = write_vector(target, t_vl, layer=out_lyr)

    return {
        "output_path": written,
        "n_transects": n_transects,
        "years": col_keys,
        "dates": dates_sorted,
        "fields_populated": list(arrays.keys()),
        "extra_fields_populated": list(extra_arrays.keys()) + ["Reach_Planform_Hint"],
        "p_center": p_center,
        "p_width": p_width,
        "p_left": p_left,
        "p_right": p_right,
        "p_uncy": p_uncy,
        "W_mean": float(w_mean),
        "Scale_Correction_k": scale_k,
        "transects_data": transects_data,
        "sorted_tids": sorted_tids,
        "c_curr_arr": c_curr_arr,
        "w_curr_arr": w_curr_arr,
        "normal_width_m": normal_width_arr,
        "v_curr": v_curr,
        "accel": accel,
        "accel_speed": accel_speed,
        "curv_center": curv_center,
        "hickin_rc_w": hickin_rc_w,
        "sinuosity_local": sinuosity_local,
        "neck_dist": neck_dist,
        "neck_width_ratio": neck_width_ratio,
        "reach_planform_hint": planform_hints,
        "reprojected_from_3857": bool(crs_info.get("reprojected_from_3857", False)),
        "source_crs_epsg": crs_info.get("source_crs_epsg"),
        "crs_epsg": crs_info.get("crs_epsg"),
        "pre_reprojection_scale_k": float(crs_info.get("pre_reprojection_scale_k", 1.0)),
        "records_df": pd.DataFrame(t_vl.records),
        "transects_vl": t_vl,
        "crs": t_vl.crs,
    }
