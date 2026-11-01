import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Polygon

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

def get_geom(fc):
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

s4 = get_geom('Step4_Unified_Corridor_Envelope')
s5 = get_geom('Step5_Pruned_Channel_Envelope')
s6_lb = get_geom('Step6_Raw_Left_Bank')
s6_rb = get_geom('Step6_Raw_Right_Bank')

b_patna = box(9480000, 2938000, 9515000, 2958000)

s4_sub = s4.intersection(b_patna)
s5_sub = s5.intersection(b_patna)
s6_lb_sub = s6_lb.intersection(b_patna)
s6_rb_sub = s6_rb.intersection(b_patna)

print(f"Step 4 in box: area={s4_sub.area/1e6:.2f} km2, type={s4_sub.geom_type}")
print(f"Step 5 in box: area={s5_sub.area/1e6:.2f} km2, type={s5_sub.geom_type}")
print(f"Step 6 LB in box: len={s6_lb_sub.length:.1f} m, type={s6_lb_sub.geom_type}")
print(f"Step 6 RB in box: len={s6_rb_sub.length:.1f} m, type={s6_rb_sub.geom_type}")

# Check difference between S4 and S5 in Patna box
diff = s4_sub.difference(s5_sub)
print(f"Area removed between Step 4 and Step 5 in Patna: {diff.area/1e6:.2f} km2")
if diff.area > 1000:
    if diff.geom_type == 'Polygon':
        print(f"  Diff poly centroid: ({diff.centroid.x:.1f}, {diff.centroid.y:.1f})")
    elif diff.geom_type == 'MultiPolygon':
        for idx, p in enumerate(diff.geoms):
            if p.area > 10000:
                print(f"  Diff part {idx}: area={p.area/1e6:.2f} km2, centroid=({p.centroid.x:.1f}, {p.centroid.y:.1f})")
