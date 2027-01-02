# -*- coding: utf-8 -*-
"""
river_analysis._stac_ingest
===========================

Pure-Python (ZERO ArcPy) Sentinel-2 L2A STAC COG + Planetary Computer Landsat
void-infill + adaptive water-seeded Otsu 10-band GeoTIFF tile generator.
"""

from __future__ import annotations

import calendar
import csv
import datetime
import json
import logging
import math
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pyproj
import requests
from osgeo import gdal, osr
from requests.adapters import HTTPAdapter
from scipy.ndimage import distance_transform_edt, label as ndimage_label
from shapely.geometry import LineString, MultiLineString, mapping
from shapely.ops import transform as shp_transform
from urllib3.util import Retry

from river_analysis.config import normalize_exclude_months

gdal.UseExceptions()

logger = logging.getLogger(__name__)

STAC_SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
PC_STAC_SEARCH_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PC_SAS_TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"
S2_COLLECTION = "sentinel-2-l2a"
S2_BANDS = ("blue", "green", "red", "nir", "swir16", "scl")
OPTICAL_BANDS = ("blue", "green", "red", "nir", "swir16")
OPTIONAL_S2_BANDS = ("swir22",)
DEFAULT_NDVI_CORE_THRESHOLD = 0.20
DEFAULT_NDVI_EDGE_THRESHOLD = 0.18
STAGE_RASTER_KEYS = (
    "raw_rgb",
    "scl_qa",
    "n_obs",
    "hls_infill_mask",
    "mndwi",
    "ndwi",
    "ndvi",
    "swir16",
    "awei_sh",
    "otsu_global",
    "otsu_clamped",
)

# Claverie et al. (2018) HLS v1.4/v2.0 linear bandpass adjustment coefficients:
#   OLI = slope * MSI_S2A + offset
# Inverse adjusts Landsat OLI surface reflectance into Sentinel-2 MSI space:
#   MSI = (OLI - offset) / slope
HLS_OLI_TO_S2_COEFFS: Dict[str, Tuple[float, float]] = {
    "blue": (0.9778, -0.0040),
    "green": (1.0053, -0.0009),
    "red": (0.9765, 0.0009),
    "nir": (0.9983, -0.0001),
    "swir16": (0.9987, -0.0011),
    "swir22": (1.0030, -0.0012),
}


def harmonize_landsat_to_s2(refl: np.ndarray, band_name: str) -> np.ndarray:
    """Transform Landsat OLI surface reflectance to Sentinel-2 MSI bandpass."""
    slope, offset = HLS_OLI_TO_S2_COEFFS.get(str(band_name).lower(), (1.0, 0.0))
    return np.clip((refl - offset) / slope, 0.0001, 1.0)


def is_ensemble_water_method(water_index_method: str) -> bool:
    """Return True when ``water_index_method`` requests multi-index ensemble consensus."""
    import re

    label = str(water_index_method or "").strip().lower()
    if not label:
        return True
    if "ensemble" in label or "consensus" in label or "awei" in label:
        return True
    if label in ("mndwi", "mndwi (otsu)", "otsu"):
        return False
    return bool(re.search(r"(?<![a-z])ndwi(?![a-z])", label))


def _chunked_nanmedian(
    arrays: Sequence[np.ndarray],
    *,
    chunk_rows: Optional[int] = None,
    max_elements_per_chunk: int = 32_000_000,
) -> np.ndarray:
    """
    Thread-safe, memory-bounded NaN-aware median across equal-shape 2D arrays.

    NumPy's `np.nanmedian(np.stack(arrays, axis=0), axis=0)` internally allocates
    an `int64` sort-index buffer of the full 3D stack shape (which can exceed
    14 GiB on wide river corridors). Processing horizontal row strips and
    filtering to pixels with at least one finite sample caps working memory
    at `max_elements_per_chunk` (~128 MB float32 + ~256 MB int64) and emits
    zero all-NaN slice warnings without `warnings.catch_warnings`.
    """
    if not arrays:
        raise ValueError("_chunked_nanmedian requires at least one array.")
    first = arrays[0]
    if first.ndim != 2:
        raise ValueError(f"_chunked_nanmedian expects 2D arrays, got shape {first.shape}.")
    h, w = first.shape
    for idx, arr in enumerate(arrays[1:], start=1):
        if arr.shape != (h, w):
            raise ValueError(
                f"_chunked_nanmedian shape mismatch at index {idx}: expected {(h, w)}, got {arr.shape}."
            )
    if len(arrays) == 1:
        return np.asarray(first, dtype=np.float32)

    n = len(arrays)
    out = np.empty((h, w), dtype=np.float32)
    if h == 0 or w == 0:
        return out

    if chunk_rows is None:
        step = max(1, min(h, int(max_elements_per_chunk) // max(1, n * w)))
    else:
        step = max(1, int(chunk_rows))

    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        strip = np.stack([a[y0:y1] for a in arrays], axis=0)
        any_valid = np.any(np.isfinite(strip), axis=0)
        if not np.any(any_valid):
            out[y0:y1] = np.nan
            continue
        out_strip = np.full((y1 - y0, w), np.nan, dtype=np.float32)
        out_strip[any_valid] = np.nanmedian(strip[:, any_valid], axis=0).astype(np.float32, copy=False)
        out[y0:y1] = out_strip
    return out


def compute_spectral_indices(
    blue: Optional[np.ndarray],
    green: np.ndarray,
    red: Optional[np.ndarray],
    nir: np.ndarray,
    swir16: np.ndarray,
    swir22: Optional[np.ndarray] = None,
) -> Dict[str, np.ndarray]:
    """Compute MNDWI, NDVI, NDWI, and AWEIsh (Feyisa et al. 2014) arrays."""
    eps = 1e-6
    mndwi = (green - swir16) / np.maximum(green + swir16, eps)
    ndwi = (green - nir) / np.maximum(green + nir, eps)
    if red is not None:
        ndvi = (nir - red) / np.maximum(nir + red, eps)
    else:
        ndvi = np.zeros_like(mndwi, dtype=np.float32)
    b_val = blue if blue is not None else green
    s2_val = swir22 if swir22 is not None else swir16
    awei_sh = b_val + 2.5 * green - 1.5 * (nir + swir16) - 0.25 * s2_val
    return {
        "mndwi": mndwi.astype(np.float32),
        "ndvi": ndvi.astype(np.float32),
        "ndwi": ndwi.astype(np.float32),
        "awei_sh": awei_sh.astype(np.float32),
    }


def _rasterize_corridor_mask(
    guide_line: Optional[LineString],
    grid: "GridSpec",
    buffer_m: float = 6000.0,
    guide_crs: str = "EPSG:3857",
) -> Optional[np.ndarray]:
    """Rasterize a corridor polygon around ``guide_line`` onto ``grid``."""
    if guide_line is None or guide_line.is_empty:
        return None
    try:
        from osgeo import ogr, osr
        from shapely.ops import transform as shp_transform
        import pyproj

        target_crs = pyproj.CRS.from_epsg(int(grid.crs_epsg))
        src_crs = pyproj.CRS.from_user_input(guide_crs)
        if src_crs != target_crs:
            tf = pyproj.Transformer.from_crs(src_crs, target_crs, always_xy=True)
            guide_tile = shp_transform(tf.transform, guide_line)
        else:
            guide_tile = guide_line
        corridor_poly = guide_tile.buffer(float(buffer_m))
        if corridor_poly.is_empty:
            return None

        mem_drv = ogr.GetDriverByName("Memory")
        vec_ds = mem_drv.CreateDataSource("corridor_mask")
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(int(grid.crs_epsg))
        layer = vec_ds.CreateLayer("corr", srs, ogr.wkbPolygon)
        feat = ogr.Feature(layer.GetLayerDefn())
        feat.SetGeometry(ogr.CreateGeometryFromWkb(corridor_poly.wkb))
        layer.CreateFeature(feat)
        feat = None

        mask_ds = gdal.GetDriverByName("MEM").Create("", int(grid.width), int(grid.height), 1, gdal.GDT_Byte)
        mask_ds.SetGeoTransform(grid.gt)
        mask_ds.SetProjection(srs.ExportToWkt())
        gdal.RasterizeLayer(mask_ds, [1], layer, burn_values=[1])
        arr = mask_ds.GetRasterBand(1).ReadAsArray() > 0
        mask_ds = None
        vec_ds = None
        return arr
    except Exception:
        return None
_SCL_INVALID_WITH_CIRRUS = (0, 1, 2, 3, 7, 8, 9, 10, 11)
_SCL_INVALID_NO_CIRRUS = (0, 1, 2, 3, 7, 8, 9, 11)
_CATEGORICAL_BAND_NAMES = frozenset({
    "scl", "qa_pixel", "water", "veg", "bare", "built", "dw_bare", "dw_label", "n_obs", "mask", "label",
})

MASK_BAND_NAMES: Tuple[str, ...] = (
    "MNDWI", "NDVI", "BSI", "water", "veg", "bare", "built", "dw_bare", "dw_label", "n_obs",
)
COMPACT_MASK_BAND_NAMES: Tuple[str, ...] = ("water", "n_obs")
VALID_RASTER_STORAGE_MODES: Tuple[str, ...] = ("full", "compact", "stream_cleanup")

_SESSION_LOCK = threading.Lock()
_SHARED_STAC_SESSION: Optional[requests.Session] = None
_HOST_RATE_LOCK = threading.Lock()
_HOST_LAST_CALL: Dict[str, float] = {}
_PC_SAS_LOCK = threading.Lock()
_PC_SAS_CACHE: Dict[str, Tuple[str, float]] = {}


def _rate_limit_host(host_key: str, min_interval_s: float) -> None:
    """Thread-safe per-host call pacer so high-concurrency STAC bursts avoid HTTP 429s."""
    if min_interval_s <= 0.0:
        return
    with _HOST_RATE_LOCK:
        now = time.monotonic()
        last = _HOST_LAST_CALL.get(host_key, 0.0)
        wait_s = (last + float(min_interval_s)) - now
        if wait_s > 0.0:
            time.sleep(wait_s)
        _HOST_LAST_CALL[host_key] = time.monotonic()


def _get_pc_sas_token(
    http: requests.Session,
    pc_subscription_key: str = "",
    use_cache: bool = True,
) -> str:
    """Fetch and cache the Planetary Computer SAS token for ``landsat-c2-l2``."""
    cache_key = pc_subscription_key or ""
    if use_cache:
        with _PC_SAS_LOCK:
            cached = _PC_SAS_CACHE.get(cache_key)
            if cached is not None and time.monotonic() < cached[1]:
                return cached[0]

    headers = {"Ocp-Apim-Subscription-Key": pc_subscription_key} if pc_subscription_key else {}
    if use_cache:
        _rate_limit_host("planetarycomputer", 0.25)
    tok_r = http.get(PC_SAS_TOKEN_URL, headers=headers, timeout=20)
    if tok_r.status_code != 200:
        return ""
    payload = tok_r.json() or {}
    sas = str(payload.get("token") or "")
    if sas and use_cache:
        ttl_s = 1500.0
        exp_raw = payload.get("msft:expiry")
        if exp_raw:
            try:
                exp_dt = datetime.datetime.fromisoformat(str(exp_raw).replace("Z", "+00:00"))
                rem = (exp_dt - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
                ttl_s = min(1500.0, max(60.0, rem - 600.0))
            except Exception:
                ttl_s = 1500.0
        with _PC_SAS_LOCK:
            _PC_SAS_CACHE[cache_key] = (sas, time.monotonic() + ttl_s)
    return sas


def normalize_raster_storage_mode(mode: Optional[str]) -> str:
    """Validate and normalize ``raster_storage_mode`` (full | compact | stream_cleanup)."""
    norm = str(mode or "full").strip().lower()
    if norm not in VALID_RASTER_STORAGE_MODES:
        raise ValueError(
            f"Unsupported raster_storage_mode {mode!r}; expected one of {VALID_RASTER_STORAGE_MODES}"
        )
    return norm


def create_stac_http_session(
    max_retries: int = 5,
    backoff_factor: float = 1.5,
    pool_connections: int = 32,
    pool_maxsize: int = 64,
) -> requests.Session:
    """Create a pooled ``requests.Session`` with exponential backoff on HTTP 429/5xx."""
    session = requests.Session()
    retry_strategy = Retry(
        total=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["HEAD", "GET", "POST", "OPTIONS"]),
        raise_on_status=False,
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(
        max_retries=retry_strategy,
        pool_connections=pool_connections,
        pool_maxsize=pool_maxsize,
    )
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def get_stac_http_session() -> requests.Session:
    """Return the shared thread-safe pooled STAC HTTP session."""
    global _SHARED_STAC_SESSION
    with _SESSION_LOCK:
        if _SHARED_STAC_SESSION is None:
            _SHARED_STAC_SESSION = create_stac_http_session()
        return _SHARED_STAC_SESSION


@dataclass
class GridSpec:
    """Snapped raster grid specification in a projected UTM CRS."""

    crs_epsg: int
    gt: Tuple[float, ...]
    width: int
    height: int
    res_m: float

    @property
    def geotransform(self) -> Tuple[float, ...]:
        return self.gt

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        xmin = float(self.gt[0])
        ymax = float(self.gt[3])
        xmax = xmin + float(self.width) * float(self.gt[1])
        ymin = ymax + float(self.height) * float(self.gt[5])
        return (xmin, ymin, xmax, ymax)

    @property
    def epsg_str(self) -> str:
        return f"EPSG:{self.crs_epsg}"


def configure_gdal_vsicurl() -> None:
    for k, v in (
        ("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR"),
        ("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif,.tiff"),
        ("CPL_VSIL_CURL_CHUNK_SIZE", "262144"),
        ("GDAL_HTTP_MULTIPLEX", "NO"),
        ("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES"),
        ("GDAL_HTTP_TIMEOUT", "180"),
        ("GDAL_HTTP_CONNECTTIMEOUT", "15"),
        ("GDAL_HTTP_LOW_SPEED_LIMIT", "1024"),
        ("GDAL_HTTP_LOW_SPEED_TIME", "30"),
        ("GDAL_HTTP_MAX_RETRY", "6"),
        ("GDAL_HTTP_RETRY_DELAY", "3"),
        ("VSI_CACHE", "TRUE"),
        ("VSI_CACHE_SIZE", "67108864"),
    ):
        gdal.SetConfigOption(k, v)
    env_cm = os.environ.get("GDAL_CACHEMAX", "").strip()
    if env_cm:
        try:
            mb = max(32, int(env_cm))
            gdal.SetCacheMax(mb * 1024 * 1024)
        except Exception:
            pass


def resolve_tile_resolution_m(
    target_resolution_m: Union[float, str] = 10.0,
    tile_half_width_m: Optional[float] = None,
) -> float:
    """Resolve per-tile raster grid resolution (m) from float or ``'adaptive'``."""
    if isinstance(target_resolution_m, str):
        token = target_resolution_m.strip().lower()
        if token == "adaptive":
            if tile_half_width_m is not None and float(tile_half_width_m) >= 4000.0:
                return 40.0
            return 20.0
        val = float(token)
    else:
        val = float(target_resolution_m)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"target_resolution_m must be > 0 or 'adaptive', got {target_resolution_m!r}")
    return val


def compute_snapped_utm_grid(
    bbox_wgs84: Sequence[float],
    crs_epsg: Optional[int] = None,
    res_m: float = 10.0,
) -> GridSpec:
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    if crs_epsg is None:
        lon_c, lat_c = 0.5 * (min_lon + max_lon), 0.5 * (min_lat + max_lat)
        zone = max(1, min(60, int(math.floor((lon_c + 180.0) / 6.0)) + 1))
        crs_epsg = (32600 if lat_c >= 0.0 else 32700) + zone

    tf = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{int(crs_epsg)}", always_xy=True)
    xs, ys = [], []
    for lon, lat in ((min_lon, min_lat), (min_lon, max_lat), (max_lon, min_lat), (max_lon, max_lat)):
        x, y = tf.transform(lon, lat)
        xs.append(x)
        ys.append(y)
    xmin = math.floor(min(xs) / res_m) * res_m
    ymin = math.floor(min(ys) / res_m) * res_m
    xmax = math.ceil(max(xs) / res_m) * res_m
    ymax = math.ceil(max(ys) / res_m) * res_m
    width = max(1, int(round((xmax - xmin) / res_m)))
    height = max(1, int(round((ymax - ymin) / res_m)))
    return GridSpec(
        crs_epsg=int(crs_epsg),
        gt=(float(xmin), float(res_m), 0.0, float(ymax), 0.0, -float(res_m)),
        width=width,
        height=height,
        res_m=float(res_m),
    )


def compute_season_window(year: int, season_start: str = "10-15", season_end: str = "11-30") -> Tuple[str, str]:
    s_parts = [int(p) for p in season_start.split("-")]
    e_parts = [int(p) for p in season_end.split("-")]
    cross = (e_parts[0] < s_parts[0]) or (e_parts[0] == s_parts[0] and e_parts[1] < s_parts[1])
    end_yr = year + 1 if cross else year
    return f"{year}-{season_start}", f"{end_yr}-{season_end}"


def split_date_window_excluding_months(
    start_date: str,
    end_date: str,
    exclude_months: Optional[Sequence[int]] = None,
) -> List[Tuple[str, str]]:
    """
    Split an inclusive ``YYYY-MM-DD`` date range into contiguous sub-ranges
    omitting any calendar months in ``exclude_months``.

    Handles cross-year spans and leap-year Februaries via ``calendar.monthrange``.
    Raises ``ValueError`` if ``start_date > end_date`` or if no days remain.
    """
    s_date = datetime.date.fromisoformat(str(start_date).strip()[:10])
    e_date = datetime.date.fromisoformat(str(end_date).strip()[:10])
    if s_date > e_date:
        raise ValueError(f"start_date ({start_date}) must be <= end_date ({end_date})")

    excl_set = set(normalize_exclude_months(exclude_months))
    if not excl_set:
        return [(s_date.isoformat(), e_date.isoformat())]

    segments: List[Tuple[datetime.date, datetime.date]] = []
    cur_y, cur_m = s_date.year, s_date.month
    end_ym = (e_date.year, e_date.month)
    while (cur_y, cur_m) <= end_ym:
        if cur_m not in excl_set:
            last_day = calendar.monthrange(cur_y, cur_m)[1]
            seg_s = max(s_date, datetime.date(cur_y, cur_m, 1))
            seg_e = min(e_date, datetime.date(cur_y, cur_m, last_day))
            if segments and (segments[-1][1] + datetime.timedelta(days=1)) == seg_s:
                segments[-1] = (segments[-1][0], seg_e)
            else:
                segments.append((seg_s, seg_e))
        if cur_m == 12:
            cur_y += 1
            cur_m = 1
        else:
            cur_m += 1

    if not segments:
        raise ValueError(
            f"No days remain in date window {s_date.isoformat()}..{e_date.isoformat()} "
            f"after excluding months {sorted(excl_set)}."
        )
    return [(a.isoformat(), b.isoformat()) for a, b in segments]


def _tile_cache_matches(
    csv_path: str,
    *,
    start_date: str,
    end_date: str,
    exclude_months: Sequence[int],
) -> bool:
    """
    Validate whether an existing ``_nogee_config.csv`` matches the requested
    date window and ``exclude_months``.

    Legacy CSVs lacking an ``exclude_months`` column are reused ONLY when the
    requested ``exclude_months`` list is empty.
    """
    if not os.path.exists(csv_path):
        return False
    req_excl = list(exclude_months)
    try:
        with open(csv_path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = list(reader.fieldnames or [])
            row = next(reader, None)
    except Exception:
        return False
    if row is None:
        return False

    if "start_date" in fieldnames:
        cached_start = str(row.get("start_date") or "").strip()
        if cached_start and cached_start != str(start_date).strip()[:10]:
            return False
    if "end_date" in fieldnames:
        cached_end = str(row.get("end_date") or "").strip()
        if cached_end and cached_end != str(end_date).strip()[:10]:
            return False

    if "exclude_months" not in fieldnames:
        return len(req_excl) == 0

    try:
        cached_excl = normalize_exclude_months(row.get("exclude_months") or "")
    except ValueError:
        return False
    return cached_excl == req_excl


def _landsat_platform_priority(platform: str, dt_str: str) -> int:
    """Rank Collection-2 Landsat platforms (0: L8/9, 1: L5 or L7 SLC-on, 2: L7 SLC-off)."""
    plat = str(platform or "").strip().lower()
    if plat in ("landsat-9", "landsat-8"):
        return 0
    if plat == "landsat-5":
        return 1
    if plat == "landsat-7":
        return 1 if (dt_str and dt_str < "2003-05-31") else 2
    return 3


def mask_landsat_qa_pixel(qa_array: np.ndarray) -> np.ndarray:
    invalid_bits = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)
    return (qa_array.astype(np.int32) & invalid_bits) == 0


def _search_s2_stac(
    bbox_wgs84: Sequence[float],
    start_date: str,
    end_date: str,
    max_cloud_pct: float = 60.0,
    max_dates: int = 5,
    session: Optional[requests.Session] = None,
    exclude_months: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    http = session or get_stac_http_session()
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    excl_list = normalize_exclude_months(exclude_months)
    excl_set = set(excl_list)
    segments = split_date_window_excluding_months(start_date, end_date, excl_list)
    features: List[Dict[str, Any]] = []
    for seg_start, seg_end in segments:
        payload: Dict[str, Any] = {
            "collections": [S2_COLLECTION],
            "bbox": [min_lon, min_lat, max_lon, max_lat],
            "datetime": f"{seg_start}T00:00:00Z/{seg_end}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": float(max_cloud_pct)}},
            "limit": 50,
        }
        next_url: Optional[str] = STAC_SEARCH_URL
        next_body: Optional[Dict[str, Any]] = payload
        next_method = "POST"
        for _ in range(15):
            if next_url is None:
                break
            if session is None:
                _rate_limit_host("element84", 0.10)
            resp = (
                http.post(next_url, json=next_body, timeout=30)
                if next_method == "POST"
                else http.get(next_url, timeout=30)
            )
            resp.raise_for_status()
            data = resp.json()
            page_feats = data.get("features") or []
            features.extend(page_feats)
            next_link = next((lk for lk in (data.get("links") or []) if lk.get("rel") == "next" and lk.get("href")), None)
            if next_link is None or not page_feats:
                break
            next_url = next_link["href"]
            next_method = str(next_link.get("method", "GET")).upper()
            next_body = next_link.get("body") if next_method == "POST" else None

    grouped: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for feat in features:
        assets = feat.get("assets") or {}
        if not all(
            b in assets and (assets[b].get("href") or "").lower().endswith((".tif", ".tiff"))
            for b in S2_BANDS
        ):
            continue
        props = feat.get("properties") or {}
        dt_str = str(props.get("datetime") or "")[:10]
        if not dt_str:
            continue
        if excl_set:
            try:
                if int(dt_str[5:7]) in excl_set:
                    continue
            except (ValueError, IndexError):
                continue
        tile_id = str(props.get("grid:code") or props.get("s2:granule_id") or props.get("title") or "TILE")
        cloud = float(props.get("eo:cloud_cover", 100.0))
        bucket = grouped.setdefault(dt_str, {})
        if tile_id not in bucket or cloud < float((bucket[tile_id].get("properties") or {}).get("eo:cloud_cover", 100.0)):
            bucket[tile_id] = feat

    ranked = sorted(
        grouped.items(),
        key=lambda kv: (-len(kv[1]), float(np.mean([float((f.get("properties") or {}).get("eo:cloud_cover", 100.0)) for f in kv[1].values()]))),
    )
    selected_dates = [dt for dt, _ in ranked[:max_dates]]
    return {
        "selected_dates": selected_dates,
        "scenes_by_date": {dt: list(grouped[dt].values()) for dt in selected_dates},
    }


def _resample_alg_for_band(band_name: Optional[str] = None, is_categorical: bool = False) -> int:
    """Use NearestNeighbour for categorical/mask/QA bands and Bilinear for continuous bands."""
    if is_categorical:
        return gdal.GRA_NearestNeighbour
    if band_name and str(band_name).strip().lower() in _CATEGORICAL_BAND_NAMES:
        return gdal.GRA_NearestNeighbour
    return gdal.GRA_Bilinear


def _extract_s2_scale_offset(
    asset_meta: Optional[Dict[str, Any]] = None,
    feat_props: Optional[Dict[str, Any]] = None,
    dt_str: Optional[str] = None,
) -> Tuple[float, float]:
    """
    Resolve effective (scale, offset) for Sentinel-2 L2A reflectance harmonization.

    Guards against double-subtracting the `-0.1` (`-1000` DN) Processing Baseline
    04.00+ BOA offset when `earthsearch:boa_offset_applied` is True.
    """
    meta = asset_meta or {}
    props = feat_props or {}
    raster_bands = meta.get("raster:bands")
    band_info: Dict[str, Any] = {}
    if isinstance(raster_bands, list) and raster_bands and isinstance(raster_bands[0], dict):
        band_info = raster_bands[0]

    scale = float(band_info.get("scale", 0.0001))
    boa_applied = props.get("earthsearch:boa_offset_applied", None)

    if boa_applied is True:
        offset = 0.0
    elif "offset" in band_info:
        raw_off = float(band_info["offset"])
        offset = raw_off * scale if abs(raw_off) > 10.0 else raw_off
    elif boa_applied is False:
        try:
            pb_val = float(props.get("s2:processing_baseline", 0.0))
        except (TypeError, ValueError):
            pb_val = 0.0
        if pb_val >= 4.0:
            offset = -0.1
        elif dt_str and len(dt_str) >= 7:
            try:
                offset = -0.1 if (int(dt_str[:4]), int(dt_str[5:7])) >= (2022, 1) else 0.0
            except ValueError:
                offset = 0.0
        else:
            offset = 0.0
    else:
        offset = 0.0
    return scale, offset


def harmonize_s2_reflectance(
    raw_dn: np.ndarray,
    asset_meta: Optional[Dict[str, Any]] = None,
    feat_props: Optional[Dict[str, Any]] = None,
    dt_str: Optional[str] = None,
) -> np.ndarray:
    """
    Convert Sentinel-2 L2A raw DN or already-scaled reflectance to float32 in [0.0001, 1.0].

    Guards against double-subtracting `-0.1` when `earthsearch:boa_offset_applied` is True
    or when the input array already holds scaled reflectance floats in `(0, 2.0]`.
    """
    raw_arr = np.asarray(raw_dn)
    raw_f = raw_arr.astype(np.float32)
    valid = np.isfinite(raw_f) & (raw_f > 0.0)
    out = np.full(raw_f.shape, np.nan, dtype=np.float32)
    if not np.any(valid):
        return out

    max_pos = float(np.nanmax(raw_f[valid]))
    # Already-scaled reflectance floats (e.g. [0.0, 1.0]) must not be divided by 10000 or offset again
    if np.issubdtype(raw_arr.dtype, np.floating) and max_pos <= 2.0:
        out[valid] = np.clip(raw_f[valid], 0.0001, 1.0)
        return out

    scale, offset = _extract_s2_scale_offset(asset_meta, feat_props, dt_str=dt_str)
    out[valid] = np.clip(raw_f[valid] * scale + offset, 0.0001, 1.0)
    return out


def _warp_cog_to_grid(
    href: str,
    grid: GridSpec,
    resample: Optional[int] = None,
    src_nodata: float = 0.0,
    band_name: Optional[str] = None,
    is_categorical: bool = False,
    max_retries: int = 5,
    retry_delay_s: float = 1.5,
    backpressure_flag: Optional[List[bool]] = None,
) -> Optional[np.ndarray]:
    configure_gdal_vsicurl()
    eff_resample = (
        gdal.GRA_NearestNeighbour
        if (is_categorical or (band_name and band_name.strip().lower() in _CATEGORICAL_BAND_NAMES))
        else (resample if resample is not None else _resample_alg_for_band(band_name, is_categorical=False))
    )
    is_local = os.path.exists(href)
    src = href if (href.startswith(("/vsicurl/", "/vsimem/")) or is_local) else f"/vsicurl/{href}"
    is_remote = src.startswith("/vsicurl/") or href.startswith(("http://", "https://"))
    xmin, ymin, xmax, ymax = grid.bounds
    attempts = max(1, int(max_retries)) if is_remote else 1
    for attempt in range(attempts):
        ds = None
        last_err: Optional[Exception] = None
        try:
            ds = gdal.Warp(
                "",
                src,
                format="MEM",
                dstSRS=grid.epsg_str,
                outputBounds=[xmin, ymin, xmax, ymax],
                width=int(grid.width),
                height=int(grid.height),
                resampleAlg=eff_resample,
                srcNodata=src_nodata,
                dstNodata=src_nodata,
            )
            if ds is not None:
                arr = ds.GetRasterBand(1).ReadAsArray()
                if arr is not None:
                    return arr
        except Exception as exc:
            last_err = exc
        finally:
            ds = None
        if attempt < attempts - 1:
            if is_remote and backpressure_flag is not None:
                backpressure_flag[0] = True
            delay = float(retry_delay_s) * (2 ** attempt) + random.uniform(0.05, 0.35)
            if is_remote:
                logger.warning(
                    "GDAL remote read failed for band %s (attempt %d/%d): %s; retrying in %.1fs",
                    band_name or "raster",
                    attempt + 1,
                    attempts,
                    last_err or "empty raster",
                    delay,
                )
            time.sleep(delay)
    if is_remote:
        if backpressure_flag is not None:
            backpressure_flag[0] = True
        logger.warning(
            "GDAL remote read failed after %d attempt(s) for band %s (%s).",
            attempts,
            band_name or "raster",
            href,
        )
    return None


def _otsu_256(vals: np.ndarray, rail_min: float, rail_max: float, fallback: float = 0.0) -> Tuple[float, float]:
    clean = vals[np.isfinite(vals)]
    if clean.size < 64:
        return float(fallback), float(fallback)
    hist, edges = np.histogram(clean, bins=256, range=(-1.0, 1.0))
    hist = hist.astype(np.float64)
    total = float(clean.size)
    centers = 0.5 * (edges[:-1] + edges[1:])
    sum_total = float(np.dot(np.arange(256), hist))
    w_bg = 0.0
    s_bg = 0.0
    best_var = -1.0
    best_t = fallback
    for i in range(256):
        w_bg += hist[i]
        if w_bg <= 0.0:
            continue
        w_fg = total - w_bg
        if w_fg <= 0.0:
            break
        s_bg += i * hist[i]
        m_bg = s_bg / w_bg
        m_fg = (sum_total - s_bg) / w_fg
        var = w_bg * w_fg * (m_bg - m_fg) ** 2
        if var > best_var:
            best_var = var
            best_t = float(centers[i])
    clamped = float(np.clip(best_t, rail_min, rail_max))
    return best_t, clamped


def _write_10band_mask_tif(
    out_tif_path: str,
    grid: GridSpec,
    bands: Dict[str, np.ndarray],
) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_tif_path)), exist_ok=True)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(grid.crs_epsg))
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(
        out_tif_path,
        int(grid.width),
        int(grid.height),
        len(MASK_BAND_NAMES),
        gdal.GDT_Int16,
        options=["COMPRESS=LZW", "TILED=YES"],
    )
    ds.SetGeoTransform(grid.gt)
    ds.SetProjection(srs.ExportToWkt())
    for idx, bname in enumerate(MASK_BAND_NAMES, start=1):
        rb = ds.GetRasterBand(idx)
        rb.SetDescription(bname)
        arr = bands[bname]
        if bname in ("MNDWI", "NDVI", "BSI"):
            scaled = np.where(np.isfinite(arr), np.clip(arr * 10000.0, -32767, 32767), -32768).astype(np.int16)
            rb.SetNoDataValue(-32768)
            rb.WriteArray(scaled)
        else:
            rb.SetNoDataValue(0 if bname == "n_obs" else 255)
            rb.WriteArray(arr.astype(np.int16))
    ds.FlushCache()
    ds = None
    return out_tif_path


def _write_2band_compact_mask_tif(
    out_tif_path: str,
    grid: GridSpec,
    water: np.ndarray,
    n_obs: np.ndarray,
) -> str:
    """Write a compact 2-band Byte GeoTIFF (``water``, ``n_obs``) with DEFLATE+PREDICTOR=2."""
    os.makedirs(os.path.dirname(os.path.abspath(out_tif_path)), exist_ok=True)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(grid.crs_epsg))
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(
        out_tif_path,
        int(grid.width),
        int(grid.height),
        2,
        gdal.GDT_Byte,
        options=["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES"],
    )
    ds.SetGeoTransform(grid.gt)
    ds.SetProjection(srs.ExportToWkt())

    rb_w = ds.GetRasterBand(1)
    rb_w.SetDescription("water")
    rb_w.SetNoDataValue(255)
    rb_w.WriteArray((np.asarray(water) > 0).astype(np.uint8))

    rb_n = ds.GetRasterBand(2)
    rb_n.SetDescription("n_obs")
    rb_n.SetNoDataValue(255)
    rb_n.WriteArray(np.clip(np.asarray(n_obs), 0, 254).astype(np.uint8))

    ds.FlushCache()
    ds = None
    return out_tif_path


def _write_stage_rasters(
    stage_dir: str,
    label: str,
    year: int,
    grid: GridSpec,
    *,
    raw_rgb: np.ndarray,
    scl_qa: np.ndarray,
    n_obs: np.ndarray,
    hls_infill_mask: np.ndarray,
    mndwi: np.ndarray,
    ndwi: np.ndarray,
    ndvi: np.ndarray,
    swir16: np.ndarray,
    awei_sh: np.ndarray,
    otsu_global: np.ndarray,
    otsu_clamped: np.ndarray,
    t_global: float,
    t_raw: float,
    t_used: float,
    ndvi_core_threshold: float,
    ndvi_edge_threshold: float,
) -> Dict[str, str]:
    """
    Persist opt-in Stage 1-3 diagnostic GeoTIFFs for a single tile (for paper figures
    and visual QA proofs). Off by default to preserve ``stream_cleanup`` disk savings.
    """
    os.makedirs(stage_dir, exist_ok=True)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(grid.crs_epsg))
    wkt = srs.ExportToWkt()
    drv = gdal.GetDriverByName("GTiff")
    opts = ["COMPRESS=DEFLATE", "TILED=YES"]

    def _save_arr(key: str, arr: np.ndarray, gdal_type: int, nodata: Optional[float] = None) -> str:
        out_p = os.path.join(stage_dir, f"{label}_{year}_{key}.tif")
        n_bands = 1 if arr.ndim == 2 else int(arr.shape[0])
        ds = drv.Create(out_p, grid.width, grid.height, n_bands, gdal_type, options=opts)
        ds.SetGeoTransform(grid.gt)
        ds.SetProjection(wkt)
        if arr.ndim == 2:
            b = ds.GetRasterBand(1)
            b.WriteArray(arr)
            if nodata is not None:
                b.SetNoDataValue(float(nodata))
        else:
            for idx in range(n_bands):
                b = ds.GetRasterBand(idx + 1)
                b.WriteArray(arr[idx])
                if nodata is not None:
                    b.SetNoDataValue(float(nodata))
        ds.FlushCache()
        ds = None
        return out_p

    outputs: Dict[str, str] = {
        "raw_rgb": _save_arr("raw_rgb", np.asarray(raw_rgb, dtype=np.float32), gdal.GDT_Float32, nodata=float("nan")),
        "scl_qa": _save_arr("scl_qa", np.asarray(scl_qa, dtype=np.uint8), gdal.GDT_Byte, nodata=0),
        "n_obs": _save_arr("n_obs", np.asarray(n_obs, dtype=np.int16), gdal.GDT_Int16, nodata=0),
        "hls_infill_mask": _save_arr("hls_infill_mask", np.asarray(hls_infill_mask, dtype=np.uint8), gdal.GDT_Byte),
        "mndwi": _save_arr("mndwi", np.asarray(mndwi, dtype=np.float32), gdal.GDT_Float32, nodata=float("nan")),
        "ndwi": _save_arr("ndwi", np.asarray(ndwi, dtype=np.float32), gdal.GDT_Float32, nodata=float("nan")),
        "ndvi": _save_arr("ndvi", np.asarray(ndvi, dtype=np.float32), gdal.GDT_Float32, nodata=float("nan")),
        "swir16": _save_arr("swir16", np.asarray(swir16, dtype=np.float32), gdal.GDT_Float32, nodata=float("nan")),
        "awei_sh": _save_arr("awei_sh", np.asarray(awei_sh, dtype=np.float32), gdal.GDT_Float32, nodata=float("nan")),
        "otsu_global": _save_arr("otsu_global", np.asarray(otsu_global, dtype=np.uint8), gdal.GDT_Byte),
        "otsu_clamped": _save_arr("otsu_clamped", np.asarray(otsu_clamped, dtype=np.uint8), gdal.GDT_Byte),
    }
    manifest_path = os.path.join(stage_dir, f"{label}_{year}_stage_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump(
            {
                "label": label,
                "year": int(year),
                "crs": grid.epsg_str,
                "res_m": float(grid.res_m),
                "mndwi_threshold_global_unclamped": round(float(t_global), 4),
                "mndwi_threshold_raw": round(float(t_raw), 4),
                "mndwi_threshold_used": round(float(t_used), 4),
                "ndvi_threshold_used": round(float(ndvi_core_threshold), 4),
                "ndvi_edge_threshold_used": round(float(ndvi_edge_threshold), 4),
                "rasters": {k: os.path.basename(v) for k, v in outputs.items()},
            },
            mf,
            indent=2,
        )
    outputs["manifest"] = manifest_path
    return outputs


def compute_water_seeded_otsu_mask(
    mndwi: np.ndarray,
    ndvi: np.ndarray,
    b11: np.ndarray,
    n_obs: np.ndarray,
    grid: GridSpec,
    guide_line_3857: Optional[LineString] = None,
    rail_mndwi: Tuple[float, float] = (-0.08, 0.15),
    water_offset: float = 0.0,
    corridor_seed_radius_m: float = 6000.0,
    seed_radius_m: float = 250.0,
    ndwi: Optional[np.ndarray] = None,
    awei_sh: Optional[np.ndarray] = None,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    guide_crs: str = "EPSG:3857",
    ndvi_core_threshold: float = DEFAULT_NDVI_CORE_THRESHOLD,
    ndvi_edge_threshold: float = DEFAULT_NDVI_EDGE_THRESHOLD,
) -> Tuple[np.ndarray, float, float]:
    """
    Corridor-anchored water-seeded Otsu thresholding with 2-tier 8-connected hysteresis,
    aligned with `stage03_adaptive_otsu_and_terrain.py`.
    """
    shape_2d = mndwi.shape
    valid = (np.asarray(n_obs) > 0) & np.isfinite(mndwi) & np.isfinite(ndvi)
    b11_ok = np.isfinite(b11)

    corridor_mask = np.ones(shape_2d, dtype=bool)
    if guide_line_3857 is not None and not guide_line_3857.is_empty:
        tf_3857_to_utm = pyproj.Transformer.from_crs(guide_crs, grid.epsg_str, always_xy=True).transform
        guide_utm = shp_transform(tf_3857_to_utm, guide_line_3857)
        guide_px = np.zeros(shape_2d, dtype=bool)
        if not guide_utm.is_empty and guide_utm.length > 0:
            n_samp = max(20, int(guide_utm.length / 100.0))
            for i in range(n_samp + 1):
                pt = guide_utm.interpolate(guide_utm.length * i / n_samp)
                px = int((pt.x - grid.gt[0]) / grid.gt[1])
                py = int((pt.y - grid.gt[3]) / grid.gt[5])
                if 0 <= px < grid.width and 0 <= py < grid.height:
                    guide_px[py, px] = True
        if np.any(guide_px):
            corridor_mask = (distance_transform_edt(~guide_px) * grid.res_m) <= float(corridor_seed_radius_m)

    base_seed = (ndvi < 0.15) & b11_ok & (b11 < 0.18) & valid
    water_seed_core = (mndwi > 0.0) & base_seed & corridor_mask
    if int(np.count_nonzero(water_seed_core)) < 200:
        cand_fb = (mndwi > -0.05) & base_seed & corridor_mask
        if int(np.count_nonzero(cand_fb)) >= 200:
            water_seed_core = cand_fb
        else:
            global_core = (mndwi > 0.0) & base_seed
            water_seed_core = global_core if int(np.count_nonzero(global_core)) >= 200 else ((mndwi > -0.05) & base_seed)

    if np.any(water_seed_core):
        seed_mask = ((distance_transform_edt(~water_seed_core) * grid.res_m) <= float(seed_radius_m)) & valid
    else:
        seed_mask = np.zeros(shape_2d, dtype=bool)

    if int(np.count_nonzero(seed_mask)) > 200:
        otsu_vals = mndwi[seed_mask]
    elif np.any(corridor_mask & valid):
        otsu_vals = mndwi[corridor_mask & valid]
    else:
        otsu_vals = mndwi[valid]

    t_raw, t_clamped = _otsu_256(otsu_vals, rail_mndwi[0], rail_mndwi[1], fallback=0.0)
    t_used = float(t_clamped + water_offset)

    ndvi_clean = np.nan_to_num(ndvi, nan=0.0)
    use_ensemble = is_ensemble_water_method(water_index_method)
    if use_ensemble and (awei_sh is not None or ndwi is not None):
        awei_ok = np.isfinite(awei_sh) & (awei_sh > -0.02) if awei_sh is not None else np.ones_like(valid, dtype=bool)
        ndwi_ok = np.isfinite(ndwi) & (ndwi > -0.05) if ndwi is not None else np.zeros_like(valid, dtype=bool)
        # Turbid rivers can dip slightly negative in NDWI while staying positive in MNDWI + AWEIsh;
        # dark terrain/cloud shadows fail AWEIsh <= -0.02 unless MNDWI is overwhelmingly strong.
        ensemble_guard = (awei_ok | ndwi_ok) | (mndwi > max(0.35, float(t_used) + 0.25))
    else:
        ensemble_guard = np.ones_like(valid, dtype=bool)

    water_core = valid & (mndwi > t_used) & (ndvi_clean < float(ndvi_core_threshold)) & ensemble_guard
    t_low = max(float(rail_mndwi[0]), t_used - 0.05)
    candidates = valid & (mndwi > t_low) & (ndvi_clean < float(ndvi_edge_threshold)) & b11_ok & (b11 < 0.20) & ensemble_guard

    if np.any(water_core):
        lbl_arr, _ = ndimage_label(candidates | water_core, structure=np.ones((3, 3), dtype=np.int8))
        keep_lbls = np.unique(lbl_arr[water_core])
        keep_lbls = keep_lbls[keep_lbls > 0]
        water = (np.isin(lbl_arr, keep_lbls) & valid).astype(np.uint8)
    else:
        water = np.zeros(shape_2d, dtype=np.uint8)
    return water, float(t_raw), float(t_used)


def run_nogee_stac_tile(
    label: str,
    bbox_wgs84: Sequence[float],
    crs_epsg: int,
    start_date: str,
    end_date: str,
    out_dir: str,
    year: int,
    guide_line_3857: LineString,
    max_cloud_pct: float = 60.0,
    max_dates: int = 5,
    max_workers: int = 8,
    rail_mndwi: Tuple[float, float] = (-0.08, 0.15),
    water_offset: float = 0.0,
    enable_landsat_infill: bool = True,
    pc_subscription_key: str = "",
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    hls_harmonize: bool = True,
    min_corridor_missing_pct: float = 0.5,
    corridor_seed_radius_m: float = 6000.0,
    seed_radius_m: float = 250.0,
    guide_crs: str = "EPSG:3857",
    raster_storage_mode: str = "full",
    early_stop_coverage_pct: float = 99.0,
    min_scenes_early_stop: int = 2,
    target_resolution_m: Union[float, str] = 10.0,
    tile_half_width_m: Optional[float] = None,
    session: Optional[requests.Session] = None,
    stream_target_crs: Optional[Any] = None,
    stream_neg_controls: Optional[Sequence[Dict[str, Any]]] = None,
    stream_kernel_radius: Optional[int] = None,
    stream_min_area_m2: float = 15_000.0,
    sensor_type: Optional[str] = None,
    telemetry_cb: Optional[Callable[[str, float, bool, bool], None]] = None,
    exclude_months: Optional[Sequence[int]] = None,
    save_stage_rasters: bool = False,
    ndvi_core_threshold: float = DEFAULT_NDVI_CORE_THRESHOLD,
    ndvi_edge_threshold: float = DEFAULT_NDVI_EDGE_THRESHOLD,
) -> Tuple[str, str]:
    """
    Ingests Sentinel-2 L2A STAC COGs + optional Planetary Computer Landsat void infill
    and exports mask GeoTIFF (10-band ``full`` or 2-band Byte ``compact``) or streams
    directly to vectorized tile polygons (``stream_cleanup``) + companion config CSV.
    """
    storage_mode = normalize_raster_storage_mode(raster_storage_mode)
    excl_months = normalize_exclude_months(exclude_months)
    # Fail fast before checking cache or hitting the network if no days remain
    split_date_window_excluding_months(start_date, end_date, excl_months)
    res_m = resolve_tile_resolution_m(target_resolution_m, tile_half_width_m=tile_half_width_m)
    out_tif = os.path.join(out_dir, f"{label}_{year}_nogee_masks.tif")
    out_csv = os.path.join(out_dir, f"{label}_{year}_nogee_config.csv")
    out_poly_cache = os.path.join(out_dir, f"{label}_{year}_nogee_polys.geojson")
    out_stats_json = os.path.join(out_dir, f"{label}_{year}_nogee_stats.json")

    t_tile0 = time.perf_counter()
    if storage_mode == "stream_cleanup":
        if os.path.exists(out_poly_cache) and os.path.exists(out_csv):
            if _tile_cache_matches(out_csv, start_date=start_date, end_date=end_date, exclude_months=excl_months):
                logger.info("[STAC %s %d] Using cached stream_cleanup output: %s", label, year, out_poly_cache)
                return out_poly_cache, out_csv
            logger.info(
                "[STAC %s %d] Invalidating stale stream_cleanup cache (date window or exclude_months=%s changed).",
                label,
                year,
                excl_months,
            )
    elif os.path.exists(out_tif) and os.path.exists(out_csv):
        if _tile_cache_matches(out_csv, start_date=start_date, end_date=end_date, exclude_months=excl_months):
            logger.info("[STAC %s %d] Using cached %s raster: %s", label, year, storage_mode, out_tif)
            return out_tif, out_csv
        logger.info(
            "[STAC %s %d] Invalidating stale %s cache (date window or exclude_months=%s changed).",
            label,
            year,
            storage_mode,
            excl_months,
        )

    http = session or get_stac_http_session()
    grid = compute_snapped_utm_grid(bbox_wgs84, crs_epsg=crs_epsg, res_m=res_m)
    _st_low = str(sensor_type or "").strip().lower()
    use_landsat_primary = (int(year) < 2016) or (
        "landsat" in _st_low and "sentinel" not in _st_low and "auto" not in _st_low
    )
    telem_provider = "pc" if use_landsat_primary else "s2"
    bp_flag: List[bool] = [False]
    tile_ok = True
    try:
        return _run_nogee_stac_tile_body(
            label=label,
            bbox_wgs84=bbox_wgs84,
            crs_epsg=crs_epsg,
            start_date=start_date,
            end_date=end_date,
            out_dir=out_dir,
            year=year,
            guide_line_3857=guide_line_3857,
            max_cloud_pct=max_cloud_pct,
            max_dates=max_dates,
            max_workers=max_workers,
            rail_mndwi=rail_mndwi,
            water_offset=water_offset,
            enable_landsat_infill=enable_landsat_infill,
            pc_subscription_key=pc_subscription_key,
            water_index_method=water_index_method,
            hls_harmonize=hls_harmonize,
            min_corridor_missing_pct=min_corridor_missing_pct,
            corridor_seed_radius_m=corridor_seed_radius_m,
            seed_radius_m=seed_radius_m,
            guide_crs=guide_crs,
            raster_storage_mode=raster_storage_mode,
            early_stop_coverage_pct=early_stop_coverage_pct,
            min_scenes_early_stop=min_scenes_early_stop,
            target_resolution_m=target_resolution_m,
            tile_half_width_m=tile_half_width_m,
            http=http,
            use_host_rate_limit=(session is None),
            grid=grid,
            use_landsat_primary=use_landsat_primary,
            storage_mode=storage_mode,
            out_tif=out_tif,
            out_csv=out_csv,
            out_poly_cache=out_poly_cache,
            out_stats_json=out_stats_json,
            t_tile0=t_tile0,
            stream_target_crs=stream_target_crs,
            stream_neg_controls=stream_neg_controls,
            stream_kernel_radius=stream_kernel_radius,
            stream_min_area_m2=stream_min_area_m2,
            sensor_type=sensor_type,
            bp_flag=bp_flag,
            exclude_months=excl_months,
            save_stage_rasters=bool(save_stage_rasters),
            ndvi_core_threshold=float(ndvi_core_threshold),
            ndvi_edge_threshold=float(ndvi_edge_threshold),
        )
    except Exception:
        tile_ok = False
        bp_flag[0] = True
        raise
    finally:
        if telemetry_cb is not None:
            try:
                telemetry_cb(telem_provider, time.perf_counter() - t_tile0, tile_ok, bool(bp_flag[0]))
            except Exception:
                pass


def _run_nogee_stac_tile_body(
    *,
    label: str,
    bbox_wgs84: Sequence[float],
    crs_epsg: int,
    start_date: str,
    end_date: str,
    out_dir: str,
    year: int,
    guide_line_3857: LineString,
    max_cloud_pct: float,
    max_dates: int,
    max_workers: int,
    rail_mndwi: Tuple[float, float],
    water_offset: float,
    enable_landsat_infill: bool,
    pc_subscription_key: str,
    water_index_method: str,
    hls_harmonize: bool,
    min_corridor_missing_pct: float,
    corridor_seed_radius_m: float,
    seed_radius_m: float,
    guide_crs: str,
    raster_storage_mode: str,
    early_stop_coverage_pct: float,
    min_scenes_early_stop: int,
    target_resolution_m: Union[float, str],
    tile_half_width_m: Optional[float],
    http: requests.Session,
    use_host_rate_limit: bool,
    grid: GridSpec,
    use_landsat_primary: bool,
    storage_mode: str,
    out_tif: str,
    out_csv: str,
    out_poly_cache: str,
    out_stats_json: str,
    t_tile0: float,
    stream_target_crs: Optional[Any],
    stream_neg_controls: Optional[Sequence[Dict[str, Any]]],
    stream_kernel_radius: Optional[int],
    stream_min_area_m2: float,
    sensor_type: Optional[str],
    bp_flag: List[bool],
    exclude_months: Optional[Sequence[int]] = None,
    save_stage_rasters: bool = False,
    ndvi_core_threshold: float = DEFAULT_NDVI_CORE_THRESHOLD,
    ndvi_edge_threshold: float = DEFAULT_NDVI_EDGE_THRESHOLD,
) -> Tuple[str, str]:
    excl_months = normalize_exclude_months(exclude_months)
    excl_set = set(excl_months)
    selected_dates_used: List[str] = []
    if use_landsat_primary:
        logger.info(
            "[STAC %s %d] Primary Landsat C2 L2 mode (%s): skipping S2 search.",
            label,
            year,
            "pre-2016 epoch" if int(year) < 2016 else f"sensor_type={sensor_type!r}",
        )
        n_selected_dates = 0
        n_selected_scenes = 0
        search = {"selected_dates": [], "scenes_by_date": {}}
    else:
        logger.info(
            "[STAC %s %d] Grid %dx%d px (%.1fm, %s) | Searching Sentinel-2 L2A (%s..%s, exclude_months=%s, cloud < %.0f%%)...",
            label,
            year,
            grid.width,
            grid.height,
            grid.res_m,
            grid.epsg_str,
            start_date,
            end_date,
            excl_months,
            float(max_cloud_pct),
        )
        search = _search_s2_stac(
            bbox_wgs84,
            start_date,
            end_date,
            max_cloud_pct=max_cloud_pct,
            max_dates=max_dates,
            session=http,
            exclude_months=excl_months,
        )
        n_selected_dates = len(search["selected_dates"])
        n_selected_scenes = sum(len(v) for v in search["scenes_by_date"].values())
        if n_selected_dates == 0:
            logger.warning("[STAC %s %d] No Sentinel-2 L2A dates matched search criteria.", label, year)
        else:
            logger.info(
                "[STAC %s %d] Selected %d date(s) (%d scene(s) total, max_dates=%d).",
                label,
                year,
                n_selected_dates,
                n_selected_scenes,
                int(max_dates),
            )

    corridor_mask = _rasterize_corridor_mask(
        guide_line_3857,
        grid,
        buffer_m=float(corridor_seed_radius_m),
        guide_crs=guide_crs,
    )
    has_corridor = corridor_mask is not None and bool(np.any(corridor_mask))
    shape_2d = (grid.height, grid.width)
    covered_mask = np.zeros(shape_2d, dtype=bool)

    per_band: Dict[str, List[np.ndarray]] = {b: [] for b in OPTICAL_BANDS}
    n_scenes = 0
    dates_scanned = 0
    stage_raw_rgb: Optional[np.ndarray] = None
    stage_scl_qa: Optional[np.ndarray] = None
    stage_hls_infill_mask: Optional[np.ndarray] = np.zeros(shape_2d, dtype=np.uint8) if save_stage_rasters else None

    for dt_str in search["selected_dates"]:
        dates_scanned += 1
        scenes = search["scenes_by_date"][dt_str]
        logger.info(
            "[STAC %s %d] Date %d/%d (%s): streaming %d Sentinel-2 scene(s)...",
            label,
            year,
            dates_scanned,
            n_selected_dates,
            dt_str,
            len(scenes),
        )
        date_bands: Dict[str, List[np.ndarray]] = {b: [] for b in OPTICAL_BANDS}
        for feat in scenes:
            assets = feat.get("assets") or {}
            feat_props = feat.get("properties") or {}
            scl = _warp_cog_to_grid(
                assets["scl"]["href"],
                grid,
                gdal.GRA_NearestNeighbour,
                src_nodata=0.0,
                band_name="scl",
                is_categorical=True,
                backpressure_flag=bp_flag,
            )
            if scl is None:
                continue
            if save_stage_rasters:
                scl_u8 = np.asarray(scl, dtype=np.uint8)
                if stage_scl_qa is None:
                    stage_scl_qa = scl_u8.copy()
                else:
                    fill_scl = (stage_scl_qa == 0) & (scl_u8 > 0)
                    if np.any(fill_scl):
                        stage_scl_qa[fill_scl] = scl_u8[fill_scl]
            clear = ~np.isin(scl, _SCL_INVALID_WITH_CIRRUS)
            del scl
            if not np.any(clear):
                continue

            def _fetch_b(bname: str) -> Tuple[str, Optional[np.ndarray]]:
                alg = _resample_alg_for_band(bname, is_categorical=False)
                arr = _warp_cog_to_grid(
                    assets[bname]["href"],
                    grid,
                    alg,
                    src_nodata=0.0,
                    band_name=bname,
                    backpressure_flag=bp_flag,
                )
                return bname, arr

            sc_arrs: Dict[str, np.ndarray] = {}
            with ThreadPoolExecutor(max_workers=min(len(OPTICAL_BANDS), max(1, int(max_workers)))) as pool:
                for bname, arr in pool.map(_fetch_b, OPTICAL_BANDS):
                    if arr is not None:
                        refl = harmonize_s2_reflectance(
                            arr,
                            asset_meta=assets.get(bname),
                            feat_props=feat_props,
                            dt_str=dt_str,
                        )
                        if save_stage_rasters and bname in ("red", "green", "blue"):
                            sc_arrs[f"_raw_{bname}"] = refl.copy()
                        refl[~clear] = np.nan
                        sc_arrs[bname] = refl
            if save_stage_rasters and all(f"_raw_{k}" in sc_arrs for k in ("red", "green", "blue")):
                raw_stack = (
                    sc_arrs.pop("_raw_red"),
                    sc_arrs.pop("_raw_green"),
                    sc_arrs.pop("_raw_blue"),
                )
                if stage_raw_rgb is None:
                    stage_raw_rgb = np.stack(raw_stack, axis=0).astype(np.float32, copy=True)
                else:
                    for ci, ch_arr in enumerate(raw_stack):
                        fill_rgb = (~np.isfinite(stage_raw_rgb[ci])) & np.isfinite(ch_arr)
                        if np.any(fill_rgb):
                            stage_raw_rgb[ci][fill_rgb] = ch_arr[fill_rgb]
            else:
                for k in ("_raw_red", "_raw_green", "_raw_blue"):
                    sc_arrs.pop(k, None)
            if len(sc_arrs) == len(OPTICAL_BANDS):
                n_scenes += 1
                for b in OPTICAL_BANDS:
                    date_bands[b].append(sc_arrs[b])

        if date_bands["green"]:
            selected_dates_used.append(dt_str)
        for b in OPTICAL_BANDS:
            if date_bands[b]:
                mosaic = _chunked_nanmedian(date_bands[b])
                date_bands[b].clear()
                per_band[b].append(mosaic)
                if b == "green":
                    covered_mask |= np.isfinite(mosaic)

        cov_pct = (
            100.0 * float(np.mean(covered_mask[corridor_mask]))
            if has_corridor
            else 100.0 * float(np.mean(covered_mask))
        )
        logger.info(
            "[STAC %s %d] Date %s finished (valid scenes=%d, corridor coverage=%.1f%%).",
            label,
            year,
            dt_str,
            n_scenes,
            cov_pct,
        )

        min_early_scenes = max(1, int(min_scenes_early_stop))
        if (
            early_stop_coverage_pct is not None
            and 0.0 < float(early_stop_coverage_pct) <= 100.0
            and len(per_band["green"]) >= min_early_scenes
            and n_scenes >= min_early_scenes
            and cov_pct >= float(early_stop_coverage_pct)
        ):
            logger.info(
                "[STAC %s %d] Early-stop triggered at %.1f%% coverage (>= %.1f%%).",
                label,
                year,
                cov_pct,
                float(early_stop_coverage_pct),
            )
            break

    comp: Dict[str, np.ndarray] = {}
    n_obs = np.zeros(shape_2d, dtype=np.int16)
    if per_band["green"]:
        for arr in per_band["green"]:
            n_obs += np.isfinite(arr)
        for b in OPTICAL_BANDS:
            comp[b] = _chunked_nanmedian(per_band[b])
            per_band[b].clear()
    else:
        for b in OPTICAL_BANDS:
            comp[b] = np.full(shape_2d, np.nan, dtype=np.float32)

    # Planetary Computer Landsat fallback (primary for pre-2016 / explicit Landsat / n_scenes==0, or void-infill)
    if has_corridor:
        missing_pct = float(np.mean(n_obs[corridor_mask] == 0)) * 100.0
    else:
        missing_pct = float(np.mean(n_obs == 0)) * 100.0
    is_primary_landsat = use_landsat_primary or (n_scenes == 0)
    if is_primary_landsat or (enable_landsat_infill and missing_pct >= float(min_corridor_missing_pct)):
        logger.info(
            "[STAC %s %d] %s (void=%.2f%%); querying Planetary Computer Landsat C2 L2 (5/7/8/9)...",
            label,
            year,
            "Primary Landsat C2 L2 mode" if is_primary_landsat else "Corridor void infill",
            missing_pct,
        )
        try:
            headers = {"Ocp-Apim-Subscription-Key": pc_subscription_key} if pc_subscription_key else {}
            ls_segments = split_date_window_excluding_months(start_date, end_date, excl_months)
            raw_feats: List[Dict[str, Any]] = []
            any_ls_ok = False
            for seg_start, seg_end in ls_segments:
                if use_host_rate_limit:
                    _rate_limit_host("planetarycomputer", 0.25)
                r = http.post(
                    PC_STAC_SEARCH_URL,
                    json={
                        "collections": ["landsat-c2-l2"],
                        "bbox": [float(v) for v in bbox_wgs84],
                        "datetime": f"{seg_start}T00:00:00Z/{seg_end}T23:59:59Z",
                        "query": {
                            "platform": {"in": ["landsat-9", "landsat-8", "landsat-5", "landsat-7"]},
                            "eo:cloud_cover": {"lt": float(max_cloud_pct)},
                        },
                        "limit": 50,
                    },
                    headers=headers,
                    timeout=30,
                )
                if r.status_code == 200:
                    any_ls_ok = True
                    raw_feats.extend(r.json().get("features", []))
                else:
                    if int(r.status_code) in (429, 502, 503, 504):
                        bp_flag[0] = True
                    logger.warning(
                        "[STAC %s %d] Landsat C2 L2 search (%s..%s) returned HTTP %s.",
                        label,
                        year,
                        seg_start,
                        seg_end,
                        r.status_code,
                    )
            if any_ls_ok:
                grouped_ls: Dict[str, Dict[str, Dict[str, Any]]] = {}
                for feat in raw_feats:
                    props = feat.get("properties") or {}
                    dt_str = str(props.get("datetime") or "")[:10]
                    if not dt_str:
                        continue
                    if excl_set:
                        try:
                            if int(dt_str[5:7]) in excl_set:
                                continue
                        except (ValueError, IndexError):
                            continue
                    wrs_key = (
                        f"{props.get('landsat:wrs_path', '')}_{props.get('landsat:wrs_row', '')}".strip("_")
                        or str(feat.get("id") or "SCENE")
                    )
                    plat = str(props.get("platform") or "")
                    cld = float(props.get("eo:cloud_cover", 100.0))
                    rank_key = (_landsat_platform_priority(plat, dt_str), cld)
                    bucket = grouped_ls.setdefault(dt_str, {})
                    if wrs_key not in bucket:
                        bucket[wrs_key] = (rank_key, feat)
                    elif rank_key < bucket[wrs_key][0]:
                        bucket[wrs_key] = (rank_key, feat)

                ranked_dates_ls = sorted(
                    grouped_ls.items(),
                    key=lambda kv: (
                        min(v[0][0] for v in kv[1].values()),
                        -len(kv[1]),
                        float(np.mean([v[0][1] for v in kv[1].values()])),
                    ),
                )
                sas = _get_pc_sas_token(http, pc_subscription_key=pc_subscription_key, use_cache=use_host_rate_limit)
                ls_map = (("blue", "blue"), ("green", "green"), ("red", "red"), ("nir", "nir08"), ("swir16", "swir16"))

                if ranked_dates_ls and sas:
                    if is_primary_landsat:
                        top_pri = min(v[0][0] for _, v in ranked_dates_ls[0][1].items())
                        ls_max_dates = max(int(max_dates), 6) if top_pri >= 2 else int(max_dates)
                        ls_min_early = max(int(min_scenes_early_stop), 3) if top_pri >= 2 else max(1, int(min_scenes_early_stop))
                        ls_per_band: Dict[str, List[np.ndarray]] = {b: [] for b in OPTICAL_BANDS}
                        ls_cov_mask = np.zeros(shape_2d, dtype=bool)
                        dates_used = 0
                        ls_scenes_used = 0

                        for dt_str, bucket in ranked_dates_ls[:ls_max_dates]:
                            date_ls: Dict[str, List[np.ndarray]] = {b: [] for b in OPTICAL_BANDS}
                            for _, feat in bucket.values():
                                assets = feat.get("assets") or {}
                                qa_h = (assets.get("qa_pixel") or {}).get("href")
                                if not qa_h:
                                    continue
                                sep = "&" if "?" in qa_h else "?"
                                qa_arr = _warp_cog_to_grid(
                                    f"{qa_h}{sep}{sas}",
                                    grid,
                                    gdal.GRA_NearestNeighbour,
                                    src_nodata=1.0,
                                    band_name="qa_pixel",
                                    backpressure_flag=bp_flag,
                                )
                                if qa_arr is None:
                                    continue
                                ok = mask_landsat_qa_pixel(qa_arr)
                                del qa_arr
                                if not np.any(ok):
                                    continue

                                def _fetch_ls(pair: Tuple[str, str]) -> Tuple[str, Optional[np.ndarray]]:
                                    bk, pc_k = pair
                                    bh = (assets.get(pc_k) or {}).get("href")
                                    if not bh:
                                        return bk, None
                                    s2 = "&" if "?" in bh else "?"
                                    dn = _warp_cog_to_grid(
                                        f"{bh}{s2}{sas}",
                                        grid,
                                        gdal.GRA_Bilinear,
                                        src_nodata=0.0,
                                        band_name=bk,
                                        backpressure_flag=bp_flag,
                                    )
                                    return bk, dn

                                sc_ls: Dict[str, np.ndarray] = {}
                                with ThreadPoolExecutor(max_workers=min(len(ls_map), max(1, int(max_workers)))) as pool:
                                    for bk, dn in pool.map(_fetch_ls, ls_map):
                                        if dn is not None:
                                            dn_f = dn.astype(np.float32)
                                            v = ok & np.isfinite(dn_f) & (dn_f > 0.0)
                                            out_b = np.full(shape_2d, np.nan, dtype=np.float32)
                                            ls_refl = np.clip(dn_f[v] * 0.0000275 - 0.2, 0.0001, 1.0)
                                            if hls_harmonize:
                                                ls_refl = harmonize_landsat_to_s2(ls_refl, bk)
                                            out_b[v] = ls_refl
                                            sc_ls[bk] = out_b
                                if len(sc_ls) == len(OPTICAL_BANDS):
                                    ls_scenes_used += 1
                                    for bk in OPTICAL_BANDS:
                                        date_ls[bk].append(sc_ls[bk])

                            if date_ls["green"]:
                                dates_used += 1
                                dates_scanned += 1
                                selected_dates_used.append(dt_str)
                                for bk in OPTICAL_BANDS:
                                    mosaic = _chunked_nanmedian(date_ls[bk])
                                    date_ls[bk].clear()
                                    ls_per_band[bk].append(mosaic)
                                    if bk == "green":
                                        ls_cov_mask |= np.isfinite(mosaic)

                                cov_pct = (
                                    100.0 * float(np.mean(ls_cov_mask[corridor_mask]))
                                    if has_corridor
                                    else 100.0 * float(np.mean(ls_cov_mask))
                                )
                                if (
                                    early_stop_coverage_pct is not None
                                    and 0.0 < float(early_stop_coverage_pct) <= 100.0
                                    and dates_used >= ls_min_early
                                    and cov_pct >= float(early_stop_coverage_pct)
                                ):
                                    logger.info(
                                        "[STAC %s %d] Landsat early-stop at %.1f%% coverage (%d date(s), %d scene(s)).",
                                        label,
                                        year,
                                        cov_pct,
                                        dates_used,
                                        ls_scenes_used,
                                    )
                                    break

                        if ls_per_band["green"]:
                            n_scenes += ls_scenes_used
                            for arr in ls_per_band["green"]:
                                n_obs += np.isfinite(arr)
                            for bk in OPTICAL_BANDS:
                                comp[bk] = _chunked_nanmedian(ls_per_band[bk])
                                ls_per_band[bk].clear()
                        logger.info(
                            "[STAC %s %d] Primary Landsat C2 L2 composite ready (%d date(s), %d scene(s)).",
                            label,
                            year,
                            dates_used,
                            ls_scenes_used,
                        )
                    else:
                        infill_feats: List[Dict[str, Any]] = []
                        for _, bucket in ranked_dates_ls:
                            for _, feat in sorted(bucket.values(), key=lambda x: x[0]):
                                infill_feats.append(feat)
                        infill_feats = infill_feats[:2]
                        void_m = n_obs == 0
                        ls_applied = 0
                        for feat in infill_feats:
                            assets = feat.get("assets") or {}
                            qa_h = (assets.get("qa_pixel") or {}).get("href")
                            if not qa_h:
                                continue
                            sep = "&" if "?" in qa_h else "?"
                            qa_arr = _warp_cog_to_grid(
                                f"{qa_h}{sep}{sas}",
                                grid,
                                gdal.GRA_NearestNeighbour,
                                src_nodata=1.0,
                                band_name="qa_pixel",
                                backpressure_flag=bp_flag,
                            )
                            if qa_arr is None:
                                continue
                            ok = mask_landsat_qa_pixel(qa_arr) & void_m
                            del qa_arr
                            if not np.any(ok):
                                continue
                            ls_applied += 1
                            feat_dt = str((feat.get("properties") or {}).get("datetime") or "")[:10]
                            if feat_dt:
                                selected_dates_used.append(feat_dt)

                            def _fetch_infill(pair: Tuple[str, str]) -> Tuple[str, Optional[np.ndarray]]:
                                bk, pc_k = pair
                                bh = (assets.get(pc_k) or {}).get("href")
                                if not bh:
                                    return bk, None
                                s2 = "&" if "?" in bh else "?"
                                dn = _warp_cog_to_grid(
                                    f"{bh}{s2}{sas}",
                                    grid,
                                    gdal.GRA_Bilinear,
                                    src_nodata=0.0,
                                    band_name=bk,
                                    backpressure_flag=bp_flag,
                                )
                                return bk, dn

                            with ThreadPoolExecutor(max_workers=min(len(ls_map), max(1, int(max_workers)))) as pool:
                                for bk, dn in pool.map(_fetch_infill, ls_map):
                                    if dn is None:
                                        continue
                                    dn_f = dn.astype(np.float32)
                                    v = ok & np.isfinite(dn_f) & (dn_f > 0.0)
                                    ls_refl = np.clip(dn_f[v] * 0.0000275 - 0.2, 0.0001, 1.0)
                                    if hls_harmonize:
                                        ls_refl = harmonize_landsat_to_s2(ls_refl, bk)
                                    comp[bk][v] = ls_refl
                            if save_stage_rasters and stage_hls_infill_mask is not None:
                                stage_hls_infill_mask[ok] = 1
                            n_obs[ok] = 1
                            void_m = n_obs == 0
                        logger.info("[STAC %s %d] Applied %d Landsat infill scene(s).", label, year, ls_applied)
                else:
                    logger.info(
                        "[STAC %s %d] Landsat C2 L2 unavailable (dates=%d, token=%s).",
                        label,
                        year,
                        len(ranked_dates_ls),
                        bool(sas),
                    )
        except Exception as exc:
            bp_flag[0] = True
            logger.warning("[STAC %s %d] Landsat C2 L2 failed: %s", label, year, exc)

    b2, b3, b4, b8, b11 = comp["blue"], comp["green"], comp["red"], comp["nir"], comp["swir16"]
    with np.errstate(divide="ignore", invalid="ignore"):
        mndwi = ((b3 - b11) / (b3 + b11)).astype(np.float32, copy=False)
        ndvi = ((b8 - b4) / (b8 + b4)).astype(np.float32, copy=False)
        bsi = (((b11 + b4) - (b8 + b2)) / ((b11 + b4) + (b8 + b2))).astype(np.float32, copy=False) if storage_mode == "full" else None
        ndwi = ((b3 - b8) / np.maximum(b3 + b8, 1e-6)).astype(np.float32, copy=False)
        awei_sh = (b2 + 2.5 * b3 - 1.5 * (b8 + b11) - 0.25 * b11).astype(np.float32, copy=False)
    comp.clear()
    del b2, b3, b4, b8
    water, t_raw, t_used = compute_water_seeded_otsu_mask(
        mndwi=mndwi,
        ndvi=ndvi,
        b11=b11,
        n_obs=n_obs,
        grid=grid,
        guide_line_3857=guide_line_3857,
        rail_mndwi=rail_mndwi,
        water_offset=water_offset,
        corridor_seed_radius_m=corridor_seed_radius_m,
        seed_radius_m=seed_radius_m,
        ndwi=ndwi,
        awei_sh=awei_sh,
        water_index_method=water_index_method,
        guide_crs=guide_crs,
        ndvi_core_threshold=ndvi_core_threshold,
        ndvi_edge_threshold=ndvi_edge_threshold,
    )
    if save_stage_rasters:
        valid_stage = (np.asarray(n_obs) > 0) & np.isfinite(mndwi)
        if np.any(valid_stage):
            t_glob_raw, _ = _otsu_256(mndwi[valid_stage], -1.0, 1.0, fallback=0.0)
        else:
            t_glob_raw = 0.0
        otsu_global = (valid_stage & (mndwi > t_glob_raw)).astype(np.uint8)
        rgb_fallback = (
            stage_raw_rgb
            if stage_raw_rgb is not None
            else np.zeros((3, grid.height, grid.width), dtype=np.float32)
        )
        scl_fallback = (
            stage_scl_qa
            if stage_scl_qa is not None
            else np.zeros(shape_2d, dtype=np.uint8)
        )
        hls_mask_eff = (
            stage_hls_infill_mask
            if stage_hls_infill_mask is not None
            else np.zeros(shape_2d, dtype=np.uint8)
        )
        stage_dir = os.path.join(out_dir, f"{label}_{year}_stages")
        _write_stage_rasters(
            stage_dir=stage_dir,
            label=label,
            year=year,
            grid=grid,
            raw_rgb=rgb_fallback,
            scl_qa=scl_fallback,
            n_obs=n_obs,
            hls_infill_mask=hls_mask_eff,
            mndwi=mndwi,
            ndwi=ndwi,
            ndvi=ndvi,
            swir16=b11,
            awei_sh=awei_sh,
            otsu_global=otsu_global,
            otsu_clamped=water,
            t_global=t_glob_raw,
            t_raw=t_raw,
            t_used=t_used,
            ndvi_core_threshold=ndvi_core_threshold,
            ndvi_edge_threshold=ndvi_edge_threshold,
        )
        logger.info("[STAC %s %d] Saved opt-in Stage 1-3 diagnostic rasters -> %s", label, year, stage_dir)
    del b11

    missing_pct = round(100.0 * float(np.mean(n_obs == 0)), 4)
    logger.info(
        "[STAC %s %d] Water mask ready (MNDWI Otsu raw=%.4f used=%.4f, missing=%.2f%%); writing %s output (%.1fs)...",
        label,
        year,
        t_raw,
        t_used,
        missing_pct,
        storage_mode,
        time.perf_counter() - t_tile0,
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_csv)), exist_ok=True)
    selected_dates_sorted = sorted(set(selected_dates_used))
    excl_csv_str = ",".join(str(m) for m in excl_months)
    sel_dates_csv_str = ",".join(selected_dates_sorted)
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "system:index", "crs", "n_scenes", "mndwi_threshold_raw",
                "mndwi_threshold_used", "ndvi_threshold_used", "ndvi_edge_threshold_used",
                "missing_pct", "start_date", "end_date", "exclude_months", "selected_dates",
            ],
        )
        w.writeheader()
        w.writerow(
            {
                "system:index": f"{label}_{year}",
                "crs": grid.epsg_str,
                "n_scenes": n_scenes,
                "mndwi_threshold_raw": round(t_raw, 4),
                "mndwi_threshold_used": round(t_used, 4),
                "ndvi_threshold_used": round(float(ndvi_core_threshold), 4),
                "ndvi_edge_threshold_used": round(float(ndvi_edge_threshold), 4),
                "missing_pct": missing_pct,
                "start_date": str(start_date).strip()[:10],
                "end_date": str(end_date).strip()[:10],
                "exclude_months": excl_csv_str,
                "selected_dates": sel_dates_csv_str,
            }
        )

    if storage_mode == "compact":
        _write_2band_compact_mask_tif(out_tif, grid, water=water, n_obs=n_obs)
        with open(out_stats_json, "w", encoding="utf-8") as sf:
            json.dump(
                {
                    "label": label,
                    "year": int(year),
                    "tile_crs": grid.epsg_str,
                    "n_scenes": int(n_scenes),
                    "dates_scanned": int(dates_scanned),
                    "mndwi_threshold_raw": round(t_raw, 4),
                    "mndwi_threshold_used": round(t_used, 4),
                    "missing_pct": missing_pct,
                    "start_date": str(start_date).strip()[:10],
                    "end_date": str(end_date).strip()[:10],
                    "exclude_months": excl_months,
                    "selected_dates": selected_dates_sorted,
                },
                sf,
                indent=2,
            )
        return out_tif, out_csv

    if storage_mode == "stream_cleanup":
        from river_analysis.extraction import _vectorize_tile_mask_to_crs

        tmp_tif = os.path.join(out_dir, f"{label}_{year}_nogee_tmp_masks.tif")
        target_crs_eff = stream_target_crs or grid.epsg_str
        _write_2band_compact_mask_tif(tmp_tif, grid, water=water, n_obs=n_obs)
        try:
            polys, _, res_m = _vectorize_tile_mask_to_crs(
                tmp_tif,
                neg_controls=stream_neg_controls or (),
                target_crs=target_crs_eff,
                kernel_radius=stream_kernel_radius,
                min_area_m2=float(stream_min_area_m2),
            )
        finally:
            if os.path.exists(tmp_tif):
                try:
                    os.remove(tmp_tif)
                except OSError:
                    pass

        crs_str = (
            target_crs_eff.to_string()
            if hasattr(target_crs_eff, "to_string")
            else str(target_crs_eff)
        )
        fc_payload = {
            "type": "FeatureCollection",
            "metadata": {
                "label": label,
                "year": int(year),
                "crs": crs_str,
                "res_m": float(res_m),
            },
            "features": [
                {
                    "type": "Feature",
                    "properties": {"tile": label, "year": int(year), "area_m2": round(float(pg.area), 2)},
                    "geometry": mapping(pg),
                }
                for pg in polys
            ],
        }
        with open(out_poly_cache, "w", encoding="utf-8") as pf:
            json.dump(fc_payload, pf)

        stats_payload = {
            "label": label,
            "year": int(year),
            "tile_crs": grid.epsg_str,
            "poly_crs": crs_str,
            "n_scenes": int(n_scenes),
            "dates_scanned": int(dates_scanned),
            "n_polygons": len(polys),
            "total_area_m2": round(sum(float(pg.area) for pg in polys), 2),
            "res_m": float(res_m),
            "mndwi_threshold_raw": round(t_raw, 4),
            "mndwi_threshold_used": round(t_used, 4),
            "ndvi_threshold_used": round(float(ndvi_core_threshold), 4),
            "ndvi_edge_threshold_used": round(float(ndvi_edge_threshold), 4),
            "missing_pct": missing_pct,
            "start_date": str(start_date).strip()[:10],
            "end_date": str(end_date).strip()[:10],
            "exclude_months": excl_months,
            "selected_dates": selected_dates_sorted,
        }
        with open(out_stats_json, "w", encoding="utf-8") as sf:
            json.dump(stats_payload, sf, indent=2)
        return out_poly_cache, out_csv

    veg = (np.isfinite(ndvi) & (ndvi >= 0.35) & (water == 0)).astype(np.uint8)
    bare = (np.isfinite(bsi) & (bsi >= 0.05) & (water == 0) & (veg == 0)).astype(np.uint8)
    built = np.zeros(shape_2d, dtype=np.uint8)
    dw_label = np.where(water == 1, 0, np.where(veg == 1, 1, 5)).astype(np.uint8)

    _write_10band_mask_tif(
        out_tif,
        grid,
        {
            "MNDWI": mndwi,
            "NDVI": ndvi,
            "BSI": bsi,
            "water": water,
            "veg": veg,
            "bare": bare,
            "built": built,
            "dw_bare": bare,
            "dw_label": dw_label,
            "n_obs": n_obs,
        },
    )
    with open(out_stats_json, "w", encoding="utf-8") as sf:
        json.dump(
            {
                "label": label,
                "year": int(year),
                "tile_crs": grid.epsg_str,
                "n_scenes": int(n_scenes),
                "dates_scanned": int(dates_scanned),
                "mndwi_threshold_raw": round(t_raw, 4),
                "mndwi_threshold_used": round(t_used, 4),
                "ndvi_threshold_used": round(float(ndvi_core_threshold), 4),
                "ndvi_edge_threshold_used": round(float(ndvi_edge_threshold), 4),
                "missing_pct": missing_pct,
                "start_date": str(start_date).strip()[:10],
                "end_date": str(end_date).strip()[:10],
                "exclude_months": excl_months,
                "selected_dates": selected_dates_sorted,
            },
            sf,
            indent=2,
        )
    return out_tif, out_csv


def compute_water_mask_from_local_raster(
    raster_path: str,
    out_mask_tif: str,
    water_offset: float = 0.0,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    raster_storage_mode: str = "full",
) -> str:
    """
    Pure-GDAL fallback converting any local 1-band binary or multi-band optical GeoTIFF
    into a canonical 10-band (or 2-band ``compact``) mask GeoTIFF readable by the
    9-Step Polygon-First Engine. Recognizes both existing 10-band and 2-band
    (``water``/``n_obs``) mask stacks directly.
    """
    storage_mode = normalize_raster_storage_mode(raster_storage_mode)
    ds = gdal.Open(raster_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Could not open local raster: {raster_path}")
    try:
        n_bands = ds.RasterCount
        descs = {
            str(ds.GetRasterBand(i).GetDescription() or "").strip().lower()
            for i in range(1, n_bands + 1)
        }
        # Recognize both canonical 10-band stacks and 2-band compact (water, n_obs) GeoTIFFs
        if "water" in descs and (n_bands >= 10 or (n_bands == 2 and "n_obs" in descs)):
            return raster_path
        gt = ds.GetGeoTransform()
        proj_wkt = ds.GetProjection()
        epsg = None
        if proj_wkt:
            try:
                epsg = pyproj.CRS.from_wkt(proj_wkt).to_epsg()
            except Exception:
                epsg = None
            if epsg is None:
                srs = osr.SpatialReference(wkt=proj_wkt)
                try:
                    srs.AutoIdentifyEPSG()
                except Exception:
                    pass
                code = srs.GetAuthorityCode(None)
                if code:
                    epsg = int(code)
        epsg = int(epsg) if epsg else 3857
        grid = GridSpec(crs_epsg=epsg, gt=gt, width=ds.RasterXSize, height=ds.RasterYSize, res_m=abs(float(gt[1])))

        if n_bands == 1:
            raw = ds.GetRasterBand(1).ReadAsArray()
            water = (raw == 1).astype(np.uint8)
            mndwi = np.where(water == 1, 0.5, -0.5).astype(np.float32)
            ndvi = np.zeros_like(mndwi)
            bsi = np.zeros_like(mndwi)
            n_obs = np.ones(water.shape, dtype=np.int16)
        else:
            # Multi-band optical: assume Green=band 2 or 3, SWIR=last or band 5/6
            b_g = ds.GetRasterBand(min(2 if n_bands < 6 else 3, n_bands)).ReadAsArray().astype(np.float32)
            b_s = ds.GetRasterBand(min(5, n_bands)).ReadAsArray().astype(np.float32)
            b_b = ds.GetRasterBand(1).ReadAsArray().astype(np.float32) if n_bands >= 4 else b_g
            b_nir = ds.GetRasterBand(4).ReadAsArray().astype(np.float32) if n_bands >= 4 else None
            b_s2 = ds.GetRasterBand(6).ReadAsArray().astype(np.float32) if n_bands >= 6 else b_s
            with np.errstate(divide="ignore", invalid="ignore"):
                mndwi = (b_g - b_s) / (b_g + b_s)
            _, t_used = _otsu_256(mndwi, -0.08, 0.15, fallback=0.0)
            t_adj = float(t_used + water_offset)
            water_bool = np.isfinite(mndwi) & (mndwi > t_adj)
            if is_ensemble_water_method(water_index_method) and b_nir is not None:
                with np.errstate(divide="ignore", invalid="ignore"):
                    ndwi = (b_g - b_nir) / np.maximum(b_g + b_nir, 1e-6)
                    awei_sh = b_b + 2.5 * b_g - 1.5 * (b_nir + b_s) - 0.25 * b_s2
                ensemble_guard = ((np.isfinite(awei_sh) & (awei_sh > -0.02)) | (np.isfinite(ndwi) & (ndwi > -0.05))) | (mndwi > (t_adj + 0.15))
                water_bool = water_bool & ensemble_guard
            water = water_bool.astype(np.uint8)
            ndvi = np.zeros_like(mndwi)
            bsi = np.zeros_like(mndwi)
            n_obs = np.where(np.isfinite(mndwi), 1, 0).astype(np.int16)
    finally:
        ds = None

    if storage_mode == "compact":
        return _write_2band_compact_mask_tif(out_mask_tif, grid, water=water, n_obs=n_obs)

    return _write_10band_mask_tif(
        out_mask_tif,
        grid,
        {
            "MNDWI": mndwi,
            "NDVI": ndvi,
            "BSI": bsi,
            "water": water,
            "veg": np.zeros_like(water),
            "bare": np.zeros_like(water),
            "built": np.zeros_like(water),
            "dw_bare": np.zeros_like(water),
            "dw_label": np.where(water == 1, 0, 5).astype(np.uint8),
            "n_obs": n_obs,
        },
    )
