# -*- coding: utf-8 -*-
"""
extract_top30_belt_interior_failing.py

Identifies the Top 30 MAIN_RIVER features that fail two-end connectivity
to the continuous primary river trunk during October low flow, but are
preserved in MAIN_RIVER (In_Bankline_Domain = 1) via the Belt-Interior Test.
"""

import os
import sys
import math
import json
import csv
import arcpy
import pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, MultiPolygon, box
from shapely.ops import unary_union, transform, nearest_points
from shapely.strtree import STRtree
from shapely.prepared import prep

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

print("1. Loading centerline...")
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    centerline = wkt.loads(next(cur)[0])
if hasattr(centerline, 'geoms'):
    centerline = LineString([c for g in centerline.geoms for c in g.coords])

print("2. Loading raw water polygons...")
raw_polys = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']) as cur:
    for r in cur:
        raw_polys.append({
            'oid': r[0],
            'area_3857': r[1],
            'perim_3857': r[2],
            'geom': wkt.loads(r[3])
        })

print(f"Total polygons loaded: {len(raw_polys)}")

# Primary continuous trunk channels: large water bodies (area >= 10 km2 in 3857) along centerline
trunk_items = [p for p in raw_polys if p['area_3857'] >= 10_000_000.0 and centerline.distance(p['geom']) <= 1500.0]
trunk_geoms = [p['geom'] for p in trunk_items]
trunk_oids = set(p['oid'] for p in trunk_items)
print(f"Primary trunk channels: {len(trunk_items)} polygons, {sum(p['area_3857'] for p in trunk_items)/1e6:.1f} km2 in 3857")

trunk_union = unary_union(trunk_geoms)
# Active braid belt envelope: closing of trunk channels with R = 1,200m
braid_belt = trunk_union.buffer(1200.0).buffer(-1200.0)
prep_belt = prep(braid_belt)
trunk_tree = STRtree(trunk_geoms)

print("3. Analyzing secondary channels inside braid belt...")
failing_in_belt = []

for p in raw_polys:
    oid = p['oid']
    if oid in trunk_oids:
        continue
    
    geom = p['geom']
    if not geom.is_valid:
        geom = geom.buffer(0)
    if isinstance(geom, MultiPolygon):
        geom = max(geom.geoms, key=lambda g: g.area)
        
    # Check if inside braid belt
    # Centroid inside or >= 50% area inside
    if not prep_belt.intersects(geom):
        continue
    inter_area = geom.intersection(braid_belt).area
    if inter_area / max(1.0, geom.area) < 0.50:
        continue
        
    # Exclude known oxbows/canals
    if oid in (1217, 1538, 87, 292, 1510, 2036, 2251, 2265):
        continue

    centroid_x, centroid_y = geom.centroid.x, geom.centroid.y
    lon, lat = to_wgs84(centroid_x, centroid_y)
    trans = to_utm45 if lon >= 84.0 else to_utm44
    
    # Ground geometry
    p_utm = transform(trans, geom)
    if isinstance(p_utm, MultiPolygon):
        p_utm = max(p_utm.geoms, key=lambda g: g.area)
    area_ground_ha = p_utm.area / 10000.0
    perim_ground_m = p_utm.length
    
    # Only consider significant fluvial channels (area >= 1.0 ha)
    if area_ground_ha < 1.0:
        continue
        
    # Morphometrics
    mrr = p_utm.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)
    edges = [LineString([coords[i], coords[i+1]]) for i in range(4)]
    edges.sort(key=lambda e: e.length, reverse=True)
    axis_len = edges[0].length
    char_wid = (2.0 * p_utm.area / perim_ground_m) if perim_ground_m > 0 else 0.0
    aspect = axis_len / max(1.0, char_wid)
    
    # Sinuosity
    pts = list(p_utm.exterior.coords)
    p0 = pts[0]
    p_far = max(pts, key=lambda pt: Point(pt).distance(Point(p0)))
    chord = Point(p0).distance(Point(p_far))
    straightness = chord / max(1.0, axis_len)
    sinuosity = axis_len / max(1.0, chord)
    
    # Find nearby trunk components
    p_box = box(geom.bounds[0]-15000.0, geom.bounds[1]-15000.0, geom.bounds[2]+15000.0, geom.bounds[3]+15000.0)
    near_indices = trunk_tree.query(p_box)
    near_trunks = [trunk_geoms[int(i)] for i in near_indices]
    if not near_trunks:
        continue
    local_trunk_union = unary_union(near_trunks)
    local_trunk_utm = transform(trans, local_trunk_union)
    
    # Nearest boundary distance
    p1, p2 = nearest_points(p_utm, local_trunk_utm)
    min_dist_trunk = p1.distance(p2)
    
    # Endpoints gap to trunk
    mid1 = Point((edges[0].coords[0][0] + edges[1].coords[1][0])/2.0, (edges[0].coords[0][1] + edges[1].coords[1][1])/2.0)
    mid2 = Point((edges[0].coords[1][0] + edges[0].coords[1][0])/2.0, (edges[0].coords[1][1] + edges[1].coords[1][1])/2.0)
    axis_line = LineString([mid1, mid2])
    proj = [(axis_line.project(Point(pt)), Point(pt)) for pt in pts]
    proj.sort(key=lambda x: x[0])
    end1 = proj[0][1]
    end2 = proj[-1][1]
    
    d_end1 = local_trunk_utm.distance(end1)
    d_end2 = local_trunk_utm.distance(end2)
    inlet_gap = min(d_end1, d_end2)
    outlet_gap = max(d_end1, d_end2)
    
    # If outlet gap > 500m (or inlet gap > 500m), it fails tight two-end connectivity to the main trunk!
    if outlet_gap > 500.0:
        station = centerline.project(Point(centroid_x, centroid_y))
        failing_in_belt.append({
            'oid': oid,
            'lon': round(lon, 4),
            'lat': round(lat, 4),
            'station_km': round(station / 1000.0, 1),
            'area_ha': round(area_ground_ha, 2),
            'axis_len_m': round(axis_len, 1),
            'mean_wid_m': round(char_wid, 1),
            'min_dist_trunk_m': round(min_dist_trunk, 1),
            'inlet_gap_m': round(inlet_gap, 1),
            'outlet_gap_m': round(outlet_gap, 1),
            'sinuosity': round(sinuosity, 2),
            'aspect': round(aspect, 1)
        })

failing_in_belt.sort(key=lambda x: x['area_ha'], reverse=True)
print(f"Total secondary braid channels inside belt failing two-end connectivity to trunk (>500m gap): {len(failing_in_belt)}")

top30 = failing_in_belt[:30]

print("\nTOP 30 MAIN_RIVER FEATURES FAILING TWO-END CONNECTIVITY (PRESERVED VIA BELT-INTERIOR TEST):")
print("-" * 125)
print(f"{'Rank':<5} | {'OID':<6} | {'Station':<10} | {'Area (ha)':<10} | {'Length (m)':<11} | {'Width (m)':<10} | {'Inlet Gap':<10} | {'Outlet Gap':<11} | {'Aspect':<7}")
print("-" * 125)
for i, r in enumerate(top30):
    print(f"{i+1:<5} | {r['oid']:<6} | {r['station_km']:<6.1f} km | {r['area_ha']:<10.2f} | {r['axis_len_m']:<11.1f} | {r['mean_wid_m']:<10.1f} | {r['inlet_gap_m']:<10.1f} | {r['outlet_gap_m']:<11.1f} | {r['aspect']:<7.1f}")
print("-" * 125)

out_json = 'outputs/tables/top30_belt_interior_main_river_failing_two_end.json'
with open(out_json, 'w') as f:
    json.dump(top30, f, indent=2)
print(f"Saved {out_json}")

out_csv = 'outputs/tables/top30_belt_interior_main_river_failing_two_end.csv'
with open(out_csv, 'w', newline='') as f:
    fieldnames = ['rank', 'oid', 'lon', 'lat', 'station_km', 'area_ha', 'axis_len_m', 'mean_wid_m', 'min_dist_trunk_m', 'inlet_gap_m', 'outlet_gap_m', 'sinuosity', 'aspect']
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    for i, r in enumerate(top30):
        row = {'rank': i+1}
        row.update(r)
        writer.writerow(row)
print(f"Saved {out_csv}")
