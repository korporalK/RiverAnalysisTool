# -*- coding: utf-8 -*-
"""
investigate_item3_centerline_and_confluences.py

Investigates Item 3:
1. Verifies coordinates of Bijnor Barrage, Ramganga, Kosi, Narora, Naini Bridge
   against Ganga_2022_Centerline, Ganga_2022_Stage1_Raw_Water_Polygons, and imagery.
2. Extracts the true 2022 Thalweg line / wetted centerline.
3. Computes the along-corridor distribution of distance from thalweg to centerline.
4. Identifies and lists all reaches where distance exceeds 800 m.
"""

import os, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import unary_union, transform
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
single_cl_fc = f'{gdb}/Ganga_Single_Centerline'
simplified_cl_fc = f'{gdb}/Ganga_Centerline_Simplified'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_geom_wm = wkt.loads(next(cur)[0])
if hasattr(cl_geom_wm, 'geoms'):
    cl_geom_wm = LineString([c for g in cl_geom_wm.geoms for c in g.coords])

print(f"Loaded Ganga_2022_Centerline: Length = {cl_geom_wm.length/1000.0:.2f} km in EPSG:3857", flush=True)

# Also check Ganga_Single_Centerline if it exists
if arcpy.Exists(single_cl_fc):
    with arcpy.da.SearchCursor(single_cl_fc, ['SHAPE@WKT']) as cur:
        s_geom_wm = wkt.loads(next(cur)[0])
    if hasattr(s_geom_wm, 'geoms'):
        s_geom_wm = LineString([c for g in s_geom_wm.geoms for c in g.coords])
    print(f"Loaded Ganga_Single_Centerline: Length = {s_geom_wm.length/1000.0:.2f} km in EPSG:3857", flush=True)

# 2. Check the 5 contested locations
contested = [
    ("Bijnor Barrage", 78.1219, 29.3736),
    ("Ramganga Confluence", 79.9589, 27.1853),
    ("Kosi Confluence", 87.2514, 25.4167),
    ("Narora Barrage", 78.4239, 28.1978),
    ("Naini Railway Bridge", 81.8653, 25.4194)
]

print("\n--- AUDIT OF CONTESTED COORDINATES AGAINST CENTERLINE & WATER MASK ---", flush=True)
for name, lon, lat in contested:
    x_wm, y_wm = to_wm(lon, lat)
    pt_wm = Point(x_wm, y_wm)
    d_cl_wm = cl_geom_wm.distance(pt_wm)
    # Ground distance approx (at ~26N, scale factor 1/cos 26 ~ 1.112)
    cos_lat = math.cos(math.radians(lat))
    d_cl_ground = d_cl_wm * cos_lat
    
    # Now find nearest water polygon in raw_fc
    nearest_poly_oid = None
    min_dist_water_wm = 999999.0
    # Search within 15 km box
    b_box = box(x_wm - 15000, y_wm - 15000, x_wm + 15000, y_wm + 15000)
    with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT']) as cur:
        for r in cur:
            g = wkt.loads(r[1])
            if g.intersects(b_box):
                dw = g.distance(pt_wm)
                if dw < min_dist_water_wm:
                    min_dist_water_wm = dw
                    nearest_poly_oid = r[0]
                    
    min_dist_water_ground = min_dist_water_wm * cos_lat
    print(f"{name}:")
    print(f"  Stated Coord: ({lon:.4f}E, {lat:.4f}N)")
    print(f"  Distance to Ganga_2022_Centerline: {d_cl_ground:.1f} m ground ({d_cl_wm:.1f} m 3857)")
    print(f"  Distance to nearest raw water polygon: {min_dist_water_ground:.1f} m ground (Nearest OID: {nearest_poly_oid})")
    
    # Project nearest point on centerline to WGS84
    proj_dist = cl_geom_wm.project(pt_wm)
    cl_pt_wm = cl_geom_wm.interpolate(proj_dist)
    cl_lon, cl_lat = to_wgs84(cl_pt_wm.x, cl_pt_wm.y)
    print(f"  Nearest point on Centerline: ({cl_lon:.4f}E, {cl_lat:.4f}N)")

print("\nScript finished.", flush=True)
