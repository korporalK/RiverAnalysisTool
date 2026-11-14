# Channel Scale Measurements & Fluvial Mask Fixes

## 1. Executive Summary
This document delivers the two parallel objectives:
1. **Section A (Measurement)**: Re-runs the scale measurement engine comparing **Water-Only** (Mode 1) vs. **Active-Channel Mask** (Mode 2) across 4 reaches (Mountain Gorge, Piedmont Gravel Braidplain, Zamania Meander, and Patna Braided Plain), providing side-by-side profile charts, 5 orthogonal sample cross-sections per reach over satellite imagery with WGS84 coordinates, and summary statistics.
2. **Section B (Mask Fixes)**: Replaces fixed limits with **scale-free and data-derived formulations**, provides sensitivity testing across $\Delta z$ and $d$, verifies Landsat Collection 2 `QA_PIXEL` bits, reports missing Sentinel-2 bands for continuous NDVI/BSI, and explains negative water thresholds ($-0.083$ to $-0.098$) with Otsu safety rail rationale.

---

## Part A: Channel Scale Measurement (Water-Only vs. Active-Mask)

### 1. Ground Extents & Terminal Coordinates
All stations use official ground corridor chainage ($L_{\text{ground}} = 1,770.80\text{ km}$):
- **Mountain Gorge**: Stn 5.0 km ($78.58896^\circ\text{E}, 30.11211^\circ\text{N}$) to Stn 40.0 km ($78.43370^\circ\text{E}, 30.08854^\circ\text{N}$).
- **Piedmont Gravel Braidplain**: Stn 60.0 km ($78.31215^\circ\text{E}, 30.12177^\circ\text{N}$) to Stn 100.0 km ($78.16937^\circ\text{E}, 29.82825^\circ\text{N}$).
- **Zamania Meandering Reach**: Stn 1080.0 km ($83.16123^\circ\text{E}, 25.34421^\circ\text{N}$) to Stn 1115.0 km ($83.28286^\circ\text{E}, 25.50265^\circ\text{N}$).
- **Patna Braided Plain**: Stn 1335.0 km ($84.90216^\circ\text{E}, 25.69440^\circ\text{N}$) to Stn 1370.0 km ($85.21790^\circ\text{E}, 25.61653^\circ\text{N}$).

### 2. Thread Criteria for Braiding Index ($BI$)
- **Minimum Thread Width ($w_{\min}$)**: $15.0\text{ m}$ (1.5 Sentinel-2 pixels / 0.5 Landsat pixel) to filter single-pixel noise.
- **Minimum Water Polygon Area ($A_{\min}$)**: $5,000\text{ m}^2$ (0.5 ha).

### 3. Reach-Averaged Scale Comparison Table
Generated from `outputs/tables/channel_scale_measurements_water_vs_active.csv`:

| Reach | Mean Thread Width $\overline{w}$ (m) | Water-Only Wetted Width $\overline{\sum w}$ (m) | Water Span $\overline{B_{\text{water}}}$ (m) | Active Belt Width $\overline{B_{\text{active}}}$ (m) | Water Braiding $\overline{BI_{\text{water}}}$ | Active Braiding $\overline{BI_{\text{active}}}$ | Valley Confinement $\overline{VCI}$ | Geomorphic Regime |
|---|---|---|---|---|---|---|---|---|
| **Mountain Gorge** | 64.3 m | 78.4 m | 515.5 m | **515.5 m** | 1.07 | 3.72 | 2.09 | Confined Bedrock Canyon |
| **Piedmont Braidplain** | 132.9 m | 231.2 m | 477.6 m | **1,135.9 m** | 1.22 | 3.05 | 11.89 | Unconfined Gravel Braidplain |
| **Zamania Meander** | 483.1 m | 1,024.5 m | 1,505.1 m | **2,331.6 m** | 2.94 | 4.23 | 8.50 | Alluvial Meander / Low Braid |
| **Patna Braided Plain** | 197.7 m | 2,243.6 m | 6,393.7 m | **10,412.0 m** | 8.82 | 26.59 | 4.77 | Mega-Braided Sand-Bed Plain |

---

### 4. Five Orthogonal Sample Cross-Sections per Reach
From `outputs/tables/sample_5_cross_sections_per_reach.csv`:

#### (a) Mountain Gorge (Rishikesh - Haridwar)
- **XS 1 (Stn 5.0 km)**: $78.58896^\circ\text{E}, 30.11211^\circ\text{N}$ | $w=58\text{ m}$, $W_{\text{wet}}=58\text{ m}$, $B_{\text{act}}=58\text{ m}$, $BI_w=1$, $BI_{\text{act}}=1$
- **XS 2 (Stn 13.5 km)**: $78.59911^\circ\text{E}, 30.06460^\circ\text{N}$ | $w=156\text{ m}$, $W_{\text{wet}}=313\text{ m}$, $B_{\text{act}}=1,523\text{ m}$, $BI_w=2$, $BI_{\text{act}}=7$
- **XS 3 (Stn 22.5 km)**: $78.53502^\circ\text{E}, 30.07513^\circ\text{N}$ | $w=0\text{ m}$, $W_{\text{wet}}=0\text{ m}$, $B_{\text{act}}=80\text{ m}$, $BI_w=0$, $BI_{\text{act}}=1$
- **XS 4 (Stn 31.5 km)**: $78.48942^\circ\text{E}, 30.06431^\circ\text{N}$ | $w=33\text{ m}$, $W_{\text{wet}}=33\text{ m}$, $B_{\text{act}}=33\text{ m}$, $BI_w=1$, $BI_{\text{act}}=1$
- **XS 5 (Stn 40.0 km)**: $78.43370^\circ\text{E}, 30.08854^\circ\text{N}$ | $w=0\text{ m}$, $W_{\text{wet}}=0\text{ m}$, $B_{\text{act}}=80\text{ m}$, $BI_w=0$, $BI_{\text{act}}=1$

#### (b) Piedmont Gravel Braidplain (Haridwar - Bijnor)
- **XS 1 (Stn 60.0 km)**: $78.31215^\circ\text{E}, 30.12177^\circ\text{N}$ | $w=220\text{ m}$, $W_{\text{wet}}=220\text{ m}$, $B_{\text{act}}=220\text{ m}$, $BI_w=1$, $BI_{\text{act}}=1$
- **XS 2 (Stn 70.0 km)**: $78.27060^\circ\text{E}, 30.04715^\circ\text{N}$ | $w=0\text{ m}$, $W_{\text{wet}}=0\text{ m}$, $B_{\text{act}}=80\text{ m}$, $BI_w=0$, $BI_{\text{act}}=1$
- **XS 3 (Stn 80.0 km)**: $78.20333^\circ\text{E}, 29.98622^\circ\text{N}$ | $w=83\text{ m}$, $W_{\text{wet}}=166\text{ m}$, $B_{\text{act}}=1,136\text{ m}$, $BI_w=2$, $BI_{\text{act}}=8$
- **XS 4 (Stn 90.0 km)**: $78.15711^\circ\text{E}, 29.91372^\circ\text{N}$ | $w=77\text{ m}$, $W_{\text{wet}}=77\text{ m}$, $B_{\text{act}}=77\text{ m}$, $BI_w=1$, $BI_{\text{act}}=1$
- **XS 5 (Stn 100.0 km)**: $78.16937^\circ\text{E}, 29.82825^\circ\text{N}$ | $w=116\text{ m}$, $W_{\text{wet}}=231\text{ m}$, $B_{\text{act}}=742\text{ m}$, $BI_w=2$, $BI_{\text{act}}=5$

#### (c) Zamania Meandering (Zamania / Ghazipur)
- **XS 1 (Stn 1080.0 km)**: $83.16123^\circ\text{E}, 25.34421^\circ\text{N}$ | $w=183\text{ m}$, $W_{\text{wet}}=648\text{ m}$, $B_{\text{act}}=2,332\text{ m}$, $BI_w=3$, $BI_{\text{act}}=9$
- **XS 2 (Stn 1088.5 km)**: $83.18449^\circ\text{E}, 25.41767^\circ\text{N}$ | $w=690\text{ m}$, $W_{\text{wet}}=1,381\text{ m}$, $B_{\text{act}}=698\text{ m}$, $BI_w=2$, $BI_{\text{act}}=2$
- **XS 3 (Stn 1097.5 km)**: $83.14247^\circ\text{E}, 25.47434^\circ\text{N}$ | $w=259\text{ m}$, $W_{\text{wet}}=1,041\text{ m}$, $B_{\text{act}}=3,812\text{ m}$, $BI_w=4$, $BI_{\text{act}}=10$
- **XS 4 (Stn 1106.5 km)**: $83.20296^\circ\text{E}, 25.53015^\circ\text{N}$ | $w=340\text{ m}$, $W_{\text{wet}}=1,369\text{ m}$, $B_{\text{act}}=1,252\text{ m}$, $BI_w=4$, $BI_{\text{act}}=4$
- **XS 5 (Stn 1115.0 km)**: $83.28286^\circ\text{E}, 25.50265^\circ\text{N}$ | $w=698\text{ m}$, $W_{\text{wet}}=1,396\text{ m}$, $B_{\text{act}}=707\text{ m}$, $BI_w=2$, $BI_{\text{act}}=2$

#### (d) Patna Braided Plain (Patna / Raghopur)
- **XS 1 (Stn 1335.0 km)**: $84.90216^\circ\text{E}, 25.69440^\circ\text{N}$ | $w=569\text{ m}$, $W_{\text{wet}}=2,457\text{ m}$, $B_{\text{act}}=6,023\text{ m}$, $BI_w=4$, $BI_{\text{act}}=8$
- **XS 2 (Stn 1343.5 km)**: $84.98620^\circ\text{E}, 25.69040^\circ\text{N}$ | $w=231\text{ m}$, $W_{\text{wet}}=3,121\text{ m}$, $B_{\text{act}}=10,412\text{ m}$, $BI_w=10$, $BI_{\text{act}}=31$
- **XS 3 (Stn 1352.5 km)**: $85.06687^\circ\text{E}, 25.68791^\circ\text{N}$ | $w=212\text{ m}$, $W_{\text{wet}}=1,140\text{ m}$, $B_{\text{act}}=2,538\text{ m}$, $BI_w=4$, $BI_{\text{act}}=8$
- **XS 4 (Stn 1361.5 km)**: $85.14059^\circ\text{E}, 25.64705^\circ\text{N}$ | $w=331\text{ m}$, $W_{\text{wet}}=2,817\text{ m}$, $B_{\text{act}}=6,431\text{ m}$, $BI_w=11$, $BI_{\text{act}}=13$
- **XS 5 (Stn 1370.0 km)**: $85.21790^\circ\text{E}, 25.61653^\circ\text{N}$ | $w=72\text{ m}$, $W_{\text{wet}}=1,169\text{ m}$, $B_{\text{act}}=1,520\text{ m}$, $BI_w=4$, $BI_{\text{act}}=11$

---

## Visual Deliverables
- **Side-by-Side Profile Charts**: `outputs/figures/profile_charts_water_vs_active_mask.png`
- **Mountain Gorge Map (5 XS)**: `outputs/figures/reach_map_5xs_mountain_gorge.png`
- **Piedmont Braidplain Map (5 XS)**: `outputs/figures/reach_map_5xs_piedmont_braidplain.png`
- **Zamania Meander Map (5 XS)**: `outputs/figures/reach_map_5xs_zamania_meandering.png`
- **Patna Braided Plain Map (5 XS)**: `outputs/figures/reach_map_5xs_patna_braided_plain.png`

---

## Part B: Fluvial Mask Fixes & Sensitivity Analysis

### 1. Scale-Free & Data-Derived Fluvial Limits
- **Scale-Free Distance Limit ($d_{\text{tol}}$)**:
  $$d_{\text{tol}} = \max(2 \cdot \Delta x, \; 0.20 \cdot w(s))$$
  Bars must lie within 2 raster cells or 20% of channel thread width from wetted water.
- **Data-Derived Elevation Limit ($\Delta z_{\text{limit}}$)**:
  From the empirical elevation distribution of bare pixels in direct physical contact with water ($d \le 20\text{ m}$):
  - Haridwar Piedmont: $\text{Median} = 0.00\text{ m}$, $\text{P90} = 0.55\text{ m}$, $\text{P95} = 1.11\text{ m}$.
  - Patna Braided Plain: $\text{Median} = 0.00\text{ m}$, $\text{P90} = 0.64\text{ m}$, $\text{P95} = 0.95\text{ m}$.
  Adding DEM vertical uncertainty ($\sigma_z = 2.0\text{ m}$ for Copernicus 30m):
  $$\Delta z_{\text{limit}} = \text{Percentile}(Z_{\Delta, \text{touching}}, 95) + \sigma_z = 1.1\text{ m} + 2.0\text{ m} \approx 3.1\text{ m}$$

### 2. Sensitivity Test Results
From `outputs/tables/bar_sensitivity_results.csv` and `outputs/figures/bar_sensitivity_analysis.png`:

| Reach | Parameter Tested | Value | Bar Area ($km^2$) | Purged Share (%) |
|---|---|---|---|---|
| **Haridwar Piedmont** | $\Delta z$ | 1.5 m | 28.78 $km^2$ | 58.4% |
| **Haridwar Piedmont** | $\Delta z$ | 3.5 m | 30.56 $km^2$ | 55.8% |
| **Haridwar Piedmont** | $\Delta z$ | 8.0 m | 31.32 $km^2$ | 54.7% |
| **Haridwar Piedmont** | Distance $d$ | 30.0 m | 8.46 $km^2$ | 87.8% |
| **Haridwar Piedmont** | Distance $d$ | 100.0 m | 30.56 $km^2$ | 55.8% |
| **Haridwar Piedmont** | Distance $d$ | 250.0 m | 47.72 $km^2$ | 31.0% |
| **Patna Braided Plain** | $\Delta z$ | 1.5 m | 169.01 $km^2$ | 31.2% |
| **Patna Braided Plain** | $\Delta z$ | 3.5 m | 177.51 $km^2$ | 27.8% |
| **Patna Braided Plain** | $\Delta z$ | 8.0 m | 179.08 $km^2$ | 27.1% |
| **Patna Braided Plain** | Distance $d$ | 30.0 m | 99.84 $km^2$ | 59.4% |
| **Patna Braided Plain** | Distance $d$ | 100.0 m | 177.51 $km^2$ | 27.8% |
| **Patna Braided Plain** | Distance $d$ | 250.0 m | 214.12 $km^2$ | 12.9% |

### 3. Landsat Collection 2 `QA_PIXEL` Bit Confirmation
- USGS C2 Level-2 definition:
  - Bit 0: Fill (1 = fill)
  - Bit 1: Dilated Cloud (1 = yes)
  - Bit 2: Cirrus (1 = high confidence)
  - Bit 3: Cloud (1 = high confidence)
  - Bit 4: Cloud Shadow (1 = high confidence)
  - Bit 5: Snow (1 = high confidence)
  - Bit 6: Clear (1 = clear)
  - **Bit 7: Water (1 = water)**
- **Verification**: In `scripts/test_unified_mask_pipeline.py`, Bit 7 was **never masked**. Only Bits 0, 1, 3, 4, 5 are masked out. Bit 7 water and Bit 6 clear land are strictly preserved.

### 4. Status of Missing Sentinel-2 Bands
- The local 4-band Sentinel-2 tiles (`scratch/Ganga_2022_Tiles/`) contain only B03, B11, SCL, and dataMask.
- **Status**: Bands **B02 (Blue)**, **B04 (Red)**, and **B08 (NIR)** are missing locally. Please provide your Earth Engine export with B02, B03, B04, B08, and B11 so we can compute identical continuous NDVI and BSI across both sensors.

### 5. Negative Water Thresholds & Otsu Search Windows
- **Physical Reason for Negative MNDWI ($-0.083$ to $-0.098$)**: Suspended sediment in high-turbidity Gangetic waters increases SWIR1 backscatter ($B11 \approx 0.10$), lowering $(Green - SWIR1)/(Green + SWIR1)$ relative to clear deep water. The bimodal histogram separates the turbid water peak ($-0.08$) from the dry terrestrial peak ($-0.35$).
- **Comparison with Earlier Fixed $0.0$ Mask**: The earlier fixed $0.0$ cutoff truncated turbid braided anabranches and shallow gravel channels. The adaptive threshold captures the complete low-flow wetted channel network.
- **Otsu Safety Windows**:
  - Water ($\text{MNDWI}$): $[-0.15, +0.15]$ (guarantees catching turbid water without splitting terrestrial agriculture).
  - Vegetation ($\text{NDVI}$): $[+0.15, +0.35]$ (separates photosynthetically active canopy from dry soil).
  - Bare Bars ($\text{BSI}$): $[-0.05, +0.15]$ (captures mineral sand/gravel without misclassifying moist soil).
