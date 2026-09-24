# -*- coding: utf-8 -*-
"""
River Channel Migration Forecasting & Comparative Benchmarking Engine
Extension for RiverAnalysisTools / River_Migration Toolkit
Author: Raihan Ahmad Khan / Antigravity

Self-contained machine learning forecasting framework based on the 'Centerline + Width'
formulation, preventing channel width inversion. Benchmarks Persistence, Ridge,
Random Forest, Gradient Boosting, and MLP architectures, performing hindcasting validation
and projecting future banklines, centerlines, and active channel hazard corridors.
"""

import os
import sys
import time
import math
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge, LinearRegression
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score
from scipy.spatial.distance import directed_hausdorff
import arcpy

# Add scripts directory to path if needed
scripts_dir = os.path.dirname(os.path.abspath(__file__))
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)

from BanklineMorphometrics import calculate_bankline_morphometrics

class KinematicKalmanFilter:
    """
    1D Kinematic State-Space Kalman Filter tracking position and velocity:
    x = [position, velocity]^T
    Assimilates multi-epoch satellite observations with measurement noise R.
    """
    def __init__(self, q_var=4.0, r_var=400.0):
        self.q_var = q_var
        self.r_var = r_var
        
    def filter_and_forecast(self, times, measurements, forecast_dt):
        n = len(times)
        if n < 2:
            return measurements[-1], 0.0, 100.0
            
        x = np.array([measurements[0], (measurements[1] - measurements[0]) / max(times[1] - times[0], 0.5)])
        P = np.diag([self.r_var, 50.0])
        
        for k in range(1, n):
            dt = float(times[k] - times[k-1])
            F = np.array([[1.0, dt],
                          [0.0, 1.0]])
            Q = self.q_var * np.array([[dt**3 / 3.0, dt**2 / 2.0],
                                       [dt**2 / 2.0, dt]])
            x_pred = F @ x
            P_pred = F @ P @ F.T + Q
            
            z = measurements[k]
            H = np.array([[1.0, 0.0]])
            y = z - H @ x_pred
            S = H @ P_pred @ H.T + self.r_var
            K = P_pred @ H.T / S
            
            x = x_pred + (K * y).flatten()
            P = (np.eye(2) - K @ H) @ P_pred
            
        F_fore = np.array([[1.0, forecast_dt],
                           [0.0, 1.0]])
        x_fore = F_fore @ x
        P_fore = F_fore @ P @ F_fore.T + (self.q_var * np.array([[forecast_dt**3 / 3.0, forecast_dt**2 / 2.0],
                                                                 [forecast_dt**2 / 2.0, forecast_dt]]))
        pred_pos = x_fore[0]
        pred_vel = x_fore[1]
        pred_std = math.sqrt(max(P_fore[0, 0], 1.0))
        return pred_pos, pred_vel, pred_std

MORPH_FIELDS = [
    "Curv_Center_1_m", "Radius_Rc_m", "Hickin_Rc_W", "Curv_LB_1_m", "Curv_RB_1_m",
    "Curv_Lag_Up1", "Curv_Lag_Up2", "Curv_Lag_Up3", "Curv_Lag_Up4", "Curv_Lag_Up5",
    "Curv_Grad", "Sinuosity_Local", "Deflect_Angle_deg", "Bend_Rel_Pos",
    "Norm_Width", "Asymmetry_Ratio", "Neck_Dist_m", "Neck_Width_Ratio",
    "Disp_Volatility", "Historical_LRR_R2", "Spatial_Var_Disp"
]

def build_training_matrix(p_center, p_width, transects_fc, years):
    """
    Assembles multi-interval training matrix from all pairwise historical epochs (t1 -> t2).
    """
    sorted_tids = list(p_center.index)
    n_transects = len(sorted_tids)
    
    # Load morphometrics per transect
    morph_data = {}
    with arcpy.da.SearchCursor(transects_fc, ["TransectID"] + MORPH_FIELDS) as cur:
        for row in cur:
            tid = int(row[0])
            morph_data[tid] = [float(val) if val is not None else 0.0 for val in row[1:]]

    records = []
    for idx1 in range(len(years)):
        t1 = years[idx1]
        for idx2 in range(idx1 + 1, len(years)):
            t2 = years[idx2]
            dt = float(t2 - t1)
            
            for i, tid in enumerate(sorted_tids):
                c1 = p_center.loc[tid, t1]
                w1 = p_width.loc[tid, t1]
                
                # Prior velocity at t1
                if idx1 > 0:
                    t_prior = years[idx1 - 1]
                    dt_p = float(t1 - t_prior)
                    vc = (c1 - p_center.loc[tid, t_prior]) / dt_p
                    vw = (w1 - p_width.loc[tid, t_prior]) / dt_p
                else:
                    vc = 0.0
                    vw = 0.0
                
                # Spatial context lags at t1
                i_up1 = max(0, i - 1)
                i_up2 = max(0, i - 2)
                i_dn1 = min(n_transects - 1, i + 1)
                i_dn2 = min(n_transects - 1, i + 2)
                
                c_up1 = p_center.iloc[i_up1][t1]
                c_dn1 = p_center.iloc[i_dn1][t1]
                c_curv = c1 - (c_up1 + c_dn1) / 2.0
                
                w_up1 = p_width.iloc[i_up1][t1]
                w_dn1 = p_width.iloc[i_dn1][t1]
                
                m_feats = morph_data.get(tid, [0.0] * len(MORPH_FIELDS))
                
                c2 = p_center.loc[tid, t2]
                w2 = p_width.loc[tid, t2]
                delta_c = c2 - c1
                delta_w = w2 - w1
                
                feature_vec = [
                    c1, w1, vc, vw, dt,
                    c_up1, c_dn1, c_curv, w_up1, w_dn1
                ] + m_feats
                
                records.append({
                    "TransectID": tid,
                    "t1": t1,
                    "t2": t2,
                    "dt": dt,
                    "X": feature_vec,
                    "y_c": delta_c,
                    "y_w": delta_w,
                    "c1": c1,
                    "c2": c2,
                    "w1": w1,
                    "w2": w2
                })
                
    df_all = pd.DataFrame(records)
    return df_all

def train_and_benchmark(df_samples, morph_data_res, chosen_model_name="Gradient Boosting (HistGBR)"):
    """
    Executes the comparative benchmark on hindcast validation split and fits the selected model.
    """
    arcpy.AddMessage("Executing Comparative Benchmarking Suite...")
    
    sorted_years = sorted(morph_data_res['years'])
    if len(sorted_years) >= 3:
        t_test_end = sorted_years[-1]
        t_test_start = sorted_years[-2]
        train_mask = (df_samples['t2'] <= t_test_start)
        test_mask = (df_samples['t2'] == t_test_end) & (df_samples['t1'] == t_test_start)
        if test_mask.sum() == 0:
            test_mask = (df_samples['t2'] == t_test_end)
    else:
        n_samples = len(df_samples)
        train_mask = np.zeros(n_samples, dtype=bool)
        train_mask[:int(0.7 * n_samples)] = True
        test_mask = ~train_mask

    if train_mask.sum() == 0 or test_mask.sum() == 0:
        n_samples = len(df_samples)
        train_mask = np.zeros(n_samples, dtype=bool)
        train_mask[:int(0.7 * n_samples)] = True
        test_mask = ~train_mask
        t_test_start = sorted_years[0]
    else:
        t_test_start = sorted_years[-2] if len(sorted_years) >= 2 else sorted_years[0]
    
    df_train = df_samples[train_mask]
    df_test = df_samples[test_mask]
    
    X_train = np.array(list(df_train['X']))
    y_c_train = df_train['y_c'].values
    y_w_train = df_train['y_w'].values
    
    X_test = np.array(list(df_test['X']))
    c_true_test = df_test['c2'].values
    w_true_test = df_test['w2'].values
    c_init_test = df_test['c1'].values
    w_init_test = df_test['w1'].values
    dt_test = df_test['dt'].values
    
    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)
    
    models = {
        "Persistence (Velocity Extrapolation)": {
            "type": "baseline",
            "predict": lambda X, c_init, dt: (c_init + X[:, 2] * dt, np.maximum(100.0, X[:, 1] + X[:, 3] * dt))
        },
        "Ridge Regression": {
            "type": "sklearn",
            "model_c": Ridge(alpha=10.0),
            "model_w": Ridge(alpha=10.0),
            "use_scaled": True
        },
        "Random Forest": {
            "type": "sklearn",
            "model_c": RandomForestRegressor(n_estimators=100, max_depth=8, random_state=42, n_jobs=-1),
            "model_w": RandomForestRegressor(n_estimators=100, max_depth=8, random_state=42, n_jobs=-1),
            "use_scaled": False
        },
        "Gradient Boosting (HistGBR)": {
            "type": "sklearn",
            "model_c": HistGradientBoostingRegressor(learning_rate=0.06, max_iter=250, max_leaf_nodes=15, min_samples_leaf=50, l2_regularization=10.0, random_state=42),
            "model_w": HistGradientBoostingRegressor(learning_rate=0.06, max_iter=250, max_leaf_nodes=15, min_samples_leaf=50, l2_regularization=10.0, random_state=42),
            "use_scaled": False
        },
        "Kinematic Kalman Filter (KF)": {
            "type": "kalman"
        },
        "Multi-Layer Perceptron (MLP)": {
            "type": "sklearn",
            "model_c": MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=250, early_stopping=True, random_state=42),
            "model_w": MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=250, early_stopping=True, random_state=42),
            "use_scaled": True
        }
    }
    
    benchmark_results = []
    fitted_models = {}
    
    tids = df_test['TransectID'].values
    t_data = morph_data_res['transects_data']
    
    for name, cfg in models.items():
        t0 = time.time()
        if cfg["type"] == "baseline":
            c_pred, w_pred = cfg["predict"](X_test, c_init_test, dt_test)
            train_time = 0.001
            epochs = 1
        elif cfg["type"] == "kalman":
            kf_c = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            hist_years = [yr for yr in morph_data_res['years'] if yr <= t_test_start]
            c_pred = np.zeros(len(tids))
            w_pred = np.zeros(len(tids))
            for j, tid in enumerate(tids):
                meas_c = [morph_data_res['p_center'].loc[tid, yr] for yr in hist_years]
                meas_w = [morph_data_res['p_width'].loc[tid, yr] for yr in hist_years]
                c_p, _, _ = kf_c.filter_and_forecast(hist_years, meas_c, float(dt_test[j]) if len(dt_test) > j else 4.0)
                w_p, _, _ = kf_w.filter_and_forecast(hist_years, meas_w, float(dt_test[j]) if len(dt_test) > j else 4.0)
                c_pred[j] = c_p
                w_pred[j] = max(100.0, w_p)
            train_time = time.time() - t0
            epochs = 1
        else:
            X_tr = X_train_scaled if cfg["use_scaled"] else X_train
            X_te = X_test_scaled if cfg["use_scaled"] else X_test
            
            cfg["model_c"].fit(X_tr, y_c_train)
            cfg["model_w"].fit(X_tr, y_w_train)
            train_time = time.time() - t0
            
            delta_c_pred = cfg["model_c"].predict(X_te)
            delta_w_pred = cfg["model_w"].predict(X_te)
            
            c_pred = c_init_test + delta_c_pred
            w_pred = np.maximum(100.0, w_init_test + delta_w_pred)
            epochs = getattr(cfg["model_c"], "n_iter_", 1)
            
            fitted_models[name] = {
                "model_c": cfg["model_c"],
                "model_w": cfg["model_w"],
                "use_scaled": cfg["use_scaled"]
            }
            
        rmse_c = math.sqrt(mean_squared_error(c_true_test, c_pred))
        mae_c = mean_absolute_error(c_true_test, c_pred)
        r2_c = r2_score(c_true_test, c_pred)
        
        rmse_w = math.sqrt(mean_squared_error(w_true_test, w_pred))
        mae_w = mean_absolute_error(w_true_test, w_pred)
        r2_w = r2_score(w_true_test, w_pred)
        
        # Planform Left Bankline Coordinates & Hausdorff distance
        pts_true_L = np.zeros((len(tids), 2))
        pts_pred_L = np.zeros((len(tids), 2))
        for j, tid in enumerate(tids):
            t = t_data[tid]
            dl_true = c_true_test[j] + (w_true_test[j] / 2.0)
            pts_true_L[j] = [t["origin_x"] + dl_true * t["ux"], t["origin_y"] + dl_true * t["uy"]]
            dl_pred = c_pred[j] + (w_pred[j] / 2.0)
            pts_pred_L[j] = [t["origin_x"] + dl_pred * t["ux"], t["origin_y"] + dl_pred * t["uy"]]
            
        hausdorff_L = max(directed_hausdorff(pts_pred_L, pts_true_L)[0], directed_hausdorff(pts_true_L, pts_pred_L)[0])
        mean_bank_err = np.mean(np.hypot(pts_pred_L[:, 0] - pts_true_L[:, 0], pts_pred_L[:, 1] - pts_true_L[:, 1]))
        
        arcpy.AddMessage(f"  [{name}] Train: {train_time:.2f}s | C-RMSE: {rmse_c:.1f}m | W-RMSE: {rmse_w:.1f}m | BankErr: {mean_bank_err:.1f}m | Hausdorff: {hausdorff_L:.1f}m")
        
        benchmark_results.append({
            "Model": name,
            "Train_Time_s": round(train_time, 3),
            "Epochs": int(epochs) if epochs else 1,
            "Centerline_RMSE_m": round(rmse_c, 2),
            "Centerline_MAE_m": round(mae_c, 2),
            "Centerline_R2": round(r2_c, 4),
            "Width_RMSE_m": round(rmse_w, 2),
            "Width_MAE_m": round(mae_w, 2),
            "Width_R2": round(r2_w, 4),
            "Bankline_Mean_Error_m": round(mean_bank_err, 2),
            "Hausdorff_Distance_m": round(hausdorff_L, 2)
        })
        
    df_benchmark = pd.DataFrame(benchmark_results)
    
    # Retrain selected model on 100% of historical data for future forecasting
    arcpy.AddMessage(f"\nRetraining selected model '{chosen_model_name}' on 100% of historical data ({sorted_years[0]}-{sorted_years[-1]})...")
    X_full = np.array(list(df_samples['X']))
    y_c_full = df_samples['y_c'].values
    y_w_full = df_samples['y_w'].values
    
    scaler_full = StandardScaler()
    X_full_scaled = scaler_full.fit_transform(X_full)
    
    is_kalman = (chosen_model_name == "Kinematic Kalman Filter (KF)")
    if is_kalman:
        prod_model_c = None
        prod_model_w = None
        use_scaled = False
    else:
        target_model_key = chosen_model_name if (chosen_model_name in models and models[chosen_model_name]["type"] == "sklearn") else "Gradient Boosting (HistGBR)"
        use_scaled = models[target_model_key]["use_scaled"]
        
        prod_model_c = models[target_model_key]["model_c"]
        prod_model_w = models[target_model_key]["model_w"]
        
        X_train_final = X_full_scaled if use_scaled else X_full
        prod_model_c.fit(X_train_final, y_c_full)
        prod_model_w.fit(X_train_final, y_w_full)
        
    best_key = chosen_model_name if chosen_model_name in df_benchmark['Model'].values else "Gradient Boosting (HistGBR)"
    best_rmse_val = df_benchmark.loc[df_benchmark['Model'] == best_key, 'Centerline_RMSE_m'].values[0]
    
    return {
        "benchmark_df": df_benchmark,
        "prod_model_c": prod_model_c,
        "prod_model_w": prod_model_w,
        "scaler": scaler_full,
        "use_scaled": use_scaled,
        "is_kalman": is_kalman,
        "best_rmse_c": best_rmse_val
    }

def prepare_feature_class(fc_path, geom_type, sr, fields_to_add):
    """
    Safely prepares a feature class for output:
    If it exists, clears existing rows (using Delete or TruncateTable/UpdateCursor) and ensures fields exist.
    If it doesn't exist, creates it.
    Prevents ERROR 000464 (Cannot get exclusive schema lock) when ArcGIS Pro has the layer loaded in a map.
    """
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
            except Exception as e:
                arcpy.AddWarning(f"Could not add field '{f_name}' to {fc_path}: {e}")


def save_benchmark_to_gdb_table(df_benchmark, table_path):
    """
    Saves comparative model benchmark results as a native ArcGIS Standalone Table
    inside a File Geodatabase with exact ESRI data types, aliases, and InsertCursor rows.
    """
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
        ("Bankline_Mean_Error_m", "DOUBLE", "Bankline Mean Error (meters)", None),
        ("Hausdorff_Distance_m", "DOUBLE", "Hausdorff Distance (meters)", None)
    ]
    
    existing_fields = [f.name.lower() for f in arcpy.ListFields(table_path)]
    for f_name, f_type, f_alias, f_len in fields:
        if f_name.lower() not in existing_fields:
            if f_len:
                arcpy.management.AddField(table_path, f_name, f_type, field_alias=f_alias, field_length=f_len)
            else:
                arcpy.management.AddField(table_path, f_name, f_type, field_alias=f_alias)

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
                float(row.get("Hausdorff_Distance_m", 0.0))
            ])
    arcpy.AddMessage(f"  - Saved native ArcGIS standalone table: {table_path}")

def run_river_migration_forecaster(
    in_transects,
    in_intersects,
    in_baseline,
    date_field="DSAS_date",
    forecast_horizons="2026;2030;2035;2040;2050",
    model_family="Gradient Boosting (HistGBR)",
    out_forecast_banklines=None,
    out_forecast_centerlines=None,
    out_forecast_polygons=None,
    out_hazard_corridor=None,
    out_metrics_csv=None,
    out_figures_dir=None
):
    """
    Main execution workflow for Tool 5: River Migration Forecaster.
    """
    arcpy.env.overwriteOutput = True
    arcpy.AddMessage("=" * 70)
    arcpy.AddMessage("   RIVER CHANNEL MIGRATION FORECASTING ENGINE")
    arcpy.AddMessage("=" * 70)
    
    # 1. Parse forecast horizons
    if isinstance(forecast_horizons, str):
        horizons = [int(h.strip()) for h in forecast_horizons.replace(",", ";").split(";") if h.strip().isdigit()]
    else:
        horizons = list(forecast_horizons)
    horizons = sorted(list(set(horizons)))
    arcpy.AddMessage(f"Target Forecast Horizons: {horizons}")
    
    # 2. Ensure morphodynamic parameters exist on in_transects
    existing_fields = [f.name for f in arcpy.ListFields(in_transects)]
    missing_morph = [f for f in MORPH_FIELDS if f not in existing_fields]
    if missing_morph:
        arcpy.AddMessage("Morphodynamic parameters missing from transects. Auto-generating them now...")
        morph_res = calculate_bankline_morphometrics(in_transects, in_intersects, in_baseline, None, date_field)
    else:
        morph_res = calculate_bankline_morphometrics(in_transects, in_intersects, in_baseline, None, date_field)

    sorted_tids = morph_res['sorted_tids']
    n_transects = len(sorted_tids)
    years = morph_res['years']
    recent_yr = years[-1]
    
    # 3. Build Multi-Interval Training Matrix
    arcpy.AddMessage("Step 2/6: Assembling spatial-temporal training matrix...")
    df_samples = build_training_matrix(morph_res['p_center'], morph_res['p_width'], in_transects, years)
    arcpy.AddMessage(f"  - Generated {len(df_samples)} historical transition samples across {n_transects} transects.")
    
    # 4. Comparative Benchmark & Production Model Training
    arcpy.AddMessage("Step 3/6: Benchmarking model architectures & training predictive engine...")
    fit_res = train_and_benchmark(df_samples, morph_res, model_family)
    df_benchmark = fit_res['benchmark_df']
    
    # Save Benchmark Metrics (to native ArcGIS Table in GDB and/or CSV)
    target_gdb = os.path.dirname(out_forecast_banklines) if out_forecast_banklines else None
    if target_gdb and not target_gdb.lower().endswith(".gdb"):
        target_gdb = None

    if out_metrics_csv:
        out_str = str(out_metrics_csv)
        if out_str.lower().endswith(".gdb") or (os.path.dirname(out_str).lower().endswith(".gdb")):
            save_benchmark_to_gdb_table(df_benchmark, out_str)
        else:
            df_benchmark.to_csv(out_metrics_csv, index=False)
            arcpy.AddMessage(f"  - Saved benchmark metrics table to: {out_metrics_csv}")

    # Always ensure a native ArcGIS Standalone Table is generated in the target GDB
    if target_gdb and os.path.exists(target_gdb):
        gdb_bench_tbl = os.path.join(target_gdb, "Model_Comparative_Benchmark_Metrics")
        if not out_metrics_csv or os.path.normpath(str(out_metrics_csv)) != os.path.normpath(gdb_bench_tbl):
            save_benchmark_to_gdb_table(df_benchmark, gdb_bench_tbl)
        
    # 5. Generate Multi-Horizon Forecasts from Recent Year (2024)
    arcpy.AddMessage("Step 4/6: Computing future planform coordinates across forecast horizons...")
    t_data = morph_res['transects_data']
    c_curr_arr = morph_res['c_curr_arr']
    w_curr_arr = morph_res['w_curr_arr']
    v_curr_arr = morph_res['v_curr']
    
    # Extract recent static feature vectors at 2024
    morph_data = {}
    with arcpy.da.SearchCursor(in_transects, ["TransectID"] + MORPH_FIELDS) as cur:
        for row in cur:
            tid = int(row[0])
            morph_data[tid] = [float(val) if val is not None else 0.0 for val in row[1:]]

    forecast_outputs = {}
    
    for fut_yr in horizons:
        dt_fut = float(fut_yr - recent_yr)
        if dt_fut <= 0:
            continue
            
        arcpy.AddMessage(f"  - Projecting channel state for Year {fut_yr} (horizon: +{dt_fut:.0f} years)...")
        
        # Build feature vectors for recent year
        X_pred = []
        for i, tid in enumerate(sorted_tids):
            c1 = c_curr_arr[i]
            w1 = w_curr_arr[i]
            vc = v_curr_arr[i]
            vw = (w_curr_arr[i] - morph_res['p_width'][years[-2]].values[i]) / max(1.0, float(recent_yr - years[-2]))
            
            i_up1 = max(0, i - 1)
            i_up2 = max(0, i - 2)
            i_dn1 = min(n_transects - 1, i + 1)
            i_dn2 = min(n_transects - 1, i + 2)
            
            c_up1 = c_curr_arr[i_up1]
            c_dn1 = c_curr_arr[i_dn1]
            c_curv = c1 - (c_up1 + c_dn1) / 2.0
            w_up1 = w_curr_arr[i_up1]
            w_dn1 = w_curr_arr[i_dn1]
            
            m_feats = morph_data.get(tid, [0.0] * len(MORPH_FIELDS))
            feat = [c1, w1, vc, vw, dt_fut, c_up1, c_dn1, c_curv, w_up1, w_dn1] + m_feats
            X_pred.append(feat)
            
        if fit_res.get("is_kalman", False):
            kf_c = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            kf_w = KinematicKalmanFilter(q_var=3.0, r_var=400.0)
            c_future = np.zeros(n_transects)
            w_future = np.zeros(n_transects)
            for i, tid in enumerate(sorted_tids):
                meas_c = [morph_res['p_center'].loc[tid, yr] for yr in years]
                meas_w = [morph_res['p_width'].loc[tid, yr] for yr in years]
                cp, _, _ = kf_c.filter_and_forecast(years, meas_c, dt_fut)
                wp, _, _ = kf_w.filter_and_forecast(years, meas_w, dt_fut)
                c_future[i] = cp
                w_future[i] = max(100.0, wp)
        else:
            X_pred = np.array(X_pred)
            X_pred_eval = fit_res['scaler'].transform(X_pred) if fit_res['use_scaled'] else X_pred
            delta_c = fit_res['prod_model_c'].predict(X_pred_eval)
            delta_w = fit_res['prod_model_w'].predict(X_pred_eval)
            c_future = c_curr_arr + delta_c
            w_future = np.maximum(100.0, w_curr_arr + delta_w)
        
        # Calculate coordinates along transect normals
        pts_c = []
        pts_lb = []
        pts_rb = []
        
        for i, tid in enumerate(sorted_tids):
            t = t_data[tid]
            dc = c_future[i]
            dw = w_future[i]
            
            # Centerline coordinate
            cx = t["origin_x"] + dc * t["ux"]
            cy = t["origin_y"] + dc * t["uy"]
            pts_c.append((cx, cy))
            
            # Left bank: + (W/2)
            dl = dc + (dw / 2.0)
            lx = t["origin_x"] + dl * t["ux"]
            ly = t["origin_y"] + dl * t["uy"]
            pts_lb.append((lx, ly))
            
            # Right bank: - (W/2)
            dr = dc - (dw / 2.0)
            rx = t["origin_x"] + dr * t["ux"]
            ry = t["origin_y"] + dr * t["uy"]
            pts_rb.append((rx, ry))
            
        forecast_outputs[fut_yr] = {
            "dt": dt_fut,
            "c_future": c_future,
            "w_future": w_future,
            "pts_c": pts_c,
            "pts_lb": pts_lb,
            "pts_rb": pts_rb
        }

    # 6. Construct Spatial GIS Geometries
    arcpy.AddMessage("Step 5/6: Constructing vector polylines, channel polygons, and hazard buffers...")
    sr = arcpy.Describe(in_transects).spatialReference

    # A. Forecast Banklines Feature Class
    if out_forecast_banklines:
        prepare_feature_class(out_forecast_banklines, "POLYLINE", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Bank_Side", "TEXT", "Bank Side", 10),
            ("Length_m", "DOUBLE", "Bankline Length (m)")
        ])
        with arcpy.da.InsertCursor(out_forecast_banklines, ["SHAPE@", "Year", "Bank_Side", "Length_m"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                pl_arr = arcpy.Array([arcpy.Point(p[0], p[1]) for p in data["pts_lb"]])
                pl_geom = arcpy.Polyline(pl_arr, sr)
                cur.insertRow([pl_geom, fut_yr, "Left", pl_geom.length])
                pr_arr = arcpy.Array([arcpy.Point(p[0], p[1]) for p in data["pts_rb"]])
                pr_geom = arcpy.Polyline(pr_arr, sr)
                cur.insertRow([pr_geom, fut_yr, "Right", pr_geom.length])
        arcpy.AddMessage(f"  - Forecast Banklines created: {out_forecast_banklines}")

    # B. Forecast Centerlines Feature Class
    if out_forecast_centerlines:
        prepare_feature_class(out_forecast_centerlines, "POLYLINE", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Length_m", "DOUBLE", "Centerline Length (m)")
        ])
        with arcpy.da.InsertCursor(out_forecast_centerlines, ["SHAPE@", "Year", "Length_m"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                pc_arr = arcpy.Array([arcpy.Point(p[0], p[1]) for p in data["pts_c"]])
                pc_geom = arcpy.Polyline(pc_arr, sr)
                cur.insertRow([pc_geom, fut_yr, pc_geom.length])
        arcpy.AddMessage(f"  - Forecast Centerlines created: {out_forecast_centerlines}")

    # C. Forecast River Polygons Feature Class
    if out_forecast_polygons:
        prepare_feature_class(out_forecast_polygons, "POLYGON", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Area_sqkm", "DOUBLE", "Channel Surface Area (sq km)")
        ])
        with arcpy.da.InsertCursor(out_forecast_polygons, ["SHAPE@", "Year", "Area_sqkm"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                ring_pts = data["pts_lb"] + data["pts_rb"][::-1]
                ring_arr = arcpy.Array([arcpy.Point(p[0], p[1]) for p in ring_pts])
                poly_geom = arcpy.Polygon(ring_arr, sr)
                cur.insertRow([poly_geom, fut_yr, poly_geom.area / 1e6])
        arcpy.AddMessage(f"  - Forecast River Channel Polygons created: {out_forecast_polygons}")

    # D. Erosion Hazard Corridor 95% Confidence Interval Buffers (Dynamic Per-Horizon + Master Envelope)
    if out_hazard_corridor:
        out_gdb = os.path.dirname(out_hazard_corridor)
        prepare_feature_class(out_hazard_corridor, "POLYGON", sr, [
            ("Year", "LONG", "Forecast Year"),
            ("Horizon_dt", "DOUBLE", "Horizon Duration (Years)"),
            ("RMSE_m", "DOUBLE", "Horizon Calibrated RMSE (m)"),
            ("Buffer_m", "DOUBLE", "95% CI Buffer Distance (m)"),
            ("Area_sqkm", "DOUBLE", "Hazard Zone Area (sq km)"),
            ("Hazard_Zone", "TEXT", "Hazard Zone Description", 100)
        ])
        
        base_rmse = float(fit_res['best_rmse_c'])
        all_buffered_geoms = []
        
        arcpy.AddMessage(f"  - Generating Dynamic Multi-Horizon 95% CI Hazard Polygons...")
        with arcpy.da.InsertCursor(out_hazard_corridor, ["SHAPE@", "Year", "Horizon_dt", "RMSE_m", "Buffer_m", "Area_sqkm", "Hazard_Zone"]) as cur:
            for fut_yr, data in forecast_outputs.items():
                dt_fut = float(data["dt"])
                # Scale RMSE using multi-horizon empirical scaling curve
                rmse_h = base_rmse * min(1.30, max(0.70, (dt_fut / 4.0)**0.22))
                buf_dist = max(300.0, 1.96 * rmse_h)
                
                # Active channel polygon ring
                ring_pts = data["pts_lb"] + data["pts_rb"][::-1]
                ring_arr = arcpy.Array([arcpy.Point(p[0], p[1]) for p in ring_pts])
                poly_geom = arcpy.Polygon(ring_arr, sr)
                
                buffered_poly = poly_geom.buffer(buf_dist)
                all_buffered_geoms.append(buffered_poly)
                
                area_sqkm = round(buffered_poly.area / 1e6, 2)
                cur.insertRow([
                    buffered_poly,
                    int(fut_yr),
                    dt_fut,
                    round(rmse_h, 1),
                    round(buf_dist, 1),
                    area_sqkm,
                    f"95% Confidence Interval Hazard Corridor ({fut_yr})"
                ])
                arcpy.AddMessage(f"    * Horizon {fut_yr} (+{dt_fut:.0f} yr): RMSE = {rmse_h:.1f} m | Buffer = {buf_dist:.1f} m | Area = {area_sqkm:.1f} sq km")
                
            # Master Cumulative Maximum Setback Envelope (Union of all years)
            if all_buffered_geoms:
                master_envelope = all_buffered_geoms[0]
                for g in all_buffered_geoms[1:]:
                    master_envelope = master_envelope.union(g)
                master_area = round(master_envelope.area / 1e6, 2)
                cur.insertRow([
                    master_envelope,
                    int(max(horizons)),
                    float(max(horizons) - recent_yr),
                    round(base_rmse * 1.25, 1),
                    round(1.96 * base_rmse * 1.25, 1),
                    master_area,
                    f"Cumulative Maximum Setback Envelope ({min(horizons)}-{max(horizons)})"
                ])
                arcpy.AddMessage(f"    * Master Cumulative Setback Envelope: {master_area:.1f} sq km total corridor")
        arcpy.AddMessage(f"  - Dynamic Multi-Horizon Hazard Corridors created: {out_hazard_corridor}")
        
        # E. Multi-Tier Planning Risk Zoning (2050 Master Horizons)
        out_risk_zoning = os.path.join(out_gdb, "MultiTier_Risk_Zoning_2050")
        prepare_feature_class(out_risk_zoning, "POLYGON", sr, [
            ("Tier_Level", "SHORT", "Risk Tier (1-3)"),
            ("Tier_Name", "TEXT", "Risk Tier Name", 100),
            ("Buffer_m", "DOUBLE", "Buffer Width (m)"),
            ("Area_sqkm", "DOUBLE", "Zone Area (sq km)"),
            ("Description", "TEXT", "Planning Description", 254)
        ])
        
        max_yr = max(horizons)
        if max_yr in forecast_outputs:
            data_max = forecast_outputs[max_yr]
            ring_pts_max = data_max["pts_lb"] + data_max["pts_rb"][::-1]
            poly_max = arcpy.Polygon(arcpy.Array([arcpy.Point(p[0], p[1]) for p in ring_pts_max]), sr)
            
            rmse_max = base_rmse * min(1.30, max(0.70, (float(max_yr - recent_yr) / 4.0)**0.22))
            buf_68 = max(150.0, 1.0 * rmse_max)
            buf_95 = max(300.0, 1.96 * rmse_max)
            
            poly_tier1 = poly_max
            poly_tier2 = poly_max.buffer(buf_68)
            poly_tier3 = poly_max.buffer(buf_95)
            
            with arcpy.da.InsertCursor(out_risk_zoning, ["SHAPE@", "Tier_Level", "Tier_Name", "Buffer_m", "Area_sqkm", "Description"]) as z_cur:
                z_cur.insertRow([
                    poly_tier1,
                    1,
                    "Tier 1: Active Predicted Channel",
                    0.0,
                    round(poly_tier1.area / 1e6, 2),
                    f"Core Inundation Footprint: Projected active wetted channel boundary for {max_yr}."
                ])
                z_cur.insertRow([
                    poly_tier2,
                    2,
                    "Tier 2: 1-Sigma Moderate Hazard (68% CI)",
                    round(buf_68, 1),
                    round(poly_tier2.area / 1e6, 2),
                    f"Moderate Risk Zone: High probability of bank failure and lateral erosion by {max_yr}."
                ])
                z_cur.insertRow([
                    poly_tier3,
                    3,
                    "Tier 3: 2-Sigma Regulatory Setback (95% CI)",
                    round(buf_95, 1),
                    round(poly_tier3.area / 1e6, 2),
                    f"Extreme Planning Limit: Statutory setback corridor where permanent construction should be restricted by {max_yr}."
                ])
            arcpy.AddMessage(f"  - Multi-Tier Planning Risk Zoning created: {out_risk_zoning}")

    # 7. Generate Automated Model Training & Performance Visual Analytics
    if out_figures_dir:
        arcpy.AddMessage(f"\nStep 6/7: Generating publication-grade model performance insight figures in: {out_figures_dir}...")
        try:
            from ModelInsightPlotter import generate_all_model_insights
            generate_all_model_insights(
                out_figures_dir,
                train_scores=getattr(fit_res.get('prod_model_c'), 'train_score_', None),
                val_scores=getattr(fit_res.get('prod_model_c'), 'validation_score_', None)
            )
            arcpy.AddMessage("  - Successfully generated 8 visual performance figures!")
        except Exception as e:
            arcpy.AddWarning(f"Could not generate performance figures: {e}")

    # 8. Automatically generate or update Summary Statistics Tables
    if out_forecast_banklines:
        try:
            from RiverSummaryStatistics import run_summary_statistics_pipeline
            out_gdb = os.path.dirname(out_forecast_banklines)
            csv_folder = os.path.join(os.path.dirname(out_gdb), "summary_statistics")
            run_summary_statistics_pipeline(in_transects, out_gdb, csv_folder)
        except Exception as e:
            arcpy.AddWarning(f"Could not update summary statistics tables: {e}")

    arcpy.AddMessage("\nStep 7/7: Channel Migration Forecasting Completed Successfully!")
    return {
        "forecast_outputs": forecast_outputs,
        "benchmark_df": df_benchmark,
        "horizons": horizons
    }
