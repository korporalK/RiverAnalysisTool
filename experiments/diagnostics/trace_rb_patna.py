import arcpy
from shapely.wkt import loads as load_wkt

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

if rb.geom_type == 'MultiLineString':
    coords = []
    for g in rb.geoms:
        coords.extend(list(g.coords))
else:
    coords = list(rb.coords)

sub_pts = []
for idx, (x, y) in enumerate(coords):
    if 9488000 <= x <= 9505000:
        sub_pts.append((idx, x, y))

print(f"RB Points in range X in [9488000, 9505000]: {len(sub_pts)}")
for i in range(0, len(sub_pts), max(1, len(sub_pts)//25)):
    idx, x, y = sub_pts[i]
    print(f"RB Idx {idx:5d}: X={x:10.1f}, Y={y:10.1f}")
