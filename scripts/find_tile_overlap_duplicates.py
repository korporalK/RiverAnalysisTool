# -*- coding: utf-8 -*-
"""
find_tile_overlap_duplicates.py

Finds and analyzes tile-overlap duplicates corridor-wide in Ganga_2022_Stage1_Raw_Water_Polygons.
"""

import arcpy, pyproj, json, sys
from shapely import wkt
from shapely.geometry import box, Point
from shapely.strtree import STRtree

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

print("Loading all raw water polygons...", flush=True)
raw_polys = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        geom = wkt.loads(r[2])
        raw_polys.append({
            'oid': r[0],
            'area_3857': r[1],
            'geom': geom,
            'centroid': geom.centroid
        })
print(f"Total raw water polygons: {len(raw_polys)}", flush=True)

# Build STRtree on centroids with a small buffer, or on bounding boxes
# Centroid distance between tile duplicates is typically < 100 m!
centroids = [p['centroid'] for p in raw_polys]
tree = STRtree(centroids)

duplicates = []

for i, p1 in enumerate(raw_polys):
    oid1 = p1['oid']
    c1 = p1['centroid']
    a1 = p1['area_3857']
    g1 = p1['geom']
    
    # Query centroids within 500m
    near_indices = tree.query(c1.buffer(500.0))
    for j in near_indices:
        idx2 = int(j)
        if i >= idx2:
            continue
        p2 = raw_polys[idx2]
        a2 = p2['area_3857']
        
        # Area similarity check
        min_a = min(a1, a2)
        max_a = max(a1, a2)
        if min_a / max_a < 0.60:
            continue
            
        g2 = p2['geom']
        if not g1.intersects(g2):
            continue
            
        inter_area = g1.intersection(g2).area
        ratio = inter_area / min_a
        if ratio >= 0.70:
            duplicates.append({
                'oid1': oid1,
                'oid2': p2['oid'],
                'area1_ha': round(a1 / 1e4, 2),
                'area2_ha': round(a2 / 1e4, 2),
                'inter_ha': round(inter_area / 1e4, 2),
                'overlap_ratio': round(ratio, 4),
                'area_diff_ratio': round(min_a / max_a, 4)
            })

print(f"\nTotal duplicate / tile-overlap pairs found: {len(duplicates)}", flush=True)

gt95 = [d for d in duplicates if d['overlap_ratio'] >= 0.95]
gt90 = [d for d in duplicates if 0.90 <= d['overlap_ratio'] < 0.95]
gt80 = [d for d in duplicates if 0.80 <= d['overlap_ratio'] < 0.90]
gt70 = [d for d in duplicates if 0.70 <= d['overlap_ratio'] < 0.80]

print(f"  >= 95% overlap: {len(gt95)} pairs", flush=True)
print(f"  90% - 95% overlap: {len(gt90)} pairs", flush=True)
print(f"  80% - 90% overlap: {len(gt80)} pairs", flush=True)
print(f"  70% - 80% overlap: {len(gt70)} pairs", flush=True)

# Also check how many UNIQUE features are duplicate clones to be removed
# We can keep the smaller OID (or larger area) and mark the other as duplicate
to_remove = set()
for d in duplicates:
    if d['overlap_ratio'] >= 0.80:
        # mark the second one to remove
        to_remove.add(max(d['oid1'], d['oid2']))

print(f"\nUnique features marked as tile-overlap duplicates (at >= 80% overlap): {len(to_remove)}", flush=True)
tot_dup_area_ha = sum(p['area_3857']/1e4 for p in raw_polys if p['oid'] in to_remove)
print(f"Total duplicate area: {tot_dup_area_ha:.2f} ha ({tot_dup_area_ha/100.0:.2f} km2 in 3857)", flush=True)

# Save duplicate pairs table
with open('outputs/tables/tile_overlap_duplicates.json', 'w') as f:
    json.dump(duplicates, f, indent=2)
print("Saved outputs/tables/tile_overlap_duplicates.json", flush=True)
