# -*- coding: utf-8 -*-
"""
inspect_bridge_chords_and_fields.py

1. Checks fields on Annual_Left_Banks and Annual_Right_Banks (confirming Is_Synthetic and Gap_Length_m).
2. Adds Gap_Length_m if missing.
3. Finds and lists the 20 longest bridge chords (>= 500m) with locations and lengths.
"""

import os
import math
import arcpy

ganga_gdb = os.path.abspath("Ganga.gdb")
fc_lb = os.path.join(ganga_gdb, "Annual_Left_Banks")
fc_rb = os.path.join(ganga_gdb, "Annual_Right_Banks")

sr_geo = arcpy.SpatialReference(4326)

for fc in [fc_lb, fc_rb]:
    fields = [f.name for f in arcpy.ListFields(fc)]
    print(f"{os.path.basename(fc)} fields: {fields}")
    if "Gap_Length_m" not in fields:
        print(f"Adding Gap_Length_m field to {os.path.basename(fc)}...")
        arcpy.management.AddField(fc, "Gap_Length_m", "DOUBLE")
    if "Is_Synthetic" not in fields:
        print(f"Adding Is_Synthetic field to {os.path.basename(fc)}...")
        arcpy.management.AddField(fc, "Is_Synthetic", "SHORT")

# Find segments >= 500m
all_chords = []

for fc, bank in [(fc_lb, "Left"), (fc_rb, "Right")]:
    with arcpy.da.SearchCursor(fc, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            for part in geom:
                for i in range(len(part) - 1):
                    p1 = part[i]
                    p2 = part[i+1]
                    dist = math.hypot(p2.X - p1.X, p2.Y - p1.Y)
                    if dist >= 500.0:
                        mid_x = (p1.X + p2.X) / 2.0
                        mid_y = (p1.Y + p2.Y) / 2.0
                        pt_geo = arcpy.PointGeometry(arcpy.Point(mid_x, mid_y), geom.spatialReference).projectAs(sr_geo)
                        all_chords.append({
                            "bank": bank,
                            "oid": oid,
                            "length_m": dist,
                            "lon": pt_geo.firstPoint.X,
                            "lat": pt_geo.firstPoint.Y
                        })

print(f"\nTotal chords >= 500m found: {len(all_chords)}")
all_chords.sort(key=lambda c: c["length_m"], reverse=True)

print("\n" + "=" * 90)
print("TOP 20 LONGEST BRIDGE CHORDS (>= 500m)")
print("=" * 90)
print(f"{'Rank':<5} | {'Bank':<6} | {'Gap_Length_m':<14} | {'Longitude':<12} | {'Latitude':<12} | {'Geographic Location / Reach'}")
print("-" * 90)

for rank, c in enumerate(all_chords[:20], 1):
    lon = c["lon"]
    lat = c["lat"]
    
    # Identify location name from coordinates
    loc = "Ganga Mainstem"
    if 78.0 <= lon <= 78.5: loc = "Haridwar / Bhabar Reach (Braided Fan)"
    elif 78.5 <= lon <= 79.5: loc = "Narora Barrage / Bulandshahr"
    elif 79.5 <= lon <= 81.0: loc = "Farrukhabad - Kanpur Reach"
    elif 81.5 <= lon <= 82.2: loc = "Prayagraj Sangam / Sirsa Reach"
    elif 82.2 <= lon <= 83.2: loc = "Mirzapur - Chunar Reach"
    elif 83.2 <= lon <= 84.5: loc = "Zamania - Buxar Reach"
    elif 85.0 <= lon <= 85.6: loc = "Patna Gandhi Setu / Mega-Braid"
    elif 85.6 <= lon <= 86.2: loc = "Mokama Rajendra Setu / Barh Reach"
    elif 86.5 <= lon <= 87.5: loc = "Bhagalpur Vikramshila Setu Reach"
    elif 87.8 <= lon <= 88.3: loc = "Farakka Barrage Reach"
    
    print(f"{rank:<5} | {c['bank']:<6} | {c['length_m']:<14.1f} | {lon:<12.5f} | {lat:<12.5f} | {loc}")

print("=" * 90)
