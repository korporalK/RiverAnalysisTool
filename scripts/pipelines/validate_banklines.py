#!/usr/bin/env python3
"""
scripts/validate_banklines.py

Independent, read-only validation script for river banklines and water envelope.
Zero geometry mutations. Strictly measures and audits:
  1. Bankline distance-to-water distribution on 10 m densified vertices:
     N, min, p50, p90, p95, p99, max, % <= 10m, 20m, 50m, 100m,
     and length (km) > 100m and > 400m from water.
  2. Dual references:
     - Primary: Step2_Reach_Span_Filtered (active river channel set, off-channel town ponds excluded)
     - Secondary: Step1_Raw_Water_Polygons (raw satellite water mask including off-channel ponds)
  3. Interior channel cutting: detects when bankline slices inside water (distance to boundary).
  4. Reach-by-reach breakdown (every 25 km along guide line) and OVERALL.
  5. Topological invariants:
     - lb.intersects(rb) [strict non-crossing check]
     - lb.distance(rb)
     - lb.is_simple
     - rb.is_simple
     - envelope.is_valid
     - envelope area (sq km)
     - bank length / centerline length ratios per reach.
  6. Outputs a comprehensive CSV and formatted console tables.
"""

import os
import sys
import math
import time
import argparse
import datetime
import numpy as np
import shapely
from shapely.geometry import shape, Point, LineString, Polygon, MultiPolygon, MultiLineString
from shapely.ops import substring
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


def parse_args():
    parser = argparse.ArgumentParser(description="Strict Read-Only Fluvial Bankline Validator")
    parser.add_argument(
        "--gdb-test",
        default=r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb",
        help="Geodatabase containing banklines to validate"
    )
    parser.add_argument("--lb-fc", default="test_jordan_lb", help="Left bank feature class")
    parser.add_argument("--rb-fc", default="test_jordan_rb", help="Right bank feature class")
    parser.add_argument("--env-fc", default="test_jordan_water_envelope", help="Water envelope feature class")
    parser.add_argument(
        "--gdb-inter",
        default=r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb",
        help="Geodatabase containing reference water layers"
    )
    parser.add_argument("--ref-s2-fc", default="Step2_Reach_Span_Filtered", help="Primary reference (Step 2)")
    parser.add_argument("--ref-s1-fc", default="Step1_Raw_Water_Polygons", help="Secondary reference (Step 1)")
    parser.add_argument(
        "--gdb-prod",
        default=r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb",
        help="Geodatabase containing simplified centerline (guide line)"
    )
    parser.add_argument("--guide-fc", default="Ganga_Centerline_Simplified", help="Guide line feature class")
    parser.add_argument("--step-m", type=float, default=10.0, help="Densification step spacing (m)")
    parser.add_argument("--reach-size-km", type=float, default=25.0, help="Reach binning window along guide (km)")
    parser.add_argument(
        "--out-csv",
        default=r"c:\Attic\Projects\Spatial\RiverAnalysisTool\scripts\baseline_bankline_validation.csv",
        help="Path for validation CSV output"
    )
    return parser.parse_args()


def load_linestring(fc_path: str) -> LineString:
    if not arcpy.Exists(fc_path):
        raise FileNotFoundError(f"Feature class not found: {fc_path}")
    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
        row = next(cur, None)
        if row is None or row[0] is None:
            raise ValueError(f"Feature class is empty: {fc_path}")
        geom = shape(row[0].__geo_interface__)
        if isinstance(geom, LineString):
            return geom
        elif isinstance(geom, MultiLineString):
            coords = [c for g in geom.geoms for c in g.coords]
            return LineString(coords)
        else:
            raise TypeError(f"Expected LineString or MultiLineString, got {geom.geom_type}")


def load_polygon(fc_path: str):
    if not arcpy.Exists(fc_path):
        raise FileNotFoundError(f"Feature class not found: {fc_path}")
    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
        row = next(cur, None)
        if row is None or row[0] is None:
            raise ValueError(f"Feature class is empty: {fc_path}")
        geom = shape(row[0].__geo_interface__)
        return geom


def load_polygon_collection(fc_path: str):
    if not arcpy.Exists(fc_path):
        raise FileNotFoundError(f"Feature class not found: {fc_path}")
    polys = []
    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
        for row in cur:
            if row[0] is None:
                continue
            geom = shape(row[0].__geo_interface__)
            if isinstance(geom, Polygon):
                polys.append(geom)
            elif isinstance(geom, MultiPolygon):
                polys.extend(list(geom.geoms))
    return polys


def densify_line(line: LineString, step_m: float = 10.0):
    total_len = line.length
    dists = np.arange(0.0, total_len, step_m)
    if dists[-1] < total_len:
        dists = np.append(dists, total_len)

    pts = shapely.line_interpolate_point(line, dists)

    # Segment weights (arc length associated with each sampled point)
    n = len(dists)
    weights = np.zeros(n, dtype=float)
    if n > 1:
        step_diffs = np.diff(dists)
        weights[0] = step_diffs[0] / 2.0
        weights[-1] = step_diffs[-1] / 2.0
        weights[1:-1] = (step_diffs[:-1] + step_diffs[1:]) / 2.0
    else:
        weights[0] = total_len

    return dists, pts, weights


def evaluate_bank_against_water(pts, weights, stns, reach_indices, water_polys, water_tree, water_boundaries, reach_size_km, total_guide_len):
    n_pts = len(pts)
    n_reaches = int(math.ceil(total_guide_len / (reach_size_km * 1000.0)))

    # Nearest water polygon index
    nearest_idx = water_tree.nearest(pts)
    matched_polys = np.array(water_polys, dtype=object)[nearest_idx]

    # Distance to water polygon: 0.0 if on/inside water, >0.0 if in dry land
    d_poly = shapely.distance(pts, matched_polys)

    # Detect interior water channel cutting:
    # Points with d_poly == 0.0 are inside or on the boundary of water
    is_wet = (d_poly == 0.0)
    d_boundary = np.zeros(n_pts, dtype=float)
    if np.any(is_wet):
        matched_bounds = water_boundaries[nearest_idx[is_wet]]
        d_boundary[is_wet] = shapely.distance(pts[is_wet], matched_bounds)

    # Interior channel cut threshold: > 5.0m inside water polygon
    is_interior_cut = is_wet & (d_boundary > 5.0)

    # Aggregate reach-level and overall statistics
    reach_stats = []

    for k in range(n_reaches):
        mask_k = (reach_indices == k)
        s0_km = k * reach_size_km
        s1_km = min(total_guide_len / 1000.0, (k + 1) * reach_size_km)
        reach_lbl = f"{s0_km:.1f} - {s1_km:.1f} km"

        nk = int(np.sum(mask_k))
        if nk == 0:
            reach_stats.append({
                "reach_idx": k,
                "s0_km": s0_km,
                "s1_km": s1_km,
                "reach_lbl": reach_lbl,
                "bank_len_km": 0.0,
                "n": 0,
                "min": 0.0,
                "p50": 0.0,
                "p90": 0.0,
                "p95": 0.0,
                "p99": 0.0,
                "max": 0.0,
                "pct_le_10m": 0.0,
                "pct_le_20m": 0.0,
                "pct_le_50m": 0.0,
                "pct_le_100m": 0.0,
                "len_gt_100m_km": 0.0,
                "len_gt_400m_km": 0.0,
                "interior_n": 0,
                "interior_len_km": 0.0,
                "interior_max_m": 0.0
            })
            continue

        d_k = d_poly[mask_k]
        w_k = weights[mask_k]
        b_len_k = float(np.sum(w_k)) / 1000.0

        min_m = float(np.min(d_k))
        p50_m = float(np.percentile(d_k, 50))
        p90_m = float(np.percentile(d_k, 90))
        p95_m = float(np.percentile(d_k, 95))
        p99_m = float(np.percentile(d_k, 99))
        max_m = float(np.max(d_k))

        pct_10 = float(np.sum(d_k <= 10.0)) / nk * 100.0
        pct_20 = float(np.sum(d_k <= 20.0)) / nk * 100.0
        pct_50 = float(np.sum(d_k <= 50.0)) / nk * 100.0
        pct_100 = float(np.sum(d_k <= 100.0)) / nk * 100.0

        len_gt_100 = float(np.sum(w_k[d_k > 100.0])) / 1000.0
        len_gt_400 = float(np.sum(w_k[d_k > 400.0])) / 1000.0

        int_mask_k = is_interior_cut[mask_k]
        int_n = int(np.sum(int_mask_k))
        int_len = float(np.sum(w_k[int_mask_k])) / 1000.0
        int_max = float(np.max(d_boundary[mask_k][int_mask_k])) if int_n > 0 else 0.0

        reach_stats.append({
            "reach_idx": k,
            "s0_km": s0_km,
            "s1_km": s1_km,
            "reach_lbl": reach_lbl,
            "bank_len_km": b_len_k,
            "n": nk,
            "min": min_m,
            "p50": p50_m,
            "p90": p90_m,
            "p95": p95_m,
            "p99": p99_m,
            "max": max_m,
            "pct_le_10m": pct_10,
            "pct_le_20m": pct_20,
            "pct_le_50m": pct_50,
            "pct_le_100m": pct_100,
            "len_gt_100m_km": len_gt_100,
            "len_gt_400m_km": len_gt_400,
            "interior_n": int_n,
            "interior_len_km": int_len,
            "interior_max_m": int_max
        })

    # OVERALL summary
    tot_len_km = float(np.sum(weights)) / 1000.0
    overall = {
        "reach_idx": "OVERALL",
        "s0_km": 0.0,
        "s1_km": total_guide_len / 1000.0,
        "reach_lbl": f"OVERALL (0.0 - {total_guide_len/1000.0:.1f} km)",
        "bank_len_km": tot_len_km,
        "n": n_pts,
        "min": float(np.min(d_poly)),
        "p50": float(np.percentile(d_poly, 50)),
        "p90": float(np.percentile(d_poly, 90)),
        "p95": float(np.percentile(d_poly, 95)),
        "p99": float(np.percentile(d_poly, 99)),
        "max": float(np.max(d_poly)),
        "pct_le_10m": float(np.sum(d_poly <= 10.0)) / n_pts * 100.0,
        "pct_le_20m": float(np.sum(d_poly <= 20.0)) / n_pts * 100.0,
        "pct_le_50m": float(np.sum(d_poly <= 50.0)) / n_pts * 100.0,
        "pct_le_100m": float(np.sum(d_poly <= 100.0)) / n_pts * 100.0,
        "len_gt_100m_km": float(np.sum(weights[d_poly > 100.0])) / 1000.0,
        "len_gt_400m_km": float(np.sum(weights[d_poly > 400.0])) / 1000.0,
        "interior_n": int(np.sum(is_interior_cut)),
        "interior_len_km": float(np.sum(weights[is_interior_cut])) / 1000.0,
        "interior_max_m": float(np.max(d_boundary[is_interior_cut])) if np.any(is_interior_cut) else 0.0
    }

    return reach_stats, overall


def format_table_header():
    return (
        f"{'Reach':<20} | {'Center':>7} | {'Bank':>7} | {'Ratio':>5} | {'N':>6} | "
        f"{'Min':>5} | {'p50':>5} | {'p90':>5} | {'p95':>5} | {'p99':>5} | {'Max':>6} | "
        f"{'<=10m':>5} | {'<=20m':>5} | {'<=50m':>5} | {'<=100m':>6} | {'>100m_km':>9} | {'>400m_km':>9} | {'Int_km':>6}"
    )


def format_table_divider():
    return "-" * 155


def format_table_row(stat, center_len_km):
    ratio_str = f"{stat['bank_len_km'] / center_len_km:.2f}" if center_len_km > 0 else "N/A"
    return (
        f"{stat['reach_lbl']:<20} | {center_len_km:>7.2f} | {stat['bank_len_km']:>7.2f} | {ratio_str:>5} | {stat['n']:>6} | "
        f"{stat['min']:>5.1f} | {stat['p50']:>5.1f} | {stat['p90']:>5.1f} | {stat['p95']:>5.1f} | {stat['p99']:>5.1f} | {stat['max']:>6.1f} | "
        f"{stat['pct_le_10m']:>4.1f}% | {stat['pct_le_20m']:>4.1f}% | {stat['pct_le_50m']:>4.1f}% | {stat['pct_le_100m']:>5.1f}% | "
        f"{stat['len_gt_100m_km']:>9.2f} | {stat['len_gt_400m_km']:>9.2f} | {stat['interior_len_km']:>6.2f}"
    )


def main():
    args = parse_args()
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print("=" * 155)
    print("FLUVIAL BANKLINE & WATER ENVELOPE RIGOROUS VALIDATION SUITE (BASELINE AUDIT)")
    print(f"Timestamp: {timestamp}")
    print(f"Test GDB (Banklines): {args.gdb_test}")
    print(f"  Left Bank:      {args.lb_fc}")
    print(f"  Right Bank:     {args.rb_fc}")
    print(f"  Water Envelope: {args.env_fc}")
    print(f"Intermediate GDB:     {args.gdb_inter}")
    print(f"  Primary Water:  {args.ref_s2_fc} (Step 2 Active Channel Filtered)")
    print(f"  Secondary Water:{args.ref_s1_fc} (Step 1 Raw Water Mask)")
    print(f"Production GDB:       {args.gdb_prod}")
    print(f"  Guide Line:     {args.guide_fc}")
    print(f"Densification:        <= {args.step_m:.1f} m spacing")
    print(f"Reach Window:         {args.reach_size_km:.1f} km along guide")
    print(f"Output CSV:           {args.out_csv}")
    print("=" * 155)

    # 1. Load Geometries
    t0 = time.time()
    lb_path = os.path.join(args.gdb_test, args.lb_fc)
    rb_path = os.path.join(args.gdb_test, args.rb_fc)
    env_path = os.path.join(args.gdb_test, args.env_fc)
    guide_path = os.path.join(args.gdb_prod, args.guide_fc)

    print("\n[1/6] Loading banklines, envelope, and guide centerline...")
    lb = load_linestring(lb_path)
    rb = load_linestring(rb_path)
    env = load_polygon(env_path)
    guide = load_linestring(guide_path)
    total_guide_len = guide.length

    print(f"  Left Bank length:   {lb.length / 1000.0:.2f} km")
    print(f"  Right Bank length:  {rb.length / 1000.0:.2f} km")
    print(f"  Centerline length:  {total_guide_len / 1000.0:.2f} km")
    print(f"  Envelope area:      {env.area / 1e6:.2f} sq km")

    # 2. Check Topological Invariants
    print("\n[2/6] Evaluating topological invariants...")
    lb_simple = bool(lb.is_simple)
    rb_simple = bool(rb.is_simple)
    banks_intersect = bool(lb.intersects(rb))
    banks_cross = bool(lb.crosses(rb))
    bank_dist = float(lb.distance(rb))
    env_valid = bool(env.is_valid)

    print(f"  Left Bank simplicity (is_simple):     {lb_simple}")
    print(f"  Right Bank simplicity (is_simple):    {rb_simple}")
    print(f"  Banks intersect (lb.intersects(rb)):  {banks_intersect}  {'[VIOLATION: Banks touch/cross!]' if banks_intersect else '[PASSED: LB intersect RB is empty]'}")
    print(f"  Banks cross (lb.crosses(rb)):         {banks_cross}")
    print(f"  Minimum distance between banks:       {bank_dist:.2f} m")
    print(f"  Water envelope validity (is_valid):   {env_valid}")

    # 3. Load Water References
    print("\n[3/6] Loading reference water masks and building spatial indices...")
    s2_fc_path = os.path.join(args.gdb_inter, args.ref_s2_fc)
    s1_fc_path = os.path.join(args.gdb_inter, args.ref_s1_fc)

    t_s2 = time.time()
    s2_polys = load_polygon_collection(s2_fc_path)
    tree_s2 = STRtree(s2_polys)
    bounds_s2 = np.array([p.boundary for p in s2_polys], dtype=object)
    print(f"  Loaded {len(s2_polys)} Step 2 polygons in {time.time()-t_s2:.2f}s (Primary Reference)")

    t_s1 = time.time()
    s1_polys = load_polygon_collection(s1_fc_path)
    tree_s1 = STRtree(s1_polys)
    bounds_s1 = np.array([p.boundary for p in s1_polys], dtype=object)
    print(f"  Loaded {len(s1_polys)} Step 1 polygons in {time.time()-t_s1:.2f}s (Secondary Reference)")

    # 4. Densify Banklines
    print("\n[4/6] Densifying banklines to <= 10 m spacing...")
    t_d = time.time()
    lb_dists, lb_pts, lb_weights = densify_line(lb, step_m=args.step_m)
    rb_dists, rb_pts, rb_weights = densify_line(rb, step_m=args.step_m)
    print(f"  Left Bank densified:  {len(lb_pts)} points ({time.time()-t_d:.2f}s)")
    print(f"  Right Bank densified: {len(rb_pts)} points")

    # Project densified points onto guide line to obtain stationing and reach index
    print("  Projecting vertices onto guide line for reach assignment...")
    lb_stns = shapely.line_locate_point(guide, lb_pts)
    rb_stns = shapely.line_locate_point(guide, rb_pts)

    n_reaches = int(math.ceil(total_guide_len / (args.reach_size_km * 1000.0)))
    lb_reach_indices = np.clip((lb_stns // (args.reach_size_km * 1000.0)).astype(int), 0, n_reaches - 1)
    rb_reach_indices = np.clip((rb_stns // (args.reach_size_km * 1000.0)).astype(int), 0, n_reaches - 1)

    # Compute centerline length for each reach
    centerline_lengths_km = []
    for k in range(n_reaches):
        s0_m = k * args.reach_size_km * 1000.0
        s1_m = min(total_guide_len, (k + 1) * args.reach_size_km * 1000.0)
        sub_c = substring(guide, s0_m, s1_m)
        centerline_lengths_km.append(sub_c.length / 1000.0)

    # 5. Measure Distances
    print("\n[5/6] Measuring distance distributions against Step 2 and Step 1 references...")
    t_eval = time.time()

    print("  Evaluating Left Bank vs Step 2 (Primary)...")
    lb_s2_reach, lb_s2_overall = evaluate_bank_against_water(
        lb_pts, lb_weights, lb_stns, lb_reach_indices, s2_polys, tree_s2, bounds_s2, args.reach_size_km, total_guide_len
    )

    print("  Evaluating Right Bank vs Step 2 (Primary)...")
    rb_s2_reach, rb_s2_overall = evaluate_bank_against_water(
        rb_pts, rb_weights, rb_stns, rb_reach_indices, s2_polys, tree_s2, bounds_s2, args.reach_size_km, total_guide_len
    )

    print("  Evaluating Left Bank vs Step 1 (Secondary)...")
    lb_s1_reach, lb_s1_overall = evaluate_bank_against_water(
        lb_pts, lb_weights, lb_stns, lb_reach_indices, s1_polys, tree_s1, bounds_s1, args.reach_size_km, total_guide_len
    )

    print("  Evaluating Right Bank vs Step 1 (Secondary)...")
    rb_s1_reach, rb_s1_overall = evaluate_bank_against_water(
        rb_pts, rb_weights, rb_stns, rb_reach_indices, s1_polys, tree_s1, bounds_s1, args.reach_size_km, total_guide_len
    )
    print(f"  All distance computations finished in {time.time()-t_eval:.2f}s")

    # 6. Save CSV
    print(f"\n[6/6] Writing comprehensive CSV to {args.out_csv}...")
    os.makedirs(os.path.dirname(os.path.abspath(args.out_csv)), exist_ok=True)

    csv_rows = []
    # Header
    csv_header = [
        "Reference_Water", "Bank", "Reach_Index", "Station_Start_km", "Station_End_km", "Reach_Label",
        "Centerline_Length_km", "Bank_Length_km", "Bank_Centerline_Ratio",
        "N_Samples", "Min_Dist_m", "P50_Dist_m", "P90_Dist_m", "P95_Dist_m", "P99_Dist_m", "Max_Dist_m",
        "Pct_LE_10m", "Pct_LE_20m", "Pct_LE_50m", "Pct_LE_100m",
        "Bank_Len_GT_100m_km", "Bank_Len_GT_400m_km",
        "Interior_Cut_N", "Interior_Cut_Len_km", "Interior_Cut_Max_m"
    ]
    csv_rows.append(",".join(csv_header))

    def make_csv_row(ref_name, bank_name, stat, center_km):
        ratio = (stat['bank_len_km'] / center_km) if center_km > 0 else 0.0
        return ",".join([
            ref_name,
            bank_name,
            str(stat['reach_idx']),
            f"{stat['s0_km']:.2f}",
            f"{stat['s1_km']:.2f}",
            f'"{stat["reach_lbl"]}"',
            f"{center_km:.2f}",
            f"{stat['bank_len_km']:.2f}",
            f"{ratio:.3f}",
            str(stat['n']),
            f"{stat['min']:.2f}",
            f"{stat['p50']:.2f}",
            f"{stat['p90']:.2f}",
            f"{stat['p95']:.2f}",
            f"{stat['p99']:.2f}",
            f"{stat['max']:.2f}",
            f"{stat['pct_le_10m']:.2f}",
            f"{stat['pct_le_20m']:.2f}",
            f"{stat['pct_le_50m']:.2f}",
            f"{stat['pct_le_100m']:.2f}",
            f"{stat['len_gt_100m_km']:.2f}",
            f"{stat['len_gt_400m_km']:.2f}",
            str(stat['interior_n']),
            f"{stat['interior_len_km']:.2f}",
            f"{stat['interior_max_m']:.2f}"
        ])

    for k in range(n_reaches):
        c_k = centerline_lengths_km[k]
        csv_rows.append(make_csv_row("Step2_Reach_Span_Filtered", "Left Bank", lb_s2_reach[k], c_k))
        csv_rows.append(make_csv_row("Step2_Reach_Span_Filtered", "Right Bank", rb_s2_reach[k], c_k))
        csv_rows.append(make_csv_row("Step1_Raw_Water_Polygons", "Left Bank", lb_s1_reach[k], c_k))
        csv_rows.append(make_csv_row("Step1_Raw_Water_Polygons", "Right Bank", rb_s1_reach[k], c_k))

    total_c_km = total_guide_len / 1000.0
    csv_rows.append(make_csv_row("Step2_Reach_Span_Filtered", "Left Bank", lb_s2_overall, total_c_km))
    csv_rows.append(make_csv_row("Step2_Reach_Span_Filtered", "Right Bank", rb_s2_overall, total_c_km))
    csv_rows.append(make_csv_row("Step1_Raw_Water_Polygons", "Left Bank", lb_s1_overall, total_c_km))
    csv_rows.append(make_csv_row("Step1_Raw_Water_Polygons", "Right Bank", rb_s1_overall, total_c_km))

    with open(args.out_csv, "w", encoding="utf-8") as f:
        f.write("\n".join(csv_rows) + "\n")
    print(f"  CSV successfully written ({len(csv_rows)-1} records).")

    # 7. Print Terminal Reporting Tables
    print("\n" + "=" * 155)
    print("TOPOLOGICAL INVARIANTS SUMMARY")
    print("=" * 155)
    print(f"  Left Bank is_simple:               {lb_simple}")
    print(f"  Right Bank is_simple:              {rb_simple}")
    print(f"  Banks Intersect (lb.intersects(rb)): {banks_intersect}  ({'FAILED: Mutual Crossing/Touch!' if banks_intersect else 'PASSED: Mutually Disjoint'})")
    print(f"  Banks Cross (lb.crosses(rb)):        {banks_cross}")
    print(f"  Minimum Bank-to-Bank Clearance:    {bank_dist:.2f} m")
    print(f"  Water Envelope is_valid:           {env_valid}")
    print(f"  Water Envelope Area:               {env.area / 1e6:.2f} sq km")
    print(f"  Centerline Guide Length:           {total_guide_len / 1000.0:.2f} km")
    print(f"  Left Bank Total Length:            {lb.length / 1000.0:.2f} km (Ratio to Centerline: {lb.length / total_guide_len:.2f})")
    print(f"  Right Bank Total Length:           {rb.length / 1000.0:.2f} km (Ratio to Centerline: {rb.length / total_guide_len:.2f})")
    print(f"  Left Bank / Right Bank Ratio:      {lb.length / rb.length:.2f} (+{(lb.length/rb.length - 1.0)*100.0:.1f}%)")

    print("\n" + "=" * 155)
    print("CORRIDOR OVERALL BASELINE PERFORMANCE: STEP 2 (PRIMARY) vs STEP 1 (SECONDARY)")
    print("=" * 155)
    print(format_table_header())
    print(format_table_divider())
    print(format_table_row(lb_s2_overall, total_c_km) + "  <-- LB vs Step 2 (PRIMARY)")
    print(format_table_row(rb_s2_overall, total_c_km) + "  <-- RB vs Step 2 (PRIMARY)")
    print(format_table_divider())
    print(format_table_row(lb_s1_overall, total_c_km) + "  <-- LB vs Step 1 (SECONDARY)")
    print(format_table_row(rb_s1_overall, total_c_km) + "  <-- RB vs Step 1 (SECONDARY)")
    print(format_table_divider())

    # Reach Table: Step 2 Primary
    print("\n" + "=" * 155)
    print("REACH BREAKDOWN (25 km intervals): LEFT BANK vs STEP 2 FILTERED WATER (PRIMARY)")
    print("=" * 155)
    print(format_table_header())
    print(format_table_divider())
    for k in range(n_reaches):
        print(format_table_row(lb_s2_reach[k], centerline_lengths_km[k]))
    print(format_table_divider())
    print(format_table_row(lb_s2_overall, total_c_km) + "  <-- OVERALL LB")
    print(format_table_divider())

    print("\n" + "=" * 155)
    print("REACH BREAKDOWN (25 km intervals): RIGHT BANK vs STEP 2 FILTERED WATER (PRIMARY)")
    print("=" * 155)
    print(format_table_header())
    print(format_table_divider())
    for k in range(n_reaches):
        print(format_table_row(rb_s2_reach[k], centerline_lengths_km[k]))
    print(format_table_divider())
    print(format_table_row(rb_s2_overall, total_c_km) + "  <-- OVERALL RB")
    print(format_table_divider())

    # Top 10 Reaches with Largest Deviations (> 100m)
    print("\n" + "=" * 155)
    print("TOP 10 CRITICAL REACHES: LARGEST BANKLINE DEVIATIONS (> 100m from Step 2 Water)")
    print("=" * 155)
    dev_ranks = []
    for k in range(n_reaches):
        tot_dev_km = lb_s2_reach[k]['len_gt_100m_km'] + rb_s2_reach[k]['len_gt_100m_km']
        dev_ranks.append((tot_dev_km, k, lb_s2_reach[k], rb_s2_reach[k]))
    dev_ranks.sort(key=lambda x: x[0], reverse=True)

    print(f"{'Rank':<4} | {'Reach':<20} | {'LB >100m (km)':>14} | {'RB >100m (km)':>14} | {'Total >100m (km)':>16} | {'LB Max (m)':>10} | {'RB Max (m)':>10}")
    print("-" * 105)
    for rank, (tot_km, k, l_stat, r_stat) in enumerate(dev_ranks[:10], start=1):
        print(
            f"{rank:<4} | {l_stat['reach_lbl']:<20} | {l_stat['len_gt_100m_km']:>14.2f} | "
            f"{r_stat['len_gt_100m_km']:>14.2f} | {tot_km:>16.2f} | {l_stat['max']:>10.1f} | {r_stat['max']:>10.1f}"
        )
    print("-" * 105)

    # Top 10 Reaches with Largest Length Asymmetry (LB vs RB)
    print("\n" + "=" * 155)
    print("TOP 10 REACHES: LARGEST LENGTH ASYMMETRY (Left Bank vs Right Bank)")
    print("=" * 155)
    diff_ranks = []
    for k in range(n_reaches):
        c_k = centerline_lengths_km[k]
        l_len = lb_s2_reach[k]['bank_len_km']
        r_len = rb_s2_reach[k]['bank_len_km']
        diff = abs(l_len - r_len)
        diff_ranks.append((diff, k, l_len, r_len, c_k, lb_s2_reach[k]['reach_lbl']))
    diff_ranks.sort(key=lambda x: x[0], reverse=True)

    print(f"{'Rank':<4} | {'Reach':<20} | {'Centerline (km)':>15} | {'LB Length (km)':>14} | {'RB Length (km)':>14} | {'Difference (km)':>15} | {'LB/RB Ratio':>11}")
    print("-" * 105)
    for rank, (diff, k, l_len, r_len, c_k, lbl) in enumerate(diff_ranks[:10], start=1):
        ratio = (l_len / r_len) if r_len > 0 else 0.0
        print(
            f"{rank:<4} | {lbl:<20} | {c_k:>15.2f} | {l_len:>14.2f} | {r_len:>14.2f} | {diff:>15.2f} | {ratio:>11.2f}"
        )
    print("-" * 105)
    print("\nValidation completed successfully.")


if __name__ == "__main__":
    main()
