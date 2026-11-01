import arcpy
from shapely.wkt import loads as load_wkt

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

for i in range(9890, 10100, 10):
    print(f"Idx {i:5d}: X={coords[i][0]:10.1f}, Y={coords[i][1]:10.1f}")
