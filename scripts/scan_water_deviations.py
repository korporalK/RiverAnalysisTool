#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/scan_water_deviations.py

Audits and scans river banklines for spatial deviations from reference water boundaries.
Key Capabilities:
  1. Primary reference: Step 2 active channel polygons (Step2_Reach_Span_Filtered).
  2. Densifies banklines to <= 10 m vertex spacing.
  3. Scans EVERY feature (all OIDs, handles multi-part geometries).
  4. Configurable deviation threshold defaulting to 100 m.
  5. Contiguous cluster detection with station-based spatial bounds.
  6. Writes timestamped, auditable CSVs.
  7. Standalone / integrated comparative mode (--compare before.csv after.csv)
     to measure change in the number, length, and severity of > 100 m clusters.
  8. Config-driven architecture (zero hardcoded paths, uses scanner_config.json).
"""

import os
import sys
import math
import time
import json
import argparse
import datetime
import numpy as np
import pandas as pd
from typing import List, Tuple, Dict, Any, Optional

import shapely
from shapely.geometry import shape, Point, LineString, Polygon, MultiPolygon, MultiLineString
from shapely.strtree import STRtree
import arcpy

if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
if hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass


def get_default_repo_root() -> str:
    """Discovers repo root relative to this script."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Loads JSON config file or falls back to repository defaults."""
    repo_root = get_default_repo_root()
    default_config_file = os.path.join(repo_root, "scripts", "scanner_config.json")
    
    cfg = {
        "gdb_prod": os.path.join(repo_root, "Ganga.gdb"),
        "gdb_intermediates": os.path.join(repo_root, "Ganga_Intermediates.gdb"),
        "gdb_test": os.path.join(repo_root, "Ganga_Intermediate1.gdb"),
        "guide_fc": "Ganga_Centerline_Simplified",
        "water_fc": "Step2_Reach_Span_Filtered",
        "water_secondary_fc": "Step1_Raw_Water_Polygons",
        "left_bank_fc": "test_jordan_lb",
        "right_bank_fc": "test_jordan_rb",
        "threshold_m": 100.0,
        "densify_step_m": 10.0,
        "cluster_gap_m": 200.0
    }
    
    target_file = config_path if config_path and os.path.exists(config_path) else default_config_file
    if os.path.exists(target_file):
        try:
            with open(target_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                for k, v in loaded.items():
                    # If path is relative, resolve against repo_root
                    if isinstance(v, str) and (v.endswith(".gdb") or os.path.isdir(v)):
                        if not os.path.isabs(v):
                            v = os.path.join(repo_root, v)
                    cfg[k] = v
        except Exception as e:
            print(f"[Warning] Failed to parse config file {target_file}: {e}")
            
    return cfg


def densify_line(line: LineString, max_step: float = 10.0) -> LineString:
    """
    Subdivides line segments so that no segment length exceeds max_step meters.
    Preserves all original vertices and linear geometry exactly.
    """
    coords = list(line.coords)
    if len(coords) < 2:
        return line
    new_coords = [coords[0]]
    for i in range(len(coords) - 1):
        p1 = coords[i]
        p2 = coords[i + 1]
        dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if dist > max_step:
            num_segments = int(math.ceil(dist / max_step))
            for s in range(1, num_segments):
                frac = s / float(num_segments)
                new_coords.append((
                    p1[0] + frac * (p2[0] - p1[0]),
                    p1[1] + frac * (p2[1] - p1[1])
                ))
        new_coords.append(p2)
    return LineString(new_coords)


def load_guide_line(guide_fc_path: str) -> Optional[LineString]:
    """Loads guide centerline for projecting station coordinates."""
    if not arcpy.Exists(guide_fc_path):
        return None
    with arcpy.da.SearchCursor(guide_fc_path, ["SHAPE@"]) as cur:
        for row in cur:
            g = shape(row[0].__geo_interface__)
            if isinstance(g, MultiLineString):
                return LineString([c for part in g.geoms for c in part.coords])
            elif isinstance(g, LineString):
                return g
    return None


def load_water_polygons(water_fc_path: str) -> List[Polygon]:
    """Loads all water polygons from a feature class into a list of Polygon objects."""
    polys = []
    if not arcpy.Exists(water_fc_path):
        raise FileNotFoundError(f"Water feature class not found: {water_fc_path}")
    with arcpy.da.SearchCursor(water_fc_path, ["SHAPE@"]) as cur:
        for row in cur:
            geom = row[0]
            if geom is None:
                continue
            g = shape(geom.__geo_interface__)
            if isinstance(g, Polygon):
                polys.append(g)
            elif isinstance(g, MultiPolygon):
                polys.extend(list(g.geoms))
    return polys


def scan_feature_deviations(
    line_geom: LineString,
    water_tree: STRtree,
    water_polys: np.ndarray,
    guide_line: Optional[LineString],
    threshold_m: float = 100.0,
    densify_step_m: float = 10.0,
    cluster_gap_m: float = 200.0,
    bank_side: str = "Unknown",
    feature_oid: int = 1
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Densifies a single bankline feature to <= densify_step_m, computes exact distance
    to water polygons, and detects contiguous clusters of deviation > threshold_m.
    """
    # 1. Densify
    dense_line = densify_line(line_geom, max_step=densify_step_m)
    coords = np.array(dense_line.coords)
    n_pts = len(coords)
    if n_pts == 0:
        return [], {}

    # 2. Cumulative distance along bankline
    deltas = np.hypot(np.diff(coords[:, 0]), np.diff(coords[:, 1]))
    cum_bank_dist = np.insert(np.cumsum(deltas), 0, 0.0)

    # 3. Vectorized distance query using Shapely 2 STRtree
    pts_geom = np.array([Point(x, y) for x, y in coords])
    nearest_poly_indices = water_tree.nearest(pts_geom)
    dists = shapely.distance(pts_geom, water_polys[nearest_poly_indices])

    # 4. Project station coordinates along guide line if available
    stations_km = np.zeros(n_pts, dtype=float)
    if guide_line is not None:
        for i in range(n_pts):
            stations_km[i] = guide_line.project(pts_geom[i]) / 1000.0

    # 5. Overall vertex statistics for this feature
    feature_stats = {
        "Bank_Side": bank_side,
        "Feature_OID": feature_oid,
        "Total_Length_km": float(cum_bank_dist[-1] / 1000.0),
        "N_Samples": int(n_pts),
        "Min_Dist_m": float(np.min(dists)),
        "P50_Dist_m": float(np.percentile(dists, 50)),
        "P90_Dist_m": float(np.percentile(dists, 90)),
        "P95_Dist_m": float(np.percentile(dists, 95)),
        "P99_Dist_m": float(np.percentile(dists, 99)),
        "Max_Dist_m": float(np.max(dists)),
        "Pct_LE_10m": float(np.mean(dists <= 10.0) * 100.0),
        "Pct_LE_20m": float(np.mean(dists <= 20.0) * 100.0),
        "Pct_LE_50m": float(np.mean(dists <= 50.0) * 100.0),
        "Pct_LE_100m": float(np.mean(dists <= 100.0) * 100.0),
        "Bank_Len_GT_100m_km": float(np.sum(dists > 100.0) * densify_step_m / 1000.0),
        "Bank_Len_GT_400m_km": float(np.sum(dists > 400.0) * densify_step_m / 1000.0),
    }

    # 6. Cluster identification for vertices exceeding threshold_m
    dev_indices = np.where(dists > threshold_m)[0]
    if len(dev_indices) == 0:
        return [], feature_stats

    clusters = []
    curr_cluster = [dev_indices[0]]

    for idx in dev_indices[1:]:
        prev_idx = curr_cluster[-1]
        gap_along_bank = cum_bank_dist[idx] - cum_bank_dist[prev_idx]
        if gap_along_bank <= cluster_gap_m:
            curr_cluster.append(idx)
        else:
            clusters.append(curr_cluster)
            curr_cluster = [idx]
    if curr_cluster:
        clusters.append(curr_cluster)

    cluster_records = []
    for c_id, c_indices in enumerate(clusters, start=1):
        c_idx_arr = np.array(c_indices)
        c_dists = dists[c_idx_arr]
        
        idx_peak = c_idx_arr[np.argmax(c_dists)]
        peak_x, peak_y = coords[idx_peak, 0], coords[idx_peak, 1]
        
        b_start_m = cum_bank_dist[c_indices[0]]
        b_end_m = cum_bank_dist[c_indices[-1]]
        cluster_len_m = max(float(b_end_m - b_start_m), float(len(c_indices) * densify_step_m))
        
        st_start = stations_km[c_indices[0]] if guide_line is not None else 0.0
        st_end = stations_km[c_indices[-1]] if guide_line is not None else 0.0
        peak_st = stations_km[idx_peak] if guide_line is not None else 0.0
        
        # Ensure st_start <= st_end
        if st_start > st_end:
            st_start, st_end = st_end, st_start

        record = {
            "Bank_Side": bank_side,
            "Feature_OID": feature_oid,
            "Cluster_ID": f"{bank_side[:2].upper()}_{feature_oid}_{c_id:03d}",
            "Station_Start_km": round(float(st_start), 3),
            "Station_End_km": round(float(st_end), 3),
            "Bank_Station_Start_km": round(float(b_start_m / 1000.0), 3),
            "Bank_Station_End_km": round(float(b_end_m / 1000.0), 3),
            "Cluster_Length_m": round(float(cluster_len_m), 1),
            "N_Vertices": int(len(c_indices)),
            "Min_Dev_m": round(float(np.min(c_dists)), 1),
            "P50_Dev_m": round(float(np.percentile(c_dists, 50)), 1),
            "P90_Dev_m": round(float(np.percentile(c_dists, 90)), 1),
            "P95_Dev_m": round(float(np.percentile(c_dists, 95)), 1),
            "P99_Dev_m": round(float(np.percentile(c_dists, 99)), 1),
            "Max_Dev_m": round(float(np.max(c_dists)), 1),
            "Peak_Station_km": round(float(peak_st), 3),
            "Peak_X": round(float(peak_x), 1),
            "Peak_Y": round(float(peak_y), 1)
        }
        cluster_records.append(record)

    return cluster_records, feature_stats


def scan_bankline_fc(
    fc_path: str,
    bank_side: str,
    water_tree: STRtree,
    water_polys: np.ndarray,
    guide_line: Optional[LineString],
    threshold_m: float = 100.0,
    densify_step_m: float = 10.0,
    cluster_gap_m: float = 200.0
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Scans EVERY feature in the given bankline feature class."""
    if not arcpy.Exists(fc_path):
        print(f"[Warning] Feature class not found: {fc_path}")
        return [], []

    all_clusters = []
    all_feature_stats = []

    count = int(arcpy.management.GetCount(fc_path)[0])
    print(f"Scanning {bank_side} ({os.path.basename(fc_path)}): {count} feature(s)...")

    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for row in cur:
            oid = row[0]
            geom = row[1]
            if geom is None:
                continue
            shp = shape(geom.__geo_interface__)
            lines_to_scan = []
            if isinstance(shp, LineString):
                lines_to_scan.append(shp)
            elif isinstance(shp, MultiLineString):
                lines_to_scan.extend(list(shp.geoms))

            for part_id, line in enumerate(lines_to_scan, start=1):
                if line.is_empty or line.length < 1.0:
                    continue
                clusters, f_stats = scan_feature_deviations(
                    line_geom=line,
                    water_tree=water_tree,
                    water_polys=water_polys,
                    guide_line=guide_line,
                    threshold_m=threshold_m,
                    densify_step_m=densify_step_m,
                    cluster_gap_m=cluster_gap_m,
                    bank_side=bank_side,
                    feature_oid=oid
                )
                if clusters:
                    all_clusters.extend(clusters)
                if f_stats:
                    f_stats["Part_Index"] = part_id
                    all_feature_stats.append(f_stats)

    return all_clusters, all_feature_stats


def run_deviation_scan(args: argparse.Namespace) -> str:
    """Executes the bankline deviation scan and writes a timestamped CSV."""
    cfg = load_config(args.config)
    
    # Resolve parameters from CLI or config
    gdb_test = args.gdb_test or cfg.get("gdb_test")
    gdb_inter = args.gdb_inter or cfg.get("gdb_intermediates")
    gdb_prod = args.gdb_prod or cfg.get("gdb_prod")
    
    threshold_m = args.threshold if args.threshold is not None else float(cfg.get("threshold_m", 100.0))
    densify_step_m = args.densify_step if args.densify_step is not None else float(cfg.get("densify_step_m", 10.0))
    cluster_gap_m = args.cluster_gap if args.cluster_gap is not None else float(cfg.get("cluster_gap_m", 200.0))
    
    water_fc_name = args.water_fc or (cfg.get("water_secondary_fc") if args.secondary else cfg.get("water_fc", "Step2_Reach_Span_Filtered"))
    water_fc_path = os.path.join(gdb_inter, water_fc_name) if not os.path.isabs(water_fc_name) else water_fc_name
    
    lb_fc_name = args.lb_fc or cfg.get("left_bank_fc", "test_jordan_lb")
    lb_fc_path = os.path.join(gdb_test, lb_fc_name) if not os.path.isabs(lb_fc_name) else lb_fc_name
    
    rb_fc_name = args.rb_fc or cfg.get("right_bank_fc", "test_jordan_rb")
    rb_fc_path = os.path.join(gdb_test, rb_fc_name) if not os.path.isabs(rb_fc_name) else rb_fc_name
    
    guide_fc_name = args.guide_fc or cfg.get("guide_fc", "Ganga_Centerline_Simplified")
    guide_fc_path = os.path.join(gdb_prod, guide_fc_name) if not os.path.isabs(guide_fc_name) else guide_fc_name

    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    
    print("\n" + "=" * 80)
    print("FLUVIAL BANKLINE WATER DEVIATION SCANNER (STRICT READ-ONLY AUDIT)")
    print("=" * 80)
    print(f"Timestamp:              {timestamp}")
    print(f"Deviation Threshold:    {threshold_m:.1f} m")
    print(f"Vertex Densification:   <= {densify_step_m:.1f} m")
    print(f"Cluster Join Gap:       <= {cluster_gap_m:.1f} m")
    print(f"Reference Water FC:     {water_fc_path}")
    print(f"Left Bank FC:           {lb_fc_path}")
    print(f"Right Bank FC:          {rb_fc_path}")
    print(f"Guide Centerline FC:    {guide_fc_path}")
    print("=" * 80)

    # 1. Load Guide Line
    print("\nLoading guide centerline for station projections...")
    t0 = time.time()
    guide_line = load_guide_line(guide_fc_path)
    if guide_line is not None:
        print(f"  Guide line loaded: {guide_line.length / 1000.0:.2f} km")
    else:
        print("  [Warning] Guide line not loaded; station references will default to 0.0.")

    # 2. Load Reference Water Polygons
    print(f"\nLoading reference water polygons from {os.path.basename(water_fc_path)}...")
    water_polys_list = load_water_polygons(water_fc_path)
    print(f"  Loaded {len(water_polys_list)} water polygons in {time.time() - t0:.2f}s.")
    print("  Building STRtree spatial index...")
    t_tree = time.time()
    water_polys_arr = np.array(water_polys_list)
    water_tree = STRtree(water_polys_arr)
    print(f"  STRtree built in {time.time() - t_tree:.2f}s.")

    # 3. Scan Left and Right Banks
    all_clusters = []
    all_stats = []

    # Left Bank
    lb_clusters, lb_stats = scan_bankline_fc(
        fc_path=lb_fc_path,
        bank_side="Left Bank",
        water_tree=water_tree,
        water_polys=water_polys_arr,
        guide_line=guide_line,
        threshold_m=threshold_m,
        densify_step_m=densify_step_m,
        cluster_gap_m=cluster_gap_m
    )
    all_clusters.extend(lb_clusters)
    all_stats.extend(lb_stats)

    # Right Bank
    rb_clusters, rb_stats = scan_bankline_fc(
        fc_path=rb_fc_path,
        bank_side="Right Bank",
        water_tree=water_tree,
        water_polys=water_polys_arr,
        guide_line=guide_line,
        threshold_m=threshold_m,
        densify_step_m=densify_step_m,
        cluster_gap_m=cluster_gap_m
    )
    all_clusters.extend(rb_clusters)
    all_stats.extend(rb_stats)

    # 4. Console Summary
    print("\n" + "=" * 80)
    print("OVERALL SCAN RESULTS (VERTICES DENSIFIED TO <= 10m)")
    print("=" * 80)
    for s in all_stats:
        b_name = s['Bank_Side']
        oid = s['Feature_OID']
        print(f"\n[{b_name} - OID {oid}] Length: {s['Total_Length_km']:.2f} km | Samples: {s['N_Samples']}")
        print(f"  Min: {s['Min_Dist_m']:.1f}m | P50: {s['P50_Dist_m']:.1f}m | P90: {s['P90_Dist_m']:.1f}m | P95: {s['P95_Dist_m']:.1f}m | P99: {s['P99_Dist_m']:.1f}m | Max: {s['Max_Dist_m']:.1f}m")
        print(f"  Fraction <=10m: {s['Pct_LE_10m']:.1f}% | <=20m: {s['Pct_LE_20m']:.1f}% | <=50m: {s['Pct_LE_50m']:.1f}% | <=100m: {s['Pct_LE_100m']:.1f}%")
        print(f"  Bank length > 100m from water: {s['Bank_Len_GT_100m_km']:.2f} km | > 400m from water: {s['Bank_Len_GT_400m_km']:.2f} km")

    print("\n" + "=" * 80)
    print(f"DEVIATION CLUSTERS (> {threshold_m:.1f}m): TOTAL = {len(all_clusters)}")
    print("=" * 80)
    lb_c_count = sum(1 for c in all_clusters if c['Bank_Side'] == 'Left Bank')
    rb_c_count = sum(1 for c in all_clusters if c['Bank_Side'] == 'Right Bank')
    lb_c_len = sum(c['Cluster_Length_m'] for c in all_clusters if c['Bank_Side'] == 'Left Bank') / 1000.0
    rb_c_len = sum(c['Cluster_Length_m'] for c in all_clusters if c['Bank_Side'] == 'Right Bank') / 1000.0
    print(f"  Left Bank:  {lb_c_count:3d} clusters | Total Cluster Length: {lb_c_len:6.2f} km")
    print(f"  Right Bank: {rb_c_count:3d} clusters | Total Cluster Length: {rb_c_len:6.2f} km")
    print(f"  Combined:   {len(all_clusters):3d} clusters | Total Cluster Length: {(lb_c_len + rb_c_len):6.2f} km")

    if all_clusters:
        print("\nTop 10 Largest Deviation Clusters (by Peak Deviation):")
        top_devs = sorted(all_clusters, key=lambda x: x['Max_Dev_m'], reverse=True)[:10]
        print(f"{'Cluster ID':<14} {'Bank':<12} {'Station Range (km)':<22} {'Length (m)':<12} {'P50 (m)':<9} {'Max Dev (m)':<12} {'Peak Station':<12}")
        print("-" * 95)
        for c in top_devs:
            st_r = f"{c['Station_Start_km']:.1f} - {c['Station_End_km']:.1f}"
            print(f"{c['Cluster_ID']:<14} {c['Bank_Side']:<12} {st_r:<22} {c['Cluster_Length_m']:<12.1f} {c['P50_Dev_m']:<9.1f} {c['Max_Dev_m']:<12.1f} {c['Peak_Station_km']:<12.1f}")

    # 5. Output CSV
    out_dir = args.out_dir or os.path.join(get_default_repo_root(), "scripts")
    os.makedirs(out_dir, exist_ok=True)
    if args.out_csv:
        out_csv = args.out_csv
    else:
        out_csv = os.path.join(out_dir, f"water_deviations_{water_fc_name}_{int(threshold_m)}m_{timestamp}.csv")

    df_out = pd.DataFrame(all_clusters)
    if not df_out.empty:
        # Add metadata headers
        df_out.insert(0, "Scan_Timestamp", timestamp)
        df_out.insert(1, "Reference_Water", water_fc_name)
        df_out.insert(2, "Threshold_m", threshold_m)
        df_out.to_csv(out_csv, index=False)
        print(f"\nSaved {len(df_out)} deviation cluster records to:")
        print(f"  -> {out_csv}")
    else:
        # Empty dataframe with standard schema
        cols = [
            "Scan_Timestamp", "Reference_Water", "Threshold_m", "Bank_Side", "Feature_OID",
            "Cluster_ID", "Station_Start_km", "Station_End_km", "Bank_Station_Start_km",
            "Bank_Station_End_km", "Cluster_Length_m", "N_Vertices", "Min_Dev_m", "P50_Dev_m",
            "P90_Dev_m", "P95_Dev_m", "P99_Dev_m", "Max_Dev_m", "Peak_Station_km", "Peak_X", "Peak_Y"
        ]
        df_empty = pd.DataFrame(columns=cols)
        df_empty.to_csv(out_csv, index=False)
        print(f"\nZero deviation clusters > {threshold_m}m detected! Saved schema to:")
        print(f"  -> {out_csv}")

    return out_csv


def compare_deviation_csvs(csv_before: str, csv_after: str):
    """
    Compares two deviation cluster CSVs (before vs after), measuring the changes
    in cluster count, total length, and maximum severity.
    """
    if not os.path.exists(csv_before):
        raise FileNotFoundError(f"Before CSV not found: {csv_before}")
    if not os.path.exists(csv_after):
        raise FileNotFoundError(f"After CSV not found: {csv_after}")

    df_b = pd.read_csv(csv_before)
    df_a = pd.read_csv(csv_after)

    ref_b = df_b['Reference_Water'].iloc[0] if 'Reference_Water' in df_b.columns and len(df_b) > 0 else "Unknown"
    ref_a = df_a['Reference_Water'].iloc[0] if 'Reference_Water' in df_a.columns and len(df_a) > 0 else "Unknown"
    thresh_b = df_b['Threshold_m'].iloc[0] if 'Threshold_m' in df_b.columns and len(df_b) > 0 else 100.0
    thresh_a = df_a['Threshold_m'].iloc[0] if 'Threshold_m' in df_a.columns and len(df_a) > 0 else 100.0

    print("\n" + "=" * 85)
    print("BANKLINE WATER DEVIATION CLUSTER COMPARISON (BEFORE vs AFTER)")
    print("=" * 85)
    print(f"Before Run: {os.path.basename(csv_before)} (Ref: {ref_b}, Thresh: {thresh_b}m)")
    print(f"After Run:  {os.path.basename(csv_after)}  (Ref: {ref_a}, Thresh: {thresh_a}m)")
    print("-" * 85)

    def summarize_df(df_sub):
        if df_sub.empty:
            return 0, 0.0, 0.0, 0.0
        n_c = len(df_sub)
        tot_len_km = df_sub['Cluster_Length_m'].sum() / 1000.0
        max_d = df_sub['Max_Dev_m'].max()
        p50_d = df_sub['P50_Dev_m'].median()
        return n_c, tot_len_km, max_d, p50_d

    banks = ["Left Bank", "Right Bank"]
    print(f"{'Metric':<28} {'Before':<16} {'After':<16} {'Delta':<16} {'% Change':<10}")
    print("-" * 85)

    for b in banks:
        sub_b = df_b[df_b['Bank_Side'] == b] if not df_b.empty else pd.DataFrame()
        sub_a = df_a[df_a['Bank_Side'] == b] if not df_a.empty else pd.DataFrame()
        
        nb, len_b, max_b, p50_b = summarize_df(sub_b)
        na, len_a, max_a, p50_a = summarize_df(sub_a)
        
        d_n = na - nb
        pct_n = (d_n / nb * 100.0) if nb > 0 else (0.0 if na == 0 else 100.0)
        
        d_len = len_a - len_b
        pct_len = (d_len / len_b * 100.0) if len_b > 0 else (0.0 if len_a == 0 else 100.0)
        
        d_max = max_a - max_b
        
        print(f"[{b}]")
        print(f"  Cluster Count:            {nb:<16d} {na:<16d} {d_n:<+16d} {pct_n:+.1f}%")
        print(f"  Total Cluster Length:     {len_b:<16.2f} {len_a:<16.2f} {d_len:<+16.2f} {pct_len:+.1f}%")
        print(f"  Peak Max Deviation (m):   {max_b:<16.1f} {max_a:<16.1f} {d_max:<+16.1f} --")

    # Combined summary
    nb_tot, lenb_tot, maxb_tot, _ = summarize_df(df_b)
    na_tot, lena_tot, maxa_tot, _ = summarize_df(df_a)
    dn_tot = na_tot - nb_tot
    pctn_tot = (dn_tot / nb_tot * 100.0) if nb_tot > 0 else 0.0
    dlen_tot = lena_tot - lenb_tot
    pctlen_tot = (dlen_tot / lenb_tot * 100.0) if lenb_tot > 0 else 0.0

    print("\n[COMBINED TOTALS]")
    print(f"  Total Cluster Count:      {nb_tot:<16d} {na_tot:<16d} {dn_tot:<+16d} {pctn_tot:+.1f}%")
    print(f"  Total Cluster Length:     {lenb_tot:<16.2f} {lena_tot:<16.2f} {dlen_tot:<+16.2f} {pctlen_tot:+.1f}%")
    print(f"  Absolute Max Dev (m):     {maxb_tot:<16.1f} {maxa_tot:<16.1f} {maxa_tot - maxb_tot:<+16.1f} --")
    print("=" * 85)

    # Station interval analysis: clusters eliminated vs retained vs new
    if not df_b.empty and not df_a.empty:
        print("\nSpatial Cluster Dynamics (Matched by Centerline Station Interval):")
        eliminated = []
        for idx, row_b in df_b.iterrows():
            st0, st1 = row_b['Station_Start_km'], row_b['Station_End_km']
            b_side = row_b['Bank_Side']
            # Overlap check
            matches = df_a[
                (df_a['Bank_Side'] == b_side) &
                (df_a['Station_End_km'] >= st0 - 1.0) &
                (df_a['Station_Start_km'] <= st1 + 1.0)
            ]
            if matches.empty:
                eliminated.append(row_b)

        new_clusters = []
        for idx, row_a in df_a.iterrows():
            st0, st1 = row_a['Station_Start_km'], row_a['Station_End_km']
            b_side = row_a['Bank_Side']
            matches = df_b[
                (df_b['Bank_Side'] == b_side) &
                (df_b['Station_End_km'] >= st0 - 1.0) &
                (df_b['Station_Start_km'] <= st1 + 1.0)
            ]
            if matches.empty:
                new_clusters.append(row_a)

        print(f"  Fully Eliminated Clusters: {len(eliminated)}")
        for e in eliminated[:5]:
            print(f"    - {e['Cluster_ID']} ({e['Bank_Side']}): St [{e['Station_Start_km']:.1f}-{e['Station_End_km']:.1f} km], Max Dev={e['Max_Dev_m']:.1f}m, Len={e['Cluster_Length_m']:.0f}m")
        if len(eliminated) > 5:
            print(f"    ... and {len(eliminated) - 5} more eliminated clusters.")

        print(f"  Newly Introduced Clusters: {len(new_clusters)}")
        for n in new_clusters[:5]:
            print(f"    + {n['Cluster_ID']} ({n['Bank_Side']}): St [{n['Station_Start_km']:.1f}-{n['Station_End_km']:.1f} km], Max Dev={n['Max_Dev_m']:.1f}m, Len={n['Cluster_Length_m']:.0f}m")
        if len(new_clusters) > 5:
            print(f"    ... and {len(new_clusters) - 5} more new clusters.")


def parse_args():
    parser = argparse.ArgumentParser(description="Strict Read-Only Fluvial Bankline Water Deviation Scanner")
    parser.add_argument("--config", default=None, help="Path to JSON config file (default: scripts/scanner_config.json)")
    parser.add_argument("--threshold", "-t", type=float, default=None, help="Distance deviation threshold in meters (default: 100.0)")
    parser.add_argument("--densify-step", type=float, default=None, help="Vertex densification maximum step in meters (default: 10.0)")
    parser.add_argument("--cluster-gap", type=float, default=None, help="Maximum gap along bank to join adjacent deviations into a cluster (default: 200.0)")
    parser.add_argument("--secondary", action="store_true", help="Use Step 1 raw water polygons instead of Step 2 filtered water")
    
    # Path overrides
    parser.add_argument("--gdb-test", default=None, help="Geodatabase containing banklines to audit")
    parser.add_argument("--gdb-inter", default=None, help="Geodatabase containing reference water polygons")
    parser.add_argument("--gdb-prod", default=None, help="Geodatabase containing production centerline")
    parser.add_argument("--water-fc", default=None, help="Reference water polygon feature class name")
    parser.add_argument("--lb-fc", default=None, help="Left bank feature class name")
    parser.add_argument("--rb-fc", default=None, help="Right bank feature class name")
    parser.add_argument("--guide-fc", default=None, help="Centerline guide feature class name")
    
    # Output and comparison
    parser.add_argument("--out-csv", default=None, help="Custom output CSV file path")
    parser.add_argument("--out-dir", default=None, help="Directory to save timestamped CSVs (default: scripts/)")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE_CSV", "AFTER_CSV"), help="Compare two deviation CSVs and print delta report")

    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.compare:
        compare_deviation_csvs(args.compare[0], args.compare[1])
    else:
        run_deviation_scan(args)
