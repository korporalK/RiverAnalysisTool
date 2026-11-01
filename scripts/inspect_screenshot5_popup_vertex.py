import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Point
import math

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

# Pop-up point in Screenshot 5
px, py = 9256524.9, 2934852.2
pt = Point(px, py)

coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

# Find the vertex closest to (px, py)
dists = [math.hypot(c[0] - px, c[1] - py) for c in coords]
min_d = min(dists)
idx = dists.index(min_d)

print(f"Closest vertex to pop-up is idx {idx}: ({coords[idx][0]:.1f}, {coords[idx][1]:.1f}), dist={min_d:.1f} m")

# Look at 50 points around this index:
print("\nPoints around pop-up:")
for k in range(max(0, idx - 25), min(len(coords), idx + 26)):
    print(f"Idx {k:5d}: X={coords[k][0]:10.1f}, Y={coords[k][1]:10.1f}, d_pop={math.hypot(coords[k][0]-px, coords[k][1]-py):6.1f} m")
