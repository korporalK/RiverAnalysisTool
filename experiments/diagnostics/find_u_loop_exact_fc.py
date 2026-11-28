import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

b = box(9253000, 2928000, 9258000, 2933000)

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
                        if g.intersects(b):
                            sub = g.intersection(b)
                            print(f"{gdb}\\{fc} (OID {row[0]}): intersects U-loop box, len={sub.length:.1f} m, min_y={sub.bounds[1]:.1f}")
