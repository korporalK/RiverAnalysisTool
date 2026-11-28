import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.strtree import STRtree
from shapely.ops import nearest_points, substring
import matplotlib.pyplot as plt
import os
import numpy as np
import math

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

def load_fc(gdb, fc_name):
    full = os.path.join(gdb, fc_name)
    with arcpy.da.SearchCursor(full, ['SHAPE@WKT']) as cur:
        for row in cur:
            return wkt.loads(row[0])
    return None

print("Loading Step 8 banklines...")
s8_lb = load_fc(gdb_inter, 'Step8_Pruned_Left_Bank')
s8_rb = load_fc(gdb_inter, 'Step8_Pruned_Right_Bank')
guide = load_fc(gdb_ganga, 'Ganga_Centerline_Simplified')

# Flatten multi-part lines if any
def flatten_line(line):
    if isinstance(line, MultiLineString):
        coords = []
        for g in line.geoms:
            coords.extend(list(g.coords))
        return LineString(coords)
    return line

s8_lb = flatten_line(s8_lb)
s8_rb = flatten_line(s8_rb)
guide = flatten_line(guide)

print(f"Step 8 LB length: {s8_lb.length/1000.0:.2f} km, is_simple={s8_lb.is_simple}")
print(f"Step 8 RB length: {s8_rb.length/1000.0:.2f} km, is_simple={s8_rb.is_simple}")

# Load Step 2 water polygons
water_fc = os.path.join(gdb_inter, 'Step2_Reach_Span_Filtered')
water_polys = []
with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        g = wkt.loads(row[0])
        if isinstance(g, Polygon):
            water_polys.append(g)
        elif isinstance(g, MultiPolygon):
            water_polys.extend(list(g.geoms))

print(f"Loaded {len(water_polys)} water polygons.")
water_tree = STRtree(water_polys)

def safe_snap_bankline(
    bankline: LineString,
    tree: STRtree,
    polys: list,
    opposite_bank: LineString,
    max_snap_dist: float = 40.0,
    tolerance_m: float = 15.0
) -> LineString:
    coords = list(bankline.coords)
    n = len(coords)
    new_coords = []
    
    snapped = 0
    kept = 0
    
    for i in range(n):
        p_curr = coords[i]
        pt = Point(p_curr)
        
        # Fast spatial query for polygons within max_snap_dist
        cand_indices = tree.query(pt.buffer(max_snap_dist))
        if len(cand_indices) == 0:
            new_coords.append(p_curr)
            kept += 1
            continue
            
        # Find closest polygon among candidates
        best_poly = None
        min_d = 1e9
        for idx in cand_indices:
            p = polys[int(idx)]
            d = p.distance(pt)
            if d < min_d:
                min_d = d
                best_poly = p
                
        if min_d <= tolerance_m or min_d > max_snap_dist or best_poly is None:
            new_coords.append(p_curr)
            kept += 1
            continue
            
        # Snap to nearest point on the outer boundary of this water polygon
        _, p_near = nearest_points(pt, best_poly.boundary)
        
        # Check opposite bank clearance (>= 30m)
        if opposite_bank is not None and opposite_bank.distance(p_near) < 30.0:
            new_coords.append(p_curr)
            kept += 1
            continue
            
        # Spike prevention: do not add a point that increases local path length excessively
        if i > 0 and i < n - 1:
            prev_pt = np.array(new_coords[-1])
            next_pt = np.array(coords[i+1])
            orig_chord = np.hypot(next_pt[0] - prev_pt[0], next_pt[1] - prev_pt[1])
            new_chord = np.hypot(p_near.x - prev_pt[0], p_near.y - prev_pt[1]) + np.hypot(next_pt[0] - p_near.x, next_pt[1] - p_near.y)
            if new_chord > orig_chord + 1.5 * max_snap_dist:
                new_coords.append(p_curr)
                kept += 1
                continue
                
        new_coords.append((p_near.x, p_near.y))
        snapped += 1
        
    print(f"Safe snap: {snapped} snapped, {kept} kept as-is (total {n})")
    line_snapped = LineString(new_coords)
    # Simplify slightly with 3m tolerance to remove redundant vertices while preserving topology
    line_clean = line_snapped.simplify(3.0, preserve_topology=True)
    return line_clean

print("\n--- Testing Safe Snapping ---")
new_lb = safe_snap_bankline(s8_lb, water_tree, water_polys, s8_rb)
new_rb = safe_snap_bankline(s8_rb, water_tree, water_polys, new_lb)

print(f"New LB length: {new_lb.length/1000.0:.2f} km, is_simple={new_lb.is_simple}")
print(f"New RB length: {new_rb.length/1000.0:.2f} km, is_simple={new_rb.is_simple}")
print(f"LB crosses RB: {new_lb.crosses(new_rb)}")
print(f"Min clearance: {new_lb.distance(new_rb):.2f} m")

# Check Mokama bbox
bbox_mok = box(9538000, 2935000, 9552000, 2947000)
inter_lb_mok = new_lb.intersection(bbox_mok)
print(f"Mokama LB in bbox: length={inter_lb_mok.length/1000.0:.2f} km, is_simple={inter_lb_mok.is_simple}")
