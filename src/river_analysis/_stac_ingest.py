# -*- coding: utf-8 -*-
"""
river_analysis._stac_ingest
===========================

Pure-Python (ZERO ArcPy) Sentinel-2 L2A STAC COG + Planetary Computer Landsat
void-infill + adaptive water-seeded Otsu 10-band GeoTIFF tile generator.
"""

from __future__ import annotations

import csv
import datetime
import math
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pyproj
import requests
from osgeo import gdal, osr
from scipy.ndimage import distance_transform_edt, label as ndimage_label
from shapely.geometry import LineString, MultiLineString
from shapely.ops import transform as shp_transform

gdal.UseExceptions()

STAC_SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
PC_STAC_SEARCH_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PC_SAS_TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"
S2_COLLECTION = "sentinel-2-l2a"
S2_BANDS = ("blue", "green", "red", "nir", "swir16", "scl")
OPTICAL_BANDS = ("blue", "green", "red", "nir", "swir16")
_SCL_INVALID_WITH_CIRRUS = (0, 1, 2, 3, 7, 8, 9, 10, 11)
_SCL_INVALID_NO_CIRRUS = (0, 1, 2, 3, 7, 8, 9, 11)
_CATEGORICAL_BAND_NAMES = frozenset({
    "scl", "qa_pixel", "water", "veg", "bare", "built", "dw_bare", "dw_label", "n_obs", "mask", "label",
})

MASK_BAND_NAMES: Tuple[str, ...] = (
    "MNDWI", "NDVI", "BSI", "water", "veg", "bare", "built", "dw_bare", "dw_label", "n_obs",
)


@dataclass
class GridSpec:
    """Snapped raster grid specification in a projected UTM CRS."""

    crs_epsg: int
    gt: Tuple[float, ...]
    width: int
    height: int
    res_m: float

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
        ("GDAL_HTTP_MULTIPLEX", "YES"),
        ("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES"),
        ("GDAL_HTTP_MAX_RETRY", "5"),
        ("GDAL_HTTP_RETRY_DELAY", "2"),
        ("VSI_CACHE", "TRUE"),
        ("VSI_CACHE_SIZE", "67108864"),
    ):
        gdal.SetConfigOption(k, v)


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


def mask_landsat_qa_pixel(qa_array: np.ndarray) -> np.ndarray:
    invalid_bits = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)
    return (qa_array.astype(np.int32) & invalid_bits) == 0


def _search_s2_stac(
    bbox_wgs84: Sequence[float],
    start_date: str,
    end_date: str,
    max_cloud_pct: float = 60.0,
    max_dates: int = 5,
) -> Dict[str, Any]:
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_wgs84]
    payload: Dict[str, Any] = {
        "collections": [S2_COLLECTION],
        "bbox": [min_lon, min_lat, max_lon, max_lat],
        "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lt": float(max_cloud_pct)}},
        "limit": 50,
    }
    features: List[Dict[str, Any]] = []
    next_url: Optional[str] = STAC_SEARCH_URL
    next_body: Optional[Dict[str, Any]] = payload
    next_method = "POST"
    for _ in range(15):
        if next_url is None:
            break
        resp = (
            requests.post(next_url, json=next_body, timeout=30)
            if next_method == "POST"
            else requests.get(next_url, timeout=30)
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
) -> Optional[np.ndarray]:
    configure_gdal_vsicurl()
    eff_resample = (
        gdal.GRA_NearestNeighbour
        if (is_categorical or (band_name and band_name.strip().lower() in _CATEGORICAL_BAND_NAMES))
        else (resample if resample is not None else _resample_alg_for_band(band_name, is_categorical=False))
    )
    src = href if href.startswith("/vsicurl/") or os.path.exists(href) else f"/vsicurl/{href}"
    xmin, ymin, xmax, ymax = grid.bounds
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
    if ds is None:
        return None
    try:
        return ds.GetRasterBand(1).ReadAsArray()
    finally:
        ds = None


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
        tf_3857_to_utm = pyproj.Transformer.from_crs("EPSG:3857", grid.epsg_str, always_xy=True).transform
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
    water_core = valid & (mndwi > t_used) & (ndvi_clean < 0.20)
    t_low = max(float(rail_mndwi[0]), t_used - 0.05)
    candidates = valid & (mndwi > t_low) & (ndvi_clean < 0.18) & b11_ok & (b11 < 0.20)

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
) -> Tuple[str, str]:
    """
    Ingests Sentinel-2 L2A STAC COGs + optional Planetary Computer Landsat void infill
    and exports canonical 10-band Int16 mask GeoTIFF + companion config CSV.
    """
    out_tif = os.path.join(out_dir, f"{label}_{year}_nogee_masks.tif")
    out_csv = os.path.join(out_dir, f"{label}_{year}_nogee_config.csv")
    if os.path.exists(out_tif) and os.path.exists(out_csv):
        return out_tif, out_csv

    grid = compute_snapped_utm_grid(bbox_wgs84, crs_epsg=crs_epsg, res_m=10.0)
    search = _search_s2_stac(bbox_wgs84, start_date, end_date, max_cloud_pct=max_cloud_pct, max_dates=max_dates)

    per_band: Dict[str, List[np.ndarray]] = {b: [] for b in OPTICAL_BANDS}
    n_scenes = 0

    for dt_str in search["selected_dates"]:
        scenes = search["scenes_by_date"][dt_str]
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
            )
            if scl is None:
                continue
            clear = ~np.isin(scl, _SCL_INVALID_WITH_CIRRUS)
            if not np.any(clear):
                continue

            def _fetch_b(bname: str) -> Tuple[str, Optional[np.ndarray]]:
                alg = _resample_alg_for_band(bname, is_categorical=False)
                arr = _warp_cog_to_grid(assets[bname]["href"], grid, alg, src_nodata=0.0, band_name=bname)
                return bname, arr

            sc_arrs: Dict[str, np.ndarray] = {}
            with ThreadPoolExecutor(max_workers=min(len(OPTICAL_BANDS), max_workers)) as pool:
                for bname, arr in pool.map(_fetch_b, OPTICAL_BANDS):
                    if arr is not None:
                        refl = harmonize_s2_reflectance(
                            arr,
                            asset_meta=assets.get(bname),
                            feat_props=feat_props,
                            dt_str=dt_str,
                        )
                        refl[~clear] = np.nan
                        sc_arrs[bname] = refl
            if len(sc_arrs) == len(OPTICAL_BANDS):
                n_scenes += 1
                for b in OPTICAL_BANDS:
                    date_bands[b].append(sc_arrs[b])

        for b in OPTICAL_BANDS:
            if date_bands[b]:
                mosaic = date_bands[b][0] if len(date_bands[b]) == 1 else np.nanmedian(np.stack(date_bands[b], axis=0), axis=0)
                per_band[b].append(mosaic)

    shape_2d = (grid.height, grid.width)
    comp: Dict[str, np.ndarray] = {}
    if per_band["green"]:
        for b in OPTICAL_BANDS:
            stack = np.stack(per_band[b], axis=0)
            comp[b] = np.nanmedian(stack, axis=0).astype(np.float32)
        n_obs = np.sum(np.isfinite(np.stack(per_band["green"], axis=0)), axis=0).astype(np.int16)
    else:
        for b in OPTICAL_BANDS:
            comp[b] = np.full(shape_2d, np.nan, dtype=np.float32)
        n_obs = np.zeros(shape_2d, dtype=np.int16)

    # Planetary Computer Landsat infill if voids remain
    if enable_landsat_infill and np.mean(n_obs == 0) >= 0.02:
        try:
            headers = {"Ocp-Apim-Subscription-Key": pc_subscription_key} if pc_subscription_key else {}
            r = requests.post(
                PC_STAC_SEARCH_URL,
                json={
                    "collections": ["landsat-c2-l2"],
                    "bbox": [float(v) for v in bbox_wgs84],
                    "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
                    "query": {"platform": {"in": ["landsat-8", "landsat-9"]}, "eo:cloud_cover": {"lt": 40.0}},
                    "limit": 10,
                },
                headers=headers,
                timeout=30,
            )
            if r.status_code == 200:
                feats = sorted(
                    r.json().get("features", []),
                    key=lambda f: float((f.get("properties") or {}).get("eo:cloud_cover", 100.0)),
                )[:2]
                tok_r = requests.get(PC_SAS_TOKEN_URL, headers=headers, timeout=20)
                sas = tok_r.json().get("token", "") if tok_r.status_code == 200 else ""
                if feats and sas:
                    void_m = n_obs == 0
                    ls_map = (("blue", "blue"), ("green", "green"), ("red", "red"), ("nir", "nir08"), ("swir16", "swir16"))
                    for feat in feats:
                        assets = feat.get("assets") or {}
                        qa_h = (assets.get("qa_pixel") or {}).get("href")
                        if not qa_h:
                            continue
                        sep = "&" if "?" in qa_h else "?"
                        qa_arr = _warp_cog_to_grid(f"{qa_h}{sep}{sas}", grid, gdal.GRA_NearestNeighbour, src_nodata=1.0)
                        if qa_arr is None:
                            continue
                        ok = mask_landsat_qa_pixel(qa_arr) & void_m
                        if not np.any(ok):
                            continue
                        for bk, pc_k in ls_map:
                            bh = (assets.get(pc_k) or {}).get("href")
                            if not bh:
                                continue
                            s2 = "&" if "?" in bh else "?"
                            dn = _warp_cog_to_grid(f"{bh}{s2}{sas}", grid, gdal.GRA_NearestNeighbour, src_nodata=0.0)
                            if dn is None:
                                continue
                            dn_f = dn.astype(np.float32)
                            v = ok & np.isfinite(dn_f) & (dn_f > 0.0)
                            comp[bk][v] = np.clip(dn_f[v] * 0.0000275 - 0.2, 0.0001, 1.0)
                        n_obs[ok] = 1
                        void_m = n_obs == 0
        except Exception:
            pass

    b2, b3, b4, b8, b11 = comp["blue"], comp["green"], comp["red"], comp["nir"], comp["swir16"]
    with np.errstate(divide="ignore", invalid="ignore"):
        mndwi = (b3 - b11) / (b3 + b11)
        ndvi = (b8 - b4) / (b8 + b4)
        bsi = ((b11 + b4) - (b8 + b2)) / ((b11 + b4) + (b8 + b2))

    water, t_raw, t_used = compute_water_seeded_otsu_mask(
        mndwi=mndwi,
        ndvi=ndvi,
        b11=b11,
        n_obs=n_obs,
        grid=grid,
        guide_line_3857=guide_line_3857,
        rail_mndwi=rail_mndwi,
        water_offset=water_offset,
    )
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

    missing_pct = round(100.0 * float(np.mean(n_obs == 0)), 4)
    os.makedirs(os.path.dirname(os.path.abspath(out_csv)), exist_ok=True)
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "system:index", "crs", "n_scenes", "mndwi_threshold_raw",
                "mndwi_threshold_used", "ndvi_threshold_used", "missing_pct",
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
                "ndvi_threshold_used": 0.25,
                "missing_pct": missing_pct,
            }
        )
    return out_tif, out_csv


def compute_water_mask_from_local_raster(
    raster_path: str,
    out_mask_tif: str,
    water_offset: float = 0.0,
) -> str:
    """
    Pure-GDAL fallback converting any local 1-band binary or multi-band optical GeoTIFF
    into a canonical 10-band mask GeoTIFF readable by the 9-Step Polygon-First Engine.
    """
    ds = gdal.Open(raster_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Could not open local raster: {raster_path}")
    try:
        n_bands = ds.RasterCount
        # Check if already a 10-band GEE/NoGEE mask stack
        if n_bands >= 10:
            for i in range(1, n_bands + 1):
                if str(ds.GetRasterBand(i).GetDescription() or "").strip().lower() == "water":
                    return raster_path
        gt = ds.GetGeoTransform()
        proj_wkt = ds.GetProjection()
        srs = osr.SpatialReference(wkt=proj_wkt) if proj_wkt else osr.SpatialReference()
        if proj_wkt:
            srs.AutoIdentifyEPSG()
        code = srs.GetAuthorityCode(None)
        epsg = int(code) if code else 3857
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
            with np.errstate(divide="ignore", invalid="ignore"):
                mndwi = (b_g - b_s) / (b_g + b_s)
            _, t_used = _otsu_256(mndwi, -0.08, 0.15, fallback=0.0)
            water = (np.isfinite(mndwi) & (mndwi > (t_used + water_offset))).astype(np.uint8)
            ndvi = np.zeros_like(mndwi)
            bsi = np.zeros_like(mndwi)
            n_obs = np.where(np.isfinite(mndwi), 1, 0).astype(np.int16)
    finally:
        ds = None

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
