import arcpy, json
from shapely import wkt
from shapely.geometry import Point
from shapely.ops import transform
import pyproj

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

wm = pyproj.CRS("EPSG:3857")
utm44 = pyproj.CRS("EPSG:32644")
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform

with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT'], "OBJECTID = 317") as cur:
    row = next(cur)
    g_wm = wkt.loads(row[1])
    g_utm = transform(to_utm44, g_wm)
    mrr = g_utm.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)[:4]
    edge_lens = [Point(coords[i]).distance(Point(coords[(i+1)%4])) for i in range(4)]
    mrr_l = max(edge_lens)
    mrr_w = min(edge_lens)
    a_m2 = g_utm.area
    p_m = g_utm.length
    print(f"OID 317: Area={a_m2/10000.0:.2f} ha, Perimeter={p_m:.1f} m, MRR_L={mrr_l:.1f} m, MRR_W={mrr_w:.1f} m, Aspect={mrr_l/mrr_w:.2f}")

# Check if it was in candidate_elongated_features_metrics.json
if os.path.exists('outputs/tables/candidate_elongated_features_metrics.json'):
    with open('outputs/tables/candidate_elongated_features_metrics.json') as f:
        data = {x['oid']: x for x in json.load(f)}
        if 317 in data:
            print("Candidate metrics:", data[317])
        else:
            print("OID 317 not in candidate_elongated_features_metrics.json")
