import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Point

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_water_envelope', ['SHAPE@WKT']) as cur:
    for row in cur: env = load_wkt(row[0])

step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

print("Current test_jordan lengths:")
print(f"LB: {lb.length/1000.0:.3f} km, RB: {rb.length/1000.0:.3f} km")

# Spot 1: 9155780.8, 2902791.0
b1 = box(9155780.8 - 4000, 2902791.0 - 4000, 9155780.8 + 4000, 2902791.0 + 4000)
# Spot 2: 9163140.2, 2907577.0
b2 = box(9163140.2 - 4000, 2907577.0 - 4000, 9163140.2 + 4000, 2907577.0 + 4000)
# Spot 3: 9152564.9, 2912227.7
b3 = box(9152564.9 - 5000, 2912227.7 - 5000, 9152564.9 + 5000, 2912227.7 + 5000)

for spot_name, b in [('Spot 1 (Screenshot 1 - Mirzapur RB)', b1), ('Spot 2 (Screenshot 2 - Mirzapur LB)', b2), ('Spot 3 (Screenshot 3 - Mirzapur Center Pinch)', b3)]:
    print(f"\n--- {spot_name} ---")
    sub_lb = lb.intersection(b)
    sub_rb = rb.intersection(b)
    print(f"LB in box: len={sub_lb.length:.1f} m")
    print(f"RB in box: len={sub_rb.length:.1f} m")
    # Check if there are water polygons outside the envelope or outside banks in this box
    w_outside_env = 0
    w_total = 0
    for wg in step2_geoms:
        if wg.intersects(b):
            clipped = wg.intersection(b)
            w_total += clipped.area
            out = clipped.difference(env)
            w_outside_env += out.area
    print(f"Water total in box: {w_total/1e6:.2f} km2, Water outside envelope: {w_outside_env/1e6:.2f} km2 ({w_outside_env/max(w_total,1)*100:.1f}%)")
