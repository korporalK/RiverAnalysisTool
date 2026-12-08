# -*- coding: utf-8 -*-
"""
DEMManager.py

Cloud-Prioritized Digital Elevation Model (DEM) Management & Caching Engine.
Fetches Copernicus 30m Global DEM (GLO-30) Cloud-Optimized GeoTIFFs (COGs) from open AWS S3,
caches tiles locally, mosaics multi-tile spans, and seamlessly falls back to user-provided local DEMs.

Author: Raihan Ahmad Khan / Antigravity
"""

import os
import sys
import math
import urllib.request
import datetime
from typing import List, Tuple, Optional, Union
import numpy as np

try:
    from osgeo import gdal, osr
    GDAL_AVAILABLE = True
except ImportError:
    GDAL_AVAILABLE = False

try:
    import shapely
    from shapely.geometry import box, LineString, MultiLineString, Polygon
    import pyproj
    SHAPELY_AVAILABLE = True
except ImportError:
    SHAPELY_AVAILABLE = False


def log_msg(msg: str, level: str = "INFO"):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    formatted = f"[{ts}] [DEMManager] {msg}"
    print(formatted)


def get_copernicus_tile_id(lat_deg: float, lon_deg: float) -> Tuple[str, str]:
    """
    Computes standard Copernicus GLO-30 tile ID and AWS S3 HTTPS URL.
    Copernicus tiles are 1x1 degree bounding boxes indexed by their southwest corner.
    """
    lat_floor = int(math.floor(lat_deg))
    lon_floor = int(math.floor(lon_deg))

    ns = "N" if lat_floor >= 0 else "S"
    ew = "E" if lon_floor >= 0 else "W"

    tile_id = f"Copernicus_DSM_COG_10_{ns}{abs(lat_floor):02d}_00_{ew}{abs(lon_floor):03d}_00_DEM"
    url = f"https://copernicus-dem-30m.s3.amazonaws.com/{tile_id}/{tile_id}.tif"
    return tile_id, url


def download_copernicus_tile(
    tile_id: str,
    url: str,
    cache_dir: str,
    timeout_sec: int = 60
) -> Optional[str]:
    """
    Downloads a single Copernicus 30m DEM COG tile into the local cache directory.
    Uses chunked streaming with content-length verification.
    """
    os.makedirs(cache_dir, exist_ok=True)
    out_file = os.path.join(cache_dir, f"{tile_id}.tif")

    if os.path.exists(out_file) and os.path.getsize(out_file) > 1024 * 1024:
        log_msg(f"Tile {tile_id} already cached locally ({os.path.getsize(out_file)/1e6:.1f} MB).")
        return out_file

    part_file = out_file + ".part"
    log_msg(f"Downloading Copernicus 30m DEM tile: {tile_id} from AWS S3...")
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "RiverAnalysisTool-DEMManager/1.0"}
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as response:
            total_size = int(response.headers.get("Content-Length", 0))
            downloaded = 0
            block_size = 1024 * 1024  # 1 MB chunks

            with open(part_file, "wb") as f_out:
                while True:
                    chunk = response.read(block_size)
                    if not chunk:
                        break
                    f_out.write(chunk)
                    downloaded += len(chunk)

            if total_size > 0 and downloaded < total_size:
                raise IOError(f"Incomplete download: {downloaded}/{total_size} bytes.")

        if os.path.exists(out_file):
            os.remove(out_file)
        os.rename(part_file, out_file)
        log_msg(f"Tile {tile_id} successfully downloaded and cached ({downloaded/1e6:.1f} MB).")
        return out_file

    except Exception as e:
        log_msg(f"Failed to download tile {tile_id} from cloud: {e}", level="WARNING")
        if os.path.exists(part_file):
            try:
                os.remove(part_file)
            except OSError:
                pass
        return None


def get_required_tile_indices(bounds_wgs84: Tuple[float, float, float, float]) -> List[Tuple[float, float]]:
    """
    Returns list of (lat, lon) 1x1 degree tile coordinates covering the given (minx, miny, maxx, maxy) WGS84 bounding box.
    """
    min_lon, min_lat, max_lon, max_lat = bounds_wgs84
    lat_start = int(math.floor(min_lat))
    lat_end = int(math.floor(max_lat))
    lon_start = int(math.floor(min_lon))
    lon_end = int(math.floor(max_lon))

    tiles = []
    for lat in range(lat_start, lat_end + 1):
        for lon in range(lon_start, lon_end + 1):
            tiles.append((float(lat), float(lon)))
    return tiles


def get_tiles_along_polyline(
    guide_line_wgs84: Union[LineString, MultiLineString],
    buffer_deg: float = 0.05
) -> List[Tuple[float, float]]:
    """
    Identifies the minimal set of 1x1 degree Copernicus tiles traversed
    by a river polyline and its lateral corridor buffer, avoiding downloading massive
    bounding boxes across the continent.
    """
    if guide_line_wgs84 is None or guide_line_wgs84.is_empty:
        return []

    buffered = guide_line_wgs84.buffer(buffer_deg)
    minx, miny, maxx, maxy = buffered.bounds
    lat_start = int(math.floor(miny))
    lat_end = int(math.floor(maxy))
    lon_start = int(math.floor(minx))
    lon_end = int(math.floor(maxx))

    tiles = []
    for lat in range(lat_start, lat_end + 1):
        for lon in range(lon_start, lon_end + 1):
            tile_box = box(lon, lat, lon + 1.0, lat + 1.0)
            if buffered.intersects(tile_box):
                tiles.append((float(lat), float(lon)))
    return sorted(tiles)


def fetch_or_load_dem(
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
    guide_line_wgs84: Optional[Union[LineString, MultiLineString]] = None,
    target_crs: str = "EPSG:3857",
    cache_dir: Optional[str] = None,
    local_dem_path: Optional[str] = None,
    prefer_cloud: bool = True
) -> Optional[str]:
    """
    High-level DEM retrieval function:
    1. If guide_line_wgs84 is provided, fetches only tiles along the polyline corridor.
       Else if bbox_wgs84 is provided, fetches tiles covering the bounding box.
    2. Falls back to local_dem_path if cloud fails or prefer_cloud=False.
    3. Mosaics multiple tiles into a unified VRT/TIF.
    """
    if not GDAL_AVAILABLE:
        log_msg("GDAL is not available; cannot process DEM rasters.", level="ERROR")
        return None

    if cache_dir is None:
        _engines_dir = os.path.dirname(os.path.abspath(__file__))
        _repo_root = os.path.dirname(os.path.dirname(_engines_dir))
        cache_dir = os.path.join(_repo_root, "data", "dem")
    os.makedirs(cache_dir, exist_ok=True)

    gdal.UseExceptions()

    # Step 1: Cloud-prioritized Copernicus 30m fetch
    tile_files = []
    if prefer_cloud:
        if guide_line_wgs84 is not None and not guide_line_wgs84.is_empty:
            tiles = get_tiles_along_polyline(guide_line_wgs84)
            log_msg(f"Polyline corridor traverses {len(tiles)} Copernicus 30m 1x1 degree tile(s).")
        elif bbox_wgs84 is not None:
            tiles = get_required_tile_indices(bbox_wgs84)
            log_msg(f"Corridor bounds {bbox_wgs84} span {len(tiles)} Copernicus 30m 1x1 degree tile(s).")
        else:
            tiles = []

        for lat, lon in tiles:
            tile_id, url = get_copernicus_tile_id(lat, lon)
            local_tile = os.path.join(cache_dir, f"{tile_id}.tif")
            if os.path.exists(local_tile) and os.path.getsize(local_tile) > 1024 * 1024:
                tile_files.append(local_tile)
            else:
                downloaded_tile = download_copernicus_tile(tile_id, url, cache_dir)
                if downloaded_tile:
                    tile_files.append(downloaded_tile)

    # Step 2: Fallback to local_dem_path if any cloud tile failed or cloud was not preferred
    if not tile_files:
        if local_dem_path and os.path.exists(local_dem_path):
            log_msg(f"Falling back to user-provided local DEM: {local_dem_path}")
            return local_dem_path
        else:
            log_msg("No DEM tiles could be obtained from cloud and no valid local DEM provided.", level="WARNING")
            return None

    # Step 3: Mosaic / Warp to target CRS if multiple tiles or reproject needed
    if len(tile_files) == 1 and not target_crs:
        return tile_files[0]

    # For multi-tile datasets, build a lightweight GDAL VRT or warped mosaic
    # If more than 4 tiles or long corridor, use GDAL VRT for zero RAM footprint
    if len(tile_files) > 4:
        vrt_name = f"dem_corridor_mosaic_{len(tile_files)}_tiles.vrt"
        vrt_path = os.path.join(cache_dir, vrt_name)
        try:
            vrt_ds = gdal.BuildVRT(vrt_path, tile_files)
            vrt_ds = None
            log_msg(f"Virtual DEM dataset (VRT) successfully constructed: {vrt_path} ({len(tile_files)} tiles)")
            return vrt_path
        except Exception as vrt_e:
            log_msg(f"VRT creation fallback: {vrt_e}", level="WARNING")

    if bbox_wgs84 is not None:
        minx, miny, maxx, maxy = bbox_wgs84
    elif guide_line_wgs84 is not None:
        minx, miny, maxx, maxy = guide_line_wgs84.bounds
    else:
        minx, miny, maxx, maxy = (0, 0, 0, 0)

    mosaic_name = f"dem_corridor_{minx:.2f}_{miny:.2f}_{maxx:.2f}_{maxy:.2f}".replace(".", "_").replace("-", "m") + ".tif"
    mosaic_path = os.path.join(cache_dir, mosaic_name)

    if os.path.exists(mosaic_path) and os.path.getsize(mosaic_path) > 10000:
        return mosaic_path

    log_msg(f"Mosaicking & Reprojecting {len(tile_files)} DEM tile(s) to {target_crs}...")
    try:
        warp_opts = gdal.WarpOptions(
            dstSRS=target_crs,
            xRes=30.0,
            yRes=30.0,
            resampleAlg=gdal.GRA_Bilinear,
            format="GTiff",
            creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES"]
        )
        ds = gdal.Warp(mosaic_path, tile_files, options=warp_opts)
        ds = None
        log_msg(f"Warped corridor DEM successfully created: {mosaic_path}")
        return mosaic_path
    except Exception as e:
        log_msg(f"Error mosaicking DEM tiles: {e}", level="WARNING")
        return tile_files[0] if tile_files else None
