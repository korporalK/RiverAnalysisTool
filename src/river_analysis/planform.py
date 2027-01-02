# -*- coding: utf-8 -*-
"""
river_analysis.planform
=======================

Tool 2B.1 (Track 2B Polygons): Pure-Python (ZERO ArcPy) Morphology-Independent Planform Polygon Budget
& Braiding Intensity Analyzer.

Parallel polygon-first track complementing transect-based change analysis
(Track 2A, Tools 2A.1-2A.4) for multi-thread braided, anabranching, and rapidly shifting corridors (e.g. Brahmaputra-Jamuna,
Ucayali, Kosi) where fixed rays cannot track mid-channel bars, island splitting,
or avulsions.

Implements peer-reviewed area-based planform metrics corrected by true local
ellipsoidal scale factors (`compute_local_scale_factors`):
  - Effective wetted width excluding islands (Yamazaki et al., 2014).
  - Braiding intensity index (Egozi & Ashmore, 2008).
  - Polygon erosion / accretion / unchanged / gross reworking budgets,
    lateral mobility, channel turnover rate, and LoD sliver filtering
    (Wickert et al., 2013; Rowland et al., 2016; Schwenk et al., 2017;
    Greenberg et al., 2023).
"""

from __future__ import annotations

import datetime
import logging
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Polygon,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from river_analysis._resources import compute_analytics_worker_plan
from river_analysis.change import (
    reproject_layers_if_web_mercator,
    resolve_date_field,
)
from river_analysis.crs import compute_local_scale_factors
from river_analysis.io import (
    parse_date_value,
    read_vector,
    resolve_period_date,
    split_vector_target,
    write_table,
    write_vector,
)

logger = logging.getLogger(__name__)


@dataclass
class PlanformBudgetResult:
    """Structured result from `analyze_planform_budget` (Tool 2.5)."""

    epoch_metrics_df: pd.DataFrame
    period_budgets_df: pd.DataFrame
    budget_table_path: Optional[str] = None
    change_polygons_path: Optional[str] = None
    csv_path: Optional[str] = None
    crs_epsg: Optional[int] = None
    dates: List[datetime.date] = field(default_factory=list)
    periods: List[Tuple[str, str]] = field(default_factory=list)
    reprojected_from_3857: bool = False
    reprojected_from_geographic: bool = False


def _extract_polygonal(geom: Optional[BaseGeometry], *, validated: bool = False) -> Optional[BaseGeometry]:
    """Extracts only valid Polygon / MultiPolygon area components from any geometry."""
    if geom is None or geom.is_empty:
        return None
    if not validated and not geom.is_valid:
        geom = geom.buffer(0)
    if geom.is_empty:
        return None
    if isinstance(geom, Polygon):
        return geom
    if isinstance(geom, MultiPolygon):
        geoms = list(geom.geoms)
        if not geoms:
            return None
        areas = shapely.area(geoms)
        parts = [p for p, a in zip(geoms, areas) if a > 0.0]
        if not parts:
            return None
        return parts[0] if len(parts) == 1 else MultiPolygon(parts)
    if isinstance(geom, GeometryCollection):
        parts: List[Polygon] = []
        for sub in geom.geoms:
            if isinstance(sub, Polygon) and not sub.is_empty and sub.area > 0.0:
                parts.append(sub)
            elif isinstance(sub, MultiPolygon):
                sub_geoms = list(sub.geoms)
                if sub_geoms:
                    sub_areas = shapely.area(sub_geoms)
                    parts.extend(p for p, a in zip(sub_geoms, sub_areas) if a > 0.0)
        if not parts:
            return None
        return parts[0] if len(parts) == 1 else MultiPolygon(parts)
    return None


def _iter_polygons(geom: Optional[BaseGeometry], *, validated: bool = False) -> List[Polygon]:
    pg = geom if validated else _extract_polygonal(geom)
    if pg is None or pg.is_empty:
        return []
    if isinstance(pg, Polygon):
        return [pg]
    if isinstance(pg, MultiPolygon):
        return list(pg.geoms)
    pg2 = _extract_polygonal(pg, validated=True)
    if pg2 is None:
        return []
    return [pg2] if isinstance(pg2, Polygon) else list(pg2.geoms)


def _fill_polygon_holes(geom: Optional[BaseGeometry], *, validated: bool = False) -> Optional[BaseGeometry]:
    """Returns outer bank-to-bank envelope geometry with all interior island holes filled."""
    polys = _iter_polygons(geom, validated=validated)
    if not polys:
        return None
    filled = [Polygon(p.exterior) for p in polys if p.exterior is not None]
    if not filled:
        return None
    return _extract_polygonal(unary_union(filled))


def _scaled_area_km2(geom: Optional[BaseGeometry], crs: Any, *, validated: bool = False) -> float:
    """Computes ellipsoidal-scale-corrected polygon area in km^2."""
    polys = _iter_polygons(geom, validated=validated)
    if not polys:
        return 0.0
    _, areal_k = compute_local_scale_factors(polys, crs)
    areas = shapely.area(polys)
    ak_eff = np.where(np.isfinite(areal_k) & (areal_k > 1e-6), areal_k, 1.0)
    return float(np.sum(areas / ak_eff)) / 1e6


def _scaled_length_m(geom: Optional[BaseGeometry], crs: Any) -> float:
    """Computes ellipsoidal-scale-corrected polyline length in meters."""
    if geom is None or geom.is_empty:
        return 0.0
    parts: List[LineString] = []
    if isinstance(geom, LineString):
        parts = [geom]
    elif isinstance(geom, MultiLineString):
        parts = [l for l in geom.geoms if not l.is_empty]
    elif isinstance(geom, GeometryCollection):
        for sub in geom.geoms:
            if isinstance(sub, LineString) and not sub.is_empty:
                parts.append(sub)
            elif isinstance(sub, MultiLineString):
                parts.extend(l for l in sub.geoms if not l.is_empty)
    if not parts:
        return 0.0
    linear_k, _ = compute_local_scale_factors(parts, crs)
    lengths = shapely.length(parts)
    lk_eff = np.where(np.isfinite(linear_k) & (linear_k > 1e-6), linear_k, 1.0)
    return float(np.sum(lengths / lk_eff))


def _estimate_reach_axis_and_length(
    envelope_geom: BaseGeometry,
    centerline_geom: Optional[BaseGeometry],
    crs: Any,
) -> Tuple[Optional[LineString], float]:
    """
    Returns `(axis_line, reach_length_m)` using the supplied centerline if present,
    otherwise deriving the major axis of the envelope's minimum rotated rectangle.
    """
    if centerline_geom is not None and not centerline_geom.is_empty:
        len_m = _scaled_length_m(centerline_geom, crs)
        if len_m > 1e-3:
            if isinstance(centerline_geom, LineString):
                return centerline_geom, len_m
            if isinstance(centerline_geom, MultiLineString):
                longest = max(centerline_geom.geoms, key=lambda g: g.length)
                return longest, len_m
            merged = shapely.ops.linemerge(centerline_geom)
            if isinstance(merged, LineString):
                return merged, len_m

    mrr = envelope_geom.minimum_rotated_rectangle
    if isinstance(mrr, Polygon) and len(mrr.exterior.coords) >= 5:
        pts = list(mrr.exterior.coords)[:4]
        e0_len = math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
        e1_len = math.hypot(pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
        if e0_len >= e1_len:
            p_start = (0.5 * (pts[0][0] + pts[3][0]), 0.5 * (pts[0][1] + pts[3][1]))
            p_end = (0.5 * (pts[1][0] + pts[2][0]), 0.5 * (pts[1][1] + pts[2][1]))
        else:
            p_start = (0.5 * (pts[0][0] + pts[1][0]), 0.5 * (pts[0][1] + pts[1][1]))
            p_end = (0.5 * (pts[2][0] + pts[3][0]), 0.5 * (pts[2][1] + pts[3][1]))
        axis = LineString([p_start, p_end])
        return axis, _scaled_length_m(axis, crs)
    return None, 0.0


def _compute_braiding_intensity(
    wetted_geom: BaseGeometry,
    axis_line: Optional[LineString],
    approx_width_m: float,
    n_samples: int = 25,
    *,
    prepared: bool = False,
) -> float:
    """
    Computes cross-section-averaged active channel thread count (Egozi & Ashmore, 2008)
    by intersecting `n_samples` orthogonal cross-sections along `axis_line` with
    the wetted water polygon. Returns `NaN` (with a warning) when geometry or
    cross-section intersections are empty or fail instead of fabricating `1.0`.
    """
    if wetted_geom is None or axis_line is None or axis_line.length <= 1e-6 or wetted_geom.is_empty:
        logger.warning("Braiding intensity unavailable (NaN): empty wetted geometry or degenerate axis line.")
        return float("nan")
    total_len = float(axis_line.length)
    # Local width-scaled cross-section half-span (6 * approx_width_m total).
    # Avoid using the reach bbox diagonal, which casts rays across hairpin switchbacks.
    span = max(float(approx_width_m) * 3.0, 10.0)
    eps = min(max(1.0, total_len * 0.01), 25.0)
    if not prepared:
        shapely.prepare(wetted_geom)

    s_vals = np.linspace(0.05, 0.95, max(5, int(n_samples))) * total_len
    pts_c = shapely.get_coordinates(shapely.line_interpolate_point(axis_line, s_vals))
    pts_1 = shapely.get_coordinates(shapely.line_interpolate_point(axis_line, np.maximum(0.0, s_vals - eps)))
    pts_2 = shapely.get_coordinates(shapely.line_interpolate_point(axis_line, np.minimum(total_len, s_vals + eps)))
    dx = pts_2[:, 0] - pts_1[:, 0]
    dy = pts_2[:, 1] - pts_1[:, 1]
    norm = np.hypot(dx, dy)
    ok = norm > 1e-9
    if not np.any(ok):
        logger.warning("Braiding intensity unavailable (NaN): all sampled axis tangents were degenerate.")
        return float("nan")
    dx_ok = dx[ok] / norm[ok]
    dy_ok = dy[ok] / norm[ok]
    nx, ny = -dy_ok, dx_ok
    pc_ok = pts_c[ok]
    ray_coords = np.empty((len(pc_ok), 2, 2), dtype=np.float64)
    ray_coords[:, 0, 0] = pc_ok[:, 0] - span * nx
    ray_coords[:, 0, 1] = pc_ok[:, 1] - span * ny
    ray_coords[:, 1, 0] = pc_ok[:, 0] + span * nx
    ray_coords[:, 1, 1] = pc_ok[:, 1] + span * ny
    rays = shapely.linestrings(ray_coords)

    try:
        inters = shapely.intersection(wetted_geom, rays)
    except Exception as exc:
        logger.warning("Braiding intensity unavailable (NaN): cross-section intersection failed (%s).", exc)
        return float("nan")
    non_empty = ~shapely.is_empty(inters)
    if not np.any(non_empty):
        logger.warning("Braiding intensity unavailable (NaN): no cross-section rays intersected the wetted polygon.")
        return float("nan")

    counts: List[int] = []
    for inter in inters[non_empty]:
        gt = inter.geom_type
        seg_count = 0
        if gt == "LineString":
            seg_count = 1 if inter.length > 1e-6 else 0
        elif gt == "MultiLineString":
            sub_geoms = list(inter.geoms)
            if sub_geoms:
                seg_count = int(np.count_nonzero(shapely.length(sub_geoms) > 1e-6))
        elif gt == "GeometryCollection":
            for g in inter.geoms:
                if g.geom_type == "LineString" and g.length > 1e-6:
                    seg_count += 1
                elif g.geom_type == "MultiLineString":
                    sub_geoms = list(g.geoms)
                    if sub_geoms:
                        seg_count += int(np.count_nonzero(shapely.length(sub_geoms) > 1e-6))
        if seg_count > 0:
            counts.append(seg_count)
    if not counts:
        logger.warning("Braiding intensity unavailable (NaN): intersections produced no non-degenerate channel segments.")
        return float("nan")
    return float(np.mean(counts))


def _lod_filter_slivers(
    geom: Optional[BaseGeometry],
    lod_m: float,
    *,
    validated: bool = False,
) -> Optional[BaseGeometry]:
    """
    Removes sub-LoD boundary slivers thinner than `lod_m` via morphological opening
    (`buffer(-lod_m / 2, join_style=1).buffer(+lod_m / 2, join_style=1)`) clipped back
    to the original difference polygon so valid change zones never expand.

    Applies the exact isoperimetric pre-filter: any polygon part with area strictly
    less than ``pi * (lod_m / 2)^2`` cannot contain an inscribed disk of radius
    ``lod_m / 2`` and is mathematically guaranteed to vanish under erosion.
    """
    pg = geom if validated else _extract_polygonal(geom)
    if pg is None or pg.is_empty:
        return None
    if lod_m <= 0.0:
        return pg
    half = 0.5 * float(lod_m)
    min_disk_area = math.pi * (half * half)
    parts = [pg] if isinstance(pg, Polygon) else list(pg.geoms) if isinstance(pg, MultiPolygon) else _iter_polygons(pg, validated=True)
    if not parts:
        return None
    areas = shapely.area(parts)
    kept = [p for p, a in zip(parts, areas) if a >= min_disk_area]
    if not kept:
        return None
    pg_pre = kept[0] if len(kept) == 1 else MultiPolygon(kept)
    opened = pg_pre.buffer(-half, join_style=1).buffer(half, join_style=1)
    if opened.is_empty:
        return None
    return _extract_polygonal(opened.intersection(pg_pre))


def _resolve_epoch_centerline(
    cl_by_date: Dict[datetime.date, BaseGeometry],
    epoch_date: datetime.date,
    reach_geom: Optional[BaseGeometry] = None,
) -> Optional[BaseGeometry]:
    if not cl_by_date:
        return None
    if epoch_date in cl_by_date:
        cl = cl_by_date[epoch_date]
    else:
        nearest = min(cl_by_date.keys(), key=lambda d: abs((d - epoch_date).days))
        cl = cl_by_date[nearest]
    if reach_geom is not None:
        clipped = cl.intersection(reach_geom)
        return clipped if not clipped.is_empty else None
    return cl


def compute_sensor_pair_lod_m(
    uncy_1_m: float,
    uncy_2_m: float,
    lod_multiplier: float = 1.0,
) -> float:
    """
    Computes sensor-pair Level of Detection (LoD) in meters from 1-sigma positional
    uncertainties of two epochs: ``lod_multiplier * sqrt(u1^2 + u2^2)``.
    """
    return float(max(0.0, float(lod_multiplier)) * math.hypot(float(uncy_1_m), float(uncy_2_m)))


def _lookup_epoch_uncy(
    epoch_uncy_m: Optional[Dict[Any, float]],
    d: datetime.date,
    fallback_u: float,
) -> float:
    if not epoch_uncy_m:
        return float(fallback_u)
    for key in (d, d.isoformat(), d.year, str(d.year)):
        if key in epoch_uncy_m:
            val = float(epoch_uncy_m[key])
            if math.isfinite(val) and val >= 0.0:
                return val
    return float(fallback_u)


def analyze_planform_budget(
    river_polygons: str,
    date_field: str = "Date",
    period_mode: str = "Consecutive",
    period_combinations: Optional[Sequence[Tuple[Any, Any]]] = None,
    reach_segments: Optional[str] = None,
    centerlines: Optional[str] = None,
    out_budget_table: Optional[str] = None,
    out_change_polygons: Optional[str] = None,
    out_csv_path: Optional[str] = None,
    lod_m: float = 15.0,
    *,
    reach_label: Optional[str] = None,
    epoch_uncy_m: Optional[Dict[Any, float]] = None,
    lod_multiplier: float = 1.0,
    polygons_layer: Optional[str] = None,
    reach_layer: Optional[str] = None,
    centerlines_layer: Optional[str] = None,
) -> PlanformBudgetResult:
    """
    Tool 2.5: Morphology-independent polygon change budget & braiding analyzer.

    Computes per-epoch planform metrics (`Envelope_Area_km2`, `Wetted_Water_Area_km2`,
    `Island_Area_km2`, `Island_Area_Fraction`, `Island_Count`, `Reach_Length_km`,
    `Mean_Bank_to_Bank_Width_m`, `Mean_Effective_Width_m`, `Braiding_Intensity_Index`)
    and per-period polygon budgets (`Erosion_Area_km2`, `Accretion_Area_km2`,
    `Unchanged_Area_km2`, `Gross_Reworking_Area_km2`, `Net_Area_Change_km2`,
    `Mean_Lateral_Mobility_m_yr`, `Channel_Turnover_Rate_per_yr`,
    `LoD_Filtered_Erosion_km2`, `LoD_Filtered_Accretion_km2`).

    All area metrics are divided by true local `areal_k` and lengths by `linear_k`.
    """
    p_vl = read_vector(river_polygons, layer=polygons_layer)
    r_vl = read_vector(reach_segments, layer=reach_layer, target_crs=p_vl.crs) if reach_segments else None
    c_vl = read_vector(centerlines, layer=centerlines_layer, target_crs=p_vl.crs) if centerlines else None

    layers_in = [p_vl, r_vl, c_vl]
    [p_vl, r_vl, c_vl], crs_info = reproject_layers_if_web_mercator(
        layers_in, context_label="Tool 2.5 (analyze_planform_budget)"
    )
    if not p_vl.is_projected:
        raise ValueError("Input river_polygons must be in a Projected or Geographic Coordinate System.")
    crs = p_vl.crs

    p_cols = list(p_vl.records[0].keys()) if p_vl.records else []
    p_date_col = resolve_date_field(p_cols, date_field)

    by_date_polys: Dict[datetime.date, List[BaseGeometry]] = defaultdict(list)
    for g, rec in zip(p_vl.geometries, p_vl.records):
        pg = _extract_polygonal(g)
        if pg is None:
            continue
        dt_obj = parse_date_value(rec.get(p_date_col))
        if dt_obj is None:
            continue
        by_date_polys[dt_obj].append(pg)

    dates_sorted = sorted(by_date_polys.keys())
    if not dates_sorted:
        raise ValueError(f"No valid dated river polygons found using date field {p_date_col!r}.")

    wetted_by_date: Dict[datetime.date, BaseGeometry] = {}
    for d in dates_sorted:
        merged = _extract_polygonal(unary_union(by_date_polys[d]))
        if merged is not None:
            wetted_by_date[d] = merged
    dates_sorted = sorted(wetted_by_date.keys())

    # Optional epoch centerlines
    cl_by_date: Dict[datetime.date, BaseGeometry] = {}
    if c_vl is not None and len(c_vl) > 0:
        c_cols = list(c_vl.records[0].keys()) if c_vl.records else []
        c_date_col = resolve_date_field(c_cols, date_field)
        raw_cl: Dict[datetime.date, List[BaseGeometry]] = defaultdict(list)
        for g, rec in zip(c_vl.geometries, c_vl.records):
            if g is None or g.is_empty:
                continue
            d_obj = parse_date_value(rec.get(c_date_col)) or dates_sorted[0]
            raw_cl[d_obj].append(g)
        for d_k, g_list in raw_cl.items():
            cl_by_date[d_k] = unary_union(g_list)

    # Optional reach segmentation polygons
    reaches: List[Tuple[str, Optional[BaseGeometry]]] = []
    if r_vl is not None and len(r_vl) > 0:
        r_cols = list(r_vl.records[0].keys()) if r_vl.records else []
        id_col = next(
            (c for c in r_cols if c.lower() in ("reach_id", "reachid", "name", "reach", "id")),
            r_cols[0] if r_cols else None,
        )
        for idx, (g, rec) in enumerate(zip(r_vl.geometries, r_vl.records)):
            pg = _extract_polygonal(g)
            if pg is None:
                continue
            rid = str(rec.get(id_col)) if (id_col and rec.get(id_col) is not None) else f"Reach_{idx + 1}"
            reaches.append((rid, pg))
    if not reaches:
        default_rid = str(reach_label).strip() if (reach_label and str(reach_label).strip()) else "Full_Reach"
        reaches = [(default_rid, None)]

    # Build period pairs
    raw_pairs: List[Tuple[datetime.date, datetime.date]] = []
    if period_combinations:
        for s_raw, e_raw in period_combinations:
            s_d = resolve_period_date(s_raw, dates_sorted)
            e_d = resolve_period_date(e_raw, dates_sorted)
            if s_d and e_d and s_d < e_d and s_d in wetted_by_date and e_d in wetted_by_date:
                raw_pairs.append((s_d, e_d))
            else:
                logger.warning(
                    "Skipping unmatched or invalid custom period pair (%r, %r) -> (%s, %s); available dates include %s",
                    s_raw,
                    e_raw,
                    s_d,
                    e_d,
                    [d.isoformat() for d in dates_sorted[:5]],
                )
    elif len(dates_sorted) >= 2:
        m_low = str(period_mode or "Consecutive").strip().lower()
        if "recent" in m_low:
            raw_pairs = [(d, dates_sorted[-1]) for d in dates_sorted[:-1]]
        elif "all" in m_low or "pairwise" in m_low:
            raw_pairs = [
                (dates_sorted[i], dates_sorted[j])
                for i in range(len(dates_sorted))
                for j in range(i + 1, len(dates_sorted))
            ]
        else:
            raw_pairs = [(dates_sorted[i], dates_sorted[i + 1]) for i in range(len(dates_sorted) - 1)]

    unique_pairs: List[Tuple[datetime.date, datetime.date]] = []
    seen_p = set()
    for pair in raw_pairs:
        if pair not in seen_p:
            seen_p.add(pair)
            unique_pairs.append(pair)
    if period_combinations and not unique_pairs:
        sample = [d.isoformat() for d in dates_sorted[:5]]
        raise ValueError(
            f"No valid custom period_combinations matched available river polygon dates. "
            f"Available survey dates include: {sample}"
        )

    years_unique = len({d.year for d in dates_sorted}) == len(dates_sorted)

    def _tag(d: datetime.date) -> str:
        return str(d.year) if years_unique else d.strftime("%Y%m%d")

    epoch_rows: List[Dict[str, Any]] = []
    period_rows: List[Dict[str, Any]] = []
    change_geoms: List[BaseGeometry] = []
    change_recs: List[Dict[str, Any]] = []

    for reach_id, reach_clip in reaches:
        if reach_clip is not None:
            shapely.prepare(reach_clip)

        # Per-epoch planform metrics within reach (parallelized across epochs via GEOS GIL-free threads)
        def _compute_epoch(d: datetime.date):
            w_full = wetted_by_date[d]
            w_g = _extract_polygonal(w_full.intersection(reach_clip)) if reach_clip is not None else w_full
            if w_g is None:
                return None
            # Prepare once on this epoch's geometry for reuse in braiding + consecutive period diffs
            shapely.prepare(w_g)
            env_g = _fill_polygon_holes(w_g, validated=True) or w_g
            wetted_km2 = _scaled_area_km2(w_g, crs, validated=True)
            env_km2 = _scaled_area_km2(env_g, crs, validated=True)
            env_km2 = max(env_km2, wetted_km2)
            island_km2 = max(0.0, env_km2 - wetted_km2)
            island_frac = (island_km2 / env_km2) if env_km2 > 1e-12 else 0.0
            island_count = sum(len(p.interiors) for p in _iter_polygons(w_g, validated=True))

            cl_g = _resolve_epoch_centerline(cl_by_date, d, reach_clip)
            axis_line, reach_len_m = _estimate_reach_axis_and_length(env_g, cl_g, crs)
            reach_len_km = reach_len_m / 1000.0
            mean_bank_w_m = ((env_km2 * 1e6) / reach_len_m) if reach_len_m > 1e-3 else float("nan")
            mean_eff_w_m = ((wetted_km2 * 1e6) / reach_len_m) if reach_len_m > 1e-3 else float("nan")
            bi = _compute_braiding_intensity(
                w_g,
                axis_line,
                mean_bank_w_m if math.isfinite(mean_bank_w_m) else 100.0,
                prepared=True,
            )
            row = {
                "Reach_ID": reach_id,
                "Date": d.isoformat(),
                "Epoch": _tag(d),
                "Envelope_Area_km2": float(env_km2),
                "Wetted_Water_Area_km2": float(wetted_km2),
                "Island_Area_km2": float(island_km2),
                "Island_Area_Fraction": float(island_frac),
                "Island_Count": int(island_count),
                "Reach_Length_km": float(reach_len_km),
                "Mean_Bank_to_Bank_Width_m": float(mean_bank_w_m),
                "Mean_Effective_Width_m": float(mean_eff_w_m),
                "Braiding_Intensity_Index": float(bi),
            }
            return d, (w_g, env_g, wetted_km2, reach_len_m), row

        epoch_geom_cache: Dict[datetime.date, Tuple[BaseGeometry, BaseGeometry, float, float]] = {}
        epoch_plan = compute_analytics_worker_plan(n_tasks=len(dates_sorted), mode="thread_geos")
        if epoch_plan.outer_workers > 1 and len(dates_sorted) > 1:
            with ThreadPoolExecutor(max_workers=epoch_plan.outer_workers) as pool:
                epoch_results = list(pool.map(_compute_epoch, dates_sorted))
        else:
            epoch_results = [_compute_epoch(d) for d in dates_sorted]

        for er in epoch_results:
            if er is None:
                continue
            d_k, cache_val, row = er
            epoch_geom_cache[d_k] = cache_val
            epoch_rows.append(row)

        # Per-period polygon budgets (parallelized across periods; prepared w_g reused across pairs)
        valid_pairs = [(d1, d2) for d1, d2 in unique_pairs if d1 in epoch_geom_cache and d2 in epoch_geom_cache]

        def _compute_period(pair: Tuple[datetime.date, datetime.date]):
            d1, d2 = pair
            w1, _, area1_km2, len1_m = epoch_geom_cache[d1]
            w2, _, area2_km2, len2_m = epoch_geom_cache[d2]
            dt_years = max(1.0 / 365.25, (d2 - d1).days / 365.25)
            mean_len_m = 0.5 * (len1_m + len2_m)
            mean_wetted_km2 = 0.5 * (area1_km2 + area2_km2)

            erosion_g = _extract_polygonal(w2.difference(w1))
            accretion_g = _extract_polygonal(w1.difference(w2))
            unchanged_g = _extract_polygonal(w1.intersection(w2))

            erosion_km2 = _scaled_area_km2(erosion_g, crs, validated=True)
            accretion_km2 = _scaled_area_km2(accretion_g, crs, validated=True)
            unchanged_km2 = _scaled_area_km2(unchanged_g, crs, validated=True)
            gross_km2 = erosion_km2 + accretion_km2
            net_km2 = erosion_km2 - accretion_km2

            mobility_m_yr = ((gross_km2 * 1e6) / (2.0 * mean_len_m * dt_years)) if mean_len_m > 1e-3 else float("nan")
            turnover_per_yr = (gross_km2 / (2.0 * mean_wetted_km2 * dt_years)) if mean_wetted_km2 > 1e-12 else float("nan")

            # Sensor-pair LoD when per-epoch uncertainties are supplied; otherwise scalar lod_m * lod_multiplier
            if epoch_uncy_m:
                u1 = _lookup_epoch_uncy(epoch_uncy_m, d1, lod_m / max(1e-9, math.sqrt(2.0)))
                u2 = _lookup_epoch_uncy(epoch_uncy_m, d2, lod_m / max(1e-9, math.sqrt(2.0)))
                pair_lod_m = compute_sensor_pair_lod_m(u1, u2, lod_multiplier=lod_multiplier)
            else:
                pair_lod_m = float(lod_m) * max(0.0, float(lod_multiplier))

            lod_ero_g = _lod_filter_slivers(erosion_g, pair_lod_m, validated=True)
            lod_acc_g = _lod_filter_slivers(accretion_g, pair_lod_m, validated=True)
            lod_ero_km2 = _scaled_area_km2(lod_ero_g, crs, validated=True)
            lod_acc_km2 = _scaled_area_km2(lod_acc_g, crs, validated=True)

            t1, t2 = _tag(d1), _tag(d2)
            period_label = f"{t1}_{t2}"
            p_row = {
                "Reach_ID": reach_id,
                "Period": period_label,
                "Start_Date": d1.isoformat(),
                "End_Date": d2.isoformat(),
                "dt_years": float(dt_years),
                "Erosion_Area_km2": float(erosion_km2),
                "Accretion_Area_km2": float(accretion_km2),
                "Unchanged_Area_km2": float(unchanged_km2),
                "Gross_Reworking_Area_km2": float(gross_km2),
                "Net_Area_Change_km2": float(net_km2),
                "Mean_Lateral_Mobility_m_yr": float(mobility_m_yr),
                "Channel_Turnover_Rate_per_yr": float(turnover_per_yr),
                "LoD_m": round(float(pair_lod_m), 4),
                "LoD_Filtered_Erosion_km2": float(lod_ero_km2),
                "LoD_Filtered_Accretion_km2": float(lod_acc_km2),
            }
            p_polys: List[Tuple[BaseGeometry, Dict[str, Any]]] = []
            if out_change_polygons:
                for cls_name, cg, c_area, lod_area in (
                    ("Erosion", erosion_g, erosion_km2, lod_ero_km2),
                    ("Accretion", accretion_g, accretion_km2, lod_acc_km2),
                    ("Unchanged", unchanged_g, unchanged_km2, unchanged_km2),
                ):
                    if cg is not None and not cg.is_empty:
                        p_polys.append((
                            cg,
                            {
                                "Reach_ID": reach_id,
                                "Period": period_label,
                                "Start_Date": d1.isoformat(),
                                "End_Date": d2.isoformat(),
                                "Change_Class": cls_name,
                                "Area_km2": float(c_area),
                                "LoD_Filtered_Area_km2": float(lod_area),
                            },
                        ))
            return p_row, p_polys

        period_plan = compute_analytics_worker_plan(n_tasks=len(valid_pairs), mode="thread_geos")
        if period_plan.outer_workers > 1 and len(valid_pairs) > 1:
            with ThreadPoolExecutor(max_workers=period_plan.outer_workers) as pool:
                period_results = list(pool.map(_compute_period, valid_pairs))
        else:
            period_results = [_compute_period(pair) for pair in valid_pairs]

        for p_row, p_polys in period_results:
            period_rows.append(p_row)
            for cg, c_rec in p_polys:
                change_geoms.append(cg)
                change_recs.append(c_rec)

    epoch_df = pd.DataFrame(epoch_rows)
    budget_df = pd.DataFrame(period_rows)

    budget_written: Optional[str] = None
    if out_budget_table:
        container, parsed_lyr, drv = split_vector_target(out_budget_table)
        out_df = budget_df if not budget_df.empty else epoch_df
        if drv in ("GPKG", "OpenFileGDB", "SQLite"):
            budget_written = write_table(out_df, container, layer=parsed_lyr or "planform_period_budgets")
            if not epoch_df.empty:
                write_table(epoch_df, container, layer="planform_epoch_metrics")
        else:
            budget_written = write_table(out_df, out_budget_table)

    csv_written: Optional[str] = None
    if out_csv_path:
        out_df = budget_df if not budget_df.empty else epoch_df
        csv_written = write_table(out_df, out_csv_path)

    change_written: Optional[str] = None
    if out_change_polygons and change_geoms:
        container, parsed_lyr, drv = split_vector_target(out_change_polygons)
        lyr_out = parsed_lyr or ("planform_change_polygons" if drv in ("GPKG", "OpenFileGDB", "SQLite") else None)
        change_written = write_vector(container, change_geoms, change_recs, crs=crs, layer=lyr_out)

    return PlanformBudgetResult(
        epoch_metrics_df=epoch_df,
        period_budgets_df=budget_df,
        budget_table_path=budget_written,
        change_polygons_path=change_written,
        csv_path=csv_written,
        crs_epsg=crs_info.get("crs_epsg"),
        dates=dates_sorted,
        periods=[(_tag(d1), _tag(d2)) for d1, d2 in unique_pairs],
        reprojected_from_3857=bool(crs_info.get("reprojected_from_3857", False)),
        reprojected_from_geographic=bool(crs_info.get("reprojected_from_geographic", False)),
    )
