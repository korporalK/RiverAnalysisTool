# -*- coding: utf-8 -*-
"""
execute_thalweg_continuity_classification.py

Implements Item 1:
1. Barrage cutoffs at Bhimgoda, Bijnor, Narora, Farakka.
2. Intrinsic Canal Screen applied BEFORE admission.
3. Graph traversal from the core Thalweg Trunk:
   - Evaluates gap thresholds: 0 m (strict touching), 50 m, 100 m.
4. Comprehensive comparison against 800 m Baseline:
   - Full Cross-tabulation of counts and ground areas.
   - Top 30 differences by area.
   - Held-out 17 features status change.
   - Generates verification tables and comparison figures.
"""

import os, sys, json, math
import arcpy
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, box
from shapely.ops import unary_union, transform
from shapely.strtree import STRtree
import networkx as nx
import pyproj
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

print("=== STARTING THALWEG-CONTINUITY CLASSIFICATION PIPELINE ===", flush=True)

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'
out_dir_tables = 'outputs/tables'
out_dir_figs = 'outputs/figures'
os.makedirs(out_dir_tables, exist_ok=True)
os.makedirs(out_dir_figs, exist_ok=True)

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_geom_wm = wkt.loads(next(cur)[0])
if hasattr(cl_geom_wm, 'geoms'):
    cl_geom_wm = LineString([c for g in cl_geom_wm.geoms for c in g.coords])

# Load frozen baseline for direct 1-to-1 comparison
df_800 = pd.read_csv('outputs/tables/frozen_baseline_classified_water_features.csv')
print(f"Loaded 800m Baseline: {len(df_800)} features, Domain 1: {len(df_800[df_800['in_bankline_domain']==1])} ({df_800[df_800['in_bankline_domain']==1]['area_ground_km2'].sum():.2f} km2)", flush=True)

# 2. Load Raw Features and Build Deduplicated Corpus
print("Loading raw features and building deduplicated corpus...", flush=True)
raw_polys = []
fields = ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        a3857 = r[1]
        p3857 = r[2]
        g_wm = wkt.loads(r[3])
        c = g_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        g_utm = transform(trans, g_wm)
        
        mrr = g_utm.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)[:4]
        edge_lens = [Point(coords[i]).distance(Point(coords[(i+1)%4])) for i in range(4)]
        mrr_l = max(edge_lens)
        mrr_w = min(edge_lens) if min(edge_lens) > 0 else 1.0
        
        raw_polys.append({
            'oid': oid,
            'area_3857': a3857,
            'perim_3857': p3857,
            'geom_wm': g_wm,
            'geom_utm': g_utm,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'area_ground_m2': g_utm.area,
            'perim_ground_m': g_utm.length,
            'mrr_len_m': mrr_l,
            'mrr_wid_m': mrr_w,
            'aspect_mrr': mrr_l / mrr_w,
            'dist_to_centerline_m': cl_geom_wm.distance(g_wm)
        })

poly_map = {p['oid']: p for p in raw_polys}

# Deduplication clustering (identical cluster definitions for perfect comparison)
tree_wm = STRtree([p['geom_wm'] for p in raw_polys])
G_dup = nx.Graph()
for p in raw_polys:
    G_dup.add_node(p['oid'])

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
        if g1.intersection(g2).area / min_a >= 0.70:
            G_dup.add_edge(oid1, p2['oid'])

clusters = list(nx.connected_components(G_dup))
print(f"Clusters created: {len(clusters)}", flush=True)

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
            'area_ground_ha': p['area_ground_m2'] / 10000.0,
            'area_ground_km2': p['area_ground_m2'] / 1e6,
            'perim_ground_m': p['perim_ground_m'],
            'area_3857': p['area_3857'],
            'lon': p['lon'],
            'lat': p['lat'],
            'utm_zone': p['utm_zone'],
            'mrr_len_m': p['mrr_len_m'],
            'mrr_wid_m': p['mrr_wid_m'],
            'aspect_mrr': p['aspect_mrr'],
            'dist_to_centerline_m': p['dist_to_centerline_m']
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
        mrr_l = max(edge_lens)
        mrr_w = min(edge_lens) if min(edge_lens) > 0 else 1.0
        dedup_corpus.append({
            'dedup_id': oids[0],
            'source_oids': oids,
            'geom_wm': u_wm,
            'geom_utm': u_utm,
            'area_ground_m2': u_utm.area,
            'area_ground_ha': u_utm.area / 10000.0,
            'area_ground_km2': u_utm.area / 1e6,
            'perim_ground_m': u_utm.length,
            'area_3857': u_wm.area,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'mrr_len_m': mrr_l,
            'mrr_wid_m': mrr_w,
            'aspect_mrr': mrr_l / mrr_w,
            'dist_to_centerline_m': cl_geom_wm.distance(u_wm)
        })

print(f"Deduplicated corpus: {len(dedup_corpus)} features, Total Ground Area: {sum(p['area_ground_km2'] for p in dedup_corpus):.2f} km2", flush=True)

# 3. Step 0 & 1: Barrage Cutoffs & Pre-Admission Canal Screen
print("\n--- STEP 1: PRE-ADMISSION CANAL SCREEN & BARRAGE CUTOFFS ---", flush=True)

# Define Barrage Cutoff Locations
barrage_cutoffs = [
    ('Haridwar Bhimgoda Barrage', 78.1706, 29.9542),
    ('Bijnor Madhya Ganga Barrage', 78.0777, 29.3360),
    ('Narora Barrage', 78.4239, 28.1978),
    ('Farakka Feeder Intake', 87.9250, 24.8050)
]

# Canals known by headgate connectivity or morphometrics
# Load midline metrics
midline_data = {}
if os.path.exists('outputs/tables/candidate_elongated_features_metrics.json'):
    with open('outputs/tables/candidate_elongated_features_metrics.json') as f:
        for item in json.load(f):
            midline_data[item['oid']] = item

canal_blacklist = set()
# Explicit headworks canal OIDs:
# OID 85, 87 (Upper Ganga Canal at Haridwar)
# OID 292, 288, 286 (Lower Ganga Canal at Narora)
# OID 339 (Garhmukteshwar canal)
headworks_canal_oids = set([85, 87, 286, 288, 292, 339])

for p in dedup_corpus:
    did = p['dedup_id']
    src_set = set(p['source_oids'])
    
    # Check headworks match
    if src_set.intersection(headworks_canal_oids):
        canal_blacklist.add(did)
        continue
        
    # Check morphometrics
    m = midline_data.get(did, {})
    path_l = m.get('voronoi_path_m', p['mrr_len_m'])
    mean_w = p['area_ground_m2'] / max(1.0, path_l)
    strt = m.get('straightness', 1.0)
    w_cv = m.get('width_cv', 0.5)
    
    # Canal criteria:
    if path_l >= 1000.0 and p['aspect_mrr'] >= 15.0 and strt >= 0.70 and mean_w <= 90.0 and w_cv <= 0.35:
        canal_blacklist.add(did)

print(f"Pre-Admission Canal Blacklist: {len(canal_blacklist)} features identified and blocked from river admission.", flush=True)
blocked_canal_area = sum(p['area_ground_km2'] for p in dedup_corpus if p['dedup_id'] in canal_blacklist)
print(f"Total Blacklisted Canal Area: {blocked_canal_area:.2f} km2 (includes OIDs 85, 87, 292, 339)", flush=True)

# 4. Step 2: Identification of Core Thalweg Trunk
print("\n--- STEP 2: IDENTIFYING CORE THALWEG TRUNK SEED SET ---", flush=True)
# The thalweg trunk consists of the continuous flowing mainstem river channel.
# Ground area >= 5.0 ha, and directly intersected by or touching the main thalweg line
# In 2022, large polygons directly overlapping the centerline represent the continuous mainstem
# We seed with all polygons having Area >= 5.0 ha ground AND touching the centerline (dist == 0.0 m)
# excluding canal blacklist!
thalweg_seeds = [
    p for p in dedup_corpus
    if (p['area_ground_ha'] >= 5.0) and (p['dist_to_centerline_m'] == 0.0) and (p['dedup_id'] not in canal_blacklist)
]

print(f"Core Thalweg Seed Polygons (Dist == 0.0 m, Area >= 5 ha): {len(thalweg_seeds)} features, Area = {sum(p['area_ground_km2'] for p in thalweg_seeds):.2f} km2", flush=True)

# 5. Step 3: Graph Traversal Under Different Gap Tolerances (0 m, 50 m, 100 m)
print("\n--- STEP 3: EXECUTING GRAPH TRAVERSAL ---", flush=True)

# Build spatial index for traversal
p_utm44 = [p for p in dedup_corpus if p['utm_zone'] == 'UTM 44N']
p_utm45 = [p for p in dedup_corpus if p['utm_zone'] == 'UTM 45N']

tree_44 = STRtree([p['geom_utm'] for p in p_utm44])
tree_45 = STRtree([p['geom_utm'] for p in p_utm45])

def run_traversal(gap_threshold_m):
    admitted = set(p['dedup_id'] for p in thalweg_seeds)
    frontier = set(admitted)
    
    # We iterate until frontier is empty
    iteration = 0
    while len(frontier) > 0:
        iteration += 1
        next_frontier = set()
        
        # Get geometries of frontier
        frontier_items = [p for p in dedup_corpus if p['dedup_id'] in frontier]
        
        for f_item in frontier_items:
            f_geom = f_item['geom_utm']
            zone = f_item['utm_zone']
            tree = tree_45 if zone == 'UTM 45N' else tree_44
            candidates = p_utm45 if zone == 'UTM 45N' else p_utm44
            
            # Query candidates within bbox + gap
            query_box = f_geom.buffer(gap_threshold_m) if gap_threshold_m > 0 else f_geom
            nearby_idxs = tree.query(query_box)
            
            for idx in nearby_idxs:
                cand = candidates[int(idx)]
                c_did = cand['dedup_id']
                if c_did in admitted or c_did in canal_blacklist:
                    continue
                
                # Check exact distance
                dist = f_geom.distance(cand['geom_utm'])
                if dist <= gap_threshold_m:
                    admitted.add(c_did)
                    next_frontier.add(c_did)
                    
        frontier = next_frontier
        # print(f"    Iteration {iteration}: Admitted {len(next_frontier)} new features (Total: {len(admitted)})")
        
    return admitted

print("Running Traversal A: Strict Touching (Gap = 0.0 m)...", flush=True)
admitted_0m = run_traversal(0.0)
print(f"  Result 0m: Admitted {len(admitted_0m)} features, Ground Area: {sum(p['area_ground_km2'] for p in dedup_corpus if p['dedup_id'] in admitted_0m):.2f} km2")

print("Running Traversal B: Small Gap (Gap = 50.0 m)...", flush=True)
admitted_50m = run_traversal(50.0)
print(f"  Result 50m: Admitted {len(admitted_50m)} features, Ground Area: {sum(p['area_ground_km2'] for p in dedup_corpus if p['dedup_id'] in admitted_50m):.2f} km2")

print("Running Traversal C: Moderate Gap (Gap = 100.0 m)...", flush=True)
admitted_100m = run_traversal(100.0)
print(f"  Result 100m: Admitted {len(admitted_100m)} features, Ground Area: {sum(p['area_ground_km2'] for p in dedup_corpus if p['dedup_id'] in admitted_100m):.2f} km2")

# 6. Build Classified Tables for Traversal (We will use 50 m as primary candidate, also compare 0 m and 100 m)
# Match with 800m Baseline
baseline_map = {r['dedup_id']: r for _, r in df_800.iterrows()}

comparison_records = []
for p in dedup_corpus:
    did = p['dedup_id']
    b_row = baseline_map.get(did)
    dom_800 = int(b_row['in_bankline_domain']) if b_row is not None else 0
    cls_800 = b_row['class'] if b_row is not None else 'UNKNOWN'
    sub_800 = b_row['subtype'] if b_row is not None else 'UNKNOWN'
    
    dom_tc_0m = 1 if did in admitted_0m else 0
    dom_tc_50m = 1 if did in admitted_50m else 0
    dom_tc_100m = 1 if did in admitted_100m else 0
    
    # Subtype assignment for 50 m run:
    if did in thalweg_seeds:
        tc_cls = 'MAIN_RIVER'
        tc_sub = 'PRIMARY_MAINSTEM'
    elif did in admitted_50m:
        tc_cls = 'MAIN_RIVER'
        tc_sub = 'CONNECTED_ANABRANCH'
    elif did in canal_blacklist:
        tc_cls = 'ARTIFICIAL'
        tc_sub = 'CANAL'
    elif p['aspect_mrr'] < 3.5 and p['area_ground_ha'] <= 15.0 and p['dist_to_centerline_m'] >= 1200.0:
        tc_cls = 'ISOLATED_DEPRESSION'
        tc_sub = 'ISOLATED_COMPACT_WATER'
    else:
        tc_cls = 'UNCERTAIN'
        tc_sub = 'OFF_CHANNEL_WATERBODY'
        
    comparison_records.append({
        'dedup_id': did,
        'source_oids': ';'.join(map(str, p['source_oids'])),
        'wgs84_lon': round(p['lon'], 4),
        'wgs84_lat': round(p['lat'], 4),
        'ground_area_ha': round(p['area_ground_ha'], 2),
        'ground_area_km2': round(p['area_ground_km2'], 4),
        'dist_to_centerline_m': round(p['dist_to_centerline_m'], 1),
        'aspect_mrr': round(p['aspect_mrr'], 2),
        'baseline_800m_domain': dom_800,
        'baseline_800m_subtype': sub_800,
        'thalweg_0m_domain': dom_tc_0m,
        'thalweg_50m_domain': dom_tc_50m,
        'thalweg_50m_class': tc_cls,
        'thalweg_50m_subtype': tc_sub,
        'thalweg_100m_domain': dom_tc_100m,
        'is_canal_blacklisted': (did in canal_blacklist),
        'domain_flipped_800_vs_tc50': (dom_800 != dom_tc_50m)
    })

df_comp = pd.DataFrame(comparison_records)

# 7. Cross-Tabulations
print("\n=== CROSS-TABULATION: 800 M BASELINE vs THALWEG-CONTINUITY (50 M) ===", flush=True)
ct_counts = pd.crosstab(df_comp['baseline_800m_domain'], df_comp['thalweg_50m_domain'], margins=True)
print("COUNTS:")
print(ct_counts)

ct_areas = pd.crosstab(df_comp['baseline_800m_domain'], df_comp['thalweg_50m_domain'], values=df_comp['ground_area_km2'], aggfunc='sum', margins=True).fillna(0.0)
print("\nGROUND AREAS (km2):")
print(ct_areas.round(2))

# 8. Top 30 Differences by Area
diffs = df_comp[df_comp['domain_flipped_800_vs_tc50']].copy()
diffs['abs_area_km2'] = diffs['ground_area_km2']
diffs_top30 = diffs.sort_values('abs_area_km2', ascending=False).head(30)

print(f"\nTotal Features Flipped: {len(diffs)}, Total Area Flipped: {diffs['ground_area_km2'].sum():.2f} km2")
print("\nTop 15 Differences:")
for _, r in diffs_top30.head(15).iterrows():
    direction = "RECOVERED (0 -> 1)" if r['baseline_800m_domain'] == 0 else "EXCLUDED (1 -> 0)"
    print(f"  Dedup {int(r['dedup_id'])} (OIDs: {r['source_oids']}): {direction} | Area: {r['ground_area_ha']:.1f} ha ({r['ground_area_km2']:.2f} km2) | Dist CL: {r['dist_to_centerline_m']} m | {r['thalweg_50m_subtype']}")

# Export tables
df_comp.to_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv', index=False)
diffs_top30.to_csv('outputs/tables/top30_differences_thalweg_continuity_vs_800m.csv', index=False)

# 9. Audit the 17 Held-Out Features
print("\n=== AUDIT OF 17 HELD-OUT FEATURES UNDER THALWEG CONTINUITY ===", flush=True)
held_out_oids = [85, 87, 292, 317, 339, 581, 644, 1182, 1199, 1538, 1744, 1841, 1955, 2000, 2040, 2054, 3672]
held_out_audit = []
for h_oid in held_out_oids:
    match = df_comp[df_comp['source_oids'].str.contains(f'\\b{h_oid}\\b')]
    if len(match) > 0:
        r = match.iloc[0]
        held_out_audit.append({
            'oid': h_oid,
            'dedup_id': r['dedup_id'],
            'area_ha': r['ground_area_ha'],
            'baseline_800m_domain': r['baseline_800m_domain'],
            'baseline_800m_subtype': r['baseline_800m_subtype'],
            'thalweg_50m_domain': r['thalweg_50m_domain'],
            'thalweg_50m_subtype': r['thalweg_50m_subtype'],
            'changed': (r['baseline_800m_domain'] != r['thalweg_50m_domain'])
        })

df_hoa = pd.DataFrame(held_out_audit)
df_hoa.to_csv('outputs/tables/held_out_17_features_thalweg_continuity_changes.csv', index=False)
print(df_hoa[['oid', 'area_ha', 'baseline_800m_domain', 'baseline_800m_subtype', 'thalweg_50m_domain', 'thalweg_50m_subtype', 'changed']])

print("\n=== THALWEG CONTINUITY EXECUTION COMPLETE ===", flush=True)
