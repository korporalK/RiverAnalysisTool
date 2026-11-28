# `RiverAnalysisTool` (Version 1.0 → Version 2.0): Complete Pipeline Architecture, Exhaustive Parameter Ledger, V1 Deficiency Audit & V2 Roadmap

**Repository:** `RiverAnalysisTool` (`padawan` branch)  
**Document Status:** Definitive Code-Verified Reference (Audited directly against `scripts/`, `rivers/*/config.yaml`, `RiverAnalysisTools.pyt`, and `outputs/`)  
**Scope:** End-to-End Scientific, Mathematical, Configuration, Parameter, and Software Audit — covering Stage 0 (Static Datum Generation), Stages 1–3 (Dual-Track Satellite Ingestion & Water Classification), Steps 1–9 (Polygon-First Whole-Corridor Vector Engine & 24-Layer FileGDB), Tools 0–6 (Part 2 Kinematics, Morphodynamics, Regime Classification & ML Forecasting), Verified Cross-Continental Benchmarks, Version 1 Deficiencies / Dormant Parameters, and the Version 2 Engineering Blueprint.

---

## 1. Executive Vision, Two-Phase Publication Strategy & V1 vs. V2 Scope

`RiverAnalysisTool` is a declarative, **Polygon-First Whole-Corridor Fluvial Bankline Extraction & Morphodynamic Analysis Engine** built to delineate topologically simple, non-crossing outer river banklines and channel-belt envelopes across any fluvial morphology on Earth—from confined bedrock gorges ($\sim 250\text{ m}$ wide) and single-thread free-meandering rivers ($1\text{–}3\text{ km}$ wide) to hyper-mobile anabranching corridors and multi-thread mega-braidplains ($15\text{–}25\text{ km}$ wide).

### 1.1 Two-Paper Academic Strategy & Software Versioning

| Milestone | Scope & Scientific Contribution | Verified Empirical Basis |
| :--- | :--- | :--- |
| **Paper 1 — Software & Universal Pipeline (`Version 1.0`, Ready Now)** | Presents the **Polygon-First 9-Step Whole-Corridor Engine**, declarative multi-regime YAML onboarding, **Zero-GEE Cloud-Native STAC COG Track**, and GEE Cloud Track parity without hardcoded river constants. | 4 continental-scale ($\ge 938\text{ km}$) rivers across N/S Hemispheres & 7 UTM zones: **Ganga** (`1,770.80 km`), **Brahmaputra–Jamuna** (`938.72 km`, Dual-Track), **Middle–Lower Yangtze** (`1,402.00 km`), **Ucayali–Upper Amazon** (`1,278.60 km`). |
| **Paper 2 — Multi-Decadal Case Study (20–40 Years, `V1.5` Bridge)** | Applies static-datum bankline extraction across multi-decadal archives (`1986/1995–2025`, Landsat 5/7/8/9 + Sentinel-2) on a flagship national river (**Brahmaputra–Jamuna** or **Ganga**, plus optional **Kosi** / **Kaveri** contrast) to quantify volumetric erosion/accretion budgets, bend morphodynamics, and calibrated migration forecasts (`2035–2050`). | Requires targeted `V1.5` fixes identified in Chapter 9: native pre-2016 Landsat 5/7 ingestion in Stage 1, resolution-scaled morphology, stage-consistent/active-bar awareness, and zero-leakage temporal forecasting. |
| **Version 2.0 — Physical, Topographic & Spatiotemporal Upgrade** | Full architectural upgrade closing every dormant parameter, projection distortion, sensor gap, stage bias, infrastructure split, and 1D forecasting limitation cataloged in Chapters 7 & 9. | Sentinel-1 SAR fusion, SWOT/Sentinel-3 stage normalization, Water $\cup$ Active Bare Bar dual envelopes, native local-UTM geometry, unilateral automated regimes, dam/lake graph routing, and 2D curvilinear cutoff/avulsion modeling. |

### 1.2 Why Track 1 (Zero-GEE) Was Engineered Alongside Track 2 (GEE)

Google Earth Engine (GEE) enforces interactive and batch EECU-hour ceilings unless granted a formal institutional Partner Tier allocation (`100,000 EECU-hours/month`, subject to multi-week review). To guarantee uninterrupted, zero-token, reproducible processing over continental $1,000\text{–}1,800\text{ km}$ corridors across multiple decades, `RiverAnalysisTool` implements full parity across **Track 1 (Zero-GEE STAC COG streaming via AWS Earth Search + Microsoft Planetary Computer + AWS Copernicus GLO-30)** and **Track 2 (GEE Cloud Exporter)**, both emitting the identical 10-band raster contract.

---

## 2. End-to-End System Architecture

Version 1 consists of two loosely coupled software ecosystems that must be understood clearly:
1. **The CLI Continental-Scale Pipeline** (`scripts/generate_river_static_datum.py` $\to$ `scripts/run_nogee_corridor.py` or `scripts/gee_river_exporter.py` $\to$ `scripts/extract_corridor_full_9step.py` $\to$ `scripts/run_corridor_tile_extraction.py` migration kinematics), anchored to a fixed center-axis `stations_500m.geojson` datum.
2. **The ArcGIS Pro Python Toolbox (`RiverAnalysisTools.pyt`, Tools 0–6)**, which still invokes legacy `RiverBodyExtractor.run_river_body_extractor` in Tool 0 and generates a right-bank offset baseline in Tool 1 to drive DSAS statistics, 29-field morphometrics, regime classification, ML forecasting, and summary tables.

```mermaid
flowchart TD
    SPEC["RiverDatumSpec & rivers/{river_id}/config.yaml"] --> ST0["Stage 0: Static Datum Builder (generate_river_static_datum.py)\nWorldCover 2021 Dijkstra + GLO-30 DEM Orientation + 500 m Stations + Neg Controls"]
    ST0 --> TGEN["Corridor Tile Planner (generate_corridor_tiles)\n50-120 km Tiles with 6-10 km Overlap in Local UTM EPSG"]

    TGEN --> TRK1["Track 1: Zero-GEE STAC COG Engine\n(run_nogee_corridor.py)"]
    TGEN --> TRK2["Track 2: GEE Cloud Exporter\n(gee_river_exporter.py)"]

    subgraph TRK1_BOX["Track 1: Cloud-Native STAC Pipeline (Zero GEE Token)"]
        S1["Stage 1 (stage01_ingest_and_snap.py)\nS2 L2A 6 Bands GRA_NearestNeighbour + PB 04.00+ Harmonization + 30 m DEM Bilinear"]
        S2["Stage 2 (stage02_mask_and_composite.py)\nSCL 9-Class & green >= 0.02 Mask + Median + PC Landsat 8/9 Infill >= 2% Voids"]
        S3["Stage 3 (stage03_adaptive_otsu_and_terrain.py)\nCorridor-Seeded 256-Bin Otsu + 8-Conn Hysteresis + 30 m Horn Slope & HAND"]
        S1 --> S2 --> S3
    end
    TRK1 --> S1

    S3 --> ENG["9-Step Polygon-First Whole-Corridor Engine\n(extract_corridor_full_9step.py)"]
    TRK2 --> ENG

    subgraph ENG_BOX["9-Step Topological Vector Engine (EPSG:3857 Work + UTM QA)"]
        E1["Step 1: Neg-Ctrl Zeroing, Disk Opening (r=2 px), Vectorize >= 15,000 m2, STRtree Dissolve"]
        E2["Step 2 & Diff 1: Adaptive Corridor Clip + Span >= 300 m or Area >= 0.25 km2"]
        E3["Step 3 & Diff 2: Regime-Interpolated Interior Sandbar/Island Fill <= max_island_area_m2"]
        E4B["Step 4b: DEM Valley Barrier (Delta Z >= 30 m) Carved by Active Water + 30 m"]
        E4["Step 4 & Diff 3: Distributary Slicing (<= 280 m) + Multi-Pass Lateral/Longitudinal Bridging"]
        E5["Step 5 & Diff 4: Adaptive Envelope Closing (Bug V1-D7: uses REACH_TABLE) + Diff 4"]
        E6["Step 6: Voronoi Medial-Axis Centerline & Exterior Split into Left / Right Banks"]
        E78["Steps 7-8: Span Clip + Conf Loops (xi,eta<=0.18) + Macro Loops (rho<0.15) + Hairpins + Momentum + Dry Bulges"]
        E9["Step 9: DP/Chaikin Smoothing + Wet-Boundary Snap (40 m Cap) + Neg-Ctrl Routing + UTM QA Gate"]
        E1 --> E2 --> E3 --> E4B --> E4 --> E5 --> E6 --> E78 --> E9
    end

    E9 --> GDB["Auditable 24-Layer FileGDB ({River}_{Year}_NoGEE.gdb)\n+ JSON QA Report + 6-Panel Proof Figure"]
    GDB --> MIGCLI["CLI Migration Kinematics (run_corridor_tile_extraction.py)\nOrthogonal 500 m Fixed-Datum Transects in Local UTM"]
```

```mermaid
flowchart TD
    PYT["ArcGIS Pro Python Toolbox (RiverAnalysisTools.pyt)"] --> T0["Tool 0: RiverBodyExtractor (Legacy)\nCalls RiverBodyExtractor.run_river_body_extractor (Not 9-Step / Not S1 SAR)"]
    GDB_IN["PCS Banklines (Projected CRS Required)"] --> T1["Tool 1: RiverBankChangeAnalysis\nAuto-Right-Bank Baseline Offset + Adaptive Orthogonal Transects + EPR / LRR / WLR"]
    T1 --> T2["Tool 2: CustomPeriodChangeCalculator\nUser-Selected Pairwise NBM & EPR Fields"]
    T1 --> T3["Tool 3: BanklineMorphometricsCalculator (BanklineMorphometrics.py)\nComputes 29 Dynamic Fields Across 7 Families"]
    T2 --> T4["Tool 4: ChannelDynamicsCalculator (ChannelDynamicsCalculator.py)\nProcess Strings, Fluvial_Regime, Stability_Hazard, Planform_Mech"]
    T3 --> T4
    T3 --> T5["Tool 5: RiverMigrationForecaster (RiverMigrationForecaster.py)\n6-Model Benchmark + 2026-2050 Banks + 95% CI + 3-Tier Risk Zoning"]
    T4 --> T6["Tool 6: RiverSummaryStatistics (RiverSummaryStatistics.py)\n5 Standalone GDB Tables + CSVs + ModelInsightPlotter"]
    T5 --> T6
```

---

## 3. Stage 0: Static Datum Generation & Declarative Configuration

### 3.1 Automated Hydrographic Static Datum (`scripts/generate_river_static_datum.py`)

To measure multi-decadal lateral bank erosion and centerline migration without drifting station reference frames, every river is anchored to a permanent, upstream-to-downstream reference datum stored under `rivers/<river_id>/`:

1. **ESA WorldCover 2021 Permanent Water Mosaic (`ensure_worldcover_water_mosaic`):**
   * Streams 3° × 3° Cloud-Optimized GeoTIFFs from AWS S3 (`esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/`) via `/vsicurl/`, aggregates via modal resampling (`resampleAlg="mode"`) to `res_deg = 0.001°` (~`111 m`), and extracts `Class == 80` (Permanent Water).
2. **Morphological Neck Protection & Avoid-Box Masking (`extract_hydrographic_mainstem_centerline`):**
   * Subsamples the 100 m grid by `stride = 3` (~`333 m` routing resolution), restricts to pixels within `corridor_radius_deg` of `spec.waypoints_lonlat`, and forces all pixels inside rectangular `spec.avoid_boxes_wgs84` out of the corridor (preventing Dijkstra shortcuts through Major Off-Stem Lakes/Fishponds like Dongting Lake, Poyang Lake, Honghu Lake, Longgan Lake, Kherkutia Xuti north of Majuli, or the Marañón western trunk).
   * Applies binary closing (`spec.closing_iterations` 4-connected cardinal steps; `4` default, tuned to `1` on Yangtze to keep aquaculture pond levees separated at Paizhouwan) to close narrow bridge/dam breaks while preventing levee fusion.
3. **8-Neighbor Distance-Transform Dijkstra Routing:**
   * Computes `edt_water = distance_transform_edt(water)` and `edt_belt = distance_transform_edt(braid_belt)` and assigns exact pixel traversal cost $c(i,j)$ (lines 505–509):
     $$c(i,j) = \begin{cases} \dfrac{1.0}{1.0 + 0.50\,d_{\text{water}}(i,j)}, & (i,j) \in \text{water} \\[8pt] \dfrac{S_{\text{belt}}}{1.0 + 0.25\,d_{\text{belt}}(i,j)}, & (i,j) \in \text{braid\_belt} \setminus \text{water} \\[8pt] C_{\text{dry}}, & \text{dry land inside corridor} \end{cases}$$
     with defaults `belt_cost_scale` $S_{\text{belt}} = 2.5$ (`80.0` on Yangtze) and `dry_land_cost` $C_{\text{dry}} = 150.0$ (`2000.0` on Yangtze). Edge weights between 8-connected neighbors $(u, v)$ equal $\frac{1}{2}(c_u + c_v)\cdot s_{\text{step}}$ where $s_{\text{step}} \in \{1.0, 1.4142\}$. Solves least-cost paths via `scipy.sparse.csgraph.dijkstra`.
4. **UTM Resampling, Smoothing & DEM Orientation (`_make_simple_and_smooth`, `enforce_upstream_to_downstream`):**
   * Resamples in segmented local UTM (`resample_spacing_m = 300.0 m`) with endpoint-tapered Gaussian smoothing (`smooth_sigma_steps = 4.0`), prunes micro self-intersections, and runs `enforce_upstream_to_downstream` ([utils_crs.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/utils_crs.py#L211-L297)):
     * **Criterion 1 (Hydraulic Slope):** Samples `num_samples = 60` (default 50) Copernicus GLO-30 elevations along the centerline; reverses if linear regression trend $\Delta Z_{\text{trend}} > +5.0\text{ m}$ (uphill), preserves if $< -5.0\text{ m}$.
     * **Criterion 2 (Fallback Bulk Vector):** Computes dot product against `expected_flow_vector` / `expected_flow_direction_deg`; reverses if negative.
5. **Dual-Metric Outputs & Negative Controls:**
   * Writes `<river>_centerline_wgs84.geojson`, uniform `500.0 m` `*_stations_500m.geojson` (`DynamicUTMTransformer`, Northern `32601–32660` & Southern `32701–32760`), `DEM_Cache/<river>_dem_mosaic.vrt`, and `negative_control_masks.geojson` (`extract_Majuli` terrace core on Brahmaputra or `avoid_boxes_wgs84` difference outside `0.015°` centerline clearance on Yangtze/Ucayali).

### 3.2 Declarative YAML Configuration Validator (`scripts/utils_config.py`)

Every river configuration (`rivers/<river_id>/config.yaml`) is strictly parsed and type-validated by `validate_river_config_dict()` ([utils_config.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/utils_config.py#L435-L452)) with hard constraints:
* `geomorphic_regimes[0].station_start_km == 0.0`, contiguous (`curr.station_start_km == prev.station_end_km`), `confinement_type` $\in$ `{"confined", "semi_confined", "alluvial", "braided"}`.
* `utm_zones` validated against `(32601..32660)` or `(32701..32760)`.
* `default_sensor` validated against `{"SENTINEL_2", "LANDSAT_89", "LANDSAT_8", "LANDSAT_9", "LANDSAT_5", "LANDSAT_7"}`.
* `adaptive_otsu_rails` bounded in `-1.0 <= min < max <= 1.0`.
* `0.0 <= water_density_threshold <= 1.0`, `min_channel_clearance_m >= 0.0`, `MM-DD` date validation.

### 3.3 Complete Production Configuration Tables (All 4 Verified Rivers)

> [!NOTE]
> These values reflect the exact `rivers/<river>/config.yaml` files audited on disk (correcting stale river length and confinement names printed in earlier drafts).

#### A. Ganga River (`rivers/ganga/config.yaml` — $L_{\text{ref}} = 1,770.80\text{ km}$, UTM `32644` / `32645`, Season `10-15` to `11-30`, Cloud `< 60%`, Otsu Rails `[-0.08, 0.15]`, Clearance `10 m`)
| Station Range (km) | Regime Name | `confinement_type` | `corridor_half_width_m` | `closing_lon / lat (m)` | `bridge_width_m` | `max_island_area_m2` | `max_braid_gap_m` | `max_braid_dist_m` | `macro_ceiling_m` |
| :--- | :--- | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| `0 – 450` | Upper Ganga (Rishikesh – Narora) | `semi_confined` | 3,500 | 120 / 35 | 300 | $1.0 \times 10^6$ | 600 | 1,200 | 1,000 |
| `450 – 1,500` | Middle Ganga (Narora – Buxar) | `alluvial` | 4,500 | 180 / 40 | 600 | $1.5 \times 10^6$ | 2,500 | 4,500 | 4,500 |
| `1,500 – 1,650` | Bihar / Patna Mega-Braidplain | `braided` | 8,500 | 250 / 50 | 800 | $2.0 \times 10^6$ | 5,000 | 8,000 | 4,000 |
| `1,650 – 1,765` | Munger–Sultanganj Geomorphic Narrows | `semi_confined` | 4,500 | 250 / 50 | 800 | $1.0 \times 10^6$ | 2,000 | 4,000 | 4,000 |
| `1,765 – 1,930` | Kahalgaon/Sahibganj Mega-Braidplain | `braided` | 8,500 | 250 / 50 | 800 | $2.0 \times 10^6$ | 5,000 | 8,000 | 4,000 |
| `1,930 – 2,200` | Delta / Farakka | `alluvial` | 6,500 | 150 / 40 | 600 | $1.5 \times 10^6$ | 1,200 | 2,500 | 2,500 |

#### B. Brahmaputra–Jamuna River (`rivers/brahmaputra_jamuna/config.yaml` — $L_{\text{ref}} = 938.72\text{ km}$, UTM `32645` / `32646` / `32647`, Season `12-01` to `02-15`, Cloud `< 70%`, Otsu Rails `[-0.20, 0.25]`, Clearance `20 m`)
| Station Range (km) | Regime Name | `confinement_type` | `corridor_half_width_m` | `closing_lon / lat (m)` | `bridge_width_m` | `max_island_area_m2` | `max_braid_gap_m` | `max_braid_dist_m` | `macro_ceiling_m` |
| :--- | :--- | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| `0 – 160` | Upper Assam Entry (Sadiya/Pasighat – Dibrugarh) | `braided` | 16,000 | 450 / 100 | 1,000 | $2.5 \times 10^7$ | 10,000 | 15,000 | 10,000 |
| `160 – 420` | Central Assam Mega-Braidplain (Majuli – Tezpur) | `braided` | 22,000 | 600 / 150 | 1,500 | $5.0 \times 10^7$ | 15,000 | 22,000 | 15,000 |
| `420 – 490` | Guwahati Geomorphic Narrows | `semi_confined` | 6,000 | 250 / 60 | 800 | $5.0 \times 10^6$ | 3,000 | 5,500 | 4,500 |
| `490 – 640` | Lower Assam Braidplain (Goalpara – Dhubri) | `braided` | 18,000 | 500 / 120 | 1,200 | $3.0 \times 10^7$ | 12,000 | 18,000 | 12,000 |
| `640 – 960` | Bangladesh Jamuna Mega-Braidplain | `braided` | 20,000 | 550 / 140 | 1,400 | $4.0 \times 10^7$ | 14,000 | 20,000 | 14,000 |

#### C. Middle–Lower Yangtze River (`rivers/yangtze/config.yaml` — $L_{\text{ref}} = 1,402.00\text{ km}$, UTM `32649` / `32650` / `32651`, Season `11-01` to `02-28`, Cloud `< 50%`, Otsu Rails `[-0.20, 0.25]`, Clearance `20 m`)
| Station Range (km) | Regime Name | `confinement_type` | `corridor_half_width_m` | `closing_lon / lat (m)` | `bridge_width_m` | `max_island_area_m2` | `max_braid_gap_m` | `max_braid_dist_m` | `macro_ceiling_m` |
| :--- | :--- | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| `0 – 120` | Three Gorges Exit & Yichang–Zhicheng Transition | `semi_confined` | 3,500 | 200 / 50 | 600 | $1.5 \times 10^7$ | 2,500 | 3,500 | 2,800 |
| `120 – 480` | Upper & Lower Jingjiang Meandering Reach | `alluvial` | 6,500 | 300 / 80 | 900 | $4.0 \times 10^7$ | 4,500 | 6,000 | 5,000 |
| `480 – 960` | Chenglingji–Wuhan–Jiujiang Lake-Junction Reach | `alluvial` | 7,500 | 350 / 90 | 1,000 | $6.0 \times 10^7$ | 5,500 | 7,000 | 6,000 |
| `960 – 1,900` | Lower Yangtze Anabranching & Multi-Island Reach | `braided` | 9,500 | 450 / 110 | 1,200 | $1.2 \times 10^8$ | 7,500 | 9,000 | 7,500 |

#### D. Ucayali–Upper Amazon River (`rivers/ucayali/config.yaml` — $L_{\text{ref}} = 1,278.60\text{ km}$, Southern UTM `32718`, Season `06-15` to `10-15`, Cloud `< 50%`, Otsu Rails `[-0.20, 0.25]`, Clearance `20 m`)
| Station Range (km) | Regime Name | `confinement_type` | `corridor_half_width_m` | `closing_lon / lat (m)` | `bridge_width_m` | `max_island_area_m2` | `max_braid_gap_m` | `max_braid_dist_m` | `macro_ceiling_m` |
| :--- | :--- | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| `0 – 380` | Atalaya–Masisea Foreland Braided–Meandering Reach | `semi_confined` | 6,000 | 250 / 60 | 700 | $2.0 \times 10^7$ | 3,500 | 5,500 | 4,500 |
| `380 – 1,000` | Pucallpa–Contamana–Orellana Hyper-Active Meandering | `alluvial` | 9,000 | 300 / 80 | 900 | $3.5 \times 10^7$ | 4,500 | 8,500 | 7,000 |
| `1,000 – 1,420` | Orellana–Requena–Nauta Lower Meander-Oxbow Belt | `alluvial` | 9,000 | 300 / 80 | 950 | $4.0 \times 10^7$ | 4,500 | 8,500 | 7,000 |
| `1,420 – 1,800` | Nauta–Iquitos Upper Amazon Anabranching Reach | `braided` | 11,000 | 400 / 100 | 1,100 | $6.0 \times 10^7$ | 6,500 | 10,000 | 8,500 |

---

## 4. Dual-Track Satellite Ingestion, Cloud Infill & Adaptive Otsu Classification (Stages 1–3)

> [!IMPORTANT]
> **Documentation Corrections Fixed Here:** Prior draft documentation misstated Band ordering (`Float32` with `NDWI`, `slope_deg`, `hand_proxy_m`), bilinear S2 warping, incomplete SCL masks, and approximate hysteresis equations. Below is the exact implementation verified in [stage01](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/nogee_pipeline/stage01_ingest_and_snap.py), [stage02](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/nogee_pipeline/stage02_mask_and_composite.py), [stage03](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/nogee_pipeline/stage03_adaptive_otsu_and_terrain.py), and [run_nogee_corridor.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/run_nogee_corridor.py).

### 4.1 Corridor Tile Planner (`scripts/generate_gee_script.py` — `generate_corridor_tiles`)
* Walks along segmented UTM chainage in overlapping tiles (`tile_length_km`, `overlap_km` — default `120 / 10 km` in `generate_corridor_tiles`, `50 / 6 km` in `run_nogee_corridor.py`, or `60 / 6 km` in `generate_river_static_datum.py`).
* For each tile, finds the maximum `corridor_half_width_m` across intersecting regimes, adds `buffer_margin_m = 2,000.0 m`, buffers in the tile midpoint's local UTM zone, takes its axis-aligned UTM bounding envelope, reprojects back to WGS84, and assigns the local UTM CRS `EPSG:{326xx|327xx}` from the envelope centroid.
* Season windows handle year wrap-around (`compute_season_window` in `gee_river_exporter.py` line 82): if `season_end_mm_dd < season_start_mm_dd` (e.g., `12-01` to `02-15`), `end_year = year + 1`.

### 4.2 Stage 1: STAC `/vsicurl/` COG Streaming & Exact Nested UTM Grid Snap (`stage01_ingest_and_snap.py`)
1. **Snapped UTM Grid (`compute_snapped_utm_grid`, lines 73–120):** Projects the WGS84 bbox to the tile's UTM EPSG and snaps corners outward (`xmin, ymin` floored, `xmax, ymax` ceiled) to exact multiples of `res_m` (`30.0 m` for DEM; `10.0 m` for optical — because $30$ is divisible by $10$, every `30 m` DEM cell aligns identically to a $3 \times 3$ block of `10 m` optical pixels with **0.00 m grid phase shift**).
2. **Sentinel-2 L2A Ingestion (`search_sentinel2_stac` & `_warp_date_band`, lines 163–468):**
   * Queries Earth Search STAC (`https://earth-search.aws.element84.com/v1/search`, collection `sentinel-2-l2a`), deduplicates by `(date, mgrs_tile)`, rejects broken legacy `sentinel-s2-l2a/` paths, ranks dates by `(-n_tiles, mean_cloud_pct, date)`, keeps top `max_dates` (CLI default `5`), and fetches **6 bands** (`S2_BANDS = ("blue", "green", "red", "nir", "swir16", "scl")`; **`B12 / swir22` is NOT fetched in V1**).
   * Warps all 6 bands via GDAL `/vsicurl/` using **`gdal.GRA_NearestNeighbour`** (`srcNodata=0`, `dstNodata=0`) — **NOT bilinear** — so zero nodata collars are never smeared into reflectance DNs before radiometric scaling.
3. **Exact Processing Baseline Harmonization (`_extract_scale_offset` & `harmonize_s2_reflectance`, lines 296–349):**
   * Inspects `earthsearch:boa_offset_applied` metadata on every asset: if `True`, sets `offset = 0.0` (avoiding double subtraction on already-harmonized Earth Search COGs); otherwise reads `raster:bands[0]["offset"]`, or applies `-0.1` when `s2:processing_baseline >= 4.0` and `boa_offset_applied is False`. Clips finite non-zero pixels to `[0.0001, 1.0]`.
4. **Copernicus GLO-30 DEM Ingestion (`_fetch_dem_30m`, lines 504–615):**
   * Loads local $1^\circ \times 1^\circ$ tiles from `DEM_Cache/` first, falling back to `cop-dem-glo-30` Earth Search STAC and public `copernicus-dem-30m.s3.amazonaws.com` COGs, warps via **`gdal.GRA_Bilinear`** onto the snapped `30 m` UTM grid (`dstNodata = -9999.0`), converting values $\le -500\text{ m}$ to `NaN`.

### 4.3 Stage 2: Quality Masking, Temporal Compositing, Live Landsat Infill & Indices (`stage02_mask_and_composite.py` & `run_nogee_corridor.py`)
1. **Per-Date Optical Masking (`apply_s2_quality_mask`, lines 51–108):**
   * Excludes **9 Sentinel-2 SCL classes**: `{0: No Data, 1: Saturated/Defective, 2: Dark Area/Shadow, 3: Cloud Shadow, 7: Unclassified, 8: Cloud Medium Prob, 9: Cloud High Prob, 10: Thin Cirrus, 11: Snow/Ice}`.
   * Requires all 5 optical bands finite and applies a shadow/dark-artifact floor `green >= 0.02`. Computes temporal `np.nanmedian` per pixel and counts valid looks `n_obs`.
2. **Automatic USGS Landsat 8/9 C2 L2 Void-Infill (`_infill_voids_planetary_computer_landsat`, `run_nogee_corridor.py` lines 86–253):**
   * Whenever residual Sentinel-2 voids `missing_pct >= min_missing_pct` (**`2.0%`** default in code; docstring note of `0.1%` is stale), queries Microsoft Planetary Computer STAC (`landsat-c2-l2`, `landsat-8` & `landsat-9`, cloud `< 40%`, `max_scenes = 2`), signs COG URLs with a Planetary Computer SAS token, warps `blue`, `green`, `red`, `nir08`, `swir16`, and `qa_pixel` via `GRA_NearestNeighbour`, masks `QA_PIXEL` bits `{0, 1, 2, 3, 4, 5}`, scales $\rho_{\text{LS}} = \text{clip}(0.0000275 \cdot \text{DN} - 0.2, 0.0001, 1.0)$, and fills **only** `n_obs == 0` pixels.
3. **Spectral Indices (`compute_spectral_indices`, lines 312–377):**
   $$\text{MNDWI} = \frac{G - \text{SWIR1}}{G + \text{SWIR1}}, \quad \text{NDWI} = \frac{G - \text{NIR}}{G + \text{NIR}}, \quad \text{NDVI} = \frac{\text{NIR} - R}{\text{NIR} + R}, \quad \text{BSI} = \frac{(\text{SWIR1} + R) - (\text{NIR} + B)}{(\text{SWIR1} + R) + (\text{NIR} + B)}$$
   Also computes `AWEIsh` and `AWEInsh` using `swir22` fallback to `swir16` (`swir22`/`B12` absent in V1), **neither of which is consumed downstream in Stage 3**.

### 4.4 Stage 3: Corridor-Seeded 256-Bin Otsu, 2-Tier Hysteresis, Terrain & Canonical Raster Outputs (`stage03_adaptive_otsu_and_terrain.py`)
1. **Corridor-Seeded 256-Bin Otsu (`compute_seeded_otsu_masks`, lines 225–412):**
   * Defines `corridor_seed_radius_m = 12,000 m` if `max(corridor_half_width_m) >= 15,000 m` else `4,000 m`, and `seed_radius_m = 600 m` if `max_hw >= 15,000 m` else `250 m`.
   * Builds non-vegetated low-SWIR base mask: `(NDVI < 0.15) & (B11 < 0.18) & (n_obs > 0)`. Intersects with `corridor_mask` and `(MNDWI > 0.0)` (falling back to `MNDWI > -0.05` if $< 200$ pixels, or unmasked corridor if still $< 200$) to form `water_seed_core`, then dilates by Euclidean distance `dist <= seed_radius_m` intersected with `valid` to form `seed_mask`.
   * Evaluates 256-bin between-class variance Otsu (`otsu_threshold_256` over `[-1, 1]`) on `MNDWI[seed_mask]` (fallback `MNDWI[valid]` if $\le 200\text{ px}$) and clamps $T_w = \text{clip}(T_{w,\text{raw}}, \text{rail\_mndwi}[0], \text{rail\_mndwi}[1])$.
2. **2-Tier 8-Connected Spatial Hysteresis & Pseudo-Landcover:**
   * `water_core = (MNDWI > T_w) & (NDVI < 0.20) & valid`.
   * `candidates = (MNDWI > max(rail_mndwi[0], T_w - 0.05)) & (NDVI < 0.18) & (B11 < 0.20) & valid`.
   * Uses `scipy.ndimage.label(..., structure=3x3)` to retain every connected component of `candidates | water_core` that contains at least one `water_core` pixel $\to$ final binary `water`.
   * Vegetation Otsu $T_v$ runs on `NDVI[(~water) & valid]` clamped to `rail_ndvi = (0.10, 0.45)` $\to$ `veg = (NDVI > T_v) & non_water_valid`.
   * `built = non_water_valid & (~veg) & (BSI > 0.08) & (NDVI < 0.25) & (MNDWI < -0.10)`.
   * `bare = non_water_valid & (~veg) & (~built)` (and `dw_bare = bare`).
   * Synthesized pseudo-Dynamic World label: `0 = water`, `1 = veg`, `6 = bare`, `7 = built` (`0` on invalid).
3. **Slope & Local Riverbed Relief (`compute_slope_deg`, `compute_relative_riverbed_relief`, lines 468–606):**
   * NaN-safe finite-difference slope (deg) at `30 m`; riverbed profile `z_talweg` sampled every `50 m` along guide centerline with `smoothing_window = 11` median filter (`TopographicConstraint.extract_riverbed_profile`) queried via `cKDTree` so `hand_m = max(0.0, elev - z_talweg_nearest)`.
4. **TRUE Canonical Raster File Schemas (V1 Contract):**
   * **`<reach>_<year>_nogee_masks.tif` (`10 m`, `gdal.GDT_Int16`, LZW, TILED):**
     `[1: MNDWI (x10000), 2: NDVI (x10000), 3: BSI (x10000), 4: water (0/1), 5: veg (0/1), 6: bare (0/1), 7: built (0/1), 8: dw_bare (0/1), 9: dw_label (0/1/6/7), 10: n_obs (0..32767)]`.
   * **`<reach>_nogee_dem.tif` (`30 m`, `gdal.GDT_Float32`, LZW, TILED):**
     `[1: elev_m, 2: slope_deg, 3: hand_m]`.
   * **`<reach>_<year>_nogee_config.csv`:** 23 metadata/QA columns (`mndwi_threshold_raw`, `mndwi_threshold_used`, `n_scenes`, `n_dates_used`, `landsat_infill_pixels`, `missing_pct`, `seed_core_pixels`, `seed_mask_pixels`, `water_pixels`, etc.).

---

## 5. Approved 9-Step Polygon-First Whole-Corridor Engine (`scripts/extract_corridor_full_9step.py`)

Rather than extracting fragile open polylines tile-by-tile and hoping overlapping segments meet cleanly across cloud voids or $20\text{ km}$ braidbelts, `run_full_9step_corridor` vectorizes **every tile's Band 4 (`water`) first**, seamlessly dissolves across tile boundaries in `EPSG:3857`, manipulates topological polygons from Steps 1–5, and only splits the clean outer Jordan boundary into Left and Right banks in Step 6.

### 5.1 Step-by-Step Algorithmic Specification & Exact Code Parameters

1. **Step 1 — Negative-Control Zeroing, Morphological Opening, Vectorization & STRtree Union-Find Dissolve (`_vectorize_tile_mask_to_3857`, `_dissolve_overlapping_polygons`, lines 278–426 & 943–1023):**
   * Rasterizes `negative_control_masks.geojson` polygons inside each tile's native UTM grid and zeroes `water[excl > 0] = 0`.
   * Applies circular morphological opening (`kernel_radius = 2 px` $\implies r = 20\text{ m}$ at 10 m S2), polygonizes via `gdal.Polygonize`, drops components $< \text{min\_area\_m2} = 15,000\text{ m}^2$, transforms to `EPSG:3857`, dissolves overlapping tile polygons via STRtree connected components + `unary_union`, and subtracts `excl_union` (re-enforcing `min_area_m2`).
2. **Step 2 & Diff 1 — Adaptive Geomorphic Corridor Clipping & Reach-Span Filtering (`lines 1028–1088`):**
   * Constructs `build_adaptive_corridor_polygon(active_guide, config=cfg)` by buffering each `geomorphic_regimes` sub-segment (plus `±50 m` end overlap) by `corridor_half_width_m` in `EPSG:3857`, minus `excl_union`.
   * Retains clipped components whose projected longitudinal span along `active_guide` satisfies `span_m >= 300.0 m` **OR** `area >= 250,000.0 m²` (storing discarded ponds/oxbows/wetlands in `Diff1_Discarded_OffChannel_Ponds`).
3. **Step 3 & Diff 2 — Regime-Interpolated Interior Sandbar/Island Filling (`tier3_eradicate_holes`, lines 1096–1126):**
   * Projects each `Step2` polygon's centroid onto `active_guide`, converts WM station to ground km via `scale_ground = reference_ground_length_km / total_wm_km`, looks up `reg.max_island_area_m2`, fills interior rings `<= max_island_area_m2`, and exports filled sandbars (`5,000 m² <= area <= max_island_area_m2`) to `Diff2`. Large bifurcated islands exceeding the regime ceiling (e.g., Majuli, Chongming/Lower Yangtze islands) remain hollow holes until Step 5/6 exterior extraction.
4. **Step 4b — Water-Carved DEM Valley Barrier (`TopographicConstraint.py` + lines 1134–1167):**
   * Calls `detect_valley_confinement(active_guide, dem_vrt_path, proj_crs="EPSG:3857")` and `build_topographic_barrier_polygon(..., barrier_relief_m=30.0, min_barrier_area_m2=2500.0)` in `50 km` chunks with `5 km` overlap where $\Delta Z = Z_{\text{DEM}} - Z_{\text{talweg}} \ge 30.0\text{ m}$.
   * Subtracts `unary_union(s2_polys).buffer(30.0)` so `30 m` DEM discretization noise never blocks satellite-observed water in bedrock gorges (`Guwahati Narrows`, `Haridwar`).
5. **Step 4 & Diff 3 — Distributary Slicing & Whole-Corridor Multi-Pass Gap Bridging (`bridge_channel_gaps`, lines 1172–1254 & `RiverBodyExtractor.py` lines 1563–1858, 1963–2180):**
   * On non-braided reaches (`confinement_type != "braided"` and `corridor_half_width_m < 8,000 m`), runs `slice_distributary_mouths` on polygons $\ge 500,000\text{ m}^2$ (`max_mouth_width_m=280 m`, `min_divergence_angle_deg=30°`), protecting branches that carry $\ge 1.0\text{ km}^2$ of downstream water or reconverge within `15.0 km`.
   * Executes `bridge_channel_gaps` with **`_bridge_w_fn = 0.25 * reg.bridge_width_m`** (note hidden `0.25` factor!), `welding_buffer_m = max(15.0, 1.5 * cell_size_m)`, `max_bridge_gap_m = 35,000.0 m`, `min_braid_area_m2 = 30,000.0 m²`, `min_braid_char_width_m = 25.0 m`, 6-pass multi-hop lateral braid bridging (`<= reg.max_braid_gap_m`), longitudinal barrage bridging (`uncovered = guide_line.difference(network)`), and sequential station-sorted span bridging, clamped against `mountain_barrier` and `excl_union`, selecting dominant polygon via `_ensure_single_polygon`.
6. **Step 5 & Diff 4 — Adaptive Channel Belt Closing (`close_channel_belt_envelope`, lines 1259–1298 & `RiverBodyExtractor.py` lines 2182–2458):**
   * Fills remaining interior rings, subtracts barrier (`difference(guide.buffer(50.0))`), intersects `adaptive_corridor_poly`, simplifies by `15.0 m`, and runs morphological closing `buffer(+r).buffer(-r)` longitudinal + lateral per reach bracket.
   * **Audited V1 Code Defect Here (`RiverBodyExtractor.py:2268`):** Inside `close_channel_belt_envelope` when `closing_radius_m == "adaptive"`, `is_adaptive` iterates over global `REACH_TABLE` cleanly *if* `set_active_river_config(cfg)` mutated `REACH_TABLE[:]` in place (which line 888 does!), **but** lines 2381 and 2436 hardcode `guide_line.distance(g) <= 10_500.0` (meaning isolated MultiPolygon components $>10.5\text{ km}$ from the centerline in `20–22 km` mega-braidplains would be filtered out if disconnected prior to outer shell closing), and line 2392 hardcodes `max_island_area_m2=2_000_000.0` instead of the regime ceiling! Strips final ring via `Polygon(clean_poly.exterior)` minus `excl_union`.
7. **Step 6 — Medial-Axis & Transverse Exterior Split (`derive_banklines_transverse_cross_sections`, lines 1303–1327):**
   * Extracts `Step5_Pruned_Channel_Envelope` exterior ring, builds Voronoi medial-axis centerline (`step_m = 100.0 m`, `corridor_width_m = 2 * max_hw + 4000.0`), and splits into continuous `Step6_Raw_Left_Bank`, `Step6_Raw_Right_Bank`, and `Step6_Raw_Centerline`.
8. **Steps 7 & 8a/8b/8c — Terminal Clip & Four-Tier Topological/Geomorphic Loop Pruning (`lines 1334–1468`):**
   * **Step 7 (`_clip_bankline_to_guide_span` & `trim_terminal_cross_channel_cap`):** Clips Jordan wrap-around caps to `[500.0 m, guide.length - 2000.0 m]`, trims head/tail J-hooks in outer `3%` windows (`min(max(25, 0.03n), n//3)`) curling $> 40\text{ m}$ backward, and enforces downstream monotonicity within `15 m` tolerance.
   * **Step 8a (`prune_dimensionless_confluence_loops`, `Diff8`, `Step4c`):** Severs dead-end tributary/canal pockets where mouth ratio $\xi = \|P_j - P_i\| / L_{\text{arc}} \le 0.18$ AND longitudinal progress ratio $\eta = |s_j - s_i| / L_{\text{arc}} \le 0.18$ with `max_mouth_width_m = 1500.0 m`, `min_loop_length_m = 500 m`, `max_loop_length_m = 65,000 m`. Disabled automatically if `is_mountain_gorge`.
   * **Step 8b (`prune_macro_paleochannel_loops`, `Diff6`):** Tests departures exceeding `macro_loop_departure_ceiling_m` using Water Density Discrimination $\rho_{\text{water}} = \text{Area}(\text{Step2} \cap \Omega_{\text{loop}}) / \text{Area}(\Omega_{\text{loop}}) < \rho_{\min}$ (`0.15` from YAML), building a curvilinear resection curve up to `max(1800, 0.85 * reg.corridor_half_width_m)`, enforcing an **Active-Channel Non-Cutting Invariant** (`wet_cut_len <= max(1500 m, 0.25 * resect_len)` on non-Ganga rivers) and opposite-bank clearance $\ge 150\text{ m}$.
   * **Step 8c:**
     * `prune_hairpin_loops` (`max_neck_width = 250 m`, `min = 400 m`, `max = 5000 m`, `max_passes = 4`).
     * `enforce_streamline_momentum_bankline` (`max_throat_width_m = 800 m`, retrograde $\Delta s \le 0$ & inward hooks $\eta < 0.25, \xi \le 0.35$).
     * `prune_dry_tentacle_spikes` (acute needle vertices $< 35^\circ$ and narrow U-turns `< 250 m` outside water $+25\text{ m}$).
     * `_tighten_mid_corridor_dry_bulges` (`wet_anchor_tol_m = 200.0 m`, `min_bulge_dist_m = 750.0 m`, `max_chord_m = 15,000 m`, `sub_line.length >= 1.25 * chord_len`, `rho_water < 0.08`).
9. **Step 9 — Smoothing, Outer Wet-Boundary Snapping, Exclusion Routing & Dynamic UTM QA Gate (`lines 1473–1675`):**
   * `smooth_bankline_two_step`: resolution-scaled DP simplification (`0.8 * cell_size` alluvial = `8 m`; `min(0.4 * cell_size, 4 m)` gorge) + 1 Chaikin `[0.75, 0.25]` corner cut on alluvial reaches (no Chaikin in gorges) + `untangle_bankline_self_intersections`.
   * `snap_bankline_to_outer_wet_boundary`: caller passes `max_search_dist_m = 2500.0 if max_hw >= 15000 else 120.0`, `densify_step_m = 40.0 m`, `tolerance_m = 20.0 m`, **HOWEVER line 3946 inside `RiverBodyExtractor.py` silently clamps `effective_max_dist = min(float(max_search_dist_m), 40.0)`**!
   * Re-runs post-snap `prune_hairpin_loops` (`250 m / 350–4000 m`), terminal cap clip, `_route_outside_neg_controls` (`25.0 m` buffer ring routing), `enforce_non_crossing_banks` (`cfg.spatial_filters.min_channel_clearance_m`), and strict upstream $\to$ downstream orientation.
   * **`count_utm_tentacles` Dynamic UTM QA Gate (`join_full_corridor_banklines.py:920–958`):** Scans every vertex pair in true UTM meters checking `500 m <= L_UTM <= 40,000 m`, `neck_UTM <= 750 m`, `neck_UTM / L_UTM <= 0.16`, non-guide-crossing; excises any tiny residual tentacles with mouth `< 3,500 m` (up to 3 passes), checks `is_simple == True`, `cross_bank_intersections == 0`, `neg_control_violations == 0`, and computes `Step2` wet-edge alignment (`P50, P90, mean, % <= 50 m, % <= 100 m`).

### 5.2 Complete 24-Layer Auditable File Geodatabase Schema (`extract_corridor_full_9step.py`)

| # | Exact Feature Class Name | Type | Description in Audit FileGDB |
| :-: | :--- | :---: | :--- |
| 01 | `Tile_Footprints_and_Otsu_Stats` | Polygon | Tile bounds, scene count, raw/used MNDWI & NDVI Otsu thresholds, missing %, raw polygon count |
| 02 | `Step1_Raw_Water_Polygons` | Polygon | Seamless STRtree-dissolved water polygons ($\ge 15,000\text{ m}^2$) after negative-control zeroing & r=2 px opening |
| 03 | `Step2_Reach_Span_Filtered` | Polygon | Active channel water intersecting adaptive corridor (`span >= 300 m` or `area >= 0.25 km²`, holes preserved) |
| 04 | `Diff1_Discarded_OffChannel_Ponds` | Polygon | Discarded floodplain lakes, oxbows, ponds, and small isolated wet pockets (`Solidification Audit`) |
| 05 | `Step3_Solid_Bankfull_Polygons` | Polygon | Active water after regime-aware interior island/sandbar filling (`<= max_island_area_m2`) |
| 06 | `Diff2_Filled_Islands_and_Sandbars` | Polygon | Individual filled mid-channel bars and islands (`5,000 m²` to `max_island_area_m2`) |
| 07 | `Step4b_Topographic_Barrier` | Polygon | Copernicus GLO-30 DEM valley walls ($\Delta Z \ge 30\text{ m}$), carved by `Step2` water `+ 30 m` (written if present) |
| 08 | `Step4_Unified_Corridor_Envelope` | Polygon | Single dominant bridged whole-corridor channel polygon |
| 09 | `Diff3_Corridor_Bridge_Connectors` | Polygon | Synthetic lateral braid & longitudinal barrage/gap connectors (`Connector_Type`, `Gap_Length_m`) |
| 10 | `Step5_Pruned_Channel_Envelope` | Polygon | Adaptive morphologically closed outer channel belt hull |
| 11 | `Diff4_Pruned_Lateral_Stubs` | Polygon | Lateral stubs/spurs pruned between Step 4 and Step 5 ($\text{Step4} \setminus \text{Step5}$, area $\ge 500\text{ m}^2$) |
| 12 | `Step6_Raw_Left_Bank` | Polyline | Raw exterior Left Bank polyline prior to terminal/loop pruning |
| 13 | `Step6_Raw_Right_Bank` | Polyline | Raw exterior Right Bank polyline prior to terminal/loop pruning |
| 14 | `Step6_Raw_Centerline` | Polyline | Raw Voronoi medial-axis centerline derived from `Step5` |
| 15 | `Diff8_Severed_Confluence_Loops_LB` | Polyline | Severed Left Bank tributary/canal loops ($\xi, \eta$, `Mouth_m`, `Length_km`) |
| 16 | `Diff8_Severed_Confluence_Loops_RB` | Polyline | Severed Right Bank tributary/canal loops ($\xi, \eta$, `Mouth_m`, `Length_km`) |
| 17 | `Step4c_Identified_Canals_Tributaries` | Polygon | Enclosed polygons of severed Step 8a canals and tributaries |
| 18 | `Diff6_Snipped_Hairpin_Macro_Loops_LB` | Polyline | Macro-paleochannel resections & streamline momentum hooks removed on Left Bank |
| 19 | `Diff6_Snipped_Hairpin_Macro_Loops_RB` | Polyline | Macro-paleochannel resections & streamline momentum hooks removed on Right Bank |
| 20 | `Step8_Pruned_Left_Bank` | Polyline | Clean Left Bank prior to Step 9 smoothing & wet-boundary snapping |
| 21 | `Step8_Pruned_Right_Bank` | Polyline | Clean Right Bank prior to Step 9 smoothing & wet-boundary snapping |
| 22 | `Step9_Final_Smoothed_LB` | Polyline | **Final QA-certified Left Bank** (`Length_UTM_km`, `Is_Simple`, `N_Tentacles`, `WaterEdge_P50_m`/`P90_m`) |
| 23 | `Step9_Final_Smoothed_RB` | Polyline | **Final QA-certified Right Bank** (`Length_UTM_km`, `Is_Simple`, `N_Tentacles`, `WaterEdge_P50_m`/`P90_m`) |
| 24 | `Step9_Final_Smoothed_Centerline` | Polyline | **Final smoothed river centerline** |

---

## 6. Part 2 Modules: Kinematics, 29-Field Morphodynamics, Process Regimes & ML Forecasting

Version 1 provides **two distinct Part 2 workflows**:
1. **CLI Fixed-Datum Migration Kinematics (`scripts/run_corridor_tile_extraction.py`, `compute_multi_year_migration_kinematics`, lines 926–1127):**
   * Loads `stations_500m.geojson`, transforms banklines on the fly to each station's local UTM EPSG (`EPSG:326xx/327xx`), casts two-sided orthogonal transects of half-length `max(corridor_half_width_m + 2500.0, 6000.0)`, measures signed positive distances $d_{L,i}(t)$ along left normal $\hat{n}_L = (-t_y, t_x)$ and $d_{R,i}(t)$ along right normal $\hat{n}_R = (t_y, -t_x)$ picking the closest positive ray intersection (`_signed_transect_offset`), and computes `NSM_Left_m`, `EPR_Left_m_yr`, `NSM_Right_m`, `EPR_Right_m_yr`, `Width_y1_m`, `Width_y2_m`, and `Delta_Width_m` cleanly in true UTM meters.
2. **ArcGIS Pro Toolbox (`RiverAnalysisTools.pyt` Tools 1–6 + `scripts/BanklineMorphometrics.py`, `ChannelDynamicsCalculator.py`, `RiverMigrationForecaster.py`, `RiverSummaryStatistics.py`):**

### 6.1 Tools 1 & 2: Baseline Casting & DSAS Rates (`RiverAnalysisTools.pyt` lines 44–1005 & 1563–1862)
* **Requires Projected Coordinate System (`sr.type == "Projected"`).**
* **Auto-Morphometry (`auto_detect_optimal_morphometry`):** Samples 200 stations along the most recent right bank to set `offset = round(max(1.35 * W_mean, 1500), -2)`, `b_smooth = round(max(4 * W_mean, 4000), -2)`, `length = round(offset + 1.45 * W_p95 + 500, -2)`, and `t_smooth = round(max(15 * W_mean, 15000), -2)`.
* **Envelope-Based Right-Bank Baseline (`generate_geopandas_baseline`):** Buffers all simplified (`25 m`) historical banklines by `offset`, dissolves into a corridor polygon, extracts the right flank exterior arc avoiding end-caps, prunes hairpin notches ($\cos\theta < -0.2$), extends ends linearly by `min(0.5 * offset, 500 m)`, and smooths via ArcPy `PAEK`.
* **Adaptive De-Conflicted Transects (`create_parallel_transects` & `main` lines 864–964):** Casts rays perpendicular to a smoothed orientation baseline (`>= 15,000 m` PAEK) every `spacing` (default `100 Meters` in UI), keeps only transects intersecting **all** left and right survey dates, and solves a greedy maximum-degree pruning loop so **0 transects cross** (`g1.crosses(g2) == False`).
* **DSAS Metrics (`process_bank_rates` lines 684–752):** Computes `NBM_<y1>_<y2>_{L,R}_m`, `EPR_{L,R}_m_yr`, unweighted OLS `LRR_{L,R}_m_yr` + `LRR_{L,R}_R2`, and inverse-variance weighted `WLR_{L,R}_m_yr` + `WLR_{L,R}_R2` + `WLR_{L,R}_SE` using weights $w_i = 1/\sigma_i^2$ (`uncy` column defaulting to **`10.0 m`** when absent). Tool 2 computes custom pairwise `NBM` and `EPR` combinations using nearest distance (`dist < existing`) on multi-hit transects.

### 6.2 Tool 3: 29 Morphodynamic Attributes Across 7 Families (`scripts/BanklineMorphometrics.py`)

Evaluates center position $C(s,t) = \frac{1}{2}(d_L + d_R)$ and width $W(s,t) = |d_L - d_R|$ across survey years at the most recent year (`recent_yr = years[-1]`), populating **29 fields** (module docstring still states "26"):
1. **Kinematics & Temporal Trends:** `C_curr_m`, `W_curr_m`, `Vel_C_m_yr`, `Accel_C_m_yr2`, `Vel_W_m_yr`, `Disp_Volatility` ($\text{std}(\Delta C)$), `Historical_LRR_R2`, `WLR_C_m_yr`, `WLR_C_R2`.
2. **3-Point Circumcircle Menger Curvature:** Raw unsmoothed 3-point Menger curvature (`Curv_Center_1_m`, `Curv_LB_1_m`, `Curv_RB_1_m`), `Radius_Rc_m = min(1/|\kappa|, 50000.0)`, and Hickin–Nanson bend ratio `Hickin_Rc_W = min(R_c / \max(10.0, W), 50.0)`.
3. **Upstream Phase-Lag Advection:** `Curv_Lag_Up1..5` (rolled 1–5 transect indices upstream) and `Curv_Grad` (`np.gradient(curv_center)`).
4. **Local Sinuosity & Bend Phase:** Window (`k_win = 5` transects) arc-to-chord `Sinuosity_Local`, `Deflect_Angle_deg`, and curvature inflection-bounded `Bend_Rel_Pos` $\in [0, 1]$.
5. **Width Normalization & Migration Asymmetry:** `Norm_Width` ($W / \bar{W}$) and `Asymmetry_Ratio = clip((ΔL − ΔR)/(|ΔL| + |ΔR| + 1e-3), -1, 1)`.
6. **Meander Neck Cutoff Proximity:** `Neck_Dist_m = min(|i-j| > 15) ||C_i - C_j||` (capped at `10,000 m`) and `Neck_Width_Ratio = min(50.0, Neck_Dist_m / max(W, 10.0))`.
7. **Spatial Variability & Geodetic Factor:** `Spatial_Var_Disp` (variance of `v_curr` over `±5` transects) and `Scale_Correction_k` ($1/\cosh(\text{clip}(y / 6378137, -1.5, 1.5))$ when Web Mercator, else `1.0`).

### 6.3 Tool 4: Fluvial Regime, Hazard & Evolution Classifier (`scripts/ChannelDynamicsCalculator.py`)
At every transect and resolved NBM period (`Width_Change = -(NBM_L + NBM_R)`, `Migration = (NBM_L - NBM_R)/2`), defines bank states against `stable_threshold = 0.25 * std(NBM)` and degree bins `< 1σ (Slight)`, `< 2σ (Moderate)`, `>= 2σ (High)`:
* `Fluvial_Regime_<period>`: Hierarchical tree combining `Neck_Width_Ratio` (`< 1.2` Critical Meander Cut-off Threat, `< 2.0` High Constriction, `< 3.5 & Width_Change > 15 m` Chute Cut-off), `Accel_C > 2.0`, `Hickin_Rc_W` (`2.0..3.2` Hickin–Nanson Peak Erosion, `< 2.0` Tight Bend Retardation, `> 3.2` Bend Sweep), bilateral widening/incision, pinned valley margins, and equilibrium.
* `Stability_Hazard_<period>`: Additive `hazard_score` from `Degree_M` (0–3), `Degree_W` (0–3), `Neck_Width_Ratio` (`+4` if `< 1.2`, `+2` if `< 2.0`), `Accel_C` (`+2` if `> 5.0`, `+1` if `> 1.0`), and `Hickin_Rc_W in [2.0, 3.2]` (`+1`), mapping to `Critical Hazard (>= 6)`, `High Hazard (4–5)`, `Moderate Hazard (2–3)`, `Low Hazard (1)`, `Stable (0)`.
* `Planform_Mech_<period>`: Classifies `Meander Neck Choking / Cut-off`, `Chute Cut-off Channeling`, `Rotational Bend Expansion`, `Pinned Valley Margin Confinement`, `Translational Meander Sweep`, `Symmetrical Reach Aggradation`, `Uniform Channel Constriction`, `Static Channel Equilibrium`, or `Lateral Bank Shift`.

### 6.4 Tools 5 & 6: 6-Model Hindcast Tournament, Multi-Horizon Forecasting & Summary Engine
* **`RiverMigrationForecaster.py`:** Builds pairwise transition samples $(t_1 \to t_2)$ using 31 features (`[c1, w1, vc, vw, dt, c_up1, c_dn1, c_curv, w_up1, w_dn1] + 21 MORPH_FIELDS`) to predict $(\Delta C, \Delta W)$ so predicted Left/Right banks $(C \pm W/2)$ with floor `W >= 100.0 m` never invert along each transect.
  * Evaluates 6 models on hindcast holdout (`t2 == last_yr, t1 == prev_yr`): `Persistence`, `Ridge (alpha=10)`, `RandomForest (n=100, depth=8)`, `HistGradientBoostingRegressor (lr=0.06, iter=250, leaves=15, min_leaf=50, l2=10)`, `KinematicKalmanFilter` (2-state `[pos, vel]` forward filter `q_var=3, r_var=400`), and `MLPRegressor ((64, 32), early_stopping=True)`.
  * Retrains the selected model on 100% of samples, projects `horizons` (default `2026;2030;2035;2040;2050`), constructs `Out_Hazard_Corridor` (`rmse_h = base_rmse * clip((dt/4)^0.22, 0.70, 1.30)`, `buf_dist = max(300.0, 1.96 * rmse_h)` for 95% CI), and generates `MultiTier_Risk_Zoning_2050` (Tier 1 active channel, Tier 2 `1σ` 68% CI `max(150, rmse)`, Tier 3 `2σ` 95% CI `max(300, 1.96*rmse)`).
* **`RiverSummaryStatistics.py`:** Writes 5 ArcGIS standalone GDB tables and CSVs (`Summary_Stats_Historical_Rates_and_Widths`, `Morphometrics_Kinematics`, `Regimes_and_Hazards`, `Forecast_Projections`, `Master_Executive_Summary_Statistics`) and optionally triggers `ModelInsightPlotter.generate_all_model_insights` (8 figures).

---

## 7. Master Parameter Catalog (Active vs. Hardcoded vs. Dormant / Unwired)

Status Tags: `ACTIVE_YAML` (configured per river/regime in YAML and consumed at runtime) | `ACTIVE_CLI` (configured via CLI/Datum spec) | `HARDCODED_CONSTANT` (baked into Python code; requires code edit to tune) | `DORMANT_UNWIRED` (defined/validated or computed/exported, but **never read or applied downstream**) | `BUG_OVERRIDE` (silently overridden or contradicted in another module).

### 7.1 Table 7.1 — Declarative YAML & Stage 0–3 Parameters

| Parameter / Output Layer | Location (File : Line) | Value / Range | Physical Role | V1 Status |
| :--- | :--- | :--- | :--- | :--- |
| `corridor_half_width_m`, `max_braid_gap_m`, `max_braid_dist_from_guide_m`, `macro_loop_departure_ceiling_m`, `closing_longitudinal_m`, `closing_lateral_m`, `max_island_area_m2`, `bridge_width_m`, `confinement_type` | `rivers/*/config.yaml`, `extract_corridor_full_9step.py` | Regime-specific | Regime geometry & bridging controls in Steps 2–8b | `ACTIVE_YAML` (Note: `bridge_width_m` scaled by `0.25x` on L1196) |
| **`max_braid_proximity_m`** | `utils_config.py:142`, all `config.yaml` | `400 – 5,000 m` | Schema-validated lateral proximity field | **`DORMANT_UNWIRED`** (Zero calls in `extract_corridor_full_9step.py`; only accessor `get_max_braid_proximity` is unused) |
| **`step2_max_prox_m`** | `utils_config.py:150`, all `config.yaml` | `250 – 1,800 m` | Legacy Step 2 proximity limit | **`DORMANT_UNWIRED`** (Never read by `extract_corridor_full_9step.py` Step 2) |
| **`is_mountain_gorge`** (YAML per-regime) | `utils_config.py:151`, all `config.yaml` | `false` on all 4 | Flags gorge reaches to disable hairpin/confluence pruning & Chaikin | **`BUG_OVERRIDE` / Partially Unwired** (`extract_corridor_full_9step.py:1138` overwrites `is_mountain_gorge` from whole-river `detect_valley_confinement()`, only YAML `prune_macro_paleochannel_loops:4128` reads per-station flag!) |
| **`max_transect_channel_width_m`** | `utils_config.py:166`, all `config.yaml` | `15,000 – 25,000 m` | Upper bound for cross-channel transects | **`DORMANT_UNWIRED`** (Ignored in Step 6 which uses `2 * max_hw_global + 4000`, and unused in `run_corridor_tile_extraction.py`) |
| **`year_defaults.default_sensor`** (`LANDSAT_5 / 7`) | `utils_config.py:22,177` | Enum w/ 6 sensors | Select Landsat 5/7 for pre-2016 decades | **`DORMANT_UNWIRED`** in Track 1 (`stage01_ingest_and_snap.py` hardcodes `sentinel-2-l2a`; only GEE JS template switches `<2015`) |
| `Stage0: res_deg, stride, closing_iterations, belt_cost_scale, dry_land_cost` | `generate_river_static_datum.py:88-90,282,449` | `0.001°`, `3`, `4` (`1` Yangtze), `2.5` (`80`), `150` (`2000`) | WorldCover Dijkstra hydrographic centerline routing | `ACTIVE_CLI` |
| `Stage1: S2_BANDS, GRA_NearestNeighbour, max_dates` | `stage01_ingest_and_snap.py:29,423,439`, `run_nogee_corridor.py:735` | 6 bands (no `B12`), NN warp, 5 dates | Sentinel-2 L2A STAC streaming (avoids nodata smearing) | `HARDCODED_CONSTANT` |
| `Stage2: SCL mask classes, green floor, min_missing_pct, LS max_scenes` | `stage02_mask_and_composite.py:25,107`, `run_nogee_corridor.py:92-93` | `{0,1,2,3,7,8,9,10,11}`, `>=0.02`, `2.0%`, `2` LS scenes | Cloud/shadow masking + Planetary Computer L8/9 void infill | `HARDCODED_CONSTANT` |
| `Stage2 indices: AWEIsh, AWEInsh` | `stage02_mask_and_composite.py:343-376` | Falls back `swir2 = swir16` | Shadow/non-shadow water indices | **`DORMANT_UNWIRED`** (Computed in Stage 2, never used in Stage 3) |
| `Stage3: seed_radius_m, corridor_seed_radius_m, base_seed_mask, hysteresis` | `run_nogee_corridor.py:280-281`, `stage03:274-328` | `250/600 m`, `4000/12000 m`, `NDVI<0.15 & B11<0.18`, `T_w - 0.05` | Dynamic corridor-seeded 256-bin Otsu + 8-connected water propagation | `HARDCODED_CONSTANT` (stepped at `max_hw >= 15,000 m`) |
| **Raster Bands 1–3 & 5–10 + `*_nogee_dem.tif` (`slope_deg`, `hand_m`)** | `stage03:43-56`, `extract_corridor_full_9step.py:294` | 9 mask bands + 2 terrain bands | MNDWI, NDVI, BSI, veg, bare, built, dw_bare, dw_label, n_obs, per-tile slope/HAND | **`DORMANT_UNWIRED`** (`_vectorize_tile_mask_to_3857` reads **ONLY Band 4 `water`**!) |

### 7.2 Table 7.2 — 9-Step Vector Engine & Part 2 Parameters

| Parameter / Module | Location (File : Line) | Value | Physical Role | V1 Status |
| :--- | :--- | :--- | :--- | :--- |
| `kernel_radius`, `min_area_m2` | `extract_corridor_full_9step.py:879-880` | `2 px`, `15,000 m²` | Step 1 disk opening & minimum water polygon | `ACTIVE_CLI` (Defaults `2 px / 15,000 m²` NOT scaled by raster resolution; `compute_sensor_scaled_params` in `RiverBodyExtractor:321` is unused here!) |
| Step 2 span/area gate | `extract_corridor_full_9step.py:1051` | `span >= 300 m` or `area >= 250,000 m²` | Active channel vs. floodplain pond filter | `HARDCODED_CONSTANT` |
| Step 4b DEM barrier & water carving | `extract_corridor_full_9step.py:1143-1148` | `barrier_relief_m = 30.0 m`, carve `+30.0 m` | Prevents valley ridge shortcuts without pinching gorges | `HARDCODED_CONSTANT` |
| Step 4 `_bridge_w_fn`, `max_bridge_gap_m` | `extract_corridor_full_9step.py:1196,1211` | `0.25 * bridge_width_m`, `35,000 m` | Corridor gap connector thickness & max dry/cloud bridge | `HARDCODED_CONSTANT` (`0.25` silent multiplier!) |
| Step 4 `slice_distributary_mouths` | `extract_corridor_full_9step.py:1185-1188` | `mouth <= 280 m`, `ang >= 30°`, `look = 15 km` | Severs canal/distributary mouths on non-braided reaches | `HARDCODED_CONSTANT` |
| Step 5 internal component gate & island cap | `RiverBodyExtractor.py:2381,2392` | `dist <= 10,500 m`, `max_island = 2.0 km²` | MultiPolygon belt retention & internal hole fill | `HARDCODED_CONSTANT` / **`BUG_OVERRIDE`** against `22 km` corridors |
| `TopographicConstraint.detect_longitudinal_regimes(mode="unilateral")` | `TopographicConstraint.py:586-716` | `(350, 1000 m)` flanks, `2 km` median | Automated asymmetric left/right confinement & gorge classifier | **`DORMANT_UNWIRED`** (Never called by `extract_corridor_full_9step.py`) |
| `FluvialChannelClassifier.classify_water_features` | `FluvialChannelClassifier.py:141-283` | `score >= 0.55` Keep, "Default to Keep" | Multi-evidence natural vs. artificial canal classifier | **`DORMANT_UNWIRED`** (Never called by `extract_corridor_full_9step.py`) |
| Step 7 terminal clip & J-hook filter | `extract_corridor_full_9step.py:473-544,1334` | `start = 500 m`, `end = 2,000 m`, `3%` window `> 40 m` | Strips end-caps & backward terminal hooks | `HARDCODED_CONSTANT` |
| Step 8a confluence loop pruning | `extract_corridor_full_9step.py:1348`, `RBE:3288` | `max_mouth = 1,500 m`, `xi <= 0.18`, `eta <= 0.18` | Prunes off-stem tributary/canal loops | `HARDCODED_CONSTANT` |
| Step 8c hairpin, momentum, dry bulge | `extract_corridor_full_9step.py:560-563,1418-1440` | Hairpin `250/400-5000 m`, Momentum `800 m`, Bulge `200/750/15000 m`, `rho < 0.08` | Removes spikes, backward folds & dry terrace bulges | `HARDCODED_CONSTANT` |
| **Step 9 `snap_search_m` vs `effective_max_dist`** | `extract_corridor_full_9step.py:1518`, `RBE:3946` | Caller: `120 / 2500 m`; Callee: **`min(..., 40.0)`** | Outer wet-boundary vertex snap search distance | **`BUG_OVERRIDE`** (Line 3946 caps all searches at **`40.0 m`**!) |
| Tool 0 (`RiverAnalysisTools.pyt`) `"Sentinel-1 SAR (10m)"` | `RiverAnalysisTools.pyt:1098` | UI dropdown choice | SAR extraction option in ArcGIS Pro Tool 0 | **`DORMANT_UNWIRED`** (Not supported in 9-step or No-GEE STAC engine) |
| Part 2 `uncy` fallback, `Scale_Correction_k` | `RiverAnalysisTools.pyt:623`, `BanklineMorphometrics.py:68,189` | `10.0 m`, `1/cosh(y/R)` | DSAS WLR positional weights & Web Mercator distortion factor | `HARDCODED_CONSTANT` / **`DORMANT_UNWIRED`** (`scale_k` saved as column, never multiplied onto metrics!) |
| Part 2 Forecaster minimum width, `MORPH_FIELDS` | `RiverMigrationForecaster.py:80,285,598,704-705` | `W >= 100 m`, `21` recent-year features, `1.96 * rmse_h` | Width floor, morphometric predictors, 95% CI envelope | `HARDCODED_CONSTANT` (Temporal leakage & `100 m` gorge inflation) |
| `RiverSummaryStatistics.py` metrics & fallback table | `RiverSummaryStatistics.py:128-138,252,346-352,525-547` | Hardcoded `2000_2024`, `509.5 m`, `771.4 m`, `369.91 km²` | Summary GDB tables & CSV export | `HARDCODED_CONSTANT` (Breaks zero-code generalization to arbitrary epoch ranges) |

---

## 8. Verified Version 1 Empirical Benchmarks & Automated Test Suite

### 8.1 Cross-Continental 9-Step Extraction Benchmarks (All 4 Approved Rivers)

| River & Track (Year) | Datum Length (UTM km) | Tiles / Source | Step 1 Raw Water ($\text{km}^2$) | Step 2 Active Water ($\text{km}^2$) | Step 5 Belt Area ($\text{km}^2$) | LB / RB Length (UTM km) | Wet-Edge P50 LB / RB (m) | Wet-Edge P90 LB / RB (m) | $\le 50\text{ m}$ LB / RB (%) | Min Clear (m) | Tentacles / Crossings / NegCtrl Viol. |
| :--- | :---: | :---: | ---: | ---: | ---: | :---: | :---: | :---: | :---: | ---: | :---: |
| **Ganga (2020 Legacy N-Tile Splice)** | `1,770.80` | 17 Tiles | — | — | — | `1,985.68 / 1,912.89` | — | — | — | `32.48` | **`0 / 0 / 0`** |
| **Ganga (2022 Legacy Benchmark Splice)** | `1,770.80` | 4-Seg Splice | — | — | — | `2,087.87 / 2,004.45` | — | — | — | — | **`0 / 0 / 0`** |
| **Brahmaputra–Jamuna (2022 No-GEE 9-Step)** | `938.72` | 22 (`50×6 km`) | `3,522.68` | `3,036.06` | `9,486.98` | `1,180.19 / 1,204.89` | `13.24 / 12.90` | `165.94 / 166.68` | `76.75 / 76.72` | `346.23` | **`0 / 0 / 0`** |
| **Brahmaputra–Jamuna (2022 GEE 9-Step)** | `938.72` | 7 GEE Tiles | `3,558.20` | `2,982.02` | `9,432.26` | `1,197.77 / 1,208.55` | `13.48 / 13.39` | `210.09 / 170.97` | `74.36 / 76.12` | `513.15` | **`0 / 0 / 0`** |
| **Brahmaputra–Jamuna (2024 N-Tile Splice)** | `938.72` | 7 Tiles | — | — | — | `1,108.90 / 1,159.01` | — | — | — | `571.79` | **`0 / 0 / 0`** |
| **Middle–Lower Yangtze (2022 No-GEE 9-Step)** | `1,402.00` | 27 (`60×6 km`) | `7,195.58` | `3,644.12` | `5,420.11` | `1,745.85 / 1,597.17` | `12.11 / 12.30` | `95.22 / 79.12` | `85.34 / 86.79` | `278.16` | **`0 / 0 / 0`** |
| **Ucayali–Upper Amazon (2022 No-GEE 9-Step)** | `1,278.60` | 24 (`60×6 km`) | `1,835.09` | `1,588.23` | `2,419.03` | `1,764.67 / 1,737.41` | `11.57 / 11.71` | `21.85 / 22.94` | `93.70 / 92.45` | `69.77` | **`0 / 0 / 0`** |

**Verified Multi-Epoch CLI Migration Kinematics (`outputs/<river>/migration_*/migration_summary.json`):**
* **Ganga (`2020 → 2022`):** `3,325 / 3,591` valid 500 m transects (`92.59%`), mean belt width `1,830.5 m` (2020) $\to$ `1,572.2 m` (2022), median `EPR = +6.90 m/yr` (LB) / `+4.54 m/yr` (RB), `P95 |EPR| = 1,086.86 / 808.42 m/yr`.
* **Brahmaputra–Jamuna (`2022 → 2024`):** `1,832 / 1,878` valid 500 m transects (`97.55%`), mean belt width `7,467.1 m` (2022) $\to$ `8,071.6 m` (2024), median `EPR = +33.11 m/yr` (LB) / `+23.66 m/yr` (RB), `P95 |EPR| = 2,123.60 / 2,498.82 m/yr`.

### 8.2 Controlled No-GEE vs. GEE Parity Gate (`stage04_qa_gate.py` — 4 Ganga Reaches, `2022`)

From [nogee_vs_gee_parity_metrics.csv](file:///C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/nogee_vs_gee_parity_metrics.csv):

| Benchmark Reach | UTM EPSG | Grid Shift (m) | GEE vs No-GEE Missing (%) | MNDWI Otsu GEE / No-GEE | Water IoU | Water Agreement (%) | LB P50 Offset (m) | RB P50 Offset (m) | Tentacles / Crossings |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: | ---: | :---: |
| `gorge_test` | `32644` | `0.0` | `4.410 / 0.921` | `-0.0249 / -0.0117` | `0.8753` | `99.9057%` | `18.27` | `13.84` | `0 / 0` (PASS) |
| `piedmont_test` | `32644` | `0.0` | `4.922 / 0.036` | `0.0449 / 0.0352` | `0.8270` | `99.7789%` | `4.28` | `3.86` | `0 / 0` (PASS) |
| `zamania_test` | `32644` | `0.0` | `3.283 / 0.000` | `0.1750 / 0.1758` | `0.9695` | `99.8790%` | `4.26` | `1.64` | `0 / 0` (PASS) |
| `patna_wide` | `32645` | `0.0` | `2.990 / 0.0004` | `0.1751 / 0.2500` | `0.8489` | `98.4490%` | `5.10` | `5.14` | `0 / 0` (PASS) |

### 8.3 Automated Test Suite (`tests/` — 40 Tests Verified Passing)
* [test_utils_config.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_utils_config.py), [test_utils_crs.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_utils_crs.py), [test_nogee_pipeline.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_nogee_pipeline.py), [test_stage04_qa_gate` / `test_benchmark_parity.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_benchmark_parity.py), [test_brahmaputra_static_datum.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_brahmaputra_static_datum.py), [test_phase6_phase7_extractions.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_phase6_phase7_extractions.py), [test_dual_track_9step.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_dual_track_9step.py), [test_international_rivers_9step.py](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/tests/test_international_rivers_9step.py).

---

## 9. Candid Audit of Version 1 Deficiencies, Unexplored Parameters & Edge Cases

This chapter documents every verified physical, algorithmic, projection, and statistical gap in **Version 1**. For **Paper 1**, this provides an authoritative, transparent *Limitations & Future Work* basis; for **Paper 2** and **Version 2**, it serves as the exact engineering punch-list.

### Domain A — Sensor, Spectral & Hydrologic Physics Deficiencies

1. **D1. 9 of 10 Exported Mask Bands + Tile DEM Ignored Downstream:**  
   `_vectorize_tile_mask_to_3857()` ([extract_corridor_full_9step.py:293](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/extract_corridor_full_9step.py#L293)) extracts **only Band 4 (`water`)**, discarding `Band 1 (MNDWI)`, `Band 2 (NDVI)`, `Band 3 (BSI)`, `Band 5 (veg)`, `Band 6 (bare)`, `Band 7 (built)`, `Band 8 (dw_bare)`, `Band 9 (dw_label)`, `Band 10 (n_obs)`, and tile-level `slope_deg`/`hand_m`. Likewise, `AWEIsh` and `AWEInsh` computed in Stage 2 are unused in Stage 3.
2. **D2. Low-Flow Wetted Perimeter $\neq$ Geomorphic Active Channel (Hydrologic Stage Non-Normalization):**  
   Compositing a fixed calendar window (`season_start_mm_dd..season_end_mm_dd`) without conditioning on **river discharge $Q(t)$ or satellite altimetry water surface height $H(t)$** extracts whichever wetted threads carry low-flow water in that composite year. On gently sloping sandbars ($\tan\beta \sim 1:500$), a $\pm 1\text{ m}$ inter-annual stage shift translates the wetted shoreline by $\sim 500\text{ m}$—producing apparent "accretion/erosion" (and explaining why `P90` wet-edge distance jumps to `113–167 m` on Yangtze/Brahmaputra when Step 5/9 envelopes span dry emergent mid-season braid/point bars!).
3. **D3. Pre-2016 Multi-Decadal Sensor Gap (`1984–2015` Landsat 4/5 TM & 7 ETM+ Unwired in Stage 1):**  
   While `utils_config.py` accepts `LANDSAT_5` and `LANDSAT_7` in `VALID_SENSORS`, `stage01_ingest_and_snap.py` queries only AWS Earth Search `sentinel-2-l2a` (`2015/2016+`). A 20–40 year **Paper 2** archive cannot run end-to-end on Track 1 without native Planetary Computer Landsat C2 L2 primary ingestion (`landsat-c2-l2` for TM/ETM+/OLI) and Landsat-7 SLC-off scan-line gap compositing.
4. **D4. Persistent Monsoon/Tropical Cloud Blindness & Missing `B12 (SWIR2)` Canyon Recovery:**  
   Despite `RiverAnalysisTools.pyt` listing `"Sentinel-1 SAR (10m)"` in the UI dropdown, SAR backscatter water extraction is not implemented in either Track 1 or the 9-step engine. Furthermore, `stage01` does not fetch Sentinel-2 `B12` (`swir22`), causing `stage02` `AWEIsh` to degrade onto `swir16`, while `SCL == 2` + `green >= 0.02` strips deep topographic shadows in steep Himalayan/Andean canyons.

### Domain B — Projection, Topographic & Structural Infrastructure Deficiencies

5. **D5. Planar `EPSG:3857` Metric Distortion ($\sec\phi$) & Mixed Station Units Inside Steps 1–9:**  
   Although `DynamicUTMTransformer` validates lengths and tentacles in true UTM meters at the very end, Steps 1–9 run spatial buffers, area gates (`15,000 m²`, `250,000 m²`, `max_island_area_m2`), gap bridging (`35,000 m`), and closing inside **`EPSG:3857` (Web Mercator)**, where lengths inflate by $\sec\phi = \cosh(y/R)$ ($\approx 1.155\times$ linear / $1.33\times$ area at $30^\circ\text{N}$ Yangtze & Rishikesh). Compounding this, `build_adaptive_corridor_polygon` slices `active_guide` by raw WM meters whereas Steps 3–4 scale stations via `scale_ground = ref_utm_km / guide_wm_km`, creating longitudinal drift between Step 2 regime boundaries and Step 3–4 boundaries on high-sinuosity mid-latitude corridors!
6. **D6. Transverse Dam/Lock Severance & Gorge Component Loss (Fixed for Gezhouba Dam in `688540c`, Remains General Risk on Unwelded Large Dams):**  
   Large concrete dams, ship locks, and wide bridges sever `Step 1` water (`Band 4`) across the full channel width. Previously on the Yangtze (`b9c129c`), steep narrow canyon `Step4b` DEM valley barriers (`Xiling Gorge`, `32.75 km²` upstream of **Gezhouba Dam**) blocked bridging, causing `_ensure_single_polygon()` to drop the upstream reach. Commit `688540c` added Section 5 Generalized Mainstem Component Welding in `bridge_channel_gaps()` (`RiverBodyExtractor.py` & `river_analysis._polygon_engine.py`), bypassing DEM barrier clipping across short dam/barrage spillways ($\le 1,500\text{ m}$) so separated guide-intersecting reaches weld deterministically—though broader `Band 7 (built)` dam awareness remains a V2 target.
7. **D7. Dormant YAML Controls, Unwired Modules & Silent Code Overrides:**  
   Four major misalignments exist inside `RiverBodyExtractor.py` and `extract_corridor_full_9step.py`:
   * Validated YAML fields `max_braid_proximity_m`, `step2_max_prox_m`, and `max_transect_channel_width_m` are never read.
   * `extract_corridor_full_9step.py:1138` replaces YAML per-regime `is_mountain_gorge` with a single whole-corridor scalar from `detect_valley_confinement()`, diluting local gorges (Three Gorges / Rishikesh) across `1,500 km` of flat plains.
   * Already-coded `TopographicConstraint.detect_longitudinal_regimes(mode="unilateral")` (decoupled left/right bluff vs. floodplain widths `w_left_m != w_right_m`) and `FluvialChannelClassifier.py` ("Default to Keep" canal vs. anabranch scorer) sit unwired.
   * Inside `snap_bankline_to_outer_wet_boundary()` (`RiverBodyExtractor.py:3946`), `effective_max_dist = min(float(max_search_dist_m), 40.0)` silently vetoes the `120 m` / `2,500 m` search distance computed in `extract_corridor_full_9step.py:1518`; and `close_channel_belt_envelope` (`RiverBodyExtractor.py:2381,2392`) hardcodes `10,500 m` distance and `2.0 km²` island cap despite `22 km` corridors and `120 km²` island settings.
8. **D8. Static 2021 WorldCover Datum & Manual Rectangular Negative Controls:**  
   On mega-deltas, floodplains with dense aquaculture ponds (Paizhouwan, Yangtze), or branching anabranches (Majuli / Marañón), Stage 0 requires manual `waypoints_lonlat` and axis-aligned `avoid_boxes_wgs84` rectangles rather than watershed/lake hydrography. Moreover, a single **2021** WorldCover centerline can sit outside a `2021 ± 3.5 km` corridor during a **1990** or **2008** avulsion (`Kosi`, `Ucayali`, `Brahmaputra`).

### Domain C — Hardcoded Scale Constants & Root Causes of Observed Visual Artifacts

9. **D9. Hardcoded Pixel/Meter Constants & Visual Artifact Explanations (Brahmaputra Middle Off-Shooting & Terminal Hooks):**  
   * **Middle-Reach Off-Shooting (Observed by User on Brahmaputra 2020/2022):** In wide braidplains where dry emergent sandbars sit between parallel wetted channels (`Steps 4–5` unify the belt, then `_tighten_mid_corridor_dry_bulges` triggers whenever an outer bankline strays `> 200 m` from `Step2` water and `>= 750 m` peak over a `<= 15 km` pocket with `< 8%` water density, while Step 9 `snap` is capped at `40.0 m`). Combined with Step 5 closing radii and emergent seasonal bars vs. multi-date water variability, localized outer-anabranch lobes appear as slight mid-corridor off-shoots relative to a bare sandbar visual background.
   * **Terminal End Hooks:** `extract_corridor_full_9step.py:1334,1534` hardcodes `start_margin_m = 500.0 m`, `end_margin_m = 2000.0 m`, and strips J-hooks only within the outer `3%` vertex window reversing `> 40 m` (`_clip_bankline_to_guide_span`). When a confluence/delta bifurcates inside the terminal `2–5 km` outside the `3%` vertex window (or before `2,000 m`), a residual confluence shoal turn remains.
   * **Resolution Non-Scaling:** `kernel_radius = 2 px` (`20 m` at 10 m S2) in `extract_corridor_full_9step.py:880` is not routed through `compute_sensor_scaled_params()`, so passing 30 m Landsat masks without override triples physical opening to `60 m` (erasing `< 120 m` narrow channels).
10. **D10. Disconnected CLI 9-Step Engine vs. ArcGIS Pro `.pyt` Toolbox:**  
    Tool 0 runs legacy `RiverBodyExtractor` (older 5-tier pipeline) instead of `run_nogee_corridor.py` / `extract_corridor_full_9step.py`, and Tools 1–6 discard `stations_500m.geojson` to build an unanchored right-bank offset baseline (and reject `EPSG:3857` or lack PCS metric scaling).

### Domain D — Part 2 Statistical, Kinematic & ML Forecasting Deficiencies

11. **D11. Temporal Feature Leakage in `RiverMigrationForecaster.py` (`lines 97–100, 136, 175`):**  
    `build_training_matrix()` reads `MORPH_FIELDS` (`Curv_Center_1_m`, `Hickin_Rc_W`, `Disp_Volatility`, `Historical_LRR_R2`, `Spatial_Var_Disp`, `Neck_Width_Ratio`) computed **once on the most recent survey year (`recent_yr`)** and appends them to **all** historical transition pairs $(t_1 \to t_2)$ in `df_train`. Every ML model (`HistGBR`, `RandomForest`, `Ridge`, `MLP`) therefore sees **future end-of-record curvature, cutoff proximity, and full-period linearity $R^2$** during hindcast validation!
12. **D12. 1D Transect-Ray Self-Intersection, Multi-Hit Ambiguity & Missing Cutoff/Avulsion Physics:**  
    * Projecting $C_{\text{future}} \pm W_{\text{future}}/2$ along fixed orthogonal rays (`RiverMigrationForecaster.py:605–625`) causes adjacent vertices on tight curves ($R_c / W < 2$) to cross and fold backward over long horizons (`2040–2050`), and cannot model **topological meander neck cutoffs** or **braid avulsions** (only smooth radial translation).
    * Tool 3 (`BanklineMorphometrics.py:94–95`) uses `pandas.DataFrame.pivot()`, which **crashes** (`ValueError: Index contains duplicate entries`) if any transect hits a convoluted omega meander loop twice in the same survey year!
    * `RiverMigrationForecaster.py:215,270,285,591,598` hardcodes a `100.0 m` minimum channel width (`np.maximum(100.0, ...)`), preventing forecasting on narrow upper reaches.
13. **D13. Unapplied `Scale_Correction_k` & Constant `10 m` Positional Uncertainty:**  
    `BanklineMorphometrics.py:189,374` calculates Web Mercator inverse scale $k = 1/\cosh(y/R)$ and writes it to `Scale_Correction_k`, **without multiplying** distances, widths, velocities, or curvature radii by `scale_k`! Meanwhile DSAS `WLR` assigns uniform `uncy = 10.0 m` across all epochs even when blending 30 m Landsat 5 (`±15–30 m`), 10 m Sentinel-2 (`±5–10 m`), and high-cloud (`n_obs = 1`) vs. high-confidence (`n_obs = 5`) pixels.
14. **D14. Hardcoded Ganga `2000–2024` Strings & Static Numbers in `RiverSummaryStatistics.py` (`lines 128–138, 252, 293, 346–352, 429–547`):**  
    Hardcodes `NBM_2000_2024_L_m`, `Width_2000_m..Width_2024_m`, `Stability_Hazard_2000_2024`, hardcoded forecast rows (`2026..2050`), and literal KPI numbers (`509.5`, `771.4`, `369.91 sq km`) in `Master_Executive_Summary_Statistics`—instead of dynamically discovering epochs and reading computed model metrics.

---

## 10. Version 2 Architecture & Engineering Roadmap

To keep Paper 1 (`V1.0`) crystal-clear, unblocked, and cleanly separated from Paper 2 (`V1.5 Bridge`) and Software `V2.0`, upgrades are prioritized into a surgical **pre-Paper-2 Bridge (`V1.5`)** and **4 Core Architectural Pillars (`V2.0`)**:

### 10.1 Recommended Immediate `V1.5` Bridge (Before Running Paper 2's 20–40 Year Study)
1. **Wire Pre-2016 Landsat 4/5 TM & 7 ETM+ Primary STAC Ingestion (`stage01_ingest_and_snap.py` + `stage02_mask_and_composite.py`):** Query Planetary Computer `landsat-c2-l2` directly when `year < 2016` (or `default_sensor` is Landsat), harmonize TM/ETM+ bands (`SR_B1..B5` mapped to blue/green/red/nir/swir16, SLC-off gap-tolerant median), and activate `compute_sensor_scaled_params(res_m)` so `kernel_radius = 1 px` (`30 m`) on Landsat vs `2 px` (`20 m`) on Sentinel-2.
2. **Eliminate Temporal Leakage & Hardcoded Columns (`RiverMigrationForecaster.py` & `RiverSummaryStatistics.py`):** Recompute `MORPH_FIELDS` strictly at `t1` using only observations $\{t \le t_1\}$ before generating `(t1 -> t2)` training samples, and parse dynamic `NBM_<t1>_<t2>` / `Width_<year>` regex columns in `RiverSummaryStatistics.py`.
3. **Activate `Step2_ActiveBar` Dual Mode (`water | bare`) Option:** Add a config switch to fuse Band 4 (`water`) with Band 6 (`bare` / low-NDVI emergent sandbars inside the wetted valley floor) so 30-year decadal width/erosion reflects bankfull geomorphology rather than low-flow water stage swings.

### 10.2 Full Version 2.0 Four-Pillar Blueprint

```mermaid
flowchart LR
    P1["V2 Pillar 1: All-Weather Multi-Decadal Sensors\nLandsat 4/5/7/8/9 + Sentinel-2 B12 + Sentinel-1 SAR VV/VH"] --> P2["V2 Pillar 2: Physical River Channel & Stage\nDual Wetted + Bare-Bar Bankfull Envelopes\nSWOT/S3 Altimetry Stage Normalization + n_obs WLR uncy"]
    P2 --> P3["V2 Pillar 3: True-Metric Graph Topology\nPer-UTM-Zone Processing (Zero 3857 Distortion)\nUnilateral Regimes + Band-7 Dam Bridging + SWORD Lakes"]
    P3 --> P4["V2 Pillar 4: Zero-Leakage 2D Forecasting & Unified UI\nTime-Indexed Morphometrics + Intrinsic 2D Cutoff PDE\nConformal Quantiles + Unified ArcGIS Pro .pyt"]
```

#### Pillar V2.1 — Multi-Decadal Optical (`B12` Included) + Sentinel-1 SAR Fusion
* Fetch Sentinel-2 `B12` (`swir22`) and Landsat `swir22` (`SR_B7`) to enable exact Feyisa (2014) `AWEIsh` shadow-penetrating classification alongside MNDWI inside canyon reaches.
* Add **Sentinel-1 C-band GRD SAR (`sentinel-1-rtc` on Planetary Computer)** ingestion (`VV/VH` speckle-filtered backscatter + HAND/slope valley mask) as Tier-3 all-weather infill for cloud-locked monsoon/Amazon epochs.

#### Pillar V2.2 — True Geomorphic Active Channel (`Water ∪ Bare Bar`) + Hydrologic Stage Normalization + Empirical `uncy`
* Export dual vector bankline pairs (`Step9_Wetted_LB/RB` from `water`, and `Step9_Bankfull_LB/RB` from `(water | bare) & (~veg) & (hand_m <= H_bankfull)`) using the already-computed Bands 5 (`veg`), 6 (`bare`), and tile `hand_m`—dramatically cutting low-flow point-bar noise (`P90` drops from `>150 m` toward true bank edges and eliminates mid-corridor bar off-shooting).
* Integrate **gauge discharge $Q(t)$ or satellite altimetry $H(t)$ (SWOT / Sentinel-3 / ICESat-2 Hydroweb)** to filter scene dates within a normalized exceedance flow band ($Q_{50}\text{–}Q_{80}$) or adjust width residuals via at-a-station hydraulic geometry $W = a Q^b$.
* Derive empirical per-transect uncertainty $\sigma_i(s, t) = \sqrt{(\frac{\Delta x}{2})^2 + \sigma_{\text{grad}}(n_{\text{obs}})^2 + (\Delta H / \tan\beta)^2}$ using `Band 10 (n_obs)` and pixel size $\Delta x$ for true heteroscedastic `WLR` weighting.

#### Pillar V2.3 — Local-UTM Chunk Geometry, Automated Unilateral Regimes & Dam/Lake Graph Intelligence
* Move Steps 1–9 morphological buffers, area checks, and stationing out of `EPSG:3857` into overlapping local-UTM zone workspaces stitched across zone meridians (`6°`), erasing $\sec\phi$ inflation and station-indexing mismatches completely.
* Wire `TopographicConstraint.detect_longitudinal_regimes(mode="unilateral")` directly into Steps 2–5 (`w_left_m != w_right_m`, per-station `is_mountain_gorge`), wire `FluvialChannelClassifier` into Step 2 (`step2_max_prox_m`, `max_braid_proximity_m`), fix the `min(..., 40.0)` snap cap in `RiverBodyExtractor:3946` and hardcoded `10,500 m` filter in `:2381`, and tune terminal end-cap clipping dynamically by local channel width $W(s_{\text{end}})$.
* Fuse `Band 7 (built)` + OpenStreetMap/GRanD dam crests to automatically bridge transverse dams/locks (**Gezhouba Dam / Xiling Gorge**, **Farakka**) without losing upstream gorge reaches, and replace manual `avoid_boxes_wgs84` with automated narrow-neck lake/tributary graph cuts guided by HydroLAKES / SWORD Prior River Database + epoch-rolling centerlines for decadal avulsions.

#### Pillar V2.4 — Leakage-Free 2D Curvilinear Forecasting & Unified CLI/Toolbox Architecture
* Compute time-indexed morphometrics $\mathbf{M}(s, t_k)$ strictly causal to $t \le t_k$; support multi-hit omega transects cleanly via ordered ray intersections (`s_ray`) without `pivot()` failures; apply `Scale_Correction_k` or enforce strict UTM inputs; remove the `100.0 m` width floor (`w >= 10 m`).
* Upgrade from 1D ray projection to **intrinsic curvilinear 2D centerline evolution** (Howard–Knutson curvature-lag advection + conformal ML residual prediction with heteroscedastic quantile intervals) plus explicit topological neck-cutoff triggers when `Neck_Width_Ratio < 1.2` and braid-avulsion regime switching.
* Unify `RiverAnalysisTools.pyt` Tool 0 directly onto `run_nogee_corridor.py` + `extract_corridor_full_9step.py`, connect Tools 1–6 directly to `stations_500m.geojson` curved-corridor stationing, and generalize `RiverSummaryStatistics.py` completely away from hardcoded `2000_2024` identifiers.

---

## 11. CLI Execution Reference

```powershell
# 1. Build / Verify Static Reference Datum (Stage 0) for any configured river
.\.venv\Scripts\python.exe scripts\generate_river_static_datum.py --river yangtze --tile-length-km 60 --overlap-km 6

# 2. Run Complete Track 1 (Zero-GEE) Pipeline: STAC S2 + USGS Landsat Infill + 9-Step 24-Layer FileGDB
.\.venv\Scripts\python.exe scripts\run_nogee_corridor.py `
  --river brahmaputra_jamuna --year 2022 `
  --tile-length-km 50 --overlap-km 6 --max-dates 5 --workers 6

# 3. Run 9-Step Polygon-First Vector Engine Alone on Cached Mask Tiles (No-GEE or GEE)
.\.venv\Scripts\python.exe scripts\extract_corridor_full_9step.py `
  --river yangtze --year 2022 --source-tag NoGEE `
  --tiles-dir data_nogee\yangtze\2022\tiles `
  --out-gdb outputs\yangtze\2022\Yangtze_2022_NoGEE.gdb `
  --out-tables-dir outputs\yangtze\2022\tables

# 4. Run Full Automated Verification & Regression Suite (40 Tests)
.\.venv\Scripts\python.exe -m pytest -v tests/
```
