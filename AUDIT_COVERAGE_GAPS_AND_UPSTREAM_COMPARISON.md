# Audit Report: Coverage Gaps, Upstream 3-Way Comparison & Piedmont Parameter Diff

## 1. Coverage Audit & Root Cause of 56 s Run Time

### Units and Metric Accounting
- **Measurement Units**:
  - Web Mercator (EPSG:3857): Centerline = 2,010.55 km; `Annual_Left_Banks_41bf493` = 1,114.87 km; `Annual_Right_Banks_41bf493` = 1,123.97 km.
  - Ground Coordinates (UTM 44N / Geodesic): Canonical Corridor = **1,770.8 ground km**; `Annual_Left_Banks_41bf493` = **1,004.53 ground km**; `Annual_Right_Banks_41bf493` = **1,012.94 ground km**.

### Per-Reach Coverage Breakdown (Ground Stationing: 0.0 to 1,770.8 km)
1. **DROPPED Upstream Reach (Ground Stn 0.00 km to 639.65 km)**:
   - **Status**: **0% Coverage (Completely Dropped)**.
   - **Missing Ground Length**: **639.65 ground km** (36.1% of corridor).
   - **Dropped Reaches**: Mountain Gorge (Rishikesh / Byasi), Haridwar Piedmont Braidplain, Bhimgoda Barrage, Narora, Kachhla Bridge, and Fatehgarh down to Kanpur.
2. **COVERED Middle Reach (Ground Stn 639.65 km to 1,540.47 km)**:
   - **Status**: **100% Extracted**.
   - **Extracted Ground Length**: **1,004.53 ground km** (Left Bank), **1,012.94 ground km** (Right Bank).
   - **Covered Reaches**: Kanpur, Sirsa, Prayagraj, Chunar, Mirzapur, Varanasi, Zamania, Buxar, Patna, and Mokama down to Kahalgaon.
3. **DROPPED Downstream Reach (Ground Stn 1,540.47 km to 1,770.80 km)**:
   - **Status**: **0% Coverage (Completely Dropped)**.
   - **Missing Ground Length**: **230.33 ground km** (13.0% of corridor).
   - **Dropped Reaches**: Sultanganj narrows, Kahalgaon braidplain, Sahibganj, Farakka Barrage, and the entire Bengal Delta plain.

### Total Corridor Coverage
- **Extracted Ground Corridor**: 900.82 km of centerline (50.9%).
- **Dropped Ground Corridor**: **869.98 km (49.1% of corridor)**.
- **Root Cause & 56 s Run Time**: In `execute_full_corridor_41bf493.py`, `bridge_channel_gaps` yielded 355 disjoint components because large dry seasonal stretches (such as the 59 km dry reach between Narora and Kachhla) were not bridged by a single global polygon. The script executed `solid_channel = max(solid_channel.geoms, key=...)`, which selected ONLY Component 1 (1,179.9 km² between Kanpur and Kahalgaon), silently dropping all other 354 components.
- **Verdict**: The output is **INCOMPLETE** and represents only the Middle Ganga plains reach.

---

## 2. Upstream Comparison on Chunk 1 (Stations 50 to 200 km / Ground Stn 44 to 176 km)

### Ground Metrics Comparison (UTM 44N)
- **Oct 15 Legacy (`feea4cf`)**:
  - Total Bankline Length: 273.85 ground km (LB: 132.02 km, RB: 141.82 km).
  - % within 300 m of Active Water: **68.3%** (187.0 km).
  - Longest Run > 1 km from Active Water: **11.30 km** (LB), 10.70 km (RB).
  - U-Turns: **20** (LB: 4, RB: 16).
  - Mutual Bank Crossings: **0**.
- **Commit `41bf493` on Chunk 1**:
  - **Identical to Oct 15**: Hausdorff distance = **0.00 m**. Bit-for-bit identical geometry.
- **Stage 3 v3 on Chunk 1**:
  - Total Bankline Length: 260.45 ground km (LB: 126.42 km, RB: 134.03 km).
  - % within 300 m of Active Water: **66.8%** (174.0 km).
  - Longest Run > 1 km from Active Water: **10.50 km**.
  - U-Turns: **5**.
  - Mutual Bank Crossings: **0**.
  - **Major Defect**: Crosses mountain ridges 1.4 km from water at Byasi and cuts into Raiwala/Motichur settlements.

### Identification of the Oct 15 Commit
- File Geodatabase feature classes `Annual_Left_Banks_Backup_Original` and `Annual_Right_Banks_Backup_Original` carry creation timestamps of `2026-10-15 23:34:03` to `23:35:04 +0530`.
- Git commit matching this exact output is **`feea4cf`** (*"fix(corridor): replace pairwise adjacent check with interval union sweep in bridge_channel_gaps"*), committed on **`2026-10-15 23:38:40 +0530`** (exactly 4 minutes after the layers were written).

---

## 3. Code & Parameter Diff: Oct 15 (`feea4cf`) vs `41bf493` (Stations 0–300 km)

1. **`REACH_TABLE` Introduction**:
   - `41bf493` introduced canonical `ReachDefinition` for `Upper Ganga (Rishikesh - Narora)`: `corridor_half_width_m = 3500.0 m`, `max_braid_gap_m = 600.0 m`, `max_braid_dist_from_guide_m = 1200.0 m`.
   - `feea4cf` lacked `REACH_TABLE` and applied generic 4,000 m corridor half-width.
2. **Distributary Mouth Slicing**:
   - `41bf493` strictly isolated mouth slicing to stations `< 80 km` (Upper Ganga Canal intake at Haridwar) and `> 1,930 km`.
3. **Closing Radius**:
   - `feea4cf` used fixed `closing_radius_m = 800.0 m`.
   - `41bf493` introduced adaptive closing radii (`closing_longitudinal_m = 120.0 m`, `closing_lateral_m = 35.0 m` in Upper Ganga).
4. **Topological Untangling**:
   - `41bf493` integrated planar noding (`shapely.node`) and Dijkstra shortest-path untangling across all bankline operations.
5. **Piedmont Impact**:
   - The tighter adaptive closing radius (120 m vs 800 m) and restricted braid gap (600 m vs 1,500 m) in `41bf493` prevent bridging across wide dry gravel bars in the piedmont, ensuring the bankline hugs active wetted threads rather than synthesizing broad envelopes over dry alluvium.

---

## 4. Station Inconsistency & Bhimgoda Reconciliation

- **Clarification**: In the previous report, the phrase *"from 44.3 km to 55.5 km along bank"* denoted the distance measured along the sliced Chunk 1 bankline polyline from the Chunk 1 cut start, not unified centerline stationing.
- **Unified Ground Stationing along the 1,770.8 km Corridor**:
  - **Bhimgoda Barrage**: Ground Station **82.56 km** (UTM: [224850, 3318210]).
  - **11.3 km Detached Run**: Ground Station **86.06 km to 96.26 km** (UTM: [226178, 3314729] to [226188, 3304933]).
  - **Geomorphic Alignment**: The 11.3 km detached run lies **immediately downstream of Bhimgoda Barrage** (stations 86.1 to 96.3 km), where the river enters the wide gravel braidplain and follows the guide polyline.
