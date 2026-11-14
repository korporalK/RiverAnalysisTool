# -*- coding: utf-8 -*-
"""
execute_v3_reaches_and_generate_artifacts.py

Executes v3 bankline generation across all 3 reaches:
1. Hole-filled morphological closing (retains anabranches, seals internal islands/bars, eliminates return lines)
2. One-ended side channel / tributary cutoff with tagged synthetic chords
3. Departure check (>300m for >2km) against legacy banklines
4. Saves 9 new _v3 layers in Ganga.gdb (overwrites nothing from v1 or v2)
5. Generates high-visibility comparison and overview figures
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

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from tile_basemap import get_basemap_extent

t_start_master = time.time()

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
centerline_fc = f"{gdb}/Ganga_2022_Centerline"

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

# Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'):
    cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

def get_transect(cl, s, utm_crs, half_w=15000.0):
    to_utm = pyproj.Transformer.from_crs(wm, utm_crs, always_xy=True).transform
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 30.0))
    pt_b = cl.interpolate(max(0.0, s - 30.0))
    dx, dy = pt_f.x - pt_b.x, pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    nx, ny = -uy, ux
    p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    return LineString([transform(to_utm, p_left_wm), transform(to_utm, p_right_wm)])

def prune_one_ended_pegs(line, d_neck_max=800.0, min_len=1500.0, min_ratio=4.0):
    coords = list(line.coords)
    n = len(coords)
    cum_dist = [0.0]
    for k in range(n - 1):
        cum_dist.append(cum_dist[-1] + Point(coords[k]).distance(Point(coords[k+1])))
    candidates = []
    for i in range(n - 5):
        pi = Point(coords[i])
        for j in range(i + 5, n):
            pj = Point(coords[j])
            deuc = pi.distance(pj)
            dline = cum_dist[j] - cum_dist[i]
            if 0 < deuc <= d_neck_max and dline >= min_len and (dline / deuc) >= min_ratio:
                candidates.append({
                    'i': i, 'j': j, 'deuc': deuc, 'dline': dline, 'ratio': dline/deuc,
                    'start_coord': coords[i], 'end_coord': coords[j], 'loop_coords': coords[i:j+1]
                })
    if not candidates: return line, []
    candidates.sort(key=lambda c: c['dline'], reverse=True)
    used = set()
    chords = []
    for c in candidates:
        if any(idx in used for idx in range(c['i']+1, c['j'])): continue
        chords.append(c)
        for idx in range(c['i']+1, c['j']): used.add(idx)
    chords.sort(key=lambda c: c['i'])
    new_coords = []
    curr = 0
    chord_info = []
    for c in chords:
        i, j = c['i'], c['j']
        new_coords.extend(coords[curr:i+1])
        chord_info.append({
            'start_coord': coords[i], 'end_coord': coords[j],
            'gap_length_m': round(c['deuc'], 1), 'loop_length_m': round(c['dline'], 1),
            'ratio': round(c['ratio'], 1), 'is_synthetic': 1, 'loop_coords': c['loop_coords']
        })
        curr = j
    new_coords.extend(coords[curr:])
    return LineString(new_coords), chord_info

def audit_metrics(lb_line, rb_line, cl_line):
    inter = lb_line.intersection(rb_line)
    crossings = 0 if inter.is_empty else (1 if isinstance(inter, Point) else len(inter.geoms))
    def count_uturns(line):
        stations = [cl_line.project(Point(c)) for c in line.coords]
        return sum(1 for i in range(len(stations)-1) if stations[i+1] - stations[i] < -100.0)
    def count_pegs(line, d_neck_max=450.0, min_len=800.0, min_ratio=4.0):
        coords = list(line.coords)
        n = len(coords)
        cum_dist = [0.0]
        for k in range(n - 1):
            cum_dist.append(cum_dist[-1] + Point(coords[k]).distance(Point(coords[k+1])))
        pegs, used = 0, set()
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
    return {
        'lb_len_km': round(lb_line.length / 1000.0, 2),
        'rb_len_km': round(rb_line.length / 1000.0, 2),
        'crossings': crossings,
        'lb_uturns': count_uturns(lb_line),
        'rb_uturns': count_uturns(rb_line),
        'lb_pegs': count_pegs(lb_line),
        'rb_pegs': count_pegs(rb_line)
    }

def find_departures(new_line, old_line, cl_line, to_wgs, dist_thresh=300.0, len_thresh=2000.0):
    total_len = new_line.length
    step = 50.0
    s_vals = np.arange(0.0, total_len, step)
    if s_vals[-1] != total_len: s_vals = np.append(s_vals, total_len)
    pts = [new_line.interpolate(s) for s in s_vals]
    dists = [p.distance(old_line) for p in pts]
    departures = []
    in_run = False
    run_start_idx = 0
    for idx, d in enumerate(dists):
        if d >= dist_thresh:
            if not in_run:
                in_run = True
                run_start_idx = idx
        else:
            if in_run:
                in_run = False
                run_len = s_vals[idx-1] - s_vals[run_start_idx]
                if run_len >= len_thresh:
                    departures.append((run_start_idx, idx-1, run_len))
    if in_run:
        run_len = s_vals[-1] - s_vals[run_start_idx]
        if run_len >= len_thresh:
            departures.append((run_start_idx, len(dists)-1, run_len))
    results = []
    for start_i, end_i, r_len in departures:
        sub_dists = dists[start_i:end_i+1]
        max_d = max(sub_dists)
        mean_d = float(np.mean(sub_dists))
        max_idx = start_i + int(np.argmax(sub_dists))
        p_start = pts[start_i]
        p_peak = pts[max_idx]
        p_end = pts[end_i]
        s_cl_start = cl_line.project(p_start)
        s_cl_end = cl_line.project(p_end)
        lon_s, lat_s = to_wgs(p_start.x, p_start.y)
        lon_pk, lat_pk = to_wgs(p_peak.x, p_peak.y)
        lon_e, lat_e = to_wgs(p_end.x, p_end.y)
        results.append({
            'run_len_km': round(r_len / 1000.0, 2),
            'max_dist_m': round(max_d, 1),
            'mean_dist_m': round(mean_d, 1),
            'cl_station_start_km': round(min(s_cl_start, s_cl_end) / 1000.0, 2),
            'cl_station_end_km': round(max(s_cl_start, s_cl_end) / 1000.0, 2),
            'peak_coord': (round(lon_pk, 4), round(lat_pk, 4)),
            'start_coord': (round(lon_s, 4), round(lat_s, 4)),
            'end_coord': (round(lon_e, 4), round(lat_e, 4))
        })
    return results

print("Core functions initialized.")

# -------------------------------------------------------------------------
# REACHES CONFIGURATION
# -------------------------------------------------------------------------
reaches_spec = [
    {
        'id': 'ReachB',
        'name': 'Kachhla Bridge to Fatehgarh',
        'prefix': 'Test_ReachB',
        's_start': 430000.0,
        's_end': 480000.0,
        'utm_zone': 44,
        'utm_crs': utm44,
        'zoom': 12
    },
    {
        'id': 'ReachA',
        'name': 'Zamania / Ghazipur (Spot 5)',
        'prefix': 'Test_ReachA',
        's_start': 1205000.0,
        's_end': 1255000.0,
        'utm_zone': 44,
        'utm_crs': utm44,
        'zoom': 12
    },
    {
        'id': 'Patna',
        'name': 'Patna / Raghopur Diara (Spot 4)',
        'prefix': 'Test_Reach',
        's_start': 1522000.0,
        's_end': 1572000.0,
        'utm_zone': 45,
        'utm_crs': utm45,
        'zoom': 12
    }
]

reach_results = {}
departure_reports = {}

for rspec in reaches_spec:
    rid = rspec['id']
    rname = rspec['name']
    prefix = rspec['prefix']
    s_start = rspec['s_start']
    s_end = rspec['s_end']
    utm_zone = rspec['utm_zone']
    utm_crs = rspec['utm_crs']
    
    print("\n" + "=" * 80)
    print(f"PROCESSING V3 FOR {rname} ({prefix}) - UTM Zone {utm_zone}N")
    print("=" * 80, flush=True)
    t0 = time.time()
    
    to_utm = to_utm44_from_wm if utm_zone == 44 else to_utm45_from_wm
    to_wm_from_utm = to_wm_from_utm44 if utm_zone == 44 else to_wm_from_utm45
    to_wgs = pyproj.Transformer.from_crs(utm_crs, wgs84, always_xy=True).transform
    
    t_start = get_transect(cl_wm, s_start, utm_crs)
    t_end = get_transect(cl_wm, s_end, utm_crs)
    
    cl_pts = [transform(to_utm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
    cl_sub = LineString(cl_pts)
    
    # Load classified water features
    features_data = []
    d1_geoms = []
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Water_Classified_v2', [
        'SHAPE@WKT', 'Source_OID', 'Domain', 'Class', 'Subtype', 'Is_Canal_Blacklisted', 'Area_ha', 'Area_km2'
    ]) as cur:
        for row in cur:
            g_wm = wkt.loads(row[0])
            g_utm = transform(to_utm, g_wm)
            f_dict = {
                'OBJECTID': row[1],
                'Domain': row[2],
                'Class': row[3],
                'Subtype': row[4],
                'Is_Canal_Blacklisted': row[5],
                'Area_ha': row[6],
                'Area_km2': row[7],
                'geom_wm': g_wm,
                'geom_utm': g_utm,
                'In_Bankline_Domain': 1 if row[2] == 1 else 0
            }
            features_data.append(f_dict)
            if row[2] == 1:
                d1_geoms.append(g_utm)
                
    # ---------------------------------------------------------------------
    # STEP 1: HOLE-FILLED MORPHOLOGICAL CLOSING
    # ---------------------------------------------------------------------
    d1_union = unary_union(d1_geoms)
    R = 1200.0
    b_pos = d1_union.buffer(R, resolution=16)
    
    # Fill internal holes (enclosed islands/bars between anabranches and mainstem)
    if isinstance(b_pos, MultiPolygon):
        b_pos_filled = MultiPolygon([Polygon(g.exterior) for g in b_pos.geoms])
    else:
        b_pos_filled = Polygon(b_pos.exterior)
        
    belt_main = b_pos_filled.buffer(-R, resolution=16)
    if isinstance(belt_main, MultiPolygon):
        belt_main = max(belt_main.geoms, key=lambda g: g.area)
        
    # Slicing with transects
    ext_ring = LineString(belt_main.exterior.coords)
    cutter = unary_union([t_start, t_end])
    split_pieces = split(ext_ring, cutter)
    
    s_pts = ext_ring.intersection(t_start)
    e_pts = ext_ring.intersection(t_end)
    def extract_pts(geom):
        if geom.is_empty: return []
        if isinstance(geom, Point): return [geom]
        if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
        return []
    start_list = extract_pts(s_pts)
    end_list = extract_pts(e_pts)
    is_start = lambda pt: any(pt.distance(sp) < 2.0 for sp in start_list)
    is_end = lambda pt: any(pt.distance(ep) < 2.0 for ep in end_list)
    
    conn = []
    for g in split_pieces.geoms:
        p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
        if (is_start(p0) and is_end(p1)) or (is_start(p1) and is_end(p0)):
            conn.append(g)
            
    conn.sort(key=lambda g: t_start.project(Point(g.coords[0]) if is_start(Point(g.coords[0])) else Point(g.coords[-1])))
    lb_raw, rb_raw = conn[0], conn[-1]
    if not is_start(Point(lb_raw.coords[0])): lb_raw = LineString(list(lb_raw.coords)[::-1])
    if not is_start(Point(rb_raw.coords[0])): rb_raw = LineString(list(rb_raw.coords)[::-1])
    
    lb_v3_utm = lb_raw.simplify(30.0, preserve_topology=True)
    rb_v3_utm = rb_raw.simplify(30.0, preserve_topology=True)
    
    # ---------------------------------------------------------------------
    # STEP 2: PRUNE ONE-ENDED PEGS / TRIBUTARIES ONLY
    # ---------------------------------------------------------------------
    lb_v3_pruned, lb_chords = prune_one_ended_pegs(lb_v3_utm)
    rb_v3_pruned, rb_chords = prune_one_ended_pegs(rb_v3_utm)
    
    print(f"  LB: Length = {lb_v3_pruned.length/1000:.2f} km, Synthetic Chords = {len(lb_chords)}")
    for ch in lb_chords:
        print(f"    LB Cutoff Chord: gap = {ch['gap_length_m']} m, loop = {ch['loop_length_m']} m")
    print(f"  RB: Length = {rb_v3_pruned.length/1000:.2f} km, Synthetic Chords = {len(rb_chords)}")
    
    # Update In_Bankline_Domain for water features in pruned one-ended lobes
    excluded_lobes = []
    for ch in (lb_chords + rb_chords):
        c_ring = list(ch['loop_coords']) + [ch['loop_coords'][0]]
        if len(c_ring) >= 4:
            poly_lobe = Polygon(c_ring).buffer(0)
            if poly_lobe.area > 0: excluded_lobes.append(poly_lobe)
    excluded_union = unary_union(excluded_lobes) if excluded_lobes else None
    
    for f in features_data:
        if f['Domain'] == 1:
            if excluded_union and excluded_union.intersects(f['geom_utm'].centroid):
                f['In_Bankline_Domain'] = 0
            else:
                f['In_Bankline_Domain'] = 1
        else:
            f['In_Bankline_Domain'] = 0
            
    # ---------------------------------------------------------------------
    # STEP 3: SAVE _v3 LAYERS TO GANGA.GDB
    # ---------------------------------------------------------------------
    arcpy.env.workspace = gdb
    sr_wm = arcpy.SpatialReference(3857)
    
    fc_water_v3 = f"{prefix}_Water_Classified_v3"
    fc_lb_v3 = f"{prefix}_Banklines_New_L_v3"
    fc_rb_v3 = f"{prefix}_Banklines_New_R_v3"
    
    for fc_name in [fc_water_v3, fc_lb_v3, fc_rb_v3]:
        if arcpy.Exists(fc_name): arcpy.management.Delete(fc_name)
        
    # Water FC
    fc_w_path = f"{gdb}/{fc_water_v3}"
    arcpy.management.CreateFeatureclass(gdb, fc_water_v3, "POLYGON", spatial_reference=sr_wm)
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
            
    # Banklines FC
    lb_v3_wm = transform(to_wm_from_utm, lb_v3_pruned)
    rb_v3_wm = transform(to_wm_from_utm, rb_v3_pruned)
    
    def save_v3_bankline(fc_name, line_wm, side, chords):
        fc_p = f"{gdb}/{fc_name}"
        arcpy.management.CreateFeatureclass(gdb, fc_name, "POLYLINE", spatial_reference=sr_wm)
        arcpy.management.AddField(fc_p, "Reach_Name", "TEXT", field_length=50)
        arcpy.management.AddField(fc_p, "Bank_Side", "TEXT", field_length=10)
        arcpy.management.AddField(fc_p, "Length_km", "DOUBLE")
        arcpy.management.AddField(fc_p, "Method", "TEXT", field_length=100)
        arcpy.management.AddField(fc_p, "Is_Synthetic", "SHORT")
        arcpy.management.AddField(fc_p, "Gap_Length_m", "DOUBLE")
        arcpy.management.AddField(fc_p, "Num_Chords", "SHORT")
        has_synth = 1 if len(chords) > 0 else 0
        total_gap = sum(c['gap_length_m'] for c in chords) if chords else 0.0
        with arcpy.da.InsertCursor(fc_p, ['SHAPE@WKT', 'Reach_Name', 'Bank_Side', 'Length_km', 'Method', 'Is_Synthetic', 'Gap_Length_m', 'Num_Chords']) as cur:
            cur.insertRow([
                line_wm.wkt, rname, side, round(line_wm.length/1000.0, 3),
                "Hole-Filled Belt (R=1200m) + Peg Pruning",
                has_synth, total_gap, len(chords)
            ])
            
    save_v3_bankline(fc_lb_v3, lb_v3_wm, "Left", lb_chords)
    save_v3_bankline(fc_rb_v3, rb_v3_wm, "Right", rb_chords)
    print(f"  Successfully saved {fc_water_v3}, {fc_lb_v3}, {fc_rb_v3}")
    
    # ---------------------------------------------------------------------
    # STEP 4: AUDIT BEFORE / AFTER METRICS (v1 vs v2 vs v3)
    # ---------------------------------------------------------------------
    # Load v1 and v2
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_New_L', ['SHAPE@WKT']) as cur:
        lb_v1 = get_single_line(transform(to_utm, wkt.loads(next(cur)[0])))
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_New_R', ['SHAPE@WKT']) as cur:
        rb_v1 = get_single_line(transform(to_utm, wkt.loads(next(cur)[0])))
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_New_L_v2', ['SHAPE@WKT']) as cur:
        lb_v2 = get_single_line(transform(to_utm, wkt.loads(next(cur)[0])))
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_New_R_v2', ['SHAPE@WKT']) as cur:
        rb_v2 = get_single_line(transform(to_utm, wkt.loads(next(cur)[0])))
        
    m_v1 = audit_metrics(lb_v1, rb_v1, cl_sub)
    m_v2 = audit_metrics(lb_v2, rb_v2, cl_sub)
    m_v3 = audit_metrics(lb_v3_pruned, rb_v3_pruned, cl_sub)
    
    reach_results[rid] = {
        'name': rname, 'prefix': prefix,
        'v1': m_v1, 'v2': m_v2, 'v3': m_v3,
        'runtime_s': round(time.time() - t0, 1),
        'lb_chords': lb_chords, 'rb_chords': rb_chords
    }
    
    # ---------------------------------------------------------------------
    # STEP 5: DEPARTURE CHECK (>300m for >2km against Legacy Banklines)
    # ---------------------------------------------------------------------
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_Old_L', ['SHAPE@WKT']) as cur:
        old_lb = transform(to_utm, wkt.loads(next(cur)[0]))
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_Old_R', ['SHAPE@WKT']) as cur:
        old_rb = transform(to_utm, wkt.loads(next(cur)[0]))
        
    dep_lb = find_departures(lb_v3_pruned, old_lb, cl_sub, to_wgs, dist_thresh=300.0, len_thresh=2000.0)
    dep_rb = find_departures(rb_v3_pruned, old_rb, cl_sub, to_wgs, dist_thresh=300.0, len_thresh=2000.0)
    
    departure_reports[rid] = {'lb': dep_lb, 'rb': dep_rb}

print("\n" + "=" * 80)
print("ALL 3 REACHES PROCESSED AND SAVED TO GANGA.GDB.")
print("=" * 80)

# -------------------------------------------------------------------------
# STEP 6: GENERATE HIGH-VISIBILITY FIGURES
# -------------------------------------------------------------------------
print("\n" + "=" * 80)
print("GENERATING FIGURES (v1, v2, v3 COMPARISONS & OVERVIEWS)")
print("=" * 80, flush=True)

def plot_cased_line(ax, line_wm, color, lw=3.0, ls='-', label=None, alpha=0.95, zorder=6):
    coords = list(line_wm.coords) if hasattr(line_wm, 'coords') else [c for g in line_wm.geoms for c in g.coords]
    xs, ys = [c[0] for c in coords], [c[1] for c in coords]
    # Black outline / casing
    ax.plot(xs, ys, color='black', linewidth=lw+2.0, linestyle=ls, alpha=0.85, zorder=zorder-1)
    return ax.plot(xs, ys, color=color, linewidth=lw, linestyle=ls, label=label, alpha=alpha, zorder=zorder)[0]

# 1. REACH B LOOP COMPARISON (v1 vs v2 vs v3)
print("[Figure 1] Plotting Reach B Loop: v1, v2, v3 and Legacy Bank...", flush=True)
p_b_center = Point(to_wm(78.985, 27.842))
min_xb, max_xb = p_b_center.x - 5500.0, p_b_center.x + 5500.0
min_yb, max_yb = p_b_center.y - 4500.0, p_b_center.y + 4500.0

img_b, ext_b = get_basemap_extent(min_xb, min_yb, max_xb, max_yb, zoom=14)

fig, ax = plt.subplots(figsize=(16, 12), dpi=200)
ax.imshow(img_b, extent=ext_b, origin='upper')

# Load layers
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_Old_L", ['SHAPE@WKT']) as cur:
    old_lb_b = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_L", ['SHAPE@WKT']) as cur:
    lb_b_v1 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_L_v2", ['SHAPE@WKT']) as cur:
    lb_b_v2 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_L_v3", ['SHAPE@WKT']) as cur:
    lb_b_v3 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachB_Banklines_New_R_v3", ['SHAPE@WKT']) as cur:
    rb_b_v3 = get_single_line(wkt.loads(next(cur)[0]))

# Plot lines
plot_cased_line(ax, old_lb_b, color='#FF8C00', lw=2.6, ls='--', label='Legacy Left Bank (Dashed Orange)', zorder=7)
plot_cased_line(ax, lb_b_v1, color='#FF2222', lw=2.4, ls='-', label='v1 Left Bank (12.6 km loop + inner return line U-turn)', zorder=8)
plot_cased_line(ax, lb_b_v2, color='#00E5FF', lw=2.4, ls='-', label='v2 Left Bank (649 m cutoff chord - loop erroneously removed)', zorder=9)
plot_cased_line(ax, lb_b_v3, color='#00FF00', lw=3.8, ls='-', label='v3 Left Bank (Anabranch kept: outer arc preserved, hole filled, NO return line, NO cutoff)', zorder=10)
plot_cased_line(ax, rb_b_v3, color='#FFD700', lw=2.2, ls='-', label='Right Bank (v3)', zorder=6)

# Annotations
p_b_neck = to_wm(78.972, 27.836)
ax.annotate('Neck (652.6 m)\nAnabranch rejoins 4.57 km downstream\nat (79.0152°E, 27.8321°N)',
            xy=p_b_neck, xytext=(p_b_neck[0] - 3200, p_b_neck[1] + 2200),
            arrowprops=dict(facecolor='yellow', edgecolor='black', arrowstyle='->', lw=2),
            fontsize=11, fontweight='bold', color='white',
            bbox=dict(boxstyle='round,pad=0.3', facecolor='#222222', alpha=0.9))

p_b_fill = to_wm(78.995, 27.838)
ax.annotate('Enclosed Land (1.71 km²)\nFilled as Island/Bar Inside Belt\n(Eliminates Inner Return Line)',
            xy=p_b_fill, xytext=(p_b_fill[0] - 1500, p_b_fill[1] - 2500),
            arrowprops=dict(facecolor='lime', edgecolor='black', arrowstyle='->', lw=2),
            fontsize=11, fontweight='bold', color='black',
            bbox=dict(boxstyle='round,pad=0.3', facecolor='#00FF00', alpha=0.9))

ax.set_xlim(min_xb, max_xb)
ax.set_ylim(min_yb, max_yb)
ax.set_title("Reach B (Kachhla–Fatehgarh) Anabranch Loop: Comparison of v1, v2, v3 and Legacy Bank", fontsize=13, fontweight='bold', pad=12)
ax.set_xticks([])
ax.set_yticks([])
ax.legend(loc='lower left', framealpha=0.92, fontsize=10)

plt.tight_layout()
fig1_path = os.path.join(out_fig_dir, "preview_reachB_loop_v1_v2_v3.png")
fig.savefig(fig1_path, dpi=200, bbox_inches='tight')
shutil.copy2(fig1_path, os.path.join(artifact_dir, "preview_reachB_loop_v1_v2_v3.png"))
plt.close(fig)
print(f"  Saved Reach B loop comparison to {fig1_path}")


# 2. REACH A PEG COMPARISON (v1 vs v2 vs v3)
print("\n[Figure 2] Plotting Reach A Peg: v1, v2, v3 and Legacy Bank...", flush=True)
p_a_center = Point(to_wm(83.150, 25.508))
min_xa, max_xa = p_a_center.x - 3500.0, p_a_center.x + 3500.0
min_ya, max_ya = p_a_center.y - 2500.0, p_a_center.y + 2500.0

img_a, ext_a = get_basemap_extent(min_xa, min_ya, max_xa, max_ya, zoom=14)

fig, ax = plt.subplots(figsize=(16, 12), dpi=200)
ax.imshow(img_a, extent=ext_a, origin='upper')

with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_Old_L", ['SHAPE@WKT']) as cur:
    old_lb_a = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_L", ['SHAPE@WKT']) as cur:
    lb_a_v1 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_L_v2", ['SHAPE@WKT']) as cur:
    lb_a_v2 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_L_v3", ['SHAPE@WKT']) as cur:
    lb_a_v3 = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(f"{gdb}/Test_ReachA_Banklines_New_R_v3", ['SHAPE@WKT']) as cur:
    rb_a_v3 = get_single_line(wkt.loads(next(cur)[0]))

plot_cased_line(ax, old_lb_a, color='#FF8C00', lw=2.6, ls='--', label='Legacy Left Bank (Dashed Orange)', zorder=7)
plot_cased_line(ax, lb_a_v1, color='#FF2222', lw=2.4, ls='-', label='v1 Left Bank (3.7 km tributary peg)', zorder=8)
plot_cased_line(ax, lb_a_v2, color='#00E5FF', lw=2.4, ls='-', label='v2 Left Bank (533 m cutoff chord across mouth)', zorder=9)
plot_cased_line(ax, lb_a_v3, color='#00FF00', lw=3.8, ls='-', label='v3 Left Bank (One-ended tributary pruned: straight cutoff chord)', zorder=10)
plot_cased_line(ax, rb_a_v3, color='#FFD700', lw=2.2, ls='-', label='Right Bank (v3)', zorder=6)

p_a_mouth = to_wm(83.153, 25.505)
ax.annotate('Tributary Mouth Neck (533.8 m)\nOne-Ended Channel (Does Not Rejoin)\nCut with Tagged Synthetic Chord',
            xy=p_a_mouth, xytext=(p_a_mouth[0] - 2500, p_a_mouth[1] - 1800),
            arrowprops=dict(facecolor='lime', edgecolor='black', arrowstyle='->', lw=2),
            fontsize=11, fontweight='bold', color='black',
            bbox=dict(boxstyle='round,pad=0.3', facecolor='#00FF00', alpha=0.9))

p_a_spike = to_wm(83.138, 25.508)
ax.annotate('3.73 km Spurious Peg Pruned\n(Eliminated from Bankline Domain)',
            xy=p_a_spike, xytext=(p_a_spike[0] - 1800, p_a_spike[1] + 1200),
            arrowprops=dict(facecolor='red', edgecolor='black', arrowstyle='->', lw=2),
            fontsize=11, fontweight='bold', color='white',
            bbox=dict(boxstyle='round,pad=0.3', facecolor='#FF2222', alpha=0.85))

ax.set_xlim(min_xa, max_xa)
ax.set_ylim(min_ya, max_ya)
ax.set_title("Reach A (Zamania / Ghazipur) Tributary Peg: Comparison of v1, v2, v3 and Legacy Bank", fontsize=13, fontweight='bold', pad=12)
ax.set_xticks([])
ax.set_yticks([])
ax.legend(loc='lower left', framealpha=0.92, fontsize=10)

plt.tight_layout()
fig2_path = os.path.join(out_fig_dir, "preview_reachA_peg_v1_v2_v3.png")
fig.savefig(fig2_path, dpi=200, bbox_inches='tight')
shutil.copy2(fig2_path, os.path.join(artifact_dir, "preview_reachA_peg_v1_v2_v3.png"))
plt.close(fig)
print(f"  Saved Reach A peg comparison to {fig2_path}")


# 3. FULL REACH OVERVIEWS (PATNA, REACH A, REACH B)
print("\n[Figures 3-5] Plotting Full-Reach Overviews for v3...", flush=True)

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
    
    with arcpy.da.SearchCursor(f"{gdb}/{prefix}_Banklines_New_L_v3", ['SHAPE@WKT']) as cur:
        lb_v3_plot = get_single_line(wkt.loads(next(cur)[0]))
    with arcpy.da.SearchCursor(f"{gdb}/{prefix}_Banklines_New_R_v3", ['SHAPE@WKT']) as cur:
        rb_v3_plot = get_single_line(wkt.loads(next(cur)[0]))
        
    plot_cased_line(ax, lb_v3_plot, color='#00FFFF', lw=3.4, label=f'v3 Left Bank ({lb_v3_plot.length/1000.0:.2f} km)')
    plot_cased_line(ax, rb_v3_plot, color='#FFD700', lw=3.4, label=f'v3 Right Bank ({rb_v3_plot.length/1000.0:.2f} km)')
    
    cl_sub = LineString([c for c in cl_reach_pts_wm])
    ax.plot([c[0] for c in cl_sub.coords], [c[1] for c in cl_sub.coords], color='white', linestyle='--', linewidth=1.5, alpha=0.8, label='Ganga Centerline')
    
    ax.set_xlim(min_x, max_x)
    ax.set_ylim(min_y, max_y)
    ax.set_title(f"Full Reach Overview: {rname} (50 km) - v3 Active Channel Belt Banklines (Hole-Filled Closing + One-Ended Peg Pruner)", fontsize=14, fontweight='bold', pad=12)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc='upper right', framealpha=0.9, fontsize=11)
    
    plt.tight_layout()
    fig_name = f"overview_{prefix.lower()}_v3.png"
    fig_out = os.path.join(out_fig_dir, fig_name)
    fig.savefig(fig_out, dpi=200, bbox_inches='tight')
    shutil.copy2(fig_out, os.path.join(artifact_dir, fig_name))
    plt.close(fig)
    print(f"  Saved full reach overview to {fig_out}")

print(f"\nALL TASKS COMPLETED IN {time.time() - t_start_master:.1f} SECONDS.")
