import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import Point, box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur:
        lb = load_wkt(row[0])
        break

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur:
        rb = load_wkt(row[0])
        break

with arcpy.da.SearchCursor('test_jordan_water_envelope', ['SHAPE@WKT']) as cur:
    for row in cur:
        env = load_wkt(row[0])
        break

spots = [
    ('Spot 1: Mirzapur RB (Screenshot 1)', 9155780.8, 2902791.0, 4000),
    ('Spot 2: Mirzapur LB (Screenshot 2)', 9163140.2, 2907577.0, 4000),
    ('Spot 3: Mirzapur Center Pinch (Screenshot 3)', 9152564.9, 2912227.7, 5000),
    ('Spot 4: Patna Raghopur (Screenshot 4)', 9500129.0, 2946263.2, 10000),
    ('Spot 5: Zamania RB U-loop (Screenshot 5)', 9256524.9, 2934852.2, 6000),
]

for title, cx, cy, buf in spots:
    b = box(cx - buf, cy - buf, cx + buf, cy + buf)
    sub_lb = lb.intersection(b)
    sub_rb = rb.intersection(b)
    sub_env = env.intersection(b)
    print(f"=== {title} ===")
    print(f"LB length in box: {sub_lb.length:.1f} m, type: {sub_lb.geom_type}")
    print(f"RB length in box: {sub_rb.length:.1f} m, type: {sub_rb.geom_type}")
    print(f"Env area in box: {sub_env.area/1e6:.2f} km2")
