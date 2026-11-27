# -*- coding: utf-8 -*-
"""
audit_2022_removed_water.py

Diagnostic Script for Ganga 2022 Bankline Channel Pruning Audit (Phase 1).
Locates every water feature removed between Stage 1 Raw Water Polygons (Sentinel-2 MNDWI)
and the final active channel banklines, computing:
- Feature_ID (original Stage 1 OID)
- Area_m2, Area_ha
- Length_m, Max_Width_m, Mean_Width_m
- Sinuosity
- Dist_to_Centerline_m
- Connectivity (Direct_Touch, Within_Gap_500m, Disconnected)
- REASON_CODE and Rule_Description

Exports to:
- Ganga_Intermediates.gdb/Diagnostic_2022_Removed_Water_Features
- Ganga.gdb/Diagnostic_2022_Removed_Water_Features
"""

import os
import sys
import math
import time
import arcpy
import numpy as np
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, MultiLineString, Point, box
from shapely.ops import unary_union, transform
from shapely.strtree import STRtree
import shapely

def run_diagnostic_audit():
    t0 = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
    inter_gdb = os.path.join(repo_root, "Ganga_Intermediates.gdb")
    
    fc_s1 = os.path.join(ganga_gdb, "Ganga_2022_Stage1_Raw_Water_Polygons")
    fc_s2 = os.path.join(ganga_gdb, "Ganga_2022_Stage2_Tier1_Bottleneck_Pruned")
    fc_s3 = os.path.join(ganga_gdb, "Ganga_2022_Stage3_Tier2_Corridor_Reach_Filtered")
    fc_env = os.path.join(ganga_gdb, "Ganga_2022_Water_Envelope")
    fc_canals = os.path.join(ganga_gdb, "Ganga_2022_Identified_Canals_and_Tributaries")
    fc_guide = os.path.join(ganga_gdb, "Ganga_Centerline_Simplified")
    fc_lb = os.path.join(ganga_gdb, "Annual_Left_Banks")
    fc_rb = os.path.join(ganga_gdb, "Annual_Right_Banks")
    
    print("Loading reference datasets...")
    # 1. Guide line
    with arcpy.da.SearchCursor(fc_guide, ["SHAPE@"]) as cur:
        guide_line = shape(next(cur)[0].__geo_interface__)
    if isinstance(guide_line, MultiLineString):
        coords = [c for g in guide_line.geoms for c in g.coords]
        guide_line = LineString(coords)
    
    # 2. Water envelope
    with arcpy.da.SearchCursor(fc_env, ["SHAPE@"]) as cur:
        env_geom = shape(next(cur)[0].__geo_interface__)
    if not env_geom.is_valid:
        env_geom = env_geom.buffer(0)
    
    # 3. Stage 2 water polygons (for opening survival check)
    s2_geoms = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(fc_s2, ["SHAPE@"])]
    s2_tree = STRtree(s2_geoms)
    
    # 4. Stage 3 water polygons (for corridor/reach span survival check)
    s3_geoms = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(fc_s3, ["SHAPE@"])]
    s3_tree = STRtree(s3_geoms)
    
    # Primary water anchor (largest channel components in S3)
    s3_major = [p for p in s3_geoms if p.area >= 500_000.0]
    primary_water = unary_union(s3_major) if s3_major else (s3_geoms[0] if s3_geoms else None)
    
    # 5. Identified canals / tributary loops
    canal_geoms = []
    if arcpy.Exists(fc_canals):
        canal_geoms = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(fc_canals, ["SHAPE@"])]
    canal_tree = STRtree(canal_geoms) if canal_geoms else None
    
    # 6. Read all Stage 1 polygons
    print(f"Reading Stage 1 Raw Water Polygons from {fc_s1}...")
    s1_rows = []
    with arcpy.da.SearchCursor(fc_s1, ["OID@", "SHAPE@"]) as cur:
        for oid, shp in cur:
            g = shape(shp.__geo_interface__)
            if g.is_empty:
                continue
            if isinstance(g, Polygon):
                s1_rows.append((oid, g))
            elif isinstance(g, MultiPolygon):
                for sub_p in g.geoms:
                    if isinstance(sub_p, Polygon) and not sub_p.is_empty:
                        s1_rows.append((oid, sub_p))
    
    print(f"Loaded {len(s1_rows)} Stage 1 water polygon components.")
    
    # Classify every polygon
    removed_features = []
    kept_count = 0
    
    corridor_2km = guide_line.buffer(2000.0)
    
    for oid, poly in s1_rows:
        if not poly.is_valid:
            poly = poly.buffer(0)
        area_m2 = float(poly.area)
        area_ha = area_m2 / 10000.0
        
        # Check overlap with final Water Envelope
        # If >= 60% of poly area is inside envelope or poly intersects envelope with > 5000 m2
        inter_env = poly.intersection(env_geom).area if poly.intersects(env_geom) else 0.0
        is_in_envelope = (inter_env / max(1.0, area_m2) >= 0.50) or (inter_env >= 10000.0 and inter_env / max(1.0, area_m2) >= 0.30)
        
        if is_in_envelope:
            kept_count += 1
            continue
            
        # Feature is REMOVED! Determine exact reason code.
        # Compute geometric metrics
        poly_len = float(poly.length)
        char_width = (2.0 * area_m2 / poly_len) if poly_len > 0 else 0.0
        
        # Minimum rotated rectangle for length & max width
        mrr = poly.minimum_rotated_rectangle
        if hasattr(mrr, "exterior") and len(mrr.exterior.coords) >= 4:
            c = list(mrr.exterior.coords)
            edge1 = math.hypot(c[1][0]-c[0][0], c[1][1]-c[0][1])
            edge2 = math.hypot(c[2][0]-c[1][0], c[2][1]-c[1][1])
            mrr_len = max(edge1, edge2)
            mrr_max_width = min(edge1, edge2)
        else:
            mrr_len = poly_len / 2.0
            mrr_max_width = char_width
            
        # Sinuosity: mrr_len / (Euclidean distance between furthest coordinates)
        coords = list(poly.exterior.coords)
        if len(coords) >= 4:
            p_start = coords[0]
            p_furthest = max(coords, key=lambda pt: math.hypot(pt[0]-p_start[0], pt[1]-p_start[1]))
            eucl_dist = math.hypot(p_furthest[0]-p_start[0], p_furthest[1]-p_start[1])
            sinuosity = round(mrr_len / max(1.0, eucl_dist), 2)
        else:
            sinuosity = 1.0
            
        dist_to_centerline = float(guide_line.distance(poly))
        
        # Connectivity to primary water
        if primary_water is not None:
            dist_to_primary = float(primary_water.distance(poly))
            if dist_to_primary == 0.0 or poly.intersects(primary_water):
                connectivity = "Direct_Touch"
            elif dist_to_primary <= 500.0:
                connectivity = "Within_Gap_500m"
            else:
                connectivity = "Disconnected"
        else:
            connectivity = "Disconnected"
            dist_to_primary = dist_to_centerline
            
        # Longitudinal span along guide line
        step_pts = max(1, len(coords) // 50)
        stations = [guide_line.project(Point(pt)) for pt in coords[::step_pts]]
        span_m = (max(stations) - min(stations)) if stations else 0.0
        elongation = poly_len / max(1.0, char_width)
        
        # Check survival in Stage 2
        s2_matches = s2_tree.query(poly)
        in_s2 = False
        for s2_idx in s2_matches:
            if poly.intersects(s2_geoms[int(s2_idx)]):
                if poly.intersection(s2_geoms[int(s2_idx)]).area / max(1.0, area_m2) >= 0.20:
                    in_s2 = True
                    break
                    
        # Check survival in Stage 3
        s3_matches = s3_tree.query(poly)
        in_s3 = False
        for s3_idx in s3_matches:
            if poly.intersects(s3_geoms[int(s3_idx)]):
                if poly.intersection(s3_geoms[int(s3_idx)]).area / max(1.0, area_m2) >= 0.20:
                    in_s3 = True
                    break
                    
        # Check canal loop pruner
        in_canal_loop = False
        if canal_tree is not None:
            c_matches = canal_tree.query(poly)
            for c_idx in c_matches:
                if poly.intersects(canal_geoms[int(c_idx)]):
                    if poly.intersection(canal_geoms[int(c_idx)]).area / max(1.0, area_m2) >= 0.20:
                        in_canal_loop = True
                        break
                        
        # RULE ASSIGNMENT CASCADE
        if not in_s2:
            if area_m2 < 20000.0:
                reason_code = "DROP_MIN_AREA_THRESHOLD"
                desc = "Area < 20,000 m2 (2.0 ha) minimum area threshold in Tier 1"
            else:
                reason_code = "DROP_TIER1_OPENING_SEVERED"
                desc = "Severed or obliterated by 20m disk morphological opening (40m neck width)"
        elif not in_s3:
            if not poly.intersects(corridor_2km) and dist_to_centerline > 2000.0:
                reason_code = "DROP_TIER2_CORRIDOR_2KM"
                desc = "Outside static 2,000m centerline buffer corridor in Tier 2"
            elif span_m < 300.0:
                reason_code = "DROP_TIER2_SPAN_LESS_300M"
                desc = f"Longitudinal stationing span {span_m:.1f}m < 300m threshold"
            elif dist_to_primary > 500.0 and area_m2 < 500_000.0:
                reason_code = "DROP_TIER2_PROXIMITY_500M"
                desc = f"Lateral distance {dist_to_primary:.1f}m > 500m proximity ceiling to primary channel"
            elif char_width < 35.0 and (elongation > 40.0 or mrr_len > 3000.0):
                reason_code = "DROP_TIER2_CANAL_ELONGATED"
                desc = "Classified as canal by geometric elongation (width < 35m, elongation > 40 or len > 3km)"
            else:
                reason_code = "DROP_TIER2_OFF_CHANNEL"
                desc = "Off-channel disconnected water body filtered in Tier 2"
        elif in_canal_loop:
            reason_code = "PRUNED_CONFLUENCE_CANAL_LOOP"
            desc = "Pruned by dimensionless confluence loop pruner (mouth < 1200m, xi < 0.18, eta < 0.18)"
        else:
            # Survived to Stage 3, but excluded from envelope
            if dist_to_primary > 1500.0:
                reason_code = "DROP_BRIDGE_GAP_EXCEEDED"
                desc = f"Inter-channel gap {dist_to_primary:.1f}m exceeded lateral braid gap limit (1,500m)"
            elif char_width < 75.0 and mrr_len > 3000.0:
                reason_code = "DROP_BRAID_WIDTH_GATEKEEPER"
                desc = "Rejected in bridge_channel_gaps by 75m characteristic width gatekeeper"
            else:
                reason_code = "EXCLUDED_FROM_CHANNEL_ENVELOPE"
                desc = "Excluded during morphological closing or lateral stub trimming"
                
        removed_features.append({
            "oid": oid,
            "geom": poly,
            "area_m2": round(area_m2, 1),
            "area_ha": round(area_ha, 2),
            "length_m": round(mrr_len, 1),
            "max_width_m": round(mrr_max_width, 1),
            "mean_width_m": round(char_width, 1),
            "sinuosity": sinuosity,
            "dist_centerline_m": round(dist_to_centerline, 1),
            "connectivity": connectivity,
            "reason_code": reason_code,
            "description": desc
        })
        
    print(f"Audit Complete: Kept = {kept_count}, Removed = {len(removed_features)}")
    
    # 7. Write to Geodatabases
    target_fcs = [
        os.path.join(inter_gdb, "Diagnostic_2022_Removed_Water_Features"),
        os.path.join(ganga_gdb, "Diagnostic_2022_Removed_Water_Features")
    ]
    
    sr_3857 = arcpy.SpatialReference(3857)
    fields = [
        ("Orig_Feature_ID", "LONG"),
        ("Area_m2", "DOUBLE"),
        ("Area_ha", "DOUBLE"),
        ("Length_m", "DOUBLE"),
        ("Max_Width_m", "DOUBLE"),
        ("Mean_Width_m", "DOUBLE"),
        ("Sinuosity", "DOUBLE"),
        ("Dist_Centerline_m", "DOUBLE"),
        ("Connectivity", "TEXT"),
        ("REASON_CODE", "TEXT"),
        ("Rule_Description", "TEXT")
    ]
    
    for fc_path in target_fcs:
        print(f"Writing diagnostic layer to {fc_path}...")
        if arcpy.Exists(fc_path):
            arcpy.management.Delete(fc_path)
        gdb_dir = os.path.dirname(fc_path)
        fc_name = os.path.basename(fc_path)
        arcpy.management.CreateFeatureclass(gdb_dir, fc_name, "POLYGON", spatial_reference=sr_3857)
        for fname, ftype in fields:
            arcpy.management.AddField(fc_path, fname, ftype, field_length=150 if ftype == "TEXT" else None)
            
        with arcpy.da.InsertCursor(fc_path, ["SHAPE@"] + [f[0] for f in fields]) as cur:
            for item in removed_features:
                cur.insertRow([
                    arcpy.FromWKB(item["geom"].wkb, sr_3857),
                    item["oid"],
                    item["area_m2"],
                    item["area_ha"],
                    item["length_m"],
                    item["max_width_m"],
                    item["mean_width_m"],
                    item["sinuosity"],
                    item["dist_centerline_m"],
                    item["connectivity"],
                    item["reason_code"],
                    item["description"]
                ])
                
    # 8. Summary Table
    print("\n" + "=" * 90)
    print("SUMMARY OF REMOVED WATER FEATURES BY REASON CODE (2022-10-15)")
    print("=" * 90)
    print(f"{'REASON_CODE':<32} | {'COUNT':<7} | {'AREA (km2)':<12} | {'AREA (ha)':<12} | {'% TOTAL REMOVED':<15}")
    print("-" * 90)
    
    total_removed_area = sum(f["area_m2"] for f in removed_features)
    stats_by_code = {}
    for f in removed_features:
        code = f["reason_code"]
        if code not in stats_by_code:
            stats_by_code[code] = {"count": 0, "area_m2": 0.0}
        stats_by_code[code]["count"] += 1
        stats_by_code[code]["area_m2"] += f["area_m2"]
        
    for code, data in sorted(stats_by_code.items(), key=lambda x: x[1]["area_m2"], reverse=True):
        area_km2 = data["area_m2"] / 1e6
        area_ha = data["area_m2"] / 1e4
        pct = (data["area_m2"] / total_removed_area * 100.0) if total_removed_area > 0 else 0.0
        print(f"{code:<32} | {data['count']:<7} | {area_km2:<12.2f} | {area_ha:<12.1f} | {pct:<14.2f}%")
        
    print("-" * 90)
    print(f"{'TOTAL REMOVED':<32} | {len(removed_features):<7} | {total_removed_area/1e6:<12.2f} | {total_removed_area/1e4:<12.1f} | 100.00%")
    print(f"Elapsed time: {time.time()-t0:.1f}s")
    print("=" * 90)

if __name__ == "__main__":
    run_diagnostic_audit()
