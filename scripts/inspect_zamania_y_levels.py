import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import LineString

arcpy.env.workspace = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])
with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

ys = range(2928000, 2936500, 500)
print(f"{'Y':10s} | {'LB_X':25s} | {'RB_X':25s}")
print('-' * 65)
for y in ys:
    h = LineString([(9250000, y), (9265000, y)])
    i_lb = lb.intersection(h)
    i_rb = rb.intersection(h)
    x_lb = f"{i_lb.x:.1f}" if i_lb.geom_type == 'Point' else (f"{[round(p.x,1) for p in i_lb.geoms]}" if i_lb.geom_type == 'MultiPoint' else "None")
    x_rb = f"{i_rb.x:.1f}" if i_rb.geom_type == 'Point' else (f"{[round(p.x,1) for p in i_rb.geoms]}" if i_rb.geom_type == 'MultiPoint' else "None")
    print(f"{y:10d} | {x_lb:25s} | {x_rb:25s}")
