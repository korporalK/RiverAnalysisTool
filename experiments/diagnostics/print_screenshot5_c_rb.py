import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

b = box(9253000, 2928000, 9260000, 2936000)
c_rb = rb.intersection(b)

if c_rb.geom_type == 'LineString':
    pts = list(c_rb.coords)
    print(f"Single line, {len(pts)} pts. min_y={min(p[1] for p in pts):.1f}, max_y={max(p[1] for p in pts):.1f}")
elif c_rb.geom_type == 'MultiLineString':
    for idx, l in enumerate(c_rb.geoms):
        pts = list(l.coords)
        print(f"Part {idx}: {len(pts)} pts. min_y={min(p[1] for p in pts):.1f}, max_y={max(p[1] for p in pts):.1f}")
