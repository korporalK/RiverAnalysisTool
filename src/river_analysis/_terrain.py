# -*- coding: utf-8 -*-
"""
river_analysis._terrain
=======================

Pure-Python (ZERO ArcPy) Copernicus GLO-30 DEM caching, mosaicking, and
Geomorphic Topographic Constraint Engine (talweg profile, width-adaptive
valley confinement, and flow/stream-conditioned HAND topographic barriers).
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
from xml.sax.saxutils import escape as xml_escape

import numpy as np
import pyproj
from osgeo import gdal, ogr, osr
from scipy.ndimage import median_filter
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
import shapely
from shapely import wkb as shp_wkb, wkt
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry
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


def is_virtual_or_remote_dem(dem_path: Optional[str]) -> bool:
    """Return True if ``dem_path`` is an existing local file, GDAL virtual/remote path, or ``auto_vsicurl``."""
    if not dem_path:
        return False
    s = str(dem_path).strip()
    low = s.lower()
    if low == "auto_vsicurl" or low.startswith(("/vsimem/", "/vsicurl/", "http://", "https://")):
        return True
    return os.path.exists(s)


def _configure_vsicurl() -> None:
    from river_analysis._stac_ingest import configure_gdal_vsicurl

    configure_gdal_vsicurl()
    for k, v in (
        ("GDAL_HTTP_MAX_RETRY", "6"),
        ("GDAL_HTTP_RETRY_DELAY", "3"),
        ("GDAL_HTTP_TIMEOUT", "240"),
        ("GDAL_HTTP_LOW_SPEED_LIMIT", "512"),
        ("GDAL_HTTP_LOW_SPEED_TIME", "60"),
    ):
        gdal.SetConfigOption(k, v)


def _build_copernicus_vrt_xml(
    tile_entries: Sequence[Tuple[int, int, str, str]],
) -> str:
    """Construct a lightweight GDAL VRT XML pointing directly to Copernicus GLO-30 ``/vsicurl/`` COGs."""
    min_lon = min(lon for _, lon, _, _ in tile_entries)
    max_lon = max(lon + 1 for _, lon, _, _ in tile_entries)
    min_lat = min(lat for lat, _, _, _ in tile_entries)
    max_lat = max(lat + 1 for lat, _, _, _ in tile_entries)

    px_per_deg = 3600
    step = 1.0 / float(px_per_deg)
    width = max(1, (max_lon - min_lon) * px_per_deg)
    height = max(1, (max_lat - min_lat) * px_per_deg)

    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    srs_wkt = xml_escape(srs.ExportToWkt())

    sources: List[str] = []
    for lat_f, lon_f, _, vsi_url in tile_entries:
        x_off = (lon_f - min_lon) * px_per_deg
        y_off = (max_lat - (lat_f + 1)) * px_per_deg
        sources.append(
            "    <SimpleSource>\n"
            f"      <SourceFilename relativeToVRT=\"0\">{xml_escape(vsi_url)}</SourceFilename>\n"
            "      <SourceBand>1</SourceBand>\n"
            f"      <SourceProperties RasterXSize=\"{px_per_deg}\" RasterYSize=\"{px_per_deg}\" DataType=\"Float32\" BlockXSize=\"512\" BlockYSize=\"512\" />\n"
            f"      <SrcRect xOff=\"0\" yOff=\"0\" xSize=\"{px_per_deg}\" ySize=\"{px_per_deg}\" />\n"
            f"      <DstRect xOff=\"{x_off}\" yOff=\"{y_off}\" xSize=\"{px_per_deg}\" ySize=\"{px_per_deg}\" />\n"
            "    </SimpleSource>"
        )

    return (
        f"<VRTDataset rasterXSize=\"{width}\" rasterYSize=\"{height}\">\n"
        f"  <SRS dataAxisToSRSAxisMapping=\"2,1\">{srs_wkt}</SRS>\n"
        f"  <GeoTransform>{float(min_lon)}, {step}, 0.0, {float(max_lat)}, 0.0, {-step}</GeoTransform>\n"
        "  <VRTRasterBand dataType=\"Float32\" band=\"1\">\n"
        "    <NoDataValue>-9999</NoDataValue>\n"
        + "\n".join(sources)
        + "\n  </VRTRasterBand>\n"
        "</VRTDataset>\n"
    )


def build_copernicus_vsicurl_vrt(
    guide_line_wgs84: Optional[Union[LineString, MultiLineString]] = None,
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
    out_vrt_path: Optional[str] = None,
    buffer_deg: float = 0.08,
    verify_urls: bool = True,
) -> Optional[str]:
    """
    Build a lightweight in-memory (``/vsimem/``) or local ``.vrt`` mosaic pointing
    directly to ``/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/...`` COGs
    with ``configure_gdal_vsicurl()`` enabled (~0 local DEM storage).
    """
    _configure_vsicurl()

    if guide_line_wgs84 is not None and not guide_line_wgs84.is_empty:
        tiles = get_tiles_along_polyline(guide_line_wgs84, buffer_deg=buffer_deg)
    elif bbox_wgs84 is not None:
        tiles = get_required_tile_indices(bbox_wgs84)
    else:
        return None
    if not tiles:
        return None

    entries: List[Tuple[int, int, str, str]] = []
    https_urls: List[str] = []
    for lat_f, lon_f in tiles:
        tid, url = get_copernicus_tile_id(lat_f, lon_f)
        entries.append((int(math.floor(lat_f)), int(math.floor(lon_f)), tid, f"/vsicurl/{url}"))
        https_urls.append(url)

    active_entries = list(entries)
    if verify_urls:
        try:
            from river_analysis._stac_ingest import get_stac_http_session

            http = get_stac_http_session()

            def _head_ok(item: Tuple[Tuple[int, int, str, str], str]) -> Optional[Tuple[int, int, str, str]]:
                entry, url = item
                try:
                    r = http.head(url, timeout=6)
                    if r.status_code == 200:
                        return entry
                except Exception:
                    return None
                return None

            with ThreadPoolExecutor(max_workers=min(8, len(entries))) as pool:
                checked = list(pool.map(_head_ok, zip(entries, https_urls)))
            found = [c for c in checked if c is not None]
            if not found:
                return None
            active_entries = found
        except Exception:
            active_entries = list(entries)

    if out_vrt_path is None:
        key = hashlib.sha1("|".join(e[2] for e in active_entries).encode("utf-8")).hexdigest()[:12]
        out_vrt_path = f"/vsimem/copernicus_glo30_{key}.vrt"
    elif not out_vrt_path.startswith("/vsimem/"):
        os.makedirs(os.path.dirname(os.path.abspath(out_vrt_path)), exist_ok=True)

    active_vsi_urls = [e[3] for e in active_entries]
    if verify_urls:
        try:
            ds = gdal.BuildVRT(out_vrt_path, active_vsi_urls)
            if ds is not None:
                ds.FlushCache()
                ds = None
                return out_vrt_path
        except Exception as exc:
            _log(f"gdal.BuildVRT failed for vsicurl tiles, falling back to VRT XML: {exc}", level="WARNING")

    vrt_xml = _build_copernicus_vrt_xml(active_entries)
    if out_vrt_path.startswith("/vsimem/"):
        gdal.FileFromMemBuffer(out_vrt_path, vrt_xml.encode("utf-8"))
    else:
        with open(out_vrt_path, "w", encoding="utf-8") as f:
            f.write(vrt_xml)
    return out_vrt_path


def _resolve_dem_input(
    dem_path: Optional[str],
    guide_line: Optional[Union[LineString, MultiLineString]],
    proj_crs: str,
) -> Optional[str]:
    if not dem_path:
        return None
    s = str(dem_path).strip()
    if s.lower() == "auto_vsicurl":
        if guide_line is None or guide_line.is_empty:
            return None
        tf = pyproj.Transformer.from_crs(proj_crs, "EPSG:4326", always_xy=True).transform
        guide_wgs = transform(tf, guide_line)
        return build_copernicus_vsicurl_vrt(guide_line_wgs84=guide_wgs)
    if is_virtual_or_remote_dem(s):
        if "/vsicurl/" in s.lower() or s.lower().endswith(".vrt"):
            _configure_vsicurl()
        return s
    return None


def fetch_or_load_dem(
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
    guide_line_wgs84: Optional[Union[LineString, MultiLineString]] = None,
    target_crs: str = "EPSG:4326",
    cache_dir: Optional[str] = None,
    local_dem_path: Optional[str] = None,
    prefer_cloud: bool = True,
) -> Optional[str]:
    """Retrieves Copernicus GLO-30 tiles or falls back to `local_dem_path`."""
    if cache_dir is None:
        cache_dir = os.path.join(os.getcwd(), "data", "dem")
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

    if len(tile_files) == 1 and (not target_crs or str(target_crs).upper() == "EPSG:4326"):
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
            xRes=30.0 if "4326" not in str(target_crs) else None,
            yRes=30.0 if "4326" not in str(target_crs) else None,
            resampleAlg=gdal.GRA_Bilinear,
            format="GTiff",
            creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES"],
        )
        ds = gdal.Warp(mosaic_path, tile_files, options=warp_opts)
        ds = None
        return mosaic_path
    except Exception:
        return tile_files[0] if tile_files else None


def _read_dem_window_with_retry(
    dem_ds: Any,
    xoff: int,
    yoff: int,
    xsize: int,
    ysize: int,
    *,
    dem_path: Optional[str] = None,
    max_attempts: int = 4,
    base_delay_s: float = 2.0,
) -> Tuple[Optional[np.ndarray], Any]:
    """Read a DEM raster window with exponential-backoff retry and fresh dataset reopen on I/O errors."""
    attempts = max(1, int(max_attempts))
    reopen_path = dem_path
    if not reopen_path and hasattr(dem_ds, "GetDescription"):
        try:
            desc = dem_ds.GetDescription()
            if desc:
                reopen_path = str(desc)
        except Exception:
            reopen_path = None

    cur_ds = dem_ds
    last_exc: Optional[BaseException] = None
    for attempt in range(attempts):
        try:
            arr = cur_ds.GetRasterBand(1).ReadAsArray(xoff, yoff, xsize, ysize)
            if arr is not None:
                return arr, cur_ds
            last_exc = RuntimeError(f"GDAL ReadAsArray returned None for window ({xoff},{yoff},{xsize},{ysize})")
        except Exception as exc:
            last_exc = exc

        if attempt >= attempts - 1:
            break

        delay = float(base_delay_s) * (2 ** attempt)
        _log(
            f"Transient DEM window read error (attempt {attempt + 1}/{attempts}, retry in {delay:.1f}s): {last_exc}",
            "WARNING",
        )
        time.sleep(delay)
        try:
            gdal.VSICurlClearCache()
        except Exception:
            pass
        if reopen_path:
            try:
                _configure_vsicurl()
                fresh_ds = gdal.Open(reopen_path)
                if fresh_ds is not None:
                    cur_ds = fresh_ds
            except Exception as reopen_exc:
                _log(f"DEM dataset reopen warning ({reopen_path}): {reopen_exc}", "WARNING")

    if last_exc is not None:
        raise last_exc
    return None, cur_ds


class _CachedDEMSampler:
    def __init__(
        self,
        dem_ds: Any,
        block_size: int = 512,
        max_blocks: int = 64,
        *,
        dem_path: Optional[str] = None,
        max_attempts: int = 4,
        base_delay_s: float = 2.0,
    ):
        self.dem_ds = dem_ds
        self.dem_path = dem_path
        self.max_attempts = max_attempts
        self.base_delay_s = base_delay_s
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
            arr, new_ds = _read_dem_window_with_retry(
                self.dem_ds,
                x0,
                y0,
                w,
                h,
                dem_path=self.dem_path,
                max_attempts=self.max_attempts,
                base_delay_s=self.base_delay_s,
            )
            if new_ds is not self.dem_ds:
                self.dem_ds = new_ds
                self.rb = new_ds.GetRasterBand(1)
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
    dem_crs = pyproj.CRS.from_wkt(dem_proj)
    src_crs = pyproj.CRS.from_user_input(source_crs_str)
    if dem_crs == src_crs:
        return None, None
    t_fwd = pyproj.Transformer.from_crs(src_crs, dem_crs, always_xy=True).transform
    t_inv = pyproj.Transformer.from_crs(dem_crs, src_crs, always_xy=True).transform
    return t_fwd, t_inv


def extract_riverbed_profile(
    guide_line: Union[LineString, MultiLineString],
    dem_ds: Any,
    sample_interval_m: float = 50.0,
    proj_to_dem: Optional[Callable] = None,
    smoothing_window: int = 11,
    *,
    dem_path: Optional[str] = None,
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

    sampler = _CachedDEMSampler(dem_ds, dem_path=dem_path)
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
    channel_width_m: Optional[Union[float, Callable[[float], float]]] = None,
    config: Optional[Any] = None,
    width_adaptive: bool = True,
) -> Dict[str, Any]:
    """
    Width-adaptive valley confinement classifier with NoData/NaN protection.
    When `channel_width_m` or `config` is supplied (and `width_adaptive=True`),
    flank probes are placed outside the active channel (`0.5 * W + 200 m`) so wide
    braided/gorge reaches never sample open water as valley flank.
    """
    eff_dem_path = _resolve_dem_input(dem_path, guide_line, proj_crs)
    if not eff_dem_path:
        return {
            "regime": "Alluvial_Plain",
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "is_mountain_gorge": False,
            "recommended_closing_m": 800.0,
        }

    if isinstance(guide_line, MultiLineString):
        guide_line = LineString([pt for part in guide_line.geoms for pt in part.coords])

    _configure_vsicurl()
    dem_ds = gdal.Open(eff_dem_path)
    try:
        proj_to_dem, _ = get_srs_transformer(proj_crs, dem_ds)
        eff_interval_m = max(sample_interval_m, guide_line.length / 500.0)
        stations, coords_proj, z_talweg = extract_riverbed_profile(
            guide_line, dem_ds, eff_interval_m, proj_to_dem, dem_path=eff_dem_path
        )
        if len(stations) < 2:
            return {
                "regime": "Alluvial_Plain",
                "mean_relief_m": 0.0,
                "max_relief_m": 0.0,
                "is_mountain_gorge": False,
                "recommended_closing_m": 800.0,
            }

        sampler = _CachedDEMSampler(dem_ds, dem_path=eff_dem_path)
        reliefs: List[float] = []
        raw_station_relief = np.zeros(len(stations), dtype=np.float64)
        for i in range(len(stations)):
            x, y = coords_proj[i]
            i0 = max(0, i - 1)
            i1 = min(len(stations) - 1, i + 1)
            dx = coords_proj[i1, 0] - coords_proj[i0, 0]
            dy = coords_proj[i1, 1] - coords_proj[i0, 1]
            norm = math.hypot(dx, dy)
            if norm < 1e-3:
                continue
            nx, ny = -dy / norm, dx / norm
            z_river = z_talweg[i]
            stn_m = float(stations[i])

            local_offset = float(lateral_offset_m)
            if width_adaptive:
                if callable(channel_width_m):
                    local_offset = max(local_offset, 0.5 * float(channel_width_m(stn_m)) + 200.0)
                elif channel_width_m is not None:
                    local_offset = max(local_offset, 0.5 * float(channel_width_m) + 200.0)
                elif config is not None and hasattr(config, "get_regime_at_station"):
                    reg = config.get_regime_at_station(stn_m)
                    local_offset = max(local_offset, min(float(reg.corridor_half_width_m), 0.5 * float(reg.bridge_width_m) + 300.0))

            probe_offsets = (local_offset, local_offset + 350.0) if width_adaptive else (local_offset,)
            stn_sides: List[float] = []
            for side in (-1.0, 1.0):
                side_vals: List[float] = []
                for off_m in probe_offsets:
                    lx = x + side * nx * off_m
                    ly = y + side * ny * off_m
                    dlx, dly = proj_to_dem(lx, ly) if proj_to_dem else (lx, ly)
                    z_flank = sampler.sample_xy(dlx, dly)
                    if math.isfinite(z_flank):
                        side_vals.append(max(0.0, float(z_flank) - float(z_river)))
                if side_vals:
                    s_max = max(side_vals)
                    reliefs.append(s_max)
                    stn_sides.append(s_max)
            if stn_sides:
                raw_station_relief[i] = max(stn_sides)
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

    r_win = min(len(raw_station_relief), 5)
    if r_win >= 3 and r_win % 2 == 0:
        r_win -= 1
    smooth_relief = (
        median_filter(raw_station_relief, size=r_win, mode="nearest")
        if r_win >= 3
        else raw_station_relief
    )

    return {
        "regime": regime,
        "mean_relief_m": round(mean_relief, 1),
        "max_relief_m": round(max_relief, 1),
        "is_mountain_gorge": is_gorge,
        "recommended_closing_m": rec_closing,
        "stations_m": [round(float(s), 2) for s in stations],
        "station_relief_m": [round(float(v), 2) for v in smooth_relief],
        "local_gorge_mask": [bool(float(v) >= 50.0) for v in smooth_relief],
    }


def build_local_gorge_lookup(
    regime_info: Optional[Dict[str, Any]],
    relief_threshold_m: float = 50.0,
) -> Optional[Callable[[float], bool]]:
    """Build a station-indexed local gorge predicate from `detect_valley_confinement` output."""
    if not isinstance(regime_info, dict):
        return None
    stns = regime_info.get("stations_m")
    rels = regime_info.get("station_relief_m")
    if not stns or not rels or len(stns) != len(rels):
        fallback = bool(regime_info.get("is_mountain_gorge", False))
        return lambda _s_m: fallback
    s_arr = np.asarray(stns, dtype=np.float64)
    r_arr = np.asarray(rels, dtype=np.float64)
    order = np.argsort(s_arr)
    s_arr = s_arr[order]
    r_arr = r_arr[order]
    thr = float(relief_threshold_m)

    def _is_gorge_at(s_m: float) -> bool:
        val = float(np.interp(float(s_m), s_arr, r_arr))
        return val >= thr

    return _is_gorge_at


def compute_flow_conditioned_hand(
    sub_dem: np.ndarray,
    drain_mask: np.ndarray,
    z_drain: np.ndarray,
    res_x_m: float = 30.0,
    res_y_m: float = 30.0,
    valid_mask: Optional[np.ndarray] = None,
    ridge_penalty: float = 5.0,
) -> np.ndarray:
    """
    Flow/stream-conditioned Height Above Nearest Drainage (HAND) normalization.

    Builds a directed 8-neighbor upstream traversal graph from drainage seeds
    (`drain_mask`), assigning low traversal cost along downhill drainage paths
    (`z_nbr >= z_cur`) and high divide-crossing penalty (`ridge_penalty * |dz|`)
    when climbing across a ridge crest, solved via C-speed `csgraph.dijkstra`.
    """
    dem = np.asarray(sub_dem, dtype=np.float64)
    h, w = dem.shape
    if valid_mask is None:
        valid = np.isfinite(dem) & (dem > -1000.0)
    else:
        valid = np.asarray(valid_mask, dtype=bool) & np.isfinite(dem) & (dem > -1000.0)

    d_mask = np.asarray(drain_mask, dtype=bool) & valid
    hand = np.full((h, w), np.nan, dtype=np.float32)
    if not np.any(valid) or not np.any(d_mask):
        return hand

    z_seed = np.asarray(z_drain, dtype=np.float64)
    n_cells = h * w
    idx_grid = np.arange(n_cells, dtype=np.int32).reshape(h, w)
    dx_m = abs(float(res_x_m)) if abs(float(res_x_m)) > 0 else 30.0
    dy_m = abs(float(res_y_m)) if abs(float(res_y_m)) > 0 else 30.0
    diag_m = math.hypot(dx_m, dy_m)

    rows_l: List[np.ndarray] = []
    cols_l: List[np.ndarray] = []
    wts_l: List[np.ndarray] = []

    nbr_specs = (
        (-1, 0, dy_m), (1, 0, dy_m), (0, -1, dx_m), (0, 1, dx_m),
        (-1, -1, diag_m), (-1, 1, diag_m), (1, -1, diag_m), (1, 1, diag_m),
    )
    for dr, dc, step_m in nbr_specs:
        r0, r1 = max(0, -dr), min(h, h - dr)
        c0, c1 = max(0, -dc), min(w, w - dc)
        v_ok = valid[r0:r1, c0:c1] & valid[r0 + dr : r1 + dr, c0 + dc : c1 + dc]
        if not np.any(v_ok):
            continue
        u = idx_grid[r0:r1, c0:c1][v_ok]
        v = idx_grid[r0 + dr : r1 + dr, c0 + dc : c1 + dc][v_ok]
        zu = dem[r0:r1, c0:c1][v_ok]
        zv = dem[r0 + dr : r1 + dr, c0 + dc : c1 + dc][v_ok]
        dz = zv - zu
        eps_dist = 1e-5 * step_m
        # Uphill from drainage u -> v means v flows downhill into u (natural basin);
        # Downhill u -> v means crossing over a topographic divide (penalized).
        wt = np.where(dz >= 0.0, dz + eps_dist, float(ridge_penalty) * (-dz) + eps_dist)
        rows_l.append(u)
        cols_l.append(v)
        wts_l.append(wt)

    if not rows_l:
        z_ref = float(np.nanmedian(z_seed[d_mask]))
        hand[valid] = np.maximum(0.0, dem[valid] - z_ref).astype(np.float32)
        return hand

    graph = csr_matrix(
        (np.concatenate(wts_l), (np.concatenate(rows_l), np.concatenate(cols_l))),
        shape=(n_cells, n_cells),
    )
    drain_indices = idx_grid[d_mask]
    dist_arr, _, sources = dijkstra(
        graph,
        directed=True,
        indices=drain_indices,
        return_predecessors=True,
        min_only=True,
    )

    src_flat = sources.ravel()
    dist_grid = dist_arr.reshape(h, w)
    reached = (src_flat >= 0).reshape(h, w) & valid
    z_seed_flat = z_seed.ravel()

    z_ref_grid = np.full((h, w), np.nan, dtype=np.float64)
    z_ref_grid[reached] = z_seed_flat[src_flat[reached.ravel()]]

    # Fallback ONLY for isolated valid pixels disconnected by NoData islands
    unreached = valid & (~reached)
    if np.any(unreached):
        d_rc = np.argwhere(d_mask)
        u_rc = np.argwhere(unreached)
        tree = cKDTree(d_rc)
        _, nn = tree.query(u_rc)
        z_ref_grid[unreached] = z_seed[d_rc[nn, 0], d_rc[nn, 1]]
        dist_grid[unreached] = 0.0

    # Combine raw elevation above drainage with ridge-crossing geodesic barrier cost so
    # low side-valleys behind a mountain divide inherit the ridge barrier height.
    hand_val = np.maximum(0.0, np.where(reached, np.maximum(dem - z_ref_grid, dist_grid), dem - z_ref_grid))
    hand[valid] = hand_val[valid].astype(np.float32)
    return hand


def _rasterize_polys_mask(
    geoms: Sequence[BaseGeometry],
    sub_gt: Tuple[float, ...],
    cols: int,
    rows: int,
    proj_wkt: str,
    geom_to_dem: Optional[Callable] = None,
) -> np.ndarray:
    mask = np.zeros((rows, cols), dtype=bool)
    if not geoms:
        return mask
    mem_ogr = (ogr.GetDriverByName("Memory") or ogr.GetDriverByName("MEM")).CreateDataSource("")
    srs = osr.SpatialReference()
    if proj_wkt:
        srs.ImportFromWkt(proj_wkt)
    lyr = mem_ogr.CreateLayer("drain", srs=srs if proj_wkt else None, geom_type=ogr.wkbPolygon)
    for g in geoms:
        if g is None or g.is_empty:
            continue
        gd = transform(geom_to_dem, g) if geom_to_dem else g
        feat = ogr.Feature(lyr.GetLayerDefn())
        feat.SetGeometry(ogr.CreateGeometryFromWkb(gd.wkb))
        lyr.CreateFeature(feat)
    if lyr.GetFeatureCount() == 0:
        return mask
    ras_ds = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
    ras_ds.SetGeoTransform(sub_gt)
    if proj_wkt:
        ras_ds.SetProjection(proj_wkt)
    ras_ds.GetRasterBand(1).Fill(0)
    gdal.RasterizeLayer(ras_ds, [1], lyr, burn_values=[1])
    mask = ras_ds.GetRasterBand(1).ReadAsArray() > 0
    ras_ds = None
    mem_ogr = None
    return mask


def _iter_polygonal_parts(geom: Optional[BaseGeometry]) -> List[Polygon]:
    """Extract valid non-empty Polygon parts from any Shapely geometry."""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom] if geom.area > 0.0 else []
    if isinstance(geom, (MultiPolygon,)) or hasattr(geom, "geoms"):
        parts: List[Polygon] = []
        for sub in geom.geoms:
            parts.extend(_iter_polygonal_parts(sub))
        return parts
    return []


def _repair_polygon_geom(geom: Optional[BaseGeometry]) -> List[Polygon]:
    """Repair invalid/self-touching polygon geometry via make_valid + buffer(0)."""
    if geom is None or geom.is_empty:
        return []
    cand = geom
    if not cand.is_valid:
        make_valid_fn = getattr(shapely, "make_valid", None)
        if callable(make_valid_fn):
            try:
                cand = make_valid_fn(cand)
            except Exception:
                cand = cand.buffer(0)
        else:
            cand = cand.buffer(0)
    parts: List[Polygon] = []
    for pg in _iter_polygonal_parts(cand):
        if not pg.is_valid:
            try:
                pg = pg.buffer(0)
            except Exception:
                continue
        for sub in _iter_polygonal_parts(pg):
            if sub.is_valid and sub.area > 0.0:
                parts.append(sub)
    return parts


def _safe_union_polygons(geoms: Sequence[BaseGeometry]) -> Optional[BaseGeometry]:
    """Safely union polygonal geometries with make_valid and precision-grid fallback."""
    cleaned: List[Polygon] = []
    for g in geoms:
        cleaned.extend(_repair_polygon_geom(g))
    if not cleaned:
        return None
    if len(cleaned) == 1:
        return cleaned[0]

    try:
        merged = unary_union(cleaned)
        if merged is not None and not merged.is_empty:
            if merged.is_valid:
                return merged
            repaired = _repair_polygon_geom(merged)
            return unary_union(repaired) if len(repaired) > 1 else (repaired[0] if repaired else None)
    except Exception as exc:
        _log(f"unary_union failed ({exc}); retrying with precision grid + iterative repair", "WARNING")

    set_prec_fn = getattr(shapely, "set_precision", None)
    for grid_size in (0.01, 0.1):
        if callable(set_prec_fn):
            try:
                snapped = []
                for g in cleaned:
                    sg = set_prec_fn(g, grid_size)
                    snapped.extend(_repair_polygon_geom(sg))
                if snapped:
                    merged = unary_union(snapped)
                    if merged is not None and not merged.is_empty:
                        return merged if merged.is_valid else merged.buffer(0)
            except Exception:
                continue

    acc: Optional[BaseGeometry] = None
    for g in cleaned:
        try:
            acc = g if acc is None else acc.union(g)
        except Exception:
            if callable(set_prec_fn) and acc is not None:
                try:
                    acc = set_prec_fn(acc, 0.1).union(set_prec_fn(g, 0.1))
                except Exception:
                    continue
    if acc is not None and not acc.is_empty and not acc.is_valid:
        repaired = _repair_polygon_geom(acc)
        return MultiPolygon(repaired) if len(repaired) > 1 else (repaired[0] if repaired else None)
    return acc


def build_topographic_barrier_polygon(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    corridor_bbox_proj: Optional[Union[box, Tuple[float, float, float, float]]] = None,
    proj_crs: str = "EPSG:3857",
    barrier_relief_m: float = 30.0,
    min_barrier_area_m2: float = 2500.0,
    relief_mode: str = "hand",
    corridor_half_width_m: Optional[Union[float, Callable[[float], float]]] = None,
    water_polys: Optional[Sequence[BaseGeometry]] = None,
    target_hand_res_m: float = 90.0,
    barrier_cache_dir: Optional[str] = None,
) -> Optional[Union[Polygon, MultiPolygon]]:
    """
    Constructs 2D Topographic Barrier Polygon where local relief >= `barrier_relief_m`.

    Supports:
      - `relief_mode="hand"` (default): hydrological flow/stream-conditioned HAND
        normalization preventing cross-divide elevation bleed.
      - `relief_mode="euclidean"`: legacy nearest-station cKDTree difference.
      - `target_hand_res_m`: automatic coarse resolution downsampling on large grids
        for faster HAND ridge extraction without altering valley-wall boundaries.
      - `barrier_cache_dir`: optional persistent static cache keyed by DEM path, guide
        geometry, relief parameters, and corridor width profile across multi-year runs.
    """
    eff_dem_path = _resolve_dem_input(dem_path, guide_line, proj_crs)
    if not eff_dem_path:
        return None
    if isinstance(guide_line, MultiLineString):
        coords = [pt for part in guide_line.geoms for pt in part.coords]
        guide_line = LineString(coords)

    eff_mode = str(relief_mode or "hand").strip().lower()

    cache_file: Optional[str] = None
    if barrier_cache_dir and corridor_bbox_proj is None and str(barrier_cache_dir).strip():
        try:
            os.makedirs(barrier_cache_dir, exist_ok=True)
            h = hashlib.sha256()
            dem_id = eff_dem_path if is_virtual_or_remote_dem(eff_dem_path) and str(eff_dem_path).startswith(("/vsi", "http")) else os.path.abspath(eff_dem_path)
            h.update(str(dem_id).encode("utf-8"))
            h.update(guide_line.wkb)
            h.update(str(proj_crs).encode("utf-8"))
            h.update(f"{float(barrier_relief_m):.2f}|{eff_mode}|{float(target_hand_res_m):.1f}|{float(min_barrier_area_m2):.1f}".encode("utf-8"))
            if callable(corridor_half_width_m):
                hw_sig = "|".join(f"{float(corridor_half_width_m(guide_line.length * k / 10.0)):.1f}" for k in range(11))
            elif corridor_half_width_m is not None:
                hw_sig = f"{float(corridor_half_width_m):.1f}"
            else:
                hw_sig = "default"
            h.update(hw_sig.encode("utf-8"))
            cache_file = os.path.join(barrier_cache_dir, f"dem_barrier_{h.hexdigest()[:16]}.wkb")
            if os.path.isfile(cache_file):
                with open(cache_file, "rb") as cf:
                    wkb_bytes = cf.read()
                return shp_wkb.loads(wkb_bytes) if wkb_bytes else None
        except Exception as cache_err:
            _log(f"DEM barrier cache lookup skipped ({cache_err})", level="WARNING")
            cache_file = None

    if callable(corridor_half_width_m):
        pad_m = max(3500.0, float(corridor_half_width_m(0.5 * guide_line.length)) + 1000.0)
    elif corridor_half_width_m is not None:
        pad_m = max(3500.0, float(corridor_half_width_m) + 1000.0)
    else:
        pad_m = 4000.0

    # When building a static multi-year cached barrier, omit year-specific water_polys
    # (caller carves year-specific water channels out afterward).
    active_water = None if cache_file is not None else water_polys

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
            chunk_pad = max(3500.0, float(corridor_half_width_m(0.5 * (start_m + end_m))) + 1000.0) if callable(corridor_half_width_m) else pad_m
            chunk_box = chunk_line.buffer(chunk_pad).bounds
            b_chunk = build_topographic_barrier_polygon(
                guide_line=chunk_line,
                dem_path=eff_dem_path,
                corridor_bbox_proj=chunk_box,
                proj_crs=proj_crs,
                barrier_relief_m=barrier_relief_m,
                min_barrier_area_m2=min_barrier_area_m2,
                relief_mode=relief_mode,
                corridor_half_width_m=chunk_pad - 1000.0,
                water_polys=active_water,
                target_hand_res_m=target_hand_res_m,
                barrier_cache_dir=None,
            )
            if b_chunk is not None and not b_chunk.is_empty:
                barriers.append(b_chunk)
        result_barrier = _safe_union_polygons(barriers) if barriers else None
        if cache_file is not None:
            _atomic_write_barrier_cache(cache_file, result_barrier)
        return result_barrier

    if corridor_bbox_proj is None:
        minx, miny, maxx, maxy = guide_line.buffer(pad_m).bounds
    elif hasattr(corridor_bbox_proj, "bounds"):
        minx, miny, maxx, maxy = corridor_bbox_proj.bounds
    else:
        minx, miny, maxx, maxy = corridor_bbox_proj

    _configure_vsicurl()
    dem_ds = gdal.Open(eff_dem_path)
    try:
        gt = dem_ds.GetGeoTransform()
        dem_proj_wkt = dem_ds.GetProjection()
        x_size, y_size = dem_ds.RasterXSize, dem_ds.RasterYSize
        nodata_val = dem_ds.GetRasterBand(1).GetNoDataValue()
        proj_to_dem, dem_to_proj = get_srs_transformer(proj_crs, dem_ds)
        stations, coords_proj, z_talweg = extract_riverbed_profile(
            guide_line=guide_line, dem_ds=dem_ds, sample_interval_m=50.0, proj_to_dem=proj_to_dem, dem_path=eff_dem_path
        )
        if len(stations) < 2:
            return None

        if proj_to_dem:
            c_pts = [
                proj_to_dem(minx, miny),
                proj_to_dem(minx, maxy),
                proj_to_dem(maxx, miny),
                proj_to_dem(maxx, maxy),
            ]
            w_minx = min(p[0] for p in c_pts)
            w_maxx = max(p[0] for p in c_pts)
            w_miny = min(p[1] for p in c_pts)
            w_maxy = max(p[1] for p in c_pts)
        else:
            w_minx, w_miny, w_maxx, w_maxy = minx, miny, maxx, maxy

        px0 = max(0, int((w_minx - gt[0]) / gt[1]))
        px1 = min(x_size, int((w_maxx - gt[0]) / gt[1]) + 1)
        py0 = max(0, int((w_maxy - gt[3]) / gt[5]))
        py1 = min(y_size, int((w_miny - gt[3]) / gt[5]) + 1)
        if px1 <= px0 or py1 <= py0:
            return None

        sub_dem, dem_ds = _read_dem_window_with_retry(
            dem_ds, px0, py0, px1 - px0, py1 - py0, dem_path=eff_dem_path
        )
        if sub_dem is None:
            return None
        sub_dem = sub_dem.astype(np.float64)
    finally:
        dem_ds = None

    valid_dem = np.isfinite(sub_dem) & (sub_dem > -1000.0)
    if nodata_val is not None and math.isfinite(float(nodata_val)):
        valid_dem &= (sub_dem != float(nodata_val))
    sub_dem[~valid_dem] = np.nan
    if not np.any(valid_dem):
        return None

    sub_gt = (gt[0] + px0 * gt[1], gt[1], gt[2], gt[3] + py0 * gt[5], gt[4], gt[5])
    rows_n, cols_n = sub_dem.shape
    grid_x = sub_gt[0] + (np.arange(cols_n) + 0.5) * sub_gt[1]
    grid_y = sub_gt[3] + (np.arange(rows_n) + 0.5) * sub_gt[5]
    mesh_dx, mesh_dy = np.meshgrid(grid_x, grid_y)
    mesh_x, mesh_y = dem_to_proj(mesh_dx, mesh_dy) if dem_to_proj else (mesh_dx, mesh_dy)

    tree = cKDTree(coords_proj)
    _, nearest_idx = tree.query(np.c_[mesh_x.ravel(), mesh_y.ravel()])
    z_river_surface = z_talweg[nearest_idx].reshape(sub_dem.shape)

    # Flat-plain fast-skip: when maximum elevation above local riverbed stays well below
    # barrier_relief_m across the whole window, skip graph routing completely.
    max_raw_relief = float(np.nanmax(np.where(valid_dem, sub_dem - z_river_surface, -1e9)))
    if max_raw_relief < 0.75 * float(barrier_relief_m):
        if cache_file is not None:
            try:
                tmp_c = f"{cache_file}.tmp.{os.getpid()}"
                with open(tmp_c, "wb") as cf:
                    cf.write(b"")
                os.replace(tmp_c, cache_file)
            except Exception:
                pass
        return None

    if eff_mode == "hand":
        drain_mask = np.zeros(sub_dem.shape, dtype=bool)
        for cx, cy in coords_proj:
            dx_c, dy_c = proj_to_dem(float(cx), float(cy)) if proj_to_dem else (float(cx), float(cy))
            px_c = int((dx_c - sub_gt[0]) / sub_gt[1])
            py_c = int((dy_c - sub_gt[3]) / sub_gt[5])
            if 0 <= px_c < cols_n and 0 <= py_c < rows_n:
                drain_mask[py_c, px_c] = True

        if active_water:
            chunk_box = box(minx, miny, maxx, maxy)
            local_water = [wp for wp in active_water if wp is not None and not wp.is_empty and wp.intersects(chunk_box)]
            if local_water:
                w_mask = _rasterize_polys_mask(local_water, sub_gt, cols_n, rows_n, dem_proj_wkt, geom_to_dem=proj_to_dem)
                drain_mask |= w_mask

        # Estimate metric pixel size in DEM coordinates (handle degree-based GLO-30 DEMs)
        dem_is_deg = abs(float(sub_gt[1])) < 0.01
        if dem_is_deg:
            mid_lat = float(np.nanmedian(mesh_dy))
            res_x_m = abs(float(sub_gt[1])) * 111320.0 * max(0.1, math.cos(math.radians(mid_lat)))
            res_y_m = abs(float(sub_gt[5])) * 110540.0
        else:
            res_x_m = abs(float(sub_gt[1]))
            res_y_m = abs(float(sub_gt[5]))

        # Coarse-grid downsampling on large corridors for fast HAND barrier routing
        work_dem = sub_dem
        work_drain = drain_mask
        work_z_riv = z_river_surface
        work_valid = valid_dem
        work_gt = sub_gt
        work_rows, work_cols = rows_n, cols_n
        work_rx, work_ry = res_x_m, res_y_m
        if (rows_n * cols_n) > 150_000 and float(target_hand_res_m) > max(res_x_m, res_y_m) * 1.4:
            ds = max(1, min(4, int(round(float(target_hand_res_m) / max(1.0, min(res_x_m, res_y_m))))))
            if ds > 1 and (rows_n // ds) >= 10 and (cols_n // ds) >= 10:
                rh = (rows_n // ds) * ds
                cw = (cols_n // ds) * ds
                bh, bw = rows_n // ds, cols_n // ds
                v_blk = valid_dem[:rh, :cw].reshape(bh, ds, bw, ds)
                work_valid = np.any(v_blk, axis=(1, 3))
                d_blk = np.where(v_blk, sub_dem[:rh, :cw].reshape(bh, ds, bw, ds), 0.0)
                cnt = np.maximum(1, np.sum(v_blk, axis=(1, 3)))
                work_dem = np.where(work_valid, np.sum(d_blk, axis=(1, 3)) / cnt, np.nan)
                z_blk = z_river_surface[:rh, :cw].reshape(bh, ds, bw, ds)
                work_z_riv = np.nanmean(z_blk, axis=(1, 3))
                work_drain = np.any(drain_mask[:rh, :cw].reshape(bh, ds, bw, ds), axis=(1, 3)) & work_valid
                work_gt = (sub_gt[0], sub_gt[1] * ds, sub_gt[2], sub_gt[3], sub_gt[4], sub_gt[5] * ds)
                work_rows, work_cols = bh, bw
                work_rx = res_x_m * ds
                work_ry = res_y_m * ds

        rel_relief = compute_flow_conditioned_hand(
            sub_dem=work_dem,
            drain_mask=work_drain,
            z_drain=work_z_riv,
            res_x_m=work_rx,
            res_y_m=work_ry,
            valid_mask=work_valid,
        )
        barrier_mask = (np.isfinite(rel_relief) & (rel_relief >= float(barrier_relief_m))).astype(np.uint8)
        out_gt, out_rows, out_cols = work_gt, work_rows, work_cols
    else:
        barrier_mask = (valid_dem & ((sub_dem - z_river_surface) >= float(barrier_relief_m))).astype(np.uint8)
        out_gt, out_rows, out_cols = sub_gt, rows_n, cols_n

    if np.sum(barrier_mask) == 0:
        if cache_file is not None:
            try:
                tmp_c = f"{cache_file}.tmp.{os.getpid()}"
                with open(tmp_c, "wb") as cf:
                    cf.write(b"")
                os.replace(tmp_c, cache_file)
            except Exception:
                pass
        return None

    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", out_cols, out_rows, 1, gdal.GDT_Byte)
    mask_ds.SetGeoTransform(out_gt)
    mask_ds.GetRasterBand(1).WriteArray(barrier_mask)

    ogr_ds = ogr.GetDriverByName("Memory").CreateDataSource("")
    ogr_lyr = ogr_ds.CreateLayer("barrier", None, ogr.wkbPolygon)
    ogr_lyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
    gdal.Polygonize(mask_ds.GetRasterBand(1), mask_ds.GetRasterBand(1), ogr_lyr, 0)

    barrier_geoms = []
    for feat in ogr_lyr:
        if feat.GetField("val") != 1:
            continue
        gref = feat.GetGeometryRef()
        if gref is not None:
            p_dem = wkt.loads(gref.ExportToWkt())
            p_proj = transform(dem_to_proj, p_dem) if dem_to_proj else p_dem
            if p_proj.area >= min_barrier_area_m2:
                barrier_geoms.append(p_proj)
    mask_ds = None
    ogr_ds = None
    result_poly = _safe_union_polygons(barrier_geoms) if barrier_geoms else None
    if cache_file is not None:
        _atomic_write_barrier_cache(cache_file, result_poly)
    return result_poly


def _atomic_write_barrier_cache(cache_file: str, geom: Optional[BaseGeometry]) -> None:
    """Atomically write a WKB barrier cache file, tolerating sibling worker races on Windows."""
    tmp_c = f"{cache_file}.tmp.{os.getpid()}"
    try:
        with open(tmp_c, "wb") as cf:
            cf.write(geom.wkb if geom is not None and not geom.is_empty else b"")
        os.replace(tmp_c, cache_file)
    except (PermissionError, FileExistsError) as write_err:
        if os.path.isfile(cache_file) and os.path.getsize(cache_file) > 0:
            return
        _log(f"DEM barrier cache write failed ({write_err})", level="WARNING")
    except Exception as write_err:
        _log(f"DEM barrier cache write failed ({write_err})", level="WARNING")
    finally:
        if os.path.exists(tmp_c):
            try:
                os.remove(tmp_c)
            except OSError:
                pass
