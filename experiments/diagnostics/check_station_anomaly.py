import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import Point

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

guide_line = None
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

for i in [9700, 9750, 9800, 9850, 9890, 9950, 10000, 10030]:
    p = Point(coords[i])
    s = guide_line.project(p)
    d = guide_line.distance(p)
    print(f"Idx {i:5d}: X={p.x:10.1f}, Y={p.y:10.1f}, Station={s/1000.0:7.2f} km, DistToGuide={d:6.1f} m")
