# -*- coding: utf-8 -*-
"""
Execution of Fluvial Corridor Toolkit on Stage 3 Banklines
Runs:
1. RiverBankChangeAnalysis (500 m transect generation, baseline, and intersection points)
2. CustomPeriodChangeCalculator (NBM and EPR for 2014-2022 decadal migration)
3. BanklineMorphometricsCalculator (26 physical, hydrodynamic, and kinematic parameters)
"""

import os
import sys
import datetime
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.append(os.path.join(repo_root, "scripts"))

import RiverAnalysisTool
import CustomPeriodChangeCalculator
import BanklineMorphometrics

gdb = os.path.join(repo_root, "Ganga.gdb")
arcpy.env.workspace = gdb
arcpy.env.overwriteOutput = True

left_fc = os.path.join(gdb, "MultiTemporal_Left_Banks_Stage3")
right_fc = os.path.join(gdb, "MultiTemporal_Right_Banks_Stage3")
baseline_fc = os.path.join(gdb, "Ganga_Baseline_Stage3")
transects_fc = os.path.join(gdb, "Ganga_Transects_Stage3")
intersects_fc = os.path.join(gdb, "Ganga_Intersects_Stage3")
morphometrics_fc = os.path.join(gdb, "Ganga_Morphometrics_Stage3")

print("="*80)
print("STAGE 3 DOWNSTREAM EXECUTION: FLUVIAL CORRIDOR TOOLKIT")
print("="*80)

# STEP 1: RiverBankChangeAnalysis
print("\n>>> STEP 1: Running RiverBankChangeAnalysis (500m Transects)...")
RiverAnalysisTool.main(
    left_fc=left_fc,
    right_fc=right_fc,
    date_field="DSAS_date",
    spacing="500 Meters",
    output_baseline_fc=baseline_fc,
    output_fc=transects_fc,
    output_intersections_fc=intersects_fc
)

cnt_transects = int(arcpy.management.GetCount(transects_fc)[0])
cnt_intersects = int(arcpy.management.GetCount(intersects_fc)[0])
print(f"Step 1 Complete: Generated {cnt_transects} clean transects and {cnt_intersects} intersection points.")

# STEP 2: CustomPeriodChangeCalculator (2014 - 2022)
print("\n>>> STEP 2: Running CustomPeriodChangeCalculator (2014-10-27 to 2022-10-15)...")
CustomPeriodChangeCalculator.run_custom_period_calculation(
    transects_fc=transects_fc,
    intersects_fc=intersects_fc,
    baseline_fc=baseline_fc,
    date_field="DSAS_date",
    period_combinations=[(datetime.date(2014, 10, 27), datetime.date(2022, 10, 15))]
)
print("Step 2 Complete: Decadal change statistics appended to transects.")

# STEP 3: BanklineMorphometricsCalculator (26 parameters)
print("\n>>> STEP 3: Running BanklineMorphometricsCalculator (26 parameters)...")
BanklineMorphometrics.calculate_bankline_morphometrics(
    transects_fc=transects_fc,
    intersects_fc=intersects_fc,
    baseline_fc=baseline_fc,
    out_transects_fc=morphometrics_fc,
    date_field="DSAS_date"
)

cnt_morph = int(arcpy.management.GetCount(morphometrics_fc)[0])
fields = [f.name for f in arcpy.ListFields(morphometrics_fc)]
print(f"Step 3 Complete: Successfully generated {morphometrics_fc} with {cnt_morph} features and {len(fields)} fields.")
print("Fields summary:")
print(", ".join(fields[:15]) + " ... and " + str(len(fields)-15) + " more fields.")

# Add to River_Migration_Inspection.aprx
print("\n>>> STEP 4: Adding generated layers to River_Migration_Inspection.aprx...")
aprx_path = os.path.join(repo_root, "River_Migration_Inspection.aprx")
try:
    aprx = arcpy.mp.ArcGISProject(aprx_path)
    m = aprx.listMaps()[0]
    lyr_names = [l.name for l in m.listLayers()]
    for fc, alias in [(morphometrics_fc, "Ganga_Morphometrics_Stage3"), (baseline_fc, "Ganga_Baseline_Stage3")]:
        if alias not in lyr_names:
            m.addDataFromPath(fc)
            print(f"  - Added {alias} to map.")
    aprx.save()
    print("Project saved successfully.")
except Exception as e:
    print(f"APRX update notice: {e}")

print("\nALL STAGE 3 DOWNSTREAM RUNS COMPLETED SUCCESSFULLY!")
