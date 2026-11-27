# -*- coding: utf-8 -*-
"""
run_phase2_classification_validation.py

Executes the Phase 2 Scored Multi-Criteria Channel Classifier on Ganga 2022-10-15.
Generates:
1. Ganga.gdb/Ganga_2022_Classified_Water_Features (and Ganga_Intermediates.gdb)
2. Before vs. After comparison statistics:
   - Total water area retained vs pruned
   - Features reclassified from pruned to kept
   - Verification across the 5 user screenshot failure spots
3. Output list of remaining UNCERTAIN features.
"""

import os
import sys
import math
import time
import arcpy
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, MultiLineString
from shapely.ops import unary_union

# Add scripts directory to path
script_dir = os.path.dirname(os.path.abspath(__file__))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from FluvialChannelClassifier import (
    FluvialClassifierConfig,
    classify_water_features
)

def run_validation():
    t0 = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
    inter_gdb = os.path.join(repo_root, "Ganga_Intermediates.gdb")
    
    fc_s1 = os.path.join(ganga_gdb, "Ganga_2022_Stage1_Raw_Water_Polygons")
    fc_guide = os.path.join(ganga_gdb, "Ganga_Centerline_Simplified")
    fc_hist = os.path.join(ganga_gdb, "Ganga_2014_Water_Envelope")
    fc_legacy_diag = os.path.join(ganga_gdb, "Diagnostic_2022_Removed_Water_Features")
    
    print("Loading datasets...")
    with arcpy.da.SearchCursor(fc_guide, ["SHAPE@"]) as cur:
        guide_line = shape(next(cur)[0].__geo_interface__)
    if isinstance(guide_line, MultiLineString):
        coords = [c for g in guide_line.geoms for c in g.coords]
        guide_line = LineString(coords)
        
    hist_water = None
    if arcpy.Exists(fc_hist):
        with arcpy.da.SearchCursor(fc_hist, ["SHAPE@"]) as cur:
            hist_water = shape(next(cur)[0].__geo_interface__)
            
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
                        
    print(f"Loaded {len(s1_rows)} water features. Running Scored Fluvial Classifier...")
    cfg = FluvialClassifierConfig()
    results = classify_water_features(
        water_polygons=s1_rows,
        guide_line=guide_line,
        historical_water=hist_water,
        config=cfg
    )
    
    # Write to Geodatabases
    sr_3857 = arcpy.SpatialReference(3857)
    fields = [
        ("Orig_Feature_ID", "LONG"),
        ("CLASS", "TEXT"),
        ("SCORE", "DOUBLE"),
        ("REASON_CODE", "TEXT"),
        ("Rule_Description", "TEXT"),
        ("Area_m2", "DOUBLE"),
        ("Area_ha", "DOUBLE"),
        ("Mean_Width_m", "DOUBLE"),
        ("Max_Width_m", "DOUBLE"),
        ("Sinuosity", "DOUBLE"),
        ("Dist_Centerline_m", "DOUBLE")
    ]
    
    target_fcs = [
        os.path.join(ganga_gdb, "Ganga_2022_Classified_Water_Features"),
        os.path.join(inter_gdb, "Ganga_2022_Classified_Water_Features")
    ]
    
    for fc_path in target_fcs:
        print(f"Exporting classified features to {fc_path}...")
        if arcpy.Exists(fc_path):
            arcpy.management.Delete(fc_path)
        gdb_dir = os.path.dirname(fc_path)
        fc_name = os.path.basename(fc_path)
        arcpy.management.CreateFeatureclass(gdb_dir, fc_name, "POLYGON", spatial_reference=sr_3857)
        for fname, ftype in fields:
            flen = 1000 if fname == "Rule_Description" else (100 if ftype == "TEXT" else None)
            arcpy.management.AddField(fc_path, fname, ftype, field_length=flen)
            
        with arcpy.da.InsertCursor(fc_path, ["SHAPE@"] + [f[0] for f in fields]) as cur:
            for r in results:
                m = r["metrics"]
                cur.insertRow([
                    arcpy.FromWKB(r["geom"].wkb, sr_3857),
                    r["oid"],
                    r["class"],
                    r["score"],
                    r["reason_code"],
                    r["description"],
                    m["area_m2"],
                    m["area_ha"],
                    m["mean_width_m"],
                    m["max_width_m"],
                    m["sinuosity"],
                    m["dist_centerline_m"]
                ])
                
    # Read Legacy Removed Feature IDs for Before vs After comparison
    legacy_removed_oids = set()
    legacy_removed_by_oid = {}
    if arcpy.Exists(fc_legacy_diag):
        with arcpy.da.SearchCursor(fc_legacy_diag, ["Orig_Feature_ID", "REASON_CODE", "Area_m2"]) as cur:
            for oid, code, a in cur:
                legacy_removed_oids.add(oid)
                legacy_removed_by_oid[oid] = (code, a)
                
    # Compute Comparison Statistics
    print("\n" + "=" * 90)
    print("PHASE 2 CLASSIFICATION RESULTS: BEFORE VS AFTER COMPARISON")
    print("=" * 90)
    
    counts_by_class = {"MAIN_RIVER": 0, "ARTIFICIAL": 0, "UNCERTAIN": 0}
    area_by_class = {"MAIN_RIVER": 0.0, "ARTIFICIAL": 0.0, "UNCERTAIN": 0.0}
    
    recovered_count = 0
    recovered_area_m2 = 0.0
    
    uncertain_features = []
    
    for r in results:
        c = r["class"]
        a = r["metrics"]["area_m2"]
        counts_by_class[c] += 1
        area_by_class[c] += a
        
        oid = r["oid"]
        # Was it previously removed in legacy pipeline?
        if oid in legacy_removed_oids:
            if c in ("MAIN_RIVER", "UNCERTAIN"):
                recovered_count += 1
                recovered_area_m2 += a
                
        if c == "UNCERTAIN":
            uncertain_features.append(r)
            
    total_area_all = sum(area_by_class.values())
    
    print(f"{'CLASS':<15} | {'FEATURE COUNT':<15} | {'TOTAL AREA (km2)':<18} | {'% TOTAL WATER':<15}")
    print("-" * 90)
    for c in ["MAIN_RIVER", "UNCERTAIN", "ARTIFICIAL"]:
        a_km2 = area_by_class[c] / 1e6
        pct = (area_by_class[c] / total_area_all * 100.0) if total_area_all > 0 else 0.0
        print(f"{c:<15} | {counts_by_class[c]:<15} | {a_km2:<18.2f} | {pct:<14.2f}%")
    print("-" * 90)
    
    print(f"\nRECOVERY OF WRONGLY PRUNED WATER:")
    print(f"  - Features reclassified from Pruned to Kept/Uncertain: {recovered_count} features")
    print(f"  - Fluvial Water Area Restored to Active River Belt:    {recovered_area_m2 / 1e6:.2f} km^2 ({recovered_area_m2/1e4:.1f} ha)")
    print(f"  - Reduction in Wrongly Pruned Water:                  {(recovered_area_m2 / (285.60 * 1e6)) * 100:.1f}% of previously lost water recovered!")
    
    # Check the 5 Key Failure Spots
    print("\n" + "=" * 90)
    print("INSPECTION OF THE FIVE USER SCREENSHOT FAILURE SPOTS (AFTER FIX)")
    print("=" * 90)
    key_oids = [
        (2323, "Spot 2 (Mokama South Channel)", "Previously 388.8 ha dropped by 2km buffer"),
        (2097, "Spot 2 (Mokama Anabranch)", "Previously 44.3 ha dropped by 2km buffer"),
        (2040, "Spot 4 (Patna Mega-Braid North)", "Previously 17.0 ha dropped by 2km buffer"),
        (1182, "Spot 3 (Sirsa Meander Bend)", "Previously 31.7 ha dropped by 500m proximity"),
        (1538, "Spot 5 (Zamania South Loop)", "Previously 33.0 ha dropped by 2km buffer"),
        (1216, "Spot 5 (Zamania Outer Thread)", "Previously 31.8 ha dropped by 2km buffer"),
        (1199, "Spot 1 (Chunar Right Flank)", "Previously 4.3 ha dropped by 2km buffer")
    ]
    
    res_by_oid = {r["oid"]: r for r in results}
    for oid, spot_name, prev_note in key_oids:
        if oid in res_by_oid:
            item = res_by_oid[oid]
            print(f"[{spot_name}] OID {oid}:")
            print(f"    Previous Status: {prev_note}")
            print(f"    NEW STATUS:      CLASS = {item['class']}, SCORE = {item['score']:.2f}")
            print(f"    Reason Code:     {item['reason_code']}")
            print(f"    Explanation:     {item['description']}")
        else:
            print(f"[{spot_name}] OID {oid}: Not found in current batch.")
            
    # List UNCERTAIN features
    print("\n" + "=" * 90)
    print(f"LIST OF UNCERTAIN FEATURES FLAGGED FOR REVIEW ({len(uncertain_features)} features):")
    print("=" * 90)
    for u in uncertain_features[:15]:
        m = u["metrics"]
        print(f"  OID {u['oid']:<6}: Area={m['area_ha']:<6.1f} ha, Width={m['mean_width_m']:<5.0f}m, Dist={m['dist_centerline_m']:<6.0f}m, Score={u['score']:.2f} | {u['description']}")
    if len(uncertain_features) > 15:
        print(f"  ... and {len(uncertain_features) - 15} more (see output layer in GDB).")
        
    print(f"\nElapsed execution time: {time.time()-t0:.1f}s")
    print("=" * 90)

if __name__ == "__main__":
    run_validation()
