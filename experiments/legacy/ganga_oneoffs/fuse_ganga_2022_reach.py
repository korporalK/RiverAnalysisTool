# -*- coding: utf-8 -*-
"""
fuse_ganga_2022_reach.py

High-Performance Cross-Resolution Fusion for Ganga Sentinel-2 tiles:
1. Precomputes native 30m Multi-Index Ensemble Consensus water masks for Landsat scenes.
2. Recomputes Sentinel-2 10m masks with strict SCL cloud, shadow, and cirrus QA (marking voids as 255).
3. Infills cloudy voids with resampled 10m Landsat water surfaces using raster snapping.
4. Mosaicks clean, fused water masks for the reach batch.
"""

import os
import sys
import glob
import time
import argparse
import numpy as np
from osgeo import gdal, osr

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo_root, "scripts"))

import arcpy
from RiverBodyExtractor import (
    compute_binary_water_mask_raster,
    fuse_cross_resolution_water_masks,
    mosaic_binary_water_masks,
    log_msg
)

def get_raster_bbox_wgs84(raster_path: str):
    ds = gdal.Open(raster_path)
    gt = ds.GetGeoTransform()
    srs = osr.SpatialReference(wkt=ds.GetProjection())
    
    minx = gt[0]
    maxy = gt[3]
    maxx = minx + gt[1] * ds.RasterXSize
    miny = maxy + gt[5] * ds.RasterYSize
    
    if srs.IsGeographic():
        return (min(minx, maxx), min(miny, maxy), max(minx, maxx), max(miny, maxy))
    else:
        tgt_srs = osr.SpatialReference()
        tgt_srs.ImportFromEPSG(4326)
        tx = osr.CoordinateTransformation(srs, tgt_srs)
        pts = [tx.TransformPoint(minx, miny), tx.TransformPoint(maxx, miny),
               tx.TransformPoint(maxx, maxy), tx.TransformPoint(minx, maxy)]
        lons = [p[0] for p in pts]
        lats = [p[1] for p in pts]
        return (min(lons), min(lats), max(lons), max(lats))


def is_valid_raster(path: str) -> bool:
    if not path or not os.path.exists(path) or os.path.getsize(path) < 100:
        return False
    try:
        ds = gdal.Open(path)
        if ds and ds.RasterXSize > 0 and ds.RasterYSize > 0 and ds.RasterCount >= 1:
            return True
    except Exception:
        pass
    return False


def ensure_landsat_water_mask(scene_dir: str) -> str:
    """Precomputes and caches native 30m water mask for a Landsat scene."""
    cached_mask = os.path.join(scene_dir, "water_mask_30m.tif")
    if is_valid_raster(cached_mask):
        return cached_mask

    b3_files = glob.glob(os.path.join(scene_dir, "*SR_B3*.TIF")) + glob.glob(os.path.join(scene_dir, "*B3*.TIF"))
    if not b3_files or not is_valid_raster(b3_files[0]):
        return None

    log_msg(f"Computing native 30m water mask for Landsat scene {os.path.basename(scene_dir)}...")
    compute_binary_water_mask_raster(
        input_raster=b3_files[0],
        out_mask_path=cached_mask,
        water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)",
        preserve_nodata=True
    )
    return cached_mask


def run_reach_fusion(
    start_tile: int = 64,
    end_tile: int = 73,
    tiles_dir: str = None,
    landsat_dir: str = None
):
    if tiles_dir is None:
        tiles_dir = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles")
    if landsat_dir is None:
        landsat_dir = os.path.join(repo_root, "scratch", "Landsat_Ganga_2022")

    mask_dir = os.path.join(tiles_dir, "masks_fused")
    os.makedirs(mask_dir, exist_ok=True)

    log_msg("=" * 80)
    log_msg(f"CROSS-RESOLUTION FUSION: GANGA 2022 TILES {start_tile} TO {end_tile}")
    log_msg(f"Sentinel-2 Tiles Dir: {tiles_dir}")
    log_msg(f"Landsat Fallback Dir: {landsat_dir}")
    log_msg("=" * 80)

    # 1. Discover and precompute Landsat masks
    ls_scenes = []
    if os.path.exists(landsat_dir):
        for item in sorted(os.listdir(landsat_dir)):
            scene_path = os.path.join(landsat_dir, item)
            if os.path.isdir(scene_path):
                b3_files = glob.glob(os.path.join(scene_path, "*SR_B3*.TIF")) + glob.glob(os.path.join(scene_path, "*B3*.TIF"))
                if b3_files and is_valid_raster(b3_files[0]):
                    mask_30m = ensure_landsat_water_mask(scene_path)
                    if mask_30m and is_valid_raster(mask_30m):
                        bbox = get_raster_bbox_wgs84(mask_30m)
                        ls_scenes.append({
                            "name": item,
                            "mask_path": mask_30m,
                            "bbox": bbox
                        })
                        log_msg(f"Active Landsat 8/9 Mask: {item} | BBox: ({bbox[0]:.3f}, {bbox[1]:.3f}, {bbox[2]:.3f}, {bbox[3]:.3f})")

    fused_mask_paths = []
    total_clouds_infilled = 0
    total_water_infilled = 0

    for tile_idx in range(start_tile, end_tile + 1):
        tile_pattern = os.path.join(tiles_dir, f"tile_{tile_idx:03d}_*.tif")
        matched = glob.glob(tile_pattern)
        if not matched:
            log_msg(f"Tile {tile_idx} not found in {tiles_dir}. Skipping.", "WARNING")
            continue

        raw_tile_tif = matched[0]
        tile_name = os.path.splitext(os.path.basename(raw_tile_tif))[0]
        log_msg(f"\n--- Processing Tile {tile_idx}: {tile_name} ---")

        # Compute high-res primary water mask with strict cloud/shadow QA (voids = 255)
        raw_mask_path = os.path.join(mask_dir, f"raw_mask_{tile_name}.tif")
        compute_binary_water_mask_raster(
            input_raster=raw_tile_tif,
            out_mask_path=raw_mask_path,
            water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)",
            preserve_nodata=True,
            force_recompute=True
        )

        # Check void/cloud count
        ds = gdal.Open(raw_mask_path)
        arr = ds.GetRasterBand(1).ReadAsArray()
        n_void = int(np.sum(arr == 255))
        n_water = int(np.sum(arr == 1))
        n_land = int(np.sum(arr == 0))
        pct_void = n_void / arr.size * 100.0
        log_msg(f"Primary S2 Mask: Water={n_water:,}, Land={n_land:,}, Cloud/Shadow Voids={n_void:,} ({pct_void:.2f}%)")

        final_tile_mask = os.path.join(mask_dir, f"fused_mask_{tile_name}.tif")

        if n_void == 0:
            log_msg("No cloud voids present. Using primary Sentinel-2 mask.")
            if arcpy.Exists(final_tile_mask):
                arcpy.management.Delete(final_tile_mask)
            arcpy.management.CopyRaster(raw_mask_path, final_tile_mask)
            fused_mask_paths.append(final_tile_mask)
            continue

        # Find all overlapping Landsat scenes sorted by overlap area
        tile_bbox = get_raster_bbox_wgs84(raw_tile_tif)
        candidate_scenes = []
        for ls in ls_scenes:
            lb = ls["bbox"]
            inter_w = max(0.0, min(tile_bbox[2], lb[2]) - max(tile_bbox[0], lb[0]))
            inter_h = max(0.0, min(tile_bbox[3], lb[3]) - max(tile_bbox[1], lb[1]))
            inter_area = inter_w * inter_h
            if inter_area > 0.0:
                candidate_scenes.append((inter_area, ls))

        candidate_scenes.sort(key=lambda x: x[0], reverse=True)

        current_pri_mask = raw_mask_path
        tile_infilled_water = 0
        tile_infilled_land = 0

        if candidate_scenes:
            for c_idx, (inter_area, ls) in enumerate(candidate_scenes, 1):
                temp_step_fused = os.path.join(mask_dir, f"fused_step_{c_idx}_{tile_name}.tif")
                log_msg(f"Infilling from {ls['name']} (overlap={inter_area*1e4:.2f} deg^2)...")
                fused_path, stats = fuse_cross_resolution_water_masks(
                    primary_mask_path=current_pri_mask,
                    fallback_raster_or_mask_path=ls["mask_path"],
                    out_fused_path=temp_step_fused,
                    water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)"
                )
                tile_infilled_water += stats["infilled_water_pixels"]
                tile_infilled_land += stats["infilled_land_pixels"]
                current_pri_mask = temp_step_fused
                log_msg(f"  Step {c_idx} Result: Water={stats['infilled_water_pixels']:,}, Land={stats['infilled_land_pixels']:,}, Remaining Voids={stats['unfilled_void_pixels']:,}")
                if stats["unfilled_void_pixels"] == 0:
                    break

            total_clouds_infilled += (tile_infilled_water + tile_infilled_land)
            total_water_infilled += tile_infilled_water

            if arcpy.Exists(final_tile_mask):
                arcpy.management.Delete(final_tile_mask)
            arcpy.management.CopyRaster(current_pri_mask, final_tile_mask)
        else:
            log_msg(f"Notice: No Landsat scene overlap found for Tile {tile_idx}. Setting cloud voids strictly to 0 (Land) to eliminate false water.")
            clean_arr = arr.copy()
            clean_arr[clean_arr == 255] = 0
            
            gt = ds.GetGeoTransform()
            srs_wkt = ds.GetProjection()
            driver = gdal.GetDriverByName("GTiff")
            out_ds = driver.Create(final_tile_mask, ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
            out_ds.SetGeoTransform(gt)
            out_ds.SetProjection(srs_wkt)
            out_ds.GetRasterBand(1).WriteArray(clean_arr)
            out_ds.FlushCache()
            out_ds = None

        # Clean remaining 255 in fused mask if any
        ds_f = gdal.Open(final_tile_mask, gdal.GA_Update)
        if ds_f:
            f_arr = ds_f.GetRasterBand(1).ReadAsArray()
            if np.any(f_arr == 255):
                f_arr[f_arr == 255] = 0
                ds_f.GetRasterBand(1).WriteArray(f_arr)
                ds_f.FlushCache()
            ds_f = None

        fused_mask_paths.append(final_tile_mask)

    # 3. Mosaick the reach batch
    out_mosaic = os.path.join(tiles_dir, f"mosaicked_water_mask_tiles_{start_tile}_to_{end_tile}.tif")
    log_msg(f"\n--- Mosaicking {len(fused_mask_paths)} Fused Masks into {os.path.basename(out_mosaic)} ---")
    mosaic_binary_water_masks(
        mask_rasters=fused_mask_paths,
        out_mosaic_path=out_mosaic,
        mosaic_method="MAXIMUM"
    )

    log_msg("=" * 80)
    log_msg(f"REACH BATCH [{start_tile}-{end_tile}] FUSION & MOSAICKING COMPLETE!")
    log_msg(f"Total Cloud Pixels Infilled: {total_clouds_infilled:,}")
    log_msg(f"Total Water Pixels Recovered: {total_water_infilled:,}")
    log_msg(f"Clean Mosaicked Water Mask: {out_mosaic}")
    log_msg("=" * 80)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fuse Sentinel-2 and Landsat water masks for Ganga reach")
    parser.add_argument("--start-tile", type=int, default=64)
    parser.add_argument("--end-tile", type=int, default=73)
    args = parser.parse_args()

    run_reach_fusion(start_tile=args.start_tile, end_tile=args.end_tile)
