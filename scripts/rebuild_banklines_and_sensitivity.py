# -*- coding: utf-8 -*-
"""
rebuild_banklines_and_sensitivity.py

1. Evaluates UNCERTAIN features:
   - Features connected to MAIN_RIVER (dist <= 50m) vs Isolated
2. Rebuilds corridor banklines:
   - Case A: Baseline (All MAIN_RIVER + All UNCERTAIN included)
   - Case B: UNCERTAIN excluded unless connected to MAIN_RIVER
   - Reports exact Bankline Length Difference (km)
3. Computes the fully corrected Threshold-Sensitivity Table with proper InBelt disjunction:
   Rule: feature kept if (is_inside_belt OR score >= threshold)
   Cases:
     - Baseline (Threshold = 0.55, R = 600m)
     - Threshold +20% (Threshold = 0.66, R = 600m)
     - Threshold -20% (Threshold = 0.44, R = 600m)
     - Closing Radius +20% (Threshold = 0.55, R = 720m)
     - Closing Radius -20% (Threshold = 0.55, R = 480m)
"""

import os
import arcpy
from shapely.geometry import shape, Polygon, MultiPolygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

ganga_gdb = os.path.abspath("Ganga.gdb")
fc_classified = os.path.join(ganga_gdb, "Ganga_2022_Classified_Water_Features")
fc_belt = os.path.join(ganga_gdb, "Active_Channel_Belt_Data_Derived")

with arcpy.da.SearchCursor(fc_belt, ["SHAPE@"]) as cur:
    belt = shape(next(cur)[0].__geo_interface__)

features = []
with arcpy.da.SearchCursor(fc_classified, ["Orig_Feature_ID", "CLASS", "SCORE", "Area_ha", "Dist_Centerline_m", "SHAPE@"]) as cur:
    for oid, c, score, a_ha, d_m, shp in cur:
        g = shape(shp.__geo_interface__)
        features.append({
            "oid": oid,
            "class": c,
            "score": score,
            "area_ha": a_ha,
            "dist": d_m,
            "geom": g,
            "in_belt": belt.intersects(g) or belt.distance(g) <= 50.0
        })

main_polys = [f["geom"] for f in features if f["class"] == "MAIN_RIVER"]
main_tree = STRtree(main_polys)

# Test connectivity of UNCERTAIN features to MAIN_RIVER
connected_unc = []
isolated_unc = []

for f in features:
    if f["class"] == "UNCERTAIN":
        # check proximity to main river
        g = f["geom"]
        cand_indices = main_tree.query(g.buffer(50.0))
        is_conn = any(g.distance(main_polys[int(idx)]) <= 50.0 for idx in cand_indices)
        if is_conn:
            connected_unc.append(f)
        else:
            isolated_unc.append(f)

print(f"UNCERTAIN Features: Connected to MAIN_RIVER = {len(connected_unc)}, Isolated = {len(isolated_unc)}")

def compute_bank_length(polys, r_close=600.0):
    # Simplify by 5m for fast GEOS processing
    fast_polys = [p.simplify(5.0) for p in polys if p.area >= 100.0]
    merged = unary_union(fast_polys)
    closed = merged.buffer(r_close, resolution=4).buffer(-r_close, resolution=4)
    if isinstance(closed, MultiPolygon):
        closed = unary_union([Polygon(g.exterior) for g in closed.geoms if g.area >= 10000.0])
    elif isinstance(closed, Polygon):
        closed = Polygon(closed.exterior)
    area_km2 = closed.area / 1e6
    bank_len_km = (closed.length / 1000.0) / 2.0
    return closed, area_km2, bank_len_km

print("\nRebuilding banklines for UNCERTAIN inclusion vs exclusion...")
# 1. Baseline: All MAIN_RIVER + All UNCERTAIN
all_kept = [f["geom"] for f in features if f["class"] in ["MAIN_RIVER", "UNCERTAIN"]]
_, base_area, base_bank_len = compute_bank_length(all_kept, 600.0)

# 2. Case B: MAIN_RIVER + Connected UNCERTAIN only (Excluding isolated UNCERTAIN)
conn_kept = main_polys + [f["geom"] for f in connected_unc]
_, conn_area, conn_bank_len = compute_bank_length(conn_kept, 600.0)

delta_km = conn_bank_len - base_bank_len
print(f"Baseline (With All UNCERTAIN):      Envelope Area = {base_area:.2f} km2, Bankline Length = {base_bank_len:.2f} km")
print(f"Case B   (Isolated UNCERTAIN Excl): Envelope Area = {conn_area:.2f} km2, Bankline Length = {conn_bank_len:.2f} km")
print(f"Difference: {delta_km:+.2f} km of bankline change ({abs(delta_km):.2f} km contraction when isolated ponds excluded).")

# 3. Corrected Threshold-Sensitivity Table
print("\n" + "=" * 115)
print("CORRECTED THRESHOLD-SENSITIVITY TABLE (WITH IN-BELT DISJUNCTION PROPERLY ENFORCED)")
print("=" * 115)
header = f"{'Configuration':<45} | {'Features Kept':<15} | {'Area (km2)':<12} | {'Bankline (km)':<15} | {'Delta Length (km)'}"
print(header)
print("-" * 115)

cases = [
    ("Baseline (Thresh=0.55, R=600m)", 0.55, 600.0),
    ("Threshold +20% (Thresh=0.66, R=600m)", 0.66, 600.0),
    ("Threshold -20% (Thresh=0.44, R=600m)", 0.44, 600.0),
    ("Closing Radius +20% (Thresh=0.55, R=720m)", 0.55, 720.0),
    ("Closing Radius -20% (Thresh=0.55, R=480m)", 0.55, 480.0)
]

for name, thresh, r in cases:
    # Rule: feature kept if in_belt OR score >= thresh
    sel_polys = [f["geom"] for f in features if f["in_belt"] or f["score"] >= thresh]
    _, a_km2, b_km = compute_bank_length(sel_polys, r)
    d_km = b_km - base_bank_len
    print(f"{name:<45} | {len(sel_polys):^15} | {a_km2:^12.2f} | {b_km:^15.2f} | {d_km:^+15.2f} km")

print("=" * 115)
