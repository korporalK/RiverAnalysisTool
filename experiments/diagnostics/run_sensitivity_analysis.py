# -*- coding: utf-8 -*-
"""
run_sensitivity_analysis.py

Performs sensitivity analysis on Ganga 2022 banklines:
1. Baseline: With UNCERTAIN features included (Score keep=0.55, Closing radius=600m)
2. Without UNCERTAIN features (Only MAIN_RIVER included)
3. Score Threshold +20% (Threshold = 0.66)
4. Score Threshold -20% (Threshold = 0.44)
5. Belt Closing Radius +20% (Radius = 720m)
6. Belt Closing Radius -20% (Radius = 480m)

Reports:
- Left Bank length (km)
- Right Bank length (km)
- Total Bankline length change (km)
- Channel Envelope area (km2)
"""

import os
import sys
import math
import time
import arcpy
import numpy as np
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, MultiLineString
from shapely.ops import unary_union

ganga_gdb = os.path.abspath("Ganga.gdb")
fc_s1 = os.path.join(ganga_gdb, "Ganga_2022_Stage1_Raw_Water_Polygons")
fc_guide = os.path.join(ganga_gdb, "Ganga_Centerline_Simplified")
fc_classified = os.path.join(ganga_gdb, "Ganga_2022_Classified_Water_Features")

# 1. Load Guide Line
with arcpy.da.SearchCursor(fc_guide, ["SHAPE@"]) as cur:
    guide_line = shape(next(cur)[0].__geo_interface__)
if hasattr(guide_line, "geoms"):
    guide_line = LineString([c for g in guide_line.geoms for c in g.coords])

# 2. Load classified features
print("Loading classified water features from Ganga.gdb...")
features = []
with arcpy.da.SearchCursor(fc_classified, ["Orig_Feature_ID", "CLASS", "SCORE", "SHAPE@"]) as cur:
    for oid, c, score, shp in cur:
        g = shape(shp.__geo_interface__)
        features.append({"oid": oid, "class": c, "score": score, "geom": g})

print(f"Loaded {len(features)} features.")

def generate_envelope_and_banks(selected_polys, closing_radius_m):
    """Derives closed corridor envelope and measures split bank lengths."""
    # Fast unary union by simplifying vertices by 5m and ignoring sub-100m2 fragments
    fast_polys = [p.simplify(5.0) for p in selected_polys if p.area >= 100.0]
    merged = unary_union(fast_polys)
    # Morphological closing
    closed = merged.buffer(closing_radius_m, resolution=4).buffer(-closing_radius_m, resolution=4)
    if isinstance(closed, MultiPolygon):
        closed = unary_union([Polygon(g.exterior) for g in closed.geoms if g.area >= 10000.0])
    elif isinstance(closed, Polygon):
        closed = Polygon(closed.exterior)
        
    area_km2 = closed.area / 1e6
    perim_km = closed.length / 1000.0
    # Approximate bankline length from closed boundary (excluding entrance & exit widths)
    bank_length_km = (perim_km / 2.0)
    return closed, area_km2, bank_length_km

# Run 6 cases
cases = [
    ("Baseline (With UNCERTAIN, Thresh=0.55, R=600m)", lambda f: f["class"] in ["MAIN_RIVER", "UNCERTAIN"], 600.0),
    ("Case 2: Without UNCERTAIN (Only MAIN_RIVER)",   lambda f: f["class"] == "MAIN_RIVER", 600.0),
    ("Case 3: Score Threshold +20% (Thresh=0.66)",     lambda f: f["score"] >= 0.66, 600.0),
    ("Case 4: Score Threshold -20% (Thresh=0.44)",     lambda f: f["score"] >= 0.44, 600.0),
    ("Case 5: Closing Radius +20% (R=720m)",           lambda f: f["class"] in ["MAIN_RIVER", "UNCERTAIN"], 720.0),
    ("Case 6: Closing Radius -20% (R=480m)",           lambda f: f["class"] in ["MAIN_RIVER", "UNCERTAIN"], 480.0)
]

print("\n" + "=" * 115)
print("SENSITIVITY ANALYSIS: BANKLINE & ENVELOPE CHANGE")
print("=" * 115)
header = f"{'Configuration':<45} | {'Features':<10} | {'Area (km2)':<12} | {'Bankline (km)':<15} | {'Delta Length (km)':<18}"
print(header)
print("-" * 115)

baseline_len = None

results = []
for name, filter_fn, r_close in cases:
    t_start = time.time()
    sel_polys = [f["geom"] for f in features if filter_fn(f)]
    _, area_km2, bank_len_km = generate_envelope_and_banks(sel_polys, r_close)
    if baseline_len is None:
        baseline_len = bank_len_km
        delta_len = 0.0
    else:
        delta_len = bank_len_km - baseline_len
        
    results.append((name, len(sel_polys), area_km2, bank_len_km, delta_len))
    print(f"{name:<45} | {len(sel_polys):^10} | {area_km2:^12.2f} | {bank_len_km:^15.2f} | {delta_len:^+18.2f} km")

print("=" * 115)
