# -*- coding: utf-8 -*-
"""
river_analysis.reporting
========================

Tool 6: Pure-Python (ZERO ArcPy) Summary Statistics & Visual Insights Engine.
Dynamically discovers all `NBM_*`, `Width_*`, `Stability_Hazard_*`, `Fluvial_Regime_*`,
`Planform_Mech_*`, and forecast columns on ANY river and ANY survey epochs (fixing
the hardcoded 2000-2024 / literal KPI values in legacy scripts), outputting all 5
summary tables (CSV + GPKG/GDB layers) and 8 300-DPI publication charts.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

from river_analysis.io import list_layers, read_table, read_vector, write_table

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.size"] = 10
plt.rcParams["axes.labelsize"] = 11
plt.rcParams["axes.titlesize"] = 12
plt.rcParams["xtick.labelsize"] = 9
plt.rcParams["ytick.labelsize"] = 9
plt.rcParams["legend.fontsize"] = 9
plt.rcParams["figure.titlesize"] = 13
plt.rcParams["figure.dpi"] = 300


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
            "Range_Span": 0.0, "Skewness": 0.0,
        }
    mean_val = float(np.mean(clean_vals))
    std_val = float(np.std(clean_vals, ddof=1)) if n > 1 else 0.0
    var_val = float(np.var(clean_vals, ddof=1)) if n > 1 else 0.0
    med_val = float(np.median(clean_vals))
    q75, q25 = np.percentile(clean_vals, [75, 25])
    min_val, max_val = float(np.min(clean_vals)), float(np.max(clean_vals))
    skew_val = float(stats.skew(clean_vals)) if n > 2 and std_val > 1e-12 else 0.0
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

    # 3. Geomorphic Regimes & Stability Hazards (dynamically discovered!)
    t3_rows: List[Dict[str, Any]] = []
    total_n = max(1, len(df))
    primary_period = _select_primary_period(cols)
    for col in sorted(cols):
        fam = None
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

    # 4. Multi-Horizon Forecast Projections Summary (from real forecast_result or layers!)
    forecast_rows: List[Dict[str, Any]] = []
    if forecast_result is not None and not getattr(forecast_result, "horizon_summary_df", pd.DataFrame()).empty:
        forecast_rows = forecast_result.horizon_summary_df.to_dict(orient="records")
    elif out_tables_path:
        try:
            avail_layers = list_layers(out_tables_path)
            corridor_lyr = next((l for l in avail_layers if "Uncertainty_Corridors" in l or "Hazard_Corridor" in l), None)
            poly_lyr = next((l for l in avail_layers if "Forecast_River_Polygons" in l or "Forecast_Polygons" in l), None)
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
            for yr in sorted(set(corr_map.keys()) | set(poly_map.keys())):
                cm = corr_map.get(yr, {})
                forecast_rows.append({
                    "Year": yr,
                    "Horizon_dt": cm.get("Horizon_dt", 0.0),
                    "Mean_Width_m": 0.0,
                    "Std_Width_m": 0.0,
                    "Mean_Shift_m": 0.0,
                    "Max_Shift_m": 0.0,
                    "Chan_Area_sqkm": round(poly_map.get(yr, 0.0), 2),
                    "RMSE_m": round(cm.get("RMSE_m", 0.0), 1),
                    "Buf_95_m": round(cm.get("Buf_95_m", 0.0), 1),
                    "Corr_Area_sqkm": round(cm.get("Corr_Area_sqkm", 0.0), 2),
                })
        except Exception:
            pass

    t4 = pd.DataFrame(forecast_rows)
    _save_summary_table(t4, "Summary_Stats_Forecast_Projections", out_tables_path, out_csv_dir)

    # 5. Master Executive Summary (100% dynamic KPIs!)
    master_rows: List[Dict[str, Any]] = []
    if "EPR_L_m_yr" in df.columns:
        master_rows.append({
            "Tool_Source": "Tool 1: River Bank Change Analysis",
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
            "Tool_Source": "Tool 1: River Bank Change Analysis",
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
            "Tool_Source": "Tool 1: River Bank Change Analysis",
            "Metric_Family": "Channel Geometry Evolution",
            "Key_Indicator": f"Active Channel Width (Year {yr_latest})",
            "Value_Mean_or_Total": round(float(df[col_latest].mean()), 1),
            "Value_Std_Dev": round(float(df[col_latest].std()), 1),
            "Min_or_LowerBound": round(float(df[col_latest].min()), 1),
            "Max_or_UpperBound": round(float(df[col_latest].max()), 1),
            "Unit": "meters",
        })

    if primary_period and f"Migration_{primary_period}_m" in df.columns:
        mcol = f"Migration_{primary_period}_m"
        master_rows.append({
            "Tool_Source": "Tool 2/4: Channel Migration",
            "Metric_Family": "Total Historical Displacement",
            "Key_Indicator": f"Net Centerline Migration ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": round(float(df[mcol].mean()), 1),
            "Value_Std_Dev": round(float(df[mcol].std()), 1),
            "Min_or_LowerBound": round(float(df[mcol].min()), 1),
            "Max_or_UpperBound": round(float(df[mcol].max()), 1),
            "Unit": "meters",
        })

    if "Hickin_Rc_W" in df.columns:
        master_rows.append({
            "Tool_Source": "Tool 3: Bankline Morphometrics",
            "Metric_Family": "Fluid Dynamic Scaling",
            "Key_Indicator": "Reach Mean Hickin-Nanson Ratio (Rc / W)",
            "Value_Mean_or_Total": round(float(df["Hickin_Rc_W"].mean()), 2),
            "Value_Std_Dev": round(float(df["Hickin_Rc_W"].std()), 2),
            "Min_or_LowerBound": round(float(df["Hickin_Rc_W"].min()), 2),
            "Max_or_UpperBound": round(float(df["Hickin_Rc_W"].max()), 2),
            "Unit": "dimensionless",
        })

    if primary_period and f"Stability_Hazard_{primary_period}" in df.columns:
        hcol = f"Stability_Hazard_{primary_period}"
        hc_pct = round(100.0 * df[hcol].astype(str).str.contains("High|Critical", case=False, na=False).sum() / float(total_n), 1)
        master_rows.append({
            "Tool_Source": "Tool 4: Fluvial Regime Classifier",
            "Metric_Family": "Infrastructure Hazard Zoning",
            "Key_Indicator": f"High & Critical Stability Hazard Share ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": hc_pct,
            "Value_Std_Dev": 0.0,
            "Min_or_LowerBound": 0.0,
            "Max_or_UpperBound": 100.0,
            "Unit": "% of reach",
        })

    if primary_period and f"Fluvial_Regime_{primary_period}" in df.columns:
        rcol = f"Fluvial_Regime_{primary_period}"
        co_pct = round(100.0 * df[rcol].astype(str).str.contains("Cut-off", case=False, na=False).sum() / float(total_n), 1)
        master_rows.append({
            "Tool_Source": "Tool 4: Fluvial Regime Classifier",
            "Metric_Family": "Geomorphic Threat Delineation",
            "Key_Indicator": f"Meander Cut-off & Avulsion Threat Share ({primary_period.replace('_', '-')})",
            "Value_Mean_or_Total": co_pct,
            "Value_Std_Dev": 0.0,
            "Min_or_LowerBound": 0.0,
            "Max_or_UpperBound": 100.0,
            "Unit": "% of reach",
        })

    for _, f_row in t4.iterrows():
        yr = int(f_row["Year"])
        master_rows.append({
            "Tool_Source": "Tool 5: River Migration Forecaster",
            "Metric_Family": "Multi-Horizon Forecasting",
            "Key_Indicator": f"Forecast Calibrated RMSE & 95% Buffer ({yr})",
            "Value_Mean_or_Total": float(f_row.get("RMSE_m", 0.0)),
            "Value_Std_Dev": float(f_row.get("Buf_95_m", 0.0)),
            "Min_or_LowerBound": float(f_row.get("Chan_Area_sqkm", 0.0)),
            "Max_or_UpperBound": float(f_row.get("Corr_Area_sqkm", 0.0)),
            "Unit": "m / sq km",
        })

    t5 = pd.DataFrame(master_rows)
    _save_summary_table(t5, "Master_Executive_Summary_Statistics", out_tables_path, out_csv_dir)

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
    insight figures into `out_figures_dir` using dynamic project data when available.
    """
    out_figures_dir = os.fspath(out_figures_dir)
    os.makedirs(out_figures_dir, exist_ok=True)
    exp_data: Dict[str, Any] = {}
    if exp_json_path and os.path.exists(os.fspath(exp_json_path)):
        with open(exp_json_path, "r", encoding="utf-8") as f:
            exp_data = json.load(f)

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
            ax1.bar(x + w / 2, df_b["Bankline_Mean_Error_m"], w, label="Bankline Mean Error (m)", color="#e26d5c")
        ax1.set_xticks(x)
        ax1.set_xticklabels([str(m)[:22] for m in df_b["Model"]], rotation=30, ha="right", fontsize=8)
        ax1.legend()
        ax1.set_title("(A) Planform Position Error")
        ax1.set_ylabel("Error (m)")
        ax1.grid(True, axis="y", ls="--", alpha=0.4)
        if "Hausdorff_Distance_m" in df_b.columns:
            ax2.bar(x, df_b["Hausdorff_Distance_m"], 0.55, color="#27ae60")
            ax2.set_xticks(x)
            ax2.set_xticklabels([str(m)[:22] for m in df_b["Model"]], rotation=30, ha="right", fontsize=8)
            ax2.set_title("(B) Hausdorff Boundary Departure")
            ax2.set_ylabel("Hausdorff Distance (m)")
            ax2.grid(True, axis="y", ls="--", alpha=0.4)
        else:
            _render_unavailable(ax2, "(B) Hausdorff Boundary Departure", "Data Unavailable")
    else:
        _render_unavailable(ax1, "(A) Planform Position Error", "Data Unavailable\n(No benchmark table provided)")
        _render_unavailable(ax2, "(B) Hausdorff Boundary Departure", "Data Unavailable\n(No benchmark table provided)")
    plt.tight_layout()
    fig.savefig(f2, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig2"] = f2

    # Figure 3: Observed vs Predicted / Velocity Distribution
    f3 = os.path.join(out_figures_dir, "03_observed_vs_predicted_regression.png")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    obs = np.array([], dtype=float)
    pred = np.array([], dtype=float)
    if transects_df is not None and "Vel_C_m_yr" in transects_df.columns and "WLR_C_m_yr" in transects_df.columns:
        pair_df = transects_df[["Vel_C_m_yr", "WLR_C_m_yr"]].apply(pd.to_numeric, errors="coerce").dropna()
        obs = pair_df["Vel_C_m_yr"].to_numpy(dtype=float)
        pred = pair_df["WLR_C_m_yr"].to_numpy(dtype=float)
    if len(obs) > 0 and len(pred) > 0:
        ax1.scatter(obs, pred, alpha=0.55, s=20, color="#1f77b4")
        lim = max(10.0, float(np.max(np.abs(np.concatenate([obs, pred])))) * 1.1)
        ax1.plot([-lim, lim], [-lim, lim], "r--", lw=1.5, label="1:1 Line")
        ax1.set_title("(A) Observed vs. Modeled Migration Rate")
        ax1.set_xlabel("Observed Rate (m/yr)")
        ax1.set_ylabel("Modeled Rate (m/yr)")
        ax1.grid(True, ls="--", alpha=0.4)
        ax1.legend()
        res = pred - obs
        ax2.hist(res, bins=min(30, max(8, len(res) // 5)), color="#3498db", edgecolor="black", alpha=0.75)
        ax2.axvline(0.0, color="k", ls=":", lw=1.2)
        ax2.set_title("(B) Residual Error Distribution")
        ax2.set_xlabel("Residual (m/yr)")
        ax2.set_ylabel("Count")
        ax2.grid(True, ls="--", alpha=0.4)
    else:
        _render_unavailable(ax1, "(A) Observed vs. Modeled Migration Rate", "Data Unavailable\n(No transect rate pairs provided)")
        _render_unavailable(ax2, "(B) Residual Error Distribution", "Data Unavailable\n(No transect rate pairs provided)")
    plt.tight_layout()
    fig.savefig(f3, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig3"] = f3

    # Figure 4: Multi-Horizon Error Scaling
    f4 = os.path.join(out_figures_dir, "04_multi_horizon_error_scaling_profile.png")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    h_df = getattr(forecast_result, "horizon_summary_df", pd.DataFrame()) if forecast_result is not None else pd.DataFrame()
    if not h_df.empty:
        dt_arr = h_df["Horizon_dt"].to_numpy()
        rmse_arr = h_df["RMSE_m"].to_numpy()
        ax1.plot(dt_arr, rmse_arr, "o-", color="#2980b9", lw=2.0, label="Calibrated RMSE (Δt^0.22)")
        ax2.bar([str(int(y)) for y in h_df["Year"]], h_df["Buf_95_m"], color="#34495e", width=0.5)
        ax1.set_title("(A) Multi-Horizon Error Scaling")
        ax1.set_xlabel("Horizon Δt (Years)")
        ax1.set_ylabel("Calibrated RMSE (m)")
        ax1.grid(True, ls="--", alpha=0.4)
        ax1.legend()
        ax2.set_title("(B) 95% CI Regulatory Setback Buffers")
        ax2.set_ylabel("Buffer Distance (m)")
        ax2.grid(True, axis="y", ls="--", alpha=0.4)
    else:
        _render_unavailable(ax1, "(A) Multi-Horizon Error Scaling", "Data Unavailable\n(No forecast horizons provided)")
        _render_unavailable(ax2, "(B) 95% CI Regulatory Setback Buffers", "Data Unavailable\n(No forecast horizons provided)")
    plt.tight_layout()
    fig.savefig(f4, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig4"] = f4

    # Figure 5: Feature Correlation / XAI Ranking
    f5 = os.path.join(out_figures_dir, "05_xai_feature_importance_ranking.png")
    fig, ax = plt.subplots(figsize=(9, 5.5))
    feats = exp_data.get("Part5_XAI_Top_Features", [])
    if feats:
        df_f = pd.DataFrame(feats)
        imp_col = "Importance" if "Importance" in df_f.columns else "Importance_Mean"
        df_f = df_f.sort_values(imp_col, ascending=True)
        ax.barh(df_f["Feature"], df_f[imp_col], color="#1f77b4")
        ax.set_title("Morphodynamic Feature Importance Ranking")
        ax.grid(True, axis="x", ls="--", alpha=0.4)
    elif transects_df is not None and "Vel_C_m_yr" in transects_df.columns:
        cand_cols = [c for c in ("C_curr_m", "W_curr_m", "Hickin_Rc_W", "Curv_Center_1_m", "Sinuosity_Local", "Neck_Dist_m", "Norm_Width", "Disp_Volatility") if c in transects_df.columns]
        corrs = []
        v = pd.to_numeric(transects_df["Vel_C_m_yr"], errors="coerce")
        for c in cand_cols:
            val = abs(float(v.corr(pd.to_numeric(transects_df[c], errors="coerce"))))
            corrs.append((c, val if np.isfinite(val) else 0.0))
        if corrs:
            corrs.sort(key=lambda x: x[1])
            ax.barh([x[0] for x in corrs], [x[1] for x in corrs], color="#2ca02c")
            ax.set_xlabel("|Pearson Correlation with Lateral Velocity|")
            ax.set_title("Morphodynamic Feature Importance Ranking")
            ax.grid(True, axis="x", ls="--", alpha=0.4)
        else:
            _render_unavailable(ax, "Morphodynamic Feature Importance Ranking", "Data Unavailable")
    else:
        _render_unavailable(ax, "Morphodynamic Feature Importance Ranking", "Data Unavailable\n(No feature importance or transect data provided)")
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

    # Figure 7: Spatial Reach Profile
    f7 = os.path.join(out_figures_dir, "07_spatial_reach_error_distribution.png")
    fig, ax = plt.subplots(figsize=(11, 4.8))
    plotted_f7 = False
    if transects_df is not None and "TransectID" in transects_df.columns:
        tids = transects_df["TransectID"].to_numpy()
        y_col = next((c for c in ("Vel_C_m_yr", "Mean_Width_m", "W_curr_m") if c in transects_df.columns), None)
        if y_col and len(tids) > 0:
            vals = pd.to_numeric(transects_df[y_col], errors="coerce").fillna(0.0).to_numpy()
            ax.plot(tids, vals, color="#2980b9", lw=1.4, label=y_col)
            ax.legend()
            ax.set_title("Along-Reach Longitudinal Spatial Profile")
            ax.set_xlabel("Transect ID (Upstream -> Downstream)")
            ax.set_ylabel("Magnitude")
            ax.grid(True, ls="--", alpha=0.4)
            plotted_f7 = True
    if not plotted_f7:
        _render_unavailable(ax, "Along-Reach Longitudinal Spatial Profile", "Data Unavailable\n(No transect profile provided)")
    plt.tight_layout()
    fig.savefig(f7, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig7"] = f7

    # Figure 8: Spatial Context Ablation / Width Evolution
    f8 = os.path.join(out_figures_dir, "08_spatial_context_reach_ablation.png")
    fig, ax = plt.subplots(figsize=(9.5, 5))
    scenarios = exp_data.get("Part2_Spatial_Context_Ablation", [])
    plotted_f8 = False
    if scenarios:
        df_s = pd.DataFrame(scenarios)
        ax.bar(range(len(df_s)), df_s["Centerline_RMSE_m"], color="#27ae60")
        ax.set_ylabel("Centerline RMSE (m)")
        ax.set_title("Spatial Context Reach Window Ablation")
        ax.grid(True, ls="--", alpha=0.4)
        plotted_f8 = True
    elif transects_df is not None:
        w_cols = _discover_width_columns(list(transects_df.columns))
        if w_cols:
            yrs = [str(y) for y, _ in w_cols]
            means = [float(pd.to_numeric(transects_df[c], errors="coerce").mean()) for _, c in w_cols]
            ax.plot(yrs, means, "o-", color="#27ae60", lw=2.0)
            ax.set_ylabel("Mean Channel Width (m)")
            ax.set_title("Temporal Evolution of Reach-Mean Channel Width")
            ax.grid(True, ls="--", alpha=0.4)
            plotted_f8 = True
    if not plotted_f8:
        _render_unavailable(ax, "Temporal Evolution of Reach-Mean Channel Width", "Data Unavailable\n(No width history or ablation data provided)")
    plt.tight_layout()
    fig.savefig(f8, dpi=300, bbox_inches="tight")
    plt.close(fig)
    out_paths["fig8"] = f8

    return out_paths
