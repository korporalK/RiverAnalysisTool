import pandas as pd

df = pd.read_csv('outputs/tables/frozen_baseline_classified_water_features.csv')
belt_interior = df[df['subtype'] == 'BELT_INTERIOR_ISOLATED']

reaches = {
    'Patna Reach (85.0E - 85.4E)': (85.0, 85.4),
    'Mokama Reach (85.6E - 86.1E)': (85.6, 86.1),
    'Bhagalpur Reach (86.7E - 87.3E)': (86.7, 87.3)
}

print('=== DOMAIN 0 BELT-INTERIOR FEATURES IN WIDE REACHES ===')
for rname, (lmin, lmax) in reaches.items():
    sub = belt_interior[(belt_interior['wgs84_lon'] >= lmin) & (belt_interior['wgs84_lon'] <= lmax)]
    cnt = len(sub)
    area_km2 = sub['area_ground_km2'].sum()
    area_ha = sub['area_ha'].sum()
    print(f'{rname}: Count = {cnt}, Area = {area_km2:.4f} km2 ({area_ha:.2f} ha)')

print(f'Corridor-wide BELT_INTERIOR_ISOLATED: Count = {len(belt_interior)}, Area = {belt_interior["area_ground_km2"].sum():.4f} km2 ({belt_interior["area_ha"].sum():.2f} ha)')
