# RiverAnalysisTool Technical Reference (Version 1.1 — 3-Part Architecture)

**Purpose:** End-to-end engineering reference for the RiverAnalysisTool codebase, audited directly against [`src/river_analysis/`](../src/river_analysis/__init__.py), [`RiverAnalysisTools.pyt`](../RiverAnalysisTools.pyt), [`scripts/`](../scripts/extract_corridor_full_9step.py), [`rivers/*/config.yaml`](../rivers/ganga/config.yaml), and executed benchmark outputs.  
**Audience:** Researchers preparing the software and case-study manuscripts, and engineers extending the extraction, morphodynamic, or forecasting pipelines.

---

## 1. Context and System Architecture

Continental-scale river mapping fails when it treats water extraction as a purely local pixel problem. Across $1,000\text{–}1,800\text{ km}$ corridors, a threshold that separates turbid channels from sandbars in a braided lowland reach pulls adjacent farmland, mountain shadows, or aquaculture ponds into the mask 200 km upstream or downstream. At the same time, extracting banklines independently on individual tiles introduces seam discontinuities across clouds, while forecasting left and right banks as separate 1D series lets predicted banks cross each other.

`RiverAnalysisTool` is organized into **3 sequential Parts (7 Tools)** mapped onto two research articles:

1. **Part 1 — Bankline, Polygon & Centerline Extraction (Tool `1.1`) → *Article 1*:**  
   Starting directly from a user-supplied guide polyline, target year(s), **Sentinel-2 L2A (10 m)** and/or **Landsat 8/9 C2 L2 (30 m)** imagery (acquired via Cloud STAC, Direct CDSE/USGS M2M Download, or a Local Folder), and tunable hyperparameters (with Copernicus GLO-30 DEM available as an optional valley-wall barrier off by default), the **9-Step Polygon-First Vector Engine** (`_polygon_engine.py` / `extract_corridor_full_9step.py`) dissolves all tile masks in polygon space (`Steps 1–5`), splits Left and Right banks via Voronoi medial axes (`Step 6`), prunes off-channel loops (`Steps 7–8`), and outputs clean annual **River Polygons, Left Banks, Right Banks, and Centerlines** (`Step 9`), alongside optional 24-layer diagnostic inspection layers.
2. **Part 2 — Historical Change & Morphometric Analysis (Tools `2.1`–`2.4`) → *Article 2, First Half*:**  
   Part 1's multi-year Left and Right banklines feed directly into Tool `2.1` (`RiverBankChangeAnalysis`), which constructs an envelope-based right-bank baseline, casts strictly non-crossing orthogonal transects, computes DSAS rates (`NBM`, `EPR`, `LRR`, `WLR`) and annual channel widths, evaluates historical event brackets (`Tool 2.2`), derives 29 planform morphometrics (`Tool 2.3`), and classifies 14 fluvial regimes & stability hazards (`Tool 2.4`).
3. **Part 3 — Channel Migration Forecasting & Reporting (Tools `3.1`–`3.2`) → *Article 2, Second Half*:**  
   Tool `3.1` (`RiverMigrationForecaster`) benchmarks coupled Centerline + Width ($C \pm W/2$) ML & Kalman-Filter models (`0` bank inversions) with dynamic 95% CI corridors and 3-tier hazard zones, while Tool `3.2` (`RiverSummaryStatistics`) exports 5 summary tables and 8 300-DPI diagnostic figures.

### Dual-Interface Synchronization

Version 1.1 delivers exact computational parity across two interfaces:

- **Open-Source Python Library & CLI (`river_analysis` v1.1.0):** Installed from [`pyproject.toml`](../pyproject.toml) with **zero `arcpy` imports** (verified by AST scan across all 18 modules in `src/river_analysis/`). Uses GDAL/OGR, Shapely, PyProj, NumPy, SciPy, Pandas, and scikit-learn, reading and writing `.gpkg`, `.gdb`, `.shp`, and `.geojson`. Exposed via Python API and the `river-analysis` Click CLI ([`src/river_analysis/cli.py`](../src/river_analysis/cli.py)).
- **ArcGIS Pro Python Toolbox ([`RiverAnalysisTools.pyt`](../RiverAnalysisTools.pyt)):** Organizes 7 geoprocessing tools into 3 Parts (`Part 1` [`1.1`], `Part 2` [`2.1`–`2.4`], `Part 3` [`3.1`–`3.2`]), exposes `GPStringHidden` credential fields for CDSE/USGS/Planetary Computer, synchronizes all parameter help records across 8 `.pyt.xml` files ([`scripts/update_toolbox_metadata.py`](../scripts/update_toolbox_metadata.py)), and delegates execution to `river_analysis` (also runnable headlessly via [`scripts/run_toolbox_cli.py`](../scripts/run_toolbox_cli.py)).

![3-Part / 7-Tool Architecture & 2-Article Map](./figures/doc_00_3part_2article_architecture.png)

> [!NOTE]
> *Retired / Archived Prototypes:* Earlier exploratory prototypes that reconstructed centerlines automatically from ESA WorldCover 2021 (Stage 0) or exported imagery via Google Earth Engine were archived to [`experiments/legacy/`](../experiments/legacy/stage0_worldcover_datum/generate_river_static_datum.py) in V1.1 (`ADR-014`). Pre-generated guide polylines under `rivers/*/centerline/*_centerline_wgs84.geojson` remain preserved strictly as sample user-supplied inputs.

---

## 2. Part 1 Input Geometry & Declarative Multi-Regime Config (`_tiling.py`, `config.py`)

In standard runs, the user supplies a single projected polyline (`in_guide_polyline`) plus a uniform `buffer_km` half-width (`10.0 km` default) and flow orientation is verified via Copernicus GLO-30 elevation slope (`enforce_upstream_to_downstream` in [`crs.py`](../src/river_analysis/crs.py)) or polyline vertex order. For `1,000+ km` continental corridors spanning distinct geomorphic zones, users can optionally pass a YAML file (`river_config_yaml`). `generate_corridor_tiles()` in [`src/river_analysis/_tiling.py`](../src/river_analysis/_tiling.py) and [`scripts/utils_corridor.py`](../scripts/utils_corridor.py) slices any guide polyline into overlapping UTM-aligned corridor chunks (`50–120 km` long, `6–10 km` overlap).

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

Google Earth Engine limits standard users to 150 EECU-hours per month unless granted an institutional Partner Tier grant ([`docs/GEE_PARTNER_TIER_APPLICATION.md`](./GEE_PARTNER_TIER_APPLICATION.md)). `RiverAnalysisTool` therefore uses open **Sentinel-2 L2A (10 m)** and **Landsat 8/9 C2 L2 (30 m)** backends natively across **Cloud STAC** (`nogee_stac`), **Direct Download** (`m2m_download` via Copernicus CDSE + USGS M2M), and **Local Imagery** (`local_tiles`), keeping the earlier GEE export scripts archived in `experiments/legacy/gee_comparison/` solely for benchmark comparison in Article 1.

### 3.1 Stage 1: STAC Streaming and Exact Nested UTM Grid Snap

`generate_corridor_tiles()` walks along the user's guide polyline in overlapping UTM chunks (`50–120 km` long, `6–10 km` overlap), pads by the local regime half-width plus `2,000.0 m`, and picks the midpoint UTM EPSG. `compute_snapped_utm_grid()` snaps bounding coordinates outward to exact multiples of `res_m` (`30.0 m` for DEM, `10.0 m` for optical). Because $30$ is divisible by $10$, each `30 m` elevation pixel nests over a $3 \times 3$ block of `10 m` optical pixels with **0.00 m grid phase shift**.

For each tile, `search_sentinel2_stac()` ([`scripts/nogee_pipeline/stage01_ingest_and_snap.py`](../scripts/nogee_pipeline/stage01_ingest_and_snap.py), [`src/river_analysis/_stac_ingest.py`](../src/river_analysis/_stac_ingest.py)) queries AWS Earth Search (`sentinel-2-l2a`), discards broken legacy `sentinel-s2-l2a/` paths, ranks dates by scene coverage and low cloud cover, keeps the top `max_dates` (default `5`), and fetches **6 bands**: `("blue", "green", "red", "nir", "swir16", "scl")`. Warping uses **`gdal.GRA_NearestNeighbour`** (`srcNodata=0`, `dstNodata=0`) rather than bilinear interpolation so zero-value tile borders never bleed into reflectance DNs before radiometric scaling. `harmonize_s2_reflectance()` inspects `earthsearch:boa_offset_applied` and `s2:processing_baseline >= 4.0` to subtract `-0.1` only when needed, clipping valid pixels to `[0.0001, 1.0]`. Copernicus GLO-30 DEM tiles warp via `gdal.GRA_Bilinear` onto the `30 m` grid (`dstNodata = -9999.0`).

### 3.2 Stage 2: Quality Masking, Landsat Void Infill, and Indices

`apply_s2_quality_mask()` excludes **9 Sentinel-2 SCL classes** (`{0, 1, 2, 3, 7, 8, 9, 10, 11}` — nodata, saturated, dark shadows, cloud shadows, unclassified, clouds, cirrus, snow/ice), requires all 5 optical bands finite, enforces `green >= 0.02`, and takes the temporal median per pixel (`n_obs` valid count).

Whenever residual Sentinel-2 gaps exceed `min_missing_pct = 2.0%` (`run_nogee_corridor.py`), `_infill_voids_planetary_computer_landsat()` queries Microsoft Planetary Computer (`landsat-c2-l2`, Landsat 8 & 9, cloud `< 40%`, `max_scenes = 2`), masks `QA_PIXEL` bits `{0..5}`, scales $\rho = \text{clip}(0.0000275\cdot\text{DN} - 0.2, 0.0001, 1.0)$, and fills **only** `n_obs == 0` pixels. Stage 2 then computes `MNDWI`, `NDWI`, `NDVI`, `BSI`, plus `AWEIsh` and `AWEInsh` (using `swir16` as a `swir22` stand-in because `B12` is not fetched in V1).

### 3.3 Stage 3: Corridor-Seeded 256-Bin Otsu and Spatial Hysteresis

Global Otsu thresholds drift wildly when wet floodplains dominate a tile. `compute_seeded_otsu_masks()` ([`stage03_adaptive_otsu_and_terrain.py`](../scripts/nogee_pipeline/stage03_adaptive_otsu_and_terrain.py)) anchors thresholding inside the corridor:
1. Forms a non-vegetated, low-SWIR base mask `(NDVI < 0.15) & (B11 < 0.18) & (n_obs > 0)` inside a corridor seed buffer (`12,000 m` where `max_hw >= 15,000 m`, else `4,000 m`), intersects with `MNDWI > 0.0` (fallback `-0.05` if $< 200$ pixels), and dilates by `seed_radius_m` (`600 m` vs `250 m`).
2. Evaluates 256-bin Otsu (`otsu_threshold_256`) on `MNDWI[seed_mask]` and clamps $T_w$ within `rail_mndwi` from YAML (`[-0.08, 0.15]` Ganga; `[-0.20, 0.25]` Brahmaputra, Yangtze, Ucayali).
3. Applies **8-connected spatial hysteresis** (`scipy.ndimage.label` with a $3\times 3$ structure):
   $$\text{water\_core} = (\text{MNDWI} > T_w) \land (\text{NDVI} < 0.20) \land \text{valid}$$
   $$\text{candidates} = \big(\text{MNDWI} > \max(\text{rail}_{\min}, T_w - 0.05)\big) \land (\text{NDVI} < 0.18) \land (B_{11} < 0.20) \land \text{valid}$$
   Retains every connected component of `candidates | water_core` touching at least one `water_core` pixel.
4. Writes the 10-band `Int16` mask GeoTIFF (`[MNDWI*1e4, NDVI*1e4, BSI*1e4, water, veg, bare, built, dw_bare, dw_label, n_obs]`) and 3-band `Float32` terrain GeoTIFF (`[elev_m, slope_deg, hand_m]`).

![Track 1 Zero-GEE vs Track 2 GEE Parity](./figures/doc_02_nogee_vs_gee_parity.png)

---

## 4. Steps 1–9: Polygon-First Whole-Corridor Vector Engine

Vectorizing banklines independently per tile creates gaps across cloud pockets and jagged overlaps across $20\text{ km}$ braidbelts. [`scripts/extract_corridor_full_9step.py`](../scripts/extract_corridor_full_9step.py) (and [`src/river_analysis/_polygon_engine.py`](../src/river_analysis/_polygon_engine.py) / [`extraction.py`](../src/river_analysis/extraction.py)) avoids this by dissolving **every tile's Band 4 (`water`) polygon** into a single corridor workspace (`EPSG:3857`) before topology repair, splitting banks only at Step 6, and validating final banklines in true UTM meters.

```mermaid
flowchart LR
    T["Tile Band 4 Masks"] --> S1["Step 1: Neg-Ctrl Zero, r=2 px Open, Vectorize >=15,000 m2, STRtree Dissolve"]
    S1 --> S2["Step 2: Adaptive Regime Corridor Clip (span >=300 m or area >=0.25 km2)"]
    S2 --> S3["Step 3: Regime-Interpolated Sandbar/Island Fill <= max_island_area_m2"]
    S3 --> S4B["Step 4b: Water-Carved DEM Barrier (dZ >= 30 m)"]
    S4B --> S4["Step 4: Distributary Slicing (<=280 m) + Multi-Pass &amp; Dam Weld Bridging"]
    S4 --> S5["Step 5: Adaptive Envelope Closing &amp; Exterior Extraction"]
    S5 --> S6["Step 6: Voronoi Medial-Axis Split -&gt; Raw LB / RB / Centerline"]
    S6 --> S78["Steps 7-8: Span Clip, Confluence Loops (xi,eta&lt;=0.18), Macro Loops (rho&lt;0.15), Hairpins"]
    S78 --> S9["Step 9: DP/Chaikin Smooth, Wet Snap, Neg-Ctrl Route &amp; UTM QA Gate"]
```

### 4.1 Step-by-Step Mechanics

1. **Step 1 — Neg-Control Zeroing, Opening & Dissolve:** Rasterizes `negative_control_masks.geojson` in each tile's UTM grid (`water[excl > 0] = 0`), applies circular disk opening (`kernel_radius = 2 px`, $20\text{ m}$ at $10\text{ m}$ Sentinel-2), polygonizes components $\ge 15,000\text{ m}^2$, transforms to `EPSG:3857`, dissolves across tile boundaries via STRtree connected components, and subtracts `excl_union`.
2. **Step 2 & `Diff1` — Adaptive Corridor Clip:** Buffers each `geomorphic_regimes` segment along `active_guide` by `corridor_half_width_m`, retains components with projected span $\ge 300.0\text{ m}$ **or** area $\ge 250,000.0\text{ m}^2$, and logs rejected off-channel lakes/ponds to `Diff1_Discarded_OffChannel_Ponds`.
3. **Step 3 & `Diff2` — Interior Sandbar Fill:** Maps each Step 2 polygon's station to ground km (`scale_ground = reference_ground_length_km / total_wm_km`) and fills interior holes $\le \text{max\_island\_area\_m2}$, exporting bars $\ge 5,000\text{ m}^2$ to `Diff2_Filled_Islands_and_Sandbars`. Mega-islands above the regime ceiling (Majuli, Lower Yangtze islands) stay open until outer-ring extraction.
4. **Step 4b — Water-Carved DEM Barrier:** Builds valley walls where $\Delta Z = Z_{\text{DEM}} - Z_{\text{talweg}} \ge 30.0\text{ m}$ in `50 km` chunks, then subtracts `Step2.buffer(30.0)` so $30\text{ m}$ DEM grid noise never pinches narrow bedrock gorges.
5. **Step 4 & `Diff3` — Distributary Slicing, Multi-Pass Bridging & Dam Weld:** On non-braided reaches (`confinement_type != "braided"` and `corridor_half_width_m < 8,000 m`), `slice_distributary_mouths()` cuts off-stem canal/distributary mouths (`<= 280 m` wide, divergence `>= 30°`) unless they carry $\ge 1.0\text{ km}^2$ downstream water or rejoin within `15.0 km`. `bridge_channel_gaps()` then runs 6-pass lateral braid bridging (`_bridge_w_fn = 0.25 * reg.bridge_width_m`), longitudinal barrage bridging (`max_bridge_gap_m = 35,000.0 m`), and **Section 5 Generalized Mainstem Component Welding** (`RiverBodyExtractor.py:1856`, `_polygon_engine.py:860`), which welds separated guide-intersecting reaches across `<= 1,500 m` dam/barrage spillways without DEM barrier clipping (curing the Gezhouba Dam disconnection in `688540c`).
6. **Step 5 & `Diff4` — Adaptive Channel Belt Closing:** Runs directional longitudinal/lateral morphological closing per reach, simplifies by `15.0 m`, exports pruned lateral stubs ($\ge 500\text{ m}^2$) to `Diff4_Pruned_Lateral_Stubs`, and takes the clean exterior ring (`Polygon(clean_poly.exterior)` minus `excl_union`).
7. **Step 6 — Medial-Axis Split:** Derives a Voronoi medial-axis centerline (`step_m = 100.0 m`) inside `Step5_Pruned_Channel_Envelope` and splits its exterior ring into `Step6_Raw_Left_Bank`, `Step6_Raw_Right_Bank`, and `Step6_Raw_Centerline`.
8. **Steps 7 & 8 — Span Clip and Four-Tier Loop Pruning:**
   - **Step 7:** Clips terminal wrap-around end-caps (`start_margin_m = 500.0 m`, `end_margin_m = 2000.0 m`), strips J-hooks in outer `3%` vertex windows curling $> 40\text{ m}$ backward, and enforces downstream monotonicity (`15 m` tolerance).
   - **Step 8a (`Diff8`, `Step4c`):** `prune_dimensionless_confluence_loops()` severs tributary/canal pockets (`max_mouth_width_m = 1500.0 m`, `500–65,000 m` arc length) where both mouth ratio $\xi = \|P_j - P_i\| / L_{\text{arc}} \le 0.18$ and longitudinal progress ratio $\eta = |s_j - s_i| / L_{\text{arc}} \le 0.18$ (disabled when `is_mountain_gorge`).
   - **Step 8b (`Diff6`):** `prune_macro_paleochannel_loops()` tests departures exceeding `macro_loop_departure_ceiling_m` where water density $\rho_{\text{water}} = \text{Area}(\text{Step2} \cap \Omega_{\text{loop}}) / \text{Area}(\Omega_{\text{loop}}) < 0.15$, building a curvilinear resection curve that respects an active-channel non-cutting invariant and $\ge 150\text{ m}$ opposite-bank clearance.
   - **Step 8c:** Runs `prune_hairpin_loops()` (`250 m / 400–5,000 m`), `enforce_streamline_momentum_bankline()` (`800 m`, retrograde $\Delta s \le 0$), `prune_dry_tentacle_spikes()` (`< 35°` needles / `< 250 m` dry U-turns), and `_tighten_mid_corridor_dry_bulges()` (`wet_anchor_tol_m = 200.0 m`, `min_bulge_dist_m = 750.0 m`, `max_chord_m = 15,000 m`, $\rho_{\text{water}} < 0.08$).
9. **Step 9 — Smoothing, Wet Snap, Exclusion Routing & UTM QA Gate:** Applies resolution-scaled Douglas–Peucker simplification (`0.8 * cell_size` alluvial; `min(0.4 * cell_size, 4 m)` gorge) + 1 Chaikin cut (alluvial only), snaps vertices toward `Step2` wet edges, routes around `negative_control_masks.geojson` (`25.0 m` buffer), enforces `min_channel_clearance_m`, and runs `count_utm_tentacles()` in true UTM meters (`500–40,000 m` loop, `neck <= 750 m`, `neck/L <= 0.16`) plus `is_simple == True` and `cross_bank_intersections == 0`.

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

Tools `2.1`–`2.4` (Part 2) and Tools `3.1`–`3.2` (Part 3) execute cleanly on multi-year banklines produced directly by Part 1 (`Tool 1.1`), with identical algorithms across `RiverAnalysisTools.pyt` and `src/river_analysis/`.

### 5.1 Part 2 Tools 2.1 & 2.2: DSAS Bank Change & Custom Period Rates (`change.py`)

- **Tool 2.1 (`analyze_bank_change`) & Tool 2.2 (`calculate_custom_period_change`):** Require a Projected Coordinate System (`is_projected == True`). Run `auto_detect_optimal_morphometry()` (200 stations along the most recent bank -> `offset = max(1.35 * W_mean, 1500)`, `b_smooth = max(4 * W_mean, 4000)`, `length = offset + 1.45 * W_p95 + 500`, `t_smooth = max(15 * W_mean, 15000)` rounded to $100\text{ m}$), builds an envelope-derived right-bank baseline via `smooth_polyline_paek()` (pure-Python Gaussian/kernel PAEK smoothing matching ArcPy `SmoothLine`), casts orthogonal transects every `transect_spacing`, removes any crossing transects via greedy maximum-degree graph pruning (`0` crossings), and computes:
  - `NBM_<y1>_<y2>_{L,R}_m` & `EPR_{L,R}_m_yr` (sign convention: positive = accretion into channel, negative = bank erosion; Left bank sign negated relative to right-bank baseline distance).
  - Unweighted OLS `LRR_{L,R}_m_yr`, `LRR_{L,R}_R2`.
  - Inverse-variance weighted `WLR_{L,R}_m_yr`, `WLR_{L,R}_R2`, `WLR_{L,R}_SE` with weights $w_i = 1/\sigma_i^2$ (`DSAS_uncy` field, defaulting to `10.0 m`).

### 5.2 Part 2 Tool 2.3: 29 Planform Morphometrics (`morphometrics.py`, `BanklineMorphometrics.py`)

Using `pivot_table(..., aggfunc="first")` (which eliminates the `pandas.pivot()` crash when a transect hits a tight meander loop twice), `compute_morphometrics()` computes centerline position $C(s,t) = \frac{1}{2}(d_L + d_R)$ and width $W(s,t) = |d_L - d_R|$ across 7 field families:
1. **Kinematics & Trends:** `C_curr_m`, `W_curr_m`, `Vel_C_m_yr`, `Accel_C_m_yr2`, `Vel_W_m_yr`, `Disp_Volatility`, `Historical_LRR_R2`, `WLR_C_m_yr`, `WLR_C_R2`.
2. **3-Point Circumcircle Menger Curvature:** `Curv_Center_1_m`, `Curv_LB_1_m`, `Curv_RB_1_m`, `Radius_Rc_m = min(1/|kappa|, 50000.0)`, `Hickin_Rc_W = min(Rc / max(10.0, W), 50.0)`.
3. **Upstream Phase-Lag Advection:** `Curv_Lag_Up1..5`, `Curv_Grad`.
4. **Local Sinuosity & Bend Phase:** `Sinuosity_Local`, `Deflect_Angle_deg`, `Bend_Rel_Pos`.
5. **Normalized Width & Asymmetry:** `Norm_Width`, `Asymmetry_Ratio`.
6. **Cutoff Proximity:** `Neck_Dist_m` (`|i - j| > 15`, capped at `10,000 m`), `Neck_Width_Ratio`.
7. **Spatial Variability & Geodetic Factor:** `Spatial_Var_Disp` ($\pm 5$ transects), `Scale_Correction_k` ($1/\cosh(\text{clip}(y/6378137, -1.5, 1.5))$ in Web Mercator, else `1.0`).

### 5.3 Part 2 Tool 2.4: Fluvial Regimes & Stability Hazards (`dynamics.py`, `ChannelDynamicsCalculator.py`)

For each resolved NBM period (`Width_Change = -(NBM_L + NBM_R)`, `Migration = (NBM_L - NBM_R) / 2`), bank states use `stable_threshold = 0.25 * std(NBM)` and degree tiers (`< 1 std`: Slight, `< 2 std`: Moderate, `>= 2 std`: High). `classify_fluvial_regime()` evaluates `Neck_Width_Ratio` (`< 1.2` Critical Meander Cut-off Threat, `< 2.0` High Constriction, `< 3.5 & Width_Change > 15 m` Chute Cut-off), `Accel_C > 2.0`, `Hickin_Rc_W` (`2.0..3.2` Hickin–Nanson Peak Erosion, `< 2.0` Tight Bend Retardation, `> 3.2` Bend Sweep), symmetrical widening/incision, pinned valley margins, and equilibrium. `classify_stability_hazard()` sums `Degree_M` (0–3) + `Degree_W` (0–3) + neck constriction (`+4` if `< 1.2`, `+2` if `< 2.0`) + acceleration (`+2` if `> 5.0`, `+1` if `> 1.0`) + Hickin peak (`+1` if `2.0..3.2`) into `Critical Hazard (>= 6)` down to `Stable (0)`.

### 5.4 Part 3 Tools 3.1 & 3.2: Coupled Forecasting (`forecasting.py`) and Dynamic Reporting (`reporting.py`)

- **Coupled $C \pm W/2$ Forecasting (`forecast_migration`):** Builds pairwise transition rows $(t_1 \to t_2)$ using 31 features (`[c1, w1, vc, vw, dt, c_up1, c_dn1, c_curv, w_up1, w_dn1] + 21 MORPH_FIELDS`) to predict $(\Delta C, \Delta W)$ rather than independent banklines, guaranteeing zero crossovers with configurable `min_width_m: float = 100.0` (`--min-width-m` in CLI, `show_advanced_options` in Tool `3.1`). Benchmarks **6 models** on the last transition (`t2 == last_yr, t1 == prev_yr`): `Persistence`, `Ridge (alpha=10)`, `RandomForest (n=100, depth=8)`, `HistGBR (lr=0.06, iter=250, leaves=15, l2=10)`, `KinematicKalmanFilter` (V1.2 fixes `measurements[1]` double-counting by initializing at `times[1]` and looping `range(2, n)`), and `MLP ((64, 32))` (V1.2 wraps targets in `TransformedTargetRegressor(StandardScaler())`). Generates multi-horizon banklines, centerlines, polygons, 95% CI uncertainty corridors (`rmse_h = base_rmse * clip((dt/4)^0.22, 0.70, 1.30)`, with cumulative envelope metadata reconciled in V1.2 to `max(rmse_h)` / `max(buf_dist)`), and 3-tier risk zones (`MultiTier_Risk_Zoning_<max_horizon>`). Includes `strict_causal_features: bool = False` (`_compute_causal_morph_features` recomputes `MORPH_FIELDS` strictly from $\{t \le t_1\}$ when `True`), and populates `ForecastResult.train_scores`/`val_scores` from `staged_predict` before calling `generate_insight_plots()`.
- **Dynamic Reporting (`generate_summary_statistics`, `generate_insight_plots`):** Dynamically discovers all `NBM_*`, `Width_*`, `Stability_Hazard_*`, `Fluvial_Regime_*`, and `Planform_Mech_*` columns (eliminating legacy hardcoded `2000_2024` strings and literal KPI values), outputting 5 tables (`Overall_Statistics` / `Summary_Stats_Historical_Rates_and_Widths`, `Summary_Stats_Morphometrics_Kinematics`, `Summary_Stats_Regimes_and_Hazards`, `Summary_Stats_Forecast_Projections`, `Master_Executive_Summary_Statistics`) and 8 300-DPI PNG charts (V1.2 replaces all synthetic `np.random`/hardcoded fallback curves with honest `"Data Unavailable"` placeholders when called standalone with `None` args, and safely handles negative sklearn scores in Fig. 1).
- **V1.2 Part 1–2 & Toolbox Progressive-Disclosure Upgrades (`ADR-015`):** `_stac_ingest.py` guards Sentinel-2 PB 04.00+ BOA `-0.1` against double-subtraction (`_extract_s2_scale_offset`, `harmonize_s2_reflectance`), enforces `GRA_NearestNeighbour` strictly on categorical/mask/QA bands vs. `GRA_Bilinear` on continuous optical bands (`_resample_alg_for_band`), and aligns water-seeded Otsu (`compute_water_seeded_otsu_mask`) with `stage03`. In Part 2, `change.py` fixes `WLR_SE` to true `m/yr` units (`s2_w = ss_res_w / (n_pts - 2)`), while `morphometrics.py` fixes `Asymmetry_Ratio` to true lateral-shift dominance, suppresses fabricated 2-epoch `Accel_C_m_yr2` (`NaN`/`None` when `< 3` epochs), and warns when `EPSG:3857` Web Mercator is detected. In `RiverAnalysisTools.pyt`, Tools `1.1` and `3.1` hide advanced parameters behind `show_advanced_options` (with nested `show_advanced_options and use_dem_barrier` gating in Tool `1.1`, `save_monthly` displayed as `"Save Intermediate 9-Step Diagnostic Layers"`, conditional `period_combinations` gating in Tools `2.2`/`2.4`, and automatic CLI enablement in `scripts/run_toolbox_cli.py`).

---

## 6. Parameter & Code-Behavior Ledger (Active vs. Hardcoded vs. Dormant)

| Parameter / Component | Location | Value / Behavior | Code Status |
| :--- | :--- | :--- | :--- |
| `corridor_half_width_m`, `max_braid_gap_m`, `max_braid_dist_from_guide_m`, `macro_loop_departure_ceiling_m`, `closing_longitudinal/lateral_m`, `max_island_area_m2`, `bridge_width_m`, `confinement_type` | `rivers/*/config.yaml`, `extract_corridor_full_9step.py` | Regime-interpolated along centerline | `ACTIVE_YAML` (`bridge_width_m` scaled by `0.25x` in Step 4) |
| `max_braid_proximity_m`, `step2_max_prox_m`, `max_transect_channel_width_m` | `config.py` / `utils_config.py`, all `config.yaml` | Schema-validated (`400–25,000 m`) | **`DORMANT_UNWIRED`** (never read by Steps 2–6) |
| `is_mountain_gorge` (YAML per-regime) | `extract_corridor_full_9step.py:1138`, `_polygon_engine.py` | Per-regime boolean (`false` on 4 rivers) | **`BUG_OVERRIDE`** (overwritten by global `detect_valley_confinement()` scalar in Step 4b) |
| `year_defaults.default_sensor` (`LANDSAT_5`, `LANDSAT_7`) | `config.py`, `stage01_ingest_and_snap.py` | Enum accepts 6 sensors | **`DORMANT_UNWIRED`** in Track 1 (Stage 1 queries only `sentinel-2-l2a`) |
| `Stage 2` indices `AWEIsh`, `AWEInsh` + Mask Bands `1–3, 5–10` + tile DEM | `stage02`, `stage03`, `extract_corridor_full_9step.py:293` | Exported in 10-band Int16 & 3-band DEM | **`DORMANT_UNWIRED`** (Step 1 vectorizes only Band 4 `water`) |
| `snap_bankline_to_outer_wet_boundary` `max_search_dist_m` | `extract_corridor_full_9step.py:1518`, `_polygon_engine.py:3007` | Caller passes `120 / 2,500 m`; callee clamps `min(..., 40.0)` | **`BUG_OVERRIDE`** (hard cap at `40.0 m`) |
| `close_channel_belt_envelope` component filter & island cap | `_polygon_engine.py:1442,1453,1497` | `dist <= 10,500 m`, `max_island_area_m2 = 2,000,000` | **`BUG_OVERRIDE`** against `22 km` corridors / `120 km²` islands |
| `FluvialChannelClassifier` & `TopographicConstraint(mode="unilateral")` | `scripts/FluvialChannelClassifier.py`, `TopographicConstraint.py:586` | Coded & unit-tested | **`DORMANT_UNWIRED`** in `extract_corridor_full_9step.py` |
| `Scale_Correction_k` (`1 / cosh(y / R)`) | `src/river_analysis/morphometrics.py:377` | Saved as transect attribute | **`DORMANT_UNWIRED`** (not multiplied onto distances/rates; PCS input is recommended instead) |
| `forecast_migration(..., strict_causal_features=False)` | `src/river_analysis/forecasting.py:241,532` | Default `False` preserves legacy `.pyt` parity; `True` isolates $\{t \le t_1\}$ | **`ACTIVE_FLAG`** (requires Ghaghra re-benchmark under `True`) |
| Minimum forecasted width floor | `src/river_analysis/forecasting.py`, `RiverAnalysisTools.pyt` (Tool `3.1`) | Configurable `min_width_m: float = 100.0` (`--min-width-m` CLI, `show_advanced_options` GUI) | `ACTIVE_FLAG` (V1.2 replaces hardcoded `100.0`) |

---

## 7. Verified Empirical Benchmarks and Test Coverage

![Cross-Continental Bankline Extraction Benchmark](./figures/doc_01_continental_4river_overview.png)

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

![Fixed-Datum Multi-Epoch Migration Comparison](./figures/doc_03_multi_epoch_migration_comparison.png)

![Ghaghra Ayodhya ML Forecasting Benchmarks](./figures/doc_04_ml_benchmark_and_scaling.png)

### 7.2 Automated Test Verification on `padawan` (`49fb36e`)

- **Modern, Continental, Library & Toolbox Suites:** `tests/test_international_rivers_9step.py` (`5/5`), `tests/test_brahmaputra_static_datum.py` (`4/4`), `tests/test_dual_track_9step.py` (`3/3`), `tests/test_phase6_phase7_extractions.py` (`5/5`), `tests/test_pylib_zero_arcpy.py` (`7/7`), `tests/test_toolbox_metadata_and_validation.py` (`7/7`), `tests/test_pylib_vs_toolbox_parity.py` (`1/1`), `tests/test_nogee_pipeline.py` (`6/6`), `tests/test_utils_config.py` (`5/5`), `tests/test_utils_crs.py` (`6/6`), `tests/test_benchmark_parity.py` (`1` passed, `6` skipped because legacy `Ganga.gdb` / `Ganga_Current_Banklines.gdb` were moved to `local_archive/`).
- **Legacy ArcGIS Toolbox Suite (`tests/toolbox_legacy/`):** `101 passed, 4 skipped, 6 failed, 2 errors` (`5` failures + `2` errors require ArcGIS Pro's native `arcpy.Raster`/`NumPyArrayToRaster`, `4` skipped due to optional `geopandas` absent in `.venv`, and `1` pre-existing YAML mismatch in `test_reach_adaptive_braid_and_departure_functions`: `4500.0 != 1500.0`).

---

## 8. Resolved in V1.0 vs. Open Scope for V1.5 and V2.0

| ID | Defect / Gap | Current Status on `padawan` | Target Milestone & Action |
| :-: | :--- | :--- | :--- |
| `D6` | Gezhouba Dam upstream gorge disconnect (`32.75 km²`) | **Resolved for `<= 1,500 m` spillways (`688540c`)** via Section 5 mainstem weld | **V2.0:** Add `Band 7 (built)` / OSM dam-crest awareness for wider barrages |
| `D10` | Disconnected CLI 9-step engine vs. ArcGIS Pro `.pyt` | **Resolved (`5fde00d` / V1.1)** — all 7 `.pyt` tools delegate to `src/river_analysis/` | Complete; verified by `test_pylib_vs_toolbox_parity.py` |
| `D11` | Future-epoch `MORPH_FIELDS` leakage in `build_training_matrix()` | **Code toggle added** (`strict_causal_features=True` in `forecasting.py`) | **V1.5 (Before Paper 2):** Re-run Ghaghra 13-epoch benchmark with `strict_causal_features=True` |
| `D12a` | `pandas.pivot()` crash on double-hit omega transects | **Resolved** (`pivot_table(..., aggfunc="first")` in `morphometrics.py`) | Complete |
| `D14` | Hardcoded `2000_2024` / literal KPI values in `RiverSummaryStatistics` | **Resolved** (`reporting.py` dynamically parses all epoch columns) | Complete |
| `D1` | 9 of 10 mask bands + tile `slope_deg`/`hand_m` unused in Step 1 | **Open** | **V2.0:** Expose `water \| bare` bankfull mode using Bands 5/6 & `hand_m` |
| `D2` | Low-flow calendar composites lack $Q(t)$ or SWOT stage normalization | **Open** (causes `P90 > 100 m` where bars emerge) | **V1.5/V2.0:** Stage-normalize scenes or fuse active bare-bar envelopes |
| `D3` | Pre-2016 Landsat 4/5/7 primary ingestion unwired in Track 1 Stage 1 | **Open** (`utils_config.py` accepts enum; Stage 1 fetches only S2) | **V1.5 (Before Paper 2):** Add Planetary Computer TM/ETM+ primary ingestion & resolution-scaled `kernel_radius` |
| `D4` | No Sentinel-1 SAR infill; no `B12 (swir22)` in Stage 1 | **Open** (unwired SAR dropdown removed cleanly from `.pyt`) | **V2.0:** Add `sentinel-1-rtc` SAR & `B12` exact `AWEIsh` |
| `D5` | Steps 1–9 run spatial geometry in `EPSG:3857` ($\sec\phi$ bias) | **Open** (QA checks in UTM, geometry runs in `3857`) | **V2.0:** Migrate Steps 1–9 buffers/areas into stitched local-UTM chunks |
| `D7` | `snap` `40 m` cap, `10,500 m` filter, dormant YAML keys & unwired classifier | **Open** (`_polygon_engine.py:1442,1453,3007`) | **V2.0:** Wire `TopographicConstraint(mode="unilateral")`, `FluvialChannelClassifier`, remove hard caps |
| `D12b` | 1D transect ray projection & `100.0 m` width floor in forecasting | **Partially Resolved in V1.2** (`min_width_m` configurable in Tool `3.1` / `forecast_migration`) | **V2.0:** Intrinsic 2D curvilinear cutoff simulation & Conformalized Quantile Regression (CQR) |

---

## 9. Scientific Defensibility Audits & Empirical Case-Study Gallery

Full line-anchored peer-review audits and cross-continental empirical step-by-step case studies are archived in [`docs/audit/`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md):

| Audit Document | Coverage |
| :--- | :--- |
| [`MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md) | Independent Peer-Reviewer #2 scorecard (92 DOI entries verified), test-contract guardrails, and prioritized V1.2 / V2.0 matrix |
| [`AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md) | Part 1 (`Tool 1.1`) STAC radiometry, Otsu seeding, morphological steps 1–9 & DEM barrier audit |
| [`AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md) | Part 2 (`Tools 2.1`–`2.4`) DSAS uncertainty, 29 morphometric fields & fluvial regime/hazard audit |
| [`AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md) | Part 3 (`Tools 3.1`–`3.2`) causal feature leakage, Kalman filter, $\Delta t^{0.22}$ scaling & reporting audit |
| [`EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md`](./audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md) | Quantitative good/challenging/edge case-study atlas across Brahmaputra, Yangtze, Ucayali & Yamuna `sample_data/` |

### Empirical Case-Study Figure Gallery

- ![Steps 1–2: Floodplain Pond Rejection vs. Edge Pockets](./figures/audit/audit_fig01_step1_step2_ponds_good_vs_edge.png)
- ![Steps 3–4: Majuli Mega-Islands, Bridges & Gezhouba Dam Weld](./figures/audit/audit_fig02_step3_step4_islands_bridges_dam_weld.png)
- ![Steps 5–8: Wuhan Confluence Resection & Ucayali Loop Pruning](./figures/audit/audit_fig03_step5_step6_step8_loop_pruning.png)
- ![Step 9: Wet-Edge Alignment & Dual-Track Divergence](./figures/audit/audit_fig04_step9_wet_edge_good_vs_bad.png)
- ![Parts 2–3: Non-Crossing Transects, Regimes & Coupled Forecasting (`sample_data/`)](./figures/audit/audit_fig05_part2_part3_transects_regimes_forecast.png)
