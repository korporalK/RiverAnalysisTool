import arcpy
from shapely.geometry import shape

for gdb in [r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb',
            r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb',
            r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb']:
    arcpy.env.workspace = gdb
    print(f"\n=== GDB: {gdb} ===")
    for fc in arcpy.ListFeatureClasses():
        if any(w in fc.lower() for w in ['lb', 'rb', 'bank', 'left', 'right']):
            with arcpy.da.SearchCursor(fc, ['SHAPE@']) as cur:
                total_len = sum(row[0].length for row in cur)
            print(f"  {fc}: {total_len/1000.0:.2f} km")
