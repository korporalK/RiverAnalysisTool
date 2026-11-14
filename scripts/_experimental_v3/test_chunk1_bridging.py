import os, sys, arcpy, pyproj, math
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union, substring
import pandas as pd

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from RiverBodyExtractor import bridge_channel_gaps

gdb = os.path.join(repo_root, "Ganga.gdb")
raw_fc = f"{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons"
cl_fc = f"{gdb}/Ganga_2022_Centerline"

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

s_start = 50000.0
s_end = 200000.0

# Substring guide line in UTM44
cl_sub_wm = substring(cl_wm, s_start, s_end)
cl_sub_utm = transform(to_utm, cl_sub_wm)

# Collect Domain 1 geoms
d1_geoms = []
with arcpy.da.SearchCursor(raw_fc, ['OID@', 'SHAPE@WKT']) as cur:
    for oid, gwkt in cur:
        if oid_to_class.get(oid) == 1:
            g_wm = wkt.loads(gwkt)
            st = cl_wm.project(g_wm.centroid)
            if s_start - 5000.0 <= st <= s_end + 5000.0:
                g_utm = transform(to_utm, g_wm)
                d1_geoms.append(g_utm)

print(f"Collected {len(d1_geoms)} Domain 1 polygons for Chunk 1.")

# Run bridge_channel_gaps
solid, conns, records = bridge_channel_gaps(
    channel_polygons=d1_geoms,
    guide_line=cl_sub_utm,
    bridge_width_m=120.0,
    welding_buffer_m=15.0,
    max_bridge_gap_m=25000.0,
    max_island_area_m2=1_000_000.0,
    max_braid_gap_m=2400.0,
    min_braid_area_m2=30_000.0,
    min_braid_char_width_m=25.0,
    max_braid_dist_from_guide_m=4000.0,
    return_records=True
)

print(f"Solid geom type: {solid.geom_type}")
if isinstance(solid, MultiPolygon):
    print(f"Solid components: {len(solid.geoms)}")
    for i, g in enumerate(solid.geoms):
        print(f"  Component {i}: area={g.area/10000:.1f} ha")
else:
    print(f"Solid area: {solid.area/10000:.1f} ha")

print(f"Connectors injected: {len(records)}")
for r in records:
    c_type = r.get("connector_type")
    gap = r.get("gap_length_m")
    st0 = r.get("station_start_m")
    st1 = r.get("station_end_m")
    print(f"  Type: {c_type}, gap: {gap} m, station: {st0/1000:.1f} - {st1/1000:.1f} km")
