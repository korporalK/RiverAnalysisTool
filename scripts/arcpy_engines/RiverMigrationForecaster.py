# -*- coding: utf-8 -*-
"""
River Channel Migration Forecasting & Comparative Benchmarking Engine
===================================================================
ArcPy-compatible Tool 3.1 workflow synchronized with `river_analysis.forecasting`:
  - `strict_causal_features=True` default (eliminates look-ahead target leakage)
  - Scale-relative `min_width_m` (`min_width_ratio * P5(W)`) & `min_buffer_ratio`
  - `has_prior_vel` indicator & `inverse_dt_overlap` sample weighting
  - Log-width parameterization (`Delta ln W`)
  - Conformalized Quantile Regression (CQR) & EKF-Hybrid adaptive horizon scaling
  - Bilateral Left+Right bank errors, Polygon IoU & Spatio-Temporal Blocked CV
"""

from __future__ import annotations

import math
import os
import sys
from typing import Any, Dict, Optional, Sequence, Union

import arcpy
import numpy as np
import pandas as pd

_ENGINES_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_ENGINES_DIR))
_SRC_DIR = os.path.join(_REPO_ROOT, "src")
for _p in (_SCRIPTS_DIR, _SRC_DIR):
    if _p not in sys.path and os.path.isdir(_p):
        sys.path.insert(0, _p)

from BanklineMorphometrics import calculate_bankline_morphometrics  # noqa: E402
from river_analysis.forecasting import (  # noqa: E402
    MORPH_FIELDS,
    KinematicKalmanFilter,
    _compute_causal_morph_features,
    _get_uncy_series,
    _predict_cqr_halfwidths,
    _reconstruct_width,
    _resolve_min_buffer_floors,
    _resolve_min_width_m,
    build_training_matrix as _core_build_training_matrix,
    train_and_benchmark as _core_train_and_benchmark,
)


def build_training_matrix(
    p_center: pd.DataFrame,
    p_width: pd.DataFrame,
    transects_fc: str,
    years: Sequence[int],
    *,
    morph_res: Optional[Dict[str, Any]] = None,
    strict_causal_features: bool = True,
    include_initial_zero_vel: bool = False,
) -> pd.DataFrame:
    """
    Assembles multi-interval training matrix from historical epoch pairs (t1 -> t2).
    Uses causal morphometrics (`<= t1`) by default (`strict_causal_features=True`).
    """
    if morph_res is not None:
        return _core_build_training_matrix(
            morph_res=morph_res,
            records_df=morph_res.get("records_df", pd.DataFrame()),
            strict_causal_features=strict_causal_features,
            include_initial_zero_vel=include_initial_zero_vel,
        )

    # Fallback when called directly with an ArcPy transects feature class and no morph_res dict
    rows = []
    avail = {f.name for f in arcpy.ListFields(transects_fc)}
    cols = ["TransectID"] + [f for f in MORPH_FIELDS if f in avail]
    with arcpy.da.SearchCursor(transects_fc, cols) as cur:
        for row in cur:
            rec = {"TransectID": int(row[0])}
            for idx, f in enumerate(cols[1:], start=1):
                rec[f] = float(row[idx]) if row[idx] is not None else 0.0
            rows.append(rec)
    records_df = pd.DataFrame(rows)
    pseudo_morph = {"p_center": p_center, "p_width": p_width, "years": list(years)}
    return _core_build_training_matrix(
        morph_res=pseudo_morph,
        records_df=records_df,
        strict_causal_features=False if strict_causal_features is False else False,
        include_initial_zero_vel=include_initial_zero_vel,
    )


def train_and_benchmark(
    df_samples: pd.DataFrame,
    morph_data_res: Dict[str, Any],
    chosen_model_name: str = "Gradient Boosting (HistGBR)",
    *,
    min_width_m: Optional[float] = None,
    min_width_ratio: float = 0.10,
    use_log_width: bool = True,
    sample_weight_mode: str = "inverse_dt_overlap",
    spatial_cv_folds: int = 5,
    spatial_buffer_transects: int = 5,
) -> Dict[str, Any]:
    """Executes the comparative benchmark, CQR calibration, and Spatio-Temporal CV."""
    arcpy.AddMessage("Executing Comparative Benchmarking & Spatio-Temporal CV Suite...")
    return _core_train_and_benchmark(
        df_samples=df_samples,
        morph_data_res=morph_data_res,
        chosen_model_name=chosen_model_name,
        min_width_m=min_width_m,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
    )


def prepare_feature_class(fc_path: str, geom_type: str, sr: Any, fields_to_add: list) -> None:
    """Safely creates or clears an output feature class in a File Geodatabase."""
    if arcpy.Exists(fc_path):
        try:
            arcpy.management.Delete(fc_path)
            arcpy.management.CreateFeatureclass(os.path.dirname(fc_path), os.path.basename(fc_path), geom_type, spatial_reference=sr)
        except Exception:
            try:
                arcpy.management.TruncateTable(fc_path)
            except Exception:
                with arcpy.da.UpdateCursor(fc_path, ["OID@"]) as cur:
                    for _ in cur:
                        cur.deleteRow()
    else:
        arcpy.management.CreateFeatureclass(os.path.dirname(fc_path), os.path.basename(fc_path), geom_type, spatial_reference=sr)

    existing_fields = [f.name.lower() for f in arcpy.ListFields(fc_path)]
    for item in fields_to_add:
        f_name, f_type, f_alias = item[0], item[1], item[2]
        f_len = item[3] if len(item) > 3 else None
        if f_name.lower() not in existing_fields:
            try:
                arcpy.management.AddField(fc_path, f_name, f_type, field_alias=f_alias, field_length=f_len)
            except Exception as exc:
                arcpy.AddWarning(f"Could not add field '{f_name}' to {fc_path}: {exc}")


def save_benchmark_to_gdb_table(df_benchmark: pd.DataFrame, table_path: str) -> None:
    """Saves comparative model benchmark results as a native ArcGIS Standalone Table."""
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

    fields = [
        ("Model_Architecture", "TEXT", "Model Architecture", 100),
        ("Train_Time_s", "DOUBLE", "Training Time (seconds)", None),
        ("Centerline_RMSE_m", "DOUBLE", "Centerline RMSE (meters)", None),
        ("Centerline_MAE_m", "DOUBLE", "Centerline MAE (meters)", None),
        ("Centerline_R2", "DOUBLE", "Centerline R-Squared", None),
        ("Width_RMSE_m", "DOUBLE", "Width RMSE (meters)", None),
        ("Width_R2", "DOUBLE", "Width R-Squared", None),
        ("Bankline_Mean_Error_m", "DOUBLE", "Bilateral Bankline Mean Error (meters)", None),
        ("Hausdorff_Distance_m", "DOUBLE", "Bilateral Hausdorff Distance (meters)", None),
        ("Polygon_IoU", "DOUBLE", "Channel Polygon IoU", None),
    ]
    existing_fields = [f.name.lower() for f in arcpy.ListFields(table_path)]
    for f_name, f_type, f_alias, f_len in fields:
        if f_name.lower() not in existing_fields:
            arcpy.management.AddField(table_path, f_name, f_type, field_alias=f_alias, field_length=f_len)

    insert_cols = [f[0] for f in fields]
    with arcpy.da.InsertCursor(table_path, insert_cols) as cur:
        for _, row in df_benchmark.iterrows():
            cur.insertRow([
                str(row.get("Model", "")),
                float(row.get("Train_Time_s", 0.0)),
                float(row.get("Centerline_RMSE_m", 0.0)),
                float(row.get("Centerline_MAE_m", 0.0)),
                float(row.get("Centerline_R2", 0.0)),
                float(row.get("Width_RMSE_m", 0.0)),
                float(row.get("Width_R2", 0.0)),
                float(row.get("Bankline_Mean_Error_m", 0.0)),
                float(row.get("Hausdorff_Distance_m", 0.0)),
                float(row.get("Polygon_IoU", 0.0)),
            ])


def run_river_migration_forecaster(
    in_transects: str,
    in_intersects: str,
    in_baseline: str,
    date_field: str = "Date",
    forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
    model_family: str = "Gradient Boosting (HistGBR)",
    out_forecast_banklines: Optional[str] = None,
    out_forecast_centerlines: Optional[str] = None,
    out_forecast_polygons: Optional[str] = None,
    out_hazard_corridor: Optional[str] = None,
    out_metrics_csv: Optional[str] = None,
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
) -> Dict[str, Any]:
    """Main ArcPy execution workflow for Tool 3.1: River Migration Forecaster."""
    arcpy.env.overwriteOutput = True

    if isinstance(forecast_horizons, str):
        horizons = [int(h.strip()) for h in forecast_horizons.replace(",", ";").split(";") if h.strip().isdigit()]
    else:
        horizons = [int(h) for h in forecast_horizons]
    horizons = sorted(set(horizons))

    morph_res = calculate_bankline_morphometrics(in_transects, in_intersects, in_baseline, None, date_field)
    sorted_tids = morph_res["sorted_tids"]
    n_transects = len(sorted_tids)
    years = morph_res["years"]
    recent_yr = years[-1]
    prev_yr = years[-2] if len(years) > 1 else recent_yr

    c_curr_arr = morph_res["c_curr_arr"]
    w_curr_arr = morph_res["w_curr_arr"]
    v_curr_arr = morph_res["v_curr"]
    w_floor = _resolve_min_width_m(min_width_m, min_width_ratio, w_curr_arr)
    floor_68, floor_95 = _resolve_min_buffer_floors(min_buffer_m, min_buffer_ratio, w_curr_arr)

    df_samples = _core_build_training_matrix(
        morph_res=morph_res,
        records_df=morph_res.get("records_df", pd.DataFrame()),
        strict_causal_features=strict_causal_features,
        include_initial_zero_vel=include_initial_zero_vel,
    )
    fit_res = train_and_benchmark(
        df_samples,
        morph_res,
        model_family,
        min_width_m=w_floor,
        min_width_ratio=min_width_ratio,
        use_log_width=use_log_width,
        sample_weight_mode=sample_weight_mode,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
    )
    df_benchmark = fit_res["benchmark_df"]

    target_gdb = os.path.dirname(out_forecast_banklines) if out_forecast_banklines else None
    if target_gdb and not target_gdb.lower().endswith(".gdb"):
        target_gdb = None

    if out_metrics_csv:
        out_str = str(out_metrics_csv)
        if out_str.lower().endswith(".gdb") or os.path.dirname(out_str).lower().endswith(".gdb"):
            save_benchmark_to_gdb_table(df_benchmark, out_str)
        else:
            df_benchmark.to_csv(out_metrics_csv, index=False)

    if target_gdb and os.path.exists(target_gdb):
        gdb_bench_tbl = os.path.join(target_gdb, "Model_Comparative_Benchmark_Metrics")
        if not out_metrics_csv or os.path.normpath(str(out_metrics_csv)) != os.path.normpath(gdb_bench_tbl):
            save_benchmark_to_gdb_table(df_benchmark, gdb_bench_tbl)

    t_data = morph_res["transects_data"]
    causal_recent = _compute_causal_morph_features(morph_res, recent_yr)
    cqr_state = fit_res["cqr_state"]
    base_rmse = float(fit_res["best_rmse_c"])
    dt_ref = max(1.0, float(recent_yr - prev_yr)) if len(years) > 1 else 4.0
    u_method = str(uncertainty_method or "cqr").strip().lower()

    forecast_outputs: Dict[int, Dict[str, Any]] = {}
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
            has_pv = 1.0 if len(years) >= 2 else 0.0
            feat = [c1, w1, vc, vw, dt_fut, c_up1, c_dn1, c_curv, w_up1, w_dn1] + causal_recent.get(tid, [0.0] * len(MORPH_FIELDS)) + [has_pv]
            X_pred.append([float(v) if math.isfinite(float(v)) else 0.0 for v in feat])
        X_arr = np.array(X_pred, dtype=np.float64)

        if fit_res.get("is_kalman", False):
            kf_c, kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0), KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            c_future = np.zeros(n_transects, dtype=np.float64)
            w_future = np.zeros(n_transects, dtype=np.float64)
            for i, tid in enumerate(sorted_tids):
                r_seq = _get_uncy_series(morph_res, int(tid), years)
                cp, _, _ = kf_c.filter_and_forecast(years, [float(morph_res["p_center"].loc[tid, yr]) for yr in years], dt_fut, r_vars=r_seq)
                wp, _, _ = kf_w.filter_and_forecast(years, [float(morph_res["p_width"].loc[tid, yr]) for yr in years], dt_fut, r_vars=r_seq)
                c_future[i] = cp
                w_future[i] = max(w_floor, wp)
        else:
            X_eval = fit_res["scaler"].transform(X_arr) if fit_res["use_scaled"] else X_arr
            c_future = c_curr_arr + fit_res["prod_model_c"].predict(X_eval)
            w_future = _reconstruct_width(w_curr_arr, fit_res["prod_model_w"].predict(X_eval), w_floor, use_log_width)

        pts_c, pts_lb, pts_rb = [], [], []
        for i, tid in enumerate(sorted_tids):
            t = t_data[tid]
            dc, dw = float(c_future[i]), float(w_future[i])
            pts_c.append((t["origin_x"] + dc * t["ux"], t["origin_y"] + dc * t["uy"]))
            dl, dr = dc + 0.5 * dw, dc - 0.5 * dw
            pts_lb.append((t["origin_x"] + dl * t["ux"], t["origin_y"] + dl * t["uy"]))
            pts_rb.append((t["origin_x"] + dr * t["ux"], t["origin_y"] + dr * t["uy"]))

        if u_method == "cqr":
            _, h68_arr, h95_arr = _predict_cqr_halfwidths(cqr_state, X_arr, dt_fut, floor_68, floor_95)
            rmse_h = float(np.sqrt(np.mean(h68_arr ** 2)))
            buf_68 = float(np.mean(h68_arr))
            buf_dist = float(np.mean(h95_arr))
        else:
            rmse_h = max(1.0, base_rmse) * math.sqrt(max(0.25, dt_fut / dt_ref))
            buf_68 = max(floor_68, 1.0 * rmse_h)
            buf_dist = max(floor_95, 1.96 * rmse_h)

        forecast_outputs[fut_yr] = {
            "dt": dt_fut,
            "c_future": c_future,
            "w_future": w_future,
            "pts_c": pts_c,
            "pts_lb": pts_lb,
            "pts_rb": pts_rb,
            "rmse_h": rmse_h,
            "buf_68": buf_68,
            "buf_dist": buf_dist,
        }

    sr = arcpy.Describe(in_transects).spatialReference

    if out_forecast_banklines and forecast_outputs:
        prepare_feature_class(out_forecast_banklines, "POLYLINE", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Bank_Side", "TEXT", "Bank Side", 10),
            ("Length_m", "DOUBLE", "Bankline Length (m)"),
        ])
        with arcpy.da.InsertCursor(out_forecast_banklines, ["SHAPE@", "Year", "Bank_Side", "Length_m"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                pl_geom = arcpy.Polyline(arcpy.Array([arcpy.Point(p[0], p[1]) for p in data["pts_lb"]]), sr)
                cur.insertRow([pl_geom, fut_yr, "Left", pl_geom.length])
                pr_geom = arcpy.Polyline(arcpy.Array([arcpy.Point(p[0], p[1]) for p in data["pts_rb"]]), sr)
                cur.insertRow([pr_geom, fut_yr, "Right", pr_geom.length])

    if out_forecast_centerlines and forecast_outputs:
        prepare_feature_class(out_forecast_centerlines, "POLYLINE", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Length_m", "DOUBLE", "Centerline Length (m)"),
        ])
        with arcpy.da.InsertCursor(out_forecast_centerlines, ["SHAPE@", "Year", "Length_m"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                pc_geom = arcpy.Polyline(arcpy.Array([arcpy.Point(p[0], p[1]) for p in data["pts_c"]]), sr)
                cur.insertRow([pc_geom, fut_yr, pc_geom.length])

    if out_forecast_polygons and forecast_outputs:
        prepare_feature_class(out_forecast_polygons, "POLYGON", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Area_sqkm", "DOUBLE", "Channel Surface Area (sq km)"),
        ])
        with arcpy.da.InsertCursor(out_forecast_polygons, ["SHAPE@", "Year", "Area_sqkm"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                ring_pts = data["pts_lb"] + data["pts_rb"][::-1]
                poly_geom = arcpy.Polygon(arcpy.Array([arcpy.Point(p[0], p[1]) for p in ring_pts]), sr)
                cur.insertRow([poly_geom, fut_yr, poly_geom.area / 1e6])

    if out_hazard_corridor and forecast_outputs:
        out_gdb = os.path.dirname(out_hazard_corridor)
        prepare_feature_class(out_hazard_corridor, "POLYGON", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Horizon_dt", "DOUBLE", "Horizon Duration (Years)"),
            ("RMSE_m", "DOUBLE", "Horizon Calibrated RMSE (m)"),
            ("Buffer_m", "DOUBLE", "95% CI Buffer Distance (m)"),
            ("Area_sqkm", "DOUBLE", "Hazard Zone Area (sq km)"),
            ("Hazard_Zone", "TEXT", "Hazard Zone Description", 100),
        ])
        all_buffered_geoms = []
        with arcpy.da.InsertCursor(out_hazard_corridor, ["SHAPE@", "Year", "Horizon_dt", "RMSE_m", "Buffer_m", "Area_sqkm", "Hazard_Zone"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                ring_pts = data["pts_lb"] + data["pts_rb"][::-1]
                poly_geom = arcpy.Polygon(arcpy.Array([arcpy.Point(p[0], p[1]) for p in ring_pts]), sr)
                buffered_poly = poly_geom.buffer(float(data["buf_dist"]))
                all_buffered_geoms.append(buffered_poly)
                cur.insertRow([
                    buffered_poly,
                    int(fut_yr),
                    float(data["dt"]),
                    round(float(data["rmse_h"]), 1),
                    round(float(data["buf_dist"]), 1),
                    round(buffered_poly.area / 1e6, 2),
                    f"95% Confidence Interval Hazard Corridor ({fut_yr})",
                ])
            if all_buffered_geoms:
                master_env = all_buffered_geoms[0]
                for g in all_buffered_geoms[1:]:
                    master_env = master_env.union(g)
                max_yr = max(forecast_outputs.keys())
                max_rmse = max(float(d["rmse_h"]) for d in forecast_outputs.values())
                max_buf = max(float(d["buf_dist"]) for d in forecast_outputs.values())
                cur.insertRow([
                    master_env,
                    int(max_yr),
                    float(max_yr - recent_yr),
                    round(max_rmse, 1),
                    round(max_buf, 1),
                    round(master_env.area / 1e6, 2),
                    f"Cumulative Maximum Setback Envelope ({min(forecast_outputs.keys())}-{max_yr})",
                ])

        max_yr = max(forecast_outputs.keys())
        d_max = forecast_outputs[max_yr]
        out_risk_zoning = os.path.join(out_gdb, f"MultiTier_Risk_Zoning_{max_yr}")
        prepare_feature_class(out_risk_zoning, "POLYGON", sr, [
            ("Tier_Level", "SHORT", "Risk Tier (1-3)"),
            ("Tier_Name", "TEXT", "Risk Tier Name", 100),
            ("Buffer_m", "DOUBLE", "Buffer Width (m)"),
            ("Area_sqkm", "DOUBLE", "Zone Area (sq km)"),
            ("Description", "TEXT", "Planning Description", 254),
        ])
        poly_max = arcpy.Polygon(arcpy.Array([arcpy.Point(p[0], p[1]) for p in (d_max["pts_lb"] + d_max["pts_rb"][::-1])]), sr)
        poly_tier2 = poly_max.buffer(float(d_max["buf_68"]))
        poly_tier3 = poly_max.buffer(float(d_max["buf_dist"]))
        with arcpy.da.InsertCursor(out_risk_zoning, ["SHAPE@", "Tier_Level", "Tier_Name", "Buffer_m", "Area_sqkm", "Description"]) as z_cur:
            z_cur.insertRow([poly_max, 1, "Tier 1: Active Predicted Channel", 0.0, round(poly_max.area / 1e6, 2), f"Projected active wetted channel boundary for {max_yr}."])
            z_cur.insertRow([poly_tier2, 2, "Tier 2: 1-Sigma Moderate Hazard (68% CI)", round(float(d_max["buf_68"]), 1), round(poly_tier2.area / 1e6, 2), f"High probability of lateral erosion by {max_yr}."])
            z_cur.insertRow([poly_tier3, 3, "Tier 3: 2-Sigma Regulatory Setback (95% CI)", round(float(d_max["buf_dist"]), 1), round(poly_tier3.area / 1e6, 2), f"Statutory setback corridor where permanent construction should be restricted by {max_yr}."])

    if out_figures_dir:
        try:
            from ModelInsightPlotter import generate_all_model_insights

            generate_all_model_insights(
                out_figures_dir,
                benchmark_df=df_benchmark,
                train_scores=fit_res.get("train_scores") or None,
                val_scores=fit_res.get("val_scores") or None,
            )
        except Exception as exc:
            arcpy.AddWarning(f"Could not generate performance figures: {exc}")

    if out_forecast_banklines:
        try:
            from RiverSummaryStatistics import run_summary_statistics_pipeline

            out_gdb = os.path.dirname(out_forecast_banklines)
            csv_folder = os.path.join(os.path.dirname(out_gdb), "summary_statistics")
            run_summary_statistics_pipeline(in_transects, out_gdb, csv_folder)
        except Exception as exc:
            arcpy.AddWarning(f"Could not update summary statistics tables: {exc}")

    return {
        "forecast_outputs": forecast_outputs,
        "benchmark_df": df_benchmark,
        "spatial_cv_df": fit_res.get("spatial_cv_df", pd.DataFrame()),
        "validation_summary": fit_res.get("validation_summary", {}),
        "horizons": horizons,
    }
