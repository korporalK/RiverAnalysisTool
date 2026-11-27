# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, 'scripts')
import arcpy
from shapely.geometry import shape, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring

gdb1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_prod = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

with arcpy.da.SearchCursor(f'{gdb_prod}/Ganga_Centerline_Simplified', ['SHAPE@']) as cur:
    g = shape(next(cur)[0].__geo_interface__)
    guide = LineString([c for p in g.geoms for c in p.coords]) if isinstance(g, MultiLineString) else g

with arcpy.da.SearchCursor(f'{gdb1}/test_jordan_lb', ['SHAPE@']) as cur:
    lb1 = shape(next(cur)[0].__geo_interface__)

with arcpy.da.SearchCursor(f'{gdb1}/test_jordan_rb', ['SHAPE@']) as cur:
    rb1 = shape(next(cur)[0].__geo_interface__)

print(f"Ganga_Intermediate1 test_jordan_lb length: {lb1.length/1000.0:.2f} km")
print(f"Ganga_Intermediate1 test_jordan_rb length: {rb1.length/1000.0:.2f} km")

# Let's check Ganga_Intermediates test_jordan_lb
with arcpy.da.SearchCursor(f'{gdb_inter}/test_jordan_lb', ['SHAPE@']) as cur:
    lb_inter = shape(next(cur)[0].__geo_interface__)
with arcpy.da.SearchCursor(f'{gdb_inter}/test_jordan_rb', ['SHAPE@']) as cur:
    rb_inter = shape(next(cur)[0].__geo_interface__)

print(f"Ganga_Intermediates test_jordan_lb length: {lb_inter.length/1000.0:.2f} km")
print(f"Ganga_Intermediates test_jordan_rb length: {rb_inter.length/1000.0:.2f} km")
