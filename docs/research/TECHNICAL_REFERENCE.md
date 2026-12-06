# RiverAnalysisTool Technical Reference (Version 1 Beta — 3-Part Architecture)

**Purpose:** End-to-end engineering reference for the RiverAnalysisTool **Version 1 (Beta)** codebase, audited directly against [`src/river_analysis/`](../../src/river_analysis/__init__.py), [`RiverAnalysisTools.pyt`](../../toolbox/RiverAnalysisTools.pyt), [`scripts/`](../../scripts/pipelines/extract_corridor_full_9step.py), [`rivers/*/config.yaml`](../../rivers/ganga/config.yaml), and executed Version 1 benchmark outputs.  
**Audience:** Researchers preparing the software and case-study manuscripts, and engineers extending the extraction, morphodynamic, or forecasting pipelines.

---

## 1. Context and System Architecture

Continental-scale river mapping fails when it treats water extraction as a purely local pixel problem. Across $1,000\text{–}1,800\text{ km}$ corridors, a threshold that separates turbid channels from sandbars in a braided lowland reach pulls adjacent farmland, mountain shadows, or aquaculture ponds into the mask 200 km upstream or downstream. At the same time, extracting banklines independently on individual tiles introduces seam discontinuities across clouds, while forecasting left and right banks as separate 1D series lets predicted banks cross each other.

`RiverAnalysisTool` is organized into **3 sequential Parts (7 Tools)** mapped onto two research articles:

1. **Part 1 — Bankline, Polygon & Centerline Extraction (Tool `1.1`) → *Article 1*:**  
   Starting directly from a user-supplied guide polyline, target year(s), **Sentinel-2 L2A (10 m)** and/or **Landsat 8/9 C2 L2 (30 m)** imagery (acquired via Cloud STAC, Direct CDSE/USGS M2M Download, or a Local Folder), and tunable hyperparameters (with Copernicus GLO-30 DEM flow-conditioned **HAND** valley-wall barrier available as an opt-in constraint, `use_dem_barrier=False` by default), the metric-projected (`CorridorMetricCRS` / `dynamic_utm`) **9-Step Polygon-First Vector Engine** (`_polygon_engine.py` / `extract_corridor_full_9step.py`) dissolves all tile masks in polygon space (`Steps 1–5`), preserves large islands (`> max_island_area_m2`) in `Annual_River_Polygons` while splitting Left and Right banks via width-adaptive Voronoi medial axes (`Step 6`), prunes off-channel loops with gooseneck bend guards (`Steps 7–8`), snaps strictly to `best_poly.exterior` without arbitrary distance caps (`Step 9`), and outputs clean annual **River Polygons, Left Banks, Right Banks, and Centerlines** alongside optional 24-layer diagnostic inspection layers.
2. **Part 2 — Historical Change & Morphometric Analysis (Tools `2.1`–`2.4`) → *Article 2, First Half*:**  
   Part 1's multi-year Left and Right banklines feed directly into Tool `2.1` (`RiverBankChangeAnalysis`), which automatically reprojects `EPSG:3857` inputs to UTM (`DynamicUTMTransformer`), pairs slightly offset L/R survey dates (`pair_complementary_bank_dates(tolerance_days=30)`), builds a contemporary-$\bar{W}$-scaled right-bank envelope baseline (`offset_w_mult=1.35`, `baseline_smooth_w_mult=4.0`, `transect_smooth_w_mult=15.0`) with deterministic `continuity` multi-hit disambiguation, casts strictly non-crossing orthogonal transects, computes DSAS rates (`NBM`, `EPR`, `LRR`, `WLR`, fixed `WLR_SE` in `m/yr`) and annual channel widths, evaluates historical event brackets with propagated `LoD` (`Tool 2.2`), derives 29 scale-invariant planform morphometrics including `Normal_Width_m` and arc-length/spline curvature (`Tool 2.3`), and classifies physical-`LoD` 14 fluvial regimes & width/time-normalized stability hazards (`Tool 2.4`).
3. **Part 3 — Channel Migration Forecasting & Reporting (Tools `3.1`–`3.2`) → *Article 2, Second Half*:**  
   Tool `3.1` (`RiverMigrationForecaster`) benchmarks strictly causal (`strict_causal_features=True`, `Has_Prior_Vel`, `inverse_dt_overlap` weighting, `use_log_width=True`, scale-relative `min_width_ratio=0.10`) coupled Centerline + Width ($C \pm W/2$) ML & Kalman-Filter models (`0` bank inversions) with bilateral Left/Right + `Modified_Hausdorff_m` + `Polygon_IoU` evaluation, **Spatio-Temporal Blocked Cross-Validation** (`spatial_cv_folds=5`, `spatial_buffer_transects=5`), **Conformalized Quantile Regression (`CQR`)** anisotropic setback corridors (`uncertainty_method="cqr"`), and 3-tier hazard zones, while Tool `3.2` (`RiverSummaryStatistics`) exports 5 schema-clean summary tables and 8 zero-mock 300-DPI diagnostic figures.

### Dual-Interface Synchronization

Version 1 (Beta) delivers exact computational parity across two interfaces:

- **Open-Source Python Library & CLI (`river_analysis` v1.0.0):** Installed from [`pyproject.toml`](../../pyproject.toml) with **zero `arcpy` imports** (verified by AST scan across all modules in `src/river_analysis/`). Uses GDAL/OGR, Shapely, PyProj, NumPy, SciPy, Pandas, and scikit-learn, reading and writing `.gpkg`, `.gdb`, `.shp`, and `.geojson`. Exposed via Python API and the `river-analysis` Click CLI ([`src/river_analysis/cli.py`](../../src/river_analysis/cli.py)).
- **ArcGIS Pro Python Toolbox ([`RiverAnalysisTools.pyt`](../../toolbox/RiverAnalysisTools.pyt)):** Organizes 7 geoprocessing tools (`108` parameters) into 3 Parts (`Part 1` [`1.1`], `Part 2` [`2.1`–`2.4`], `Part 3` [`3.1`–`3.2`]), exposes `GPStringHidden` credential fields for CDSE/USGS/Planetary Computer, synchronizes all parameter help records across 8 `.pyt.xml` files ([`scripts/update_toolbox_metadata.py`](../../scripts/dev/update_toolbox_metadata.py)), and delegates execution to `river_analysis` (also runnable headlessly via [`scripts/run_toolbox_cli.py`](../../scripts/run_toolbox_cli.py)).

![3-Part / 7-Tool Architecture & 2-Article Map](../figures/doc_00_3part_2article_architecture.png)

> [!NOTE]
> *Retired / Archived Prototypes:* Earlier exploratory prototypes that reconstructed centerlines automatically from ESA WorldCover 2021 (Stage 0) or exported imagery via Google Earth Engine were archived to [`experiments/legacy/`](../../experiments/legacy/stage0_worldcover_datum/generate_river_static_datum.py) (`ADR-014`). Pre-generated guide polylines under `rivers/*/centerline/*_centerline_wgs84.geojson` remain preserved strictly as sample user-supplied inputs.

---

## 2. Part 1 Input Geometry & Declarative Multi-Regime Config (`_tiling.py`, `config.py`)

In standard runs, the user supplies a single projected polyline (`in_guide_polyline`) plus a uniform `buffer_km` half-width (`10.0 km` default) and flow orientation is verified via Copernicus GLO-30 elevation slope (`enforce_upstream_to_downstream` in [`crs.py`](../../src/river_analysis/crs.py)) or polyline vertex order. For `1,000+ km` continental corridors spanning distinct geomorphic zones, users can optionally pass a YAML file (`river_config_yaml`). `generate_corridor_tiles()` in [`src/river_analysis/_tiling.py`](../../src/river_analysis/_tiling.py) and [`scripts/utils_corridor.py`](../../scripts/arcpy_engines/utils_corridor.py) slices any guide polyline into overlapping UTM-aligned corridor chunks (`50–120 km` long, `6–10 km` overlap).

### 2.2 Declarative YAML Configuration (`config.py`, `utils_config.py`)

`validate_river_config_dict()` verifies that `geomorphic_regimes` start at `0.0 km`, form contiguous station intervals, use valid `confinement_type` values (`confined`, `semi_confined`, `alluvial`, `braided`), valid UTM EPSG codes (`32601–32660` or `32701–32760`), valid sensors (`SENTINEL_2`, `LANDSAT_89`, `LANDSAT_8`, `LANDSAT_9`, `LANDSAT_5`, `LANDSAT_7`), bounded Otsu rails (`-1.0 <= min < max <= 1.0`), and `0.0 <= water_density_threshold <= 1.0`.

#### Verified Production Configurations Across All 4 Continental Rivers (`rivers/*/config.yaml`)

| River & Datum Length | Regime Name | Station Span (km) | Confinement | Half-Width (m) | Closing Lon / Lat (m) | Bridge Width (m) | Max Island Area ($\text{m}^2$) | Max Braid Gap / Dist (m) | Macro Ceiling (m) |
| :--- | :--- | :---: | :---: | ---: | :---: | ---: | ---: | :---: | ---: |
| **Ganga** (`1,770.80 km`, UTM `32644/45`, `10-15..11-30`, Otsu `[-0.08, 0.15]`, Clr `10 m`) | Upper Ganga (Rishikesh–Narora) | `0–450` | `semi_confined` | 3,500 | 120 / 35 | 300 | $1.0\times 10^6$ | 600 / 1,200 | 1,000 |
| | Middle Ganga (Narora–Buxar) | `450–1,500` | `alluvial` | 4,500 | 180 / 40 | 600 | $1.5\times 10^6$ | 2,500 / 4,500 | 4,500 |
| | Bihar / Patna Mega-Braidplain | `1,500–1,650` | `braided` | 8,500 | 250 / 50 | 800 | $2.0\times 10^6$ | 5,000 / 8,000 | 4,000 |
| | Munger–Sultanganj Narrows | `1,650–1,765` | `semi_confined` | 4,500 | 250 / 50 | 800 | $1.0\times 10^6$ | 2,000 / 4,000 | 4,000 |
| | Kahalgaon / Sahibganj Braidplain | `1,765–1,930` | `braided` | 8,500 | 250 / 50 | 800 | $2.0\times 10^6$ | 5,000 / 8,000 | 4,000 |
| | Delta / Farakka | `1,930–2,200` | `alluvial` | 6,500 | 150 / 40 | 600 | $1.5\times 10^6$ | 1,200 / 2,500 | 2,500 |
| **Brahmaputra–Jamuna** (`938.72 km`, UTM `32645/46/47`, `12-01..02-15`, Otsu `[-0.20, 0.25]`, Clr `20 m`) | Upper Assam (Sadiya–Dibrugarh) | `0–160` | `braided` | 16,000 | 450 / 100 | 1,000 | $2.5\times 10^7$ | 10,000 / 15,000 | 10,000 |
| | Central Assam (Majuli–Tezpur) | `160–420` | `braided` | 22,000 | 600 / 150 | 1,500 | $5.0\times 10^7$ | 15,000 / 22,000 | 15,000 |
| | Guwahati Narrows | `420–490` | `semi_confined` | 6,000 | 250 / 60 | 800 | $5.0\times 10^6$ | 3,000 / 5,500 | 4,500 |
| | Lower Assam (Goalpara–Dhubri) | `490–640` | `braided` | 18,000 | 500 / 120 | 1,200 | $3.0\times 10^7$ | 12,000 / 18,000 | 12,000 |
| | Bangladesh Jamuna Braidplain | `640–960` | `braided` | 20,000 | 550 / 140 | 1,400 | $4.0\times 10^7$ | 14,000 / 20,000 | 14,000 |
| **Middle–Lower Yangtze** (`1,402.00 km`, UTM `32649/50/51`, `11-01..02-28`, Otsu `[-0.20, 0.25]`, Clr `20 m`) | Three Gorges Exit (Yichang–Zhicheng) | `0–120` | `semi_confined` | 3,500 | 200 / 50 | 600 | $1.5\times 10^7$ | 2,500 / 3,500 | 2,800 |
| | Upper & Lower Jingjiang | `120–480` | `alluvial` | 6,500 | 300 / 80 | 900 | $4.0\times 10^7$ | 4,500 / 6,000 | 5,000 |
| | Chenglingji–Wuhan–Jiujiang | `480–960` | `alluvial` | 7,500 | 350 / 90 | 1,000 | $6.0\times 10^7$ | 5,500 / 7,000 | 6,000 |
| | Lower Yangtze (Anqing–Zhenjiang) | `960–1,900` | `braided` | 9,500 | 450 / 110 | 1,200 | $1.2\times 10^8$ | 7,500 / 9,000 | 7,500 |
| **Ucayali–Upper Amazon** (`1,278.60 km`, South UTM `32718`, `06-15..10-15`, Otsu `[-0.20, 0.25]`, Clr `20 m`) | Atalaya–Masisea Foreland | `0–380` | `semi_confined` | 6,000 | 250 / 60 | 700 | $2.0\times 10^7$ | 3,500 / 5,500 | 4,500 |
| | Pucallpa–Contamana–Orellana | `380–1,000` | `alluvial` | 9,000 | 300 / 80 | 900 | $3.5\times 10^7$ | 4,500 / 8,500 | 7,000 |
| | Orellana–Requena–Nauta | `1,000–1,420` | `alluvial` | 9,000 | 300 / 80 | 950 | $4.0\times 10^7$ | 4,500 / 8,500 | 7,000 |
| | Nauta–Iquitos Anabranching | `1,420–1,800` | `braided` | 11,000 | 400 / 100 | 1,100 | $6.0\times 10^7$ | 6,500 / 10,000 | 8,500 |

---

## 3. Part 1 (Stages 1–3): Sentinel-2 & Landsat Acquisition and Water Classification

Google Earth Engine limits standard users to 150 EECU-hours per month unless granted an institutional Partner Tier grant. `RiverAnalysisTool` therefore uses open **Sentinel-2 L2A (10 m)** and **Landsat 8/9 C2 L2 (30 m)** backends natively across **Cloud STAC** (`nogee_stac`), **Direct Download** (`m2m_download` via Copernicus CDSE + USGS M2M), and **Local Imagery** (`local_tiles`), keeping the earlier GEE export scripts archived in `experiments/legacy/gee_comparison/` solely for benchmark comparison in Article 1.

### 3.1 Stage 1: STAC Streaming and Exact Nested UTM Grid Snap

`generate_corridor_tiles()` walks along the user's guide polyline in overlapping UTM chunks (`50–120 km` long, `6–10 km` overlap), pads by the local regime half-width plus `2,000.0 m`, and picks the midpoint UTM EPSG. `compute_snapped_utm_grid()` snaps bounding coordinates outward to exact multiples of `res_m` (`30.0 m` for DEM, `10.0 m` for optical). Because $30$ is divisible by $10$, each `30 m` elevation pixel nests over a $3 \times 3$ block of `10 m` optical pixels with **0.00 m grid phase shift**.

For each tile, `search_sentinel2_stac()` ([`scripts/nogee_pipeline/stage01_ingest_and_snap.py`](../../scripts/pipelines/nogee_pipeline/stage01_ingest_and_snap.py), [`src/river_analysis/_stac_ingest.py`](../../src/river_analysis/_stac_ingest.py)) queries AWS Earth Search (`sentinel-2-l2a`), discards broken legacy `sentinel-s2-l2a/` paths, ranks dates by scene coverage and low cloud cover, keeps the top `max_dates` (default `5`), and fetches **6 bands**: `("blue", "green", "red", "nir", "swir16", "scl")`. `_resample_alg_for_band()` strictly routes categorical mask/QA bands (`scl`, `qa_pixel`) to **`gdal.GRA_NearestNeighbour`** (`srcNodata=0`, `dstNodata=0`) and continuous optical reflectance bands to **`gdal.GRA_Bilinear`**. `harmonize_s2_reflectance()` inspects `earthsearch:boa_offset_applied` and `s2:processing_baseline >= 4.0` (`_extract_s2_scale_offset`) to subtract `-0.1` only when needed (eliminating double-subtraction), clipping valid pixels to `[0.0001, 1.0]`. Copernicus GLO-30 DEM tiles warp via `gdal.GRA_Bilinear` onto the `30 m` grid (`dstNodata = -9999.0`).

### 3.2 Stage 2: Quality Masking, Landsat Void Infill, and Indices

`apply_s2_quality_mask()` excludes **9 Sentinel-2 SCL classes** (`{0, 1, 2, 3, 7, 8, 9, 10, 11}` — nodata, saturated, dark shadows, cloud shadows, unclassified, clouds, cirrus, snow/ice), requires all 5 optical bands finite, enforces `green >= 0.02`, and takes the temporal median per pixel (`n_obs` valid count).

Whenever residual **corridor-clipped** Sentinel-2 gaps exceed `min_corridor_missing_pct = 0.5%` (configurable in `_stac_ingest.py`, `run_nogee_corridor.py`, and Tool `1.1`), `_infill_voids_planetary_computer_landsat()` queries Microsoft Planetary Computer (`landsat-c2-l2`, Landsat 8 & 9, cloud `< 40%`, `max_scenes = 2`), masks `QA_PIXEL` bits `{0..5}` (preserving Bit 7 `Water`), warps optical bands with `GRA_Bilinear` (`QA_PIXEL` with `GRA_NearestNeighbour`), scales $\rho = \text{clip}(0.0000275\cdot\text{DN} - 0.2, 0.0001, 1.0)$, applies optional **NASA HLS linear bandpass harmonization** (`hls_harmonize=True`, *Claverie et al., 2018*) to align OLI bands to Sentinel-2 MSI, and fills **only** `n_obs == 0` pixels. Stage 2 computes `MNDWI`, `NDWI`, `NDVI`, `BSI`, plus `AWEIsh` and `AWEInsh`.

### 3.3 Stage 3: Corridor-Seeded 256-Bin Otsu, Ensemble Consensus & Spatial Hysteresis

Global Otsu thresholds drift wildly when wet floodplains dominate a tile. `compute_seeded_otsu_masks()` ([`stage03_adaptive_otsu_and_terrain.py`](../../scripts/pipelines/nogee_pipeline/stage03_adaptive_otsu_and_terrain.py)) and `compute_water_seeded_otsu_mask()` ([`_stac_ingest.py`](../../src/river_analysis/_stac_ingest.py)) share one unified algorithm:
1. Forms a non-vegetated, low-SWIR base mask `(NDVI < 0.15) & (B11 < 0.18) & (n_obs > 0)` inside a corridor seed buffer (`12,000 m` where `max_hw >= 15,000 m`, else `4,000 m`), intersects with `MNDWI > 0.0` (fallback `-0.05` if $< 200$ pixels), and dilates via `distance_transform_edt` by `seed_radius_m` (`600 m` vs `250 m`).
2. Evaluates 256-bin Otsu (`otsu_threshold_256`) on `MNDWI[seed_mask]` and clamps $T_w$ within `rail_mndwi` from YAML (`[-0.08, 0.15]` Ganga; `[-0.20, 0.25]` Brahmaputra, Yangtze, Ucayali).
3. Applies **8-connected spatial hysteresis** (`scipy.ndimage.label` with a $3\times 3$ structure) wired to `water_index_method` (`is_ensemble_water_method()`):
   - In **`"MNDWI (Otsu)"`** mode: `water_core = (MNDWI > T_w) & (NDVI < 0.20) & valid`, `candidates = (MNDWI > max(rail_min, T_w - 0.05)) & (NDVI < 0.18) & (B11 < 0.20) & valid`.
   - In **`"Ensemble Consensus (MNDWI + AWEI + NDWI)"`** mode (default): combines MNDWI hysteresis with `AWEIsh` shadow veto and `NDWI` spectral agreement to suppress mountain/cloud shadow false positives.
   Retains every connected component of `candidates | water_core` touching at least one `water_core` pixel.
4. Writes the 10-band `Int16` mask GeoTIFF (`[MNDWI*1e4, NDVI*1e4, BSI*1e4, water, veg, bare, built, dw_bare, dw_label, n_obs]`) and 3-band `Float32` terrain GeoTIFF (`[elev_m, slope_deg, hand_m]`) computed via flow-conditioned **HAND** (`compute_relative_riverbed_relief`).

![Track 1 Zero-GEE vs Track 2 GEE Parity](../figures/doc_02_nogee_vs_gee_parity.png)

---

## 4. Steps 1–9: Metric-Projected Polygon-First Whole-Corridor Vector Engine

Vectorizing banklines independently per tile creates gaps across cloud pockets and jagged overlaps across $20\text{ km}$ braidbelts. [`scripts/extract_corridor_full_9step.py`](../../scripts/pipelines/extract_corridor_full_9step.py) (and [`src/river_analysis/_polygon_engine.py`](../../src/river_analysis/_polygon_engine.py) / [`extraction.py`](../../src/river_analysis/extraction.py)) avoids this by dissolving **every tile's Band 4 (`water`) polygon** inside a continuous metric workspace (`CorridorMetricCRS` — `metric_crs_mode="dynamic_utm"` default, supporting `"central_utm"`, `"corridor_tmerc"`, `"corridor_omerc"`, `"corridor_albers"`, or `"epsg:3857"`) before topology repair, splitting banks only at Step 6, preserving Step 3 large islands in `Annual_River_Polygons`, and exporting true metric areas/lengths (`compute_polygon_utm_area_m2` and `DynamicUTMTransformer`).

```mermaid
flowchart LR
    T["Tile Band 4 Masks"] --> S1["Step 1: Neg-Ctrl Zero, Sensor-Scaled Open, Vectorize >=15,000 m2, STRtree Dissolve (Metric CRS)"]
    S1 --> S2["Step 2: Adaptive Regime Corridor Clip (span >=300 m or area >=0.25 km2)"]
    S2 --> S3["Step 3: Per-Hole Regime Island Fill <= max_island_area_m2"]
    S3 --> S4B["Step 4b: Flow-Conditioned HAND Barrier (dZ >= 30 m, Opt-In)"]
    S4B --> S4["Step 4: Arc-Bounded Distributary Cut + Barrier-Aware Braid & Dam Weld"]
    S4 --> S5["Step 5: Adaptive Closing (Preserving Step 3 Islands in Polygons)"]
    S5 --> S6["Step 6: Width-Adaptive Voronoi Split -> Raw LB / RB / Centerline"]
    S6 --> S78["Steps 7-8: Wired trim_km Clip, Confluence (xi,eta<=0.18), Macro (rho<0.15), Gooseneck-Safe Momentum"]
    S78 --> S9["Step 9: DP/Chaikin Smooth, Uncapped Exterior Wet Snap & UTM QA Gate"]
```

### 4.1 Step-by-Step Mechanics

1. **Step 1 — Neg-Control Zeroing, Sensor-Scaled Opening & Metric Dissolve:** Rasterizes `negative_control_masks.geojson` in each tile's UTM grid (`water[excl > 0] = 0`), applies circular disk opening scaled via `compute_sensor_scaled_params(res_m)` (`kernel_radius=None` $\rightarrow$ `r=1` at $30\text{ m}$ Landsat, `r=2` at $10\text{ m}$ Sentinel-2), polygonizes components $\ge 15,000\text{ m}^2$, transforms to `CorridorMetricCRS` (`metric_crs_mode="dynamic_utm"`), dissolves across tile boundaries via STRtree connected components, and subtracts `excl_union`.
2. **Step 2 & `Diff1` — Adaptive Corridor Clip:** Buffers each `geomorphic_regimes` segment along `active_guide` by `corridor_half_width_m`, retains components with projected span $\ge 300.0\text{ m}$ **or** area $\ge 250,000.0\text{ m}^2$, and logs rejected off-channel lakes/ponds to `Diff1_Discarded_OffChannel_Ponds`.
3. **Step 3 & `Diff2` — Per-Hole Regime Sandbar Fill:** Maps each individual interior ring (`h_poly.centroid`) to ground km (`scale_ground = reference_ground_length_km / total_metric_km`) and fills interior holes $\le \text{max\_island\_area\_m2}$, exporting bars $\ge 5,000\text{ m}^2$ to `Diff2_Filled_Islands_and_Sandbars`. Mega-islands above the regime ceiling (`> max_island_area_m2`) remain preserved as genuine interior holes inside `Annual_River_Polygons` while passing an exterior-only hull internally to `split_banks_from_polygon`.
4. **Step 4b — Flow-Conditioned HAND Valley Barrier (Opt-In `use_dem_barrier=False`):** Under default `relief_mode="hand"` (`_terrain.py::compute_flow_conditioned_hand`, `stage03::compute_relative_riverbed_relief`), computes flow-conditioned **Height Above Nearest Drainage (HAND)** along the drainage network with divide penalties rather than raw Euclidean `cKDTree` differences (also keeping `"euclidean"` selectable), masks $\Delta Z \ge \text{barrier\_relief\_m}$ (`30.0 m`), carves out `Step2.buffer(30.0)` so bedrock gorges are never pinched, and uses width-adaptive flank offsets (`detect_valley_confinement(..., width_adaptive=True)`).
5. **Step 4 & `Diff3` — Arc-Bounded Distributary Slicing, Barrier-Aware Bridging & Dam Weld:** On non-braided reaches, `slice_distributary_mouths()` uses `STRtree` arc-length bounds (`<= max_branch_length_m`) to cut off-stem canal mouths (`<= 280 m` wide, divergence `>= 30°`) unless they reconverge or carry $\ge 1.0\text{ km}^2$ water. `bridge_channel_gaps()` runs barrier-aware 6-pass lateral braid bridging (`mountain_barrier` checked), longitudinal barrage bridging, and **Section 5 Generalized Mainstem Component Welding** across `<= 1,500 m` dam/barrage spillways (curing the Gezhouba Dam disconnection in `688540c`), with zero hardcoded Ganga fallbacks (`is_ganga_default` / `300_000 m` removed).
6. **Step 5 & `Diff4` — Adaptive Channel Belt Closing (No Hardcoded Caps):** Runs directional closing per reach without hardcoded `10,500 m` distance or `2 km²` island overrides (reading reach-configured `corridor_half_width_m` and `max_island_area_m2`), exports pruned lateral stubs ($\ge 500\text{ m}^2$) to `Diff4_Pruned_Lateral_Stubs`, and preserves Step 3 large islands inside `clean_poly` / `Annual_River_Polygons`.
7. **Step 6 — Width-Adaptive Medial-Axis Split:** Derives a Voronoi medial-axis centerline (`voronoi_step_m=None` auto-scales to `max(20.0, min(100.0, 0.25 * W_est))`) inside the exterior shell of `Step5_Pruned_Channel_Envelope` and splits its exterior ring into `Step6_Raw_Left_Bank`, `Step6_Raw_Right_Bank`, and `Step6_Raw_Centerline`.
8. **Steps 7 & 8 — Wired `trim_km` Clip & Gooseneck-Safe Loop Pruning:**
   - **Step 7:** Wires `trim_km` (`end_margin_m = max(100.0, trim_km * 1000.0)` clamped safely on short reaches), strips terminal J-hooks, and trims AOI end-caps cleanly (`trim_terminal_cross_channel_cap`).
   - **Step 8a (`Diff8`, `Step4c`):** `prune_dimensionless_confluence_loops()` severs tributary/canal pockets (`max_mouth_width_m = 1500.0 m`, $\xi, \eta \le 0.18$, disabled in `is_mountain_gorge`).
   - **Step 8b (`Diff6`):** `prune_macro_paleochannel_loops()` resects low-water excursions ($\rho_{\text{water}} < 0.15$) with $\ge 150\text{ m}$ opposite-bank clearance.
   - **Step 8c:** Runs `prune_hairpin_loops()`, `enforce_streamline_momentum_bankline(..., step1_water=s2_polys)` (protecting active gooseneck meander bends via `step1_water` / `guide_line` water-density checks), `prune_dry_tentacle_spikes()`, and `_tighten_mid_corridor_dry_bulges()` (synced between `src/` and `scripts/`).
9. **Step 9 — Smoothing, Uncapped Exterior Wet Snap & UTM QA Gate:** Applies sensor-scaled DP + 1×Chaikin (alluvial only), snaps via bounded transverse/wet-edge search (`snap_search_dist_m=None` — removing the legacy `40.0 m` cap) strictly to `best_poly.exterior` (preventing interior islands from pulling outer banks inward), routes around `negative_control_masks.geojson`, enforces `min_channel_clearance_m`, and runs `count_utm_tentacles()` in true UTM meters alongside `is_simple == True` and `cross_bank_intersections == 0`.

### 4.2 Exact 24-Layer Auditable FileGDB Schema (`extract_corridor_full_9step.py:13–29`)

| # | Exact Feature Class Name | Geometry | Audit Role |
| :-: | :--- | :---: | :--- |
| 1 | `Tile_Footprints_and_Otsu_Stats` | Polygon | Tile bounds, scene counts, raw/clamped Otsu thresholds, missing %, raw polygon counts |
| 2 | `Step1_Raw_Water_Polygons` | Polygon | STRtree-dissolved water ($\ge 15,000\text{ m}^2$) after neg-control zeroing & $r=2\text{ px}$ opening |
| 3 | `Step2_Reach_Span_Filtered` | Polygon | Active channel water (`span >= 300 m` or `area >= 0.25 km²`, interior holes intact) |
| 4 | `Diff1_Discarded_OffChannel_Ponds` | Polygon | Floodplain ponds, lakes, and disconnected wet pockets removed by Step 2 |
| 5 | `Step3_Solid_Bankfull_Polygons` | Polygon | Active water after regime-interpolated sandbar/island filling (`<= max_island_area_m2`) |
| 6 | `Diff2_Filled_Islands_and_Sandbars` | Polygon | Individual mid-channel bars filled in Step 3 (`5,000 m²` to `max_island_area_m2`) |
| 7 | `Step4b_Topographic_Barrier` | Polygon | Water-carved GLO-30 DEM valley confinement walls ($\Delta Z \ge 30\text{ m}$) |
| 8 | `Step4_Unified_Corridor_Envelope` | Polygon | Single dominant bridged whole-corridor channel polygon (with Dam Weld) |
| 9 | `Diff3_Corridor_Bridge_Connectors` | Polygon | Synthetic braid, barrage, and dam-weld connectors (`Connector_Type`, `Gap_Length_m`) |
| 10 | `Step5_Pruned_Channel_Envelope` | Polygon | Morphologically closed outer channel belt exterior polygon |
| 11 | `Diff4_Pruned_Lateral_Stubs` | Polygon | Lateral spurs removed between Step 4 and Step 5 (`area >= 500 m²`) |
| 12–14 | `Step6_Raw_Left_Bank`, `Step6_Raw_Right_Bank`, `Step6_Raw_Centerline` | Polyline | Raw exterior Left/Right banklines and Voronoi medial-axis centerline |
| 15–16 | `Diff8_Severed_Confluence_Loops_LB`, `Diff8_Severed_Confluence_Loops_RB` | Polyline | Severed Step 8a tributary/canal loops ($\xi, \eta \le 0.18$) |
| 17 | `Step4c_Identified_Canals_Tributaries` | Polygon | Enclosed polygons of severed Step 8a canals and tributaries |
| 18–19 | `Diff6_Snipped_Hairpin_Macro_Loops_LB`, `Diff6_Snipped_Hairpin_Macro_Loops_RB` | Polyline | Step 8b macro-paleochannel resections & Step 8c momentum/hairpin removals |
| 20–21 | `Step8_Pruned_Left_Bank`, `Step8_Pruned_Right_Bank` | Polyline | Topologically pruned banklines before Step 9 smoothing & wet snapping |
| 22–24 | `Step9_Final_Smoothed_LB`, `Step9_Final_Smoothed_RB`, `Step9_Final_Smoothed_Centerline` | Polyline | **Final QA-certified Left/Right banklines and centerline** (`Length_UTM_km`, `Is_Simple`, `N_Tentacles`, `WaterEdge_P50_m`/`P90_m`) |

---

## 5. Parts 2 & 3: Change, Morphometrics, Regimes, Forecasting & Reporting

Tools `2.1`–`2.4` (Part 2) and Tools `3.1`–`3.2` (Part 3) execute cleanly on multi-year banklines produced directly by Part 1 (`Tool 1.1`), with 100% algorithmic parity across `RiverAnalysisTools.pyt`, `scripts/`, and `src/river_analysis/`.

### 5.1 Part 2 Tools 2.1 & 2.2: DSAS Bank Change & Custom Period Rates (`change.py`)

- **Tool 2.1 (`analyze_bank_change`) & Tool 2.2 (`calculate_custom_period_change`):** Automatically detect `EPSG:3857` Web Mercator inputs via `reproject_layers_if_web_mercator()` and reproject internally to local UTM via `DynamicUTMTransformer` (`Scale_Correction_k = 1.0`, zero $\sec\phi$ inflation), check bank orientation (`auto_orient_banks=True` via `enforce_upstream_to_downstream_banks`), and pair slightly offset L/R single-bank dates (`pair_complementary_bank_dates(tolerance_days=30)`) while preserving true repeat sub-annual L+R surveys and full `datetime.date` fractional years (`(d - d_0).days / 365.25`). Measure contemporary same-year channel width $\bar{W}$ and $W_{p95}$ with scale-free dimensionless multipliers (`offset_w_mult=1.35`, `baseline_smooth_w_mult=4.0`, `length_w_p95_mult=1.45`, `length_margin_w_mult=0.50`, `transect_smooth_w_mult=15.0` — zero hardcoded `1500/4000/15000 m` floors), smooth via `smooth_polyline_gaussian` (`smooth_polyline_paek` kept as alias), cast orthogonal transects every `transect_spacing` (including `'auto'`), prune crossings via greedy max-degree graph pruning (`0` crossings), disambiguate omega-bend multi-hits deterministically (`multi_hit_policy="continuity"` via `disambiguate_bank_hits`), and compute `Station_m`, `Mean_Uncy_m`, `NBM`, `EPR`, `LRR` (`R²`), `WLR` (`R²`, fixed `WLR_SE` in `m/yr` via `s2_w = ss_res_w / (n_pts - 2)`), plus Tool 2.2 `LoD_<period>_{L,R}_m`.

### 5.2 Part 2 Tool 2.3: 29 Scale-Invariant Planform Morphometrics (`morphometrics.py`, `BanklineMorphometrics.py`)

Using `pivot_table(..., aggfunc="first")` + `disambiguate_bank_hits("continuity")`, `pair_complementary_bank_dates`, and full fractional years, `compute_morphometrics()` computes centerline position $C(s,t) = \frac{1}{2}(d_L + d_R)$ and width $W(s,t) = |d_L - d_R|$ across all 29 canonical `MORPHOMETRIC_FIELDS` (plus `Normal_Width_m`):
1. **Kinematics & Trends:** `C_curr_m`, `W_curr_m` (plus perpendicular `Normal_Width_m`), `Vel_C_m_yr`, `Accel_C_m_yr2` (suppressed to `NaN`/`None` when `< 3` epochs), `Vel_W_m_yr`, `Disp_Volatility` (velocity volatility `std(dC/dt)`), `Historical_LRR_R2` & `WLR_C_R2` (suppressed to `NaN`/`None` when `< 3` epochs), `WLR_C_m_yr` (using $\sigma_C = \frac{1}{2}\sqrt{\sigma_L^2+\sigma_R^2}$).
2. **Arc-Length/Spline Curvature & Hickin–Nanson Ratio:** `Curv_Center_1_m`, `Curv_LB_1_m`, `Curv_RB_1_m` (computed on uniform arc-length spline windows `curvature_smooth_window_w=1.0`), `Radius_Rc_m`, `Hickin_Rc_W` (`max_rc_w_cap=50.0`, zero hardcoded `10 m` floor).
3. **Width-Scaled Advective Lags & Gradient:** `Curv_Lag_Up1..5` interpolated at arc-length multiples `lag_w_multiples=(0.5, 1.0, 2.0, 3.0, 5.0) * W_mean`, `Curv_Grad` in physical $\text{m}^{-2}$ ($\partial\kappa/\partial s$).
4. **Arc-Length Sinuosity & Bend Phase:** `Sinuosity_Local` (`sinuosity_window_w=10.0`), `Deflect_Angle_deg`, `Bend_Rel_Pos` (`min_bend_arc_w=0.5`, `min_bend_curv_w=0.01`).
5. **Normalized Width & Lateral Shift Asymmetry:** `Norm_Width`, `Asymmetry_Ratio` (`(delta_l + delta_r) / (|delta_l| + |delta_r| + 1e-3)`).
6. **Arc-Length Cutoff Proximity:** `Neck_Dist_m` (`neck_min_arc_w=4.0 * W_mean`, removing `|i-j| > 15`), `Neck_Width_Ratio`.
7. **Spatial Variability & Geodetic Factor:** `Spatial_Var_Disp` (`spatial_var_window_w=5.0 * W_mean`), `Scale_Correction_k` (`1.0` after automatic UTM reprojection).

### 5.3 Part 2 Tool 2.4: Physical-LoD Fluvial Regimes & Normalized Hazards (`dynamics.py`, `ChannelDynamicsCalculator.py`)

Replaces sample-dependent `0.25 * std(NBM)` with physical **Level of Detection** (`LoD = hypot(uncy_1, uncy_2)`, fallback configurable in `dynamics_config`), normalizes bank-motion degrees (`Slight`, `Moderate`, `High`), regime thresholds (`classify_fluvial_regime()`), and hazard acceleration points (`classify_stability_hazard()`) dynamically by local $\bar{W}$ and $\Delta t$ (zero hardcoded `15/20/25 m` or `0.00015` Ganga constants), excludes active channel narrowing (`width_change < 0`) from positive erosion-hazard points, renames `"Symmetrical Channel Narrowing / Constriction"`, and syncs standalone `period_mode` parsing (`consecutive`, `recent`, `custom`, `all`) across `src/` and `scripts/`.

### 5.4 Part 3 Tools 3.1 & 3.2: Strictly Causal Forecasting (`forecasting.py`) and Zero-Mock Reporting (`reporting.py`)

- **Strictly Causal Coupled $C \pm W/2$ Forecasting (`forecast_migration`):** `build_training_matrix` defaults to **`strict_causal_features=True`**, recomputing all `21` `MORPH_FIELDS` strictly from $\{t \le t_1\}$, appends **`Has_Prior_Vel`** (`32` total features), skips `idx1 == 0` when `len(years) >= 4` (`include_initial_zero_vel=False`), applies `sample_weight_mode="inverse_dt_overlap"`, and parameterizes width in log-ratio space (`use_log_width=True`) with scale-relative floor `min_width_m=None` (`max(1.0, min_width_ratio * P05(W))`, `min_width_ratio=0.10`, zero hardcoded `100.0 m` floor). Benchmarks **6 default models** (`Persistence`, `RidgeCV`, `RandomForest`, `HistGBR`, `KinematicKalmanFilter` initialized at `k=2` with per-epoch `DSAS_uncy^2`, and `MLP` wrapped in `TransformedTargetRegressor(StandardScaler())`) using bilateral Left+Right bank errors, `Modified_Hausdorff_m`, and `Polygon_IoU`, plus **Spatio-Temporal Blocked CV** (`run_spatiotemporal_cv`, `spatial_cv_folds=5`, `spatial_buffer_transects=5`). Generates multi-horizon geometries, **Conformalized Quantile Regression (`uncertainty_method="cqr"`)** anisotropic setback corridors (with `"ekf_hybrid"` and unclipped diffusive `"empirical"` options — zero `13.2 yr` freeze), and scale-relative 3-tier risk zones (`MultiTier_Risk_Zoning_<max_horizon>`).
- **Zero-Mock Dynamic Reporting (`generate_summary_statistics`, `generate_insight_plots`):** Dynamically discovers all epoch/period columns, exports 5 schema-clean summary tables (reconstructing Table 4 metrics from saved layers when `forecast_result is None`, fixing Table 5 row schemas, and reporting `Uncapped_Share_Pct` on censored fields) and 8 genuine 300-DPI PNG charts (with zero `np.random` or hardcoded literals anywhere in `src/` or `scripts/`, rendering honest `"Data Unavailable"` panels when omitted).

---

## 6. Version 1 (Beta) Parameter & Code-Behavior Ledger

| Parameter / Component | Location | Version 1 (Beta) Behavior | Status |
| :--- | :--- | :--- | :--- |
| `corridor_half_width_m`, `max_braid_gap_m`, `max_braid_dist_from_guide_m`, `macro_loop_departure_ceiling_m`, `closing_longitudinal/lateral_m`, `max_island_area_m2`, `bridge_width_m`, `confinement_type` | `rivers/*/config.yaml`, `_polygon_engine.py`, `extract_corridor_full_9step.py` | Regime-interpolated dynamically along centerline; `10.5 km` and `2 km²` hardcoded caps removed | **Active & Hardened** |
| `metric_crs_mode`, `kernel_radius`, `voronoi_step_m`, `snap_search_dist_m` | `extraction.py`, `_polygon_engine.py`, `RiverAnalysisTools.pyt` (`1.1`) | `dynamic_utm` continuous metric workspace; sensor-scaled `r` (`1` at 30 m, `2` at 10 m); width-adaptive Voronoi; uncapped `best_poly.exterior` snap | **Active in V1 Beta** |
| `trim_km`, `water_index_method`, `hls_harmonize`, `min_corridor_missing_pct` | `extraction.py`, `_stac_ingest.py`, `stage01..03`, Tool `1.1` | Wired end-to-end (`trim_km`, MNDWI vs Ensemble Consensus, HLS OLI→S2 bandpass, `>=0.5%` corridor void gate) | **Active in V1 Beta** |
| `use_dem_barrier`, `relief_mode`, `barrier_relief_m` | `_terrain.py`, `extraction.py`, Tool `1.1` | Opt-in (`False` default); `relief_mode="hand"` flow-conditioned HAND with width-adaptive flank confinement | **Active in V1 Beta** |
| `offset_w_mult`, `baseline_smooth_w_mult`, `length_w_p95_mult`, `transect_smooth_w_mult`, `multi_hit_policy`, `epoch_pair_tolerance_days` | `change.py`, `morphometrics.py`, `scripts/`, Tools `2.1`–`2.3` | Scale-free $\bar{W}$-multipliers (zero `1500/4000/15000 m` floors), `continuity` omega policy, `30 d` L/R pairing, `EPSG:3857 → UTM` auto-reprojection | **Active in V1 Beta** |
| `curvature_smooth_window_w`, `lag_w_multiples`, `sinuosity_window_w`, `neck_min_arc_w`, `dynamics_config` | `morphometrics.py`, `dynamics.py`, Tools `2.3`–`2.4` | Arc-length/spline curvature, $\bar{W}$-scaled lags & neck separation, physical `LoD = hypot(u1, u2)` & dimensionless regime/hazard config | **Active in V1 Beta** |
| `strict_causal_features`, `min_width_m` / `min_width_ratio`, `use_log_width`, `uncertainty_method`, `spatial_cv_folds`, `sample_weight_mode` | `forecasting.py`, `pipeline.py`, `cli.py`, Tool `3.1` | Causal default (`True`), `0.10 * P05` log-width, split-conformal `cqr` growing horizons, 5-fold buffered Spatial-Block CV, `inverse_dt_overlap` | **Active in V1 Beta** |

---

## 7. Verified Empirical Benchmarks and Test Coverage

![Cross-Continental Bankline Extraction Benchmark](../figures/doc_01_continental_4river_overview.png)

### 7.1 Cross-Continental Bankline Extraction Results

| River & Track (Year) | Configured Datum (UTM km) | Tiles / Source | Step 1 Raw Water ($\text{km}^2$) | Step 2 Active Water ($\text{km}^2$) | Step 5 Belt Area ($\text{km}^2$) | LB / RB Length (UTM km) | Wet-Edge P50 LB / RB (m) | Wet-Edge P90 LB / RB (m) | $\le 50\text{ m}$ LB / RB (%) | Min Clear (m) | Tentacles / Crossings / NegCtrl |
| :--- | :---: | :---: | ---: | ---: | ---: | :---: | :---: | :---: | :---: | ---: | :---: |
| **Ganga (2020 GEE N-Tile)** | `1,770.80` | 17 GEE Tiles | — | — | — | `1,985.68 / 1,912.89` | — | — | — | `32.48` | **`0 / 0 / 0`** |
| **Ganga (2022 GEE Golden)** | `1,770.80` | 4-Seg Splice | — | — | — | `2,087.87 / 2,004.45` | — | — | — | `41.55` | **`0 / 0 / 0`** |
| **Brahmaputra (2022 No-GEE 9-Step)** | `938.72` | 22 (`50x6 km`) | `3,522.68` | `3,036.06` | `9,486.98` | `1,180.19 / 1,204.89` | `13.24 / 12.90` | `165.94 / 166.68` | `76.75 / 76.72` | `346.23` | **`0 / 0 / 0`** |
| **Brahmaputra (2022 GEE 9-Step)** | `938.72` | 7 GEE Tiles | `3,558.20` | `2,982.02` | `9,432.26` | `1,197.77 / 1,208.55` | `13.48 / 13.39` | `210.09 / 170.97` | `74.36 / 76.12` | `513.15` | **`0 / 0 / 0`** |
| **Brahmaputra (2024 GEE N-Tile)** | `938.72` | 7 GEE Tiles | — | — | — | `1,108.90 / 1,159.01` | — | — | — | `571.79` | **`0 / 0 / 0`** |
| **Yangtze (2022 No-GEE 9-Step, `688540c`)** | `1,402.00` | 27 (`60x6 km`) | `7,195.58` | `3,644.12` | `5,420.11` | `1,745.85 / 1,597.17` | `12.11 / 12.30` | `95.22 / 79.12` | `85.34 / 86.79` | `278.16` | **`0 / 0 / 0`** |
| **Ucayali (2022 No-GEE 9-Step)** | `1,278.60` | 24 (`60x6 km`) | `1,835.09` | `1,588.23` | `2,419.03` | `1,764.67 / 1,737.41` | `11.57 / 11.71` | `21.85 / 22.94` | `93.70 / 92.45` | `69.77` | **`0 / 0 / 0`** |

![Fixed-Datum Multi-Epoch Migration Comparison](../figures/doc_03_multi_epoch_migration_comparison.png)

![Ghaghra Ayodhya ML Forecasting Benchmarks](../figures/doc_04_ml_benchmark_and_scaling.png)

### 7.2 Version 1 (Beta) Strict-Causal Ghaghra ML Benchmark & Verification (`c51e51b`)

Regenerated verbatim in [`docs/benchmarks/benchmark_model_comparison.csv`](../benchmarks/benchmark_model_comparison.csv) (`strict_causal_features=True`, `44,088` rows, `use_log_width=True`, `inverse_dt_overlap`, bilateral L+R evaluation):
- **`Random Forest`:** `C_RMSE = 447.62 m`, `C_R2 = 0.6851`, `W_RMSE = 946.76 m`, `HD = 1,525.79 m`, `MHD = 464.93 m`, `IoU = 0.4639`
- **`HistGBR` (Default):** `C_RMSE = 453.68 m`, `C_R2 = 0.6765`, `W_RMSE = 905.87 m` (`W_R2 = 0.4350`, best width), `Bankline_Mean_Error = 522.29 m`, `MHD = 454.59 m`, `IoU = 0.4793`, Spatial-Block CV = `651.03 m`, CQR 95% empirical coverage = `95.01%` (`2030/2040/2050` Buf95 `1509.7 -> 1586.3 -> 1724.4 m`).
- **`Ridge Regression`:** `C_RMSE = 455.89 m`, `C_R2 = 0.6734`; **`MLP`:** `C_RMSE = 487.01 m`, `C_R2 = 0.6272`; **`Kinematic Kalman Filter`:** `C_RMSE = 516.68 m`, `C_R2 = 0.5804` (`IoU = 0.4953`); **`Persistence`:** `C_RMSE = 931.73 m`, `C_R2 = -0.3643`.

### 7.3 Automated Test Verification on `padawan`

- **Active Version 1 Pytest Suite (`tests/test_*.py`):** All active library, parity, metadata, config, CRS, STAC, and extraction suites pass on `padawan` (including `test_v1_complementary_bank_epoch_pairing_and_subannual_preservation`, `test_toolbox_metadata_and_validation.py` across `108` `.pyt` params, `test_pylib_vs_toolbox_parity.py`, `test_pylib_zero_arcpy.py`, `test_nogee_pipeline.py`, `test_brahmaputra_static_datum.py`, `test_utils_config.py`, and `test_utils_crs.py`).

---

## 8. Version 1 (Beta) Defect Resolution & Documented Physical Scope

Every algorithmic, radiometric, geodetic, statistical, and ML defect surfaced during peer-review auditing has been **resolved and verified in Version 1 (Beta)** (`ADR-015`, `ADR-016`):

| ID | Audited Defect / Gap | Version 1 (Beta) Resolution | Before vs. After Proof |
| :-: | :--- | :--- | :--- |
| `D1`–`D4` | Dead/unwired `water_index_method`, `trim_km`, `hls_harmonize`, `kernel_radius`, `>2%` tile void threshold, pre-2016 Landsat scaling | **Resolved in V1 Beta:** All flags wired across `_stac_ingest.py`, `extraction.py`, `stage01..03`, and Tool `1.1`; `GRA_Bilinear` optical vs `GRA_NearestNeighbour` QA; `>=0.5%` corridor void gate | `trim_km=5` delta `0.0 -> 7.58 km`; `30 m` kernel `r=1`; STAC `water_index_method` wired |
| `D5` | Steps 1–9 executed in `EPSG:3857` Web Mercator ($\sec\phi$ inflation) | **Resolved in V1 Beta:** Part 1 executes in `CorridorMetricCRS` (`dynamic_utm`); Part 2 auto-reprojects `EPSG:3857 -> UTM` | Area bias `26.15%/35.88% -> 0.0%` (Part 1); `45°N` `+41.72% -> 0.0%` (Part 2) |
| `D6` | Gezhouba Dam upstream gorge disconnect & Step 4b raw Euclidean DEM barrier | **Resolved in V1 Beta:** `<= 1,500 m` dam weld + flow-conditioned **HAND** (`relief_mode="hand"`) + width-adaptive flank check | Yangtze HAND barrier `2,120.68 km²`, Step 5 `50.06 km²` |
| `D7` | `40 m` snap cap, `10.5 km` / `2 km²` Step 5 caps, `Polygon(exterior)` island erasure | **Resolved in V1 Beta:** Hardcoded caps removed; exterior-only transverse snap (`snap_search_dist_m=None`); Step 3 islands preserved in polygons | `120 m` snap gap `120.0 -> 0.0 m`; Brahmaputra P90 `198.69 -> 123.51 m` |
| `D8`–`D10` | Part 2 `WLR_SE`, `Asymmetry_Ratio`, `<3` epoch `Accel_C`/`LRR_R2`, fractional dates, `1500/4000/15000 m` floors, `0.25*std(NBM)`, omega divergence | **Resolved in V1 Beta:** Exact `WLR_SE` (`m/yr`), lateral-shift `Asymmetry_Ratio`, `NaN` suppression, `pair_complementary_bank_dates(30 d)`, $\bar{W}$-multipliers, physical `LoD`, `continuity` policy | Frac EPR bias `33.38% -> 0.0%`; Omega diff `147.01 -> 0.0 m`; `40 m` bend `0 -> 86` transects; narrowing hazard `37.5% -> 9.8%` |
| `D11`–`D14` | Default `strict_causal_features=False`, `100 m` floor, `1.30` horizon freeze, no spatial CV, `scripts/` mocks | **Resolved in V1 Beta:** Causal default (`True`), `use_log_width=True`, `min_width_ratio=0.10`, `CQR` (`95.01%` cov), 5-fold Spatial-Block CV, zero mocks anywhere | `40 m` width `+150% -> 0.0%`; Ghaghra `2040->2050` delta `0 -> +138.1 m`; Spatial CV `651.03 m` |

### Inherent Physical & Modeling Scope (Documented Assumptions)
- **Optical Cloud Continuity:** Tool `1.1` fuses Sentinel-2 L2A (`10 m`) with Planetary Computer / USGS Landsat 8–9 (`30 m`) for cloud voids (`>= 0.5%` corridor missingness); persistently 100%-clouded monsoon peaks cannot be penetrated optically without user-supplied clear local tiles.
- **Stage Variability in Low-Flow Composites:** Without external gauge stage $Q(t)$ normalization, seasonal bare-bar emergence modulates apparent low-flow wetted width (`Vel_W_m_yr`) across epochs.
- **Channel-Belt Medial Axis & 1D Continuous Migration:** `Annual_Centerlines` traces the outer channel-belt medial axis rather than an in-channel bathymetric thalweg, and Tool `3.1` forecasts **continuous lateral migration prior to topological bifurcation** along static non-crossing transect rays (it does not excise discontinuous oxbow neck cut-offs or model 2D avulsions).
- **Optional DEM Surface Sensitivity & Heuristic Regimes:** When `use_dem_barrier=True`, Copernicus GLO-30 is a DSM (users seeking canopy-free relief in tall tropical forests may pass a bare-earth DEM such as FABDEM via `dem_path`). Tool `2.4` regime labels and stability hazard scores represent physically normalized exploratory geomorphic diagnostics rather than calibrated geotechnical failure probabilities.

---

## 9. Scientific Defensibility Audits, Before/After Proofs & Case-Study Gallery

Full line-anchored peer-review audits, Before vs. After proofs, and cross-continental empirical step-by-step case studies are archived in [`docs/audit/`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md):

| Audit Document | Coverage |
| :--- | :--- |
| [`MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md) | Independent Peer-Reviewer #2 scorecard (92 DOI entries verified), test-contract guardrails, and Version 1 (Beta) resolution & Before/After proof matrix |
| [`AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md) | Part 1 (`Tool 1.1`) STAC radiometry, Otsu seeding, HAND terrain, metric CRS & Steps 1–9 audit (Verified Fixed in V1) |
| [`AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md) | Part 2 (`Tools 2.1`–`2.4`) DSAS uncertainty, 29 morphometric fields, scale-invariance & physical LoD regime audit (Verified Fixed in V1) |
| [`AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md) | Part 3 (`Tools 3.1`–`3.2`) causal ML, Kalman filter, CQR conformal uncertainty, spatial CV & reporting audit (Verified Fixed in V1) |
| [`EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md`](./audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md) | Quantitative good/challenging/edge case-study atlas across Brahmaputra, Yangtze, Ucayali & Yamuna `sample_data/` |

### Version 1 (Beta) Before vs. After Proof & Case-Study Figure Gallery

- ![Version 1 Part 1 Extraction Before vs. After](../figures/audit/v1_before_after_part1_extraction.png)
- ![Version 1 Part 2 Morphometrics Before vs. After](../figures/audit/v1_before_after_part2_morphometrics.png)
- ![Version 1 Part 3 Forecasting Before vs. After](../figures/audit/v1_before_after_part3_forecasting.png)
- ![Version 1 Ghaghra Strict-Causal Benchmark & Scaling](../figures/audit/v1_before_after_ghaghra_ml_and_scaling.png)
- ![Steps 1–2: Floodplain Pond Rejection vs. Edge Pockets](../figures/audit/audit_fig01_step1_step2_ponds_good_vs_edge.png)
- ![Steps 3–4: Majuli Mega-Islands, Bridges & Gezhouba Dam Weld](../figures/audit/audit_fig02_step3_step4_islands_bridges_dam_weld.png)
- ![Steps 5–8: Wuhan Confluence Resection & Ucayali Loop Pruning](../figures/audit/audit_fig03_step5_step6_step8_loop_pruning.png)
- ![Step 9: Wet-Edge Alignment & Dual-Track Divergence](../figures/audit/audit_fig04_step9_wet_edge_good_vs_bad.png)
- ![Parts 2–3: Non-Crossing Transects, Regimes & Coupled Forecasting (`sample_data/`)](../figures/audit/audit_fig05_part2_part3_transects_regimes_forecast.png)
