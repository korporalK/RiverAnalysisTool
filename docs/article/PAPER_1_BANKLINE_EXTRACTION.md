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

| Component | Exact V1.1 Contract | Where Implemented |
| :--- | :--- | :--- |
| **Mandatory Geometric Input** | User-supplied guide polyline (`in_guide_polyline` or `rivers/<river>/config.yaml` pointing to a guide GeoJSON) | [`RiverAnalysisTools.pyt`](../../RiverAnalysisTools.pyt), [`src/river_analysis/_tiling.py`](../../src/river_analysis/_tiling.py) |
| **Satellite Imagery Sources** | **Sentinel-2 L2A (10 m)** and **Landsat 8/9 C2 L2 (30 m)** via three user modes:<br/>1. Cloud STAC (`nogee_stac`, AWS Earth Search S2 + Planetary Computer Landsat void-infill — no token required)<br/>2. Direct Download (`m2m_download`, Copernicus CDSE + USGS M2M with `GPStringHidden` credentials)<br/>3. Local Pre-Downloaded Imagery Folder (`local_tiles`) | [`src/river_analysis/_stac_ingest.py`](../../src/river_analysis/_stac_ingest.py), [`src/river_analysis/extraction.py`](../../src/river_analysis/extraction.py) |
| **Optional Terrain Constraint** | Copernicus GLO-30 (30 m) or custom DEM raster (`use_dem_barrier = False` by default; enable for steep mountain/gorge reaches) | [`src/river_analysis/_terrain.py`](../../src/river_analysis/_terrain.py), [`scripts/TopographicConstraint.py`](../../scripts/TopographicConstraint.py) |
| **Part 1 Annual Outputs** | - **River Polygons** (`Annual_River_Polygons` / `Step5_Pruned_Channel_Envelope`)<br/>- **Left Banklines** (`Annual_Left_Banks` / `Step9_Final_Smoothed_LB`)<br/>- **Right Banklines** (`Annual_Right_Banks` / `Step9_Final_Smoothed_RB`)<br/>- **Centerlines** (`Annual_Centerlines` / `Step9_Final_Smoothed_Centerline`)<br/>- **24-layer auditable inspection GDB/GPKG** (optional diagnostic layers) | [`extract_banklines()`](../../src/river_analysis/extraction.py), [`extract_corridor_full_9step.py`](../../scripts/extract_corridor_full_9step.py) |

> [!NOTE]
> An earlier Stage 0 prototype that reconstructed a river centerline from ESA WorldCover 2021 was retired in V1.1 and archived under [`experiments/legacy/stage0_worldcover_datum/`](../../experiments/legacy/stage0_worldcover_datum/generate_river_static_datum.py). Likewise, Google Earth Engine (GEE) cloud export scripts were moved to [`experiments/legacy/gee_comparison/`](../../experiments/legacy/gee_comparison/gee_river_exporter.py) and serve solely as empirical cross-track benchmarks in Section 4 of Article 1.

---

## 3. Step-by-Step Methodology & Justification

Article 1 should walk readers sequentially through two coupled sub-pipelines—spectral masking (`Stages 1–3`) and corridor-scale vector topology reconstruction (`Steps 1–9`)—justifying why each stage exists:

| Stage / Step | What Happens in Code | Why Needed (Problem Solved) |
| :--- | :--- | :--- |
| **Guide Tiling (`_tiling.py`)** | Slices user guide polyline into `50–120 km` overlapping UTM chunks (`6–10 km` overlap), padded laterally by `buffer_km` or local regime half-width. | Bounds per-tile memory and selects the local UTM zone (`EPSG:326xx` / `327xx`) for low-distortion pixel grids (`D5`). |
| **Stage 1: Snapped UTM Ingest** | Snaps bounds outward to exact multiples of `10 m` (optical) and `30 m` (optional DEM), warping bands with `GRA_NearestNeighbour` and applying Sentinel-2 baseline BOA `-0.1` offset harmonization. | Guarantees **0.0 m phase shift** between optical tiles and DEM pixels and prevents zero-nodata borders from corrupting reflectance averages. |
| **Stage 2: Cloud Mask & Landsat Infill** | Drops 9 invalid SCL classes, enforces `green >= 0.02`, takes dry-season temporal median (`n_obs`), and infills residual cloud voids (`missing >= 2.0%`) with Planetary Computer Landsat 8/9 C2 L2 (`QA_PIXEL`). | Eliminates thin cirrus/shadow halos (`P0-2` flood-peak OR inflation cure) while healing persistent cloud gaps without degrading clear `10 m` S2 pixels. |
| **Stage 3: Corridor-Seeded 256-Bin Otsu + Hysteresis** | Computes Otsu `T_w` strictly inside a corridor seed buffer (`NDVI < 0.15`, `B11 < 0.18`), clamps inside `rail_mndwi`, then grows 8-connected components down to `max(rail_min, T_w - 0.05)`. | Stops wet agricultural floodplains (e.g., `+68.15 km²` unconstrained Otsu bleed at Patna) while preserving shallow turbid edge threads. |
| **Step 1: Neg-Ctrl & Dissolve** | Applies $r=2\text{ px}$ morphological opening, vectorizes water $\ge \text{min\_area\_ha}$ (`1.5–2.0 ha`), dissolves across all tile overlaps in polygon space via `STRtree`, and subtracts negative controls. | Eliminates tile-boundary seams completely before any centerline or bankline split occurs (`ADR-011`). |
| **Step 2 (`Diff1`): Reach-Span Clip** | Retains polygons intersecting the buffered corridor with longitudinal span $\ge 300\text{ m}$ or area $\ge 0.25\text{ km}^2$. | Filters isolated oxbows, rice paddies, and urban retention ponds outside the active hydraulic corridor. |
| **Step 3 (`Diff2`): Regime Island Fill** | Fills interior bars up to `max_island_area_m2` while leaving mega-islands (`Majuli 460 km²`, Yangtze Lower Islands) open until outer-ring extraction. | Separates submerged/seasonal mid-channel bars from true semi-permanent mega-islands. |
| **Step 4b (Optional): DEM Valley Barrier** | When `use_dem_barrier=True`, builds valley walls where $\Delta Z \ge \text{barrier\_relief\_m}$ (default `30 m`) minus active `Step2` water (`30 m` buffer). | Stops morphological closing from climbing bedrock gorges or alluvial fans while never pinching observed gorge channels (`water-carved`). |
| **Step 4 (`Diff3`): Distributary Cut & Dam Weld** | Slices narrow canal/distributary mouths (`<= 280 m`, $\ge 30^\circ$), bridges lateral/longitudinal braid gaps, and welds reaches separated across `<= 1,500 m` dam spillways. | Prevents minor irrigation canals from diverting banks while reconnecting dam-split mainstem pools (proven at Gezhouba Dam, `32.75 km²` gorge recovery). |
| **Step 5 (`Diff4`): Belt Closing & Exterior Ring** | Closes the channel-belt polygon (`simplify 15 m`), logs pruned lateral spurs, and extracts the clean **Annual River Polygon** exterior. | Produces a watertight polygonal domain whose boundary forms the continuous channel perimeter. |
| **Steps 6–7: Voronoi Split & Terminal Clip** | Splits the Step 5 polygon exterior via Voronoi medial axis into **Raw LB, RB, and Centerline**, trims terminal cross-channel caps (`trim_km`), and removes end J-hooks. | Enforces symmetry between Left/Right banks and derives an interior centerline simultaneously from the polygon itself. |
| **Step 8 (`Diff6/8`, `Step4c`)**: 3-Tier Loop Pruning | Prunes tributary confluence loops ($\xi, \eta \le 0.18$), low-water paleochannels ($\rho_{\text{water}} < 0.15$), hairpins, and retrograde momentum reversals without cutting active water. | Keeps banks pinned to the true mainstem channel across crevasses, abandoned meander scars, and tributary mouths. |
| **Step 9: Smooth, Wet-Snap & UTM QA** | Simplifies, applies Chaikin smoothing (alluvial only), snaps gently to `Step2` wet edges, enforces `min_channel_clearance_m`, and checks true-UTM `is_simple == True` and `count_utm_tentacles() == 0`. | Guarantees valid, non-crossing Left/Right banklines ready for direct ingestion by Part 2 tools. |

---

## 4. Alternatives Considered & Empirical Proof

A major strength of Article 1 is backed-by-data comparison against simpler or platform-bound alternatives already tested in [`EXPERIMENT_LEDGER.md`](../experiments/EXPERIMENT_LEDGER.md) and archived runs:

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

---

## 5. User Configurability & Hyperparameter Guide

Article 1 should dedicate a subsection showing how domain experts tune parameters based on river morphology (both in `RiverAnalysisTools.pyt` Tool `1.1`, where advanced tuning/DEM/credential parameters sit behind `show_advanced_options` progressive disclosure, and `river_analysis.extraction.extract_banklines`):

| Parameter | Default | Physical Meaning & Effect on Results | When to Adjust |
| :--- | :---: | :--- | :--- |
| `buffer_km` | `10.0 km` | Lateral half-width search corridor around the user's guide polyline | Increase (`15–25 km`) for mega-braided floodplains; decrease (`2–5 km`) inside tight canyons or ponded floodplains |
| `show_advanced_options` | `False` | Gates algorithmic, DEM, parallelism, and credential overrides in ArcGIS Pro Tool `1.1` GUI | Enable (`True`) in ArcGIS Pro (or pass advanced flags to `run_toolbox_cli.py`) when customizing parameters below |
| `trim_km` | `1.0 km` | Terminal trim distance at upstream/downstream extremities | Increase slightly if oblique corridor boundaries produce end wrap-arounds |
| `water_offset` | `0.0` | Linear shift (`-0.25` to `+0.25`) added to corridor-seeded Otsu `T_w` | Positive (`+0.05`) rejects wet silt/sandbars; negative (`-0.05`) recovers turbid/shallow threads |
| `min_area_ha` | `2.0 ha` (`.pyt`) / `1.5 ha` (CLI) | Minimum contiguous water polygon area kept in Step 1 | Increase (`3–5 ha`) to drop dense farm ponds; decrease (`0.5–1.0 ha`) for narrow headwater streams |
| `water_index_method` | `Ensemble Consensus` | Index mode (`Ensemble Consensus`, `MNDWI`, `AWEIsh`, `AWEInsh`, `NDWI`) | Use `AWEIsh` under heavy canyon/mountain shadows |
| `use_dem_barrier` | `False` | Toggles optional 3D DEM valley-wall barrier (`barrier_relief_m = 30.0 m`, nested under `show_advanced_options` & `use_dem_barrier`) | Enable (`True`) for bedrock gorges, incised valleys, or steep alluvial fans |
| `save_monthly` | `False` | Displayed in GUI as *"Save Intermediate 9-Step Diagnostic Layers"* (`name="save_monthly"`) | Enable (`True`) to export intermediate Step 1–9 and `Diff*` layers |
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
> For the peer-review scientific defensibility audit of Part 1 (including V1.2 radiometric/STAC fixes and V2.0 `EPSG:3857` / FABDEM-HAND roadmap limitations) and the cross-continental step-by-step case studies, see [`AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md`](../audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md) and [`EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md`](../audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md).
