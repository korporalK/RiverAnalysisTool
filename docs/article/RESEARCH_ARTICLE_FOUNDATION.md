# Research Article Foundation Blueprint (IMRaD)

**Working Title:** *Zero-GEE Continental Fluvial Bankline Extraction and Coupled Centerline–Width Migration Forecasting Across Diverse Mega-River Regimes*

**Purpose:** Manuscript planning blueprint mapping every scientific claim, equation, figure, table, and limitation directly to verified code and executed outputs on `padawan` (`49fb36e`).  
**Audience:** Primary authors deciding Paper 1 vs. Paper 2 boundaries before drafting manuscript text.

---

## 1. Abstract & Core Contributions

### 1.1 Structured Abstract Outline
- **Problem:** Automated fluvial mapping at $1,000+\text{ km}$ scales breaks along three seams: cloud-platform compute quotas (GEE `150` EECU-hr/month free ceiling), spectral misclassification into irrigated floodplains, mountain fans, and aquaculture ponds, and unphysical bank crossovers when left and right banks are forecasted independently.
- **Software & Methodology:** We introduce **RiverAnalysisTool**, a dual-interface open-source framework pairing (1) a **Dual-Track (Zero-GEE STAC + GEE Cloud) 9-Step Polygon-First Corridor Engine** anchored to a fixed WorldCover/GLO-30 static datum and auditable across 24 FileGDB layers, with (2) an **8-tool ArcGIS Pro `.pyt` Toolbox and Zero-ArcPy Python Library (`river_analysis`)** computing DSAS kinematics, 29 planform morphometrics, fluvial hazard regimes, and coupled Centerline + Width ($C \pm W/2$) multi-horizon forecasts.
- **Empirical Findings:** Across four continental rivers totaling **`5,390.12 km`** of configured static datum (**Ganga** `1,770.80 km`, **Brahmaputra–Jamuna** `938.72 km`, **Middle–Lower Yangtze** `1,402.00 km`, **Ucayali–Upper Amazon** `1,278.60 km`), Zero-GEE extraction matches GEE at `0.0 m` grid phase shift (`IoU 0.8270–0.9695` across 4 Ganga test reaches; cross-track P50 `10.81 / 8.44 m` across the `938.72 km` Brahmaputra corridor) with zero self-crossings, tentacles, or negative-control violations. On the 13-epoch, 668-transect Ghaghra benchmark (`52,104` transitions), coupled `EKF` (`RMSE = 586.76 m`, $R^2 = +0.46$) and `HistGBR` (`RMSE = 591.15 m`, `MAE = 480.85 m`, `Hausdorff = 1,929.05 m`) reduce error by `> 61%` over persistence (`1,528.21 m`, $R^2 = -2.67$) and identify sublinear horizon scaling ($\propto \Delta t^{0.22}$, $R^2 = 0.9999$).

### 1.2 Four Novel Contributions
1. **Quota-Free Multi-Provider STAC + Landsat Void Infill (`_stac_ingest.py`, `stage01..03`):** Reproduces GEE spectral masks using ESA WorldCover 2021, AWS Earth Search Sentinel-2 L2A (`GRA_NearestNeighbour`, BOA baseline harmonization), Planetary Computer `landsat-c2-l2` infill (`>= 2.0%` missing threshold), and Copernicus GLO-30 DEM without vendor compute lock-in.
2. **9-Step Polygon-First Topology Engine (`extract_corridor_full_9step.py`, `_polygon_engine.py`):** Dissolves multi-tile masks in polygon space before splitting banks, combining corridor-seeded 256-bin Otsu hysteresis, water-carved DEM valley barriers ($\Delta Z \ge 30\text{ m}$), Majuli-scale island protection, Section 5 dam-spillway welding (`<= 1,500 m`), and dimensionless confluence/macro-loop pruning ($\xi,\eta \le 0.18$; $\rho_{\text{water}} < 0.15$) into a 24-layer auditable schema.
3. **Coupled $C \pm W/2$ Morphometric Forecasting (`forecasting.py`, `morphometrics.py`):** Prevents bankline inversions across multi-decadal projections using 29 purely geometric morphometrics (`w = 11` context) while capturing power-law horizon damping ($\Delta t^{0.22}$) and Hickin–Nanson outer-bank attack ($R_c/W \approx 2.5\text{–}3.2$).
4. **Full Dual-Interface Openness (`src/river_analysis/`, `RiverAnalysisTools.pyt`):** Delivers verified numerical parity (`<= 1e-4` rel on deterministic outputs; `100%` regime agreement) across both Esri-free open-source Python (`river-analysis` CLI + GeoPackage) and an 8-tool ArcGIS Pro GUI/CLI suite (`test_pylib_vs_toolbox_parity.py`).

---

## 2. Paper Structure & Verified Figure/Table Inventory

### 2.1 Recommended Section Flow (IMRaD)
1. **Introduction:** Cloud compute ceilings (`150` EECU-hr/mo), spectral bleed in agricultural/aquaculture floodplains (`+68.15 km²` unconstrained Otsu bleed at Patna), isotropic closing failures (`Frozen v3`), projection bias (`EPSG:3857` $\sec\phi$), and bank-crossing artifacts in uncoupled forecasting.
2. **Methods:**
   - *Stage 0:* WorldCover Dijkstra static datum (`dry_land_cost`, `belt_cost_scale`, `avoid_boxes_wgs84`) + GLO-30 upstream-to-downstream orientation (`crs.py`).
   - *Stages 1–3:* Snapped `10 m / 30 m` nested UTM grid, SCL 9-class + `green >= 0.02` mask, Planetary Computer Landsat infill, corridor-seeded 256-bin Otsu clamped to YAML `rail_mndwi`, and 8-connected hysteresis (`t_w_low = max(rail_min, t_w - 0.05)`).
   - *Steps 1–9:* 24-layer FileGDB pipeline (`Step1_Raw_Water_Polygons` .. `Step9_Final_Smoothed_{LB,RB,Centerline}`), Section 5 dam-weld bridging, Voronoi medial-axis split, Step 8a/8b/8c pruning, and UTM tentacle QA gate.
   - *Part 2:* Envelope baseline + PAEK smoothing (`smooth_polyline_paek`), non-crossing orthogonal transects, DSAS (`NBM/EPR/LRR/WLR`), 29 morphometrics (`pivot_table` safe), regime/hazard tree, and coupled $C \pm W/2$ 6-model benchmark.
3. **Experimental Setup & Cross-Continental Validation:** 4 continental corridors (`5,390.12 km`), 4-reach Zero-GEE vs. GEE parity gate, Ganga `2020->2022` & Brahmaputra `2022->2024` fixed-datum migration, Ghaghra 13-epoch ML tournament, and dual-engine parity test.
4. **Ablations, Limitations & Software Availability:** Explicit breakdown of resolved V1 fixes (`D6`, `D10`, `D12`, `D14`) vs. open V1.5/V2 limitations (`D1–D5`, `D7`, historical Ghaghra causal re-run).

### 2.2 Ready-to-Use Figures & Tables Mapped to Verified Files

| Manuscript Slot | Content | Verified Source File(s) |
| :--- | :--- | :--- |
| **Table 1** | 4-River Continental Inventory & 9-Step QA (`5,390.12 km`) | [`docs/rivers/river_inventory.yaml`](../rivers/river_inventory.yaml), [`outputs/yangtze/2022/tables/nogee_9step_qa_report.json`](../../outputs/yangtze/2022/tables/nogee_9step_qa_report.json), [`outputs/ucayali/2022/tables/nogee_9step_qa_report.json`](../../outputs/ucayali/2022/tables/nogee_9step_qa_report.json) |
| **Table 2** | 4-Reach Zero-GEE vs. GEE Parity Metrics | [`outputs/tables/nogee_vs_gee_parity_metrics.csv`](../../outputs/tables/nogee_vs_gee_parity_metrics.csv) |
| **Table 3** | Ghaghra ML Benchmark (`5`-model CSV & `9`-model suite) & Scaling Curves | [`docs/benchmarks/benchmark_model_comparison.csv`](../benchmarks/benchmark_model_comparison.csv), [`docs/benchmarks/data_scaling_curves.csv`](../benchmarks/data_scaling_curves.csv) |
| **Table 4** | Ganga (`2020–2022`) & Brahmaputra (`2022–2024`) Fixed-Datum Migration | [`outputs/ganga/migration_2020_2022/migration_summary.json`](../../outputs/ganga/migration_2020_2022/migration_summary.json), [`outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json`](../../outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json) |
| **Table 5** | Dual-Engine Parity (`river_analysis` `.gpkg` vs. `.pyt` `.gdb`) | [`tests/test_pylib_vs_toolbox_parity.py`](../../tests/test_pylib_vs_toolbox_parity.py) |
| **Fig. 1** | Cross-Continental 4-River Overview (Lengths, Areas, Wet-Edge Offset) | [`docs/figures/doc_01_continental_4river_overview.png`](../figures/doc_01_continental_4river_overview.png) |
| **Fig. 2** | Track 1 Zero-GEE vs. Track 2 GEE Parity (Ganga 4-Reach + Brahmaputra) | [`docs/figures/doc_02_nogee_vs_gee_parity.png`](../figures/doc_02_nogee_vs_gee_parity.png), [`outputs/figures/nogee_vs_gee_4reaches_comparison.png`](../../outputs/figures/nogee_vs_gee_4reaches_comparison.png) |
| **Fig. 3** | Continental Bankline Proof Overlays (Brahmaputra, Yangtze, Ucayali) | [`outputs/figures/brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png`](../../outputs/figures/brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png), [`outputs/figures/yangtze_2022_nogee_9step_over_raw_water.png`](../../outputs/figures/yangtze_2022_nogee_9step_over_raw_water.png), [`outputs/figures/ucayali_2022_nogee_9step_over_raw_water.png`](../../outputs/figures/ucayali_2022_nogee_9step_over_raw_water.png) |
| **Fig. 4** | Multi-Epoch Migration Comparison (Ganga & Brahmaputra 500 m Stations) | [`docs/figures/doc_03_multi_epoch_migration_comparison.png`](../figures/doc_03_multi_epoch_migration_comparison.png), [`outputs/figures/ganga_2020_vs_2022_banklines_and_migration.png`](../../outputs/figures/ganga_2020_vs_2022_banklines_and_migration.png) |
| **Fig. 5** | ML Benchmark, Scaling Curves, $\Delta t^{0.22}$ & Hickin–Nanson XAI | [`docs/figures/doc_04_ml_benchmark_and_scaling.png`](../figures/doc_04_ml_benchmark_and_scaling.png), [`docs/figures/04_multi_horizon_error_scaling_profile.png`](../figures/04_multi_horizon_error_scaling_profile.png), [`docs/figures/06_hickin_nanson_fluid_dynamics_discovery.png`](../figures/06_hickin_nanson_fluid_dynamics_discovery.png) |

---

## 3. Open Pre-Writing Editorial Decisions (For User Review)

Before starting full manuscript drafting, resolve these three editorial choices:

1. **Paper 1 Scope — Unified Software + Methods Paper vs. Extraction-Only Paper:**  
   Should Paper 1 cover the full end-to-end software (`Stage 0 -> Steps 1–9 -> Tools 1–6`, including both `river_analysis` and `RiverAnalysisTools.pyt`), or focus Paper 1 strictly on the **Dual-Track 9-Step Continental Bankline Extractor** and reserve the **Ghaghra ML Forecasting + 30-Year Case Study** for Paper 2?
2. **Causal Re-Benchmark of Ghaghra `Banklines.gdb` (`D11`):**  
   If Paper 1 reports the Ghaghra ML benchmark (`EXP-ML-01..13`), do you want to re-run `forecast_migration(..., strict_causal_features=True)` on `Banklines.gdb` first so the reported hindcast metrics are strictly leakage-free? *(Required before claiming ML forecasting skill in peer review.)*
3. **Target Venue:**  
   Journal style dictates emphasis—software/engineering venues (*Environmental Modelling & Software*, *SoftwareX*, *Journal of Open Source Software*) prioritize the zero-ArcPy vs. ArcGIS Pro parity architecture and 24-layer auditability, whereas geomorphology/remote-sensing venues (*Remote Sensing of Environment*, *Geomorphology*, *Earth Surface Processes and Landforms*) emphasize the 4-river cross-continental validation and Hickin–Nanson physical insights.
