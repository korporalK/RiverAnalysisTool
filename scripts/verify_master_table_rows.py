import pandas as pd, pyproj, math

df = pd.read_csv('outputs/tables/phase1_defect_detector_full_precision_master.csv')
tf44 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32644', always_xy=True).transform
tf45 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32645', always_xy=True).transform

print(f"{'ID':32} | {'Chord (m)':9} | {'CoordDist':9} | {'Diff':5} | {'L (m)':9} | {'Net Change':10} | {'Decision':9}")
print("-" * 95)
for idx, r in df.iterrows():
    tf = tf44 if r['utm_zone'] == 44 else tf45
    p1 = tf(r['start_lon'], r['start_lat'])
    p2 = tf(r['end_lon'], r['end_lat'])
    d_coord = round(math.hypot(p2[0]-p1[0], p2[1]-p1[1]), 2)
    diff = round(d_coord - r['chord_utm_m'], 2)
    print(f"{r['id']:32} | {r['chord_utm_m']:9.2f} | {d_coord:9.2f} | {diff:5.2f} | {r['loop_len_utm_m']:9.2f} | {r['net_reduction_utm_m']:10.2f} | {r['final_rule_decision']:9}")
