# -*- coding: utf-8 -*-
import arcpy, pyproj, numpy as np, math
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import transform, unary_union, split
import pandas as pd

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
centerline_fc = f"{gdb}/Ganga_2022_Centerline"

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44_from_wm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform

with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'):
    cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

def get_transect_utm44(cl, s, half_w=15000.0):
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
    p_l_utm = transform(to_utm44_from_wm, p_left_wm)
    p_r_utm = transform(to_utm44_from_wm, p_right_wm)
    return LineString([p_l_utm, p_r_utm])

s_start, s_end = 430000.0, 480000.0
t_start_utm = get_transect_utm44(cl_wm, s_start, 15000.0)
t_end_utm = get_transect_utm44(cl_wm, s_end, 15000.0)

cl_sub_pts = [transform(to_utm44_from_wm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
cl_sub_utm = LineString(cl_sub_pts)
reach_bbox = box(min(p.x for p in cl_sub_pts) - 14000, min(p.y for p in cl_sub_pts) - 14000, max(p.x for p in cl_sub_pts) + 14000, max(p.y for p in cl_sub_pts) + 14000)

df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

d1_geoms = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT']) as cur:
    for row in cur:
        g_wm = wkt.loads(row[1])
        c = g_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        if 78.5 <= lon <= 79.5 and 27.5 <= lat <= 28.2:
            g_utm = transform(to_utm44_from_wm, g_wm)
            if g_utm.intersects(reach_bbox):
                match = df_comp[df_comp['source_oids'].astype(str).str.contains(rf'\b{row[0]}\b', regex=True)]
                if not match.empty and match.iloc[0]['thalweg_50m_domain'] == 1:
                    d1_geoms.append(g_utm)

d1_union = unary_union(d1_geoms)
R = 1200.0
closed = d1_union.buffer(R, resolution=16).buffer(-R, resolution=16)
closed_main = max(closed.geoms, key=lambda g: g.area) if isinstance(closed, MultiPolygon) else closed
ext = LineString(closed_main.exterior.coords)

cutter = unary_union([t_start_utm, t_end_utm])
pieces = split(ext, cutter)

s_pts = ext.intersection(t_start_utm)
e_pts = ext.intersection(t_end_utm)

def extract_pts(geom):
    if geom.is_empty: return []
    if isinstance(geom, Point): return [geom]
    if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
    return []

s_list = extract_pts(s_pts)
e_list = extract_pts(e_pts)

is_start = lambda pt: any(pt.distance(sp) < 2.0 for sp in s_list)
is_end = lambda pt: any(pt.distance(ep) < 2.0 for ep in e_list)

connecting_pieces = []
for g in pieces.geoms:
    p0 = Point(g.coords[0])
    p1 = Point(g.coords[-1])
    if (is_start(p0) and is_end(p1)) or (is_start(p1) and is_end(p0)):
        connecting_pieces.append(g)

print(f"Connecting pieces found: {len(connecting_pieces)}")

lb_piece = None
rb_piece = None

for g in connecting_pieces:
    mid_pt = g.interpolate(0.5, normalized=True)
    s_proj = cl_sub_utm.project(mid_pt)
    pt_cl = cl_sub_utm.interpolate(s_proj)
    vx, vy = mid_pt.x - pt_cl.x, mid_pt.y - pt_cl.y
    pt_f = cl_sub_utm.interpolate(min(cl_sub_utm.length, s_proj + 10.0))
    pt_b = cl_sub_utm.interpolate(max(0.0, s_proj - 10.0))
    tx, ty = pt_f.x - pt_b.x, pt_f.y - pt_b.y
    cross = tx * vy - ty * vx
    if cross > 0:
        lb_piece = g
        print(f"Left Bank: len = {g.length/1000.0:.2f} km")
    else:
        rb_piece = g
        print(f"Right Bank: len = {g.length/1000.0:.2f} km")
