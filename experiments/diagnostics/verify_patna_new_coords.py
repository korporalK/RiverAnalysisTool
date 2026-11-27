import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, LineString

from test_patna_new_banks import new_lb, new_rb

xs = [9485000, 9488000, 9490000, 9492000, 9494000, 9496000, 9498000, 9500000, 9502000, 9505000]

print(f"{'X':10s} | {'New_LB_Y':15s} | {'New_RB_Y':15s} | {'Diff_Y (m)':10s}")
print("-" * 60)

for x in xs:
    v = LineString([(x, 2930000), (x, 2965000)])
    i_lb = new_lb.intersection(v)
    i_rb = new_rb.intersection(v)
    
    y_lb = f"{i_lb.y:.1f}" if i_lb.geom_type == 'Point' else (f"{[p.y for p in i_lb.geoms]}" if i_lb.geom_type == 'MultiPoint' else "None")
    y_rb = f"{i_rb.y:.1f}" if i_rb.geom_type == 'Point' else (f"{[p.y for p in i_rb.geoms]}" if i_rb.geom_type == 'MultiPoint' else "None")
    
    diff = "N/A"
    if i_lb.geom_type == 'Point' and i_rb.geom_type == 'Point':
        diff = f"{abs(i_lb.y - i_rb.y):.1f}"
        
    print(f"{x:10d} | {y_lb:15s} | {y_rb:15s} | {diff:10s}")
