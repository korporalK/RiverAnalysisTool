# -*- coding: utf-8 -*-
"""
inspect_test_reach_patna.py

Inspects the 50 km test reach around Spot 4 (Patna / Raghopur Diara).
- Extracts station window 1,522 km to 1,572 km along Ganga_2022_Centerline
- Checks old banklines (Ganga_2022_Left_Bank, Ganga_2022_Right_Bank)
- Checks wetted polygons and thalweg-continuity classification
"""

import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import transform
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
lb_fc = f'{gdb}/Ganga_2022_Left_Bank'
rb_fc = f'{gdb}/Ganga_2022_Right_Bank'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm45_from_wm = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
to_wm_from_utm45 = pyproj.Transformer.from_crs(utm45, wm, always_xy=True).transform

# 1. Centerline & Stationing
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        cl_wm = wkt.loads(row[0])
        break

p_spot4_wm = Point(to_wm(85.2850, 25.5728))
s_spot4 = cl_wm.project(p_spot4_wm)

s_start = max(0.0, s_spot4 - 25000.0)
s_end = min(cl_wm.length, s_spot4 + 25000.0)

print(f"Centerline total length: {cl_wm.length/1000.0:.2f} km")
print(f"Spot 4 station: {s_spot4/1000.0:.2f} km")
print(f"Test reach station range: {s_start/1000.0:.2f} km to {s_end/1000.0:.2f} km (Length: {(s_end - s_start)/1000.0:.2f} km)")

# Sub-line of centerline
pts = []
for d in np.linspace(s_start, s_end, 200):
    pts.append(cl_wm.interpolate(d))
cl_sub_wm = LineString(pts)

# Create buffer around centerline for reach bounding box (e.g. 12 km width to cover entire active belt)
reach_buffer_wm = cl_sub_wm.buffer(12000.0, cap_style=2)
reach_bounds_wm = reach_buffer_wm.bounds

min_lon, min_lat = to_wgs84(reach_bounds_wm[0], reach_bounds_wm[1])
max_lon, max_lat = to_wgs84(reach_bounds_wm[2], reach_bounds_wm[3])

print(f"Reach WGS84 Extent: Lon [{min_lon:.4f}, {max_lon:.4f}], Lat [{min_lat:.4f}, {max_lat:.4f}]")

# Check old banklines
with arcpy.da.SearchCursor(lb_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        old_lb_wm = wkt.loads(row[0])
        break

with arcpy.da.SearchCursor(rb_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        old_rb_wm = wkt.loads(row[0])
        break

print(f"Old LB total length: {old_lb_wm.length/1000.0:.2f} km")
print(f"Old RB total length: {old_rb_wm.length/1000.0:.2f} km")

# Load thalweg continuity comparison table
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')
print(f"Total features in corpus: {len(df_comp)}")

# How many features in reach?
# Check by bounding box
df_reach = df_comp[(df_comp['wgs84_lon'] >= min_lon) & (df_comp['wgs84_lon'] <= max_lon) &
                   (df_comp['wgs84_lat'] >= min_lat) & (df_comp['wgs84_lat'] <= max_lat)]

print(f"Features in reach bounding box: {len(df_reach)}")
print(f"  Thalweg Domain 1 (River): {len(df_reach[df_reach['thalweg_50m_domain'] == 1])}")
print(f"  Thalweg Domain 0 (Not-River): {len(df_reach[df_reach['thalweg_50m_domain'] == 0])}")
print(f"  Canal Blacklisted in Reach: {len(df_reach[df_reach['is_canal_blacklisted'] == True])}")
