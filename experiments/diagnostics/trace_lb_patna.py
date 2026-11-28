import arcpy
from shapely.wkt import loads as load_wkt

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

# Trace vertices of lb where X is between 9485000 and 9505000
if lb.geom_type == 'MultiLineString':
    coords = []
    for g in lb.geoms:
        coords.extend(list(g.coords))
else:
    coords = list(lb.coords)
print(f"Total coords in LB: {len(coords)}")

sub_pts = []
for idx, (x, y) in enumerate(coords):
    if 9488000 <= x <= 9502000:
        sub_pts.append((idx, x, y))

print(f"Points in range X in [9488000, 9502000]: {len(sub_pts)}")
# Print every 20th point or key transitions
for i in range(0, len(sub_pts), max(1, len(sub_pts)//25)):
    idx, x, y = sub_pts[i]
    print(f"Idx {idx:5d}: X={x:10.1f}, Y={y:10.1f}")
