import arcpy
from shapely.wkt import loads as load_wkt
import math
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

n = len(coords)
print(f"Scanning all {n} vertices of RB for U-loops...")

# A U-loop has:
# Two points coords[i] and coords[j] with chord distance d <= 1200 m,
# path length along line L >= 2000 m, and L <= 15000 m,
# and ratio xi = d / L <= 0.25 (neck is <= 25% of path length!)
u_loops = []
cum_len = [0.0]
for k in range(1, n):
    cum_len.append(cum_len[-1] + math.hypot(coords[k][0]-coords[k-1][0], coords[k][1]-coords[k-1][1]))

for i in range(0, n, 5):
    for j in range(i + 20, min(n, i + 300), 5):
        L = cum_len[j] - cum_len[i]
        if L < 1500.0: continue
        if L > 15000.0: break
        d = math.hypot(coords[j][0] - coords[i][0], coords[j][1] - coords[i][1])
        if d <= 800.0:
            xi = d / L
            if xi <= 0.18:
                # Find maximum lateral distance of any vertex between i and j from chord
                p_chord = (coords[j][0] - coords[i][0], coords[j][1] - coords[i][1])
                c_len = math.hypot(*p_chord)
                nx, ny = -p_chord[1] / c_len, p_chord[0] / c_len
                max_depth = max(abs((coords[k][0] - coords[i][0]) * nx + (coords[k][1] - coords[i][1]) * ny) for k in range(i, j))
                s_mid = guide_line.project(Point(coords[(i+j)//2]))
                u_loops.append((i, j, d, L, xi, max_depth, s_mid, coords[i], coords[j]))

print(f"Total candidate U-loop chords: {len(u_loops)}")
# Sort by depth descending and remove overlapping
u_loops.sort(key=lambda x: x[5], reverse=True)
distinct = []
for loop in u_loops:
    i, j = loop[0], loop[1]
    overlap = False
    for d in distinct:
        if not (j <= d[0] or i >= d[1]):
            overlap = True
            break
    if not overlap:
        distinct.append(loop)

print(f"\nDistinct prominent U-loops found across corridor: {len(distinct)}")
for idx, d in enumerate(sorted(distinct, key=lambda x: x[6])):
    print(f"Loop {idx+1}: Station={d[6]/1000.0:7.2f} km, Depth={d[5]:6.1f} m, Mouth={d[2]:5.1f} m, Length={d[3]:6.1f} m, xi={d[4]:.3f}, Coord=({d[7][0]:.1f}, {d[7][1]:.1f})")
