# -*- coding: utf-8 -*-
"""
river_analysis.datum
====================

Stage 0: Pure-Python Static River Datum Builder (`build_static_datum`) using
ESA WorldCover v200 Dijkstra hydrographic routing, Copernicus GLO-30 DEM
upstream-to-downstream orientation enforcement, 500 m station generation,
and corridor tile planning (ZERO ArcPy).
"""

from __future__ import annotations

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pyproj
from osgeo import gdal, ogr
from scipy import ndimage, sparse
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, shape

from river_analysis._terrain import (
    download_copernicus_tile,
    get_copernicus_tile_id,
    get_tiles_along_polyline,
)
from river_analysis.config import RiverConfig, load_river_config
from river_analysis.crs import DynamicUTMTransformer, enforce_upstream_to_downstream

gdal.UseExceptions()
ogr.UseExceptions()


def _configure_gdal_vsicurl() -> None:
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
    gdal.SetConfigOption("GDAL_HTTP_MULTIPLEX", "YES")
    gdal.SetConfigOption("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
    gdal.SetConfigOption("VSI_CACHE", "TRUE")
    gdal.SetConfigOption("VSI_CACHE_SIZE", "67108864")


@dataclass(frozen=True)
class RiverDatumSpec:
    """Declarative specification for automated Stage 0 static river datum generation."""

    river_id: str
    river_name: str
    start_lonlat: Tuple[float, float]
    end_lonlat: Tuple[float, float]
    bounds_wgs84: Tuple[float, float, float, float]
    waypoints_lonlat: List[Tuple[float, float]]
    expected_flow_vector: Tuple[float, float]
    expected_flow_direction_deg: float
    corridor_radius_deg: float = 0.22
    avoid_boxes_wgs84: List[Tuple[float, float, float, float]] = field(default_factory=list)
    centerline_out_rel: str = ""
    stations_out_rel: str = ""
    dem_vrt_rel: str = ""
    neg_ctrl_out_rel: str = ""
    config_yaml_rel: str = ""
    closing_iterations: int = 4
    dry_land_cost: float = 150.0
    belt_cost_scale: float = 2.5


RIVER_SPECS: Dict[str, RiverDatumSpec] = {
    "brahmaputra_jamuna": RiverDatumSpec(
        river_id="brahmaputra_jamuna",
        river_name="Brahmaputra-Jamuna River",
        start_lonlat=(95.3500, 28.0500),
        end_lonlat=(89.7500, 23.8200),
        bounds_wgs84=(89.40, 23.60, 95.70, 28.30),
        waypoints_lonlat=[
            (95.35, 28.05), (95.22, 27.82), (94.90, 27.48), (94.60, 27.22),
            (94.45, 26.99), (94.35, 26.91), (94.20, 26.87), (93.98, 26.85),
            (93.55, 26.72), (92.80, 26.61), (92.15, 26.47), (91.67, 26.18),
            (91.15, 26.15), (90.62, 26.18), (89.99, 26.01), (89.79, 25.55),
            (89.68, 25.15), (89.71, 24.45), (89.76, 24.08), (89.75, 23.82),
        ],
        expected_flow_vector=(-0.7071, -0.7071),
        expected_flow_direction_deg=225.0,
        corridor_radius_deg=0.18,
        avoid_boxes_wgs84=[
            (93.95, 26.94, 94.32, 27.32),
            (94.32, 27.04, 94.48, 27.32),
            (95.55, 27.70, 96.10, 28.40),
            (89.20, 25.20, 89.62, 26.20),
            (89.82, 23.40, 90.40, 23.85),
        ],
        centerline_out_rel="rivers/brahmaputra_jamuna/centerline/brahmaputra_centerline_wgs84.geojson",
        stations_out_rel="rivers/brahmaputra_jamuna/centerline/brahmaputra_stations_500m.geojson",
        dem_vrt_rel="DEM_Cache/brahmaputra_dem_mosaic.vrt",
        neg_ctrl_out_rel="rivers/brahmaputra_jamuna/negative_control_masks.geojson",
        config_yaml_rel="rivers/brahmaputra_jamuna/config.yaml",
    ),
    "yangtze": RiverDatumSpec(
        river_id="yangtze",
        river_name="Middle-Lower Yangtze River",
        start_lonlat=(111.0030, 30.8230),
        end_lonlat=(119.5062, 32.2286),
        bounds_wgs84=(110.80, 29.10, 119.85, 32.55),
        waypoints_lonlat=[
            (111.003, 30.823), (111.278, 30.720), (111.500, 30.310), (112.230, 30.300),
            (112.400, 29.730), (112.900, 29.820), (113.130, 29.430), (113.750, 29.960),
            (114.080, 30.110), (113.900, 30.200), (114.304, 30.589), (114.567, 30.595),
            (114.834, 30.439), (115.200, 30.220), (116.000, 29.740), (116.220, 29.750),
            (117.050, 30.500), (117.780, 30.920), (118.350, 31.340), (118.730, 32.080),
            (119.5062, 32.2286),
        ],
        expected_flow_vector=(0.9781, 0.2079),
        expected_flow_direction_deg=78.0,
        corridor_radius_deg=0.09,
        avoid_boxes_wgs84=[
            (111.95, 28.70, 113.12, 29.36),
            (115.85, 28.80, 116.70, 29.62),
            (113.20, 29.86, 113.55, 30.12),
            (116.25, 29.940, 116.540, 30.18),
            (114.28, 30.12, 114.77, 30.48),
        ],
        centerline_out_rel="rivers/yangtze/centerline/yangtze_centerline_wgs84.geojson",
        stations_out_rel="rivers/yangtze/centerline/yangtze_stations_500m.geojson",
        dem_vrt_rel="DEM_Cache/yangtze_dem_mosaic.vrt",
        neg_ctrl_out_rel="rivers/yangtze/negative_control_masks.geojson",
        config_yaml_rel="rivers/yangtze/config.yaml",
        closing_iterations=1,
        dry_land_cost=2000.0,
        belt_cost_scale=80.0,
    ),
    "ucayali": RiverDatumSpec(
        river_id="ucayali",
        river_name="Ucayali-Upper Amazon River",
        start_lonlat=(-73.7580, -10.7000),
        end_lonlat=(-73.1700, -3.7200),
        bounds_wgs84=(-75.60, -10.90, -72.90, -3.50),
        waypoints_lonlat=[
            (-73.758, -10.700), (-73.920, -10.120), (-74.120, -9.550), (-74.450, -8.850),
            (-74.520, -8.380), (-74.750, -7.950), (-75.010, -7.340), (-75.150, -6.920),
            (-74.980, -6.420), (-74.700, -5.850), (-73.850, -5.050), (-73.470, -4.450),
            (-73.250, -4.000), (-73.170, -3.720),
        ],
        expected_flow_vector=(0.0872, 0.9962),
        expected_flow_direction_deg=5.0,
        corridor_radius_deg=0.25,
        avoid_boxes_wgs84=[
            (-75.30, -4.75, -73.68, -4.25),
            (-75.20, -9.25, -74.68, -8.72),
        ],
        centerline_out_rel="rivers/ucayali/centerline/ucayali_centerline_wgs84.geojson",
        stations_out_rel="rivers/ucayali/centerline/ucayali_stations_500m.geojson",
        dem_vrt_rel="DEM_Cache/ucayali_dem_mosaic.vrt",
        neg_ctrl_out_rel="rivers/ucayali/negative_control_masks.geojson",
        config_yaml_rel="rivers/ucayali/config.yaml",
    ),
}


def load_centerline_coords_wgs84(centerline_path: str) -> List[Tuple[float, float]]:
    if not os.path.exists(centerline_path):
        raise FileNotFoundError(f"Centerline GeoJSON not found: {centerline_path}")
    with open(centerline_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    features = gj.get("features", [])
    if not features:
        raise ValueError(f"Centerline GeoJSON contains no features: {centerline_path}")
    geom = features[0].get("geometry", {})
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "LineString":
        pts = [(float(c[0]), float(c[1])) for c in coords]
    elif gtype == "MultiLineString":
        pts = [(float(c[0]), float(c[1])) for part in coords for c in part]
    else:
        raise ValueError(f"Unsupported centerline geometry type {gtype!r} in {centerline_path}")
    if len(pts) < 2:
        raise ValueError(f"Centerline has < 2 vertices: {centerline_path}")
    return pts


def _slice_centerline_by_distance(
    coords: Sequence[Tuple[float, float]],
    cum_dists_m: Sequence[float],
    s_start_m: float,
    s_end_m: float,
) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for i in range(len(coords) - 1):
        d0, d1 = cum_dists_m[i], cum_dists_m[i + 1]
        if d1 < s_start_m - 1e-6 or d0 > s_end_m + 1e-6:
            continue
        seg_len = d1 - d0
        p0, p1 = coords[i], coords[i + 1]
        if not out:
            if seg_len > 1e-9 and s_start_m > d0:
                t0 = max(0.0, min(1.0, (s_start_m - d0) / seg_len))
                out.append((p0[0] + t0 * (p1[0] - p0[0]), p0[1] + t0 * (p1[1] - p0[1])))
            else:
                out.append(p0)
        if d1 <= s_end_m + 1e-6:
            if out[-1] != p1:
                out.append(p1)
        else:
            if seg_len > 1e-9:
                t1 = max(0.0, min(1.0, (s_end_m - d0) / seg_len))
                pt_end = (p0[0] + t1 * (p1[0] - p0[0]), p0[1] + t1 * (p1[1] - p0[1]))
                if out[-1] != pt_end:
                    out.append(pt_end)
            break
    if len(out) < 2 and len(coords) >= 2:
        out = [coords[-2], coords[-1]]
    return out


def generate_corridor_tiles(
    cfg: RiverConfig,
    tile_length_km: float = 120.0,
    overlap_km: float = 10.0,
    buffer_margin_m: float = 2000.0,
    corridor_buffer_km: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Partitions a river's oriented WGS84 centerline into overlapping corridor tiles."""
    if tile_length_km <= 0.0:
        raise ValueError(f"tile_length_km must be > 0, got {tile_length_km}")
    if overlap_km < 0.0 or overlap_km >= tile_length_km:
        raise ValueError(f"overlap_km ({overlap_km}) must satisfy 0 <= overlap_km < tile_length_km ({tile_length_km})")

    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    coords = load_centerline_coords_wgs84(cl_path)

    utm_tf = DynamicUTMTransformer("EPSG:4326")
    cum_utm_m: List[float] = [0.0]
    for i in range(len(coords) - 1):
        p1, p2 = coords[i], coords[i + 1]
        tf = utm_tf.get_forward_transform(0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]))
        x1, y1 = tf(p1[0], p1[1])
        x2, y2 = tf(p2[0], p2[1])
        cum_utm_m.append(cum_utm_m[-1] + math.hypot(x2 - x1, y2 - y1))

    total_m = cum_utm_m[-1]
    tile_len_m = tile_length_km * 1000.0
    step_m = (tile_length_km - overlap_km) * 1000.0

    intervals: List[Tuple[float, float]] = []
    s0 = 0.0
    while s0 < total_m - 1e-6:
        s1 = min(total_m, s0 + tile_len_m)
        intervals.append((s0, s1))
        if s1 >= total_m - 1e-6:
            break
        s0 += step_m

    tiles: List[Dict[str, Any]] = []
    for idx, (s_start, s_end) in enumerate(intervals, start=1):
        sub_coords = _slice_centerline_by_distance(coords, cum_utm_m, s_start, s_end)
        mid_pt = sub_coords[len(sub_coords) // 2]

        if corridor_buffer_km is not None:
            half_width_m = float(corridor_buffer_km) * 1000.0
        else:
            overlapping_regimes = [
                r for r in cfg.geomorphic_regimes if r.station_end_m > s_start and r.station_start_m < s_end
            ]
            if not overlapping_regimes:
                overlapping_regimes = [cfg.get_regime_at_station(0.5 * (s_start + s_end))]
            half_width_m = max(r.corridor_half_width_m for r in overlapping_regimes) + buffer_margin_m

        sub_line_utm = utm_tf.project_geometry_to_local_utm(LineString(sub_coords), mid_pt[0], mid_pt[1])
        env_wgs84 = utm_tf.project_geometry_from_local_utm(sub_line_utm.buffer(half_width_m).envelope, mid_pt[0], mid_pt[1])
        min_lon, min_lat, max_lon, max_lat = env_wgs84.bounds
        _, epsg = DynamicUTMTransformer.get_zone_and_epsg(0.5 * (min_lon + max_lon), 0.5 * (min_lat + max_lat))
        label = f"tile_{idx:02d}_stn{int(round(s_start / 1000.0)):04d}_{int(round(s_end / 1000.0)):04d}"

        tiles.append(
            {
                "label": label,
                "bbox": [round(min_lon, 5), round(min_lat, 5), round(max_lon, 5), round(max_lat, 5)],
                "crs": f"EPSG:{epsg}",
                "station_start_km": round(s_start / 1000.0, 2),
                "station_end_km": round(s_end / 1000.0, 2),
                "half_width_m": round(half_width_m, 1),
                "corridor_coords_wgs84": [[round(c[0], 6), round(c[1], 6)] for c in sub_coords],
            }
        )
    return tiles


def _worldcover_tile_ids(bounds_wgs84: Tuple[float, float, float, float]) -> List[str]:
    min_lon, min_lat, max_lon, max_lat = bounds_wgs84
    lat0 = int(math.floor(min_lat / 3.0) * 3)
    lat1 = int(math.floor((max_lat - 1e-6) / 3.0) * 3)
    lon0 = int(math.floor(min_lon / 3.0) * 3)
    lon1 = int(math.floor((max_lon - 1e-6) / 3.0) * 3)
    ids: List[str] = []
    for lat in range(lat0, lat1 + 1, 3):
        for lon in range(lon0, lon1 + 1, 3):
            ns = "N" if lat >= 0 else "S"
            ew = "E" if lon >= 0 else "W"
            ids.append(f"{ns}{abs(lat):02d}{ew}{abs(lon):03d}")
    return sorted(ids)


def ensure_worldcover_water_mosaic(
    bounds_wgs84: Tuple[float, float, float, float],
    out_tif_path: str,
    res_deg: float = 0.001,
) -> str:
    """Ensures a cached 100 m ESA WorldCover 2021 GeoTIFF covering `bounds_wgs84`."""
    if os.path.exists(out_tif_path) and os.path.getsize(out_tif_path) > 100_000:
        return out_tif_path
    _configure_gdal_vsicurl()
    os.makedirs(os.path.dirname(os.path.abspath(out_tif_path)), exist_ok=True)
    tile_ids = _worldcover_tile_ids(bounds_wgs84)
    urls = [
        f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tid}_Map.tif"
        for tid in tile_ids
    ]
    vrt = gdal.BuildVRT("", urls)
    ds = gdal.Warp(
        out_tif_path,
        vrt,
        dstSRS="EPSG:4326",
        outputBounds=bounds_wgs84,
        xRes=res_deg,
        yRes=res_deg,
        resampleAlg="mode",
        creationOptions=["COMPRESS=LZW"],
    )
    if ds is None:
        raise RuntimeError(f"Failed to build WorldCover mosaic at {out_tif_path}")
    ds = None
    vrt = None
    return out_tif_path


def ensure_corridor_dem_vrt(
    guide_line_wgs84: LineString,
    dem_vrt_path: str,
    cache_dir: str,
    mirror_vrt_paths: Optional[Sequence[str]] = None,
    buffer_deg: float = 0.25,
    max_workers: int = 6,
) -> Tuple[str, List[str]]:
    """Downloads 1x1 deg Copernicus GLO-30 DEM tiles along `guide_line_wgs84` and builds VRT."""
    os.makedirs(cache_dir, exist_ok=True)
    tile_coords = get_tiles_along_polyline(guide_line_wgs84, buffer_deg=buffer_deg)
    tile_specs = [(lat, lon, *get_copernicus_tile_id(lat, lon)) for lat, lon in tile_coords]

    def _fetch_one(spec: Tuple[float, float, str, str]) -> str:
        import time

        _, _, tid, url = spec
        for attempt in range(1, 5):
            p = download_copernicus_tile(tid, url, cache_dir, timeout_sec=120)
            if p and os.path.exists(p) and os.path.getsize(p) > 1024 * 1024:
                return os.path.abspath(p)
            time.sleep(2.0 * attempt)
        raise RuntimeError(f"Failed to download Copernicus GLO-30 tile: {tid}")

    local_tiles: List[str] = []
    with ThreadPoolExecutor(max_workers=min(3, max_workers)) as pool:
        futs = [pool.submit(_fetch_one, s) for s in tile_specs]
        for fut in as_completed(futs):
            local_tiles.append(fut.result())

    local_tiles = sorted(set(local_tiles))
    os.makedirs(os.path.dirname(os.path.abspath(dem_vrt_path)), exist_ok=True)
    ds = gdal.BuildVRT(dem_vrt_path, local_tiles)
    if ds is None:
        raise RuntimeError(f"gdal.BuildVRT failed for {dem_vrt_path}")
    ds = None

    if mirror_vrt_paths:
        for mvrt in mirror_vrt_paths:
            os.makedirs(os.path.dirname(os.path.abspath(mvrt)), exist_ok=True)
            mds = gdal.BuildVRT(mvrt, local_tiles)
            if mds is None:
                raise RuntimeError(f"gdal.BuildVRT failed for mirrored VRT {mvrt}")
            mds = None
    return dem_vrt_path, local_tiles


def _make_simple_and_smooth(
    coords: Sequence[Tuple[float, float]],
    step_m: float = 300.0,
    smooth_sigma_steps: float = 4.0,
) -> List[Tuple[float, float]]:
    utm = DynamicUTMTransformer("EPSG:4326")

    def _resample_utm(pts: Sequence[Tuple[float, float]], spacing_m: float) -> List[Tuple[float, float]]:
        if len(pts) < 2:
            return list(pts)
        cum = [0.0]
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            tf = utm.get_forward_transform(0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
            x0, y0 = tf(p0[0], p0[1])
            x1, y1 = tf(p1[0], p1[1])
            cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
        total = cum[-1]
        if total < 1.0:
            return [pts[0], pts[-1]]
        n_steps = max(2, int(math.ceil(total / spacing_m)) + 1)
        targets = np.linspace(0.0, total, n_steps)
        cum_arr = np.asarray(cum, dtype=np.float64)
        rlon = np.interp(targets, cum_arr, np.asarray([p[0] for p in pts], dtype=np.float64))
        rlat = np.interp(targets, cum_arr, np.asarray([p[1] for p in pts], dtype=np.float64))
        res = [(float(x), float(y)) for x, y in zip(rlon, rlat)]
        res[0] = (float(pts[0][0]), float(pts[0][1]))
        res[-1] = (float(pts[-1][0]), float(pts[-1][1]))
        return res

    dense = _resample_utm(coords, step_m * 0.5)
    if len(dense) > 8 and smooth_sigma_steps > 0.0:
        arr = np.asarray(dense, dtype=np.float64)
        k_half = max(3, int(round(3.0 * smooth_sigma_steps)))
        kx = np.arange(-k_half, k_half + 1, dtype=np.float64)
        kernel = np.exp(-0.5 * (kx / smooth_sigma_steps) ** 2)
        kernel /= kernel.sum()
        pad_arr = np.pad(arr, ((k_half, k_half), (0, 0)), mode="edge")
        sm_lon = np.convolve(pad_arr[:, 0], kernel, mode="valid")
        sm_lat = np.convolve(pad_arr[:, 1], kernel, mode="valid")
        taper = np.minimum(1.0, np.arange(len(arr)) / 6.0) * np.minimum(1.0, (len(arr) - 1 - np.arange(len(arr))) / 6.0)
        arr[:, 0] = taper * sm_lon + (1.0 - taper) * arr[:, 0]
        arr[:, 1] = taper * sm_lat + (1.0 - taper) * arr[:, 1]
        arr[0] = dense[0]
        arr[-1] = dense[-1]
        dense = [(float(x), float(y)) for x, y in arr]

    if not LineString(dense).is_simple:
        cleaned = [dense[0]]
        for pt in dense[1:]:
            cleaned.append(pt)
            if len(cleaned) >= 4 and not LineString(cleaned).is_simple:
                cleaned.pop()
        if cleaned[-1] != dense[-1]:
            cleaned.append(dense[-1])
        dense = cleaned

    out = _resample_utm(dense, step_m)
    if not LineString(out).is_simple:
        simp = list(LineString(out).simplify(0.0002, preserve_topology=True).coords)
        out = _resample_utm(simp, step_m)
    return out


def extract_hydrographic_mainstem_centerline(
    wc_tif_path: str,
    spec: RiverDatumSpec,
    dem_vrt_path: Optional[str] = None,
    stride: int = 3,
    resample_spacing_m: float = 300.0,
) -> LineString:
    """Extracts continuous mainstem LineString from ESA WorldCover via 8-connected Dijkstra."""
    ds = gdal.Open(wc_tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Could not open WorldCover mosaic: {wc_tif_path}")
    gt = ds.GetGeoTransform()
    arr_full = ds.ReadAsArray()
    ds = None

    arr = arr_full[::stride, ::stride]
    h, w = arr.shape
    lons_1d = gt[0] + (np.arange(w) * stride + 0.5) * gt[1]
    lats_1d = gt[3] + (np.arange(h) * stride + 0.5) * gt[5]
    lon_grid, lat_grid = np.meshgrid(lons_1d, lats_1d)

    wp_line = LineString(spec.waypoints_lonlat)
    n_wp_samp = max(1200, len(spec.waypoints_lonlat) * 4)
    wp_coords = np.asarray(
        [tuple(wp_line.interpolate(d, normalized=True).coords[0]) for d in np.linspace(0.0, 1.0, n_wp_samp)],
        dtype=np.float64,
    )
    dists, _ = cKDTree(wp_coords).query(np.column_stack([lon_grid.ravel(), lat_grid.ravel()]))
    in_corridor = dists.reshape((h, w)) <= spec.corridor_radius_deg
    for bminx, bminy, bmaxx, bmaxy in spec.avoid_boxes_wgs84:
        in_corridor &= ~((lon_grid >= bminx) & (lon_grid <= bmaxx) & (lat_grid >= bminy) & (lat_grid <= bmaxy))

    water = (arr == 80) & in_corridor
    if spec.closing_iterations > 0:
        struct = ndimage.iterate_structure(ndimage.generate_binary_structure(2, 1), spec.closing_iterations)
        braid_belt = ndimage.binary_closing(water, structure=struct) & in_corridor
    else:
        braid_belt = water.copy()

    edt_water = ndimage.distance_transform_edt(water)
    edt_belt = ndimage.distance_transform_edt(braid_belt)

    cost = np.full((h, w), np.inf, dtype=np.float32)
    cost[in_corridor] = float(spec.dry_land_cost)
    only_belt = braid_belt & (~water)
    cost[only_belt] = (float(spec.belt_cost_scale) / (1.0 + 0.25 * edt_belt[only_belt])).astype(np.float32)
    cost[water] = (1.0 / (1.0 + 0.50 * edt_water[water])).astype(np.float32)

    if len(np.flatnonzero(np.isfinite(cost))) < 10:
        raise RuntimeError(f"Empty valid corridor mask for {spec.river_id}")

    row_offsets = [
        (-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
        (-1, -1, 1.4142), (-1, 1, 1.4142), (1, -1, 1.4142), (1, 1, 1.4142),
    ]
    n_nodes = h * w
    rows_src, cols_dst, weights = [], [], []
    valid_mask = np.isfinite(cost)
    idx_grid = np.arange(n_nodes, dtype=np.int32).reshape((h, w))

    for dr, dc, step_scale in row_offsets:
        r0, r1 = max(0, -dr), h - max(0, dr)
        c0, c1 = max(0, -dc), w - max(0, dc)
        m = valid_mask[r0:r1, c0:c1] & valid_mask[r0 + dr : r1 + dr, c0 + dc : c1 + dc]
        rows_src.append(idx_grid[r0:r1, c0:c1][m])
        cols_dst.append(idx_grid[r0 + dr : r1 + dr, c0 + dc : c1 + dc][m])
        weights.append((0.5 * (cost[r0:r1, c0:c1][m] + cost[r0 + dr : r1 + dr, c0 + dc : c1 + dc][m]) * step_scale).astype(np.float32))

    graph = sparse.csr_matrix(
        (np.concatenate(weights), (np.concatenate(rows_src), np.concatenate(cols_dst))),
        shape=(n_nodes, n_nodes),
    )

    def _snap(target_lon: float, target_lat: float) -> int:
        dist2 = (lon_grid - target_lon) ** 2 + (lat_grid - target_lat) ** 2
        near_water = water & (dist2 <= 0.05 ** 2)
        mask = near_water if np.any(near_water) else valid_mask
        cand_flat = np.flatnonzero(mask)
        return int(cand_flat[int(np.argmin(dist2.ravel()[cand_flat]))])

    src_node = _snap(*spec.start_lonlat)
    dst_node = _snap(*spec.end_lonlat)
    _, predecessors = dijkstra(graph, directed=True, indices=src_node, return_predecessors=True)
    if predecessors[dst_node] < 0 and src_node != dst_node:
        raise RuntimeError(f"No hydrographic path found from {spec.start_lonlat} to {spec.end_lonlat}")

    path_nodes: List[int] = []
    cur = dst_node
    while cur != -9999 and cur >= 0:
        path_nodes.append(int(cur))
        if cur == src_node:
            break
        cur = int(predecessors[cur])
    path_nodes.reverse()

    raw_coords = [(float(lon_grid.ravel()[idx]), float(lat_grid.ravel()[idx])) for idx in path_nodes]
    if math.hypot(raw_coords[0][0] - spec.start_lonlat[0], raw_coords[0][1] - spec.start_lonlat[1]) > 1e-4:
        raw_coords.insert(0, spec.start_lonlat)
    if math.hypot(raw_coords[-1][0] - spec.end_lonlat[0], raw_coords[-1][1] - spec.end_lonlat[1]) > 1e-4:
        raw_coords.append(spec.end_lonlat)

    smoothed = _make_simple_and_smooth(raw_coords, step_m=resample_spacing_m, smooth_sigma_steps=4.0)
    oriented = enforce_upstream_to_downstream(
        smoothed,
        dem_vrt_path=dem_vrt_path if (dem_vrt_path and os.path.exists(dem_vrt_path)) else None,
        expected_flow_vector=spec.expected_flow_vector,
        expected_flow_direction_deg=spec.expected_flow_direction_deg,
        num_samples=60,
    )
    line = LineString(oriented)
    if not line.is_simple or not line.is_valid:
        raise RuntimeError(f"Extracted centerline failed simplicity/validity check")
    return line


def export_centerline_and_stations_geojson(
    spec: RiverDatumSpec,
    centerline: LineString,
    centerline_out_path: str,
    stations_out_path: str,
    spacing_m: float = 500.0,
) -> Dict[str, Any]:
    """Writes centerline and 500 m station points GeoJSONs with UTM zone metadata."""
    coords = [(float(c[0]), float(c[1])) for c in centerline.coords]
    utm = DynamicUTMTransformer("EPSG:4326")
    geod = pyproj.Geod(ellps="WGS84")
    _, _, dists_m = geod.inv(
        [c[0] for c in coords[:-1]],
        [c[1] for c in coords[:-1]],
        [c[0] for c in coords[1:]],
        [c[1] for c in coords[1:]],
    )
    total_geod_km = float(np.sum(dists_m)) / 1000.0

    wm_tf = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    wm_pts = [wm_tf.transform(lon, lat) for lon, lat in coords]
    cum_wm_m = [0.0]
    for i in range(len(wm_pts) - 1):
        cum_wm_m.append(cum_wm_m[-1] + math.hypot(wm_pts[i + 1][0] - wm_pts[i][0], wm_pts[i + 1][1] - wm_pts[i][1]))
    total_wm_km = float(cum_wm_m[-1]) / 1000.0

    cum_utm_m = [0.0]
    for i in range(len(coords) - 1):
        p0, p1 = coords[i], coords[i + 1]
        tf = utm.get_forward_transform(0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
        x0, y0 = tf(p0[0], p0[1])
        x1, y1 = tf(p1[0], p1[1])
        cum_utm_m.append(cum_utm_m[-1] + math.hypot(x1 - x0, y1 - y0))
    total_utm_km = cum_utm_m[-1] / 1000.0

    cl_fc = {
        "type": "FeatureCollection",
        "name": os.path.splitext(os.path.basename(centerline_out_path))[0],
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "river_id": spec.river_id,
                    "river_name": spec.river_name,
                    "source_layer": "ESA_WorldCover_v200_Dijkstra_Hydro_Skeleton",
                    "source_crs": "EPSG:4326",
                    "length_wm_km": round(total_wm_km, 6),
                    "length_utm_km": round(total_utm_km, 6),
                    "length_geodesic_km": round(total_geod_km, 6),
                    "reference_ground_length_km": round(total_utm_km, 2),
                    "num_vertices": len(coords),
                },
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 7), round(y, 7)] for x, y in coords],
                },
            }
        ],
    }
    os.makedirs(os.path.dirname(os.path.abspath(centerline_out_path)), exist_ok=True)
    with open(centerline_out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cl_fc, f, indent=2)

    cum_arr = np.asarray(cum_utm_m, dtype=np.float64)
    lon_arr = np.asarray([c[0] for c in coords], dtype=np.float64)
    lat_arr = np.asarray([c[1] for c in coords], dtype=np.float64)
    wm_arr = np.asarray(cum_wm_m, dtype=np.float64)

    station_dists = np.arange(0.0, cum_utm_m[-1] + 1e-6, spacing_m)
    station_features: List[Dict[str, Any]] = []
    for st_idx, st_m in enumerate(station_dists):
        st_lon = float(np.interp(st_m, cum_arr, lon_arr))
        st_lat = float(np.interp(st_m, cum_arr, lat_arr))
        st_wm = float(np.interp(st_m, cum_arr, wm_arr))
        zone, epsg = DynamicUTMTransformer.get_zone_and_epsg(st_lon, st_lat)
        st_km = round(float(st_m) / 1000.0, 4)
        station_features.append(
            {
                "type": "Feature",
                "properties": {
                    "station_id": st_idx,
                    "station_m": round(float(st_m), 2),
                    "station_km": st_km,
                    "station_wm_m": round(st_wm, 3),
                    "station_ground_km": st_km,
                    "utm_zone": zone,
                    "utm_epsg": epsg,
                    "lon": round(st_lon, 7),
                    "lat": round(st_lat, 7),
                },
                "geometry": {"type": "Point", "coordinates": [round(st_lon, 7), round(st_lat, 7)]},
            }
        )

    st_fc = {
        "type": "FeatureCollection",
        "name": os.path.splitext(os.path.basename(stations_out_path))[0],
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "metadata": {
            "river_id": spec.river_id,
            "spacing_m": float(spacing_m),
            "total_utm_km": round(total_utm_km, 4),
            "total_wm_km": round(total_wm_km, 4),
            "reference_ground_length_km": round(total_utm_km, 2),
            "num_stations": len(station_features),
        },
        "features": station_features,
    }
    os.makedirs(os.path.dirname(os.path.abspath(stations_out_path)), exist_ok=True)
    with open(stations_out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(st_fc, f)

    return {
        "total_utm_km": total_utm_km,
        "total_geodesic_km": total_geod_km,
        "total_wm_km": total_wm_km,
        "num_vertices": len(coords),
        "num_stations": len(station_features),
    }


def _extract_avoid_box_negative_controls(
    spec: RiverDatumSpec,
    centerline: LineString,
    out_path: str,
) -> Dict[str, Any]:
    utm = DynamicUTMTransformer("EPSG:4326")
    safe_cl = centerline.buffer(0.015)
    feats: List[Dict[str, Any]] = []
    for idx, b in enumerate(spec.avoid_boxes_wgs84, start=1):
        geom = box(*b).difference(safe_cl)
        if not geom.is_valid:
            geom = geom.buffer(0)
        if geom.is_empty:
            continue
        if geom.geom_type == "MultiPolygon":
            geom = max(geom.geoms, key=lambda p: p.area)
        if geom.geom_type != "Polygon" or geom.area <= 0:
            continue
        area_km2 = utm.project_geometry_to_local_utm(geom, geom.centroid.x, geom.centroid.y).area / 1e6
        feats.append(
            {
                "type": "Feature",
                "properties": {
                    "mask_id": f"{spec.river_id}_excl_{idx}",
                    "name": f"{spec.river_name} Off-Channel Exclusion Zone {idx}",
                    "area_km2": round(float(area_km2), 2),
                    "exclude_water": True,
                },
                "geometry": json.loads(json.dumps(geom.__geo_interface__)),
            }
        )
    fc = {
        "type": "FeatureCollection",
        "name": f"{spec.river_id}_negative_control_masks",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": feats,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(fc, f, indent=2)
    return fc


def build_static_datum(
    river_id: Optional[str] = None,
    *,
    spec: Optional[RiverDatumSpec] = None,
    output_dir: Optional[str] = None,
    dem_cache_dir: Optional[str] = None,
    station_spacing_m: float = 500.0,
    resample_spacing_m: float = 300.0,
    tile_length_km: float = 60.0,
    overlap_km: float = 6.0,
    worldcover_tif: Optional[str] = None,
    dem_vrt_path: Optional[str] = None,
    config_yaml_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stage 0 Static Datum Builder:
      1. Ensures ESA WorldCover 100 m water mosaic.
      2. Extracts Dijkstra hydrographic mainstem centerline.
      3. Fetches/builds Copernicus GLO-30 DEM VRT along the centerline.
      4. Enforces upstream-to-downstream orientation via DEM hydraulic gradient.
      5. Exports oriented centerline GeoJSON, 500 m stations GeoJSON, and negative-control masks.
    """
    if spec is None:
        if not river_id or river_id not in RIVER_SPECS:
            raise ValueError(
                f"Unknown river_id {river_id!r} and no custom RiverDatumSpec supplied. "
                f"Known presets: {sorted(RIVER_SPECS.keys())}"
            )
        spec = RIVER_SPECS[river_id]
    elif isinstance(spec, dict):
        d = dict(spec)
        rid = str(d.get("river_id") or river_id or "custom_river")
        start_ll = tuple(d.get("start_lonlat") or (0.0, 0.0))
        end_ll = tuple(d.get("end_lonlat") or start_ll)
        dx, dy = float(end_ll[0]) - float(start_ll[0]), float(end_ll[1]) - float(start_ll[1])
        norm = math.hypot(dx, dy) or 1.0
        spec = RiverDatumSpec(
            river_id=rid,
            river_name=str(d.get("river_name") or rid),
            start_lonlat=(float(start_ll[0]), float(start_ll[1])),
            end_lonlat=(float(end_ll[0]), float(end_ll[1])),
            bounds_wgs84=tuple(
                d.get("bounds_wgs84")
                or (
                    min(start_ll[0], end_ll[0]) - 0.5,
                    min(start_ll[1], end_ll[1]) - 0.5,
                    max(start_ll[0], end_ll[0]) + 0.5,
                    max(start_ll[1], end_ll[1]) + 0.5,
                )
            ),
            waypoints_lonlat=[tuple(p) for p in (d.get("waypoints_lonlat") or [start_ll, end_ll])],
            expected_flow_vector=tuple(d.get("expected_flow_vector") or (dx / norm, dy / norm)),
            expected_flow_direction_deg=float(d.get("expected_flow_direction_deg") or (math.degrees(math.atan2(dx, dy)) % 360.0)),
            corridor_radius_deg=float(d.get("corridor_radius_deg", 0.22)),
            avoid_boxes_wgs84=[tuple(b) for b in d.get("avoid_boxes_wgs84", [])],
            centerline_out_rel=str(d.get("centerline_out_rel", "")),
            stations_out_rel=str(d.get("stations_out_rel", "")),
            dem_vrt_rel=str(d.get("dem_vrt_rel", "")),
            neg_ctrl_out_rel=str(d.get("neg_ctrl_out_rel", "")),
            config_yaml_rel=str(d.get("config_yaml_rel", "")),
            closing_iterations=int(d.get("closing_iterations", 4)),
            dry_land_cost=float(d.get("dry_land_cost", 150.0)),
            belt_cost_scale=float(d.get("belt_cost_scale", 2.5)),
        )

    base_dir = os.path.abspath(output_dir or os.getcwd())
    cache_dir = os.path.abspath(dem_cache_dir or os.path.join(base_dir, "DEM_Cache"))
    wc_tif = worldcover_tif or os.path.join(cache_dir, f"{spec.river_id}_worldcover_100m.tif")
    dem_vrt = dem_vrt_path or (
        os.path.join(base_dir, spec.dem_vrt_rel)
        if spec.dem_vrt_rel
        else os.path.join(cache_dir, f"{spec.river_id}_dem_mosaic.vrt")
    )
    cl_path = (
        os.path.join(base_dir, spec.centerline_out_rel)
        if spec.centerline_out_rel
        else os.path.join(base_dir, f"{spec.river_id}_centerline_wgs84.geojson")
    )
    st_path = (
        os.path.join(base_dir, spec.stations_out_rel)
        if spec.stations_out_rel
        else os.path.join(base_dir, f"{spec.river_id}_stations_{int(station_spacing_m)}m.geojson")
    )
    neg_path = (
        os.path.join(base_dir, spec.neg_ctrl_out_rel)
        if spec.neg_ctrl_out_rel
        else os.path.join(base_dir, f"{spec.river_id}_negative_control_masks.geojson")
    )

    ensure_worldcover_water_mosaic(spec.bounds_wgs84, wc_tif, res_deg=0.001)
    cl_initial = extract_hydrographic_mainstem_centerline(
        wc_tif_path=wc_tif,
        spec=spec,
        dem_vrt_path=dem_vrt if os.path.exists(dem_vrt) else None,
        stride=3,
        resample_spacing_m=resample_spacing_m,
    )
    _, dem_tiles = ensure_corridor_dem_vrt(
        guide_line_wgs84=cl_initial,
        dem_vrt_path=dem_vrt,
        cache_dir=cache_dir,
        buffer_deg=0.25,
        max_workers=6,
    )
    oriented_coords = enforce_upstream_to_downstream(
        list(cl_initial.coords),
        dem_vrt_path=dem_vrt,
        expected_flow_vector=spec.expected_flow_vector,
        expected_flow_direction_deg=spec.expected_flow_direction_deg,
        num_samples=60,
    )
    centerline = LineString(oriented_coords)
    geom_stats = export_centerline_and_stations_geojson(
        spec, centerline, cl_path, st_path, spacing_m=station_spacing_m
    )
    neg_fc = _extract_avoid_box_negative_controls(spec, centerline, neg_path)

    tiles = []
    cfg_p = config_yaml_path or (os.path.join(base_dir, spec.config_yaml_rel) if spec.config_yaml_rel else None)
    if cfg_p and os.path.exists(cfg_p):
        cfg = load_river_config(cfg_p, repo_root=base_dir)
        tiles = generate_corridor_tiles(cfg, tile_length_km=tile_length_km, overlap_km=overlap_km)

    return {
        "river_id": spec.river_id,
        "centerline_geojson": cl_path,
        "stations_geojson": st_path,
        "negative_control_geojson": neg_path,
        "dem_vrt": dem_vrt,
        "dem_tile_count": len(dem_tiles),
        "worldcover_tif": wc_tif,
        "num_corridor_tiles": len(tiles),
        "geom_stats": geom_stats,
        "neg_control_count": len(neg_fc.get("features", [])),
    }
