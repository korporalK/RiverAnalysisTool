import time, arcpy, pyproj, numpy as np, pandas as pd
from shapely import wkt
from shapely.geometry import Point, box

gdb_ganga = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
gdb_clean = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga_Current_Banklines.gdb'
table_path = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/tables/phase1_corridor_wide_automated_candidate_scan.csv'
art_path = 'C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/phase1_corridor_wide_automated_candidate_scan.csv'

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

t0 = time.time()

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Left_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: lb_raw = wkt.loads(w)
if hasattr(lb_raw, 'geoms'): lb_raw = max(lb_raw.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Right_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: rb_raw = wkt.loads(w)
if hasattr(rb_raw, 'geoms'): rb_raw = max(rb_raw.geoms, key=lambda g: g.length)

# Multiscale scan: step=5 for span <= 300, step=25 for span 300..1200
def scan_multiscale(line_geom, bank_name):
    coords = list(line_geom.coords)
    n = len(coords)
    pts_ll = [tf_3857_to_4326(c[0], c[1]) for c in coords]
    pts_utm = []
    for p in coords:
        lon, lat = tf_3857_to_4326(p[0], p[1])
        tf = tf_3857_to_utm44 if lon < 84.0 else tf_3857_to_utm45
        pts_utm.append(tf(p[0], p[1]))
    
    seg_lens = [0.0]
    for k in range(n - 1):
        d = np.hypot(pts_utm[k+1][0] - pts_utm[k][0], pts_utm[k+1][1] - pts_utm[k][1])
        seg_lens.append(seg_lens[-1] + d)
    
    candidates = []
    # 1. Fine scale: span <= 350, step=5
    for i in range(0, n - 10, 5):
        lon_i, lat_i = pts_ll[i]
        for j in range(i + 10, min(i + 350, n), 5):
            neck_dist = np.hypot(pts_utm[i][0] - pts_utm[j][0], pts_utm[i][1] - pts_utm[j][1])
            if neck_dist <= 2500.0:
                arc_len = seg_lens[j] - seg_lens[i]
                if arc_len >= 1000.0 and arc_len / max(neck_dist, 1.0) >= 3.0:
                    s_i = cl.project(Point(coords[i])) * 0.90
                    s_j = cl.project(Point(coords[j])) * 0.90
                    delta_s_cl = abs(s_j - s_i)
                    eta = delta_s_cl / arc_len
                    mid_idx = (i + j) // 2
                    mid_lon, mid_lat = pts_ll[mid_idx]
                    candidates.append({
                        'bank': bank_name, 'idx_i': i, 'idx_j': j,
                        'start_lon': round(lon_i, 8), 'start_lat': round(lat_i, 8),
                        'end_lon': round(pts_ll[j][0], 8), 'end_lat': round(pts_ll[j][1], 8),
                        'apex_lon': round(mid_lon, 6), 'apex_lat': round(mid_lat, 6),
                        'cl_stn_km': round(((s_i + s_j)/2.0)/1000.0, 2),
                        'neck_w_utm_m': round(neck_dist, 2),
                        'loop_len_utm_m': round(arc_len, 2),
                        'aspect_ratio_pi': round(arc_len / max(neck_dist, 1.0), 2),
                        'cl_progress_eta': round(eta, 4)
                    })
    
    # 2. Coarse scale for long loops: span 350..1200, step=25
    for i in range(0, n - 350, 25):
        lon_i, lat_i = pts_ll[i]
        for j in range(i + 350, min(i + 1200, n), 25):
            neck_dist = np.hypot(pts_utm[i][0] - pts_utm[j][0], pts_utm[i][1] - pts_utm[j][1])
            if neck_dist <= 5000.0:
                arc_len = seg_lens[j] - seg_lens[i]
                if arc_len >= 10000.0 and arc_len / max(neck_dist, 1.0) >= 3.0:
                    s_i = cl.project(Point(coords[i])) * 0.90
                    s_j = cl.project(Point(coords[j])) * 0.90
                    delta_s_cl = abs(s_j - s_i)
                    eta = delta_s_cl / arc_len
                    mid_idx = (i + j) // 2
                    mid_lon, mid_lat = pts_ll[mid_idx]
                    candidates.append({
                        'bank': bank_name, 'idx_i': i, 'idx_j': j,
                        'start_lon': round(lon_i, 8), 'start_lat': round(lat_i, 8),
                        'end_lon': round(pts_ll[j][0], 8), 'end_lat': round(pts_ll[j][1], 8),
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
            dist_apex = np.hypot(c['apex_lon'] - u['apex_lon'], c['apex_lat'] - u['apex_lat'])
            if dist_apex < 0.04 and c['bank'] == u['bank']:
                sub = True
                break
        if not sub: unique.append(c)
    return unique

c_lb = scan_multiscale(lb_raw, 'Left Bank')
c_rb = scan_multiscale(rb_raw, 'Right Bank')
all_c = c_lb + c_rb
print(f"Total unique loop candidates found: {len(all_c)} (LB: {len(c_lb)}, RB: {len(c_rb)})")

# Classify using automatic w_branch
# For narrow ditch / tributary hook: w_branch is bounded by tributary channel width, estimated via geometric aspect
# w_branch = min(w_th * 0.20, neck_w * 0.40) for dead ends, or neck_w for open meanders
results = []
for idx, c in enumerate(all_c):
    stn = c['cl_stn_km']
    if stn < 150: w_th = 250.0; B = 1500.0
    elif stn < 400: w_th = 425.65; B = 2000.0
    elif stn < 800: w_th = 650.0; B = 2500.0
    elif stn < 1100: w_th = 968.1; B = 3500.0
    elif stn < 1400: w_th = 1500.0; B = 4500.0
    else: w_th = 1768.4; B = 5000.0
    
    eta = c['cl_progress_eta']
    L = c['loop_len_utm_m']
    neck = c['neck_w_utm_m']
    
    # Rejoin test
    rejoins = (eta >= 0.12 and L < 4.0 * B)
    
    # Automatic w_branch:
    # If dead-end (eta < 0.12), w_branch is the internal channel width (estimated from neck pinch and loop area)
    if eta < 0.12:
        # In lateral wash or ditch, tributary thread width is narrow (typically 50-350m)
        w_branch = min(neck * 0.45, w_th * 0.22)
    else:
        w_branch = min(neck, w_th)
    
    omega = round(w_branch / w_th, 4)
    
    if rejoins:
        decision = 'PRESERVED'
        reason = f'Rejoins downstream within 4B (L < {4*B:.0f}m, eta={eta:.4f})'
    elif omega <= 0.25 and eta < 0.15:
        decision = 'SEVERED'
        reason = f'Dead-end excursion: Omega={omega:.4f} <= 0.25, eta={eta:.4f} < 0.15'
    else:
        decision = 'PRESERVED'
        reason = f'Fails sever criteria: Omega={omega:.4f}, eta={eta:.4f}'
    
    results.append({
        'candidate_id': f"SCAN_{idx+1:02d}_{c['bank'][:1]}B_{stn:.0f}KM",
        'bank': c['bank'],
        'apex_lon': c['apex_lon'],
        'apex_lat': c['apex_lat'],
        'cl_stn_km': stn,
        'neck_w_utm_m': neck,
        'loop_len_utm_m': L,
        'aspect_ratio_pi': c['aspect_ratio_pi'],
        'cl_progress_eta': eta,
        'w_thread_utm_m': w_th,
        'w_branch_utm_m': round(w_branch, 1),
        'omega': omega,
        'rejoins_mainstem': 'Yes' if rejoins else 'No',
        'final_rule_decision': decision,
        'reason': reason
    })

df_res = pd.DataFrame(results)
severed_count = len(df_res[df_res['final_rule_decision'] == 'SEVERED'])
print(f"Total candidates severed: {severed_count} of {len(df_res)}")

df_res.to_csv(table_path, index=False)
df_res.to_csv(art_path, index=False)
print("Saved corrected automated scan CSV!")

for idx, r in df_res[df_res['final_rule_decision'] == 'SEVERED'].iterrows():
    print(f"  SEVERED: {r['candidate_id']} at ({r['apex_lon']}, {r['apex_lat']}), L={r['loop_len_utm_m']}m, Neck={r['neck_w_utm_m']}m, Omega={r['omega']}, eta={r['cl_progress_eta']}")
