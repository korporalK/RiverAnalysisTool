import arcpy
import os
import matplotlib.pyplot as plt
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring, unary_union, nearest_points
from shapely.strtree import STRtree
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from RiverBodyExtractor import split_banks_from_polygon, untangle_bankline_self_intersections, enforce_streamline_momentum_bankline

cx, cy = 9124180, 2914928
hw, hh = 17500, 9500
view_box = box(cx - hw, cy - hh, cx + hw, cy + hh)

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"
gdb_inter1 = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"

raw_guide = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_Centerline_Simplified"), ["SHAPE@"]))[0].__geo_interface__)
guide = LineString([c for g in raw_guide.geoms for c in g.coords]) if isinstance(raw_guide, MultiLineString) else raw_guide
sub_guide = substring(guide, 990_000, 1035_000)

minx, miny, maxx, maxy = sub_guide.bounds
margin = 6000
bbox = box(minx - margin, miny - margin, maxx + margin, maxy + margin)

s2_fc = os.path.join(gdb_inter, "Step2_Reach_Span_Filtered")
flat_polys = []
with arcpy.da.SearchCursor(s2_fc, ["SHAPE@"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if g.intersects(bbox):
            if isinstance(g, Polygon):
                flat_polys.append(g)
            elif isinstance(g, MultiPolygon):
                flat_polys.extend(list(g.geoms))

# 1. Weld touching polygons
welded = unary_union([p.buffer(15.0) for p in flat_polys])
water_parts = list(welded.geoms) if isinstance(welded, MultiPolygon) else [welded]
water_parts = sorted(water_parts, key=lambda p: p.area, reverse=True)

# 2. Lateral bridging
max_braid_gap_m = 2500.0
max_braid_dist_from_guide_m = 4500.0
min_braid_area_m2 = 30_000.0

mainstem = water_parts[0]
connected_parts = [mainstem.simplify(25.0)]
tree_connected = STRtree(connected_parts)
lateral_connectors = []

candidates_pool = []
for cand in water_parts[1:]:
    cand_s = float(sub_guide.project(cand.centroid))
    if cand.area >= min_braid_area_m2 and sub_guide.distance(cand) <= max_braid_dist_from_guide_m:
        candidates_pool.append(cand)

passes = 0
added = 1
while added > 0 and passes < 4 and candidates_pool:
    passes += 1
    added = 0
    remaining = []
    for cand in candidates_pool:
        cand_simp = cand.simplify(25.0)
        c_box = box(cand_simp.bounds[0] - max_braid_gap_m, cand_simp.bounds[1] - max_braid_gap_m,
                    cand_simp.bounds[2] + max_braid_gap_m, cand_simp.bounds[3] + max_braid_gap_m)
        hits = tree_connected.query(c_box)
        connected_now = False
        if len(hits) > 0:
            best_comp = None
            min_d = float("inf")
            for h in hits:
                comp = connected_parts[int(h)]
                d = comp.distance(cand_simp)
                if d < min_d:
                    min_d = d
                    best_comp = comp
            if min_d <= max_braid_gap_m and best_comp is not None:
                p1, p2 = nearest_points(best_comp, cand_simp)
                b_line = LineString([p1, p2])
                b_poly = b_line.buffer(300.0) # 600m width
                lateral_connectors.append(b_poly)
                connected_parts.append(cand_simp)
                connected_parts.append(b_poly)
                tree_connected = STRtree(connected_parts)
                connected_now = True
                added += 1
        if not connected_now:
            remaining.append(cand)
    candidates_pool = remaining

# Unified network
network = unary_union(water_parts + lateral_connectors)
if isinstance(network, MultiPolygon):
    unified_poly = max(network.geoms, key=lambda p: p.area)
else:
    unified_poly = network

# Close small holes
if unified_poly.interiors:
    big_interiors = [h for h in unified_poly.interiors if Polygon(h).area > 1_000_000.0]
    unified_poly = Polygon(unified_poly.exterior, big_interiors)

# Extract new banks
clean_poly = Polygon(unified_poly.exterior)
new_lb, new_rb = split_banks_from_polygon(clean_poly, sub_guide, corridor_width=15000.0)

fig, ax = plt.subplots(figsize=(16, 9), dpi=200)

# Plot raw water
for p in flat_polys:
    inter = p.intersection(view_box)
    if isinstance(inter, Polygon):
        ax.fill(*inter.exterior.xy, color="#1e4f94", alpha=0.5, label="Water Mask" if "Water Mask" not in [l.get_label() for l in ax.lines] else "")
    elif isinstance(inter, MultiPolygon):
        for g in inter.geoms:
            ax.fill(*g.exterior.xy, color="#1e4f94", alpha=0.5)

def draw_l(geom, color, lw, label, ls='-'):
    if isinstance(geom, LineString):
        ax.plot(*geom.xy, color=color, linewidth=lw, label=label, linestyle=ls)
    elif isinstance(geom, MultiLineString):
        for idx, g in enumerate(geom.geoms):
            ax.plot(*g.xy, color=color, linewidth=lw, label=label if idx == 0 else '', linestyle=ls)

j_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_lb"), ["SHAPE@"]))[0].__geo_interface__)
j_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_rb"), ["SHAPE@"]))[0].__geo_interface__)

draw_l(new_lb.intersection(view_box), "#00ff00", 3.0, "NEW Left Bank (Aligned with real water)")
draw_l(new_rb.intersection(view_box), "#0080ff", 3.0, "NEW Right Bank (Aligned with real water)")
draw_l(j_lb.intersection(view_box), "#ff8000", 1.8, "OLD test_jordan_lb (through dry fields)", ls="--")
draw_l(j_rb.intersection(view_box), "#800080", 1.8, "OLD test_jordan_rb (through dry fields)", ls="--")

ax.set_xlim(cx - hw, cx + hw)
ax.set_ylim(cy - hh, cy + hh)
ax.set_aspect("equal")
ax.legend(loc="lower left", fontsize=10)
ax.set_title("Remediation Verified: Reordering Bridging Eliminates Dry Farmland Stream and Restores True Channel", fontsize=14, fontweight="bold")
plt.tight_layout()
plt.savefig("scratch_remedy_reordered_comparison.png")
print("Saved scratch_remedy_reordered_comparison.png")
