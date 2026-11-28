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

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    guide = wkt.loads(next(cur)[0])

coords = []
if isinstance(rb, MultiLineString):
    for g in rb.geoms:
        coords.extend(list(g.coords))
else:
    coords = list(rb.coords)

n = len(coords)
print(f"Total vertices on RB: {n}")

# Scan for U-shaped detours:
# A detour where the line goes down (delta Y < -1000m) and comes back up (delta Y > 1000m) while delta X is small
for i in range(n - 10):
    p0 = coords[i]
    for j in range(i + 15, min(n, i + 300)):
        pj = coords[j]
        # check distance between p0 and pj
        neck = math.hypot(pj[0]-p0[0], pj[1]-p0[1])
        if neck < 500.0:
            # check the furthest point between i and j
            sub_pts = coords[i:j+1]
            chord = LineString([p0, pj])
            max_dev = max(chord.distance(Point(p)) for p in sub_pts)
            if max_dev > 1000.0:
                # Found a major U-loop
                stn = guide.project(Point(p0)) / 1000.0
                pt_geo = arcpy.PointGeometry(arcpy.Point(p0[0], p0[1]), sr_web).projectAs(sr_wgs84)
                print(f"U-loop found: Station {stn:.2f} km | Lon={pt_geo.firstPoint.X:.5f}, Lat={pt_geo.firstPoint.Y:.5f} | X={p0[0]:.1f}, Y={p0[1]:.1f} | Neck={neck:.1f}m, Depth={max_dev:.1f}m, Vertices={j-i}")
                break
