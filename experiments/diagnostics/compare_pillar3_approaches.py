# -*- coding: utf-8 -*-
import sys, os, time, math
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, 'scripts')
import arcpy
from typing import Union, Optional, List
from shapely.geometry import shape, Point, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import unary_union, substring
from shapely.strtree import STRtree
import numpy as np

def bridge_transverse_cross_sections(
    channel_poly: Union[Polygon, MultiPolygon],
    guide_line: LineString,
    step_m: float = 50.0,
    search_half_width_m: float = 6000.0,
    lateral_clamp_m: float = 20.0
) -> Union[Polygon, MultiPolygon]:
    """
    Pillar 3 Transverse Ray Slicing:
    - Sample cross-sections perpendicular to guide line at step_m intervals.
    - Identify outermost left and right water hits of channel_poly.
    - Bridge strictly between the outermost wet pixels.
    - Clamp lateral expansion to at most lateral_clamp_m (20m).
    """
    if channel_poly is None or channel_poly.is_empty:
        return channel_poly

    total_len = guide_line.length
    poly_tree = STRtree([channel_poly] if isinstance(channel_poly, Polygon) else list(channel_poly.geoms))
    
    transect_bridges = []
    n_steps = int(total_len // step_m)
    
    for k in range(n_steps + 1):
        s = min(total_len, k * step_m)
        pt_center = guide_line.interpolate(s)
        
        # Guide tangent vector
        ds = 25.0
        p_up = guide_line.interpolate(max(0.0, s - ds))
        p_dn = guide_line.interpolate(min(total_len, s + ds))
        dx = p_dn.x - p_up.x
        dy = p_dn.y - p_up.y
        norm = math.hypot(dx, dy)
        if norm < 1e-6:
            continue
        
        # Unit normal vector (pointing left)
        nx = -dy / norm
        ny = dx / norm
        
        p_left = Point(pt_center.x + nx * search_half_width_m, pt_center.y + ny * search_half_width_m)
        p_right = Point(pt_center.x - nx * search_half_width_m, pt_center.y - ny * search_half_width_m)
        transect = LineString([p_right, p_left])
        
        hits = poly_tree.query(transect)
        if not len(hits):
            continue
            
        inter_pts = []
        for h in hits:
            g = poly_tree.geometries[int(h)]
            if g.intersects(transect):
                inter = g.intersection(transect)
                if not inter.is_empty:
                    if isinstance(inter, (LineString, Point)):
                        inter_pts.extend([Point(c) for c in inter.coords])
                    elif hasattr(inter, 'geoms'):
                        for sub_g in inter.geoms:
                            if isinstance(sub_g, (LineString, Point)):
                                inter_pts.extend([Point(c) for c in sub_g.coords])
                                
        if not inter_pts:
            continue
            
        dots = [(p.x - pt_center.x) * nx + (p.y - pt_center.y) * ny for p in inter_pts]
        min_dot = min(dots)  # outermost right
        max_dot = max(dots)  # outermost left
        
        d_left = max_dot + lateral_clamp_m
        d_right = min_dot - lateral_clamp_m
        
        bridge_start = Point(pt_center.x + nx * d_right, pt_center.y + ny * d_right)
        bridge_end = Point(pt_center.x + nx * d_left, pt_center.y + ny * d_left)
        bridge_segment = LineString([bridge_start, bridge_end])
        
        transect_bridges.append(bridge_segment.buffer(step_m * 0.55, cap_style=2))
        
    if not transect_bridges:
        return channel_poly
        
    all_geoms = [channel_poly] + transect_bridges
    closed_poly = unary_union(all_geoms)
    return closed_poly

# Test on 2 sample reaches:
# Reach A: Haridwar (80km to 110km)
# Reach B: Mirzapur (1055km to 1085km)
gdb_inter = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
gdb_prod = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'

with arcpy.da.SearchCursor(f'{gdb_prod}/Ganga_Centerline_Simplified', ['SHAPE@']) as cur:
    g = shape(next(cur)[0].__geo_interface__)
    guide = LineString([c for p in g.geoms for c in p.coords]) if isinstance(g, MultiLineString) else g

with arcpy.da.SearchCursor(f'{gdb_inter}/Step4_Unified_Corridor_Envelope', ['SHAPE@']) as cur:
    s4_geom = shape(next(cur)[0].__geo_interface__)

with arcpy.da.SearchCursor(f'{gdb_inter}/Step5_Pruned_Channel_Envelope', ['SHAPE@']) as cur:
    s5_geom = shape(next(cur)[0].__geo_interface__)

for reach_name, s_start, s_end in [("Haridwar", 80_000.0, 110_000.0), ("Mirzapur", 1055_000.0, 1085_000.0)]:
    sub_g = substring(guide, s_start, s_end)
    box_r = sub_g.buffer(8000.0)
    
    s4_sub = s4_geom.intersection(box_r)
    s5_sub = s5_geom.intersection(box_r)
    
    t0 = time.time()
    transverse_res = bridge_transverse_cross_sections(s4_sub, sub_g, step_m=50.0, lateral_clamp_m=20.0)
    t_elapsed = time.time() - t0
    
    print(f"\n=== Reach: {reach_name} ({s_start/1000:.0f} - {s_end/1000:.0f} km) ===")
    print(f"Step 4 Base Area:              {s4_sub.area/1e6:.4f} km2")
    print(f"Step 5 (Current Buffer-based):  {s5_sub.area/1e6:.4f} km2 (diff from S4: +{(s5_sub.area - s4_sub.area)/1e6:.4f} km2)")
    print(f"Pillar 3 Transverse Bridging:  {transverse_res.area/1e6:.4f} km2 (diff from S4: +{(transverse_res.area - s4_sub.area)/1e6:.4f} km2)")
    print(f"Transverse Bridging Time:      {t_elapsed:.2f}s")
