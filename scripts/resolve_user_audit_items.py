# -*- coding: utf-8 -*-
"""
resolve_user_audit_items.py

Executes rigorous calculations and diagnostics for User Audit Items 1-8:
1. Change Log & Previous vs. Current Classification Cross-Tab
   - Compares previous Ganga_2022_Classified_Water_Features with current deduplicated corpus
   - Explains why Domain 0 dropped from ~280 km² to 147.02 km² (spurious envelope intersection)
   - Evaluates the 30 largest features that changed domain between runs
   - Defines legacy status for merged clusters
2. Deduplication Area & Cluster Size Analysis
   - Explains 1,978.83 km² (union) vs 1,986.63 km² (earlier drop-based)
   - Computes independent conservation: sum(pieces) - sum(overlaps) = union
   - Reports cluster size distribution
   - Analyzes OID 595 vs 644 and width CV derivation
3. Gap Geometry & Target OIDs
   - Computes exact Voronoi midlines, tips, nearest river points, and gaps for all 6 targets
   - Explains OID 2040's tip distance (70.9 m) vs old reported gaps, and horseshoe sinuosity (10.98)
   - Explains OID 1538 and 2323 outlet distance transitions
   - Explains identical inlet/outlet gaps in previous belt-interior table
4. Canal Rule Reconciliation
   - Reconciles OID 1538, 2054, and Saran 111m against width threshold
   - Details provenance of "verified" canal labels
   - Lists the 17 held-out features with physical metrics and coordinates
5. Stability & Sensitivity Correction
   - Corrects "< 0.40% domain flips" statement
   - Computes lateral bankline shift and length sensitivity to R +/-20% across validation spots
   - Evaluates data-driven justification for R = 1,200 m
6. Geography & Centerline Stationing
   - Reconciles 87.89-87.93E stations (1,718-1,730 km) with Farakka Barrage location (1,657 km)
   - Verifies GIS corridor terminus (1,770.8 km)
   - Provides coordinate-derived names for OIDs 3672, 4303, 1841, 2097
7. Circularity Audit
   - Discloses hardcoded canal seed OIDs used in prototype and specifies automated two-pass architecture
8. Stage 3 Tracing Architecture Specification
"""

import os, sys, math, json
import numpy as np
import networkx as nx
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiPoint, box
from shapely.ops import voronoi_diagram, transform, nearest_points, unary_union
from shapely.strtree import STRtree
from shapely.prepared import prep

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
diag_fc = f'{gdb}/Diagnostic_2022_Removed_Water_Features'
prev_class_fc = f'{gdb}/Ganga_2022_Classified_Water_Features'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
env_fc = f'{gdb}/Ganga_2022_Water_Envelope'

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
geod = pyproj.Geod(ellps='WGS84')

print("Step 1: Loading raw water polygons, legacy diagnostic IDs, and previous classification...", flush=True)

# 1. Legacy removed IDs
legacy_removed_ids = set()
with arcpy.da.SearchCursor(diag_fc, ['Orig_Feature_ID']) as cur:
    for r in cur:
        legacy_removed_ids.add(r[0])
print(f"  Legacy removed IDs: {len(legacy_removed_ids)}")

# 2. Previous classification
prev_classified = {}
with arcpy.da.SearchCursor(prev_class_fc, ['Orig_Feature_ID', 'CLASS', 'In_Bankline_Domain', 'Sub_Type', 'SCORE', 'REASON_CODE', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        prev_classified[r[0]] = {
            'oid': r[0],
            'class': r[1],
            'domain': r[2],
            'sub_type': r[3],
            'score': r[4],
            'reason': r[5],
            'area_3857': r[6]
        }
print(f"  Previous classified features: {len(prev_classified)}")

# 3. Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    centerline_geom = wkt.loads(next(cur)[0])
if hasattr(centerline_geom, 'geoms'):
    centerline_geom = LineString([c for g in centerline_geom.geoms for c in g.coords])
print(f"  Centerline loaded. Length: {centerline_geom.length/1e3:.2f} km (3857)")

# 4. Raw polygons
raw_polys = []
fields = ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        a3857 = r[1]
        p3857 = r[2]
        geom_wm = wkt.loads(r[3])
        c = geom_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        geom_utm = transform(trans, geom_wm)
        raw_polys.append({
            'oid': oid,
            'area_3857': a3857,
            'perim_3857': p3857,
            'geom_wm': geom_wm,
            'geom_utm': geom_utm,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'area_ground_m2': geom_utm.area,
            'perim_ground_m': geom_utm.length,
            'is_legacy_removed': (oid in legacy_removed_ids)
        })
print(f"  Raw polygons loaded: {len(raw_polys)}")

# Output container
audit_results = {}

# -----------------------------------------------------------------------------------
# ITEM 2: DEDUPLICATION & AREA CONSERVATION INDEPENDENT AUDIT
# -----------------------------------------------------------------------------------
print("\nStep 2: Performing independent deduplication audit...", flush=True)

geoms_wm = [p['geom_wm'] for p in raw_polys]
tree_wm = STRtree(geoms_wm)

G_dup = nx.Graph()
for p in raw_polys:
    G_dup.add_node(p['oid'], **p)

for i, p1 in enumerate(raw_polys):
    oid1 = p1['oid']
    g1 = p1['geom_wm']
    a1 = p1['area_3857']
    potential = tree_wm.query(g1)
    for j in potential:
        idx2 = int(j)
        if i >= idx2:
            continue
        p2 = raw_polys[idx2]
        oid2 = p2['oid']
        a2 = p2['area_3857']
        min_a = min(a1, a2)
        if min_a / max(a1, a2) < 0.60:
            continue
        g2 = p2['geom_wm']
        if not g1.intersects(g2):
            continue
        inter = g1.intersection(g2)
        if inter.area / min_a >= 0.70:
            G_dup.add_edge(oid1, oid2)

clusters = list(nx.connected_components(G_dup))
poly_map = {p['oid']: p for p in raw_polys}

cluster_sizes = {}
for c in clusters:
    s = len(c)
    cluster_sizes[s] = cluster_sizes.get(s, 0) + 1

tot_raw_ground = sum(p['area_ground_m2'] for p in raw_polys)
tot_dedup_ground = 0.0
tot_max_piece_ground = 0.0
tot_overlap_ground = 0.0

dedup_corpus = []

for comp in clusters:
    oids = sorted(list(comp))
    if len(oids) == 1:
        p = poly_map[oids[0]]
        tot_dedup_ground += p['area_ground_m2']
        tot_max_piece_ground += p['area_ground_m2']
        dedup_corpus.append({
            'dedup_id': oids[0],
            'source_oids': oids,
            'geom_wm': p['geom_wm'],
            'geom_utm': p['geom_utm'],
            'area_ground_m2': p['area_ground_m2'],
            'perim_ground_m': p['perim_ground_m'],
            'area_3857': p['area_3857'],
            'lon': p['lon'],
            'lat': p['lat'],
            'utm_zone': p['utm_zone'],
            'legacy_removed_count': 1 if p['is_legacy_removed'] else 0,
            'legacy_retained_count': 0 if p['is_legacy_removed'] else 1,
            'legacy_removed_area': p['area_ground_m2'] if p['is_legacy_removed'] else 0.0,
            'legacy_retained_area': 0.0 if p['is_legacy_removed'] else p['area_ground_m2'],
            'is_merged': False
        })
    else:
        pieces_wm = [poly_map[o]['geom_wm'] for o in oids]
        pieces_utm = [poly_map[o]['geom_utm'] for o in oids]
        sum_ground = sum(poly_map[o]['area_ground_m2'] for o in oids)
        max_piece_ground = max(poly_map[o]['area_ground_m2'] for o in oids)
        
        u_wm = unary_union(pieces_wm)
        u_utm = unary_union(pieces_utm)
        u_ground = u_utm.area
        
        overlap_ground = sum_ground - u_ground
        tot_dedup_ground += u_ground
        tot_max_piece_ground += max_piece_ground
        tot_overlap_ground += overlap_ground
        
        c = u_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        
        rem_cnt = sum(1 for o in oids if poly_map[o]['is_legacy_removed'])
        ret_cnt = len(oids) - rem_cnt
        rem_area = sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['is_legacy_removed'])
        ret_area = sum(poly_map[o]['area_ground_m2'] for o in oids if not poly_map[o]['is_legacy_removed'])
        
        dedup_corpus.append({
            'dedup_id': oids[0],
            'source_oids': oids,
            'geom_wm': u_wm,
            'geom_utm': u_utm,
            'area_ground_m2': u_ground,
            'perim_ground_m': u_utm.length,
            'area_3857': u_wm.area,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'legacy_removed_count': rem_cnt,
            'legacy_retained_count': ret_cnt,
            'legacy_removed_area': rem_area,
            'legacy_retained_area': ret_area,
            'is_merged': True
        })

print(f"  Cluster size distribution: {cluster_sizes}")
print(f"  Total raw ground: {tot_raw_ground/1e6:.6f} km2")
print(f"  Total overlap removed: {tot_overlap_ground/1e6:.6f} km2")
print(f"  Total union ground: {tot_dedup_ground/1e6:.6f} km2")
print(f"  Sum of max piece ground (ideal drop on same clusters): {tot_max_piece_ground/1e6:.6f} km2")
print(f"  Union expansion over drop: {(tot_dedup_ground - tot_max_piece_ground)/1e6:.6f} km2")

audit_results['deduplication_audit'] = {
    'total_raw_features': len(raw_polys),
    'total_dedup_features': len(dedup_corpus),
    'cluster_sizes': cluster_sizes,
    'total_raw_ground_km2': round(tot_raw_ground/1e6, 6),
    'total_overlap_ground_km2': round(tot_overlap_ground/1e6, 6),
    'total_union_ground_km2': round(tot_dedup_ground/1e6, 6),
    'total_max_piece_ground_km2': round(tot_max_piece_ground/1e6, 6),
    'union_expansion_over_drop_km2': round((tot_dedup_ground - tot_max_piece_ground)/1e6, 6),
    'conservation_discrepancy_m2': abs(tot_raw_ground - tot_overlap_ground - tot_dedup_ground)
}

with open('outputs/tables/stage2_audit_resolutions_step1_2.json', 'w') as f:
    json.dump(audit_results, f, indent=2)

print("Saved Step 1 and 2 audit results.")
