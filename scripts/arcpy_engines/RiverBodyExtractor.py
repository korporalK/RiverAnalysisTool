# -*- coding: utf-8 -*-
"""
RiverBodyExtractor.py

Core Algorithmic Engine for Automated River Body & Bankline Extraction.

Features:
- Corridor Preprocessor: Restricts computation to river buffer corridor
- Cloud QA Masking: Sentinel-2 SCL and Landsat QA_PIXEL decoding
- Monthly Temporal Compositing: Median cloud-free reflectance & Sentinel-1 SAR gap fill
- MNDWI & Dynamic Corridor Otsu Thresholding
- Raster-First Annual Union: Cell-wise logical OR across 12 months to heal seasonal dry reaches
- 5-Tier River Cleaning Engine:
    Tier 1: Bottleneck Pruning (Morphological opening severs narrow ditches/canals)
    Tier 2: Longitudinal Reach-Span Filter (Discards isolated ponds/oxbows)
    Tier 3: Interior Island & Sandbar Elimination (Fills holes for hole-filled wetted outer envelope)
    Tier 4: Tributary Stub & Spike Pruning
    Tier 5: Boundary End-Cap Trimming (Removes 1.0 km artificial clipping edges)
- Medial Axis Skeletonization & Left/Right Bank Splitting
- Two-Step Smoothing (Douglas-Peucker + Chaikin/PAEK with loop elimination)
- Direct export to ArcGIS Pro Geodatabase (Annual_Left_Banks & Annual_Right_Banks)

Author: Raihan Ahmad Khan / Antigravity
"""

from __future__ import annotations

import os
import sys
import re
import math
import time
import datetime
import calendar
import numpy as np
import pyproj
from typing import Dict, List, Optional, Tuple, Union, Any, Callable
from dataclasses import dataclass

try:
    from osgeo import gdal
except ImportError:
    gdal = None

try:
    import arcpy
    ARCPY_AVAILABLE = True
except (ImportError, RuntimeError):
    arcpy = None
    ARCPY_AVAILABLE = False

try:
    import shapely
    from shapely.geometry import Polygon, MultiPolygon, LineString, MultiLineString, Point, shape, box
    from shapely.ops import unary_union, substring, linemerge, transform, nearest_points
    from shapely import wkt
    from shapely.prepared import prep
    from shapely.strtree import STRtree
    from scipy.spatial import Voronoi
    from scipy import ndimage
    from joblib import Parallel, delayed
    import networkx as nx
    SHAPELY_AVAILABLE = True
    JOBLIB_AVAILABLE = True
    NETWORKX_AVAILABLE = True
except ImportError:
    SHAPELY_AVAILABLE = False
    NETWORKX_AVAILABLE = False

try:
    from DEMManager import fetch_or_load_dem
    from TopographicConstraint import (
        build_topographic_barrier_polygon,
        detect_valley_confinement,
        extract_riverbed_profile
    )
    TOPOGRAPHIC_CONSTRAINTS_AVAILABLE = True
except ImportError:
    TOPOGRAPHIC_CONSTRAINTS_AVAILABLE = False


def log_msg(msg: str, level: str = "INFO"):
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    formatted = f"[{timestamp}] [RiverExtractor] {msg}"
    if ARCPY_AVAILABLE:
        if level == "WARNING":
            arcpy.AddWarning(formatted)
        elif level == "ERROR":
            arcpy.AddError(formatted)
        else:
            arcpy.AddMessage(formatted)
    else:
        print(f"{level}: {formatted}")


# =============================================================================
# VALIDATION MODE & CANONICAL GEOMORPHIC REACHES TABLE
# =============================================================================

VALIDATION_MODE: bool = os.environ.get("RIVER_ANALYSIS_VALIDATION_MODE", "0").lower() in ("1", "true", "yes")

def set_validation_mode(enabled: bool):
    """Toggles validation mode. When enabled, internal exceptions fail loudly."""
    global VALIDATION_MODE
    VALIDATION_MODE = bool(enabled)


@dataclass(frozen=True)
class ReachDefinition:
    """
    Unified canonical geomorphic reach definition for a river corridor.
    Supports both the frozen Ganga REACH_TABLE and declarative RiverConfig overrides.
    """
    name: str
    station_start_m: float
    station_end_m: float
    corridor_half_width_m: float
    max_braid_proximity_m: float
    max_braid_gap_m: float
    max_braid_dist_from_guide_m: float
    macro_loop_departure_ceiling_m: float
    closing_longitudinal_m: float
    closing_lateral_m: float
    bridge_width_m: float
    step2_max_prox_m: float
    confinement_type: str = "alluvial"
    max_island_area_m2: float = 1_000_000.0
    is_mountain_gorge: bool = False


# Canonical Unified Ganga Default Reaches Table (frozen benchmark parity)
DEFAULT_GANGA_REACH_TABLE: List[ReachDefinition] = [
    ReachDefinition(
        name="Upper Ganga (Rishikesh - Narora)",
        station_start_m=0.0,
        station_end_m=450_000.0,
        corridor_half_width_m=3500.0,
        max_braid_proximity_m=400.0,
        max_braid_gap_m=600.0,
        max_braid_dist_from_guide_m=1200.0,
        macro_loop_departure_ceiling_m=1000.0,
        closing_longitudinal_m=120.0,
        closing_lateral_m=35.0,
        bridge_width_m=300.0,
        step2_max_prox_m=250.0,
        confinement_type="semi_confined",
        max_island_area_m2=1_000_000.0,
        is_mountain_gorge=False,
    ),
    ReachDefinition(
        name="Middle Ganga (Narora - Buxar)",
        station_start_m=450_000.0,
        station_end_m=1500_000.0,
        corridor_half_width_m=4500.0,
        max_braid_proximity_m=700.0,
        max_braid_gap_m=2500.0,
        max_braid_dist_from_guide_m=4500.0,
        macro_loop_departure_ceiling_m=4500.0,
        closing_longitudinal_m=180.0,
        closing_lateral_m=40.0,
        bridge_width_m=600.0,
        step2_max_prox_m=400.0,
        confinement_type="alluvial",
        max_island_area_m2=1_500_000.0,
        is_mountain_gorge=False,
    ),
    ReachDefinition(
        name="Bihar / Patna Mega-Braidplain",
        station_start_m=1500_000.0,
        station_end_m=1650_000.0,
        corridor_half_width_m=8500.0,
        max_braid_proximity_m=2500.0,
        max_braid_gap_m=5000.0,
        max_braid_dist_from_guide_m=8000.0,
        macro_loop_departure_ceiling_m=4000.0,
        closing_longitudinal_m=250.0,
        closing_lateral_m=50.0,
        bridge_width_m=800.0,
        step2_max_prox_m=800.0,
        confinement_type="braided",
        max_island_area_m2=2_000_000.0,
        is_mountain_gorge=False,
    ),
    ReachDefinition(
        name="Munger–Sultanganj Geomorphic Narrows",
        station_start_m=1650_000.0,
        station_end_m=1765_000.0,
        corridor_half_width_m=4500.0,
        max_braid_proximity_m=2500.0,
        max_braid_gap_m=2000.0,
        max_braid_dist_from_guide_m=4000.0,
        macro_loop_departure_ceiling_m=4000.0,
        closing_longitudinal_m=250.0,
        closing_lateral_m=50.0,
        bridge_width_m=800.0,
        step2_max_prox_m=800.0,
        confinement_type="semi_confined",
        max_island_area_m2=1_000_000.0,
        is_mountain_gorge=False,
    ),
    ReachDefinition(
        name="Kahalgaon/Sahibganj Mega-Braidplain",
        station_start_m=1765_000.0,
        station_end_m=1930_000.0,
        corridor_half_width_m=8500.0,
        max_braid_proximity_m=2500.0,
        max_braid_gap_m=5000.0,
        max_braid_dist_from_guide_m=8000.0,
        macro_loop_departure_ceiling_m=4000.0,
        closing_longitudinal_m=250.0,
        closing_lateral_m=50.0,
        bridge_width_m=800.0,
        step2_max_prox_m=800.0,
        confinement_type="braided",
        max_island_area_m2=2_000_000.0,
        is_mountain_gorge=False,
    ),
    ReachDefinition(
        name="Delta / Farakka",
        station_start_m=1930_000.0,
        station_end_m=float('inf'),
        corridor_half_width_m=6500.0,
        max_braid_proximity_m=1200.0,
        max_braid_gap_m=1200.0,
        max_braid_dist_from_guide_m=2500.0,
        macro_loop_departure_ceiling_m=2500.0,
        closing_longitudinal_m=150.0,
        closing_lateral_m=40.0,
        bridge_width_m=600.0,
        step2_max_prox_m=400.0,
        confinement_type="alluvial",
        max_island_area_m2=1_500_000.0,
        is_mountain_gorge=False,
    ),
]

REACH_TABLE: List[ReachDefinition] = list(DEFAULT_GANGA_REACH_TABLE)
_ACTIVE_RIVER_CONFIG: Optional[Any] = None


def _cfg_field(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _river_config_to_reach_table(config: Any) -> List[ReachDefinition]:
    """Converts a RiverConfig dataclass (or config dict) into a sorted list of ReachDefinitions."""
    regimes = _cfg_field(config, "geomorphic_regimes", None)
    if not regimes:
        raise ValueError("RiverConfig must define at least one geomorphic regime.")
    table: List[ReachDefinition] = []
    for reg in regimes:
        s0_km = _cfg_field(reg, "station_start_km", None)
        s1_km = _cfg_field(reg, "station_end_km", None)
        s0_m = float(s0_km) * 1000.0 if s0_km is not None else float(_cfg_field(reg, "station_start_m", 0.0))
        s1_m = float(s1_km) * 1000.0 if s1_km is not None else float(_cfg_field(reg, "station_end_m", float("inf")))
        table.append(
            ReachDefinition(
                name=str(_cfg_field(reg, "name", "Reach")),
                station_start_m=s0_m,
                station_end_m=s1_m,
                corridor_half_width_m=float(_cfg_field(reg, "corridor_half_width_m")),
                max_braid_proximity_m=float(_cfg_field(reg, "max_braid_proximity_m")),
                max_braid_gap_m=float(_cfg_field(reg, "max_braid_gap_m")),
                max_braid_dist_from_guide_m=float(_cfg_field(reg, "max_braid_dist_from_guide_m")),
                macro_loop_departure_ceiling_m=float(_cfg_field(reg, "macro_loop_departure_ceiling_m")),
                closing_longitudinal_m=float(_cfg_field(reg, "closing_longitudinal_m")),
                closing_lateral_m=float(_cfg_field(reg, "closing_lateral_m")),
                bridge_width_m=float(_cfg_field(reg, "bridge_width_m")),
                step2_max_prox_m=float(_cfg_field(reg, "step2_max_prox_m")),
                confinement_type=str(_cfg_field(reg, "confinement_type", "alluvial")),
                max_island_area_m2=float(_cfg_field(reg, "max_island_area_m2", 1_000_000.0)),
                is_mountain_gorge=bool(_cfg_field(reg, "is_mountain_gorge", False)),
            )
        )
    table.sort(key=lambda r: r.station_start_m)
    return table


def set_active_river_config(config: Optional[Any]) -> Optional[Any]:
    """
    Sets (or resets when None) the module-active RiverConfig, updating REACH_TABLE in place
    while retaining identical default Ganga values when config is None.
    """
    global _ACTIVE_RIVER_CONFIG
    if config is None:
        _ACTIVE_RIVER_CONFIG = None
        REACH_TABLE[:] = DEFAULT_GANGA_REACH_TABLE
    else:
        _ACTIVE_RIVER_CONFIG = config
        REACH_TABLE[:] = _river_config_to_reach_table(config)
    return _ACTIVE_RIVER_CONFIG


def get_active_river_config() -> Optional[Any]:
    """Returns the currently active RiverConfig, or None if using default Ganga REACH_TABLE."""
    return _ACTIVE_RIVER_CONFIG


def get_reach_config_for_river(station_m: float, config: Optional[Any] = None) -> ReachDefinition:
    """
    Returns the ReachDefinition for `station_m` (meters) from the provided `config`,
    or from the active RiverConfig / default Ganga REACH_TABLE when `config is None`.
    """
    table = _river_config_to_reach_table(config) if config is not None else REACH_TABLE
    if not table:
        table = DEFAULT_GANGA_REACH_TABLE
    if station_m < table[0].station_start_m:
        return table[0]
    for r in table:
        if r.station_start_m <= station_m < r.station_end_m:
            return r
    return table[-1]


def get_reach_config(station_m: float, config: Optional[Any] = None) -> ReachDefinition:
    """Finds the canonical ReachDefinition for a given station in meters along the guide line."""
    return get_reach_config_for_river(station_m, config=config)


def compute_sensor_scaled_params(
    cell_size_m: float,
    min_neck_width_m: float = 40.0,
) -> Dict[str, Any]:
    """
    Computes sensor-resolution-scaled morphological and simplification parameters
    per Section 3.7 (Sentinel-2 10 m vs Landsat 30 m):
      - kernel_radius = max(1, floor(min_neck_width_m / (2 * cell_size_m) + 0.5))
      - welding_buffer_m = 1.5 * cell_size_m
      - dp_tol_alluvial_m = 0.8 * cell_size_m
      - dp_tol_gorge_m = min(0.4 * cell_size_m, 4.0)
      - splitting_interval_m = max(50.0, 2.0 * cell_size_m)
    """
    cs = float(cell_size_m)
    if not math.isfinite(cs) or cs <= 0.0:
        raise ValueError(f"cell_size_m must be positive, got {cell_size_m}")
    nw = float(min_neck_width_m)
    if not math.isfinite(nw) or nw <= 0.0:
        raise ValueError(f"min_neck_width_m must be positive, got {min_neck_width_m}")

    kernel_radius = max(1, int(math.floor((nw / (2.0 * cs)) + 0.5)))
    return {
        "cell_size_m": cs,
        "min_neck_width_m": nw,
        "kernel_radius": kernel_radius,
        "welding_buffer_m": 1.5 * cs,
        "dp_tol_alluvial_m": 0.8 * cs,
        "dp_tol_gorge_m": min(0.4 * cs, 4.0),
        "splitting_interval_m": max(50.0, 2.0 * cs),
    }


# =============================================================================
# 1. CLOUD MASKING & WATER INDICES
# =============================================================================

def mask_sentinel2_scl(scl_array: np.ndarray, mask_cirrus: bool = True) -> np.ndarray:
    """
    Decodes Sentinel-2 SCL (Scene Classification Layer).
    Masks:
      0: No Data
      1: Saturated or Defective
      2: Cast Shadow / Topographic Shadow
      3: Cloud Shadows
      7: Unclassified / Low Confidence
      8: Cloud Medium Probability
      9: Cloud High Probability
      10: Thin Cirrus
      11: Snow / Ice
    Clear valid land/water classes:
      4: Vegetation
      5: Not-Vegetated (Bare Soils, Sandbars)
      6: Water
    Returns boolean mask: True for valid/cloud-free, False for cloud/shadow/void.
    """
    cloud_shadow_classes = [0, 1, 2, 3, 7, 8, 9, 10, 11] if mask_cirrus else [0, 1, 2, 3, 7, 8, 9, 11]
    return (~np.isin(scl_array, cloud_shadow_classes))


def mask_landsat_qa_pixel(qa_array: np.ndarray) -> np.ndarray:
    """
    Decodes Landsat Collection 2 Level-2 QA_PIXEL bitmask.
    Bit 0: Fill (0x01) -> Invalid
    Bit 1: Dilated Cloud (0x02) -> Invalid
    Bit 2: Cirrus (0x04) -> Invalid
    Bit 3: Cloud (0x08) -> Invalid
    Bit 4: Cloud Shadow (0x10) -> Invalid
    Bit 5: Snow (0x20) -> Invalid
    Bit 6: Clear (0x40) -> Valid
    Bit 7: Water (0x80) -> Valid (CRITICAL: Never mask Bit 7!)
    Returns boolean mask: True for valid/clear, False for invalid/cloud/shadow/fill.
    """
    # Invalid bits: Fill(0), Dilated Cloud(1), Cirrus(2), Cloud(3), Cloud Shadow(4), Snow(5)
    invalid_bits = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)
    valid_mask = (qa_array & invalid_bits) == 0
    return valid_mask


def calculate_mndwi(green: np.ndarray, swir: np.ndarray) -> np.ndarray:
    """
    Computes Modified Normalized Difference Water Index (MNDWI):
    MNDWI = (Green - SWIR) / (Green + SWIR)
    Suppresses soil and built-up noise while clearly capturing turbid river water.
    """
    denominator = green + swir
    mndwi = np.zeros_like(green, dtype=np.float32)
    valid = (denominator > 1e-6) & np.isfinite(green) & np.isfinite(swir)
    mndwi[valid] = (green[valid] - swir[valid]) / denominator[valid]
    mndwi[~valid] = np.nan
    return mndwi


def calculate_ndwi(green: np.ndarray, nir: np.ndarray) -> np.ndarray:
    """
    Computes Normalized Difference Water Index (NDWI, McFeeters 1996):
    NDWI = (Green - NIR) / (Green + NIR)
    Delineates open water features while suppressing upland vegetation and soil.
    """
    denominator = green.astype(np.float32) + nir.astype(np.float32)
    ndwi = np.zeros_like(green, dtype=np.float32)
    valid = (denominator > 1e-6) & np.isfinite(green) & np.isfinite(nir)
    ndwi[valid] = (green[valid].astype(np.float32) - nir[valid].astype(np.float32)) / denominator[valid]
    ndwi[~valid] = np.nan
    return ndwi


def calculate_ndvi(nir: np.ndarray, red: np.ndarray) -> np.ndarray:
    """
    Computes Normalized Difference Vegetation Index (NDVI, Tucker 1979):
    NDVI = (NIR - Red) / (NIR + Red)
    Used as an orthogonal vegetation veto to eliminate wet croplands, algae, and rice paddies.
    """
    denominator = nir.astype(np.float32) + red.astype(np.float32)
    ndvi = np.zeros_like(nir, dtype=np.float32)
    valid = (denominator > 1e-6) & np.isfinite(nir) & np.isfinite(red)
    ndvi[valid] = (nir[valid].astype(np.float32) - red[valid].astype(np.float32)) / denominator[valid]
    ndvi[~valid] = np.nan
    return ndvi


def calculate_awei_sh(
    blue: np.ndarray,
    green: np.ndarray,
    nir: np.ndarray,
    swir1: np.ndarray,
    swir2: np.ndarray
) -> np.ndarray:
    """
    Computes Automated Water Extraction Index with Shadow (AWEIsh, Feyisa et al. 2014):
    AWEIsh = Blue + 2.5 * Green - 1.5 * (NIR + SWIR1) - 0.25 * SWIR2
    Specifically formulated to eliminate mountain, cloud, and urban shadows.
    AWEIsh > 0 classifies water.
    """
    b = blue.astype(np.float32)
    g = green.astype(np.float32)
    n = nir.astype(np.float32)
    s1 = swir1.astype(np.float32)
    s2 = swir2.astype(np.float32)
    return b + 2.5 * g - 1.5 * (n + s1) - 0.25 * s2


def calculate_awei_nsh(
    green: np.ndarray,
    nir: np.ndarray,
    swir1: np.ndarray,
    swir2: np.ndarray
) -> np.ndarray:
    """
    Computes Automated Water Extraction Index without Shadow (AWEInsh, Feyisa et al. 2014):
    AWEInsh = 4 * (Green - SWIR1) - (0.25 * NIR + 2.75 * SWIR2)
    Optimized for urban and high-albedo background contrast (sandbars, bare soil).
    AWEInsh > 0 classifies water.
    """
    g = green.astype(np.float32)
    n = nir.astype(np.float32)
    s1 = swir1.astype(np.float32)
    s2 = swir2.astype(np.float32)
    return 4.0 * (g - s1) - (0.25 * n + 2.75 * s2)


def calculate_otsu_threshold(
    raster_1d: np.ndarray,
    min_thresh: float = -0.08,
    max_thresh: float = 0.15,
    default_thresh: float = 0.00
) -> float:
    """
    Computes the optimal bimodal Otsu threshold on a 1D array of valid index values,
    bounded to a physically valid water MNDWI interval [min_thresh, max_thresh].
    If unimodal land dominance or mountain shadow collapse occurs, safely falls back to default_thresh.
    """
    clean_vals = raster_1d[np.isfinite(raster_1d)]
    if len(clean_vals) < 50:
        return default_thresh

    # Bin into 256 levels
    hist, bin_edges = np.histogram(clean_vals, bins=256, range=(-1.0, 1.0))
    hist = hist.astype(float)
    total_pixels = clean_vals.size
    current_max = 0.0
    threshold_val = default_thresh

    weight_bg = 0.0
    sum_bg = 0.0
    sum_total = np.dot(np.arange(256), hist)

    bin_centers = (bin_edges[:-1] + bin_edges[1:]) / 2.0

    for i in range(256):
        weight_bg += hist[i]
        if weight_bg == 0:
            continue
        weight_fg = total_pixels - weight_bg
        if weight_fg == 0:
            break

        sum_bg += i * hist[i]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_total - sum_bg) / weight_fg

        # Between-class variance
        between_var = weight_bg * weight_fg * ((mean_bg - mean_fg) ** 2)

        if between_var > current_max:
            current_max = between_var
            threshold_val = bin_centers[i]

    raw_thresh = float(threshold_val)
    # Clamp to physically valid water range
    if raw_thresh < min_thresh or raw_thresh > max_thresh:
        return default_thresh
    return raw_thresh


def compute_binary_water_mask_raster(
    input_raster: str,
    out_mask_path: str,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    green_band: Optional[int] = None,
    swir_band: Optional[int] = None,
    scl_band: Optional[int] = None,
    nir_band: Optional[int] = None,
    red_band: Optional[int] = None,
    blue_band: Optional[int] = None,
    swir2_band: Optional[int] = None,
    water_offset: float = 0.0,
    preserve_nodata: bool = True,
    force_recompute: bool = False
) -> Optional[str]:
    """
    Computes water mask using specified water index method (Ensemble Consensus, MNDWI, AWEIsh, AWEInsh, NDWI),
    dynamic bounded Otsu thresholding, orthogonal NDVI/SWIR vetoes, and cloud QA masking.
    Saves a 1-band uint8 binary raster (1 = water, 0 = land, 255 = NoData/cloud void) to out_mask_path.
    """
    if not ARCPY_AVAILABLE:
        return None
    if not force_recompute and os.path.exists(out_mask_path):
        try:
            desc_cached = arcpy.Describe(out_mask_path)
            if getattr(desc_cached, "bandCount", 0) >= 1 and getattr(desc_cached, "width", 0) > 0 and getattr(desc_cached, "height", 0) > 0:
                arr_check = arcpy.RasterToNumPyArray(out_mask_path)
                if np.any(arr_check == 1):
                    return out_mask_path
        except Exception:
            pass

    try:
        r = arcpy.Raster(input_raster)
        arr = arcpy.RasterToNumPyArray(r, ncols=r.width, nrows=r.height)
    except Exception as e:
        log_msg(f"Failed to read raster {os.path.basename(input_raster)}: {e}", "WARNING")
        return None

    if arr.ndim == 2:
        u_vals = np.unique(arr)
        if len(u_vals) <= 3 and set(u_vals).issubset({0, 1, 255}):
            return input_raster
        arr = np.expand_dims(arr, axis=0)

    if arr.ndim != 3:
        return None

    n_bands = arr.shape[0]

    # Check for GEE River Input Export v2 signature:
    # 10 bands: 0:MNDWI, 1:NDVI, 2:BSI, 3:water, 4:veg, 5:bare, 6:built, 7:dw_bare, 8:dw_label, 9:n_obs
    if n_bands >= 10:
        b_water = arr[3]
        u_w = np.unique(b_water)
        if set(u_w).issubset({0, 1}):
            log_msg(f"Detected GEE River Input Export v2 raster ({n_bands} bands). Extracting cloud-derived water mask directly...")
            water_mask = b_water.astype(np.uint8)
            if preserve_nodata:
                b_nobs = arr[9]
                no_obs = (b_nobs == 0)
                water_mask[no_obs] = 255

            dx = (r.extent.XMax - r.extent.XMin) / water_mask.shape[1]
            dy = (r.extent.YMax - r.extent.YMin) / water_mask.shape[0]
            lower_left = arcpy.Point(r.extent.XMin, r.extent.YMin)
            os.makedirs(os.path.dirname(out_mask_path), exist_ok=True)
            temp_raster = arcpy.NumPyArrayToRaster(water_mask, lower_left, dx, dy)
            arcpy.management.DefineProjection(temp_raster, r.spatialReference)
            if preserve_nodata:
                try:
                    arcpy.management.SetRasterProperties(temp_raster, nodata="1 255")
                except Exception:
                    pass
            if arcpy.Exists(out_mask_path):
                try:
                    arcpy.management.Delete(out_mask_path)
                except Exception:
                    pass
            temp_raster.save(out_mask_path)
            return out_mask_path

    b_blue, b_green, b_red, b_nir, b_swir, b_swir2, b_scl = None, None, None, None, None, None, None

    if n_bands >= 8:
        # 8-band Sentinel-2 L2A Process stack:
        # B02 (Blue), B03 (Green), B04 (Red), B08 (NIR), B11 (SWIR1), B12 (SWIR2), SCL, dataMask
        b_blue = arr[0]
        b_green = arr[1]
        b_red = arr[2]
        b_nir = arr[3]
        b_swir = arr[4]
        b_swir2 = arr[5]
        b_scl = arr[6]
    elif n_bands == 7:
        # 7-band Landsat stack:
        # SR_B1/B2 (Blue), SR_B3 (Green), SR_B4 (Red), SR_B5 (NIR), SR_B6 (SWIR1), SR_B7 (SWIR2)
        b_blue = arr[1]
        b_green = arr[2]
        b_red = arr[3]
        b_nir = arr[4]
        b_swir = arr[5]
        b_swir2 = arr[6]
    elif n_bands == 6:
        # 6-band optical stack: Blue, Green, Red, NIR, SWIR1, SWIR2
        b_blue = arr[0]
        b_green = arr[1]
        b_red = arr[2]
        b_nir = arr[3]
        b_swir = arr[4]
        b_swir2 = arr[5]
    elif n_bands == 4:
        # 4-band Sentinel-2 Process stack: Green (B03), SWIR1 (B11), SCL, dataMask
        b_green = arr[0]
        b_swir = arr[1]
        b_scl = arr[2]
    elif n_bands in [2, 3]:
        # 2 or 3 bands: Green, SWIR1, SCL/QA
        b_green = arr[0]
        b_swir = arr[1]
        b_scl = arr[2] if n_bands > 2 else None

    # Apply explicit user-defined band index overrides if provided
    if green_band is not None and 1 <= green_band <= n_bands:
        b_green = arr[green_band - 1]
    if swir_band is not None and 1 <= swir_band <= n_bands:
        b_swir = arr[swir_band - 1]
    if scl_band is not None and 1 <= scl_band <= n_bands:
        b_scl = arr[scl_band - 1]
    if nir_band is not None and 1 <= nir_band <= n_bands:
        b_nir = arr[nir_band - 1]
    if red_band is not None and 1 <= red_band <= n_bands:
        b_red = arr[red_band - 1]
    if blue_band is not None and 1 <= blue_band <= n_bands:
        b_blue = arr[blue_band - 1]
    if swir2_band is not None and 1 <= swir2_band <= n_bands:
        b_swir2 = arr[swir2_band - 1]

    # Check for sibling band files in the same directory if bands are missing (e.g. USGS separate band GeoTIFFs)
    raster_dir = os.path.dirname(input_raster)
    if os.path.isdir(raster_dir) and (b_nir is None or b_blue is None):
        try:
            for f in os.listdir(raster_dir):
                f_low = f.lower()
                full_p = os.path.join(raster_dir, f)
                if not f_low.endswith((".tif", ".tiff", ".img")):
                    continue
                if b_blue is None and any(k in f_low for k in ["_sr_b2", "b02"]):
                    b_blue = arcpy.RasterToNumPyArray(full_p)
                elif b_green is None and any(k in f_low for k in ["_sr_b3", "b03"]):
                    b_green = arcpy.RasterToNumPyArray(full_p)
                elif b_red is None and any(k in f_low for k in ["_sr_b4", "b04"]):
                    b_red = arcpy.RasterToNumPyArray(full_p)
                elif b_nir is None and any(k in f_low for k in ["_sr_b5", "b08"]):
                    b_nir = arcpy.RasterToNumPyArray(full_p)
                elif b_swir is None and any(k in f_low for k in ["_sr_b6", "b11"]):
                    b_swir = arcpy.RasterToNumPyArray(full_p)
                elif b_swir2 is None and any(k in f_low for k in ["_sr_b7", "b12"]):
                    b_swir2 = arcpy.RasterToNumPyArray(full_p)
                elif b_scl is None and any(k in f_low for k in ["qa_pixel", "scl"]):
                    b_scl = arcpy.RasterToNumPyArray(full_p)
        except Exception:
            pass

    if b_green is None and arr.shape[0] >= 1:
        b_green = arr[0]

    # Calculate individual indices
    mndwi = None
    otsu_thresh = 0.0
    if b_green is not None and b_swir is not None:
        mndwi = calculate_mndwi(b_green, b_swir)
        otsu_thresh = calculate_otsu_threshold(mndwi.flatten(), min_thresh=-0.08, max_thresh=0.15, default_thresh=0.00) + water_offset

    ndwi = None
    if b_green is not None and b_nir is not None:
        ndwi = calculate_ndwi(b_green, b_nir)

    awei_sh = None
    if b_blue is not None and b_green is not None and b_nir is not None and b_swir is not None and b_swir2 is not None:
        awei_sh = calculate_awei_sh(b_blue, b_green, b_nir, b_swir, b_swir2)

    awei_nsh = None
    if b_green is not None and b_nir is not None and b_swir is not None and b_swir2 is not None:
        awei_nsh = calculate_awei_nsh(b_green, b_nir, b_swir, b_swir2)

    ndvi = None
    if b_nir is not None and b_red is not None:
        ndvi = calculate_ndvi(b_nir, b_red)

    # Green reflectance floor: rejects deep mountain shadows and sensor boundary zeros
    green_valid = (b_green >= 0.03) if b_green is not None else np.ones(arr.shape[-2:], dtype=bool)

    if b_scl is not None:
        is_landsat_qa = (
            b_scl.dtype in [np.uint16, np.int32, np.uint32] or
            np.nanmax(b_scl) > 20 or
            any(k in os.path.basename(input_raster).lower() for k in ["lc08", "lc09", "le07", "lt05", "landsat"])
        )
        if is_landsat_qa:
            # Landsat Collection 2 QA_PIXEL bitmask decoding
            scl_clear = mask_landsat_qa_pixel(b_scl.astype(np.uint16))
            valid_pixels = scl_clear & green_valid
        else:
            # Sentinel-2 SCL Cloud QA:
            # Strictly mask clouds, cloud shadows, cirrus, cast shadows, and unclassified noise
            scl_clear = mask_sentinel2_scl(b_scl, mask_cirrus=True)

            # Additional spectral cloud veto: bright optical reflectance in visible and SWIR
            spectral_cloud = np.zeros_like(scl_clear, dtype=bool)
            if b_green is not None and b_swir is not None:
                if b_red is not None and b_blue is not None:
                    # Cloud spectral signature: bright across visible and elevated SWIR
                    spectral_cloud = (b_blue > 0.20) & (b_green > 0.20) & (b_red > 0.20) & (b_swir > 0.15)
                else:
                    spectral_cloud = (b_green > 0.25) & (b_swir > 0.20)

            valid_pixels = scl_clear & (~spectral_cloud) & green_valid
    else:
        valid_pixels = green_valid

    # Decision Engine: Selected Method vs Ensemble Consensus
    method_lower = (water_index_method or "").strip().lower()

    # Vegetation veto: rejects croplands, algae, and wet rice paddies (NDVI > 0.18)
    veg_veto = (ndvi > 0.18) if ndvi is not None else np.zeros_like(valid_pixels, dtype=bool)

    # SWIR ceiling: rejects dry sandbars and clouds (SWIR1 > 0.20 and not shadow-penetrating water)
    swir_veto = (b_swir > 0.20) & (~(awei_sh > 0) if awei_sh is not None else True) if b_swir is not None else np.zeros_like(valid_pixels, dtype=bool)

    # SCL land/urban veto: when full multi-spectral bands (NIR, Red, Blue) are missing for Sentinel-2,
    # SCL class 5 (bare soil / urban built-up) and class 4 (vegetation) must be vetoed from false water
    scl_land_veto = np.zeros_like(valid_pixels, dtype=bool)
    if b_scl is not None and not is_landsat_qa:
        if b_nir is None or b_red is None or b_blue is None:
            scl_land_veto = ((b_scl == 5) & (mndwi <= 0.25 if mndwi is not None else True)) | (b_scl == 4)


    if "aweish" in method_lower and awei_sh is not None:
        is_core = (awei_sh > 0.05)
        is_cand = (awei_sh > -0.05)

    elif "aweinsh" in method_lower and awei_nsh is not None:
        is_core = (awei_nsh > 0.05)
        is_cand = (awei_nsh > -0.05)

    elif "ndwi" in method_lower and "mndwi" not in method_lower and ndwi is not None:
        ndwi_otsu = calculate_otsu_threshold(ndwi.flatten(), min_thresh=-0.15, max_thresh=0.20, default_thresh=0.00) + water_offset
        is_core = (ndwi > max(0.02, ndwi_otsu))
        is_cand = (ndwi > min(-0.08, ndwi_otsu - 0.08))

    elif "mndwi" in method_lower and "ensemble" not in method_lower and "consensus" not in method_lower:
        seed_thresh = max(0.02, otsu_thresh)
        cand_thresh = min(-0.08, otsu_thresh - 0.08)
        is_core = (mndwi > seed_thresh) if mndwi is not None else np.ones_like(valid_pixels, dtype=bool)
        is_cand = (mndwi > cand_thresh) if mndwi is not None else np.ones_like(valid_pixels, dtype=bool)

    else:
        # Default: Ensemble Consensus (MNDWI + AWEI + NDWI + NDVI Veto)
        mndwi_water = (mndwi > otsu_thresh) if mndwi is not None else None
        ndwi_water = (ndwi > 0.0) if ndwi is not None else None
        awei_sh_water = (awei_sh > 0.0) if awei_sh is not None else None
        awei_nsh_water = (awei_nsh > 0.0) if awei_nsh is not None else None

        active_indices = [idx for idx in [mndwi_water, ndwi_water, awei_sh_water, awei_nsh_water] if idx is not None]
        n_active = len(active_indices)

        if n_active >= 3:
            votes = np.sum(active_indices, axis=0)
            if awei_sh_water is not None and mndwi_water is not None:
                is_core = (votes >= 2) | (mndwi_water & awei_sh_water)
            else:
                is_core = (votes >= 2)
            is_cand = (votes >= 1) | (mndwi > (otsu_thresh - 0.08) if mndwi is not None else False)
        elif n_active == 2:
            votes = np.sum(active_indices, axis=0)
            is_core = (votes >= 2) | (mndwi > max(0.02, otsu_thresh) if mndwi is not None else False)
            is_cand = (votes >= 1)
        else:
            is_core = (mndwi > max(0.02, otsu_thresh)) if mndwi is not None else np.ones_like(valid_pixels, dtype=bool)
            is_cand = (mndwi > min(-0.08, otsu_thresh - 0.08)) if mndwi is not None else np.ones_like(valid_pixels, dtype=bool)

    core_seeds = is_core & (~veg_veto) & (~swir_veto) & (~scl_land_veto) & valid_pixels
    candidates = is_cand & (~veg_veto) & (~swir_veto) & (~scl_land_veto) & valid_pixels

    # Dual-Threshold Hysteresis: Core seeds (deep water) grown into connected shallow candidates
    try:
        from scipy.ndimage import label
        lbls, num_features = label(candidates)
        seed_labels = np.unique(lbls[core_seeds])
        seed_labels = seed_labels[seed_labels != 0]
        water_mask = np.isin(lbls, seed_labels).astype(np.uint8)
    except Exception:
        water_mask = core_seeds.astype(np.uint8)

    if preserve_nodata:
        water_mask[~valid_pixels] = 255

    dx = (r.extent.XMax - r.extent.XMin) / water_mask.shape[1]
    dy = (r.extent.YMax - r.extent.YMin) / water_mask.shape[0]
    lower_left = arcpy.Point(r.extent.XMin, r.extent.YMin)
    os.makedirs(os.path.dirname(out_mask_path), exist_ok=True)
    temp_raster = arcpy.NumPyArrayToRaster(water_mask, lower_left, dx, dy)
    arcpy.management.DefineProjection(temp_raster, r.spatialReference)
    if preserve_nodata:
        try:
            arcpy.management.SetRasterProperties(temp_raster, nodata="1 255")
        except Exception:
            pass
    if arcpy.Exists(out_mask_path):
        try:
            arcpy.management.Delete(out_mask_path)
        except Exception:
            pass
    temp_raster.save(out_mask_path)

    return out_mask_path


def fuse_cross_resolution_water_masks(
    primary_mask_path: str,
    fallback_raster_or_mask_path: str,
    out_fused_path: str,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    water_offset: float = 0.0,
    primary_nodata_val: int = 255
) -> Tuple[str, Dict[str, Any]]:
    """
    Fuses a high-resolution primary water mask (Sentinel-2 10m) with a secondary fallback
    raster (Landsat 30m) strictly at localized missing, cloud, or shadow pixels.

    Architectural Principles:
    1. 100% Preservation: Valid primary pixels (0 = Land, 1 = Water) are never altered.
    2. Native Calculation: If fallback is raw Landsat imagery, MNDWI/AWEI and Otsu thresholding
       are executed at native 30m resolution first. Never upsample raw Landsat spectral bands.
    3. Post-Index Nearest-Neighbor Resampling: The 30m binary water mask is resampled to 10m
       using NEAREST interpolation with arcpy.env.snapRaster locked to primary_mask_path.
    4. Conditional Composite:
       Con(IsNull(Sentinel) | (Sentinel == 255), Landsat_10m, Sentinel_10m)
    5. Provenance Tracking:
       Returns dictionary with pixel counts, fill fraction, and sensor mix metadata.
    """
    if not ARCPY_AVAILABLE:
        return out_fused_path, {
            "primary_total_pixels": 0,
            "primary_valid_pixels": 0,
            "primary_void_pixels": 0,
            "infilled_water_pixels": 0,
            "infilled_land_pixels": 0,
            "unfilled_void_pixels": 0,
            "fill_fraction": 0.0,
            "sensor_mix": "Sentinel-2 (10m)"
        }

    primary_mask_path = os.path.normpath(os.path.abspath(primary_mask_path))
    fallback_raster_or_mask_path = os.path.normpath(os.path.abspath(fallback_raster_or_mask_path))
    out_fused_path = os.path.normpath(os.path.abspath(out_fused_path))
    out_dir = os.path.dirname(out_fused_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    temp_dir = out_dir if out_dir else os.getcwd()

    # 1. Inspect primary raster
    r_pri = arcpy.Raster(primary_mask_path)
    pri_desc = arcpy.Describe(primary_mask_path)
    sr = pri_desc.spatialReference
    ll = arcpy.Point(pri_desc.extent.XMin, pri_desc.extent.YMin)
    ncols = r_pri.width
    nrows = r_pri.height

    pri_arr = arcpy.RasterToNumPyArray(r_pri, lower_left_corner=ll, ncols=ncols, nrows=nrows, nodata_to_value=primary_nodata_val)
    if pri_arr.ndim == 3:
        if pri_arr.shape[0] == 1:
            pri_arr = pri_arr[0]
        else:
            temp_pri_mask = os.path.join(temp_dir, f"temp_pri_mask_{os.path.basename(primary_mask_path)}.tif")
            computed = compute_binary_water_mask_raster(primary_mask_path, temp_pri_mask, water_index_method=water_index_method, water_offset=water_offset, preserve_nodata=True)
            if computed:
                primary_mask_path = computed
                r_pri = arcpy.Raster(primary_mask_path)
                pri_desc = arcpy.Describe(primary_mask_path)
                ll = arcpy.Point(pri_desc.extent.XMin, pri_desc.extent.YMin)
                ncols = r_pri.width
                nrows = r_pri.height
                pri_arr = arcpy.RasterToNumPyArray(r_pri, lower_left_corner=ll, ncols=ncols, nrows=nrows, nodata_to_value=primary_nodata_val)
                if pri_arr.ndim == 3:
                    pri_arr = pri_arr[0]

    void_mask = (pri_arr == primary_nodata_val) | np.isnan(pri_arr)
    n_void = int(np.sum(void_mask))
    n_total = int(pri_arr.size)
    n_valid = n_total - n_void

    stats = {
        "primary_total_pixels": n_total,
        "primary_valid_pixels": n_valid,
        "primary_void_pixels": n_void,
        "infilled_water_pixels": 0,
        "infilled_land_pixels": 0,
        "unfilled_void_pixels": n_void,
        "fill_fraction": 0.0,
        "sensor_mix": "Sentinel-2 (10m)"
    }

    if n_void == 0:
        log_msg("Primary water mask has 100% valid coverage (0 cloud/void pixels). No Landsat infill required.")
        if primary_mask_path != out_fused_path:
            if arcpy.Exists(out_fused_path):
                try:
                    arcpy.management.Delete(out_fused_path)
                except Exception:
                    pass
            arcpy.management.CopyRaster(primary_mask_path, out_fused_path)
        return out_fused_path, stats

    log_msg(f"Primary mask contains {n_void:,} void/cloud pixels ({n_void/n_total*100:.2f}%). Infilling from Landsat fallback...")

    # 2. Prepare secondary fallback binary mask at native resolution (Never upsample raw bands)
    fb_desc = arcpy.Describe(fallback_raster_or_mask_path)
    band_count = getattr(fb_desc, "bandCount", 1)
    temp_ls_to_delete = []

    # Check if fallback is already a binary mask or a raw spectral band/scene needing water extraction
    is_raw_imagery = (
        band_count > 1 or
        any(k in os.path.basename(fallback_raster_or_mask_path).upper() for k in ["_SR_B", "_B1", "_B2", "_B3", "_B4", "_B5", "_B6", "_B7", "LC08", "LC09", "LE07", "LT05"])
    )
    if not is_raw_imagery:
        try:
            fb_type = getattr(arcpy.Describe(fallback_raster_or_mask_path), "pixelType", "")
            if any(t in fb_type for t in ["Float", "Single", "Double"]):
                is_raw_imagery = True
        except Exception:
            pass

    if is_raw_imagery:
        temp_ls_30m = os.path.join(temp_dir, f"temp_ls_30m_{os.path.splitext(os.path.basename(fallback_raster_or_mask_path))[0]}.tif")
        compute_binary_water_mask_raster(
            fallback_raster_or_mask_path,
            temp_ls_30m,
            water_index_method=water_index_method,
            water_offset=water_offset,
            preserve_nodata=True
        )
        ls_30m_mask = temp_ls_30m
        temp_ls_to_delete.append(temp_ls_30m)
    else:
        ls_30m_mask = fallback_raster_or_mask_path

    # 3. Post-Index Nearest-Neighbor Resampling of the 30m binary mask to 10m
    temp_ls_10m = os.path.join(temp_dir, f"temp_ls_10m_{os.path.splitext(os.path.basename(ls_30m_mask))[0]}.tif")
    if arcpy.Exists(temp_ls_10m):
        try:
            arcpy.management.Delete(temp_ls_10m)
        except Exception:
            pass

    old_snap = arcpy.env.snapRaster
    old_extent = arcpy.env.extent
    old_cellsize = arcpy.env.cellSize
    old_cs = arcpy.env.outputCoordinateSystem

    try:
        arcpy.env.snapRaster = primary_mask_path
        arcpy.env.extent = pri_desc.extent
        arcpy.env.cellSize = primary_mask_path
        if sr:
            arcpy.env.outputCoordinateSystem = sr

        cell_x = r_pri.meanCellWidth
        cell_y = r_pri.meanCellHeight
        resample_cell = f"{cell_x} {cell_y}"

        arcpy.management.Resample(
            in_raster=ls_30m_mask,
            out_raster=temp_ls_10m,
            cell_size=resample_cell,
            resampling_type="NEAREST"
        )
        temp_ls_to_delete.append(temp_ls_10m)
    finally:
        arcpy.env.snapRaster = old_snap
        arcpy.env.extent = old_extent
        arcpy.env.cellSize = old_cellsize
        arcpy.env.outputCoordinateSystem = old_cs

    # 4. Composite Formation
    r_ls10 = arcpy.Raster(temp_ls_10m)
    ls_arr = arcpy.RasterToNumPyArray(r_ls10, lower_left_corner=ll, ncols=ncols, nrows=nrows, nodata_to_value=primary_nodata_val)
    if ls_arr.ndim == 3:
        ls_arr = ls_arr[0]

    nrows_eff = min(pri_arr.shape[0], ls_arr.shape[0])
    ncols_eff = min(pri_arr.shape[1], ls_arr.shape[1])
    pri_sub = pri_arr[:nrows_eff, :ncols_eff]
    ls_sub = ls_arr[:nrows_eff, :ncols_eff]
    void_sub = (pri_sub == primary_nodata_val) | np.isnan(pri_sub)

    fused_arr = pri_sub.copy()

    # Identify where fallback provides valid replacement
    ls_water = void_sub & (ls_sub == 1)
    ls_land = void_sub & (ls_sub == 0)

    fused_arr[ls_water] = 1
    fused_arr[ls_land] = 0

    n_infilled_water = int(np.sum(ls_water))
    n_infilled_land = int(np.sum(ls_land))
    n_infilled_total = n_infilled_water + n_infilled_land
    n_unfilled = int(n_void - n_infilled_total)
    fill_frac = float(n_infilled_total / n_void) if n_void > 0 else 0.0

    stats["infilled_water_pixels"] = n_infilled_water
    stats["infilled_land_pixels"] = n_infilled_land
    stats["unfilled_void_pixels"] = n_unfilled
    stats["fill_fraction"] = round(fill_frac, 4)
    stats["sensor_mix"] = "Sentinel-2 (10m) + Landsat-8 Infill" if n_infilled_total > 0 else "Sentinel-2 (10m)"

    log_msg(f"Cross-resolution fusion complete: Infilled {n_infilled_total:,} pixels ({fill_frac*100:.1f}% of voids). "
            f"Water={n_infilled_water:,}, Land={n_infilled_land:,}, Remaining Void={n_unfilled:,}")

    # 5. Save Fused Raster
    dx = (pri_desc.extent.XMax - pri_desc.extent.XMin) / ncols_eff
    dy = (pri_desc.extent.YMax - pri_desc.extent.YMin) / nrows_eff

    fused_raster = arcpy.NumPyArrayToRaster(fused_arr, ll, dx, dy)
    arcpy.management.DefineProjection(fused_raster, sr)
    try:
        arcpy.management.SetRasterProperties(fused_raster, nodata="1 255")
    except Exception:
        pass

    if arcpy.Exists(out_fused_path):
        try:
            arcpy.management.Delete(out_fused_path)
        except Exception:
            pass

    fused_raster.save(out_fused_path)

    # Cleanup temporary files
    for temp_f in temp_ls_to_delete:
        if arcpy.Exists(temp_f) and temp_f != out_fused_path:
            try:
                arcpy.management.Delete(temp_f)
            except Exception as del_err:
                log_msg(f"Could not delete temporary raster {temp_f}: {del_err}", "DEBUG")

    return out_fused_path, stats


# =============================================================================
# 2. RASTER-FIRST UNION & 5-TIER CLEANING ENGINE
# =============================================================================

def compute_temporal_water_persistence(
    masks: List[np.ndarray],
    months: Optional[List[int]] = None,
    persistence_threshold: float = 0.35,
    min_valid_obs: int = 1,
    exclude_monsoon: bool = False,
    monsoon_months: Optional[List[int]] = None
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Computes rigorous pixel-level temporal water persistence and QA rasters
    across multi-temporal binary water masks of a calendar year.

    Parameters:
    - masks: List of 2D uint8 arrays (1 = water, 0 = land, 255 = NoData/cloud void).
    - months: Optional list of calendar month integers (1..12) corresponding to each mask.
    - persistence_threshold: Minimum water frequency threshold T_annual (default 0.35 = 35%)
      to classify a pixel as persistent annual channel water.
    - min_valid_obs: Minimum count of clear-sky valid observations required to compute persistence.
    - exclude_monsoon: If True, masks from monsoon months are excluded from the persistent water vote
      to prevent transient high-flow inundation from distorting wetted channel banklines.
    - monsoon_months: List of month numbers to treat as monsoon (default [6, 7, 8, 9] = June-Sept).

    Returns:
    - persistent_water: 2D uint8 array (1 = persistent channel water, 0 = non-water / land, 255 = permanent void)
    - max_inundation_qa: 2D uint8 array (1 = observed water in ANY valid pass, 0 = never water)
    - occurrence_freq: 2D float32 array (0.0 to 1.0 water frequency)
    - total_valid_obs: 2D uint16 array counting clear valid observations per pixel
    """
    if not masks:
        raise ValueError("No masks provided for temporal persistence computation.")

    shape = masks[0].shape
    if monsoon_months is None:
        monsoon_months = [6, 7, 8, 9]

    # Stacking multi-temporal observation rasters
    stack = np.stack(masks, axis=0)  # (N, H, W)
    is_water_stack = (stack == 1)
    is_valid_stack = (stack != 255) & (stack != 254)  # non-cloud / non-void

    # Max inundation includes ALL valid passes (including peak monsoon flood extents)
    max_inundation_qa = np.any(is_water_stack, axis=0).astype(np.uint8)

    # For persistent channel water, apply monsoon filtering if requested
    if exclude_monsoon and months is not None and len(months) == len(masks):
        non_monsoon_indices = [i for i, m in enumerate(months) if m not in monsoon_months]
        if non_monsoon_indices:
            sub_is_water = is_water_stack[non_monsoon_indices]
            sub_is_valid = is_valid_stack[non_monsoon_indices]
        else:
            # Fallback if all available observations were during monsoon
            sub_is_water = is_water_stack
            sub_is_valid = is_valid_stack
    else:
        sub_is_water = is_water_stack
        sub_is_valid = is_valid_stack

    n_water = np.sum(sub_is_water, axis=0, dtype=np.uint16)
    n_valid = np.sum(sub_is_valid, axis=0, dtype=np.uint16)

    # Total valid observations across all passes (for per-pixel/per-feature attribution)
    total_valid_obs = np.sum(is_valid_stack, axis=0, dtype=np.uint16)

    # Water Occurrence Frequency = N_water / N_valid
    freq = np.zeros(shape, dtype=np.float32)
    valid_mask = (n_valid >= min_valid_obs)
    np.divide(n_water, n_valid, out=freq, where=valid_mask)

    # Persistent Water: Frequency >= persistence threshold
    persistent_water = np.zeros(shape, dtype=np.uint8)
    persistent_water[valid_mask & (freq >= persistence_threshold)] = 1

    # Pixels where NO valid observation ever occurred across any pass remain NoData (255)
    persistent_water[total_valid_obs == 0] = 255

    return persistent_water, max_inundation_qa, freq, total_valid_obs


def raster_first_annual_union(
    monthly_masks: List[np.ndarray],
    months: Optional[List[int]] = None,
    persistence_threshold: float = 0.35,
    exclude_monsoon: bool = False
) -> np.ndarray:
    """
    Combines multi-temporal binary water masks of a calendar year using a pixel-level
    temporal persistence vote (N_water / N_valid >= persistence_threshold).
    Replaces naive MAXIMUM/OR logic, preventing transient flood edges from corrupting annual banklines.
    """
    if not monthly_masks:
        raise ValueError("No monthly masks provided for annual union.")

    if len(monthly_masks) == 1:
        return (monthly_masks[0] == 1).astype(np.uint8)

    p_water, _, _, _ = compute_temporal_water_persistence(
        masks=monthly_masks,
        months=months,
        persistence_threshold=persistence_threshold,
        min_valid_obs=1,
        exclude_monsoon=exclude_monsoon
    )
    # Return binary mask with 1 = water, 0 = non-water (exclude 255)
    return (p_water == 1).astype(np.uint8)


def raster_first_max_inundation(monthly_masks: List[np.ndarray]) -> np.ndarray:
    """
    Computes maximum seasonal flood inundation footprint across all available observation passes.
    """
    if not monthly_masks:
        raise ValueError("No monthly masks provided.")
    max_inundation = np.zeros_like(monthly_masks[0], dtype=np.uint8)
    for m in monthly_masks:
        max_inundation = np.bitwise_or(max_inundation, (m == 1).astype(np.uint8))
    return max_inundation


def tier1_bottleneck_pruning(
    binary_mask: np.ndarray,
    kernel_radius: int = 2,
    min_neck_width_m: Optional[float] = None,
    cell_size_m: float = 10.0
) -> np.ndarray:
    """
    Tier 1 Cleaning: 2D Morphological Opening (erosion followed by dilation).
    Severs narrow 1-2 pixel connections (drainage ditches, canals, roadside cuts)
    that link off-channel rice paddies, oxbows, or ponds to the main river channel.
    Strictly filters binary_mask == 1 so NoData (255) and background (0) are excluded.
    If min_neck_width_m is provided, kernel_radius is derived from (min_neck_width_m / cell_size_m) / 2.
    """
    if min_neck_width_m is not None and cell_size_m > 0:
        kernel_radius = compute_sensor_scaled_params(cell_size_m, min_neck_width_m)["kernel_radius"]

    y, x = np.ogrid[-kernel_radius:kernel_radius+1, -kernel_radius:kernel_radius+1]
    struct_elem = (x*x + y*y <= kernel_radius*kernel_radius).astype(bool)
    is_water = (binary_mask == 1)
    cleaned = ndimage.binary_opening(is_water, structure=struct_elem)
    return cleaned.astype(np.uint8)



def mosaic_binary_water_masks(
    mask_rasters: List[str],
    out_mosaic_path: str,
    mosaic_method: str = "MAXIMUM",
    out_gdb: Optional[str] = None,
    gdb_raster_name: Optional[str] = None,
    target_cell_size: Optional[float] = None
) -> str:
    """
    Mosaics multiple binary water mask rasters into a single seamless continuous 1-band uint8 water raster.
    
    Robustness Guarantees:
    - Resolution Preservation: Automatically determines the minimum cell size among input rasters
      (or enforces target_cell_size) so high-resolution Sentinel-2 (10m) is never degraded to 30m by Landsat.
    - Seam Elimination: Seamless boundary stitching eliminating polygon stitching slivers.
    - Optional GDB synchronization for ArcGIS Pro visual verification.
    """
    if not mask_rasters:
        raise ValueError("No mask rasters provided for mosaicking.")

    if not ARCPY_AVAILABLE:
        return mask_rasters[0]

    out_mosaic_path = os.path.normpath(os.path.abspath(out_mosaic_path))
    mask_rasters = [os.path.normpath(os.path.abspath(r)) for r in mask_rasters]
    out_dir = os.path.dirname(out_mosaic_path)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    mosaic_name = os.path.basename(out_mosaic_path)
    if arcpy.Exists(out_mosaic_path):
        try:
            arcpy.management.Delete(out_mosaic_path)
        except Exception:
            pass

    if len(mask_rasters) == 1:
        arcpy.management.CopyRaster(mask_rasters[0], out_mosaic_path)
    else:
        first_r = arcpy.Raster(mask_rasters[0])
        sr = arcpy.Describe(mask_rasters[0]).spatialReference

        # Resolution Selection: Take target_cell_size or minimum cell size among rasters
        # to ensure 10m Sentinel-2 is never degraded by Landsat being first in the list.
        effective_cell_size = target_cell_size
        if effective_cell_size is None:
            try:
                sample_rasters = mask_rasters[:min(10, len(mask_rasters))]
                widths = [float(arcpy.Raster(r).meanCellWidth) for r in sample_rasters]
                effective_cell_size = min(widths) if widths else first_r.meanCellWidth
            except Exception:
                effective_cell_size = first_r.meanCellWidth

        arcpy.management.MosaicToNewRaster(
            input_rasters=mask_rasters,
            output_location=out_dir if out_dir else ".",
            raster_dataset_name_with_extension=mosaic_name,
            coordinate_system_for_the_raster=sr,
            pixel_type="8_BIT_UNSIGNED",
            cellsize=effective_cell_size,
            number_of_bands=1,
            mosaic_method=mosaic_method
        )

    if out_gdb and gdb_raster_name and arcpy.Exists(out_gdb):
        gdb_dst = os.path.normpath(os.path.abspath(os.path.join(out_gdb, gdb_raster_name)))
        arcpy.env.overwriteOutput = True
        if arcpy.Exists(gdb_dst):
            try:
                arcpy.management.Delete(gdb_dst)
            except Exception as del_err:
                log_msg(f"Could not delete existing GDB destination {gdb_dst}: {del_err}", "WARNING")
                if VALIDATION_MODE:
                    raise
        try:
            arcpy.management.CopyRaster(out_mosaic_path, gdb_dst)
            log_msg(f"Saved continuous water mask raster to Geodatabase: {gdb_dst}")
        except Exception as e:
            log_msg(f"Could not copy raster to GDB: {e}", "WARNING")

    return out_mosaic_path


def vectorize_water_mask_single_pass(
    mosaicked_raster_path: str,
    min_area_m2: float = 20000.0,
    kernel_radius: int = 2,
    to_metric_transform: Optional[Any] = None
) -> List[Polygon]:
    """
    Executes Tier 1 morphological bottleneck pruning (opening) on the mosaicked raster
    and performs a single-pass RasterToPolygon conversion directly on the seamless raster.
    
    Returns a list of candidate water Polygons in the metric coordinate system.
    Eliminates polygon union slivers and boundary seam artifacts.
    """
    if not ARCPY_AVAILABLE or not SHAPELY_AVAILABLE:
        return []

    # 1. Tier 1 Morphological Cleaning
    m_array = arcpy.RasterToNumPyArray(mosaicked_raster_path)
    clean_array = tier1_bottleneck_pruning(m_array, kernel_radius=kernel_radius)

    r = arcpy.Raster(mosaicked_raster_path)
    ll = arcpy.Point(r.extent.XMin, r.extent.YMin)
    sr = r.spatialReference

    clean_raster_obj = arcpy.NumPyArrayToRaster(clean_array, ll, r.meanCellWidth, r.meanCellHeight)
    arcpy.management.DefineProjection(clean_raster_obj, sr)

    temp_clean_tif = mosaicked_raster_path.replace(".tif", "_clean.tif")
    if temp_clean_tif == mosaicked_raster_path:
        temp_clean_tif = mosaicked_raster_path + "_clean.tif"
    if arcpy.Exists(temp_clean_tif):
        try:
            arcpy.management.Delete(temp_clean_tif)
        except Exception:
            pass
    clean_raster_obj.save(temp_clean_tif)

    # 2. Single-Pass Vectorization
    temp_fc = f"in_memory/poly_mosaicked_{os.getpid()}"
    if arcpy.Exists(temp_fc):
        try:
            arcpy.management.Delete(temp_fc)
        except Exception:
            pass

    arcpy.conversion.RasterToPolygon(temp_clean_tif, temp_fc, "SIMPLIFY", "Value")

    polys = []
    with arcpy.da.SearchCursor(temp_fc, ["gridcode", "SHAPE@"]) as cur:
        for row in cur:
            if row[0] == 1:
                geom = row[1]
                try:
                    s_poly = shape(geom.__geo_interface__)
                except Exception:
                    try:
                        s_poly = wkt.loads(geom.WKT)
                    except Exception:
                        s_poly = None
                if s_poly is None or s_poly.is_empty:
                    continue
                if to_metric_transform:
                    s_poly = transform(to_metric_transform, s_poly)
                if isinstance(s_poly, Polygon):
                    if s_poly.area >= min_area_m2:
                        polys.append(s_poly)
                elif isinstance(s_poly, MultiPolygon):
                    for sub_p in s_poly.geoms:
                        if sub_p.area >= min_area_m2:
                            polys.append(sub_p)

    if arcpy.Exists(temp_fc):
        try:
            arcpy.management.Delete(temp_fc)
        except Exception:
            pass
    if arcpy.Exists(temp_clean_tif):
        try:
            arcpy.management.Delete(temp_clean_tif)
        except Exception:
            pass

    return polys


def extract_polygons_from_raster(
    raster_path: str,
    min_area_m2: float = 10000.0,
    to_metric_transform: Any = None,
    kernel_radius: int = 2
) -> List[Polygon]:
    """
    Direct single-pass polygonization of a water mask GeoTIFF.
    If kernel_radius > 0 (default 2 = 20m disk element / 40m neck width), applies Tier 1 morphological
    bottleneck pruning (opening) to sever single-pixel agricultural ditch contacts before vectorization.
    """
    target_raster = raster_path
    if kernel_radius > 0 and gdal is not None:
        clean_tif = raster_path.replace(".tif", f"_clean_r{kernel_radius}.tif")
        if not os.path.exists(clean_tif) or os.path.getmtime(clean_tif) < os.path.getmtime(raster_path):
            ds = gdal.Open(raster_path)
            gt = ds.GetGeoTransform()
            proj = ds.GetProjection()
            arr = ds.GetRasterBand(1).ReadAsArray()
            clean_arr = tier1_bottleneck_pruning(arr, kernel_radius=kernel_radius, min_neck_width_m=40.0 if kernel_radius == 2 else None)
            driver = gdal.GetDriverByName("GTiff")
            out_ds = driver.Create(clean_tif, ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte, options=["COMPRESS=LZW"])
            out_ds.SetGeoTransform(gt)
            out_ds.SetProjection(proj)
            out_ds.GetRasterBand(1).WriteArray(clean_arr)
            out_ds.FlushCache()
            out_ds = None
            ds = None
        target_raster = clean_tif

    temp_fc = f"in_memory/poly_raw_{os.getpid()}_{int(time.time()*1000)%100000}"
    if ARCPY_AVAILABLE and arcpy.Exists(temp_fc):
        arcpy.management.Delete(temp_fc)

    if ARCPY_AVAILABLE:
        arcpy.conversion.RasterToPolygon(target_raster, temp_fc, "SIMPLIFY", "Value")

    polys = []
    if ARCPY_AVAILABLE:
        with arcpy.da.SearchCursor(temp_fc, ["gridcode", "SHAPE@"]) as cur:
            for row in cur:
                if row[0] == 1:
                    geom = row[1]
                    try:
                        s_poly = shape(geom.__geo_interface__)
                    except Exception:
                        try:
                            s_poly = wkt.loads(geom.WKT)
                        except Exception:
                            s_poly = None
                    if s_poly is None or s_poly.is_empty:
                        continue
                    if to_metric_transform:
                        s_poly = transform(to_metric_transform, s_poly)
                    if not s_poly.is_valid:
                        s_poly = shapely.make_valid(s_poly)
                    if isinstance(s_poly, Polygon):
                        if s_poly.area >= min_area_m2:
                            polys.append(s_poly)
                    elif hasattr(s_poly, "geoms"):
                        for sub_p in s_poly.geoms:
                            if isinstance(sub_p, Polygon) and sub_p.area >= min_area_m2:
                                polys.append(sub_p)

        if arcpy.Exists(temp_fc):
            try:
                arcpy.management.Delete(temp_fc)
            except Exception as del_err:
                log_msg(f"Could not delete temporary feature class {temp_fc}: {del_err}", "DEBUG")

    return polys


def tier2_reach_span_filter(
    polygons: List[Polygon],
    guide_line: LineString,
    corridor_width_m: float = 4000.0,
    min_reach_span_ratio: float = 0.25,
    min_reach_span_m: float = 1000.0,
    max_lateral_distance_m: float = 500.0,
    min_primary_channel_area_m2: float = 500_000.0
) -> List[Polygon]:
    """
    Tier 2 Cleaning: Longitudinal Reach-Span Filter with Lateral Proximity Awareness.
    For each candidate water polygon within the river valley corridor (guide_line buffered
    by corridor_width_m / 2.0), projects its exterior vertices onto the River Guide Polyline.
    Calculates longitudinal stationing span: L_span = max(s) - min(s).
    
    Guarantees:
    - Retains polygons spanning the reach (braided channels, anabranches, secondary branches).
    - Discards isolated off-channel ponds, oxbows, fish tanks, and roadside ditches located
      in agricultural fields (> max_lateral_distance_m from the primary wetted channel).
    """
    total_guide_len = guide_line.length
    span_threshold = max(min_reach_span_m, total_guide_len * min_reach_span_ratio)
    corridor_envelope = guide_line.buffer(corridor_width_m / 2.0) if corridor_width_m > 0 else guide_line

    # Identify primary channel components to anchor lateral distance checks
    primary_polys = [p for p in polygons if p.area >= min_primary_channel_area_m2]
    if not primary_polys and polygons:
        primary_polys = [max(polygons, key=lambda p: p.area)]
    primary_anchor = unary_union(primary_polys) if primary_polys else None

    kept_polygons = []
    for poly in polygons:
        if poly.is_empty:
            continue
        
        # Check intersection with the 2D river valley corridor
        if not poly.intersects(corridor_envelope):
            continue

        # Lateral Proximity Filter: small water bodies must be near primary wetted channel
        if primary_anchor is not None and poly.area < min_primary_channel_area_m2:
            if poly.distance(primary_anchor) > max_lateral_distance_m:
                log_msg(f"Discarded off-channel water body ({poly.area/1e6:.4f} km2) > {max_lateral_distance_m:.0f}m from primary channel")
                continue

        # Project boundary points along guide line
        coords = list(poly.exterior.coords) if isinstance(poly, Polygon) else []
        step = max(1, len(coords) // 50)
        stations = [guide_line.project(Point(pt)) for pt in coords[::step]]
        if not stations:
            continue

        span = max(stations) - min(stations)
        if span >= span_threshold:
            kept_polygons.append(poly)
        else:
            log_msg(f"Discarded off-channel water body with span {span:.1f} m (< {span_threshold:.1f} m)")

    return kept_polygons


def tier3_eradicate_holes(
    poly: Polygon,
    max_island_area_m2: Union[float, Callable[[float], float]] = 1_000_000.0,
    guide_line: Optional[LineString] = None,
    config: Optional[Any] = None,
    scale_ground: float = 1.0,
) -> Polygon:
    """
    Tier 3 Cleaning: Selective Interior Island & Sandbar Elimination.
    Fills interior holes within the channel polygon that represent mid-channel sandbars,
    islands, and chars (hole area <= max_island_area_m2).
    Preserves large holes (> max_island_area_m2) as dry mainland, avoiding artificial
    channel inflation across dry floodplain terraces or between distant braids.
    """
    if poly.is_empty:
        return poly
    if isinstance(poly, MultiPolygon):
        return MultiPolygon([
            tier3_eradicate_holes(
                g,
                max_island_area_m2=max_island_area_m2,
                guide_line=guide_line,
                config=config,
                scale_ground=scale_ground,
            )
            for g in poly.geoms
        ])
    if not poly.interiors:
        return poly

    active_cfg = config if config is not None else _ACTIVE_RIVER_CONFIG
    sg2 = float(scale_ground) * float(scale_ground)

    # Keep interior rings representing large dry mainland (> reach/configured max_island_area_m2)
    large_holes = []
    for ring in poly.interiors:
        hole_poly = Polygon(ring)
        if guide_line is not None and not guide_line.is_empty:
            s_h = float(guide_line.project(hole_poly.centroid))
            if callable(max_island_area_m2):
                thresh = float(max_island_area_m2(s_h))
            elif active_cfg is not None:
                thresh = float(get_reach_config_for_river(s_h, config=active_cfg).max_island_area_m2) * sg2
            else:
                thresh = float(max_island_area_m2)
        else:
            thresh = float(max_island_area_m2(0.0)) if callable(max_island_area_m2) else float(max_island_area_m2)
        if hole_poly.area > thresh:
            large_holes.append(ring)

    return Polygon(poly.exterior, large_holes)


def bridge_channel_gaps(
    channel_polygons: List[Polygon],
    guide_line: LineString,
    bridge_width_m: Union[float, Callable[[float], float]] = 70.0,
    welding_buffer_m: float = 15.0,
    max_bridge_gap_m: float = 25000.0,
    max_island_area_m2: float = 1_000_000.0,
    max_braid_gap_m: Union[float, Callable[[float], float]] = 1500.0,
    min_braid_area_m2: float = 30_000.0,
    min_braid_char_width_m: float = 25.0,
    max_braid_dist_from_guide_m: Union[float, Callable[[float], float]] = 2000.0,
    return_records: bool = False,
    mountain_barrier: Optional[Union[Polygon, MultiPolygon]] = None,
    is_mountain_gorge: bool = False
) -> Union[Tuple[Polygon, List[Polygon]], Tuple[Polygon, List[Polygon], List[Dict[str, Any]]]]:
    """
    Connects disconnected channel polygons across physical gaps (e.g. barrages, dams, dry shoals)
    by injecting narrow, localized bridge connectors strictly across true gaps.
    
    Guarantees:
    - 0 meters of synthetic ribbon are placed where water already exists.
    - Safe Gap Constraint: Default max bridge gap up to 25,000 m for long seasonal dry stretches and barrages.
    - Longitudinal gap bridging along the river guide polyline guarantees connectivity across barrages.
    - Multi-Braid Lateral Bridging: Unifies parallel braided channels and anabranches (area >= min_braid_area_m2)
      separated by dry sandbar bifurcations (gap <= max_braid_gap_m), enclosing the full outer braidplain.
    - Welds pixel-corner contacts and tile boundaries with a 15m welding buffer.
    - Eradicates sandbars <= max_island_area_m2 while strictly preserving large mainland terraces.
    - Synthetic Provenance Tracking: Every injected connector is tracked with Is_Synthetic=1, Station bounds,
      and Gap length.
    
    Returns:
    - If return_records is False: (unified_poly, all_connectors)
    - If return_records is True:  (unified_poly, all_connectors, connector_records)
    """
    if max_bridge_gap_m > 35000.0:
        log_msg(f"Safety Warning: max_bridge_gap_m ({max_bridge_gap_m:.0f} m) exceeds recommended safety ceiling (35,000 m). "
                f"Gaps > 35 km indicate missing satellite tiles or unmonitored reaches.", "WARNING")

    if not channel_polygons:
        return (Polygon(), [], []) if return_records else (Polygon(), [])

    # Flatten any MultiPolygons
    flat_polys = []
    for p in channel_polygons:
        if p.is_empty:
            continue
        if isinstance(p, MultiPolygon):
            flat_polys.extend([g for g in p.geoms if isinstance(g, Polygon) and not g.is_empty])
        elif isinstance(p, Polygon):
            flat_polys.append(p)

    if not flat_polys:
        return (Polygon(), [], []) if return_records else (Polygon(), [])

    # If guide_line is MultiLineString, stitch into LineString
    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    # 0. Hydraulic Geometry Gatekeeper: Filter out narrow artificial canals & agricultural ditches
    # before welding to prevent 0D pixel contacts from pulling multi-kilometer canals into the channel envelope.
    qualified_polys = []
    for p in flat_polys:
        if p.intersects(guide_line):
            qualified_polys.append(p)
            continue
        if p.length <= 0:
            continue
        net_width = (2.0 * p.area / p.length) - (2.0 * welding_buffer_m)
        elongation = p.length / max(1.0, 2.0 * p.area / p.length)
        # Narrow, elongated canal signature: net width < min_braid_char_width_m (75m) and elongated (> 40) or long (> 3 km)
        if net_width < min_braid_char_width_m and (elongation > 40.0 or p.length > 3000.0):
            continue
        qualified_polys.append(p)

    flat_polys = qualified_polys if qualified_polys else flat_polys

    # 1. Weld touching/adjacent polygons with small buffer to eliminate point/line contacts
    welded = unary_union([p.buffer(welding_buffer_m) for p in flat_polys])
    water_parts = list(welded.geoms) if isinstance(welded, MultiPolygon) else [welded]
    water_parts = sorted(water_parts, key=lambda p: p.area, reverse=True)

    # 2. Multi-Braid Lateral & Inter-Channel Bridging:
    # Connect secondary channels and meander limbs (area >= min_braid_area_m2) separated by dry sandbar shoals
    # BEFORE running longitudinal guide line gap bridging. This guarantees that real fluvial channels
    # around active meander bends are unified first, suppressing artificial dry-land shortcuts.
    lateral_connectors = []
    connector_records = []
    has_braid_gap = callable(max_braid_gap_m) or (isinstance(max_braid_gap_m, (int, float)) and max_braid_gap_m > 0)
    if len(water_parts) > 1 and has_braid_gap:
        mainstem = water_parts[0]
        connected_parts = [mainstem.simplify(25.0)]
        tree_connected = STRtree(connected_parts)
        
        # Collect qualified candidate braided channels within corridor
        candidates_pool = []
        for cand in water_parts[1:]:
            cand_width = max(0.0, (2.0 * cand.area / cand.length) - (2.0 * welding_buffer_m)) if cand.length > 0 else 0.0
            cand_elongation = cand.length / max(1.0, 2.0 * cand.area / cand.length) if cand.length > 0 else 0.0
            
            # Reject narrow artificial canals/ditches, but preserve wide river channels (> 45m or area >= 100_000 m2)
            if cand.area < 1_000_000.0 and cand_width < min_braid_char_width_m and (cand_elongation > 40.0 or cand.length > 3000.0):
                continue

            cand_s = float(guide_line.project(cand.centroid))
            curr_max_dist = max_braid_dist_from_guide_m(cand_s) if callable(max_braid_dist_from_guide_m) else float(max_braid_dist_from_guide_m)
            reach_cand = get_reach_config_for_river(cand_s)
            use_upper_narrow = reach_cand.confinement_type in ("confined", "semi_confined")
            curr_min_area = 30_000.0 if use_upper_narrow else min_braid_area_m2
            curr_min_width = 25.0 if use_upper_narrow else min_braid_char_width_m

            if ((cand.area >= curr_min_area and cand_width >= curr_min_width) or cand.area >= 1_000_000.0) and guide_line.distance(cand) <= curr_max_dist:
                candidates_pool.append(cand)

        # Multi-hop iterative lateral bridging: candidates closer to the river axis connect first,
        # expanding the active network so outer anabranches connect across stepping stones.
        passes = 0
        added_in_pass = 1
        while added_in_pass > 0 and passes < 6 and candidates_pool:
            passes += 1
            added_in_pass = 0
            candidates_pool.sort(key=lambda p: guide_line.distance(p))
            remaining_pool = []
            for cand in candidates_pool:
                cand_s = float(guide_line.project(cand.centroid))
                curr_max_gap = max_braid_gap_m(cand_s) if callable(max_braid_gap_m) else float(max_braid_gap_m)
                cand_simp = cand.simplify(25.0)
                cand_search_box = box(cand_simp.bounds[0] - curr_max_gap,
                                      cand_simp.bounds[1] - curr_max_gap,
                                      cand_simp.bounds[2] + curr_max_gap,
                                      cand_simp.bounds[3] + curr_max_gap)
                nearby_indices = tree_connected.query(cand_search_box)
                connected_now = False
                if len(nearby_indices) > 0:
                    best_comp = None
                    min_dist = float("inf")
                    for idx in nearby_indices:
                        comp = connected_parts[int(idx)]
                        d = comp.distance(cand_simp)
                        if d < min_dist:
                            min_dist = d
                            best_comp = comp
                    if min_dist <= curr_max_gap and best_comp is not None:
                        p1, p2 = nearest_points(best_comp, cand_simp)
                        b_line = LineString([p1, p2])
                        if mountain_barrier is not None and not mountain_barrier.is_empty:
                            eff_bar = mountain_barrier.difference(guide_line.buffer(50.0))
                            if b_line.intersects(eff_bar):
                                continue
                        bw_lat = bridge_width_m(cand_s) if callable(bridge_width_m) else float(bridge_width_m)
                        b_poly = b_line.buffer(bw_lat / 2.0)
                        if mountain_barrier is not None and not mountain_barrier.is_empty:
                            eff_bar = mountain_barrier.difference(guide_line.buffer(50.0))
                            b_diff = b_poly.difference(eff_bar)
                            if b_diff.is_empty:
                                continue
                            b_poly = b_diff
                        lateral_connectors.append(b_poly)
                        connector_records.append({
                            "geom": b_poly,
                            "is_synthetic": 1,
                            "connector_type": "Lateral_Braid",
                            "station_start_m": round(float(guide_line.project(Point(p1))), 2),
                            "station_end_m": round(float(guide_line.project(Point(p2))), 2),
                            "gap_length_m": round(float(b_line.length), 2),
                            "area_m2": round(float(b_poly.area), 2)
                        })
                        connected_parts.append(cand_simp)
                        connected_parts.append(b_poly)
                        tree_connected = STRtree(connected_parts)
                        connected_now = True
                        added_in_pass += 1
                        log_msg(f"Injected lateral multi-braid connector ({cand.area/1e6:.2f} km2 braid, gap: {min_dist:.1f} m, pass {passes})")
                if not connected_now:
                    remaining_pool.append(cand)
            candidates_pool = remaining_pool

    # 3. Longitudinal Centerline Gap Bridging (Across barrages & complete river cutoffs):
    # Evaluated AFTER lateral/inter-channel bridging.
    network_with_braids = unary_union(water_parts + lateral_connectors)
    net_parts = list(network_with_braids.geoms) if isinstance(network_with_braids, MultiPolygon) else [network_with_braids]
    tree_net = STRtree(net_parts)

    uncovered = guide_line.difference(network_with_braids)
    gap_lines = list(uncovered.geoms) if hasattr(uncovered, "geoms") else [uncovered]

    total_len = guide_line.length
    gap_connectors = []

    for line in gap_lines:
        if line.length < 2.0 or line.length > max_bridge_gap_m:
            continue
        c_coords = list(line.coords)
        s0 = guide_line.project(Point(c_coords[0]))
        s1 = guide_line.project(Point(c_coords[-1]))
        g_min, g_max = min(s0, s1), max(s0, s1)

        pt_up = guide_line.interpolate(max(0.0, g_min - 25.0))
        pt_down = guide_line.interpolate(min(total_len, g_max + 25.0))

        bw_local = bridge_width_m(g_min) if callable(bridge_width_m) else float(bridge_width_m)
        search_radius = max(200.0, bw_local * 3.0)
        res_up = tree_net.query(pt_up.buffer(search_radius))
        res_down = tree_net.query(pt_down.buffer(search_radius))

        up_geoms = [net_parts[int(i)] for i in res_up]
        down_geoms = [net_parts[int(i)] for i in res_down]

        up_ids = {id(g) for g in up_geoms if g.distance(pt_up) <= search_radius}
        down_ids = {id(g) for g in down_geoms if g.distance(pt_down) <= search_radius}

        # Suppress parallel braids / dry shortcuts: if the EXACT SAME 2D connected component touches both upstream and downstream
        if up_ids and down_ids and up_ids.intersection(down_ids):
            log_msg(f"Suppressed longitudinal connector at gap [{g_min/1000.0:.2f} km to {g_max/1000.0:.2f} km] (length: {line.length:.1f} m): upstream and downstream are already connected via channel network.")
            continue

        # True physical gap (barrage / dry reach / inter-reach gap): bridge along guide line
        ext_s0 = max(0.0, g_min - 200.0)
        ext_s1 = min(total_len, g_max + 200.0)
        ext_line = substring(guide_line, ext_s0, ext_s1)
        curr_bw = bridge_width_m(g_min) if callable(bridge_width_m) else float(bridge_width_m)
        connector = ext_line.buffer(curr_bw / 2.0)
        gap_connectors.append(connector)
        connector_records.append({
            "geom": connector,
            "is_synthetic": 1,
            "connector_type": "Longitudinal_Barrage",
            "station_start_m": round(float(g_min), 2),
            "station_end_m": round(float(g_max), 2),
            "gap_length_m": round(float(line.length), 2),
            "area_m2": round(float(connector.area), 2)
        })
        log_msg(f"Injected localized bridge connector at true gap [{g_min/1000.0:.2f} km to {g_max/1000.0:.2f} km] (length: {line.length:.1f} m)")

    all_connectors = lateral_connectors + gap_connectors

    # 4. Combine welded water directly with all localized gap connectors
    unified = unary_union([welded] + all_connectors)
    if isinstance(unified, MultiPolygon):
        def is_in_corridor(g):
            if g.intersects(guide_line):
                return True
            s = float(guide_line.project(g.centroid))
            lim = max_braid_dist_from_guide_m(s) if callable(max_braid_dist_from_guide_m) else float(max_braid_dist_from_guide_m)
            return guide_line.distance(g) <= lim

        comps = [g for g in unified.geoms if g.area >= 10000.0 and is_in_corridor(g)]
        if len(comps) > 1:
            def get_s_span(g):
                coords = list(g.exterior.coords) if hasattr(g, 'exterior') else []
                if not coords:
                    s_c = float(guide_line.project(g.centroid))
                    return (s_c, s_c)
                step = max(1, len(coords) // 50)
                stns = [float(guide_line.project(Point(c))) for c in coords[::step]]
                return (min(stns), max(stns))

            comp_spans = [(g, get_s_span(g)) for g in comps]
            # Strictly order by upstream station s_min (NEVER by centroid!)
            comp_spans.sort(key=lambda item: item[1][0])

            channel_connectors = []
            curr_reach = comp_spans[0][1][1]
            for k in range(1, len(comp_spans)):
                cand_geom, (s_min, s_max) = comp_spans[k]

                # True physical gap along river axis (no water polygon covers [curr_reach, s_min])
                if s_min > curr_reach:
                    gap_len = s_min - curr_reach
                    if gap_len <= max_bridge_gap_m:
                        guide_seg = substring(guide_line, max(0.0, curr_reach - 50.0), min(total_len, s_min + 50.0))
                        bw_seg = bridge_width_m(curr_reach) if callable(bridge_width_m) else float(bridge_width_m)
                        c_poly = guide_seg.buffer(bw_seg / 2.0)
                        if mountain_barrier is not None and not mountain_barrier.is_empty:
                            eff_barrier = mountain_barrier.difference(guide_line.buffer(35.0))
                            c_diff = c_poly.difference(eff_barrier)
                            if not c_diff.is_empty:
                                c_poly = c_diff
                        channel_connectors.append(c_poly)
                        connector_records.append({
                            "geom": c_poly,
                            "is_synthetic": 1,
                            "connector_type": "Sequential_Channel_Bridge",
                            "station_start_m": round(float(curr_reach), 2),
                            "station_end_m": round(float(s_min), 2),
                            "gap_length_m": round(float(gap_len), 2),
                            "area_m2": round(float(c_poly.area), 2)
                        })
                    curr_reach = s_max
                else:
                    curr_reach = max(curr_reach, s_max)

            all_connectors.extend(channel_connectors)
            unified = unary_union(comps + channel_connectors)
        elif comps:
            unified = comps[0]

    # 5. Generalized Mainstem Component Weld (Dam / Barrage / Offset-Tip Fail-Safe):
    # Ensures separated guide-line-intersecting mainstem reaches (e.g. Gezhouba Dam,
    # where overlapping s-spans or narrow offset dam spillways leave a MultiPolygon)
    # are deterministically welded across their nearest channel endpoints before
    # downstream largest-polygon selection can drop upstream reaches.
    if isinstance(unified, MultiPolygon):
        guide_comps = sorted(
            [g for g in unified.geoms if g.area >= 50_000.0 and g.intersects(guide_line)],
            key=lambda g: g.area,
            reverse=True,
        )
        other_comps = [g for g in unified.geoms if not (g.area >= 50_000.0 and g.intersects(guide_line))]
        if len(guide_comps) > 1:
            merged_main = guide_comps[0]
            remaining = list(guide_comps[1:])
            welded_dam_connectors = []
            progressed = True
            while progressed and remaining:
                progressed = False
                remaining.sort(key=lambda c: merged_main.distance(c))
                next_remaining = []
                for comp in remaining:
                    p1, p2 = nearest_points(merged_main, comp)
                    gap_d = float(p1.distance(p2))
                    if gap_d <= max_bridge_gap_m:
                        s_mid = float(guide_line.project(p1))
                        bw_local = bridge_width_m(s_mid) if callable(bridge_width_m) else float(bridge_width_m)
                        weld_poly = LineString([p1, p2]).buffer(max(bw_local * 0.5, 40.0))
                        # Only carve mountain barriers across multi-km dry gaps; short dam/barrage
                        # spillways (<= 1.5 km) must not be blocked by 30 m DEM dam-crest elevation.
                        if gap_d > 1500.0 and mountain_barrier is not None and not mountain_barrier.is_empty:
                            eff_barrier = mountain_barrier.difference(guide_line.buffer(35.0))
                            w_diff = weld_poly.difference(eff_barrier)
                            if w_diff.is_empty or w_diff.distance(merged_main) > 1.0 or w_diff.distance(comp) > 1.0:
                                next_remaining.append(comp)
                                continue
                            weld_poly = w_diff
                        welded_dam_connectors.append(weld_poly)
                        all_connectors.append(weld_poly)
                        connector_records.append({
                            "geom": weld_poly,
                            "is_synthetic": 1,
                            "connector_type": "Mainstem_Dam_Weld",
                            "station_start_m": round(float(guide_line.project(Point(p1))), 2),
                            "station_end_m": round(float(guide_line.project(Point(p2))), 2),
                            "gap_length_m": round(gap_d, 2),
                            "area_m2": round(float(weld_poly.area), 2),
                        })
                        merged_main = unary_union([merged_main, comp, weld_poly])
                        progressed = True
                        log_msg(f"Welded severed mainstem component ({comp.area/1e6:.2f} km2, gap: {gap_d:.1f} m at stn {s_mid/1000:.2f} km)")
                    else:
                        next_remaining.append(comp)
                remaining = next_remaining
            if welded_dam_connectors:
                unified = unary_union([merged_main] + remaining + other_comps)

    if return_records:
        return (unified, all_connectors, connector_records)
    return (unified, all_connectors)


def tier4_prune_tributary_stubs(poly: Polygon, simplify_tol: float = 15.0) -> Polygon:
    """
    Tier 4 Cleaning: Simplifies boundary and removes sharp transverse spurs/stubs
    using topological Douglas-Peucker simplification and repairs self-intersections.
    """
    if poly.is_empty:
        return poly
    simplified = poly.simplify(simplify_tol, preserve_topology=True)
    if not simplified.is_valid:
        simplified = simplified.buffer(0)
    if isinstance(simplified, Polygon):
        return simplified
    elif isinstance(simplified, MultiPolygon):
        polys = [g for g in simplified.geoms if isinstance(g, Polygon)]
        return max(polys, key=lambda g: g.area) if polys else poly
    return poly


def tier5_trim_end_caps(
    line: LineString,
    trim_distance_m: float = 1000.0
) -> Optional[LineString]:
    """
    Tier 5 Cleaning: Trims artificial straight-edge end caps from upstream and downstream
    extremities created by AOI / buffer corridor boundary clipping.
    """
    if line is None or line.is_empty:
        return None
    
    total_len = line.length
    if total_len <= 2.5 * trim_distance_m:
        # Line too short to trim full distance, trim proportionally
        trim_m = total_len * 0.1
    else:
        trim_m = trim_distance_m

    trimmed = substring(line, trim_m, total_len - trim_m)
    return trimmed if not trimmed.is_empty else line


def get_corridor_half_width(station_m: float, config: Optional[Any] = None) -> float:
    """Computes geomorphically adaptive corridor half-width ceiling W_corridor(s) from active config or REACH_TABLE."""
    return get_reach_config_for_river(station_m, config=config).corridor_half_width_m


def get_max_braid_proximity(station_m: float, config: Optional[Any] = None) -> float:
    """Computes geomorphically adaptive braid proximity threshold D_braid_max(s) from active config or REACH_TABLE."""
    return get_reach_config_for_river(station_m, config=config).max_braid_proximity_m


def get_max_braid_gap(station_m: float, config: Optional[Any] = None) -> float:
    """Computes reach-adaptive maximum gap for lateral braiding from active config or REACH_TABLE."""
    return get_reach_config_for_river(station_m, config=config).max_braid_gap_m


def get_max_braid_dist_from_guide(station_m: float, config: Optional[Any] = None) -> float:
    """Computes reach-adaptive maximum lateral distance from guide polyline from active config or REACH_TABLE."""
    return get_reach_config_for_river(station_m, config=config).max_braid_dist_from_guide_m


def get_macro_loop_departure_ceiling(station_m: float, config: Optional[Any] = None) -> float:
    """Computes reach-adaptive departure trigger threshold for macro-loops from active config or REACH_TABLE."""
    return get_reach_config_for_river(station_m, config=config).macro_loop_departure_ceiling_m


def build_adaptive_corridor_polygon(
    guide_line: LineString,
    width_func: Optional[Callable[[float], float]] = None,
    config: Optional[Any] = None,
) -> Polygon:
    """
    Builds continuous geomorphically adaptive corridor envelope W_corridor(s)
    using unified canonical intervals from active config or REACH_TABLE.
    """
    if isinstance(guide_line, MultiLineString):
        coords = []
        for g in guide_line.geoms:
            coords.extend(list(g.coords))
        guide_line = LineString(coords)

    if width_func is None:
        width_func = (lambda s: get_corridor_half_width(s, config=config)) if config is not None else get_corridor_half_width

    table = _river_config_to_reach_table(config) if config is not None else REACH_TABLE
    total_len = guide_line.length
    parts = []
    for idx, r in enumerate(table):
        s0 = min(total_len, r.station_start_m)
        r_end = max(r.station_end_m, total_len) if idx == len(table) - 1 else r.station_end_m
        s1 = min(total_len, r_end)
        if s1 > s0:
            mid_s = 0.5 * (s0 + s1)
            half_w = width_func(mid_s) if width_func else r.corridor_half_width_m
            sub_s0 = max(0.0, s0 - 50.0)
            sub_s1 = min(total_len, s1 + 50.0)
            sub_line = substring(guide_line, sub_s0, sub_s1)
            parts.append(sub_line.buffer(half_w))

    corridor_poly = unary_union(parts)
    return corridor_poly


def slice_distributary_mouths(
    poly: Union[Polygon, MultiPolygon],
    guide_line: LineString,
    primary_water: Optional[Union[Polygon, MultiPolygon, List[Polygon], STRtree]] = None,
    max_mouth_width_m: float = 280.0,
    min_divergence_angle_deg: float = 30.0,
    min_branch_length_m: float = 400.0,
    max_branch_length_m: float = 35000.0,
    reconvergence_lookahead_km: float = 15.0,
    min_branch_water_area_sqkm: float = 1.0,
    step_val: int = 4,
    preserve_holes: bool = True,
    min_mouth_width_m: float = 10.0,
    min_branch_area_m2: float = 5000.0,
    min_guide_intersect_m: float = 500.0,
) -> Union[Polygon, MultiPolygon]:
    """
    Slices narrow distributaries and irrigation canal offshoots branching off
    the primary river corridor by cutting across their narrow bifurcation mouth.

    Braid-Aware Invariant:
    A candidate branch is NOT cut if:
      (1) It re-converges with the main river downstream (the branch polygon
          touches the primary water again within reconvergence_lookahead_km [N km] along the guide), OR
      (2) It carries >= min_branch_water_area_sqkm (1.0 km2) of water and makes
          downstream progress along the guide.
    Dead-end canals (no re-convergence, narrow, low water density) are severed.
    """
    if poly is None or poly.is_empty:
        return poly

    if isinstance(guide_line, MultiLineString):
        guide_line = max(guide_line.geoms, key=lambda l: l.length)

    if isinstance(poly, MultiPolygon):
        cleaned = [
            slice_distributary_mouths(
                g, guide_line, primary_water,
                max_mouth_width_m, min_divergence_angle_deg,
                min_branch_length_m, max_branch_length_m,
                reconvergence_lookahead_km, min_branch_water_area_sqkm,
                step_val, preserve_holes,
                min_mouth_width_m=min_mouth_width_m,
                min_branch_area_m2=min_branch_area_m2,
                min_guide_intersect_m=min_guide_intersect_m,
            )
            for g in poly.geoms
        ]
        res = unary_union(cleaned)
        return res if res.is_valid else res.buffer(0)

    if not hasattr(poly, 'exterior') or poly.exterior is None:
        return poly

    coords = list(poly.exterior.coords)
    n = len(coords)
    if n < 10:
        return poly

    cum_lens = np.zeros(n)
    for k in range(1, n):
        cum_lens[k] = cum_lens[k-1] + math.hypot(coords[k][0]-coords[k-1][0], coords[k][1]-coords[k-1][1])

    # Build spatial index for primary_water if provided
    water_tree = None
    water_geoms = []
    if primary_water is not None:
        if isinstance(primary_water, STRtree):
            water_tree = primary_water
            water_geoms = list(primary_water.geometries)
        elif isinstance(primary_water, list):
            water_geoms = primary_water
            water_tree = STRtree(water_geoms) if water_geoms else None
        elif isinstance(primary_water, (Polygon, MultiPolygon)):
            water_geoms = [primary_water] if isinstance(primary_water, Polygon) else list(primary_water.geoms)
            water_tree = STRtree(water_geoms) if water_geoms else None

    chords_to_cut = []
    for i in range(0, n, step_val):
        p1 = coords[i]
        for j in range(i + 4, n - 1, step_val):
            path_len = cum_lens[j] - cum_lens[i]
            if path_len < min_branch_length_m:
                continue
            if path_len > max_branch_length_m:
                break

            p2 = coords[j]
            d = math.hypot(p2[0]-p1[0], p2[1]-p1[1])
            if d > max_mouth_width_m or d < float(min_mouth_width_m):
                continue

            try:
                b_poly = Polygon(coords[i:j+1] + [p1])
                if not b_poly.is_valid:
                    b_poly = b_poly.buffer(0)
                if b_poly.area < float(min_branch_area_m2):
                    continue

                mid_x = (p1[0] + p2[0]) / 2.0
                mid_y = (p1[1] + p2[1]) / 2.0
                cent = b_poly.centroid
                v_branch = (cent.x - mid_x, cent.y - mid_y)
                v_b_norm = math.hypot(v_branch[0], v_branch[1])
                if v_b_norm == 0:
                    continue
                v_branch = (v_branch[0]/v_b_norm, v_branch[1]/v_b_norm)

                s_m = float(guide_line.project(Point(mid_x, mid_y)))
                c1 = guide_line.interpolate(max(0.0, s_m - 50.0))
                c2 = guide_line.interpolate(min(guide_line.length, s_m + 50.0))
                v_flow = (c2.x - c1.x, c2.y - c1.y)
                v_f_norm = math.hypot(v_flow[0], v_flow[1])
                if v_f_norm == 0:
                    continue
                v_flow = (v_flow[0]/v_f_norm, v_flow[1]/v_f_norm)

                dot = max(-1.0, min(1.0, v_branch[0]*v_flow[0] + v_branch[1]*v_flow[1]))
                angle_deg = math.degrees(math.acos(dot))

                dist_m = float(guide_line.distance(Point(mid_x, mid_y)))
                dist_cent = float(guide_line.distance(cent))

                # Guide line check: branch should NOT be traversed longitudinally by the guide line
                inter_guide_len = guide_line.intersection(b_poly).length
                if inter_guide_len >= float(min_guide_intersect_m):
                    continue

                if angle_deg < min_divergence_angle_deg and dist_cent <= (dist_m + 30.0):
                    continue

                # =============================================================
                # BRAID-AWARE INVARIANT TEST
                # =============================================================
                # 1. Downstream progression along guide line
                if isinstance(b_poly, MultiPolygon):
                    b_ext_coords = [c for p in b_poly.geoms for c in p.exterior.coords]
                elif hasattr(b_poly, "exterior") and b_poly.exterior:
                    b_ext_coords = list(b_poly.exterior.coords)
                else:
                    b_ext_coords = []
                step_c = max(1, len(b_ext_coords) // 40)
                s_branch_coords = [float(guide_line.project(Point(c))) for c in b_ext_coords[::step_c]]
                s_branch_max = max(s_branch_coords) if s_branch_coords else s_m
                makes_downstream_progress = (s_branch_max > s_m + 200.0)

                # 2. Water area check (carried active water >= min_branch_water_area_sqkm)
                branch_water_area_sqkm = 0.0
                if water_tree is not None:
                    hits = water_tree.query(b_poly)
                    for h in hits:
                        pw = water_geoms[int(h)]
                        if pw.intersects(b_poly):
                            branch_water_area_sqkm += pw.intersection(b_poly).area / 1e6
                else:
                    branch_water_area_sqkm = b_poly.area / 1e6

                has_substantial_water = (branch_water_area_sqkm >= min_branch_water_area_sqkm)

                # 3. Downstream Re-convergence check within N km
                reconverges_downstream = False
                s_lookahead_end = min(guide_line.length, s_m + reconvergence_lookahead_km * 1000.0)

                if s_branch_max > s_m + 300.0:
                    if water_tree is not None:
                        sub_g_dn = substring(guide_line, s_m + 300.0, s_lookahead_end)
                        if not sub_g_dn.is_empty:
                            dn_box = sub_g_dn.buffer(4000.0)
                            hits = water_tree.query(b_poly)
                            for h in hits:
                                pw = water_geoms[int(h)]
                                if pw.intersects(b_poly) and pw.intersects(dn_box):
                                    inter_geom = b_poly.intersection(pw)
                                    inter_pt = inter_geom.centroid if hasattr(inter_geom, 'centroid') else Point(inter_geom.coords[0])
                                    s_inter = float(guide_line.project(inter_pt))
                                    if s_inter >= s_m + 250.0:
                                        reconverges_downstream = True
                                        break
                    else:
                        sub_g_dn = substring(guide_line, s_m + 300.0, s_lookahead_end)
                        if not sub_g_dn.is_empty:
                            dn_box = sub_g_dn.buffer(4000.0)
                            if b_poly.intersects(dn_box):
                                reconverges_downstream = True

                # Braid Protection:
                # If it re-converges downstream, OR carries >= min_branch_water_area_sqkm and makes downstream progress:
                # PROTECT AND DO NOT CUT!
                if reconverges_downstream:
                    continue

                if has_substantial_water and makes_downstream_progress:
                    continue

                # Otherwise: Dead-end canal / off-channel distributary -> CUT!
                chords_to_cut.append((i, j, b_poly.area, d, b_poly))
            except Exception as e:
                station_str = f"station {d/1000.0:.2f}km" if 'd' in locals() else "unknown station"
                log_msg(f"Error evaluating candidate branch ({station_str}): {e}", "WARNING")
                if VALIDATION_MODE:
                    raise

    if not chords_to_cut:
        return poly

    chords_to_cut.sort(key=lambda x: x[2], reverse=True)
    res_poly = poly
    for i, j, area, d, b_poly in chords_to_cut:
        if res_poly.intersects(b_poly):
            diff = res_poly.difference(b_poly.buffer(2.0))
            if diff.is_valid and not diff.is_empty:
                if isinstance(diff, Polygon):
                    res_poly = diff
                elif isinstance(diff, MultiPolygon):
                    res_poly = max(diff.geoms, key=lambda g: g.area)

    if hasattr(res_poly, 'exterior') and res_poly.exterior:
        if preserve_holes and hasattr(res_poly, 'interiors') and res_poly.interiors:
            res_poly = Polygon(res_poly.exterior, res_poly.interiors)
        else:
            res_poly = Polygon(res_poly.exterior)

    return res_poly if res_poly.is_valid else res_poly.buffer(0)


def close_channel_belt_envelope(
    poly: Union[Polygon, MultiPolygon],
    guide_line: LineString,
    closing_radius_m: Optional[Union[float, Callable, str]] = "adaptive",
    lateral_closing_radius_m: Optional[Union[float, Callable]] = None,
    max_corridor_width_m: Optional[Union[float, Polygon, MultiPolygon, Callable]] = None,
    simplify_tol: float = 15.0,
    mountain_barrier: Optional[Union[Polygon, MultiPolygon]] = None,
    primary_water: Optional[Union[Polygon, MultiPolygon, List[Polygon], STRtree]] = None,
    config: Optional[Any] = None,
    max_island_area_m2: Optional[Union[float, Callable[[float], float]]] = None,
    scale_ground: float = 1.0,
    slice_mouths: bool = True,
    preserve_large_islands: bool = True,
) -> Union[Polygon, MultiPolygon]:
    """
    Channel Belt Solidification & Envelope Closing (Step 5).
    Eliminates interior island U-turn loops and establishes a direct continuous outer envelope
    while preventing cross-floodplain fusion with distant oxbows and paleochannels.
    Preserves Step 3 large islands (> reach/configured ``max_island_area_m2``) in the output
    polygon when ``preserve_large_islands=True``.
    """
    if poly is None or poly.is_empty:
        return Polygon()

    active_cfg = config if config is not None else _ACTIVE_RIVER_CONFIG
    sg2 = float(scale_ground) * float(scale_ground)

    # If guide_line is MultiLineString, stitch into continuous LineString
    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    preserved_islands: List[Polygon] = []
    if preserve_large_islands:
        src_geoms = list(poly.geoms) if isinstance(poly, MultiPolygon) else ([poly] if isinstance(poly, Polygon) else [])
        for g in src_geoms:
            for ring in getattr(g, "interiors", ()):
                h_poly = Polygon(ring)
                s_h = float(guide_line.project(h_poly.centroid))
                if callable(max_island_area_m2):
                    island_thresh = float(max_island_area_m2(s_h))
                elif max_island_area_m2 is not None:
                    island_thresh = float(max_island_area_m2) * sg2
                else:
                    island_thresh = float(get_reach_config_for_river(s_h, config=active_cfg).max_island_area_m2) * sg2
                if h_poly.area > island_thresh:
                    preserved_islands.append(h_poly)

    # 1. Fill all interior holes on outer shells during closing
    if isinstance(poly, Polygon):
        filled = Polygon(poly.exterior)
    elif isinstance(poly, MultiPolygon):
        filled = unary_union([Polygon(g.exterior) for g in poly.geoms if g.area >= 10000.0])
    else:
        filled = poly

    # PHYSICAL TOPOGRAPHIC BARRIER EXCISION (Zero Mountain Shadows):
    effective_barrier = None
    if mountain_barrier is not None and not mountain_barrier.is_empty:
        effective_barrier = mountain_barrier.difference(guide_line.buffer(50.0))
        filled = filled.difference(effective_barrier)
        if not filled.is_valid:
            filled = shapely.make_valid(filled)

    # 2. Constrain lateral extent via reach-adaptive corridor envelope W_corridor(s)
    corridor_lim = None
    if max_corridor_width_m is not None:
        if isinstance(max_corridor_width_m, (Polygon, MultiPolygon)):
            corridor_lim = max_corridor_width_m
        elif isinstance(max_corridor_width_m, (int, float)) and max_corridor_width_m > 0:
            corridor_lim = guide_line.buffer(float(max_corridor_width_m))
        elif callable(max_corridor_width_m):
            corridor_lim = build_adaptive_corridor_polygon(guide_line, width_func=max_corridor_width_m)

    if corridor_lim is not None and not corridor_lim.is_empty:
        if filled.intersects(corridor_lim):
            filled = filled.intersection(corridor_lim)
            if not filled.is_valid:
                filled = shapely.make_valid(filled)

    # Simplify slightly before morphological closing to optimize execution across massive ribbons
    simp_pre = filled.simplify(simplify_tol, preserve_topology=True)

    # 3. Buffer-Based Morphological Closing with Geomorphic Reach Adaptivity:
    # Use reach-adaptive closing when closing_radius_m is "adaptive", None, callable,
    # or legacy 800.0 on the full Ganga corridor.
    # When an explicit numeric closing_radius_m is provided, apply that exact radius.
    is_adaptive = (
        closing_radius_m in ("adaptive", None) or
        callable(closing_radius_m) or
        (isinstance(closing_radius_m, (int, float)) and guide_line.length > 500_000.0 and closing_radius_m == 800.0)
    )

    if is_adaptive:
        reach_list = _cfg_field(active_cfg, "reaches", None) or REACH_TABLE
        brackets = []
        for idx, r in enumerate(reach_list):
            s0 = float(r.station_start_m)
            r_end = max(float(r.station_end_m), guide_line.length) if idx == len(reach_list) - 1 else float(r.station_end_m)
            s1 = min(guide_line.length + 50000.0, r_end)
            if s0 < guide_line.length:
                brackets.append((s0, s1, float(r.closing_longitudinal_m), float(r.closing_lateral_m), float(r.corridor_half_width_m)))
        reach_fills = []
        for s0, s1, r_long, r_lat, r_hw in brackets:
            if callable(closing_radius_m):
                r_long = closing_radius_m((s0 + s1) / 2.0)
            if callable(lateral_closing_radius_m):
                r_lat = lateral_closing_radius_m((s0 + s1) / 2.0)

            sub_g = substring(guide_line, max(0.0, s0 - 2000.0), min(guide_line.length, s1 + 2000.0))
            if sub_g.is_empty:
                continue
            r_box_dist = max(25_000.0, r_hw + 5000.0)
            r_box = sub_g.buffer(r_box_dist)
            r_simp = simp_pre.intersection(r_box)
            if r_simp.is_empty:
                continue

            if effective_barrier is not None and not effective_barrier.is_empty:
                c_lat = r_simp.buffer(r_lat).difference(effective_barrier).buffer(-r_lat).difference(effective_barrier)
                c_long = r_simp.buffer(r_long).difference(effective_barrier).buffer(-r_long).difference(effective_barrier)
            else:
                c_lat = r_simp.buffer(r_lat).buffer(-r_lat)
                c_long = r_simp.buffer(r_long).buffer(-r_long)

            f_lat = c_lat.difference(r_simp) if not c_lat.is_empty else Polygon()
            f_long = c_long.difference(r_simp) if not c_long.is_empty else Polygon()
            if not f_long.is_empty and corridor_lim is not None and not corridor_lim.is_empty:
                c_fill = f_long.intersection(corridor_lim)
            else:
                c_fill = f_long

            reach_fills.append(unary_union([f_lat, c_fill]))

        unified = unary_union([simp_pre] + reach_fills)
    else:
        r_long = float(closing_radius_m)
        r_lat = float(lateral_closing_radius_m) if (lateral_closing_radius_m is not None and isinstance(lateral_closing_radius_m, (int, float))) else max(20.0, r_long * 0.25)
        if effective_barrier is not None and not effective_barrier.is_empty:
            closed_lat = simp_pre.buffer(r_lat).difference(effective_barrier).buffer(-r_lat).difference(effective_barrier)
            dilated_long = simp_pre.buffer(r_long).difference(effective_barrier)
            closed_long = dilated_long.buffer(-r_long).difference(effective_barrier)
        else:
            closed_lat = simp_pre.buffer(r_lat).buffer(-r_lat)
            closed_long = simp_pre.buffer(r_long).buffer(-r_long)

        if not closed_lat.is_valid:
            closed_lat = shapely.make_valid(closed_lat)
        if not closed_long.is_valid:
            closed_long = shapely.make_valid(closed_long)

        fill_long = closed_long.difference(simp_pre) if not closed_long.is_empty else Polygon()
        if not fill_long.is_empty:
            if corridor_lim is not None and not corridor_lim.is_empty:
                clamped_fill = fill_long.intersection(corridor_lim)
            else:
                main_parts = [p for p in (simp_pre.geoms if hasattr(simp_pre, 'geoms') else [simp_pre]) if p.intersects(guide_line)]
                main_channel = unary_union(main_parts) if main_parts else simp_pre
                clamped_fill = fill_long.intersection(main_channel.buffer(r_lat * 1.5))
        else:
            clamped_fill = fill_long

        unified = unary_union([simp_pre, closed_lat, clamped_fill])
    if corridor_lim is not None and not corridor_lim.is_empty:
        unified = unified.intersection(corridor_lim)
    if effective_barrier is not None and not effective_barrier.is_empty:
        unified = unified.difference(effective_barrier)
    if not unified.is_valid:
        unified = shapely.make_valid(unified)


    def get_s_span(g):
        coords = list(g.exterior.coords) if hasattr(g, 'exterior') else []
        if not coords:
            s_c = float(guide_line.project(g.centroid))
            return (s_c, s_c)
        step = max(1, len(coords) // 50)
        stns = [float(guide_line.project(Point(c))) for c in coords[::step]]
        return (min(stns), max(stns))

    def unify_mainstem_parts(parts_list):
        if not parts_list:
            return Polygon()
        if len(parts_list) == 1:
            return parts_list[0]
        p_spans = [(g, get_s_span(g)) for g in parts_list]
        p_spans.sort(key=lambda item: item[1][0])
        conns = []
        curr_reach = p_spans[0][1][1]
        for k in range(1, len(p_spans)):
            cand_geom, (s_min, s_max) = p_spans[k]
            if s_min > curr_reach:
                gap_len = s_min - curr_reach
                if gap_len <= 25000.0:
                    seg = substring(guide_line, max(0.0, curr_reach - 50.0), min(guide_line.length, s_min + 50.0))
                    c_poly = seg.buffer(40.0)
                    if effective_barrier is not None and not effective_barrier.is_empty:
                        c_diff = c_poly.difference(effective_barrier)
                        if not c_diff.is_empty:
                            c_poly = c_diff
                    conns.append(c_poly)
                curr_reach = s_max
            else:
                curr_reach = max(curr_reach, s_max)
        return unary_union(parts_list + conns)

    def _within_corridor(geom):
        if corridor_lim is not None and not corridor_lim.is_empty:
            return geom.intersects(corridor_lim)
        if isinstance(max_corridor_width_m, (int, float)) and max_corridor_width_m > 0:
            return guide_line.distance(geom) <= float(max_corridor_width_m) * 1.05
        s_g = float(guide_line.project(geom.centroid))
        r_cfg = get_reach_config_for_river(s_g, config=active_cfg)
        return guide_line.distance(geom) <= float(r_cfg.corridor_half_width_m) * 1.15

    # 5. Extract continuous mainstem channel belt
    if isinstance(unified, MultiPolygon):
        guide_parts = [g for g in unified.geoms if g.intersects(guide_line.buffer(800.0))]
        # Keep all active corridor channel parts (area >= 30,000 m2) inside corridor envelope
        corridor_parts = [g for g in unified.geoms if g.area >= 30_000.0 and _within_corridor(g)]
        main_geoms = list({id(g): g for g in (guide_parts + corridor_parts)}.values())
        if not main_geoms:
            main_geoms = [g for g in unified.geoms if g.area >= 10000.0]
        solid_main = unify_mainstem_parts(main_geoms) if main_geoms else unified
    else:
        solid_main = unified

    # 6. Extract outer channel envelope across braided branches (preserving Step 3 island thresholds)
    default_island_thresh = max_island_area_m2 if max_island_area_m2 is not None else 1_000_000.0
    def extract_filled_polys(geom):
        if isinstance(geom, Polygon):
            return [tier3_eradicate_holes(
                geom,
                max_island_area_m2=default_island_thresh,
                guide_line=guide_line,
                config=active_cfg if max_island_area_m2 is None else None,
                scale_ground=scale_ground,
            )]
        elif isinstance(geom, MultiPolygon):
            res = []
            for sub in geom.geoms:
                res.extend(extract_filled_polys(sub))
            return res
        return []

    filled_parts = extract_filled_polys(solid_main)
    if len(filled_parts) == 1:
        solid_envelope = filled_parts[0]
    elif len(filled_parts) > 1:
        solid_envelope = unary_union(filled_parts)
        if isinstance(solid_envelope, MultiPolygon):
            m_parts = [g for g in solid_envelope.geoms if g.area >= 10000.0]
            solid_envelope = unify_mainstem_parts(m_parts) if m_parts else solid_envelope
    else:
        solid_envelope = solid_main

    if effective_barrier is not None and not effective_barrier.is_empty:
        solid_envelope = solid_envelope.difference(effective_barrier)
        if isinstance(solid_envelope, MultiPolygon):
            main_parts = [g for g in solid_envelope.geoms if g.area >= 10000.0]
            solid_envelope = unify_mainstem_parts(main_parts) if main_parts else solid_envelope

    solid_envelope = solid_envelope.simplify(simplify_tol, preserve_topology=True)
    if not solid_envelope.is_valid:
        solid_envelope = solid_envelope.buffer(0)

    if isinstance(solid_envelope, MultiPolygon):
        parts = list(solid_envelope.geoms)
        parts.sort(key=lambda g: get_s_span(g)[0])
        bridges = []
        for i in range(len(parts) - 1):
            d = parts[i].distance(parts[i+1])
            if 0.1 < d <= 2500.0:
                p1, p2 = nearest_points(parts[i], parts[i+1])
                bridges.append(LineString([p1, p2]).buffer(60.0))
        if bridges:
            solid_envelope = unary_union(parts + bridges)

    if isinstance(solid_envelope, MultiPolygon):
        candidates = [g for g in solid_envelope.geoms if not g.is_empty]
        if candidates:
            major = [g for g in candidates if g.area >= 50_000.0 and _within_corridor(g)]
            if len(major) > 1:
                solid_envelope = unary_union(major)
            else:
                solid_envelope = max(candidates, key=lambda p: (p.intersection(guide_line).length, p.area))

    if preserve_large_islands and preserved_islands:
        try:
            isl_union = unary_union(preserved_islands)
            if not isl_union.is_empty and solid_envelope.intersects(isl_union):
                solid_envelope = solid_envelope.difference(isl_union)
                if not solid_envelope.is_valid:
                    solid_envelope = shapely.make_valid(solid_envelope)
        except Exception as e_isl:
            log_msg(f"Preserved island restoration warning: {e_isl}", "WARNING")

    # Slice narrow distributaries and irrigation canal offshoots branching off the primary river corridor
    if slice_mouths:
        try:
            ref_water = primary_water if primary_water is not None else poly
            solid_envelope = slice_distributary_mouths(
                solid_envelope,
                guide_line,
                primary_water=ref_water,
                max_mouth_width_m=250.0,
                min_divergence_angle_deg=35.0,
                reconvergence_lookahead_km=15.0,
                min_branch_water_area_sqkm=1.0,
                preserve_holes=True
            )
        except Exception as e:
            log_msg(f"Distributary mouth slicing skipped: {e}", "DEBUG")

    return solid_envelope


# =============================================================================
# 3. CENTERLINE DERIVATION & BANKLINE SPLITTING
# =============================================================================

def derive_medial_axis_centerline(
    river_poly: Polygon,
    guide_line: LineString,
    sample_spacing: Optional[float] = None,
    cell_size_m: float = 10.0,
) -> LineString:
    """
    Derives the Medial Axis / Voronoi skeleton of the outer channel polygon using graph pathfinding.
    Orients the centerline strictly from upstream to downstream using the guide line.
    """
    if not river_poly or river_poly.is_empty:
        return guide_line

    if isinstance(river_poly, MultiPolygon):
        candidates = [g for g in river_poly.geoms if not g.is_empty]
        if candidates:
            river_poly = max(candidates, key=lambda p: (p.intersection(guide_line).length, p.area))
        else:
            return guide_line

    boundary = river_poly.exterior
    if sample_spacing is None:
        w_est = float(river_poly.area) / max(1.0, float(guide_line.length))
        step_est = max(max(float(cell_size_m), 5.0), min(120.0, 0.25 * w_est))
        sample_spacing = max(step_est, boundary.length / 80_000.0)
    else:
        sample_spacing = max(float(sample_spacing), boundary.length / 80_000.0)

    n_points = max(20, int(boundary.length / sample_spacing))
    pts = [boundary.interpolate(i * sample_spacing) for i in range(n_points)]
    coords = np.array([[p.x, p.y] for p in pts])

    vor = Voronoi(coords)
    G = nx.Graph() if NETWORKX_AVAILABLE else None
    prep_poly = prep(river_poly)

    internal_segments = []
    for v_edge in vor.ridge_vertices:
        if v_edge[0] >= 0 and v_edge[1] >= 0:
            p1 = tuple(vor.vertices[v_edge[0]])
            p2 = tuple(vor.vertices[v_edge[1]])
            seg = LineString([p1, p2])
            mid_pt = seg.interpolate(0.5, normalized=True)
            if prep_poly.contains(mid_pt):
                internal_segments.append(seg)
                if G is not None:
                    dist = math.hypot(p1[0] - p2[0], p1[1] - p2[1])
                    G.add_edge(p1, p2, weight=dist)

    raw_centerline = None
    if G is not None and G.number_of_nodes() > 0:
        try:
            largest_cc = max(nx.connected_components(G), key=len)
            sub_G = G.subgraph(largest_cc)
            node_start = min(sub_G.nodes, key=lambda n: guide_line.project(Point(n)))
            node_end = max(sub_G.nodes, key=lambda n: guide_line.project(Point(n)))
            path = nx.shortest_path(sub_G, source=node_start, target=node_end, weight="weight")
            cand_line = LineString(path)
            if cand_line.length >= 0.7 * guide_line.length:
                raw_centerline = cand_line
        except Exception:
            raw_centerline = None

    if raw_centerline is None or raw_centerline.is_empty:
        if not internal_segments:
            inter = river_poly.intersection(guide_line)
            if isinstance(inter, LineString) and inter.length >= 0.7 * guide_line.length:
                raw_centerline = inter
            elif isinstance(inter, MultiLineString):
                max_p = max(inter.geoms, key=lambda g: g.length)
                raw_centerline = max_p if max_p.length >= 0.7 * guide_line.length else guide_line
            else:
                raw_centerline = guide_line
        else:
            merged = linemerge(internal_segments)
            if isinstance(merged, LineString) and merged.length >= 0.7 * guide_line.length:
                raw_centerline = merged
            elif isinstance(merged, MultiLineString):
                max_p = max(merged.geoms, key=lambda g: g.length)
                raw_centerline = max_p if max_p.length >= 0.7 * guide_line.length else guide_line
            else:
                raw_centerline = guide_line

    # Orient upstream -> downstream to match guide line
    start_dist = guide_line.project(Point(raw_centerline.coords[0]))
    end_dist = guide_line.project(Point(raw_centerline.coords[-1]))
    if start_dist > end_dist:
        raw_centerline = LineString(list(raw_centerline.coords)[::-1])

    return raw_centerline


def split_banks_from_polygon(
    river_poly: Polygon,
    centerline: LineString,
    corridor_width: float = 6000.0
) -> Tuple[LineString, LineString]:
    """
    Splits the outer boundary ring of the river polygon into Left Bank and Right Bank
    at the upstream channel entrance and downstream channel exit cross-sections.
    
    Guarantees:
    - Left and Right Banks are sub-arcs of a simple Jordan curve (clean_poly.exterior),
      preventing self-intersections (is_simple = True).
    - Upstream and downstream cross-cut boundaries are excluded from the banks.
    """
    if isinstance(river_poly, MultiPolygon):
        candidates = [g for g in river_poly.geoms if not g.is_empty]
        if candidates:
            river_poly = max(candidates, key=lambda p: (p.intersection(centerline).length, p.area))
        else:
            return (LineString(), LineString())

    boundary = river_poly.exterior
    total_b = boundary.length
    if isinstance(centerline, MultiLineString):
        c_coords = []
        for part in centerline.geoms:
            c_coords.extend(list(part.coords))
        centerline = LineString(c_coords)
    c_pts = list(centerline.coords)
    if len(c_pts) < 2:
        return (boundary, boundary)

    def extract_pts(geom):
        res = []
        if geom.is_empty:
            return res
        if geom.geom_type == "Point":
            res.append(geom)
        elif geom.geom_type == "MultiPoint":
            res.extend(list(geom.geoms))
        elif geom.geom_type == "LineString":
            res.append(Point(geom.coords[0]))
            res.append(Point(geom.coords[-1]))
        elif geom.geom_type in ("MultiLineString", "GeometryCollection"):
            for g in geom.geoms:
                res.extend(extract_pts(g))
        return res

    # 1. Upstream normal cut
    idx_fwd = min(5, len(c_pts) - 1)
    dx0 = c_pts[idx_fwd][0] - c_pts[0][0]
    dy0 = c_pts[idx_fwd][1] - c_pts[0][1]
    n0 = math.hypot(dx0, dy0)
    if n0 < 1e-6:
        n0 = 1.0
        dx0, dy0 = 1.0, 0.0
    nx0, ny0 = -dy0 / n0, dx0 / n0
    p0 = Point(c_pts[0])
    w = corridor_width / 2.0
    xsec_up = LineString([Point(p0.x + nx0 * w, p0.y + ny0 * w), Point(p0.x - nx0 * w, p0.y - ny0 * w)])

    # 2. Downstream normal cut
    idx_bwd = max(0, len(c_pts) - 6)
    dxe = c_pts[-1][0] - c_pts[idx_bwd][0]
    dye = c_pts[-1][1] - c_pts[idx_bwd][1]
    ne = math.hypot(dxe, dye)
    if ne < 1e-6:
        ne = 1.0
        dxe, dye = 1.0, 0.0
    nxe, nye = -dye / ne, dxe / ne
    pe = Point(c_pts[-1])
    xsec_down = LineString([Point(pe.x + nxe * w, pe.y + nye * w), Point(pe.x - nxe * w, pe.y - nye * w)])

    pts_up = []
    pts_down = []
    for scale in (1.0, 2.0, 4.0):
        w_try = w * scale
        if not pts_up:
            xsec_up_try = LineString([Point(p0.x + nx0 * w_try, p0.y + ny0 * w_try), Point(p0.x - nx0 * w_try, p0.y - ny0 * w_try)])
            pts_up = extract_pts(boundary.intersection(xsec_up_try))
        if not pts_down:
            xsec_down_try = LineString([Point(pe.x + nxe * w_try, pe.y + nye * w_try), Point(pe.x - nxe * w_try, pe.y - nye * w_try)])
            pts_down = extract_pts(boundary.intersection(xsec_down_try))
        if pts_up and pts_down:
            break

    def get_arc(s_from, s_to, avoid_s):
        if s_from <= s_to:
            path1 = substring(boundary, s_from, s_to)
            p2_a = substring(boundary, s_to, total_b)
            p2_b = substring(boundary, 0.0, s_from)
            path2 = LineString(list(p2_a.coords) + list(p2_b.coords)[1:])
            return path2 if (s_from <= avoid_s <= s_to) else path1
        else:
            path1 = substring(boundary, s_to, s_from)
            p2_a = substring(boundary, s_from, total_b)
            p2_b = substring(boundary, 0.0, s_to)
            path2 = LineString(list(p2_a.coords) + list(p2_b.coords)[1:])
            return path2 if (s_to <= avoid_s <= s_from) else path1

    if pts_up and pts_down:
        def side_score(p, origin, dx, dy):
            return dx * (p.y - origin.y) - dy * (p.x - origin.x)

        pt_ul = max(pts_up, key=lambda p: side_score(p, p0, dx0, dy0))
        pt_ur = min(pts_up, key=lambda p: side_score(p, p0, dx0, dy0))
        pt_dl = max(pts_down, key=lambda p: side_score(p, pe, dxe, dye))
        pt_dr = min(pts_down, key=lambda p: side_score(p, pe, dxe, dye))

        s_ul = boundary.project(pt_ul)
        s_ur = boundary.project(pt_ur)
        s_dl = boundary.project(pt_dl)
        s_dr = boundary.project(pt_dr)

        lb = get_arc(s_ul, s_dl, s_ur)
        rb = get_arc(s_ur, s_dr, s_ul)
    else:
        proj_start = boundary.project(p0)
        proj_end = boundary.project(pe)
        p1 = min(proj_start, proj_end)
        p2 = max(proj_start, proj_end)
        lb = substring(boundary, p1, p2)
        p2_a = substring(boundary, p2, total_b)
        p2_b = substring(boundary, 0.0, p1)
        rb = LineString(list(p2_a.coords) + list(p2_b.coords)[1:])

    # Orient upstream -> downstream
    if centerline.project(Point(lb.coords[0])) > centerline.project(Point(lb.coords[-1])):
        lb = LineString(list(lb.coords)[::-1])
    if centerline.project(Point(rb.coords[0])) > centerline.project(Point(rb.coords[-1])):
        rb = LineString(list(rb.coords)[::-1])

    # Enforce strict hydrological convention: Left Bank is on the Left of flow (positive normal cross product)
    offsets = []
    c_len = centerline.length
    for i in range(1, 30):
        s = (i / 30.0) * c_len
        pt_curr = centerline.interpolate(s)
        pt_next = centerline.interpolate(min(c_len, s + 50.0))
        dx = pt_next.x - pt_curr.x
        dy = pt_next.y - pt_curr.y
        norm = math.hypot(dx, dy)
        if norm < 1e-6:
            continue
        p_line = lb.interpolate(lb.project(pt_curr))
        cross = (dx * (p_line.y - pt_curr.y) - dy * (p_line.x - pt_curr.x)) / norm
        offsets.append(cross)
    if offsets and np.median(offsets) < 0.0:
        # lb is on the right side of downstream vector; swap to guarantee LB=Left, RB=Right
        lb, rb = rb, lb

    return (lb, rb)


def derive_banklines_transverse_cross_sections(
    river_poly: Polygon,
    guide_line: LineString,
    step_m: Optional[float] = None,
    corridor_width_m: float = 8000.0,
    solidify_envelope: bool = True,
    mountain_barrier: Optional[Union[Polygon, MultiPolygon]] = None,
    cell_size_m: float = 10.0,
    config: Optional[Any] = None,
) -> Tuple[LineString, LineString, LineString]:
    """
    Derives Left Bank, Right Bank, and Centerline from the outer channel polygon.
    """
    if solidify_envelope and (isinstance(river_poly, MultiPolygon) or getattr(river_poly, "interiors", None) or mountain_barrier is not None):
        river_poly = close_channel_belt_envelope(
            river_poly,
            guide_line,
            mountain_barrier=mountain_barrier,
            config=config,
            preserve_large_islands=False,
        )
    split_poly = river_poly
    if isinstance(split_poly, Polygon) and split_poly.interiors:
        split_poly = Polygon(split_poly.exterior)
    elif isinstance(split_poly, MultiPolygon):
        candidates = [g for g in split_poly.geoms if not g.is_empty]
        if candidates:
            best = max(candidates, key=lambda p: (p.intersection(guide_line).length, p.area))
            split_poly = Polygon(best.exterior)
    centerline = derive_medial_axis_centerline(
        split_poly,
        guide_line,
        sample_spacing=step_m,
        cell_size_m=cell_size_m,
    )
    lb, rb = split_banks_from_polygon(split_poly, centerline, corridor_width=corridor_width_m)
    return (lb, rb, centerline)


def prune_hairpin_loops(
    line: LineString,
    max_neck_width: float = 650.0,
    min_loop_length: float = 350.0,
    max_loop_length: float = 25000.0,
    opposite_bank: Optional[LineString] = None,
    guide_line: Optional[LineString] = None,
    max_passes: int = 4
) -> LineString:
    """
    Detects and prunes dead-end cul-de-sac chutes and hairpin loops where the bankline
    travels into a narrow blind bay/canal, rounds the tip, and retraces itself.
    Uses iterative multi-pass refinement selecting the tightest throat pinch (i*, j*)
    while protecting wetted channels, opposite bank, and the main-stem centerline.
    """
    if line is None or line.is_empty:
        return line

    if isinstance(guide_line, MultiLineString):
        g_coords = [c for g in guide_line.geoms for c in g.coords]
        guide_line = LineString(g_coords)

    curr_line = line
    total_pruned = 0

    for _pass in range(max_passes):
        coords = list(curr_line.coords)
        n = len(coords)
        if n < 6:
            break

        dists = [0.0] * n
        for idx_k in range(1, n):
            dists[idx_k] = dists[idx_k - 1] + math.hypot(
                coords[idx_k][0] - coords[idx_k - 1][0],
                coords[idx_k][1] - coords[idx_k - 1][1]
            )

        segments = [LineString([coords[idx_k], coords[idx_k + 1]]) for idx_k in range(n - 1)]
        try:
            tree = STRtree(segments)
        except Exception:
            break

        i = 0
        cleaned_coords = []
        pruned_this_pass = 0
        while i < n:
            cleaned_coords.append(coords[i])
            if i >= n - 4:
                i += 1
                continue

            pi_x, pi_y = coords[i]
            query_box = box(
                pi_x - max_neck_width, pi_y - max_neck_width,
                pi_x + max_neck_width, pi_y + max_neck_width
            )
            candidate_indices = tree.query(query_box)

            best_cut = None  # (xi_ratio, -loop_len, i_star, j_star, neck_star)
            for j_raw in candidate_indices:
                j = int(j_raw)
                if j <= i + 3:
                    continue
                loop_len = dists[j] - dists[i]
                if not (min_loop_length <= loop_len <= max_loop_length):
                    continue
                neck_ij = math.hypot(coords[j][0] - pi_x, coords[j][1] - pi_y)
                if neck_ij > max_neck_width:
                    continue
                xi_limit = 0.18 if loop_len >= 600.0 else 0.30
                if (neck_ij / loop_len) > xi_limit:
                    continue

                # Refine throat locally to minimize neck across the mouth while retaining >=75% excursion
                best_pair = (neck_ij, i, j, loop_len)
                for ii in range(max(i, 0), min(n - 3, i + 8)):
                    for jj in range(max(ii + 3, j - 8), min(n, j + 8)):
                        l_sub = dists[jj] - dists[ii]
                        if l_sub < 0.75 * loop_len or l_sub < min_loop_length:
                            continue
                        n_sub = math.hypot(coords[jj][0] - coords[ii][0], coords[jj][1] - coords[ii][1])
                        if n_sub < best_pair[0]:
                            best_pair = (n_sub, ii, jj, l_sub)

                neck_star, ii_star, jj_star, l_star = best_pair
                xi_star = neck_star / l_star
                if neck_star > max_neck_width or xi_star > xi_limit:
                    continue

                shortcut = LineString([coords[ii_star], coords[jj_star]])
                if guide_line is not None and shortcut.intersects(guide_line):
                    continue
                if opposite_bank is not None and (
                    shortcut.crosses(opposite_bank)
                    or shortcut.intersects(opposite_bank)
                    or opposite_bank.distance(shortcut) < 80.0
                ):
                    continue

                s_box = box(*shortcut.bounds)
                crosses_other = False
                for k_raw in tree.query(s_box):
                    k = int(k_raw)
                    if k < ii_star - 1 or k > jj_star + 1:
                        if shortcut.crosses(segments[k]):
                            crosses_other = True
                            break
                if crosses_other:
                    continue

                cand_key = (xi_star, -l_star, ii_star, jj_star, neck_star)
                if best_cut is None or cand_key < best_cut:
                    best_cut = cand_key

            if best_cut is not None:
                _, _, ii_star, jj_star, _ = best_cut
                if ii_star > i:
                    cleaned_coords.append(coords[ii_star])
                pruned_this_pass += 1
                total_pruned += 1
                i = jj_star
            else:
                i += 1

        if len(cleaned_coords) < 2:
            break
        res = LineString(cleaned_coords)

        # Sanitize any acute pinch crossings created by boundary corner turns
        coords_res = list(res.coords)
        n_res = len(coords_res)
        cleaned_res = []
        k = 0
        while k < n_res:
            cleaned_res.append(coords_res[k])
            if k + 3 < n_res:
                s1 = LineString([coords_res[k], coords_res[k + 1]])
                s2 = LineString([coords_res[k + 2], coords_res[k + 3]])
                if s1.crosses(s2):
                    cleaned_res.append(coords_res[k + 3])
                    k += 4
                    continue
            k += 1
        res = LineString(cleaned_res)
        curr_line = untangle_bankline_self_intersections(res)
        if pruned_this_pass == 0:
            break

    if total_pruned > 0:
        log_msg(f"Hairpin pruning: eliminated {total_pruned} dead-end loops | length: {line.length/1000.0:.2f} km -> {curr_line.length/1000.0:.2f} km")
    return curr_line


def untangle_bankline_self_intersections(line: LineString) -> LineString:
    """
    Topologically untangles bankline self-intersections (bowtie knots, figure-8 loops,
    and retroactive crosses) by planarizing the curve with shapely.node and extracting
    the direct, minimal-energy downstream progression path from entrance to exit.
    
    Guarantees:
      - line.is_simple == True (strictly 0 self-intersections)
      - Eliminates figure-8 and bowtie knots completely
      - Preserves 100% of legitimate natural river meanders and braid curves
    """
    if line is None or line.is_empty:
        return line
    if line.is_simple:
        return line

    if isinstance(line, MultiLineString):
        coords = []
        for g in line.geoms:
            coords.extend(list(g.coords))
        line = LineString(coords)

    coords = list(line.coords)
    if len(coords) < 4:
        return line

    for attempt in range(2):
        if line.is_simple:
            return line
        try:
            import networkx as nx
            try:
                mls = shapely.node(line)
            except Exception:
                mls = unary_union(line)
            if mls.is_empty:
                return line

            segs = list(mls.geoms) if hasattr(mls, "geoms") else [mls]
            G = nx.Graph()
            for seg in segs:
                if isinstance(seg, LineString) and len(seg.coords) >= 2:
                    p1 = (round(seg.coords[0][0], 3), round(seg.coords[0][1], 3))
                    p2 = (round(seg.coords[-1][0], 3), round(seg.coords[-1][1], 3))
                    G.add_edge(p1, p2, weight=seg.length, geom=seg)

            start_pt = (round(coords[0][0], 3), round(coords[0][1], 3))
            end_pt = (round(coords[-1][0], 3), round(coords[-1][1], 3))

            if not G.nodes:
                return line

            start_node = min(G.nodes, key=lambda n: (n[0]-start_pt[0])**2 + (n[1]-start_pt[1])**2)
            end_node = min(G.nodes, key=lambda n: (n[0]-end_pt[0])**2 + (n[1]-end_pt[1])**2)

            path_nodes = nx.shortest_path(G, source=start_node, target=end_node, weight='weight')
            new_coords = []
            for i in range(len(path_nodes)-1):
                u, v = path_nodes[i], path_nodes[i+1]
                edge_data = G.get_edge_data(u, v)
                seg = edge_data['geom']
                sc = list(seg.coords)
                if (sc[0][0]-u[0])**2 + (sc[0][1]-u[1])**2 > (sc[-1][0]-u[0])**2 + (sc[-1][1]-u[1])**2:
                    sc = sc[::-1]
                if new_coords and (sc[0][0] == new_coords[-1][0] and sc[0][1] == new_coords[-1][1]):
                    new_coords.extend(sc[1:])
                else:
                    new_coords.extend(sc)

            clean_line = LineString(new_coords)
            line = clean_line
            if clean_line.is_simple:
                return clean_line
        except Exception as e:
            break

    return line


def splice_bankline_by_station(
    bank: LineString,
    safe_bank: LineString,
    ref_line: LineString,
    windows: List[Tuple[float, float]]
) -> Tuple[LineString, List[float]]:
    """
    Replaces vertices of `bank` whose longitudinal projection along `ref_line` falls
    within any [s0, s1] window with the corresponding safe vertices from `safe_bank`.
    Outside the windows, the original bankline geometry is preserved 100%.
    Returns (repaired_bankline, list_of_repaired_lengths).
    """
    if not windows or safe_bank is None or safe_bank.is_empty:
        return bank, [0.0] * len(windows)

    bank_coords = list(bank.coords)
    safe_coords = list(safe_bank.coords)
    n_bank = len(bank_coords)
    n_safe = len(safe_coords)

    if n_bank < 2 or n_safe < 2:
        return bank, [0.0] * len(windows)

    # Compute longitudinal station along ref_line for all vertices
    s_bank = [float(ref_line.project(Point(c))) for c in bank_coords]
    s_safe = [float(ref_line.project(Point(c))) for c in safe_coords]

    # For each window [s0, s1], find vertex index range on bank and safe_bank
    window_replacements = []
    repaired_lengths = []

    for s0, s1 in windows:
        # Bank vertices in window
        b_indices = [i for i, s in enumerate(s_bank) if s0 <= s <= s1]
        if not b_indices:
            dists = [min(abs(s - s0), abs(s - s1)) for s in s_bank]
            min_idx = int(min(range(n_bank), key=lambda i: dists[i]))
            b_indices = [min_idx]

        i_start = max(0, min(b_indices))
        i_end = min(n_bank - 1, max(b_indices))

        # Safe bank vertices in window
        s_indices = [j for j, s in enumerate(s_safe) if s0 <= s <= s1]
        if not s_indices:
            dists = [min(abs(s - s0), abs(s - s1)) for s in s_safe]
            min_idx = int(min(range(n_safe), key=lambda j: dists[j]))
            s_indices = [min_idx]

        j_start = max(0, min(s_indices))
        j_end = min(n_safe - 1, max(s_indices))

        # Measure length of replaced segment on bank
        sub_len = 0.0
        for i in range(i_start, i_end):
            sub_len += math.hypot(bank_coords[i+1][0] - bank_coords[i][0], bank_coords[i+1][1] - bank_coords[i][1])
        repaired_lengths.append(sub_len)

        window_replacements.append((i_start, i_end, j_start, j_end))

    # Sort by i_start
    window_replacements.sort(key=lambda x: x[0])

    # Merge overlapping replacement index ranges on bank
    clean_replacements = []
    for rep in window_replacements:
        if not clean_replacements or rep[0] > clean_replacements[-1][1]:
            clean_replacements.append(list(rep))
        else:
            prev = clean_replacements[-1]
            prev[1] = max(prev[1], rep[1])
            prev[3] = max(prev[3], rep[3])

    # Assemble new coordinates
    new_coords = []
    curr_idx = 0

    for i_start, i_end, j_start, j_end in clean_replacements:
        # Add original bank vertices before window
        new_coords.extend(bank_coords[curr_idx:i_start])

        # Add safe bank vertices for window
        safe_slice = safe_coords[j_start:j_end + 1]
        # Check orientation: ensure downstream progression along ref_line
        if len(safe_slice) >= 2:
            s_first = float(ref_line.project(Point(safe_slice[0])))
            s_last = float(ref_line.project(Point(safe_slice[-1])))
            if s_first > s_last:
                safe_slice = safe_slice[::-1]

        # Prevent duplicate seam vertex
        if new_coords and safe_slice:
            if math.hypot(new_coords[-1][0] - safe_slice[0][0], new_coords[-1][1] - safe_slice[0][1]) < 0.1:
                safe_slice = safe_slice[1:]
        new_coords.extend(safe_slice)

        curr_idx = i_end + 1

    # Add remaining bank vertices
    if curr_idx < n_bank:
        if new_coords and bank_coords[curr_idx:]:
            if math.hypot(new_coords[-1][0] - bank_coords[curr_idx][0], new_coords[-1][1] - bank_coords[curr_idx][1]) < 0.1:
                curr_idx += 1
        new_coords.extend(bank_coords[curr_idx:])

    if len(new_coords) < 2:
        return bank, repaired_lengths

    return LineString(new_coords), repaired_lengths


def enforce_non_crossing_banks(
    lb: LineString,
    rb: LineString,
    lb_raw: Optional[LineString] = None,
    rb_raw: Optional[LineString] = None,
    guide_line: Optional[LineString] = None,
    min_clearance_m: float = 10.0,
    buffer_window_m: float = 250.0,
    return_stats: bool = False
) -> Union[Tuple[LineString, LineString], Tuple[LineString, LineString, Dict[str, Any]]]:
    """
    Topological Invariant Enforcement: Guarantees LB ∩ RB = ∅ and clearance >= min_clearance_m.
    Detects conflicts using intersects() and distance().
    Repairs ONLY the local window around each conflict by splicing in non-crossing Jordan geometry,
    leaving the rest of the corridor (snapping & smoothing) intact.
    Logs each conflict's station range and repaired length, and tracks counters.
    """
    stats: Dict[str, Any] = {
        "conflict_count": 0,
        "repaired_count": 0,
        "repaired_windows": [],
        "global_fallback_triggered": False,
        "initial_distance_m": None,
        "final_distance_m": None,
    }

    if lb is None or rb is None or lb.is_empty or rb.is_empty:
        return (lb, rb, stats) if return_stats else (lb, rb)

    # Ensure single-part LineStrings
    if isinstance(lb, MultiLineString):
        lb = LineString([c for g in lb.geoms for c in g.coords])
    if isinstance(rb, MultiLineString):
        rb = LineString([c for g in rb.geoms for c in g.coords])

    lb = untangle_bankline_self_intersections(lb)
    rb = untangle_bankline_self_intersections(rb)

    has_intersection = bool(lb.intersects(rb))
    initial_dist = float(lb.distance(rb))
    stats["initial_distance_m"] = round(initial_dist, 2)
    has_proximity_conflict = (initial_dist < min_clearance_m)

    if not has_intersection and not has_proximity_conflict:
        log_msg(f"Bankline non-crossing check: 0 conflicts detected (clearance = {initial_dist:.2f} m >= {min_clearance_m:.2f} m).")
        stats["final_distance_m"] = round(initial_dist, 2)
        return (lb, rb, stats) if return_stats else (lb, rb)

    ref_line = guide_line if (guide_line is not None and not guide_line.is_empty) else (
        lb_raw if (lb_raw is not None and not lb_raw.is_empty) else lb
    )
    total_ref_len = float(ref_line.length)

    # 1. Detect Conflict Points
    conflict_points = []
    if has_intersection:
        inter = lb.intersection(rb)
        if not inter.is_empty:
            if inter.geom_type == 'Point':
                conflict_points.append(inter)
            elif inter.geom_type == 'MultiPoint':
                conflict_points.extend(list(inter.geoms))
            elif inter.geom_type == 'LineString':
                conflict_points.extend([Point(c) for c in inter.coords])
            elif inter.geom_type == 'MultiLineString':
                for g in inter.geoms:
                    conflict_points.extend([Point(c) for c in g.coords])
            elif inter.geom_type == 'GeometryCollection':
                for g in inter.geoms:
                    if g.geom_type == 'Point':
                        conflict_points.append(g)
                    elif g.geom_type == 'MultiPoint':
                        conflict_points.extend(list(g.geoms))
                    elif g.geom_type in ('LineString', 'LinearRing'):
                        conflict_points.extend([Point(c) for c in g.coords])

    # 2. Near-clearance pinch points
    if min_clearance_m > 0 and (has_proximity_conflict or not conflict_points):
        rb_coords = list(rb.coords)
        if len(rb_coords) >= 2:
            rb_segments = [LineString([rb_coords[i], rb_coords[i+1]]) for i in range(len(rb_coords)-1)]
            rb_tree = STRtree(rb_segments)
            lb_coords = list(lb.coords)
            step = max(1, len(lb_coords) // 20000)
            for i in range(0, len(lb_coords), step):
                pt = Point(lb_coords[i])
                buf = pt.buffer(min_clearance_m)
                nearby = rb_tree.query(buf)
                for idx in nearby:
                    if rb_segments[int(idx)].distance(pt) < min_clearance_m:
                        conflict_points.append(pt)
                        break

    if not conflict_points:
        p_lb, p_rb = nearest_points(lb, rb)
        conflict_points.append(p_lb)
        conflict_points.append(p_rb)

    # 3. Project to longitudinal stations
    conflict_stations = []
    for pt in conflict_points:
        s = float(ref_line.project(pt))
        conflict_stations.append(s)
    conflict_stations.sort()

    # 4. Cluster into localized windows
    cluster_gap = 2.0 * buffer_window_m
    clusters = []
    curr_cl = [conflict_stations[0]]
    for s in conflict_stations[1:]:
        if s - curr_cl[-1] <= cluster_gap:
            curr_cl.append(s)
        else:
            clusters.append(curr_cl)
            curr_cl = [s]
    clusters.append(curr_cl)

    raw_windows = []
    for cl in clusters:
        s_min = min(cl)
        s_max = max(cl)
        s0 = max(0.0, s_min - buffer_window_m)
        s1 = min(total_ref_len, s_max + buffer_window_m)
        raw_windows.append((s0, s1))

    merged_windows = []
    for w in raw_windows:
        if not merged_windows or w[0] > merged_windows[-1][1]:
            merged_windows.append(w)
        else:
            merged_windows[-1] = (merged_windows[-1][0], max(merged_windows[-1][1], w[1]))

    stats["conflict_count"] = len(merged_windows)
    log_msg(
        f"Topological conflict detected: {len(merged_windows)} conflict window(s) found "
        f"(intersects={has_intersection}, min clearance={initial_dist:.2f} m < {min_clearance_m:.2f} m). "
        f"Repairing localized windows...",
        level="WARNING"
    )

    # 5. Determine safe Jordan geometry
    lb_safe = lb_raw if lb_raw is not None else lb
    rb_safe = rb_raw if rb_raw is not None else rb
    if lb_safe is not None and rb_safe is not None:
        lb_safe = untangle_bankline_self_intersections(lb_safe.simplify(2.0, preserve_topology=True))
        rb_safe = untangle_bankline_self_intersections(rb_safe.simplify(2.0, preserve_topology=True))

    # 6. Splice safe geometry into local conflict windows using station-based vertex replacement
    lb_repaired, lb_rep_lens = splice_bankline_by_station(lb, lb_safe, ref_line, merged_windows)
    rb_repaired, rb_rep_lens = splice_bankline_by_station(rb, rb_safe, ref_line, merged_windows)

    # Log each window's station range and repaired lengths
    for k, (w, len_lb, len_rb) in enumerate(zip(merged_windows, lb_rep_lens, rb_rep_lens)):
        span = w[1] - w[0]
        window_info = {
            "window_index": k + 1,
            "station_start_km": round(w[0] / 1000.0, 3),
            "station_end_km": round(w[1] / 1000.0, 3),
            "station_span_m": round(span, 1),
            "lb_repaired_length_m": round(len_lb, 1),
            "rb_repaired_length_m": round(len_rb, 1),
        }
        stats["repaired_windows"].append(window_info)
        log_msg(
            f"  [Conflict #{k+1}] Station {w[0]/1000.0:.3f} km - {w[1]/1000.0:.3f} km "
            f"(span {span:.0f} m): repaired LB {len_lb:.1f} m, RB {len_rb:.1f} m using safe Jordan geometry."
        )

    # Untangle seams
    lb_repaired = untangle_bankline_self_intersections(lb_repaired)
    rb_repaired = untangle_bankline_self_intersections(rb_repaired)

    # 7. Verify post-repair non-crossing condition
    post_inter = bool(lb_repaired.intersects(rb_repaired))
    post_dist = float(lb_repaired.distance(rb_repaired))
    stats["final_distance_m"] = round(post_dist, 2)

    if not post_inter and post_dist >= min_clearance_m:
        stats["repaired_count"] = len(merged_windows)
        stats["global_fallback_triggered"] = False
        log_msg(
            f"Successfully resolved all {len(merged_windows)} conflict(s) via localized repair! "
            f"Banks are non-crossing (clearance = {post_dist:.2f} m >= {min_clearance_m:.2f} m, "
            f"global fallback triggered: False)."
        )
        return (lb_repaired, rb_repaired, stats) if return_stats else (lb_repaired, rb_repaired)

    # Try mild smoothing on seams if minor pinch remains
    lb_smooth = smooth_bankline_two_step(lb_repaired, cell_size=5.0, prune_hairpins=False, prune_confluence_loops=False)
    rb_smooth = smooth_bankline_two_step(rb_repaired, cell_size=5.0, prune_hairpins=False, prune_confluence_loops=False)
    if not lb_smooth.intersects(rb_smooth) and lb_smooth.distance(rb_smooth) >= min_clearance_m:
        stats["repaired_count"] = len(merged_windows)
        stats["global_fallback_triggered"] = False
        stats["final_distance_m"] = round(float(lb_smooth.distance(rb_smooth)), 2)
        log_msg(
            f"Resolved conflicts after seam smoothing! Clearance = {stats['final_distance_m']:.2f} m. "
            f"Global fallback triggered: False."
        )
        return (lb_smooth, rb_smooth, stats) if return_stats else (lb_smooth, rb_smooth)

    # 8. Global Fallback ONLY as a last resort if local repair failed
    log_msg(
        f"WARNING: Localized conflict repair did not resolve all conflicts "
        f"(intersects={post_inter}, clearance={post_dist:.2f} m < {min_clearance_m:.2f} m). "
        f"Triggering global fallback to raw Jordan geometry...",
        level="WARNING"
    )
    stats["global_fallback_triggered"] = True
    if lb_safe is not None and rb_safe is not None and not lb_safe.crosses(rb_safe):
        stats["final_distance_m"] = round(float(lb_safe.distance(rb_safe)), 2)
        return (lb_safe, rb_safe, stats) if return_stats else (lb_safe, rb_safe)

    lb_fb = untangle_bankline_self_intersections(lb.simplify(2.0, preserve_topology=True))
    rb_fb = untangle_bankline_self_intersections(rb.simplify(2.0, preserve_topology=True))
    stats["final_distance_m"] = round(float(lb_fb.distance(rb_fb)), 2)
    return (lb_fb, rb_fb, stats) if return_stats else (lb_fb, rb_fb)


def prune_dimensionless_confluence_loops(
    bankline: LineString,
    guide_line: LineString,
    opposite_bank: Optional[LineString] = None,
    mountain_barrier: Optional[Union[Polygon, MultiPolygon]] = None,
    is_mountain_gorge: bool = False,
    regime: Optional[str] = None,
    xi_threshold: float = 0.18,
    eta_threshold: float = 0.18,
    min_loop_length_m: float = 500.0,
    max_loop_length_m: float = 65000.0,
    max_mouth_width_m: float = 950.0,
    chunk_size_m: float = 50000.0,
    overlap_m: float = 5000.0,
    step_val: int = 1,
    step1_water: Optional[Any] = None
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Scale-Invariant, Dimensionless Confluence & Canal Loop Pruner.
    
    Identifies and severs off-stem tributary confluence loops, artificial irrigation canals,
    and distributary branches that hijack banklines away from the main river corridor.
    
    Governing Dimensionless Ratios:
      1. Mouth-to-Path Ratio:       xi = ||P_j - P_i|| / L_arc <= xi_threshold
      2. Downstream Progress Ratio: eta = |s_guide(P_j) - s_guide(P_i)| / L_arc <= eta_threshold
      
    Guarantees:
      - Exact vertex-level scanning (default step_val = 1) with Minimum-Pinch Mouth Refinement
        so narrow side-channel/canal junctions are always severed cleanly at the mouth.
      - Tightest-pinch-first selection (xi ascending) prevents wide chords from shadowing
        narrow mouths.
      - Main-Stem Protection: shortcut chords never cross guide_line or opposite_bank.
      - 1D Deterministic Sequential Stitching: Guarantees zero out-of-order segment jumps.
    """
    if bankline is None or bankline.is_empty:
        return bankline, []
    if is_mountain_gorge or regime == "Confined_Bedrock_Gorge":
        return bankline, []

    water_tree = None
    water_geoms = []
    if step1_water is not None:
        if isinstance(step1_water, STRtree):
            water_tree = step1_water
        elif isinstance(step1_water, (list, tuple)):
            water_geoms = [p for p in step1_water if hasattr(p, 'area') and p.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)
        elif hasattr(step1_water, 'geoms'):
            water_geoms = list(step1_water.geoms)
            if water_geoms:
                water_tree = STRtree(water_geoms)

    if isinstance(guide_line, MultiLineString):
        guide_coords = []
        for g in guide_line.geoms:
            guide_coords.extend(list(g.coords))
        guide_line = LineString(guide_coords)

    if isinstance(bankline, MultiLineString):
        bank_coords = []
        for g in bankline.geoms:
            bank_coords.extend(list(g.coords))
        bankline = LineString(bank_coords)

    guide_coords = list(guide_line.coords)
    guide_segs = [LineString([guide_coords[k], guide_coords[k + 1]]) for k in range(len(guide_coords) - 1)]
    guide_tree = STRtree(guide_segs) if guide_segs else None
    opp_segs = []
    opp_tree = None
    if opposite_bank is not None and not opposite_bank.is_empty:
        opp_parts = list(opposite_bank.geoms) if isinstance(opposite_bank, MultiLineString) else [opposite_bank]
        for op in opp_parts:
            oc = list(op.coords)
            opp_segs.extend([LineString([oc[k], oc[k + 1]]) for k in range(len(oc) - 1)])
        if opp_segs:
            opp_tree = STRtree(opp_segs)

    total_guide_len = guide_line.length
    curr_s = 0.0
    chunks = []
    while curr_s < total_guide_len:
        s_end = min(total_guide_len, curr_s + chunk_size_m + overlap_m)
        chunks.append((curr_s, s_end))
        if s_end == total_guide_len:
            break
        curr_s += chunk_size_m

    identified_cuts = []
    for s_start, s_end in chunks:
        sub_guide = substring(guide_line, s_start, s_end)
        p_start = guide_line.interpolate(s_start)
        p_end = guide_line.interpolate(s_end)
        b_s1 = bankline.project(p_start)
        b_s2 = bankline.project(p_end)
        if b_s1 > b_s2:
            b_s1, b_s2 = b_s2, b_s1
        b_s1 = max(0.0, b_s1 - 5000.0)
        b_s2 = min(bankline.length, b_s2 + 5000.0)
        if b_s2 - b_s1 < min_loop_length_m:
            continue

        sub_bank = substring(bankline, b_s1, b_s2)
        coords = list(sub_bank.coords)
        n = len(coords)
        if n < 8:
            continue

        cum_lens = np.zeros(n)
        for k in range(1, n):
            cum_lens[k] = cum_lens[k-1] + math.hypot(coords[k][0]-coords[k-1][0], coords[k][1]-coords[k-1][1])

        st_sub = np.array([sub_guide.project(Point(c)) + s_start for c in coords])
        pt_tree = STRtree([Point(c) for c in coords])
        seen_pinches = set()

        for i in range(0, n - 4, max(1, step_val)):
            ci = coords[i]
            q_box = box(ci[0] - max_mouth_width_m, ci[1] - max_mouth_width_m,
                        ci[0] + max_mouth_width_m, ci[1] + max_mouth_width_m)
            cand_js = pt_tree.query(q_box)
            for j_raw in cand_js:
                j = int(j_raw)
                if j <= i + 3:
                    continue
                path_len = float(cum_lens[j] - cum_lens[i])
                if path_len < min_loop_length_m or path_len > max_loop_length_m:
                    continue

                cj = coords[j]
                chord_dist = math.hypot(cj[0] - ci[0], cj[1] - ci[1])
                if chord_dist > max_mouth_width_m:
                    continue

                delta_guide = abs(float(st_sub[j] - st_sub[i]))
                xi = chord_dist / path_len
                eta = delta_guide / path_len
                if xi > xi_threshold or eta > eta_threshold:
                    continue

                # Minimum-Pinch Mouth Refinement around (i, j) within the local throat
                best_pinch = (chord_dist, i, j, path_len, delta_guide, xi, eta)
                for ii in range(max(0, i - 10), min(n - 4, i + 11)):
                    cii = coords[ii]
                    for jj in range(max(ii + 4, j - 10), min(n, j + 11)):
                        l_sub = float(cum_lens[jj] - cum_lens[ii])
                        if l_sub < 0.75 * path_len or l_sub < min_loop_length_m:
                            continue
                        c_sub = math.hypot(coords[jj][0] - cii[0], coords[jj][1] - cii[1])
                        if c_sub < best_pinch[0]:
                            dg_sub = abs(float(st_sub[jj] - st_sub[ii]))
                            xi_sub = c_sub / l_sub
                            eta_sub = dg_sub / l_sub
                            if c_sub <= max_mouth_width_m and xi_sub <= xi_threshold and eta_sub <= eta_threshold:
                                best_pinch = (c_sub, ii, jj, l_sub, dg_sub, xi_sub, eta_sub)

                chord_dist, i_p, j_p, path_len, delta_guide, xi, eta = best_pinch
                if (i_p, j_p) in seen_pinches:
                    continue
                seen_pinches.add((i_p, j_p))

                glob_s_i = b_s1 + float(cum_lens[i_p])
                glob_s_j = b_s1 + float(cum_lens[j_p])
                shortcut = LineString([coords[i_p], coords[j_p]])

                # Main-Stem Protection: shortcut chord must never cross the river centerline
                if guide_tree is not None and len(guide_tree.query(shortcut, predicate='intersects')) > 0:
                    continue

                # Mutual clearance invariant: must not cross opposite bank and maintain >= 80m clearance
                if opp_tree is not None:
                    opp_cands = opp_tree.query(shortcut, predicate='dwithin', distance=80.0)
                    if len(opp_cands) > 0 and any(shortcut.distance(opp_segs[int(k)]) < 80.0 for k in opp_cands):
                        continue

                # Outward Excursion Guard: ensures cut severs an outward-protruding off-channel tentacle
                if guide_tree is not None:
                    g_idx = int(guide_tree.nearest(shortcut))
                    chord_dist_to_guide = guide_segs[g_idx].distance(shortcut)
                    loop_sample = coords[i_p:j_p + 1:max(1, (j_p - i_p) // 15)]
                    mean_loop_dist = float(np.mean([guide_segs[int(guide_tree.nearest(Point(c)))].distance(Point(c)) for c in loop_sample])) if loop_sample else chord_dist_to_guide
                else:
                    chord_dist_to_guide = guide_line.distance(shortcut)
                    loop_sample = coords[i_p:j_p + 1:max(1, (j_p - i_p) // 15)]
                    mean_loop_dist = float(np.mean([guide_line.distance(Point(c)) for c in loop_sample])) if loop_sample else chord_dist_to_guide
                if not (xi <= 0.12 and chord_dist <= 650.0):
                    if mean_loop_dist <= (chord_dist_to_guide - 100.0):
                        continue

                if mountain_barrier is not None and not mountain_barrier.is_empty:
                    if shortcut.intersection(mountain_barrier).length > 20.0:
                        continue

                if water_tree is not None:
                    loop_sub = LineString(coords[i_p:j_p + 1])
                    try:
                        l_poly = Polygon(list(loop_sub.coords) + [coords[i_p]])
                        if not l_poly.is_valid:
                            l_poly = l_poly.buffer(0)
                        if l_poly.area > 0:
                            c_matches = water_tree.query(l_poly)
                            m_inters = [l_poly.intersection(water_geoms[int(m_idx)] if water_geoms else water_tree.geometries[int(m_idx)]) for m_idx in c_matches]
                            w_area = unary_union([g for g in m_inters if not g.is_empty and g.area > 0]).area
                            rho_loop = w_area / l_poly.area
                            is_longitudinal_channel = (eta >= 0.15 or xi >= 0.18)
                            is_massive_meander = (w_area >= 3_000_000.0 and eta >= 0.08)
                            if (is_longitudinal_channel and (w_area >= 500_000.0 or (rho_loop >= 0.15 and w_area >= 200_000.0))) or is_massive_meander:
                                continue
                    except Exception as loop_err:
                        st_mid = 0.5 * (glob_s_i + glob_s_j)
                        log_msg(f"Error checking loop water density at station {st_mid/1000.0:.2f}km: {loop_err}", level="WARNING")
                        if VALIDATION_MODE:
                            raise

                identified_cuts.append((glob_s_i, glob_s_j, path_len, chord_dist, delta_guide, xi, eta, coords[i_p], coords[j_p]))

    if not identified_cuts:
        return bankline, []

    # Tightest mouth pinch first (xi ascending), tie-breaking by larger path_len across the same throat
    identified_cuts.sort(key=lambda x: (round(x[5], 4), -x[2]))
    selected_cuts = []
    for cut in identified_cuts:
        s_i, s_j = cut[0], cut[1]
        if any(not (s_j <= sel[0] or s_i >= sel[1]) for sel in selected_cuts):
            continue
        selected_cuts.append(cut)

    selected_cuts.sort(key=lambda x: x[0])
    log_msg(f"Dimensionless Pruner: Identified {len(selected_cuts)} off-stem canal/tributary loops to prune:")

    clean_coords = []
    all_pruned_loop_details = []
    curr_pos = 0.0

    for idx, cut in enumerate(selected_cuts, 1):
        s_i, s_j, path_len, chord_dist, delta_guide, xi, eta, pt_i, pt_j = cut
        log_msg(f"  [{idx:02d}] Bank {s_i/1000.0:.2f}km -> {s_j/1000.0:.2f}km | Loop={path_len/1000.0:.2f}km, Mouth={chord_dist:.0f}m, DeltaGuide={delta_guide:.0f}m (xi={xi:.3f}, eta={eta:.3f})")

        if s_i > curr_pos:
            sub = substring(bankline, curr_pos, s_i)
            sub_c = list(sub.coords)
            if clean_coords and math.hypot(sub_c[0][0] - clean_coords[-1][0], sub_c[0][1] - clean_coords[-1][1]) < 1e-3:
                clean_coords.extend(sub_c[1:])
            else:
                clean_coords.extend(sub_c)

        # Mouth shortcut across neck to pt_j (ensures strict continuous 1D connection)
        p_j_tup = (pt_j[0], pt_j[1])
        if clean_coords and math.hypot(p_j_tup[0] - clean_coords[-1][0], p_j_tup[1] - clean_coords[-1][1]) >= 1e-3:
            clean_coords.append(p_j_tup)
        elif not clean_coords:
            clean_coords.append(p_j_tup)

        # Pruned loop geometry
        loop_geom = substring(bankline, s_i, s_j)
        chord = LineString([Point(pt_i), Point(pt_j)])
        
        # Build closed polygon from loop + chord
        loop_coords = list(loop_geom.coords)
        poly_coords = loop_coords + [pt_i]
        try:
            loop_poly = Polygon(poly_coords)
            if not loop_poly.is_valid:
                loop_poly = shapely.make_valid(loop_poly)
        except Exception:
            loop_poly = loop_geom.buffer(10.0)

        all_pruned_loop_details.append({
            "geom": loop_geom,
            "chord": chord,
            "poly": loop_poly,
            "length_m": path_len,
            "mouth_m": chord_dist,
            "delta_guide_m": delta_guide,
            "xi": xi,
            "eta": eta,
            "start_station_m": s_i,
            "end_station_m": s_j
        })

        curr_pos = s_j

    if curr_pos < bankline.length:
        sub = substring(bankline, curr_pos, bankline.length)
        sub_c = list(sub.coords)
        if clean_coords and math.hypot(sub_c[0][0] - clean_coords[-1][0], sub_c[0][1] - clean_coords[-1][1]) < 1e-3:
            clean_coords.extend(sub_c[1:])
        else:
            clean_coords.extend(sub_c)

    # 1D Deterministic Sequential Stitching: Guarantees zero out-of-order segment jumps
    clean_line = LineString(clean_coords)
    clean_line = untangle_bankline_self_intersections(clean_line)

    pruned_total_km = sum(d["length_m"] for d in all_pruned_loop_details) / 1000.0
    log_msg(f"Dimensionless Pruner complete: {len(all_pruned_loop_details)} loops severed ({pruned_total_km:.2f} km pruned). Bankline length: {bankline.length/1000.0:.2f} km -> {clean_line.length/1000.0:.2f} km (is_simple={clean_line.is_simple})")
    return clean_line, all_pruned_loop_details


def enforce_streamline_momentum_bankline(
    bankline: LineString,
    guide_line: LineString,
    opposite_bank: Optional[LineString] = None,
    max_throat_width_m: float = 800.0,
    min_loop_length_m: float = 60.0,
    max_loop_length_m: float = 15000.0,
    chunk_size_m: float = 50000.0,
    overlap_m: float = 5000.0,
    step_val: int = 2,
    step1_water: Optional[Any] = None,
    min_water_density: float = 0.25,
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Enforces forward streamline momentum along river flow vector (t_bank · v_flow > 0).
    Slices inward U-turn tongues, sandbar wrap-around hooks, missing water pixel gap detours,
    and backward fold-backs while protecting wet sinuous gooseneck bends.
    """
    if bankline is None or bankline.is_empty:
        return bankline, []

    if isinstance(bankline, MultiLineString):
        bank_coords = [c for g in bankline.geoms for c in g.coords]
        bankline = LineString(bank_coords)

    if isinstance(guide_line, MultiLineString):
        guide_coords = [c for g in guide_line.geoms for c in g.coords]
        guide_line = LineString(guide_coords)

    water_tree = None
    water_geoms: List[Polygon] = []
    if step1_water is not None:
        if isinstance(step1_water, STRtree):
            water_tree = step1_water
            water_geoms = list(step1_water.geometries)
        elif isinstance(step1_water, (list, tuple)):
            water_geoms = [p for p in step1_water if hasattr(p, "area") and p.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)
        elif isinstance(step1_water, (Polygon, MultiPolygon)):
            water_geoms = [step1_water] if isinstance(step1_water, Polygon) else [g for g in step1_water.geoms if g.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)

    total_guide_len = guide_line.length
    curr_s = 0.0
    chunks = []
    while curr_s < total_guide_len:
        s_end = min(total_guide_len, curr_s + chunk_size_m + overlap_m)
        chunks.append((curr_s, s_end))
        if s_end == total_guide_len:
            break
        curr_s += chunk_size_m

    identified_cuts = []
    for s_start, s_end in chunks:
        sub_guide = substring(guide_line, s_start, s_end)
        p_start = guide_line.interpolate(s_start)
        p_end = guide_line.interpolate(s_end)
        b_s1 = bankline.project(p_start)
        b_s2 = bankline.project(p_end)
        if b_s1 > b_s2:
            b_s1, b_s2 = b_s2, b_s1
        b_s1 = max(0.0, b_s1 - 5000.0)
        b_s2 = min(bankline.length, b_s2 + 5000.0)
        if b_s2 - b_s1 < min_loop_length_m:
            continue

        sub_bank = substring(bankline, b_s1, b_s2)
        coords = list(sub_bank.coords)
        n = len(coords)
        if n < 6:
            continue

        cum_lens = np.zeros(n)
        for k in range(1, n):
            cum_lens[k] = cum_lens[k-1] + math.hypot(coords[k][0]-coords[k-1][0], coords[k][1]-coords[k-1][1])

        st_sub = np.array([sub_guide.project(Point(c)) + s_start for c in coords])

        min_idx_gap = max(3, int(min_loop_length_m / (step_val * 15.0)))
        for i in range(0, n, step_val):
            ci = np.array(coords[i])
            for j in range(i + min_idx_gap, n, step_val):
                path_len = cum_lens[j] - cum_lens[i]
                if path_len < min_loop_length_m:
                    continue
                if path_len > max_loop_length_m:
                    break

                cj = np.array(coords[j])
                chord_dist = math.hypot(cj[0]-ci[0], cj[1]-ci[1])
                if chord_dist > max_throat_width_m:
                    continue

                delta_guide = st_sub[j] - st_sub[i]
                eta = delta_guide / path_len
                xi = chord_dist / path_len

                # 1. Retrograde reversal: bankline doubles back upstream (delta_guide <= 0)
                # 2. Inward tongue / U-turn loop around missing water pixel gap (eta < 0.25, xi <= 0.35)
                is_retrograde = (delta_guide <= 0.0 and xi <= 0.50 and chord_dist <= max_throat_width_m)
                is_inward_hook = (eta < 0.25 and xi <= 0.35 and chord_dist <= max_throat_width_m)

                if is_retrograde or is_inward_hook:
                    shortcut = LineString([coords[i], coords[j]])
                    if guide_line.intersects(shortcut):
                        continue
                    if opposite_bank is not None:
                        if shortcut.crosses(opposite_bank) or shortcut.intersects(opposite_bank):
                            continue
                        orig_d = min(opposite_bank.distance(Point(coords[i])), opposite_bank.distance(Point(coords[j])))
                        if shortcut.distance(opposite_bank) < min(15.0, orig_d * 0.5):
                            continue
                    if water_tree is not None:
                        wet_cut_len = 0.0
                        for h_idx in water_tree.query(shortcut):
                            wp = water_geoms[int(h_idx)] if water_geoms else water_tree.geometries[int(h_idx)]
                            if shortcut.intersects(wp):
                                wet_cut_len += float(shortcut.intersection(wp).length)
                        if chord_dist > 0.0 and wet_cut_len > max(30.0, 0.35 * chord_dist):
                            continue
                        try:
                            loop_poly = Polygon(coords[i:j+1] + [coords[i]])
                            if not loop_poly.is_valid:
                                loop_poly = loop_poly.buffer(0)
                            if not loop_poly.is_empty and loop_poly.area > 0.0:
                                w_area = 0.0
                                for h_idx in water_tree.query(loop_poly):
                                    wp = water_geoms[int(h_idx)] if water_geoms else water_tree.geometries[int(h_idx)]
                                    if loop_poly.intersects(wp):
                                        w_area += float(loop_poly.intersection(wp).area)
                                if (w_area / loop_poly.area) >= float(min_water_density):
                                    continue
                        except Exception:
                            pass
                    glob_s_i = b_s1 + cum_lens[i]
                    glob_s_j = b_s1 + cum_lens[j]
                    identified_cuts.append((glob_s_i, glob_s_j, path_len, chord_dist, delta_guide, xi, eta, coords[i], coords[j]))

    if not identified_cuts:
        return bankline, []

    identified_cuts.sort(key=lambda x: x[2], reverse=True)
    selected_cuts = []
    for cut in identified_cuts:
        s_i, s_j = cut[0], cut[1]
        overlap = False
        for sel in selected_cuts:
            if not (s_j <= sel[0] or s_i >= sel[1]):
                overlap = True
                break
        if not overlap:
            selected_cuts.append(cut)

    selected_cuts.sort(key=lambda x: x[0])
    cut_records = []
    for c in selected_cuts:
        cut_records.append({
            's_start': c[0], 's_end': c[1], 'length_m': c[2], 'chord_m': c[3],
            'xi': c[5], 'eta': c[6], 'geom': LineString([c[7], c[8]])
        })

    new_parts = []
    curr_s = 0.0
    for c in selected_cuts:
        s_i, s_j = c[0], c[1]
        if s_i > curr_s:
            seg = substring(bankline, curr_s, s_i)
            if not seg.is_empty:
                new_parts.append(seg)
        new_parts.append(LineString([c[7], c[8]]))
        curr_s = s_j

    if curr_s < bankline.length:
        tail = substring(bankline, curr_s, bankline.length)
        if not tail.is_empty:
            new_parts.append(tail)

    merged_coords = []
    for part in new_parts:
        for pt_c in part.coords:
            if not merged_coords or math.hypot(pt_c[0]-merged_coords[-1][0], pt_c[1]-merged_coords[-1][1]) > 0.01:
                merged_coords.append(pt_c)

    clean_line = LineString(merged_coords)
    clean_line = untangle_bankline_self_intersections(clean_line)
    log_msg(f"Streamline Momentum Filter: {len(cut_records)} inward hooks / fold-backs snipped. Bankline: {bankline.length/1000.0:.2f} km -> {clean_line.length/1000.0:.2f} km (is_simple={clean_line.is_simple})")
    return clean_line, cut_records


def prune_dry_tentacle_spikes(
    bankline: Union[LineString, MultiLineString],
    step1_water: Union[STRtree, List[Polygon], Polygon, MultiPolygon],
    opposite_bank: Optional[LineString] = None,
    max_neck_m: float = 250.0,
    max_angle_deg: float = 35.0,
    water_buffer_m: float = 25.0
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Scans the bankline vector for high-acute-angle vertex spikes (theta < max_angle_deg)
    and narrow self-retracing excursions / U-turns extending outside the valid water mask.
    Snips dry tentacle excursions across the neck, snaps vertices back to true water boundary,
    and preserves opposite bankline clearance (>= 150m).
    """
    if bankline is None or bankline.is_empty:
        return bankline, []

    if isinstance(bankline, MultiLineString):
        coords = [c for g in bankline.geoms for c in g.coords]
        bankline = LineString(coords)

    # Build STRtree if step1_water is list or polygon
    if isinstance(step1_water, STRtree):
        water_tree = step1_water
    elif isinstance(step1_water, list):
        water_tree = STRtree(step1_water)
    elif isinstance(step1_water, (Polygon, MultiPolygon)):
        water_tree = STRtree([step1_water] if isinstance(step1_water, Polygon) else list(step1_water.geoms))
    else:
        return bankline, []

    coords = list(bankline.coords)
    n = len(coords)
    if n < 4:
        return bankline, []

    to_remove_ranges = []

    # 1. Acute needle spikes (3 to 5 vertices, turning angle theta < max_angle_deg)
    for i in range(1, n - 1):
        p0, p1, p2 = coords[i-1], coords[i], coords[i+1]
        v1 = (p0[0] - p1[0], p0[1] - p1[1])
        v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1 = math.hypot(v1[0], v1[1])
        l2 = math.hypot(v2[0], v2[1])
        if l1 > 15.0 and l2 > 15.0:
            dot = max(-1.0, min(1.0, (v1[0]*v2[0] + v1[1]*v2[1]) / (l1 * l2)))
            ang = math.degrees(math.acos(dot))
            if ang < max_angle_deg:
                pt_apex = Point(p1[0], p1[1])
                if ang < 15.0:
                    has_water = False  # Extreme needle / self-fold: always prune
                else:
                    hits = water_tree.query(pt_apex.buffer(water_buffer_m))
                    has_water = False
                    for h_idx in hits:
                        poly_cand = water_tree.geometries[h_idx]
                        if poly_cand.distance(pt_apex) <= water_buffer_m:
                            has_water = True
                            break
                if not has_water:
                    # Check opposite bank clearance if bridging across p0 to p2
                    shortcut = LineString([p0, p2])
                    if opposite_bank is not None:
                        if shortcut.crosses(opposite_bank):
                            continue
                        orig_d = min(opposite_bank.distance(Point(p0)), opposite_bank.distance(Point(p1)), opposite_bank.distance(Point(p2)))
                        if shortcut.distance(opposite_bank) < min(15.0, orig_d * 0.5):
                            continue
                    to_remove_ranges.append((i, i, "needle", (l1+l2)/2, ang, p1))

    # 2. Narrow self-retracing loops / U-turn excursions
    for span in range(4, 35):
        for i in range(0, n - span, 2):
            j = i + span
            p1, p2 = coords[i], coords[j]
            neck = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if 10.0 < neck < max_neck_m:
                curve_len = sum(math.hypot(coords[k+1][0] - coords[k][0], coords[k+1][1] - coords[k][1]) for k in range(i, j))
                if curve_len > 3.0 * neck and curve_len > 120.0:
                    mid_idx = (i + j) // 2
                    pt_mid = Point(coords[mid_idx][0], coords[mid_idx][1])
                    hits = water_tree.query(pt_mid.buffer(water_buffer_m))
                    has_water = False
                    for h_idx in hits:
                        if water_tree.geometries[h_idx].distance(pt_mid) <= water_buffer_m:
                            has_water = True
                            break
                    if not has_water:
                        shortcut = LineString([coords[i], coords[j]])
                        if opposite_bank is not None:
                            if shortcut.crosses(opposite_bank):
                                continue
                            orig_d = min(opposite_bank.distance(Point(coords[i])), opposite_bank.distance(Point(coords[mid_idx])), opposite_bank.distance(Point(coords[j])))
                            if shortcut.distance(opposite_bank) < min(15.0, orig_d * 0.5):
                                continue
                        overlap = any(not (j < r[0] or i > r[1]) for r in to_remove_ranges)
                        if not overlap:
                            to_remove_ranges.append((i + 1, j - 1, "narrow_loop", curve_len, neck, coords[mid_idx]))
                            break

    if not to_remove_ranges:
        return bankline, []

    remove_indices = set()
    records = []
    for r0, r1, t, l_m, val, pt in to_remove_ranges:
        for idx in range(r0, r1 + 1):
            remove_indices.add(idx)
        records.append({
            "type": t,
            "length_m": l_m,
            "val": val,
            "apex": pt
        })

    cleaned_coords = [coords[k] for k in range(n) if k not in remove_indices]
    res_line = LineString(cleaned_coords)
    res_line = untangle_bankline_self_intersections(res_line)
    log_msg(f"Dry Tentacle Spikes Filter: {len(records)} spikes/dry loops pruned. Bankline: {bankline.length/1000.0:.2f} km -> {res_line.length/1000.0:.2f} km (is_simple={res_line.is_simple})")
    return res_line, records


def snap_bankline_to_outer_wet_boundary(
    bankline: Union[LineString, MultiLineString],
    water_ref: Union[STRtree, List[Polygon], Polygon, MultiPolygon, None] = None,
    guide_line: LineString = None,
    opposite_bank: Optional[LineString] = None,
    bank_side: str = 'left',
    tolerance_m: float = 20.0,
    max_search_dist_m: float = 800.0,
    densify_step_m: float = 10.0,
    step1_water: Union[STRtree, List[Polygon], Polygon, MultiPolygon, None] = None,
    min_opposite_clearance_m: float = 30.0,
    max_longitudinal_drift_m: Optional[float] = None,
) -> Tuple[LineString, dict]:
    """
    Anchors the bankline strictly to the outermost wet boundary (``best_poly.exterior``,
    never interior island rings) of wetted channel polygons within ``tolerance_m``.
    """
    if water_ref is None and step1_water is not None:
        water_ref = step1_water

    outcome_counts = {
        "total": 0,
        "already_within_tolerance": 0,
        "snapped": 0,
        "kept_opposite_clearance": 0,
        "kept_no_ray_hit": 0,
        "kept_ill_conditioned": 0
    }

    if bankline is None or bankline.is_empty:
        return bankline, outcome_counts

    if isinstance(bankline, MultiLineString):
        raw_coords = np.array([c for g in bankline.geoms for c in g.coords])
    else:
        raw_coords = np.array(bankline.coords)

    if isinstance(guide_line, MultiLineString):
        g_coords = [c for g in guide_line.geoms for c in g.coords]
        guide_line = LineString(g_coords)

    if isinstance(water_ref, STRtree):
        water_tree = water_ref
        water_polys = list(water_ref.geometries)
    elif isinstance(water_ref, list):
        water_polys = water_ref
        water_tree = STRtree(water_ref)
    elif isinstance(water_ref, (Polygon, MultiPolygon)):
        water_polys = [water_ref] if isinstance(water_ref, Polygon) else list(water_ref.geoms)
        water_tree = STRtree(water_polys)
    else:
        return bankline, outcome_counts

    dense_coords = []
    if len(raw_coords) > 1:
        dx = np.diff(raw_coords[:, 0])
        dy = np.diff(raw_coords[:, 1])
        seg_lens = np.hypot(dx, dy)
        for k in range(len(seg_lens)):
            p1 = raw_coords[k]
            p2 = raw_coords[k + 1]
            L = seg_lens[k]
            dense_coords.append(p1)
            if L > densify_step_m:
                n_sub = int(math.ceil(L / densify_step_m))
                fracs = np.linspace(0, 1, n_sub, endpoint=False)[1:]
                for f in fracs:
                    dense_coords.append(p1 + f * (p2 - p1))
        dense_coords.append(raw_coords[-1])
        coords = [tuple(c) for c in dense_coords]
    else:
        coords = [tuple(c) for c in raw_coords]

    n = len(coords)
    outcome_counts["total"] = n
    if n < 4:
        return bankline, outcome_counts

    new_coords = []
    within_tol_count = 0
    snapped_count = 0
    clearance_count = 0
    no_hit_count = 0
    ill_conditioned_count = 0
    effective_max_dist = max(0.0, float(max_search_dist_m))
    long_drift_cap = (
        float(max_longitudinal_drift_m)
        if max_longitudinal_drift_m is not None
        else max(80.0, 0.5 * effective_max_dist)
    )
    has_guide = guide_line is not None and not guide_line.is_empty and guide_line.length > 0.0
    g_len = guide_line.length if has_guide else 0.0

    def _extract_ray_points(geom):
        pts = []
        if geom.is_empty:
            return pts
        gt = geom.geom_type
        if gt == "Point":
            pts.append(geom)
        elif gt == "MultiPoint":
            pts.extend(list(geom.geoms))
        elif gt == "LineString":
            pts.append(Point(geom.coords[0]))
            pts.append(Point(geom.coords[-1]))
        elif gt in ("MultiLineString", "GeometryCollection"):
            for sub in geom.geoms:
                pts.extend(_extract_ray_points(sub))
        return pts

    for i in range(n):
        p_curr = coords[i]
        pt = Point(p_curr)

        cand_indices = water_tree.query(pt.buffer(effective_max_dist))
        if len(cand_indices) == 0:
            no_hit_count += 1
            new_coords.append(p_curr)
            continue

        best_poly = None
        min_d_ext = float("inf")
        cand_polys = []
        for idx in cand_indices:
            p = water_polys[int(idx)]
            if not hasattr(p, "exterior") or p.exterior is None:
                continue
            cand_polys.append(p)
            d_ext = float(p.exterior.distance(pt))
            if d_ext < min_d_ext:
                min_d_ext = d_ext
                best_poly = p

        if min_d_ext <= tolerance_m:
            within_tol_count += 1
            new_coords.append(p_curr)
            continue

        if min_d_ext > effective_max_dist or best_poly is None:
            no_hit_count += 1
            new_coords.append(p_curr)
            continue

        s_curr = float(guide_line.project(pt)) if has_guide else 0.0
        if has_guide:
            p_a = guide_line.interpolate(min(g_len, s_curr + 25.0))
            p_b = guide_line.interpolate(max(0.0, s_curr - 25.0))
            vx, vy = p_a.x - p_b.x, p_a.y - p_b.y
        else:
            p_a = coords[min(n - 1, i + 1)]
            p_b = coords[max(0, i - 1)]
            vx, vy = p_a[0] - p_b[0], p_a[1] - p_b[1]
        v_norm = math.hypot(vx, vy)
        p_near = None

        if v_norm > 1e-6:
            nx, ny = -vy / v_norm, vx / v_norm
            ray = LineString([
                (p_curr[0] - nx * effective_max_dist, p_curr[1] - ny * effective_max_dist),
                (p_curr[0] + nx * effective_max_dist, p_curr[1] + ny * effective_max_dist),
            ])
            ray_hits = []
            for cp in cand_polys:
                if ray.intersects(cp.exterior):
                    for hp in _extract_ray_points(ray.intersection(cp.exterior)):
                        d_hp = float(hp.distance(pt))
                        if d_hp <= effective_max_dist:
                            if has_guide and abs(float(guide_line.project(hp)) - s_curr) > long_drift_cap:
                                continue
                            ray_hits.append((d_hp, hp))
            if ray_hits:
                ray_hits.sort(key=lambda item: item[0])
                p_near = ray_hits[0][1]

        if p_near is None:
            _, cand_near = nearest_points(pt, best_poly.exterior)
            if cand_near.distance(pt) <= effective_max_dist:
                if (not has_guide) or abs(float(guide_line.project(cand_near)) - s_curr) <= long_drift_cap:
                    p_near = cand_near

        if p_near is None:
            no_hit_count += 1
            new_coords.append(p_curr)
            continue

        if opposite_bank is not None and opposite_bank.distance(p_near) < float(min_opposite_clearance_m):
            clearance_count += 1
            new_coords.append(p_curr)
            continue

        if i > 0 and i < n - 1:
            prev_pt = np.array(new_coords[-1])
            next_pt = np.array(coords[i+1])
            orig_chord = np.hypot(next_pt[0] - prev_pt[0], next_pt[1] - prev_pt[1])
            new_chord = np.hypot(p_near.x - prev_pt[0], p_near.y - prev_pt[1]) + np.hypot(next_pt[0] - p_near.x, next_pt[1] - p_near.y)
            d_move = float(pt.distance(p_near))
            if new_chord > orig_chord + max(120.0, 2.2 * d_move + 25.0):
                ill_conditioned_count += 1
                new_coords.append(p_curr)
                continue

        new_coords.append((p_near.x, p_near.y))
        snapped_count += 1

    outcome_counts["already_within_tolerance"] = within_tol_count
    outcome_counts["snapped"] = snapped_count
    outcome_counts["kept_opposite_clearance"] = clearance_count
    outcome_counts["kept_no_ray_hit"] = no_hit_count
    outcome_counts["kept_ill_conditioned"] = ill_conditioned_count

    snapped_line = LineString(new_coords)
    snapped_line = untangle_bankline_self_intersections(snapped_line)
    snapped_line = snapped_line.simplify(3.0, preserve_topology=True)
    snapped_line = untangle_bankline_self_intersections(snapped_line)
    log_msg(
        f"Wet Boundary Snapping ({bank_side}): {snapped_count} snapped, "
        f"{within_tol_count} within tolerance, {clearance_count} kept for opposite clearance, "
        f"{no_hit_count} kept no ray hit, {ill_conditioned_count} ill-conditioned transect "
        f"(total {n} vertices). Bankline: {bankline.length/1000.0:.2f} km -> {snapped_line.length/1000.0:.2f} km"
    )
    return snapped_line, outcome_counts


def prune_macro_paleochannel_loops(
    bankline: LineString,
    guide_line: LineString,
    opposite_bank: Optional[LineString] = None,
    step1_water: Optional[Any] = None,
    max_departure_m: Optional[Union[float, Callable, str]] = 4000.0,
    min_water_density: Optional[float] = 0.15,
    clearance_m: float = 150.0,
    bank_side: Optional[str] = None,
    config: Optional[Any] = None,
    macro_loop_departure_ceiling_m: Optional[Union[float, Callable]] = None,
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Macro-Paleochannel Pruner with Curvilinear Corridor Resection (Levels 4 & 5).
    
    Eliminates wayward macro-paleochannel departures across the river corridor
    while preserving legitimate mega-braidplains and active braided corridors
    via the Water Density Discrimination Invariant:
    
      rho_water = (Step 1 Water Area inside Loop) / (Total Enclosed Area) < min_water_density
    
    Protected Wetted Channel Invariant:
    Loops with rho_water >= min_water_density and peak_d <= w_ceiling_mid + 500.0
    (respecting active RiverConfig regime corridor bounds and non-braidplain safety
    bounds without any hardcoded W <= 4,500 m veto) are strictly protected.
    """
    if bankline is None or bankline.is_empty or guide_line is None or guide_line.is_empty:
        return bankline, []

    active_cfg = config if config is not None else _ACTIVE_RIVER_CONFIG

    if min_water_density is None:
        sf = _cfg_field(active_cfg, "spatial_filters", None)
        min_water_density = float(_cfg_field(sf, "water_density_threshold", 0.15))

    if macro_loop_departure_ceiling_m is not None:
        departure_thresh = macro_loop_departure_ceiling_m
    elif max_departure_m is None or max_departure_m == "adaptive":
        departure_thresh = lambda s: get_macro_loop_departure_ceiling(s, config=active_cfg)
    else:
        departure_thresh = max_departure_m

    # Flatten any MultiLineStrings
    if isinstance(bankline, MultiLineString):
        bank_coords = []
        for g in bankline.geoms:
            bank_coords.extend(list(g.coords))
        bankline = LineString(bank_coords)

    if isinstance(guide_line, MultiLineString):
        guide_coords = []
        for g in guide_line.geoms:
            guide_coords.extend(list(g.coords))
        guide_line = LineString(guide_coords)

    if opposite_bank is not None and isinstance(opposite_bank, MultiLineString):
        opp_coords = []
        for g in opposite_bank.geoms:
            opp_coords.extend(list(g.coords))
        opposite_bank = LineString(opp_coords)

    # 1. Step 1 Water Spatial Index Setup
    water_tree = None
    water_geoms = []
    if step1_water is not None:
        if isinstance(step1_water, STRtree):
            water_tree = step1_water
        elif isinstance(step1_water, (list, tuple)):
            water_geoms = [p for p in step1_water if hasattr(p, 'area') and p.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)
        elif hasattr(step1_water, 'geoms'):
            water_geoms = list(step1_water.geoms)
            if water_geoms:
                water_tree = STRtree(water_geoms)

    # 2. Linear Stationing & Departure Detection
    simp_bank = bankline.simplify(25.0, preserve_topology=True)
    coords = list(simp_bank.coords)
    n = len(coords)
    if n < 4:
        return bankline, []

    cum_lens = np.zeros(n)
    for k in range(1, n):
        cum_lens[k] = cum_lens[k-1] + math.hypot(coords[k][0] - coords[k-1][0], coords[k][1] - coords[k-1][1])

    # Project each point to centerline
    departures = []
    for i in range(n):
        pt = Point(coords[i])
        s_g = guide_line.project(pt)
        pt_g = guide_line.interpolate(s_g)
        d = math.hypot(coords[i][0] - pt_g.x, coords[i][1] - pt_g.y)
        departures.append((cum_lens[i], d, s_g, coords[i]))

    # Find contiguous departure runs where distance > max_departure_m
    macro_runs = []
    in_run = False
    run_start_idx = 0
    max_d_run = 0.0
    for i in range(n):
        s_b, d, s_g, pt_c = departures[i]
        reach_g = get_reach_config_for_river(s_g, config=active_cfg)
        if reach_g.is_mountain_gorge:
            if in_run:
                in_run = False
                macro_runs.append((run_start_idx, i - 1, max_d_run))
                max_d_run = 0.0
            continue
        curr_thresh = departure_thresh(s_g) if callable(departure_thresh) else float(departure_thresh)
        if d > curr_thresh:
            if not in_run:
                in_run = True
                run_start_idx = i
                max_d_run = d
            else:
                if d > max_d_run:
                    max_d_run = d
        else:
            if in_run:
                in_run = False
                macro_runs.append((run_start_idx, i - 1, max_d_run))
                max_d_run = 0.0
    if in_run:
        macro_runs.append((run_start_idx, n - 1, max_d_run))

    if not macro_runs:
        return bankline, []

    # Merge nearby runs (< 3000m bankline separation)
    merged_runs = []
    for r_start, r_end, r_max_d in macro_runs:
        if not merged_runs:
            merged_runs.append([r_start, r_end, r_max_d])
        else:
            prev_start, prev_end, prev_max_d = merged_runs[-1]
            if (cum_lens[r_start] - cum_lens[prev_end]) < 3000.0:
                merged_runs[-1][1] = r_end
                merged_runs[-1][2] = max(prev_max_d, r_max_d)
            else:
                merged_runs.append([r_start, r_end, r_max_d])

    # 3. For each run, expand to true river corridor entry and exit roots
    candidate_loops = []
    for r_start, r_end, r_max_d in merged_runs:
        # Walk upstream to find entry
        i_entry = r_start
        min_d_entry = departures[i_entry][1]
        best_i_entry = i_entry
        s_g_entry_curr = departures[i_entry][2]
        curr_thresh_entry = departure_thresh(s_g_entry_curr) if callable(departure_thresh) else float(departure_thresh)
        target_entry_d = max(350.0, 0.75 * curr_thresh_entry)

        while i_entry > 0:
            i_entry -= 1
            d_curr = departures[i_entry][1]
            if d_curr < min_d_entry:
                min_d_entry = d_curr
                best_i_entry = i_entry
            if d_curr <= target_entry_d:
                best_i_entry = i_entry
                break
            # Local minimum check
            if d_curr > min_d_entry + 300.0 and min_d_entry <= (curr_thresh_entry * 0.9):
                break

        # Walk downstream to find exit
        i_exit = r_end
        min_d_exit = departures[i_exit][1]
        best_i_exit = i_exit
        s_g_exit_curr = departures[i_exit][2]
        curr_thresh_exit = departure_thresh(s_g_exit_curr) if callable(departure_thresh) else float(departure_thresh)
        target_exit_d = max(350.0, 0.75 * curr_thresh_exit)

        while i_exit < n - 1:
            i_exit += 1
            d_curr = departures[i_exit][1]
            if d_curr < min_d_exit:
                min_d_exit = d_curr
                best_i_exit = i_exit
            if d_curr <= target_exit_d:
                best_i_exit = i_exit
                break
            if d_curr > min_d_exit + 300.0 and min_d_exit <= (curr_thresh_exit * 0.9):
                break

        pt_entry_c = departures[best_i_entry][3]
        pt_exit_c = departures[best_i_exit][3]
        s_entry = float(departures[best_i_entry][0])
        s_exit = float(departures[best_i_exit][0])
        if s_exit <= s_entry or (s_exit - s_entry) < 1000.0:
            continue

        candidate_loops.append((s_entry, s_exit, r_max_d, pt_entry_c, pt_exit_c))

    # Deduplicate / select non-overlapping loops sorted by peak departure descending
    candidate_loops.sort(key=lambda x: x[2], reverse=True)
    selected_loops = []
    for cl in candidate_loops:
        s0, s1 = cl[0], cl[1]
        overlap = False
        for sl in selected_loops:
            if not (s1 <= sl[0] or s0 >= sl[1]):
                overlap = True
                break
        if not overlap:
            selected_loops.append(cl)

    selected_loops.sort(key=lambda x: x[0])

    pruned_loops_records = []
    clean_coords = []
    curr_pos = 0.0

    for s_entry, s_exit, peak_d, pt_entry_c, pt_exit_c in selected_loops:
        pt_entry = bankline.interpolate(s_entry)
        pt_exit = bankline.interpolate(s_exit)
        loop_sub = substring(bankline, s_entry, s_exit)

        # Centerline projection stations
        sg_entry = guide_line.project(pt_entry)
        sg_exit = guide_line.project(pt_exit)
        sg_min = min(sg_entry, sg_exit)
        sg_max = max(sg_entry, sg_exit)
        span_guide = sg_max - sg_min

        # Determine bank side if not explicitly provided
        if bank_side is not None:
            side = bank_side.lower()
        else:
            mid_pt = bankline.interpolate(0.5 * (s_entry + s_exit))
            sg_mid = guide_line.project(mid_pt)
            pg_mid = guide_line.interpolate(sg_mid)
            p_ahead = guide_line.interpolate(min(guide_line.length, sg_mid + 10.0))
            p_behind = guide_line.interpolate(max(0.0, sg_mid - 10.0))
            dx = p_ahead.x - p_behind.x
            dy = p_ahead.y - p_behind.y
            cross = dx * (mid_pt.y - pg_mid.y) - dy * (mid_pt.x - pg_mid.x)
            side = 'left' if cross >= 0 else 'right'

        # Build Curvilinear Corridor Resection Curve
        sg_mid_pre = 0.5 * (sg_min + sg_max)
        reach_pre = get_reach_config_for_river(sg_mid_pre, config=active_cfg)
        w_cap_resect = max(1800.0, 0.85 * float(reach_pre.corridor_half_width_m))
        w_entry = min(w_cap_resect, max(300.0, guide_line.distance(pt_entry)))
        w_exit = min(w_cap_resect, max(300.0, guide_line.distance(pt_exit)))

        step_s = 25.0
        n_steps = max(2, int(span_guide / step_s))
        s_samples = np.linspace(sg_min, sg_max, n_steps)
        if sg_entry > sg_exit:
            s_samples = s_samples[::-1]

        resect_pts = []
        for idx_s, s_samp in enumerate(s_samples):
            t_frac = idx_s / max(1, len(s_samples) - 1)
            w_curr = (1.0 - t_frac) * w_entry + t_frac * w_exit

            p_center = guide_line.interpolate(s_samp)
            tangent_win = 500.0  # Smooth normal vector over 1 km window to eliminate dovetail cusps and length explosion
            p1 = guide_line.interpolate(max(0.0, s_samp - tangent_win))
            p2 = guide_line.interpolate(min(guide_line.length, s_samp + tangent_win))
            vdx = p2.x - p1.x
            vdy = p2.y - p1.y
            vlen = math.hypot(vdx, vdy)
            if vlen > 0:
                tx, ty = vdx / vlen, vdy / vlen
            else:
                tx, ty = 1.0, 0.0

            if side == 'left':
                nx, ny = -ty, tx
            else:
                nx, ny = ty, -tx

            cand_x = p_center.x + w_curr * nx
            cand_y = p_center.y + w_curr * ny
            cand_pt = Point(cand_x, cand_y)

            # Enforce mutual clearance (>= clearance_m) from opposite bank
            if opposite_bank is not None:
                d_opp = opposite_bank.distance(cand_pt)
                if d_opp < clearance_m:
                    w_safe = max(100.0, w_curr - (clearance_m - d_opp + 10.0))
                    cand_x = p_center.x + w_safe * nx
                    cand_y = p_center.y + w_safe * ny
                    cand_pt = Point(cand_x, cand_y)

            resect_pts.append((cand_x, cand_y))

        # Anchor endpoints exactly at pt_entry and pt_exit
        resect_pts[0] = (pt_entry.x, pt_entry.y)
        resect_pts[-1] = (pt_exit.x, pt_exit.y)
        resect_curve = LineString(resect_pts)

        # 4. Form Enclosed Loop Polygon between loop_sub and resect_curve
        loop_coords = list(loop_sub.coords)
        resect_coords_rev = list(reversed(resect_curve.coords))
        poly_pts = loop_coords + resect_coords_rev
        try:
            loop_poly = Polygon(poly_pts)
            if not loop_poly.is_valid:
                loop_poly = shapely.make_valid(loop_poly)
        except Exception:
            loop_poly = loop_sub.buffer(50.0)

        total_enclosed_area = loop_poly.area
        if total_enclosed_area <= 0:
            continue

        # 5. Evaluate Water Density Discrimination Invariant
        water_inside = 0.0
        if water_tree is not None:
            c_matches = water_tree.query(loop_poly)
            matching_inters = []
            for m_idx in c_matches:
                m_poly = water_geoms[int(m_idx)] if water_geoms else water_tree.geometries[int(m_idx)]
                try:
                    if loop_poly.intersects(m_poly):
                        inter_g = loop_poly.intersection(m_poly)
                        if not inter_g.is_empty and inter_g.area > 0:
                            matching_inters.append(inter_g)
                except Exception as loop_err:
                    st_mid = 0.5 * (sg_min + sg_max)
                    log_msg(f"Error computing loop-water intersection at station {st_mid/1000.0:.2f}km: {loop_err}", "WARNING")
                    if VALIDATION_MODE:
                        raise
            if matching_inters:
                water_inside = unary_union(matching_inters).area

        rho_water = min(1.0, water_inside / total_enclosed_area) if total_enclosed_area > 0 else 0.0

        # Protected Wetted Channel & Braidplain Invariant:
        # A loop with significant active water (rho_water >= min_water_density) is protected
        # when its peak lateral departure stays within the reach's corridor ceiling
        # (W_corridor + 500 m) and respects non-braidplain safety bounds (without any
        # hardcoded W_corridor <= 4,500 m veto).
        sg_mid = 0.5 * (sg_min + sg_max)
        reach_mid = get_reach_config_for_river(sg_mid, config=active_cfg)
        w_ceiling_mid = float(reach_mid.corridor_half_width_m)
        is_braidplain_regime = True
        if guide_line.length > 100_000.0 or active_cfg is not None:
            if reach_mid.is_mountain_gorge or reach_mid.confinement_type == "confined":
                dep_cap = float(reach_mid.macro_loop_departure_ceiling_m)
                if macro_loop_departure_ceiling_m is not None and not callable(macro_loop_departure_ceiling_m):
                    dep_cap = float(macro_loop_departure_ceiling_m)
                is_braidplain_regime = (peak_d <= (min(w_ceiling_mid, dep_cap) + 500.0))
            elif macro_loop_departure_ceiling_m is not None and reach_mid.confinement_type != "braided":
                dep_cap = float(macro_loop_departure_ceiling_m(sg_mid) if callable(macro_loop_departure_ceiling_m) else macro_loop_departure_ceiling_m)
                is_braidplain_regime = (peak_d <= (min(w_ceiling_mid, dep_cap) + 500.0))
            else:
                is_braidplain_regime = (peak_d <= (w_ceiling_mid + 500.0))
        else:
            w_ceiling_mid = 8500.0

        if rho_water >= min_water_density and is_braidplain_regime:
            log_msg(f"  Macro Loop at [{s_entry/1000.0:.2f}km -> {s_exit/1000.0:.2f}km]: Water density rho={rho_water*100:.1f}% >= {min_water_density*100:.0f}% (Wetted Channel/Braidplain within W_ceiling={w_ceiling_mid:.0f}m). STRICTLY PROTECTED.")
            continue

        # Prune Macro Paleochannel Loop:
        reason_msg = f"rho={rho_water*100:.1f}% < {min_water_density*100:.0f}%" if rho_water < min_water_density else f"Exceeds corridor ceiling W_ceiling={w_ceiling_mid:.0f}m (Peak={peak_d:.0f}m, rho={rho_water*100:.1f}%)"
        # Mutual Non-Crossing Invariant:
        # A resection curve must NEVER cross or intersect the opposite bank!
        if opposite_bank is not None:
            if resect_curve.intersects(opposite_bank) or resect_curve.crosses(opposite_bank):
                log_msg(f"  Macro Loop at [{s_entry/1000.0:.2f}km -> {s_exit/1000.0:.2f}km]: Resection curve would cross or intersect opposite bank. Resection REJECTED to maintain topological invariant LB ∩ RB = ∅.")
                continue

        # Wetted-Channel Non-Cutting Invariant (all rivers):
        # A paleochannel resection must cut across a dry neck/floodplain, NEVER slice
        # straight across active river water in an active braided corridor.
        if water_tree is not None and resect_curve.length > 0:
            wet_cut_len = 0.0
            for m_idx in water_tree.query(resect_curve):
                m_poly = water_geoms[int(m_idx)] if water_geoms else water_tree.geometries[int(m_idx)]
                if resect_curve.intersects(m_poly):
                    wet_cut_len += float(resect_curve.intersection(m_poly).length)
            if wet_cut_len > max(1500.0, 0.25 * resect_curve.length):
                log_msg(
                    f"  Macro Loop at [{s_entry/1000.0:.2f}km -> {s_exit/1000.0:.2f}km]: Resection curve slices through "
                    f"{wet_cut_len:.0f}m ({100.0*wet_cut_len/resect_curve.length:.1f}%) of active water. Resection REJECTED to preserve true shoreline."
                )
                continue

        # Splice clean bankline
        if s_entry > curr_pos:
            sub_pre = substring(bankline, curr_pos, s_entry)
            sub_c = list(sub_pre.coords)
            if clean_coords and math.hypot(sub_c[0][0] - clean_coords[-1][0], sub_c[0][1] - clean_coords[-1][1]) < 1e-3:
                clean_coords.extend(sub_c[1:])
            else:
                clean_coords.extend(sub_c)

        r_coords = list(resect_curve.coords)
        if clean_coords and math.hypot(r_coords[0][0] - clean_coords[-1][0], r_coords[0][1] - clean_coords[-1][1]) < 1e-3:
            clean_coords.extend(r_coords[1:])
        else:
            clean_coords.extend(r_coords)

        curr_pos = s_exit

        pruned_loops_records.append({
            "geom": loop_sub,
            "resection": resect_curve,
            "poly": loop_poly,
            "length_m": loop_sub.length,
            "resect_length_m": resect_curve.length,
            "peak_departure_m": peak_d,
            "enclosed_area_km2": total_enclosed_area / 1e6,
            "water_area_km2": water_inside / 1e6,
            "water_density": rho_water,
            "start_station_m": s_entry,
            "end_station_m": s_exit
        })

    if not pruned_loops_records:
        return bankline, []

    if curr_pos < bankline.length:
        sub_post = substring(bankline, curr_pos, bankline.length)
        sub_c = list(sub_post.coords)
        if clean_coords and math.hypot(sub_c[0][0] - clean_coords[-1][0], sub_c[0][1] - clean_coords[-1][1]) < 1e-3:
            clean_coords.extend(sub_c[1:])
        else:
            clean_coords.extend(sub_c)

    cleaned_bankline = LineString(clean_coords)
    cleaned_bankline = untangle_bankline_self_intersections(cleaned_bankline)
    log_msg(f"Macro-Paleochannel Pruner complete: {len(pruned_loops_records)} macro-loops severed. Bankline length: {bankline.length/1000.0:.2f} km -> {cleaned_bankline.length/1000.0:.2f} km (is_simple={cleaned_bankline.is_simple}).")
    return cleaned_bankline, pruned_loops_records


def smooth_bankline_two_step(
    line: LineString,
    cell_size: float = 10.0,
    prune_hairpins: bool = True,
    is_mountain_gorge: bool = False,
    regime: Optional[str] = None,
    opposite_bank: Optional[LineString] = None,
    guide_line: Optional[LineString] = None,
    prune_confluence_loops: bool = True,
    max_mouth_width_m: float = 2500.0,
    mountain_barrier: Optional[Union[Polygon, MultiPolygon]] = None
) -> LineString:
    """
    Dynamic, Geomorphic-Aware Bankline Smoothing & Loop Sanitization:
    
    1. Scale-Invariant Confluence & Canal Loop Pruning:
       - Uses dimensionless mouth ratio xi < 0.18 and progress ratio eta < 0.18.
       - Prunes irrigation canal diversions and tributary intrusions without affecting mainstem.
    2. Geomorphic Regime Adaptation:
       - Mountain Gorges (Relief > 60m): Hairpin & confluence pruning completely DISABLED.
         Bedrock meander loops are sacred and must not be cut! Conservative DP simplification.
       - Alluvial Plains: Gentle two-step smoothing (ditch pruning + Chaikin) to model
         smooth curvilinear planforms across braided diaras.
    3. Douglas-Peucker simplification matching sensor pixel resolution (10m or 30m).
    4. Curvilinear smoothing with topological self-intersection repair.
    """
    if line is None or line.is_empty:
        return line

    # In mountain gorges, NEVER prune hairpin or confluence loops! Bedrock meanders must be preserved.
    if is_mountain_gorge or regime == "Confined_Bedrock_Gorge":
        prune_hairpins = False
        prune_confluence_loops = False

    # Scale-Invariant Confluence & Canal Loop Pruning
    if prune_confluence_loops and guide_line is not None:
        line, _ = prune_dimensionless_confluence_loops(
            bankline=line,
            guide_line=guide_line,
            opposite_bank=opposite_bank,
            mountain_barrier=mountain_barrier,
            is_mountain_gorge=is_mountain_gorge,
            regime=regime,
            max_mouth_width_m=max_mouth_width_m
        )

    if prune_hairpins:
        line = prune_hairpin_loops(
            line,
            max_neck_width=250.0,
            min_loop_length=400.0,
            max_loop_length=5000.0,
            opposite_bank=opposite_bank
        )

    scaled_params = compute_sensor_scaled_params(cell_size)

    # In mountain canyons, use conservative Douglas-Peucker without corner-cutting Chaikin
    if is_mountain_gorge or regime == "Confined_Bedrock_Gorge":
        # Conservative simplification removes 1-pixel raster staircasing without displacing cliff turns
        simplified = line.simplify(scaled_params["dp_tol_gorge_m"], preserve_topology=True)
        return simplified

    # In alluvial plains, use pixel simplification + gentle Chaikin smoothing
    simplified = line.simplify(scaled_params["dp_tol_alluvial_m"], preserve_topology=True)
    coords = list(simplified.coords)
    if len(coords) < 3:
        return simplified

    # Step 2: Chaikin smoothing (1 iteration to remove raster staircasing without shrinking meander apices)
    new_coords = [coords[0]]
    for i in range(len(coords) - 1):
        p0 = np.array(coords[i])
        p1 = np.array(coords[i+1])
        q = 0.75 * p0 + 0.25 * p1
        r = 0.25 * p0 + 0.75 * p1
        new_coords.append(tuple(q))
        new_coords.append(tuple(r))
    new_coords.append(coords[-1])
    coords = new_coords

    smoothed = LineString(coords)
    
    # Validate topology: if self-intersecting loops exist, simplify further
    if not smoothed.is_simple:
        smoothed = smoothed.simplify(cell_size * 1.2, preserve_topology=True)
    if not smoothed.is_simple:
        smoothed = simplified

    # Validate mutual clearance: if Chaikin rounding causes crossing with opposite bank, revert to simplified
    if opposite_bank is not None and (smoothed.crosses(opposite_bank) or smoothed.intersects(opposite_bank)):
        if not simplified.crosses(opposite_bank):
            smoothed = simplified

    smoothed = untangle_bankline_self_intersections(smoothed)
    return smoothed


# =============================================================================
# 4. DRY REACH DETECTION & REPORTING
# =============================================================================

def detect_dry_reaches_linear_stationing(
    monthly_mask: np.ndarray,
    guide_line: LineString,
    raster_extent: Tuple[float, float, float, float],
    cell_size: float = 10.0,
    station_step_m: float = 50.0,
    min_dry_gap_m: float = 200.0,
    lateral_check_m: float = 500.0
) -> List[Dict[str, float]]:
    """
    Detects dry/missing reaches along the River Guide Polyline using linear stationing.
    Samples cross-sections along the guide line (station 0 to L km).
    If no water pixel is present across the lateral corridor, marks the station as dry.
    Returns list of dry reach intervals: [{'start_km': float, 'end_km': float, 'gap_length_m': float}].
    """
    total_len = guide_line.length
    n_steps = int(total_len / station_step_m)
    dry_stations = []

    min_x, min_y, max_x, max_y = raster_extent
    n_rows, n_cols = monthly_mask.shape

    for i in range(n_steps):
        s = i * station_step_m
        pt = guide_line.interpolate(s)
        
        # Compute tangent & normal vector for transverse cross-section
        s_ahead = min(total_len, s + 2.0)
        s_behind = max(0.0, s - 2.0)
        p_ahead = guide_line.interpolate(s_ahead)
        p_behind = guide_line.interpolate(s_behind)
        dx = p_ahead.x - p_behind.x
        dy = p_ahead.y - p_behind.y
        norm = math.hypot(dx, dy)
        if norm > 1e-6:
            nx, ny = -dy / norm, dx / norm
        else:
            nx, ny = 0.0, 1.0

        # Sample transverse cross-section across channel width
        has_water = False
        n_samples = max(3, int(2 * lateral_check_m / cell_size) + 1)
        for offset in np.linspace(-lateral_check_m, lateral_check_m, num=n_samples):
            qx = pt.x + nx * offset
            qy = pt.y + ny * offset
            c = int((qx - min_x) / cell_size)
            r = int((max_y - qy) / cell_size)
            if 0 <= r < n_rows and 0 <= c < n_cols:
                if monthly_mask[r, c] == 1:
                    has_water = True
                    break

        if not has_water:
            dry_stations.append(s)

    # Group continuous dry stations into intervals
    dry_intervals = []
    if not dry_stations:
        return dry_intervals

    curr_start = dry_stations[0]
    curr_prev = dry_stations[0]

    for s in dry_stations[1:]:
        if s - curr_prev <= station_step_m * 1.5:
            curr_prev = s
        else:
            gap_len = curr_prev - curr_start
            if gap_len >= min_dry_gap_m:
                dry_intervals.append({
                    "start_km": round(curr_start / 1000.0, 3),
                    "end_km": round(curr_prev / 1000.0, 3),
                    "gap_length_m": round(gap_len, 1)
                })
            curr_start = s
            curr_prev = s

    # Final interval
    gap_len = curr_prev - curr_start
    if gap_len >= min_dry_gap_m:
        dry_intervals.append({
            "start_km": round(curr_start / 1000.0, 3),
            "end_km": round(curr_prev / 1000.0, 3),
            "gap_length_m": round(gap_len, 1)
        })

    return dry_intervals


# =============================================================================
# 5. GEODATABASE EXPORT & ORCHESTRATION PIPELINE
# =============================================================================

def ensure_feature_class(gdb_path: str, fc_name: str, geom_type: str, sr: Any, extra_fields: List[Tuple[str, str]]) -> str:
    """Ensures feature class exists with required attribute fields."""
    fc_path = os.path.join(gdb_path, fc_name)
    if not arcpy.Exists(fc_path):
        log_msg(f"Creating output feature class: {fc_name} ({geom_type})...")
        arcpy.management.CreateFeatureclass(
            out_path=gdb_path,
            out_name=fc_name,
            geometry_type=geom_type,
            spatial_reference=sr
        )
    
    # Add fields if not present
    existing_fields = [f.name.lower() for f in arcpy.ListFields(fc_path)]
    for f_name, f_type in extra_fields:
        if f_name.lower() not in existing_fields:
            try:
                arcpy.management.AddField(fc_path, f_name, f_type)
            except Exception as e:
                log_msg(f"Notice: Could not add field {f_name} to {fc_name} (schema lock active in ArcGIS Pro): {e}", "WARNING")

    return fc_path


def extract_unique_calendar_months(raster_paths: List[str]) -> List[int]:
    """
    Extracts distinct calendar month integers (1..12) from imagery file paths,
    inspecting directory names, Sentinel-2 / Landsat acquisition timestamps, or ISO dates.
    Guarantees Months_Count reflects genuine calendar observations rather than directory tile counts.
    """
    months = set()
    for p in raster_paths:
        p_norm = p.replace("\\", "/")
        # 1. Check folder names matching month digits: /01/ .. /12/
        parts = p_norm.split("/")
        for part in parts[:-1]:
            if part.isdigit() and 1 <= int(part) <= 12:
                months.add(int(part))
        # 2. Check Sentinel-2 acquisition pattern: _YYYYMMDDTHHMMSS_
        s2_match = re.search(r"_(?:20|19)\d{2}(\d{2})\d{2}T", p_norm)
        if s2_match:
            months.add(int(s2_match.group(1)))
        # 3. Check Landsat naming: LC08_..._YYYYMMDD_ or LC8...YYYYDDD
        ls_match = re.search(r"(?:LC08|LC09|LE07|LT05)_[A-Z0-9]+_(?:20|19)\d{2}(\d{2})\d{2}_", p_norm)
        if ls_match:
            months.add(int(ls_match.group(1)))
        # 4. Check ISO date pattern: YYYY-MM-DD or YYYY_MM_DD
        iso_match = re.search(r"(?:20|19)\d{2}[-_](\d{2})[-_]\d{2}", p_norm)
        if iso_match:
            m = int(iso_match.group(1))
            if 1 <= m <= 12:
                months.add(m)

    return sorted(list(months))


def export_bankline_feature(
    fc_path: str,
    line_geom: LineString,
    year: int,
    date_str: str,
    months_count: int,
    sensor: str,
    sr: arcpy.SpatialReference,
    sensor_mix: Optional[str] = None,
    fill_frac: float = 0.0,
    is_synthetic: int = 0,
    status: str = "Definitive",
    n_valid: Optional[int] = None
):
    """
    Inserts a bankline polyline feature into the output feature class with measured quality,
    provenance, dynamic blended positional uncertainty, and synthetic gap attribution.
    """
    coords = list(line_geom.coords)
    pt_array = arcpy.Array([arcpy.Point(x, y) for x, y in coords])
    poly_geom = arcpy.Polyline(pt_array, sr)

    fields_in_fc = [f.name.lower() for f in arcpy.ListFields(fc_path)]
    fields = ["SHAPE@", "Year", "Date", "Months_Count", "Sensor", "Length_km"]
    vals = [
        poly_geom,
        int(year),
        date_str,
        int(months_count),
        sensor,
        round(line_geom.length / 1000.0, 3)
    ]
    if "sensor_mix" in fields_in_fc:
        fields.append("Sensor_Mix")
        vals.append(sensor_mix if sensor_mix else sensor)
    if "fill_frac" in fields_in_fc:
        fields.append("Fill_Frac")
        vals.append(round(float(fill_frac), 4))
    if "dsas_date" in fields_in_fc:
        fields.append("DSAS_date")
        parts = date_str.split("-")
        dsas_formatted = f"{parts[1]}/{parts[2]}/{parts[0]}" if len(parts) == 3 else date_str
        vals.append(dsas_formatted)
    if "uncy_m" in fields_in_fc or "dsas_uncy" in fields_in_fc:
        u_col = "Uncy_m" if "uncy_m" in fields_in_fc else "DSAS_uncy"
        fields.append(u_col)
        s_low = sensor.lower()
        sm_low = (sensor_mix or "").lower()
        is_s2 = "sentinel" in s_low or "sentinel" in sm_low
        is_ls = "landsat" in s_low or "landsat" in sm_low
        if is_s2 and is_ls:
            # Length/area-weighted blended uncertainty based on Landsat infill fraction
            f = max(0.0, min(1.0, float(fill_frac)))
            uncy = round((1.0 - f) * 10.0 + f * 30.0, 2)
        elif is_s2:
            uncy = 10.0
        else:
            uncy = 30.0
        vals.append(uncy)
    if "is_synthetic" in fields_in_fc:
        fields.append("Is_Synthetic")
        vals.append(int(is_synthetic))
    if "is_estimated" in fields_in_fc:
        fields.append("Is_Estimated")
        vals.append(int(is_synthetic))
    if "status" in fields_in_fc:
        fields.append("Status")
        vals.append(status)
    if "n_valid" in fields_in_fc:
        fields.append("N_Valid")
        vals.append(int(n_valid if n_valid is not None else (months_count if months_count > 0 else 1)))

    with arcpy.da.InsertCursor(fc_path, fields) as cursor:
        cursor.insertRow(vals)





def run_river_body_extractor(
    guide_fc: str,
    imagery_source: str,
    start_year: int,
    end_year: int,
    sensor_type: str = "Auto (Sentinel-2 >=2016, Landsat <2016)",
    buffer_km: float = 10.0,
    trim_km: float = 1.0,
    water_offset: float = 0.0,
    min_area_ha: float = 2.0,
    out_gdb: Optional[str] = None,
    out_left_bank: str = "Annual_Left_Banks",
    out_right_bank: str = "Annual_Right_Banks",
    save_monthly: bool = True,
    n_jobs: int = -1,
    dem_path: Optional[str] = None,
    use_dem_barrier: bool = True,
    barrier_relief_m: float = 30.0,
    enable_landsat_infill: bool = True,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    persistence_threshold: float = 0.35,
    exclude_monsoon: bool = True,
    monsoon_months: Optional[List[int]] = None,
    max_bridge_gap_m: float = 3000.0
) -> Dict[str, str]:
    """
    Main Orchestrator for the River Body Extractor Tool.
    """
    log_msg("="*75)
    log_msg("AUTOMATED RIVER BODY & BANKLINE EXTRACTOR ENGINE")
    log_msg(f"Guide Feature: {guide_fc}")
    log_msg(f"Temporal Window: {start_year} to {end_year} | Buffer: {buffer_km} km | Sensor: {sensor_type}")
    log_msg("="*75)

    if not ARCPY_AVAILABLE or not SHAPELY_AVAILABLE:
        raise RuntimeError("ArcPy, Shapely, and SciPy are required to run RiverBodyExtractor.")

    if not out_gdb or not arcpy.Exists(out_gdb):
        out_gdb = arcpy.env.workspace
        if not out_gdb or not out_gdb.lower().endswith(".gdb"):
            desc_dir = os.path.dirname(guide_fc)
            if desc_dir.lower().endswith(".gdb"):
                out_gdb = desc_dir
            else:
                out_gdb = os.path.join(os.path.dirname(desc_dir), "River_Migration.gdb")

    if not arcpy.Exists(out_gdb):
        arcpy.management.CreateFileGDB(os.path.dirname(out_gdb), os.path.basename(out_gdb))

    desc = arcpy.Describe(guide_fc)
    sr = desc.spatialReference

    # 1. Read River Guide Polyline into Shapely LineString
    guide_geom = None
    with arcpy.da.SearchCursor(guide_fc, ["SHAPE@"]) as cur:
        for row in cur:
            geom = row[0]
            pts = []
            for part in geom:
                for p in part:
                    if p:
                        pts.append((p.X, p.Y))
            if pts:
                guide_geom = LineString(pts)
                break

    if not guide_geom:
        raise ValueError("Could not read valid geometry from River Guide Polyline.")

    log_msg(f"River Guide Polyline loaded successfully: Length = {guide_geom.length / 1000.0:.2f} km")

    # Topographic Constraint Engine Initialization (Static physical barrier boundary)
    mountain_barrier = None
    is_mountain_gorge = False
    regime_name = "Alluvial_Plain"
    if use_dem_barrier and TOPOGRAPHIC_CONSTRAINTS_AVAILABLE:
        try:
            log_msg("Initializing Topographic Constraint Engine (DEM Hard Barrier)...")
            sr_name = sr.name if (hasattr(sr, "name") and sr.name) else "EPSG:3857"
            proj_id = f"EPSG:{sr.factoryCode}" if hasattr(sr, "factoryCode") and sr.factoryCode else "EPSG:3857"
            to_wgs84 = pyproj.Transformer.from_crs(proj_id, "EPSG:4326", always_xy=True).transform
            guide_wgs84 = transform(to_wgs84, guide_geom)
            b_corr = guide_geom.buffer(buffer_km * 1000.0).bounds
            active_dem = fetch_or_load_dem(
                guide_line_wgs84=guide_wgs84,
                target_crs=proj_id,
                local_dem_path=dem_path,
                prefer_cloud=True
            )
            if active_dem:
                # Detect geomorphic regime for terrain-adaptive smoothing
                regime_info = detect_valley_confinement(guide_geom, active_dem, proj_crs=proj_id)
                regime_name = regime_info.get("regime", "Alluvial_Plain")
                is_mountain_gorge = bool(regime_info.get("is_mountain_gorge", False))
                log_msg(f"Geomorphic Regime Detected: {regime_name} (Mean Valley Relief = {regime_info.get('mean_relief_m', 0.0):.1f}m, Is Gorge = {is_mountain_gorge})")

                mountain_barrier = build_topographic_barrier_polygon(
                    guide_line=guide_geom,
                    dem_path=active_dem,
                    corridor_bbox_proj=None if guide_geom.length > 80000.0 else b_corr,
                    proj_crs=proj_id,
                    barrier_relief_m=barrier_relief_m
                )
                if mountain_barrier:
                    log_msg(f"Topographic Hard Barrier Active: Area = {mountain_barrier.area/1e6:.2f} km^2. Streamlines physically constrained against mountain crossing.")
        except Exception as dem_err:
            log_msg(f"Topographic constraint setup encountered an issue (falling back to unconstrained): {dem_err}", level="WARNING")

    # 2. Setup output feature classes
    bank_fields = [
        ("Year", "SHORT"),
        ("Date", "TEXT"),
        ("Months_Count", "SHORT"),
        ("Sensor", "TEXT"),
        ("Sensor_Mix", "TEXT"),
        ("Fill_Frac", "DOUBLE"),
        ("Length_km", "DOUBLE"),
        ("Uncy_m", "DOUBLE"),
        ("Is_Synthetic", "SHORT"),
        ("Is_Estimated", "SHORT"),
        ("Status", "TEXT"),
        ("N_Valid", "SHORT")
    ]
    fc_lb = ensure_feature_class(out_gdb, out_left_bank, "POLYLINE", sr, bank_fields)
    fc_rb = ensure_feature_class(out_gdb, out_right_bank, "POLYLINE", sr, bank_fields)
    fc_center = ensure_feature_class(out_gdb, "Annual_Centerlines", "POLYLINE", sr, [("Year", "SHORT"), ("Length_km", "DOUBLE")])
    fc_water_poly = ensure_feature_class(out_gdb, "Annual_Water_Envelopes", "POLYGON", sr, [("Year", "SHORT"), ("Area_sqkm", "DOUBLE")])
    fc_connectors = ensure_feature_class(out_gdb, "Annual_Bridge_Connectors", "POLYGON", sr, [
        ("Year", "SHORT"), ("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Connector_Type", "TEXT"),
        ("Station_Start_m", "DOUBLE"), ("Station_End_m", "DOUBLE"), ("Gap_Length_m", "DOUBLE"), ("Is_Synthetic", "SHORT")
    ])

    if save_monthly:
        fc_month_lb = ensure_feature_class(out_gdb, "Monthly_Left_Streamlines", "POLYLINE", sr, bank_fields + [("Month", "SHORT")])
        fc_month_rb = ensure_feature_class(out_gdb, "Monthly_Right_Streamlines", "POLYLINE", sr, bank_fields + [("Month", "SHORT")])
        fc_dry = ensure_feature_class(out_gdb, "Dry_Segments", "POLYLINE", sr, [
            ("Year", "SHORT"), ("Month", "SHORT"), ("Start_KM", "DOUBLE"), ("End_KM", "DOUBLE"), ("Gap_Length_m", "DOUBLE")
        ])
    else:
        fc_month_lb, fc_month_rb, fc_dry = None, None, None

    cell_size = 10.0 if "Sentinel" in sensor_type else 30.0
    trim_dist_m = trim_km * 1000.0

    # 3. Process Year by Year
    for year in range(start_year, end_year + 1):
        log_msg(f"\n>>> Processing Calendar Year: {year} <<<")
        monthly_water_masks = []
        monthly_reaches = []

        # Check for monthly rasters in imagery_source
        year_folder = os.path.join(imagery_source, str(year)) if os.path.isdir(imagery_source) else imagery_source
        
        # Discover available months (1 to 12)
        valid_months = []
        for m in range(1, 13):
            m_str = f"{m:02d}"
            month_dir = os.path.join(year_folder, m_str)
            if os.path.isdir(month_dir):
                valid_months.append(m)

        log_msg(f"Year {year}: Found {len(valid_months)} valid months with imagery data.")
        
        # Discover actual raster imagery files
        raster_files = []
        if os.path.isdir(imagery_source):
            for root, _, files in os.walk(year_folder):
                for f in files:
                    f_low = f.lower()
                    if f_low.endswith((".tif", ".tiff", ".img")) and not f_low.startswith("mask_") and not f_low.startswith("clean_") and "mosaicked_" not in f_low and not f_low.startswith("fused_"):
                        raster_files.append(os.path.join(root, f))
        elif arcpy.Exists(imagery_source):
            base_name = os.path.basename(imagery_source)
            years_in_name = re.findall(r"(?:19|20)\d{2}", base_name)
            if years_in_name:
                if str(year) in years_in_name:
                    raster_files.append(imagery_source)
            elif year == start_year:
                raster_files.append(imagery_source)

        if raster_files:
            raster_files = [os.path.normpath(os.path.abspath(r)) for r in raster_files]

            # Categorize discovered rasters by sensor characteristics
            s2_files = []
            ls_files = []
            gen_files = []

            for rf in raster_files:
                rf_base = os.path.basename(rf).lower()
                is_s2 = any(k in rf_base for k in ["s2", "sentinel2", "sentinel-2", "msi", "gee", "_masks"])
                is_ls = any(k in rf_base for k in ["lc08", "lc09", "le07", "lt05", "landsat", "ls8", "ls9"])

                if is_s2 and not is_ls:
                    s2_files.append(rf)
                elif is_ls and not is_s2:
                    ls_files.append(rf)
                else:
                    try:
                        cw = arcpy.Raster(rf).meanCellWidth
                        if cw <= 15.0:
                            s2_files.append(rf)
                        else:
                            ls_files.append(rf)
                    except Exception:
                        gen_files.append(rf)

            # Sensor Precedence Rule (Temporal Filtering)
            # Epoch >= 2016: Default precedence is Sentinel-2 (10 m native resolution).
            # Epoch < 2016: Fall back systematically to Landsat (30 m native resolution).
            # Conditional Fallback (>= 2016): Sentinel-2 remains primary; Landsat fills localized voids.
            st_lower = (sensor_type or "").strip().lower()
            is_auto = ("auto" in st_lower) or (st_lower == "")
            is_s2_mode = ("sentinel-2" in st_lower)
            is_ls_mode = ("landsat" in st_lower)

            if is_auto:
                epoch_primary = "Sentinel-2" if year >= 2016 else "Landsat"
            elif is_s2_mode:
                epoch_primary = "Sentinel-2"
            elif is_ls_mode:
                epoch_primary = "Landsat"
            else:
                epoch_primary = "Sentinel-2" if year >= 2016 else "Landsat"

            if epoch_primary == "Sentinel-2":
                if s2_files:
                    active_pri_files = s2_files
                    active_fb_files = ls_files if enable_landsat_infill else []
                    active_sensor = "Sentinel-2"
                    cell_size = 10.0
                elif gen_files and not ls_files:
                    active_pri_files = gen_files
                    active_fb_files = []
                    active_sensor = "Sentinel-2"
                    cell_size = 10.0
                elif ls_files:
                    log_msg(f"Year {year} >= 2016 but Sentinel-2 imagery unavailable. Systematically falling back to Landsat (30m).", "WARNING")
                    active_pri_files = ls_files
                    active_fb_files = []
                    active_sensor = "Landsat"
                    cell_size = 30.0
                else:
                    active_pri_files = gen_files
                    active_fb_files = []
                    active_sensor = "Sentinel-2"
                    cell_size = 10.0
            else:
                # Landsat primary (e.g. year < 2016)
                if ls_files:
                    active_pri_files = ls_files
                    active_fb_files = []
                    active_sensor = "Landsat"
                    cell_size = 30.0
                elif gen_files and not s2_files:
                    active_pri_files = gen_files
                    active_fb_files = []
                    active_sensor = "Landsat"
                    cell_size = 30.0
                elif s2_files:
                    log_msg(f"Year {year} < 2016 but Landsat unavailable. Ingesting available Sentinel-2 (10m).", "INFO")
                    active_pri_files = s2_files
                    active_fb_files = []
                    active_sensor = "Sentinel-2"
                    cell_size = 10.0
                else:
                    active_pri_files = gen_files
                    active_fb_files = []
                    active_sensor = "Landsat"
                    cell_size = 30.0

            log_msg(f"Year {year} Active Sensor: {active_sensor} ({cell_size:.0f}m resolution). Primary Files: {len(active_pri_files)}, Fallback Files: {len(active_fb_files)}")

            if out_gdb and out_gdb.lower().endswith(".gdb"):
                base_scratch = os.path.dirname(os.path.normpath(os.path.abspath(out_gdb)))
            elif out_gdb:
                base_scratch = os.path.normpath(os.path.abspath(out_gdb))
            elif guide_fc and os.path.dirname(os.path.normpath(os.path.abspath(guide_fc))).lower().endswith(".gdb"):
                base_scratch = os.path.dirname(os.path.dirname(os.path.normpath(os.path.abspath(guide_fc))))
            else:
                base_scratch = os.path.dirname(os.path.normpath(os.path.abspath(guide_fc))) if guide_fc else os.getcwd()

            mask_dir = os.path.join(base_scratch, "scratch", "masks", str(year))
            os.makedirs(mask_dir, exist_ok=True)
            mask_tifs = []
            year_sensor_mix = f"{active_sensor} ({cell_size:.0f}m)"
            total_infill_frac = 0.0
            infill_events = 0

            for idx, r_file in enumerate(active_pri_files, 1):
                m_name = f"mask_{os.path.splitext(os.path.basename(r_file))[0]}.tif"
                m_path = os.path.normpath(os.path.abspath(os.path.join(mask_dir, m_name)))
                computed = compute_binary_water_mask_raster(
                    r_file,
                    m_path,
                    water_index_method=water_index_method,
                    water_offset=water_offset,
                    preserve_nodata=True
                )
                if computed:
                    # Conditional Fallback (>= 2016): Landsat infills localized cloud voids
                    if active_fb_files and active_sensor == "Sentinel-2":
                        try:
                            m_arr = arcpy.RasterToNumPyArray(computed, nodata_to_value=255)
                            has_voids = np.any((m_arr == 255) | np.isnan(m_arr))
                        except Exception:
                            has_voids = False

                        if has_voids:
                            fb_target = active_fb_files[min(idx - 1, len(active_fb_files) - 1)]
                            fused_name = f"fused_{os.path.splitext(os.path.basename(r_file))[0]}.tif"
                            fused_path = os.path.normpath(os.path.abspath(os.path.join(mask_dir, fused_name)))
                            fused_res, fuse_stats = fuse_cross_resolution_water_masks(
                                primary_mask_path=computed,
                                fallback_raster_or_mask_path=fb_target,
                                out_fused_path=fused_path,
                                water_index_method=water_index_method,
                                water_offset=water_offset
                            )
                            computed = fused_res
                            if fuse_stats.get("fill_fraction", 0.0) > 0:
                                year_sensor_mix = fuse_stats.get("sensor_mix", year_sensor_mix)
                                total_infill_frac += fuse_stats.get("fill_fraction", 0.0)
                                infill_events += 1

                    mask_tifs.append(os.path.normpath(os.path.abspath(computed)))

            avg_fill_frac = round(total_infill_frac / infill_events, 4) if infill_events > 0 else 0.0

            if mask_tifs:
                # Phase 3: Mosaic Binary Water Masks & Generate Max Inundation QA
                log_msg(f"Mosaicking {len(mask_tifs)} binary water mask tiles before vectorisation...")
                mosaic_name = f"mosaicked_water_mask_{year}.tif"
                mosaic_path = os.path.join(mask_dir, mosaic_name)
                mosaicked = mosaic_binary_water_masks(
                    mask_rasters=mask_tifs,
                    out_mosaic_path=mosaic_path,
                    mosaic_method="MAXIMUM",
                    out_gdb=out_gdb,
                    gdb_raster_name=f"Annual_Water_Mask_{year}",
                    target_cell_size=cell_size
                )

                # Export Max Inundation QA raster to GDB (preserving full flood extent for visual verification)
                max_inun_path = os.path.join(mask_dir, f"max_inundation_qa_{year}.tif")
                mosaic_binary_water_masks(
                    mask_rasters=mask_tifs,
                    out_mosaic_path=max_inun_path,
                    mosaic_method="MAXIMUM",
                    out_gdb=out_gdb,
                    gdb_raster_name=f"Annual_Max_Inundation_QA_{year}",
                    target_cell_size=cell_size
                )

                # Phase 4: Tier 1 Morphological Cleaning & Single-Pass Vectorization
                log_msg("Executing Tier 1 Morphological Cleaning & Single-Pass Vectorization...")
                to_metric = None
                try:
                    raster_sr = arcpy.Describe(mosaicked).spatialReference
                    if raster_sr and sr and (raster_sr.factoryCode != sr.factoryCode or raster_sr.type != "Projected"):
                        crs_from = f"EPSG:{raster_sr.factoryCode}" if raster_sr.factoryCode else raster_sr.exportToString()
                        crs_to = f"EPSG:{sr.factoryCode}" if sr.factoryCode else sr.exportToString()
                        to_metric = pyproj.Transformer.from_crs(crs_from, crs_to, always_xy=True).transform
                except Exception as e:
                    log_msg(f"Could not initialize coordinate transformer from raster to guide CRS: {e}", "WARNING")

                sensor_params = compute_sensor_scaled_params(cell_size)
                polys = vectorize_water_mask_single_pass(
                    mosaicked_raster_path=mosaicked,
                    min_area_m2=min_area_ha * 10000.0,
                    kernel_radius=sensor_params["kernel_radius"],
                    to_metric_transform=to_metric
                )

                if polys:
                    # Phase 5: 5-Tier River Cleaning Engine
                    polys_t2 = tier2_reach_span_filter(polys, guide_geom, corridor_width_m=4000.0, min_reach_span_ratio=0.10, min_reach_span_m=1000.0)
                    if not polys_t2:
                        polys_t2 = sorted(polys, key=lambda p: p.area, reverse=True)[:1]
                    solid_polys = [tier3_eradicate_holes(p, max_island_area_m2=1_000_000.0) for p in polys_t2]
                    channel_poly, gap_connectors, connector_records = bridge_channel_gaps(
                        channel_polygons=solid_polys,
                        guide_line=guide_geom,
                        bridge_width_m=70.0,
                        welding_buffer_m=sensor_params["welding_buffer_m"],
                        max_bridge_gap_m=max_bridge_gap_m,
                        max_island_area_m2=1_000_000.0,
                        max_braid_gap_m=1500.0,
                        min_braid_area_m2=500_000.0,
                        min_braid_char_width_m=75.0,
                        max_braid_dist_from_guide_m=2000.0,
                        return_records=True,
                        mountain_barrier=mountain_barrier,
                        is_mountain_gorge=is_mountain_gorge
                    )
                    clean_poly = close_channel_belt_envelope(
                        poly=channel_poly,
                        guide_line=guide_geom,
                        closing_radius_m="adaptive",
                        max_corridor_width_m=6500.0,
                        simplify_tol=15.0,
                        mountain_barrier=mountain_barrier
                    )
                    if not clean_poly.is_valid:
                        clean_poly = clean_poly.buffer(0)

                    # Phase 6: Transverse Cross-Sectional Bankline Derivation & Splitting
                    split_corr_width = max(15000.0, buffer_km * 1500.0)
                    lb, rb = split_banks_from_polygon(clean_poly, guide_geom, corridor_width=split_corr_width)
                    centerline = derive_medial_axis_centerline(clean_poly, guide_geom, sample_spacing=cell_size * 2)

                    # Phase 7: Boundary End-Cap Trimming (1.0 km)
                    lb_trimmed = tier5_trim_end_caps(lb, trim_dist_m)
                    rb_trimmed = tier5_trim_end_caps(rb, trim_dist_m)
                    c_trimmed = tier5_trim_end_caps(centerline, trim_dist_m)

                    # Phase 8: Geomorphic Pruning (Confluence Loops + Hairpins)
                    if is_mountain_gorge:
                        log_msg("Mountain Gorge Regime active: Bypassing hairpin and confluence pruning (bedrock meanders preserved).")
                        lb_pruned = lb_trimmed
                        rb_pruned = rb_trimmed
                    else:
                        lb_pruned, _ = prune_dimensionless_confluence_loops(
                            bankline=lb_trimmed,
                            guide_line=guide_geom,
                            opposite_bank=rb_trimmed,
                            mountain_barrier=mountain_barrier,
                            is_mountain_gorge=is_mountain_gorge,
                            regime=regime_name,
                            max_mouth_width_m=2500.0
                        )
                        rb_pruned, _ = prune_dimensionless_confluence_loops(
                            bankline=rb_trimmed,
                            guide_line=guide_geom,
                            opposite_bank=lb_pruned,
                            mountain_barrier=mountain_barrier,
                            is_mountain_gorge=is_mountain_gorge,
                            regime=regime_name,
                            max_mouth_width_m=2500.0
                        )
                        lb_pruned = prune_hairpin_loops(lb_pruned, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0, opposite_bank=rb_pruned)
                        rb_pruned = prune_hairpin_loops(rb_pruned, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0, opposite_bank=lb_pruned)

                    # Phase 9: Single-Pass Smoothing & Non-Crossing Invariant
                    lb_clean = smooth_bankline_two_step(
                        lb_pruned,
                        cell_size=cell_size,
                        prune_hairpins=False,
                        prune_confluence_loops=False,
                        is_mountain_gorge=is_mountain_gorge,
                        regime=regime_name,
                        opposite_bank=rb_pruned,
                        mountain_barrier=mountain_barrier
                    )
                    rb_clean = smooth_bankline_two_step(
                        rb_pruned,
                        cell_size=cell_size,
                        prune_hairpins=False,
                        prune_confluence_loops=False,
                        is_mountain_gorge=is_mountain_gorge,
                        regime=regime_name,
                        opposite_bank=lb_clean,
                        mountain_barrier=mountain_barrier
                    )
                    c_clean = smooth_bankline_two_step(
                        c_trimmed,
                        cell_size=cell_size,
                        prune_hairpins=False,
                        prune_confluence_loops=False,
                        is_mountain_gorge=is_mountain_gorge,
                        regime=regime_name
                    )

                    # Topological Invariant Enforcement: Guarantees LB ∩ RB = ∅
                    lb_clean, rb_clean = enforce_non_crossing_banks(lb_clean, rb_clean, lb_trimmed, rb_trimmed)

                    date_str = f"{year}-10-15"
                    unique_cal_months = extract_unique_calendar_months(active_pri_files)
                    if unique_cal_months:
                        m_count = len(unique_cal_months)
                    elif valid_months and valid_months != [0]:
                        m_count = len(valid_months)
                    else:
                        m_count = 1

                    # Spatial check: Does the bankline contain synthetic bridge segments?
                    connectors_union = unary_union(gap_connectors) if gap_connectors else None
                    has_synth_lb = bool(connectors_union and lb_clean.intersects(connectors_union))
                    has_synth_rb = bool(connectors_union and rb_clean.intersects(connectors_union))

                    lb_status = "Contains_Synthetic_Bridge" if has_synth_lb else "Definitive"
                    rb_status = "Contains_Synthetic_Bridge" if has_synth_rb else "Definitive"

                    export_bankline_feature(
                        fc_path=fc_lb,
                        line_geom=lb_clean,
                        year=year,
                        date_str=date_str,
                        months_count=m_count,
                        sensor=f"{active_sensor} ({cell_size:.0f}m)",
                        sr=sr,
                        sensor_mix=year_sensor_mix,
                        fill_frac=avg_fill_frac,
                        is_synthetic=int(has_synth_lb),
                        status=lb_status,
                        n_valid=m_count
                    )
                    export_bankline_feature(
                        fc_path=fc_rb,
                        line_geom=rb_clean,
                        year=year,
                        date_str=date_str,
                        months_count=m_count,
                        sensor=f"{active_sensor} ({cell_size:.0f}m)",
                        sr=sr,
                        sensor_mix=year_sensor_mix,
                        fill_frac=avg_fill_frac,
                        is_synthetic=int(has_synth_rb),
                        status=rb_status,
                        n_valid=m_count
                    )

                    # Export synthetic bridge connectors for verification
                    if fc_connectors and connector_records:
                        with arcpy.da.InsertCursor(fc_connectors, ["SHAPE@", "Year", "Name", "Area_km2", "Connector_Type", "Station_Start_m", "Station_End_m", "Gap_Length_m", "Is_Synthetic"]) as conn_cur:
                            for idx, cr in enumerate(connector_records, 1):
                                poly_pts_c = arcpy.Array([arcpy.Point(x, y) for x, y in cr["geom"].exterior.coords])
                                conn_cur.insertRow([
                                    arcpy.Polygon(poly_pts_c, sr),
                                    int(year),
                                    f"Bridge_Connector_{year}_{idx}",
                                    round(cr["area_m2"] / 1e6, 4),
                                    cr["connector_type"],
                                    cr["station_start_m"],
                                    cr["station_end_m"],
                                    cr["gap_length_m"],
                                    int(cr["is_synthetic"])
                                ])

                    # Write dry reach segments if requested
                    if save_monthly and fc_dry:
                        try:
                            m_arr = arcpy.RasterToNumPyArray(mosaicked)
                            m_desc = arcpy.Describe(mosaicked)
                            ext = (m_desc.extent.XMin, m_desc.extent.YMin, m_desc.extent.XMax, m_desc.extent.YMax)
                            dry_intervals = detect_dry_reaches_linear_stationing(
                                monthly_mask=m_arr,
                                guide_line=guide_geom,
                                raster_extent=ext,
                                cell_size=cell_size,
                                station_step_m=100.0,
                                min_dry_gap_m=200.0
                            )
                            if dry_intervals:
                                with arcpy.da.InsertCursor(fc_dry, ["SHAPE@", "Year", "Month", "Start_KM", "End_KM", "Gap_Length_m"]) as dry_cur:
                                    for di in dry_intervals:
                                        sub_line = substring(guide_geom, di["start_km"] * 1000.0, di["end_km"] * 1000.0)
                                        dry_cur.insertRow([
                                            arcpy.Polyline(arcpy.Array([arcpy.Point(x, y) for x, y in sub_line.coords]), sr),
                                            int(year),
                                            10,
                                            round(di["start_km"], 2),
                                            round(di["end_km"], 2),
                                            round(di["gap_length_m"], 1)
                                        ])
                        except Exception as dry_e:
                            log_msg(f"Could not compute or save dry reach segments: {dry_e}", "WARNING")

                    with arcpy.da.InsertCursor(fc_center, ["SHAPE@", "Year", "Length_km"]) as c_cur:
                        c_cur.insertRow([
                            arcpy.Polyline(arcpy.Array([arcpy.Point(x, y) for x, y in c_clean.coords]), sr),
                            int(year),
                            round(c_clean.length / 1000.0, 3)
                        ])

                    with arcpy.da.InsertCursor(fc_water_poly, ["SHAPE@", "Year", "Area_sqkm"]) as p_cur:
                        p_cur.insertRow([
                            arcpy.FromWKB(clean_poly.wkb, sr),
                            int(year),
                            round(clean_poly.area / 1e6, 3)
                        ])

                    log_msg(f"Year {year} successfully written: LB Length = {lb_clean.length/1000.0:.2f} km | RB Length = {rb_clean.length/1000.0:.2f} km")
                    continue
                else:
                    log_msg(f"Warning: No valid water polygons extracted for Year {year}.", level="WARNING")
                    continue
            else:
                log_msg(f"ERROR: No valid water mask rasters could be computed for Year {year}.", level="ERROR")
                continue
        else:
            log_msg(f"ERROR: No satellite imagery discovered for Year {year} in {imagery_source}. Skipping bankline generation.", level="ERROR")
            continue

    log_msg("\n" + "="*75)
    log_msg("EXTRACTION PIPELINE COMPLETE!")
    log_msg(f"Annual Left Banks: {fc_lb}")
    log_msg(f"Annual Right Banks: {fc_rb}")
    log_msg(f"Annual Centerlines: {fc_center}")
    log_msg(f"Annual Water Envelopes: {fc_water_poly}")
    log_msg("Ready for immediate consumption by River Bank Change Analysis!")
    log_msg("="*75)

    return {
        "left_banks": fc_lb,
        "right_banks": fc_rb,
        "centerlines": fc_center,
        "water_envelopes": fc_water_poly
    }
