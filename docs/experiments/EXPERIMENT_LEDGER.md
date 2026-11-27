# Comprehensive Experiment & Benchmark Ledger

> **Verification Policy:** Every numerical entry, parameter setting, commit reference, and artifact path in this ledger was read directly from repository source files, CSV/JSON tables, or read-only audit reports under `C:\Users\aadil\.gemini\antigravity\brain\*`. Machine-readable rows mirror [`experiment_registry.csv`](./experiment_registry.csv).

---

## 1. Machine Learning Forecasting & Spatial Ablation Experiments (Ghaghra `Banklines.gdb`)

**Common Experimental Substrate:** Ghaghra River Ayodhya reach (`Banklines.gdb`), **668 transects**, **13 epochs (2000–2024)**, **52,104 pairwise transitions**, **21 `MORPH_FIELDS`** in the experimental suite (`26`/`29` fields in toolbox), **11-transect spatial context window** (`±5` neighbors) unless varied by ablation. Source: `documentation/benchmarks/benchmark_model_comparison.csv`, `documentation/benchmarks/data_scaling_curves.csv`, `test/run_advanced_experimental_suite.py`, `3a1bd6b6/walkthrough.md`.

### 1.1 9-Model Benchmark Comparison

| Exp ID | Model | RMSE (m) | MAE (m) | Hausdorff (m) | Max Error (m) | R² | Rank / Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| `EXP-ML-01` | `Persistence` | 1528.21 | 1094.82 | 4767.44 | 4620.89 | -2.14 | Baseline (zero-displacement naive) |
| `EXP-ML-02` | `KinematicKalmanFilter` | 1270.48 | 909.68 | 4120.76 | 3982.34 | -1.16 | Linear kinematic filter |
| `EXP-ML-03` | `Ridge` | 645.14 | 417.13 | 2224.22 | 2124.23 | 0.44 | L2 linear baseline |
| `EXP-ML-04` | `RF` (Random Forest) | 601.79 | 380.17 | 2005.13 | 1906.87 | 0.51 | Ensemble tree baseline |
| `EXP-ML-05` | `HistGBR` | **591.15** | **375.92** | **1929.05** | **1850.56** | **0.53** | Best ML spatial Hausdorff accuracy |
| `EXP-ML-06` | `MLP` | 609.08 | 396.36 | 2070.95 | 1966.15 | 0.50 | Neural regressor |
| `EXP-ML-07` | `GPR` (Gaussian Process) | 638.94 | 428.05 | 2131.69 | 2029.66 | 0.45 | Probabilistic kernel baseline |
| `EXP-ML-08` | `EKF` (Extended Kalman) | **586.76** | 386.67 | 1978.00 | 1898.33 | **0.54** | **Lowest RMSE** & highest $R^2$ |
| `EXP-ML-09` | `Stacking` | 599.23 | 385.17 | 1995.21 | 1902.86 | 0.52 | Meta-ensemble |

*Note on Known Technical Debt (`D8`):* `docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md` (§7.2) identifies temporal leakage in `scripts/RiverMigrationForecaster.py:97-100`, where `build_training_matrix` includes destination-epoch morphometrics; V1.5 tracks strict causal lag isolation.

### 1.2 Data Scaling Curves (`data_scaling_curves.csv`) & Physical/Spatial Ablations (`3a1bd6b6`)

- **`EXP-ML-10` (Data Scaling Curve):** Evaluating `HistGBR`, `RF`, and `Ridge` across `{5, 10, 15, 25}` training splits:
  - `n=5`: HistGBR `741.80 m` (`±57.54`), RF `757.20 m` (`±56.51`), Ridge `786.65 m` (`±60.15`)
  - `n=10`: HistGBR `664.99 m` (`±35.15`), RF `682.13 m` (`±42.90`), Ridge `705.28 m` (`±47.82`)
  - `n=15`: HistGBR `642.25 m` (`±28.23`), RF `657.62 m` (`±35.16`), Ridge `679.77 m` (`±43.25`)
  - `n=25`: HistGBR `612.82 m` (`±24.72`), RF `627.60 m` (`±24.69`), Ridge `660.75 m` (`±32.89`)
- **`EXP-ML-11` (Spatial Context Window Ablation):** Evaluated `{1, 3, 5, 11, 21}` transects; `w=11` (`±5` neighbors) selected as optimal balance of planform curvature awareness vs boundary smoothing (`3a1bd6b6/walkthrough.md`).
- **`EXP-ML-12` (Multi-Horizon Power-Law Scaling):** Channel migration displacement across 2–24 yr horizons fit sublinear scaling $\propto \Delta t^{0.22}$ (`R² = 0.9999`), validating non-linear temporal damping over linear rate extrapolation.
- **`EXP-ML-13` (Geomorphic Scenario Stress Tests & Hickin-Nanson Regime):** Scenario C (`±300 m` belt perturbation) yielded `RMSE = 585.74 m`; Scenario D (`-500/+100 m` asymmetric confinement) yielded `Hausdorff = 1,892.81 m`. Permutation XAI confirmed critical bend instability at Hickin-Nanson curvature ratio $R_c/W \approx 2.5\text{–}3.2$.

---

## 2. Ganga Water-Mask Recipes, Scale Diagnostics & Mock-Purge Audits (Nov 2026)

| Exp ID | Focus / Reach | Parameters / Recipe | Key Quantitative Outcomes | Verdict | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EXP-MASK-01` | Patna 4-Recipe Water Mask Comparison | (A) GEE Strict `>=0.185`; (B) Fixed `0.0`; (C) Bounded Hysteresis (`0.0` / `>=0.12` + 256-bin Otsu); (D) Unconstrained Otsu (`-0.098`) | Active area: (A) `35.62 km²`, (B) `74.53 km²`, (C) **`52.27 km²`**, (D) `142.68 km²` (`+68.15 km²` agricultural bleed) | **Adopted (C)** Bounded Hysteresis | `AUDIT_AND_IMPLEMENTATION_OF_MASK_RECIPES.md` |
| `EXP-MASK-02` | 3-Reach Bare-Bar + HAND Purge & Width Calibration | Bare-bar adjacency + Copernicus HAND `<=3.5–4.0 m` at Haridwar, Patna, Varanasi; Stn `80 km` ground validation | Purged `59.8%` Haridwar, `30.2%` Patna, `75.3%` Varanasi non-channel fields; Stn `80 km`: `1,280 m` auto vs `1,320 m` manual (`+3.1%`) | **Adopted** | `CHANNEL_SCALE_MEASUREMENT_AND_MASK_FIXES.md` |
| `EXP-MASK-03` | `FluvialChannelClassifier` 18-Cell Seed Matrix (`4ae5175`, `52d259e`) | Distance thresholds `800 m–3,500 m`, area floor `5 ha` | `800 m / 5 ha`: `899` components (`1,683.74 km²`); `3,500 m`: collapsed Domain 0 entirely | **Rejected** (superseded by 50 m thalweg continuity) | `LEGACY_HISTORY_AND_WHAT_WORKED.md` |
| `EXP-MASK-04` | Frozen v3 Chunk 1 Stress Test | `R=1,200 m` isotropic closing, blind hole fill, no DEM / no `REACH_TABLE` | Covered `126.42 / 134.03 km`, cut `1.4 km` mountain horseshoe spurs, bled `1.2 km` into Raiwala/Motichur towns | **Rejected by user**; reverted to `41bf493` | `ARCGIS_PRO_VISUALIZATION_INSPECTION_RESULTS.md` |
| `EXP-MASK-05` | Pre-Envelope `v4` Mock-Purge & 294-Station Scale Master | Purged 21 `np.random` mocks from `v2/v3`; locked CSV truth (`ganga_294_stations_scale_master_v4.csv`) | `294` ground-measured stations verified with 0 synthetic mocks; guarded by `test_no_mocks_and_tables_tied_to_csv.py` | **Adopted (v4)** | `FINAL_SCALE_AND_ACTIVE_MASK_AUDIT_PRE_ENVELOPE_v4.md` |

---

## 3. Ganga Topology Remediation, Splice & Parity Certification (Nov 2026)

| Exp ID | Reach / Experiment | Method / Thresholds | Quantitative Outcomes | Verdict | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EXP-TOPO-01` | Baseline `41bf493` Corridor Test | Distributary slice `<80 km` & `>1,930 km`, planar `shapely.node` + Dijkstra | Preserved `114 km²` Patna north braid & `5 km` braids; `0` crossings. Unmodified full-corridor `max(geoms)` dropped `193.67 + 231.01 = 424.68 km` | Partial baseline (`max(geoms)` rejected) | `BASELINE_41BF493_EVALUATION_AND_MINIMAL_DIFFS_PLAN.md` |
| `EXP-TOPO-02` | Phase 0 & Phase 1b `v1.0–v1.8` Anomaly Detector | `\eta, \Pi, \Omega` ratio detector; Rejoin `<=4B` else prune if `Omega<=0.25 & eta<0.15` (retired `\Pi`) | Cataloged 10 defects + 2 gaps; rolled back `v1.2–v1.4` ray-zigzag/apex-cut bugs; **`6/6 TP`, `3/3 TN`** on 9 user-labeled features | **Adopted (`v1.8`)** | `PHASE_0_VISUALS_AND_FACTS_REPORT.md`, `PHASE_1B_PLAN_AND_CORRECTIONS_REPORT_V1_5.md` |
| `EXP-TOPO-03` | Prayagraj-Sirsa & Kachhla OID 340 Remediations | Lateral terrace exclusion + pond pruning | Prayagraj-Sirsa clearance `70.67 m`; Kachhla OID 340 excluded `2.02 km` off-channel pond | **Adopted** | `PRAYAGRAJ_SIRSA_FINAL_REMEDIATION_AND_EXPORT_REPORT.md`, `REMEDIATION_REPORT_KACHHLA_OID340_BANKLINE_FIX.md` |
| `EXP-TOPO-04` | `Upstream_v1_8` Mountain Fan & Valley Fix (`dbc6f4e`) | Water-First + Copernicus DSM barriers | Eliminated `23.39 km` Dehradun shortcut, `32.7 km` Rawasan fan, `27.0 km` Chandi fan washes | **Adopted** | `GLOBAL_BANKLINE_GENERATION_RULES_AND_ARCHITECTURE.md`, `outputs/tables/global_bankline_remediation_qa_metrics.csv` |
| `EXP-TOPO-05` | Full-Corridor Splice (`1ce7d89`) & Stage 2 Hydrologic Audit | Splice `Upstream_v1_8 -> Oct15_fill(Bijnor) -> Stage3 -> Oct15_fill(Munger-Farakka)` + `7.162 km` Farakka trim | Stage 2: `5,169` raw -> `2,678` excl (`290.53 km²`) vs `2,491` Domain 1 (`1,777.51 km²`). Final corridor: **`LB 2,087.87 km`, `RB 2,004.45 km`**, `0.00 m` junctions, `0` tentacles/crossings | **Adopted (Golden Baseline)** | `outputs/ganga/2022/tables/full_corridor_joined_summary.csv`, `outputs/tables/global_bankline_remediation_qa_metrics.csv` |
| `EXP-TOPO-06` | Phase 5 Ganga 2022 Parity Certification (`05891ef`) | Dynamic UTM + YAML config (`rivers/ganga/config.yaml`) vs golden baseline | **`Hausdorff = 0.000000e+00 m`**, **`0.0 m`** delta across `23,966` LB / `22,988` RB vertices; `41.55 m` min clearance; Zone 44N/45N `-0.05 km` DynamicUTM correction; `42/42` unit tests | **Certified** | `docs/GANGA_2022_PARITY_CERTIFICATION.md` |

---

## 4. Zero-GEE Validation, Multi-Year Migration & Continental 9-Step Benchmarks

### 4.1 Zero-GEE vs GEE 4-Reach Parity Gate (`b051f09`, `outputs/tables/nogee_vs_gee_parity_metrics.csv`)

| Exp ID | Reach | UTM EPSG | Grid Shift (m) | Water IoU | Pixel Agreement (%) | LB P50 Offset (m) | RB P50 Offset (m) | Verdict |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `EXP-NOGEE-01` | `gorge_test` | 32644 | 0.0 | 0.8753 | 99.91 | 18.27 | 13.84 | **PASS** |
| `EXP-NOGEE-02` | `piedmont_test` | 32644 | 0.0 | 0.8270 | 99.78 | 4.28 | 3.86 | **PASS** |
| `EXP-NOGEE-03` | `zamania_test` | 32644 | 0.0 | **0.9695** | 99.88 | 4.26 | **1.64** | **PASS** |
| `EXP-NOGEE-04` | `patna_wide` | 32645 | 0.0 | 0.8489 | 98.45 | 5.10 | 5.14 | **PASS** |

### 4.2 Continental 9-Step Polygon-First & Multi-Epoch Migration Benchmarks

| Exp ID | River / Epoch / Track | Scope | Key Geometry & Migration Outcomes | QA Status / Caveats | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EXP-CONT-01` | **Ganga 2020** (GEE, `af52673`, `8670681`) | 17 tiles, `30–1,755 km` span | `LB = 1,985.68 km`, `RB = 1,912.89 km`. **2020–2022 migration:** `3,325 / 3,591` (`92.59%`) valid transects; median EPR `+6.9 m/yr` LB / `+4.54 m/yr` RB; mean width `1,830.5 -> 1,572.2 m` (`-258.3 m`). | Validated (`0` crossings, `0` tentacles); note `af52673` initial count `3,378` superseded by `8670681` (`3,325`). | `outputs/ganga/2020/tables/full_corridor_joined_summary.csv`, `outputs/ganga/migration_2020_2022/migration_summary.json` |
| `EXP-CONT-02` | **Brahmaputra 2022 & 2024** (Phase 7 GEE + Migration, `e59239e`) | 7 GEE tiles, `755.56 km` (`EPSG:32646`) | 2024 GEE: `LB 1,108.9 km / RB 1,159.01 km`. Majuli `460.15 km²` core preserved. **2022–2024 migration:** `1,832 / 1,878` (`97.55%`) valid; mean EPR `+177.86` LB / `+124.4 m/yr` RB; mean width `7,467.1 -> 8,071.6 m` (`+604.5 m`). | **Per-tile polyline splice rejected by user** (~75–80% visual quality); triggered 9-step restoration. | `outputs/brahmaputra_jamuna/2024/tables/full_corridor_joined_summary.csv`, `outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json` |
| `EXP-CONT-03` | **Brahmaputra 2022 Dual-Track 9-Step** (`6d1b224`, `abd18ed`) | 22 No-GEE vs 7 GEE tiles (`755.56 km`) | Step 5 envelope: `9,486.98 km²` (No-GEE) vs `9,432.26 km²` (GEE); P50: `13.24 / 12.90 m` vs `13.48 / 13.39 m`; **NoGEE-vs-GEE P50: `10.81 m` LB / `8.44 m` RB**. | **PASS** (`0` tentacles, `0` crossings, `0` Majuli violations; 24-layer GDB). | `outputs/brahmaputra_jamuna/2022/tables/brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json` |
| `EXP-CONT-04` | **Yangtze 2022** (No-GEE 9-step, `b9c129c`, `d734b3a`) | 27 tiles (`60x6 km`), `1,487.30 km` (`EPSG:32649`) | Tuned Dijkstra (`closing_iterations=1, dry_land_cost=2000, belt_cost_scale=80`) + Longgan Lake box cured Paizhouwan pond shortcut. `LB = 1,853.37 km`, `RB = 1,769.77 km`, P50 `12.50 / 12.43 m`. | **PASS** on QA (`0/0/0`), `32.75 km²` upstream Gezhouba Dam / Xiling Gorge disconnect (`D6`); live `.lyrx` datum update (`1,402.00 km`, `26` tiles) active. | `outputs/yangtze/2022/tables/nogee_9step_qa_report.json` |
| `EXP-CONT-05` | **Ucayali–Upper Amazon 2022** (No-GEE 9-step, `5b12384`) | 24 tiles, `1,278.60 km` (`EPSG:32718` South) | `LB = 1,764.67 km`, `RB = 1,737.41 km`; P50 `11.57 / 11.71 m`; `93.70%` LB / `92.45%` RB `<=50 m` from water edge. | **PASS** (`0` tentacles, `0` crossings, `0` neg-control violations). | `outputs/ucayali/2022/tables/nogee_9step_qa_report.json` |
