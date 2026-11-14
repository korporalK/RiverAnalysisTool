# -*- coding: utf-8 -*-
"""
compute_legacy_vs_new_crosstab.py

Cross-tabulates Legacy Outcome (3,069 Removed / 2,100 Retained) vs.
New Class (MAIN_RIVER, UNCERTAIN, ARTIFICIAL) and New Domain (Domain 1 vs. Domain 0).
Extracts the 30 largest features in both off-diagonal cells:
1. Legacy Removed -> New Domain 1 (Recovered Water)
2. Legacy Retained -> New Domain 0 (Newly Excluded Water)
"""

import os, json, csv, arcpy, pyproj
from shapely import wkt
from shapely.geometry import MultiPolygon
from shapely.ops import transform

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
diag_fc = f'{gdb}/Diagnostic_2022_Removed_Water_Features'
class_fc = f'{gdb}/Ganga_2022_Classified_Water_Features'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, 'EPSG:32644', always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, 'EPSG:32645', always_xy=True).transform

# 1. Load legacy removed IDs from Diagnostic layer
legacy_removed_ids = set()
with arcpy.da.SearchCursor(diag_fc, ['Orig_Feature_ID']) as cur:
    for r in cur:
        legacy_removed_ids.add(r[0])
print(f"Total legacy removed features in diagnostic layer: {len(legacy_removed_ids)}")

# 2. Load classified features
classified = {}
with arcpy.da.SearchCursor(class_fc, ['Orig_Feature_ID', 'CLASS', 'In_Bankline_Domain', 'Sub_Type', 'SCORE', 'REASON_CODE', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        oid = r[0]
        c_class = r[1]
        domain = r[2]
        sub_type = r[3]
        score = r[4]
        reason = r[5]
        a3857 = r[6]
        wkt_str = r[7]
        
        geom = wkt.loads(wkt_str)
        lon, lat = to_wgs84(geom.centroid.x, geom.centroid.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        g_utm = transform(trans, geom)
        g_area = g_utm.area
        
        legacy_status = "REMOVED" if oid in legacy_removed_ids else "RETAINED"
        
        classified[oid] = {
            'oid': oid,
            'legacy_status': legacy_status,
            'class': c_class,
            'domain': domain,
            'sub_type': sub_type,
            'score': score,
            'reason': reason,
            'lon': round(lon, 4),
            'lat': round(lat, 4),
            'area_3857_ha': round(a3857 / 1e4, 2),
            'ground_area_ha': round(g_area / 1e4, 2)
        }

print(f"Total classified features loaded: {len(classified)}")

# 3. Compute cross-tabulation
# Rows: Legacy REMOVED, Legacy RETAINED
# Cols: (CLASS, Domain)
crosstab = {}
for oid, item in classified.items():
    leg = item['legacy_status']
    c_cls = item['class']
    dom = item['domain']
    key = (leg, c_cls, dom)
    if key not in crosstab:
        crosstab[key] = {'count': 0, 'ground_ha': 0.0, 'area_3857_ha': 0.0, 'oids': []}
    crosstab[key]['count'] += 1
    crosstab[key]['ground_ha'] += item['ground_area_ha']
    crosstab[key]['area_3857_ha'] += item['area_3857_ha']
    crosstab[key]['oids'].append(oid)

print("\n" + "=" * 110)
print("LEGACY vs. NEW CLASSIFICATION & BANKLINE DOMAIN CROSS-TABULATION")
print("=" * 110)
print(f"{'Legacy Status':<15} | {'New CLASS':<12} | {'New Domain':<12} | {'Count':<8} | {'Ground Area (km²)':<18} | {'Web Mercator (km²)'}")
print("-" * 110)

summary_2x2 = {
    ('REMOVED', 0): {'count': 0, 'ground_km2': 0.0},
    ('REMOVED', 1): {'count': 0, 'ground_km2': 0.0},
    ('RETAINED', 0): {'count': 0, 'ground_km2': 0.0},
    ('RETAINED', 1): {'count': 0, 'ground_km2': 0.0}
}

for (leg, c_cls, dom), v in sorted(crosstab.items()):
    g_km2 = v['ground_ha'] / 100.0
    wm_km2 = v['area_3857_ha'] / 100.0
    print(f"{leg:<15} | {c_cls:<12} | Domain {dom:<5} | {v['count']:<8} | {g_km2:<18.2f} | {wm_km2:.2f}")
    summary_2x2[(leg, dom)]['count'] += v['count']
    summary_2x2[(leg, dom)]['ground_km2'] += g_km2

print("-" * 110)
print("\nCONCISE 2x2 DOMAIN SUMMARY:")
print(f"Legacy REMOVED -> New Domain 0 (Concordant Drop):   {summary_2x2[('REMOVED', 0)]['count']} features | {summary_2x2[('REMOVED', 0)]['ground_km2']:.2f} km² ground")
print(f"Legacy REMOVED -> New Domain 1 (RECOVERED WATER):   {summary_2x2[('REMOVED', 1)]['count']} features | {summary_2x2[('REMOVED', 1)]['ground_km2']:.2f} km² ground")
print(f"Legacy RETAINED -> New Domain 0 (NEWLY EXCLUDED):   {summary_2x2[('RETAINED', 0)]['count']} features | {summary_2x2[('RETAINED', 0)]['ground_km2']:.2f} km² ground")
print(f"Legacy RETAINED -> New Domain 1 (Concordant Keep):   {summary_2x2[('RETAINED', 1)]['count']} features | {summary_2x2[('RETAINED', 1)]['ground_km2']:.2f} km² ground")
print("=" * 110)

# 4. Extract Top 30 in Off-Diagonal Cell A: Legacy REMOVED -> New Domain 1 (Recovered Water)
recovered = [item for item in classified.values() if item['legacy_status'] == 'REMOVED' and item['domain'] == 1]
recovered.sort(key=lambda x: x['ground_area_ha'], reverse=True)
top30_recovered = recovered[:30]

# 5. Extract Top 30 in Off-Diagonal Cell B: Legacy RETAINED -> New Domain 0 (Newly Excluded Water)
newly_excluded = [item for item in classified.values() if item['legacy_status'] == 'RETAINED' and item['domain'] == 0]
newly_excluded.sort(key=lambda x: x['ground_area_ha'], reverse=True)
top30_newly_excluded = newly_excluded[:30]

# Save JSON and CSV
with open('outputs/tables/top30_recovered_legacy_removed_new_domain1.json', 'w') as f:
    json.dump(top30_recovered, f, indent=2)

with open('outputs/tables/top30_recovered_legacy_removed_new_domain1.csv', 'w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=['rank', 'oid', 'lon', 'lat', 'class', 'sub_type', 'ground_area_ha', 'area_3857_ha', 'score', 'reason'])
    writer.writeheader()
    for i, r in enumerate(top30_recovered):
        row = {'rank': i+1}
        row.update({k: r[k] for k in ['oid', 'lon', 'lat', 'class', 'sub_type', 'ground_area_ha', 'area_3857_ha', 'score', 'reason']})
        writer.writerow(row)

with open('outputs/tables/top30_newly_excluded_legacy_retained_new_domain0.json', 'w') as f:
    json.dump(top30_newly_excluded, f, indent=2)

with open('outputs/tables/top30_newly_excluded_legacy_retained_new_domain0.csv', 'w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=['rank', 'oid', 'lon', 'lat', 'class', 'sub_type', 'ground_area_ha', 'area_3857_ha', 'score', 'reason'])
    writer.writeheader()
    for i, r in enumerate(top30_newly_excluded):
        row = {'rank': i+1}
        row.update({k: r[k] for k in ['oid', 'lon', 'lat', 'class', 'sub_type', 'ground_area_ha', 'area_3857_ha', 'score', 'reason']})
        writer.writerow(row)

print(f"\nSaved Top 30 Recovered ({len(top30_recovered)} items) to outputs/tables/top30_recovered_legacy_removed_new_domain1.csv")
print(f"Saved Top 30 Newly Excluded ({len(top30_newly_excluded)} items) to outputs/tables/top30_newly_excluded_legacy_retained_new_domain0.csv")
