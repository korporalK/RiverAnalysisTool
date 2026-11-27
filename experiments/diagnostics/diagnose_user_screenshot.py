import arcpy
import os
import matplotlib.pyplot as plt
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter1 = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"

# Center coordinates from screenshot:
# Center of map in screenshot: 81°57'50"E, 25°19'7"N (approx 9124180, 2914928)
cx, cy = 9124180, 2914928
w = 16000
h = 10000
bbox = box(cx - w, cy - h, cx + w, cy + h)

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 14), dpi=150)

# Load Stage 1 water
s1_fc = os.path.join(gdb_prod, "Ganga_2022_Stage1_Raw_Water_Polygons")
for ax in (ax1, ax2):
    with arcpy.da.SearchCursor(s1_fc, ["SHAPE@"]) as cur:
        for row in cur:
            geom = shape(row[0].__geo_interface__)
            if geom.intersects(bbox):
                inter = geom.intersection(bbox)
                if isinstance(inter, Polygon):
                    ax.fill(*inter.exterior.xy, color="#1f77b4", alpha=0.5, label="Stage 1 Water" if "Stage 1 Water" not in [l.get_label() for l in ax.lines] else "")
                elif isinstance(inter, MultiPolygon):
                    for p in inter.geoms:
                        ax.fill(*p.exterior.xy, color="#1f77b4", alpha=0.5)

# Panel 1: test_jordan_lb and test_jordan_rb (current intermediate)
j_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_lb"), ["SHAPE@"]))[0].__geo_interface__)
j_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_rb"), ["SHAPE@"]))[0].__geo_interface__)

def draw_geom(ax, geom, color, lw, label, ls="-"):
    if isinstance(geom, LineString):
        ax.plot(*geom.xy, color=color, linewidth=lw, label=label, linestyle=ls)
    elif isinstance(geom, MultiLineString):
        for idx, g in enumerate(geom.geoms):
            ax.plot(*g.xy, color=color, linewidth=lw, label=label if idx == 0 else "", linestyle=ls)

draw_geom(ax1, j_lb.intersection(bbox), "#ff7f0e", 2.5, "test_jordan_lb (Current)")
draw_geom(ax1, j_rb.intersection(bbox), "#800080", 2.5, "test_jordan_rb (Current)")

# Water envelope in panel 1
env_fc = os.path.join(gdb_inter1, "test_jordan_water_envelope")
env = shape(next(arcpy.da.SearchCursor(env_fc, ["SHAPE@"]))[0].__geo_interface__)
env_inter = env.intersection(bbox)
if isinstance(env_inter, Polygon):
    ax1.plot(*env_inter.exterior.xy, color="green", linewidth=1.5, linestyle="--", label="test_jordan_envelope")
elif isinstance(env_inter, MultiPolygon):
    for p in env_inter.geoms:
        ax1.plot(*p.exterior.xy, color="green", linewidth=1.5, linestyle="--")

ax1.set_title("Top Panel: test_jordan banklines & envelope (Current Issue in Screenshot)", fontsize=13, fontweight="bold")
ax1.legend(loc="upper right")
ax1.set_aspect("equal")

# Panel 2: Ganga_2022_Left_Bank and Right_Bank (Production Ganga.gdb)
g_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_2022_Left_Bank"), ["SHAPE@"]))[0].__geo_interface__)
g_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_2022_Right_Bank"), ["SHAPE@"]))[0].__geo_interface__)

draw_geom(ax2, g_lb.intersection(bbox), "orange", 2.5, "Ganga_2022_Left_Bank (Prod)")
draw_geom(ax2, g_rb.intersection(bbox), "red", 2.5, "Ganga_2022_Right_Bank (Prod)")

# Guide centerline
raw_guide = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_Centerline_Simplified"), ["SHAPE@"]))[0].__geo_interface__)
guide = LineString([c for g in raw_guide.geoms for c in g.coords]) if isinstance(raw_guide, MultiLineString) else raw_guide
draw_geom(ax2, guide.intersection(bbox), "black", 1.5, "Guide Centerline", ls=":")

ax2.set_title("Bottom Panel: Ganga_2022 Production Banks & Guide Centerline", fontsize=13, fontweight="bold")
ax2.legend(loc="upper right")
ax2.set_aspect("equal")

plt.tight_layout()
plt.savefig("scratch_compare_reach_1000.png")
print("Comparison saved to scratch_compare_reach_1000.png")

# Part 2: Geographic analysis
wgs84 = pyproj.CRS("EPSG:4326")
mercator = pyproj.CRS("EPSG:3857")
to_wgs84 = pyproj.Transformer.from_crs(mercator, wgs84, always_xy=True).transform

print("\n--- Geographic Analysis ---")
s1_fc = os.path.join(gdb_prod, "Ganga_2022_Stage1_Raw_Water_Polygons")
with arcpy.da.SearchCursor(s1_fc, ["SHAPE@", "OBJECTID"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        minx, miny, maxx, maxy = g.bounds
        p1 = to_wgs84(minx, miny)
        p2 = to_wgs84(maxx, maxy)
        if not (p2[0] < 81.8 or p1[0] > 82.3 or p2[1] < 25.1 or p1[1] > 25.4):
            if g.area > 5e6:
                print(f"OID {row[1]}: area {g.area/1e6:.1f} sq km, lon range ({p1[0]:.3f}, {p2[0]:.3f}), lat range ({p1[1]:.3f}, {p2[1]:.3f})")
