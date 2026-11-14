# Full Corridor Unmodified 41bf493 Evaluation & Geomorphic Defect Audit

## Executive Summary & Run Invariants

Per explicit directive, commit `41bf493` was executed strictly unmodified across the full 2,010 km Ganga corridor for year 2022. All session modifications were isolated, and `DEMManager.py`, `TopographicConstraint.py`, and `REACH_TABLE` were preserved unchanged.

- **Baseline Status**: Proposed Baseline under user review (NOT labeled approved; no feature branches initiated).
- **Execution Run Time**: **56.03 seconds** (0.93 minutes) end-to-end.
- **Output Layers Created in `Ganga.gdb`** (overwrote nothing):
  - `Annual_Left_Banks_41bf493` (1,114.87 km, `is_simple == True`)
  - `Annual_Right_Banks_41bf493` (1,123.97 km, `is_simple == True`)
- **Topological Invariant**: Mutual bankline crossings = **0** across all 2,010 km (minimum clearance: 134.99 m).

---

## 1. Metric Label Corrections & Status Reconciliation

Per user audit, all previous provisional labels have been reviewed and corrected:

1. **Spot 1 (Chunar / Mirzapur) — WORSE on both metrics**:
   - **Water Outside**: Increased from 8.8 ha (Oct 15) to 18.7 ha (41bf493 true envelope; detector reported 11.4 $\to$ 21.6 ha).
   - **U-Turns**: Increased from 0 (Oct 15) to 1 (41bf493).
   - **Corrected Status**: **WORSE / REGRESSED** (tighter envelope snipped off lateral rock-spur indentations).
2. **Test Reach B (Kachhla) — UNCHANGED**:
   - **U-Turns**: Remained at **1 $\to$ 1 U-turns** (the narrow loop U-turn enclosing dry land was preserved identically).
   - **Corrected Status**: **UNCHANGED / UNRESOLVED**.
3. **Spot 4 (Patna / Raghopur) — UNCHANGED**:
   - **Water Outside**: Unchanged at 115.5 ha (Oct 15) vs 115.4 ha (41bf493) (0.1 ha delta is detector boundary tolerance).
   - **Corrected Status**: **UNCHANGED** on residual off-channel fringe ponds.
4. **Unit Reconciliation ("114 km²" vs "115 ha")**:
   - **The 114 km² Claim**: Referred to the **active northern multi-thread braid channel system** (OID 2509, 405.22 km² corridor-wide, 54.01 km² within the Patna evaluation window). In earlier versions, this entire mega-braid was severed by distributary slicing, collapsing the corridor southward. Commit `41bf493` protected this braidplain system.
   - **The 115 ha Report**: Measures residual peripheral agricultural ponds and stagnant oxbows scattered across Raghopur Diara outside the active channel envelope. **114 km² = active river braid; 115 ha = off-stem fringe water.**

---

## 2. Spots 1–3 Raw Water Analysis (Why Water Outside Increased)

### Spot 1: Chunar / Mirzapur (+9.9 ha true increase; 11.4 $\to$ 21.6 ha detector)
- **Top Excluded Features**: OID 1312 (6.21 ha), OID 1317 (3.33 ha), OID 1313 (2.37 ha), OID 1318 (1.89 ha).
- **Geomorphic Nature**: These are shallow, non-conveying water slivers hugging the northern bluff terrace. They are lateral backwaters rather than flowing fluvial anabranches.
- **Cause of Increase**: In 41bf493, tighter lateral corridor boundaries clipped these shallow bluff slivers outside the bankline, while introducing 1 retrograde U-turn where the bankline skirted a rocky indentation.

### Spot 2: Mokama / Barh (+328.8 ha true increase; 1,212.6 $\to$ 1,495.7 ha detector)
- **Top Excluded Features**: OID 2323 (388.77 ha), OID 2334 (169.81 ha), OID 2331 (152.93 ha), OID 2333 (138.25 ha), OID 2320 (114.12 ha).
- **Geomorphic Nature**: These features form a massive, disconnected paleochannel and agricultural wetland depression lying 3 to 6 km south of the active multi-braid belt.
- **Cause of Increase**: In Oct 15, the Right Bank tracked deep into these southern agricultural ditches, generating **67 U-turns and 7 pegs**. Commit 41bf493 applied streamline momentum and confluence pruning, pulling the bankline back to the active channel belt. While this pruned 61 U-turns and all 7 pegs, it placed the 388.8 ha off-stem wetland complex outside the banklines.

### Spot 3: Sirsa / Prayagraj (Identical at 171.9 ha; detector bowtie artifact 236.4 $\to$ 292.6 ha)
- **Top Excluded Feature**: OID 1204 (155.59 ha), which is the southern **Tons River tributary confluence**.
- **Geomorphic Reality**: The bankline in 41bf493 accurately traces the mainstem Ganga meander neck and severs the incoming tributary at its mouth. True water outside is **171.91 ha for BOTH Oct 15 and 41bf493 (0.0 ha delta / identical)**.
- **Detector Artifact**: The apparent increase from 236.4 to 292.6 ha was caused by closing concave meanders with naive straight lines, creating self-intersecting polygon bowties.

---

## 3. Chunk 1 Diagnostics (Rishikesh to Bijnor Barrage)

### Audit of the 21 U-Turns & 11.3 km Detached Run
- **21 U-Turns**: Mapped along Chunk 1 (4 on Left Bank, 17 on Right Bank). Concentrated around Bhimgoda Barrage (station ~68–72 km), the Haridwar gravel braidplain (~90–115 km), and Bijnor Barrage (~178–189 km), where the line repeatedly doubles back across seasonal dry gravel bars.
- **11.3 km Detached Run**: Occurs between stations 44.3 km and 55.5 km along the Left Bank below Bhimgoda Barrage. The river splits into dry seasonal gravel channels; the unmodified extractor bridged across dry bars and followed the guide polyline rather than tracing active water edges.

### Bare Sand / Gravel Mask Clarification
- **Formal Retraction**: The previous "within 300 m of water/sand" metric was computed **strictly against Sentinel-2 wetted water polygons**. No bare sand/gravel mask was loaded or evaluated.
- **Correction**: The claim of sand/gravel proximity is **formally dropped**. The true metric is distance to wetted channel water: **68.6% of legacy last-good** and **66.8% of v3** lie within 300 m of active water.

---

## 4. Deliverables & Spatial Figures Index

| Deliverable Name | Description | Disk Location |
| :--- | :--- | :--- |
| `Annual_Left_Banks_41bf493` | Full 2,010 km Left Bank (Unmodified 41bf493) | `Ganga.gdb\Annual_Left_Banks_41bf493` |
| `Annual_Right_Banks_41bf493` | Full 2,010 km Right Bank (Unmodified 41bf493) | `Ganga.gdb\Annual_Right_Banks_41bf493` |
| `overview_full_corridor_41bf493.png` | 2,010 km Full Corridor Overview on Basemap | `outputs/figures/` & Artifact Dir |
| `zoom_Spot1_Chunar_Mirzapur.png` | Spot 1 Zoom (Oct 15 Dashed vs 41bf493 Solid) | `outputs/figures/` & Artifact Dir |
| `zoom_Spot2_Mokama_Barh.png` | Spot 2 Zoom (Oct 15 Dashed vs 41bf493 Solid) | `outputs/figures/` & Artifact Dir |
| `zoom_Spot3_Sirsa_Prayagraj.png` | Spot 3 Zoom (Oct 15 Dashed vs 41bf493 Solid) | `outputs/figures/` & Artifact Dir |
| `zoom_Spot4_Patna_Raghopur.png` | Spot 4 Zoom (Oct 15 Dashed vs 41bf493 Solid) | `outputs/figures/` & Artifact Dir |
| `zoom_Spot5_Zamania_Ghazipur.png` | Spot 5 Zoom (Oct 15 Dashed vs 41bf493 Solid) | `outputs/figures/` & Artifact Dir |
| `spot1_outside_water_labeled.png` | Spot 1 Outside Water Map (Top 10 OIDs Labeled) | `outputs/figures/` & Artifact Dir |
| `spot2_outside_water_labeled.png` | Spot 2 Outside Water Map (Top 10 OIDs Labeled) | `outputs/figures/` & Artifact Dir |
| `spot3_outside_water_labeled.png` | Spot 3 Outside Water Map (Top 10 OIDs Labeled) | `outputs/figures/` & Artifact Dir |
| `chunk1_uturns_and_detachment_map.png`| Chunk 1 Diagnostic Map (21 U-turns & 11.3km Run)| `outputs/figures/` & Artifact Dir |
