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

s5 = get_geom('Step5_Pruned_Channel_Envelope')
s6_lb = get_geom('Step6_Raw_Left_Bank')
s6_rb = get_geom('Step6_Raw_Right_Bank')
t_lb = get_geom('test_jordan_lb')

b = box(9480000, 2938000, 9510000, 2955000)

print("Step 5 exterior bounds in Patna box:")
c_s5 = s5.intersection(b)
print(f"S5 geom_type in box: {c_s5.geom_type}")
if c_s5.geom_type == 'Polygon':
    print(f"S5 exterior bounds: {c_s5.exterior.bounds}")
    print(f"S5 holes: {len(c_s5.interiors)}")
    for i, h in enumerate(c_s5.interiors):
        from shapely.geometry import Polygon
        hp = Polygon(h)
        print(f"  Hole {i}: area={hp.area/1e6:.2f} km2, bounds={hp.bounds}")

print("\nStep 6 LB lines in box:")
c_s6_lb = s6_lb.intersection(b)
if c_s6_lb.geom_type == 'LineString':
    print(f"S6 LB bounds: {c_s6_lb.bounds}, len={c_s6_lb.length:.1f} m")
elif c_s6_lb.geom_type == 'MultiLineString':
    for idx, l in enumerate(c_s6_lb.geoms):
        print(f"  Part {idx}: len={l.length:.1f} m, bounds={l.bounds}")

print("\ntest_jordan_lb lines in box:")
c_t_lb = t_lb.intersection(b)
if c_t_lb.geom_type == 'LineString':
    print(f"test_jordan_lb bounds: {c_t_lb.bounds}, len={c_t_lb.length:.1f} m")
elif c_t_lb.geom_type == 'MultiLineString':
    for idx, l in enumerate(c_t_lb.geoms):
        print(f"  Part {idx}: len={l.length:.1f} m, bounds={l.bounds}")
