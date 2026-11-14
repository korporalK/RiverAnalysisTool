import pandas as pd
df = pd.read_csv('outputs/tables/phase1_defect_detector_full_precision_master.csv')
for idx, r in df.iterrows():
    print(f"{r['id']}: {r['feature_name']} | idx=({r['idx_i']}, {r['idx_j']}) | Endpts={r['utm_endpoint_dist_m']:.2f} m | Stated={r['stated_neck_w_utm_m']:.2f} m | diff={r['endpoint_vs_stated_diff_m']:.2f} m | match={r['neck_match_flag']}")
