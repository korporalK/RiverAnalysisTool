import arcpy
import shapely
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString
import math

gdb_int1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

with arcpy.da.SearchCursor(f'{gdb_int1}/test_jordan_rb', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])

with arcpy.da.SearchCursor(f'{gdb_int1}/test_jordan_lb', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    guide = wkt.loads(next(cur)[0])

def find_unique_loops(line, name, min_depth=500.0, max_neck=800.0):
    coords = []
    if isinstance(line, MultiLineString):
        for g in line.geoms:
            coords.extend(list(g.coords))
    else:
        coords = list(line.coords)
    n = len(coords)
    loops = []
    for i in range(0, n - 10, 5):
        p0 = coords[i]
        for j in range(i + 15, min(n, i + 400), 5):
            pj = coords[j]
            neck = math.hypot(pj[0]-p0[0], pj[1]-p0[1])
            if neck < max_neck:
                chord = LineString([p0, pj])
                sub_pts = coords[i:j+1]
                depth = max(chord.distance(Point(p)) for p in sub_pts)
                if depth > min_depth:
                    stn = guide.project(Point(p0)) / 1000.0
                    pt_geo = arcpy.PointGeometry(arcpy.Point(p0[0], p0[1]), sr_web).projectAs(sr_wgs84)
                    loops.append({
                        'i': i, 'j': j, 'neck': neck, 'depth': depth,
                        'stn': stn, 'lon': pt_geo.firstPoint.X, 'lat': pt_geo.firstPoint.Y,
                        'x': p0[0], 'y': p0[1]
                    })
                    break
    # cluster loops within 3 km
    clustered = []
    for l in sorted(loops, key=lambda x: x['depth'], reverse=True):
        if not any(abs(l['stn'] - c['stn']) < 3.0 for c in clustered):
            clustered.append(l)
    print(f"\nUnique U-loops on {name} (depth > {min_depth}m, neck < {max_neck}m): {len(clustered)}")
    for idx, c in enumerate(sorted(clustered, key=lambda x: x['stn']), 1):
        print(f"  [{idx}] Station {c['stn']:.2f} km | Lon={c['lon']:.4f}, Lat={c['lat']:.4f} | Neck={c['neck']:.0f}m, Depth={c['depth']:.0f}m")

find_unique_loops(rb, "Right Bank (test_jordan_rb)")
find_unique_loops(lb, "Left Bank (test_jordan_lb)")
