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

# Find all points where 9253000 <= X <= 9258000
zam_pts = [(idx, x, y) for idx, (x, y) in enumerate(coords) if 9253000 <= x <= 9258000]

min_y = min(p[2] for p in zam_pts)
min_pt = [p for p in zam_pts if p[2] == min_y][0]
print(f"Deepest point of Zamania loop: idx {min_pt[0]} at X={min_pt[1]:.1f}, Y={min_pt[2]:.1f}")

# Look at points 150 indices before and after min_pt[0]
start_i = max(0, min_pt[0] - 150)
end_i = min(len(coords), min_pt[0] + 150)

print(f"Loop profile from idx {start_i} to {end_i}:")
for i in range(start_i, end_i, 15):
    print(f"  Idx {i:5d}: X={coords[i][0]:10.1f}, Y={coords[i][1]:10.1f}")
