import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString

gdb = r'C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
cl_fc = f'{gdb}/Ganga_2022_Centerline'
lb_fc = f'{gdb}/Ganga_2022_Left_Bank'
rb_fc = f'{gdb}/Ganga_2022_Right_Bank'

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(lb_fc, ['SHAPE@WKT']) as cur:
    lb = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(rb_fc, ['SHAPE@WKT']) as cur:
    rb = get_single_line(wkt.loads(next(cur)[0]))

# Check legacy banklines length and continuity between 51.85 km and 200 km
t_start_s = 50000.0
t_end_s = 200000.0

# Sample points along legacy LB and RB
lb_sub = [p for p in [Point(c) for c in lb.coords] if t_start_s <= cl.project(p) <= t_end_s]
rb_sub = [p for p in [Point(c) for c in rb.coords] if t_start_s <= cl.project(p) <= t_end_s]

print(f"Legacy LB points in reach: {len(lb_sub)}")
print(f"Legacy RB points in reach: {len(rb_sub)}")
if lb_sub:
    print(f"Legacy LB sub min st: {cl.project(lb_sub[0])/1000:.2f} km, max st: {cl.project(lb_sub[-1])/1000:.2f} km")
if rb_sub:
    print(f"Legacy RB sub min st: {cl.project(rb_sub[0])/1000:.2f} km, max st: {cl.project(rb_sub[-1])/1000:.2f} km")
