import arcpy
arcpy.env.workspace = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
for fc in arcpy.ListFeatureClasses():
    desc = arcpy.Describe(fc)
    if desc.shapeType in ['Polyline', 'LineString']:
        cnt = int(arcpy.management.GetCount(fc)[0])
        with arcpy.da.SearchCursor(fc, ['SHAPE@']) as cur:
            tot = sum(r[0].length for r in cur)
        print(f"{fc}: count={cnt}, total_length={tot/1000.0:.2f} km")
