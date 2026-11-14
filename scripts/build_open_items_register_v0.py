import os
import csv

WORKSPACE_DIR = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
OUT_TABLES_DIR = os.path.join(WORKSPACE_DIR, "outputs", "tables")
ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"

os.makedirs(OUT_TABLES_DIR, exist_ok=True)

open_items = [
    {
        "ID": "OI-01",
        "Area": "Corridor Coverage Gaps & Missing Masks",
        "What_We_Do_Not_Yet_Know": (
            "10-band Sentinel-2 water/vegetation/bare-bar masks and 3-band DEM/slope/HAND rasters exist on disk ONLY for 5 test rectangles "
            "(gorge_test, piedmont_test, zamania_test, patna_wide, patna_test). Two corridor gaps have zero 2022 bankline extraction: "
            "(1) Bijnor gap: Stn 113.19-193.67 km ground LB (80.48 km; reported as 143.7-193.7 km on Web Mercator scale prior to v1.8 Rawasan cut) "
            "and Stn 117.39-194.33 km ground RB (76.94 km); (2) Downstream Munger-Farakka gap: Stn 1539.79-1770.80 km ground LB (231.01 km) "
            "and Stn 1540.39-1770.80 km ground RB (230.41 km). Middle reaches (Stn 193.67-1539.79 km) have Stage3 vectors but lack local 10-band S2 mask rasters outside Zamania/Patna."
        ),
        "Evidence_Needed": (
            "Export 7 Ganga Sentinel-2 + DEM/HAND rectangles from Google Earth Engine covering Bijnor gap (113-194 km), "
            "middle reaches (194-1540 km), and Munger-Farakka gap (1540-1770.8 km), then run active-belt + streamline bankline extraction."
        ),
        "Owner": "me / you",
        "Blocking": "YES",
        "Status": "OPEN (0% of gap rasters on disk; temporarily shown as Oct15_fill / NONE in CurrentBest_v0)"
    },
    {
        "ID": "OI-02",
        "Area": "Pending User Ground-Truth Labels",
        "What_We_Do_Not_Yet_Know": (
            "Ground-truth keep/sever labels have NOT been confirmed by the user for 6 candidate features in the master table: "
            "(1) Kannauj hook/chute, (2) Budaun macro-meander, (3) Kannauj macro-meander, (4) Kanpur-north loop, "
            "(5) Mirzapur Left Bank 18.45 km loop, and (6) Munger-north loop. Previous reports (v1.4-v1.6) invented labels without user confirmation."
        ),
        "Evidence_Needed": (
            "Explicit user decision ('Flagged Defect [Sever]' vs 'Mandatory Keep [Preserve]') for each of the 6 unlabelled features before computing any confusion matrix."
        ),
        "Owner": "me",
        "Blocking": "YES",
        "Status": "OPEN (Marked UNLABELLED; excluded from confusion matrix)"
    },
    {
        "ID": "OI-03",
        "Area": "Phase 2a Upstream Left-Bank Over-Cut Check (Chandi / Rawasan)",
        "What_We_Do_Not_Yet_Know": (
            "Whether Upstream_v1_8 over-cut the Left Bank across the Chandi / Rawasan braidplain (Stn 52-66 km ground) when severing the "
            "32.7 km Rawasan fan wash and 27.0 km Chandi loop, and whether the remaining right-bank Song/Suswa terrace asymmetry in Upstream_v1_8 is acceptable."
        ),
        "Evidence_Needed": (
            "User visual inspection of Zoom 2 (Haridwar / Bhimgoda) and Zoom 3 (Bijnor transition) on Sentinel-2 / World Imagery."
        ),
        "Owner": "me",
        "Blocking": "YES",
        "Status": "OPEN (Awaiting user visual check of Upstream_v1_8)"
    },
    {
        "ID": "OI-04",
        "Area": "Chapra Omega Boundary Flip & Automatic w_branch Measurement",
        "What_We_Do_Not_Yet_Know": (
            "At Case 2 (Chapra-Revelganj LB), arithmetic w_branch / w_th = 450.7 / 1768.4 = 0.2549 (> 0.25 threshold, which flips decision to KEEP), "
            "whereas v1.6-v1.7 hardcoded 0.2305 and v1.8 changed w_branch to 325.0 m without a mask raster on disk at Chapra (84.63E is outside patna_wide [84.82E-85.30E]). "
            "True wetted branch width w_branch from a 2022 water mask at Chapra, Danapur, Mirzapur, and Budaun is UNKNOWN until measured from actual water mask rasters."
        ),
        "Evidence_Needed": (
            "Export 2022 water mask rasters covering all 12 master-table features and run an automated script measuring median wetted width orthogonal to the branch centerline inside each loop."
        ),
        "Owner": "you",
        "Blocking": "YES",
        "Status": "OPEN (Chapra w_branch on disk is UNKNOWN — no local S2 raster at 84.63E)"
    },
    {
        "ID": "OI-05",
        "Area": "Neck & Mouth-Chord Vertex Pair Reconciliation",
        "What_We_Do_Not_Yet_Know": (
            "In v1.5-v1.8, reported neck lengths shifted drastically across versions (e.g., Case 1 Mirzapur-Sirsa RB: 241 m -> 4,104 m -> 5,135 m; "
            "Kanpur: 674 m -> 2,506 m; Budaun: 110 m -> 452 m -> 797 m) because scripts mixed narrowest inner-pinch vertex pairs with outer inflection-mouth pairs "
            "and hardcoded dictionary overrides instead of cutting the actual Stage 3 geometry. A single deterministic mouth-chord vertex definition (and verified chord - L net length change on saved GDB features) is not yet applied."
        ),
        "Evidence_Needed": (
            "Define a single algorithmic vertex-pair selector (minimum-distance pinch vs curvature-inflection mouth), run it on Ganga_2022_*_Stage3 (OID 1), and verify that L_after - L_before == chord_UTM - L_loop_UTM for every cut."
        ),
        "Owner": "you",
        "Blocking": "YES",
        "Status": "OPEN (No cuts have been saved to Stage4 GDB layers yet)"
    },
    {
        "ID": "OI-06",
        "Area": "Exact Geometric Definition of d_max, P95, and Share > 0.25w",
        "What_We_Do_Not_Yet_Know": (
            "In v1.5-v1.7, QA tables faked d_max/w as L/w and P95 as 0.82*d_max. When measured from geometry in v1.7-v1.8, two distinct definitions were conflated: "
            "(a) Euclidean distance from each bank vertex to the boundary of the reference active-channel belt polygon, vs "
            "(b) Orthogonal excursion distance from the mouth-chord baseline into the severed loop. Furthermore, reference active-belt polygons only exist where mask rasters exist."
        ),
        "Evidence_Needed": (
            "Confirm whether QA excursion metrics (d_max, P95, Share > 0.25w) should be measured against the Stage 3 active-belt mask boundary (post-cut) or relative to a user-approved reference polygon."
        ),
        "Owner": "me / you",
        "Blocking": "NO",
        "Status": "OPEN (Requires agreement on reference boundary definition)"
    },
    {
        "ID": "OI-07",
        "Area": "Stage4_v1_8 Layer Extent (Non-Existent on Disk)",
        "What_We_Do_Not_Yet_Know": (
            "Previous reports (v1.8) claimed Stage4_v1_8 was a 'window-only' layer in Ganga_Current_Banklines.gdb. Direct inspection of all 6 GDBs on disk proves "
            "that NO Stage4_v1_8 feature class exists anywhere on disk (0.00 km). In v1.8, Case 1 was spliced transiently in a Python list for plotting only, "
            "and Cases 2-4 were plotted by swapping OID 1 (Stage 3 with loops) and OID 2 (MultiTemporal with cuts)."
        ),
        "Evidence_Needed": (
            "Once mouth-chord vertex pairs and Omega values are finalized (OI-04, OI-05), write the actual remediated banklines to persistent feature classes in Ganga_Current_Banklines.gdb."
        ),
        "Owner": "you",
        "Blocking": "YES",
        "Status": "OPEN (Verified: Stage4_v1_8 = 0.00 km on disk)"
    },
    {
        "ID": "OI-08",
        "Area": "Corridor-Wide Candidate Scan Window Cap (350-Vertex Limit)",
        "What_We_Do_Not_Yet_Know": (
            "The corridor-wide candidate detector in v1.6-v1.8 used a sliding window of j in [i+15, i+350]. Because Stage 3 vertices are spaced ~25-35 m apart, "
            "a 350-vertex window caps detectable loop perimeter L at ~9-11 km and misses macro-loops with L > 11 km (such as the 13.53 km Mirzapur-Sirsa RB loop and 18.45 km Mirzapur LB loop, which were appended manually in scripts). "
            "Thus, the true count of macro-defects with L > 11 km across the unreviewed 1,346 km of Stage 3 is UNKNOWN."
        ),
        "Evidence_Needed": (
            "Replace vertex-index windowing with arc-length station windowing up to L_max = 15 * B(s) (or ~35 km ground arc length) using a spatial index (STRtree) and run across the full corridor."
        ),
        "Owner": "you",
        "Blocking": "YES",
        "Status": "OPEN (Full-corridor scan for L > 11 km loops is incomplete)"
    },
    {
        "ID": "OI-09",
        "Area": "Threshold Calibration & Leave-One-River-Out Cross-Validation",
        "What_We_Do_Not_Yet_Know": (
            "The sever/keep thresholds (rejoin <= 4*B, Omega <= 0.25, eta < 0.15) were hand-tuned on 12 Ganga features (only 6 of which had user labels) "
            "and have never been calibrated or cross-validated via Leave-One-River-Out (LORO) across independent river morphologies."
        ),
        "Evidence_Needed": (
            "Assemble labeled defect/keep sets across 5 non-Ganga rivers + user-labeled Ganga reaches and run LORO cross-validation to determine optimal (k_rejoin, Omega_crit, eta_crit) and out-of-sample error."
        ),
        "Owner": "you",
        "Blocking": "NO",
        "Status": "OPEN (0 external rivers tested)"
    },
    {
        "ID": "OI-10",
        "Area": "Other-Rivers Test Set & Earth Engine Exports",
        "What_We_Do_Not_Yet_Know": (
            "Universal pipeline specifications list 5 external rivers (Columbia Gorge, Brahmaputra, Ucayali, Tagliamento, Yukon), "
            "but ZERO rasters or vectors for any non-Ganga river exist on disk."
        ),
        "Evidence_Needed": (
            "Run GEE exports for the 5 external benchmark reaches (see gee_rectangles_needed.csv) and execute the pipeline unaltered on each."
        ),
        "Owner": "me / you",
        "Blocking": "NO",
        "Status": "OPEN (UNKNOWN performance on non-Ganga rivers)"
    },
    {
        "ID": "OI-11",
        "Area": "User-Digitized Reference-Line Accuracy Test (5-10 km)",
        "What_We_Do_Not_Yet_Know": (
            "No independent human-digitized ground-truth bankline (5-10 km reach digitized directly on 10 m Sentinel-2 imagery by the user) "
            "exists on disk; all prior QA tables measured deviation against the pipeline's own intermediate polygons."
        ),
        "Evidence_Needed": (
            "User digitizes 5-10 km of left and right banklines across 1-2 representative reaches (or provides a shapefile/feature class), and agent computes true d_mean, P95, and d_max against it."
        ),
        "Owner": "me",
        "Blocking": "NO",
        "Status": "OPEN (Awaiting user-digitized reference line)"
    },
    {
        "ID": "OI-12",
        "Area": "Mask Recipe Consistency Across Sensors & Years",
        "What_We_Do_Not_Yet_Know": (
            "Whether the bounded-Otsu spectral thresholds (MNDWI, NDVI, BSI) in RiverInputExport_v3.js and adaptive local-quantile thresholds produce "
            "consistent active-channel belt boundaries across Landsat 5/7/8 (30 m, 1990-2015) vs Sentinel-2 (10 m, 2016-2025) and across post-monsoon stage variations."
        ),
        "Evidence_Needed": (
            "Compare extracted active-belt widths B(s) and bankline positions on a simultaneous 2022 Landsat-8/9 vs Sentinel-2 overlap reach."
        ),
        "Owner": "you",
        "Blocking": "NO",
        "Status": "OPEN (Untested across sensors/years)"
    },
    {
        "ID": "OI-13",
        "Area": "DEM / Hydraulics Calibration & Noise Floor",
        "What_We_Do_Not_Yet_Know": (
            "Phase 2a scripts used uncalibrated power-law depth placeholders (h = 0.34*w^0.40 in v1.6 vs h = 0.031*w^0.80 in v1.8) to set HAND flood-terrace cutoffs, "
            "and SRTM/Copernicus 30 m DEM has a ~2.9 deg slope noise floor over flat alluvial sandbars that creates false terrace breaks."
        ),
        "Evidence_Needed": (
            "Replace uncalibrated hydraulic depth formulas with empirical HAND percentiles calibrated against wetted main-stem pixels + slope gating only where local relief exceeds the 30 m DEM noise floor."
        ),
        "Owner": "you",
        "Blocking": "NO",
        "Status": "OPEN (Uncalibrated depth power-law used in v1.8)"
    },
    {
        "ID": "OI-14",
        "Area": "Multi-Year Stationing & Reference Centerline Invariance",
        "What_We_Do_Not_Yet_Know": (
            "Current stationing projects vertices onto the single-year 2022 Ganga_Centerline_Simplified (which also required a 0.880756 Web Mercator -> UTM ground scale factor). "
            "How station s will remain invariant across multi-decadal meander migration and chute cutoffs (1990-2025) is not yet implemented."
        ),
        "Evidence_Needed": (
            "Establish a time-invariant valley-axis / datum centerline in native UTM/geodesic ground metres so station s_km is identical across all annual epochs."
        ),
        "Owner": "you",
        "Blocking": "NO",
        "Status": "OPEN (Currently using 2022 centerline scaled by 0.880756)"
    },
    {
        "ID": "OI-15",
        "Area": "Full Parameter Inventory (3,388 Literals vs 23 Audited)",
        "What_We_Do_Not_Yet_Know": (
            "GENERALITY_AUDIT.csv audited only 23 parameters, whereas static AST scanning of the codebase identified 3,388 numeric literals across production and stage scripts "
            "(including pixel buffers, morphological kernels, simplification tolerances, and station bins)."
        ),
        "Evidence_Needed": (
            "Complete automated AST classification of all numeric literals in production modules into (a) mathematical constants, (b) sensor resolution constants, and (c) river-scale parameters that must scale with w(s) or B(s)."
        ),
        "Owner": "you",
        "Blocking": "NO",
        "Status": "OPEN (Only 23 of 3,388 literals catalogued in GENERALITY_AUDIT.csv)"
    },
    {
        "ID": "OI-16",
        "Area": "Repository-Wide Mock-Number & Hardcoded Dictionary Audit",
        "What_We_Do_Not_Yet_Know": (
            "Multiple v1.3-v1.8 helper scripts (e.g., update_phase1b_qa_metrics.py, reconcile_v1_8_final.py, generate_addendum_v1_7_figures.py) contain hardcoded metric dictionaries, "
            "synthetic multipliers (0.82*d_max, 0.90*WM), and inverted OID labels. CSVs produced by those scripts cannot be trusted without re-derivation from geometry."
        ),
        "Evidence_Needed": (
            "Quarantine or mark deprecated all v1.3-v1.8 reporting scripts that contain hardcoded result dictionaries; enforce a CI/script check that all CSV numbers derive from live cursor/raster reads."
        ),
        "Owner": "you",
        "Blocking": "YES",
        "Status": "OPEN (Identified in forensic audit; CurrentBest_v0 CSVs below are 100% geometry-derived)"
    },
    {
        "ID": "OI-17",
        "Area": "Production Code Integration (RiverBodyExtractor.py & Stage 3)",
        "What_We_Do_Not_Yet_Know": (
            "Per strict read-only rules on production files, core production scripts (RiverBodyExtractor.py, execute_stage3_active_belt_and_banklines.py) "
            "have NOT been updated with the streamline sever/keep rule (rejoin <= 4B, Omega <= 0.25, eta < 0.15) or adaptive w(s) scaling."
        ),
        "Evidence_Needed": (
            "User approval to integrate the finalized, verified algorithm into production modules once Phase 1b and Phase 2a checks pass."
        ),
        "Owner": "me / you",
        "Blocking": "YES",
        "Status": "OPEN (Production scripts untouched per user rule)"
    },
    {
        "ID": "OI-18",
        "Area": "Git Working Tree & Commit Policy",
        "What_We_Do_Not_Yet_Know": (
            "Under the no-commit rule, dozens of untracked v1.0-v1.8 scripts, markdown drafts, and intermediate GDB layers have accumulated in the working tree without version-control checkpoints."
        ),
        "Evidence_Needed": (
            "User instruction on when and what to commit, archive, or clean up once CurrentBest and Phase 1b/2a are signed off."
        ),
        "Owner": "me",
        "Blocking": "NO",
        "Status": "OPEN (No git commits made; adhering strictly to no-commit rule)"
    },
    {
        "ID": "OI-19",
        "Area": "Earth Engine Export Rectangles Needed (Ganga Gaps + 5 Rivers)",
        "What_We_Do_Not_Yet_Know": (
            "12 specific GEE export bounding boxes (7 along the Ganga corridor to cover the Bijnor gap, middle reaches outside Zamania/Patna, and Munger-Farakka gap; "
            "plus 5 external benchmark rivers) have not yet been exported toriver_inputs/."
        ),
        "Evidence_Needed": (
            "Execute RiverInputExport_v3.js in Google Earth Engine for the 12 bounding boxes listed in gee_rectangles_needed.csv and download the GeoTIFFs."
        ),
        "Owner": "me / you",
        "Blocking": "YES",
        "Status": "OPEN (Full rectangle coordinate specification generated in gee_rectangles_needed.csv)"
    },
    {
        "ID": "OI-20",
        "Area": "Reach B Outer Arc vs Budaun-Kasganj Inner Chute Geometry in Stage3",
        "What_We_Do_Not_Yet_Know": (
            "In Ganga_2022_Left_Bank_Stage3 (OID 1), the bankline at Budaun-Kasganj (78.977E, 27.840N) currently follows the inner chord across the southern loop (3.48 km shorter than MultiTemporal OID 2), "
            "cutting off the Reach B outer arc that the user stated must be followed, while the narrow northern ditch ('arrow') was only evaluated in tabular scripts."
        ),
        "Evidence_Needed": (
            "Re-extract the Budaun-Kasganj window from a 2022 Sentinel-2 mask raster (Rectangle G-02) so the bankline follows the outer active arc of Reach B while severing only the narrow agricultural ditch."
        ),
        "Owner": "you",
        "Blocking": "YES",
        "Status": "OPEN (Shown in Flagged Case 5 image; requires local mask raster G-02)"
    }
]

oi_paths = [
    os.path.join(OUT_TABLES_DIR, "open_items_register_v0.csv"),
    os.path.join(ARTIFACT_DIR, "open_items_register_v0.csv")
]
for p in oi_paths:
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[
            "ID", "Area", "What_We_Do_Not_Yet_Know", "Evidence_Needed", "Owner", "Blocking", "Status"
        ])
        w.writeheader()
        for row in open_items:
            w.writerow(row)

gee_rectangles = [
    # Existing 5 rectangles for completeness
    ("G-EXIST-1", "Ganga", "gorge_test (Devprayag to Rishikesh)", "0.0 - 48.0", 78.34, 29.99, 78.68, 30.20, "EPSG:32644", "ON_DISK", "Existing 2022 S2 + DEM/HAND on disk"),
    ("G-EXIST-2", "Ganga", "piedmont_test (Rishikesh to Haridwar/Laksar)", "48.0 - 117.4", 78.06, 29.74, 78.42, 30.20, "EPSG:32644", "ON_DISK", "Existing 2022 S2 + DEM/HAND on disk"),
    ("G-EXIST-3", "Ganga", "zamania_test (Zamania / Ghazipur)", "1080.0 - 1115.0", 83.05, 25.25, 83.38, 25.62, "EPSG:32644", "ON_DISK", "Existing 2022 S2 + DEM/HAND on disk"),
    ("G-EXIST-4", "Ganga", "patna_wide (Danapur to Patna)", "1205.0 - 1265.0", 84.82, 25.50, 85.30, 25.82, "EPSG:32645", "ON_DISK", "Existing 2022 S2 + DEM/HAND on disk"),
    ("G-EXIST-5", "Ganga", "patna_test (Patna to Barh)", "1240.0 - 1300.0", 84.95, 25.45, 85.55, 25.80, "EPSG:32645", "ON_DISK", "Existing 2022 S2 + DEM/HAND on disk"),
    # Missing 7 Ganga rectangles needed
    ("G-NEED-01", "Ganga", "bijnor_gap (Laksar / Bijnor Barrage to Garhmukteshwar)", "113.0 - 195.0", 77.95, 29.10, 78.30, 29.76, "EPSG:32644", "MISSING (BLOCKING)", "Covers the 80.5 km LB / 76.9 km RB Bijnor coverage gap"),
    ("G-NEED-02", "Ganga", "narora_budaun_kachhla (Garhmukteshwar, Narora, Budaun-Kasganj Reach B)", "194.0 - 430.0", 78.25, 27.60, 79.40, 29.15, "EPSG:32644", "MISSING (BLOCKING)", "Needed for Win 4 Budaun-Kasganj Reach B + Kachhla mask verification"),
    ("G-NEED-03", "Ganga", "kannauj_kanpur_fatehpur (Farrukhabad, Kannauj, Kanpur)", "430.0 - 780.0", 79.40, 25.80, 81.20, 27.65, "EPSG:32644", "MISSING", "Needed for Kannauj & Kanpur candidate w_branch mask measurements"),
    ("G-NEED-04", "Ganga", "prayagraj_mirzapur_varanasi (Prayagraj, Sirsa, Mirzapur, Varanasi)", "780.0 - 1080.0", 81.20, 25.05, 83.10, 25.85, "EPSG:32644", "MISSING (BLOCKING)", "Needed for Case 1 Mirzapur-Sirsa RB & Mirzapur LB mask measurements"),
    ("G-NEED-05", "Ganga", "buxar_chapra_sonpur (Buxar, Ballia, Chapra-Revelganj, West Danapur)", "1115.0 - 1215.0", 83.35, 25.45, 84.85, 26.05, "EPSG:32644/32645", "MISSING (BLOCKING)", "Needed for Case 2 Chapra LB (84.63E) & Case 3 Danapur RB (84.74E) w_branch"),
    ("G-NEED-06", "Ganga", "mokama_munger (Barh, Mokama, Begusarai, Munger)", "1300.0 - 1541.0", 85.50, 25.15, 86.65, 25.65, "EPSG:32645", "MISSING", "Needed for Munger-north loop mask verification"),
    ("G-NEED-07", "Ganga", "kahalgaon_farakka_gap (Munger/Sultanganj, Bhagalpur, Kahalgaon, Sahibganj, Farakka)", "1539.5 - 1770.8", 86.55, 24.60, 88.15, 25.45, "EPSG:32645", "MISSING (BLOCKING)", "Covers the 231.0 km LB / 230.4 km RB Downstream Munger-Farakka coverage gap"),
    # Missing 5 Other-Rivers Benchmark Rectangles
    ("R-NEED-01", "Columbia (USA)", "columbia_gorge (Bonneville / Hood River confined gorge)", "n/a (~75 km)", -122.25, 45.55, -121.15, 45.75, "EPSG:32610", "MISSING", "External test river 1: confined bedrock/canyon control"),
    ("R-NEED-02", "Brahmaputra (India)", "brahmaputra_kaziranga (Assam multi-thread mega-braidplain)", "n/a (~100 km)", 92.85, 26.50, 93.85, 26.90, "EPSG:32646", "MISSING", "External test river 2: high-anabranching sand-bed braidplain"),
    ("R-NEED-03", "Ucayali (Peru)", "ucayali_pucallpa (Active neck-cutoff & oxbow belt)", "n/a (~80 km)", -74.65, -8.75, -74.15, -8.10, "EPSG:32718", "MISSING", "External test river 3: high-sinuosity meandering + oxbow cutoffs"),
    ("R-NEED-04", "Tagliamento (Italy)", "tagliamento_friuli (Alpine gravel-bed braided corridor)", "n/a (~40 km)", 12.85, 46.00, 13.20, 46.30, "EPSG:32633", "MISSING", "External test river 4: narrow alpine gravel-bed bar/island splitting"),
    ("R-NEED-05", "Yukon (USA)", "yukon_delta (Sub-arctic anastomosing / distributary reach)", "n/a (~90 km)", -164.90, 62.35, -163.50, 63.05, "EPSG:32603", "MISSING", "External test river 5: high-latitude anastomosing tie-channels")
]

gee_paths = [
    os.path.join(OUT_TABLES_DIR, "gee_rectangles_needed.csv"),
    os.path.join(ARTIFACT_DIR, "gee_rectangles_needed.csv")
]
for p in gee_paths:
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "Rect_ID", "River", "Reach_Name", "Centerline_Station_Ground_km",
            "Min_Lon", "Min_Lat", "Max_Lon", "Max_Lat", "Target_UTM_CRS", "Status", "Purpose"
        ])
        for row in gee_rectangles:
            w.writerow(row)

print("Open-items register and GEE rectangles CSVs written successfully.")
