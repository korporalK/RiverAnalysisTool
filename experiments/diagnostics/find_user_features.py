import arcpy
import shapely
from shapely import wkt
from shapely.geometry import box, Point, LineString, MultiLineString, Polygon, MultiPolygon
import os
import numpy as np
import math

gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

def load_fc(gdb, fc_name):
    full = os.path.join(gdb, fc_name)
    with arcpy.da.SearchCursor(full, ['SHAPE@WKT']) as cur:
        for row in cur:
            return wkt.loads(row[0])
    return None

lb = load_fc(gdb_int1, 'test_jordan_lb')
rb = load_fc(gdb_int1, 'test_jordan_rb')
guide = load_fc(gdb_ganga, 'Ganga_Centerline_Simplified')

print("LB length:", lb.length/1000.0, "RB length:", rb.length/1000.0)

# Let's find U-loops on RB
# A U-loop is a section where two points on the line are close in space (neck_width < 1000m) 
# but far along the line (loop_len between 1500m and 15000m)
coords_rb = []
if isinstance(rb, MultiLineString):
    for g in rb.geoms:
        coords_rb.extend(list(g.coords))
else:
    coords_rb = list(rb.coords)

n = len(coords_rb)
dists = [0.0]
for i in range(1, n):
    dists.append(dists[-1] + math.hypot(coords_rb[i][0]-coords_rb[i-1][0], coords_rb[i][1]-coords_rb[i-1][1]))

print(f"Scanning RB ({n} vertices) for U-loops...")
u_loops = []
for i in range(0, n, 5):
    p1 = coords_rb[i]
    for j in range(i + 20, min(n, i + 800), 5):
        path_len = dists[j] - dists[i]
        if path_len < 1200.0:
            continue
        if path_len > 15000.0:
            break
        p2 = coords_rb[j]
        neck_dist = math.hypot(p2[0]-p1[0], p2[1]-p1[1])
        if neck_dist < 600.0:
            # Check departure: distance of the loop midpoint from the neck chord
            mid_idx = (i + j) // 2
            p_mid = coords_rb[mid_idx]
            # Line from p1 to p2
            chord = LineString([p1, p2])
            departure = chord.distance(Point(p_mid))
            if departure > 800.0:
                s_station = guide.project(Point(p1)) / 1000.0
                pt_geo = arcpy.PointGeometry(arcpy.Point(p1[0], p1[1]), sr_web).projectAs(sr_wgs84)
                lon, lat = pt_geo.firstPoint.X, pt_geo.firstPoint.Y
                u_loops.append({
                    'start_idx': i, 'end_idx': j,
                    'path_len': path_len, 'neck_dist': neck_dist,
                    'departure': departure, 'station_km': s_station,
                    'lon': lon, 'lat': lat,
                    'x': p1[0], 'y': p1[1]
                })

# Filter overlapping loops
filtered_u_loops = []
for loop in sorted(u_loops, key=lambda l: l['departure'], reverse=True):
    if not any(abs(loop['station_km'] - fl['station_km']) < 3.0 for fl in filtered_u_loops):
        filtered_u_loops.append(loop)

print(f"\nFound {len(filtered_u_loops)} prominent U-loops on Right Bank:")
for idx, l in enumerate(filtered_u_loops, 1):
    print(f"  [{idx}] Station {l['station_km']:.2f} km | Lon={l['lon']:.4f}, Lat={l['lat']:.4f} | Loop Len={l['path_len']:.0f}m, Neck={l['neck_dist']:.0f}m, Departure={l['departure']:.0f}m")

# Now let's look for where LB cuts into the middle of the river leaving large water to the left/north
# Check water polygon with OBJECTID 2509 in Ganga_2022_Stage1_Raw_Water_Polygons
water_fc = os.path.join(gdb_ganga, 'Ganga_2022_Stage1_Raw_Water_Polygons')
with arcpy.da.SearchCursor(water_fc, ['OID@', 'SHAPE@WKT', 'SHAPE@AREA', 'SHAPE@LENGTH']) as cur:
    for row in cur:
        if row[0] == 2509:
            print(f"\nFound Water Polygon OID 2509: Area={row[2]/1e6:.2f} km2, Length={row[3]/1e3:.2f} km")
            poly_2509 = wkt.loads(row[1])
            cent = poly_2509.centroid
            pt_geo = arcpy.PointGeometry(arcpy.Point(cent.x, cent.y), sr_web).projectAs(sr_wgs84)
            print(f"  Centroid: X={cent.x:.1f}, Y={cent.y:.1f} -> Lon={pt_geo.firstPoint.X:.4f}, Lat={pt_geo.firstPoint.Y:.4f}")
            s_poly = guide.project(cent) / 1000.0
            print(f"  Station along guide: {s_poly:.2f} km")
            bounds = poly_2509.bounds
            print(f"  Bounds: X=[{bounds[0]:.1f}, {bounds[2]:.1f}], Y=[{bounds[1]:.1f}, {bounds[3]:.1f}]")
