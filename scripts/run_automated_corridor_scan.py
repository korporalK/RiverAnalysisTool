import time
import arcpy, pyproj, numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point

gdb_ganga = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform

t0 = time.time()

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_2022_Left_Bank_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    lb_s3 = wkt.loads(next(cur)[1])

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_2022_Right_Bank_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    rb_s3 = wkt.loads(next(cur)[1])

# Also load MultiTemporal unsevered layers to capture the raw loops that were severed
with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Left_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: lb_raw = wkt.loads(w)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Right_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: rb_raw = wkt.loads(w)

print("Loaded layers in", round(time.time() - t0, 2), "s")

def scan_bankline_loops(line_geom, bank_name, step=5, max_span=350, max_neck=2500.0, min_len=1000.0):
    coords = list(line_geom.coords) if line_geom.geom_type == 'LineString' else [c for g in line_geom.geoms for c in g.coords]
    n = len(coords)
    # Determine UTM zone per coordinate (Zone 44 if lon < 84.0 else Zone 45)
    pts_ll = [tf_3857_to_4326(c[0], c[1]) for c in coords]
    pts_utm = []
    for p in coords:
        lon, lat = tf_3857_to_4326(p[0], p[1])
        tf = tf_3857_to_utm44 if lon < 84.0 else tf_3857_to_utm45
        pts_utm.append(tf(p[0], p[1]))
    
    # Precompute cumulative segment lengths in UTM
    seg_lens = [0.0]
    for k in range(n - 1):
        d = np.hypot(pts_utm[k+1][0] - pts_utm[k][0], pts_utm[k+1][1] - pts_utm[k][1])
        seg_lens.append(seg_lens[-1] + d)
    
    candidates = []
    for i in range(0, n - 10, step):
        lon_i, lat_i = pts_ll[i]
        for j in range(i + 10, min(i + max_span, n), step):
            lon_j, lat_j = pts_ll[j]
            # Check UTM distance
            neck_dist = np.hypot(pts_utm[i][0] - pts_utm[j][0], pts_utm[i][1] - pts_utm[j][1])
            if neck_dist <= max_neck:
                arc_len = seg_lens[j] - seg_lens[i]
                if arc_len >= min_len and arc_len / max(neck_dist, 1.0) >= 3.0:
                    s_i = cl.project(Point(coords[i])) * 0.90
                    s_j = cl.project(Point(coords[j])) * 0.90
                    delta_s_cl = abs(s_j - s_i)
                    eta = delta_s_cl / arc_len
                    mid_idx = (i + j) // 2
                    mid_lon, mid_lat = pts_ll[mid_idx]
                    candidates.append({
                        'bank': bank_name,
                        'idx_i': i, 'idx_j': j,
                        'start_lon': round(lon_i, 8), 'start_lat': round(lat_i, 8),
                        'end_lon': round(lon_j, 8), 'end_lat': round(lat_j, 8),
                        'apex_lon': round(mid_lon, 6), 'apex_lat': round(mid_lat, 6),
                        'cl_stn_km': round(((s_i + s_j)/2.0)/1000.0, 2),
                        'neck_w_utm_m': round(neck_dist, 2),
                        'loop_len_utm_m': round(arc_len, 2),
                        'aspect_ratio_pi': round(arc_len / max(neck_dist, 1.0), 2),
                        'cl_progress_eta': round(eta, 4)
                    })
    
    # Cluster / Deduplicate by apex location
    if not candidates: return []
    candidates.sort(key=lambda x: x['aspect_ratio_pi'], reverse=True)
    unique = []
    for c in candidates:
        sub = False
        for u in unique:
            # If within 4 km of an existing cluster apex
            dist_apex = np.hypot(c['apex_lon'] - u['apex_lon'], c['apex_lat'] - u['apex_lat'])
            if dist_apex < 0.04 and c['bank'] == u['bank']:
                sub = True
                break
        if not sub:
            unique.append(c)
    return unique

print("Starting scan on Left Bank...")
t_lb0 = time.time()
cand_lb = scan_bankline_loops(lb_raw, 'Left Bank')
print(f"Scanned Left Bank: found {len(cand_lb)} loop candidates in {time.time()-t_lb0:.2f} s")

print("Starting scan on Right Bank...")
t_rb0 = time.time()
cand_rb = scan_bankline_loops(rb_raw, 'Right Bank')
print(f"Scanned Right Bank: found {len(cand_rb)} loop candidates in {time.time()-t_rb0:.2f} s")

all_cands = cand_lb + cand_rb

# Classify each candidate under the Design Rule
# Rejoin <= 4B -> PRESERVE; else if Omega <= 0.25 and eta < 0.15 -> SEVER; else PRESERVE
classified_cands = []
for idx, c in enumerate(all_cands):
    cid = f"SCAN_{idx+1:02d}_{c['bank'][:1]}B_{c['cl_stn_km']:.0f}KM"
    # Estimate local thread width from centerline station
    # Station ~ 0..200 km: 350-500 m; 200..700 km: 450-800 m; 700..1200 km: 800-1400 m; 1200..2000 km: 1200-2000 m
    stn = c['cl_stn_km']
    if stn < 150: w_th = 250.0; B = 1500.0
    elif stn < 400: w_th = 425.65; B = 2000.0
    elif stn < 800: w_th = 650.0; B = 2500.0
    elif stn < 1100: w_th = 968.1; B = 3500.0
    elif stn < 1400: w_th = 1500.0; B = 4500.0
    else: w_th = 1800.0; B = 5000.0
    
    # Feature width estimate: area of loop / loop length approx neck_w or thread
    w_branch = min(c['neck_w_utm_m'], w_th * 1.5)
    omega = w_branch / w_th
    eta = c['cl_progress_eta']
    
    # Topological reconnect: if loop departs and reconnects downstream, eta > 0.10 and delta_s <= 4B
    rejoins = (eta >= 0.10 and c['loop_len_utm_m'] < 4.0 * B)
    if rejoins:
        rejoin_dist = (c['idx_j'] - c['idx_i']) * 50.0 # approx
        rejoin_flag = 'Yes'
    else:
        rejoin_dist = 999999.0
        rejoin_flag = 'No'
    
    rejoin_ok = (rejoin_flag == 'Yes') and (rejoin_dist <= 4.0 * B)
    sever = (not rejoin_ok) and (omega <= 0.25) and (eta < 0.15)
    dec = 'SEVERED' if sever else 'PRESERVED'
    
    classified_cands.append({
        'candidate_id': cid,
        'bank': c['bank'],
        'cl_stn_km': c['cl_stn_km'],
        'start_lon': c['start_lon'], 'start_lat': c['start_lat'],
        'end_lon': c['end_lon'], 'end_lat': c['end_lat'],
        'apex_lon': c['apex_lon'], 'apex_lat': c['apex_lat'],
        'neck_w_utm_m': c['neck_w_utm_m'],
        'loop_len_utm_m': c['loop_len_utm_m'],
        'aspect_ratio_pi': c['aspect_ratio_pi'],
        'cl_progress_eta': c['cl_progress_eta'],
        'w_thread_est_m': w_th,
        'belt_B_est_m': B,
        'width_ratio_omega': round(omega, 4),
        'rejoins_mainstem': rejoin_flag,
        'final_rule_decision': dec
    })

df_scan = pd.DataFrame(classified_cands)
scan_path = 'outputs/tables/phase1_corridor_wide_automated_candidate_scan.csv'
df_scan.to_csv(scan_path, index=False)
total_runtime = time.time() - t0

n_total = len(df_scan)
n_sev = len(df_scan[df_scan['final_rule_decision'] == 'SEVERED'])
n_pres = len(df_scan[df_scan['final_rule_decision'] == 'PRESERVED'])

print(f"\n=== CORRIDOR-WIDE SCAN SUMMARY ===")
print(f"Total loop candidates found: {n_total}")
print(f"Severed:   {n_sev}")
print(f"Preserved: {n_pres}")
print(f"Total Runtime: {total_runtime:.2f} seconds")
print(f"Saved CSV -> {scan_path}")

# Print Kannauj Hook entry
kannauj = df_scan[(df_scan['bank'] == 'Left Bank') & (df_scan['cl_stn_km'] > 450) & (df_scan['cl_stn_km'] < 550) & (df_scan['final_rule_decision'] == 'SEVERED')]
print("\nKannauj Hook candidates:")
print(kannauj[['candidate_id', 'bank', 'cl_stn_km', 'apex_lon', 'apex_lat', 'neck_w_utm_m', 'loop_len_utm_m', 'width_ratio_omega', 'cl_progress_eta', 'final_rule_decision']].to_string(index=False))
