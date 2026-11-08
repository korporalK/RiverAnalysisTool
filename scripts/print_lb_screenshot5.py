import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

b = box(9253000, 2928000, 9260000, 2936000)
c_lb = lb.intersection(b)

if c_lb.geom_type == 'LineString':
    pts = list(c_lb.coords)
    print(f"LB: {len(pts)} pts. Start={pts[0]}, End={pts[-1]}")
    for i in range(0, len(pts), 20):
        print(f"LB pt {i:3d}: ({pts[i][0]:.1f}, {pts[i][1]:.1f})")
