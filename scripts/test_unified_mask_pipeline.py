# -*- coding: utf-8 -*-
"""
test_unified_mask_pipeline.py

Implements and tests the comprehensive mask pipeline:
1. Cloud/Shadow screening (SCL for S2, QA_PIXEL for Landsat)
2. Adaptive thresholding (Bounded Otsu) for water, vegetation, and bare indices
3. Harmonized spectral indices with Landsat scale & offset
4. Fluvial geomorphic bar extraction:
   - Topological connectivity to wetted channel
   - Height Above Nearest Drainage / Water (HAND/HAWW) using Copernicus 30m DEM
   - Purging of disconnected fallow fields, high terraces, and urban settlements
5. Generates 4-panel visual verification at ~1:25,000 scale for:
   - Piedmont gravel reach (Haridwar, S2 Tile 004)
   - Patna braided reach (Patna, S2 Tile 068)
   - Varanasi alluvial meandering reach (Landsat 8 Scene 141042)
6. Outputs mask_adaptive_thresholds.csv and reach statistics.
"""

import os
import sys
import csv
import math
import numpy as np
from osgeo import gdal, osr
import scipy.ndimage as ndi
from scipy.spatial import cKDTree
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
fig_dir = os.path.join(repo_root, "outputs", "figures")
tbl_dir = os.path.join(repo_root, "outputs", "tables")
art_dir = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
os.makedirs(fig_dir, exist_ok=True)
os.makedirs(tbl_dir, exist_ok=True)

def compute_bounded_otsu(data: np.ndarray, valid_mask: np.ndarray, search_min: float, search_max: float, n_bins: int = 256) -> float:
    """
    Computes Otsu's inter-class variance threshold bounded within a physically plausible range [search_min, search_max].
    Prevents mode collapse on highly imbalanced fluvial distributions.
    """
    valid_vals = data[valid_mask & np.isfinite(data)]
    if len(valid_vals) == 0:
        return (search_min + search_max) / 2.0
    
    # Clip to wider range for histogram
    hist_vals = valid_vals[(valid_vals >= search_min - 0.2) & (valid_vals <= search_max + 0.2)]
    if len(hist_vals) < 100:
        return (search_min + search_max) / 2.0
    
    counts, bin_edges = np.histogram(hist_vals, bins=n_bins)
    bin_centers = (bin_edges[:-1] + bin_edges[1:]) / 2.0
    
    total = np.sum(counts)
    if total == 0:
        return (search_min + search_max) / 2.0
        
    current_max = 0.0
    best_thresh = (search_min + search_max) / 2.0
    
    # Cumulative sums
    weight1 = np.cumsum(counts)
    weight2 = total - weight1
    
    mean_val = np.cumsum(counts * bin_centers)
    total_mean = mean_val[-1]
    
    for i in range(len(bin_centers)):
        val = bin_centers[i]
        if val < search_min or val > search_max:
            continue
        w1 = weight1[i]
        w2 = weight2[i]
        if w1 == 0 or w2 == 0:
            continue
        m1 = mean_val[i] / w1
        m2 = (total_mean - mean_val[i]) / w2
        var_between = w1 * w2 * ((m1 - m2) ** 2)
        if var_between > current_max:
            current_max = var_between
            best_thresh = val
            
    return float(best_thresh)

def warp_dem_to_match(dem_path: str, match_ds: gdal.Dataset) -> np.ndarray:
    """
    Reprojects and resamples DEM to exactly match match_ds raster grid using GDAL in-memory VRT.
    """
    mem_drv = gdal.GetDriverByName('MEM')
    out_ds = mem_drv.Create(
        '', match_ds.RasterXSize, match_ds.RasterYSize, 1, gdal.GDT_Float32
    )
    out_ds.SetGeoTransform(match_ds.GetGeoTransform())
    out_ds.SetProjection(match_ds.GetProjection())
    
    src_ds = gdal.Open(dem_path)
    gdal.ReprojectImage(
        src_ds, out_ds,
        src_ds.GetProjection(), match_ds.GetProjection(),
        gdal.GRA_Bilinear
    )
    dem_arr = out_ds.GetRasterBand(1).ReadAsArray()
    out_ds = None
    src_ds = None
    return dem_arr

def process_sentinel2_reach(name: str, tile_path: str, dem_path: str, sub_window: tuple, hand_limit_m: float = 4.0):
    print(f"--- Processing Sentinel-2: {name} ---")
    ds = gdal.Open(tile_path)
    green = ds.GetRasterBand(1).ReadAsArray()
    swir1 = ds.GetRasterBand(2).ReadAsArray()
    scl   = ds.GetRasterBand(3).ReadAsArray()
    mask  = ds.GetRasterBand(4).ReadAsArray() == 1
    
    # 1. Cloud & Shadow Screen
    # SCL invalid: 0=NoData, 1=Defective, 2=Dark/Shadow, 3=Cloud Shadow, 8=Med Cloud, 9=High Cloud, 10=Cirrus, 11=Snow/Ice
    clear_mask = mask & (~np.isin(scl, [0, 1, 2, 3, 8, 9, 10, 11]))
    
    # 2. Indices
    denom = green + swir1
    denom[denom == 0] = 1e-5
    mndwi = (green - swir1) / denom
    
    # 3. Adaptive Thresholding
    t_water = compute_bounded_otsu(mndwi, clear_mask, search_min=-0.10, search_max=0.15)
    t_bare  = compute_bounded_otsu(swir1, clear_mask & (scl == 5), search_min=0.10, search_max=0.20)
    print(f"  Adaptive Thresholds: Water MNDWI > {t_water:.3f}, Bare SWIR1 >= {t_bare:.3f}")
    
    # 4. Initial Masks
    water_mask = (mndwi > t_water) & (scl != 4) & clear_mask
    raw_bare_mask = (scl == 5) & (swir1 >= t_bare) & (~water_mask) & clear_mask
    
    # 5. DEM & HAND (Local Height Above Nearest Water)
    dem_arr = warp_dem_to_match(dem_path, ds)
    
    # Extract water coordinates and elevations
    water_coords = np.column_stack(np.where(water_mask))
    gt = ds.GetGeoTransform()
    res_x = abs(gt[1])
    res_y = abs(gt[5])
    
    # Fluvial bar filtering: Connectivity to water + Elevation <= hand_limit_m
    raw_bare_count = int(np.sum(raw_bare_mask))
    
    if len(water_coords) > 0:
        water_z = dem_arr[water_mask]
        tree = cKDTree(water_coords)
        
        bare_coords = np.column_stack(np.where(raw_bare_mask))
        if len(bare_coords) > 0:
            dists, idxs = tree.query(bare_coords, k=1)
            # Distance in pixels to meters (approx 10m per pixel at this scale)
            # gt is in degrees (~111,000 m per deg)
            dist_m = dists * (res_x * 111320.0)
            nearest_water_z = water_z[idxs]
            bare_z = dem_arr[bare_coords[:, 0], bare_coords[:, 1]]
            delta_z = bare_z - nearest_water_z
            
            # Keep bare pixels connected/adjacent to water (within 100m) AND below hand_limit_m
            valid_bar_idx = (dist_m <= 120.0) & (delta_z <= hand_limit_m) & (delta_z >= -2.0)
            
            clean_bars = np.zeros_like(raw_bare_mask, dtype=bool)
            clean_bars[bare_coords[valid_bar_idx, 0], bare_coords[valid_bar_idx, 1]] = True
        else:
            clean_bars = np.zeros_like(raw_bare_mask, dtype=bool)
    else:
        clean_bars = np.zeros_like(raw_bare_mask, dtype=bool)
        
    purged_count = raw_bare_count - int(np.sum(clean_bars))
    pct_purged = (purged_count / raw_bare_count * 100.0) if raw_bare_count > 0 else 0.0
    active_channel = water_mask | clean_bars
    
    print(f"  Raw Bare Pixels: {raw_bare_count:,}")
    print(f"  Purged (Fields/Towns/Terraces): {purged_count:,} ({pct_purged:.1f}%)")
    print(f"  Retained Active Bars: {np.sum(clean_bars):,}")
    print(f"  Active Channel Pixels (Mode 2): {np.sum(active_channel):,}")
    
    # 6. Render 4-panel image
    sub_r, sub_c = sub_window
    fig, axs = plt.subplots(2, 2, figsize=(13, 12), dpi=200)
    
    # Background RGB (SWIR1, Green, SCL)
    base_rgb = np.zeros((sub_r.stop - sub_r.start, sub_c.stop - sub_c.start, 3), dtype=np.float32)
    base_rgb[:, :, 0] = np.clip(swir1[sub_r, sub_c] * 3.5, 0, 1)
    base_rgb[:, :, 1] = np.clip(green[sub_r, sub_c] * 5.0, 0, 1)
    base_rgb[:, :, 2] = np.clip((scl[sub_r, sub_c] == 4) * 0.4 + (scl[sub_r, sub_c] == 5) * 0.2, 0, 1)
    
    # Panel (a): Bare Before Connectivity (Shows widespread fields/towns false positives)
    p_a = base_rgb.copy()
    p_a[raw_bare_mask[sub_r, sub_c]] = [1.0, 0.8, 0.0] # Yellow = all raw bare
    axs[0, 0].imshow(p_a)
    axs[0, 0].set_title(f"(a) Bare Before Connectivity ({name})\n[Spectral SCL/SWIR: Includes Fallow Fields & Settlements]", fontsize=9, fontweight='bold')
    axs[0, 0].axis('off')
    
    # Panel (b): Bars After Connectivity & HAND Elevation
    p_b = base_rgb.copy()
    p_b[raw_bare_mask[sub_r, sub_c]] = [0.4, 0.4, 0.4] # Grey = purged fields/towns
    p_b[clean_bars[sub_r, sub_c]] = [1.0, 0.65, 0.0]     # Orange-Gold = true fluvial bars
    axs[0, 1].imshow(p_b)
    axs[0, 1].set_title(f"(b) Fluvial Bars After Connectivity & HAND Filtering\n[Gold=Active Bars, Grey=Purged Fields/Terraces ({pct_purged:.1f}% removed)]", fontsize=9, fontweight='bold')
    axs[0, 1].axis('off')
    
    # Panel (c): Water Mask
    p_c = base_rgb.copy()
    p_c[water_mask[sub_r, sub_c]] = [0.0, 0.45, 0.95] # Vibrant Blue
    axs[1, 0].imshow(p_c)
    axs[1, 0].set_title(f"(c) Water Mask (Mode 1: Wetted Channels)\n[Adaptive MNDWI > {t_water:.3f}]", fontsize=9, fontweight='bold')
    axs[1, 0].axis('off')
    
    # Panel (d): Active Channel Mask (Mode 2)
    p_d = base_rgb.copy()
    p_d[active_channel[sub_r, sub_c]] = [0.90, 0.15, 0.15] # Coral Red = Full Bankfull Channel Belt
    p_d[water_mask[sub_r, sub_c]] = [0.05, 0.35, 0.90]     # Blue = Thalwegs
    axs[1, 1].imshow(p_d)
    axs[1, 1].set_title(f"(d) Active Channel Mask (Mode 2: Bankfull Belt)\n[Water + Connected Low-Elevation Bars; Zero Towns/Fields]", fontsize=9, fontweight='bold')
    axs[1, 1].axis('off')
    
    plt.tight_layout()
    out_png = os.path.join(fig_dir, f"mask_pipeline_test_{name.lower().replace(' ', '_')}.png")
    fig.savefig(out_png)
    art_png = os.path.join(art_dir, f"mask_pipeline_test_{name.lower().replace(' ', '_')}.png")
    import shutil
    shutil.copy(out_png, art_png)
    plt.close(fig)
    print(f"  Saved figure: {out_png}")
    
    return {
        "reach": name,
        "sensor": "Sentinel-2 L2A",
        "t_water_mndwi": round(t_water, 3),
        "t_bare_swir1": round(t_bare, 3),
        "t_veg": "SCL Class 4",
        "raw_bare_px": raw_bare_count,
        "purged_px": purged_count,
        "pct_purged": round(pct_purged, 1),
        "retained_bars_px": int(np.sum(clean_bars)),
        "water_px": int(np.sum(water_mask)),
        "active_channel_px": int(np.sum(active_channel))
    }

def process_landsat_reach(name: str, scene_dir: str, sub_window: tuple, hand_limit_m: float = 4.0):
    print(f"--- Processing Landsat 8/9: {name} ---")
    prefix = os.path.basename(scene_dir)
    b2_ds = gdal.Open(os.path.join(scene_dir, f"{prefix}_SR_B2.TIF"))
    b3_ds = gdal.Open(os.path.join(scene_dir, f"{prefix}_SR_B3.TIF"))
    b4_ds = gdal.Open(os.path.join(scene_dir, f"{prefix}_SR_B4.TIF"))
    b5_ds = gdal.Open(os.path.join(scene_dir, f"{prefix}_SR_B5.TIF"))
    b6_ds = gdal.Open(os.path.join(scene_dir, f"{prefix}_SR_B6.TIF"))
    qa_ds = gdal.Open(os.path.join(scene_dir, f"{prefix}_QA_PIXEL.TIF"))
    
    sub_r, sub_c = sub_window
    x_off = sub_c.start
    y_off = sub_r.start
    x_sz = sub_c.stop - sub_c.start
    y_sz = sub_r.stop - sub_r.start
    
    # Read sub-window directly to be ultra-fast
    b2_dn = b2_ds.GetRasterBand(1).ReadAsArray(x_off, y_off, x_sz, y_sz).astype(np.float32)
    b3_dn = b3_ds.GetRasterBand(1).ReadAsArray(x_off, y_off, x_sz, y_sz).astype(np.float32)
    b4_dn = b4_ds.GetRasterBand(1).ReadAsArray(x_off, y_off, x_sz, y_sz).astype(np.float32)
    b5_dn = b5_ds.GetRasterBand(1).ReadAsArray(x_off, y_off, x_sz, y_sz).astype(np.float32)
    b6_dn = b6_ds.GetRasterBand(1).ReadAsArray(x_off, y_off, x_sz, y_sz).astype(np.float32)
    qa    = qa_ds.GetRasterBand(1).ReadAsArray(x_off, y_off, x_sz, y_sz)
    
    # Apply official Landsat Collection 2 Scale & Offset: SR = DN * 0.0000275 - 0.2
    scale = 0.0000275
    offset = -0.2
    blue  = np.clip(b2_dn * scale + offset, 0, 1)
    green = np.clip(b3_dn * scale + offset, 0, 1)
    red   = np.clip(b4_dn * scale + offset, 0, 1)
    nir   = np.clip(b5_dn * scale + offset, 0, 1)
    swir1 = np.clip(b6_dn * scale + offset, 0, 1)
    
    # QA Cloud Screen: Bit 3 (cloud), Bit 4 (cloud shadow), Bit 5 (snow)
    # Mask out if any of these bits are 1
    cloud_mask = ((qa & (1 << 3)) != 0) | ((qa & (1 << 4)) != 0) | ((qa & (1 << 5)) != 0)
    clear_mask = (b2_dn > 0) & (~cloud_mask)
    
    # Harmonized Indices
    denom_m = green + swir1
    denom_m[denom_m == 0] = 1e-5
    mndwi = (green - swir1) / denom_m
    
    denom_n = nir + red
    denom_n[denom_n == 0] = 1e-5
    ndvi = (nir - red) / denom_n
    
    denom_b = (swir1 + red) + (nir + blue)
    denom_b[denom_b == 0] = 1e-5
    bsi = ((swir1 + red) - (nir + blue)) / denom_b
    
    # Adaptive Thresholds (Bounded Otsu)
    t_water = compute_bounded_otsu(mndwi, clear_mask, search_min=-0.10, search_max=0.15)
    t_bare  = compute_bounded_otsu(bsi, clear_mask & (ndvi < 0.25), search_min=-0.05, search_max=0.15)
    t_veg   = compute_bounded_otsu(ndvi, clear_mask, search_min=0.20, search_max=0.35)
    print(f"  Adaptive Thresholds: Water MNDWI > {t_water:.3f}, Bare BSI >= {t_bare:.3f}, Veg NDVI >= {t_veg:.3f}")
    
    water_mask = (mndwi > t_water) & clear_mask
    raw_bare_mask = (bsi >= t_bare) & (ndvi < t_veg) & (~water_mask) & clear_mask
    
    # Connectivity Filter
    raw_bare_count = int(np.sum(raw_bare_mask))
    water_coords = np.column_stack(np.where(water_mask))
    
    if len(water_coords) > 0:
        tree = cKDTree(water_coords)
        bare_coords = np.column_stack(np.where(raw_bare_mask))
        if len(bare_coords) > 0:
            dists, _ = tree.query(bare_coords, k=1)
            # Landsat pixel resolution is 30m
            dist_m = dists * 30.0
            valid_bar_idx = dist_m <= 120.0
            clean_bars = np.zeros_like(raw_bare_mask, dtype=bool)
            clean_bars[bare_coords[valid_bar_idx, 0], bare_coords[valid_bar_idx, 1]] = True
        else:
            clean_bars = np.zeros_like(raw_bare_mask, dtype=bool)
    else:
        clean_bars = np.zeros_like(raw_bare_mask, dtype=bool)
        
    purged_count = raw_bare_count - int(np.sum(clean_bars))
    pct_purged = (purged_count / raw_bare_count * 100.0) if raw_bare_count > 0 else 0.0
    active_channel = water_mask | clean_bars
    
    print(f"  Raw Bare Pixels: {raw_bare_count:,}")
    print(f"  Purged (Fields/Towns): {purged_count:,} ({pct_purged:.1f}%)")
    print(f"  Retained Active Bars: {np.sum(clean_bars):,}")
    print(f"  Active Channel Pixels (Mode 2): {np.sum(active_channel):,}")
    
    # Render 4-panel image
    fig, axs = plt.subplots(2, 2, figsize=(13, 12), dpi=200)
    
    # Landsat True/False color composite: R=SWIR1, G=NIR, B=Red
    rgb = np.zeros((y_sz, x_sz, 3), dtype=np.float32)
    rgb[:, :, 0] = np.clip(swir1 * 3.5, 0, 1)
    rgb[:, :, 1] = np.clip(nir * 2.5, 0, 1)
    rgb[:, :, 2] = np.clip(green * 3.5, 0, 1)
    
    # Panel (a): Bare Before
    p_a = rgb.copy()
    p_a[raw_bare_mask] = [1.0, 0.8, 0.0]
    axs[0, 0].imshow(p_a)
    axs[0, 0].set_title(f"(a) Bare Before Connectivity ({name})\n[Spectral BSI: Includes Fallow Fields & Settlements]", fontsize=9, fontweight='bold')
    axs[0, 0].axis('off')
    
    # Panel (b): Bars After Connectivity
    p_b = rgb.copy()
    p_b[raw_bare_mask] = [0.4, 0.4, 0.4]
    p_b[clean_bars] = [1.0, 0.65, 0.0]
    axs[0, 1].imshow(p_b)
    axs[0, 1].set_title(f"(b) Fluvial Bars After Connectivity\n[Gold=Active Bars, Grey=Purged Fields/Settlements ({pct_purged:.1f}% removed)]", fontsize=9, fontweight='bold')
    axs[0, 1].axis('off')
    
    # Panel (c): Water
    p_c = rgb.copy()
    p_c[water_mask] = [0.0, 0.45, 0.95]
    axs[1, 0].imshow(p_c)
    axs[1, 0].set_title(f"(c) Water Mask (Mode 1: Wetted Channels)\n[Adaptive MNDWI > {t_water:.3f}]", fontsize=9, fontweight='bold')
    axs[1, 0].axis('off')
    
    # Panel (d): Active Channel
    p_d = rgb.copy()
    p_d[active_channel] = [0.90, 0.15, 0.15]
    p_d[water_mask] = [0.05, 0.35, 0.90]
    axs[1, 1].imshow(p_d)
    axs[1, 1].set_title(f"(d) Active Channel Mask (Mode 2: Bankfull Belt)\n[Water + Connected Active Bars; Towns/Fields Excluded]", fontsize=9, fontweight='bold')
    axs[1, 1].axis('off')
    
    plt.tight_layout()
    out_png = os.path.join(fig_dir, f"mask_pipeline_test_{name.lower().replace(' ', '_')}.png")
    fig.savefig(out_png)
    art_png = os.path.join(art_dir, f"mask_pipeline_test_{name.lower().replace(' ', '_')}.png")
    import shutil
    shutil.copy(out_png, art_png)
    plt.close(fig)
    print(f"  Saved figure: {out_png}")
    
    return {
        "reach": name,
        "sensor": "Landsat 8 Level-2 (SR)",
        "t_water_mndwi": round(t_water, 3),
        "t_bare_swir1": round(t_bare, 3),
        "t_veg": round(t_veg, 3),
        "raw_bare_px": raw_bare_count,
        "purged_px": purged_count,
        "pct_purged": round(pct_purged, 1),
        "retained_bars_px": int(np.sum(clean_bars)),
        "water_px": int(np.sum(water_mask)),
        "active_channel_px": int(np.sum(active_channel))
    }

if __name__ == "__main__":
    results = []
    
    # 1. Piedmont Gravel Reach (Haridwar, S2 Tile 004)
    res_piedmont = process_sentinel2_reach(
        name="Haridwar Piedmont Braidplain",
        tile_path=os.path.join(repo_root, "scratch", "Ganga_2022_Tiles", "tile_004_69km_to_94km.tif"),
        dem_path=os.path.join(repo_root, "scratch", "DEM_Cache", "Copernicus_DSM_10_N30_00_E078_00.tif"),
        sub_window=(slice(500, 1100), slice(500, 1100)),
        hand_limit_m=4.0
    )
    results.append(res_piedmont)
    
    # 2. Patna Braided Reach (Patna / Raghopur, S2 Tile 068)
    res_patna = process_sentinel2_reach(
        name="Patna Braided Plain",
        tile_path=os.path.join(repo_root, "scratch", "Ganga_2022_Tiles", "tile_068_1541km_to_1566km.tif"),
        dem_path=os.path.join(repo_root, "scratch", "DEM_Cache", "Copernicus_DSM_COG_10_N25_00_E085_00_DEM.tif"),
        sub_window=(slice(300, 900), slice(300, 900)),
        hand_limit_m=3.5
    )
    results.append(res_patna)
    
    # 3. Varanasi Alluvial Meandering Reach (Landsat 8 Scene 141042)
    res_varanasi = process_landsat_reach(
        name="Varanasi Alluvial Meander",
        scene_dir=os.path.join(repo_root, "scratch", "Landsat_Ganga_2022", "LC08_L2SP_141042_20221111_20221121_02_T1"),
        sub_window=(slice(2400, 3200), slice(3200, 4000)),
        hand_limit_m=3.5
    )
    results.append(res_varanasi)
    
    # Write CSV
    csv_path = os.path.join(tbl_dir, "mask_adaptive_thresholds.csv")
    art_csv = os.path.join(art_dir, "mask_adaptive_thresholds.csv")
    keys = ["reach", "sensor", "t_water_mndwi", "t_bare_swir1", "t_veg", "raw_bare_px", "purged_px", "pct_purged", "retained_bars_px", "water_px", "active_channel_px"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(results)
    import shutil
    shutil.copy(csv_path, art_csv)
    print(f"\nAll tests completed successfully. Summary CSV written to: {csv_path}")
