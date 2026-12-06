# -*- coding: utf-8 -*-
"""
scripts/gee_river_exporter.py

Option B: Automated Headless Google Earth Engine (GEE) River Input Exporter.
Supports declarative river configurations (`--config rivers/<river_id>/config.yaml`),
multi-year extraction (`--years 2020 2022`), automatic continuous N-tile corridor
generation, 2048x2048 sub-tile spatial chunking with 128 px overlap (to stay under
GEE's 32 MB REST download limit), concurrent chunk assembly via rasterio/GDAL, and
asynchronous Drive/Cloud Storage batch export (`--async-export`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime
import io
import json
import math
import os
import shutil
import sys
import tempfile
import time
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import pyproj

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.utils_corridor import generate_corridor_tiles
from scripts.arcpy_engines.utils_config import RiverConfig, load_river_config
from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer

# Attempt Earth Engine import with graceful headless diagnostics
try:
    import ee  # type: ignore

    EE_AVAILABLE = True
except ImportError:
    ee = None  # type: ignore
    EE_AVAILABLE = False

CANONICAL_MASK_BANDS = (
    "MNDWI",
    "NDVI",
    "BSI",
    "water",
    "veg",
    "bare",
    "built",
    "dw_bare",
    "dw_label",
    "n_obs",
)
CANONICAL_DEM_BANDS = ("elev_m", "slope_deg", "hand_m")

REACHES_PRESET_V3 = [
    {"label": "gorge_test", "bbox": [78.34, 29.99, 78.68, 30.20]},
    {"label": "piedmont_test", "bbox": [78.06, 29.74, 78.42, 30.20]},
    {"label": "zamania_test", "bbox": [83.05, 25.25, 83.38, 25.62]},
    {"label": "patna_wide", "bbox": [84.82, 25.50, 85.30, 25.82]},
]


def log_msg(msg: str, level: str = "INFO") -> None:
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] [{level}] [GEE-Exporter] {msg}", flush=True)


def calculate_utm_crs_from_centroid(lon: float, lat: float) -> str:
    """Calculates local UTM EPSG string (e.g., EPSG:32645) via DynamicUTMTransformer."""
    _, epsg = DynamicUTMTransformer.get_zone_and_epsg(lon, lat)
    return f"EPSG:{epsg}"


def compute_season_window(
    year: int, season_start: str = "10-15", season_end: str = "11-30"
) -> Tuple[str, str]:
    """Computes ISO start and end date strings for a season window. Handles cross-year spans."""
    start_parts = [int(p) for p in season_start.split("-")]
    end_parts = [int(p) for p in season_end.split("-")]
    is_cross_year = (end_parts[0] < start_parts[0]) or (
        end_parts[0] == start_parts[0] and end_parts[1] < start_parts[1]
    )
    end_year = year + 1 if is_cross_year else year
    return f"{year}-{season_start}", f"{end_year}-{season_end}"


def plan_utm_subtile_chunks(
    bbox_wgs84: Sequence[float],
    export_crs: str,
    scale_m: float,
    max_chunk_px: int = 2048,
    overlap_px: int = 128,
    corridor_coords_wgs84: Optional[Sequence[Sequence[float]]] = None,
    corridor_half_width_m: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """
    Partitions a WGS84 AOI bounding box into snapped UTM sub-tiles of at most
    `max_chunk_px` x `max_chunk_px` pixels (default 2048x2048) with `overlap_px`
    (default 128 px) edge overlap along interior seams.
    When `corridor_coords_wgs84` is provided, skips sub-tiles that do not intersect
    the buffered centerline corridor (`corridor_half_width_m + 3500 m`), while
    preserving the full `target_utm_bounds` for rectangular GeoTIFF assembly.
    """
    if max_chunk_px <= 0:
        raise ValueError(f"max_chunk_px must be > 0, got {max_chunk_px}")
    if overlap_px < 0 or overlap_px >= max_chunk_px:
        raise ValueError(
            f"overlap_px ({overlap_px}) must satisfy 0 <= overlap_px < max_chunk_px ({max_chunk_px})"
        )
    if scale_m <= 0:
        raise ValueError(f"scale_m must be > 0, got {scale_m}")

    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    tf_fwd = pyproj.Transformer.from_crs("EPSG:4326", export_crs, always_xy=True).transform
    tf_inv = pyproj.Transformer.from_crs(export_crs, "EPSG:4326", always_xy=True).transform

    corridor_buf_utm = None
    if corridor_coords_wgs84 and len(corridor_coords_wgs84) >= 2:
        from shapely.geometry import LineString as _LS, box as _box

        utm_pts = [tf_fwd(float(c[0]), float(c[1])) for c in corridor_coords_wgs84]
        buf_dist = float(corridor_half_width_m if corridor_half_width_m is not None else 5000.0) + 3500.0
        corridor_buf_utm = _LS(utm_pts).buffer(buf_dist)

    corners_utm = [
        tf_fwd(min_lon, min_lat),
        tf_fwd(min_lon, max_lat),
        tf_fwd(max_lon, min_lat),
        tf_fwd(max_lon, max_lat),
    ]
    xs = [c[0] for c in corners_utm]
    ys = [c[1] for c in corners_utm]

    xmin = math.floor(min(xs) / scale_m) * scale_m
    ymin = math.floor(min(ys) / scale_m) * scale_m
    xmax = math.ceil(max(xs) / scale_m) * scale_m
    ymax = math.ceil(max(ys) / scale_m) * scale_m

    total_w = max(1, int(round((xmax - xmin) / scale_m)))
    total_h = max(1, int(round((ymax - ymin) / scale_m)))

    def _axis_slices(total_px: int) -> List[Tuple[int, int]]:
        if total_px <= max_chunk_px:
            return [(0, total_px)]
        stride = max_chunk_px - overlap_px
        slices: List[Tuple[int, int]] = []
        p0 = 0
        while p0 < total_px:
            p1 = min(total_px, p0 + max_chunk_px)
            slices.append((p0, p1))
            if p1 >= total_px:
                break
            p0 += stride
        return slices

    x_slices = _axis_slices(total_w)
    y_slices = _axis_slices(total_h)

    chunks: List[Dict[str, Any]] = []
    chunk_id = 0
    for r_idx, (py0, py1) in enumerate(y_slices):
        for c_idx, (px0, px1) in enumerate(x_slices):
            c_xmin = xmin + px0 * scale_m
            c_xmax = xmin + px1 * scale_m
            c_ymax = ymax - py0 * scale_m
            c_ymin = ymax - py1 * scale_m

            if corridor_buf_utm is not None:
                from shapely.geometry import box as _box
                if not corridor_buf_utm.intersects(_box(c_xmin, c_ymin, c_xmax, c_ymax)):
                    continue

            ll_pts = [
                tf_inv(c_xmin, c_ymin),
                tf_inv(c_xmin, c_ymax),
                tf_inv(c_xmax, c_ymin),
                tf_inv(c_xmax, c_ymax),
            ]
            w_min_lon = min(p[0] for p in ll_pts)
            w_max_lon = max(p[0] for p in ll_pts)
            w_min_lat = min(p[1] for p in ll_pts)
            w_max_lat = max(p[1] for p in ll_pts)

            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "row": r_idx,
                    "col": c_idx,
                    "px_bounds": (px0, py0, px1, py1),
                    "width_px": px1 - px0,
                    "height_px": py1 - py0,
                    "utm_bounds": (c_xmin, c_ymin, c_xmax, c_ymax),
                    "target_utm_bounds": (xmin, ymin, xmax, ymax),
                    "wgs84_bbox": [w_min_lon, w_min_lat, w_max_lon, w_max_lat],
                }
            )
            chunk_id += 1

    return chunks


def merge_geotiff_chunks(
    chunk_paths: Sequence[str],
    out_path: str,
    target_crs: str,
    target_bounds_utm: Tuple[float, float, float, float],
    scale_m: float,
    band_names: Optional[Sequence[str]] = None,
) -> str:
    """
    Merges downloaded GeoTIFF sub-tiles into a single snapped LZW-compressed GeoTIFF.
    Uses rasterio.merge when available and falls back cleanly to osgeo.gdal.
    """
    if not chunk_paths:
        raise ValueError("No chunk GeoTIFF paths supplied to merge_geotiff_chunks")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp_out = f"{out_path}.tmp_{os.getpid()}.tif"

    try:
        import rasterio  # type: ignore
        from rasterio.merge import merge as rio_merge  # type: ignore

        datasets = [rasterio.open(p) for p in chunk_paths]
        try:
            mosaic, out_transform = rio_merge(
                datasets,
                bounds=target_bounds_utm,
                res=(scale_m, scale_m),
                nodata=0,
            )
            meta = datasets[0].meta.copy()
            meta.update(
                driver="GTiff",
                height=mosaic.shape[1],
                width=mosaic.shape[2],
                transform=out_transform,
                crs=target_crs,
                nodata=0,
                compress="lzw",
                tiled=True,
                BIGTIFF="IF_SAFER",
            )
            with rasterio.open(tmp_out, "w", **meta) as dst:
                dst.write(mosaic)
                if band_names:
                    for b_i, b_name in enumerate(band_names[: mosaic.shape[0]], start=1):
                        dst.set_band_description(b_i, b_name)
        finally:
            for ds in datasets:
                ds.close()
        shutil.move(tmp_out, out_path)
        return out_path
    except ImportError:
        pass

    from osgeo import gdal

    gdal.UseExceptions()
    warp_opts = gdal.WarpOptions(
        format="GTiff",
        dstSRS=target_crs,
        outputBounds=list(target_bounds_utm),
        xRes=float(scale_m),
        yRes=float(scale_m),
        targetAlignedPixels=False,
        resampleAlg="near",
        creationOptions=["COMPRESS=LZW", "TILED=YES", "BIGTIFF=IF_SAFER"],
    )
    ds_out = gdal.Warp(tmp_out, list(chunk_paths), options=warp_opts)
    if ds_out is None:
        raise RuntimeError(f"gdal.Warp failed while merging {len(chunk_paths)} chunks into {out_path}")
    if band_names:
        for b_i, b_name in enumerate(band_names[: ds_out.RasterCount], start=1):
            ds_out.GetRasterBand(b_i).SetDescription(b_name)
    ds_out.FlushCache()
    ds_out = None
    shutil.move(tmp_out, out_path)
    return out_path


def init_earth_engine(
    project_id: Optional[str] = None,
    service_account: Optional[str] = None,
    private_key_file: Optional[str] = None,
    credentials_path: Optional[str] = None,
) -> bool:
    """
    Initializes Earth Engine client using Service Account credentials,
    application default credentials, or standard user token.
    """
    if not EE_AVAILABLE:
        log_msg("earthengine-api is not installed. Run: pip install earthengine-api", "ERROR")
        return False

    creds_cfg: Dict[str, Any] = {}
    search_paths: List[str] = []
    if credentials_path and os.path.exists(credentials_path):
        search_paths.append(credentials_path)
    home_dir = os.path.expanduser("~")
    search_paths.append(os.path.join(home_dir, ".config", "river_analysis", "api_credentials.json"))
    search_paths.append(os.path.join(home_dir, "api_credentials.json"))

    for p in search_paths:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                    if "google_earth_engine" in data:
                        creds_cfg = data["google_earth_engine"]
                        break
            except Exception as exc:
                log_msg(f"Failed to read GEE credentials from {p}: {exc}", "WARNING")

    sa_email = service_account or creds_cfg.get("service_account_email") or os.environ.get("EE_SERVICE_ACCOUNT")
    key_path = private_key_file or creds_cfg.get("private_key_file") or os.environ.get("EE_PRIVATE_KEY_FILE")
    proj = project_id or creds_cfg.get("project_id") or os.environ.get("EE_PROJECT_ID") or os.environ.get("GOOGLE_CLOUD_PROJECT")

    if sa_email and key_path and os.path.exists(key_path):
        try:
            log_msg(f"Initializing Earth Engine with Service Account: {sa_email}")
            credentials = ee.ServiceAccountCredentials(sa_email, key_path)
            ee.Initialize(credentials=credentials, project=proj)
            log_msg("Earth Engine successfully initialized via Service Account.")
            return True
        except Exception as exc:
            log_msg(f"Service account initialization failed: {exc}. Falling back to default auth.", "WARNING")

    try:
        if proj:
            ee.Initialize(project=proj)
        else:
            ee.Initialize()
        log_msg(f"Earth Engine successfully initialized (Project: {proj or 'Default'}).")
        return True
    except Exception as exc:
        log_msg(f"Earth Engine authentication failed: {exc}", "ERROR")
        return False


# =====================================================================
# EARTH ENGINE SERVER-SIDE COMPUTATION FUNCTIONS
# =====================================================================

def mask_s2(img: Any) -> Any:
    """Masks Sentinel-2 SCL defective (1), shadow (3), clouds (8,9), cirrus (10), snow/ice (11)."""
    scl = img.select("SCL")
    bad = scl.eq(1).Or(scl.eq(3)).Or(scl.eq(8)).Or(scl.eq(9)).Or(scl.eq(10)).Or(scl.eq(11))
    return img.updateMask(bad.Not())


def mask_l89(img: Any) -> Any:
    """Masks Landsat 8/9 C2 L2 QA_PIXEL clouds/shadows/cirrus/snow and applies surface reflectance scaling."""
    qa = img.select("QA_PIXEL")
    valid = (
        qa.bitwiseAnd(1 << 1).eq(0)
        .And(qa.bitwiseAnd(1 << 2).eq(0))
        .And(qa.bitwiseAnd(1 << 3).eq(0))
        .And(qa.bitwiseAnd(1 << 4).eq(0))
        .And(qa.bitwiseAnd(1 << 5).eq(0))
    )
    optical = (
        img.select(["SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6"])
        .multiply(0.0000275)
        .add(-0.2)
        .rename(["B2", "B3", "B4", "B8", "B11"])
    )
    return optical.updateMask(valid)


def otsu_server(histogram: Any) -> Any:
    """Computes server-side Otsu threshold from an ee.Dictionary histogram."""
    histogram = ee.Dictionary(histogram)
    counts = ee.Array(histogram.get("histogram"))
    means = ee.Array(histogram.get("bucketMeans"))
    size = means.length().get([0])
    total = counts.reduce(ee.Reducer.sum(), [0]).get([0])
    sum_val = means.multiply(counts).reduce(ee.Reducer.sum(), [0]).get([0])
    mean = sum_val.divide(total)

    def compute_bss(i):
        i = ee.Number(i)
        a_counts = counts.slice(0, 0, i)
        a_count = a_counts.reduce(ee.Reducer.sum(), [0]).get([0])
        a_mean = (
            means.slice(0, 0, i)
            .multiply(a_counts)
            .reduce(ee.Reducer.sum(), [0])
            .get([0])
            .divide(a_count)
        )
        b_count = total.subtract(a_count)
        b_mean = sum_val.subtract(a_count.multiply(a_mean)).divide(b_count)
        return a_count.multiply(a_mean.subtract(mean).pow(2)).add(
            b_count.multiply(b_mean.subtract(mean).pow(2))
        )

    bss = ee.List.sequence(1, size).map(compute_bss)
    return means.sort(bss).get([-1])


def hist_threshold_server(img: Any, band: str, aoi: Any) -> Any:
    """Computes server-side Otsu threshold on specified band over the AOI."""
    h = img.reduceRegion(
        reducer=ee.Reducer.histogram(255, 0.01),
        geometry=aoi,
        scale=60,
        maxPixels=1e10,
        bestEffort=True,
    ).get(band)
    return ee.Number(otsu_server(h))


def seeded_threshold_server(img: Any, band: str, seed_mask: Any, aoi: Any) -> Any:
    """Computes Otsu threshold on a water+shoreline seed mask, with whole-AOI fallback."""
    cnt = ee.Dictionary(
        seed_mask.rename("s").reduceRegion(
            reducer=ee.Reducer.sum(),
            geometry=aoi,
            scale=60,
            maxPixels=1e10,
            bestEffort=True,
        )
    )
    n = ee.Number(cnt.get("s", 0))
    return ee.Number(
        ee.Algorithms.If(
            n.gt(200),
            hist_threshold_server(img.updateMask(seed_mask), band, aoi),
            hist_threshold_server(img, band, aoi),
        )
    )


def _download_geotiff_url(url: str, dest_path: str, timeout_s: int = 300, max_retries: int = 3) -> str:
    """Downloads a GEE REST GeoTIFF (or zip-wrapped GeoTIFF) to `dest_path` with retries."""
    import requests

    last_exc: Optional[Exception] = None
    resp = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.get(url, stream=True, timeout=timeout_s)
            if resp.status_code == 200:
                break
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(2.0 * attempt)
                continue
            raise RuntimeError(f"GEE download failed (HTTP {resp.status_code}): {resp.text[:300]}")
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(2.0 * attempt)
                continue
            raise RuntimeError(f"GEE download failed after {max_retries} attempts: {last_exc}") from last_exc

    if resp is None or resp.status_code != 200:
        raise RuntimeError(f"GEE download failed: {last_exc}")

    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    content = resp.content
    if resp.headers.get("Content-Type", "").startswith("application/zip") or content[:4] == b"PK\x03\x04":
        tmp_extract = tempfile.mkdtemp(prefix="gee_zip_")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                z.extractall(tmp_extract)
                tifs = [fn for fn in z.namelist() if fn.lower().endswith(".tif")]
                if not tifs:
                    raise RuntimeError("GEE zip archive contained no .tif raster")
                src_tif = os.path.join(tmp_extract, tifs[0])
                shutil.move(src_tif, dest_path)
        finally:
            shutil.rmtree(tmp_extract, ignore_errors=True)
    else:
        with open(dest_path, "wb") as f:
            f.write(content)
    return dest_path


class GEERiverExporter:
    """
    High-level orchestrator for Google Earth Engine river input export
    supporting config-driven multi-year Sentinel-2 / Landsat runs and
    sub-tile chunked direct local downloads.
    """

    def __init__(
        self,
        label: str,
        aoi_coords: Union[List[float], Tuple[float, float, float, float]],
        years: Sequence[int],
        season_start: str = "10-15",
        season_end: str = "11-30",
        max_cloud_pct: float = 60.0,
        scale: int = 10,
        sensor: str = "SENTINEL_2",
        mndwi_override: Optional[float] = None,
        ndvi_override: Optional[float] = None,
        rail_mndwi: Tuple[float, float] = (-0.25, 0.25),
        rail_ndvi: Tuple[float, float] = (0.10, 0.45),
        seed_radius_m: int = 250,
        include_raw_bands: bool = False,
        export_crs: Optional[str] = None,
        max_chunk_px: int = 2048,
        chunk_overlap_px: int = 128,
        max_workers: int = 4,
        river_id: Optional[str] = None,
        corridor_coords_wgs84: Optional[Sequence[Sequence[float]]] = None,
        corridor_half_width_m: Optional[float] = None,
    ):
        self.label = label
        self.aoi_coords = [float(v) for v in aoi_coords]
        self.years = [int(y) for y in years]
        self.season_start = season_start
        self.season_end = season_end
        self.max_cloud_pct = float(max_cloud_pct)
        self.sensor = sensor.upper()
        self.scale = 30 if self.sensor.startswith("LANDSAT") and scale == 10 else int(scale)
        self.mndwi_override = mndwi_override
        self.ndvi_override = ndvi_override
        self.rail_mndwi = (float(rail_mndwi[0]), float(rail_mndwi[1]))
        self.rail_ndvi = (float(rail_ndvi[0]), float(rail_ndvi[1]))
        self.seed_radius_m = int(seed_radius_m)
        self.include_raw_bands = bool(include_raw_bands)
        self.max_chunk_px = int(max_chunk_px)
        self.chunk_overlap_px = int(chunk_overlap_px)
        self.max_workers = max(1, int(max_workers))
        self.river_id = river_id
        self.corridor_coords_wgs84 = corridor_coords_wgs84
        self.corridor_half_width_m = corridor_half_width_m

        if export_crs:
            self.export_crs = export_crs
        else:
            c_lon = 0.5 * (self.aoi_coords[0] + self.aoi_coords[2])
            c_lat = 0.5 * (self.aoi_coords[1] + self.aoi_coords[3])
            self.export_crs = calculate_utm_crs_from_centroid(c_lon, c_lat)

        self.aoi = ee.Geometry.Rectangle(self.aoi_coords) if EE_AVAILABLE else None
        log_msg(
            f"Target AOI ({self.label}): {self.aoi_coords} | CRS: {self.export_crs} | "
            f"Sensor: {self.sensor} | Scale: {self.scale}m"
        )

    def plan_chunks(self, scale_m: Optional[float] = None) -> List[Dict[str, Any]]:
        """Computes 2048x2048 (128 px overlap) sub-tile chunks for this reach AOI."""
        eff_scale = float(scale_m if scale_m is not None else self.scale)
        return plan_utm_subtile_chunks(
            bbox_wgs84=self.aoi_coords,
            export_crs=self.export_crs,
            scale_m=eff_scale,
            max_chunk_px=self.max_chunk_px,
            overlap_px=self.chunk_overlap_px,
            corridor_coords_wgs84=self.corridor_coords_wgs84,
            corridor_half_width_m=self.corridor_half_width_m,
        )

    def build_annual_image(self, year: int) -> Tuple[Optional[Any], Optional[Dict[str, Any]]]:
        """Builds the canonical 10-band Int16 raster and metadata dict for `year`."""
        if not EE_AVAILABLE:
            raise RuntimeError("Earth Engine is not installed.")

        w_start, w_end = compute_season_window(year, self.season_start, self.season_end)
        use_landsat = self.sensor.startswith("LANDSAT") or (year < 2016)
        eff_scale = 30 if use_landsat else self.scale
        log_msg(f"Processing {self.label} Year {year} (Window: {w_start}..{w_end}, sensor={'LANDSAT_89' if use_landsat else 'SENTINEL_2'})...")

        if use_landsat:
            l8 = ee.ImageCollection("LANDSAT/LC08/C02/T1_L2").filterBounds(self.aoi).filterDate(w_start, w_end)
            l9 = ee.ImageCollection("LANDSAT/LC09/C02/T1_L2").filterBounds(self.aoi).filterDate(w_start, w_end)
            coll = l8.merge(l9).filter(ee.Filter.lt("CLOUD_COVER", self.max_cloud_pct)).map(mask_l89)
            med = coll.select(["B2", "B3", "B4", "B8", "B11"]).median()
            sensor_coll_name = "LANDSAT/LC08_LC09/C02/T1_L2"
        else:
            coll = (
                ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
                .filterBounds(self.aoi)
                .filterDate(w_start, w_end)
                .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", self.max_cloud_pct))
                .map(mask_s2)
            )
            med = coll.select(["B2", "B3", "B4", "B8", "B11"]).median().divide(10000.0)
            sensor_coll_name = "COPERNICUS/S2_SR_HARMONIZED"

        n_scenes_client = int(coll.size().getInfo())
        log_msg(f"Year {year}: {n_scenes_client} usable scenes found.")
        if n_scenes_client == 0:
            log_msg(f"No usable scenes for {self.label} {year}.", "WARNING")
            return None, None

        n_obs = coll.select("B3").count().rename("n_obs")
        mndwi = med.normalizedDifference(["B3", "B11"]).rename("MNDWI")
        ndvi = med.normalizedDifference(["B8", "B4"]).rename("NDVI")
        bsi = med.expression(
            "((SW + R) - (NIR + B)) / ((SW + R) + (NIR + B))",
            {
                "SW": med.select("B11"),
                "R": med.select("B4"),
                "NIR": med.select("B8"),
                "B": med.select("B2"),
            },
        ).rename("BSI")

        dw_col = (
            ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1")
            .filterBounds(self.aoi)
            .filterDate(w_start, w_end)
            .select("label")
        )
        has_dw = (year >= 2016) and (int(dw_col.size().getInfo()) > 0)
        if has_dw:
            dw_all = dw_col.mode().rename("dw_label")
            seed = dw_all.eq(0).focal_max(radius=self.seed_radius_m, units="meters")
            built = dw_all.eq(7).rename("built")
            dw_bare = dw_all.eq(6).rename("dw_bare")
        else:
            dw_all = ee.Image.constant(0).rename("dw_label").toInt16()
            seed = mndwi.gt(0.05).focal_max(radius=self.seed_radius_m, units="meters")
            built = ee.Image.constant(0).rename("built").toInt16()
            dw_bare = ee.Image.constant(0).rename("dw_bare").toInt16()

        t_w_raw = (
            ee.Number(self.mndwi_override)
            if self.mndwi_override is not None
            else seeded_threshold_server(mndwi, "MNDWI", seed, self.aoi)
        )
        t_w_raw_val = float(t_w_raw.getInfo())
        t_w_val = max(self.rail_mndwi[0], min(self.rail_mndwi[1], t_w_raw_val))
        water = mndwi.gt(t_w_val).rename("water")

        t_v_raw = (
            ee.Number(self.ndvi_override)
            if self.ndvi_override is not None
            else hist_threshold_server(ndvi.updateMask(water.Not()), "NDVI", self.aoi)
        )
        t_v_raw_val = float(t_v_raw.getInfo())
        t_v_val = max(self.rail_ndvi[0], min(self.rail_ndvi[1], t_v_raw_val))
        veg = ndvi.gt(t_v_val).And(water.Not()).rename("veg")
        bare = water.Not().And(veg.Not()).And(built.Not()).rename("bare")
        log_msg(
            f"Year {year} materialized thresholds: MNDWI={t_w_val:.4f} (raw {t_w_raw_val:.4f}), "
            f"NDVI={t_v_val:.4f} (raw {t_v_raw_val:.4f})"
        )

        out = ee.Image.cat(
            [
                mndwi.multiply(10000),
                ndvi.multiply(10000),
                bsi.multiply(10000),
                water,
                veg,
                bare,
                built,
                dw_bare,
                dw_all,
                n_obs,
            ]
        ).unmask(0).toInt16()

        if self.include_raw_bands:
            out = out.addBands(med.multiply(10000).toInt16())
        out = out.clip(self.aoi)

        meta = {
            "river_id": self.river_id or "",
            "label": self.label,
            "year": year,
            "window_start": w_start,
            "window_end": w_end,
            "n_scenes": n_scenes_client,
            "mndwi_threshold_raw": round(t_w_raw_val, 4),
            "mndwi_threshold_used": round(t_w_val, 4),
            "ndvi_threshold_raw": round(t_v_raw_val, 4),
            "ndvi_threshold_used": round(t_v_val, 4),
            "rail_mndwi": f"{self.rail_mndwi[0]},{self.rail_mndwi[1]}",
            "rail_ndvi": f"{self.rail_ndvi[0]},{self.rail_ndvi[1]}",
            "crs": self.export_crs,
            "scale_m": eff_scale,
            "sensor": "LANDSAT_89" if use_landsat else "SENTINEL_2",
            "s2_collection": sensor_coll_name,
            "dw_collection": "GOOGLE/DYNAMICWORLD/V1" if has_dw else "FALLBACK_MNDWI_SEED",
        }
        return out, meta

    def build_terrain_image(self) -> Any:
        """Builds static 3-band terrain raster (elev_m, slope_deg, hand_m)."""
        if not EE_AVAILABLE:
            raise RuntimeError("Earth Engine is not installed.")
        dem_col = ee.ImageCollection("COPERNICUS/DEM/GLO30").filterBounds(self.aoi).select("DEM")
        dem = dem_col.mosaic().setDefaultProjection(dem_col.first().projection())
        slope = ee.Terrain.slope(dem).rename("slope_deg")
        hand = ee.Image("MERIT/Hydro/v1_0_1").select("hnd").rename("hand_m")
        return ee.Image.cat([dem.rename("elev_m"), slope, hand]).toFloat().clip(self.aoi)

    def _download_image_chunked(
        self,
        ee_img: Any,
        dest_path: str,
        scale_m: float,
        band_names: Optional[Sequence[str]] = None,
    ) -> str:
        """
        Downloads an ee.Image cleanly to `dest_path`. If the AOI exceeds `max_chunk_px`
        (2048x2048), splits into overlapping 128-px sub-chunks, fetches them concurrently,
        and merges via `merge_geotiff_chunks`.
        """
        chunks = self.plan_chunks(scale_m=scale_m)
        if len(chunks) == 1:
            url = ee_img.getDownloadURL(
                {
                    "scale": scale_m,
                    "crs": self.export_crs,
                    "region": self.aoi,
                    "filePerBand": False,
                    "format": "GEO_TIFF",
                }
            )
            return _download_geotiff_url(url, dest_path)

        log_msg(
            f"Partitioning {os.path.basename(dest_path)} into {len(chunks)} sub-tiles "
            f"(<={self.max_chunk_px}x{self.max_chunk_px} px, {self.chunk_overlap_px} px overlap)..."
        )
        tmp_dir = tempfile.mkdtemp(prefix=f"gee_chunks_{self.label}_")
        try:
            def _fetch_one(chunk: Dict[str, Any]) -> str:
                c_region = ee.Geometry.Rectangle(
                    list(chunk["utm_bounds"]), proj=self.export_crs, geodesic=False
                )
                c_url = ee_img.getDownloadURL(
                    {
                        "scale": scale_m,
                        "crs": self.export_crs,
                        "region": c_region,
                        "filePerBand": False,
                        "format": "GEO_TIFF",
                    }
                )
                c_path = os.path.join(tmp_dir, f"chunk_{chunk['chunk_id']:04d}.tif")
                return _download_geotiff_url(c_url, c_path)

            chunk_paths: List[str] = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                futures = [pool.submit(_fetch_one, ch) for ch in chunks]
                for fut in concurrent.futures.as_completed(futures):
                    chunk_paths.append(fut.result())

            chunk_paths.sort()
            return merge_geotiff_chunks(
                chunk_paths=chunk_paths,
                out_path=dest_path,
                target_crs=self.export_crs,
                target_bounds_utm=chunks[0]["target_utm_bounds"],
                scale_m=scale_m,
                band_names=band_names,
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def export_to_drive(
        self,
        drive_folder: str = "river_inputs",
        wait_for_completion: bool = False,
        gcs_bucket: Optional[str] = None,
    ) -> List[Any]:
        """Dispatches asynchronous Google Drive or GCS batch export tasks."""
        tasks: List[Tuple[str, Any]] = []

        def _dispatch_image(image: Any, desc: str, region: Any, scale_m: int) -> Any:
            if gcs_bucket:
                prefix = f"{drive_folder}/{desc}" if drive_folder else desc
                return ee.batch.Export.image.toCloudStorage(
                    image=image,
                    description=desc,
                    bucket=gcs_bucket,
                    fileNamePrefix=prefix,
                    region=region,
                    scale=scale_m,
                    crs=self.export_crs,
                    maxPixels=1e13,
                    fileFormat="GeoTIFF",
                )
            return ee.batch.Export.image.toDrive(
                image=image,
                description=desc,
                folder=drive_folder,
                region=region,
                scale=scale_m,
                crs=self.export_crs,
                maxPixels=1e13,
                fileFormat="GeoTIFF",
            )

        dem_img = self.build_terrain_image()
        dem_desc = f"{self.label}_dem"
        t_dem = _dispatch_image(dem_img, dem_desc, self.aoi, 30)
        t_dem.start()
        log_msg(f"Launched EE Task: {dem_desc} ({t_dem.id})")
        tasks.append((dem_desc, t_dem))

        for yr in self.years:
            yr_img, meta = self.build_annual_image(yr)
            if yr_img is None or meta is None:
                continue
            r_desc = f"{self.label}_{yr}_masks"
            t_img = _dispatch_image(yr_img, r_desc, self.aoi, int(meta["scale_m"]))
            t_img.start()
            log_msg(f"Launched EE Task: {r_desc} ({t_img.id})")
            tasks.append((r_desc, t_img))

            tbl_desc = f"{self.label}_{yr}_config"
            meta_feature = ee.Feature(None, meta)
            if gcs_bucket:
                t_tbl = ee.batch.Export.table.toCloudStorage(
                    collection=ee.FeatureCollection([meta_feature]),
                    description=tbl_desc,
                    bucket=gcs_bucket,
                    fileNamePrefix=f"{drive_folder}/{tbl_desc}",
                    fileFormat="CSV",
                )
            else:
                t_tbl = ee.batch.Export.table.toDrive(
                    collection=ee.FeatureCollection([meta_feature]),
                    description=tbl_desc,
                    folder=drive_folder,
                    fileFormat="CSV",
                )
            t_tbl.start()
            log_msg(f"Launched EE Task: {tbl_desc} ({t_tbl.id})")
            tasks.append((tbl_desc, t_tbl))

        if wait_for_completion:
            self._monitor_tasks(tasks)

        return [t[1] for t in tasks]

    def download_direct_local(
        self,
        output_dir: str,
        structured_layout: bool = False,
        skip_terrain: bool = False,
    ) -> List[str]:
        """
        Downloads annual masks and terrain rasters locally via chunked REST streaming.
        When `structured_layout=True` (used with `--config`), follows Section 4.1:
          - `<output_dir>/<year>/dem/<label>_dem.tif` (skipped when `skip_terrain=True`)
          - `<output_dir>/<year>/tiles/<label>_s2_masks.tif` (or `_ls_masks.tif`)
        """
        os.makedirs(output_dir, exist_ok=True)
        saved_files: List[str] = []

        if (not structured_layout) and (not skip_terrain):
            dem_path = os.path.join(output_dir, f"{self.label}_dem.tif")
            if not os.path.exists(dem_path):
                try:
                    self._download_image_chunked(
                        self.build_terrain_image(), dem_path, 30.0, CANONICAL_DEM_BANDS
                    )
                    saved_files.append(dem_path)
                except Exception as exc:
                    log_msg(f"Terrain download failed: {exc}", "WARNING")
            else:
                saved_files.append(dem_path)

        for yr in self.years:
            if structured_layout:
                tiles_dir = os.path.join(output_dir, str(yr), "tiles")
                dem_dir = os.path.join(output_dir, str(yr), "dem")
                os.makedirs(tiles_dir, exist_ok=True)
                os.makedirs(dem_dir, exist_ok=True)
                if not skip_terrain:
                    dem_path = os.path.join(dem_dir, f"{self.label}_dem.tif")
                    if not os.path.exists(dem_path):
                        try:
                            self._download_image_chunked(
                                self.build_terrain_image(), dem_path, 30.0, CANONICAL_DEM_BANDS
                            )
                            saved_files.append(dem_path)
                        except Exception as exc:
                            log_msg(f"Terrain download failed for {yr}: {exc}", "WARNING")
                    else:
                        saved_files.append(dem_path)

                suffix = "_ls_masks" if (self.sensor.startswith("LANDSAT") or yr < 2016) else "_s2_masks"
                mask_path = os.path.join(tiles_dir, f"{self.label}{suffix}.tif")
                meta_json_path = os.path.join(tiles_dir, f"{self.label}_{yr}_config.json")
                meta_csv_path = os.path.join(tiles_dir, f"{self.label}_{yr}_config.csv")
            else:
                yr_dir = os.path.join(output_dir, str(yr))
                os.makedirs(yr_dir, exist_ok=True)
                mask_path = os.path.join(yr_dir, f"{self.label}_{yr}_masks.tif")
                meta_json_path = os.path.join(yr_dir, f"{self.label}_{yr}_config.json")
                meta_csv_path = os.path.join(yr_dir, f"{self.label}_{yr}_config.csv")

            if os.path.exists(mask_path) and os.path.exists(meta_json_path):
                log_msg(f"Skipping existing mask raster: {os.path.basename(mask_path)}")
                saved_files.extend([mask_path, meta_json_path])
                if os.path.exists(meta_csv_path):
                    saved_files.append(meta_csv_path)
                continue

            yr_img, meta = self.build_annual_image(yr)
            if yr_img is None or meta is None:
                continue

            with open(meta_json_path, "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=2)
            with open(meta_csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(meta.keys()))
                writer.writeheader()
                writer.writerow(meta)
            saved_files.extend([meta_json_path, meta_csv_path])

            if not os.path.exists(mask_path):
                try:
                    self._download_image_chunked(
                        yr_img, mask_path, float(meta["scale_m"]), CANONICAL_MASK_BANDS
                    )
                    saved_files.append(mask_path)
                except Exception as exc:
                    log_msg(f"Direct download for {self.label} {yr} failed: {exc}", "WARNING")
            else:
                saved_files.append(mask_path)

        return saved_files

    def _monitor_tasks(self, tasks: List[Tuple[str, Any]], poll_interval_sec: int = 20) -> None:
        """Polls Earth Engine tasks until all finish or fail."""
        log_msg(f"Monitoring {len(tasks)} background Earth Engine tasks...")
        active_tasks = list(tasks)
        while active_tasks:
            time.sleep(poll_interval_sec)
            still_active = []
            for desc, t in active_tasks:
                status = t.status()
                state = status.get("state", "UNKNOWN")
                if state in ("COMPLETED", "SUCCEEDED"):
                    log_msg(f"Task '{desc}' [SUCCEEDED]")
                elif state in ("FAILED", "CANCELLED"):
                    log_msg(f"Task '{desc}' [{state}]: {status.get('error_message', '')}", "ERROR")
                else:
                    still_active.append((desc, t))
            active_tasks = still_active
            if active_tasks:
                log_msg(f"Waiting on {len(active_tasks)} running tasks...")
        log_msg("All monitored Earth Engine tasks completed.")


def resolve_exporter_plan(args: argparse.Namespace) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Resolves target reaches and runtime configuration from either `--config`
    (declarative `rivers/<id>/config.yaml`) or legacy CLI flags.
    """
    cfg: Optional[RiverConfig] = None
    if args.config:
        cfg = load_river_config(args.config)

    if cfg is not None:
        season_start = args.season_start or cfg.year_defaults.season_start_mm_dd
        season_end = args.season_end or cfg.year_defaults.season_end_mm_dd
        max_cloud = float(args.max_cloud if args.max_cloud is not None else cfg.year_defaults.max_cloud_cover_pct)
        sensor = (args.sensor or cfg.year_defaults.default_sensor).upper()
        rail_mndwi = (
            float(cfg.year_defaults.adaptive_otsu_rails[0]),
            float(cfg.year_defaults.adaptive_otsu_rails[1]),
        )
        max_hw = max(r.corridor_half_width_m for r in cfg.geomorphic_regimes)
        seed_radius_m = 1000 if max_hw >= 15000.0 else 250
        default_scale = 30 if sensor.startswith("LANDSAT") else 10
        scale = int(args.scale if args.scale is not None else default_scale)
        drive_folder = args.drive_folder or f"river_inputs_{cfg.river.id}"
        default_out_dir = os.path.join(cfg.repo_root or REPO_ROOT, "data", cfg.river.id)
        river_id = cfg.river.id
    else:
        season_start = args.season_start or "10-15"
        season_end = args.season_end or "11-30"
        max_cloud = float(args.max_cloud if args.max_cloud is not None else 60)
        sensor = (args.sensor or "SENTINEL_2").upper()
        rail_mndwi = (-0.25, 0.25)
        seed_radius_m = 250
        scale = int(args.scale if args.scale is not None else (30 if sensor.startswith("LANDSAT") else 10))
        drive_folder = args.drive_folder or "river_inputs"
        default_out_dir = None
        river_id = None

    if args.preset in ("v3", "all"):
        target_reaches = list(REACHES_PRESET_V3)
    elif args.reaches_json and os.path.exists(args.reaches_json):
        with open(args.reaches_json, "r", encoding="utf-8") as f:
            target_reaches = json.load(f)
    elif cfg is not None:
        if args.use_proof_windows:
            target_reaches = [
                {"label": w.label, "bbox": [w.lon_min, w.lat_min, w.lon_max, w.lat_max]}
                for w in cfg.verification_proof_windows
            ]
        else:
            target_reaches = generate_corridor_tiles(
                cfg,
                tile_length_km=args.tile_length_km,
                overlap_km=args.overlap_km,
            )
    else:
        target_reaches = [{"label": args.label, "bbox": args.bbox}]

    runtime_cfg = {
        "river_id": river_id,
        "season_start": season_start,
        "season_end": season_end,
        "max_cloud_pct": max_cloud,
        "sensor": sensor,
        "scale": scale,
        "rail_mndwi": rail_mndwi,
        "seed_radius_m": seed_radius_m,
        "drive_folder": drive_folder,
        "default_output_dir": default_out_dir,
        "structured_layout": cfg is not None,
    }
    return target_reaches, runtime_cfg


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automated Google Earth Engine River Input Exporter (Multi-River, Multi-Year)"
    )
    parser.add_argument("--config", type=str, default=None, help="Path to rivers/<river_id>/config.yaml or river ID")
    parser.add_argument("--preset", type=str, choices=["v3", "all"], default=None, help="Run predefined v3 reaches")
    parser.add_argument("--reaches-json", type=str, default=None, help="Path to JSON list of reaches")
    parser.add_argument("--use-proof-windows", action="store_true", help="Use config verification_proof_windows instead of full corridor tiles")
    parser.add_argument("--tile-length-km", type=float, default=120.0, help="Corridor tile length (km) with --config")
    parser.add_argument("--overlap-km", type=float, default=10.0, help="Consecutive tile overlap (km) with --config")
    parser.add_argument("--label", type=str, default="patna_test", help="Reach label when not using --config")
    parser.add_argument("--bbox", type=float, nargs=4, metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"), default=[84.95, 25.45, 85.55, 25.80])
    parser.add_argument("--years", type=int, nargs="+", default=[2022], help="Target years (e.g. 2020 2022)")
    parser.add_argument("--season-start", type=str, default=None, help="Season window start (MM-DD)")
    parser.add_argument("--season-end", type=str, default=None, help="Season window end (MM-DD)")
    parser.add_argument("--max-cloud", type=float, default=None, help="Maximum cloud cover percentage")
    parser.add_argument("--sensor", type=str, default=None, help="SENTINEL_2 or LANDSAT_89")
    parser.add_argument("--scale", type=int, default=None, help="Output spatial resolution in meters")
    parser.add_argument("--mndwi-override", type=float, default=None, help="Manual MNDWI threshold override")
    parser.add_argument("--ndvi-override", type=float, default=None, help="Manual NDVI threshold override")
    parser.add_argument("--include-raw-bands", action="store_true", help="Include raw surface reflectance bands")
    parser.add_argument("--export-drive", "--async-export", dest="export_drive", action="store_true", help="Trigger asynchronous Drive/GCS export")
    parser.add_argument("--drive-folder", type=str, default=None, help="Google Drive destination folder")
    parser.add_argument("--gcs-bucket", type=str, default=None, help="Google Cloud Storage bucket for async export")
    parser.add_argument("--wait", action="store_true", help="Monitor asynchronous export tasks")
    parser.add_argument("--download-local", action="store_true", help="Download GeoTIFFs directly to local output directory")
    parser.add_argument("--skip-terrain", action="store_true", help="Skip GEE terrain/DEM download (reuse local Copernicus GLO-30 VRT)")
    parser.add_argument("--output-dir", type=str, default=None, help="Local output root directory (defaults to ./data/<river_id> with --config)")
    parser.add_argument("--max-chunk-px", type=int, default=2048, help="Max sub-tile chunk dimension in pixels")
    parser.add_argument("--chunk-overlap-px", type=int, default=128, help="Sub-tile overlap margin in pixels")
    parser.add_argument("--workers", type=int, default=4, help="Concurrent download worker threads")
    parser.add_argument("--project", type=str, default=None, help="Google Cloud Project ID")
    parser.add_argument("--service-account", type=str, default=None, help="Service account email")
    parser.add_argument("--private-key-file", type=str, default=None, help="Service account JSON key path")
    parser.add_argument("--credentials-path", type=str, default=None, help="Path to api_credentials.json")
    parser.add_argument("--dry-run", action="store_true", help="Validate config, tiles, and sub-tile chunk plan without EE")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    log_msg("=== Starting Google Earth Engine River Input Export ===")

    target_reaches, rcfg = resolve_exporter_plan(args)

    if args.dry_run:
        log_msg(f"Dry Run Mode active. Validating {len(target_reaches)} reach(es) across years={args.years}...")
        for yr in args.years:
            w_start, w_end = compute_season_window(yr, rcfg["season_start"], rcfg["season_end"])
            log_msg(f"Year {yr} window: {w_start}..{w_end} | Sensor: {rcfg['sensor']} | Scale: {rcfg['scale']}m")
        for r in target_reaches:
            r_label = r["label"]
            r_bbox = r["bbox"]
            crs = r.get("crs") or calculate_utm_crs_from_centroid(
                0.5 * (r_bbox[0] + r_bbox[2]), 0.5 * (r_bbox[1] + r_bbox[3])
            )
            chunks = plan_utm_subtile_chunks(
                r_bbox,
                crs,
                rcfg["scale"],
                max_chunk_px=args.max_chunk_px,
                overlap_px=args.chunk_overlap_px,
                corridor_coords_wgs84=r.get("corridor_coords_wgs84"),
                corridor_half_width_m=r.get("half_width_m"),
            )
            log_msg(f"[{r_label}] BBox={r_bbox} | CRS={crs} | Sub-tile chunks={len(chunks)}")
        log_msg("All exporter parameters and chunk plans valid.")
        return 0

    init_ok = init_earth_engine(
        project_id=args.project,
        service_account=args.service_account,
        private_key_file=args.private_key_file,
        credentials_path=args.credentials_path,
    )
    if not init_ok:
        log_msg("Could not initialize Earth Engine. Exiting.", "ERROR")
        return 1

    all_exported_tasks: List[Any] = []
    last_exporter: Optional[GEERiverExporter] = None
    for r_idx, r in enumerate(target_reaches, start=1):
        r_label = r["label"]
        r_bbox = r["bbox"]
        log_msg(f"--- Processing Reach {r_idx}/{len(target_reaches)}: '{r_label}' ---")

        exporter = GEERiverExporter(
            label=r_label,
            aoi_coords=r_bbox,
            years=args.years,
            season_start=rcfg["season_start"],
            season_end=rcfg["season_end"],
            max_cloud_pct=rcfg["max_cloud_pct"],
            scale=rcfg["scale"],
            sensor=rcfg["sensor"],
            mndwi_override=args.mndwi_override,
            ndvi_override=args.ndvi_override,
            rail_mndwi=rcfg["rail_mndwi"],
            seed_radius_m=rcfg["seed_radius_m"],
            include_raw_bands=args.include_raw_bands,
            export_crs=r.get("crs"),
            max_chunk_px=args.max_chunk_px,
            chunk_overlap_px=args.chunk_overlap_px,
            max_workers=args.workers,
            river_id=rcfg["river_id"],
            corridor_coords_wgs84=r.get("corridor_coords_wgs84"),
            corridor_half_width_m=r.get("half_width_m"),
        )
        last_exporter = exporter

        out_dir = (
            args.output_dir
            or rcfg["default_output_dir"]
            or os.path.join(os.getcwd(), "sample_data", "gee_exports", r_label)
        )

        if args.download_local:
            saved = exporter.download_direct_local(
                output_dir=out_dir,
                structured_layout=rcfg["structured_layout"],
                skip_terrain=args.skip_terrain,
            )
            log_msg(f"Local download complete for {r_label}. Saved {len(saved)} assets.")

        if args.export_drive or (not args.download_local):
            tasks = exporter.export_to_drive(
                drive_folder=rcfg["drive_folder"],
                wait_for_completion=False,
                gcs_bucket=args.gcs_bucket,
            )
            all_exported_tasks.extend(tasks)

    if args.wait and all_exported_tasks and last_exporter is not None:
        last_exporter._monitor_tasks(
            [(t.status().get("description", "task"), t) for t in all_exported_tasks]
        )

    log_msg("=== Google Earth Engine River Input Export completed successfully ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
