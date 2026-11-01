import arcpy
from shapely.wkt import loads as load_wkt
import math

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

# Look at distance between pairs of vertices around 9500 to 10500:
# Find pair (i, j) with loop_len >= 1000m such that distance(coords[i], coords[j]) is small (< 1200m)
candidates = []
for i in range(9600, 10200, 2):
    loop_len = 0
    for j in range(i + 1, min(len(coords), i + 400)):
        loop_len += math.hypot(coords[j][0] - coords[j-1][0], coords[j][1] - coords[j-1][1])
        if loop_len >= 1000.0:
            d = math.hypot(coords[j][0] - coords[i][0], coords[j][1] - coords[i][1])
            if d < 1000.0:
                candidates.append((i, j, d, loop_len, d/loop_len))

candidates.sort(key=lambda x: x[4]) # Smallest xi (deepest loop)
print(f"Candidate neck pairs with loop_len >= 1000m: {len(candidates)}")
for i, j, d, l, xi in candidates[:15]:
    print(f"i={i:5d} ({coords[i][0]:10.1f}, {coords[i][1]:10.1f}) -> j={j:5d} ({coords[j][0]:10.1f}, {coords[j][1]:10.1f}): neck={d:6.1f} m, loop_len={l:7.1f} m, xi={xi:.4f}")
