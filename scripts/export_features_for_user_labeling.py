# -*- coding: utf-8 -*-
"""
export_features_for_user_labeling.py

Exports:
1. exported_artificial_features.csv (214 features sorted by area descending)
2. exported_uncertain_features.csv (460 features sorted by area descending)

Fields:
- OID
- Area_ha
- Area_m2
- Mean_Width_m
- Max_Width_m
- Axis_Length_m
- Straightness
- Sinuosity
- Dist_Centerline_m
- Dist_Active_Belt_m
- Proofs_Fired
- Reason_Code
- Description
"""

import os
import csv
import arcpy
from shapely.geometry import shape

ganga_gdb = os.path.abspath("Ganga.gdb")
fc_classified = os.path.join(ganga_gdb, "Ganga_2022_Classified_Water_Features")
fc_belt = os.path.join(ganga_gdb, "Active_Channel_Belt_Data_Derived")

with arcpy.da.SearchCursor(fc_belt, ["SHAPE@"]) as cur:
    belt = shape(next(cur)[0].__geo_interface__)

art_rows = []
unc_rows = []

fields = [
    "Orig_Feature_ID", "CLASS", "SCORE", "REASON_CODE", "Rule_Description",
    "Area_m2", "Area_ha", "Mean_Width_m", "Max_Width_m", "Sinuosity", "Dist_Centerline_m", "SHAPE@"
]

with arcpy.da.SearchCursor(fc_classified, fields) as cur:
    for oid, c, score, rcode, rdesc, a_m2, a_ha, w_m, max_w, sin, d_m, shp in cur:
        g = shape(shp.__geo_interface__)
        d_belt = belt.distance(g)
        
        # Calculate axis length & straightness
        poly_len = g.length
        axis_len = max_w * 2.0 # approximate or from coordinates
        coords = list(g.exterior.coords) if hasattr(g, "exterior") else []
        if len(coords) >= 4:
            p0 = coords[0]
            p_far = max(coords, key=lambda pt: ((pt[0]-p0[0])**2 + (pt[1]-p0[1])**2)**0.5)
            eucl = ((p_far[0]-p0[0])**2 + (p_far[1]-p0[1])**2)**0.5
            straightness = round(eucl / max(1.0, poly_len / 2.0), 3)
            axis_len = round(poly_len / 2.0, 1)
        else:
            straightness = 1.0
            axis_len = round(poly_len / 2.0, 1)
            
        row_dict = {
            "Orig_Feature_ID": oid,
            "Area_ha": round(a_ha, 2),
            "Area_m2": round(a_m2, 1),
            "Mean_Width_m": round(w_m, 1),
            "Max_Width_m": round(max_w, 1),
            "Axis_Length_m": axis_len,
            "Straightness": straightness,
            "Sinuosity": round(sin, 2),
            "Dist_Centerline_m": round(d_m, 1),
            "Dist_Active_Belt_m": round(d_belt, 1),
            "Score": round(score, 2),
            "Reason_Code": rcode,
            "Proofs_Fired": rdesc
        }
        
        if c == "ARTIFICIAL":
            art_rows.append(row_dict)
        elif c == "UNCERTAIN":
            unc_rows.append(row_dict)

art_rows.sort(key=lambda x: x["Area_ha"], reverse=True)
unc_rows.sort(key=lambda x: x["Area_ha"], reverse=True)

out_dir = os.path.dirname(os.path.abspath(__file__))
art_csv = os.path.join(out_dir, "exported_artificial_features.csv")
unc_csv = os.path.join(out_dir, "exported_uncertain_features.csv")

fieldnames = [
    "Orig_Feature_ID", "Area_ha", "Area_m2", "Mean_Width_m", "Max_Width_m",
    "Axis_Length_m", "Straightness", "Sinuosity", "Dist_Centerline_m",
    "Dist_Active_Belt_m", "Score", "Reason_Code", "Proofs_Fired"
]

with open(art_csv, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(art_rows)

with open(unc_csv, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(unc_rows)

print(f"Exported {len(art_rows)} ARTIFICIAL features to: {art_csv}")
print(f"Exported {len(unc_rows)} UNCERTAIN features to: {unc_csv}")
