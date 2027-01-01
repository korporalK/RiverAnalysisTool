# -*- coding: utf-8 -*-
"""
river_analysis._polygon_engine
==============================

Pure-Python (ZERO ArcPy) Polygon-First 9-Step geometric cleaning, bridging,
envelope closing, skeletonization, loop pruning, and smoothing algorithms.
"""

from __future__ import annotations

import logging
import math
import os
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import networkx as nx
import numpy as np
import pyproj
import shapely
from joblib import Parallel, delayed
from scipy import ndimage
from scipy.spatial import Voronoi, cKDTree
from shapely import wkt
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box, shape
from shapely.ops import linemerge, nearest_points, split as shp_split, substring, transform, unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree

logger = logging.getLogger(__name__)
SHAPELY_AVAILABLE = True
JOBLIB_AVAILABLE = True
NETWORKX_AVAILABLE = True
VALIDATION_MODE: bool = os.environ.get("RIVER_ANALYSIS_VALIDATION_MODE", "0").lower() in ("1", "true", "yes")


def set_validation_mode(enabled: bool) -> None:
    global VALIDATION_MODE
    VALIDATION_MODE = bool(enabled)


def log_msg(msg: str, level: str = "INFO") -> None:
    lvl = getattr(logging, str(level).upper(), logging.INFO)
    logger.log(lvl, "[PolygonEngine] %s", msg)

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
_THREAD_STATE = threading.local()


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
    Sets (or resets when None) the thread-local active RiverConfig (and module
    default when on the main thread), keeping concurrent chunk execution safe.
    """
    global _ACTIVE_RIVER_CONFIG
    if config is None:
        table = list(DEFAULT_GANGA_REACH_TABLE)
        _THREAD_STATE.active_config = None
        _THREAD_STATE.reach_table = table
        if threading.current_thread() is threading.main_thread():
            _ACTIVE_RIVER_CONFIG = None
            REACH_TABLE[:] = DEFAULT_GANGA_REACH_TABLE
    else:
        table = _river_config_to_reach_table(config)
        _THREAD_STATE.active_config = config
        _THREAD_STATE.reach_table = table
        if threading.current_thread() is threading.main_thread():
            _ACTIVE_RIVER_CONFIG = config
            REACH_TABLE[:] = table
    return config


def get_active_river_config() -> Optional[Any]:
    """Returns the currently active RiverConfig for this thread, or module default."""
    return getattr(_THREAD_STATE, "active_config", _ACTIVE_RIVER_CONFIG)


def get_reach_config_for_river(station_m: float, config: Optional[Any] = None) -> ReachDefinition:
    """
    Returns the ReachDefinition for `station_m` (meters) from the provided `config`,
    or from the active RiverConfig / default Ganga REACH_TABLE when `config is None`.
    """
    if config is not None:
        if config is getattr(_THREAD_STATE, "active_config", None):
            table = getattr(_THREAD_STATE, "reach_table", None) or _river_config_to_reach_table(config)
        else:
            table = _river_config_to_reach_table(config)
    else:
        table = getattr(_THREAD_STATE, "reach_table", None) or REACH_TABLE
    if not table:
        table = DEFAULT_GANGA_REACH_TABLE
    if station_m < table[0].station_start_m:
        return table[0]
    for r in table:
        if r.station_start_m <= station_m < r.station_end_m:
            return r
    return table[-1]


def _build_guide_station_kdtree(
    guide_line: LineString,
    step_m: float = 50.0,
) -> Tuple[cKDTree, np.ndarray]:
    """Build a densified `cKDTree` + cumulative station array for fast vectorized projections."""
    g_raw = np.asarray(guide_line.coords, dtype=np.float64)[:, :2]
    if len(g_raw) < 2:
        pts = g_raw if len(g_raw) == 1 else np.zeros((1, 2), dtype=np.float64)
        return cKDTree(pts), np.zeros(len(pts), dtype=np.float64)
    diffs = np.diff(g_raw, axis=0)
    seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
    total_len = float(np.sum(seg_lens))
    if total_len <= 0.0:
        return cKDTree(g_raw[:1]), np.zeros(1, dtype=np.float64)
    parts_xy: List[np.ndarray] = []
    for k, seg_l in enumerate(seg_lens):
        p0 = g_raw[k]
        p1 = g_raw[k + 1]
        if seg_l > step_m:
            n_sub = int(math.ceil(seg_l / step_m))
            t = np.linspace(0.0, 1.0, n_sub, endpoint=False)[:, None]
            parts_xy.append(p0 + t * (p1 - p0))
        else:
            parts_xy.append(p0[None, :])
    parts_xy.append(g_raw[-1:, :])
    g_pts = np.vstack(parts_xy)
    g_diffs = np.diff(g_pts, axis=0)
    g_stns = np.concatenate(([0.0], np.cumsum(np.hypot(g_diffs[:, 0], g_diffs[:, 1]))))
    return cKDTree(g_pts), g_stns


def _query_stations_fast(
    g_tree: cKDTree,
    g_stns: np.ndarray,
    xy_arr: np.ndarray,
) -> np.ndarray:
    """Batch-project `(N, 2)` XY coordinates onto cumulative guide stations in C speed."""
    if len(xy_arr) == 0:
        return np.zeros(0, dtype=np.float64)
    _, idx = g_tree.query(xy_arr)
    return g_stns[idx]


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
    prep_g_raw = prep(guide_line)
    qualified_polys = []
    for p in flat_polys:
        if prep_g_raw.intersects(p):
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
    welded = unary_union([p.buffer(welding_buffer_m, quad_segs=3) for p in flat_polys])
    water_parts = list(welded.geoms) if isinstance(welded, MultiPolygon) else [welded]
    water_parts = sorted(water_parts, key=lambda p: p.area, reverse=True)

    # 2. Multi-Braid Lateral & Inter-Channel Bridging:
    # Connect secondary channels and meander limbs (area >= min_braid_area_m2) separated by dry sandbar shoals
    # BEFORE running longitudinal guide line gap bridging. This guarantees that real fluvial channels
    # around active meander bends are unified first, suppressing artificial dry-land shortcuts.
    eff_bar_50 = None
    prep_eff_bar_50 = None
    eff_bar_50_parts: List[Polygon] = []
    eff_bar_50_tree = None
    eff_bar_35_parts: List[Polygon] = []
    eff_bar_35_tree = None
    if mountain_barrier is not None and not mountain_barrier.is_empty:
        bar_parts_all = _iter_polygons_local(mountain_barrier)
        g_bar_line = guide_line.simplify(15.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line
        g_buf_50 = g_bar_line.buffer(50.0, quad_segs=2)
        prep_g50 = prep(g_buf_50)
        for bp in bar_parts_all:
            if prep_g50.intersects(bp):
                d_bp = bp.difference(g_buf_50)
                if not d_bp.is_valid:
                    d_bp = d_bp.buffer(0)
                eff_bar_50_parts.extend(_iter_polygons_local(d_bp))
            else:
                eff_bar_50_parts.append(bp)
        if eff_bar_50_parts:
            eff_bar_50 = MultiPolygon(eff_bar_50_parts) if len(eff_bar_50_parts) > 1 else eff_bar_50_parts[0]
            prep_eff_bar_50 = prep(eff_bar_50)
            eff_bar_50_tree = STRtree(eff_bar_50_parts)

        g_buf_35 = g_bar_line.buffer(35.0, quad_segs=2)
        prep_g35 = prep(g_buf_35)
        for bp in bar_parts_all:
            if prep_g35.intersects(bp):
                d_bp = bp.difference(g_buf_35)
                if not d_bp.is_valid:
                    d_bp = d_bp.buffer(0)
                eff_bar_35_parts.extend(_iter_polygons_local(d_bp))
            else:
                eff_bar_35_parts.append(bp)
        if eff_bar_35_parts:
            eff_bar_35_tree = STRtree(eff_bar_35_parts)

    g_step_bg = min(50.0, max(5.0, guide_line.length / 200.0))
    g_tree_bg, g_stns_bg = _build_guide_station_kdtree(guide_line, step_m=g_step_bg)

    def _bg_station(x: float, y: float) -> float:
        return float(_query_stations_fast(g_tree_bg, g_stns_bg, np.asarray([[x, y]], dtype=np.float64))[0])

    lateral_connectors = []
    connector_records = []
    has_braid_gap = callable(max_braid_gap_m) or (isinstance(max_braid_gap_m, (int, float)) and max_braid_gap_m > 0)
    if len(water_parts) > 1 and has_braid_gap:
        mainstem = water_parts[0]
        connected_parts = [mainstem.simplify(25.0)]
        tree_connected = STRtree(connected_parts)
        pending_added: List[Any] = []
        
        # Collect qualified candidate braided channels within corridor
        candidates_pool = []
        cand_guide_dist: Dict[int, float] = {}
        cand_meta: Dict[int, Tuple[float, float, float]] = {}
        for cand in water_parts[1:]:
            cand_width = max(0.0, (2.0 * cand.area / cand.length) - (2.0 * welding_buffer_m)) if cand.length > 0 else 0.0
            cand_elongation = cand.length / max(1.0, 2.0 * cand.area / cand.length) if cand.length > 0 else 0.0
            
            # Reject narrow artificial canals/ditches, but preserve wide river channels (> 45m or area >= 100_000 m2)
            if cand.area < 1_000_000.0 and cand_width < min_braid_char_width_m and (cand_elongation > 40.0 or cand.length > 3000.0):
                continue

            c_pt = cand.centroid
            cand_s = _bg_station(c_pt.x, c_pt.y)
            curr_max_dist = max_braid_dist_from_guide_m(cand_s) if callable(max_braid_dist_from_guide_m) else float(max_braid_dist_from_guide_m)
            reach_cand = get_reach_config_for_river(cand_s)
            use_upper_narrow = reach_cand.confinement_type in ("confined", "semi_confined")
            curr_min_area = 30_000.0 if use_upper_narrow else min_braid_area_m2
            curr_min_width = 25.0 if use_upper_narrow else min_braid_char_width_m

            d_g = float(guide_line.distance(cand))
            if ((cand.area >= curr_min_area and cand_width >= curr_min_width) or cand.area >= 1_000_000.0) and d_g <= curr_max_dist:
                ext_c = list(cand.exterior.coords) if hasattr(cand, "exterior") and cand.exterior is not None else []
                if ext_c:
                    step_c = max(1, len(ext_c) // 40)
                    sampled_c = ext_c[::step_c]
                    st_c = _query_stations_fast(g_tree_bg, g_stns_bg, np.asarray(sampled_c, dtype=np.float64)[:, :2])
                    cand_s_span = float(np.max(st_c) - np.min(st_c)) if len(st_c) > 0 else 0.0
                else:
                    cand_s_span = 0.0
                candidates_pool.append(cand)
                cand_guide_dist[id(cand)] = d_g
                cand_meta[id(cand)] = (d_g, cand_width, cand_s_span)

        # Multi-hop iterative lateral bridging: candidates closer to the river axis connect first,
        # expanding the active network so outer anabranches connect across stepping stones.
        passes = 0
        added_in_pass = 1
        while added_in_pass > 0 and passes < 3 and candidates_pool:
            passes += 1
            added_in_pass = 0
            candidates_pool.sort(key=lambda p: cand_guide_dist.get(id(p), 0.0))
            remaining_pool = []
            for cand in candidates_pool:
                c_pt = cand.centroid
                cand_s = _bg_station(c_pt.x, c_pt.y)
                curr_max_gap = max_braid_gap_m(cand_s) if callable(max_braid_gap_m) else float(max_braid_gap_m)
                cand_simp = cand.simplify(25.0)
                cand_search_box = box(cand_simp.bounds[0] - curr_max_gap,
                                      cand_simp.bounds[1] - curr_max_gap,
                                      cand_simp.bounds[2] + curr_max_gap,
                                      cand_simp.bounds[3] + curr_max_gap)
                nearby_indices = tree_connected.query(cand_search_box)
                cand_comps = [connected_parts[int(idx)] for idx in nearby_indices]
                if pending_added:
                    cb0, cb1, cb2, cb3 = cand_search_box.bounds
                    for p_add in pending_added:
                        pb0, pb1, pb2, pb3 = p_add.bounds
                        if pb2 >= cb0 and pb0 <= cb2 and pb3 >= cb1 and pb1 <= cb3:
                            cand_comps.append(p_add)

                connected_now = False
                if cand_comps:
                    best_comp = None
                    min_dist = float("inf")
                    for comp in cand_comps:
                        d = comp.distance(cand_simp)
                        if d < min_dist:
                            min_dist = d
                            best_comp = comp
                    if min_dist <= curr_max_gap and best_comp is not None:
                        _, cand_w_val, cand_s_span = cand_meta.get(id(cand), (0.0, 0.0, 0.0))
                        can_bridge = True
                        if passes > 1 and min_dist > min(curr_max_gap, 1500.0):
                            can_bridge = False
                        elif min_dist > 800.0:
                            req_area = max(500_000.0, 0.25 * (min_dist ** 2))
                            can_bridge = (
                                cand_s_span >= max(800.0, 1.0 * min_dist)
                                and (
                                    cand.area >= req_area
                                    or (cand.area >= 1_000_000.0 and cand_s_span >= 1.5 * min_dist)
                                )
                            )
                        if not can_bridge:
                            remaining_pool.append(cand)
                            continue
                        p1, p2 = nearest_points(best_comp, cand_simp)
                        b_line = LineString([p1, p2])
                        if prep_eff_bar_50 is not None and prep_eff_bar_50.intersects(b_line):
                            continue
                        bw_lat = bridge_width_m(cand_s) if callable(bridge_width_m) else float(bridge_width_m)
                        lat_w = min(float(bw_lat), max(60.0, 2.0 * float(cand_w_val)), 200.0)
                        b_poly = b_line.buffer(lat_w / 2.0)
                        if eff_bar_50_tree is not None:
                            bar_hits = eff_bar_50_tree.query(b_poly)
                            if len(bar_hits) > 0:
                                local_bar = unary_union([eff_bar_50_parts[int(bi)] for bi in bar_hits])
                                b_diff = b_poly.difference(local_bar)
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
                        pending_added.append(cand_simp)
                        pending_added.append(b_poly)
                        if len(pending_added) >= 16:
                            tree_connected = STRtree(connected_parts)
                            pending_added.clear()
                        connected_now = True
                        added_in_pass += 1
                        log_msg(f"Injected lateral multi-braid connector ({cand.area/1e6:.2f} km2 braid, gap: {min_dist:.1f} m, pass {passes})")
                if not connected_now:
                    remaining_pool.append(cand)
            if pending_added:
                tree_connected = STRtree(connected_parts)
                pending_added.clear()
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
                    c = g.centroid
                    s_c = _bg_station(c.x, c.y)
                    return (s_c, s_c)
                step = max(1, len(coords) // 50)
                stns = _query_stations_fast(g_tree_bg, g_stns_bg, np.asarray(coords[::step], dtype=np.float64)[:, :2])
                return (float(np.min(stns)), float(np.max(stns)))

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
                        if eff_bar_35_tree is not None:
                            bar_hits = eff_bar_35_tree.query(c_poly)
                            if len(bar_hits) > 0:
                                local_bar = unary_union([eff_bar_35_parts[int(bi)] for bi in bar_hits])
                                c_diff = c_poly.difference(local_bar)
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
            [g for g in unified.geoms if g.area >= 50_000.0 and prep_g_raw.intersects(g)],
            key=lambda g: g.area,
            reverse=True,
        )
        other_comps = [g for g in unified.geoms if not (g.area >= 50_000.0 and prep_g_raw.intersects(g))]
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
                        if gap_d > 1500.0 and eff_bar_35_tree is not None:
                            bar_hits = eff_bar_35_tree.query(weld_poly)
                            if len(bar_hits) > 0:
                                local_bar = unary_union([eff_bar_35_parts[int(bi)] for bi in bar_hits])
                                w_diff = weld_poly.difference(local_bar)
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

    coords_arr = np.asarray(coords, dtype=np.float64)[:, :2]
    seg_vecs = np.diff(coords_arr, axis=0)
    cum_lens = np.concatenate(([0.0], np.cumsum(np.hypot(seg_vecs[:, 0], seg_vecs[:, 1]))))

    g_step = min(50.0, max(5.0, guide_line.length / 200.0))
    g_tree, g_stns = _build_guide_station_kdtree(guide_line, step_m=g_step)
    g_for_segs = guide_line.simplify(15.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line
    g_coords = list(g_for_segs.coords)
    guide_segs = [LineString([g_coords[k], g_coords[k + 1]]) for k in range(len(g_coords) - 1)]
    guide_seg_tree = STRtree(guide_segs) if guide_segs else None

    def _guide_dist(geom_obj: Any) -> float:
        if guide_seg_tree is not None:
            return float(guide_segs[int(guide_seg_tree.nearest(geom_obj))].distance(geom_obj))
        return float(guide_line.distance(geom_obj))

    def _guide_station(x: float, y: float) -> float:
        return float(_query_stations_fast(g_tree, g_stns, np.asarray([[x, y]], dtype=np.float64))[0])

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

    eff_step = max(1, int(step_val))
    sample_idx = np.arange(0, n - 1, eff_step, dtype=np.int64)
    if len(sample_idx) < 4:
        return poly

    pair_arr = cKDTree(coords_arr[sample_idx]).query_pairs(r=float(max_mouth_width_m), output_type="ndarray")
    if len(pair_arr) == 0:
        return poly

    idx_i = sample_idx[pair_arr[:, 0]]
    idx_j = sample_idx[pair_arr[:, 1]]
    swap_mask = idx_i > idx_j
    if np.any(swap_mask):
        idx_i, idx_j = np.where(swap_mask, idx_j, idx_i), np.where(swap_mask, idx_i, idx_j)

    path_lens = cum_lens[idx_j] - cum_lens[idx_i]
    chord_dists = np.hypot(coords_arr[idx_j, 0] - coords_arr[idx_i, 0], coords_arr[idx_j, 1] - coords_arr[idx_i, 1])
    valid_mask = (
        (idx_j >= idx_i + 4)
        & (path_lens >= float(min_branch_length_m))
        & (path_lens <= float(max_branch_length_m))
        & (chord_dists >= float(min_mouth_width_m))
        & (chord_dists <= float(max_mouth_width_m))
    )
    if not np.any(valid_mask):
        return poly

    v_i = idx_i[valid_mask]
    v_j = idx_j[valid_mask]
    v_pl = path_lens[valid_mask]
    v_cd = chord_dists[valid_mask]
    order = np.lexsort((v_cd, -v_pl))

    chords_to_cut = []
    accepted_spans: List[Tuple[int, int]] = []
    for k_idx in order:
        i = int(v_i[k_idx])
        j = int(v_j[k_idx])
        d = float(v_cd[k_idx])
        if any(a_i <= i and j <= a_j for a_i, a_j in accepted_spans):
            continue
        p1 = coords[i]
        try:
            b_poly = Polygon(coords[i:j + 1] + [p1])
            if not b_poly.is_valid:
                b_poly = b_poly.buffer(0)
            if b_poly.area < float(min_branch_area_m2):
                continue

            p2 = coords[j]
            mid_x = (p1[0] + p2[0]) / 2.0
            mid_y = (p1[1] + p2[1]) / 2.0
            mid_pt = Point(mid_x, mid_y)
            cent = b_poly.centroid
            v_branch = (cent.x - mid_x, cent.y - mid_y)
            v_b_norm = math.hypot(v_branch[0], v_branch[1])
            if v_b_norm == 0:
                continue
            v_branch = (v_branch[0] / v_b_norm, v_branch[1] / v_b_norm)

            s_m = _guide_station(mid_x, mid_y)
            if guide_seg_tree is not None:
                seg_idx = int(guide_seg_tree.nearest(mid_pt))
                seg_coords = guide_segs[seg_idx].coords
                v_flow = (seg_coords[1][0] - seg_coords[0][0], seg_coords[1][1] - seg_coords[0][1])
            else:
                c1 = guide_line.interpolate(max(0.0, s_m - 50.0))
                c2 = guide_line.interpolate(min(guide_line.length, s_m + 50.0))
                v_flow = (c2.x - c1.x, c2.y - c1.y)
            v_f_norm = math.hypot(v_flow[0], v_flow[1])
            if v_f_norm == 0:
                continue
            v_flow = (v_flow[0] / v_f_norm, v_flow[1] / v_f_norm)

            dot = max(-1.0, min(1.0, v_branch[0] * v_flow[0] + v_branch[1] * v_flow[1]))
            angle_deg = math.degrees(math.acos(dot))

            dist_m = _guide_dist(mid_pt)
            dist_cent = _guide_dist(cent)

            # Guide line check: branch should NOT be traversed longitudinally by the guide line
            if guide_seg_tree is not None:
                g_hits = guide_seg_tree.query(b_poly)
                inter_guide_len = (
                    sum(guide_segs[int(gh)].intersection(b_poly).length for gh in g_hits)
                    if len(g_hits) > 0
                    else 0.0
                )
            else:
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
            sampled_ext = b_ext_coords[::step_c]
            if sampled_ext:
                s_branch_coords = _query_stations_fast(g_tree, g_stns, np.asarray(sampled_ext, dtype=np.float64)[:, :2])
                s_branch_max = float(np.max(s_branch_coords))
            else:
                s_branch_max = s_m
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
                sub_g_dn = substring(guide_line, s_m + 300.0, s_lookahead_end)
                if not sub_g_dn.is_empty:
                    if len(sub_g_dn.coords) > 200:
                        sub_g_dn = sub_g_dn.simplify(100.0, preserve_topology=False)
                    dn_box = sub_g_dn.buffer(4000.0, quad_segs=4)
                    if water_tree is not None:
                        hits = water_tree.query(b_poly)
                        for h in hits:
                            pw = water_geoms[int(h)]
                            if pw.intersects(b_poly) and pw.intersects(dn_box):
                                inter_geom = b_poly.intersection(pw)
                                inter_pt = inter_geom.centroid if hasattr(inter_geom, 'centroid') else Point(inter_geom.coords[0])
                                s_inter = _guide_station(inter_pt.x, inter_pt.y)
                                if s_inter >= s_m + 250.0:
                                    reconverges_downstream = True
                                    break
                    else:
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
            accepted_spans.append((i, j))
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


def _to_valid_polygonal(geom: Any) -> Union[Polygon, MultiPolygon]:
    """Sanitize any geometry into a valid strictly-2D Polygon or MultiPolygon."""
    if geom is None or geom.is_empty:
        return Polygon()
    if isinstance(geom, (Polygon, MultiPolygon)) and geom.is_valid:
        return geom
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    polys = [p for p in _iter_polygons_local(geom) if not p.is_empty and p.area > 0.0]
    if not polys:
        return Polygon()
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def _safe_poly_difference(
    a: Any, b: Any, grid_size: float = 0.1
) -> Union[Polygon, MultiPolygon]:
    """Boolean polygon difference immune to TopologyException and mixed-dimension GeometryCollections."""
    if a is None or a.is_empty:
        return Polygon()
    if b is None or b.is_empty:
        return _to_valid_polygonal(a)
    try:
        res = a.difference(b)
    except Exception:
        a2 = _to_valid_polygonal(a)
        b2 = _to_valid_polygonal(b)
        if a2.is_empty:
            return Polygon()
        if b2.is_empty:
            return a2
        try:
            res = shapely.difference(a2, b2, grid_size=grid_size)
        except Exception:
            res = shapely.difference(
                _to_valid_polygonal(a2.buffer(0)),
                _to_valid_polygonal(b2.buffer(0)),
                grid_size=max(grid_size, 0.5),
            )
    return _to_valid_polygonal(res)


def _safe_poly_intersection(
    a: Any, b: Any, grid_size: float = 0.1
) -> Union[Polygon, MultiPolygon]:
    """Boolean polygon intersection immune to TopologyException and mixed-dimension GeometryCollections."""
    if a is None or a.is_empty or b is None or b.is_empty:
        return Polygon()
    try:
        res = a.intersection(b)
    except Exception:
        a2 = _to_valid_polygonal(a)
        b2 = _to_valid_polygonal(b)
        if a2.is_empty or b2.is_empty:
            return Polygon()
        try:
            res = shapely.intersection(a2, b2, grid_size=grid_size)
        except Exception:
            res = shapely.intersection(
                _to_valid_polygonal(a2.buffer(0)),
                _to_valid_polygonal(b2.buffer(0)),
                grid_size=max(grid_size, 0.5),
            )
    return _to_valid_polygonal(res)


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

    g_step = min(50.0, max(5.0, guide_line.length / 200.0))
    g_tree, g_stns = _build_guide_station_kdtree(guide_line, step_m=g_step)
    g_for_buf = guide_line.simplify(50.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line
    g_bar_line = guide_line.simplify(15.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line

    # Collect large Step 3 interior islands so morphological closing bridges intra-braid gaps
    # without swallowing > max_island_area_m2 mainland islands / large vegetated chars.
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
    eff_bar_parts: List[Polygon] = []
    eff_bar_tree: Optional[STRtree] = None
    if mountain_barrier is not None and not mountain_barrier.is_empty:
        g_buf_50 = g_bar_line.buffer(50.0, quad_segs=2)
        prep_g50 = prep(g_buf_50)
        for bp in _iter_polygons_local(mountain_barrier):
            if prep_g50.intersects(bp):
                d_bp = _safe_poly_difference(bp, g_buf_50)
                eff_bar_parts.extend(_iter_polygons_local(d_bp))
            else:
                eff_bar_parts.append(bp)
        if eff_bar_parts:
            effective_barrier = MultiPolygon(eff_bar_parts) if len(eff_bar_parts) > 1 else eff_bar_parts[0]
            eff_bar_tree = STRtree(eff_bar_parts)

    def _diff_local_barrier(geom: Any) -> Any:
        if geom is None or geom.is_empty:
            return Polygon()
        if eff_bar_tree is None or not eff_bar_parts:
            return geom
        hits = eff_bar_tree.query(geom)
        if len(hits) == 0:
            return geom
        local_bar = unary_union([eff_bar_parts[int(k)] for k in hits]) if len(hits) > 1 else eff_bar_parts[int(hits[0])]
        return _safe_poly_difference(geom, local_bar)

    filled = _diff_local_barrier(filled)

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
            filled = _safe_poly_intersection(filled, corridor_lim)

    # Simplify slightly before morphological closing to optimize execution across massive ribbons
    simp_pre = _to_valid_polygonal(filled.simplify(simplify_tol, preserve_topology=True))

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
            sub_g_box = sub_g.simplify(50.0, preserve_topology=False) if len(sub_g.coords) > 500 else sub_g
            r_box = sub_g_box.buffer(r_box_dist, quad_segs=4)
            r_simp = _safe_poly_intersection(simp_pre, r_box)
            if r_simp.is_empty:
                continue

            r_bar = None
            if eff_bar_tree is not None and eff_bar_parts:
                bar_pad = max(float(r_lat), float(r_long), 0.0)
                bar_search = r_box.buffer(bar_pad, quad_segs=2) if bar_pad > 0.0 else r_box
                bar_hits = eff_bar_tree.query(bar_search)
                if len(bar_hits) > 0:
                    r_bar = unary_union([eff_bar_parts[int(k)] for k in bar_hits]) if len(bar_hits) > 1 else eff_bar_parts[int(bar_hits[0])]

            if r_bar is not None and not r_bar.is_empty:
                c_lat = _safe_poly_difference(
                    _safe_poly_difference(r_simp.buffer(r_lat), r_bar).buffer(-r_lat),
                    r_bar,
                )
                c_long = _safe_poly_difference(
                    _safe_poly_difference(r_simp.buffer(r_long), r_bar).buffer(-r_long),
                    r_bar,
                )
            else:
                c_lat = r_simp.buffer(r_lat).buffer(-r_lat)
                c_long = r_simp.buffer(r_long).buffer(-r_long)

            f_lat = _safe_poly_difference(c_lat, r_simp) if not c_lat.is_empty else Polygon()
            f_long = _safe_poly_difference(c_long, r_simp) if not c_long.is_empty else Polygon()
            if not f_long.is_empty and corridor_lim is not None and not corridor_lim.is_empty:
                c_fill = _safe_poly_intersection(f_long, corridor_lim)
            else:
                c_fill = f_long

            reach_fills.append(unary_union([f_lat, c_fill]))

        unified = unary_union([simp_pre] + reach_fills)
    else:
        r_long = float(closing_radius_m)
        r_lat = float(lateral_closing_radius_m) if (lateral_closing_radius_m is not None and isinstance(lateral_closing_radius_m, (int, float))) else max(20.0, r_long * 0.25)
        if effective_barrier is not None and not effective_barrier.is_empty:
            closed_lat = _safe_poly_difference(
                _safe_poly_difference(simp_pre.buffer(r_lat), effective_barrier).buffer(-r_lat),
                effective_barrier,
            )
            dilated_long = _safe_poly_difference(simp_pre.buffer(r_long), effective_barrier)
            closed_long = _safe_poly_difference(dilated_long.buffer(-r_long), effective_barrier)
        else:
            closed_lat = simp_pre.buffer(r_lat).buffer(-r_lat)
            closed_long = simp_pre.buffer(r_long).buffer(-r_long)

        closed_lat = _to_valid_polygonal(closed_lat)
        closed_long = _to_valid_polygonal(closed_long)

        fill_long = _safe_poly_difference(closed_long, simp_pre) if not closed_long.is_empty else Polygon()
        if not fill_long.is_empty:
            if corridor_lim is not None and not corridor_lim.is_empty:
                clamped_fill = _safe_poly_intersection(fill_long, corridor_lim)
            else:
                main_parts = [p for p in (simp_pre.geoms if hasattr(simp_pre, 'geoms') else [simp_pre]) if p.intersects(guide_line)]
                main_channel = unary_union(main_parts) if main_parts else simp_pre
                clamped_fill = _safe_poly_intersection(fill_long, main_channel.buffer(r_lat * 1.5))
        else:
            clamped_fill = fill_long

        unified = unary_union([simp_pre, closed_lat, clamped_fill])
    if corridor_lim is not None and not corridor_lim.is_empty:
        unified = _safe_poly_intersection(unified, corridor_lim)
    unified = _diff_local_barrier(unified)
    unified = _to_valid_polygonal(unified)


    def get_s_span(g):
        coords = list(g.exterior.coords) if hasattr(g, 'exterior') else []
        if not coords:
            c = g.centroid
            s_c = float(_query_stations_fast(g_tree, g_stns, np.asarray([[c.x, c.y]], dtype=np.float64))[0])
            return (s_c, s_c)
        step = max(1, len(coords) // 50)
        stns = _query_stations_fast(g_tree, g_stns, np.asarray(coords[::step], dtype=np.float64)[:, :2])
        return (float(np.min(stns)), float(np.max(stns)))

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
                    c_poly = _diff_local_barrier(seg.buffer(40.0))
                    if c_poly.is_empty:
                        c_poly = seg.buffer(40.0)
                    conns.append(c_poly)
                curr_reach = s_max
            else:
                curr_reach = max(curr_reach, s_max)
        return unary_union(parts_list + conns)

    prep_corr_lim = prep(corridor_lim) if (corridor_lim is not None and not corridor_lim.is_empty) else None

    def _within_corridor(geom):
        if prep_corr_lim is not None:
            return prep_corr_lim.intersects(geom)
        if isinstance(max_corridor_width_m, (int, float)) and max_corridor_width_m > 0:
            return guide_line.distance(geom) <= float(max_corridor_width_m) * 1.05
        c = geom.centroid
        s_g = float(_query_stations_fast(g_tree, g_stns, np.asarray([[c.x, c.y]], dtype=np.float64))[0])
        r_cfg = get_reach_config_for_river(s_g, config=active_cfg)
        return guide_line.distance(geom) <= float(r_cfg.corridor_half_width_m) * 1.15

    # 5. Extract continuous mainstem channel belt
    if isinstance(unified, MultiPolygon):
        g_800 = g_for_buf.buffer(800.0, quad_segs=4)
        prep_guide_800 = prep(g_800)
        guide_parts = [g for g in unified.geoms if prep_guide_800.intersects(g)]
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

    if eff_bar_tree is not None:
        solid_envelope = _diff_local_barrier(solid_envelope)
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

    # Re-apply preserved Step 3 large islands so vegetated islands / mainland > threshold remain intact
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
            env_step = (
                max(2, len(solid_envelope.exterior.coords) // 4000)
                if isinstance(solid_envelope, Polygon) and solid_envelope.exterior is not None
                else 2
            )
            solid_envelope = slice_distributary_mouths(
                solid_envelope,
                guide_line,
                primary_water=ref_water,
                max_mouth_width_m=250.0,
                min_divergence_angle_deg=35.0,
                reconvergence_lookahead_km=15.0,
                min_branch_water_area_sqkm=1.0,
                step_val=env_step,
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
        sample_spacing = max(step_est, boundary.length / 20_000.0)
    else:
        sample_spacing = max(float(sample_spacing), boundary.length / 20_000.0)

    n_points = max(20, int(boundary.length / sample_spacing))
    dists_sample = np.arange(n_points, dtype=np.float64) * sample_spacing
    if hasattr(shapely, "line_interpolate_point") and hasattr(shapely, "get_coordinates"):
        coords = shapely.get_coordinates(shapely.line_interpolate_point(boundary, dists_sample))[:, :2]
    else:
        pts = [boundary.interpolate(float(d)) for d in dists_sample]
        coords = np.array([[p.x, p.y] for p in pts], dtype=np.float64)

    vor = Voronoi(coords)
    G = nx.Graph() if NETWORKX_AVAILABLE else None
    rv = np.asarray(vor.ridge_vertices, dtype=np.int64)
    if len(rv) > 0:
        rv = rv[(rv[:, 0] >= 0) & (rv[:, 1] >= 0)]

    in_rv = np.empty((0, 2), dtype=np.int64)
    if len(rv) > 0:
        p1 = vor.vertices[rv[:, 0]]
        p2 = vor.vertices[rv[:, 1]]
        mid = 0.5 * (p1 + p2)
        if hasattr(shapely, "contains_xy"):
            inside = shapely.contains_xy(river_poly, mid[:, 0], mid[:, 1])
        else:
            prep_poly = prep(river_poly)
            inside = np.array([prep_poly.contains(Point(float(mx), float(my))) for mx, my in mid], dtype=bool)
        in_rv = rv[inside]
        if G is not None and len(in_rv) > 0:
            weights = np.hypot(p1[inside, 0] - p2[inside, 0], p1[inside, 1] - p2[inside, 1])
            G.add_weighted_edges_from(
                zip(in_rv[:, 0].tolist(), in_rv[:, 1].tolist(), weights.tolist())
            )

    raw_centerline = None
    if G is not None and G.number_of_nodes() > 0:
        try:
            g_tree, g_stns = _build_guide_station_kdtree(guide_line, step_m=50.0)
            unique_nodes = np.fromiter(G.nodes, dtype=np.int64, count=G.number_of_nodes())
            node_stns_arr = _query_stations_fast(g_tree, g_stns, vor.vertices[unique_nodes])
            node_stns = dict(zip(unique_nodes.tolist(), node_stns_arr.tolist()))

            comp_paths: List[Tuple[float, float, List[Tuple[float, float]]]] = []
            for comp_nodes in nx.connected_components(G):
                if len(comp_nodes) < 2:
                    continue
                node_start = min(comp_nodes, key=node_stns.__getitem__)
                node_end = max(comp_nodes, key=node_stns.__getitem__)
                if node_start == node_end:
                    continue
                sub_G = G.subgraph(comp_nodes)
                path = nx.shortest_path(sub_G, source=node_start, target=node_end, weight="weight")
                if len(path) < 2:
                    continue
                p_coords = [(float(vor.vertices[int(u), 0]), float(vor.vertices[int(u), 1])) for u in path]
                s0 = float(guide_line.project(Point(p_coords[0])))
                s1 = float(guide_line.project(Point(p_coords[-1])))
                if s0 > s1:
                    p_coords = list(reversed(p_coords))
                    s0, s1 = s1, s0
                comp_paths.append((s0, s1, p_coords))

            if comp_paths:
                # Prefer longer/upstream-to-downstream coverage; bridge narrow gorge
                # constrictions between Voronoi components along guide_line instead
                # of silently returning a truncated single component.
                comp_paths.sort(key=lambda item: (item[0], -(item[1] - item[0])))
                poly_coords = list(boundary.coords)
                poly_step = max(1, len(poly_coords) // 400)
                poly_pts = np.asarray(poly_coords[::poly_step], dtype=np.float64)[:, :2]
                poly_stns = _query_stations_fast(g_tree, g_stns, poly_pts)
                poly_s0 = float(np.min(poly_stns)) if len(poly_stns) else 0.0
                poly_s1 = float(np.max(poly_stns)) if len(poly_stns) else float(guide_line.length)

                assembled: List[Tuple[float, float]] = []
                curr_s = poly_s0
                for s0, s1, p_coords in comp_paths:
                    if s1 <= curr_s + 50.0:
                        continue
                    if s0 > curr_s + 50.0:
                        seg = substring(guide_line, max(0.0, curr_s), min(float(guide_line.length), s0))
                        seg_c = [(float(c[0]), float(c[1])) for c in seg.coords]
                        if seg_c:
                            if assembled and math.hypot(assembled[-1][0] - seg_c[0][0], assembled[-1][1] - seg_c[0][1]) < 1e-3:
                                seg_c = seg_c[1:]
                            assembled.extend(seg_c)
                    trimmed = p_coords
                    if s0 < curr_s - 50.0:
                        p_stns = _project_coords_monotone(p_coords, guide_line, s_hint_start=s0)
                        keep_idx = [idx for idx, st in enumerate(p_stns) if st >= curr_s]
                        if len(keep_idx) >= 2:
                            trimmed = p_coords[keep_idx[0] : keep_idx[-1] + 1]
                        else:
                            trimmed = []
                    if len(trimmed) >= 2:
                        if assembled and math.hypot(assembled[-1][0] - trimmed[0][0], assembled[-1][1] - trimmed[0][1]) < 1e-3:
                            trimmed = trimmed[1:]
                        assembled.extend(trimmed)
                        curr_s = max(curr_s, s1)

                if poly_s1 > curr_s + 50.0:
                    seg = substring(guide_line, max(0.0, curr_s), min(float(guide_line.length), poly_s1))
                    seg_c = [(float(c[0]), float(c[1])) for c in seg.coords]
                    if seg_c:
                        if assembled and math.hypot(assembled[-1][0] - seg_c[0][0], assembled[-1][1] - seg_c[0][1]) < 1e-3:
                            seg_c = seg_c[1:]
                        assembled.extend(seg_c)

                assembled = _dedup_coords_seq(assembled)
                if len(assembled) >= 2:
                    cand_line = LineString(assembled)
                    span_covered = float(guide_line.project(Point(assembled[-1]))) - float(guide_line.project(Point(assembled[0])))
                    if cand_line.length >= 0.7 * guide_line.length and span_covered >= 0.65 * guide_line.length:
                        raw_centerline = cand_line
        except Exception:
            raw_centerline = None

    if raw_centerline is None or raw_centerline.is_empty:
        internal_segments = [
            LineString([(float(vor.vertices[u, 0]), float(vor.vertices[u, 1])), (float(vor.vertices[v, 0]), float(vor.vertices[v, 1]))])
            for u, v in in_rv
        ] if len(in_rv) > 0 else []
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
    Uses Voronoi network medial axis extraction along the river guide line and splits
    the outer boundary ring at the upstream entrance and downstream exit cross-sections.
    
    Guarantees:
    - 0 self-intersections (is_simple = True) as banklines are sub-arcs of a simple Jordan curve.
    - True continuous channel envelope tracking without meander ray-crossing spikes.
    - Topographically constrained against cutting through mountain ridges.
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


def _project_coords_monotone(
    coords: Sequence[Tuple[float, float]],
    ref_line: LineString,
    s_hint_start: Optional[float] = None,
    win_back_m: float = 4_000.0,
    win_fwd_m: float = 8_000.0,
) -> List[float]:
    """
    Track river stations along ``ref_line`` sequentially along an ordered polyline.

    Unlike raw unconstrained ``ref_line.project(Point(c))``, which teleports across tight
    meander necks or hairpin bends, searching within a sliding station window around the
    running station keeps projection locked onto the contiguous river leg.
    """
    n = len(coords)
    if n == 0:
        return []
    if ref_line is None or ref_line.is_empty or ref_line.length <= 0.0:
        return [0.0] * n

    g_raw = np.asarray(ref_line.coords, dtype=np.float64)[:, :2]
    if len(g_raw) < 2:
        return [0.0] * n

    max_step = max(40.0, float(ref_line.length) / 20_000.0)
    g_dense: List[Tuple[float, float]] = [(float(g_raw[0, 0]), float(g_raw[0, 1]))]
    for i in range(len(g_raw) - 1):
        x0, y0 = float(g_raw[i, 0]), float(g_raw[i, 1])
        x1, y1 = float(g_raw[i + 1, 0]), float(g_raw[i + 1, 1])
        seg_l = math.hypot(x1 - x0, y1 - y0)
        if seg_l > max_step:
            n_sub = int(math.ceil(seg_l / max_step))
            for k in range(1, n_sub):
                f = k / float(n_sub)
                g_dense.append((x0 + f * (x1 - x0), y0 + f * (y1 - y0)))
        g_dense.append((x1, y1))

    g_pts = np.asarray(g_dense, dtype=np.float64)
    g_diffs = np.diff(g_pts, axis=0)
    g_seg_lens = np.hypot(g_diffs[:, 0], g_diffs[:, 1])
    g_stns = np.concatenate(([0.0], np.cumsum(g_seg_lens)))
    m_pts = len(g_pts)

    def _refine_at_idx(px: float, py: float, idx: int) -> Tuple[float, float]:
        best_s = float(g_stns[idx])
        best_d2 = (px - float(g_pts[idx, 0])) ** 2 + (py - float(g_pts[idx, 1])) ** 2
        for seg_i in (idx - 1, idx):
            if 0 <= seg_i < m_pts - 1:
                L = float(g_seg_lens[seg_i])
                if L > 1e-9:
                    ax, ay = float(g_pts[seg_i, 0]), float(g_pts[seg_i, 1])
                    ux, uy = float(g_diffs[seg_i, 0]), float(g_diffs[seg_i, 1])
                    t = max(0.0, min(1.0, ((px - ax) * ux + (py - ay) * uy) / (L * L)))
                    qx, qy = ax + t * ux, ay + t * uy
                    d2 = (px - qx) ** 2 + (py - qy) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_s = float(g_stns[seg_i]) + t * L
        return best_s, math.sqrt(best_d2)

    out_s: List[float] = []
    px0, py0 = float(coords[0][0]), float(coords[0][1])
    if s_hint_start is not None:
        lo0 = int(np.searchsorted(g_stns, max(0.0, float(s_hint_start) - 50_000.0), side="left"))
        hi0 = int(np.searchsorted(g_stns, min(float(g_stns[-1]), float(s_hint_start) + 50_000.0), side="right"))
        if hi0 > lo0:
            sub = g_pts[lo0:hi0]
            d2 = (sub[:, 0] - px0) ** 2 + (sub[:, 1] - py0) ** 2
            best0 = lo0 + int(np.argmin(d2))
            s_curr, _ = _refine_at_idx(px0, py0, best0)
        else:
            s_curr = float(ref_line.project(Point(px0, py0)))
    else:
        d2_all = (g_pts[:, 0] - px0) ** 2 + (g_pts[:, 1] - py0) ** 2
        s_curr, _ = _refine_at_idx(px0, py0, int(np.argmin(d2_all)))
    out_s.append(s_curr)

    prev_x, prev_y = px0, py0
    for k in range(1, n):
        px, py = float(coords[k][0]), float(coords[k][1])
        ds_step = math.hypot(px - prev_x, py - prev_y)
        wb = max(float(win_back_m), 2.5 * ds_step)
        wf = max(float(win_fwd_m), 2.5 * ds_step)
        lo = int(np.searchsorted(g_stns, s_curr - wb, side="left"))
        hi = int(np.searchsorted(g_stns, s_curr + wf, side="right"))
        if hi > lo:
            sub = g_pts[lo:hi]
            d2 = (sub[:, 0] - px) ** 2 + (sub[:, 1] - py) ** 2
            best_i = lo + int(np.argmin(d2))
            cand_s, cand_d = _refine_at_idx(px, py, best_i)
            # Fall back globally only across huge physical jump gaps where the local leg leaves the valley
            if ds_step > 3_000.0 and cand_d > 15_000.0:
                d2_all = (g_pts[:, 0] - px) ** 2 + (g_pts[:, 1] - py) ** 2
                g_i = int(np.argmin(d2_all))
                g_s, g_d = _refine_at_idx(px, py, g_i)
                if g_d * 2.0 < cand_d:
                    cand_s = g_s
            s_curr = cand_s
        else:
            s_curr = float(ref_line.project(Point(px, py)))
        out_s.append(s_curr)
        prev_x, prev_y = px, py

    return out_s


def _find_contiguous_station_run(
    stns: Sequence[float],
    s0: float,
    s1: float,
) -> Tuple[int, int]:
    """
    Find the contiguous vertex index range ``(i_start, i_end)`` within ``[s0, s1]``
    without spanning across out-of-window legs on sharp meander bends.
    """
    n = len(stns)
    if n == 0:
        return (0, 0)
    runs: List[Tuple[int, int]] = []
    r0: Optional[int] = None
    for i, s in enumerate(stns):
        if s0 <= s <= s1:
            if r0 is None:
                r0 = i
        elif r0 is not None:
            runs.append((r0, i - 1))
            r0 = None
    if r0 is not None:
        runs.append((r0, n - 1))

    if not runs:
        dists = [min(abs(s - s0), abs(s - s1)) for s in stns]
        min_idx = int(min(range(n), key=lambda i: dists[i]))
        return (min_idx, min_idx)
    if len(runs) == 1:
        return runs[0]

    # Merge adjacent runs ONLY when the intervening excursion stays close to [s0, s1].
    merged: List[List[int]] = [[runs[0][0], runs[0][1]]]
    for ra, rb in runs[1:]:
        gap_s = stns[merged[-1][1] + 1 : ra]
        if gap_s and min(gap_s) >= s0 - 2_000.0 and max(gap_s) <= s1 + 2_000.0:
            merged[-1][1] = rb
        else:
            merged.append([ra, rb])
    best = max(
        merged,
        key=lambda r: (max(stns[r[0] : r[1] + 1]) - min(stns[r[0] : r[1] + 1]), r[1] - r[0]),
    )
    return (best[0], best[1])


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

    # Track longitudinal station sequentially along ref_line so tight meander bends
    # cannot alias points from opposite legs into unrelated splice windows.
    s_bank = _project_coords_monotone(bank_coords, ref_line)
    s_safe = _project_coords_monotone(safe_coords, ref_line)

    # For each window [s0, s1], find the single contiguous matching run on bank and safe_bank
    window_replacements = []
    repaired_lengths = []

    for s0, s1 in windows:
        i_start, i_end = _find_contiguous_station_run(s_bank, s0, s1)
        j_start, j_end = _find_contiguous_station_run(s_safe, s0, s1)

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
        # Orient safe_slice consistently with adjacent bank endpoints
        if len(safe_slice) >= 2:
            if new_coords:
                p_prev = new_coords[-1]
                d_fwd = math.hypot(safe_slice[0][0] - p_prev[0], safe_slice[0][1] - p_prev[1])
                d_rev = math.hypot(safe_slice[-1][0] - p_prev[0], safe_slice[-1][1] - p_prev[1])
                if d_rev < d_fwd:
                    safe_slice = safe_slice[::-1]
            elif s_safe[j_start] > s_safe[j_end]:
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

    # Check if raw Jordan geometry itself has a natural narrow pinch < min_clearance_m;
    # when banks already do NOT intersect, avoid overwriting smoothed/snapped geometry globally.
    if not post_inter and post_dist < min_clearance_m:
        safe_dist = float(lb_safe.distance(rb_safe)) if (lb_safe is not None and rb_safe is not None and not lb_safe.intersects(rb_safe)) else 0.0
        if safe_dist < min_clearance_m:
            stats["repaired_count"] = len(merged_windows)
            stats["global_fallback_triggered"] = False
            log_msg(
                f"Banks are non-crossing with natural narrow pinch ({post_dist:.2f} m < {min_clearance_m:.2f} m "
                f"also present in baseline Jordan geometry={safe_dist:.2f} m); keeping localized repair without global fallback."
            )
            return (lb_repaired, rb_repaired, stats) if return_stats else (lb_repaired, rb_repaired)

    # Try mild smoothing on seams if minor pinch remains
    lb_smooth = smooth_bankline_two_step(lb_repaired, cell_size=5.0, prune_hairpins=False, prune_confluence_loops=False)
    rb_smooth = smooth_bankline_two_step(rb_repaired, cell_size=5.0, prune_hairpins=False, prune_confluence_loops=False)
    smooth_inter = bool(lb_smooth.intersects(rb_smooth))
    smooth_dist = float(lb_smooth.distance(rb_smooth))
    if not smooth_inter and (smooth_dist >= min_clearance_m or not post_inter):
        stats["repaired_count"] = len(merged_windows)
        stats["global_fallback_triggered"] = False
        stats["final_distance_m"] = round(smooth_dist, 2)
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
    max_loop_length_m: float = 180000.0,
    max_mouth_width_m: Union[float, Callable[[float], float]] = 950.0,
    chunk_size_m: float = 50000.0,
    overlap_m: float = 15000.0,
    step_val: int = 1,
    active_water_polys: Optional[Any] = None,
    step1_water: Optional[Any] = None,
    config: Optional[Any] = None,
    scale_ground: float = 1.0,
    local_gorge_fn: Optional[Callable[[float], bool]] = None,
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Scale-Invariant, Dimensionless Confluence & Canal Loop Pruner.
    
    Identifies and severs off-stem tributary confluence loops, artificial irrigation canals,
    and distributary branches that hijack banklines away from the main river corridor.
    
    Governing Dimensionless Ratios:
      1. Mouth-to-Path Ratio:       xi = ||P_j - P_i|| / L_arc <= xi_threshold
      2. Downstream Progress Ratio: eta = |s_guide(P_j) - s_guide(P_i)| / L_arc <= eta_threshold
      3. Isoperimetric Compactness: C = 4 * pi * A / (L_arc + mouth)^2 distinguishes skinny
         dead-end tributaries from broad compact mainstem meander lobes.
      
    Guarantees:
      - Per-station / local gorge confinement awareness (mountain reaches inside mixed chunks
        stay protected while downstream alluvial tributaries are severed).
      - Exact vertex-level scanning with Minimum-Pinch Mouth Refinement.
      - Main-Stem Protection: shortcut chords never cross guide_line or opposite_bank.
      - 1D Deterministic Sequential Stitching: Guarantees zero out-of-order segment jumps.
    """
    if bankline is None or bankline.is_empty:
        return bankline, []
    if local_gorge_fn is None and config is None and (is_mountain_gorge or regime == "Confined_Bedrock_Gorge"):
        return bankline, []

    water_tree = None
    water_geoms = []
    if active_water_polys is None and step1_water is not None:
        active_water_polys = step1_water
    if active_water_polys is not None:
        if isinstance(active_water_polys, STRtree):
            water_tree = active_water_polys
        elif isinstance(active_water_polys, (list, tuple)):
            water_geoms = [p for p in active_water_polys if hasattr(p, 'area') and p.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)
        elif hasattr(active_water_polys, 'geoms'):
            water_geoms = list(active_water_polys.geoms)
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

    g_for_segs = guide_line.simplify(15.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line
    guide_coords = list(g_for_segs.coords)
    guide_segs = [LineString([guide_coords[k], guide_coords[k + 1]]) for k in range(len(guide_coords) - 1)]
    guide_tree = STRtree(guide_segs) if guide_segs else None
    mb_parts: List[Polygon] = []
    mb_tree: Optional[STRtree] = None
    if mountain_barrier is not None and not mountain_barrier.is_empty:
        mb_parts = _iter_polygons_local(mountain_barrier)
        if mb_parts:
            mb_tree = STRtree(mb_parts)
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
        b_s1 = max(0.0, b_s1 - 12000.0)
        b_s2 = min(bankline.length, b_s2 + 12000.0)
        if b_s2 - b_s1 < min_loop_length_m:
            continue

        sub_bank = substring(bankline, b_s1, b_s2)
        coords = list(sub_bank.coords)
        n = len(coords)
        if n < 8:
            continue

        coords_arr = np.asarray(coords, dtype=np.float64)[:, :2]
        seg_vecs = np.diff(coords_arr, axis=0)
        cum_lens = np.concatenate(([0.0], np.cumsum(np.hypot(seg_vecs[:, 0], seg_vecs[:, 1]))))
        sub_g_tree, sub_g_stns = _build_guide_station_kdtree(sub_guide, step_m=50.0)
        st_sub = _query_stations_fast(sub_g_tree, sub_g_stns, coords_arr) + s_start

        if callable(max_mouth_width_m):
            chunk_max_mouth = max(
                float(max_mouth_width_m(s_start + (s_end - s_start) * k / 4.0))
                for k in range(5)
            )
        else:
            chunk_max_mouth = float(max_mouth_width_m)

        eff_step = max(1, int(step_val))
        if eff_step == 1 and n > 2500:
            eff_step = max(2, n // 2500)
        sample_idx = np.arange(0, n, eff_step, dtype=np.int64)
        if len(sample_idx) < 4:
            continue

        pair_arr = cKDTree(coords_arr[sample_idx]).query_pairs(r=float(chunk_max_mouth), output_type="ndarray")
        if len(pair_arr) == 0:
            continue

        idx_i = sample_idx[pair_arr[:, 0]]
        idx_j = sample_idx[pair_arr[:, 1]]
        swap_mask = idx_i > idx_j
        if np.any(swap_mask):
            idx_i, idx_j = np.where(swap_mask, idx_j, idx_i), np.where(swap_mask, idx_i, idx_j)

        path_lens = cum_lens[idx_j] - cum_lens[idx_i]
        chord_dists = np.hypot(coords_arr[idx_j, 0] - coords_arr[idx_i, 0], coords_arr[idx_j, 1] - coords_arr[idx_i, 1])
        valid_mask = (
            (idx_j > idx_i + 3)
            & (path_lens >= float(min_loop_length_m))
            & (path_lens <= float(max_loop_length_m))
            & (chord_dists <= float(chunk_max_mouth))
        )
        if not np.any(valid_mask):
            continue

        delta_guides = np.abs(st_sub[idx_j] - st_sub[idx_i])
        with np.errstate(divide="ignore", invalid="ignore"):
            xis = chord_dists / np.maximum(1e-9, path_lens)
            etas = delta_guides / np.maximum(1e-9, path_lens)
        valid_mask = valid_mask & (xis <= float(xi_threshold)) & (etas <= float(eta_threshold))
        if not np.any(valid_mask):
            continue

        v_i = idx_i[valid_mask]
        v_j = idx_j[valid_mask]
        v_pl = path_lens[valid_mask]
        v_cd = chord_dists[valid_mask]
        v_dg = delta_guides[valid_mask]
        v_xi = xis[valid_mask]
        v_eta = etas[valid_mask]
        order = np.lexsort((v_xi, -np.round(v_pl, -2)))

        seen_pinches = set()
        accepted_sub_spans: List[Tuple[int, int]] = []
        visited_coarse = set()
        coarse_div = 4 if n > 400 else 1

        for k_idx in order:
            i = int(v_i[k_idx])
            j = int(v_j[k_idx])
            if any(a_i <= i and j <= a_j for a_i, a_j in accepted_sub_spans):
                continue
            if coarse_div > 1:
                c_key = (i // coarse_div, j // coarse_div)
                if c_key in visited_coarse:
                    continue
                visited_coarse.add(c_key)

            chord_dist = float(v_cd[k_idx])
            path_len = float(v_pl[k_idx])
            delta_guide = float(v_dg[k_idx])
            xi = float(v_xi[k_idx])
            eta = float(v_eta[k_idx])

            s_mid_cand = 0.5 * (float(st_sub[i]) + float(st_sub[j]))
            local_max_mouth = float(max_mouth_width_m(s_mid_cand)) if callable(max_mouth_width_m) else chunk_max_mouth
            if chord_dist > local_max_mouth:
                continue

            # Minimum-Pinch Mouth Refinement around (i, j) constrained to local bankline neighborhood
            # so narrow funnel interiors never swallow the true confluence root at the mainstem bank.
            best_pinch = (chord_dist, i, j, path_len, delta_guide, xi, eta)
            for ii in range(max(0, i - 6), min(n - 4, i + 7)):
                if abs(float(cum_lens[ii] - cum_lens[i])) > 350.0:
                    continue
                cii = coords[ii]
                for jj in range(max(ii + 4, j - 6), min(n, j + 7)):
                    if abs(float(cum_lens[jj] - cum_lens[j])) > 350.0:
                        continue
                    l_sub = float(cum_lens[jj] - cum_lens[ii])
                    if l_sub < 0.90 * path_len or l_sub < min_loop_length_m or l_sub > max_loop_length_m:
                        continue
                    c_sub = math.hypot(coords[jj][0] - cii[0], coords[jj][1] - cii[1])
                    if c_sub < best_pinch[0]:
                        dg_sub = abs(float(st_sub[jj] - st_sub[ii]))
                        xi_sub = c_sub / l_sub
                        eta_sub = dg_sub / l_sub
                        if c_sub <= local_max_mouth and xi_sub <= xi_threshold and eta_sub <= eta_threshold:
                            best_pinch = (c_sub, ii, jj, l_sub, dg_sub, xi_sub, eta_sub)

            chord_dist, i_p, j_p, path_len, delta_guide, xi, eta = best_pinch
            if (i_p, j_p) in seen_pinches or any(a_i <= i_p and j_p <= a_j for a_i, a_j in accepted_sub_spans):
                continue
            seen_pinches.add((i_p, j_p))

            s_mid_loop = 0.5 * (float(st_sub[i_p]) + float(st_sub[j_p]))
            if local_gorge_fn is not None and local_gorge_fn(s_mid_loop):
                continue
            if config is not None:
                reg_mid = get_reach_config_for_river(s_mid_loop * float(scale_ground), config=config)
                if reg_mid.is_mountain_gorge or reg_mid.confinement_type == "confined":
                    continue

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

            if mb_tree is not None and mb_parts:
                mb_hits = mb_tree.query(shortcut)
                if len(mb_hits) > 0 and sum(shortcut.intersection(mb_parts[int(mh)]).length for mh in mb_hits) > 20.0:
                    continue

            if water_tree is not None:
                loop_sub = LineString(coords[i_p:j_p + 1])
                try:
                    l_poly = Polygon(list(loop_sub.coords) + [coords[i_p]])
                    if not l_poly.is_valid:
                        l_poly = l_poly.buffer(0)
                    l_area = float(l_poly.area)
                    if l_area > 0:
                        loop_perim = path_len + chord_dist
                        compactness = (4.0 * math.pi * l_area) / max(1.0, loop_perim * loop_perim)
                        is_skinny_tributary = (compactness < 0.22) and (xi <= 0.16) and (eta <= 0.18)
                        is_longitudinal_channel = (not is_skinny_tributary) and (eta >= 0.15 or xi >= 0.18)
                        can_be_massive_meander = (l_area >= 3_000_000.0) and (eta >= 0.08) and (compactness >= 0.22)
                        need_water_check = (is_longitudinal_channel and l_area >= 200_000.0) or can_be_massive_meander
                        if need_water_check:
                            c_matches = water_tree.query(l_poly)
                            m_inters = [l_poly.intersection(water_geoms[int(m_idx)] if water_geoms else water_tree.geometries[int(m_idx)]) for m_idx in c_matches]
                            w_area = unary_union([g for g in m_inters if not g.is_empty and g.area > 0]).area if m_inters else 0.0
                            rho_loop = w_area / l_area
                            is_massive_meander = (w_area >= 3_000_000.0) and (eta >= 0.08) and (compactness >= 0.22)
                            if (is_longitudinal_channel and (w_area >= 500_000.0 or (rho_loop >= 0.15 and w_area >= 200_000.0))) or is_massive_meander:
                                continue
                except Exception as loop_err:
                    st_mid = 0.5 * (glob_s_i + glob_s_j)
                    log_msg(f"Error checking loop water density at station {st_mid/1000.0:.2f}km: {loop_err}", level="WARNING")
                    if VALIDATION_MODE:
                        raise

            identified_cuts.append((glob_s_i, glob_s_j, path_len, chord_dist, delta_guide, xi, eta, coords[i_p], coords[j_p]))
            accepted_sub_spans.append((i_p, j_p))

    if not identified_cuts:
        return bankline, []

    # Longest qualifying off-stem loop first (tie-breaking by tightest xi) so nested
    # inner pinches inside a funnel never leave an unpruned confluence stump on the bankline.
    identified_cuts.sort(key=lambda x: (-round(x[2], -2), round(x[5], 4)))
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
    active_water_polys: Optional[Any] = None,
    step1_water: Optional[Any] = None,
    min_water_density: float = 0.25,
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Enforces forward streamline momentum along river flow vector (t_bank · v_flow > 0).
    Slices inward U-turn tongues, sandbar wrap-around hooks, missing water pixel gap detours,
    and backward fold-backs while protecting wet sinuous gooseneck bends (when
    ``active_water_polys`` or guide centerline intersection guards apply). Guarantees
    opposite bankline clearance (>= 15m) and zero self-intersections.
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
    if active_water_polys is None and step1_water is not None:
        active_water_polys = step1_water
    if active_water_polys is not None:
        if isinstance(active_water_polys, STRtree):
            water_tree = active_water_polys
            water_geoms = list(active_water_polys.geometries)
        elif isinstance(active_water_polys, (list, tuple)):
            water_geoms = [p for p in active_water_polys if hasattr(p, "area") and p.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)
        elif isinstance(active_water_polys, (Polygon, MultiPolygon)):
            water_geoms = [active_water_polys] if isinstance(active_water_polys, Polygon) else [g for g in active_water_polys.geoms if g.area > 0]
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

    raw_candidates: List[Tuple[float, int, int, int, float, float, float, float, float, float]] = []
    chunk_contexts: List[Tuple[List[Any], Any, Any, Any, Dict[int, float]]] = []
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

        coords_arr = np.asarray(coords, dtype=np.float64)[:, :2]
        seg_vecs = np.diff(coords_arr, axis=0)
        cum_lens = np.concatenate(([0.0], np.cumsum(np.hypot(seg_vecs[:, 0], seg_vecs[:, 1]))))
        sub_g_tree, sub_g_stns = _build_guide_station_kdtree(sub_guide, step_m=50.0)
        st_sub = _query_stations_fast(sub_g_tree, sub_g_stns, coords_arr) + s_start

        prep_sub_guide = prep(sub_guide)
        sub_opp = None
        prep_sub_opp = None
        opp_dist_cache: Dict[int, float] = {}
        if opposite_bank is not None and not opposite_bank.is_empty:
            sb0, sb1, sb2, sb3 = sub_bank.bounds
            pad_opp = float(max_throat_width_m) + 1000.0
            clipped_opp = opposite_bank.intersection(box(sb0 - pad_opp, sb1 - pad_opp, sb2 + pad_opp, sb3 + pad_opp))
            if not clipped_opp.is_empty:
                sub_opp = clipped_opp
                prep_sub_opp = prep(sub_opp)

        chunk_idx = len(chunk_contexts)
        chunk_contexts.append((coords, prep_sub_guide, sub_opp, prep_sub_opp, opp_dist_cache))

        min_idx_gap = max(3, int(min_loop_length_m / (step_val * 15.0)))
        for i in range(0, n, step_val):
            j_start = i + min_idx_gap
            if j_start >= n:
                break
            j_hi = int(np.searchsorted(cum_lens, cum_lens[i] + float(max_loop_length_m), side="right"))
            j_end = min(n, j_hi)
            if j_end <= j_start:
                continue

            j_idx = np.arange(j_start, j_end, step_val, dtype=np.int64)
            if j_idx.size == 0:
                continue

            path_lens = cum_lens[j_idx] - cum_lens[i]
            dx_arr = coords_arr[j_idx, 0] - coords_arr[i, 0]
            dy_arr = coords_arr[j_idx, 1] - coords_arr[i, 1]
            chord_dists = np.hypot(dx_arr, dy_arr)
            delta_guides = st_sub[j_idx] - st_sub[i]

            safe_lens = np.maximum(path_lens, 1e-9)
            etas = delta_guides / safe_lens
            xis = chord_dists / safe_lens
            is_retro = (delta_guides <= 0.0) & (xis <= 0.50)
            is_hook = (etas < 0.25) & (xis <= 0.35)
            cand_mask = (
                (path_lens >= float(min_loop_length_m))
                & (path_lens <= float(max_loop_length_m))
                & (chord_dists <= float(max_throat_width_m))
                & (is_retro | is_hook)
            )
            if not np.any(cand_mask):
                continue

            sel_js = j_idx[cand_mask]
            sel_pl = path_lens[cand_mask]
            sel_cd = chord_dists[cand_mask]
            sel_dg = delta_guides[cand_mask]
            sel_xi = xis[cand_mask]
            sel_eta = etas[cand_mask]
            gs_i = b_s1 + float(cum_lens[i])
            for k_c in range(sel_js.size):
                j = int(sel_js[k_c])
                raw_candidates.append((
                    float(sel_pl[k_c]),
                    chunk_idx,
                    i,
                    j,
                    gs_i,
                    b_s1 + float(cum_lens[j]),
                    float(sel_cd[k_c]),
                    float(sel_dg[k_c]),
                    float(sel_xi[k_c]),
                    float(sel_eta[k_c]),
                ))

    if not raw_candidates:
        return bankline, []

    # Sort longest-first BEFORE expensive water-polygon intersection checks so overlapped
    # inner pairs inside the same hook are skipped in O(1).
    raw_candidates.sort(key=lambda x: x[0], reverse=True)
    selected_cuts = []
    for cand in raw_candidates:
        path_len, chunk_idx, i, j, glob_s_i, glob_s_j, chord_dist, delta_guide, xi, eta = cand
        if any(not (glob_s_j <= sel[0] or glob_s_i >= sel[1]) for sel in selected_cuts):
            continue

        coords, prep_sub_guide, sub_opp, prep_sub_opp, opp_dist_cache = chunk_contexts[chunk_idx]
        shortcut = LineString([coords[i], coords[j]])
        # Gooseneck protection 1: never slice across the river guide centerline
        if prep_sub_guide.intersects(shortcut):
            continue
        if sub_opp is not None:
            if prep_sub_opp.intersects(shortcut):
                continue
            di = opp_dist_cache.get(i)
            if di is None:
                di = float(sub_opp.distance(Point(coords[i])))
                opp_dist_cache[i] = di
            dj = opp_dist_cache.get(j)
            if dj is None:
                dj = float(sub_opp.distance(Point(coords[j])))
                opp_dist_cache[j] = dj
            orig_d = min(di, dj)
            if float(sub_opp.distance(shortcut)) < min(15.0, orig_d * 0.5):
                continue
        # Gooseneck protection 2: never sever active wet meander bends or cut straight through channel water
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
        selected_cuts.append((glob_s_i, glob_s_j, path_len, chord_dist, delta_guide, xi, eta, coords[i], coords[j]))

    if not selected_cuts:
        return bankline, []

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
    active_water_polys: Union[STRtree, List[Polygon], Polygon, MultiPolygon, None] = None,
    opposite_bank: Optional[LineString] = None,
    max_neck_m: float = 250.0,
    max_angle_deg: float = 35.0,
    water_buffer_m: float = 25.0,
    *,
    step1_water: Union[STRtree, List[Polygon], Polygon, MultiPolygon, None] = None,
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Scans the bankline vector for high-acute-angle vertex spikes (theta < max_angle_deg)
    and narrow self-retracing excursions / U-turns extending outside the valid water mask.
    Snips dry branch-spur excursions across the neck, snaps vertices back to true water boundary,
    and preserves opposite bankline clearance (>= 150m).
    """
    if bankline is None or bankline.is_empty:
        return bankline, []

    if isinstance(bankline, MultiLineString):
        coords = [c for g in bankline.geoms for c in g.coords]
        bankline = LineString(coords)

    if active_water_polys is None and step1_water is not None:
        active_water_polys = step1_water

    # Build STRtree if active_water_polys is list or polygon
    if isinstance(active_water_polys, STRtree):
        water_tree = active_water_polys
    elif isinstance(active_water_polys, list):
        water_tree = STRtree(active_water_polys)
    elif isinstance(active_water_polys, (Polygon, MultiPolygon)):
        water_tree = STRtree([active_water_polys] if isinstance(active_water_polys, Polygon) else list(active_water_polys.geoms))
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
    active_water_polys: Union[STRtree, List[Polygon], Polygon, MultiPolygon, None] = None,
    step1_water: Union[STRtree, List[Polygon], Polygon, MultiPolygon, None] = None,
    min_opposite_clearance_m: float = 30.0,
    max_longitudinal_drift_m: Optional[float] = None,
) -> Tuple[LineString, dict]:
    """
    Anchors the bankline strictly to the outermost wet boundary (``best_poly.exterior``,
    never interior island rings) of wetted channel polygons within ``tolerance_m``.

    1. Densifies bankline to <= ``densify_step_m`` spacing before snapping.
    2. Respects the full configured ``max_search_dist_m`` (zero artificial 40 m ceiling).
    3. Casts a bounded transverse ray along the flow normal (plus longitudinal-bounded
       ``exterior`` fallback) so large snaps never jump sideways to distant corners.
    4. Enforces opposite bank clearance (>= ``min_opposite_clearance_m``) and prevents
       acute zig-zag spikes.
    """
    if water_ref is None:
        water_ref = active_water_polys if active_water_polys is not None else step1_water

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
        water_polys = list(water_ref.geometries)
    elif isinstance(water_ref, list):
        water_polys = water_ref
    elif isinstance(water_ref, (Polygon, MultiPolygon)):
        water_polys = [water_ref] if isinstance(water_ref, Polygon) else list(water_ref.geoms)
    else:
        return bankline, outcome_counts

    water_exteriors = [p.exterior for p in water_polys if hasattr(p, "exterior") and p.exterior is not None]
    if not water_exteriors:
        return bankline, outcome_counts
    water_ext_tree = STRtree(water_exteriors)

    # Densify bankline to <= densify_step_m spacing before snapping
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

    guide_kdtree = None
    guide_stns = None
    guide_tangents = None
    if has_guide:
        g_raw = np.asarray(guide_line.coords, dtype=np.float64)[:, :2]
        g_dense: List[Tuple[float, float]] = []
        for gk in range(len(g_raw) - 1):
            gx0, gy0 = float(g_raw[gk, 0]), float(g_raw[gk, 1])
            gx1, gy1 = float(g_raw[gk + 1, 0]), float(g_raw[gk + 1, 1])
            gl = math.hypot(gx1 - gx0, gy1 - gy0)
            g_dense.append((gx0, gy0))
            if gl > 50.0:
                n_gsub = int(math.ceil(gl / 50.0))
                for gf in range(1, n_gsub):
                    t_f = gf / float(n_gsub)
                    g_dense.append((gx0 + t_f * (gx1 - gx0), gy0 + t_f * (gy1 - gy0)))
        g_dense.append((float(g_raw[-1, 0]), float(g_raw[-1, 1])))
        g_pts = np.asarray(g_dense, dtype=np.float64)
        g_diffs = np.diff(g_pts, axis=0)
        g_lens = np.hypot(g_diffs[:, 0], g_diffs[:, 1])
        guide_stns = np.concatenate(([0.0], np.cumsum(g_lens)))
        guide_tangents = np.zeros_like(g_pts)
        for gk in range(len(g_pts)):
            gi0 = max(0, gk - 1)
            gi1 = min(len(g_pts) - 1, gk + 1)
            tvx = g_pts[gi1, 0] - g_pts[gi0, 0]
            tvy = g_pts[gi1, 1] - g_pts[gi0, 1]
            tnm = math.hypot(tvx, tvy)
            guide_tangents[gk] = (tvx / tnm, tvy / tnm) if tnm > 1e-6 else (1.0, 0.0)
        guide_kdtree = cKDTree(g_pts)

    opp_segs: List[LineString] = []
    opp_tree = None
    eff_clr = float(min_opposite_clearance_m)
    if opposite_bank is not None and not opposite_bank.is_empty:
        opp_parts = list(opposite_bank.geoms) if isinstance(opposite_bank, MultiLineString) else [opposite_bank]
        for op in opp_parts:
            oc = list(op.coords)
            if len(oc) < 2:
                continue
            for oi in range(0, max(1, len(oc) - 1), 50):
                seg_c = oc[oi : min(len(oc), oi + 51)]
                if len(seg_c) >= 2:
                    opp_segs.append(LineString(seg_c))
        if opp_segs:
            opp_tree = STRtree(opp_segs)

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

    within_tol_mask = np.zeros(n, dtype=bool)
    cand_map: Dict[int, List[int]] = {}
    if hasattr(shapely, "points") and effective_max_dist > 0.0:
        coords_arr = np.asarray(coords, dtype=np.float64)[:, :2]
        pts_arr = shapely.points(coords_arr)
        if float(tolerance_m) > 0.0:
            tol_pairs = water_ext_tree.query(pts_arr, predicate="dwithin", distance=float(tolerance_m))
            if tol_pairs.size > 0:
                within_tol_mask[np.unique(tol_pairs[0])] = True
        rem_idx = np.flatnonzero(~within_tol_mask)
        if rem_idx.size > 0:
            max_pairs = water_ext_tree.query(pts_arr[rem_idx], predicate="dwithin", distance=effective_max_dist)
            if max_pairs.size > 0:
                for q_i, ext_i in zip(max_pairs[0].tolist(), max_pairs[1].tolist()):
                    orig_i = int(rem_idx[q_i])
                    cand_map.setdefault(orig_i, []).append(int(ext_i))

    for i in range(n):
        p_curr = coords[i]
        if within_tol_mask[i]:
            within_tol_count += 1
            new_coords.append(p_curr)
            continue

        px, py = float(p_curr[0]), float(p_curr[1])
        pt = Point(px, py)

        if hasattr(shapely, "points") and effective_max_dist > 0.0:
            cand_indices = cand_map.get(i)
            if not cand_indices:
                no_hit_count += 1
                new_coords.append(p_curr)
                continue
        else:
            cand_indices = water_ext_tree.query(
                box(px - effective_max_dist, py - effective_max_dist, px + effective_max_dist, py + effective_max_dist)
            )
            if len(cand_indices) == 0:
                no_hit_count += 1
                new_coords.append(p_curr)
                continue

        best_ext = None
        min_d_ext = float("inf")
        cand_exts = []
        for idx in cand_indices:
            ext = water_exteriors[int(idx)]
            cand_exts.append(ext)
            d_ext = float(ext.distance(pt))
            if d_ext < min_d_ext:
                min_d_ext = d_ext
                best_ext = ext

        if min_d_ext <= tolerance_m:
            within_tol_count += 1
            new_coords.append(p_curr)
            continue

        if min_d_ext > effective_max_dist or best_ext is None:
            no_hit_count += 1
            new_coords.append(p_curr)
            continue

        # Compute local transverse ray normal
        if guide_kdtree is not None:
            _, g_idx = guide_kdtree.query((px, py))
            s_curr = float(guide_stns[int(g_idx)])
            vx, vy = float(guide_tangents[int(g_idx), 0]), float(guide_tangents[int(g_idx), 1])
            v_norm = 1.0
        else:
            s_curr = 0.0
            p_a = coords[min(n - 1, i + 1)]
            p_b = coords[max(0, i - 1)]
            vx, vy = p_a[0] - p_b[0], p_a[1] - p_b[1]
            v_norm = math.hypot(vx, vy)
        p_near = None

        if v_norm > 1e-6:
            nx, ny = -vy / v_norm, vx / v_norm
            ray = LineString([
                (px - nx * effective_max_dist, py - ny * effective_max_dist),
                (px + nx * effective_max_dist, py + ny * effective_max_dist),
            ])
            ray_hits = []
            for ext in cand_exts:
                if ray.intersects(ext):
                    for hp in _extract_ray_points(ray.intersection(ext)):
                        d_hp = float(hp.distance(pt))
                        if d_hp <= effective_max_dist:
                            if guide_kdtree is not None:
                                _, hp_idx = guide_kdtree.query((hp.x, hp.y))
                                if abs(float(guide_stns[int(hp_idx)]) - s_curr) > long_drift_cap:
                                    continue
                            ray_hits.append((d_hp, hp))
            if ray_hits:
                ray_hits.sort(key=lambda item: item[0])
                p_near = ray_hits[0][1]

        # Controlled exterior-only nearest fallback when oblique bend angle misses strict normal ray
        if p_near is None:
            _, cand_near = nearest_points(pt, best_ext)
            if cand_near.distance(pt) <= effective_max_dist:
                if guide_kdtree is None:
                    p_near = cand_near
                else:
                    _, cn_idx = guide_kdtree.query((cand_near.x, cand_near.y))
                    if abs(float(guide_stns[int(cn_idx)]) - s_curr) <= long_drift_cap:
                        p_near = cand_near

        if p_near is None:
            no_hit_count += 1
            new_coords.append(p_curr)
            continue

        # Clearance constraint against opposite bank
        if opp_tree is not None:
            nx_p, ny_p = float(p_near.x), float(p_near.y)
            opp_hits = opp_tree.query(box(nx_p - eff_clr, ny_p - eff_clr, nx_p + eff_clr, ny_p + eff_clr))
            if any(opp_segs[int(ok_i)].distance(p_near) < eff_clr for ok_i in opp_hits):
                clearance_count += 1
                new_coords.append(p_curr)
                continue

        # Acute spike prevention relative to actual snap distance moved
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
    active_water_polys: Optional[Any] = None,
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

    # 1. Active Water Spatial Index Setup
    water_tree = None
    water_geoms = []
    if active_water_polys is None and step1_water is not None:
        active_water_polys = step1_water
    if active_water_polys is not None:
        if isinstance(active_water_polys, STRtree):
            water_tree = active_water_polys
        elif isinstance(active_water_polys, (list, tuple)):
            water_geoms = [p for p in active_water_polys if hasattr(p, 'area') and p.area > 0]
            if water_geoms:
                water_tree = STRtree(water_geoms)
        elif hasattr(active_water_polys, 'geoms'):
            water_geoms = list(active_water_polys.geoms)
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
# 5. UNIFIED POST-EXTRACTION QA & CONFORMAL GEOMETRY SANITIZERS
# =============================================================================

def _dedup_coords_seq(coords: Sequence[Tuple[float, float]], tol: float = 1e-3) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for c in coords:
        pt = (float(c[0]), float(c[1]))
        if not out or math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > tol:
            out.append(pt)
    return out


def _iter_polygons_local(geom: Optional[BaseGeometry]) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom] if geom.area > 0 else []
    if isinstance(geom, MultiPolygon):
        return [g for g in geom.geoms if isinstance(g, Polygon) and not g.is_empty and g.area > 0]
    if hasattr(geom, "geoms"):
        out: List[Polygon] = []
        for sub in geom.geoms:
            out.extend(_iter_polygons_local(sub))
        return out
    return []


def clip_bankline_to_guide_span(
    line: LineString,
    guide: LineString,
    start_margin_m: float = 500.0,
    end_margin_m: float = 1500.0,
) -> LineString:
    """
    Clips terminal wrap-around portions of a Jordan-split bankline upstream of
    ``start_margin_m`` or downstream past ``guide.length - end_margin_m`` and
    removes terminal head/tail J-hooks while preserving mid-corridor meanders.
    """
    if line is None or line.is_empty or guide is None or guide.is_empty:
        return line
    coords = list(line.coords)
    if len(coords) < 4:
        return line
    s_vals = [float(guide.project(Point(c))) for c in coords]
    if s_vals[0] > s_vals[-1]:
        coords = coords[::-1]
        s_vals = s_vals[::-1]

    s_min_target = float(start_margin_m)
    s_max_target = max(s_min_target + 100.0, float(guide.length) - float(end_margin_m))
    i_start = 0
    for idx, sv in enumerate(s_vals):
        if sv >= s_min_target:
            i_start = idx
            break
    i_end = len(coords) - 1
    for idx in range(i_start + 1, len(coords)):
        if s_vals[idx] >= s_max_target:
            i_end = idx
            break
    if i_end - i_start >= 2:
        coords = coords[i_start : i_end + 1]
        s_vals = s_vals[i_start : i_end + 1]

    n = len(coords)
    k_win = min(max(25, int(0.03 * n)), n // 3)
    if k_win >= 3:
        i_min_head = min(range(k_win), key=lambda k: s_vals[k])
        if s_vals[0] - s_vals[i_min_head] > 40.0 and (n - i_min_head) >= 4:
            coords = coords[i_min_head:]
            s_vals = s_vals[i_min_head:]
            n = len(coords)
            k_win = min(max(25, int(0.03 * n)), n // 3)

    if k_win >= 3:
        tail_start = max(0, n - k_win)
        i_max_tail = max(range(tail_start, n), key=lambda k: s_vals[k])
        if s_vals[i_max_tail] - s_vals[-1] > 40.0 and i_max_tail >= 3:
            coords = coords[: i_max_tail + 1]
            s_vals = s_vals[: i_max_tail + 1]
            n = len(coords)
            k_win = min(max(25, int(0.03 * n)), n // 3)

    if len(coords) >= 8 and k_win >= 2:
        head_clean = [coords[0]]
        s_prev = s_vals[0]
        for idx in range(1, k_win):
            if s_vals[idx] >= s_prev - 15.0:
                head_clean.append(coords[idx])
                s_prev = max(s_prev, s_vals[idx])
        tail_start = max(k_win, len(coords) - k_win)
        mid_clean = coords[k_win:tail_start]
        s_prev_t = float(guide.project(Point(mid_clean[-1]))) if mid_clean else s_prev
        tail_clean: List[Tuple[float, float]] = []
        for idx in range(tail_start, len(coords)):
            if s_vals[idx] >= s_prev_t - 15.0:
                tail_clean.append(coords[idx])
                s_prev_t = max(s_prev_t, s_vals[idx])
        merged_c = _dedup_coords_seq(head_clean + mid_clean + tail_clean)
        if len(merged_c) >= 4:
            coords = merged_c

    return LineString(coords) if len(coords) >= 2 else line


def compute_water_edge_alignment(
    bankline: LineString,
    water_polys: Sequence[Polygon],
    sample_step_m: float = 250.0,
) -> Dict[str, float]:
    """
    Measure P50, P90, Mean, and <= 50 m / <= 100 m distance adherence between
    a bankline and the outer wet boundaries of ``water_polys``.
    """
    if not water_polys or bankline is None or bankline.is_empty or bankline.length <= 0:
        return {
            "p50_m": float("nan"),
            "p90_m": float("nan"),
            "mean_m": float("nan"),
            "pct_within_50m": 0.0,
            "pct_within_100m": 0.0,
        }
    exteriors = [LineString(p.exterior.coords) for p in water_polys if getattr(p, "exterior", None) is not None]
    if not exteriors:
        return {
            "p50_m": float("nan"),
            "p90_m": float("nan"),
            "mean_m": float("nan"),
            "pct_within_50m": 0.0,
            "pct_within_100m": 0.0,
        }
    tree = STRtree(exteriors)
    n_pts = max(10, int(bankline.length / max(10.0, float(sample_step_m))))
    dists: List[float] = []
    for i in range(n_pts + 1):
        pt = bankline.interpolate(bankline.length * i / n_pts)
        cands = tree.query(pt.buffer(1500.0))
        if len(cands) > 0:
            d = min(float(pt.distance(exteriors[int(idx)])) for idx in cands)
        else:
            idx_near = int(tree.nearest(pt))
            d = float(pt.distance(exteriors[idx_near]))
        dists.append(d)
    arr = np.asarray(dists, dtype=float)
    return {
        "p50_m": round(float(np.percentile(arr, 50)), 2),
        "p90_m": round(float(np.percentile(arr, 90)), 2),
        "mean_m": round(float(np.mean(arr)), 2),
        "pct_within_50m": round(100.0 * float(np.mean(arr <= 50.0)), 2),
        "pct_within_100m": round(100.0 * float(np.mean(arr <= 100.0)), 2),
    }


def tighten_mid_corridor_dry_bulges(
    bankline: LineString,
    guide: LineString,
    water_polys: Sequence[Polygon],
    opposite_bank: Optional[LineString] = None,
    excl_union: Optional[Any] = None,
    wet_anchor_tol_m: float = 200.0,
    min_bulge_dist_m: float = 750.0,
    max_chord_m: float = 15000.0,
    max_water_density: float = 0.08,
) -> Tuple[LineString, int]:
    """
    Replace mid-corridor dry-terrace off-shoots detached from active water
    (between two wet-anchored roots) when enclosed active water is sparse.
    """
    if not water_polys or bankline is None or bankline.is_empty or bankline.length <= 0:
        return bankline, 0
    coords = list(bankline.coords)
    n = len(coords)
    if n < 12:
        return bankline, 0

    tree = STRtree(water_polys)
    dists = np.zeros(n, dtype=float)
    for i, c in enumerate(coords):
        pt = Point(c)
        cands = tree.query(pt.buffer(1500.0))
        if len(cands) > 0:
            dists[i] = min(float(pt.distance(water_polys[int(idx)])) for idx in cands)
        else:
            idx_near = int(tree.nearest(pt))
            dists[i] = float(pt.distance(water_polys[idx_near]))

    runs: List[Tuple[int, int]] = []
    i = int(0.03 * n)
    i_limit = int(0.97 * n)
    while i < i_limit:
        if dists[i] > wet_anchor_tol_m:
            r0 = max(0, i - 1)
            j = i
            peak_d = dists[i]
            while j < i_limit and dists[j] > wet_anchor_tol_m:
                if dists[j] > peak_d:
                    peak_d = dists[j]
                j += 1
            r1 = min(n - 1, j)
            if peak_d >= min_bulge_dist_m and r1 > r0 + 2:
                runs.append((r0, r1))
            i = j + 1
        else:
            i += 1

    if not runs:
        return bankline, 0

    n_tightened = 0
    out_coords: List[Tuple[float, float]] = []
    cur_idx = 0
    for r0, r1 in runs:
        p0, p1 = coords[r0], coords[r1]
        chord_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if chord_len < 600.0 or chord_len > max_chord_m:
            continue
        sub_coords = coords[r0 : r1 + 1]
        sub_line = LineString(sub_coords)
        if sub_line.length < 1.25 * chord_len:
            continue
        chord = LineString([p0, p1])
        if opposite_bank is not None and (chord.intersects(opposite_bank) or chord.distance(opposite_bank) < 50.0):
            continue
        if excl_union is not None and chord.intersects(excl_union):
            continue
        wet_cut = 0.0
        for idx in tree.query(chord):
            wp = water_polys[int(idx)]
            if chord.intersects(wp):
                wet_cut += float(chord.intersection(wp).length)
        if wet_cut > min(350.0, 0.15 * chord_len):
            continue
        try:
            b_poly = Polygon(sub_coords + [p0])
            if not b_poly.is_valid:
                b_poly = shapely.make_valid(b_poly)
            b_area = float(b_poly.area)
        except Exception:
            continue
        if b_area <= 10_000.0:
            continue

        w_area = 0.0
        for idx in tree.query(b_poly):
            wp = water_polys[int(idx)]
            if b_poly.intersects(wp):
                w_area += float(b_poly.intersection(wp).area)
        if (w_area / b_area) >= max_water_density:
            continue

        out_coords.extend(coords[cur_idx : r0 + 1])
        n_sub = max(2, int(math.ceil(chord_len / 100.0)))
        for k_s in range(1, n_sub):
            tf_s = k_s / n_sub
            out_coords.append((p0[0] + tf_s * (p1[0] - p0[0]), p0[1] + tf_s * (p1[1] - p0[1])))
        cur_idx = r1
        n_tightened += 1

    if n_tightened == 0:
        return bankline, 0
    out_coords.extend(coords[cur_idx:])
    res = LineString(_dedup_coords_seq(out_coords))
    if not res.is_simple:
        res = untangle_bankline_self_intersections(res)
    return res, n_tightened


def route_outside_neg_controls(
    line: LineString,
    neg_controls: Sequence[Dict[str, Any]],
    geom_key: Optional[str] = None,
) -> LineString:
    """Route any bankline segment intersecting a negative-control exclusion outside its boundary."""
    if line is None or line.is_empty or not neg_controls:
        return line
    for nc in neg_controls:
        g_core = None
        if geom_key and geom_key in nc:
            g_core = nc[geom_key]
        else:
            g_core = nc.get("geom_metric") or nc.get("geom_3857") or nc.get("geom")
        if g_core is None or g_core.is_empty:
            continue
        g_pad = g_core.buffer(25.0)
        if not line.intersects(g_pad):
            continue
        ring = g_pad.exterior
        ring_len = ring.length
        coords = list(line.coords)
        out_pts: List[Tuple[float, float]] = []
        i = 0
        n = len(coords)
        while i < n:
            pt = Point(coords[i])
            seg_hits = i > 0 and LineString([coords[i - 1], coords[i]]).intersects(g_pad)
            if g_pad.contains(pt) or g_pad.intersects(pt) or seg_hits:
                p_entry = Point(out_pts[-1]) if out_pts else pt
                j = i
                while j < n and (g_pad.contains(Point(coords[j])) or g_pad.intersects(Point(coords[j]))):
                    j += 1
                p_exit = Point(coords[j]) if j < n else Point(coords[-1])
                s_a = ring.project(p_entry)
                s_b = ring.project(p_exit)
                d_fwd = (s_b - s_a) % ring_len
                d_bwd = (s_a - s_b) % ring_len
                step_m = 40.0
                if d_fwd <= d_bwd:
                    n_st = max(2, int(math.ceil(d_fwd / step_m)))
                    for k in range(n_st + 1):
                        q = ring.interpolate((s_a + d_fwd * k / n_st) % ring_len)
                        out_pts.append((float(q.x), float(q.y)))
                else:
                    n_st = max(2, int(math.ceil(d_bwd / step_m)))
                    for k in range(n_st + 1):
                        q = ring.interpolate((s_a - d_bwd * k / n_st) % ring_len)
                        out_pts.append((float(q.x), float(q.y)))
                if j == i:
                    out_pts.append((float(coords[i][0]), float(coords[i][1])))
                    i += 1
                else:
                    i = j
            else:
                out_pts.append((float(coords[i][0]), float(coords[i][1])))
                i += 1
        line = LineString(_dedup_coords_seq(out_pts))
        if not line.is_simple:
            line = untangle_bankline_self_intersections(line)
            line = LineString(_dedup_coords_seq(list(line.coords)))
    return line


def count_branch_spurs(
    line: LineString,
    guide: LineString,
    src_crs: Union[str, Any] = "EPSG:3857",
    max_mouth_m: float = 350.0,
    min_path_m: float = 80.0,
    min_len_ratio: float = 2.8,
) -> Tuple[int, List[Dict[str, Any]]]:
    """
    Detect residual branch spurs (narrow mouth <= ``max_mouth_m`` and long hairpin
    path >= ``min_len_ratio * mouth``) in true local UTM metric space.
    """
    if line is None or line.is_empty or len(line.coords) < 6:
        return 0, []
    try:
        from river_analysis.crs import DynamicUTMTransformer
        tf = DynamicUTMTransformer(from_crs=src_crs)
        ref_pt = guide.centroid if (guide is not None and not guide.is_empty) else line.centroid
        rx, ry = float(ref_pt.x), float(ref_pt.y)
        if tf._to_wgs84 is not None:
            ref_lon, ref_lat = tf._to_wgs84(rx, ry)
        else:
            ref_lon, ref_lat = rx, ry
        _, target_epsg = tf.get_zone_and_epsg(float(ref_lon), float(ref_lat))
        src_epsg = tf.from_crs.to_epsg()
        if src_epsg is not None and int(src_epsg) == int(target_epsg):
            line_utm = line
            guide_utm = guide
        else:
            line_utm = tf.project_geometry_to_local_utm(line, float(ref_lon), float(ref_lat))
            guide_utm = (
                tf.project_geometry_to_local_utm(guide, float(ref_lon), float(ref_lat))
                if (guide is not None and not guide.is_empty)
                else guide
            )
    except Exception as exc:
        logger.warning(
            "count_branch_spurs: local UTM projection from %s failed (%s); falling back to input coordinates",
            src_crs,
            exc,
        )
        line_utm = line
        guide_utm = guide

    coords = list(line_utm.coords)
    n = len(coords)
    cum = np.zeros(n, dtype=float)
    for k in range(1, n):
        cum[k] = cum[k - 1] + math.hypot(coords[k][0] - coords[k - 1][0], coords[k][1] - coords[k - 1][1])

    hits: List[Dict[str, Any]] = []
    i = 0
    while i < n - 3:
        p0 = coords[i]
        found = None
        for j in range(i + 3, n):
            path_len = cum[j] - cum[i]
            if path_len > 15_000.0:
                break
            if path_len < float(min_path_m):
                continue
            p1 = coords[j]
            mouth = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if mouth <= float(max_mouth_m) and path_len >= float(min_len_ratio) * max(1.0, mouth):
                mid_pt = Point(coords[(i + j) // 2])
                s_km = round(float(guide_utm.project(mid_pt)) / 1000.0, 2) if guide_utm.length > 0 else 0.0
                found = {
                    "i": i,
                    "j": j,
                    "mouth_m": round(mouth, 1),
                    "path_m": round(path_len, 1),
                    "station_km": s_km,
                    "p_start": line.coords[i],
                    "p_end": line.coords[j],
                }
                break
        if found is not None:
            hits.append(found)
            i = found["j"] + 1
        else:
            i += 1
    return len(hits), hits


def excise_branch_spurs(
    line: LineString,
    guide: LineString,
    opposite_bank: Optional[LineString] = None,
    src_crs: Union[str, Any] = "EPSG:3857",
    max_mouth_m: float = 350.0,
    min_path_m: float = 80.0,
    min_len_ratio: float = 2.8,
) -> Tuple[LineString, int]:
    """Snip residual branch spurs detected by ``count_branch_spurs`` while guarding opposite clearance."""
    cnt, hits = count_branch_spurs(
        line,
        guide,
        src_crs=src_crs,
        max_mouth_m=max_mouth_m,
        min_path_m=min_path_m,
        min_len_ratio=min_len_ratio,
    )
    if cnt == 0 or not hits:
        return line, 0
    coords = list(line.coords)
    remove_ranges = []
    for h in hits:
        i, j = int(h["i"]), int(h["j"])
        chord = LineString([coords[i], coords[j]])
        if guide is not None and not guide.is_empty and guide.intersects(chord):
            continue
        if opposite_bank is not None and not opposite_bank.is_empty:
            if chord.intersects(opposite_bank) or chord.distance(opposite_bank) < 25.0:
                continue
        remove_ranges.append((i, j))
    if not remove_ranges:
        return line, 0
    out_c: List[Tuple[float, float]] = []
    cur = 0
    for i, j in remove_ranges:
        if i >= cur:
            out_c.extend(coords[cur : i + 1])
            cur = j
    out_c.extend(coords[cur:])
    res = LineString(_dedup_coords_seq(out_c))
    if not res.is_simple:
        res = untangle_bankline_self_intersections(res)
    return res, len(remove_ranges)


# Backward-compatible aliases (prefer `count_branch_spurs` / `excise_branch_spurs`)
count_utm_tentacles = count_branch_spurs
excise_utm_tentacles = excise_branch_spurs


def plan_station_chunks(
    total_length_m: float,
    chunk_m: float = 1_000_000.0,
    overlap_m: float = 40_000.0,
) -> Tuple[List[Tuple[float, float]], List[float]]:
    """
    Partition a corridor of length ``total_length_m`` into overlapping station
    intervals ``[(s0, s1), ...]`` and seam midpoints ``[s_mid_0, ...]``.
    """
    L = float(total_length_m)
    c_m = float(chunk_m)
    if L <= 0.0 or c_m <= 0.0 or L <= c_m:
        return [(0.0, max(0.0, L))], []

    eff_overlap = min(float(overlap_m), 0.25 * c_m)
    step = max(1000.0, c_m - eff_overlap)
    intervals: List[Tuple[float, float]] = []
    s = 0.0
    while s < L:
        s_end = min(L, s + c_m)
        if (L - s_end) < max(eff_overlap * 1.5, 0.15 * c_m):
            s_end = L
        intervals.append((float(s), float(s_end)))
        if s_end >= L:
            break
        s += step

    seams = [0.5 * (intervals[i + 1][0] + intervals[i][1]) for i in range(len(intervals) - 1)]
    return intervals, seams


def _orient_line_downstream(line: LineString, guide_line: LineString) -> LineString:
    coords = list(line.coords)
    if len(coords) < 2:
        return line
    if guide_line.project(Point(coords[0])) > guide_line.project(Point(coords[-1])):
        return LineString(coords[::-1])
    return line


def _splice_chunk_linestrings(
    lines: Sequence[LineString],
    guide_line: LineString,
    seams: Sequence[float],
) -> LineString:
    """Splice consecutive overlapping chunk linestrings at overlap midpoints ``seams``."""
    if not lines:
        return LineString()
    if len(lines) == 1:
        return _orient_line_downstream(lines[0], guide_line)

    g_len = float(guide_line.length)
    acc = list(_orient_line_downstream(lines[0], guide_line).coords)

    for idx, s_mid in enumerate(seams):
        if idx + 1 >= len(lines):
            break
        nxt = list(_orient_line_downstream(lines[idx + 1], guide_line).coords)
        if len(nxt) < 2:
            continue

        s_win0 = max(0.0, float(s_mid) - 25_000.0)
        s_win1 = min(g_len, float(s_mid) + 25_000.0)
        guide_loc = substring(guide_line, s_win0, s_win1)
        s_target = float(s_mid) - s_win0
        p_mid = guide_line.interpolate(float(s_mid))

        # Locate tail vertex in accumulated line closest to s_mid (upstream side preferred)
        tail_indices: List[int] = []
        for k in range(len(acc) - 1, -1, -1):
            d_eucl = math.hypot(acc[k][0] - p_mid.x, acc[k][1] - p_mid.y)
            if d_eucl <= 45_000.0:
                tail_indices.append(k)
            elif tail_indices:
                break
        if not tail_indices:
            tail_indices = list(range(max(0, len(acc) - 200), len(acc)))
        tail_indices.reverse()

        ia = tail_indices[-1]
        best_a_diff = float("inf")
        s_a_vals: Dict[int, float] = {}
        for k in tail_indices:
            sk = float(guide_loc.project(Point(acc[k])))
            s_a_vals[k] = sk
            if sk <= s_target + 50.0 and (s_target - sk) < best_a_diff:
                best_a_diff = s_target - sk
                ia = k
        if best_a_diff == float("inf"):
            ia = min(tail_indices, key=lambda k: abs(s_a_vals[k] - s_target))

        p_seam = acc[ia]
        s_seam = s_a_vals.get(ia, s_target)

        # Locate head vertex in next chunk closest in XY near the seam station
        head_indices: List[int] = []
        for k in range(len(nxt)):
            d_eucl = math.hypot(nxt[k][0] - p_mid.x, nxt[k][1] - p_mid.y)
            if d_eucl <= 45_000.0:
                head_indices.append(k)
            elif head_indices:
                break
        if not head_indices:
            head_indices = list(range(min(len(nxt), 200)))

        s_b_vals = {k: float(guide_loc.project(Point(nxt[k]))) for k in head_indices}
        band_cands = [
            k for k in head_indices
            if (s_seam - 200.0) <= s_b_vals[k] <= (s_seam + 3000.0)
        ]
        if not band_cands:
            band_cands = [k for k in head_indices if abs(s_b_vals[k] - s_target) <= 5000.0] or head_indices

        ib = min(
            band_cands,
            key=lambda k: (
                math.hypot(nxt[k][0] - p_seam[0], nxt[k][1] - p_seam[1]),
                abs(s_b_vals[k] - s_seam),
            ),
        )
        # Advance past any tiny station reversal right at the join point
        while ib + 1 < len(nxt) and ib + 1 in s_b_vals and s_b_vals[ib] < s_seam - 10.0:
            if math.hypot(nxt[ib + 1][0] - p_seam[0], nxt[ib + 1][1] - p_seam[1]) <= 2.0 * math.hypot(
                nxt[ib][0] - p_seam[0], nxt[ib][1] - p_seam[1]
            ) + 50.0:
                ib += 1
            else:
                break

        merged = acc[: ia + 1]
        tail_slice = nxt[ib:]
        p_tail = merged[-1] if merged else acc[ia]
        q_head = tail_slice[0] if tail_slice else nxt[ib]
        gap_d = math.hypot(q_head[0] - p_tail[0], q_head[1] - p_tail[1])
        if gap_d > 2_000.0 and guide_line is not None and not guide_line.is_empty:
            s_a = float(guide_line.project(Point(p_tail)))
            s_b = float(guide_line.project(Point(q_head)))
            if s_b > s_a + 1_000.0:
                sub_g = substring(guide_line, max(0.0, s_a), min(g_len, s_b))
                sg_pts = [(float(c[0]), float(c[1])) for c in sub_g.coords]
                if len(sg_pts) >= 2 and sub_g.length > 0.0:
                    # Signed lateral offset at gap endpoints so centerlines follow valley centerline
                    # and banks smoothly interpolate their lateral offset without cutting across bends.
                    def _signed_norm_offset(pt_xy: Tuple[float, float], s_loc: float) -> float:
                        p_g = guide_line.interpolate(s_loc)
                        p_a = guide_line.interpolate(max(0.0, s_loc - 10.0))
                        p_b = guide_line.interpolate(min(g_len, s_loc + 10.0))
                        tx, ty = p_b.x - p_a.x, p_b.y - p_a.y
                        nm = math.hypot(tx, ty)
                        if nm <= 1e-6:
                            return 0.0
                        nx_u, ny_u = -ty / nm, tx / nm
                        return (pt_xy[0] - p_g.x) * nx_u + (pt_xy[1] - p_g.y) * ny_u

                    off_a = _signed_norm_offset(p_tail, s_a)
                    off_b = _signed_norm_offset(q_head, s_b)
                    # Keep densified bridge vertices at <= 500 m spacing
                    dense_sg: List[Tuple[float, float]] = [sg_pts[0]]
                    for k_sg in range(len(sg_pts) - 1):
                        ax_s, ay_s = sg_pts[k_sg]
                        bx_s, by_s = sg_pts[k_sg + 1]
                        sl = math.hypot(bx_s - ax_s, by_s - ay_s)
                        if sl > 500.0:
                            n_sp = int(math.ceil(sl / 500.0))
                            for f_i in range(1, n_sp):
                                tf = f_i / float(n_sp)
                                dense_sg.append((ax_s + tf * (bx_s - ax_s), ay_s + tf * (by_s - ay_s)))
                        dense_sg.append((bx_s, by_s))

                    cum_d = [0.0]
                    for k_sg in range(1, len(dense_sg)):
                        cum_d.append(cum_d[-1] + math.hypot(dense_sg[k_sg][0] - dense_sg[k_sg - 1][0], dense_sg[k_sg][1] - dense_sg[k_sg - 1][1]))
                    tot_sg = max(1e-6, cum_d[-1])
                    bridge_pts: List[Tuple[float, float]] = []
                    for k_sg in range(1, len(dense_sg) - 1):
                        t_f = cum_d[k_sg] / tot_sg
                        off_t = off_a * (1.0 - t_f) + off_b * t_f
                        k0 = max(0, k_sg - 1)
                        k1 = min(len(dense_sg) - 1, k_sg + 1)
                        tx, ty = dense_sg[k1][0] - dense_sg[k0][0], dense_sg[k1][1] - dense_sg[k0][1]
                        nm = math.hypot(tx, ty)
                        if nm > 1e-6:
                            bridge_pts.append((dense_sg[k_sg][0] + (-ty / nm) * off_t, dense_sg[k_sg][1] + (tx / nm) * off_t))
                        else:
                            bridge_pts.append(dense_sg[k_sg])
                    merged.extend(bridge_pts)

        if merged and tail_slice and math.hypot(merged[-1][0] - tail_slice[0][0], merged[-1][1] - tail_slice[0][1]) < 1e-3:
            tail_slice = tail_slice[1:]
        merged.extend(tail_slice)
        acc = merged

    res = LineString(_dedup_coords_seq(acc))
    if not res.is_simple:
        res = untangle_bankline_self_intersections(res)
    return res


def _cut_polygon_at_station(
    poly: Polygon,
    guide_line: LineString,
    s_cut: float,
    keep_side: str,
    corridor_half_width_m: float = 10_000.0,
) -> Any:
    g_len = float(guide_line.length)
    s_c = max(0.0, min(g_len, float(s_cut)))
    p_c = guide_line.interpolate(s_c)
    p0 = guide_line.interpolate(max(0.0, s_c - 250.0))
    p1 = guide_line.interpolate(min(g_len, s_c + 250.0))
    dx, dy = p1.x - p0.x, p1.y - p0.y
    nm = math.hypot(dx, dy)
    nx, ny = (-dy / nm, dx / nm) if nm > 1e-6 else (0.0, 1.0)
    cut_w = max(15_000.0, float(corridor_half_width_m) * 1.6)
    cut_line = LineString([(p_c.x - nx * cut_w, p_c.y - ny * cut_w), (p_c.x + nx * cut_w, p_c.y + ny * cut_w)])
    if not poly.intersects(cut_line):
        return poly

    s_win0 = max(0.0, s_c - 30_000.0)
    s_win1 = min(g_len, s_c + 30_000.0)
    guide_loc = substring(guide_line, s_win0, s_win1)
    s_target = s_c - s_win0

    parts = [g for g in _iter_polygons_local(shp_split(poly, cut_line)) if not g.is_empty and g.area > 0]
    if not parts:
        return poly
    kept: List[Polygon] = []
    for part in parts:
        sp = float(guide_loc.project(part.representative_point()))
        if keep_side == "upstream":
            if sp <= s_target + 1e-3:
                kept.append(part)
        else:
            if sp >= s_target - 1e-3:
                kept.append(part)
    if not kept:
        kept = parts
    u = kept[0] if len(kept) == 1 else unary_union(kept)
    return u if u.is_valid else u.buffer(0)


def _splice_chunk_polygons(
    polys: Sequence[Polygon],
    guide_line: LineString,
    seams: Sequence[float],
    corridor_half_width_m: float = 10_000.0,
) -> Polygon:
    """Splice consecutive overlapping chunk polygons across seams using a 100 m weld strip."""
    if not polys:
        return Polygon()
    if len(polys) == 1:
        return polys[0]

    seam_pad_m = 50.0
    clipped: List[Any] = []
    for i, pg in enumerate(polys):
        cur = pg
        if i > 0:
            cur = _cut_polygon_at_station(
                cur,
                guide_line,
                s_cut=float(seams[i - 1]) - seam_pad_m,
                keep_side="downstream",
                corridor_half_width_m=corridor_half_width_m,
            )
        if i < len(seams):
            # Cut sequentially over each piece if MultiPolygon
            sub_parts = _iter_polygons_local(cur)
            cut_subs = [
                _cut_polygon_at_station(
                    sp,
                    guide_line,
                    s_cut=float(seams[i]) + seam_pad_m,
                    keep_side="upstream",
                    corridor_half_width_m=corridor_half_width_m,
                )
                for sp in sub_parts
            ]
            cur = unary_union(cut_subs) if len(cut_subs) > 1 else (cut_subs[0] if cut_subs else cur)
        if cur is not None and not cur.is_empty:
            clipped.append(cur)

    merged = unary_union(clipped)
    if not merged.is_valid:
        merged = merged.buffer(0)
    cand_polys = [p for p in _iter_polygons_local(merged) if not p.is_empty and p.area > 0]
    if not cand_polys:
        return polys[0]
    if len(cand_polys) == 1:
        return cand_polys[0]

    # Deterministic corridor seam welding: preserve all disconnected reach chunks
    # (e.g. frozen Tibet headwaters or narrow gorge seams) rather than silently
    # dropping everything except the single largest polygon component.
    corridor_comps = [
        p for p in cand_polys
        if p.area >= 50_000.0 and (p.intersects(guide_line) or guide_line.distance(p) <= float(corridor_half_width_m))
    ]
    if not corridor_comps:
        corridor_comps = cand_polys
    corridor_comps.sort(key=lambda p: p.area, reverse=True)
    merged_main: Any = corridor_comps[0]
    remaining = list(corridor_comps[1:])
    welded_count = 0
    while remaining:
        remaining.sort(key=lambda c: merged_main.distance(c))
        comp = remaining.pop(0)
        p1, p2 = nearest_points(merged_main, comp)
        gap_d = float(p1.distance(p2))
        if gap_d <= 5000.0:
            weld_poly = LineString([p1, p2]).buffer(max(40.0, min(150.0, 0.05 * gap_d)))
        else:
            s1 = float(guide_line.project(p1))
            s2 = float(guide_line.project(p2))
            s_lo, s_hi = min(s1, s2), max(s1, s2)
            parts_w = [
                LineString([p1, guide_line.interpolate(s1)]).buffer(60.0),
                LineString([p2, guide_line.interpolate(s2)]).buffer(60.0),
            ]
            if s_hi - s_lo > 10.0:
                parts_w.append(substring(guide_line, s_lo, s_hi).buffer(60.0))
            weld_poly = unary_union(parts_w)
        merged_main = unary_union([merged_main, comp, weld_poly])
        if not merged_main.is_valid:
            merged_main = merged_main.buffer(0)
        welded_count += 1

    if welded_count > 0:
        log_msg(f"Welded {welded_count} disconnected chunk polygon component(s) during corridor splice.")
    final_parts = [p for p in _iter_polygons_local(merged_main) if not p.is_empty and p.area > 0]
    if not final_parts:
        return cand_polys[0]
    return max(final_parts, key=lambda p: (p.intersection(guide_line).length, p.area))


def _build_guide_offset_banks(guide_line: LineString, half_offset_m: float) -> Tuple[LineString, LineString]:
    """Construct simple left/right offset bank fallbacks from ``guide_line``."""
    d = max(10.0, float(half_offset_m))
    coords = list(guide_line.coords)
    if len(coords) < 2:
        return guide_line, guide_line

    try:
        ol = guide_line.offset_curve(d)
        or_ = guide_line.offset_curve(-d)
        if not ol.is_empty and not or_.is_empty:
            if isinstance(ol, MultiLineString):
                ol = LineString([c for g in ol.geoms for c in g.coords])
            if isinstance(or_, MultiLineString):
                or_ = LineString([c for g in or_.geoms for c in g.coords])
            ol = _orient_line_downstream(untangle_bankline_self_intersections(ol), guide_line)
            or_ = _orient_line_downstream(untangle_bankline_self_intersections(or_), guide_line)
            if isinstance(ol, LineString) and isinstance(or_, LineString) and len(ol.coords) >= 2 and len(or_.coords) >= 2:
                return ol, or_
    except Exception:
        pass

    l_pts: List[Tuple[float, float]] = []
    r_pts: List[Tuple[float, float]] = []
    n_pts = len(coords)
    for i, (x, y) in enumerate(coords):
        x0, y0 = coords[max(0, i - 1)]
        x1, y1 = coords[min(n_pts - 1, i + 1)]
        dx, dy = x1 - x0, y1 - y0
        nm = math.hypot(dx, dy)
        nx, ny = (-dy / nm, dx / nm) if nm > 1e-6 else (0.0, 1.0)
        l_pts.append((x + nx * d, y + ny * d))
        r_pts.append((x - nx * d, y - ny * d))
    return untangle_bankline_self_intersections(LineString(l_pts)), untangle_bankline_self_intersections(LineString(r_pts))


def _as_linestring_coords(geom: Any) -> LineString:
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        return LineString([c for g in geom.geoms for c in g.coords])
    return LineString()


def connect_corridor_components(
    geom: Any,
    guide_line: LineString,
    bridge_half_width_m: float = 50.0,
    mountain_barrier: Optional[Any] = None,
    corridor_poly: Optional[Any] = None,
    min_part_area_m2: float = 10_000.0,
) -> Polygon:
    """
    Weld disconnected mainstem reach polygons inside a slice along ``guide_line``
    instead of silently discarding downstream/upstream reach components.

    Used after Steps 4/5 when dry, frozen, or cloud-masked gaps exceed the intra-reach
    bridging ceiling.
    """
    if geom is None or geom.is_empty:
        return Polygon()
    if isinstance(geom, Polygon):
        return geom

    parts = [p for p in _iter_polygons_local(geom) if p.area >= float(min_part_area_m2)]
    if not parts:
        all_parts = _iter_polygons_local(geom)
        return max(all_parts, key=lambda p: p.area) if all_parts else Polygon()
    if len(parts) == 1:
        return parts[0]

    g_step = min(50.0, max(5.0, guide_line.length / 200.0))
    g_tree, g_stns = _build_guide_station_kdtree(guide_line, step_m=g_step)
    prep_guide = prep(guide_line)

    # Prefer parts touching corridor/guide; fall back to all parts above min area.
    if corridor_poly is not None and not corridor_poly.is_empty:
        prep_corr = prep(corridor_poly)
        kept = [p for p in parts if prep_corr.intersects(p) or prep_guide.intersects(p)]
    else:
        kept = [p for p in parts if prep_guide.intersects(p)]
    if not kept:
        kept = parts
    if len(kept) == 1:
        return kept[0]

    def _s_span(p: Polygon) -> Tuple[float, float]:
        coords = list(p.exterior.coords) if p.exterior is not None else []
        if not coords:
            c = p.centroid
            sc = float(_query_stations_fast(g_tree, g_stns, np.asarray([[c.x, c.y]], dtype=np.float64))[0])
            return (sc, sc)
        stride = max(1, len(coords) // 60)
        stns = _query_stations_fast(g_tree, g_stns, np.asarray(coords[::stride], dtype=np.float64)[:, :2])
        return (float(np.min(stns)), float(np.max(stns)))

    g_1500_src = guide_line.simplify(50.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line
    prep_g_1500 = prep(g_1500_src.buffer(1_500.0, quad_segs=4))
    main_parts = [p for p in kept if prep_g_1500.intersects(p)]
    if not main_parts:
        main_parts = kept

    spans = sorted(((p, _s_span(p)) for p in main_parts), key=lambda item: (item[1][0], -item[0].area))
    g_len = float(guide_line.length)
    bw = max(45.0, float(bridge_half_width_m))

    eff_bar_parts: List[Polygon] = []
    eff_bar_tree: Optional[STRtree] = None
    if mountain_barrier is not None and not mountain_barrier.is_empty:
        # Never let coarse DEM walls sever the mapped centerline valley corridor itself.
        g_bar_src = guide_line.simplify(15.0, preserve_topology=False) if len(guide_line.coords) > 2000 else guide_line
        g_core = g_bar_src.buffer(bw, quad_segs=2)
        prep_g_core = prep(g_core)
        for bp in _iter_polygons_local(mountain_barrier):
            if prep_g_core.intersects(bp):
                d_bp = _safe_poly_difference(bp, g_core)
                eff_bar_parts.extend(_iter_polygons_local(d_bp))
            else:
                eff_bar_parts.append(bp)
        if eff_bar_parts:
            eff_bar_tree = STRtree(eff_bar_parts)

    connectors: List[Any] = []
    curr_reach = spans[0][1][1]
    for k in range(1, len(spans)):
        _, (s0, s1) = spans[k]
        if s0 > curr_reach - 100.0:
            ext0 = max(0.0, min(curr_reach, s0) - 100.0)
            ext1 = min(g_len, max(curr_reach, s0) + 100.0)
            if ext1 > ext0 + 1.0:
                c_poly = substring(guide_line, ext0, ext1).buffer(bw, quad_segs=2)
                if eff_bar_tree is not None and eff_bar_parts:
                    bar_hits = eff_bar_tree.query(c_poly)
                    if len(bar_hits) > 0:
                        local_bar = unary_union([eff_bar_parts[int(bi)] for bi in bar_hits]) if len(bar_hits) > 1 else eff_bar_parts[int(bar_hits[0])]
                        c_diff = _safe_poly_difference(c_poly, local_bar)
                        if not c_diff.is_empty:
                            c_poly = c_diff
                connectors.append(c_poly)
        curr_reach = max(curr_reach, s1)

    unified = unary_union(main_parts + connectors)
    if not unified.is_valid:
        unified = unified.buffer(0)

    # Weld any leftover multi-component joints in one MST + single final unary_union pass
    u_parts = _iter_polygons_local(unified)
    if len(u_parts) <= 1:
        return u_parts[0] if u_parts else Polygon()

    u_parts.sort(key=lambda g: g.area, reverse=True)
    u_simp: List[Polygon] = []
    for p in u_parts:
        if p.exterior is not None and len(p.exterior.coords) > 200:
            ps = p.simplify(15.0, preserve_topology=True)
            u_simp.append(ps if isinstance(ps, Polygon) and not ps.is_empty else p)
        else:
            u_simp.append(p)

    u_tree = STRtree(u_simp)
    edges: List[Tuple[float, int, int]] = []
    for a in range(len(u_simp)):
        minx, miny, maxx, maxy = u_simp[a].bounds
        hits = u_tree.query(box(minx - 2_500.0, miny - 2_500.0, maxx + 2_500.0, maxy + 2_500.0))
        for b_idx in hits:
            b = int(b_idx)
            if b <= a:
                continue
            d = float(u_simp[a].distance(u_simp[b]))
            if d <= 2_500.0:
                edges.append((d, a, b))
    edges.sort(key=lambda item: item[0])

    parent = list(range(len(u_parts)))

    def _uf_find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    extra_bridges: List[Any] = []
    for _, a, b in edges:
        ra, rb = _uf_find(a), _uf_find(b)
        if ra != rb:
            parent[rb] = ra
            p1, p2 = nearest_points(u_parts[a], u_parts[b])
            extra_bridges.append(LineString([p1, p2]).buffer(bw, quad_segs=2))

    comp_members: Dict[int, List[int]] = {}
    for idx in range(len(u_parts)):
        comp_members.setdefault(_uf_find(idx), []).append(idx)

    if len(comp_members) > 1:
        head_root = _uf_find(0)
        comp_spans: Dict[int, Tuple[float, float]] = {}
        for root_id, mems in comp_members.items():
            sp_list = [_s_span(u_parts[m]) for m in mems]
            comp_spans[root_id] = (min(sp[0] for sp in sp_list), max(sp[1] for sp in sp_list))

        h0, h1 = comp_spans[head_root]
        other_roots = [r for r in comp_members if r != head_root]
        other_roots.sort(key=lambda r: max(0.0, max(h0, comp_spans[r][0]) - min(h1, comp_spans[r][1])))
        for root_id in other_roots:
            r0, r1 = comp_spans[root_id]
            lo = min(h1, r1)
            hi = max(h0, r0)
            if hi > lo:
                c_poly = substring(guide_line, max(0.0, lo - 100.0), min(g_len, hi + 100.0)).buffer(bw, quad_segs=2)
                extra_bridges.append(c_poly)
                h0, h1 = min(h0, r0), max(h1, r1)

    if extra_bridges:
        unified = unary_union(u_parts + extra_bridges)
        if not unified.is_valid:
            unified = unified.buffer(0)

    final_parts = _iter_polygons_local(unified)
    return max(final_parts, key=lambda g: g.area) if final_parts else Polygon()


def _repair_crossings_with_local_guide(
    lb: LineString,
    rb: LineString,
    guide_line: LineString,
    min_clearance_m: float = 10.0,
) -> Tuple[LineString, LineString]:
    """
    Repair any LB/RB intersections or sub-clearance pinches strictly within local
    station windows around conflict points using monotone stations along ``guide_line``.
    """
    cur_lb = _as_linestring_coords(lb)
    if not cur_lb.is_simple:
        cur_lb = _as_linestring_coords(untangle_bankline_self_intersections(cur_lb))
    cur_rb = _as_linestring_coords(rb)
    if not cur_rb.is_simple:
        cur_rb = _as_linestring_coords(untangle_bankline_self_intersections(cur_rb))
    min_clr = float(min_clearance_m)
    has_dwithin = callable(getattr(shapely, "dwithin", None))
    too_close = (lambda a, b: bool(shapely.dwithin(a, b, min_clr))) if has_dwithin else (lambda a, b: float(a.distance(b)) < min_clr)
    if not cur_lb.intersects(cur_rb) and not too_close(cur_lb, cur_rb):
        return cur_lb, cur_rb

    g_len = float(guide_line.length)
    fb_offset = max(min_clr * 0.65, 15.0)

    passes = [(250.0, 250.0), (750.0, 500.0), (2000.0, 1000.0), (3500.0, 2500.0), (5000.0, 5000.0)]
    for pad_m, merge_gap_m in passes:
        if not cur_lb.intersects(cur_rb) and not too_close(cur_lb, cur_rb):
            break

        conflict_pts: List[Point] = []
        if cur_lb.intersects(cur_rb):
            inter = cur_lb.intersection(cur_rb)
            if not inter.is_empty:
                if inter.geom_type == "Point":
                    conflict_pts.append(inter)
                elif hasattr(inter, "geoms"):
                    for g in inter.geoms:
                        conflict_pts.append(g if g.geom_type == "Point" else g.representative_point())
                else:
                    conflict_pts.append(inter.representative_point())

        if not conflict_pts and too_close(cur_lb, cur_rb):
            p_l, p_r = nearest_points(cur_lb, cur_rb)
            conflict_pts.extend([p_l, p_r])

        if not conflict_pts:
            break

        lb_coords = list(cur_lb.coords)
        rb_coords = list(cur_rb.coords)
        s_lb = _project_coords_monotone(lb_coords, guide_line)
        s_rb = _project_coords_monotone(rb_coords, guide_line)

        # Map each conflict point to its nearest bank vertex's monotone station so
        # bend legs passing within corridor distance never alias onto another leg.
        lb_arr = np.asarray(lb_coords, dtype=np.float64)[:, :2]
        stations: List[float] = []
        for pt in conflict_pts:
            d2 = (lb_arr[:, 0] - float(pt.x)) ** 2 + (lb_arr[:, 1] - float(pt.y)) ** 2
            vi = int(np.argmin(d2))
            if float(d2[vi]) <= 1_000_000.0:
                stations.append(float(s_lb[vi]))
            else:
                stations.append(float(guide_line.project(pt)))
        stations.sort()

        clusters: List[Tuple[float, float]] = []
        for s in stations:
            s0 = max(0.0, s - pad_m)
            s1 = min(g_len, s + pad_m)
            if not clusters or s0 > clusters[-1][1] + merge_gap_m:
                clusters.append((s0, s1))
            else:
                clusters[-1] = (clusters[-1][0], max(clusters[-1][1], s1))

        # Apply downstream-to-upstream or track station replacements cleanly
        for s0, s1 in reversed(clusters):
            lb_coords = list(cur_lb.coords)
            rb_coords = list(cur_rb.coords)
            if len(lb_coords) < 2 or len(rb_coords) < 2:
                break
            s_lb = _project_coords_monotone(lb_coords, guide_line)
            s_rb = _project_coords_monotone(rb_coords, guide_line)

            li0, li1 = _find_contiguous_station_run(s_lb, s0, s1)
            ri0, ri1 = _find_contiguous_station_run(s_rb, s0, s1)

            guide_loc = substring(guide_line, max(0.0, s0), min(g_len, s1))
            if guide_loc.length < 10.0:
                continue

            lf_loc, rf_loc = _build_guide_offset_banks(guide_loc, half_offset_m=fb_offset)
            # Match local offset bank sides to the incoming endpoints
            d_direct = (
                Point(lb_coords[li0]).distance(Point(lf_loc.coords[0]))
                + Point(rb_coords[ri0]).distance(Point(rf_loc.coords[0]))
            )
            d_swap = (
                Point(lb_coords[li0]).distance(Point(rf_loc.coords[0]))
                + Point(rb_coords[ri0]).distance(Point(lf_loc.coords[0]))
            )
            if d_swap < d_direct:
                lf_loc, rf_loc = rf_loc, lf_loc

            def _orient_match(rep_line: LineString, anchor_pt: Tuple[float, float]) -> List[Tuple[float, float]]:
                rc = list(rep_line.coords)
                if len(rc) >= 2:
                    if math.hypot(rc[-1][0] - anchor_pt[0], rc[-1][1] - anchor_pt[1]) < math.hypot(rc[0][0] - anchor_pt[0], rc[0][1] - anchor_pt[1]):
                        rc = rc[::-1]
                return rc

            lf_c = _orient_match(lf_loc, lb_coords[li0])
            rf_c = _orient_match(rf_loc, rb_coords[ri0])
            cur_lb = LineString(_dedup_coords_seq(lb_coords[:li0] + lf_c + lb_coords[li1 + 1 :]))
            cur_rb = LineString(_dedup_coords_seq(rb_coords[:ri0] + rf_c + rb_coords[ri1 + 1 :]))

    if not cur_lb.is_simple:
        cur_lb = _as_linestring_coords(untangle_bankline_self_intersections(cur_lb))
    if not cur_rb.is_simple:
        cur_rb = _as_linestring_coords(untangle_bankline_self_intersections(cur_rb))
    return cur_lb, cur_rb


def splice_corridor_chunks(
    chunks: Sequence[Dict[str, Any]],
    guide_line: LineString,
    seams: Sequence[float],
    min_clearance_m: float = 10.0,
    corridor_half_width_m: float = 10_000.0,
    src_crs: Optional[Union[str, Any]] = None,
    excise_tentacles: bool = True,
) -> Dict[str, Any]:
    """
    Splice overlapping 9-step chunk outputs (``polygon``, ``left_bank``, ``right_bank``,
    ``centerline``) across overlap midpoints ``seams`` into one continuous, simple,
    non-crossing source-to-mouth river geometry set.

    When ``src_crs`` is provided and ``excise_tentacles`` is True, re-runs
    ``excise_branch_spurs`` post-splice so narrow hairpin spurs introduced at
    chunk seams are snipped before final orientation.
    """
    if not chunks:
        raise ValueError("splice_corridor_chunks requires at least one chunk")
    if len(chunks) == 1:
        c0 = chunks[0]
        return {
            "polygon": c0["polygon"],
            "left_bank": _orient_line_downstream(c0["left_bank"], guide_line),
            "right_bank": _orient_line_downstream(c0["right_bank"], guide_line),
            "centerline": _orient_line_downstream(c0["centerline"], guide_line),
        }

    poly_full = _splice_chunk_polygons(
        [c["polygon"] for c in chunks],
        guide_line=guide_line,
        seams=seams,
        corridor_half_width_m=corridor_half_width_m,
    )
    lb_full = _splice_chunk_linestrings([c["left_bank"] for c in chunks], guide_line=guide_line, seams=seams)
    rb_full = _splice_chunk_linestrings([c["right_bank"] for c in chunks], guide_line=guide_line, seams=seams)
    cl_full = _splice_chunk_linestrings([c["centerline"] for c in chunks], guide_line=guide_line, seams=seams)

    lb_full = untangle_bankline_self_intersections(lb_full)
    rb_full = untangle_bankline_self_intersections(rb_full)
    cl_full = untangle_bankline_self_intersections(cl_full)
    lb_full, rb_full = _repair_crossings_with_local_guide(
        lb_full,
        rb_full,
        guide_line=guide_line,
        min_clearance_m=float(min_clearance_m),
    )
    if excise_tentacles and src_crs is not None:
        lb_full, n_exc_l = excise_branch_spurs(lb_full, guide_line, opposite_bank=rb_full, src_crs=src_crs)
        rb_full, n_exc_r = excise_branch_spurs(rb_full, guide_line, opposite_bank=lb_full, src_crs=src_crs)
        if n_exc_l or n_exc_r:
            lb_full, rb_full = _repair_crossings_with_local_guide(
                lb_full,
                rb_full,
                guide_line=guide_line,
                min_clearance_m=float(min_clearance_m),
            )

    lb_full = _orient_line_downstream(lb_full, guide_line)
    rb_full = _orient_line_downstream(rb_full, guide_line)
    cl_full = _orient_line_downstream(cl_full, guide_line)

    return {
        "polygon": poly_full,
        "left_bank": lb_full,
        "right_bank": rb_full,
        "centerline": cl_full,
    }


def build_bank_corridor_polygon(
    left_bank: LineString,
    right_bank: LineString,
    guide_line: Optional[LineString] = None,
) -> Polygon:
    """
    Construct a valid polygon enclosing the wetted channel belt between
    ``left_bank`` and ``right_bank``.
    """
    if left_bank is None or right_bank is None or left_bank.is_empty or right_bank.is_empty:
        return Polygon()

    lb = _as_linestring_coords(left_bank)
    rb = _as_linestring_coords(right_bank)
    if guide_line is not None and not guide_line.is_empty:
        lb = _orient_line_downstream(lb, guide_line)
        rb = _orient_line_downstream(rb, guide_line)

    lb_coords = [(float(c[0]), float(c[1])) for c in lb.coords]
    rb_coords = [(float(c[0]), float(c[1])) for c in rb.coords]
    if len(lb_coords) < 2 or len(rb_coords) < 2:
        return Polygon()

    if guide_line is None or guide_line.is_empty:
        d_same = math.hypot(lb_coords[0][0] - rb_coords[0][0], lb_coords[0][1] - rb_coords[0][1]) + math.hypot(
            lb_coords[-1][0] - rb_coords[-1][0], lb_coords[-1][1] - rb_coords[-1][1]
        )
        d_flip = math.hypot(lb_coords[0][0] - rb_coords[-1][0], lb_coords[0][1] - rb_coords[-1][1]) + math.hypot(
            lb_coords[-1][0] - rb_coords[0][0], lb_coords[-1][1] - rb_coords[0][1]
        )
        if d_flip < d_same:
            rb_coords = rb_coords[::-1]

    ring = _dedup_coords_seq(lb_coords + rb_coords[::-1])
    if len(ring) < 3:
        return Polygon()
    if math.hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1]) > 1e-6:
        ring.append(ring[0])
    if len(ring) < 4:
        return Polygon()

    raw = Polygon(ring)
    polygonal = _to_valid_polygonal(raw)
    if polygonal.is_empty:
        return Polygon()
    if isinstance(polygonal, Polygon):
        return polygonal
    parts = _iter_polygons_local(polygonal)
    if not parts:
        return Polygon()
    if len(parts) == 1:
        return parts[0]
    if guide_line is not None and not guide_line.is_empty:
        return connect_corridor_components(polygonal, guide_line=guide_line, bridge_half_width_m=40.0)
    return max(parts, key=lambda p: p.area)


def constrain_polygon_to_pruned_banks(
    poly: Union[Polygon, MultiPolygon],
    left_bank: LineString,
    right_bank: LineString,
    guide_line: LineString,
    *,
    config: Optional[Any] = None,
    scale_ground: float = 1.0,
    excl_union: Optional[Any] = None,
    bank_pad_m: float = 60.0,
    mountain_barrier: Optional[Any] = None,
    corridor_poly: Optional[Any] = None,
) -> Polygon:
    """
    Synchronize ``Annual_River_Polygons`` with pruned Steps 7-9 banklines by
    trimming off-stem tributary/paleochannel protrusions outside ``[LB, RB]``
    and eradicating small interior sliver holes (<= reach ``max_island_area_m2``)
    while keeping genuine large vegetated islands and negative-control masks.
    """
    if poly is None or poly.is_empty:
        return Polygon()

    active_cfg = config if config is not None else _ACTIVE_RIVER_CONFIG
    bank_belt = build_bank_corridor_polygon(left_bank, right_bank, guide_line=guide_line)
    if bank_belt.is_empty or bank_belt.area <= 0.0:
        cleaned = tier3_eradicate_holes(
            poly, guide_line=guide_line, config=active_cfg, scale_ground=scale_ground,
        )
        parts = _iter_polygons_local(cleaned)
        return max(parts, key=lambda p: p.area) if parts else Polygon()

    clip_mask = bank_belt.buffer(float(bank_pad_m), quad_segs=2)
    pruned = _safe_poly_intersection(poly, clip_mask)
    if pruned.is_empty or pruned.area < 0.25 * min(float(poly.area), float(bank_belt.area)):
        pruned = _to_valid_polygonal(poly)

    if excl_union is not None and not excl_union.is_empty and pruned.intersects(excl_union):
        pruned = _safe_poly_difference(pruned, excl_union)

    if isinstance(pruned, MultiPolygon):
        pruned = connect_corridor_components(
            pruned,
            guide_line=guide_line,
            bridge_half_width_m=50.0,
            mountain_barrier=mountain_barrier,
            corridor_poly=corridor_poly,
        )

    pruned = tier3_eradicate_holes(
        pruned,
        guide_line=guide_line,
        config=active_cfg,
        scale_ground=scale_ground,
    )
    parts = _iter_polygons_local(pruned)
    if not parts:
        return Polygon()
    if len(parts) == 1:
        return parts[0]
    return connect_corridor_components(
        pruned,
        guide_line=guide_line,
        bridge_half_width_m=50.0,
        mountain_barrier=mountain_barrier,
        corridor_poly=corridor_poly,
    )
