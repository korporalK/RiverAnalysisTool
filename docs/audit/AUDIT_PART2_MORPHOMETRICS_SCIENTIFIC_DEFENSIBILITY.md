# Scientific Defensibility Audit: Part 2 (Tools 2.1–2.4 — Bank Change, Custom Period, Morphometrics, and Channel Dynamics)

**Target Repository:** `c:\Attic\Projects\Spatial\RiverAnalysisTool`  
**Audited Codebase:**
- Pure-Python Core (`src/river_analysis/`): [`change.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py), [`morphometrics.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py), [`dynamics.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py) (plus Part 1/chain interfaces [`extraction.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/extraction.py), [`crs.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/crs.py), [`pipeline.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/pipeline.py))
- ArcGIS Pro Script Parity Layer (`scripts/`): [`RiverAnalysisTool.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverAnalysisTool.py), [`CustomPeriodChangeCalculator.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/CustomPeriodChangeCalculator.py), [`BanklineMorphometrics.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/BanklineMorphometrics.py), [`ChannelDynamicsCalculator.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/ChannelDynamicsCalculator.py)

---

## Executive Summary & Critical Chain Findings

Part 2 implements a four-stage DSAS-inspired planform analytics chain (Tool 2.1 Bank Change $\rightarrow$ Tool 2.2 Custom Period $\rightarrow$ Tool 2.3 29-Field Morphometrics $\rightarrow$ Tool 2.4 Channel Dynamics & Regime Classification). While the underlying DSAS rate metrics (`NBM`, `EPR`, `LRR`, `WLR`), Hickin–Nanson curvature scaling ($R_c/W$), and cutoff proximity concepts are grounded in established coastal/fluvial literature, **deep audit of the code reveals seven high-severity mathematical, geospatial, and statistical vulnerabilities** that a quantitative Reviewer #2 will immediately target:

| # | Severity | Component | Finding | Verdict |
|---|---|---|---|---|
| 1 | **Critical** | Part 1 $\rightarrow$ Part 2 CRS Chain | Part 1 exports `EPSG:3857` Web Mercator ([`extraction.py:1136-1139`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/extraction.py#L1136-L1139)), which passes `is_projected == True` in Tools 2.1–2.4. `Scale_Correction_k` is computed in Tool 2.3 ([`morphometrics.py:266-267`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L266-L267)) **but never applied** anywhere—inflating all linear metrics by $\sec(\phi)$ (e.g., $+10.3\%$ at $25^\circ\text{N}$, $+41.4\%$ at $45^\circ\text{N}$). | **Improve Now (V1.2)** |
| 2 | **Critical** | Tool 2.1 (`WLR_SE`) | Dimensional algebra error in [`change.py:569-570`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L569-L570): `s2` cancels weight scaling in the numerator while `ss_xx_w` retains $w_i = 1/\sigma_i^2$, making `WLR_SE` have units of $\text{m}^2/\text{yr}$ and inflating SE by $\bar{\sigma}$ ($3\times\text{–}10\times$). | **Improve Now (V1.2)** |
| 3 | **Critical** | Tool 2.3 (`Asymmetry_Ratio`) | [`morphometrics.py:325-327`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L325-L327) computes $(\Delta p_L - \Delta p_R)/(|\Delta p_L|+|\Delta p_R|)$. Because both $p_L$ and $p_R$ are measured from the right baseline, $\Delta p_L - \Delta p_R = \Delta W$ (**width change**), giving `0.0` for pure lateral migration and `±1.0` for symmetrical widening/narrowing—the exact inverse of its label `"Migration Asymmetry Ratio"`. | **Improve Now (V1.2)** |
| 4 | **Critical** | Tool 2.3 (`Accel_C_m_yr2`) | When `len(years) == 2`, `prev2_yr = prev_yr` ([`morphometrics.py:195-197`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L195-L197)) sets `v_prev = 0` and divides `v_curr` by $(\Delta t+1)/2$, fabricating non-zero acceleration from 2 epochs and triggering false hazard scores in Tool 2.4. | **Improve Now (V1.2)** |
| 5 | **High** | Tools 2.1–2.3 Multi-Hit Disambiguation | Omega-bend double-hits are resolved **three incompatible ways**: Tool 2.1 keeps the *last* list element ([`change.py:648`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L648)), Tool 2.2 keeps *min distance* on both banks ([`change.py:811-812`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L811-L812)), Tool 2.3 keeps *max* Left / *min* Right ([`morphometrics.py:179-183`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L179-L183)), and `BanklineMorphometrics.py:94-95` crashes. | **Improve Now (V1.2)** |
| 6 | **High** | Tools 2.1 & 2.3 Planform Geometry | Mega-river hard-coded constants (`1500 m`, `4000 m`, `15000 m`), valley-normal right-bank baseline (oblique widths/migration), greedy pruning undersampling bend apices & breaking uniform $\Delta s$ for Menger curvature, index-based `Curv_Lag_Up1..5` and `Neck_Dist_m` (`|i-j| > 15`). | **Improve Now (V1.2) / Document (V2.0)** |
| 7 | **High** | Tool 2.4 Regimes & Hazard Score | Sample-dependent `0.25 * std(NBM)` without physical sensor error floor; temporal anachronism (applying 2024 curvature to historical NBM periods); uncalibrated dimensional thresholds (`>15 m`, `>20 m`, `>25 m`, `|κ|>0.00015`); uncalibrated additive hazard score (`+4/+3/+2/+1`). | **Improve Now (V1.2)** |

---

## Separation of Literature-Backed Standards vs. Empirical Heuristics

| Category | Components in Part 2 | Scientific Status |
|---|---|---|
| **Physics- & DSAS-Backed Standards** | `NBM`, `EPR`, `LRR`, `WLR` slope equations (`change.py:528-563`); inverse-variance weighting $w_i = 1/\sigma_i^2$ (`change.py:552`); Hickin–Nanson dimensionless ratio $R_c/W$ (`morphometrics.py:281`); normalized width $W/\bar{W}$ (`morphometrics.py:324`); curvature-lag concept (`morphometrics.py:284-288`); neck-cutoff risk at $D_{\text{neck}}/W \lesssim 1\text{–}2$ (`dynamics.py:127-130`); Web Mercator inverse scale factor $\text{sech}(y/R)$ (`morphometrics.py:267`). | Established by peer-reviewed literature [Himmelstoss et al., 2021; Dolan et al., 1991; Hickin & Nanson, 1975, 1984; Howard & Knutson, 1984; Battersby et al., 2014], subject to implementation bug fixes. |
| **Empirical Heuristics Needing Calibration / Dimensionless Reformulation** | `auto_detect_optimal_morphometry` multipliers & floors (`1.35 * W_mean`, `1500 m`, `4000 m`, `15000 m`); `|i - j| > 15` neck index gap; fixed `k_win = 5` & `Lag_Up1..5` index lags; `stable_threshold = 0.25 * std(NBM)`; `1/2 SD` degree bins; `neck_w_ratio < 1.2 / 2.0 / 3.5`; dimensional `width_change > 15 m`, `migration > 20 / 25 m`, `|curv| > 0.0001 / 0.00015`, `accel_c > 1 / 2 / 5`; 14-class waterfall; additive `+4/+3/+2/+1` hazard weights. | Custom heuristics tuned implicitly to ~1 km Ganga-scale alluvial channels; fail dimensional invariance across stream orders and lack multi-river empirical calibration. |

---

## End-to-End Part 1 $\rightarrow$ Part 2 Chain Analysis

### 1. Coordinate Reference System Propagation (`EPSG:3857` Web Mercator Trap)
- **Code Implementation:** Part 1 ([`extraction.py:1136-1139`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/extraction.py#L1136-L1139)) writes `Left_Bank`, `Right_Bank`, `Centerline`, and `River_Polygon` in **`EPSG:3857`** (Web Mercator). In Part 2, [`change.py:610-614`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L610-L614), [`change.py:750-751`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L750-L751), [`morphometrics.py:102-103`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L102-L103), [`dynamics.py:304-305`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L304-L305), and all four `scripts/*.py` files check only `is_projected` (`sr.type != "Projected"`). Because `EPSG:3857` is classified as a projected CRS by `pyproj` and `arcpy`, **Part 2 silently accepts Web Mercator pseudo-meters without reprojection**, even though [`DynamicUTMTransformer`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/crs.py#L24-L125) is imported at [`change.py:29`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L29) and never called. Furthermore, Tool 2.3 computes `Scale_Correction_k = 1 / cosh(cy_curr / 6378137.0)` ([`morphometrics.py:266-267`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L266-L267)), stores it as an attribute, and **never multiplies or divides any metric by it** in Tools 2.1–2.4 or Part 3 (`forecasting.py`).
- **Literature & Competing Alternatives:** Web Mercator introduces a latitude-dependent linear scale inflation $k_{\text{WM}}(\phi) = \sec(\phi) = \cosh(y/R)$ [Battersby et al., 2014]. Standard fluvial toolboxes (e.g., RivMAP [Schwenk et al., 2017]) require equal-area or conformal local UTM coordinates.
- **Strongest Reviewer Criticisms:** Every linear rate (`NBM`, `EPR`, `LRR`, `WLR`, `Vel_C_m_yr`), channel width (`Width_<year>_m`, `W_curr_m`), radius (`Radius_Rc_m`), and curvature (`Curv_Center_1_m`, biased by $\cos\phi$) reported on Part 1 outputs is systematically inflated by $+10.3\%$ at $25^\circ\text{N}$ (Ganga), $+41.4\%$ at $45^\circ\text{N}$ (Po/Mississippi), and $+83.6\%$ at $57^\circ\text{N}$ (Beatton River), invalidating cross-latitude comparison and all dimensional thresholds (`>15 m`, `1500 m`, `|curv| > 0.00015`).
- **Scientific Justification / Defense OR Better Alternative:** Reproject inputs automatically to local UTM via `DynamicUTMTransformer` (or reject `EPSG:3857` with an explicit warning/auto-projection) at the entry of `analyze_bank_change` and `compute_morphometrics`, and retain `Scale_Correction_k` strictly as a QA field (equal to `1.0` in UTM).
- **Verdict:** **Improve Now (V1.2)**

### 2. Date Truncation & Temporal Metadata Continuity
- **Code Implementation:** Part 1 writes `DSAS_date = f"15/10/{yr}"` ([`extraction.py:1116`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/extraction.py#L1116)) and `DSAS_uncy = 3.0 if yr >= 2016 else 10.0` ([`extraction.py:1125,1130`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/extraction.py#L1125-L1130)). Tool 2.1 collapses parsed dates to `datetime.date(y, 1, 1)` ([`change.py:645,661-662`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L645-L662); [`RiverAnalysisTool.py:610,640-641`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverAnalysisTool.py#L610-L641)), and Tool 2.3 groups strictly by `dt_obj.year` ([`morphometrics.py:165`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L165)). By contrast, Tool 2.2 preserves exact `datetime.date` (`(e_date - s_date).days / 365.25`, [`change.py:828`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L828)).
- **Strongest Reviewer Criticisms:** Sub-annual or post-monsoon vs. pre-monsoon surveys within the same year overwrite each other in Tools 2.1 and 2.3, and irregular inter-annual survey dates (e.g., March 2018 vs. November 2020 = 2.67 yr, treated as 2.0 yr) introduce up to $\pm 33\%$ rate bias in `EPR`/`LRR`/`Vel_C` between Tool 2.1 and Tool 2.2.
- **Better Alternative:** Preserve full `datetime.date` objects (`_date_obj`) in Tool 2.1 and Tool 2.3 fractional-year regression (`(d - d_0).days / 365.25`).
- **Verdict:** **Improve Now (V1.2)**

### 3. Parity Gaps Between `src/river_analysis/` and `scripts/`
Auditing both codebases revealed non-trivial behavioral drift between the pure-Python package and the ArcGIS Pro toolbox scripts:
1. [`RiverAnalysisTool.py:622-627,658-681`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverAnalysisTool.py#L622-L681) omits `DSAS_uncy`, `WLR_{L,R}_m_yr`, `WLR_{L,R}_R2`, `WLR_{L,R}_SE`, and `Mean_Width_m`, which exist in [`change.py:424,551-576,676-677`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L424-L677).
2. [`RiverAnalysisTool.py:390,438`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverAnalysisTool.py#L390-L438) uses ArcGIS `SmoothLine(..., "PAEK")`, whereas [`change.py:92-139`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L92-L139) uses Gaussian convolution + Douglas-Peucker simplification.
3. [`BanklineMorphometrics.py:94-95`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/BanklineMorphometrics.py#L94-L95) uses `.pivot(...)` (which crashes with `ValueError` on omega-bend double hits), whereas [`morphometrics.py:179-183`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L179-L183) uses `pivot_table(..., aggfunc="first")`.
4. [`ChannelDynamicsCalculator.py:413-416`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/ChannelDynamicsCalculator.py#L413-L416) relies on `ToolValidator` to expand `param_mode` strings and falls back to all periods in standalone Python calls, whereas [`dynamics.py:323-343`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L323-L343) parses `"consecutive"` and `"recent"` directly.

---

## Tool 2.1: River Bank Change Analysis (`change.py`, `RiverAnalysisTool.py`)

### 2.1.1 Auto-Morphometry Heuristics (`auto_detect_optimal_morphometry`)

#### Code Implementation
- [`change.py:159-218`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L159-L218) (parity: [`RiverAnalysisTool.py:91-164`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverAnalysisTool.py#L91-L164)):
  - Samples `primary` (most recent right bank) at step $\Delta d = \max(200.0, L_{\text{reach}} / 200.0)$ and measures `lb_g.distance(pt)` against **all historical left-bank geometries** (`all_lb`), retaining distances $20.0 < d < 15000.0\text{ m}$ (`change.py:188-194`).
  - Computes empirical parameters with hard-coded metric floors:
    $$\text{opt\_offset} = \text{round}\!\left(\max(1.35\,\bar{W},\; 1500.0),\; -2\right)$$
    $$\text{opt\_b\_smooth} = \text{round}\!\left(\max(4.0\,\bar{W},\; 4000.0),\; -2\right)$$
    $$\text{opt\_length} = \text{round}\!\left(\text{opt\_offset} + 1.45\,W_{p95} + 500.0,\; -2\right)$$
    $$\text{opt\_t\_smooth} = \text{round}\!\left(\max(15.0\,\bar{W},\; 15000.0),\; -2\right)$$
  - In [`change.py:368,378,401`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L368-L401), `macro_smooth` is further floored at `15000.0 m`, `max_test_len` at `7500.0 m`, and fallback length capped at `min(default_length_m, 3000.0)`.

#### Literature & Competing Alternatives
- Planform parameterization in fluvial geomorphology scales all reach-averaging windows, smoothing lengths, and transect spans strictly as dimensionless multiples of bankfull channel width $W$—for example, meander wavelengths $\lambda \approx 10\text{–}14\,W$ [Leopold & Wolman, 1960] and RivMAP smoothing/corridor windows parameterized relative to median $W$ [Schwenk et al., 2017].
- USGS DSAS v5.1 [Himmelstoss et al., 2021] treats baseline offset, smoothing, and cast length as user-specified scale parameters rather than imposing fixed kilometer-scale floors.

#### Strongest Reviewer Criticisms
1. **Violation of Scale Invariance:** Hard floors (`1500 m` offset, `4000 m` baseline smoothing, `15000 m` transect smoothing) assume a ~1 km wide mega-river (e.g., Ganga/Brahmaputra). On a $30\text{ m}$–$150\text{ m}$ wide river, `15000 m` smoothing is $100\text{–}500\,W$ ($\sim 10\text{–}50$ meander wavelengths!), collapsing the orientation line into a straight valley chord and causing transects to cross sinuous bends obliquely. Conversely, `dist_w < 15000.0` truncates multi-thread mega-rivers exceeding $15\text{ km}$ width.
2. **Conflation of Width and Corridor Envelope:** Sampling `lb_g.distance(pt)` across *all* historical epochs (`all_lb`) mixes contemporary channel width with multi-decadal migration amplitude and cross-loop proximity on tight bends, biasing `w_mean` and `w_p95`.
3. **Unjustified Multipliers:** No sensitivity analysis supports `1.35`, `4.0`, `1.45`, or `15.0`.

#### Scientific Justification / Defense OR Better Alternative
- **Defense:** On large alluvial rivers ($W \approx 800\text{–}2500\text{ m}$), smoothing the orientation baseline at $\sim 15\,W$ suppresses local point-bar scallops so transects approximate valley-axis normals and avoid excessive ray crossings.
- **Better Alternative:** Remove all hard kilometer floors (`1500 m`, `4000 m`, `15000 m`, `7500 m`, `3000 m`, `20 m < w < 15000 m`); measure $\bar{W}$ and $W_{p95}$ strictly on **contemporary same-year bank pairs**; and express all smoothing/offset rules purely as dimensionless multiples of $\bar{W}$ (with a user-overridable parameter).

#### Verdict
**Improve Now (V1.2)**

---

### 2.1.2 Right-Bank Envelope Baseline & Pseudo-PAEK Smoothing vs. Centerline-Fitted Coordinates

#### Code Implementation
- [`smooth_polyline_paek`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L92-L139): Resamples along arc length (`step` $10\text{–}100\text{ m}$), applies a 1D **Gaussian kernel** ($\sigma_{\text{steps}} = 0.25 \cdot \text{tol} / \Delta s$, truncated at $\pm 3\sigma$) with edge-padding and linear endpoint taper, followed by `LineString.simplify(..., preserve_topology=True)`.
- [`generate_right_bank_baseline`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L221-L332): Buffers all historical right-bank lines by `offset_m`, takes `unary_union` exterior boundary, extracts the right-flank path via tangent-normal probes `n_entry = (t_entry[1], -t_entry[0])`, filters acute hooks (`dot < -0.2`), adds linear tangent extensions, and smooths.
- [`generate_non_crossing_transects`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L368-L404): Casts rays at `perp_rad = tangent_rad + pi/2` from the `baseline` using tangents projected onto `orientation_line` (`smooth(baseline, >=15000 m)`).

#### Literature & Competing Alternatives
- **True PAEK vs. Gaussian Smoothing:** Bodansky et al. [2002] defined Polynomial Approximation with Exponential Kernel (PAEK) as local weighted polynomial regression over arc-length windows (implemented in Esri `SmoothLine`), not a zero-order Gaussian moving average + Douglas-Peucker simplification.
- **Unilateral Baseline vs. Centerline-Fitted $(s, n)$ Coordinates:** While DSAS [Thieler et al., 2009; Himmelstoss et al., 2021] casts transects from a single offshore/onshore smoothed baseline, coastal shorelines have low sinuosity ($P \approx 1.0\text{–}1.2$). For sinuous rivers ($P > 1.5$), **channel-fitted orthogonal curvilinear coordinates $(s, n)$** [Legleiter & Kyriakidis, 2006] or **centerline-normal transects / area-based centerline migration** in RivMAP [Schwenk et al., 2017] and NCHRP Report 533 [Lagasse et al., 2004] are the established standard.

#### Strongest Reviewer Criticisms
1. **Oblique Width & Migration Bias:** Because transect orientation is derived from a macro-smoothed right-flank baseline (`>=15 km`), rays intersect sinuous bends at oblique angles $\theta \neq 0^\circ$. Apparent `Width_<year>_m` (`line 673`) is inflated by $\sec(\theta)$ ($\sim 41\%$ error at $45^\circ$, unbounded near $90^\circ$ on hairpin limbs), and `NBM` measures valley-normal rather than bank-normal erosion [Lagasse et al., 2004; Schwenk et al., 2017].
2. **Vertex-Order Fragility:** `n_entry = (t_entry[1], -t_entry[0])` assumes strictly upstream-to-downstream vertex ordering. If external users supply banklines digitized downstream-to-upstream, the baseline generates on the **left** bank, reversing all `Bank_Side` and erosion/accretion signs.
3. **Misnamed Smoothing & Backend Drift:** `smooth_polyline_paek` is a zero-order Gaussian filter, not PAEK [Bodansky et al., 2002], and diverges from `RiverAnalysisTool.py`'s native ArcGIS `SmoothLine("PAEK")`.

#### Scientific Justification / Defense OR Better Alternative
- **Defense:** A single-sided envelope baseline guarantees a common fixed spatial reference frame across multi-temporal epochs (required by DSAS-style point-to-baseline regression when the river centerline itself migrates over time, whereas a single-year centerline fails if bends cut off or invert).
- **Better Alternative:** Retain the fixed envelope baseline for multi-epoch `NBM`/`LRR`/`WLR` stationarity, **OR** adopt dynamic time-evolving centerline tracking / RivMAP spatial area-migration polygons [Schwenk et al., 2017] for high-sinuosity reaches ($P > 1.5$). At minimum, compute true **local bank-normal channel width** in Tool 2.3 (distance from centerline point to nearest opposite bank along local centerline normal) rather than using the oblique ray intersection width, and rename `smooth_polyline_paek` to `smooth_polyline_gaussian`.

#### Verdict
**Document as Limitation (V2.0)** *(for unilateral DSAS baseline paradigm)* / **Improve Now (V1.2)** *(add vertex-orientation check & local normal width in Tool 2.3)*.

---

### 2.1.3 Full-Coverage Filtering & Greedy Max-Degree Non-Crossing Pruning

#### Code Implementation
- [`change.py:462-494`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L462-L494) (parity: [`RiverAnalysisTool.py:823-860`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/RiverAnalysisTool.py#L823-L860)):
  - Drops any transect missing any survey date on either Left or Right bank (`full_cov_tids`).
  - Builds a crossing conflict graph `gi.crosses(surv_geoms[j])` and iteratively deletes the transect with the maximum conflict degree (`worst_tid = max(active_conflicts, ...)`), then sequentially re-indexes survivors `1..N` (`old_to_new`, `line 499`).

#### Literature & Competing Alternatives
- DSAS v5.1 [Himmelstoss et al., 2021] enforces non-crossing transects via baseline smoothing and `transect smoothing distance` (casting perpendiculars from a locally smoothed baseline without deleting transects mid-bend), or allows user-curated transect trimming/clipping to an outer envelope.
- RivMAP [Schwenk et al., 2017] avoids ray-crossing bias entirely by working on rasterized channel masks and uniformly arc-length-sampled centerlines ($s_i = i \cdot \Delta s$).

#### Strongest Reviewer Criticisms
1. **Severe Sampling Bias Against Bend Apices:** Transect rays converge and cross exclusively on the concave side of tight meander bends. Greedy max-degree pruning preferentially **deletes transects in high-curvature bends**—precisely the zones of maximum bank erosion, secondary circulation, and cutoff risk! Reach-averaged erosion rates (`EPR`, `LRR`) and hazard summaries are therefore biased downward toward straighter reaches.
2. **Survivorship Bias from Full-Coverage Filter:** Requiring `len(hits) >= len(req_dates)` silently discards transects across newly cut-off bends, avulsions, or reach ends where one epoch shifted out of the ray path.
3. **Downstream Arc-Length Corruption:** Sequential re-indexing (`1..N`) after pruning creates hidden spatial gaps ($\Delta s = 200\text{–}1000\text{ m}$ instead of $100\text{ m}$), corrupting all index-based finite differences in Tool 2.3 (`_compute_menger_curvature`, `Curv_Lag_Up1..5`, `Curv_Grad`, `Neck_Dist_m`).

#### Better Alternative
- Instead of deleting crossing transects, **clip transect rays at Voronoi / medial-axis bisectors** or use **adaptive radial fanning** (interpolating transect azimuth smoothly along baseline arc length using a monotonic angle spline so adjacent rays never cross [Himmelstoss et al., 2021]), and store true cumulative baseline/centerline arc-length stationing `Station_m` on every transect so Tool 2.3 never relies on `TransectID` index arithmetic.

#### Verdict
**Improve Now (V1.2)**

---

### 2.1.4 Sign Conventions, Multi-Hit Selection, and DSAS Rate Statistics (`NBM`, `EPR`, `LRR`, `WLR`)

#### Code Implementation
- **Multi-hit overwriting:** [`change.py:648`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L648) writes `all_intersects[tid][yr][side_char] = ...`, overwriting earlier intersections in the same year/bank with whichever point appears last in `clean_hits`.
- **Sign convention ([`change.py:528-545`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L528-L545)):** Baseline lies on the geographic right flank. `distance = point.distance(baseline_geom)`.
  - `Right`: $\text{NBM}_R = d_{\text{newest}} - d_{\text{oldest}}$ (negative = moved toward right baseline = **Erosion**; positive = **Accretion**).
  - `Left`: $\text{NBM}_L = -(d_{\text{newest}} - d_{\text{oldest}})$ (negative = moved away from right baseline = **Erosion**; positive = **Accretion**).
- **DSAS rates ([`change.py:533-577`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L533-L577)):**
  - `EPR = NBM / time_delta`, `LRR = scipy.stats.linregress(dates, distances).slope * 365.25` (negated for `L`).
  - `WLR`: weights $w_i = 1/\sigma_i^2$ (`uncies = max(0.1, uncy)`, default `10.0 m` at `line 424`).
  - **Bugged `WLR_SE` ([`change.py:568-570`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L568-L570)):**
    ```python
    s2 = ss_res_w / ((n_pts - 2) * (w_sum / n_pts))
    wlr_se = math.sqrt(max(0.0, s2 / ss_xx_w)) * 365.25
    ```

#### Literature & Competing Alternatives
- `NBM` (analogous to DSAS `NSM`), `EPR`, `LRR`, and `WLR` follow USGS DSAS v5.0/v5.1 [Himmelstoss et al., 2018; 2021] and Dolan et al. [1991].
- For weighted linear regression (`WLR`), USGS DSAS defines the standard error of the weighted slope (`WSE`) using the weighted residual variance scaled properly by the weighted sum of squares [Himmelstoss et al., 2021; Genz et al., 2007]:
  $$\text{WSE} = \sqrt{\frac{\sum_{i=1}^n w_i (y_i - \hat{y}_i)^2}{(n - 2)\sum_{i=1}^n w_i (x_i - \bar{x}_w)^2}}$$
- Limitations of OLS/WLS on multi-temporal bank/shoreline series—specifically **temporal autocorrelation**, unequal temporal leverage, and non-linear dynamics (e.g., cutoffs, reversals)—are thoroughly documented by Dolan et al. [1991], Crowell et al. [1997], Genz et al. [2007], and Fletcher et al. [2012], who recommend jackknife/bootstrap or GLS/basis-function methods when $n$ is small or autocorrelation is high.
- Remote-sensing bankline uncertainty components (image pixel size, coregistration RMSE, stage variability, classification edge error) are quantified by Donovan et al. [2019].

#### Strongest Reviewer Criticisms
1. **Dimensional Bug in `WLR_SE`:** In [`change.py:569-570`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L569-L570), `ss_res_w` is dimensionless ($\sum w_i r_i^2$, since $[w_i]=\text{m}^{-2}$ and $[r_i^2]=\text{m}^2$), and dividing by `w_sum / n_pts` ($\bar{w}$, units $\text{m}^{-2}$) gives `s2` units of $\text{m}^2$. Dividing `s2` by `ss_xx_w` (units $\text{day}^2/\text{m}^2$) yields $\text{m}^4/\text{day}^2$, so `wlr_se` has **units of $\text{m}^2/\text{yr}$** and is inflated by a factor of $\bar{\sigma}$ ($10\times$ under the `10.0 m` default, $3\times$ for $\sigma = 3\text{ m}$)!
2. **Non-Deterministic Multi-Hit Overwrite:** `change.py:648` silently overwrites multi-hits in arbitrary order, contradicting Tool 2.2 (`min(dist)`) and Tool 2.3 (`max(dist)` for Left, `min(dist)` for Right).
3. **Default `sigma = 10.0 m` & Unmodeled Uncertainty Sources:** When `DSAS_uncy` is absent, uniform `10.0 m` reduces `WLR` identically to `LRR`. When Part 1 provides `3.0 m` ($\ge 2016$) vs `10.0 m` ($< 2016$), post-2016 points receive $11.11\times$ weight—which appropriately reflects Sentinel-2 vs Landsat resolution, but omits **hydrologic stage bias** and **temporal autocorrelation**, causing OLS/WLR $R^2$ and confidence intervals to be over-optimistic [Dolan et al., 1991; Genz et al., 2007; Donovan et al., 2019].
4. **Fold-Over Risk:** `point.distance(baseline_geom)` is unsigned Euclidean distance; if an eroding right bank migrates past the baseline (when `offset` is underestimated), distance bounces off zero and reverses the erosion sign.

#### Scientific Justification / Defense OR Better Alternative
- **Defense:** `NBM`, `EPR`, `LRR`, and `WLR` slopes are exact DSAS-standard formulations [Himmelstoss et al., 2021], and inverse-variance weighting by sensor era is standard practice [Genz et al., 2007].
- **Immediate Fixes:** (1) Replace `change.py:569-570` with `s2_w = ss_res_w / (n_pts - 2); wlr_se = math.sqrt(max(0.0, s2_w / ss_xx_w)) * 365.25` (plus compute `LRR_SE` / `WCI` confidence intervals); (2) unify multi-hit disambiguation across Tools 2.1–2.3 using outer-channel-envelope or nearest-to-centerline tracking; (3) report effective degrees of freedom or Newey–West / block-bootstrap SEs when $n \ge 5$, and document OLS/WLR temporal autocorrelation assumptions.

#### Verdict
**Improve Now (V1.2)** *(critical `WLR_SE` & multi-hit fix)* / **Defensible** *(core `NBM`/`EPR`/`LRR`/`WLR` slope formulations)*

---

## Tool 2.2: Custom Period Change Calculator (`change.py`, `CustomPeriodChangeCalculator.py`)

### Code Implementation
- [`calculate_custom_period_change`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/change.py#L732-L853) (parity: [`CustomPeriodChangeCalculator.py:239-368`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/CustomPeriodChangeCalculator.py#L239-L368)):
  - Isolates `all_needed_dates` from requested pairs (consecutive, to-recent, all pairwise, or custom).
  - Multi-hit handling (`change.py:811-812`): retains `dist < data_by_tid[tid_int][key]` (closest to right-bank baseline) for **both** Left and Right banks.
  - Computes `nbm_l = -(d_end - d_start)`, `nbm_r = d_end - d_start`, and `epr = nbm / time_years` where `time_years = (e_date - s_date).days / 365.25` whenever `time_years > 0`.

### Literature & Competing Alternatives
- Standard DSAS multi-epoch endpoint rate [Himmelstoss et al., 2021].
- Analytical uncertainty propagation for two-epoch rates [Himmelstoss et al., 2021; Donovan et al., 2019]:
  $$\sigma_{\text{NBM}} = \sqrt{\sigma_{t_1}^2 + \sigma_{t_2}^2}, \qquad \sigma_{\text{EPR}} = \frac{\sqrt{\sigma_{t_1}^2 + \sigma_{t_2}^2}}{\Delta t}$$
  Changes where $|\text{NBM}| < \sigma_{\text{NBM}}$ (or $< 1.96\,\sigma_{\text{NBM}}$) are statistically indistinguishable from zero at $1\sigma$ (or $95\%$ confidence).

### Strongest Reviewer Criticisms
1. **Short-Interval $\Delta t$ Noise Amplification:** Because there is **no minimum $\Delta t$ threshold** (any $\Delta t > 0$ is divided) and **no minimum uncertainty floor / `EPR_unc` reporting**, sub-annual or 1-year pairs divide $\sigma_{\text{NBM}} = \sqrt{10^2 + 10^2} = 14.14\text{ m}$ (or $\sqrt{3^2+3^2} = 4.24\text{ m}$) by $\Delta t \le 1\text{ yr}$. A 3-month survey pair ($\Delta t = 0.25\text{ yr}$) amplifies a $10\text{ m}$ digitization error into an apparent $56.6\text{ m/yr}$ erosion rate!
2. **Inconsistent Multi-Hit Selection vs. Tool 2.1 & Tool 2.3:** Keeping `min(dist)` for the **Left** bank picks the *innermost* (rightmost) lobe on an omega bend, whereas Tool 2.3 keeps the *outermost* (leftmost) lobe (`max(Dist)`), and Tool 2.1 keeps the *last* hit. Thus, `NBM` from Tool 2.2 can disagree with `Vel_C * dt` from Tool 2.3 on the very same transects.

### Scientific Justification / Defense OR Better Alternative
- **Defense:** Using exact `datetime.date` differences (`/ 365.25`) is cleaner than Tool 2.1's year-truncation, and isolating `All Consecutive` vs `All Historical to Recent` is standard for separating decadal regime shifts (e.g., dam closure, flood pulses) from long-term averages.
- **Better Alternative:** Output paired uncertainty columns `NBM_<period>_unc_m` and `EPR_<period>_unc_m_yr` propagated from `DSAS_uncy`, flag or mask rates where $|\text{NBM}| < \sqrt{\sigma_1^2 + \sigma_2^2}$ (and warn when $\Delta t < 1\text{ yr}$ or $\sigma_{\text{EPR}}$ exceeds signal), and unify multi-hit selection with Tools 2.1 & 2.3.

### Verdict
**Improve Now (V1.2)**

---

## Tool 2.3: Bankline Morphometrics & Kinematics (`morphometrics.py`, `BanklineMorphometrics.py`)

### 2.3.1 Deterministic `pivot_table(..., aggfunc="first")` & Missing-Data Interpolation

#### Code Implementation
- [`morphometrics.py:178-191`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L178-L191):
  - Projects intersection points onto transect ray `(ux, uy)`: `dist = (pt.x - ox)*ux + (pt.y - oy)*uy` (`line 159`).
  - Sorts Left hits descending by `Dist` (`ascending=[True, True, False]`) and Right hits ascending by `Dist` (`ascending=[True, True, True]`), then applies `pivot_table(..., aggfunc="first")`.
  - Applies linear spatial interpolation along `TransectID` (`axis=0`) followed by `ffill`/`bfill` along `Year` (`axis=1`), and computes `p_center = (p_left + p_right)/2.0`, `p_width = (p_left - p_right).abs()`.

#### Literature & Competing Alternatives
- In multi-thread or chute-dissected channels, RivMAP [Schwenk et al., 2017] extracts the outer bank-to-bank channel envelope (excluding mid-channel bars) via binary morphological filling before computing centerline and width.

#### Strongest Reviewer Criticisms
1. **Omega-Bend Outer-Lobe Spanning:** While `max(Dist)` on Left and `min(Dist)` on Right preserves outer bank envelopes across mid-channel bars, on an **omega-shaped meander** where a transect crosses the same bank twice (entering and exiting a loop), selecting the outermost extremes spans across dry floodplain neck/point-bar land—artificially inflating `W_curr_m` by several channel widths and placing `C_curr_m` outside the active river!
2. **Temporal `ffill`/`bfill` Zero-Velocity Artifacts:** Filling missing historical years with adjacent years creates artificial zero-migration segments (`Vel_C = 0`) and artificial step-jumps in `Accel_C`.
3. **Ray Projection vs. Baseline Distance Divergence:** Projecting onto `(ux, uy)` matches `point.distance(baseline)` only when transect origin lies on the baseline and the ray is orthogonal to it.

#### Better Alternative
- Track continuity along the channel (select the intersection closest to the interpolated neighbor transects `(i-1, i+1)` or track the active wetted polygon intersection interval rather than unconditional outer `min`/`max`), and mask (set to `NaN`) missing epoch derivatives rather than silently `ffill`/`bfill`-ing temporal gaps.

#### Verdict
**Improve Now (V1.2)**

---

### 2.3.2 Audit of All 29 Morphometric Fields Across 7 Physical Families

Below is the complete field-by-field audit of [`MORPHOMETRIC_FIELDS`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/morphometrics.py#L22-L52):

#### Family 1 & 7 (Kinematics, Temporal Derivatives & Regression — 10 Fields)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `C_curr_m` | `p_center[recent_yr]` (`L199`), mid-point of `p_left` & `p_right` along transect ray. | Subject to oblique transect bias & omega-bend spanning; Web Mercator inflation if Part 1 input unprojected. | **Improve Now (V1.2)** |
| `W_curr_m` | `abs(p_left - p_right)[recent_yr]` (`L191,200`). | Apparent oblique ray width ($\approx W/\cos\theta$) rather than perpendicular width [Schwenk et al., 2017; Legleiter & Kyriakidis, 2006]. Compute local normal width. | **Improve Now (V1.2)** |
| `Vel_C_m_yr` | `(C_recent - C_prev) / dt_recent` (`L222`), `dt_recent = max(1.0, recent_yr - prev_yr)`. | 1st-order backward difference across final 2 years only; uses integer year difference rather than exact dates; sensitive to last-epoch stage/coregistration error [Donovan et al., 2019]. | **Improve Now (V1.2)** |
| `Accel_C_m_yr2` | `(v_curr - v_prev) / ((dt_recent + dt_prev)/2)` (`L224`). | **Bug when `len(years)==2`:** `prev2_yr = prev_yr` (`L195`) $\implies$ `v_prev = 0`, fabricating non-zero acceleration! Even with $\ge 3$ epochs, 2nd finite difference amplifies positional noise $\sigma$ by $\sim \sqrt{6}\sigma / \Delta t^2$. Return `NaN`/`None` if $<3$ dates, or estimate from quadratic polynomial/spline fit. | **Improve Now (V1.2)** |
| `Vel_W_m_yr` | `(W_recent - W_prev) / dt_recent` (`L225`). | Sensitive to river stage differences between the two latest imagery dates (width fluctuates strongly with discharge [Donovan et al., 2019]). Document stage-sensitivity limitation. | **Document as Limitation (V2.0)** |
| `Disp_Volatility` | `np.std(np.diff(c_series))` (`L236`). | Computes SD of raw step displacements $\Delta C_k$ **without dividing by $\Delta t_k$**. Unequal survey intervals (e.g., 1 yr vs 10 yr steps) inflate `Disp_Volatility` even at constant velocity! Divide by $\Delta t_k$ (compute velocity volatility $\text{std}(v_k)$). | **Improve Now (V1.2)** |
| `Historical_LRR_R2` | OLS $R^2$ of `c_series` vs `yr_vals` (`L239-243`). | Standard DSAS linearity metric [Himmelstoss et al., 2021]; returns `1.0` when $n=2$ or `ss_tot==0` (misleading for 2-point trivial lines). | **Defensible** *(return `NaN` for $n<3$)* |
| `Spatial_Var_Disp` | `np.var(v_curr[i-5 : i+6])` (`L344`). | Alias says `"Spatial Variance of Velocity"` while field name says `Disp`; uses fixed index window `k_win=5` without accounting for transect gaps from greedy pruning. Scale window by arc length / $W$. | **Improve Now (V1.2)** |
| `WLR_C_m_yr` | Weighted slope of `c_series` vs `yr_vals`, $w_i = 1/\sigma_i^2$ (`L248-264`). | Uses `pivot_table(..., aggfunc="mean")` of Left/Right `Uncy` (`L184`). By error propagation, midpoint uncertainty is $\sigma_C = \frac{1}{2}\sqrt{\sigma_L^2 + \sigma_R^2}$, not $\frac{1}{2}(\sigma_L+\sigma_R)$. Also uses integer years. | **Defensible** *(minor uncertainty formula fix)* |
| `WLR_C_R2` | Weighted $R^2$ (`L261`). | Consistent with WLS goodness-of-fit [Himmelstoss et al., 2021]; subject to temporal autocorrelation caveats [Genz et al., 2007]. | **Defensible** |

#### Family 2 (Menger Curvature & Hickin–Nanson Ratio — 5 Fields)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `Curv_Center_1_m`, `Curv_LB_1_m`, `Curv_RB_1_m` | 3-point discrete Menger curvature $\kappa_i = \frac{2\,\text{signed\_area}}{d_{12}d_{23}d_{31}}$ (`L55-72, 270-272`). | **Strongest Reviewer Attack:** Discrete 3-point curvature amplifies high-frequency digitization/vertex noise ($\propto \sigma / \Delta s^2$) and depends strongly on point spacing $\Delta s$ [Güneralp & Rhoads, 2008; Legleiter & Kyriakidis, 2006; Schwenk et al., 2017]. Worse, greedy pruning makes spacing irregular ($\Delta s = 100\text{–}600\text{ m}$), creating artificial $\kappa$ spikes! **Better Alternative:** Resample centerline to uniform arc length $s$ (e.g., $\Delta s \approx 0.25\,W$) and compute analytical curvature $\kappa(s) = (x'y'' - y'x'')/(x'^2+y'^2)^{3/2}$ from smoothing/parametric cubic splines [Güneralp & Rhoads, 2008; Sylvester et al., 2019] or Savitzky–Golay differentiation [Schwenk et al., 2017]. | **Improve Now (V1.2)** |
| `Radius_Rc_m` | `min(50000.0, 1.0 / abs_k)` if `abs_k > 1e-6` else `50000.0` (`L278-279`). | Hard cap at `50000 m` is scale-dependent: on a $5\text{ km}$ wide river, $R_c/W$ is artificially capped at $10.0$ even on gentle curves! Remove arbitrary `50000 m` metric cap or scale cap as $50 \cdot \bar{W}$. | **Improve Now (V1.2)** |
| `Hickin_Rc_W` | `min(50.0, radius_rc[i] / max(10.0, w_curr_arr[i]))` (`L280-281`). | Core dimensionless parameter [Hickin & Nanson, 1975; 1984]. However: (1) `max(10.0, w)` floor distorts streams with $W < 10\text{ m}$; (2) local pointwise $R_c/W$ diverges toward $\infty$ at inflection points, whereas Hickin & Nanson [1984] measured **bend-averaged** $R_c/W$; (3) oblique `W_curr_m` biases $R_c/W$ downward. | **Improve Now (V1.2)** *(remove 10 m floor, use smoothed $\kappa$ & normal $W$)* |

#### Family 3 (Upstream Lags & Curvature Gradient — 6 Fields)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `Curv_Lag_Up1` .. `Curv_Lag_Up5` | `np.roll(curv_center, k)` for $k=1\dots5$ with boundary clamping (`L284-293`). | **Strongest Reviewer Attacks:** (1) **Assumes `TransectID` always increases downstream**—broken if user-supplied banklines are digitized upstream; (2) **Fixed index lag** ($1..5$ transects) ignores channel width $W$ and greedy-pruning gaps! Meander migration models [Ikeda et al., 1981; Howard & Knutson, 1984; Furbish, 1988; Güneralp & Rhoads, 2009; 2010; Sylvester et al., 2019; Donovan et al., 2021] show the curvature–migration phase lag scales with **dimensionless channel widths** ($\Delta s \sim 1\text{–}3\,W$) or hydrodynamic friction length ($D / C_f$), NOT raw transect count; (3) Zolezzi & Seminara [2001] (and [Seminara et al., 2001]; experiments in [Zolezzi et al., 2005]) proved that **super-resonant wide rivers ($\beta > \beta_R$)** exhibit **upstream-propagating** morphodynamic influence, requiring downstream curvature lags too. | **Improve Now (V1.2)** *(lag by arc-length multiples of $\bar{W}$, e.g. $0.5W, 1W, 2W, 3W, 5W$)* |
| `Curv_Grad` | `np.gradient(curv_center)` (`L294`). | Computes $\Delta\kappa / \Delta(\text{index})$ instead of physical streamwise gradient $\partial \kappa / \partial s$ ($\text{m}^{-2}$)! Must divide by physical centerline arc-length spacing $\Delta s_i$. | **Improve Now (V1.2)** |

#### Family 4 (Local Sinuosity, Deflection Angle & Bend Position — 3 Fields)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `Sinuosity_Local` | Arc-length / chord-length over index window `[i-5, i+5]` (`L297-306`). | Standard sinuosity ratio [Leopold & Wolman, 1960; Friend & Sinha, 1993], **but** an index window `[i-5, i+5]` spans $\sim 1\text{ km}$ at $100\text{ m}$ spacing—far shorter than a mega-river wavelength ($\lambda \approx 10\text{–}14\,W \approx 10\text{–}25\text{ km}$) and far longer than a creek wavelength, plus warped wherever transects were pruned. Scale window to $\lambda_{\text{reach}}$ or $10\,\bar{W}$ in arc length $s$. | **Improve Now (V1.2)** |
| `Deflect_Angle_deg` | Angle between chords `(i-5 -> i)` and `(i -> i+5)` (`L307-312`). | Same index-window scale dependence; inflection-to-inflection bend tangent turn angle is geomorphically cleaner. | **Improve Now (V1.2)** |
| `Bend_Rel_Pos` | Inflections at `curv_center[j]*curv_center[j-1] < 0`, index fraction `(j-i0)/(i1-i0)` (`L314-320`). | Because unsmoothed Menger curvature has sign-flip noise near straight reaches, **micro-oscillations split single bends into noisy fragments**, making `0.5` unreliable as a bend-apex indicator. Must compute inflections on spline-smoothed curvature with minimum bend arc-length / curvature amplitude filtering [Güneralp & Rhoads, 2008; Schwenk et al., 2017] and interpolate by arc length $s$, not index $j$. | **Improve Now (V1.2)** |

#### Family 5 (Normalized Width & Asymmetry Ratio — 2 Fields)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `Norm_Width` | `w_curr_arr / max(mean_w, 1.0)` (`L324`). | Physically sound dimensionless width [Luchi et al., 2011]; inherits oblique width & omega-spanning issues from `W_curr_m`. | **Defensible** *(once `W_curr_m` uses normal width)* |
| `Asymmetry_Ratio` | `clip((delta_l - delta_r) / (abs(delta_l) + abs(delta_r) + 1e-3), -1, 1)` (`L325-327`). | **CRITICAL SIGN/FORMULA BUG:** Both `p_left` and `p_right` are measured from the right baseline, so channel width is $W = p_L - p_R$ and width change is $\Delta W = \Delta p_L - \Delta p_R$, whereas lateral shift is $\Delta C = \frac{1}{2}(\Delta p_L + \Delta p_R)$. Therefore `(delta_l - delta_r) / (|delta_l| + |delta_r|)` measures **width-change dominance** ($\pm 1$ for pure symmetrical widening/narrowing, $0$ for pure lateral translation)—the **exact opposite** of `"Migration Asymmetry Ratio"`! True bank-shift dominance is $(\Delta p_L + \Delta p_R)/(|\Delta p_L| + |\Delta p_R|)$, or one-bank vs two-bank asymmetry $(|\Delta p_L| - |\Delta p_R|)/(|\Delta p_L| + |\Delta p_R|)$. | **Improve Now (V1.2)** |

#### Family 6 (Meander Neck Proximity — 2 Fields)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `Neck_Dist_m` | Min Euclidean distance to centerline points `j` with `abs(i - j) > 15` (`L330-338`). | **Index-Gap Heuristic Failure:** `|i - j| > 15` ($1500\text{ m}$ at $100\text{ m}$ spacing, or $>3\text{ km}$ after pruning) fails at both extremes: on wide rivers ($W = 2\text{ km}$), $15$ transects is $<1\,W$, so neighboring straight-reach stations trigger false neck proximity; on narrow streams ($W = 20\text{ m}$), $1500\text{ m} = 75\,W$ skips entire bends! **Better Alternative:** Follow Howard & Knutson [1984], Camporeale et al. [2005], and RivMAP [Schwenk et al., 2017] by requiring minimum **centerline arc-length separation** $|s_j - s_i| > s_{\min}$ (e.g., $\ge \pi W$ or $4\text{–}6\,\bar{W}$) rather than index gap `> 15`. | **Improve Now (V1.2)** |
| `Neck_Width_Ratio` | `min(50.0, neck_dist / max(w_curr_arr[i], 10.0))` (`L339`). | Conceptually sound cutoff proximity index [Hooke, 1995; 2004], but inherits the `|i - j| > 15` error and `10.0 m` width floor. | **Improve Now (V1.2)** |

#### Geodetic Scale Factor (1 Field)
| Field | Implementation (`morphometrics.py`) | Literature / Critiques / Alternatives | Verdict |
|---|---|---|---|
| `Scale_Correction_k` | `1.0 / np.cosh(np.clip(cy_curr / 6378137.0, -1.5, 1.5))` if `EPSG:3857` else `1.0` (`L266-267`). | Mathematically exact inverse Web Mercator scale factor $\cos\phi = \text{sech}(y/R)$ [Battersby et al., 2014], **but completely unwired**—never applied to `C_curr_m`, `W_curr_m`, `Vel_C_m_yr`, `Curv_*`, `Radius_Rc_m`, `Neck_Dist_m`, or `change.py` outputs. Note: in `EPSG:3857`, true curvature is $\kappa_{\text{true}} = \kappa_{\text{3857}} / k_{\text{scale}}$ (`Curv / Scale_Correction_k`), while distances scale by `* Scale_Correction_k`! | **Improve Now (V1.2)** |

---

## Tool 2.4: Channel Dynamics & Fluvial Regime Classifier (`dynamics.py`, `ChannelDynamicsCalculator.py`)

### 2.4.1 Sample-Dependent `stable_threshold` and Standard-Deviation `Degree` Bins

#### Code Implementation
- [`dynamics.py:398-401`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L398-L401) (parity: [`ChannelDynamicsCalculator.py:499-513`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/ChannelDynamicsCalculator.py#L499-L513)):
  - Collects non-zero NBM values (`if nl != 0.0: nbm_vals.append(nl)`), computes `nbm_sd = np.std(nbm_vals)`, and sets:
    $$\text{stable\_threshold} = 0.25 \cdot \sigma_{\text{NBM}}$$
  - `get_bank_state`: `"Stable"` if $|\text{NBM}| < 0.25\,\sigma_{\text{NBM}}$, else `"Accreting"` ($\text{NBM} > 0$) or `"Eroding"` ($\text{NBM} < 0$) ([`dynamics.py:80-83`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L80-L83)).
  - `get_degree`: `"Slight"` ($< 1\sigma$), `"Moderate"` ($< 2\sigma$), `"High"` ($\ge 2\sigma$) ([`dynamics.py:69-77`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L69-L77)).

#### Literature & Competing Alternatives
- Planform change detection literature [Donovan et al., 2019; Himmelstoss et al., 2021] establishes that a bank is statistically `"Stable"` when displacement lies within the **propagated Level of Detection (LoD) / measurement uncertainty** ($\text{LoD} = \sqrt{\sigma_{t_1}^2 + \sigma_{t_2}^2}$, or $1.96\sqrt{\sigma_{t_1}^2 + \sigma_{t_2}^2}$ at $95\%$ confidence).

#### Strongest Reviewer Criticisms
1. **Conflation of Statistical Dispersion with Physical Stability:** `0.25 * std(NBM)` has no physical basis. On a **stable bedrock/revetted reach** where true migration is $0\text{ m}$ and satellite registration noise has $\sigma = 4\text{ m}$, `stable_threshold = 1.0 m` misclassifies random pixel noise as `"Eroding"`/`"Accreting"` and flags $8\text{ m}$ noise points as `"High"` hazard! Conversely, on an **avulsion-prone braided reach** where one cutoff yields $\sigma_{\text{NBM}} = 600\text{ m}$, `stable_threshold = 150 m` misclassifies $120\text{ m}$ of severe bank erosion as `"Stable"`.
2. **Non-Transferability Across Reaches & Epochs:** Because $\sigma_{\text{NBM}}$ depends on the specific spatial extent and time period analyzed, `"High"` erosion in one river or 2-year period corresponds to a completely different physical magnitude (and width-normalized migration $M/W$) than `"High"` in another.
3. **Zero-Exclusion Bias:** Filtering `if nl != 0.0` before `np.std` artificially inflates `nbm_sd` in reaches with many truly zero-change transects, while silently converting `None` values to `0.0` (`lines 384-385`) creates fake `"Stable"` classifications.

#### Better Alternative
- Set `stable_threshold = max(LoD_m, 0.05 * W_curr)` using propagated `DSAS_uncy` ($\text{LoD} = \sqrt{\sigma_{t_1}^2 + \sigma_{t_2}^2}$ [Donovan et al., 2019; Himmelstoss et al., 2021]), and classify migration/width-change degrees relative to **dimensionless channel-width units** ($|\text{NBM}|/W$ or $|\text{EPR}|/W$) rather than sample standard deviation.

#### Verdict
**Improve Now (V1.2)**

---

### 2.4.2 Hickin–Nanson `Rc/W`, Cutoff Ratios, Dimensional Thresholds, and the 14 Fluvial Regimes

#### Code Implementation
- [`classify_fluvial_regime`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L111-L179) (parity: [`ChannelDynamicsCalculator.py:215-284`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/ChannelDynamicsCalculator.py#L215-L284)) evaluates an ordered `if/return` waterfall across 14 named fluvial regimes (+ equilibrium + generic fallback):
  1. **Cut-off / Chute threats (`L126-132`):** `neck_w_ratio < 1.2` (`Moderate`/`High` migration or `High` width change); `neck_w_ratio < 2.0` (`Moderate`/`High` migration); `neck_w_ratio < 3.5` and `width_change > 15.0` and `deg_m in (Moderate, High)`.
  2. **Acceleration (`L134-136`):** `accel_c > 2.0` and `deg_m in (Moderate, High)`.
  3. **Hickin–Nanson (`L138-148`):** `2.0 <= hickin_rc_w <= 3.2` and `deg_m in (Slight, Moderate, High)` $\rightarrow$ `"Active Bend Migration (Hickin-Nanson Peak Erosion)"`; `hickin_rc_w < 2.0 and |curv| > 0.00015` $\rightarrow$ `"Tight Bend Retardation (Flow Separation & Eddy Damping)"`; `hickin_rc_w > 3.2 and |curv| > 0.0001` (split at `|migration| > 25.0`).
  4. **Deceleration (`L150-151`):** `accel_c < -2.0` and `deg_m in (Moderate, High)`.
  5. **Symmetrical / Pinned / Asymmetrical (`L153-175`):** Braided widening (`Eroding/Eroding, width_change > 0`), incision/entrenchment (`Accreting/Accreting, width_change < 0`), pinned valley confinement (`|migration| > 20.0` with one bank `Stable`), single-bank attack, encroachment, and equilibrium.

#### Literature & Competing Alternatives
- **Hickin–Nanson $R_c/W \in [2.0, 3.2]$ Debate:** Hickin & Nanson [1975; 1984] and Nanson & Hickin [1983] empirically observed maximum bend-migration rates around $R_c/W \approx 2\text{–}3$ on the Beatton River and Western Canadian streams, with deceleration below $R_c/W < 2$ attributed to inner-bank flow separation and outer-bank eddy damping (see also Begin [1986]; Howard & Knutson [1984]). However, **modern quantitative geomorphology challenges a universal pointwise $R_c/W \in [2.0, 3.2]$ rule**:
  - **Spatial Phase Lag:** Sylvester et al. [2019] and Donovan et al. [2021] demonstrated on Amazonian and North American rivers that when the **spatial phase lag** between local curvature and bank erosion (typically $1\text{–}3\,W$ downstream) is accounted for, migration rate scales **quasi-linearly with curvature** up to very tight bends without an intrinsic downturn at $R_c/W < 2$; the classical Hickin–Nanson peak is largely an artifact of correlating unlagged, bend-averaged curvature with erosion.
  - **Higher-Order Spatial Convolution:** Güneralp & Rhoads [2009] showed that compound bends require higher-order spatial transfer functions rather than local algebraic $R_c/W$ classification.
  - **Lithology, Cohesion & Sediment Supply:** Floodplain heterogeneity (cohesive clay plugs, bedrock outcrops, riparian root cohesion) [Güneralp & Rhoads, 2011; Horton et al., 2017] and upstream sediment supply / point-bar push [Constantine et al., 2014; Donovan et al., 2021] govern whether bends migrate at all, causing orders-of-magnitude scatter at identical $R_c/W$.
- **Neck & Chute Cutoffs:** Neck cutoffs occur geometrically as $D_{\text{neck}}/W \to 1\text{–}2$ [Howard & Knutson, 1984; Hooke, 1995; Camporeale et al., 2005]. Chute cutoffs, however, are controlled by floodplain slope relative to channel slope, overbank flood duration, and vegetation/soil erodibility [Hooke, 2004; Constantine et al., 2010; Zinger et al., 2013]—not a generic `width_change > 15 m` threshold.
- **Channel Pattern & Confinement:** Channel widening vs. narrowing and bar-mode transitions depend on width-to-depth ratio and Shields stress [Crosato & Mosselman, 2009], while `"Incision / Entrenchment"` is a **vertical bed-elevation process** that cannot be unambiguously diagnosed from planform narrowing alone without DEM/bathymetry (narrowing often reflects post-flood vegetation colonization or stage drop).

#### Strongest Reviewer Criticisms
1. **Temporal Anachronism Across Periods:** When Tool 2.4 classifies historical periods (e.g., `2000–2005`) alongside Tool 2.3 morphometrics, `Hickin_Rc_W`, `Neck_Width_Ratio`, `Curv_Center_1_m`, and `Accel_C_m_yr2` come **exclusively from `recent_yr` (e.g., `2024`)**. Classifying 2000–2005 erosion processes using 2024 curvature is physically invalid (the river may have cut off or reversed curvature in the intervening 20 years!).
2. **Dimensional Unnormalized Thresholds:** `width_change > 15.0 m`, `|migration| > 20.0 m`, `|migration| > 25.0 m`, `|curv| > 0.00015 m^-1`, `|curv| > 0.0001 m^-1`, and `|accel_c| > 2.0 m/yr^2` are not normalized by channel width $W$ or survey duration $\Delta t$! For example, `|curv| > 0.00015` ($R_c < 6667\text{ m}$) and `|curv| > 0.0001` ($R_c < 10000\text{ m}$) silently fail on wide mega-rivers ($W = 3\text{ km}$ at $R_c/W = 4.0$ has $R_c = 12000\text{ m}$, falling out of the curvature regime entirely), while `|migration| > 25.0 m` treats a $25\text{ m}$ shift over 30 years ($0.8\text{ m/yr}$) identically to $25\text{ m}$ over 1 year!
3. **Waterfall Priority Masking & Mislabeling:** `if/return` priority means a transect with `Hickin_Rc_W = 2.5` and `deg_m = Slight` always returns `"Active Bend Migration"` even when symmetrical narrowing or bank collapse dominates. Labeling symmetrical narrowing `"Channel Incision / Entrenchment"` from planform width alone is physically unsupported without vertical bed elevation data.
4. **Hickin–Nanson Monocausality:** Treating $2.0 \le R_c/W \le 3.2$ as a deterministic peak-erosion zone ignores spatial phase lag [Sylvester et al., 2019; Donovan et al., 2021] and bank resistance/sediment supply [Constantine et al., 2014; Güneralp & Rhoads, 2011].

#### Scientific Justification / Defense OR Better Alternative
- **Defense:** `Neck_Width_Ratio < 1.2 / 2.0` aligns with physical neck-choking geometry [Hooke, 1995; Camporeale et al., 2005], and $R_c/W \in [2.0, 3.2]$ reflects a well-known empirical benchmark for freely meandering alluvial rivers [Hickin & Nanson, 1984].
- **Better Alternative:**
  1. Only apply Tool 2.3 morphometrics to the **contemporary period** (or compute epoch-matched curvature/neck-ratio per period).
  2. Replace all raw-meter/raw-curvature thresholds with **dimensionless width- and time-normalized criteria** (e.g., $|\text{NBM}|/W$, $|\Delta W|/W$, $\kappa \cdot W = W/R_c$, and $\text{accel}\cdot\Delta t^2 / W$).
  3. Rename `"Symmetrical Channel Incision / Entrenchment"` to `"Symmetrical Channel Narrowing / Constriction"` unless DEM/bathymetric bed-lowering data are supplied.
  4. Account for **upstream curvature lag** ($\kappa(s - L_{\text{lag}})$ with $L_{\text{lag}} \approx 1\text{–}3\,W$) alongside local $R_c/W$, and explicitly caveat lithologic/cohesive/vegetation controls.

#### Verdict
**Improve Now (V1.2)**

---

### 2.4.3 Additive 5-Tier Stability Hazard Scoring (`+4/+3/+2/+1`)

#### Code Implementation
- [`classify_stability_hazard`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/src/river_analysis/dynamics.py#L182-L214) (parity: [`ChannelDynamicsCalculator.py:286-320`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/ChannelDynamicsCalculator.py#L286-L320)):
  - Additive integer points: `deg_m` (`High +3`, `Moderate +2`, `Slight +1`) + `deg_w` (`High +3`, `Moderate +2`, `Slight +1`) + `neck_w_ratio` (`<1.2: +4`, `<2.0: +2`) + `accel_c` (`>5.0: +2`, `>1.0: +1`) + `hickin_rc_w` (`in [2.0, 3.2]: +1`).
  - Tiers: `>= 6` Critical, `>= 4` High, `>= 2` Moderate, `1` Low, `0` Stable.

#### Literature & Competing Alternatives
- Quantitative bank-stability and meander-hazard assessment frameworks in engineering geomorphology (e.g., NCHRP Report 533 [Lagasse et al., 2004]) rely on **probabilistic migration envelopes, empirical bank-erodibility calibration, or multivariate logistic/regression models** validated against observed bank failures or infrastructure setbacks—not uncalibrated additive point rubrics.

#### Strongest Reviewer Criticisms
1. **Arbitrary, Uncalibrated Weights:** No empirical calibration, ROC/AUC validation, or sensitivity analysis justifies `+4` vs `+3` vs `+2` vs `+1` or the tier cutoffs (`>=6`, `>=4`, `>=2`).
2. **Collinearity / Double-Counting:** `deg_m` (`(NBM_L - NBM_R)/2`) and `deg_w` (`-(NBM_L + NBM_R)`) are orthogonal combinations of the exact same two bank displacements, so single-bank erosion (`NBM_R = -200 m, NBM_L = 0`) simultaneously inflates **both** `deg_m` and `deg_w` (yielding up to `6` points = `"Critical Hazard"` even on a straight reach!). Meanwhile, the 2-year `Accel_C` bug (`L195`) falsely injects `+1` or `+2` hazard points.
3. **False Hazard on Channel Narrowing:** `deg_w` uses `abs(width_change)` (`L267, 72`), meaning **channel narrowing / accretion** (`width_change < 0`) receives up to `+3` erosion hazard points!
4. **Dimensional `accel_c` Thresholds:** `accel_c > 5.0` and `> 1.0 m/yr^2` are unnormalized by channel width $W$.

#### Better Alternative
- Label this explicitly as an **exploratory heuristic hazard index** (not a calibrated geotechnical probability), exclude narrowing (`width_change < 0`) from erosion-hazard scoring, normalize `accel_c` by $W$, fix the 2-epoch `Accel_C` bug, and perform multi-river calibration/sensitivity testing (e.g., logistic regression against observed cutoff/failure events) in V2.0.

#### Verdict
**Improve Now (V1.2)** *(fix narrowing double-counting, 2-year `Accel_C` bug, and dimensional `accel_c`)* / **Document as Limitation (V2.0)** *(until empirically calibrated against field hazard inventories)*

---

## Verified Bibliography

All references below were verified directly via CrossRef, OpenAlex, and authoritative bibliographic searches during this audit.

| Citation Key | Authors | Year | Title | Venue / Journal | DOI / Stable URL |
|---|---|---|---|---|---|
| [Battersby et al., 2014] | Battersby, S. E., Finn, M. P., Usery, E. L., & Yamamoto, K. H. | 2014 | Implications of Web Mercator and its use in online mapping | *Cartographica*, 49(2), 85–101 | https://doi.org/10.3138/carto.49.2.2313 |
| [Begin, 1986] | Begin, Z. B. | 1986 | Curvature ratio and rate of river bend migration—Update | *Journal of Hydraulic Engineering*, 112(10), 904–908 | https://doi.org/10.1061/(asce)0733-9429(1986)112:10(904) |
| [Bodansky et al., 2002] | Bodansky, E., Gribov, A., & Pilouk, M. | 2002 | Smoothing and compression of lines obtained by raster-to-vector conversion | *Lecture Notes in Computer Science*, pp. 256–265 | https://doi.org/10.1007/3-540-45868-9_22 |
| [Camporeale et al., 2005] | Camporeale, C., Perona, P., Porporato, A., & Ridolfi, L. | 2005 | On the long-term behavior of meandering rivers | *Water Resources Research*, 41(12) | https://doi.org/10.1029/2005wr004109 |
| [Constantine et al., 2010] | Constantine, J. A., McLean, S. R., & Dunne, T. | 2010 | A mechanism of chute cutoff along large meandering rivers with uniform floodplain topography | *Geological Society of America Bulletin*, 122(5–6), 855–869 | https://doi.org/10.1130/b26560.1 |
| [Constantine et al., 2014] | Constantine, J. A., Dunne, T., Ahmed, J., Legleiter, C., & Lazarus, E. D. | 2014 | Sediment supply as a driver of river meandering and floodplain evolution in the Amazon Basin | *Nature Geoscience*, 7(12), 899–903 | https://doi.org/10.1038/ngeo2282 |
| [Crosato & Mosselman, 2009] | Crosato, A., & Mosselman, E. | 2009 | Simple physics-based predictor for the number of river bars and the transition between meandering and braiding | *Water Resources Research*, 45(3) | https://doi.org/10.1029/2008wr007242 |
| [Crowell et al., 1997] | Crowell, M., Douglas, B. C., & Leatherman, S. P. | 1997 | On forecasting future U.S. shoreline positions: A test of algorithms | *Journal of Coastal Research*, 13(4), 1245–1255 | https://www.jstor.org/stable/4298734 |
| [Dolan et al., 1991] | Dolan, R., Fenster, M. S., & Holme, S. J. | 1991 | Temporal analysis of shoreline recession and accretion | *Journal of Coastal Research*, 7(3), 723–744 | https://www.jstor.org/stable/4297888 |
| [Donovan et al., 2019] | Donovan, M., Belmont, P., Notebaert, B., Coombs, T., Larson, P., & Souffront, M. | 2019 | Accounting for uncertainty in remotely-sensed measurements of river planform change | *Earth-Science Reviews*, 193, 220–236 | https://doi.org/10.1016/j.earscirev.2019.04.009 |
| [Donovan et al., 2021] | Donovan, M., Belmont, P., & Sylvester, Z. | 2021 | Evaluating the relationship between meander-bend curvature, sediment supply, and migration rates | *Journal of Geophysical Research: Earth Surface*, 126(3) | https://doi.org/10.1029/2020jf006058 |
| [Fletcher et al., 2012] | Fletcher, C. H., Romine, B. M., Genz, A. S., et al. | 2012 | National Assessment of Shoreline Change: Historical Shoreline Change in the Hawaiian Islands | *USGS Open-File Report* 2011-1051 | https://doi.org/10.3133/ofr20111051 |
| [Friend & Sinha, 1993] | Friend, P. F., & Sinha, R. | 1993 | Braiding and meandering parameters | *Geological Society, London, Special Publications*, 75(1), 105–111 | https://doi.org/10.1144/gsl.sp.1993.075.01.05 |
| [Furbish, 1988] | Furbish, D. J. | 1988 | River-bend curvature and migration: How are they related? | *Geology*, 16(8), 752 | https://doi.org/10.1130/0091-7613(1988)016<0752:rbcamh>2.3.co;2 |
| [Genz et al., 2007] | Genz, A. S., Fletcher, C. H., Dunn, R. A., Frazer, L. N., & Rooney, J. J. | 2007 | The predictive accuracy of shoreline change rate methods and alongshore beach variation on Maui, Hawaii | *Journal of Coastal Research*, 231, 87–105 | https://doi.org/10.2112/05-0521.1 |
| [Güneralp & Rhoads, 2008] | Güneralp, İ., & Rhoads, B. L. | 2008 | Continuous characterization of the planform geometry and curvature of meandering rivers | *Geographical Analysis*, 40(1), 1–25 | https://doi.org/10.1111/j.0016-7363.2007.00711.x |
| [Güneralp & Rhoads, 2009] | Güneralp, İ., & Rhoads, B. L. | 2009 | Empirical analysis of the planform curvature-migration relation of meandering rivers | *Water Resources Research*, 45(9) | https://doi.org/10.1029/2008wr007533 |
| [Güneralp & Rhoads, 2010] | Güneralp, İ., & Rhoads, B. L. | 2010 | Spatial autoregressive structure of meander evolution revisited | *Geomorphology*, 120(3–4), 91–106 | https://doi.org/10.1016/j.geomorph.2010.02.010 |
| [Güneralp & Rhoads, 2011] | Güneralp, İ., & Rhoads, B. L. | 2011 | Influence of floodplain erosional heterogeneity on planform complexity of meandering rivers | *Geophysical Research Letters*, 38(14) | https://doi.org/10.1029/2011gl048134 |
| [Hickin & Nanson, 1975] | Hickin, E. J., & Nanson, G. C. | 1975 | The character of channel migration on the Beatton River, Northeast British Columbia, Canada | *Geological Society of America Bulletin*, 86(4), 487 | https://doi.org/10.1130/0016-7606(1975)86<487:tcocmo>2.0.co;2 |
| [Hickin & Nanson, 1984] | Hickin, E. J., & Nanson, G. C. | 1984 | Lateral migration rates of river bends | *Journal of Hydraulic Engineering*, 110(11), 1557–1567 | https://doi.org/10.1061/(asce)0733-9429(1984)110:11(1557) |
| [Himmelstoss et al., 2018] | Himmelstoss, E. A., Henderson, R. E., Kratzmann, M. G., & Farris, A. S. | 2018 | Digital Shoreline Analysis System (DSAS) version 5.0 user guide | *USGS Open-File Report* 2018-1179 | https://doi.org/10.3133/ofr20181179 |
| [Himmelstoss et al., 2021] | Himmelstoss, E. A., Henderson, R. E., Kratzmann, M. G., & Farris, A. S. | 2021 | Digital Shoreline Analysis System (DSAS) version 5.1 user guide | *USGS Open-File Report* 2021-1091 | https://doi.org/10.3133/ofr20211091 |
| [Hooke, 1995] | Hooke, J. M. | 1995 | River channel adjustment to meander cutoffs on the River Bollin and River Dane, northwest England | *Geomorphology*, 14(3), 235–253 | https://doi.org/10.1016/0169-555x(95)00110-q |
| [Hooke, 2004] | Hooke, J. M. | 2004 | Cutoffs galore!: occurrence and causes of multiple cutoffs on a meandering river | *Geomorphology*, 61(3–4), 225–238 | https://doi.org/10.1016/j.geomorph.2003.12.006 |
| [Horton et al., 2017] | Horton, A. J., Constantine, J. A., Hales, T. C., Goossens, B., Bruford, M. W., & Lazarus, E. D. | 2017 | Modification of river meandering by tropical deforestation | *Geology*, 45(6), 511–514 | https://doi.org/10.1130/g38740.1 |
| [Howard & Knutson, 1984] | Howard, A. D., & Knutson, T. R. | 1984 | Sufficient conditions for river meandering: A simulation approach | *Water Resources Research*, 20(11), 1659–1667 | https://doi.org/10.1029/wr020i011p01659 |
| [Ikeda et al., 1981] | Ikeda, S., Parker, G., & Sawai, K. | 1981 | Bend theory of river meanders. Part 1. Linear development | *Journal of Fluid Mechanics*, 112, 363–377 | https://doi.org/10.1017/s0022112081000451 |
| [Lagasse et al., 2004] | Lagasse, P. F., Spitz, W. J., Zevenbergen, L. W., & Zachmann, D. O. | 2004 | *Handbook for Predicting Stream Meander Migration and Supporting Software* (NCHRP Report 533) | Transportation Research Board | https://doi.org/10.17226/23346 |
| [Legleiter & Kyriakidis, 2006] | Legleiter, C. J., & Kyriakidis, P. C. | 2006 | Forward and inverse transformations between Cartesian and channel-fitted coordinate systems for meandering rivers | *Mathematical Geology*, 38(8), 927–958 | https://doi.org/10.1007/s11004-006-9056-6 |
| [Leopold & Wolman, 1960] | Leopold, L. B., & Wolman, M. G. | 1960 | River meanders | *Geological Society of America Bulletin*, 71(6), 769 | https://doi.org/10.1130/0016-7606(1960)71[769:rm]2.0.co;2 |
| [Luchi et al., 2011] | Luchi, R., Zolezzi, G., & Tubino, M. | 2011 | Bend theory of river meanders with spatial width variations | *Journal of Fluid Mechanics*, 681, 311–339 | https://doi.org/10.1017/jfm.2011.200 |
| [Nanson & Hickin, 1983] | Nanson, G. C., & Hickin, E. J. | 1983 | Channel migration and incision on the Beatton River | *Journal of Hydraulic Engineering*, 109(3), 327–337 | https://doi.org/10.1061/(asce)0733-9429(1983)109:3(327) |
| [Schwenk et al., 2017] | Schwenk, J., Khandelwal, A., Fratkin, M., Kumar, V., & Foufoula-Georgiou, E. | 2017 | High spatiotemporal resolution of river planform dynamics from Landsat: The RivMAP toolbox and results from the Ucayali River | *Earth and Space Science*, 4(2), 46–75 | https://doi.org/10.1002/2016ea000196 |
| [Seminara et al., 2001] | Seminara, G., Zolezzi, G., Tubino, M., & Zardi, D. | 2001 | Downstream and upstream influence in river meandering. Part 2. Planimetric development | *Journal of Fluid Mechanics*, 438, 213–230 | https://doi.org/10.1017/s0022112001004281 |
| [Sylvester et al., 2019] | Sylvester, Z., Durkin, P., & Covault, J. A. | 2019 | High curvatures drive river meandering | *Geology*, 47(3), 263–266 | https://doi.org/10.1130/g45608.1 |
| [Thieler et al., 2009] | Thieler, E. R., Himmelstoss, E. A., Zichichi, J. L., & Ergul, A. | 2009 | The Digital Shoreline Analysis System (DSAS) Version 4.0 - An ArcGIS extension for calculating shoreline change | *USGS Open-File Report* 2008-1278 | https://doi.org/10.3133/ofr20081278 |
| [Zinger et al., 2013] | Zinger, J. A., Rhoads, B. L., Best, J. L., & Johnson, K. K. | 2013 | Flow structure and channel morphodynamics of meander bend chute cutoffs: A case study of the Wabash River, USA | *Journal of Geophysical Research: Earth Surface*, 118(4), 2468–2487 | https://doi.org/10.1002/jgrf.20155 |
| [Zolezzi & Seminara, 2001] | Zolezzi, G., & Seminara, G. | 2001 | Downstream and upstream influence in river meandering. Part 1. General theory and application to overdeepening | *Journal of Fluid Mechanics*, 438, 183–211 | https://doi.org/10.1017/s002211200100427x |
| [Zolezzi et al., 2005] | Zolezzi, G., Guala, M., Termini, D., & Seminara, G. | 2005 | Experimental observations of upstream overdeepening | *Journal of Fluid Mechanics*, 531, 191–219 | https://doi.org/10.1017/s0022112005003927 |
