# -*- coding: utf-8 -*-
"""
sample_independent_sandbar_widths.py

Samples empirical dry sandbar widths (dry intervals between wetted channels)
along cross-corridor transects perpendicular to the river corridor.
Evaluates the cumulative distribution of bar widths and provides empirical
grounding for closing radius R = 1,200 m (gap bridging capacity 2R = 2,400 m).
Also quantifies channel belt confinement along the corridor.
"""

import os, json, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
out_dir_tables = 'outputs/tables'
out_dir_figures = 'outputs/figures'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# Load centerline
centerline_wkt = None
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        centerline_wkt = row[0]
        break

g_cl_wm = wkt.loads(centerline_wkt)

# Load wetted polygons
print("Loading wetted polygons...", flush=True)
polys_by_zone = {'utm44': [], 'utm45': []}
fields = ['OBJECTID', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for row in cur:
        oid = row[0]
        g = wkt.loads(row[1])
        c = g.centroid
        lon, _ = to_wgs84(c.x, c.y)
        if lon >= 84.0:
            g_utm = transform(to_utm45, g)
            polys_by_zone['utm45'].append(g_utm)
        else:
            g_utm = transform(to_utm44, g)
            polys_by_zone['utm44'].append(g_utm)

print(f"Loaded {len(polys_by_zone['utm44'])} polys in UTM44 and {len(polys_by_zone['utm45'])} in UTM45", flush=True)

from shapely.strtree import STRtree
tree_utm44 = STRtree(polys_by_zone['utm44'])
tree_utm45 = STRtree(polys_by_zone['utm45'])

# Sample transects along centerline every 2.5 km
total_len_wm = g_cl_wm.length
num_samples = int(total_len_wm / 2500.0)
print(f"Sampling cross-sections along {num_samples} stations...", flush=True)

bar_widths = []
reach_confinements = []

for s_idx in range(1, num_samples):
    dist_along = s_idx * 2500.0
    pt_mid = g_cl_wm.interpolate(dist_along)
    pt_ahead = g_cl_wm.interpolate(min(total_len_wm, dist_along + 50.0))
    pt_behind = g_cl_wm.interpolate(max(0.0, dist_along - 50.0))
    
    # Tangent vector in Web Mercator
    dx = pt_ahead.x - pt_behind.x
    dy = pt_ahead.y - pt_behind.y
    v_len = math.hypot(dx, dy)
    if v_len == 0:
        continue
    ux = dx / v_len
    uy = dy / v_len
    
    # Normal vector
    nx = -uy
    ny = ux
    
    # Create transect line of +/- 8 km (16 km total width)
    p_left_wm = Point(pt_mid.x + nx * 8000.0, pt_mid.y + ny * 8000.0)
    p_right_wm = Point(pt_mid.x - nx * 8000.0, pt_mid.y - ny * 8000.0)
    transect_wm = LineString([p_left_wm, p_right_wm])
    
    # Transform to UTM
    lon_mid, lat_mid = to_wgs84(pt_mid.x, pt_mid.y)
    zone = 'utm45' if lon_mid >= 84.0 else 'utm44'
    trans = to_utm45 if zone == 'utm45' else to_utm44
    transect_utm = transform(trans, transect_wm)
    tree = tree_utm45 if zone == 'utm45' else tree_utm44
    target_polys = polys_by_zone[zone]
    
    # Query intersecting polygons
    candidates = tree.query(transect_utm)
    wetted_intervals = []
    
    for c_idx in candidates:
        poly = target_polys[c_idx]
        if poly.intersects(transect_utm):
            inter = poly.intersection(transect_utm)
            if inter.is_empty:
                continue
            if isinstance(inter, LineString):
                lines = [inter]
            elif hasattr(inter, 'geoms'):
                lines = [g for g in inter.geoms if isinstance(g, LineString)]
            else:
                continue
                
            for l in lines:
                # Measure distance along transect
                d_start = transect_utm.project(Point(l.coords[0]))
                d_end = transect_utm.project(Point(l.coords[-1]))
                s = min(d_start, d_end)
                e = max(d_start, d_end)
                if e - s > 5.0: # at least 5 m wide water
                    wetted_intervals.append((s, e))
                    
    if len(wetted_intervals) >= 2:
        # Merge overlapping intervals
        wetted_intervals.sort(key=lambda x: x[0])
        merged = [wetted_intervals[0]]
        for curr in wetted_intervals[1:]:
            prev = merged[-1]
            if curr[0] <= prev[1] + 10.0: # within 10 m
                merged[-1] = (prev[0], max(prev[1], curr[1]))
            else:
                merged.append(curr)
                
        # Dry intervals between wetted channels (Sandbars / Islands)
        for i in range(len(merged) - 1):
            bar_start = merged[i][1]
            bar_end = merged[i+1][0]
            dry_w = bar_end - bar_start
            # Filter out distant off-corridor gaps (> 5 km)
            if 10.0 <= dry_w <= 5000.0:
                bar_widths.append({
                    'station_km': round(dist_along / 1000.0, 1),
                    'lon': round(lon_mid, 4),
                    'lat': round(lat_mid, 4),
                    'bar_width_m': round(dry_w, 1)
                })
                
        # Total braidplain width (outermost left wetted edge to outermost right wetted edge)
        belt_span_w = merged[-1][1] - merged[0][0]
        reach_confinements.append({
            'station_km': round(dist_along / 1000.0, 1),
            'lon': round(lon_mid, 4),
            'lat': round(lat_mid, 4),
            'belt_span_width_m': round(belt_span_w, 1),
            'num_channels': len(merged)
        })
    elif len(wetted_intervals) == 1:
        single_w = wetted_intervals[0][1] - wetted_intervals[0][0]
        reach_confinements.append({
            'station_km': round(dist_along / 1000.0, 1),
            'lon': round(lon_mid, 4),
            'lat': round(lat_mid, 4),
            'belt_span_width_m': round(single_w, 1),
            'num_channels': 1
        })

df_bars = pd.DataFrame(bar_widths)
df_conf = pd.DataFrame(reach_confinements)

print(f"Sampled {len(df_bars)} dry sandbar intervals across the corridor!", flush=True)

out_bars_csv = f'{out_dir_tables}/independent_sandbar_widths_sample.csv'
out_conf_csv = f'{out_dir_tables}/corridor_reach_confinement_and_belt_width.csv'

df_bars.to_csv(out_bars_csv, index=False)
df_conf.to_csv(out_conf_csv, index=False)

# Compute percentile distribution of bar widths
bw = df_bars['bar_width_m'].values
pcts = [10, 25, 50, 75, 90, 95, 98, 99]
pct_vals = np.percentile(bw, pcts)
pct_summary = {f'p{p}': round(float(v), 1) for p, v in zip(pcts, pct_vals)}
pct_summary['min'] = round(float(np.min(bw)), 1)
pct_summary['mean'] = round(float(np.mean(bw)), 1)
pct_summary['max'] = round(float(np.max(bw)), 1)
pct_summary['total_bars_sampled'] = len(bw)
pct_summary['fraction_bridged_by_R1200_2R2400m'] = round(float(np.mean(bw <= 2400.0)), 4)

with open(f'{out_dir_tables}/independent_sandbar_widths_summary.json', 'w') as f:
    json.dump(pct_summary, f, indent=2)

print("\n--- Independent Sandbar Width Distribution ---")
print(json.dumps(pct_summary, indent=2))

# Reach confinement summary
print("\n--- Reach Confinement Summary ---")
df_conf['confinement_class'] = np.where(df_conf['belt_span_width_m'] < 1500, 'Confined/Incised (Width < 1.5 km)',
                               np.where(df_conf['belt_span_width_m'] < 4000, 'Semi-Confined (1.5 - 4.0 km)',
                               'Unconfined Braidplain (> 4.0 km)'))
conf_summary = df_conf.groupby('confinement_class').agg(
    count=('station_km', 'count'),
    mean_width_m=('belt_span_width_m', 'mean'),
    median_width_m=('belt_span_width_m', 'median'),
    max_width_m=('belt_span_width_m', 'max')
).reset_index()
print(conf_summary)
