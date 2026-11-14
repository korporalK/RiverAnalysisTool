import os, sys, arcpy, pyproj, math
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform
import pandas as pd

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
wgs84 = pyproj.CRS("EPSG:4326")

to_utm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wgs = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl_wm = get_single_line(wkt.loads(next(cur)[0]))

df_class = pd.read_csv(os.path.join(repo_root, "outputs", "tables", "thalweg_continuity_vs_800m_baseline_full_comparison.csv"))
oid_to_class = {}
for _, row in df_class.iterrows():
    oids = str(row['source_oids']).split(';')
    for o in oids:
        try:
            oid_int = int(o.strip())
            oid_to_class[oid_int] = {
                'domain': int(row['thalweg_50m_domain']),
                'class': str(row['thalweg_50m_class']),
                'subtype': str(row['thalweg_50m_subtype']),
                'is_canal': bool(row['is_canal_blacklisted'])
            }
        except:
            pass

d1_list = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT', 'SHAPE@AREA']) as cur:
    for oid, gwkt, area in cur:
        cinfo = oid_to_class.get(oid)
        if cinfo and cinfo['domain'] == 1:
            g_wm = wkt.loads(gwkt)
            st = cl_wm.project(g_wm.centroid)
            if 48000.0 <= st <= 210000.0:
                g_utm = transform(to_utm, g_wm)
                d1_list.append({
                    'oid': oid,
                    'st_km': st / 1000.0,
                    'area_ha': area / 10000.0,
                    'geom_utm': g_utm
                })

d1_list.sort(key=lambda x: x['st_km'])

print(f"Total D1 features in 48-210 km: {len(d1_list)}")
print(f"{'OID':>6} | {'Station (km)':>12} | {'Area (ha)':>10} | {'Gap to Next (m)':>15}")
print("-" * 55)

for i in range(len(d1_list)):
    curr = d1_list[i]
    if i < len(d1_list) - 1:
        nxt = d1_list[i+1]
        dist = curr['geom_utm'].distance(nxt['geom_utm'])
        print(f"{curr['oid']:6d} | {curr['st_km']:12.2f} | {curr['area_ha']:10.1f} | {dist:15.1f}")
    else:
        print(f"{curr['oid']:6d} | {curr['st_km']:12.2f} | {curr['area_ha']:10.1f} | {'END':>15}")
