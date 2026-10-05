# -*- coding: utf-8 -*-
# ---------------------------------------------------------------------------
# River_Migration.pyt
#
# Standard ArcGIS Pro Python Toolbox for River Migration and Bankline Analysis
# Includes:
#   1. River Bank Change Analysis (Auto-morphometry, multi-temporal envelope,
#      adaptive orthogonal transects, 7 clean parameters)
#   2. Custom Period Change Calculator (Dynamic dropdowns for dates)
#   3. Channel Dynamics Calculator (Process classification)
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 3.5 (Official Standard Python Toolbox with Rich Tooltips)
# ---------------------------------------------------------------------------

import arcpy
import os
import datetime
import math
from collections import defaultdict
import numpy as np

arcpy.env.overwriteOutput = True

try:
    import geopandas as gpd
    from joblib import Parallel, delayed
    import shapely
    from shapely.geometry import LineString, Point, shape
    from shapely.ops import unary_union, substring
    from scipy.stats import linregress
    GEOPANDAS_AVAILABLE = True
    GEOPANDAS_AVAILABLE_MAIN = True
except ImportError:
    GEOPANDAS_AVAILABLE = False
    GEOPANDAS_AVAILABLE_MAIN = False

# =============================================================================
# RIVER ANALYSIS CORE ENGINE & ALGORITHMIC HELPERS
# =============================================================================

def parallel_offset(gdf, distance, n_jobs=-1, quad_segs=8, join_style="round", mitre_limit=2.0, threshold=100):
    if len(gdf) < threshold:
        offsets = gdf.geometry.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
    else:
        def _offset(geom):
            return geom.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
        offsets = Parallel(n_jobs=n_jobs, prefer="processes")(
            delayed(_offset)(geom) for geom in gdf.geometry
        )
    if distance < 0:
        if hasattr(offsets, "apply"):
            offsets = offsets.apply(lambda g: shapely.reverse(g) if g and not g.is_empty else g)
        else:
            offsets = [shapely.reverse(g) if g and not g.is_empty else g for g in offsets]
    return gpd.GeoDataFrame(gdf.drop(columns="geometry"), geometry=offsets, crs=gdf.crs)

def parse_date_field(date_val):
    if isinstance(date_val, (datetime.datetime, datetime.date)): return date_val
    formats_to_try = ['%d/%m/%Y', '%Y/%m/%d', '%m/%d/%Y', '%Y-%m-%d', '%Y']
    for fmt in formats_to_try:
        try: return datetime.datetime.strptime(str(date_val).split(' ')[0], fmt)
        except (ValueError, TypeError): continue
    arcpy.AddWarning(f"Could not parse date '{date_val}'. Skipping."); return None

def get_most_recent_bank(bank_fc, date_field):
    arcpy.AddMessage(f"Identifying most recent bankline from '{os.path.basename(str(bank_fc))}'...")
    latest_date, latest_oids = None, []
    desc = arcpy.Describe(bank_fc)
    oid_field_name = desc.OIDFieldName
    
    with arcpy.da.SearchCursor(bank_fc, ['OID@', date_field]) as cursor:
        for oid, date_val in cursor:
            current_date = parse_date_field(date_val)
            if not current_date: continue
            
            if latest_date is None or current_date > latest_date:
                latest_date = current_date
                latest_oids = [oid]
            elif current_date == latest_date:
                latest_oids.append(oid)

    if not latest_oids: raise ValueError("Could not find any valid dates in the specified date field.")
    arcpy.AddMessage(f"Most recent date found: {latest_date.strftime('%Y-%m-%d')}. Found {len(latest_oids)} segments.")
    
    where_clause = f"{arcpy.AddFieldDelimiters(bank_fc, oid_field_name)} IN ({','.join(map(str, latest_oids))})"
    bank_layer = "most_recent_bank_layer"
    arcpy.management.MakeFeatureLayer(bank_fc, bank_layer, where_clause)
    in_memory_feature = "in_memory/most_recent_bank_fc"
    if arcpy.Exists(in_memory_feature): arcpy.management.Delete(in_memory_feature)
    arcpy.management.CopyFeatures(bank_layer, in_memory_feature)
    arcpy.management.Delete(bank_layer)
    return in_memory_feature

def parse_linear_unit(param_text, default_val=100.0):
    if param_text is None or str(param_text).strip() == "": return default_val
    if isinstance(param_text, (int, float)): return float(param_text)
    if isinstance(param_text, str):
        try: return float(param_text.split()[0])
        except (ValueError, IndexError): return default_val
    return default_val

def auto_detect_optimal_morphometry(left_fc, right_fc, date_field, sr):
    arcpy.AddMessage("\n--- Multi-Temporal Morphometric Optimization Engine ---")
    try:
        geoms_r = []
        if right_fc:
            most_rec_r = get_most_recent_bank(right_fc, date_field)
            geoms_r = [row[0] for row in arcpy.da.SearchCursor(most_rec_r, ["SHAPE@"])]
            
        geoms_l = []
        if left_fc:
            try:
                most_rec_l = get_most_recent_bank(left_fc, date_field)
                geoms_l = [row[0] for row in arcpy.da.SearchCursor(most_rec_l, ["SHAPE@"])]
            except Exception:
                geoms_l = [row[0] for row in arcpy.da.SearchCursor(left_fc, ["SHAPE@"])]

        def make_poly(geoms):
            parts = arcpy.Array()
            for g in geoms:
                if g:
                    for p in g: parts.add(p)
            return arcpy.Polyline(parts, sr) if parts.count > 0 else None

        poly_r = make_poly(geoms_r)
        poly_l = make_poly(geoms_l)
        
        primary_poly = poly_r if poly_r else poly_l
        if not primary_poly or primary_poly.length == 0:
            return {'offset': 1500.0, 'b_smooth': 4000.0, 'length': 4500.0, 't_smooth': 5000.0}

        reach_length = primary_poly.length
        
        all_lb_geoms = [r[0] for r in arcpy.da.SearchCursor(left_fc, ['SHAPE@'])] if left_fc else []
        all_rb_geoms = [r[0] for r in arcpy.da.SearchCursor(right_fc, ['SHAPE@'])] if right_fc else []

        widths = []
        step = max(200.0, reach_length / 200.0)
        for d in range(0, int(reach_length), int(step)):
            pt = primary_poly.positionAlongLine(d).firstPoint
            for lb_g in all_lb_geoms:
                dist_w = lb_g.distanceTo(pt)
                if 20.0 < dist_w < 15000.0:
                    widths.append(dist_w)

        if widths:
            import numpy as np
            w_mean = float(np.mean(widths))
            w_median = float(np.median(widths))
            w_p95 = float(np.percentile(widths, 95))
            w_max = float(np.max(widths))
        else:
            w_mean, w_median, w_p95, w_max = 800.0, 700.0, 2200.0, 3200.0

        opt_offset = round(max(w_mean * 1.35, 1500.0), -2)
        opt_b_smooth = round(max(w_mean * 4.0, 4000.0), -2)
        opt_length = round(opt_offset + w_p95 * 1.45 + 500.0, -2)
        opt_t_smooth = round(max(w_mean * 15.0, 15000.0), -2)

        arcpy.AddMessage(f"  - River Reach Length: {reach_length/1000.0:.2f} km")
        arcpy.AddMessage(f"  - Historical Migration Corridor Width: Mean = {w_mean:.1f} m, 95th Percentile = {w_p95:.1f} m, Max = {w_max:.1f} m")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Baseline Offset Distance:     {opt_offset:.0f} Meters")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Baseline Smoothing Tolerance: {opt_b_smooth:.0f} Meters")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Transect Length:              {opt_length:.0f} Meters")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Transect Smoothing Distance:  {opt_t_smooth:.0f} Meters\n")

        return {
            'offset': float(opt_offset),
            'b_smooth': float(opt_b_smooth),
            'length': float(opt_length),
            't_smooth': float(opt_t_smooth)
        }
    except Exception as e:
        arcpy.AddWarning(f"Automatic morphometry detection fallback: {e}")
        return {'offset': 1500.0, 'b_smooth': 4000.0, 'length': 4500.0, 't_smooth': 5000.0}

def shapely_to_arcpy(geom, spatial_ref):
    if geom is None or geom.is_empty: return None
    geom_type = geom.geom_type
    if geom_type == 'LineString':
        return arcpy.Polyline(arcpy.Array([arcpy.Point(*c) for c in geom.coords]), spatial_ref)
    if geom_type == 'MultiLineString':
        parts = arcpy.Array()
        for part in geom.geoms:
            parts.add(arcpy.Array([arcpy.Point(*c) for c in part.coords]))
        return arcpy.Polyline(parts, spatial_ref)
    return None

def get_start_end_points(geom):
    if geom.geom_type == 'LineString':
        return Point(geom.coords[0]), Point(geom.coords[-1])
    elif geom.geom_type == 'MultiLineString':
        return Point(geom.geoms[0].coords[0]), Point(geom.geoms[-1].coords[-1])
    raise ValueError(f"Unsupported geometry type: {geom.geom_type}")

def generate_arcpy_native_offset(bank_geom, offset, smoothing, sr):
    temp_smooth = "in_memory/native_smooth_bank"
    if arcpy.Exists(temp_smooth): arcpy.management.Delete(temp_smooth)
    arcpy.cartography.SmoothLine(bank_geom, temp_smooth, "PAEK", smoothing)
    smooth_geom = [row[0] for row in arcpy.da.SearchCursor(temp_smooth, ["SHAPE@"])][0]
    
    step = 50.0
    total_len = smooth_geom.length
    pts = []
    for d in range(0, int(total_len), int(step)):
        p_curr = smooth_geom.positionAlongLine(d).firstPoint
        p1 = smooth_geom.positionAlongLine(max(0, d - 1.0)).firstPoint
        p2 = smooth_geom.positionAlongLine(min(total_len, d + 1.0)).firstPoint
        dx = p2.X - p1.X
        dy = p2.Y - p1.Y
        seg_len = math.sqrt(dx**2 + dy**2)
        if seg_len == 0: continue
        nx = (dy / seg_len) * offset
        ny = (-dx / seg_len) * offset
        pts.append(arcpy.Point(p_curr.X + nx, p_curr.Y + ny))
        
    return arcpy.Polyline(arcpy.Array(pts), sr)

def generate_geopandas_baseline(all_banks_fc, ref_bank_fc, offset=None, smoothing=None, sr=None, left_fc=None):
    arcpy.AddMessage("Step 1/6: Generating automatic baseline on the absolute right of river...")
    try:
        # Support both 4-argument and 5-argument calls for backward compatibility
        if sr is None and isinstance(ref_bank_fc, (int, float)):
            actual_all_banks = all_banks_fc
            actual_ref_bank = all_banks_fc
            actual_offset = float(ref_bank_fc)
            actual_smoothing = float(offset if offset is not None else 1000.0)
            actual_sr = smoothing
            actual_left_fc = None
        else:
            actual_all_banks = all_banks_fc
            actual_ref_bank = ref_bank_fc if ref_bank_fc else all_banks_fc
            actual_offset = float(offset)
            actual_smoothing = float(smoothing if smoothing is not None else 1000.0)
            actual_sr = sr
            actual_left_fc = left_fc

        if GEOPANDAS_AVAILABLE_MAIN:
            arcpy.AddMessage("  - Constructing multi-temporal migration envelope across all bends...")
            bank_geoms = []
            with arcpy.da.SearchCursor(actual_all_banks, ['SHAPE@']) as cur:
                for row in cur:
                    if row[0]:
                        bank_geoms.append(shape(row[0].__geo_interface__))
            
            ref_geoms = []
            with arcpy.da.SearchCursor(actual_ref_bank, ['SHAPE@']) as cur:
                for row in cur:
                    if row[0]:
                        ref_geoms.append(shape(row[0].__geo_interface__))
            
            if not bank_geoms:
                raise ValueError("No valid bankline features found for baseline generation.")
            
            def to_single_line(g):
                if g.geom_type == 'MultiLineString':
                    return max(g.geoms, key=lambda p: p.length)
                return g
            
            ref_line = to_single_line(ref_geoms[0] if len(ref_geoms) == 1 else unary_union(ref_geoms))
            start_pt, end_pt = get_start_end_points(ref_line)
            
            # Incorporate Left Bank orientation if available for true two-bank valley trend
            left_geoms = []
            ref_lb = None
            if actual_left_fc:
                try:
                    with arcpy.da.SearchCursor(actual_left_fc, ['SHAPE@']) as cur:
                        for row in cur:
                            if row[0]:
                                left_geoms.append(shape(row[0].__geo_interface__))
                    if left_geoms:
                        ref_lb = to_single_line(left_geoms[0] if len(left_geoms) == 1 else unary_union(left_geoms))
                        if Point(ref_lb.coords[-1]).distance(start_pt) < Point(ref_lb.coords[0]).distance(start_pt):
                            ref_lb = shapely.reverse(ref_lb)
                except Exception:
                    pass

            # Calculate entry and exit tangents from BOTH banks
            sample_dist = min(3000.0, ref_line.length * 0.1)
            rb_p0 = ref_line.coords[0]
            rb_p_ref = ref_line.interpolate(sample_dist)
            
            if ref_lb:
                lb_p0 = ref_lb.coords[0]
                lb_p_ref = ref_lb.interpolate(min(sample_dist, ref_lb.length * 0.1))
                v_entry = ((rb_p_ref.x - rb_p0[0] + lb_p_ref.x - lb_p0[0]) / 2.0,
                           (rb_p_ref.y - rb_p0[1] + lb_p_ref.y - lb_p0[1]) / 2.0)
            else:
                v_entry = (rb_p_ref.x - rb_p0[0], rb_p_ref.y - rb_p0[1])
            
            len_entry = math.hypot(v_entry[0], v_entry[1])
            if len_entry == 0: len_entry = 1.0
            t_entry = (v_entry[0] / len_entry, v_entry[1] / len_entry)
            n_entry = (t_entry[1], -t_entry[0]) # Normal pointing to right flank
            
            rb_pn = ref_line.coords[-1]
            rb_pn_ref = ref_line.interpolate(max(0, ref_line.length - sample_dist))
            if ref_lb:
                lb_pn = ref_lb.coords[-1]
                lb_pn_ref = ref_lb.interpolate(max(0, ref_lb.length - sample_dist))
                v_exit = ((rb_pn[0] - rb_pn_ref.x + lb_pn[0] - lb_pn_ref.x) / 2.0,
                          (rb_pn[1] - rb_pn_ref.y + lb_pn[1] - lb_pn_ref.y) / 2.0)
            else:
                v_exit = (rb_pn[0] - rb_pn_ref.x, rb_pn[1] - rb_pn_ref.y)
            
            len_exit = math.hypot(v_exit[0], v_exit[1])
            if len_exit == 0: len_exit = 1.0
            t_exit = (v_exit[0] / len_exit, v_exit[1] / len_exit)
            n_exit = (t_exit[1], -t_exit[0]) # Normal pointing to right flank
            
            # Outer flank points on the right before circular buffer end-caps begin
            p_start_flank = Point(rb_p0[0] + actual_offset * n_entry[0], rb_p0[1] + actual_offset * n_entry[1])
            p_end_flank = Point(rb_pn[0] + actual_offset * n_exit[0], rb_pn[1] + actual_offset * n_exit[1])
            
            # Buffer all banklines by the offset distance to guarantee 100% outer envelope coverage
            simplified = [to_single_line(g).simplify(25.0) for g in bank_geoms]
            buffers = [g.buffer(actual_offset) for g in simplified]
            corridor = unary_union(buffers)
            
            if corridor.geom_type == 'MultiPolygon':
                corridor = max(corridor.geoms, key=lambda p: p.area)
                
            boundary = LineString(corridor.exterior.coords)
            
            # Project the outer FLANK points onto the boundary to cleanly bypass circular end-caps
            d_start = boundary.project(p_start_flank)
            d_end = boundary.project(p_end_flank)
            
            if d_start < d_end:
                path_a = substring(boundary, d_start, d_end)
                p_b1 = substring(boundary, d_end, boundary.length)
                p_b2 = substring(boundary, 0, d_start)
                path_b = LineString(list(p_b1.coords) + list(p_b2.coords))
            else:
                path_a = substring(boundary, d_end, d_start)
                p_b1 = substring(boundary, d_start, boundary.length)
                p_b2 = substring(boundary, 0, d_end)
                path_b = LineString(list(p_b1.coords) + list(p_b2.coords))
                
            mid_dist = ref_line.length * 0.5
            p_mid = ref_line.interpolate(mid_dist)
            p_before = ref_line.interpolate(max(0, mid_dist - 10))
            p_after = ref_line.interpolate(min(ref_line.length, mid_dist + 10))
            
            dx = p_after.x - p_before.x
            dy = p_after.y - p_before.y
            length = math.hypot(dx, dy)
            if length == 0: length = 1.0
            
            # Normal vector pointing to the absolute right side of the river
            nx = dy / length
            ny = -dx / length
            probe = Point(p_mid.x + actual_offset * nx, p_mid.y + actual_offset * ny)
            
            dist_a = path_a.distance(probe)
            dist_b = path_b.distance(probe)
            chosen = path_a if dist_a < dist_b else path_b
            
            if Point(chosen.coords[0]).distance(p_start_flank) > Point(chosen.coords[-1]).distance(p_start_flank):
                chosen = shapely.reverse(chosen)
                
            # Filter acute turns / hooks (angles > 100 degrees) to prevent U-turns
            filtered_pts = [chosen.coords[0]]
            for k in range(1, len(chosen.coords) - 1):
                p_prev = filtered_pts[-1]
                p_curr = chosen.coords[k]
                p_next = chosen.coords[k+1]
                
                v1 = (p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
                v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
                len1 = math.hypot(v1[0], v1[1])
                len2 = math.hypot(v2[0], v2[1])
                
                if len1 > 0 and len2 > 0:
                    dot = (v1[0]*v2[0] + v1[1]*v2[1]) / (len1 * len2)
                    if dot < -0.2:
                        continue # Filter out hairpin notch artifact
                filtered_pts.append(p_curr)
            filtered_pts.append(chosen.coords[-1])
            
            # Linear tangent extensions (zero circular caps; strictly parallel transect entry/exit)
            ext_len = min(actual_offset * 0.5, 500.0)
            c0 = filtered_pts[0]
            cn = filtered_pts[-1]
            p_ext_start = (c0[0] - ext_len * t_entry[0], c0[1] - ext_len * t_entry[1])
            p_ext_end = (cn[0] + ext_len * t_exit[0], cn[1] + ext_len * t_exit[1])
            
            final_pts = [p_ext_start] + filtered_pts + [p_ext_end]
            poly = arcpy.Polyline(arcpy.Array([arcpy.Point(pt[0], pt[1]) for pt in final_pts]), actual_sr)
            
            raw_bl_fc = "in_memory/corridor_raw_bl"
            if arcpy.Exists(raw_bl_fc): arcpy.management.Delete(raw_bl_fc)
            arcpy.management.CreateFeatureclass("in_memory", "corridor_raw_bl", "POLYLINE", spatial_reference=actual_sr)
            with arcpy.da.InsertCursor(raw_bl_fc, ['SHAPE@']) as cur:
                cur.insertRow([poly])
                
            if actual_smoothing > 0:
                smooth_bl_fc = "in_memory/corridor_smooth_bl"
                if arcpy.Exists(smooth_bl_fc): arcpy.management.Delete(smooth_bl_fc)
                arcpy.cartography.SmoothLine(raw_bl_fc, smooth_bl_fc, "PAEK", f"{actual_smoothing} Meters")
                baseline_fc = smooth_bl_fc
            else:
                baseline_fc = raw_bl_fc

            total_baseline_len = sum([r[0].length for r in arcpy.da.SearchCursor(baseline_fc, ['SHAPE@'])])
            arcpy.AddMessage(f"  - Total length of generated baseline: {total_baseline_len:.2f} meters")
            
            # Automated verification: confirm baseline does not intersect any bankline
            try:
                int_check = "in_memory/baseline_bank_int_check"
                if arcpy.Exists(int_check): arcpy.management.Delete(int_check)
                arcpy.analysis.Intersect([baseline_fc, actual_all_banks], int_check)
                int_count = int(arcpy.management.GetCount(int_check)[0])
                if int_count == 0:
                    arcpy.AddMessage("  - Baseline safety check: PASSED (0 intersections with banklines).")
                else:
                    arcpy.AddWarning(f"  - Baseline safety check: Detected {int_count} intersections with banklines.")
            except Exception:
                pass
                
            return baseline_fc

        arcpy.AddMessage("  - Generating baseline via native ArcPy geometric normal engine...")
        smoothed_bank_arcpy = "in_memory/smoothed_bank_for_gpd"
        if arcpy.Exists(smoothed_bank_arcpy): arcpy.management.Delete(smoothed_bank_arcpy)
        arcpy.cartography.SmoothLine(actual_all_banks, smoothed_bank_arcpy, "PAEK", actual_smoothing)
        bank_geom = [row[0] for row in arcpy.da.SearchCursor(smoothed_bank_arcpy, ['SHAPE@'])][0]
        offset_poly = generate_arcpy_native_offset(bank_geom, actual_offset, actual_smoothing, actual_sr)
        
        baseline_fc = arcpy.management.CreateFeatureclass("in_memory", "baseline", "POLYLINE", spatial_reference=actual_sr)[0]
        with arcpy.da.InsertCursor(baseline_fc, ['SHAPE@']) as cursor:
            cursor.insertRow([offset_poly])
        arcpy.AddMessage(f"  - Total length of generated baseline: {offset_poly.length:.2f} meters")
        return baseline_fc
    except Exception as e:
        arcpy.AddError(f"Error generating baseline: {e}"); raise

def create_parallel_transects(baseline_fc, left_fc, spacing, default_length, smoothing_dist, sr):
    arcpy.AddMessage("Step 2/6: Generating adaptive full-spanning orthogonal transects...")
    try:
        import uuid
        uid = str(uuid.uuid4())[:8]
        temp_transects = os.path.join(arcpy.env.scratchFolder, f"transects_{uid}.shp")
        
        macro_smooth_dist = max(float(smoothing_dist), 15000.0)
        orientation_baseline_fc = "in_memory/orientation_baseline"
        if arcpy.Exists(orientation_baseline_fc): arcpy.management.Delete(orientation_baseline_fc)
        arcpy.cartography.SmoothLine(baseline_fc, orientation_baseline_fc, "PAEK", f"{macro_smooth_dist} Meters")
        
        orientation_geoms = [row[0] for row in arcpy.da.SearchCursor(orientation_baseline_fc, ["SHAPE@"])]
        if not orientation_geoms:
            raise ValueError("Smoothed orientation baseline is empty. Try reducing Transect Smoothing Distance.")
        
        parts = arcpy.Array()
        for g in orientation_geoms:
            if g:
                for part in g: parts.add(part)
        combined_orientation_geom = arcpy.Polyline(parts, sr)
        
        all_lb_geoms = [r[0] for r in arcpy.da.SearchCursor(left_fc, ['SHAPE@'])] if left_fc else []
        
        transect_id_counter = 1
        all_transect_geoms = []
        
        for i, row in enumerate(arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"])):
            baseline_geom = row[0]
            if not baseline_geom or baseline_geom.type != 'polyline' or baseline_geom.length == 0: continue
            
            segment_count = 0
            for dist in range(0, int(baseline_geom.length), int(spacing)):
                center_point = baseline_geom.positionAlongLine(dist)
                query_point = center_point.centroid
                
                _, near_dist, _, _ = combined_orientation_geom.queryPointAndDistance(query_point)
                span = min(500.0, macro_smooth_dist * 0.15) if macro_smooth_dist > 0 else 50.0
                p1 = combined_orientation_geom.positionAlongLine(max(0, near_dist - span)).centroid
                p2 = combined_orientation_geom.positionAlongLine(min(combined_orientation_geom.length, near_dist + span)).centroid
                
                tangent_rad = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
                perp_angle_rad = tangent_rad + (math.pi / 2.0)

                max_test_len = max(default_length * 1.5, 7500.0)
                test_tip = arcpy.Point(
                    center_point.centroid.X + max_test_len * math.cos(perp_angle_rad),
                    center_point.centroid.Y + max_test_len * math.sin(perp_angle_rad)
                )
                test_ray = arcpy.Polyline(arcpy.Array([center_point.centroid, test_tip]), sr)
                
                farthest_lb_dist = 0.0
                for lb_g in all_lb_geoms:
                    if not test_ray.disjoint(lb_g):
                        int_geom = test_ray.intersect(lb_g, 1)
                        if int_geom and int_geom.pointCount > 0:
                            for pt_idx in range(int_geom.pointCount):
                                d_hit = test_ray.measureOnLine(int_geom.getPart(pt_idx))
                                if d_hit > farthest_lb_dist:
                                    farthest_lb_dist = d_hit
                
                actual_length = (farthest_lb_dist + 100.0) if farthest_lb_dist > 0 else min(default_length, 3000.0)

                end_x = center_point.centroid.X + actual_length * math.cos(perp_angle_rad)
                end_y = center_point.centroid.Y + actual_length * math.sin(perp_angle_rad)
                
                transect_line = arcpy.Polyline(arcpy.Array([center_point.centroid, arcpy.Point(end_x, end_y)]), sr)
                all_transect_geoms.append(transect_line)
                
                if len(all_transect_geoms) % 100 == 0:
                    arcpy.AddMessage(f"    - [Heartbeat] Generated {len(all_transect_geoms)} transects...")
                
                transect_id_counter += 1
                segment_count += 1
            
            arcpy.AddMessage(f"    * Baseline segment {i+1}: Generated {segment_count} transects.")
                        
        arcpy.management.CopyFeatures(all_transect_geoms, temp_transects)
        
        arcpy.management.AddField(temp_transects, "TransectID", "LONG")
        with arcpy.da.UpdateCursor(temp_transects, ["TransectID"]) as up_cursor:
            for j, up_row in enumerate(up_cursor):
                up_cursor.updateRow([j + 1])
        
        count = int(arcpy.management.GetCount(temp_transects)[0])
        arcpy.AddMessage(f"Generated {count} adaptive full-spanning orthogonal transects.")
        return temp_transects
    except Exception as e:
        arcpy.AddError(f"Error generating transects: {e}"); raise

def pre_intersection_checks(transects_fc, left_fc, right_fc, date_field):
    arcpy.AddMessage("Step 3/6: Performing pre-intersection checks...")
    transects_sr = arcpy.Describe(transects_fc).spatialReference
    arcpy.AddMessage(f"  - Transects CRS: {transects_sr.name} (WKID: {transects_sr.factoryCode})")

    for fc, name in [(left_fc, "Left Bank"), (right_fc, "Right Bank")]:
        if fc:
            sr = arcpy.Describe(fc).spatialReference
            arcpy.AddMessage(f"  - {name} CRS: {sr.name} (WKID: {sr.factoryCode})")
            if transects_sr.factoryCode != sr.factoryCode:
                raise ValueError(f"Spatial reference mismatch: Transects and {name} do not have the same WKID.")
            if date_field not in [f.name for f in arcpy.ListFields(fc)]:
                raise ValueError(f"Date field '{date_field}' not found in {name}.")

    arcpy.AddMessage("  - Pre-flight checks passed.")

def calculate_intersections(transects, banks, date_field, sr):
    temp_files = []
    try:
        arcpy.env.overwriteOutput = True
        bank_name = arcpy.ValidateTableName(os.path.basename(str(banks)), arcpy.env.scratchGDB)
        scratch_gdb = arcpy.env.scratchGDB
        
        clean_transects_template_path = os.path.join(scratch_gdb, f"clean_transects_template_{bank_name}")
        clean_banks_template_path = os.path.join(scratch_gdb, f"clean_banks_template_{bank_name}")
        pure_2d_transects = os.path.join(scratch_gdb, f"pure_2d_transects_{bank_name}")
        pure_2d_banks = os.path.join(scratch_gdb, f"pure_2d_banks_{bank_name}")
        sanitized_banks = os.path.join(scratch_gdb, f"sanitized_banks_{bank_name}")
        intersections_temp_fc = os.path.join(scratch_gdb, f"intersections_{bank_name}")

        for fc_path in [clean_transects_template_path, clean_banks_template_path, pure_2d_transects, pure_2d_banks, sanitized_banks, intersections_temp_fc]:
            if arcpy.Exists(fc_path):
                try: arcpy.management.Delete(fc_path)
                except Exception: pass

        clean_transects_template = arcpy.management.CreateFeatureclass(scratch_gdb, f"clean_transects_template_{bank_name}", "POLYLINE", template=transects, spatial_reference=sr, has_m="DISABLED", has_z="DISABLED")[0]
        clean_banks_template = arcpy.management.CreateFeatureclass(scratch_gdb, f"clean_banks_template_{bank_name}", "POLYLINE", template=banks, spatial_reference=sr, has_m="DISABLED", has_z="DISABLED")[0]
        temp_files.extend([clean_transects_template, clean_banks_template])

        arcpy.management.CopyFeatures(clean_transects_template, pure_2d_transects)
        arcpy.management.CopyFeatures(clean_banks_template, pure_2d_banks)
        arcpy.management.Append(transects, pure_2d_transects, "NO_TEST")
        arcpy.management.Append(banks, pure_2d_banks, "NO_TEST")
        
        sanitized_transects = pure_2d_transects
        arcpy.management.MultipartToSinglepart(pure_2d_banks, sanitized_banks)
        temp_files.extend([pure_2d_transects, pure_2d_banks, sanitized_banks])
        
        intersections_temp_fc = os.path.join(scratch_gdb, f"intersections_{bank_name}")
        arcpy.analysis.Intersect([sanitized_transects, sanitized_banks], intersections_temp_fc, "ALL", "0.001 Meters", "POINT")
        
        count = int(arcpy.management.GetCount(intersections_temp_fc)[0])
        arcpy.AddMessage(f"Found {count} intersection points for the '{bank_name}' bank.")
        
        if count == 0: return None
        return intersections_temp_fc
    except Exception as e:
        arcpy.AddError(f"Intersection error for {os.path.basename(str(banks))}: {e}"); return None

def calculate_and_write_statistics(output_fc, left_intersects_fc, right_intersects_fc, date_field, baseline_geom):
    try:
        if not left_intersects_fc and not right_intersects_fc:
            arcpy.AddWarning("Warning: No valid intersections were found. No statistics will be calculated.")
            return

        from scipy.stats import linregress
        arcpy.AddMessage("Step 5/6: Calculating and writing statistics...")

        all_intersects = defaultdict(lambda: defaultdict(dict))
        unique_years = set()
        min_year, max_year = None, None

        def aggregate_data(intersects_fc, side_char):
            nonlocal min_year, max_year
            all_fields = [f.name for f in arcpy.ListFields(intersects_fc)]
            t_id_field = next((f for f in all_fields if f.lower() == "transectid"), None)
            if not t_id_field:
                t_id_field = next((f for f in all_fields if "transectid" in f.lower()), None)
            
            d_field = next((f for f in all_fields if f.lower() == date_field.lower()), None)
            if not d_field:
                d_field = next((f for f in all_fields if date_field.lower() in f.lower()), None)
            
            if not t_id_field: 
                raise RuntimeError(f"Cannot find field 'TransectID' in {intersects_fc}")
            if not d_field: 
                raise RuntimeError(f"Cannot find field '{date_field}' in {intersects_fc}")

            u_field = next((f for f in all_fields if f.lower() in ["dsas_uncy", "uncertainty", "uncy"]), None)
            search_cols = [t_id_field, d_field, "SHAPE@"]
            if u_field:
                search_cols.append(u_field)

            with arcpy.da.SearchCursor(intersects_fc, search_cols) as cursor:
                for row in cursor:
                    tid, date_val, geom = row[0], row[1], row[2]
                    uncy_val = float(row[3]) if u_field and row[3] is not None else 10.0
                    py_date = parse_date_field(date_val)
                    if py_date:
                        year = py_date.year
                        unique_years.add(year)
                        if min_year is None or year < min_year: min_year = year
                        if max_year is None or year > max_year: max_year = year
                        all_intersects[tid][year][side_char] = {'point': geom, 'uncy': uncy_val}

        if left_intersects_fc: aggregate_data(left_intersects_fc, 'L')
        if right_intersects_fc: aggregate_data(right_intersects_fc, 'R')

        nbm_l_field = f"NBM_{min_year}_{max_year}_L_m" if min_year and max_year else "NBM_L_m"
        nbm_r_field = f"NBM_{min_year}_{max_year}_R_m" if min_year and max_year else "NBM_R_m"
        
        if left_intersects_fc:
            arcpy.management.AddField(output_fc, nbm_l_field, "DOUBLE")
            arcpy.management.AddField(output_fc, "EPR_L_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "LRR_L_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "LRR_L_R2", "DOUBLE")
            arcpy.management.AddField(output_fc, "WLR_L_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "WLR_L_R2", "DOUBLE")
            arcpy.management.AddField(output_fc, "WLR_L_SE", "DOUBLE")
        if right_intersects_fc:
            arcpy.management.AddField(output_fc, nbm_r_field, "DOUBLE")
            arcpy.management.AddField(output_fc, "EPR_R_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "LRR_R_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "LRR_R_R2", "DOUBLE")
            arcpy.management.AddField(output_fc, "WLR_R_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "WLR_R_R2", "DOUBLE")
            arcpy.management.AddField(output_fc, "WLR_R_SE", "DOUBLE")
        
        sorted_years = sorted(list(unique_years))
        for year in sorted_years:
            arcpy.management.AddField(output_fc, f"Width_{year}_m", "DOUBLE")

        update_fields = ["TransectID"] + [f.name for f in arcpy.ListFields(output_fc) if f.name.startswith(('NBM', 'EPR', 'LRR', 'WLR', 'Width'))]
        with arcpy.da.UpdateCursor(output_fc, update_fields) as cursor:
            for row in cursor:
                tid = row[0]
                transect_intersects = all_intersects.get(tid)
                if not transect_intersects: continue

                left_rate_data = [{'date': datetime.date(y, 1, 1), 'point': p['L']['point'], 'uncy': p['L']['uncy']} for y, p in transect_intersects.items() if 'L' in p]
                right_rate_data = [{'date': datetime.date(y, 1, 1), 'point': p['R']['point'], 'uncy': p['R']['uncy']} for y, p in transect_intersects.items() if 'R' in p]

                if left_rate_data: process_bank_rates(row, left_rate_data, 'L', update_fields, linregress, baseline_geom, nbm_l_field)
                if right_rate_data: process_bank_rates(row, right_rate_data, 'R', update_fields, linregress, baseline_geom, nbm_r_field)
                
                for year in sorted_years:
                    year_data = transect_intersects.get(year)
                    if year_data and 'L' in year_data and 'R' in year_data:
                        width = year_data['L']['point'].distanceTo(year_data['R']['point'])
                        row[update_fields.index(f"Width_{year}_m")] = width
                
                cursor.updateRow(row)

        arcpy.AddMessage("Step 6/6: Analysis complete (EPR, LRR, WLR, and Width timeseries calculated).")
    except ImportError: arcpy.AddError("'scipy' is required for LRR calculation."); raise
    except Exception as e: arcpy.AddError(f"Error calculating statistics: {e}"); raise

def process_bank_rates(row, intersections, bank_suffix, fields, linregress, baseline_geom, nbm_field_name):
    if len(intersections) < 2: return
    
    all_distances = [{'date': item['date'], 'distance': item['point'].distanceTo(baseline_geom), 'uncy': item.get('uncy', 10.0)} for item in intersections]
    all_distances.sort(key=lambda x: x['date'])
    
    oldest, newest = all_distances[0], all_distances[-1]
    
    nbm = newest['distance'] - oldest['distance']
    if bank_suffix == 'L': nbm = -nbm
    if nbm_field_name in fields:
        row[fields.index(nbm_field_name)] = nbm
    
    time_delta = (newest['date'] - oldest['date']).days / 365.25
    if time_delta > 0 and f"EPR_{bank_suffix}_m_yr" in fields:
        row[fields.index(f"EPR_{bank_suffix}_m_yr")] = nbm / time_delta
    
    dates = [d['date'].toordinal() for d in all_distances]
    distances = [d['distance'] for d in all_distances]
    uncies = [max(0.1, float(d.get('uncy', 10.0))) for d in all_distances]
    
    # 1. Ordinary Linear Regression Rate (LRR)
    try:
        slope, _, r_val, _, _ = linregress(dates, distances)
        lrr = slope * 365.25
        if bank_suffix == 'L': lrr = -lrr
        if f"LRR_{bank_suffix}_m_yr" in fields:
            row[fields.index(f"LRR_{bank_suffix}_m_yr")] = lrr
        if f"LRR_{bank_suffix}_R2" in fields:
            row[fields.index(f"LRR_{bank_suffix}_R2")] = r_val**2
    except Exception:
        pass

    # 2. Weighted Linear Regression Rate (WLR) based on DSAS inverse variance weights (w_i = 1 / uncy^2)
    try:
        weights = [1.0 / (u * u) for u in uncies]
        w_sum = sum(weights)
        x_w = sum(w * x for w, x in zip(weights, dates)) / w_sum
        y_w = sum(w * y for w, y in zip(weights, distances)) / w_sum
        
        ss_xx_w = sum(w * (x - x_w)**2 for w, x in zip(weights, dates))
        ss_xy_w = sum(w * (x - x_w) * (y - y_w) for w, x, y in zip(weights, dates, distances))
        
        if ss_xx_w > 1e-9:
            w_slope = ss_xy_w / ss_xx_w
            w_intercept = y_w - w_slope * x_w
            wlr = w_slope * 365.25
            if bank_suffix == 'L': wlr = -wlr
            
            ss_tot_w = sum(w * (y - y_w)**2 for w, y in zip(weights, distances))
            ss_res_w = sum(w * (y - (w_intercept + w_slope * x))**2 for w, x, y in zip(weights, dates, distances))
            wlr_r2 = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-9 else 1.0
            
            n_pts = len(dates)
            if n_pts > 2:
                s2 = ss_res_w / ((n_pts - 2) * (w_sum / n_pts))
                wlr_se = math.sqrt(max(0.0, s2 / ss_xx_w)) * 365.25
            else:
                dt_days = abs(dates[1] - dates[0])
                wlr_se = (math.hypot(uncies[0], uncies[1]) / max(1.0, dt_days)) * 365.25
            
            if f"WLR_{bank_suffix}_m_yr" in fields:
                row[fields.index(f"WLR_{bank_suffix}_m_yr")] = wlr
            if f"WLR_{bank_suffix}_R2" in fields:
                row[fields.index(f"WLR_{bank_suffix}_R2")] = wlr_r2
            if f"WLR_{bank_suffix}_SE" in fields:
                row[fields.index(f"WLR_{bank_suffix}_SE")] = wlr_se
    except Exception:
        pass

def main(left_fc=None, right_fc=None, date_field=None, spacing=None, output_baseline_fc=None, output_fc=None, output_intersections_fc=None):
    temp_data_to_clean = []
    try:
        def get_catalog_path(fc):
            if not fc: return None
            try: return arcpy.Describe(fc).catalogPath
            except: return fc

        if left_fc is None: left_fc = arcpy.GetParameterAsText(0)
        if right_fc is None: right_fc = arcpy.GetParameterAsText(1)
        if date_field is None: date_field = arcpy.GetParameterAsText(2)
        if spacing is None: spacing = arcpy.GetParameterAsText(3)
        if output_baseline_fc is None: output_baseline_fc = arcpy.GetParameterAsText(4)
        if output_fc is None: output_fc = arcpy.GetParameterAsText(5)
        if output_intersections_fc is None: output_intersections_fc = arcpy.GetParameterAsText(6)

        if left_fc:
            try: arcpy.management.SelectLayerByAttribute(left_fc, "CLEAR_SELECTION")
            except Exception: pass
        if right_fc:
            try: arcpy.management.SelectLayerByAttribute(right_fc, "CLEAR_SELECTION")
            except Exception: pass

        left_fc = get_catalog_path(left_fc)
        right_fc = get_catalog_path(right_fc)
        spacing = parse_linear_unit(spacing, default_val=100.0)
        output_baseline_fc = output_baseline_fc if output_baseline_fc else None
        output_fc = output_fc if output_fc else None
        output_intersections_fc = output_intersections_fc if output_intersections_fc else None
        
        primary_input = right_fc if right_fc else left_fc
        if not primary_input: raise ValueError("At least one input bank must be provided.")
        
        desc = arcpy.Describe(primary_input)
        sr_raw = desc.spatialReference
        sr = arcpy.SpatialReference(sr_raw.factoryCode)
        
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS) "
                "(e.g., UTM) to calculate accurate linear distances."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")
        
        arcpy.env.outputCoordinateSystem = sr
        arcpy.env.outputZFlag = "Disabled"
        arcpy.env.outputMFlag = "Disabled"
        arcpy.env.XYDomain = "-10000000 -10000000 20000000 20000000"
        arcpy.env.XYTolerance = "0.001"
        arcpy.env.XYResolution = "0.0001"
        arcpy.env.extent = None
        arcpy.env.overwriteOutput = True
        arcpy.env.parallelProcessingFactor = "100%"

        opt_morph = auto_detect_optimal_morphometry(left_fc, right_fc, date_field, sr)
        offset = opt_morph['offset']
        b_smooth = opt_morph['b_smooth']
        length = opt_morph['length']
        t_smooth = opt_morph['t_smooth']

        if not right_fc: raise ValueError("Right Bank is required for automatic baseline.")
        if not date_field: raise ValueError("Date Field must be provided.")
        most_recent_bank = get_most_recent_bank(right_fc, date_field)
        temp_data_to_clean.append(most_recent_bank)
        
        bank_len = sum([row[0].length for row in arcpy.da.SearchCursor(most_recent_bank, ["SHAPE@"])])
        arcpy.AddMessage(f"  - Input bankline length: {bank_len:.2f} meters")
        
        baseline_fc = generate_geopandas_baseline(right_fc, most_recent_bank, offset, b_smooth, sr, left_fc=left_fc)
        temp_data_to_clean.append(baseline_fc)
        if output_baseline_fc: 
            arcpy.management.CopyFeatures(baseline_fc, output_baseline_fc)
            arcpy.AddMessage(f"Generated baseline saved to: {output_baseline_fc}")

        transects_fc_temp = create_parallel_transects(baseline_fc, left_fc, spacing, length, t_smooth, sr)
        
        arcpy.management.CopyFeatures(transects_fc_temp, output_fc)
        transects_fc = output_fc
        
        existing_fields = {f.name.lower(): f.name for f in arcpy.ListFields(transects_fc)}
        if "transectid" in existing_fields:
            actual_name = existing_fields["transectid"]
            if actual_name != "TransectID":
                arcpy.management.AlterField(transects_fc, actual_name, "TransectID", "TransectID")
        else:
            raise RuntimeError(f"TransectID field is missing from generated transects. Fields found: {list(existing_fields.values())}")
        
        pre_intersection_checks(transects_fc, left_fc, right_fc, date_field)

        arcpy.AddMessage("Step 4/6: Calculating intersections...")
        arcpy.management.Dissolve(baseline_fc, "in_memory/dissolved_baseline")
        baseline_geom = [row[0] for row in arcpy.da.SearchCursor("in_memory/dissolved_baseline", ["SHAPE@"])][0]
        
        left_intersects_fc = calculate_intersections(transects_fc, left_fc, date_field, sr) if left_fc else None
        right_intersects_fc = calculate_intersections(transects_fc, right_fc, date_field, sr) if right_fc else None

        if left_intersects_fc:
            arcpy.management.AddField(left_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(left_intersects_fc, "Bank_Side", "'Left'", "PYTHON3")
            temp_data_to_clean.append(left_intersects_fc)
        
        if right_intersects_fc:
            arcpy.management.AddField(right_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(right_intersects_fc, "Bank_Side", "'Right'", "PYTHON3")
            temp_data_to_clean.append(right_intersects_fc)

        # ---------------------------------------------------------------------
        # Full Bankline Coverage Filter & Topological De-Confliction
        # ---------------------------------------------------------------------
        arcpy.AddMessage("Filtering transects: retaining only transects that cross all banklines with zero crossings...")

        def get_distinct_dates(fc, df):
            if not fc: return set()
            dts = set()
            with arcpy.da.SearchCursor(fc, [df]) as c:
                for r in c:
                    d = parse_date_field(r[0])
                    if d: dts.add(d)
            return dts

        required_left_dates = get_distinct_dates(left_fc, date_field)
        required_right_dates = get_distinct_dates(right_fc, date_field)
        arcpy.AddMessage(f"  - Required surveyed dates: Left Bank = {len(required_left_dates)}, Right Bank = {len(required_right_dates)}")

        transect_hits = defaultdict(lambda: {'L': set(), 'R': set()})
        if left_intersects_fc:
            with arcpy.da.SearchCursor(left_intersects_fc, ['TransectID', date_field]) as cur:
                for tid, d_val in cur:
                    d = parse_date_field(d_val)
                    if d: transect_hits[tid]['L'].add(d)

        if right_intersects_fc:
            with arcpy.da.SearchCursor(right_intersects_fc, ['TransectID', date_field]) as cur:
                for tid, d_val in cur:
                    d = parse_date_field(d_val)
                    if d: transect_hits[tid]['R'].add(d)

        all_candidate_geoms = {row[0]: row[1] for row in arcpy.da.SearchCursor(transects_fc, ['TransectID', 'SHAPE@'])}

        full_coverage_tids = []
        for tid in sorted(all_candidate_geoms.keys()):
            hits_l = transect_hits[tid]['L']
            hits_r = transect_hits[tid]['R']
            l_ok = (len(hits_l) >= len(required_left_dates)) if required_left_dates else True
            r_ok = (len(hits_r) >= len(required_right_dates)) if required_right_dates else True
            if l_ok and r_ok:
                full_coverage_tids.append(tid)

        dropped_coverage = len(all_candidate_geoms) - len(full_coverage_tids)
        arcpy.AddMessage(f"  - Bankline coverage filter: {len(full_coverage_tids)} / {len(all_candidate_geoms)} transects cross all surveyed dates (dropped {dropped_coverage} partial/empty transects).")

        # Topological De-Confliction: Maximum Independent Set to guarantee 0 crossings
        conflict_adj = defaultdict(set)
        for i in range(len(full_coverage_tids)):
            t1 = full_coverage_tids[i]
            g1 = all_candidate_geoms[t1]
            for j in range(i + 1, len(full_coverage_tids)):
                t2 = full_coverage_tids[j]
                g2 = all_candidate_geoms[t2]
                if g1.crosses(g2):
                    conflict_adj[t1].add(t2)
                    conflict_adj[t2].add(t1)

        surviving_tids = set(full_coverage_tids)
        pruned_crossing_count = 0
        while True:
            active_conflicts = {k: len(conflict_adj[k] & surviving_tids) for k in surviving_tids if len(conflict_adj[k] & surviving_tids) > 0}
            if not active_conflicts:
                break
            worst_tid = max(active_conflicts, key=active_conflicts.get)
            surviving_tids.remove(worst_tid)
            pruned_crossing_count += 1

        if pruned_crossing_count > 0:
            arcpy.AddMessage(f"  - De-confliction: Pruned {pruned_crossing_count} crossing transects in tight bends (0 crossings remaining).")

        final_tids = sorted(list(surviving_tids))
        arcpy.AddMessage(f"  - Final clean transects: {len(final_tids)} strictly orthogonal, non-crossing transects.")

        if not final_tids:
            raise ValueError("No transects met the full bankline coverage and non-crossing criteria. Check your input banklines or date field.")

        old_to_new_tid = {old_tid: (idx + 1) for idx, old_tid in enumerate(final_tids)}

        # Update output_fc to retain only surviving transects and sequentially re-index TransectID
        with arcpy.da.UpdateCursor(output_fc, ['TransectID']) as cur:
            for row in cur:
                old_id = row[0]
                if old_id in old_to_new_tid:
                    row[0] = old_to_new_tid[old_id]
                    cur.updateRow(row)
                else:
                    cur.deleteRow()

        transects_fc = output_fc

        # Filter and remap left_intersects_fc and right_intersects_fc
        def filter_and_remap_intersects(intersects_fc):
            if not intersects_fc: return
            with arcpy.da.UpdateCursor(intersects_fc, ['TransectID']) as cur:
                for row in cur:
                    old_id = row[0]
                    if old_id in old_to_new_tid:
                        row[0] = old_to_new_tid[old_id]
                        cur.updateRow(row)
                    else:
                        cur.deleteRow()

        filter_and_remap_intersects(left_intersects_fc)
        filter_and_remap_intersects(right_intersects_fc)

        if output_intersections_fc:
            temp_intersects_to_merge = [fc for fc in [left_intersects_fc, right_intersects_fc] if fc]
            if temp_intersects_to_merge:
                field_mappings = arcpy.FieldMappings()
                output_fields = {"TransectID": "LONG", date_field: "DATE", "Bank_Side": "TEXT"}
                
                for out_name, out_type in output_fields.items():
                    fm = arcpy.FieldMap()
                    found_any = False
                    for temp_fc in temp_intersects_to_merge:
                        if out_name in [f.name for f in arcpy.ListFields(temp_fc)]:
                            fm.addInputField(temp_fc, out_name)
                            found_any = True
                    
                    if found_any:
                        new_field = fm.outputField
                        new_field.name = out_name
                        new_field.aliasName = out_name.replace("_", " ")
                        new_field.type = out_type
                        fm.outputField = new_field
                        field_mappings.addFieldMap(fm)

                arcpy.management.Merge(temp_intersects_to_merge, output_intersections_fc, field_mappings)
                arcpy.AddMessage(f"Successfully created clean intersection points output: {output_intersections_fc}")
            else:
                arcpy.AddWarning("No intersection points were found.")
        
        calculate_and_write_statistics(transects_fc, left_intersects_fc, right_intersects_fc, date_field, baseline_geom)
        
        arcpy.AddMessage("Analysis complete.")
    except Exception as e:
        arcpy.AddError(str(e)); raise
    finally:
        arcpy.Delete_management("memory")
        arcpy.Delete_management("in_memory")
        for item in temp_data_to_clean:
            if arcpy.Exists(item):
                arcpy.management.Delete(item)

run_river_analysis = main

if __name__ == '__main__':
    main()


class Toolbox(object):
    def __init__(self):
        self.label = "River Analysis Toolset"
        self.alias = "RiverAnalysisTools"
        self.description = (
            "A comprehensive suite of geoprocessing tools for calculating historical change statistics, "
            "computing 26 bankline-derived morphometrics & kinematics, classifying advanced fluvial regimes, "
            "and forecasting future channel migration using machine learning ensembles."
        )
        self.tools = [
            RiverBodyExtractor,
            RiverBankChangeAnalysis,
            CustomPeriodChangeCalculator,
            BanklineMorphometricsCalculator,
            ChannelDynamicsCalculator,
            RiverMigrationForecaster,
            RiverSummaryStatistics
        ]



# =============================================================================
# TOOL 0: Automated River Body & Bankline Extractor
# =============================================================================

class RiverBodyExtractor(object):
    def __init__(self):
        self.label = "0. Automated River Body and Bankline Extractor"
        self.description = (
            "Extracts clean annual outer banklines (Left and Right Banks) from satellite imagery (Sentinel-2, Landsat, Sentinel-1 SAR). "
            "Features automated M2M selective band downloading, cloud QA masking, monthly compositing, raster-first annual union, "
            "and a 5-tier cleaning engine to eradicate non-river water bodies."
        )
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_guide = arcpy.Parameter(
            displayName="Input River Guide Polyline",
            name="in_guide_polyline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
            category="Input Geometry"
        )
        p_guide.filter.list = ["Polyline"]

        p_imagery = arcpy.Parameter(
            displayName="Input Imagery Source (Folder or Raster)",
            name="imagery_source",
            datatype=["DEFolder", "GPRasterLayer", "DEFile"],
            parameterType="Required",
            direction="Input",
            category="Satellite Data Source"
        )

        p_start_year = arcpy.Parameter(
            displayName="Start Year",
            name="start_year",
            datatype="GPLong",
            parameterType="Required",
            direction="Input",
            category="Temporal Configuration"
        )
        p_start_year.value = 2020

        p_end_year = arcpy.Parameter(
            displayName="End Year",
            name="end_year",
            datatype="GPLong",
            parameterType="Required",
            direction="Input",
            category="Temporal Configuration"
        )
        p_end_year.value = 2023

        p_sensor = arcpy.Parameter(
            displayName="Sensor Type",
            name="sensor_type",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            category="Satellite Data Source"
        )
        p_sensor.filter.list = [
            "Auto (Sentinel-2 >=2016, Landsat <2016)",
            "Sentinel-2 (10m)",
            "Landsat 8/9 (30m)",
            "Sentinel-1 SAR (10m)"
        ]
        p_sensor.value = "Auto (Sentinel-2 >=2016, Landsat <2016)"

        p_buffer = arcpy.Parameter(
            displayName="Corridor Buffer Distance (km)",
            name="buffer_km",
            datatype="GPDouble",
            parameterType="Required",
            direction="Input",
            category="Corridor Geometry"
        )
        p_buffer.value = 10.0

        p_trim = arcpy.Parameter(
            displayName="Start/End Trim Distance (km)",
            name="trim_km",
            datatype="GPDouble",
            parameterType="Required",
            direction="Input",
            category="Corridor Geometry"
        )
        p_trim.value = 1.0

        p_offset = arcpy.Parameter(
            displayName="Water Index Sensitivity Offset",
            name="water_offset",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Extraction Thresholds"
        )
        p_offset.value = 0.0

        p_min_area = arcpy.Parameter(
            displayName="Minimum Water Body Area (Hectares)",
            name="min_area_ha",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Extraction Thresholds"
        )
        p_min_area.value = 2.0

        p_out_gdb = arcpy.Parameter(
            displayName="Output Geodatabase",
            name="out_gdb",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
            category="Outputs"
        )

        p_out_lb = arcpy.Parameter(
            displayName="Output Annual Left Bank Name",
            name="out_left_bank",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            category="Outputs"
        )
        p_out_lb.value = "Annual_Left_Banks"

        p_out_rb = arcpy.Parameter(
            displayName="Output Annual Right Bank Name",
            name="out_right_bank",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            category="Outputs"
        )
        p_out_rb.value = "Annual_Right_Banks"

        p_save_monthly = arcpy.Parameter(
            displayName="Save Monthly Streamlines and Dry Segments",
            name="save_monthly",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Outputs"
        )
        p_save_monthly.value = True

        p_cores = arcpy.Parameter(
            displayName="Parallel Processing (CPU Cores)",
            name="parallel_cores",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
            category="Performance and Parallelism"
        )
        p_cores.value = -1

        p_dem = arcpy.Parameter(
            displayName="Digital Elevation Model (DEM) Raster",
            name="dem_path",
            datatype=["DEFile", "GPRasterLayer"],
            parameterType="Optional",
            direction="Input",
            category="Topographic Constraints"
        )

        p_use_barrier = arcpy.Parameter(
            displayName="Enforce 3D Topographic Barrier",
            name="use_dem_barrier",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Topographic Constraints"
        )
        p_use_barrier.value = True

        p_relief = arcpy.Parameter(
            displayName="Barrier Relative Relief Threshold (m)",
            name="barrier_relief_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Topographic Constraints"
        )
        p_relief.value = 30.0

        p_infill = arcpy.Parameter(
            displayName="Enable Landsat Cloud/Void Infill (for Sentinel-2 >=2016)",
            name="enable_landsat_infill",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Satellite Data Source"
        )
        p_infill.value = True

        p_water_index = arcpy.Parameter(
            displayName="Water Index Extraction Method",
            name="water_index_method",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Extraction Thresholds"
        )
        p_water_index.filter.list = [
            "Ensemble Consensus (MNDWI + AWEI + NDWI)",
            "MNDWI (Green - SWIR1) / (Green + SWIR1)",
            "AWEIsh (Shadow-Penetrating Multi-Band)",
            "AWEInsh (Non-Shadow Multi-Band)",
            "NDWI (Green - NIR) / (Green + NIR)"
        ]
        p_water_index.value = "Ensemble Consensus (MNDWI + AWEI + NDWI)"

        return [
            p_guide, p_imagery, p_start_year, p_end_year, p_sensor,
            p_buffer, p_trim, p_offset, p_min_area, p_out_gdb,
            p_out_lb, p_out_rb, p_save_monthly, p_cores,
            p_dem, p_use_barrier, p_relief, p_infill, p_water_index
        ]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        if parameters[0].value:
            try:
                desc = arcpy.Describe(parameters[0].value)
                if desc.spatialReference and desc.spatialReference.type != "Projected":
                    parameters[0].setErrorMessage(
                        "Input River Guide Polyline must be in a Projected Coordinate System (metric units). "
                        "Geographic coordinates (degrees) cause inaccurate corridor buffering."
                    )
            except Exception:
                pass

        if parameters[2].value and parameters[3].value:
            if parameters[2].value > parameters[3].value:
                parameters[2].setErrorMessage("Start Year must be less than or equal to End Year.")

        if parameters[5].value is not None and parameters[5].value <= 0:
            parameters[5].setErrorMessage("Corridor Buffer Distance must be greater than 0 km.")
        return

    def execute(self, parameters, messages):
        guide_fc = parameters[0].valueAsText
        imagery_source = parameters[1].valueAsText
        start_year = int(parameters[2].value)
        end_year = int(parameters[3].value)
        sensor_type = parameters[4].valueAsText
        buffer_km = float(parameters[5].value)
        trim_km = float(parameters[6].value)
        water_offset = float(parameters[7].value) if parameters[7].value is not None else 0.0
        min_area_ha = float(parameters[8].value) if parameters[8].value is not None else 2.0
        out_gdb = parameters[9].valueAsText
        out_lb = parameters[10].valueAsText or "Annual_Left_Banks"
        out_rb = parameters[11].valueAsText or "Annual_Right_Banks"
        save_monthly = bool(parameters[12].value) if parameters[12].value is not None else True
        parallel_cores = int(parameters[13].value) if len(parameters) > 13 and parameters[13].value is not None else -1
        dem_path = parameters[14].valueAsText if len(parameters) > 14 and parameters[14].value is not None else None
        use_dem_barrier = bool(parameters[15].value) if len(parameters) > 15 and parameters[15].value is not None else True
        barrier_relief_m = float(parameters[16].value) if len(parameters) > 16 and parameters[16].value is not None else 30.0
        enable_infill = bool(parameters[17].value) if len(parameters) > 17 and parameters[17].value is not None else True
        water_index_method = parameters[18].valueAsText if len(parameters) > 18 and parameters[18].valueAsText else "Ensemble Consensus (MNDWI + AWEI + NDWI)"

        import sys
        scripts_dir = os.path.join(os.path.dirname(__file__), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)

        from RiverBodyExtractor import run_river_body_extractor

        run_river_body_extractor(
            guide_fc=guide_fc,
            imagery_source=imagery_source,
            start_year=start_year,
            end_year=end_year,
            sensor_type=sensor_type,
            buffer_km=buffer_km,
            trim_km=trim_km,
            water_offset=water_offset,
            min_area_ha=min_area_ha,
            out_gdb=out_gdb,
            out_left_bank=out_lb,
            out_right_bank=out_rb,
            save_monthly=save_monthly,
            n_jobs=parallel_cores,
            dem_path=dem_path,
            use_dem_barrier=use_dem_barrier,
            barrier_relief_m=barrier_relief_m,
            enable_landsat_infill=enable_infill,
            water_index_method=water_index_method
        )

# =============================================================================
# TOOL 1: River Bank Change Analysis
# =============================================================================

class RiverBankChangeAnalysis(object):
    def __init__(self):
        self.label = "1. River Bank Change Analysis"
        self.description = "Calculates riverbank migration rates (EPR, LRR, NBM) and channel widths automatically from input banklines."
        self.canRunInBackground = False

    def getParameterInfo(self):
        # 0: Left Bank
        p_left = arcpy.Parameter(
            displayName="Input Left Bank Feature Class",
            name="in_left_bank",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
            category="Input River Banks"
        )
        p_left.filter.list = ["Polyline"]

        # 1: Right Bank
        p_right = arcpy.Parameter(
            displayName="Input Right Bank Feature Class",
            name="in_right_bank",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
            category="Input River Banks"
        )
        p_right.filter.list = ["Polyline"]

        # 2: Date Field (Empty initially, populates when layer selected)
        p_date = arcpy.Parameter(
            displayName="Date Field",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            category="Input River Banks"
        )
        p_date.filter.type = "ValueList"
        p_date.filter.list = []
        p_date.value = None

        # 3: Transect Spacing
        p_spacing = arcpy.Parameter(
            displayName="Transect Spacing",
            name="transect_spacing",
            datatype="GPLinearUnit",
            parameterType="Required",
            direction="Input",
            category="Transect Settings"
        )
        p_spacing.value = "100 Meters"

        # 4: Output Baseline
        p_out_baseline = arcpy.Parameter(
            displayName="Output Baseline",
            name="out_baseline",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
            category="Output Datasets"
        )
        p_out_baseline.value = "baseline"

        # 5: Output Transects
        p_out_transects = arcpy.Parameter(
            displayName="Output Transects Feature Class",
            name="out_transects",
            datatype="DEFeatureClass",
            parameterType="Required",
            direction="Output",
            category="Output Datasets"
        )
        p_out_transects.value = "river_change_statistics"

        # 6: Output Intersects
        p_out_intersects = arcpy.Parameter(
            displayName="Output Intersection Points",
            name="out_intersects",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
            category="Output Datasets"
        )
        p_out_intersects.value = "intersects"

        return [p_left, p_right, p_date, p_spacing, p_out_baseline, p_out_transects, p_out_intersects]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        p_left = parameters[0]
        p_right = parameters[1]
        p_date = parameters[2]

        active_bank = p_right.value or p_left.value
        if active_bank:
            try:
                fields = [f.name for f in arcpy.ListFields(active_bank) if f.type not in ('Geometry', 'OID', 'Blob', 'Raster')]
                if fields:
                    p_date.filter.list = sorted(fields)
                    if not p_date.value or str(p_date.value) not in fields:
                        for cand in ["DSAS_date", "Date", "Year", "survey_date", "DATE"]:
                            if cand in fields:
                                p_date.value = cand
                                break
            except Exception:
                pass
        else:
            p_date.filter.list = []
            p_date.value = None
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        left_fc = parameters[0].valueAsText
        right_fc = parameters[1].valueAsText
        date_field = parameters[2].valueAsText
        spacing_val = parameters[3].valueAsText
        out_baseline = parameters[4].valueAsText
        out_transects = parameters[5].valueAsText
        out_intersects = parameters[6].valueAsText

        run_river_analysis(
            left_fc=left_fc,
            right_fc=right_fc,
            date_field=date_field,
            spacing=spacing_val,
            output_baseline_fc=out_baseline,
            output_fc=out_transects,
            output_intersections_fc=out_intersects
        )


# =============================================================================
# =============================================================================
# TOOL 2: Custom Period Change Calculator
# =============================================================================

def _parse_period_combinations_helper(param_val, param_text=None):
    pairs = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s_obj = _to_date_only_helper(row[0])
                e_obj = _to_date_only_helper(row[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    elif hasattr(param_val, "rowCount"):
        for i in range(param_val.rowCount):
            row_items = param_val.getRow(i)
            if isinstance(row_items, (list, tuple)) and len(row_items) >= 2:
                s_obj = _to_date_only_helper(row_items[0])
                e_obj = _to_date_only_helper(row_items[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
            elif isinstance(row_items, str):
                parts = row_items.split()
                if len(parts) >= 2:
                    s_obj = _to_date_only_helper(parts[0])
                    e_obj = _to_date_only_helper(parts[1])
                    if s_obj and e_obj:
                        pairs.append((s_obj, e_obj))
    elif param_text:
        import shlex
        raw_rows = str(param_text).split(";")
        for r in raw_rows:
            r = r.strip()
            if not r: continue
            try:
                tokens = shlex.split(r)
            except Exception:
                tokens = r.split()
            if len(tokens) >= 2:
                s_obj = _to_date_only_helper(tokens[0])
                e_obj = _to_date_only_helper(tokens[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    return pairs

def _to_date_only_helper(val):
    if val is None: return None
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.date() if isinstance(val, datetime.datetime) else val
    date_string = str(val).split(" ")[0].strip().strip("'\"")
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y", "%Y"):
        try: return datetime.datetime.strptime(date_string, fmt).date()
        except ValueError: pass
    try:
        if len(date_string) == 4 and date_string.isdigit():
            return datetime.date(int(date_string), 1, 1)
    except Exception: pass
    return None

def _format_date_helper(d):
    if d is None: return ""
    if d.month == 1 and d.day == 1:
        return str(d.year)
    return d.strftime("%Y-%m-%d")

def _bank_code_helper(val):
    if val is None: return None
    s = str(val).strip().upper()
    if s in ("L", "LEFT", "LEFT BANK"): return "L"
    if s in ("R", "RIGHT", "RIGHT BANK"): return "R"
    return None

def _get_bank_field_helper(fc):
    candidates = ["Bank_Side", "Bank Side", "Bank", "Side", "BANK", "BANK_SIDE"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields: return c
    for f in fc_fields:
        if "bank" in f.lower() or "side" in f.lower(): return f
    return "Bank_Side"

def _get_tid_field_helper(fc):
    candidates = ["TransectID", "Transect_ID", "TransectId", "TRANSECTID"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields: return c
    for f in fc_fields:
        if "transect" in f.lower(): return f
    return "TransectID"


class CustomPeriodChangeCalculator(object):
    def __init__(self):
        self.label = "2. Custom Period Change Calculator"
        self.description = "Calculates Net Bankline Movement (NBM) and End Point Rate (EPR) for multiple user-selected period combinations."
        self.canRunInBackground = False

    def getParameterInfo(self):
        # 0: Input Transects
        p_transects = arcpy.Parameter(
            displayName="Input Transects with Statistics",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_transects.filter.list = ["Polyline"]

        # 1: Input Intersects
        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_intersects.filter.list = ["Point", "Multipoint"]

        # 2: Input Baseline
        p_baseline = arcpy.Parameter(
            displayName="Input Baseline Feature Class",
            name="in_baseline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_baseline.filter.list = ["Polyline"]

        # 3: Date Field
        p_date = arcpy.Parameter(
            displayName="Date Field",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        p_date.filter.type = "ValueList"
        p_date.filter.list = []
        p_date.value = None

        # 4: Period Combination Mode
        p_mode = arcpy.Parameter(
            displayName="Period Combination Mode",
            name="period_mode",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        p_mode.filter.type = "ValueList"
        p_mode.filter.list = [
            "Custom Selection (Specify in Table Below)",
            "All Consecutive Periods (Step-by-Step)",
            "All Historical Periods to Most Recent",
            "All Possible Pairwise Combinations"
        ]
        p_mode.value = "Custom Selection (Specify in Table Below)"

        # 5: Period Combinations Table
        p_periods = arcpy.Parameter(
            displayName="Period Combinations (Start Date -> End Date)",
            name="period_combinations",
            datatype="GPValueTable",
            parameterType="Required",
            direction="Input"
        )
        p_periods.columns = [
            ["GPString", "Start Date / Year"],
            ["GPString", "End Date / Year"]
        ]
        p_periods.filters[0].type = "ValueList"
        p_periods.filters[1].type = "ValueList"

        return [p_transects, p_intersects, p_baseline, p_date, p_mode, p_periods]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        p_transects = parameters[0]
        p_intersects = parameters[1]
        p_baseline = parameters[2]
        p_date = parameters[3]
        p_mode = parameters[4]
        p_periods = parameters[5]

        # Ensure column definitions are always established
        if not p_periods.columns or len(p_periods.columns) < 2:
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"]
            ]
        if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
            p_periods.filters[0].type = "ValueList"
            p_periods.filters[1].type = "ValueList"

        if p_intersects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_intersects.value) if f.type not in ('Geometry', 'OID', 'Blob', 'Raster')]
                if fields:
                    p_date.filter.list = sorted(fields)
                    if not p_date.value or str(p_date.value) not in fields:
                        for cand in ["DSAS_date", "Date", "Year", "survey_date", "DATE"]:
                            if cand in fields:
                                p_date.value = cand
                                break

                d_field = str(p_date.value) if p_date.value else None
                if d_field and d_field in fields:
                    unique_dates = set()
                    with arcpy.da.SearchCursor(p_intersects.value, [d_field]) as cur:
                        for (val,) in cur:
                            d_obj = _to_date_only_helper(val)
                            if d_obj:
                                unique_dates.add(d_obj)

                    if unique_dates:
                        sorted_d_objs = sorted(list(unique_dates))
                        date_strs = [_format_date_helper(d) for d in sorted_d_objs]
                        p_periods.filters[0].list = date_strs
                        p_periods.filters[1].list = date_strs

                        mode = str(p_mode.value) if p_mode.value else "Custom Selection (Specify in Table Below)"

                        if p_mode.altered or not p_periods.values or len(p_periods.values) == 0:
                            if mode == "All Consecutive Periods (Step-by-Step)":
                                if len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[i], date_strs[i+1]] for i in range(len(date_strs)-1)]
                            elif mode == "All Historical Periods to Most Recent":
                                if len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[i], date_strs[-1]] for i in range(len(date_strs)-1)]
                            elif mode == "All Possible Pairwise Combinations":
                                if len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[i], date_strs[j]] for i in range(len(date_strs)) for j in range(i+1, len(date_strs))]
                            elif mode == "Custom Selection (Specify in Table Below)":
                                if not p_periods.values or len(p_periods.values) == 0:
                                    if len(date_strs) >= 2:
                                        p_periods.values = [[date_strs[0], date_strs[-1]]]
            except Exception:
                pass
        else:
            p_date.filter.list = []
            p_date.value = None
            if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
                p_periods.filters[0].list = []
                p_periods.filters[1].list = []
            p_periods.values = []
        return

    def updateMessages(self, parameters):
        p_mode = parameters[4]
        p_periods = parameters[5]

        pairs = _parse_period_combinations_helper(p_periods.value, p_periods.valueAsText)
        if not pairs:
            p_periods.setErrorMessage("At least one period combination (Start Date and End Date) must be specified.")
            return

        for idx, (s_date, e_date) in enumerate(pairs):
            if s_date == e_date:
                p_periods.setErrorMessage(f"Row {idx+1}: Start Date and End Date cannot be identical ({_format_date_helper(s_date)}).")
                return
            elif s_date > e_date:
                p_periods.setErrorMessage(f"Row {idx+1}: End Date ({_format_date_helper(e_date)}) must be later than Start Date ({_format_date_helper(s_date)}).")
                return

        p_periods.clearMessage()
        return

    def execute(self, parameters, messages):
        p_transects = parameters[0].valueAsText
        p_points = parameters[1].valueAsText
        p_baseline = parameters[2].valueAsText
        date_field = parameters[3].valueAsText
        period_mode = parameters[4].valueAsText
        period_combos = _parse_period_combinations_helper(parameters[5].value, parameters[5].valueAsText)

        if not period_combos:
            raise ValueError("No period combinations were specified. Please select or enter at least one period.")

        unique_pairs = []
        seen = set()
        for s_d, e_d in period_combos:
            if s_d < e_d and (s_d, e_d) not in seen:
                seen.add((s_d, e_d))
                unique_pairs.append((s_d, e_d))

        if not unique_pairs:
            raise ValueError("No valid period combinations with Start Date < End Date were found.")

        all_needed_dates = {s_d for s_d, e_d in unique_pairs} | {e_d for s_d, e_d in unique_pairs}
        arcpy.AddMessage(f"Calculating {len(unique_pairs)} period combination(s) across {len(all_needed_dates)} survey date(s)...")

        sr = arcpy.Describe(p_transects).spatialReference
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: Input transects must be in a Projected Coordinate System (PCS) "
                "to calculate linear distances."
            )
            arcpy.AddError(error_msg)
            raise ValueError(error_msg)

        bank_field = _get_bank_field_helper(p_points)
        tid_field = _get_tid_field_helper(p_points)
        t_tid_field = _get_tid_field_helper(p_transects)

        baseline_geom = [row[0] for row in arcpy.da.SearchCursor(p_baseline, ["SHAPE@"])][0]

        # Single-pass distance extraction
        arcpy.AddMessage("Extracting baseline distances for all surveyed bankline intersections...")
        data_by_transect = {}
        with arcpy.da.SearchCursor(p_points, [tid_field, date_field, bank_field, "SHAPE@"]) as cur:
            for tid, dt_val, b_val, geom in cur:
                if tid is None or geom is None: continue
                d_obj = _to_date_only_helper(dt_val)
                b_code = _bank_code_helper(b_val)
                if not d_obj or not b_code: continue
                if d_obj not in all_needed_dates: continue

                dist = geom.distanceTo(baseline_geom)
                if tid not in data_by_transect:
                    data_by_transect[tid] = {}

                key = (d_obj, b_code)
                if key not in data_by_transect[tid] or dist < data_by_transect[tid][key]:
                    data_by_transect[tid][key] = dist

        # Tag determination
        years = [d.year for d in all_needed_dates]
        years_are_unique = (len(years) == len(set(years)))

        def _tag(d):
            if (d.month == 1 and d.day == 1) or years_are_unique:
                return str(d.year)
            return d.strftime("%Y%m%d")

        # Create output fields
        arcpy.AddMessage("Ensuring output NBM and EPR fields exist on transects...")
        existing_fields = [f.name for f in arcpy.ListFields(p_transects)]
        pair_specs = []

        for s_date, e_date in unique_pairs:
            s_tag = _tag(s_date)
            e_tag = _tag(e_date)
            nbm_l_f = f"NBM_{s_tag}_{e_tag}_L_m"
            nbm_r_f = f"NBM_{s_tag}_{e_tag}_R_m"
            epr_l_f = f"EPR_{s_tag}_{e_tag}_L_m_yr"
            epr_r_f = f"EPR_{s_tag}_{e_tag}_R_m_yr"

            for fld in (nbm_l_f, nbm_r_f, epr_l_f, epr_r_f):
                if fld not in existing_fields:
                    arcpy.management.AddField(p_transects, fld, "DOUBLE")
                    existing_fields.append(fld)

            time_years = (e_date - s_date).days / 365.25
            pair_specs.append((s_date, e_date, time_years, nbm_l_f, epr_l_f, nbm_r_f, epr_r_f))

        # Single-pass update
        arcpy.AddMessage(f"Calculating NBM and EPR across {len(pair_specs)} period combinations...")
        cursor_fields = [t_tid_field]
        idx_map = []
        for s_date, e_date, time_years, nl, el, nr, er in pair_specs:
            i_nl = len(cursor_fields); cursor_fields.append(nl)
            i_el = len(cursor_fields); cursor_fields.append(el)
            i_nr = len(cursor_fields); cursor_fields.append(nr)
            i_er = len(cursor_fields); cursor_fields.append(er)
            idx_map.append((s_date, e_date, time_years, i_nl, i_el, i_nr, i_er))

        with arcpy.da.UpdateCursor(p_transects, cursor_fields) as cur:
            for row in cur:
                tid = row[0]
                t_dict = data_by_transect.get(tid, {})
                for (s_date, e_date, time_years, i_nl, i_el, i_nr, i_er) in idx_map:
                    if (s_date, 'L') in t_dict and (e_date, 'L') in t_dict:
                        d_start = t_dict[(s_date, 'L')]
                        d_end = t_dict[(e_date, 'L')]
                        nbm_l = -(d_end - d_start)
                        row[i_nl] = nbm_l
                        if time_years > 0:
                            row[i_el] = nbm_l / time_years

                    if (s_date, 'R') in t_dict and (e_date, 'R') in t_dict:
                        d_start = t_dict[(s_date, 'R')]
                        d_end = t_dict[(e_date, 'R')]
                        nbm_r = (d_end - d_start)
                        row[i_nr] = nbm_r
                        if time_years > 0:
                            row[i_er] = nbm_r / time_years
                cur.updateRow(row)

        arcpy.AddMessage(f"Custom period change calculation complete! Successfully computed {len(unique_pairs)} combinations.")


# =============================================================================
# TOOL 4: Fluvial Regime & Channel Dynamics Classifier
# =============================================================================
class ChannelDynamicsCalculator(object):
    def __init__(self):
        self.label = "4. Fluvial Regime & Channel Dynamics Classifier"
        self.description = (
            "Classifies geomorphic channel dynamics, bank stability hazards, and advanced fluvial regimes "
            "(Hickin-Nanson meander attack, cutoff threats, accelerating bend hotspots) from multi-period NBM rates "
            "and bankline morphometrics."
        )
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_transects = arcpy.Parameter(
            displayName="Input Transects with NBM Statistics",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_transects.filter.list = ["Polyline"]

        p_mode = arcpy.Parameter(
            displayName="Period Combination Mode",
            name="period_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input"
        )
        p_mode.filter.type = "ValueList"
        p_mode.filter.list = [
            "All Available NBM Periods (from layer)",
            "All Consecutive Periods (Step-by-Step)",
            "All Historical Periods to Most Recent",
            "All Possible Pairwise Combinations",
            "Custom Selection (Specify in Table Below)"
        ]
        p_mode.value = "All Available NBM Periods (from layer)"

        p_periods = arcpy.Parameter(
            displayName="Period Combinations (Start Date -> End Date)",
            name="period_combinations",
            datatype="GPValueTable",
            parameterType="Optional",
            direction="Input"
        )
        p_periods.columns = [
            ["GPString", "Start Date / Year"],
            ["GPString", "End Date / Year"]
        ]
        p_periods.filters[0].type = "ValueList"
        p_periods.filters[1].type = "ValueList"

        return [p_transects, p_mode, p_periods]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        p_transects = parameters[0]
        p_mode = parameters[1]
        p_periods = parameters[2]

        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                l_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_L_M")]
                r_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_R_M")]
                common_labels = [c for c in l_fields if c in r_fields]

                if common_labels:
                    unique_dates = set()
                    matched_pairs = []
                    for lbl in common_labels:
                        parts = lbl.split("_")
                        if len(parts) == 2:
                            unique_dates.add(parts[0])
                            unique_dates.add(parts[1])
                            matched_pairs.append((parts[0], parts[1]))
                        else:
                            unique_dates.add(lbl)
                            matched_pairs.append((lbl, lbl))

                    sorted_dates = sorted(list(unique_dates))
                    p_periods.filters[0].list = sorted_dates
                    p_periods.filters[1].list = sorted_dates
            except Exception:
                pass
        return

    def updateMessages(self, parameters):
        p_transects = parameters[0]
        p_periods = parameters[2]

        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                l_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_L_M")]
                r_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_R_M")]
                common = [c for c in l_fields if c in r_fields]
                if not common:
                    p_transects.setWarningMessage(
                        "Input transects layer does not contain matching Left and Right NBM fields (e.g. NBM_<period>_L_m and NBM_<period>_R_m). "
                        "Run Tool 1 (River Bank Change Analysis) or Tool 2 (Custom Period Change Calculator) first."
                    )
                else:
                    p_transects.clearMessage()
            except Exception:
                pass

        if p_periods.value:
            val = p_periods.value
            if isinstance(val, (list, tuple)):
                for i, r in enumerate(val):
                    if isinstance(r, (list, tuple)) and len(r) >= 2:
                        if str(r[0]).strip() == str(r[1]).strip():
                            p_periods.setErrorMessage(f"Row {i+1}: Start Date and End Date cannot be identical ({r[0]}).")
                            break
        return

    def execute(self, parameters, messages):
        input_fc = parameters[0].valueAsText
        period_mode = parameters[1].valueAsText
        period_combinations = parameters[2].value
        period_combinations_text = parameters[2].valueAsText

        import sys
        scripts_dir = os.path.join(os.path.dirname(__file__), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from ChannelDynamicsCalculator import calculate_channel_dynamics

        comb = period_combinations if period_combinations is not None else period_combinations_text
        calculate_channel_dynamics(
            input_fc=input_fc,
            param_mode=period_mode,
            param_combinations=comb
        )


# =============================================================================
# TOOL 3: Bankline Morphometrics & Kinematics Calculator
# =============================================================================
class BanklineMorphometricsCalculator(object):
    def __init__(self):
        self.label = "3. Bankline Morphometrics & Kinematics Calculator"
        self.description = (
            "Calculates an expanded suite of 26 physical, hydrodynamic, and kinematic parameters "
            "(Centerline & Bank Curvatures, Hickin-Nanson Rc/W ratio, Velocity, Acceleration, "
            "Spatial Upstream Lags, Local Sinuosity, Meander Neck Proximity) directly on transects."
        )
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_transects = arcpy.Parameter(
            displayName="Input Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_transects.filter.list = ["Polyline"]

        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points Feature Class",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_intersects.filter.list = ["Point", "Multipoint"]

        p_baseline = arcpy.Parameter(
            displayName="Input Baseline Feature Class",
            name="in_baseline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_baseline.filter.list = ["Polyline"]

        p_date_field = arcpy.Parameter(
            displayName="Date Field in Intersects",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        p_date_field.filter.type = "ValueList"
        p_date_field.filter.list = []
        p_date_field.value = "DSAS_date"

        p_out_transects = arcpy.Parameter(
            displayName="Output Enriched Transects Feature Class (Optional)",
            name="out_transects",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output"
        )

        return [p_transects, p_intersects, p_baseline, p_date_field, p_out_transects]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        p_intersects = parameters[1]
        p_date_field = parameters[3]
        if p_intersects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_intersects.value)]
                p_date_field.filter.list = fields
                if not p_date_field.value or str(p_date_field.value) not in fields:
                    if "DSAS_date" in fields:
                        p_date_field.value = "DSAS_date"
                    else:
                        date_candidates = [f for f in fields if "date" in f.lower() or "year" in f.lower()]
                        p_date_field.value = date_candidates[0] if date_candidates else fields[0]
            except Exception:
                pass
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        in_transects = parameters[0].valueAsText
        in_intersects = parameters[1].valueAsText
        in_baseline = parameters[2].valueAsText
        date_field = parameters[3].valueAsText or "DSAS_date"
        out_transects = parameters[4].valueAsText

        import sys
        scripts_dir = os.path.join(os.path.dirname(__file__), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from BanklineMorphometrics import calculate_bankline_morphometrics

        calculate_bankline_morphometrics(
            transects_fc=in_transects,
            intersects_fc=in_intersects,
            baseline_fc=in_baseline,
            out_transects_fc=out_transects,
            date_field=date_field
        )


# =============================================================================
# TOOL 5: River Channel Migration Forecaster
# =============================================================================
class RiverMigrationForecaster(object):
    def __init__(self):
        self.label = "5. River Channel Migration Forecaster"
        self.description = (
            "Forecasts future river channel migration, bankline retreat, and active channel corridors "
            "using Machine Learning Ensembles (Gradient Boosting, Random Forest, MLP) based on the "
            "coupled 'Centerline + Width' formulation with strictly 0 bankline inversions."
        )
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_transects = arcpy.Parameter(
            displayName="Input Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_transects.filter.list = ["Polyline"]

        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points Feature Class",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_intersects.filter.list = ["Point", "Multipoint"]

        p_baseline = arcpy.Parameter(
            displayName="Input Baseline Feature Class",
            name="in_baseline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_baseline.filter.list = ["Polyline"]

        p_date_field = arcpy.Parameter(
            displayName="Date Field in Intersects",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        p_date_field.filter.type = "ValueList"
        p_date_field.filter.list = []
        p_date_field.value = "DSAS_date"

        p_horizons = arcpy.Parameter(
            displayName="Forecast Horizon Years (Semicolon-Separated)",
            name="forecast_horizons",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        p_horizons.value = "2026;2030;2035;2040;2050"

        p_model = arcpy.Parameter(
            displayName="Predictive Model Architecture",
            name="model_family",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        p_model.filter.type = "ValueList"
        p_model.filter.list = [
            "Gradient Boosting (HistGBR)",
            "Kinematic Kalman Filter (KF)",
            "Random Forest",
            "Multi-Layer Perceptron (MLP)",
            "Ridge Regression"
        ]
        p_model.value = "Gradient Boosting (HistGBR)"

        p_out_banklines = arcpy.Parameter(
            displayName="Output Forecast Banklines Feature Class",
            name="out_forecast_banklines",
            datatype="DEFeatureClass",
            parameterType="Required",
            direction="Output"
        )

        p_out_centerlines = arcpy.Parameter(
            displayName="Output Forecast Centerlines Feature Class (Optional)",
            name="out_forecast_centerlines",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output"
        )

        p_out_polygons = arcpy.Parameter(
            displayName="Output Forecast River Polygons Feature Class (Optional)",
            name="out_forecast_polygons",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output"
        )

        p_out_corridor = arcpy.Parameter(
            displayName="Output Forecast Uncertainty Corridors 95% CI (Optional)",
            name="out_hazard_corridor",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output"
        )

        p_out_metrics = arcpy.Parameter(
            displayName="Output Model Benchmark Metrics Table (Optional)",
            name="out_metrics_table",
            datatype="DETable",
            parameterType="Optional",
            direction="Output"
        )

        p_out_figures = arcpy.Parameter(
            displayName="Output Model Performance Insights Folder (Optional)",
            name="out_figures_dir",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output"
        )

        return [
            p_transects, p_intersects, p_baseline, p_date_field,
            p_horizons, p_model,
            p_out_banklines, p_out_centerlines, p_out_polygons, p_out_corridor, p_out_metrics, p_out_figures
        ]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        p_intersects = parameters[1]
        p_date_field = parameters[3]
        if p_intersects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_intersects.value)]
                p_date_field.filter.list = fields
                if not p_date_field.value or str(p_date_field.value) not in fields:
                    if "DSAS_date" in fields:
                        p_date_field.value = "DSAS_date"
                    else:
                        date_candidates = [f for f in fields if "date" in f.lower() or "year" in f.lower()]
                        p_date_field.value = date_candidates[0] if date_candidates else fields[0]
            except Exception:
                pass
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        in_transects = parameters[0].valueAsText
        in_intersects = parameters[1].valueAsText
        in_baseline = parameters[2].valueAsText
        date_field = parameters[3].valueAsText or "DSAS_date"
        forecast_horizons = parameters[4].valueAsText or "2026;2030;2035;2040;2050"
        model_family = parameters[5].valueAsText or "Gradient Boosting (HistGBR)"
        out_banklines = parameters[6].valueAsText
        out_centerlines = parameters[7].valueAsText
        out_polygons = parameters[8].valueAsText
        out_corridor = parameters[9].valueAsText
        out_metrics = parameters[10].valueAsText
        out_figures = parameters[11].valueAsText

        import sys
        scripts_dir = os.path.join(os.path.dirname(__file__), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from RiverMigrationForecaster import run_river_migration_forecaster

        run_river_migration_forecaster(
            in_transects=in_transects,
            in_intersects=in_intersects,
            in_baseline=in_baseline,
            date_field=date_field,
            forecast_horizons=forecast_horizons,
            model_family=model_family,
            out_forecast_banklines=out_banklines,
            out_forecast_centerlines=out_centerlines,
            out_forecast_polygons=out_polygons,
            out_hazard_corridor=out_corridor,
            out_metrics_csv=out_metrics,
            out_figures_dir=out_figures
        )


# =============================================================================
# TOOL 6: River Summary Statistics & Visual Insights Generator
# =============================================================================
class RiverSummaryStatistics(object):
    def __init__(self):
        self.label = "6. River Summary Statistics & Visual Insights Generator"
        self.description = (
            "Generates 5 publication-ready summary statistics tables (Historical Rates & Widths, "
            "Morphometrics & Kinematics, Regimes & Stability Hazards, Multi-Horizon Forecasts, "
            "and Master Executive Summary) in the Geodatabase and exports CSV spreadsheets, "
            "along with 8 high-resolution model performance insight figures."
        )
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_transects = arcpy.Parameter(
            displayName="Input Enriched Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input"
        )
        p_transects.filter.list = ["Polyline"]

        p_gdb = arcpy.Parameter(
            displayName="Target Geodatabase for Summary Tables (Optional)",
            name="out_tables_gdb",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input"
        )

        p_csv = arcpy.Parameter(
            displayName="Output Summary Statistics CSV Folder (Optional)",
            name="out_csv_folder",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output"
        )

        p_figures = arcpy.Parameter(
            displayName="Output Model Performance Insights Folder (Optional)",
            name="out_figures_dir",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output"
        )

        return [p_transects, p_gdb, p_csv, p_figures]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        p_transects = parameters[0]
        p_gdb = parameters[1]
        if p_transects.value and not p_gdb.value:
            try:
                desc = arcpy.Describe(p_transects.value)
                p_gdb.value = desc.path if hasattr(desc, "path") else None
            except Exception:
                pass
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        in_transects = parameters[0].valueAsText
        out_gdb = parameters[1].valueAsText
        out_csv = parameters[2].valueAsText
        out_figures = parameters[3].valueAsText

        if not out_gdb:
            out_gdb = os.path.dirname(in_transects)
            if not out_gdb.lower().endswith(".gdb"):
                out_gdb = arcpy.env.workspace

        import sys
        scripts_dir = os.path.join(os.path.dirname(__file__), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
            
        from RiverSummaryStatistics import run_summary_statistics_pipeline
        run_summary_statistics_pipeline(in_transects, out_gdb, out_csv)

        if out_figures:
            from ModelInsightPlotter import generate_all_model_insights
            json_p = os.path.join(os.path.dirname(scripts_dir), "test", "advanced_experiment_results.json")
            if not os.path.exists(json_p):
                json_p = None
            generate_all_model_insights(out_figures, json_p)

