import pandas as pd

df = pd.read_csv('outputs/tables/frozen_baseline_classified_water_features.csv')
for oid in [85, 87, 317]:
    m = df[df['source_oids'].str.contains(f'\\b{oid}\\b')]
    if len(m) > 0:
        r = m.iloc[0]
        print(f"OID {oid}: Dedup_ID={r['dedup_id']}, OIDs={r['source_oids']}, Lon={r['wgs84_lon']:.4f}, Lat={r['wgs84_lat']:.4f}, Area={r['area_ha']:.2f} ha, Class={r['class']}, Subtype={r['subtype']}, Domain={r['in_bankline_domain']}, DistRiver={r['min_dist_river_m']:.1f} m")
    else:
        print(f"OID {oid} not found")
