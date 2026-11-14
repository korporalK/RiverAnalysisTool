# -*- coding: utf-8 -*-
"""
check_departures_from_legacy.py

Checks departures of v3 banklines from legacy banklines across all 3 reaches:
Thresholds:
- min_dist_m: 300.0 m
- min_len_m: 2000.0 m (2.0 km)
"""

import arcpy, pyproj, math
import numpy as np
from shapely import wkt
from shapely.geometry import Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import transform

gdb = 'c:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
wm = pyproj.CRS('EPSG:3857')
utm44 = pyproj.CRS('EPSG:32644')
utm45 = pyproj.CRS('EPSG:32645')

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

def find_departures(new_line, old_line, cl_line, to_wgs, dist_thresh=300.0, len_thresh=2000.0):
    # Sample new_line every 50 m
    total_len = new_line.length
    step = 50.0
    s_vals = np.arange(0.0, total_len, step)
    if s_vals[-1] != total_len:
        s_vals = np.append(s_vals, total_len)
        
    pts = [new_line.interpolate(s) for s in s_vals]
    dists = [p.distance(old_line) for p in pts]
    
    # Identify contiguous runs where dists >= dist_thresh
    departures = []
    in_run = False
    run_start_idx = 0
    
    for idx, d in enumerate(dists):
        if d >= dist_thresh:
            if not in_run:
                in_run = True
                run_start_idx = idx
        else:
            if in_run:
                in_run = False
                run_len = s_vals[idx-1] - s_vals[run_start_idx]
                if run_len >= len_thresh:
                    departures.append((run_start_idx, idx-1, run_len))
    if in_run:
        run_len = s_vals[-1] - s_vals[run_start_idx]
        if run_len >= len_thresh:
            departures.append((run_start_idx, len(dists)-1, run_len))
            
    results = []
    for start_i, end_i, r_len in departures:
        sub_dists = dists[start_i:end_i+1]
        max_d = max(sub_dists)
        mean_d = np.mean(sub_dists)
        max_idx = start_i + int(np.argmax(sub_dists))
        
        p_start = pts[start_i]
        p_peak = pts[max_idx]
        p_end = pts[end_i]
        
        s_cl_start = cl_line.project(p_start)
        s_cl_end = cl_line.project(p_end)
        
        lon_s, lat_s = to_wgs(p_start.x, p_start.y)
        lon_pk, lat_pk = to_wgs(p_peak.x, p_peak.y)
        lon_e, lat_e = to_wgs(p_end.x, p_end.y)
        
        results.append({
            'run_len_km': round(r_len / 1000.0, 2),
            'max_dist_m': round(max_d, 1),
            'mean_dist_m': round(mean_d, 1),
            'cl_station_start_km': round(min(s_cl_start, s_cl_end) / 1000.0, 2),
            'cl_station_end_km': round(max(s_cl_start, s_cl_end) / 1000.0, 2),
            'peak_coord': (round(lon_pk, 4), round(lat_pk, 4)),
            'start_coord': (round(lon_s, 4), round(lat_s, 4)),
            'end_coord': (round(lon_e, 4), round(lat_e, 4))
        })
    return results

print('Departure check helper loaded.')

with arcpy.da.SearchCursor(f'{gdb}/Ganga_2022_Centerline', ['SHAPE@WKT']) as cur:
    cl_wm = wkt.loads(next(cur)[0])
if hasattr(cl_wm, 'geoms'): cl_wm = LineString([c for g in cl_wm.geoms for c in g.coords])

import sys, os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.test_v3_reaches import get_transect, prune_one_ended_pegs
from shapely.ops import split, unary_union

reaches_info = [
    ('Reach B', 430000.0, 480000.0, utm44, 'Test_ReachB', 44),
    ('Reach A', 1205000.0, 1255000.0, utm44, 'Test_ReachA', 44),
    ('Patna', 1522000.0, 1572000.0, utm45, 'Test_Reach', 45)
]

for rname, s_start, s_end, utm_crs, prefix, zone in reaches_info:
    to_utm = pyproj.Transformer.from_crs(wm, utm_crs, always_xy=True).transform
    to_wgs = pyproj.Transformer.from_crs(utm_crs, pyproj.CRS('EPSG:4326'), always_xy=True).transform
    t_start = get_transect(cl_wm, s_start, utm_crs)
    t_end = get_transect(cl_wm, s_end, utm_crs)
    
    # Generate v3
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
    
    lb_v3 = lb_raw.simplify(30.0, preserve_topology=True)
    rb_v3 = rb_raw.simplify(30.0, preserve_topology=True)
    
    lb_v3, lb_chords = prune_one_ended_pegs(lb_v3)
    rb_v3, rb_chords = prune_one_ended_pegs(rb_smooth if 'rb_smooth' in locals() else rb_v3)
    
    # Load legacy banklines
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_Old_L', ['SHAPE@WKT']) as cur:
        old_lb = transform(to_utm, wkt.loads(next(cur)[0]))
    with arcpy.da.SearchCursor(f'{gdb}/{prefix}_Banklines_Old_R', ['SHAPE@WKT']) as cur:
        old_rb = transform(to_utm, wkt.loads(next(cur)[0]))
        
    cl_pts = [transform(to_utm, cl_wm.interpolate(s)) for s in np.linspace(s_start, s_end, 300)]
    cl_sub = LineString(cl_pts)
    
    dep_lb = find_departures(lb_v3, old_lb, cl_sub, to_wgs, dist_thresh=300.0, len_thresh=2000.0)
    dep_rb = find_departures(rb_v3, old_rb, cl_sub, to_wgs, dist_thresh=300.0, len_thresh=2000.0)
    
    print(f"\n{'='*70}\nDEPARTURES (>300m for >2km) IN {rname}:\n{'='*70}")
    print(f"Left Bank departures: {len(dep_lb)}")
    for i, d in enumerate(dep_lb):
        print(f"  LB-{i+1}: Length={d['run_len_km']} km, MaxDist={d['max_dist_m']} m, MeanDist={d['mean_dist_m']} m, Station={d['cl_station_start_km']}-{d['cl_station_end_km']} km, Peak at {d['peak_coord']}")
    print(f"Right Bank departures: {len(dep_rb)}")
    for i, d in enumerate(dep_rb):
        print(f"  RB-{i+1}: Length={d['run_len_km']} km, MaxDist={d['max_dist_m']} m, MeanDist={d['mean_dist_m']} m, Station={d['cl_station_start_km']}-{d['cl_station_end_km']} km, Peak at {d['peak_coord']}")
