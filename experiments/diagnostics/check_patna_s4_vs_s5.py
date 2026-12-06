import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdbi = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdbi

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

s4 = get_geom('Step4_Unified_Corridor_Envelope')
s5 = get_geom('Step5_Pruned_Channel_Envelope')

b_patna = box(9480000, 2935000, 9510000, 2960000)

step2_geoms = []
with arcpy.da.SearchCursor("Step2_Reach_Span_Filtered", ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

print(f"S4 area in box: {s4.intersection(b_patna).area/1e6:.2f} km2")
print(f"S5 area in box: {s5.intersection(b_patna).area/1e6:.2f} km2")

# Check each water polygon in Patna box: which ones are outside S4? Which ones outside S5?
w_out_s4 = []
w_out_s5 = []
for wg in step2_geoms:
    if wg.intersects(b_patna):
        c = wg.intersection(b_patna)
        out4 = c.difference(s4)
        if out4.area > 10000:
            w_out_s4.append((out4.area, c.centroid.x, c.centroid.y))
        out5 = c.difference(s5)
        if out5.area > 10000:
            w_out_s5.append((out5.area, c.centroid.x, c.centroid.y))

print(f"\nPolygons with >0.01 km2 outside S4: {len(w_out_s4)}")
for a, cx, cy in sorted(w_out_s4, key=lambda x: -x[0]):
    print(f"  Area={a/1e6:5.2f} km2, centroid=({cx:.1f}, {cy:.1f})")

print(f"\nPolygons with >0.01 km2 outside S5: {len(w_out_s5)}")
for a, cx, cy in sorted(w_out_s5, key=lambda x: -x[0]):
    print(f"  Area={a/1e6:5.2f} km2, centroid=({cx:.1f}, {cy:.1f})")
