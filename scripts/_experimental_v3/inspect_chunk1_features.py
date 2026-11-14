import os, sys, arcpy, pyproj, math
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform
import pandas as pd

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
gdb = os.path.join(repo_root, "Ganga.gdb")
cl_fc = f"{gdb}/Ganga_2022_Centerline"
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"

# Load centerline
with arcpy.da.SearchCursor(cl_fc, ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'):
    cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

print(f"Centerline total length: {cl_wm.length/1000.0:.2f} km")

# Load classification CSV
df_class = pd.read_csv(os.path.join(repo_root, "outputs", "tables", "thalweg_continuity_vs_800m_baseline_full_comparison.csv"))
# create mapping from source_oid to classification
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

print(f"Mapped {len(oid_to_class)} OIDs from classification table.")

# Inspect raw water features in station 0 to 220 km
fields = [f.name for f in arcpy.ListFields(raw_fc)]
area_field = 'Area_ha' if 'Area_ha' in fields else ('Shape_Area' if 'Shape_Area' in fields else 'SHAPE@AREA')
print(f"Using area field: {area_field}")

features = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT', 'SHAPE@AREA']) as cur:
    for oid, geom_wkt, shape_area in cur:
        g = wkt.loads(geom_wkt)
        pt = g.centroid
        st = cl_wm.project(pt)
        if st <= 220000.0:
            cinfo = oid_to_class.get(oid, {'domain': 0, 'class': 'UNKNOWN', 'subtype': 'UNKNOWN', 'is_canal': False})
            features.append({
                'oid': oid,
                'station_km': st / 1000.0,
                'dist_m': pt.distance(cl_wm),
                'area_ha': shape_area / 10000.0,
                'domain': cinfo['domain'],
                'class': cinfo['class'],
                'subtype': cinfo['subtype'],
                'is_canal': cinfo['is_canal']
            })

df_feat = pd.DataFrame(features).sort_values('station_km')
print(f"Found {len(df_feat)} features with centroid station <= 220 km.")
print(f"Domain 1 count: {(df_feat['domain'] == 1).sum()}, Domain 0 count: {(df_feat['domain'] == 0).sum()}")

print("\nFeatures under 55 km (Rishikesh and upstream):")
print(df_feat[df_feat['station_km'] < 55.0][['oid', 'station_km', 'dist_m', 'area_ha', 'domain', 'class', 'subtype']])

print("\nFeatures near Bhimgoda Barrage (station 90 to 98 km):")
print(df_feat[(df_feat['station_km'] >= 90.0) & (df_feat['station_km'] <= 98.0)][['oid', 'station_km', 'dist_m', 'area_ha', 'domain', 'class', 'is_canal']])

print("\nFeatures near Bijnor Barrage (station 185 to 195 km):")
print(df_feat[(df_feat['station_km'] >= 185.0) & (df_feat['station_km'] <= 195.0)][['oid', 'station_km', 'dist_m', 'area_ha', 'domain', 'class', 'is_canal']])
