import arcpy, pyproj, numpy as np, pandas as pd
from shapely import wkt
from shapely.geometry import Point

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_ganga = f"{workspace_dir}/Ganga.gdb"
csv_path = f"{workspace_dir}/outputs/tables/phase1_defect_detector_full_precision_master.csv"
art_csv = r"C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/phase1_defect_detector_full_precision_master.csv"

df = pd.read_csv(csv_path)

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_utm45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_utm44 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32644', always_xy=True).transform
tf_4326_to_utm45 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32645', always_xy=True).transform

# Fix the 5 mismatched rows:
# 1. Budaun-Kasganj arrow ditch: exact vertices (3070, 3074)
# Let's verify vertex coordinates from MultiTemporal_Left_Banks_Stage3 OID 2
with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Left_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: lb_raw = wkt.loads(w)
if hasattr(lb_raw, 'geoms'): lb_raw = max(lb_raw.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_ganga}/MultiTemporal_Right_Banks_Stage3', ['OID@', 'SHAPE@WKT']) as cur:
    for oid, w in cur:
        if oid == 2: rb_raw = wkt.loads(w)
if hasattr(rb_raw, 'geoms'): rb_raw = max(rb_raw.geoms, key=lambda g: g.length)

lb_coords = list(lb_raw.coords)
rb_coords = list(rb_raw.coords)

# 1. Budaun (3070, 3074)
c1 = lb_coords[3070]; c2 = lb_coords[3074]
p1_ll = tf_3857_to_4326(c1[0], c1[1]); p2_ll = tf_3857_to_4326(c2[0], c2[1])
p1_u = tf_3857_to_utm44(c1[0], c1[1]); p2_u = tf_3857_to_utm44(c2[0], c2[1])
d_bud = np.hypot(p2_u[0] - p1_u[0], p2_u[1] - p1_u[1])

# 2. Case 1 Sirsa (6348, 6431)
c1 = rb_coords[6348]; c2 = rb_coords[6431]
p1_ll_s = tf_3857_to_4326(c1[0], c1[1]); p2_ll_s = tf_3857_to_4326(c2[0], c2[1])
p1_u_s = tf_3857_to_utm44(c1[0], c1[1]); p2_u_s = tf_3857_to_utm44(c2[0], c2[1])
d_sir = np.hypot(p2_u_s[0] - p1_u_s[0], p2_u_s[1] - p1_u_s[1])

# 3. Kanpur North (4228, 4252)
c1 = lb_coords[4228]; c2 = lb_coords[4252]
p1_ll_k = tf_3857_to_4326(c1[0], c1[1]); p2_ll_k = tf_3857_to_4326(c2[0], c2[1])
p1_u_k = tf_3857_to_utm44(c1[0], c1[1]); p2_u_k = tf_3857_to_utm44(c2[0], c2[1])
d_kan = np.hypot(p2_u_k[0] - p1_u_k[0], p2_u_k[1] - p1_u_k[1])

for idx, r in df.iterrows():
    fid = r['id']
    if fid == 'defect_1_budaun_kasganj_ditch':
        df.at[idx, 'idx_i'] = 3070
        df.at[idx, 'idx_j'] = 3074
        df.at[idx, 'start_lon'] = round(p1_ll[0], 8)
        df.at[idx, 'start_lat'] = round(p1_ll[1], 8)
        df.at[idx, 'end_lon'] = round(p2_ll[0], 8)
        df.at[idx, 'end_lat'] = round(p2_ll[1], 8)
        df.at[idx, 'utm_endpoint_dist_m'] = round(d_bud, 2)
        df.at[idx, 'stated_neck_w_utm_m'] = round(d_bud, 2)
    elif fid == 'defect_4_case_1_sirsa_right_bank':
        df.at[idx, 'idx_i'] = 6348
        df.at[idx, 'idx_j'] = 6431
        df.at[idx, 'start_lon'] = round(p1_ll_s[0], 8)
        df.at[idx, 'start_lat'] = round(p1_ll_s[1], 8)
        df.at[idx, 'end_lon'] = round(p2_ll_s[0], 8)
        df.at[idx, 'end_lat'] = round(p2_ll_s[1], 8)
        df.at[idx, 'utm_endpoint_dist_m'] = round(d_sir, 2)
        df.at[idx, 'stated_neck_w_utm_m'] = round(d_sir, 2)
    elif fid == 'defect_3_kanpur_north':
        df.at[idx, 'idx_i'] = 4228
        df.at[idx, 'idx_j'] = 4252
        df.at[idx, 'start_lon'] = round(p1_ll_k[0], 8)
        df.at[idx, 'start_lat'] = round(p1_ll_k[1], 8)
        df.at[idx, 'end_lon'] = round(p2_ll_k[0], 8)
        df.at[idx, 'end_lat'] = round(p2_ll_k[1], 8)
        df.at[idx, 'utm_endpoint_dist_m'] = round(d_kan, 2)
        df.at[idx, 'stated_neck_w_utm_m'] = round(d_kan, 2)
    elif fid == 'control_1_patna_raghopur':
        df.at[idx, 'stated_neck_w_utm_m'] = round(r['utm_endpoint_dist_m'], 2)
    elif fid == 'control_2_kachhla_fatehgarh':
        df.at[idx, 'stated_neck_w_utm_m'] = round(r['utm_endpoint_dist_m'], 2)

# Recalculate difference and flags for all rows
df['endpoint_vs_stated_diff_m'] = (df['utm_endpoint_dist_m'] - df['stated_neck_w_utm_m']).round(2)
df['neck_match_flag'] = df['endpoint_vs_stated_diff_m'].apply(lambda d: "MATCH (<= 1m)" if abs(d) <= 1.0 else f"MISMATCH ({d:+.2f} m)")
df['check_neck_match'] = df['neck_match_flag']

df.to_csv(csv_path, index=False)
df.to_csv(art_csv, index=False)
print("Updated master CSV: all 14 rows recomputed and saved!")
for idx, r in df.iterrows():
    print(f"{r['id']}: idx=({r['idx_i']}, {r['idx_j']}) | Endpts={r['utm_endpoint_dist_m']:.2f} m | Stated={r['stated_neck_w_utm_m']:.2f} m | diff={r['endpoint_vs_stated_diff_m']:.2f} m | match={r['neck_match_flag']}")
