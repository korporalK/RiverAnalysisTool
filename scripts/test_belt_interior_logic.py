# -*- coding: utf-8 -*-
import arcpy, pyproj, json
from shapely import wkt
from shapely.geometry import Point, LineString, MultiPolygon, box
from shapely.ops import unary_union, transform, nearest_points
from shapely.strtree import STRtree
from shapely.prepared import prep

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    centerline = wkt.loads(next(cur)[0])
if hasattr(centerline, 'geoms'):
    centerline = LineString([c for g in centerline.geoms for c in g.coords])

raw_polys = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']) as cur:
    for r in cur:
        raw_polys.append({'oid': r[0], 'area_3857': r[1], 'perim_3857': r[2], 'geom': wkt.loads(r[3])})

# Major continuous trunk channels: area >= 5 km2 along centerline
trunk_items = [p for p in raw_polys if p['area_3857'] >= 5_000_000.0 and centerline.distance(p['geom']) <= 1200.0]
trunk_geoms = [p['geom'] for p in trunk_items]
trunk_oids = set(p['oid'] for p in trunk_items)
tot_trunk_area = sum(p['area_3857'] for p in trunk_items) / 1e6
print("Major trunk channels:", len(trunk_items), "polygons,", round(tot_trunk_area, 1), "km2")

trunk_union = unary_union(trunk_geoms)
# Active braid belt: closing of all water within 2 km of centerline
corridor_water = [p['geom'] for p in raw_polys if centerline.distance(p['geom']) <= 2500.0 and p['area_3857'] >= 100_000.0]
braid_belt = unary_union(corridor_water).buffer(800.0).buffer(-800.0)
prep_belt = prep(braid_belt)
trunk_tree = STRtree(trunk_geoms)

print("Active braid plain envelope area:", round(braid_belt.area / 1e6, 1), "km2")

# Test secondary features inside the braid belt
failing_in_belt = []
for p in raw_polys:
    if p['oid'] in trunk_oids:
        continue
    geom = p['geom']
    if not prep_belt.intersects(geom):
        continue
    # Inside belt
    p_box = box(geom.bounds[0]-15000.0, geom.bounds[1]-15000.0, geom.bounds[2]+15000.0, geom.bounds[3]+15000.0)
    near_indices = trunk_tree.query(p_box)
    near_trunks = [trunk_geoms[int(i)] for i in near_indices]
    if not near_trunks:
        continue
    u_trunk = unary_union(near_trunks)
    
    # Gap measurement
    mrr = geom.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)
    edges = [LineString([coords[i], coords[i+1]]) for i in range(4)]
    edges.sort(key=lambda e: e.length, reverse=True)
    mid1 = Point((edges[0].coords[0][0] + edges[1].coords[1][0])/2.0, (edges[0].coords[0][1] + edges[1].coords[1][1])/2.0)
    mid2 = Point((edges[0].coords[1][0] + edges[0].coords[1][1])/2.0, (edges[0].coords[1][1] + edges[1].coords[0][1])/2.0)
    axis_line = LineString([mid1, mid2])
    pts = list(geom.exterior.coords) if hasattr(geom, 'exterior') else list(max(geom.geoms, key=lambda g: g.area).exterior.coords)
    proj = [(axis_line.project(Point(pt)), Point(pt)) for pt in pts]
    proj.sort(key=lambda x: x[0])
    d1 = u_trunk.distance(proj[0][1])
    d2 = u_trunk.distance(proj[-1][1])
    inlet_gap = min(d1, d2)
    outlet_gap = max(d1, d2)
    
    if outlet_gap > 1200.0:  # fails two-end connectivity to trunk
        failing_in_belt.append({
            'oid': p['oid'],
            'area_ha': p['area_3857'] / 10000.0,
            'inlet_gap_m': round(inlet_gap, 1),
            'outlet_gap_m': round(outlet_gap, 1)
        })

failing_in_belt.sort(key=lambda x: x['area_ha'], reverse=True)
print("Secondary features inside braid belt failing two-end connectivity to trunk (>1200m):", len(failing_in_belt))
print("Top 15:")
for r in failing_in_belt[:15]:
    print("OID", r['oid'], ":", round(r['area_ha'], 1), "ha, inlet gap =", r['inlet_gap_m'], "m, outlet gap =", r['outlet_gap_m'], "m")
