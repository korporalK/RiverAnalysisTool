# -*- coding: utf-8 -*-
"""
scripts/generate_river_static_datum.py

Generalizable static river datum builder for RiverAnalysisTool:
  1. Fetches/caches ESA WorldCover v200 hydrographic permanent water mask
     (class 80) over COG /vsicurl/ across arbitrary global river corridors.
  2. Extracts a hydrographically grounded, simple, uniformly spaced (300 m)
     mainstem centerline via 8-connected Dijkstra least-cost routing constrained
     between origin and terminus endpoints, corridor waypoints, and avoid zones.
  3. Enforces upstream-to-downstream coordinate orientation using Copernicus
     GLO-30 DEM regression and expected flow vector (`enforce_upstream_to_downstream`).
  4. Generates monotonic 500 m station points GeoJSON and static island/terrace
     negative control exclusion polygons (e.g. Majuli Island).
  5. Fetches/mosaics Copernicus GLO-30 1x1 deg DEM tiles along the extracted
     centerline into `DEM_Cache/<river>_dem_mosaic.vrt` and year data VRTs.
  6. Validates all mandatory geometric, endpoint, routing, and simplicity invariants
     and renders multi-panel visual verification figures.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from osgeo import gdal, ogr
from scipy import ndimage, sparse
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union
import yaml

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.DEMManager import (
    download_copernicus_tile,
    get_copernicus_tile_id,
    get_tiles_along_polyline,
)
from scripts.arcpy_engines.utils_corridor import generate_corridor_tiles
from scripts.arcpy_engines.utils_config import load_river_config
from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer, enforce_upstream_to_downstream


def _configure_gdal_vsicurl() -> None:
    gdal.UseExceptions()
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
    gdal.SetConfigOption("GDAL_HTTP_MULTIPLEX", "YES")
    gdal.SetConfigOption("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
    gdal.SetConfigOption("VSI_CACHE", "TRUE")
    gdal.SetConfigOption("VSI_CACHE_SIZE", "67108864")


@dataclass(frozen=True)
class RiverDatumSpec:
    """Declarative specification for automated river static datum generation."""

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
    majuli_bbox_wgs84: Optional[Tuple[float, float, float, float]] = None
    majuli_south_max_lat: Optional[float] = None
    proof_zooms: List[Tuple[str, Tuple[float, float, float, float], Tuple[float, float], str]] = field(
        default_factory=list
    )
    closing_iterations: int = 4
    dry_land_cost: float = 150.0
    belt_cost_scale: float = 2.5


BRAHMAPUTRA_SPEC = RiverDatumSpec(
    river_id="brahmaputra_jamuna",
    river_name="Brahmaputra–Jamuna River",
    start_lonlat=(95.3500, 28.0500),  # Pasighat / Sadiya Assam-Arunachal entry
    end_lonlat=(89.7500, 23.8200),    # Goalondo Ghat / Aricha Padma confluence
    bounds_wgs84=(89.40, 23.60, 95.70, 28.30),
    waypoints_lonlat=[
        (95.35, 28.05),  # Pasighat / Sadiya gorge exit
        (95.22, 27.82),  # Sadiya Siang mainstem before Dibang-Lohit confluence
        (94.90, 27.48),  # Dibrugarh
        (94.60, 27.22),  # Bogibeel / Sivasagar reach
        (94.45, 26.99),  # Nematighat / eastern southern Majuli mainstem
        (94.35, 26.91),  # Kamalabari / east-central southern Majuli
        (94.20, 26.87),  # Central southern Majuli
        (93.98, 26.85),  # Western Majuli confluence
        (93.55, 26.72),  # Kaziranga / Bishwanath
        (92.80, 26.61),  # Tezpur (Kalia Bhomora Bridge)
        (92.15, 26.47),  # Mangaldoi / Morigaon
        (91.67, 26.18),  # Guwahati (Saraighat Narrows)
        (91.15, 26.15),  # Sualkuchi / Barpeta South
        (90.62, 26.18),  # Goalpara (Naranarayan Bridge)
        (89.99, 26.01),  # Dhubri bend
        (89.79, 25.55),  # Kurigram / Chilmari (east of Teesta)
        (89.68, 25.15),  # Bahadurabad Ghat
        (89.71, 24.45),  # Sirajganj (Bangabandhu Bridge)
        (89.76, 24.08),  # Nagarbari
        (89.75, 23.82),  # Goalondo Ghat / Padma confluence
    ],
    expected_flow_vector=(-0.7071, -0.7071),
    expected_flow_direction_deg=225.0,
    corridor_radius_deg=0.18,
    avoid_boxes_wgs84=[
        # Block central/western Majuli interior and Subansiri/Kherkutia Xuti north branch
        (93.95, 26.94, 94.32, 27.32),
        # Block eastern Majuli interior and northern Kherkutia Xuti bifurcation
        (94.32, 27.04, 94.48, 27.32),
        # Block Dibang / Lohit east of Sadiya entry
        (95.55, 27.70, 96.10, 28.40),
        # Block Teesta tributary west of Jamuna mainstem
        (89.20, 25.20, 89.62, 26.20),
        # Block Padma/Meghna downstream of Goalondo Ghat
        (89.82, 23.40, 90.40, 23.85),
    ],
    centerline_out_rel="rivers/brahmaputra_jamuna/centerline/brahmaputra_centerline_wgs84.geojson",
    stations_out_rel="rivers/brahmaputra_jamuna/centerline/brahmaputra_stations_500m.geojson",
    dem_vrt_rel="DEM_Cache/brahmaputra_dem_mosaic.vrt",
    neg_ctrl_out_rel="rivers/brahmaputra_jamuna/negative_control_masks.geojson",
    config_yaml_rel="rivers/brahmaputra_jamuna/config.yaml",
    majuli_bbox_wgs84=(94.00, 26.80, 94.50, 27.20),
    majuli_south_max_lat=27.08,
    proof_zooms=[
        ("Zoom 1: Sadiya / Pasighat Inlet", (95.05, 27.70, 95.60, 28.22), (95.35, 28.05), "Start"),
        ("Zoom 2: Majuli South Channel", (93.92, 26.76, 94.55, 27.24), (94.25, 26.86), "South Mainstem"),
        ("Zoom 3: Dhubri / Jamuna Bend", (89.55, 25.35, 90.20, 26.25), (89.99, 26.01), "Dhubri Bend"),
        ("Zoom 4: Goalondo Ghat Terminus", (89.52, 23.68, 90.02, 24.15), (89.75, 23.82), "Goalondo Terminus"),
    ],
)


def _load_guide_waypoints(rel_path: str, fallback: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Loads ordered polyline coordinates from a GeoJSON guide file relative to REPO_ROOT."""
    full_path = os.path.join(REPO_ROOT, rel_path)
    if not os.path.exists(full_path):
        return list(fallback)
    with open(full_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    geom = gj["features"][0]["geometry"]
    if geom["type"] == "LineString":
        return [(float(c[0]), float(c[1])) for c in geom["coordinates"]]
    if geom["type"] == "MultiLineString":
        return [(float(c[0]), float(c[1])) for part in geom["coordinates"] for c in part]
    return list(fallback)


YANGTZE_SPEC = RiverDatumSpec(
    river_id="yangtze",
    river_name="Middle-Lower Yangtze River",
    start_lonlat=(111.0030, 30.8230),  # Three Gorges Dam / Yichang gorge exit
    end_lonlat=(119.5062, 32.2286),    # Zhenjiang / Yangzhou terminus (ArcGIS .lyrx east end)
    bounds_wgs84=(110.80, 29.10, 119.85, 32.55),
    waypoints_lonlat=_load_guide_waypoints(
        "rivers/yangtze/centerline/yangtze_arcgis_lyrx_middle_lower_wgs84.geojson",
        fallback=[
            (111.003, 30.823),  # Three Gorges Dam / Sandouping
            (111.278, 30.720),  # Gezhouba / Yichang
            (111.500, 30.310),  # Zhicheng transition
            (112.230, 30.300),  # Jingzhou / Shashi
            (112.400, 29.730),  # Shishou upper Jingjiang bends
            (112.900, 29.820),  # Jianli lower Jingjiang bends
            (113.130, 29.430),  # Chenglingji / Dongting Lake outlet
            (113.750, 29.960),  # Xintankou / Paizhouwan entry
            (114.080, 30.110),  # Paizhouwan / Jiayu outer bend apex
            (113.900, 30.200),  # Paizhouwan exit / Hannan
            (114.304, 30.589),  # Wuhan mainstem
            (114.567, 30.595),  # Yangluo
            (114.834, 30.439),  # Ezhou / Huanggang
            (115.200, 30.220),  # Huangshi / Qichun
            (116.000, 29.740),  # Jiujiang
            (116.220, 29.750),  # Hukou / Poyang Lake outlet
            (117.050, 30.500),  # Anqing
            (117.780, 30.920),  # Tongling
            (118.350, 31.340),  # Wuhu
            (118.730, 32.080),  # Nanjing
            (119.5062, 32.2286),  # Zhenjiang Terminus
        ],
    ),
    expected_flow_vector=(0.9781, 0.2079),
    expected_flow_direction_deg=78.0,
    corridor_radius_deg=0.09,
    avoid_boxes_wgs84=[
        # Exclude Dongting Lake interior south of Chenglingji mouth
        (111.95, 28.70, 113.12, 29.36),
        # Exclude Poyang Lake interior south of Hukou mouth
        (115.85, 28.80, 116.70, 29.62),
        # Exclude Honghu Lake north of Jianli-Xindi reach
        (113.20, 29.86, 113.55, 30.12),
        # Exclude Longgan / Huayang off-channel lake north of Jiujiang-Wangjiang reach
        (116.25, 29.940, 116.540, 30.18),
        # Exclude Tangxun Lake & Liangzi Lake south of Wuhan urban Yangtze mainstem
        (114.28, 30.12, 114.77, 30.48),
    ],
    centerline_out_rel="rivers/yangtze/centerline/yangtze_centerline_wgs84.geojson",
    stations_out_rel="rivers/yangtze/centerline/yangtze_stations_500m.geojson",
    dem_vrt_rel="DEM_Cache/yangtze_dem_mosaic.vrt",
    neg_ctrl_out_rel="rivers/yangtze/negative_control_masks.geojson",
    config_yaml_rel="rivers/yangtze/config.yaml",
    proof_zooms=[
        ("Zoom 1: Three Gorges & Yichang", (110.95, 30.15, 111.65, 30.90), (111.003, 30.823), "Three Gorges"),
        ("Zoom 2: Wuhan Urban Mainstem", (114.15, 30.32, 114.95, 30.72), (114.304, 30.589), "Wuhan"),
        ("Zoom 3: Jiujiang & Poyang Mouth", (115.70, 29.55, 116.55, 30.10), (116.22, 29.75), "Hukou / Poyang"),
        ("Zoom 4: Nanjing-Zhenjiang Terminus", (118.60, 31.82, 119.65, 32.35), (119.5062, 32.2286), "Zhenjiang Terminus"),
    ],
    closing_iterations=1,
    dry_land_cost=2000.0,
    belt_cost_scale=80.0,
)


UCAYALI_SPEC = RiverDatumSpec(
    river_id="ucayali",
    river_name="Ucayali-Upper Amazon River",
    start_lonlat=(-73.7580, -10.7000),  # Atalaya Tambo-Urubamba confluence
    end_lonlat=(-73.1700, -3.7200),     # Iquitos Upper Amazon
    bounds_wgs84=(-75.60, -10.90, -72.90, -3.50),
    waypoints_lonlat=[
        (-73.758, -10.700),  # Atalaya Tambo-Urubamba confluence
        (-73.920, -10.120),  # Upper Ucayali
        (-74.120, -9.550),   # Bolognesi reach
        (-74.450, -8.850),   # Iparia / Pachitea confluence
        (-74.520, -8.380),   # Pucallpa meander belt
        (-74.750, -7.950),   # Lower Ucayali
        (-75.010, -7.340),   # Contamana meanders
        (-75.150, -6.920),   # Orellana / Sarayacu
        (-74.980, -6.420),   # Dos de Mayo
        (-74.700, -5.850),   # Requena south
        (-73.850, -5.050),   # Requena / Tapiche confluence
        (-73.470, -4.450),   # Nauta-Ucayali Amazon confluence
        (-73.250, -4.000),   # Tamshiyacu
        (-73.170, -3.720),   # Iquitos Terminus
    ],
    expected_flow_vector=(0.0872, 0.9962),
    expected_flow_direction_deg=5.0,
    corridor_radius_deg=0.25,
    avoid_boxes_wgs84=[
        # Exclude Maranon River western trunk upstream of Nauta confluence
        (-75.30, -4.75, -73.68, -4.25),
        # Exclude lower Pachitea tributary trunk southwest of confluence
        (-75.20, -9.25, -74.68, -8.72),
    ],
    centerline_out_rel="rivers/ucayali/centerline/ucayali_centerline_wgs84.geojson",
    stations_out_rel="rivers/ucayali/centerline/ucayali_stations_500m.geojson",
    dem_vrt_rel="DEM_Cache/ucayali_dem_mosaic.vrt",
    neg_ctrl_out_rel="rivers/ucayali/negative_control_masks.geojson",
    config_yaml_rel="rivers/ucayali/config.yaml",
    proof_zooms=[
        ("Zoom 1: Atalaya Headwaters", (-74.10, -10.80, -73.50, -10.05), (-73.758, -10.700), "Atalaya Start"),
        ("Zoom 2: Pucallpa Free Meanders", (-74.80, -8.70, -74.20, -8.00), (-74.520, -8.380), "Pucallpa"),
        ("Zoom 3: Contamana Neck Cutoffs", (-75.35, -7.55, -74.75, -6.80), (-75.010, -7.340), "Contamana"),
        ("Zoom 4: Nauta-Iquitos Amazon", (-73.85, -4.65, -73.05, -3.60), (-73.170, -3.720), "Iquitos Terminus"),
    ],
)


RIVER_SPECS: Dict[str, RiverDatumSpec] = {
    "brahmaputra_jamuna": BRAHMAPUTRA_SPEC,
    "yangtze": YANGTZE_SPEC,
    "ucayali": UCAYALI_SPEC,
}


def _worldcover_tile_ids(bounds_wgs84: Tuple[float, float, float, float]) -> List[str]:
    """Computes 3x3 deg ESA WorldCover tile IDs overlapping `bounds_wgs84`."""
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
    """
    Ensures a cached 100 m ESA WorldCover 2021 GeoTIFF covering `bounds_wgs84`.
    Uses COG /vsicurl/ overviews if the local file is not already cached.
    """
    if os.path.exists(out_tif_path) and os.path.getsize(out_tif_path) > 100_000:
        return out_tif_path

    _configure_gdal_vsicurl()
    os.makedirs(os.path.dirname(os.path.abspath(out_tif_path)), exist_ok=True)
    tile_ids = _worldcover_tile_ids(bounds_wgs84)
    urls = [
        f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
        f"ESA_WorldCover_10m_2021_v200_{tid}_Map.tif"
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
    """
    Downloads required 1x1 deg Copernicus GLO-30 DEM tiles along `guide_line_wgs84`
    into `cache_dir` using parallel workers, builds `dem_vrt_path`, and optionally
    builds mirrored VRTs under year data folders (`data/<river>/<year>/dem/`).
    """
    gdal.UseExceptions()
    os.makedirs(cache_dir, exist_ok=True)
    tile_coords = get_tiles_along_polyline(guide_line_wgs84, buffer_deg=buffer_deg)
    tile_specs = [(lat, lon, *get_copernicus_tile_id(lat, lon)) for lat, lon in tile_coords]

    def _fetch_one(spec: Tuple[float, float, str, str]) -> str:
        _, _, tid, url = spec
        import time

        for attempt in range(1, 5):
            p = download_copernicus_tile(tid, url, cache_dir, timeout_sec=120)
            if p and os.path.exists(p) and os.path.getsize(p) > 1024 * 1024:
                return os.path.abspath(p)
            time.sleep(2.0 * attempt)
        raise RuntimeError(f"Failed to download Copernicus GLO-30 tile after retries: {tid} ({url})")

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
    """
    Resamples a WGS84 polyline uniformly in segmented UTM meters, applies endpoint-
    preserving Gaussian smoothing, re-resamples to `step_m`, and enforces `is_simple`.
    """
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
        lons = np.asarray([p[0] for p in pts], dtype=np.float64)
        lats = np.asarray([p[1] for p in pts], dtype=np.float64)
        rlon = np.interp(targets, cum_arr, lons)
        rlat = np.interp(targets, cum_arr, lats)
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
        # Pad by edge replication, keep endpoints strictly anchored via blend taper
        pad_arr = np.pad(arr, ((k_half, k_half), (0, 0)), mode="edge")
        sm_lon = np.convolve(pad_arr[:, 0], kernel, mode="valid")
        sm_lat = np.convolve(pad_arr[:, 1], kernel, mode="valid")
        taper = np.minimum(1.0, np.arange(len(arr)) / 6.0) * np.minimum(
            1.0, (len(arr) - 1 - np.arange(len(arr))) / 6.0
        )
        arr[:, 0] = taper * sm_lon + (1.0 - taper) * arr[:, 0]
        arr[:, 1] = taper * sm_lat + (1.0 - taper) * arr[:, 1]
        arr[0] = dense[0]
        arr[-1] = dense[-1]
        dense = [(float(x), float(y)) for x, y in arr]

    # Prune any micro-self-intersections if present while preserving endpoints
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
        # Mild simplify before uniform resampling eliminates sub-grid collinear overlaps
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
    """
    Extracts a continuous, hydrographically grounded mainstem LineString from an
    ESA WorldCover raster using least-cost 8-connected Dijkstra along active water
    (class 80) and closed braided river belt pixels inside `spec.waypoints_lonlat`.
    """
    gdal.UseExceptions()
    ds = gdal.Open(wc_tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Could not open WorldCover mosaic: {wc_tif_path}")
    gt = ds.GetGeoTransform()
    arr_full = ds.ReadAsArray()
    ds = None

    arr = arr_full[::stride, ::stride]
    h, w = arr.shape
    dx = gt[1] * stride
    dy = gt[5] * stride  # negative

    lons_1d = gt[0] + (np.arange(w) * stride + 0.5) * gt[1]
    lats_1d = gt[3] + (np.arange(h) * stride + 0.5) * gt[5]
    lon_grid, lat_grid = np.meshgrid(lons_1d, lats_1d)

    # Build corridor mask relative to rough valley waypoints polyline
    wp_line = LineString(spec.waypoints_lonlat)
    n_wp_samp = max(1200, len(spec.waypoints_lonlat) * 4)
    wp_coords = np.asarray(
        [tuple(wp_line.interpolate(d, normalized=True).coords[0]) for d in np.linspace(0.0, 1.0, n_wp_samp)],
        dtype=np.float64,
    )
    from scipy.spatial import cKDTree

    wp_tree = cKDTree(wp_coords)
    dists, _ = wp_tree.query(np.column_stack([lon_grid.ravel(), lat_grid.ravel()]))
    in_corridor = dists.reshape((h, w)) <= spec.corridor_radius_deg

    for bminx, bminy, bmaxx, bmaxy in spec.avoid_boxes_wgs84:
        in_box = (
            (lon_grid >= bminx)
            & (lon_grid <= bmaxx)
            & (lat_grid >= bminy)
            & (lat_grid <= bmaxy)
        )
        in_corridor &= ~in_box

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

    valid_idx = np.flatnonzero(np.isfinite(cost))
    if len(valid_idx) < 10:
        raise RuntimeError(f"Empty valid corridor mask for {spec.river_id}")

    # Vectorized 8-neighbor sparse graph over valid corridor cells
    row_offsets = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                   (-1, -1, 1.4142), (-1, 1, 1.4142), (1, -1, 1.4142), (1, 1, 1.4142)]
    n_nodes = h * w
    rows_src: List[np.ndarray] = []
    cols_dst: List[np.ndarray] = []
    weights: List[np.ndarray] = []

    valid_mask = np.isfinite(cost)
    idx_grid = np.arange(n_nodes, dtype=np.int32).reshape((h, w))

    for dr, dc, step_scale in row_offsets:
        r0 = max(0, -dr)
        r1 = h - max(0, dr)
        c0 = max(0, -dc)
        c1 = w - max(0, dc)

        m = valid_mask[r0:r1, c0:c1] & valid_mask[r0 + dr : r1 + dr, c0 + dc : c1 + dc]
        u = idx_grid[r0:r1, c0:c1][m]
        v = idx_grid[r0 + dr : r1 + dr, c0 + dc : c1 + dc][m]
        w_edge = (
            0.5 * (cost[r0:r1, c0:c1][m] + cost[r0 + dr : r1 + dr, c0 + dc : c1 + dc][m]) * step_scale
        ).astype(np.float32)
        rows_src.append(u)
        cols_dst.append(v)
        weights.append(w_edge)

    graph = sparse.csr_matrix(
        (np.concatenate(weights), (np.concatenate(rows_src), np.concatenate(cols_dst))),
        shape=(n_nodes, n_nodes),
    )

    def _snap_to_best_node(target_lon: float, target_lat: float) -> int:
        # Prefer active water inside 0.05 deg of target, else nearest valid corridor pixel
        dist2 = (lon_grid - target_lon) ** 2 + (lat_grid - target_lat) ** 2
        near_water = water & (dist2 <= 0.05 ** 2)
        mask = near_water if np.any(near_water) else valid_mask
        cand_flat = np.flatnonzero(mask)
        best = cand_flat[int(np.argmin(dist2.ravel()[cand_flat]))]
        return int(best)

    src_node = _snap_to_best_node(*spec.start_lonlat)
    dst_node = _snap_to_best_node(*spec.end_lonlat)

    _, predecessors = dijkstra(graph, directed=True, indices=src_node, return_predecessors=True)
    if predecessors[dst_node] < 0 and src_node != dst_node:
        raise RuntimeError(
            f"No hydrographic path found from {spec.start_lonlat} to {spec.end_lonlat}"
        )

    path_nodes: List[int] = []
    cur = dst_node
    while cur != -9999 and cur >= 0:
        path_nodes.append(int(cur))
        if cur == src_node:
            break
        cur = int(predecessors[cur])
    path_nodes.reverse()

    raw_coords: List[Tuple[float, float]] = [
        (float(lon_grid.ravel()[idx]), float(lat_grid.ravel()[idx])) for idx in path_nodes
    ]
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
        raise RuntimeError(
            f"Extracted centerline failed simplicity/validity check: "
            f"is_simple={line.is_simple}, is_valid={line.is_valid}"
        )
    return line


def extract_majuli_negative_control_geojson(
    wc_tif_path: str,
    centerline: LineString,
    bbox_wgs84: Tuple[float, float, float, float] = (94.00, 26.80, 94.50, 27.20),
    out_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Delineates the subaerial terrace core Polygon of Majuli Island inside
    `bbox_wgs84` strictly between the southern Brahmaputra perennial mainstem
    and the northern Kherkutia Xuti / Subansiri anabranch, keeping >= 1 km
    clearance north of `centerline`.
    """
    min_lon, min_lat, max_lon, max_lat = bbox_wgs84
    gdal.UseExceptions()
    ds = gdal.Open(wc_tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(wc_tif_path)
    gt = ds.GetGeoTransform()
    c0 = max(0, int(math.floor((min_lon - gt[0]) / gt[1])))
    c1 = min(ds.RasterXSize, int(math.ceil((max_lon - gt[0]) / gt[1])))
    r0 = max(0, int(math.floor((max_lat - gt[3]) / gt[5])))
    r1 = min(ds.RasterYSize, int(math.ceil((min_lat - gt[3]) / gt[5])))
    sub = ds.ReadAsArray(c0, r0, c1 - c0, r1 - r0)
    ds = None

    sub_gt = (gt[0] + c0 * gt[1], gt[1], 0.0, gt[3] + r0 * gt[5], 0.0, gt[5])
    sh, sw = sub.shape
    lons_1d = sub_gt[0] + (np.arange(sw) + 0.5) * sub_gt[1]
    lats_1d = sub_gt[3] + (np.arange(sh) + 0.5) * sub_gt[5]
    lon_g, lat_g = np.meshgrid(lons_1d, lats_1d)

    water = (sub == 80)

    # Estimate smooth southern centerline latitude profile and northern Kherkutia boundary per column
    cl_pts = np.asarray([c for c in centerline.coords if min_lon - 0.1 <= c[0] <= max_lon + 0.1])
    if len(cl_pts) < 2:
        raise ValueError("Centerline has insufficient vertices inside Majuli bounding box")
    # Sort ascending by longitude for np.interp
    order = np.argsort(cl_pts[:, 0])
    cl_lon = cl_pts[order, 0]
    cl_lat = cl_pts[order, 1]
    south_cl_lat = np.interp(lons_1d, cl_lon, cl_lat)

    # Southern terrace starts >= ~1.5 km north of southern water core (or north of continuous south water pixels)
    south_edge_lat = np.zeros(sw, dtype=np.float64)
    north_edge_lat = np.zeros(sw, dtype=np.float64)
    for col_i in range(sw):
        s_cl = south_cl_lat[col_i]
        # Water pixels inside [s_cl - 0.015, s_cl + 0.065] mark southern mainstem belt
        south_band = (lats_1d >= s_cl - 0.015) & (lats_1d <= s_cl + 0.065) & water[:, col_i]
        south_edge_lat[col_i] = (float(lats_1d[south_band].max()) + 0.012) if np.any(south_band) else (s_cl + 0.045)

        # Northern Kherkutia Xuti / Subansiri branch lies at lat >= max(s_cl + 0.13, 27.04)
        north_band = (lats_1d >= max(s_cl + 0.13, 27.04)) & (lats_1d <= max_lat - 0.015) & water[:, col_i]
        north_edge_lat[col_i] = (float(lats_1d[north_band].min()) - 0.010) if np.any(north_band) else 27.105

    south_edge_smooth = ndimage.median_filter(south_edge_lat, size=31)
    north_edge_smooth = ndimage.median_filter(north_edge_lat, size=31)

    inside_envelope = (lat_g >= south_edge_smooth[None, :]) & (lat_g <= north_edge_smooth[None, :])
    # Keep pixels within bounding box with a tiny inset margin & outside permanent water
    inset = (
        (lon_g >= min_lon + 0.008)
        & (lon_g <= max_lon - 0.008)
        & (lat_g >= min_lat + 0.008)
        & (lat_g <= max_lat - 0.008)
    )
    island_mask = inside_envelope & inset & (~ndimage.binary_dilation(water, iterations=2))
    island_mask = ndimage.binary_fill_holes(ndimage.binary_opening(island_mask, iterations=2)).astype(np.uint8)

    # Polygonize largest contiguous island terrace component via GDAL + OGR Memory layer
    mem_drv = gdal.GetDriverByName("MEM")
    rds = mem_drv.Create("", sw, sh, 1, gdal.GDT_Byte)
    rds.SetGeoTransform(sub_gt)
    rds.GetRasterBand(1).WriteArray(island_mask)

    ogr_drv = ogr.GetDriverByName("Memory")
    ods = ogr_drv.CreateDataSource("mem")
    olyr = ods.CreateLayer("majuli", None, ogr.wkbPolygon)
    olyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
    gdal.Polygonize(rds.GetRasterBand(1), rds.GetRasterBand(1), olyr, 0)

    from shapely import wkt as shapely_wkt

    polys: List[Polygon] = []
    for feat in olyr:
        g = feat.GetGeometryRef()
        if g is not None:
            sp = shapely_wkt.loads(g.ExportToWkt())
            if sp.geom_type == "Polygon":
                polys.append(sp)
            elif sp.geom_type == "MultiPolygon":
                polys.extend(list(sp.geoms))

    rds = None
    ods = None
    if not polys:
        raise RuntimeError("Failed to polygonize Majuli Island interior inside bbox")

    merged = unary_union(polys).buffer(0.0015).buffer(-0.0015)
    if merged.geom_type == "MultiPolygon":
        # Keep significant island components > 0.01 deg^2 (~110 km2), else largest
        big = [p for p in merged.geoms if p.area >= 0.005]
        merged = unary_union(big) if big else max(merged.geoms, key=lambda p: p.area)

    # Strictly clip inside bbox and keep >= 1 km clearance north of centerline
    bbox_poly = box(min_lon, min_lat, max_lon, max_lat)
    safe_buf = centerline.buffer(0.010)  # ~1.1 km clearance
    majuli_geom = merged.intersection(bbox_poly).difference(safe_buf)
    if not majuli_geom.is_valid:
        majuli_geom = majuli_geom.buffer(0)
    if majuli_geom.geom_type == "MultiPolygon":
        majuli_geom = max(majuli_geom.geoms, key=lambda p: p.area)
    majuli_geom = majuli_geom.simplify(0.0008, preserve_topology=True)

    # Measure true UTM area
    utm = DynamicUTMTransformer("EPSG:4326")
    c_lon, c_lat = majuli_geom.centroid.x, majuli_geom.centroid.y
    area_km2 = utm.project_geometry_to_local_utm(majuli_geom, c_lon, c_lat).area / 1e6

    fc = {
        "type": "FeatureCollection",
        "name": "brahmaputra_jamuna_negative_control_masks",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "metadata": {
            "river_id": "brahmaputra_jamuna",
            "target_feature": "Majuli Island Subaerial Terrace Core",
            "target_regime": "Central Assam Mega-Braidplain (Majuli - Tezpur)",
            "station_range_km": [160.0, 320.0],
            "reference_window_wgs84_bbox": [min_lon, min_lat, max_lon, max_lat],
            "status": "populated_from_esa_worldcover_2021",
            "area_km2": round(float(area_km2), 2),
            "description": (
                "Static negative control exclusion polygon for the Majuli Island "
                "subaerial terrace inside [94.00, 26.80, 94.50, 27.20], derived from "
                "ESA WorldCover v200 north of the perennial southern Brahmaputra mainstem "
                "and south of the Kherkutia Xuti / Subansiri anabranch."
            ),
        },
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "mask_id": "majuli_island_core",
                    "name": "Majuli Island Subaerial Interior Terrace",
                    "regime": "Central Assam Mega-Braidplain (Majuli - Tezpur)",
                    "area_km2": round(float(area_km2), 2),
                    "exclude_water": True,
                },
                "geometry": json.loads(json.dumps(majuli_geom.__geo_interface__)),
            }
        ],
    }

    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(fc, f, indent=2)
    return fc


def export_centerline_and_stations_geojson(
    spec: RiverDatumSpec,
    centerline: LineString,
    centerline_out_path: str,
    stations_out_path: str,
    spacing_m: float = 500.0,
) -> Dict[str, Any]:
    """
    Writes `centerline_out_path` and uniformly spaced `stations_out_path` GeoJSON
    files using the exact Ganga datum schema (`station_m`, `station_km`, `utm_zone`,
    `utm_epsg`, `lon`, `lat`).
    """
    coords = [(float(c[0]), float(c[1])) for c in centerline.coords]
    utm = DynamicUTMTransformer("EPSG:4326")
    total_utm_km = utm.compute_polyline_utm_length_m(coords) / 1000.0

    # Geodesic length check via pyproj Geod
    import pyproj

    geod = pyproj.Geod(ellps="WGS84")
    lons_a = [c[0] for c in coords[:-1]]
    lats_a = [c[1] for c in coords[:-1]]
    lons_b = [c[0] for c in coords[1:]]
    lats_b = [c[1] for c in coords[1:]]
    _, _, dists_m = geod.inv(lons_a, lats_a, lons_b, lats_b)
    cum_geod_m = np.concatenate([[0.0], np.cumsum(dists_m)])
    total_geod_km = float(cum_geod_m[-1]) / 1000.0

    wm_line = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    wm_pts = [wm_line.transform(lon, lat) for lon, lat in coords]
    cum_wm_m = [0.0]
    for i in range(len(wm_pts) - 1):
        cum_wm_m.append(cum_wm_m[-1] + math.hypot(wm_pts[i + 1][0] - wm_pts[i][0], wm_pts[i + 1][1] - wm_pts[i][1]))
    total_wm_km = float(cum_wm_m[-1]) / 1000.0

    # Segmented UTM cumulative chainage along vertices
    cum_utm_m = [0.0]
    for i in range(len(coords) - 1):
        p0, p1 = coords[i], coords[i + 1]
        tf = utm.get_forward_transform(0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
        x0, y0 = tf(p0[0], p0[1])
        x1, y1 = tf(p1[0], p1[1])
        cum_utm_m.append(cum_utm_m[-1] + math.hypot(x1 - x0, y1 - y0))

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

    # Generate 500 m stations monotonically along segmented UTM distance
    total_utm_m = cum_utm_m[-1]
    cum_arr = np.asarray(cum_utm_m, dtype=np.float64)
    lon_arr = np.asarray([c[0] for c in coords], dtype=np.float64)
    lat_arr = np.asarray([c[1] for c in coords], dtype=np.float64)
    wm_arr = np.asarray(cum_wm_m, dtype=np.float64)

    station_dists = np.arange(0.0, total_utm_m + 1e-6, spacing_m)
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


def validate_centerline_qa(
    centerline: LineString,
    spec: RiverDatumSpec,
    neg_ctrl_geojson: Dict[str, Any],
    max_step_m: float = 500.0,
    max_endpoint_offset_km: float = 2.0,
) -> Dict[str, Any]:
    """
    Runs mandatory static centerline QA invariants:
      1. Single LineString (`is_simple=True`, `is_valid=True`).
      2. Max consecutive UTM vertex jump <= `max_step_m`.
      3. Start & end coordinates within `max_endpoint_offset_km` of target nodes.
      4. Zero excursion into avoid boxes (Dibang/Lohit, Kherkutia Xuti, Teesta, downstream Padma).
      5. Inside Majuli bbox longitudes [94.00, 94.50], strictly routed south of Majuli
         and strictly disjoint from `neg_ctrl_geojson`.
    """
    assert centerline.geom_type == "LineString", f"Expected LineString, got {centerline.geom_type}"
    assert centerline.is_valid, "Centerline geometry is invalid"
    assert centerline.is_simple, "Centerline contains self-intersections"

    coords = [(float(c[0]), float(c[1])) for c in centerline.coords]
    utm = DynamicUTMTransformer("EPSG:4326")
    step_lengths_m: List[float] = []
    for i in range(len(coords) - 1):
        p0, p1 = coords[i], coords[i + 1]
        tf = utm.get_forward_transform(0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
        x0, y0 = tf(p0[0], p0[1])
        x1, y1 = tf(p1[0], p1[1])
        step_lengths_m.append(math.hypot(x1 - x0, y1 - y0))

    max_obs_step_m = max(step_lengths_m) if step_lengths_m else 0.0
    assert max_obs_step_m <= max_step_m, (
        f"Centerline has jump {max_obs_step_m:.1f} m > {max_step_m:.1f} m"
    )

    tf_start = utm.get_forward_transform(*spec.start_lonlat)
    sx0, sy0 = tf_start(*coords[0])
    sx_ref, sy_ref = tf_start(*spec.start_lonlat)
    start_err_km = math.hypot(sx0 - sx_ref, sy0 - sy_ref) / 1000.0
    assert start_err_km <= max_endpoint_offset_km, (
        f"Start endpoint offset {start_err_km:.3f} km > {max_endpoint_offset_km:.3f} km"
    )

    tf_end = utm.get_forward_transform(*spec.end_lonlat)
    ex0, ey0 = tf_end(*coords[-1])
    ex_ref, ey_ref = tf_end(*spec.end_lonlat)
    end_err_km = math.hypot(ex0 - ex_ref, ey0 - ey_ref) / 1000.0
    assert end_err_km <= max_endpoint_offset_km, (
        f"End endpoint offset {end_err_km:.3f} km > {max_endpoint_offset_km:.3f} km"
    )

    for b in spec.avoid_boxes_wgs84:
        bpoly = box(*b)
        assert not centerline.intersects(bpoly), (
            f"Centerline strayed into excluded zone {b}"
        )

    majuli_max_lat_obs = None
    if spec.majuli_bbox_wgs84 and spec.majuli_south_max_lat is not None:
        mlon0, _, mlon1, _ = spec.majuli_bbox_wgs84
        maj_lats = [lat for lon, lat in coords if mlon0 <= lon <= mlon1]
        assert maj_lats, "No centerline vertices inside Majuli longitude range"
        majuli_max_lat_obs = max(maj_lats)
        assert majuli_max_lat_obs < spec.majuli_south_max_lat, (
            f"Majuli centerline lat {majuli_max_lat_obs:.4f} >= {spec.majuli_south_max_lat} "
            "(risk of routing north through Kherkutia Xuti)"
        )
        maj_island_lats = [lat for lon, lat in coords if mlon0 <= lon <= 94.45]
        assert maj_island_lats, "No centerline vertices inside Majuli Island span [94.00, 94.45]"
        maj_island_max = max(maj_island_lats)
        assert maj_island_max < 27.02, (
            f"Majuli Island span centerline lat {maj_island_max:.4f} >= 27.02 "
            "(risk of routing north through Kherkutia Xuti)"
        )
        maj_west_lats = [lat for lon, lat in coords if mlon0 <= lon <= 94.32]
        assert maj_west_lats, "No centerline vertices inside central/western Majuli [94.00, 94.32]"
        maj_west_max = max(maj_west_lats)
        assert maj_west_max < 26.94, (
            f"Central/western Majuli centerline lat {maj_west_max:.4f} >= 26.94 "
            "(risk of straying onto Majuli terrace or Kherkutia Xuti)"
        )

    from shapely.geometry import shape

    neg_feats = neg_ctrl_geojson.get("features", [])
    if spec.majuli_bbox_wgs84:
        assert len(neg_feats) >= 1, "Expected >= 1 Majuli negative control polygon"
        maj_poly = shape(neg_feats[0]["geometry"])
        assert maj_poly.is_valid and not maj_poly.is_empty
        assert maj_poly.disjoint(centerline), "Majuli negative control mask intersects centerline"
    else:
        for feat in neg_feats:
            nc_poly = shape(feat["geometry"])
            assert nc_poly.is_valid and not nc_poly.is_empty
            assert nc_poly.disjoint(centerline), "Negative control mask intersects centerline"

    return {
        "is_simple": bool(centerline.is_simple),
        "is_valid": bool(centerline.is_valid),
        "num_vertices": len(coords),
        "total_utm_km": round(utm.compute_polyline_utm_length_m(coords) / 1000.0, 2),
        "max_step_m": round(max_obs_step_m, 2),
        "start_lonlat": coords[0],
        "end_lonlat": coords[-1],
        "start_offset_km": round(start_err_km, 4),
        "end_offset_km": round(end_err_km, 4),
        "majuli_south_max_lat_obs": round(float(majuli_max_lat_obs), 4) if majuli_max_lat_obs is not None else None,
        "majuli_mask_area_km2": neg_feats[0]["properties"].get("area_km2") if (spec.majuli_bbox_wgs84 and neg_feats) else None,
    }


def extract_avoid_box_negative_controls_geojson(
    spec: RiverDatumSpec,
    centerline: LineString,
    out_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds validated negative-control exclusion GeoJSON from `spec.avoid_boxes_wgs84` outside centerline clearance."""
    utm = DynamicUTMTransformer("EPSG:4326")
    safe_cl = centerline.buffer(0.015)  # Keep >= 1.5 km clearance from river mainstem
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
        c_lon, c_lat = geom.centroid.x, geom.centroid.y
        area_km2 = utm.project_geometry_to_local_utm(geom, c_lon, c_lat).area / 1e6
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
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(fc, f, indent=2)
    return fc


def update_river_config_length(
    config_yaml_path: str,
    measured_length_km: float,
) -> None:
    """Syncs `datum.reference_ground_length_km` and final regime upper bound with measured datum."""
    with open(config_yaml_path, "r", encoding="utf-8") as f:
        text = f.read()
    data = yaml.safe_load(text)
    old_len = data["datum"]["reference_ground_length_km"]
    new_len = round(float(measured_length_km), 2)
    text = text.replace(
        f"reference_ground_length_km: {old_len}",
        f"reference_ground_length_km: {new_len}",
        1,
    )
    # Ensure final regime station_end_km comfortably spans full centerline + small margin
    min_end_km = math.ceil((new_len + 20.0) / 10.0) * 10.0
    cur_end = float(data["geomorphic_regimes"][-1]["station_end_km"])
    if cur_end < min_end_km:
        text = text.replace(
            f"station_end_km: {cur_end}",
            f"station_end_km: {min_end_km:.1f}",
        )
    with open(config_yaml_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def render_static_datum_verification_plot(
    wc_tif_path: str,
    dem_vrt_path: str,
    centerline: LineString,
    stations_fc: Dict[str, Any],
    neg_ctrl_fc: Dict[str, Any],
    tiles: List[Dict[str, Any]],
    out_fig_path: str,
    copy_artifact_path: Optional[str] = None,
    spec: RiverDatumSpec = BRAHMAPUTRA_SPEC,
) -> str:
    """
    Renders a 5-panel visual verification plot for any `RiverDatumSpec`:
      Top row: Full corridor overview (WorldCover water + DEM hillshade + centerline + masks + tile plan)
      Bottom 4 panels: River-specific zoomed proof windows.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    from matplotlib.gridspec import GridSpec
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from shapely.geometry import shape

    min_lon, min_lat, max_lon, max_lat = spec.bounds_wgs84

    gdal.UseExceptions()
    ds_wc = gdal.Open(wc_tif_path, gdal.GA_ReadOnly)
    gt_wc = ds_wc.GetGeoTransform()
    wc_arr = ds_wc.ReadAsArray()
    ds_wc = None

    ds_dem = gdal.Open(dem_vrt_path, gdal.GA_ReadOnly)
    dem_ds = gdal.Warp(
        "",
        ds_dem,
        format="MEM",
        dstSRS="EPSG:4326",
        outputBounds=spec.bounds_wgs84,
        width=max(200, wc_arr.shape[1] // 4),
        height=max(200, wc_arr.shape[0] // 4),
        resampleAlg="bilinear",
    )
    dem_arr = dem_ds.ReadAsArray().astype(np.float32)
    dem_ds = None
    ds_dem = None

    def _hillshade(z: np.ndarray) -> np.ndarray:
        dy, dx = np.gradient(np.clip(z, 0.0, 4000.0))
        slope = np.arctan(np.hypot(dx, dy) / 300.0)
        aspect = np.arctan2(-dy, dx)
        az = math.radians(315.0)
        alt = math.radians(45.0)
        return np.clip(
            math.sin(alt) * np.cos(slope) + math.cos(alt) * np.sin(slope) * np.cos(az - aspect),
            0.0,
            1.0,
        )

    hs = _hillshade(dem_arr)
    wc_sub = wc_arr[::4, ::4]
    sh_h = min(hs.shape[0], wc_sub.shape[0])
    sh_w = min(hs.shape[1], wc_sub.shape[1])
    hs = hs[:sh_h, :sh_w]
    wc_sub = wc_sub[:sh_h, :sh_w]

    rgb = np.zeros((sh_h, sh_w, 3), dtype=np.float32)
    elev_norm = np.clip(np.log1p(np.maximum(0.0, dem_arr[:sh_h, :sh_w])) / 8.0, 0.0, 1.0)
    base_shade = 0.88 - 0.30 * elev_norm + 0.14 * (hs - 0.65)
    rgb[:, :, 0] = np.clip(base_shade + 0.02, 0.25, 0.96)
    rgb[:, :, 1] = np.clip(base_shade + 0.03, 0.28, 0.97)
    rgb[:, :, 2] = np.clip(base_shade - 0.02, 0.25, 0.94)
    is_w = wc_sub == 80
    rgb[is_w] = [0.22, 0.56, 0.82]

    cl_x, cl_y = centerline.xy
    neg_polys = [shape(ft["geometry"]) for ft in neg_ctrl_fc.get("features", [])]

    fig = plt.figure(figsize=(18, 12), dpi=180)
    gs = GridSpec(2, 4, height_ratios=[1.25, 1.0], hspace=0.26, wspace=0.22)

    palette = ["#1b9e77", "#7570b3", "#d95f02", "#e7298a", "#66a61e"]
    unique_crs = sorted({t["crs"] for t in tiles})
    zone_colors = {crs_s: palette[i % len(palette)] for i, crs_s in enumerate(unique_crs)}

    ax0 = fig.add_subplot(gs[0, :])
    extent_all = [min_lon, max_lon, min_lat, max_lat]
    ax0.imshow(rgb, extent=extent_all, origin="upper", aspect="auto")

    for t in tiles:
        bx0, by0, bx1, by1 = t["bbox"]
        col = zone_colors.get(t["crs"], "#333333")
        ax0.add_patch(
            Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fill=False, edgecolor=col, linewidth=1.3, linestyle="--", zorder=4)
        )
        t_num = t["label"].split("_")[1]
        ax0.text(
            0.5 * (bx0 + bx1),
            by1 + 0.03,
            f"T{t_num}",
            color=col,
            fontsize=7.5,
            fontweight="bold",
            ha="center",
            va="bottom",
            bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none", alpha=0.72),
            zorder=6,
        )

    for npg in neg_polys:
        for pg in (npg.geoms if isinstance(npg, MultiPolygon) else [npg]):
            nx_p, ny_p = pg.exterior.xy
            ax0.fill(nx_p, ny_p, facecolor="#e7298a", alpha=0.35, edgecolor="#e7298a", linewidth=1.4, zorder=5)
    ax0.plot(cl_x, cl_y, color="#ffd92f", linewidth=3.2, zorder=6)
    ax0.plot(cl_x, cl_y, color="#b10026", linewidth=1.6, zorder=7)

    for feat in stations_fc["features"]:
        skm = feat["properties"]["station_km"]
        if abs(skm % 200.0) < 0.01:
            px, py = feat["geometry"]["coordinates"]
            ax0.scatter([px], [py], c="#111111", s=24, zorder=8)
            if skm > 0:
                ax0.text(px + 0.03, py - 0.08, f"{int(round(skm))} km", fontsize=7.0, color="#111111",
                         bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none", alpha=0.72), zorder=8)

    ax0.scatter([cl_x[0], cl_x[-1]], [cl_y[0], cl_y[-1]], c=["#00a86b", "#000000"], s=65, zorder=9, edgecolors="white")
    ax0.set_xlim(min_lon - 0.05, max_lon + 0.05)
    ax0.set_ylim(min_lat - 0.05, max_lat + 0.05)
    ax0.set_title(
        f"{spec.river_name} Static Datum & Tile Coverage ({len(tiles)} Tiles)",
        fontsize=12.5,
        fontweight="bold",
        pad=10,
    )
    ax0.set_xlabel("Longitude (°)")
    ax0.set_ylabel("Latitude (°)")

    legend_handles = [
        Line2D([0], [0], color="#b10026", lw=2.2, label="Oriented Mainstem Centerline (300 m step)"),
        Patch(facecolor="#e7298a", alpha=0.38, edgecolor="#e7298a", label="Negative Control Exclusion Masks"),
        Patch(facecolor=(0.22, 0.56, 0.82), label="ESA WorldCover Permanent Water (Class 80)"),
    ] + [
        Line2D([0], [0], color=zone_colors[crs_s], lw=1.5, ls="--", label=f"Tile BBox {crs_s}")
        for crs_s in unique_crs
    ]
    ax0.legend(handles=legend_handles, loc="lower right", fontsize=8.0, framealpha=0.92, ncol=2)

    zooms = spec.proof_zooms or [
        ("Zoom 1: Headwaters", (cl_x[0] - 0.3, cl_y[0] - 0.3, cl_x[0] + 0.3, cl_y[0] + 0.3), (cl_x[0], cl_y[0]), "Start"),
        ("Zoom 2: Upper-Mid", (cl_x[len(cl_x)//3] - 0.3, cl_y[len(cl_y)//3] - 0.3, cl_x[len(cl_x)//3] + 0.3, cl_y[len(cl_y)//3] + 0.3), (cl_x[len(cl_x)//3], cl_y[len(cl_y)//3]), "Upper-Mid"),
        ("Zoom 3: Lower-Mid", (cl_x[2*len(cl_x)//3] - 0.3, cl_y[2*len(cl_y)//3] - 0.3, cl_x[2*len(cl_x)//3] + 0.3, cl_y[2*len(cl_y)//3] + 0.3), (cl_x[2*len(cl_x)//3], cl_y[2*len(cl_y)//3]), "Lower-Mid"),
        ("Zoom 4: Terminus", (cl_x[-1] - 0.3, cl_y[-1] - 0.3, cl_x[-1] + 0.3, cl_y[-1] + 0.3), (cl_x[-1], cl_y[-1]), "End"),
    ]

    for col_i, (title, zb, pt_lbl, txt_lbl) in enumerate(zooms):
        ax = fig.add_subplot(gs[1, col_i])
        zx0, zy0, zx1, zy1 = zb
        c0 = max(0, int((zx0 - gt_wc[0]) / gt_wc[1]))
        c1 = min(wc_arr.shape[1], int((zx1 - gt_wc[0]) / gt_wc[1]))
        r0 = max(0, int((zy1 - gt_wc[3]) / gt_wc[5]))
        r1 = min(wc_arr.shape[0], int((zy0 - gt_wc[3]) / gt_wc[5]))
        zsub = wc_arr[r0:r1, c0:c1]
        zrgb = np.full((zsub.shape[0], zsub.shape[1], 3), 0.93, dtype=np.float32)
        zrgb[zsub == 80] = [0.20, 0.54, 0.82]
        zrgb[zsub == 60] = [0.85, 0.80, 0.68]
        zrgb[(zsub == 10) | (zsub == 30) | (zsub == 40)] = [0.82, 0.89, 0.78]

        ax.imshow(zrgb, extent=[zx0, zx1, zy0, zy1], origin="upper", aspect="auto")
        for npg in neg_polys:
            for pg in (npg.geoms if isinstance(npg, MultiPolygon) else [npg]):
                nx_p, ny_p = pg.exterior.xy
                ax.fill(nx_p, ny_p, facecolor="#e7298a", alpha=0.35, edgecolor="#e7298a", linewidth=1.6, zorder=5)
        ax.plot(cl_x, cl_y, color="#ffd92f", linewidth=3.2, zorder=6)
        ax.plot(cl_x, cl_y, color="#b10026", linewidth=1.6, zorder=7)
        ax.scatter([pt_lbl[0]], [pt_lbl[1]], c="#111111", s=45, zorder=9, edgecolors="white")
        ax.set_xlim(zx0, zx1)
        ax.set_ylim(zy0, zy1)
        ax.set_title(title, fontsize=10, fontweight="bold")
        ax.set_xlabel("Lon (°)", fontsize=8.5)
        if col_i == 0:
            ax.set_ylabel("Lat (°)", fontsize=8.5)
        ax.tick_params(labelsize=8)

    fig.suptitle(
        f"Static Datum Verification — {spec.river_name} Centerline, Exclusion Masks & Tile Plan",
        fontsize=14,
        fontweight="bold",
        y=0.985,
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_fig_path)), exist_ok=True)
    fig.savefig(out_fig_path, dpi=180, bbox_inches="tight")
    plt.close(fig)

    if copy_artifact_path:
        import shutil

        os.makedirs(os.path.dirname(os.path.abspath(copy_artifact_path)), exist_ok=True)
        shutil.copy2(out_fig_path, copy_artifact_path)

    return out_fig_path


def build_river_static_assets(
    river_id: str,
    repo_root: str = REPO_ROOT,
    artifact_fig_path: Optional[str] = None,
    tile_length_km: float = 60.0,
    overlap_km: float = 6.0,
) -> Dict[str, Any]:
    """Orchestrates end-to-end automated static datum creation and QA for any `RIVER_SPECS` river."""
    spec = RIVER_SPECS[river_id]
    dem_cache_dir = os.path.join(repo_root, "DEM_Cache")
    wc_tif = os.path.join(dem_cache_dir, f"{spec.river_id}_worldcover_100m.tif")
    dem_vrt = os.path.join(repo_root, spec.dem_vrt_rel)
    cl_path = os.path.join(repo_root, spec.centerline_out_rel)
    st_path = os.path.join(repo_root, spec.stations_out_rel)
    neg_path = os.path.join(repo_root, spec.neg_ctrl_out_rel)
    cfg_path = os.path.join(repo_root, spec.config_yaml_rel)
    fig_path = os.path.join(repo_root, "outputs", "figures", f"{spec.river_id}_static_datum_verification.png")

    print(f"[{spec.river_id}] 1. Ensuring ESA WorldCover 100 m hydrography mosaic...", flush=True)
    ensure_worldcover_water_mosaic(spec.bounds_wgs84, wc_tif, res_deg=0.001)

    print(f"[{spec.river_id}] 2. Extracting initial hydrographic mainstem centerline...", flush=True)
    cl_initial = extract_hydrographic_mainstem_centerline(
        wc_tif_path=wc_tif,
        spec=spec,
        dem_vrt_path=dem_vrt if os.path.exists(dem_vrt) else None,
        stride=3,
        resample_spacing_m=300.0,
    )

    print(f"[{spec.river_id}] 3. Fetching/building Copernicus GLO-30 corridor DEM VRT...", flush=True)
    _, dem_tiles = ensure_corridor_dem_vrt(
        guide_line_wgs84=cl_initial,
        dem_vrt_path=dem_vrt,
        cache_dir=dem_cache_dir,
        mirror_vrt_paths=None,
        buffer_deg=0.25,
        max_workers=6,
    )

    print(f"[{spec.river_id}] 4. Re-verifying upstream->downstream orientation against DEM mosaic...", flush=True)
    oriented_coords = enforce_upstream_to_downstream(
        list(cl_initial.coords),
        dem_vrt_path=dem_vrt,
        expected_flow_vector=spec.expected_flow_vector,
        expected_flow_direction_deg=spec.expected_flow_direction_deg,
        num_samples=60,
    )
    centerline = LineString(oriented_coords)

    print(f"[{spec.river_id}] 5. Writing centerline and 500 m stations GeoJSONs...", flush=True)
    geom_stats = export_centerline_and_stations_geojson(spec, centerline, cl_path, st_path, spacing_m=500.0)

    print(f"[{spec.river_id}] 6. Building negative control exclusion masks...", flush=True)
    if spec.majuli_bbox_wgs84:
        neg_fc = extract_majuli_negative_control_geojson(
            wc_tif_path=wc_tif,
            centerline=centerline,
            bbox_wgs84=spec.majuli_bbox_wgs84,
            out_path=neg_path,
        )
    else:
        neg_fc = extract_avoid_box_negative_controls_geojson(
            spec=spec,
            centerline=centerline,
            out_path=neg_path,
        )

    print(f"[{spec.river_id}] 7. Running mandatory static datum QA gate...", flush=True)
    qa_report = validate_centerline_qa(centerline, spec, neg_fc)

    print(f"[{spec.river_id}] 8. Syncing {spec.config_yaml_rel} length & generating tiles...", flush=True)
    update_river_config_length(cfg_path, geom_stats["total_utm_km"])
    cfg = load_river_config(spec.river_id, repo_root=repo_root)
    tiles = generate_corridor_tiles(cfg, tile_length_km=tile_length_km, overlap_km=overlap_km)

    with open(st_path, "r", encoding="utf-8") as f:
        stations_fc = json.load(f)

    print(f"[{spec.river_id}] 9. Rendering 5-panel verification figure...", flush=True)
    render_static_datum_verification_plot(
        wc_tif_path=wc_tif,
        dem_vrt_path=dem_vrt,
        centerline=centerline,
        stations_fc=stations_fc,
        neg_ctrl_fc=neg_fc,
        tiles=tiles,
        out_fig_path=fig_path,
        copy_artifact_path=artifact_fig_path,
        spec=spec,
    )

    return {
        "river_id": spec.river_id,
        "centerline_geojson": cl_path,
        "stations_geojson": st_path,
        "negative_control_geojson": neg_path,
        "dem_vrt": dem_vrt,
        "dem_tile_count": len(dem_tiles),
        "worldcover_tif": wc_tif,
        "verification_figure": fig_path,
        "num_corridor_tiles": len(tiles),
        "geom_stats": geom_stats,
        "qa_report": qa_report,
    }


def build_brahmaputra_static_assets(
    repo_root: str = REPO_ROOT,
    artifact_fig_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Backwards-compatible Brahmaputra static asset entry point."""
    wc_tif = os.path.join(repo_root, "DEM_Cache", "brahmaputra_worldcover_100m.tif")
    res = build_river_static_assets(
        river_id="brahmaputra_jamuna",
        repo_root=repo_root,
        artifact_fig_path=artifact_fig_path,
        tile_length_km=150.0,
        overlap_km=15.0,
    )
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Build & validate global river static datum assets.")
    parser.add_argument("--river", default="brahmaputra_jamuna", choices=sorted(RIVER_SPECS.keys()))
    parser.add_argument("--tile-length-km", type=float, default=60.0)
    parser.add_argument("--overlap-km", type=float, default=6.0)
    parser.add_argument("--artifact-fig", default=None, help="Optional artifact directory copy path for verification PNG")
    args = parser.parse_args()

    res = build_river_static_assets(
        river_id=args.river,
        repo_root=REPO_ROOT,
        artifact_fig_path=args.artifact_fig,
        tile_length_km=args.tile_length_km,
        overlap_km=args.overlap_km,
    )
    print("\n=== STATIC DATUM BUILD COMPLETE ===")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
