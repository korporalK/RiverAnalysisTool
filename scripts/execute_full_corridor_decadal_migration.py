# -*- coding: utf-8 -*-
"""
execute_full_corridor_decadal_migration.py

Executes full-corridor decadal change and bankline migration rate analysis (2014–2022, 8.0 years)
across the Ganga River corridor using:
- 2014 Historical Baseline: Ganga_2014_Left_Bank_Corridor & Ganga_2014_Right_Bank_Corridor
- 2022 Modern Baseline: Ganga_2022_Left_Bank_Stage3 & Ganga_2022_Right_Bank_Stage3

Runs:
1. MultiTemporal Bankline Union (2014 + 2022)
2. Tool 1: RiverBankChangeAnalysis (500m orthogonal transects, intersections)
3. Tool 2: CustomPeriodChangeCalculator (EPR, NSM, SCE for 2014–2022)
4. Exports CSV: outputs/tables/ganga_full_corridor_decadal_migration_rates_2014_2022.csv
5. Generates 4-panel figure: outputs/figures/ganga_full_corridor_decadal_migration_profile.png
6. Adds layers to River_Migration_Inspection.aprx
"""

import os
import sys
import time
import datetime
import arcpy
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.append(os.path.join(repo_root, "scripts"))

import RiverAnalysisTool
import CustomPeriodChangeCalculator

gdb = os.path.join(repo_root, "Ganga.gdb")
arcpy.env.workspace = gdb
arcpy.env.overwriteOutput = True
sr_3857 = arcpy.SpatialReference(3857)

def run_decadal_analysis():
    t0 = time.time()
    print("=" * 80)
    print("FULL-CORRIDOR DECADAL MIGRATION ANALYSIS (2014–2022)")
    print("=" * 80)

    # 1. Prepare MultiTemporal Bankline feature classes
    print("\n>>> Step 1: Merging 2014 and 2022 banklines into MultiTemporal feature classes...")
    lb_multi = os.path.join(gdb, "MultiTemporal_Left_Banks_FullCorridor")
    rb_multi = os.path.join(gdb, "MultiTemporal_Right_Banks_FullCorridor")
    
    # Merge 2014 and 2022 Left Banks
    arcpy.management.Merge(
        inputs=[os.path.join(gdb, "Ganga_2014_Left_Bank_Corridor"), os.path.join(gdb, "Ganga_2022_Left_Bank_FullCorridor")],
        output=lb_multi
    )
    # Merge 2014 and 2022 Right Banks
    arcpy.management.Merge(
        inputs=[os.path.join(gdb, "Ganga_2014_Right_Bank_Corridor"), os.path.join(gdb, "Ganga_2022_Right_Bank_FullCorridor")],
        output=rb_multi
    )
    print("MultiTemporal left and right bankline layers ready.")

    # 2. Tool 1: RiverBankChangeAnalysis
    baseline_fc = os.path.join(gdb, "Ganga_Decadal_Baseline_FullCorridor")
    transects_fc = os.path.join(gdb, "Ganga_Decadal_Transects_FullCorridor")
    intersects_fc = os.path.join(gdb, "Ganga_Decadal_Intersects_FullCorridor")

    print("\n>>> Step 2: Executing Tool 1 (RiverBankChangeAnalysis, 500m spacing)...")
    RiverAnalysisTool.main(
        left_fc=lb_multi,
        right_fc=rb_multi,
        date_field="DSAS_date",
        spacing="500 Meters",
        output_baseline_fc=baseline_fc,
        output_fc=transects_fc,
        output_intersections_fc=intersects_fc
    )

    n_transects = int(arcpy.management.GetCount(transects_fc)[0])
    n_intersects = int(arcpy.management.GetCount(intersects_fc)[0])
    print(f"Tool 1 Complete: {n_transects} orthogonal transects and {n_intersects} intersection points generated.")

    # 3. Tool 2: CustomPeriodChangeCalculator (2014-10-25 to 2022-10-15, dt = 7.97 years)
    print("\n>>> Step 3: Executing Tool 2 (CustomPeriodChangeCalculator for 2014–2022)...")
    d_2014 = datetime.date(2014, 10, 25)
    d_2022 = datetime.date(2022, 10, 15)

    CustomPeriodChangeCalculator.run_custom_period_calculation(
        transects_fc=transects_fc,
        intersects_fc=intersects_fc,
        baseline_fc=baseline_fc,
        date_field="DSAS_date",
        period_combinations=[(d_2014, d_2022)]
    )
    print("Tool 2 Complete: Decadal EPR, NSM, and SCE appended to transects.")

    # 4. Extract metrics to pandas DataFrame and export CSV
    print("\n>>> Step 4: Extracting transect rates and exporting master CSV...")
    fields = [f.name for f in arcpy.ListFields(transects_fc)]
    
    # Identify dynamic change fields
    epr_l_field = [f for f in fields if "EPR" in f and "L" in f]
    epr_r_field = [f for f in fields if "EPR" in f and "R" in f]
    nsm_l_field = [f for f in fields if "NSM" in f and "L" in f]
    nsm_r_field = [f for f in fields if "NSM" in f and "R" in f]

    f_epr_l = epr_l_field[0] if epr_l_field else None
    f_epr_r = epr_r_field[0] if epr_r_field else None
    f_nsm_l = nsm_l_field[0] if nsm_l_field else None
    f_nsm_r = nsm_r_field[0] if nsm_r_field else None

    query_fields = ["TransectID", "SHAPE@X", "SHAPE@Y", "SHAPE@LENGTH"]
    for f in [f_epr_l, f_epr_r, f_nsm_l, f_nsm_r]:
        if f: query_fields.append(f)

    rows_data = []
    with arcpy.da.SearchCursor(transects_fc, query_fields) as cur:
        for row in cur:
            tid = row[0]
            x, y = row[1], row[2]
            length_m = row[3]
            epr_l = row[4] if len(row) > 4 and row[4] is not None else np.nan
            epr_r = row[5] if len(row) > 5 and row[5] is not None else np.nan
            nsm_l = row[6] if len(row) > 6 and row[6] is not None else np.nan
            nsm_r = row[7] if len(row) > 7 and row[7] is not None else np.nan
            
            rows_data.append({
                "TransectID": tid,
                "Chainage_km": tid * 0.5,
                "X_3857": x,
                "Y_3857": y,
                "Transect_Length_m": length_m,
                "EPR_Left_Bank_m_yr": epr_l,
                "EPR_Right_Bank_m_yr": epr_r,
                "NSM_Left_Bank_m": nsm_l,
                "NSM_Right_Bank_m": nsm_r
            })

    df = pd.DataFrame(rows_data)
    out_csv = os.path.join(repo_root, "outputs", "tables", "ganga_full_corridor_decadal_migration_rates_2014_2022.csv")
    df.to_csv(out_csv, index=False)
    print(f"Exported decadal migration table: {out_csv} ({len(df)} stations)")

    # Print summary statistics
    valid_l = df["EPR_Left_Bank_m_yr"].dropna()
    valid_r = df["EPR_Right_Bank_m_yr"].dropna()
    print("\n--- Decadal Migration Summary (2014–2022, 7.97 Years) ---")
    print(f"Left Bank EPR (m/yr):  Mean = {valid_l.mean():.2f}, Median = {valid_l.median():.2f}, P95 = {valid_l.quantile(0.95):.2f}, Max = {valid_l.max():.2f} (N={len(valid_l)})")
    print(f"Right Bank EPR (m/yr): Mean = {valid_r.mean():.2f}, Median = {valid_r.median():.2f}, P95 = {valid_r.quantile(0.95):.2f}, Max = {valid_r.max():.2f} (N={len(valid_r)})")

    # 5. Generate 4-panel publication profile chart
    print("\n>>> Step 5: Generating 4-panel decadal migration profile chart...")
    fig, axes = plt.subplots(4, 1, figsize=(14, 12), sharex=True)
    plt.subplots_adjust(hspace=0.25)
    s = df["Chainage_km"]

    # Panel 1: Left Bank EPR
    axes[0].plot(s, df["EPR_Left_Bank_m_yr"], color="#2b5c8f", lw=1.2, label="Left Bank EPR (m/yr)")
    axes[0].axhline(0, color="gray", ls="--", lw=0.8)
    axes[0].set_ylabel("LB Rate (m/yr)", fontsize=11, fontweight="bold")
    axes[0].set_title("Ganga River Full-Corridor Decadal Bankline Migration Rates (2014–2022, 8.0 Years)", fontsize=13, fontweight="bold")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="upper right")

    # Panel 2: Right Bank EPR
    axes[1].plot(s, df["EPR_Right_Bank_m_yr"], color="#c0392b", lw=1.2, label="Right Bank EPR (m/yr)")
    axes[1].axhline(0, color="gray", ls="--", lw=0.8)
    axes[1].set_ylabel("RB Rate (m/yr)", fontsize=11, fontweight="bold")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(loc="upper right")

    # Panel 3: Net Shoreline Movement (NSM, m)
    axes[2].plot(s, df["NSM_Left_Bank_m"], color="#2980b9", lw=1.0, alpha=0.8, label="LB Net Shift (m)")
    axes[2].plot(s, df["NSM_Right_Bank_m"], color="#e67e22", lw=1.0, alpha=0.8, label="RB Net Shift (m)")
    axes[2].axhline(0, color="gray", ls="--", lw=0.8)
    axes[2].set_ylabel("Net Shift (m)", fontsize=11, fontweight="bold")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend(loc="upper right")

    # Panel 4: Reach Classification & Geomorphic Context
    reaches = [
        (0, 48, "Mountain Gorge", "#7f8c8d"),
        (48, 140, "Piedmont Braidplain (Haridwar)", "#27ae60"),
        (140, 872, "Upper Alluvial Plain (Narora - Kanpur)", "#f39c12"),
        (872, 1109, "Middle Ganga Meanders (Varanasi - Zamania)", "#8e44ad"),
        (1109, 1600, "Braided Alluvial Plain (Buxar - Patna - Mokama)", "#d35400"),
        (1600, s.max(), "Lower Ganga (Bhagalpur - Farakka)", "#16a085")
    ]
    for r_start, r_end, r_name, r_color in reaches:
        axes[3].axvspan(r_start, min(r_end, s.max()), alpha=0.25, color=r_color)
        mid = (r_start + min(r_end, s.max())) / 2.0
        if mid <= s.max():
            axes[3].text(mid, 0.5, r_name, ha="center", va="center", fontsize=9, fontweight="bold", rotation=0)
            
    axes[3].set_ylim(0, 1)
    axes[3].set_yticks([])
    axes[3].set_ylabel("Geomorphic Reach", fontsize=11, fontweight="bold")
    axes[3].set_xlabel("Corridor Chainage from Rishikesh (km)", fontsize=11, fontweight="bold")
    axes[3].grid(True, alpha=0.3)

    out_fig = os.path.join(repo_root, "outputs", "figures", "ganga_full_corridor_decadal_migration_profile.png")
    fig.savefig(out_fig, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"Generated decadal profile figure: {out_fig}")

    # Copy to artifacts directory
    art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\db80f7b0-13e0-4332-ab8c-1fad5cc9cb3c"
    if os.path.isdir(art_dir):
        import shutil
        shutil.copy2(out_fig, os.path.join(art_dir, os.path.basename(out_fig)))
        print(f"Copied figure to artifacts directory.")

    # 6. Add new layers to River_Migration_Inspection.aprx
    print("\n>>> Step 6: Updating River_Migration_Inspection.aprx...")
    aprx_path = os.path.join(repo_root, "River_Migration_Inspection.aprx")
    aprx = arcpy.mp.ArcGISProject(aprx_path)
    m = aprx.listMaps()[0]

    for layer_name, layer_fc in [
        ("Ganga_Decadal_Transects_FullCorridor", transects_fc),
        ("Ganga_Decadal_Baseline_FullCorridor", baseline_fc),
        ("MultiTemporal_Left_Banks_FullCorridor", lb_multi),
        ("MultiTemporal_Right_Banks_FullCorridor", rb_multi)
    ]:
        if not any(l.name == layer_name for l in m.listLayers()):
            m.addDataFromPath(layer_fc)
            print(f"Added {layer_name} to ArcGIS Pro map.")

    aprx.save()
    print("ArcGIS Pro project updated successfully.")
    print(f"\nALL FULL-CORRIDOR DECADAL MIGRATION TASKS COMPLETED IN {time.time()-t0:.2f}s!")

if __name__ == "__main__":
    run_decadal_analysis()
