import os
import sys
import math
import numpy as np
from osgeo import gdal
import scipy.ndimage as ndi
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import shutil

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
fig_dir = os.path.join(repo_root, "outputs", "figures")
tbl_dir = os.path.join(repo_root, "outputs", "tables")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"

print("="*80)
print("COMPARING WATER MASK RECIPES ACROSS PIEDMONT AND PATNA")
print("="*80)

# 1. PIEDMONT (Tile 004)
t4_path = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles", "tile_004_69km_to_94km.tif")
ds_t4 = gdal.Open(t4_path)
green_t4 = ds_t4.GetRasterBand(1).ReadAsArray()
swir1_t4 = ds_t4.GetRasterBand(2).ReadAsArray()
scl_t4 = ds_t4.GetRasterBand(3).ReadAsArray()
mask_t4 = ds_t4.GetRasterBand(4).ReadAsArray() == 1
clear_t4 = mask_t4 & (~np.isin(scl_t4, [0, 1, 2, 3, 8, 9, 10, 11]))
denom_t4 = green_t4 + swir1_t4
denom_t4[denom_t4 == 0] = 1e-5
mndwi_t4 = (green_t4 - swir1_t4) / denom_t4

# Recipes for Tile 004:
# A: GEE Water Recipe (MNDWI >= 0.185)
w_gee_t4 = (mndwi_t4 >= 0.185) & (scl_t4 != 4) & clear_t4
# B: Local Adaptive unconstrained (MNDWI >= -0.083 per CSV)
w_adapt_t4 = (mndwi_t4 >= -0.083) & (scl_t4 != 4) & clear_t4
# C: Earlier Fixed (MNDWI > 0.0 | SCL == 6)
w_fixed_t4 = ((mndwi_t4 > 0.0) | (scl_t4 == 6)) & (scl_t4 != 4) & clear_t4
# D: Hysteresis (Strict Seed MNDWI >= 0.0 + Relaxed MNDWI >= -0.083 connected)
seed_t4 = (mndwi_t4 >= 0.0) & (scl_t4 != 4) & clear_t4
cand_t4 = (mndwi_t4 >= -0.083) & (scl_t4 != 4) & clear_t4
lbl_t4, _ = ndi.label(cand_t4, structure=np.ones((3,3), int))
s_lbls_t4 = np.unique(lbl_t4[seed_t4])
s_lbls_t4 = s_lbls_t4[s_lbls_t4 > 0]
w_hys_t4 = np.isin(lbl_t4, s_lbls_t4)

px_to_km2 = 100.0 / 1e6
print("Piedmont Braidplain (Tile 004) Water Areas:")
print(f"  1. GEE Water (MNDWI >= 0.185):             {np.sum(w_gee_t4)*px_to_km2:6.2f} km2 ({np.sum(w_gee_t4):,} px)")
print(f"  2. Earlier Fixed 0.0 (MNDWI > 0.0 | SCL 6): {np.sum(w_fixed_t4)*px_to_km2:6.2f} km2 ({np.sum(w_fixed_t4):,} px)")
print(f"  3. Hysteresis Water (Seed 0.0 + Relax -0.083): {np.sum(w_hys_t4)*px_to_km2:6.2f} km2 ({np.sum(w_hys_t4):,} px)")
print(f"  4. Local Adaptive unconstrained (-0.083):   {np.sum(w_adapt_t4)*px_to_km2:6.2f} km2 ({np.sum(w_adapt_t4):,} px)")

# 2. PATNA (Tile 068 & patna_test_2022_masks.tif)
t68_path = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles", "tile_068_1541km_to_1566km.tif")
ds_t68 = gdal.Open(t68_path)
green_t68 = ds_t68.GetRasterBand(1).ReadAsArray()
swir1_t68 = ds_t68.GetRasterBand(2).ReadAsArray()
scl_t68 = ds_t68.GetRasterBand(3).ReadAsArray()
mask_t68 = ds_t68.GetRasterBand(4).ReadAsArray() == 1
clear_t68 = mask_t68 & (~np.isin(scl_t68, [0, 1, 2, 3, 8, 9, 10, 11]))
denom_t68 = green_t68 + swir1_t68
denom_t68[denom_t68 == 0] = 1e-5
mndwi_t68 = (green_t68 - swir1_t68) / denom_t68

# Recipes for Tile 068:
# A: GEE Water Recipe (MNDWI >= 0.185)
w_gee_t68 = (mndwi_t68 >= 0.185) & (scl_t68 != 4) & clear_t68
# B: Local Adaptive unconstrained (MNDWI >= -0.098 per CSV)
w_adapt_t68 = (mndwi_t68 >= -0.098) & (scl_t68 != 4) & clear_t68
# C: Earlier Fixed (MNDWI > 0.0 | SCL == 6)
w_fixed_t68 = ((mndwi_t68 > 0.0) | (scl_t68 == 6)) & (scl_t68 != 4) & clear_t68
# D: Hysteresis (Strict Seed MNDWI >= 0.0 + Relaxed MNDWI >= -0.098 connected)
seed_t68 = (mndwi_t68 >= 0.0) & (scl_t68 != 4) & clear_t68
cand_t68 = (mndwi_t68 >= -0.098) & (scl_t68 != 4) & clear_t68
lbl_t68, _ = ndi.label(cand_t68, structure=np.ones((3,3), int))
s_lbls_t68 = np.unique(lbl_t68[seed_t68])
s_lbls_t68 = s_lbls_t68[s_lbls_t68 > 0]
w_hys_t68 = np.isin(lbl_t68, s_lbls_t68)

print("\nPatna Braided Plain (Tile 068) Water Areas:")
print(f"  1. GEE Water (MNDWI >= 0.185):             {np.sum(w_gee_t68)*px_to_km2:6.2f} km2 ({np.sum(w_gee_t68):,} px)")
print(f"  2. Earlier Fixed 0.0 (MNDWI > 0.0 | SCL 6): {np.sum(w_fixed_t68)*px_to_km2:6.2f} km2 ({np.sum(w_fixed_t68):,} px)")
print(f"  3. Hysteresis Water (Seed 0.0 + Relax -0.098): {np.sum(w_hys_t68)*px_to_km2:6.2f} km2 ({np.sum(w_hys_t68):,} px)")
print(f"  4. Local Adaptive unconstrained (-0.098):   {np.sum(w_adapt_t68)*px_to_km2:6.2f} km2 ({np.sum(w_adapt_t68):,} px)")

# GENERATE DIFFERENCE MAP FIGURE
fig, axs = plt.subplots(2, 2, figsize=(14, 12), dpi=200)

# Panel 1: Piedmont Hysteresis vs Fixed 0.0 & Unconstrained
ax1 = axs[0, 0]
diff_t4 = np.zeros((ds_t4.RasterYSize, ds_t4.RasterXSize, 3), dtype=np.float32)
diff_t4[:, :] = [0.15, 0.15, 0.15] # Background dark grey
diff_t4[w_fixed_t4] = [0.1, 0.4, 0.9] # Blue: Fixed 0.0
diff_t4[w_hys_t4 & (~w_fixed_t4)] = [0.0, 0.9, 0.9] # Cyan: Hysteresis added (shallow braids)
diff_t4[w_adapt_t4 & (~w_hys_t4)] = [0.9, 0.2, 0.2] # Red: Unconstrained false positives (agricultural drains)

ax1.imshow(diff_t4[400:1400, 400:1400])
ax1.set_title("Piedmont (Tile 004): Water Mask Difference Map\nBlue=Fixed 0.0 | Cyan=Hysteresis Shallow Braids | Red=Unconstrained Disconnected", fontsize=9.5, fontweight='bold')
ax1.axis('off')

# Panel 2: Piedmont GEE Water vs Hysteresis
ax2 = axs[0, 1]
diff_t4_gee = np.zeros((ds_t4.RasterYSize, ds_t4.RasterXSize, 3), dtype=np.float32)
diff_t4_gee[:, :] = [0.15, 0.15, 0.15]
diff_t4_gee[w_gee_t4] = [0.1, 0.4, 0.9] # Blue: GEE Water
diff_t4_gee[w_hys_t4 & (~w_gee_t4)] = [0.0, 0.9, 0.9] # Cyan: Hysteresis shallow water
ax2.imshow(diff_t4_gee[400:1400, 400:1400])
ax2.set_title("Piedmont (Tile 004): GEE Water vs. Hysteresis\nBlue=GEE Water (MNDWI >= 0.185) | Cyan=Added Shallow Braids", fontsize=9.5, fontweight='bold')
ax2.axis('off')

# Panel 3: Patna Hysteresis vs Fixed 0.0 & Unconstrained
ax3 = axs[1, 0]
diff_t68 = np.zeros((ds_t68.RasterYSize, ds_t68.RasterXSize, 3), dtype=np.float32)
diff_t68[:, :] = [0.15, 0.15, 0.15]
diff_t68[w_fixed_t68] = [0.1, 0.4, 0.9] # Blue: Fixed 0.0
diff_t68[w_hys_t68 & (~w_fixed_t68)] = [0.0, 0.9, 0.9] # Cyan: Hysteresis added (shallow braids)
diff_t68[w_adapt_t68 & (~w_hys_t68)] = [0.9, 0.2, 0.2] # Red: Disconnected inland fields

ax3.imshow(diff_t68[200:1200, 200:1200])
ax3.set_title("Patna (Tile 068): Water Mask Difference Map\nBlue=Fixed 0.0 | Cyan=Hysteresis Braids | Red=Inland Agricultural Fields Purged", fontsize=9.5, fontweight='bold')
ax3.axis('off')

# Panel 4: Patna GEE Water vs Hysteresis
ax4 = axs[1, 1]
diff_t68_gee = np.zeros((ds_t68.RasterYSize, ds_t68.RasterXSize, 3), dtype=np.float32)
diff_t68_gee[:, :] = [0.15, 0.15, 0.15]
diff_t68_gee[w_gee_t68] = [0.1, 0.4, 0.9] # Blue: GEE Water
diff_t68_gee[w_hys_t68 & (~w_gee_t68)] = [0.0, 0.9, 0.9] # Cyan: Hysteresis shallow water
ax4.imshow(diff_t68_gee[200:1200, 200:1200])
ax4.set_title("Patna (Tile 068): GEE Water vs. Hysteresis\nBlue=GEE Water (MNDWI >= 0.185) | Cyan=Added Turbid Channels", fontsize=9.5, fontweight='bold')
ax4.axis('off')

plt.tight_layout()
out_png = os.path.join(fig_dir, "water_mask_recipes_comparison_diff.png")
fig.savefig(out_png)
shutil.copy(out_png, os.path.join(art_dir, "water_mask_recipes_comparison_diff.png"))
plt.close(fig)
print(f"Saved difference map: {out_png}")
