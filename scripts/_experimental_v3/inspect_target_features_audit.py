# -*- coding: utf-8 -*-
import arcpy, pyproj
from shapely import wkt
from shapely.ops import transform

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

oids_to_check = [85, 87, 581, 595, 644, 1182, 1199, 1538, 1841, 1955, 2040, 2054, 2097, 2323, 3672, 4303]
where = "OBJECTID IN ({})".format(",".join(map(str, oids_to_check)))

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

fields = ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']
print("Auditing target OIDs:")
with arcpy.da.SearchCursor(raw_fc, fields, where) as cur:
    for r in cur:
        oid = r[0]
        area_3857 = r[1]
        perim_3857 = r[2]
        geom = wkt.loads(r[3])
        c = geom.centroid
        lon, lat = to_wgs84(c.x, c.y)
        trans = to_utm45 if lon >= 84.0 else to_utm44
        utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
        geom_utm = transform(trans, geom)
        area_ground_ha = geom_utm.area / 10000.0
        perim_ground_m = geom_utm.length
        print(f"OID {oid:4d} | Lon: {lon:8.4f}, Lat: {lat:7.4f} ({utm_zone}) | Area 3857: {area_3857/1e4:7.2f} ha, Ground: {area_ground_ha:7.2f} ha | Perim Ground: {perim_ground_m:8.1f} m")
