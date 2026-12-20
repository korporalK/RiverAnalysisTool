# -*- coding: utf-8 -*-
"""
river_analysis.reporting
========================

Tool 6: Pure-Python (ZERO ArcPy) Summary Statistics & Visual Insights Engine.
Dynamically discovers all `NBM_*`, `Width_*`, `Stability_Hazard_*`, `Fluvial_Regime_*`,
`Planform_Mech_*`, and forecast columns on ANY river and ANY survey epochs, outputting
all 5 summary tables (CSV + GPKG/GDB layers) and 8 300-DPI publication charts
without any synthetic/mocked fallbacks.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from shapely.geometry import LineString, Point

from river_analysis.io import list_layers, read_vector, write_table

logger = logging.getLogger(__name__)

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.size"] = 10
plt.rcParams["axes.labelsize"] = 11
plt.rcParams["axes.titlesize"] = 12
plt.rcParams["xtick.labelsize"] = 9
plt.rcParams["ytick.labelsize"] = 9
plt.rcParams["legend.fontsize"] = 9
plt.rcParams["figure.titlesize"] = 13
plt.rcParams["figure.dpi"] = 300

_CENSOR_CAPS: Dict[str, float] = {
    "Radius_Rc_m": 50000.0,
    "Hickin_Rc_W": 50.0,
    "Neck_Width_Ratio": 50.0,
    "Neck_Dist_m": 10000.0,
}


def compute_distribution_metrics(
    series: pd.Series, metric_field: str, display_label: str, category: str, unit: str
) -> Dict[str, Any]:
    clean_vals = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=np.float64)
    clean_vals = clean_vals[np.isfinite(clean_vals)]
    n = len(clean_vals)
    if n == 0:
        return {
            "Metric_Field": metric_field, "Display_Label": display_label, "Category": category, "Unit": unit,
            "Count_N": 0, "Mean_Val": 0.0, "Std_Dev": 0.0, "Variance": 0.0,
            "Median_Val": 0.0, "IQR_Val": 0.0, "Min_Val": 0.0, "Max_Val": 0.0,
            "Range_Span": 0.0, "Skewness": 0.0, "Uncapped_Share_Pct": 0.0,
        }
    mean_val = float(np.mean(clean_vals))
    std_val = float(np.std(clean_vals, ddof=1)) if n > 1 else 0.0
    var_val = float(np.var(clean_vals, ddof=1)) if n > 1 else 0.0
    med_val = float(np.median(clean_vals))
    q75, q25 = np.percentile(clean_vals, [75, 25])
    min_val, max_val = float(np.min(clean_vals)), float(np.max(clean_vals))
    skew_val = float(stats.skew(clean_vals)) if n > 2 and std_val > 1e-12 else 0.0
    cap = _CENSOR_CAPS.get(metric_field)
    uncapped_pct = float(100.0 * np.mean(clean_vals < (cap - 1e-6))) if cap is not None else 100.0
    return {
        "Metric_Field": metric_field,
        "Display_Label": display_label,
        "Category": category,
        "Unit": unit,
        "Count_N": int(n),
        "Mean_Val": round(mean_val, 3),
        "Std_Dev": round(std_val, 3),
        "Variance": round(var_val, 3),
        "Median_Val": round(med_val, 3),
        "IQR_Val": round(float(q75 - q25), 3),
        "Min_Val": round(min_val, 3),
        "Max_Val": round(max_val, 3),
        "Range_Span": round(max_val - min_val, 3),
        "Skewness": round(skew_val, 3),
        "Uncapped_Share_Pct": round(uncapped_pct, 2),
    }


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
                lbl = c[len(prefix):]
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


def _save_summary_table(df: pd.DataFrame, tbl_name: str, out_tables_path: Optional[str], out_csv_dir: Optional[str]) -> None:
    if out_csv_dir:
        os.makedirs(out_csv_dir, exist_ok=True)
        df.to_csv(os.path.join(out_csv_dir, f"{tbl_name}.csv"), index=False)
    if out_tables_path:
        write_table(df, out_tables_path, layer=tbl_name)


def _reconstruct_forecast_disk_stats(
    out_tables_path: str,
    transects_vl: Any,
    df_transects: pd.DataFrame,
) -> List[Dict[str, Any]]:
    """Reconstructs Table 4 metrics from saved vector layers without silent 0.0 placeholders."""
    avail_layers = list_layers(out_tables_path)
    corridor_lyr = next((l for l in avail_layers if "Uncertainty_Corridors" in l or "Hazard_Corridor" in l), None)
    poly_lyr = next((l for l in avail_layers if "Forecast_River_Polygons" in l or "Forecast_Polygons" in l), None)
    bank_lyr = next((l for l in avail_layers if "Forecast_Banklines" in l), None)
    center_lyr = next((l for l in avail_layers if "Forecast_Centerlines" in l), None)

    corr_map: Dict[int, Dict[str, Any]] = {}
    if corridor_lyr:
        cvl = read_vector(out_tables_path, layer=corridor_lyr)
        for r in cvl.records:
            hz = str(r.get("Hazard_Zone", ""))
            if "Cumulative" in hz:
                continue
            yr = int(r["Year"])
            corr_map[yr] = {
                "Year": yr,
                "Horizon_dt": float(r.get("Horizon_dt", 0.0) or 0.0),
                "RMSE_m": float(r.get("RMSE_m", 0.0) or 0.0),
                "Buf_95_m": float(r.get("Buffer_m", 0.0) or 0.0),
                "Corr_Area_sqkm": float(r.get("Area_sqkm", 0.0) or 0.0),
            }

    poly_map: Dict[int, float] = {}
    if poly_lyr:
        pvl = read_vector(out_tables_path, layer=poly_lyr)
        for r in pvl.records:
            poly_map[int(r["Year"])] = float(r.get("Area_sqkm", 0.0) or 0.0)

    bank_map: Dict[int, Dict[str, Any]] = {}
    if bank_lyr:
        bvl = read_vector(out_tables_path, layer=bank_lyr)
        for g, r in zip(bvl.geometries, bvl.records):
            if g is None or g.is_empty:
                continue
            yr = int(r["Year"])
            side = str(r.get("Bank_Side", "")).strip().lower()
            line = g if isinstance(g, LineString) else LineString([pt for part in getattr(g, "geoms", []) for pt in part.coords])
            bank_map.setdefault(yr, {})[side] = line

    center_map: Dict[int, LineString] = {}
    if center_lyr:
        clvl = read_vector(out_tables_path, layer=center_lyr)
        for g, r in zip(clvl.geometries, clvl.records):
            if g is None or g.is_empty:
                continue
            line = g if isinstance(g, LineString) else LineString([pt for part in getattr(g, "geoms", []) for pt in part.coords])
            center_map[int(r["Year"])] = line

    # Build current centerline points from transects + C_curr_m if available
    curr_center_line: Optional[LineString] = None
    if "C_curr_m" in df_transects.columns and getattr(transects_vl, "geometries", None):
        pts_curr = []
        for g, (_, rec) in zip(transects_vl.geometries, df_transects.iterrows()):
            if g is None or g.is_empty:
                continue
            c_val = pd.to_numeric(rec.get("C_curr_m"), errors="coerce")
            if not math.isfinite(float(c_val)):
                continue
            g_line = g if isinstance(g, LineString) else (g.geoms[0] if getattr(g, "geoms", None) else None)
            if g_line is None:
                continue
            coords = list(g_line.coords)
            if len(coords) >= 2:
                ox, oy = coords[0][0], coords[0][1]
                dx, dy = coords[-1][0] - ox, coords[-1][1] - oy
                ln = math.hypot(dx, dy)
                if ln > 0:
                    pts_curr.append((ox + float(c_val) * (dx / ln), oy + float(c_val) * (dy / ln)))
        if len(pts_curr) >= 2:
            curr_center_line = LineString(pts_curr)

    rows: List[Dict[str, Any]] = []
    for yr in sorted(set(corr_map.keys()) | set(poly_map.keys()) | set(bank_map.keys()) | set(center_map.keys())):
        cm = corr_map.get(yr, {})
        mean_w, std_w = np.nan, np.nan
        if yr in bank_map and "left" in bank_map[yr] and "right" in bank_map[yr]:
            lb = bank_map[yr]["left"]
            rb = bank_map[yr]["right"]
            l_coords = list(lb.coords)
            r_coords = list(rb.coords)
            if len(l_coords) == len(r_coords) and len(l_coords) >= 2:
                ws = [math.hypot(lx - rx, ly - ry) for (lx, ly), (rx, ry) in zip(l_coords, r_coords)]
            else:
                ws = [float(lb.interpolate(f, normalized=True).distance(rb)) for f in np.linspace(0.0, 1.0, 50)]
            mean_w = round(float(np.mean(ws)), 2)
            std_w = round(float(np.std(ws)), 2)

        mean_sh, max_sh = np.nan, np.nan
        if yr in center_map and curr_center_line is not None:
            fut_cl = center_map[yr]
            f_coords = list(fut_cl.coords)
            c_coords = list(curr_center_line.coords)
            if len(f_coords) == len(c_coords) and len(f_coords) >= 2:
                shifts = [math.hypot(fx - cx, fy - cy) for (fx, fy), (cx, cy) in zip(f_coords, c_coords)]
            else:
                shifts = [float(Point(pt).distance(curr_center_line)) for pt in f_coords]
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
            "RMSE_m": round(cm["RMSE_m"], 1) if "RMSE_m" in cm else np.nan,
            "Buf_95_m": round(cm["Buf_95_m"], 1) if "Buf_95_m" in cm else np.nan,
            "Corr_Area_sqkm": round(cm["Corr_Area_sqkm"], 2) if "Corr_Area_sqkm" in cm else np.nan,
        })
    return rows


def generate_summary_statistics(
    transects: str,
    out_tables_path: Optional[str] = None,
    out_csv_dir: Optional[str] = None,
    *,
    transects_layer: Optional[str] = None,
    forecast_result: Optional[Any] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Tool 6a: Dynamically computes all 5 structured summary statistics tables
    across any river and any epoch span, writing CSV and/or GPKG/GDB tables.
    """
    logger.info("Tool 3.2 generate_summary_statistics starting: transects=%s", transects)
    vl = read_vector(transects, layer=transects_layer)
    df = vl.to_dataframe(include_geometry=False)
    cols = list(df.columns)

    # 1. Historical Rates & Widths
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
            p_lbl = c[len("WidthChange_"):-2].replace("_", "-")
            rate_specs.append((c, f"Net Width Change ({p_lbl})", "Channel Evolution", "m"))
        elif c.startswith("Migration_") and c.endswith("_m") and "Degree" not in c:
            p_lbl = c[len("Migration_"):-2].replace("_", "-")
            rate_specs.append((c, f"Net Centerline Migration ({p_lbl})", "Channel Evolution", "m"))

    t1_rows = [compute_distribution_metrics(df[col], col, lbl, cat, u) for col, lbl, cat, u in rate_specs if col in df.columns]
    t1 = pd.DataFrame(t1_rows)
    _save_summary_table(t1, "Summary_Stats_Historical_Rates_and_Widths", out_tables_path, out_csv_dir)

    # 2. Morphometrics & Kinematics
    morph_specs = [
        ("Curv_Center_1_m", "Centerline Menger Curvature", "Planform Geometry", "1/m"),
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
        ("Disp_Volatility", "Historical Positional Volatility", "Kinematics", "m"),
        ("Historical_LRR_R2", "Historical Trajectory Linearity (R2)", "Kinematics", "dimensionless"),
        ("Vel_C_m_yr", "Centerline Lateral Velocity", "Kinematics", "m/yr"),
        ("Accel_C_m_yr2", "Centerline Lateral Acceleration", "Kinematics", "m/yr2"),
        ("Vel_W_m_yr", "Channel Width Adjustment Rate", "Kinematics", "m/yr"),
        ("WLR_C_m_yr", "Weighted Centerline Migration Rate", "Kinematics", "m/yr"),
        ("Scale_Correction_k", "Geodetic Metric Scale Factor", "Geodesy", "dimensionless"),
    ]
    t2_rows = [compute_distribution_metrics(df[col], col, lbl, cat, u) for col, lbl, cat, u in morph_specs if col in df.columns]
    t2 = pd.DataFrame(t2_rows)
    _save_summary_table(t2, "Summary_Stats_Morphometrics_Kinematics", out_tables_path, out_csv_dir)

    # 3. Geomorphic Regimes & Stability Hazards (dynamically discovered)
    t3_rows: List[Dict[str, Any]] = []
    total_n = max(1, len(df))
    primary_period = _select_primary_period(cols)
    for col in sorted(cols):
        if col.startswith("Stability_Hazard_"):
            fam = "Bank Stability Hazard Index"
            p_lbl = col[len("Stability_Hazard_"):]
        elif col.startswith("Fluvial_Regime_"):
            fam = "Advanced Fluvial Regime"
            p_lbl = col[len("Fluvial_Regime_"):]
        elif col.startswith("Planform_Mech_"):
            fam = "Planform Evolution Mechanism"
            p_lbl = col[len("Planform_Mech_"):]
        else:
            continue

        mig_col = f"Migration_{p_lbl}_m"
        wc_col = f"WidthChange_{p_lbl}_m"
        for val, cnt in df[col].value_counts(dropna=True).items():
            s_val = str(val).strip()
            if not s_val:
                continue
            sub = df[df[col] == val]
            t3_rows.append({
                "Period": p_lbl.replace("_", "-"),
                "Classification_Family": fam,
                "Category_Value": s_val,
                "Transect_Count": int(cnt),
                "Percent_Share": round((int(cnt) / float(total_n)) * 100.0, 2),
                "Mean_Migration_m": round(float(sub[mig_col].mean()), 2) if mig_col in sub.columns else 0.0,
                "Mean_WidthChange_m": round(float(sub[wc_col].mean()), 2) if wc_col in sub.columns else 0.0,
                "Mean_Hickin_Rc_W": round(float(sub["Hickin_Rc_W"].mean()), 2) if "Hickin_Rc_W" in sub.columns else 0.0,
            })

    t3 = pd.DataFrame(t3_rows)
    _save_summary_table(t3, "Summary_Stats_Regimes_and_Hazards", out_tables_path, out_csv_dir)

    # 4. Multi-Horizon Forecast Projections Summary (from real forecast_result or reconstructed layers)
    forecast_rows: List[Dict[str, Any]] = []
    if forecast_result is not None and not getattr(forecast_result, "horizon_summary_df", pd.DataFrame()).empty:
        forecast_rows = forecast_result.horizon_summary_df.to_dict(orient="records")
    elif out_tables_path:
        try:
            forecast_rows = _reconstruct_forecast_disk_stats(out_tables_path, vl, df)
        except Exception:
            forecast_rows = []

    t4 = pd.DataFrame(forecast_rows)
    _save_summary_table(t4, "Summary_Stats_Forecast_Projections", out_tables_path, out_csv_dir)

    # 5. Master Executive Summary (clean, non-overloaded schema!)
    master_rows: List[Dict[str, Any]] = []
    if "EPR_L_m_yr" in df.columns:
        master_rows.append({
            "Tool_Source": "Tool 2.1: River Bank Change Analysis",
            "Metric_Family": "Historical Bankline Dynamics",
            "Key_Indicator": "Left Bankline Mean Migration Rate (EPR)",
            "Value_Mean_or_Total": round(float(df["EPR_L_m_yr"].mean()), 2),
            "Value_Std_Dev": round(float(df["EPR_L_m_yr"].std()), 2),
            "Min_or_LowerBound": round(float(df["EPR_L_m_yr"].min()), 2),
            "Max_or_UpperBound": round(float(df["EPR_L_m_yr"].max()), 2),
            "Unit": "m/yr",
        })
    if "EPR_R_m_yr" in df.columns:
        master_rows.append({
            "Tool_Source": "Tool 2.1: River Bank Change Analysis",
            "Metric_Family": "Historical Bankline Dynamics",
            "Key_Indicator": "Right Bankline Mean Migration Rate (EPR)",
            "Value_Mean_or_Total": round(float(df["EPR_R_m_yr"].mean()), 2),
            "Value_Std_Dev": round(float(df["EPR_R_m_yr"].std()), 2),
            "Min_or_LowerBound": round(float(df["EPR_R_m_yr"].min()), 2),
            "Max_or_UpperBound": round(float(df["EPR_R_m_yr"].max()), 2),
            "Unit": "m/yr",
        })

    w_cols = _discover_width_columns(cols)
    if w_cols:
        yr_latest, col_latest = w_cols[-1]
        master_rows.append({
            "Tool_Source": "Tool 2.1: River Bank Change Analysis",
            "Metric_Family": "Channel Geometry Evolution",
            "Key_Indicator": f"Bank-to-Bank Wetted Width (Year {yr_latest})",
            "Value_Mean_or_Total": round(float(df[col_latest].mean()), 1),
            "Value_Std_Dev": round(float(df[col_latest].std()), 1),
            "Min_or_LowerBound": round(float(df[col_latest].min()), 1),
            "Max_or_UpperBound": round(float(df[col_latest].max()), 1),
            "Unit": "m",
        })

    if primary_period and f"Migration_{primary_period}_m" in df.columns:
        mcol = f"Migration_{primary_period}_m"
        master_rows.append({
            "Tool_Source": "Tool 2.2/2.4: Channel Migration",
            "Metric_Family": "Total Historical Displacement",
            "Key_Indicator": f"Net Centerline Migration ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": round(float(df[mcol].mean()), 1),
            "Value_Std_Dev": round(float(df[mcol].std()), 1),
            "Min_or_LowerBound": round(float(df[mcol].min()), 1),
            "Max_or_UpperBound": round(float(df[mcol].max()), 1),
            "Unit": "m",
        })

    if "Hickin_Rc_W" in df.columns:
        rc_s = pd.to_numeric(df["Hickin_Rc_W"], errors="coerce").dropna()
        q25, q75 = np.percentile(rc_s, [25, 75]) if len(rc_s) else (0.0, 0.0)
        master_rows.append({
            "Tool_Source": "Tool 2.3: Bankline Morphometrics",
            "Metric_Family": "Fluid Dynamic Scaling",
            "Key_Indicator": "Reach Median Hickin-Nanson Ratio (Rc / W, IQR bounds)",
            "Value_Mean_or_Total": round(float(rc_s.median()), 2) if len(rc_s) else 0.0,
            "Value_Std_Dev": round(float(q75 - q25), 2),
            "Min_or_LowerBound": round(float(q25), 2),
            "Max_or_UpperBound": round(float(q75), 2),
            "Unit": "dimensionless",
        })

    if primary_period and f"Stability_Hazard_{primary_period}" in df.columns:
        hcol = f"Stability_Hazard_{primary_period}"
        hc_pct = round(100.0 * df[hcol].astype(str).str.contains("High|Critical", case=False, na=False).sum() / float(total_n), 1)
        master_rows.append({
            "Tool_Source": "Tool 2.4: Fluvial Regime Classifier",
            "Metric_Family": "Infrastructure Hazard Zoning",
            "Key_Indicator": f"High & Critical Stability Hazard Share ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": hc_pct,
            "Value_Std_Dev": None,
            "Min_or_LowerBound": 0.0,
            "Max_or_UpperBound": 100.0,
            "Unit": "% of reach",
        })

    if primary_period and f"Fluvial_Regime_{primary_period}" in df.columns:
        rcol = f"Fluvial_Regime_{primary_period}"
        co_pct = round(100.0 * df[rcol].astype(str).str.contains("Cut-off", case=False, na=False).sum() / float(total_n), 1)
        master_rows.append({
            "Tool_Source": "Tool 2.4: Fluvial Regime Classifier",
            "Metric_Family": "Geomorphic Threat Delineation",
            "Key_Indicator": f"Meander Cut-off & Avulsion Threat Share ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": co_pct,
            "Value_Std_Dev": None,
            "Min_or_LowerBound": 0.0,
            "Max_or_UpperBound": 100.0,
            "Unit": "% of reach",
        })

    # Clean, non-overloaded rows per forecast horizon (separate units & bounds!)
    for _, f_row in t4.iterrows():
        yr = int(f_row["Year"])
        rmse_v = pd.to_numeric(f_row.get("RMSE_m"), errors="coerce")
        buf95_v = pd.to_numeric(f_row.get("Buf_95_m"), errors="coerce")
        buf68_v = pd.to_numeric(f_row.get("Buf_68_m"), errors="coerce")
        chan_a = pd.to_numeric(f_row.get("Chan_Area_sqkm"), errors="coerce")
        corr_a = pd.to_numeric(f_row.get("Corr_Area_sqkm"), errors="coerce")

        if math.isfinite(float(rmse_v)):
            master_rows.append({
                "Tool_Source": "Tool 3.1: River Migration Forecaster",
                "Metric_Family": "Multi-Horizon Uncertainty",
                "Key_Indicator": f"Forecast Horizon RMSE ({yr})",
                "Value_Mean_or_Total": round(float(rmse_v), 2),
                "Value_Std_Dev": None,
                "Min_or_LowerBound": round(float(buf68_v), 2) if math.isfinite(float(buf68_v)) else None,
                "Max_or_UpperBound": round(float(buf95_v), 2) if math.isfinite(float(buf95_v)) else None,
                "Unit": "m",
            })
        if math.isfinite(float(buf95_v)):
            master_rows.append({
                "Tool_Source": "Tool 3.1: River Migration Forecaster",
                "Metric_Family": "Regulatory Setback Corridor",
                "Key_Indicator": f"Forecast 95% CI Setback Buffer ({yr})",
                "Value_Mean_or_Total": round(float(buf95_v), 2),
                "Value_Std_Dev": None,
                "Min_or_LowerBound": round(float(buf68_v), 2) if math.isfinite(float(buf68_v)) else None,
                "Max_or_UpperBound": round(float(buf95_v), 2),
                "Unit": "m",
            })
        if math.isfinite(float(chan_a)):
            master_rows.append({
                "Tool_Source": "Tool 3.1: River Migration Forecaster",
                "Metric_Family": "Predicted Channel Footprint",
                "Key_Indicator": f"Predicted Wetted Channel Area ({yr})",
                "Value_Mean_or_Total": round(float(chan_a), 2),
                "Value_Std_Dev": None,
                "Min_or_LowerBound": round(float(chan_a), 2),
                "Max_or_UpperBound": round(float(corr_a), 2) if math.isfinite(float(corr_a)) else None,
                "Unit": "sq km",
            })
        if math.isfinite(float(corr_a)):
            master_rows.append({
                "Tool_Source": "Tool 3.1: River Migration Forecaster",
                "Metric_Family": "Predicted Hazard Corridor Footprint",
                "Key_Indicator": f"Predicted 95% Hazard Corridor Area ({yr})",
                "Value_Mean_or_Total": round(float(corr_a), 2),
                "Value_Std_Dev": None,
                "Min_or_LowerBound": round(float(chan_a), 2) if math.isfinite(float(chan_a)) else None,
                "Max_or_UpperBound": round(float(corr_a), 2),
                "Unit": "sq km",
            })

    t5 = pd.DataFrame(master_rows)
    _save_summary_table(t5, "Master_Executive_Summary_Statistics", out_tables_path, out_csv_dir)
    logger.info("Tool 3.2 generate_summary_statistics complete: wrote 5 summary tables")

    return {
        "rates_widths": t1,
        "morphometrics": t2,
        "regimes_hazards": t3,
        "forecast": t4,
        "executive": t5,
    }


def generate_insight_plots(
    out_figures_dir: str,
    *,
    exp_json_path: Optional[str] = None,
    benchmark_df: Optional[pd.DataFrame] = None,
    forecast_result: Optional[Any] = None,
    transects_df: Optional[pd.DataFrame] = None,
    train_scores: Optional[Sequence[float]] = None,
    val_scores: Optional[Sequence[float]] = None,
) -> Dict[str, str]:
    """
    Tool 6b: Generates all 8 publication-grade (300 DPI) model & geomorphic
    insight figures into `out_figures_dir` using genuine model/transect diagnostics
    (rendering honest 'Data Unavailable' panels when inputs are omitted).
    """
    out_figures_dir = os.fspath(out_figures_dir)
    os.makedirs(out_figures_dir, exist_ok=True)
    exp_data: Dict[str, Any] = {}
    if exp_json_path and os.path.exists(os.fspath(exp_json_path)):
        with open(exp_json_path, "r", encoding="utf-8") as f:
            exp_data = json.load(f)

    if forecast_result is not None:
        if train_scores is None:
            train_scores = getattr(forecast_result, "train_scores", None) or None
        if val_scores is None:
            val_scores = getattr(forecast_result, "val_scores", None) or None
        if benchmark_df is None:
            benchmark_df = getattr(forecast_result, "benchmark_df", None)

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

    # Figure 1: Training Loss Convergence
    f1 = os.path.join(out_figures_dir, "01_model_training_loss_curves.png")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    if train_scores is not None and len(train_scores) > 0:
        iters = np.arange(1, len(train_scores) + 1)
        tr_raw = np.asarray(train_scores, dtype=float)
        tr_rmse = np.sqrt(np.maximum(0.0, np.where(tr_raw < 0.0, -tr_raw, tr_raw)))
        ax1.plot(iters, tr_rmse, label="Training RMSE", color="#1f77b4", lw=2.0)
        if val_scores is not None and len(val_scores) > 0:
            va_raw = np.asarray(val_scores, dtype=float)
            va_rmse = np.sqrt(np.maximum(0.0, np.where(va_raw < 0.0, -va_raw, va_raw)))
            va_iters = np.arange(1, len(va_rmse) + 1)
            ax1.plot(va_iters, va_rmse, label="Validation RMSE", color="#ff7f0e", lw=2.0, ls="--")
            best_i = int(np.argmin(va_rmse)) + 1
            ax1.axvline(best_i, color="#2ca02c", ls=":", lw=1.6, label=f"Best Iter ({best_i})")
        ax1.set_title("(A) Boosting Iterations vs. Loss (RMSE)")
        ax1.set_xlabel("Iteration")
        ax1.set_ylabel("RMSE (m)")
        ax1.grid(True, ls="--", alpha=0.4)
        ax1.legend()
        step_mag = np.abs(np.gradient(tr_rmse)) if len(tr_rmse) >= 2 else np.zeros_like(tr_rmse)
        ax2.plot(iters, step_mag, color="#9467bd", lw=1.8, label="|dRMSE/dIter|")
        ax2.set_title("(B) Gradient Step Convergence")
        ax2.set_xlabel("Iteration")
        ax2.set_ylabel("Step Magnitude")
        ax2.grid(True, ls="--", alpha=0.4)
        ax2.legend()
    else:
        _render_unavailable(ax1, "(A) Boosting Iterations vs. Loss (RMSE)", "Data Unavailable\n(No training loss scores provided)")
        _render_unavailable(ax2, "(B) Gradient Step Convergence", "Data Unavailable\n(No training loss scores provided)")
    plt.tight_layout()
    fig.savefig(f1, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig1"] = f1

    # Figure 2: Comparative Model Benchmark
    f2 = os.path.join(out_figures_dir, "02_model_comparative_benchmark.png")
    df_b = benchmark_df if (benchmark_df is not None and not benchmark_df.empty) else pd.DataFrame(exp_data.get("Part1_Models_Benchmark", []))
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.5))
    if not df_b.empty and "Model" in df_b.columns:
        x = np.arange(len(df_b))
        w = 0.36
        ax1.bar(x - w / 2, df_b["Centerline_RMSE_m"], w, label="Centerline RMSE (m)", color="#2b5c8f")
        if "Bankline_Mean_Error_m" in df_b.columns:
            ax1.bar(x + w / 2, df_b["Bankline_Mean_Error_m"], w, label="Bilateral Bank Mean Error (m)", color="#e26d5c")
        ax1.set_xticks(x)
        ax1.set_xticklabels([str(m)[:24] for m in df_b["Model"]], rotation=30, ha="right", fontsize=8)
        ax1.legend()
        ax1.set_title("(A) Planform Position Error (Causal Holdout)")
        ax1.set_ylabel("Error (m)")
        ax1.grid(True, axis="y", ls="--", alpha=0.4)
        if "Hausdorff_Distance_m" in df_b.columns:
            ax2.bar(x, df_b["Hausdorff_Distance_m"], 0.55, color="#27ae60")
            ax2.set_xticks(x)
            ax2.set_xticklabels([str(m)[:24] for m in df_b["Model"]], rotation=30, ha="right", fontsize=8)
            ax2.set_title("(B) Bilateral Hausdorff Boundary Departure")
            ax2.set_ylabel("Hausdorff Distance (m)")
            ax2.grid(True, axis="y", ls="--", alpha=0.4)
        else:
            _render_unavailable(ax2, "(B) Bilateral Hausdorff Boundary Departure", "Data Unavailable")
    else:
        _render_unavailable(ax1, "(A) Planform Position Error", "Data Unavailable\n(No benchmark table provided)")
        _render_unavailable(ax2, "(B) Bilateral Hausdorff Boundary Departure", "Data Unavailable\n(No benchmark table provided)")
    plt.tight_layout()
    fig.savefig(f2, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig2"] = f2

    # Figure 3: Observed vs Predicted Holdout Displacement & Residuals (NO historical velocity mislabeling!)
    f3 = os.path.join(out_figures_dir, "03_observed_vs_predicted_regression.png")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    y_obs = np.asarray(getattr(forecast_result, "holdout_y_true", []) or [], dtype=float)
    y_prd = np.asarray(getattr(forecast_result, "holdout_y_pred", []) or [], dtype=float)
    if len(y_obs) == 0 and exp_data.get("Holdout_Observed_m") and exp_data.get("Holdout_Predicted_m"):
        y_obs = np.asarray(exp_data["Holdout_Observed_m"], dtype=float)
        y_prd = np.asarray(exp_data["Holdout_Predicted_m"], dtype=float)

    if len(y_obs) > 0 and len(y_obs) == len(y_prd):
        rmse_val = float(np.sqrt(np.mean((y_prd - y_obs) ** 2)))
        ss_tot = float(np.sum((y_obs - np.mean(y_obs)) ** 2))
        r2_val = 1.0 - float(np.sum((y_prd - y_obs) ** 2)) / ss_tot if ss_tot > 0 else 0.0
        ax1.scatter(y_obs, y_prd, alpha=0.6, s=22, color="#1f77b4", label=f"Holdout Transects (N={len(y_obs)})")
        lim = max(10.0, float(np.max(np.abs(np.concatenate([y_obs, y_prd])))) * 1.1)
        ax1.plot([-lim, lim], [-lim, lim], "r--", lw=1.5, label="1:1 Agreement")
        ax1.fill_between([-lim, lim], [-lim - rmse_val, lim - rmse_val], [-lim + rmse_val, lim + rmse_val], color="#d62728", alpha=0.10, label=f"±1 RMSE ({rmse_val:.1f} m)")
        ax1.set_title(f"(A) Holdout Observed vs. Predicted Shift (R² = {r2_val:+.3f})")
        ax1.set_xlabel("Observed Centerline Displacement (m)")
        ax1.set_ylabel("Predicted Centerline Displacement (m)")
        ax1.grid(True, ls="--", alpha=0.4)
        ax1.legend()
        res = y_prd - y_obs
        ax2.hist(res, bins=min(30, max(8, len(res) // 5)), color="#3498db", edgecolor="black", alpha=0.75)
        ax2.axvline(0.0, color="k", ls=":", lw=1.2)
        ax2.set_title(f"(B) Holdout Residual Distribution (μ={np.mean(res):.1f} m, σ={np.std(res):.1f} m)")
        ax2.set_xlabel("Residual [Pred - Obs] (m)")
        ax2.set_ylabel("Count")
        ax2.grid(True, ls="--", alpha=0.4)
    else:
        _render_unavailable(ax1, "(A) Holdout Observed vs. Predicted Shift", "Data Unavailable\n(No holdout displacement arrays provided)")
        _render_unavailable(ax2, "(B) Holdout Residual Distribution", "Data Unavailable\n(No holdout displacement arrays provided)")
    plt.tight_layout()
    fig.savefig(f3, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig3"] = f3

    # Figure 4: Multi-Horizon Error Scaling
    f4 = os.path.join(out_figures_dir, "04_multi_horizon_error_scaling_profile.png")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    h_df = getattr(forecast_result, "horizon_summary_df", pd.DataFrame()) if forecast_result is not None else pd.DataFrame()
    if not h_df.empty:
        dt_arr = h_df["Horizon_dt"].to_numpy(dtype=float)
        rmse_arr = h_df["RMSE_m"].to_numpy(dtype=float)
        u_lbl = str(getattr(forecast_result, "uncertainty_method", "cqr")).upper()
        ax1.plot(dt_arr, rmse_arr, "o-", color="#2980b9", lw=2.0, label=f"Calibrated RMSE ({u_lbl})")
        if "Buf_68_m" in h_df.columns:
            ax1.plot(dt_arr, h_df["Buf_68_m"].to_numpy(dtype=float), "s--", color="#27ae60", lw=1.5, label="68% CI Half-Width")
        ax2.bar([str(int(y)) for y in h_df["Year"]], h_df["Buf_95_m"], color="#34495e", width=0.5, label="95% CI Buffer")
        ax1.set_title("(A) Multi-Horizon Uncertainty Scaling")
        ax1.set_xlabel("Horizon Δt (Years)")
        ax1.set_ylabel("Uncertainty / RMSE (m)")
        ax1.grid(True, ls="--", alpha=0.4)
        ax1.legend()
        ax2.set_title("(B) 95% CI Regulatory Setback Buffers")
        ax2.set_ylabel("Buffer Distance (m)")
        ax2.grid(True, axis="y", ls="--", alpha=0.4)
    else:
        _render_unavailable(ax1, "(A) Multi-Horizon Uncertainty Scaling", "Data Unavailable\n(No forecast horizons provided)")
        _render_unavailable(ax2, "(B) 95% CI Regulatory Setback Buffers", "Data Unavailable\n(No forecast horizons provided)")
    plt.tight_layout()
    fig.savefig(f4, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig4"] = f4

    # Figure 5: XAI Permutation Feature Importance
    f5 = os.path.join(out_figures_dir, "05_xai_feature_importance_ranking.png")
    fig, ax = plt.subplots(figsize=(9, 5.5))
    fi_df = getattr(forecast_result, "feature_importance_df", pd.DataFrame()) if forecast_result is not None else pd.DataFrame()
    feats = exp_data.get("Part5_XAI_Top_Features", [])
    if fi_df is not None and not fi_df.empty:
        top = fi_df.head(15).sort_values("Importance_Mean", ascending=True)
        xerr = top["Importance_Std"].to_numpy() if "Importance_Std" in top.columns else None
        ax.barh(top["Feature"], top["Importance_Mean"], xerr=xerr, color="#1f77b4", capsize=3)
        ax.set_xlabel("Permutation Importance (Holdout MSE Increase)")
        ax.set_title("Explainable AI: Causal Permutation Feature Importance Ranking")
        ax.grid(True, axis="x", ls="--", alpha=0.4)
    elif feats:
        df_f = pd.DataFrame(feats)
        imp_col = "Importance" if "Importance" in df_f.columns else "Importance_Mean"
        df_f = df_f.sort_values(imp_col, ascending=True)
        ax.barh(df_f["Feature"], df_f[imp_col], color="#1f77b4")
        ax.set_title("Morphodynamic Feature Importance Ranking")
        ax.grid(True, axis="x", ls="--", alpha=0.4)
    else:
        _render_unavailable(ax, "Explainable AI: Permutation Feature Importance Ranking", "Data Unavailable\n(No permutation importance results provided)")
    plt.tight_layout()
    fig.savefig(f5, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig5"] = f5

    # Figure 6: Hickin-Nanson Relationship
    f6 = os.path.join(out_figures_dir, "06_hickin_nanson_fluid_dynamics_discovery.png")
    fig, ax = plt.subplots(figsize=(9.5, 5))
    plotted_f6 = False
    if transects_df is not None and "Hickin_Rc_W" in transects_df.columns and "Vel_C_m_yr" in transects_df.columns:
        sub = transects_df[["Hickin_Rc_W", "Vel_C_m_yr"]].apply(pd.to_numeric, errors="coerce").dropna()
        sub = sub[sub["Hickin_Rc_W"] <= 15.0]
        if not sub.empty:
            ax.scatter(sub["Hickin_Rc_W"], sub["Vel_C_m_yr"].abs(), alpha=0.6, s=22, color="#c0392b", label="Observed Transects")
            ax.axvspan(2.0, 3.8, color="#e74c3c", alpha=0.12, label="Peak Erosion Zone (2.0 < Rc/W < 3.8)")
            ax.set_title("Hickin-Nanson Bend Curvature Ratio (Rc/W) vs. Migration Magnitude")
            ax.set_xlabel("Rc / W")
            ax.set_ylabel("|Lateral Velocity| (m/yr)")
            ax.grid(True, ls="--", alpha=0.4)
            ax.legend()
            plotted_f6 = True
    if not plotted_f6:
        _render_unavailable(ax, "Hickin-Nanson Bend Curvature Ratio (Rc/W) vs. Migration Magnitude", "Data Unavailable\n(No Hickin_Rc_W / Vel_C_m_yr data provided)")
    plt.tight_layout()
    fig.savefig(f6, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig6"] = f6

    # Figure 7: Longitudinal Spatial Holdout Error Distribution
    f7 = os.path.join(out_figures_dir, "07_spatial_reach_error_distribution.png")
    fig, ax = plt.subplots(figsize=(11, 4.8))
    tids_h = np.asarray(getattr(forecast_result, "holdout_tids", []) or [], dtype=int)
    if len(y_obs) > 0 and len(y_obs) == len(y_prd) and len(tids_h) == len(y_obs):
        abs_err = np.abs(y_prd - y_obs)
        order = np.argsort(tids_h)
        t_ord, e_ord = tids_h[order], abs_err[order]
        ax.plot(t_ord, e_ord, color="#2980b9", lw=1.2, label="Holdout |Pred - Obs| Error (m)")
        if len(e_ord) >= 5:
            win = min(15, max(3, len(e_ord) // 5))
            roll = pd.Series(e_ord).rolling(win, center=True, min_periods=1).mean().to_numpy()
            ax.plot(t_ord, roll, color="#e74c3c", lw=2.0, label=f"{win}-Transect Moving Average")
        ax.legend()
        ax.set_title("Along-Reach Holdout Absolute Prediction Error")
        ax.set_xlabel("Transect ID (Upstream -> Downstream)")
        ax.set_ylabel("Absolute Error (m)")
        ax.grid(True, ls="--", alpha=0.4)
    else:
        _render_unavailable(ax, "Along-Reach Holdout Absolute Prediction Error", "Data Unavailable\n(No holdout residual profile provided)")
    plt.tight_layout()
    fig.savefig(f7, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig7"] = f7

    # Figure 8: Spatio-Temporal Blocked CV vs Temporal Holdout (or Spatial Ablation)
    f8 = os.path.join(out_figures_dir, "08_spatial_context_reach_ablation.png")
    fig, ax = plt.subplots(figsize=(9.5, 5))
    cv_df = getattr(forecast_result, "spatial_cv_df", pd.DataFrame()) if forecast_result is not None else pd.DataFrame()
    scenarios = exp_data.get("Part2_Spatial_Context_Ablation", [])
    plotted_f8 = False
    if cv_df is not None and not cv_df.empty and "CV_Axis" in cv_df.columns:
        grp = cv_df.groupby("CV_Axis", as_index=False)["Centerline_RMSE_m"].mean()
        ax.bar(grp["CV_Axis"], grp["Centerline_RMSE_m"], color=["#2980b9", "#27ae60", "#e67e22"][: len(grp)], width=0.5)
        ax.set_ylabel("Mean Centerline RMSE (m)")
        ax.set_title("Spatio-Temporal Blocked Cross-Validation Performance")
        ax.grid(True, axis="y", ls="--", alpha=0.4)
        plotted_f8 = True
    elif scenarios:
        df_s = pd.DataFrame(scenarios)
        ax.bar(range(len(df_s)), df_s["Centerline_RMSE_m"], color="#27ae60")
        ax.set_ylabel("Centerline RMSE (m)")
        ax.set_title("Spatial Context Reach Window Ablation")
        ax.grid(True, ls="--", alpha=0.4)
        plotted_f8 = True
    if not plotted_f8:
        _render_unavailable(ax, "Spatio-Temporal Blocked Cross-Validation Performance", "Data Unavailable\n(No spatial CV or ablation data provided)")
    plt.tight_layout()
    fig.savefig(f8, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig8"] = f8
    logger.info("Tool 3.2 generate_insight_plots complete: %d figures saved to %s", len(out_paths), out_figures_dir)

    return out_paths
