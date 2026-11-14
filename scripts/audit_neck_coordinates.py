import pandas as pd, pyproj, numpy as np

df = pd.read_csv('outputs/tables/phase1_defect_detector_full_precision_master.csv')
tf44 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32644', always_xy=True).transform
tf45 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32645', always_xy=True).transform

for idx, r in df.iterrows():
    z = int(r['utm_zone'])
    tf = tf44 if z == 44 else tf45
    p1 = tf(float(r['start_lon']), float(r['start_lat']))
    p2 = tf(float(r['end_lon']), float(r['end_lat']))
    d = np.hypot(p1[0] - p2[0], p1[1] - p2[1])
    stated = float(r['stated_neck_w_utm_m'])
    diff = abs(d - stated)
    flag = 'PASS' if diff <= 1.0 else f'MISMATCH ({diff:.2f} m)'
    print(f"{r['id']:32s} | Coords dist: {d:8.2f} m | Stated: {stated:8.2f} m | {flag}")
