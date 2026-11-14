# -*- coding: utf-8 -*-
"""
compute_negative_controls_metrics.py

Detailed Ground Morphometric Audit of the 5 Negative Controls:
1. Haridwar UGC (OID 87)
2. Narora LGC (OID 292)
3. Buxar Drain (OID 1510)
4. Mokama South Pit (Diagnostic OID 2036 / Raw OID 2251)
5. Zamania Oxbow (OID 1538)
"""

import arcpy
from shapely import wkt
from shapely.geometry import Point, LineString, MultiPolygon
from shapely.ops import transform, nearest_points, unary_union
import pyproj
import json

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

controls = [
    ('Haridwar UGC', 87, 'Upper Ganga Canal Intake/Branch'),
    ('Narora LGC', 292, 'Lower Ganga Canal Main Branch'),
    ('Buxar Drain', 1510, 'Buxar Agricultural Drainage Cut'),
    ('Mokama South Pit', 2251, 'Clay/Railway Borrow Excavation Pit'),
    ('Zamania Oxbow', 1538, 'Cutoff Fluvial Paleochannel / Oxbow Lake')
]

# Load large river channels for distance to river
print("Loading primary river channels...")
river_polys = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']) as cur:
    for r in cur:
        if r[1] >= 10_000_000.0:  # >= 10 km2
            river_polys.append((r[0], wkt.loads(r[2])))

results = []

for name, oid, desc in controls:
    with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT'], f'OBJECTID = {oid}') as cur:
        for r in cur:
            p = wkt.loads(r[3])
            if isinstance(p, MultiPolygon):
                p = max(p.geoms, key=lambda g: g.area)
                
            lon, lat = to_wgs84(p.centroid.x, p.centroid.y)
            trans = to_utm45 if lon >= 84.0 else to_utm44
            utm_name = "UTM Zone 45N" if lon >= 84.0 else "UTM Zone 44N"
            
            p_utm = transform(trans, p)
            if isinstance(p_utm, MultiPolygon):
                p_utm = max(p_utm.geoms, key=lambda g: g.area)
                
            area_ha = p_utm.area / 10000.0
            perim = p_utm.length
            
            mrr = p_utm.minimum_rotated_rectangle
            coords = list(mrr.exterior.coords)
            edges = [LineString([coords[i], coords[i+1]]) for i in range(4)]
            edges.sort(key=lambda e: e.length, reverse=True)
            axis_len = edges[0].length
            mrr_wid = edges[2].length
            
            char_wid = (2.0 * p_utm.area / perim) if perim > 0 else 0.0
            aspect = axis_len / max(1.0, char_wid)
            
            pts = list(p_utm.exterior.coords)
            p0 = pts[0]
            p_far = max(pts, key=lambda pt: Point(pt).distance(Point(p0)))
            chord = Point(p0).distance(Point(p_far))
            straightness = chord / max(1.0, axis_len)
            sinuosity = axis_len / max(1.0, chord)
            
            # Find nearest river channel
            nearby_rivers = [poly for r_oid, poly in river_polys if r_oid != oid and poly.intersects(p.buffer(40000.0))]
            if nearby_rivers:
                r_union = unary_union(nearby_rivers)
                r_utm = transform(trans, r_union)
                p1, p2 = nearest_points(p_utm, r_utm)
                dist_to_river = p1.distance(p2)
            else:
                dist_to_river = -1.0
                
            results.append({
                "name": name,
                "raw_oid": oid,
                "desc": desc,
                "lon": round(lon, 4),
                "lat": round(lat, 4),
                "utm": utm_name,
                "area_ha": round(area_ha, 2),
                "area_3857_ha": round(r[1]/1e4, 2),
                "perim_m": round(perim, 1),
                "axis_len_m": round(axis_len, 1),
                "mrr_max_wid_m": round(mrr_wid, 1),
                "mean_wid_m": round(char_wid, 1),
                "aspect_ratio": round(aspect, 1),
                "straightness": round(straightness, 3),
                "sinuosity": round(sinuosity, 2),
                "dist_to_river_m": round(dist_to_river, 1)
            })

print("\n" + "=" * 130)
print(f"{'Feature Name':<18} | {'OID':<6} | {'Area(ha)':<9} | {'Length(m)':<10} | {'MeanWid':<8} | {'MaxWid':<8} | {'Aspect':<7} | {'Straight':<8} | {'DistRiver':<10}")
print("=" * 130)
for r in results:
    print(f"{r['name']:<18} | {r['raw_oid']:<6} | {r['area_ha']:<9.2f} | {r['axis_len_m']:<10.1f} | {r['mean_wid_m']:<8.1f} | {r['mrr_max_wid_m']:<8.1f} | {r['aspect_ratio']:<7.1f} | {r['straightness']:<8.3f} | {r['dist_to_river_m']:<10.1f}")
print("=" * 130)

with open('outputs/tables/negative_controls_metrics.json', 'w') as f:
    json.dump(results, f, indent=2)
print("Saved outputs/tables/negative_controls_metrics.json")
