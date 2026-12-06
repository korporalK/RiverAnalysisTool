import arcpy
from shapely import wkt
from shapely.geometry import box, Point, LineString, Polygon, MultiPolygon
import matplotlib.pyplot as plt
import os

gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdb_ganga = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

sr_wgs84 = arcpy.SpatialReference(4326)
sr_web = arcpy.SpatialReference(3857)

# Status bar coordinates from Screenshot 1: 82°25'E, 25°13'49"N
pt = arcpy.PointGeometry(arcpy.Point(82.416667, 25.230278), sr_wgs84).projectAs(sr_web)
cx, cy = pt.firstPoint.X, pt.firstPoint.Y
print(f"Mirzapur status bar center: X={cx:.1f}, Y={cy:.1f}")

# Also check pop-up coordinates: 82°14'52"E, 25°13'12"N
pt_pop = arcpy.PointGeometry(arcpy.Point(82.247778, 25.220000), sr_wgs84).projectAs(sr_web)
px, py = pt_pop.firstPoint.X, pt_pop.firstPoint.Y
print(f"Mirzapur popup clicked: X={px:.1f}, Y={py:.1f}")

# Let's inspect active guide station around here
guide_fc = os.path.join(gdb_ganga, 'Ganga_Centerline_Simplified')
with arcpy.da.SearchCursor(guide_fc, ['SHAPE@WKT']) as cur:
    for row in cur:
        guide = wkt.loads(row[0])

s1 = guide.project(Point(cx, cy))
s2 = guide.project(Point(px, py))
print(f"Station at status bar center: {s1/1000.0:.2f} km")
print(f"Station at popup: {s2/1000.0:.2f} km")
