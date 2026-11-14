# -*- coding: utf-8 -*-
"""
test_general_pruner.py

Tests the general bottleneck/peg/loop pruner on:
1. Reach B Left Bank (removes 12.6 km loop at 78.97°E)
2. Reach A Left Bank (removes 3.6 km peg at 83.14°E)
3. Patna Left Bank (bridges Gandak confluence mouth, verifies no degradation)
"""

import arcpy, pyproj, numpy as np, math
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import transform
import pandas as pd

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
to_wgs_from_utm44 = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform
to_wgs_from_utm45 = pyproj.Transformer.from_crs(utm45, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        return max(geom.geoms, key=lambda g: g.length)
    return geom

def prune_pegs_and_loops(line, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0):
    """
    Iteratively detects and closes narrow-necked loops, pegs, and tributary spikes.
    Replaces outward excursions with tagged straight cutoff chords.
    """
    coords = list(line.coords)
    n = len(coords)
    
    # Precompute cumulative distances along line
    cum_dist = [0.0]
    for k in range(n - 1):
        d = Point(coords[k]).distance(Point(coords[k+1]))
        cum_dist.append(cum_dist[-1] + d)
        
    candidates = []
    for i in range(n - 5):
        p_i = Point(coords[i])
        for j in range(i + 5, n):
            p_j = Point(coords[j])
            d_euc = p_i.distance(p_j)
            d_line = cum_dist[j] - cum_dist[i]
            
            if d_euc > 0 and d_euc <= d_neck_max and d_line >= min_loop_len:
                ratio = d_line / d_euc
                if ratio >= min_ratio:
                    candidates.append({
                        'i': i, 'j': j, 'd_euc': d_euc, 'd_line': d_line,
                        'ratio': ratio, 'p_i': coords[i], 'p_j': coords[j]
                    })
                    
    if not candidates:
        return line, []
        
    # Sort candidates by length of loop removed (largest first)
    candidates.sort(key=lambda c: c['d_line'], reverse=True)
    
    # Non-overlapping greedy selection
    pruned_chords = []
    used_indices = set()
    
    for c in candidates:
        i, j = c['i'], c['j']
        # Check overlap
        if any(idx in used_indices for idx in range(i + 1, j)):
            continue
            
        pruned_chords.append(c)
        for idx in range(i + 1, j):
            used_indices.add(idx)
            
    # Sort chords by index i
    pruned_chords.sort(key=lambda c: c['i'])
    
    # Build new coordinate sequence with straight cutoff chords
    new_coords = []
    curr_idx = 0
    tagged_chords_info = []
    
    for c in pruned_chords:
        i, j = c['i'], c['j']
        new_coords.extend(coords[curr_idx:i+1])
        # Insert chord from coords[i] to coords[j]
        tagged_chords_info.append({
            'start_coord': coords[i],
            'end_coord': coords[j],
            'gap_length_m': round(c['d_euc'], 1),
            'loop_length_m': round(c['d_line'], 1),
            'ratio': round(c['ratio'], 1),
            'is_synthetic': 1
        })
        curr_idx = j
        
    new_coords.extend(coords[curr_idx:])
    
    new_line = LineString(new_coords)
    return new_line, tagged_chords_info

# ---------------------------------------------------------
# Test 1: Reach B Left Bank
# ---------------------------------------------------------
print("--- TESTING GENERAL PRUNER ON REACH B LEFT BANK ---")
with arcpy.da.SearchCursor(f'{gdb}/Test_ReachB_Banklines_New_L', ['SHAPE@WKT']) as cur:
    lb_B = get_single_line(transform(to_utm44, wkt.loads(next(cur)[0])))

print(f"Original Reach B LB Length: {lb_B.length/1000.0:.2f} km ({len(lb_B.coords)} vertices)")
new_lb_B, chords_B = prune_pegs_and_loops(lb_B, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0)
print(f"Pruned Reach B LB Length:   {new_lb_B.length/1000.0:.2f} km ({len(new_lb_B.coords)} vertices)")
print(f"Chords applied in Reach B: {len(chords_B)}")
for idx, ch in enumerate(chords_B):
    lon0, lat0 = to_wgs_from_utm44(ch['start_coord'][0], ch['start_coord'][1])
    lon1, lat1 = to_wgs_from_utm44(ch['end_coord'][0], ch['end_coord'][1])
    print(f"  Chord {idx+1}: Gap = {ch['gap_length_m']} m, Loop Removed = {ch['loop_length_m']/1000.0:.2f} km (Ratio {ch['ratio']}) at ({lon0:.4f}°E, {lat0:.4f}°N)")

# ---------------------------------------------------------
# Test 2: Reach A Left Bank
# ---------------------------------------------------------
print("\n--- TESTING GENERAL PRUNER ON REACH A LEFT BANK ---")
with arcpy.da.SearchCursor(f'{gdb}/Test_ReachA_Banklines_New_L', ['SHAPE@WKT']) as cur:
    lb_A = get_single_line(transform(to_utm44, wkt.loads(next(cur)[0])))

print(f"Original Reach A LB Length: {lb_A.length/1000.0:.2f} km ({len(lb_A.coords)} vertices)")
new_lb_A, chords_A = prune_pegs_and_loops(lb_A, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0)
print(f"Pruned Reach A LB Length:   {new_lb_A.length/1000.0:.2f} km ({len(new_lb_A.coords)} vertices)")
print(f"Chords applied in Reach A: {len(chords_A)}")
for idx, ch in enumerate(chords_A):
    lon0, lat0 = to_wgs_from_utm44(ch['start_coord'][0], ch['start_coord'][1])
    lon1, lat1 = to_wgs_from_utm44(ch['end_coord'][0], ch['end_coord'][1])
    print(f"  Chord {idx+1}: Gap = {ch['gap_length_m']} m, Loop Removed = {ch['loop_length_m']/1000.0:.2f} km (Ratio {ch['ratio']}) at ({lon0:.4f}°E, {lat0:.4f}°N)")

# ---------------------------------------------------------
# Test 3: Patna Left Bank (Accepted Reach)
# ---------------------------------------------------------
print("\n--- TESTING GENERAL PRUNER ON PATNA LEFT BANK (MUST NOT DEGRADE) ---")
with arcpy.da.SearchCursor(f'{gdb}/Test_Reach_Banklines_New_L', ['SHAPE@WKT']) as cur:
    lb_P = get_single_line(transform(to_utm45, wkt.loads(next(cur)[0])))

print(f"Original Patna LB Length: {lb_P.length/1000.0:.2f} km ({len(lb_P.coords)} vertices)")
new_lb_P, chords_P = prune_pegs_and_loops(lb_P, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0)
print(f"Pruned Patna LB Length:   {new_lb_P.length/1000.0:.2f} km ({len(new_lb_P.coords)} vertices)")
print(f"Chords applied in Patna: {len(chords_P)}")
for idx, ch in enumerate(chords_P):
    lon0, lat0 = to_wgs_from_utm45(ch['start_coord'][0], ch['start_coord'][1])
    lon1, lat1 = to_wgs_from_utm45(ch['end_coord'][0], ch['end_coord'][1])
    print(f"  Chord {idx+1}: Gap = {ch['gap_length_m']} m, Loop Removed = {ch['loop_length_m']/1000.0:.2f} km (Ratio {ch['ratio']}) at ({lon0:.4f}°E, {lat0:.4f}°N)")
