import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box
from shapely.strtree import STRtree

from RiverBodyExtractor import prune_dimensionless_confluence_loops

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

guide_line = None
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

water_tree = STRtree(step2_geoms)

print("Running original prune_dimensionless_confluence_loops...")
rb_pruned_orig, cuts_orig = prune_dimensionless_confluence_loops(
    bankline=rb,
    guide_line=guide_line,
    opposite_bank=lb,
    step1_water=step2_geoms,
    xi_threshold=0.18,
    eta_threshold=0.18,
    min_loop_length_m=1000.0,
    max_mouth_width_m=800.0
)
print(f"Original pruner: {len(cuts_orig)} cuts, length: {rb.length/1000.0:.2f} -> {rb_pruned_orig.length/1000.0:.2f} km")

# Now let's see why Zamania was not cut in original pruner:
# Zamania station is ~1230 to 1247 km
zamania_cuts = [c for c in cuts_orig if 1225_000 <= c[0] <= 1250_000]
print(f"Cuts near Zamania in original pruner: {len(zamania_cuts)}")
