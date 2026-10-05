# -*- coding: utf-8 -*-
"""
Bankline Morphometrics & Fluvial Dynamics Engine
Extension for RiverAnalysisTools / River_Migration Toolkit
Author: Raihan Ahmad Khan / Antigravity

Calculates an expanded suite of 26 physical, hydrodynamic, and kinematic parameters
directly from multi-temporal banklines, baseline, transects, and intersection points.
Every parameter is computed for each individual transect without requiring external rasters.
"""

import os
import math
import numpy as np
import pandas as pd
import arcpy

def calculate_bankline_morphometrics(transects_fc, intersects_fc, baseline_fc, out_transects_fc=None, date_field="DSAS_date"):
    """
    Computes all 26 morphodynamic parameters and appends/updates them directly on the transects.
    If out_transects_fc is specified, outputs to that feature class. Otherwise updates transects_fc.
    """
    arcpy.AddMessage("Step 1/5: Loading transect geometries and baseline orientation...")
    
    target_fc = transects_fc
    if out_transects_fc and out_transects_fc != transects_fc:
        if arcpy.Exists(out_transects_fc):
            arcpy.management.Delete(out_transects_fc)
        arcpy.management.CopyFeatures(transects_fc, out_transects_fc)
        target_fc = out_transects_fc
    
    # 1. Load transects geometry and TransectID
    transects_data = {}
    with arcpy.da.SearchCursor(target_fc, ["TransectID", "SHAPE@"]) as cur:
        for tid, geom in cur:
            first_pt = geom.firstPoint
            last_pt = geom.lastPoint
            dx = last_pt.X - first_pt.X
            dy = last_pt.Y - first_pt.Y
            length = math.hypot(dx, dy)
            ux = dx / length if length > 0 else 1.0
            uy = dy / length if length > 0 else 0.0
            transects_data[int(tid)] = {
                "geom": geom,
                "origin_x": first_pt.X,
                "origin_y": first_pt.Y,
                "ux": ux,
                "uy": uy,
                "length": length
            }
            
    sorted_tids = sorted(transects_data.keys())
    n_transects = len(sorted_tids)
    arcpy.AddMessage(f"  - Loaded {n_transects} transects (TransectID range: {sorted_tids[0]} to {sorted_tids[-1]})")

    # 2. Extract intersection timeseries & DSAS uncertainty
    arcpy.AddMessage("Step 2/5: Extracting multi-temporal intersection distances and DSAS uncertainty...")
    raw_hits = []
    int_fields = [f.name for f in arcpy.ListFields(intersects_fc)]
    uncy_f = next((f for f in int_fields if f.lower() in ["dsas_uncy", "uncertainty", "uncy"]), None)
    search_cols = ["TransectID", "Bank_Side", date_field, "SHAPE@X", "SHAPE@Y"]
    if uncy_f:
        search_cols.append(uncy_f)

    with arcpy.da.SearchCursor(intersects_fc, search_cols) as cur:
        for row in cur:
            tid, side, dt, x, y = row[0], row[1], row[2], row[3], row[4]
            uncy_val = float(row[5]) if uncy_f and row[5] is not None else 10.0
            if tid is not None and dt is not None and side is not None:
                tid_int = int(tid)
                if tid_int in transects_data:
                    ox = transects_data[tid_int]["origin_x"]
                    oy = transects_data[tid_int]["origin_y"]
                    ux = transects_data[tid_int]["ux"]
                    uy = transects_data[tid_int]["uy"]
                    dist = (x - ox) * ux + (y - oy) * uy
                    yr = dt.year if hasattr(dt, 'year') else int(str(dt)[:4])
                    bank_side = "Left" if str(side).upper().startswith("L") else "Right"
                    raw_hits.append({
                        "TransectID": tid_int,
                        "Side": bank_side,
                        "Year": yr,
                        "Dist": dist,
                        "Uncy": uncy_val,
                        "X": x,
                        "Y": y
                    })

    df_hits = pd.DataFrame(raw_hits)
    years = sorted(df_hits['Year'].unique())
    arcpy.AddMessage(f"  - Found {len(df_hits)} intersection records across {len(years)} survey years: {years}")

    # Pivot Left, Right distances, and Uncertainty
    p_left = df_hits[df_hits['Side'] == 'Left'].pivot(index='TransectID', columns='Year', values='Dist').reindex(sorted_tids)
    p_right = df_hits[df_hits['Side'] == 'Right'].pivot(index='TransectID', columns='Year', values='Dist').reindex(sorted_tids)
    p_uncy = df_hits.pivot_table(index='TransectID', columns='Year', values='Uncy', aggfunc='mean').reindex(sorted_tids)
    
    p_left = p_left.interpolate(method='linear', limit_direction='both', axis=0).ffill(axis=1).bfill(axis=1)
    p_right = p_right.interpolate(method='linear', limit_direction='both', axis=0).ffill(axis=1).bfill(axis=1)
    p_uncy = p_uncy.interpolate(method='linear', limit_direction='both', axis=0).ffill(axis=1).bfill(axis=1)

    # 3. Derive Centerline and Width for each year
    arcpy.AddMessage("Step 3/5: Deriving centerline and channel width timeseries...")
    p_center = (p_left + p_right) / 2.0
    p_width = (p_left - p_right).abs()

    recent_yr = years[-1]
    prev_yr = years[-2] if len(years) > 1 else years[-1]
    prev2_yr = years[-3] if len(years) > 2 else prev_yr
    dt_recent = max(1.0, float(recent_yr - prev_yr))
    dt_prev = max(1.0, float(prev_yr - prev2_yr))

    # Centerline Coordinates in recent year (e.g. 2024)
    c_curr_arr = p_center[recent_yr].values
    w_curr_arr = p_width[recent_yr].values
    
    cx_curr = np.zeros(n_transects)
    cy_curr = np.zeros(n_transects)
    for i, tid in enumerate(sorted_tids):
        t = transects_data[tid]
        dist_c = c_curr_arr[i]
        cx_curr[i] = t["origin_x"] + dist_c * t["ux"]
        cy_curr[i] = t["origin_y"] + dist_c * t["uy"]

    # Left and Right bank coordinates in recent year
    lx_curr = np.zeros(n_transects)
    ly_curr = np.zeros(n_transects)
    rx_curr = np.zeros(n_transects)
    ry_curr = np.zeros(n_transects)
    for i, tid in enumerate(sorted_tids):
        t = transects_data[tid]
        dist_l = p_left[recent_yr].values[i]
        dist_r = p_right[recent_yr].values[i]
        lx_curr[i] = t["origin_x"] + dist_l * t["ux"]
        ly_curr[i] = t["origin_y"] + dist_l * t["uy"]
        rx_curr[i] = t["origin_x"] + dist_r * t["ux"]
        ry_curr[i] = t["origin_y"] + dist_r * t["uy"]

    # 4. Compute 7 Morphodynamic Parameter Families
    arcpy.AddMessage("Step 4/5: Calculating 7 morphodynamic parameter families for all transects...")
    
    # Family 1: Kinematics & Temporal Derivatives
    v_curr = (c_curr_arr - p_center[prev_yr].values) / dt_recent
    v_prev = (p_center[prev_yr].values - p_center[prev2_yr].values) / dt_prev
    accel = (v_curr - v_prev) / ((dt_recent + dt_prev) / 2.0)
    w_exp = (w_curr_arr - p_width[prev_yr].values) / dt_recent

    # Volatility, LRR, and Weighted Linear Regression (WLR) over all survey years
    volatility = np.zeros(n_transects)
    r2_linear = np.zeros(n_transects)
    wlr_c = np.zeros(n_transects)
    wlr_c_r2 = np.zeros(n_transects)
    yr_vals = np.array(years)

    for i in range(n_transects):
        c_series = p_center.iloc[i].values
        deltas = np.diff(c_series)
        volatility[i] = np.std(deltas) if len(deltas) > 0 else 0.0

        # Ordinary Least Squares (LRR)
        slope, intercept = np.polyfit(yr_vals, c_series, 1)
        y_pred = slope * yr_vals + intercept
        ss_res = np.sum((c_series - y_pred) ** 2)
        ss_tot = np.sum((c_series - np.mean(c_series)) ** 2)
        r2_linear[i] = max(0.0, 1.0 - (ss_res / ss_tot)) if ss_tot > 0 else 1.0

        # Weighted Linear Regression (WLR) with weights w_i = 1 / uncy^2
        u_series = np.maximum(0.1, p_uncy.iloc[i].values) if not p_uncy.empty else np.full(len(yr_vals), 10.0)
        w_vec = 1.0 / (u_series ** 2)
        w_sum = np.sum(w_vec)
        x_w = np.sum(w_vec * yr_vals) / w_sum
        y_w = np.sum(w_vec * c_series) / w_sum
        ss_xx = np.sum(w_vec * (yr_vals - x_w)**2)
        ss_xy = np.sum(w_vec * (yr_vals - x_w) * (c_series - y_w))
        if ss_xx > 1e-9:
            w_slope = ss_xy / ss_xx
            w_intercept = y_w - w_slope * x_w
            wlr_c[i] = w_slope
            ss_tot_w = np.sum(w_vec * (c_series - y_w)**2)
            ss_res_w = np.sum(w_vec * (c_series - (w_intercept + w_slope * yr_vals))**2)
            wlr_c_r2[i] = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-9 else 1.0
        else:
            wlr_c[i] = slope
            wlr_c_r2[i] = r2_linear[i]

    # Geodesic Metric Scale Distortion Factor (eradicate EPSG:3857 latitude scale inflation)
    sr_target = arcpy.Describe(target_fc).spatialReference
    is_web_mercator = (sr_target and getattr(sr_target, "factoryCode", 0) == 3857) or ("mercator" in (getattr(sr_target, "name", "") or "").lower())
    scale_k = 1.0 / np.cosh(np.clip(cy_curr / 6378137.0, -1.5, 1.5)) if is_web_mercator else np.ones(n_transects)

    # Family 2: Curvature Function (Menger curvature / circumcircle formula)
    def compute_menger_curvature(x_arr, y_arr):
        k_arr = np.zeros(len(x_arr))
        for i in range(1, len(x_arr) - 1):
            p1 = (x_arr[i-1], y_arr[i-1])
            p2 = (x_arr[i], y_arr[i])
            p3 = (x_arr[i+1], y_arr[i+1])
            area2 = (p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0])
            d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
            d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
            denom = d12 * d23 * d31
            if denom > 1e-4:
                k_arr[i] = (2.0 * area2) / denom
            else:
                k_arr[i] = 0.0
        k_arr[0] = k_arr[1]
        k_arr[-1] = k_arr[-2]
        return k_arr

    curv_center = compute_menger_curvature(cx_curr, cy_curr)
    curv_lb = compute_menger_curvature(lx_curr, ly_curr)
    curv_rb = compute_menger_curvature(rx_curr, ry_curr)

    # Radius of curvature and Hickin-Nanson ratio
    radius_rc = np.zeros(n_transects)
    hickin_rc_w = np.zeros(n_transects)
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
    lag_up2[:2] = curv_center[0]
    lag_up3[:3] = curv_center[0]
    lag_up4[:4] = curv_center[0]
    lag_up5[:5] = curv_center[0]

    curv_grad = np.gradient(curv_center)

    # Family 4: Local Sinuosity & Bend Position
    sinuosity_local = np.ones(n_transects)
    deflect_angle = np.zeros(n_transects)
    k_win = 5
    for i in range(n_transects):
        i_min = max(0, i - k_win)
        i_max = min(n_transects - 1, i + k_win)
        seg_lens = [math.hypot(cx_curr[j+1] - cx_curr[j], cy_curr[j+1] - cy_curr[j]) for j in range(i_min, i_max)]
        c_len = sum(seg_lens)
        chord_len = math.hypot(cx_curr[i_max] - cx_curr[i_min], cy_curr[i_max] - cy_curr[i_min])
        sinuosity_local[i] = c_len / max(chord_len, 1.0)
        
        v1x, v1y = cx_curr[i] - cx_curr[i_min], cy_curr[i] - cy_curr[i_min]
        v2x, v2y = cx_curr[i_max] - cx_curr[i], cy_curr[i_max] - cy_curr[i]
        mag1 = math.hypot(v1x, v1y)
        mag2 = math.hypot(v2x, v2y)
        if mag1 > 0 and mag2 > 0:
            cos_a = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (mag1 * mag2)))
            deflect_angle[i] = math.degrees(math.acos(cos_a))

    # Bend Relative Position (0 = entrance, 0.5 = apex, 1.0 = exit)
    bend_rel_pos = np.full(n_transects, 0.5)
    inflections = [0] + [j for j in range(1, n_transects) if (curv_center[j] * curv_center[j-1] < 0)] + [n_transects - 1]
    for b in range(len(inflections) - 1):
        idx_start = inflections[b]
        idx_end = inflections[b+1]
        b_len = max(1, idx_end - idx_start)
        for j in range(idx_start, idx_end + 1):
            bend_rel_pos[j] = (j - idx_start) / b_len

    # Family 5: Normalized Width & Migration Asymmetry
    mean_w = np.mean(w_curr_arr)
    norm_width = w_curr_arr / max(mean_w, 1.0)
    
    delta_l = p_left[recent_yr].values - p_left[prev_yr].values
    delta_r = p_right[recent_yr].values - p_right[prev_yr].values
    asymmetry_ratio = (delta_l - delta_r) / (np.abs(delta_l) + np.abs(delta_r) + 1e-3)
    asymmetry_ratio = np.clip(asymmetry_ratio, -1.0, 1.0)

    # Family 6: Meander Neck Proximity & Neck-to-Width Ratio
    neck_dist = np.full(n_transects, 10000.0)
    neck_width_ratio = np.full(n_transects, 50.0)
    pts = np.column_stack([cx_curr, cy_curr])
    
    for i in range(n_transects):
        valid_indices = [j for j in range(n_transects) if abs(i - j) > 15]
        if valid_indices:
            diffs = pts[valid_indices] - pts[i]
            dists = np.hypot(diffs[:, 0], diffs[:, 1])
            min_d = np.min(dists)
            neck_dist[i] = min_d
            neck_width_ratio[i] = min(50.0, min_d / max(w_curr_arr[i], 10.0))

    # Family 7: Spatial Variance of Displacement
    spatial_var = np.zeros(n_transects)
    for i in range(n_transects):
        i_min = max(0, i - k_win)
        i_max = min(n_transects, i + k_win + 1)
        spatial_var[i] = np.var(v_curr[i_min:i_max])

    # 5. Append/Update Fields in Target Feature Class
    arcpy.AddMessage("Step 5/5: Writing morphodynamic parameters to transect attribute table...")
    field_defs = [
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
        ("Scale_Correction_k", "DOUBLE", "Geodetic Metric Scale Factor")
    ]

    existing_fields = [f.name for f in arcpy.ListFields(target_fc)]
    for f_name, f_type, f_alias in field_defs:
        if f_name not in existing_fields:
            arcpy.management.AddField(target_fc, f_name, f_type, field_alias=f_alias)

    update_fields = ["TransectID"] + [f[0] for f in field_defs]
    tid_to_idx = {tid: i for i, tid in enumerate(sorted_tids)}
    
    with arcpy.da.UpdateCursor(target_fc, update_fields) as cur:
        for row in cur:
            tid = int(row[0])
            if tid in tid_to_idx:
                i = tid_to_idx[tid]
                row[1] = float(c_curr_arr[i])
                row[2] = float(w_curr_arr[i])
                row[3] = float(v_curr[i])
                row[4] = float(accel[i])
                row[5] = float(w_exp[i])
                row[6] = float(curv_center[i])
                row[7] = float(radius_rc[i])
                row[8] = float(hickin_rc_w[i])
                row[9] = float(curv_lb[i])
                row[10] = float(curv_rb[i])
                row[11] = float(lag_up1[i])
                row[12] = float(lag_up2[i])
                row[13] = float(lag_up3[i])
                row[14] = float(lag_up4[i])
                row[15] = float(lag_up5[i])
                row[16] = float(curv_grad[i])
                row[17] = float(sinuosity_local[i])
                row[18] = float(deflect_angle[i])
                row[19] = float(bend_rel_pos[i])
                row[20] = float(norm_width[i])
                row[21] = float(asymmetry_ratio[i])
                row[22] = float(neck_dist[i])
                row[23] = float(neck_width_ratio[i])
                row[24] = float(volatility[i])
                row[25] = float(r2_linear[i])
                row[26] = float(spatial_var[i])
                row[27] = float(wlr_c[i])
                row[28] = float(wlr_c_r2[i])
                row[29] = float(scale_k[i])
                cur.updateRow(row)

    arcpy.AddMessage(f"Successfully populated all 29 morphodynamic parameters (including WLR and Geodetic Scale Correction) across all {n_transects} transects in {target_fc}!")
    return {
        "output_fc": target_fc,
        "n_transects": n_transects,
        "years": years,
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
        "neck_width_ratio": neck_width_ratio
    }
