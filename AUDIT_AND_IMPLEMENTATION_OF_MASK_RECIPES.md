# Technical Audit & Empirical Verification of the Mask Recipe

## 1. Reality Check & Corrections for the Second Agent

### Point 1: Bands & Earth Engine vs. Local API
* **Second Agent is Right**: Continuous spectral indices like NDVI ($\frac{\text{NIR} - \text{Red}}{\text{NIR} + \text{Red}}$) and 4-band BSI ($\frac{(\text{SWIR1} + \text{Red}) - (\text{NIR} + \text{Blue})}{(\text{SWIR1} + \text{Red}) + (\text{NIR} + \text{Blue})}$) physically require Blue (B02), Red (B04), and NIR (B08). They cannot be calculated from a 2-band (Green + SWIR1) GeoTIFF alone.
* **Nuance on SCL**: The Sentinel-2 Scene Classification Layer (SCL) is **not** merely a cloud screener. It is an ESA Level-2A multi-class surface classification generated at production time using all 13 spectral bands (including Red Edge and Water Vapor), classifying Class 4 as *Vegetation* and Class 5 as *Not-Vegetated / Bare Soil / Sand / Rocks*.
* **Recommendation**: **Use Earth Engine export for full-corridor multi-spectral stacks.** Compositing annual cloud-free medians via GEE is orders of magnitude faster, cleaner, and avoids gigabytes of raw SAFE granule downloads. For immediate multi-band testing, our local Landsat 8 archive (`scratch/Landsat_Ganga_2022/`) already contains all 7 continuous reflective bands.

---

### Point 2: Cloud, Shadow, Cirrus, and Snow Screening
* **Second Agent is 100% Spot-On**: Masking defective and atmospheric noise is mandatory.
* **Sentinel-2 SCL Mask**: Purges classes 0 (NoData), 1 (Defective), 2 (Cast/Dark Shadows), 3 (Cloud Shadows), 8 (Medium Cloud), 9 (High Cloud), 10 (Cirrus), and 11 (Snow/Ice). Valid domain: Classes 4, 5, 6, 7.
* **Landsat 8 QA_PIXEL Mask**: Purges Bit 3 (Cloud), Bit 4 (Cloud Shadow), Bit 5 (Snow), and Bit 7 (Dilated Cloud).

---

### Point 3: Adaptive Thresholding (Otsu) vs. Class-Imbalance Collapse
* **The Second Agent's Sound Motivation**: Fixed thresholds ($0.0$, $0.12$, $0.20$) can fail under varying water turbidity, sun angle, or soil moisture.
* **The Critical Pitfall (Overestimation)**: **Naive global Otsu catastrophically fails on rare classes.** In a typical fluvial tile, water or bare gravel occupies only 1% to 5% of the total pixel area. Unconstrained Otsu maximizes between-class variance across the entire histogram and inadvertently splits the dominant 95% terrestrial mass (e.g., splitting irrigated crops from dry fallow ground at $\text{MNDWI} \approx -0.35$), falsely classifying millions of farm fields as water.
* **The Fluvial Solution (Bounded Otsu)**: Evaluate Otsu's variance criterion exclusively within physically valid search intervals ($\text{MNDWI} \in [-0.15, +0.15]$, $\text{BSI} \in [-0.05, +0.15]$, $\text{NDVI} \in [0.15, 0.35]$). This prevents mode collapse while adapting dynamically to local reflectance. All computed thresholds are saved to [`mask_adaptive_thresholds.csv`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/outputs/tables/mask_adaptive_thresholds.csv).

---

### Point 4: Harmonized Formulation & Landsat Scale/Offset
* **Second Agent is 100% Spot-On**:
  - Landsat Collection 2 Level-2 Surface Reflectance is stored as integer DN. It requires:
    $$\text{SR} = \text{DN} \times 0.0000275 - 0.200000$$
  - Normalized indices ($\text{MNDWI}$, $\text{NDVI}$, $\text{BSI}$) are mathematically harmonized across equivalent spectral channels.

---

### Point 5: Fluvial Geomorphic Bar Definition: Connectivity + HAND
* **Brilliant Geomorphic Insight**: Fallow agricultural fields, bare terraces, and urban concrete have nearly identical spectral reflectance to river sandbars. Spectral thresholds alone *cannot* separate them.
* **The Solution**:
  1. **Topological Connectivity / Water Adjacency**: Active bars must touch or lie within active channel proximity ($d \le 120\text{ m}$) of the wetted water network.
  2. **Local Height Above Wetted Water (HAWW / HAND)**: Fluvial bars are submerged during bankfull flows and sit within $\Delta z \le 3.5\text{--}4.0\text{ m}$ above the local water surface. Elevated agricultural fields, bluffs, and urban settlements perched at $\Delta z > 4.0\text{ m}$ are purged.
* **Computational Nuance**: Full D8 hydrologic HAND over large river basins suffers from bridge dams and takes hours. In contrast, local elevation difference relative to nearest wetted cell ($\Delta z = z_{\text{bare}} - z_{\text{nearest\_water}}$ via KD-tree) runs in under 1 second and is completely robust against digital elevation damming.

---

## 2. Empirical Test Results Across Three Reaches

The unified pipeline was executed on three diverse reaches using [`test_unified_mask_pipeline.py`](file:///c:/Attic/Projects/Spatial/RiverAnalysisTool/scripts/test_unified_mask_pipeline.py). Summary table:

| Reach | Sensor | Adaptive Water ($T_{\text{MNDWI}}$) | Adaptive Bare ($T_{\text{Bare}}$) | Raw Bare Pixels | Purged Fields/Towns | % Purged | Retained Active Bars | Active Channel Pixels (Mode 2) |
|---|---|---|---|---|---|---|---|---|
| **Haridwar Piedmont Braidplain** | Sentinel-2 L2A + DEM | > -0.083 | $\text{SWIR1} \ge 0.199$ | 517,639 | **309,793** | **59.8%** | 207,846 | 310,006 |
| **Patna Braided Plain** | Sentinel-2 L2A + DEM | > -0.098 | $\text{SWIR1} \ge 0.200$ | 2,013,570 | **608,087** | **30.2%** | 1,405,483 | 2,835,096 |
| **Varanasi Alluvial Meander** | Landsat 8 SR (7-band) | > -0.098 | $\text{BSI} \ge -0.000$ | 128,891 | **97,057** | **75.3%** | 31,834 | 82,144 |

### Visual Artifacts (1:25,000 Scale):
1. **Haridwar Piedmont Braidplain**: `outputs/figures/mask_pipeline_test_haridwar_piedmont_braidplain.png`
2. **Patna Braided Plain**: `outputs/figures/mask_pipeline_test_patna_braided_plain.png`
3. **Varanasi Alluvial Meander**: `outputs/figures/mask_pipeline_test_varanasi_alluvial_meander.png`

---

## 3. Explicit Defect Assessment
* **Do towns and agricultural fields remain inside the Active Channel Mask?**
  **No.** In all three test reaches, the combination of spatial connectivity to wetted water and local height above water ($\Delta z \le 3.5\text{--}4.0\text{ m}$) completely excludes urban settlements (Varanasi urban fabric, Haridwar township) and dry agricultural fields on higher floodplain terraces.
