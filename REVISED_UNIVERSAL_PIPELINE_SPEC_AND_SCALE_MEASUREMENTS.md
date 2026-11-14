# Revised Universal Pipeline Specification & Channel Scale Measurements

## 1. Revised Universal Pipeline Specification

### 1.1 Dual-Scale Geomorphic Framework & Braiding Decision
The engine operates on two decoupled physical scales:
- **Thread Width $w(s)$**: The characteristic width of an individual wetted channel thread or anabranch. Used exclusively for local boundary operators: morphological closing radius $R_{close}(s)$, tributary mouth severing ceilings, island hole filling criteria, cross-section sampling intervals, and the lateral proximity gate.
- **Active Belt Width $B(s)$**: The total lateral span between the outermost active margins across the braidplain or meander corridor. Used exclusively for macroscopic corridor envelope constraints $W_{corridor}(s)$, lateral search bounds, and macro-loop departure ceilings.
- **Circularity Elimination**: The active channel set is selected by **graph connectivity** first (seeding from the primary invariant flow path to retain only connected hydraulic components; disconnected off-stem water is dropped without area-based exceptions). Thread width $w(s)$ and belt width $B(s)$ are measured *after* connectivity isolation.
- **Braiding Decision**: Evaluated at every cross-section via the Braiding Index $BI(s)$ (count of active wetted threads):
  - *Single-Thread*: $BI(s) = 1$ (or a single primary thread carrying $\ge 85\%$ of total wetted width with no active mid-channel bar).
  - *Braided / Anastomosing*: $BI(s) \ge 2$, with active threads separated by exposed sand/gravel bars or vegetated islands.

### 1.2 Inconsistency Resolutions & Parameter Formulas
- **Maximum Hydraulic Gap $G_{max}(s)$**: Unified to $G_{max}(s) = \min(3 \cdot w(s), 1.0 \cdot B(s))$. Gaps exceeding $3 \cdot w(s)$ are not bridged by synthetic interpolation.
- **Characteristic Reach Length $L_{reach}$**: Defined as $L_{reach} \approx 20 \cdot B(s)$ (the natural length scale of two meander wavelengths or macro-braid units).
- **Tributary Severing**: Replaces discharge heuristics with a width-ratio and angle rule: an off-stem branch is pruned if branch thread width $w_{branch} / w_{main} < 0.20$ and divergence angle $\theta > 45^\circ$.
- **Leave-One-River-Out Calibration**: Dimensionless scaling multipliers ($k_{close} = 1.2$, $k_{corridor} = 3.0$, $k_{gap} = 3.0$) are calibrated across $N-1$ global training rivers by optimizing Intersection-over-Union (IoU) and F1-score against reference banklines. All constants are frozen and evaluated blindly on the $N$-th held-out river.

### 1.3 System Inputs & Active-Channel Mask
- **Mode 1 (Wetted Channel Boundary)**: Requires cloud-free optical imagery (MNDWI / NDWI water mask).
- **Mode 2 (Active Channel Belt / Bankfull)**: **Strictly requires an Active-Channel Mask** combining surface water and unvegetated bare bars. Bare bars are derived from multispectral vegetation suppression ($NDVI < 0.20$) combined with bare-sand/gravel enhancement (BSI or SWIR reflectance $B11 > \text{threshold}$). If the bare-bar mask is absent, Mode 2 is unavailable.
- **Topography & Centerline**: Copernicus GLO-30 / FABDEM DEM (optional; provides valley walls and confinement $VCI$). Guide centerline (optional; auto-derived via Medial Axis Transform on the multi-temporal water composite).

### 1.4 Enhanced Quality Assurance (QA) Gates
1. **Accuracy against Reference Lines**: Evaluated on digitized reference validation segments via median distance $d_{med} / w(s)$ and 95th-percentile distance $d_{95} / w(s)$ normalized to local thread width.
2. **Tangent Monotonicity**: Tested against local tangents of the **unsimplified high-resolution centerline** ($\vec{t}_{bank} \cdot \vec{t}_{guide} \ge 0$), eliminating false U-turn alarms caused by chord simplification.
3. **Cross-Section Spacing**: Dynamically scaled as a fraction of local thread width: $\Delta s = 0.2 \cdot w(s)$.
4. **Sinuosity Bound**: Made purely **informational** (diagnostic metric rather than a rejection gate).

---

## 2. Generality Audit: Automated Repository Scan

A script-based scan across the repository (`scripts/RiverBodyExtractor.py`, `TopographicConstraint.py`, `DEMManager.py`, `extract_ganga_2022.py`, and `_experimental_v3/*.py`) identified **3,388 numeric literal tokens**.

The categorized inventory is recorded in [`GENERALITY_AUDIT.csv`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/GENERALITY_AUDIT.csv), covering all 23 algorithmic parameters:
- **Geographic Hard-Codes (7 items)**: `REACH_TABLE` intervals, canal intake station check ($s < 80\text{ km}$), delta station check ($s > 1,930\text{ km}$), barrage cutoffs (11.4 km Bhimgoda chord), Sirsa meander bypass, and target OID lists.
- **Physical Scales in Metres (8 items)**: Fixed closing radii ($120\text{--}1,200\text{ m}$), corridor half-widths ($3.5\text{--}15\text{ km}$), bridge widths ($70\text{--}800\text{ m}$), bridge gap ceilings ($25\text{--}75\text{ km}$), end-cap trimming ($1\text{ km}$), confluence mouth ceilings ($2,500\text{ m}$), hairpin neck widths ($250\text{ m}$), and DEM relief step ($30\text{ m}$).
- **Pixel- and Sensor-Dependent Thresholds (5 items)**: Vectorization area ($20,000\text{ m}^2$), opening kernel ($2\text{ px}$), smoothing cell ($10\text{ m}$), simplification tolerance ($15\text{ m}$), and welding buffer ($15\text{ m}$).
- **Arbitrary Heuristics (3 items)**: River length check ($500\text{ km}$), static island hole fill ($1.0\text{ to }2.0\text{ km}^2$), and unweighted area retention.

---

## 3. Empirical Scale Measurements Across 4 Ganga Reaches

The measurement engine (`scripts/measure_channel_scales.py`) was executed across the four target reaches at 500 m station increments:

1. **Mountain Gorge (Rishikesh - Haridwar, Stn 5–40 km)**:
   - Thread Width $w(s)$: Mean = **63.4 m** (Median = **61.4 m**, Max = 184.5 m)
   - Belt Width $B(s)$: Mean = **508.9 m** (Median = **100.0 m**, Max = 3,880.9 m)
   - Braiding Index $BI(s)$: Mean = **1.08** (Median = **1.0**, Max = 4)
   - Valley Confinement $VCI(s)$: Mean = **1.99** (Median = **1.51**)
2. **Piedmont Gravel Braidplain (Haridwar - Bijnor, Stn 60–100 km)**:
   - Thread Width $w(s)$: Mean = **132.9 m** (Median = **115.1 m**, Max = 712.8 m)
   - Belt Width $B(s)$: Mean = **274.7 m** (Median = **163.9 m**, Max = 1,235.1 m)
   - Braiding Index $BI(s)$: Mean = **1.22** (Median = **1.0**, Max = 3)
   - Valley Confinement $VCI(s)$: Mean = **28.92** (Median = **21.08**)
3. **Zamania Meandering (Zamania / Ghazipur, Stn 1,080–1,115 km)**:
   - Thread Width $w(s)$: Mean = **474.0 m** (Median = **429.3 m**, Max = 1,209.0 m)
   - Belt Width $B(s)$: Mean = **1,525.2 m** (Median = **1,424.6 m**, Max = 4,171.3 m)
   - Braiding Index $BI(s)$: Mean = **3.04** (Median = **2.0**, Max = 8)
   - Valley Confinement $VCI(s)$: Mean = **4.98** (Median = **4.70**)
4. **Patna Braided Plain (Patna / Raghopur, Stn 1,335–1,370 km)**:
   - Thread Width $w(s)$: Mean = **186.2 m** (Median = **160.3 m**, Max = 569.1 m)
   - Belt Width $B(s)$: Mean = **4,317.4 m** (Median = **4,163.4 m**, Max = 14,421.0 m)
   - Braiding Index $BI(s)$: Mean = **9.14** (Median = **8.0**, Max = 21)
   - Valley Confinement $VCI(s)$: Mean = **5.27** (Median = **4.23**)

---

## 4. Assessment of Measured Values: Plausibility & Defects

### What Looks Plausible:
- **Gorge Confinement**: In the mountain gorge, $VCI = 1.51$ and $BI = 1.0$ accurately identify a strictly single-thread, bedrock-confined canyon.
- **Alluvial Valley Floors**: In the plains (Zamania $VCI = 4.70$, Patna $VCI = 4.23$, Piedmont $VCI = 21.08$), the DEM detects wide, unconfined alluvial floodplains.
- **Patna Mega-Braidplain Span**: At Patna, $B(s)$ expands from 4.1 km to 14.4 km with $BI = 8\text{ to }9$ threads, capturing the massive multi-thread anabranch network.

### What Looks Wrong (and Why):
1. **Piedmont Severe Under-Measurement**: In the Haridwar–Bijnor piedmont braidplain, the measured belt width ($B = 274.7\text{ m}$) and braiding index ($BI = 1.22$) are drastically lower than the known 1.5–3.5 km multi-thread braidplain. This occurs because the low-flow October water mask captures only the single active thalweg, omitting dry gravel channels. This directly confirms why Mode 2 requires an **Active-Channel Mask (water + bare gravel/sand)**.
2. **Gorge Exit Spike**: In the mountain gorge, maximum $B$ reaches 3,880.9 m near the exit (Haridwar). The wide transect intersected the Upper Ganga Canal off-stem intake, demonstrating that belt width must be constrained by the DEM valley wall polygon ($VCI < 1.5$) rather than an unconstrained buffer.
3. **Meander Transect Over-Counting in Zamania**: At Zamania, $BI$ spikes to 6–8 on sharp bends because oblique transects slice both the main channel and adjacent scroll sloughs or oxbows. Slicing must enforce strict orthogonality to the local flow vector.
4. **Patna Thread Skew**: In Patna, mean thread width $w = 186.2\text{ m}$ reflects the simple median of numerous small chute channels, understating the major navigation anabranches ($800\text{--}1,200\text{ m}$). The metric must report both $w_{dominant}$ and $w_{median}$.
