# -*- coding: utf-8 -*-
"""
update_top30_geodesic_stations.py

Updates Station_km in top30_belt_interior_main_river_failing_two_end.json and .csv
to true geodesic ground kilometers (0 to 1,770.8 km) and derives reach names from coordinates.
"""

import json, csv, pyproj, arcpy
from shapely import wkt
from shapely.geometry import LineString, MultiLineString, Point

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
geod = pyproj.Geod(ellps='WGS84')
to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform

with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    c_geom = wkt.loads(next(cur)[0])
if isinstance(c_geom, MultiLineString):
    c_line = LineString([c for g in c_geom.geoms for c in g.coords])
else:
    c_line = c_geom

pts_3857 = list(c_line.coords)
wgs_pts = [to_wgs84(x, y) for x, y in pts_3857]
total_geo_len = geod.line_length([p[0] for p in wgs_pts], [p[1] for p in wgs_pts])

def get_geo_st(lon, lat):
    # project from wgs84 to 3857
    to_wm = pyproj.Transformer.from_crs('EPSG:4326', wm, always_xy=True).transform
    x, y = to_wm(lon, lat)
    frac = c_line.project(Point(x, y), normalized=True)
    return round((frac * total_geo_len) / 1000.0, 1)

def get_reach(lon, lat):
    if lon < 78.5:
        return "Haridwar - Bijnor Reach"
    elif lon < 79.5:
        return "Narora Reach"
    elif lon < 80.5:
        return "Kannauj - Kanpur Reach"
    elif lon < 81.5:
        return "Fatehpur Reach"
    elif lon < 82.2:
        return "Prayagraj Reach"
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
        return "Sahibganj - Farakka Reach"

with open('outputs/tables/top30_belt_interior_main_river_failing_two_end.json') as f:
    top30 = json.load(f)

for item in top30:
    lon = item['lon']
    lat = item['lat']
    item['station_ground_km'] = get_geo_st(lon, lat)
    item['reach_name'] = get_reach(lon, lat)
    # update legacy key
    item['station_km'] = item['station_ground_km']

with open('outputs/tables/top30_belt_interior_main_river_failing_two_end.json', 'w') as f:
    json.dump(top30, f, indent=2)

with open('outputs/tables/top30_belt_interior_main_river_failing_two_end.csv', 'w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=['rank', 'oid', 'lon', 'lat', 'station_ground_km', 'reach_name', 'area_ha', 'axis_len_m', 'mean_wid_m', 'inlet_gap_m', 'outlet_gap_m', 'sinuosity', 'aspect'])
    writer.writeheader()
    for idx, item in enumerate(top30):
        row = {'rank': idx + 1}
        row.update({k: item[k] for k in ['oid', 'lon', 'lat', 'station_ground_km', 'reach_name', 'area_ha', 'axis_len_m', 'mean_wid_m', 'inlet_gap_m', 'outlet_gap_m', 'sinuosity', 'aspect']})
        writer.writerow(row)

print("Updated outputs/tables/top30_belt_interior_main_river_failing_two_end.json and .csv with true geodesic stations!")
