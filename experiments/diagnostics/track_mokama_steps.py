import arcpy
from shapely import wkt
from shapely.geometry import box
import os

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
bbox = box(9538000, 2935000, 9552000, 2947000)

steps = [
    'Step2_Reach_Span_Filtered',
    'Step3_Solid_Bankfull_Polygons',
    'Step4_Unified_Corridor_Envelope',
    'Step5_Pruned_Channel_Envelope',
    'test_jordan_water_envelope'
]

for s in steps:
    fc = os.path.join(gdb, s)
    if not arcpy.Exists(fc):
        print(f'{s}: NOT FOUND')
        continue
    geoms = []
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            g = wkt.loads(row[0])
            if g.intersects(bbox):
                geoms.append(g.intersection(bbox))
    print(f'{s}: {len(geoms)} parts intersect bbox')
    if geoms:
        total_area = sum(g.area for g in geoms)
        total_len = sum(g.length for g in geoms)
        print(f'  Area: {total_area/1e6:.2f} km2, Boundary length: {total_len/1e3:.2f} km')
