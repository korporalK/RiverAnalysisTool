# -*- coding: utf-8 -*-
"""
river_analysis.change
=====================

Tools 1 & 2: Pure-Python (ZERO ArcPy) River Bank Change Analysis (`analyze_bank_change`),
Custom Period Change Calculator (`calculate_custom_period_change`), and Fixed-Datum
500 m Station Migration (`compute_fixed_datum_migration`).
"""

from __future__ import annotations

import datetime
import json
import math
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
import pyproj
import shapely
from scipy.stats import linregress
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import substring, transform as shp_transform, unary_union
from shapely.strtree import STRtree

from river_analysis.crs import DynamicUTMTransformer
from river_analysis.io import (
    VectorLayer,
    get_crs,
    parse_date_value,
    parse_linear_unit,
    read_vector,
    write_vector,
)


@dataclass
class BankChangeResult:
    """Structured result from `analyze_bank_change` (Tool 1)."""

    transects_path: str
    baseline_path: Optional[str]
    intersects_path: Optional[str]
    n_transects: int
    years: List[int]
    crs_epsg: Optional[int]
    morphometry: Dict[str, float]
    transects_df: pd.DataFrame = field(repr=False, default_factory=pd.DataFrame)

    @property
    def transect_count(self) -> int:
        return self.n_transects


def _to_single_line(geom: Any) -> LineString:
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        return max(geom.geoms, key=lambda g: g.length)
    raise ValueError(f"Expected LineString or MultiLineString, got {type(geom).__name__}")


def _merge_lines_to_single(geoms: Sequence[Any]) -> Optional[LineString]:
    valid = [g for g in geoms if g is not None and not g.is_empty]
    if not valid:
        return None
    parts: List[LineString] = []
    for g in valid:
        if isinstance(g, LineString):
            parts.append(g)
        elif isinstance(g, MultiLineString):
            parts.extend(list(g.geoms))
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    merged = shapely.ops.linemerge(parts)
    if isinstance(merged, LineString):
        return merged
    if isinstance(merged, MultiLineString):
        # Join parts sequentially in order if disconnected
        coords: List[Tuple[float, float]] = []
        for p in merged.geoms:
            coords.extend(list(p.coords))
        return LineString(coords)
    return parts[0]


def smooth_polyline_paek(
    geom: Union[LineString, MultiLineString],
    tolerance_m: float,
) -> Union[LineString, MultiLineString]:
    """
    Pure-Python PAEK-equivalent smoothing (Polynomial Approximation with Exponential
    Kernel / endpoint-preserving weighted smoothing over sliding arc-length window).
    """
    if geom is None or geom.is_empty or float(tolerance_m) <= 0.0:
        return geom
    if isinstance(geom, MultiLineString):
        return MultiLineString([smooth_polyline_paek(g, tolerance_m) for g in geom.geoms])
    if not isinstance(geom, LineString):
        return geom
    total_len = float(geom.length)
    if total_len <= 1.0 or len(geom.coords) < 3:
        return geom

    # Resample along arc length for uniform kernel weighting
    step = max(10.0, min(100.0, total_len / 5000.0 if total_len > 50000.0 else max(10.0, tolerance_m / 20.0)))
    n_pts = max(5, min(8000, int(math.ceil(total_len / step)) + 1))
    s_grid = np.linspace(0.0, total_len, n_pts)
    pts = np.asarray([geom.interpolate(float(s)).coords[0][:2] for s in s_grid], dtype=np.float64)

    sigma_steps = max(1.0, (float(tolerance_m) * 0.25) / max(total_len / (n_pts - 1), 1.0))
    k_half = min(n_pts // 2, max(2, int(round(3.0 * sigma_steps))))
    if k_half < 2 or len(pts) <= 4:
        return geom

    kx = np.arange(-k_half, k_half + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (kx / sigma_steps) ** 2)
    kernel /= kernel.sum()

    pad = np.pad(pts, ((k_half, k_half), (0, 0)), mode="edge")
    sm_x = np.convolve(pad[:, 0], kernel, mode="valid")
    sm_y = np.convolve(pad[:, 1], kernel, mode="valid")

    taper_n = max(2.0, min(8.0, float(n_pts) * 0.1))
    idx = np.arange(n_pts, dtype=np.float64)
    taper = np.minimum(1.0, idx / taper_n) * np.minimum(1.0, (n_pts - 1.0 - idx) / taper_n)
    out_x = taper * sm_x + (1.0 - taper) * pts[:, 0]
    out_y = taper * sm_y + (1.0 - taper) * pts[:, 1]
    out_x[0], out_y[0] = pts[0, 0], pts[0, 1]
    out_x[-1], out_y[-1] = pts[-1, 0], pts[-1, 1]

    out_line = LineString(list(zip(out_x.tolist(), out_y.tolist())))
    simp_tol = max(0.5, min(10.0, float(tolerance_m) * 0.002))
    return out_line.simplify(simp_tol, preserve_topology=True)


def _select_most_recent_geoms(vl: VectorLayer, date_field: str) -> Tuple[List[LineString], datetime.date]:
    latest_date: Optional[datetime.date] = None
    grouped: Dict[datetime.date, List[LineString]] = defaultdict(list)
    for geom, rec in zip(vl.geometries, vl.records):
        if geom is None or geom.is_empty:
            continue
        d = parse_date_value(rec.get(date_field))
        if d is None:
            continue
        grouped[d].append(_to_single_line(geom))
        if latest_date is None or d > latest_date:
            latest_date = d
    if latest_date is None or not grouped:
        raise ValueError(f"Could not find any valid dates in date field {date_field!r}.")
    return grouped[latest_date], latest_date


def auto_detect_optimal_morphometry(
    left_vl: Optional[VectorLayer],
    right_vl: Optional[VectorLayer],
    date_field: str,
) -> Dict[str, float]:
    """
    Auto-detects baseline offset, smoothing tolerances, and transect length from
    the historical migration corridor width (exact parity with Tool 1).
    """
    try:
        geoms_r: List[LineString] = []
        if right_vl is not None and len(right_vl) > 0:
            geoms_r, _ = _select_most_recent_geoms(right_vl, date_field)
        geoms_l: List[LineString] = []
        if left_vl is not None and len(left_vl) > 0:
            try:
                geoms_l, _ = _select_most_recent_geoms(left_vl, date_field)
            except Exception:
                geoms_l = [_to_single_line(g) for g in left_vl.geometries if g is not None and not g.is_empty]

        poly_r = _merge_lines_to_single(geoms_r)
        poly_l = _merge_lines_to_single(geoms_l)
        primary = poly_r if poly_r is not None else poly_l
        if primary is None or primary.length == 0:
            return {"offset": 1500.0, "b_smooth": 4000.0, "length": 4500.0, "t_smooth": 15000.0}

        reach_len = float(primary.length)
        all_lb = [_to_single_line(g) for g in left_vl.geometries if g is not None and not g.is_empty] if left_vl else []
        widths: List[float] = []
        step = max(200.0, reach_len / 200.0)
        for d in range(0, int(reach_len), int(step)):
            pt = primary.interpolate(float(d))
            for lb_g in all_lb:
                dist_w = float(lb_g.distance(pt))
                if 20.0 < dist_w < 15000.0:
                    widths.append(dist_w)

        if widths:
            w_mean = float(np.mean(widths))
            w_p95 = float(np.percentile(widths, 95))
            w_max = float(np.max(widths))
        else:
            w_mean, w_p95, w_max = 800.0, 2200.0, 3200.0

        opt_offset = round(max(w_mean * 1.35, 1500.0), -2)
        opt_b_smooth = round(max(w_mean * 4.0, 4000.0), -2)
        opt_length = round(opt_offset + w_p95 * 1.45 + 500.0, -2)
        opt_t_smooth = round(max(w_mean * 15.0, 15000.0), -2)

        return {
            "offset": float(opt_offset),
            "b_smooth": float(opt_b_smooth),
            "length": float(opt_length),
            "t_smooth": float(opt_t_smooth),
            "w_mean": w_mean,
            "w_p95": w_p95,
            "w_max": w_max,
        }
    except Exception:
        return {"offset": 1500.0, "b_smooth": 4000.0, "length": 4500.0, "t_smooth": 15000.0}


def generate_right_bank_baseline(
    all_right_geoms: Sequence[Any],
    ref_right_geoms: Sequence[Any],
    offset_m: float,
    smoothing_m: float,
    left_geoms: Optional[Sequence[Any]] = None,
) -> LineString:
    """
    Constructs a smooth, bank-disjoint baseline on the absolute right flank of the
    multi-temporal migration envelope (exact parity with `generate_geopandas_baseline`).
    """
    bank_geoms = [_to_single_line(g) for g in all_right_geoms if g is not None and not g.is_empty]
    ref_geoms = [_to_single_line(g) for g in ref_right_geoms if g is not None and not g.is_empty]
    if not bank_geoms:
        raise ValueError("No valid bankline geometries found for baseline generation.")

    ref_line = _merge_lines_to_single(ref_geoms) or bank_geoms[0]
    start_pt = Point(ref_line.coords[0])

    ref_lb: Optional[LineString] = None
    if left_geoms:
        lb_valid = [_to_single_line(g) for g in left_geoms if g is not None and not g.is_empty]
        if lb_valid:
            ref_lb = _merge_lines_to_single(lb_valid)
            if ref_lb is not None and Point(ref_lb.coords[-1]).distance(start_pt) < Point(ref_lb.coords[0]).distance(start_pt):
                ref_lb = shapely.reverse(ref_lb)

    sample_dist = min(3000.0, ref_line.length * 0.1)
    rb_p0 = ref_line.coords[0]
    rb_p_ref = ref_line.interpolate(sample_dist)
    if ref_lb is not None:
        lb_p0 = ref_lb.coords[0]
        lb_p_ref = ref_lb.interpolate(min(sample_dist, ref_lb.length * 0.1))
        v_entry = (
            (rb_p_ref.x - rb_p0[0] + lb_p_ref.x - lb_p0[0]) / 2.0,
            (rb_p_ref.y - rb_p0[1] + lb_p_ref.y - lb_p0[1]) / 2.0,
        )
    else:
        v_entry = (rb_p_ref.x - rb_p0[0], rb_p_ref.y - rb_p0[1])
    len_entry = math.hypot(v_entry[0], v_entry[1]) or 1.0
    t_entry = (v_entry[0] / len_entry, v_entry[1] / len_entry)
    n_entry = (t_entry[1], -t_entry[0])

    rb_pn = ref_line.coords[-1]
    rb_pn_ref = ref_line.interpolate(max(0.0, ref_line.length - sample_dist))
    if ref_lb is not None:
        lb_pn = ref_lb.coords[-1]
        lb_pn_ref = ref_lb.interpolate(max(0.0, ref_lb.length - sample_dist))
        v_exit = (
            (rb_pn[0] - rb_pn_ref.x + lb_pn[0] - lb_pn_ref.x) / 2.0,
            (rb_pn[1] - rb_pn_ref.y + lb_pn[1] - lb_pn_ref.y) / 2.0,
        )
    else:
        v_exit = (rb_pn[0] - rb_pn_ref.x, rb_pn[1] - rb_pn_ref.y)
    len_exit = math.hypot(v_exit[0], v_exit[1]) or 1.0
    t_exit = (v_exit[0] / len_exit, v_exit[1] / len_exit)
    n_exit = (t_exit[1], -t_exit[0])

    p_start_flank = Point(rb_p0[0] + offset_m * n_entry[0], rb_p0[1] + offset_m * n_entry[1])
    p_end_flank = Point(rb_pn[0] + offset_m * n_exit[0], rb_pn[1] + offset_m * n_exit[1])

    buffers = [g.simplify(25.0).buffer(offset_m) for g in bank_geoms]
    corridor = unary_union(buffers)
    if corridor.geom_type == "MultiPolygon":
        corridor = max(corridor.geoms, key=lambda p: p.area)
    boundary = LineString(corridor.exterior.coords)

    d_start = float(boundary.project(p_start_flank))
    d_end = float(boundary.project(p_end_flank))
    if d_start < d_end:
        path_a = substring(boundary, d_start, d_end)
        p_b1 = substring(boundary, d_end, boundary.length)
        p_b2 = substring(boundary, 0.0, d_start)
        path_b = LineString(list(p_b1.coords) + list(p_b2.coords))
    else:
        path_a = substring(boundary, d_end, d_start)
        p_b1 = substring(boundary, d_start, boundary.length)
        p_b2 = substring(boundary, 0.0, d_end)
        path_b = LineString(list(p_b1.coords) + list(p_b2.coords))

    mid_dist = ref_line.length * 0.5
    p_mid = ref_line.interpolate(mid_dist)
    p_before = ref_line.interpolate(max(0.0, mid_dist - 10.0))
    p_after = ref_line.interpolate(min(ref_line.length, mid_dist + 10.0))
    dx, dy = p_after.x - p_before.x, p_after.y - p_before.y
    length = math.hypot(dx, dy) or 1.0
    nx, ny = dy / length, -dx / length
    probe = Point(p_mid.x + offset_m * nx, p_mid.y + offset_m * ny)

    chosen = path_a if path_a.distance(probe) < path_b.distance(probe) else path_b
    if Point(chosen.coords[0]).distance(p_start_flank) > Point(chosen.coords[-1]).distance(p_start_flank):
        chosen = shapely.reverse(chosen)

    filtered_pts = [chosen.coords[0]]
    for k in range(1, len(chosen.coords) - 1):
        p_prev = filtered_pts[-1]
        p_curr = chosen.coords[k]
        p_next = chosen.coords[k + 1]
        v1 = (p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
        v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        if l1 > 0 and l2 > 0 and ((v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)) < -0.2:
            continue
        filtered_pts.append(p_curr)
    filtered_pts.append(chosen.coords[-1])

    ext_len = min(offset_m * 0.5, 500.0)
    c0, cn = filtered_pts[0], filtered_pts[-1]
    p_ext_start = (c0[0] - ext_len * t_entry[0], c0[1] - ext_len * t_entry[1])
    p_ext_end = (cn[0] + ext_len * t_exit[0], cn[1] + ext_len * t_exit[1])
    raw_bl = LineString([p_ext_start] + filtered_pts + [p_ext_end])
    return smooth_polyline_paek(raw_bl, smoothing_m) if smoothing_m > 0 else raw_bl


def _extract_intersection_points(geom_a: LineString, geom_b: LineString) -> List[Point]:
    inter = geom_a.intersection(geom_b)
    if inter.is_empty:
        return []
    if inter.geom_type == "Point":
        return [inter]
    if inter.geom_type in ("MultiPoint", "GeometryCollection"):
        pts: List[Point] = []
        for g in inter.geoms:
            if g.geom_type == "Point":
                pts.append(g)
            elif g.geom_type == "LineString" and len(g.coords) > 0:
                pts.append(Point(g.coords[len(g.coords) // 2]))
        return pts
    if inter.geom_type == "LineString" and len(inter.coords) > 0:
        return [Point(inter.coords[len(inter.coords) // 2])]
    return []


def generate_non_crossing_transects(
    baseline: LineString,
    left_vl: Optional[VectorLayer],
    right_vl: Optional[VectorLayer],
    spacing_m: float,
    default_length_m: float,
    smoothing_dist_m: float,
    date_field: str,
) -> Tuple[List[Tuple[int, LineString]], List[Dict[str, Any]]]:
    """
    Generates adaptive full-spanning orthogonal transects along `baseline`,
    computes intersections with all banklines, filters to full multi-date coverage,
    and performs greedy max-degree de-confliction to guarantee 0 crossings.
    """
    macro_smooth = max(float(smoothing_dist_m), 15000.0)
    orientation_line = _to_single_line(smooth_polyline_paek(baseline, macro_smooth))

    all_lb = [_to_single_line(g) for g in left_vl.geometries if g is not None and not g.is_empty] if left_vl else []
    lb_tree = STRtree(all_lb) if all_lb else None

    candidates: Dict[int, LineString] = {}
    tid = 1
    bl_len = float(baseline.length)
    span = min(500.0, macro_smooth * 0.15) if macro_smooth > 0 else 50.0
    max_test_len = max(float(default_length_m) * 1.5, 7500.0)

    for dist in range(0, int(bl_len), max(1, int(spacing_m))):
        pt = baseline.interpolate(float(dist))
        near_d = float(orientation_line.project(pt))
        p1 = orientation_line.interpolate(max(0.0, near_d - span))
        p2 = orientation_line.interpolate(min(orientation_line.length, near_d + span))
        tangent_rad = math.atan2(p2.y - p1.y, p2.x - p1.x)
        perp_rad = tangent_rad + (math.pi / 2.0)

        tip = Point(pt.x + max_test_len * math.cos(perp_rad), pt.y + max_test_len * math.sin(perp_rad))
        test_ray = LineString([pt, tip])

        farthest_lb_dist = 0.0
        if lb_tree is not None:
            for idx in lb_tree.query(test_ray):
                lb_g = all_lb[int(idx)]
                if not test_ray.disjoint(lb_g):
                    for hit_pt in _extract_intersection_points(test_ray, lb_g):
                        d_hit = float(test_ray.project(hit_pt))
                        if d_hit > farthest_lb_dist:
                            farthest_lb_dist = d_hit

        actual_len = (farthest_lb_dist + 100.0) if farthest_lb_dist > 0.0 else min(float(default_length_m), 3000.0)
        end_pt = Point(pt.x + actual_len * math.cos(perp_rad), pt.y + actual_len * math.sin(perp_rad))
        candidates[tid] = LineString([pt, end_pt])
        tid += 1

    # Compute intersections with left & right banks
    def _intersect_side(vl: Optional[VectorLayer], side_label: str) -> Tuple[set, List[Dict[str, Any]]]:
        if vl is None or len(vl) == 0:
            return set(), []
        dates_set = set()
        bank_lines: List[LineString] = []
        bank_dates: List[datetime.date] = []
        bank_raw_dates: List[Any] = []
        bank_uncy: List[float] = []
        uncy_key = next((k for k in vl.records[0].keys() if k.lower() in ("dsas_uncy", "uncertainty", "uncy")), None) if vl.records else None

        for g, rec in zip(vl.geometries, vl.records):
            if g is None or g.is_empty:
                continue
            d_obj = parse_date_value(rec.get(date_field))
            if d_obj is None:
                continue
            dates_set.add(d_obj)
            u_val = float(rec[uncy_key]) if (uncy_key and rec.get(uncy_key) is not None) else 10.0
            parts = list(g.geoms) if isinstance(g, MultiLineString) else [g]
            for part in parts:
                bank_lines.append(part)
                bank_dates.append(d_obj)
                bank_raw_dates.append(rec.get(date_field))
                bank_uncy.append(u_val)

        if not bank_lines:
            return dates_set, []

        b_tree = STRtree(bank_lines)
        hits: List[Dict[str, Any]] = []
        for cand_tid, t_geom in candidates.items():
            for b_idx in b_tree.query(t_geom):
                bi = int(b_idx)
                bg = bank_lines[bi]
                if t_geom.intersects(bg):
                    for pt in _extract_intersection_points(t_geom, bg):
                        hits.append({
                            "TransectID": cand_tid,
                            "Bank_Side": side_label,
                            date_field: bank_dates[bi].strftime("%Y-%m-%d"),
                            "_date_obj": bank_dates[bi],
                            "DSAS_uncy": bank_uncy[bi],
                            "geometry": pt,
                        })
        return dates_set, hits

    req_l_dates, hits_l = _intersect_side(left_vl, "Left")
    req_r_dates, hits_r = _intersect_side(right_vl, "Right")

    transect_dates: Dict[int, Dict[str, set]] = defaultdict(lambda: {"L": set(), "R": set()})
    for h in hits_l:
        transect_dates[h["TransectID"]]["L"].add(h["_date_obj"])
    for h in hits_r:
        transect_dates[h["TransectID"]]["R"].add(h["_date_obj"])

    full_cov_tids = []
    for cand_tid in sorted(candidates.keys()):
        l_ok = (len(transect_dates[cand_tid]["L"]) >= len(req_l_dates)) if req_l_dates else True
        r_ok = (len(transect_dates[cand_tid]["R"]) >= len(req_r_dates)) if req_r_dates else True
        if l_ok and r_ok:
            full_cov_tids.append(cand_tid)

    # Topological De-Confliction: Greedy Max-Degree Pruning for 0 crossings
    surv_list = list(full_cov_tids)
    if len(surv_list) > 1:
        surv_geoms = [candidates[t] for t in surv_list]
        t_tree = STRtree(surv_geoms)
        conflict_adj: Dict[int, set] = defaultdict(set)
        for idx_i, ti in enumerate(surv_list):
            gi = surv_geoms[idx_i]
            for idx_j in t_tree.query(gi):
                j = int(idx_j)
                if j <= idx_i:
                    continue
                tj = surv_list[j]
                if gi.crosses(surv_geoms[j]):
                    conflict_adj[ti].add(tj)
                    conflict_adj[tj].add(ti)
        surv_set = set(surv_list)
        while True:
            active_conflicts = {k: len(conflict_adj[k] & surv_set) for k in surv_set if conflict_adj[k] & surv_set}
            if not active_conflicts:
                break
            worst_tid = max(active_conflicts, key=active_conflicts.__getitem__)
            surv_set.remove(worst_tid)
        final_tids = sorted(surv_set)
    else:
        final_tids = surv_list

    if not final_tids:
        raise ValueError("No transects met the full bankline coverage and non-crossing criteria.")

    old_to_new = {old_tid: idx + 1 for idx, old_tid in enumerate(final_tids)}
    clean_transects = [(old_to_new[old_tid], candidates[old_tid]) for old_tid in final_tids]

    clean_hits: List[Dict[str, Any]] = []
    for h in hits_l + hits_r:
        old_id = h["TransectID"]
        if old_id in old_to_new:
            item = dict(h)
            item["TransectID"] = old_to_new[old_id]
            clean_hits.append(item)

    return clean_transects, clean_hits


def _compute_bank_rates(
    intersections: List[Dict[str, Any]],
    bank_suffix: str,
    baseline_geom: LineString,
    nbm_field_name: str,
) -> Dict[str, float]:
    if len(intersections) < 2:
        return {}
    all_distances = [
        {"date": item["date"], "distance": float(item["point"].distance(baseline_geom)), "uncy": float(item.get("uncy", 10.0))}
        for item in intersections
    ]
    all_distances.sort(key=lambda x: x["date"])
    oldest, newest = all_distances[0], all_distances[-1]

    nbm = newest["distance"] - oldest["distance"]
    if bank_suffix == "L":
        nbm = -nbm

    res: Dict[str, float] = {nbm_field_name: nbm}
    time_delta = (newest["date"] - oldest["date"]).days / 365.25
    if time_delta > 0:
        res[f"EPR_{bank_suffix}_m_yr"] = nbm / time_delta

    dates = [d["date"].toordinal() for d in all_distances]
    distances = [d["distance"] for d in all_distances]
    uncies = [max(0.1, float(d["uncy"])) for d in all_distances]

    try:
        slope, _, r_val, _, _ = linregress(dates, distances)
        lrr = slope * 365.25
        if bank_suffix == "L":
            lrr = -lrr
        res[f"LRR_{bank_suffix}_m_yr"] = float(lrr)
        res[f"LRR_{bank_suffix}_R2"] = float(r_val ** 2)
    except Exception:
        pass

    try:
        weights = [1.0 / (u * u) for u in uncies]
        w_sum = sum(weights)
        x_w = sum(w * x for w, x in zip(weights, dates)) / w_sum
        y_w = sum(w * y for w, y in zip(weights, distances)) / w_sum
        ss_xx_w = sum(w * (x - x_w) ** 2 for w, x in zip(weights, dates))
        ss_xy_w = sum(w * (x - x_w) * (y - y_w) for w, x, y in zip(weights, dates, distances))
        if ss_xx_w > 1e-9:
            w_slope = ss_xy_w / ss_xx_w
            w_intercept = y_w - w_slope * x_w
            wlr = w_slope * 365.25
            if bank_suffix == "L":
                wlr = -wlr
            ss_tot_w = sum(w * (y - y_w) ** 2 for w, y in zip(weights, distances))
            ss_res_w = sum(w * (y - (w_intercept + w_slope * x)) ** 2 for w, x, y in zip(weights, dates, distances))
            wlr_r2 = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-9 else 1.0
            n_pts = len(dates)
            if n_pts > 2:
                s2 = ss_res_w / ((n_pts - 2) * (w_sum / n_pts))
                wlr_se = math.sqrt(max(0.0, s2 / ss_xx_w)) * 365.25
            else:
                dt_days = abs(dates[1] - dates[0])
                wlr_se = (math.hypot(uncies[0], uncies[1]) / max(1.0, dt_days)) * 365.25
            res[f"WLR_{bank_suffix}_m_yr"] = float(wlr)
            res[f"WLR_{bank_suffix}_R2"] = float(wlr_r2)
            res[f"WLR_{bank_suffix}_SE"] = float(wlr_se)
    except Exception:
        pass
    return res


def analyze_bank_change(
    left_bank: str,
    right_bank: str,
    date_field: str = "DSAS_date",
    transect_spacing: Union[float, str] = 100.0,
    out_transects: str = "river_change_statistics.gpkg",
    out_baseline: Optional[str] = None,
    out_intersects: Optional[str] = None,
    *,
    left_layer: Optional[str] = None,
    right_layer: Optional[str] = None,
    transects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
) -> BankChangeResult:
    """
    Tool 1: Pure-Python, ZERO-ArcPy River Bank Change Analysis.
    Generates an envelope-based right-bank baseline, adaptive non-crossing
    orthogonal transects, intersections, and DSAS rate statistics (NBM, EPR,
    LRR, LRR_R2, WLR, WLR_R2, WLR_SE, Width_<year>_m, Mean_Width_m).
    """
    spacing_m = parse_linear_unit(transect_spacing, default_val=100.0)
    left_vl = read_vector(left_bank, layer=left_layer) if left_bank else None
    right_vl = read_vector(right_bank, layer=right_layer) if right_bank else None

    primary_vl = right_vl if right_vl is not None else left_vl
    if primary_vl is None or len(primary_vl) == 0:
        raise ValueError("At least one non-empty input bankline must be provided.")
    if not primary_vl.is_projected:
        raise ValueError(
            "CRITICAL ERROR: Input banklines must be in a Projected Coordinate System (PCS) "
            "(e.g., UTM) to calculate accurate linear distances."
        )
    crs = primary_vl.crs
    if left_vl is not None and right_vl is not None and left_vl.crs != right_vl.crs:
        left_vl = read_vector(left_bank, layer=left_layer, target_crs=crs)

    if right_vl is None:
        raise ValueError("Right Bank is required for automatic baseline generation.")

    morph = auto_detect_optimal_morphometry(left_vl, right_vl, date_field)
    most_recent_r, _ = _select_most_recent_geoms(right_vl, date_field)
    baseline_geom = generate_right_bank_baseline(
        all_right_geoms=right_vl.geometries,
        ref_right_geoms=most_recent_r,
        offset_m=morph["offset"],
        smoothing_m=morph["b_smooth"],
        left_geoms=left_vl.geometries if left_vl else None,
    )

    clean_transects, clean_hits = generate_non_crossing_transects(
        baseline=baseline_geom,
        left_vl=left_vl,
        right_vl=right_vl,
        spacing_m=spacing_m,
        default_length_m=morph["length"],
        smoothing_dist_m=morph["t_smooth"],
        date_field=date_field,
    )

    all_intersects: Dict[int, Dict[int, Dict[str, Any]]] = defaultdict(lambda: defaultdict(dict))
    unique_years: set = set()
    for h in clean_hits:
        yr = h["_date_obj"].year
        side_char = "L" if h["Bank_Side"] == "Left" else "R"
        unique_years.add(yr)
        all_intersects[h["TransectID"]][yr][side_char] = {"point": h["geometry"], "uncy": h["DSAS_uncy"]}

    sorted_years = sorted(unique_years)
    min_year = sorted_years[0] if sorted_years else None
    max_year = sorted_years[-1] if sorted_years else None
    nbm_l_field = f"NBM_{min_year}_{max_year}_L_m" if min_year and max_year else "NBM_L_m"
    nbm_r_field = f"NBM_{min_year}_{max_year}_R_m" if min_year and max_year else "NBM_R_m"

    transect_records: List[Dict[str, Any]] = []
    transect_geoms: List[LineString] = []
    for tid_val, t_geom in clean_transects:
        rec: Dict[str, Any] = {"TransectID": int(tid_val)}
        t_ints = all_intersects.get(tid_val, {})
        left_rate_data = [{"date": datetime.date(y, 1, 1), "point": p["L"]["point"], "uncy": p["L"]["uncy"]} for y, p in t_ints.items() if "L" in p]
        right_rate_data = [{"date": datetime.date(y, 1, 1), "point": p["R"]["point"], "uncy": p["R"]["uncy"]} for y, p in t_ints.items() if "R" in p]

        if left_rate_data:
            rec.update(_compute_bank_rates(left_rate_data, "L", baseline_geom, nbm_l_field))
        if right_rate_data:
            rec.update(_compute_bank_rates(right_rate_data, "R", baseline_geom, nbm_r_field))

        widths_row: List[float] = []
        for yr in sorted_years:
            ydata = t_ints.get(yr)
            if ydata and "L" in ydata and "R" in ydata:
                w = float(ydata["L"]["point"].distance(ydata["R"]["point"]))
                rec[f"Width_{yr}_m"] = w
                widths_row.append(w)
        if widths_row:
            rec["Mean_Width_m"] = float(np.mean(widths_row))

        transect_geoms.append(t_geom)
        transect_records.append(rec)

    t_out_layer = transects_layer or (os.path.splitext(os.path.basename(out_transects))[0] if out_transects.lower().endswith((".gpkg", ".gdb")) else "river_change_statistics")
    t_written = write_vector(out_transects, transect_geoms, transect_records, crs=crs, layer=t_out_layer)

    b_written: Optional[str] = None
    if out_baseline:
        b_out_layer = baseline_layer or ("baseline" if out_baseline.lower().endswith((".gpkg", ".gdb")) else None)
        b_written = write_vector(out_baseline, [baseline_geom], [{"Name": "Right_Bank_Baseline", "Length_m": float(baseline_geom.length)}], crs=crs, layer=b_out_layer)

    i_written: Optional[str] = None
    if out_intersects:
        i_geoms = [h["geometry"] for h in clean_hits]
        i_recs = [{k: v for k, v in h.items() if k not in ("geometry", "_date_obj")} for h in clean_hits]
        i_out_layer = intersects_layer or ("intersects" if out_intersects.lower().endswith((".gpkg", ".gdb")) else None)
        i_written = write_vector(out_intersects, i_geoms, i_recs, crs=crs, layer=i_out_layer)

    return BankChangeResult(
        transects_path=t_written,
        baseline_path=b_written,
        intersects_path=i_written,
        n_transects=len(clean_transects),
        years=sorted_years,
        crs_epsg=primary_vl.epsg,
        morphometry=morph,
        transects_df=pd.DataFrame(transect_records),
    )


def _find_field_ci(columns: Sequence[str], candidates: Sequence[str], fallback_substrings: Sequence[str]) -> str:
    col_map = {c.lower(): c for c in columns}
    for cand in candidates:
        if cand.lower() in col_map:
            return col_map[cand.lower()]
    for col in columns:
        low = col.lower()
        if any(sub in low for sub in fallback_substrings):
            return col
    raise ValueError(f"Could not locate field matching {candidates}")


def _bank_code(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip().upper()
    if s in ("L", "LEFT", "LEFT BANK"):
        return "L"
    if s in ("R", "RIGHT", "RIGHT BANK"):
        return "R"
    return None


def calculate_custom_period_change(
    transects: str,
    intersects: str,
    baseline: str,
    date_field: str = "DSAS_date",
    period_mode: str = "All Possible Pairwise Combinations",
    period_combinations: Optional[Sequence[Tuple[Any, Any]]] = None,
    *,
    out_transects: Optional[str] = None,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tool 2: Pure-Python Custom Period Change Calculator (`NBM_<y1>_<y2>_{L,R}_m`
    and `EPR_<y1>_<y2>_{L,R}_m_yr`).
    """
    t_vl = read_vector(transects, layer=transects_layer)
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected Coordinate System (PCS).")
    i_vl = read_vector(intersects, layer=intersects_layer, target_crs=t_vl.crs)
    b_vl = read_vector(baseline, layer=baseline_layer, target_crs=t_vl.crs)
    baseline_geom = unary_union([g for g in b_vl.geometries if g is not None and not g.is_empty])

    i_cols = list(i_vl.records[0].keys()) if i_vl.records else []
    bank_field = _find_field_ci(i_cols, ["Bank_Side", "Bank Side", "Bank", "Side"], ["bank", "side"])
    i_tid_field = _find_field_ci(i_cols, ["TransectID", "Transect_ID", "TransectId"], ["transect"])
    actual_date_field = _find_field_ci(i_cols, [date_field], [date_field.lower()])

    t_cols = list(t_vl.records[0].keys()) if t_vl.records else []
    t_tid_field = _find_field_ci(t_cols, ["TransectID", "Transect_ID", "TransectId"], ["transect"])

    available_dates = sorted({
        d for d in (parse_date_value(rec.get(actual_date_field)) for rec in i_vl.records) if d is not None
    })
    if len(available_dates) < 2:
        raise ValueError("At least two distinct survey dates are required in intersects.")

    raw_pairs: List[Tuple[datetime.date, datetime.date]] = []
    if period_combinations:
        for s_raw, e_raw in period_combinations:
            s_d, e_d = parse_date_value(s_raw), parse_date_value(e_raw)
            if s_d and e_d and s_d < e_d:
                raw_pairs.append((s_d, e_d))
    else:
        m_low = str(period_mode).lower()
        if "consecutive" in m_low:
            raw_pairs = [(available_dates[i], available_dates[i + 1]) for i in range(len(available_dates) - 1)]
        elif "recent" in m_low:
            raw_pairs = [(d, available_dates[-1]) for d in available_dates[:-1]]
        else:
            raw_pairs = [
                (available_dates[i], available_dates[j])
                for i in range(len(available_dates))
                for j in range(i + 1, len(available_dates))
            ]

    unique_pairs: List[Tuple[datetime.date, datetime.date]] = []
    seen = set()
    for p in raw_pairs:
        if p not in seen:
            seen.add(p)
            unique_pairs.append(p)
    if not unique_pairs:
        raise ValueError("No valid period combinations with Start Date < End Date were found.")

    all_needed_dates = {s for s, _ in unique_pairs} | {e for _, e in unique_pairs}
    data_by_tid: Dict[int, Dict[Tuple[datetime.date, str], float]] = defaultdict(dict)
    for geom, rec in zip(i_vl.geometries, i_vl.records):
        if geom is None or geom.is_empty:
            continue
        tid = rec.get(i_tid_field)
        d_obj = parse_date_value(rec.get(actual_date_field))
        b_code = _bank_code(rec.get(bank_field))
        if tid is None or d_obj is None or b_code is None or d_obj not in all_needed_dates:
            continue
        tid_int = int(tid)
        dist = float(geom.distance(baseline_geom))
        key = (d_obj, b_code)
        if key not in data_by_tid[tid_int] or dist < data_by_tid[tid_int][key]:
            data_by_tid[tid_int][key] = dist

    years = [d.year for d in all_needed_dates]
    years_unique = len(years) == len(set(years))

    def _tag(d: datetime.date) -> str:
        if (d.month == 1 and d.day == 1) or years_unique:
            return str(d.year)
        return d.strftime("%Y%m%d")

    created_fields: List[str] = []
    for s_date, e_date in unique_pairs:
        s_tag, e_tag = _tag(s_date), _tag(e_date)
        nl, nr = f"NBM_{s_tag}_{e_tag}_L_m", f"NBM_{s_tag}_{e_tag}_R_m"
        el, er = f"EPR_{s_tag}_{e_tag}_L_m_yr", f"EPR_{s_tag}_{e_tag}_R_m_yr"
        created_fields.extend([nl, nr, el, er])
        time_years = (e_date - s_date).days / 365.25
        for rec in t_vl.records:
            tid_val = rec.get(t_tid_field)
            if tid_val is None:
                continue
            t_dict = data_by_tid.get(int(tid_val), {})
            if (s_date, "L") in t_dict and (e_date, "L") in t_dict:
                nbm_l = -(t_dict[(e_date, "L")] - t_dict[(s_date, "L")])
                rec[nl] = nbm_l
                if time_years > 0:
                    rec[el] = nbm_l / time_years
            if (s_date, "R") in t_dict and (e_date, "R") in t_dict:
                nbm_r = t_dict[(e_date, "R")] - t_dict[(s_date, "R")]
                rec[nr] = nbm_r
                if time_years > 0:
                    rec[er] = nbm_r / time_years

    target = out_transects or transects
    out_lyr = transects_layer or t_vl.layer_name
    written = write_vector(target, t_vl, layer=out_lyr)
    return {
        "output_path": written,
        "periods": [(s.isoformat(), e.isoformat()) for s, e in unique_pairs],
        "fields_added": created_fields,
        "n_transects": len(t_vl),
    }


def compute_fixed_datum_migration(
    stations_geojson: str,
    left_bank_year1: str,
    right_bank_year1: str,
    left_bank_year2: str,
    right_bank_year2: str,
    *,
    year1: int = 2020,
    year2: int = 2022,
    search_radius_m: float = 25000.0,
) -> pd.DataFrame:
    """
    Computes fixed-datum perpendicular channel width and bankline migration across
    500 m static datum stations between `year1` and `year2`.
    """
    with open(stations_geojson, "r", encoding="utf-8") as f:
        st_gj = json.load(f)

    lb1 = _merge_lines_to_single([g for g in read_vector(left_bank_year1, target_crs="EPSG:4326").geometries if g is not None])
    rb1 = _merge_lines_to_single([g for g in read_vector(right_bank_year1, target_crs="EPSG:4326").geometries if g is not None])
    lb2 = _merge_lines_to_single([g for g in read_vector(left_bank_year2, target_crs="EPSG:4326").geometries if g is not None])
    rb2 = _merge_lines_to_single([g for g in read_vector(right_bank_year2, target_crs="EPSG:4326").geometries if g is not None])

    if None in (lb1, rb1, lb2, rb2):
        raise ValueError("All four bankline inputs must contain valid line geometries.")

    utm = DynamicUTMTransformer("EPSG:4326")
    feats = st_gj.get("features", [])
    rows: List[Dict[str, Any]] = []
    dt_yr = max(1e-6, float(year2 - year1))

    for i, feat in enumerate(feats):
        props = feat.get("properties") or {}
        lon, lat = feat["geometry"]["coordinates"][:2]
        prev_c = feats[max(0, i - 1)]["geometry"]["coordinates"][:2]
        next_c = feats[min(len(feats) - 1, i + 1)]["geometry"]["coordinates"][:2]

        tf = utm.get_forward_transform(lon, lat)
        px, py = tf(lon, lat)
        p0x, p0y = tf(prev_c[0], prev_c[1])
        p1x, p1y = tf(next_c[0], next_c[1])
        dx, dy = p1x - p0x, p1y - p0y
        norm = math.hypot(dx, dy) or 1.0
        # Left normal = (-dy/norm, dx/norm)
        nx_l, ny_l = -dy / norm, dx / norm

        transect_utm = LineString([
            (px - search_radius_m * nx_l, py - search_radius_m * ny_l),
            (px + search_radius_m * nx_l, py + search_radius_m * ny_l),
        ])

        def _offset_along_normal(bank_wgs: LineString) -> float:
            bank_utm = utm.project_geometry_to_local_utm(bank_wgs, lon, lat)
            pts = _extract_intersection_points(transect_utm, bank_utm)
            if not pts:
                return float("nan")
            best = min(pts, key=lambda q: math.hypot(q.x - px, q.y - py))
            return float((best.x - px) * nx_l + (best.y - py) * ny_l)

        off_l1 = _offset_along_normal(lb1)
        off_r1 = _offset_along_normal(rb1)
        off_l2 = _offset_along_normal(lb2)
        off_r2 = _offset_along_normal(rb2)

        w1 = abs(off_l1 - off_r1) if np.isfinite(off_l1) and np.isfinite(off_r1) else float("nan")
        w2 = abs(off_l2 - off_r2) if np.isfinite(off_l2) and np.isfinite(off_r2) else float("nan")
        c1 = 0.5 * (off_l1 + off_r1) if np.isfinite(off_l1) and np.isfinite(off_r1) else float("nan")
        c2 = 0.5 * (off_l2 + off_r2) if np.isfinite(off_l2) and np.isfinite(off_r2) else float("nan")

        rows.append({
            "station_id": props.get("station_id", i),
            "station_km": props.get("station_km", i * 0.5),
            f"Width_{year1}_m": round(w1, 2) if np.isfinite(w1) else np.nan,
            f"Width_{year2}_m": round(w2, 2) if np.isfinite(w2) else np.nan,
            "Width_Change_m": round(w2 - w1, 2) if np.isfinite(w1) and np.isfinite(w2) else np.nan,
            "Centerline_Shift_m": round(c2 - c1, 2) if np.isfinite(c1) and np.isfinite(c2) else np.nan,
            "Centerline_Rate_m_yr": round((c2 - c1) / dt_yr, 2) if np.isfinite(c1) and np.isfinite(c2) else np.nan,
        })

    return pd.DataFrame(rows)
