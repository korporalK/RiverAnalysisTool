# Comprehensive Experiment and Benchmark Ledger

**Purpose:** Traceable record of every algorithmic experiment, ablation, parity gate, and continental run performed during `RiverAnalysisTool` development—including rejected ideas and why they failed.  
**Verification Rule:** Every metric below was read directly from repository CSV/JSON outputs (`docs/benchmarks/*.csv`, `outputs/**/*.csv`, `outputs/**/*.json`), test runs on `padawan`, or historical session logs under `C:\Users\aadil\.gemini\antigravity\brain\*`. Machine-readable rows mirror [`experiment_registry.csv`](./experiment_registry.csv).

> **Important Scope Note:** Early Ganga remediation studies (`Section 2` & `Section 3`) tested candidate heuristics in diagnostic scripts (for instance, Patna `t_low = 0.0 / t_high >= 0.12` hysteresis and Phase 1b `v1.8` `Omega/eta` rejoin rules). Those experiments shaped the final codebase, but the **final production parameters** live in [`PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md`](../PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md) (`Stage 3` 256-bin seeded Otsu + `t_w - 0.05` hysteresis; `Step 8a` `xi, eta <= 0.18`; `Step 8b` `rho < 0.15`).

---

## 1. ML Forecasting & Spatial Context Ablations (Ghaghra `Banklines.gdb`)

**Substrate:** Ghaghra River Ayodhya reach (`668` transects, `13` epochs `2000–2024`, `52,104` pairwise transitions, `21` `MORPH_FIELDS`, `2020 -> 2024` unseen holdout). Two benchmark artifacts exist in the project history: the 5-model CSV saved in [`docs/benchmarks/benchmark_model_comparison.csv`](../benchmarks/benchmark_model_comparison.csv) and the broader 9-model tournament documented in [`tests/toolbox_legacy/run_advanced_experimental_suite.py`](../../tests/toolbox_legacy/run_advanced_experimental_suite.py) and session `3a1bd6b6/walkthrough.md`.

![Ghaghra Ayodhya ML Forecasting Benchmarks](../figures/doc_04_ml_benchmark_and_scaling.png)

| Exp ID | Model | Centerline RMSE (m) | Centerline MAE (m) *(CSV)* | Centerline $R^2$ | Width RMSE (m) | Bank Mean Error (m) | Hausdorff (m) | Source & Status |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `EXP-ML-01` | `Persistence` | 1,528.21 | 1,177.98 | -2.6703 | 1,842.19 | 1,342.42 | 4,084.46 | Baseline (`benchmark_model_comparison.csv` & `3a1bd6b6`) |
| `EXP-ML-02` | `KinematicKalmanFilter` | 863.31 | — | -0.17 | 1,555.01 | 923.37 | 5,238.74 | `3a1bd6b6/walkthrough.md:33` (`0.46 s`; Linear KF) |
| `EXP-ML-03` | `Ridge Regression` | 729.68 | 574.00 | 0.1632 | 1,008.46 | 730.76 | 2,953.07 | `benchmark_model_comparison.csv` (`0.029 s`) |
| `EXP-ML-04` | `Random Forest` | 632.95 *(632.96)* | 509.95 | 0.3704 | 979.55 *(979.81)* | 671.27 *(671.39)* | 2,000.12 | CSV (`7.251 s`); `walkthrough.md:35` in parens |
| `EXP-ML-05` | `HistGBR` | **591.15** | **480.85** | **0.4508** | **963.14** | 614.91 | **1,929.05** | **Best planform Hausdorff & Width RMSE** (`2.949 s` CSV) |
| `EXP-ML-06` | `MLP` | 599.56 *(598.57)* | **451.21** | 0.4351 | 1,176.20 *(1,083.86)* | 654.22 *(610.67)* | 2,018.14 *(2,132.92)* | CSV (`56.274 s`); `walkthrough.md:37` in parens |
| `EXP-ML-07` | `GPR` | 808.26 | — | -0.03 | 1,409.83 | 817.04 | 3,888.70 | `3a1bd6b6/walkthrough.md:38` (`1.85 s`) |
| `EXP-ML-08` | `EKF` (Hybrid ML-Kalman) | **586.76** | — | **+0.46** | 1,016.71 | 666.54 | 2,439.68 | **`3a1bd6b6/walkthrough.md:39` (Lowest Centerline RMSE)** |
| `EXP-ML-09` | `Stacking` (Super Learner) | 611.64 | — | +0.41 | 989.75 | 663.40 | 2,150.13 | `3a1bd6b6/walkthrough.md:40` (`29.38 s`) |

- **`EXP-ML-10` (Data Scaling Curve, [`docs/benchmarks/data_scaling_curves.csv`](../benchmarks/data_scaling_curves.csv)):** Increasing training samples from `25%` (`10,329` transitions) -> `50%` (`20,658`) -> `75%` (`30,987`) -> `100%` (`41,316`) steadily reduced Centerline RMSE (`641.59 -> 641.19 -> 631.93 -> 629.60 m`) and Width RMSE (`1,053.17 -> 1,024.83 -> 1,008.64 -> 983.70 m`), raising Centerline $R^2$ from `0.2405` to `0.2687`.
- **`EXP-ML-11` (Spatial Context Window Ablation, `3a1bd6b6/walkthrough.md:54–60`):** Tested local (`0 m`), `±100 m`, `±300 m`, `-500/+100 m`, and `-1,000/+200 m` neighbor stencils. Scenario C (`±300 m`) gave lowest Centerline RMSE (`585.74 m`, $R^2 = +0.46$); Scenario D (`-500 m up / +100 m down`) gave lowest Hausdorff (`1,892.81 m`).
- **`EXP-ML-12` (Multi-Horizon Power-Law Scaling):** Displacement across `2–24 yr` horizons grew sublinearly as $\propto \Delta t^{0.22}$ ($R^2 = 0.9999$), explaining why linear rate extrapolation (`EPR`/`LRR`) over-predicts multi-decadal migration (`3a1bd6b6/walkthrough.md:101,147`).
- **`EXP-ML-13` (Permutation XAI & Rolling/Spatial CV):** `C_curr`, `C_up1`, and `Disp_Volatility` dominated feature importance, recovering the Hickin–Nanson instability peak near $R_c/W \approx 2.5\text{–}3.2$. Rolling-Origin CV averaged `663.78 ± 85.58 m` (`63.5%` reduction vs. Persistence `1,818.74 m`); Leave-Reach-Out CV averaged `711.09 ± 80.93 m`.

> **Causal Follow-Up (`D11`):** Because these historical Ghaghra runs used destination-epoch `MORPH_FIELDS` inside `build_training_matrix()`, `src/river_analysis/forecasting.py` now includes `strict_causal_features=True`. Re-running `EXP-ML-01..13` on `Banklines.gdb` with `strict_causal_features=True` is scheduled before Paper 2 submission.

---

## 2. Ganga Water-Mask Recipes, Scale Diagnostics & Mock-Purge Audits (Nov 2026)

| Exp ID | Focus / Reach | Tested Recipe | Quantitative Outcomes | Verdict | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EXP-MASK-01` | Patna 4-Recipe Water Mask | (A) GEE Strict `>=0.185`; (B) Fixed `0.0`; (C) Bounded Hysteresis (`0.0 / >=0.12`); (D) Unconstrained Otsu (`-0.098`) | Active area: (A) `35.62 km²`, (B) `74.53 km²`, (C) **`52.27 km²`**, (D) `142.68 km²` (`+68.15 km²` crop bleed) | **Adopted Bounded Hysteresis** (generalized to corridor-seeded Otsu in `stage03`) | `3b604f20/AUDIT_AND_IMPLEMENTATION_OF_MASK_RECIPES.md` |
| `EXP-MASK-02` | 3-Reach Bare-Bar + HAND Purge | Bare-bar adjacency + Copernicus HAND `<= 3.5–4.0 m` (Haridwar, Patna, Varanasi) + Stn `80 km` calibration | Purged `59.8%` Haridwar, `30.2%` Patna, `75.3%` Varanasi non-channel fields; Stn `80 km`: `1,280 m` auto vs `1,320 m` manual (`+3.1%`) | **Adopted** (`v5` active mask diagnostics) | `3b604f20/CHANNEL_SCALE_MEASUREMENT_AND_MASK_FIXES.md` |
| `EXP-MASK-03` | `FluvialChannelClassifier` Seed Matrix (`4ae5175`, `52d259e`) | Distance thresholds `800–3,500 m`, area floor `5 ha` | `800 m / 5 ha`: `899` components (`1,683.74 km²`); `3,500 m`: collapsed Domain 0 | **Rejected** (superseded by thalweg continuity) | `3b604f20/LEGACY_HISTORY_AND_WHAT_WORKED.md` |
| `EXP-MASK-04` | Frozen v3 Chunk 1 Stress Test | `R = 1,200 m` isotropic closing, blind hole fill, no DEM | Covered `126.42 / 134.03 km`, sheared `1.4 km` mountain spurs, bled `1.2 km` into Raiwala/Motichur | **Rejected by user**; reverted to `41bf493` | `3b604f20/ARCGIS_PRO_VISUALIZATION_INSPECTION_RESULTS.md` |
| `EXP-MASK-05` | Pre-Envelope `v4` Mock-Purge | Purged 21 `np.random` mocks; verified `294` ground-measured stations | `294` stations tied 1:1 to `ganga_294_stations_scale_master_v4.csv` | **Adopted (`v4`)** | `3b604f20/FINAL_SCALE_AND_ACTIVE_MASK_AUDIT_PRE_ENVELOPE_v4.md` |

---

## 3. Ganga Topology Remediation, Splice & Parity Certification (Nov 2026)

| Exp ID | Reach / Milestone | Method & Thresholds | Quantitative Outcomes | Verdict | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EXP-TOPO-01` | Baseline `41bf493` Corridor | Distributary slice `<80 km` & `>1,930 km`, `shapely.node` + Dijkstra | Saved `114 km²` Patna north braid, `0` crossings; naive `max(geoms)` dropped `424.68 km` (`193.67 + 231.01 km`) | Partial Baseline (`max(geoms)` rejected) | `3b604f20/BASELINE_41BF493_EVALUATION_AND_MINIMAL_DIFFS_PLAN.md` |
| `EXP-TOPO-02` | Phase 0 / 1b `v1.0–v1.8` Anomaly Detector | Diagnostic Rejoin `<= 4B` else prune if `Omega <= 0.25 & eta < 0.15` (retired `\Pi`) | Cataloged `10` defects + `2` gaps; reverted `v1.2–v1.4` zigzag/apex cuts; **`6/6 TP, 3/3 TN`** on labeled features | **Adopted (`v1.8`)** (evolved into Step 8a/8b/8c) | `3b604f20/PHASE_1B_PLAN_AND_CORRECTIONS_REPORT_V1_5.md` |
| `EXP-TOPO-03` | Prayagraj-Sirsa & Kachhla OID 340 | Terrace exclusion + off-channel pond pruning | Prayagraj-Sirsa clearance `70.67 m`; Kachhla excluded `2.02 km` off-channel pond | **Adopted** | `3b604f20/PRAYAGRAJ_SIRSA_FINAL_REMEDIATION_AND_EXPORT_REPORT.md` |
| `EXP-TOPO-04` | `Upstream_v1_8` Fan & Valley Fix (`dbc6f4e`) | Water-First + Copernicus DSM barriers | Fixed `23.39 km` Dehradun valley shortcut, `32.7 km` Rawasan & `27.0 km` Chandi gravel washes | **Adopted** | [`outputs/tables/global_bankline_remediation_qa_metrics.csv`](../../outputs/tables/global_bankline_remediation_qa_metrics.csv) |
| `EXP-TOPO-05` | Full-Corridor Splice (`1ce7d89`) | `Upstream_v1_8 -> Oct15_fill -> Stage3 -> Oct15_fill` + `7.162 km` Farakka trim | Stage 2: `2,491` Domain 1 (`1,777.51 km²`) vs `2,678` excl (`290.53 km²`). Final **`LB 2,087.87 km, RB 2,004.45 km`**, `0.00 m` gaps | **Golden Baseline** | [`outputs/ganga/2022/tables/full_corridor_joined_summary.csv`](../../outputs/ganga/2022/tables/full_corridor_joined_summary.csv) |
| `EXP-TOPO-06` | Phase 5 YAML + Dynamic UTM (`05891ef`) | `rivers/ganga/config.yaml` + Dynamic UTM vs Golden Baseline | **`Hausdorff = 0.000000e+00 m`**, `0.0 m` vertex delta (`23,966 LB / 22,988 RB`), `-0.05 km` Dynamic UTM correction | **Certified** | [`docs/GANGA_2022_PARITY_CERTIFICATION.md`](../GANGA_2022_PARITY_CERTIFICATION.md) |

---

## 4. Zero-GEE Parity, Continental 9-Step & Dual-Engine Verification

### 4.1 Zero-GEE vs. GEE 4-Reach Parity Gate ([`outputs/tables/nogee_vs_gee_parity_metrics.csv`](../../outputs/tables/nogee_vs_gee_parity_metrics.csv))

![Track 1 Zero-GEE vs Track 2 GEE Parity](../figures/doc_02_nogee_vs_gee_parity.png)

| Exp ID | Reach (`CRS`) | Grid Shift (m) | GEE / No-GEE Missing (%) | Water IoU | Pixel Agreement (%) | LB P50 / P90 (m) | RB P50 / P90 (m) | Verdict |
| :--- | :--- | ---: | :---: | ---: | ---: | :---: | :---: | :--- |
| `EXP-NOGEE-01` | `gorge_test` (`32644`) | `0.0` | `4.410 / 0.921` | `0.8753` | `99.91%` | `18.27 / 63.37` | `13.84 / 56.81` | **PASS** (`0/0`) |
| `EXP-NOGEE-02` | `piedmont_test` (`32644`) | `0.0` | `4.922 / 0.036` | `0.8270` | `99.78%` | `4.28 / 268.88` | `3.86 / 93.59` | **PASS** (`0/0`) |
| `EXP-NOGEE-03` | `zamania_test` (`32644`) | `0.0` | `3.283 / 0.000` | **`0.9695`** | `99.88%` | `4.26 / 13.10` | **`1.64 / 10.08`** | **PASS** (`0/0`) |
| `EXP-NOGEE-04` | `patna_wide` (`32645`) | `0.0` | `2.990 / 0.0004` | `0.8489` | `98.45%` | `5.10 / 53.25` | `5.14 / 71.82` | **PASS** (`0/0`) |

### 4.2 Continental 9-Step, Multi-Epoch Migration & Dual-Engine Parity

| Exp ID | Experiment / River | Scope | Key Outcomes | Verdict | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EXP-CONT-01` | **Ganga 2020 & 2020–2022 Migration** (`af52673`, `8670681`) | 17 tiles (`1,770.80 km` datum), `3,591` stations | `LB 1,985.68 / RB 1,912.89 km`; `3,325/3,591` (`92.59%`) valid; median EPR `+6.90 / +4.54 m/yr`; width `1,830.5 -> 1,572.2 m` (`-258.3 m`) | **PASS** | [`outputs/ganga/migration_2020_2022/migration_summary.json`](../../outputs/ganga/migration_2020_2022/migration_summary.json) |
| `EXP-CONT-02` | **Brahmaputra 2022/2024 Phase 7 Splice** (`e59239e`) | 7 GEE tiles (`938.72 km`), `1,878` stations | 2024 `LB 1,108.90 / RB 1,159.01 km`; `1,832/1,878` (`97.55%`) valid; median EPR `+33.11 / +23.66 m/yr`; width `7,467.1 -> 8,071.6 m` (`+604.5 m`) | **Polyline splice rejected**; restored 9-step engine | [`outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json`](../../outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json) |
| `EXP-CONT-03` | **Brahmaputra 2022 Dual-Track 9-Step** (`6d1b224`, `abd18ed`) | 22 No-GEE vs 7 GEE tiles (`938.72 km`) | Step 5 belt `9,486.98` (No-GEE) vs `9,432.26 km²` (GEE); cross-track P50 **`10.81 m LB / 8.44 m RB`**; `0/0/0` | **PASS** | [`brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json`](../../outputs/brahmaputra_jamuna/2022/tables/brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json) |
| `EXP-CONT-04` | **Yangtze 2022 No-GEE 9-Step** (`b9c129c -> 688540c`) | 27 tiles (`60x6 km`), `1,402.00 km` `.lyrx` datum | `LB 1,745.85 / RB 1,597.17 km`; P50 `12.11 / 12.30 m` (`85.34% / 86.79% <= 50 m`); `278.16 m` clearance; Gezhouba Dam welded (`0/0/0`) | **PASS** | [`outputs/yangtze/2022/tables/nogee_9step_qa_report.json`](../../outputs/yangtze/2022/tables/nogee_9step_qa_report.json) |
| `EXP-CONT-05` | **Ucayali–Upper Amazon 2022 No-GEE 9-Step** (`5b12384`) | 24 tiles, `1,278.60 km` (`EPSG:32718`) | `LB 1,764.67 / RB 1,737.41 km`; P50 `11.57 / 11.71 m`; **`93.70% / 92.45% <= 50 m`**; `0/0/0` | **PASS** | [`outputs/ucayali/2022/tables/nogee_9step_qa_report.json`](../../outputs/ucayali/2022/tables/nogee_9step_qa_report.json) |
| `EXP-PARITY-01` | **Pure `river_analysis` (`.gpkg`) vs. `.pyt` Adapter (`.gdb`)** (`49fb36e`) | `sample_data/` (`89` transects, Tools 1–6) | Tool 1 DSAS delta `0.00e+00`; all 29 morphometrics `<= 1e-4` rel; `100%` regime/hazard exact; `0` bank inversions; `5` tables + `8` PNGs | **PASS** | [`tests/test_pylib_vs_toolbox_parity.py`](../../tests/test_pylib_vs_toolbox_parity.py) |
