# -*- coding: utf-8 -*-
"""
audit_canals_vs_oxbows.py

Inspects geometric properties (centerline length, chord, straightness, sinuosity, width, width CV)
across long, narrow features in the corridor to derive robust, non-overfitted thresholds.
"""

import arcpy, pyproj, json
import numpy as np
from shapely import wkt
from shapely.geometry import MultiPolygon
from shapely.ops import transform
from test_proper_centerline import extract_channel_centerline

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, 'EPSG:32644', always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, 'EPSG:32645', always_xy=True).transform

with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    c_line = wkt.loads(next(cur)[0])
    if hasattr(c_line, 'geoms'):
        from shapely.geometry import LineString
        c_line = LineString([c for g in c_line.geoms for c in g.coords])

print("Scanning all long narrow features (Length >= 1,000m, Width <= 120m, Aspect >= 10)...")
features = []

with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']) as cur:
    for r in cur:
        oid = r[0]
        a = r[1]
        p = r[2]
        w_est = 2.0 * a / max(1.0, p)
        l_est = p / 2.0
        if l_est >= 1000.0 and w_est <= 150.0 and (l_est / max(1.0, w_est)) >= 8.0:
            features.append((oid, a, p, r[3]))

print(f"Found {len(features)} candidate elongated features.")

results = []
for oid, a, p, wkt_str in features:
    geom = wkt.loads(wkt_str)
    if isinstance(geom, MultiPolygon):
        geom = max(geom.geoms, key=lambda g: g.area)
    lon, lat = to_wgs84(geom.centroid.x, geom.centroid.y)
    trans = to_utm45 if lon >= 84.0 else to_utm44
    p_utm = transform(trans, geom)
    
    dist_c = c_line.distance(geom)
    res = extract_channel_centerline(p_utm, sample_step=30.0)
    if res:
        cline, plen, chord, sinu, strt, wcv, mwid = res
        results.append({
            'oid': oid,
            'lon': round(lon, 4),
            'lat': round(lat, 4),
            'dist_c_m': round(dist_c, 1),
            'centerline_m': round(plen, 1),
            'chord_m': round(chord, 1),
            'sinuosity': round(sinu, 3),
            'straightness': round(strt, 3),
            'mean_width_m': round(mwid, 1),
            'width_cv': round(wcv, 3)
        })

print(f"Successfully computed centerline metrics for {len(results)} features.")

# Sort by centerline length
results.sort(key=lambda x: x['centerline_m'], reverse=True)

print(f"\n{'OID':<6} | {'Lon':<8} | {'Lat':<8} | {'Dist Ctr (m)':<12} | {'Centerline (m)':<15} | {'Chord (m)':<11} | {'Sinuosity':<10} | {'Straightness':<13} | {'Width (m)':<10} | {'Width CV':<9}")
print("-" * 125)
for r in results[:25]:
    print(f"{r['oid']:<6} | {r['lon']:<8.4f} | {r['lat']:<8.4f} | {r['dist_c_m']:<12.1f} | {r['centerline_m']:<15.1f} | {r['chord_m']:<11.1f} | {r['sinuosity']:<10.3f} | {r['straightness']:<13.3f} | {r['mean_width_m']:<10.1f} | {r['width_cv']:<9.3f}")

with open('outputs/tables/candidate_elongated_features_metrics.json', 'w') as f:
    json.dump(results, f, indent=2)
print("Saved outputs/tables/candidate_elongated_features_metrics.json")
