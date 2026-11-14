# -*- coding: utf-8 -*-
"""
test_proper_centerline.py

Extracts true channel centerline using Voronoi graph longest path.
Computes true path length, tip-to-tip chord, sinuosity, straightness, and width CV.
"""

import arcpy, pyproj, math
import numpy as np
import networkx as nx
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString, Polygon, MultiPolygon, MultiPoint
from shapely.ops import voronoi_diagram, transform

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

wm = pyproj.CRS('EPSG:3857')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')
to_wgs84 = pyproj.Transformer.from_crs(wm, 'EPSG:4326', always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(wm, utm44, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(wm, utm45, always_xy=True).transform

def extract_channel_centerline(poly_utm, sample_step=30.0):
    if isinstance(poly_utm, MultiPolygon):
        poly_utm = max(poly_utm.geoms, key=lambda g: g.area)
        
    ext = poly_utm.exterior
    # Densify exterior points
    num_pts = max(40, int(ext.length / sample_step))
    boundary_pts = [ext.interpolate(float(i) / num_pts, normalized=True) for i in range(num_pts)]
    
    mp = MultiPoint(boundary_pts)
    v_regions = voronoi_diagram(mp, envelope=poly_utm.envelope)
    
    # Internal Voronoi edges: both midpoint and endpoints should be inside or close to inside
    internal_edges = []
    for geom in v_regions.geoms:
        coords = list(geom.exterior.coords)
        for i in range(len(coords) - 1):
            p1 = Point(coords[i])
            p2 = Point(coords[i+1])
            seg = LineString([p1, p2])
            mid = seg.interpolate(0.5, normalized=True)
            # Must be inside poly and at least 3m from boundary
            if poly_utm.contains(mid) and ext.distance(mid) >= 3.0:
                internal_edges.append(seg)
                
    if not internal_edges:
        # Fallback to MRR
        mrr = poly_utm.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)
        edges = [LineString([coords[i], coords[i+1]]) for i in range(4)]
        edges.sort(key=lambda e: e.length, reverse=True)
        # Endpoints are midpoints of the short edges
        end1 = edges[2].interpolate(0.5, normalized=True)
        end2 = edges[3].interpolate(0.5, normalized=True)
        axis_line = LineString([end1, end2])
        chord = axis_line.length
        return axis_line, chord, chord, 1.0, 1.0, 0.0, poly_utm.area / max(1.0, chord)
        
    # Build graph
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
    
    # Longest path via 2-sweep Dijkstra
    start_node = list(subG.nodes())[0]
    lengths = nx.single_source_dijkstra_path_length(subG, start_node, weight='weight')
    node_u = max(lengths, key=lengths.get)
    lengths_u, paths_u = nx.single_source_dijkstra(subG, node_u, weight='weight')
    node_v = max(lengths_u, key=lengths_u.get)
    path_nodes = paths_u[node_v]
    
    if len(path_nodes) < 2:
        return None
        
    centerline_line = LineString([Point(n[0], n[1]) for n in path_nodes])
    path_len = centerline_line.length
    
    # End-to-end chord
    end1 = Point(path_nodes[0])
    end2 = Point(path_nodes[-1])
    chord = end1.distance(end2)
    
    sinuosity = path_len / max(1.0, chord)
    straightness = chord / max(1.0, path_len)
    
    # Sample width along centerline
    widths = []
    for frac in np.linspace(0.05, 0.95, 20):
        pt = centerline_line.interpolate(frac, normalized=True)
        d_b = ext.distance(pt)
        widths.append(2.0 * d_b)
        
    mean_wid = float(np.mean(widths)) if widths else (poly_utm.area / max(1.0, path_len))
    std_wid = float(np.std(widths)) if widths else 0.0
    width_cv = (std_wid / mean_wid) if mean_wid > 0 else 0.0
    
    return centerline_line, path_len, chord, sinuosity, straightness, width_cv, mean_wid

test_oids = [1538, 292, 87, 1182, 2040, 2323, 1510]
print("Running centerline extraction on target features...")
print(f"{'OID':<6} | {'Identity':<22} | {'Centerline (m)':<15} | {'Chord (m)':<11} | {'Sinuosity':<10} | {'Straightness':<13} | {'Width (m)':<10} | {'Width CV':<9}")
print("-" * 115)

with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT']) as cur:
    for r in cur:
        oid = r[0]
        if oid in test_oids:
            p = wkt.loads(r[1])
            if isinstance(p, MultiPolygon):
                p = max(p.geoms, key=lambda g: g.area)
            lon, lat = to_wgs84(p.centroid.x, p.centroid.y)
            trans = to_utm45 if lon >= 84.0 else to_utm44
            p_utm = transform(trans, p)
            res = extract_channel_centerline(p_utm)
            if res:
                cline, plen, chord, sinu, strt, wcv, mwid = res
                ident = {
                    1538: "Zamania Oxbow",
                    292: "Narora Canal",
                    87: "Haridwar Canal",
                    1182: "Sirsa Loop",
                    2040: "Patna Anabranch",
                    2323: "Mokama Embayment",
                    1510: "Buxar Drain"
                }.get(oid, "Unknown")
                print(f"{oid:<6} | {ident:<22} | {plen:<15.1f} | {chord:<11.1f} | {sinu:<10.3f} | {strt:<13.3f} | {mwid:<10.1f} | {wcv:<9.3f}")
