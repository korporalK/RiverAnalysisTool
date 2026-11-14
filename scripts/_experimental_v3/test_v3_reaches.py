# -*- coding: utf-8 -*-
"""
test_v3_reaches.py

Tests hole-filled morphological closing and anabranch vs one-ended peg distinction across all 3 reaches.
"""

import arcpy, pyproj, math
import numpy as np
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union, split

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
wm = pyproj.CRS('EPSG:3857')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

with arcpy.da.SearchCursor(f'{gdb}/Ganga_2022_Centerline', ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'): cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

def get_transect(cl, s, utm_crs, half_w=15000.0):
    to_utm = pyproj.Transformer.from_crs(wm, utm_crs, always_xy=True).transform
    pt = cl.interpolate(s)
    pt_f = cl.interpolate(min(cl.length, s + 30.0))
    pt_b = cl.interpolate(max(0.0, s - 30.0))
    dx, dy = pt_f.x - pt_b.x, pt_f.y - pt_b.y
    v_len = math.hypot(dx, dy)
    ux, uy = dx / v_len, dy / v_len
    nx, ny = -uy, ux
    p_left_wm = Point(pt.x + nx * half_w, pt.y + ny * half_w)
    p_right_wm = Point(pt.x - nx * half_w, pt.y - ny * half_w)
    return LineString([transform(to_utm, p_left_wm), transform(to_utm, p_right_wm)])

def prune_one_ended_pegs(line, d_neck_max=800.0, min_len=1500.0, min_ratio=4.0):
    coords = list(line.coords)
    n = len(coords)
    cum_dist = [0.0]
    for k in range(n - 1):
        cum_dist.append(cum_dist[-1] + Point(coords[k]).distance(Point(coords[k+1])))
    candidates = []
    for i in range(n - 5):
        pi = Point(coords[i])
        for j in range(i + 5, n):
            pj = Point(coords[j])
            deuc = pi.distance(pj)
            dline = cum_dist[j] - cum_dist[i]
            if 0 < deuc <= d_neck_max and dline >= min_len and (dline / deuc) >= min_ratio:
                candidates.append({'i': i, 'j': j, 'deuc': deuc, 'dline': dline, 'ratio': dline/deuc})
    if not candidates: return line, []
    candidates.sort(key=lambda c: c['dline'], reverse=True)
    used = set()
    chords = []
    for c in candidates:
        if any(idx in used for idx in range(c['i']+1, c['j'])): continue
        chords.append(c)
        for idx in range(c['i']+1, c['j']): used.add(idx)
    chords.sort(key=lambda c: c['i'])
    new_coords = []
    curr = 0
    chord_info = []
    for c in chords:
        i, j = c['i'], c['j']
        new_coords.extend(coords[curr:i+1])
        chord_info.append({'start': coords[i], 'end': coords[j], 'gap': round(c['deuc'], 1), 'len': round(c['dline'], 1)})
        curr = j
    new_coords.extend(coords[curr:])
    return LineString(new_coords), chord_info

for rname, s_start, s_end, utm_crs, prefix in [
    ('Reach B (Kachhla-Fatehgarh)', 430000.0, 480000.0, utm44, 'Test_ReachB'),
    ('Reach A (Zamania-Ghazipur)', 1205000.0, 1255000.0, utm44, 'Test_ReachA'),
    ('Patna (Raghopur Diara)', 1522000.0, 1572000.0, utm45, 'Test_Reach')
]:
    to_utm = pyproj.Transformer.from_crs(wm, utm_crs, always_xy=True).transform
    t_start = get_transect(cl_wm, s_start, utm_crs)
    t_end = get_transect(cl_wm, s_end, utm_crs)
    
    d1_geoms = []
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Water_Classified_v2', ['Domain', 'SHAPE@WKT']) as cur:
        for row in cur:
            if row[0] == 1:
                d1_geoms.append(transform(to_utm, wkt.loads(row[1])))
                
    d1_union = unary_union(d1_geoms)
    R = 1200.0
    b_pos = d1_union.buffer(R, resolution=16)
    if isinstance(b_pos, MultiPolygon):
        b_pos_filled = MultiPolygon([Polygon(g.exterior) for g in b_pos.geoms])
    else:
        b_pos_filled = Polygon(b_pos.exterior)
        
    belt_main = b_pos_filled.buffer(-R, resolution=16)
    if isinstance(belt_main, MultiPolygon):
        belt_main = max(belt_main.geoms, key=lambda g: g.area)
        
    ext_ring = LineString(belt_main.exterior.coords)
    cutter = unary_union([t_start, t_end])
    split_pieces = split(ext_ring, cutter)
    
    s_pts = ext_ring.intersection(t_start)
    e_pts = ext_ring.intersection(t_end)
    def extract_pts(geom):
        if geom.is_empty: return []
        if isinstance(geom, Point): return [geom]
        if hasattr(geom, 'geoms'): return [g for g in geom.geoms if isinstance(g, Point)]
        return []
    start_list = extract_pts(s_pts)
    end_list = extract_pts(e_pts)
    is_start = lambda pt: any(pt.distance(sp) < 2.0 for sp in start_list)
    is_end = lambda pt: any(pt.distance(ep) < 2.0 for ep in end_list)
    
    conn = []
    for g in split_pieces.geoms:
        p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
        if (is_start(p0) and is_end(p1)) or (is_start(p1) and is_end(p0)):
            conn.append(g)
            
    conn.sort(key=lambda g: t_start.project(Point(g.coords[0]) if is_start(Point(g.coords[0])) else Point(g.coords[-1])))
    lb_raw, rb_raw = conn[0], conn[-1]
    if not is_start(Point(lb_raw.coords[0])): lb_raw = LineString(list(lb_raw.coords)[::-1])
    if not is_start(Point(rb_raw.coords[0])): rb_raw = LineString(list(rb_raw.coords)[::-1])
    
    lb_smooth = lb_raw.simplify(30.0, preserve_topology=True)
    rb_smooth = rb_raw.simplify(30.0, preserve_topology=True)
    
    lb_pruned, lb_chords = prune_one_ended_pegs(lb_smooth)
    rb_pruned, rb_chords = prune_one_ended_pegs(rb_smooth)
    
    cl_pts = [transform(to_utm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
    cl_sub = LineString(cl_pts)
    stations = [cl_sub.project(Point(c)) for c in lb_pruned.coords]
    u_lb = sum(1 for i in range(len(stations)-1) if stations[i+1] - stations[i] < -100.0)
    
    stations_rb = [cl_sub.project(Point(c)) for c in rb_pruned.coords]
    u_rb = sum(1 for i in range(len(stations_rb)-1) if stations_rb[i+1] - stations_rb[i] < -100.0)
    
    # Intersections between LB and RB
    inter = lb_pruned.intersection(rb_pruned)
    num_cross = 0 if inter.is_empty else (1 if isinstance(inter, Point) else len(inter.geoms))
    
    print(f'{rname}:')
    print(f'  LB: Length = {lb_pruned.length/1000:.2f} km, U-turns = {u_lb}, Chords = {len(lb_chords)}')
    for ch in lb_chords:
        print(f'    LB Chord: gap = {ch["gap"]} m, excursion = {ch["len"]} m')
    print(f'  RB: Length = {rb_pruned.length/1000:.2f} km, U-turns = {u_rb}, Chords = {len(rb_chords)}')
    print(f'  Crossings: {num_cross}')
