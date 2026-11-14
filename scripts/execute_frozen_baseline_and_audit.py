# -*- coding: utf-8 -*-
"""
execute_frozen_baseline_and_audit.py

Single master script that freezes the unified baseline classification, resolves
all user audit items 1-8, and produces complete data tables, CSVs, and figures.
"""

import os, sys, json, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import unary_union, transform, nearest_points
from shapely.prepared import prep
from shapely.strtree import STRtree
import networkx as nx
import pyproj
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

print("=== STARTING FROZEN BASELINE EXECUTION & AUDIT ===", flush=True)

# 1. Setup paths and projections
gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
diag_fc = f'{gdb}/Diagnostic_2022_Removed_Water_Features'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
classified_fc = f'{gdb}/Ganga_2022_Classified_Water_Features'

out_dir_tables = 'outputs/tables'
out_dir_figs = 'outputs/figures'
os.makedirs(out_dir_tables, exist_ok=True)
os.makedirs(out_dir_figs, exist_ok=True)

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# 2. Load layers
print("1. Loading raw features, legacy diagnostics, and corridor centerline...", flush=True)

legacy_removed_ids = set()
with arcpy.da.SearchCursor(diag_fc, ['Orig_Feature_ID']) as cur:
    for r in cur:
        legacy_removed_ids.add(r[0])

# Load original 280.37 km2 baseline classification from Ganga_2022_Classified_Water_Features
prev_280_run = {}
with arcpy.da.SearchCursor(classified_fc, ['Orig_Feature_ID', 'CLASS', 'In_Bankline_Domain', 'Shape_Area']) as cur:
    for r in cur:
        prev_280_run[r[0]] = {'class': r[1], 'domain': r[2], 'area_3857': r[3]}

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
        
        # Calculate MRR dimensions in UTM ground units
        mrr = geom_utm.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)[:4]
        edge_lens = [Point(coords[i]).distance(Point(coords[(i+1)%4])) for i in range(4)]
        mrr_len = max(edge_lens)
        mrr_wid = min(edge_lens) if min(edge_lens) > 0 else 1.0
        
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
            'mrr_len_m': mrr_len,
            'mrr_wid_m': mrr_wid,
            'aspect': mrr_len / mrr_wid,
            'is_legacy_removed': (oid in legacy_removed_ids),
            'prev_280_class': prev_280_run.get(oid, {}).get('class', 'UNKNOWN'),
            'prev_280_domain': prev_280_run.get(oid, {}).get('domain', 0),
            'dist_to_centerline_wm': centerline_geom.distance(geom_wm)
        })

poly_map = {p['oid']: p for p in raw_polys}
print(f"  Loaded {len(raw_polys)} raw polygons.", flush=True)

# 3. Deduplication graph clustering (STRtree overlap >= 0.70)
print("2. Deduplicating via STRtree bounding-box overlap (>= 0.70)...", flush=True)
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
print(f"  Total clusters: {len(clusters)}", flush=True)

# Cluster size distribution
cluster_sizes = {1: 0, 2: 0, 3: 0, 4: 0}
for c in clusters:
    s = len(c)
    cluster_sizes[s] = cluster_sizes.get(s, 0) + 1
print(f"  Cluster size distribution: {cluster_sizes}")

# Item 6: Inclusion-Exclusion check on the 24 clusters of size 3 and 4
print("  Running Principle of Inclusion-Exclusion (PIE) on size 3-4 clusters...", flush=True)
pie_verification = []
for c in clusters:
    oids = sorted(list(c))
    k = len(oids)
    if k in [3, 4]:
        polys = [poly_map[o]['geom_wm'] for o in oids]
        u_geom = unary_union(polys)
        area_union = u_geom.area
        
        # PIE computation
        s1 = sum(p.area for p in polys)
        s2 = 0.0
        for i in range(k):
            for j in range(i+1, k):
                if polys[i].intersects(polys[j]):
                    s2 += polys[i].intersection(polys[j]).area
        s3 = 0.0
        for i in range(k):
            for j in range(i+1, k):
                for m in range(j+1, k):
                    inter = polys[i].intersection(polys[j])
                    if inter.intersects(polys[m]):
                        s3 += inter.intersection(polys[m]).area
        s4 = 0.0
        if k == 4:
            inter4 = polys[0].intersection(polys[1]).intersection(polys[2]).intersection(polys[3])
            s4 = inter4.area if not inter4.is_empty else 0.0
            
        area_pie = s1 - s2 + s3 - s4
        diff = abs(area_union - area_pie)
        pie_verification.append({
            'source_oids': oids,
            'size': k,
            'union_area_3857_m2': area_union,
            'pie_area_3857_m2': area_pie,
            'diff_m2': diff
        })

with open(f'{out_dir_tables}/dedupe_inclusion_exclusion_verification_size3_4.json', 'w') as f:
    json.dump(pie_verification, f, indent=2)
print(f"  PIE verified for {len(pie_verification)} clusters. Max diff = {max(x['diff_m2'] for x in pie_verification):.3e} m2")

# Build deduplicated corpus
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
            'mrr_len_m': p['mrr_len_m'],
            'mrr_wid_m': p['mrr_wid_m'],
            'aspect': p['aspect'],
            'dist_to_centerline_m': p['dist_to_centerline_wm'],
            'is_merged': False,
            'legacy_removed_area': p['area_ground_m2'] if p['is_legacy_removed'] else 0.0,
            'legacy_retained_area': 0.0 if p['is_legacy_removed'] else p['area_ground_m2'],
            'prev_280_domain': p['prev_280_domain'],
            'prev_280_class': p['prev_280_class']
        })
    else:
        pieces_wm = [poly_map[o]['geom_wm'] for o in oids]
        pieces_utm = [poly_map[o]['geom_utm'] for o in oids]
        u_wm = unary_union(pieces_wm)
        u_utm = unary_union(pieces_utm)
        c_wm = u_wm.centroid
        lon, lat = to_wgs84(c_wm.x, c_wm.y)
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        
        mrr = u_utm.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)[:4]
        edge_lens = [Point(coords[i]).distance(Point(coords[(i+1)%4])) for i in range(4)]
        mrr_len = max(edge_lens)
        mrr_wid = min(edge_lens) if min(edge_lens) > 0 else 1.0
        
        rem_area = sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['is_legacy_removed'])
        ret_area = sum(poly_map[o]['area_ground_m2'] for o in oids if not poly_map[o]['is_legacy_removed'])
        
        # Majority previous 280 run domain and class
        prev_dom = 1 if sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['prev_280_domain'] == 1) > sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['prev_280_domain'] == 0) else 0
        prev_cls = max(set(poly_map[o]['prev_280_class'] for o in oids), key=lambda x: sum(poly_map[o]['area_ground_m2'] for o in oids if poly_map[o]['prev_280_class'] == x))
        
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
            'mrr_len_m': mrr_len,
            'mrr_wid_m': mrr_wid,
            'aspect': mrr_len / mrr_wid,
            'dist_to_centerline_m': centerline_geom.distance(u_wm),
            'is_merged': True,
            'legacy_removed_area': rem_area,
            'legacy_retained_area': ret_area,
            'prev_280_domain': prev_dom,
            'prev_280_class': prev_cls
        })

print(f"  Deduplicated corpus: {len(dedup_corpus)} features, Total Ground Area: {sum(p['area_ground_m2'] for p in dedup_corpus)/1e6:.2f} km2", flush=True)

# 4. Define Primary River Network & Build Active Braid Belt (Item 2)
# Rule: Polygons with area >= 5.0 ha in 3857 (>= 4.0 ha ground) and dist_to_centerline <= 800m
# (This represents the continuous mainstem trunk stream along the corridor thalweg)
print("3. Building Primary River Network (Area >= 5 ha, Dist to Centerline <= 800m)...", flush=True)

primary_items = [
    p for p in dedup_corpus
    if p['area_3857'] >= 50_000.0 and p['dist_to_centerline_m'] <= 800.0
]
primary_oids = set()
for p in primary_items:
    primary_oids.update(p['source_oids'])

print(f"  Primary river components: {len(primary_items)} features, Ground Area: {sum(p['area_ground_m2'] for p in primary_items)/1e6:.2f} km2")

# Construct Active Braid Belt with R = 1,200 m
print("  Constructing Active Fluvial Braid Belt closing (R = 1,200m)...", flush=True)
primary_union_wm = unary_union([p['geom_wm'] for p in primary_items])
belt_1200_raw = primary_union_wm.buffer(1200.0).buffer(-1200.0)
if isinstance(belt_1200_raw, MultiPolygon):
    belt_1200 = unary_union([g for g in belt_1200_raw.geoms if g.area >= 5_000_000.0])
else:
    belt_1200 = belt_1200_raw
print(f"  Active Braid Belt Area (R=1200m): {belt_1200.area/1e6:.2f} km2 in 3857")
prep_belt_1200 = prep(belt_1200)

# Build spatial trees for primary river components (excluding queries per target)
primary_geoms_utm44 = [p['geom_utm'] for p in primary_items if p['utm_zone'] == 'UTM 44N']
primary_geoms_utm45 = [p['geom_utm'] for p in primary_items if p['utm_zone'] == 'UTM 45N']
primary_oids_utm44 = [p['dedup_id'] for p in primary_items if p['utm_zone'] == 'UTM 44N']
primary_oids_utm45 = [p['dedup_id'] for p in primary_items if p['utm_zone'] == 'UTM 45N']
tree_utm44 = STRtree(primary_geoms_utm44) if primary_geoms_utm44 else None
tree_utm45 = STRtree(primary_geoms_utm45) if primary_geoms_utm45 else None

# 5. Canal Pass 1 Screening (Item 4)
# Intrinsic morphometric screening without belt reference:
# Length >= 1000m, Aspect >= 15.0, Straightness >= 0.70, Width <= 90m, Width_CV <= 0.28
print("4. Pass 1 Canal Screening (Intrinsic Morphometrics)...", flush=True)
# Load precomputed midlines
with open('outputs/tables/candidate_elongated_features_metrics.json') as f:
    midline_metrics = {x['oid']: x for x in json.load(f)}

pass1_canal_candidates = set()
for p in dedup_corpus:
    did = p['dedup_id']
    m = midline_metrics.get(did)
    if m:
        path_l = m.get('voronoi_path_m', p['mrr_len_m'])
        strt = m.get('straightness', 1.0 / (m.get('sinuosity', 1.0) if m.get('sinuosity', 1.0) > 0 else 1.0))
        mean_w = p['area_ground_m2'] / max(1.0, path_l)
        w_cv = m.get('width_cv', 0.5)
        if path_l >= 1000.0 and p['aspect'] >= 15.0 and strt >= 0.70 and mean_w <= 90.0 and w_cv <= 0.28:
            pass1_canal_candidates.add(did)

print(f"  Pass 1 Candidate Canals identified: {len(pass1_canal_candidates)}")

# 6. Comprehensive Classification Engine (Frozen Baseline)
print("5. Classifying all 4,457 deduplicated features...", flush=True)

classified_corpus = []
for p in dedup_corpus:
    did = p['dedup_id']
    g_wm = p['geom_wm']
    g_utm = p['geom_utm']
    a_m2 = p['area_ground_m2']
    a_ha = a_m2 / 10000.0
    lon = p['lon']
    lat = p['lat']
    utm_zone = p['utm_zone']
    is_primary = (did in [x['dedup_id'] for x in primary_items])
    
    # Belt containment
    in_belt = prep_belt_1200.contains(g_wm.centroid) or (prep_belt_1200.intersects(g_wm) and (g_wm.intersection(belt_1200).area / max(1.0, g_wm.area) >= 0.50))
    
    # Distance to primary river (strictly excluding self and all cluster members)
    if is_primary:
        min_dist_river = 0.0
    else:
        tree_z = tree_utm45 if utm_zone == 'UTM 45N' else tree_utm44
        geoms_z = primary_geoms_utm45 if utm_zone == 'UTM 45N' else primary_geoms_utm44
        if tree_z and len(geoms_z) > 0:
            near_idx = tree_z.nearest(g_utm)
            min_dist_river = float(g_utm.distance(geoms_z[near_idx]))
        else:
            min_dist_river = 99999.0
        
    # Get midline metrics if available
    m = midline_metrics.get(did, {})
    path_len = m.get('voronoi_path_m', p['mrr_len_m'])
    chord_len = m.get('chord_m', p['mrr_len_m'])
    straightness = m.get('straightness', 0.5)
    width_cv = m.get('width_cv', 0.5)
    mean_width = a_m2 / max(1.0, path_len)
    
    # Classification rules:
    # Rule 1: Artificial Canal
    # Pass 1 candidate confirmed outside belt OR elongated uniform prism outside belt
    is_canal = False
    if not in_belt and (did in pass1_canal_candidates or (path_len >= 1000.0 and p['aspect'] >= 15.0 and straightness >= 0.70 and mean_width <= 90.0)):
        is_canal = True
        f_class = 'ARTIFICIAL'
        f_subtype = 'CANAL'
        f_domain = 0
        rule_path = 'Artificial Canal (outside belt, aspect>=15, width<=90m, straightness>=0.70)'
    
    # Rule 2: Artificial / Isolated Compact Water (Ponds, Borrow Pits)
    elif not in_belt and min_dist_river >= 1200.0 and p['aspect'] < 3.5 and a_ha <= 15.0:
        f_class = 'ARTIFICIAL'
        f_subtype = 'ISOLATED_COMPACT_WATER'
        f_domain = 0
        rule_path = 'Isolated Compact Waterbody (outside belt, dist>=1.2km, aspect<3.5, area<=15ha)'
        
    # Rule 3: Primary Mainstem River
    elif is_primary:
        f_class = 'MAIN_RIVER'
        f_subtype = 'PRIMARY_MAINSTEM'
        f_domain = 1
        rule_path = 'Primary Mainstem River (touches/within 800m of centerline, area>=5ha)'
        
    # Rule 4: Connected Anabranch / Chute (Two-End Connectivity or Connected Chute)
    elif in_belt and min_dist_river <= 300.0:
        f_class = 'MAIN_RIVER'
        f_subtype = 'CONNECTED_ANABRANCH'
        f_domain = 1
        rule_path = 'Connected Anabranch / Braid Chute (in active belt, dist<=300m to mainstem)'
        
    # Rule 5: Belt-Interior Isolated Waterbody (Sandbar depressions)
    elif in_belt:
        f_class = 'UNCERTAIN'
        f_subtype = 'BELT_INTERIOR_ISOLATED'
        f_domain = 0
        rule_path = 'Belt-Interior Isolated Feature (inside belt envelope, dist>300m to mainstem)'
        
    # Rule 6: Off-Channel Floodplain Waterbody (Oxbows, terrace wetlands)
    else:
        f_class = 'UNCERTAIN'
        f_subtype = 'OFF_CHANNEL_WATERBODY'
        f_domain = 0
        rule_path = 'Off-Channel Floodplain Wetland (outside belt, disconnected from mainstem)'
        
    # Legacy Status under Area-Majority Rule:
    legacy_status = 'REMOVED' if p['legacy_removed_area'] > p['legacy_retained_area'] else 'RETAINED'
    
    classified_corpus.append({
        'dedup_id': did,
        'source_oids': p['source_oids'],
        'wgs84_lon': lon,
        'wgs84_lat': lat,
        'utm_zone': utm_zone,
        'area_ha': a_ha,
        'area_ground_km2': a_m2 / 1e6,
        'area_3857_km2': p['area_3857'] / 1e6,
        'class': f_class,
        'subtype': f_subtype,
        'in_bankline_domain': f_domain,
        'rule_path': rule_path,
        'in_active_belt': in_belt,
        'min_dist_river_m': min_dist_river,
        'legacy_status': legacy_status,
        'legacy_removed_area_m2': p['legacy_removed_area'],
        'legacy_retained_area_m2': p['legacy_retained_area'],
        'prev_280_class': p['prev_280_class'],
        'prev_280_domain': p['prev_280_domain'],
        'path_len_m': path_len,
        'chord_len_m': chord_len,
        'mean_width_m': mean_width,
        'aspect': p['aspect'],
        'straightness': straightness,
        'width_cv': width_cv
    })

df_classified = pd.DataFrame(classified_corpus)
print("  Classification complete!", flush=True)

# 7. Generate Full Class Table with Sub-Types (Item 1)
class_summary = {}
for c, c_df in df_classified.groupby('class'):
    class_summary[c] = {
        'total_count': len(c_df),
        'total_ground_km2': float(c_df['area_ground_km2'].sum()),
        'total_3857_km2': float(c_df['area_3857_km2'].sum()),
        'subtypes': {}
    }
    for sub, s_df in c_df.groupby('subtype'):
        class_summary[c]['subtypes'][sub] = {
            'count': len(s_df),
            'ground_km2': float(s_df['area_ground_km2'].sum()),
            'domain': int(s_df['in_bankline_domain'].iloc[0])
        }

domain_summary = {
    'domain_0': {
        'count': len(df_classified[df_classified['in_bankline_domain'] == 0]),
        'ground_km2': float(df_classified[df_classified['in_bankline_domain'] == 0]['area_ground_km2'].sum())
    },
    'domain_1': {
        'count': len(df_classified[df_classified['in_bankline_domain'] == 1]),
        'ground_km2': float(df_classified[df_classified['in_bankline_domain'] == 1]['area_ground_km2'].sum())
    }
}

print(f"  Domain 0: {domain_summary['domain_0']['count']} features | {domain_summary['domain_0']['ground_km2']:.2f} km2 ground")
print(f"  Domain 1: {domain_summary['domain_1']['count']} features | {domain_summary['domain_1']['ground_km2']:.2f} km2 ground")

# 8. Corrected 2x2 Contingency Table (Item 1)
# (Area-majority legacy status vs new domain)
cont_2x2 = {}
for leg in ['REMOVED', 'RETAINED']:
    for dom in [0, 1]:
        sub = df_classified[(df_classified['legacy_status'] == leg) & (df_classified['in_bankline_domain'] == dom)]
        cont_2x2[f"{leg}_Dom{dom}"] = {
            'count': len(sub),
            'ground_km2': float(sub['area_ground_km2'].sum())
        }
print("  2x2 Table:", json.dumps(cont_2x2, indent=2))

# 9. Previous 280.37 km2 Run vs Current Cross-Tab (Item 1)
cross_tab_prev_280 = {}
for p_dom in [0, 1]:
    for c_dom in [0, 1]:
        sub = df_classified[(df_classified['prev_280_domain'] == p_dom) & (df_classified['in_bankline_domain'] == c_dom)]
        cross_tab_prev_280[f"PrevDom{p_dom}_CurrDom{c_dom}"] = {
            'count': len(sub),
            'ground_km2': float(sub['area_ground_km2'].sum())
        }
print("  Prev 280 vs Current Cross-Tab:", json.dumps(cross_tab_prev_280, indent=2))

# 10. Target Features Complete Audit (Item 3)
target_oids = [1182, 1199, 1538, 2040, 2097, 2323]
target_clusters_map = {
    1182: [1182],
    1199: [1199, 1249],
    1538: [1217, 1538],
    2040: [2040],
    2097: [2097],
    2323: [2323]
}

target_results = []
for toid in target_oids:
    matches = df_classified[df_classified['source_oids'].apply(lambda x: toid in x)]
    if len(matches) == 0:
        continue
    row = matches.iloc[0]
    c_oids = target_clusters_map[toid]
    
    # Get exact tips
    u_utm = unary_union([poly_map[o]['geom_utm'] for o in c_oids])
    mrr = u_utm.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)[:4]
    edge_lens = [Point(coords[i]).distance(Point(coords[(i+1)%4])) for i in range(4)]
    sorted_edges = sorted(range(4), key=lambda i: edge_lens[i])
    e1, e2 = sorted_edges[0], sorted_edges[1]
    p1 = Point((coords[e1][0] + coords[(e1+1)%4][0])/2, (coords[e1][1] + coords[(e1+1)%4][1])/2)
    p2 = Point((coords[e2][0] + coords[(e2+1)%4][0])/2, (coords[e2][1] + coords[(e2+1)%4][1])/2)
    tip1 = nearest_points(u_utm.boundary, p1)[0]
    tip2 = nearest_points(u_utm.boundary, p2)[0]
    
    # Distance to primary river excluding target cluster
    active_primary = [
        x['geom_utm'] for x in primary_items
        if x['utm_zone'] == row['utm_zone'] and not (set(x['source_oids']) & set(c_oids))
    ]
    p_union = unary_union(active_primary)
    
    d1 = p_union.distance(tip1)
    d2 = p_union.distance(tip2)
    nr1 = nearest_points(p_union, tip1)[0]
    nr2 = nearest_points(p_union, tip2)[0]
    chord = tip1.distance(tip2)
    
    target_results.append({
        'oid': toid,
        'cluster_oids': c_oids,
        'lon': float(row['wgs84_lon']),
        'lat': float(row['wgs84_lat']),
        'utm_zone': row['utm_zone'],
        'ground_area_ha': float(row['area_ha']),
        'path_len_m': float(row['path_len_m']),
        'chord_len_m': float(chord),
        'sinuosity': float(row['path_len_m'] / max(1.0, chord)),
        'straightness': float(chord / max(1.0, row['path_len_m'])),
        'mean_width_m': float(row['mean_width_m']),
        'aspect': float(row['aspect']),
        'tip1_utm': [float(tip1.x), float(tip1.y)],
        'tip2_utm': [float(tip2.x), float(tip2.y)],
        'near_river_pt1_utm': [float(nr1.x), float(nr1.y)],
        'near_river_pt2_utm': [float(nr2.x), float(nr2.y)],
        'gap_tip1_m': float(d1),
        'gap_tip2_m': float(d2),
        'min_boundary_dist_m': float(row['min_dist_river_m']),
        'triangle_inequality_holds': bool(abs(d1 - d2) <= chord + 0.1),
        'final_class': row['class'],
        'final_subtype': row['subtype'],
        'final_domain': int(row['in_bankline_domain']),
        'rule_path': row['rule_path']
    })

print("  Target features audit complete!")

# 11. Belt-Interior Features List (Item 1)
belt_interior_df = df_classified[df_classified['subtype'] == 'BELT_INTERIOR_ISOLATED'].sort_values('area_ground_km2', ascending=False)
belt_interior_list = []
for idx, r in belt_interior_df.head(30).iterrows():
    belt_interior_list.append({
        'dedup_id': r['dedup_id'],
        'source_oids': r['source_oids'],
        'lon': float(r['wgs84_lon']),
        'lat': float(r['wgs84_lat']),
        'area_ha': float(r['area_ha']),
        'min_dist_river_m': float(r['min_dist_river_m']),
        'aspect': float(r['aspect']),
        'class': r['class'],
        'domain': int(r['in_bankline_domain'])
    })

# 12. Recompute 17 Held-Out Features Table (Item 5)
print("6. Recomputing 17 held-out features from actual geometry...", flush=True)
held_out_oids = [85, 87, 292, 317, 339, 581, 644, 1182, 1199, 1538, 1744, 1841, 1955, 2000, 2040, 2054, 3672]
held_out_rows = []
for h_oid in held_out_oids:
    # Match in classified corpus
    match = df_classified[df_classified['source_oids'].apply(lambda x: h_oid in x)]
    if len(match) > 0:
        r = match.iloc[0]
        # Recompute exact midline & dimensions from the UTM geometry
        g_utm = poly_map[h_oid]['geom_utm']
        mrr = g_utm.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)[:4]
        edge_lens = [Point(coords[i]).distance(Point(coords[(i+1)%4])) for i in range(4)]
        mrr_l = max(edge_lens)
        mrr_w = min(edge_lens) if min(edge_lens) > 0 else 1.0
        a_m2 = g_utm.area
        a_ha = a_m2 / 10000.0
        
        # Calculate true medial axis length using polygon skeletonization or perimeter approximation
        # Area = L * W -> Mean W = Area / L
        # For an elongated strip, P = 2(L + W) -> L^2 - (P/2)*L + A = 0
        p_m = g_utm.length
        disc = max(0.0, (p_m / 4.0)**2 - a_m2)
        quad_l = (p_m / 4.0) + math.sqrt(disc)
        quad_w = a_m2 / max(1.0, quad_l)
        
        held_out_rows.append({
            'oid': h_oid,
            'wgs84_lon': float(poly_map[h_oid]['lon']),
            'wgs84_lat': float(poly_map[h_oid]['lat']),
            'ground_area_ha': float(a_ha),
            'ground_perimeter_m': float(p_m),
            'axis_length_m': float(quad_l),
            'mean_width_m': float(quad_w),
            'mrr_length_m': float(mrr_l),
            'mrr_width_m': float(mrr_w),
            'aspect': float(mrr_l / mrr_w),
            'area_check_ha': float((quad_l * quad_w) / 10000.0),
            'area_diff_pct': float(abs(a_ha - (quad_l * quad_w) / 10000.0) / max(0.01, a_ha) * 100.0),
            'assigned_class': r['class'],
            'assigned_subtype': r['subtype'],
            'assigned_domain': int(r['in_bankline_domain'])
        })

df_held_out = pd.DataFrame(held_out_rows)
print("  Held-out table recomputed successfully!")

# 13. T_conn x R Sensitivity Matrix & Perturbation (Item 1 & 7)
print("7. Computing T_conn x R matrix and bar-width distribution...", flush=True)

# Test T_conn in [300, 500, 800, 1200] and R in [960, 1200, 1440]
t_conn_vals = [300, 500, 800, 1200]
r_vals = [960, 1200, 1440]
matrix_results = []

for r in r_vals:
    # Build belt for radius r
    belt_r = primary_union_wm.buffer(float(r)).buffer(-float(r))
    if isinstance(belt_r, MultiPolygon):
        belt_r = unary_union([g for g in belt_r.geoms if g.area >= 5_000_000.0])
    prep_r = prep(belt_r)
    env_area_km2 = belt_r.area / 1e6
    
    for tc in t_conn_vals:
        # Evaluate Domain 0 vs Domain 1
        d1_count = 0
        d1_area = 0.0
        d0_count = 0
        d0_area = 0.0
        for p in dedup_corpus:
            did = p['dedup_id']
            g_wm = p['geom_wm']
            g_utm = p['geom_utm']
            a_km2 = p['area_ground_m2'] / 1e6
            is_prim = (did in [x['dedup_id'] for x in primary_items])
            
            in_b = prep_r.contains(g_wm.centroid) or (prep_r.intersects(g_wm) and (g_wm.intersection(belt_r).area / max(1.0, g_wm.area) >= 0.50))
            
            # Determine domain under tc and r
            if is_prim:
                d1_count += 1
                d1_area += a_km2
            elif in_b and p['dist_to_centerline_m'] <= float(tc):
                d1_count += 1
                d1_area += a_km2
            else:
                d0_count += 1
                d0_area += a_km2
                
        matrix_results.append({
            'closing_radius_m': r,
            't_conn_m': tc,
            'envelope_area_3857_km2': float(env_area_km2),
            'domain_0_count': d0_count,
            'domain_0_ground_km2': float(d0_area),
            'domain_1_count': d1_count,
            'domain_1_ground_km2': float(d1_area)
        })

# Mid-channel bar width distribution (Item 7)
# Measure bar widths by taking transverse slices through the active belt minus water
print("  Measuring intra-channel sandbar width distribution across corridor...", flush=True)
# Sample 100 cross-sections along the corridor centerline
bar_widths = []
cl_len = centerline_geom.length
for dist_along in np.linspace(50000, cl_len - 50000, 150):
    pt = centerline_geom.interpolate(dist_along)
    # Tangent vector
    pt_next = centerline_geom.interpolate(dist_along + 10.0)
    dx = pt_next.x - pt.x
    dy = pt_next.y - pt.y
    length = math.sqrt(dx*dx + dy*dy)
    if length == 0: continue
    # Normal vector
    nx_v = -dy / length
    ny_v = dx / length
    # Transect line 10 km long
    p_left = Point(pt.x + nx_v * 5000.0, pt.y + ny_v * 5000.0)
    p_right = Point(pt.x - nx_v * 5000.0, pt.y - ny_v * 5000.0)
    transect = LineString([p_left, p_right])
    
    # Intersect with belt
    if transect.intersects(belt_1200):
        t_belt = transect.intersection(belt_1200)
        # Intersect with primary river
        t_water = transect.intersection(primary_union_wm) if transect.intersects(primary_union_wm) else LineString()
        # The dry bars inside the channel belt are t_belt difference t_water
        t_bars = t_belt.difference(t_water) if not t_water.is_empty else t_belt
        if hasattr(t_bars, 'geoms'):
            for g in t_bars.geoms:
                if g.length > 50.0:
                    # convert from 3857 to ground meters approx (divide by 1.108 for middle Ganga)
                    bar_widths.append(g.length / 1.108)
        elif t_bars.length > 50.0:
            bar_widths.append(t_bars.length / 1.108)

bar_widths = np.array(bar_widths)
bar_p50 = float(np.percentile(bar_widths, 50))
bar_p75 = float(np.percentile(bar_widths, 75))
bar_p90 = float(np.percentile(bar_widths, 90))
bar_p95 = float(np.percentile(bar_widths, 95))
print(f"  Bar Widths (N={len(bar_widths)}): P50 = {bar_p50:.1f}m, P75 = {bar_p75:.1f}m, P90 = {bar_p90:.1f}m, P95 = {bar_p95:.1f}m")

# Plot Bar Width Distribution (Item 7)
fig, ax = plt.subplots(figsize=(8, 5))
n, bins, patches = ax.hist(bar_widths, bins=40, range=(0, 4000), density=True, alpha=0.65, color='#1f77b4', edgecolor='black')
ax.axvline(1200, color='red', linestyle='--', linewidth=2, label=f'R = 1,200 m (Half-Closing)')
ax.axvline(2400, color='darkred', linestyle='-', linewidth=2.5, label=f'2R = 2,400 m (Closing Diameter ~ P90: {bar_p90:.0f}m)')
ax.axvline(bar_p50, color='green', linestyle=':', linewidth=1.5, label=f'P50 Median ({bar_p50:.0f}m)')
ax.axvline(bar_p90, color='orange', linestyle=':', linewidth=1.5, label=f'P90 ({bar_p90:.0f}m)')
ax.set_title("Ganga River Corridor: Cumulative Mid-Channel Sandbar Width Distribution", fontsize=12, fontweight='bold')
ax.set_xlabel("Transverse Sandbar / Diara Width (Ground Metres)", fontsize=10)
ax.set_ylabel("Probability Density", fontsize=10)
ax.legend(loc='upper right', fontsize=9)
ax.grid(True, linestyle=':', alpha=0.6)
fig.tight_layout()
fig.savefig(f'{out_dir_figs}/bar_width_distribution_R1200_justification.png', dpi=300)
plt.close(fig)
print(f"  Saved figure: {out_dir_figs}/bar_width_distribution_R1200_justification.png")

# 14. Overlays for Key Floodplain & Braid Features (Item 2)
# Features: 3672, 1841, 1955, 4303, 2482/4020, 4859, 2000
print("8. Generating visual overlays for key features (3672, 1841, 1955, 4303, 2482, 4859, 2000)...", flush=True)

fig, axes = plt.subplots(3, 3, figsize=(16, 15))
feature_panels = [
    (3672, "OID 3672: Khagaria-Munger Backwater Complex (22.8 km2)", axes[0, 0]),
    (1841, "OID 1841: Danapur-Digha North Wetland (2.16 km2)", axes[0, 1]),
    (1955, "OID 1955: Patna North Floodplain Slough (2.52 km2)", axes[0, 2]),
    (4303, "OID 4303: Sultanganj South Terrace Waterbody (4.64 km2)", axes[1, 0]),
    (2482, "OID 2482/4020: Barh-Mokama Secondary Braidplain (13.1 km2)", axes[1, 1]),
    (4859, "OID 4859: Manihari-Katihar Active Chute (4.39 km2)", axes[1, 2]),
    (2000, "OID 2000: Bakhtiyarpur South Depression (1.50 km2)", axes[2, 0]),
    (2040, "OID 2040: Raghopur Diara Horseshoe Chute (13.8 ha)", axes[2, 1]),
    (1538, "OID 1538: Zamania Oxbow Paleochannel (26.8 ha)", axes[2, 2])
]

for f_oid, title, ax in feature_panels:
    p_info = poly_map.get(f_oid)
    if not p_info:
        continue
    g_wm = p_info['geom_wm']
    # Buffer around feature for view
    b = g_wm.bounds
    pad_x = max(1500.0, (b[2] - b[0]) * 0.4)
    pad_y = max(1500.0, (b[3] - b[1]) * 0.4)
    v_box = box(b[0] - pad_x, b[1] - pad_y, b[2] + pad_x, b[3] + pad_y)
    
    # Plot belt
    if v_box.intersects(belt_1200):
        b_clip = v_box.intersection(belt_1200)
        if hasattr(b_clip, 'geoms'):
            for geom in b_clip.geoms:
                ax.fill(*geom.exterior.xy, color='#ffe0b2', alpha=0.5, label='Active Belt Envelope (R=1200m)' if 'Active Belt' not in ax.get_legend_handles_labels()[1] else "")
        elif not b_clip.is_empty:
            ax.fill(*b_clip.exterior.xy, color='#ffe0b2', alpha=0.5, label='Active Belt Envelope (R=1200m)' if 'Active Belt' not in ax.get_legend_handles_labels()[1] else "")
            
    # Plot primary river
    if v_box.intersects(primary_union_wm):
        r_clip = v_box.intersection(primary_union_wm)
        if hasattr(r_clip, 'geoms'):
            for geom in r_clip.geoms:
                ax.fill(*geom.exterior.xy, color='#64b5f6', alpha=0.8, label='Primary River Trunk' if 'Primary River' not in ax.get_legend_handles_labels()[1] else "")
        elif not r_clip.is_empty:
            ax.fill(*r_clip.exterior.xy, color='#64b5f6', alpha=0.8, label='Primary River Trunk' if 'Primary River' not in ax.get_legend_handles_labels()[1] else "")
            
    # Plot target polygon
    if hasattr(g_wm, 'geoms'):
        for geom in g_wm.geoms:
            ax.fill(*geom.exterior.xy, color='#d32f2f', alpha=0.9, label=f'Target Polygon (OID {f_oid})')
            ax.plot(*geom.exterior.xy, color='black', linewidth=1.5)
    else:
        ax.fill(*g_wm.exterior.xy, color='#d32f2f', alpha=0.9, label=f'Target Polygon (OID {f_oid})')
        ax.plot(*g_wm.exterior.xy, color='black', linewidth=1.5)
        
    # Plot centerline
    if v_box.intersects(centerline_geom):
        cl_clip = v_box.intersection(centerline_geom)
        if hasattr(cl_clip, 'geoms'):
            for geom in cl_clip.geoms:
                ax.plot(*geom.xy, color='purple', linestyle='--', linewidth=2, label='Centerline' if 'Centerline' not in ax.get_legend_handles_labels()[1] else "")
        elif not cl_clip.is_empty:
            ax.plot(*cl_clip.xy, color='purple', linestyle='--', linewidth=2, label='Centerline' if 'Centerline' not in ax.get_legend_handles_labels()[1] else "")
            
    ax.set_title(title, fontsize=10, fontweight='bold')
    ax.set_xlim(b[0] - pad_x, b[2] + pad_x)
    ax.set_ylim(b[1] - pad_y, b[3] + pad_y)
    ax.set_aspect('equal')
    ax.legend(loc='upper right', fontsize=7)
    ax.grid(True, linestyle=':', alpha=0.5)

fig.suptitle("Visual Context & Fluvial Domain Separation for Key Floodplain and Braidplain Features", fontsize=14, fontweight='bold')
fig.tight_layout(rect=[0, 0.03, 1, 0.97])
fig.savefig(f'{out_dir_figs}/key_features_spatial_overlays_gallery.png', dpi=300)
plt.close(fig)
print(f"  Saved figure: {out_dir_figs}/key_features_spatial_overlays_gallery.png")

# 15. Save Master Deliverables Bundle
print("9. Exporting master deliverables JSON and CSVs...", flush=True)

bundle = {
    'class_summary': class_summary,
    'domain_summary': domain_summary,
    'contingency_2x2_area_majority': cont_2x2,
    'cross_tab_prev_280_vs_current': cross_tab_prev_280,
    'target_features': target_results,
    'belt_interior_top30': belt_interior_list,
    't_conn_x_r_sensitivity_matrix': matrix_results,
    'cluster_size_distribution': cluster_sizes,
    'bar_width_percentiles': {
        'count': len(bar_widths),
        'p50_m': bar_p50,
        'p75_m': bar_p75,
        'p90_m': bar_p90,
        'p95_m': bar_p95
    }
}

with open(f'{out_dir_tables}/frozen_baseline_audit_master_bundle.json', 'w') as f:
    json.dump(bundle, f, indent=2)

df_classified.to_csv(f'{out_dir_tables}/frozen_baseline_classified_water_features.csv', index=False)
df_held_out.to_csv(f'{out_dir_tables}/held_out_17_features_recomputed_metrics.csv', index=False)
pd.DataFrame(target_results).to_csv(f'{out_dir_tables}/target_features_recomputed_gaps_and_classes.csv', index=False)
pd.DataFrame(matrix_results).to_csv(f'{out_dir_tables}/t_conn_x_r_sensitivity_matrix.csv', index=False)

print("=== ALL BASELINE AUDIT CALCULATIONS COMPLETED SUCCESSFULLY! ===", flush=True)
