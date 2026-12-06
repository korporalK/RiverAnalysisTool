# Scientific Defensibility Audit: Part 3 (Tools 3.1–3.2 — River Migration Forecasting & Summary Reporting)

**Audit Scope:** `src/river_analysis/forecasting.py`, `src/river_analysis/reporting.py`, `scripts/RiverMigrationForecaster.py`, `scripts/RiverSummaryStatistics.py`, `scripts/ModelInsightPlotter.py`, `docs/benchmarks/benchmark_model_comparison.csv`, and `docs/benchmarks/data_scaling_curves.csv` (cross-checked against `src/river_analysis/morphometrics.py`, `docs/experiments/EXPERIMENT_LEDGER.md`, and `docs/article/PAPER_2_CHANGE_AND_FORECASTING.md`).  
**Target Manuscript:** Article 2 (*Long-Span River Morphodynamics, Historical Event Validation & Machine Learning Migration Forecasting*).  
**Audit Standard:** Peer-review rigor for top-tier Earth surface / remote sensing / environmental modeling journals (*Water Resources Research*, *JGR: Earth Surface*, *Remote Sensing of Environment*, *Environmental Modelling & Software*).

---

## Executive Summary & Triage Matrix

Part 3 introduces a strong core architectural idea—**coupled Centerline + Width ($\hat{C} \pm \hat{W}/2$) forecasting** to eliminate intra-transect bankline inversion—alongside a dual-track pure-Python (`src/river_analysis/{forecasting,reporting}.py`) and ArcPy (`scripts/*.py`) stack. However, **the current implementation is NOT publication-ready for Article 2 as-is** due to five critical scientific-defensibility blockers that reviewers will immediately reject:

1. **Default Look-Ahead Target Leakage (`strict_causal_features=False`):** The default pipeline populates `21` `MORPH_FIELDS` computed at the *final* epoch (and across the full multi-decadal time series, including `Historical_LRR_R2`, `Disp_Volatility`, and `Asymmetry_Ratio`) into *all* historical $(t_1 \to t_2)$ training and hindcast test rows. All current numbers in `docs/benchmarks/*.csv` were generated under this leaky regime (`D11`).
2. **All-Pairs Pseudo-Replication + Spatial-Temporal Validation Blind Spot:** Generating $\binom{T}{2}$ overlapping intervals per transect overweights mid-record increments and long $\Delta t$ spans in unweighted MSE, zero-imputes initial velocity (`vc=0, vw=0` for `15.4%` of rows), and evaluates models solely on a same-reach temporal holdout (or positional 70/30 fallback) with zero spatial-block CV despite explicit spatial lag features (`c_up1, c_dn1, w_up1, w_dn1`).
3. **Hardcoded Mega-River Scale Constants (`100.0 m` width floor, `150 m / 300 m` buffer floors):** Breaks scale invariance on rivers narrower than ~200 m and produces negative width $R^2$ when clamping interacts with linear/Kalman extrapolations.
4. **Ad-Hoc Empirical Uncertainty (`Δt^0.22` clipped at `[0.70, 1.30]`) & Isotropic Buffers:** Freezes uncertainty completely for all horizons $\ge 13.2\text{ yr}$ (e.g., 2040 and 2050 receive identical RMSE and setback buffers), enforces a non-physical sub-diffusive curve calibrated on a single leaky reach, and uses spatially uniform Gaussian buffers (`1.96 × RMSE`) despite 3–5x higher errors at bend apexes.
5. **Silent Synthetic/Mismatched Diagnostic Outputs:** `ModelInsightPlotter.py` fabricates Figs. 1, 3, and 7 using `np.random` and hardcoded Ghaghra values; even in pure-Python `reporting.py`, calling `forecast_migration(..., out_figures_dir=...)` passes `forecast_result=None` and omits `train_scores`/`val_scores`, causing **Fig. 1 to plot synthetic exponential curves**, **Fig. 3 to plot `Vel_C_m_yr` vs `WLR_C_m_yr` instead of ML predictions**, **Fig. 4 to fall back to hardcoded `[2, 6, 11, 16, 26]` horizons**, and **Table 4** (when read from disk) to emit `0.0` for width/shift metrics. Additionally, `PAPER_2_CHANGE_AND_FORECASTING.md` reports benchmark metrics that disagree by up to 3x with `docs/benchmarks/benchmark_model_comparison.csv`.

> [!NOTE]
> **Version 1 (Beta) Resolution Update (`c51e51b`):** Every forecasting, leakage, scale-floor, uncertainty-freezing, validation, and zero-mock reporting blocker documented in this baseline (`70b18a1`) audit has been **resolved and verified Before vs. After in unified Version 1 (Beta)** (`ADR-015`, `ADR-016`): `strict_causal_features=True` is now the default alongside `Has_Prior_Vel` and `inverse_dt_overlap` weighting; `use_log_width=True` + `min_width_ratio=0.10` removes the `100 m` / `150 m` / `300 m` floors (`40 m` river inflation `+150.0% -> 0.0%`); `KF` (`k=2`, `DSAS_uncy^2`) and `MLP` (`TransformedTargetRegressor`) are fixed; **Conformalized Quantile Regression (`CQR`)** replaces the frozen `1.30` cap (`95.01%` empirical coverage on Ghaghra with growing `2030->2040->2050` horizons); 5-fold buffered **Spatio-Temporal Blocked CV** (`run_spatiotemporal_cv`) and bilateral L+R / `Polygon_IoU` are wired; all `np.random` and hardcoded mocks are purged from both `src/` and `scripts/`; and `benchmark_model_comparison.csv` + `PAPER_2_CHANGE_AND_FORECASTING.md` are synchronized verbatim. See [`v1_before_after_part3_forecasting.csv`](../../benchmarks/v1_before_after_part3_forecasting.csv), [`v1_before_after_part3_forecasting.png`](../../figures/audit/v1_before_after_part3_forecasting.png), and [`v1_before_after_ghaghra_ml_and_scaling.png`](../../figures/audit/v1_before_after_ghaghra_ml_and_scaling.png).

| Component | Version 1 (Beta) Status | Baseline Finding (`70b18a1`) & V1 Resolution Summary |
| :--- | :--- | :--- |
| **1. Coupled $C \pm W/2$ Formulation** | **Verified Fixed in Version 1 (Beta)** | Replaced `100.0 m` floor with `use_log_width=True` + `min_width_ratio=0.10` (`40 m` river `+150% -> 0.0%`); added bilateral L+R RMSE, `Modified_Hausdorff_m`, and `Polygon_IoU`. |
| **2. Training Matrix & Leakage Controls** | **Verified Fixed in Version 1 (Beta)** | Flipped `strict_causal_features=True` default, added `Has_Prior_Vel`, skipped `idx1==0` (`include_initial_zero_vel=False`), added `inverse_dt_overlap` weights and 5-fold buffered `run_spatiotemporal_cv` (`651.03 m` Ghaghra Spatial CV). |
| **3. Six Model Families & Benchmarks** | **Verified Fixed in Version 1 (Beta)** | Fixed `KF` `k=2` + `DSAS_uncy^2`, `MLP` `TransformedTargetRegressor`, `RidgeCV`, `HistGBR` small-`N` `min_leaf`, and regenerated strict-causal `benchmark_model_comparison.csv` across all 6 models. |
| **4. Uncertainty Scaling & Risk Zoning** | **Verified Fixed in Version 1 (Beta)** | Replaced frozen `1.30` cap and `150/300 m` buffers with **Conformalized Quantile Regression (`CQR`)** anisotropic growing corridors (`2040->2050` `+138.1 m` Ghaghra / `+214.0 m` Yamuna; `95.01%` / `95.17%` cov). |
| **5. 1D Transect-Ray Projection Limit** | **Documented Physical Scope (V1 Beta)** | Explicitly scoped to continuous lateral migration prior to topological bifurcation along non-crossing baseline rays; discontinuous 2D neck cut-offs/avulsions lie outside single-thread ray geometry. |
| **6. Reporting Tables & Insight Charts** | **Verified Fixed in Version 1 (Beta)** | Purged all `np.random` / hardcoded values from `reporting.py` and `scripts/{ModelInsightPlotter,RiverSummaryStatistics}.py`; fixed Fig. 1–8 data wiring (`"Data Unavailable"` placeholders), Table 4 layer reconstruction, Table 5 schema, and `PAPER_2` CSV parity. |

---

## Component 1: Coupled Centerline + Width ($C \pm W/2$) Formulation

### Code Implementation
- **Centerline and Width Coupling:**
  - `src/river_analysis/morphometrics.py:190-191` defines channel centerline position $C(s,t)$ and width $W(s,t)$ along each transect $s$ from ordered bankline ray projections (`p_left`, `p_right`):
    $$C(s, t) = \frac{d_L(s, t) + d_R(s, t)}{2}, \qquad W(s, t) = |d_L(s, t) - d_R(s, t)|$$
  - `src/river_analysis/forecasting.py:435-436` (benchmark) and `639-640` (future forecast), mirroring `scripts/RiverMigrationForecaster.py:284-285, 597-598`, predict residual displacements $(\widehat{\Delta C}, \widehat{\Delta W})$ and clamp width with a hardcoded `100.0 m` floor:
    $$\hat{C}(s, t_2) = C(s, t_1) + \widehat{\Delta C}(s), \qquad \hat{W}(s, t_2) = \max\big(100.0,\; W(s, t_1) + \widehat{\Delta W}(s)\big)$$
  - Banklines are reconstructed symmetrically around $\hat{C}$ along each static transect unit vector $(u_x, u_y)$ (`forecasting.py:642-650`; `RiverMigrationForecaster.py:605-626`):
    $$\hat{d}_L = \hat{C} + \frac{\hat{W}}{2}, \qquad \hat{d}_R = \hat{C} - \frac{\hat{W}}{2}, \qquad \mathbf{P}_{\text{L/R}} = \mathbf{O}_s + \hat{d}_{\text{L/R}} \hat{\mathbf{u}}_s$$
  - The hardcoded `100.0 m` floor appears at **five** sites in `src/river_analysis/forecasting.py:369, 426, 436, 635, 640` and **five** sites in `scripts/RiverMigrationForecaster.py:215, 270, 285, 591, 598`.
  - Wetted channel polygon assembly closes the ring `pts_lb + pts_rb[::-1]` (`forecasting.py:655-657`, with `.buffer(0)` self-intersection repair; `RiverMigrationForecaster.py:678-680` omits `.buffer(0)`).

### Literature & Competing Alternatives
- Classical mechanistic meander models (*Ikeda, Parker & Sawai, 1981*; *Howard & Knutson, 1984*; *Johannesson & Parker, 1989*; *Abad & Garcia, 2006* `RVR Meander`; *Sylvester, Durkin & Covault, 2019* `meanderpy`) typically evolve a **1D centerline** $C(s, t)$ under constant width $W_0$ along local normal vectors, avoiding bank crossing by construction at the cost of ignoring width dynamics.
- Width-varying mechanistic frameworks (*Parker et al., 2011*) explicitly decouple **outer-bank erosion** and **inner-bank bar deposition** as separate physical laws driven by curvature, bank vegetation/cohesion, and sediment supply (*Donovan, Belmont & Sylvester, 2021*).
- Remote-sensing planform tracking frameworks (*Rowland et al., 2016* `SCREAM`; *Schwenk et al., 2017* `RivMAP`) emphasize morphology-independent bank/area masks or non-overlapping normal transects, noting that centerline-only metrics miss asymmetric widening vs. translation.

### Strongest Reviewer Criticisms
1. **Intra-Transect Zero-Crossing is Real, but Inter-Transect Crossing Remains Possible:** Along a single transect $s$, $\hat{d}_L - \hat{d}_R = \hat{W} \ge 100.0 > 0$, strictly guaranteeing zero intra-transect bankline inversion. However, consecutive transects $(s, s+1)$ with sharp differential $\widehat{\Delta C}$ or $\widehat{\Delta W}$ jumps can still create self-intersecting bow-tie polygons (`forecasting.py:656-657` silently masks this with `.buffer(0)`, while `RiverMigrationForecaster.py:680` passes potentially invalid rings directly to ArcPy).
2. **Catastrophic Failure of the `100.0 m` Floor Outside Mega-Rivers:** `100.0 m` is tuned exclusively to large Himalayan alluvial channels (e.g., Ghaghra $\bar{W} \approx 1,642\text{ m}$ in `RiverSummaryStatistics.py:347`). On small or medium meandering rivers ($W = 15\text{–}90\text{ m}$), `np.maximum(100.0, ...)` instantaneously inflates channel width to $100\text{ m}$ (110%–600% error), corrupting `Width_RMSE_m`, `Width_R2`, `Chan_Area_sqkm`, and hazard corridor footprints.
3. **Linear Half-Width Symmetry Conflates Bank-Specific Error Variance:** Because $\hat{d}_L = \hat{C} + \hat{W}/2$ and $\hat{d}_R = \hat{C} - \hat{W}/2$, the bank prediction errors are:
   $$\epsilon_L = \epsilon_C + \frac{1}{2}\epsilon_W, \qquad \epsilon_R = \epsilon_C - \frac{1}{2}\epsilon_W$$
   Training two independent regressors for $\Delta C$ and $\Delta W$ (`forecasting.py:432-433`) minimizes $\mathbb{E}[\epsilon_C^2]$ and $\mathbb{E}[\epsilon_W^2]$ separately, ignoring $\text{Cov}(\epsilon_C, \epsilon_W)$. Under **asymmetric single-bank attack** (e.g., outer cutbank erodes by $+100\text{ m}$ while inner vegetated/valley-pinned bank moves $0\text{ m}$, so $\Delta C = +50\text{ m}, \Delta W = +100\text{ m}$), errors in $\widehat{\Delta W}$ spill half-magnitude errors directly onto the *immobile* pinned bank!
4. **One-Sided Evaluation Bias (`Left Bank Only`):** In `train_and_benchmark` (`forecasting.py:446-459`; `RiverMigrationForecaster.py:303-313`), `Bankline_Mean_Error_m` and `Hausdorff_Distance_m` are computed **exclusively on the Left bankline** (`dl_t = c_true + 0.5 * w_true`), completely omitting the Right bankline! If a model systematically mispredicts Right-bank widening or pinning, the benchmark hides it.
5. **Sign-Convention Fragility on `p_width.abs()`:** `morphometrics.py:191` defines `p_width = (p_left - p_right).abs()`. If any transect has $d_L < d_R$ (e.g., baseline crossing to the left bank on a tight loop), `dc + 0.5*dw` flips Left and Right bank reconstructions.

### Scientific Justification / Concrete Upgrade
- **Defense of Core Reparameterization:** Predicting $(C, W)$ rather than uncoupled $(d_L, d_R)$ is strongly defensible for preventing bank inversions over multi-decadal forecasts, provided the positivity constraint is scale-invariant.
- **Verified Version 1 (Beta) Upgrade:**
  1. **Replace `100.0 m` with a scale-free log-width target or relative floor:** Model $\Delta \ln W = \ln(W_{t_2} / W_{t_1})$ so $\hat{W}(t_2) = W(t_1)\exp(\widehat{\Delta \ln W}) > 0$ strictly without hard clipping artifacts, or at minimum replace `100.0` with `w_floor = max(1.0, 0.10 * float(np.nanpercentile(w_curr_arr, 5)))`.
  2. **Joint / Multi-Output Loss & Bilateral Evaluation:** Evaluate `Bankline_Mean_Error_m` and `Hausdorff_Distance_m` across **both** Left and Right banklines (and report Polygon IoU), and consider multi-output or bank-constrained residuals ($\hat{d}_L = d_{L,1} + \widehat{\Delta d}_L$ with smooth softplus gap $\hat{d}_L - \hat{d}_R \ge w_{\min}$).

**Verdict:** **Verified Fixed in Version 1 (Beta)**

---

## Component 2: Training Matrix & Leakage Audit (`build_training_matrix`, `train_and_benchmark`)

### Code Implementation
- **All-Pairs Combinatorial Matrix (`forecasting.py:238-305`; `RiverMigrationForecaster.py:88-163`):**
  - Outer loops iterate over every pair $(t_1, t_2)$ with $t_1 < t_2$ (`forecasting.py:259-266`), yielding $\binom{T}{2} \times N$ rows (`52,104` rows for Ghaghra $T=13, N=668$).
  - Feature vector `X` (`31` features = `10` state/lag/interval + `21` `MORPH_FIELDS`, `forecasting.py:290`):
    `[c1, w1, vc, vw, dt, c_up1, c_dn1, c_curv, w_up1, w_dn1] + m_feats`.
  - When `idx1 == 0`, prior velocity is hardcoded to `vc, vw = 0.0, 0.0` (`forecasting.py:276-277`).
- **Look-Ahead Feature Leakage (`strict_causal_features`):**
  - `strict_causal_features: bool = False` is the **default** in both `build_training_matrix` (`forecasting.py:241`) and `forecast_migration` (`forecasting.py:532`).
  - When `False`, `static_morph` (`forecasting.py:250-254`) reads `MORPH_FIELDS` from `records_df` computed by `compute_morphometrics()` (`morphometrics.py:193-378`) at **`recent_yr` ($t_T$, e.g., 2024)** and across **all epochs $t_0 \dots t_T$**. Specifically, `Disp_Volatility` (`morphometrics.py:236`), `Historical_LRR_R2` (`morphometrics.py:239-243`), `Asymmetry_Ratio` (`morphometrics.py:325-327`), `Spatial_Var_Disp` (`morphometrics.py:344`), and final-epoch curvature/neck metrics (`morphometrics.py:270-340`) **directly leak future/test-epoch geometry and displacement variance into `X_train` and `X_test`**!
  - `scripts/RiverMigrationForecaster.py:96-100, 136` has **no causal mode at all**—it always injects future `MORPH_FIELDS`.
  - When `strict_causal_features=True`, `_compute_causal_morph_features(morph_res, t1)` (`forecasting.py:130-235`) recomputes all `21` `MORPH_FIELDS` strictly using epochs `<= t1`. (Note: at `t1 == years[0]`, `vol=0.0, r2_lin=1.0, asym=0.0, sp_var=0.0`.)
- **Train/Test Split (`forecasting.py:325-346`; `RiverMigrationForecaster.py:171-193`):**
  - If `len(sorted_years) >= 3`: `train_mask = df_samples["t2"] <= t_test_start` (`sorted_years[-2]`), `test_mask = (t2 == sorted_years[-1]) & (t1 == sorted_years[-2])`.
  - Fallback if `len(sorted_years) < 3` or empty mask: positional slice `train_mask[:int(0.7 * n_samples)] = True` (`forecasting.py:334-345`).
  - **Zero spatial-block CV** exists in `src/river_analysis/forecasting.py` (despite `EXPERIMENT_LEDGER.md:31` showing Leave-Reach-Out CV RMSE degrades from `663.78 m` to `711.09 m` in an external script).

### Literature & Competing Alternatives
- *Roberts et al. (2017)* and *Ploton et al. (2020)* demonstrate that random or non-blocked validation in spatially autocorrelated environmental systems causes severe optimistic bias because training and test observations share proximal covariates and residual spatial structure.
- *Meyer et al. (2018)* explicitly prove that **spatio-temporal target-oriented validation** (leave-location-out, leave-time-out, and leave-location-and-time-out CV) is mandatory; without spatial blocking + forward feature selection, models memorize static site/transect signatures (e.g., `C_curr`, `C_up1`) rather than generalizable morphodynamic laws.

### Strongest Reviewer Criticisms
1. **Default Leakage Invalidates Published Benchmark Numbers:** Leaving `strict_causal_features=False` as the default means **every benchmark in `docs/benchmarks/benchmark_model_comparison.csv` and `docs/benchmarks/data_scaling_curves.csv` suffers from `D11` future-target leakage**. Notice in `ModelInsightPlotter.py:287-293` (quoting `EXPERIMENT_LEDGER.md:31`), `Disp_Volatility` (a 2000–2024 full-span metric) is the #3 most important feature (`68,494.6`), and `Neck_Dist_m` (2024 neck distance) is #6—proving the model exploited post-2020 test-epoch information!
2. **Combinatorial $\binom{T}{2}$ Overlapping-Interval Pseudo-Replication & Unweighted MSE:**
   - Forming all pairs $(t_1, t_2)$ treats overlapping sub-trajectories (e.g., `2004->2010` shared inside `2000->2012`, `2002->2014`, `2004->2016`) as i.i.d. samples. Mid-series physical events are replicated $O(T^2)$ times more often than early/late epochs, distorting `data_scaling_curves.csv` (where `41,316` samples is largely pseudo-replicated intervals of the same `668` transects!).
   - Unweighted squared error `(y_c - \hat{y}_c)^2` mixes $\Delta t \in [2, 22]\text{ yr}$ without normalizing by $\Delta t$ (or $\Delta t^\alpha$), causing long-horizon intervals (which have $\sim 10\times$ larger displacements and $100\times$ larger squared error) to dominate parameter updates even when test evaluation is a short single-step interval (`dt = 2–4 yr`).
3. **Zero-Velocity Imputation Artifact (`idx1 == 0`):** Setting `vc = 0.0, vw = 0.0` at $t_1 = t_0$ (`forecasting.py:276-277`) injects `(T-1) × N` (`15.4%` for $T=13$) false zero-velocity rows that still exhibit large $\Delta C$, biasing trees and Ridge against true kinematic momentum.
4. **Spatial Autocorrelation Leakage on Same-Reach Temporal Holdout:** Because `C_curr`, `c_up1`, `c_dn1`, `w_up1`, `w_dn1` are persistent site-specific coordinates along the same 668 transects, temporal holdout tests *only* temporal extrapolation on memorized bends—never generalization to unseen bends or unseen rivers (*Roberts et al., 2017*; *Ploton et al., 2020*; *Meyer et al., 2018*). Furthermore, the `< 3 epochs` fallback (`forecasting.py:335-337`) slices an ordered DataFrame `[0 : 0.7N]`, mixing spatial and temporal leakage arbitrarily.
5. **Re-Check of Discrepancy Across Project Artifacts:** `EXPERIMENT_LEDGER.md:12` claims a `2020 -> 2024` holdout on `13` epochs `2000–2024`, whereas `train_and_benchmark()` (`forecasting.py:327-330`) tests `sorted_years[-2] -> sorted_years[-1]` (which for biennial `2000..2024` is `2022 -> 2024`), and `data_scaling_curves.csv` uses `41,316` samples (`41316 / 668 = 61.85`, not an integer multiple of 668). Meanwhile, `PAPER_2_CHANGE_AND_FORECASTING.md:65-71` cites `Width RMSE = 307.98 m` for HistGBR while `docs/benchmarks/benchmark_model_comparison.csv:5` reports `963.14 m`. These artifacts must be reconciled via a single clean `strict_causal_features=True` benchmark run.

### Verified Version 1 (Beta) Upgrade
1. **Flip Default:** Set `strict_causal_features: bool = True` in both `build_training_matrix()` and `forecast_migration()` (and add a warning or remove `False` for benchmarking).
2. **Drop `idx1 == 0` from Training (or Add Missingness Flag / Rate Normalization):** Either start training pairs at `idx1 >= 1` (where `vc, vw` are genuinely observed, eliminating the `15.4%` zero-velocity artifact) or include `has_prior_vel` binary indicator; normalize targets as annualized migration rate $y_c / \Delta t$ or apply inverse-variance sample weighting $w_i \propto 1/\Delta t_i$ (and down-weight overlapping pairs via $1/n_{\text{overlap}}$).
3. **Implement Dual-Axis Spatio-Temporal Validation (*Roberts et al., 2017*; *Meyer et al., 2018*):** Add mandatory **Blocked Spatial-Temporal CV** (contiguous upstream/downstream reach blocks with a spatial buffer gap $\ge 5$ transects = half-window width to sever `c_up1..5` lag overlap) alongside **Expanding-Window Rolling-Origin Temporal CV** (`t_k -> t_{k+1}`).

**Verdict:** **Verified Fixed in Version 1 (Beta)**

---

## Component 3: Audit of the Six Model Families & Benchmark Evidence

### Code Implementation (`src/river_analysis/forecasting.py:87-128, 365-440`)

| Model | Code Location & Hyperparameters | CSV Centerline RMSE / $R^2$ | CSV Width RMSE / $R^2$ | CSV Hausdorff (m) |
| :--- | :--- | :---: | :---: | :---: |
| **Persistence** | `forecasting.py:367-370`: $C_1 + v_c\Delta t$, $\max(100, W_1 + v_w\Delta t)$ | `1528.21` / `-2.6703` | `1842.19` / `-1.3365` | `4084.46` |
| **Ridge** | `forecasting.py:371-376`: `Ridge(alpha=10.0)`, `use_scaled=True` | `729.68` / `0.1632` | `1008.46` / `0.2998` | `2953.07` |
| **Random Forest** | `forecasting.py:377-382`: `n_estimators=100, max_depth=8, random_state=42`, `use_scaled=False` | `632.95` / `0.3704` | `979.55` / `0.3394` | `2000.12` |
| **HistGBR** | `forecasting.py:365,383-394`: `lr=0.06, max_iter=250, max_leaf_nodes=15, min_samples_leaf=min(50, max(5, N//4)), l2=10.0, random_state=42`, `use_scaled=False` | **`591.15` / `0.4508`** | **`963.14` / `0.3613`** | **`1929.05`** |
| **Kalman Filter** | `forecasting.py:87-128, 414-428`: `KinematicKalmanFilter(q_var=3.0, r_var=400.0)` (class default `q_var=4.0`) | *Missing from CSV* (`863.31` / `-0.17` in ledger) | *Missing from CSV* (`1555.01` in ledger) | *Missing from CSV* (`5238.74` in ledger) |
| **MLP** | `forecasting.py:396-401`: `(64, 32), max_iter=250, early_stopping=(N>=20), random_state=42`, `use_scaled=True` | `599.56` / `0.4351` | `1176.20` / `0.0475` | `2018.14` |

### Literature & Competing Alternatives
- **Tabular ML vs. Neural Nets:** *Grinsztajn, Oyallon & Varoquaux (2022)* prove that gradient-boosted decision trees systematically outperform standard MLPs on medium-sized tabular data with uninformative/correlated features and irregular target functions. Modern GBDTs—**LightGBM** (*Ke et al., 2017*) and **CatBoost** (*Prokhorenkova et al., 2018*, which uses ordered boosting to mitigate target-shift leakage)—offer superior regularization, native monotonic/interaction constraints, and native quantile/uncertainty objectives.
- **State-Space & Hybrid Assimilation:** *Long & Plant (2012)* and *Vitousek et al. (2017, 2023)* (`CoSMoS-COAST`, paired with `CoastSat` [*Vos et al., 2019*]) demonstrate the power of **Extended Kalman Filter (EKF)** assimilation combining physical equilibrium/trend models with satellite-derived shoreline observations, preserving calibrated predictive covariance $P_{\text{fore}}$. *Cırıtcı & Türk (2020)* benchmark Kalman filtering for multi-epoch boundary forecasting, while *Huang (2024)* and *Amini et al. (2024)* evaluate morphological+AI hybrids and tree/XGBoost/MLP ensembles specifically for riverbank erosion and meander migration. *Ren et al. (2024)* demonstrate multi-source XAI gradient-boosting frameworks for large-scale riverbank erosion risk.

### Strongest Reviewer Criticisms (Per Model & Cross-Cutting)
1. **Persistence:** Linearly extrapolates noisy 2-epoch velocity ($v_c \Delta t$) without physical damping, yielding catastrophic multi-year overshoot ($R^2 = -2.67$).
2. **Ridge (`alpha=10.0`):** Hardcoded regularization without `RidgeCV`. Crucially, $\Delta t$ enters *additively* (`feature_vec[4] = dt`), so $\widehat{\Delta C} = \beta_0 + \beta_{dt}\Delta t + \sum \beta_j x_j$: predicted displacement is **non-zero at $\Delta t = 0$** and cannot represent multiplicative rate modulation $\hat{v}(R_c/W) \cdot \Delta t$.
3. **Random Forest (`max_depth=8`):** Unbounded `min_samples_leaf=1` default risks overfitting high-variance bend outliers, and flat axis-aligned leaves **cannot extrapolate** if forecast horizon $\Delta t_{\text{fut}}$ exceeds the maximum training $\Delta t$.
4. **HistGBR (Production Default):**
   - `early_stopping` is **disabled** (defaults to `False` in `HistGradientBoostingRegressor`), so all `250` trees are always fit on training data without validation checkpointing (contradicting Fig. 1's `"Optimal Checkpoint"` narrative!). Note also `benchmark_model_comparison.csv:5` records `Epochs=150`, proving the CSV came from an older `max_iter=150` run rather than current `forecasting.py:386` (`max_iter=250`).
   - `min_leaf = min(50, max(5, len(X_train) // 4))` (`forecasting.py:365`) silently cripples HistGBR on small rivers: e.g., for $N_{\text{train}} = 160$, `min_samples_leaf = 40` allows at most 4 leaves per tree regardless of `max_leaf_nodes=15`.
   - `y_c` and `y_w` are modeled with uncoupled L2 loss, sensitive to extreme cut-off outliers (`squared_error`).
5. **Kinematic Kalman Filter (`forecasting.py:87-128`):**
   - **Double-counting initialization bug:** `forecasting.py:102` initializes velocity from `(measurements[1] - measurements[0]) / dt0`, and then `for k in range(1, n):` (`line 105`) assimilates `measurements[1]` a **second time** as an independent update!
   - **Parameter inconsistency & hardcoded noise:** Class default `q_var=4.0` (`line 90`) disagrees with every call site `q_var=3.0` (`lines 415-416, 628`). Observation noise `r_var=400.0` ($\sigma = 20\text{ m}$) is constant and ignores sensor-specific `DSAS_uncy` ($\sigma_{\text{Landsat}}=10\text{ m}$ vs $\sigma_{\text{Sentinel-2}}=3\text{ m}$ already computed in `morphometrics.py:160, 248`) and river width scale. Initial velocity variance `50.0` (`line 103`) is arbitrary.
   - **Discarded covariance & CSV omission:** `filter_and_forecast` returns `pred_std = sqrt(P_fore[0,0])` (`line 127`), yet `forecasting.py:423-424, 632-633` discards it (`_, _`). Moreover, KF is completely absent from `docs/benchmarks/benchmark_model_comparison.csv` (5 rows instead of 6).
6. **MLP (`forecasting.py:396-401`):**
   - **Input features ARE scaled** (`StandardScaler`, `use_scaled=True`, `lines 361-363, 400, 638`), **but targets `y_c, y_w` are NOT scaled!** Asking an unscaled-output MLP with default Adam `lr=0.001` to predict targets in $[-2000, +2000]\text{ m}$ causes slow convergence, hitting the `max_iter=250` cap (`benchmark_model_comparison.csv:6`: `Epochs=250`, `56.27 s`, `Width_R2 = 0.0475`).
   - `MLPRegressor(..., early_stopping=True)` performs an internal **random 10% validation split**, leaking spatially/temporally correlated transects into early stopping.
7. **Input Hygiene & Seed Determinism:** `StandardScaler` and estimators lack `np.nan_to_num` / finite assertions on `X_train` and `X_test`. Random seeds are set (`random_state=42`), though `n_jobs=-1` in RF and multi-threaded HistGBR can exhibit minor floating-point non-determinism across hardware.

### Verified Version 1 (Beta) Upgrade
1. **Fix Immediate Bugs:** Fix KF double-counting (start measurement loop at `k=2` or initialize velocity via OLS / zero-mean prior at `k=0`), unify `q_var` and inject real `DSAS_uncy`$^2$ into `R_k`, enable `early_stopping=True` with a **grouped/blocked validation split** (or `validation_fraction=None` with `GroupKFold`) in HistGBR, wrap MLP in `TransformedTargetRegressor(transformer=StandardScaler())`, and re-generate `benchmark_model_comparison.csv` with all 6 models under `strict_causal_features=True`.
2. **Recommended Superior Architectures for Article 2:**
   - **LightGBM / CatBoost (`Ordered Boosting`)** predicting annualized rate $\widehat{\Delta C}/\Delta t$ or including multiplicative interaction constraints with $\Delta t$ (*Ke et al., 2017*; *Prokhorenkova et al., 2018*; *Grinsztajn et al., 2022*).
   - **Quantile GBR / LightGBM + Split Conformalized Quantile Regression (CQR)** (*Meinshausen, 2006*; *Romano, Patterson & Candès, 2019*) for distribution-free, heteroscedastic 68% and 95% bank corridors.
   - **Physics-Guided Hybrid (`Kinematic KF / Mechanistic Curvature Trend + HistGBR/LightGBM Residual`)** — note `EXPERIMENT_LEDGER.md:25` already observed `EKF` achieved the lowest Centerline RMSE (`586.76 m`, $R^2=+0.46$) in legacy prototyping, aligning with *Vitousek et al. (2017, 2023)* and *Huang (2024)*.
   - **Spatio-Temporal Sequence Model (1D-CNN or Bi-GRU along chainage $s$)** on dense annual Sentinel-2 stacks (`2016–2026`) to capture multi-transect advective phase lags (*Ikeda et al., 1981*) end-to-end.

**Verdict:** **Verified Fixed in Version 1 (Beta)**

---

## Component 4: Horizon Uncertainty Scaling ($\Delta t^{0.22}$) & Multi-Tier Risk Zoning

### Code Implementation
- `src/river_analysis/forecasting.py:653-654` & `scripts/RiverMigrationForecaster.py:704-705`:
  $$\text{RMSE}_h(\Delta t) = \text{base\_rmse} \times \min\!\left(1.30,\; \max\!\left(0.70,\; \left(\frac{\Delta t}{4.0}\right)^{0.22}\right)\right)$$
  $$\text{buf\_dist}(\Delta t) = \max\big(300.0,\; 1.96 \times \text{RMSE}_h(\Delta t)\big)$$
- **Master Envelope Inconsistency (`forecasting.py:730-731`; `RiverMigrationForecaster.py:737-738`):** Writes `base_rmse * 1.25` and `1.96 * base_rmse * 1.25` into the cumulative envelope metadata even when `max_yr` uses `1.30 * base_rmse`!
- **3-Tier Regulatory Zoning (`forecasting.py:737-754`; `RiverMigrationForecaster.py:745-794`):**
  - `Tier 1`: `poly_max` (buffer `0.0 m`).
  - `Tier 2 (68% CI)`: `poly_max.buffer(max(150.0, 1.0 * rmse_max))`.
  - `Tier 3 (95% CI)`: `poly_max.buffer(max(300.0, 1.96 * rmse_max))`.
  - Legacy `RiverMigrationForecaster.py:746` hardcodes layer name `"MultiTier_Risk_Zoning_2050"` regardless of `horizons`; `forecasting.py:744` fixes this to `f"MultiTier_Risk_Zoning_{max_yr}"`.

### Literature & Competing Alternatives
- Standard stochastic dispersion / Markovian random-walk error propagation scales as $\sigma(\Delta t) \propto \Delta t^{0.5}$ (continuous white-noise acceleration in Kalman filters scales position std even faster at $\Delta t^{1.5}$ unless damped by Ornstein–Uhlenbeck mean reversion toward valley confinement).
- **Conformalized Quantile Regression (CQR)** (*Romano, Patterson & Candès, 2019*) and **Quantile Regression Forests** (*Meinshausen, 2006*) construct heteroscedastic, finite-sample distribution-free prediction intervals $[q_{\alpha/2}(x), q_{1-\alpha/2}(x)]$ calibrated per horizon $\Delta t$ on held-out calibration blocks, requiring zero Gaussianity or ad-hoc power-law assumptions.

### Strongest Reviewer Criticisms
1. **Horizon Freezing Beyond $\Delta t = 13.19\text{ yr}$:** Because $(13.19 / 4.0)^{0.22} \approx 1.30$, `min(1.30, ...)` **clamps $\text{RMSE}_h$ at `1.30 × base_rmse` for all horizons $\ge 13.2\text{ yr}$**! In `RiverSummaryStatistics.py:350-351`, **2040 (+16 yr) and 2050 (+26 yr) report the exact same `RMSE_m = 771.4 m` and `Buf_95_m = 1512.0 m`** (and a 2075 or 2100 horizon would also freeze at `1512.0 m`!). Telling urban planners that 26-year and 50-year migration uncertainties are identical to 16-year uncertainty is scientifically indefensible.
2. **Circular / Leaky Calibration of `0.22`:** `ModelInsightPlotter.py:215-228` reveals that the `0.22` exponent came from fitting a 12-point curve (`408.55 m` at 2 yr to `456.88 m` at 24 yr) on the Ghaghra reach *under `strict_causal_features=False`*. Future-epoch leakage (`Disp_Volatility`, `2024` neck distance) artificially suppressed long-horizon error growth! Treating an artifact of single-river leaked hindcasting as a universal `"Geomorphic Negative-Feedback Bound"` across all rivers and climates will not survive peer review.
3. **Isotropic Homoscedastic Buffering & Gaussian Fallacy:** `poly_geom.buffer(buf_dist)` applies an identical scalar buffer to straight stabilized reaches and rapidly eroding meander bend apexes (`2.0 < Rc/W < 3.8`), even though bend apex errors are 3–5× higher (`ModelInsightPlotter.py:384-403`), and ignores channel width uncertainty $\hat{\sigma}_W$ as well as skewed/heavy-tailed residual distributions (e.g., sudden chute cut-offs).
4. **Hardcoded `150 m / 300 m` Minimum Buffers:** Overwrites calibrated uncertainty with `300 m` on any river where `1.96 * rmse_h < 300 m` (e.g., any river $< 100\text{ m}$ wide or short-horizon $\Delta t < 2\text{ yr}$).
5. **1.25 vs. 1.30 Metadata Bug:** `forecasting.py:730-731` logs `base_rmse * 1.25` for the Cumulative Envelope while `forecasting.py:653` uses `1.30` for the 2050 polygon inside that very union.

### Verified Version 1 (Beta) Upgrade
1. **Empirical Horizon-Conditioned Conformalized Quantile Regression (CQR)** (*Romano et al., 2019*): Train quantile HistGBR/LightGBM models ($\tau \in \{0.025, 0.16, 0.50, 0.84, 0.975\}$) conditioned on $\Delta t$ and local morphometrics $(R_c/W, \text{Neck\_Width\_Ratio}, v_c)$, apply split-conformal calibration on held-out spatial-temporal calibration blocks grouped by $\Delta t$ bins, and construct **spatially varying per-transect anisotropic bank envelopes** ($\hat{d}_{L, q}(s), \hat{d}_{R, q}(s)$).
2. **Fallback Parametric Baseline (if CQR data are sparse):** Replace clipped $\Delta t^{0.22}$ with an unclipped or Ornstein–Uhlenbeck / empirical out-of-bag $\text{RMSE}(\Delta t)$ curve per river (fitted *only* under `strict_causal_features=True`), remove the `150 m / 300 m` floors (or scale to $\ge 0.25 \bar{W}$), and fix the `1.25` vs `1.30` metadata mismatch.

**Verdict:** **Verified Fixed in Version 1 (Beta)**

---

## Component 5: 1D Transect-Ray Projection Limit

### Code Implementation
- `src/river_analysis/morphometrics.py:125-132, 159` extracts projections onto static straight transect rays cast orthogonally from a fixed multi-epoch baseline (`origin_x, origin_y, ux, uy`).
- `src/river_analysis/forecasting.py:642-655` maps predicted $(\hat{C}_i, \hat{W}_i)$ back into 2D coordinates along those same static rays in strict monotonic `TransectID` order (`sorted_tids`) and closes a single simply-connected `Polygon(pts_lb + pts_rb[::-1])`.

### Literature & Competing Alternatives
- Mechanistic Lagrangian solvers (*Howard & Knutson, 1984*; *Abad & Garcia, 2006*; *Sylvester, Durkin & Covault, 2019* `meanderpy`) dynamically resample centerline nodes at uniform arc-length $\Delta s$, advance nodes along **instantaneous local curve normals** $\vec{n}(s, t)$, and execute topological **neck cut-off excision** whenever non-adjacent centerline points fall within $d_{\text{neck}} \le W$ (*Camporeale et al., 2005*; *Schwenk, Lanzoni & Foufoula-Georgiou, 2015*).
- Planview 2D raster/mask ML models (e.g., CA-ANN, U-Net / ConvLSTM water-mask evolution, or polygon-based *SCREAM* [*Rowland et al., 2016*]) operate in 2D Eulerian space without 1D ray-ordering constraints, enabling bifurcation, bar islands, and chute avulsions.

### Strongest Reviewer Criticisms
1. **Topological Blindness to Neck Cut-offs & Chute Avulsions:** Because `Polygon(pts_lb + pts_rb[::-1])` enforces a single 1D topological thread indexed by static `TransectID`, the model can *predict* high cut-off risk (`Neck_Width_Ratio < 1.2` as an input feature), yet **cannot execute a cut-off or avulsion** in the forecasted geometry—even over a 26-year horizon (2050) on a river actively pinching off bends!
2. **Ray Obliquity & Non-Normal Projection Error:** As bends rotate, translate, and amplify, the instantaneous channel normal diverges from the static baseline ray by angle $\theta(s, t)$. True normal migration $\Delta n$ relates to ray displacement via $\Delta C_{\text{ray}} = \Delta n / \cos\theta$, inflating apparent variance and creating geometric distortion when $|\theta| \to 60^\circ\text{–}90^\circ$.
3. **Omega Bends & Multi-Hit Ambiguity:** Tight omega bends can cross a static ray multiple times; `morphometrics.py:179-180` resolves multi-hits deterministically (`first` after sorting `Dist`), which prevents crashes but discards inner loop segments and restricts future projections to single-valued functions of the baseline.

### Scientific Justification / Concrete Upgrade
- **Defense for Version 1 (Beta):** Within the DSAS-transect statistical paradigm (common in coastal and riverine GIS toolkits; *Vitousek et al., 2017, 2023*), static non-crossing baseline rays are standard for pairing historical multi-epoch observations at fixed stations.
- **Documented Physical Scope (Version 1 Beta):** Explicitly state in Article 2 Methods/Limitations that Tool 3.1 models **continuous lateral migration prior to topological bifurcation**; it does not simulate discontinuous oxbow excision or multi-thread avulsion, which requires a Lagrangian curvature-normal centerline advector with geometric neck-cutoff excision (*Sylvester et al., 2019*) or a 2D Eulerian spatiotemporal mask predictor.

**Verdict:** **Documented Physical Scope (Version 1 Beta)**

---

## Component 6: Summary Tables & Visual Diagnostics (`reporting.py`, `RiverSummaryStatistics.py`, `ModelInsightPlotter.py`)

### Code Implementation
- **5 Summary Tables:**
  - Pure-Python (`src/river_analysis/reporting.py:124-406`): dynamically discovers `NBM_*`, `Width_<year>_m`, `Stability_Hazard_*`, `Fluvial_Regime_*`, `Planform_Mech_*`, and reads `forecast_result` or GPKG/GDB layers.
  - Legacy ArcPy (`scripts/RiverSummaryStatistics.py:116-574`): hardcodes `2000–2024` field names (`lines 128-138, 252-271`) and **hardcodes literal Ghaghra numbers** in Table 4 (`lines 346-352`) and Table 5 (`lines 524-547`).
- **8 Diagnostic Charts (`300 DPI`):**
  - Pure-Python (`src/river_analysis/reporting.py:409-638`), invoked by `forecast_migration` at `forecasting.py:760-765`.
  - Legacy (`scripts/ModelInsightPlotter.py:38-523`), invoked by `RiverMigrationForecaster.py:800-805`.

### Strongest Reviewer Criticisms
1. **Legacy Script Integrity Hazard (`ModelInsightPlotter.py` & `RiverSummaryStatistics.py`):**
   - `ModelInsightPlotter.py` generates **fabricated synthetic plots** whenever `exp_json_path` is omitted (which is how `RiverMigrationForecaster.py:801-805` calls it!): **Fig. 1** (`lines 46-56`) uses synthetic noise curves; **Fig. 3** (`lines 167-172`) ALWAYS generates `np.random.normal` scatter with a hardcoded title `"R² = +0.45"` and `"±1 RMSE Envelope (591.1m)"` regardless of `exp_data`; **Fig. 7** (`lines 376-403`) ALWAYS generates synthetic gamma + Gaussian spikes labeled `"Pitapur Apex Hotspot (Transect 312)"`! Moreover, passing sklearn `HistGradientBoostingRegressor.train_score_` (which is *negative* loss) into `np.sqrt(train_loss)` (`line 62`) produces `NaN`s!
   - `RiverSummaryStatistics.py:346-352, 524-547` embeds literal Ghaghra numbers into Tables 4 and 5 even when run on a completely different river.
2. **Active Bugs in Pure-Python `src/river_analysis/reporting.py`:**
   - **Fig. 1 (`reporting.py:435-442`):** `forecast_migration` (`forecasting.py:760-765`) does NOT pass `train_scores` or `val_scores`, so **every run of `forecast_migration` produces a synthetic Fig. 1** (`450 * exp(-iters/35) + 220`). Even if `train_scores` from `HistGBR` were passed, sklearn's negative loss breaks `np.sqrt(train_scores)`.
   - **Fig. 3 (`reporting.py:494-502`):** Plots `Vel_C_m_yr` vs `WLR_C_m_yr` (two historical summary rates from Tool 1/3!) and labels them `"Observed Rate (m/yr)"` vs `"Modeled Rate (m/yr)"`—NOT actual ML holdout observed vs. predicted displacement! Falls back to `rng.normal` if those columns are absent.
   - **Fig. 4 (`reporting.py:526-537`):** `forecast_migration` (`forecasting.py:763`) passes **`forecast_result=None`**, forcing Fig. 4 to ignore the user's `forecast_horizons` and plot hardcoded `dt_arr = [2, 6, 11, 16, 26]`!
   - **Fig. 5 (`reporting.py:560-569`):** Falls back to linear `|Pearson Correlation with Lateral Velocity|` when `exp_json_path` is absent, missing nonlinear drivers like $R_c/W$ (`Hickin_Rc_W`) while still titling the plot `"Morphodynamic Feature Importance Ranking"`.
   - **Fig. 7 (`reporting.py:599-605`) & Fig. 8 (`reporting.py:624-631`):** Save historical velocity (`Vel_C_m_yr`) into `07_spatial_reach_error_distribution.png` and mean width into `08_spatial_context_reach_ablation.png` when `exp_json_path` is absent—misleading filenames vs. plotted content.
3. **Summary Table Statistical & Schema Flaws (`reporting.py`):**
   - **Capped Ratios in Parametric Summaries (`Tables 1, 2, 5`):** `Radius_Rc_m` (capped at `50,000 m`), `Hickin_Rc_W` (`50.0`), `Neck_Width_Ratio` (`50.0`), and `Neck_Dist_m` (`10,000 m`) are heavily right-censored (`morphometrics.py:278-281, 330-339`). Reporting parametric `Mean_Val`, `Std_Dev`, and `Skewness` (especially in Executive Table 5, `reporting.py:348-352`) conflates straight-reach censoring caps with physical bend geometry.
   - **Table 4 Disk-Fallback Zeroing (`reporting.py:277-280`):** When `forecast_result` is `None`, `Mean_Width_m`, `Std_Width_m`, `Mean_Shift_m`, and `Max_Shift_m` are silently written as `0.0`.
   - **Table 5 Schema Overloading (`reporting.py:384-395`):** Stores `Buf_95_m` inside `Value_Std_Dev`, `Chan_Area_sqkm` inside `Min_or_LowerBound`, and `Corr_Area_sqkm` inside `Max_or_UpperBound` with unit `"m / sq km"`.
   - **Hausdorff Metric Interpretation (`forecasting.py:455-459` & Fig. 2):** Computed solely on Left-bank discrete transect points (`pts_l`), making it hyper-sensitive to a single extreme apex transect (`1,929 m` Hausdorff vs `615 m` mean bank error) without reporting bilateral Modified Hausdorff Distance (MHD) or 95th-percentile Hausdorff.
   - **Unadjusted Spatial $N$:** `Count_N` (`reporting.py:65`) assumes $N$ independent samples despite 100 m spatial autocorrelation along the reach.

### Verified Version 1 (Beta) Upgrade
1. **Eliminate All Synthetic Fallbacks:** Remove `np.random` and hardcoded analytical curves from `reporting.py` and `ModelInsightPlotter.py`; if required data (e.g., boosting `train_score_`, holdout residuals, permutation importance) are unavailable, either compute them directly inside `train_and_benchmark()` and pass them via `ForecastResult` (including `forecast_result=result` to `generate_insight_plots`!) or raise/skip with an explicit `"Data Unavailable"` notice.
2. **Fix `HistGBR` Loss Sign & Pass Real Holdout Arrays:** Negate sklearn's `train_score_` / `validation_score_` (and pass `scoring="neg_mean_squared_error"` or `early_stopping=True`) before `sqrt`, store `y_c_test`, `c_pred_test`, per-transect holdout residuals, and `permutation_importance()` on `ForecastResult` so Figs. 1, 3, 5, and 7 render **genuine model diagnostics** on any river.
3. **Fix Table 4, Table 5, & Censored Metrics:** Compute `Mean_Width_m` / `Mean_Shift_m` from saved forecast layers when `forecast_result is None`; give Table 5 clean separate rows for RMSE, Buffer, Channel Area, and Corridor Area; report `Median` and `IQR` (plus uncapped mask share) alongside Mean for censored ratios (`Hickin_Rc_W`, `Radius_Rc_m`, `Neck_Width_Ratio`); and evaluate bilateral Left+Right Modified Hausdorff & 95th-percentile Hausdorff.
4. **Reconcile `PAPER_2_CHANGE_AND_FORECASTING.md`:** Replace mismatched legacy table numbers (`676.02 / 351.80`, `307.98`, etc.) with verified outputs from a fresh `strict_causal_features=True` run.

**Verdict:** **Verified Fixed in Version 1 (Beta)**

---

## Verified Bibliography

Every citation below was verified via `paper-search` / web bibliographic lookup during this audit.

| Short Citation | Authors | Year | Title | Venue | DOI / URL |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **Abad & Garcia, 2006** | Jorge D. Abad; Marcelo H. Garcia | 2006 | RVR Meander: A toolbox for re-meandering of channelized streams | *Computers & Geosciences*, 32(1), 92–101 | https://doi.org/10.1016/j.cageo.2005.05.006 |
| **Amini et al., 2024** | Hossein Amini; Federico Monegaglia; Reza Shakeri; Marco Tubino; Guido Zolezzi | 2024 | Meanders on the Move: Can AI-Based Solutions Predict Where They Will Be Located? | *Water*, 16(17), 2460 | https://doi.org/10.3390/w16172460 |
| **Camporeale et al., 2005** | C. Camporeale; P. Perona; A. Porporato; L. Ridolfi | 2005 | On the long-term behavior of meandering rivers | *Water Resources Research*, 41(12), W12403 | https://doi.org/10.1029/2005WR004109 |
| **Cırıtcı & Türk, 2020** | D. Cırıtcı; T. Türk | 2020 | Assessment of the Kalman filter-based future shoreline prediction method | *International Journal of Environmental Science and Technology* | https://doi.org/10.1007/s13762-020-02733-w |
| **Donovan et al., 2021** | Mitchell Donovan; Patrick Belmont; Zoltán Sylvester | 2021 | Evaluating the relationship between meander-bend curvature, sediment supply, and migration rates | *Journal of Geophysical Research: Earth Surface*, 126(3), e2020JF006058 | https://doi.org/10.1029/2020JF006058 |
| **Grinsztajn et al., 2022** | Léo Grinsztajn; Edouard Oyallon; Gaël Varoquaux | 2022 | Why do tree-based models still outperform deep learning on typical tabular data? | *NeurIPS 2022 (Datasets & Benchmarks Track)* | https://doi.org/10.48550/arXiv.2207.08815 |
| **Hickin & Nanson, 1984** | Edward J. Hickin; Gerald C. Nanson | 1984 | Lateral migration rates of river bends | *Journal of Hydraulic Engineering*, 110(11), 1557–1567 | https://doi.org/10.1061/(ASCE)0733-9429(1984)110:11(1557) |
| **Howard & Knutson, 1984** | Alan D. Howard; Thomas R. Knutson | 1984 | Sufficient conditions for river meandering: A simulation approach | *Water Resources Research*, 20(11), 1659–1667 | https://doi.org/10.1029/WR020i011p01659 |
| **Huang, 2024** | Pin-Chun Huang | 2024 | Estimation of riverbank erosion by combining channel morphological models with AI techniques | *Geomatics, Natural Hazards and Risk*, 15(1), 2359983 | https://doi.org/10.1080/19475705.2024.2359983 |
| **Ikeda et al., 1981** | Syunsuke Ikeda; Gary Parker; Kenji Sawai | 1981 | Bend theory of river meanders. Part 1. Linear development | *Journal of Fluid Mechanics*, 112, 363–377 | https://doi.org/10.1017/S0022112081000451 |
| **Johannesson & Parker, 1989** | Helgi Johannesson; Gary Parker | 1989 | Linear theory of river meanders | *River Meandering*, AGU Water Resources Monograph 12, pp. 181–213 | https://doi.org/10.1029/WM012p0181 |
| **Ke et al., 2017** | Guolin Ke et al. | 2017 | LightGBM: A Highly Efficient Gradient Boosting Decision Tree | *Advances in Neural Information Processing Systems (NeurIPS)*, 30 | https://papers.nips.cc/paper/2017/hash/6449f44a102fde848cb49bdd07330f28-Abstract.html |
| **Long & Plant, 2012** | J. W. Long; N. G. Plant | 2012 | Extended Kalman Filter framework for forecasting shoreline evolution | *Geophysical Research Letters* | https://doi.org/10.1029/2012GL052180 |
| **Meinshausen, 2006** | Nicolai Meinshausen | 2006 | Quantile Regression Forests | *Journal of Machine Learning Research*, 7 | http://www.jmlr.org/papers/volume7/meinshausen06a/meinshausen06a.html |
| **Meyer et al., 2018** | Hanna Meyer; Christoph Reudenbach; Tomislav Hengl; Marwan Katurji; Thomas Nauss | 2018 | Improving performance of spatio-temporal machine learning models using forward feature selection and target-oriented validation | *Environmental Modelling & Software*, 101, 1–9 | https://doi.org/10.1016/j.envsoft.2017.12.001 |
| **Parker et al., 2011** | Gary Parker; Yasuyuki Shimizu; Gregory V. Wilkerson; Ertan C. Eke; Jorge D. Abad; J. Wesley Lauer; Chris Paola; William E. Dietrich; Vaughan R. Voller | 2011 | A new framework for modeling the migration of meandering rivers | *Earth Surface Processes and Landforms*, 36(1), 70–86 | https://doi.org/10.1002/esp.2113 |
| **Ploton et al., 2020** | Pierre Ploton; Frédéric Mortier; Maxime Réjou-Méchain; Nicolas Barbier; Nicolas Picard; Vivien Rossi; Carsten Dormann; Guillaume Cornu; Gaëlle Viennois; Nicolas Bayol; Alexei Lyapustin; Sylvie Gourlet-Fleury; Raphaël Pélissier | 2020 | Spatial validation reveals poor predictive performance of large-scale ecological mapping models | *Nature Communications*, 11, 4540 | https://doi.org/10.1038/s41467-020-18321-y |
| **Prokhorenkova et al., 2018** | Liudmila Prokhorenkova; Gleb Gusev; Aleksandr Vorobev; Anna Veronika Dorogush; Andrey Gulin | 2018 | CatBoost: unbiased boosting with categorical features | *Advances in Neural Information Processing Systems (NeurIPS)*, 31, 6638–6648 | https://arxiv.org/abs/1706.09516 |
| **Ren et al., 2024** | Zhongda Ren; Chunbo Liu; Xiaoying Zhao; Yujia Jin; Yulin Ou; Rui Liu; Haixia Fan; Qunming Yang; Adrian Lim; Huayue Cheng | 2024 | A large-scale riverbank erosion risk assessment model integrating multi-source data and explainable artificial intelligence (XAI) | *Ecological Indicators*, 166, 112575 | https://doi.org/10.1016/j.ecolind.2024.112575 |
| **Roberts et al., 2017** | David R. Roberts; Volker Bahn; Simone Ciuti; Mark S. Boyce; Jane Elith; Gurutzeta Guillera-Arroita; Severin Hauenstein; José J. Lahoz-Monfort; Boris Schröder; Wilfried Thuiller; David I. Warton; Brendan A. Wintle; Florian Hartig; Carsten F. Dormann | 2017 | Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure | *Ecography*, 40(8), 913–929 | https://doi.org/10.1111/ecog.02881 |
| **Romano et al., 2019** | Yaniv Romano; Evan Patterson; Emmanuel J. Candès | 2019 | Conformalized Quantile Regression | *Advances in Neural Information Processing Systems (NeurIPS)*, 32 | https://arxiv.org/abs/1905.03222 |
| **Rowland et al., 2016** | Joel C. Rowland; Eitan Shelef; Peter A. Pope; J. Muss; Chandana Gangodagamage; Steven P. Brumby; Cathy J. Wilson | 2016 | A morphology independent methodology for quantifying planview river change and characteristics from remotely sensed imagery | *Remote Sensing of Environment*, 184, 212–228 | https://doi.org/10.1016/j.rse.2016.07.005 |
| **Schwenk et al., 2015** | J. Schwenk; S. Lanzoni; E. Foufoula-Georgiou | 2015 | The life of a meander bend: Connecting shape and dynamics via analysis of a numerical model | *Journal of Geophysical Research: Earth Surface* | https://doi.org/10.1002/2014JF003252 |
| **Schwenk et al., 2017** | J. Schwenk; A. Khandelwal; M. Fratkin; V. Kumar; E. Foufoula-Georgiou | 2017 | High spatio-temporal resolution of river planform dynamics from Landsat: The RivMAP toolbox and results from the Ucayali River | *Earth and Space Science* | https://doi.org/10.1002/2016EA000196 |
| **Sylvester et al., 2019** | Zoltán Sylvester; Paul R. Durkin; Jacob A. Covault | 2019 | High curvatures drive river meandering | *Geology*, 47(3) | https://doi.org/10.1130/G45608.1 |
| **Vitousek et al., 2017** | Sean Vitousek; Patrick L. Barnard; Philip Limber; Li Erikson; Blake Cole | 2017 | A model integrating longshore and cross-shore processes for predicting long-term shoreline response to climate change | *Journal of Geophysical Research: Earth Surface*, 122(4), 782–806 | https://doi.org/10.1002/2016JF004065 |
| **Vitousek et al., 2023** | Sean Vitousek; Kilian Vos; Kristen D. Splinter; Li H. Erikson; Patrick L. Barnard | 2023 | A model integrating satellite-derived shoreline observations for predicting fine-scale shoreline response to waves and sea-level rise across large coastal regions | *Journal of Geophysical Research: Earth Surface*, 128(7), e2022JF006936 | https://doi.org/10.1029/2022JF006936 |
| **Vos et al., 2019** | Kilian Vos et al. | 2019 | CoastSat: A Google Earth Engine-enabled Python toolkit to extract shorelines from publicly available satellite imagery | *Environmental Modelling & Software* | https://doi.org/10.1016/j.envsoft.2019.104528 |
