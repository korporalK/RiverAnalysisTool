import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]:
                return load_wkt(row[0])
    return None

t_lb = get_geom('test_jordan_lb')
t_rb = get_geom('test_jordan_rb')
w_lb = get_geom('walkthrough_jordan_lb')
w_rb = get_geom('walkthrough_jordan_rb')

spots = [
    ('Spot 1: Mirzapur RB (Screenshot 1)', 9155780.8, 2902791.0, 3000),
    ('Spot 2: Mirzapur LB (Screenshot 2)', 9163140.2, 2907577.0, 3000),
    ('Spot 3: Mirzapur Center Pinch (Screenshot 3)', 9152564.9, 2912227.7, 4500),
    ('Spot 4: Patna Raghopur (Screenshot 4)', 9500129.0, 2946263.2, 8000),
    ('Spot 5: Zamania RB U-loop (Screenshot 5)', 9256524.9, 2934852.2, 4500),
]

for title, cx, cy, buf in spots:
    bbox = box(cx - buf, cy - buf, cx + buf, cy + buf)
    print(f"\n==================================================")
    print(f"{title}")
    print(f"==================================================")
    for name, g in [('walkthrough_lb', w_lb), ('walkthrough_rb', w_rb), ('test_lb', t_lb), ('test_rb', t_rb)]:
        if g:
            sub = g.intersection(bbox)
            print(f"  {name:15s}: length={sub.length:8.1f} m, geom_type={sub.geom_type}")
            if sub.geom_type == 'MultiLineString':
                print(f"    parts count = {len(sub.geoms)}")
                for pi, p in enumerate(sub.geoms):
                    print(f"      part {pi}: len={p.length:.1f} m")
