# -*- coding: utf-8 -*-
"""
river_analysis.anomalies
========================

Pure-Python (ZERO ArcPy, ZERO new dependencies) Anomaly & Geomorphic Point-of-Interest
(POI) Detection Engine.

Strictly separates:
  - ``QA_ANOMALY``        — data-quality flags evaluated FIRST (never promoted to POIs)
  - ``GEOMORPHIC_POI``    — statistically tested or explicitly heuristic fluvial features
  - ``MODEL_DIAGNOSTIC``  — forecast prediction-interval exceedances

Evidence levels:
  - ``TESTED_FDR``        — hypothesis-tested with Benjamini-Hochberg FDR control
  - ``ROBUST_SCREEN``     — robust distribution screen (no p-value claimed)
  - ``HEURISTIC_RULE``    — rule-based heuristic threshold (unvalidated; confirm visually)

References (verified DOIs):
  - Ord & Getis (1995) doi:10.1111/j.1538-4632.1995.tb00912.x
  - Benjamini & Hochberg (1995) doi:10.1111/j.2517-6161.1995.tb02031.x
  - Caldas de Castro & Singer (2006) doi:10.1111/j.0016-7363.2006.00682.x
  - Mann (1945) doi:10.2307/1907187; Sen (1968) doi:10.1080/01621459.1968.10480934
  - Hamed & Rao (1998) doi:10.1016/S0022-1694(97)00125-X
  - Pettitt (1979) doi:10.2307/2346729
  - Iglewicz & Hoaglin (1993) ASQC Quality Press vol. 16 (modified Z = 0.6745*(x-med)/MAD)
  - Lea & Legleiter (2016) doi:10.1016/j.geomorph.2016.01.009
  - Wheaton et al. (2010) doi:10.1002/esp.1886
  - Mount et al. (2013) doi:10.1016/j.geomorph.2012.07.017
"""

from __future__ import annotations

import datetime
import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
import pyproj
from scipy import stats
from shapely.geometry import LineString, Point

from river_analysis.io import (
    VectorLayer,
    parse_date_value,
    read_vector,
    split_vector_target,
    write_table,
    write_vector,
)

logger = logging.getLogger(__name__)

POI_COLUMNS: Tuple[str, ...] = (
    "POI_ID",
    "POI_Class",
    "POI_Category",
    "Evidence_Level",
    "Station_km",
    "Station_End_km",
    "Reach_ID",
    "Transect_ID",
    "Bank_Side",
    "Lat",
    "Lon",
    "X_native",
    "Y_native",
    "Metric_Name",
    "Metric_Value",
    "Unit",
    "Effect_vs_LoD",
    "Robust_Z",
    "Gi_Star_Z",
    "Gi_Bandwidth_km",
    "p_raw",
    "p_FDR",
    "N_Epochs",
    "Persistence_Frac",
    "Epoch_or_Period",
    "Data_Quality_Flag",
    "Confidence_Caveat",
)

VALID_POI_CLASSES = frozenset({"QA_ANOMALY", "GEOMORPHIC_POI", "MODEL_DIAGNOSTIC"})
VALID_EVIDENCE_LEVELS = frozenset({"TESTED_FDR", "ROBUST_SCREEN", "HEURISTIC_RULE"})

_AUTO_REACH_BLOCK_KM = 10.0
_OBLIQUITY_THRESHOLD = 0.7
_SCALE_K_DEVIATION_THRESHOLD = 0.0015
_MODIFIED_Z_THRESHOLD = 3.5
_JUMP_LOD_MULTIPLIER = 3.0
_MIN_MK_EPOCHS = 3
_MIN_HAMED_RAO_EPOCHS = 10
_MIN_PETTITT_EPOCHS = 10
_DEFAULT_NECK_HIGH = 2.0
_DEFAULT_NECK_CRITICAL = 1.2
_CENSOR_RATIO_CAP = 50.0


@dataclass
class AnomalyPOIResult:
    """Structured result returned by ``detect_anomalies_and_pois``."""

    pois_df: pd.DataFrame
    qa_summary_df: pd.DataFrame
    points_vl: Optional[VectorLayer] = None
    segments_vl: Optional[VectorLayer] = None
    out_gpkg: Optional[str] = None
    out_geojson: Optional[str] = None
    out_csv_dir: Optional[str] = None
    summary_csv_path: Optional[str] = None
    qa_csv_path: Optional[str] = None
    systemic_shift_intervals: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Statistical primitives (pure NumPy / SciPy)
# ---------------------------------------------------------------------------


def _benjamini_hochberg(pvals: np.ndarray) -> np.ndarray:
    """NaN-safe Benjamini-Hochberg FDR adjusted p-values clipped to [0, 1]."""
    p = np.asarray(pvals, dtype=np.float64)
    out = np.full(p.shape, np.nan, dtype=np.float64)
    valid = np.isfinite(p)
    m = int(np.sum(valid))
    if m == 0:
        return out
    pv = np.clip(p[valid], 0.0, 1.0)
    order = np.argsort(pv)
    sorted_p = pv[order]
    ranks = np.arange(1, m + 1, dtype=np.float64)
    adj = sorted_p * (float(m) / ranks)
    # Enforce monotonicity from largest rank down to smallest
    adj = np.minimum.accumulate(adj[::-1])[::-1]
    adj = np.clip(adj, 0.0, 1.0)
    restored = np.empty(m, dtype=np.float64)
    restored[order] = adj
    out[valid] = restored
    return out


def _sens_slope_vec(t: np.ndarray, y: np.ndarray) -> float:
    """Exact Sen's median pairwise slope for finite 1D arrays (t sorted)."""
    n = len(t)
    if n < 2:
        return float("nan")
    iu, ju = np.triu_indices(n, k=1)
    dt = t[ju] - t[iu]
    ok = dt > 1e-12
    if not np.any(ok):
        return float("nan")
    slopes = (y[ju[ok]] - y[iu[ok]]) / dt[ok]
    return float(np.median(slopes))


def _mann_kendall_test(
    t: np.ndarray,
    y: np.ndarray,
    *,
    use_hamed_rao: bool = True,
) -> Tuple[float, float, float, float, bool]:
    """
    Two-sided Mann-Kendall trend test with tie correction and optional
    Hamed-Rao (1998) modified variance when ``n >= 10``.

    Returns ``(S, Z, p_raw, sen_slope, hamed_rao_applied)``.
    """
    n = len(y)
    if n < _MIN_MK_EPOCHS:
        return float("nan"), float("nan"), float("nan"), float("nan"), False

    order = np.argsort(t, kind="mergesort")
    ts = np.asarray(t[order], dtype=np.float64)
    ys = np.asarray(y[order], dtype=np.float64)
    slope = _sens_slope_vec(ts, ys)
    if not math.isfinite(slope):
        return float("nan"), float("nan"), float("nan"), float("nan"), False

    # Pairwise sign sum S (exact, fast for typical n <= 60)
    iu, ju = np.triu_indices(n, k=1)
    diffs = ys[ju] - ys[iu]
    s_stat = float(np.sum(np.sign(diffs)))

    # Tie-corrected variance Var(S)
    _, counts = np.unique(ys, return_counts=True)
    tie_term = float(np.sum(counts * (counts - 1.0) * (2.0 * counts + 5.0)))
    var_s = (n * (n - 1.0) * (2.0 * n + 5.0) - tie_term) / 18.0
    if var_s <= 1e-12:
        return s_stat, 0.0, 1.0, slope, False

    hr_applied = False
    if use_hamed_rao and n >= _MIN_HAMED_RAO_EPOCHS:
        # Hamed & Rao (1998): rank autocorrelation of Sen-detrended residuals
        intercept = float(np.median(ys - slope * ts))
        resid = ys - (intercept + slope * ts)
        ranks = stats.rankdata(resid)
        r_centered = ranks - np.mean(ranks)
        denom = float(np.sum(r_centered ** 2))
        if denom > 1e-12:
            z_crit = 1.959963984540054  # two-sided alpha=0.05
            sig_bound = z_crit / math.sqrt(float(n))
            acf_sum = 0.0
            max_lag = n - 1
            for k in range(1, max_lag):
                num = float(np.sum(r_centered[: n - k] * r_centered[k:]))
                rho_k = num / denom
                if abs(rho_k) > sig_bound:
                    acf_sum += (n - k) * (n - k - 1.0) * (n - k - 2.0) * rho_k
            mod_factor = 1.0 + (2.0 / (n * (n - 1.0) * (n - 2.0))) * acf_sum
            # Guard against extreme negative modification collapsing variance
            mod_factor = max(0.05, float(mod_factor))
            var_s *= mod_factor
            hr_applied = True

    if s_stat > 0.0:
        z_stat = (s_stat - 1.0) / math.sqrt(var_s)
    elif s_stat < 0.0:
        z_stat = (s_stat + 1.0) / math.sqrt(var_s)
    else:
        z_stat = 0.0

    p_raw = float(2.0 * stats.norm.sf(abs(z_stat)))
    p_raw = min(1.0, max(0.0, p_raw))
    return s_stat, float(z_stat), p_raw, float(slope), hr_applied


def _pettitt_test(x: np.ndarray) -> Tuple[int, float, float]:
    """
    Pettitt (1979) non-parametric single change-point test for ``T >= 10``.
    Returns ``(split_index_0based, K_stat, p_approx)`` where the step occurs
    between ``split_index`` and ``split_index + 1``.
    """
    arr = np.asarray(x, dtype=np.float64)
    t_len = len(arr)
    if t_len < _MIN_PETTITT_EPOCHS:
        return -1, float("nan"), float("nan")

    # U_t = sum_{i<=t} sum_{j>t} sgn(x_i - x_j)
    sgn_mat = np.sign(arr[:, None] - arr[None, :])
    u_vals = np.empty(t_len - 1, dtype=np.float64)
    # Row prefix / suffix cumulative trick gives exact U_t in O(T^2) without 3D alloc
    row_sums = np.sum(sgn_mat, axis=1)
    # Wait: U_t = U_{t-1} + sum_{j>t} sgn(x_t - x_j) - sum_{i<t} sgn(x_i - x_t)
    # Since sgn is antisymmetric, -sgn(x_i - x_t) == sgn(x_t - x_i),
    # so U_t - U_{t-1} == sum_all_j sgn(x_t - x_j) == row_sums[t]!
    u_vals = np.cumsum(row_sums[:-1])
    abs_u = np.abs(u_vals)
    best_idx = int(np.argmax(abs_u))
    k_stat = float(abs_u[best_idx])
    denom = float(t_len ** 3 + t_len ** 2)
    p_approx = float(min(1.0, 2.0 * math.exp(-6.0 * (k_stat ** 2) / denom))) if denom > 0 else 1.0
    return best_idx, k_stat, p_approx


def _getis_ord_gi_star_permuted(
    stations_m: np.ndarray,
    values: np.ndarray,
    bandwidth_m: float,
    *,
    n_permutations: int = 499,
    seed: int = 42,
    gap_factor: float = 3.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Along-river 1D Getis-Ord Gi* with gap-broken binary band weights and
    exact vectorized conditional permutations (fixing self value ``x_i`` at ``i``).

    Returns ``(gi_z, p_raw, p_fdr, seg_id)`` aligned to the input order.
    """
    n = len(stations_m)
    gi_z = np.full(n, np.nan, dtype=np.float64)
    p_raw = np.full(n, np.nan, dtype=np.float64)
    p_fdr = np.full(n, np.nan, dtype=np.float64)
    seg_id = np.full(n, -1, dtype=np.int32)
    if n < 3:
        return gi_z, p_raw, p_fdr, seg_id

    order = np.argsort(stations_m, kind="mergesort")
    s_ord = np.asarray(stations_m[order], dtype=np.float64)
    x_ord = np.asarray(values[order], dtype=np.float64)

    # Identify contiguous river segments broken at gaps > gap_factor * median_spacing
    diffs = np.diff(s_ord)
    pos_diffs = diffs[diffs > 1e-6]
    med_spacing = float(np.median(pos_diffs)) if len(pos_diffs) > 0 else 100.0
    gap_thresh = gap_factor * med_spacing
    seg_ord = np.zeros(n, dtype=np.int32)
    cur_seg = 0
    for i in range(1, n):
        if diffs[i - 1] > gap_thresh:
            cur_seg += 1
        seg_ord[i] = cur_seg

    # Build gap-broken binary band neighbor ranges [left_i, right_i) in O(N log N)
    left_idx = np.empty(n, dtype=np.int32)
    right_idx = np.empty(n, dtype=np.int32)
    for sid in range(cur_seg + 1):
        idxs = np.flatnonzero(seg_ord == sid)
        s0, s1 = int(idxs[0]), int(idxs[-1]) + 1
        seg_s = s_ord[s0:s1]
        l_rel = np.searchsorted(seg_s, seg_s - bandwidth_m, side="left")
        r_rel = np.searchsorted(seg_s, seg_s + bandwidth_m, side="right")
        left_idx[s0:s1] = s0 + l_rel
        right_idx[s0:s1] = s0 + r_rel

    w_i = (right_idx - left_idx).astype(np.float64)
    x_bar = float(np.mean(x_ord))
    s_var = float(np.mean(x_ord ** 2) - x_bar ** 2)
    if s_var <= 1e-18 or n < 3:
        seg_id[order] = seg_ord
        return gi_z, p_raw, p_fdr, seg_id
    s_std = math.sqrt(s_var)

    denom_inner = (float(n) * w_i - w_i ** 2) / float(n - 1)
    valid_gi = (w_i >= 2.0) & (denom_inner > 1e-12)
    gi_denom = np.where(valid_gi, s_std * np.sqrt(np.maximum(denom_inner, 1e-12)), 1.0)

    # Observed Gi*
    prefix = np.concatenate(([0.0], np.cumsum(x_ord)))
    obs_sum = prefix[right_idx] - prefix[left_idx]
    obs_gi = np.where(valid_gi, (obs_sum - x_bar * w_i) / gi_denom, np.nan)
    abs_obs_gi = np.abs(obs_gi)

    # Exact vectorized conditional permutations:
    # For each permutation perm, let px = x_ord[perm] and loc = inverse_perm.
    # If x_ord[i] already sits inside [left_i, right_i), cond_sum = raw_sum;
    # otherwise swap out px[i] for x_ord[i] -> cond_sum = raw_sum - px[i] + x_ord[i].
    rng = np.random.default_rng(seed)
    n_perm = max(1, int(n_permutations))
    exceed = np.zeros(n, dtype=np.int32)
    idx_arange = np.arange(n, dtype=np.int32)
    inv_perm = np.empty(n, dtype=np.int32)
    pref_p = np.empty(n + 1, dtype=np.float64)
    pref_p[0] = 0.0

    for _ in range(n_perm):
        perm = rng.permutation(n)
        px = x_ord[perm]
        inv_perm[perm] = idx_arange
        np.cumsum(px, out=pref_p[1:])
        raw_sum = pref_p[right_idx] - pref_p[left_idx]
        x_in_win = (inv_perm >= left_idx) & (inv_perm < right_idx)
        cond_sum = np.where(x_in_win, raw_sum, raw_sum - px + x_ord)
        perm_gi = (cond_sum - x_bar * w_i) / gi_denom
        exceed += (valid_gi & (np.abs(perm_gi) >= (abs_obs_gi - 1e-12))).astype(np.int32)

    # Phipson & Smyth (2010) pseudo-count avoids exact zero p-values
    p_ord = np.where(valid_gi, (exceed.astype(np.float64) + 1.0) / float(n_perm + 1), np.nan)
    p_fdr_ord = _benjamini_hochberg(p_ord)

    gi_z[order] = obs_gi
    p_raw[order] = p_ord
    p_fdr[order] = p_fdr_ord
    seg_id[order] = seg_ord
    return gi_z, p_raw, p_fdr, seg_id


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_latest_width_col(columns: Sequence[str]) -> Optional[str]:
    found: List[Tuple[int, str]] = []
    for c in columns:
        m = re.match(r"^Width_(\d{4})_m$", c, flags=re.IGNORECASE)
        if m:
            found.append((int(m.group(1)), c))
    if not found:
        return None
    found.sort(key=lambda x: x[0])
    return found[-1][1]


def _get_neck_thresholds() -> Tuple[float, float]:
    try:
        from river_analysis.dynamics import DEFAULT_DYNAMICS_CONFIG

        return (
            float(DEFAULT_DYNAMICS_CONFIG.get("neck_high", _DEFAULT_NECK_HIGH)),
            float(DEFAULT_DYNAMICS_CONFIG.get("neck_critical", _DEFAULT_NECK_CRITICAL)),
        )
    except Exception:
        return _DEFAULT_NECK_HIGH, _DEFAULT_NECK_CRITICAL


def _compute_transect_pin_coords(
    vl: Optional[VectorLayer],
    df: pd.DataFrame,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Computes native ``(X, Y)`` centerline pin positions at latest epoch
    (origin + ``C_curr_m`` along ray, fallback to midpoint) and reprojects to
    WGS84 ``(Lat, Lon)`` via ``pyproj`` (``always_xy=True``).
    """
    n = len(df)
    x_nat = np.full(n, np.nan, dtype=np.float64)
    y_nat = np.full(n, np.nan, dtype=np.float64)
    lat = np.full(n, np.nan, dtype=np.float64)
    lon = np.full(n, np.nan, dtype=np.float64)
    if vl is None or len(vl.geometries) != n:
        return x_nat, y_nat, lat, lon

    c_curr = (
        pd.to_numeric(df["C_curr_m"], errors="coerce").to_numpy(dtype=np.float64)
        if "C_curr_m" in df.columns
        else np.full(n, np.nan, dtype=np.float64)
    )
    for i, g in enumerate(vl.geometries):
        if g is None or g.is_empty:
            continue
        geom_line = g
        if not isinstance(geom_line, LineString) and hasattr(geom_line, "geoms"):
            parts = [p for p in geom_line.geoms if isinstance(p, LineString) and len(p.coords) >= 2]
            geom_line = parts[0] if parts else None
        if isinstance(geom_line, LineString) and len(geom_line.coords) >= 2:
            c_val = c_curr[i]
            if math.isfinite(c_val):
                ox, oy = geom_line.coords[0][:2]
                ex, ey = geom_line.coords[-1][:2]
                ln = math.hypot(ex - ox, ey - oy)
                if ln > 1e-9:
                    x_nat[i] = ox + float(c_val) * ((ex - ox) / ln)
                    y_nat[i] = oy + float(c_val) * ((ey - oy) / ln)
                    continue
            mid = geom_line.interpolate(0.5, normalized=True)
            x_nat[i], y_nat[i] = float(mid.x), float(mid.y)
        else:
            cp = g.centroid
            x_nat[i], y_nat[i] = float(cp.x), float(cp.y)

    fin = np.isfinite(x_nat) & np.isfinite(y_nat)
    if np.any(fin) and vl.crs is not None:
        try:
            transformer = pyproj.Transformer.from_crs(vl.crs, "EPSG:4326", always_xy=True)
            lon_f, lat_f = transformer.transform(x_nat[fin], y_nat[fin])
            lon[fin] = np.asarray(lon_f, dtype=np.float64)
            lat[fin] = np.asarray(lat_f, dtype=np.float64)
        except Exception as exc:
            logger.warning("Could not reproject POI pin coordinates to EPSG:4326: %s", exc)
    return x_nat, y_nat, lat, lon


def _resolve_stations_m(df: pd.DataFrame) -> np.ndarray:
    n = len(df)
    if "Station_m" in df.columns:
        st = pd.to_numeric(df["Station_m"], errors="coerce").to_numpy(dtype=np.float64)
        if np.any(np.isfinite(st)):
            return st
    if "Station_km" in df.columns:
        st = pd.to_numeric(df["Station_km"], errors="coerce").to_numpy(dtype=np.float64) * 1000.0
        if np.any(np.isfinite(st)):
            return st
    if "TransectID" in df.columns:
        tids = pd.to_numeric(df["TransectID"], errors="coerce").to_numpy(dtype=np.float64)
        return tids * 100.0
    return np.arange(n, dtype=np.float64) * 100.0


def _resolve_reach_ids(
    df: pd.DataFrame,
    stations_m: np.ndarray,
    reach_prefix: Optional[str] = None,
) -> Tuple[np.ndarray, bool]:
    """Uses ``Reach_ID`` when populated; otherwise auto-blocks by 10 km (MAUP-caveated).

    When ``reach_prefix`` is supplied, auto-blocked IDs are prefixed
    (e.g. ``R4_B001``) to prevent ``R001..R033`` collisions across concatenated reaches.
    """
    n = len(df)
    pfx = str(reach_prefix).strip() if reach_prefix else ""
    if "Reach_ID" in df.columns:
        raw = df["Reach_ID"].fillna("").astype(str).str.strip().to_numpy(dtype=object)
        if np.any(raw != ""):
            if pfx:
                prefixed = np.array(
                    [r if (not r or r.startswith(f"{pfx}_") or r == pfx) else f"{pfx}_{r}" for r in raw],
                    dtype=object,
                )
                return prefixed, False
            return raw, False
    out = np.empty(n, dtype=object)
    for i in range(n):
        s_km = stations_m[i] / 1000.0 if math.isfinite(stations_m[i]) else 0.0
        blk = max(0, int(math.floor(s_km / _AUTO_REACH_BLOCK_KM))) + 1
        out[i] = f"{pfx}_B{blk:03d}" if pfx else f"R{blk:03d}"
    return out, True


def _resolve_local_width(df: pd.DataFrame) -> np.ndarray:
    n = len(df)
    for col in ("Normal_Wetted_Width_m", "Mean_Width_m", "W_curr_m"):
        if col in df.columns:
            w = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=np.float64)
            if np.any(np.isfinite(w) & (w > 0.0)):
                return w
    w_latest = _extract_latest_width_col(list(df.columns))
    if w_latest:
        return pd.to_numeric(df[w_latest], errors="coerce").to_numpy(dtype=np.float64)
    return np.full(n, np.nan, dtype=np.float64)


def _build_transect_rays(transects_vl: Optional[VectorLayer]) -> Dict[int, Tuple[float, float, float, float]]:
    """Build (ox, oy, ux, uy) ray basis per TransectID matching change.py."""
    rays: Dict[int, Tuple[float, float, float, float]] = {}
    if transects_vl is None or not transects_vl.geometries or not transects_vl.records:
        return rays
    t_cols = list(transects_vl.records[0].keys())
    tid_col = next((c for c in ("TransectID", "Transect_ID", "TransectId", "tid", "TRANSECT_ID") if c in t_cols), None)
    for idx, (geom, rec) in enumerate(zip(transects_vl.geometries, transects_vl.records)):
        if geom is None or geom.is_empty:
            continue
        raw_tid = rec.get(tid_col) if tid_col else (idx + 1)
        try:
            tid_i = int(round(float(raw_tid)))
        except (TypeError, ValueError):
            continue
        line = geom.geoms[0] if hasattr(geom, "geoms") and len(geom.geoms) > 0 else geom
        coords = list(getattr(line, "coords", ()))
        if len(coords) < 2:
            continue
        x0, y0 = float(coords[0][0]), float(coords[0][1])
        x1, y1 = float(coords[-1][0]), float(coords[-1][1])
        tlen = math.hypot(x1 - x0, y1 - y0)
        if tlen > 1e-9:
            rays[tid_i] = (x0, y0, (x1 - x0) / tlen, (y1 - y0) / tlen)
    return rays


def _parse_intersects_panel(
    intersects: Union[str, VectorLayer, pd.DataFrame, None],
    tids_valid: set[int],
    scale_k_map: Dict[int, float],
    default_uncy_m: float = 10.0,
    transects_vl: Optional[VectorLayer] = None,
) -> Optional[pd.DataFrame]:
    """
    Loads and normalizes the multi-epoch intersection layer into a clean DataFrame
    with columns: ``tid, side, date, year_float, dist_m, uncy_m``.

    When no explicit distance column is present (e.g., Tool 2.1 GeoPackages),
    projects ``Selected == 1`` point geometries onto each transect's ray basis
    (matching ``change.py``'s signed ``ray_dist`` convention).
    """
    if intersects is None:
        return None
    i_geoms: Optional[List[Any]] = None
    if isinstance(intersects, pd.DataFrame):
        idf = intersects.copy()
    elif isinstance(intersects, VectorLayer):
        idf = intersects.to_dataframe(include_geometry=False).copy()
        i_geoms = list(intersects.geometries) if intersects.geometries else None
    else:
        target_crs = transects_vl.crs if (transects_vl is not None and transects_vl.crs is not None) else None
        i_vl = read_vector(os.fspath(intersects), target_crs=target_crs)
        idf = i_vl.to_dataframe(include_geometry=False).copy()
        i_geoms = list(i_vl.geometries) if i_vl.geometries else None

    if idf.empty:
        return None

    # Keep only Selected == 1 rows when the column exists (keeping geometry aligned)
    if "Selected" in idf.columns:
        sel_mask = (pd.to_numeric(idf["Selected"], errors="coerce").fillna(0) == 1).to_numpy()
        idf = idf.loc[sel_mask].reset_index(drop=True)
        if i_geoms is not None and len(i_geoms) == len(sel_mask):
            i_geoms = [g for g, keep in zip(i_geoms, sel_mask) if keep]
        if idf.empty:
            return None
    else:
        idf = idf.reset_index(drop=True)

    tid_col = next((c for c in ("TransectID", "tid", "TRANSECT_ID") if c in idf.columns), None)
    side_col = next((c for c in ("Bank_Side", "Side", "bank_side") if c in idf.columns), None)
    date_col = next((c for c in ("Date", "Survey_Date", "date", "Year") if c in idf.columns), None)
    dist_col = next((c for c in ("ray_dist", "Distance_m", "Dist_m", "distance", "Distance") if c in idf.columns), None)
    uncy_col = next((c for c in ("Uncy_m", "Uncertainty", "uncy") if c in idf.columns), None)

    tids = pd.to_numeric(idf[tid_col], errors="coerce") if tid_col else None
    dists: Optional[pd.Series] = None
    if dist_col is not None:
        dists = pd.to_numeric(idf[dist_col], errors="coerce")
    elif tid_col and side_col and date_col and i_geoms is not None and transects_vl is not None:
        rays = _build_transect_rays(transects_vl)
        if rays:
            proj_vals = np.full(len(idf), np.nan, dtype=np.float64)
            tid_arr = tids.to_numpy(dtype=np.float64) if tids is not None else np.array([], dtype=np.float64)
            for idx, (tid_v, geom) in enumerate(zip(tid_arr.tolist(), i_geoms)):
                if geom is None or geom.is_empty or not math.isfinite(tid_v):
                    continue
                ray = rays.get(int(round(tid_v)))
                if ray is None:
                    continue
                pt = geom if geom.geom_type == "Point" else geom.centroid
                ox, oy, ux, uy = ray
                proj_vals[idx] = (float(pt.x) - ox) * ux + (float(pt.y) - oy) * uy
            if np.any(np.isfinite(proj_vals)):
                dists = pd.Series(proj_vals, index=idf.index)

    if not (tid_col and side_col and date_col and dists is not None):
        logger.warning(
            "Intersects layer missing required columns (found=%s); skipping MK/jump detectors.",
            list(idf.columns),
        )
        return None

    uncies = pd.to_numeric(idf[uncy_col], errors="coerce") if uncy_col else pd.Series(default_uncy_m, index=idf.index)
    uncies = uncies.where(np.isfinite(uncies) & (uncies > 0.0), default_uncy_m)

    raw_sides = idf[side_col].fillna("").astype(str).str.strip().str.upper()
    sides = np.where(raw_sides.str.startswith("L"), "L", np.where(raw_sides.str.startswith("R"), "R", ""))

    parsed_dates: List[Optional[datetime.date]] = [parse_date_value(v) for v in idf[date_col].tolist()]
    valid_rows = []
    for tid_v, s_v, d_obj, dist_v, u_v in zip(tids.tolist(), sides.tolist(), parsed_dates, dists.tolist(), uncies.tolist()):
        if not (s_v in ("L", "R") and d_obj is not None and math.isfinite(tid_v) and math.isfinite(dist_v)):
            continue
        tid_i = int(round(tid_v))
        if tids_valid and tid_i not in tids_valid:
            continue
        k_val = scale_k_map.get(tid_i, 1.0)
        if not (math.isfinite(k_val) and k_val > 1e-6):
            k_val = 1.0
        # Apply change.py sign convention: + = accretion/channelward, - = erosion/landward
        signed_dist = (-float(dist_v) if s_v == "L" else float(dist_v)) / k_val
        year_float = d_obj.year + (d_obj.timetuple().tm_yday - 1) / 365.25
        valid_rows.append((tid_i, s_v, d_obj, d_obj.isoformat(), year_float, signed_dist, float(u_v)))

    if not valid_rows:
        return None
    out = pd.DataFrame(
        valid_rows,
        columns=["tid", "side", "date_obj", "date_iso", "year_float", "dist_m", "uncy_m"],
    )
    return out


def _empty_pois_df() -> pd.DataFrame:
    return pd.DataFrame(columns=list(POI_COLUMNS))


def _make_poi_row(
    *,
    poi_class: str,
    poi_category: str,
    evidence_level: str,
    station_km: float = float("nan"),
    station_end_km: float = float("nan"),
    reach_id: str = "",
    transect_id: Optional[int] = None,
    bank_side: str = "",
    lat: float = float("nan"),
    lon: float = float("nan"),
    x_native: float = float("nan"),
    y_native: float = float("nan"),
    metric_name: str = "",
    metric_value: float = float("nan"),
    unit: str = "",
    effect_vs_lod: float = float("nan"),
    robust_z: float = float("nan"),
    gi_star_z: float = float("nan"),
    gi_bandwidth_km: float = float("nan"),
    p_raw: float = float("nan"),
    p_fdr: float = float("nan"),
    n_epochs: Optional[int] = None,
    persistence_frac: float = float("nan"),
    epoch_or_period: str = "",
    data_quality_flag: str = "OK",
    confidence_caveat: str = "",
) -> Dict[str, Any]:
    return {
        "POI_ID": "",
        "POI_Class": poi_class,
        "POI_Category": poi_category,
        "Evidence_Level": evidence_level,
        "Station_km": round(float(station_km), 3) if math.isfinite(station_km) else np.nan,
        "Station_End_km": round(float(station_end_km), 3) if math.isfinite(station_end_km) else np.nan,
        "Reach_ID": str(reach_id),
        "Transect_ID": int(transect_id) if transect_id is not None else np.nan,
        "Bank_Side": str(bank_side),
        "Lat": round(float(lat), 6) if math.isfinite(lat) else np.nan,
        "Lon": round(float(lon), 6) if math.isfinite(lon) else np.nan,
        "X_native": round(float(x_native), 3) if math.isfinite(x_native) else np.nan,
        "Y_native": round(float(y_native), 3) if math.isfinite(y_native) else np.nan,
        "Metric_Name": str(metric_name),
        "Metric_Value": float(metric_value) if math.isfinite(metric_value) else np.nan,
        "Unit": str(unit),
        "Effect_vs_LoD": round(float(effect_vs_lod), 3) if math.isfinite(effect_vs_lod) else np.nan,
        "Robust_Z": round(float(robust_z), 3) if math.isfinite(robust_z) else np.nan,
        "Gi_Star_Z": round(float(gi_star_z), 3) if math.isfinite(gi_star_z) else np.nan,
        "Gi_Bandwidth_km": round(float(gi_bandwidth_km), 3) if math.isfinite(gi_bandwidth_km) else np.nan,
        "p_raw": float(p_raw) if math.isfinite(p_raw) else np.nan,
        "p_FDR": float(p_fdr) if math.isfinite(p_fdr) else np.nan,
        "N_Epochs": int(n_epochs) if n_epochs is not None else np.nan,
        "Persistence_Frac": round(float(persistence_frac), 3) if math.isfinite(persistence_frac) else np.nan,
        "Epoch_or_Period": str(epoch_or_period),
        "Data_Quality_Flag": str(data_quality_flag),
        "Confidence_Caveat": str(confidence_caveat),
    }


def _extract_planform_tables(planform_budget: Any) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame]]:
    if planform_budget is None:
        return None, None
    _EPOCH_SIG_COLS = (
        "Mean_Effective_Width_m",
        "Effective_Width_m",
        "Braiding_Intensity_Index",
        "Braiding_Intensity",
        "Wetted_Water_Area_km2",
        "Wetted_Area_km2",
        "Mean_Bank_to_Bank_Width_m",
    )
    if isinstance(planform_budget, pd.DataFrame):
        df = planform_budget
        if any(c in df.columns for c in _EPOCH_SIG_COLS):
            return df, None
        return None, df
    if isinstance(planform_budget, (str, os.PathLike)):
        p = os.fspath(planform_budget)
        if os.path.isfile(p) and p.lower().endswith(".csv"):
            df = pd.read_csv(p)
            if any(c in df.columns for c in _EPOCH_SIG_COLS):
                return df, None
            return None, df
        return None, None
    epoch_df = getattr(planform_budget, "epoch_metrics_df", None)
    budget_df = getattr(planform_budget, "period_budgets_df", None)
    return (
        epoch_df if isinstance(epoch_df, pd.DataFrame) and not epoch_df.empty else None,
        budget_df if isinstance(budget_df, pd.DataFrame) and not budget_df.empty else None,
    )


# ---------------------------------------------------------------------------
# Main public API
# ---------------------------------------------------------------------------


def detect_anomalies_and_pois(
    transects: Union[str, os.PathLike, VectorLayer, pd.DataFrame],
    intersects: Union[str, os.PathLike, VectorLayer, pd.DataFrame, None] = None,
    planform_budget: Optional[Any] = None,
    forecast_result: Optional[Any] = None,
    out_gpkg: Optional[str] = None,
    out_geojson: Optional[str] = None,
    out_csv_dir: Optional[str] = None,
    *,
    transects_layer: Optional[str] = None,
    lod_multiplier: float = 1.96,
    fdr_q: float = 0.05,
    n_permutations: int = 499,
    seed: int = 42,
    gi_bandwidth_m: Optional[float] = None,
    transects_vl: Optional[VectorLayer] = None,
    reach_prefix: Optional[str] = None,
) -> AnomalyPOIResult:
    """
    Runs the zero-fabrication QA gate and multi-detector POI & Anomaly suite.

    Parameters
    ----------
    transects:
        Path to enriched transects layer, ``VectorLayer``, or ``pd.DataFrame``.
    intersects:
        Optional multi-epoch bank-transect intersection layer (``Selected == 1``).
    planform_budget:
        Optional ``PlanformBudgetResult``, DataFrame, or CSV path from Tool 2B.1 (planform-budget).
    forecast_result:
        Optional ``ForecastResult`` or diagnostics dict from Tool 3.1.
    out_gpkg:
        Optional GeoPackage path receiving ``Hotspots_And_Anomalies`` (and segments),
        ``Summary_Stats_POIs_And_Anomalies``, and ``QA_Flag_Summary`` layers.
    out_geojson:
        Optional EPSG:4326 GeoJSON output path for ``Hotspots_And_Anomalies``.
    out_csv_dir:
        Optional folder for ``Summary_Stats_POIs_And_Anomalies.csv`` and ``QA_Flag_Summary.csv``.
    lod_multiplier:
        Level-of-Detection multiplier for trend materiality gating (default ``1.96``).
    fdr_q:
        Benjamini-Hochberg false discovery rate target (default ``0.05``).
    n_permutations:
        Number of exact conditional permutations for Getis-Ord ``Gi*`` (default ``499``).
    seed:
        Random seed ensuring reproducible ``Gi*`` permutation p-values (default ``42``).
    gi_bandwidth_m:
        Optional override for along-river ``Gi*`` bandwidth in meters.
    transects_vl:
        Optional pre-loaded ``VectorLayer`` (skips disk read when provided).
    """
    if transects_vl is not None:
        vl: Optional[VectorLayer] = transects_vl
        df = vl.to_dataframe(include_geometry=False).reset_index(drop=True)
    elif isinstance(transects, VectorLayer):
        vl = transects
        df = vl.to_dataframe(include_geometry=False).reset_index(drop=True)
    elif isinstance(transects, pd.DataFrame):
        vl = None
        df = transects.reset_index(drop=True)
    else:
        vl = read_vector(os.fspath(transects), layer=transects_layer)
        df = vl.to_dataframe(include_geometry=False).reset_index(drop=True)

    n = len(df)
    if n == 0:
        empty_df = _empty_pois_df()
        empty_qa = pd.DataFrame(columns=["QA_Flag", "Count_N", "Percent_of_Transects", "Policy"])
        return AnomalyPOIResult(pois_df=empty_df, qa_summary_df=empty_qa)

    cols = list(df.columns)
    tids = (
        pd.to_numeric(df["TransectID"], errors="coerce").fillna(-1).astype(int).to_numpy()
        if "TransectID" in cols
        else np.arange(1, n + 1, dtype=int)
    )
    tid_to_row = {int(t): i for i, t in enumerate(tids)}
    stations_m = _resolve_stations_m(df)
    stations_km = stations_m / 1000.0
    clean_prefix = str(reach_prefix).strip() if (reach_prefix and str(reach_prefix).strip()) else None
    reach_ids, reach_auto_blocked = _resolve_reach_ids(df, stations_m, reach_prefix=clean_prefix)
    x_nat, y_nat, lat, lon = _compute_transect_pin_coords(vl, df)
    w_local = _resolve_local_width(df)
    w_mean_global = float(np.nanmean(w_local[np.isfinite(w_local) & (w_local > 0)])) if np.any(np.isfinite(w_local) & (w_local > 0)) else float("nan")
    scale_k = (
        pd.to_numeric(df["Scale_Correction_k"], errors="coerce").fillna(1.0).to_numpy(dtype=np.float64)
        if "Scale_Correction_k" in cols
        else np.ones(n, dtype=np.float64)
    )
    scale_k_map = {int(tids[i]): float(scale_k[i]) for i in range(n)}
    default_uncy_m = 10.0
    if "Mean_Uncy_m" in cols:
        mu = pd.to_numeric(df["Mean_Uncy_m"], errors="coerce").dropna()
        mu = mu[(mu > 0) & np.isfinite(mu)]
        if not mu.empty:
            default_uncy_m = float(np.median(mu))

    maup_note = " Reach_ID auto-blocked at 10 km (MAUP caveat)." if reach_auto_blocked else ""
    poi_rows: List[Dict[str, Any]] = []

    # Load intersects panel once if supplied (falls back to geometry ray_dist projection)
    idf = _parse_intersects_panel(
        intersects,
        set(tid_to_row.keys()),
        scale_k_map,
        default_uncy_m=default_uncy_m,
        transects_vl=vl,
    )

    # ------------------------------------------------------------------
    # STAGE 0: QA GATE (ALWAYS FIRST — flagged transects never become POIs)
    # ------------------------------------------------------------------
    flag_cross_bank = np.zeros(n, dtype=bool)
    if "Cross_Bank_Flag" in cols:
        cb_raw = pd.to_numeric(df["Cross_Bank_Flag"], errors="coerce").fillna(0.0).to_numpy()
        flag_cross_bank = cb_raw >= 1.0

    # Epoch counts per transect/bank
    n_epochs_l = np.full(n, -1, dtype=int)
    n_epochs_r = np.full(n, -1, dtype=int)
    if idf is not None and not idf.empty:
        cnt_tbl = idf.groupby(["tid", "side"])["date_iso"].nunique()
        for (tid_v, side_v), cnt in cnt_tbl.items():
            ri = tid_to_row.get(int(tid_v))
            if ri is not None:
                if side_v == "L":
                    n_epochs_l[ri] = int(cnt)
                else:
                    n_epochs_r[ri] = int(cnt)
    else:
        if "N_Epochs_L" in cols:
            n_epochs_l = pd.to_numeric(df["N_Epochs_L"], errors="coerce").fillna(-1).astype(int).to_numpy()
        if "N_Epochs_R" in cols:
            n_epochs_r = pd.to_numeric(df["N_Epochs_R"], errors="coerce").fillna(-1).astype(int).to_numpy()

    flag_low_n = np.zeros(n, dtype=bool)
    if np.any(n_epochs_l >= 0) or np.any(n_epochs_r >= 0):
        flag_low_n = (
            ((n_epochs_l >= 0) & (n_epochs_l < _MIN_MK_EPOCHS))
            | ((n_epochs_r >= 0) & (n_epochs_r < _MIN_MK_EPOCHS))
        )
    for col in cols:
        if col.startswith(("Fluvial_Regime_", "Stability_Hazard_")):
            flag_low_n |= df[col].fillna("").astype(str).str.contains("Insufficient Data", case=False, na=False).to_numpy()

    flag_oblique = np.zeros(n, dtype=bool)
    latest_w_col = _extract_latest_width_col(cols)
    if "Normal_Wetted_Width_m" in cols and latest_w_col is not None:
        nw = pd.to_numeric(df["Normal_Wetted_Width_m"], errors="coerce").to_numpy(dtype=np.float64)
        lw = pd.to_numeric(df[latest_w_col], errors="coerce").to_numpy(dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where((lw > 1e-6) & np.isfinite(nw), nw / lw, np.nan)
        flag_oblique = np.isfinite(ratio) & (ratio < _OBLIQUITY_THRESHOLD)

    flag_scale_k = np.isfinite(scale_k) & (np.abs(scale_k - 1.0) > _SCALE_K_DEVIATION_THRESHOLD)

    flag_censored = np.zeros(n, dtype=bool)
    if "Neck_Width_Ratio" in cols:
        nwr = pd.to_numeric(df["Neck_Width_Ratio"], errors="coerce").to_numpy(dtype=np.float64)
        flag_censored |= np.isfinite(nwr) & (nwr >= _CENSOR_RATIO_CAP - 1e-6)
    if "Hickin_Rc_W" in cols:
        hrw = pd.to_numeric(df["Hickin_Rc_W"], errors="coerce").to_numpy(dtype=np.float64)
        flag_censored |= np.isfinite(hrw) & (hrw >= _CENSOR_RATIO_CAP - 1e-6)
    if "Neck_Dist_m" in cols and math.isfinite(w_mean_global) and w_mean_global > 0:
        nd = pd.to_numeric(df["Neck_Dist_m"], errors="coerce").to_numpy(dtype=np.float64)
        flag_censored |= np.isfinite(nd) & (nd >= (_CENSOR_RATIO_CAP * w_mean_global) - 1e-6)

    # Hard exclusion mask for geomorphic POIs
    qa_exclude = flag_cross_bank | flag_low_n

    # Compose combined QA flag string per transect
    qa_flag_strings: List[str] = []
    for i in range(n):
        tags: List[str] = []
        if flag_cross_bank[i]:
            tags.append("QA_CROSS_BANK")
        if flag_low_n[i]:
            tags.append("QA_LOW_N")
        if flag_oblique[i]:
            tags.append("QA_OBLIQUE")
        if flag_scale_k[i]:
            tags.append("QA_SCALE_K")
        if flag_censored[i]:
            tags.append("QA_CENSORED")
        qa_flag_strings.append("|".join(tags) if tags else "OK")

    # Emit QA_ANOMALY rows for hard-flagged transects (cross-bank, low-n, oblique, scale-k, censored)
    qa_emit_specs = (
        ("QA_CROSS_BANK", flag_cross_bank, "HEURISTIC_RULE", "Cross-bank geometry inversion (L<R); excluded from geomorphic POIs."),
        ("QA_LOW_N", flag_low_n, "HEURISTIC_RULE", "Fewer than 3 valid epochs or Insufficient Data; excluded from trend tests."),
        ("QA_OBLIQUE", flag_oblique, "HEURISTIC_RULE", "Normal/oblique width ratio < 0.7; width metrics excluded and confidence downgraded."),
        ("QA_SCALE_K", flag_scale_k, "HEURISTIC_RULE", "|Scale_Correction_k - 1| > 0.0015 (likely out-of-zone projection); apply caution."),
        ("QA_CENSORED", flag_censored, "HEURISTIC_RULE", "Geometry hit 50x width censor cap; excluded from neck/Hickin POIs."),
    )
    for flag_name, mask, ev_lvl, caveat in qa_emit_specs:
        for i in np.flatnonzero(mask):
            poi_rows.append(
                _make_poi_row(
                    poi_class="QA_ANOMALY",
                    poi_category=flag_name,
                    evidence_level=ev_lvl,
                    station_km=stations_km[i],
                    reach_id=str(reach_ids[i]),
                    transect_id=int(tids[i]),
                    lat=lat[i],
                    lon=lon[i],
                    x_native=x_nat[i],
                    y_native=y_nat[i],
                    metric_name=flag_name,
                    metric_value=1.0,
                    unit="flag",
                    n_epochs=(min(n_epochs_l[i], n_epochs_r[i]) if (n_epochs_l[i] >= 0 and n_epochs_r[i] >= 0) else None),
                    data_quality_flag=qa_flag_strings[i],
                    confidence_caveat=caveat + maup_note,
                )
            )

    # ------------------------------------------------------------------
    # Prepare consecutive-interval deltas + QA_SYSTEMIC_SHIFT screen
    # ------------------------------------------------------------------
    systemic_intervals: List[str] = []
    interval_deltas: Dict[Tuple[str, str, str], pd.DataFrame] = {}
    if idf is not None and not idf.empty:
        all_dates = sorted(idf["date_iso"].unique().tolist())
        # Build consecutive interval deltas per (side, d1, d2) on QA-clean transects
        clean_tids = {int(tids[i]) for i in range(n) if not qa_exclude[i]}
        idf_clean = idf[idf["tid"].isin(clean_tids)].copy()
        for side_v in ("L", "R"):
            sub_s = idf_clean[idf_clean["side"] == side_v]
            if sub_s.empty:
                continue
            piv_d = sub_s.pivot_table(index="tid", columns="date_iso", values="dist_m", aggfunc="first")
            piv_u = sub_s.pivot_table(index="tid", columns="date_iso", values="uncy_m", aggfunc="first")
            side_dates = sorted(piv_d.columns.tolist())
            for k in range(len(side_dates) - 1):
                d1, d2 = side_dates[k], side_dates[k + 1]
                s1, s2 = piv_d[d1], piv_d[d2]
                u1, u2 = piv_u[d1], piv_u[d2]
                both = s1.notna() & s2.notna()
                if int(both.sum()) < 3:
                    continue
                delta = (s2[both] - s1[both]).to_numpy(dtype=np.float64)
                sigma_pair_i = np.hypot(
                    u1[both].fillna(default_uncy_m).to_numpy(dtype=np.float64),
                    u2[both].fillna(default_uncy_m).to_numpy(dtype=np.float64),
                )
                lod_i = float(lod_multiplier) * sigma_pair_i
                med_shift = float(np.median(delta))
                med_sigma_pair = float(np.median(sigma_pair_i))
                med_lod = float(np.median(lod_i))
                period_tag = f"{d1}_{d2}"
                if abs(med_shift) > med_lod:
                    key_tag = f"{side_v}:{period_tag}"
                    systemic_intervals.append(key_tag)
                    poi_rows.append(
                        _make_poi_row(
                            poi_class="QA_ANOMALY",
                            poi_category="QA_SYSTEMIC_SHIFT",
                            evidence_level="ROBUST_SCREEN",
                            station_km=float(np.nanmedian(stations_km)) if np.any(np.isfinite(stations_km)) else float("nan"),
                            reach_id=clean_prefix or "ALL",
                            bank_side="Left" if side_v == "L" else "Right",
                            metric_name="Median_Interval_Shift",
                            metric_value=round(med_shift, 3),
                            unit="m",
                            effect_vs_lod=(med_shift / med_lod) if med_lod > 1e-9 else float("nan"),
                            epoch_or_period=period_tag,
                            data_quality_flag="QA_SYSTEMIC_SHIFT",
                            confidence_caveat=(
                                f"Reach-wide median shift ({med_shift:+.2f} m) exceeds median LoD "
                                f"({med_lod:.2f} m = {lod_multiplier:.2f} * sigma_pair {med_sigma_pair:.2f} m); "
                                "likely stage/registration offset (Lea & Legleiter, 2016). "
                                "Single-interval jump POIs suppressed for this interval."
                            ),
                        )
                    )
                else:
                    interval_deltas[(side_v, d1, d2)] = pd.DataFrame(
                        {
                            "tid": s1[both].index.to_numpy(dtype=int),
                            "delta_m": delta,
                            "sigma_pair_m": sigma_pair_i,
                            "lod_m": lod_i,
                            "period_tag": period_tag,
                        }
                    )

    qa_summary_rows = [
        {"QA_Flag": "QA_CROSS_BANK", "Count_N": int(flag_cross_bank.sum()), "Percent_of_Transects": round(100.0 * flag_cross_bank.mean(), 2), "Policy": "Excluded from geomorphic POIs"},
        {"QA_Flag": "QA_LOW_N", "Count_N": int(flag_low_n.sum()), "Percent_of_Transects": round(100.0 * flag_low_n.mean(), 2), "Policy": "Excluded from trend tests"},
        {"QA_Flag": "QA_OBLIQUE", "Count_N": int(flag_oblique.sum()), "Percent_of_Transects": round(100.0 * flag_oblique.mean(), 2), "Policy": "Width metrics excluded; confidence downgraded"},
        {"QA_Flag": "QA_SCALE_K", "Count_N": int(flag_scale_k.sum()), "Percent_of_Transects": round(100.0 * flag_scale_k.mean(), 2), "Policy": "Kept with projection caveat"},
        {"QA_Flag": "QA_CENSORED", "Count_N": int(flag_censored.sum()), "Percent_of_Transects": round(100.0 * flag_censored.mean(), 2), "Policy": "Excluded from neck/Hickin POIs"},
        {"QA_Flag": "QA_SYSTEMIC_SHIFT", "Count_N": int(len(systemic_intervals)), "Percent_of_Transects": np.nan, "Policy": "Intervals suppressed from jump POIs"},
    ]
    qa_summary_df = pd.DataFrame(qa_summary_rows)

    # ------------------------------------------------------------------
    # DETECTOR A: Per-transect, per-bank Mann-Kendall + Sen slope + BH-FDR
    # ------------------------------------------------------------------
    beta_l = np.full(n, np.nan, dtype=np.float64)
    beta_r = np.full(n, np.nan, dtype=np.float64)
    mk_candidates: List[Dict[str, Any]] = []
    if idf is not None and not idf.empty:
        clean_tids = {int(tids[i]) for i in range(n) if not qa_exclude[i]}
        idf_clean = idf[idf["tid"].isin(clean_tids)]
        for (tid_v, side_v), grp in idf_clean.groupby(["tid", "side"], sort=False):
            if len(grp) < _MIN_MK_EPOCHS:
                continue
            ri = tid_to_row.get(int(tid_v))
            if ri is None or qa_exclude[ri]:
                continue
            t_arr = grp["year_float"].to_numpy(dtype=np.float64)
            y_arr = grp["dist_m"].to_numpy(dtype=np.float64)
            u_arr = grp["uncy_m"].to_numpy(dtype=np.float64)
            order = np.argsort(t_arr, kind="mergesort")
            t_arr, y_arr, u_arr = t_arr[order], y_arr[order], u_arr[order]
            t_span = float(t_arr[-1] - t_arr[0])
            if t_span <= 1e-6:
                continue
            _, z_mk, p_mk, slope_sen, hr_used = _mann_kendall_test(t_arr, y_arr, use_hamed_rao=True)
            if not math.isfinite(slope_sen):
                continue
            if side_v == "L":
                beta_l[ri] = slope_sen
            else:
                beta_r[ri] = slope_sen
            lod_total = math.hypot(float(u_arr[0]), float(u_arr[-1]))
            eff_vs_lod = (abs(slope_sen) * t_span) / lod_total if lod_total > 1e-9 else float("nan")
            mk_candidates.append({
                "ri": ri,
                "tid": int(tid_v),
                "side": side_v,
                "slope": slope_sen,
                "z_mk": z_mk,
                "p_raw": p_mk,
                "n_ep": len(t_arr),
                "t_span": t_span,
                "lod_total": lod_total,
                "eff_vs_lod": eff_vs_lod,
                "hr_used": hr_used,
                "period": f"{int(round(t_arr[0]))}-{int(round(t_arr[-1]))}",
            })

    if mk_candidates:
        raw_ps = np.array([c["p_raw"] for c in mk_candidates], dtype=np.float64)
        fdr_ps = _benjamini_hochberg(raw_ps)
        for c, pf in zip(mk_candidates, fdr_ps.tolist()):
            if math.isfinite(pf) and pf < fdr_q and math.isfinite(c["eff_vs_lod"]) and c["eff_vs_lod"] > lod_multiplier:
                ri = c["ri"]
                direction = "Retreat/Erosion" if c["slope"] < 0.0 else "Advance/Accretion"
                hr_note = (
                    "Hamed-Rao autocorrelation-adjusted MK variance."
                    if c["hr_used"]
                    else "Plain MK (n<10; unadjusted for autocorrelation)."
                )
                poi_rows.append(
                    _make_poi_row(
                        poi_class="GEOMORPHIC_POI",
                        poi_category=f"Significant Bank Trend ({direction})",
                        evidence_level="TESTED_FDR",
                        station_km=stations_km[ri],
                        reach_id=str(reach_ids[ri]),
                        transect_id=c["tid"],
                        bank_side="Left" if c["side"] == "L" else "Right",
                        lat=lat[ri],
                        lon=lon[ri],
                        x_native=x_nat[ri],
                        y_native=y_nat[ri],
                        metric_name="Sen_Slope",
                        metric_value=round(c["slope"], 4),
                        unit="m/yr",
                        effect_vs_lod=c["eff_vs_lod"],
                        robust_z=c["z_mk"],
                        p_raw=c["p_raw"],
                        p_fdr=pf,
                        n_epochs=c["n_ep"],
                        epoch_or_period=c["period"],
                        data_quality_flag=qa_flag_strings[ri],
                        confidence_caveat=f"{hr_note} LoD gated at {lod_multiplier:.2f}x.{maup_note}",
                    )
                )

    # ------------------------------------------------------------------
    # DETECTOR B: Along-river Getis-Ord Gi* (exact conditional perm + BH-FDR)
    # ------------------------------------------------------------------
    mobility_rate = np.full(n, np.nan, dtype=np.float64)
    has_beta = np.isfinite(beta_l) | np.isfinite(beta_r)
    if np.any(has_beta):
        sub_b = np.vstack([np.abs(beta_l[has_beta]), np.abs(beta_r[has_beta])])
        mobility_rate[has_beta] = np.nanmean(sub_b, axis=0)
    else:
        for pair in (("EPR_L_m_yr", "EPR_R_m_yr"), ("LRR_L_m_yr", "LRR_R_m_yr")):
            if pair[0] in cols and pair[1] in cols:
                a = np.abs(pd.to_numeric(df[pair[0]], errors="coerce").to_numpy(dtype=np.float64))
                b = np.abs(pd.to_numeric(df[pair[1]], errors="coerce").to_numpy(dtype=np.float64))
                ok = np.isfinite(a) | np.isfinite(b)
                if np.any(ok):
                    mobility_rate[ok] = np.nanmean(np.vstack([a[ok], b[ok]]), axis=0)
                    break
        if not np.any(np.isfinite(mobility_rate)) and "Vel_C_m_yr" in cols:
            mobility_rate = np.abs(pd.to_numeric(df["Vel_C_m_yr"], errors="coerce").to_numpy(dtype=np.float64))

    # Width-normalize |beta| / W_local when width exists (and exclude oblique width distortion)
    gi_input = np.copy(mobility_rate)
    gi_unit = "1/yr"
    gi_metric_name = "Width_Normalized_Mobility"
    valid_w = np.isfinite(w_local) & (w_local > 1e-3) & (~flag_oblique)
    if np.any(valid_w & np.isfinite(mobility_rate)):
        gi_input = np.where(valid_w, mobility_rate / w_local, np.nan)
    else:
        gi_unit = "m/yr"
        gi_metric_name = "Absolute_Migration_Rate"

    clean_gi_idx = np.flatnonzero((~qa_exclude) & np.isfinite(gi_input) & np.isfinite(stations_m))
    segments_geoms: List[LineString] = []
    segments_recs: List[Dict[str, Any]] = []
    gi_bw_used_m = float("nan")
    if len(clean_gi_idx) >= 5:
        s_clean = stations_m[clean_gi_idx]
        x_clean = gi_input[clean_gi_idx]
        s_sorted = np.sort(s_clean)
        s_diffs = np.diff(s_sorted)
        pos_diffs = s_diffs[s_diffs > 1e-6]
        med_sp = float(np.median(pos_diffs)) if len(pos_diffs) > 0 else 100.0
        span_m = float(s_sorted[-1] - s_sorted[0])
        if gi_bandwidth_m is not None and float(gi_bandwidth_m) > 0.0:
            gi_bw_used_m = float(gi_bandwidth_m)
        else:
            gi_bw_used_m = max(3.0 * med_sp, min(10000.0, 0.1 * max(span_m, med_sp * 5.0)))

        gi_z_c, gi_p_raw, gi_p_fdr, gi_seg = _getis_ord_gi_star_permuted(
            s_clean,
            x_clean,
            gi_bw_used_m,
            n_permutations=n_permutations,
            seed=seed,
        )
        bw_km = gi_bw_used_m / 1000.0

        # Emit significant stations and build merged hot/cold LineString segments
        hot_cold_flag = np.zeros(len(clean_gi_idx), dtype=np.int8)  # +1 hot, -1 cold
        for k_pos, ri in enumerate(clean_gi_idx):
            pf = gi_p_fdr[k_pos]
            gz = gi_z_c[k_pos]
            if not (math.isfinite(pf) and math.isfinite(gz) and pf < fdr_q):
                continue
            if gz > 0.0:
                hot_cold_flag[k_pos] = 1
                cat = "Spatial Migration Hotspot (Gi*)"
                cav = (
                    "Gi* hotspot is relative to the river's own mean mobility (not absolute hazard). "
                    f"Exact conditional permutation (B={n_permutations}, seed={seed}), BH-FDR q={fdr_q}.{maup_note}"
                )
            else:
                hot_cold_flag[k_pos] = -1
                cat = "Persistent Low-Mobility Node Candidate (Gi* Cold Spot)"
                cav = (
                    "Statistical low-mobility cluster only; imagery alone cannot prove bedrock, vegetation, "
                    f"or engineered bank protection (cause NOT_DETERMINABLE). B={n_permutations}, BH-FDR q={fdr_q}.{maup_note}"
                )
            poi_rows.append(
                _make_poi_row(
                    poi_class="GEOMORPHIC_POI",
                    poi_category=cat,
                    evidence_level="TESTED_FDR",
                    station_km=stations_km[ri],
                    reach_id=str(reach_ids[ri]),
                    transect_id=int(tids[ri]),
                    lat=lat[ri],
                    lon=lon[ri],
                    x_native=x_nat[ri],
                    y_native=y_nat[ri],
                    metric_name=gi_metric_name,
                    metric_value=round(float(x_clean[k_pos]), 6),
                    unit=gi_unit,
                    gi_star_z=float(gz),
                    gi_bandwidth_km=bw_km,
                    p_raw=float(gi_p_raw[k_pos]),
                    p_fdr=float(pf),
                    data_quality_flag=qa_flag_strings[ri],
                    confidence_caveat=cav,
                )
            )

        # Merge adjacent flagged stations of the same sign within each contiguous segment
        ord_clean = np.argsort(s_clean, kind="mergesort")
        run_idxs: List[int] = []
        run_sign = 0
        run_seg = -999

        def _flush_run(r_idxs: List[int], r_sign: int) -> None:
            if len(r_idxs) < 2 or r_sign == 0:
                return
            pts = []
            for kp in r_idxs:
                ri = clean_gi_idx[kp]
                if math.isfinite(lon[ri]) and math.isfinite(lat[ri]):
                    pts.append((float(lon[ri]), float(lat[ri])))
            if len(pts) < 2:
                return
            r_rows = clean_gi_idx[r_idxs]
            peak_kp = r_idxs[int(np.argmax(np.abs(gi_z_c[r_idxs])))]
            segments_geoms.append(LineString(pts))
            segments_recs.append({
                "POI_Class": "GEOMORPHIC_POI",
                "POI_Category": "Spatial Migration Hotspot (Gi*)" if r_sign > 0 else "Persistent Low-Mobility Node Candidate (Gi* Cold Spot)",
                "Evidence_Level": "TESTED_FDR",
                "Station_km": round(float(stations_km[r_rows[0]]), 3),
                "Station_End_km": round(float(stations_km[r_rows[-1]]), 3),
                "N_Transects": int(len(r_idxs)),
                "Peak_Gi_Star_Z": round(float(gi_z_c[peak_kp]), 3),
                "Min_p_FDR": float(np.nanmin(gi_p_fdr[r_idxs])),
                "Gi_Bandwidth_km": round(bw_km, 3),
            })

        for kp in ord_clean:
            sgn = int(hot_cold_flag[kp])
            sg = int(gi_seg[kp])
            if sgn != 0 and sgn == run_sign and sg == run_seg:
                run_idxs.append(int(kp))
            else:
                _flush_run(run_idxs, run_sign)
                run_idxs = [int(kp)] if sgn != 0 else []
                run_sign = sgn
                run_seg = sg
        _flush_run(run_idxs, run_sign)

    # ------------------------------------------------------------------
    # DETECTOR C: Spatial-window MAD modified Z-score (ROBUST_SCREEN)
    # ------------------------------------------------------------------
    if interval_deltas:
        jump_bw_m = gi_bw_used_m if (math.isfinite(gi_bw_used_m) and gi_bw_used_m > 0) else 5000.0
        for (side_v, d1, d2), ddf in interval_deltas.items():
            # Map back to transect row indices and stations
            r_idxs = np.array([tid_to_row[int(t)] for t in ddf["tid"].to_numpy()], dtype=int)
            s_vals = stations_m[r_idxs]
            deltas = ddf["delta_m"].to_numpy(dtype=np.float64)
            lods = ddf["lod_m"].to_numpy(dtype=np.float64)
            period_tag = f"{d1}_{d2}"

            ord_j = np.argsort(s_vals, kind="mergesort")
            s_o, d_o, l_o, r_o = s_vals[ord_j], deltas[ord_j], lods[ord_j], r_idxs[ord_j]
            m_j = len(s_o)
            min_win = 30 if m_j >= 30 else max(10, m_j // 2)
            for j in range(m_j):
                lo = int(np.searchsorted(s_o, s_o[j] - jump_bw_m, side="left"))
                hi = int(np.searchsorted(s_o, s_o[j] + jump_bw_m, side="right"))
                win_d = d_o[lo:hi]
                if len(win_d) < min_win:
                    # Fallback to whole interval if edge window too small and river is short
                    win_d = d_o if m_j >= 10 else win_d
                if len(win_d) < 5:
                    continue
                med_w = float(np.median(win_d))
                mad_w = float(np.median(np.abs(win_d - med_w)))
                if mad_w <= 1e-9:
                    continue
                mad_scale = mad_w / 0.6745
                mod_z = 0.6745 * (d_o[j] - med_w) / mad_w
                thresh = max(_JUMP_LOD_MULTIPLIER * l_o[j], _MODIFIED_Z_THRESHOLD * mad_scale)
                if abs(d_o[j]) > thresh and abs(mod_z) > _MODIFIED_Z_THRESHOLD:
                    ri = int(r_o[j])
                    poi_rows.append(
                        _make_poi_row(
                            poi_class="GEOMORPHIC_POI",
                            poi_category="Abrupt Single-Interval Bank Jump",
                            evidence_level="ROBUST_SCREEN",
                            station_km=stations_km[ri],
                            reach_id=str(reach_ids[ri]),
                            transect_id=int(tids[ri]),
                            bank_side="Left" if side_v == "L" else "Right",
                            lat=lat[ri],
                            lon=lon[ri],
                            x_native=x_nat[ri],
                            y_native=y_nat[ri],
                            metric_name="Interval_Bank_Shift",
                            metric_value=round(float(d_o[j]), 3),
                            unit="m",
                            effect_vs_lod=(abs(d_o[j]) / l_o[j]) if l_o[j] > 1e-9 else float("nan"),
                            robust_z=float(mod_z),
                            p_raw=float("nan"),
                            p_fdr=float("nan"),
                            n_epochs=2,
                            epoch_or_period=period_tag,
                            data_quality_flag=qa_flag_strings[ri],
                            confidence_caveat=(
                                f"Iglewicz-Hoaglin robust spatial screen (|d| > {_JUMP_LOD_MULTIPLIER:.1f}x LoD "
                                f"[{lod_multiplier:.2f} * sigma_pair] and |Z_mod| > {_MODIFIED_Z_THRESHOLD:.1f}; "
                                "no p-value claimed); requires visual check against local stage/registration "
                                f"or bar collapse.{maup_note}"
                            ),
                        )
                    )

    # ------------------------------------------------------------------
    # DETECTOR D: Reach-scale Pettitt change-point test (planform_budget)
    # ------------------------------------------------------------------
    ep_df, bg_df = _extract_planform_tables(planform_budget)
    pettitt_candidates: List[Dict[str, Any]] = []

    def _run_pettitt_table(
        tbl: pd.DataFrame,
        metric_specs: Sequence[Tuple[Tuple[str, ...], str]],
        time_col: str,
        *,
        dedupe_shortest_dt: bool = False,
    ) -> None:
        if tbl is None or tbl.empty or time_col not in tbl.columns:
            return
        r_col = "Reach_ID" if "Reach_ID" in tbl.columns else None
        groups = tbl.groupby(r_col, sort=True) if r_col else [("ALL", tbl)]
        for r_id, g in groups:
            if dedupe_shortest_dt and "dt_years" in g.columns:
                g_sorted = (
                    g.assign(_dt_num=pd.to_numeric(g["dt_years"], errors="coerce"))
                    .sort_values([time_col, "_dt_num"], kind="mergesort")
                    .drop_duplicates(subset=[time_col], keep="first")
                    .drop(columns=["_dt_num"])
                )
            else:
                g_sorted = g.sort_values(time_col)
            t_labels = g_sorted[time_col].astype(str).tolist()
            for col_candidates, unit_lbl in metric_specs:
                col_name = next((c for c in col_candidates if c in g_sorted.columns), None)
                if col_name is None:
                    continue
                vals = pd.to_numeric(g_sorted[col_name], errors="coerce").to_numpy(dtype=np.float64)
                fin = np.isfinite(vals)
                if int(np.sum(fin)) < _MIN_PETTITT_EPOCHS:
                    continue
                fv = vals[fin]
                ft = [t_labels[i] for i in np.flatnonzero(fin)]
                idx_cp, k_stat, p_app = _pettitt_test(fv)
                if idx_cp < 0:
                    continue
                before_med = float(np.median(fv[: idx_cp + 1]))
                after_med = float(np.median(fv[idx_cp + 1 :]))
                pettitt_candidates.append({
                    "reach_id": str(r_id),
                    "metric": col_name,
                    "unit": unit_lbl,
                    "change_epoch": ft[idx_cp + 1] if (idx_cp + 1) < len(ft) else ft[idx_cp],
                    "delta_med": after_med - before_med,
                    "k_stat": k_stat,
                    "p_raw": p_app,
                    "n_ep": len(fv),
                })

    if ep_df is not None:
        _run_pettitt_table(
            ep_df,
            (
                (("Mean_Effective_Width_m", "Effective_Width_m"), "m"),
                (("Mean_Bank_to_Bank_Width_m",), "m"),
                (("Braiding_Intensity_Index", "Braiding_Intensity"), "dimensionless"),
                (("Island_Area_Fraction",), "fraction"),
                (("Wetted_Water_Area_km2", "Wetted_Area_km2"), "km2"),
            ),
            "Date" if "Date" in ep_df.columns else "Year",
        )
    if bg_df is not None:
        _run_pettitt_table(
            bg_df,
            (
                (("Mean_Lateral_Mobility_m_yr",), "m/yr"),
                (("Channel_Turnover_Rate_per_yr",), "1/yr"),
                (("Net_Area_Change_km2",), "km2"),
            ),
            "Start_Date" if "Start_Date" in bg_df.columns else "Period",
            dedupe_shortest_dt=True,
        )

    if pettitt_candidates:
        raw_pp = np.array([c["p_raw"] for c in pettitt_candidates], dtype=np.float64)
        fdr_pp = _benjamini_hochberg(raw_pp)
        for c, pf in zip(pettitt_candidates, fdr_pp.tolist()):
            if math.isfinite(pf) and pf < fdr_q:
                poi_rows.append(
                    _make_poi_row(
                        poi_class="GEOMORPHIC_POI",
                        poi_category="Reach-Scale Structural Break (Pettitt)",
                        evidence_level="TESTED_FDR",
                        reach_id=c["reach_id"],
                        metric_name=f"{c['metric']}_Median_Shift",
                        metric_value=round(c["delta_med"], 4),
                        unit=c["unit"],
                        p_raw=c["p_raw"],
                        p_fdr=pf,
                        n_epochs=c["n_ep"],
                        epoch_or_period=str(c["change_epoch"]),
                        data_quality_flag="OK",
                        confidence_caveat=(
                            "Approximate Pettitt (1979) p-value assuming temporal independence; "
                            "autocorrelation may inflate false positives. Wetted metrics are stage-dependent."
                        ),
                    )
                )

    # ------------------------------------------------------------------
    # DETECTOR E: Heuristic meander neck-constriction candidates
    # ------------------------------------------------------------------
    if "Neck_Width_Ratio" in cols:
        neck_high, neck_crit = _get_neck_thresholds()
        nwr_arr = pd.to_numeric(df["Neck_Width_Ratio"], errors="coerce").to_numpy(dtype=np.float64)
        if "Reach_Planform_Hint" in cols:
            rph = df["Reach_Planform_Hint"].fillna("").astype(str)
            is_unconfined_meander = (
                rph.str.contains("Meandering", case=False, na=False)
                & (~rph.str.contains("Confined", case=False, na=False))
            ).to_numpy()
        else:
            is_unconfined_meander = np.zeros(n, dtype=bool)
        neck_cand_mask = (
            is_unconfined_meander
            & (~qa_exclude)
            & (~flag_censored)
            & np.isfinite(nwr_arr)
            & (nwr_arr > 0.0)
            & (nwr_arr < neck_high)
        )
        for i in np.flatnonzero(neck_cand_mask):
            tier = "Critical" if nwr_arr[i] < neck_crit else "Elevated"
            poi_rows.append(
                _make_poi_row(
                    poi_class="GEOMORPHIC_POI",
                    poi_category=f"Meander Neck-Constriction Candidate ({tier})",
                    evidence_level="HEURISTIC_RULE",
                    station_km=stations_km[i],
                    reach_id=str(reach_ids[i]),
                    transect_id=int(tids[i]),
                    lat=lat[i],
                    lon=lon[i],
                    x_native=x_nat[i],
                    y_native=y_nat[i],
                    metric_name="Neck_Width_Ratio",
                    metric_value=round(float(nwr_arr[i]), 3),
                    unit="dimensionless",
                    data_quality_flag=qa_flag_strings[i],
                    confidence_caveat=(
                        f"Heuristic threshold (D_neck/W < {neck_high:.1f}; unvalidated, NOT a cutoff probability). "
                        f"Gated to unconfined Meandering reaches; confirm visually.{maup_note}"
                    ),
                )
            )

    # ------------------------------------------------------------------
    # DETECTOR F: Model diagnostic — MODEL_FORECAST_OUTSIDE_PI
    # ------------------------------------------------------------------
    if forecast_result is not None:
        if isinstance(forecast_result, dict):
            y_true_r = forecast_result.get("holdout_y_true") or []
            y_pred_r = forecast_result.get("holdout_y_pred") or []
            tids_r = forecast_result.get("holdout_tids") or []
            pi95_r = forecast_result.get("holdout_pi95_hw")
            h_df = pd.DataFrame(forecast_result.get("horizon_summary_df") or [])
        else:
            y_true_r = getattr(forecast_result, "holdout_y_true", None) or []
            y_pred_r = getattr(forecast_result, "holdout_y_pred", None) or []
            tids_r = getattr(forecast_result, "holdout_tids", None) or []
            pi95_r = getattr(forecast_result, "holdout_pi95_hw", None)
            h_df = getattr(forecast_result, "horizon_summary_df", pd.DataFrame())

        yt = np.asarray(y_true_r, dtype=np.float64)
        yp = np.asarray(y_pred_r, dtype=np.float64)
        th = np.asarray(tids_r, dtype=np.float64)
        if len(yt) > 0 and len(yt) == len(yp) == len(th):
            pi_arr: Optional[np.ndarray] = None
            if pi95_r is not None:
                if np.ndim(pi95_r) == 0:
                    pv = float(pi95_r)
                    if math.isfinite(pv) and pv > 0.0:
                        pi_arr = np.full(len(yt), pv, dtype=np.float64)
                else:
                    cand = np.asarray(pi95_r, dtype=np.float64)
                    if len(cand) == len(yt):
                        pi_arr = cand
            if pi_arr is None and isinstance(h_df, pd.DataFrame) and not h_df.empty and "Buf_95_m" in h_df.columns:
                b95 = pd.to_numeric(h_df["Buf_95_m"], errors="coerce").dropna().to_numpy(dtype=np.float64)
                b95 = b95[np.isfinite(b95) & (b95 > 0.0)]
                if len(b95) > 0:
                    pi_arr = np.full(len(yt), float(b95[0]), dtype=np.float64)
            if pi_arr is not None:
                fin = np.isfinite(yt) & np.isfinite(yp) & np.isfinite(th) & np.isfinite(pi_arr) & (pi_arr > 0.0)
                n_eval = int(np.sum(fin))
                errs = np.abs(yp - yt)
                exc = fin & (errs > pi_arr)
                n_exc = int(np.sum(exc))
                emp_cov = (1.0 - n_exc / float(n_eval)) if n_eval > 0 else float("nan")
                for idx_h in np.flatnonzero(exc):
                    tid_i = int(round(th[idx_h]))
                    ri = tid_to_row.get(tid_i)
                    poi_rows.append(
                        _make_poi_row(
                            poi_class="MODEL_DIAGNOSTIC",
                            poi_category="MODEL_FORECAST_OUTSIDE_PI",
                            evidence_level="ROBUST_SCREEN",
                            station_km=stations_km[ri] if ri is not None else float("nan"),
                            reach_id=str(reach_ids[ri]) if ri is not None else "",
                            transect_id=tid_i,
                            lat=lat[ri] if ri is not None else float("nan"),
                            lon=lon[ri] if ri is not None else float("nan"),
                            x_native=x_nat[ri] if ri is not None else float("nan"),
                            y_native=y_nat[ri] if ri is not None else float("nan"),
                            metric_name="Holdout_Abs_Error_vs_PI95",
                            metric_value=round(float(errs[idx_h]), 2),
                            unit="m",
                            effect_vs_lod=float(errs[idx_h] / pi_arr[idx_h]),
                            data_quality_flag=qa_flag_strings[ri] if ri is not None else "OK",
                            confidence_caveat=(
                                f"Holdout error exceeded PI95 half-width ({pi_arr[idx_h]:.1f} m). "
                                f"Empirical coverage {emp_cov * 100.0:.1f}% ({n_eval - n_exc}/{n_eval}); "
                                "spatially dependent residuals make nominal coverage checks screening-only."
                            ),
                        )
                    )

    # ------------------------------------------------------------------
    # Assemble, rank within class (NO composite risk score!), and persist
    # ------------------------------------------------------------------
    if poi_rows:
        pois_df = pd.DataFrame(poi_rows, columns=list(POI_COLUMNS))
        class_order = {"QA_ANOMALY": 0, "GEOMORPHIC_POI": 1, "MODEL_DIAGNOSTIC": 2}
        pois_df["_cls_ord"] = pois_df["POI_Class"].map(class_order).fillna(9)
        pois_df["_neg_eff"] = -pd.to_numeric(pois_df["Effect_vs_LoD"], errors="coerce").abs()
        pois_df = pois_df.sort_values(
            by=["_cls_ord", "p_FDR", "_neg_eff", "Station_km"],
            ascending=[True, True, True, True],
            na_position="last",
            kind="mergesort",
        ).drop(columns=["_cls_ord", "_neg_eff"]).reset_index(drop=True)
        id_prefix = f"{clean_prefix}_POI_" if clean_prefix else "POI_"
        pois_df["POI_ID"] = [f"{id_prefix}{i + 1:05d}" for i in range(len(pois_df))]
    else:
        pois_df = _empty_pois_df()

    # Build EPSG:4326 point VectorLayer for geocoded POIs
    pt_geoms: List[Point] = []
    pt_recs: List[Dict[str, Any]] = []
    for rec in pois_df.to_dict(orient="records"):
        la, lo = rec.get("Lat"), rec.get("Lon")
        if la is not None and lo is not None and math.isfinite(float(la)) and math.isfinite(float(lo)):
            pt_geoms.append(Point(float(lo), float(la)))
            pt_recs.append(rec)

    wgs84 = pyproj.CRS.from_epsg(4326)
    points_vl = VectorLayer(
        geometries=pt_geoms,
        records=pt_recs,
        crs=wgs84,
        layer_name="Hotspots_And_Anomalies",
        geom_type="Point",
    )
    segments_vl: Optional[VectorLayer] = None
    if segments_geoms:
        segments_vl = VectorLayer(
            geometries=segments_geoms,
            records=segments_recs,
            crs=wgs84,
            layer_name="Hotspots_And_Anomalies_Segments",
            geom_type="LineString",
        )

    summary_csv_path: Optional[str] = None
    qa_csv_path: Optional[str] = None
    if out_csv_dir:
        os.makedirs(out_csv_dir, exist_ok=True)
        summary_csv_path = os.path.join(out_csv_dir, "Summary_Stats_POIs_And_Anomalies.csv")
        qa_csv_path = os.path.join(out_csv_dir, "QA_Flag_Summary.csv")
        pois_df.to_csv(summary_csv_path, index=False)
        qa_summary_df.to_csv(qa_csv_path, index=False)

    gpkg_written: Optional[str] = None
    if out_gpkg:
        container, parsed_lyr, _ = split_vector_target(out_gpkg)
        lyr_name = parsed_lyr or "Hotspots_And_Anomalies"
        gpkg_written = write_vector(container, points_vl, layer=lyr_name)
        if segments_vl is not None:
            write_vector(container, segments_vl, layer="Hotspots_And_Anomalies_Segments")
        write_table(pois_df, container, layer="Summary_Stats_POIs_And_Anomalies")
        write_table(qa_summary_df, container, layer="QA_Flag_Summary")

    geojson_written: Optional[str] = None
    if out_geojson:
        os.makedirs(os.path.dirname(os.path.abspath(out_geojson)), exist_ok=True)
        features = []
        for g_pt, rec in zip(pt_geoms, pt_recs):
            clean_props = {}
            for k in POI_COLUMNS:
                v = rec.get(k)
                if isinstance(v, (np.bool_,)):
                    clean_props[k] = bool(v)
                elif isinstance(v, (np.integer,)):
                    clean_props[k] = int(v)
                elif isinstance(v, (float, np.floating)):
                    fv = float(v)
                    clean_props[k] = fv if math.isfinite(fv) else None
                else:
                    clean_props[k] = v
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float(g_pt.x), float(g_pt.y)]},
                "properties": clean_props,
            })
        fc = {
            "type": "FeatureCollection",
            "name": "Hotspots_And_Anomalies",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
            "features": features,
        }
        with open(out_geojson, "w", encoding="utf-8") as f:
            json.dump(fc, f, indent=2)
        geojson_written = os.path.abspath(out_geojson)

    meta: Dict[str, Any] = {
        "n_transects": int(n),
        "n_qa_excluded": int(qa_exclude.sum()),
        "n_pois_total": int(len(pois_df)),
        "n_qa_anomalies": int((pois_df["POI_Class"] == "QA_ANOMALY").sum()) if not pois_df.empty else 0,
        "n_geomorphic_pois": int((pois_df["POI_Class"] == "GEOMORPHIC_POI").sum()) if not pois_df.empty else 0,
        "n_model_diagnostics": int((pois_df["POI_Class"] == "MODEL_DIAGNOSTIC").sum()) if not pois_df.empty else 0,
        "gi_bandwidth_m": float(gi_bw_used_m) if math.isfinite(gi_bw_used_m) else None,
        "lod_multiplier": float(lod_multiplier),
        "fdr_q": float(fdr_q),
        "n_permutations": int(n_permutations),
        "seed": int(seed),
        "reach_auto_blocked": bool(reach_auto_blocked),
        "systemic_shift_intervals": list(systemic_intervals),
    }

    return AnomalyPOIResult(
        pois_df=pois_df,
        qa_summary_df=qa_summary_df,
        points_vl=points_vl,
        segments_vl=segments_vl,
        out_gpkg=gpkg_written,
        out_geojson=geojson_written,
        out_csv_dir=out_csv_dir,
        summary_csv_path=summary_csv_path,
        qa_csv_path=qa_csv_path,
        systemic_shift_intervals=systemic_intervals,
        metadata=meta,
    )
