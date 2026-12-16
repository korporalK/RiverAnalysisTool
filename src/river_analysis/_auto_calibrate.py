# -*- coding: utf-8 -*-
"""
river_analysis._auto_calibrate
==============================

Pure-Python (ZERO ArcPy) dynamic geomorphic regime discovery.
Automatically profiles channel width, braidbelt spread, braiding index, and
optional DEM valley confinement along any river guide polyline to calibrate
scale-invariant ``GeomorphicRegimeConfig`` parameters without manual YAML tuning.
"""

from __future__ import annotations

import logging
import math
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.strtree import STRtree

from river_analysis._polygon_engine import _build_guide_station_kdtree, _query_stations_fast
from river_analysis._terrain import detect_valley_confinement, is_virtual_or_remote_dem
from river_analysis.config import GeomorphicRegimeConfig, RiverConfig

logger = logging.getLogger(__name__)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(float(lo), min(float(hi), float(val)))


def _select_corridor_water_polys(
    guide_line: LineString,
    raw_water_polys: Sequence[Polygon],
    max_scan_hw_m: float = 15_000.0,
) -> List[Polygon]:
    """Select mainstem-connected and nearby anabranch water polygons for unbiased profiling."""
    valid_polys = [p for p in raw_water_polys if p is not None and not p.is_empty and p.area > 0.0]
    if not valid_polys:
        return []

    g_simp = guide_line.simplify(100.0, preserve_topology=False) if guide_line.length > 5000.0 else guide_line
    envelopes = [p.envelope for p in valid_polys]
    tree = STRtree(valid_polys)
    env_tree = STRtree(envelopes)
    core_seed_buf = g_simp.buffer(2000.0, quad_segs=1)
    outer_cap_buf = g_simp.buffer(max_scan_hw_m, quad_segs=1)

    seed_indices = set(int(i) for i in tree.query(core_seed_buf, predicate="intersects"))
    # Include major channel segments up to 6 km from possibly outdated guide line
    broad_buf = g_simp.buffer(min(max_scan_hw_m, 6000.0), quad_segs=1)
    for idx in tree.query(broad_buf, predicate="intersects"):
        i = int(idx)
        if valid_polys[i].area >= 250_000.0:
            seed_indices.add(i)

    if not seed_indices:
        return [
            valid_polys[int(i)]
            for i in tree.query(outer_cap_buf, predicate="intersects")
        ]

    # 2-hop anabranch expansion (within 2500 m) using lightweight envelopes bounded inside outer_cap_buf
    in_corridor = set(int(i) for i in env_tree.query(outer_cap_buf, predicate="intersects"))
    accepted = set(seed_indices) & in_corridor
    frontier = list(accepted)
    for _ in range(2):
        if not frontier:
            break
        frontier_envs = [envelopes[i] for i in frontier]
        pairs = env_tree.query(frontier_envs, predicate="dwithin", distance=2500.0)
        next_frontier: List[int] = []
        if pairs.size > 0:
            for cand_idx in np.unique(pairs[1]).tolist():
                c_i = int(cand_idx)
                if c_i in in_corridor and c_i not in accepted:
                    accepted.add(c_i)
                    next_frontier.append(c_i)
        frontier = next_frontier

    return [valid_polys[i] for i in sorted(accepted)]


def _extract_ray_segments(geom: Any) -> List[LineString]:
    if geom is None or geom.is_empty:
        return []
    gt = geom.geom_type
    if gt == "LineString":
        return [geom] if geom.length > 0.0 else []
    if gt in ("MultiLineString", "GeometryCollection"):
        out: List[LineString] = []
        for sub in geom.geoms:
            out.extend(_extract_ray_segments(sub))
        return out
    return []


def auto_calibrate_geomorphic_regimes(
    guide_line: LineString,
    raw_water_polys: Sequence[Polygon],
    *,
    dem_path: Optional[str] = None,
    metric_crs: Optional[Any] = None,
    scale_ground: float = 1.0,
    base_cfg: Optional[RiverConfig] = None,
    segment_km: Optional[float] = None,
) -> Tuple[RiverConfig, Dict[str, Any]]:
    """
    Discover scale-invariant geomorphic regimes automatically from ``(guide_line,
    raw_water_polys, dem_path)`` in projected metric coordinates.

    Returns ``(updated_cfg, summary_dict)``.
    """
    if base_cfg is None:
        raise ValueError("base_cfg must be provided to auto_calibrate_geomorphic_regimes.")
    if guide_line is None or guide_line.is_empty or guide_line.length <= 0.0:
        return base_cfg, {"calibrated": False, "reason": "empty_guide"}

    existing_hw = max((float(r.corridor_half_width_m) for r in base_cfg.geomorphic_regimes), default=10_000.0)
    scan_hw = max(12_000.0, min(20_000.0, existing_hw * 1.25))
    main_polys = _select_corridor_water_polys(guide_line, raw_water_polys, max_scan_hw_m=scan_hw)
    if not main_polys:
        return base_cfg, {"calibrated": False, "reason": "no_corridor_water_polygons"}

    main_tree = STRtree(main_polys)
    g_tree, g_stns = _build_guide_station_kdtree(guide_line, step_m=50.0)

    total_len_m = float(guide_line.length)
    sample_step_m = _clamp(total_len_m / 400.0, 100.0, 2000.0)
    n_samples = max(5, int(math.floor(total_len_m / sample_step_m)) + 1)
    sample_s = np.linspace(0.0, total_len_m, n_samples)

    stn_list: List[float] = []
    w_wet_list: List[float] = []
    hw_obs_list: List[float] = []
    threads_list: List[float] = []

    half_win = min(150.0, 0.05 * total_len_m)
    for s_m in sample_s.tolist():
        p_c = guide_line.interpolate(s_m)
        p_a = guide_line.interpolate(max(0.0, s_m - half_win))
        p_b = guide_line.interpolate(min(total_len_m, s_m + half_win))
        dx = p_b.x - p_a.x
        dy = p_b.y - p_a.y
        norm = math.hypot(dx, dy)
        if norm < 1e-6:
            continue
        nx, ny = -dy / norm, dx / norm
        ray = LineString([
            (p_c.x - nx * scan_hw, p_c.y - ny * scan_hw),
            (p_c.x + nx * scan_hw, p_c.y + ny * scan_hw),
        ])
        hits = main_tree.query(ray, predicate="intersects")
        if len(hits) == 0:
            continue

        segs_at_s: List[LineString] = []
        for idx in hits:
            poly = main_polys[int(idx)]
            inter = ray.intersection(poly)
            for seg in _extract_ray_segments(inter):
                mid_xy = np.asarray([[0.5 * (seg.coords[0][0] + seg.coords[-1][0]),
                                      0.5 * (seg.coords[0][1] + seg.coords[-1][1])]], dtype=np.float64)
                seg_s = float(_query_stations_fast(g_tree, g_stns, mid_xy)[0])
                # Ignore segments wrapped from a distant bend on tortuous rivers
                if abs(seg_s - s_m) <= max(2.5 * scan_hw, 15_000.0):
                    segs_at_s.append(seg)

        if not segs_at_s:
            continue

        w_wet = sum(seg.length for seg in segs_at_s)
        lat_dists = []
        n_threads = 0
        for seg in segs_at_s:
            if seg.length >= 15.0:
                n_threads += 1
            for cx, cy in (seg.coords[0][:2], seg.coords[-1][:2]):
                lat_dists.append(abs((cx - p_c.x) * nx + (cy - p_c.y) * ny))
        hw_obs = max(lat_dists) if lat_dists else 0.5 * w_wet

        stn_list.append(s_m)
        w_wet_list.append(w_wet)
        hw_obs_list.append(hw_obs)
        threads_list.append(float(max(1, n_threads)))

    if not stn_list:
        return base_cfg, {"calibrated": False, "reason": "no_ray_water_hits"}

    stn_arr = np.asarray(stn_list, dtype=np.float64)
    w_arr = np.asarray(w_wet_list, dtype=np.float64)
    hw_arr = np.asarray(hw_obs_list, dtype=np.float64)
    thr_arr = np.asarray(threads_list, dtype=np.float64)

    relief_arr = np.zeros_like(stn_arr)
    has_dem_relief = False
    if dem_path and is_virtual_or_remote_dem(str(dem_path)):
        try:
            rel_info = detect_valley_confinement(
                guide_line=guide_line,
                dem_path=str(dem_path),
                proj_crs=metric_crs or "EPSG:3857",
                sample_interval_m=max(500.0, sample_step_m),
                channel_width_m=lambda s_q: float(np.interp(s_q, stn_arr, w_arr)),
            )
            dem_stns = rel_info.get("stations_m")
            dem_rels = rel_info.get("station_relief_m")
            if dem_stns and dem_rels and len(dem_stns) == len(dem_rels):
                d_s = np.asarray(dem_stns, dtype=np.float64)
                d_r = np.asarray(dem_rels, dtype=np.float64)
                ord_i = np.argsort(d_s)
                relief_arr = np.interp(stn_arr, d_s[ord_i], d_r[ord_i])
                has_dem_relief = True
        except Exception as exc:
            logger.warning("Auto-calibration DEM confinement profile skipped (%s)", exc)

    if segment_km is not None and float(segment_km) > 0.0:
        seg_m = float(segment_km) * 1000.0
    else:
        seg_m = _clamp(total_len_m / 12.0, 25_000.0, 100_000.0)
    n_segs = max(1, int(math.ceil(total_len_m / seg_m)))

    raw_bins: List[Dict[str, Any]] = []
    global_w_p75 = float(np.percentile(w_arr, 75))
    global_hw_p90 = float(np.percentile(hw_arr, 90))
    for k in range(n_segs):
        b0 = k * seg_m
        b1 = total_len_m if k == (n_segs - 1) else (k + 1) * seg_m
        mask = (stn_arr >= b0) & (stn_arr <= b1 if k == n_segs - 1 else stn_arr < b1)
        if np.any(mask):
            w_act = float(np.percentile(w_arr[mask], 75))
            hw_p90 = float(np.percentile(hw_arr[mask], 90))
            thr_p75 = float(np.percentile(thr_arr[mask], 75))
            rel_med = float(np.median(relief_arr[mask])) if has_dem_relief else 0.0
        else:
            w_act = global_w_p75
            hw_p90 = global_hw_p90
            thr_p75 = 1.0
            rel_med = 0.0

        if rel_med >= 50.0:
            conf_type = "confined"
            is_gorge = True
        elif rel_med >= 25.0:
            conf_type = "semi_confined"
            is_gorge = False
        elif thr_p75 >= 1.8 or hw_p90 >= 2500.0:
            conf_type = "braided"
            is_gorge = False
        else:
            conf_type = "alluvial"
            is_gorge = False

        if conf_type == "confined":
            hw_val = _clamp(max(1200.0, 1.40 * hw_p90 + 400.0), 1200.0, 4500.0)
            braid_gap = _clamp(0.35 * hw_p90, 300.0, 600.0)
            clos_long = _clamp(0.15 * w_act, 60.0, 80.0)
            clos_lat = _clamp(0.05 * w_act, 20.0, 30.0)
            bridge_w = _clamp(0.30 * w_act, 100.0, 250.0)
        elif conf_type == "braided":
            hw_val = _clamp(max(2500.0, 1.35 * hw_p90 + 1000.0), 2500.0, 15000.0)
            braid_gap = _clamp(0.40 * hw_p90, 500.0, 3500.0)
            clos_long = _clamp(0.15 * w_act, 60.0, 220.0)
            clos_lat = _clamp(0.05 * w_act, 20.0, 80.0)
            bridge_w = _clamp(0.30 * w_act, 120.0, 650.0)
        else:
            hw_val = _clamp(max(1500.0, 1.35 * hw_p90 + 600.0), 1500.0, 10000.0)
            braid_gap = _clamp(0.35 * hw_p90, 400.0, 2500.0)
            clos_long = _clamp(0.15 * w_act, 60.0, 200.0)
            clos_lat = _clamp(0.05 * w_act, 20.0, 70.0)
            bridge_w = _clamp(0.30 * w_act, 120.0, 600.0)

        raw_bins.append({
            "b0_m": b0,
            "b1_m": b1,
            "confinement_type": conf_type,
            "is_mountain_gorge": is_gorge,
            "corridor_half_width_m": round(hw_val, 1),
            "max_braid_proximity_m": round(_clamp(0.25 * hw_val, 300.0, 2500.0), 1),
            "max_braid_gap_m": round(braid_gap, 1),
            "max_braid_dist_from_guide_m": round(_clamp(0.85 * hw_val, 800.0, 12000.0), 1),
            "macro_loop_departure_ceiling_m": round(_clamp(1.15 * hw_val, 1500.0, 16000.0), 1),
            "closing_longitudinal_m": round(clos_long, 1),
            "closing_lateral_m": round(clos_lat, 1),
            "max_island_area_m2": round(_clamp(1.2 * (w_act ** 2), 250_000.0, 35_000_000.0), 1),
            "bridge_width_m": round(bridge_w, 1),
            "step2_max_prox_m": round(hw_val, 1),
            "w_active_m": round(w_act, 1),
            "hw_p90_m": round(hw_p90, 1),
            "relief_med_m": round(rel_med, 1),
        })

    # Merge neighboring bins with matching confinement type and comparable half-width (within 25%)
    merged_bins: List[Dict[str, Any]] = []
    for rb in raw_bins:
        if not merged_bins:
            merged_bins.append(dict(rb))
            continue
        prev = merged_bins[-1]
        same_type = prev["confinement_type"] == rb["confinement_type"]
        hw_hi = max(prev["corridor_half_width_m"], rb["corridor_half_width_m"], 1.0)
        hw_diff_rel = abs(prev["corridor_half_width_m"] - rb["corridor_half_width_m"]) / hw_hi
        if same_type and hw_diff_rel <= 0.25:
            prev["b1_m"] = rb["b1_m"]
            for fld in (
                "corridor_half_width_m",
                "max_braid_proximity_m",
                "max_braid_gap_m",
                "max_braid_dist_from_guide_m",
                "macro_loop_departure_ceiling_m",
                "closing_longitudinal_m",
                "closing_lateral_m",
                "max_island_area_m2",
                "bridge_width_m",
                "step2_max_prox_m",
                "w_active_m",
                "hw_p90_m",
            ):
                prev[fld] = round(max(prev[fld], rb[fld]), 1)
            prev["relief_med_m"] = round(0.5 * (prev["relief_med_m"] + rb["relief_med_m"]), 1)
        else:
            merged_bins.append(dict(rb))

    regimes: List[GeomorphicRegimeConfig] = []
    sg = float(scale_ground) if float(scale_ground) > 0.0 else 1.0
    for idx, mb in enumerate(merged_bins):
        s0_km = 0.0 if idx == 0 else round(mb["b0_m"] * sg / 1000.0, 3)
        s1_km = float("inf") if idx == (len(merged_bins) - 1) else round(mb["b1_m"] * sg / 1000.0, 3)
        if not math.isinf(s1_km) and s1_km <= s0_km:
            continue
        regimes.append(
            GeomorphicRegimeConfig(
                name=f"Auto Reach {idx + 1} ({mb['confinement_type']})",
                station_start_km=s0_km,
                station_end_km=s1_km,
                confinement_type=mb["confinement_type"],
                corridor_half_width_m=float(mb["corridor_half_width_m"]),
                max_braid_proximity_m=float(mb["max_braid_proximity_m"]),
                max_braid_gap_m=float(mb["max_braid_gap_m"]),
                max_braid_dist_from_guide_m=float(mb["max_braid_dist_from_guide_m"]),
                macro_loop_departure_ceiling_m=float(mb["macro_loop_departure_ceiling_m"]),
                closing_longitudinal_m=float(mb["closing_longitudinal_m"]),
                closing_lateral_m=float(mb["closing_lateral_m"]),
                max_island_area_m2=float(mb["max_island_area_m2"]),
                bridge_width_m=float(mb["bridge_width_m"]),
                step2_max_prox_m=float(mb["step2_max_prox_m"]),
                is_mountain_gorge=bool(mb["is_mountain_gorge"]),
            )
        )

    if not regimes:
        return base_cfg, {"calibrated": False, "reason": "empty_regimes"}

    # Ensure max_transect_channel_width_m never truncates calibrated braidbelt
    max_calib_hw = max(r.corridor_half_width_m for r in regimes)
    new_spatial = replace(
        base_cfg.spatial_filters,
        max_transect_channel_width_m=max(float(base_cfg.spatial_filters.max_transect_channel_width_m), 2.2 * max_calib_hw),
    )
    updated_cfg = replace(base_cfg, geomorphic_regimes=regimes, spatial_filters=new_spatial)

    summary = {
        "calibrated": True,
        "n_samples": len(stn_list),
        "n_corridor_water_polys": len(main_polys),
        "has_dem_relief": has_dem_relief,
        "regimes": [
            {
                "name": r.name,
                "start_km": r.station_start_km,
                "end_km": (None if math.isinf(r.station_end_km) else r.station_end_km),
                "confinement_type": r.confinement_type,
                "corridor_half_width_m": r.corridor_half_width_m,
                "max_braid_gap_m": r.max_braid_gap_m,
                "bridge_width_m": r.bridge_width_m,
                "max_island_area_m2": r.max_island_area_m2,
                "is_mountain_gorge": r.is_mountain_gorge,
            }
            for r in regimes
        ],
    }
    return updated_cfg, summary
