import os, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString

gdb = r'C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
cl_fc = f'{gdb}/Ganga_2022_Centerline'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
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

wgs84 = pyproj.CRS('EPSG:4326')
wm = pyproj.CRS('EPSG:3857')
to_wgs = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform

print("Sampling Centerline and Legacy Banks between 93 km and 110 km:")
for s in range(93000, 111000, 2000):
    p_cl = cl.interpolate(s)
    lon_cl, lat_cl = to_wgs(p_cl.x, p_cl.y)
    p_lb = lb.interpolate(lb.project(p_cl))
    p_rb = rb.interpolate(rb.project(p_cl))
    lon_lb, lat_lb = to_wgs(p_lb.x, p_lb.y)
    lon_rb, lat_rb = to_wgs(p_rb.x, p_rb.y)
    dist_bank = p_lb.distance(p_rb)
    print(f"Station {s/1000:.1f} km: CL=({lon_cl:.4f}, {lat_cl:.4f}), LB=({lon_lb:.4f}, {lat_lb:.4f}), RB=({lon_rb:.4f}, {lat_rb:.4f}), BankWidth={dist_bank:.1f} m")

# Also check OID 85, 87, 88, 92, 99, 106, 113
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT']) as cur:
    for oid, gwkt in cur:
        if oid in [84, 85, 87, 88, 92, 99, 106, 109, 110, 113]:
            g = wkt.loads(gwkt)
            c = g.centroid
            lon, lat = to_wgs(c.x, c.y)
            st = cl.project(c)
            d_cl = c.distance(cl)
            d_lb = c.distance(lb)
            d_rb = c.distance(rb)
            print(f"OID {oid:3d}: st={st/1000:.1f} km, lon={lon:.4f}, lat={lat:.4f}, dist_cl={d_cl:.1f} m, dist_lb={d_lb:.1f} m, dist_rb={d_rb:.1f} m")
