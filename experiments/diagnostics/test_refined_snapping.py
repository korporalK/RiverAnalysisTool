import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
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

s8_lb = load_fc(gdb_inter, 'Step8_Pruned_Left_Bank')
s8_rb = load_fc(gdb_inter, 'Step8_Pruned_Right_Bank')
guide = load_fc(gdb_ganga, 'Ganga_Centerline_Simplified')

# Load Step 2 active water polygons
water_fc = os.path.join(gdb_inter, 'Step2_Reach_Span_Filtered')
water_polys = []
with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        water_polys.append(wkt.loads(row[0]))

print(f"Loaded Step 8 LB: {s8_lb.length/1000.0:.2f} km, RB: {s8_rb.length/1000.0:.2f} km")
print(f"Loaded {len(water_polys)} Step 2 water polygons")

# Prototype refined snapping function
def refined_snap_bankline(
    bankline: LineString,
    water_polys: list,
    guide_line: LineString,
    opposite_bank: LineString,
    max_displacement_m: float = 35.0,
    tolerance_m: float = 15.0
) -> LineString:
    from shapely.strtree import STRtree
    tree = STRtree(water_polys)
    
    # Densify to 20m
    if isinstance(bankline, MultiLineString):
        raw_coords = [c for g in bankline.geoms for c in g.coords]
    else:
        raw_coords = list(bankline.coords)
    dense_coords = []
    for k in range(len(raw_coords) - 1):
        p1 = np.array(raw_coords[k])
        p2 = np.array(raw_coords[k+1])
        L = np.hypot(p2[0]-p1[0], p2[1]-p1[1])
        dense_coords.append(tuple(p1))
        if L > 20.0:
            n_sub = int(math.ceil(L / 20.0))
            for f in np.linspace(0, 1, n_sub, endpoint=False)[1:]:
                dense_coords.append(tuple(p1 + f * (p2 - p1)))
    dense_coords.append(raw_coords[-1])
    
    n = len(dense_coords)
    new_coords = []
    snapped = 0
    kept = 0
    
    for i in range(n):
        pt = Point(dense_coords[i])
        n_idx = tree.nearest(pt)
        poly = water_polys[int(n_idx)]
        d = poly.distance(pt)
        
        # If already within 15m tolerance, keep as is
        if d <= tolerance_m:
            new_coords.append(dense_coords[i])
            kept += 1
            continue
            
        # If too far (> max_displacement_m), it's bridging dry sand/chute: DO NOT SNAP!
        if d > max_displacement_m:
            new_coords.append(dense_coords[i])
            kept += 1
            continue
            
        # Snap to the nearest point on the outer boundary of this nearby water polygon
        from shapely.ops import nearest_points
        bound = poly.boundary
        _, p_near = nearest_points(pt, bound)
        
        # Check clearance against opposite bank
        if opposite_bank and opposite_bank.distance(p_near) < 30.0:
            new_coords.append(dense_coords[i])
            kept += 1
            continue
            
        # Check that this snap does not create an acute spike with neighbors
        if i > 0 and i < n - 1:
            p_prev = np.array(new_coords[-1])
            p_next = np.array(dense_coords[i+1])
            orig_chord = np.hypot(p_next[0]-p_prev[0], p_next[1]-p_prev[1])
            new_chord = np.hypot(p_near.x-p_prev[0], p_near.y-p_prev[1]) + np.hypot(p_next[0]-p_near.x, p_next[1]-p_near.y)
            if new_chord > orig_chord + 2.0 * max_displacement_m:
                new_coords.append(dense_coords[i])
                kept += 1
                continue
                
        new_coords.append((p_near.x, p_near.y))
        snapped += 1
        
    print(f"Refined snap: {snapped} snapped, {kept} kept as-is (total {n})")
    res = LineString(new_coords)
    # Simplify slightly to remove redundant collinear points
    res = res.simplify(5.0, preserve_topology=True)
    return res

test_lb = refined_snap_bankline(s8_lb, water_polys, guide, s8_rb)
test_rb = refined_snap_bankline(s8_rb, water_polys, guide, test_lb)

print(f"Result LB: {test_lb.length/1000.0:.2f} km (is_simple={test_lb.is_simple})")
print(f"Result RB: {test_rb.length/1000.0:.2f} km (is_simple={test_rb.is_simple})")
print(f"LB crosses RB: {test_lb.crosses(test_rb)}")
print(f"Min clearance: {test_lb.distance(test_rb):.2f} m")

# Check Mokama in bbox
bbox_mokama = box(9538000, 2935000, 9552000, 2947000)
inter_mok = test_lb.intersection(bbox_mokama)
print(f"Test LB in Mokama bbox: length={inter_mok.length/1000.0:.2f} km, type={inter_mok.geom_type}, is_simple={inter_mok.is_simple}")
