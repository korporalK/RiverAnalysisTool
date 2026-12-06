# -*- coding: utf-8 -*-
"""
Stage 2: Per-date SCL quality masking, temporal nanmedian compositing,
local Landsat C2 L2 void infilling, and spectral index calculation.
"""

import datetime
import glob
import os
import time
import warnings
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from osgeo import gdal
import pyproj

from scripts.pipelines.nogee_pipeline import GridSpec


_REPO_ROOT = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
)

_SCL_INVALID_WITH_CIRRUS = (0, 1, 2, 3, 7, 8, 9, 10, 11)
_SCL_INVALID_NO_CIRRUS = (0, 1, 2, 3, 7, 8, 9, 11)

# Optical band mappings: canonical Stage 1 name <-> Sentinel-2 band code <-> Landsat C2 L2 suffix
_BAND_SPECS = (
    ("blue", "B2", "SR_B2"),
    ("green", "B3", "SR_B3"),
    ("red", "B4", "SR_B4"),
    ("nir", "B8", "SR_B5"),
    ("swir16", "B11", "SR_B6"),
)


def _log_msg(msg: str, level: str = "INFO") -> None:
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] [Stage02-Composite] {msg}", flush=True)


def _get_band(bands_dict: Dict[str, np.ndarray], stac_key: str, s2_key: str) -> np.ndarray:
    if stac_key in bands_dict:
        return bands_dict[stac_key]
    if s2_key in bands_dict:
        return bands_dict[s2_key]
    raise KeyError(f"Expected band '{stac_key}' or '{s2_key}' in bands_dict; got {list(bands_dict.keys())}")


def mask_sentinel2_scl(scl_array: np.ndarray, mask_cirrus: bool = True) -> np.ndarray:
    """
    Decode Sentinel-2 SCL array using exact `RiverBodyExtractor.mask_sentinel2_scl` semantics.

    Masks classes `{0, 1, 2, 3, 7, 8, 9, 10, 11}` when `mask_cirrus=True`
    (or `{0, 1, 2, 3, 7, 8, 9, 11}` when `mask_cirrus=False`).
    """
    invalid = _SCL_INVALID_WITH_CIRRUS if mask_cirrus else _SCL_INVALID_NO_CIRRUS
    scl_arr = np.asarray(scl_array)
    if np.issubdtype(scl_arr.dtype, np.integer):
        if scl_arr.dtype == np.uint8:
            lut = np.ones(256, dtype=bool)
            lut[list(invalid)] = False
            return lut[scl_arr]
        return ~np.isin(scl_arr, invalid)
    return ~np.isin(scl_arr, invalid)


def mask_landsat_qa_pixel(qa_array: np.ndarray) -> np.ndarray:
    """
    Decode Landsat Collection 2 Level-2 QA_PIXEL bitmask.

    Masks Fill(0), Dilated Cloud(1), Cirrus(2), Cloud(3), Cloud Shadow(4), Snow(5);
    retains Clear(6) and Water(7).
    """
    invalid_bits = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)
    return (np.asarray(qa_array, dtype=np.uint16) & invalid_bits) == 0


def apply_s2_quality_mask(
    bands_dict: Dict[str, np.ndarray],
    mask_cirrus: bool = True,
) -> np.ndarray:
    """
    Build per-date boolean validity mask from Sentinel-2 SCL and optical bands.

    Requires:
    - SCL clear (`mask_sentinel2_scl(..., mask_cirrus=mask_cirrus)`)
    - Finite reflectance across `blue`/`B2`, `green`/`B3`, `red`/`B4`, `nir`/`B8`, `swir16`/`B11`
    - `green >= 0.02` to reject deep mountain shadows and zero-edge artifacts
    """
    scl = _get_band(bands_dict, "scl", "SCL")
    blue = _get_band(bands_dict, "blue", "B2")
    green = _get_band(bands_dict, "green", "B3")
    red = _get_band(bands_dict, "red", "B4")
    nir = _get_band(bands_dict, "nir", "B8")
    swir16 = _get_band(bands_dict, "swir16", "B11")

    valid = mask_sentinel2_scl(scl, mask_cirrus=mask_cirrus)
    valid &= (
        np.isfinite(blue)
        & np.isfinite(green)
        & np.isfinite(red)
        & np.isfinite(nir)
        & np.isfinite(swir16)
    )
    valid &= green >= 0.02
    return valid.astype(bool, copy=False)


def _discover_landsat_scenes(landsat_dir: str) -> List[Dict[str, str]]:
    """Locate Landsat C2 L2 scene directories containing QA_PIXEL and SR_B2..SR_B6."""
    resolved = landsat_dir
    if not os.path.isdir(resolved) and not os.path.isabs(resolved):
        candidate = os.path.join(_REPO_ROOT, landsat_dir)
        if os.path.isdir(candidate):
            resolved = candidate
    if not os.path.isdir(resolved):
        return []

    scenes: List[Dict[str, str]] = []
    candidate_dirs = [resolved] + [
        os.path.join(resolved, d)
        for d in sorted(os.listdir(resolved))
        if os.path.isdir(os.path.join(resolved, d))
    ]
    for sdir in candidate_dirs:
        qa_matches = glob.glob(os.path.join(sdir, "*_QA_PIXEL.TIF")) + glob.glob(
            os.path.join(sdir, "*_QA_PIXEL.tif")
        )
        if not qa_matches:
            continue
        band_paths: Dict[str, str] = {"QA_PIXEL": qa_matches[0]}
        complete = True
        for stac_key, s2_key, ls_suffix in _BAND_SPECS:
            matches = glob.glob(os.path.join(sdir, f"*_{ls_suffix}.TIF")) + glob.glob(
                os.path.join(sdir, f"*_{ls_suffix}.tif")
            )
            if not matches:
                complete = False
                break
            band_paths[s2_key] = matches[0]
        if complete:
            scenes.append(band_paths)
    return scenes


def _raster_intersects_grid(tif_path: str, grid_10m: GridSpec) -> bool:
    """Return True if raster bounding box overlaps `grid_10m` in target UTM coordinates."""
    ds = gdal.Open(tif_path, gdal.GA_ReadOnly)
    if ds is None:
        return False
    try:
        gt = ds.GetGeoTransform()
        w, h = ds.RasterXSize, ds.RasterYSize
        s_xmin = float(gt[0])
        s_ymax = float(gt[3])
        s_xmax = s_xmin + float(w) * float(gt[1])
        s_ymin = s_ymax + float(h) * float(gt[5])
        src_wkt = ds.GetProjection()
    finally:
        ds = None

    if not src_wkt:
        return False

    tf = pyproj.Transformer.from_crs(src_wkt, grid_10m.epsg_str, always_xy=True)
    corners = (
        (s_xmin, s_ymin),
        (s_xmin, s_ymax),
        (s_xmax, s_ymin),
        (s_xmax, s_ymax),
    )
    tx_xs, tx_ys = zip(*(tf.transform(x, y) for x, y in corners))
    g_xmin, g_ymin, g_xmax, g_ymax = grid_10m.bounds
    return (
        (min(tx_xs) < g_xmax)
        and (max(tx_xs) > g_xmin)
        and (min(tx_ys) < g_ymax)
        and (max(tx_ys) > g_ymin)
    )


def _warp_local_raster_to_grid(
    tif_path: str,
    grid: GridSpec,
    src_nodata: float = 0.0,
    dst_nodata: float = 0.0,
    resample_alg: int = gdal.GRA_Bilinear,
) -> np.ndarray:
    gdal.UseExceptions()
    xmin, ymin, xmax, ymax = grid.bounds
    ds = gdal.Warp(
        "",
        tif_path,
        format="MEM",
        dstSRS=grid.epsg_str,
        outputBounds=[xmin, ymin, xmax, ymax],
        width=int(grid.width),
        height=int(grid.height),
        resampleAlg=resample_alg,
        srcNodata=src_nodata,
        dstNodata=dst_nodata,
    )
    if ds is None:
        raise RuntimeError(f"gdal.Warp failed for Landsat raster: {tif_path}")
    try:
        return ds.GetRasterBand(1).ReadAsArray()
    finally:
        ds = None


def infill_voids_from_local_landsat(
    composite_bands: Dict[str, np.ndarray],
    n_obs: np.ndarray,
    grid_10m: GridSpec,
    bbox_wgs84: Sequence[float],
    landsat_dir: str = "scratch/Landsat_Ganga_2022",
    hls_harmonize: bool = True,
) -> Tuple[Dict[str, np.ndarray], np.ndarray, int]:
    """
    Fill remaining `n_obs == 0` void pixels using intersecting local Landsat C2 L2 scenes.

    Decodes `QA_PIXEL` via `mask_landsat_qa_pixel`, applies official Collection 2 L2 surface
    reflectance scaling (`DN * 0.0000275 - 0.2`, clipped to `[0.0001, 1.0]`), optionally
    applies Claverie et al. (2018) HLS OLI->MSI bandpass harmonization, warps optical bands
    with bilinear resampling to `grid_10m`, and fills ONLY pixels where `n_obs == 0`.
    """
    from river_analysis._stac_ingest import harmonize_landsat_to_s2

    _ = bbox_wgs84  # spatial intersection is checked directly against grid_10m bounds
    void_mask = n_obs == 0
    if not np.any(void_mask):
        return composite_bands, n_obs, 0

    scenes = _discover_landsat_scenes(landsat_dir)
    if not scenes:
        return composite_bands, n_obs, 0

    intersecting = [s for s in scenes if _raster_intersects_grid(s["QA_PIXEL"], grid_10m)]
    if not intersecting:
        return composite_bands, n_obs, 0

    # Key mapping so both B2..B11 and blue..swir16 inputs are preserved seamlessly
    use_s2_keys = "B2" in composite_bands
    key_lookup = {s2_key: (s2_key if use_s2_keys else stac_key) for stac_key, s2_key, _ in _BAND_SPECS}

    out_bands = {k: np.array(v, copy=True) for k, v in composite_bands.items()}
    out_n_obs = np.array(n_obs, copy=True)

    per_band_stacks: Dict[str, List[np.ndarray]] = {s2_key: [] for _, s2_key, _ in _BAND_SPECS}
    valid_counts = np.zeros(void_mask.shape, dtype=np.int16)

    for scene in intersecting:
        qa_warped = _warp_local_raster_to_grid(
            scene["QA_PIXEL"],
            grid_10m,
            src_nodata=1.0,
            dst_nodata=1.0,
            resample_alg=gdal.GRA_NearestNeighbour,
        )
        qa_clear = mask_landsat_qa_pixel(qa_warped) & void_mask
        if not np.any(qa_clear):
            continue

        scene_bands: Dict[str, np.ndarray] = {}
        scene_valid = qa_clear.copy()
        for stac_key, s2_key, _ in _BAND_SPECS:
            dn = _warp_local_raster_to_grid(
                scene[s2_key],
                grid_10m,
                src_nodata=0.0,
                dst_nodata=0.0,
                resample_alg=gdal.GRA_Bilinear,
            )
            dn_f = dn.astype(np.float32)
            scene_valid &= np.isfinite(dn_f) & (dn_f > 0.0)
            refl = np.full(dn_f.shape, np.nan, dtype=np.float32)
            mask_px = scene_valid
            if np.any(mask_px):
                ls_refl = np.clip(dn_f[mask_px] * 0.0000275 - 0.2, 0.0001, 1.0)
                if hls_harmonize:
                    ls_refl = harmonize_landsat_to_s2(ls_refl, stac_key)
                refl[mask_px] = ls_refl
            scene_bands[s2_key] = refl

        if not np.any(scene_valid):
            continue

        valid_counts += scene_valid.astype(np.int16)
        for _, s2_key, _ in _BAND_SPECS:
            arr = scene_bands[s2_key]
            arr[~scene_valid] = np.nan
            per_band_stacks[s2_key].append(arr)

    fill_mask = void_mask & (valid_counts > 0)
    infill_pixels = int(np.sum(fill_mask))
    if infill_pixels == 0:
        return out_bands, out_n_obs, 0

    for _, s2_key, _ in _BAND_SPECS:
        stack_list = per_band_stacks[s2_key]
        if len(stack_list) == 1:
            ls_med = stack_list[0]
        else:
            stack = np.stack(stack_list, axis=0)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                ls_med = np.nanmedian(stack, axis=0).astype(np.float32)
        target_key = key_lookup[s2_key]
        out_bands[target_key][fill_mask] = ls_med[fill_mask]

    out_n_obs[fill_mask] = valid_counts[fill_mask]
    return out_bands, out_n_obs, infill_pixels


def _normalized_diff(num_a: np.ndarray, num_b: np.ndarray) -> np.ndarray:
    a = np.asarray(num_a, dtype=np.float32)
    b = np.asarray(num_b, dtype=np.float32)
    denom = a + b
    out = np.full(a.shape, np.nan, dtype=np.float32)
    valid = np.isfinite(a) & np.isfinite(b) & (np.abs(denom) > 1e-6)
    if np.any(valid):
        out[valid] = np.clip((a[valid] - b[valid]) / denom[valid], -1.0, 1.0)
    return out


def compute_spectral_indices(composite_bands: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
    """
    Compute clamped `MNDWI`, `NDVI`, `BSI`, `NDWI`, `AWEIsh`, and `AWEInsh` from surface reflectance.
    """
    blue = _get_band(composite_bands, "blue", "B2").astype(np.float32, copy=False)
    green = _get_band(composite_bands, "green", "B3").astype(np.float32, copy=False)
    red = _get_band(composite_bands, "red", "B4").astype(np.float32, copy=False)
    nir = _get_band(composite_bands, "nir", "B8").astype(np.float32, copy=False)
    swir16 = _get_band(composite_bands, "swir16", "B11").astype(np.float32, copy=False)
    swir2 = composite_bands.get("swir22", composite_bands.get("B12", swir16)).astype(
        np.float32, copy=False
    )

    mndwi = _normalized_diff(green, swir16)
    ndvi = _normalized_diff(nir, red)
    ndwi = _normalized_diff(green, nir)

    # BSI = ((SWIR1 + Red) - (NIR + Blue)) / ((SWIR1 + Red) + (NIR + Blue))
    bsi_num = (swir16 + red) - (nir + blue)
    bsi_den = (swir16 + red) + (nir + blue)
    bsi = np.full(green.shape, np.nan, dtype=np.float32)
    bsi_valid = (
        np.isfinite(blue)
        & np.isfinite(red)
        & np.isfinite(nir)
        & np.isfinite(swir16)
        & (np.abs(bsi_den) > 1e-6)
    )
    if np.any(bsi_valid):
        bsi[bsi_valid] = np.clip(bsi_num[bsi_valid] / bsi_den[bsi_valid], -1.0, 1.0)

    # Feyisa et al. (2014) AWEIsh & AWEInsh (falling back to swir16 when swir22 is absent)
    all_finite = (
        np.isfinite(blue)
        & np.isfinite(green)
        & np.isfinite(nir)
        & np.isfinite(swir16)
        & np.isfinite(swir2)
    )
    awei_sh = np.full(green.shape, np.nan, dtype=np.float32)
    if np.any(all_finite):
        raw_sh = (
            blue[all_finite]
            + 2.5 * green[all_finite]
            - 1.5 * (nir[all_finite] + swir16[all_finite])
            - 0.25 * swir2[all_finite]
        )
        awei_sh[all_finite] = np.clip(raw_sh, -3.25, 3.5)

    awei_nsh_valid = np.isfinite(green) & np.isfinite(nir) & np.isfinite(swir16) & np.isfinite(swir2)
    awei_nsh = np.full(green.shape, np.nan, dtype=np.float32)
    if np.any(awei_nsh_valid):
        raw_nsh = (
            4.0 * (green[awei_nsh_valid] - swir16[awei_nsh_valid])
            - (0.25 * nir[awei_nsh_valid] + 2.75 * swir2[awei_nsh_valid])
        )
        awei_nsh[awei_nsh_valid] = np.clip(raw_nsh, -7.0, 4.0)

    return {
        "MNDWI": mndwi,
        "NDVI": ndvi,
        "BSI": bsi,
        "NDWI": ndwi,
        "AWEIsh": awei_sh,
        "AWEInsh": awei_nsh,
    }


def mask_and_composite(
    stage1_data: Dict[str, Any],
    landsat_dir: str = "scratch/Landsat_Ganga_2022",
    mask_cirrus: bool = True,
) -> Dict[str, Any]:
    """
    Apply per-date Sentinel-2 quality masks, compute temporal `nanmedian` composite and
    `n_obs`, optionally infill `n_obs == 0` voids from local Landsat C2 L2 scenes, and
    compute spectral indices for Stage 3.
    """
    t0 = time.perf_counter()
    date_stacks: Dict[str, Dict[str, np.ndarray]] = stage1_data["date_stacks"]
    grid_10m: GridSpec = stage1_data["grid_10m"]
    grid_30m: GridSpec = stage1_data["grid_30m"]
    bbox_wgs84 = stage1_data.get("bbox_wgs84")
    reach_name = stage1_data.get("reach_name", "unknown")

    dates = sorted(date_stacks.keys())
    if not dates:
        raise ValueError("stage1_data['date_stacks'] is empty.")

    h, w = int(grid_10m.height), int(grid_10m.width)
    n_dates = len(dates)

    valid_masks = np.zeros((n_dates, h, w), dtype=bool)
    for idx, dt_str in enumerate(dates):
        valid_masks[idx] = apply_s2_quality_mask(date_stacks[dt_str], mask_cirrus=mask_cirrus)

    n_obs = np.sum(valid_masks, axis=0, dtype=np.int16)

    composite_bands: Dict[str, np.ndarray] = {}
    for stac_key, s2_key, _ in _BAND_SPECS:
        if n_dates == 1:
            arr = _get_band(date_stacks[dates[0]], stac_key, s2_key).astype(np.float32, copy=True)
            arr[~valid_masks[0]] = np.nan
            composite_bands[s2_key] = arr
        else:
            stack = np.full((n_dates, h, w), np.nan, dtype=np.float32)
            for idx, dt_str in enumerate(dates):
                vm = valid_masks[idx]
                if np.any(vm):
                    band_arr = _get_band(date_stacks[dt_str], stac_key, s2_key)
                    stack[idx, vm] = band_arr[vm]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                med = np.nanmedian(stack, axis=0).astype(np.float32)
            del stack
            composite_bands[s2_key] = med

    landsat_infill_pixels = 0
    if landsat_dir:
        composite_bands, n_obs, landsat_infill_pixels = infill_voids_from_local_landsat(
            composite_bands=composite_bands,
            n_obs=n_obs,
            grid_10m=grid_10m,
            bbox_wgs84=bbox_wgs84,
            landsat_dir=landsat_dir,
        )

    indices = compute_spectral_indices(composite_bands)

    n_obs_zero_pixels = int(np.sum(n_obs == 0))
    missing_pct = round(100.0 * n_obs_zero_pixels / float(n_obs.size), 4)
    composite_seconds = round(time.perf_counter() - t0, 3)

    _log_msg(
        f"[{reach_name}] Stage 2 complete in {composite_seconds:.2f}s | "
        f"missing={missing_pct:.3f}% ({n_obs_zero_pixels:,} px), "
        f"landsat_infill={landsat_infill_pixels:,} px"
    )

    n_stac_total = int(stage1_data.get("n_stac_scenes_total", 0))
    n_dates_used = int(stage1_data.get("n_dates_used", n_dates))
    ingest_seconds = float(stage1_data.get("ingest_seconds", 0.0))

    return {
        "reach_name": reach_name,
        "crs_epsg": int(grid_10m.crs_epsg),
        "composite_bands": composite_bands,
        "indices": indices,
        "n_obs": n_obs,
        "grid_10m": grid_10m,
        "dem_30m": stage1_data["dem_30m"],
        "grid_30m": grid_30m,
        "dem_tiles_used": stage1_data.get("dem_tiles_used", []),
        "n_stac_scenes_total": n_stac_total,
        "n_dates_used": n_dates_used,
        "window_start": stage1_data.get("window_start", "2022-10-15"),
        "window_end": stage1_data.get("window_end", "2022-11-30"),
        "stats": {
            "n_obs_zero_pixels": n_obs_zero_pixels,
            "missing_pct": float(missing_pct),
            "landsat_infill_pixels": int(landsat_infill_pixels),
            "composite_seconds": float(composite_seconds),
            "n_stac_scenes_total": n_stac_total,
            "n_dates_used": n_dates_used,
            "ingest_seconds": ingest_seconds,
        },
    }


__all__ = [
    "mask_sentinel2_scl",
    "mask_landsat_qa_pixel",
    "apply_s2_quality_mask",
    "infill_voids_from_local_landsat",
    "compute_spectral_indices",
    "mask_and_composite",
]
