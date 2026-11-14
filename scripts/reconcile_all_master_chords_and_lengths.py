import arcpy, pyproj, math, numpy as np, pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union, transform

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_ganga = f"{workspace_dir}/Ganga.gdb"
gdb_clean = f"{workspace_dir}/Ganga_Current_Banklines.gdb"
tables_dir = f"{workspace_dir}/outputs/tables"
art_dir = r"C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"

tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_4326_to_utm44 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32644', always_xy=True).transform
tf_4326_to_utm45 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32645', always_xy=True).transform

# 1. Load Banklines
with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Stage3', ['SHAPE@WKT']) as cur:
    lb_s3 = wkt.loads(next(cur)[0])
if lb_s3.geom_type == 'MultiLineString': lb_s3 = max(lb_s3.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Stage3', ['SHAPE@WKT']) as cur:
    rb_s3 = wkt.loads(next(cur)[0])
if rb_s3.geom_type == 'MultiLineString': rb_s3 = max(rb_s3.geoms, key=lambda g: g.length)

# MultiTemporal for unpruned loops
with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Left_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: lb_raw = wkt.loads(w)
if lb_raw.geom_type == 'MultiLineString': lb_raw = max(lb_raw.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Right_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: rb_raw = wkt.loads(w)
if rb_raw.geom_type == 'MultiLineString': rb_raw = max(rb_raw.geoms, key=lambda g: g.length)

# Centerline
with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if cl.geom_type == 'MultiLineString': cl = max(cl.geoms, key=lambda g: g.length)

# Domain 1 water polygons
d1_polys = []
with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_2022_Classified_Water_Features', ['SHAPE@WKT', 'In_Bankline_Domain']) as cur:
    for row in cur:
        if row[1] == 1 and row[0]:
            try: d1_polys.append(wkt.loads(row[0]))
            except: pass
water_union = unary_union(d1_polys)

print(f"Loaded base vectors and {len(d1_polys)} water polygons.")
