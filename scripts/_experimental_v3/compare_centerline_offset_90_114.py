import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString

gdb = r'C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
cl_fc = f'{gdb}/Ganga_2022_Centerline'
cl_simp_fc = f'{gdb}/Ganga_Centerline_Simplified'
lb_fc = f'{gdb}/Ganga_2022_Left_Bank'
rb_fc = f'{gdb}/Ganga_2022_Right_Bank'

def get_line(fc):
    if not arcpy.Exists(fc): return None
    with arcpy.da.SearchCursor(fc, ['SHAPE@WKT']) as cur:
        g = wkt.loads(next(cur)[0])
        if hasattr(g, 'geoms'):
            return max(g.geoms, key=lambda p: p.length)
        return g

cl = get_line(cl_fc)
cl_s = get_line(cl_simp_fc)
lb = get_line(lb_fc)
rb = get_line(rb_fc)

wgs84 = pyproj.CRS('EPSG:4326')
wm = pyproj.CRS('EPSG:3857')
to_wgs = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform

print("Comparing Centerline vs Legacy Banks between 90 km and 112 km:")
for s in range(90000, 114000, 2000):
    p_cl = cl.interpolate(s)
    lon_cl, lat_cl = to_wgs(p_cl.x, p_cl.y)
    p_lb = lb.interpolate(lb.project(p_cl))
    p_rb = rb.interpolate(rb.project(p_cl))
    mid_x, mid_y = (p_lb.x + p_rb.x)/2.0, (p_lb.y + p_rb.y)/2.0
    lon_mid, lat_mid = to_wgs(mid_x, mid_y)
    d_cl_to_mid = p_cl.distance(Point(mid_x, mid_y))
    print(f"Station {s/1000:5.1f} km: CL=({lon_cl:.4f}, {lat_cl:.4f}), LegacyMid=({lon_mid:.4f}, {lat_mid:.4f}), Offset={d_cl_to_mid:6.1f} m")
