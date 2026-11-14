import os, sys, arcpy, pyproj, math
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union, split
import pandas as pd
import numpy as np

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"
lb_leg_fc = f"{gdb}/Ganga_2022_Left_Bank"
rb_leg_fc = f"{gdb}/Ganga_2022_Right_Bank"

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
wgs84 = pyproj.CRS("EPSG:4326")

to_utm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_wm = pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform
to_wgs = pyproj.Transformer.from_crs(utm44, wgs84, always_xy=True).transform

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl_wm = get_single_line(wkt.loads(next(cur)[0]))

# Load classification CSV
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

# Collect Domain 1 geoms up to 210 km
d1_geoms_all = []
d1_geoms_from50k = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT']) as cur:
    for oid, gwkt in cur:
        cinfo = oid_to_class.get(oid)
        if cinfo and cinfo['domain'] == 1:
            g_wm = wkt.loads(gwkt)
            st = cl_wm.project(g_wm.centroid)
            if st <= 210000.0:
                g_utm = transform(to_utm, g_wm)
                d1_geoms_all.append((oid, st, g_utm))
                if st >= 48000.0:
                    d1_geoms_from50k.append((oid, st, g_utm))

print(f"Total D1 features <= 210 km: {len(d1_geoms_all)}")
print(f"Total D1 features 48k to 210 km: {len(d1_geoms_from50k)}")

# Check morphological closing for 48k to 210k
geoms = [g for _, _, g in d1_geoms_from50k]
u = unary_union(geoms)
R = 1200.0
b_pos = u.buffer(R, resolution=16)
if isinstance(b_pos, MultiPolygon):
    b_pos_filled = MultiPolygon([Polygon(g.exterior) for g in b_pos.geoms])
else:
    b_pos_filled = Polygon(b_pos.exterior)
belt = b_pos_filled.buffer(-R, resolution=16)
print(f"Belt type: {belt.geom_type}")
if isinstance(belt, MultiPolygon):
    print(f"Belt components: {len(belt.geoms)}")
    for i, g in enumerate(belt.geoms):
        print(f"  Component {i}: area={g.area/10000:.1f} ha")
else:
    print(f"Belt area: {belt.area/10000:.1f} ha")
