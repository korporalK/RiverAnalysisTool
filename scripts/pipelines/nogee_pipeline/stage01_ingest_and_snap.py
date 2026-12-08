# -*- coding: utf-8 -*-
"""
Stage 1: Sentinel-2 L2A STAC COG & Copernicus GLO-30 DEM ingestion and UTM grid snapping.

Replaces Google Earth Engine ingestion with direct Earth Search STAC API queries,
GDAL /vsicurl/ streaming warps onto exact GEE-compatible snapped UTM grids,
Sentinel-2 Collection 1 / PB 04.00+ BOA_ADD_OFFSET radiometric harmonization,
and local-first Copernicus GLO-30 DEM ingestion with STAC COG fallback.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import math
import os
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from osgeo import gdal, osr
import pyproj
import requests

from scripts.pipelines.nogee_pipeline import GridSpec


STAC_SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
S2_COLLECTION = "sentinel-2-l2a"
DEM_COLLECTION = "cop-dem-glo-30"
S2_BANDS = ("blue", "green", "red", "nir", "swir16", "scl")
OPTICAL_BANDS = ("blue", "green", "red", "nir", "swir16")

_REPO_ROOT = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
)
DEFAULT_DEM_CACHE_DIR = os.path.join(_REPO_ROOT, "data", "dem")

GDAL_VSICURL_OPTIONS: Dict[str, str] = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff",
    "GDAL_HTTP_MULTIPLEX": "YES",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "VSI_CACHE": "TRUE",
    "VSI_CACHE_SIZE": "67108864",
}


def configure_gdal_vsicurl() -> None:
    """Configure GDAL exceptions and optimized HTTP range-request /vsicurl/ options."""
    gdal.UseExceptions()
    for key, value in GDAL_VSICURL_OPTIONS.items():
        gdal.SetConfigOption(key, value)


configure_gdal_vsicurl()


def _log_msg(msg: str, level: str = "INFO") -> None:
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] [Stage01-Ingest] {msg}", flush=True)


def _derive_utm_epsg(bbox_wgs84: Sequence[float]) -> int:
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    lon_c = 0.5 * (min_lon + max_lon)
    lat_c = 0.5 * (min_lat + max_lat)
    zone = int(math.floor((lon_c + 180.0) / 6.0)) + 1
    base = 32600 if lat_c >= 0.0 else 32700
    return base + zone


def compute_snapped_utm_grid(
    bbox_wgs84: Sequence[float],
    crs_epsg: Optional[int] = None,
    res_m: float = 10.0,
) -> GridSpec:
    """
    Project a WGS84 bounding box to UTM and snap bounds outward to exact multiples of res_m.

    Floors xmin/ymin and ceils xmax/ymax to exact multiples of `res_m`, producing a north-up
    GeoTransform `(xmin, res_m, 0.0, ymax, 0.0, -res_m)`.
    """
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError(f"Invalid bbox_wgs84 (min >= max): {bbox_wgs84}")
    if res_m <= 0:
        raise ValueError(f"res_m must be positive, got {res_m}")

    epsg = int(crs_epsg) if crs_epsg is not None else _derive_utm_epsg(bbox_wgs84)
    transformer = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)

    corners = (
        (min_lon, min_lat),
        (min_lon, max_lat),
        (max_lon, min_lat),
        (max_lon, max_lat),
    )
    xs: List[float] = []
    ys: List[float] = []
    for lon, lat in corners:
        x, y = transformer.transform(lon, lat)
        xs.append(x)
        ys.append(y)

    xmin = math.floor(min(xs) / res_m) * res_m
    ymin = math.floor(min(ys) / res_m) * res_m
    xmax = math.ceil(max(xs) / res_m) * res_m
    ymax = math.ceil(max(ys) / res_m) * res_m

    width = int(round((xmax - xmin) / res_m))
    height = int(round((ymax - ymin) / res_m))
    gt = (float(xmin), float(res_m), 0.0, float(ymax), 0.0, -float(res_m))
    return GridSpec(
        crs_epsg=epsg,
        gt=gt,
        width=width,
        height=height,
        res_m=float(res_m),
    )


def grid_from_geotiff(tif_path: str) -> GridSpec:
    """Read CRS EPSG, GeoTransform, dimensions, and pixel resolution from a GeoTIFF."""
    ds = gdal.Open(tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Could not open GeoTIFF: {tif_path}")
    try:
        gt = tuple(float(v) for v in ds.GetGeoTransform())
        width = int(ds.RasterXSize)
        height = int(ds.RasterYSize)
        srs = osr.SpatialReference(wkt=ds.GetProjection())
        srs.AutoIdentifyEPSG()
        code = srs.GetAuthorityCode(None)
        if code is None:
            raise ValueError(f"Could not identify EPSG code for {tif_path}")
        crs_epsg = int(code)
        res_m = float(abs(gt[1]))
    finally:
        ds = None

    return GridSpec(
        crs_epsg=crs_epsg,
        gt=gt,
        width=width,
        height=height,
        res_m=res_m,
    )


def _extract_mgrs_tile(props: Dict[str, Any]) -> str:
    grid_code = props.get("grid:code")
    if grid_code:
        return str(grid_code)
    utm_zone = props.get("mgrs:utm_zone")
    lat_band = props.get("mgrs:latitude_band")
    grid_sq = props.get("mgrs:grid_square")
    if utm_zone is not None and lat_band and grid_sq:
        return f"MGRS-{utm_zone}{lat_band}{grid_sq}"
    return str(props.get("s2:granule_id") or props.get("title") or "UNKNOWN")


def search_sentinel2_stac(
    bbox_wgs84: Sequence[float],
    start_date: str = "2022-10-15",
    end_date: str = "2022-11-30",
    max_cloud_pct: float = 60.0,
    limit: int = 50,
    max_dates: int = 6,
) -> Dict[str, Any]:
    """
    Query Earth Search STAC (`sentinel-2-l2a`), group by acquisition date + MGRS tile,
    and select up to `max_dates` best dates sorted by maximum tile coverage then lowest
    mean cloud cover.
    """
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    payload: Dict[str, Any] = {
        "collections": [S2_COLLECTION],
        "bbox": [min_lon, min_lat, max_lon, max_lat],
        "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lt": float(max_cloud_pct)}},
        "limit": int(limit),
    }

    features: List[Dict[str, Any]] = []
    matched_total: Optional[int] = None
    next_url: Optional[str] = STAC_SEARCH_URL
    next_body: Optional[Dict[str, Any]] = payload
    next_method = "POST"

    for _ in range(25):
        if next_url is None:
            break
        if next_method == "POST":
            resp = requests.post(next_url, json=next_body, timeout=30)
        else:
            resp = requests.get(next_url, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        if matched_total is None:
            ctx = data.get("context") or {}
            if "matched" in ctx:
                matched_total = int(ctx["matched"])

        page_feats = data.get("features") or []
        features.extend(page_feats)

        next_link = None
        for link in data.get("links") or []:
            if link.get("rel") == "next" and link.get("href"):
                next_link = link
                break

        if next_link is None or not page_feats:
            break

        next_url = next_link["href"]
        next_method = str(next_link.get("method", "GET")).upper()
        next_body = next_link.get("body") if next_method == "POST" else None

    n_stac_scenes_total = matched_total if matched_total is not None else len(features)

    # Deduplicate by (date_str, mgrs_tile), keeping the cleanest public-COG scene per tile per date
    grouped: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for feat in features:
        assets = feat.get("assets") or {}
        if not all(
            b in assets
            and (assets[b].get("href") or "").lower().endswith((".tif", ".tiff"))
            and "sentinel-s2-l2a/" not in (assets[b].get("href") or "")
            for b in S2_BANDS
        ):
            continue
        props = feat.get("properties") or {}
        dt_str = str(props.get("datetime") or "")[:10]
        if not dt_str:
            continue
        tile_id = _extract_mgrs_tile(props)
        cloud = float(props.get("eo:cloud_cover", 100.0))

        date_bucket = grouped.setdefault(dt_str, {})
        prev = date_bucket.get(tile_id)
        if prev is None:
            date_bucket[tile_id] = feat
        else:
            prev_cloud = float((prev.get("properties") or {}).get("eo:cloud_cover", 100.0))
            if cloud < prev_cloud:
                date_bucket[tile_id] = feat

    date_records: List[Dict[str, Any]] = []
    for dt_str, tile_map in grouped.items():
        tile_feats = [tile_map[t] for t in sorted(tile_map)]
        clouds = [float((f.get("properties") or {}).get("eo:cloud_cover", 100.0)) for f in tile_feats]
        mean_cloud = float(sum(clouds) / len(clouds)) if clouds else 100.0
        date_records.append(
            {
                "date": dt_str,
                "n_tiles": len(tile_feats),
                "mean_cloud_pct": mean_cloud,
                "tiles": sorted(tile_map.keys()),
                "features": tile_feats,
            }
        )

    # Prioritize maximum MGRS tile coverage so multi-tile reaches stay complete,
    # then lowest mean cloud cover, then acquisition date.
    date_records.sort(key=lambda r: (-r["n_tiles"], r["mean_cloud_pct"], r["date"]))
    selected_records = date_records[: int(max_dates)]
    # Sort selected dates chronologically for deterministic stacking
    selected_records.sort(key=lambda r: r["date"])

    selected_dates = [r["date"] for r in selected_records]
    scenes_by_date = {r["date"]: r["features"] for r in selected_records}
    date_summary = [
        {
            "date": r["date"],
            "n_tiles": r["n_tiles"],
            "mean_cloud_pct": round(r["mean_cloud_pct"], 4),
            "tiles": r["tiles"],
        }
        for r in selected_records
    ]

    return {
        "selected_dates": selected_dates,
        "scenes_by_date": scenes_by_date,
        "n_stac_scenes_total": int(n_stac_scenes_total),
        "n_dates_total": len(grouped),
        "n_dates_selected": len(selected_dates),
        "n_selected_scenes": sum(len(v) for v in scenes_by_date.values()),
        "date_summary": date_summary,
    }


def _extract_scale_offset(asset_meta: Dict[str, Any], feat_props: Dict[str, Any]) -> Tuple[float, float]:
    """
    Resolve effective (scale, offset) for Sentinel-2 L2A reflectance harmonization.

    In Earth Search STAC, `earthsearch:boa_offset_applied: True` means Element 84
    already subtracted the PB 04.00+ +1000 BOA offset from the COG pixel DNs, even
    though `raster:bands[0]['offset']` often retains `-0.1`. Applying `-0.1` again
    double-subtracts the offset and clips vegetated/dark pixels to 0.0001.
    """
    raster_bands = asset_meta.get("raster:bands")
    band_info: Dict[str, Any] = {}
    if isinstance(raster_bands, list) and len(raster_bands) > 0 and isinstance(raster_bands[0], dict):
        band_info = raster_bands[0]

    scale = float(band_info.get("scale", 0.0001))
    props = feat_props or {}
    boa_applied = props.get("earthsearch:boa_offset_applied", None)

    if boa_applied is True:
        offset = 0.0
    elif "offset" in band_info:
        offset = float(band_info["offset"])
    elif boa_applied is False:
        try:
            pb_val = float(props.get("s2:processing_baseline", 0.0))
        except (TypeError, ValueError):
            pb_val = 0.0
        offset = -0.1 if pb_val >= 4.0 else 0.0
    else:
        offset = 0.0
    return (scale, offset)


def harmonize_s2_reflectance(
    raw_dn: np.ndarray,
    asset_meta: dict,
    feat_props: dict,
) -> np.ndarray:
    """
    Convert Sentinel-2 L2A uint16 DN to harmonized surface reflectance float32 in [0.0001, 1.0].

    Respects `earthsearch:boa_offset_applied` so already-harmonized Earth Search COGs
    (`boa_offset_applied=True`) are not double-offset by `-0.1`, while unharmonized
    PB 04.00+ scenes (`boa_offset_applied=False`, `offset=-0.1`) receive `-0.1`.
    Treats `raw_dn == 0` (or non-finite) as `np.nan` and clips valid pixels to `[0.0001, 1.0]`.
    """
    scale, offset = _extract_scale_offset(asset_meta or {}, feat_props or {})

    raw_f = np.asarray(raw_dn, dtype=np.float32)
    valid = np.isfinite(raw_f) & (raw_f != 0.0)
    out = np.full(raw_f.shape, np.nan, dtype=np.float32)
    if np.any(valid):
        out[valid] = np.clip(raw_f[valid] * scale + offset, 0.0001, 1.0)
    return out


def _vsicurl_path(href: str) -> str:
    if href.startswith("/vsi"):
        return href
    if href.startswith("s3://"):
        parts = href[5:].split("/", 1)
        bucket = parts[0]
        key = parts[1] if len(parts) > 1 else ""
        href = f"https://{bucket}.s3.amazonaws.com/{key}"
    return f"/vsicurl/{href}"


def _warp_sources_to_grid(
    sources: Sequence[str],
    grid: GridSpec,
    resample_alg: int,
    src_nodata: Optional[float] = 0,
    dst_nodata: Optional[float] = 0,
    max_retries: int = 3,
) -> np.ndarray:
    configure_gdal_vsicurl()
    xmin, ymin, xmax, ymax = grid.bounds
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        ds = None
        try:
            warp_kwargs: Dict[str, Any] = {
                "format": "MEM",
                "dstSRS": grid.epsg_str,
                "outputBounds": [xmin, ymin, xmax, ymax],
                "width": int(grid.width),
                "height": int(grid.height),
                "resampleAlg": resample_alg,
            }
            if src_nodata is not None:
                warp_kwargs["srcNodata"] = src_nodata
            if dst_nodata is not None:
                warp_kwargs["dstNodata"] = dst_nodata

            ds = gdal.Warp("", list(sources), **warp_kwargs)
            if ds is None:
                raise RuntimeError(f"gdal.Warp returned None for {sources}")
            arr = ds.GetRasterBand(1).ReadAsArray()
            if arr is None:
                raise RuntimeError(f"ReadAsArray returned None for {sources}")
            return arr
        except Exception as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(1.5 * attempt)
        finally:
            ds = None

    raise RuntimeError(f"gdal.Warp failed after {max_retries} attempts for {sources}: {last_err}")


def _warp_date_band(
    date_str: str,
    band_name: str,
    feats: Sequence[Dict[str, Any]],
    target_grid_10m: GridSpec,
) -> Tuple[str, str, np.ndarray]:
    """Warp and mosaic one Sentinel-2 band for a single date onto `target_grid_10m`."""
    valid_feats = [f for f in feats if band_name in (f.get("assets") or {})]
    if not valid_feats:
        raise KeyError(f"Band '{band_name}' missing in STAC assets for date {date_str}")

    if band_name == "scl":
        urls = [_vsicurl_path(f["assets"]["scl"]["href"]) for f in valid_feats]
        arr = _warp_sources_to_grid(
            urls,
            target_grid_10m,
            resample_alg=gdal.GRA_NearestNeighbour,
            src_nodata=0,
            dst_nodata=0,
        )
        return date_str, band_name, arr.astype(np.uint8)

    # Check if all tiles on this date share identical radiometric scale/offset
    scale_offsets = {
        _extract_scale_offset(f["assets"][band_name], f.get("properties") or {})
        for f in valid_feats
    }
    if len(scale_offsets) == 1:
        urls = [_vsicurl_path(f["assets"][band_name]["href"]) for f in valid_feats]
        dn = _warp_sources_to_grid(
            urls,
            target_grid_10m,
            resample_alg=gdal.GRA_Bilinear,
            src_nodata=0,
            dst_nodata=0,
        )
        refl = harmonize_s2_reflectance(
            dn,
            valid_feats[0]["assets"][band_name],
            valid_feats[0].get("properties") or {},
        )
        return date_str, band_name, refl

    # Heterogeneous radiometry fallback: harmonize each tile before mosaicking
    merged = np.full((target_grid_10m.height, target_grid_10m.width), np.nan, dtype=np.float32)
    for feat in valid_feats:
        url = _vsicurl_path(feat["assets"][band_name]["href"])
        dn = _warp_sources_to_grid(
            [url],
            target_grid_10m,
            resample_alg=gdal.GRA_Bilinear,
            src_nodata=0,
            dst_nodata=0,
        )
        refl = harmonize_s2_reflectance(
            dn,
            feat["assets"][band_name],
            feat.get("properties") or {},
        )
        fill = np.isnan(merged) & np.isfinite(refl)
        merged[fill] = refl[fill]
    return date_str, band_name, merged


def _required_dem_tile_coords(
    bbox_wgs84: Sequence[float],
    target_grid_30m: GridSpec,
) -> List[Tuple[int, int]]:
    """Return 1x1-degree (lat_floor, lon_floor) tiles covering bbox and target_grid_30m."""
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    xmin, ymin, xmax, ymax = target_grid_30m.bounds
    to_wgs = pyproj.Transformer.from_crs(target_grid_30m.epsg_str, "EPSG:4326", always_xy=True)
    for x, y in ((xmin, ymin), (xmin, ymax), (xmax, ymin), (xmax, ymax)):
        lon, lat = to_wgs.transform(x, y)
        min_lon = min(min_lon, lon)
        max_lon = max(max_lon, lon)
        min_lat = min(min_lat, lat)
        max_lat = max(max_lat, lat)

    lat_start = int(math.floor(min_lat - 1e-4))
    lat_end = int(math.floor(max_lat + 1e-4))
    lon_start = int(math.floor(min_lon - 1e-4))
    lon_end = int(math.floor(max_lon + 1e-4))

    coords: List[Tuple[int, int]] = []
    for lat in range(lat_start, lat_end + 1):
        for lon in range(lon_start, lon_end + 1):
            coords.append((lat, lon))
    return coords


def _copernicus_tile_filename(lat_floor: int, lon_floor: int) -> str:
    ns = "N" if lat_floor >= 0 else "S"
    ew = "E" if lon_floor >= 0 else "W"
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat_floor):02d}_00_{ew}{abs(lon_floor):03d}_00_DEM.tif"


def _fetch_dem_30m(
    reach_name: str,
    bbox_wgs84: Sequence[float],
    target_grid_30m: GridSpec,
    reach_cache_dir: str,
    dem_cache_dir: str = DEFAULT_DEM_CACHE_DIR,
) -> Tuple[np.ndarray, List[str]]:
    """Load local Copernicus GLO-30 tiles (with AWS STAC COG fallback) and warp onto 30m grid."""
    dem_sig = (
        f"epsg{target_grid_30m.crs_epsg}_{int(round(target_grid_30m.gt[0]))}_"
        f"{int(round(target_grid_30m.gt[3]))}_{target_grid_30m.width}x{target_grid_30m.height}"
    )
    dem_cache_npz = os.path.join(reach_cache_dir, f"dem_30m_{dem_sig}.npz")
    if os.path.exists(dem_cache_npz):
        try:
            with np.load(dem_cache_npz, allow_pickle=False) as zf:
                dem_arr = zf["dem_30m"].astype(np.float32)
                tiles_used = [str(x) for x in zf["dem_tiles_used"].tolist()]
            if dem_arr.shape == (target_grid_30m.height, target_grid_30m.width):
                return dem_arr, tiles_used
        except Exception:
            pass

    tile_coords = _required_dem_tile_coords(bbox_wgs84, target_grid_30m)
    dem_sources: List[str] = []
    tiles_used: List[str] = []
    missing_coords: List[Tuple[int, int]] = []

    for lat_f, lon_f in tile_coords:
        fname = _copernicus_tile_filename(lat_f, lon_f)
        local_path = os.path.join(dem_cache_dir, fname)
        if os.path.exists(local_path) and os.path.getsize(local_path) > 1024:
            dem_sources.append(local_path)
            tiles_used.append(local_path)
        else:
            missing_coords.append((lat_f, lon_f))

    if missing_coords:
        _log_msg(
            f"[{reach_name}] {len(missing_coords)} DEM tile(s) missing locally; "
            f"querying Earth Search {DEM_COLLECTION} STAC fallback..."
        )
        min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
        try:
            resp = requests.post(
                STAC_SEARCH_URL,
                json={
                    "collections": [DEM_COLLECTION],
                    "bbox": [min_lon - 0.01, min_lat - 0.01, max_lon + 0.01, max_lat + 0.01],
                    "limit": 20,
                },
                timeout=30,
            )
            resp.raise_for_status()
            stac_feats = resp.json().get("features") or []
            for feat in stac_feats:
                data_asset = (feat.get("assets") or {}).get("data") or {}
                href = data_asset.get("href")
                if not href:
                    continue
                vsi_href = _vsicurl_path(href)
                if vsi_href not in dem_sources:
                    dem_sources.append(vsi_href)
                    tiles_used.append(href)
        except Exception as exc:
            _log_msg(f"[{reach_name}] STAC DEM fallback failed: {exc}", "WARNING")

        # Direct AWS public COG fallback for any still-missing tile
        for lat_f, lon_f in missing_coords:
            fname = _copernicus_tile_filename(lat_f, lon_f)
            tile_id = os.path.splitext(fname)[0]
            https_url = f"https://copernicus-dem-30m.s3.amazonaws.com/{tile_id}/{fname}"
            vsi_url = _vsicurl_path(https_url)
            if not any(fname in s for s in dem_sources):
                dem_sources.append(vsi_url)
                tiles_used.append(https_url)

    if not dem_sources:
        raise FileNotFoundError(f"No Copernicus DEM tiles found locally or remotely for {reach_name}")

    # Build VRT over WGS84 DEM tiles, then warp bilinearly onto target_grid_30m
    vrt_ds = gdal.BuildVRT("", dem_sources)
    if vrt_ds is None:
        raise RuntimeError(f"gdal.BuildVRT failed for DEM sources: {dem_sources}")
    try:
        xmin, ymin, xmax, ymax = target_grid_30m.bounds
        warped_ds = gdal.Warp(
            "",
            vrt_ds,
            format="MEM",
            dstSRS=target_grid_30m.epsg_str,
            outputBounds=[xmin, ymin, xmax, ymax],
            width=int(target_grid_30m.width),
            height=int(target_grid_30m.height),
            resampleAlg=gdal.GRA_Bilinear,
            dstNodata=-9999.0,
        )
        if warped_ds is None:
            raise RuntimeError("gdal.Warp failed for DEM")
        dem_arr = warped_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
        warped_ds = None
    finally:
        vrt_ds = None

    dem_arr[(~np.isfinite(dem_arr)) | (dem_arr <= -500.0)] = np.nan

    os.makedirs(reach_cache_dir, exist_ok=True)
    tmp_npz = dem_cache_npz + ".tmp.npz"
    np.savez(tmp_npz, dem_30m=dem_arr, dem_tiles_used=np.array(tiles_used))
    os.replace(tmp_npz, dem_cache_npz)

    return dem_arr, tiles_used


def ingest_and_snap_reach(
    reach_name: str,
    bbox_wgs84: Sequence[float],
    target_grid_10m: Optional[GridSpec],
    target_grid_30m: Optional[GridSpec],
    cache_dir: str,
    start_date: str = "2022-10-15",
    end_date: str = "2022-11-30",
    max_cloud_pct: float = 60.0,
    max_dates: int = 6,
    max_workers: int = 8,
) -> Dict[str, Any]:
    """
    Ingest Sentinel-2 L2A COGs via STAC + /vsicurl/ and Copernicus GLO-30 DEM tiles,
    snapped identically to `target_grid_10m` and `target_grid_30m`.
    """
    t0 = time.perf_counter()
    configure_gdal_vsicurl()

    if target_grid_10m is None:
        target_grid_10m = compute_snapped_utm_grid(bbox_wgs84, res_m=10.0)
    if target_grid_30m is None:
        target_grid_30m = compute_snapped_utm_grid(
            bbox_wgs84, crs_epsg=target_grid_10m.crs_epsg, res_m=30.0
        )

    reach_cache_dir = os.path.join(cache_dir, reach_name)
    os.makedirs(reach_cache_dir, exist_ok=True)

    stac_res = search_sentinel2_stac(
        bbox_wgs84=bbox_wgs84,
        start_date=start_date,
        end_date=end_date,
        max_cloud_pct=max_cloud_pct,
        limit=50,
        max_dates=max_dates,
    )
    selected_dates = stac_res["selected_dates"]
    scenes_by_date = stac_res["scenes_by_date"]
    if not selected_dates:
        raise RuntimeError(
            f"No Sentinel-2 L2A STAC scenes found for {reach_name} "
            f"({start_date}..{end_date}, max_cloud_pct={max_cloud_pct})."
        )

    grid_sig = (
        f"epsg{target_grid_10m.crs_epsg}_{int(round(target_grid_10m.gt[0]))}_"
        f"{int(round(target_grid_10m.gt[3]))}_{target_grid_10m.width}x{target_grid_10m.height}"
    )

    date_stacks: Dict[str, Dict[str, np.ndarray]] = {}
    missing_tasks: List[Tuple[str, str, List[Dict[str, Any]]]] = []
    cache_paths: Dict[str, str] = {}

    for date_str in selected_dates:
        npz_path = os.path.join(reach_cache_dir, f"s2_{date_str}_{grid_sig}.npz")
        cache_paths[date_str] = npz_path
        loaded_ok = False
        if os.path.exists(npz_path):
            try:
                with np.load(npz_path, allow_pickle=False) as zf:
                    if all(b in zf.files for b in S2_BANDS):
                        band_dict: Dict[str, np.ndarray] = {}
                        for b in S2_BANDS:
                            arr = zf[b]
                            if arr.shape != (target_grid_10m.height, target_grid_10m.width):
                                raise ValueError("Cached shape mismatch")
                            band_dict[b] = arr.astype(np.uint8 if b == "scl" else np.float32)
                        date_stacks[date_str] = band_dict
                        loaded_ok = True
            except Exception:
                loaded_ok = False

        if not loaded_ok:
            date_stacks[date_str] = {}
            feats = scenes_by_date[date_str]
            for b in S2_BANDS:
                missing_tasks.append((date_str, b, feats))

    if missing_tasks:
        _log_msg(
            f"[{reach_name}] Streaming & warping {len(missing_tasks)} band-date layers "
            f"across {len(selected_dates)} dates ({stac_res['n_stac_scenes_total']} total STAC scenes)..."
        )
        failed_dates: Dict[str, str] = {}
        n_workers = max(1, min(int(max_workers), len(missing_tasks)))
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            future_map = {
                pool.submit(_warp_date_band, d_str, b_name, feats, target_grid_10m): (d_str, b_name)
                for (d_str, b_name, feats) in missing_tasks
            }
            for fut in as_completed(future_map):
                d_str_req, b_name_req = future_map[fut]
                try:
                    d_str, b_name, arr = fut.result()
                    date_stacks[d_str][b_name] = arr
                    if len(date_stacks[d_str]) == len(S2_BANDS):
                        npz_path = cache_paths[d_str]
                        if not os.path.exists(npz_path):
                            tmp_path = npz_path + ".tmp.npz"
                            np.savez(tmp_path, **date_stacks[d_str])
                            os.replace(tmp_path, npz_path)
                except Exception as exc:
                    failed_dates[d_str_req] = f"{b_name_req}: {exc}"
                    _log_msg(
                        f"[{reach_name}] Date {d_str_req} band '{b_name_req}' read failed: {exc}",
                        "WARNING",
                    )

        # Keep only dates where all required bands succeeded
        min_req_dates = min(2, len(selected_dates))
        good_dates = [d for d in selected_dates if len(date_stacks.get(d, {})) == len(S2_BANDS)]
        if len(good_dates) < min_req_dates:
            first_err = next(iter(failed_dates.values()), "insufficient complete Sentinel-2 dates")
            raise RuntimeError(
                f"[{reach_name}] Only {len(good_dates)}/{len(selected_dates)} Sentinel-2 dates completed: {first_err}"
            )
        if failed_dates:
            for bd in list(date_stacks.keys()):
                if bd not in good_dates:
                    date_stacks.pop(bd, None)
            selected_dates = good_dates
            _log_msg(
                f"[{reach_name}] Continuing with {len(good_dates)} complete Sentinel-2 dates "
                f"(skipped {sorted(failed_dates.keys())})",
                "WARNING",
            )
    else:
        _log_msg(f"[{reach_name}] Loaded all {len(selected_dates)} Sentinel-2 date stacks from cache.")

    dem_30m, dem_tiles_used = _fetch_dem_30m(
        reach_name=reach_name,
        bbox_wgs84=bbox_wgs84,
        target_grid_30m=target_grid_30m,
        reach_cache_dir=reach_cache_dir,
    )

    ingest_seconds = round(time.perf_counter() - t0, 3)
    _log_msg(
        f"[{reach_name}] Stage 1 complete in {ingest_seconds:.2f}s | "
        f"dates={len(selected_dates)}, stac_total={stac_res['n_stac_scenes_total']}, "
        f"dem_tiles={len(dem_tiles_used)}"
    )

    return {
        "reach_name": reach_name,
        "bbox_wgs84": tuple(float(v) for v in bbox_wgs84),
        "crs_epsg": int(target_grid_10m.crs_epsg),
        "grid_10m": target_grid_10m,
        "grid_30m": target_grid_30m,
        "date_stacks": date_stacks,
        "dem_30m": dem_30m,
        "dem_tiles_used": dem_tiles_used,
        "n_stac_scenes_total": int(stac_res["n_stac_scenes_total"]),
        "n_dates_used": len(selected_dates),
        "selected_dates": selected_dates,
        "date_summary": stac_res["date_summary"],
        "window_start": start_date,
        "window_end": end_date,
        "ingest_seconds": float(ingest_seconds),
    }


__all__ = [
    "GDAL_VSICURL_OPTIONS",
    "S2_BANDS",
    "configure_gdal_vsicurl",
    "compute_snapped_utm_grid",
    "grid_from_geotiff",
    "search_sentinel2_stac",
    "harmonize_s2_reflectance",
    "ingest_and_snap_reach",
]
