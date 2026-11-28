import os
import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring, unary_union
from shapely.strtree import STRtree
import numpy as np
import math

gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

with arcpy.da.SearchCursor(f'{gdb_int1}/test_jordan_rb', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
with arcpy.da.SearchCursor(f'{gdb_int1}/test_jordan_lb', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    guide = wkt.loads(next(cur)[0])

# Slice RB around station 1509 km (1500 to 1520 km)
s_stn = 1509.0
pt = guide.interpolate(s_stn * 1000.0)
cx, cy = pt.x, pt.y
bbox = box(cx - 6000, cy - 6000, cx + 6000, cy + 6000)

sub_rb = rb.intersection(bbox)
print(f"Sub RB around {s_stn} km: length={sub_rb.length:.1f}m, type={sub_rb.geom_type}")

# Let's inspect the loop vertices
coords = list(sub_rb.coords) if isinstance(sub_rb, LineString) else list(sub_rb.geoms[0].coords)
n = len(coords)
print(f"Coords: {n}")

water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')
water_geoms = []
with arcpy.da.SearchCursor(water_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        g = wkt.loads(row[0])
        if g.intersects(bbox):
            inter = g.intersection(bbox)
            if not inter.is_empty:
                water_geoms.append(inter)
water_tree = STRtree(water_geoms)

cum_lens = [0.0]
for k in range(1, n):
    cum_lens.append(cum_lens[-1] + math.hypot(coords[k][0]-coords[k-1][0], coords[k][1]-coords[k-1][1]))

st_sub = [guide.project(Point(c)) for c in coords]

# Check candidate pairs
for i in range(0, n, 4):
    for j in range(i + 15, min(n, i + 250), 4):
        path_len = cum_lens[j] - cum_lens[i]
        if path_len < 1000.0 or path_len > 15000.0:
            continue
        chord_dist = math.hypot(coords[j][0]-coords[i][0], coords[j][1]-coords[i][1])
        if chord_dist > 1200.0:
            continue
        delta_guide = abs(st_sub[j] - st_sub[i])
        xi = chord_dist / path_len
        eta = delta_guide / path_len
        if xi < 0.25 and eta < 0.25:
            shortcut = LineString([coords[i], coords[j]])
            # Check opposite bank
            opp_cross = shortcut.crosses(lb)
            opp_dist = lb.distance(shortcut)
            
            # Water density
            l_poly = Polygon(coords[i:j+1] + [coords[i]])
            if not l_poly.is_valid:
                l_poly = l_poly.buffer(0)
            hits = water_tree.query(l_poly)
            m_inters = [l_poly.intersection(water_geoms[int(h)]) for h in hits]
            w_area = unary_union([g for g in m_inters if not g.is_empty and g.area > 0]).area
            rho = w_area / l_poly.area if l_poly.area > 0 else 0
            
            chord_dist_to_guide = guide.distance(shortcut)
            loop_pts = [Point(c) for c in coords[i:j+1:max(1, (j-i)//15)]]
            loop_min_dist = min(guide.distance(p) for p in loop_pts) if loop_pts else 0.0
            
            print(f"Candidate: i={i}, j={j} | path={path_len:.0f}m, mouth={chord_dist:.0f}m, xi={xi:.3f}, eta={eta:.3f}")
            print(f"  Opp dist={opp_dist:.1f}m (crosses={opp_cross})")
            print(f"  Chord to guide={chord_dist_to_guide:.1f}m, loop min dist={loop_min_dist:.1f}m")
            print(f"  Poly area={l_poly.area/1e6:.3f} km2, water area={w_area/1e6:.3f} km2, rho={rho*100:.1f}%")
            if w_area >= 500_000.0:
                print(f"  REJECTED BY w_area >= 500,000m2 (w_area={w_area:.0f}m2)")
            if chord_dist_to_guide > 600.0 and loop_min_dist < (chord_dist_to_guide - 150.0):
                print(f"  REJECTED BY Mainstem Energy Inversion Guard!")
