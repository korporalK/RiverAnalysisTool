import arcpy
import os
import sys
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring, unary_union, nearest_points
from shapely.strtree import STRtree

cx, cy = 9124180, 2914928
hw, hh = 17500, 9500
view_box = box(cx - hw, cy - hh, cx + hw, cy + hh)

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"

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

print(f"Loaded {len(flat_polys)} water polygons.")

# 1. Weld touching polygons
welded = unary_union([p.buffer(15.0) for p in flat_polys])
water_parts = list(welded.geoms) if isinstance(welded, MultiPolygon) else [welded]
water_parts = sorted(water_parts, key=lambda p: p.area, reverse=True)

# 2. RUN LATERAL / BRAID BRIDGING FIRST (max_gap = 2500m, max_dist = 4500m)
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

print(f"Candidate channels for lateral bridging: {len(candidates_pool)}")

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
                print(f"  Injected lateral connector: area={cand.area/1e6:.2f} km2, gap={min_d:.1f} m")
        if not connected_now:
            remaining.append(cand)
    candidates_pool = remaining

# 3. NOW RUN LONGITUDINAL GUIDE LINE GAP BRIDGING
network = unary_union(water_parts + lateral_connectors)
net_parts = list(network.geoms) if isinstance(network, MultiPolygon) else [network]
tree_net = STRtree(net_parts)

uncovered = sub_guide.difference(network)
gap_lines = list(uncovered.geoms) if hasattr(uncovered, "geoms") else [uncovered]

total_len = sub_guide.length
longitudinal_connectors = []
for line in gap_lines:
    if line.length < 2.0 or line.length > 35000.0:
        continue
    c_coords = list(line.coords)
    s0 = sub_guide.project(Point(c_coords[0]))
    s1 = sub_guide.project(Point(c_coords[-1]))
    g_min, g_max = min(s0, s1), max(s0, s1)
    pt_up = sub_guide.interpolate(max(0.0, g_min - 25.0))
    pt_down = sub_guide.interpolate(min(total_len, g_max + 25.0))
    search_radius = 600.0
    res_up = tree_net.query(pt_up.buffer(search_radius))
    res_down = tree_net.query(pt_down.buffer(search_radius))
    up_ids = {id(net_parts[int(i)]) for i in res_up if net_parts[int(i)].distance(pt_up) <= search_radius}
    down_ids = {id(net_parts[int(i)]) for i in res_down if net_parts[int(i)].distance(pt_down) <= search_radius}

    # Parallel braid suppression!
    if up_ids and down_ids and up_ids.intersection(down_ids):
        print(f"  SUPPRESSED longitudinal connector at stn {g_min/1000:.1f}-{g_max/1000:.1f}km (length {line.length:.1f}m): upstream and downstream are ALREADY connected through real channel!")
        continue

    # Only inject if true barrier/gap
    ext_line = substring(sub_guide, max(0.0, g_min - 200.0), min(total_len, g_max + 200.0))
    longitudinal_connectors.append(ext_line.buffer(300.0))
    print(f"  INJECTED longitudinal connector at stn {g_min/1000:.1f}-{g_max/1000:.1f}km (length {line.length:.1f}m)")

print(f"\nSummary: Lateral connectors={len(lateral_connectors)}, Longitudinal connectors={len(longitudinal_connectors)}")
