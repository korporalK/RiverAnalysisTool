import arcpy
import os
import matplotlib.pyplot as plt
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter1 = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"

cx, cy = 9124180, 2914928
# Extent at 1:87,509
hw = 17500
hh = 9500
view_box = box(cx - hw, cy - hh, cx + hw, cy + hh)

fig, ax = plt.subplots(figsize=(16, 9), dpi=200)

# 1. Plot Stage 1 water polygons
s1_fc = os.path.join(gdb_prod, "Ganga_2022_Stage1_Raw_Water_Polygons")
with arcpy.da.SearchCursor(s1_fc, ["SHAPE@", "OBJECTID"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if g.intersects(view_box):
            inter = g.intersection(view_box)
            if isinstance(inter, Polygon):
                ax.fill(*inter.exterior.xy, color="#1e4f94", alpha=0.7, zorder=2)
                for interior in inter.interiors:
                    ax.fill(*interior.xy, color="white", zorder=2)
            elif isinstance(inter, MultiPolygon):
                for p in inter.geoms:
                    ax.fill(*p.exterior.xy, color="#1e4f94", alpha=0.7, zorder=2)
                    for interior in p.interiors:
                        ax.fill(*interior.xy, color="white", zorder=2)
            
            # Label polygon if area > 0.5 sq km
            if inter.area > 500_000:
                ax.text(inter.centroid.x, inter.centroid.y, f"OID {row[1]}\n({inter.area/1e6:.1f} km²)",
                        fontsize=9, color="yellow", fontweight="bold", ha="center", va="center", zorder=6,
                        bbox=dict(boxstyle="round,pad=0.2", fc="black", alpha=0.6, ec="none"))

# 2. Envelope
env_fc = os.path.join(gdb_inter1, "test_jordan_water_envelope")
env = shape(next(arcpy.da.SearchCursor(env_fc, ["SHAPE@"]))[0].__geo_interface__)
if env.intersects(view_box):
    inter_env = env.intersection(view_box)
    if isinstance(inter_env, Polygon):
        ax.plot(*inter_env.exterior.xy, color="#2ca02c", linewidth=2.0, linestyle="--", label="test_jordan_water_envelope", zorder=3)
    elif isinstance(inter_env, MultiPolygon):
        for idx, p in enumerate(inter_env.geoms):
            ax.plot(*p.exterior.xy, color="#2ca02c", linewidth=2.0, linestyle="--", label="test_jordan_water_envelope" if idx==0 else "", zorder=3)

# 3. Guide Centerline
raw_guide = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_Centerline_Simplified"), ["SHAPE@"]))[0].__geo_interface__)
guide = LineString([c for g in raw_guide.geoms for c in g.coords]) if isinstance(raw_guide, MultiLineString) else raw_guide
sub_guide = guide.intersection(view_box)
if isinstance(sub_guide, LineString):
    ax.plot(*sub_guide.xy, color="black", linewidth=1.5, linestyle=":", label="Ganga_Centerline_Simplified (Guide)", zorder=4)
elif isinstance(sub_guide, MultiLineString):
    for idx, g in enumerate(sub_guide.geoms):
        ax.plot(*g.xy, color="black", linewidth=1.5, linestyle=":", label="Guide" if idx==0 else "", zorder=4)

# 4. Banklines
j_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_lb"), ["SHAPE@"]))[0].__geo_interface__)
j_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_rb"), ["SHAPE@"]))[0].__geo_interface__)

def draw_line(geom, color, lw, label):
    if isinstance(geom, LineString):
        ax.plot(*geom.xy, color=color, linewidth=lw, label=label, zorder=5)
    elif isinstance(geom, MultiLineString):
        for idx, g in enumerate(geom.geoms):
            ax.plot(*g.xy, color=color, linewidth=lw, label=label if idx == 0 else "", zorder=5)

draw_line(j_lb.intersection(view_box), "#e68523", 2.5, "test_jordan_lb (orange)")
draw_line(j_rb.intersection(view_box), "#a00060", 2.5, "test_jordan_rb (purple)")

ax.set_xlim(cx - hw, cx + hw)
ax.set_ylim(cy - hh, cy + hh)
ax.set_aspect("equal")
ax.legend(loc="lower left", fontsize=10)
ax.set_title("Exact Match to User Screenshot Extent: Reach ~1,000 km to 1,025 km", fontsize=14, fontweight="bold")
plt.tight_layout()
plt.savefig("scratch_exact_screenshot_match.png")
print("Saved scratch_exact_screenshot_match.png")
