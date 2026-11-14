# -*- coding: utf-8 -*-
"""
recompute_target_gaps_voronoi.py

Recomputes inlet/outlet gaps for the six key validation features:
OIDs: 1182, 1199, 1538, 2040, 2097, 2323
using:
1. Final Voronoi Midline Graph Longest Path extraction.
2. Final Primary River Network definition (excluding canals, including wide braided trunks).
3. Local UTM ground distance (UTM 44N / 45N).
Compares directly against previous MRR-axis gaps.
"""

import os, sys, math, json
import numpy as np
import networkx as nx
import arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon, MultiPoint, box
from shapely.ops import voronoi_diagram, transform, nearest_points, unary_union
from shapely.strtree import STRtree

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'
centerline_fc = f'{gdb}/Ganga_2022_Centerline'

wm = pyproj.CRS('EPSG:3857')
wgs84 = pyproj.CRS('EPSG:4326')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

to_wgs84 = pyproj.Transformer.from_crs(wm, wgs84, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

# 1. Load Centerline
with arcpy.da.SearchCursor(centerline_fc, ['SHAPE@WKT']) as cur:
    c_wkt = next(cur)[0]
    centerline_geom = wkt.loads(c_wkt)
if hasattr(centerline_geom, 'geoms'):
    centerline_geom = LineString([c for g in centerline_geom.geoms for c in g.coords])

# 2. Load all raw water polygons
print("Loading raw water polygons...", flush=True)
all_polys = []
with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'Shape_Area', 'Shape_Length', 'SHAPE@WKT']) as cur:
    for r in cur:
        geom = wkt.loads(r[3])
        all_polys.append({
            'oid': r[0],
            'area_3857': r[1],
            'perim_3857': r[2],
            'geom': geom,
            'centroid': geom.centroid
        })

print(f"Loaded {len(all_polys)} polygons.", flush=True)

# 3. Define Primary River Network:
# Formally: Contiguous flowing mainstem and major braided channels (area >= 10 ha)
# that belong to the active fluvial corridor, EXCLUDING recognized artificial canals.
# Canals to exclude from river network reference: Haridwar UGC (85, 87), Narora LGC (292), etc.
canal_oids = {85, 87, 292, 317, 339, 2054}

# For wide braidplains (Patna, Mokama, Bhagalpur), major channels can be up to 5 km from centerline.
# Contiguous components touching or within 2.5 km of centerline, >= 10 ha, excluding canal_oids.
river_polys = [p for p in all_polys if p['oid'] not in canal_oids and p['area_3857'] >= 100_000.0 and centerline_geom.distance(p['geom']) <= 4000.0]
print(f"Primary River Network components: {len(river_polys)}", flush=True)

def extract_voronoi_centerline_and_ends(poly_utm, sample_step=25.0):
    """Extracts true Voronoi centerline path and its two extreme endpoints."""
    if isinstance(poly_utm, MultiPolygon):
        poly_utm = max(poly_utm.geoms, key=lambda g: g.area)
        
    ext = poly_utm.exterior
    num_pts = max(50, int(ext.length / sample_step))
    boundary_pts = [ext.interpolate(float(i) / num_pts, normalized=True) for i in range(num_pts)]
    
    mp = MultiPoint(boundary_pts)
    v_regions = voronoi_diagram(mp, envelope=poly_utm.envelope)
    
    internal_edges = []
    for geom in v_regions.geoms:
        coords = list(geom.exterior.coords)
        for i in range(len(coords) - 1):
            p1 = Point(coords[i])
            p2 = Point(coords[i+1])
            seg = LineString([p1, p2])
            mid = seg.interpolate(0.5, normalized=True)
            if poly_utm.contains(mid) and ext.distance(mid) >= 2.0:
                internal_edges.append(seg)
                
    if not internal_edges:
        # Fallback to extreme boundary points along longest diameter
        coords = list(ext.coords)
        best_d = 0.0
        best_pair = (Point(coords[0]), Point(coords[0]))
        for i in range(0, len(coords), max(1, len(coords)//30)):
            pA = Point(coords[i])
            for j in range(i+1, len(coords), max(1, len(coords)//30)):
                pB = Point(coords[j])
                d = pA.distance(pB)
                if d > best_d:
                    best_d = d
                    best_pair = (pA, pB)
        centerline = LineString([best_pair[0], best_pair[1]])
        return centerline, best_pair[0], best_pair[1], best_d, best_d, 1.0, 1.0, 0.0
        
    G = nx.Graph()
    for seg in internal_edges:
        p1 = (round(seg.coords[0][0], 1), round(seg.coords[0][1], 1))
        p2 = (round(seg.coords[1][0], 1), round(seg.coords[1][1], 1))
        d = Point(p1).distance(Point(p2))
        G.add_edge(p1, p2, weight=d)
        
    components = sorted(nx.connected_components(G), key=len, reverse=True)
    if not components:
        return None
    subG = G.subgraph(components[0])
    
    start_node = list(subG.nodes())[0]
    lengths = nx.single_source_dijkstra_path_length(subG, start_node, weight='weight')
    node_u = max(lengths, key=lengths.get)
    lengths_u, paths_u = nx.single_source_dijkstra(subG, node_u, weight='weight')
    node_v = max(lengths_u, key=lengths_u.get)
    path_nodes = paths_u[node_v]
    
    centerline = LineString([Point(n[0], n[1]) for n in path_nodes])
    v_end1 = Point(path_nodes[0])
    v_end2 = Point(path_nodes[-1])
    
    # Project Voronoi ends to the extreme tips of the polygon boundary
    # Tip 1: point on exterior closest to ray extending through v_end1 from v_node[1]
    ext_coords = [Point(c) for c in ext.coords]
    tip1 = min(ext_coords, key=lambda pt: pt.distance(v_end1))
    tip2 = min(ext_coords, key=lambda pt: pt.distance(v_end2))
    
    path_len = centerline.length
    chord = tip1.distance(tip2)
    sinuosity = path_len / max(1.0, chord)
    straightness = chord / max(1.0, path_len)
    
    # Width samples
    widths = []
    for frac in np.linspace(0.1, 0.9, 15):
        pt = centerline.interpolate(frac, normalized=True)
        widths.append(2.0 * ext.distance(pt))
    width_cv = float(np.std(widths) / max(1.0, np.mean(widths))) if widths else 0.0
    
    return centerline, tip1, tip2, path_len, chord, sinuosity, straightness, width_cv

# Recompute for target OIDs
target_oids = [1182, 1199, 1538, 2040, 2097, 2323]
poly_map = {p['oid']: p for p in all_polys}

previous_gaps = {
    1182: {'inlet': 282.8, 'outlet': 304.7},
    1199: {'inlet': 123.6, 'outlet': 227.8},
    1538: {'inlet': 731.2, 'outlet': 2814.0},
    2040: {'inlet': 126.2, 'outlet': 498.8},
    2097: {'inlet': 338.4, 'outlet': 490.7},
    2323: {'inlet': 2301.6, 'outlet': 2642.1}
}

print(f"\n==============================================================================================================")
print(f"KEY TARGET OIDS - TRUE VORONOI MIDLINE & GROUND CONNECTIVITY RECOMPUTATION")
print(f"==============================================================================================================")
print(f"OID  | UTM Zone | Area (ha) | Path (m) | Chord (m) | Sinuosity | Min Dist (m) | Inlet Gap (m) | Outlet Gap (m) | Prev Inlet/Outlet")
print(f"--------------------------------------------------------------------------------------------------------------")

results = []
for toid in target_oids:
    p_item = poly_map[toid]
    p_geom = p_item['geom']
    c = p_item['centroid']
    lon, lat = to_wgs84(c.x, c.y)
    trans = to_utm45 if lon >= 84.0 else to_utm44
    utm_zone = "UTM 45N" if lon >= 84.0 else "UTM 44N"
    
    p_utm = transform(trans, p_geom)
    area_ha = p_utm.area / 10000.0
    
    # Extract Voronoi centerline and true boundary tips
    res = extract_voronoi_centerline_and_ends(p_utm)
    centerline, tip1, tip2, path_len, chord, sinuosity, straightness, width_cv = res
    
    # Extract nearby primary river water (excluding target feature itself)
    buf = p_geom.buffer(20000.0)
    nearby_river = [rp['geom'] for rp in river_polys if rp['oid'] != toid and rp['geom'].intersects(buf)]
    if not nearby_river:
        # Fallback to any substantial water
        buf = p_geom.buffer(35000.0)
        nearby_river = [rp['geom'] for rp in river_polys if rp['oid'] != toid and rp['geom'].intersects(buf)]
        
    local_river_union = unary_union(nearby_river)
    local_river_utm = transform(trans, local_river_union)
    
    # 1. Minimum boundary distance
    p_close1, p_close2 = nearest_points(p_utm, local_river_utm)
    min_dist = p_close1.distance(p_close2)
    
    # 2. Inlet and Outlet gaps measured from tip1 and tip2 to river
    r_pt1, r_near1 = nearest_points(tip1, local_river_utm)
    gap1 = tip1.distance(r_near1)
    
    r_pt2, r_near2 = nearest_points(tip2, local_river_utm)
    gap2 = tip2.distance(r_near2)
    
    inlet_gap = min(gap1, gap2)
    outlet_gap = max(gap1, gap2)
    
    prev = previous_gaps.get(toid, {})
    prev_str = f"{prev.get('inlet', 0):.1f} / {prev.get('outlet', 0):.1f}"
    
    print(f"{toid:4d} | {utm_zone:8s} | {area_ha:9.2f} | {path_len:8.1f} | {chord:9.1f} | {sinuosity:9.3f} | {min_dist:12.1f} | {inlet_gap:13.1f} | {outlet_gap:14.1f} | {prev_str}")
    
    results.append({
        'oid': toid,
        'lon': round(lon, 4),
        'lat': round(lat, 4),
        'utm_zone': utm_zone,
        'area_ground_ha': round(area_ha, 2),
        'voronoi_path_m': round(path_len, 1),
        'chord_m': round(chord, 1),
        'sinuosity': round(sinuosity, 3),
        'straightness': round(straightness, 3),
        'width_cv': round(width_cv, 3),
        'min_boundary_dist_m': round(min_dist, 1),
        'inlet_gap_m': round(inlet_gap, 1),
        'outlet_gap_m': round(outlet_gap, 1),
        'tip1_coord': [round(tip1.x, 2), round(tip1.y, 2)],
        'tip2_coord': [round(tip2.x, 2), round(tip2.y, 2)],
        'near_river_pt1': [round(r_near1.x, 2), round(r_near1.y, 2)],
        'near_river_pt2': [round(r_near2.x, 2), round(r_near2.y, 2)],
        'prev_inlet_gap_m': prev.get('inlet'),
        'prev_outlet_gap_m': prev.get('outlet'),
        'diff_inlet_m': round(inlet_gap - prev.get('inlet', 0), 1),
        'diff_outlet_m': round(outlet_gap - prev.get('outlet', 0), 1)
    })

print(f"==============================================================================================================\n")

with open('outputs/tables/target_oids_recomputed_voronoi_gaps.json', 'w') as f:
    json.dump(results, f, indent=2)

print("Saved outputs/tables/target_oids_recomputed_voronoi_gaps.json", flush=True)
