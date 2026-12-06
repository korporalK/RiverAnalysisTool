# Empirical Step-by-Step Case Study Atlas: Good, Challenging/Bad, and Edge Cases Across Parts 1–3

> **Verification Basis & Provenance.** Every count, area, length, quantile, coordinate window, and benchmark metric in Sections 1–6 of this atlas documents the **pre-hardening (`70b18a1`) baseline** extracted directly from on-disk 24-layer FileGDBs (`outputs/brahmaputra_jamuna/2022/Brahmaputra_2022_NoGEE.gdb`, `Brahmaputra_2022_GEE.gdb`, `outputs/yangtze/2022/Yangtze_2022_NoGEE.gdb`, `outputs/ucayali/2022/Ucayali_2022_NoGEE.gdb`), companion QA reports (`outputs/*/2022/tables/nogee_9step_qa_report.json`), and a baseline `RiverPipeline` execution on `sample_data/` (`scripts/maintenance/generate_step_case_studies.py`, zero ArcPy). The specific scale-distortion, snap-cap, `100 m` width-floor, and horizon-saturation edge cases surfaced by this atlas were subsequently **fixed and verified Before vs. After in Version 1 (Beta)** (`c51e51b` — see [`MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md`](./MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md), [`v1_before_after_part1_extraction.csv`](../../benchmarks/v1_before_after_part1_extraction.csv), [`v1_before_after_part2_morphometrics.csv`](../../benchmarks/v1_before_after_part2_morphometrics.csv), [`v1_before_after_part3_forecasting.csv`](../../benchmarks/v1_before_after_part3_forecasting.csv), and [`v1_before_after_part1_extraction.png`](../../figures/audit/v1_before_after_part1_extraction.png)).

---

## 1. Executive Cross-Benchmark Accounting Matrix (Part 1: 24-Layer FileGDBs)

The four executed 2022 continental FileGDBs span three contrasting fluvial archetypes—a mega-braidplain (**Brahmaputra–Jamuna**, dual-track NoGEE & GEE), a dam-regulated alluvial-to-anabranching mega-river (**Middle–Lower Yangtze**), and a hyper-sinuous free-meandering tropical corridor (**Ucayali–Upper Amazon**).

| Stage / GDB Layer | Metric | Brahmaputra (NoGEE) | Brahmaputra (GEE) | Yangtze (NoGEE) | Ucayali (NoGEE) |
| :--- | :--- | ---: | ---: | ---: | ---: |
| **Tiles & Runtime** | Tiles / Elapsed (s) | 22 / 2,020.23 | 7 / 960.06 | 27 / 2,386.50 | 24 / 3,743.42 |
| `Step1_Raw_Water_Polygons` | Count / Area (km²) | 6,066 / 3,522.68 | 6,883 / 3,558.20 | 17,443 / 7,195.58 | 1,385 / 1,835.09 |
| `Step2_Reach_Span_Filtered` | Count / Area (km²) | 1,420 / 3,036.06 | 1,527 / 2,982.02 | 2,072 / 3,644.12 | 575 / 1,588.23 |
| `Diff1_Discarded_OffChannel_Ponds` | Count / Area (km²) | 4,631 / 311.46 | 5,331 / 399.55 | 15,284 / 2,566.12 | 817 / 140.52 |
| `Step3_Solid_Bankfull_Polygons` | Count / Area (km²) | 1,420 / 5,337.20 | 1,527 / 5,221.83 | 2,072 / 4,216.76 | 575 / 1,969.74 |
| `Diff2_Filled_Islands_and_Sandbars` | Count / Area (km²) | 1,891 / 2,298.26 | 1,901 / 2,236.88 | 465 / 570.28 | 297 / 380.96 |
| `Step4b_Topographic_Barrier` | Count / Area (km²) | 1,861 / 700.52 | 1,861 / 700.44 | 9,459 / 6,563.32 | 15,668 / 3,286.22 |
| `Step4_Unified_Corridor_Envelope` | Area (km²) (`n=1`) | 5,854.70 | 5,796.54 | 4,598.27 | 2,134.64 |
| `Diff3_Corridor_Bridge_Connectors` | Count / Area (km²) | 894 / 437.37 | 988 / 500.49 | 1,516 / 428.10 | 441 / 114.50 |
| `Step5_Pruned_Channel_Envelope` | Area (km²) (`n=1`) | 9,486.99 | 9,432.26 | 5,420.11 | 2,419.03 |
| `Diff4_Pruned_Lateral_Stubs` | Count / Area (km²) | 3,364 / 14.52 | 3,335 / 69.88 | 5,182 / 199.43 | 5,304 / 44.01 |
| `Step4c_Identified_Canals_Tributaries` | Count / Area (km²) | 206 / 705.21 | 214 / 727.00 | 305 / 1,024.91 | 212 / 515.45 |
| `Step6_Raw_Left/Right/CL` | Length (km) | 3,152.2 / 3,421.2 / 1,085.9 | 3,220.6 / 3,349.5 / 1,093.8 | 4,001.0 / 3,863.0 / 1,658.4 | 2,912.5 / 2,973.2 / 1,605.6 |
| `Diff8_Severed_Confluence_Loops` (LB/RB) | Count / Length (km) | 86 (1,617.7) / 120 (1,760.3) | 102 (1,667.5) / 112 (1,673.4) | 150 (1,945.6) / 155 (1,971.1) | 100 (1,102.9) / 112 (1,157.3) |
| `Diff6_Snipped_Hairpin_Macro_Loops` (LB/RB) | Count / Length (km) | 47 (210.2) / 68 (325.1) | 50 (262.9) / 59 (284.3) | 51 (163.1) / 49 (122.0) | 23 (65.5) / 24 (77.4) |
| `Step8_Pruned_Left/Right_Bank` | Length (km) | 1,305.33 / 1,346.00 | 1,299.29 / 1,339.71 | 1,941.23 / 1,804.41 | 1,709.67 / 1,689.58 |
| `Step9_Final_Smoothed_LB/RB` | UTM Length (km) | 1,180.19 / 1,204.89 | 1,197.77 / 1,208.55 | 1,745.85 / 1,597.17 | 1,764.67 / 1,737.41 |
| `Step9_Final_Smoothed_Centerline` | Length (km) | 1,052.63 | 1,057.72 | 1,649.56 | 1,579.67 |
| **QA Topology Gate** | Tentacles / Crossings / Min Clear | 0 / 0 / 346.23 m | 0 / 0 / 513.15 m | 0 / 0 / 278.16 m | 0 / 0 / 69.77 m |
| **Wet-Edge P50 / P90 (True Ground m)** | LB; RB | 11.80 / 147.90; 11.63 / 153.70 | 12.17 / 189.12; 11.93 / 154.55 | 10.47 / 84.42; 10.48 / 68.84 | 11.54 / 21.44; 11.60 / 24.17 |

> **Scale-Distortion Audit Note:** QA JSON reports record `WaterEdge_P50_m` and `WaterEdge_P90_m` directly in planar `EPSG:3857` (e.g., Yangtze LB `P50 = 12.11 m` in `EPSG:3857` vs. `10.47 m` true ground after $\cos\phi$ correction at $\sim 30^\circ\text{N}$; Brahmaputra NoGEE LB `13.24 m` vs. `11.80 m` true ground at $\sim 26^\circ\text{N}$; Ucayali LB `11.57 m` vs. `11.54 m` near the equator).

---

## 2. Part 1 — Steps 1 & 2: Raw Water Vectorization & Corridor-Seeded Reach-Span Filtering

![Empirical Case Study 1 — Steps 1–2](../../figures/audit/audit_fig01_step1_step2_ponds_good_vs_edge.png)
*Figure 1. Steps 1–2 empirical audit on `Yangtze_2022_NoGEE.gdb`. **Left (Good Case):** Jiayu/Honghu floodplain (`113.78°–114.02°E, 29.98°–30.18°N`, UTM 49N) showing `844` rejected ponds/lakes (`114.15 km²`) cleanly separated from `69` retained mainstem polygons (`217.21 km²`). **Right (Edge Case):** Jiujiang near-corridor floodplain pocket (`115.88°–115.99°E, 29.63°–29.74°N`, UTM 50N) where an `11.17 km²` pocket (`Span = 2,417.4 m`) clears the `>= 300 m` threshold and survives into `Step 2`. **Bottom:** Full-corridor Yangtze Step 1 -> Step 2 water area accounting.*

### What Worked Well (Good Case)
- **Dense Aquaculture & Off-Channel Lake Rejection (`Yangtze_2022_NoGEE.gdb`):** Across the full Middle–Lower Yangtze corridor, Step 1 extracts `17,443` water polygons totaling `7,195.58 km²`. Step 2 reduces this to `2,072` active channel polygons (`3,644.12 km²`), rejecting `15,284` off-channel polygons (`2,566.12 km²`, **87.6% of polygons / 35.7% of area**, with the remaining difference due to corridor clipping).
- Decomposition of `Diff1_Discarded_OffChannel_Ponds` confirms two distinct mechanisms working cleanly together: `11,619` polygons (`2,419.19 km²`) are clipped out as **outside the adaptive geomorphic corridor** (including Poyang/Dongting peripheral lakes up to `294.35 km²`), while `3,665` polygons (`146.93 km²`) inside the corridor are rejected because their projected along-guide reach span is `< 300 m`.
- In the Jiayu–Honghu aquaculture window (`113.78°–114.02°E, 29.98°–30.18°N`), `844` off-channel features (`114.15 km²`: `358` small ponds with `span < 300 m` plus `486` outside-corridor floodplain ponds) are excised without severing a single active river polygon (`69` retained, `217.21 km²`).

### Where It Struggled (Bad / Challenging)
- **Hydrological Connectivity Ambiguity During Monsoon/Post-Monsoon High Stage:** Where flooded paddy fields, breached levees, or sluice-connected aquaculture lakes physically merge with the mainstem water mask (`MNDWI` raster connectivity), Step 2 cannot reject them by span alone because they become part of the `207.2–427.7 km²` mainstem polygon—forcing downstream morphological steps (Steps 5 and 8) to sever them as lateral stubs (`Diff4`) or confluence loops (`Diff8`).
- **Self-Intersecting Raw Vector Rings in Multi-Tile Mosaics:** Inspection of `Diff1` and `Step2` in both `Yangtze_2022_NoGEE.gdb` and `Brahmaputra_2022_NoGEE.gdb` revealed localized `TopologyException: side location conflict` self-intersections in FileGDB polygon rings, requiring `shapely.make_valid()` when performing downstream geometric intersections.

### Boundary Behavior (Edge Case)
- **Large Near-Corridor Floodplain Pockets & Narrow Gorge Tributary Mouths (`Yangtze` `115.88°–115.99°E` & `110.95°–111.05°E`):** At Jiujiang (`115.916°–115.956°E, 29.674°–29.702°N`), an `11.166 km²` off-channel floodplain lake pocket sits inside the adaptive corridor with projected along-guide `Span_m = 2,417.4 m` (alongside an adjacent `6.544 km²`, `Span_m = 1,380.7 m` pocket). Similarly, at the Three Gorges tributary embayment (`110.976°–111.013°E, 30.815°–30.850°N`), a `10.426 km²` embayment registers `Span_m = 845.6 m`. Because `Span_m >= 300 m`, Step 2 deliberately retains both pockets so true anabranching side-channels are never prematurely discarded, deferring topological pruning to Steps 5 and 8.

---

## 3. Part 1 — Steps 3 & 4: Morphological Island Infill, Topographic Barriers & Corridor Bridging

![Empirical Case Study 2 — Steps 3–4](../../figures/audit/audit_fig02_step3_step4_islands_bridges_dam_weld.png)
*Figure 2. Steps 3–4 empirical audit. **Left (Good / Braided Complexity):** Brahmaputra–Jamuna around Majuli Island (`93.92°–94.52°E, 26.76°–27.14°N`, UTM 46N), where `108` window sandbars (`172.1 km²`, max `22.05 km²`) are filled in `Diff2` while large multi-km island holes (`40.6 & 32.0 km²`) and the `460.15 km²` Majuli negative-control dry landmass (`0` violations) remain preserved. **Right (Landmark Engineering Case):** Yangtze Gezhouba Dam (`111.23°–111.315°E, 30.695°–30.765°N`, UTM 49N), where `Diff3` bridges `12.6 m` and `79.7 m` spillway gaps into a single `Step4` envelope bounded by `Step4b` gorge walls, contrasted with `6,502.5 m` wide anabranch bridging near Nanjing (bottom inset).*

### What Worked Well (Good & Landmark Engineering Cases)
- **Braided Sandbar Unification vs. Mega-Island Preservation (`Brahmaputra_2022_NoGEE.gdb`):** Across the entire Brahmaputra–Jamuna, Step 3 fills `1,891` mid-channel sandbars (`Diff2 = 2,298.26 km²`, max bar `29.90 km²`), increasing total channel polygon area from `3,036.06 km²` (`Step2`) to `5,337.20 km²` (`Step3`). Around Majuli Island (`93.92°–94.52°E, 26.76°–27.14°N`), `108` window bars (`172.10 km²`, max `22.05 km²`) are consolidated while true permanent landmass islands exceeding `max_island_area_m2` remain intact as interior rings (`41.92 km²` in `Step3`; `40.59 km²` and `31.97 km²` in `Step4`) and the `460.15 km²` Majuli core experiences **0 negative-control violations**.
- **Gezhouba Dam Spillway Weld (`Yangtze_2022_NoGEE.gdb`, `111.257°–111.303°E, 30.710°–30.745°N`):** At Gezhouba Dam near Yichang, concrete dam crests and spillway gates sever the `Step2` active water mask into four disconnected polygons (`32.51 km²` upstream reservoir, `3.72 km²` and `0.51 km²` tailrace/spillway channels, and `61.74 km²` downstream reach). `Diff3_Corridor_Bridge_Connectors` injects `12.6 m` (`0.0195 km²`) and `79.7 m` (`0.0296 km²`) bridges across the spillway gaps, unifying the entire Yangtze into `1` continuous `Step4_Unified_Corridor_Envelope` (`4,598.27 km²` global) without breaching the `Step4b_Topographic_Barrier` bedrock walls (`9,459` barrier polygons, `6,563.32 km²` global).

### Where It Struggled (Bad / Challenging)
- **Connector Type Attribution & Wide-Anabranch Over-Bridging:** All `1,516` connectors in `Yangtze_2022_NoGEE.gdb` (`428.10 km²`) carry `Connector_Type = "Lateral_Braid"` because earlier lateral braid bridging in `bridge_channel_gaps()` captures narrow dam spillways before Section 5's `Mainstem_Dam_Weld` fallback triggers. Conversely, in the Lower Yangtze Nanjing anabranch (`119.07°–119.16°E, 32.19°–32.31°N`), `Lateral_Braid` spans gaps up to **`6,502.5 m`** (`2.021 km²`) and **`5,757.2 m`** (`1.798 km²`) across vegetated alluvial islands, creating long synthetic straight-sided corridors that inflate `Step4` -> `Step5` envelope area (`4,598.27` -> `5,420.11 km²` on Yangtze; `5,854.70` -> `9,486.99 km²` on Brahmaputra).

### Boundary Behavior (Edge Case)
- **DEM Dam-Crest Bypass Threshold (`gap_d <= 1,500 m`):** In `_polygon_engine.py` Section 5 (`bridge_channel_gaps`), topographic barriers (`Step4b`) are explicitly carved out of bridge connectors **only** when `gap_d > 1,500 m`. Short engineered spillways (`<= 1.5 km`, e.g., Gezhouba's `12.6 m` and `79.7 m` gaps) bypass 30 m DEM crest barriers so reservoir-to-tailrace continuity never fails, while multi-kilometer valley spurs (`> 1.5 km`) remain strictly blocked by bedrock topography.

---

## 4. Part 1 — Steps 5, 6, 7 & 8: Belt Closing, Skeletonization, Confluence Resection & Hairpin Pruning

![Empirical Case Study 3 — Steps 5–8](../../figures/audit/audit_fig03_step5_step6_step8_loop_pruning.png)
*Figure 3. Steps 5–8 empirical audit. **Left (Good Case):** Yangtze Wuhan–Han River confluence (`114.16°–114.32°E, 30.35°–30.50°N`, UTM 50N), where `Diff4` trims `63` lateral stubs, `Step4c` isolates `4` tributary canals, and `Diff8` cleanly severs a `49.83 km` tributary loop across its `305.7 m` mouth ($\xi = 0.006, \eta = 0.005$). **Right (Edge Case):** Ucayali high-sinuosity oxbow/chute belt (`-74.85° to -74.74°W, -6.06° to -5.96°S`, UTM 18S), where `56` `Diff4` stubs, `3` `Diff8` loops, and `5` `Diff6` snips (including a `10.50 km` `Macro_Paleochannel`) all fire in a single 11 km reach.*

### What Worked Well (Good Case)
- **Multi-Kilometer Tributary & Canal Resection (`Yangtze` Wuhan Confluence, `114.16°–114.32°E, 30.35°–30.50°N`):** Raw Step 6 medial-axis boundaries on the Yangtze trace `4,001.02 km` (LB) and `3,863.02 km` (RB) along `1,658.36 km` of centerline because the contour climbs miles up connected tributaries and drainage canals. Step 5 (`Diff4`) first prunes `5,182` micro-stubs (`199.43 km²` global; `63` in the Wuhan window). Step 8 (`Diff8`) then evaluates dimensionless neck-to-excursion ratios ($\xi, \eta$) across `305` identified tributary polygons (`Step4c = 1,024.91 km²`), severing `150` LB loops (`1,945.62 km`) and `155` RB loops (`1,971.07 km`). In the Wuhan window, a `49.83 km` tributary loop is resected cleanly across a `305.7 m` mouth ($\xi = 0.006, \eta = 0.005$), compressing `Step8` banks to `1,941.23 km` (LB) and `1,804.41 km` (RB).

### Where It Struggled (Bad / Challenging)
- **Chord Jumping & Envelope Inflation in Hyper-Braided/Oxbow Belts:** Closing the morphological belt (`Step5_Pruned_Channel_Envelope`) expands envelope area from `5,854.70` to `9,486.99 km²` (+62.0%) on Brahmaputra NoGEE and `2,134.64` to `2,419.03 km²` (+13.3%) on Ucayali. When `Diff6_Snipped_Hairpin_Macro_Loops` snips multi-kilometer paleochannels (`48,322.2 m` max on Brahmaputra RB; `31,062.8 m` on Brahmaputra LB; `15,375.4 m` on Ucayali RB), the resulting straight chord across the severed neck creates `1.4–2.6 km` long single segments (`Max_Seg_m = 2,619.8 m` Yangtze LB; `2,183.5 m` Ucayali RB; `1,786.1 m` Brahmaputra NoGEE LB).

### Boundary Behavior (Edge Case)
- **Tight Active Meander vs. Cutoff Oxbow Classification (`Ucayali_2022_NoGEE.gdb`, `-74.85° to -74.74°W, -6.06° to -5.96°S`):** On the Ucayali—where real active meanders regularly exhibit high amplitude and narrow necks—the same geometric signature triggers all three pruners simultaneously (`56` `Diff4` stubs, `3` `Step4c`/`Diff8` loops, and `5` `Diff6` loops led by a `10,500.0 m` `Macro_Paleochannel` snip). Because the dimensionless pruner requires low $\xi$ (narrow neck relative to excursion length) to distinguish an abandoned chute/tributary from a true river bend, borderline chute-cutoff necks sit right on the classification threshold: over-aggressive thresholds risk short-circuiting real Ucayali meanders, whereas conservative thresholds leave residual side-chutes.

---

## 5. Part 1 — Step 9: Final Wet-Edge Snapping & Dual-Track (NoGEE vs. GEE) Fidelity

![Empirical Case Study 4 — Step 9](../../figures/audit/audit_fig04_step9_wet_edge_good_vs_bad.png)
*Figure 4. Step 9 wet-edge alignment and dual-track parity audit. **Top-Left (Good Case):** Ucayali (`-75.20° to -75.09°W, -6.97° to -6.84°S`, UTM 18S), where Step 9 banks hug `Step2` active water with `P50 = 11.54 m` (LB) / `11.60 m` (RB) and `93.6% / 92.7% <= 50 m`. **Top-Right (Challenging Case):** Brahmaputra Goalpara (`90.84°–91.05°E, 26.06°–26.17°N`, UTM 46N), where a `31.06 km` `Diff6` macro-paleochannel chord pushes LB `3,115.6 m` (NoGEE) / `3,165.9 m` (GEE) off active water. **Bottom-Left (Bad / Track Divergence):** Bangladesh Jamuna (`89.64°–89.84°E, 24.96°–25.11°N`, UTM 45N), where NoGEE and GEE select different outer anabranches (`6,093.2 m` divergence). **Bottom-Right:** Cross-river ground wet-edge quantiles.*

### What Worked Well (Good Case)
- **Sub-Pixel / Single-Pixel Median Alignment Across All Three Continents:** After Step 9 wet-edge snapping (`snap_bankline_to_outer_wet_boundary`), median true-ground distance from final banklines to `Step2` active water boundaries is **10.47–12.17 m** across all four GDBs—roughly one Sentinel-2 (`10 m`) pixel!
  - **Ucayali (Best Overall Alignment):** LB `P50 = 11.54 m`, `P90 = 21.44 m`, `P95 = 68.08 m`, `93.59% <= 50 m`, `96.38% <= 100 m`; RB `P50 = 11.60 m`, `P90 = 24.17 m`, `92.67% <= 50 m` (`0` tentacles, `0` cross-bank intersections, `min_clearance = 69.77 m`).
  - **Yangtze:** LB `P50 = 10.47 m`, `P90 = 84.42 m`, `86.64% <= 50 m`; RB `P50 = 10.48 m`, `P90 = 68.84 m`, `88.00% <= 50 m`.
  - **Dual-Track Median Agreement (Brahmaputra NoGEE vs. GEE):** Median bankline offset between independent Sentinel-2 STAC (`NoGEE`) and GEE (`GEE`) tracks is only `10.81 m` (LB) and `8.44 m` (RB) in `EPSG:3857` (`9.44 m` and `7.13 m` ground).

### Where It Struggled (Bad & Challenging Cases)
- **Challenging — Emergent Sandbar & Paleochannel Chords (`Brahmaputra` Goalpara, `90.84°–91.05°E, 26.06°–26.17°N`):** Because Step 9 snapping searches within a bounded lateral corridor (`snap_search_m`) around the Step 8 pruned bankline, it cannot pull vertices back across a multi-kilometer chord created when Step 8 snipped a `31.06 km` macro-paleochannel loop. Consequently, at `(90.9274°E, 26.1284°N)` (`NoGEE`) and `(90.9628°E, 26.1396°N)` (`GEE`), LB wet-edge offset spikes to **`3,115.59 m`** and **`3,165.86 m`** ground distance—driving Brahmaputra's river-wide `P90` to `147.90 m` (`NoGEE`) and `189.12 m` (`GEE`), with only `75.5%–78.5%` of vertices within `50 m`.
- **Bad — Dual-Track Braid Selection Divergence (`Jamuna` `89.64°–89.84°E, 24.96°–25.11°N`):** In the 15 km wide Bangladesh Jamuna mega-braidplain, minor seasonal/sensor differences in `Step2` water masks along shallow eastern flood-chutes caused `NoGEE` and `GEE` to bridge and follow different outer braids at `(89.7241°E, 25.0395°N)`, producing a localized **`6,093.2 m` (UTM 45N) / `6,715.35 m` (`EPSG:3857`)** LB divergence (`NoGEE->GEE` LB `P90 = 967.38 m` in `EPSG:3857`) and **`4,264.24 m` ground / `4,787.87 m` (`EPSG:3857`)** RB divergence at `(93.5264°E, 26.7139°N)`.

### Boundary Behavior (Edge Case)
- **Tail Quantile Sensitivity in Upper-Amazon Anabranch Transition (`Ucayali` `-73.20°W, -4.23°S`):** Even on Ucayali—where `P90` is `21.44–24.17 m`—the `P95` jumps to `68.08–87.90 m` and isolated localized outliers reach `879.93 m` (LB at `-73.2397°W, -4.1653°S`) and `2,351.87 m` (RB at `-73.1993°W, -4.2334°S`) specifically where the river enters the Nauta–Iquitos anabranching transition (`1,420–1,800 km`) and Step 8 snips a `15.38 km` `Macro_Paleochannel`.

---

## 6. Parts 2 & 3 — Executed Analytics & Coupled Forecasting on `sample_data/` (4-Epoch Yamuna)

![Empirical Case Study 5 — Parts 2–3](../../figures/audit/audit_fig05_part2_part3_transects_regimes_forecast.png)
*Figure 5. Live `RiverPipeline` Part 2 -> Part 3 execution on `sample_data/` (4-epoch Yamuna north of Delhi, `EPSG:32643`, `2013–2022`). **Top-Left (Edge Case):** Non-crossing transects around `TransectID 155–205` (`710.0–713.3 km E, 3210.0–3213.1 km N`), highlighting greedy pruning ray-fan gaps (`167.0 m` at `TID 174`) and tight bend retardation (`TID 196`, `Rc/W = 0.39`). **Top-Right (Good / Insight):** Along-reach `Hickin_Rc_W` and migration trace across all `442` transects (`41` Critical, `196` High, `205` Moderate Hazard). **Bottom-Left (Edge / Limitation):** Coupled $C \pm W/2$ `Forecast_Banklines` and `95% CI` corridors (`2026–2050`), illustrating HistGBR horizon saturation (`2030 = 2035 = 2040 = 2050`) and 1D ray fanning. **Bottom-Right (Good vs. Bad):** 6-model holdout benchmark showing strong centerline skill (`Ridge R² = 0.755`, `HistGBR R² = 0.672`) vs. negative width skill (`Width R² = -1.76 to -2.01`) on a 4-epoch series.*

### Input Schema Observation (`sample_data/`)
- While `sample_data/README.md` describes 13 epochs (`2000–2024`) with a `Year` field, the actual shapefiles (`sample_data/left_bank.shp`, `right_bank.shp`, `EPSG:32643`) contain **4 temporal epochs** (`26/11/2013`, `17/10/2016`, `24/11/2019`, `15/10/2022`) stored in `DSAS_date` (`DSAS_uncy = 3.0 m`). Executing `RiverPipeline` with `date_field="DSAS_date"` succeeds cleanly end-to-end.

### Part 2 (Tools 2.1–2.4: Non-Crossing Transects, 29 Morphometrics, 14 Regimes)
- **What Worked Well (Good Case):**
  - **Zero-Crossing Transect Generation & Pairwise Rates:** Along the `45,040.95 m` right-bank baseline (`451` nominal rays at `100 m` spacing), `generate_non_crossing_transects()` produces **`442` guaranteed non-crossing transects**, `3,626` bankline intersections, and all `6` pairwise periods (`2013_2022`, `2013_2016`, `2013_2019`, `2016_2019`, `2016_2022`, `2019_2022`).
  - **Geomorphic & Hazard Diagnostics:** All `29` morphometric fields populate cleanly (`W_curr_m` median `330.64 m`, P05 `194.57 m`, P95 `689.61 m`; `Hickin_Rc_W` median `3.36`, IQR `1.78–7.62`). Tool 2.4 classifies the reach into `18` fine-grained `Fluvial_Regime_2013_2022` labels across `7` `Planform_Mech_2013_2022` categories (`214` Translational Meander Sweep, `95` Chute Cut-off Channeling, `79` Rotational Bend Expansion, `30` Pinned Valley Margin Confinement, `21` Lateral Bank Shift, `2` Aggradation, `1` Equilibrium), identifying `41` Critical Hazard, `196` High Hazard, and `205` Moderate Hazard transects—with peak migration aligned near the Hickin–Nanson instability window ($R_c/W \approx 1.5\text{–}3.0$) and tight-bend retardation (`110` transects) flagged where $R_c/W < 1.0$ (minimum $R_c/W = 0.385$ at `TID 196`).
- **Boundary Behavior (Edge Case):**
  - **Greedy Pruning Ray Fans on High-Curvature Bends:** Where baseline curvature causes adjacent orthogonal rays to intersect inside the `3,000 m` transect length, greedy max-degree pruning drops `9` of `451` rays (`442` kept), stretching consecutive transect centroid spacing from the `103.79 m` median (`P95 = 122.50 m`) up to **`188.36 m`** (`TID 387`), **`186.07 m`** (`TID 308`), **`167.04 m`** (`TID 174`), and **`160.73 m`** (`TID 164`). This creates localized wedge-shaped sampling gaps along outer concave bends.

### Part 3 (Tools 3.1–3.2: Coupled $C \pm W/2$ Migration Forecasting & Benchmark Reporting)

| Model Family | Train Time (s) | Centerline RMSE (m) | Centerline MAE (m) | Centerline $R^2$ | Width RMSE (m) | Width MAE (m) | Width $R^2$ | Bankline Mean Error (m) | Hausdorff Distance (m) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Persistence (Velocity Extrap.)** | 0.001 | 496.69 | 399.49 | -0.9788 | 257.04 | 192.68 | -1.7615 | 393.33 | 1,063.60 |
| **Ridge Regression** | 0.003 | **174.94** | **137.37** | **0.7545** | 264.43 | 219.75 | -1.9226 | **182.02** | 728.74 |
| **Random Forest** | 0.355 | 293.61 | 228.29 | 0.3085 | 265.48 | 215.89 | -1.9457 | 252.79 | 640.35 |
| **Gradient Boosting (HistGBR)** | 0.740 | 202.08 | 159.83 | 0.6724 | 268.21 | 218.94 | -2.0066 | 190.49 | **551.62** |
| **Kinematic Kalman Filter (KF)** | 0.206 | 223.96 | 165.31 | 0.5977 | 267.16 | 215.10 | -1.9832 | 188.98 | 872.18 |
| **Multi-Layer Perceptron (MLP)** | 1.488 | 233.39 | 184.64 | 0.5631 | 261.29 | 208.00 | -1.8536 | 202.73 | 675.35 |

| Forecast Horizon (`HistGBR`) | $\Delta t$ (yr) | Mean Width (m) | Mean Shift (m) | Max Shift (m) | Channel Area (km²) | LB / RB Length (km) | 95% CI Buffer (m) | Corridor Area (km²) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **2026** | 4.0 | 290.25 | 85.43 | 348.74 | 12.58 | 56.233 / 55.351 | 396.1 | 54.93 |
| **2030** | 8.0 | 406.76 | 151.45 | 665.52 | 17.61 | 63.050 / 61.560 | 461.3 | 69.67 |
| **2035** | 13.0 | 406.76 | 151.45 | 665.52 | 17.61 | 63.050 / 61.560 | 513.3 | 75.17 |
| **2040** | 18.0 | 406.76 | 151.45 | 665.52 | 17.61 | 63.050 / 61.560 | 514.9 | 75.33 |
| **2050** | 28.0 | 406.76 | 151.45 | 665.52 | 17.61 | 63.050 / 61.560 | 514.9 | 75.33 |

- **What Worked Well (Good Case):**
  - **Zero-Inversion Coupled Reconstruction & Strong Centerline Generalization:** All `10` `Forecast_Banklines`, `5` `Forecast_Centerlines`, `5` `Forecast_River_Polygons`, `6` `Forecast_Uncertainty_Corridors` (cumulative `2026–2050` envelope = `75.50 km²`), and `3` `MultiTier_Risk_Zoning_2050` layers (`Tier 1 = 17.61 km²`, `Tier 2 = 48.32 km²`, `Tier 3 = 75.33 km²`) are `is_simple = True` and `is_valid = True` with zero bankline inversions. Even with only 4 epochs, `Ridge` (`Centerline R² = 0.7545`, `RMSE = 174.94 m`) and `HistGBR` (`Centerline R² = 0.6724`, lowest `Hausdorff = 551.62 m`) dramatically outperform `Persistence` (`R² = -0.9788`, `RMSE = 496.69 m`).
- **Where It Struggled (Bad Case):**
  - **Channel Width Prediction Collapse on Short 4-Epoch Series (`Width_R2 = -1.76 to -2.01`):** Holding out `2022` from `2013–2022` leaves only `3` training epochs (`2` temporal intervals: `2013->2016` and `2016->2019`). Because ephemeral Yamuna discharge/stage differences modulate low-flow wetted width more strongly than multi-year centerline drift, **all 6 models** score negative `Width R²` (`-1.7615` to `-2.0066`, `Width RMSE = 257–268 m`). Accurate width forecasting requires longer multi-decadal series (e.g., `>= 6–13` epochs as in the Ghaghra benchmark).
- **Boundary Behavior (Edge Cases & Architectural Limitations):**
  1. **Tree-Ensemble Horizon Saturation Beyond Training Span (`dt_fut > 9 yr`):** `HistGBR` (like `Random Forest`) receives `dt_fut` as an input feature trained over `dt_train <= 9 yr` (`2013–2022`). Beyond `2030` (`dt_fut = 8 yr`), every horizon (`2035` `dt=13`, `2040` `dt=18`, `2050` `dt=28`) evaluates to the exact same tree leaf nodes—producing **identical** geometries (`LB = 63.050 km`, `RB = 61.560 km`, `Area = 17.61 km²`, `Mean_Shift = 151.45 m`) for `2030`, `2035`, `2040`, and `2050`! Moreover, the uncertainty multiplier $\min(1.30, \max(0.70, (\Delta t / 4)^{0.22}))$ caps `Buf_95` at `514.9 m` by `2040`, making `2040` and `2050` hazard corridors identical (`75.33 km²`). Long-horizon tree forecasts should therefore be paired with `Ridge`, `Kalman Filter`, or iterative recursive rollout.
  2. **1D Transect-Ray Fanning on High-Curvature Bends:** Reconstructing `pts_lb` and `pts_rb` by projecting $C \pm W/2$ along fixed orthogonal rays $(u_x, u_y)$ causes radial amplification/sawtoothing where rays diverge around tight bends (`TID 155–205`), inflating `Forecast_Banklines` Left Bank length from `56.233 km` (`2026`) to `63.050 km` (`2030`, +12.1%) even though `Mean_Shift` is only `151.45 m`.
