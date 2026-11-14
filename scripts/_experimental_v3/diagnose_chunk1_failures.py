# -*- coding: utf-8 -*-
"""
diagnose_chunk1_failures.py

Properly projects all GDB layers (which are stored in EPSG:3857 Web Mercator)
into EPSG:32644 (UTM 44N) for exact ground metric measurements:
1. Samples new banklines every 100 m.
2. Computes distance to nearest Domain 1 water polygon.
3. Computes % of length > 300 m and > 1 km.
4. Identifies top 10 longest contiguous runs > 300 m from water with coordinates and cause.
5. Computes distance to legacy banklines (Ganga_2022_Left_Bank, Ganga_2022_Right_Bank),
   reporting the true total length (km) > 300 m, and explaining why the earlier audit reported only 2 LB departures.
"""

import os, sys, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString
from shapely.ops import transform, unary_union
import pyproj

gdb_path = r"C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"

# Coordinate systems
utm44 = pyproj.CRS("EPSG:32644")
wgs84 = pyproj.CRS("EPSG:4326")
wm = pyproj.CRS("EPSG:3857")

to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wgs84 = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString):
        return geom
    elif isinstance(geom, MultiLineString):
        coords = []
        for line in geom.geoms:
            coords.extend(list(line.coords))
        return LineString(coords)
    return geom

# 1. Load Chunk 1 Layers
print("--- Loading Chunk 1 Banklines and Water Features ---")
lb_fc = os.path.join(gdb_path, "Ganga_2022_Banklines_Left_v3_chunk1")
rb_fc = os.path.join(gdb_path, "Ganga_2022_Banklines_Right_v3_chunk1")
water_fc = os.path.join(gdb_path, "Ganga_2022_Chunk1_Water_Classified")
chords_fc = os.path.join(gdb_path, "Ganga_2022_Chunk1_Synthetic_Chords")
cl_fc = os.path.join(gdb_path, "Ganga_2022_Centerline")
leg_lb_fc = os.path.join(gdb_path, "Ganga_2022_Left_Bank")
leg_rb_fc = os.path.join(gdb_path, "Ganga_2022_Right_Bank")

# Read Banklines (stored in EPSG:3857 -> convert to UTM 44N)
with arcpy.da.SearchCursor(lb_fc, ["SHAPE@WKT"]) as cur:
    row = next(cur)
    lb_geom_wm = get_single_line(wkt.loads(row[0]))
    lb_geom_utm = transform(to_utm44, lb_geom_wm)

with arcpy.da.SearchCursor(rb_fc, ["SHAPE@WKT"]) as cur:
    row = next(cur)
    rb_geom_wm = get_single_line(wkt.loads(row[0]))
    rb_geom_utm = transform(to_utm44, rb_geom_wm)

print(f"LB Ground Length (UTM 44N): {lb_geom_utm.length/1000.0:.2f} km")
print(f"RB Ground Length (UTM 44N): {rb_geom_utm.length/1000.0:.2f} km")

# Read Domain 1 Water Features (stored in EPSG:3857 -> convert to UTM 44N)
water_polys_utm = []
with arcpy.da.SearchCursor(water_fc, ["SHAPE@WKT", "Domain"]) as cur:
    for row in cur:
        if row[1] == 1:
            poly_wm = wkt.loads(row[0])
            poly_utm = transform(to_utm44, poly_wm)
            water_polys_utm.append(poly_utm)

water_union_utm = unary_union(water_polys_utm)
print(f"Domain 1 Features: {len(water_polys_utm)}, Union Ground Area: {water_union_utm.area/1e6:.2f} km2")

# Read Centerline (stored in EPSG:3857 -> convert to UTM 44N)
with arcpy.da.SearchCursor(cl_fc, ["SHAPE@WKT"]) as cur:
    row = next(cur)
    cl_geom_wm = get_single_line(wkt.loads(row[0]))
    cl_geom_utm = transform(to_utm44, cl_geom_wm)

# Read Legacy Banklines (stored in EPSG:3857 -> convert to UTM 44N)
with arcpy.da.SearchCursor(leg_lb_fc, ["SHAPE@WKT"]) as cur:
    row = next(cur)
    leg_lb_geom_utm = transform(to_utm44, get_single_line(wkt.loads(row[0])))

with arcpy.da.SearchCursor(leg_rb_fc, ["SHAPE@WKT"]) as cur:
    row = next(cur)
    leg_rb_geom_utm = transform(to_utm44, get_single_line(wkt.loads(row[0])))

# Read Synthetic Chords
chords = []
with arcpy.da.SearchCursor(chords_fc, ["SHAPE@WKT", "Chord_Type", "Gap_Length_m", "Station_km"]) as cur:
    for row in cur:
        chords.append({
            'geom': transform(to_utm44, wkt.loads(row[0])),
            'type': row[1],
            'gap_m': row[2],
            'stn_km': row[3]
        })
print(f"Synthetic Chords: {len(chords)}")

# 2. Sample Banklines Every 100 m along the UTM line
def audit_bankline(line_utm, name, leg_line_utm):
    total_len = line_utm.length
    step_m = 100.0
    n_pts = int(math.ceil(total_len / step_m))
    
    records = []
    for i in range(n_pts + 1):
        d_along = min(i * step_m, total_len)
        pt_utm = line_utm.interpolate(d_along)
        
        # Distance to Domain 1 water (UTM ground meters)
        dist_water = pt_utm.distance(water_union_utm)
        
        # Distance to legacy bankline (UTM ground meters)
        dist_leg = pt_utm.distance(leg_line_utm)
        
        # Centerline station (UTM ground km from Rishikesh)
        cl_station = cl_geom_utm.project(pt_utm)
        
        # WGS84 coordinates
        pt_wgs = transform(to_wgs84, pt_utm)
        
        records.append({
            'name': name,
            'd_along_m': d_along,
            'd_along_km': d_along / 1000.0,
            'x_utm': pt_utm.x,
            'y_utm': pt_utm.y,
            'lon': pt_wgs.x,
            'lat': pt_wgs.y,
            'cl_station_km': cl_station / 1000.0,
            'dist_water_m': dist_water,
            'dist_leg_m': dist_leg
        })
    return pd.DataFrame(records)

print("\n--- Sampling Banklines Every 100 m (Ground UTM 44N) ---")
df_lb = audit_bankline(lb_geom_utm, "Left Bank", leg_lb_geom_utm)
df_rb = audit_bankline(rb_geom_utm, "Right Bank", leg_rb_geom_utm)

for df, name in [(df_lb, "Left Bank"), (df_rb, "Right Bank")]:
    n_total = len(df)
    n_gt_300 = len(df[df['dist_water_m'] > 300.0])
    n_gt_1000 = len(df[df['dist_water_m'] > 1000.0])
    
    pct_gt_300 = (n_gt_300 / n_total) * 100.0
    pct_gt_1000 = (n_gt_1000 / n_total) * 100.0
    
    km_gt_300 = n_gt_300 * 0.1
    km_gt_1000 = n_gt_1000 * 0.1
    
    # Legacy comparison
    n_leg_gt_300 = len(df[df['dist_leg_m'] > 300.0])
    pct_leg_gt_300 = (n_leg_gt_300 / n_total) * 100.0
    km_leg_gt_300 = n_leg_gt_300 * 0.1
    
    print(f"\n{name} ({len(df)*0.1:.1f} km evaluated):")
    print(f"  Distance to Water > 300 m:  {pct_gt_300:.1f}% ({km_gt_300:.2f} km)")
    print(f"  Distance to Water > 1 km:    {pct_gt_1000:.1f}% ({km_gt_1000:.2f} km)")
    print(f"  Distance to Legacy > 300 m: {pct_leg_gt_300:.1f}% ({km_leg_gt_300:.2f} km)")

# 3. Contiguous Runs > 300 m from Water
def extract_contiguous_runs(df, threshold_col, threshold_val, bank_name):
    runs = []
    in_run = False
    start_idx = None
    
    for idx, row in df.iterrows():
        val = row[threshold_col]
        if val > threshold_val:
            if not in_run:
                in_run = True
                start_idx = idx
        else:
            if in_run:
                in_run = False
                end_idx = idx - 1
                run_df = df.loc[start_idx:end_idx]
                runs.append({
                    'bank': bank_name,
                    'start_km': run_df['d_along_km'].iloc[0],
                    'end_km': run_df['d_along_km'].iloc[-1],
                    'length_km': (run_df['d_along_km'].iloc[-1] - run_df['d_along_km'].iloc[0]) + 0.1,
                    'cl_start_km': run_df['cl_station_km'].iloc[0],
                    'cl_end_km': run_df['cl_station_km'].iloc[-1],
                    'max_dist_m': run_df[threshold_col].max(),
                    'mean_dist_m': run_df[threshold_col].mean(),
                    'peak_lon': run_df.loc[run_df[threshold_col].idxmax(), 'lon'],
                    'peak_lat': run_df.loc[run_df[threshold_col].idxmax(), 'lat'],
                    'peak_cl_stn': run_df.loc[run_df[threshold_col].idxmax(), 'cl_station_km']
                })
    if in_run:
        end_idx = len(df) - 1
        run_df = df.loc[start_idx:end_idx]
        runs.append({
            'bank': bank_name,
            'start_km': run_df['d_along_km'].iloc[0],
            'end_km': run_df['d_along_km'].iloc[-1],
            'length_km': (run_df['d_along_km'].iloc[-1] - run_df['d_along_km'].iloc[0]) + 0.1,
            'cl_start_km': run_df['cl_station_km'].iloc[0],
            'cl_end_km': run_df['cl_station_km'].iloc[-1],
            'max_dist_m': run_df[threshold_col].max(),
            'mean_dist_m': run_df[threshold_col].mean(),
            'peak_lon': run_df.loc[run_df[threshold_col].idxmax(), 'lon'],
            'peak_lat': run_df.loc[run_df[threshold_col].idxmax(), 'lat'],
            'peak_cl_stn': run_df.loc[run_df[threshold_col].idxmax(), 'cl_station_km']
        })
    return pd.DataFrame(runs)

runs_lb_300 = extract_contiguous_runs(df_lb, 'dist_water_m', 300.0, 'LB')
runs_rb_300 = extract_contiguous_runs(df_rb, 'dist_water_m', 300.0, 'RB')
all_runs_water_300 = pd.concat([runs_lb_300, runs_rb_300]).sort_values(by='length_km', ascending=False).reset_index(drop=True)

print("\n--- Top 10 Longest Runs > 300 m from Domain 1 Water ---")
for idx, r in all_runs_water_300.head(10).iterrows():
    print(f"{idx+1}. {r['bank']} | Run Len: {r['length_km']:.2f} km | Max Dist: {r['max_dist_m']:.1f} m | Mean Dist: {r['mean_dist_m']:.1f} m | Centerline Stn: {r['cl_start_km']:.1f} - {r['cl_end_km']:.1f} km | Peak: ({r['peak_lon']:.4f}, {r['peak_lat']:.4f})")

# 4. Contiguous Runs > 1 km from Domain 1 Water
runs_lb_1000 = extract_contiguous_runs(df_lb, 'dist_water_m', 1000.0, 'LB')
runs_rb_1000 = extract_contiguous_runs(df_rb, 'dist_water_m', 1000.0, 'RB')
all_runs_water_1000 = pd.concat([runs_lb_1000, runs_rb_1000]).sort_values(by='length_km', ascending=False).reset_index(drop=True)

print(f"\n--- Contiguous Runs > 1 km from Domain 1 Water (Total: {len(all_runs_water_1000)}) ---")
for idx, r in all_runs_water_1000.iterrows():
    print(f"{idx+1}. {r['bank']} | Run Len: {r['length_km']:.2f} km | Max Dist: {r['max_dist_m']:.1f} m | Mean Dist: {r['mean_dist_m']:.1f} m | Centerline Stn: {r['cl_start_km']:.1f} - {r['cl_end_km']:.1f} km | Peak: ({r['peak_lon']:.4f}, {r['peak_lat']:.4f})")

# 5. Legacy Departure Comparison
runs_lb_leg_300 = extract_contiguous_runs(df_lb, 'dist_leg_m', 300.0, 'LB')
runs_rb_leg_300 = extract_contiguous_runs(df_rb, 'dist_leg_m', 300.0, 'RB')
all_runs_leg_300 = pd.concat([runs_lb_leg_300, runs_rb_leg_300]).sort_values(by='length_km', ascending=False).reset_index(drop=True)

print(f"\n--- Contiguous Runs > 300 m from Legacy Bankline (Total: {len(all_runs_leg_300)}, LB: {len(runs_lb_leg_300)}, RB: {len(runs_rb_leg_300)}) ---")
print("Top 10 Legacy Departure Runs:")
for idx, r in all_runs_leg_300.head(10).iterrows():
    print(f"{idx+1}. {r['bank']} | Run Len: {r['length_km']:.2f} km | Max Dist: {r['max_dist_m']:.1f} m | Centerline Stn: {r['cl_start_km']:.1f} - {r['cl_end_km']:.1f} km | Peak: ({r['peak_lon']:.4f}, {r['peak_lat']:.4f})")

runs_leg_ge_2km = all_runs_leg_300[all_runs_leg_300['length_km'] >= 2.0]
print(f"\nLegacy Runs >= 2.0 km (Total: {len(runs_leg_ge_2km)}):")
for idx, r in runs_leg_ge_2km.iterrows():
    print(f"  {r['bank']} | Len: {r['length_km']:.2f} km | Max Dist: {r['max_dist_m']:.1f} m | Stn: {r['cl_start_km']:.1f} - {r['cl_end_km']:.1f} km | Peak: ({r['peak_lon']:.4f}, {r['peak_lat']:.4f})")
