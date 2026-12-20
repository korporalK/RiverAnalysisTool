# -*- coding: utf-8 -*-
"""
river_analysis.reporting
========================

Tool 3.2: Pure-Python (ZERO ArcPy) Summary Statistics & Visual Insights Engine.
Dynamically discovers all `NBM_*`, `Width_*`, `Stability_Hazard_*`, `Fluvial_Regime_*`,
`Planform_Mech_*`, `Reach_Planform_Hint`, and forecast columns on ANY river and ANY
survey epochs, outputting all 5 summary tables (CSV + GPKG/GDB layers) and 8 300-DPI
publication charts without any synthetic/mocked fallbacks or global matplotlib state
mutation.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
import numpy as np
import pandas as pd
from scipy import stats
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import unary_union

from river_analysis.io import list_layers, read_vector, read_vectors, split_vector_target, write_table

logger = logging.getLogger(__name__)

DIAGNOSTICS_FILENAME = "forecast_diagnostics.json"

_PLOT_RC_PARAMS: Dict[str, Any] = {
    "font.family": "sans-serif",
    "font.size": 10,
    "axes.labelsize": 11,
    "axes.titlesize": 12,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "legend.fontsize": 9,
    "figure.titlesize": 13,
    "figure.dpi": 300,
}

# Scale-invariant dimensionless caps; physical caps (Radius_Rc_m, Neck_Dist_m) are computed
# dynamically as `50 * W_mean` from the river's own channel width!
_FIXED_DIMENSIONLESS_CAPS: Dict[str, float] = {
    "Hickin_Rc_W": 50.0,
    "Neck_Width_Ratio": 50.0,
}


def _get_pyplot() -> Any:
    """Returns matplotlib.pyplot cleanly without mutating backend on module import."""
    current = matplotlib.get_backend().lower()
    if current not in ("agg", "cairo", "pdf", "ps", "svg"):
        try:
            matplotlib.use("Agg", force=False)
        except Exception:
            pass
    import matplotlib.pyplot as plt

    return plt


def _get_hickin_peak_band() -> Tuple[float, float]:
    """Single source of truth for the Hickin-Nanson meandering peak band."""
    try:
        from river_analysis.dynamics import HICKIN_PEAK_MIN, HICKIN_PEAK_MAX

        return float(HICKIN_PEAK_MIN), float(HICKIN_PEAK_MAX)
    except Exception:
        try:
            from river_analysis.dynamics import DEFAULT_DYNAMICS_CONFIG

            return (
                float(DEFAULT_DYNAMICS_CONFIG.get("hickin_lower", 2.0)),
                float(DEFAULT_DYNAMICS_CONFIG.get("hickin_upper", 3.2)),
            )
        except Exception:
            return 2.0, 3.2


def _adaptive_round(val: float, default_dec: int = 3) -> float:
    """Rounds normally (>=0.01) to `default_dec`, preserving >=6 dec / 4 sig figs for tiny magnitudes."""
    if not math.isfinite(val):
        return np.nan
    if val == 0.0:
        return 0.0
    av = abs(val)
    if av < 0.01:
        exp = int(math.floor(math.log10(av)))
        dec = max(6, -exp + 3)
        return float(round(val, min(dec, 12)))
    return float(round(val, default_dec))


def _safe_int_year(val: Any) -> Optional[int]:
    if val is None or (isinstance(val, float) and not math.isfinite(val)):
        return None
    try:
        fv = float(val)
        if not math.isfinite(fv):
            return None
        return int(round(fv))
    except (TypeError, ValueError):
        return None


def _estimate_mean_width_m(df: pd.DataFrame) -> Optional[float]:
    """Derives reach mean wetted width dynamically for scale-relative censor caps."""
    for candidate in ("Normal_Wetted_Width_m", "Mean_Width_m", "W_curr_m"):
        if candidate in df.columns:
            vals = pd.to_numeric(df[candidate], errors="coerce").dropna().to_numpy(dtype=np.float64)
            vals = vals[np.isfinite(vals) & (vals > 0.0)]
            if len(vals) > 0:
                return float(np.mean(vals))
    w_cols = _discover_width_columns(list(df.columns))
    if w_cols:
        vals = pd.to_numeric(df[w_cols[-1][1]], errors="coerce").dropna().to_numpy(dtype=np.float64)
        vals = vals[np.isfinite(vals) & (vals > 0.0)]
        if len(vals) > 0:
            return float(np.mean(vals))
    return None


def _build_dynamic_censor_caps(df: pd.DataFrame) -> Dict[str, float]:
    caps = dict(_FIXED_DIMENSIONLESS_CAPS)
    w_mean = _estimate_mean_width_m(df)
    if w_mean is not None and w_mean > 0.0:
        caps["Radius_Rc_m"] = 50.0 * w_mean
        caps["Neck_Dist_m"] = 50.0 * w_mean
    return caps


def _build_per_reach_censor_caps(df: pd.DataFrame) -> Optional[Tuple[np.ndarray, Dict[str, Dict[str, float]]]]:
    """
    When `Reach_ID` exists with >= 2 unique non-empty reaches, returns
    `(reach_id_str_array, {reach_id: caps_dict})` using per-reach `50 * W_mean`.
    Returns `None` otherwise for zero overhead / parity.
    """
    if "Reach_ID" not in df.columns or df.empty:
        return None
    raw = df["Reach_ID"].fillna("").astype(str).str.strip().to_numpy(dtype=object)
    uniq = sorted({v for v in raw.tolist() if v})
    if len(uniq) < 2:
        return None
    by_reach: Dict[str, Dict[str, float]] = {}
    for rv in uniq:
        sub_df = df.loc[raw == rv]
        by_reach[rv] = _build_dynamic_censor_caps(sub_df)
    return raw, by_reach


def compute_distribution_metrics(
    series: pd.Series,
    metric_field: str,
    display_label: str,
    category: str,
    unit: str,
    *,
    censor_caps: Optional[Dict[str, float]] = None,
    per_reach_caps: Optional[Tuple[np.ndarray, Dict[str, Dict[str, float]]]] = None,
) -> Dict[str, Any]:
    raw_num = pd.to_numeric(series, errors="coerce").to_numpy(dtype=np.float64)
    finite_mask = np.isfinite(raw_num)
    clean_vals = raw_num[finite_mask]
    n = len(clean_vals)
    if n == 0:
        return {
            "Metric_Field": metric_field,
            "Display_Label": display_label,
            "Category": category,
            "Unit": unit,
            "Count_N": 0,
            "Mean_Val": np.nan,
            "Std_Dev": np.nan,
            "Variance": np.nan,
            "Median_Val": np.nan,
            "IQR_Val": np.nan,
            "Min_Val": np.nan,
            "Max_Val": np.nan,
            "Range_Span": np.nan,
            "Skewness": np.nan,
            "Uncapped_Share_Pct": np.nan,
            "Mean_Abs": np.nan,
            "P90_Abs": np.nan,
            "Neg_Count_N": 0,
            "Pos_Count_N": 0,
            "Mean_Neg": np.nan,
            "Mean_Pos": np.nan,
        }
    mean_val = float(np.mean(clean_vals))
    std_val = float(np.std(clean_vals, ddof=1)) if n > 1 else np.nan
    var_val = float(np.var(clean_vals, ddof=1)) if n > 1 else np.nan
    med_val = float(np.median(clean_vals))
    q75, q25 = np.percentile(clean_vals, [75, 25])
    min_val, max_val = float(np.min(clean_vals)), float(np.max(clean_vals))
    skew_val = float(stats.skew(clean_vals)) if (n > 2 and math.isfinite(std_val) and std_val > 1e-12) else np.nan

    abs_vals = np.abs(clean_vals)
    mean_abs = float(np.mean(abs_vals))
    p90_abs = float(np.percentile(abs_vals, 90))
    neg_vals = clean_vals[clean_vals < 0.0]
    pos_vals = clean_vals[clean_vals > 0.0]

    caps_map = censor_caps if censor_caps is not None else _FIXED_DIMENSIONLESS_CAPS
    cap = caps_map.get(metric_field)
    if (
        per_reach_caps is not None
        and metric_field in ("Radius_Rc_m", "Neck_Dist_m")
        and len(per_reach_caps[0]) == len(raw_num)
    ):
        r_arr, r_caps_map = per_reach_caps
        r_finite = r_arr[finite_mask]
        fb_cap = float(cap) if cap is not None else float("inf")
        row_caps = np.array(
            [float(r_caps_map.get(str(rv), {}).get(metric_field, fb_cap)) for rv in r_finite],
            dtype=np.float64,
        )
        has_cap = np.isfinite(row_caps)
        uncapped_pct = (
            float(100.0 * np.mean(clean_vals[has_cap] < (row_caps[has_cap] - 1e-6)))
            if np.any(has_cap)
            else np.nan
        )
    else:
        uncapped_pct = float(100.0 * np.mean(clean_vals < (cap - 1e-6))) if cap is not None else np.nan

    return {
        "Metric_Field": metric_field,
        "Display_Label": display_label,
        "Category": category,
        "Unit": unit,
        "Count_N": int(n),
        "Mean_Val": _adaptive_round(mean_val, 3),
        "Std_Dev": _adaptive_round(std_val, 3) if math.isfinite(std_val) else np.nan,
        "Variance": _adaptive_round(var_val, 3) if math.isfinite(var_val) else np.nan,
        "Median_Val": _adaptive_round(med_val, 3),
        "IQR_Val": _adaptive_round(float(q75 - q25), 3),
        "Min_Val": _adaptive_round(min_val, 3),
        "Max_Val": _adaptive_round(max_val, 3),
        "Range_Span": _adaptive_round(max_val - min_val, 3),
        "Skewness": _adaptive_round(skew_val, 3) if math.isfinite(skew_val) else np.nan,
        "Uncapped_Share_Pct": round(uncapped_pct, 2) if math.isfinite(uncapped_pct) else np.nan,
        "Mean_Abs": _adaptive_round(mean_abs, 3),
        "P90_Abs": _adaptive_round(p90_abs, 3),
        "Neg_Count_N": int(len(neg_vals)),
        "Pos_Count_N": int(len(pos_vals)),
        "Mean_Neg": _adaptive_round(float(np.mean(neg_vals)), 3) if len(neg_vals) > 0 else np.nan,
        "Mean_Pos": _adaptive_round(float(np.mean(pos_vals)), 3) if len(pos_vals) > 0 else np.nan,
    }


def load_forecast_diagnostics(path_or_dir: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Loads `forecast_diagnostics.json` written by Tool 3.1 (`forecast_migration`).
    Accepts either a direct JSON file path or a directory / GPKG / GDB path whose
    parent folder contains `forecast_diagnostics.json`.
    """
    if not path_or_dir:
        return None
    p = os.fspath(path_or_dir)
    candidates: List[str] = []
    if p.lower().endswith(".json"):
        candidates.append(p)
    else:
        if os.path.isdir(p):
            candidates.append(os.path.join(p, DIAGNOSTICS_FILENAME))
            parent = os.path.dirname(os.path.abspath(p))
            candidates.append(os.path.join(parent, DIAGNOSTICS_FILENAME))
        else:
            try:
                container, _, driver = split_vector_target(p)
                base_dir = os.path.dirname(os.path.abspath(container if driver in ("GPKG", "OpenFileGDB") else p))
                candidates.append(os.path.join(base_dir, DIAGNOSTICS_FILENAME))
            except Exception:
                candidates.append(os.path.join(os.path.dirname(os.path.abspath(p)), DIAGNOSTICS_FILENAME))

    found = next((c for c in candidates if c and os.path.isfile(c)), None)
    if not found:
        return None
    try:
        with open(found, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as exc:
        logger.warning("Failed to load %s: %s", found, exc)
        return None
    if not isinstance(raw, dict):
        return None
    raw["_source_path"] = found
    return raw


def _discover_period_labels(columns: Sequence[str]) -> List[str]:
    nbm_l = {c[4:-4] for c in columns if c.upper().startswith("NBM_") and c.upper().endswith("_L_M")}
    nbm_r = {c[4:-4] for c in columns if c.upper().startswith("NBM_") and c.upper().endswith("_R_M")}
    return sorted(nbm_l & nbm_r)


def _discover_width_columns(columns: Sequence[str]) -> List[Tuple[int, str]]:
    found: List[Tuple[int, str]] = []
    for c in columns:
        m = re.match(r"^Width_(\d{4})_m$", c, flags=re.IGNORECASE)
        if m:
            found.append((int(m.group(1)), c))
    return sorted(found, key=lambda x: x[0])


def _select_primary_period(columns: Sequence[str]) -> Optional[str]:
    """Selects the longest-span period label available across NBM or Hazard columns."""
    candidates = set(_discover_period_labels(columns))
    for c in columns:
        for prefix in ("Stability_Hazard_", "Fluvial_Regime_", "Migration_"):
            if c.startswith(prefix):
                lbl = c[len(prefix) :]
                if prefix == "Migration_" and lbl.endswith("_m"):
                    lbl = lbl[:-2]
                if "_" in lbl:
                    candidates.add(lbl)
    if not candidates:
        return None

    def _span(lbl: str) -> Tuple[int, str]:
        parts = lbl.split("_")
        if len(parts) == 2 and parts[0][:4].isdigit() and parts[1][:4].isdigit():
            return (int(parts[1][:4]) - int(parts[0][:4]), lbl)
        return (0, lbl)

    return max(candidates, key=_span)


def _save_summary_table(
    df: pd.DataFrame, tbl_name: str, out_tables_path: Optional[str], out_csv_dir: Optional[str]
) -> None:
    if out_csv_dir:
        os.makedirs(out_csv_dir, exist_ok=True)
        df.to_csv(os.path.join(out_csv_dir, f"{tbl_name}.csv"), index=False)
    if out_tables_path:
        write_table(df, out_tables_path, layer=tbl_name)


def _extract_line_parts(geom: Any) -> List[LineString]:
    """Extracts LineString parts safely without concatenating jump chords across MultiLineString."""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if len(geom.coords) >= 2 else []
    if isinstance(geom, MultiLineString) or hasattr(geom, "geoms"):
        return [p for p in geom.geoms if isinstance(p, LineString) and len(p.coords) >= 2]
    return []


def _sample_points_on_line_parts(parts: List[LineString], n_pts: int = 50) -> List[Point]:
    if not parts:
        return []
    if len(parts) == 1:
        line = parts[0]
        return [line.interpolate(f, normalized=True) for f in np.linspace(0.0, 1.0, n_pts)]
    total_len = sum(float(p.length) for p in parts)
    if total_len <= 1e-9:
        return [Point(parts[0].coords[0])]
    pts: List[Point] = []
    for p in parts:
        k = max(2, int(round(n_pts * (float(p.length) / total_len))))
        pts.extend(p.interpolate(f, normalized=True) for f in np.linspace(0.0, 1.0, k))
    return pts


def _reconstruct_forecast_disk_stats(
    out_tables_path: str,
    transects_vl: Any,
    df_transects: pd.DataFrame,
) -> List[Dict[str, Any]]:
    """
    Reconstructs Table 4 metrics from `forecast_diagnostics.json` (preferred) or
    saved vector layers (including `Buf_68_m` / `Uncertainty_Method` from
    `MultiTier_Risk_Zoning_*`) without silent 0.0 placeholders or MultiLineString jump chords.
    """
    diag = load_forecast_diagnostics(out_tables_path)
    if diag and diag.get("horizon_summary_df"):
        return list(diag["horizon_summary_df"])

    avail_layers = list_layers(out_tables_path)
    corridor_lyr = next((l for l in avail_layers if "Uncertainty_Corridors" in l or "Hazard_Corridor" in l), None)
    poly_lyr = next((l for l in avail_layers if "Forecast_River_Polygons" in l or "Forecast_Polygons" in l), None)
    bank_lyr = next((l for l in avail_layers if "Forecast_Banklines" in l), None)
    center_lyr = next((l for l in avail_layers if "Forecast_Centerlines" in l), None)
    risk_lyr = next((l for l in avail_layers if "MultiTier_Risk_Zoning_" in l), None)

    needed_layers = [lyr for lyr in (risk_lyr, corridor_lyr, poly_lyr, bank_lyr, center_lyr) if lyr]
    layer_map = read_vectors(out_tables_path, layers=needed_layers) if needed_layers else {}

    risk_buf68_map: Dict[int, float] = {}
    if risk_lyr and risk_lyr in layer_map:
        m = re.search(r"(\d{4})$", risk_lyr)
        r_yr = int(m.group(1)) if m else None
        if r_yr is not None:
            rvl = layer_map[risk_lyr]
            for r in rvl.records:
                if _safe_int_year(r.get("Tier_Level")) == 2:
                    bm = pd.to_numeric(r.get("Buffer_m"), errors="coerce")
                    if np.isfinite(bm):
                        risk_buf68_map[r_yr] = float(bm)

    corr_map: Dict[int, Dict[str, Any]] = {}
    if corridor_lyr and corridor_lyr in layer_map:
        cvl = layer_map[corridor_lyr]
        for r in cvl.records:
            hz = str(r.get("Hazard_Zone", ""))
            if "Cumulative" in hz:
                continue
            yr = _safe_int_year(r.get("Year"))
            if yr is None:
                continue
            corr_map[yr] = {
                "Year": yr,
                "Horizon_dt": float(r["Horizon_dt"]) if r.get("Horizon_dt") is not None else np.nan,
                "RMSE_m": float(r["RMSE_m"]) if r.get("RMSE_m") is not None else np.nan,
                "Buf_95_m": float(r["Buffer_m"]) if r.get("Buffer_m") is not None else np.nan,
                "Corr_Area_sqkm": float(r["Area_sqkm"]) if r.get("Area_sqkm") is not None else np.nan,
            }

    poly_map: Dict[int, float] = {}
    if poly_lyr and poly_lyr in layer_map:
        pvl = layer_map[poly_lyr]
        for r in pvl.records:
            yr = _safe_int_year(r.get("Year"))
            if yr is None:
                continue
            val = pd.to_numeric(r.get("Area_sqkm"), errors="coerce")
            if np.isfinite(val):
                poly_map[yr] = float(val)

    bank_map: Dict[int, Dict[str, List[LineString]]] = {}
    if bank_lyr and bank_lyr in layer_map:
        bvl = layer_map[bank_lyr]
        for g, r in zip(bvl.geometries, bvl.records):
            yr = _safe_int_year(r.get("Year"))
            parts = _extract_line_parts(g)
            if yr is None or not parts:
                continue
            side = str(r.get("Bank_Side", "")).strip().lower()
            bank_map.setdefault(yr, {}).setdefault(side, []).extend(parts)

    center_map: Dict[int, List[LineString]] = {}
    if center_lyr and center_lyr in layer_map:
        clvl = layer_map[center_lyr]
        for g, r in zip(clvl.geometries, clvl.records):
            yr = _safe_int_year(r.get("Year"))
            parts = _extract_line_parts(g)
            if yr is None or not parts:
                continue
            center_map.setdefault(yr, []).extend(parts)

    # Build current centerline points from transects + C_curr_m if available
    curr_center_line: Optional[LineString] = None
    if "C_curr_m" in df_transects.columns and getattr(transects_vl, "geometries", None):
        pts_curr: List[Tuple[float, float]] = []
        c_vals = pd.to_numeric(df_transects["C_curr_m"], errors="coerce").to_numpy(dtype=np.float64)
        for g, c_val in zip(transects_vl.geometries, c_vals):
            if not np.isfinite(c_val):
                continue
            parts = _extract_line_parts(g)
            if not parts:
                continue
            coords = list(parts[0].coords)
            if len(coords) >= 2:
                ox, oy = coords[0][0], coords[0][1]
                dx, dy = coords[-1][0] - ox, coords[-1][1] - oy
                ln = math.hypot(dx, dy)
                if ln > 0:
                    pts_curr.append((ox + float(c_val) * (dx / ln), oy + float(c_val) * (dy / ln)))
        if len(pts_curr) >= 2:
            curr_center_line = LineString(pts_curr)

    rows: List[Dict[str, Any]] = []
    u_method_str = str((diag or {}).get("model_metadata", {}).get("uncertainty_method", "DISK")).upper()
    all_yrs = sorted(set(corr_map.keys()) | set(poly_map.keys()) | set(bank_map.keys()) | set(center_map.keys()))
    for yr in all_yrs:
        cm = corr_map.get(yr, {})
        mean_w, std_w = np.nan, np.nan
        if yr in bank_map and "left" in bank_map[yr] and "right" in bank_map[yr]:
            lb_parts = bank_map[yr]["left"]
            rb_parts = bank_map[yr]["right"]
            lb_geom = lb_parts[0] if len(lb_parts) == 1 else unary_union(lb_parts)
            rb_geom = rb_parts[0] if len(rb_parts) == 1 else unary_union(rb_parts)
            if (
                len(lb_parts) == 1
                and len(rb_parts) == 1
                and len(lb_parts[0].coords) == len(rb_parts[0].coords)
                and len(lb_parts[0].coords) >= 2
            ):
                ws = [
                    math.hypot(lx - rx, ly - ry)
                    for (lx, ly), (rx, ry) in zip(lb_parts[0].coords, rb_parts[0].coords)
                ]
            else:
                sample_pts = _sample_points_on_line_parts(lb_parts, n_pts=50)
                ws = [float(pt.distance(rb_geom)) for pt in sample_pts]
            if ws:
                mean_w = round(float(np.mean(ws)), 2)
                std_w = round(float(np.std(ws)), 2)

        mean_sh, max_sh = np.nan, np.nan
        if yr in center_map and curr_center_line is not None:
            fut_parts = center_map[yr]
            if (
                len(fut_parts) == 1
                and len(fut_parts[0].coords) == len(curr_center_line.coords)
                and len(fut_parts[0].coords) >= 2
            ):
                shifts = [
                    math.hypot(fx - cx, fy - cy)
                    for (fx, fy), (cx, cy) in zip(fut_parts[0].coords, curr_center_line.coords)
                ]
            else:
                pts_f = _sample_points_on_line_parts(fut_parts, n_pts=80)
                shifts = [float(pt.distance(curr_center_line)) for pt in pts_f]
            if shifts:
                mean_sh = round(float(np.mean(shifts)), 2)
                max_sh = round(float(np.max(shifts)), 2)

        rows.append({
            "Year": yr,
            "Horizon_dt": cm.get("Horizon_dt", np.nan),
            "Mean_Width_m": mean_w,
            "Std_Width_m": std_w,
            "Mean_Shift_m": mean_sh,
            "Max_Shift_m": max_sh,
            "Chan_Area_sqkm": round(poly_map[yr], 2) if yr in poly_map else np.nan,
            "RMSE_m": round(cm["RMSE_m"], 1) if ("RMSE_m" in cm and math.isfinite(cm["RMSE_m"])) else np.nan,
            "Buf_68_m": round(risk_buf68_map[yr], 1) if yr in risk_buf68_map else np.nan,
            "Buf_95_m": round(cm["Buf_95_m"], 1) if ("Buf_95_m" in cm and math.isfinite(cm["Buf_95_m"])) else np.nan,
            "Corr_Area_sqkm": round(cm["Corr_Area_sqkm"], 2) if ("Corr_Area_sqkm" in cm and math.isfinite(cm["Corr_Area_sqkm"])) else np.nan,
            "Uncertainty_Method": u_method_str,
        })
    return rows


def generate_summary_statistics(
    transects: str,
    out_tables_path: Optional[str] = None,
    out_csv_dir: Optional[str] = None,
    *,
    transects_layer: Optional[str] = None,
    forecast_result: Optional[Any] = None,
    transects_df: Optional[pd.DataFrame] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Tool 3.2a: Dynamically computes all 5 structured summary statistics tables
    across any river and any epoch span, including gross/absolute mobility,
    erosion vs. accretion splits, `Normal_Wetted_Width_m`, `WLR_C_R2`, and
    `Reach_Planform_Hint` stratification when present.
    """
    logger.info("Tool 3.2 generate_summary_statistics starting: transects=%s", transects)
    if transects_df is not None:
        vl = None
        df = transects_df
    else:
        vl = read_vector(transects, layer=transects_layer)
        df = vl.to_dataframe(include_geometry=False)
    cols = list(df.columns)
    dyn_caps = _build_dynamic_censor_caps(df)
    per_reach_caps = _build_per_reach_censor_caps(df)

    # 1. Historical Rates & Widths (with signed + gross/absolute mobility + erosion/accretion)
    rate_specs: List[Tuple[str, str, str, str]] = [
        ("EPR_L_m_yr", "Left Bank End Point Rate (EPR)", "Historical Rate", "m/yr"),
        ("EPR_R_m_yr", "Right Bank End Point Rate (EPR)", "Historical Rate", "m/yr"),
        ("LRR_L_m_yr", "Left Bank Linear Regression Rate (LRR)", "Historical Rate", "m/yr"),
        ("LRR_R_m_yr", "Right Bank Linear Regression Rate (LRR)", "Historical Rate", "m/yr"),
        ("WLR_L_m_yr", "Left Bank Weighted Linear Regression (WLR)", "Historical Rate", "m/yr"),
        ("WLR_R_m_yr", "Right Bank Weighted Linear Regression (WLR)", "Historical Rate", "m/yr"),
    ]
    for lbl in _discover_period_labels(cols):
        p_disp = lbl.replace("_", "-")
        if f"NBM_{lbl}_L_m" in cols:
            rate_specs.append((f"NBM_{lbl}_L_m", f"Left Bank Net Movement ({p_disp})", "Net Displacement", "m"))
        if f"NBM_{lbl}_R_m" in cols:
            rate_specs.append((f"NBM_{lbl}_R_m", f"Right Bank Net Movement ({p_disp})", "Net Displacement", "m"))
        if f"EPR_{lbl}_L_m_yr" in cols:
            rate_specs.append((f"EPR_{lbl}_L_m_yr", f"Left Bank Period EPR ({p_disp})", "Period Rate", "m/yr"))
        if f"EPR_{lbl}_R_m_yr" in cols:
            rate_specs.append((f"EPR_{lbl}_R_m_yr", f"Right Bank Period EPR ({p_disp})", "Period Rate", "m/yr"))
    for yr, w_col in _discover_width_columns(cols):
        rate_specs.append((w_col, f"Channel Width Year {yr}", "Channel Width", "m"))
    if "Mean_Width_m" in cols:
        rate_specs.append(("Mean_Width_m", "Multi-Epoch Mean Channel Width", "Channel Width", "m"))
    for c in sorted(cols):
        if c.startswith("WidthChange_") and c.endswith("_m"):
            p_lbl = c[len("WidthChange_") : -2].replace("_", "-")
            rate_specs.append((c, f"Net Width Change ({p_lbl})", "Channel Evolution", "m"))
        elif c.startswith("Migration_") and c.endswith("_m") and "Degree" not in c:
            p_lbl = c[len("Migration_") : -2].replace("_", "-")
            rate_specs.append((c, f"Net Centerline Migration ({p_lbl})", "Channel Evolution", "m"))

    t1_rows = [
        compute_distribution_metrics(df[col], col, lbl, cat, u, censor_caps=dyn_caps)
        for col, lbl, cat, u in rate_specs
        if col in df.columns
    ]
    t1 = pd.DataFrame(t1_rows)
    _save_summary_table(t1, "Summary_Stats_Historical_Rates_and_Widths", out_tables_path, out_csv_dir)

    # 2. Morphometrics & Kinematics (includes Normal_Wetted_Width_m & WLR_C_R2)
    morph_specs = [
        ("Normal_Wetted_Width_m", "Orthogonal Normal Wetted Width", "Cross-Section", "m"),
        ("Curv_Center_1_m", "Centerline Curvature (Smoothed)", "Planform Geometry", "1/m"),
        ("Radius_Rc_m", "Bend Radius of Curvature (Rc)", "Planform Geometry", "m"),
        ("Hickin_Rc_W", "Hickin-Nanson Ratio (Rc / W)", "Hydrodynamics", "dimensionless"),
        ("Curv_LB_1_m", "Left Bankline Curvature", "Planform Geometry", "1/m"),
        ("Curv_RB_1_m", "Right Bankline Curvature", "Planform Geometry", "1/m"),
        ("Curv_Lag_Up1", "Upstream Curvature Lag 1", "Momentum Advection", "1/m"),
        ("Curv_Lag_Up2", "Upstream Curvature Lag 2", "Momentum Advection", "1/m"),
        ("Curv_Lag_Up3", "Upstream Curvature Lag 3", "Momentum Advection", "1/m"),
        ("Curv_Grad", "Longitudinal Curvature Gradient", "Momentum Advection", "1/m2"),
        ("Sinuosity_Local", "Local Meander Sinuosity", "Planform Geometry", "dimensionless"),
        ("Deflect_Angle_deg", "Transect Deflection Angle", "Planform Geometry", "degrees"),
        ("Norm_Width", "Normalized Channel Width (W / Mean_W)", "Cross-Section", "dimensionless"),
        ("Asymmetry_Ratio", "Cross-Sectional Migration Asymmetry", "Cross-Section", "dimensionless"),
        ("Neck_Dist_m", "Meander Neck Chord Distance", "Cut-Off Hazard", "m"),
        ("Neck_Width_Ratio", "Meander Neck Width Ratio (D_neck / W)", "Cut-Off Hazard", "dimensionless"),
        ("Disp_Volatility", "Historical Velocity Volatility", "Kinematics", "m/yr"),
        ("Historical_LRR_R2", "Historical Trajectory Linearity (R2)", "Kinematics", "dimensionless"),
        ("Vel_C_m_yr", "Centerline Lateral Velocity", "Kinematics", "m/yr"),
        ("Accel_C_m_yr2", "Centerline Lateral Acceleration", "Kinematics", "m/yr2"),
        ("Vel_W_m_yr", "Channel Width Adjustment Rate", "Kinematics", "m/yr"),
        ("WLR_C_m_yr", "Weighted Centerline Migration Rate", "Kinematics", "m/yr"),
        ("WLR_C_R2", "Weighted Centerline Linearity (R2)", "Kinematics", "dimensionless"),
        ("Scale_Correction_k", "Geodetic Metric Scale Factor", "Geodesy", "dimensionless"),
    ]
    t2_rows = [
        compute_distribution_metrics(
            df[col], col, lbl, cat, u, censor_caps=dyn_caps, per_reach_caps=per_reach_caps
        )
        for col, lbl, cat, u in morph_specs
        if col in df.columns
    ]
    t2 = pd.DataFrame(t2_rows)
    _save_summary_table(t2, "Summary_Stats_Morphometrics_Kinematics", out_tables_path, out_csv_dir)

    # 3. Geomorphic Regimes & Stability Hazards (single groupby per column — zero copy storm!)
    t3_rows: List[Dict[str, Any]] = []
    total_n = len(df)
    primary_period = _select_primary_period(cols)

    class_cols: List[Tuple[str, str, str]] = []
    for col in sorted(cols):
        if col.startswith("Stability_Hazard_"):
            class_cols.append((col, "Bank Stability Hazard Index", col[len("Stability_Hazard_") :]))
        elif col.startswith("Fluvial_Regime_"):
            class_cols.append((col, "Advanced Fluvial Regime", col[len("Fluvial_Regime_") :]))
        elif col.startswith("Planform_Mech_"):
            class_cols.append((col, "Planform Evolution Mechanism", col[len("Planform_Mech_") :]))
    if "Reach_Planform_Hint" in cols:
        class_cols.append(("Reach_Planform_Hint", "Reach Planform Stratum", primary_period or "reach"))

    for col, fam, p_lbl in class_cols:
        mig_col = f"Migration_{p_lbl}_m"
        wc_col = f"WidthChange_{p_lbl}_m"
        nbm_l_col = f"NBM_{p_lbl}_L_m"
        nbm_r_col = f"NBM_{p_lbl}_R_m"
        has_mig = mig_col in df.columns
        has_wc = wc_col in df.columns
        has_rc = "Hickin_Rc_W" in df.columns
        has_nbm_l = nbm_l_col in df.columns
        has_nbm_r = nbm_r_col in df.columns

        has_stratum = "Reach_Planform_Hint" in df.columns and col != "Reach_Planform_Hint"
        tmp_dict: Dict[str, Any] = {"_cat": df[col]}
        if has_mig:
            m_num = pd.to_numeric(df[mig_col], errors="coerce")
            m_valid = m_num.notna()
            tmp_dict["_mig"] = m_num
            tmp_dict["_abs_mig"] = m_num.abs()
            # Signed centerline Migration = (L-R)/2 encodes lateral direction (+ = Right, - = Left),
            # NOT bank erosion vs accretion!
            tmp_dict["_is_left_shift"] = np.where(m_valid, (m_num < 0.0).astype(np.float64), np.nan)
            tmp_dict["_is_right_shift"] = np.where(m_valid, (m_num > 0.0).astype(np.float64), np.nan)
        if has_nbm_l:
            nl_num = pd.to_numeric(df[nbm_l_col], errors="coerce")
            tmp_dict["_is_l_retreat"] = np.where(nl_num.notna(), (nl_num < 0.0).astype(np.float64), np.nan)
        if has_nbm_r:
            nr_num = pd.to_numeric(df[nbm_r_col], errors="coerce")
            tmp_dict["_is_r_retreat"] = np.where(nr_num.notna(), (nr_num < 0.0).astype(np.float64), np.nan)
        if has_wc:
            tmp_dict["_wc"] = pd.to_numeric(df[wc_col], errors="coerce")
        if has_rc:
            tmp_dict["_rc"] = pd.to_numeric(df["Hickin_Rc_W"], errors="coerce")
        if has_stratum:
            tmp_dict["_stratum"] = df["Reach_Planform_Hint"]

        gdf = pd.DataFrame(tmp_dict)
        gdf = gdf[gdf["_cat"].notna()]
        if gdf.empty:
            continue
        cat_clean = gdf["_cat"].astype(str).str.strip()
        gdf = gdf[cat_clean != ""].copy()
        if gdf.empty:
            continue
        gdf["_cat_str"] = cat_clean[cat_clean != ""].astype("category")

        grouped = gdf.groupby("_cat_str", sort=True, observed=True)
        counts = grouped.size()
        mean_mig = grouped["_mig"].mean() if has_mig else None
        mean_abs_mig = grouped["_abs_mig"].mean() if has_mig else None
        p90_abs_mig = grouped["_abs_mig"].quantile(0.90) if has_mig else None
        left_shift_pct = (grouped["_is_left_shift"].mean() * 100.0) if has_mig else None
        right_shift_pct = (grouped["_is_right_shift"].mean() * 100.0) if has_mig else None
        l_retreat_pct = (grouped["_is_l_retreat"].mean() * 100.0) if has_nbm_l else None
        r_retreat_pct = (grouped["_is_r_retreat"].mean() * 100.0) if has_nbm_r else None
        mean_wc = grouped["_wc"].mean() if has_wc else None
        mean_rc = grouped["_rc"].mean() if has_rc else None

        for s_val, cnt in counts.items():
            row_t3: Dict[str, Any] = {
                "Period": p_lbl.replace("_", "-"),
                "Classification_Family": fam,
                "Category_Value": str(s_val),
                "Transect_Count": int(cnt),
                "Percent_Share": round((int(cnt) / float(total_n)) * 100.0, 2) if total_n > 0 else np.nan,
                "Mean_Migration_m": round(float(mean_mig[s_val]), 2) if (mean_mig is not None and pd.notna(mean_mig[s_val])) else np.nan,
                "Mean_Abs_Migration_m": round(float(mean_abs_mig[s_val]), 2) if (mean_abs_mig is not None and pd.notna(mean_abs_mig[s_val])) else np.nan,
                "P90_Abs_Migration_m": round(float(p90_abs_mig[s_val]), 2) if (p90_abs_mig is not None and pd.notna(p90_abs_mig[s_val])) else np.nan,
                "Leftward_Shift_Pct": round(float(left_shift_pct[s_val]), 2) if (left_shift_pct is not None and pd.notna(left_shift_pct[s_val])) else np.nan,
                "Rightward_Shift_Pct": round(float(right_shift_pct[s_val]), 2) if (right_shift_pct is not None and pd.notna(right_shift_pct[s_val])) else np.nan,
                "Mean_WidthChange_m": round(float(mean_wc[s_val]), 2) if (mean_wc is not None and pd.notna(mean_wc[s_val])) else np.nan,
                "Mean_Hickin_Rc_W": round(float(mean_rc[s_val]), 2) if (mean_rc is not None and pd.notna(mean_rc[s_val])) else np.nan,
            }
            if has_nbm_l or has_nbm_r:
                row_t3["Left_Bank_Retreat_Pct"] = round(float(l_retreat_pct[s_val]), 2) if (l_retreat_pct is not None and pd.notna(l_retreat_pct[s_val])) else np.nan
                row_t3["Right_Bank_Retreat_Pct"] = round(float(r_retreat_pct[s_val]), 2) if (r_retreat_pct is not None and pd.notna(r_retreat_pct[s_val])) else np.nan
            t3_rows.append(row_t3)

        # Emit cross-stratified breakdown by Reach_Planform_Hint (fixing previously unused _stratum column)
        if has_stratum:
            stratum_clean = gdf["_stratum"].fillna("").astype(str).str.strip()
            sdf = gdf[stratum_clean != ""].copy()
            if not sdf.empty:
                sdf["_stratum_str"] = stratum_clean[stratum_clean != ""].astype("category")
                s_grouped = sdf.groupby(["_stratum_str", "_cat_str"], sort=True, observed=True)
                s_counts = s_grouped.size()
                s_mean_mig = s_grouped["_mig"].mean() if has_mig else None
                s_mean_abs_mig = s_grouped["_abs_mig"].mean() if has_mig else None
                s_p90_abs_mig = s_grouped["_abs_mig"].quantile(0.90) if has_mig else None
                s_left_shift_pct = (s_grouped["_is_left_shift"].mean() * 100.0) if has_mig else None
                s_right_shift_pct = (s_grouped["_is_right_shift"].mean() * 100.0) if has_mig else None
                s_l_retreat_pct = (s_grouped["_is_l_retreat"].mean() * 100.0) if has_nbm_l else None
                s_r_retreat_pct = (s_grouped["_is_r_retreat"].mean() * 100.0) if has_nbm_r else None
                s_mean_wc = s_grouped["_wc"].mean() if has_wc else None
                s_mean_rc = s_grouped["_rc"].mean() if has_rc else None

                for (st_val, c_val), cnt in s_counts.items():
                    if int(cnt) <= 0:
                        continue
                    key = (st_val, c_val)
                    s_row_t3: Dict[str, Any] = {
                        "Period": p_lbl.replace("_", "-"),
                        "Classification_Family": f"{fam} (by Reach_Planform_Hint)",
                        "Category_Value": f"{st_val} | {c_val}",
                        "Transect_Count": int(cnt),
                        "Percent_Share": round((int(cnt) / float(total_n)) * 100.0, 2) if total_n > 0 else np.nan,
                        "Mean_Migration_m": round(float(s_mean_mig[key]), 2) if (s_mean_mig is not None and pd.notna(s_mean_mig[key])) else np.nan,
                        "Mean_Abs_Migration_m": round(float(s_mean_abs_mig[key]), 2) if (s_mean_abs_mig is not None and pd.notna(s_mean_abs_mig[key])) else np.nan,
                        "P90_Abs_Migration_m": round(float(s_p90_abs_mig[key]), 2) if (s_p90_abs_mig is not None and pd.notna(s_p90_abs_mig[key])) else np.nan,
                        "Leftward_Shift_Pct": round(float(s_left_shift_pct[key]), 2) if (s_left_shift_pct is not None and pd.notna(s_left_shift_pct[key])) else np.nan,
                        "Rightward_Shift_Pct": round(float(s_right_shift_pct[key]), 2) if (s_right_shift_pct is not None and pd.notna(s_right_shift_pct[key])) else np.nan,
                        "Mean_WidthChange_m": round(float(s_mean_wc[key]), 2) if (s_mean_wc is not None and pd.notna(s_mean_wc[key])) else np.nan,
                        "Mean_Hickin_Rc_W": round(float(s_mean_rc[key]), 2) if (s_mean_rc is not None and pd.notna(s_mean_rc[key])) else np.nan,
                    }
                    if has_nbm_l or has_nbm_r:
                        s_row_t3["Left_Bank_Retreat_Pct"] = round(float(s_l_retreat_pct[key]), 2) if (s_l_retreat_pct is not None and pd.notna(s_l_retreat_pct[key])) else np.nan
                        s_row_t3["Right_Bank_Retreat_Pct"] = round(float(s_r_retreat_pct[key]), 2) if (s_r_retreat_pct is not None and pd.notna(s_r_retreat_pct[key])) else np.nan
                    t3_rows.append(s_row_t3)

    t3 = pd.DataFrame(t3_rows)
    _save_summary_table(t3, "Summary_Stats_Regimes_and_Hazards", out_tables_path, out_csv_dir)

    # 4. Multi-Horizon Forecast Projections Summary
    forecast_rows: List[Dict[str, Any]] = []
    if forecast_result is not None and not getattr(forecast_result, "horizon_summary_df", pd.DataFrame()).empty:
        forecast_rows = forecast_result.horizon_summary_df.to_dict(orient="records")
    elif out_tables_path:
        try:
            forecast_rows = _reconstruct_forecast_disk_stats(out_tables_path, vl, df)
        except Exception as exc:
            logger.warning("Could not reconstruct Table 4 from disk: %s", exc)
            forecast_rows = []
    elif out_csv_dir:
        diag = load_forecast_diagnostics(out_csv_dir)
        if diag and diag.get("horizon_summary_df"):
            forecast_rows = list(diag["horizon_summary_df"])

    t4 = pd.DataFrame(forecast_rows)
    _save_summary_table(t4, "Summary_Stats_Forecast_Projections", out_tables_path, out_csv_dir)

    # 5. Master Executive Summary (non-overloaded bounds + gross/absolute + erosion/accretion!)
    master_rows: List[Dict[str, Any]] = []

    def _add_dist_executive(
        col_name: str,
        tool_src: str,
        family: str,
        indicator: str,
        unit: str,
        dec: int = 2,
        *,
        is_bank_rate: bool = True,
    ) -> None:
        if col_name not in df.columns:
            return
        vals = pd.to_numeric(df[col_name], errors="coerce").dropna().to_numpy(dtype=np.float64)
        vals = vals[np.isfinite(vals)]
        if len(vals) == 0:
            return
        abs_v = np.abs(vals)
        neg_v = vals[vals < 0.0]
        pos_v = vals[vals > 0.0]
        neg_mean = _adaptive_round(float(np.mean(neg_v)), dec) if len(neg_v) > 0 else np.nan
        pos_mean = _adaptive_round(float(np.mean(pos_v)), dec) if len(pos_v) > 0 else np.nan
        master_rows.append({
            "Tool_Source": tool_src,
            "Metric_Family": family,
            "Key_Indicator": indicator,
            "Value_Mean_or_Total": _adaptive_round(float(np.mean(vals)), dec),
            "Value_Std_Dev": _adaptive_round(float(np.std(vals, ddof=1)), dec) if len(vals) > 1 else np.nan,
            "Spread_Type": "SD" if len(vals) > 1 else "",
            "Min_or_LowerBound": _adaptive_round(float(np.min(vals)), dec),
            "Max_or_UpperBound": _adaptive_round(float(np.max(vals)), dec),
            "Mean_Abs": _adaptive_round(float(np.mean(abs_v)), dec),
            "P90_Abs": _adaptive_round(float(np.percentile(abs_v, 90)), dec),
            "Erosion_Mean": neg_mean if is_bank_rate else np.nan,
            "Accretion_Mean": pos_mean if is_bank_rate else np.nan,
            "Leftward_Shift_Mean": neg_mean if not is_bank_rate else np.nan,
            "Rightward_Shift_Mean": pos_mean if not is_bank_rate else np.nan,
            "Insufficient_Data_Count": 0,
            "Unit": unit,
        })

    _add_dist_executive("EPR_L_m_yr", "Tool 2.1: River Bank Change Analysis", "Historical Bankline Dynamics", "Left Bankline Migration Rate (EPR)", "m/yr", 2, is_bank_rate=True)
    _add_dist_executive("EPR_R_m_yr", "Tool 2.1: River Bank Change Analysis", "Historical Bankline Dynamics", "Right Bankline Migration Rate (EPR)", "m/yr", 2, is_bank_rate=True)

    w_cols = _discover_width_columns(cols)
    if w_cols:
        yr_latest, col_latest = w_cols[-1]
        _add_dist_executive(col_latest, "Tool 2.1: River Bank Change Analysis", "Channel Geometry Evolution", f"Bank-to-Bank Wetted Width (Year {yr_latest})", "m", 1, is_bank_rate=False)
    if "Normal_Wetted_Width_m" in cols:
        _add_dist_executive("Normal_Wetted_Width_m", "Tool 2.3: Bankline Morphometrics", "Channel Geometry Evolution", "Orthogonal Normal Wetted Width", "m", 1, is_bank_rate=False)

    if primary_period and f"Migration_{primary_period}_m" in cols:
        _add_dist_executive(
            f"Migration_{primary_period}_m",
            "Tool 2.2/2.4: Channel Migration",
            "Total Historical Displacement",
            f"Centerline Lateral Shift ({primary_period.replace('_', '-')}; +Right/-Left)",
            "m",
            1,
            is_bank_rate=False,
        )

    if "Hickin_Rc_W" in cols:
        rc_s = pd.to_numeric(df["Hickin_Rc_W"], errors="coerce").dropna().to_numpy(dtype=np.float64)
        rc_s = rc_s[np.isfinite(rc_s)]
        if len(rc_s) > 0:
            q25, q75 = np.percentile(rc_s, [25, 75])
            master_rows.append({
                "Tool_Source": "Tool 2.3: Bankline Morphometrics",
                "Metric_Family": "Fluid Dynamic Scaling",
                "Key_Indicator": "Reach Median Hickin-Nanson Ratio (Rc / W; Median & IQR)",
                "Value_Mean_or_Total": round(float(np.median(rc_s)), 2),
                "Value_Std_Dev": round(float(q75 - q25), 2),
                "Spread_Type": "IQR",
                "Min_or_LowerBound": round(float(q25), 2),
                "Max_or_UpperBound": round(float(q75), 2),
                "Mean_Abs": np.nan,
                "P90_Abs": np.nan,
                "Erosion_Mean": np.nan,
                "Accretion_Mean": np.nan,
                "Leftward_Shift_Mean": np.nan,
                "Rightward_Shift_Mean": np.nan,
                "Insufficient_Data_Count": 0,
                "Unit": "dimensionless",
            })

    if total_n > 0 and primary_period and f"Stability_Hazard_{primary_period}" in cols:
        hcol = f"Stability_Hazard_{primary_period}"
        h_str = df[hcol].fillna("").astype(str).str.strip()
        h_insuff = (h_str == "") | h_str.str.contains("Insufficient Data", case=False, na=False)
        insuff_cnt = int(h_insuff.sum())
        h_valid = h_str[~h_insuff]
        classif_n = len(h_valid)
        hc_pct = round(100.0 * h_valid.str.contains("High|Critical", case=False, na=False).sum() / float(classif_n), 1) if classif_n > 0 else np.nan
        master_rows.append({
            "Tool_Source": "Tool 2.4: Fluvial Regime Classifier",
            "Metric_Family": "Infrastructure Hazard Zoning",
            "Key_Indicator": f"High & Critical Stability Hazard Share ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": hc_pct,
            "Value_Std_Dev": None,
            "Spread_Type": "",
            "Min_or_LowerBound": 0.0,
            "Max_or_UpperBound": 100.0,
            "Mean_Abs": np.nan,
            "P90_Abs": np.nan,
            "Erosion_Mean": np.nan,
            "Accretion_Mean": np.nan,
            "Leftward_Shift_Mean": np.nan,
            "Rightward_Shift_Mean": np.nan,
            "Insufficient_Data_Count": insuff_cnt,
            "Unit": "% of classifiable",
        })

    if total_n > 0 and primary_period and f"Fluvial_Regime_{primary_period}" in cols:
        rcol = f"Fluvial_Regime_{primary_period}"
        r_str = df[rcol].fillna("").astype(str).str.strip()
        r_insuff = (r_str == "") | r_str.str.contains("Insufficient Data", case=False, na=False)
        r_insuff_cnt = int(r_insuff.sum())
        r_valid = r_str[~r_insuff]
        r_classif_n = len(r_valid)
        co_pct = round(100.0 * r_valid.str.contains("Cut-off", case=False, na=False).sum() / float(r_classif_n), 1) if r_classif_n > 0 else np.nan
        master_rows.append({
            "Tool_Source": "Tool 2.4: Fluvial Regime Classifier",
            "Metric_Family": "Geomorphic Threat Delineation",
            "Key_Indicator": f"Meander Neck-Constriction Candidate Share ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": co_pct,
            "Value_Std_Dev": None,
            "Spread_Type": "",
            "Min_or_LowerBound": 0.0,
            "Max_or_UpperBound": 100.0,
            "Mean_Abs": np.nan,
            "P90_Abs": np.nan,
            "Erosion_Mean": np.nan,
            "Accretion_Mean": np.nan,
            "Leftward_Shift_Mean": np.nan,
            "Rightward_Shift_Mean": np.nan,
            "Insufficient_Data_Count": r_insuff_cnt,
            "Unit": "% of classifiable",
        })

    # Clean, non-overloaded forecast rows (each row carries strictly homogeneous bounds & units!)
    if not t4.empty:
        for _, f_row in t4.iterrows():
            yr = _safe_int_year(f_row.get("Year"))
            if yr is None:
                continue
            rmse_v = pd.to_numeric(f_row.get("RMSE_m"), errors="coerce")
            buf68_v = pd.to_numeric(f_row.get("Buf_68_m"), errors="coerce")
            buf95_v = pd.to_numeric(f_row.get("Buf_95_m"), errors="coerce")
            chan_a = pd.to_numeric(f_row.get("Chan_Area_sqkm"), errors="coerce")
            corr_a = pd.to_numeric(f_row.get("Corr_Area_sqkm"), errors="coerce")

            if np.isfinite(rmse_v):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Multi-Horizon Forecast Uncertainty",
                    "Key_Indicator": f"Forecast Horizon Projected RMSE ({yr})",
                    "Value_Mean_or_Total": round(float(rmse_v), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Mean_Abs": np.nan,
                    "P90_Abs": np.nan,
                    "Erosion_Mean": np.nan,
                    "Accretion_Mean": np.nan,
                    "Unit": "m",
                })
            if np.isfinite(buf68_v):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Indicative Migration Corridor",
                    "Key_Indicator": f"Forecast 68% PI Half-Width ({yr})",
                    "Value_Mean_or_Total": round(float(buf68_v), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Mean_Abs": np.nan,
                    "P90_Abs": np.nan,
                    "Erosion_Mean": np.nan,
                    "Accretion_Mean": np.nan,
                    "Unit": "m",
                })
            if np.isfinite(buf95_v):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Indicative Migration Corridor",
                    "Key_Indicator": f"Forecast 95% PI Corridor Half-Width ({yr})",
                    "Value_Mean_or_Total": round(float(buf95_v), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Mean_Abs": np.nan,
                    "P90_Abs": np.nan,
                    "Erosion_Mean": np.nan,
                    "Accretion_Mean": np.nan,
                    "Unit": "m",
                })
            if np.isfinite(chan_a):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Predicted Channel Footprint",
                    "Key_Indicator": f"Predicted Wetted Channel Area ({yr})",
                    "Value_Mean_or_Total": round(float(chan_a), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Mean_Abs": np.nan,
                    "P90_Abs": np.nan,
                    "Erosion_Mean": np.nan,
                    "Accretion_Mean": np.nan,
                    "Unit": "sq km",
                })
            if np.isfinite(corr_a):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Indicative Migration Corridor Footprint",
                    "Key_Indicator": f"Predicted 95% PI Corridor Area ({yr})",
                    "Value_Mean_or_Total": round(float(corr_a), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Mean_Abs": np.nan,
                    "P90_Abs": np.nan,
                    "Erosion_Mean": np.nan,
                    "Accretion_Mean": np.nan,
                    "Unit": "sq km",
                })

    t5 = pd.DataFrame(master_rows)
    if not t5.empty:
        if "Spread_Type" in t5.columns:
            t5["Spread_Type"] = t5["Spread_Type"].fillna("")
        if "Insufficient_Data_Count" in t5.columns:
            t5["Insufficient_Data_Count"] = pd.to_numeric(t5["Insufficient_Data_Count"], errors="coerce").fillna(0).astype(int)
    _save_summary_table(t5, "Master_Executive_Summary_Statistics", out_tables_path, out_csv_dir)
    logger.info("Tool 3.2 generate_summary_statistics complete: wrote 5 summary tables")

    return {
        "rates_widths": t1,
        "morphometrics": t2,
        "regimes_hazards": t3,
        "forecast": t4,
        "executive": t5,
    }


def _compute_river_km_axis(tids_ord: np.ndarray, transects_df: Optional[pd.DataFrame]) -> Tuple[np.ndarray, str]:
    """Converts ordered TransectIDs into river-km when transect spacing/station metadata exists."""
    if transects_df is not None and not transects_df.empty:
        for col in ("Chainage_km", "River_km", "Station_km"):
            if col in transects_df.columns and "TransectID" in transects_df.columns:
                tmp = transects_df[["TransectID", col]].apply(pd.to_numeric, errors="coerce").dropna()
                if len(tmp) >= 2:
                    m = dict(zip(tmp["TransectID"].astype(int), tmp[col].astype(float)))
                    if all(int(t) in m for t in tids_ord):
                        return np.array([m[int(t)] for t in tids_ord], dtype=float), "River Chainage (km)"
        for col in ("Station_m", "Chainage_m"):
            if col in transects_df.columns and "TransectID" in transects_df.columns:
                tmp = transects_df[["TransectID", col]].apply(pd.to_numeric, errors="coerce").dropna()
                if len(tmp) >= 2:
                    m = dict(zip(tmp["TransectID"].astype(int), tmp[col].astype(float) / 1000.0))
                    if all(int(t) in m for t in tids_ord):
                        return np.array([m[int(t)] for t in tids_ord], dtype=float), "River Chainage (km)"
        # Fallback: derive approximate spacing from Normal_Wetted_Width_m or TransectID * 1 km label only if unavailable
    return tids_ord.astype(float), "Transect ID (Upstream → Downstream)"


def generate_insight_plots(
    out_figures_dir: str,
    *,
    exp_json_path: Optional[str] = None,
    benchmark_df: Optional[pd.DataFrame] = None,
    forecast_result: Optional[Any] = None,
    transects_df: Optional[pd.DataFrame] = None,
    train_scores: Optional[Sequence[float]] = None,
    val_scores: Optional[Sequence[float]] = None,
    diagnostics_json_path: Optional[str] = None,
    pi95_halfwidths: Optional[Any] = None,
) -> Dict[str, str]:
    """
    Tool 3.2b: Generates all 8 publication-grade (300 DPI) model & geomorphic
    insight figures into `out_figures_dir` using genuine model/transect diagnostics
    (automatically loading `forecast_diagnostics.json` when present, and rendering
    honest 'Data Unavailable' panels otherwise).
    """
    plt = _get_pyplot()
    out_figures_dir = os.fspath(out_figures_dir)
    os.makedirs(out_figures_dir, exist_ok=True)

    exp_data: Dict[str, Any] = {}
    if exp_json_path and os.path.exists(os.fspath(exp_json_path)):
        with open(exp_json_path, "r", encoding="utf-8") as f:
            exp_data = json.load(f)

    diag: Optional[Dict[str, Any]] = None
    if forecast_result is None:
        if diagnostics_json_path:
            diag = load_forecast_diagnostics(diagnostics_json_path)
        elif not exp_data:
            diag = load_forecast_diagnostics(out_figures_dir)

    if forecast_result is not None:
        if train_scores is None:
            train_scores = getattr(forecast_result, "train_scores", None) or None
        if val_scores is None:
            val_scores = getattr(forecast_result, "val_scores", None) or None
        if benchmark_df is None:
            benchmark_df = getattr(forecast_result, "benchmark_df", None)
        h_df = getattr(forecast_result, "horizon_summary_df", pd.DataFrame())
        h_cv_df = getattr(forecast_result, "horizon_cv_df", pd.DataFrame())
        cv_df = getattr(forecast_result, "spatial_cv_df", pd.DataFrame())
        fi_df = getattr(forecast_result, "feature_importance_df", pd.DataFrame())
        y_obs_raw = getattr(forecast_result, "holdout_y_true", []) or []
        y_prd_raw = getattr(forecast_result, "holdout_y_pred", []) or []
        tids_raw = getattr(forecast_result, "holdout_tids", []) or []
        u_lbl = str(getattr(forecast_result, "uncertainty_method", "cqr")).upper()
        loss_lbl = str((getattr(forecast_result, "model_metadata", None) or {}).get("train_loss_label", "Holdout MSE Trajectory"))
    elif diag is not None:
        if train_scores is None:
            train_scores = diag.get("train_scores") or None
        if val_scores is None:
            val_scores = diag.get("val_scores") or None
        if benchmark_df is None and diag.get("benchmark_df"):
            benchmark_df = pd.DataFrame(diag["benchmark_df"])
        h_df = pd.DataFrame(diag.get("horizon_summary_df") or [])
        h_cv_df = pd.DataFrame(diag.get("horizon_cv_df") or [])
        cv_df = pd.DataFrame(diag.get("cv_df") or [])
        fi_df = pd.DataFrame(diag.get("feature_importances") or [])
        y_obs_raw = diag.get("holdout_y_true") or []
        y_prd_raw = diag.get("holdout_y_pred") or []
        tids_raw = diag.get("holdout_tids") or []
        meta = diag.get("model_metadata") or {}
        u_lbl = str(meta.get("uncertainty_method", "cqr")).upper()
        loss_lbl = str(meta.get("train_loss_label", "Holdout MSE Trajectory"))
    else:
        h_df = pd.DataFrame()
        h_cv_df = pd.DataFrame()
        cv_df = pd.DataFrame()
        fi_df = pd.DataFrame()
        y_obs_raw = exp_data.get("Holdout_Observed_m") or []
        y_prd_raw = exp_data.get("Holdout_Predicted_m") or []
        tids_raw = exp_data.get("Holdout_TransectIDs") or []
        u_lbl = "CQR"
        loss_lbl = "Holdout MSE Trajectory"

    out_paths: Dict[str, str] = {}

    def _render_unavailable(ax: Any, title: str, detail: str = "Data Unavailable") -> None:
        ax.text(
            0.5, 0.5, detail,
            ha="center", va="center", transform=ax.transAxes,
            fontsize=10, color="#555555", style="italic",
            bbox={"boxstyle": "round,pad=0.4", "facecolor": "#f5f5f5", "edgecolor": "#cccccc"},
        )
        ax.set_title(title)
        ax.set_xticks([])
        ax.set_yticks([])

    with plt.rc_context(_PLOT_RC_PARAMS):
        # Figure 1: Holdout MSE Trajectory (honest label — no fake early-stopping validation curve)
        f1 = os.path.join(out_figures_dir, "01_model_training_loss_curves.png")
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
        try:
            if train_scores is not None and len(train_scores) > 0:
                tr_raw = np.asarray(train_scores, dtype=float)
                tr_finite = np.isfinite(tr_raw)
                tr_rmse = np.sqrt(np.maximum(0.0, np.where(tr_raw[tr_finite] < 0.0, -tr_raw[tr_finite], tr_raw[tr_finite])))
                iters = np.arange(1, len(tr_rmse) + 1)
                ax1.plot(iters, tr_rmse, label="Training RMSE", color="#1f77b4", lw=2.0)
                if val_scores is not None and len(val_scores) > 0:
                    va_raw = np.asarray(val_scores, dtype=float)
                    va_raw = va_raw[np.isfinite(va_raw)]
                    if len(va_raw) > 0:
                        va_rmse = np.sqrt(np.maximum(0.0, np.where(va_raw < 0.0, -va_raw, va_raw)))
                        va_iters = np.arange(1, len(va_rmse) + 1)
                        ax1.plot(va_iters, va_rmse, label="Holdout RMSE Trajectory", color="#ff7f0e", lw=2.0, ls="--")
                        best_i = int(np.argmin(va_rmse)) + 1
                        ax1.axvline(best_i, color="#2ca02c", ls=":", lw=1.6, label=f"Min Holdout ({best_i})")
                ax1.set_title(f"(A) {loss_lbl} (RMSE)")
                ax1.set_xlabel("Boosting Iteration")
                ax1.set_ylabel("RMSE (m)")
                ax1.grid(True, ls="--", alpha=0.4)
                ax1.legend()
                step_mag = np.abs(np.gradient(tr_rmse)) if len(tr_rmse) >= 2 else np.zeros_like(tr_rmse)
                ax2.plot(iters, step_mag, color="#9467bd", lw=1.8, label="|dRMSE/dIter|")
                ax2.set_title("(B) Training Step Convergence")
                ax2.set_xlabel("Boosting Iteration")
                ax2.set_ylabel("Step Magnitude (m/iter)")
                ax2.grid(True, ls="--", alpha=0.4)
                ax2.legend()
            else:
                _render_unavailable(ax1, f"(A) {loss_lbl}", "Data Unavailable\n(No training loss scores provided)")
                _render_unavailable(ax2, "(B) Training Step Convergence", "Data Unavailable\n(No training loss scores provided)")
            plt.tight_layout()
            fig.savefig(f1, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig1"] = f1

        # Figure 2: Comparative Model Benchmark + Zero-Change Persistence + Skill Score
        f2 = os.path.join(out_figures_dir, "02_model_comparative_benchmark.png")
        df_b = benchmark_df if (benchmark_df is not None and not benchmark_df.empty) else pd.DataFrame(exp_data.get("Part1_Models_Benchmark", []))
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.5))
        try:
            if not df_b.empty and "Model" in df_b.columns:
                x = np.arange(len(df_b))
                w = 0.36
                c_rmse = pd.to_numeric(df_b["Centerline_RMSE_m"], errors="coerce").to_numpy(dtype=float)
                ax1.bar(x - w / 2, c_rmse, w, label="Centerline RMSE (m)", color="#2b5c8f")
                if "Bankline_Mean_Error_m" in df_b.columns:
                    b_err = pd.to_numeric(df_b["Bankline_Mean_Error_m"], errors="coerce").to_numpy(dtype=float)
                    ax1.bar(x + w / 2, b_err, w, label="Bilateral Bank Mean Error (m)", color="#e26d5c")
                zc_rows = df_b[df_b["Model"].astype(str).str.contains("Zero-Change", case=False, na=False)]
                if not zc_rows.empty:
                    zc_val = float(pd.to_numeric(zc_rows["Centerline_RMSE_m"], errors="coerce").iloc[0])
                    if math.isfinite(zc_val):
                        ax1.axhline(zc_val, color="#8e44ad", ls="--", lw=1.4, label=f"Zero-Change Baseline ({zc_val:.1f} m)")
                ax1.set_xticks(x)
                ax1.set_xticklabels([str(m)[:24] for m in df_b["Model"]], rotation=32, ha="right", fontsize=8)
                ax1.legend(fontsize=8)
                ax1.set_title("(A) Planform Position Error (Causal Holdout)")
                ax1.set_ylabel("Error (m)")
                ax1.grid(True, axis="y", ls="--", alpha=0.4)

                if "Skill_Score_vs_ZeroChange" in df_b.columns:
                    ss = pd.to_numeric(df_b["Skill_Score_vs_ZeroChange"], errors="coerce").to_numpy(dtype=float)
                    colors = ["#27ae60" if (math.isfinite(v) and v > 0) else "#c0392b" for v in ss]
                    ax2.bar(x, np.nan_to_num(ss, nan=0.0), 0.55, color=colors)
                    ax2.axhline(0.0, color="k", lw=1.0)
                    ax2.set_xticks(x)
                    ax2.set_xticklabels([str(m)[:24] for m in df_b["Model"]], rotation=32, ha="right", fontsize=8)
                    ax2.set_title("(B) Forecast Skill Score vs. Zero-Change\n(1 − MSE_model / MSE_zero_change)")
                    ax2.set_ylabel("Skill Score (dimensionless)")
                    ax2.grid(True, axis="y", ls="--", alpha=0.4)
                elif "Hausdorff_Distance_m" in df_b.columns:
                    ax2.bar(x, pd.to_numeric(df_b["Hausdorff_Distance_m"], errors="coerce"), 0.55, color="#27ae60")
                    ax2.set_xticks(x)
                    ax2.set_xticklabels([str(m)[:24] for m in df_b["Model"]], rotation=32, ha="right", fontsize=8)
                    ax2.set_title("(B) Bilateral Hausdorff Boundary Departure")
                    ax2.set_ylabel("Hausdorff Distance (m)")
                    ax2.grid(True, axis="y", ls="--", alpha=0.4)
                else:
                    _render_unavailable(ax2, "(B) Forecast Skill Score", "Data Unavailable")
            else:
                _render_unavailable(ax1, "(A) Planform Position Error", "Data Unavailable\n(No benchmark table provided)")
                _render_unavailable(ax2, "(B) Forecast Skill Score", "Data Unavailable\n(No benchmark table provided)")
            plt.tight_layout()
            fig.savefig(f2, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig2"] = f2

        # Figure 3: Observed vs Predicted Holdout Displacement & Residual Diagnostics (NaN/Inf filtered!)
        f3 = os.path.join(out_figures_dir, "03_observed_vs_predicted_regression.png")
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.2))
        try:
            y_obs_a = np.asarray(y_obs_raw, dtype=float)
            y_prd_a = np.asarray(y_prd_raw, dtype=float)
            valid_3 = (
                len(y_obs_a) > 0
                and len(y_obs_a) == len(y_prd_a)
            )
            if valid_3:
                fin = np.isfinite(y_obs_a) & np.isfinite(y_prd_a)
                y_obs = y_obs_a[fin]
                y_prd = y_prd_a[fin]
            else:
                y_obs = np.zeros(0)
                y_prd = np.zeros(0)

            if len(y_obs) > 0:
                res = y_prd - y_obs
                rmse_val = float(np.sqrt(np.mean(res ** 2)))
                ss_tot = float(np.sum((y_obs - np.mean(y_obs)) ** 2))
                r2_val = 1.0 - float(np.sum(res ** 2)) / ss_tot if ss_tot > 1e-12 else float("nan")
                ax1.scatter(y_obs, y_prd, alpha=0.6, s=22, color="#1f77b4", label=f"Holdout Transects (N={len(y_obs)})")
                lim = max(10.0, float(np.max(np.abs(np.concatenate([y_obs, y_prd])))) * 1.1)
                ax1.plot([-lim, lim], [-lim, lim], "r--", lw=1.5, label="1:1 Agreement")
                ax1.fill_between(
                    [-lim, lim], [-lim - rmse_val, lim - rmse_val], [-lim + rmse_val, lim + rmse_val],
                    color="#d62728", alpha=0.10, label=f"±1 RMSE ({rmse_val:.1f} m)",
                )
                r2_txt = f"{r2_val:+.3f}" if math.isfinite(r2_val) else "N/A"
                ax1.set_title(f"(A) Holdout Observed vs. Predicted Shift (R² = {r2_txt})")
                ax1.set_xlabel("Observed Centerline Displacement (m)")
                ax1.set_ylabel("Predicted Centerline Displacement (m)")
                ax1.grid(True, ls="--", alpha=0.4)
                ax1.legend(fontsize=8)

                ax2.hist(res, bins=min(30, max(8, len(res) // 5)), color="#3498db", edgecolor="black", alpha=0.75)
                ax2.axvline(0.0, color="k", ls=":", lw=1.2)
                mean_r = float(np.mean(res))
                std_r = float(np.std(res))
                skew_r = float(stats.skew(res)) if (len(res) > 2 and std_r > 1e-12) else float("nan")
                lag1 = float("nan")
                if len(res) >= 4 and np.std(res[:-1]) > 1e-12 and np.std(res[1:]) > 1e-12:
                    lag1 = float(np.corrcoef(res[:-1], res[1:])[0, 1])
                diag_lines = [f"Bias μ = {mean_r:.1f} m", f"σ = {std_r:.1f} m"]
                if math.isfinite(skew_r):
                    diag_lines.append(f"Skew = {skew_r:+.2f}")
                if math.isfinite(lag1):
                    diag_lines.append(f"Lag-1 r = {lag1:+.2f}")
                if 3 <= len(res) <= 5000 and std_r > 1e-12:
                    try:
                        _, p_sh = stats.shapiro(res)
                        diag_lines.append(f"Shapiro p = {p_sh:.3f}")
                    except Exception:
                        pass
                ax2.text(
                    0.97, 0.95, "\n".join(diag_lines),
                    transform=ax2.transAxes, ha="right", va="top", fontsize=8,
                    bbox={"boxstyle": "round,pad=0.35", "facecolor": "white", "edgecolor": "#cccccc", "alpha": 0.9},
                )
                ax2.set_title("(B) Holdout Residual Diagnostics")
                ax2.set_xlabel("Residual [Pred − Obs] (m)")
                ax2.set_ylabel("Count")
                ax2.grid(True, ls="--", alpha=0.4)
            else:
                _render_unavailable(ax1, "(A) Holdout Observed vs. Predicted Shift", "Data Unavailable\n(No finite holdout arrays provided)")
                _render_unavailable(ax2, "(B) Holdout Residual Diagnostics", "Data Unavailable\n(No finite holdout arrays provided)")
            plt.tight_layout()
            fig.savefig(f3, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig3"] = f3

        # Figure 4: Projected PI Half-Width + Measured Multi-Horizon Rolling-Origin RMSE Overlay
        f4 = os.path.join(out_figures_dir, "04_multi_horizon_error_scaling_profile.png")
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5))
        try:
            if not h_df.empty and "Horizon_dt" in h_df.columns:
                dt_arr = pd.to_numeric(h_df["Horizon_dt"], errors="coerce").to_numpy(dtype=float)
                rmse_arr = pd.to_numeric(h_df["RMSE_m"], errors="coerce").to_numpy(dtype=float)
                ax1.plot(dt_arr, rmse_arr, "o-", color="#2980b9", lw=2.0, label=f"Projected PI Half-Width ({u_lbl})")
                if "Buf_68_m" in h_df.columns:
                    b68_arr = pd.to_numeric(h_df["Buf_68_m"], errors="coerce").to_numpy(dtype=float)
                    ax1.plot(dt_arr, b68_arr, "s--", color="#27ae60", lw=1.5, label=f"68% PI Half-Width ({u_lbl})")
                if not h_cv_df.empty and "Mean_dt_yr" in h_cv_df.columns and "Centerline_RMSE_m" in h_cv_df.columns:
                    cv_dt = pd.to_numeric(h_cv_df["Mean_dt_yr"], errors="coerce").to_numpy(dtype=float)
                    cv_rm = pd.to_numeric(h_cv_df["Centerline_RMSE_m"], errors="coerce").to_numpy(dtype=float)
                    ax1.scatter(cv_dt, cv_rm, marker="D", s=65, color="#e74c3c", zorder=5, label="Measured Rolling-Origin RMSE")
                ax2.bar([str(int(y)) for y in h_df["Year"]], pd.to_numeric(h_df["Buf_95_m"], errors="coerce"), color="#34495e", width=0.5, label="95% PI Corridor")
                ax1.set_title(f"(A) Projected PI Half-Width ({u_lbl})")
                ax1.set_xlabel("Horizon Δt (Years)")
                ax1.set_ylabel("Half-Width / Measured RMSE (m)")
                ax1.grid(True, ls="--", alpha=0.4)
                ax1.legend(fontsize=8)
                ax2.set_title("(B) 95% PI Indicative Corridor Buffers")
                ax2.set_ylabel("Buffer Distance (m)")
                ax2.grid(True, axis="y", ls="--", alpha=0.4)
            else:
                _render_unavailable(ax1, f"(A) Projected PI Half-Width ({u_lbl})", "Data Unavailable\n(No forecast horizons provided)")
                _render_unavailable(ax2, "(B) 95% PI Indicative Corridor Buffers", "Data Unavailable\n(No forecast horizons provided)")
            plt.tight_layout()
            fig.savefig(f4, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig4"] = f4

        # Figure 5: XAI Permutation Feature Importance (NEGATIVE importances preserved!)
        f5 = os.path.join(out_figures_dir, "05_xai_feature_importance_ranking.png")
        fig, ax = plt.subplots(figsize=(9.5, 5.8))
        try:
            feats = exp_data.get("Part5_XAI_Top_Features", [])
            if fi_df is not None and not fi_df.empty and "Feature" in fi_df.columns:
                top = fi_df.head(15).sort_values("Importance_Mean", ascending=True)
                imp_vals = pd.to_numeric(top["Importance_Mean"], errors="coerce").to_numpy(dtype=float)
                xerr = pd.to_numeric(top["Importance_Std"], errors="coerce").to_numpy(dtype=float) if "Importance_Std" in top.columns else None
                bar_colors = ["#1f77b4" if v >= 0.0 else "#d62728" for v in imp_vals]
                ax.barh(top["Feature"], imp_vals, xerr=xerr, color=bar_colors, capsize=3)
                ax.axvline(0.0, color="k", lw=0.9, ls="--")
                ax.set_xlabel("Permutation Importance (Holdout MSE Increase; < 0 degrades generalization)")
                ax.set_title("Explainable AI: Causal Permutation Feature Importance Ranking")
                ax.grid(True, axis="x", ls="--", alpha=0.4)
            elif feats:
                df_f = pd.DataFrame(feats)
                imp_col = "Importance" if "Importance" in df_f.columns else "Importance_Mean"
                df_f = df_f.sort_values(imp_col, ascending=True)
                imp_vals = pd.to_numeric(df_f[imp_col], errors="coerce").to_numpy(dtype=float)
                bar_colors = ["#1f77b4" if v >= 0.0 else "#d62728" for v in imp_vals]
                ax.barh(df_f["Feature"], imp_vals, color=bar_colors)
                ax.axvline(0.0, color="k", lw=0.9, ls="--")
                ax.set_title("Morphodynamic Feature Importance Ranking")
                ax.grid(True, axis="x", ls="--", alpha=0.4)
            else:
                _render_unavailable(ax, "Explainable AI: Permutation Feature Importance Ranking", "Data Unavailable\n(No permutation importance results provided)")
            plt.tight_layout()
            fig.savefig(f5, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig5"] = f5

        # Figure 6: Hickin-Nanson Relationship (honest meandering reference + M/W + N_excluded)
        f6 = os.path.join(out_figures_dir, "06_hickin_nanson_fluid_dynamics_discovery.png")
        fig, ax = plt.subplots(figsize=(9.8, 5.2))
        try:
            plotted_f6 = False
            if transects_df is not None and "Hickin_Rc_W" in transects_df.columns and "Vel_C_m_yr" in transects_df.columns:
                raw_n = len(transects_df)
                use_cols = ["Hickin_Rc_W", "Vel_C_m_yr"]
                w_col_f6 = next((c for c in ("Normal_Wetted_Width_m", "W_curr_m", "Mean_Width_m") if c in transects_df.columns), None)
                if w_col_f6:
                    use_cols.append(w_col_f6)
                sub = transects_df[use_cols].apply(pd.to_numeric, errors="coerce").dropna()
                sub = sub[(sub["Hickin_Rc_W"] >= 0.0) & (sub["Hickin_Rc_W"] <= 15.0)]
                if w_col_f6:
                    sub = sub[sub[w_col_f6] > 1e-3]
                n_excl = max(0, raw_n - len(sub))
                if not sub.empty:
                    if w_col_f6:
                        y_vals = sub["Vel_C_m_yr"].abs() / sub[w_col_f6]
                        y_lbl = "Normalized Migration Rate |M| / W (yr⁻¹)"
                    else:
                        y_vals = sub["Vel_C_m_yr"].abs()
                        y_lbl = "|Lateral Velocity| (m/yr)"
                    ax.scatter(
                        sub["Hickin_Rc_W"], y_vals,
                        alpha=0.6, s=22, color="#c0392b",
                        label=f"Observed Transects (N={len(sub)}, N_excluded={n_excl})",
                    )
                    h_min, h_max = _get_hickin_peak_band()
                    ax.axvspan(
                        h_min, h_max, color="#e74c3c", alpha=0.12,
                        label=(
                            f"Meandering reference band ({h_min:g}–{h_max:g}; Hickin & Nanson, 1984)\n"
                            "non-diagnostic for braided/confined reaches"
                        ),
                    )
                    ax.set_title(f"Curvature Ratio (Rc/W) vs. Migration Magnitude (N_excluded={n_excl})")
                    ax.set_xlabel("Rc / W (dimensionless)")
                    ax.set_ylabel(y_lbl)
                    ax.grid(True, ls="--", alpha=0.4)
                    ax.legend(fontsize=8)
                    plotted_f6 = True
            if not plotted_f6:
                _render_unavailable(
                    ax,
                    "Curvature Ratio (Rc/W) vs. Migration Magnitude",
                    "Data Unavailable\n(No Hickin_Rc_W / Vel_C_m_yr data provided)",
                )
            plt.tight_layout()
            fig.savefig(f6, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig6"] = f6

        # Figure 7: Along-Reach Holdout Absolute Error (river-km x-axis when available)
        f7 = os.path.join(out_figures_dir, "07_spatial_reach_error_distribution.png")
        fig, ax = plt.subplots(figsize=(11, 4.8))
        try:
            y_obs_a = np.asarray(y_obs_raw, dtype=float)
            y_prd_a = np.asarray(y_prd_raw, dtype=float)
            tids_h = np.asarray(tids_raw, dtype=float)
            if (
                len(y_obs_a) > 0
                and len(y_obs_a) == len(y_prd_a)
                and len(tids_h) == len(y_obs_a)
            ):
                fin = np.isfinite(y_obs_a) & np.isfinite(y_prd_a) & np.isfinite(tids_h)
                if np.any(fin):
                    abs_err = np.abs(y_prd_a[fin] - y_obs_a[fin])
                    order = np.argsort(tids_h[fin])
                    t_ord = tids_h[fin][order].astype(int)
                    e_ord = abs_err[order]
                    x_vals, x_lbl = _compute_river_km_axis(t_ord, transects_df)
                    ax.plot(x_vals, e_ord, color="#2980b9", lw=1.2, label="Holdout |Pred − Obs| Error (m)")
                    if len(e_ord) >= 5:
                        win = min(15, max(3, len(e_ord) // 5))
                        roll = pd.Series(e_ord).rolling(win, center=True, min_periods=1).mean().to_numpy()
                        ax.plot(x_vals, roll, color="#e74c3c", lw=2.0, label=f"{win}-Transect Moving Average")
                    # Real PI95 exceedance when PI95 half-widths exist; honest fallback label otherwise
                    pi95_arr: Optional[np.ndarray] = None
                    if pi95_halfwidths is not None:
                        if np.ndim(pi95_halfwidths) == 0:
                            pv = float(pi95_halfwidths)
                            if math.isfinite(pv) and pv > 0.0:
                                pi95_arr = np.full(len(e_ord), pv, dtype=float)
                        else:
                            raw_pi = np.asarray(pi95_halfwidths, dtype=float)
                            if len(raw_pi) == len(y_obs_a):
                                cand_pi = raw_pi[fin][order]
                                if np.any(np.isfinite(cand_pi) & (cand_pi > 0.0)):
                                    pi95_arr = cand_pi
                    if pi95_arr is None and forecast_result is not None:
                        fr_pi = getattr(forecast_result, "holdout_pi95_hw", None)
                        if fr_pi is not None and len(fr_pi) == len(y_obs_a):
                            cand_pi = np.asarray(fr_pi, dtype=float)[fin][order]
                            if np.any(np.isfinite(cand_pi) & (cand_pi > 0.0)):
                                pi95_arr = cand_pi
                    if pi95_arr is None and diag is not None:
                        dg_pi = diag.get("holdout_pi95_hw")
                        if dg_pi is not None and len(dg_pi) == len(y_obs_a):
                            cand_pi = np.asarray(dg_pi, dtype=float)[fin][order]
                            if np.any(np.isfinite(cand_pi) & (cand_pi > 0.0)):
                                pi95_arr = cand_pi
                    if pi95_arr is None and not h_df.empty and "Buf_95_m" in h_df.columns:
                        b95_vals = pd.to_numeric(h_df["Buf_95_m"], errors="coerce").dropna().to_numpy(dtype=float)
                        b95_vals = b95_vals[np.isfinite(b95_vals) & (b95_vals > 0.0)]
                        if len(b95_vals) > 0:
                            pi95_arr = np.full(len(e_ord), float(b95_vals[0]), dtype=float)

                    if pi95_arr is not None:
                        valid_pi = np.isfinite(pi95_arr) & (pi95_arr > 0.0)
                        ax.plot(x_vals[valid_pi], pi95_arr[valid_pi], color="#8e44ad", ls="--", lw=1.4, label="PI95 Half-Width")
                        exc = valid_pi & (e_ord > pi95_arr)
                        n_valid_pi = int(np.sum(valid_pi))
                        n_exc = int(np.sum(exc))
                        cov_pct = (100.0 * (n_valid_pi - n_exc) / float(n_valid_pi)) if n_valid_pi > 0 else float("nan")
                        if np.any(exc):
                            ax.scatter(
                                x_vals[exc], e_ord[exc], color="#c0392b", s=18, zorder=4,
                                label=f"PI95 Exceedance ({n_exc}/{n_valid_pi}; emp. cov {cov_pct:.1f}%)",
                            )
                    else:
                        p90 = float(np.percentile(e_ord, 90))
                        exc = e_ord >= p90
                        if np.any(exc):
                            ax.scatter(
                                x_vals[exc], e_ord[exc], color="#c0392b", s=18, zorder=4,
                                label=f"Top-10% Spatial Residual (≥ P90 = {p90:.1f} m; no PI95)",
                            )
                    ax.legend(fontsize=8)
                    ax.set_title("Along-Reach Holdout Absolute Prediction Error")
                    ax.set_xlabel(x_lbl)
                    ax.set_ylabel("Absolute Error (m)")
                    ax.grid(True, ls="--", alpha=0.4)
                else:
                    _render_unavailable(ax, "Along-Reach Holdout Absolute Prediction Error", "Data Unavailable\n(No finite holdout residual profile)")
            else:
                _render_unavailable(ax, "Along-Reach Holdout Absolute Prediction Error", "Data Unavailable\n(No holdout residual profile provided)")
            plt.tight_layout()
            fig.savefig(f7, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig7"] = f7

        # Figure 8: Spatio-Temporal Blocked CV with Zero-Change Persistence & Fold Spread Bars
        f8 = os.path.join(out_figures_dir, "08_spatial_context_reach_ablation.png")
        fig, ax = plt.subplots(figsize=(9.8, 5.2))
        try:
            scenarios = exp_data.get("Part2_Spatial_Context_Ablation", [])
            plotted_f8 = False
            if cv_df is not None and not cv_df.empty and "CV_Axis" in cv_df.columns:
                grp = cv_df.groupby("CV_Axis", as_index=False).agg(
                    mean_rmse=("Centerline_RMSE_m", "mean"),
                    std_rmse=("Centerline_RMSE_m", "std"),
                )
                x = np.arange(len(grp))
                stds = grp["std_rmse"].fillna(0.0).to_numpy(dtype=float)
                if "ZeroChange_RMSE_m" in cv_df.columns:
                    z_grp = cv_df.groupby("CV_Axis", as_index=False)["ZeroChange_RMSE_m"].mean()
                    w = 0.36
                    ax.bar(x - w / 2, grp["mean_rmse"], w, yerr=stds, capsize=4, color="#2980b9", label="Selected Model (Mean ± 1 SD)")
                    ax.bar(x + w / 2, z_grp["ZeroChange_RMSE_m"], w, color="#95a5a6", label="Zero-Change Persistence Baseline")
                    ax.legend(fontsize=8)
                else:
                    ax.bar(x, grp["mean_rmse"], 0.5, yerr=stds, capsize=4, color=["#2980b9", "#27ae60", "#e67e22"][: len(grp)])
                ax.set_xticks(x)
                ax.set_xticklabels(grp["CV_Axis"], rotation=12, ha="right", fontsize=9)
                ax.set_ylabel("Centerline RMSE (m)")
                ax.set_title("Spatio-Temporal Blocked CV vs. Zero-Change Baseline (Mean ± SD)")
                ax.grid(True, axis="y", ls="--", alpha=0.4)
                plotted_f8 = True
            elif scenarios:
                df_s = pd.DataFrame(scenarios)
                ax.bar(range(len(df_s)), pd.to_numeric(df_s["Centerline_RMSE_m"], errors="coerce"), color="#27ae60")
                ax.set_ylabel("Centerline RMSE (m)")
                ax.set_title("Spatial Context Reach Window Ablation")
                ax.grid(True, ls="--", alpha=0.4)
                plotted_f8 = True
            if not plotted_f8:
                _render_unavailable(
                    ax,
                    "Spatio-Temporal Blocked Cross-Validation Performance",
                    "Data Unavailable\n(No spatial CV or ablation data provided)",
                )
            plt.tight_layout()
            fig.savefig(f8, dpi=300, bbox_inches="tight")
        finally:
            plt.close(fig)
        out_paths["fig8"] = f8

    logger.info("Tool 3.2 generate_insight_plots complete: %d figures saved to %s", len(out_paths), out_figures_dir)
    return out_paths
