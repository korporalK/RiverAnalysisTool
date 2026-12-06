import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, LineString, Polygon
import math

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

guide_line = None
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

# Zamania box: X in [9250000, 9265000], Y in [2930000, 2940000]
b_zam = box(9250000, 2930000, 9265000, 2940000)
sub_rb = rb.intersection(b_zam)
print(f"Current RB in Zamania box: len={sub_rb.length:.1f} m, type={sub_rb.geom_type}")

# Test prune_hairpin_loops with max_neck_width=800m
from RiverBodyExtractor import prune_hairpin_loops

rb_pruned = prune_hairpin_loops(
    rb,
    max_neck_width=800.0,
    min_loop_length=400.0,
    max_loop_length=12000.0,
    opposite_bank=lb
)

sub_pruned = rb_pruned.intersection(b_zam)
print(f"Pruned RB in Zamania box: len={sub_pruned.length:.1f} m, type={sub_pruned.geom_type}")
print(f"Difference in box: {sub_rb.length - sub_pruned.length:.1f} m removed!")
print(f"Is simple: {rb_pruned.is_simple}, Crosses LB: {rb_pruned.crosses(lb)}")
print(f"Clearance to LB: {rb_pruned.distance(lb):.2f} m")
