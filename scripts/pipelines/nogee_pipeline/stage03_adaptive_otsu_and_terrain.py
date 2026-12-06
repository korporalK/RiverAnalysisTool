# -*- coding: utf-8 -*-
"""
stage03_adaptive_otsu_and_terrain.py

Stage 3 of the GEE-bypass pipeline:
1. Local 256-bin Otsu thresholding (reproducing `otsu_server` from `gee_river_exporter.py`)
2. Dynamic World-free water-seeded adaptive Otsu thresholding + 2-tier spatial hysteresis
   and 10-band Int16 mask stack generation matching GEE River Input Export v2
3. Terrain slope in degrees from 30m Copernicus DEM (edge/NaN safe)
4. Relative riverbed relief (HAND) via TopographicConstraint.extract_riverbed_profile + cKDTree
5. GeoTIFF + config CSV export with zero Earth Engine dependency
"""

from __future__ import annotations

import csv
import os
import sys
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pyproj
from osgeo import gdal, ogr, osr
from scipy.ndimage import distance_transform_edt, label as ndimage_label
from scipy.spatial import cKDTree
from shapely import wkt as shapely_wkt
from shapely.geometry import LineString, MultiLineString, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform

gdal.UseExceptions()
ogr.UseExceptions()

try:
    from scripts.arcpy_engines import TopographicConstraint
except ImportError:
    _engines_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "arcpy_engines",
    )
    if _engines_dir not in sys.path:
        sys.path.insert(0, _engines_dir)
    import TopographicConstraint


MASK_BAND_NAMES: Tuple[str, ...] = (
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

DEM_BAND_NAMES: Tuple[str, ...] = ("elev_m", "slope_deg", "hand_m")

CONFIG_CSV_COLUMNS: Tuple[str, ...] = (
    "system:index",
    "crs",
    "dw_collection",
    "label",
    "mndwi_threshold_raw",
    "mndwi_threshold_used",
    "n_scenes",
    "ndvi_threshold_raw",
    "ndvi_threshold_used",
    "rail_mndwi",
    "rail_ndvi",
    "s2_collection",
    "scale_m",
    "window_end",
    "window_start",
    "year",
    ".geo",
    "n_dates_used",
    "landsat_infill_pixels",
    "missing_pct",
    "seed_core_pixels",
    "seed_mask_pixels",
    "water_pixels",
)


def _unpack_grid(grid: Any) -> Tuple[int, Tuple[float, ...], int, int, float]:
    """Extracts (crs_epsg, gt, width, height, res_m) from a GridSpec or dict."""
    if isinstance(grid, dict):
        gt = tuple(float(v) for v in grid["gt"])
        return (
            int(grid["crs_epsg"]),
            gt,
            int(grid["width"]),
            int(grid["height"]),
            float(grid.get("res_m", abs(gt[1]))),
        )
    gt = tuple(float(v) for v in grid.gt)
    return (
        int(grid.crs_epsg),
        gt,
        int(grid.width),
        int(grid.height),
        float(getattr(grid, "res_m", abs(gt[1]))),
    )


def _grid_bounds(grid: Any) -> Tuple[float, float, float, float]:
    """Returns (xmin, ymin, xmax, ymax) in the grid's projected CRS."""
    _, gt, width, height, _ = _unpack_grid(grid)
    x0 = gt[0]
    x1 = gt[0] + width * gt[1]
    y0 = gt[3]
    y1 = gt[3] + height * gt[5]
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _get_array_by_aliases(mapping: Dict[str, np.ndarray], *aliases: str) -> np.ndarray:
    """Looks up a raster band/index array across canonical and alias key names."""
    for key in aliases:
        if key in mapping and mapping[key] is not None:
            return np.asarray(mapping[key], dtype=np.float32)
    lower_map = {str(k).lower(): v for k, v in mapping.items()}
    for key in aliases:
        val = lower_map.get(key.lower())
        if val is not None:
            return np.asarray(val, dtype=np.float32)
    raise KeyError(
        f"Expected one of {aliases} in dict, found keys: {list(mapping.keys())}"
    )


def otsu_threshold_256(
    values_1d: np.ndarray,
    vmin: float = -1.0,
    vmax: float = 1.0,
) -> float:
    """
    Exact local reproduction of `otsu_server` from `scripts/gee_river_exporter.py`.

    Builds a 256-bin histogram over finite values in `[vmin, vmax]`, maximizes
    between-class variance `a_count*(a_mean - mean)^2 + b_count*(b_mean - mean)^2`
    across non-empty splits, and returns the threshold bin center.
    """
    vals = np.asarray(values_1d, dtype=np.float64).ravel()
    vals = vals[np.isfinite(vals)]
    vals = vals[(vals >= vmin) & (vals <= vmax)]
    if vals.size == 0:
        return float(0.5 * (vmin + vmax))

    counts, edges = np.histogram(vals, bins=256, range=(float(vmin), float(vmax)))
    centers = 0.5 * (edges[:-1] + edges[1:])
    counts_f = counts.astype(np.float64)
    total = float(counts_f.sum())
    if total <= 0.0:
        return float(0.5 * (vmin + vmax))

    sum_val = float(np.sum(centers * counts_f))
    mean = sum_val / total

    a_count = np.cumsum(counts_f)[:-1]
    b_count = total - a_count
    valid_splits = (a_count > 0.0) & (b_count > 0.0)
    if not np.any(valid_splits):
        return float(centers[int(np.argmax(counts_f))])

    a_sum = np.cumsum(counts_f * centers)[:-1]
    a_mean = np.zeros_like(a_count)
    b_mean = np.zeros_like(b_count)
    a_mean[valid_splits] = a_sum[valid_splits] / a_count[valid_splits]
    b_mean[valid_splits] = (sum_val - a_sum[valid_splits]) / b_count[valid_splits]

    bss = np.full_like(a_count, -1.0)
    bss[valid_splits] = (
        a_count[valid_splits] * (a_mean[valid_splits] - mean) ** 2
        + b_count[valid_splits] * (b_mean[valid_splits] - mean) ** 2
    )
    max_bss = float(np.max(bss[valid_splits]))
    tied = valid_splits & np.isclose(bss, max_bss, rtol=1e-12, atol=1e-12)
    return float(np.mean(centers[: len(bss)][tied]))


def _rasterize_corridor_mask(
    guide_line_proj: BaseGeometry,
    grid_10m: Any,
    corridor_radius_m: float = 4000.0,
) -> Optional[np.ndarray]:
    """Rasterizes a buffered river corridor around `guide_line_proj` onto `grid_10m`."""
    if guide_line_proj is None or getattr(guide_line_proj, "is_empty", True):
        return None
    if grid_10m is None:
        return None

    crs_epsg, gt, width, height, _ = _unpack_grid(grid_10m)
    xmin, ymin, xmax, ymax = _grid_bounds(grid_10m)
    grid_box = box(xmin, ymin, xmax, ymax)
    clipped = guide_line_proj.intersection(grid_box.buffer(corridor_radius_m))
    if clipped.is_empty:
        return None

    corridor = clipped.buffer(corridor_radius_m).intersection(grid_box)
    if corridor.is_empty:
        return None

    mem_drv = gdal.GetDriverByName("MEM")
    ds = mem_drv.Create("", width, height, 1, gdal.GDT_Byte)
    ds.SetGeoTransform(gt)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(crs_epsg)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).Fill(0)

    ogr_drv = ogr.GetDriverByName("Memory")
    ogr_ds = ogr_drv.CreateDataSource("")
    ogr_lyr = ogr_ds.CreateLayer("corridor", srs, ogr.wkbMultiPolygon)
    feat = ogr.Feature(ogr_lyr.GetLayerDefn())
    feat.SetGeometry(ogr.CreateGeometryFromWkt(corridor.wkt))
    ogr_lyr.CreateFeature(feat)

    gdal.RasterizeLayer(ds, [1], ogr_lyr, burn_values=[1])
    mask = ds.GetRasterBand(1).ReadAsArray().astype(bool)
    ds = None
    ogr_ds = None
    return mask


def compute_seeded_otsu_masks(
    indices: Dict[str, np.ndarray],
    composite_bands: Dict[str, np.ndarray],
    n_obs: np.ndarray,
    rail_mndwi: Tuple[float, float] = (-0.25, 0.25),
    rail_ndvi: Tuple[float, float] = (0.10, 0.45),
    seed_radius_m: float = 250.0,
    pixel_res_m: float = 10.0,
    guide_line_proj: Optional[BaseGeometry] = None,
    grid_10m: Optional[Any] = None,
    corridor_seed_radius_m: float = 4000.0,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """
    Computes adaptive water/vegetation/bare/built masks and stacks the GEE v2-compatible
    10-band Int16 raster:
      0: round(MNDWI * 10000)
      1: round(NDVI  * 10000)
      2: round(BSI   * 10000)
      3: water (0/1)
      4: veg   (0/1)
      5: bare  (0/1)
      6: built (0/1)
      7: dw_bare (0/1)
      8: dw_label (0=water, 1=veg, 6=bare, 7=built; 0 on invalid)
      9: n_obs (0 on invalid)
    """
    mndwi = _get_array_by_aliases(indices, "MNDWI")
    ndvi = _get_array_by_aliases(indices, "NDVI")
    bsi = _get_array_by_aliases(indices, "BSI")
    b11 = _get_array_by_aliases(composite_bands, "B11", "swir16", "SWIR1", "swir1")
    n_obs_arr = np.asarray(n_obs)

    if mndwi.shape != ndvi.shape or mndwi.shape != bsi.shape or mndwi.shape != b11.shape or mndwi.shape != n_obs_arr.shape:
        raise ValueError(
            f"Shape mismatch in compute_seeded_otsu_masks: "
            f"MNDWI={mndwi.shape}, NDVI={ndvi.shape}, BSI={bsi.shape}, B11={b11.shape}, n_obs={n_obs_arr.shape}"
        )

    valid = (n_obs_arr > 0) & np.isfinite(mndwi) & np.isfinite(ndvi)
    b11_ok = np.isfinite(b11)
    bsi_ok = np.isfinite(bsi)

    corridor_mask: Optional[np.ndarray] = None
    if guide_line_proj is not None and grid_10m is not None:
        corridor_mask = _rasterize_corridor_mask(
            guide_line_proj, grid_10m, corridor_radius_m=float(corridor_seed_radius_m)
        )

    # 1. Construct water+shoreline seed without Dynamic World
    base_seed_mask = (ndvi < 0.15) & b11_ok & (b11 < 0.18) & valid
    used_corridor = False
    used_fallback_seed = False

    if corridor_mask is not None and np.any(corridor_mask):
        cand_core = (mndwi > 0.0) & base_seed_mask & corridor_mask
        if np.count_nonzero(cand_core) >= 200:
            water_seed_core = cand_core
            used_corridor = True
        else:
            cand_core_fb = (mndwi > -0.05) & base_seed_mask & corridor_mask
            if np.count_nonzero(cand_core_fb) >= 200:
                water_seed_core = cand_core_fb
                used_corridor = True
                used_fallback_seed = True
            else:
                water_seed_core = (mndwi > 0.0) & base_seed_mask
                if np.count_nonzero(water_seed_core) < 200:
                    water_seed_core = (mndwi > -0.05) & base_seed_mask
                    used_fallback_seed = True
    else:
        water_seed_core = (mndwi > 0.0) & base_seed_mask
        if np.count_nonzero(water_seed_core) < 200:
            water_seed_core = (mndwi > -0.05) & base_seed_mask
            used_fallback_seed = True

    radius_px = max(0.0, float(seed_radius_m) / float(pixel_res_m))
    if np.any(water_seed_core):
        seed_mask = (distance_transform_edt(~water_seed_core) <= radius_px) & valid
    else:
        seed_mask = np.zeros_like(valid, dtype=bool)

    n_seed = int(np.count_nonzero(seed_mask))
    if n_seed > 200:
        t_w_raw = otsu_threshold_256(mndwi[seed_mask], vmin=-1.0, vmax=1.0)
    elif np.any(valid):
        t_w_raw = otsu_threshold_256(mndwi[valid], vmin=-1.0, vmax=1.0)
    else:
        t_w_raw = 0.0

    t_w = float(np.clip(t_w_raw, float(rail_mndwi[0]), float(rail_mndwi[1])))

    # 2. Core water + 2-tier spatial hysteresis (+ optional MNDWI + AWEIsh + NDWI ensemble shadow veto)
    from river_analysis._stac_ingest import is_ensemble_water_method

    ndwi = indices.get("NDWI") if "NDWI" in indices else indices.get("ndwi")
    awei_sh = indices.get("AWEIsh") if "AWEIsh" in indices else indices.get("awei_sh")
    if is_ensemble_water_method(water_index_method) and (awei_sh is not None or ndwi is not None):
        awei_ok = np.isfinite(awei_sh) & (awei_sh > -0.02) if awei_sh is not None else np.ones_like(valid, dtype=bool)
        ndwi_ok = np.isfinite(ndwi) & (ndwi > -0.05) if ndwi is not None else np.zeros_like(valid, dtype=bool)
        ensemble_guard = (awei_ok | ndwi_ok) | (mndwi > max(0.35, float(t_w) + 0.25))
    else:
        ensemble_guard = np.ones_like(valid, dtype=bool)

    water_core = (mndwi > t_w) & (ndvi < 0.20) & valid & ensemble_guard
    t_w_low = max(float(rail_mndwi[0]), t_w - 0.05)
    candidates = (mndwi > t_w_low) & (ndvi < 0.18) & b11_ok & (b11 < 0.20) & valid & ensemble_guard

    if np.any(water_core):
        combined = candidates | water_core
        labeled, n_comp = ndimage_label(combined, structure=np.ones((3, 3), dtype=np.int8))
        touching_ids = np.unique(labeled[water_core])
        touching_ids = touching_ids[touching_ids > 0]
        keep_lookup = np.zeros(n_comp + 1, dtype=bool)
        keep_lookup[touching_ids] = True
        water_bool = keep_lookup[labeled] & valid
    else:
        water_bool = np.zeros_like(valid, dtype=bool)

    # 3. Vegetation thresholding on non-water valid pixels
    non_water_valid = (~water_bool) & valid
    if np.any(non_water_valid):
        t_v_raw = otsu_threshold_256(ndvi[non_water_valid], vmin=-1.0, vmax=1.0)
    else:
        t_v_raw = float(rail_ndvi[0])

    t_v = float(np.clip(t_v_raw, float(rail_ndvi[0]), float(rail_ndvi[1])))
    veg_bool = (ndvi > t_v) & non_water_valid

    # 4. Built-up / bare spectral proxy & synthesized Dynamic World label
    built_bool = (
        non_water_valid
        & (~veg_bool)
        & bsi_ok
        & (bsi > 0.08)
        & (ndvi < 0.25)
        & (mndwi < -0.10)
    )
    bare_bool = non_water_valid & (~veg_bool) & (~built_bool)
    dw_bare_bool = bare_bool

    dw_label = np.zeros(mndwi.shape, dtype=np.int16)
    dw_label[veg_bool] = 1
    dw_label[bare_bool] = 6
    dw_label[built_bool] = 7
    dw_label[water_bool] = 0

    # 5. Stack 10 Int16 bands in exact GEE v2 order, unmasking invalid pixels to 0
    mndwi_i16 = np.clip(
        np.round(np.where(valid, mndwi, 0.0) * 10000.0), -32768, 32767
    ).astype(np.int16)
    ndvi_i16 = np.clip(
        np.round(np.where(valid, ndvi, 0.0) * 10000.0), -32768, 32767
    ).astype(np.int16)
    bsi_i16 = np.clip(
        np.round(np.where(valid & bsi_ok, bsi, 0.0) * 10000.0), -32768, 32767
    ).astype(np.int16)

    water_i16 = water_bool.astype(np.int16)
    veg_i16 = veg_bool.astype(np.int16)
    bare_i16 = bare_bool.astype(np.int16)
    built_i16 = built_bool.astype(np.int16)
    dw_bare_i16 = dw_bare_bool.astype(np.int16)
    n_obs_i16 = np.clip(np.where(valid, n_obs_arr, 0), 0, 32767).astype(np.int16)

    mask_stack = np.stack(
        [
            mndwi_i16,
            ndvi_i16,
            bsi_i16,
            water_i16,
            veg_i16,
            bare_i16,
            built_i16,
            dw_bare_i16,
            dw_label,
            n_obs_i16,
        ],
        axis=0,
    ).astype(np.int16, copy=False)

    meta: Dict[str, Any] = {
        "mndwi_threshold_raw": round(float(t_w_raw), 4),
        "mndwi_threshold_used": round(float(t_w), 4),
        "ndvi_threshold_raw": round(float(t_v_raw), 4),
        "ndvi_threshold_used": round(float(t_v), 4),
        "rail_mndwi": f"{rail_mndwi[0]},{rail_mndwi[1]}",
        "rail_ndvi": f"{rail_ndvi[0]},{rail_ndvi[1]}",
        "seed_core_pixels": int(np.count_nonzero(water_seed_core)),
        "seed_mask_pixels": n_seed,
        "used_fallback_seed_thresh": used_fallback_seed,
        "used_corridor_seed": used_corridor,
        "water_core_pixels": int(np.count_nonzero(water_core)),
        "water_pixels": int(np.count_nonzero(water_bool)),
        "veg_pixels": int(np.count_nonzero(veg_bool)),
        "bare_pixels": int(np.count_nonzero(bare_bool)),
        "built_pixels": int(np.count_nonzero(built_bool)),
        "valid_pixels": int(np.count_nonzero(valid)),
    }
    return mask_stack, meta


def _finite_axis_diff(arr: np.ndarray, axis: int, spacing: float) -> np.ndarray:
    """
    NaN-aware central finite difference along `axis`, falling back to one-sided
    differences at boundaries or beside NaN cells, and 0 where isolated.
    """
    n = arr.shape[axis]
    out = np.zeros_like(arr, dtype=np.float64)
    if n <= 1:
        return out

    # Central difference for interior slices where both neighbors are finite
    if n >= 3:
        sl_mid = [slice(None)] * 2
        sl_prev = [slice(None)] * 2
        sl_next = [slice(None)] * 2
        sl_mid[axis] = slice(1, -1)
        sl_prev[axis] = slice(0, -2)
        sl_next[axis] = slice(2, None)

        prev_v = arr[tuple(sl_prev)]
        next_v = arr[tuple(sl_next)]
        cur_v = arr[tuple(sl_mid)]

        both_ok = np.isfinite(prev_v) & np.isfinite(next_v)
        fwd_only = (~np.isfinite(prev_v)) & np.isfinite(next_v) & np.isfinite(cur_v)
        bwd_only = np.isfinite(prev_v) & (~np.isfinite(next_v)) & np.isfinite(cur_v)

        mid_out = out[tuple(sl_mid)]
        mid_out[both_ok] = (next_v[both_ok] - prev_v[both_ok]) / (2.0 * spacing)
        mid_out[fwd_only] = (next_v[fwd_only] - cur_v[fwd_only]) / spacing
        mid_out[bwd_only] = (cur_v[bwd_only] - prev_v[bwd_only]) / spacing

    # Start edge (index 0)
    s0 = [slice(None)] * 2
    s1 = [slice(None)] * 2
    s0[axis] = 0
    s1[axis] = 1
    ok0 = np.isfinite(arr[tuple(s0)]) & np.isfinite(arr[tuple(s1)])
    edge0 = out[tuple(s0)]
    edge0[ok0] = (arr[tuple(s1)][ok0] - arr[tuple(s0)][ok0]) / spacing

    # End edge (index -1)
    s_last = [slice(None)] * 2
    s_prev = [slice(None)] * 2
    s_last[axis] = -1
    s_prev[axis] = -2
    ok_end = np.isfinite(arr[tuple(s_last)]) & np.isfinite(arr[tuple(s_prev)])
    edge_end = out[tuple(s_last)]
    edge_end[ok_end] = (arr[tuple(s_last)][ok_end] - arr[tuple(s_prev)][ok_end]) / spacing

    return out


def compute_slope_deg(
    dem_30m: np.ndarray,
    res_x_m: float = 30.0,
    res_y_m: float = 30.0,
) -> np.ndarray:
    """
    Computes terrain slope in degrees from a 2D elevation array using NaN-safe
    central finite differences (matching `ee.Terrain.slope` behavior on GLO-30).
    NaN pixels in `dem_30m` remain NaN in the output.
    """
    elev = np.asarray(dem_30m, dtype=np.float64)
    if elev.ndim != 2:
        raise ValueError(f"Expected 2D DEM array, got shape {elev.shape}")

    dz_dx = _finite_axis_diff(elev, axis=1, spacing=float(abs(res_x_m)))
    dz_dy = _finite_axis_diff(elev, axis=0, spacing=float(abs(res_y_m)))

    slope_deg = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
    slope_deg = np.where(np.isfinite(elev), slope_deg, np.nan)
    return slope_deg.astype(np.float32)


def _array_to_mem_dem_ds(dem_30m: np.ndarray, grid_30m: Any) -> gdal.Dataset:
    """Creates an in-memory GDAL Float32 dataset from `(dem_30m, grid_30m)`."""
    crs_epsg, gt, width, height, _ = _unpack_grid(grid_30m)
    if dem_30m.shape != (height, width):
        raise ValueError(
            f"DEM shape {dem_30m.shape} does not match grid_30m ({height}, {width})"
        )
    mem_drv = gdal.GetDriverByName("MEM")
    ds = mem_drv.Create("", width, height, 1, gdal.GDT_Float32)
    ds.SetGeoTransform(gt)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(crs_epsg)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.asarray(dem_30m, dtype=np.float32))
    return ds


def compute_relative_riverbed_relief(
    dem_30m: np.ndarray,
    grid_30m: Any,
    guide_line_proj: Optional[BaseGeometry],
    smoothing_window: int = 11,
    relief_mode: str = "hand",
    water_polys: Optional[Sequence[Any]] = None,
) -> np.ndarray:
    """
    Computes hydrological Height Above Nearest Drainage (``hand_m``) relative to
    the river drainage network via flow-conditioned geodesic graph relief
    (``relief_mode="hand"`` default) or legacy Euclidean cKDTree talweg difference
    (``relief_mode="euclidean"``).
    """
    elev = np.asarray(dem_30m, dtype=np.float64)
    _, gt, width, height, _ = _unpack_grid(grid_30m)
    if elev.shape != (height, width):
        raise ValueError(
            f"DEM shape {elev.shape} does not match grid_30m ({height}, {width})"
        )

    valid_dem = np.isfinite(elev)
    if not np.any(valid_dem):
        return np.full_like(elev, np.nan, dtype=np.float32)

    if str(relief_mode).strip().lower() == "hand":
        drain_mask = np.zeros(elev.shape, dtype=bool)
        if guide_line_proj is not None and not getattr(guide_line_proj, "is_empty", True):
            g_mask = _rasterize_corridor_mask(guide_line_proj, grid_30m, corridor_radius_m=abs(float(gt[1])) * 1.2)
            if g_mask is not None:
                drain_mask |= g_mask & valid_dem
        if water_polys:
            for wp in water_polys:
                if wp is not None and not wp.is_empty:
                    w_mask = _rasterize_corridor_mask(wp, grid_30m, corridor_radius_m=0.0)
                    if w_mask is not None:
                        drain_mask |= w_mask & valid_dem
        if np.any(drain_mask):
            from river_analysis._terrain import compute_flow_conditioned_hand
            z_drain = np.where(drain_mask, elev, np.nan)
            hand_m = compute_flow_conditioned_hand(
                elev,
                drain_mask=drain_mask,
                z_drain=z_drain,
                res_x_m=abs(float(gt[1])),
                res_y_m=abs(float(gt[5])),
                valid_mask=valid_dem,
            )
            return hand_m.astype(np.float32)

    all_coords: List[np.ndarray] = []
    all_z_talweg: List[np.ndarray] = []

    if guide_line_proj is not None and not getattr(guide_line_proj, "is_empty", True):
        xmin, ymin, xmax, ymax = _grid_bounds(grid_30m)
        grid_box = box(xmin, ymin, xmax, ymax)
        clipped = guide_line_proj.intersection(grid_box.buffer(2000.0))

        parts: List[LineString] = []
        if not clipped.is_empty:
            if isinstance(clipped, LineString):
                parts = [clipped]
            elif isinstance(clipped, MultiLineString):
                parts = [p for p in clipped.geoms if not p.is_empty and p.length > 0]
            elif hasattr(clipped, "geoms"):
                for g in clipped.geoms:
                    if isinstance(g, LineString) and not g.is_empty and g.length > 0:
                        parts.append(g)

        if parts:
            mem_ds = _array_to_mem_dem_ds(elev, grid_30m)
            try:
                for part in parts:
                    # Skip parts completely outside valid DEM coverage so
                    # extract_riverbed_profile does not fall back to z=0.0
                    if not part.intersects(grid_box):
                        continue
                    in_part = part.intersection(grid_box)
                    sub_parts = (
                        list(in_part.geoms)
                        if isinstance(in_part, MultiLineString)
                        else [in_part]
                    )
                    for sp in sub_parts:
                        if not isinstance(sp, LineString) or sp.is_empty:
                            continue
                        _, coords_p, z_tal_p = TopographicConstraint.extract_riverbed_profile(
                            guide_line=sp,
                            dem_ds=mem_ds,
                            sample_interval_m=50.0,
                            proj_to_dem=None,
                            smoothing_window=smoothing_window,
                        )
                        if coords_p.size > 0 and z_tal_p.size > 0:
                            # Confirm sampled coordinates actually touch finite DEM cells
                            px = np.floor((coords_p[:, 0] - gt[0]) / gt[1]).astype(int)
                            py = np.floor((coords_p[:, 1] - gt[3]) / gt[5]).astype(int)
                            in_bounds = (px >= 0) & (px < width) & (py >= 0) & (py < height)
                            if np.any(in_bounds):
                                ok_finite = np.any(
                                    np.isfinite(elev[py[in_bounds], px[in_bounds]])
                                )
                                if ok_finite:
                                    all_coords.append(coords_p)
                                    all_z_talweg.append(z_tal_p)
            finally:
                mem_ds = None

    if all_coords:
        coords_proj = np.vstack(all_coords)
        z_talweg = np.concatenate(all_z_talweg)

        gx = gt[0] + (np.arange(width, dtype=np.float64) + 0.5) * gt[1]
        gy = gt[3] + (np.arange(height, dtype=np.float64) + 0.5) * gt[5]
        mesh_x, mesh_y = np.meshgrid(gx, gy)
        grid_pts = np.column_stack((mesh_x.ravel(), mesh_y.ravel()))

        tree = cKDTree(coords_proj)
        _, nearest_idx = tree.query(grid_pts)
        z_talweg_nearest = z_talweg[nearest_idx].reshape(elev.shape)
        hand_m = np.maximum(0.0, elev - z_talweg_nearest)
    else:
        z_ref = float(np.nanpercentile(elev[valid_dem], 5.0))
        hand_m = np.maximum(0.0, elev - z_ref)

    hand_m = np.where(valid_dem, hand_m, np.nan)
    return hand_m.astype(np.float32)


def _read_layer_geometry_readonly(source_spec: str) -> Tuple[Optional[BaseGeometry], Optional[str]]:
    """
    Opens a vector dataset/FGDB feature class in strictly read-only mode (`ogr.Open(..., 0)`)
    and returns `(shapely_geom, src_crs_str)`.
    """
    lower = source_spec.lower()
    if ".gdb" in lower:
        idx = lower.index(".gdb") + 4
        ds_path = source_spec[:idx]
        rest = source_spec[idx:].lstrip("\\/")
        layer_name = rest if rest else "Ganga_Centerline_Simplified"
    else:
        ds_path = source_spec
        layer_name = None

    if not os.path.exists(ds_path):
        return None, None

    ds = ogr.Open(ds_path, 0)  # Strictly read-only
    if ds is None:
        return None, None

    try:
        lyr = ds.GetLayerByName(layer_name) if layer_name else ds.GetLayer(0)
        if lyr is None:
            return None, None
        srs = lyr.GetSpatialRef()
        src_crs: Optional[str] = None
        if srs is not None:
            auth = srs.GetAuthorityCode(None)
            src_crs = f"EPSG:{auth}" if auth else srs.ExportToProj4()

        geoms: List[LineString] = []
        for feat in lyr:
            g_ref = feat.GetGeometryRef()
            if g_ref is None:
                continue
            sg = shapely_wkt.loads(g_ref.ExportToWkt())
            if isinstance(sg, LineString) and not sg.is_empty:
                geoms.append(sg)
            elif isinstance(sg, MultiLineString) and not sg.is_empty:
                geoms.extend([p for p in sg.geoms if not p.is_empty])

        if not geoms:
            return None, src_crs
        merged = geoms[0] if len(geoms) == 1 else MultiLineString(geoms)
        return merged, src_crs
    finally:
        ds = None


def resolve_guide_line_proj(
    guide_line_wgs84_or_proj: Any,
    target_grid: Any,
) -> Optional[BaseGeometry]:
    """
    Resolves a guide centerline from None (auto read-only Ganga.gdb lookup),
    a vector path (`Ganga.gdb\\Ganga_Centerline_Simplified`), a `(geom, crs)` tuple,
    or a Shapely geometry in WGS84 / EPSG:3857 / local UTM into `target_grid`'s CRS.
    """
    crs_epsg, _, _, _, _ = _unpack_grid(target_grid)
    target_crs = f"EPSG:{crs_epsg}"
    g_xmin, g_ymin, g_xmax, g_ymax = _grid_bounds(target_grid)

    geom: Optional[BaseGeometry] = None
    src_crs: Optional[str] = None

    if guide_line_wgs84_or_proj is None:
        repo_root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        )
        default_fc = os.path.join(repo_root, "Ganga.gdb", "Ganga_Centerline_Simplified")
        geom, src_crs = _read_layer_geometry_readonly(default_fc)
        if geom is None:
            return None
    elif isinstance(guide_line_wgs84_or_proj, (str, os.PathLike)):
        geom, src_crs = _read_layer_geometry_readonly(os.fspath(guide_line_wgs84_or_proj))
        if geom is None:
            return None
    elif isinstance(guide_line_wgs84_or_proj, tuple) and len(guide_line_wgs84_or_proj) == 2:
        geom, src_crs = guide_line_wgs84_or_proj
    elif isinstance(guide_line_wgs84_or_proj, BaseGeometry):
        geom = guide_line_wgs84_or_proj
    else:
        raise TypeError(
            f"Unsupported guide_line_wgs84_or_proj type: {type(guide_line_wgs84_or_proj)}"
        )

    if geom is None or geom.is_empty:
        return None

    if src_crs is None:
        minx, miny, maxx, maxy = geom.bounds
        grid_looks_projected = (abs(g_xmin) > 1000.0) or (abs(g_xmax) > 1000.0)
        in_lonlat_range = (-180.0 <= minx <= 180.0) and (-180.0 <= maxx <= 180.0) and (-90.0 <= miny <= 90.0) and (-90.0 <= maxy <= 90.0)
        if in_lonlat_range and grid_looks_projected:
            src_crs = "EPSG:4326"
        elif maxx > 1_000_000.0 and g_xmax <= 1_000_000.0:
            src_crs = "EPSG:3857"
        else:
            src_crs = target_crs

    if src_crs.upper() != target_crs.upper():
        transformer = pyproj.Transformer.from_crs(
            src_crs, target_crs, always_xy=True
        ).transform
        geom = shapely_transform(transformer, geom)

    return geom


def _write_geotiff(
    out_path: str,
    array_3d: np.ndarray,
    grid: Any,
    gdal_dtype: int,
    band_names: Tuple[str, ...],
) -> str:
    """Writes a compressed, tiled GeoTIFF with exact GeoTransform and EPSG projection."""
    crs_epsg, gt, width, height, _ = _unpack_grid(grid)
    if array_3d.ndim == 2:
        array_3d = array_3d[np.newaxis, :, :]
    n_bands, arr_h, arr_w = array_3d.shape
    if (arr_h, arr_w) != (height, width):
        raise ValueError(
            f"Array shape {(arr_h, arr_w)} does not match grid {(height, width)}"
        )

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    driver = gdal.GetDriverByName("GTiff")
    creation_opts = ["COMPRESS=LZW", "TILED=YES", "BIGTIFF=IF_SAFER"]
    ds = driver.Create(out_path, width, height, n_bands, gdal_dtype, options=creation_opts)
    try:
        ds.SetGeoTransform(gt)
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(crs_epsg)
        ds.SetProjection(srs.ExportToWkt())
        ds.SetMetadataItem("AREA_OR_POINT", "Area")

        for idx in range(n_bands):
            rb = ds.GetRasterBand(idx + 1)
            if idx < len(band_names):
                rb.SetDescription(band_names[idx])
            rb.WriteArray(array_3d[idx])
        ds.FlushCache()
    finally:
        ds = None

    return out_path


def export_stage3_products(
    reach_name: str,
    stage2_data: Dict[str, Any],
    guide_line_wgs84_or_proj: Any,
    out_dir: str,
) -> Dict[str, Any]:
    """
    Executes Stage 3 on `stage2_data` and writes:
      - `<reach_name>_2022_nogee_masks.tif` (10-band Int16, LZW)
      - `<reach_name>_nogee_dem.tif`        (3-band Float32: elev_m, slope_deg, hand_m)
      - `<reach_name>_2022_nogee_config.csv`

    Returns paths, thresholds, and summary stats for Stage 4 consumption.
    """
    os.makedirs(out_dir, exist_ok=True)

    grid_10m = stage2_data["grid_10m"]
    grid_30m = stage2_data["grid_30m"]
    crs_epsg = int(stage2_data.get("crs_epsg") or _unpack_grid(grid_10m)[0])
    year = int(stage2_data.get("year", 2022))

    guide_proj_10m = resolve_guide_line_proj(guide_line_wgs84_or_proj, grid_10m)
    guide_proj_30m = (
        guide_proj_10m
        if _unpack_grid(grid_30m)[0] == _unpack_grid(grid_10m)[0]
        else resolve_guide_line_proj(guide_line_wgs84_or_proj, grid_30m)
    )

    rail_mndwi = tuple(stage2_data.get("rail_mndwi", (-0.25, 0.25)))
    rail_ndvi = tuple(stage2_data.get("rail_ndvi", (0.10, 0.45)))
    _, _, _, _, res_10m = _unpack_grid(grid_10m)

    mask_stack, thresh_meta = compute_seeded_otsu_masks(
        indices=stage2_data["indices"],
        composite_bands=stage2_data["composite_bands"],
        n_obs=stage2_data["n_obs"],
        rail_mndwi=(float(rail_mndwi[0]), float(rail_mndwi[1])),
        rail_ndvi=(float(rail_ndvi[0]), float(rail_ndvi[1])),
        seed_radius_m=float(stage2_data.get("seed_radius_m", 250.0)),
        pixel_res_m=float(res_10m),
        guide_line_proj=guide_proj_10m,
        grid_10m=grid_10m,
        corridor_seed_radius_m=float(stage2_data.get("corridor_seed_radius_m", 4000.0)),
        water_index_method=str(stage2_data.get("water_index_method", "Ensemble Consensus (MNDWI + AWEI + NDWI)")),
    )

    masks_tif = os.path.join(out_dir, f"{reach_name}_{year}_nogee_masks.tif")
    _write_geotiff(
        out_path=masks_tif,
        array_3d=mask_stack,
        grid=grid_10m,
        gdal_dtype=gdal.GDT_Int16,
        band_names=MASK_BAND_NAMES,
    )

    dem_30m = np.asarray(stage2_data["dem_30m"], dtype=np.float32)
    _, gt30, _, _, _ = _unpack_grid(grid_30m)
    slope_deg = compute_slope_deg(
        dem_30m, res_x_m=abs(float(gt30[1])), res_y_m=abs(float(gt30[5]))
    )
    hand_m = compute_relative_riverbed_relief(
        dem_30m,
        grid_30m=grid_30m,
        guide_line_proj=guide_proj_30m,
        smoothing_window=int(stage2_data.get("smoothing_window", 11)),
        relief_mode=str(stage2_data.get("relief_mode", "hand")),
    )

    dem_stack = np.stack([dem_30m, slope_deg, hand_m], axis=0).astype(np.float32, copy=False)
    dem_tif = os.path.join(out_dir, f"{reach_name}_nogee_dem.tif")
    _write_geotiff(
        out_path=dem_tif,
        array_3d=dem_stack,
        grid=grid_30m,
        gdal_dtype=gdal.GDT_Float32,
        band_names=DEM_BAND_NAMES,
    )

    s2_stats = stage2_data.get("stats") or {}
    n_scenes = int(
        stage2_data.get("n_stac_scenes_total")
        or s2_stats.get("n_stac_scenes_total")
        or stage2_data.get("n_scenes")
        or stage2_data.get("n_dates_used")
        or s2_stats.get("n_dates_used")
        or 0
    )
    n_dates_used = int(stage2_data.get("n_dates_used", s2_stats.get("n_dates_used", 0)))
    landsat_infill_pixels = int(
        stage2_data.get("landsat_infill_pixels", s2_stats.get("landsat_infill_pixels", 0))
    )
    missing_pct = float(
        stage2_data.get(
            "missing_pct",
            s2_stats.get(
                "missing_pct",
                100.0 * float(np.mean(mask_stack[9] == 0)) if mask_stack[9].size > 0 else 0.0,
            ),
        )
    )

    config_csv = os.path.join(out_dir, f"{reach_name}_{year}_nogee_config.csv")
    csv_row = {
        "system:index": 0,
        "crs": f"EPSG:{crs_epsg}",
        "dw_collection": "NONE (Local Water-Seeded Otsu)",
        "label": reach_name,
        "mndwi_threshold_raw": thresh_meta["mndwi_threshold_raw"],
        "mndwi_threshold_used": thresh_meta["mndwi_threshold_used"],
        "n_scenes": n_scenes,
        "ndvi_threshold_raw": thresh_meta["ndvi_threshold_raw"],
        "ndvi_threshold_used": thresh_meta["ndvi_threshold_used"],
        "rail_mndwi": thresh_meta["rail_mndwi"],
        "rail_ndvi": thresh_meta["rail_ndvi"],
        "s2_collection": "earth-search-v1/sentinel-2-l2a",
        "scale_m": int(round(res_10m)),
        "window_end": str(stage2_data.get("window_end", f"{year}-11-30")),
        "window_start": str(stage2_data.get("window_start", f"{year}-10-15")),
        "year": year,
        ".geo": '{"type":"MultiPoint","coordinates":[]}',
        "n_dates_used": n_dates_used,
        "landsat_infill_pixels": landsat_infill_pixels,
        "missing_pct": round(missing_pct, 4),
        "seed_core_pixels": thresh_meta["seed_core_pixels"],
        "seed_mask_pixels": thresh_meta["seed_mask_pixels"],
        "water_pixels": thresh_meta["water_pixels"],
    }

    with open(config_csv, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(CONFIG_CSV_COLUMNS))
        writer.writeheader()
        writer.writerow(csv_row)

    stats: Dict[str, Any] = {
        "crs_epsg": crs_epsg,
        "year": year,
        "n_scenes": n_scenes,
        "n_dates_used": n_dates_used,
        "landsat_infill_pixels": landsat_infill_pixels,
        "missing_pct": round(missing_pct, 4),
        "mask_shape": tuple(mask_stack.shape),
        "dem_shape": tuple(dem_stack.shape),
        "elev_min_m": float(np.nanmin(dem_30m)) if np.any(np.isfinite(dem_30m)) else float("nan"),
        "elev_max_m": float(np.nanmax(dem_30m)) if np.any(np.isfinite(dem_30m)) else float("nan"),
        "slope_mean_deg": float(np.nanmean(slope_deg)) if np.any(np.isfinite(slope_deg)) else float("nan"),
        "hand_max_m": float(np.nanmax(hand_m)) if np.any(np.isfinite(hand_m)) else float("nan"),
        **thresh_meta,
    }

    return {
        "masks_tif": masks_tif,
        "dem_tif": dem_tif,
        "config_csv": config_csv,
        "thresholds": {
            "mndwi_threshold_raw": thresh_meta["mndwi_threshold_raw"],
            "mndwi_threshold_used": thresh_meta["mndwi_threshold_used"],
            "ndvi_threshold_raw": thresh_meta["ndvi_threshold_raw"],
            "ndvi_threshold_used": thresh_meta["ndvi_threshold_used"],
        },
        "stats": stats,
    }
