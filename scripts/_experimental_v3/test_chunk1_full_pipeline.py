import os, sys, time, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union, substring, split
import pyproj

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from RiverBodyExtractor import bridge_channel_gaps

gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"
lb_leg_fc = f"{gdb}/Ganga_2022_Left_Bank"
rb_leg_fc = f"{gdb}/Ganga_2022_Right_Bank"

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
wgs84 = pyproj.CRS("EPSG:4326")

to_utm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform
to_wgs = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl_wm = get_single_line(wkt.loads(next(cur)[0]))

with arcpy.da.SearchCursor(lb_leg_fc, ['SHAPE@WKT']) as cur:
    lb_leg = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(rb_leg_fc, ['SHAPE@WKT']) as cur:
    rb_leg = get_single_line(wkt.loads(next(cur)[0]))

lb_leg_utm = transform(to_utm, lb_leg)
rb_leg_utm = transform(to_utm, rb_leg)

# Classification map
df_class = pd.read_csv(os.path.join(repo_root, "outputs", "tables", "thalweg_continuity_vs_800m_baseline_full_comparison.csv"))
oid_to_class = {}
for _, row in df_class.iterrows():
    oids = str(row['source_oids']).split(';')
    for o in oids:
        try:
            oid_int = int(o.strip())
            oid_to_class[oid_int] = int(row['thalweg_50m_domain'])
        except:
            pass

s_start = 50000.0
s_end = 200000.0

def get_transect_utm(cl, s, half_w=15000.0):
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 30.0))
    pt_b = cl.interpolate(max(0.0, s - 30.0))
    dx, dy = pt_f.x - pt_b.x, pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    nx, ny = -uy, ux
    p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    return LineString([transform(to_utm, p_left_wm), transform(to_utm, p_right_wm)])

t_start_utm = get_transect_utm(cl_wm, s_start)
t_end_utm = get_transect_utm(cl_wm, s_end)

cl_sub_wm = substring(cl_wm, s_start, s_end)
cl_sub_utm = transform(to_utm, cl_sub_wm)

# Collect Domain 1 geoms
d1_geoms = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT']) as cur:
    for oid, gwkt in cur:
        if oid_to_class.get(oid) == 1:
            g_wm = wkt.loads(gwkt)
            st = cl_wm.project(g_wm.centroid)
            if s_start - 5000.0 <= st <= s_end + 5000.0:
                g_utm = transform(to_utm, g_wm)
                d1_geoms.append(g_utm)

print(f"Domain 1 candidate features: {len(d1_geoms)}")

# 1. Bridge gaps along guide line
solid, conns, records = bridge_channel_gaps(
    channel_polygons=d1_geoms,
    guide_line=cl_sub_utm,
    bridge_width_m=120.0,
    welding_buffer_m=15.0,
    max_bridge_gap_m=25000.0,
    max_island_area_m2=1_000_000.0,
    max_braid_gap_m=2400.0,
    min_braid_area_m2=30_000.0,
    min_braid_char_width_m=25.0,
    max_braid_dist_from_guide_m=4000.0,
    return_records=True
)

if isinstance(solid, MultiPolygon):
    solid_main = max(solid.geoms, key=lambda g: g.area)
else:
    solid_main = solid

print(f"Solid main area: {solid_main.area/10000:.1f} ha")

# 2. Morphological Closing with Hole-Filling
R = 1200.0
b_pos = solid_main.buffer(R, resolution=16)
if isinstance(b_pos, MultiPolygon):
    b_pos_filled = MultiPolygon([Polygon(g.exterior) for g in b_pos.geoms])
else:
    b_pos_filled = Polygon(b_pos.exterior)

belt_main = b_pos_filled.buffer(-R, resolution=16)
if isinstance(belt_main, MultiPolygon):
    belt_main = max(belt_main.geoms, key=lambda g: g.area)

print(f"Belt main area: {belt_main.area/10000:.1f} ha")

# 3. Slicing with transects
ext_ring = LineString(belt_main.exterior.coords)
cutter = unary_union([t_start_utm, t_end_utm])
split_pieces = split(ext_ring, cutter)

s_pts = ext_ring.intersection(t_start_utm)
e_pts = ext_ring.intersection(t_end_utm)
def extract_pts(geom):
    if geom.is_empty: return []
    if isinstance(geom, Point): return [geom]
    if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
    return []

start_list = extract_pts(s_pts)
end_list = extract_pts(e_pts)
is_start = lambda pt: any(pt.distance(sp) < 2.0 for sp in start_list)
is_end = lambda pt: any(pt.distance(ep) < 2.0 for ep in end_list)

conn = []
for g in split_pieces.geoms:
    p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
    if (is_start(p0) and is_end(p1)) or (is_start(p1) and is_end(p0)):
        conn.append(g)

print(f"Connecting lines found: {len(conn)}")
if len(conn) >= 2:
    conn.sort(key=lambda g: t_start_utm.project(Point(g.coords[0]) if is_start(Point(g.coords[0])) else Point(g.coords[-1])))
    lb_raw, rb_raw = conn[0], conn[-1]
    if not is_start(Point(lb_raw.coords[0])): lb_raw = LineString(list(lb_raw.coords)[::-1])
    if not is_start(Point(rb_raw.coords[0])): rb_raw = LineString(list(rb_raw.coords)[::-1])
    
    lb_v3_utm = lb_raw.simplify(30.0, preserve_topology=True)
    rb_v3_utm = rb_raw.simplify(30.0, preserve_topology=True)
    
    print(f"LB v3 length: {lb_v3_utm.length/1000:.2f} km")
    print(f"RB v3 length: {rb_v3_utm.length/1000:.2f} km")
    
    inter = lb_v3_utm.intersection(rb_v3_utm)
    crossings = 0 if inter.is_empty else (1 if isinstance(inter, Point) else len(inter.geoms))
    print(f"Crossings: {crossings}")
else:
    print("WARNING: Could not find 2 connecting lines spanning start to end!")
