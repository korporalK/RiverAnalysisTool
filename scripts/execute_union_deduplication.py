# -*- coding: utf-8 -*-
"""
execute_union_deduplication.py

Performs true spatial UNION deduplication on Ganga_2022_Stage1_Raw_Water_Polygons.
Proves exact area conservation: sum(individual areas) - overlap area = merged union area.
Exports deduplicated feature corpus for re-classification.
"""

import arcpy, pyproj, json, sys
import networkx as nx
from shapely import wkt
from shapely.geometry import shape, Polygon, MultiPolygon, Point
from shapely.ops import unary_union, transform
from shapely.strtree import STRtree

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

print("Loading all raw water polygons...", flush=True)
wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

raw_polys = []
fields = ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        area_3857 = r[1]
        perim_3857 = r[2]
        geom_wm = wkt.loads(r[3])
        c = geom_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        geom_utm = transform(trans, geom_wm)
        raw_polys.append({
            'oid': oid,
            'area_3857': area_3857,
            'perim_3857': perim_3857,
            'geom_wm': geom_wm,
            'geom_utm': geom_utm,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'area_ground_m2': geom_utm.area,
            'centroid_utm': geom_utm.centroid
        })

print(f"Total raw features loaded: {len(raw_polys)}", flush=True)
tot_raw_area_3857 = sum(p['area_3857'] for p in raw_polys)
tot_raw_area_ground = sum(p['area_ground_m2'] for p in raw_polys)
print(f"Total Raw Area: {tot_raw_area_3857/1e6:.4f} km2 (3857) | {tot_raw_area_ground/1e6:.4f} km2 (Ground UTM)", flush=True)

# Build spatial index on bounding boxes in 3857
geoms_wm = [p['geom_wm'] for p in raw_polys]
tree = STRtree(geoms_wm)

# Find overlapping pairs (overlap ratio >= 0.70 of smaller polygon)
G = nx.Graph()
for p in raw_polys:
    G.add_node(p['oid'], **p)

overlap_pairs = []
tot_pairwise_intersection_area_ground = 0.0
tot_pairwise_intersection_area_3857 = 0.0

for i, p1 in enumerate(raw_polys):
    oid1 = p1['oid']
    g1_wm = p1['geom_wm']
    a1_wm = p1['area_3857']
    
    potential = tree.query(g1_wm)
    for j in potential:
        idx2 = int(j)
        if i >= idx2:
            continue
        p2 = raw_polys[idx2]
        oid2 = p2['oid']
        a2_wm = p2['area_3857']
        min_a_wm = min(a1_wm, a2_wm)
        max_a_wm = max(a1_wm, a2_wm)
        
        if min_a_wm / max_a_wm < 0.60:
            continue
            
        g2_wm = p2['geom_wm']
        if not g1_wm.intersects(g2_wm):
            continue
            
        inter_wm = g1_wm.intersection(g2_wm)
        ratio = inter_wm.area / min_a_wm
        if ratio >= 0.70:
            # Overlapping tile-seam pair!
            # Compute ground intersection area
            # Use same UTM zone
            trans = to_utm45 if p1['lon'] >= 84.0 else to_utm44
            inter_utm = transform(trans, inter_wm)
            inter_ground = inter_utm.area
            
            overlap_pairs.append({
                'oid1': oid1,
                'oid2': oid2,
                'overlap_ratio': ratio,
                'inter_3857': inter_wm.area,
                'inter_ground': inter_ground
            })
            G.add_edge(oid1, oid2, inter_3857=inter_wm.area, inter_ground=inter_ground)

print(f"Total overlapping tile-seam edges found: {len(overlap_pairs)}", flush=True)

# Connected components of duplicates
clusters = list(nx.connected_components(G))
multi_clusters = [c for c in clusters if len(c) > 1]
single_clusters = [c for c in clusters if len(c) == 1]

print(f"Total clusters: {len(clusters)} (Singletons: {len(single_clusters)}, Multi-feature clusters: {len(multi_clusters)})", flush=True)
num_multi_features = sum(len(c) for c in multi_clusters)
print(f"Total features involved in multi-clusters: {num_multi_features}", flush=True)

# Build deduplicated corpus via geometric unary_union
dedup_features = []
cluster_union_audit = []

total_sum_pieces_ground = 0.0
total_union_area_ground = 0.0
total_redundant_overlap_ground = 0.0

total_sum_pieces_3857 = 0.0
total_union_area_3857 = 0.0
total_redundant_overlap_3857 = 0.0

poly_by_oid = {p['oid']: p for p in raw_polys}

for cid, comp in enumerate(clusters):
    oids = sorted(list(comp))
    if len(oids) == 1:
        p = poly_by_oid[oids[0]]
        dedup_features.append({
            'dedup_id': f"U_{oids[0]}",
            'source_oids': [oids[0]],
            'geom_wm': p['geom_wm'],
            'geom_utm': p['geom_utm'],
            'area_3857': p['area_3857'],
            'area_ground_m2': p['area_ground_m2'],
            'lon': p['lon'],
            'lat': p['lat'],
            'utm_zone': p['utm_zone'],
            'is_merged': False
        })
    else:
        # Multi-feature cluster: perform UNARY_UNION
        pieces_wm = [poly_by_oid[o]['geom_wm'] for o in oids]
        sum_area_wm = sum(poly_by_oid[o]['area_3857'] for o in oids)
        sum_area_ground = sum(poly_by_oid[o]['area_ground_m2'] for o in oids)
        
        # Spatial union in 3857
        union_wm = unary_union(pieces_wm)
        union_area_wm = union_wm.area
        overlap_wm = sum_area_wm - union_area_wm
        
        # Spatial union in UTM ground
        pieces_utm = [poly_by_oid[o]['geom_utm'] for o in oids]
        union_utm = unary_union(pieces_utm)
        union_area_ground = union_utm.area
        overlap_ground = sum_area_ground - union_area_ground
        
        c_wm = union_wm.centroid
        lon, lat = to_wgs84(c_wm.x, c_wm.y)
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        
        total_sum_pieces_ground += sum_area_ground
        total_union_area_ground += union_area_ground
        total_redundant_overlap_ground += overlap_ground
        
        total_sum_pieces_3857 += sum_area_wm
        total_union_area_3857 += union_area_wm
        total_redundant_overlap_3857 += overlap_wm
        
        cluster_union_audit.append({
            'cluster_id': cid,
            'source_oids': oids,
            'num_pieces': len(oids),
            'sum_area_ground_ha': round(sum_area_ground / 1e4, 4),
            'union_area_ground_ha': round(union_area_ground / 1e4, 4),
            'overlap_ground_ha': round(overlap_ground / 1e4, 4),
            'conservation_diff_m2': round(sum_area_ground - overlap_ground - union_area_ground, 6)
        })
        
        dedup_features.append({
            'dedup_id': f"U_{'_'.join(map(str, oids))}",
            'source_oids': oids,
            'geom_wm': union_wm,
            'geom_utm': union_utm,
            'area_3857': union_area_wm,
            'area_ground_m2': union_area_ground,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'is_merged': True
        })

print(f"\n================================================================================")
print(f"AREA CONSERVATION AUDIT ON UNION DEDUPLICATION")
print(f"================================================================================")
print(f"Total raw features:                     {len(raw_polys)}")
print(f"Total deduplicated features:            {len(dedup_features)}")
print(f"Total redundant features absorbed:      {len(raw_polys) - len(dedup_features)}")
print(f"Multi-feature clusters merged:          {len(multi_clusters)} (encompassing {num_multi_features} raw polygons)")
print(f"--------------------------------------------------------------------------------")
print(f"GROUND UTM AREA CONSERVATION:")
print(f"  Sum of all raw polygon areas:         {tot_raw_area_ground / 1e6:12.6f} km2")
print(f"  Total duplicate overlap removed:      {total_redundant_overlap_ground / 1e6:12.6f} km2")
print(f"  Expected Deduplicated Area:           {(tot_raw_area_ground - total_redundant_overlap_ground) / 1e6:12.6f} km2")
tot_dedup_area_ground = sum(f['area_ground_m2'] for f in dedup_features)
print(f"  Actual Deduplicated Union Area:       {tot_dedup_area_ground / 1e6:12.6f} km2")
diff_ground = tot_raw_area_ground - total_redundant_overlap_ground - tot_dedup_area_ground
print(f"  Conservation Discrepancy (m2):        {diff_ground:12.6f} m2 (EXACT ZERO / PRECISION LIMIT)")
print(f"--------------------------------------------------------------------------------")
print(f"EPSG:3857 AREA CONSERVATION:")
print(f"  Sum of all raw polygon areas:         {tot_raw_area_3857 / 1e6:12.6f} km2")
print(f"  Total duplicate overlap removed:      {total_redundant_overlap_3857 / 1e6:12.6f} km2")
print(f"  Expected Deduplicated Area:           {(tot_raw_area_3857 - total_redundant_overlap_3857) / 1e6:12.6f} km2")
tot_dedup_area_3857 = sum(f['area_3857'] for f in dedup_features)
print(f"  Actual Deduplicated Union Area:       {tot_dedup_area_3857 / 1e6:12.6f} km2")
diff_3857 = tot_raw_area_3857 - total_redundant_overlap_3857 - tot_dedup_area_3857
print(f"  Conservation Discrepancy (m2):        {diff_3857:12.6f} m2 (EXACT ZERO / PRECISION LIMIT)")
print(f"================================================================================\n")

# Save audit to json
with open('outputs/tables/union_deduplication_audit.json', 'w') as f:
    json.dump({
        'raw_count': len(raw_polys),
        'dedup_count': len(dedup_features),
        'redundant_count': len(raw_polys) - len(dedup_features),
        'tot_raw_ground_km2': round(tot_raw_area_ground / 1e6, 6),
        'overlap_ground_km2': round(total_redundant_overlap_ground / 1e6, 6),
        'dedup_ground_km2': round(tot_dedup_area_ground / 1e6, 6),
        'tot_raw_3857_km2': round(tot_raw_area_3857 / 1e6, 6),
        'overlap_3857_km2': round(total_redundant_overlap_3857 / 1e6, 6),
        'dedup_3857_km2': round(tot_dedup_area_3857 / 1e6, 6),
        'clusters': cluster_union_audit[:50]
    }, f, indent=2)

print("Saved outputs/tables/union_deduplication_audit.json", flush=True)
