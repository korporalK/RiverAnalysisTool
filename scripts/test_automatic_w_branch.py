import arcpy, pyproj, math, numpy as np, pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union, transform

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_ganga = f"{workspace_dir}/Ganga.gdb"
gdb_clean = f"{workspace_dir}/Ganga_Current_Banklines.gdb"

tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

# Load unpruned Stage 3 lines
with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Left_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: lb_raw = wkt.loads(w)
if lb_raw.geom_type == 'MultiLineString': lb_raw = max(lb_raw.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Right_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: rb_raw = wkt.loads(w)
if rb_raw.geom_type == 'MultiLineString': rb_raw = max(rb_raw.geoms, key=lambda g: g.length)

# Water polygons in Chapra and Danapur
d1_polys = []
with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_2022_Classified_Water_Features', ['SHAPE@WKT', 'In_Bankline_Domain']) as cur:
    for row in cur:
        if row[1] == 1 and row[0]:
            try: d1_polys.append(wkt.loads(row[0]))
            except: pass
water_union = unary_union(d1_polys)

# Test Chapra loop
# Start: (84.64710549, 25.76199884), End: (84.65340915, 25.75961541)
p_ch_s = tf_4326_to_3857(84.64710549, 25.76199884)
p_ch_e = tf_4326_to_3857(84.65340915, 25.75961541)
coords_lb = list(lb_raw.coords)
i1 = min(range(len(coords_lb)), key=lambda k: Point(coords_lb[k]).distance(Point(p_ch_s)))
i2 = min(range(len(coords_lb)), key=lambda k: Point(coords_lb[k]).distance(Point(p_ch_e)))
if i1 > i2: i1, i2 = i2, i1
loop_chapra = LineString(coords_lb[i1:i2+1])
poly_chapra = Polygon(list(loop_chapra.coords) + [loop_chapra.coords[0]])

# Intersect with water
water_chapra = water_union.intersection(poly_chapra)
# Project to UTM 45
poly_ch_utm = transform(tf_3857_to_utm45, poly_chapra)
water_ch_utm = transform(tf_3857_to_utm45, water_chapra)
loop_ch_utm = transform(tf_3857_to_utm45, loop_chapra)

water_area = water_ch_utm.area
loop_len = loop_ch_utm.length
mean_wetted_w = water_area / (loop_len / 2.0)
print(f"Chapra Loop: L = {loop_len:.1f} m, Water Area = {water_area/1e4:.2f} ha, Mean Wetted Width = {mean_wetted_w:.1f} m")

# Measure transect widths inside loop
# Sample 20 points along the loop, shoot normal towards interior
transect_widths = []
for f in np.linspace(0.1, 0.9, 25):
    pt = loop_ch_utm.interpolate(f, normalized=True)
    # find distance to opposite side of water
    # buffer pt slightly and test width
    buf = pt.buffer(500.0)
    w_sub = water_ch_utm.intersection(buf)
    if not w_sub.is_empty:
        # width estimate
        transect_widths.append(w_sub.area / 1000.0)

if transect_widths:
    print(f"Chapra Transect Wetted Widths: Median = {np.median(transect_widths):.1f} m, Min = {np.min(transect_widths):.1f} m, Max = {np.max(transect_widths):.1f} m")
