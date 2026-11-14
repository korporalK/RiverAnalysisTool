# -*- coding: utf-8 -*-
import arcpy, pyproj, json
from shapely import wkt
from shapely.ops import transform

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
fc = f'{gdb}/Ganga_2022_Classified_Water_Features'

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

stats = {}
with arcpy.da.SearchCursor(fc, ['CLASS', 'Sub_Type', 'In_Bankline_Domain', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for c, s, d, a3857, wkt_str in cur:
        geom = wkt.loads(wkt_str)
        lon, lat = to_wgs84(geom.centroid.x, geom.centroid.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        g_utm = transform(trans, geom)
        g_area = g_utm.area
        key = (c, s, d)
        if key not in stats:
            stats[key] = {'count': 0, 'area_3857_m2': 0.0, 'area_ground_m2': 0.0}
        stats[key]['count'] += 1
        stats[key]['area_3857_m2'] += a3857
        stats[key]['area_ground_m2'] += g_area

print(f"{'CLASS':<12} | {'Sub_Type':<26} | {'Domain':<6} | {'Count':<6} | {'Area 3857 (km2)':<16} | {'Ground Area (km2)':<16}")
print("-" * 95)
tot_cnt = 0
tot_3857 = 0.0
tot_ground = 0.0
for (c, s, d), v in sorted(stats.items()):
    cnt = v['count']
    a3857_km2 = v['area_3857_m2'] / 1e6
    g_km2 = v['area_ground_m2'] / 1e6
    print(f"{c:<12} | {s:<26} | {d:<6} | {cnt:<6} | {a3857_km2:<16.2f} | {g_km2:<16.2f}")
    tot_cnt += cnt
    tot_3857 += a3857_km2
    tot_ground += g_km2
print("-" * 95)
print(f"{'TOTAL':<12} | {'':<26} | {'':<6} | {tot_cnt:<6} | {tot_3857:<16.2f} | {tot_ground:<16.2f}")
