# Research Article Foundation Blueprint (IMRaD)

> **Working Title:** *Zero-GEE Continental Fluvial Bankline Extraction and Coupled Centerline–Width Migration Forecasting: Physics-Constrained Graph Topology Across Mega-Rivers*
>
> **Evidence Contract:** Every claim, equation, figure, metric, and validation result below is mapped directly to verified repository files and executed outputs. Known V1 limitations (`D1–D14`) are foregrounded transparently for Methods, Ablations, and Discussion sections.

---

## 1. Abstract & Core Contributions

### 1.1 Abstract Structure
- **Problem:** Continental-scale river planform mapping faces three coupled bottlenecks: (i) cloud-platform compute quotas (e.g., GEE 150 EECU-hr/month Community Tier limits), (ii) hydrological over-segmentation into agricultural floodplains, mountain fans, and aquaculture ponds when relying purely on spectral thresholding, and (iii) physically invalid bankline crossings under independent left/right bank forecasting.
- **Approach:** We present **RiverAnalysisTool**, an end-to-end open-source framework pairing (1) a **Dual-Track (GEE & Zero-GEE STAC) 9-Step Polygon-First Corridor Extractor** grounded in bounded spectral hysteresis, unilateral flank terrain relief, and planar GEOS/Dijkstra topology untangling (`24-layer` FileGDB schema), with (2) an ArcGIS Pro **`.pyt` Morphometric DSAS & Coupled Centerline–Width ($C \pm W/2$) Forecasting Toolbox** (`29` self-contained geometric morphometrics).
- **Key Results:** Across four diverse continental corridors totaling **`5,390.12 km`** of configured static datum (`Ganga 1,770.80 km`, `Brahmaputra 938.72 km`, `Yangtze 1,402.00 km`, `Ucayali 1,278.60 km`), Zero-GEE extraction achieves parity with GEE (`0.0 m` grid shift, IoU `0.8270–0.9695`, cross-track P50 `10.81 / 8.44 m` on Brahmaputra) with zero self-crossings, tentacles, or Majuli violations. On the 13-epoch, 668-transect Ghaghra benchmark (`52,104` transitions), coupled `EKF` (`RMSE = 586.76 m`, `R² = +0.46`) and `HistGBR` (`RMSE = 591.15 m`, `MAE = 480.85 m`, `Hausdorff = 1,929.05 m`) cut prediction error by >61% vs persistence (`1,528.21 m`, `R² = -2.67`) and reveal sublinear displacement scaling ($\propto \Delta t^{0.22}$, $R^2 = 0.9999$).

### 1.2 Highlighted Contributions
1. **Zero-GEE Multi-Provider STAC + Landsat Infill Pipeline (`scripts/run_nogee_corridor.py`):** Reproduces GEE spectral masks without cloud-compute lock-in using ESA WorldCover 2021, AWS Earth Search Sentinel-2 L2A, Planetary Computer `landsat-c2-l2` gap infill (`>=2.0%` threshold), and Copernicus GLO-30 DEM.
2. **9-Step Polygon-First Planar Untangling (`scripts/extract_corridor_full_9step.py`):** Enforces a deterministic 24-layer FileGDB pipeline combining bounded 256-bin seeded Otsu hysteresis, unilateral flank relief ($C_L(s), C_R(s)$) preserving mega-islands (`Majuli 460.15 km²`), Dijkstra Pond Immunity, and Phase 1b `v1.8` Rejoin rules (`<=4B` or `Omega<=0.25 & eta<0.15`).
3. **Coupled Centerline–Width Forecasting (`RiverAnalysisTools.pyt`, `scripts/RiverMigrationForecaster.py`):** Guarantees non-crossing banklines via $C \pm W/2$ decomposition using purely geometric morphometrics (`w=11` spatial context), uncovering empirical power-law horizon damping ($\Delta t^{0.22}$) and Hickin–Nanson peak instability ($R_c/W \approx 2.5\text{–}3.2$).

---

## 2. Introduction & Research Gaps

- **Gap 1 — Vendor Lock-In & EECU Quotas:** Continental monitoring (>250 river-epoch stacks) exceeds free GEE EECU quotas (`150 EECU-hrs/month`; `docs/GEE_PARTNER_TIER_APPLICATION.md`) and 32 MB REST limits (`2048x2048` tiling).
- **Gap 2 — Spectral Bleed & Heuristic Fragility:** Unconstrained Otsu thresholding (`-0.098` at Patna) expands active area from `52.27 km²` to `142.68 km²` (`+68.15 km²` agricultural bleed), while naive isotropic closing (`R=1,200 m`, Frozen v3) shears mountain spurs (`1.4 km`) and engulfs towns (`1.2 km`).
- **Gap 3 — Projection Bias & Hardcoded Geography:** Legacy `EPSG:3857` introduces $\sec(\phi)$ length distortion; removing `74` hardcoded Ganga assumptions (`docs/GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md`) via Dynamic UTM + YAML configs enables Northern and Southern Hemisphere deployment.
- **Gap 4 — Independent Bankline Crossing & Linear Rate Bias:** Independent left/right bank extrapolation produces physically impossible bank crossovers and over-predicts decadal displacement relative to observed $\Delta t^{0.22}$ scaling.

---

## 3. Methodology & Mathematical Formulation

### 3.1 Stage 0–3 Water Masking & Gap Infill (`docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md`)
- **Stage 0 Dijkstra Axis:** Cost surface penalizing dry land (`dry_land_cost=2000` on Yangtze) and lateral belt deviation (`belt_cost_scale=80`), generating metric stationing (`EPSG:4326` -> Dynamic UTM).
- **Stage 1 Multi-Source Acquisition:** Sentinel-2 L2A bands `("blue","green","red","nir","swir16","scl")` resampled via `GRA_NearestNeighbour` (`0.0 m` grid shift), automated BOA `+1000` offset detection, `green >= 0.02` shadow/glint guard, and Planetary Computer `landsat-c2-l2` infill when missing pixels `>= 2.0%` (`max_cloud_pct=40.0%`, `max_scenes=2`).
- **Stage 2–3 Hysteresis & Flank Relief:** 256-bin seeded Otsu + bounded hysteresis (`t_low=0.0`, `t_high>=0.12`), bare-bar + Copernicus HAND (`<=3.5–4.0 m`) agricultural purge, and unilateral flank relief $C_L(s), C_R(s)$ isolating outer valley walls from mid-channel islands.

### 3.2 9-Step Polygon-First Planar Engine & Rejoin Logic
- **24-Layer FileGDB Contract:** `scripts/extract_corridor_full_9step.py` outputs `01_*`..`24_*` feature classes/rasters; rejects per-tile polyline stitching in favor of whole-corridor planar `shapely.node` + Dijkstra bankline extraction.
- **Anomaly Pruning (`v1.8`):** Candidate side-channels are scored by aspect/containment metrics $(\eta, \Omega)$, keeping loops that rejoin within `<= 4B` (local channel widths) and pruning dead-end captures where $\Omega \le 0.25 \land \eta < 0.15$.

### 3.3 Coupled Morphometric Forecasting (`scripts/RiverMigrationForecaster.py`)
- **Decomposition:** $(LB, RB) \mapsto (C, W)$ with $LB = C - W/2$, $RB = C + W/2$ in transect-normal coordinates.
- **Feature Tensor:** `21` `MORPH_FIELDS` across `w=11` (`±5` neighbors) spatial window; `9` benchmarked estimators (`Persistence`, `KinematicKalmanFilter`, `Ridge`, `RF`, `HistGBR`, `MLP`, `GPR`, `EKF`, `Stacking`).

---

## 4. Experimental Setup & Cross-Continental Results

| Figure / Table Slot | Content Description | Exact Verified Source File |
| :--- | :--- | :--- |
| **Table 1** | Continental River Inventory & 9-Step QA (`Ganga`, `Brahmaputra`, `Yangtze`, `Ucayali`) | `docs/rivers/river_inventory.yaml`, `outputs/yangtze/2022/tables/nogee_9step_qa_report.json`, `outputs/ucayali/2022/tables/nogee_9step_qa_report.json` |
| **Table 2** | Track 1 Zero-GEE vs GEE 4-Reach Parity Gate (`gorge_test`, `piedmont_test`, `zamania_test`, `patna_wide`) | `outputs/tables/nogee_vs_gee_parity_metrics.csv` |
| **Table 3** | 9-Model ML Forecasting & Spatial/Data Scaling Benchmarks (Ghaghra) | `docs/benchmarks/benchmark_model_comparison.csv`, `docs/benchmarks/data_scaling_curves.csv` |
| **Table 4** | Ganga 2020–2022 & Brahmaputra 2022–2024 Multi-Epoch Channel Migration Summaries | `outputs/ganga/migration_2020_2022/migration_summary.json`, `outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json` |
| **Fig. 1** | Dual-Track 9-Step Polygon-First Architecture & 24-Layer GDB Flow | `docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md`, `outputs/figures/nogee_vs_gee_4reaches_comparison.png` |
| **Fig. 2** | Patna Water Mask Recipe Comparison (`35.62` vs `52.27` vs `142.68 km²`) | `3b604f20/AUDIT_AND_IMPLEMENTATION_OF_MASK_RECIPES.md` |
| **Fig. 3** | Phase 5 Ganga Parity (`Hausdorff=0.000000e+00 m`) & Upstream Dehradun Cure | `docs/GANGA_2022_PARITY_CERTIFICATION.md`, `outputs/figures/remediation_proof_3_gorge_haridwar_sonpur.png` |
| **Fig. 4** | Yangtze Static Datum & Paizhouwan Dijkstra Pond Immunity | `outputs/figures/yangtze_static_datum_verification.png`, `outputs/figures/yangtze_2022_nogee_9step_over_raw_water.png` |
| **Fig. 5** | Sublinear $\Delta t^{0.22}$ Scaling & Hickin–Nanson $R_c/W$ Migration Regime | `3a1bd6b6/walkthrough.md` |

---

## 5. Dual-Track Validation, Ablations & Known Limitations (V1 -> V1.5)

### 5.1 Summary of Validated Ablations
- **Zero-GEE Parity:** Ganga 4-reach IoU `0.8270–0.9695` (`0.0 m` grid shift); Brahmaputra 22-tile No-GEE vs 7-tile GEE area `9,486.98` vs `9,432.26 km²` (cross-track P50 `10.81 / 8.44 m`).
- **Topology & Mask Ablations:** Bounded hysteresis saved `+68.15 km²` agricultural bleed at Patna; HAND+bare-bar removed `30.2–75.3%` non-channel noise; Phase 1b `v1.8` achieved `6/6 TP, 3/3 TN`; rejecting Phase 7 polyline splice restored continuous whole-corridor topology.
- **ML Window & Scaling Ablations:** Scenario C (`±300 m`) minimized Centerline RMSE (`585.74 m`) and Scenario D (`-500/+100 m`) minimized Hausdorff (`1,892.81 m`); data scaling from `25% -> 100%` (`10,329 -> 41,316` samples) reduced Centerline RMSE from `641.59 m` to `629.60 m` and Width RMSE from `1,053.17 m` to `983.70 m` (`docs/benchmarks/data_scaling_curves.csv`).

### 5.2 Transparent V1 Limitations (`D1–D14`, `PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md` §7.2 & Ch. 9)
Explicitly declare in Discussion / Future Work (V1.5/V2 roadmap):
1. **Temporal Leakage in ML Training Matrix (`D8`):** `scripts/RiverMigrationForecaster.py:97-100` currently passes destination-epoch `MORPH_FIELDS` into `build_training_matrix`; re-benchmarking under strict origin-only lags is required before claiming operational multi-decadal forecasting skill.
2. **Dam Disconnection (`D6`):** Gezhouba Dam / Xiling Gorge initially severed `32.75 km²` of upstream channel on the Yangtze (`b9c129c`); solved for `<= 1,500 m` spillways in `688540c` via Section 5 mainstem component welding and `.lyrx`-guided datum refinement (`1,402.00 km`), while broader `Band 7 (built)` dam awareness remains a V2 milestone.
3. **Dormant Config & Override Coupling (`D7`):** `RiverBodyExtractor.py` still retains legacy caps (`RBE:3946 min(..., 40.0)` snap cap, `RBE:2381` `10,500 m` filter, `100 m` width floor) alongside dormant YAML fields (`ACTIVE_YAML` vs `DORMANT_UNWIRED`).
4. **Hydrological & Sensor Scope (`D1–D4`):** Low-flow dry-season imagery under-represents bankfull width; only 1 of 10 mask bands is consumed downstream; Landsat 4/5/7 pre-2016 archive and Sentinel-1 SAR / SWIR2 `B12` remain unwired in Stage 1.
5. **Summary Script Coupling (`D9–D14`):** `Scale_Correction_k` is unapplied downstream, `pivot()` throws on omega double-hits, and `RiverSummaryStatistics.py` hardcodes `2000_2024` field labels.

---

## 6. Open-Source Software & Reproducibility Availability
- **Core Extraction & No-GEE Pipeline:** `scripts/extract_corridor_full_9step.py`, `scripts/run_nogee_corridor.py`, `scripts/generate_river_static_datum.py`, `scripts/nogee_pipeline/stage04_qa_gate.py`.
- **ArcGIS Pro Toolbox:** `RiverAnalysisTools.pyt` (`6` tools + `.pyt.xml` schemas), `sample_data/` (`4`-epoch Yamuna test set), `scripts/RiverMigrationForecaster.py`.
- **Automated Verification Suite:** `tests/test_benchmark_parity.py`, `tests/test_nogee_pipeline.py`, `tests/test_dual_track_9step.py`, `tests/test_international_rivers_9step.py`, `tests/test_brahmaputra_static_datum.py`, `tests/test_phase6_phase7_extractions.py` (`42` parity/unit tests documented at Phase 5).
- **Machine-Readable Companion Artifacts:** [`docs/experiments/experiment_registry.csv`](../experiments/experiment_registry.csv), [`docs/rivers/river_inventory.yaml`](../rivers/river_inventory.yaml), [`docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md`](../retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md).
