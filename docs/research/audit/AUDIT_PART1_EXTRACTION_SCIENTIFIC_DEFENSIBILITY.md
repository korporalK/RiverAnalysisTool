# Scientific Defensibility Audit — Part 1 (Tool 1.1: Automated River Bankline, Polygon & Centerline Extraction)

**Audit Scope:** End-to-end algorithmic, radiometric, geomorphic, and computational-geometry audit of Tool 1.1 across the public pure-Python package (`src/river_analysis/`) and the production/No-GEE pipeline scripts (`scripts/`, `scripts/nogee_pipeline/`).  
**Target Artifact:** `docs/audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md`  
**Audit Standard:** Peer-review defensibility for fluvial geomorphology / remote sensing journals (e.g., *Remote Sensing of Environment*, *Earth Surface Processes and Landforms*, *Water Resources Research*, *Journal of Hydrology*). Every citation in this report is verified directly against CrossRef/OpenAlex metadata; every code claim is anchored to exact `file:line` references observed in the repository.

---

## Executive Summary & Verdict Matrix

Tool 1.1 implements a **Polygon-First Whole-Corridor 9-Step Extraction Engine** paired with a **No-GEE STAC + Copernicus + USGS Landsat** ingestion stack. Its overarching design choice—constructing a topologically unified corridor channel-belt polygon first, extracting its medial axis, splitting the Jordan exterior boundary into non-crossing Left/Right banklines, and pruning off-channel intrusions via scale-invariant dimensionless ratios—solves real failure modes that break raster-thinning tools (`RivWidth`, `RivWidthCloud`, `RivGraph`) across multi-hundred-kilometer braided/monsoonal rivers with dams, cloud gaps, and tributary backwaters.

However, this audit uncovers **five high-severity scientific and software-parity defects** that peer reviewers or external benchmarks will immediately exploit if left unaddressed:

1. **Critical Radiometric Bug (`src/river_analysis/_stac_ingest.py` vs. `scripts/nogee_pipeline/stage01_ingest_and_snap.py`):** The public package entrypoint `run_nogee_stac_tile` blindly applies a `-1000` DN (`-0.1` reflectance) BOA offset to all Sentinel-2 scenes acquired from 2022-01 onward (`_stac_ingest.py:326-346`), **without** checking `earthsearch:boa_offset_applied`. On Element84 Earth Search v1 COGs where Element84 already harmonized the BOA offset (`earthsearch:boa_offset_applied == True`), this **double-subtracts 0.1 reflectance**, clipping dark water and vegetated pixels to `0.0001`—precisely the bug that `stage01_ingest_and_snap.py:296-349` explicitly warns against and fixes.
2. **Hardcoded Caps Breaking Mega-Braidplain Configs (`_polygon_engine.py`, `RiverBodyExtractor.py`):**
   - `close_channel_belt_envelope` hardcodes `guide_line.distance(g) <= 10_500.0` (`_polygon_engine.py:1442, 1497`; `RiverBodyExtractor.py:2438, 2493`) and `max_island_area_m2=2_000_000.0` (`_polygon_engine.py:1453`; `RiverBodyExtractor.py:2449`), silently truncating multi-thread channels beyond 10.5 km from the guide polyline and erasing preserved islands > 2 km² even when `rivers/brahmaputra_jamuna/config.yaml:43-50` specifies `corridor_half_width_m: 22000.0` and `max_island_area_m2: 50000000.0`.
   - `extraction.py:869` and `extract_corridor_full_9step.py:1275` then execute `Polygon(clean_poly.exterior)`, stripping **all** remaining interior islands from `Annual_River_Polygons` (contradicting Step 3's `tier3_eradicate_holes` island-preservation logic).
   - `snap_bankline_to_outer_wet_boundary` silently clamps `effective_max_dist = min(float(max_search_dist_m), 40.0)` (`_polygon_engine.py:3007`; `RiverBodyExtractor.py:4003`), overriding the `2500.0 m` / `120.0 m` search radius passed by callers (`extraction.py:926-928`; `extract_corridor_full_9step.py:1518-1525`).
3. **Web Mercator (`EPSG:3857`) Scale Distortion Across Steps 1–9:** Steps 1–9 transform UTM tile polygons into `EPSG:3857` immediately after Step 1 (`extraction.py:575`) and evaluate every length, buffer, area, and density threshold in Web Mercator meters, introducing latitude-dependent $\sec(\phi)$ linear inflation and $\sec^2(\phi)$ area inflation (+11.3%–15.5% length and +23.8%–33.3% area at $26^\circ\text{–}30^\circ\text{N}$, and +41.4% / +100% at $45^\circ\text{N}$) [Battersby et al., 2014]. Furthermore, `Annual_River_Polygons.Area_km2` (`extraction.py:1121`) and `Annual_Centerlines.Length_km` (`extraction.py:1134`) report un-projected `EPSG:3857` metrics rather than true UTM/geodesic metrics.
4. **Dead/Dummy API Parameters & Discarded Bands:** In `extraction.py:967-980, 1152`, `trim_km` and `water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)"` are stored in output metadata only and **never passed into execution**. Similarly, `stage02_mask_and_composite.py:312-377` computes `NDWI`, `AWEIsh`, and `AWEInsh` that Stage 3 never uses, and `stage03` / `_stac_ingest.py` write 10-band GeoTIFFs of which Steps 1–9 read only Band 4 (`water`, plus Band 10 `n_obs` in `stage04_qa_gate.py`).
5. **Code Divergence Between `src/river_analysis/` and `scripts/`:** `extract_banklines` (`src/river_analysis/`) omits `stage01` BOA-offset inspection, `stage02` `green >= 0.02` shadow floor, `stage03` water-seeded local Otsu (`_stac_ingest.py` uses a 6 km blind buffer instead), `extract_corridor_full_9step.py`'s head/tail J-hook filter, `_tighten_mid_corridor_dry_bulges`, and `count_utm_tentacles` QA excision.

> [!NOTE]
> **Version 1 (Beta) Resolution Update (`c51e51b`):** The five defects identified in this baseline (`70b18a1`) audit have been **resolved and verified Before vs. After in unified Version 1 (Beta)** (`ADR-015`, `ADR-016`): `_stac_ingest.py` shares `harmonize_s2_reflectance` + `GRA_Bilinear` optical resampling + `stage03` water-seeded Otsu + `hls_harmonize=True` + corridor `min_corridor_missing_pct=0.5%` + wired `water_index_method`; Steps 1–9 execute in `CorridorMetricCRS` (`metric_crs_mode="dynamic_utm"`, `0.0%` area/length bias vs UTM); Step 4b upgrades to flow-conditioned **HAND** (`relief_mode="hand"`) with width-adaptive flank confinement; Step 1 scales `kernel_radius` (`r=1` at 30 m); Step 3 preserves large islands inside `Annual_River_Polygons`; Step 5 removes hardcoded `10,500 m` / `2 km²` overrides; Step 6 adapts `voronoi_step_m` to channel width; Step 7 wires `trim_km`; Step 8c guards gooseneck bends in `enforce_streamline_momentum_bankline`; and Step 9 removes the `40 m` snap cap (`snap_search_dist_m=None`), snapping strictly to `best_poly.exterior` (`120 m -> 0.0 m`). See [`v1_before_after_part1_extraction.csv`](../../benchmarks/v1_before_after_part1_extraction.csv) and [`v1_before_after_part1_extraction.png`](../../figures/audit/v1_before_after_part1_extraction.png).

### Summary Verdict Table (Version 1 Beta Status)

| Pipeline Stage | Core Mechanism | Primary Strength | Baseline Issue Audited (`70b18a1`) | Version 1 (Beta) Status |
| :--- | :--- | :--- | :--- | :--- |
| **0a. Tiling & Grid Snap** | Guide-polyline UTM tiles + nested `10 m / 30 m` grid | Seamless overlap + exact 3×3 10m/30m nesting | `_stac_ingest` double-subtracts BOA `-0.1`; `GRA_NearestNeighbour` vs `GRA_Bilinear` divergence | **Verified Fixed in Version 1 (Beta)** |
| **0b. Masking & Infill** | 9-class SCL + `green>=0.02` + HLS Landsat infill (`>=0.5%` corridor) | Preserves Landsat QA Bit 7 (Water); avoids cloud voids | Unharmonized bandpass; 2% tile gate; dummy `water_index_method` | **Verified Fixed in Version 1 (Beta)** *(optical cloud limit documented)* |
| **0c. Otsu & Hysteresis** | Corridor-seeded 256-bin Otsu + rails + 8-conn hysteresis + `Ensemble Consensus` | Solves class-imbalance Otsu failure in >95%-land scenes | `_stac_ingest` bypassed `stage03` seed; `AWEIsh`/`NDWI` unused | **Verified Fixed in Version 1 (Beta)** |
| **1. Opening & Dissolve** | Neg-control mask + sensor-scaled `r` opening + `STRtree` dissolve (`dynamic_utm`) | Clean cross-tile topological merge; explicit Majuli exclusion | `r=2` unscaled at 30 m; premature `EPSG:3857` reprojection | **Verified Fixed in Version 1 (Beta)** |
| **2. Regime Corridor Clip** | Adaptive corridor + `span >= 300 m` or `area >= 0.25 km²` | Adapts corridor width per geomorphic regime | `EPSG:3857` bias & lateral filter drift | **Verified Fixed in Version 1 (Beta)** |
| **3. Island/Sandbar Fill** | Per-hole `tier3_eradicate_holes` (`<= max_island_area_m2`) | Separates ephemeral mid-channel bars from large dry islands | Whole-corridor `p.centroid` & erased in Step 5 `Polygon(exterior)` | **Verified Fixed in Version 1 (Beta)** |
| **4b. DEM Valley Barrier** | Flow-conditioned **HAND** (`relief_mode="hand"`) $\Delta Z \ge 30\text{ m}$ minus $30\text{ m}$ water carve | Prevents ridge/spur shortcuts; water-carve saves gorges | Raw Euclidean `cKDTree`; `350 m` fixed flank check | **Verified Fixed in Version 1 (Beta)** *(GLO-30 DSM canopy scope documented)* |
| **4. Slice, Braid & Weld** | Arc-bounded mouth slice (`280m, 30°`) + barrier-checked braid + `1.5km` dam weld | Braid-aware reconvergence guard; deterministic barrage continuity | Unchecked `mountain_barrier` in Stage 2 bridges; hardcoded Ganga `300 km` | **Verified Fixed in Version 1 (Beta)** |
| **5. Envelope Closing** | Cap-free adaptive closing + island-preserving `Annual_River_Polygons` | Eliminates cross-meander ray ballooning | Hardcoded `10,500 m` and `2 km²` caps; `Polygon(exterior)` erased islands | **Verified Fixed in Version 1 (Beta)** |
| **6. Voronoi Medial Axis** | Width-adaptive Voronoi (`voronoi_step_m`) + Jordan exterior split | Guarantees `is_simple=True` & zero cross-bank entanglement | Fixed `100 m` sampling coarse on `<150 m` channels | **Verified Fixed in Version 1 (Beta)** *(envelope vs thalweg semantics documented)* |
| **7. End-Cap & J-Hook Trim** | Wired `trim_km` span clip + terminal end-cap & J-hook filter | Removes downstream confluence wrap-around caps | `trim_km` API argument ignored; `src/` vs `scripts/` divergence | **Verified Fixed in Version 1 (Beta)** |
| **8. 5-Stage Loop Pruning** | Confluence ($\xi,\eta \le 0.18$), macro ($\rho < 0.15$), hairpin, gooseneck-safe momentum, dry bulge | Scale-invariant dimensionless severance of canals/paleochannels | `enforce_streamline_momentum` lacked `step1_water` guard; parity gap | **Verified Fixed in Version 1 (Beta)** |
| **9. Smooth, Snap & QA** | DP + 1×Chaikin + uncapped exterior wet snap + UTM tentacle QA | Removes 10m staircasing; guarantees `LB ∩ RB = ∅` | Hardcoded `40 m` snap cap; `.boundary` interior-hole snap; `EPSG:3857` areas | **Verified Fixed in Version 1 (Beta)** |

---

## Connected-Pipeline Architecture & Cross-Stage Error Propagation

Before auditing individual steps, the pipeline must be evaluated as a coupled dynamical chain:

1. **Upstream Raster Errors Propagate Irreversibly Downstream:** An omission in Step 0b/0c (e.g., `green >= 0.02` masking clear deep gorge water, or `_stac_ingest.py` double-subtracting BOA `-0.1` and clipping turbid water to `0.0001`, or `r=2` opening erasing a 35 m side-channel in Step 1) cannot be recovered in Steps 2–9. Worse, if `r=2` disconnects a mainstem reach across a narrow bedrock constriction or barrage tailrace, Step 4 bridges it synthetically along `guide_3857` (`bridge_width_m * 0.25`), replacing observed bank geometry with a fixed-width synthetic buffer.
2. **Inflation-Then-Pruning Asymmetry:** Steps 3–5 deliberately *over-solidify* the river into a single hole-free hull (`Step3` fills bars $\le 1\text{–}2\text{ km}^2$, `Step4` injects Euclidean lateral connectors across dry islands, `Step5` closes concave pockets up to $250\text{–}600\text{ m}$ and strips all remaining holes via `Polygon(clean_poly.exterior)`). Steps 6–9 then rely on `snap_bankline_to_outer_wet_boundary` and Step 8 resection to pull the outer banklines *back* to the observed Step 2 wet edge. Because `snap_bankline_to_outer_wet_boundary` has a hardcoded **40 m** cap (`_polygon_engine.py:3007`), **any outward inflation > 40 m created by Step 4/5 or any straight chord created by Step 8 remains permanently un-snapped**, leaving dry floodplain inside `Annual_River_Polygons` and displacing the final banklines landward!
3. **Two Divergent Implementations:** Production scripts (`scripts/run_nogee_corridor.py` $\rightarrow$ `scripts/nogee_pipeline/stage01..03` $\rightarrow$ `scripts/extract_corridor_full_9step.py` $\rightarrow$ `scripts/RiverBodyExtractor.py`) and the installable library (`src/river_analysis/extraction.py` $\rightarrow$ `_stac_ingest.py` + `_polygon_engine.py`) share conceptual names but **diverge materially in radiometry, Otsu seeding, J-hook clipping, dry-bulge tightening, and UTM tentacle QA**. Benchmarking conclusions obtained from `scripts/` cannot be assumed to hold for `river_analysis.extract_banklines()`.

---

## Step-by-Step Scientific Defensibility Audit

---

### Stage 0a: Guide-Polyline Tiling & `10 m / 30 m` Nested UTM Grid Snap

#### Code Implementation
- **Tiling (`src/river_analysis/_tiling.py:46-151`):** `generate_corridor_tiles` slices the WGS84 guide polyline using cumulative segment-midpoint UTM lengths (`DynamicUTMTransformer`, `_tiling.py:97-105`) into overlapping tiles (default `tile_length_km=120.0`, `overlap_km=10.0` in `_tiling.py:83-84`; overridden to `50.0` / `6.0` in `extraction.py:982-983` and `run_nogee_corridor.py:258-259`). Each tile's buffer envelope (`half_width_m = max(r.corridor_half_width_m) + 2000.0`) defines a WGS84 `bbox` and assigns the UTM zone EPSG of the bbox center (`_tiling.py:134-149`).
- **Nested UTM Grid Snap (`scripts/nogee_pipeline/stage01_ingest_and_snap.py:73-120`; `src/river_analysis/_stac_ingest.py:81-110`):** `compute_snapped_utm_grid` projects the four WGS84 bbox corners to `EPSG:{epsg}`, floors `(min_x, min_y)` and ceils `(max_x, max_y)` to integer multiples of `res_m` (`10.0` and `30.0`), producing north-up GeoTransforms `(xmin, res_m, 0, ymax, 0, -res_m)`. Because `30` is an exact multiple of `10`, every `30 m` pixel boundary aligns exactly to `3×3` `10 m` pixels.
- **Resampling & BOA Radiometric Offset:**
  - `stage01_ingest_and_snap.py:418-468` warps **both** `scl` and optical bands (`blue, green, red, nir, swir16`) using `gdal.GRA_NearestNeighbour` (`stage01:423, 439, 457`). `_extract_scale_offset` (`stage01:296-326`) checks `earthsearch:boa_offset_applied`: if `True`, `offset = 0.0`; else if `s2:processing_baseline >= 4.0`, `offset = -0.1`; then `harmonize_s2_reflectance` (`stage01:329-349`) computes `clip(DN * scale + offset, 0.0001, 1.0)` with `DN == 0 -> NaN`.
  - **Divergence in `src/river_analysis/_stac_ingest.py:320-347`:** Uses `gdal.GRA_NearestNeighbour` for `scl` (`320`) and `gdal.GRA_Bilinear` for optical bands (`336`), and sets `boa_off = -1000.0` purely from acquisition date `(yr_acq, mo_acq) >= (2022, 1)` (`326-333`), **ignoring `earthsearch:boa_offset_applied`**.

#### Literature & Competing Alternatives
- **Sentinel-2 10 m vs. 20 m SWIR Fusion:** Sentinel-2 `green` (B3) is native `10 m`, whereas `swir16` (B11) is native `20 m`. [Du et al., 2016] demonstrated that computing `10 m` MNDWI from Sentinel-2 by pan-sharpening the `20 m` SWIR band (e.g., via À Trous Wavelet Transform or High-Pass Filter using the `10 m` bands) significantly outperforms simple `20 m` upscaling or unsharpened resampling along narrow water boundaries.
- **Cloud-Native GEE Alternatives:** [Pekel et al., 2016; Donchyts et al., 2016; Yang et al., 2020; Boothroyd et al., 2021] perform dynamic server-side reprojection on GEE pyramids, whereas STAC COG `/vsicurl/` streaming onto explicit snapped UTM grids matches ESA/NASA Analysis-Ready Data (ARD) tiling [Claverie et al., 2018] without GEE vendor lock-in.

#### Strongest Reviewer Criticisms
1. **Critical Double-Offset Bug in `_stac_ingest.py`:** On Element84 Earth Search v1 (`sentinel-2-l2a`), COGs with `earthsearch:boa_offset_applied: True` already had the PB 04.00 `+1000` DN baseline offset removed. `_stac_ingest.py:330-346` subtracts `1000` *again* for all scenes from Jan 2022 onward, shifting true water reflectance from e.g. `0.06` down to `-0.04` and clipping all dark pixels to `0.0001`—corrupting `MNDWI`, `NDVI`, and `BSI`!
2. **`GRA_NearestNeighbour` on `10 m` Optical & `20 m` SWIR (`stage01:439`):** Nearest-neighbor warping preserves raw DNs (preventing ringing) but introduces up to $\pm 0.5$ pixel ($\pm 5\text{–}10\text{ m}$) geometric shift across UTM zones and replicates `20 m` SWIR pixels into `2×2` blocks, producing `20 m` stair-stepping in MNDWI along banks rather than using `GRA_Bilinear` or area-to-point/pan-sharpening [Du et al., 2016].
3. **UTM Zone Boundary Tile Orientation (`_tiling.py:137`):** Assigning a single UTM zone per `50–120 km` tile at the bbox center is sound ($< 0.1\%$ scale error within $\pm 3^\circ$ of central meridian), but `bbox` corner projection (`compute_snapped_utm_grid`) assumes monotonic axis-aligned bounding boxes; for skewed tiles crossing a UTM zone boundary, reprojecting only the 4 corners can slightly clip curved edges if not buffered.
4. **Cloud-Cover Scene Selection Bias (`_stac_ingest.py:182-185`, `stage01:268`):** Selecting top `max_dates` (5–6) by *scene-level* `eo:cloud_cover` can pick a scene whose 10% cloud cover sits squarely over the narrow river corridor while skipping a 35%-cloudy scene whose river corridor is 100% clear.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Overlapping corridor tiling (`50 km` with `6 km` overlap) and outward `10 m / 30 m` nested UTM snapping (`floor`/`ceil` to `30 m` multiples) via `/vsicurl/` STAC COGs is computationally efficient, avoids GEE lock-in, and guarantees exact `3×3` alignment with `30 m` DEM/Landsat grids.
- **Required Fix:** Unify `_stac_ingest.py` onto `stage01_ingest_and_snap.py`'s `harmonize_s2_reflectance` (`earthsearch:boa_offset_applied` check), use `GRA_Bilinear` (or À Trous pan-sharpening [Du et al., 2016]) for continuous optical bands (`swir16` `20 m -> 10 m`) while keeping `GRA_NearestNeighbour` strictly for categorical `scl` and `qa_pixel`, and rank STAC scenes by *corridor-clipped* cloud cover when possible.

**Verdict:** **Verified Fixed in Version 1 (Beta)** (`_stac_ingest.py` shares `harmonize_s2_reflectance`, `_resample_alg_for_band` routes optical to `GRA_Bilinear` & QA to `GRA_NearestNeighbour`).

---

### Stage 0b: Sentinel-2 9-Class SCL Masking, `green >= 0.02`, & Planetary Computer Landsat Void-Infill

#### Code Implementation
- **Sentinel-2 Masking:**
  - `stage02_mask_and_composite.py:25-26, 51-108` (`apply_s2_quality_mask`): Masks SCL classes `{0: NoData, 1: Saturated/Defective, 2: Dark/Cast Shadow, 3: Cloud Shadow, 7: Unclassified, 8: Cloud Medium, 9: Cloud High, 10: Thin Cirrus, 11: Snow/Ice}`, retaining `{4: Vegetation, 5: Bare, 6: Water}`, **plus** requires finite reflectance on all 5 bands and `green >= 0.02` (`stage02:107`).
  - `_stac_ingest.py:36, 323, 344`: Masks the same 9 SCL classes, checks `dn > 0.0`, **omits `green >= 0.02`**.
  - Temporal compositing: pixel-wise `np.nanmedian` across selected dates (`stage02:425`, `_stac_ingest.py:363`).
- **Planetary Computer Landsat Void-Infill:**
  - Triggered when `missing_pct >= 2.0%` (`run_nogee_corridor.py:92, 105-107`; `_stac_ingest.py:371`).
  - Queries `landsat-c2-l2` (`landsat-8`, `landsat-9`, `eo:cloud_cover < 40%`), takes top 2 lowest-cloud scenes, decodes `qa_pixel` masking bits `0..5` (`Fill, Dilated Cloud, Cirrus, Cloud, Cloud Shadow, Snow`) while retaining Bit 6 (`Clear`) and Bit 7 (`Water`) (`stage02:69-77`, `_stac_ingest.py:121-123`).
  - Warps `30 m -> 10 m` via `gdal.GRA_NearestNeighbour` (`run_nogee_corridor.py:157`, `_stac_ingest.py:413`), scales via official USGS C2 L2 formula `clip(DN * 0.0000275 - 0.2, 0.0001, 1.0)` (`run_nogee_corridor.py:210`, `_stac_ingest.py:418`), and fills **only** pixels where `n_obs == 0`.
- **Unused Spectral Indices & Dummy API Parameter:**
  - `stage02_mask_and_composite.py:312-377` computes `MNDWI`, `NDVI`, `BSI`, `NDWI`, `AWEIsh`, and `AWEInsh` (`Feyisa et al., 2014`). `NDWI`, `AWEIsh`, and `AWEInsh` are **never used** in `stage03`.
  - `extraction.py:980, 1152` exposes `water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)"` in the public API, but only logs it in `metadata` without altering computation.

#### Literature & Competing Alternatives
- **Sen2Cor SCL Limitations:** [Main-Knorn et al., 2017] describe Sen2Cor's rule-based SCL classification; however, the multi-team **Cloud Mask Intercomparison eXercise (CMIX)** [Skakun et al., 2022] demonstrated that Sen2Cor SCL exhibits elevated cloud/shadow omission and land/water confusion compared to Fmask 4.0 [Zhu et al., 2015] or deep-learning cloud detectors (`s2cloudless`, `CDSE`), and routinely misclassifies dark clear water or turbid river margins as Class 2 (`Dark Area/Shadow`) or Class 7 (`Unclassified`).
- **Cross-Sensor Harmonization & Gap-Filling:** [Claverie et al., 2018] (NASA HLS) and [Flood, 2017] showed systematic bandpass and BRDF differences between Sentinel-2 MSI and Landsat-8 OLI (requiring sensor-specific linear bandpass adjustments, especially in NIR/SWIR). Deep-learning water mappers such as `DeepWaterMap` v2 [Isikdogan et al., 2020] infer water continuity directly beneath thin clouds/haze rather than relying on discrete optical composites.

#### Strongest Reviewer Criticisms
1. **Tile-Wide `2.0%` Void Threshold Misses Localized River Gaps:** A `50 km × 20 km` tile (`1000 km²`) can be 98.5% clear (`missing_pct = 1.5% < 2.0%`), yet the missing 1.5% (`15 km²`) can sit directly on the active river channel under a localized cloud—causing zero infill and forcing Step 4 to inject synthetic straight bridges across the gap! Void checking should be evaluated **within the river corridor mask**, not over the full tile.
2. **Un-harmonized Cross-Sensor Mixing + `30 m` Nearest-Neighbor Infill:** Mixing raw Landsat OLI C2 L2 reflectance with Sentinel-2 L2A reflectance without HLS bandpass adjustment [Claverie et al., 2018; Flood, 2017] and snapping `30 m` pixels onto a `10 m` grid with `GRA_NearestNeighbour` creates radiometric step edges and `30 m` staircase blocks wherever voids occur. Moreover, taking the lowest-cloud Landsat scene in a 45-to-75-day window without temporal proximity weighting can splice high-stage flood water onto low-stage baseflow composites.
3. **`green >= 0.02` Risks Masking Clear Oligotrophic/Shadowed Gorge Water:** Clear deep water in mountain gorges or reservoirs commonly has green surface reflectance $\rho_{\text{green}} \in [0.008, 0.025]$; enforcing `green >= 0.02` unconditionally can punch false holes inside clear canyon reaches, whereas `AWEIsh` [Feyisa et al., 2014] (already computed in `stage02`!) was specifically designed to separate shadow from water without an arbitrary green floor.
4. **Misleading `water_index_method` Parameter:** Advertising `"Ensemble Consensus (MNDWI + AWEI + NDWI)"` as the default parameter in `extraction.py:980` when `AWEI` and `NDWI` are completely unused is a reproducibility red flag that reviewers checking the code will immediately challenge.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Using `nanmedian` compositing (robust to residual cloud/glint outliers [Pekel et al., 2016; Yang et al., 2020]), excluding SCL Class 2/3/7/8/9/10/11, preserving Landsat `QA_PIXEL` Bit 7 (`Water`) so water is never masked as cloud/fill, and using Landsat C2 L2 for cloud-void infill are sound operational design choices.
- **Better Alternative:** (a) Trigger Landsat infill using `missing_pct_in_corridor >= 0.5%` rather than whole-tile `>= 2.0%`; (b) apply HLS linear bandpass coefficients [Claverie et al., 2018] to Landsat OLI before index computation and warp optical bands with bilinear resampling; (c) either implement the advertised MNDWI + AWEIsh + NDWI consensus in Stage 3 or remove the dummy `water_index_method` default.

**Verdict:** **Verified Fixed in Version 1 (Beta)** (`hls_harmonize=True`, `min_corridor_missing_pct=0.5%`, and `water_index_method` wired; optical cloud penetration limit documented).

---

### Stage 0c: Corridor-Seeded 256-Bin Otsu, `rail_mndwi` Clamping, & 8-Connected Spatial Hysteresis

#### Code Implementation
- **`stage03_adaptive_otsu_and_terrain.py:131-412` (`compute_seeded_otsu_masks`):**
  1. Rasterizes a guide corridor (`corridor_seed_radius_m = 4,000 m` or `12,000 m` when `max_hw >= 15,000 m`, `run_nogee_corridor.py:280`).
  2. Extracts `water_seed_core = (mndwi > 0.0) & (ndvi < 0.15) & (b11 < 0.18) & valid & corridor_mask` (fallback `mndwi > -0.05` if `< 200 px`, `stage03:274-298`).
  3. Dilates `water_seed_core` via Euclidean distance transform `distance_transform_edt(~water_seed_core) <= seed_radius_m / pixel_res_m` (`250 m` or `600 m`, `run_nogee_corridor.py:279`, `stage03:300-304`) to construct a balanced water + shoreline sample (`seed_mask`).
  4. Runs 256-bin Otsu thresholding (`otsu_threshold_256`, `stage03:131-178`) over `[-1.0, 1.0]` on `mndwi[seed_mask]` (`> 200 px`), then clamps:
     $$t_w = \text{clip}(t_{w,\text{raw}},\; r_{\min},\; r_{\max})$$
     where `rail_mndwi` is `[-0.08, 0.15]` (Ganga) or `[-0.20, 0.25]` (Brahmaputra).
  5. **2-Tier 8-Connected Spatial Hysteresis (`stage03:317-330`):**
     - Strict core: `water_core = (mndwi > t_w) & (ndvi < 0.20) & valid`
     - Loose candidates: `candidates = (mndwi > max(r_min, t_w - 0.05)) & (ndvi < 0.18) & (b11 < 0.20) & valid`
     - Keeps 8-connected components (`np.ones((3,3))`) of `candidates | water_core` that intersect `water_core`.
  6. Writes 10 `Int16` bands (`MNDWI, NDVI, BSI, water, veg, bare, built, dw_bare, dw_label, n_obs`), even though `veg, bare, built, dw_bare, dw_label` and `MNDWI, NDVI, BSI` are **never read** by Steps 1–9 (`extraction.py:500-505`, `extract_corridor_full_9step.py:293-295`).
- **Divergence in `src/river_analysis/_stac_ingest.py:430-460`:** Does **not** build a water-seeded riparian buffer; instead runs 256-bin Otsu on all pixels within `6,000 m` of `guide_utm` (`444`), and uses `ndvi < 0.25` without a `b11 < 0.20` gate or `rail_mndwi[0]` floor on `t_used - 0.05` (`450-456`).

#### Literature & Competing Alternatives
- **Balanced-Sample Otsu:** Standard Otsu [Otsu, 1979] maximizes between-class variance $\sigma_B^2(t) = \omega_0(t)\omega_1(t)[\mu_0(t) - \mu_1(t)]^2$, which is provably biased toward the larger class when foreground/background proportions are highly skewed ($<5\%$ water in a floodplain tile). [Donchyts et al., 2016] (Aqua Monitor) solved this in GEE by edge-buffering Canny water edges to sample ~50% water / 50% land before applying Otsu. `stage03`'s `water_seed_core` + `distance_transform_edt` (`250–600 m`) achieves the exact same balanced bimodal histogram without Canny's sensitivity to cloud edges.
- **Spectral Indices & Deep Learning:** [Xu, 2006] introduced MNDWI `(Green - SWIR1)/(Green + SWIR1)` to suppress built-up/sandbar false positives vs. NDWI [McFeeters, 1996]; [Feyisa et al., 2014] and [Fisher et al., 2016] showed that `AWEIsh` and multi-index rules outperform single-index MNDWI in shadowed mountain terrain and turbid water. Learned CNNs like `DeepWaterMap` [Isikdogan et al., 2017, 2020] and expert decision trees like JRC GSW [Pekel et al., 2016] avoid per-tile heuristic rail clamping altogether.

#### Strongest Reviewer Criticisms
1. **Unjustified Divergence Between `_stac_ingest.py` (`6 km` Blind Buffer) and `stage03` (`250–600 m` Water-Seeded Buffer):** In a narrow `200 m`-wide mountain gorge or `500 m`-wide single-thread channel, a `6,000 m` blind corridor around the centerline (`_stac_ingest.py:444`) is $>90\%$ dry land—re-introducing the exact Otsu class-imbalance collapse that `stage03` was built to avoid!
2. **Turbid Water & Sandbar Trade-off on `MNDWI` Alone:** On hyper-turbid rivers (Brahmaputra/Ganga), suspended sediment raises SWIR1 reflectance, pushing shallow water MNDWI down toward `-0.15`; simultaneously, wet sandbars and dark mountain shadows sit in `[-0.15, 0.0]`. Relying solely on `MNDWI > t_w` + `NDVI < 0.20` without `AWEIsh` [Feyisa et al., 2014] or `AWEInsh` forces users to hand-tune `adaptive_otsu_rails` per river (`[-0.08, 0.15]` vs. `[-0.20, 0.25]`).
3. **80% Wasted Raster I/O:** Computing, quantizing, and writing 10 bands (`MNDWI, NDVI, BSI, veg, bare, built, dw_bare, dw_label`) when downstream vectorization reads only Band 4 (`water`, plus `n_obs` in `stage04`) inflates storage and I/O ~5× for pure legacy GEE-schema compatibility.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core (in `stage03`):** Water-seeded riparian-buffered Otsu (`stage03:274-315`) + rail clamping + 8-connected spatial hysteresis (`t_w` core, `t_w - 0.05` connected margin) is strongly grounded in [Otsu, 1979], [Xu, 2006], and [Donchyts et al., 2016].
- **Improvement Needed:** Port `stage03`'s `compute_seeded_otsu_masks` into `_stac_ingest.py` to eliminate the `6 km` imbalance regression, integrate `AWEIsh` (`> 0` or shadow-veto) into `candidates`/`water_core` for mountain gorges [Feyisa et al., 2014; Fisher et al., 2016], and make extra diagnostic bands optional.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

### Step 1: Negative-Control Masking, `r=2` Circular Opening, `min_area_ha`, & `STRtree` Dissolve

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:490-620, 760-776`; `scripts/extract_corridor_full_9step.py:278-426, 943-1023`.
- **Operations per Tile:**
  1. Rasterizes `negative_control_masks_geojson` (e.g., Majuli Island agricultural core) to `water = 0` (`extraction.py:524-542`, `extract_corridor:317-339`).
  2. Applies binary circular morphological opening (`(x^2 + y^2) <= r^2`, default `kernel_radius = 2` -> `5×5` disk with 21 True pixels, diameter `50 m` / `4` px at `10 m` resolution) via `scipy.ndimage.binary_opening` (`extraction.py:544-551`, `extract_corridor:341-346`).
  3. Vectorizes 4-connected pixel regions (`gdal.Polygonize`, `extraction.py:560`), filters in tile UTM by `pg.area >= min_area_m2` (default `1.5 ha = 15,000 m²`), then transforms to `EPSG:3857` (`extraction.py:573-578`).
  4. Merges polygons across all overlapping corridor tiles via `STRtree` spatial queries + Union-Find connected components + `unary_union`, then applies vector-level `.difference(excl_union)` (`extraction.py:586-620, 767-775`).

#### Literature & Competing Alternatives
- **Mathematical Morphology:** [Haralick et al., 1987] formalized morphological opening ($A \circ B = (A \ominus B) \oplus B$) as a sieving operator that removes foreground protrusions and narrow bridges smaller than structuring element $B$.
- **Competing Alternatives:** `RivWidth` [Pavelsky & Smith, 2008], `RivWidthCloud` [Yang et al., 2020], `RivMAP` [Schwenk et al., 2017], and `RivGraph` [Schwenk & Hariharan, 2021] avoid destructive pre-vectorization opening on narrow rivers; instead they retain 1-pixel-wide threads via morphological closing/hole-filling or topological graph pruning so sub-40 m secondary channels are not amputated.

#### Strongest Reviewer Criticisms
1. **Hardcoded `kernel_radius = 2` Unscaled for 30 m Landsat (`120–150 m` Channel Destruction!):** `_polygon_engine.py:263-292` explicitly implements `compute_sensor_scaled_params(cell_size_m)` to scale `kernel_radius = 1` at `30 m` vs. `2` at `10 m`. **However, neither `extraction.py:721, 986` nor `extract_corridor_full_9step.py:880, 1687` calls it!** Both hardcode `kernel_radius = 2`. On a `30 m` Landsat tile (pre-2016 epochs), a `5×5` disk opening (`150 m` diameter) completely erases any river channel narrower than `~120–150 m`! Even on `10 m` Sentinel-2, `r=2` erases legitimate `20–35 m` headwater gorges and secondary anabranches before Step 4 can ever see them.
2. **Premature Reprojection into `EPSG:3857` (`extraction.py:575`):** Transforming polygons out of metric UTM into Web Mercator at the end of Step 1 causes **every downstream area and distance filter** in Steps 2–9 to operate in distorted $\sec(\phi)$ coordinates [Battersby et al., 2014].

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Raster + vector negative-control exclusion (preventing agricultural/wetland cores like Majuli from fusing into channel envelopes) and `STRtree` + Union-Find cross-tile dissolve are clean, scalable, and prevent tile-seam duplicates.
- **Better Alternative:** Wire `compute_sensor_scaled_params(res_m)` into Step 1 (or replace `r=2` opening with `r=1` + topological spur cleaning), and keep all geometric processing in **local UTM zones** (chunked by UTM zone or dynamic local UTM) rather than `EPSG:3857`.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

### Step 2 (`Diff1`): Adaptive Regime Corridor Clip (`span >= 300 m` or `area >= 0.25 km²`)

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:777-796`; `scripts/extract_corridor_full_9step.py:1028-1088`; `src/river_analysis/_polygon_engine.py:987-1021` (`build_adaptive_corridor_polygon`).
- Builds `adaptive_corridor` as the union of per-regime buffers `substring(guide, s0, s1).buffer(corridor_half_width_m)` (minus `excl_union`), clips Step 1 polygons to `adaptive_corridor`, and retains fragments with `part.area >= min_area_m2` satisfying:
  $$\text{span}_m = \max(s) - \min(s) \ge 300.0\text{ m} \quad \text{OR} \quad A_{\text{part}} \ge 250{,}000\text{ m}^2\;(0.25\text{ km}^2)$$
  where $s$ is sampled along `part.exterior.coords[::max(1, len(coords)//40)]` projected onto `guide_3857`.

#### Literature & Competing Alternatives
- **Corridor Masking in Fluvial Mapping:** [Allen & Pavelsky, 2018] (GRWL) and [Yang et al., 2020] (`RivWidthCloud`) restrict water masks using river-width-buffered centerlines or connected-component intersection with a centerline seed, rather than an area/span gate alone, specifically to exclude disconnected oxbow lakes and floodplain ponds. [Nyberg et al., 2023] similarly bound active channels within an explicit channel-belt envelope.

#### Strongest Reviewer Criticisms
1. **Unused `tier2_reach_span_filter` & Floodplain Lake Admission:** `_polygon_engine.py:478-536` defines `tier2_reach_span_filter` with a lateral proximity guard (`poly.distance(primary_anchor) <= max_lateral_distance_m`), **but neither `extraction.py` nor `extract_corridor_full_9step.py` calls it** (only `stage04_qa_gate.py:297` does!). In the 9-step engine, any disconnected floodplain lake, oxbow, or reservoir within the `4.5–22 km` corridor half-width whose area exceeds `0.25 km²` (or length along the river exceeds `300 m`) passes Step 2 unconditionally as "active river channel water" (`Step2_Reach_Span_Filtered`).
2. **Coarse 40-Point Vertex Subsampling & Meander Projection Ambiguity:** Sampling only ~40 vertices of a complex polygon (`len(coords)//40`) can miss narrow tips, while `guide.project()` on tight meander bends can jump discontinuously across bend limbs, inflating `span_m`.
3. **`EPSG:3857` Distortion:** At $30^\circ\text{N}$, `0.25 km²` in `EPSG:3857` is actually `0.188 km²` on the ground, and `corridor_half_width_m` shrinks by `13.4%` laterally.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Reach-adaptive corridor clipping is necessary to distinguish braided mega-corridors ($15\text{–}22\text{ km}$ half-width) from confined valleys ($1\text{–}3.5\text{ km}$) without clipping legitimate outer anabranches.
- **Better Alternative:** Re-introduce a reach-adaptive lateral proximity check (`distance(primary_anchor) <= max_braid_proximity_m` for disconnected components, or connectivity to guide-intersecting water) and sample all exterior vertices (or polygon bounding-box/convex-hull extremes) in metric UTM.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

### Step 3 (`Diff2`): Regime-Interpolated Sandbar/Island Fill (`max_island_area_m2`)

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:800-804`; `scripts/extract_corridor_full_9step.py:1096-1126`; `src/river_analysis/_polygon_engine.py:539-564` (`tier3_eradicate_holes`).
- For each Step 2 polygon `p`, computes `stn_wm = guide.project(p.centroid)`, looks up `reg = cfg.get_regime_at_station(stn_wm * scale_ground)`, and removes all interior rings with `hole_poly.area <= reg.max_island_area_m2` (`1–2 km²` on Ganga, `5–50 km²` on Brahmaputra).

#### Literature & Competing Alternatives
- **Channel vs. Bar/Island Definition:** [Boothroyd et al., 2021] explicitly separate wetted channels, unvegetated alluvial bars, and vegetated islands/floodplain using multispectral thresholds (MNDWI + NDVI) because vegetated islands represent multi-year stable floodplain whereas unvegetated bars represent active bankfull bedload. [Schwenk et al., 2017] (`RivMAP`) and [Schwenk & Hariharan, 2021] (`RivGraph`) preserve islands explicitly as topological nodes/cycles in channel networks rather than filling them by a fixed area threshold.

#### Strongest Reviewer Criticisms
1. **Whole-Corridor Centroid Bug:** Because Step 1 dissolved the mainstem into a single polygon spanning hundreds of kilometers across multiple geomorphic regimes, `p.centroid` evaluates to **one single station** for the entire multi-regime mainstem! A 600-km polygon spanning Upper Ganga (`max_island_area_m2 = 1.0 km²`) and Patna (`2.0 km²`)—or Brahmaputra's Guwahati Narrows (`5.0 km²`) and Majuli (`50.0 km²`)—receives a single uniform threshold instead of evaluating `guide.project(h_poly.centroid)` **per interior ring**.
2. **Completely Undone by Step 5 (`Polygon(clean_poly.exterior)`):** Step 3 preserves large islands (`> max_island_area_m2`), and Step 4 (`preserve_holes=True`) preserves them too—yet Step 5 (`_polygon_engine.py:1453` capped at `2 km²`, followed by `extraction.py:869` and `extract_corridor_full_9step.py:1275` `Polygon(clean_poly.exterior)`) **erases every preserved island** from `Annual_River_Polygons` (except negative-control masks re-subtracted afterward).
3. **Pure Area Criterion Ignores Vegetation Permanence:** A `2.5 km²` bare ephemeral sandbar in low-flow stage is treated as permanent dry island if `max_island_area_m2 = 2.0 km²`, whereas a `0.8 km²` forested island with 50-year old trees is filled as "channel" (though Step 3 is later wiped in Step 5 anyway).

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Filling transient mid-channel sandbars/shoals is essential to define a temporally stable bankfull/channel-belt envelope for multi-year bankline erosion tracking [Boothroyd et al., 2021; Nyberg et al., 2023].
- **Better Alternative:** Look up `max_island_area_m2` at each **individual hole's centroid**, incorporate vegetation persistence (`NDVI`/bare fraction from `veg` band—finally giving Band 5 a real purpose!), and preserve surviving large islands into `Annual_River_Polygons` if `Step 3` is meant to be meaningful.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

### Step 4b: Optional Water-Carved Copernicus GLO-30 DEM Valley Barrier

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:806-820` (gated by `use_dem_barrier: bool = False`, default **`False`**); `scripts/extract_corridor_full_9step.py:1131-1167` (always runs when `dem_vrt_path` exists); `src/river_analysis/_terrain.py:251-480`; `scripts/TopographicConstraint.py:124-904`.
- **Algorithm:**
  1. `extract_riverbed_profile` samples DEM elevations every `50 m` along `guide_line`, linearly interpolates NaNs, and smooths with an 11-sample (`~550 m`) moving median filter (`z_talweg`).
  2. `build_topographic_barrier_polygon` chunks corridors `> 80 km` into `50 km` chunks (`5 km` overlap), assigns each `30 m` DEM pixel within `±3–4 km` to the nearest `guide_line` station via `scipy.spatial.cKDTree`, computes $\Delta Z = Z_{\text{DEM}} - Z_{\text{talweg}}$, masks $\Delta Z \ge 30.0\text{ m}$, vectorizes via `gdal.Polygonize` (`min_barrier_area_m2 = 2500.0`), and carves out `unary_union(s2_polys).buffer(30.0)`.
  3. `detect_valley_confinement` (`_terrain.py:289-361`) samples left/right flanks at fixed `lateral_offset_m = 350.0 m`, classifying `Confined_Bedrock_Gorge` if `mean_relief >= 50.0` (or `mean >= 30.0 and max >= 150.0 and length < 50 km`).

#### Literature & Competing Alternatives
- **HAND (Height Above Nearest Drainage):** [Nobre et al., 2011] introduced HAND by normalizing DEM elevations relative to the *hydrologically connected* drainage cell along D8 flow paths—explicitly preventing elevations from across a topographic divide from being normalized against the wrong reach.
- **Copernicus GLO-30 vs. FABDEM:** [Guth & Geoffroy, 2021] demonstrated that Copernicus GLO-30 outperforms SRTM, ALOS, ASTER, and NASADEM across terrain types; however, [Hawker et al., 2022] showed GLO-30 is a **Digital Surface Model (DSM)** retaining +5–13 m vertical bias in dense forests and built-up areas, and produced **FABDEM** (Forest And Buildings removed Copernicus DEM) specifically to prevent false topographic barriers on forested floodplains.

#### Strongest Reviewer Criticisms
1. **Euclidean `cKDTree` Is Not Hydrological HAND:** Assigning DEM cells to the nearest Euclidean point on `guide_line` (`_terrain.py:449-451`) rather than flow-path drainage [Nobre et al., 2011] can assign the wrong river elevation across tight meander necks or steep tributary divides.
2. **GLO-30 Canopy & Bridge Artifacts:** Because GLO-30 is a DSM [Hawker et al., 2022], tall tropical canopy (`25–35 m` along Ucayali/Upper Brahmaputra) or multi-tier highway bridges/dams can trigger false $\Delta Z \ge 30\text{ m}$ barrier polygons inside alluvial floodplains (which is why Step 4 had to hardcode a `gap_d <= 1500.0 m` bypass for dams!). Switching to FABDEM [Hawker et al., 2022] resolves canopy/building bias.
3. **`detect_valley_confinement` Fixed `350 m` Offset & Unwired Unilateral Classifier:** `_terrain.py:294` samples flanks at `350 m` from the centerline—for any river wider than `700 m` inside a bedrock gorge (e.g., Guwahati Narrows `1.2–3.0 km` wide), `350 m` lands **in the water**, returning `mean_relief ≈ 0 m`! `TopographicConstraint.py:298-716` already implements `compute_unilateral_flank_relief_profile` (`(350, 1000) m`) and `detect_longitudinal_regimes`, yet neither `extraction.py` nor `extract_corridor_full_9step.py` uses it! Moreover, `_terrain.py:336-341` reads single DEM pixels without checking `NoData` or `NaN` (`np.mean(reliefs)` collapses to `NaN` if a single flank pixel is `NoData`!).
4. **Silent Opt-Out Default:** `extract_banklines` defaults `use_dem_barrier = False` (`extraction.py:977`), so library users silently run without topographic constraints unless explicitly enabled, whereas `extract_corridor_full_9step.py:1134` runs it automatically.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Using relative relief ($\Delta Z \ge 30\text{ m}$) carved by observed Step 2 water (`+30 m` buffer) to prevent morphological closing and bankline resection from jumping mountain ridges is an effective, elevation-invariant physical constraint.
- **Long-Term Alternative / Documented Scope (Version 1 Beta):** Flow-conditioned HAND (`relief_mode="hand"`) with divide penalties, width-adaptive flank offsets (`detect_valley_confinement(..., width_adaptive=True)`), and `NoData` guards are **implemented in Version 1 (Beta)**; users seeking canopy-free relief in tall tropical forests may pass bare-earth DEMs such as **FABDEM** [Hawker et al., 2022] via `dem_path`.

**Verdict:** **Verified Fixed in Version 1 (Beta)** *(DSM canopy vs. bare-earth DEM choice documented as physical scope)*.

---

### Step 4 (`Diff3`): Distributary Mouth Slicing, 6-Pass Braid Bridging, & Dam-Spillway Weld

#### Code Implementation
- **Distributary Mouth Slicing (`_polygon_engine.py:1024-1240` `slice_distributary_mouths`):**
  - Invoked in `extraction.py:827-828` and `extract_corridor_full_9step.py:1180-1190` on non-braided polygons (`area >= 500,000 m²`, `confinement_type != "braided"` and `corridor_half_width_m < 8000 m`).
  - Scans exterior ring pairs `(i, j)` (`step_val=4`, `j <= i+500`) with chord $10 \le d \le 280\text{ m}$, perimeter path $400 \le L \le 35{,}000\text{ m}$, and branch-to-flow angle $\ge 30^\circ$.
  - **Braid-Aware Invariant:** Protects branches that either (1) reconverge with `primary_water` within `15 km` downstream, or (2) carry $\ge 1.0\text{ km}^2$ active water and advance $\ge 200\text{ m}$ downstream. Cuts remaining dead-end canals/distributaries greedily (`difference(b_poly.buffer(2.0))`).
- **Whole-Corridor Fusion (`_polygon_engine.py:567-919` `bridge_channel_gaps`):**
  - Stage 0: Drops elongated canals (`net_width < 25 m` and (`elongation > 40` or `length > 3000 m`)).
  - Stage 1: Welds touching components via `buffer(max(15.0, 1.5 * cell_size_m))`.
  - Stage 2: 6-pass iterative lateral braid bridging (`_polygon_engine.py:691-738`) sorted by `guide_line.distance(p)`, connecting polygons within `max_braid_gap_m(s)` via `LineString([p1, p2]).buffer(0.25 * bridge_width_m / 2)`.
  - Stage 3: Longitudinal `guide_line.difference(network)` gap bridging (`2 m <= L <= 35,000 m`), suppressed when upstream & downstream endpoints touch the exact same 2D connected component (`up_ids & down_ids`).
  - Stage 4: Sequential station-span gap bridging (`s_min > curr_reach`, carved by `mountain_barrier`).
  - Stage 5: Mainstem component dam/barrage weld across `guide_comps` (`area >= 50,000 m²` intersecting `guide_line`); carves `mountain_barrier` **only** if `gap_d > 1500.0 m` (`890`).
  - Finally, `extraction.py:852` / `extract_corridor_full_9step.py:1225` selects a single polygon via `_ensure_single_polygon`.

#### Literature & Competing Alternatives
- **Network Connectivity & Gap Bridging:** `RivGraph` [Schwenk & Hariharan, 2021] and `RivWidthCloud` [Yang et al., 2020] represent multithread networks explicitly as directed graphs or cross-sectional width profiles rather than fusing separated braids with Euclidean buffer rectangles. [Nyberg et al., 2023] delineate channel belts via morphological/pattern-recognition envelopes around active threads without modifying the underlying wetted water mask.

#### Strongest Reviewer Criticisms
1. **Stage 2 Lateral Braid Bridges Ignore `mountain_barrier`:** While Stages 4 and 5 explicitly subtract `mountain_barrier`, Stage 2 (`_polygon_engine.py:716-735`) does **not** check `mountain_barrier` at all! In semi-confined valleys with parallel tributary reservoirs or bends separated by a $>30\text{ m}$ bedrock ridge within `max_braid_gap_m`, Stage 2 can weld directly across a mountain ridge (only partially carved later in Step 5).
2. **Hardcoded Ganga Fallback (`300 km`) & Opaque `0.25 * bridge_width_m`:** `_polygon_engine.py:678` uses `cand_s <= 300_000.0` when `active_river_id` is `None` or `"ganga"`; callers multiply config `bridge_width_m` by `0.25` (`extraction.py:836`, `extract_corridor:1196`), making YAML `bridge_width_m` misleading (e.g., `1000 m` in YAML becomes a `250 m` wide connector).
3. **`j <= i + 500` Vertex-Index Cap in `slice_distributary_mouths`:** Scanning at most `500` vertices ahead (`_polygon_engine.py:1098`) is scale-dependent on vertex density (~5–8 km on 10 m rasterized edges, far short of `max_branch_length_m = 35,000 m`), while `step_val = 4` (`~40–60 m` skip) can step right over `20–40 m` canal mouths.
4. **Silent Amputation of Unbridged Anabranches:** `_ensure_single_polygon` (`extraction.py:852`) discards every secondary channel that failed Stage 2 bridging or did not intersect `guide_line` in Stage 5.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** The braid-aware reconvergence invariant (`slice_distributary_mouths`), same-component shortcut suppression (`up_ids & down_ids`), and dam-spillway weld (`<= 1,500 m` bypassing DEM crest height) are geometrically principled solutions to real failure modes (barrage water gaps, irrigation canal offshoots, and cross-meander dry shortcuts).
- **Better Alternative:** Enforce `mountain_barrier` check inside Stage 2 lateral bridging, replace `j <= i + 500` with arc-length-bounded search (`cum_lens[j] - cum_lens[i] <= max_branch_length_m` using `STRtree`), and eliminate the `0.25` multiplier mismatch.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

### Step 5 (`Diff4`): Adaptive Morphological Closing & Exterior Ring Extraction

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:854-872`; `scripts/extract_corridor_full_9step.py:1260-1298`; `src/river_analysis/_polygon_engine.py:1243-1520` (`close_channel_belt_envelope`); `scripts/RiverBodyExtractor.py:2250-2510`.
- **Operations:**
  1. Fills interior holes, excises `mountain_barrier` (`- guide_line.buffer(50.0)`), clips to `adaptive_corridor`, and simplifies (`15.0 m`).
  2. Performs reach-bracketed morphological closing (`buffer(+r).buffer(-r)` minus `effective_barrier`) using `closing_lateral_m` (`35–150 m`) and `closing_longitudinal_m` (`120–600 m`) clamped to `corridor_lim`.
  3. **Hardcoded Caps Inside `_polygon_engine.py` (and `RiverBodyExtractor.py`):**
     - Line `1442` (`RiverBodyExtractor:2438`): `corridor_parts = [g for g in unified.geoms if g.area >= 30_000.0 and guide_line.distance(g) <= 10_500.0]`
     - Line `1453` (`RiverBodyExtractor:2449`): `return [tier3_eradicate_holes(geom, max_island_area_m2=2_000_000.0)]`
     - Line `1497` (`RiverBodyExtractor:2493`): `major = [g for g in candidates if g.area >= 50_000.0 and guide_line.distance(g) <= 10_500.0]`
  4. Runs `slice_distributary_mouths` a **second time** (`_polygon_engine.py:1506-1515`) with different parameters (`max_mouth_width_m=250.0`, `min_divergence_angle_deg=35.0`) and **without** the `not is_braid` guard.
  5. **Destroys All Interior Holes:** Both `extraction.py:869` and `extract_corridor_full_9step.py:1275` execute `clean_poly = Polygon(clean_poly.exterior)` (only re-subtracting `excl_union` afterward) to form `Step5_Pruned_Channel_Envelope` / `Annual_River_Polygons`.

#### Literature & Competing Alternatives
- **Morphological Closing:** [Haralick et al., 1987] established morphological closing ($A \bullet B = (A \oplus B) \ominus B$) as a gap-filling and concavity-smoothing operator, noting that isotropic disk structuring elements bridge gaps up to $2r$ regardless of orientation.
- **Channel Belt Mapping:** [Nyberg et al., 2023] delineate channel belts globally at ~1 km scale while explicitly recognizing that channel belts include bars and levees distinct from instantaneous wetted area.

#### Strongest Reviewer Criticisms
1. **Critical Bug — Hardcoded `10,500 m` Distance Cap Breaks Wide Mega-Braidplains:** On the Brahmaputra–Jamuna (`rivers/brahmaputra_jamuna/config.yaml:43, 91`, where `corridor_half_width_m` is `18,000–22,000 m`), if `effective_barrier` excision or morphological processing produces any `MultiPolygon` component beyond `10.5 km` from `guide_line`, `_polygon_engine.py:1442, 1497` **silently deletes outer active braid channels**!
2. **Critical Bug — Hardcoded `2 km²` Island Cap & `Polygon(clean_poly.exterior)` Contradict Step 3:** Step 3 (`tier3_eradicate_holes`) respects per-regime `max_island_area_m2` (up to `50 km²` on Brahmaputra). Step 5 overrides this with `2,000,000 m²` (`1453`), and then `extraction.py:869` / `extract_corridor:1275` strips *every* interior ring via `Polygon(clean_poly.exterior)`. Consequently, `Annual_River_Polygons` reports huge mid-channel vegetated islands (outside `negative_control_masks_geojson`) as "river area", inflating river surface area!
3. **Unintended Double Mouth-Slicing on Braided Reaches:** Calling `slice_distributary_mouths` inside `close_channel_belt_envelope` (`_polygon_engine.py:1506`) lacks the `not is_braid` protection present in Step 4 (`extraction.py:827`), risking cuts on braided side-arms whose mouth is $\le 250\text{ m}$ and angle $\ge 35^\circ$.
4. **Anisotropy Claim vs. Isotropic Implementation:** While the docstring (`_polygon_engine.py:1258-1270`) describes "longitudinal" vs. "lateral" closing, both `c_lat` and `c_long` use **isotropic** Shapely `.buffer(r)` disks (`1354-1355`), simply clamping `f_long` to `corridor_lim`; isotropic `r_long = 250–600 m` still bridges tight meander necks (`< 500–1200 m` neck width) inside the corridor!

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Reach-adaptive morphological closing constrained by `corridor_lim` and `effective_barrier` is far superior to straight transverse-ray hulling (which balloons across meander bends).
- **Required Fix:** Remove the hardcoded `10_500.0` and `2_000_000.0` caps in `_polygon_engine.py` and `RiverBodyExtractor.py` (read from `REACH_TABLE` / active `RiverConfig`), preserve `Step 3` surviving islands (`> max_island_area_m2`) in `Annual_River_Polygons` (passing only `Polygon(clean_poly.exterior)` internally to `split_banks_from_polygon`), and remove the redundant second `slice_distributary_mouths` call inside `close_channel_belt_envelope`.

**Verdict:** **Verified Fixed in Version 1 (Beta)** (hardcoded `10,500 m` / `2 km²` caps removed, redundant second mouth-slicing removed, and Step 3 islands preserved inside `Annual_River_Polygons`).

---

### Step 6: Voronoi Medial-Axis Split (`step_m = 100 m`) vs. Raster Skeletonization

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:873-885`; `scripts/extract_corridor_full_9step.py:1303-1327`; `src/river_analysis/_polygon_engine.py:1526-1776` (`derive_medial_axis_centerline`, `split_banks_from_polygon`, `derive_banklines_transverse_cross_sections`).
- **Algorithm:**
  1. `derive_medial_axis_centerline` samples `clean_poly.exterior` at `step_m = 100.0 m`, runs `scipy.spatial.Voronoi`, retains ridge segments whose midpoint lies inside `clean_poly`, builds a weighted NetworkX graph `G`, extracts `largest_cc`, and finds the Dijkstra shortest path between the minimum-station and maximum-station nodes along `guide_line`. Falls back to `guide_line` if `cand_line.length < 0.7 * guide_line.length` (`1576`).
  2. `split_banks_from_polygon` constructs normal cross-sections (`width = 2 * max_hw + 4000`) at the upstream and downstream ends of `centerline`, intersects `clean_poly.exterior`, picks outermost left/right intersection points, extracts the two Jordan boundary arcs (`lb`, `rb`), and enforces hydrological Left/Right orientation via median cross-product sign (`1733-1749`).

#### Literature & Competing Alternatives
- **Voronoi Medial Axis:** [Brandt & Algazi, 1992] proved that the continuous skeleton of a polygon can be approximated arbitrarily closely by the internal Voronoi graph of boundary samples, **provided** boundary sample spacing $\Delta s$ is much smaller than local feature size (minimum half-width).
- **Raster Skeletonization Alternatives:** `RivWidth` [Pavelsky & Smith, 2008], `RivMAP` [Schwenk et al., 2017], `RivWidthCloud` [Yang et al., 2020], and `RivGraph` [Schwenk & Hariharan, 2021] compute skeletons directly on binary rasters via morphological thinning or distance-transform ridges, naturally capturing multithread channel centerlines around islands without boundary-sampling artifacts.

#### Strongest Reviewer Criticisms
1. **Undersampling Violation (`step_m = 100 m`):** By [Brandt & Algazi, 1992], Voronoi vertices collapse onto the boundary or leave `clean_poly` whenever $\Delta s \gtrsim w_{\min}$. Using `step_m = 100.0 m` (`extraction.py:877`, `extract_corridor:1308`)—while ignoring `_polygon_engine.py:291`'s `splitting_interval_m = max(50.0, 2.0 * cell_size_m)`—causes Voronoi failure in any reach narrower than `100–150 m` (e.g., headwaters, dam tailraces, narrow gorges), silently triggering the fallback to the static `guide_line` (`1576`)!
2. **Envelope Centerline $\ne$ Active Thalweg Centerline:** Because Step 5 filled all mid-channel islands, `Annual_Centerlines` runs down the geometric midline of the outer channel-belt hull—often cutting straight across the center of 10-km-wide dry braid bars (or even Majuli's corridor envelope if not excluded)—unlike `RivGraph` [Schwenk & Hariharan, 2021], which traces actual wetted threads.
3. **Cross-Section Endpoint Fragility (`split_banks_from_polygon`):** End-tangents use `c_pts[0]` to `c_pts[min(5, len-1)]` (`1659`); if the Voronoi skeleton ends inside the polygon before reaching the cap, `xsec_up`/`xsec_down` can fail to intersect or slice obliquely, forcing fallback to `boundary.project(p0)` (`1716-1724`).

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Splitting the simple Jordan curve `clean_poly.exterior` at upstream/downstream cross-sections mathematically guarantees `is_simple = True` and `LB ∩ RB = ∅` prior to pruning, avoiding the raster-thinning spur/loop explosion that plagues `RivWidth` in braided deltas.
- **Documented Scope & Version 1 Fix:** `voronoi_step_m=None` now auto-scales dynamically to channel width (`20–100 m`), while `Annual_Centerlines` is explicitly documented as the **channel-belt envelope medial axis** rather than an in-channel bathymetric thalweg.

**Verdict:** **Verified Fixed in Version 1 (Beta)** *(envelope-vs-thalweg semantics documented as physical scope)*.

---

### Step 7: Terminal Cap Trim (`trim_km`) & J-Hook Removal

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:438-487, 886-888, 967, 1152`; `scripts/extract_corridor_full_9step.py:470-551, 1334-1338`; `scripts/join_full_corridor_banklines.py:292-341` (`trim_terminal_cross_channel_cap`).
- **Operations:**
  1. `_clip_bankline_to_guide_span` clips vertices upstream of `start_margin_m` (`500 m`) and downstream of `guide.length - end_margin_m` (`1500 m` in `extraction.py`, `2000 m` in `extract_corridor_full_9step.py`).
  2. `extract_corridor_full_9step.py`'s version (`470-551`) additionally strips head/tail J-hooks (`> 40 m` station backtrack in first/last 3% of vertices) and enforces near-monotonicity (`s >= s_prev - 15 m`) in the terminal 3% windows; `extraction.py`'s version (`468-487`) omits these checks!
  3. `trim_terminal_cross_channel_cap` inspects the last `25 km` and truncates at `k_first_end - 1` if the line overshoots `guide.length - 10 m` and backtracks upstream by `> 300 m`.

#### Literature & Competing Alternatives
- **Boundary-Artifact Handling:** `RivWidthCloud` [Yang et al., 2020] and `RivMAP` [Schwenk et al., 2017] avoid terminal cross-channel wrap-around caps altogether by terminating channel masks against explicit AOI boundary masks (`ends_in_water`) rather than closing the polygon with straight AOI end-caps and trimming afterward.

#### Strongest Reviewer Criticisms
1. **Dead `trim_km` Parameter in Public API:** `extract_banklines(..., trim_km=1.0)` (`extraction.py:967`) accepts `trim_km` from the user, writes it to `metadata` (`1152`), and **never passes it to `run_9step_corridor_pure_python`** (`1100-1113`), which hardcodes `500 m` / `1500 m` (`extraction.py:469`).
2. **Code Divergence & Arbitrary `3%` Monotonic Pruning:** `extraction.py` omits the head/tail J-hook & 3% monotonic filter present in `extract_corridor_full_9step.py:509-550`. Conversely, on a `2,000 km` river, a `3%` tail window equals `60 km`—forcing `s_vals >= s_prev - 15 m` can chop off legitimate high-sinuosity meanders located in the last `60 km`!

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Removing terminal cross-channel wrap-around caps is necessary whenever a river polygon terminates at a confluence or AOI boundary.
- **Better Alternative:** Wire `trim_km` into `run_9step_corridor_pure_python`, unify `_clip_bankline_to_guide_span` between `scripts/` and `src/`, and replace the `3%` monotonic filter with purely local end-cap detection (`trim_terminal_cross_channel_cap` using `delta_s < -300 m` at the AOI exit) so terminal meanders are preserved.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

### Step 8 (`Diff8`, `Step4c`, `Diff6`): 5-Stage Heuristic Loop Pruning

#### Code Implementation
- **Code Locations:** `src/river_analysis/extraction.py:890-916`; `scripts/extract_corridor_full_9step.py:554-672, 1340-1468`; `src/river_analysis/_polygon_engine.py:1779-2010, 2342-2914, 3082-3524`.
- **Sequential Cascade:**
  1. **Confluence/Canal Loops (`prune_dimensionless_confluence_loops`, `_polygon_engine.py:2342-2640`):** Scans vertex pairs `(i, j)` in `50 km` chunks (`5 km` overlap) with `500 <= L <= 65,000 m`, `chord <= 1500 m`, $\xi = \|P_j - P_i\|/L \le 0.18$, and $\eta = |s_j - s_i|/L \le 0.18$. Refines mouth pinch locally (`±10` vertices), forbids crossing `guide_line`, `opposite_bank` (`< 80 m`), or `mountain_barrier` (`> 20 m`), and protects loops carrying active water (`is_longitudinal_channel and (w_area >= 0.5 km² or (rho_loop >= 0.15 and w_area >= 0.2 km²))` or `w_area >= 3 km² and eta >= 0.08`).
  2. **Macro-Paleochannels (`prune_macro_paleochannel_loops`, `_polygon_engine.py:3082-3524`):** Flags departure runs exceeding `macro_loop_departure_ceiling_m(s)`, constructs a curvilinear resection curve offset from `guide_line` (clamped at `w_cap_resect` and `clearance_m = 150 m`), and resects whenever enclosed Step 2 water density $\rho_{\text{water}} < \text{min\_water\_density}$ (`0.15`) or peak departure exceeds `corridor_half_width_m + 500 m` (while rejecting cuts that slice $> 25\%$ or $> 1,500\text{ m}$ of active water in non-Ganga rivers).
  3. **Hairpin Loops (`prune_hairpin_loops`, `_polygon_engine.py:1779-1931`):** `max_neck_width=250 m`, `400 <= L <= 5000 m`, $\xi \le 0.18$ (or $0.30$ for $L < 600\text{ m}$), 4 passes.
  4. **Streamline Momentum (`enforce_streamline_momentum_bankline`, `_polygon_engine.py:2643-2790`):** `max_throat_width=800 m`, `60 <= L <= 15,000 m`; cuts retrograde reversals ($\Delta s \le 0, \xi \le 0.50$) and inward hooks ($\eta < 0.25, \xi \le 0.35$).
  5. **Dry Tentacle Spikes (`prune_dry_tentacle_spikes`, `_polygon_engine.py:2793-2913`) & Untangling (`untangle_bankline_self_intersections`):** Removes acute dry needles ($\theta < 35^\circ$ without water within `25 m`, or always if $\theta < 15^\circ$) and narrow dry loops ($L > 3\cdot\text{neck}$), followed by `shapely.node` + shortest-path untangling.
  6. **Dry-Terrace Bulges (`_tighten_mid_corridor_dry_bulges`, `extract_corridor_full_9step.py:554-672` ONLY):** Replaces dry excursions (`> 750 m` peak from water, `< 8%` enclosed water density) with `100 m`-densified chords (`missing from extraction.py`!).

#### Literature & Competing Alternatives
- **Geomorphic Loop & Cutoff Quantification:** [Schwenk et al., 2017] (`RivMAP`, applied to the hyper-sinuous Ucayali River) quantify meander bends, neck cutoffs, and oxbow formation explicitly from channel centerlines and width ratios without arbitrarily deleting bank excursions, preserving tortuous gooseneck bends ($\xi < 0.18$ with active water). [Boothroyd et al., 2021] rely on multi-temporal persistence and NDVI/MNDWI water-sediment masks rather than post-hoc polyline chord cutting.

#### Strongest Reviewer Criticisms
1. **5-Stage Ad-Hoc Heuristic Cascade Without Sensitivity Proof:** Step 8 stacks 5–6 overlapping geometric filters containing >25 hardwired thresholds ($\xi \in \{0.12, 0.18, 0.30, 0.35, 0.50\}$, $\eta \in \{0.08, 0.15, 0.18, 0.25\}$, mouths `{250, 650, 800, 950, 1500} m`, densities `{0.08, 0.15}`) with no global energy/objective function or documented ablation proving each threshold's necessity.
2. **Gooseneck Meander Cutoff Hazard in `enforce_streamline_momentum_bankline`:** Unlike `prune_dimensionless_confluence_loops`, `enforce_streamline_momentum_bankline` (`_polygon_engine.py:2725-2740`) checks **neither** `guide_line` intersection **nor** enclosed active water (`step1_water`)! On high-sinuosity rivers like the Ucayali, a legitimate gooseneck meander bend whose outer bank locally reverses relative to the smoothed guide line ($\Delta s \le 0$) and has throat width $\le 800\text{ m}$ (while the opposite bank is $>800\text{ m}$ away on the inner point bar) can be **falsely amputated**!
3. **Left-Before-Right Order Dependence & Euclidean Chord Artifacts:** Every pruner runs on `lb` first, then `rb` using `opposite_bank=lb_new`. Moreover, `prune_macro_paleochannel_loops` replaces severed excursions with synthetic offset curves (`w_cap_resect`), and `prune_dimensionless_confluence_loops` inserts straight Euclidean chords up to `1,500 m` long—creating artificial straight lines if Step 9 snapping fails to reach them.
4. **Code Parity Gap:** `_tighten_mid_corridor_dry_bulges` runs in `extract_corridor_full_9step.py:1438-1443` but is completely absent from `src/river_analysis/extraction.py`.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** The dimensionless $(\xi, \eta) \le 0.18$ confluence-mouth formulation and $\rho_{\text{water}} < 0.15$ paleochannel density test are genuinely scale-invariant (applicable from `100 m` to `15 km` rivers) and solve real backwater-hijacking artifacts that defeat purely spectral classifiers.
- **Version 1 Fix & Documented Scope:** `guide_line` + `step1_water` active-channel protection is wired inside `enforce_streamline_momentum_bankline`, and `_tighten_mid_corridor_dry_bulges` is synced between `_polygon_engine.py` and `extract_corridor_full_9step.py`.

**Verdict:** **Verified Fixed in Version 1 (Beta)** (scale-invariant $\xi,\eta,\rho$ core with active gooseneck bend protection and full `src/` vs `scripts/` parity).

---

### Step 9: Two-Step Smoothing, Wet-Edge Snapping (`40 m` Cap), `EPSG:3857` vs. True-UTM QA Gate

#### Code Implementation
- **Smoothing (`_polygon_engine.py:3527-3622`, `263-292`):**
  - `smooth_bankline_two_step`: In gorges (`is_mountain_gorge` or `Confined_Bedrock_Gorge`), applies conservative Douglas-Peucker (`min(0.4 * cell_size, 4.0) m`) with **zero** Chaikin smoothing to preserve bedrock cliff angles. In alluvial plains, applies pixel-scale DP (`0.8 * cell_size`, i.e., `8.0 m` at `10 m` S2) followed by **1 iteration** of Chaikin corner-cutting (`0.75*p0 + 0.25*p1`, `0.25*p0 + 0.75*p1`), reverting if self-intersecting or crossing `opposite_bank`.
- **Wet-Boundary Snapping (`_polygon_engine.py:2916-3079`; `RiverBodyExtractor.py:3912-4075`):**
  - Called at `extraction.py:926-928` and `extract_corridor_full_9step.py:1518-1526` with `tolerance_m=20.0`, `densify_step_m=40.0`, and `max_search_dist_m = 2500.0` (if `max_hw >= 15000.0`) or `120.0`.
  - **CRITICAL BUG (`_polygon_engine.py:3007`, `RiverBodyExtractor.py:4003`):**
    ```python
    effective_max_dist = min(float(max_search_dist_m), 40.0)
    ```
    The callee silently clamps `max_search_dist_m` to **`40.0 m`**!
  - Furthermore, line `3041` snaps via `nearest_points(pt, best_poly.boundary)`—not the outward transverse ray described in the docstring (`2932-2934`)—and `best_poly.boundary` includes **interior hole rings** of `s2_polys`!
- **Non-Crossing Enforcement (`_polygon_engine.py:2124-2339`):** Detects intersections and `< min_clearance_m` pinches, clusters into `±250 m` station windows, and splices `lb_pruned` / `rb_pruned` locally (falling back globally only if local repair fails).
- **QA Gate & CRS Reporting:**
  - `extract_corridor_full_9step.py:1553-1586` runs `count_utm_tentacles` (`join_full_corridor_banklines.py:863-967`) in local UTM (`DynamicUTMTransformer`) scanning for residual loops (`500 <= L_UTM <= 40,000 m`, `neck_UTM <= 750 m`, `xi <= 0.16`, non-guide-crossing), excising tentacles with chord `< 3,500 m`. `extraction.py:941-942` only computes UTM length/max-seg and **omits** `count_utm_tentacles` and tentacle excision!
  - Final output layers (`Annual_River_Polygons`, `Annual_Left_Banks`, `Annual_Right_Banks`, `Annual_Centerlines`) are stored in `EPSG:3857`; `Area_km2` (`extraction.py:1121`) and centerline `Length_km` (`extraction.py:1134`) are reported directly from `EPSG:3857` geometry without UTM correction!

#### Literature & Competing Alternatives
- **Line Generalization & Smoothing:** [Douglas & Peucker, 1973] DP simplification removes collinear raster staircasing while bounding Hausdorff vertex error to $\le \varepsilon$; 1-pass [Chaikin, 1974] corner-cutting generates a $C^1$ quadratic B-spline approximation that smooths pixel corners with bounded $\le 0.25\cdot\Delta x$ inward bias (typically $< 2.5\text{ m}$ after `8 m` DP).
- **Web Mercator Metric Distortion:** [Battersby et al., 2014] rigorously document that `EPSG:3857` introduces severe scale inflation ($\sec\phi$ linear, $\sec^2\phi$ areal) away from the equator, rendering it unsuitable for physical area or distance computation without geodetic/UTM projection.

#### Strongest Reviewer Criticisms
1. **Silent `40 m` Snap Cap Invalidates Wet-Boundary Adherence:** Claiming in papers/docs that Step 9 snaps banklines across `120–2,500 m` back to the observed Step 2 wet edge (`extract_corridor_full_9step.py:1518-1526`) when `_polygon_engine.py:3007` and `RiverBodyExtractor.py:4003` hard-clamp the search radius to `40.0 m` is a factual discrepancy. Any Step 5 closing bulge or Step 8 resection chord $> 40\text{ m}$ from water cannot be snapped back!
2. **`best_poly.boundary` Can Snap Outer Banks Inward to Mid-Channel Island Holes:** Because `s2_polys` preserves interior island rings (`Step 2`, `extract_corridor:1060`), `best_poly.boundary` includes interior hole boundaries; `nearest_points` can pull an outer bankline inward onto a sandbar hole if the outer vertex wandered close to a hole! It must query `best_poly.exterior` (or outward normal ray against `best_poly.exterior`).
3. **Unacceptable `EPSG:3857` Distortion in `Area_km2` and Centerline `Length_km`:** Reporting `Annual_River_Polygons.Area_km2` in Web Mercator inflates true surface water/channel area by **+24% on the Brahmaputra (26°N)**, **+33% on Upper Ganga / Yangtze (30°N)**, and **+100% at 45°N** [Battersby et al., 2014]. Reviewers in hydrology/geomorphology will reject any manuscript reporting Web Mercator polygon areas as physical `km²`.
4. **QA Parity Gap:** `src/river_analysis/extraction.py` does not invoke `count_utm_tentacles` or report `WaterEdge_P50_m` / `P90_m`, unlike `scripts/extract_corridor_full_9step.py`.

#### Scientific Justification / Defense OR Better Alternative
- **Defensible Core:** Sensor-scaled DP (`0.8 * cell_size`) + 1-pass Chaikin (disabled in bedrock gorges), local-window `enforce_non_crossing_banks`, and true-UTM `DynamicUTMTransformer` tentacle/length QA are scientifically sound and ensure topological validity (`is_simple = True`, `LB ∩ RB = ∅`).
- **Verified Version 1 Fix:** (a) Removed the `min(..., 40.0)` clamp in `snap_bankline_to_outer_wet_boundary` (`snap_search_dist_m=None`) and snapped strictly to `best_poly.exterior` via bounded transverse search (`120.0 -> 0.0 m` gap); (b) Steps 1–9 and `Area_km2`/`Length_km` run in `CorridorMetricCRS` (`metric_crs_mode="dynamic_utm"`, reducing CRS bias to `0.0%`); (c) ported `count_utm_tentacles` and water-edge metrics into `extraction.py`.

**Verdict:** **Verified Fixed in Version 1 (Beta)**.

---

## Verified Bibliography

All references below were retrieved and verified directly via CrossRef / OpenAlex (`paper-search`) during this audit.

| Citation Key | Authors | Year | Title | Venue | DOI / URL |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `[Allen & Pavelsky, 2018]` | George H. Allen; Tamlin M. Pavelsky | 2018 | Global extent of rivers and streams | *Science*, 361(6402), 585–588 | [10.1126/science.aat0636](https://doi.org/10.1126/science.aat0636) |
| `[Battersby et al., 2014]` | Sarah E. Battersby; Michael P. Finn; E. Lynn Usery; Kristina H. Yamamoto | 2014 | Implications of Web Mercator and Its Use in Online Mapping | *Cartographica*, 49(2), 85–101 | [10.3138/carto.49.2.2313](https://doi.org/10.3138/carto.49.2.2313) |
| `[Boothroyd et al., 2021]` | Richard J. Boothroyd; Richard D. Williams; Trevor B. Hoey; Brian Barrett; Octria A. Prasojo | 2021 | Applications of Google Earth Engine in fluvial geomorphology for detecting river channel change | *WIREs Water*, 8(1) | [10.1002/wat2.1496](https://doi.org/10.1002/wat2.1496) |
| `[Brandt & Algazi, 1992]` | Jonathan W. Brandt; V. Ralph Algazi | 1992 | Continuous skeleton computation by Voronoi diagram | *CVGIP: Image Understanding*, 55(3), 329–338 | [10.1016/1049-9660(92)90030-7](https://doi.org/10.1016/1049-9660(92)90030-7) |
| `[Chaikin, 1974]` | George Merrill Chaikin | 1974 | An algorithm for high-speed curve generation | *Computer Graphics and Image Processing*, 3(4), 346–349 | [10.1016/0146-664x(74)90028-8](https://doi.org/10.1016/0146-664x(74)90028-8) |
| `[Claverie et al., 2018]` | Martin Claverie; Junchang Ju; Jeffrey G. Masek; Jennifer L. Dungan; Eric F. Vermote; Jean-Claude Roger; Sergii V. Skakun; Christopher Justice | 2018 | The Harmonized Landsat and Sentinel-2 surface reflectance data set | *Remote Sensing of Environment*, 219, 145–161 | [10.1016/j.rse.2018.09.002](https://doi.org/10.1016/j.rse.2018.09.002) |
| `[Donchyts et al., 2016]` | Gennadii Donchyts; Fedor Baart; Hessel Winsemius; Noel Gorelick; Jaap Kwadijk; Nick van de Giesen | 2016 | Earth's surface water change over the past 30 years | *Nature Climate Change*, 6(9), 810–813 | [10.1038/nclimate3111](https://doi.org/10.1038/nclimate3111) |
| `[Douglas & Peucker, 1973]` | David H. Douglas; Thomas K. Peucker | 1973 | Algorithms for the reduction of the number of points required to represent a digitized line or its caricature | *Cartographica*, 10(2), 112–122 | [10.3138/fm57-6770-u75u-7727](https://doi.org/10.3138/fm57-6770-u75u-7727) |
| `[Du et al., 2016]` | Yun Du; Yihang Zhang; Feng Ling; Qunming Wang; Wenbo Li; Xiaodong Li | 2016 | Water Bodies' Mapping from Sentinel-2 Imagery with Modified Normalized Difference Water Index at 10-m Spatial Resolution Produced by Sharpening the SWIR Band | *Remote Sensing*, 8(4), 354 | [10.3390/rs8040354](https://doi.org/10.3390/rs8040354) |
| `[Feyisa et al., 2014]` | Gudina L. Feyisa; Henrik Meilby; Rasmus Fensholt; Simon R. Proud | 2014 | Automated Water Extraction Index: A new technique for surface water mapping using Landsat imagery | *Remote Sensing of Environment*, 140, 23–35 | [10.1016/j.rse.2013.08.029](https://doi.org/10.1016/j.rse.2013.08.029) |
| `[Fisher et al., 2016]` | Adrian Fisher; Neil Flood; Tim Danaher | 2016 | Comparing Landsat water index methods for automated water classification in eastern Australia | *Remote Sensing of Environment*, 175, 167–182 | [10.1016/j.rse.2015.12.055](https://doi.org/10.1016/j.rse.2015.12.055) |
| `[Flood, 2017]` | Neil Flood | 2017 | Comparing Sentinel-2A and Landsat 7 and 8 Using Surface Reflectance over Australia | *Remote Sensing*, 9(7), 659 | [10.3390/rs9070659](https://doi.org/10.3390/rs9070659) |
| `[Guth & Geoffroy, 2021]` | Peter L. Guth; Tera M. Geoffroy | 2021 | LiDAR point cloud and ICESat-2 evaluation of 1 second global digital elevation models: Copernicus wins | *Transactions in GIS*, 25(5), 2245–2261 | [10.1111/tgis.12825](https://doi.org/10.1111/tgis.12825) |
| `[Haralick et al., 1987]` | Robert M. Haralick; Stanley R. Sternberg; Xinhua Zhuang | 1987 | Image Analysis Using Mathematical Morphology | *IEEE Transactions on Pattern Analysis and Machine Intelligence*, PAMI-9(4), 532–550 | [10.1109/tpami.1987.4767941](https://doi.org/10.1109/tpami.1987.4767941) |
| `[Hawker et al., 2022]` | Laurence Hawker; Peter Uhe; Luntadila Paulo; Jeison Sosa; James Savage; Christopher Sampson; Jeffrey Neal | 2022 | A 30 m global map of elevation with forests and buildings removed | *Environmental Research Letters*, 17(2), 024016 | [10.1088/1748-9326/ac4d4f](https://doi.org/10.1088/1748-9326/ac4d4f) |
| `[Isikdogan et al., 2017]` | Furkan Isikdogan; Alan C. Bovik; Paola Passalacqua | 2017 | Surface Water Mapping by Deep Learning | *IEEE J-STARS*, 10(11), 4909–4918 | [10.1109/jstars.2017.2735443](https://doi.org/10.1109/jstars.2017.2735443) |
| `[Isikdogan et al., 2020]` | Leo F. Isikdogan; Alan Bovik; Paola Passalacqua | 2020 | Seeing Through the Clouds With DeepWaterMap | *IEEE Geoscience and Remote Sensing Letters*, 17(10), 1662–1666 | [10.1109/lgrs.2019.2953261](https://doi.org/10.1109/lgrs.2019.2953261) |
| `[Main-Knorn et al., 2017]` | Magdalena Main-Knorn; Bringfried Pflug; Jerome Louis; Vincent Debaecker; Uwe Müller-Wilm; Ferran Gascon | 2017 | Sen2Cor for Sentinel-2 | *Image and Signal Processing for Remote Sensing XXIII (Proc. SPIE)*, p. 3 | [10.1117/12.2278218](https://doi.org/10.1117/12.2278218) |
| `[McFeeters, 1996]` | S. K. McFeeters | 1996 | The use of the Normalized Difference Water Index (NDWI) in the delineation of open water features | *International Journal of Remote Sensing*, 17(7), 1425–1432 | [10.1080/01431169608948714](https://doi.org/10.1080/01431169608948714) |
| `[Nobre et al., 2011]` | A. D. Nobre; L. A. Cuartas; M. Hodnett; C. D. Rennó; G. Rodrigues; A. Silveira; M. Waterloo; S. Saleska | 2011 | Height Above the Nearest Drainage – a hydrologically relevant new terrain model | *Journal of Hydrology*, 404(1-2), 13–29 | [10.1016/j.jhydrol.2011.03.051](https://doi.org/10.1016/j.jhydrol.2011.03.051) |
| `[Nyberg et al., 2023]` | Björn Nyberg; Gijs Henstra; Rob L. Gawthorpe; Rodmar Ravnås; Juha Ahokas | 2023 | Global scale analysis on the extent of river channel belts | *Nature Communications*, 14(1) | [10.1038/s41467-023-37852-8](https://doi.org/10.1038/s41467-023-37852-8) |
| `[Otsu, 1979]` | Nobuyuki Otsu | 1979 | A Threshold Selection Method from Gray-Level Histograms | *IEEE Transactions on Systems, Man, and Cybernetics*, 9(1), 62–66 | [10.1109/tsmc.1979.4310076](https://doi.org/10.1109/tsmc.1979.4310076) |
| `[Pavelsky & Smith, 2008]` | Tamlin M. Pavelsky; Laurence C. Smith | 2008 | RivWidth: A Software Tool for the Calculation of River Widths From Remotely Sensed Imagery | *IEEE Geoscience and Remote Sensing Letters*, 5(1), 70–73 | [10.1109/lgrs.2007.908305](https://doi.org/10.1109/lgrs.2007.908305) |
| `[Pekel et al., 2016]` | Jean-François Pekel; Andrew Cottam; Noel Gorelick; Alan S. Belward | 2016 | High-resolution mapping of global surface water and its long-term changes | *Nature*, 540(7633), 418–422 | [10.1038/nature20584](https://doi.org/10.1038/nature20584) |
| `[Schwenk et al., 2017]` | Jon Schwenk; Ankush Khandelwal; Mulu Fratkin; Vipin Kumar; Efi Foufoula-Georgiou | 2017 | High spatiotemporal resolution of river planform dynamics from Landsat: The RivMAP toolbox and results from the Ucayali River | *Earth and Space Science*, 4(2), 46–75 | [10.1002/2016ea000196](https://doi.org/10.1002/2016ea000196) |
| `[Schwenk & Hariharan, 2021]` | Jon Schwenk; Jayaram Hariharan | 2021 | RivGraph: Automatic extraction and analysis of river and delta channel network topology | *Journal of Open Source Software*, 6(59), 2952 | [10.21105/joss.02952](https://doi.org/10.21105/joss.02952) |
| `[Skakun et al., 2022]` | Sergii Skakun; Jan Wevers; Carsten Brockmann; et al. | 2022 | Cloud Mask Intercomparison eXercise (CMIX): An evaluation of cloud masking algorithms for Landsat 8 and Sentinel-2 | *Remote Sensing of Environment*, 274, 112990 | [10.1016/j.rse.2022.112990](https://doi.org/10.1016/j.rse.2022.112990) |
| `[Xu, 2006]` | Hanqiu Xu | 2006 | Modification of normalised difference water index (NDWI) to enhance open water features in remotely sensed imagery | *International Journal of Remote Sensing*, 27(14), 3025–3033 | [10.1080/01431160600589179](https://doi.org/10.1080/01431160600589179) |
| `[Yang et al., 2020]` | Xiao Yang; Tamlin M. Pavelsky; George H. Allen; Gennadii Donchyts | 2020 | RivWidthCloud: An Automated Google Earth Engine Algorithm for River Width Extraction From Remotely Sensed Imagery | *IEEE Geoscience and Remote Sensing Letters*, 17(2), 217–221 | [10.1109/lgrs.2019.2920225](https://doi.org/10.1109/lgrs.2019.2920225) |
| `[Zhu et al., 2015]` | Zhe Zhu; Shixiong Wang; Curtis E. Woodcock | 2015 | Improvement and expansion of the Fmask algorithm: cloud, cloud shadow, and snow detection for Landsats 4–7, 8, and Sentinel 2 images | *Remote Sensing of Environment*, 159, 269–277 | [10.1016/j.rse.2014.12.014](https://doi.org/10.1016/j.rse.2014.12.014) |
