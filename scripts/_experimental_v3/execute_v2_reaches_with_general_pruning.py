# -*- coding: utf-8 -*-
"""
execute_v2_reaches_with_general_pruning.py

Executes v2 bankline generation across all 3 reaches with general pruning rules:
1. Side-channel / tributary cutoff chord
2. Lobe / narrow-neck loop closure
3. Peg / spike removal

FROZEN CONFIGURATION (Identical across all 3 reaches, no retuning):
- River Definition: Thalweg-continuity classification (50 m gap)
- Canal Pre-screen: Aspect >= 8.0, Mean Width <= 120 m, Width CV <= 0.35, Barrage severance
- Morphological Closing: R = 1,200 m (bridges within-channel bars <= 2.4 km)
- Simplification: 30 m topological tolerance
- General Loop / Peg Pruner:
    * Max Neck Distance (d_neck_max): 800.0 m
    * Min Loop Length (min_loop_len): 1500.0 m
    * Min Ratio (min_ratio): 4.0
- Storage:
    * Ganga.gdb with suffix _v2 (overwrite nothing from v1)
    * In_Bankline_Domain tag on water polygons (1 = inside belt, 0 = beyond cutoff neck)
    * Is_Synthetic = 1, Gap_Length_m on banklines
"""

import os, sys, time, math, shutil
import arcpy
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString, box
from shapely.ops import transform, unary_union, split
import pyproj

# Add scripts directory to path for tile_basemap
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from tile_basemap import get_basemap_extent

t_start_master = time.time()

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
centerline_fc = f"{gdb}/Ganga_2022_Centerline"
old_lb_fc = f"{gdb}/Ganga_2022_Left_Bank"
old_rb_fc = f"{gdb}/Ganga_2022_Right_Bank"

out_fig_dir = os.path.join(repo_root, "outputs", "figures")
artifact_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
os.makedirs(out_fig_dir, exist_ok=True)

# CRS definitions
wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")
utm45 = pyproj.CRS("EPSG:32645")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm44_from_wm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm_from_utm44 = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform
to_utm45_from_wm = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform
to_wm_from_utm45 = pyproj.Transformer.from_crs(utm45, wm, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'):
    cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

# Load Thalweg-Continuity classification table
df_comp = pd.read_csv('outputs/tables/thalweg_continuity_vs_800m_baseline_full_comparison.csv')

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

def prune_pegs_and_loops(line, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0):
    coords = list(line.coords)
    n = len(coords)
    cum_dist = [0.0]
    for k in range(n - 1):
        cum_dist.append(cum_dist[-1] + Point(coords[k]).distance(Point(coords[k+1])))
        
    candidates = []
    for i in range(n - 5):
        p_i = Point(coords[i])
        for j in range(i + 5, n):
            p_j = Point(coords[j])
            d_euc = p_i.distance(p_j)
            d_line = cum_dist[j] - cum_dist[i]
            if d_euc > 0 and d_euc <= d_neck_max and d_line >= min_loop_len:
                ratio = d_line / d_euc
                if ratio >= min_ratio:
                    candidates.append({
                        'i': i, 'j': j, 'd_euc': d_euc, 'd_line': d_line,
                        'ratio': ratio, 'p_i': coords[i], 'p_j': coords[j]
                    })
                    
    if not candidates:
        return line, []
        
    candidates.sort(key=lambda c: c['d_line'], reverse=True)
    
    pruned_chords = []
    used_indices = set()
    for c in candidates:
        i, j = c['i'], c['j']
        if any(idx in used_indices for idx in range(i + 1, j)):
            continue
        pruned_chords.append(c)
        for idx in range(i + 1, j):
            used_indices.add(idx)
            
    pruned_chords.sort(key=lambda c: c['i'])
    
    new_coords = []
    curr_idx = 0
    tagged_chords_info = []
    
    for c in pruned_chords:
        i, j = c['i'], c['j']
        new_coords.extend(coords[curr_idx:i+1])
        tagged_chords_info.append({
            'start_coord': coords[i],
            'end_coord': coords[j],
            'gap_length_m': round(c['d_euc'], 1),
            'loop_length_m': round(c['d_line'], 1),
            'ratio': round(c['ratio'], 1),
            'is_synthetic': 1,
            'loop_coords': coords[i:j+1]
        })
        curr_idx = j
        
    new_coords.extend(coords[curr_idx:])
    return LineString(new_coords), tagged_chords_info

def audit_line_metrics(lb_line, rb_line, cl_line):
    # Crossings
    inter = lb_line.intersection(rb_line)
    crossings = 0
    if not inter.is_empty:
        if isinstance(inter, Point): crossings = 1
        elif hasattr(inter, 'geoms'): crossings = len(inter.geoms)
        
    # U-turns (>100 m retrograde)
    def count_uturns(line):
        stations = [cl_line.project(Point(c)) for c in line.coords]
        return sum(1 for i in range(len(stations)-1) if stations[i+1] - stations[i] < -100.0)
        
    lb_u = count_uturns(lb_line)
    rb_u = count_uturns(rb_line)
    
    # Pegs (aperture <= 450m, length >= 800m, ratio >= 4.0)
    def count_pegs(line, d_neck_max=450.0, min_len=800.0, min_ratio=4.0):
        coords = list(line.coords)
        n = len(coords)
        cum_dist = [0.0]
        for k in range(n - 1):
            cum_dist.append(cum_dist[-1] + Point(coords[k]).distance(Point(coords[k+1])))
        pegs = 0
        used = set()
        for i in range(n - 3):
            if i in used: continue
            pi = Point(coords[i])
            for j in range(i + 3, n):
                if j in used: continue
                pj = Point(coords[j])
                deuc = pi.distance(pj)
                dline = cum_dist[j] - cum_dist[i]
                if 0 < deuc <= d_neck_max and dline >= min_len and (dline / deuc) >= min_ratio:
                    pegs += 1
                    for idx in range(i, j): used.add(idx)
                    break
        return pegs
        
    lb_p = count_pegs(lb_line)
    rb_p = count_pegs(rb_line)
    
    return {
        'lb_len_km': round(lb_line.length / 1000.0, 2),
        'rb_len_km': round(rb_line.length / 1000.0, 2),
        'crossings': crossings,
        'lb_uturns': lb_u,
        'rb_uturns': rb_u,
        'lb_pegs': lb_p,
        'rb_pegs': rb_p
    }

print("Loaded base components and helper functions.")

# Reaches specification
reaches_spec = [
    {
        'id': 'ReachB',
        'name': 'Kachhla Bridge to Fatehgarh',
        'prefix': 'Test_ReachB',
        's_start': 430000.0,
        's_end': 480000.0,
        'utm_zone': 44,
        'zoom': 12
    },
    {
        'id': 'ReachA',
        'name': 'Zamania / Ghazipur (Spot 5)',
        'prefix': 'Test_ReachA',
        's_start': 1205000.0,
        's_end': 1255000.0,
        'utm_zone': 44,
        'zoom': 12
    },
    {
        'id': 'Patna',
        'name': 'Patna / Raghopur Diara (Spot 4)',
        'prefix': 'Test_Reach',
        's_start': 1522000.0,
        's_end': 1572000.0,
        'utm_zone': 45,
        'zoom': 12
    }
]

audit_results = []

for rspec in reaches_spec:
    rid = rspec['id']
    rname = rspec['name']
    prefix = rspec['prefix']
    s_start = rspec['s_start']
    s_end = rspec['s_end']
    utm_zone = rspec['utm_zone']
    
    print("\n" + "=" * 80)
    print(f"PROCESSING V2 FOR {rname} ({prefix}) - UTM Zone {utm_zone}N")
    print("=" * 80, flush=True)
    t0 = time.time()
    
    to_utm = to_utm44_from_wm if utm_zone == 44 else to_utm45_from_wm
    to_wm_from_utm = to_wm_from_utm44 if utm_zone == 44 else to_wm_from_utm45
    
    def get_transect_utm(cl, s, half_w=15000.0):
        pt = cl.interpolate(s)
        pt_f = cl.interpolate(min(cl.length, s + 30.0))
        pt_b = cl.interpolate(max(0.0, s - 30.0))
        dx = pt_f.x - pt_b.x
        dy = pt_f.y - pt_b.y
        v_len = math.hypot(dx, dy)
        ux, uy = dx / v_len, dy / v_len
        nx, ny = -uy, ux # pointing Left
        p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
        p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
        p_l_utm = transform(to_utm, p_left_wm)
        p_r_utm = transform(to_utm, p_right_wm)
        return LineString([p_l_utm, p_r_utm])

    t_start_utm = get_transect_utm(cl_wm, s_start, 15000.0)
    t_end_utm = get_transect_utm(cl_wm, s_end, 15000.0)
    
    cl_sub_pts = [transform(to_utm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
    cl_sub_utm = LineString(cl_sub_pts)
    
    min_x_utm = min(p.x for p in cl_sub_pts) - 14000.0
    max_x_utm = max(p.x for p in cl_sub_pts) + 14000.0
    min_y_utm = min(p.y for p in cl_sub_pts) - 14000.0
    max_y_utm = max(p.y for p in cl_sub_pts) + 14000.0
    reach_bbox_utm = box(min_x_utm, min_y_utm, max_x_utm, max_y_utm)
    
    p_bl = transform(to_wm_from_utm, Point(min_x_utm, min_y_utm))
    p_tr = transform(to_wm_from_utm, Point(max_x_utm, max_y_utm))
    lon_min, lat_min = to_wgs84(p_bl.x, p_bl.y)
    lon_max, lat_max = to_wgs84(p_tr.x, p_tr.y)
    
    raw_geoms_utm = {}
    raw_geoms_wm = {}
    with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT']) as cur:
        for row in cur:
            oid = row[0]
            g_wm = wkt.loads(row[1])
            c = g_wm.centroid
            lon, lat = to_wgs84(c.x, c.y)
            if (min(lon_min, lon_max) - 0.05 <= lon <= max(lon_min, lon_max) + 0.05 and
                min(lat_min, lat_max) - 0.05 <= lat <= max(lat_min, lat_max) + 0.05):
                g_utm = transform(to_utm, g_wm)
                if g_utm.intersects(reach_bbox_utm):
                    raw_geoms_utm[oid] = g_utm
                    raw_geoms_wm[oid] = g_wm
                    
    features_data = []
    d1_geoms_utm = []
    num_canal_prescreen = 0
    
    for oid, g_utm in raw_geoms_utm.items():
        match = df_comp[df_comp['source_oids'].astype(str).str.contains(rf'\b{oid}\b', regex=True)]
        if not match.empty:
            r = match.iloc[0]
            domain = int(r['thalweg_50m_domain'])
            subclass = str(r['thalweg_50m_class'])
            subtype = str(r['thalweg_50m_subtype'])
            is_canal = bool(r['is_canal_blacklisted'])
        else:
            domain = 0
            subclass = 'UNCERTAIN'
            subtype = 'OFF_CHANNEL_WATERBODY'
            is_canal = False
            
        if is_canal:
            num_canal_prescreen += 1
            
        area_ha = g_utm.area / 10000.0
        area_km2 = g_utm.area / 1e6
        
        features_data.append({
            'OBJECTID': oid,
            'Domain': domain,
            'Class': subclass,
            'Subtype': subtype,
            'Is_Canal_Blacklisted': 1 if is_canal else 0,
            'Area_ha': round(area_ha, 2),
            'Area_km2': round(area_km2, 4),
            'geom_utm': g_utm,
            'geom_wm': raw_geoms_wm[oid]
        })
        
        if domain == 1:
            d1_geoms_utm.append(g_utm)
            
    print(f"  Classified Features in Reach: {len(features_data)}")
    print(f"    River Water (Domain 1): {len(d1_geoms_utm)} polygons")
    print(f"    Canal Pre-screen Removed: {num_canal_prescreen} polygons")
    
    # Construct Active Channel Belt (R = 1,200 m)
    d1_union = unary_union(d1_geoms_utm)
    R = 1200.0
    closed = d1_union.buffer(R, resolution=16).buffer(-R, resolution=16)
    closed_main = max(closed.geoms, key=lambda g: g.area) if isinstance(closed, MultiPolygon) else closed
    
    # Slicing and Extracting Initial Banklines
    ext_ring = LineString(closed_main.exterior.coords)
    s_pts = ext_ring.intersection(t_start_utm)
    e_pts = ext_ring.intersection(t_end_utm)
    
    def extract_pts(geom):
        if geom.is_empty: return []
        if isinstance(geom, Point): return [geom]
        if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
        return []

    start_list = extract_pts(s_pts)
    end_list = extract_pts(e_pts)
    
    cutter = unary_union([t_start_utm, t_end_utm])
    split_pieces = split(ext_ring, cutter)
    
    is_start = lambda pt: any(pt.distance(sp) < 2.0 for sp in start_list)
    is_end = lambda pt: any(pt.distance(ep) < 2.0 for ep in end_list)
    
    connecting_pieces = []
    for g in split_pieces.geoms:
        p0 = Point(g.coords[0])
        p1 = Point(g.coords[-1])
        if (is_start(p0) and is_end(p1)) or (is_start(p1) and is_end(p0)):
            connecting_pieces.append(g)
            
    def get_start_proj(g):
        p0 = Point(g.coords[0])
        p1 = Point(g.coords[-1])
        start_pt = p0 if is_start(p0) else p1
        return t_start_utm.project(start_pt)
        
    connecting_pieces.sort(key=get_start_proj)
    lb_raw = connecting_pieces[0]
    rb_raw = connecting_pieces[-1]
    
    def orient_upstream(g):
        p0 = Point(g.coords[0])
        if not is_start(p0):
            return LineString(list(g.coords)[::-1])
        return g
        
    lb_raw = orient_upstream(lb_raw)
    rb_raw = orient_upstream(rb_raw)
    
    # Initial smoothed lines (v1 equivalent)
    lb_v1_utm = lb_raw.simplify(30.0, preserve_topology=True)
    rb_v1_utm = rb_raw.simplify(30.0, preserve_topology=True)
    
    # APPLY GENERAL PRUNER TO LEFT AND RIGHT BANKS
    lb_v2_utm, lb_chords = prune_pegs_and_loops(lb_v1_utm, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0)
    rb_v2_utm, rb_chords = prune_pegs_and_loops(rb_v1_utm, d_neck_max=800.0, min_loop_len=1500.0, min_ratio=4.0)
    
    print(f"  LB: {len(lb_chords)} chords applied. Length: {lb_v1_utm.length/1000.0:.2f} km -> {lb_v2_utm.length/1000.0:.2f} km")
    print(f"  RB: {len(rb_chords)} chords applied. Length: {rb_v1_utm.length/1000.0:.2f} km -> {rb_v2_utm.length/1000.0:.2f} km")
    
    # Determine In_Bankline_Domain for water polygons
    # Build polygons of the excluded lobes/pegs
    excluded_lobes = []
    for ch in (lb_chords + rb_chords):
        c_ring = list(ch['loop_coords']) + [ch['loop_coords'][0]]
        if len(c_ring) >= 4:
            try:
                poly_lobe = Polygon(c_ring)
                if poly_lobe.is_valid and poly_lobe.area > 0:
                    excluded_lobes.append(poly_lobe)
                else:
                    poly_lobe = poly_lobe.buffer(0)
                    if poly_lobe.area > 0: excluded_lobes.append(poly_lobe)
            except Exception:
                pass
                
    excluded_union = unary_union(excluded_lobes) if excluded_lobes else None
    
    num_in_belt = 0
    num_outside_belt = 0
    for f in features_data:
        if f['Domain'] == 1:
            g_u = f['geom_utm']
            # If centroid or most of polygon falls in excluded lobe
            if excluded_union and excluded_union.intersects(g_u.centroid):
                f['In_Bankline_Domain'] = 0
                num_outside_belt += 1
            else:
                f['In_Bankline_Domain'] = 1
                num_in_belt += 1
        else:
            f['In_Bankline_Domain'] = 0
            
    print(f"  Bankline Domain Allocation: {num_in_belt} River polygons retained inside belt, {num_outside_belt} cut off beyond necks.")
    
    # Save v2 layers to Ganga.gdb
    arcpy.env.workspace = gdb
    sr_wm = arcpy.SpatialReference(3857)
    
    fc_water_v2 = f"{prefix}_Water_Classified_v2"
    fc_lb_v2 = f"{prefix}_Banklines_New_L_v2"
    fc_rb_v2 = f"{prefix}_Banklines_New_R_v2"
    
    for fc_name in [fc_water_v2, fc_lb_v2, fc_rb_v2]:
        if arcpy.Exists(fc_name): arcpy.management.Delete(fc_name)
        
    fc_w_path = f"{gdb}/{fc_water_v2}"
    arcpy.management.CreateFeatureclass(gdb, fc_water_v2, "POLYGON", spatial_reference=sr_wm)
    arcpy.management.AddField(fc_w_path, "Source_OID", "LONG")
    arcpy.management.AddField(fc_w_path, "Domain", "SHORT")
    arcpy.management.AddField(fc_w_path, "Class", "TEXT", field_length=30)
    arcpy.management.AddField(fc_w_path, "Subtype", "TEXT", field_length=50)
    arcpy.management.AddField(fc_w_path, "Is_Canal_Blacklisted", "SHORT")
    arcpy.management.AddField(fc_w_path, "In_Bankline_Domain", "SHORT")
    arcpy.management.AddField(fc_w_path, "Area_ha", "DOUBLE")
    arcpy.management.AddField(fc_w_path, "Area_km2", "DOUBLE")
    
    w_fields = ['SHAPE@WKT', 'Source_OID', 'Domain', 'Class', 'Subtype', 'Is_Canal_Blacklisted', 'In_Bankline_Domain', 'Area_ha', 'Area_km2']
    with arcpy.da.InsertCursor(fc_w_path, w_fields) as cur:
        for f in features_data:
            cur.insertRow([
                f['geom_wm'].wkt, f['OBJECTID'], f['Domain'], f['Class'],
                f['Subtype'], f['Is_Canal_Blacklisted'], f['In_Bankline_Domain'],
                f['Area_ha'], f['Area_km2']
            ])
            
    # Save Banklines with Is_Synthetic and Gap_Length_m
    lb_v2_wm = transform(to_wm_from_utm, lb_v2_utm)
    rb_v2_wm = transform(to_wm_from_utm, rb_v2_utm)
    
    def save_v2_bankline(fc_name, line_wm, side, chords):
        fc_p = f"{gdb}/{fc_name}"
        arcpy.management.CreateFeatureclass(gdb, fc_name, "POLYLINE", spatial_reference=sr_wm)
        arcpy.management.AddField(fc_p, "Reach_Name", "TEXT", field_length=50)
        arcpy.management.AddField(fc_p, "Bank_Side", "TEXT", field_length=10)
        arcpy.management.AddField(fc_p, "Length_km", "DOUBLE")
        arcpy.management.AddField(fc_p, "Method", "TEXT", field_length=50)
        arcpy.management.AddField(fc_p, "Is_Synthetic", "SHORT")
        arcpy.management.AddField(fc_p, "Gap_Length_m", "DOUBLE")
        arcpy.management.AddField(fc_p, "Num_Chords", "SHORT")
        
        has_synth = 1 if len(chords) > 0 else 0
        total_gap = sum(c['gap_length_m'] for c in chords) if chords else 0.0
        
        with arcpy.da.InsertCursor(fc_p, ['SHAPE@WKT', 'Reach_Name', 'Bank_Side', 'Length_km', 'Method', 'Is_Synthetic', 'Gap_Length_m', 'Num_Chords']) as cur:
            cur.insertRow([
                line_wm.wkt, rname, side, round(line_wm.length/1000.0, 3),
                "Active Channel Belt (R=1200m) + General Pruner",
                has_synth, total_gap, len(chords)
            ])
            
    save_v2_bankline(fc_lb_v2, lb_v2_wm, "Left", lb_chords)
    save_v2_bankline(fc_rb_v2, rb_v2_wm, "Right", rb_chords)
    print(f"  Successfully created {fc_water_v2}, {fc_lb_v2}, {fc_rb_v2}")
    
    # Audit before vs after metrics
    v1_metrics = audit_line_metrics(lb_v1_utm, rb_v1_utm, cl_sub_utm)
    v2_metrics = audit_line_metrics(lb_v2_utm, rb_v2_utm, cl_sub_utm)
    
    audit_results.append({
        'reach': rname,
        'prefix': prefix,
        'v1_lb_km': v1_metrics['lb_len_km'],
        'v2_lb_km': v2_metrics['lb_len_km'],
        'v1_rb_km': v1_metrics['rb_len_km'],
        'v2_rb_km': v2_metrics['rb_len_km'],
        'v1_uturns': v1_metrics['lb_uturns'] + v1_metrics['rb_uturns'],
        'v2_uturns': v2_metrics['lb_uturns'] + v2_metrics['rb_uturns'],
        'v1_pegs': v1_metrics['lb_pegs'] + v1_metrics['rb_pegs'],
        'v2_pegs': v2_metrics['lb_pegs'] + v2_metrics['rb_pegs'],
        'v1_crossings': v1_metrics['crossings'],
        'v2_crossings': v2_metrics['crossings'],
        'lb_chords': lb_chords,
        'rb_chords': rb_chords,
        'runtime_s': round(time.time() - t0, 1)
    })
    
print("\n" + "=" * 80)
print("ALL 3 REACHES PROCESSED SUCCESSFULLY. AUDIT SUMMARY:")
print("=" * 80)
for a in audit_results:
    print(f"{a['reach']} ({a['runtime_s']} s):")
    print(f"  U-turns:   v1 = {a['v1_uturns']} -> v2 = {a['v2_uturns']}")
    print(f"  Pegs:      v1 = {a['v1_pegs']} -> v2 = {a['v2_pegs']}")
    print(f"  Crossings: v1 = {a['v1_crossings']} -> v2 = {a['v2_crossings']}")
    print(f"  LB Length: v1 = {a['v1_lb_km']} km -> v2 = {a['v2_lb_km']} km")
    print(f"  RB Length: v1 = {a['v1_rb_km']} km -> v2 = {a['v2_rb_km']} km")

# -------------------------------------------------------------------------
# GENERATE PREVIEW FIGURES
# -------------------------------------------------------------------------
print("\n" + "=" * 80)
print("GENERATING VISUAL PREVIEW FIGURES ON SATELLITE BASEMAP IMAGERY")
print("=" * 80, flush=True)

# Helper to plot line with black casing for ultra-high visibility
def plot_visible_line(ax, line_wm, color, lw=2.8, ls='-', label=None, alpha=0.95):
    coords = list(line_wm.coords)
    xs, ys = [c[0] for c in coords], [c[1] for c in coords]
    # Black outline / shadow
    ax.plot(xs, ys, color='black', linewidth=lw+1.8, linestyle=ls, alpha=0.8, zorder=5)
    # Foreground neon line
    return ax.plot(xs, ys, color=color, linewidth=lw, linestyle=ls, label=label, alpha=alpha, zorder=6)[0]

# 1. DEFECT 1: Reach B Zoomed Before / After (Loop at 78.97°E)
print("[Figure 1] Plotting Defect 1: Reach B Narrow Neck & Loop Before/After...", flush=True)
p_c1_wm = Point(to_wm(78.972, 27.836))
# 6 km x 5 km window around Defect 1
min_x1, max_x1 = p_c1_wm.x - 4500.0, p_c1_wm.x + 4500.0
min_y1, max_y1 = p_c1_wm.y - 3500.0, p_c1_wm.y + 3500.0

img1, ext1 = get_basemap_extent(min_x1, min_y1, max_x1, max_y1, zoom=14)

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(20, 10), dpi=200)

for ax, mode_title in zip([ax1, ax2], ["(a) BEFORE (v1): 12.6 km Loop Around Dry Land", "(b) AFTER (v2): 649 m Synthetic Cutoff Chord Across Narrow Neck"]):
    ax.imshow(img1, extent=ext1, origin='upper')
    ax.set_xlim(min_x1, max_x1)
    ax.set_ylim(min_y1, max_y1)
    ax.set_title(f"Defect 1 (Reach B, Middle): {mode_title}", fontsize=13, fontweight='bold', pad=10)
    ax.set_xticks([])
    ax.set_yticks([])

# Load Reach B geometries in WM
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_L", ['SHAPE@WKT']) as cur:
    lb_b_v1_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_L_v2", ['SHAPE@WKT']) as cur:
    lb_b_v2_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_Old_L", ['SHAPE@WKT']) as cur:
    lb_b_old_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_R_v2", ['SHAPE@WKT']) as cur:
    rb_b_v2_wm = get_single_line(wkt.loads(next(cur)[0]))

# Plot Before on ax1
plot_visible_line(ax1, lb_b_old_wm, color='#FF8C00', lw=2.0, ls='--', label='Legacy Left Bank (Straight Past)')
plot_visible_line(ax1, lb_b_v1_wm, color='#FF3333', lw=3.0, ls='-', label='v1 Left Bank (12.6 km U-turn Loop)')
plot_visible_line(ax1, rb_b_v2_wm, color='#FFD700', lw=2.0, ls='-', label='Right Bank')
# Annotate neck
p_neck_wm = to_wm(78.972, 27.836)
ax1.annotate('Narrow Neck (649 m)\nEnclosed Area: 1.71 km²', xy=p_neck_wm, xytext=(p_neck_wm[0]-2500, p_neck_wm[1]+1500),
             arrowprops=dict(facecolor='yellow', edgecolor='black', arrowstyle='->', lw=2),
             fontsize=11, fontweight='bold', color='white', bbox=dict(boxstyle='round,pad=0.3', facecolor='red', alpha=0.85))
ax1.legend(loc='lower left', framealpha=0.9, fontsize=10)

# Plot After on ax2
plot_visible_line(ax2, lb_b_old_wm, color='#FF8C00', lw=2.0, ls='--', label='Legacy Left Bank')
plot_visible_line(ax2, lb_b_v2_wm, color='#00FFFF', lw=3.0, ls='-', label='v2 Left Bank (Loop Pruned)')
plot_visible_line(ax2, rb_b_v2_wm, color='#FFD700', lw=2.0, ls='-', label='Right Bank')
# Highlight Chord
ch1 = audit_results[0]['lb_chords'][0]
c_start_wm = to_wm_from_utm44(*ch1['start_coord'])
c_end_wm = to_wm_from_utm44(*ch1['end_coord'])
ax2.plot([c_start_wm[0], c_end_wm[0]], [c_start_wm[1], c_end_wm[1]], color='#00FF00', linewidth=4.5, zorder=7, label=f'Cutoff Chord (Gap = {ch1["gap_length_m"]} m)')
ax2.annotate(f'Cutoff Chord: Gap = {ch1["gap_length_m"]} m\n(Loop of {ch1["loop_length_m"]/1000.0:.2f} km Pruned)',
             xy=((c_start_wm[0]+c_end_wm[0])/2, (c_start_wm[1]+c_end_wm[1])/2),
             xytext=((c_start_wm[0]+c_end_wm[0])/2 - 2800, (c_start_wm[1]+c_end_wm[1])/2 + 1500),
             arrowprops=dict(facecolor='lime', edgecolor='black', arrowstyle='->', lw=2),
             fontsize=11, fontweight='bold', color='black', bbox=dict(boxstyle='round,pad=0.3', facecolor='#00FF00', alpha=0.9))
ax2.legend(loc='lower left', framealpha=0.9, fontsize=10)

plt.tight_layout()
fig1_path = os.path.join(out_fig_dir, "defect1_reachB_loop_zoomed_comparison.png")
fig.savefig(fig1_path, dpi=200, bbox_inches='tight')
shutil.copy2(fig1_path, os.path.join(artifact_dir, "defect1_reachB_loop_zoomed_comparison.png"))
plt.close(fig)
print(f"  Saved Defect 1 comparison to {fig1_path}")


# 2. DEFECT 2: Reach A Zoomed Before / After (Peg at 83.15°E)
print("\n[Figure 2] Plotting Defect 2: Reach A Tributary Peg Before/After...", flush=True)
p_c2_wm = Point(to_wm(83.148, 25.505))
min_x2, max_x2 = p_c2_wm.x - 3000.0, p_c2_wm.x + 3000.0
min_y2, max_y2 = p_c2_wm.y - 2500.0, p_c2_wm.y + 2500.0

img2, ext2 = get_basemap_extent(min_x2, min_y2, max_x2, max_y2, zoom=14)

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(20, 10), dpi=200)

for ax, mode_title in zip([ax1, ax2], ["(a) BEFORE (v1): 3.7 km Tributary Peg (Spike into Side Channel)", "(b) AFTER (v2): 533 m Cutoff Chord Across Tributary Mouth"]):
    ax.imshow(img2, extent=ext2, origin='upper')
    ax.set_xlim(min_x2, max_x2)
    ax.set_ylim(min_y2, max_y2)
    ax.set_title(f"Defect 2 (Reach A, Zamania): {mode_title}", fontsize=13, fontweight='bold', pad=10)
    ax.set_xticks([])
    ax.set_yticks([])

# Load Reach A geometries in WM
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_L", ['SHAPE@WKT']) as cur:
    lb_a_v1_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_L_v2", ['SHAPE@WKT']) as cur:
    lb_a_v2_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_Old_L", ['SHAPE@WKT']) as cur:
    lb_a_old_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_R_v2", ['SHAPE@WKT']) as cur:
    rb_a_v2_wm = get_single_line(wkt.loads(next(cur)[0]))

# Plot Before on ax1
plot_visible_line(ax1, lb_a_old_wm, color='#FF8C00', lw=2.0, ls='--', label='Legacy Left Bank (Two Smaller Pegs)')
plot_visible_line(ax1, lb_a_v1_wm, color='#FF3333', lw=3.0, ls='-', label='v1 Left Bank (3.7 km Out-and-Back Peg)')
plot_visible_line(ax1, rb_a_v2_wm, color='#FFD700', lw=2.0, ls='-', label='Right Bank')
p_peg_wm = to_wm(83.142, 25.508)
ax1.annotate('Tributary Ditch Intrusion\n(3.7 km Peg / Spike)', xy=p_peg_wm, xytext=(p_peg_wm[0]-1500, p_peg_wm[1]-1500),
             arrowprops=dict(facecolor='red', edgecolor='black', arrowstyle='->', lw=2),
             fontsize=11, fontweight='bold', color='white', bbox=dict(boxstyle='round,pad=0.3', facecolor='red', alpha=0.85))
ax1.legend(loc='lower left', framealpha=0.9, fontsize=10)

# Plot After on ax2
plot_visible_line(ax2, lb_a_old_wm, color='#FF8C00', lw=2.0, ls='--', label='Legacy Left Bank')
plot_visible_line(ax2, lb_a_v2_wm, color='#00FFFF', lw=3.0, ls='-', label='v2 Left Bank (Peg Pruned)')
plot_visible_line(ax2, rb_a_v2_wm, color='#FFD700', lw=2.0, ls='-', label='Right Bank')
# Highlight Chord
ch2 = audit_results[1]['lb_chords'][0]
c_start_wm = to_wm_from_utm44(*ch2['start_coord'])
c_end_wm = to_wm_from_utm44(*ch2['end_coord'])
ax2.plot([c_start_wm[0], c_end_wm[0]], [c_start_wm[1], c_end_wm[1]], color='#00FF00', linewidth=4.5, zorder=7, label=f'Cutoff Chord (Gap = {ch2["gap_length_m"]} m)')
ax2.annotate(f'Cutoff Chord: Gap = {ch2["gap_length_m"]} m\n(Tributary Peg Pruned)',
             xy=((c_start_wm[0]+c_end_wm[0])/2, (c_start_wm[1]+c_end_wm[1])/2),
             xytext=((c_start_wm[0]+c_end_wm[0])/2 - 1800, (c_start_wm[1]+c_end_wm[1])/2 - 1400),
             arrowprops=dict(facecolor='lime', edgecolor='black', arrowstyle='->', lw=2),
             fontsize=11, fontweight='bold', color='black', bbox=dict(boxstyle='round,pad=0.3', facecolor='#00FF00', alpha=0.9))
ax2.legend(loc='lower left', framealpha=0.9, fontsize=10)

plt.tight_layout()
fig2_path = os.path.join(out_fig_dir, "defect2_reachA_peg_zoomed_comparison.png")
fig.savefig(fig2_path, dpi=200, bbox_inches='tight')
shutil.copy2(fig2_path, os.path.join(artifact_dir, "defect2_reachA_peg_zoomed_comparison.png"))
plt.close(fig)
print(f"  Saved Defect 2 comparison to {fig2_path}")


# 3. FULL REACH OVERVIEWS (PATNA, REACH A, REACH B)
print("\n[Figures 3-5] Plotting Full-Reach Overviews...", flush=True)

for rspec in reaches_spec:
    rid = rspec['id']
    rname = rspec['name']
    prefix = rspec['prefix']
    s_start = rspec['s_start']
    s_end = rspec['s_end']
    zoom_level = rspec['zoom']
    
    cl_reach_pts_wm = [cl_wm.interpolate(s) for s in np.linspace(s_start, s_end, 100)]
    min_x = min(p.x for p in cl_reach_pts_wm) - 4000.0
    max_x = max(p.x for p in cl_reach_pts_wm) + 4000.0
    min_y = min(p.y for p in cl_reach_pts_wm) - 5500.0
    max_y = max(p.y for p in cl_reach_pts_wm) + 5500.0
    
    print(f"  Fetching basemap imagery for {rname}...")
    img, extent = get_basemap_extent(min_x, min_y, max_x, max_y, zoom=zoom_level)
    
    fig, ax = plt.subplots(figsize=(20, 12), dpi=200)
    ax.imshow(img, extent=extent, origin='upper')
    
    # Load v2 layers
    with arcpy.da.SearchCursor(f"{gdb}/{prefix}_Banklines_New_L_v2", ['SHAPE@WKT']) as cur:
        lb_v2 = get_single_line(wkt.loads(next(cur)[0]))
    with arcpy.da.SearchCursor(f"{gdb}/{prefix}_Banklines_New_R_v2", ['SHAPE@WKT']) as cur:
        rb_v2 = get_single_line(wkt.loads(next(cur)[0]))
        
    # Plot banklines with neon high contrast
    l1 = plot_visible_line(ax, lb_v2, color='#00FFFF', lw=3.2, label=f'New Left Bank (v2) - {lb_v2.length/1000.0:.2f} km')
    l2 = plot_visible_line(ax, rb_v2, color='#FFD700', lw=3.2, label=f'New Right Bank (v2) - {rb_v2.length/1000.0:.2f} km')
    
    # Plot centerline
    cl_sub = LineString([c for c in cl_reach_pts_wm])
    ax.plot([c[0] for c in cl_sub.coords], [c[1] for c in cl_sub.coords], color='white', linestyle='--', linewidth=1.5, alpha=0.8, label='Ganga Centerline')
    
    ax.set_xlim(min_x, max_x)
    ax.set_ylim(min_y, max_y)
    ax.set_title(f"Full Reach Overview: {rname} (50 km) - v2 Active Channel Belt Banklines (R = 1,200 m + General Pruner)", fontsize=14, fontweight='bold', pad=12)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc='upper right', framealpha=0.9, fontsize=11)
    
    plt.tight_layout()
    fig_name = f"overview_{prefix.lower()}_v2.png"
    fig_out = os.path.join(out_fig_dir, fig_name)
    fig.savefig(fig_out, dpi=200, bbox_inches='tight')
    shutil.copy2(fig_out, os.path.join(artifact_dir, fig_name))
    plt.close(fig)
    print(f"  Saved full reach overview to {fig_out}")

print("\nALL DELIVERABLES COMPLETED IN {:.1f} SECONDS.".format(time.time() - t_start_master))
