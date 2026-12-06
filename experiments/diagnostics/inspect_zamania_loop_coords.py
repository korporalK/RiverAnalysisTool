import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

# Zamania box: X in [9250000, 9265000], Y in [2930000, 2940000]
b = box(9250000, 2930000, 9265000, 2940000)
sub_rb = rb.intersection(b)

# Print coordinates of sub_rb
coords = list(sub_rb.coords) if sub_rb.geom_type == 'LineString' else []
print(f"Zamania sub_rb coords count: {len(coords)}, length: {sub_rb.length:.1f} m")

# Let's inspect mouth points of the U-loop:
# The loop leaves the river bank at some point (x1, y1), goes south down to y_min, and comes back up to (x2, y2).
y_min = min(c[1] for c in coords)
idx_min = [i for i, c in enumerate(coords) if c[1] == y_min][0]
print(f"Bottom of U-loop at idx {idx_min}: ({coords[idx_min][0]:.1f}, {coords[idx_min][1]:.1f})")

# Look at points near top (Y > 2936000) before and after idx_min
top_before = [(i, c) for i, c in enumerate(coords[:idx_min]) if c[1] > 2936000]
top_after = [(i + idx_min, c) for i, c in enumerate(coords[idx_min:]) if c[1] > 2936000]

p_in = top_before[-1]
p_out = top_after[0]
import math
mouth_dist = math.hypot(p_in[1][0] - p_out[1][0], p_in[1][1] - p_out[1][1])
loop_len = 0
for k in range(p_in[0], p_out[0]):
    loop_len += math.hypot(coords[k+1][0] - coords[k][0], coords[k+1][1] - coords[k][1])

print(f"Mouth In: idx {p_in[0]} at ({p_in[1][0]:.1f}, {p_in[1][1]:.1f})")
print(f"Mouth Out: idx {p_out[0]} at ({p_out[1][0]:.1f}, {p_out[1][1]:.1f})")
print(f"Mouth distance: {mouth_dist:.1f} m")
print(f"Loop arc length: {loop_len:.1f} m")
print(f"Ratio xi: {mouth_dist/loop_len:.4f}")
