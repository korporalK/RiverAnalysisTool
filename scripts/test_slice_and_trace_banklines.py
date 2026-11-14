# -*- coding: utf-8 -*-
"""
test_slice_and_trace_banklines.py

Tests slicing the closed envelope exterior with upstream and downstream
transects, orienting Left Bank and Right Bank, and auditing smoothness,
U-turns, and crossings.
"""

import math
import arcpy
import numpy as np
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString
from shapely.ops import transform, unary_union, split, linemerge
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm45_from_wm = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
to_wm_from_utm45 = pyproj.Transformer.from_crs(utm45, wm, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        cl_wm = wkt.loads(row[0])
        break

p_spot4_wm = Point(to_wm(85.2850, 25.5728))
s_spot4 = cl_wm.project(p_spot4_wm)
s_start = max(0.0, s_spot4 - 25000.0) # 1,522 km
s_end = min(cl_wm.length, s_spot4 + 25000.0) # 1,572 km

def get_transect_utm(cl, s, half_w=15000.0):
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 30.0))
    pt_b = cl.interpolate(max(0.0, s - 30.0))
    dx = pt_f.x - pt_b.x
    dy = pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    nx, ny = -uy, ux # pointing Left (North)
    p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    p_l_utm = transform(to_utm45_from_wm, p_left_wm)
    p_r_utm = transform(to_utm45_from_wm, p_right_wm)
    return LineString([p_l_utm, p_r_utm])

t_start = get_transect_utm(cl_wm, s_start, 15000.0)
t_end = get_transect_utm(cl_wm, s_end, 15000.0)

# Centerline subline in UTM45
cl_sub_pts = [transform(to_utm45_from_wm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
cl_sub = LineString(cl_sub_pts)

# Load Thalweg Domain 1 OIDs in reach
import pandas as pd
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

# Reach bounds in WGS84
min_lon, max_lon = 85.00, 85.62
min_lat, max_lat = 25.43, 25.76

df_reach = df_comp[(df_comp['wgs84_lon'] >= min_lon) & (df_comp['wgs84_lon'] <= max_lon) &
                   (df_comp['wgs84_lat'] >= min_lat) & (df_comp['wgs84_lat'] <= max_lat)]

d1_df = df_reach[df_reach['thalweg_50m_domain'] == 1]
d1_oids = set()
for s in d1_df['source_oids']:
    for x in str(s).split(';'):
        if x.strip(): d1_oids.add(int(x.strip()))

d1_geoms = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT'], f"OBJECTID IN ({','.join(map(str, d1_oids))})") as cur:
    for row in cur:
        g = transform(to_utm45_from_wm, wkt.loads(row[1]))
        d1_geoms.append(g)

# Morphological closing
d1_union = unary_union(d1_geoms)
R = 1200.0
closed = d1_union.buffer(R, resolution=16).buffer(-R, resolution=16)
if isinstance(closed, MultiPolygon):
    closed_main = max(closed.geoms, key=lambda g: g.area)
else:
    closed_main = closed

ext = closed_main.exterior

# Intersect ext with t_start and t_end
pts_start = ext.intersection(t_start)
pts_end = ext.intersection(t_end)

print(f"pts_start type: {pts_start.geom_type}")
print(f"pts_end type: {pts_end.geom_type}")

def extract_pts(geom):
    if geom.is_empty: return []
    if isinstance(geom, Point): return [geom]
    if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
    return []

start_list = extract_pts(pts_start)
end_list = extract_pts(pts_end)

print(f"Start intersections: {len(start_list)}")
for p in start_list:
    # project on t_start from left to right
    proj_d = t_start.project(p)
    print(f"  Start pt: ({p.x:.1f}, {p.y:.1f}), dist along transect = {proj_d:.1f} m")

print(f"End intersections: {len(end_list)}")
for p in end_list:
    proj_d = t_end.project(p)
    print(f"  End pt: ({p.x:.1f}, {p.y:.1f}), dist along transect = {proj_d:.1f} m")

# Identify Left vs Right on start transect
# t_start is defined from Left to Right: smaller project dist = Left, larger = Right
start_lb_pt = min(start_list, key=lambda p: t_start.project(p))
start_rb_pt = max(start_list, key=lambda p: t_start.project(p))

end_lb_pt = min(end_list, key=lambda p: t_end.project(p))
end_rb_pt = max(end_list, key=lambda p: t_end.project(p))

print(f"Start LB: ({start_lb_pt.x:.1f}, {start_lb_pt.y:.1f})")
print(f"Start RB: ({start_rb_pt.x:.1f}, {start_rb_pt.y:.1f})")
print(f"End LB: ({end_lb_pt.x:.1f}, {end_lb_pt.y:.1f})")
print(f"End RB: ({end_rb_pt.x:.1f}, {end_rb_pt.y:.1f})")

# Split the ring by t_start and t_end
ext_line = LineString(ext.coords)
cutter = unary_union([t_start, t_end])
split_result = split(ext_line, cutter)
print(f"Split result pieces: {len(split_result.geoms)}")

# Each piece will connect either (start_lb to end_lb), (start_rb to end_rb), or outside the reach
lb_candidates = []
rb_candidates = []

for idx, g in enumerate(split_result.geoms):
    p0 = Point(g.coords[0])
    p1 = Point(g.coords[-1])
    # check mid point station along centerline
    mid_p = g.interpolate(0.5, normalized=True)
    mid_s = cl_sub.project(mid_p)
    # Check if this segment connects start and end
    d_s_lb = min(p0.distance(start_lb_pt), p1.distance(start_lb_pt))
    d_e_lb = min(p0.distance(end_lb_pt), p1.distance(end_lb_pt))
    d_s_rb = min(p0.distance(start_rb_pt), p1.distance(start_rb_pt))
    d_e_rb = min(p0.distance(end_rb_pt), p1.distance(end_rb_pt))
    
    print(f"Piece {idx+1}: len={g.length/1000.0:.2f} km, d_s_lb={d_s_lb:.1f}, d_e_lb={d_e_lb:.1f}, d_s_rb={d_s_rb:.1f}, d_e_rb={d_e_rb:.1f}")
    
    if d_s_lb < 50.0 and d_e_lb < 50.0:
        lb_candidates.append(g)
    elif d_s_rb < 50.0 and d_e_rb < 50.0:
        rb_candidates.append(g)

if lb_candidates:
    lb_line = lb_candidates[0]
    print(f"SUCCESS: Left Bank identified! Length = {lb_line.length/1000.0:.2f} km")
if rb_candidates:
    rb_line = rb_candidates[0]
    print(f"SUCCESS: Right Bank identified! Length = {rb_line.length/1000.0:.2f} km")
