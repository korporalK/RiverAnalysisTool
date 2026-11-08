import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

b_patna = box(9480000, 2938000, 9515000, 2958000)

for step in ['Step6_Raw_Left_Bank', 'Step7_Trimmed_Left_Bank', 'Step8_Pruned_Left_Bank', 'Step9_Final_Smoothed_LB',
             'Step6_Raw_Right_Bank', 'Step7_Trimmed_Right_Bank', 'Step8_Pruned_Right_Bank', 'Step9_Final_Smoothed_RB']:
    g = get_geom(step)
    if g:
        sub = g.intersection(b_patna)
        print(f"{step:30s}: len={sub.length:8.1f} m, type={sub.geom_type}")
