# -*- coding: utf-8 -*-
"""
test_produce_three_masks.py

Tests and verifies the recipe for producing:
1. Water Mask
2. Vegetation Mask
3. Bare-Bar Mask (Bare Sand / Gravel)
4. Combined Active-Channel Mask (Mode 2: Water + Bars)
from the imagery already downloaded in the workspace.
"""

import os
from osgeo import gdal
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
tile_path = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles", "tile_004_69km_to_94km.tif")
out_fig = os.path.join(repo_root, "outputs", "figures", "test_three_masks_recipe.png")
art_fig = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\test_three_masks_recipe.png"

ds = gdal.Open(tile_path)
print(f"Loaded tile: {tile_path}")
print(f"Size: {ds.RasterXSize} x {ds.RasterYSize}, Bands: {ds.RasterCount}")

# Read bands
green = ds.GetRasterBand(1).ReadAsArray()   # B03
swir1 = ds.GetRasterBand(2).ReadAsArray()   # B11
scl   = ds.GetRasterBand(3).ReadAsArray()   # SCL
mask  = ds.GetRasterBand(4).ReadAsArray()   # dataMask

# 1. WATER MASK RECIPE
# Normalized Difference Water Index (MNDWI)
denom_mndwi = green + swir1
denom_mndwi[denom_mndwi == 0] = 1e-5
mndwi = (green - swir1) / denom_mndwi

# Water: MNDWI > 0.0 or SCL == 6 (water), filtered by valid data
water_mask = ((mndwi > 0.0) | (scl == 6)) & (scl != 4) & (mask == 1)

# 2. VEGETATION MASK RECIPE
# SCL == 4 is native Sentinel-2 Scene Classification for Vegetation
veg_mask = (scl == 4) & (mask == 1)

# 3. BARE-BAR MASK RECIPE (Unvegetated Sand and Gravel)
# In Sentinel-2: SCL == 5 represents 'Not-Vegetated / Bare Soil / Sand / Rocks'
# Bare river sand and gravel have high SWIR1 reflectance (> 0.12) and low green-to-SWIR water signal
bare_bar_mask = (scl == 5) & (swir1 >= 0.12) & (~water_mask) & (mask == 1)

# 4. ACTIVE CHANNEL MASK (MODE 2)
# The geomorphic active channel belt comprises active wetted channels plus active bare bars
active_channel_mask = water_mask | bare_bar_mask

print(f"Total valid pixels: {np.sum(mask == 1):,}")
print(f"Water pixels:       {np.sum(water_mask):,} ({np.sum(water_mask)/np.sum(mask==1)*100:.2f}%)")
print(f"Vegetation pixels:  {np.sum(veg_mask):,} ({np.sum(veg_mask)/np.sum(mask==1)*100:.2f}%)")
print(f"Bare-bar pixels:    {np.sum(bare_bar_mask):,} ({np.sum(bare_bar_mask)/np.sum(mask==1)*100:.2f}%)")
print(f"Active Channel (M2):{np.sum(active_channel_mask):,} ({np.sum(active_channel_mask)/np.sum(mask==1)*100:.2f}%)")

# Crop a representative 600x600 sub-window over the river corridor for clear visual proof
sub_r = slice(400, 1000)
sub_c = slice(400, 1000)

fig, axs = plt.subplots(2, 2, figsize=(12, 12), dpi=200)

# Panel 1: False-Color Composite (SWIR1, Green, SCL)
rgb = np.zeros((600, 600, 3), dtype=np.float32)
rgb[:, :, 0] = np.clip(swir1[sub_r, sub_c] * 3.5, 0, 1) # Red = SWIR1 (highlights sand/bare land)
rgb[:, :, 1] = np.clip(green[sub_r, sub_c] * 5.0, 0, 1) # Green = B03
rgb[:, :, 2] = np.where(water_mask[sub_r, sub_c], 1.0, 0.0) # Blue = Water
axs[0, 0].imshow(rgb)
axs[0, 0].set_title("(a) False-Color Spectral Composite\n(Red=SWIR1 Bare Sand, Green=Vegetation, Blue=Water)", fontsize=10, fontweight='bold')
axs[0, 0].axis('off')

# Panel 2: Water Mask (Mode 1)
axs[0, 1].imshow(water_mask[sub_r, sub_c], cmap='Blues', interpolation='nearest')
axs[0, 1].set_title("(b) Water Mask (Mode 1: Wetted Channel)\n[MNDWI > 0.0 | SCL == 6]", fontsize=10, fontweight='bold')
axs[0, 1].axis('off')

# Panel 3: Vegetation Mask vs Bare Bars
veg_bar_rgb = np.zeros((600, 600, 3), dtype=np.float32)
veg_bar_rgb[veg_mask[sub_r, sub_c]] = [0.15, 0.70, 0.15]     # Green = Dense/Riparian Veg
veg_bar_rgb[bare_bar_mask[sub_r, sub_c]] = [0.95, 0.75, 0.10] # Gold = Bare Sand / Gravel
veg_bar_rgb[water_mask[sub_r, sub_c]] = [0.10, 0.40, 0.90]    # Blue = Water
axs[1, 0].imshow(veg_bar_rgb)
axs[1, 0].set_title("(c) Multi-Class Geomorphic Mask\n(Blue=Water, Gold=Bare Bars, Green=Vegetation)", fontsize=10, fontweight='bold')
legend_elements = [
    Patch(facecolor=[0.10, 0.40, 0.90], label='Water (MNDWI/SCL 6)'),
    Patch(facecolor=[0.95, 0.75, 0.10], label='Bare Sand/Gravel Bar (SCL 5 & SWIR)'),
    Patch(facecolor=[0.15, 0.70, 0.15], label='Riparian Vegetation (SCL 4)')
]
axs[1, 0].legend(handles=legend_elements, loc='lower right', fontsize=8, framealpha=0.9)
axs[1, 0].axis('off')

# Panel 4: Active Channel Mask (Mode 2: Water + Bare Bars)
act_rgb = np.zeros((600, 600, 3), dtype=np.float32)
act_rgb[:, :, :] = 0.85 # Gray background
act_rgb[active_channel_mask[sub_r, sub_c]] = [0.85, 0.20, 0.20] # Coral Red = Full Active Channel
act_rgb[water_mask[sub_r, sub_c]] = [0.10, 0.35, 0.85]          # Dark Blue = Wetted Thalwegs
axs[1, 1].imshow(act_rgb)
axs[1, 1].set_title("(d) Active Channel Mask (Mode 2: Bankfull Belt)\n[Active Belt = Water + Unvegetated Sand/Gravel]", fontsize=10, fontweight='bold')
legend_act = [
    Patch(facecolor=[0.10, 0.35, 0.85], label='Wetted Channel Threads'),
    Patch(facecolor=[0.85, 0.20, 0.20], label='Active Mid-Channel Bars'),
    Patch(facecolor=[0.85, 0.85, 0.85], label='Floodplain / Terraces')
]
axs[1, 1].legend(handles=legend_act, loc='lower right', fontsize=8, framealpha=0.9)
axs[1, 1].axis('off')

plt.tight_layout()
fig.savefig(out_fig)
import shutil
shutil.copy(out_fig, art_fig)
plt.close(fig)
print(f"Generated visual deliverable: {out_fig}")
