# -*- coding: utf-8 -*-
"""
audit_thalweg_to_centerline_distances.py

Measures the distance from the primary wetted thalweg / river trunk
to Ganga_2022_Centerline along the entire 1,770 km corridor.
Reports percentiles and lists all reaches where departure exceeds 800 m.
"""

import os, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import unary_union, transform
from shapely.strtree import STRtree
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_geom_wm = wkt.loads(next(cur)[0])
if hasattr(cl_geom_wm, 'geoms'):
    cl_geom_wm = LineString([c for g in cl_geom_wm.geoms for c in g.coords])

cl_len_wm = cl_geom_wm.length

# 2. Load Primary River Polygons (polygons with large area)
print("Loading large river polygons...", flush=True)
river_polys_wm = []
fields = ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        if r[1] >= 100_000.0: # >= 10 ha
            g = wkt.loads(r[2])
            # Only consider polygons within 10 km of centerline
            if cl_geom_wm.distance(g) <= 10_000.0:
                river_polys_wm.append(g)

print(f"Loaded {len(river_polys_wm)} candidate river polygons.", flush=True)
river_union_wm = unary_union(river_polys_wm)

# 3. Sample along the Centerline every 500 m
step_m = 500.0
num_samples = int(cl_len_wm / step_m)

samples = []
for i in range(num_samples + 1):
    dist_along_wm = i * step_m
    pt_cl_wm = cl_geom_wm.interpolate(dist_along_wm)
    c_lon, c_lat = to_wgs84(pt_cl_wm.x, pt_cl_wm.y)
    
    # Distance from centerline point to the wetted river polygon
    dist_to_water_wm = river_union_wm.distance(pt_cl_wm)
    # Ground scale factor: 1 / cos(lat)
    scale_factor = 1.0 / math.cos(math.radians(c_lat))
    dist_to_water_ground = dist_to_water_wm / scale_factor
    
    # Corridor ground station (using 1770.8 km total)
    station_ground_km = (dist_along_wm / cl_len_wm) * 1770.80
    
    samples.append({
        'sample_index': i,
        'station_ground_km': station_ground_km,
        'dist_along_wm_m': dist_along_wm,
        'lon': c_lon,
        'lat': c_lat,
        'dist_to_water_ground_m': dist_to_water_ground,
        'dist_to_water_wm_m': dist_to_water_wm
    })

df_samples = pd.DataFrame(samples)

# Compute Distribution
print("\n=== DISTRIBUTION OF DISTANCE FROM CENTERLINE TO WETTED CHANNEL ===", flush=True)
p = [0, 25, 50, 75, 90, 95, 99, 100]
p_vals = np.percentile(df_samples['dist_to_water_ground_m'], p)
for pct, val in zip(p, p_vals):
    print(f"  {pct}th percentile: {val:.1f} m")

# Identify continuous reaches where distance exceeds 800 m
exceed_800 = df_samples[df_samples['dist_to_water_ground_m'] > 800.0]
print(f"\nTotal samples where Centerline is > 800 m from wetted channel: {len(exceed_800)} / {len(df_samples)} ({len(exceed_800)/len(df_samples)*100:.2f}%)", flush=True)

# Group contiguous runs of exceedance
runs = []
curr_run = []
for idx, r in df_samples.iterrows():
    if r['dist_to_water_ground_m'] > 800.0:
        curr_run.append(r)
    else:
        if len(curr_run) > 0:
            runs.append(curr_run)
            curr_run = []
if len(curr_run) > 0:
    runs.append(curr_run)

reach_records = []
for r_idx, run in enumerate(runs):
    start_stn = run[0]['station_ground_km']
    end_stn = run[-1]['station_ground_km']
    span_km = end_stn - start_stn + (step_m / 1000.0 / 1.11)
    max_d = max(x['dist_to_water_ground_m'] for x in run)
    mean_d = sum(x['dist_to_water_ground_m'] for x in run) / len(run)
    mid_lon = run[len(run)//2]['lon']
    mid_lat = run[len(run)//2]['lat']
    reach_records.append({
        'reach_id': r_idx + 1,
        'start_station_km': round(start_stn, 2),
        'end_station_km': round(end_stn, 2),
        'span_km': round(span_km, 2),
        'max_dist_ground_m': round(max_d, 1),
        'mean_dist_ground_m': round(mean_d, 1),
        'center_lon': round(mid_lon, 4),
        'center_lat': round(mid_lat, 4)
    })

df_reaches = pd.DataFrame(reach_records).sort_values('span_km', ascending=False)
os.makedirs('outputs/tables', exist_ok=True)
df_reaches.to_csv('outputs/tables/centerline_thalweg_exceedance_reaches_gt800m.csv', index=False)
df_samples.to_csv('outputs/tables/centerline_thalweg_distance_distribution.csv', index=False)

print(f"\nIdentified {len(df_reaches)} distinct reaches where distance exceeds 800 m.")
print("Top 10 longest departure reaches:")
for _, r in df_reaches.head(10).iterrows():
    print(f"  Reach {int(r['reach_id'])}: Station {r['start_station_km']} to {r['end_station_km']} km (Span: {r['span_km']} km, Max Dist: {r['max_dist_ground_m']} m) at ({r['center_lon']}E, {r['center_lat']}N)")

print("\nAudit complete!", flush=True)
