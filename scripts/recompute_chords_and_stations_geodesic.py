# -*- coding: utf-8 -*-
"""
recompute_chords_and_stations_geodesic.py

1. Extracts the Top 20 longest bridge chords directly from Annual_Left_Banks and Annual_Right_Banks.
2. Computes their true geodesic ground lengths vertex-by-vertex via pyproj.Geod.
3. Computes Station_km in true geodesic ground length (0 to 1,770.8 km).
4. Derives reach / district names strictly from spatial location.
"""

import os, math, json, arcpy, pyproj
from shapely import wkt
from shapely.geometry import LineString, MultiLineString, Point, shape
from shapely.prepared import prep
from shapely.strtree import STRtree

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
fc_lb = f'{gdb}/Annual_Left_Banks'
fc_rb = f'{gdb}/Annual_Right_Banks'
fc_s1 = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
fc_belt = f'{gdb}/Active_Channel_Belt_Data_Derived'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
geod = pyproj.Geod(ellps='WGS84')
to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform

# Load centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    c_geom = wkt.loads(next(cur)[0])
if isinstance(c_geom, MultiLineString):
    c_line = LineString([c for g in c_geom.geoms for c in g.coords])
else:
    c_line = c_geom

pts_3857 = list(c_line.coords)
wgs_pts = [to_wgs84(x, y) for x, y in pts_3857]
total_geodesic_len = geod.line_length([p[0] for p in wgs_pts], [p[1] for p in wgs_pts])
print(f"Centerline 3857 length = {c_line.length/1000.0:.2f} km, True Geodesic = {total_geodesic_len/1000.0:.2f} km")

def get_geodesic_station_km(pt_3857):
    frac = c_line.project(pt_3857, normalized=True)
    return round((frac * total_geodesic_len) / 1000.0, 1)

def get_reach_name_from_lon(lon, lat):
    if lon < 78.5:
        return "Haridwar - Bijnor Reach"
    elif lon < 79.5:
        return "Narora - Farrukhabad Reach"
    elif lon < 80.5:
        return "Kannauj - Kanpur Reach"
    elif lon < 81.5:
        return "Fatehpur Reach"
    elif lon < 82.2:
        return "Prayagraj (Sirsa) Reach"
    elif lon < 83.2:
        return "Mirzapur - Varanasi Reach"
    elif lon < 84.0:
        return "Zamania - Ghazipur Reach"
    elif lon < 85.0:
        return "Buxar - Ballia Reach"
    elif lon < 85.6:
        return "Patna (Raghopur Diara) Reach"
    elif lon < 86.2:
        return "Mokama - Barh Reach"
    elif lon < 86.8:
        return "Munger Reach"
    elif lon < 87.5:
        return "Sultanganj - Bhagalpur Reach"
    elif lon < 87.9:
        return "Kahalgaon - Pirpainti Reach"
    else:
        return "Sahibganj - Farakka Feeder Reach"

# Load belt and raw water for substrate classification
with arcpy.da.SearchCursor(fc_belt, ["SHAPE@WKT"]) as cur:
    belt = wkt.loads(next(cur)[0])
prep_belt = prep(belt)

water_polys = [wkt.loads(r[0]) for r in arcpy.da.SearchCursor(fc_s1, ["SHAPE@WKT"])]
water_tree = STRtree(water_polys)

# Extract chords >= 500m
chords = []
for fc, bank in [(fc_lb, "Left"), (fc_rb, "Right")]:
    with arcpy.da.SearchCursor(fc, ["SHAPE@"]) as cur:
        for r in cur:
            geom = r[0]
            for part in geom:
                for i in range(len(part) - 1):
                    p1 = part[i]
                    p2 = part[i+1]
                    dist_3857 = math.hypot(p2.X - p1.X, p2.Y - p1.Y)
                    if dist_3857 >= 500.0:
                        ls = LineString([(p1.X, p1.Y), (p2.X, p2.Y)])
                        mid = ls.interpolate(0.5, normalized=True)
                        mid_wgs = to_wgs84(mid.x, mid.y)
                        
                        # True geodesic line length
                        p1_wgs = to_wgs84(p1.X, p1.Y)
                        p2_wgs = to_wgs84(p2.X, p2.Y)
                        geo_len = geod.line_length([p1_wgs[0], p2_wgs[0]], [p1_wgs[1], p2_wgs[1]])
                        
                        # Substrate classification
                        near_indices = water_tree.query(ls)
                        inter_water = any(ls.intersects(water_polys[int(idx)]) for idx in near_indices)
                        in_belt = prep_belt.intersects(ls) or prep_belt.contains(mid)
                        
                        if inter_water and in_belt:
                            substrate = "Open Water & Sand Sill"
                        elif in_belt:
                            substrate = "Dry Braid Sand Bar"
                        else:
                            substrate = "Floodplain Land / Margin"
                            
                        station_km = get_geodesic_station_km(mid)
                        reach_name = get_reach_name_from_lon(mid_wgs[0], mid_wgs[1])
                        
                        chords.append({
                            "bank": bank,
                            "length_3857_m": round(dist_3857, 1),
                            "geodesic_length_m": round(geo_len, 1),
                            "scale_reduction_m": round(dist_3857 - geo_len, 1),
                            "ratio": round(geo_len / dist_3857, 4),
                            "lon": round(mid_wgs[0], 4),
                            "lat": round(mid_wgs[1], 4),
                            "station_ground_km": station_km,
                            "reach_name": reach_name,
                            "substrate": substrate
                        })

chords.sort(key=lambda x: x['geodesic_length_m'], reverse=True)
top20 = chords[:20]

print("\n" + "=" * 125)
print("TOP 20 LONGEST BRIDGE CHORDS - TRUE GEODESIC GROUND RECOMPUTATION")
print("=" * 125)
print(f"{'Rank':<5} | {'Bank':<6} | {'3857 Len (m)':<13} | {'Geodesic (m)':<13} | {'Diff (m)':<9} | {'Ratio':<7} | {'Lon':<8} | {'Lat':<7} | {'Station':<10} | {'Substrate'}")
print("-" * 125)

for idx, c in enumerate(top20):
    print(f"{idx+1:<5} | {c['bank']:<6} | {c['length_3857_m']:<13.1f} | {c['geodesic_length_m']:<13.1f} | {c['scale_reduction_m']:<9.1f} | {c['ratio']:<7.4f} | {c['lon']:<8.4f} | {c['lat']:<7.4f} | {c['station_ground_km']:<6.1f} km | {c['substrate']}")

print("-" * 125)

# Substrate count summary
sub_counts = {}
for c in top20:
    sub_counts[c['substrate']] = sub_counts.get(c['substrate'], 0) + 1

print("\nSUBSTRATE SUMMARY (TOP 20 CHORDS):")
for s, cnt in sorted(sub_counts.items(), key=lambda x: x[1], reverse=True):
    print(f"  {s}: {cnt} chords")

with open('outputs/tables/top20_bridge_chords_geodesic.json', 'w') as f:
    json.dump(top20, f, indent=2)

import csv
with open('outputs/tables/top20_bridge_chords_geodesic.csv', 'w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=['rank', 'bank', 'length_3857_m', 'geodesic_length_m', 'scale_reduction_m', 'ratio', 'lon', 'lat', 'station_ground_km', 'reach_name', 'substrate'])
    writer.writeheader()
    for idx, c in enumerate(top20):
        row = {'rank': idx + 1}
        row.update(c)
        writer.writerow(row)

print("\nSaved outputs/tables/top20_bridge_chords_geodesic.json and .csv")
