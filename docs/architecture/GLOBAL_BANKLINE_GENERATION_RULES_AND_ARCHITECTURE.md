# Global Bankline Generation Rules & End-to-End Architecture

> **Scope & Fidelity Guarantee:** Every equation, threshold, function name, file path, coordinate, and QA number in this document is taken directly from the verified production scripts and CSV/JSON outputs in `RiverAnalysisTool` on the 1,770.80 km Ganga 2022 full-corridor benchmark. Nothing unimplemented or speculative is included.

---

## 1. Executive Architecture & End-to-End Pipeline Flow

The `RiverAnalysisTool` pipeline transforms raw multi-spectral satellite imagery (Sentinel-2 + Landsat), global elevation models (Copernicus DEM GLO-30 + MERIT Hydro HAND), and a river guide centerline into continuous, simple (`is_simple = True`), non-crossing left/right river banklines suitable for global fluvial migration analysis.

The core design principle is **decoupling what is water from what defines the active river channel belt, locking canyon reaches to topography, and enforcing scale-invariant dimensionless geometry on the resulting boundary curves**:

1. **Stage 0 (Cloud Export):** Export seasonally constrained, cloud-masked multi-band imagery and terrain rasters via Google Earth Engine (`scripts/RiverInputExport_v3.js`).
2. **Stage 1 (Optical Water Extraction):** Compute multi-index water signals with strict cloud/vegetation/SWIR/shadow veto gates, local seeded Otsu thresholding, dual-threshold spatial hysteresis, cross-resolution Sentinel-2 (10 m) + Landsat (30 m) infill fusion, and temporal persistence voting (`scripts/RiverBodyExtractor.py`).
3. **Stage 2 (Hydrologic Classification, Morphometric Closing & Jordan Split):** Classify raw water bodies into `MAIN_RIVER` (`In_Bankline_Domain = 1`) vs. `ARTIFICIAL` / `UNCERTAIN` (`In_Bankline_Domain = 0`), bridge dry sandbar gaps, close the channel-belt envelope per reach (`REACH_TABLE`), slice dead-end distributary mouths, and split the closed polygon along its Voronoi/guide centerline into left and right Jordan boundary arcs (`scripts/run_corridor_wide_classification_and_domain_partition.py`, `scripts/execute_stage3_active_belt_and_banklines.py`, `scripts/RiverBodyExtractor.py`).
4. **Stage 3 (Topographic Gorge Confinement & Dimensionless Remediation):** Lock mountain canyons to Copernicus GLO-30 relief & slope constraints (`scripts/TopographicConstraint.py`, `scripts/rebuild_upstream_bankfull_clean.py`), prune off-channel tentacles/canals using dimensionless neck ratios ($\xi, \eta$), protect active mega-braidplains via loop water density ($\rho_{\text{water}}$), smooth gently with Douglas-Peucker + Chaikin, and guarantee zero cross-bank collisions (`scripts/rebuild_stage3_and_current_best_clean.py`, `scripts/RiverBodyExtractor.py`).
5. **Stage 4 (Seamless Multi-Reach Splicing & QA):** Splice heterogeneous source reaches (`Upstream_v1_8 -> Oct15_fill -> Stage3 -> Oct15_fill`) at tangent-aligned geometric intersections (`0.000 m` gap), trim AOI/barrage cross-channel end-caps, and verify zero tentacles and zero cross-bank intersections (`scripts/join_full_corridor_banklines.py`, `scripts/validate_global_banklines_qa.py`).
6. **Stage 5 (Global River Portability):** Generalize the exact ruleset to any global river using local UTM projection, dynamic seeded Otsu rails, Copernicus DEM relief detection, and dimensionless pruning invariants.

```mermaid
flowchart TD
    S0["Stage 0: GEE Export (S2 SR + Dynamic World + Copernicus GLO-30 DEM + MERIT HAND)"] --> S1A["Stage 1A: Spectral Indices (MNDWI, NDWI, NDVI, AWEIsh, AWEInsh) & Vetoes"]
    S1A --> S1B["Stage 1B: Bounded Otsu + Dual-Threshold Hysteresis (binary_propagation / label)"]
    S1B --> S1C["Stage 1C: S2 10m + Landsat 30m Fusion & Temporal Persistence (>= 0.35)"]
    S1C --> S2A["Stage 2A: Corridor Classification (In_Bankline_Domain = 1 vs 0)"]
    S2A --> S2B["Stage 2B: Hydraulic Gatekeeper & Gap Bridging (bridge_channel_gaps)"]
    S2B --> S2C["Stage 2C: Reach-Adaptive Belt Closing (REACH_TABLE) + slice_distributary_mouths"]
    S2C --> S2D["Stage 2D: Jordan Curve Split (split_banks_from_polygon) & End-Cap Trim"]
    S2D --> S3A{"Geomorphic Regime?"}
    S3A -- "Confined Gorge (Relief >= 50m / win < 15m exit)" --> S3G["Copernicus DSM Gorge Lock (dz <= 12m, slope <= 28 deg, 450m corridor) + Tight Hairpin (<= 160m)"]
    S3A -- "Alluvial / Piedmont / Braidplain" --> S3P["Dimensionless Pruner (xi <= 0.18, eta <= 0.18) + Hairpin Pruner (<= 860m) + Wet-Snap / Macro Pruner"]
    S3G --> S3S["Stage 3F: smooth_bankline_two_step & enforce_non_crossing_banks (clearance >= 10m)"]
    S3P --> S3S
    S3S --> S4["Stage 4: Multi-Reach Exact Intersection Splice (0.000 m gap) & QA Gate (0 tentacles)"]
```

---

## 2. Stage 0 & Stage 1 — Multi-Sensor Optical Extraction, Vetoes & Cross-Resolution Fusion

Source files: [scripts/RiverInputExport_v3.js](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverInputExport_v3.js), [scripts/RiverBodyExtractor.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverBodyExtractor.py).

### 2.1 Google Earth Engine Pre-Export (`RiverInputExport_v3.js`)

For any target river reach AOI and low-flow/post-monsoon date window (configured in `RiverInputExport_v3.js` as `seasonStart = '10-15'`, `seasonEnd = '11-30'`, `scale = 10` m, auto-assigned local UTM EPSG via `crsFor(aoi)`):

- **Collection & Scene Filtering:** `COPERNICUS/S2_SR_HARMONIZED` filtered by `CLOUDY_PIXEL_PERCENTAGE < 60` (`maxCloudPct = 60`).
- **Pre-Median SCL Masking (`maskS2`):** Drops SCL classes `1` (saturated/defective), `3` (cloud shadow), `8` (cloud medium probability), `9` (cloud high probability), `10` (thin cirrus), and `11` (snow/ice) before computing per-pixel seasonal median reflectances divided by `10000`.
- **Seeded Adaptive Otsu (`seededThreshold`):** Samples `GOOGLE/DYNAMICWORLD/V1` mode water (`dw_label == 0`) buffered by `seedRadiusM = 250` m (falling back to the full AOI if seed pixel count `<= 200`), runs a 255-bin Otsu histogram (`histThreshold`, scale `30` m), and clamps `MNDWI` and `NDVI` thresholds only by wide safety rails:
  - `railMNDWI = [-0.25, 0.25]`
  - `railNDVI = [0.10, 0.45]`
  - Logs both raw (`mndwi_threshold_raw`, `ndvi_threshold_raw`) and clamped (`mndwi_threshold_used`, `ndvi_threshold_used`) values in a per-reach CSV.
- **Exported Per-Reach Year GeoTIFF (Int16, indices scaled $\times 10000$):** 10 core bands `[MNDWI, NDVI, BSI, water, veg, bare, built, dw_bare, dw_label, n_obs]` (plus optional raw optical bands `[B2, B3, B4, B8, B11]`).
  - Note on Soil Index: $\text{BSI} = \frac{(\text{SWIR1} + R) - (\text{NIR} + B)}{(\text{SWIR1} + R) + (\text{NIR} + B)}$.
- **Exported Per-Reach Terrain GeoTIFF (Float32, `scale = 30` m):** 3 bands `[elev_m, slope_deg, hand_m]` from `COPERNICUS/DEM/GLO30` (`DEM`), `ee.Terrain.slope(dem)`, and `MERIT/Hydro/v1_0_1` (`hnd`).

### 2.2 Local Spectral Indices (`RiverBodyExtractor.py`)

Given scaled reflectance bands $B$ (Blue), $G$ (Green), $R$ (Red), $\text{NIR}$, $\text{SWIR1}$, and $\text{SWIR2}$:

$$
\text{MNDWI} = \frac{G - \text{SWIR1}}{G + \text{SWIR1}} \qquad \text{NDWI} = \frac{G - \text{NIR}}{G + \text{NIR}} \qquad \text{NDVI} = \frac{\text{NIR} - R}{\text{NIR} + R}
$$

$$
\text{AWEI}_{\text{sh}} = B + 2.5\,G - 1.5\,(\text{NIR} + \text{SWIR1}) - 0.25\,\text{SWIR2}
$$

$$
\text{AWEI}_{\text{nsh}} = 4.0\,(G - \text{SWIR1}) - (0.25\,\text{NIR} + 2.75\,\text{SWIR2})
$$

Division guards require denominator $> 10^{-6}$ and finite pixels; invalid pixels are set to `NaN` so they never bias histograms.

### 2.3 Sensor Cloud/QA Masking & False-Positive Veto Gates

In `compute_binary_water_mask_raster`:

1. **Sentinel-2 SCL Mask (`mask_sentinel2_scl`):** Excludes classes `[0, 1, 2, 3, 7, 8, 9, 10, 11]` when `mask_cirrus=True` (leaving valid clear classes `4` Vegetation, `5` Bare/Sandbar, `6` Water).
2. **Landsat Collection 2 Level-2 `QA_PIXEL` Bitmask (`mask_landsat_qa_pixel`):** Masks invalid bits `0..5` (`(1<<0)|(1<<1)|(1<<2)|(1<<3)|(1<<4)|(1<<5)` = Fill, Dilated Cloud, Cirrus, Cloud, Cloud Shadow, Snow). **Bit 6 (Clear `0x40`) and Bit 7 (Water `0x80`) are NEVER masked.**
3. **Reflectance Floor & Spectral Cloud Veto:**
   - `green_valid`: `b_green >= 0.03` (eliminates deep mountain hill-shadows and boundary zeros).
   - `spectral_cloud`: `(b_blue > 0.20) & (b_green > 0.20) & (b_red > 0.20) & (b_swir > 0.15)` when Blue/Red are present, else `(b_green > 0.25) & (b_swir > 0.20)`.
4. **Land / Sandbar / Vegetation Vetoes:**
   - `veg_veto`: `ndvi > 0.18` (removes wet croplands, algae, rice paddies).
   - `swir_veto`: `(b_swir > 0.20) & ~(awei_sh > 0)` (removes dry bright sandbars and clouds unless `AWEIsh > 0`).
   - `scl_land_veto` (when NIR/Red/Blue are unavailable): `((b_scl == 5) & (mndwi <= 0.25)) | (b_scl == 4)`.

### 2.4 Bounded Otsu, Ensemble Consensus & Dual-Threshold Hysteresis

- **Bounded Otsu (`calculate_otsu_threshold`):** Evaluates a 256-bin histogram over `[-1.0, 1.0]` maximizing between-class variance, then clamps MNDWI to `[-0.08, 0.15]` (fallback `0.00`) and NDWI to `[-0.15, 0.20]` (fallback `0.00`).
- **Default Ensemble Consensus (`water_index_method="ensemble"`):** Combines binary votes across available indices (`mndwi > otsu_thresh`, `ndwi > 0.0`, `awei_sh > 0.0`, `awei_nsh > 0.0`):
  - If `n_active >= 3`: Core seeds require `(votes >= 2) | (mndwi_water & awei_sh_water)`; candidates require `(votes >= 1) | (mndwi > otsu_thresh - 0.08)`.
  - If `n_active == 2`: Core seeds require `(votes >= 2) | (mndwi > max(0.02, otsu_thresh))`; candidates require `votes >= 1`.
  - Single index fallback: Core `mndwi > max(0.02, otsu_thresh)`, candidate `mndwi > min(-0.08, otsu_thresh - 0.08)`.
- **Dual-Threshold Spatial Hysteresis:** Both `core_seeds` and `candidates` are filtered by `(~veg_veto) & (~swir_veto) & (~scl_land_veto) & valid_pixels`. Connected components of `candidates` (`scipy.ndimage.label`) are retained if and only if they contain at least one `core_seeds` pixel. Voids remain labeled `255` (`preserve_nodata=True`).

### 2.5 Cross-Resolution Fusion & Temporal Persistence

- **`fuse_cross_resolution_water_masks`:** Preserves 10 m Sentinel-2 geometry globally; infills only void/cloud pixels (`val == 255` or `254`) from 30 m Landsat masks via post-index `NEAREST` resampling so narrow sandbars are never blurred to 30 m.
- **`compute_temporal_water_persistence` & `raster_first_annual_union`:** Over $N$ clear observations in a year (optionally excluding monsoon months `[6, 7, 8, 9]`), computes per-pixel water frequency:

$$
f_{\text{water}}(x, y) = \frac{N_{\text{water}}(x, y)}{N_{\text{valid}}(x, y)}
$$

Pixels with $N_{\text{valid}} \ge 1$ and $f_{\text{water}} \ge 0.35$ (`persistence_threshold = 0.35`) are classified as persistent channel water (`1`); pixels never clearly observed across all passes remain `255`.

---

## 3. Stage 2 — Morphometric Reach Adaptation, 5-Tier Cleaning, Gap Bridging & Jordan Split

Source files: [scripts/run_corridor_wide_classification_and_domain_partition.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/run_corridor_wide_classification_and_domain_partition.py), [scripts/RiverBodyExtractor.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverBodyExtractor.py), [scripts/execute_stage3_active_belt_and_banklines.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/execute_stage3_active_belt_and_banklines.py).

### 3.1 Canonical Longitudinal Reach Table (`REACH_TABLE`)

`RiverBodyExtractor.py` (lines `126-211`) parameterizes geomorphic variability along guide centerline station $s$ (in meters) across six reaches:

| Reach Name | Station Range (km) | Corridor Half-Width (m) | Max Braid Prox. (m) | Max Braid Gap (m) | Max Braid Dist. Guide (m) | Macro Loop Ceiling (m) | Closing Long. (m) | Closing Lat. (m) | Bridge Width (m) | Step2 Max Prox. (m) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Upper Ganga (Rishikesh - Narora) | `0 - 450` | 3,500 | 400 | 600 | 1,200 | 1,000 | 120 | 35 | 300 | 250 |
| Middle Ganga (Narora - Buxar) | `450 - 1,500` | 4,500 | 700 | 2,500 | 4,500 | 4,500 | 180 | 40 | 600 | 400 |
| Bihar / Patna Mega-Braidplain | `1,500 - 1,650` | 8,500 | 2,500 | 5,000 | 8,000 | 4,000 | 250 | 50 | 800 | 800 |
| Munger–Sultanganj Geomorphic Narrows | `1,650 - 1,765` | 4,500 | 2,500 | 2,000 | 4,000 | 4,000 | 250 | 50 | 800 | 800 |
| Kahalgaon/Sahibganj Mega-Braidplain | `1,765 - 1,930` | 8,500 | 2,500 | 5,000 | 8,000 | 4,000 | 250 | 50 | 800 | 800 |
| Delta / Farakka | `1,930 - inf` | 6,500 | 1,200 | 1,200 | 2,500 | 2,500 | 150 | 40 | 600 | 400 |

### 3.2 Hydrologic Classification & Decoupled Bankline Domain Partitioning

In `run_corridor_wide_classification_and_domain_partition.py`, all `5,169` raw Stage 1 water polygons (`2,068.05 km²` ground area across local UTM 44N/45N, split at `84.0°E`) are classified using strictly metric ground morphometrics (`char_wid = 2 * Area / Perim`, `axis_len`, `aspect = axis_len / max(1, char_wid)`, `straightness = chord / max(1, axis_len)`, `two_end_connected` = both terminal axis ends within `<= 1,200 m` of primary mainstem, and active braid belt check inside `mainstem_union.buffer(800).buffer(-800)`):

- **Excluded (`In_Bankline_Domain = 0` — `2,678` features, `290.53 km²` ground):**
  - `ARTIFICIAL / CANAL`: outside braid belt with `axis_len >= 1000 m`, `aspect >= 15.0`, `straightness >= 0.70`, `char_wid <= 90.0 m` (or verified negative-control canals) — `129` features (`23.20 km²`).
  - `ARTIFICIAL / POND_OR_PIT`: outside braid belt with `min_dist_river >= 1200 m`, `aspect < 3.5`, `area_ground_ha <= 15.0` (or verified pits/drains) — `632` features (`11.07 km²`).
  - `UNCERTAIN` (isolated oxbows, paleochannels, floodplain wetlands) — `1,917` features (`256.27 km²`).
- **Included (`In_Bankline_Domain = 1` — `2,491` features, `1,777.51 km²` ground):**
  - `PRIMARY_MAINSTEM` (`392` features, `1,667.27 km²`) and `CONNECTED_ANABRANCH` / `BELT_INTERIOR_ANABRANCH` (`2,099` features, `110.24 km²`).

### 3.3 5-Tier Cleaning, Gap Bridging, Belt Closing & Jordan Split

1. **Tier 1 (`tier1_bottleneck_pruning`):** 2D disk morphological opening (`kernel_radius = 2` pixels = `20 m` at 10 m pixel size, or derived from `min_neck_width_m`) severs 1–2 pixel canal/ditch necks before vectorization.
2. **Tier 2 (`tier2_reach_span_filter`):** Keeps polygons intersecting `guide_line.buffer(corridor_width_m / 2)` (default `4,000 m` width), within `max_lateral_distance_m = 500 m` of primary channel components (`>= 500,000 m²`), and spanning at least `max(min_reach_span_m=1000, total_guide_len * 0.25)`.
3. **Tier 3 (`tier3_eradicate_holes`):** Fills interior mid-channel sandbars/islands `<= max_island_area_m2` (`1,000,000 m²` in Stage 3; `1,500,000 m²` in upstream build) while preserving larger dry mainland islands.
4. **Gap Bridging (`bridge_channel_gaps`):**
   - *Hydraulic Geometry Gatekeeper:* Rejects polygons not touching `guide_line` whose net width `(2 * Area / Perim) - 2 * welding_buffer_m < min_braid_char_width_m` (`25.0 m` in Stage 3; `20.0 m` upstream) and `(elongation > 40.0 or length > 3000.0)`.
   - *Welding & Bridging:* Welds pixel-corner contacts with `welding_buffer_m = 15.0 m`, performs multi-braid lateral bridging first, then longitudinal guide-line bridging across dry sills/barrages (`max_bridge_gap_m = 25,000 m` default, `75,000 m` in Stage 3 execution, `7,500 m` upstream). Tracks synthetic bridges with `Is_Synthetic = 1`.
5. **Channel-Belt Envelope Closing (`close_channel_belt_envelope` & `slice_distributary_mouths`):**
   - Excises any topographic barrier (`mountain_barrier.difference(guide_line.buffer(50.0))`), clamps to reach-adaptive corridor polygon, and applies anisotropic reach-adaptive closing (`closing_longitudinal_m`, `closing_lateral_m` from `REACH_TABLE`).
   - `slice_distributary_mouths` (`max_mouth_width_m = 280.0 m` default, `min_divergence_angle_deg = 30.0°`, `reconvergence_lookahead_km = 15.0 km`, `min_branch_water_area_sqkm = 1.0 km²`) cuts dead-end irrigation offshoots without severing re-converging mainstem braids.
6. **Tier 4 & Tier 5 Cleaning (`tier4_prune_tributary_stubs`, `tier5_trim_end_caps`):** Simplifies with `simplify_tol = 15.0 m` and trims AOI/corridor end-caps (`1,000.0 m` in Stage 3, `150.0 m` upstream).
7. **Medial Axis & Jordan Curve Split (`derive_medial_axis_centerline`, `split_banks_from_polygon`):** Computes Voronoi ridge segments strictly inside `river_poly`, finds the shortest connected path oriented upstream-to-downstream, and cuts the closed exterior Jordan ring (`river_poly.exterior`) using normal cross-sections at upstream (`c_pts[0]`) and downstream (`c_pts[-1]`) ends so that both banks start strictly simple (`is_simple = True`) and free of terminal cross-caps.

---

## 4. Stage 3 — Topographic Gorge Confinement & Dimensionless Streamline Remediation Rules

Why Stage 2 alone failed in two regimes — and how Stage 3 fixes both systematically:
- **Upstream Failure Mode (`Upstream_v1_8` Pre-Fix):** Optical water classification in Himalayan canyons (`78.16°E–78.60°E`, `29.7°N–30.15°N`) was corrupted by steep valley hill-shadows and tile-boundary artifacts, creating a `23.39 km` lateral drift toward Dehradun (`78°17'39"E, 30°5'10"N`) and straight `6.35 km` overland jumps.
- **Downstream Failure Mode (`Stage3` Pre-Fix):** Morphological closing / low-flow tributary connections left protruding dead-end tentacles (e.g., Mirzapur-Sirsa `82°3'29"E, 25°15'18"N`, Sonpur `85.045°E, 25.668°N`, Chapra-Revelganj Ghaghara loop, Danapur Sone intrusion, Budaun chute).

### 4.1 Generalized Topographic Valley Constraint (`TopographicConstraint.py`)

Works identically at any elevation globally (sea level to Himalayas) by computing local relative relief rather than absolute elevation:

1. **Moving-Median Riverbed Profile (`extract_riverbed_profile`):** Samples DEM elevation every `50.0 m` along `guide_line` and smooths with an 11-point `median_filter` to suppress bridges, dams, and DEM spikes into a continuous waterbed elevation curve $Z_{\text{talweg}}(s)$.
2. **Local Relative Relief & Regime Classifier (`detect_valley_confinement`, `detect_longitudinal_regimes`):** Evaluates 50 km rolling reaches along transverse transects at `±350.0 m` (`sample_interval_m = 200.0 m`):
   - **Confined Bedrock Gorge:** `mean_relief >= 50.0 m` (or `mean_relief >= 30.0 m` & `max_relief >= 150.0 m` on reaches `< 50 km`) $\implies$ `recommended_closing_m = 60.0 m`.
   - **Semi-Confined Valley:** `mean_relief >= 25.0 m` $\implies$ `recommended_closing_m = 200.0 m`.
   - **Unconfined Alluvial Plain:** `mean_relief < 25.0 m` $\implies$ `recommended_closing_m = 800.0 m`.
3. **Topographic Barrier Polygons (`build_topographic_barrier_polygon`):** Any grid cell where $\Delta Z = Z_{\text{DEM}}(x, y) - Z_{\text{talweg}}(s_{\text{nearest}}) > \text{barrier\_relief\_m}$ (`30.0 m` default, `min_barrier_area_m2 = 2,500 m²`, evaluated in 50 km chunks with 5 km overlap) becomes an impassable physical barrier polygon excised from the channel belt.

### 4.2 Upstream Water-First + Copernicus GLO-30 DEM Gorge Lock (`rebuild_upstream_bankfull_clean.py`)

Rebuilds `Ganga_2022_Left_Bank_Upstream_v1_8` and `Ganga_2022_Right_Bank_Upstream_v1_8` (Devprayag to Bijnor, `0–112.5 km` UTM centerline) directly from Sentinel-2 masks (`gorge_test_2022_masks`, `piedmont_test_2022_masks`), `Domain 1` polygons, and Copernicus 30 m DSM (`Copernicus_DSM_10_N30_00_E078_00.tif`):

- **Automatic Bilateral Gorge Exit Detection (`analyze_gorge_boundary`):** Starting past `45.0 km`, scans rolling 4-station median lateral relief (`win_l`, `win_r` sampled at `150, 250, 350, 450 m` minus centerline minimum over `[-30, 0, +30] m`). The canyon exits into the Rishikesh-Haridwar alluvial fan where `win_l < 15.0 m or win_r < 15.0 m`.
- **Pixel-Level Gorge & Shadow Rejection (`extract_tile_water_polygons`):**
  - **Corridor clamp:** `dist_to_centerline <= 450.0 m` inside gorge, `<= 2200.0 m` in piedmont.
  - **Elevation above local river $\Delta Z$:** `<= 12.0 m` in gorge, `<= 20.0 m` in piedmont.
  - **Spectral shadow veto (gorge):** `(NDVI * 10000 > 1200) & (MNDWI * 10000 < 1500)` (i.e., `NDVI > 0.12` and `MNDWI < 0.15`).
  - **Steep cliff veto (gorge):** `(slope_deg > 28.0) & ((dz > 5.0) | (MNDWI * 10000 < 1500))`.
  - **Canal/pit exclusion (piedmont):** Pixels inside 2-iteration dilated `Domain 0` minus `Domain 1`.
  - **Minimum component filter:** Connected clusters `< 5` pixels or polygons `< 400.0 m²` dropped.
- **Regime-Split Bankline Cleanup:**
  - *Gorge reach:* **Disabled** confluence loop pruning; tight hairpin pruning ONLY (`max_neck_width = 160.0 m`, `min_loop_length = 250.0 m`, `max_loop_length = 2500.0 m`, `max_passes = 2`) followed by `smooth_bankline_two_step(..., is_mountain_gorge=True)` (conservative DP simplification `<= 4.0 m`, zero corner-cutting Chaikin) so canyon walls never move off bedrock.
  - *Piedmont reach:* `prune_dimensionless_confluence_loops(xi=0.18, eta=0.18, max_mouth_width_m=900.0, step_val=3)` + `prune_hairpin_loops(max_neck_width=860.0, min_loop_length=350.0, max_loop_length=25000.0, max_passes=4)` + `smooth_bankline_two_step(is_mountain_gorge=False)`.
  - *Non-crossing & Densification:* `enforce_non_crossing_banks(..., min_clearance_m=10.0)` and `densify_long_segments(..., max_seg_m=200.0)`.

### 4.3 Scale-Invariant Dimensionless & Morphological Bankline Pruners (`RiverBodyExtractor.py`, `rebuild_stage3_and_current_best_clean.py`)

For alluvial, braided, and deltaic reaches outside confined bedrock gorges, Stage 3 applies a strict cascade of invariant checks:

1. **Dimensionless Confluence & Canal Loop Pruner (`prune_dimensionless_confluence_loops`):**
   Every vertex pair $(P_i, P_j)$ spanning arc length $L_{\text{arc}} \in [500\text{ m},\ 65,000\text{ m}]$ with mouth chord $d_{\text{mouth}} = \|P_j - P_i\|_2 \le W_{\text{max}}$ (`900.0 m` in Stage 3 rebuild, `950.0 m` default) is evaluated using **exact vertex stride (`step_val = 1`)** + local `±10` vertex Minimum-Pinch Mouth Refinement using two dimensionless ratios:

$$
\xi = \frac{\|P_j - P_i\|_2}{L_{\text{arc}}} \le \xi_{\text{thresh}} \quad (0.18) \qquad \eta = \frac{\left|s_{\text{guide}}(P_j) - s_{\text{guide}}(P_i)\right|}{L_{\text{arc}}} \le \eta_{\text{thresh}} \quad (0.18)
$$

   - **Selection Order:** Sorted ascending by $\xi$ (tightest pinch first, tie-breaking by longest loop) so narrow canal mouths are severed cleanly rather than shadowed by wider upstream chords.
   - **Mandatory Safeguards (Candidate is REJECTED / Loop PRESERVED if any holds):**
     - *Main-stem protection:* Shortcut chord intersects `guide_line`.
     - *Mutual bank clearance:* Shortcut chord crosses or comes within `< 80.0 m` of `opposite_bank`.
     - *Outward excursion guard:* Mean loop distance to guide must not lie significantly inward unless tightly pinched (`not (xi <= 0.12 and chord_dist <= 650.0)` requires `mean_loop_dist > chord_dist_to_guide - 100.0`).
     - *Topographic barrier guard:* Shortcut intersects `mountain_barrier` for `> 20.0 m`.
     - *Active meander/braid water protection:* When Step 1 water polygons are supplied, longitudinal channels (`eta >= 0.15` or `xi >= 0.18`) carrying `w_area >= 500,000 m²` or `(rho_loop >= 0.15 and w_area >= 200,000 m²)`, or massive meanders (`w_area >= 3,000,000 m²` and `eta >= 0.08`), are protected.
2. **Iterative Hairpin & Dead-End Chute Pruner (`prune_hairpin_loops`):** Catches nested or wide-mouth farmland/pond cul-de-sacs (Stage 3 Pass 2: `max_neck_width = 860.0 m`, `min_loop_length = 350.0 m`, `max_loop_length = 25,000.0 m`, `max_passes = 4`).
3. **Streamline Momentum & Spike Cleaners:**
   - `enforce_streamline_momentum_bankline`: Detects U-turn fold-backs (`step_val = 2`, `max_throat_width_m = 800.0 m`, `min_loop_length_m = 60.0 m`, `max_loop_length_m = 15,000.0 m`).
   - `prune_dry_tentacle_spikes`: Snips acute vertex needles (`angle < 35.0°`, always if `< 15.0°`, else outside `water_buffer_m = 25.0 m`).
   - `snap_bankline_to_outer_wet_boundary`: Densifies to `10.0 m` and projects transverse normal rays up to `800.0 m` to snap floating dry vertices (> `tolerance_m = 20.0 m`) onto the outermost wet boundary while maintaining opposite-bank clearance.
4. **Macro-Paleochannel Loop Pruner (`prune_macro_paleochannel_loops`):** Evaluates macro departures (`max_departure_m = 4,000.0 m`) by enclosed water density:

$$
\rho_{\text{water}} = \frac{\text{Step 1 Water Area inside Loop}}{\text{Total Enclosed Loop Area}} < 0.15 \quad (\text{Pruned with curvilinear corridor resection, } \ge 150.0\text{ m clearance})
$$

   Verified protection behavior on Ganga: active braidplains (Patna/Raghopur $\rho = 32.8\%$, Kahalgaon/Sahibganj $\rho \ge 34.6\%$) are preserved ($\rho \ge 0.15$), whereas dry paleochannels (e.g., Munger–Khagaria $\rho = 7.8\% < 0.15$) are pruned.
5. **Geomorphic Two-Step Smoothing (`smooth_bankline_two_step`) & Non-Crossing Invariant (`enforce_non_crossing_banks`):**
   - *Bedrock Gorges:* Conservative Douglas-Peucker (`min(cell_size * 0.4, 4.0) m`), NO Chaikin smoothing, NO loop pruning.
   - *Alluvial Plains:* Douglas-Peucker (`cell_size * 0.8 = 8.0 m`) followed by 1-iteration Chaikin smoothing (`0.75 * p0 + 0.25 * p1`, `0.25 * p0 + 0.75 * p1`), reverting locally to simplified/untagged geometry if intersections occur.
   - *Topologic Non-Crossing:* `enforce_non_crossing_banks(..., min_clearance_m = 10.0, buffer_window_m = 250.0)` guarantees $LB \cap RB = \emptyset$ and minimum cross-channel separation $\ge 10.0\text{ m}$ by repairing only local conflict windows (`untangle_bankline_self_intersections` run beforehand on both banks).

---

## 5. Stage 4 — Multi-Reach Seamless Splicing, Farakka End-Cap Trim & Verified QA Metrics

Source files: [scripts/join_full_corridor_banklines.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/join_full_corridor_banklines.py), [scripts/validate_global_banklines_qa.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/validate_global_banklines_qa.py).

To eliminate the historical breaks between `Upstream_v1_8` (stops near Bijnor ~118 km), the Bijnor gap, `Stage3` (~194–1540 km), and the Munger–Farakka downstream reach (~1540–1770.8 km), `join_full_corridor_banklines.py` splices all segments along the unified chain **`Upstream_v1_8 -> Oct15_fill(Bijnor) -> Stage3 -> Oct15_fill(Munger-Farakka)`**:

1. **Clean Gap Fill Extraction:** Extracts the Bijnor and Munger–Farakka sections from cleaned legacy `Annual_*_Banks_Backup_Original` (`Year = 2022`), runs `prune_dimensionless_confluence_loops(xi=0.18, eta=0.18, max_mouth_width_m=900.0)` and `prune_hairpin_loops(max_neck_width=860.0)` on each Oct15 fill segment so raw legacy tentacles cannot sneak into gap fills.
2. **Terminal Cross-Channel End-Cap Trimming (`trim_terminal_cross_channel_cap`):** Detects where the Right bank at Farakka overshoots the terminal guide endpoint and turns $\ge 90^\circ$ back westward across the barrage/channel (`backtrack_lon > 0.015°`). Cuts cleanly at `(88.088489°E, 24.626310°N)`, removing **7.16 km** of barrage cross-channel wrap-around while preserving the entire south abutment alignment.
3. **Exact Tangent-Aligned Intersection Splicing (`pick_best_splice`, `splice_two`):** At each transition (`J1`, `J2`, `J3`), finds exact geometric intersection points between overlapping source polylines, filters by unit tangent alignment (`cos_ang >= min_cos`: `0.90` at `L_J3` to bypass an earlier non-tangent crossing, `0.45` at `R_J3` to preserve the Munger bend, `>= 0.50` elsewhere), inserts the exact shared intersection vertex `(p.x, p.y)`, and enforces `enforce_non_crossing_banks(..., min_clearance_m = 10.0)`.
4. **Standardized Ground Chainage & Coverage:** Stations are projected onto `Ganga_Centerline_Simplified` scaled to the project's **1,770.80 km** ground corridor denominator (`TOTAL_GROUND_KM = 1770.80`), with lengths integrated in local UTM Zones 44N (`lon < 84.0°E`) and 45N (`lon >= 84.0°E`).

### 5.1 Exact Verified Splice Junctions (`outputs/tables/full_corridor_splice_junctions.csv`)

| Bank | Junction | Transition | Lon (°E) | Lat (°N) | Ground Stn (km) | Upstream Trim (m) | Downstream Offset (m) | Tangent Cosine | Post-Splice Gap (m) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| Left | `L_J1` | `Upstream_v1_8 -> Oct15_fill(Bijnor)` | 78.168823 | 29.690510 | 117.545 | 896.34 | 22,886.59 | 0.9971 | **0.000000** |
| Left | `L_J2` | `Oct15_fill(Bijnor) -> Stage3` | 78.078407 | 29.149236 | 194.163 | 43,407.28 | 625.30 | 0.9791 | **0.000000** |
| Left | `L_J3` | `Stage3 -> Oct15_fill(Munger-Farakka)` | 86.576519 | 25.356142 | 1,537.580 | 2,842.67 | 137,221.47 | 0.9583 | **0.000000** |
| Right | `R_J1` | `Upstream_v1_8 -> Oct15_fill(Bijnor)` | 78.159808 | 29.689152 | 117.904 | 601.86 | 19,296.77 | 0.9999 | **0.000000** |
| Right | `R_J2` | `Oct15_fill(Bijnor) -> Stage3` | 78.054336 | 29.136050 | 197.248 | 31,443.21 | 3,496.72 | 0.9784 | **0.000000** |
| Right | `R_J3` | `Stage3 -> Oct15_fill(Munger-Farakka)` | 86.577392 | 25.329409 | 1,540.345 | 356.28 | 53,333.82 | 0.5026 | **0.000000** |

### 5.2 Full-Corridor Continuous Layer Summary (`outputs/tables/full_corridor_joined_summary.csv`)

Exported as `Ganga_2022_Banklines_FullCorridor_Joined_L` / `_R` in both `Ganga_Current_Banklines.gdb` and `Ganga.gdb`:

| Bank | Station From (km) | Station To (km) | Ground Span (km) | UTM Length (km) | Splice Junctions | Max Transition Gap (m) | `Is_Simple` | `N_Tentacles` | Cross-Bank Intersections |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Left | 1.006 | 1,770.355 | 1,769.349 | 2,087.87 | 3 | `4.66e-10` (~0.000 m) | `1` (True) | **0** | **0** |
| Right | 1.000 | 1,770.694 | 1,769.694 | 2,004.45 | 3 | `0.0` (0.000 m) | `1` (True) | **0** | **0** |

### 5.3 Provenance Coverage Breakdown (`outputs/tables/current_best_v0_coverage_by_source.csv`)

Exported as `Ganga_2022_Banklines_CurrentBest_L_v0` / `_R_v0` in `Ganga_Current_Banklines.gdb` (zero-gap contiguous provenance segments plus honest `NONE` end tips outside corridor extraction ends):

| Bank | Source | Priority | Segments | Ground Span (km) | % of 1,770.80 km | UTM Length (km) | Review / Extent Note |
|---|---|---:|---:|---:|---:|---:|---|
| Left | `Upstream_v1_8` | 1 | 1 | 116.54 | 6.58% | 136.16 | `unreviewed`; Devprayag to Bijnor (`1.01 - 117.55 km`) |
| Left | `Stage4_v1_8` | 2 | 0 | 0.00 | 0.00% | 0.00 | Does NOT exist as a feature class on disk |
| Left | `Stage3` | 3 | 5 | 1,343.42 | 75.86% | 1,543.95 | `17.41 km` user-checked (`Win 4`, `Case 2`) / `1,326.01 km` unreviewed |
| Left | `Oct15_fill` | 4 | 2 | 309.39 | 17.47% | 407.79 | `legacy fill`, `Is_Synthetic=1`; Bijnor & Munger–Farakka gaps |
| Left | `NONE` | 5 | 2 | 1.45 | 0.08% | 0.00 | Null-geometry terminal tips (`0.00-1.01 km` & `1770.36-1770.80 km`) |
| Right | `Upstream_v1_8` | 1 | 1 | 116.90 | 6.60% | 135.17 | `unreviewed`; Devprayag to Bijnor (`1.00 - 117.90 km`) |
| Right | `Stage4_v1_8` | 2 | 0 | 0.00 | 0.00% | 0.00 | Does NOT exist as a feature class on disk |
| Right | `Stage3` | 3 | 7 | 1,343.10 | 75.85% | 1,498.08 | `32.21 km` user-checked (`Case 1`, `Case 3`, `Case 4`) / `1,310.89 km` unreviewed |
| Right | `Oct15_fill` | 4 | 2 | 309.69 | 17.49% | 371.25 | `legacy fill`, `Is_Synthetic=1`; Bijnor & Munger–Farakka gaps (Farakka 7.16 km cap trimmed) |
| Right | `NONE` | 5 | 2 | 1.11 | 0.06% | 0.00 | Null-geometry terminal tips (`0.00-1.00 km` & `1770.69-1770.80 km`) |

### 5.4 Before vs. After Independent QA Gate (`outputs/tables/global_bankline_remediation_qa_metrics.csv`)

Audited by `scripts/validate_global_banklines_qa.py` (`step = 1` vertex tentacle scan: $L_{\text{UTM}} \in [500, 40000]\text{ m}$, $d_{\text{neck,UTM}} \le 750\text{ m}$, $\xi \le 0.16$, not crossing centerline):

| Layer | Stage | UTM Length (km) | Tentacles (`xi <= 0.16`) | Max Offset from CL (km) | Max Segment (m) | Segments > 1000 m | `Is_Simple` |
|---|---|---:|---:|---:|---:|---:|---|
| `Upstream_v1_8_Left` | BEFORE | 129.10 | 0 | **7.636** | **6,352.8** | 5 | True |
| `Upstream_v1_8_Left` | AFTER | 136.94 | **0** | **1.698** | **162.2** | **0** | True |
| `Upstream_v1_8_Right` | BEFORE | 196.75 | 0 | **23.386** | **4,146.3** | 6 | True |
| `Upstream_v1_8_Right` | AFTER | 135.69 | **0** | **1.536** | **168.6** | **0** | True |
| `Stage3_Left` | BEFORE | 1,581.81 | **3** | 5.843 | 2,021.7 | 11 | True |
| `Stage3_Left` | AFTER | 1,547.02 | **0** | 5.867 | 1,529.3 | 5 | True |
| `Stage3_Right` | BEFORE | 1,546.35 | **6** | 5.850 | 1,910.8 | 7 | True |
| `Stage3_Right` | AFTER | 1,501.40 | **0** | 5.865 | 1,936.5 | 4 | True |
| `CurrentBest_L_v0` | BEFORE | 2,152.65 | **11** | 7.636 | 6,352.8 | 33 | True |
| `CurrentBest_L_v0` | AFTER | 2,087.87 | **0** | 5.981 | 2,389.2 | 22 | True |
| `CurrentBest_R_v0` | BEFORE | 2,158.71 | **14** | 23.386 | 5,155.3 | 38 | True |
| `CurrentBest_R_v0` | AFTER | 2,004.45 | **0** | 5.865 | 5,155.3 | 29 | True |
| `FullCorridor_Joined_L` | AFTER | 2,087.87 | **0** | 5.981 | 2,389.2 | 22 | True |
| `FullCorridor_Joined_R` | AFTER | 2,004.45 | **0** | 5.865 | 5,155.3 | 29 | True |

*Cross-bank intersections across every `AFTER` and `FullCorridor_Joined` pair = **0**.*

### 5.5 Visual Remediation Proof Gallery

- Whole-corridor provenance map: [current_best_v0_overview_by_source.png](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/figures/current_best_v0_overview_by_source.png)
- Mirzapur–Sirsa Stage 3 tentacle fix (`82°3'29"E, 25°15'18"N`): [remediation_proof_1_screenshot1_sirsa_82E_25N.png](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/figures/remediation_proof_1_screenshot1_sirsa_82E_25N.png)
- Upstream off-corridor Dehradun & tile-edge fix (`78°17'39"E, 30°5'10"N`): [remediation_proof_2_screenshot2_upstream_78E_30N.png](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/figures/remediation_proof_2_screenshot2_upstream_78E_30N.png)
- High-resolution Shivpuri Gorge, Rishikesh, Haridwar & Sonpur 4-panel spot check: [remediation_proof_3_gorge_haridwar_sonpur.png](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/figures/remediation_proof_3_gorge_haridwar_sonpur.png)
- Seamless 0.000 m splice junctions (`J1..J3`) & Farakka end-cap trim: [remediation_proof_4_joined_transitions.png](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/figures/remediation_proof_4_joined_transitions.png)

---

## 6. Stage 5 — Blueprint for Global River Generalization

To deploy this exact pipeline cleanly on any new river globally (e.g., Brahmaputra, Amazon, Mississippi, Yangtze, Danube, Mekong) with **zero tentacles** and **zero mountain drift**:

1. **Prepare Centerline & AOI Tiles in `RiverInputExport_v3.js`:**
   - Replace `reaches` bounding boxes and set `seasonStart` / `seasonEnd` to the target river's dry/post-monsoon low-flow cloud-free window; keep `railMNDWI = [-0.25, 0.25]`, `railNDVI = [0.10, 0.45]`, and Copernicus GLO-30 DEM (`COPERNICUS/DEM/GLO30`) + MERIT HAND (`MERIT/Hydro/v1_0_1`) export enabled (`crsFor(aoi)` handles northern/southern UTM zones automatically).
2. **Project Locally & Classify Regime Automatically:**
   - Always measure channel morphometrics (`axis_len`, `char_wid`, `aspect`, `straightness`), relief $\Delta Z$, and tentacle necks in **local UTM zones** (or equal-length metric CRS), never Web Mercator EPSG:3857 degrees/meters, to remain latitude-invariant.
   - Run `TopographicConstraint.detect_longitudinal_regimes(..., reach_len_m=50000.0)` using local Copernicus DEM to partition the river into `Confined_Bedrock_Gorge` (`mean_relief >= 50 m`), `Semi_Confined_Valley` (`>= 25 m`), and `Unconfined_Alluvial_Plain` (`< 25 m`) reaches without manual lon/lat hardcoding.
3. **Configure Reach Morphometry (`REACH_TABLE` Equivalent):**
   - For each reach regime along station $s$: set `corridor_half_width_m` ($\approx 1.5\text{--}2\times$ maximum floodplain belt width), `closing_longitudinal_m` / `closing_lateral_m` (`35–50 m` lateral, `60–250 m` longitudinal scaled to sandbar width), and `max_island_area_m2` (`0.5–1.5 km²` to swallow low-flow bars while preserving large vegetated islands).
4. **Apply Universal Invariants (Zero Site-Specific Hardcoding):**
   - *Domain Separation:* Exclude artificial canals (`aspect >= 15`, `straightness >= 0.70`, `char_wid <= 90 m`) and isolated off-channel ponds (`min_dist_river >= 1200 m`, `aspect < 3.5`, `area <= 15 ha`) BEFORE belt closing (`In_Bankline_Domain = 0`).
   - *Canyon Lock:* Enforce $\Delta Z \le 12\text{ m}$, `slope <= 28°`, `NDVI <= 0.12` (when `MNDWI < 0.15`), and disable hairpin/confluence loop cutting inside confined gorges.
   - *Alluvial Streamline Pruning:* Run `prune_dimensionless_confluence_loops(xi_threshold=0.18, eta_threshold=0.18, step_val=1)` + `prune_hairpin_loops` + `prune_macro_paleochannel_loops(min_water_density=0.15)`, followed by `smooth_bankline_two_step` and `enforce_non_crossing_banks(min_clearance_m=10.0)`.
5. **Spline/Tile Transition & Automated QA Gate:**
   - Splice reach boundaries or tile chunks only at tangent-aligned intersections (`pick_best_splice`), trim any barrage/AOI cross-channel end-caps (`trim_terminal_cross_channel_cap`), and require `validate_global_banklines_qa.py` to report `N_Tentacles = 0`, `Is_Simple = True`, `Max_Transition_Gap_m = 0.000`, and `Cross_Bank_Intersections = 0` before running multi-year migration stats (`RiverAnalysisTool.py`).
