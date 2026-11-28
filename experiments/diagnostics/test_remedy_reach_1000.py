import arcpy
import os
import matplotlib.pyplot as plt
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import unary_union, nearest_points

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"
gdb_inter1 = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"

cx, cy = 9124180, 2914928
hw, hh = 17500, 9500
view_box = box(cx - hw, cy - hh, cx + hw, cy + hh)

s2_fc = os.path.join(gdb_inter, "Step2_Reach_Span_Filtered")
p42455 = None
p42457 = None
all_polys = []

with arcpy.da.SearchCursor(s2_fc, ["SHAPE@", "OBJECTID"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if row[1] == 42455:
            p42455 = g
        elif row[1] == 42457:
            p42457 = g
        if g.intersects(view_box):
            all_polys.append(g)

print(f"Loaded {len(all_polys)} polys in view_box.")

# Find nearest points across the 1594m gap
np1, np2 = nearest_points(p42455, p42457)
print(f"Nearest points: np1=({np1.x:.1f}, {np1.y:.1f}), np2=({np2.x:.1f}, {np2.y:.1f}), dist={np1.distance(np2):.1f}m")

# Create a bridge ribbon connecting np1 and np2 with width 300m
bridge_line = LineString([np1, np2])
bridge_ribbon = bridge_line.buffer(150.0, cap_style="round")

# Union the water polygons with the bridge ribbon
fused_local = unary_union(all_polys + [bridge_ribbon])
if isinstance(fused_local, MultiPolygon):
    # take the main continuous channel
    fused_main = max(fused_local.geoms, key=lambda p: p.area)
else:
    fused_main = fused_local

print(f"Fused main area in view: {fused_main.intersection(view_box).area / 1e6:.2f} sq km")

# Plot comparison
fig, ax = plt.subplots(figsize=(16, 9), dpi=200)

# Plot raw water
for p in all_polys:
    inter = p.intersection(view_box)
    if isinstance(inter, Polygon):
        ax.fill(*inter.exterior.xy, color="#1e4f94", alpha=0.5, label="Step 2 Water" if "Step 2 Water" not in [l.get_label() for l in ax.lines] else "")
    elif isinstance(inter, MultiPolygon):
        for g in inter.geoms:
            ax.fill(*g.exterior.xy, color="#1e4f94", alpha=0.5)

# Plot bridge ribbon
inter_b = bridge_ribbon.intersection(view_box)
ax.fill(*inter_b.exterior.xy, color="red", alpha=0.8, label=f"Bridge Ribbon ({np1.distance(np2):.0f}m)")

# Plot fused envelope boundary
inter_f = fused_main.intersection(view_box)
if isinstance(inter_f, Polygon):
    ax.plot(*inter_f.exterior.xy, color="lime", linewidth=2.5, linestyle="-", label="Fused Corridor Boundary (Remediated)")
elif isinstance(inter_f, MultiPolygon):
    for idx, g in enumerate(inter_f.geoms):
        ax.plot(*g.exterior.xy, color="lime", linewidth=2.5, linestyle="-", label="Fused Corridor Boundary (Remediated)" if idx==0 else "")

# Plot old test_jordan banklines
j_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_lb"), ["SHAPE@"]))[0].__geo_interface__)
j_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_rb"), ["SHAPE@"]))[0].__geo_interface__)

ax.plot(*j_lb.intersection(view_box).xy, color="orange", linewidth=2.0, linestyle="--", label="Old test_jordan_lb (through dry land)")
ax.plot(*j_rb.intersection(view_box).xy, color="purple", linewidth=2.0, linestyle="--", label="Old test_jordan_rb (through dry land)")

ax.set_xlim(cx - hw, cx + hw)
ax.set_ylim(cy - hh, cy + hh)
ax.set_aspect("equal")
ax.legend(loc="lower left", fontsize=10)
ax.set_title("Reach 995-1025 km: Bridging the 1594m Sand Gap Reconnects the Real Southern Ganga Channel", fontsize=14, fontweight="bold")
plt.tight_layout()
plt.savefig("scratch_remedy_reach_1000.png")
print("Saved scratch_remedy_reach_1000.png")
