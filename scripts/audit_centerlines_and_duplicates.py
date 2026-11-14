# -*- coding: utf-8 -*-
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import LineString, MultiLineString

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
arcpy.env.workspace = gdb
geod = pyproj.Geod(ellps='WGS84')
to_wgs84 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform

for fc_name in arcpy.ListFeatureClasses():
    if 'centerline' in fc_name.lower():
        fc_path = f'{gdb}/{fc_name}'
        fields = [f.name for f in arcpy.ListFields(fc_path)]
        len_field = 'Shape_Length' if 'Shape_Length' in fields else ('SHAPE_Length' if 'SHAPE_Length' in fields else None)
        fetch = ['SHAPE@WKT'] + ([len_field] if len_field else [])
        with arcpy.da.SearchCursor(fc_path, fetch) as cur:
            for r in cur:
                geom = wkt.loads(r[0])
                lines = list(geom.geoms) if isinstance(geom, MultiLineString) else [geom]
                tot_geo = 0.0
                all_pts = []
                for line in lines:
                    pts = list(line.coords)
                    all_pts.extend(pts)
                    wgs_pts = [to_wgs84(x, y) for x, y in pts]
                    tot_geo += geod.line_length([p[0] for p in wgs_pts], [p[1] for p in wgs_pts])
                wgs_first = to_wgs84(all_pts[0][0], all_pts[0][1])
                wgs_last = to_wgs84(all_pts[-1][0], all_pts[-1][1])
                shape_len = r[1] if len_field else geom.length
                print(f"{fc_name}: 3857 Len = {shape_len/1000.0:.2f} km, Geodesic = {tot_geo/1000.0:.2f} km | Start = ({wgs_first[0]:.4f}, {wgs_first[1]:.4f}) -> End = ({wgs_last[0]:.4f}, {wgs_last[1]:.4f})")
