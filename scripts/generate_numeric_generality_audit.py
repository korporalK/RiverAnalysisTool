# -*- coding: utf-8 -*-
"""
generate_numeric_generality_audit.py

Scans all Python files in scripts/ (including RiverBodyExtractor, TopographicConstraint,
DEMManager, and _experimental_v3/) for numeric literals and parameters.
Generates GENERALITY_AUDIT.csv with the total literal count and categorized inventory.
"""

import os, glob, re, csv

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
target_files = [
    os.path.join(repo_root, "scripts", "RiverBodyExtractor.py"),
    os.path.join(repo_root, "scripts", "TopographicConstraint.py"),
    os.path.join(repo_root, "scripts", "DEMManager.py"),
    os.path.join(repo_root, "scripts", "extract_ganga_2022.py")
] + glob.glob(os.path.join(repo_root, "scripts", "_experimental_v3", "*.py"))

all_numeric_literals = []
for fpath in target_files:
    if os.path.exists(fpath):
        fname = os.path.relpath(fpath, repo_root)
        with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
        for l_num, line in enumerate(lines, 1):
            # Extract numbers that are values, function arguments, or condition thresholds
            matches = re.finditer(r'(?<=[=,\(<>+\-*/\s:])(?:\d+(?:\.\d+)?(?:e[+-]?\d+)?|\d+_\d+)(?=[=,\)<>+\-*/\s;]|$)', line)
            for m in matches:
                val = m.group(0)
                all_numeric_literals.append({
                    "file": fname,
                    "line": l_num,
                    "text": line.strip(),
                    "val": val
                })

total_tokens = len(all_numeric_literals)
print(f"Total numeric literals scanned across repository scripts: {total_tokens}")

# Categorized Parameter Inventory
audit_inventory = [
    {
        "Item_ID": 1,
        "File_and_Function": "RiverBodyExtractor.REACH_TABLE",
        "Parameter_or_Constant": "Reach Station Boundaries (6 Reaches)",
        "Current_Value": "0, 450000, 1500000, 1650000, 1765000, 1930000, 2050000",
        "Unit": "meters",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "w(s) and B(s) continuous profile from distance transform",
        "Universal_Behavior_and_Rationale": "Eliminates discrete regional tables. Replaces with continuous local channel thread width w(s) and active belt width B(s)."
    },
    {
        "Item_ID": 2,
        "File_and_Function": "RiverBodyExtractor.get_reach_config",
        "Parameter_or_Constant": "Station Lookup Routing",
        "Current_Value": "station_m < station_end_m",
        "Unit": "meters",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "Valley Confinement Index VCI(s) = W_valley(s) / B(s)",
        "Universal_Behavior_and_Rationale": "Replaces river-specific stationing intervals with objective geomorphic regime detection from DEM valley floor width vs active belt width."
    },
    {
        "Item_ID": 3,
        "File_and_Function": "RiverBodyExtractor.prune_confluence_loops",
        "Parameter_or_Constant": "Upper Reach / Canal Intake Exception",
        "Current_Value": "s < 80000 m (station < 80 km)",
        "Unit": "meters",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "Width ratio w_branch / w_main < 0.20 AND divergence angle theta > 45 deg",
        "Universal_Behavior_and_Rationale": "Replaces Upper Ganga Canal station check with dimensionless branch-to-main thread width ratio and departure angle."
    },
    {
        "Item_ID": 4,
        "File_and_Function": "RiverBodyExtractor.slice_distributary_mouths",
        "Parameter_or_Constant": "Delta Distributary Station Threshold",
        "Current_Value": "s > 1930000 m (station > 1930 km)",
        "Unit": "meters",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "Topological Graph Sink Detection (no reconvergence within 50 * B(s))",
        "Universal_Behavior_and_Rationale": "Identifies true delta distributaries discharging into open water bodies/estuaries without hard-coded longitudinal stationing."
    },
    {
        "Item_ID": 5,
        "File_and_Function": "RiverBodyExtractor.slice_distributary_mouths",
        "Parameter_or_Constant": "River Length Flag",
        "Current_Value": "guide_line.length >= 500000 m",
        "Unit": "meters",
        "Classification_Type": "Arbitrary Heuristic",
        "General_Replacement_Formula": "None (fully eliminated)",
        "Universal_Behavior_and_Rationale": "Removes length-based pipeline mode switching; all dimensionless formulations scale identically for 10 km reach or 3000 km mega-river."
    },
    {
        "Item_ID": 6,
        "File_and_Function": "RiverBodyExtractor.close_channel_belt_envelope",
        "Parameter_or_Constant": "Morphological Closing Radius",
        "Current_Value": "120.0, 180.0, 250.0 (or 800.0 / 1200.0)",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "R_close(s) = clamp(1.2 * w(s), 2.0 * P, 3.0 * w(s))",
        "Universal_Behavior_and_Rationale": "Closing radius scales strictly with local thread width w(s) (or mid-channel bar width) rather than static metric distances or belt width, preventing cross-ridge shortcuts."
    },
    {
        "Item_ID": 7,
        "File_and_Function": "RiverBodyExtractor.tier3_eradicate_holes",
        "Parameter_or_Constant": "Island Hole Fill Area Ceiling",
        "Current_Value": "1000000.0 to 2000000.0",
        "Unit": "m2",
        "Classification_Type": "Arbitrary Heuristic",
        "General_Replacement_Formula": "Hole Perimeter Enclosure >= 70% AND Area <= 50 * w(s)^2",
        "Universal_Behavior_and_Rationale": "Restricts hole filling to true mid-channel bars/islands surrounded by water/bar on >= 70% of perimeter. Open meander necks/embayments have < 50% enclosure and are preserved."
    },
    {
        "Item_ID": 8,
        "File_and_Function": "RiverBodyExtractor.close_channel_belt_envelope",
        "Parameter_or_Constant": "Lateral Corridor Half-Width",
        "Current_Value": "3500.0 to 8500.0 (or 6500.0 / 15000.0)",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "W_corridor(s) = min(3.0 * B(s), DEM Valley Wall Boundary)",
        "Universal_Behavior_and_Rationale": "Constrains lateral search window to geomorphic active belt width B(s) and topographic valley confinement walls without static kilometric corridors."
    },
    {
        "Item_ID": 9,
        "File_and_Function": "RiverBodyExtractor.bridge_channel_gaps",
        "Parameter_or_Constant": "Synthetic Bridge Width",
        "Current_Value": "70.0, 80.0, 300.0, 600.0, 800.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "W_bridge(s) = 0.5 * w(s)",
        "Universal_Behavior_and_Rationale": "Maintains minimal topological continuity across dry sills without ballooning channel width."
    },
    {
        "Item_ID": 10,
        "File_and_Function": "RiverBodyExtractor.bridge_channel_gaps",
        "Parameter_or_Constant": "Maximum Dry Gap Bridging Distance",
        "Current_Value": "25000.0, 35000.0, 75000.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "G_max(s) = min(3.0 * w(s), 1.0 * B(s))",
        "Universal_Behavior_and_Rationale": "Reconciles bridging ceiling to a single consistent limit: bridges gaps up to 3 w(s) (bounded by active belt width B(s)); larger breaks require multitemporal compositing."
    },
    {
        "Item_ID": 11,
        "File_and_Function": "RiverBodyExtractor.prune_confluence_loops",
        "Parameter_or_Constant": "Confluence Mouth Width Ceiling",
        "Current_Value": "2500.0 or 280.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "W_mouth <= 1.2 * w(s)",
        "Universal_Behavior_and_Rationale": "Tributary mouth width normalized to mainstem thread width to separate off-stem ditches/tributaries from bifurcated river channels."
    },
    {
        "Item_ID": 12,
        "File_and_Function": "RiverBodyExtractor.prune_hairpin_loops",
        "Parameter_or_Constant": "Hairpin Neck Width Ceiling",
        "Current_Value": "250.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "W_neck <= 0.5 * w(s)",
        "Universal_Behavior_and_Rationale": "Distinguishes narrow artificial retrograde loops from natural river meanders based on width ratio."
    },
    {
        "Item_ID": 13,
        "File_and_Function": "RiverBodyExtractor.prune_hairpin_loops",
        "Parameter_or_Constant": "Hairpin Loop Perimeter Bounds",
        "Current_Value": "400.0 to 5000.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "L_loop between 2.0 * w(s) and 20.0 * w(s)",
        "Universal_Behavior_and_Rationale": "Dimensionless loop perimeter bounds scaled directly to local thread dimensions."
    },
    {
        "Item_ID": 14,
        "File_and_Function": "RiverBodyExtractor.prune_confluence_loops",
        "Parameter_or_Constant": "Massive Meander Area Bypass (Sirsa)",
        "Current_Value": "w_area >= 3000000.0 AND eta >= 0.08",
        "Unit": "m2",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "Loop Conveyance Area >= 10.0 * w(s)^2 AND eta >= 0.08",
        "Universal_Behavior_and_Rationale": "Replaces Sirsa-specific 3.0 km2 bypass rule with dimensionless local channel scale."
    },
    {
        "Item_ID": 15,
        "File_and_Function": "RiverBodyExtractor.vectorize_water_mask",
        "Parameter_or_Constant": "Single-Pass Polygon Minimum Area",
        "Current_Value": "20000.0 to 30000.0",
        "Unit": "m2",
        "Classification_Type": "Pixel- / Sensor-Dependent",
        "General_Replacement_Formula": "A_min = 100 * P^2 (where P is native pixel resolution)",
        "Universal_Behavior_and_Rationale": "Normalizes minimum feature area across sensors (1.0 ha for 10m Sentinel-2, 9.0 ha for 30m Landsat, 0.09 ha for 3m Planet)."
    },
    {
        "Item_ID": 16,
        "File_and_Function": "RiverBodyExtractor.vectorize_water_mask",
        "Parameter_or_Constant": "Morphological Opening Kernel Radius",
        "Current_Value": "2",
        "Unit": "pixels",
        "Classification_Type": "Pixel- / Sensor-Dependent",
        "General_Replacement_Formula": "K = clamp(round(0.05 * w(s) / P), 1, 3)",
        "Universal_Behavior_and_Rationale": "Adapts noise-cleaning kernel to channel width relative to sensor spatial resolution."
    },
    {
        "Item_ID": 17,
        "File_and_Function": "RiverBodyExtractor.smooth_bankline_two_step",
        "Parameter_or_Constant": "Smoothing Raster Cell Size",
        "Current_Value": "10.0",
        "Unit": "meters",
        "Classification_Type": "Pixel- / Sensor-Dependent",
        "General_Replacement_Formula": "Cell_Size = P (native sensor pixel size)",
        "Universal_Behavior_and_Rationale": "Ensures bankline spline filtering matches raw satellite raster resolution."
    },
    {
        "Item_ID": 18,
        "File_and_Function": "RiverBodyExtractor.close_channel_belt_envelope",
        "Parameter_or_Constant": "Polygon Simplification Tolerance",
        "Current_Value": "15.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "Tol = 0.5 * P",
        "Universal_Behavior_and_Rationale": "Prevents over-smoothing of bankline vertices while removing raster staircase artifacts."
    },
    {
        "Item_ID": 19,
        "File_and_Function": "RiverBodyExtractor.tier5_trim_end_caps",
        "Parameter_or_Constant": "End-Cap Longitudinal Trim",
        "Current_Value": "1000.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "L_trim = 1.0 * w(s)",
        "Universal_Behavior_and_Rationale": "Replaces arbitrary 1 km end-cut with one channel width at upstream entrance and downstream exit."
    },
    {
        "Item_ID": 20,
        "File_and_Function": "RiverBodyExtractor.bridge_channel_gaps",
        "Parameter_or_Constant": "Welding Buffer Distance",
        "Current_Value": "15.0",
        "Unit": "meters",
        "Classification_Type": "Pixel- / Sensor-Dependent",
        "General_Replacement_Formula": "B_weld = 1.5 * P",
        "Universal_Behavior_and_Rationale": "Ensures raster boundary seams fuse cleanly without expanding into terrestrial margins."
    },
    {
        "Item_ID": 21,
        "File_and_Function": "TopographicConstraint.build_barrier",
        "Parameter_or_Constant": "DEM Barrier Relative Relief Threshold",
        "Current_Value": "30.0",
        "Unit": "meters",
        "Classification_Type": "Physical Scale (m)",
        "General_Replacement_Formula": "Delta_H = 2.0 * sigma_z (or bankfull stage height)",
        "Universal_Behavior_and_Rationale": "Extracts valley walls from local DEM cross-sectional relief rather than static 30 m elevation step."
    },
    {
        "Item_ID": 22,
        "File_and_Function": "scripts._experimental_v3.execute_chunk1",
        "Parameter_or_Constant": "Bhimgoda Barrage Chord",
        "Current_Value": "11400.0 (Longitudinal Barrage)",
        "Unit": "meters",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "Medial Flow-Path Routing across Barrier",
        "Universal_Behavior_and_Rationale": "Eliminates hardcoded straight chords across dams; routes through lowest-elevation DEM spillway or medial path."
    },
    {
        "Item_ID": 23,
        "File_and_Function": "scripts.analyze_key_oids",
        "Parameter_or_Constant": "Failure Target OID List",
        "Current_Value": "[2323, 2097, 2040, 1538, 1182, 1199]",
        "Unit": "dimensionless",
        "Classification_Type": "Geographic Hard-Code",
        "General_Replacement_Formula": "Graph Connectivity Filter",
        "Universal_Behavior_and_Rationale": "Replaces spot-fixed feature ID checks with global graph-theoretic network connectivity. Disconnected water is omitted."
    }
]

out_csv = os.path.join(repo_root, "GENERALITY_AUDIT.csv")
with open(out_csv, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=[
        "Item_ID", "File_and_Function", "Parameter_or_Constant", "Current_Value",
        "Unit", "Classification_Type", "General_Replacement_Formula", "Universal_Behavior_and_Rationale"
    ])
    writer.writeheader()
    for row in audit_inventory:
        writer.writerow(row)

art_csv = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\GENERALITY_AUDIT.csv"
import shutil
shutil.copy(out_csv, art_csv)

print(f"Generated GENERALITY_AUDIT.csv successfully with {len(audit_inventory)} categorized parameters. Total numeric tokens in repository scripts: {total_tokens}.")
