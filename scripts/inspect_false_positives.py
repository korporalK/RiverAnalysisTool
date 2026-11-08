# -*- coding: utf-8 -*-
import csv
import os
import arcpy

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
csv_path = os.path.join(repo_root, "scripts", "stratified_validation_sample_results.csv")
ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
fc_classified = os.path.join(ganga_gdb, "Ganga_2022_Classified_Water_Features")

fps = []
with open(csv_path, "r", encoding="utf-8") as f:
    reader = csv.DictReader(f)
    for row in reader:
        if row["Predicted_Class"] == "ARTIFICIAL" and row["Ground_Truth_Label"] == "FLUVIAL_RIVER":
            fps.append(row)

print(f"Total False Positives in Sample: {len(fps)}")

# Get full details from classified layer
fp_oids = [int(r["Orig_Feature_ID"]) for r in fps]

oid_details = {}
with arcpy.da.SearchCursor(fc_classified, ["Orig_Feature_ID", "Area_ha", "Mean_Width_m", "Max_Width_m", "Sinuosity", "Dist_Centerline_m", "Rule_Description"]) as cur:
    for oid, a_ha, w_m, max_w, sin, d_m, desc in cur:
        if oid in fp_oids:
            oid_details[oid] = {
                "area_ha": a_ha,
                "mean_width_m": w_m,
                "max_width_m": max_w,
                "sinuosity": sin,
                "dist_m": d_m,
                "desc": desc
            }

total_fp_area = 0.0
print("-" * 120)
print(f"{'OID':<6} | {'Area (ha)':<10} | {'Dist (m)':<10} | {'Mean W':<8} | {'Sin':<6} | {'Canal Proofs & Description'}")
print("-" * 120)
for r in fps:
    oid = int(r["Orig_Feature_ID"])
    det = oid_details.get(oid, {})
    area = float(r["Area_ha"])
    total_fp_area += area
    print(f"{oid:<6} | {area:<10.2f} | {float(r['Dist_to_Axis_m']):<10.1f} | {det.get('mean_width_m', 0.0):<8.1f} | {det.get('sinuosity', 1.0):<6.2f} | {det.get('desc', '')}")

print("-" * 120)
print(f"Total FP Area in Sample: {total_fp_area:.2f} ha ({total_fp_area/100:.3f} km2)")

# Calculate total area of all 40 sampled ARTIFICIAL
total_art_sample_area = 0.0
with open(csv_path, "r", encoding="utf-8") as f:
    reader = csv.DictReader(f)
    for row in reader:
        if row["Predicted_Class"] == "ARTIFICIAL":
            total_art_sample_area += float(row["Area_ha"])

area_weighted_fpr = (total_fp_area / total_art_sample_area) * 100.0 if total_art_sample_area > 0 else 0.0
print(f"Total Sampled ARTIFICIAL Area: {total_art_sample_area:.2f} ha")
print(f"Area-Weighted False Positive Rate: {area_weighted_fpr:.2f}%")
