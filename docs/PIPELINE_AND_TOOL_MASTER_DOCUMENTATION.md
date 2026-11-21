# RiverAnalysisTool: Zero-to-End Master Pipeline & Tool Documentation

**Repository:** `RiverAnalysisTool` (`padawan` branch)  
**Scope:** Complete Mathematical, Algorithmic, Configuration, and Operational Specification from Raw Satellite Ingestion (Stage 0) to Final Auditable Banklines (Step 9), Cross-Epoch Migration Kinematics, and Multi-Decadal Forecasting.

---

## 1. Executive Overview & Two-Phase Publication Strategy

`RiverAnalysisTool` is a declarative, sensor-agnostic, **Polygon-First Whole-Corridor Fluvial Bankline & Planform Extraction Engine** designed to extract topologically simple, sub-2-pixel accurate outer banklines and channel-belt envelopes across any fluvial morphology on Earth—from confined bedrock gorges (`250 m` wide) and single-thread meandering rivers (`1–3 km` wide) to hyper-mobile avulsive megafans and multi-thread mega-braidplains (`15–25 km` wide).

The project is structured around a **Two-Phase Publication Roadmap**:

1. **Phase 1 (Paper 1 — The Universal Extraction Pipeline & Open-Source Tool Paper):**
   * **Objective:** Present the complete **Polygon-First 9-Step Extraction Architecture** and its **Dual-Track Ingestion Engine** (**Track 1: 100% GEE-Free STAC Cloud-Optimized GeoTIFFs** from Copernicus Sentinel-2, USGS Landsat Collection 2, and Copernicus GLO-30 DEM; **Track 2: Google Earth Engine Cloud Exporter**).
   * **Validation Strategy:** Demonstrate universal cross-regime generalization without code changes (configured solely via `rivers/<river_id>/config.yaml`) across **National** (**Ganga**, **Brahmaputra–Jamuna**, **Kosi**, **Kaveri**) and **International** (**Ucayali [Amazon Basin]**, **Lower Yellow River [Wandering Reach]**, **Middle Yangtze [Jingjiang] / Nile**) rivers spanning all major fluvial morphological classes.
2. **Phase 2 (Paper 2 — The 20–30 Year Multi-Decadal Kinematics & Migration Forecasting Case Study):**
   * **Objective:** Select **one flagship National river** (after inspecting Phase 1 cross-river outputs) and execute a **20–30 year multi-decadal time series (1996–2026 or 1986–2026)** combining USGS Landsat 5 TM / 7 ETM+ / 8 OLI / 9 OLI-2 (30 m) and Copernicus Sentinel-2 L2A (10 m) against a **time-invariant 500 m reference datum** to quantify decadal erosion/accretion budgets, braiding/sinuosity evolution, and train/validate bankline migration forecasting models.

---

## 2. End-to-End System Architecture

```mermaid
flowchart TD
    CFG["Declarative River Config\nrivers/&lt;river_id&gt;/config.yaml"] --> DATUM["Stage 0: Static Reference Datum\nCenterline (Upstream->Downstream)\n500 m Stations + Local DEM VRT + Exclusion Masks"]
    DATUM --> TILES["Corridor Tile Generator\n50-200 km Longitudinal Tiles (6-10 km Overlap)"]
    
    TILES --> TRK1["Track 1: Zero-GEE STAC COG Engine\n(scripts/run_nogee_corridor.py)"]
    TILES --> TRK2["Track 2: Google Earth Engine Exporter\n(scripts/gee_river_exporter.py)"]
    
    subgraph "Track 1: Local / STAC Cloud-Native Ingestion (Zero GEE Dependency)"
        S1["Stage 1: STAC /vsicurl/ Stream & UTM Grid Snap\nCopernicus S2 L2A (10m) + Copernicus GLO-30 DEM (30m)"]
        S2["Stage 2: Radiometric Harmonization & Cloud Masking\nBOA_ADD_OFFSET + SCL + Live USGS Landsat 8/9 C2 L2 Void-Infill"]
        S3["Stage 3: Corridor-Seeded 256-Bin Otsu & 2-Tier Spatial Hysteresis\nExports Canonical 10-Band GeoTIFF + Companion Config CSV"]
        S1 --> S2 --> S3
    end
    TRK1 --> S1
    
    subgraph "Approved 9-Step Polygon-First Whole-Corridor Engine (scripts/extract_corridor_full_9step.py)"
        ST1["Step 1: Raster Exclusion, Tier-1 Opening (r=2 px),\nVectorization (>=15,000 m²) & Seamless Cross-Tile Dissolve"]
        ST2["Step 2 & Diff 1: Adaptive Geomorphic Corridor Clip\n& Reach-Span Filter (span >= 300 m or area >= 0.25 km²)"]
        ST3["Step 3 & Diff 2: Regime-Aware Interior Island\n& Sandbar Hole Eradication"]
        ST4B["Step 4b: Water-Carved Copernicus GLO-30 DEM\nTopographic Valley-Wall Barrier (Delta Z >= 30 m)"]
        ST4["Step 4 & Diff 3: Whole-Corridor Polygon-First\nGap Bridging & Braid Fusion"]
        ST5["Step 5 & Diff 4: Adaptive Morphological Closing\n& Lateral Tributary Stub Pruning"]
        ST6["Step 6: Medial-Axis Skeleton & Transverse\nJordan-Curve Left/Right Bankline Splitting"]
        ST8["Step 7-8 & Diff 6/8: Station-Span Terminal Clip,\nDimensionless Confluence Pruning (xi, eta),\nRegime-Aware Macro-Resection, Hairpin & Momentum Filters"]
        ST9["Step 9: Two-Step Savitzky-Golay/Chaikin Smoothing,\nOuter Wet-Boundary Pixel Snapping (<=40 m),\nNegative-Control Routing & Non-Crossing QA Gate"]
        ST1 --> ST2 --> ST3 --> ST4B --> ST4 --> ST5 --> ST6 --> ST8 --> ST9
    end
    
    S3 --> ST1
    TRK2 --> ST1
    
    ST9 --> GDB["Auditable 24-Layer File Geodatabase\n&lt;River&gt;_&lt;Year&gt;_NoGEE.gdb / _GEE.gdb"]
    GDB --> MIG["Stage 5: Fixed-Datum 500 m Orthogonal Transect Kinematics\n(scripts/compute_river_migration.py)"]
```

---

## 3. Stage 0: Declarative Multi-River Configuration & Static Reference Datum

Every river is onboarded strictly through data and configuration (`rivers/<river_id>/config.yaml`), with zero hardcoded river constants in the extraction engine.

### 3.1 Coordinate Reference Systems (`scripts/utils_crs.py`)
* **Storage & Seamless Corridor Topology CRS:** `EPSG:3857` (WGS 84 / Pseudo-Mercator) or `EPSG:4326` (GeoJSON datum files) so multi-zone rivers spanning 500–2,500 km never suffer projection-seam tears across UTM zone boundaries.
* **Metric Computation CRS (`DynamicUTMTransformer`):** Every metric distance, area, vertex spacing, and tentacle angle is evaluated in true local UTM meters (`EPSG:32601`–`32660` North / `EPSG:32701`–`32760` South), automatically switching zones by centroid longitude $\lambda$:
  $$\text{Zone} = \left\lfloor \frac{\lambda + 180^\circ}{6^\circ} \right\rfloor + 1$$
  * **Ganga:** UTM Zone 44N (`EPSG:32644`, $\lambda < 84^\circ\text{E}$) and UTM Zone 45N (`EPSG:32645`, $\lambda \ge 84^\circ\text{E}$).
  * **Brahmaputra–Jamuna:** UTM Zone 46N (`EPSG:32646`, $\lambda \ge 90^\circ\text{E}$) and UTM Zone 45N (`EPSG:32645`, $\lambda < 90^\circ\text{E}$).

### 3.2 Static Reference Datum Files (`rivers/<river_id>/`)
To compare a river across 20–40 years without floating-centerline station drift, all epochs share a **single static reference datum**:
1. `centerline.geojson`: Continuous reference axis oriented strictly **upstream $\to$ downstream** via `enforce_upstream_to_downstream()` (verified by comparing mean Copernicus GLO-30 DEM elevation over the first 10% vs. last 10% of stations: $\bar{Z}_{\text{head}} > \bar{Z}_{\text{tail}} + 5\text{ m}$).
2. `stations_500m.geojson`: Pre-generated reference points every $500\text{ m}$ along the true UTM arc length ($s = 0.0, 0.5, 1.0, \dots, L_{\text{km}}$), storing local unit tangent $(t_x, t_y)$ and outward unit normal $(n_x, n_y) = (-t_y, t_x)$ for Left Bank (+normal) and Right Bank (-normal).
3. `negative_control_masks.geojson` *(optional)*: Permanent inhabited islands, embankments, or non-fluvial water bodies excluded at both raster and vector stages (e.g., **Majuli Island** core polygon on the Brahmaputra: `347.9 km²` across `93.90°–94.50°E, 26.88°–27.12°N`).

### 3.3 Approved Geomorphic Regime Parameter Tables

#### A. Ganga River (`rivers/ganga/config.yaml` — $L_{\text{ref}} = 2,071.0\text{ km}$)
| Station Range (km) | Regime Name | `confinement_type` | `corridor_half_width_m` | `closing_radius_m` | `bridge_width_m` | `max_island_area_m2` | `max_braid_gap_m` | `macro_loop_departure_ceiling_m` |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0 – 82` | Himalayan Bedrock Gorge (Devprayag–Haridwar) | `confined` | 1,200 | 75 | 80 | $2.0 \times 10^6$ | 500 | 1,000 |
| `82 – 250` | Upper Gravel-Sand Transition (Haridwar–Bijnor) | `semi_confined` | 4,000 | 150 | 250 | $3.5 \times 10^7$ | 2,000 | 3,000 |
| `250 – 1,000` | Middle Alluvial Plains (Bijnor–Mirzapur) | `alluvial_plain` | 4,000 | 150 | 250 | $3.5 \times 10^7$ | 2,000 | 3,000 |
| `1,000 – 1,220` | Mirzapur–Varanasi Encrenched Meander Belt | `incised_meander` | 2,000 | 100 | 150 | $1.5 \times 10^7$ | 1,200 | 1,800 |
| `1,220 – 2,200` | Lower Bihar–Bengal Mega-Braidplain (Buxar–Farakka) | `braided` | 8,500 | 200 | 450 | $2.5 \times 10^8$ | 5,500 | 6,000 |

#### B. Brahmaputra–Jamuna River (`rivers/brahmaputra_jamuna/config.yaml` — $L_{\text{ref}} = 938.6\text{ km}$)
| Station Range (km) | Regime Name | `confinement_type` | `corridor_half_width_m` | `closing_radius_m` | `bridge_width_m` | `max_island_area_m2` | `max_braid_gap_m` | `macro_loop_departure_ceiling_m` |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0 – 320` | Upper Assam Braidplain & Majuli Split (Sadiya–Tezpur) | `braided` | 18,000 | 300 | 600 | $4.5 \times 10^8$ | 8,000 | 12,000 |
| `320 – 520` | Middle Assam Valley & Guwahati Narrows (Tezpur–Goalpara) | `semi_confined` | 12,000 | 200 | 400 | $2.0 \times 10^8$ | 5,000 | 8,000 |
| `520 – 660` | Lower Assam Braidplain & Dhubri Bend (Goalpara–Dhubri) | `braided` | 18,000 | 300 | 600 | $4.5 \times 10^8$ | 8,500 | 12,000 |
| `660 – 1,050` | Bangladesh Jamuna Mega-Braidplain (Kurigram–Goalondo Ghat) | `braided` | 20,000 | 350 | 700 | $6.0 \times 10^8$ | 10,000 | 14,000 |

---

## 4. Dual-Track Satellite Ingestion & Water Classification (Stages 1–3)

Both ingestion tracks produce the **exact same canonical 10-band GeoTIFF format** (`*_masks.tif`) and companion Otsu metadata table (`*config.csv` / `*config.json`).

### 4.1 Track 1: Zero-GEE Cloud-Native STAC Pipeline (`scripts/run_nogee_corridor.py` & `scripts/nogee_pipeline/`)

1. **Stage 1 — Pixel-Snapped UTM Grid & STAC `/vsicurl/` Windowed Streaming (`stage01_ingest_and_snap.py`):**
   * **Exact Grid Snapping (`compute_snapped_utm_grid`):** Snaps tile bounding boxes to exact integer multiples of $30.0\text{ m}$ (`xmin = floor(xmin/30)*30`, `xmax = ceil(xmax/30)*30`) so every $30\text{ m}$ DEM/Landsat pixel aligns with an exact $3 \times 3$ block of $10\text{ m}$ Sentinel-2 pixels ($0.0\text{ m}$ sub-pixel drift).
   * **Copernicus Sentinel-2 L2A (10 m):** Queries Element84 Earth Search STAC (`https://earth-search.aws.element84.com/v1/search`, collection `sentinel-2-l2a`) across the post-monsoon low-flow window (`Dec 01` to `Feb 15` of `year + 1`, `eo:cloud_cover < 30%`), selects the top clearest dates, and streams only intersecting internal COG blocks via GDAL `/vsicurl/` (`B02, B03, B04, B08` at $10\text{ m}$ bilinear; `B11` at $20\text{ m}\to 10\text{ m}$ bilinear; `SCL` at $20\text{ m}\to 10\text{ m}$ nearest-neighbor).
   * **Copernicus GLO-30 DEM (30 m):** Reads local $1^\circ \times 1^\circ$ DEM tiles from `DEM_Cache/` first (with automatic fallback to AWS Open Data `s3://copernicus-dem-30m/`) and warps to both $30\text{ m}$ and $10\text{ m}$ snapped grids.

2. **Stage 2 — Radiometric Harmonization, SCL Cloud Masking & Live USGS Landsat 8/9 C2 L2 Void-Infill (`stage02_mask_and_composite.py`):**
   * **Sentinel-2 Processing Baseline $\ge 04.00$ Harmonization:**
     $$\rho_{\text{S2}} = \text{clip}\!\left(\frac{\text{DN} + \text{BOA\_ADD\_OFFSET}}{10000.0},\; 0.0001,\; 1.0\right), \quad \text{BOA\_ADD\_OFFSET} = \begin{cases} -1000 & \text{PB} \ge 04.00 \\ 0 & \text{PB} < 04.00 \end{cases}$$
   * **SCL Cloud/Shadow/Cirrus Masking:** Rejects `SCL` $\in \{0\text{ (NoData)}, 1\text{ (Saturated)}, 3\text{ (Cloud Shadow)}, 8\text{ (Cloud Med)}, 9\text{ (Cloud High)}, 10\text{ (Cirrus)}\}$.
   * **Automatic Live USGS Landsat 8/9 C2 L2 Void-Infill (`_infill_voids_planetary_computer_landsat`):** Whenever residual cloud-masked voids (`n_obs == 0`) exceed threshold, queries Microsoft Planetary Computer STAC (`landsat-c2-l2`), signs COG assets via SAS token, masks `QA_PIXEL` bits `{0: Fill, 1: Dilated Cloud, 2: Cirrus, 3: Cloud, 4: Cloud Shadow}`, applies USGS Collection 2 Level-2 surface reflectance scaling:
     $$\rho_{\text{LS}} = \text{clip}(0.0000275 \times \text{DN} - 0.2,\; 0.0001,\; 1.0)$$
     and fills all remaining `n_obs == 0` pixels (verified live on Brahmaputra 2022 `tile_20`, filling $6,001,006$ cloud pixels from $10.738\%$ down to $0.000\%$ missing).
   * **Spectral Indices:**
     $$\text{MNDWI} = \frac{\rho_{\text{Green}} - \rho_{\text{SWIR1}}}{\rho_{\text{Green}} + \rho_{\text{SWIR1}}}, \quad \text{NDWI} = \frac{\rho_{\text{Green}} - \rho_{\text{NIR}}}{\rho_{\text{Green}} + \rho_{\text{NIR}}}, \quad \text{NDVI} = \frac{\rho_{\text{NIR}} - \rho_{\text{Red}}}{\rho_{\text{NIR}} + \rho_{\text{Red}}}, \quad \text{BSI} = \frac{(\rho_{\text{SWIR1}} + \rho_{\text{Red}}) - (\rho_{\text{NIR}} + \rho_{\text{Blue}})}{(\rho_{\text{SWIR1}} + \rho_{\text{Red}}) + (\rho_{\text{NIR}} + \rho_{\text{Blue}})}$$

3. **Stage 3 — Corridor-Seeded 256-Bin Otsu & 2-Tier Spatial Hysteresis (`stage03_adaptive_otsu_and_terrain.py`):**
   * **Corridor-Seeded 256-Bin Otsu:** Computes the 256-bin between-class variance Otsu threshold $T_{\text{raw}}$ on $\text{MNDWI} \in [-0.60, +0.85]$ restricted to the active corridor buffer (`corridor_seed_radius_m = 4,000 m` for single-thread rivers, `12,000 m` for mega-braided rivers) to prevent land-dominated histogram skew, clamped to safety rails $T_{\text{MNDWI}} = \text{clip}(T_{\text{raw}}, -0.20, +0.25)$ with dynamic vegetation suppression $T_{\text{NDVI}} = \min(0.25, \max(0.12, 0.20 - 0.30\,T_{\text{MNDWI}}))$.
   * **2-Tier Spatial Hysteresis Water Rule:**
     * *Primary Water:* $\text{MNDWI} > T_{\text{MNDWI}} \;\land\; \text{NDVI} < T_{\text{NDVI}}$
     * *Secondary Turbid/Shallow Water:* $\text{MNDWI} > (T_{\text{MNDWI}} - 0.08) \;\land\; \text{NDWI} > -0.05 \;\land\; \text{NDVI} < (T_{\text{NDVI}} - 0.03) \;\land\; (\text{distance to guide} \le R_{\text{seed}} \;\lor\; \text{8-connected within 30 m of Primary Water})$
   * **Canonical 10-Band GeoTIFF Stack (`*_masks.tif`, Float32, LZW):**
     `[1: MNDWI, 2: NDWI, 3: NDVI, 4: water, 5: water_primary, 6: active_bar, 7: veg_bar, 8: slope_deg, 9: hand_proxy_m, 10: n_obs]`.

### 4.2 Track 2: Google Earth Engine Cloud Exporter (`scripts/gee_river_exporter.py`)
Executes the equivalent Sentinel-2 + Landsat 8/9 C2 L2 harmonization and 256-bin Otsu reduction server-side on GEE and downloads the canonical 10-band tiles via `getDownloadURL` (using automatic sub-tile grid chunking and `gdalwarp` re-mosaicking whenever a tile exceeds GEE's 50 MB direct-download cap).

---

## 5. Approved 9-Step Polygon-First Whole-Corridor Extraction Engine (`scripts/extract_corridor_full_9step.py`)

Unlike tile-by-tile polyline splicing (which fails whenever an individual tile has a cloud gap or wide braid split), our approved engine **vectorizes all tiles first, dissolves them seamlessly across tile overlaps, and fuses the entire river corridor as a single topological polygon before splitting Left and Right banks**.

### Step-by-Step Mathematical & Algorithmic Formulation

1. **Step 1 — Raster Exclusion, Morphological Opening & Seamless Cross-Tile Dissolve:**
   * Rasterizes any `negative_control_masks.geojson` polygons (e.g., Majuli Island) and zeroes out `water` pixels inside the exclusion mask.
   * Applies Tier-1 morphological disk opening ($r = 2\text{ px} = 20\text{ m}$: $x^2 + y^2 \le 4$) to sever 1–2 pixel irrigation ditches and roads.
   * Vectorizes connected components with area $\ge 15,000\text{ m}^2$ (`1.5 ha`) in native UTM, transforms to `EPSG:3857`, and dissolves overlapping tile polygons across the `6–10 km` tile overlap zones via `STRtree` union-find (`_dissolve_overlapping_polygons`).
   * **Exports:** `Tile_Footprints_and_Otsu_Stats` and `Step1_Raw_Water_Polygons`.

2. **Step 2 & Diff 1 — Adaptive Geomorphic Corridor Clipping & Reach-Span Filtering:**
   * Constructs the regime-varying corridor envelope (`build_adaptive_corridor_polygon`) by buffering each guide segment by its local `corridor_half_width_m`.
   * Retains only polygons intersecting the corridor whose longitudinal projection span along `active_guide` is $\Delta s \ge 300\text{ m}$ or whose area is $\ge 250,000\text{ m}^2$ (`0.25 km²`), preserving all interior island/sandbar holes.
   * **Exports:** `Step2_Reach_Span_Filtered` (retained active channel water) and `Diff1_Discarded_OffChannel_Ponds` (discarded oxbows, fishponds, wetlands).

3. **Step 3 & Diff 2 — Regime-Aware Interior Island & Sandbar Hole Eradication (`tier3_eradicate_holes`):**
   * Fills interior polygon rings (mid-channel chars, sandbars, and islands) whose area is $\le \text{max\_island\_area\_m2}(s)$ of the local geomorphic regime, forming solid bankfull channel polygons while preserving macro-bifurcations exceeding the threshold.
   * **Exports:** `Step3_Solid_Bankfull_Polygons` and `Diff2_Filled_Islands_and_Sandbars`.

4. **Step 4b — Water-Carved Topographic Valley-Wall Barrier (`build_topographic_barrier_polygon`):**
   * Identifies steep valley walls from the Copernicus GLO-30 DEM where relative elevation above the local channel water surface exceeds $\Delta Z \ge 30.0\text{ m}$.
   * **Water-Carving Invariant:** Subtracts satellite-observed active water (`Step2` buffered by $+30\text{ m}$) from the raw DEM barrier (`mountain_barrier = raw_barrier.difference(s2_water_mask)`) so 30 m DEM discretization never pinches narrow bedrock gorges (e.g., Guwahati Narrows or Devprayag–Haridwar).
   * **Exports:** `Step4b_Topographic_Barrier`.

5. **Step 4 & Diff 3 — Whole-Corridor Polygon-First Gap Bridging & Braid Fusion (`bridge_channel_gaps`):**
   * On non-braided reaches, slices narrow distributary/canal mouths (`slice_distributary_mouths`, mouth width $\le 280\text{ m}$, divergence $\ge 30^\circ$).
   * Welds and bridges all active channel polygons across the entire corridor (`welding_buffer_m = 15 m`, `max_bridge_gap_m = 35,000 m`, regime-aware `max_braid_gap_m` and `max_braid_dist_from_guide_m`), clamped against `mountain_barrier` and `negative_control_masks`.
   * **Exports:** `Step4_Unified_Corridor_Envelope` and `Diff3_Corridor_Bridge_Connectors`.

6. **Step 5 & Diff 4 — Adaptive Channel Belt Closing & Lateral Stub Pruning (`close_channel_belt_envelope`):**
   * Applies regime-adaptive morphological closing (`closing_radius_m = "adaptive"`) and primary-water support verification to smooth the outer channel-belt hull and prune dead-end lateral ditches/spurs.
   * **Exports:** `Step5_Pruned_Channel_Envelope` and `Diff4_Pruned_Lateral_Stubs` ($\text{Step 4} \setminus \text{Step 5}$).

7. **Step 6 — Medial-Axis Skeleton & Transverse Cross-Section Bankline Splitting (`derive_banklines_transverse_cross_sections`):**
   * Splits the exterior boundary of `Step5_Pruned_Channel_Envelope` at upstream and downstream guide caps into continuous whole-corridor Left Bank (`Step6_Raw_Left_Bank`), Right Bank (`Step6_Raw_Right_Bank`), and medial centerline (`Step6_Raw_Centerline`).
   * **Exports:** `Step6_Raw_Left_Bank`, `Step6_Raw_Right_Bank`, `Step6_Raw_Centerline`.

8. **Steps 7–8 & Diff 6 / Diff 8 — Multi-Stage Geomorphic Loop, Tributary & Paleochannel Pruning:**
   * **Station-Span Terminal Clipping (`_clip_bankline_to_guide_span` & `trim_terminal_cross_channel_cap`):** Clips terminal wrap-around segments at upstream (`+500 m`) and downstream (`L - 2,000 m`) ends so Left and Right banks never share the downstream confluence cap.
   * **Step 8a — Scale-Invariant Dimensionless Confluence Loop Pruner (`prune_dimensionless_confluence_loops`):** Evaluates candidate tributary/canal loops of length $L_{\text{loop}}$, mouth width $W_{\text{mouth}}$, and centerline advance $\Delta s_{\text{guide}}$ using dimensionless invariants:
     $$\xi = \frac{W_{\text{mouth}}}{L_{\text{loop}}}, \quad \eta = \frac{\Delta s_{\text{guide}}}{L_{\text{loop}}}$$
     Severing dead-end canal/tributary excursions across narrow necks while protecting genuine meander bends. **Exports:** `Diff8_Severed_Confluence_Loops_LB/RB` and `Step4c_Identified_Canals_Tributaries`.
   * **Step 8b — Regime-Aware Macro-Paleochannel Resection (`prune_macro_paleochannel_loops`):** Evaluates lateral departures exceeding `macro_loop_departure_ceiling_m` using the **Water Density Discrimination Invariant**:
     $$\rho_{\text{water}} = \frac{\text{Area}(\text{Step 2 Water} \cap \Omega_{\text{loop}})}{\text{Area}(\Omega_{\text{loop}})} < \rho_{\min} \; (0.15)$$
     * **Mega-Braidplain Invariants:** Resection width scales to $0.85 \times W_{\text{corridor}}$ (never clamped to small-river widths), and the **Active-Channel Non-Cutting Invariant** rejects any resection chord where $> 25\%$ ($> 1,500\text{ m}$) of the chord slices through active `Step2` water.
   * **Step 8c — Hairpin Loop Pruning (`prune_hairpin_loops`), Streamline Momentum Filter (`enforce_streamline_momentum_bankline`), and Dry Tentacle Spike Pruning (`prune_dry_tentacle_spikes`).**
   * **Exports:** `Diff6_Snipped_Hairpin_Macro_Loops_LB/RB` and `Step8_Pruned_Left_Bank/Right_Bank`.

9. **Step 9 — Two-Step Smoothing, Outer Wet-Boundary Snapping & Topological QA Gate:**
   * **Two-Step Curvature-Preserving Smoothing (`smooth_bankline_two_step`):** Savitzky–Golay / Gaussian coordinate smoothing + Chaikin corner cutting clamped against `mountain_barrier` and opposite-bank clearance.
   * **Outer Wet-Boundary Water-Pixel Snapping (`snap_bankline_to_outer_wet_boundary`):** Densifies the smoothed bankline to $\le 40\text{ m}$ vertex spacing and snaps vertices within search distance ($\le 40\text{ m}$) directly onto the outermost boundary of `Step2_Reach_Span_Filtered` active water polygons (`tolerance_m = 20 m`, opposite-bank clearance $\ge 30\text{ m}$, acute-spike path-length guard).
   * **Negative-Control Exclusion Routing (`_route_outside_neg_controls`):** Routes any edge-grazing segment cleanly outside buffered negative-control rings.
   * **Topological & UTM Tentacle QA Gate (`enforce_non_crossing_banks` & `count_utm_tentacles`):** Enforces $\text{LB} \cap \text{RB} = \emptyset$, $\text{dist}(\text{LB}, \text{RB}) \ge W_{\min}$, `is_simple == True`, upstream $\to$ downstream orientation, and $0$ acute UTM tentacles ($\theta_{\text{turn}} > 165^\circ$).
   * **Exports:** `Step9_Final_Smoothed_LB`, `Step9_Final_Smoothed_RB`, `Step9_Final_Smoothed_Centerline`, and JSON/CSV QA reports.

### Complete 24-Layer Auditable File Geodatabase Schema
Every run produces a standalone ArcGIS Pro File Geodatabase (`<River>_<Year>_NoGEE.gdb` or `<River>_<Year>_GEE.gdb`) containing all **24 auditable layers**:

| # | Feature Class Name | Geometry | Purpose in ArcGIS Pro Audit |
| :-: | :--- | :---: | :--- |
| 01 | `Tile_Footprints_and_Otsu_Stats` | Polygon | Tile bounds, scene count, raw & clamped MNDWI/NDVI Otsu thresholds, missing % |
| 02 | `Step1_Raw_Water_Polygons` | Polygon | Seamless dissolved Tier-1 vectorized satellite water pixels ($\ge 15,000\text{ m}^2$) |
| 03 | `Step2_Reach_Span_Filtered` | Polygon | Active river channel water polygons (interior sandbar holes preserved) |
| 04 | `Diff1_Discarded_OffChannel_Ponds` | Polygon | Off-channel oxbows, ponds, and wetlands removed by Step 2 |
| 05 | `Step3_Solid_Bankfull_Polygons` | Polygon | Bankfull polygons after regime-aware mid-channel island/sandbar filling |
| 06 | `Diff2_Filled_Islands_and_Sandbars` | Polygon | Mid-channel islands and sandbars filled during Step 3 |
| 07 | `Step4b_Topographic_Barrier` | Polygon | Water-carved Copernicus GLO-30 DEM valley-wall barrier ($\Delta Z \ge 30\text{ m}$) |
| 08 | `Step4_Unified_Corridor_Envelope` | Polygon | Whole-corridor bridged & fused channel envelope |
| 09 | `Diff3_Corridor_Bridge_Connectors` | Polygon | Gap-bridging connectors added in Step 4 |
| 10 | `Step5_Pruned_Channel_Envelope` | Polygon | Adaptive-closed outer channel belt polygon |
| 11 | `Diff4_Pruned_Lateral_Stubs` | Polygon | Lateral ditches and spurs pruned between Step 4 and Step 5 |
| 12 | `Step6_Raw_Left_Bank` | Polyline | Raw whole-corridor Left Bank prior to loop/tributary pruning |
| 13 | `Step6_Raw_Right_Bank` | Polyline | Raw whole-corridor Right Bank prior to loop/tributary pruning |
| 14 | `Step6_Raw_Centerline` | Polyline | Raw medial-axis centerline |
| 15 | `Diff8_Severed_Confluence_Loops_LB` | Polyline | Tributary/canal confluence loops severed on Left Bank ($\xi, \eta$ attributes) |
| 16 | `Diff8_Severed_Confluence_Loops_RB` | Polyline | Tributary/canal confluence loops severed on Right Bank ($\xi, \eta$ attributes) |
| 17 | `Step4c_Identified_Canals_Tributaries` | Polygon | Enclosed polygons of severed off-stem canals and tributaries |
| 18 | `Diff6_Snipped_Hairpin_Macro_Loops_LB` | Polyline | Macro-paleochannel loops and streamline hooks snipped on Left Bank |
| 19 | `Diff6_Snipped_Hairpin_Macro_Loops_RB` | Polyline | Macro-paleochannel loops and streamline hooks snipped on Right Bank |
| 20 | `Step8_Pruned_Left_Bank` | Polyline | Pruned Left Bank prior to Step 9 smoothing and wet-boundary snapping |
| 21 | `Step8_Pruned_Right_Bank` | Polyline | Pruned Right Bank prior to Step 9 smoothing and wet-boundary snapping |
| 22 | `Step9_Final_Smoothed_LB` | Polyline | **Final QA-certified, wet-boundary-snapped Left Bank** |
| 23 | `Step9_Final_Smoothed_RB` | Polyline | **Final QA-certified, wet-boundary-snapped Right Bank** |
| 24 | `Step9_Final_Smoothed_Centerline` | Polyline | **Final smoothed river centerline** |

---

## 6. Stage 5: Fixed-Datum Orthogonal Transect Kinematics & Part 2 Forecasting Engine (`scripts/compute_river_migration.py`)

### 6.1 500 m Orthogonal Transect Kinematics
At every pre-generated $500\text{ m}$ station $s_i$ along the static reference centerline ($P_i$, unit normal $\hat{\mathbf{n}}_i$), an orthogonal transect of half-length $H_i = W_{\text{corridor}}(s_i) + 2,000\text{ m}$ is cast across epochs $t_1$ and $t_2$:
* **Signed Lateral Distances:** $d_{L,i}(t) > 0$ (Left Bank along $+\hat{\mathbf{n}}_i$) and $d_{R,i}(t) < 0$ (Right Bank along $-\hat{\mathbf{n}}_i$).
* **Active Channel Belt Width:** $W_i(t) = d_{L,i}(t) - d_{R,i}(t) > 0$.
* **Active Channel Midpoint Offset:** $M_i(t) = \frac{1}{2}\big(d_{L,i}(t) + d_{R,i}(t)\big)$.
* **Bank Erosion / Accretion Shifts & Annual Rates ($\Delta t = t_2 - t_1$):**
  $$\Delta L_i = d_{L,i}(t_2) - d_{L,i}(t_1) \; (\text{+ = Left Bank erosion/outward expansion}), \quad R_{L,i} = \frac{\Delta L_i}{\Delta t} \; [\text{m/yr}]$$
  $$\Delta R_i = \big|d_{R,i}(t_2)\big| - \big|d_{R,i}(t_1)\big| \; (\text{+ = Right Bank erosion/outward expansion}), \quad R_{R,i} = \frac{\Delta R_i}{\Delta t} \; [\text{m/yr}]$$
  $$\Delta W_i = W_i(t_2) - W_i(t_1), \quad \Delta M_i = M_i(t_2) - M_i(t_1)$$

### 6.2 Part 2 Multi-Decadal (20–30 Year) Planform Statistics & Forecasting Module
For the flagship 20–30 year case study river ($t \in \{t_1, t_2, \dots, t_K\}$, e.g., $K = 15$ biennial or $K = 30$ annual epochs from USGS Landsat 5/7/8/9 + Sentinel-2):
1. **Multi-Decadal Spatiotemporal Matrix:** Forms the $N_{\text{stations}} \times K_{\text{epochs}}$ state matrix $\mathbf{Y}(s_i, t_k) = \big[d_L(s_i, t_k),\; d_R(s_i, t_k),\; W(s_i, t_k),\; M(s_i, t_k),\; \kappa(s_i, t_k),\; I_{\text{braid}}(s_i, t_k)\big]$, where $\kappa$ is local centerline curvature and $I_{\text{braid}}$ is active wet-thread count / sandbar area fraction from `Step2` and `Diff2`.
2. **Statistical Kinematics & Regime Attribution:** Mann–Kendall monotonic trend tests, Sen's slope estimators, wavelet/Hovmöller space-time migration diagrams ($s \times t$), erosion-accretion polygon area balance ($\text{km}^2/\text{yr}$), and hotspot hazard probability maps.
3. **Hindcast & Forecast Modeling (Train: first 75% of epochs; Holdout Validation: last 25% of epochs; Forecast: +5 and +10 years):**
   * *Physics-Informed Curvature/Autoregressive Baseline:* Spatial-lagged ARX / Howard–Knutson curvature-driven migration predictor.
   * *Spatiotemporal Machine Learning:* Gradient-Boosted Quantile Regression / Spatiotemporal LSTM-Attention over station windows $(s_{i-m} \dots s_{i+m})$ predicting 5-year and 10-year $d_L, d_R$ envelopes with 90% prediction intervals.

---

## 7. Verified Empirical Results Achieved to Date

### 7.1 Brahmaputra–Jamuna 2022 Head-to-Head Proof: Track 1 (No-GEE) vs. Track 2 (Corrected GEE)
* **Outputs:**
  * Track 1 (No-GEE): `outputs/brahmaputra_jamuna/2022/Brahmaputra_2022_NoGEE.gdb` (24 layers)
  * Track 2 (GEE): `outputs/brahmaputra_jamuna/2022/Brahmaputra_2022_GEE.gdb` (24 layers)
  * Table: `outputs/brahmaputra_jamuna/2022/tables/brahmaputra_jamuna_2022_nogee_vs_gee_comparison.csv`
  * Figure: `outputs/figures/brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png`

| Metric | Track 1: **No-GEE** (Copernicus S2 + USGS Landsat + Local DEM) | Track 2: **Corrected GEE** (9-Step Engine) | Cross-Track Agreement |
| :--- | ---: | ---: | :--- |
| **Corridor Tiles** | 22 (`50 km × 6 km` overlap) | 7 | 100% corridor coverage |
| **Step 1 Raw Water Area** | `3,522.68 km²` (`6,066` polys) | `3,558.20 km²` (`6,883` polys) | **Within `1.00%`** |
| **Step 2 Active Water Area** | `3,036.06 km²` (`1,420` polys) | `2,982.02 km²` (`1,527` polys) | **Within `1.78%`** |
| **Step 5 Channel Belt Area** | `9,486.98 km²` | `9,432.26 km²` | **Within `0.58%`** |
| **Left Bank UTM Length** | `1,180.19 km` | `1,197.77 km` | **Median Offset = `10.81 m` (~1.08 px)** |
| **Right Bank UTM Length** | `1,204.89 km` | `1,208.55 km` | **Median Offset = `8.44 m` (0.84 px, P90 = `138.35 m`)** |
| **LB Water-Edge P50 / P90 / ≤ 50 m / ≤ 100 m** | **`13.24 m` / `165.94 m` / `76.75%` / `84.98%`** | `13.48 m` / `210.09 m` / `74.36%` / `82.34%` | No-GEE slightly tighter on P90 |
| **RB Water-Edge P50 / P90 / ≤ 50 m / ≤ 100 m** | **`12.90 m` / `166.68 m` / `76.72%` / `84.55%`** | `13.39 m` / `170.97 m` / `76.12%` / `84.36%` | Both ~1.3 pixels median error |
| **Max Segment Length (LB / RB)** | `1,786.1 m` / `839.4 m` | `1,626.7 m` / `797.6 m` | Zero long resection chords |
| **Min Clearance / Crossings / Tentacles / Majuli** | `346.23 m` / `0` / `0` / `0` | `513.15 m` / `0` / `0` / `0` | 100% pass on all invariants |

### 7.2 Existing Multi-Epoch Baseline Benchmarks (Ganga 2020–2022 & Brahmaputra 2022–2024)
* **Ganga 2022 Gold-Standard Reference (`Ganga.gdb` / `Ganga_Current_Banklines.gdb`):** `3,991` benchmark stations, `1,978.10 km` (LB) / `1,958.91 km` (RB) true UTM length, `59.43 m` minimum clearance, `0` tentacles, `0` crossings, and `5.32 m` median No-GEE vs. GEE parity across 4 test reaches.
* **Ganga 2020–2022 Migration (`outputs/ganga/migration_2020_2022/`):** `3,646` valid 500 m transects (`92.7%` coverage), mean channel belt width `2,068.9 m` (2020) vs. `1,956.4 m` (2022).
* **Brahmaputra 2022–2024 Migration (`outputs/brahmaputra_jamuna/migration_2022_2024/`):** `1,813` valid 500 m transects (`96.5%` coverage), mean braidbelt width `8,889.8 m` (2022) vs. `9,041.2 m` (2024).

---

## 8. International & National Morphologically Important River Expansion Plan

To make **Paper 1 (The Universal Tool Paper)** undeniable to reviewers and prepare the menu for **Paper 2 (The 20–30 Year Flagship National Case Study)**, the following morphologically important rivers are selected:

### 8.1 International Rivers of Highest Morphological Importance (Paper 1 Global Generalization)
1. **Primary International Selection — Ucayali River (Peruvian Amazon Basin, Focused ~450 km Pucallpa–Contamana–Requena Reach, UTM Zone 18S `EPSG:32718`):**
   * **Morphological Significance:** Universally recognized in fluvial geomorphology (e.g., Constantine et al., *Nature Geoscience*; Schwenk et al., *GRL*) as the **world's premier active single-thread free-meandering river**. Exhibits extreme bend migration (`30–150 m/yr`), neck and chute cutoffs, and oxbow lake shedding (`Diff1` & `Diff8` showcase!), while testing our southern-hemisphere UTM (`EPSG:32718`) handling.
   * **Dry-Season Window:** Austral dry season (`Jun 15 – Oct 15`).
2. **Secondary International Selection (Semi-Arid Wandering / Dam-Shift Contrast) — Lower Yellow River / Huanghe (Wandering Reach: Xiaolangdi–Taohuayu–Gaocun, ~280 km, China, UTM Zone 49N/50N `EPSG:32649`/`32650`):**
   * **Morphological Significance:** The world's classic **hyper-concentrated sediment wandering braided-to-meandering transitional river**, with near-zero dry-season cloud cover (`Nov 01 – Mar 15`) and dramatic channel adjustment under the Water-Sediment Regulation Scheme (WSRS).
3. **Optional International Stability / Dam-Impacted Controls:**
   * **Middle Yangtze (Jingjiang Reach below Three Gorges Dam, ~340 km, UTM Zone 49N/50N):** High-profile regulated meandering benchmark.
   * **Nile River (Luxor–Qena–Asyut Reach, ~250 km, Egypt, UTM Zone 36N `EPSG:32636`):** 0% cloud cover desert-confined single-thread stability control (`< 2 m/yr` shift).

### 8.2 National Rivers (India — Paper 1 Generalization + Paper 2 20–30 Year Case Study Candidates)
1. **Kosi River (Chatra Gorge Exit / Bhimnagar Barrage to Kursela Ganga Confluence, ~260 km, Nepal–Bihar, UTM Zone 45N `EPSG:32645`):**
   * **Morphological Significance:** World's most famous **hyper-active avulsive alluvial megafan** ("Sorrow of Bihar"). Compact (`~6` tiles per epoch), crystal-clear winter dry season (`Nov 15 – Feb 28`), high lateral mobility (`50–300 m/yr` plus the 2008 Kusaha mega-avulsion), and urgent flood/embankment hazard relevance — **ideal #1 candidate for the 20–30 year decadal extraction & forecasting paper**.
2. **Kaveri (Cauvery) River (Mettur Dam – Erode – Tiruchirappalli – Grand Anicut, ~240 km, Tamil Nadu, UTM Zone 43N/44N `EPSG:32643`/`32644`):**
   * **Morphological Significance:** Peninsular India's classic **bedrock-controlled and dam-regulated semi-confined channel** (with the Srirangam Island anabranch split at Tiruchirappalli!). Serves as our **National low-mobility / bedrock-stability benchmark** (`Jan 15 – Apr 15` dry window).
3. **Ganga River (`2,071 km`) & Brahmaputra–Jamuna River (`939 km`):** Already onboarded and verified in our repository.

---

## 9. CLI Execution Reference & Automated Test Suite

```powershell
# 1. Run Full Zero-GEE Pipeline (STAC S2 + USGS Landsat Infill + Local DEM + Full 9-Step GDB + GEE Comparison)
.\.venv\Scripts\python.exe scripts\run_nogee_corridor.py `
  --river brahmaputra_jamuna --year 2022 `
  --tile-length-km 50 --overlap-km 6 --max-dates 4 --workers 6

# 2. Run Full 9-Step Polygon-First Engine on Existing Tiles (NoGEE or GEE)
.\.venv\Scripts\python.exe scripts\extract_corridor_full_9step.py `
  --river brahmaputra_jamuna --year 2022 --source-tag NoGEE `
  --tiles-dir data_nogee\brahmaputra_jamuna\2022\tiles `
  --out-gdb outputs\brahmaputra_jamuna\2022\Brahmaputra_2022_NoGEE.gdb `
  --out-tables-dir outputs\brahmaputra_jamuna\2022\tables

# 3. Compute 500 m Orthogonal Transect Migration Kinematics Between Any Two Epochs
.\.venv\Scripts\python.exe scripts\compute_river_migration.py `
  --river brahmaputra_jamuna --year1 2022 --year2 2024

# 4. Run Full 36-Test Automated Verification & Regression Suite
.\.venv\Scripts\python.exe -m pytest -v tests/
```
