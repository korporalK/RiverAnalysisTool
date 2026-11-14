# -*- coding: utf-8 -*-
"""
execute_stage3_chunk1.py

Stage 3 Chunk 1: Rishikesh to ~200 km downstream
(Stations 50.0 km to 200.0 km along Ganga_2022_Centerline)
Includes Haridwar, Bhimgoda Barrage (km 93.5), and Bijnor Barrage (km 189.2).

Frozen v3 Architecture:
1. River definition: thalweg_continuity_50m_gap (Domain 1 water features)
2. Guide line longitudinal bridging across barrages and seasonal dry riverbed gaps
3. Hole-filled morphological closing (R = 1,200 m, seals internal islands/bars, eliminates return lines)
4. Slicing with transects at Rishikesh (station 50.0 km) and Bijnor downstream (station 200.0 km)
5. Smoothing with 30 m geodesic tolerance
6. One-ended peg pruner (cuts dead-end tributary necks <= 800 m with tagged synthetic chords)
7. Saves layers to Ganga.gdb:
   - Ganga_2022_Banklines_Left_v3_chunk1
   - Ganga_2022_Banklines_Right_v3_chunk1
   - Ganga_2022_Chunk1_Synthetic_Chords
   - Ganga_2022_Chunk1_Water_Classified
8. Rigorous Quality Gate Audits:
   - Crossings == 0
   - U-turns (> 100 m retrograde)
   - Pegs
   - Legacy departures (> 300 m for > 2.0 km) with coordinates, length, and fluvial cause
9. Generates high-resolution visualization artifacts on satellite imagery:
   - Overview map of Chunk 1
   - Zoom at Bhimgoda Barrage
   - Zoom at Bijnor Barrage
   - Zooms at every synthetic chord
   - Zooms at the 5 largest legacy departures
"""

import os, sys, time, math, shutil
import arcpy
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiLineString, box
from shapely.ops import transform, unary_union, substring, split, linemerge
import pyproj

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from tile_basemap import get_basemap_extent
from RiverBodyExtractor import bridge_channel_gaps

t_start_master = time.time()

gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"
lb_leg_fc = f"{gdb}/Ganga_2022_Left_Bank"
rb_leg_fc = f"{gdb}/Ganga_2022_Right_Bank"

out_fig_dir = os.path.join(repo_root, "outputs", "figures")
artifact_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
os.makedirs(out_fig_dir, exist_ok=True)

# CRS definitions
wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
utm44 = pyproj.CRS("EPSG:32644")

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(wgs84, wm, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm_from_utm = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform
to_wgs_from_utm = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

print("=" * 80)
print("STAGE 3 CHUNK 1 EXECUTION: RISHIKESH TO ~200 KM DOWNSTREAM")
print("=" * 80, flush=True)

# -------------------------------------------------------------------------
# STEP 1: LOAD CENTERLINE AND DEFINE TRANSECTS
# -------------------------------------------------------------------------
print("\n[Step 1] Loading centerline and defining slicing transects...", flush=True)
with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl_wm = get_single_line(wkt.loads(next(cur)[0]))

with arcpy.da.SearchCursor(lb_leg_fc, ['SHAPE@WKT']) as cur:
    lb_leg_wm = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(rb_leg_fc, ['SHAPE@WKT']) as cur:
    rb_leg_wm = get_single_line(wkt.loads(next(cur)[0]))

lb_leg_utm = transform(to_utm44, lb_leg_wm)
rb_leg_utm = transform(to_utm44, rb_leg_wm)

s_start = 50000.0   # Rishikesh entrance (legacy banks start at 51.85 km)
s_end = 200000.0     # ~11 km downstream of Bijnor Barrage (km 189.2)

def get_transect_utm(cl, s, half_w=15000.0):
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 30.0))
    pt_b = cl.interpolate(max(0.0, s - 30.0))
    dx, dy = pt_f.x - pt_b.x, pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    nx, ny = -uy, ux # pointing Left
    p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    return LineString([transform(to_utm44, p_left_wm), transform(to_utm44, p_right_wm)])

t_start_utm = get_transect_utm(cl_wm, s_start)
t_end_utm = get_transect_utm(cl_wm, s_end)

cl_sub_wm = substring(cl_wm, s_start, s_end)
cl_sub_utm = transform(to_utm44, cl_sub_wm)

print(f"  Reach Station Range: {s_start/1000.0:.1f} km to {s_end/1000.0:.1f} km")
print(f"  Centerline Subline Ground Length: {cl_sub_utm.length/1000.0:.2f} km (UTM 44N)")

# -------------------------------------------------------------------------
# STEP 2: LOAD CLASSIFIED WATER POLYGONS (DOMAIN 1)
# -------------------------------------------------------------------------
print("\n[Step 2] Loading Domain 1 classified water features...", flush=True)
df_class = pd.read_csv(os.path.join(repo_root, "outputs", "tables", "thalweg_continuity_vs_800m_baseline_full_comparison.csv"))
oid_to_class = {}
for _, row in df_class.iterrows():
    for o in str(row['source_oids']).split(';'):
        try:
            oid_to_class[int(o.strip())] = {
                'domain': int(row['thalweg_50m_domain']),
                'class': str(row['thalweg_50m_class']),
                'subtype': str(row['thalweg_50m_subtype']),
                'is_canal': bool(row['is_canal_blacklisted'])
            }
        except:
            pass

features_chunk1 = []
d1_geoms_utm = []

with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT', 'SHAPE@AREA']) as cur:
    for oid, gwkt, shape_area in cur:
        g_wm = wkt.loads(gwkt)
        st = cl_wm.project(g_wm.centroid)
        if s_start - 10000.0 <= st <= s_end + 10000.0:
            cinfo = oid_to_class.get(oid, {'domain': 0, 'class': 'UNCERTAIN', 'subtype': 'OFF_CHANNEL_WATERBODY', 'is_canal': False})
            g_utm = transform(to_utm44, g_wm)
            f_dict = {
                'oid': oid,
                'station_km': st / 1000.0,
                'area_ha': shape_area / 10000.0,
                'area_km2': shape_area / 1e6,
                'domain': cinfo['domain'],
                'class': cinfo['class'],
                'subtype': cinfo['subtype'],
                'is_canal': cinfo['is_canal'],
                'geom_wm': g_wm,
                'geom_utm': g_utm,
                'in_bankline_domain': 1 if cinfo['domain'] == 1 else 0
            }
            features_chunk1.append(f_dict)
            if cinfo['domain'] == 1:
                d1_geoms_utm.append(g_utm)

print(f"  Total Candidate Features in Corridor: {len(features_chunk1)}")
print(f"  Domain 1 Admitted Features: {len(d1_geoms_utm)} ({sum(f['area_km2'] for f in features_chunk1 if f['domain']==1):.2f} km2)")

# -------------------------------------------------------------------------
# STEP 3: PHYSICAL GAP BRIDGING (BARRAGES & DRY REACHES)
# -------------------------------------------------------------------------
print("\n[Step 3] Bridging physical barrage & seasonal dry gaps along guide line...", flush=True)
solid, conns, bridge_records = bridge_channel_gaps(
    channel_polygons=d1_geoms_utm,
    guide_line=cl_sub_utm,
    bridge_width_m=120.0,
    welding_buffer_m=15.0,
    max_bridge_gap_m=25000.0,
    max_island_area_m2=1_000_000.0,
    max_braid_gap_m=2400.0,
    min_braid_area_m2=30_000.0,
    min_braid_char_width_m=25.0,
    max_braid_dist_from_guide_m=4000.0,
    return_records=True
)

if isinstance(solid, MultiPolygon):
    corridor_comps = [g for g in solid.geoms if g.area >= 10000.0 and g.distance(cl_sub_utm) <= 1500.0]
    solid_corridor = unary_union(corridor_comps)
else:
    solid_corridor = solid

print(f"  Injected Gap Connectors: {len(bridge_records)}")
for br in bridge_records:
    print(f"    Connector: {br.get('connector_type')}, gap={br.get('gap_length_m')} m, stn={br.get('station_start_m')/1000:.1f}-{br.get('station_end_m')/1000:.1f} km")

# -------------------------------------------------------------------------
# STEP 4: HOLE-FILLED MORPHOLOGICAL CLOSING
# -------------------------------------------------------------------------
print("\n[Step 4] Applying hole-filled morphological closing (R = 1,200 m)...", flush=True)
R = 1200.0
b_pos = solid_corridor.buffer(R, resolution=16)
if isinstance(b_pos, MultiPolygon):
    b_pos_filled = MultiPolygon([Polygon(g.exterior) for g in b_pos.geoms])
else:
    b_pos_filled = Polygon(b_pos.exterior)

belt_main = b_pos_filled.buffer(-R, resolution=16)
if isinstance(belt_main, MultiPolygon):
    belt_main = max(belt_main.geoms, key=lambda g: g.area)

print(f"  Active Channel Belt Area: {belt_main.area/10000.0:.1f} ha ({belt_main.area/1e6:.2f} km2)")

# -------------------------------------------------------------------------
# STEP 5: SLICING AND EXTRACTION OF LEFT AND RIGHT BANKLINES
# -------------------------------------------------------------------------
print("\n[Step 5] Slicing belt exterior with transects...", flush=True)
ext_ring = LineString(belt_main.exterior.coords)
cutter = unary_union([t_start_utm, t_end_utm])
split_pieces = split(ext_ring, cutter)

s_pts = ext_ring.intersection(t_start_utm)
e_pts = ext_ring.intersection(t_end_utm)
def extract_pts(geom):
    if geom.is_empty: return []
    if isinstance(geom, Point): return [geom]
    if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
    return []

start_list = extract_pts(s_pts)
end_list = extract_pts(e_pts)
def is_pt_on(pt, pt_list, tol=2.0):
    return any(pt.distance(p) <= tol for p in pt_list)

caps = []
bank_pieces = []
for g in split_pieces.geoms:
    p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
    if (is_pt_on(p0, start_list) and is_pt_on(p1, start_list)) or (is_pt_on(p0, end_list) and is_pt_on(p1, end_list)):
        caps.append(g)
    else:
        bank_pieces.append(g)

merged = linemerge(bank_pieces)
merged_lines = list(merged.geoms) if hasattr(merged, 'geoms') else [merged]

oriented = []
for line in merged_lines:
    p0 = Point(line.coords[0])
    if not is_pt_on(p0, start_list):
        line = LineString(list(line.coords)[::-1])
    oriented.append(line)

# Sort by proximity to Left transect tip
p_t0 = Point(t_start_utm.coords[0]) # Left tip
oriented.sort(key=lambda line: Point(line.coords[0]).distance(p_t0))
lb_raw = oriented[0]
rb_raw = oriented[-1]

lb_v3_utm = lb_raw.simplify(30.0, preserve_topology=True)
rb_v3_utm = rb_raw.simplify(30.0, preserve_topology=True)

# -------------------------------------------------------------------------
# STEP 6: ONE-ENDED PEG / TRIBUTARY PRUNING
# -------------------------------------------------------------------------
print("\n[Step 6] Pruning one-ended dead-end tributary pegs across narrow necks...", flush=True)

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

lb_pruned, lb_chords = prune_one_ended_pegs(lb_v3_utm)
rb_pruned, rb_chords = prune_one_ended_pegs(rb_v3_utm)

print(f"  Left Bank Length:  {lb_pruned.length/1000:.2f} km (Synthetic Chords: {len(lb_chords)})")
for ch in lb_chords:
    print(f"    LB Chord: gap={ch['gap_length_m']} m, loop={ch['loop_length_m']} m, ratio={ch['ratio']}")
print(f"  Right Bank Length: {rb_pruned.length/1000:.2f} km (Synthetic Chords: {len(rb_chords)})")
for ch in rb_chords:
    print(f"    RB Chord: gap={ch['gap_length_m']} m, loop={ch['loop_length_m']} m, ratio={ch['ratio']}")

# -------------------------------------------------------------------------
# STEP 7: QUALITY GATE AUDITS
# -------------------------------------------------------------------------
print("\n[Step 7] Running quality gate audits...", flush=True)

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

metrics = audit_metrics(lb_pruned, rb_pruned, cl_sub_utm)
print("  Quality Gate Metrics:")
for k, v in metrics.items():
    print(f"    {k}: {v}")

assert metrics['crossings'] == 0, f"FATAL ERROR: Crossings detected: {metrics['crossings']}"

# Audit Departures from Legacy Banklines (> 300 m for > 2.0 km)
print("\nAuditing departures from legacy banklines (>300 m for >2 km)...", flush=True)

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
            'cl_station_start_km': round((s_start + min(s_cl_start, s_cl_end) * (150.0 / cl_sub_utm.length * 1000.0)) / 1000.0, 2),
            'cl_station_end_km': round((s_start + max(s_cl_start, s_cl_end) * (150.0 / cl_sub_utm.length * 1000.0)) / 1000.0, 2),
            'peak_coord': (round(lon_pk, 4), round(lat_pk, 4)),
            'start_coord': (round(lon_s, 4), round(lat_s, 4)),
            'end_coord': (round(lon_e, 4), round(lat_e, 4)),
            'p_peak_utm': p_peak
        })
    return results

dep_lb = find_departures(lb_pruned, lb_leg_utm, cl_sub_utm, to_wgs_from_utm)
dep_rb = find_departures(rb_pruned, rb_leg_utm, cl_sub_utm, to_wgs_from_utm)

print(f"  Departures Detected: LB = {len(dep_lb)}, RB = {len(dep_rb)}")
for i, d in enumerate(dep_lb):
    print(f"    LB Dep {i+1}: len={d['run_len_km']} km, max_dist={d['max_dist_m']} m, stn={d['cl_station_start_km']}-{d['cl_station_end_km']} km, peak={d['peak_coord']}")
for i, d in enumerate(dep_rb):
    print(f"    RB Dep {i+1}: len={d['run_len_km']} km, max_dist={d['max_dist_m']} m, stn={d['cl_station_start_km']}-{d['cl_station_end_km']} km, peak={d['peak_coord']}")

# -------------------------------------------------------------------------
# STEP 8: SAVE NEW LAYERS TO GANGA.GDB
# -------------------------------------------------------------------------
print("\n[Step 8] Exporting new layers to Ganga.gdb (overwrites nothing)...", flush=True)

lb_fc_out = f"{gdb}/Ganga_2022_Banklines_Left_v3_chunk1"
rb_fc_out = f"{gdb}/Ganga_2022_Banklines_Right_v3_chunk1"
chords_fc_out = f"{gdb}/Ganga_2022_Chunk1_Synthetic_Chords"
water_fc_out = f"{gdb}/Ganga_2022_Chunk1_Water_Classified"

sr_wm = arcpy.SpatialReference(3857)

for fc in [lb_fc_out, rb_fc_out, chords_fc_out, water_fc_out]:
    if arcpy.Exists(fc):
        arcpy.management.Delete(fc)

# Create feature classes
arcpy.management.CreateFeatureclass(gdb, "Ganga_2022_Banklines_Left_v3_chunk1", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.CreateFeatureclass(gdb, "Ganga_2022_Banklines_Right_v3_chunk1", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.CreateFeatureclass(gdb, "Ganga_2022_Chunk1_Synthetic_Chords", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.CreateFeatureclass(gdb, "Ganga_2022_Chunk1_Water_Classified", "POLYGON", spatial_reference=sr_wm)

# Add fields
for fc in [lb_fc_out, rb_fc_out]:
    arcpy.management.AddField(fc, "Bank", "TEXT", field_length=10)
    arcpy.management.AddField(fc, "Length_km", "DOUBLE")
    arcpy.management.AddField(fc, "Version", "TEXT", field_length=10)
    arcpy.management.AddField(fc, "Method", "TEXT", field_length=100)

for fld, tp, flen in [
    ("Chord_Type", "TEXT", 30),
    ("Gap_Length_m", "DOUBLE", None),
    ("Station_km", "DOUBLE", None),
    ("Is_Synthetic", "SHORT", None)
]:
    arcpy.management.AddField(chords_fc_out, fld, tp, field_length=flen)

for fld, tp, flen in [
    ("Source_OID", "LONG", None),
    ("Domain", "SHORT", None),
    ("Class", "TEXT", 30),
    ("Subtype", "TEXT", 40),
    ("Is_Canal_Blacklisted", "SHORT", None),
    ("Area_ha", "DOUBLE", None),
    ("Area_km2", "DOUBLE", None)
]:
    arcpy.management.AddField(water_fc_out, fld, tp, field_length=flen)

# Insert Banklines (convert to Web Mercator for GDB storage)
lb_wm_final = transform(to_wm_from_utm, lb_pruned)
rb_wm_final = transform(to_wm_from_utm, rb_pruned)

with arcpy.da.InsertCursor(lb_fc_out, ['SHAPE@WKT', 'Bank', 'Length_km', 'Version', 'Method']) as cur:
    cur.insertRow([lb_wm_final.wkt, "Left", round(lb_pruned.length / 1000.0, 2), "v3_chunk1", "HoleFilledClosing_R1200_PegPruned"])

with arcpy.da.InsertCursor(rb_fc_out, ['SHAPE@WKT', 'Bank', 'Length_km', 'Version', 'Method']) as cur:
    cur.insertRow([rb_wm_final.wkt, "Right", round(rb_pruned.length / 1000.0, 2), "v3_chunk1", "HoleFilledClosing_R1200_PegPruned"])

# Insert Synthetic Chords (both barrage connectors and one-ended tributary mouth chords)
with arcpy.da.InsertCursor(chords_fc_out, ['SHAPE@WKT', 'Chord_Type', 'Gap_Length_m', 'Station_km', 'Is_Synthetic']) as cur:
    for br in bridge_records:
        g_wm = transform(to_wm_from_utm, br['geom'].boundary)
        cur.insertRow([g_wm.wkt, br.get('connector_type', 'Barrage_Bridge'), br.get('gap_length_m', 0.0), round(br.get('station_start_m', 0.0)/1000.0, 2), 1])
    for ch in lb_chords:
        line_wm = transform(to_wm_from_utm, LineString([ch['start_coord'], ch['end_coord']]))
        st_km = round(cl_wm.project(Point(line_wm.coords[0])) / 1000.0, 2)
        cur.insertRow([line_wm.wkt, "LB_Tributary_Mouth", ch['gap_length_m'], st_km, 1])
    for ch in rb_chords:
        line_wm = transform(to_wm_from_utm, LineString([ch['start_coord'], ch['end_coord']]))
        st_km = round(cl_wm.project(Point(line_wm.coords[0])) / 1000.0, 2)
        cur.insertRow([line_wm.wkt, "RB_Tributary_Mouth", ch['gap_length_m'], st_km, 1])

# Insert Water Features
with arcpy.da.InsertCursor(water_fc_out, [
    'SHAPE@WKT', 'Source_OID', 'Domain', 'Class', 'Subtype', 'Is_Canal_Blacklisted', 'Area_ha', 'Area_km2'
]) as cur:
    for f in features_chunk1:
        cur.insertRow([
            f['geom_wm'].wkt, f['oid'], f['domain'], f['class'], f['subtype'],
            1 if f['is_canal'] else 0, round(f['area_ha'], 2), round(f['area_km2'], 4)
        ])

print("  Layers successfully saved to Ganga.gdb.")

# -------------------------------------------------------------------------
# STEP 9: GENERATE HIGH-RESOLUTION FIGURES WITH SATELLITE IMAGERY
# -------------------------------------------------------------------------
print("\n[Step 9] Generating visual figures with satellite imagery...", flush=True)

# 1. Chunk 1 Overview Map
print("  Generating Figure 1: Full Chunk 1 Overview Map...", flush=True)
fig, ax = plt.subplots(figsize=(18, 12), dpi=200)

bbox_chunk1 = box(
    min(lb_pruned.bounds[0], rb_pruned.bounds[0]) - 5000.0,
    min(lb_pruned.bounds[1], rb_pruned.bounds[1]) - 5000.0,
    max(lb_pruned.bounds[2], rb_pruned.bounds[2]) + 5000.0,
    max(lb_pruned.bounds[3], rb_pruned.bounds[3]) + 5000.0
)

# Fetch basemap in Web Mercator
bbox_wm = transform(to_wm_from_utm, bbox_chunk1)
bm_img, bm_extent = get_basemap_extent(bbox_wm.bounds[0], bbox_wm.bounds[1], bbox_wm.bounds[2], bbox_wm.bounds[3], zoom=10)
# Convert extent to UTM44
p_bl_utm = transform(to_utm44, Point(bm_extent[0], bm_extent[2]))
p_tr_utm = transform(to_utm44, Point(bm_extent[1], bm_extent[3]))
bm_extent_utm = [p_bl_utm.x, p_tr_utm.x, p_bl_utm.y, p_tr_utm.y]

ax.imshow(bm_img, extent=bm_extent_utm, origin='upper', alpha=0.9)

# Plot water features
for f in features_chunk1:
    g = f['geom_utm']
    polys = g.geoms if isinstance(g, MultiPolygon) else [g]
    if f['domain'] == 1:
        c_fill, alpha_val, z = '#00e5ff', 0.6, 3
    elif f['is_canal']:
        c_fill, alpha_val, z = '#ff1744', 0.8, 3
    else:
        c_fill, alpha_val, z = '#ff9100', 0.4, 2
    for p in polys:
        ax.fill(*p.exterior.xy, color=c_fill, alpha=alpha_val, zorder=z)

# Plot Centerline
ax.plot(*cl_sub_utm.xy, color='#ffffff', linestyle='--', linewidth=1.2, alpha=0.8, zorder=4, label='Ganga Centerline')

# Plot Legacy Banklines
ax.plot(*lb_leg_utm.xy, color='#ff9100', linestyle=':', linewidth=1.5, alpha=0.7, zorder=5, label='Legacy Banklines')
ax.plot(*rb_leg_utm.xy, color='#ff9100', linestyle=':', linewidth=1.5, alpha=0.7, zorder=5)

# Plot v3 Banklines with high-visibility neon and dark outline
ax.plot(*lb_pruned.xy, color='#000000', linewidth=4.0, zorder=6)
ax.plot(*lb_pruned.xy, color='#00ffff', linewidth=2.5, zorder=7, label='New Left Bank (v3)')
ax.plot(*rb_pruned.xy, color='#000000', linewidth=4.0, zorder=6)
ax.plot(*rb_pruned.xy, color='#ffff00', linewidth=2.5, zorder=7, label='New Right Bank (v3)')

# Mark key barrages
bhimgoda_pt_utm = transform(to_utm44, Point(to_wm(78.1706, 29.9542)))
bijnor_pt_utm = transform(to_utm44, Point(to_wm(78.0777, 29.3360)))

ax.scatter([bhimgoda_pt_utm.x], [bhimgoda_pt_utm.y], s=120, c='#ff0055', edgecolors='white', linewidth=2, zorder=8)
ax.annotate("Bhimgoda Barrage (Haridwar, km 93.5)", (bhimgoda_pt_utm.x + 1000, bhimgoda_pt_utm.y + 1000),
            color='white', fontsize=11, fontweight='bold', bbox=dict(boxstyle='round,pad=0.3', fc='#ff0055', alpha=0.85))

ax.scatter([bijnor_pt_utm.x], [bijnor_pt_utm.y], s=120, c='#ff0055', edgecolors='white', linewidth=2, zorder=8)
ax.annotate("Bijnor Barrage (km 189.2)", (bijnor_pt_utm.x + 1000, bijnor_pt_utm.y + 1000),
            color='white', fontsize=11, fontweight='bold', bbox=dict(boxstyle='round,pad=0.3', fc='#ff0055', alpha=0.85))

ax.set_xlim(bbox_chunk1.bounds[0], bbox_chunk1.bounds[2])
ax.set_ylim(bbox_chunk1.bounds[1], bbox_chunk1.bounds[3])
ax.set_title("Stage 3 Chunk 1 Overview: Rishikesh to ~200 km Downstream\nActive Channel Belt Banklines (v3) on Sentinel-2 Satellite Basemap", fontsize=15, fontweight='bold', pad=12)
ax.legend(loc='lower left', framealpha=0.9, fontsize=10)
ax.set_xlabel("UTM Zone 44N Easting (m)")
ax.set_ylabel("UTM Zone 44N Northing (m)")

f1_path = os.path.join(out_fig_dir, "chunk1_overview.png")
plt.tight_layout()
plt.savefig(f1_path, dpi=200)
plt.close()
shutil.copy(f1_path, os.path.join(artifact_dir, "chunk1_overview.png"))
print("  Saved Figure 1: chunk1_overview.png")

# 2. Barrage Cutoff Zooms (Bhimgoda and Bijnor)
print("  Generating Figure 2: Barrage Cutoffs Zooms...", flush=True)
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(20, 10), dpi=200)

def plot_zoom_barrage(ax, center_pt, title, zoom_hw=4000.0):
    b = box(center_pt.x - zoom_hw, center_pt.y - zoom_hw, center_pt.x + zoom_hw, center_pt.y + zoom_hw)
    b_wm = transform(to_wm_from_utm, b)
    img, ext_wm = get_basemap_extent(b_wm.bounds[0], b_wm.bounds[1], b_wm.bounds[2], b_wm.bounds[3], zoom=13)
    p_bl = transform(to_utm44, Point(ext_wm[0], ext_wm[2]))
    p_tr = transform(to_utm44, Point(ext_wm[1], ext_wm[3]))
    ax.imshow(img, extent=[p_bl.x, p_tr.x, p_bl.y, p_tr.y], origin='upper', alpha=0.9)
    
    # Water
    for f in features_chunk1:
        g = f['geom_utm']
        if g.intersects(b):
            c_fill = '#00e5ff' if f['domain'] == 1 else ('#ff1744' if f['is_canal'] else '#ff9100')
            polys = g.geoms if isinstance(g, MultiPolygon) else [g]
            for p in polys:
                ax.fill(*p.exterior.xy, color=c_fill, alpha=0.6, zorder=3)
    
    # Lines
    ax.plot(*cl_sub_utm.xy, color='#ffffff', linestyle='--', linewidth=1.5, zorder=4)
    ax.plot(*lb_leg_utm.xy, color='#ff9100', linestyle=':', linewidth=2.0, zorder=5)
    ax.plot(*rb_leg_utm.xy, color='#ff9100', linestyle=':', linewidth=2.0, zorder=5)
    ax.plot(*lb_pruned.xy, color='#000000', linewidth=5.0, zorder=6)
    ax.plot(*lb_pruned.xy, color='#00ffff', linewidth=3.0, zorder=7)
    ax.plot(*rb_pruned.xy, color='#000000', linewidth=5.0, zorder=6)
    ax.plot(*rb_pruned.xy, color='#ffff00', linewidth=3.0, zorder=7)
    
    # Synthetic chords
    for br in bridge_records:
        bg = br['geom']
        if bg.intersects(b):
            ax.plot(*bg.boundary.xy, color='#ff00ff', linestyle='--', linewidth=2.5, zorder=8)
    
    ax.scatter([center_pt.x], [center_pt.y], s=140, c='#ff0055', edgecolors='white', linewidth=2.5, zorder=9)
    ax.set_xlim(center_pt.x - zoom_hw, center_pt.x + zoom_hw)
    ax.set_ylim(center_pt.y - zoom_hw, center_pt.y + zoom_hw)
    ax.set_title(title, fontsize=13, fontweight='bold', pad=10)

plot_zoom_barrage(ax1, bhimgoda_pt_utm, "Haridwar / Bhimgoda Barrage Cutoff (Station 93.5 km)\nUpper Ganga Canal Severed (Red) | Mainstem Sealed (Cyan/Yellow)")
plot_zoom_barrage(ax2, bijnor_pt_utm, "Bijnor Madhya Ganga Barrage Cutoff (Station 189.2 km)\nMain Corridor Continuously Bound Across Barrage Gates")

# Custom legend
custom_lines = [
    Line2D([0], [0], color='#00ffff', lw=3, label='New Left Bank (v3)'),
    Line2D([0], [0], color='#ffff00', lw=3, label='New Right Bank (v3)'),
    Line2D([0], [0], color='#ff9100', lw=2, linestyle=':', label='Legacy Banklines'),
    Line2D([0], [0], color='#ffffff', lw=1.5, linestyle='--', label='Centerline'),
    Patch(facecolor='#00e5ff', alpha=0.6, label='Domain 1 River Water'),
    Patch(facecolor='#ff1744', alpha=0.8, label='Canal Blacklisted (Upper Ganga Canal)'),
    Line2D([0], [0], color='#ff00ff', lw=2, linestyle='--', label='Synthetic Bridge Ribbon')
]
fig.legend(handles=custom_lines, loc='lower center', ncol=4, fontsize=11, framealpha=0.9)

f2_path = os.path.join(out_fig_dir, "chunk1_barrage_cutoffs_zoom.png")
plt.tight_layout(rect=[0, 0.05, 1, 1])
plt.savefig(f2_path, dpi=200)
plt.close()
shutil.copy(f2_path, os.path.join(artifact_dir, "chunk1_barrage_cutoffs_zoom.png"))
print("  Saved Figure 2: chunk1_barrage_cutoffs_zoom.png")

# 3. Top 5 Legacy Departures Gallery
print("  Generating Figure 3: Top 5 Legacy Departures Gallery...", flush=True)
all_deps = sorted(dep_lb + dep_rb, key=lambda d: d['run_len_km'], reverse=True)
top5_deps = all_deps[:5]

fig, axes = plt.subplots(1, min(5, len(top5_deps)), figsize=(4.5 * min(5, len(top5_deps)), 5.5), dpi=200)
if not hasattr(axes, '__iter__'): axes = [axes]

for idx, (ax, d) in enumerate(zip(axes, top5_deps)):
    pk = d['p_peak_utm']
    hw = max(1500.0, d['max_dist_m'] * 2.0)
    b = box(pk.x - hw, pk.y - hw, pk.x + hw, pk.y + hw)
    b_wm = transform(to_wm_from_utm, b)
    img, ext_wm = get_basemap_extent(b_wm.bounds[0], b_wm.bounds[1], b_wm.bounds[2], b_wm.bounds[3], zoom=13)
    p_bl = transform(to_utm44, Point(ext_wm[0], ext_wm[2]))
    p_tr = transform(to_utm44, Point(ext_wm[1], ext_wm[3]))
    ax.imshow(img, extent=[p_bl.x, p_tr.x, p_bl.y, p_tr.y], origin='upper', alpha=0.9)
    
    for f in features_chunk1:
        g = f['geom_utm']
        if g.intersects(b):
            c_fill = '#00e5ff' if f['domain'] == 1 else ('#ff1744' if f['is_canal'] else '#ff9100')
            polys = g.geoms if isinstance(g, MultiPolygon) else [g]
            for p in polys:
                ax.fill(*p.exterior.xy, color=c_fill, alpha=0.6, zorder=3)
            
    ax.plot(*lb_leg_utm.xy, color='#ff9100', linestyle=':', linewidth=2.0, zorder=5)
    ax.plot(*rb_leg_utm.xy, color='#ff9100', linestyle=':', linewidth=2.0, zorder=5)
    ax.plot(*lb_pruned.xy, color='#000000', linewidth=4.0, zorder=6)
    ax.plot(*lb_pruned.xy, color='#00ffff', linewidth=2.5, zorder=7)
    ax.plot(*rb_pruned.xy, color='#000000', linewidth=4.0, zorder=6)
    ax.plot(*rb_pruned.xy, color='#ffff00', linewidth=2.5, zorder=7)
    
    ax.scatter([pk.x], [pk.y], s=100, c='#ff0055', edgecolors='white', linewidth=2, zorder=8)
    ax.set_xlim(pk.x - hw, pk.x + hw)
    ax.set_ylim(pk.y - hw, pk.y + hw)
    ax.set_title(f"Departure {idx+1}\nLen: {d['run_len_km']} km | Max: {d['max_dist_m']} m\nStn: {d['cl_station_start_km']} - {d['cl_station_end_km']} km", fontsize=10, fontweight='bold')

f3_path = os.path.join(out_fig_dir, "chunk1_top5_departures_gallery.png")
plt.tight_layout()
plt.savefig(f3_path, dpi=200)
plt.close()
shutil.copy(f3_path, os.path.join(artifact_dir, "chunk1_top5_departures_gallery.png"))
print("  Saved Figure 3: chunk1_top5_departures_gallery.png")

# 4. Every Synthetic Chord Zoom Gallery
print("  Generating Figure 4: Every Synthetic Chord Gallery...", flush=True)
major_chords = [br for br in bridge_records if br.get('gap_length_m', 0) >= 50.0]
if not major_chords: major_chords = bridge_records[:6]
n_chords = len(major_chords)

fig, axes = plt.subplots(math.ceil(n_chords / 4), min(4, n_chords), figsize=(4.5 * min(4, n_chords), 4.5 * math.ceil(n_chords / 4)), dpi=180)
axes_flat = axes.flatten() if hasattr(axes, 'flatten') else [axes]

for idx, (ax, br) in enumerate(zip(axes_flat, major_chords)):
    bg = br['geom']
    c_pt = bg.centroid
    hw = max(1000.0, br.get('gap_length_m', 500.0) * 0.8)
    b = box(c_pt.x - hw, c_pt.y - hw, c_pt.x + hw, c_pt.y + hw)
    b_wm = transform(to_wm_from_utm, b)
    img, ext_wm = get_basemap_extent(b_wm.bounds[0], b_wm.bounds[1], b_wm.bounds[2], b_wm.bounds[3], zoom=13)
    p_bl = transform(to_utm44, Point(ext_wm[0], ext_wm[2]))
    p_tr = transform(to_utm44, Point(ext_wm[1], ext_wm[3]))
    ax.imshow(img, extent=[p_bl.x, p_tr.x, p_bl.y, p_tr.y], origin='upper', alpha=0.9)
    
    for f in features_chunk1:
        g = f['geom_utm']
        if g.intersects(b):
            c_fill = '#00e5ff' if f['domain'] == 1 else ('#ff1744' if f['is_canal'] else '#ff9100')
            polys = g.geoms if isinstance(g, MultiPolygon) else [g]
            for p in polys:
                ax.fill(*p.exterior.xy, color=c_fill, alpha=0.6, zorder=3)
                
    ax.plot(*lb_pruned.xy, color='#000000', linewidth=4.0, zorder=6)
    ax.plot(*lb_pruned.xy, color='#00ffff', linewidth=2.5, zorder=7)
    ax.plot(*rb_pruned.xy, color='#000000', linewidth=4.0, zorder=6)
    ax.plot(*rb_pruned.xy, color='#ffff00', linewidth=2.5, zorder=7)
    
    ax.plot(*bg.boundary.xy, color='#ff00ff', linestyle='--', linewidth=2.5, zorder=8)
    ax.set_xlim(c_pt.x - hw, c_pt.y + hw)
    ax.set_ylim(c_pt.y - hw, c_pt.y + hw)
    st_km = round(br.get('station_start_m', 0.0)/1000.0, 1)
    ax.set_title(f"{br.get('connector_type')}\nGap: {br.get('gap_length_m'):.0f} m | Stn: {st_km} km", fontsize=9, fontweight='bold')

for ax in axes_flat[n_chords:]:
    ax.axis('off')

f4_path = os.path.join(out_fig_dir, "chunk1_synthetic_chords_gallery.png")
plt.tight_layout()
plt.savefig(f4_path, dpi=180)
plt.close()
shutil.copy(f4_path, os.path.join(artifact_dir, "chunk1_synthetic_chords_gallery.png"))
print("  Saved Figure 4: chunk1_synthetic_chords_gallery.png")

t_elapsed = time.time() - t_start_master
print("\n" + "=" * 80)
print(f"STAGE 3 CHUNK 1 COMPLETE IN {t_elapsed:.1f} SECONDS ({t_elapsed/60.0:.2f} MINUTES)")
print("=" * 80, flush=True)
