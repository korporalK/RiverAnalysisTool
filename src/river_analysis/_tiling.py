# -*- coding: utf-8 -*-
"""
river_analysis._tiling
======================

Pure-Python (ZERO ArcPy, ZERO WorldCover) corridor tiling helpers for slicing
a user-supplied guide polyline into overlapping UTM-aligned processing tiles.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from shapely.geometry import LineString

from river_analysis.config import RiverConfig
from river_analysis.crs import DynamicUTMTransformer


def load_centerline_coords_wgs84(centerline_path: str) -> List[Tuple[float, float]]:
    """Loads WGS84 `(lon, lat)` vertices from a guide polyline GeoJSON file."""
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
    """Slices a polyline vertex sequence between cumulative UTM station bounds."""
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


def generate_corridor_tiles_from_coords(
    coords: Sequence[Tuple[float, float]],
    tile_length_km: float = 120.0,
    overlap_km: float = 10.0,
    buffer_margin_m: float = 2000.0,
    corridor_buffer_km: Optional[float] = None,
    cfg: Optional[RiverConfig] = None,
) -> List[Dict[str, Any]]:
    """Partitions WGS84 `(lon, lat)` vertices into overlapping UTM-aligned corridor tiles."""
    if tile_length_km <= 0.0:
        raise ValueError(f"tile_length_km must be > 0, got {tile_length_km}")
    if overlap_km < 0.0 or overlap_km >= tile_length_km:
        raise ValueError(f"overlap_km ({overlap_km}) must satisfy 0 <= overlap_km < tile_length_km ({tile_length_km})")

    pts = [(float(c[0]), float(c[1])) for c in coords]
    if len(pts) < 2:
        raise ValueError("Guide polyline has < 2 vertices for corridor tiling.")

    utm_tf = DynamicUTMTransformer("EPSG:4326")
    cum_utm_m: List[float] = [0.0]
    for i in range(len(pts) - 1):
        p1, p2 = pts[i], pts[i + 1]
        tf = utm_tf.get_forward_transform(0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]))
        x1, y1 = tf(p1[0], p1[1])
        x2, y2 = tf(p2[0], p2[1])
        cum_utm_m.append(cum_utm_m[-1] + math.hypot(x2 - x1, y2 - y1))

    total_m = cum_utm_m[-1]
    if total_m <= 1e-6:
        raise ValueError("Guide polyline has zero metric length for corridor tiling.")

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
        sub_coords = _slice_centerline_by_distance(pts, cum_utm_m, s_start, s_end)
        mid_pt = sub_coords[len(sub_coords) // 2]

        if corridor_buffer_km is not None:
            half_width_m = float(corridor_buffer_km) * 1000.0
        elif cfg is not None and cfg.geomorphic_regimes:
            overlapping_regimes = [
                r for r in cfg.geomorphic_regimes if r.station_end_m > s_start and r.station_start_m < s_end
            ]
            if not overlapping_regimes:
                overlapping_regimes = [cfg.get_regime_at_station(0.5 * (s_start + s_end))]
            half_width_m = max(r.corridor_half_width_m for r in overlapping_regimes) + buffer_margin_m
        else:
            half_width_m = 10_000.0 + float(buffer_margin_m)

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


def generate_corridor_tiles(
    cfg: RiverConfig,
    tile_length_km: float = 120.0,
    overlap_km: float = 10.0,
    buffer_margin_m: float = 2000.0,
    corridor_buffer_km: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Partitions a river's oriented WGS84 guide polyline into overlapping corridor tiles."""
    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    coords = load_centerline_coords_wgs84(cl_path)
    return generate_corridor_tiles_from_coords(
        coords,
        tile_length_km=tile_length_km,
        overlap_km=overlap_km,
        buffer_margin_m=buffer_margin_m,
        corridor_buffer_km=corridor_buffer_km,
        cfg=cfg,
    )
