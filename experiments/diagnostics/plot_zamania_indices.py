import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

# Plot between idx 9800 and 10050
fig, ax = plt.subplots(figsize=(12, 10))
sub = coords[9800:10050]
xs = [p[0] for p in sub]
ys = [p[1] for p in sub]
ax.plot(xs, ys, '-o', color='purple', markersize=3, linewidth=2)

for i in range(0, len(sub), 20):
    ax.annotate(f"{9800+i}", (sub[i][0], sub[i][1]), fontsize=9, fontweight='bold', color='red')

ax.set_aspect('equal')
ax.set_title("Zamania Loop Vertex Sequence (Idx 9800 - 10050)")
ax.grid(True)
out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\zamania_indices.png'
plt.savefig(out_png, dpi=150)
print(f"Saved {out_png}")
