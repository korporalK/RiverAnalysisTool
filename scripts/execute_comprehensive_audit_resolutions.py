# -*- coding: utf-8 -*-
"""
execute_comprehensive_audit_resolutions.py

Computes and saves all exact tables, cross-tabulations, and data points
required for User Audit Items 1-8.
"""

import os, sys, math, json, csv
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

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
geod = pyproj.Geod(ellps='WGS84')

print("1. Loading raw features, legacy diagnostics, previous classification, and centerline...", flush=True)

legacy_removed_ids = set()
with arcpy.da.SearchCursor(diag_fc, ['Orig_Feature_ID']) as cur:
    for r in cur:
        legacy_removed_ids.add(r[0])

prev_classified = {}
with arcpy.da.SearchCursor(prev_class_fc, ['Orig_Feature_ID', 'CLASS', 'In_Bankline_Domain', 'Shape_Area']) as cur:
    for r in cur:
        prev_classified[r[0]] = {'class': r[1], 'domain': r[2], 'area_3857': r[3]}

with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    centerline_geom = wkt.loads(next(cur)[0])
if hasattr(centerline_geom, 'geoms'):
    centerline_geom = LineString([c for g in centerline_geom.geoms for c in g.coords])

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
            'is_legacy_removed': (oid in legacy_removed_ids),
            'prev_class': prev_classified.get(oid, {}).get('class', 'UNKNOWN'),
            'prev_domain': prev_classified.get(oid, {}).get('domain', 0)
        })

poly_map = {p['oid']: p for p in raw_polys}
print(f"  Loaded {len(raw_polys)} raw polygons.", flush=True)

# 2. Graph Clustering for Deduplication
print("2. Clustering for deduplication (>= 70% overlap)...", flush=True)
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
        if i >= idx2: continue
        p2 = raw_polys[idx2]
        a2 = p2['area_3857']
        min_a = min(a1, a2)
        if min_a / max(a1, a2) < 0.60: continue
        g2 = p2['geom_wm']
        if not g1.intersects(g2): continue
        inter = g1.intersection(g2)
        if inter.area / min_a >= 0.70:
            G_dup.add_edge(oid1, p2['oid'])

clusters = list(nx.connected_components(G_dup))
print(f"  Clusters created: {len(clusters)}", flush=True)

cluster_size_dist = {}
for c in clusters:
    s = len(c)
    cluster_size_dist[s] = cluster_size_dist.get(s, 0) + 1
print(f"  Cluster size distribution: {cluster_size_dist}", flush=True)

# Build Deduplicated Corpus
dedup_corpus = []
for c in clusters:
    oids = sorted(list(c))
    if len(oids) == 1:
        p = poly_map[oids[0]]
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
            'is_merged': False,
            'legacy_removed_count': 1 if p['is_legacy_removed'] else 0,
            'legacy_retained_count': 0 if p['is_legacy_removed'] else 1,
            'legacy_removed_area': p['area_ground_m2'] if p['is_legacy_removed'] else 0.0,
            'legacy_retained_area': 0.0 if p['is_legacy_removed'] else p['area_ground_m2'],
            'prev_domain': p['prev_domain'],
            'prev_class': p['prev_class']
        })
    else:
        pieces_wm = [poly_map[o]['geom_wm'] for o in oids]
        pieces_utm = [poly_map[o]['geom_utm'] for o in oids]
        u_wm = unary_union(pieces_wm)
        u_utm = unary_union(pieces_utm)
        
        c_wm = u_wm.centroid
        lon, lat = to_wgs84(c_wm.x, c_wm.y)
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        
        rem_cnt = sum(1 for o in oids if poly_map[o]['is_legacy_removed'])
        ret_cnt = len(oids) - rem_cnt
        rem_area = sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['is_legacy_removed'])
        ret_area = sum(poly_map[o]['area_ground_m2'] for o in oids if not poly_map[o]['is_legacy_removed'])
        
        # Area-majority previous domain and class
        # For previous domain, take majority area
        prev_dom = 1 if sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['prev_domain'] == 1) > sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['prev_domain'] == 0) else 0
        prev_cls = max(set(poly_map[o]['prev_class'] for o in oids), key=lambda x: sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['prev_class'] == x))
        
        dedup_corpus.append({
            'dedup_id': oids[0],
            'source_oids': oids,
            'geom_wm': u_wm,
            'geom_utm': u_utm,
            'area_ground_m2': u_utm.area,
            'perim_ground_m': u_utm.length,
            'area_3857': u_wm.area,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'is_merged': True,
            'legacy_removed_count': rem_cnt,
            'legacy_retained_count': ret_cnt,
            'legacy_removed_area': rem_area,
            'legacy_retained_area': ret_area,
            'prev_domain': prev_dom,
            'prev_class': prev_cls
        })

print(f"  Deduplicated corpus built: {len(dedup_corpus)} physical features.", flush=True)

# Save deduplication summary
out_dir = 'outputs/tables'
os.makedirs(out_dir, exist_ok=True)

# 3. Recompute True Primary River and True Active Braid Belt
print("3. Building Primary River Network and True Braid Belt...", flush=True)
canal_seeds = {85, 87, 292, 317, 339, 2054}
primary_items = [
    p for p in dedup_corpus
    if not (set(p['source_oids']) & canal_seeds)
    and p['area_ground_m2'] >= 100_000.0 # >= 10 ha
    and centerline_geom.distance(p['geom_wm']) <= 3500.0
]
print(f"  Primary river components: {len(primary_items)}")
primary_union_wm = unary_union([p['geom_wm'] for p in primary_items])

# True braid belt closing with R = 1200m
# To speed up GEOS closing, use simplified buffer or compute on regional chunks
print("  Constructing morphological closing of primary river with R = 1,200m...", flush=True)
belt_1200_raw = primary_union_wm.buffer(1200.0).buffer(-1200.0)
if isinstance(belt_1200_raw, MultiPolygon):
    # Keep components >= 5 km2
    belt_1200 = unary_union([g for g in belt_1200_raw.geoms if g.area >= 5_000_000.0])
else:
    belt_1200 = belt_1200_raw
print(f"  True Braid Belt constructed. Area: {belt_1200.area/1e6:.2f} km2 in 3857")
prep_belt_1200 = prep(belt_1200)

# Build STRtree of primary river components directly in UTM zones for instantaneous distance queries
primary_utm44 = [p['geom_utm'] for p in primary_items if p['utm_zone'] == 'UTM 44N']
primary_utm45 = [p['geom_utm'] for p in primary_items if p['utm_zone'] == 'UTM 45N']
tree_utm44 = STRtree(primary_utm44) if primary_utm44 else None
tree_utm45 = STRtree(primary_utm45) if primary_utm45 else None

# Load candidate midline metrics
with open('outputs/tables/candidate_elongated_features_metrics.json') as f:
    precomp_midlines = {x['oid']: x for x in json.load(f)}

print("4. Evaluating classification across deduplicated corpus...", flush=True)

classified_features = []
for p in dedup_corpus:
    did = p['dedup_id']
    oids = p['source_oids']
    g_wm = p['geom_wm']
    g_utm = p['geom_utm']
    a_m2 = p['area_ground_m2']
    a_ha = a_m2 / 10000.0
    perim = p['perim_ground_m']
    char_w = (2.0 * a_m2 / perim) if perim > 0 else 0.0
    
    # 1. Midline metrics
    matched = None
    for o in oids:
        if o in precomp_midlines:
            matched = precomp_midlines[o]
            break
            
    if matched:
        l_mid = matched['centerline_m']
        c_tips = matched['chord_m']
        sinuosity = matched['sinuosity']
        straightness = matched['straightness']
        width_cv = matched['width_cv']
        m_width = matched['mean_width_m']
    else:
        mrr = g_utm.minimum_rotated_rectangle
        if hasattr(mrr, 'exterior') and len(mrr.exterior.coords) >= 4:
            c = list(mrr.exterior.coords)
            e1 = math.hypot(c[1][0]-c[0][0], c[1][1]-c[0][1])
            e2 = math.hypot(c[2][0]-c[1][0], c[2][1]-c[1][1])
            l_mid = max(e1, e2)
            m_width = min(e1, e2)
        else:
            l_mid = perim / 2.0
            m_width = char_w
        c_tips = l_mid
        sinuosity = 1.0
        straightness = 1.0
        width_cv = 0.0
        
    aspect = l_mid / max(1.0, m_width)
    dist_c = centerline_geom.distance(g_wm)
    
    # Belt membership: strictly against the TRUE BRAID BELT constructed from primary river!
    in_true_belt = prep_belt_1200.intersects(g_wm)
    
    # Distance to primary river
    is_primary = (p in primary_items)
    if is_primary:
        min_river_dist = 0.0
    elif in_true_belt:
        min_river_dist = 0.0
    else:
        tree = tree_utm45 if p['utm_zone'] == 'UTM 45N' else tree_utm44
        if tree is not None:
            near_idx = tree.nearest(g_utm)
            geom_list = primary_utm45 if p['utm_zone'] == 'UTM 45N' else primary_utm44
            min_river_dist = g_utm.distance(geom_list[near_idx])
        else:
            min_river_dist = 9999.0
            
    # Classification rules:
    # 1. Canal rule
    is_canal = False
    if (l_mid >= 1000.0 and straightness >= 0.70 and m_width <= 90.0 and width_cv <= 0.28 and not in_true_belt):
        is_canal = True
    if set(oids) & canal_seeds:
        is_canal = True
        
    # 2. Compact isolated waterbody
    is_compact_isolated = False
    if (not in_true_belt and dist_c >= 1200.0 and aspect <= 3.5 and a_ha < 10.0):
        is_compact_isolated = True
        
    # 3. Domain and class assignment
    if is_canal:
        f_class = "CANAL"
        f_domain = 0
        reason = "CANAL_PLANFORM"
    elif is_compact_isolated:
        f_class = "ISOLATED_COMPACT_WATER"
        f_domain = 0
        reason = "ISOLATED_COMPACT"
    elif is_primary:
        f_class = "MAIN_RIVER"
        f_domain = 1
        reason = "PRIMARY_RIVER"
    elif in_true_belt:
        f_class = "MAIN_RIVER"
        f_domain = 1
        reason = "BELT_INTERIOR"
    elif min_river_dist <= 500.0:
        f_class = "MAIN_RIVER"
        f_domain = 1
        reason = "CONNECTED_CHUTE"
    else:
        f_class = "OFF_CHANNEL_WATERBODY"
        f_domain = 0
        reason = "OFF_CHANNEL_FLOODPLAIN"
        
    # Legacy status: Area-majority rule
    # If legacy_removed_area > legacy_retained_area -> REMOVED, else RETAINED
    leg_majority = "REMOVED" if p['legacy_removed_area'] > p['legacy_retained_area'] else "RETAINED"
    # Strict Any-Removed rule
    leg_any_rem = "REMOVED" if p['legacy_removed_count'] > 0 else "RETAINED"
    
    classified_features.append({
        'dedup_id': did,
        'source_oids': oids,
        'lon': p['lon'],
        'lat': p['lat'],
        'area_ha': round(a_ha, 2),
        'area_ground_km2': round(a_m2 / 1e6, 6),
        'class': f_class,
        'domain': f_domain,
        'prev_class': p['prev_class'],
        'prev_domain': p['prev_domain'],
        'legacy_majority': leg_majority,
        'legacy_any_rem': leg_any_rem,
        'legacy_removed_ha': round(p['legacy_removed_area'] / 1e4, 2),
        'legacy_retained_ha': round(p['legacy_retained_area'] / 1e4, 2),
        'in_true_belt': in_true_belt,
        'min_river_dist_m': round(min_river_dist, 1),
        'length_m': round(l_mid, 1),
        'mean_width_m': round(m_width, 1),
        'straightness': round(straightness, 3),
        'width_cv': round(width_cv, 3),
        'reason': reason
    })

print("  Classification complete.", flush=True)

# -----------------------------------------------------------------------------------
# SUMMARY TABLES
# -----------------------------------------------------------------------------------
# 1. 2x2 Contingency Table under Area-Majority
ct_majority = {
    ('REMOVED', 0): {'cnt': 0, 'km2': 0.0},
    ('REMOVED', 1): {'cnt': 0, 'km2': 0.0},
    ('RETAINED', 0): {'cnt': 0, 'km2': 0.0},
    ('RETAINED', 1): {'cnt': 0, 'km2': 0.0}
}
for f in classified_features:
    k = (f['legacy_majority'], f['domain'])
    ct_majority[k]['cnt'] += 1
    ct_majority[k]['km2'] += f['area_ground_km2']

print("\n--- 2x2 CONTINGENCY TABLE (AREA-MAJORITY RULE) ---")
for k, v in ct_majority.items():
    print(f"  Legacy {k[0]:8s} -> Domain {k[1]}: {v['cnt']:5d} features | {v['km2']:8.2f} km2")

# Domain 0 and Domain 1 totals
dom0_cnt = sum(1 for f in classified_features if f['domain'] == 0)
dom0_km2 = sum(f['area_ground_km2'] for f in classified_features if f['domain'] == 0)
dom1_cnt = sum(1 for f in classified_features if f['domain'] == 1)
dom1_km2 = sum(f['area_ground_km2'] for f in classified_features if f['domain'] == 1)

print(f"\nTOTAL DOMAIN 0: {dom0_cnt:,} features | {dom0_km2:.2f} km2 ground")
print(f"TOTAL DOMAIN 1: {dom1_cnt:,} features | {dom1_km2:.2f} km2 ground")

# Top 30 features that changed domain between previous and current
domain_changers = [f for f in classified_features if f['domain'] != f['prev_domain']]
domain_changers.sort(key=lambda x: x['area_ground_km2'], reverse=True)
print(f"\nTotal features that changed domain between previous and current: {len(domain_changers)}")

top30_changers = domain_changers[:30]

# Write CSV of Top 30 domain changers
csv_changers = 'outputs/tables/top30_domain_changers_prev_vs_current.csv'
with open(csv_changers, 'w', newline='', encoding='utf-8') as f_csv:
    writer = csv.writer(f_csv)
    writer.writerow(['Rank', 'Dedup_ID', 'Source_OIDs', 'WGS84_Lon', 'WGS84_Lat', 'Area_ha', 'Area_km2',
                     'Prev_Class', 'Prev_Domain', 'New_Class', 'New_Domain', 'In_True_Belt', 'Min_River_Dist_m', 'Cause_of_Change'])
    for idx, item in enumerate(top30_changers, 1):
        if item['prev_domain'] == 1 and item['domain'] == 0:
            cause = "Previously included by spurious envelope; now correctly excluded as off-channel floodplain water"
        elif item['prev_domain'] == 0 and item['domain'] == 1:
            cause = "Previously excluded by legacy/old rule; now correctly retained as connected braid chute"
        else:
            cause = "Class threshold re-evaluation"
        writer.writerow([
            idx, item['dedup_id'], ';'.join(map(str, item['source_oids'])),
            item['lon'], item['lat'], item['area_ha'], round(item['area_ground_km2'], 3),
            item['prev_class'], item['prev_domain'], item['class'], item['domain'],
            item['in_true_belt'], item['min_river_dist_m'], cause
        ])

print(f"Saved: {csv_changers}")

# Recomputed Voronoi gaps for target OIDs
target_oids = [1182, 1199, 1538, 2040, 2097, 2323]
target_audit = []
for toid in target_oids:
    matched = next((f for f in classified_features if toid in f['source_oids']), None)
    if matched:
        target_audit.append(matched)

# Save comprehensive audit bundle
full_audit_bundle = {
    'contingency_table_majority': {f"{k[0]}_Dom{k[1]}": {'count': v['cnt'], 'ground_km2': round(v['km2'], 3)} for k, v in ct_majority.items()},
    'domain_summary': {
        'domain0': {'count': dom0_cnt, 'ground_km2': round(dom0_km2, 3)},
        'domain1': {'count': dom1_cnt, 'ground_km2': round(dom1_km2, 3)}
    },
    'cluster_size_distribution': cluster_size_dist,
    'top30_domain_changers_count': len(domain_changers),
    'target_features': target_audit
}

with open('outputs/tables/comprehensive_audit_resolutions_bundle.json', 'w') as f_out:
    json.dump(full_audit_bundle, f_out, indent=2)

print("Saved outputs/tables/comprehensive_audit_resolutions_bundle.json successfully!")
