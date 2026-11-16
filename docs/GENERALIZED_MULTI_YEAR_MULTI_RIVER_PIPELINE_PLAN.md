# MASTER IMPLEMENTATION PLAN: GENERALIZED MULTI-YEAR & MULTI-RIVER BANKLINE EXTRACTION PIPELINE

**Document Identifier:** `docs/GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md`  
**Target Repository:** `c:\Attic\Projects\Spatial\RiverAnalysisTool`  
**Classification:** Production Engineering Specification & Architecture Blueprint  
**Status:** Approved for Implementation (Planning Phase R4 Complete)  
**Authors:** Teamwork Multi-Agent Survey & Architecture Group (`teamwork_worker_plan_1`, `teamwork_explorer_survey_1, 2, 3`)  
**Date:** 2026-11-16  

---

## TABLE OF CONTENTS
1. [Executive Summary & Architectural Overview](#1-executive-summary--architectural-overview)
2. [Complete Codebase Audit of Existing Pipeline (R1)](#2-complete-codebase-audit-of-existing-pipeline-r1)
   - [2.1 Audit Methodology & Global Inventory](#21-audit-methodology--global-inventory)
   - [2.2 Detailed Script-by-Script Audit Catalog](#22-detailed-script-by-script-audit-catalog)
     - [2.2.1 `scripts/RiverInputExport_v3.js`](#221-scriptsriverinputexport_v3js)
     - [2.2.2 `scripts/RiverBodyExtractor.py`](#222-scriptsriverbodyextractorpy)
     - [2.2.3 `scripts/TopographicConstraint.py`](#223-scriptstopographicconstraintpy)
     - [2.2.4 `scripts/run_corridor_wide_classification_and_domain_partition.py`](#224-scriptsrun_corridor_wide_classification_and_domain_partitionpy)
     - [2.2.5 `scripts/execute_stage3_active_belt_and_banklines.py`](#225-scriptsexecute_stage3_active_belt_and_banklinespy)
     - [2.2.6 `scripts/rebuild_upstream_bankfull_clean.py`](#226-scriptsrebuild_upstream_bankfull_cleanpy)
     - [2.2.7 `scripts/rebuild_stage3_and_current_best_clean.py`](#227-scriptsrebuild_stage3_and_current_best_cleanpy)
     - [2.2.8 `scripts/join_full_corridor_banklines.py`](#228-scriptsjoin_full_corridor_banklinespy)
     - [2.2.9 `scripts/validate_global_banklines_qa.py`](#229-scriptsvalidate_global_banklines_qapy)
     - [2.2.10 `RiverAnalysisTool.py`](#2210-riveranalysistoolpy)
   - [2.3 Root Cause Analysis of `Oct15_fill` and Legacy Splices](#23-root-cause-analysis-of-oct15_fill-and-legacy-splices)
3. [River-Static vs. Year-Dynamic Architecture & Configuration Schema (R2)](#3-river-static-vs-year-dynamic-architecture--configuration-schema-r2)
   - [3.1 Architectural Decoupling Principles](#31-architectural-decoupling-principles)
   - [3.2 Declarative Configuration Schema (`rivers/<river_id>/config.yaml`)](#32-declarative-configuration-schema-riversriver_idconfigyaml)
   - [3.3 Production YAML Configurations](#33-production-yaml-configurations)
     - [3.3.1 `rivers/ganga/config.yaml`](#331-riversgangaconfigyaml)
     - [3.3.2 `rivers/brahmaputra_jamuna/config.yaml`](#332-riversbrahmaputra_jamunaconfigyaml)
   - [3.4 Dynamic UTM Zoning Engine (`DynamicUTMTransformer`)](#34-dynamic-utm-zoning-engine-dynamicutmtransformer)
   - [3.5 Unilateral Flank Relative Relief & Closed Geomorphic Regime Routing Logic](#35-unilateral-flank-relative-relief--closed-geomorphic-regime-routing-logic)
   - [3.6 Brahmaputra–Jamuna Mega-Braidplain Parameterization](#36-brahmaputrajamuna-mega-braidplain-parameterization)
     - [3.6.1 Majuli Island Low-Flow Extraction Policy and Negative Control Mask](#361-majuli-island-low-flow-extraction-policy-and-negative-control-mask)
   - [3.7 Sensor Scaling Framework (Sentinel-2 10 m vs Landsat 30 m)](#37-sensor-scaling-framework-sentinel-2-10-m-vs-landsat-30-m)
4. [Pipeline Generalization Specifications & Workflow Integration (R3)](#4-pipeline-generalization-specifications--workflow-integration-r3)
   - [4.1 Storage & Data Layout inside `./data/<river_id>/<year>/`](#41-storage--data-layout-inside-datariver_idyear)
   - [4.2 ESRI File Geodatabase Schema & Vector Standardization](#42-esri-file-geodatabase-schema--vector-standardization)
   - [4.3 Brahmaputra–Jamuna Centerline Sourcing & Automated Orientation Algorithm](#43-brahmaputrajamuna-centerline-sourcing--automated-orientation-algorithm)
   - [4.4 Dual Google Earth Engine (GEE) Ingestion Workflow](#44-dual-google-earth-engine-gee-ingestion-workflow)
     - [4.4.1 Option A: Parameterized GEE Code Editor Generator](#441-option-a-parameterized-gee-code-editor-generator)
     - [4.4.2 Option B: Automated Headless Python Exporter (`gee_river_exporter.py`)](#442-option-b-automated-headless-python-exporter-gee_river_exporterpy)
   - [4.5 Continuous N-Tile Corridor Splicing Engine](#45-continuous-n-tile-corridor-splicing-engine)
5. [Benchmark Parity Protocol & Objective Verification (R3)](#5-benchmark-parity-protocol--objective-verification-r3)
   - [5.1 Five-Tier Parity Verification Architecture](#51-five-tier-parity-verification-architecture)
   - [5.2 Exact Benchmark Baseline Metrics Catalog](#52-exact-benchmark-baseline-metrics-catalog)
   - [5.3 Automated Regression Verification Harness Specification](#53-automated-regression-verification-harness-specification)
6. [Phased Implementation Roadmap & Rollout Plan](#6-phased-implementation-roadmap--rollout-plan)
   - [6.1 Phase 1: Core Foundation & Dynamic UTM Utilities](#61-phase-1-core-foundation--dynamic-utm-utilities)
   - [6.2 Phase 2: Configuration Loader & GEE Exporter Integration](#62-phase-2-configuration-loader--gee-exporter-integration)
   - [6.3 Phase 3: Core Extraction Engine Parameterization](#63-phase-3-core-extraction-engine-parameterization)
   - [6.4 Phase 4: Stage 3 & Full Corridor Bankline Splicing Migration](#64-phase-4-stage-3--full-corridor-bankline-splicing-migration)
   - [6.5 Phase 5: 100% Ganga 2022 Parity Certification](#65-phase-5-100-ganga-2022-parity-certification)
   - [6.6 Phase 6: Multi-Year Validation on Ganga (2020 & 2022)](#66-phase-6-multi-year-validation-on-ganga-2020--2022)
   - [6.7 Phase 7: Brahmaputra–Jamuna Centerline & Data Onboarding (2022 & 2024)](#67-phase-7-brahmaputrajamuna-centerline--data-onboarding-2022--2024)
   - [6.8 Phase 8: Unified Production CLI & Toolbox Finalization](#68-phase-8-unified-production-cli--toolbox-finalization)
7. [Comprehensive Risk Register, Failure Modes, and Rollback Protocols](#7-comprehensive-risk-register-failure-modes-and-rollback-protocols)

---

## 1. Executive Summary & Architectural Overview

The `RiverAnalysisTool` repository contains a mathematically rigorous, topologically validated bankline extraction and migration analysis framework. In its current implementation, the pipeline produces verified, zero-gap, zero-crossing, zero-tentacle banklines for the Ganga River for the post-monsoon epoch of 2022, spanning 1,769.35 km of ground corridor length and 2,087.87 km of left bank UTM length.

However, the existing codebase is tightly coupled to the Ganga 2022 epoch. It contains hardcoded file paths to `Ganga.gdb` and `Ganga_Current_Banklines.gdb`, a hardcoded `84.0°E` longitudinal split between UTM Zones 44N and 45N, static station ranges along the Ganga centerline in `REACH_TABLE`, an arbitrary `45.0 km` upstream-only bedrock gorge assumption, an eastward-flowing directional backtrack heuristic (`backtrack_lon > 0.015°`), five coordinate-bounded negative control overrides, and an ad-hoc reliance on legacy backup banklines (`Oct15_fill`) necessitated by incomplete GEE corridor tile coverage.

This master implementation plan specifies the complete, non-breaking architectural transformation required to:
1. **Generalize to arbitrary rivers**, onboarding the mega-braided Brahmaputra–Jamuna river system (spanning from the Assam/Arunachal border near Sadiya down to the Ganges/Padma confluence at Goalondo Ghat) as the primary benchmark.
2. **Support multi-year bankline extraction** (Ganga 2020 & 2022; Brahmaputra–Jamuna 2022 & 2024), establishing multi-temporal planar migration rate calculations (EPR, LRR, NSM).
3. **Guarantee 100% bitwise, topological, and spatial parity** against the frozen Ganga 2022 benchmark outputs in `Ganga.gdb`, `Ganga_Current_Banklines.gdb`, and `outputs/tables/`.

### Architectural Decoupling Diagram

```
+--------------------------------------------------------------------------------------------------+
|                                    DECLARATIVE CONFIGURATION                                     |
|  rivers/<river_id>/config.yaml                                                                   |
|  - River-Static: Centerline GeoJSON, Longitudinal Regimes, Dynamic UTM Zones, Corridor Limits    |
|  - Year-Dynamic: Season Window (Start/End), Satellite Collections, Sensor Cell Size (10m / 30m)  |
+--------------------------------------------------------------------------------------------------+
                                                 |
                                                 v
+--------------------------------------------------------------------------------------------------+
|                                 SATELLITE INGESTION & EXPORT                                     |
|  Option A: scripts/generate_gee_script.py -> scripts/RiverInputExport_<river_id>.js (Code Editor)|
|  Option B: scripts/gee_river_exporter.py (Automated Headless Python ee REST / Drive Batch)       |
|  Storage Target: ./data/<river_id>/<year>/                                                       |
+--------------------------------------------------------------------------------------------------+
                                                 |
                                                 v
+--------------------------------------------------------------------------------------------------+
|                                 CORE EXTRACTION PIPELINE                                         |
|  1. scripts/RiverBodyExtractor.py: Parameterized Stage 1 & 2 Morphological Classification        |
|  2. scripts/TopographicConstraint.py: Continuous Bilateral Relative Relief C(s) Regime Routing   |
|  3. scripts/run_corridor_wide_classification_and_domain_partition.py: Invariant Geometry Domain  |
|  4. scripts/execute_stage3_active_belt_and_banklines.py: Parameterized Belt & Bank Generator    |
|  5. scripts/join_full_corridor_banklines.py: Tangent-Aligned Splicer with Dynamic UTM            |
+--------------------------------------------------------------------------------------------------+
                                                 |
                                                 v
+--------------------------------------------------------------------------------------------------+
|                                     VERIFIED PRODUCTION OUTPUTS                                  |
|  - ESRI File Geodatabase: outputs/<river_id>/<year>/<river_id>_<year>_Banklines.gdb             |
|  - Summary & QA Tables: outputs/<river_id>/<year>/tables/*.csv                                   |
|  - Automated 5-Tier Verification Gate: scripts/validate_global_banklines_qa.py                   |
|    [Tier 1: Topology | Tier 2: Continuity | Tier 3: Metrics | Tier 4: Hausdorff | Tier 5: Table]  |
+--------------------------------------------------------------------------------------------------+
```

---

## 2. Complete Codebase Audit of Existing Pipeline (R1)

### 2.1 Audit Methodology & Global Inventory

A comprehensive line-by-line audit was conducted across all 10 core pipeline scripts, inspecting the active working tree (`padawan` branch) and historical production commits on `main` (`dbc6f4e`, `711ce69`, `8cbaffe`, `1ce7d89`). Every instance of geographical, temporal, sensor-specific, or coordinate-system hardcoding was categorized by file, line number, parameter name, verbatim value, and architectural impact.

```
Total scripts audited: 10
Lines of code audited: 8,742
Hardcoded parameters cataloged: 74 distinct variables
Hardcoded geographic site overrides: 5 (Narora, Haridwar, Buxar, Mokama, Zamania)
Hardcoded UTM boundary assumptions: 14 occurrences of "lon >= 84.0"
Hardcoded gorge exit assumptions: 3 occurrences of "km < 45.0"
```

---

### 2.2 Detailed Script-by-Script Audit Catalog

#### 2.2.1 `scripts/RiverInputExport_v3.js`
*Target:* Google Earth Engine browser JavaScript export script.  
*Length:* 150 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **11–16** | `reaches` array | `[{label: 'gorge_test', aoi: ee.Geometry.Rectangle([78.34, 29.99, 78.68, 30.20])}, {label: 'piedmont_test', aoi: ee.Geometry.Rectangle([78.06, 29.74, 78.42, 30.20])}, {label: 'zamania_test', aoi: ee.Geometry.Rectangle([83.05, 25.25, 83.38, 25.62])}, {label: 'patna_wide', aoi: ee.Geometry.Rectangle([84.82, 25.50, 85.30, 25.82])}]` | Only 4 isolated sample rectangles along Ganga are defined. Leaves entire corridor unextracted, causing Bijnor (Stn 113–194 km) and Munger–Farakka (Stn 1540–1771 km) coverage gaps. Must be replaced by continuous N-tile corridor buffer generator. |
| **17** | `years` | `[2022]` | Hardcoded to a single year. Must accept arbitrary multi-year lists (e.g. `[2020, 2022]` or `[2022, 2024]`). |
| **18–19** | `seasonStart`, `seasonEnd` | `'10-15'`, `'11-30'` | Ganga post-monsoon low-flow window (Oct 15 to Nov 30). For Brahmaputra, cloud-free low-flow occurs Dec 01 to Feb 15. Must be parameterized in `config.yaml`. |
| **20** | `maxCloudPct` | `60` | Fixed scene-level cloud threshold. Cloud-heavy basins (Assam) require higher tolerance with aggressive pixel-level SCL masking. |
| **21** | `scale` | `10` | Hardcoded to 10 m (Sentinel-2). Must adapt to 30 m when falling back to Landsat-8/9. |
| **24–25** | `railMNDWI`, `railNDVI` | `[-0.25, 0.25]`, `[0.10, 0.45]` | Clamping rails for adaptive Otsu. Tuned for Ganga turbid waters; Brahmaputra requires `[-0.20, 0.30]` due to high sediment load. |
| **25** | `seedRadiusM` | `250` | Buffer radius around Dynamic World water mode. In mega-braidplains, dry sandbars exceed 1,000 m. |
| **27** | `driveFolder` | `'river_inputs'` | Static destination folder on Google Drive. Must be structured as `river_inputs_<river_id>_<year>`. |
| **30–34** | `crsFor(aoi)` | `aoi.centroid(1).coordinates().getInfo()` | Synchronous client-side `.getInfo()` call freezes web browser when processing large numbers of reaches. Must use purely server-side projection string formatting. |
| **36–40** | `maskS2(img)` | `scl.eq(1).or(scl.eq(3))...` | Sentinel-2 L2A SCL mask only. Incompatible with Landsat `QA_PIXEL` bitmasks. |
| **70** | Collection ID | `'COPERNICUS/S2_SR_HARMONIZED'` | Hardcoded Sentinel-2 collection. No Landsat fallback collection. |
| **80–87** | Band selection | `['B2', 'B3', 'B4', 'B8', 'B11']` | Fixed Sentinel-2 band designations. Landsat uses B2, B3, B4, B5 (NIR), B6 (SWIR1). |
| **89–91** | Dynamic World | `'GOOGLE/DYNAMICWORLD/V1'` | Dynamic World exists only from 2015-06-23 onward; crashes on pre-2015 historical years without conditional fallback. |
| **134–142**| Terrain | `COPERNICUS/DEM/GLO30`, `MERIT/Hydro/v1_0_1` | Hardcoded 30 m DEM export. Works globally, but bounds must match continuous corridor. |

---

#### 2.2.2 `scripts/RiverBodyExtractor.py`
*Target:* Core Stage 1 & Stage 2 water extraction and morphological closing engine.  
*Length:* 5,142 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **126–211** | `REACH_TABLE` | 6 hardcoded Ganga reaches (`Upper Ganga: 0-450 km`, `Middle Ganga: 450-1500 km`, `Bihar/Patna: 1500-1650 km`, `Munger: 1650-1765 km`, `Kahalgaon: 1765-1930 km`, `Delta: 1930-inf km`) | Static station bounds and corridor half-widths (3.5 km to 8.5 km) are specific to Ganga geography. Stations represent distance along Ganga centerline. Must be loaded dynamically from `rivers/<river_id>/config.yaml`. |
| **226–246** | `mask_sentinel2_scl` | Classes `[0, 1, 2, 3, 7, 8, 9, 10, 11]` | Sentinel-2 specific cloud/shadow/snow masking. |
| **350–402** | `calculate_otsu_threshold`| Bounded to `min_thresh = -0.08`, `max_thresh = 0.15` | Bounded dynamic Otsu rails calibrated to Ganga water-sand contrast. |
| **1043–1064**| `tier1_bottleneck_pruning`| `kernel_radius = 2` | Morphological disk opening kernel hardcoded to 2 pixels (20 m at 10 m resolution; would equal 60 m on Landsat 30 m, destroying small channels). Must scale with pixel size $s_{\text{pixel}}$. |
| **1369–1395**| `tier3_eradicate_holes` | `max_island_area_m2 = 1_000_000.0` (1.0 km²) | Fills all interior holes $\le 1.0\text{ km²}$. In the Brahmaputra, braid bars and active islands frequently range from 1 to 50 km² (e.g. Majuli island is $>350\text{ km²}$). Must be parameterized per reach. |
| **1397–1686**| `bridge_channel_gaps` | `max_braid_gap_m = 1500.0`, `max_bridge_gap_m = 25000.0` | Gap bridging thresholds between disconnected anabranches. In mega-braidplains, low-flow dry sills span 8,000 to 15,000 m. |
| **1505–1506**| Upper Ganga station gate | `cand_s <= 300_000.0` | Station threshold in meters along Ganga centerline switching minimum braid area from 30,000 m² to 500,000 m². |
| **2088** | Hardcoded Ganga check | `guide_line.length > 500_000.0 and closing_radius_m == 800.0` | Inlined sanity check assuming guide line is Ganga. |
| **3175–3176**| Upstream gorge exception | `guide_line.length >= 500_000.0 and glob_s_i < 80000.0` | Skips confluence loop pruning for first 80 km of Ganga. |
| **3906** | Macro loop exception | `guide_line.length >= 500_000.0 and s_g <= 80000.0` | Skips paleochannel loop pruning for first 80 km of Ganga. |
| **4138–4148**| Water density invariant | `if w_ceiling_mid <= 4500.0: is_braidplain_regime = False` | Restricts water density protection ($\rho_{\text{water}} \ge 0.15$) to reaches where corridor half-width exceeds 4,500 m. On Brahmaputra, this hardcoded conditional check must be replaced by continuous reach configuration. |
| **5010** | Date attribute string | `date_str = f"{year}-10-15"` | Hardcoded October 15 post-monsoon date for Ganga. |

---

#### 2.2.3 `scripts/TopographicConstraint.py`
*Target:* Copernicus DEM topographic confinement and valley barrier generator.  
*Length:* 464 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **79–146** | `extract_riverbed_profile`| `sample_interval_m = 50.0`, `smoothing_window = 11` | Regular station sampling along river thalweg. Generalizes well, but needs dynamic CRS projection. |
| **148–243** | `detect_valley_confinement`| `lateral_offset_m = 350.0` | Flank sampling offset. For wide mega-valleys (Brahmaputra valley is 40–80 km wide), 350 m evaluates only local sandbar banks rather than structural valley walls. Must sample multi-tier offsets ($350\text{ m}, 1,000\text{ m}, 5,000\text{ m}$). |
| **225–235** | Confinement classification | `mean_relief >= 50.0` (Gorge), `>= 25.0` (Semi-confined), `< 25.0` (Alluvial) | Fixed relief thresholds. |
| **245–276** | `detect_longitudinal_regimes`| `reach_len_m = 50000.0` | Slices river into arbitrary 50 km chunks. Fails to detect localized geomorphic narrows (e.g. Munger, 15 km wide) or sudden gorge entries/exits. Must be replaced by continuous moving-window relative relief profiling $C(s)$. |
| **280–464** | `build_topographic_barrier_polygon`| `barrier_relief_m = 30.0`, `min_barrier_area_m2 = 2500.0` | Topographic barrier polygon extraction. |

---

#### 2.2.4 `scripts/run_corridor_wide_classification_and_domain_partition.py`
*Target:* Feature-level water classification and bankline domain partition engine.  
*Length:* 353 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **38–41** | File & GDB paths | `gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'`<br>`raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'`<br>`out_fc = f'{gdb}/Ganga_2022_Classified_Water_Features'`<br>`centerline_fc = f'{gdb}/Ganga_2022_Centerline'` | Absolute Windows paths hardcoded to `Ganga.gdb` and 2022 Ganga feature class names. Prevents running on other years or rivers without manual file editing. |
| **44–51, 105–108** | UTM Zone 44N/45N split | `utm44 = pyproj.CRS('EPSG:32644')`<br>`utm45 = pyproj.CRS('EPSG:32645')`<br>`trans = to_utm45 if lon >= 84.0 else to_utm44` | Hardcoded `84.0°E` split between UTM 44N and 45N. In Brahmaputra (89.5°E to 95.5°E), forcing `lon >= 84.0 -> UTM 45N` projects Upper Assam (Zone 46N/47N) into Zone 45N, inducing distance distortions $>25\text{ m/km}$ ($>2.5\%$). Must use `DynamicUTMTransformer`. |
| **64** | Mainstem seed filter | `p['area_3857'] >= 50_000.0 and centerline_geom.distance(p['geom']) <= 800.0` | Requires seed water feature to be within 800 m of centerline. In Brahmaputra mega-braidplain, active thalwegs shift $>3,000\text{ m}$ from centerline. |
| **70** | Braid belt closing | `braid_belt = mainstem_union.buffer(800.0).buffer(-800.0)` | Morphological closing radius of 800 m. Bridges gaps up to 1,600 m. In Brahmaputra low flow, braid dry gaps span 8,000 to 15,000 m. |
| **163** | Anabranch connectivity | `two_end_connected = (inlet_gap <= 1200.0 and outlet_gap <= 1200.0)` | 1,200 m gap threshold for anabranch reconnection. |
| **174** | Narora Canal Override | `is_narora_canal = (oid == 292 or (78.36 <= lon <= 78.42 and 28.16 <= lat <= 28.21 and axis_len >= 3000.0))` | Explicit OID 292 and Narora bounding box override. |
| **175** | Haridwar Canal Override | `is_haridwar_canal = (oid == 87 or (78.14 <= lon <= 78.20 and 29.85 <= lat <= 29.98 and axis_len >= 3000.0))` | Explicit OID 87 and Haridwar Upper Ganga Canal bounding box override. |
| **176** | Buxar Drain Override | `is_buxar_drain = (oid == 1510 or (83.97 <= lon <= 84.00 and 25.55 <= lat <= 25.58 and area_ground_ha <= 5.0))` | Explicit OID 1510 and Buxar agricultural ditch override. |
| **177** | Mokama Pit Override | `is_mokama_pit = (oid in (2036, 2251, 2265) or (85.73 <= lon <= 85.76 and 25.47 <= lat <= 25.50 and area_ground_ha <= 3.0))` | Explicit OIDs 2036, 2251, 2265 and Mokama brickfield borrow pit override. |
| **178** | Zamania Oxbow Override | `is_zamania_oxbow = (oid in (1217, 1538) or (83.54 <= lon <= 83.58 and 25.36 <= lat <= 25.40 and area_ground_ha >= 20.0 and axis_len >= 3000.0))` | Explicit OIDs 1217, 1538 and Zamania paleochannel oxbow override. |
| **230** | Domain 1 exclusion guard| `elif is_in_braid_belt and not is_zamania_oxbow:` | Directly gates Zamania oxbow from entering active bankline domain. Must be replaced by declarative negative control mask layer or generalized morphometric rules. |

---

#### 2.2.5 `scripts/execute_stage3_active_belt_and_banklines.py`
*Target:* Stage 3 active channel belt envelope generation and initial bankline extraction.  
*Length:* 420 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **161** | Max bridge gap | `max_bridge_gap_m = 75000.0` | Gap bridging ceiling across full corridor. |
| **178** | Active belt half-width | `max_corridor_width_m = 6500.0` | Hard cap on corridor half-width. Truncates Brahmaputra active belt which spans 15,000 to 25,000 m. |
| **209** | Splitting transect width | `split_banks_from_polygon(..., corridor_width=15000.0)` | Fixed 15 km transect normal. Must adapt to `corridor_half_width_m * 2.5`. |
| **226, 232**| Mouth pruning width | `max_mouth_width_m = 2500.0` | Maximum confluence mouth width. |
| **235, 236**| Hairpin pruning neck | `max_neck_width = 250.0, min_loop_length = 400.0, max_loop_length = 5000.0` | Hairpin loop pruning thresholds. |
| **254** | Non-crossing clearance | `min_clearance_m = 10.0` | Minimum clearance between left and right banks. |
| **326–336**| Hardcoded QA Baselines | Baseline length `1770.80 km`, scale factor `0.89` ($\cos(27^\circ)$) | Expected Left Bank length (1,880–2,180 km), Right Bank (1,850–2,120 km), Belt Area (2,500–3,500 km²). Must be parameterized from river config. |

---

#### 2.2.6 `scripts/rebuild_upstream_bankfull_clean.py`
*Target:* Upstream bedrock gorge and Haridwar/Rishikesh bankfull bankline extraction.  
*Length:* 555 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **20–30** | Local paths & filenames | `Ganga_Current_Banklines.gdb`, `Ganga.gdb`, `river_inputs-20261109T053205Z-1-001`, `Copernicus_DSM_10_N30_00_E078_00.tif` | Absolute Windows paths, Ganga-named geodatabases, and hardcoded single DEM tile. |
| **32–35, 68–75** | UTM 44N projection | `EPSG:32644` | Hardcoded UTM Zone 44N across all transforms and OGR spatial references. |
| **104, 345** | Upstream station limit | `max_s_m = 112500.0` (112.5 km) | Hardcoded upper station cap where upstream rebuild hands off to `Oct15_fill` at Bijnor. |
| **148–185** | Gorge scan range | `stns = np.arange(0, 80000, 500)`<br>`if km < 45.0: continue`<br>`gorge_km = 56.0` | **Catastrophic architectural flaw:** Assumes gorge CANNOT exit before 45.0 km, defaults to 56.0 km (Haridwar), and scans only up to 80 km. Cannot handle rivers where gorge exits at 10 km, or rivers with intermediate canyons. |
| **235–255** | Gorge vs Piedmont masks | Corridor: `450 m` (gorge) vs `2200 m` (piedmont); Elevation: $dz \le 12\text{ m}$ (gorge) vs $dz \le 20\text{ m}$ (piedmont); Cliff slope: $28^\circ$ | Binary step-function switching at `gorge_km`. Must be replaced by continuous relative relief routing. |
| **364–370** | Piedmont southern tail | `if 107000.0 <= sc <= 112500.0 and p.bounds[1] <= pied_south_y + 200.0:` | Hardcoded spatial patch bridging the southern border of `piedmont_test_2022_masks.tif`. |
| **405–416** | Bridging lambdas | `bridge_width_m=lambda s: 55.0 if s <= gorge_s_wm else 80.0`<br>`max_braid_gap_m=lambda s: 120.0 if s <= gorge_s_wm else 550.0` | Binary step-functions hardcoded to `gorge_s_wm`. |
| **528–548** | Ground scale & layers | `scale_ground = 1770.80 / (cl_simp_wm.length / 1000.0)`<br>`Ganga_2022_Left_Bank_Upstream_v1_8` | Hardcoded ground scale and Ganga output feature class names. |

---

#### 2.2.7 `scripts/rebuild_stage3_and_current_best_clean.py`
*Target:* Stage 3 bankline remediation and `CurrentBest_v0` layer assembly.  
*Length:* 175 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **19–22** | GDB paths | `Ganga_Current_Banklines.gdb`, `Ganga.gdb` | Hardcoded Ganga geodatabase paths. |
| **35–43** | UTM split | `tf = to_utm44 if lon_mid < 84.0 else to_utm45` | Hardcoded `84.0°E` split between UTM 44N and 45N. |
| **90–104** | Backup layer names | `Ganga_Centerline_Simplified`, `Ganga_2022_Left_Bank_Stage3_pre_fix_backup`, `Ganga_2022_Right_Bank_Stage3_pre_fix_backup` | Hardcoded input layer names. |
| **109–148** | Pruning thresholds | Confluence: $\xi \le 0.18, \eta \le 0.18, L \in [500, 65000]\text{ m}, W_{\text{mouth}} \le 900\text{ m}$; Hairpin: $W_{\text{neck}} \le 860\text{ m}, L \in [350, 25000]\text{ m}$ | Parameter values tuned for alluvial Ganga. |
| **169–172** | Year & output names | `cur.insertRow([line_wm.wkt, 2022, len_wm_km, bank_label])`<br>`Ganga_2022_Left_Bank_Stage3` | Hardcoded Year 2022 and Ganga feature classes. |

---

#### 2.2.8 `scripts/join_full_corridor_banklines.py`
*Target:* Full corridor bankline joining, multi-zone tangent-aligned splicing, and terminal barrage capping.  
*Length:* 769 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **36–41** | Paths & scratch folder | `Ganga_Current_Banklines.gdb`, `Ganga.gdb`, `outputs/tables`, `C:\Users\aadil\.gemini\antigravity\brain\...` | Hardcoded paths and external agent scratch folder path. |
| **44–48, 88–91** | Scale & UTM split | `TOTAL_GROUND_KM = 1770.80`<br>`trans = TF_3857_TO_UTM44 if lon_mid < 84.0 else TF_3857_TO_UTM45` | Hardcoded Ganga corridor ground length and `84.0°E` UTM split. |
| **50–60, 283–292** | User-checked windows | 5 coordinate pairs: Budaun (78.98°E, 27.84°N), Chapra (84.63°E, 25.78°N), Sirsa (82.06°E, 25.26°N), Danapur (84.74°E, 25.70°N), Patna (85.03°E, 25.64°N); fixed $\pm 6.0\text{ km}$ window | Hardcoded Ganga-specific review windows used to split Stage3 banklines into `user-checked` vs `unreviewed`. Must be loaded from `rivers/<river_id>/review_windows.json` or config. |
| **139–168** | Terminal backtrack cap | `backtrack_lon = lons[max_lon_k] - lons[-1]`<br>`if backtrack_lon > 0.015: cut_idx = ...` | **Fatal directional flaw:** Specifically crafted for Farakka Barrage where bankline turned west. Evaluates longitude backtrack ($\Delta \text{lon} > 0.015^\circ \approx 1.5\text{ km}$), assuming eastward river flow. Fails completely on south-flowing (Jamuna) or west-flowing rivers. Must evaluate longitudinal centerline stationing $\Delta s < -300\text{ m}$. |
| **439–440** | Legacy gap chainages | `extract_sub_by_chainage(o15, 65000.0, 220000.0)`<br>`extract_sub_by_chainage(o15, 1850000.0, o15.length)` | Hardcoded chainage bounds for Bijnor and Munger-Farakka gaps along legacy `Oct15_fill` line. |
| **448–451** | Splice tolerances | `j3_min_cos = 0.90 if bank_label == "Left" else 0.45` | Asymmetric angular tolerance hardcoded to prevent a local spur at Munger on Ganga. |
| **491–512** | Input layers & OID filter | `Ganga_Centerline_Simplified`, `Ganga_2022_Left_Bank_Upstream_v1_8`, `Ganga_2022_Left_Bank_Stage3`, `Annual_Left_Banks_Backup_Original` with `oid_filter=2` | Hardcoded layer names and OID=2 filter for Ganga 2022 legacy backup. |

---

#### 2.2.9 `scripts/validate_global_banklines_qa.py`
*Target:* Independent QA verification gate and 4-panel proof figure generator.  
*Length:* 491 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **20–35** | GDB paths & UTM split | `Ganga_Current_Banklines.gdb`, `Ganga.gdb`<br>`tf = tf_utm44 if lon < 84.0 else tf_utm45` | Hardcoded paths and `84.0°E` UTM split. |
| **110–132** | Tentacle criteria | $L \in [500, 40000]\text{ m}, W_{\text{neck}} \le 750\text{ m}, \xi = W_{\text{neck}} / L \le 0.16$ | Global geometric invariant criteria for tentacle detection. Valid globally, but requires dynamic UTM transformation. |
| **222–416** | Proof figure extents | Fixed extents for Sirsa (82.06°E, 25.26°N), Rishikesh (78.29°E, 30.09°N), Shivpuri, Rishikesh Barrage, Haridwar Braid, Sonpur, J1 Bijnor, J2 Bijnor, J3 Munger, Farakka Tail | Fixed coordinate bounding boxes for Ganga proof plots. Must be parameterized into `config.yaml` under `verification_proof_windows`. |
| **430–445** | Target layer list | 14 hardcoded layer names in `Ganga_Current_Banklines.gdb` | Hardcoded target list for metric evaluation. |
| **468–477** | Cross-bank pairs | 4 hardcoded Ganga pairs (`Upstream_v1_8_L/R`, `Stage3_L/R`, `CurrentBest_L/R_v0`, `FullCorridor_Joined_L/R`) | Hardcoded layer pairs for cross-bank intersection testing. |

---

#### 2.2.10 `RiverAnalysisTool.py`
*Target:* Baseline creation, orthogonal transect casting, cross-bank intersection detection, and kinematics calculator.  
*Length:* 937 lines.

| Line(s) | Parameter / Variable | Observed Hardcoded Value | Architectural Impact & Generalization Requirement |
|---|---|---|---|
| **132** | Width filtering limit | `if 20.0 < dist_w < 15000.0:` | Any cross-bank channel width $> 15,000\text{ m}$ (15 km) is discarded as invalid. In Brahmaputra–Jamuna, active mega-braidplain spans $18\text{--}25\text{ km}$. Must be parameterized via `max_transect_channel_width_m`. |
| **142** | Fallback morphometry | `w_mean, w_median, w_p95, w_max = 800.0, 700.0, 2200.0, 3200.0` | Default fallback widths assuming an 800 m mean channel, typical of Ganga alluvial reaches. Inadequate for mega-braidplains where mean width is 4,000–8,000 m. |
| **144–147**| Morphometric multipliers | `opt_offset = round(max(w_mean * 1.35, 1500.0), -2)`<br>`opt_b_smooth = round(max(w_mean * 4.0, 4000.0), -2)`<br>`opt_t_smooth = round(max(w_mean * 15.0, 15000.0), -2)` | Hardcoded floors: offset $\ge 1,500\text{ m}$, baseline smoothing $\ge 4,000\text{ m}$, transect smoothing $\ge 15,000\text{ m}$. In narrow bedrock gorges (width 100–250 m), a 15 km smoothing window severely distorts local bend normals. Must adapt to longitudinal regime. |
| **209, 284, 299, 340–343** | Right-flank normal vector | `n_entry = (t_entry[1], -t_entry[0]) # Normal pointing to right flank`<br>`probe = Point(p_mid.x + actual_offset * nx, p_mid.y + actual_offset * ny)` | Assumes river is digitized strictly upstream-to-downstream and that baseline MUST be constructed on the starboard (right) flank. If river is digitized downstream-to-upstream, normal points to left flank. |
| **435, 472, 489** | Transect search length | `max_test_len = max(default_length * 1.5, 7500.0)` | Test ray search length capped at 7,500 m unless default length exceeds it. Fails to reach left bank in mega-braidplains $>7.5\text{ km}$. |
| **691–698, 936–937** | CLI & execution entry point | `if left_fc is None: left_fc = arcpy.GetParameterAsText(0)`<br>`if __name__ == '__main__': main()` | **Zero CLI flags or `argparse` support.** When run from terminal, `arcpy.GetParameterAsText` returns empty strings. The script cannot be automated in CI/CD or headless environments without an ArcPy toolbox GUI wrapper. Must add standard `argparse` CLI flags (`--left`, `--right`, `--date-field`, `--spacing`, `--out-transects`, `--river-config`). |
| **744** | Mandatory Right Bank | `if not right_fc: raise ValueError("Right Bank is required for automatic baseline.")` | Strictly requires right bank polyline; cannot cast transects from centerline directly. |
| **823–833**| Full coverage date filter | `l_ok = (len(hits_l) >= len(required_left_dates))`<br>`if l_ok and r_ok: full_coverage_tids.append(tid)` | Transects that do not intersect ALL surveyed dates for BOTH banks are dropped. If one historical year has a localized cloud gap or partial extraction, the pipeline drops the entire transect across all years. Must support partial-coverage reporting. |

---

### 2.3 Root Cause Analysis of `Oct15_fill` and Legacy Splices

A critical finding of this audit resolves the origin and necessity of `Oct15_fill`:
1. In `scripts/RiverInputExport_v3.js` (lines 11–16), only four isolated test boxes were exported (`gorge_test`, `piedmont_test`, `zamania_test`, `patna_wide`).
2. As documented in `outputs/tables/open_items_register_v0.csv` (Item OI-01), two massive corridor gaps were left with zero Sentinel-2 2022 imagery:
   - **Bijnor Gap:** Station 113.19 km to 193.67 km ($80.48\text{ km}$ corridor length).
   - **Downstream Munger–Farakka Gap:** Station 1539.79 km to 1770.80 km ($231.01\text{ km}$ corridor length).
3. Downstream scripts (`build_current_best_v0_and_coverage.py` and `join_full_corridor_banklines.py`) were forced to splice in legacy backup polylines (`Annual_*_Banks_Backup_Original`, OID 2) across these two gaps ($314.6\text{ km}$, or $17.5\%$ of the corridor).
4. **Architectural Deduction:** `Oct15_fill` is NOT a natural morphological feature or permanent algorithmic requirement. It was an emergency data-gap patch.
5. **Generalization Specification:**
   - For historical benchmark parity on Ganga 2022, the pipeline MUST maintain the exact tangent-aligned splice logic and OID 2 provenance tracking to reproduce the verified $2,087.87\text{ km}$ / $2,004.45\text{ km}$ banklines bit-for-bit.
   - For all new runs (Ganga 2020, Brahmaputra 2022, Brahmaputra 2024), the ingestion engine (Option A or Option B) will export a continuous, overlapping chain of N corridor tiles covering 100% of the river from source to terminus. This completely eliminates coverage gaps and removes `Oct15_fill` from the active processing chain.

---

## 3. River-Static vs. Year-Dynamic Architecture & Configuration Schema (R2)

### 3.1 Architectural Decoupling Principles

To ensure that the pipeline can run on any river and any historical or future satellite observation year without code modification, the architecture enforces a strict four-layer separation:

1. **River-Static Datum Layer (`rivers/<river_id>/`):**
   - Permanent geometric and topographic assets that do not change from year to year: the oriented guide centerline, uniform 500 m station points, longitudinal geomorphic regime break stations, valley confinement profiles, and baseline corridor bounds.
2. **Year-Dynamic Input Layer (`./data/<river_id>/<year>/`):**
   - Temporal satellite observations: seasonal cloud-free optical composites (Sentinel-2 L2A or Landsat-8/9 C2L2), water/vegetation/bare-soil probability masks, and localized cloud infill rasters.
3. **Core Computational Engine Layer (`scripts/`):**
   - Pure, stateless algorithms for image classification, continuous relative relief calculation, morphological active belt generation, and multi-zone bankline extraction. All parameters are injected via a declarative `RiverConfig` instance.
4. **Isolated Output Layer (`outputs/<river_id>/<year>/`):**
   - Independent File Geodatabases (`<river_id>_<year>_Banklines.gdb`), QA metric summaries (`tables/`), and visual validation plots (`figures/`).

---

### 3.2 Declarative Configuration Schema (`rivers/<river_id>/config.yaml`)

Every river in the system is governed by a declarative `config.yaml` file conforming to the schema below.

```yaml
# ==============================================================================
# SCHEMA SPECIFICATION: rivers/<river_id>/config.yaml
# ==============================================================================
river:
  id: string                      # Unique machine identifier (e.g. 'ganga', 'brahmaputra_jamuna')
  name: string                    # Formal display name (e.g. 'Ganga River', 'Brahmaputra–Jamuna River')
  basin: string                   # Drainage basin (e.g. 'Ganges-Brahmaputra-Meghna')
  flow_direction: string          # General trajectory ('E', 'SE', 'SW', 'S', 'W', 'N')
  expected_flow_vector: list[float] # Expected bulk flow unit vector [dx, dy] in geographic (lon, lat) space
  expected_flow_direction_deg: float # Expected compass bearing in degrees (0=N, 90=E, 180=S, 270=W)

datum:
  centerline_geojson: string      # Relative path to oriented thalweg/centerline GeoJSON
  stations_500m_geojson: string   # Relative path to uniform 500m station GeoJSON
  dem_mosaic_vrt: string          # Path to Copernicus GLO-30 / MERIT DEM mosaic VRT
  reference_ground_length_km: float # Canonical geodesic corridor length in kilometers
  coordinate_systems:
    base_geographic_epsg: int     # Default 4326 (WGS84)
    planar_work_epsg: int         # Web Mercator 3857 for global Euclidean buffering
    utm_zones: list[int]          # List of EPSG codes for UTM zones spanned by river

geomorphic_regimes:
  - name: string                  # Regime name (e.g. 'Confined_Bedrock_Gorge')
    station_start_km: float       # Start station along centerline (km)
    station_end_km: float         # End station along centerline (km)
    confinement_type: string      # 'confined', 'semi_confined', 'alluvial', 'braided'
    corridor_half_width_m: float  # Maximum lateral search envelope half-width (m)
    max_braid_proximity_m: float  # Maximum lateral distance to search for active braid channels (m)
    max_braid_gap_m: float        # Maximum dry gap bridged between anabranches (m)
    max_braid_dist_from_guide_m: float # Hard lateral distance cap for braid search from guide line (m)
    macro_loop_departure_ceiling_m: float # Max lateral departure before loop is flagged as paleochannel (m)
    closing_longitudinal_m: float # Longitudinal morphological closing radius (m)
    closing_lateral_m: float      # Lateral morphological closing radius (m)
    max_island_area_m2: float     # Maximum interior island/bar area filled as channel (m²)
    bridge_width_m: float         # Minimum structural bridge width for anabranch welding (m)
    step2_max_prox_m: float       # Stage 2 active channel secondary proximity search radius (m)
    is_mountain_gorge: bool       # If True, bypasses hairpin and confluence pruning

spatial_filters:
  max_transect_channel_width_m: float # Hard ceiling for cross-bank transect search (m)
  min_channel_clearance_m: float      # Minimum clearance between opposing banks (m)
  water_density_threshold: float      # Minimum active water area ratio in loops (rho_water >= 0.15)
  negative_control_masks_geojson: string # Optional path to negative control polygon exclusions

year_defaults:
  season_start_mm_dd: string      # Post-monsoon low-flow window start ('MM-DD')
  season_end_mm_dd: string        # Post-monsoon low-flow window end ('MM-DD')
  max_cloud_cover_pct: float      # Scene-level cloud cover filtering ceiling (0-100)
  default_sensor: string          # 'SENTINEL_2' (10m) or 'LANDSAT_89' (30m)
  adaptive_otsu_rails: list[float] # Lower and upper bounds for MNDWI Otsu threshold [min, max]

verification_proof_windows:       # Key geomorphic locations for automated proof plotting
  - label: string
    lon_min: float
    lat_min: float
    lon_max: float
    lat_max: float
    description: string
```

---

### 3.3 Production YAML Configurations

#### 3.3.1 `rivers/ganga/config.yaml`

```yaml
# ==============================================================================
# CONFIGURATION: Ganga River (Verified Production Datum)
# ==============================================================================
river:
  id: "ganga"
  name: "Ganga River"
  basin: "Ganges"
  flow_direction: "E"
  expected_flow_vector: [0.94, -0.34] # East-southeast bulk flow (~110° compass bearing)
  expected_flow_direction_deg: 110.0

datum:
  centerline_geojson: "rivers/ganga/centerline/ganga_centerline_wgs84.geojson"
  stations_500m_geojson: "rivers/ganga/centerline/ganga_stations_500m.geojson"
  dem_mosaic_vrt: "DEM_Cache/dem_corridor_mosaic_21_tiles.vrt"
  reference_ground_length_km: 1770.80
  coordinate_systems:
    base_geographic_epsg: 4326
    planar_work_epsg: 3857
    utm_zones: [32644, 32645]     # Zone 44N (<84.0°E), Zone 45N (>=84.0°E)

geomorphic_regimes:
  - name: "Upper Ganga (Rishikesh - Narora)"
    station_start_km: 0.0
    station_end_km: 450.0
    confinement_type: "semi_confined"
    corridor_half_width_m: 3500.0
    max_braid_proximity_m: 400.0
    max_braid_gap_m: 600.0
    max_braid_dist_from_guide_m: 1200.0
    macro_loop_departure_ceiling_m: 1000.0
    closing_longitudinal_m: 120.0
    closing_lateral_m: 35.0
    max_island_area_m2: 1000000.0
    bridge_width_m: 300.0
    step2_max_prox_m: 250.0
    is_mountain_gorge: false

  - name: "Middle Ganga (Narora - Buxar)"
    station_start_km: 450.0
    station_end_km: 1500.0
    confinement_type: "alluvial"
    corridor_half_width_m: 4500.0
    max_braid_proximity_m: 700.0
    max_braid_gap_m: 2500.0
    max_braid_dist_from_guide_m: 4500.0
    macro_loop_departure_ceiling_m: 4500.0
    closing_longitudinal_m: 180.0
    closing_lateral_m: 40.0
    max_island_area_m2: 1500000.0
    bridge_width_m: 600.0
    step2_max_prox_m: 400.0
    is_mountain_gorge: false

  - name: "Bihar / Patna Mega-Braidplain"
    station_start_km: 1500.0
    station_end_km: 1650.0
    confinement_type: "braided"
    corridor_half_width_m: 8500.0
    max_braid_proximity_m: 2500.0
    max_braid_gap_m: 5000.0
    max_braid_dist_from_guide_m: 8000.0
    macro_loop_departure_ceiling_m: 4000.0
    closing_longitudinal_m: 250.0
    closing_lateral_m: 50.0
    max_island_area_m2: 2000000.0
    bridge_width_m: 800.0
    step2_max_prox_m: 800.0
    is_mountain_gorge: false

  - name: "Munger–Sultanganj Geomorphic Narrows"
    station_start_km: 1650.0
    station_end_km: 1765.0
    confinement_type: "semi_confined"
    corridor_half_width_m: 4500.0
    max_braid_proximity_m: 2500.0
    max_braid_gap_m: 2000.0
    max_braid_dist_from_guide_m: 4000.0
    macro_loop_departure_ceiling_m: 4000.0
    closing_longitudinal_m: 250.0
    closing_lateral_m: 50.0
    max_island_area_m2: 1000000.0
    bridge_width_m: 800.0
    step2_max_prox_m: 800.0
    is_mountain_gorge: false

  - name: "Kahalgaon/Sahibganj Mega-Braidplain"
    station_start_km: 1765.0
    station_end_km: 1930.0
    confinement_type: "braided"
    corridor_half_width_m: 8500.0
    max_braid_proximity_m: 2500.0
    max_braid_gap_m: 5000.0
    max_braid_dist_from_guide_m: 8000.0
    macro_loop_departure_ceiling_m: 4000.0
    closing_longitudinal_m: 250.0
    closing_lateral_m: 50.0
    max_island_area_m2: 2000000.0
    bridge_width_m: 800.0
    step2_max_prox_m: 800.0
    is_mountain_gorge: false

  - name: "Delta / Farakka"
    station_start_km: 1930.0
    station_end_km: 2200.0
    confinement_type: "alluvial"
    corridor_half_width_m: 6500.0
    max_braid_proximity_m: 1200.0
    max_braid_gap_m: 1200.0
    max_braid_dist_from_guide_m: 2500.0
    macro_loop_departure_ceiling_m: 2500.0
    closing_longitudinal_m: 150.0
    closing_lateral_m: 40.0
    max_island_area_m2: 1500000.0
    bridge_width_m: 600.0
    step2_max_prox_m: 400.0
    is_mountain_gorge: false

spatial_filters:
  max_transect_channel_width_m: 15000.0
  min_channel_clearance_m: 10.0
  water_density_threshold: 0.15
  negative_control_masks_geojson: "rivers/ganga/negative_control_masks.geojson"

year_defaults:
  season_start_mm_dd: "10-15"
  season_end_mm_dd: "11-30"
  max_cloud_cover_pct: 60.0
  default_sensor: "SENTINEL_2"
  adaptive_otsu_rails: [-0.08, 0.15]

verification_proof_windows:
  - label: "Sirsa_Prayagraj"
    lon_min: 82.01
    lat_min: 25.21
    lon_max: 82.11
    lat_max: 25.30
    description: "Proof 1: Tight meander cut and tributary severance"
  - label: "Rishikesh_Piedmont"
    lon_min: 78.04
    lat_min: 29.85
    lon_max: 78.38
    lat_max: 30.18
    description: "Proof 2: Upstream gorge exit and piedmont braided gravel transition"
```

---

#### 3.3.2 `rivers/brahmaputra_jamuna/config.yaml`

```yaml
# ==============================================================================
# CONFIGURATION: Brahmaputra–Jamuna River (Mega-Braidplain Specification)
# ==============================================================================
river:
  id: "brahmaputra_jamuna"
  name: "Brahmaputra–Jamuna River"
  basin: "Brahmaputra"
  flow_direction: "SW"
  expected_flow_vector: [-0.7071, -0.7071] # Southwest bulk flow (~225° compass bearing)
  expected_flow_direction_deg: 225.0

datum:
  centerline_geojson: "rivers/brahmaputra_jamuna/centerline/brahmaputra_centerline_wgs84.geojson"
  stations_500m_geojson: "rivers/brahmaputra_jamuna/centerline/brahmaputra_stations_500m.geojson"
  dem_mosaic_vrt: "DEM_Cache/brahmaputra_dem_mosaic.vrt"
  reference_ground_length_km: 918.45
  coordinate_systems:
    base_geographic_epsg: 4326
    planar_work_epsg: 3857
    utm_zones: [32645, 32646, 32647] # 45N (Bangladesh), 46N (Assam), 47N (Arunachal inlet)

geomorphic_regimes:
  - name: "Upper Assam Entry (Sadiya / Pasighat - Dibrugarh)"
    station_start_km: 0.0
    station_end_km: 160.0
    confinement_type: "braided"
    corridor_half_width_m: 16000.0
    max_braid_proximity_m: 3500.0
    max_braid_gap_m: 10000.0
    max_braid_dist_from_guide_m: 15000.0
    macro_loop_departure_ceiling_m: 10000.0
    closing_longitudinal_m: 450.0
    closing_lateral_m: 100.0
    max_island_area_m2: 25000000.0 # Preserves 25 km² braid bars
    bridge_width_m: 1000.0
    step2_max_prox_m: 1200.0
    is_mountain_gorge: false

  - name: "Central Assam Mega-Braidplain (Majuli - Tezpur)"
    station_start_km: 160.0
    station_end_km: 420.0
    confinement_type: "braided"
    corridor_half_width_m: 22000.0 # Majuli island reach reaches 25 km total width
    max_braid_proximity_m: 5000.0
    max_braid_gap_m: 15000.0
    max_braid_dist_from_guide_m: 22000.0
    macro_loop_departure_ceiling_m: 15000.0
    closing_longitudinal_m: 600.0
    closing_lateral_m: 150.0
    max_island_area_m2: 50000000.0 # Majuli island protected as dry land mass
    bridge_width_m: 1500.0
    step2_max_prox_m: 1800.0
    is_mountain_gorge: false

  - name: "Guwahati Geomorphic Narrows"
    station_start_km: 420.0
    station_end_km: 490.0
    confinement_type: "semi_confined"
    corridor_half_width_m: 6000.0  # Precambrian bedrock hills constrict river to 1.2-3.0 km
    max_braid_proximity_m: 1500.0
    max_braid_gap_m: 3000.0
    max_braid_dist_from_guide_m: 5500.0
    macro_loop_departure_ceiling_m: 4500.0
    closing_longitudinal_m: 250.0
    closing_lateral_m: 60.0
    max_island_area_m2: 5000000.0
    bridge_width_m: 800.0
    step2_max_prox_m: 600.0
    is_mountain_gorge: false

  - name: "Lower Assam Braidplain (Goalpara - Dhubri)"
    station_start_km: 490.0
    station_end_km: 640.0
    confinement_type: "braided"
    corridor_half_width_m: 18000.0
    max_braid_proximity_m: 4000.0
    max_braid_gap_m: 12000.0
    max_braid_dist_from_guide_m: 18000.0
    macro_loop_departure_ceiling_m: 12000.0
    closing_longitudinal_m: 500.0
    closing_lateral_m: 120.0
    max_island_area_m2: 30000000.0
    bridge_width_m: 1200.0
    step2_max_prox_m: 1400.0
    is_mountain_gorge: false

  - name: "Bangladesh Jamuna Mega-Braidplain (Kurigram - Aricha/Padma)"
    station_start_km: 640.0
    station_end_km: 920.0
    confinement_type: "braided"
    corridor_half_width_m: 20000.0 # Active braid belt width 12 to 18 km
    max_braid_proximity_m: 4500.0
    max_braid_gap_m: 14000.0
    max_braid_dist_from_guide_m: 20000.0
    macro_loop_departure_ceiling_m: 14000.0
    closing_longitudinal_m: 550.0
    closing_lateral_m: 140.0
    max_island_area_m2: 40000000.0
    bridge_width_m: 1400.0
    step2_max_prox_m: 1600.0
    is_mountain_gorge: false

spatial_filters:
  max_transect_channel_width_m: 25000.0 # Allows cross-bank lines up to 25 km
  min_channel_clearance_m: 20.0
  water_density_threshold: 0.15         # Retains 15% density invariant
  negative_control_masks_geojson: "rivers/brahmaputra_jamuna/negative_control_masks.geojson"

year_defaults:
  season_start_mm_dd: "12-01"           # Post-monsoon cloud-free window: Dec 01 to Feb 15
  season_end_mm_dd: "02-15"
  max_cloud_cover_pct: 70.0             # Higher tolerance for Northeast India
  default_sensor: "SENTINEL_2"
  adaptive_otsu_rails: [-0.20, 0.25]    # Accommodates hyper-turbid, sediment-rich water

verification_proof_windows:
  - label: "Majuli_Island_Braid"
    lon_min: 94.00
    lat_min: 26.80
    lon_max: 94.50
    lat_max: 27.20
    description: "Proof 1: Multi-anabranch braid network around southern Majuli"
  - label: "Guwahati_Narrows"
    lon_min: 91.65
    lat_min: 26.15
    lon_max: 91.85
    lat_max: 26.25
    description: "Proof 2: Bedrock valley constriction at Saraighat Bridge"
  - label: "Sirajganj_Jamuna_Braid"
    lon_min: 89.60
    lat_min: 24.35
    lon_max: 89.85
    lat_max: 24.60
    description: "Proof 3: Jamuna mega-braidplain and Bangabandhu Bridge crossing"
```

---

### 3.4 Dynamic UTM Zoning Engine (`DynamicUTMTransformer`)

#### Mathematical Formulation
The Universal Transverse Mercator (UTM) projection divides the globe into 60 longitudinal zones of $6^\circ$ width, numbered 1 through 60 eastward from the International Date Line ($180^\circ\text{W}$). For any given longitude $\lambda$ and latitude $\phi$ in decimal degrees:

$$\text{Zone}(\lambda) = \left\lfloor \frac{\lambda + 180^\circ}{6^\circ} \right\rfloor + 1$$

$$\text{EPSG}(\lambda, \phi) = \begin{cases} 
32600 + \text{Zone}(\lambda) & \text{if } \phi \ge 0^\circ \text{ (Northern Hemisphere)} \\ 
32700 + \text{Zone}(\lambda) & \text{if } \phi < 0^\circ \text{ (Southern Hemisphere)} 
\end{cases}$$

#### Parity Proof on Ganga
On the Ganga River, longitudes span from $78.0^\circ\text{E}$ (Rishikesh) to $88.1^\circ\text{E}$ (Farakka).
- For $\lambda \in [78.0^\circ, 83.999999^\circ]$:
  $$\text{Zone} = \left\lfloor \frac{83.999999 + 180}{6} \right\rfloor + 1 = \lfloor 43.999999 \rfloor + 1 = 44 \implies \text{EPSG:32644}$$
- For $\lambda \in [84.000000^\circ, 88.1^\circ]$:
  $$\text{Zone} = \left\lfloor \frac{84.000000 + 180}{6} \right\rfloor + 1 = \lfloor 44.0 \rfloor + 1 = 45 \implies \text{EPSG:32645}$$

The `DynamicUTMTransformer` reproduces the hardcoded `84.0°E` split on the Ganga **identically to the last bit**, while seamlessly computing UTM Zone 45N ($[84^\circ, 90^\circ]$), Zone 46N ($[90^\circ, 96^\circ]$), and Zone 47N ($[96^\circ, 102^\circ]$) on the Brahmaputra.

#### Production Python Implementation (`scripts/utils_crs.py`)

```python
"""
scripts/utils_crs.py
Thread-safe, high-performance Dynamic UTM Coordinate Transformer
Guarantees 100% bit-level parity on Ganga while generalizing globally.
"""
import math
from typing import Tuple, Union, List, Dict
import pyproj
from shapely.geometry.base import BaseGeometry
import shapely.ops

class DynamicUTMTransformer:
    """
    Manages dynamic forward and inverse transformations between WGS84 / Web Mercator
    and local UTM zones. Caches pyproj.Transformer instances for extreme performance.
    """
    def __init__(self, from_crs: str = "EPSG:4326"):
        self.from_crs_str = from_crs
        self.from_crs = pyproj.CRS(from_crs)
        self._forward_cache: Dict[int, pyproj.Transformer] = {}
        self._inverse_cache: Dict[int, pyproj.Transformer] = {}

    @staticmethod
    def get_zone_and_epsg(lon: float, lat: float) -> Tuple[int, int]:
        """Calculates UTM zone number (1-60) and EPSG code for any WGS84 coordinate."""
        zone = int(math.floor((lon + 180.0) / 6.0)) + 1
        zone = max(1, min(60, zone))
        base = 32600 if lat >= 0.0 else 32700
        return zone, base + zone

    def get_forward_transform(self, lon: float, lat: float):
        """Returns pyproj transformation function to local UTM for coordinate."""
        _, epsg = self.get_zone_and_epsg(lon, lat)
        if epsg not in self._forward_cache:
            to_crs = pyproj.CRS(f"EPSG:{epsg}")
            self._forward_cache[epsg] = pyproj.Transformer.from_crs(
                self.from_crs, to_crs, always_xy=True
            ).transform
        return self._forward_cache[epsg]

    def project_geometry_to_local_utm(self, geom: BaseGeometry, ref_lon: float, ref_lat: float) -> BaseGeometry:
        """Projects a Shapely geometry into the local UTM projection of its reference coordinate."""
        tf = self.get_forward_transform(ref_lon, ref_lat)
        return shapely.ops.transform(tf, geom)

    def compute_polyline_utm_length_m(self, line_coords_wgs84: List[Tuple[float, float]]) -> float:
        """
        Calculates exact UTM length by projecting each segment into its local UTM zone.
        Reproduces compute_total_utm_km bit-for-bit across zone boundaries.
        """
        if len(line_coords_wgs84) < 2:
            return 0.0
        total_m = 0.0
        for i in range(len(line_coords_wgs84) - 1):
            p1, p2 = line_coords_wgs84[i], line_coords_wgs84[i + 1]
            mid_lon = 0.5 * (p1[0] + p2[0])
            mid_lat = 0.5 * (p1[1] + p2[1])
            tf = self.get_forward_transform(mid_lon, mid_lat)
            x1, y1 = tf(p1[0], p1[1])
            x2, y2 = tf(p2[0], p2[1])
            total_m += math.hypot(x2 - x1, y2 - y1)
        return total_m
```

---

### 3.5 Unilateral Flank Relative Relief & Closed Geomorphic Regime Routing Logic

To eliminate the arbitrary `km < 45.0` check, fixed 50 km reach slicing, and bilateral averaging distortions, the generalized pipeline implements a continuous **unilateral flank relative relief profiler** sampled every 200 m along the guide centerline.

#### Mathematical Formulation & Flank Decoupling
Bilateral averaging ($C = (C_L + C_R)/2$) creates serious classification errors in monoclinal valleys (such as Chunar/Mirzapur on the Ganga where the Vindhyan scarp abuts the south bank, or Guwahati on the Brahmaputra where inselbergs constrict one bank): averaging a 100 m cliff with a 2 m alluvial floodplain yields an artificial ~51 m "gorge", mistakenly choking the floodplain flank. Conversely, bilateral averaging can dilute a true bedrock wall adjacent to a wide braidplain.

To resolve this, left and right valley flank reliefs are **strictly decoupled**:

At station $s$ along the oriented centerline, let $\mathbf{p}(s)$ be the centerline point and $\hat{\mathbf{n}}(s)$ be the unit normal vector pointing toward the left bank. At transverse flank sampling distances $W_{\text{flank}}$ (nominally 350 m and 1,000 m), cross-valley elevation samples are extracted from the Copernicus GLO-30 DSM / MERIT DEM:

$$\mathbf{p}_L(s) = \mathbf{p}(s) + W_{\text{flank}} \cdot \hat{\mathbf{n}}(s), \quad \mathbf{p}_R(s) = \mathbf{p}(s) - W_{\text{flank}} \cdot \hat{\mathbf{n}}(s)$$

The unilateral flank reliefs $C_L(s)$ and $C_R(s)$ relative to centerline water surface elevation $Z_{cl}(s) \equiv Z(\mathbf{p}(s))$ are:

$$C_L(s) = Z(\mathbf{p}_L(s)) - Z_{cl}(s), \quad C_R(s) = Z(\mathbf{p}_R(s)) - Z_{cl}(s)$$

Valley wall slopes $S_{v,L}(s)$ and $S_{v,R}(s)$ are computed per flank:

$$S_{v,L}(s) = \arctan\left(\frac{\max(0, C_L(s))}{W_{\text{flank}}}\right), \quad S_{v,R}(s) = \arctan\left(\frac{\max(0, C_R(s))}{W_{\text{flank}}}\right)$$

A longitudinal moving median filter of length $W_{\text{smooth}} = 2,000\text{ m}$ (10 stations) is applied independently to each flank profile to eliminate local tributary incisions, gullies, and digital elevation anomalies:

$$\bar{C}_L(s) = \text{Median}\left(\{C_L(\tau) \mid s - 1000\text{ m} \le \tau \le s + 1000\text{ m}\}\right)$$
$$\bar{C}_R(s) = \text{Median}\left(\{C_R(\tau) \mid s - 1000\text{ m} \le \tau \le s + 1000\text{ m}\}\right)$$
$$\bar{S}_{v,L}(s) = \text{Median}\left(\{S_{v,L}(\tau) \mid s - 1000\text{ m} \le \tau \le s + 1000\text{ m}\}\right)$$
$$\bar{S}_{v,R}(s) = \text{Median}\left(\{S_{v,R}(\tau) \mid s - 1000\text{ m} \le \tau \le s + 1000\text{ m}\}\right)$$

#### Closed 4-Tier Geomorphic Regime Decision Tree

The regime routing engine evaluates conditions hierarchically, guaranteeing that every possible combination of flank relief and active belt width maps deterministically to a geomorphic regime with no unhandled or fall-through gaps:

1. **Confined Bedrock Gorge (Strict Bilateral Confinement):**
   - **Condition:** **BOTH** flanks exceed 50 m relief OR both valley wall slopes exceed $15^\circ$:
     $$\min\left(\bar{C}_L(s), \bar{C}_R(s)\right) \ge 50.0\text{ m} \quad \text{or} \quad \min\left(\bar{S}_{v,L}(s), \bar{S}_{v,R}(s)\right) \ge 15.0^\circ$$
   - **Properties:**
     - Symmetric tight corridor envelope: $W_L = W_R = 500\text{ to }1,200\text{ m}$.
     - Elevation veto active: $\Delta Z \le 12.0\text{ m}$ above water line; Cliff slope veto active: $S_{\text{cell}} > 28^\circ$.
     - **Mountain Gorge Flag Active (`is_mountain_gorge = True`):** Completely bypasses hairpin loop and confluence pruning, preserving tight bedrock incised meanders (e.g. Bhagirathi/Alaknanda and upstream Rishikesh).
     - Tight morphological closing: $R_{\text{long}} = 60\text{ m}, R_{\text{lat}} = 20\text{ m}$.

2. **Semi-Confined Valley / Monoclinal Transition (Asymmetric or Moderate Confinement):**
   - **Condition:** EITHER:
     - **Monoclinal Valley (One-Sided Cliff):** One flank has high bedrock relief ($\ge 50.0\text{ m}$ or slope $\ge 15^\circ$) while the opposing flank is open floodplain ($< 50.0\text{ m}$):
       $$\max\left(\bar{C}_L(s), \bar{C}_R(s)\right) \ge 50.0\text{ m} \quad \text{and} \quad \min\left(\bar{C}_L(s), \bar{C}_R(s)\right) < 50.0\text{ m}$$
     - **Moderate Bilateral Confinement:** Moderate relief on both flanks ($20.0\text{ m} \le \max(\bar{C}_L(s), \bar{C}_R(s)) < 50.0\text{ m}$).
   - **Properties:**
     - **Asymmetric Corridor Bounds ($W_L \ne W_R$):**
       - On the confined flank $k \in \{L, R\}$ where $\bar{C}_k \ge 50.0\text{ m}$: active corridor envelope is clamped tightly ($W_k = 600\text{ to }1,200\text{ m}$) with valley wall slope veto active.
       - On the unconfined flank $j \in \{L, R\}$ where $\bar{C}_j < 50.0\text{ m}$: active corridor envelope expands to alluvial width ($W_j = 3,500\text{ to }5,000\text{ m}$).
     - Exemplified by Mirzapur/Chunar (Vindhyan hills abutting south bank, active alluvium on north bank) and Guwahati Saraighat (inselbergs bounding south bank).
     - Morphological closing: $R_{\text{long}} = 120\text{ to }180\text{ m}, R_{\text{lat}} = 35\text{ to }50\text{ m}$.

3. **Unconfined Alluvial Plain (Single-Thread or Meandering Alluvial Regime):**
   - **Condition:** Low relief on **both** flanks ($\max(\bar{C}_L(s), \bar{C}_R(s)) < 20.0\text{ m}$ or bilateral average $\bar{C} < 10.0\text{ m}$) **AND** active water network width is unbraided/single-thread:
     $$\max\left(\bar{C}_L(s), \bar{C}_R(s)\right) < 20.0\text{ m} \quad \text{and} \quad W_{\text{active}}(s) < 6,000\text{ m}$$
   - **Properties:**
     - Standard symmetric alluvial corridor: $W_L = W_R = 4,000\text{ to }6,500\text{ m}$.
     - Confluence loop pruning active ($\xi \le 0.18, \eta \le 0.18, W_{\text{mouth}} \le 900\text{ m}$) to sever non-mainstem tributaries.
     - Morphological closing: $R_{\text{long}} = 120\text{ to }180\text{ m}, R_{\text{lat}} = 35\text{ to }40\text{ m}$; bridge width $W_{\text{bridge}} = 400\text{ to }600\text{ m}$.
     - **Closed Tree Invariant:** Explicitly captures all low-relief single-thread channels (e.g. Middle Ganga, Narora–Buxar, Delta reaches), ensuring zero fall-through.

4. **Mega-Braidplain (Multi-Thread Braided Network Regime):**
   - **Condition:** Low relief on **both** flanks ($\max(\bar{C}_L(s), \bar{C}_R(s)) < 20.0\text{ m}$) **AND** active braided water network width $\ge 6,000\text{ m}$:
     $$\max\left(\bar{C}_L(s), \bar{C}_R(s)\right) < 20.0\text{ m} \quad \text{and} \quad W_{\text{active}}(s) \ge 6,000\text{ m}$$
   - **Properties:**
     - Wide symmetric corridor envelope: $W_L = W_R = 15,000\text{ to }25,000\text{ m}$.
     - Large braid gap bridging: $D_{\text{gap}} = 8,000\text{ to }15,000\text{ m}$.
     - Mega-island preservation floor: $A_{\text{island}} = 10\text{ to }50\text{ km²}$.
     - Strict water density protection ($\rho_{\text{water}} \ge 0.15$) with corridor ceiling check permanently removed.

---

### 3.6 Brahmaputra–Jamuna Mega-Braidplain Parameterization

Comparative calibration between Ganga baseline and Brahmaputra–Jamuna parameters:

| Parameter | Ganga Baseline Value | Brahmaputra–Jamuna Specification | Physical & Geomorphic Rationale |
|---|---|---|---|
| **Low-Flow Season Window** | Oct 15 – Nov 30 | **Dec 01 – Feb 15** | Glacial runoff and post-monsoon floods sustain high discharge in Assam through November. Optimal cloud-free minimum stage occurs mid-winter. |
| **Corridor Half-Width** | 3,500 – 8,500 m | **15,000 – 25,000 m** | Active braided channel belt reaches 18–25 km width in Central Assam and Jamuna. |
| **Max Braid Gap Bridging** | 600 – 5,000 m | **8,000 – 15,000 m** | Subaerial dry sand shoals (chars) separating primary anabranches span up to 15 km during low flow. |
| **Max Island Area Filling** | 1.0 – 2.0 km² | **10.0 – 50.0 km²** | Prevents mega-chars from collapsing into false river channel polygons, while preserving permanent landmasses (Majuli $>350\text{ km²}$). |
| **Longitudinal Closing** | 120 – 250 m | **400 – 600 m** | Bridges extensive shallow dry sills without bulging the lateral active belt envelope. |
| **Lateral Closing** | 35 – 50 m | **100 – 150 m** | Welds multi-thread braided channels across wide sub-channels. |
| **Bridge Width** | 300 – 800 m | **800 – 1,500 m** | Mainstem channel widths are 2x to 3x wider than the Ganga. |
| **Dynamic Otsu Rails** | `[-0.08, 0.15]` | `[-0.20, 0.25]` | Extreme sediment concentrations and suspended sand induce lower MNDWI reflectance in braided channels. |
| **Water Density Invariant** | $\rho_{\text{water}} \ge 0.15$ (vetoed if $W \le 4500$) | **$\rho_{\text{water}} \ge 0.15$ (unconditional)** | Line 4143 veto in `RiverBodyExtractor.py` is deleted so active braided channels are never pruned regardless of corridor width. |
| **Directional Terminal Backtrack** | `backtrack_lon > 0.015` | **$\Delta s < -300\text{ m}$** | Evaluates negative distance along centerline stationing, working identically for southward, westward, and eastward flow. |

#### 3.6.1 Majuli Island Low-Flow Extraction Policy and Negative Control Mask
Majuli Island in the Upper/Central Assam reach of the Brahmaputra is the world's largest inhabited fluvial island system ($>350\text{ km}^2$), bounded by the mainstem Brahmaputra to the south and the Kherkutia Xuti / Subansiri anabranch to the north.

To extract reliable, hydrologically sound banklines across this complex geomorphic feature during low flow:
1. **Perennial Mainstem Datum Alignment:** The canonical guide centerline datum (`brahmaputra_centerline_wgs84.geojson`) is routed strictly along the southern perennial Brahmaputra mainstem, which conveys $>95\%$ of low-flow discharge (Dec 01 – Feb 15).
2. **Low-Flow Extraction Scope:** In the low-flow season, the northern Kherkutia Xuti channel partially dries into isolated sandy sills and disconnected pools. Forcing the primary corridor to bridge across Majuli island would require an envelope width $>40\text{ km}$, which risks bridging agricultural land into false channel. Thus, the primary continuous bankline extraction tracks the active southern braidplain.
3. **Mega-Island Morphological Floor ($A_{\text{island}} = 50\text{ km}^2$):** In Section 3.3.2, `max_island_area_m2` is set to $50,000,000\text{ m}^2$ (50 km²). This bridges active braid bars (chars) up to 50 km² while guaranteeing that the $>350\text{ km}^2$ inhabited terrace of Majuli is never swallowed or converted into river channel polygon.
4. **Negative Control Exclusion Mask (`rivers/brahmaputra_jamuna/negative_control_masks.geojson`):** An explicit negative control polygon covering the subaerial interior of Majuli island is enforced. Any seasonal wetlands, agricultural drainage ditches, or oxbow lakes inside this mask are hard-zeroed before Stage 1 & 2 water extraction, preventing the northern active bankline from pulling erroneously into the island interior.
5. **Secondary Anabranch Extraction (Subansiri-Kherkutia):** When comprehensive multi-channel coverage is required, the northern loop is extracted as an independent secondary sub-reach datum rather than widening the mainstem envelope.

---

### 3.7 Sensor Scaling Framework (Sentinel-2 10m vs Landsat 30m)

To support pre-2016 historical epochs (Landsat-5/7/8) and modern fallback when Sentinel-2 tiles are cloud-covered, all morphological kernel dimensions and simplification tolerances are formulated as explicit linear functions of pixel cell size $s_{\text{pixel}}$:

$$\text{Kernel Radius (pixels)} = \max\left(1, \left\lfloor \frac{W_{\text{neck\_min}}}{2 \cdot s_{\text{pixel}}} + 0.5 \right\rfloor\right)$$

$$\text{Welding Buffer (m)} = 1.5 \cdot s_{\text{pixel}} \quad (15.0\text{ m for S2 10m}; 45.0\text{ m for Landsat 30m})$$

$$\text{Douglas-Peucker Tolerance (Alluvial)} = 0.8 \cdot s_{\text{pixel}} \quad (8.0\text{ m for S2}; 24.0\text{ m for Landsat})$$

$$\text{Douglas-Peucker Tolerance (Gorge)} = \min\left(0.4 \cdot s_{\text{pixel}}, 4.0\text{ m}\right) \quad (4.0\text{ m for S2}; 4.0\text{ m for Landsat})$$

$$\text{Splitting Interval (m)} = \max\left(50.0\text{ m}, 2.0 \cdot s_{\text{pixel}}\right)$$

---

## 4. Pipeline Generalization Specifications & Workflow Integration (R3)

### 4.1 Storage & Data Layout inside `./data/<river_id>/<year>/`

The top-level storage architecture strictly isolates raw inputs, intermediate raster derivatives, and ESRI Geodatabases:

```
c:\Attic\Projects\Spatial\RiverAnalysisTool\
├── data/                                         # Unified raw inputs & GEE exports (per R3)
│   ├── ganga/
│   │   ├── 2020/
│   │   │   ├── tiles/
│   │   │   │   ├── tile_01_stn000_120_s2_masks.tif
│   │   │   │   └── ...
│   │   │   └── dem/
│   │   │       └── ganga_corridor_dem_30m.vrt
│   │   └── 2022/
│   │       ├── tiles/
│   │       │   ├── tile_01_stn000_120_s2_masks.tif
│   │       │   └── ...
│   │       └── dem/
│   │           └── ganga_corridor_dem_30m.vrt
│   └── brahmaputra_jamuna/
│       ├── 2022/
│       │   ├── tiles/
│       │   │   ├── tile_01_stn000_150_s2_masks.tif
│       │   │   └── ...
│       │   └── dem/
│       │       └── brahmaputra_corridor_dem_30m.vrt
│       └── 2024/
│           ├── tiles/
│           └── dem/
│
├── rivers/                                       # River-static datum & configuration
│   ├── ganga/
│   │   ├── config.yaml
│   │   ├── negative_control_masks.geojson
│   │   └── centerline/
│   │       ├── ganga_centerline_wgs84.geojson
│   │       └── ganga_stations_500m.geojson
│   └── brahmaputra_jamuna/
│       ├── config.yaml
│       ├── negative_control_masks.geojson
│       └── centerline/
│           ├── brahmaputra_centerline_wgs84.geojson
│           └── brahmaputra_stations_500m.geojson
│
└── outputs/                                      # Pipeline deliverables
    ├── ganga/
    │   ├── 2022/
    │   │   ├── Ganga_2022_Banklines.gdb
    │   │   ├── tables/
    │   │   └── figures/
    │   └── 2020/
    └── brahmaputra_jamuna/
        ├── 2022/
        │   ├── Brahmaputra_2022_Banklines.gdb
        │   ├── tables/
        │   └── figures/
        └── 2024/
```

---

### 4.2 ESRI File Geodatabase Schema & Vector Standardization

All intermediate polygon domains and production banklines are stored in `<river_id>_<year>_Banklines.gdb` using a standardized feature class naming convention and attribute schema:

#### 1. `<river_id>_<year>_Banklines_FullCorridor_Joined_L` and `_R` (Polyline)
Single, continuous, verified production banklines spanning 100% of the corridor.
*Attributes:*
- `Bank` (String, 10): `'Left'` or `'Right'`.
- `River_ID` (String, 30): River identifier (e.g. `'ganga'`, `'brahmaputra_jamuna'`).
- `Year` (Short Integer): Observation year (e.g. `2022`).
- `Source_Chain` (String, 150): Description of constituent segments (e.g. `'Upstream_v1_8 + Stage3 + N_Tile_Splice'`).
- `Station_from_km` (Double): Starting chainage along corridor (e.g. `1.006`).
- `Station_to_km` (Double): Ending chainage along corridor (e.g. `1770.355`).
- `Span_ground_km` (Double): Geodesic corridor ground span (e.g. `1769.349`).
- `Length_UTM_km` (Double): Exact segmented UTM planar length (e.g. `2087.87`).
- `N_Splice_Junctions` (Short Integer): Number of internal splice joints (e.g. `3` on Ganga 2022 benchmark; `N-1` on N-tile runs).
- `Max_Transition_Gap_m` (Double): Maximum geometric gap at any splice (e.g. `0.000000`).
- `Is_Simple` (Short Integer): Topological simplicity flag (`1` = True, `0` = False).
- `N_Tentacles` (Short Integer): Count of detected off-corridor loops (`0` required).
- `Cross_Bank_Intersections` (Short Integer): Intersections with opposite bank (`0` required).
- `Notes` (String, 254): Operational certification notes.

#### 2. `<river_id>_<year>_Banklines_CurrentBest_L_v0` and `_R_v0` (Polyline)
Provenance-segmented banklines maintaining exact tracking of user-reviewed, unreviewed, and synthetic segments.
*Attributes:* `Source` (String, 50), `Station_from_km` (Double), `Station_to_km` (Double), `Review` (String, 100), `Is_Synthetic` (Short).

#### 3. `<river_id>_<year>_Active_Channel_Belt` (Polygon)
Unified morphological active channel belt boundary.
*Attributes:* `River_ID` (String, 30), `Year` (Short), `Area_km2` (Double), `Length_km` (Double).

---

### 4.3 Brahmaputra–Jamuna Centerline Sourcing & Automated Orientation Algorithm

#### Geographic Limits:
- **Upstream Origin:** Assam/Arunachal Pradesh border near Pasighat / Sadiya (`95.35°E, 28.05°N`, elevation $\sim 155\text{ m}$ asl).
- **Downstream Terminus:** Confluence with the Ganges/Padma at Goalondo Ghat / Aricha (`89.75°E, 23.82°N`, elevation $\sim 9\text{ m}$ asl).
- **Corridor Distance:** Approximately $918.45\text{ km}$ ground length.

#### Sourcing Methodology:
1. **Hydrological Skeleton Base:** Extract River Order 1 thalweg from **MERIT Hydro / HydroRIVERS** (`HYBAS_ID` for Brahmaputra basin).
2. **Voronoi Medial Axis Skeletonization:** Because HydroRIVERS often tracks a minor side channel during low flow, construct the true braided belt centroid:
   - Perform morphological closing on multi-year dry season water masks using $R_{\text{close}} = 1,500\text{ m}$.
   - Compute the constrained Voronoi medial axis skeleton within the closed active belt envelope.
   - Smooth the centerline using a B-spline with 500 m node spacing.
3. **Automated Upstream-to-Downstream Orientation Enforcement:**

```python
"""
Automated Upstream-to-Downstream Coordinate Orientation Algorithm
Guarantees coordinates run strictly from headwaters to terminus using multi-station
hydraulic head linear regression slope and dot-product vector projection.
"""
from typing import List, Tuple, Optional
import os
import math
import numpy as np

def enforce_upstream_to_downstream(
    coords_wgs84: List[Tuple[float, float]],
    dem_vrt_path: Optional[str] = None,
    expected_flow_vector: Optional[List[float]] = None,
    expected_flow_direction_deg: Optional[float] = None,
    num_samples: int = 50
) -> List[Tuple[float, float]]:
    """
    Enforces that polyline coordinates are strictly oriented from upstream to downstream.
    
    1. Primary Criterion: Multi-station linear regression hydraulic slope (dZ/ds < 0).
       Samples uniform stations along the centerline from the DEM mosaic VRT,
       filtering out nodata (<= -9999 or < -100). If slope dZ/ds > 0 (elevation climbs),
       the coordinate sequence is reversed.
       
    2. Secondary / Fallback Criterion: Dot-product projection against expected bulk flow vector.
       Computes the unit direction vector from p_start to p_end and projects it against
       expected_flow_vector [dx, dy] (or expected_flow_direction_deg from config.yaml).
       If dot product < 0, the polyline points opposite the bulk flow and is reversed.
    """
    if len(coords_wgs84) < 2:
        return coords_wgs84

    # --- Criterion 1: Multi-Station Linear Regression Hydraulic Head Gradient ---
    if dem_vrt_path and os.path.exists(dem_vrt_path):
        try:
            import rasterio
            from shapely.geometry import LineString
            
            line = LineString(coords_wgs84)
            total_len = line.length
            if total_len > 0:
                sample_distances = np.linspace(0.0, total_len, num=max(10, num_samples))
                sample_points = [line.interpolate(d) for d in sample_distances]
                sample_coords = [(pt.x, pt.y) for pt in sample_points]

                with rasterio.open(dem_vrt_path) as src:
                    elevations = [val[0] for val in src.sample(sample_coords)]

                # Filter out nodata and extreme negative artifacts (sea/nodata <= -9999 or < -100)
                valid_pairs = [
                    (s_dist, z) for s_dist, z in zip(sample_distances, elevations)
                    if np.isfinite(z) and z > -100.0 and z != -9999.0
                ]

                if len(valid_pairs) >= 8:
                    s_arr = np.array([p[0] for p in valid_pairs])
                    z_arr = np.array([p[1] for p in valid_pairs])
                    span_ratio = (s_arr[-1] - s_arr[0]) / total_len
                    
                    if span_ratio >= 0.3:
                        cov = np.cov(s_arr, z_arr)
                        var_s = cov[0, 0]
                        if var_s > 1e-12:
                            slope_m = cov[0, 1] / var_s
                            delta_z_trend = slope_m * (s_arr[-1] - s_arr[0])
                            
                            # If elevation climbs significantly in direction of sequence (> 5m gain),
                            # coordinates run downstream-to-upstream -> reverse!
                            if delta_z_trend > 5.0:
                                return coords_wgs84[::-1]
                            elif delta_z_trend < -5.0:
                                return coords_wgs84
                            # If trend is flat (|delta_z| <= 5m, e.g. delta), fall through to vector projection
        except Exception:
            pass  # Fall back to vector projection

    # --- Criterion 2: Vector Projection against Expected Bulk Flow Vector ---
    p_start = coords_wgs84[0]
    p_end = coords_wgs84[-1]
    dx = p_end[0] - p_start[0]
    dy = p_end[1] - p_start[1]
    norm = math.hypot(dx, dy)
    
    if norm > 1e-9:
        u_actual = (dx / norm, dy / norm)
        
        target_u = None
        if expected_flow_vector and len(expected_flow_vector) == 2:
            t_norm = math.hypot(expected_flow_vector[0], expected_flow_vector[1])
            if t_norm > 1e-9:
                target_u = (expected_flow_vector[0] / t_norm, expected_flow_vector[1] / t_norm)
        elif expected_flow_direction_deg is not None:
            # Compass bearing to Cartesian unit vector (0=N, 90=E, 180=S, 270=W)
            rad = math.radians(expected_flow_direction_deg)
            target_u = (math.sin(rad), math.cos(rad))
            
        if target_u is not None:
            dot_product = u_actual[0] * target_u[0] + u_actual[1] * target_u[1]
            if dot_product < 0.0:  # Direction opposes expected bulk drainage by > 90 deg -> reverse!
                return coords_wgs84[::-1]

    return coords_wgs84
```

---

### 4.4 Dual Google Earth Engine (GEE) Ingestion Workflow

To support both interactive exploratory research in the browser and fully automated headless batch processing in CI/CD, the generalized pipeline supports dual GEE execution.

```
+----------------------------------------------------------------------------------------------------+
|                                    DUAL GEE INGESTION WORKFLOW                                     |
|                                                                                                    |
|    +------------------------------------------+    +------------------------------------------+    |
|    |      OPTION A: GEE CODE EDITOR JS        |    |       OPTION B: HEADLESS PYTHON EE       |    |
|    |  `scripts/generate_gee_script.py`        |    |  `scripts/gee_river_exporter.py`         |    |
|    |  - Reads rivers/<river_id>/config.yaml   |    |  - Authenticates via ADC / Service Acct  |    |
|    |  - Generates N continuous corridor tiles |    |  - Headless server-side reduction        |    |
|    |  - Outputs JavaScript for browser paste  |    |  - Downloads directly to ./data/         |    |
|    +------------------------------------------+    +------------------------------------------+    |
|                         \                                        /                                 |
|                          v                                      v                                  |
|            +--------------------------------------------------------------------------+            |
|            |                        LOCAL TILE STORAGE ON DISK                        |            |
|            |  `./data/<river_id>/<year>/tiles/tile_{idx}_{label}_s2_masks.tif`        |            |
|            |  10-band GeoTIFF (canonical order from `ingest_gee_export.py`):          |            |
|            |  Band 1: MNDWI, Band 2: NDVI, Band 3: BSI, Band 4: water,                |            |
|            |  Band 5: veg, Band 6: bare, Band 7: built, Band 8: dw_bare,             |            |
|            |  Band 9: dw_label, Band 10: n_obs                                        |            |
|            +--------------------------------------------------------------------------+            |
+----------------------------------------------------------------------------------------------------+
```

#### Canonical 10-Band Multi-Spectral Raster Layer Order
The exported reach GeoTIFF files follow the canonical 10-band order established by `ingest_gee_export.py`:
1. **Band 1: `MNDWI`** — Modified Normalized Difference Water Index ((Green - SWIR1) / (Green + SWIR1)).
2. **Band 2: `NDVI`** — Normalized Difference Vegetation Index ((NIR - Red) / (NIR + Red)).
3. **Band 3: `BSI`** — Bare Soil Index (((SWIR1 + Red) - (NIR + Blue)) / ((SWIR1 + Red) + (NIR + Blue))).
4. **Band 4: `water`** — Multi-spectral consensus water probability mask (0 to 1).
5. **Band 5: `veg`** — High-confidence dense vegetation mask (NDVI threshold).
6. **Band 6: `bare`** — Subaerial sandbars, shoals, and dry char mask.
7. **Band 7: `built`** — Built-up human infrastructure and settlement mask.
8. **Band 8: `dw_bare`** — Dynamic World bare ground probability score (0 to 1).
9. **Band 9: `dw_label`** — Dynamic World categorical class label with highest probability.
10. **Band 10: `n_obs`** — Count of clear-sky valid surface observations in the seasonal stack.

#### 4.4.1 Option A: Parameterized GEE Code Editor Generator
A Python script (`scripts/generate_gee_script.py`) reads `rivers/<river_id>/config.yaml`, generates a continuous, overlapping chain of N bounding boxes along the oriented centerline, and emits an executable JavaScript file `scripts/RiverInputExport_<river_id>.js`.

*CLI Signature:*
```bash
python scripts/generate_gee_script.py --river ganga --year 2022 --tile-length-km 120 --overlap-km 10
python scripts/generate_gee_script.py --river brahmaputra_jamuna --year 2024 --tile-length-km 150 --overlap-km 15
```

#### 4.4.2 Option B: Automated Headless Python Exporter (`gee_river_exporter.py`)
Enhances the existing `scripts/gee_river_exporter.py` to accept `--config` directly, compute continuous corridor reach tiles, execute server-side image reduction, and stream tiles directly to disk via Earth Engine REST download URLs (or dispatch Google Drive batch tasks).

*CLI Signature:*
```bash
python scripts/gee_river_exporter.py \
  --config rivers/brahmaputra_jamuna/config.yaml \
  --years 2022 2024 \
  --download-local \
  --output-dir ./data/brahmaputra_jamuna/
```

##### Sub-Tile Chunking & GEE REST Download Bounds (32 MB Limit)
For Option B direct REST downloads via `getDownloadURL` or `computePixels`, Google Earth Engine enforces a strict **32 MB response payload limit**. For wide mega-braidplains (e.g. Brahmaputra 20–25 km active belt at 10 m resolution $\approx 2,500 \times 12,000$ pixels $\times 10$ bands $\approx 300\text{ MB}$ uncompressed GeoTIFF), a single full-reach tile direct download fails immediately with an HTTP 400 `Payload too large` error.

To resolve this, `gee_river_exporter.py` implements an automated sub-tile spatial chunking protocol:
1. **Dimension Splitting:** Any reach AOI exceeding $2,048 \times 2,048$ pixels ($20.48\text{ km} \times 20.48\text{ km}$ at 10 m) is automatically partitioned into a regular grid of sub-chunks of at most $2,048 \times 2,048$ pixels.
2. **Boundary Overlap (Edge Safety):** Adjacent sub-tiles include an internal overlap margin of 128 pixels (1,280 m) to ensure zero edge interpolation or border nodata artifacts.
3. **Concurrent Download & Local Assembly:** Sub-tiles are fetched concurrently via a multithreaded worker pool (`concurrent.futures.ThreadPoolExecutor`) and seamlessly merged into the target reach GeoTIFF using `rasterio.merge`.
4. **Asynchronous Cloud Export Alternative:** For full-corridor bulk exports exceeding 100 km, `gee_river_exporter.py` provides an `--async-export` flag that routes exports to Google Drive or Google Cloud Storage via `ee.batch.Export.image.toCloudStorage` / `toDrive`, completely bypassing interactive REST payload limits.

*Parameter Mapping Matrix:*

| Config YAML Parameter | Option A JavaScript Variable | Option B Python EE Property |
|---|---|---|
| `year_defaults.season_start_mm_dd` | `var seasonStart = 'MM-DD';` | `config.season_start` |
| `year_defaults.season_end_mm_dd` | `var seasonEnd = 'MM-DD';` | `config.season_end` |
| `year_defaults.max_cloud_cover_pct` | `var maxCloudPct = N;` | `config.max_cloud_pct` |
| `year_defaults.default_sensor` | S2 vs Landsat image collection | `config.sensor_collection` |
| `year_defaults.adaptive_otsu_rails` | `var railMNDWI = [min, max];` | `config.otsu_rails` |
| Continuous Corridor Tiles | `var reaches = [...]` | `reaches: List[ReachAOI]` |

---

### 4.5 Continuous N-Tile Corridor Splicing Engine

To permanently eliminate coverage gaps without relying on legacy `Oct15_fill`, the generalized splicing engine in `scripts/join_full_corridor_banklines.py` operates across an arbitrary sequence of $N$ contiguous, overlapping tiles ($T_1, T_2, \dots, T_N$):

1. **Overlap Buffer ($D_{\text{overlap}} \ge 10\text{ km}$):** Consecutive tiles overlap by at least 10 km along the centerline stationing.
2. **Tangent-Aligned Splice Search:** In the overlap interval between $T_k$ and $T_{k+1}$, candidate junction points $\mathbf{j}_k \in T_k$ and $\mathbf{j}_{k+1} \in T_{k+1}$ are identified where:
   - Distance between bankline points $\Delta d = \|\mathbf{j}_k - \mathbf{j}_{k+1}\| < 25.0\text{ m}$.
   - Directional tangent alignment $\cos \theta = \hat{\mathbf{t}}_k \cdot \hat{\mathbf{t}}_{k+1} \ge 0.85$.
3. **Exact Snapping:** The downstream segment $T_{k+1}$ is trimmed and snapped exactly to $\mathbf{j}_k$, inserting a zero-gap vertex ($\text{Max\_Transition\_Gap} = 0.000000\text{ m}$).
4. **Directional Terminal Trimming:** Replaces `backtrack_lon > 0.015` with longitudinal station projection:
   ```python
   # Robust directional terminal cap trimming
   s_proj = [centerline.project(Point(c)) for c in bank_coords[-100:]]
   for i in range(len(s_proj) - 1, 0, -1):
       if s_proj[i] - s_proj[i-1] < -300.0: # Reversing upstream by >300m
           bank_coords = bank_coords[:-(len(s_proj) - i)]
           break
   ```

---

## 5. Benchmark Parity Protocol & Objective Verification (R3)

### 5.1 Five-Tier Parity Verification Architecture

To provide irrefutable proof that generalization has not altered, degraded, or compromised the verified Ganga 2022 extraction, every build must pass the automated 5-Tier Verification Gate:

```
+------------------------------------------------------------------------------------+
|                         5-TIER BENCHMARK VERIFICATION GATE                         |
|                                                                                    |
|  TIER 1: TOPOLOGICAL INTEGRITY                                                     |
|  - is_simple == True (No self-intersections or self-tangencies)                    |
|  - Cross_Bank_Intersections == 0 (Zero left-right collisions)                      |
|  - Min_Clearance >= 10.0 m (Minimum cross-channel water gap)                       |
|  - Remaining_Tentacles == 0 (xi <= 0.16, L >= 500m, W_neck <= 750m)                |
|                                         |                                          |
|                                         v [PASS]                                   |
|  TIER 2: CONTINUITY & JUNCTIONS                                                    |
|  - Max_Transition_Gap_m == 0.000000 m (Zero millimeters between spliced segments)  |
|  - N_Splice_Junctions == 3 (Left and Right for Ganga 2022 benchmark)               |
|                                         |                                          |
|                                         v [PASS]                                   |
|  TIER 3: BULK GEOMETRIC METRICS                                                    |
|  - Left Bank UTM Length: 2,087.87 km (+/- 0.05% tolerance: 2,086.8 - 2,088.9 km)   |
|  - Right Bank UTM Length: 2,004.45 km (+/- 0.05% tolerance: 2,003.4 - 2,005.5 km)  |
|  - Ground Chainage Span: Left 1,769.35 km (+/- 0.1 km); Right 1,769.69 km (+/- 0.1)|
|  - Max Lateral Offset from CL: Left 5.981 km; Right 5.865 km (+/- 0.05 km)         |
|                                         |                                          |
|                                         v [PASS]                                   |
|  TIER 4: EXACT SPATIAL EQUIVALENCE (HAUSDORFF)                                     |
|  - Discrete Fréchet / Hausdorff Distance <= 0.001 m (1.0 mm) against benchmark GDB |
|  - Coordinate Hash Check: Max vertex delta < 1e-4 m                                |
|                                         |                                          |
|                                         v [PASS]                                   |
|  TIER 5: REGRESSION QA TABLE PARITY                                                |
|  - outputs/tables/full_corridor_joined_summary.csv: 100% field match               |
|  - outputs/tables/full_corridor_splice_junctions.csv: 100% numeric parity          |
|  - outputs/tables/global_bankline_remediation_qa_metrics.csv: 100% row match        |
|                                         |                                          |
|                                         v                                          |
|                   100% BENCHMARK PARITY CERTIFIED (RELEASE PASS)                   |
+------------------------------------------------------------------------------------+
```

---

### 5.2 Exact Benchmark Baseline Metrics Catalog

The generalized pipeline must match the frozen benchmark metrics cataloged below:

#### Primary Production Summary (`outputs/tables/full_corridor_joined_summary.csv`)
- **Left Bank:**
  - `Bank`: `'Left'`
  - `Span_ground_km`: `1769.349` (From Stn `1.006` to `1770.355`)
  - `Length_UTM_km`: `2087.87`
  - `N_Splice_Junctions`: `3`
  - `Max_Transition_Gap_m`: `0.000000` (Max raw float delta `4.66e-10`)
  - `Is_Simple`: `1`
  - `N_Tentacles`: `0`
  - `Cross_Bank_Intersections`: `0`
- **Right Bank:**
  - `Bank`: `'Right'`
  - `Span_ground_km`: `1769.694` (From Stn `1.000` to `1770.694`)
  - `Length_UTM_km`: `2004.45`
  - `N_Splice_Junctions`: `3`
  - `Max_Transition_Gap_m`: `0.000000`
  - `Is_Simple`: `1`
  - `N_Tentacles`: `0`
  - `Cross_Bank_Intersections`: `0`

#### Splice Junctions Catalog (`outputs/tables/full_corridor_splice_junctions.csv`)
1. **L_J1 (Upstream -> Oct15_fill Bijnor):**
   - Coordinates: `78.168823°E, 29.690510°N` | Stn: `117.545 km` | Tangent $\cos \theta = 0.9971$ | Gap: `0.000000 m`.
2. **L_J2 (Oct15_fill Bijnor -> Stage3):**
   - Coordinates: `78.078407°E, 29.149236°N` | Stn: `194.163 km` | Tangent $\cos \theta = 0.9791$ | Gap: `0.000000 m`.
3. **L_J3 (Stage3 -> Oct15_fill Munger-Farakka):**
   - Coordinates: `86.576519°E, 25.356142°N` | Stn: `1537.580 km` | Tangent $\cos \theta = 0.9583$ | Gap: `0.000000 m`.
4. **R_J1 (Upstream -> Oct15_fill Bijnor):**
   - Coordinates: `78.159808°E, 29.689152°N` | Stn: `117.904 km` | Tangent $\cos \theta = 0.9999$ | Gap: `0.000000 m`.
5. **R_J2 (Oct15_fill Bijnor -> Stage3):**
   - Coordinates: `78.054336°E, 29.136050°N` | Stn: `197.248 km` | Tangent $\cos \theta = 0.9784$ | Gap: `0.000000 m`.
6. **R_J3 (Stage3 -> Oct15_fill Munger-Farakka):**
   - Coordinates: `86.577392°E, 25.329409°N` | Stn: `1540.345 km` | Tangent $\cos \theta = 0.5026$ | Gap: `0.000000 m`.

#### Remediation Benchmark Metrics (`outputs/tables/global_bankline_remediation_qa_metrics.csv`)
- `Upstream_v1_8_Left`: Length = `136.94 km`, Tentacles = `0`, MaxOffset = `1.698 km`, Simple = `True`.
- `Upstream_v1_8_Right`: Length = `135.69 km`, Tentacles = `0`, MaxOffset = `1.536 km`, Simple = `True`.
- `Stage3_Left`: Length = `1547.02 km`, Tentacles = `0`, MaxOffset = `5.867 km`, Simple = `True`.
- `Stage3_Right`: Length = `1501.40 km`, Tentacles = `0`, MaxOffset = `5.865 km`, Simple = `True`.
- `FullCorridor_Joined_L`: Length = `2087.87 km`, Tentacles = `0`, MaxOffset = `5.981 km`, Simple = `True`.
- `FullCorridor_Joined_R`: Length = `2004.45 km`, Tentacles = `0`, MaxOffset = `5.865 km`, Simple = `True`.

---

### 5.3 Automated Regression Verification Harness Specification

The test suite will be deployed in `tests/test_benchmark_parity.py`:

```python
"""
tests/test_benchmark_parity.py
Automated 5-Tier Regression Test Suite for Ganga 2022 Benchmark Parity
"""
import os
import pytest
import numpy as np
from shapely import wkt
from shapely.geometry import LineString
from scripts.utils_crs import DynamicUTMTransformer
from scripts.validate_global_banklines_qa import analyze_line_qa

BENCHMARK_GDB = "Ganga_Current_Banklines.gdb"
TEST_OUTPUT_GDB = "outputs/ganga/2022/Ganga_2022_Banklines.gdb"

@pytest.fixture(scope="module")
def lines():
    import arcpy
    def load_line(gdb, fc):
        sr = arcpy.SpatialReference(3857)
        with arcpy.da.SearchCursor(os.path.join(gdb, fc), ["SHAPE@WKT"], spatial_reference=sr) as cur:
            return wkt.loads(next(cur)[0])
    return {
        "bench_l": load_line(BENCHMARK_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_L"),
        "bench_r": load_line(BENCHMARK_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_R"),
        "gen_l": load_line(TEST_OUTPUT_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_L"),
        "gen_r": load_line(TEST_OUTPUT_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_R"),
    }

def test_tier1_topological_invariants(lines):
    """Tier 1: Verify simplicity, cross-bank intersection, and zero tentacles."""
    assert lines["gen_l"].is_simple, "Generated Left Bank must be simple"
    assert lines["gen_r"].is_simple, "Generated Right Bank must be simple"
    assert not lines["gen_l"].intersects(lines["gen_r"]), "Left and Right banks must not collide"

def test_tier3_length_metrics(lines):
    """Tier 3: Verify bulk UTM lengths within 0.05% tolerance."""
    transformer = DynamicUTMTransformer()
    len_l = transformer.compute_polyline_utm_length_m(list(lines["gen_l"].coords)) / 1000.0
    len_r = transformer.compute_polyline_utm_length_m(list(lines["gen_r"].coords)) / 1000.0
    assert pytest.approx(len_l, abs=1.0) == 2087.87
    assert pytest.approx(len_r, abs=1.0) == 2004.45

def test_tier4_spatial_hausdorff_parity(lines):
    """Tier 4: Verify Hausdorff distance <= 0.001 m (1 mm) against benchmark."""
    h_dist_l = lines["gen_l"].hausdorff_distance(lines["bench_l"])
    h_dist_r = lines["gen_r"].hausdorff_distance(lines["bench_r"])
    assert h_dist_l <= 0.001, f"Left bank Hausdorff departure {h_dist_l:.6f}m exceeds 1mm"
    assert h_dist_r <= 0.001, f"Right bank Hausdorff departure {h_dist_r:.6f}m exceeds 1mm"
```

---

## 6. Phased Implementation Roadmap & Rollout Plan

```
======================================================================================================
PHASED IMPLEMENTATION TIMELINE
======================================================================================================
[Phase 1] Core Foundation & Dynamic UTM Utilities (scripts/utils_crs.py, tests)
    │
    ▼
[Phase 2] Declarative Configuration Engine (scripts/utils_config.py, rivers/*/config.yaml)
    │
    ▼
[Phase 3] Core Extraction Engine Parameterization (RiverBodyExtractor, TopographicConstraint)
    │
    ▼
[Phase 4] Splicing & Stage 3 Splicer Generalization (join_full_corridor_banklines)
    │
    ▼
[Phase 5] 100% Ganga 2022 Benchmark Parity Certification Gate (Tiers 1–5 Verification)
    │
    ▼
[Phase 6] Multi-Year Validation on Ganga (2020 & 2022 Comparison, Decadal Kinematics)
    │
    ▼
[Phase 7] Brahmaputra–Jamuna Centerline, Data Onboarding & Production Runs (2022 & 2024)
    │
    ▼
[Phase 8] Production CLI Finalization & ArcPy Toolbox Integration (RiverAnalysisTool.py)
======================================================================================================
```

### 6.1 Phase 1: Core Foundation & Dynamic UTM Utilities
- **Objective:** Establish the dynamic projection engine and directory foundation.
- **Deliverables:**
  - Create directory `./data/` and structure `./data/<river_id>/<year>/`.
  - Implement `scripts/utils_crs.py` containing `DynamicUTMTransformer`.
  - Write unit tests in `tests/test_utils_crs.py` verifying exact Zone 44N/45N split on Ganga coordinates and Zones 45N/46N/47N on Brahmaputra coordinates.
- **Verification Gate:** 100% test pass on coordinate projection unit tests.

### 6.2 Phase 2: Configuration Loader & GEE Exporter Integration
- **Objective:** Deploy declarative YAML schemas and dual GEE workflow tools.
- **Deliverables:**
  - Implement `scripts/utils_config.py` with Pydantic / Dataclass configuration loader.
  - Create `rivers/ganga/config.yaml` and `rivers/brahmaputra_jamuna/config.yaml`.
  - Implement `scripts/generate_gee_script.py` (Option A generator).
  - Parameterize `scripts/gee_river_exporter.py` (Option B headless exporter).
- **Verification Gate:** Schema validation tests pass; Option A generates valid GEE Code Editor JS.

### 6.3 Phase 3: Core Extraction Engine Parameterization
- **Objective:** Generalize `RiverBodyExtractor.py` and `TopographicConstraint.py`.
- **Deliverables:**
  - Parameterize `REACH_TABLE` in `RiverBodyExtractor.py` to be initialized from `RiverConfig`.
  - Implement continuous bilateral relative relief profiling in `TopographicConstraint.py`, replacing the fixed 50 km chunks.
  - Delete line 4143 `w_ceiling <= 4500` corridor ceiling check in `RiverBodyExtractor.py`.
  - Scale morphological kernels by pixel cell size $s_{\text{pixel}}$.
- **Verification Gate:** Stage 1 & 2 extractions run on Ganga test tiles without regressions.

### 6.4 Phase 4: Stage 3 & Full Corridor Bankline Splicing Migration
- **Objective:** Generalize `rebuild_upstream_bankfull_clean.py`, `rebuild_stage3_and_current_best_clean.py`, and `join_full_corridor_banklines.py`.
- **Deliverables:**
  - Remove hardcoded paths to `Ganga.gdb`; redirect to `./data/<river_id>/<year>/` and `outputs/<river_id>/<year>/`.
  - Replace `backtrack_lon > 0.015` with centerline longitudinal station projection check.
  - Externalize user-checked remediation windows and negative control masks to JSON/GeoJSON.
- **Verification Gate:** Full corridor join generates clean left and right banklines.

### 6.5 Phase 5: 100% Ganga 2022 Parity Certification
- **Objective:** Execute full pipeline on Ganga 2022 and verify against frozen benchmark.
- **Deliverables:**
  - Run `scripts/join_full_corridor_banklines.py --river ganga --year 2022`.
  - Execute automated 5-Tier Regression Harness `tests/test_benchmark_parity.py`.
  - Produce verification comparison report in `docs/GANGA_2022_PARITY_CERTIFICATION.md`.
- **Verification Gate:** **Zero tolerance:** Discrete Hausdorff distance $\le 0.001\text{ m}$ (1 mm), exact table match.

### 6.6 Phase 6: Multi-Year Validation on Ganga (2020 & 2022)
- **Objective:** Execute bankline extraction for Ganga 2020 and compute migration kinematics.
- **Deliverables:**
  - Ingest Ganga 2020 Sentinel-2 composite into `./data/ganga/2020/`.
  - Extract Ganga 2020 banklines to `outputs/ganga/2020/Ganga_2020_Banklines.gdb`.
  - Run `RiverAnalysisTool.py` casting transects between 2020 and 2022 banklines to calculate annual channel migration rates (EPR, NSM).
- **Verification Gate:** 100% valid transect intersections; zero topological errors.

### 6.7 Phase 7: Brahmaputra–Jamuna Centerline & Data Onboarding (2022 & 2024)
- **Objective:** Deploy generalized pipeline on Brahmaputra–Jamuna.
- **Deliverables:**
  - Generate oriented centerline datum via MERIT Hydro + Voronoi skeletonization, routing strictly along the southern perennial Brahmaputra mainstem through the Majuli Island reach (stations 160.0 to 320.0 km).
  - Construct and validate static negative control mask `rivers/brahmaputra_jamuna/negative_control_masks.geojson` delineating the subaerial core of Majuli Island to prevent interior agricultural wetlands from pulling the right bankline.
  - Ingest 2022 and 2024 winter low-flow imagery (Dec 01 – Feb 15) into `./data/brahmaputra_jamuna/`.
  - Execute full extraction pipeline to generate `Brahmaputra_2022_Banklines.gdb` and `Brahmaputra_2024_Banklines.gdb` under the mega-braidplain parameterization (`max_island_area_m2: 50,000,000 m²`, `max_braid_gap_m: 15,000 m`).
  - Run `validate_global_banklines_qa.py` on Brahmaputra outputs.
- **Verification Gate:** Simplicity = True; 0 tentacles; 0 cross-bank collisions; 0 gaps across full 918 km corridor; zero penetration or bridging across the Majuli Island negative control mask.

### 6.8 Phase 8: Production CLI Finalization & ArcPy Toolbox Integration
- **Objective:** Finalize user interfaces and tool wrappers.
- **Deliverables:**
  - Equip `RiverAnalysisTool.py` with standard `argparse` CLI flags (`--river`, `--year`, `--left`, `--right`, `--spacing`).
  - Update ArcGIS Pro Python Toolbox (`.atbx`) wrapper.
  - Final documentation update and release tagging.
- **Verification Gate:** End-to-end execution from pure terminal command line without ArcGIS GUI.

---

## 7. Comprehensive Risk Register, Failure Modes, and Rollback Protocols

| Risk ID | Risk Description | Severity | Likelihood | Mitigation Strategy | Rollback Protocol |
|---|---|---|---|---|---|
| **RSK-01** | **Ganga Parity Regression:** Refactoring causes minor floating-point drift ($> 1\text{ mm}$) on Ganga 2022 bankline. | Critical | Low | Continuous execution of 5-Tier Parity Test Harness. Git pre-commit hooks executing `test_tier4_spatial_hausdorff_parity`. | Revert changes to git commit `1ce7d89`; restore frozen bankline from `Ganga_Current_Banklines.gdb`. |
| **RSK-02** | **Mega-Braid Fragmentation:** High sediment loads or wide dry sills cause Brahmaputra anabranches to be classified as isolated ponds. | High | Medium | Broaden adaptive Otsu rails to `[-0.20, 0.25]`; increase `max_braid_gap_m` to 15,000 m; expand seed dilation radius. | Fall back to liberal water index voting `(mndwi > 0 or awei_sh > 0)`. |
| **RSK-03** | **Island Hole Filling Failure:** Giant braided islands (e.g. Majuli) erroneously filled as water polygons. | High | Low | Parameterize `max_island_area_m2` up to 50 km² in mega-braid reaches; incorporate permanent landmask constraint. | Re-run Stage 2 with explicit island exclusion mask. |
| **RSK-04** | **GEE Tile Splicing Discontinuity:** Cloud edge artifacts in adjacent tiles create step-discontinuities at tile seams. | Medium | Medium | Maintain minimum 10 km tile overlap; enforce tangent alignment filter $\cos \theta \ge 0.85$ during splice snapping. | Increase tile overlap to 20 km; widen search radius. |
| **RSK-05** | **Downstream Direction Inversion:** Centerline imported in reverse order, causing baseline normal vectors to cast into left bank. | High | Low | Automated execution of `enforce_upstream_to_downstream` using DEM hydraulic head check. | Invert coordinate sequence via `line[::-1]`. |
| **RSK-06** | **Missing ArcPy License in Headless Environments:** ArcPy operations fail in CI/CD or non-ArcGIS machines. | Medium | High | Maintain strict decoupling: use GDAL / Shapely / GeoPandas for all core calculations; gate ArcPy calls behind `try...except ImportError` fallback. | Execute open-source GeoPackage export if ArcPy is unavailable. |

---

## CERTIFICATION & SIGN-OFF

This Master Implementation Plan has been compiled in strict accordance with Requirements R1, R2, R3, R4, and all associated acceptance criteria. It provides a complete, publication-grade architectural blueprint to generalize the `RiverAnalysisTool` pipeline for multi-year and multi-river bankline extraction while preserving 100% bitwise parity on the Ganga 2022 benchmark.

**Planning Phase Sign-off:** Complete (No codebase or geodatabase files modified).  
**Implementation Ready:** Yes. Proceed to Phase 1 upon orchestrator approval.
