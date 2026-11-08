# -*- coding: utf-8 -*-
"""
Generate Full-Corridor 2022 Orthogonal Transects (500m Spacing)
Runs Tool 1 across the entire 1,878 km Ganga River corridor (Rishikesh to Bangladesh border).
"""

import os
import sys
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.append(os.path.join(repo_root, "scripts"))

import RiverAnalysisTool

gdb = os.path.join(repo_root, "Ganga.gdb")
arcpy.env.workspace = gdb
arcpy.env.overwriteOutput = True

left_fc = os.path.join(gdb, "Ganga_2022_Left_Bank_Stage3")
right_fc = os.path.join(gdb, "Ganga_2022_Right_Bank_Stage3")
baseline_fc = os.path.join(gdb, "Ganga_2022_Baseline_Full_Corridor")
transects_fc = os.path.join(gdb, "Ganga_2022_Transects_Full_Corridor")
intersects_fc = os.path.join(gdb, "Ganga_2022_Intersects_Full_Corridor")

print("="*80)
print("GENERATING FULL-CORRIDOR 2022 ORTHOGONAL TRANSECTS (500m SPACING)")
print("="*80)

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
print(f"\nExecution Complete: Generated {cnt_transects} clean transects and {cnt_intersects} intersection points across full corridor!")

# Add to River_Migration_Inspection.aprx
aprx_path = os.path.join(repo_root, "River_Migration_Inspection.aprx")
try:
    aprx = arcpy.mp.ArcGISProject(aprx_path)
    m = aprx.listMaps()[0]
    lyr_names = [l.name for l in m.listLayers()]
    for fc, alias in [(transects_fc, "Ganga_2022_Transects_Full_Corridor"), (baseline_fc, "Ganga_2022_Baseline_Full_Corridor")]:
        if alias not in lyr_names:
            m.addDataFromPath(fc)
            print(f"  - Added {alias} to map.")
    aprx.save()
    print("Project saved successfully.")
except Exception as e:
    print(f"APRX update notice: {e}")
