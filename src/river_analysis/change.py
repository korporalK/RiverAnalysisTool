# -*- coding: utf-8 -*-
"""
river_analysis.change
=====================

Tools 2A.1 & 2A.2 (Track 2A Transects): Pure-Python (ZERO ArcPy) River Bank Change
Analysis (`analyze_bank_change`) and Custom Period Change Calculator
(`calculate_custom_period_change`).
"""

from __future__ import annotations

import datetime
import heapq
import logging
import math
import os
import warnings
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
import pyproj
import shapely
from scipy.stats import linregress
from shapely.geometry import LineString, MultiLineString, Point, box
from shapely.ops import nearest_points, substring, transform as shp_transform, unary_union
from shapely.strtree import STRtree

from river_analysis._resources import compute_analytics_worker_plan
from river_analysis.crs import (
    DynamicUTMTransformer,
    compute_local_scale_factors,
    resolve_corridor_metric_crs,
)
from river_analysis.io import (
    VectorLayer,
    parse_date_value,
    parse_linear_unit,
    read_vector,
    reproject_geometries,
    resolve_period_date,
    split_vector_target,
    validate_field_count_for_format,
    write_vector,
)

logger = logging.getLogger(__name__)

_WEB_MERCATOR_EPSGS = frozenset({3857, 3785, 900913, 102100, 102113})
_EARTH_RADIUS_M = 6378137.0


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
    dates: List[datetime.date] = field(default_factory=list)
    reprojected_from_3857: bool = False
    reprojected_from_geographic: bool = False
    source_crs_epsg: Optional[int] = None
    orientation_info: Dict[str, Any] = field(default_factory=dict)
    transects_vl: Optional[VectorLayer] = field(repr=False, default=None)
    intersects_vl: Optional[VectorLayer] = field(repr=False, default=None)
    baseline_vl: Optional[VectorLayer] = field(repr=False, default=None)

    @property
    def transect_count(self) -> int:
        return self.n_transects


def is_web_mercator_crs(crs: Optional[pyproj.CRS]) -> bool:
    """Returns True if `crs` is Web Mercator / Pseudo-Mercator (EPSG:3857 or equivalent)."""
    if crs is None:
        return False
    try:
        epsg = crs.to_epsg()
        if epsg in _WEB_MERCATOR_EPSGS:
            return True
    except Exception:
        pass
    name_low = (crs.name or "").lower()
    if "transverse" in name_low or "utm" in name_low:
        return False
    if "pseudo" in name_low or "web mercator" in name_low or "auxiliary sphere" in name_low:
        return True
    if "mercator" in name_low:
        return True
    try:
        wkt_low = (crs.to_wkt() or "").lower()
        if "pseudo_mercator" in wkt_low or "mercator_auxiliary_sphere" in wkt_low or 'id["epsg",3857]' in wkt_low:
            return True
    except Exception:
        pass
    return False


def compute_web_mercator_scale_k(y_coords: Sequence[float]) -> np.ndarray:
    """Inverse Web Mercator linear scale factor `cos(phi) = sech(y / R)`."""
    arr = np.asarray(y_coords, dtype=np.float64)
    if arr.size == 0:
        return arr
    return 1.0 / np.cosh(np.clip(arr / _EARTH_RADIUS_M, -1.5, 1.5))


def _mean_layer_centroid(layers: Sequence[Optional[VectorLayer]]) -> Optional[Tuple[float, float]]:
    xs: List[float] = []
    ys: List[float] = []
    for vl in layers:
        if vl is None:
            continue
        for g in vl.geometries:
            if g is not None and not g.is_empty:
                c = g.centroid
                if math.isfinite(c.x) and math.isfinite(c.y):
                    xs.append(float(c.x))
                    ys.append(float(c.y))
    if not xs:
        return None
    return float(np.mean(xs)), float(np.mean(ys))


def reproject_layers_if_web_mercator(
    layers: Sequence[Optional[VectorLayer]],
    context_label: str = "Part 2",
) -> Tuple[List[Optional[VectorLayer]], Dict[str, Any]]:
    """
    Auto-detects Web Mercator (`EPSG:3857`) or geographic (`EPSG:4326` / lat-lon) CRS
    on input layers and reprojects them internally to a continuous metric CRS via
    `resolve_corridor_metric_crs()` (central UTM when lon span <= 6.5 deg, or
    corridor-centered Transverse Mercator for multi-zone continental corridors).
    Also harmonizes secondary layers if their CRS differs from the primary layer.
    """
    valid_layers = [vl for vl in layers if vl is not None and len(vl) > 0]
    if not valid_layers:
        return list(layers), {
            "reprojected_from_3857": False,
            "reprojected_from_geographic": False,
            "source_crs_epsg": None,
            "crs_epsg": None,
            "pre_reprojection_scale_k": 1.0,
        }

    primary = valid_layers[0]
    src_epsg = primary.epsg
    is_wm = is_web_mercator_crs(primary.crs)
    is_geo = bool(primary.crs and primary.crs.is_geographic)
    any_mismatch = any(vl.crs != primary.crs for vl in valid_layers[1:])

    if not is_wm and not is_geo:
        if not any_mismatch:
            return list(layers), {
                "reprojected_from_3857": False,
                "reprojected_from_geographic": False,
                "source_crs_epsg": src_epsg,
                "crs_epsg": src_epsg,
                "pre_reprojection_scale_k": 1.0,
            }
        # Harmonize secondary layers to primary projected CRS
        out_harm: List[Optional[VectorLayer]] = []
        for vl in layers:
            if vl is None or vl.crs == primary.crs:
                out_harm.append(vl)
                continue
            tf = pyproj.Transformer.from_crs(vl.crs, primary.crs, always_xy=True).transform
            reproj_geoms = [
                shp_transform(tf, g) if (g is not None and not g.is_empty) else g
                for g in vl.geometries
            ]
            out_harm.append(
                VectorLayer(
                    geometries=reproj_geoms,
                    records=[dict(r) for r in vl.records],
                    crs=primary.crs,
                    layer_name=vl.layer_name,
                    geom_type=vl.geom_type,
                )
            )
        return out_harm, {
            "reprojected_from_3857": False,
            "reprojected_from_geographic": False,
            "source_crs_epsg": src_epsg,
            "crs_epsg": src_epsg,
            "pre_reprojection_scale_k": 1.0,
        }

    # Compute combined WGS84 bounding box across ALL valid layers
    wgs84 = pyproj.CRS("EPSG:4326")
    min_lons, min_lats, max_lons, max_lats = [], [], [], []
    cy_samples: List[float] = []
    for vl in valid_layers:
        to_wgs = (
            None
            if vl.crs == wgs84
            else pyproj.Transformer.from_crs(vl.crs, wgs84, always_xy=True).transform
        )
        for g in vl.geometries:
            if g is None or g.is_empty:
                continue
            b = g.bounds
            if not all(math.isfinite(v) for v in b):
                continue
            if to_wgs is not None:
                lon0, lat0 = to_wgs(b[0], b[1])
                lon1, lat1 = to_wgs(b[2], b[3])
            else:
                lon0, lat0, lon1, lat1 = b
            if all(math.isfinite(v) for v in (lon0, lat0, lon1, lat1)):
                min_lons.append(min(lon0, lon1))
                max_lons.append(max(lon0, lon1))
                min_lats.append(min(lat0, lat1))
                max_lats.append(max(lat0, lat1))
            if vl is primary and is_wm:
                cy_samples.append(0.5 * (b[1] + b[3]))

    if not min_lons:
        return list(layers), {
            "reprojected_from_3857": False,
            "reprojected_from_geographic": False,
            "source_crs_epsg": src_epsg,
            "crs_epsg": src_epsg,
            "pre_reprojection_scale_k": 1.0,
        }

    guide_wgs = box(min(min_lons), min(min_lats), max(max_lons), max(max_lats))
    resolved = resolve_corridor_metric_crs(guide_wgs, metric_crs_mode="dynamic_utm")
    dst_crs = resolved.crs
    dst_epsg = resolved.epsg
    utm_zone, _ = DynamicUTMTransformer.get_zone_and_epsg(resolved.central_lon, resolved.central_lat)
    pre_scale_k = float(compute_web_mercator_scale_k([float(np.mean(cy_samples))])[0]) if (is_wm and cy_samples) else 1.0

    if is_wm:
        warn_msg = (
            f"[{context_label}] Input layer(s) are in EPSG:3857 (Web Mercator; "
            f"latitude scale factor k={pre_scale_k:.4f}). Auto-reprojected internally to "
            f"{resolved.crs_str} (mode={resolved.mode}, lon_span={resolved.lon_span_deg:.2f} deg)."
        )
    else:
        warn_msg = (
            f"[{context_label}] Input layer(s) are in geographic CRS (EPSG:{src_epsg or 'unknown'}). "
            f"Auto-reprojected internally to {resolved.crs_str} (mode={resolved.mode}, "
            f"lon_span={resolved.lon_span_deg:.2f} deg)."
        )
    logger.warning(warn_msg)
    warnings.warn(warn_msg, UserWarning, stacklevel=3)

    out_layers: List[Optional[VectorLayer]] = []
    for vl in layers:
        if vl is None:
            out_layers.append(None)
            continue
        tf = pyproj.Transformer.from_crs(vl.crs, dst_crs, always_xy=True).transform
        reproj_geoms = [
            shp_transform(tf, g) if (g is not None and not g.is_empty) else g
            for g in vl.geometries
        ]
        out_layers.append(
            VectorLayer(
                geometries=reproj_geoms,
                records=[dict(r) for r in vl.records],
                crs=dst_crs,
                layer_name=vl.layer_name,
                geom_type=vl.geom_type,
            )
        )

    return out_layers, {
        "reprojected_from_3857": bool(is_wm),
        "reprojected_from_geographic": bool(is_geo),
        "source_crs_epsg": src_epsg or (3857 if is_wm else 4326),
        "crs_epsg": dst_epsg,
        "utm_zone": utm_zone,
        "metric_crs_mode": resolved.mode,
        "lon_span_deg": resolved.lon_span_deg,
        "pre_reprojection_scale_k": pre_scale_k,
        "utm_crs": dst_crs,
    }


def pair_complementary_bank_dates(
    hits: Sequence[Dict[str, Any]],
    tolerance_days: int = 30,
) -> Tuple[Dict[datetime.date, datetime.date], Dict[datetime.date, float], List[Tuple[datetime.date, List[datetime.date]]]]:
    """
    Pairs near-contemporary complementary single-bank survey dates within
    `tolerance_days` (e.g., Left bank digitized on 2022-05-06 and Right bank on
    2022-05-07) into a single shared epoch date and mean fractional year.

    True repeat surveys that both carry Left+Right banks on overlapping transects
    are kept as distinct sub-annual epochs.
    """
    dates_sorted = sorted({h["date"] for h in hits if h.get("date") is not None})
    if not dates_sorted:
        return {}, {}, []

    def _frac_year(d: datetime.date) -> float:
        return float(d.year) + (d - datetime.date(d.year, 1, 1)).days / 365.25

    if tolerance_days <= 0 or len(dates_sorted) < 2:
        date_map = {d: d for d in dates_sorted}
        frac_map = {d: _frac_year(d) for d in dates_sorted}
        return date_map, frac_map, []

    pairs_by_date: Dict[datetime.date, set] = defaultdict(set)
    sides_by_date: Dict[datetime.date, set] = defaultdict(set)
    for h in hits:
        d = h.get("date")
        if d is None:
            continue
        pairs_by_date[d].add((int(h["tid"]), str(h["side"])))
        sides_by_date[d].add(str(h["side"]))

    clusters: List[List[datetime.date]] = [[dates_sorted[0]]]
    cur_pairs = set(pairs_by_date[dates_sorted[0]])
    cur_sides = set(sides_by_date[dates_sorted[0]])

    for d in dates_sorted[1:]:
        span_days = (d - clusters[-1][0]).days
        d_pairs = pairs_by_date[d]
        d_sides = sides_by_date[d]
        both_full = (cur_sides == {"L", "R"}) and (d_sides == {"L", "R"})
        overlap_cnt = len(cur_pairs & d_pairs)
        min_cnt = max(1, min(len(cur_pairs), len(d_pairs)))
        is_complementary = (overlap_cnt == 0) or (
            not both_full and (overlap_cnt / float(min_cnt)) <= 0.25
        )
        if span_days <= tolerance_days and is_complementary:
            clusters[-1].append(d)
            cur_pairs |= d_pairs
            cur_sides |= d_sides
        else:
            clusters.append([d])
            cur_pairs = set(d_pairs)
            cur_sides = set(d_sides)

    date_map: Dict[datetime.date, datetime.date] = {}
    frac_map: Dict[datetime.date, float] = {}
    paired_groups: List[Tuple[datetime.date, List[datetime.date]]] = []
    for grp in clusters:
        if len(grp) == 1:
            d = grp[0]
            date_map[d] = d
            frac_map[d] = _frac_year(d)
        else:
            avg_ord = int(round(sum(x.toordinal() for x in grp) / float(len(grp))))
            rep_date = datetime.date.fromordinal(avg_ord)
            # Guard against ordinal collision with an adjacent cluster's representative date
            while rep_date in frac_map:
                rep_date = rep_date + datetime.timedelta(days=1)
            mean_frac = sum(_frac_year(x) for x in grp) / float(len(grp))
            for x in grp:
                date_map[x] = rep_date
            frac_map[rep_date] = mean_frac
            paired_groups.append((rep_date, grp))
    return date_map, frac_map, paired_groups


def disambiguate_bank_hits(
    hits: Sequence[Dict[str, Any]],
    sorted_tids: Optional[Sequence[int]] = None,
    policy: str = "continuity",
) -> Dict[Tuple[int, Any, str], Dict[str, Any]]:
    """
    Deterministic multi-hit disambiguation shared across Tools 2.1, 2.2, and 2.3.

    Each item in `hits` must provide keys: `"tid"` (int), `"date"` (hashable date/epoch),
    `"side"` (`"L"` or `"R"`), and `"dist"` (float distance along transect ray or to baseline).

    Policies:
      - `"continuity"` (default): uses unambiguous single-hit transects for each
        `(date, side)` to interpolate a continuous reference trajectory along `TransectID`,
        then selects the hit closest to the interpolated reference (breaking ties by
        outer envelope: `max` for `"L"`, `min` for `"R"`). Falls back cleanly to
        `"outer_envelope"` if no single-hit anchors exist.
      - `"outer_envelope"`: deterministic outer bank envelope (`max(dist)` for `"L"`,
        `min(dist)` for `"R"`).
    """
    pol = str(policy or "continuity").strip().lower()
    if pol not in ("continuity", "outer_envelope"):
        pol = "continuity"

    grouped_sd: Dict[Tuple[Any, str], Dict[int, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    all_tids = set(sorted_tids) if sorted_tids is not None else set()
    for h in hits:
        tid = int(h["tid"])
        all_tids.add(tid)
        grouped_sd[(h["date"], h["side"])][tid].append(h)

    tid_order = sorted(all_tids)
    tid_to_pos = {tid: idx for idx, tid in enumerate(tid_order)}
    selected: Dict[Tuple[int, Any, str], Dict[str, Any]] = {}

    def _outer_best(cands: List[Dict[str, Any]], side: str) -> Dict[str, Any]:
        if side == "L":
            return max(cands, key=lambda c: float(c["dist"]))
        return min(cands, key=lambda c: float(c["dist"]))

    for (dt_key, side), by_tid in grouped_sd.items():
        anchor_pos: List[float] = []
        anchor_dist: List[float] = []
        if pol == "continuity":
            for tid in tid_order:
                cands = by_tid.get(tid)
                if cands and len(cands) == 1:
                    anchor_pos.append(float(tid_to_pos[tid]))
                    anchor_dist.append(float(cands[0]["dist"]))

        for tid, cands in by_tid.items():
            if len(cands) == 1:
                selected[(tid, dt_key, side)] = cands[0]
            elif pol == "continuity" and len(anchor_pos) >= 1:
                ref_d = float(np.interp(float(tid_to_pos[tid]), anchor_pos, anchor_dist))
                if side == "L":
                    best = min(cands, key=lambda c: (abs(float(c["dist"]) - ref_d), -float(c["dist"])))
                else:
                    best = min(cands, key=lambda c: (abs(float(c["dist"]) - ref_d), float(c["dist"])))
                selected[(tid, dt_key, side)] = best
            else:
                selected[(tid, dt_key, side)] = _outer_best(cands, side)

    return selected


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
        coords: List[Tuple[float, float]] = []
        for p in merged.geoms:
            coords.extend(list(p.coords))
        return LineString(coords)
    return parts[0]


def smooth_polyline_gaussian(
    geom: Union[LineString, MultiLineString],
    tolerance_m: float,
) -> Union[LineString, MultiLineString]:
    """
    Scale-invariant arc-length Gaussian convolution smoothing with endpoint taper
    followed by topology-preserving Douglas-Peucker simplification.

    Note: Unlike ArcGIS `SmoothLine(..., "PAEK")` (Bodansky et al., 2002 local
    polynomial regression), this uses an explicit Gaussian kernel over uniform
    arc-length samples; `smooth_polyline_paek` is retained as a backward-compatible alias.
    """
    if geom is None or geom.is_empty or float(tolerance_m) <= 0.0:
        return geom
    if isinstance(geom, MultiLineString):
        return MultiLineString([smooth_polyline_gaussian(g, tolerance_m) for g in geom.geoms])
    if not isinstance(geom, LineString):
        return geom
    total_len = float(geom.length)
    if total_len <= 1e-3 or len(geom.coords) < 3:
        return geom

    # Scale-invariant arc-length sampling step (works identically from 10 m creeks to 10 km mega-rivers)
    step = max(0.05, min(100.0, max(float(tolerance_m) / 20.0, total_len / 4000.0)))
    n_pts = max(5, min(8000, int(math.ceil(total_len / step)) + 1))
    s_grid = np.linspace(0.0, total_len, n_pts)
    pts = shapely.get_coordinates(shapely.line_interpolate_point(geom, s_grid))

    ds = max(total_len / max(n_pts - 1, 1), 1e-6)
    sigma_steps = max(1.0, (float(tolerance_m) * 0.25) / ds)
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
    simp_tol = max(1e-3, min(10.0, float(tolerance_m) * 0.002))
    return out_line.simplify(simp_tol, preserve_topology=True)


# Backward-compatible alias
smooth_polyline_paek = smooth_polyline_gaussian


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


def _reverse_geom(geom: BaseGeometry) -> BaseGeometry:
    if isinstance(geom, LineString):
        return shapely.reverse(geom)
    if isinstance(geom, MultiLineString):
        return MultiLineString([shapely.reverse(g) for g in reversed(list(geom.geoms))])
    return geom


def enforce_upstream_to_downstream_banks(
    left_vl: Optional[VectorLayer],
    right_vl: VectorLayer,
    date_field: str,
) -> Tuple[Optional[VectorLayer], VectorLayer, Dict[str, Any]]:
    """
    Automatic bank vertex-ordering guard using the fluvial right-hand bank rule:
    looking downstream along the right bank tangent `t`, the left bank must lie
    to the left (`t x (q_L - p_R) > 0`). If `median(cross) < 0`, the right bank
    was digitized downstream-to-upstream and all bank geometries are auto-reversed
    and longitudinally aligned upstream-to-downstream.
    """
    info: Dict[str, Any] = {
        "right_reversed": False,
        "left_reversed": False,
        "median_cross": None,
    }
    if right_vl is None or len(right_vl) == 0:
        return left_vl, right_vl, info

    try:
        ref_r_geoms, ref_date = _select_most_recent_geoms(right_vl, date_field)
    except Exception:
        ref_r_geoms = [_to_single_line(g) for g in right_vl.geometries if g is not None and not g.is_empty]
        ref_date = None

    ref_r = _merge_lines_to_single(ref_r_geoms)
    if ref_r is None or ref_r.length <= 0:
        return left_vl, right_vl, info

    # Align all right-bank epochs consistently with ref_r before testing right-hand rule
    r_s = Point(ref_r.coords[0])
    r_e = Point(ref_r.coords[-1])
    aligned_r_geoms: List[Optional[BaseGeometry]] = []
    for g in right_vl.geometries:
        if g is None or g.is_empty:
            aligned_r_geoms.append(g)
            continue
        sg = _to_single_line(g)
        gs, ge = Point(sg.coords[0]), Point(sg.coords[-1])
        if (gs.distance(r_e) + ge.distance(r_s)) < (gs.distance(r_s) + ge.distance(r_e)):
            aligned_r_geoms.append(_reverse_geom(g))
        else:
            aligned_r_geoms.append(g)

    need_flip_r = False
    if left_vl is not None and len(left_vl) > 0:
        ref_l_geoms: List[LineString] = []
        if ref_date is not None:
            for g, rec in zip(left_vl.geometries, left_vl.records):
                if g is not None and not g.is_empty and parse_date_value(rec.get(date_field)) == ref_date:
                    ref_l_geoms.append(_to_single_line(g))
        if not ref_l_geoms:
            try:
                ref_l_geoms, _ = _select_most_recent_geoms(left_vl, date_field)
            except Exception:
                ref_l_geoms = [_to_single_line(g) for g in left_vl.geometries if g is not None and not g.is_empty]

        ref_l = _merge_lines_to_single(ref_l_geoms)
        if ref_l is not None and ref_l.length > 0:
            eps = min(max(1e-3, ref_r.length * 0.005), 25.0)
            crosses: List[float] = []
            for d in np.linspace(0.1 * ref_r.length, 0.9 * ref_r.length, 21):
                p_r = ref_r.interpolate(float(d))
                p_b = ref_r.interpolate(max(0.0, float(d) - eps))
                p_a = ref_r.interpolate(min(ref_r.length, float(d) + eps))
                tx, ty = p_a.x - p_b.x, p_a.y - p_b.y
                t_norm = math.hypot(tx, ty)
                if t_norm <= 1e-9:
                    continue
                tx /= t_norm
                ty /= t_norm
                _, q_l = nearest_points(p_r, ref_l)
                crosses.append(tx * (q_l.y - p_r.y) - ty * (q_l.x - p_r.x))
            if crosses:
                med_cross = float(np.median(crosses))
                info["median_cross"] = med_cross
                if med_cross < 0.0:
                    need_flip_r = True
                    info["right_reversed"] = True
                    warn_msg = (
                        "Bank vertex-ordering guard detected downstream-to-upstream digitization "
                        f"(median cross={med_cross:.3f} < 0); auto-reversing banklines to upstream-to-downstream."
                    )
                    logger.warning(warn_msg)
                    warnings.warn(warn_msg, UserWarning, stacklevel=2)

    if need_flip_r:
        aligned_r_geoms = [
            _reverse_geom(g) if (g is not None and not g.is_empty) else g
            for g in aligned_r_geoms
        ]
        ref_r = _reverse_geom(ref_r)
        r_s = Point(ref_r.coords[0])
        r_e = Point(ref_r.coords[-1])

    out_right_vl = VectorLayer(
        geometries=aligned_r_geoms,
        records=[dict(r) for r in right_vl.records],
        crs=right_vl.crs,
        layer_name=right_vl.layer_name,
        geom_type=right_vl.geom_type,
    )

    out_left_vl = left_vl
    if left_vl is not None and len(left_vl) > 0:
        aligned_l_geoms: List[Optional[BaseGeometry]] = []
        any_l_rev = False
        for g in left_vl.geometries:
            if g is None or g.is_empty:
                aligned_l_geoms.append(g)
                continue
            sg = _to_single_line(g)
            gs, ge = Point(sg.coords[0]), Point(sg.coords[-1])
            if (gs.distance(r_e) + ge.distance(r_s)) < (gs.distance(r_s) + ge.distance(r_e)):
                aligned_l_geoms.append(_reverse_geom(g))
                any_l_rev = True
            else:
                aligned_l_geoms.append(g)
        info["left_reversed"] = any_l_rev
        out_left_vl = VectorLayer(
            geometries=aligned_l_geoms,
            records=[dict(r) for r in left_vl.records],
            crs=left_vl.crs,
            layer_name=left_vl.layer_name,
            geom_type=left_vl.geom_type,
        )

    return out_left_vl, out_right_vl, info


def auto_detect_optimal_morphometry(
    left_vl: Optional[VectorLayer],
    right_vl: Optional[VectorLayer],
    date_field: str,
    *,
    offset_w_mult: float = 1.35,
    baseline_smooth_w_mult: float = 4.0,
    length_w_p95_mult: float = 1.45,
    length_margin_w_mult: float = 0.50,
    transect_smooth_w_mult: float = 15.0,
    baseline_offset_m: Optional[float] = None,
    baseline_smoothing_m: Optional[float] = None,
    transect_length_m: Optional[float] = None,
    transect_smoothing_m: Optional[float] = None,
) -> Dict[str, float]:
    """
    Scale-invariant morphometric parameterization from contemporary same-epoch
    bank pairs (`W_mean`, `W_p95`), expressing baseline offset, smoothing, and
    transect length as dimensionless multiples of `W_mean` with zero hardcoded
    mega-river metric floors, while honoring any explicit caller overrides.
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
        if primary is None or primary.length <= 0:
            reach_fallback = 100.0
            w_mean = reach_fallback * 0.05
            w_p95 = w_mean * 1.5
            w_max = w_mean * 2.0
        else:
            reach_len = float(primary.length)
            # Pair left & right banks strictly on contemporary same-epoch surveys
            r_by_date: Dict[datetime.date, List[LineString]] = defaultdict(list)
            l_by_date: Dict[datetime.date, List[LineString]] = defaultdict(list)
            if right_vl is not None:
                for g, rec in zip(right_vl.geometries, right_vl.records):
                    if g is not None and not g.is_empty:
                        d = parse_date_value(rec.get(date_field))
                        if d is not None:
                            r_by_date[d].append(_to_single_line(g))
            if left_vl is not None:
                for g, rec in zip(left_vl.geometries, left_vl.records):
                    if g is not None and not g.is_empty:
                        d = parse_date_value(rec.get(date_field))
                        if d is not None:
                            l_by_date[d].append(_to_single_line(g))

            common_dates = sorted(set(r_by_date.keys()) & set(l_by_date.keys()))
            epoch_pairs: List[Tuple[LineString, LineString]] = []
            if common_dates:
                for d in common_dates:
                    mr = _merge_lines_to_single(r_by_date[d])
                    ml = _merge_lines_to_single(l_by_date[d])
                    if mr is not None and ml is not None and mr.length > 0:
                        epoch_pairs.append((mr, ml))
            else:
                # Fallback to same calendar year if survey days differ slightly between banks
                r_by_yr: Dict[int, List[LineString]] = defaultdict(list)
                l_by_yr: Dict[int, List[LineString]] = defaultdict(list)
                for d, gs in r_by_date.items():
                    r_by_yr[d.year].extend(gs)
                for d, gs in l_by_date.items():
                    l_by_yr[d.year].extend(gs)
                for yr in sorted(set(r_by_yr.keys()) & set(l_by_yr.keys())):
                    mr = _merge_lines_to_single(r_by_yr[yr])
                    ml = _merge_lines_to_single(l_by_yr[yr])
                    if mr is not None and ml is not None and mr.length > 0:
                        epoch_pairs.append((mr, ml))

            if not epoch_pairs and poly_r is not None and poly_l is not None:
                epoch_pairs.append((poly_r, poly_l))

            widths: List[float] = []
            for mr, ml in epoch_pairs:
                n_samples = 200
                shapely.prepare(ml)
                s_vals = np.linspace(0.0, float(mr.length), n_samples)
                pts = shapely.line_interpolate_point(mr, s_vals)
                dists = shapely.distance(ml, pts)
                pos = dists[np.isfinite(dists) & (dists > 0.0)]
                if len(pos) > 0:
                    widths.extend(pos.tolist())

            if widths:
                w_mean = float(np.mean(widths))
                w_p95 = float(np.percentile(widths, 95))
                w_max = float(np.max(widths))
            else:
                w_mean = max(1.0, reach_len * 0.05)
                w_p95 = w_mean * 1.5
                w_max = w_mean * 2.0

        opt_offset = (
            float(baseline_offset_m)
            if baseline_offset_m is not None
            else round(w_mean * float(offset_w_mult), 2)
        )
        opt_b_smooth = (
            float(baseline_smoothing_m)
            if baseline_smoothing_m is not None
            else round(w_mean * float(baseline_smooth_w_mult), 2)
        )
        opt_length = (
            float(transect_length_m)
            if transect_length_m is not None
            else round(opt_offset + w_p95 * float(length_w_p95_mult) + w_mean * float(length_margin_w_mult), 2)
        )
        opt_t_smooth = (
            float(transect_smoothing_m)
            if transect_smoothing_m is not None
            else round(w_mean * float(transect_smooth_w_mult), 2)
        )

        return {
            "offset": float(opt_offset),
            "b_smooth": float(opt_b_smooth),
            "length": float(opt_length),
            "t_smooth": float(opt_t_smooth),
            "w_mean": float(w_mean),
            "w_p95": float(w_p95),
            "w_max": float(w_max),
        }
    except Exception:
        w_mean = 50.0
        opt_offset = float(baseline_offset_m) if baseline_offset_m is not None else round(w_mean * float(offset_w_mult), 2)
        opt_b_smooth = float(baseline_smoothing_m) if baseline_smoothing_m is not None else round(w_mean * float(baseline_smooth_w_mult), 2)
        opt_length = float(transect_length_m) if transect_length_m is not None else round(opt_offset + w_mean * (1.5 * float(length_w_p95_mult) + float(length_margin_w_mult)), 2)
        opt_t_smooth = float(transect_smoothing_m) if transect_smoothing_m is not None else round(w_mean * float(transect_smooth_w_mult), 2)
        return {
            "offset": opt_offset,
            "b_smooth": opt_b_smooth,
            "length": opt_length,
            "t_smooth": opt_t_smooth,
            "w_mean": w_mean,
            "w_p95": w_mean * 1.5,
            "w_max": w_mean * 2.0,
        }


def generate_right_bank_baseline(
    all_right_geoms: Sequence[Any],
    ref_right_geoms: Sequence[Any],
    offset_m: float,
    smoothing_m: float,
    left_geoms: Optional[Sequence[Any]] = None,
) -> LineString:
    """
    Constructs a smooth, bank-disjoint baseline on the absolute right flank of the
    multi-temporal migration envelope using scale-invariant tolerances.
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

    sample_dist = min(max(float(offset_m) * 2.0, 1.0), ref_line.length * 0.1)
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

    simp_tol = min(25.0, max(0.05, float(offset_m) * 0.02))
    buf_plan = compute_analytics_worker_plan(n_tasks=len(bank_geoms), mode="thread_geos")
    if buf_plan.outer_workers > 1 and len(bank_geoms) > 1:
        with ThreadPoolExecutor(max_workers=buf_plan.outer_workers) as pool:
            buffers = list(pool.map(lambda g: g.simplify(simp_tol).buffer(offset_m), bank_geoms))
    else:
        buffers = [g.simplify(simp_tol).buffer(offset_m) for g in bank_geoms]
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

    def _orient_start_to_end(pth: LineString) -> LineString:
        if Point(pth.coords[0]).distance(p_start_flank) > Point(pth.coords[-1]).distance(p_start_flank):
            return shapely.reverse(pth)
        return pth

    cand_a = _orient_start_to_end(path_a)
    cand_b = _orient_start_to_end(path_b)

    ref_r_probe = ref_line.simplify(max(0.5, float(offset_m) * 0.05))
    ref_l_probe = ref_lb.simplify(max(0.5, float(offset_m) * 0.05)) if ref_lb is not None else None

    def _flank_right_score(pth: LineString) -> Tuple[float, float]:
        """Score how consistently `pth` (upstream->downstream) stays on the right outer flank."""
        if pth.length <= 1e-6:
            return (-1.0, -1e9)
        eps_t = min(max(1.0, float(offset_m) * 0.25), pth.length * 0.02)
        pos_r = 0
        pos_l = 0
        n_valid = 0
        crosses_r: List[float] = []
        for frac in np.linspace(0.1, 0.9, 21):
            d = float(pth.length) * float(frac)
            pt = pth.interpolate(d)
            p1 = pth.interpolate(max(0.0, d - eps_t))
            p2 = pth.interpolate(min(pth.length, d + eps_t))
            vx, vy = p2.x - p1.x, p2.y - p1.y
            vn = math.hypot(vx, vy)
            if vn <= 1e-9:
                continue
            tx_i, ty_i = vx / vn, vy / vn
            _, qr = nearest_points(pt, ref_r_probe)
            cr = tx_i * (qr.y - pt.y) - ty_i * (qr.x - pt.x)
            crosses_r.append(cr)
            if cr > 0.0:
                pos_r += 1
            if ref_l_probe is not None:
                _, ql = nearest_points(pt, ref_l_probe)
                if (tx_i * (ql.y - pt.y) - ty_i * (ql.x - pt.x)) > 0.0:
                    pos_l += 1
            n_valid += 1
        if n_valid == 0:
            return (-1.0, -1e9)
        frac_score = float(pos_r) / n_valid + (float(pos_l) / n_valid if ref_l_probe is not None else 0.0)
        return (frac_score, float(np.median(crosses_r)))

    score_a = _flank_right_score(cand_a)
    score_b = _flank_right_score(cand_b)
    if abs(score_a[0] - score_b[0]) > 1e-6:
        chosen = cand_a if score_a[0] > score_b[0] else cand_b
    elif abs(score_a[1] - score_b[1]) > 1e-6:
        chosen = cand_a if score_a[1] > score_b[1] else cand_b
    else:
        mid_dist = ref_line.length * 0.5
        eps_mid = min(10.0, ref_line.length * 0.01)
        p_mid = ref_line.interpolate(mid_dist)
        p_before = ref_line.interpolate(max(0.0, mid_dist - eps_mid))
        p_after = ref_line.interpolate(min(ref_line.length, mid_dist + eps_mid))
        dx, dy = p_after.x - p_before.x, p_after.y - p_before.y
        length = math.hypot(dx, dy) or 1.0
        nx, ny = dy / length, -dx / length
        probe = Point(p_mid.x + offset_m * nx, p_mid.y + offset_m * ny)
        chosen = cand_a if cand_a.distance(probe) < cand_b.distance(probe) else cand_b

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

    ext_len = min(offset_m * 0.5, max(5.0, offset_m * 0.5))
    c0, cn = filtered_pts[0], filtered_pts[-1]
    p_ext_start = (c0[0] - ext_len * t_entry[0], c0[1] - ext_len * t_entry[1])
    p_ext_end = (cn[0] + ext_len * t_exit[0], cn[1] + ext_len * t_exit[1])
    raw_bl = LineString([p_ext_start] + filtered_pts + [p_ext_end])
    return smooth_polyline_gaussian(raw_bl, smoothing_m) if smoothing_m > 0 else raw_bl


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


def _chunk_linestrings_with_owner(
    lines: Sequence[LineString],
    max_verts: int = 64,
) -> Tuple[List[LineString], List[int]]:
    """
    Splits multi-thousand-vertex `LineString`s into vertex-bounded chunks while
    recording each chunk's source line index. Preserves exact segments with tight
    bounding boxes so `STRtree` rejects non-local reaches instead of scanning
    entire mega-river polylines on every transect query.
    """
    chunks: List[LineString] = []
    owners: List[int] = []
    step = max(2, int(max_verts) - 1)
    for owner_idx, g in enumerate(lines):
        if g is None or g.is_empty:
            continue
        coords = list(g.coords)
        n = len(coords)
        if n <= max_verts:
            chunks.append(g)
            owners.append(owner_idx)
        else:
            for start in range(0, n - 1, step):
                seg_coords = coords[start : start + max_verts]
                if len(seg_coords) >= 2:
                    chunks.append(LineString(seg_coords))
                    owners.append(owner_idx)
    return chunks, owners


def _safe_finite_uncy(raw_val: Any, default_uncy_m: float) -> float:
    """Returns finite positive uncertainty in meters, falling back to `default_uncy_m`."""
    if raw_val is None:
        return float(default_uncy_m)
    try:
        v = float(raw_val)
    except (TypeError, ValueError):
        return float(default_uncy_m)
    if math.isfinite(v) and v > 0.0:
        return v
    return float(default_uncy_m)


def _newey_west_hac_se(
    t_years: Sequence[float],
    distances: Sequence[float],
    weights: Sequence[float],
    w_intercept: float,
    w_slope: float,
    x_w: float,
    ss_xx_w: float,
) -> float:
    """
    Newey-West (1987) heteroskedasticity- and autocorrelation-consistent (HAC)
    standard error for WLS linear regression slope using a Bartlett kernel.
    """
    n = len(t_years)
    if n < 3 or ss_xx_w <= 1e-12:
        return float("nan")
    max_lag = max(1, min(int(math.floor(4.0 * ((n / 100.0) ** (2.0 / 9.0)))), n - 2))
    scores = [
        float(w) * (float(x) - x_w) * (float(y) - (w_intercept + w_slope * float(x)))
        for x, y, w in zip(t_years, distances, weights)
    ]
    omega = sum(s * s for s in scores)
    for lag in range(1, max_lag + 1):
        w_bartlett = 1.0 - (lag / float(max_lag + 1))
        cov_l = sum(scores[t] * scores[t - lag] for t in range(lag, n))
        omega += 2.0 * w_bartlett * cov_l
    # Small-sample degrees-of-freedom adjustment n / (n - 2)
    omega *= float(n) / float(n - 2)
    return math.sqrt(max(0.0, omega) / (ss_xx_w * ss_xx_w))


def _theil_sen_slope(t_years: Sequence[float], distances: Sequence[float]) -> Optional[float]:
    """Median pairwise slope estimator (Theil-Sen) robust to outlier epochs."""
    n = len(t_years)
    if n < 2:
        return None
    slopes: List[float] = []
    for i in range(n):
        ti = float(t_years[i])
        di = float(distances[i])
        for j in range(i + 1, n):
            dt = float(t_years[j]) - ti
            if abs(dt) > 1e-9:
                slopes.append((float(distances[j]) - di) / dt)
    if not slopes:
        return None
    return float(np.median(slopes))


def generate_non_crossing_transects(
    baseline: LineString,
    left_vl: Optional[VectorLayer],
    right_vl: Optional[VectorLayer],
    spacing_m: float,
    default_length_m: float,
    smoothing_dist_m: float,
    date_field: str,
    *,
    default_uncy_m: float = 10.0,
    min_dates: int = 2,
) -> Tuple[List[Tuple[int, LineString]], List[Dict[str, Any]]]:
    """
    Generates scale-invariant adaptive full-spanning orthogonal transects along
    `baseline`, computes intersections with all banklines using `STRtree` with
    direct predicate queries, filters to transects meeting `min_dates` coverage,
    and performs heap-accelerated greedy max-degree pruning for 0 crossings or overlaps.
    """
    macro_smooth = max(0.0, float(smoothing_dist_m))
    orientation_line = _to_single_line(smooth_polyline_gaussian(baseline, macro_smooth)) if macro_smooth > 0 else baseline
    shapely.prepare(orientation_line)

    span_bank_lines: List[LineString] = []
    for vl_src in (left_vl, right_vl):
        if vl_src is None:
            continue
        for g in vl_src.geometries:
            if g is None or g.is_empty:
                continue
            if isinstance(g, MultiLineString):
                span_bank_lines.extend(p for p in g.geoms if not p.is_empty)
            else:
                span_bank_lines.append(_to_single_line(g))
    span_chunks, _ = _chunk_linestrings_with_owner(span_bank_lines)
    span_tree = STRtree(span_chunks) if span_chunks else None

    candidates: Dict[int, LineString] = {}
    bl_len = float(baseline.length)
    orient_len = float(orientation_line.length)
    span = max(0.5, min(500.0, macro_smooth * 0.15, bl_len * 0.1)) if macro_smooth > 0 else max(0.5, min(float(spacing_m), bl_len * 0.05))
    max_test_len = max(float(default_length_m) * 2.0, 1.0)
    extend_margin = min(100.0, max(1.0, float(default_length_m) * 0.05))
    step_s = max(1e-3, float(spacing_m))

    s_dists = np.arange(0.0, bl_len, step_s)
    if len(s_dists) > 0:
        pts = shapely.line_interpolate_point(baseline, s_dists)
        pts_xy = shapely.get_coordinates(pts)
        near_d = shapely.line_locate_point(orientation_line, pts)
        p1_xy = shapely.get_coordinates(shapely.line_interpolate_point(orientation_line, np.maximum(0.0, near_d - span)))
        p2_xy = shapely.get_coordinates(shapely.line_interpolate_point(orientation_line, np.minimum(orient_len, near_d + span)))
        tangent_rad = np.arctan2(p2_xy[:, 1] - p1_xy[:, 1], p2_xy[:, 0] - p1_xy[:, 0])
        perp_rad = tangent_rad + (math.pi / 2.0)
        cos_p = np.cos(perp_rad)
        sin_p = np.sin(perp_rad)

        n_cands = len(s_dists)
        test_coords = np.empty((n_cands, 2, 2), dtype=np.float64)
        test_coords[:, 0, :] = pts_xy
        test_coords[:, 1, 0] = pts_xy[:, 0] + max_test_len * cos_p
        test_coords[:, 1, 1] = pts_xy[:, 1] + max_test_len * sin_p
        test_rays = shapely.linestrings(test_coords)

        farthest = np.zeros(n_cands, dtype=np.float64)
        if span_tree is not None:
            span_chunk_arr = np.asarray(span_chunks, dtype=object)
            pair_r, pair_c = span_tree.query(test_rays, predicate="intersects")
            if len(pair_r) > 0:
                inters = shapely.intersection(test_rays[pair_r], span_chunk_arr[pair_c])
                non_empty = ~shapely.is_empty(inters)
                if np.any(non_empty):
                    pr_ne = pair_r[non_empty]
                    in_ne = inters[non_empty]
                    type_ids = shapely.get_type_id(in_ne)
                    pt_mask = type_ids == 0
                    if np.any(pt_mask):
                        pt_xy = shapely.get_coordinates(in_ne[pt_mask])
                        ox = pts_xy[pr_ne[pt_mask], 0]
                        oy = pts_xy[pr_ne[pt_mask], 1]
                        d_hits = np.hypot(pt_xy[:, 0] - ox, pt_xy[:, 1] - oy)
                        np.maximum.at(farthest, pr_ne[pt_mask], d_hits)
                    other_idx = np.flatnonzero(~pt_mask)
                    for oi in other_idx:
                        r_i = int(pr_ne[oi])
                        g_int = in_ne[oi]
                        ox_i, oy_i = pts_xy[r_i, 0], pts_xy[r_i, 1]
                        gt = g_int.geom_type
                        if gt in ("MultiPoint", "GeometryCollection"):
                            for sub in g_int.geoms:
                                if sub.geom_type == "Point":
                                    dh = math.hypot(sub.x - ox_i, sub.y - oy_i)
                                    if dh > farthest[r_i]:
                                        farthest[r_i] = dh
                                elif sub.geom_type == "LineString" and len(sub.coords) > 0:
                                    mx, my = sub.coords[len(sub.coords) // 2][:2]
                                    dh = math.hypot(mx - ox_i, my - oy_i)
                                    if dh > farthest[r_i]:
                                        farthest[r_i] = dh
                        elif gt == "LineString" and len(g_int.coords) > 0:
                            mx, my = g_int.coords[len(g_int.coords) // 2][:2]
                            dh = math.hypot(mx - ox_i, my - oy_i)
                            if dh > farthest[r_i]:
                                farthest[r_i] = dh

        actual_len = np.where(farthest > 0.0, farthest + extend_margin, float(default_length_m))
        final_coords = np.empty((n_cands, 2, 2), dtype=np.float64)
        final_coords[:, 0, :] = pts_xy
        final_coords[:, 1, 0] = pts_xy[:, 0] + actual_len * cos_p
        final_coords[:, 1, 1] = pts_xy[:, 1] + actual_len * sin_p
        cand_geoms_arr = shapely.linestrings(final_coords)
        for idx_c in range(n_cands):
            candidates[idx_c + 1] = cand_geoms_arr[idx_c]

    # Compute intersections with left & right banks (bulk STRtree + parallel sides)
    def _intersect_side(vl: Optional[VectorLayer], side_label: str) -> Tuple[set, List[Dict[str, Any]]]:
        if vl is None or len(vl) == 0:
            return set(), []
        dates_set = set()
        bank_lines: List[LineString] = []
        bank_dates: List[datetime.date] = []
        bank_uncy: List[float] = []
        uncy_key = resolve_uncy_field(list(vl.records[0].keys())) if vl.records else None

        for g, rec in zip(vl.geometries, vl.records):
            if g is None or g.is_empty:
                continue
            d_obj = parse_date_value(rec.get(date_field))
            if d_obj is None:
                continue
            dates_set.add(d_obj)
            u_val = _safe_finite_uncy(rec.get(uncy_key) if uncy_key else None, default_uncy_m)
            parts = list(g.geoms) if isinstance(g, MultiLineString) else [g]
            for part in parts:
                bank_lines.append(part)
                bank_dates.append(d_obj)
                bank_uncy.append(u_val)

        if not bank_lines or not candidates:
            return dates_set, []

        chunks, owners = _chunk_linestrings_with_owner(bank_lines)
        chunk_arr = np.asarray(chunks, dtype=object)
        b_tree = STRtree(chunks)
        cand_tids = sorted(candidates.keys())
        cand_arr = np.asarray([candidates[t] for t in cand_tids], dtype=object)

        pair_t, pair_b = b_tree.query(cand_arr, predicate="intersects")
        if len(pair_t) == 0:
            return dates_set, []

        inters = shapely.intersection(cand_arr[pair_t], chunk_arr[pair_b])
        non_empty = ~shapely.is_empty(inters)
        if not np.any(non_empty):
            return dates_set, []

        pt_indices = pair_t[non_empty]
        pb_indices = pair_b[non_empty]
        in_ne = inters[non_empty]
        type_ids = shapely.get_type_id(in_ne)

        date_str_cache = {d: d.strftime("%Y-%m-%d") for d in dates_set}
        hits: List[Dict[str, Any]] = []
        seen_per_cand_bank: Dict[Tuple[int, int], List[Tuple[float, float]]] = defaultdict(list)

        for idx_hit in range(len(in_ne)):
            cand_tid = cand_tids[int(pt_indices[idx_hit])]
            bi = owners[int(pb_indices[idx_hit])]
            prev_pts = seen_per_cand_bank[(cand_tid, bi)]
            d_obj = bank_dates[bi]
            d_str = date_str_cache[d_obj]
            u_val = bank_uncy[bi]

            if type_ids[idx_hit] == 0:
                hit_pts = [in_ne[idx_hit]]
            else:
                g_int = in_ne[idx_hit]
                hit_pts = []
                gt = g_int.geom_type
                if gt in ("MultiPoint", "GeometryCollection"):
                    for sub in g_int.geoms:
                        if sub.geom_type == "Point":
                            hit_pts.append(sub)
                        elif sub.geom_type == "LineString" and len(sub.coords) > 0:
                            hit_pts.append(Point(sub.coords[len(sub.coords) // 2]))
                elif gt == "LineString" and len(g_int.coords) > 0:
                    hit_pts.append(Point(g_int.coords[len(g_int.coords) // 2]))

            for pt in hit_pts:
                px, py = pt.x, pt.y
                if any(abs(px - ox) < 1e-6 and abs(py - oy) < 1e-6 for ox, oy in prev_pts):
                    continue
                prev_pts.append((px, py))
                hits.append({
                    "TransectID": cand_tid,
                    "Bank_Side": side_label,
                    date_field: d_str,
                    "_date_obj": d_obj,
                    "Uncy_m": u_val,
                    "geometry": pt,
                })
        return dates_set, hits

    side_plan = compute_analytics_worker_plan(n_tasks=2, mode="thread_geos")
    if side_plan.outer_workers >= 2 and left_vl is not None and right_vl is not None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_l = pool.submit(_intersect_side, left_vl, "Left")
            fut_r = pool.submit(_intersect_side, right_vl, "Right")
            req_l_dates, hits_l = fut_l.result()
            req_r_dates, hits_r = fut_r.result()
    else:
        req_l_dates, hits_l = _intersect_side(left_vl, "Left")
        req_r_dates, hits_r = _intersect_side(right_vl, "Right")

    transect_dates: Dict[int, Dict[str, set]] = defaultdict(lambda: {"L": set(), "R": set()})
    for h in hits_l:
        transect_dates[h["TransectID"]]["L"].add(h["_date_obj"])
    for h in hits_r:
        transect_dates[h["TransectID"]]["R"].add(h["_date_obj"])

    req_min_l = min(max(1, int(min_dates)), len(req_l_dates)) if req_l_dates else 0
    req_min_r = min(max(1, int(min_dates)), len(req_r_dates)) if req_r_dates else 0

    cov_tids = []
    for cand_tid in sorted(candidates.keys()):
        l_ok = (len(transect_dates[cand_tid]["L"]) >= req_min_l) if req_l_dates else True
        r_ok = (len(transect_dates[cand_tid]["R"]) >= req_min_r) if req_r_dates else True
        if l_ok and r_ok:
            cov_tids.append(cand_tid)

    # Topological De-Confliction: Heap-accelerated greedy max-degree pruning
    # for 0 crossings AND 0 collinear overlaps
    surv_list = list(cov_tids)
    if len(surv_list) > 1:
        surv_geoms = np.asarray([candidates[t] for t in surv_list], dtype=object)
        t_tree = STRtree(surv_geoms)
        conflict_adj: Dict[int, set] = defaultdict(set)
        pair_i, pair_j = t_tree.query(surv_geoms, predicate="intersects")
        upper = pair_j > pair_i
        if np.any(upper):
            ui = pair_i[upper]
            uj = pair_j[upper]
            ga = surv_geoms[ui]
            gb = surv_geoms[uj]
            conf_mask = shapely.crosses(ga, gb) | shapely.overlaps(ga, gb)
            for pos_c in np.flatnonzero(conf_mask):
                ti = surv_list[int(ui[pos_c])]
                tj = surv_list[int(uj[pos_c])]
                conflict_adj[ti].add(tj)
                conflict_adj[tj].add(ti)

        surv_set = set(surv_list)
        degrees: Dict[int, int] = {t: len(conflict_adj[t]) for t in surv_list if conflict_adj[t]}
        heap: List[Tuple[int, int]] = [(-deg, t) for t, deg in degrees.items()]
        heapq.heapify(heap)
        while heap:
            neg_d, tid_cand = heapq.heappop(heap)
            if tid_cand not in surv_set:
                continue
            cur_d = degrees.get(tid_cand, 0)
            if cur_d <= 0:
                break
            if -neg_d != cur_d:
                continue
            surv_set.remove(tid_cand)
            degrees[tid_cand] = 0
            for nbr in conflict_adj[tid_cand]:
                if nbr in surv_set:
                    degrees[nbr] = degrees.get(nbr, 0) - 1
                    if degrees[nbr] > 0:
                        heapq.heappush(heap, (-degrees[nbr], nbr))
        final_tids = sorted(surv_set)
    else:
        final_tids = surv_list

    if not final_tids:
        raise ValueError("No transects met the bankline coverage and non-crossing criteria.")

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


def _compute_true_baseline_stations(
    baseline_geom: LineString,
    raw_stations: Sequence[float],
    crs: Optional[Union[int, str, pyproj.CRS]],
    *,
    max_segment_length_m: float = 10_000.0,
) -> np.ndarray:
    """
    Integrates true ellipsoidal along-baseline station distance ``∫ ds / k_seg``
    along ``baseline_geom`` segments using ``compute_local_scale_factors`` at each
    segment midpoint (subdividing segments longer than ``max_segment_length_m``).
    Avoids multi-kilometer drift from dividing cumulative station by a local ``k``.
    """
    raw_arr = np.asarray(raw_stations, dtype=np.float64)
    if (
        raw_arr.size == 0
        or crs is None
        or not isinstance(baseline_geom, LineString)
        or baseline_geom.is_empty
    ):
        return raw_arr
    seg_geom = (
        shapely.segmentize(baseline_geom, max_segment_length=float(max_segment_length_m))
        if (max_segment_length_m is not None and max_segment_length_m > 0.0)
        else baseline_geom
    )
    coords = np.asarray(seg_geom.coords, dtype=np.float64)
    if coords.shape[0] < 2:
        return raw_arr
    xy = coords[:, :2]
    seg_ds = np.hypot(np.diff(xy[:, 0]), np.diff(xy[:, 1]))
    ok = np.isfinite(seg_ds) & (seg_ds > 0.0)
    if not np.any(ok):
        return raw_arr
    seg_ds_ok = seg_ds[ok]
    mid_xy = 0.5 * (xy[:-1][ok] + xy[1:][ok])
    seg_k, _ = compute_local_scale_factors(shapely.points(mid_xy), crs)
    seg_k = np.where(np.isfinite(seg_k) & (seg_k > 1e-6), seg_k, 1.0)
    cum_raw = np.concatenate(([0.0], np.cumsum(seg_ds_ok)))
    cum_true = np.concatenate(([0.0], np.cumsum(seg_ds_ok / seg_k)))
    return np.interp(raw_arr, cum_raw, cum_true)


def _compute_bank_rates(
    intersections: List[Dict[str, Any]],
    bank_suffix: str,
    baseline_geom: Optional[LineString],
    nbm_field_name: str,
    scale_k: float = 1.0,
    default_uncy_m: float = 10.0,
) -> Dict[str, float]:
    """
    Computes signed along-transect bank change rates (`NBM`, `EPR`, `LRR`, `LRR_p`,
    `WLR`, `WLR_SE`, `WLR_HAC_SE`, `TheilSen`, `SCE`) plus sample size (`N_Epochs_*`)
    and elapsed span (`T_Span_yr`). Uses signed `ray_dist` consistently (falling
    back to `point.distance(baseline_geom)` only when `ray_dist` is absent) and
    divides raw projected distances by local linear scale factor `scale_k`.
    """
    if len(intersections) < 2:
        return {}
    k_eff = float(scale_k) if (math.isfinite(scale_k) and scale_k > 1e-6) else 1.0
    all_distances = []
    for item in intersections:
        if "ray_dist" in item and item["ray_dist"] is not None and math.isfinite(float(item["ray_dist"])):
            dist_m = float(item["ray_dist"]) / k_eff
        elif baseline_geom is not None:
            dist_m = float(item["point"].distance(baseline_geom)) / k_eff
        else:
            continue
        all_distances.append({
            "date": item["date"],
            "distance": dist_m,
            "uncy": _safe_finite_uncy(item.get("uncy"), default_uncy_m),
        })
    if len(all_distances) < 2:
        return {}
    all_distances.sort(key=lambda x: x["date"])
    oldest, newest = all_distances[0], all_distances[-1]

    nbm = newest["distance"] - oldest["distance"]
    if bank_suffix == "L":
        nbm = -nbm

    res: Dict[str, float] = {nbm_field_name: nbm}
    time_delta = (newest["date"] - oldest["date"]).days / 365.25
    if time_delta > 0:
        res[f"EPR_{bank_suffix}_m_yr"] = nbm / time_delta

    d_0 = oldest["date"]
    t_years = [(d["date"] - d_0).days / 365.25 for d in all_distances]
    distances = [d["distance"] for d in all_distances]
    uncies = [max(0.1, float(d["uncy"])) for d in all_distances]
    n_pts = len(t_years)
    res[f"N_Epochs_{bank_suffix}"] = int(n_pts)
    res["T_Span_yr"] = float(time_delta)

    # Shoreline Change Envelope (Himmelstoss et al. 2021): always >= 0
    res[f"SCE_{bank_suffix}_m"] = float(max(distances) - min(distances))

    # Robust non-parametric Theil-Sen median slope
    ts_slope = _theil_sen_slope(t_years, distances)
    if ts_slope is not None:
        res[f"TheilSen_{bank_suffix}_m_yr"] = float(-ts_slope if bank_suffix == "L" else ts_slope)

    x_var_ok = n_pts >= 2 and float(np.var(t_years)) > 0.0
    y_var_ok = n_pts >= 2 and float(np.var(distances)) > 0.0
    try:
        if x_var_ok:
            slope, _, r_val, p_val, _ = linregress(t_years, distances)
            lrr = float(slope)
            if bank_suffix == "L":
                lrr = -lrr
            res[f"LRR_{bank_suffix}_m_yr"] = lrr
            # Guard R2 and p-value as NaN when n < 3 or response has zero variance
            if n_pts >= 3 and y_var_ok and math.isfinite(float(r_val)) and math.isfinite(float(p_val)):
                res[f"LRR_{bank_suffix}_R2"] = float(r_val ** 2)
                res[f"LRR_{bank_suffix}_p"] = float(p_val)
            else:
                res[f"LRR_{bank_suffix}_R2"] = float("nan")
                res[f"LRR_{bank_suffix}_p"] = float("nan")
        else:
            res[f"LRR_{bank_suffix}_R2"] = float("nan")
            res[f"LRR_{bank_suffix}_p"] = float("nan")
    except Exception:
        res[f"LRR_{bank_suffix}_p"] = float("nan")

    try:
        weights = [1.0 / (u * u) for u in uncies]
        w_sum = sum(weights)
        x_w = sum(w * x for w, x in zip(weights, t_years)) / w_sum
        y_w = sum(w * y for w, y in zip(weights, distances)) / w_sum
        ss_xx_w = sum(w * (x - x_w) ** 2 for w, x in zip(weights, t_years))
        ss_xy_w = sum(w * (x - x_w) * (y - y_w) for w, x, y in zip(weights, t_years, distances))
        if ss_xx_w > 1e-12:
            w_slope = ss_xy_w / ss_xx_w
            w_intercept = y_w - w_slope * x_w
            wlr = w_slope
            if bank_suffix == "L":
                wlr = -wlr
            ss_tot_w = sum(w * (y - y_w) ** 2 for w, y in zip(weights, distances))
            ss_res_w = sum(w * (y - (w_intercept + w_slope * x)) ** 2 for w, x, y in zip(weights, t_years, distances))
            wlr_r2 = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-12 else 1.0
            if n_pts > 2:
                s2_w = ss_res_w / (n_pts - 2)
                wlr_se = math.sqrt(max(0.0, s2_w / ss_xx_w))
                wlr_hac_se = _newey_west_hac_se(t_years, distances, weights, w_intercept, w_slope, x_w, ss_xx_w)
            else:
                dt_yrs = abs(t_years[1] - t_years[0])
                wlr_se = math.hypot(uncies[0], uncies[1]) / max(1.0 / 365.25, dt_yrs)
                wlr_hac_se = wlr_se
            res[f"WLR_{bank_suffix}_m_yr"] = float(wlr)
            res[f"WLR_{bank_suffix}_R2"] = float(wlr_r2) if n_pts >= 3 else float("nan")
            res[f"WLR_{bank_suffix}_SE"] = float(wlr_se)
            res[f"WLR_{bank_suffix}_HAC_SE"] = float(wlr_hac_se)
    except Exception:
        pass
    return res


def analyze_bank_change(
    left_bank: str,
    right_bank: str,
    date_field: str = "Date",
    transect_spacing: Union[float, str, None] = 100.0,
    out_transects: str = "river_change_statistics.gpkg",
    out_baseline: Optional[str] = None,
    out_intersects: Optional[str] = None,
    *,
    left_layer: Optional[str] = None,
    right_layer: Optional[str] = None,
    transects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    offset_w_mult: float = 1.35,
    baseline_smooth_w_mult: float = 4.0,
    length_w_p95_mult: float = 1.45,
    length_margin_w_mult: float = 0.50,
    transect_smooth_w_mult: float = 15.0,
    baseline_offset_m: Optional[float] = None,
    baseline_smoothing_m: Optional[float] = None,
    transect_length_m: Optional[float] = None,
    transect_smoothing_m: Optional[float] = None,
    default_uncy_m: float = 10.0,
    auto_orient_banks: bool = True,
    multi_hit_policy: str = "continuity",
    epoch_pair_tolerance_days: int = 30,
    min_dates: int = 2,
) -> BankChangeResult:
    """
    Tool 1: Pure-Python, ZERO-ArcPy River Bank Change Analysis.

    Auto-reprojects `EPSG:3857` inputs to local UTM via `DynamicUTMTransformer`,
    enforces upstream-to-downstream bank vertex orientation, auto-parameterizes
    baseline/transect geometry purely in dimensionless multiples of contemporary
    channel width `W_mean` (honoring explicit caller overrides), preserves full
    `datetime.date` fractional years, resolves omega-bend multi-hits deterministically,
    and computes transect change rate statistics (`NBM`, `EPR`, `LRR`, `LRR_R2`, `WLR`, `WLR_R2`,
    `WLR_SE`, `Width_<epoch>_m`, `Mean_Width_m`, `Station_m`, `Mean_Uncy_m`).
    """
    left_vl = read_vector(left_bank, layer=left_layer) if left_bank else None
    right_vl = read_vector(right_bank, layer=right_layer) if right_bank else None

    primary_vl = right_vl if right_vl is not None else left_vl
    if primary_vl is None or len(primary_vl) == 0:
        raise ValueError("At least one non-empty input bankline must be provided.")

    # Auto-reproject EPSG:3857 or geographic (EPSG:4326) -> local metric UTM first
    if right_vl is not None:
        [right_vl, left_vl], crs_info = reproject_layers_if_web_mercator(
            [right_vl, left_vl], context_label="Tool 2.1 (analyze_bank_change)"
        )
    else:
        [left_vl], crs_info = reproject_layers_if_web_mercator(
            [left_vl], context_label="Tool 2.1 (analyze_bank_change)"
        )

    primary_vl = right_vl if right_vl is not None else left_vl
    if not primary_vl.is_projected:
        raise ValueError(
            "CRITICAL ERROR: Input banklines must have a Projected or Geographic CRS "
            "to calculate accurate linear distances."
        )
    crs = primary_vl.crs
    if left_vl is not None and right_vl is not None and left_vl.crs != right_vl.crs:
        tf = pyproj.Transformer.from_crs(left_vl.crs, crs, always_xy=True).transform
        left_vl = VectorLayer(
            geometries=[shp_transform(tf, g) if (g is not None and not g.is_empty) else g for g in left_vl.geometries],
            records=[dict(r) for r in left_vl.records],
            crs=crs,
            layer_name=left_vl.layer_name,
            geom_type=left_vl.geom_type,
        )

    if right_vl is None:
        raise ValueError("Right Bank is required for automatic baseline generation.")

    r_cols = list(right_vl.records[0].keys()) if right_vl.records else []
    l_cols = list(left_vl.records[0].keys()) if (left_vl is not None and left_vl.records) else []
    resolved_r_date = resolve_date_field(r_cols, date_field)
    resolved_l_date = resolve_date_field(l_cols, date_field) if l_cols else resolved_r_date
    if left_vl is not None and resolved_l_date != resolved_r_date and l_cols:
        for rec in left_vl.records:
            if resolved_r_date not in rec and resolved_l_date in rec:
                rec[resolved_r_date] = rec[resolved_l_date]
    date_field = resolved_r_date

    orientation_info: Dict[str, Any] = {"right_reversed": False, "left_reversed": False, "median_cross": None}
    if auto_orient_banks:
        left_vl, right_vl, orientation_info = enforce_upstream_to_downstream_banks(left_vl, right_vl, date_field)

    morph = auto_detect_optimal_morphometry(
        left_vl,
        right_vl,
        date_field,
        offset_w_mult=offset_w_mult,
        baseline_smooth_w_mult=baseline_smooth_w_mult,
        length_w_p95_mult=length_w_p95_mult,
        length_margin_w_mult=length_margin_w_mult,
        transect_smooth_w_mult=transect_smooth_w_mult,
        baseline_offset_m=baseline_offset_m,
        baseline_smoothing_m=baseline_smoothing_m,
        transect_length_m=transect_length_m,
        transect_smoothing_m=transect_smoothing_m,
    )

    if transect_spacing is None or str(transect_spacing).strip().lower() == "auto":
        spacing_m = max(1.0, round(morph["w_mean"] * 0.5, 2))
    else:
        spacing_m = parse_linear_unit(transect_spacing, default_val=100.0)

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
        default_uncy_m=default_uncy_m,
        min_dates=min_dates,
    )

    sorted_tids = [int(tid_val) for tid_val, _ in clean_transects]
    t_geom_map = {int(tid_val): t_geom for tid_val, t_geom in clean_transects}

    # True local linear projection scale factor k per transect
    scale_k_arr, _ = compute_local_scale_factors([t_geom for _, t_geom in clean_transects], crs)
    scale_k_map = {
        int(tid_val): float(scale_k_arr[idx]) if (math.isfinite(scale_k_arr[idx]) and scale_k_arr[idx] > 1e-6) else 1.0
        for idx, (tid_val, _) in enumerate(clean_transects)
    }

    # Unified deterministic multi-hit disambiguation (distance along transect ray from baseline origin)
    raw_hit_items: List[Dict[str, Any]] = []
    unique_dates_set = set()
    for hit_idx, h in enumerate(clean_hits):
        tid_val = int(h["TransectID"])
        d_obj = h["_date_obj"]
        side_char = "L" if h["Bank_Side"] == "Left" else "R"
        unique_dates_set.add(d_obj)
        tg = t_geom_map[tid_val]
        ox, oy = tg.coords[0][:2]
        ex, ey = tg.coords[-1][:2]
        t_len = math.hypot(ex - ox, ey - oy) or 1.0
        ux, uy = (ex - ox) / t_len, (ey - oy) / t_len
        pt = h["geometry"]
        ray_dist = (pt.x - ox) * ux + (pt.y - oy) * uy
        raw_hit_items.append({
            "hit_idx": hit_idx,
            "tid": tid_val,
            "date": d_obj,
            "orig_date": d_obj,
            "side": side_char,
            "dist": float(ray_dist),
            "point": pt,
            "uncy": _safe_finite_uncy(h.get("Uncy_m"), default_uncy_m),
        })

    date_map, _, paired_groups = pair_complementary_bank_dates(
        raw_hit_items, tolerance_days=epoch_pair_tolerance_days
    )
    if paired_groups:
        logger.info(
            "Paired %d complementary single-bank survey group(s): %s",
            len(paired_groups),
            [(str(rep), [str(x) for x in grp]) for rep, grp in paired_groups],
        )
    for item in raw_hit_items:
        item["date"] = date_map.get(item["date"], item["date"])
    unique_dates_set = {item["date"] for item in raw_hit_items}

    resolved_hits = disambiguate_bank_hits(raw_hit_items, sorted_tids=sorted_tids, policy=multi_hit_policy)
    selected_hit_indices = {int(item["hit_idx"]) for item in resolved_hits.values() if "hit_idx" in item}

    all_intersects: Dict[int, Dict[datetime.date, Dict[str, Any]]] = defaultdict(lambda: defaultdict(dict))
    for (tid_val, d_obj, side_char), item in resolved_hits.items():
        all_intersects[tid_val][d_obj][side_char] = {
            "point": item["point"],
            "ray_dist": item["dist"],
            "uncy": item["uncy"],
            "orig_date": item.get("orig_date", d_obj),
        }

    sorted_dates = sorted(unique_dates_set)
    sorted_years = sorted({d.year for d in sorted_dates})
    years_unique = len(sorted_dates) == len(sorted_years)

    def _date_tag(d: datetime.date) -> str:
        return str(d.year) if years_unique else d.strftime("%Y%m%d")

    min_tag = _date_tag(sorted_dates[0]) if sorted_dates else None
    max_tag = _date_tag(sorted_dates[-1]) if sorted_dates else None
    nbm_l_field = f"NBM_{min_tag}_{max_tag}_L_m" if min_tag and max_tag else "NBM_L_m"
    nbm_r_field = f"NBM_{min_tag}_{max_tag}_R_m" if min_tag and max_tag else "NBM_R_m"

    shapely.prepare(baseline_geom)
    start_pts = shapely.points([t_geom.coords[0][:2] for _, t_geom in clean_transects])
    raw_stations = shapely.line_locate_point(baseline_geom, start_pts)
    true_stations = _compute_true_baseline_stations(baseline_geom, raw_stations, crs)
    transect_records: List[Dict[str, Any]] = []
    transect_geoms: List[LineString] = []
    for idx_t, (tid_val, t_geom) in enumerate(clean_transects):
        k_local = scale_k_map.get(int(tid_val), 1.0)
        station_m = float(true_stations[idx_t])
        rec: Dict[str, Any] = {
            "TransectID": int(tid_val),
            "Station_m": station_m,
            "Scale_Correction_k": k_local,
        }
        t_ints = all_intersects.get(tid_val, {})
        left_rate_data = [
            {"date": p["L"]["orig_date"], "point": p["L"]["point"], "ray_dist": p["L"]["ray_dist"], "uncy": p["L"]["uncy"]}
            for d, p in t_ints.items() if "L" in p
        ]
        right_rate_data = [
            {"date": p["R"]["orig_date"], "point": p["R"]["point"], "ray_dist": p["R"]["ray_dist"], "uncy": p["R"]["uncy"]}
            for d, p in t_ints.items() if "R" in p
        ]

        if left_rate_data:
            rec.update(_compute_bank_rates(left_rate_data, "L", baseline_geom, nbm_l_field, scale_k=k_local, default_uncy_m=default_uncy_m))
        if right_rate_data:
            r_rates = _compute_bank_rates(right_rate_data, "R", baseline_geom, nbm_r_field, scale_k=k_local, default_uncy_m=default_uncy_m)
            if "T_Span_yr" in rec and "T_Span_yr" in r_rates:
                r_rates["T_Span_yr"] = max(float(rec["T_Span_yr"]), float(r_rates["T_Span_yr"]))
            rec.update(r_rates)

        widths_row: List[float] = []
        uncies_row: List[float] = []
        for d in sorted_dates:
            ydata = t_ints.get(d)
            if ydata:
                if "L" in ydata:
                    uncies_row.append(float(ydata["L"]["uncy"]))
                if "R" in ydata:
                    uncies_row.append(float(ydata["R"]["uncy"]))
                if "L" in ydata and "R" in ydata:
                    pl = ydata["L"]["point"]
                    pr = ydata["R"]["point"]
                    w = math.hypot(pl.x - pr.x, pl.y - pr.y) / k_local
                    rec[f"Width_{_date_tag(d)}_m"] = w
                    widths_row.append(w)
        if widths_row:
            rec["Mean_Width_m"] = float(np.mean(widths_row))
        if uncies_row:
            rec["Mean_Uncy_m"] = float(np.mean(uncies_row))

        transect_geoms.append(t_geom)
        transect_records.append(rec)

    t_container, t_parsed_layer, t_drv = split_vector_target(out_transects, layer=transects_layer)
    t_out_layer = t_parsed_layer or (
        os.path.splitext(os.path.basename(t_container))[0]
        if t_drv in ("GPKG", "OpenFileGDB", "SQLite")
        else "river_change_statistics"
    )
    t_vl_out = VectorLayer(
        geometries=transect_geoms,
        records=transect_records,
        crs=crs,
        layer_name=t_out_layer,
        geom_type="MultiLineString",
    )
    t_written = write_vector(t_container, t_vl_out, layer=t_out_layer)

    b_k = float(np.median(scale_k_arr)) if len(scale_k_arr) > 0 else 1.0
    b_vl_out = VectorLayer(
        geometries=[baseline_geom],
        records=[{"Name": "Right_Bank_Baseline", "Length_m": float(baseline_geom.length) / b_k}],
        crs=crs,
        layer_name="baseline",
        geom_type="MultiLineString",
    )
    b_written: Optional[str] = None
    if out_baseline:
        b_container, b_parsed_layer, b_drv = split_vector_target(out_baseline, layer=baseline_layer)
        b_out_layer = b_parsed_layer or ("baseline" if b_drv in ("GPKG", "OpenFileGDB", "SQLite") else None)
        b_vl_out.layer_name = b_out_layer or "baseline"
        b_written = write_vector(b_container, b_vl_out, layer=b_out_layer)

    i_geoms = [h["geometry"] for h in clean_hits]
    i_recs = []
    for idx_h, h in enumerate(clean_hits):
        r_item = {k: v for k, v in h.items() if k not in ("geometry", "_date_obj")}
        r_item["Selected"] = 1 if idx_h in selected_hit_indices else 0
        i_recs.append(r_item)
    i_vl_out = VectorLayer(
        geometries=i_geoms,
        records=i_recs,
        crs=crs,
        layer_name="intersects",
        geom_type="Point",
    )
    i_written: Optional[str] = None
    if out_intersects:
        i_container, i_parsed_layer, i_drv = split_vector_target(out_intersects, layer=intersects_layer)
        i_out_layer = i_parsed_layer or ("intersects" if i_drv in ("GPKG", "OpenFileGDB", "SQLite") else None)
        i_vl_out.layer_name = i_out_layer or "intersects"
        i_written = write_vector(i_container, i_vl_out, layer=i_out_layer)

    return BankChangeResult(
        transects_path=t_written,
        baseline_path=b_written,
        intersects_path=i_written,
        n_transects=len(clean_transects),
        years=sorted_years,
        crs_epsg=primary_vl.epsg,
        morphometry=morph,
        transects_df=pd.DataFrame(transect_records),
        dates=sorted_dates,
        reprojected_from_3857=bool(crs_info.get("reprojected_from_3857", False)),
        reprojected_from_geographic=bool(crs_info.get("reprojected_from_geographic", False)),
        source_crs_epsg=crs_info.get("source_crs_epsg"),
        orientation_info=orientation_info,
        transects_vl=t_vl_out,
        intersects_vl=i_vl_out,
        baseline_vl=b_vl_out,
    )


def resolve_date_field(columns: Sequence[str], requested: str = "Date") -> str:
    """Resolves `requested` case-insensitively, falling back to standard date/year fields."""
    if not columns:
        return requested
    col_map = {str(c).lower(): str(c) for c in columns}
    req = str(requested or "Date").strip()
    if req.lower() in col_map:
        return col_map[req.lower()]
    for cand in ("Date", "Year", "survey_date", "DATE", "DSAS_date"):
        if cand.lower() in col_map:
            return col_map[cand.lower()]
    return req


def resolve_uncy_field(columns: Sequence[str]) -> Optional[str]:
    """Resolves bank positional uncertainty column case-insensitively."""
    if not columns:
        return None
    col_map = {str(c).lower(): str(c) for c in columns}
    for cand in ("uncy_m", "uncertainty", "uncy", "mean_uncy_m", "dsas_uncy"):
        if cand in col_map:
            return col_map[cand]
    return None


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
    date_field: str = "Date",
    period_mode: str = "All Possible Pairwise Combinations",
    period_combinations: Optional[Sequence[Tuple[Any, Any]]] = None,
    *,
    out_transects: Optional[str] = None,
    transects_layer: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    baseline_layer: Optional[str] = None,
    multi_hit_policy: str = "continuity",
    default_uncy_m: float = 10.0,
    epoch_pair_tolerance_days: int = 30,
    lod_multiplier: float = 1.0,
    write_output: bool = True,
    _transects_vl: Optional[VectorLayer] = None,
    _intersects_vl: Optional[VectorLayer] = None,
    _baseline_vl: Optional[VectorLayer] = None,
) -> Dict[str, Any]:
    """
    Tool 2: Pure-Python Custom Period Change Calculator (`NBM_<y1>_<y2>_{L,R}_m`,
    `EPR_<y1>_<y2>_{L,R}_m_yr`, `LoD_<y1>_<y2>_{L,R}_m`, and
    `EPR_<y1>_<y2>_unc_m_yr`). Auto-reprojects `EPSG:3857`/geographic inputs to
    a continuous metric CRS, divides displacements by local `Scale_Correction_k`,
    uses signed `ray_dist` consistently with Tools 2.1 and 2.3, and validates
    format column limits BEFORE mutating any layer.
    """
    t_vl = _transects_vl if _transects_vl is not None else read_vector(transects, layer=transects_layer)
    if _intersects_vl is not None:
        i_vl = _intersects_vl
        if i_vl.crs != t_vl.crs:
            i_vl = VectorLayer(
                geometries=reproject_geometries(i_vl.geometries, i_vl.crs, t_vl.crs),
                records=i_vl.records,
                crs=t_vl.crs,
                layer_name=i_vl.layer_name,
                geom_type=i_vl.geom_type,
            )
    else:
        i_vl = read_vector(intersects, layer=intersects_layer, target_crs=t_vl.crs)
    if _baseline_vl is not None:
        b_vl = _baseline_vl
        if b_vl.crs != t_vl.crs:
            b_vl = VectorLayer(
                geometries=reproject_geometries(b_vl.geometries, b_vl.crs, t_vl.crs),
                records=b_vl.records,
                crs=t_vl.crs,
                layer_name=b_vl.layer_name,
                geom_type=b_vl.geom_type,
            )
    else:
        b_vl = read_vector(baseline, layer=baseline_layer, target_crs=t_vl.crs)

    [t_vl, i_vl, b_vl], crs_info = reproject_layers_if_web_mercator(
        [t_vl, i_vl, b_vl], context_label="Tool 2.2 (calculate_custom_period_change)"
    )
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected or Geographic Coordinate System.")

    baseline_geom = unary_union([g for g in b_vl.geometries if g is not None and not g.is_empty])
    shapely.prepare(baseline_geom)

    i_cols = list(i_vl.records[0].keys()) if i_vl.records else []
    bank_field = _find_field_ci(i_cols, ["Bank_Side", "Bank Side", "Bank", "Side"], ["bank", "side"])
    i_tid_field = _find_field_ci(i_cols, ["TransectID", "Transect_ID", "TransectId"], ["transect"])
    actual_date_field = resolve_date_field(i_cols, date_field)
    uncy_field = resolve_uncy_field(i_cols)

    t_cols = list(dict.fromkeys(k for rec in t_vl.records for k in rec.keys()))
    t_tid_field = _find_field_ci(t_cols, ["TransectID", "Transect_ID", "TransectId"], ["transect"])

    # Build transect ray basis and local scale factors
    transect_rays: Dict[int, Tuple[float, float, float, float]] = {}
    ordered_t_geoms: List[Any] = []
    ordered_t_ids: List[int] = []
    for geom, rec in zip(t_vl.geometries, t_vl.records):
        tid_val = rec.get(t_tid_field)
        if tid_val is None or geom is None or geom.is_empty:
            continue
        tid_int = int(tid_val)
        ordered_t_ids.append(tid_int)
        ordered_t_geoms.append(geom)
        coords = list(geom.geoms[0].coords if hasattr(geom, "geoms") else geom.coords)
        if len(coords) >= 2:
            x0, y0 = coords[0][:2]
            x1, y1 = coords[-1][:2]
            tlen = math.hypot(x1 - x0, y1 - y0) or 1.0
            transect_rays[tid_int] = (float(x0), float(y0), (x1 - x0) / tlen, (y1 - y0) / tlen)
    sorted_tids = sorted(set(ordered_t_ids))
    scale_k_arr, _ = compute_local_scale_factors(ordered_t_geoms, t_vl.crs)
    scale_k_map = {
        tid_i: float(scale_k_arr[idx]) if (math.isfinite(scale_k_arr[idx]) and scale_k_arr[idx] > 1e-6) else 1.0
        for idx, tid_i in enumerate(ordered_t_ids)
    }

    raw_hits_all: List[Dict[str, Any]] = []
    for geom, rec in zip(i_vl.geometries, i_vl.records):
        if geom is None or geom.is_empty:
            continue
        tid = rec.get(i_tid_field)
        d_obj = parse_date_value(rec.get(actual_date_field))
        b_code = _bank_code(rec.get(bank_field))
        if tid is None or d_obj is None or b_code is None:
            continue
        tid_int = int(tid)
        pt = geom.centroid if geom.geom_type != "Point" else geom
        if tid_int in transect_rays:
            ox, oy, ux, uy = transect_rays[tid_int]
            ray_dist = (pt.x - ox) * ux + (pt.y - oy) * uy
        else:
            ray_dist = float(pt.distance(baseline_geom))
        uncy_val = _safe_finite_uncy(rec.get(uncy_field) if uncy_field else None, default_uncy_m)
        raw_hits_all.append({
            "tid": tid_int,
            "date": d_obj,
            "orig_date": d_obj,
            "side": b_code,
            "dist": float(ray_dist),
            "uncy": uncy_val,
        })

    # Always pair complementary single-bank survey dates (even when period_combinations is provided)
    date_map: Dict[datetime.date, datetime.date] = {}
    if raw_hits_all:
        date_map, _, paired_groups = pair_complementary_bank_dates(
            raw_hits_all, tolerance_days=epoch_pair_tolerance_days
        )
        if paired_groups:
            for item in raw_hits_all:
                item["date"] = date_map.get(item["date"], item["date"])

    available_dates = sorted({h["date"] for h in raw_hits_all})
    if len(available_dates) < 2:
        available_dates = sorted({
            d for d in (parse_date_value(rec.get(actual_date_field)) for rec in i_vl.records) if d is not None
        })
    if len(available_dates) < 2:
        raise ValueError("At least two distinct survey dates are required in intersects.")

    raw_pairs: List[Tuple[datetime.date, datetime.date]] = []
    if period_combinations:
        for s_raw, e_raw in period_combinations:
            s_m = resolve_period_date(
                s_raw,
                available_dates,
                date_map=date_map,
                tolerance_days=epoch_pair_tolerance_days,
            )
            e_m = resolve_period_date(
                e_raw,
                available_dates,
                date_map=date_map,
                tolerance_days=epoch_pair_tolerance_days,
            )
            if s_m is None or e_m is None or s_m >= e_m:
                logger.warning(
                    "Skipping unmatched or invalid custom period pair (%r, %r) -> (%s, %s); available dates include %s",
                    s_raw,
                    e_raw,
                    s_m,
                    e_m,
                    [d.isoformat() for d in available_dates[:5]],
                )
                continue
            raw_pairs.append((s_m, e_m))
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
        sample = [d.isoformat() for d in available_dates[:5]]
        raise ValueError(
            f"No valid period combinations with Start Date < End Date were found. "
            f"Available survey dates include: {sample}"
        )

    # Pre-validate target format column limit BEFORE building or writing any columns!
    target = out_transects or transects
    existing_col_set = {c.lower() for c in t_cols}
    years = [d.year for d in ({s for s, _ in unique_pairs} | {e for _, e in unique_pairs})]
    years_unique = len(years) == len(set(years))

    def _tag(d: datetime.date) -> str:
        if (d.month == 1 and d.day == 1) or years_unique:
            return str(d.year)
        return d.strftime("%Y%m%d")

    planned_new_cols = set()
    for s_date, e_date in unique_pairs:
        s_tag, e_tag = _tag(s_date), _tag(e_date)
        for cname in (
            f"NBM_{s_tag}_{e_tag}_L_m",
            f"NBM_{s_tag}_{e_tag}_R_m",
            f"EPR_{s_tag}_{e_tag}_L_m_yr",
            f"EPR_{s_tag}_{e_tag}_R_m_yr",
            f"LoD_{s_tag}_{e_tag}_L_m",
            f"LoD_{s_tag}_{e_tag}_R_m",
            f"EPR_{s_tag}_{e_tag}_unc_m_yr",
        ):
            if cname.lower() not in existing_col_set:
                planned_new_cols.add(cname)

    validate_field_count_for_format(
        target,
        len(t_cols) + len(planned_new_cols),
        context="Tool 2.2 (calculate_custom_period_change)",
    )

    all_needed_dates = {s for s, _ in unique_pairs} | {e for _, e in unique_pairs}
    raw_hits = [h for h in raw_hits_all if h["date"] in all_needed_dates]

    resolved = disambiguate_bank_hits(raw_hits, sorted_tids=sorted_tids, policy=multi_hit_policy)
    data_by_tid: Dict[int, Dict[Tuple[datetime.date, str], Tuple[float, float]]] = defaultdict(dict)
    for (tid_int, d_obj, b_code), item in resolved.items():
        k_local = scale_k_map.get(tid_int, 1.0)
        data_by_tid[tid_int][(d_obj, b_code)] = (float(item["dist"]) / k_local, float(item["uncy"]))

    lod_mult = max(0.0, float(lod_multiplier))
    created_fields: List[str] = []
    for s_date, e_date in unique_pairs:
        s_tag, e_tag = _tag(s_date), _tag(e_date)
        nl, nr = f"NBM_{s_tag}_{e_tag}_L_m", f"NBM_{s_tag}_{e_tag}_R_m"
        el, er = f"EPR_{s_tag}_{e_tag}_L_m_yr", f"EPR_{s_tag}_{e_tag}_R_m_yr"
        ul_f, ur_f = f"LoD_{s_tag}_{e_tag}_L_m", f"LoD_{s_tag}_{e_tag}_R_m"
        epr_unc_f = f"EPR_{s_tag}_{e_tag}_unc_m_yr"
        created_fields.extend([nl, nr, el, er, ul_f, ur_f, epr_unc_f])
        time_years = (e_date - s_date).days / 365.25
        for rec in t_vl.records:
            for fname in (nl, nr, el, er, ul_f, ur_f, epr_unc_f):
                rec.setdefault(fname, None)
            tid_val = rec.get(t_tid_field)
            if tid_val is None:
                continue
            t_dict = data_by_tid.get(int(tid_val), {})
            lod_l: Optional[float] = None
            lod_r: Optional[float] = None
            if (s_date, "L") in t_dict and (e_date, "L") in t_dict:
                d_s, u_s = t_dict[(s_date, "L")]
                d_e, u_e = t_dict[(e_date, "L")]
                nbm_l = -(d_e - d_s)
                lod_l = math.hypot(u_s, u_e) * lod_mult
                rec[nl] = nbm_l
                rec[ul_f] = lod_l
                if time_years > 0:
                    rec[el] = nbm_l / time_years
            if (s_date, "R") in t_dict and (e_date, "R") in t_dict:
                d_s, u_s = t_dict[(s_date, "R")]
                d_e, u_e = t_dict[(e_date, "R")]
                nbm_r = d_e - d_s
                lod_r = math.hypot(u_s, u_e) * lod_mult
                rec[nr] = nbm_r
                rec[ur_f] = lod_r
                if time_years > 0:
                    rec[er] = nbm_r / time_years
            if time_years > 0 and (lod_l is not None or lod_r is not None):
                period_lod = max(v for v in (lod_l, lod_r) if v is not None)
                rec[epr_unc_f] = period_lod / time_years

    written: Optional[str] = None
    if write_output:
        t_container, t_parsed_layer, _ = split_vector_target(target, layer=transects_layer)
        out_lyr = t_parsed_layer or t_vl.layer_name
        written = write_vector(t_container, t_vl, layer=out_lyr)
    return {
        "output_path": written,
        "periods": [(s.isoformat(), e.isoformat()) for s, e in unique_pairs],
        "fields_added": created_fields,
        "n_transects": len(t_vl),
        "lod_multiplier": lod_mult,
        "reprojected_from_3857": bool(crs_info.get("reprojected_from_3857", False)),
        "crs_epsg": crs_info.get("crs_epsg"),
        "transects_vl": t_vl,
    }
