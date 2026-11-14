# -*- coding: utf-8 -*-
"""
diagnose_defects_reaches_A_and_B.py

Diagnoses the two defects specified by the user:
1. Reach B: Narrow-neck loop / U-turn near middle of reach enclosing dry area.
2. Reach A: Long peg (spike) following a thin side channel / tributary away from mainstem.
Identifies:
- Coordinates and geographic location
- Which water polygons the bankline follows there
- Class and domain of those polygons
- Why they were admitted (thalweg continuity, gap chain, or morphological expansion)
- Which tracing step creates the loop/peg
"""

import arcpy, pyproj, numpy as np, math
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import transform
import pandas as pd

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")

to_wgs = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform
to_utm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if isinstance(geom, MultiLineString):
        return max(geom.geoms, key=lambda g: g.length)
    return geom

print("=" * 80)
print("DIAGNOSING DEFECT 1: REACH B (KACHHLA BRIDGE - FATEHGARH) NARROW-NECK LOOP")
print("=" * 80)

with arcpy.da.SearchCursor(f'{gdb}/Test_ReachB_Banklines_New_L', ['SHAPE@WKT']) as cur:
    lb_B = get_single_line(transform(to_utm, wkt.loads(next(cur)[0])))

coords_B = list(lb_B.coords)
print(f"Reach B New Left Bank has {len(coords_B)} vertices, length = {lb_B.length/1000.0:.2f} km")

# Find narrow-neck loop in Reach B
neck_candidates_B = []
for i in range(0, len(coords_B) - 10):
    p_i = Point(coords_B[i])
    for j in range(i + 15, len(coords_B)):
        p_j = Point(coords_B[j])
        d_euc = p_i.distance(p_j)
        d_line = LineString(coords_B[i:j+1]).length
        if d_euc < 700.0 and d_line > 3000.0:
            lon_i, lat_i = to_wgs(p_i.x, p_i.y)
            lon_j, lat_j = to_wgs(p_j.x, p_j.y)
            neck_candidates_B.append({
                'i': i, 'j': j, 'd_euc': d_euc, 'd_line': d_line,
                'ratio': d_line / d_euc,
                'p_i': (lon_i, lat_i), 'p_j': (lon_j, lat_j),
                'geom': LineString(coords_B[i:j+1])
            })

# Sort by loop length
neck_candidates_B.sort(key=lambda x: x['d_line'], reverse=True)
if neck_candidates_B:
    best_B = neck_candidates_B[0]
    print(f"Found Primary Loop in Reach B:")
    print(f"  Neck width: {best_B['d_euc']:.1f} m")
    print(f"  Loop perimeter: {best_B['d_line']/1000.0:.2f} km (Ratio: {best_B['ratio']:.1f})")
    print(f"  Neck start: ({best_B['p_i'][0]:.4f}°E, {best_B['p_i'][1]:.4f}°N)")
    print(f"  Neck end:   ({best_B['p_j'][0]:.4f}°E, {best_B['p_j'][1]:.4f}°N)")
    
    # Check intersecting water polygons in Test_ReachB_Water_Classified
    loop_poly = Polygon(best_B['geom'].coords)
    print(f"  Loop enclosed dry/water area: {loop_poly.area/1e6:.2f} km2")
    
    # Query water polygons inside this loop
    water_fc_B = f"{gdb}/Test_ReachB_Water_Classified"
    intersecting_polys_B = []
    with arcpy.da.SearchCursor(water_fc_B, ['Source_OID', 'Domain', 'Class', 'Subtype', 'Area_ha', 'SHAPE@WKT']) as cur:
        for r in cur:
            g_utm = transform(to_utm, wkt.loads(r[5]))
            if g_utm.intersects(loop_poly) or g_utm.distance(best_B['geom']) < 50.0:
                c = g_utm.centroid
                lon_c, lat_c = to_wgs(c.x, c.y)
                intersecting_polys_B.append({
                    'oid': r[0], 'domain': r[1], 'class': r[2], 'subtype': r[3],
                    'area_ha': r[4], 'lon': round(lon_c, 4), 'lat': round(lat_c, 4)
                })
    print(f"  Polygons associated with this loop: {len(intersecting_polys_B)}")
    for p in intersecting_polys_B[:8]:
        print(f"    OID {p['oid']}: Domain {p['domain']}, {p['class']}/{p['subtype']}, Area {p['area_ha']} ha at ({p['lon']}°E, {p['lat']}°N)")


print("\n" + "=" * 80)
print("DIAGNOSING DEFECT 2: REACH A (ZAMANIA / GHAZIPUR) PEG / TRIBUTARY SPIKE")
print("=" * 80)

with arcpy.da.SearchCursor(f'{gdb}/Test_ReachA_Banklines_New_L', ['SHAPE@WKT']) as cur:
    lb_A = get_single_line(transform(to_utm, wkt.loads(next(cur)[0])))

coords_A = list(lb_A.coords)
print(f"Reach A New Left Bank has {len(coords_A)} vertices, length = {lb_A.length/1000.0:.2f} km")

peg_candidates_A = []
for i in range(0, len(coords_A) - 5):
    p_i = Point(coords_A[i])
    for j in range(i + 8, min(len(coords_A), i + 80)):
        p_j = Point(coords_A[j])
        d_euc = p_i.distance(p_j)
        d_line = LineString(coords_A[i:j+1]).length
        if d_euc < 400.0 and d_line > 1000.0:
            lon_i, lat_i = to_wgs(p_i.x, p_i.y)
            lon_j, lat_j = to_wgs(p_j.x, p_j.y)
            peg_candidates_A.append({
                'i': i, 'j': j, 'd_euc': d_euc, 'd_line': d_line,
                'ratio': d_line / d_euc,
                'p_i': (lon_i, lat_i), 'p_j': (lon_j, lat_j),
                'geom': LineString(coords_A[i:j+1])
            })

peg_candidates_A.sort(key=lambda x: x['ratio'], reverse=True)
if peg_candidates_A:
    best_A = peg_candidates_A[0]
    print(f"Found Primary Peg in Reach A:")
    print(f"  Neck width: {best_A['d_euc']:.1f} m")
    print(f"  Peg line length (out and back): {best_A['d_line']/1000.0:.2f} km (Ratio: {best_A['ratio']:.1f})")
    print(f"  Peg base start: ({best_A['p_i'][0]:.4f}°E, {best_A['p_i'][1]:.4f}°N)")
    print(f"  Peg base end:   ({best_A['p_j'][0]:.4f}°E, {best_A['p_j'][1]:.4f}°N)")
    
    # Query water polygons along this peg
    water_fc_A = f"{gdb}/Test_ReachA_Water_Classified"
    intersecting_polys_A = []
    with arcpy.da.SearchCursor(water_fc_A, ['Source_OID', 'Domain', 'Class', 'Subtype', 'Area_ha', 'SHAPE@WKT']) as cur:
        for r in cur:
            g_utm = transform(to_utm, wkt.loads(r[5]))
            if g_utm.distance(best_A['geom']) < 50.0:
                c = g_utm.centroid
                lon_c, lat_c = to_wgs(c.x, c.y)
                intersecting_polys_A.append({
                    'oid': r[0], 'domain': r[1], 'class': r[2], 'subtype': r[3],
                    'area_ha': r[4], 'lon': round(lon_c, 4), 'lat': round(lat_c, 4)
                })
    print(f"  Polygons associated with this peg: {len(intersecting_polys_A)}")
    for p in intersecting_polys_A[:8]:
        print(f"    OID {p['oid']}: Domain {p['domain']}, {p['class']}/{p['subtype']}, Area {p['area_ha']} ha at ({p['lon']}°E, {p['lat']}°N)")
