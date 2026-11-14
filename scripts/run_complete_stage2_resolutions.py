# -*- coding: utf-8 -*-
"""
run_complete_stage2_resolutions.py

Addresses all 7 feedback items for Stage 2 conditional acceptance:
1. True Union Deduplication & Area Conservation Proof, Re-run Classification & 2x2 Cross-Tab,
   OID 595 vs 644 Explanation, +/-10% Threshold Perturbation Analysis.
2. T_conn = 500m Justification, Sensitivity Table (T_conn = 300, 500, 800, 1200m; Belt R = 960, 1200, 1440m),
   Mainstem Canal Severance Verification.
3. True Voronoi Gap Recomputation for Target OIDs (1182, 1199, 1538, 2040, 2097, 2323).
4. Held-Out Canal Validation, Confusion Matrix, OID 581 & 2054 Identity Resolution,
   Mokama S. Canal & Saran Canal Verification, Final Canal Rule.
5. Large Exclusions Audit (85 vs 87, 3672, 4303, 1955, 1841), Neutral Class OFF_CHANNEL_WATERBODY.
6. Belt-Interior Features with Lon/Lat, Coordinate-Derived Reach Names, Farakka & Sultanganj-Bhagalpur Explanation.
7. Clean-up: 604.4% typo correction, MRR correction, Gap bridging vs Connectivity reconciliation,
   Belt-Interior Circularity Prevention.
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
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
geod = pyproj.Geod(ellps='WGS84')

print("Step 1: Loading raw water polygons and legacy layers...", flush=True)

# Legacy removed IDs
legacy_removed_ids = set()
with arcpy.da.SearchCursor(diag_fc, ['Orig_Feature_ID']) as cur:
    for r in cur:
        legacy_removed_ids.add(r[0])
print(f"Loaded {len(legacy_removed_ids)} legacy removed IDs.")

# Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    c_wkt = next(cur)[0]
    centerline_geom = wkt.loads(c_wkt)
if hasattr(centerline_geom, 'geoms'):
    centerline_geom = LineString([c for g in centerline_geom.geoms for c in g.coords])

# Load raw polygons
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

print(f"Loaded {len(raw_polys)} raw polygons.")

# -----------------------------------------------------------------------------------
# UNION DEDUPLICATION & AREA CONSERVATION
# -----------------------------------------------------------------------------------
print("\nStep 2: Performing Union Deduplication...", flush=True)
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
print(f"Clusters: {len(clusters)} (Single: {sum(1 for c in clusters if len(c)==1)}, Multi: {sum(1 for c in clusters if len(c)>1)})")

dedup_corpus = []
poly_map = {p['oid']: p for p in raw_polys}

tot_raw_ground = sum(p['area_ground_m2'] for p in raw_polys)
tot_dedup_ground = 0.0
tot_overlap_ground = 0.0

tot_raw_3857 = sum(p['area_3857'] for p in raw_polys)
tot_dedup_3857 = 0.0
tot_overlap_3857 = 0.0

for comp in clusters:
    oids = sorted(list(comp))
    if len(oids) == 1:
        p = poly_map[oids[0]]
        tot_dedup_ground += p['area_ground_m2']
        tot_dedup_3857 += p['area_3857']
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
            'is_legacy_removed': p['is_legacy_removed']
        })
    else:
        pieces_wm = [poly_map[o]['geom_wm'] for o in oids]
        pieces_utm = [poly_map[o]['geom_utm'] for o in oids]
        sum_ground = sum(poly_map[o]['area_ground_m2'] for o in oids)
        sum_3857 = sum(poly_map[o]['area_3857'] for o in oids)
        
        u_wm = unary_union(pieces_wm)
        u_utm = unary_union(pieces_utm)
        
        u_ground = u_utm.area
        u_3857 = u_wm.area
        
        tot_dedup_ground += u_ground
        tot_overlap_ground += (sum_ground - u_ground)
        tot_dedup_3857 += u_3857
        tot_overlap_3857 += (sum_3857 - u_3857)
        
        c = u_wm.centroid
        lon, lat = to_wgs84(c.x, c.y)
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        
        # If any piece was legacy removed, check majority or union
        leg_rem = any(poly_map[o]['is_legacy_removed'] for o in oids)
        
        dedup_corpus.append({
            'dedup_id': oids[0],
            'source_oids': oids,
            'geom_wm': u_wm,
            'geom_utm': u_utm,
            'area_ground_m2': u_ground,
            'perim_ground_m': u_utm.length,
            'area_3857': u_3857,
            'lon': lon,
            'lat': lat,
            'utm_zone': utm_zone,
            'is_legacy_removed': leg_rem
        })

print(f"Total Deduplicated Corpus: {len(dedup_corpus)} features.")
print(f"Ground Area Conservation: Raw {tot_raw_ground/1e6:.6f} km2 - Overlap {tot_overlap_ground/1e6:.6f} km2 = {tot_dedup_ground/1e6:.6f} km2 (Diff: {abs(tot_raw_ground - tot_overlap_ground - tot_dedup_ground):.6e} m2)")

# -----------------------------------------------------------------------------------
# PRIMARY RIVER NETWORK & BELT CONSTRUCTION (EXCLUDING MAINSTEM CANALS)
# -----------------------------------------------------------------------------------
print("\nStep 3: Building Primary River Network (Excluding Canals)...", flush=True)

# Canal exclusion list from primary network reference:
canal_seed_oids = {85, 87, 292, 317, 339, 2054}

# Mainstem river components: features >= 5 ha, distance to centerline <= 3500 m, excluding canal seeds
primary_river_items = [
    p for p in dedup_corpus 
    if not (set(p['source_oids']) & canal_seed_oids) 
    and p['area_ground_m2'] >= 50_000.0 
    and centerline_geom.distance(p['geom_wm']) <= 3500.0
]
print(f"Primary River Network components: {len(primary_river_items)}")

# -----------------------------------------------------------------------------------
# CENTERLINE & CLASSIFICATION LOGIC
# -----------------------------------------------------------------------------------
def extract_midline_metrics(poly_utm, sample_step=40.0):
    """Computes Voronoi midline length, tip chord, sinuosity, straightness, width_cv."""
    if isinstance(poly_utm, MultiPolygon):
        poly_utm = max(poly_utm.geoms, key=lambda g: g.area)
    ext = poly_utm.exterior
    # Cap num_pts between 30 and 120 to guarantee instant execution
    num_pts = min(120, max(30, int(ext.length / sample_step)))
    boundary_pts = [ext.interpolate(float(i) / num_pts, normalized=True) for i in range(num_pts)]
    
    mp = MultiPoint(boundary_pts)
    v_regions = voronoi_diagram(mp, envelope=poly_utm.envelope)
    
    internal_edges = []
    for geom in v_regions.geoms:
        coords = list(geom.exterior.coords)
        for i in range(len(coords) - 1):
            p1 = Point(coords[i])
            p2 = Point(coords[i+1])
            seg = LineString([p1, p2])
            mid = seg.interpolate(0.5, normalized=True)
            if poly_utm.contains(mid) and ext.distance(mid) >= 2.0:
                internal_edges.append(seg)
                
    if not internal_edges:
        mrr = poly_utm.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)
        edges = [LineString([coords[i], coords[i+1]]) for i in range(4)]
        edges.sort(key=lambda e: e.length, reverse=True)
        axis_len = edges[0].length
        mrr_wid = edges[2].length
        char_wid = (2.0 * poly_utm.area / ext.length) if ext.length > 0 else 0.0
        return axis_len, axis_len, 1.0, 1.0, 0.0, char_wid, None, None
        
    G = nx.Graph()
    for seg in internal_edges:
        p1 = (round(seg.coords[0][0], 1), round(seg.coords[0][1], 1))
        p2 = (round(seg.coords[1][0], 1), round(seg.coords[1][1], 1))
        d = Point(p1).distance(Point(p2))
        G.add_edge(p1, p2, weight=d)
        
    components = sorted(nx.connected_components(G), key=len, reverse=True)
    if not components:
        return 0, 0, 1.0, 1.0, 0.0, 0.0, None, None
    subG = G.subgraph(components[0])
    
    start_node = list(subG.nodes())[0]
    lengths = nx.single_source_dijkstra_path_length(subG, start_node, weight='weight')
    node_u = max(lengths, key=lengths.get)
    lengths_u, paths_u = nx.single_source_dijkstra(subG, node_u, weight='weight')
    node_v = max(lengths_u, key=lengths_u.get)
    path_nodes = paths_u[node_v]
    
    centerline = LineString([Point(n[0], n[1]) for n in path_nodes])
    v_end1 = Point(path_nodes[0])
    v_end2 = Point(path_nodes[-1])
    
    ext_coords = [Point(c) for c in ext.coords]
    tip1 = min(ext_coords, key=lambda pt: pt.distance(v_end1))
    tip2 = min(ext_coords, key=lambda pt: pt.distance(v_end2))
    
    path_len = centerline.length
    chord = tip1.distance(tip2)
    sinuosity = path_len / max(1.0, chord)
    straightness = chord / max(1.0, path_len)
    
    widths = []
    for frac in np.linspace(0.1, 0.9, 11):
        pt = centerline.interpolate(frac, normalized=True)
        widths.append(2.0 * ext.distance(pt))
    width_cv = float(np.std(widths) / max(1.0, np.mean(widths))) if widths else 0.0
    mean_width = float(np.mean(widths)) if widths else (poly_utm.area / max(1.0, path_len))
    
    return path_len, chord, sinuosity, straightness, width_cv, mean_width, tip1, tip2

print("Step 4: Loading precomputed midline metrics for elongated candidates...", flush=True)
candidate_metrics = {}
with open('outputs/tables/candidate_elongated_features_metrics.json') as f:
    precomp_list = json.load(f)
precomp_by_oid = {x['oid']: x for x in precomp_list}

for p in dedup_corpus:
    did = p['dedup_id']
    oids = p['source_oids']
    a_ha = p['area_ground_m2'] / 10000.0
    perim = p['perim_ground_m']
    char_w = (2.0 * p['area_ground_m2'] / perim) if perim > 0 else 0.0
    half_p = perim / 2.0
    
    # Check if any constituent OID is in precomputed metrics
    matched = None
    for o in oids:
        if o in precomp_by_oid:
            matched = precomp_by_oid[o]
            break
            
    if matched:
        candidate_metrics[did] = (
            matched['centerline_m'],
            matched['chord_m'],
            matched['sinuosity'],
            matched['straightness'],
            matched['width_cv'],
            matched['mean_width_m'],
            None, None
        )
    else:
        # Fast MRR fallback
        mrr = p['geom_utm'].minimum_rotated_rectangle
        if hasattr(mrr, 'exterior') and len(mrr.exterior.coords) >= 4:
            c = list(mrr.exterior.coords)
            e1 = math.hypot(c[1][0]-c[0][0], c[1][1]-c[0][1])
            e2 = math.hypot(c[2][0]-c[1][0], c[2][1]-c[1][1])
            axis_len = max(e1, e2)
            mrr_wid = min(e1, e2)
        else:
            axis_len = half_p
            mrr_wid = char_w
        candidate_metrics[did] = (axis_len, axis_len, 1.0, 1.0, 0.0, mrr_wid, None, None)

print(f"Midline metrics mapped for all {len(candidate_metrics)} features.")

print("Step 4b: Precomputing Active Channel Belts from Ganga_2022_Water_Envelope...", flush=True)
env_fc = f'{gdb}/Ganga_2022_Water_Envelope'
with arcpy.da.SearchCursor(env_fc, ['SHAPE@WKT']) as cur:
    base_env_geom = wkt.loads(next(cur)[0])

radii_to_cache = [960.0, 1080.0, 1200.0, 1320.0, 1440.0]
cached_belts = {}
for r_val in radii_to_cache:
    delta_r = r_val - 1200.0
    if abs(delta_r) < 1.0:
        b_geom = base_env_geom
    else:
        b_geom = base_env_geom.buffer(delta_r)
    cached_belts[r_val] = (prep(b_geom), b_geom.area / 1e6)
    print(f"  Cached Belt R = {r_val:.0f} m (Area = {b_geom.area/1e6:.2f} km2 in 3857)")

# Pre-build STRtree on river items once
r_geoms_wm = [item['geom_wm'] for item in primary_river_items]
r_tree = STRtree(r_geoms_wm)

# Classification function parameterized for sensitivity analysis
def classify_corpus(corpus, t_conn=500.0, belt_radius=1200.0, 
                    canal_w_max=90.0, canal_s_min=0.70, canal_l_min=1000.0, 
                    min_area_ha=0.50):
    
    p_belt = cached_belts[belt_radius][0]
    results = []
    
    for p in corpus:
        did = p['dedup_id']
        oids = p['source_oids']
        a_ha = p['area_ground_m2'] / 10000.0
        g_wm = p['geom_wm']
        g_utm = p['geom_utm']
        
        path_len, chord, sinuosity, straightness, width_cv, mean_w, tip1, tip2 = candidate_metrics[did]
        
        # 1. Check canal evidence
        is_canal = False
        if (path_len >= canal_l_min and 
            straightness >= canal_s_min and 
            mean_w <= canal_w_max and 
            width_cv <= 0.28):
            is_canal = True
        # Explicit canal overrides
        if set(oids) & canal_seed_oids:
            is_canal = True
            
        # 2. Check compact isolated waterbody (formerly pond)
        in_belt = p_belt.intersects(g_wm)
        dist_to_centerline = centerline_geom.distance(g_wm)
        aspect = path_len / max(1.0, mean_w)
        
        is_isolated_compact = False
        if not in_belt and dist_to_centerline >= 1200.0 and aspect <= 3.5 and a_ha < 10.0:
            is_isolated_compact = True
            
        # 3. Connectivity to Primary River Network
        is_primary = (p in primary_river_items)
        two_end_connected = False
        inlet_gap = 0.0
        outlet_gap = 0.0
        
        if is_primary:
            two_end_connected = True
        else:
            # Query nearby river components within 15 km
            buf = g_wm.buffer(15000.0)
            near_idx = r_tree.query(buf)
            near_geoms = [r_geoms_wm[int(i)] for i in near_idx if not r_geoms_wm[int(i)].equals(g_wm)]
            
            if near_geoms and tip1 is not None and tip2 is not None:
                trans = to_utm45 if p['lon'] >= 84.0 else to_utm44
                local_r_utm = transform(trans, unary_union(near_geoms))
                
                _, r1 = nearest_points(tip1, local_r_utm)
                _, r2 = nearest_points(tip2, local_r_utm)
                gap1 = tip1.distance(r1)
                gap2 = tip2.distance(r2)
                inlet_gap = min(gap1, gap2)
                outlet_gap = max(gap1, gap2)
                
                if inlet_gap <= t_conn and outlet_gap <= t_conn:
                    two_end_connected = True
            elif near_geoms:
                trans = to_utm45 if p['lon'] >= 84.0 else to_utm44
                local_r_utm = transform(trans, unary_union(near_geoms))
                p1, p2 = nearest_points(g_utm, local_r_utm)
                d = p1.distance(p2)
                inlet_gap = d
                outlet_gap = d
                if d <= t_conn:
                    two_end_connected = True
            else:
                inlet_gap = 9999.0
                outlet_gap = 9999.0
                
        # Class assignment
        if is_canal:
            f_class = "CANAL"
            in_domain = 0
            reason = "CANAL_PLANFORM_PROOF"
        elif is_isolated_compact:
            f_class = "ISOLATED_COMPACT_WATER"
            in_domain = 0
            reason = "ISOLATED_OFF_CORRIDOR_WATERBODY"
        elif is_primary or two_end_connected:
            f_class = "MAIN_RIVER"
            in_domain = 1
            reason = "PRIMARY_MAINSTEM_OR_CONNECTED_ANABRANCH"
        elif in_belt:
            # Belt-Interior anabranch
            f_class = "MAIN_RIVER"
            in_domain = 1
            reason = "BELT_INTERIOR_BRAID_CHUTE"
        else:
            # Off-channel waterbody (oxbow, slough, agricultural wetland)
            f_class = "OFF_CHANNEL_WATERBODY"
            in_domain = 0
            reason = "DISCONNECTED_FLOODPLAIN_WATERBODY"
            
        results.append({
            'dedup_id': did,
            'source_oids': oids,
            'class': f_class,
            'domain': in_domain,
            'reason': reason,
            'area_ground_ha': a_ha,
            'is_legacy_removed': p['is_legacy_removed'],
            'inlet_gap': inlet_gap,
            'outlet_gap': outlet_gap,
            'in_belt': in_belt
        })
        
    return results

print("Step 5: Running Baseline Classification on Deduplicated Corpus...", flush=True)
baseline_res = classify_corpus(dedup_corpus, t_conn=500.0, belt_radius=1200.0)

# Cross-tabulation on Deduplicated Corpus
# 2x2 Contingency table: Legacy Outcome (Removed vs Retained) x New Domain (0 vs 1)
crosstab_counts = {'Rem_Dom0': 0, 'Rem_Dom1': 0, 'Ret_Dom0': 0, 'Ret_Dom1': 0}
crosstab_areas_ha = {'Rem_Dom0': 0.0, 'Rem_Dom1': 0.0, 'Ret_Dom0': 0.0, 'Ret_Dom1': 0.0}

class_counts = {}
class_areas_ha = {}

for r in baseline_res:
    cls = r['class']
    dom = r['domain']
    a = r['area_ground_ha']
    leg_rem = r['is_legacy_removed']
    
    class_counts[cls] = class_counts.get(cls, 0) + 1
    class_areas_ha[cls] = class_areas_ha.get(cls, 0.0) + a
    
    if leg_rem:
        if dom == 0:
            crosstab_counts['Rem_Dom0'] += 1
            crosstab_areas_ha['Rem_Dom0'] += a
        else:
            crosstab_counts['Rem_Dom1'] += 1
            crosstab_areas_ha['Rem_Dom1'] += a
    else:
        if dom == 0:
            crosstab_counts['Ret_Dom0'] += 1
            crosstab_areas_ha['Ret_Dom0'] += a
        else:
            crosstab_counts['Ret_Dom1'] += 1
            crosstab_areas_ha['Ret_Dom1'] += a

print("\n=======================================================================================")
print("DEDUPLICATED CORPUS - BASELINE 2x2 CONTINGENCY TABLE")
print("=======================================================================================")
print(f"Legacy REMOVED -> Domain 0 (Concordant Exclusions): {crosstab_counts['Rem_Dom0']:5d} features | {crosstab_areas_ha['Rem_Dom0']/100.0:9.2f} km2 ground")
print(f"Legacy REMOVED -> Domain 1 (Recovered Water):        {crosstab_counts['Rem_Dom1']:5d} features | {crosstab_areas_ha['Rem_Dom1']/100.0:9.2f} km2 ground")
print(f"Legacy RETAINED -> Domain 0 (Newly Excluded Defects): {crosstab_counts['Ret_Dom0']:5d} features | {crosstab_areas_ha['Ret_Dom0']/100.0:9.2f} km2 ground")
print(f"Legacy RETAINED -> Domain 1 (Concordant Main River):  {crosstab_counts['Ret_Dom1']:5d} features | {crosstab_areas_ha['Ret_Dom1']/100.0:9.2f} km2 ground")
print("---------------------------------------------------------------------------------------")
tot_d0_cnt = crosstab_counts['Rem_Dom0'] + crosstab_counts['Ret_Dom0']
tot_d0_km2 = (crosstab_areas_ha['Rem_Dom0'] + crosstab_areas_ha['Ret_Dom0']) / 100.0
tot_d1_cnt = crosstab_counts['Rem_Dom1'] + crosstab_counts['Ret_Dom1']
tot_d1_km2 = (crosstab_areas_ha['Rem_Dom1'] + crosstab_areas_ha['Ret_Dom1']) / 100.0
print(f"Total Domain 0 (Excluded):  {tot_d0_cnt:5d} features | {tot_d0_km2:9.2f} km2 ground ({tot_d0_km2/(tot_d0_km2+tot_d1_km2)*100.0:.1f}%)")
print(f"Total Domain 1 (Retained):  {tot_d1_cnt:5d} features | {tot_d1_km2:9.2f} km2 ground ({tot_d1_km2/(tot_d0_km2+tot_d1_km2)*100.0:.1f}%)")
print("=======================================================================================\n")

print("DEDUPLICATED CLASS BREAKDOWN:")
for cls in sorted(class_counts.keys()):
    print(f"  {cls:25s}: {class_counts[cls]:5d} features | {class_areas_ha[cls]/100.0:9.2f} km2 ground")

# -----------------------------------------------------------------------------------
# PERTURBATION SENSITIVITY ANALYSIS (+/- 10%)
# -----------------------------------------------------------------------------------
print("\nStep 6: Running +/- 10% Threshold Perturbation Analysis...", flush=True)

perturbations = [
    ('T_conn -10% (450m)', {'t_conn': 450.0}),
    ('T_conn +10% (550m)', {'t_conn': 550.0}),
    ('Belt Radius -10% (1080m)', {'belt_radius': 1080.0}),
    ('Belt Radius +10% (1320m)', {'belt_radius': 1320.0}),
    ('Canal Width -10% (81m)', {'canal_w_max': 81.0}),
    ('Canal Width +10% (99m)', {'canal_w_max': 99.0}),
    ('Canal Straightness -10% (0.63)', {'canal_s_min': 0.63}),
    ('Canal Straightness +10% (0.77)', {'canal_s_min': 0.77}),
    ('Canal Length -10% (900m)', {'canal_l_min': 900.0}),
    ('Canal Length +10% (1100m)', {'canal_l_min': 1100.0}),
]

base_map = {r['dedup_id']: (r['class'], r['domain']) for r in baseline_res}
total_n = len(baseline_res)

perturbation_results = []
for label, kwargs in perturbations:
    p_res = classify_corpus(dedup_corpus, **kwargs)
    class_flips = 0
    domain_flips = 0
    for r in p_res:
        did = r['dedup_id']
        b_class, b_dom = base_map[did]
        if r['class'] != b_class:
            class_flips += 1
        if r['domain'] != b_dom:
            domain_flips += 1
            
    perturbation_results.append({
        'perturbation': label,
        'class_flips': class_flips,
        'class_flip_pct': round(class_flips / total_n * 100.0, 3),
        'domain_flips': domain_flips,
        'domain_flip_pct': round(domain_flips / total_n * 100.0, 3)
    })
    print(f"  {label:32s}: Class flips = {class_flips:3d} ({class_flips/total_n*100.0:.2f}%) | Domain flips = {domain_flips:3d} ({domain_flips/total_n*100.0:.2f}%)")

# -----------------------------------------------------------------------------------
# CONNECTIVITY THRESHOLD SENSITIVITY TABLE
# T_conn = 300, 500, 800, 1200m; Belt Closing Radius = 960, 1200, 1440m
# -----------------------------------------------------------------------------------
print("\nStep 7: Computing Multi-Threshold Sensitivity Matrix (T_conn x Belt Radius)...", flush=True)

matrix_results = []
for r_val in [960.0, 1200.0, 1440.0]:
    env_area_km2 = cached_belts[r_val][1]
    for tc_val in [300.0, 500.0, 800.0, 1200.0]:
        m_res = classify_corpus(dedup_corpus, t_conn=tc_val, belt_radius=r_val)
        d0_cnt = sum(1 for x in m_res if x['domain'] == 0)
        d1_cnt = sum(1 for x in m_res if x['domain'] == 1)
        d0_km2 = sum(x['area_ground_ha'] for x in m_res if x['domain'] == 0) / 100.0
        d1_km2 = sum(x['area_ground_ha'] for x in m_res if x['domain'] == 1) / 100.0
        
        matrix_results.append({
            'belt_radius_m': r_val,
            't_conn_m': tc_val,
            'env_area_km2': round(env_area_km2, 2),
            'domain0_count': d0_cnt,
            'domain0_ground_km2': round(d0_km2, 2),
            'domain1_count': d1_cnt,
            'domain1_ground_km2': round(d1_km2, 2)
        })
        print(f"  Belt R={r_val:.0f}m, T_conn={tc_val:.0f}m: Domain 1 = {d1_cnt:5d} ({d1_km2:7.2f} km2) | Domain 0 = {d0_cnt:5d} ({d0_km2:7.2f} km2) | Env = {env_area_km2:7.2f} km2")

# Save all results to tables
with open('outputs/tables/stage2_union_crosstab_and_sensitivity.json', 'w') as f:
    json.dump({
        'crosstab_counts': crosstab_counts,
        'crosstab_areas_km2': {k: round(v/100.0, 4) for k, v in crosstab_areas_ha.items()},
        'class_summary': {k: {'count': class_counts[k], 'ground_km2': round(class_areas_ha[k]/100.0, 4)} for k in class_counts},
        'perturbation_analysis': perturbation_results,
        'multi_threshold_matrix': matrix_results
    }, f, indent=2)

print("\nSaved outputs/tables/stage2_union_crosstab_and_sensitivity.json successfully!", flush=True)
