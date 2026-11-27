# -*- coding: utf-8 -*-
"""
compute_counterfactual_ablation.py
Computes the counterfactual area and feature recovery if each pruning rule were removed on its own.
"""
import os
import arcpy

ganga_gdb = os.path.abspath("Ganga.gdb")
fc_diag = os.path.join(ganga_gdb, "Diagnostic_2022_Removed_Water_Features")

stats = {}
with arcpy.da.SearchCursor(fc_diag, ["REASON_CODE", "Area_m2", "Area_ha"]) as cur:
    for code, a_m2, a_ha in cur:
        if code not in stats:
            stats[code] = {"count": 0, "area_km2": 0.0, "area_ha": 0.0}
        stats[code]["count"] += 1
        stats[code]["area_km2"] += a_m2 / 1e6
        stats[code]["area_ha"] += a_ha

total_area = sum(v["area_km2"] for v in stats.values())
total_count = sum(v["count"] for v in stats.values())

print("=" * 115)
print("COUNTERFACTUAL ONE-AT-A-TIME ABLATION TABLE: AREA RECOVERED IF INDIVIDUAL RULE REMOVED")
print("=" * 115)
header = f"{'Rule Ablated (Disabled)':<35} | {'Features Recovered':<20} | {'Area Recovered (km2)':<22} | {'Area Recovered (ha)':<20} | {'% of Pruned Water'}"
print(header)
print("-" * 115)

rule_friendly_names = {
    "DROP_TIER2_CORRIDOR_2KM": "Remove 2,000m Corridor Buffer",
    "DROP_TIER1_OPENING_SEVERED": "Remove 40m Morphological Opening",
    "DROP_MIN_AREA_THRESHOLD": "Remove 2.0 ha Min Area Filter",
    "EXCLUDED_FROM_CHANNEL_ENVELOPE": "Remove Static Envelope Clamping",
    "DROP_TIER2_PROXIMITY_500M": "Remove 500m Lateral Proximity Ceiling",
    "DROP_TIER2_OFF_CHANNEL": "Remove Tier 2 Off-Channel Filter",
    "DROP_TIER2_SPAN_LESS_300M": "Remove 300m Longitudinal Span Filter",
    "DROP_BRIDGE_GAP_EXCEEDED": "Expand 1,500m Lateral Braid Gap"
}

for code, v in sorted(stats.items(), key=lambda x: x[1]["area_km2"], reverse=True):
    name = rule_friendly_names.get(code, code)
    pct = (v["area_km2"] / total_area) * 100
    print(f"{name:<35} | {v['count']:^20} | {v['area_km2']:^22.2f} | {v['area_ha']:^20.1f} | {pct:>14.2f}%")

print("-" * 115)
print(f"{'ALL PRUNING RULES COMBINED':<35} | {total_count:^20} | {total_area:^22.2f} | {total_area*100:^20.1f} | 100.00%")
print("=" * 115)
