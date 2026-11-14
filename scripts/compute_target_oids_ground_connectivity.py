# -*- coding: utf-8 -*-
"""
compute_target_oids_ground_connectivity.py

Detailed Ground-Metric and Connectivity Audit for Key Validation Features:
OIDs: 1182, 1199, 1538, 2040, 2097, 2323

Computes:
1. Ground area, perimeter, and MRR dimensions in local UTM (44N / 45N)
2. Medial/principal longitudinal axis and its two terminal endpoints
3. Nearest boundary distance from the polygon to active river channel
4. Inlet and Outlet gaps measured from both longitudinal axis endpoints to active river channel
5. Voronoi skeleton length and explanation of Voronoi truncation
6. Two-end connectivity verification
"""

import os
import math
import arcpy
import numpy as np
from shapely import wkt
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, Point, MultiPoint
from shapely.ops import nearest_points, transform, unary_union, voronoi_diagram
import pyproj

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

# 1. Build active primary river mask from substantial water polygons (>= 10 ha) excluding target
print("Loading water polygons...")
all_raw_polys = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        if r[1] >= 100_000.0:  # >= 10 ha
            all_raw_polys.append((r[0], r[1], wkt.loads(r[2])))

print(f"Loaded {len(all_raw_polys)} substantial water polygons.")

# Coordinate transformers
wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

target_oids = [1182, 1199, 1538, 2040, 2097, 2323]
results = []

for toid in target_oids:
    with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT', 'Shape_Area', 'Shape_Length'], f'OBJECTID = {toid}') as cur:
        for r in cur:
            p_raw = wkt.loads(r[1])
            if isinstance(p_raw, MultiPolygon):
                p_raw = max(p_raw.geoms, key=lambda g: g.area)
                
            lon, lat = to_wgs84(p_raw.centroid.x, p_raw.centroid.y)
            trans = to_utm45 if lon >= 84.0 else to_utm44
            utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
            
            p_utm = transform(trans, p_raw)
            area_ha = p_utm.area / 10000.0
            perim_m = p_utm.length
            
            # Find substantial river channels within 15 km buffer (excluding target polygon itself)
            buf = p_raw.buffer(15000.0)
            nearby_polys = [poly for oid_n, a_n, poly in all_raw_polys if oid_n != toid and poly.intersects(buf)]
            if not nearby_polys:
                # expand buffer if needed
                buf = p_raw.buffer(30000.0)
                nearby_polys = [poly for oid_n, a_n, poly in all_raw_polys if oid_n != toid and poly.intersects(buf)]
            
            local_main = unary_union(nearby_polys)
            local_main_utm = transform(trans, local_main)

            
            # 1. Minimum distance from boundary to river
            p1, p2 = nearest_points(p_utm, local_main_utm)
            min_boundary_dist = p1.distance(p2)
            
            # 2. Minimum Rotated Rectangle (MRR) Axis
            mrr = p_utm.minimum_rotated_rectangle
            mrr_coords = list(mrr.exterior.coords)
            edges = [LineString([mrr_coords[i], mrr_coords[i+1]]) for i in range(4)]
            edges.sort(key=lambda e: e.length, reverse=True)
            e_long1, e_long2 = edges[0], edges[1]
            e_short1 = edges[2]
            
            mrr_len = e_long1.length
            mrr_wid = e_short1.length
            
            # Principal medial axis between long edges
            mid1 = Point((e_long1.coords[0][0] + e_long2.coords[1][0])/2.0, (e_long1.coords[0][1] + e_long2.coords[1][1])/2.0)
            mid2 = Point((e_long1.coords[1][0] + e_long2.coords[0][0])/2.0, (e_long1.coords[1][1] + e_long2.coords[0][1])/2.0)
            axis_line = LineString([mid1, mid2])
            
            # Project boundary points onto axis line to find extreme longitudinal ends
            ext_pts = [Point(pt) for pt in p_utm.exterior.coords]
            proj = [(axis_line.project(pt), Point(pt)) for pt in ext_pts]
            proj.sort(key=lambda x: x[0])
            end1 = proj[0][1]
            end2 = proj[-1][1]
            axis_span = end1.distance(end2)
            
            # Measure gaps from axis endpoints to primary river
            d_end1 = local_main_utm.distance(end1)
            d_end2 = local_main_utm.distance(end2)
            
            inlet_gap = min(d_end1, d_end2)
            outlet_gap = max(d_end1, d_end2)
            
            # 3. Voronoi skeleton analysis
            # Densify boundary
            n_pts = min(400, max(60, int(perim_m / 20.0)))
            sample_pts = [p_utm.exterior.interpolate(f, normalized=True) for f in np.linspace(0, 1, n_pts)]
            vor = voronoi_diagram(MultiPoint(sample_pts))
            
            # Compare contains vs intersection
            edges_contains = [line for line in vor.geoms if p_utm.contains(line)]
            len_contains = sum(l.length for l in edges_contains)
            
            edges_intersect = [p_utm.intersection(line) for line in vor.geoms if p_utm.intersects(line)]
            len_intersect = sum(l.length for l in edges_intersect if hasattr(l, 'length'))
            
            results.append({
                "oid": toid,
                "lon": lon,
                "lat": lat,
                "utm": utm_zone,
                "area_ha": area_ha,
                "perim_m": perim_m,
                "mrr_len_m": mrr_len,
                "mrr_wid_m": mrr_wid,
                "axis_span_m": axis_span,
                "min_boundary_dist_m": min_boundary_dist,
                "d_end1_m": d_end1,
                "d_end2_m": d_end2,
                "inlet_gap_m": inlet_gap,
                "outlet_gap_m": outlet_gap,
                "vor_contains_len_m": len_contains,
                "vor_intersect_len_m": len_intersect,
                "end1_coord": (end1.x, end1.y),
                "end2_coord": (end2.x, end2.y),
                "near_pt_poly": (p1.x, p1.y),
                "near_pt_river": (p2.x, p2.y)
            })

print("\n" + "=" * 120)
print(f"{'OID':<6} | {'Location':<14} | {'Area(ha)':<9} | {'Perim(m)':<9} | {'MRR Ax(m)':<10} | {'NearDist':<9} | {'InletGap':<9} | {'OutletGap':<10} | {'Vor_Cont':<9} | {'Vor_Int':<9}")
print("=" * 120)

loc_names = {
    1182: "Sirsa (Prayagraj)",
    1199: "Chunar (Mirzapur)",
    1538: "Zamania (Ghazipur)",
    2040: "Patna (Raghopur)",
    2097: "Mokama (Barh)",
    2323: "Mokama Pocket"
}

for r in results:
    loc = loc_names.get(r['oid'], 'Ganga')
    print(f"{r['oid']:<6} | {loc:<14} | {r['area_ha']:<9.1f} | {r['perim_m']:<9.1f} | {r['mrr_len_m']:<10.1f} | {r['min_boundary_dist_m']:<9.1f} | {r['inlet_gap_m']:<9.1f} | {r['outlet_gap_m']:<10.1f} | {r['vor_contains_len_m']:<9.1f} | {r['vor_intersect_len_m']:<9.1f}")
print("=" * 120)

# Save results dictionary to numpy or json for plotting
import json
with open('outputs/tables/target_oids_connectivity_audit.json', 'w') as f:
    json.dump([{k: (v if not isinstance(v, (np.floating, float)) else round(v, 2)) for k, v in r.items()} for r in results], f, indent=2)
print("Saved outputs/tables/target_oids_connectivity_audit.json")
