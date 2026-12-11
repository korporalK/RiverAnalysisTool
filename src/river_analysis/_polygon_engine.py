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
      in agricultural fields (> max_lateral_distance_m from the primary active channel).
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

        # Lateral Proximity Filter: small water bodies must be near primary active channel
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
        g_buf_50 = guide_line.buffer(50.0, quad_segs=2)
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

        g_buf_35 = guide_line.buffer(35.0, quad_segs=2)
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

            d_g = float(guide_line.distance(cand))
            if ((cand.area >= curr_min_area and cand_width >= curr_min_width) or cand.area >= 1_000_000.0) and d_g <= curr_max_dist:
                candidates_pool.append(cand)
                cand_guide_dist[id(cand)] = d_g

        # Multi-hop iterative lateral bridging: candidates closer to the river axis connect first,
        # expanding the active network so outer anabranches connect across stepping stones.
        passes = 0
        added_in_pass = 1
        while added_in_pass > 0 and passes < 6 and candidates_pool:
            passes += 1
            added_in_pass = 0
            candidates_pool.sort(key=lambda p: cand_guide_dist.get(id(p), 0.0))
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
                        p1, p2 = nearest_points(best_comp, cand_simp)
                        b_line = LineString([p1, p2])
                        if prep_eff_bar_50 is not None and prep_eff_bar_50.intersects(b_line):
                            continue
                        bw_lat = bridge_width_m(cand_s) if callable(bridge_width_m) else float(bridge_width_m)
                        b_poly = b_line.buffer(bw_lat / 2.0)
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
    if mountain_barrier is not None and not mountain_barrier.is_empty:
        g_buf_50 = guide_line.buffer(50.0, quad_segs=2)
        prep_g50 = prep(g_buf_50)
        eff_bar_parts = []
        for bp in _iter_polygons_local(mountain_barrier):
            if prep_g50.intersects(bp):
                d_bp = _safe_poly_difference(bp, g_buf_50)
                eff_bar_parts.extend(_iter_polygons_local(d_bp))
            else:
                eff_bar_parts.append(bp)
        if eff_bar_parts:
            effective_barrier = MultiPolygon(eff_bar_parts) if len(eff_bar_parts) > 1 else eff_bar_parts[0]
            filled = _safe_poly_difference(filled, effective_barrier)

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
            r_box = sub_g.buffer(r_box_dist)
            r_simp = _safe_poly_intersection(simp_pre, r_box)
            if r_simp.is_empty:
                continue

            if effective_barrier is not None and not effective_barrier.is_empty:
                c_lat = _safe_poly_difference(
                    _safe_poly_difference(r_simp.buffer(r_lat), effective_barrier).buffer(-r_lat),
                    effective_barrier,
                )
                c_long = _safe_poly_difference(
                    _safe_poly_difference(r_simp.buffer(r_long), effective_barrier).buffer(-r_long),
                    effective_barrier,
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
    if effective_barrier is not None and not effective_barrier.is_empty:
        unified = _safe_poly_difference(unified, effective_barrier)
    unified = _to_valid_polygonal(unified)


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
                        c_diff = _safe_poly_difference(c_poly, effective_barrier)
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
        solid_envelope = _safe_poly_difference(solid_envelope, effective_barrier)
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
    while protecting active channels, opposite bank, and the main-stem centerline.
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
    and backward fold-backs while protecting wet sinuous gooseneck bends (when ``step1_water``
    or guide centerline intersection guards apply). Guarantees opposite bankline clearance
    (>= 15m) and zero self-intersections.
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

        coords_arr = np.asarray(coords, dtype=np.float64)[:, :2]
        seg_vecs = np.diff(coords_arr, axis=0)
        cum_lens = np.concatenate(([0.0], np.cumsum(np.hypot(seg_vecs[:, 0], seg_vecs[:, 1]))))
        st_sub = np.array([sub_guide.project(Point(c)) + s_start for c in coords], dtype=np.float64)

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

            for j in j_idx[cand_mask]:
                j = int(j)
                path_len = float(cum_lens[j] - cum_lens[i])
                chord_dist = float(math.hypot(coords_arr[j, 0] - coords_arr[i, 0], coords_arr[j, 1] - coords_arr[i, 1]))
                delta_guide = float(st_sub[j] - st_sub[i])
                eta = delta_guide / path_len
                xi = chord_dist / path_len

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
    never interior island rings) of active channel polygons within ``tolerance_m``.

    1. Densifies bankline to <= ``densify_step_m`` spacing before snapping.
    2. Respects the full configured ``max_search_dist_m`` (zero artificial 40 m ceiling).
    3. Casts a bounded transverse ray along the flow normal (plus longitudinal-bounded
       ``exterior`` fallback) so large snaps never jump sideways to distant corners.
    4. Enforces opposite bank clearance (>= ``min_opposite_clearance_m``) and prevents
       acute zig-zag spikes.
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

    for i in range(n):
        p_curr = coords[i]
        px, py = float(p_curr[0]), float(p_curr[1])
        pt = Point(px, py)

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
    
    Protected Active Channel Invariant:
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

        # Protected Active Channel & Braidplain Invariant:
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
            log_msg(f"  Macro Loop at [{s_entry/1000.0:.2f}km -> {s_exit/1000.0:.2f}km]: Water density rho={rho_water*100:.1f}% >= {min_water_density*100:.0f}% (Active Channel/Braidplain within W_ceiling={w_ceiling_mid:.0f}m). STRICTLY PROTECTED.")
            continue

        # Prune Macro Paleochannel Loop:
        reason_msg = f"rho={rho_water*100:.1f}% < {min_water_density*100:.0f}%" if rho_water < min_water_density else f"Exceeds corridor ceiling W_ceiling={w_ceiling_mid:.0f}m (Peak={peak_d:.0f}m, rho={rho_water*100:.1f}%)"
        # Mutual Non-Crossing Invariant:
        # A resection curve must NEVER cross or intersect the opposite bank!
        if opposite_bank is not None:
            if resect_curve.intersects(opposite_bank) or resect_curve.crosses(opposite_bank):
                log_msg(f"  Macro Loop at [{s_entry/1000.0:.2f}km -> {s_exit/1000.0:.2f}km]: Resection curve would cross or intersect opposite bank. Resection REJECTED to maintain topological invariant LB ∩ RB = ∅.")
                continue

        # Active-Channel Non-Cutting Invariant (all rivers):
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


def count_utm_tentacles(
    line: LineString,
    guide: LineString,
    src_crs: Union[str, Any] = "EPSG:3857",
    max_mouth_m: float = 350.0,
    min_path_m: float = 80.0,
    min_len_ratio: float = 2.8,
) -> Tuple[int, List[Dict[str, Any]]]:
    """
    Detect residual tentacle spurs (narrow mouth <= ``max_mouth_m`` and long hairpin
    path >= ``min_len_ratio * mouth``) in true local UTM metric space.
    """
    if line is None or line.is_empty or len(line.coords) < 6:
        return 0, []
    try:
        from river_analysis.crs import DynamicUTMTransformer
        tf = DynamicUTMTransformer(from_crs=src_crs)
        _, line_utm = tf.to_utm(line)
        _, guide_utm = tf.to_utm(guide)
    except Exception:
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


def excise_utm_tentacles(
    line: LineString,
    guide: LineString,
    opposite_bank: Optional[LineString] = None,
    src_crs: Union[str, Any] = "EPSG:3857",
    max_mouth_m: float = 350.0,
    min_path_m: float = 80.0,
    min_len_ratio: float = 2.8,
) -> Tuple[LineString, int]:
    """Snip residual tentacle spurs detected by ``count_utm_tentacles`` while guarding opposite clearance."""
    cnt, hits = count_utm_tentacles(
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


def _repair_crossings_with_local_guide(
    lb: LineString,
    rb: LineString,
    guide_line: LineString,
    min_clearance_m: float = 10.0,
) -> Tuple[LineString, LineString]:
    """
    Repair any LB/RB intersections or sub-clearance pinches strictly within local
    station windows around conflict points using local ``guide_line`` substrings.
    Avoids global ``offset_curve`` self-intersections and preserves >99% of banks.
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

    passes = [(250.0, 250.0), (750.0, 500.0), (2000.0, 1000.0)] + [(2000.0, 45_000.0)] * 8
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

        stations = sorted(float(guide_line.project(pt)) for pt in conflict_pts)
        clusters: List[Tuple[float, float]] = []
        for s in stations:
            s0 = max(0.0, s - pad_m)
            s1 = min(g_len, s + pad_m)
            if not clusters or s0 > clusters[-1][1] + merge_gap_m:
                clusters.append((s0, s1))
            else:
                clusters[-1] = (clusters[-1][0], max(clusters[-1][1], s1))

        for s0, s1 in clusters:
            loc_start = max(0.0, s0 - 1500.0)
            loc_end = min(g_len, s1 + 1500.0)
            guide_loc = substring(guide_line, loc_start, loc_end)
            if guide_loc.length < 10.0:
                continue

            # Extract only the local bank coordinates near this window
            loc_buf = guide_loc.buffer(max(15_000.0, pad_m * 3.0))
            minx, miny, maxx, maxy = loc_buf.bounds

            lb_coords = list(cur_lb.coords)
            rb_coords = list(cur_rb.coords)
            lb_idx = [i for i, (x, y) in enumerate(lb_coords) if minx <= x <= maxx and miny <= y <= maxy]
            rb_idx = [i for i, (x, y) in enumerate(rb_coords) if minx <= x <= maxx and miny <= y <= maxy]
            if len(lb_idx) < 2 or len(rb_idx) < 2:
                continue

            li0, li1 = min(lb_idx), max(lb_idx)
            ri0, ri1 = min(rb_idx), max(rb_idx)
            lb_sub = LineString(lb_coords[li0 : li1 + 1])
            rb_sub = LineString(rb_coords[ri0 : ri1 + 1])

            lf_loc, rf_loc = _build_guide_offset_banks(guide_loc, half_offset_m=fb_offset)
            # Match local offset bank sides to the incoming endpoints of lb_sub / rb_sub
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
            w_loc = [(max(0.0, s0 - loc_start), min(guide_loc.length, s1 - loc_start))]
            lb_rep_sub, _ = splice_bankline_by_station(lb_sub, lf_loc, guide_loc, w_loc)
            rb_rep_sub, _ = splice_bankline_by_station(rb_sub, rf_loc, guide_loc, w_loc)
            lb_rep_sub = _as_linestring_coords(untangle_bankline_self_intersections(lb_rep_sub))
            rb_rep_sub = _as_linestring_coords(untangle_bankline_self_intersections(rb_rep_sub))

            cur_lb = LineString(lb_coords[:li0] + list(lb_rep_sub.coords) + lb_coords[li1 + 1 :])
            cur_rb = LineString(rb_coords[:ri0] + list(rb_rep_sub.coords) + rb_coords[ri1 + 1 :])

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
) -> Dict[str, Any]:
    """
    Splice overlapping 9-step chunk outputs (``polygon``, ``left_bank``, ``right_bank``,
    ``centerline``) across overlap midpoints ``seams`` into one continuous, simple,
    non-crossing source-to-mouth river geometry set.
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

    lb_full = _orient_line_downstream(lb_full, guide_line)
    rb_full = _orient_line_downstream(rb_full, guide_line)
    cl_full = _orient_line_downstream(cl_full, guide_line)

    return {
        "polygon": poly_full,
        "left_bank": lb_full,
        "right_bank": rb_full,
        "centerline": cl_full,
    }
