import arcpy
import os

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path
sr = arcpy.Describe('Step9_Final_Smoothed_Centerline').spatialReference
wgs84 = arcpy.SpatialReference(4326)

points = [
    ('Spot 1 (Screenshot 1 - Sirsa/Mirzapur RB)', 82.247778, 25.220000),
    ('Spot 2 (Screenshot 2 - Mirzapur LB)', 82.313889, 25.258889),
    ('Spot 3 (Screenshot 3 - Mirzapur Center Pinch)', 82.218889, 25.296667),
    ('Spot 4 (Screenshot 4 - Patna Raghopur)', 85.341111, 25.572778),
    ('Spot 5 (Screenshot 5 - Zamania RB U-loop)', 83.152778, 25.480278)
]

cl_geom = None
with arcpy.da.SearchCursor('Step9_Final_Smoothed_Centerline', ['SHAPE@']) as cur:
    for row in cur:
        cl_geom = row[0]
        break

for name, lon, lat in points:
    pt_geo = arcpy.PointGeometry(arcpy.Point(lon, lat), wgs84).projectAs(sr)
    px, py = pt_geo.firstPoint.X, pt_geo.firstPoint.Y
    measure = cl_geom.measureOnLine(pt_geo.firstPoint)
    dist = cl_geom.distanceTo(pt_geo.firstPoint)
    print(f"{name}: X={px:.1f}, Y={py:.1f}, Station={measure/1000.0:.2f} km, DistToCL={dist:.1f} m")
