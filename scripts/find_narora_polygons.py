import arcpy
from shapely import wkt
from shapely.geometry import Point
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

wm = pyproj.CRS("EPSG:3857")
wgs84 = pyproj.CRS("EPSG:4326")
to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform

# Narora coordinates
narora_pt = (78.4239, 28.1978)

fields = ['OBJECTID', 'Shape_Area', 'SHAPE@WKT']
narora_polys = []
with arcpy.da.SearchCursor(raw_fc, fields) as cur:
    for r in cur:
        oid = r[0]
        a = r[1]
        g = wkt.loads(r[2])
        c = g.centroid
        lon, lat = to_wgs84(c.x, c.y)
        d_deg = ((lon - narora_pt[0])**2 + (lat - narora_pt[1])**2)**0.5
        if d_deg < 0.08:
            narora_polys.append((oid, lon, lat, a/10000.0, d_deg * 111.0))

print("Polygons near Narora Barrage (78.4239E, 28.1978N):")
for p in sorted(narora_polys, key=lambda x: x[4])[:10]:
    print(f"OID {p[0]}: Lon={p[1]:.4f}, Lat={p[2]:.4f}, Area={p[3]:.2f} ha, Dist={p[4]:.2f} km")
