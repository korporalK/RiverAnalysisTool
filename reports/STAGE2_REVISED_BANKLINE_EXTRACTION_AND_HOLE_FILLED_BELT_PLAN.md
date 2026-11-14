# Revised Stage 2 Bankline Extraction & Hole-Filled Belt Architecture Plan (v3)

**Document Reference**: `STAGE2_V3_REVISED_PLAN`  
**Date**: November 2, 2026  
**Status**: Ready for User Acceptance & Stage 3 Execution  
**Target Basin**: National Ganga River Basin (Rishikesh to West Bengal Border, 2,525 km)

---

## 1. Executive Summary & Paradigm Evolution

Following audit evaluations of the test reaches (Patna/Raghopur Diara, Zamania/Ghazipur, and Kachhla–Fatehgarh), a critical refinement has been established regarding how the active channel belt outer banklines interact with **channels leaving the main channel through narrow necks**:

1. **v1 Architecture (Unconstrained Exterior Tracing)**:
   - Tracked the raw exterior boundary of the closed belt $(A \oplus B) \ominus B$.
   - **Flaw**: Because the wetted bridge separating anabranch islands from the exterior was narrower than $2R = 2,400\text{ m}$, the negative erosion phase eroded the separating bridge. Internal holes collapsed into open exterior bays. Tracing traversed into these bays, following both the outer arc and the inner return edge, causing **22 U-turns in Reach B** and tracing tributary ditches in Reach A.
2. **v2 Architecture (Greedy Neck Pruning - Overly Broad)**:
   - Substituted all narrow necks ($d_{\text{neck}} \le 800\text{ m}$, loop $\ge 1,500\text{ m}$) with straight cutoff chords.
   - **Flaw**: While successfully eliminating the 3.7 km tributary peg in Reach A, it erroneously cut off legitimate anabranch loops (e.g., the 12.6 km Reach B loop), skipping valid channel area where the legacy bankline correctly followed the outer arc.
3. **v3 Architecture (Hole-Filled Closing + Topological Channel Disambiguation)**:
   - **Two-Ended Anabranches (Rejoining Downstream)**: The enclosed dry floodplain is classified as an internal island/bar inside the active belt. Holes in the positive dilation buffer are explicitly filled (`b_pos_filled = Polygon(b_pos.exterior)`) prior to negative erosion. The bankline follows exclusively the **outer arc**, eliminating the return line without cutting off the loop.
   - **One-Ended Tributaries (Dead-End / Drainage)**: Channels that do not rejoin downstream are pruned at the neck with tagged synthetic chords (`Is_Synthetic = 1`, `Gap_Length_m`), eliminating spurious tributary pegs.

---

## 2. Channel Classification at Narrow Necks

```mermaid
flowchart TD
    Start["Channel leaves main channel through narrow neck (w <= 800 m)"] --> TestRejoin{"Does channel rejoin mainstem downstream within reach?"}
    TestRejoin -- "YES (Both ends connected)" --> Anabranch["Rule 1a: ANABRANCH"]
    TestRejoin -- "NO (Dead-end / Tributary)" --> OneEnded["Rule 1b: ONE-ENDED TRIBUTARY"]
    
    Anabranch --> ActAnabranch["1. KEEP Channel in Active Belt<br/>2. Treat enclosed land as internal island/bar<br/>3. Fill hole in positive buffer (b_pos)<br/>4. Bankline follows OUTER arc only (no return line, no cutoff)"]
    OneEnded --> ActOneEnded["1. Cut at mouth neck with tagged chord (Is_Synthetic=1)<br/>2. Prune outward excursion from bankline<br/>3. Set In_Bankline_Domain = 0 on water features beyond neck"]
```

### Empirical Verification on Benchmark Reaches

| Metric / Parameter | Reach B Loop (Middle Left Bank, OID 426) | Reach A Peg (Left Bank, OIDs 1218 / 1539) |
| :--- | :--- | :--- |
| **Geographic Location** | $78.9692^\circ\text{E}, 27.8374^\circ\text{N}$ (Kachhla–Fatehgarh) | $83.1547^\circ\text{E}, 25.5028^\circ\text{N}$ (Zamania / Ghazipur) |
| **Neck Aperture Width** | **652.6 m** (between bifurcation tips) | **533.8 m** (across tributary mouth) |
| **Downstream Rejoin Location** | Rejoins mainstem at **$(79.0152^\circ\text{E}, 27.8321^\circ\text{N})$** | **Does NOT rejoin** (terminates in agricultural fields) |
| **Downstream Distance** | **4.57 km** (straight-line) / **6.58 km** (along outer arc) | N/A (Dead-end drainage ditch) |
| **Excursion Length** | 12.64 km out-and-back loop | 3.73 km out-and-back peg |
| **Applied Rule** | **Rule 1a (ANABRANCH)** | **Rule 1b (ONE-ENDED TRIBUTARY)** |
| **v3 Action** | Hole filled; outer arc preserved; 0 U-turns; 0 cutoffs | Mouth chord applied (`Is_Synthetic=1`, `Gap=533.1 m`); peg pruned |
| **Legacy Alignment** | Exactly tracks legacy outer left bank | Exactly tracks legacy bank (without the peg) |

---

## 3. Mathematical Diagnosis of Morphological Collapse

The classical morphological closing of binary water mask $A$ with disk structuring element $B$ of radius $R = 1,200\text{ m}$ is:
$$A \bullet B = (A \oplus B) \ominus B$$

1. **Dilation Phase ($A \oplus B$)**:
   - Expands all wetted pixels outward by $R = 1,200\text{ m}$.
   - At anabranch channels, the expansion bridges the channel mouth and confluence, enclosing the interior dry floodplain as an **internal topological hole** (Euler characteristic decrements by 1).
   - In Reach B, dilation correctly formed an internal hole of area **$1.00\text{ km}^2$** at $(78.9941^\circ\text{E}, 27.8291^\circ\text{N})$.
2. **Erosion Phase ($(A \oplus B) \ominus B$)**:
   - Erodes the boundary inward by $R = 1,200\text{ m}$.
   - **The Collapse**: Because the anabranch channel separating the internal hole from the outside was narrower than $2R = 2,400\text{ m}$, the negative erosion completely eroded the wetted corridor.
   - The hole breached outward and merged with the exterior boundary, converting the enclosed island into a deep, narrow-necked fjord/inlet.
3. **The Slicing Defect**:
   - Slicing algorithms extracting the Left Bank from $\partial ((A \oplus B) \ominus B)$ traced along the outer arc, entered the fjord, traced backwards along the inner edge of the anabranch, and exited back at the neck.
   - This created the **12.6 km spurious loop and retrograde U-turns**.
4. **The Architectural Remedy**:
   - Prior to erosion, the topological holes of $A \oplus B$ are explicitly filled:
     $$\text{FillHoles}(A \oplus B) = \bigcup_{k} \text{Polygon}(\partial (A \oplus B)_k)$$
   - Performing negative erosion on the filled domain:
     $$\text{Belt}_{\text{v3}} = \text{FillHoles}(A \oplus B) \ominus B$$
   - This guarantees that the dry land enclosed by anabranches remains permanently part of the active belt interior, forcing $\partial \text{Belt}_{\text{v3}}$ to track strictly along the outer perimeter.

---

## 4. Frozen v3 Algorithm Specification

```yaml
# ==============================================================================
# FROZEN STAGE 2 / STAGE 3 BANKLINE EXTRACTION CONFIGURATION (v3)
# ==============================================================================
pipeline_version: "3.0.0"
river_definition: "thalweg_continuity_50m_gap"
canal_prescreen:
  aspect_mrr_min: 8.0
  mean_width_max_m: 120.0
  width_cv_max: 0.35
  barrage_severance: true
morphology:
  closing_radius_m: 1200.0        # disk structuring element (bridges <= 2.4 km gaps)
  pre_erosion_hole_filling: true   # seals internal islands/bars; prevents return U-turns
  simplification_tolerance_m: 30.0 # Douglas-Peucker geodesic tolerance
one_ended_peg_pruner:
  neck_aperture_max_m: 800.0      # max chord distance bridging mouth neck
  min_excursion_len_m: 1500.0     # min outward loop length to prune
  min_length_to_neck_ratio: 4.0   # excursion length / neck width >= 4.0
  synthetic_tagging:
    is_synthetic_field: "Is_Synthetic"
    gap_length_field: "Gap_Length_m"
legacy_departure_audit:
  min_distance_threshold_m: 300.0
  min_length_threshold_m: 2000.0
coordinate_reference_systems:
  zone_44_w: "EPSG:32644 (UTM Zone 44N, Longitude < 84°E)"
  zone_45_e: "EPSG:32645 (UTM Zone 45N, Longitude >= 84°E)"
  storage_crs: "EPSG:3857 (WGS 1984 Web Mercator in Ganga.gdb)"
```

---

## 5. Multi-Reach Validation Results (v1 $\rightarrow$ v2 $\rightarrow$ v3)

All three benchmark reaches were executed under the exact frozen v3 pipeline without any reach-specific parameter tuning.

```
+--------------------------------------------------------------------------------------------------------+
|                                  VALIDATION METRICS SUMMARY TABLE                                      |
+------------------------------+-------+----------+----------+----------+---------+---------+------------+
| Reach                        | Bank  | v1 Len   | v2 Len   | v3 Len   | U-Turns | Pegs    | Crossings  |
+------------------------------+-------+----------+----------+----------+---------+---------+------------+
| Reach B (Kachhla-Fatehgarh)  | Left  | 65.51 km | 44.96 km | 47.38 km | 22 -> 0 | 2 -> 0  | 0 -> 0     |
|                              | Right | 45.84 km | 45.84 km | 45.84 km |  0 -> 0 | 0 -> 0  |            |
+------------------------------+-------+----------+----------+----------+---------+---------+------------+
| Reach A (Zamania-Ghazipur)   | Left  | 34.86 km | 31.66 km | 31.66 km |  2 -> 0 | 1 -> 0  | 0 -> 0     |
|                              | Right | 47.17 km | 47.17 km | 47.17 km |  0 -> 0 | 0 -> 0  |            |
+------------------------------+-------+----------+----------+----------+---------+---------+------------+
| Patna (Raghopur Diara)       | Left  | 61.52 km | 54.17 km | 54.17 km |  1 -> 0 | 0 -> 0  | 0 -> 0     |
|                              | Right | 47.50 km | 47.50 km | 47.50 km |  0 -> 0 | 0 -> 0  |            |
+------------------------------+-------+----------+----------+----------+---------+---------+------------+
```

### Key Analytical Takeaways
1. **Zero U-Turns Across All Reaches**: Retrograde movement exceeding 100 m dropped from 25 total in v1 to **0 across all three reaches** in v3.
2. **Zero Pegs Across All Reaches**: Outward tributary ditch excursions dropped from 3 total in v1 to **0 in v3**.
3. **Zero Bankline Crossings**: Left and Right Banklines never intersect ($LB \cap RB = \emptyset$).
4. **Length Conservation**:
   - In Reach B, v3 Left Bank (**47.38 km**) restores the legitimate outer anabranch loop that v2 (**44.96 km**) had clipped, while eliminating the 18.1 km redundant inner return loop from v1 (**65.51 km**).
   - In Reach A, Left Bank (**31.66 km**) retains the 533.1 m synthetic mouth cutoff chord, eliminating the 3.73 km tributary peg.
   - In Patna, Left Bank (**54.17 km**) bridges the Gandak confluence mouth (778.8 m chord) without clipping any valid dynamic braid channels in the Raghopur macro-diara.

---

## 6. Legacy Bankline Departure Audit ($> 300\text{ m}$ for $> 2.0\text{ km}$)

A continuous spatial discrepancy audit was executed between the newly extracted v3 banklines and the legacy digitizations (`Ganga_2022_Left_Bank` and `Ganga_2022_Right_Bank`).

### 1. Left Bank Audit (All Reaches)
- **Total Departures**: **0**.
- The v3 Left Bank tracks the legacy Left Bank within 300 m everywhere across all 150 km of audited reaches.

### 2. Right Bank Audit

| Reach | Discrepancy ID | Length | Max Departure | Mean Departure | Station Range | Peak Coordinates | Root Cause Attribution |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Reach B** | `RB-1` | 2.05 km | 1,117.8 m | 764.3 m | 9.99–12.43 km | $(78.8963^\circ\text{E}, 27.8895^\circ\text{N})$ | **Classification Change**: Admitted right-bank secondary braid channel under thalweg-continuity that legacy omitted. |
| **Reach B** | `RB-2` | 8.80 km | 3,173.7 m | 1,941.3 m | 21.48–31.24 km | $(78.9958^\circ\text{E}, 27.8041^\circ\text{N})$ | **Classification Change**: Admitted Usahat/Qadir Chowk right-bank dynamic braidplain. |
| **Reach A** | `RB-1` | 19.35 km | 14,156.2 m | 8,280.1 m | 0.00–18.05 km | $(83.1376^\circ\text{E}, 25.3205^\circ\text{N})$ | **Legacy Data Gap**: The legacy 2022 shapefile has an un-digitized missing gap between stations 1,205 km and 1,224 km; v3 provides a continuous, complete bankline. |
| **Reach A** | `RB-2` | 3.35 km | 956.6 m | 721.5 m | 29.35–32.57 km | $(83.2159^\circ\text{E}, 25.5300^\circ\text{N})$ | **Classification Change**: Enclosed point-bar embayment at the Zamania meander loop apex. |
| **Patna** | None | 0.00 km | < 300 m | < 120 m | Full reach | N/A | **Full Concordance**: v3 Right Bank matches legacy within 300 m everywhere. |

---

## 7. Geodatabase Deliverables & Artifact Visualizations

### Geodatabase Layers in `Ganga.gdb` (Suffix `_v3`)

The following 9 feature classes have been generated, fully attributed, and stored in `Ganga.gdb` (with all v1 and v2 layers preserved intact):

1. **Water Classification Layers (`POLYGON`, Web Mercator)**:
   - `Test_ReachB_Water_Classified_v3` (115 features)
   - `Test_ReachA_Water_Classified_v3` (79 features)
   - `Test_Reach_Water_Classified_v3` (547 features)
   - *Key Attributes*: `Source_OID`, `Domain` (1=River, 0=Non-River), `Class`, `Subtype`, `Is_Canal_Blacklisted`, `In_Bankline_Domain` (1=Inside Belt, 0=Cutoff Tributary), `Area_ha`, `Area_km2`.
2. **Bankline Polyline Layers (`POLYLINE`, Web Mercator)**:
   - `Test_ReachB_Banklines_New_L_v3` & `Test_ReachB_Banklines_New_R_v3`
   - `Test_ReachA_Banklines_New_L_v3` & `Test_ReachA_Banklines_New_R_v3`
   - `Test_Reach_Banklines_New_L_v3` & `Test_Reach_Banklines_New_R_v3`
   - *Key Attributes*: `Reach_Name`, `Bank_Side`, `Length_km`, `Method`, `Is_Synthetic` (1=Cutoff Chord Present, 0=Natural Bank), `Gap_Length_m` (Length of chord in meters), `Num_Chords`.

### Visual Preview Artifacts

- **Reach B Loop Comparison (v1 vs v2 vs v3)**:  
  [preview_reachB_loop_v1_v2_v3.png](file:///C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/preview_reachB_loop_v1_v2_v3.png)  
  *Highlights v3 (neon green) tracking legacy (orange dashed) along the outer arc with zero cutoff and zero return line, while contrasting against v1 (red loop U-turn) and v2 (cyan cutoff chord).*
- **Reach A Peg Comparison (v1 vs v2 vs v3)**:  
  [preview_reachA_peg_v1_v2_v3.png](file:///C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/preview_reachA_peg_v1_v2_v3.png)  
  *Shows v3 (neon green) applying the straight cutoff chord across the 533.8 m mouth neck, cleanly removing the 3.73 km tributary peg.*
- **Full Reach Overviews (High-Contrast Banklines on Basemap Satellite Imagery)**:
  - Reach B (Kachhla–Fatehgarh, 50 km): [overview_test_reachb_v3.png](file:///C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/overview_test_reachb_v3.png)
  - Reach A (Zamania/Ghazipur, 50 km): [overview_test_reacha_v3.png](file:///C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/overview_test_reacha_v3.png)
  - Patna (Spot 4 / Raghopur Diara, 50 km): [overview_test_reach_v3.png](file:///C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/overview_test_reach_v3.png)

---

## 8. Scaling to Stage 3 (Full 2,525 km Ganga Mainstem)

With the topological disambiguation between two-ended anabranches and one-ended tributaries resolved and verified, Stage 3 can proceed systematically across all **81 reach blocks**:

```mermaid
sequenceDiagram
    autonumber
    participant D1 as Stage 2 Thalweg-Continuity Mask
    participant Morph as Hole-Filled Closing (R=1200m)
    participant Trace as Outer Boundary Slicing
    participant Prune as One-Ended Tributary Pruner
    participant Audit as Topology & Departure Auditor
    participant GDB as Ganga.gdb Master Feature Classes

    D1->>Morph: Union River Polygons (Domain=1)
    Morph->>Morph: Positive Dilation A ⊕ B (R=1200m)
    Morph->>Morph: Fill Positive Buffer Holes (Seals Islands/Bars)
    Morph->>Morph: Negative Erosion ⊖ B (R=1200m)
    Morph->>Trace: Sliced by Normal Transects T_start & T_end
    Trace->>Prune: Initial Left & Right Outer Banklines
    Prune->>Prune: Classify Narrow Necks (Rejoining vs One-Ended)
    Prune->>Prune: Apply Tagged Chords (Is_Synthetic=1) across One-Ended Necks
    Prune->>Audit: Audited for U-turns, Pegs, Crossings, & Legacy Departures
    Audit->>GDB: Append into Ganga_2022_Banklines_Left & Right
```

### Stage 3 Execution Steps
1. **Reach-by-Reach Batch Processing**:
   - Process the full stem using the existing 81 reach partitioning framework with 5 km buffer overlaps to avoid boundary artifacts.
   - Project dynamically to UTM Zone 44N (west of $84^\circ\text{E}$) and UTM Zone 45N (east of $84^\circ\text{E}$).
2. **Automated QA/QC Gate**:
   - Every reach must pass automated gates: $\text{Crossings} = 0$, $\text{U-Turns} = 0$, $\text{Pegs} = 0$.
   - Any departure from legacy bankline $> 300\text{ m}$ for $> 2.0\text{ km}$ is logged automatically with geographic coordinates and classified into `classification change`, `hole fill`, or `cutoff`.
3. **Seamless Assembly**:
   - Dissolve reach pieces into the final master feature classes: `Ganga_2022_Left_Bank_v3` and `Ganga_2022_Right_Bank_v3`.

---

## 9. Three Remaining Considerations

1. **Curvature Matching at Major Tributary Confluences**:
   - Currently, synthetic chords across confluences (e.g., Gandak 778.8 m, Ramganga, Ghaghara) are planar straight lines. While topologically robust and conservative, natural banklines follow a slight parabolic curve into the confluence mouth. Curvature-matched Bézier chords can be introduced as an optional cosmetic smoothing pass.
2. **Legacy Shapefile Discontinuities**:
   - As documented in Reach A Right Bank (19.35 km un-digitized section), the legacy 2022 baseline contains digitizing gaps. Automated departure checks must continue to distinguish between true algorithmic divergences and omissions in the legacy dataset.
3. **Macro-Diara Internal Bar Core Classification**:
   - In ultra-wide braidplains (>10 km wide, e.g., Bhagalpur / Kursela), positive buffer hole-filling seals internal dry cores into the active belt. For sedimentological studies requiring sandbar interior hole boundaries, an auxiliary layer `Ganga_2022_Interior_Diara_Holes` will be exported alongside the outer banklines.
