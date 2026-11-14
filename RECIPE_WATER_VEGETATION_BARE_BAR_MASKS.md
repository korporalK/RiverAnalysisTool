# Recipe: Water, Vegetation, and Bare-Bar Masks from Existing Imagery

## 1. Executive Confirmation
**Yes.** All three masks—**Water**, **Vegetation**, and **Bare-Bar (Sand & Gravel)**—can be produced immediately from the imagery already downloaded in the workspace, along with the combined **Active Channel Belt Mask** required for Mode 2.

The workspace contains two ready-to-use imagery archives:
1. **Sentinel-2 L2A Corridor Tiles** (`scratch/Ganga_2022_Tiles/`): 90 tiles (10 m resolution) covering the complete 2,010 km corridor.
   - Band 1: `B03` (Green reflectance, 560 nm)
   - Band 2: `B11` (SWIR-1 reflectance, 1610 nm)
   - Band 3: `SCL` (ESA Scene Classification Layer: 4=Vegetation, 5=Bare/Sand, 6=Water)
   - Band 4: `dataMask` (Valid pixel mask: 1=valid, 0=fill)
2. **Landsat 8/9 Level-2 Surface Reflectance** (`scratch/Landsat_Ganga_2022/`): 30 m multi-spectral stacks with all standard reflective bands (`SR_B1` to `SR_B7`) and `QA_PIXEL`.

---

## 2. Mathematical Recipes

### A. Water Mask (Mode 1: Wetted Channel Network)
- **Physical Basis**: Liquid water exhibits strong absorption in NIR/SWIR and moderate reflectance in Green.
- **Sentinel-2 Formula**:
  $$\text{MNDWI} = \frac{\text{B03} - \text{B11}}{\text{B03} + \text{B11}}$$
  $$\text{WaterMask} = \big((\text{MNDWI} > 0.0) \lor (\text{SCL} == 6)\big) \land (\text{SCL} \ne 4) \land (\text{dataMask} == 1)$$
- **Landsat 8 Formula**:
  $$\text{MNDWI} = \frac{\text{SR\_B3} - \text{SR\_B6}}{\text{SR\_B3} + \text{SR\_B6}}$$
  $$\text{WaterMask} = (\text{MNDWI} > 0.0) \land \text{Valid}(\text{QA\_PIXEL})$$

---

### B. Vegetation Mask (Riparian and Floodplain Boundary)
- **Physical Basis**: Healthy vegetation exhibits strong chlorophyll absorption in Red and extreme leaf-mesophyll scattering in NIR.
- **Sentinel-2 Formula**:
  The native ESA Scene Classification Layer (Band 3) is derived from the full 12-band L2A processor (incorporating red-edge and NIR bands):
  $$\text{VegMask} = (\text{SCL} == 4) \land (\text{dataMask} == 1)$$
- **Landsat 8 Formula**:
  $$\text{NDVI} = \frac{\text{SR\_B5} - \text{SR\_B4}}{\text{SR\_B5} + \text{SR\_B4}}$$
  $$\text{VegMask} = (\text{NDVI} \ge 0.25) \land \text{Valid}(\text{QA\_PIXEL})$$

---

### C. Bare-Bar Mask (Unvegetated Sand & Gravel)
- **Physical Basis**: Dry alluvial sand, gravel, and quartz bars have zero photosynthetic activity, very low surface moisture, and elevated reflectance in SWIR-1 ($B11$), differentiating them from turbid water and dense riparian vegetation.
- **Sentinel-2 Formula**:
  $$\text{BareBarMask} = (\text{SCL} == 5) \land (\text{B11} \ge 0.12) \land (\neg \text{WaterMask}) \land (\text{dataMask} == 1)$$
- **Landsat 8 Formula**:
  $$\text{BSI} = \frac{(\text{SR\_B6} + \text{SR\_B4}) - (\text{SR\_B5} + \text{SR\_B2})}{(\text{SR\_B6} + \text{SR\_B4}) + (\text{SR\_B5} + \text{SR\_B2})}$$
  $$\text{BareBarMask} = (\text{BSI} > 0.0) \land (\text{NDVI} < 0.20) \land (\text{MNDWI} < 0.0) \land \text{Valid}(\text{QA\_PIXEL})$$

---

### D. Active Channel Mask (Mode 2: Bankfull Geomorphic Belt)
- **Physical Basis**: Bankfull channel morphology encompasses the wetted low-flow threads plus the active unvegetated mid-channel and point bars:
  $$\text{ActiveChannelMask} = \text{WaterMask} \cup \text{BareBarMask}$$

---

## 3. Test Verification on Haridwar Braidplain (Tile 004)
The recipe was tested directly on `tile_004_69km_to_94km.tif` (2,058 × 2,493 pixels, 5,130,594 valid pixels):
- **Water**: 118,014 pixels (2.30% of corridor tile)
- **Bare Bars**: 939,714 pixels (18.32% of corridor tile)
- **Vegetation**: 3,925,566 pixels (76.51% of corridor tile)
- **Active Channel (Water + Bars)**: 1,057,728 pixels (20.62% of corridor tile)

### Visual Evidence:
Visual artifact located at: `outputs/figures/test_three_masks_recipe.png`.
