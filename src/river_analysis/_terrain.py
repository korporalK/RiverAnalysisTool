# -*- coding: utf-8 -*-
"""
river_analysis._terrain
=======================

Pure-Python (ZERO ArcPy) Copernicus GLO-30 DEM caching, mosaicking, and
Geomorphic Topographic Constraint Engine (talweg profile, valley confinement,
unilateral flank relief, and hard topographic barriers).
"""

from __future__ import annotations

import logging
import math
import os
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import pyproj
from osgeo import gdal, ogr, osr
from scipy.ndimage import median_filter
from scipy.spatial import cKDTree
from shapely import wkt
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box
from shapely.ops import substring, transform, unary_union

gdal.UseExceptions()
ogr.UseExceptions()

logger = logging.getLogger(__name__)


def _log(msg: str, level: str = "INFO") -> None:
    lvl = getattr(logging, level.upper(), logging.INFO)
    logger.log(lvl, "[Terrain] %s", msg)


def get_copernicus_tile_id(lat_deg: float, lon_deg: float) -> Tuple[str, str]:
    """Computes standard Copernicus GLO-30 1x1 deg tile ID and AWS S3 URL."""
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
    timeout_sec: int = 60,
) -> Optional[str]:
    """Downloads a single Copernicus 30m DEM COG tile into `cache_dir`."""
    os.makedirs(cache_dir, exist_ok=True)
    out_file = os.path.join(cache_dir, f"{tile_id}.tif")
    if os.path.exists(out_file) and os.path.getsize(out_file) > 1024 * 1024:
        return out_file

    part_file = out_file + ".part"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "river-analysis/1.0"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as response:
            total_size = int(response.headers.get("Content-Length", 0))
            downloaded = 0
            block_size = 1024 * 1024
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
        return out_file
    except Exception as exc:
        _log(f"Failed to download tile {tile_id}: {exc}", level="WARNING")
        if os.path.exists(part_file):
            try:
                os.remove(part_file)
            except OSError:
                pass
        return None


def get_required_tile_indices(bounds_wgs84: Tuple[float, float, float, float]) -> List[Tuple[float, float]]:
    min_lon, min_lat, max_lon, max_lat = bounds_wgs84
    tiles = []
    for lat in range(int(math.floor(min_lat)), int(math.floor(max_lat)) + 1):
        for lon in range(int(math.floor(min_lon)), int(math.floor(max_lon)) + 1):
            tiles.append((float(lat), float(lon)))
    return tiles


def get_tiles_along_polyline(
    guide_line_wgs84: Union[LineString, MultiLineString],
    buffer_deg: float = 0.05,
) -> List[Tuple[float, float]]:
    """Identifies minimal 1x1 deg Copernicus DEM tiles intersecting `guide_line_wgs84`."""
    if guide_line_wgs84 is None or guide_line_wgs84.is_empty:
        return []
    buffered = guide_line_wgs84.buffer(buffer_deg)
    minx, miny, maxx, max_lat = buffered.bounds
    tiles = []
    for lat in range(int(math.floor(miny)), int(math.floor(max_lat)) + 1):
        for lon in range(int(math.floor(minx)), int(math.floor(maxx)) + 1):
            if buffered.intersects(box(lon, lat, lon + 1.0, lat + 1.0)):
                tiles.append((float(lat), float(lon)))
    return sorted(tiles)


def fetch_or_load_dem(
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
    guide_line_wgs84: Optional[Union[LineString, MultiLineString]] = None,
    target_crs: str = "EPSG:3857",
    cache_dir: Optional[str] = None,
    local_dem_path: Optional[str] = None,
    prefer_cloud: bool = True,
) -> Optional[str]:
    """Retrieves Copernicus GLO-30 tiles or falls back to `local_dem_path`."""
    if cache_dir is None:
        cache_dir = os.path.join(os.getcwd(), "DEM_Cache")
    os.makedirs(cache_dir, exist_ok=True)

    tile_files: List[str] = []
    if prefer_cloud:
        if guide_line_wgs84 is not None and not guide_line_wgs84.is_empty:
            tiles = get_tiles_along_polyline(guide_line_wgs84)
        elif bbox_wgs84 is not None:
            tiles = get_required_tile_indices(bbox_wgs84)
        else:
            tiles = []
        for lat, lon in tiles:
            tid, url = get_copernicus_tile_id(lat, lon)
            local_tile = os.path.join(cache_dir, f"{tid}.tif")
            if os.path.exists(local_tile) and os.path.getsize(local_tile) > 1024 * 1024:
                tile_files.append(local_tile)
            else:
                dt = download_copernicus_tile(tid, url, cache_dir)
                if dt:
                    tile_files.append(dt)

    if not tile_files:
        if local_dem_path and os.path.exists(local_dem_path):
            return local_dem_path
        return None

    if len(tile_files) == 1 and not target_crs:
        return tile_files[0]

    if len(tile_files) > 4:
        vrt_path = os.path.join(cache_dir, f"dem_corridor_mosaic_{len(tile_files)}_tiles.vrt")
        vrt_ds = gdal.BuildVRT(vrt_path, tile_files)
        vrt_ds = None
        return vrt_path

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

    try:
        warp_opts = gdal.WarpOptions(
            dstSRS=target_crs,
            xRes=30.0,
            yRes=30.0,
            resampleAlg=gdal.GRA_Bilinear,
            format="GTiff",
            creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES"],
        )
        ds = gdal.Warp(mosaic_path, tile_files, options=warp_opts)
        ds = None
        return mosaic_path
    except Exception:
        return tile_files[0] if tile_files else None


class _CachedDEMSampler:
    def __init__(self, dem_ds: Any, block_size: int = 512, max_blocks: int = 64):
        self.dem_ds = dem_ds
        self.gt = dem_ds.GetGeoTransform()
        self.rb = dem_ds.GetRasterBand(1)
        self.x_size = dem_ds.RasterXSize
        self.y_size = dem_ds.RasterYSize
        self.nodata = self.rb.GetNoDataValue()
        self.block_size = block_size
        self.max_blocks = max_blocks
        self._cache: Dict[Tuple[int, int], np.ndarray] = {}
        self._lru: List[Tuple[int, int]] = []

    def sample_xy(self, dx: float, dy: float) -> float:
        px = int((dx - self.gt[0]) / self.gt[1])
        py = int((dy - self.gt[3]) / self.gt[5])
        if px < 0 or px >= self.x_size or py < 0 or py >= self.y_size:
            return float("nan")
        bx = px // self.block_size
        by = py // self.block_size
        key = (bx, by)
        arr = self._cache.get(key)
        if arr is None:
            x0 = bx * self.block_size
            y0 = by * self.block_size
            w = min(self.block_size, self.x_size - x0)
            h = min(self.block_size, self.y_size - y0)
            arr = self.rb.ReadAsArray(x0, y0, w, h)
            if arr is None:
                return float("nan")
            if len(self._lru) >= self.max_blocks:
                evict = self._lru.pop(0)
                self._cache.pop(evict, None)
            self._cache[key] = arr
            self._lru.append(key)
        val = float(arr[py - by * self.block_size, px - bx * self.block_size])
        if not math.isfinite(val) or val < -1000.0:
            return float("nan")
        if self.nodata is not None and math.isfinite(self.nodata) and val == float(self.nodata):
            return float("nan")
        return val


def get_srs_transformer(source_crs_str: str, dem_ds: Any) -> Tuple[Optional[Callable], Optional[Callable]]:
    dem_proj = dem_ds.GetProjection()
    if not dem_proj:
        return None, None
    dem_srs = osr.SpatialReference()
    dem_srs.ImportFromWkt(dem_proj)
    src_srs = osr.SpatialReference()
    src_srs.SetFromUserInput(source_crs_str)
    if dem_srs.IsSame(src_srs):
        return None, None
    dem_epsg = dem_srs.GetAuthorityCode(None)
    dem_crs_str = f"EPSG:{dem_epsg}" if dem_epsg else dem_srs.ExportToProj4()
    t_fwd = pyproj.Transformer.from_crs(source_crs_str, dem_crs_str, always_xy=True).transform
    t_inv = pyproj.Transformer.from_crs(dem_crs_str, source_crs_str, always_xy=True).transform
    return t_fwd, t_inv


def extract_riverbed_profile(
    guide_line: Union[LineString, MultiLineString],
    dem_ds: Any,
    sample_interval_m: float = 50.0,
    proj_to_dem: Optional[Callable] = None,
    smoothing_window: int = 11,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    if isinstance(guide_line, MultiLineString):
        coords = [pt for part in guide_line.geoms for pt in part.coords]
        guide_line = LineString(coords)

    total_len = guide_line.length
    stations = np.arange(0, total_len + sample_interval_m / 2.0, sample_interval_m)
    if len(stations) < 2:
        stations = np.array([0.0, total_len])

    pts = [guide_line.interpolate(s) for s in stations]
    coords_proj = np.array([[p.x, p.y] for p in pts])

    sampler = _CachedDEMSampler(dem_ds)
    z_raw = np.array(
        [sampler.sample_xy(*(proj_to_dem(x, y) if proj_to_dem else (x, y))) for x, y in coords_proj],
        dtype=float,
    )
    nans = np.isnan(z_raw)
    if np.all(nans):
        z_raw[:] = 0.0
    elif np.any(nans):
        valid_idx = np.where(~nans)[0]
        z_raw[nans] = np.interp(np.where(nans)[0], valid_idx, z_raw[valid_idx])

    win_size = min(len(z_raw), max(3, smoothing_window if smoothing_window % 2 == 1 else smoothing_window + 1))
    if win_size % 2 == 0 and win_size > 1:
        win_size -= 1
    z_talweg = median_filter(z_raw, size=win_size, mode="nearest") if win_size >= 3 else z_raw.copy()
    return stations, coords_proj, z_talweg


def detect_valley_confinement(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    proj_crs: str = "EPSG:3857",
    sample_interval_m: float = 200.0,
    lateral_offset_m: float = 350.0,
) -> Dict[str, Any]:
    if not dem_path or not os.path.exists(dem_path):
        return {
            "regime": "Alluvial_Plain",
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "is_mountain_gorge": False,
            "recommended_closing_m": 800.0,
        }

    dem_ds = gdal.Open(dem_path)
    try:
        proj_to_dem, _ = get_srs_transformer(proj_crs, dem_ds)
        eff_interval_m = max(sample_interval_m, guide_line.length / 500.0)
        stations, coords_proj, z_talweg = extract_riverbed_profile(guide_line, dem_ds, eff_interval_m, proj_to_dem)
        if len(stations) < 2:
            return {
                "regime": "Alluvial_Plain",
                "mean_relief_m": 0.0,
                "max_relief_m": 0.0,
                "is_mountain_gorge": False,
                "recommended_closing_m": 800.0,
            }

        gt = dem_ds.GetGeoTransform()
        rb = dem_ds.GetRasterBand(1)
        x_size, y_size = dem_ds.RasterXSize, dem_ds.RasterYSize
        reliefs = []
        for i in range(1, len(stations) - 1):
            x, y = coords_proj[i]
            dx = coords_proj[i + 1, 0] - coords_proj[i - 1, 0]
            dy = coords_proj[i + 1, 1] - coords_proj[i - 1, 1]
            norm = math.hypot(dx, dy)
            if norm < 1e-3:
                continue
            nx, ny = -dy / norm, dx / norm
            z_river = z_talweg[i]
            for side in (-1.0, 1.0):
                lx = x + side * nx * lateral_offset_m
                ly = y + side * ny * lateral_offset_m
                dlx, dly = proj_to_dem(lx, ly) if proj_to_dem else (lx, ly)
                px = int((dlx - gt[0]) / gt[1])
                py = int((dly - gt[3]) / gt[5])
                if 0 <= px < x_size and 0 <= py < y_size:
                    val = rb.ReadAsArray(px, py, 1, 1)
                    if val is not None:
                        reliefs.append(max(0.0, float(val[0, 0]) - z_river))
    finally:
        dem_ds = None

    mean_relief = float(np.mean(reliefs)) if reliefs else 0.0
    max_relief = float(np.max(reliefs)) if reliefs else 0.0
    is_gorge = mean_relief >= 50.0 or (mean_relief >= 30.0 and max_relief >= 150.0 and guide_line.length < 50000.0)
    if is_gorge:
        regime, rec_closing = "Confined_Bedrock_Gorge", 60.0
    elif mean_relief >= 25.0:
        regime, rec_closing = "Semi_Confined_Valley", 200.0
    else:
        regime, rec_closing = "Unconfined_Alluvial_Plain", 800.0

    return {
        "regime": regime,
        "mean_relief_m": round(mean_relief, 1),
        "max_relief_m": round(max_relief, 1),
        "is_mountain_gorge": is_gorge,
        "recommended_closing_m": rec_closing,
    }


def build_topographic_barrier_polygon(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    corridor_bbox_proj: Optional[Union[box, Tuple[float, float, float, float]]] = None,
    proj_crs: str = "EPSG:3857",
    barrier_relief_m: float = 30.0,
    min_barrier_area_m2: float = 2500.0,
) -> Optional[Union[Polygon, MultiPolygon]]:
    """Constructs 2D Topographic Barrier Polygon where local relief >= `barrier_relief_m`."""
    if not dem_path or not os.path.exists(dem_path):
        return None
    if isinstance(guide_line, MultiLineString):
        coords = [pt for part in guide_line.geoms for pt in part.coords]
        guide_line = LineString(coords)

    if guide_line.length > 80_000.0 and corridor_bbox_proj is None:
        chunk_size_m = 50_000.0
        overlap_m = 5_000.0
        step_m = chunk_size_m - overlap_m
        n_chunks = int(math.ceil(guide_line.length / step_m))
        barriers = []
        for c_idx in range(n_chunks):
            start_m = c_idx * step_m
            end_m = min(guide_line.length, start_m + chunk_size_m)
            chunk_line = substring(guide_line, start_m, end_m)
            chunk_box = chunk_line.buffer(4000.0).bounds
            b_chunk = build_topographic_barrier_polygon(
                guide_line=chunk_line,
                dem_path=dem_path,
                corridor_bbox_proj=chunk_box,
                proj_crs=proj_crs,
                barrier_relief_m=barrier_relief_m,
                min_barrier_area_m2=min_barrier_area_m2,
            )
            if b_chunk is not None and not b_chunk.is_empty:
                barriers.append(b_chunk)
        if not barriers:
            return None
        merged = unary_union(barriers)
        return merged if merged.is_valid else merged.buffer(0)

    if corridor_bbox_proj is None:
        minx, miny, maxx, maxy = guide_line.buffer(3000.0).bounds
    elif hasattr(corridor_bbox_proj, "bounds"):
        minx, miny, maxx, maxy = corridor_bbox_proj.bounds
    else:
        minx, miny, maxx, maxy = corridor_bbox_proj

    dem_ds = gdal.Open(dem_path)
    try:
        gt = dem_ds.GetGeoTransform()
        x_size, y_size = dem_ds.RasterXSize, dem_ds.RasterYSize
        proj_to_dem, dem_to_proj = get_srs_transformer(proj_crs, dem_ds)
        stations, coords_proj, z_talweg = extract_riverbed_profile(
            guide_line=guide_line, dem_ds=dem_ds, sample_interval_m=50.0, proj_to_dem=proj_to_dem
        )
        if len(stations) < 2:
            return None

        if proj_to_dem:
            min_dx, min_dy = proj_to_dem(minx, miny)
            max_dx, max_dy = proj_to_dem(maxx, maxy)
        else:
            min_dx, min_dy, max_dx, max_dy = minx, miny, maxx, maxy

        w_minx, w_maxx = min(min_dx, max_dx), max(min_dx, max_dx)
        w_miny, w_maxy = min(min_dy, max_dy), max(min_dy, max_dy)
        px0 = max(0, int((w_minx - gt[0]) / gt[1]))
        px1 = min(x_size, int((w_maxx - gt[0]) / gt[1]) + 1)
        py0 = max(0, int((w_maxy - gt[3]) / gt[5]))
        py1 = min(y_size, int((w_miny - gt[3]) / gt[5]) + 1)
        if px1 <= px0 or py1 <= py0:
            return None

        sub_dem = dem_ds.GetRasterBand(1).ReadAsArray(px0, py0, px1 - px0, py1 - py0)
        if sub_dem is None:
            return None
    finally:
        dem_ds = None

    grid_x = gt[0] + (np.arange(px0, px1) + 0.5) * gt[1]
    grid_y = gt[3] + (np.arange(py0, py1) + 0.5) * gt[5]
    mesh_dx, mesh_dy = np.meshgrid(grid_x, grid_y)
    mesh_x, mesh_y = dem_to_proj(mesh_dx, mesh_dy) if dem_to_proj else (mesh_dx, mesh_dy)

    tree = cKDTree(coords_proj)
    _, nearest_idx = tree.query(np.c_[mesh_x.ravel(), mesh_y.ravel()])
    z_river_surface = z_talweg[nearest_idx].reshape(sub_dem.shape)
    barrier_mask = ((sub_dem - z_river_surface) >= barrier_relief_m).astype(np.uint8)
    if np.sum(barrier_mask) == 0:
        return None

    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", px1 - px0, py1 - py0, 1, gdal.GDT_Byte)
    sub_gt = (gt[0] + px0 * gt[1], gt[1], gt[2], gt[3] + py0 * gt[5], gt[4], gt[5])
    mask_ds.SetGeoTransform(sub_gt)
    mask_ds.GetRasterBand(1).WriteArray(barrier_mask)

    ogr_ds = ogr.GetDriverByName("Memory").CreateDataSource("")
    ogr_lyr = ogr_ds.CreateLayer("barrier", None, ogr.wkbPolygon)
    ogr_lyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
    gdal.Polygonize(mask_ds.GetRasterBand(1), mask_ds.GetRasterBand(1), ogr_lyr, 0)

    barrier_geoms = []
    for feat in ogr_lyr:
        gref = feat.GetGeometryRef()
        if gref is not None:
            p_dem = wkt.loads(gref.ExportToWkt())
            p_proj = transform(dem_to_proj, p_dem) if dem_to_proj else p_dem
            if p_proj.area >= min_barrier_area_m2:
                barrier_geoms.append(p_proj)
    mask_ds = None
    ogr_ds = None
    if not barrier_geoms:
        return None
    unified = unary_union(barrier_geoms)
    return unified if unified.is_valid else unified.buffer(0)
