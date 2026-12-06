# Article 1 Blueprint: Automated River Polygon, Bankline & Centerline Extraction Across Global Fluvial Regimes

**Covered System Scope:** **Part 1 — Tool `1.1` (`RiverBodyExtractor` / `river_analysis.extraction.extract_banklines`)**  
**Core Rule & Contract:** Given only a user-supplied guide polyline, calendar year (or year range), Sentinel-2 / Landsat optical imagery, and optional hyperparameters, delineate topologically simple (`is_simple == True`), non-crossing **River Polygons**, **Left Banks**, **Right Banks**, and **Medial-Axis Centerlines**.

---

## 1. Scientific Scope & Objectives

Continental river mapping routinely breaks when bankline extraction is formulated as a local, tile-by-tile segmentation problem. Thresholds tuned for bright, braided sandbar corridors absorb adjacent irrigated croplands, mountain shadows, or aquaculture ponds elsewhere along the same river. At the same time, extracting vector banklines inside isolated tiles leaves jagged seams across cloud pockets and corridor transitions.

Article 1 presents the **Part 1 extraction engine** in full depth:
1. Explaining and justifying every computational step from raw Sentinel-2 / Landsat ingestion through Step 9 bankline QA.
2. Comparing design alternatives—both conceptually and with executed ablation/parity metrics—to demonstrate why each algorithmic decision was chosen.
3. Documenting user-tunable hyperparameters that let geomorphologists adapt extraction behavior to local river conditions.
4. Validating performance across diverse rivers spanning distinct continents and planforms (**Ganga** [South Asia alluvial–braided], **Brahmaputra–Jamuna** [South Asia mega-braidplain], **Middle–Lower Yangtze** [East Asia dam-regulated & pond-bounded], **Ucayali–Upper Amazon** [South America tortuous anabranching in the Southern Hemisphere], with structured room to add Africa, Europe, or North America examples).

![3-Part / 7-Tool Architecture & 2-Article Map](../figures/doc_00_3part_2article_architecture.png)

---

## 2. Primary Inputs, Outputs & Acquisition Design

| Component | Exact Version 1 (Beta) Contract | Where Implemented |
| :--- | :--- | :--- |
| **Mandatory Geometric Input** | User-supplied guide polyline (`in_guide_polyline` or `rivers/<river>/config.yaml` pointing to a guide GeoJSON) | [`RiverAnalysisTools.pyt`](../../toolbox/RiverAnalysisTools.pyt), [`src/river_analysis/_tiling.py`](../../src/river_analysis/_tiling.py) |
| **Satellite Imagery Sources** | **Sentinel-2 L2A (10 m)** and **Landsat 8/9 C2 L2 (30 m)** via three user modes (`nogee_stac`, `m2m_download`, `local_tiles`), with `GRA_Bilinear` optical / `GRA_NearestNeighbour` QA resampling, **HLS bandpass harmonization** (`hls_harmonize=True`), and corridor-clipped void infill (`min_corridor_missing_pct=0.5%`) | [`src/river_analysis/_stac_ingest.py`](../../src/river_analysis/_stac_ingest.py), [`src/river_analysis/extraction.py`](../../src/river_analysis/extraction.py) |
| **Optional Terrain Constraint** | Copernicus GLO-30 (30 m) or custom DEM raster (`use_dem_barrier = False` by default; `relief_mode = "hand"` flow-conditioned HAND + width-adaptive flank confinement) | [`src/river_analysis/_terrain.py`](../../src/river_analysis/_terrain.py), [`scripts/TopographicConstraint.py`](../../scripts/arcpy_engines/TopographicConstraint.py) |
| **Part 1 Annual Outputs** | - **River Polygons** (`Annual_River_Polygons`, preserving Step 3 islands `> max_island_area_m2`)<br/>- **Left Banklines** (`Annual_Left_Banks`)<br/>- **Right Banklines** (`Annual_Right_Banks`)<br/>- **Centerlines** (`Annual_Centerlines`)<br/>- **24-layer auditable inspection GDB/GPKG** (optional diagnostic layers, `metric_crs_mode="dynamic_utm"`) | [`extract_banklines()`](../../src/river_analysis/extraction.py), [`extract_corridor_full_9step.py`](../../scripts/pipelines/extract_corridor_full_9step.py) |

> [!NOTE]
> An earlier Stage 0 prototype that reconstructed a river centerline from ESA WorldCover 2021 was retired and archived under [`experiments/legacy/stage0_worldcover_datum/`](../../experiments/legacy/stage0_worldcover_datum/generate_river_static_datum.py). Likewise, Google Earth Engine (GEE) cloud export scripts were moved to [`experiments/legacy/gee_comparison/`](../../experiments/legacy/gee_comparison/gee_river_exporter.py) and serve solely as empirical cross-track benchmarks in Section 4 of Article 1.

---

## 3. Step-by-Step Methodology & Justification

Article 1 should walk readers sequentially through two coupled sub-pipelines—spectral masking (`Stages 1–3`) and corridor-scale vector topology reconstruction (`Steps 1–9`)—justifying why each stage exists:

| Stage / Step | What Happens in Code | Why Needed (Problem Solved) |
| :--- | :--- | :--- |
| **Guide Tiling (`_tiling.py`)** | Slices user guide polyline into `50–120 km` overlapping UTM chunks (`6–10 km` overlap), padded laterally by `buffer_km` or local regime half-width. | Bounds per-tile memory and selects the local UTM zone (`EPSG:326xx` / `327xx`) for low-distortion pixel grids (`D5`). |
| **Stage 1: Snapped UTM Ingest** | Snaps bounds outward to exact multiples of `10 m` (optical) and `30 m` (optional DEM), warping continuous optical bands with `GRA_Bilinear`, QA/SCL with `GRA_NearestNeighbour`, and harmonizing Sentinel-2 PB 04.00+ BOA `-0.1` offsets (`earthsearch:boa_offset_applied` guard). | Guarantees **0.0 m phase shift** between optical tiles and DEM pixels, prevents zero-nodata edge bleed, and eliminates BOA double-subtraction. |
| **Stage 2: Cloud Mask & HLS Landsat Infill** | Drops 9 invalid SCL classes, enforces `green >= 0.02`, takes dry-season temporal median (`n_obs`), and infills corridor cloud voids (`min_corridor_missing_pct >= 0.5%`) with HLS-harmonized (`hls_harmonize=True`) Planetary Computer Landsat 8/9 (`QA_PIXEL`). | Eliminates thin cirrus/shadow halos while healing localized corridor clouds without radiometric jumps. |
| **Stage 3: Water-Seeded Otsu & Ensemble Consensus** | Computes 256-bin Otsu `T_w` strictly inside a water-seeded riparian buffer (`250–600 m`), clamps inside `rail_mndwi`, and grows 8-connected hysteresis down to `max(rail_min, T_w - 0.05)` with wired `water_index_method` (`Ensemble Consensus` `AWEIsh`/`NDWI` veto or `MNDWI`). | Stops wet agricultural floodplains (`+68.15 km²` bleed at Patna) and mountain shadows while preserving shallow turbid threads. |
| **Step 1: Neg-Ctrl, Sensor-Scaled Open & Metric Dissolve** | Applies sensor-scaled circular opening (`r=1` at 30 m Landsat, `r=2` at 10 m S2), vectorizes water $\ge \text{min\_area\_ha}$, dissolves across tile overlaps in `CorridorMetricCRS` (`dynamic_utm`), and subtracts negative controls. | Eliminates tile-boundary seams and Web Mercator $\sec\phi$ inflation (`+26%–36%` -> `0.0%`) before bankline splitting. |
| **Step 2 (`Diff1`): Reach-Span Clip** | Retains polygons intersecting the buffered corridor with longitudinal span $\ge 300\text{ m}$ or area $\ge 0.25\text{ km}^2$. | Filters isolated oxbows, rice paddies, and urban retention ponds outside the active hydraulic corridor. |
| **Step 3 (`Diff2`): Per-Hole Island Fill** | Evaluates `max_island_area_m2` per individual hole centroid, filling bars while keeping mega-islands (`> max_island_area_m2`) open inside `Annual_River_Polygons`. | Separates ephemeral mid-channel bars from true permanent mega-islands (`Majuli 460 km²`, Yangtze Lower Islands). |
| **Step 4b (Optional): Flow-Conditioned HAND Barrier** | When `use_dem_barrier=True`, builds flow-conditioned **HAND** valley walls (`relief_mode="hand"`, $\Delta Z \ge \text{barrier\_relief\_m}$) minus active `Step2` water (`30 m` buffer), with width-adaptive flank checks. | Prevents morphological closing from crossing mountain ridges without pinching observed gorge channels. |
| **Step 4 (`Diff3`): Arc-Bounded Distributary Cut & Dam Weld** | Slices narrow canal mouths (`<= 280 m`, $\ge 30^\circ$) with `STRtree` arc bounds, bridges barrier-checked braids, and welds reaches separated across `<= 1,500 m` dam spillways. | Prevents irrigation canals from diverting banks while reconnecting dam-split mainstem pools (Gezhouba Dam, `32.75 km²` gorge recovery). |
| **Step 5 (`Diff4`): Belt Closing (Cap-Free)** | Closes the channel-belt polygon using reach-configured `corridor_half_width_m` and `max_island_area_m2` (zero hardcoded `10.5 km`/`2 km²` caps), while keeping Step 3 islands intact in `Annual_River_Polygons`. | Produces a watertight channel perimeter across `22 km`-wide braidplains without discarding outer anabranches or real islands. |
| **Steps 6–7: Width-Adaptive Voronoi Split & `trim_km` Clip** | Splits the Step 5 exterior via width-adaptive Voronoi medial axis (`voronoi_step_m`) into **Raw LB, RB, and Centerline**, trims terminal caps (`trim_km` wired), and strips end J-hooks. | Enforces Left/Right bank symmetry even on narrow reaches (`< 150 m`) and respects user `trim_km` settings. |
| **Step 8 (`Diff6/8`, `Step4c`)**: Gooseneck-Safe Loop Pruning | Prunes tributary confluence loops ($\xi, \eta \le 0.18$), low-water paleochannels ($\rho_{\text{water}} < 0.15$), hairpins, dry-terrace bulges, and retrograde momentum reversals guarded by `step1_water`. | Keeps banks pinned to the mainstem across crevasses and tributaries without amputating legitimate high-sinuosity gooseneck bends. |
| **Step 9: Smooth, Uncapped Exterior Wet-Snap & UTM QA** | Simplifies, applies Chaikin smoothing (alluvial only), snaps via transverse wet-edge search strictly to `best_poly.exterior` (`snap_search_dist_m=None`, no `40 m` clamp), enforces `min_channel_clearance_m`, and checks true-UTM `is_simple == True` and `count_utm_tentacles() == 0`. | Eliminates residual Step 5/8 chord offsets (`120 m -> 0.0 m`) and guarantees valid non-crossing banks for Part 2. |

---

## 4. Alternatives Considered & Empirical Proof

A major strength of Article 1 is backed-by-data comparison against simpler or platform-bound alternatives already tested in [`EXPERIMENT_LEDGER.md`](./EXPERIMENT_LEDGER.md) and archived runs:

1. **Sentinel-2 + Landsat Cloud STAC (`nogee_stac`) vs. Google Earth Engine (`GEE`) Comparison:**  
   - Across 4 Ganga test reaches (`EXP-PARITY-01`), both tracks agree with `0.0 m` grid shift, mask `IoU 0.8270–0.9695`, and P50 cross-track bankline offset `1.64–18.27 m` (median `~38.6–41.3 m` across the `938.72 km` Brahmaputra corridor; `doc_02_nogee_vs_gee_parity.png`), while eliminating GEE's `150 EECU-hr/month` compute cap (`GEE_PARTNER_TIER_APPLICATION.md`).
2. **Corridor-Seeded Clamped Otsu + Hysteresis vs. Unconstrained Global Otsu (`EXP-MASK-01`):**  
   - At Patna, unconstrained Otsu shifted threshold to `-0.098`, causing `+68.15 km²` of floodplain agricultural bleed (`142.68 km²` vs `52.27 km²` water area), cured cleanly by corridor seeding + `rail_mndwi` bounds + 8-connected hysteresis.
3. **Polygon-First Whole-Corridor Dissolution vs. Per-Tile Polyline Splicing (`ADR-011`):**  
   - Phase 7 experiments splicing extracted bank polylines tile-by-tile (`e59239e`) achieved only ~75–80% visual fidelity at cloud/braid junctions and discarded intermediate Step 1–5 water polygons; polygon-first corridor dissolution (`6d1b224`) resolved seam artifacts completely.
4. **Regime-Adaptive Closing + DEM Barrier vs. Blanket Isotropic Closing (`Frozen v3`, `ADR-006`):**  
   - Using a fixed `1,200 m` closing radius without terrain barriers sheared `1.4 km` rock spurs in Haridwar and bled `1.2 km` into Raiwala/Motichur towns, justifying optional regime-adaptive radii and DEM barriers.
5. **User-Supplied Guide Polyline vs. WorldCover Auto-Centerline Reconstruction (`ADR-014`):**  
   - Automatic ESA WorldCover Dijkstra routing required manual avoid-boxes across Yangtze lakes/ponds (`Paizhouwan` shortcut) and still required fallback `.lyrx` guidance at Wuhan/Gezhouba; accepting the user's guide polyline directly eliminates external WorldCover coupling and error-prone heuristics.

![No-GEE STAC vs Archived GEE Parity](../figures/doc_02_nogee_vs_gee_parity.png)

### 4.1 Version 1 (Beta) Hardening & Before vs. After Empirical Proof

Executing the exact Version 1 Part 1 test harness ([`docs/benchmarks/v1_before_after_part1_extraction.csv`](../benchmarks/v1_before_after_part1_extraction.csv)) across real 2022 tiles (`Brahmaputra Tile 06`, `Yangtze Tile 01`, `Ucayali Tile 12`) and invariant unit probes quantifies how removing `EPSG:3857` distortion, lifting the `40 m` snap cap, wiring `trim_km`/`water_index_method`, and introducing flow-conditioned **HAND** improve geometric fidelity:

![Version 1 Part 1 Extraction Before vs. After](../figures/audit/v1_before_after_part1_extraction.png)

| Case / Tile | Metric | Before (`70b18a1`) | After (`Version 1 Beta`) | Delta |
| :--- | :--- | ---: | ---: | :--- |
| **Brahmaputra Tile 06** (`26.8°N`) | Area / Length CRS Bias vs UTM (`%`) | `+26.15%` / `+12.13%` | **`0.0%` / `0.0%`** | `-100.0%` (`EPSG:32646`) |
| **Brahmaputra Tile 06** | LB Wet-Edge `P50 / P90` (`m`) & `<=50 m` (`%`) | `13.10` / `198.69 m` (`74.51%`) | **`8.10` / `123.51 m` (`85.15%`)** | `-38.2% P50`, `-37.8% P90`, `+10.64 pp` |
| **Yangtze Tile 01** (`30.7°N`) | Area / Length CRS Bias vs UTM (`%`) | `+35.88%` / `+16.56%` | **`0.0%` / `0.0%`** | `-100.0%` (`EPSG:32649`) |
| **Yangtze Tile 01** | LB Wet-Edge `P90` (`m`) / `<=50 m` (`%`) | `29.16 m` (`95.07%`) | **`18.03 m` (`96.63%`)** | `-38.2% P90`, `+1.56 pp` |
| **Yangtze Tile 01** (DEM Barrier) | DEM Barrier / Guided Step 5 Area (`km²`) | `1,779.02` / `61.27 km²` (Euclidean) | **`2,120.68` / `50.06 km²` (HAND)** | `+19.2%` confinement, `-18.3%` Step 5 bleed |
| **Ucayali Tile 12** (`6.5°S`) | RB Wet-Edge `P90` (`m`) / `<=50 m` (`%`) | `51.93 m` (`91.11%`) | **`18.40 m` (`95.41%`)** | `-64.6% P90`, `+4.30 pp` (`trim_km=5` delta `7.58 km`) |
| **Invariant Unit Probes** | `120 m` Snap Gap / `STAC water_index_method` | `120.0 m` / `0` (unwired) | **`0.0 m` / `1` (wired)** | `-100.0%` residual snap gap |

---

## 5. User Configurability & Hyperparameter Guide

Article 1 should dedicate a subsection showing how domain experts tune parameters based on river morphology (both in `RiverAnalysisTools.pyt` Tool `1.1`, where advanced tuning/DEM/credential parameters sit behind `show_advanced_options` progressive disclosure, and `river_analysis.extraction.extract_banklines`):

| Parameter | Default | Physical Meaning & Effect on Results | When to Adjust |
| :--- | :---: | :--- | :--- |
| `buffer_km` | `10.0 km` | Lateral half-width search corridor around the user's guide polyline | Increase (`15–25 km`) for mega-braided floodplains; decrease (`2–5 km`) inside tight canyons or ponded floodplains |
| `show_advanced_options` | `False` | Gates algorithmic, metric CRS, DEM, parallelism, and credential overrides in ArcGIS Pro Tool `1.1` GUI | Enable (`True`) in ArcGIS Pro (or pass advanced flags to `run_toolbox_cli.py`) when customizing parameters below |
| `metric_crs_mode` | `'dynamic_utm'` | Metric projection workspace (`'dynamic_utm'`, `'central_utm'`, `'corridor_tmerc'`, `'corridor_omerc'`, `'corridor_albers'`, `'epsg:3857'`) | Keep `'dynamic_utm'` for zero-distortion metric mapping; use `'corridor_albers'` for ultra-long multi-zone equal-area corridors |
| `trim_km` | `1.0 km` | Wired terminal trim distance at upstream/downstream extremities | Increase if oblique corridor boundaries produce end wrap-arounds |
| `water_offset` | `0.0` | Linear shift (`-0.25` to `+0.25`) added to corridor-seeded Otsu `T_w` | Positive (`+0.05`) rejects wet silt/sandbars; negative (`-0.05`) recovers turbid/shallow threads |
| `min_area_ha` | `2.0 ha` (`.pyt`) / `1.5 ha` (CLI/API) | Minimum contiguous water polygon area kept in Step 1 | Increase (`3–5 ha`) to drop dense farm ponds; decrease (`0.5–1.0 ha`) for narrow headwater streams |
| `water_index_method` | `'Ensemble Consensus (MNDWI + AWEI + NDWI)'` | Wired water-mask logic (`'Ensemble Consensus...'` vs `'MNDWI (Otsu)'`) | Keep Ensemble Consensus under mountain/cloud shadows; select `'MNDWI (Otsu)'` for fast pure-alluvial benchmarking |
| `hls_harmonize` / `min_corridor_missing_pct` | `True` / `0.5%` | NASA HLS bandpass alignment on Landsat infill when corridor missingness exceeds threshold | Keep defaults for seamless S2+Landsat gap healing |
| `kernel_radius` / `voronoi_step_m` / `snap_search_dist_m` | `None` (Auto-Scale) | Sensor-scaled Step 1 opening (`1 px` at 30 m, `2 px` at 10 m), width-adaptive Step 6 Voronoi sampling, and Step 9 exterior snap distance | Override manually only for custom synthetic sensitivity tests |
| `use_dem_barrier` / `relief_mode` / `barrier_relief_m` | `False` / `'hand'` / `30.0 m` | Opt-in 3D DEM valley-wall barrier (nested under `show_advanced_options` & `use_dem_barrier`) | Enable (`True`) for bedrock gorges, incised valleys, or steep alluvial fans |
| `save_monthly` | `False` (API) / `True` (`.pyt`) | Displayed in GUI as *"Save Intermediate 9-Step Diagnostic Layers"* (`name="save_monthly"`) | Enable (`True`) to export intermediate Step 1–9 and `Diff*` layers |
| `river_config_yaml` | Optional YAML | Piecewise station-km overrides for multi-regime mega-rivers | Supply when a single `1,000+ km` river spans gorge, meandering alluvial, and braided delta reaches |

---

## 6. Multi-Continent Validation Inventory & Expansion Plan

| River & Continent | Climate / Planform | Guide Length (km) | Executed Output (2022) | Wet-Edge P50 / <=50m | QA Check (`Tentacles / Crossings / NegCtrl`) | Verified Figure / JSON |
| :--- | :--- | :---: | :--- | :---: | :---: | :--- |
| **Ganga** (Asia) | Monsoonal alluvial -> braided | `1,770.80` | `LB 2,087.87 / RB 2,004.45 km` (4-reach No-GEE parity validated) | `IoU 0.827–0.970` (No-GEE vs GEE) | `0 / 0 / 0` | [`outputs/tables/nogee_vs_gee_parity_metrics.csv`](../../outputs/tables/nogee_vs_gee_parity_metrics.csv) |
| **Brahmaputra–Jamuna** (Asia) | High-energy mega-braidplain | `938.72` | `LB 1,180.19 / RB 1,204.89 km` (22 No-GEE tiles) | `13.24 / 12.90 m` (`76.7%`) | `0 / 0 / 0` | [`outputs/figures/brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png`](../../outputs/figures/brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png) |
| **Middle–Lower Yangtze** (Asia) | Dam-regulated + aquaculture floodplain | `1,402.00` | `LB 1,745.85 / RB 1,597.17 km` (27 No-GEE tiles, `688540c`) | `12.11 / 12.30 m` (`86.1%`) | `0 / 0 / 0` | [`outputs/figures/yangtze_2022_nogee_9step_over_raw_water.png`](../../outputs/figures/yangtze_2022_nogee_9step_over_raw_water.png) |
| **Ucayali–Upper Amazon** (South America) | Tropical winding & anabranching (South UTM `32718`) | `1,278.60` | `LB 1,764.67 / RB 1,737.41 km` (24 No-GEE tiles) | `11.57 / 11.71 m` (`93.1%`) | `0 / 0 / 0` | [`outputs/figures/ucayali_2022_nogee_9step_over_raw_water.png`](../../outputs/figures/ucayali_2022_nogee_9step_over_raw_water.png) |
| *(Optional Expansion Slot)* | **Africa / Europe / North America / Oceania** | User-supplied | Run `river-analysis extract` (Tool `1.1`) on Congo/Nile/Mississippi/Danube reaches | TBD upon run | — | — |

![Cross-Continental Extraction Overview](../figures/doc_01_continental_4river_overview.png)

> [!NOTE]
> For the complete peer-review scientific defensibility audit of Part 1 (including all Version 1 Beta Before vs. After proofs and remaining optical/cloud scope boundaries) and cross-continental step-by-step case studies, see [`AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md), [`MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md), and [`EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md`](./audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md).
