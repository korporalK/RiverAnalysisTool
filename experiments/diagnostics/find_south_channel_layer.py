import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import LineString

v = LineString([(9495000, 2940000), (9495000, 2950000)]) # Line across the south channel!

gdbs = [r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb',
        r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb',
        r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb']

for gdb in gdbs:
    arcpy.env.workspace = gdb
    for fc in arcpy.ListFeatureClasses():
        desc = arcpy.Describe(fc)
        if desc.shapeType == 'Polyline':
            with arcpy.da.SearchCursor(fc, ['OID@', 'SHAPE@WKT']) as cur:
                for row in cur:
                    if row[1]:
                        g = load_wkt(row[1])
                        inter = g.intersection(v)
                        if not inter.is_empty:
                            print(f"{gdb}\\{fc} (OID {row[0]}): intersects south channel line at Y={inter}")
