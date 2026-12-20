# -*- coding: utf-8 -*-
"""
RiverSummaryStatistics.py
=========================
Automated Summary Statistics Engine for the River Analysis Toolset.
Dynamically discovers all `NBM_*`, `Width_*`, `Stability_Hazard_*`, `Fluvial_Regime_*`,
`Planform_Mech_*`, and forecast columns/layers on ANY river and ANY epoch span,
delegating summary computation to `river_analysis.reporting` (zero hardcoded
`2000_2024` fields or Ghaghra literals) and persisting the 5 summary tables
into the File Geodatabase and CSV directory.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

import arcpy
import numpy as np
import pandas as pd

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SRC_DIR = os.path.join(_REPO_ROOT, "src")
if _SRC_DIR not in sys.path and os.path.isdir(_SRC_DIR):
    sys.path.insert(0, _SRC_DIR)

from river_analysis.reporting import (  # noqa: E402
    _build_dynamic_censor_caps,
    _discover_period_labels,
    _discover_width_columns,
    _safe_int_year,
    _select_primary_period,
    compute_distribution_metrics,
    load_forecast_diagnostics,
)


def ensure_dir(d: Optional[str]) -> None:
    if d and not os.path.exists(d):
        os.makedirs(d)


def create_or_replace_table(table_path: str, field_defs: List[Any]) -> None:
    """Safely creates or replaces a standalone geodatabase table."""
    gdb_dir = os.path.dirname(table_path)
    tbl_name = os.path.basename(table_path)

    if arcpy.Exists(table_path):
        try:
            arcpy.management.Delete(table_path)
            arcpy.management.CreateTable(gdb_dir, tbl_name)
        except Exception:
            try:
                arcpy.management.TruncateTable(table_path)
            except Exception:
                with arcpy.da.UpdateCursor(table_path, ["OID@"]) as cur:
                    for _ in cur:
                        cur.deleteRow()
    else:
        arcpy.management.CreateTable(gdb_dir, tbl_name)

    existing_fields = [f.name.lower() for f in arcpy.ListFields(table_path)]
    for item in field_defs:
        f_name, f_type, f_alias = item[0], item[1], item[2]
        f_len = item[3] if len(item) > 3 else None
        if f_name.lower() not in existing_fields:
            try:
                arcpy.management.AddField(table_path, f_name, f_type, field_alias=f_alias, field_length=f_len)
            except Exception as exc:
                arcpy.AddWarning(f"Could not add field {f_name} to {table_path}: {exc}")


def read_transects_dataframe(transects_fc: str) -> pd.DataFrame:
    """Loads all non-geometry attributes of `transects_fc` into a pandas DataFrame."""
    fields = [f.name for f in arcpy.ListFields(transects_fc) if f.type not in ("Geometry", "Blob", "Raster")]
    records = []
    with arcpy.da.SearchCursor(transects_fc, fields) as cur:
        for row in cur:
            records.append(row)
    return pd.DataFrame(records, columns=fields)


def _write_gdb_and_csv(df_res: pd.DataFrame, tbl_name: str, gdb_path: str, csv_dir: Optional[str], field_defs: List[Any]) -> None:
    tbl_path = os.path.join(gdb_path, tbl_name)
    create_or_replace_table(tbl_path, field_defs)
    if not df_res.empty:
        cols = [f[0] for f in field_defs]
        with arcpy.da.InsertCursor(tbl_path, cols) as cur:
            for _, row in df_res.iterrows():
                vals = []
                for c in cols:
                    v = row.get(c)
                    if pd.isna(v):
                        vals.append(None)
                    elif isinstance(v, (np.integer,)):
                        vals.append(int(v))
                    elif isinstance(v, (np.floating,)):
                        vals.append(float(v))
                    else:
                        vals.append(v)
                cur.insertRow(vals)
    if csv_dir:
        ensure_dir(csv_dir)
        df_res.to_csv(os.path.join(csv_dir, f"{tbl_name}.csv"), index=False)


def generate_rates_and_widths_summary(df: pd.DataFrame, gdb_path: str, csv_dir: Optional[str] = None) -> pd.DataFrame:
    """Table 1: Dynamic Historical Migration Rates & Channel Widths Summary."""
    cols = list(df.columns)
    rate_specs = [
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

    dyn_caps = _build_dynamic_censor_caps(df)
    rows = [
        compute_distribution_metrics(df[col], col, lbl, cat, u, censor_caps=dyn_caps)
        for col, lbl, cat, u in rate_specs
        if col in df.columns
    ]
    df_res = pd.DataFrame(rows)
    fields_schema = [
        ("Metric_Field", "TEXT", "Field Name", 50),
        ("Display_Label", "TEXT", "Metric Label", 100),
        ("Category", "TEXT", "Parameter Category", 50),
        ("Unit", "TEXT", "Measurement Unit", 20),
        ("Count_N", "LONG", "Sample Count"),
        ("Mean_Val", "DOUBLE", "Mean"),
        ("Std_Dev", "DOUBLE", "Standard Deviation"),
        ("Variance", "DOUBLE", "Variance"),
        ("Median_Val", "DOUBLE", "Median"),
        ("IQR_Val", "DOUBLE", "Interquartile Range"),
        ("Min_Val", "DOUBLE", "Minimum"),
        ("Max_Val", "DOUBLE", "Maximum"),
        ("Range_Span", "DOUBLE", "Range Span"),
        ("Skewness", "DOUBLE", "Skewness"),
        ("Uncapped_Share_Pct", "DOUBLE", "Uncapped Share (%)"),
        ("Mean_Abs", "DOUBLE", "Mean Absolute Value"),
        ("P90_Abs", "DOUBLE", "90th Percentile Absolute Value"),
    ]
    _write_gdb_and_csv(df_res, "Summary_Stats_Historical_Rates_and_Widths", gdb_path, csv_dir, fields_schema)
    return df_res


def generate_morphometrics_summary(df: pd.DataFrame, gdb_path: str, csv_dir: Optional[str] = None) -> pd.DataFrame:
    """Table 2: Bankline Morphometrics and Kinematics Summary."""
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
    dyn_caps = _build_dynamic_censor_caps(df)
    rows = [
        compute_distribution_metrics(df[col], col, lbl, cat, u, censor_caps=dyn_caps)
        for col, lbl, cat, u in morph_specs
        if col in df.columns
    ]
    df_res = pd.DataFrame(rows)
    fields_schema = [
        ("Metric_Field", "TEXT", "Field Name", 50),
        ("Display_Label", "TEXT", "Metric Label", 100),
        ("Category", "TEXT", "Parameter Category", 50),
        ("Unit", "TEXT", "Measurement Unit", 20),
        ("Count_N", "LONG", "Sample Count"),
        ("Mean_Val", "DOUBLE", "Mean"),
        ("Std_Dev", "DOUBLE", "Standard Deviation"),
        ("Variance", "DOUBLE", "Variance"),
        ("Median_Val", "DOUBLE", "Median"),
        ("IQR_Val", "DOUBLE", "Interquartile Range"),
        ("Min_Val", "DOUBLE", "Minimum"),
        ("Max_Val", "DOUBLE", "Maximum"),
        ("Range_Span", "DOUBLE", "Range Span"),
        ("Skewness", "DOUBLE", "Skewness"),
        ("Uncapped_Share_Pct", "DOUBLE", "Uncapped Share (%)"),
    ]
    _write_gdb_and_csv(df_res, "Summary_Stats_Morphometrics_Kinematics", gdb_path, csv_dir, fields_schema)
    return df_res


def generate_regimes_and_hazards_summary(df: pd.DataFrame, gdb_path: str, csv_dir: Optional[str] = None) -> pd.DataFrame:
    """Table 3: Dynamically Discovered Geomorphic Regimes & Stability Hazards (groupby, NaN-safe)."""
    cols = list(df.columns)
    rows: List[Dict[str, Any]] = []
    total_n = len(df)
    primary_period = _select_primary_period(cols)
    class_cols = []
    for col in sorted(cols):
        if col.startswith("Stability_Hazard_"):
            class_cols.append((col, "Bank Stability Hazard Index", col[len("Stability_Hazard_"):]))
        elif col.startswith("Fluvial_Regime_"):
            class_cols.append((col, "Advanced Fluvial Regime", col[len("Fluvial_Regime_"):]))
        elif col.startswith("Planform_Mech_"):
            class_cols.append((col, "Planform Evolution Mechanism", col[len("Planform_Mech_"):]))
    if "Reach_Planform_Hint" in cols:
        class_cols.append(("Reach_Planform_Hint", "Reach Planform Stratum", primary_period or "reach"))

    for col, fam, p_lbl in class_cols:
        mig_col = f"Migration_{p_lbl}_m"
        wc_col = f"WidthChange_{p_lbl}_m"
        has_mig = mig_col in df.columns
        has_wc = wc_col in df.columns
        has_rc = "Hickin_Rc_W" in df.columns
        tmp = {"_cat": df[col]}
        if has_mig:
            m_num = pd.to_numeric(df[mig_col], errors="coerce")
            tmp["_mig"] = m_num
            tmp["_abs_mig"] = m_num.abs()
        if has_wc:
            tmp["_wc"] = pd.to_numeric(df[wc_col], errors="coerce")
        if has_rc:
            tmp["_rc"] = pd.to_numeric(df["Hickin_Rc_W"], errors="coerce")
        gdf = pd.DataFrame(tmp)
        gdf = gdf[gdf["_cat"].notna()]
        if gdf.empty:
            continue
        gdf["_cat_str"] = gdf["_cat"].astype(str).str.strip()
        gdf = gdf[gdf["_cat_str"] != ""]
        if gdf.empty:
            continue
        grp = gdf.groupby("_cat_str", sort=True)
        counts = grp.size()
        mean_mig = grp["_mig"].mean() if has_mig else None
        mean_abs = grp["_abs_mig"].mean() if has_mig else None
        mean_wc = grp["_wc"].mean() if has_wc else None
        mean_rc = grp["_rc"].mean() if has_rc else None
        for s_val, cnt in counts.items():
            rows.append({
                "Period": p_lbl.replace("_", "-"),
                "Classification_Family": fam,
                "Category_Value": str(s_val),
                "Transect_Count": int(cnt),
                "Percent_Share": round((int(cnt) / float(total_n)) * 100.0, 2) if total_n > 0 else np.nan,
                "Mean_Migration_m": round(float(mean_mig[s_val]), 2) if (mean_mig is not None and pd.notna(mean_mig[s_val])) else np.nan,
                "Mean_Abs_Migration_m": round(float(mean_abs[s_val]), 2) if (mean_abs is not None and pd.notna(mean_abs[s_val])) else np.nan,
                "Mean_WidthChange_m": round(float(mean_wc[s_val]), 2) if (mean_wc is not None and pd.notna(mean_wc[s_val])) else np.nan,
                "Mean_Hickin_Rc_W": round(float(mean_rc[s_val]), 2) if (mean_rc is not None and pd.notna(mean_rc[s_val])) else np.nan,
            })

    df_res = pd.DataFrame(rows)
    fields_schema = [
        ("Period", "TEXT", "Period", 30),
        ("Classification_Family", "TEXT", "Classification Family", 80),
        ("Category_Value", "TEXT", "Category Value", 120),
        ("Transect_Count", "LONG", "Number of Transects"),
        ("Percent_Share", "DOUBLE", "Reach Share (%)"),
        ("Mean_Migration_m", "DOUBLE", "Mean Migration (m)"),
        ("Mean_Abs_Migration_m", "DOUBLE", "Mean Absolute Migration (m)"),
        ("Mean_WidthChange_m", "DOUBLE", "Mean Width Change (m)"),
        ("Mean_Hickin_Rc_W", "DOUBLE", "Mean Hickin-Nanson (Rc/W)"),
    ]
    _write_gdb_and_csv(df_res, "Summary_Stats_Regimes_and_Hazards", gdb_path, csv_dir, fields_schema)
    return df_res


def generate_forecast_summary(
    gdb_path: str,
    csv_dir: Optional[str] = None,
    *,
    forecast_result: Optional[Any] = None,
) -> pd.DataFrame:
    """Table 4: Multi-Horizon Forecasting Projections Summary (reads forecast_diagnostics.json when available)."""
    rows: List[Dict[str, Any]] = []
    diag = load_forecast_diagnostics(gdb_path) or (load_forecast_diagnostics(csv_dir) if csv_dir else None)
    if forecast_result is not None and not getattr(forecast_result, "horizon_summary_df", pd.DataFrame()).empty:
        rows = forecast_result.horizon_summary_df.to_dict(orient="records")
    elif diag and diag.get("horizon_summary_df"):
        rows = list(diag["horizon_summary_df"])
    else:
        corridor_fc = os.path.join(gdb_path, "Forecast_Uncertainty_Corridors")
        poly_fc = os.path.join(gdb_path, "Forecast_River_Polygons")
        corr_map: Dict[int, Dict[str, Any]] = {}
        if arcpy.Exists(corridor_fc):
            with arcpy.da.SearchCursor(corridor_fc, ["Year", "Horizon_dt", "RMSE_m", "Buffer_m", "Area_sqkm", "Hazard_Zone"]) as cur:
                for yr, hdt, rmse_v, buf_v, area_v, hz in cur:
                    if hz and "Cumulative" in str(hz):
                        continue
                    iyr = _safe_int_year(yr)
                    if iyr is None:
                        continue
                    corr_map[iyr] = {
                        "Year": iyr,
                        "Horizon_dt": float(hdt) if hdt is not None else np.nan,
                        "RMSE_m": float(rmse_v) if rmse_v is not None else np.nan,
                        "Buf_95_m": float(buf_v) if buf_v is not None else np.nan,
                        "Corr_Area_sqkm": float(area_v) if area_v is not None else np.nan,
                    }
        poly_map: Dict[int, float] = {}
        if arcpy.Exists(poly_fc):
            with arcpy.da.SearchCursor(poly_fc, ["Year", "Area_sqkm"]) as cur:
                for yr, a in cur:
                    iyr = _safe_int_year(yr)
                    if iyr is not None and a is not None:
                        poly_map[iyr] = float(a)
        for yr in sorted(set(corr_map.keys()) | set(poly_map.keys())):
            cm = corr_map.get(yr, {})
            rows.append({
                "Year": yr,
                "Horizon_dt": cm.get("Horizon_dt", np.nan),
                "Mean_Width_m": np.nan,
                "Std_Width_m": np.nan,
                "Mean_Shift_m": np.nan,
                "Max_Shift_m": np.nan,
                "Chan_Area_sqkm": round(poly_map[yr], 2) if yr in poly_map else np.nan,
                "RMSE_m": round(cm["RMSE_m"], 1) if ("RMSE_m" in cm and pd.notna(cm["RMSE_m"])) else np.nan,
                "Buf_68_m": np.nan,
                "Buf_95_m": round(cm["Buf_95_m"], 1) if ("Buf_95_m" in cm and pd.notna(cm["Buf_95_m"])) else np.nan,
                "Corr_Area_sqkm": round(cm["Corr_Area_sqkm"], 2) if ("Corr_Area_sqkm" in cm and pd.notna(cm["Corr_Area_sqkm"])) else np.nan,
                "Uncertainty_Method": "DISK",
            })

    df_res = pd.DataFrame(rows)
    fields_schema = [
        ("Year", "LONG", "Forecast Year"),
        ("Horizon_dt", "DOUBLE", "Horizon Duration (Years)"),
        ("Mean_Width_m", "DOUBLE", "Mean Channel Width (m)"),
        ("Std_Width_m", "DOUBLE", "Std Dev Width (m)"),
        ("Mean_Shift_m", "DOUBLE", "Mean Centerline Shift (m)"),
        ("Max_Shift_m", "DOUBLE", "Max Centerline Shift (m)"),
        ("Chan_Area_sqkm", "DOUBLE", "Wetted Channel Footprint (sq km)"),
        ("RMSE_m", "DOUBLE", "Projected PI RMSE (m)"),
        ("Buf_68_m", "DOUBLE", "68% PI Half-Width (m)"),
        ("Buf_95_m", "DOUBLE", "95% PI Corridor Half-Width (m)"),
        ("Corr_Area_sqkm", "DOUBLE", "Indicative Corridor Area (sq km)"),
        ("Uncertainty_Method", "TEXT", "Uncertainty Method", 30),
    ]
    _write_gdb_and_csv(df_res, "Summary_Stats_Forecast_Projections", gdb_path, csv_dir, fields_schema)
    return df_res


def generate_master_executive_summary(
    df: pd.DataFrame,
    gdb_path: str,
    csv_dir: Optional[str] = None,
    *,
    forecast_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Table 5: Master Executive Summary consolidating dynamic KPIs (no hardcoded literals)."""
    cols = list(df.columns)
    total_n = max(1, len(df))
    primary_period = _select_primary_period(cols)
    master_rows: List[Dict[str, Any]] = []

    if "EPR_L_m_yr" in cols:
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
    if "EPR_R_m_yr" in cols:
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

    if primary_period and f"Migration_{primary_period}_m" in cols:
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

    if "Hickin_Rc_W" in cols:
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

    if primary_period and f"Stability_Hazard_{primary_period}" in cols:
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

    if forecast_df is not None and not forecast_df.empty:
        for _, f_row in forecast_df.iterrows():
            yr = _safe_int_year(f_row.get("Year"))
            if yr is None:
                continue
            if pd.notna(f_row.get("RMSE_m")):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Multi-Horizon Forecast Uncertainty",
                    "Key_Indicator": f"Forecast Horizon Projected RMSE ({yr})",
                    "Value_Mean_or_Total": round(float(f_row["RMSE_m"]), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Unit": "m",
                })
            if pd.notna(f_row.get("Buf_68_m")):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Indicative Migration Corridor",
                    "Key_Indicator": f"Forecast 68% PI Half-Width ({yr})",
                    "Value_Mean_or_Total": round(float(f_row["Buf_68_m"]), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Unit": "m",
                })
            if pd.notna(f_row.get("Buf_95_m")):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Indicative Migration Corridor",
                    "Key_Indicator": f"Forecast 95% PI Corridor Half-Width ({yr})",
                    "Value_Mean_or_Total": round(float(f_row["Buf_95_m"]), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Unit": "m",
                })
            if pd.notna(f_row.get("Chan_Area_sqkm")):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Predicted Channel Footprint",
                    "Key_Indicator": f"Predicted Wetted Channel Area ({yr})",
                    "Value_Mean_or_Total": round(float(f_row["Chan_Area_sqkm"]), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Unit": "sq km",
                })
            if pd.notna(f_row.get("Corr_Area_sqkm")):
                master_rows.append({
                    "Tool_Source": "Tool 3.1: River Migration Forecaster",
                    "Metric_Family": "Indicative Migration Corridor Footprint",
                    "Key_Indicator": f"Predicted 95% PI Corridor Area ({yr})",
                    "Value_Mean_or_Total": round(float(f_row["Corr_Area_sqkm"]), 2),
                    "Value_Std_Dev": None,
                    "Min_or_LowerBound": None,
                    "Max_or_UpperBound": None,
                    "Unit": "sq km",
                })

    df_res = pd.DataFrame(master_rows)
    fields_schema = [
        ("Tool_Source", "TEXT", "Tool Source", 80),
        ("Metric_Family", "TEXT", "Metric Family", 80),
        ("Key_Indicator", "TEXT", "Key Indicator", 100),
        ("Value_Mean_or_Total", "DOUBLE", "Mean / Total Value"),
        ("Value_Std_Dev", "DOUBLE", "Standard Deviation"),
        ("Min_or_LowerBound", "DOUBLE", "Minimum / Lower Bound"),
        ("Max_or_UpperBound", "DOUBLE", "Maximum / Upper Bound"),
        ("Unit", "TEXT", "Unit", 30),
    ]
    _write_gdb_and_csv(df_res, "Master_Executive_Summary_Statistics", gdb_path, csv_dir, fields_schema)
    return df_res


def run_summary_statistics_pipeline(
    transects_fc: str,
    gdb_path: str,
    out_csv_dir: Optional[str] = None,
    *,
    forecast_result: Optional[Any] = None,
) -> Dict[str, pd.DataFrame]:
    """Executes the complete 5-table summary statistics pipeline."""
    if out_csv_dir:
        ensure_dir(out_csv_dir)
    df = read_transects_dataframe(transects_fc)
    t1 = generate_rates_and_widths_summary(df, gdb_path, out_csv_dir)
    t2 = generate_morphometrics_summary(df, gdb_path, out_csv_dir)
    t3 = generate_regimes_and_hazards_summary(df, gdb_path, out_csv_dir)
    t4 = generate_forecast_summary(gdb_path, out_csv_dir, forecast_result=forecast_result)
    t5 = generate_master_executive_summary(df, gdb_path, out_csv_dir, forecast_df=t4)
    return {
        "rates_widths": t1,
        "morphometrics": t2,
        "regimes_hazards": t3,
        "forecast": t4,
        "executive": t5,
    }


if __name__ == "__main__":
    gdb = os.path.join(_REPO_ROOT, "River_Migration.gdb")
    transects = os.path.join(gdb, "river_transects_morphometrics")
    csv_folder = os.path.join(_REPO_ROOT, "scratch", "summary_statistics")
    if os.path.exists(transects):
        run_summary_statistics_pipeline(transects, gdb, csv_folder)
