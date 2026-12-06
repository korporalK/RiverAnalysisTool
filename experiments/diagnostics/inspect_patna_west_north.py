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

s4 = get_geom('Step4_Unified_Corridor_Envelope')
s5 = get_geom('Step5_Pruned_Channel_Envelope')
s2_geoms = []
with arcpy.da.SearchCursor('Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s2_geoms.append(load_wkt(row[0]))

# Box covering western north channel: X in [9470000, 9495000], Y in [2945000, 2960000]
b_west = box(9470000, 2945000, 9495000, 2960000)

w_in_box = []
for g in s2_geoms:
    if g.intersects(b_west):
        clipped = g.intersection(b_west)
        if clipped.area > 50_000:
            c = clipped.centroid
            # Check overlap with s4 and s5
            c_s4 = clipped.intersection(s4).area / clipped.area
            c_s5 = clipped.intersection(s5).area / clipped.area
            w_in_box.append((clipped.area, c.x, c.y, c_s4, c_s5))

print(f"Water polygons in western north channel box (area > 50k m2): {len(w_in_box)}")
for a, cx, cy, c_s4, c_s5 in sorted(w_in_box, key=lambda x: -x[0]):
    print(f"Area={a/1e6:5.2f} km2, centroid=({cx:.1f}, {cy:.1f}), in_S4={c_s4*100:5.1f}%, in_S5={c_s5*100:5.1f}%")
