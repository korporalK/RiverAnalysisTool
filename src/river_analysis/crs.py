# -*- coding: utf-8 -*-
"""
river_analysis.crs
==================

Pure-Python Dynamic UTM Coordinate Transformer, continuous corridor metric CRS
resolver (eliminating Web Mercator sec(phi) distortion), and automated
upstream-to-downstream centerline orientation enforcement (ZERO ArcPy).
"""

from __future__ import annotations

import math
import os
import threading
import warnings
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pyproj
import shapely.ops
from shapely.geometry import GeometryCollection, LineString, MultiLineString, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry


@dataclass(frozen=True)
class CorridorMetricCRS:
    """Resolved continuous metric coordinate reference system for a river corridor."""

    crs: pyproj.CRS
    crs_str: str
    mode: str
    central_utm_epsg: int
    central_lon: float
    central_lat: float
    lon_span_deg: float

    @property
    def epsg(self) -> Optional[int]:
        try:
            code = self.crs.to_epsg()
            return int(code) if code else None
        except Exception:
            return None


def resolve_corridor_metric_crs(
    guide_wgs84: BaseGeometry,
    metric_crs_mode: str = "dynamic_utm",
) -> CorridorMetricCRS:
    """
    Resolve a continuous metric CRS for whole-corridor extraction without Web Mercator
    sec(phi) scale distortion.

    Modes:
      - ``"dynamic_utm"`` / ``"auto"`` (default): uses standard central UTM EPSG
        when longitudinal span <= 6.5 deg, or a continuous corridor-centered Transverse
        Mercator (k=0.9998) for >6.5 deg multi-zone continental corridors.
      - ``"central_utm"``: always uses the central UTM zone EPSG of the corridor midpoint.
      - ``"corridor_tmerc"``: always uses a corridor-centered Transverse Mercator.
      - ``"corridor_omerc"``: Hotine Oblique Mercator aligned with the corridor axis.
      - ``"corridor_albers"`` / ``"equal_area"``: corridor-centered Albers Equal-Area.
      - ``"epsg:3857"`` / ``"web_mercator"``: legacy opt-in (emits distortion warning).
      - Any explicit CRS string accepted by ``pyproj.CRS.from_user_input`` (e.g. ``"EPSG:32645"``).
    """
    if guide_wgs84 is None or guide_wgs84.is_empty:
        raise ValueError("guide_wgs84 must be non-empty to resolve metric CRS.")

    min_lon, min_lat, max_lon, max_lat = [float(v) for v in guide_wgs84.bounds]
    lon_span = max(0.0, max_lon - min_lon)
    mid_pt = (
        guide_wgs84.interpolate(0.5, normalized=True)
        if isinstance(guide_wgs84, (LineString, MultiLineString))
        else guide_wgs84.centroid
    )
    lon_c, lat_c = float(mid_pt.x), float(mid_pt.y)
    _, central_epsg = DynamicUTMTransformer.get_zone_and_epsg(lon_c, lat_c)

    raw_mode = str(metric_crs_mode or "dynamic_utm").strip()
    mode = raw_mode.lower()

    if mode in ("auto", "dynamic_utm", "utm"):
        if lon_span <= 6.5:
            crs = pyproj.CRS.from_epsg(central_epsg)
            return CorridorMetricCRS(
                crs=crs,
                crs_str=f"EPSG:{central_epsg}",
                mode="dynamic_utm",
                central_utm_epsg=central_epsg,
                central_lon=lon_c,
                central_lat=lat_c,
                lon_span_deg=lon_span,
            )
        mode = "corridor_tmerc"

    if mode == "central_utm":
        crs = pyproj.CRS.from_epsg(central_epsg)
        return CorridorMetricCRS(
            crs=crs,
            crs_str=f"EPSG:{central_epsg}",
            mode="central_utm",
            central_utm_epsg=central_epsg,
            central_lon=lon_c,
            central_lat=lat_c,
            lon_span_deg=lon_span,
        )

    if mode == "corridor_tmerc":
        y0 = 0.0 if lat_c >= 0.0 else 10_000_000.0
        proj_str = (
            f"+proj=tmerc +lat_0={lat_c:.6f} +lon_0={lon_c:.6f} "
            f"+k=0.9998 +x_0=500000 +y_0={y0:.1f} +datum=WGS84 +units=m +no_defs"
        )
        crs = pyproj.CRS.from_proj4(proj_str)
        return CorridorMetricCRS(
            crs=crs,
            crs_str=proj_str,
            mode="corridor_tmerc",
            central_utm_epsg=central_epsg,
            central_lon=lon_c,
            central_lat=lat_c,
            lon_span_deg=lon_span,
        )

    if mode == "corridor_omerc":
        coords = list(guide_wgs84.coords) if isinstance(guide_wgs84, LineString) else [(min_lon, min_lat), (max_lon, max_lat)]
        p0, p1 = coords[0], coords[-1]
        geod = pyproj.Geod(ellps="WGS84")
        az12, _, _ = geod.inv(p0[0], p0[1], p1[0], p1[1])
        # Avoid exact 0/90 singularity in Hotine omerc by clamping slightly if needed
        if abs(abs(az12) - 90.0) < 0.1:
            az12 = 89.9 if az12 >= 0 else -89.9
        proj_str = (
            f"+proj=omerc +lat_0={lat_c:.6f} +lonc={lon_c:.6f} "
            f"+alpha={az12:.4f} +gamma={az12:.4f} +k=0.9998 +x_0=0 +y_0=0 "
            f"+datum=WGS84 +units=m +no_defs"
        )
        crs = pyproj.CRS.from_proj4(proj_str)
        return CorridorMetricCRS(
            crs=crs,
            crs_str=proj_str,
            mode="corridor_omerc",
            central_utm_epsg=central_epsg,
            central_lon=lon_c,
            central_lat=lat_c,
            lon_span_deg=lon_span,
        )

    if mode in ("corridor_albers", "albers", "equal_area"):
        lat_span = max(0.5, max_lat - min_lat)
        lat_1 = max(-85.0, min_lat + 0.25 * lat_span)
        lat_2 = min(85.0, max_lat - 0.25 * lat_span)
        if abs(lat_2 - lat_1) < 0.2:
            lat_1 = max(-85.0, lat_c - 0.5)
            lat_2 = min(85.0, lat_c + 0.5)
        proj_str = (
            f"+proj=aea +lat_0={lat_c:.6f} +lon_0={lon_c:.6f} "
            f"+lat_1={lat_1:.6f} +lat_2={lat_2:.6f} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
        )
        crs = pyproj.CRS.from_proj4(proj_str)
        return CorridorMetricCRS(
            crs=crs,
            crs_str=proj_str,
            mode="corridor_albers",
            central_utm_epsg=central_epsg,
            central_lon=lon_c,
            central_lat=lat_c,
            lon_span_deg=lon_span,
        )

    if mode in ("epsg:3857", "3857", "web_mercator"):
        warnings.warn(
            "Using legacy EPSG:3857 Web Mercator introduces sec(phi) length and sec^2(phi) area inflation. "
            "Use metric_crs_mode='dynamic_utm' for distortion-free corridor geometry.",
            UserWarning,
            stacklevel=2,
        )
        crs = pyproj.CRS.from_epsg(3857)
        return CorridorMetricCRS(
            crs=crs,
            crs_str="EPSG:3857",
            mode="epsg:3857",
            central_utm_epsg=central_epsg,
            central_lon=lon_c,
            central_lat=lat_c,
            lon_span_deg=lon_span,
        )

    crs = pyproj.CRS.from_user_input(raw_mode)
    if not crs.is_projected:
        raise ValueError(f"metric_crs_mode={raw_mode!r} resolved to non-projected CRS; expected projected metric CRS.")
    epsg = crs.to_epsg()
    return CorridorMetricCRS(
        crs=crs,
        crs_str=f"EPSG:{epsg}" if epsg else raw_mode,
        mode=raw_mode,
        central_utm_epsg=central_epsg,
        central_lon=lon_c,
        central_lat=lat_c,
        lon_span_deg=lon_span,
    )


def compute_polygon_utm_area_m2(
    geom: BaseGeometry,
    from_crs: Union[str, pyproj.CRS] = "EPSG:4326",
) -> float:
    """
    Computes true metric polygon area in m^2 by projecting each polygon component
    into its local UTM zone at its centroid via `DynamicUTMTransformer`.
    """
    if geom is None or geom.is_empty:
        return 0.0
    utm = DynamicUTMTransformer(str(from_crs) if not isinstance(from_crs, pyproj.CRS) else from_crs.to_wkt())
    to_wgs = utm._to_wgs84

    def _iter_polys(g: BaseGeometry) -> List[Polygon]:
        if g.is_empty:
            return []
        if isinstance(g, Polygon):
            return [g]
        if isinstance(g, (MultiPolygon, GeometryCollection)):
            out: List[Polygon] = []
            for sub in g.geoms:
                out.extend(_iter_polys(sub))
            return out
        return []

    total_m2 = 0.0
    for pg in _iter_polys(geom):
        c = pg.centroid
        lon_c, lat_c = to_wgs(c.x, c.y) if to_wgs is not None else (c.x, c.y)
        pg_utm = utm.project_geometry_to_local_utm(pg, float(lon_c), float(lat_c))
        total_m2 += float(pg_utm.area)
    return total_m2


@lru_cache(maxsize=64)
def _get_scale_factor_objects(crs_wkt: str) -> Tuple[pyproj.Proj, pyproj.Transformer]:
    """Cache ``(pyproj.Proj, to_wgs84 Transformer)`` keyed by CRS WKT."""
    crs_obj = pyproj.CRS.from_wkt(crs_wkt)
    proj = pyproj.Proj(crs_obj)
    to_wgs = pyproj.Transformer.from_crs(crs_obj, pyproj.CRS("EPSG:4326"), always_xy=True)
    return proj, to_wgs


def compute_local_scale_factors(
    geoms: Sequence[Optional[BaseGeometry]],
    crs: Optional[Union[int, str, pyproj.CRS]],
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Compute per-geometry local projection distortion factors ``(linear_k, areal_k)``
    at each geometry centroid using ``pyproj.Proj(crs).get_factors(lon, lat)``.

    For projected CRSs, ``linear_k = sqrt(meridional_scale * parallel_scale)``
    and ``areal_k = areal_scale`` so raw projected lengths/widths should be divided
    by ``linear_k`` and raw projected areas divided by ``areal_k`` to recover true
    ellipsoidal metric values. Returns arrays of ``1.0`` when the CRS is geographic,
    missing, unsupported, or yields non-finite factors.
    """
    n = len(geoms)
    linear_k = np.ones(n, dtype=np.float64)
    areal_k = np.ones(n, dtype=np.float64)
    if n == 0 or crs is None:
        return linear_k, areal_k

    try:
        crs_obj = crs if isinstance(crs, pyproj.CRS) else pyproj.CRS.from_user_input(crs)
    except Exception:
        return linear_k, areal_k

    if not crs_obj.is_projected:
        return linear_k, areal_k

    try:
        proj, to_wgs = _get_scale_factor_objects(crs_obj.to_wkt())
    except Exception:
        return linear_k, areal_k

    xs = np.full(n, np.nan, dtype=np.float64)
    ys = np.full(n, np.nan, dtype=np.float64)
    valid = np.zeros(n, dtype=bool)
    for i, g in enumerate(geoms):
        if g is None or g.is_empty:
            continue
        try:
            c = g.centroid
            cx, cy = float(c.x), float(c.y)
            if math.isfinite(cx) and math.isfinite(cy):
                xs[i] = cx
                ys[i] = cy
                valid[i] = True
        except Exception:
            continue

    if not np.any(valid):
        return linear_k, areal_k

    try:
        xv = xs[valid]
        yv = ys[valid]
        if xv.size == 1:
            lon0, lat0 = to_wgs.transform(float(xv[0]), float(yv[0]))
            lons_arr = np.array([lon0], dtype=np.float64)
            lats_arr = np.array([lat0], dtype=np.float64)
        else:
            lons, lats = to_wgs.transform(xv.tolist(), yv.tolist())
            lons_arr = np.asarray(lons, dtype=np.float64)
            lats_arr = np.asarray(lats, dtype=np.float64)
        fin_ll = np.isfinite(lons_arr) & np.isfinite(lats_arr)
        valid_idx = np.flatnonzero(valid)
        if np.any(fin_ll):
            sub_idx = valid_idx[fin_ll]
            ll_lon = lons_arr[fin_ll]
            ll_lat = lats_arr[fin_ll]
            if ll_lon.size == 1:
                factors = proj.get_factors(float(ll_lon[0]), float(ll_lat[0]))
            else:
                factors = proj.get_factors(ll_lon.tolist(), ll_lat.tolist())
            mer = np.atleast_1d(np.asarray(factors.meridional_scale, dtype=np.float64))
            par = np.atleast_1d(np.asarray(factors.parallel_scale, dtype=np.float64))
            ar = np.atleast_1d(np.asarray(factors.areal_scale, dtype=np.float64))
            prod = mer * par
            lk = np.where(np.isfinite(prod) & (prod > 1e-6), np.sqrt(np.maximum(prod, 1e-12)), 1.0)
            ak = np.where(np.isfinite(ar) & (ar > 1e-6), ar, 1.0)
            linear_k[sub_idx] = lk
            areal_k[sub_idx] = ak
    except Exception:
        return np.ones(n, dtype=np.float64), np.ones(n, dtype=np.float64)

    return linear_k, areal_k


class DynamicUTMTransformer:
    """
    Thread-safe forward and inverse coordinate transformer between a source CRS
    (default EPSG:4326) and dynamic local UTM zones.
    """

    def __init__(self, from_crs: Union[str, pyproj.CRS] = "EPSG:4326"):
        self.from_crs = from_crs if isinstance(from_crs, pyproj.CRS) else pyproj.CRS(from_crs)
        self.from_crs_str = str(from_crs)
        self._forward_cache: Dict[int, Callable[..., Tuple[float, float]]] = {}
        self._inverse_cache: Dict[int, Callable[..., Tuple[float, float]]] = {}
        self._lock = threading.Lock()

        wgs84 = pyproj.CRS("EPSG:4326")
        if self.from_crs == wgs84:
            self._to_wgs84: Optional[Callable[..., Tuple[float, float]]] = None
        else:
            self._to_wgs84 = pyproj.Transformer.from_crs(
                self.from_crs, wgs84, always_xy=True
            ).transform

    @staticmethod
    def get_zone_and_epsg(lon: float, lat: float) -> Tuple[int, int]:
        """Calculates UTM zone number (1-60) and EPSG code for any WGS84 coordinate."""
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise ValueError(f"Non-finite coordinates passed to get_zone_and_epsg: ({lon}, {lat})")
        zone = int(math.floor((lon + 180.0) / 6.0)) + 1
        zone = max(1, min(60, zone))
        base = 32600 if lat >= 0.0 else 32700
        return zone, base + zone

    def get_forward_transform(
        self, lon: float, lat: float
    ) -> Callable[..., Tuple[float, float]]:
        """Returns pyproj transformation function from `self.from_crs` to local UTM."""
        _, epsg = self.get_zone_and_epsg(lon, lat)
        tf = self._forward_cache.get(epsg)
        if tf is None:
            with self._lock:
                tf = self._forward_cache.get(epsg)
                if tf is None:
                    to_crs = pyproj.CRS(f"EPSG:{epsg}")
                    tf = pyproj.Transformer.from_crs(
                        self.from_crs, to_crs, always_xy=True
                    ).transform
                    self._forward_cache[epsg] = tf
        return tf

    def get_inverse_transform(
        self, lon: float, lat: float
    ) -> Callable[..., Tuple[float, float]]:
        """Returns pyproj transformation function from local UTM back to `self.from_crs`."""
        _, epsg = self.get_zone_and_epsg(lon, lat)
        tf = self._inverse_cache.get(epsg)
        if tf is None:
            with self._lock:
                tf = self._inverse_cache.get(epsg)
                if tf is None:
                    utm_crs = pyproj.CRS(f"EPSG:{epsg}")
                    tf = pyproj.Transformer.from_crs(
                        utm_crs, self.from_crs, always_xy=True
                    ).transform
                    self._inverse_cache[epsg] = tf
        return tf

    def project_geometry_to_local_utm(
        self, geom: BaseGeometry, ref_lon: float, ref_lat: float
    ) -> BaseGeometry:
        """Projects a Shapely geometry from `self.from_crs` into local UTM of `(ref_lon, ref_lat)`."""
        tf = self.get_forward_transform(ref_lon, ref_lat)
        return shapely.ops.transform(tf, geom)

    def project_geometry_from_local_utm(
        self, geom: BaseGeometry, ref_lon: float, ref_lat: float
    ) -> BaseGeometry:
        """Projects a Shapely geometry from local UTM back to `self.from_crs`."""
        tf = self.get_inverse_transform(ref_lon, ref_lat)
        return shapely.ops.transform(tf, geom)

    def compute_polyline_utm_length_m(
        self, line_coords: Sequence[Tuple[float, ...]]
    ) -> float:
        """
        Calculates exact segmented UTM length in meters by projecting each segment
        into the local UTM zone of its midpoint.
        """
        if len(line_coords) < 2:
            return 0.0
        total_m = 0.0
        for i in range(len(line_coords) - 1):
            p1, p2 = line_coords[i], line_coords[i + 1]
            mx = 0.5 * (p1[0] + p2[0])
            my = 0.5 * (p1[1] + p2[1])
            if self._to_wgs84 is not None:
                mid_lon, mid_lat = self._to_wgs84(mx, my)
            else:
                mid_lon, mid_lat = mx, my
            tf = self.get_forward_transform(mid_lon, mid_lat)
            x1, y1 = tf(p1[0], p1[1])
            x2, y2 = tf(p2[0], p2[1])
            total_m += math.hypot(x2 - x1, y2 - y1)
        return total_m


def _sample_dem_elevations(
    dem_vrt_path: str, sample_coords_wgs84: List[Tuple[float, float]]
) -> List[float]:
    """Samples elevation values at WGS84 (lon, lat) coordinates from a DEM raster/VRT."""
    from osgeo import gdal

    gdal.UseExceptions()
    ds = gdal.Open(dem_vrt_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Could not open DEM raster/VRT: {dem_vrt_path}")
    try:
        gt = ds.GetGeoTransform()
        det = gt[1] * gt[5] - gt[2] * gt[4]
        if abs(det) < 1e-18:
            raise ValueError(f"Singular GeoTransform in DEM: {gt}")

        coords = sample_coords_wgs84
        proj_wkt = ds.GetProjection()
        if proj_wkt:
            dem_crs = pyproj.CRS.from_wkt(proj_wkt)
            wgs84 = pyproj.CRS("EPSG:4326")
            if dem_crs != wgs84:
                tf = pyproj.Transformer.from_crs(wgs84, dem_crs, always_xy=True).transform
                coords = [tf(lon, lat) for lon, lat in sample_coords_wgs84]

        band = ds.GetRasterBand(1)
        nodata = band.GetNoDataValue()
        xsize, ysize = ds.RasterXSize, ds.RasterYSize

        elevations: List[float] = []
        for x, y in coords:
            dx = x - gt[0]
            dy = y - gt[3]
            px = int(math.floor((gt[5] * dx - gt[2] * dy) / det))
            py = int(math.floor((-gt[4] * dx + gt[1] * dy) / det))
            if 0 <= px < xsize and 0 <= py < ysize:
                arr = band.ReadAsArray(px, py, 1, 1)
                if arr is None:
                    elevations.append(float("nan"))
                    continue
                z = float(arr[0, 0])
                if nodata is not None and z == float(nodata):
                    z = float("nan")
                elevations.append(z)
            else:
                elevations.append(float("nan"))
        return elevations
    finally:
        ds = None


def enforce_upstream_to_downstream(
    coords_wgs84: Sequence[Tuple[float, float]],
    dem_vrt_path: Optional[str] = None,
    expected_flow_vector: Optional[Sequence[float]] = None,
    expected_flow_direction_deg: Optional[float] = None,
    num_samples: int = 50,
) -> List[Tuple[float, float]]:
    """
    Enforces that polyline coordinates run strictly from upstream to downstream
    using multi-station DEM hydraulic slope regression with vector-projection fallback.
    """
    coords_list = [(float(c[0]), float(c[1])) for c in coords_wgs84]
    if len(coords_list) < 2:
        return coords_list

    if dem_vrt_path and os.path.exists(dem_vrt_path):
        try:
            line = LineString(coords_list)
            total_len = line.length
            if total_len > 0.0:
                sample_distances = np.linspace(0.0, total_len, num=max(10, int(num_samples)))
                sample_points = [line.interpolate(float(d)) for d in sample_distances]
                sample_coords = [(float(pt.x), float(pt.y)) for pt in sample_points]
                elevations = _sample_dem_elevations(dem_vrt_path, sample_coords)

                valid_pairs = [
                    (float(s_dist), float(z))
                    for s_dist, z in zip(sample_distances, elevations)
                    if np.isfinite(z) and z > -100.0 and z != -9999.0
                ]

                if len(valid_pairs) >= 8:
                    s_arr = np.array([p[0] for p in valid_pairs], dtype=np.float64)
                    z_arr = np.array([p[1] for p in valid_pairs], dtype=np.float64)
                    span_ratio = float(s_arr[-1] - s_arr[0]) / total_len
                    if span_ratio >= 0.3:
                        cov = np.cov(s_arr, z_arr)
                        var_s = float(cov[0, 0])
                        if var_s > 1e-12:
                            slope_m = float(cov[0, 1]) / var_s
                            delta_z_trend = slope_m * float(s_arr[-1] - s_arr[0])
                            if delta_z_trend > 5.0:
                                return coords_list[::-1]
                            if delta_z_trend < -5.0:
                                return coords_list
        except Exception:
            pass

    p_start = coords_list[0]
    p_end = coords_list[-1]
    dx = p_end[0] - p_start[0]
    dy = p_end[1] - p_start[1]
    norm = math.hypot(dx, dy)

    if norm > 1e-9:
        u_actual = (dx / norm, dy / norm)
        target_u: Optional[Tuple[float, float]] = None

        if expected_flow_vector is not None and len(expected_flow_vector) == 2:
            vx, vy = float(expected_flow_vector[0]), float(expected_flow_vector[1])
            t_norm = math.hypot(vx, vy)
            if t_norm > 1e-9:
                target_u = (vx / t_norm, vy / t_norm)
        elif expected_flow_direction_deg is not None:
            rad = math.radians(float(expected_flow_direction_deg))
            target_u = (math.sin(rad), math.cos(rad))

        if target_u is not None:
            dot_product = u_actual[0] * target_u[0] + u_actual[1] * target_u[1]
            if dot_product < 0.0:
                return coords_list[::-1]

    return coords_list
