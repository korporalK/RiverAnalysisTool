# -*- coding: utf-8 -*-
"""
TopographicConstraint.py

Generalized Geomorphic Topographic Constraint Engine.
Computes station-dependent talweg waterbed elevations along any river guide polyline,
derives local relative relief (Height Above Nearest Drainage / HAND), and constructs
impermeable Topographic Barrier polygons that physically prevent streamlines and banklines
from cutting through mountain ridges and bedrock spurs.

Features:
- Completely elevation-invariant & scale-invariant: Works identically in high-altitude
  gorges (Himalayas, Andes, Rockies) and sea-level alluvial plains (Ganga, Mississippi, Amazon).
- Automated Geomorphic Regime Detection: Distinguishes steep bedrock canyons from unconfined
  alluvial plains based on valley wall relief.
- Universal CRS Handling: Dynamically matches DEM raster spatial reference with project CRS.
- C-Optimized Vectorization: Fast raster-to-polygon translation using GDAL & Shapely.

Author: Raihan Ahmad Khan / Antigravity
"""

import os
import sys
import math
import datetime
from typing import Dict, List, Tuple, Optional, Union, Any, Callable
import numpy as np

try:
    from osgeo import gdal, ogr, osr
    gdal.UseExceptions()
    GDAL_AVAILABLE = True
except ImportError:
    GDAL_AVAILABLE = False

try:
    import shapely
    from shapely.geometry import box, LineString, MultiLineString, Point, Polygon, MultiPolygon
    from shapely.ops import transform, unary_union, substring
    from shapely import wkt
    import pyproj
    from scipy.spatial import cKDTree
    from scipy.ndimage import median_filter
    SHAPELY_AVAILABLE = True
except ImportError:
    SHAPELY_AVAILABLE = False


def log_msg(msg: str, level: str = "INFO"):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    formatted = f"[{ts}] [TopographicConstraint] {msg}"
    print(formatted)


class _CachedDEMSampler:
    """Block-cached GDAL raster sampler avoiding slow per-pixel ReadAsArray calls on large VRTs."""

    def __init__(self, dem_ds: Any, block_size: int = 512, max_blocks: int = 64):
        self.dem_ds = dem_ds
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
            arr = self.rb.ReadAsArray(x0, y0, w, h)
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
    """
    Returns (proj_to_dem, dem_to_proj) coordinate transformation functions.
    If source_crs_str matches dem_ds spatial reference, returns (None, None).
    """
    dem_proj = dem_ds.GetProjection()
    if not dem_proj:
        return None, None
    dem_srs = osr.SpatialReference()
    dem_srs.ImportFromWkt(dem_proj)
    src_srs = osr.SpatialReference()
    src_srs.SetFromUserInput(source_crs_str)

    if dem_srs.IsSame(src_srs):
        return None, None

    dem_epsg = dem_srs.GetAuthorityCode(None)
    dem_crs_str = f"EPSG:{dem_epsg}" if dem_epsg else dem_srs.ExportToProj4()

    t_fwd = pyproj.Transformer.from_crs(source_crs_str, dem_crs_str, always_xy=True).transform
    t_inv = pyproj.Transformer.from_crs(dem_crs_str, source_crs_str, always_xy=True).transform
    return t_fwd, t_inv


def extract_riverbed_profile(
    guide_line: Union[LineString, MultiLineString],
    dem_ds: Any,
    sample_interval_m: float = 50.0,
    proj_to_dem: Optional[Callable] = None,
    smoothing_window: int = 11
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Samples the DEM elevation along the river guide polyline at regular station intervals.
    Enforces smooth, downstream-consistent waterbed elevations Z_talweg(s) using a moving median filter.
    
    Returns:
    - stations: 1D array of longitudinal station distances (meters)
    - coords_proj: (N, 2) array of (X, Y) coordinates in projected CRS
    - z_talweg: 1D array of smoothed waterbed elevations (meters)
    """
    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    total_len = guide_line.length
    stations = np.arange(0, total_len + sample_interval_m / 2.0, sample_interval_m)
    if len(stations) < 2:
        stations = np.array([0.0, total_len])

    pts = [guide_line.interpolate(s) for s in stations]
    coords_proj = np.array([[p.x, p.y] for p in pts])

    sampler = _CachedDEMSampler(dem_ds)
    z_raw = []
    for x, y in coords_proj:
        if proj_to_dem:
            dx, dy = proj_to_dem(x, y)
        else:
            dx, dy = x, y
        z_raw.append(sampler.sample_xy(dx, dy))

    z_raw = np.array(z_raw, dtype=float)

    # Fill any NaNs with linear interpolation
    nans = np.isnan(z_raw)
    if np.all(nans):
        z_raw[:] = 0.0
    elif np.any(nans):
        valid_idx = np.where(~nans)[0]
        z_raw[nans] = np.interp(np.where(nans)[0], valid_idx, z_raw[valid_idx])

    # Smooth waterbed profile to filter out bridges, dams, and DEM pixel noise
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
    lateral_offset_m: float = 350.0
) -> Dict[str, Any]:
    """
    Automated Geomorphic Regime Classifier.
    Measures the valley wall relief: Delta Z = Z(lateral valley flank) - Z(riverbed).
    
    Classification:
    - Confined Bedrock Gorge: Mean valley relief > 60m (requires tight closing & barrier constraint)
    - Unconfined Alluvial Plain: Mean valley relief < 20m (open braidplain / floodplain)
    - Semi-Confined Valley: 20m <= Mean valley relief <= 60m
    """
    if not GDAL_AVAILABLE or not os.path.exists(dem_path):
        return {
            "regime": "Alluvial_Plain",
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "is_mountain_gorge": False,
            "recommended_closing_m": 800.0
        }

    dem_ds = gdal.Open(dem_path)
    proj_to_dem, _ = get_srs_transformer(proj_crs, dem_ds)
    eff_interval_m = max(sample_interval_m, guide_line.length / 500.0)
    stations, coords_proj, z_talweg = extract_riverbed_profile(guide_line, dem_ds, eff_interval_m, proj_to_dem)

    if len(stations) < 2:
        return {
            "regime": "Alluvial_Plain",
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "is_mountain_gorge": False,
            "recommended_closing_m": 800.0
        }

    gt = dem_ds.GetGeoTransform()
    rb = dem_ds.GetRasterBand(1)
    x_size = dem_ds.RasterXSize
    y_size = dem_ds.RasterYSize

    reliefs = []
    # Sample transverse cross-sections left and right
    for i in range(1, len(stations) - 1):
        x, y = coords_proj[i]
        dx = coords_proj[i + 1, 0] - coords_proj[i - 1, 0]
        dy = coords_proj[i + 1, 1] - coords_proj[i - 1, 1]
        norm = math.hypot(dx, dy)
        if norm < 1e-3:
            continue
        nx, ny = -dy / norm, dx / norm

        z_river = z_talweg[i]
        for side in [-1.0, 1.0]:
            lx = x + side * nx * lateral_offset_m
            ly = y + side * ny * lateral_offset_m
            if proj_to_dem:
                dlx, dly = proj_to_dem(lx, ly)
            else:
                dlx, dly = lx, ly
            px = int((dlx - gt[0]) / gt[1])
            py = int((dly - gt[3]) / gt[5])
            if 0 <= px < x_size and 0 <= py < y_size:
                val = rb.ReadAsArray(px, py, 1, 1)
                if val is not None:
                    z_flank = float(val[0, 0])
                    reliefs.append(max(0.0, z_flank - z_river))

    mean_relief = float(np.mean(reliefs)) if reliefs else 0.0
    max_relief = float(np.max(reliefs)) if reliefs else 0.0

    # For a river corridor, geomorphic regime classification depends primarily on mean valley relief.
    # A true gorge requires continuous valley confinement (mean >= 50m), or for short localized reaches (< 50 km),
    # strong relief (mean >= 30m and max >= 150m). Single solitary hills along a 2,000 km alluvial river do not make it a gorge.
    is_gorge = mean_relief >= 50.0 or (mean_relief >= 30.0 and max_relief >= 150.0 and guide_line.length < 50000.0)
    if is_gorge:
        regime = "Confined_Bedrock_Gorge"
        rec_closing = 60.0
    elif mean_relief >= 25.0:
        regime = "Semi_Confined_Valley"
        rec_closing = 200.0
    else:
        regime = "Unconfined_Alluvial_Plain"
        rec_closing = 800.0

    return {
        "regime": regime,
        "mean_relief_m": round(mean_relief, 1),
        "max_relief_m": round(max_relief, 1),
        "is_mountain_gorge": is_gorge,
        "recommended_closing_m": rec_closing
    }


def _normalize_guide_line(guide_line: Union[LineString, MultiLineString]) -> LineString:
    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        return LineString(coords)
    return guide_line


def _as_flank_tuple(flank_distances_m: Union[Tuple[float, ...], List[float], float]) -> Tuple[float, ...]:
    if isinstance(flank_distances_m, (int, float)):
        vals = (float(flank_distances_m),)
    else:
        vals = tuple(float(w) for w in flank_distances_m)
    if not vals or any(w <= 0.0 for w in vals):
        raise ValueError(f"flank_distances_m must contain positive distances, got {flank_distances_m}")
    return vals


def compute_unilateral_flank_relief_profile(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    proj_crs: str = "EPSG:3857",
    sample_interval_m: float = 200.0,
    flank_distances_m: Union[Tuple[float, ...], List[float], float] = (350.0, 1000.0),
    smooth_window_m: float = 2000.0,
) -> Dict[str, Any]:
    """
    Computes continuous unilateral (left & right decoupled) valley flank relief C_L(s), C_R(s)
    and valley wall slopes S_{v,L}(s), S_{v,R}(s) along the river guide centerline, smoothed with
    a longitudinal moving median filter of width `smooth_window_m` (default 2,000 m).

    Per Section 3.5:
      p_L(s) = p(s) + W_flank * n_hat(s),  p_R(s) = p(s) - W_flank * n_hat(s)
      C_L(s) = Z(p_L(s)) - Z_cl(s),        C_R(s) = Z(p_R(s)) - Z_cl(s)
      S_{v,k}(s) = arctan(max(0, C_k(s)) / W_flank)  [degrees]
    where n_hat(s) = (-t_y, t_x) points to the river's left flank (downstream orientation).
    """
    guide_line = _normalize_guide_line(guide_line)
    flanks = _as_flank_tuple(flank_distances_m)
    total_len = float(guide_line.length)

    if not GDAL_AVAILABLE or not SHAPELY_AVAILABLE or not dem_path or not os.path.exists(dem_path) or total_len <= 0.0:
        stations = np.array([0.0, max(0.0, total_len)], dtype=float)
        zeros = np.zeros(len(stations), dtype=float)
        coords = np.array(list(guide_line.coords[:2]) if len(guide_line.coords) >= 2 else [(0.0, 0.0), (0.0, 0.0)], dtype=float)
        return {
            "dem_available": False,
            "stations_m": stations,
            "coords_proj": coords,
            "z_cl_m": zeros.copy(),
            "c_left_raw_m": zeros.copy(),
            "c_right_raw_m": zeros.copy(),
            "c_left_m": zeros.copy(),
            "c_right_m": zeros.copy(),
            "s_v_left_raw_deg": zeros.copy(),
            "s_v_right_raw_deg": zeros.copy(),
            "s_v_left_deg": zeros.copy(),
            "s_v_right_deg": zeros.copy(),
            "flank_distances_m": flanks,
            "smooth_window_m": float(smooth_window_m),
            "smooth_window_samples": 1,
        }

    dem_ds = gdal.Open(dem_path, gdal.GA_ReadOnly)
    if dem_ds is None:
        raise RuntimeError(f"Failed to open DEM dataset: {dem_path}")

    try:
        proj_to_dem, _ = get_srs_transformer(proj_crs, dem_ds)
        talweg_win = max(3, int(round(1000.0 / max(sample_interval_m, 1.0))) | 1)
        stations, coords_proj, z_cl = extract_riverbed_profile(
            guide_line=guide_line,
            dem_ds=dem_ds,
            sample_interval_m=sample_interval_m,
            proj_to_dem=proj_to_dem,
            smoothing_window=talweg_win,
        )
        n_pts = len(stations)
        sampler = _CachedDEMSampler(dem_ds)
        is_web_mercator = "3857" in str(proj_crs)

        c_left_raw = np.zeros(n_pts, dtype=float)
        c_right_raw = np.zeros(n_pts, dtype=float)
        s_v_left_raw = np.zeros(n_pts, dtype=float)
        s_v_right_raw = np.zeros(n_pts, dtype=float)

        for i in range(n_pts):
            x, y = float(coords_proj[i, 0]), float(coords_proj[i, 1])
            if n_pts == 1:
                continue
            if i == 0:
                dx = coords_proj[1, 0] - coords_proj[0, 0]
                dy = coords_proj[1, 1] - coords_proj[0, 1]
            elif i == n_pts - 1:
                dx = coords_proj[n_pts - 1, 0] - coords_proj[n_pts - 2, 0]
                dy = coords_proj[n_pts - 1, 1] - coords_proj[n_pts - 2, 1]
            else:
                dx = coords_proj[i + 1, 0] - coords_proj[i - 1, 0]
                dy = coords_proj[i + 1, 1] - coords_proj[i - 1, 1]

            norm = math.hypot(dx, dy)
            if norm < 1e-6:
                continue
            # Downstream unit tangent (tx, ty); left-bank unit normal = (-ty, tx)
            tx, ty = dx / norm, dy / norm
            nx_l, ny_l = -ty, tx
            merc_scale = math.cosh(min(20.0, abs(y) / 6378137.0)) if is_web_mercator else 1.0
            z_river = float(z_cl[i])

            left_c_vals = []
            right_c_vals = []
            left_s_vals = []
            right_s_vals = []

            for w_ground in flanks:
                w_proj = w_ground * merc_scale
                # Left flank sample
                lx = x + w_proj * nx_l
                ly = y + w_proj * ny_l
                dlx, dly = proj_to_dem(lx, ly) if proj_to_dem else (lx, ly)
                z_l = sampler.sample_xy(dlx, dly)
                if math.isfinite(z_l):
                    c_lw = z_l - z_river
                    left_c_vals.append(c_lw)
                    left_s_vals.append(math.degrees(math.atan2(max(0.0, c_lw), w_ground)))

                # Right flank sample (-n_hat)
                rx = x - w_proj * nx_l
                ry = y - w_proj * ny_l
                drx, dry = proj_to_dem(rx, ry) if proj_to_dem else (rx, ry)
                z_r = sampler.sample_xy(drx, dry)
                if math.isfinite(z_r):
                    c_rw = z_r - z_river
                    right_c_vals.append(c_rw)
                    right_s_vals.append(math.degrees(math.atan2(max(0.0, c_rw), w_ground)))

            c_left_raw[i] = max(left_c_vals) if left_c_vals else 0.0
            c_right_raw[i] = max(right_c_vals) if right_c_vals else 0.0
            s_v_left_raw[i] = max(left_s_vals) if left_s_vals else 0.0
            s_v_right_raw[i] = max(right_s_vals) if right_s_vals else 0.0
    finally:
        dem_ds = None

    eff_step = float(np.median(np.diff(stations))) if n_pts > 1 else float(sample_interval_m)
    half_k = max(0, int(math.floor((0.5 * float(smooth_window_m)) / max(eff_step, 1e-6) + 1e-9)))
    win_samples = 2 * half_k + 1
    max_odd = n_pts if (n_pts % 2 == 1) else max(1, n_pts - 1)
    win_samples = max(1, min(max_odd, win_samples))

    if win_samples >= 3:
        c_left = median_filter(c_left_raw, size=win_samples, mode="nearest")
        c_right = median_filter(c_right_raw, size=win_samples, mode="nearest")
        s_v_left = median_filter(s_v_left_raw, size=win_samples, mode="nearest")
        s_v_right = median_filter(s_v_right_raw, size=win_samples, mode="nearest")
    else:
        c_left = c_left_raw.copy()
        c_right = c_right_raw.copy()
        s_v_left = s_v_left_raw.copy()
        s_v_right = s_v_right_raw.copy()

    return {
        "dem_available": True,
        "stations_m": stations,
        "coords_proj": coords_proj,
        "z_cl_m": z_cl,
        "c_left_raw_m": c_left_raw,
        "c_right_raw_m": c_right_raw,
        "c_left_m": c_left,
        "c_right_m": c_right,
        "s_v_left_raw_deg": s_v_left_raw,
        "s_v_right_raw_deg": s_v_right_raw,
        "s_v_left_deg": s_v_left,
        "s_v_right_deg": s_v_right,
        "flank_distances_m": flanks,
        "smooth_window_m": float(smooth_window_m),
        "smooth_window_samples": int(win_samples),
    }


def classify_station_regime(
    c_left_m: float,
    c_right_m: float,
    s_v_left_deg: float,
    s_v_right_deg: float,
    w_active_m: float = 0.0,
) -> Dict[str, Any]:
    """
    Closed 4-Tier Geomorphic Regime Decision Tree (Section 3.5):
      1) Confined_Bedrock_Gorge: min(C_L, C_R) >= 50.0 or min(S_vL, S_vR) >= 15.0
      2) Semi_Confined_Valley:   monoclinal (max >= 50.0 or max_S >= 15.0, min < 50.0)
                                 or moderate bilateral (20.0 <= max < 50.0)
      3) Unconfined_Alluvial_Plain: max(C_L, C_R) < 20.0 (and max_S < 15.0) and W_active < 6000.0
      4) Mega_Braidplain:           max(C_L, C_R) < 20.0 (and max_S < 15.0) and W_active >= 6000.0
    Every input maps deterministically with zero fall-through gaps.
    """
    min_c = min(float(c_left_m), float(c_right_m))
    max_c = max(float(c_left_m), float(c_right_m))
    min_s = min(float(s_v_left_deg), float(s_v_right_deg))
    max_s = max(float(s_v_left_deg), float(s_v_right_deg))
    w_act = float(w_active_m) if math.isfinite(w_active_m) else 0.0

    # Tier 1: Strict bilateral confinement
    if min_c >= 50.0 or min_s >= 15.0:
        return {
            "regime": "Confined_Bedrock_Gorge",
            "is_mountain_gorge": True,
            "w_left_m": 1000.0,
            "w_right_m": 1000.0,
            "corridor_half_width_m": 1000.0,
            "confined_flank": "both",
            "closing_longitudinal_m": 60.0,
            "closing_lateral_m": 20.0,
            "recommended_closing_m": 60.0,
        }

    # Tier 2: Monoclinal one-sided cliff OR moderate bilateral confinement
    if max_c >= 20.0 or max_s >= 15.0:
        left_steep = (c_left_m >= 50.0 or s_v_left_deg >= 15.0)
        right_steep = (c_right_m >= 50.0 or s_v_right_deg >= 15.0)
        if left_steep and not right_steep:
            w_l, w_r, flank = 1000.0, 4500.0, "left"
        elif right_steep and not left_steep:
            w_l, w_r, flank = 4500.0, 1000.0, "right"
        else:
            w_l = 1200.0 if c_left_m >= 35.0 else (2200.0 if c_left_m >= 20.0 else 4500.0)
            w_r = 1200.0 if c_right_m >= 35.0 else (2200.0 if c_right_m >= 20.0 else 4500.0)
            if c_left_m >= 20.0 and c_right_m < 20.0:
                flank = "left"
            elif c_right_m >= 20.0 and c_left_m < 20.0:
                flank = "right"
            else:
                flank = "both_moderate"
        return {
            "regime": "Semi_Confined_Valley",
            "is_mountain_gorge": False,
            "w_left_m": w_l,
            "w_right_m": w_r,
            "corridor_half_width_m": max(w_l, w_r),
            "confined_flank": flank,
            "closing_longitudinal_m": 150.0,
            "closing_lateral_m": 40.0,
            "recommended_closing_m": 200.0,
        }

    # Tier 3 & Tier 4: Unconfined low-relief plains (closed partition on W_active)
    if w_act < 6000.0:
        return {
            "regime": "Unconfined_Alluvial_Plain",
            "is_mountain_gorge": False,
            "w_left_m": 4500.0,
            "w_right_m": 4500.0,
            "corridor_half_width_m": 4500.0,
            "confined_flank": "none",
            "closing_longitudinal_m": 180.0,
            "closing_lateral_m": 40.0,
            "recommended_closing_m": 800.0,
        }

    return {
        "regime": "Mega_Braidplain",
        "is_mountain_gorge": False,
        "w_left_m": 18000.0,
        "w_right_m": 18000.0,
        "corridor_half_width_m": 18000.0,
        "confined_flank": "none",
        "closing_longitudinal_m": 500.0,
        "closing_lateral_m": 120.0,
        "recommended_closing_m": 800.0,
    }


def _resolve_active_belt_widths(
    stations_m: np.ndarray,
    active_belt_width_profile: Optional[Any],
) -> np.ndarray:
    n_pts = len(stations_m)
    if active_belt_width_profile is None:
        return np.zeros(n_pts, dtype=float)
    if isinstance(active_belt_width_profile, (int, float)):
        return np.full(n_pts, float(active_belt_width_profile), dtype=float)
    if callable(active_belt_width_profile):
        return np.array([float(active_belt_width_profile(float(s))) for s in stations_m], dtype=float)
    if isinstance(active_belt_width_profile, dict):
        if not active_belt_width_profile:
            return np.zeros(n_pts, dtype=float)
        ks = np.array(sorted(float(k) for k in active_belt_width_profile.keys()), dtype=float)
        vs = np.array([float(active_belt_width_profile[k]) for k in sorted(active_belt_width_profile.keys())], dtype=float)
        return np.interp(stations_m, ks, vs)
    if (
        isinstance(active_belt_width_profile, tuple)
        and len(active_belt_width_profile) == 2
        and hasattr(active_belt_width_profile[0], "__len__")
        and hasattr(active_belt_width_profile[1], "__len__")
    ):
        ks = np.asarray(active_belt_width_profile[0], dtype=float)
        vs = np.asarray(active_belt_width_profile[1], dtype=float)
        return np.interp(stations_m, ks, vs)
    arr = np.asarray(active_belt_width_profile, dtype=float)
    if len(arr) == n_pts:
        return arr
    if len(arr) >= 2:
        src_s = np.linspace(float(stations_m[0]), float(stations_m[-1]), num=len(arr))
        return np.interp(stations_m, src_s, arr)
    return np.full(n_pts, float(arr[0]) if len(arr) == 1 else 0.0, dtype=float)


def detect_longitudinal_regimes(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    proj_crs: str = "EPSG:3857",
    reach_len_m: float = 50000.0,
    active_belt_width_profile: Optional[Any] = None,
    mode: str = "unilateral",
    sample_interval_m: float = 200.0,
    flank_distances_m: Union[Tuple[float, ...], List[float], float] = (350.0, 1000.0),
    smooth_window_m: float = 2000.0,
) -> List[Dict[str, Any]]:
    """
    Continuous Longitudinal Geomorphic Regime Classifier (Section 3.5).

    In default `mode="unilateral"`, computes decoupled left/right flank relief profiles
    smoothed with a 2,000 m moving median filter and routes every 200 m station through the
    closed 4-tier decision tree (`Confined_Bedrock_Gorge`, `Semi_Confined_Valley`,
    `Unconfined_Alluvial_Plain`, `Mega_Braidplain`), grouping contiguous runs into continuous
    station spans with zero fall-through gaps.

    When `mode="legacy"`, preserves the legacy fixed `reach_len_m` chunking behavior.
    """
    guide_line = _normalize_guide_line(guide_line)
    total_len = float(guide_line.length)
    if total_len <= 0.0:
        return []

    if mode == "legacy":
        reaches = []
        curr_s = 0.0
        while curr_s < total_len:
            s_end = min(total_len, curr_s + reach_len_m)
            sub_guide = substring(guide_line, curr_s, s_end)
            info = detect_valley_confinement(sub_guide, dem_path, proj_crs=proj_crs)
            info["start_station_m"] = curr_s
            info["end_station_m"] = s_end
            reaches.append(info)
            if s_end >= total_len:
                break
            curr_s = s_end
        return reaches

    profile = compute_unilateral_flank_relief_profile(
        guide_line=guide_line,
        dem_path=dem_path,
        proj_crs=proj_crs,
        sample_interval_m=sample_interval_m,
        flank_distances_m=flank_distances_m,
        smooth_window_m=smooth_window_m,
    )
    stations = profile["stations_m"]
    w_active_arr = _resolve_active_belt_widths(stations, active_belt_width_profile)

    if not profile["dem_available"]:
        w_mean = float(np.mean(w_active_arr)) if len(w_active_arr) else 0.0
        cls0 = classify_station_regime(0.0, 0.0, 0.0, 0.0, w_mean)
        cls0.update({
            "mean_relief_m": 0.0,
            "max_relief_m": 0.0,
            "c_left_mean_m": 0.0,
            "c_right_mean_m": 0.0,
            "c_left_max_m": 0.0,
            "c_right_max_m": 0.0,
            "s_v_left_mean_deg": 0.0,
            "s_v_right_mean_deg": 0.0,
            "w_active_mean_m": round(w_mean, 1),
            "start_station_m": 0.0,
            "end_station_m": total_len,
            "n_stations": len(stations),
        })
        return [cls0]

    c_l = profile["c_left_m"]
    c_r = profile["c_right_m"]
    s_vl = profile["s_v_left_deg"]
    s_vr = profile["s_v_right_deg"]

    per_station = [
        classify_station_regime(c_l[i], c_r[i], s_vl[i], s_vr[i], w_active_arr[i])
        for i in range(len(stations))
    ]

    # Group contiguous stations sharing (regime, confined_flank)
    groups: List[Tuple[int, int]] = []
    g_start = 0
    for i in range(1, len(per_station)):
        same_group = (
            per_station[i]["regime"] == per_station[g_start]["regime"]
            and per_station[i]["confined_flank"] == per_station[g_start]["confined_flank"]
        )
        if not same_group:
            groups.append((g_start, i - 1))
            g_start = i
    groups.append((g_start, len(per_station) - 1))

    reaches: List[Dict[str, Any]] = []
    for g_idx, (i0, i1) in enumerate(groups):
        s_start = 0.0 if g_idx == 0 else 0.5 * (float(stations[i0 - 1]) + float(stations[i0]))
        s_end = total_len if g_idx == len(groups) - 1 else 0.5 * (float(stations[i1]) + float(stations[i1 + 1]))

        seg_cl = c_l[i0 : i1 + 1]
        seg_cr = c_r[i0 : i1 + 1]
        seg_svl = s_vl[i0 : i1 + 1]
        seg_svr = s_vr[i0 : i1 + 1]
        seg_w = w_active_arr[i0 : i1 + 1]

        rep_cls = dict(per_station[i0])
        rep_cls["w_left_m"] = round(float(np.median([per_station[k]["w_left_m"] for k in range(i0, i1 + 1)])), 1)
        rep_cls["w_right_m"] = round(float(np.median([per_station[k]["w_right_m"] for k in range(i0, i1 + 1)])), 1)
        rep_cls["corridor_half_width_m"] = max(rep_cls["w_left_m"], rep_cls["w_right_m"])

        mean_bilat = 0.5 * (float(np.mean(seg_cl)) + float(np.mean(seg_cr)))
        max_bilat = max(float(np.max(seg_cl)), float(np.max(seg_cr)))

        rep_cls.update({
            "mean_relief_m": round(mean_bilat, 1),
            "max_relief_m": round(max_bilat, 1),
            "c_left_mean_m": round(float(np.mean(seg_cl)), 1),
            "c_right_mean_m": round(float(np.mean(seg_cr)), 1),
            "c_left_max_m": round(float(np.max(seg_cl)), 1),
            "c_right_max_m": round(float(np.max(seg_cr)), 1),
            "s_v_left_mean_deg": round(float(np.mean(seg_svl)), 2),
            "s_v_right_mean_deg": round(float(np.mean(seg_svr)), 2),
            "w_active_mean_m": round(float(np.mean(seg_w)), 1),
            "start_station_m": float(s_start),
            "end_station_m": float(s_end),
            "n_stations": int(i1 - i0 + 1),
        })
        reaches.append(rep_cls)

    return reaches



def build_topographic_barrier_polygon(
    guide_line: Union[LineString, MultiLineString],
    dem_path: str,
    corridor_bbox_proj: Optional[Union[box, Tuple[float, float, float, float]]] = None,
    proj_crs: str = "EPSG:3857",
    barrier_relief_m: float = 30.0,
    min_barrier_area_m2: float = 2500.0
) -> Optional[Union[Polygon, MultiPolygon]]:
    """
    Constructs a 2D Topographic Barrier Polygon representing impassable terrain (mountain ridges,
    valley walls) where local relative elevation exceeds the riverbed by barrier_relief_m.
    
    Parameters:
    - guide_line: River guide polyline in projected coordinates
    - dem_path: Path to DEM GeoTIFF covering the corridor
    - corridor_bbox_proj: Bounding box in projected coordinates (minx, miny, maxx, maxy)
    - proj_crs: Projected coordinate system (default: EPSG:3857)
    - barrier_relief_m: Height threshold above local riverbed (default: 30.0m)
    - min_barrier_area_m2: Minimum polygon area to retain (filters pixel noise/trees)
    
    Returns:
    - Shapely Polygon or MultiPolygon representing the Topographic Barrier in projected CRS.
    """
    if not GDAL_AVAILABLE or not os.path.exists(dem_path):
        log_msg("GDAL unavailable or DEM path does not exist; skipping topographic barrier.", level="WARNING")
        return None

    if isinstance(guide_line, MultiLineString):
        coords = []
        for part in guide_line.geoms:
            coords.extend(list(part.coords))
        guide_line = LineString(coords)

    if guide_line.length > 80_000.0 and corridor_bbox_proj is None:
        chunk_size_m = 50_000.0
        overlap_m = 5_000.0
        step_m = chunk_size_m - overlap_m
        n_chunks = int(math.ceil(guide_line.length / step_m))
        log_msg(f"Long river corridor ({guide_line.length/1000:.1f} km): Slicing into {n_chunks} chunk(s) of 50 km for scale-invariant barrier generation...")
        barriers = []
        for c_idx in range(n_chunks):
            start_m = c_idx * step_m
            end_m = min(guide_line.length, start_m + chunk_size_m)
            chunk_line = substring(guide_line, start_m, end_m)
            chunk_box = chunk_line.buffer(4000.0).bounds
            b_chunk = build_topographic_barrier_polygon(
                guide_line=chunk_line,
                dem_path=dem_path,
                corridor_bbox_proj=chunk_box,
                proj_crs=proj_crs,
                barrier_relief_m=barrier_relief_m,
                min_barrier_area_m2=min_barrier_area_m2
            )
            if b_chunk is not None and not b_chunk.is_empty:
                barriers.append(b_chunk)
        if not barriers:
            return None
        merged = unary_union(barriers)
        if not merged.is_valid:
            merged = merged.buffer(0)
        log_msg(f"Combined Topographic Barrier across {len(barriers)} mountain/hill chunk(s): Total Area = {merged.area/1e6:.2f} km^2.")
        return merged

    if corridor_bbox_proj is None:
        minx, miny, maxx, maxy = guide_line.buffer(3000.0).bounds
    elif hasattr(corridor_bbox_proj, "bounds"):
        minx, miny, maxx, maxy = corridor_bbox_proj.bounds
    else:
        minx, miny, maxx, maxy = corridor_bbox_proj

    dem_ds = gdal.Open(dem_path)
    gt = dem_ds.GetGeoTransform()
    x_size = dem_ds.RasterXSize
    y_size = dem_ds.RasterYSize

    proj_to_dem, dem_to_proj = get_srs_transformer(proj_crs, dem_ds)

    # 1. Riverbed talweg elevation profile
    stations, coords_proj, z_talweg = extract_riverbed_profile(
        guide_line=guide_line,
        dem_ds=dem_ds,
        sample_interval_m=50.0,
        proj_to_dem=proj_to_dem
    )

    if len(stations) < 2:
        return None

    # 2. Window DEM extraction for bounding box
    if proj_to_dem:
        min_dx, min_dy = proj_to_dem(minx, miny)
        max_dx, max_dy = proj_to_dem(maxx, maxy)
    else:
        min_dx, min_dy = minx, miny
        max_dx, max_dy = maxx, maxy

    w_minx = min(min_dx, max_dx)
    w_maxx = max(min_dx, max_dx)
    w_miny = min(min_dy, max_dy)
    w_maxy = max(min_dy, max_dy)

    px0 = max(0, int((w_minx - gt[0]) / gt[1]))
    px1 = min(x_size, int((w_maxx - gt[0]) / gt[1]) + 1)
    py0 = max(0, int((w_maxy - gt[3]) / gt[5]))
    py1 = min(y_size, int((w_miny - gt[3]) / gt[5]) + 1)

    if px1 <= px0 or py1 <= py0:
        return None

    rb = dem_ds.GetRasterBand(1)
    sub_dem = rb.ReadAsArray(px0, py0, px1 - px0, py1 - py0)
    if sub_dem is None:
        return None

    # Build grid cell coordinate mesh in DEM CRS
    grid_x = gt[0] + (np.arange(px0, px1) + 0.5) * gt[1]
    grid_y = gt[3] + (np.arange(py0, py1) + 0.5) * gt[5]
    mesh_dx, mesh_dy = np.meshgrid(grid_x, grid_y)

    # Transform grid cell coordinates to projected CRS for KDTree distance query
    if dem_to_proj:
        mesh_x, mesh_y = dem_to_proj(mesh_dx, mesh_dy)
    else:
        mesh_x, mesh_y = mesh_dx, mesh_dy

    grid_coords_proj = np.c_[mesh_x.ravel(), mesh_y.ravel()]

    # Query nearest station on guide line via cKDTree
    tree = cKDTree(coords_proj)
    dists, nearest_idx = tree.query(grid_coords_proj)

    z_river_surface = z_talweg[nearest_idx].reshape(sub_dem.shape)
    delta_z = sub_dem - z_river_surface

    # Barrier condition: Delta Z >= barrier_relief_m
    barrier_mask = (delta_z >= barrier_relief_m).astype(np.uint8)

    # In flat alluvial reaches where Delta Z is small everywhere, return None
    if np.sum(barrier_mask) == 0:
        log_msg("Topographic Barrier: All cells within active valley corridor are below barrier relief threshold.")
        return None

    # 3. Vectorize barrier raster to Shapely Polygon via in-memory OGR
    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", px1 - px0, py1 - py0, 1, gdal.GDT_Byte)
    sub_gt = (
        gt[0] + px0 * gt[1],
        gt[1],
        gt[2],
        gt[3] + py0 * gt[5],
        gt[4],
        gt[5]
    )
    mask_ds.SetGeoTransform(sub_gt)
    mask_ds.GetRasterBand(1).WriteArray(barrier_mask)

    mem_ogr = ogr.GetDriverByName("Memory")
    ogr_ds = mem_ogr.CreateDataSource("")
    ogr_lyr = ogr_ds.CreateLayer("barrier", None, ogr.wkbPolygon)
    field_defn = ogr.FieldDefn("val", ogr.OFTInteger)
    ogr_lyr.CreateField(field_defn)

    # Polygonize only barrier cells (value == 1)
    gdal.Polygonize(mask_ds.GetRasterBand(1), mask_ds.GetRasterBand(1), ogr_lyr, 0)

    barrier_geoms = []
    for feat in ogr_lyr:
        geom_ref = feat.GetGeometryRef()
        if geom_ref is not None:
            raw_wkt = geom_ref.ExportToWkt()
            p_dem = wkt.loads(raw_wkt)
            # Reproject to projected metric CRS if needed
            p_proj = transform(dem_to_proj, p_dem) if dem_to_proj else p_dem
            if p_proj.area >= min_barrier_area_m2:
                barrier_geoms.append(p_proj)

    if not barrier_geoms:
        return None

    unified_barrier = unary_union(barrier_geoms)
    if not unified_barrier.is_valid:
        unified_barrier = unified_barrier.buffer(0)

    log_msg(f"Topographic Barrier constructed: Area = {unified_barrier.area / 1e6:.2f} km^2 across {len(barrier_geoms)} components.")
    return unified_barrier
