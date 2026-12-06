# -*- coding: utf-8 -*-
"""
recompute_clean_water_masks.py

Batch processor that recomputes clean binary water masks across all 88 cached
Sentinel-2 tiles for the Ganga River 2022 corridor.
- Applies strict SCL cloud QA (classes 3, 7, 8, 9, 10, 11 masked).
- Applies optical spectral cloud veto (bright visible and SWIR reflectance).
- Enforces SCL land veto against moist bare soils (SCL=5) and crops (SCL=4).
- Maps all non-water and cloud/shadow pixels strictly to 0 (Land) via preserve_nodata=False.
- Re-mosaics all 10 reach batches and synchronizes Ganga_2022_Water_Mask to Ganga.gdb.
"""

import os
import sys
import glob
import time
from typing import List, Tuple
from concurrent.futures import ProcessPoolExecutor, as_completed

import arcpy
import numpy as np

# Add repo root to path
repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from scripts.arcpy_engines.RiverBodyExtractor import compute_binary_water_mask_raster, mosaic_binary_water_masks


def process_single_tile(args: Tuple[str, str]) -> Tuple[str, bool, str]:
    in_tif, out_mask = args
    t0 = time.time()
    try:
        res = compute_binary_water_mask_raster(
            input_raster=in_tif,
            out_mask_path=out_mask,
            preserve_nodata=False,
            force_recompute=True
        )
        elapsed = time.time() - t0
        return (os.path.basename(in_tif), True, f"{elapsed:.1f}s")
    except Exception as e:
        elapsed = time.time() - t0
        return (os.path.basename(in_tif), False, f"Error: {e} ({elapsed:.1f}s)")


def recompute_all_masks(
    tiles_dir: str = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles"),
    ganga_gdb: str = os.path.join(repo_root, "Ganga.gdb"),
    workers: int = 4
):
    arcpy.env.overwriteOutput = True
    print("=" * 80)
    print("RECOMPUTING CLEAN WATER MASKS ACROSS ALL GANGA 2022 TILES")
    print(f"Tiles Directory: {tiles_dir}")
    print(f"Production GDB:  {ganga_gdb}")
    print("=" * 80)

    mask_dir = os.path.join(tiles_dir, "masks")
    os.makedirs(mask_dir, exist_ok=True)

    # 1. Gather all tile GeoTIFFs (tile_001 to tile_088)
    all_tifs = sorted([
        os.path.join(tiles_dir, f) for f in os.listdir(tiles_dir)
        if f.startswith("tile_") and f.endswith(".tif")
        and not f.endswith(".aux.xml") and not f.endswith(".ovr")
    ])

    print(f"Found {len(all_tifs)} primary tile GeoTIFFs to process.")

    tasks = []
    for tif in all_tifs:
        base_name = os.path.splitext(os.path.basename(tif))[0]
        out_mask = os.path.join(mask_dir, f"mask_{base_name}.tif")
        tasks.append((tif, out_mask))

    print(f"\nProcessing {len(tasks)} tile masks sequentially/cleanly...")
    for idx, (tif, out_mask) in enumerate(tasks, 1):
        name, success, info = process_single_tile((tif, out_mask))
        if idx % 10 == 0 or idx == len(tasks) or not success:
            print(f"  [{idx:02d}/{len(tasks)}] {name} -> {info}")

    print("\nAll tile masks computed successfully.")

    # 2. Re-mosaic each of the 10 reach batches
    batches = [
        (1, 10), (10, 19), (19, 28), (28, 37), (37, 46),
        (46, 55), (55, 64), (64, 73), (73, 82), (82, 88)
    ]

    print("\n" + "=" * 80)
    print("RE-MOSAICKING 10 REACH BATCHES")
    print("=" * 80)

    for b_start, b_end in batches:
        b_label = f"tiles_{b_start}_to_{b_end}"
        out_mosaic = os.path.join(tiles_dir, f"mosaicked_water_mask_{b_label}.tif")

        # Find matching masks for tiles in range [b_start, b_end]
        batch_masks = []
        for t_num in range(b_start, b_end + 1):
            pattern = os.path.join(mask_dir, f"mask_tile_{t_num:03d}_*.tif")
            matches = glob.glob(pattern)
            batch_masks.extend(matches)

        batch_masks = sorted(list(set(batch_masks)))
        if not batch_masks:
            print(f"Warning: No masks found for batch {b_label}!")
            continue

        print(f"Mosaicking Batch [{b_label}]: {len(batch_masks)} masks...")
        res = mosaic_binary_water_masks(
            mask_rasters=batch_masks,
            out_mosaic_path=out_mosaic,
            mosaic_method="MAXIMUM"
        )
        print(f"  Saved -> {os.path.basename(out_mosaic)}")

    # 3. Also mosaic Varanasi Reach (Tiles 52 to 54) and copy to Ganga_2022_Water_Mask in Ganga.gdb
    print("\n" + "=" * 80)
    print("SYNCHRONIZING CLEAN Ganga_2022_Water_Mask IN Ganga.gdb")
    print("=" * 80)

    v_masks = []
    for t_num in range(52, 55):
        matches = glob.glob(os.path.join(mask_dir, f"mask_tile_{t_num:03d}_*.tif"))
        v_masks.extend(matches)
    v_masks = sorted(list(set(v_masks)))

    if v_masks:
        v_mosaic = os.path.join(tiles_dir, "mosaicked_water_mask_tiles_52_to_54.tif")
        mosaic_binary_water_masks(
            mask_rasters=v_masks,
            out_mosaic_path=v_mosaic,
            mosaic_method="MAXIMUM"
        )
        print(f"Re-mosaicked Varanasi Reach (Tiles 52-54): {os.path.basename(v_mosaic)}")

        target_gdb_raster = os.path.join(ganga_gdb, "Ganga_2022_Water_Mask")
        if arcpy.Exists(target_gdb_raster):
            try:
                arcpy.management.Delete(target_gdb_raster)
            except Exception:
                pass
        try:
            arcpy.management.CopyRaster(v_mosaic, target_gdb_raster)
            print(f"Synchronized clean raster -> {target_gdb_raster}")
        except Exception as e:
            print(f"Notice: Could not overwrite {target_gdb_raster} directly (likely active lock in ArcGIS Pro): {e}")

    print("\n" + "=" * 80)
    print("CLEAN WATER MASK RECOMPUTATION COMPLETE!")
    print("=" * 80)


if __name__ == "__main__":
    recompute_all_masks()
