import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union
import pandas as pd

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
to_utm = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform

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
            oid_to_class[oid_int] = int(row['thalweg_50m_domain'])
        except:
            pass

d1_geoms = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT']) as cur:
    for oid, gwkt in cur:
        if oid_to_class.get(oid) == 1:
            g_wm = wkt.loads(gwkt)
            st = cl_wm.project(g_wm.centroid)
            if 48000.0 <= st <= 205000.0:
                g_utm = transform(to_utm, g_wm)
                d1_geoms.append((oid, st, g_utm))

u = unary_union([g for _, _, g in d1_geoms])
R = 1200.0
b_pos = u.buffer(R, resolution=16)
if isinstance(b_pos, MultiPolygon):
    b_pos_filled = MultiPolygon([Polygon(g.exterior) for g in b_pos.geoms])
else:
    b_pos_filled = Polygon(b_pos.exterior)
belt = b_pos_filled.buffer(-R, resolution=16)

comps = list(belt.geoms) if isinstance(belt, MultiPolygon) else [belt]
print(f"Total belt components: {len(comps)}")

comp_info = []
for i, c in enumerate(comps):
    # Find stations along centerline
    # sample points along exterior
    ext_pts = [Point(pt) for pt in c.exterior.coords]
    ext_wm = [transform(pyproj.Transformer.from_crs(utm44, wm, always_xy=True).transform, p) for p in ext_pts]
    sts = [cl_wm.project(p) for p in ext_wm]
    min_st, max_st = min(sts), max(sts)
    comp_info.append({
        'comp_id': i,
        'area_ha': c.area / 10000.0,
        'min_st_km': min_st / 1000.0,
        'max_st_km': max_st / 1000.0
    })

df_comps = pd.DataFrame(comp_info).sort_values('min_st_km')
print(df_comps.to_string(index=False))
