import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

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

print("=== Spot 4: Patna (9500129.0, 2946263.2) ===")
b4 = box(9500129.0 - 15000, 2946263.2 - 10000, 9500129.0 + 15000, 2946263.2 + 10000)
sub_lb4 = lb.intersection(b4)
sub_rb4 = rb.intersection(b4)
w_total4 = 0
w_outside4 = 0
for wg in step2_geoms:
    if wg.intersects(b4):
        clipped = wg.intersection(b4)
        w_total4 += clipped.area
        out = clipped.difference(env)
        w_outside4 += out.area
print(f"Patna water total: {w_total4/1e6:.2f} km2, water outside envelope: {w_outside4/1e6:.2f} km2 ({w_outside4/max(w_total4,1)*100:.1f}%)")

print("\n=== Spot 5: Zamania U-loop (9256524.9, 2934852.2) ===")
b5 = box(9256524.9 - 6000, 2934852.2 - 6000, 9256524.9 + 6000, 2934852.2 + 6000)
sub_lb5 = lb.intersection(b5)
sub_rb5 = rb.intersection(b5)
print(f"Zamania box LB len: {sub_lb5.length:.1f} m, RB len: {sub_rb5.length:.1f} m")
