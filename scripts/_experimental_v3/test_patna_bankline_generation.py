# -*- coding: utf-8 -*-
"""
test_patna_bankline_generation.py

Prototype test for generating new Left and Right banklines for the ~50 km
test reach around Spot 4 (Patna / Raghopur Diara) using the working river
definition (Thalweg Continuity 50 m gap) and R = 1,200 m morphological closing.
"""

import time
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString, box
from shapely.ops import transform, unary_union, split
import pyproj

t0 = time.time()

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

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        cl_wm = wkt.loads(row[0])
        break

p_spot4_wm = Point(to_wm(85.2850, 25.5728))
s_spot4 = cl_wm.project(p_spot4_wm)

s_start = max(0.0, s_spot4 - 25000.0) # 1,522.0 km
s_end = min(cl_wm.length, s_spot4 + 25000.0) # 1,572.0 km

print(f"Station range: {s_start/1000.0:.2f} km to {s_end/1000.0:.2f} km", flush=True)

# 2. Build Upstream and Downstream Transects in Web Mercator
def get_transect(cl, s, half_w=12000.0):
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 20.0))
    pt_b = cl.interpolate(max(0.0, s - 20.0))
    dx = pt_f.x - pt_b.x
    dy = pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    # Normal pointing Left: (-uy, ux)
    nx, ny = -uy, ux
    p_left = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    return LineString([p_left, p_right])

import math
t_start_wm = get_transect(cl_wm, s_start, 12000.0)
t_end_wm = get_transect(cl_wm, s_end, 12000.0)

# Build reach corridor polygon
# Sample centerline points
cl_pts = [cl_wm.interpolate(s) for s in np.linspace(s_start, s_end, 100)]
left_boundary = [Point(p.x - (-((cl_wm.interpolate(min(cl_wm.length, s+10)).y - cl_wm.interpolate(max(0, s-10)).y)/math.hypot(cl_wm.interpolate(min(cl_wm.length, s+10)).x - cl_wm.interpolate(max(0, s-10)).x, cl_wm.interpolate(min(cl_wm.length, s+10)).y - cl_wm.interpolate(max(0, s-10)).y)))*10000.0,
                       p.y + (((cl_wm.interpolate(min(cl_wm.length, s+10)).x - cl_wm.interpolate(max(0, s-10)).x)/math.hypot(cl_wm.interpolate(min(cl_wm.length, s+10)).x - cl_wm.interpolate(max(0, s-10)).x, cl_wm.interpolate(min(cl_wm.length, s+10)).y - cl_wm.interpolate(max(0, s-10)).y)))*10000.0)
                 for s, p in zip(np.linspace(s_start, s_end, 100), cl_pts)]

# Transform transects and centerline to UTM45
cl_sub_pts_utm = [transform(to_utm45_from_wm, p) for p in cl_pts]
cl_sub_utm = LineString(cl_sub_pts_utm)
t_start_utm = transform(to_utm45_from_wm, t_start_wm)
t_end_utm = transform(to_utm45_from_wm, t_end_wm)

# 3. Load Thalweg Continuity Comparison Table
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

# Bounding box of reach in WGS84
min_x_wm = min(p.x for p in cl_pts) - 12000.0
max_x_wm = max(p.x for p in cl_pts) + 12000.0
min_y_wm = min(p.y for p in cl_pts) - 12000.0
max_y_wm = max(p.y for p in cl_pts) + 12000.0

lon1, lat1 = to_wgs84(min_x_wm, min_y_wm)
lon2, lat2 = to_wgs84(max_x_wm, max_y_wm)

min_lon, max_lon = min(lon1, lon2), max(lon1, lon2)
min_lat, max_lat = min(lat1, lat2), max(lat1, lat2)

print(f"BBox: Lon [{min_lon:.4f}, {max_lon:.4f}], Lat [{min_lat:.4f}, {max_lat:.4f}]", flush=True)

df_reach = df_comp[(df_comp['wgs84_lon'] >= min_lon) & (df_comp['wgs84_lon'] <= max_lon) &
                   (df_comp['wgs84_lat'] >= min_lat) & (df_comp['wgs84_lat'] <= max_lat)].copy()

print(f"Candidate features in reach: {len(df_reach)}", flush=True)

# Separate into River (Domain 1) and Not-River (Domain 0)
d1_oids = set()
d0_oids = set()
canal_oids = set()

for idx, r in df_reach.iterrows():
    s_oids = [int(x.strip()) for x in str(r['source_oids']).split(';') if x.strip()]
    if r['is_canal_blacklisted']:
        for o in s_oids: canal_oids.add(o)
    elif r['thalweg_50m_domain'] == 1:
        for o in s_oids: d1_oids.add(o)
    else:
        for o in s_oids: d0_oids.add(o)

print(f"Domain 1 river OIDs: {len(d1_oids)}, Domain 0 OIDs: {len(d0_oids)}, Canal blacklisted: {len(canal_oids)}", flush=True)

# 4. Load Wetted Geometries from GDB
all_reach_oids = d1_oids | d0_oids | canal_oids
poly_geoms_utm = {}
fields = ['OBJECTID', 'SHAPE@WKT']
where_clause = f"OBJECTID IN ({','.join(map(str, all_reach_oids))})" if all_reach_oids else "1=0"

with arcpy.da.SearchCursor(raw_fc, fields, where_clause) as cur:
    for row in cur:
        oid = row[0]
        g_wm = wkt.loads(row[1])
        g_utm = transform(to_utm45_from_wm, g_wm)
        poly_geoms_utm[oid] = g_utm

print(f"Loaded {len(poly_geoms_utm)} polygon geometries in UTM45", flush=True)

# 5. Build Morphological Closed Envelope for River Polygons
# Clip to reach station range
d1_geoms = [poly_geoms_utm[o] for o in d1_oids if o in poly_geoms_utm]
print(f"Unioning {len(d1_geoms)} river geometries...", flush=True)
d1_union = unary_union(d1_geoms)

print(f"River union area: {d1_union.area / 1e6:.2f} km2", flush=True)

# Morphological closing with R = 1,200 m
R = 1200.0
print(f"Applying morphological closing (R = {R:.0f} m)...", flush=True)
t_close0 = time.time()
dilated = d1_union.buffer(R, resolution=16)
closed = dilated.buffer(-R, resolution=16)
print(f"Closing done in {time.time() - t_close0:.2f}s! Closed geom_type: {closed.geom_type}", flush=True)

if isinstance(closed, MultiPolygon):
    # Pick polygon that covers the main channel
    closed_main = max(closed.geoms, key=lambda g: g.area)
else:
    closed_main = closed

print(f"Closed main area: {closed_main.area / 1e6:.2f} km2", flush=True)
print(f"Closed main number of interior holes (bars > 2.4 km not closed): {len(closed_main.interiors)}")

for h_idx, hole in enumerate(closed_main.interiors):
    hp = Polygon(hole)
    c = hp.centroid
    lon_h, lat_h = to_wgs84(*to_wm_from_utm45(c.x, c.y))
    # Approximate width
    mrr = hp.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)[:4]
    lens = [Point(coords[k]).distance(Point(coords[(k+1)%4])) for k in range(4)]
    print(f"  Hole {h_idx+1}: Area = {hp.area/1e6:.2f} km2, MRR = {max(lens):.0f} x {min(lens):.0f} m, Location: Lon {lon_h:.4f}, Lat {lat_h:.4f}")

print(f"Elapsed test run time: {time.time() - t0:.2f}s", flush=True)
