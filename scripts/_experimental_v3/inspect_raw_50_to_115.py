import os, sys, arcpy, pyproj, math
from shapely import wkt
from shapely.geometry import Point, LineString
import pandas as pd

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
wgs84 = pyproj.CRS("EPSG:4326")

to_wgs = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl_wm = get_single_line(wkt.loads(next(cur)[0]))

df_comp = pd.read_csv(os.path.join(repo_root, "outputs", "tables", "thalweg_continuity_vs_800m_baseline_full_comparison.csv"))

features = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT', 'SHAPE@AREA']) as cur:
    for oid, gwkt, area in cur:
        g = wkt.loads(gwkt)
        st = cl_wm.project(g.centroid)
        if 50000.0 <= st <= 115000.0:
            lon, lat = to_wgs(g.centroid.x, g.centroid.y)
            dist_cl = g.centroid.distance(cl_wm)
            # Find in df_comp
            m = df_comp[df_comp['source_oids'].astype(str).str.contains(rf'\b{oid}\b', regex=True)]
            if not m.empty:
                r = m.iloc[0]
                d50 = r['thalweg_50m_domain']
                c50 = r['thalweg_50m_class']
                s50 = r['thalweg_50m_subtype']
                canal = r['is_canal_blacklisted']
                b800 = r['baseline_800m_domain']
            else:
                d50, c50, s50, canal, b800 = -1, 'MISSING', 'MISSING', False, -1
            features.append({
                'oid': oid,
                'st_km': round(st / 1000.0, 2),
                'dist_cl_m': round(dist_cl, 1),
                'area_ha': round(area / 10000.0, 1),
                'd50': d50,
                'c50': c50,
                's50': s50,
                'canal': canal,
                'b800': b800,
                'lon': round(lon, 4),
                'lat': round(lat, 4)
            })

df = pd.DataFrame(features).sort_values('st_km')
print(f"Total features between 50k and 115k: {len(df)}")
pd.set_option('display.max_rows', 100)
print(df[['oid', 'st_km', 'dist_cl_m', 'area_ha', 'd50', 'b800', 'c50', 'canal']])
