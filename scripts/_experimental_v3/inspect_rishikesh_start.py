import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString
from shapely.ops import transform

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

wgs84 = pyproj.CRS('EPSG:4326')
wm = pyproj.CRS('EPSG:3857')
to_wgs = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform

p_lb0 = Point(lb.coords[0])
p_rb0 = Point(rb.coords[0])
lon_lb0, lat_lb0 = to_wgs(p_lb0.x, p_lb0.y)
lon_rb0, lat_rb0 = to_wgs(p_rb0.x, p_rb0.y)
s_lb0 = cl.project(p_lb0)
s_rb0 = cl.project(p_rb0)

print(f"Legacy LB start: st={s_lb0/1000:.3f} km, lon={lon_lb0:.4f}, lat={lat_lb0:.4f}")
print(f"Legacy RB start: st={s_rb0/1000:.3f} km, lon={lon_rb0:.4f}, lat={lat_rb0:.4f}")

p_cl50 = cl.interpolate(50000.0)
lon_50, lat_50 = to_wgs(p_cl50.x, p_cl50.y)
print(f"Centerline 50.0 km: lon={lon_50:.4f}, lat={lat_50:.4f}")

p_cl5185 = cl.interpolate(51850.0)
lon_5185, lat_5185 = to_wgs(p_cl5185.x, p_cl5185.y)
print(f"Centerline 51.85 km: lon={lon_5185:.4f}, lat={lat_5185:.4f}")

# Check water polygons near 50-55 km
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT']) as cur:
    for oid, gwkt in cur:
        g = wkt.loads(gwkt)
        st = cl.project(g.centroid)
        if 48000.0 <= st <= 55000.0:
            lon, lat = to_wgs(g.centroid.x, g.centroid.y)
            print(f"Water OID {oid}: centroid st={st/1000:.2f} km, lon={lon:.4f}, lat={lat:.4f}, area={g.area/10000:.1f} ha")
