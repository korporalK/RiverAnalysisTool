import arcpy
from shapely import wkt
from shapely.geometry import box
import os

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
bbox = box(9538000, 2935000, 9552000, 2947000)

steps = [
    'Step6_Raw_Left_Bank',
    'Step7_Trimmed_Left_Bank',
    'Step8_Pruned_Left_Bank',
    'Step9_Final_Smoothed_LB'
]

for s in steps:
    fc = os.path.join(gdb, s)
    if not arcpy.Exists(fc):
        print(f'{s}: NOT FOUND')
        continue
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            inter = g.intersection(bbox)
            print(f'{s}: in bbox type={inter.geom_type}, length={inter.length/1e3:.2f} km, is_simple={inter.is_simple}')
