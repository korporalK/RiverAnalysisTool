#!/usr/bin/env python3
"""Reusable read-only comparative evaluator for Global v2 vs Global v1 (+ USGS Mississippi).

Safe to re-run as additional rivers finish in outputs/global_v2/.
Produces:
- experiments/global_v2_full_rivers/analysis/global_v2_summary.csv
- experiments/global_v2_full_rivers/analysis/global_v1_vs_v2_comparison.csv
- experiments/global_v2_full_rivers/analysis/global_v2_usgs_mississippi.json
- papers/article1_bankline_extraction/metrics_global_v2.tex
- <brain_scratch>/global_v2_interim_analysis.md (optional --summary-md)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pyproj
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon
from shapely.ops import transform as shp_transform, unary_union
from shapely.strtree import STRtree

REPO_ROOT = Path(__file__).resolve().parents[3]
V1_EXP = REPO_ROOT / "experiments" / "global_v1_full_rivers"
V2_EXP = REPO_ROOT / "experiments" / "global_v2_full_rivers"
V1_OUT = REPO_ROOT / "outputs" / "global_v1"
V2_OUT = REPO_ROOT / "outputs" / "global_v2"
ANALYSIS_DIR = V2_EXP / "analysis"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from river_analysis._polygon_engine import count_utm_tentacles
from river_analysis.io import read_vector

DEFAULT_USGS_CSV: Optional[Path] = None
DEFAULT_SUMMARY_MD: Optional[Path] = None
DEFAULT_TEX_OUT = REPO_ROOT / "papers" / "article1_bankline_extraction" / "metrics_global_v2.tex"


def _as_lines(geom: Any) -> List[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return [g for g in geom.geoms if isinstance(g, LineString) and not g.is_empty]
    if hasattr(geom, "geoms"):
        out: List[LineString] = []
        for g in geom.geoms:
            out.extend(_as_lines(g))
        return out
    return []


def _merge_line(geom: Any) -> LineString:
    lines = _as_lines(geom)
    if not lines:
        return LineString()
    if len(lines) == 1:
        return lines[0]
    coords = [c for ln in lines for c in ln.coords]
    return LineString(coords)


def _as_polys(geom: Any) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon) or hasattr(geom, "geoms"):
        return [g for g in geom.geoms if isinstance(g, Polygon) and not g.is_empty]
    return []


def _fill_holes(geom: Any) -> Any:
    polys = [Polygon(p.exterior) for p in _as_polys(geom)]
    return unary_union(polys) if polys else Polygon()


def _segment_stats(geom: Any) -> Tuple[float, int, int]:
    """Return (max_seg_m, n_gt_1km, n_gt_5km) across all line parts."""
    max_s = 0.0
    n1 = 0
    n5 = 0
    for ln in _as_lines(geom):
        coords = list(ln.coords)
        if len(coords) < 2:
            continue
        arr = np.asarray(coords, dtype=float)
        dists = np.hypot(np.diff(arr[:, 0]), np.diff(arr[:, 1]))
        if dists.size == 0:
            continue
        m = float(dists.max())
        if m > max_s:
            max_s = m
        n1 += int((dists > 1000.0).sum())
        n5 += int((dists > 5000.0).sum())
    return round(max_s, 1), n1, n5


def _layer_count_and_names(gpkg_path: Path) -> Tuple[int, List[str]]:
    con = sqlite3.connect(str(gpkg_path))
    try:
        rows = con.execute("SELECT table_name FROM gpkg_contents ORDER BY table_name").fetchall()
        names = [str(r[0]) for r in rows]
        return len(names), names
    finally:
        con.close()


def _count_islands(poly_geom: Any) -> int:
    return sum(len(p.interiors) for p in _as_polys(poly_geom))


def _load_gpkg_core(gpkg_path: Path) -> Dict[str, Any]:
    n_layers, layer_names = _layer_count_and_names(gpkg_path)
    lb_v = read_vector(str(gpkg_path), layer="Annual_Left_Banks")
    rb_v = read_vector(str(gpkg_path), layer="Annual_Right_Banks")
    cl_v = read_vector(str(gpkg_path), layer="Annual_Centerlines")
    pg_v = read_vector(str(gpkg_path), layer="Annual_River_Polygons")
    lb_g = _merge_line(unary_union(lb_v.geometries))
    rb_g = _merge_line(unary_union(rb_v.geometries))
    cl_g = _merge_line(unary_union(cl_v.geometries))
    pg_g = unary_union([g for g in pg_v.geometries if g is not None and not g.is_empty])
    env_g = None
    if "Step5_Pruned_Channel_Envelope" in layer_names:
        env_v = read_vector(str(gpkg_path), layer="Step5_Pruned_Channel_Envelope")
        env_g = unary_union([g for g in env_v.geometries if g is not None and not g.is_empty])
    rec0 = lb_v.records[0] if lb_v.records else {}
    return {
        "n_layers": n_layers,
        "layer_names": layer_names,
        "crs": str(lb_v.crs),
        "lb": lb_g,
        "rb": rb_g,
        "cl": cl_g,
        "poly": pg_g,
        "env": env_g if env_g is not None else pg_g,
        "date_attr": rec0.get("Date") or rec0.get("DSAS_date"),
        "uncy_attr": rec0.get("Uncy_m") if "Uncy_m" in rec0 else rec0.get("DSAS_uncy"),
        "lb_len_km": round(lb_g.length / 1000.0, 2),
        "rb_len_km": round(rb_g.length / 1000.0, 2),
        "cl_len_km": round(cl_g.length / 1000.0, 2),
        "area_km2_crs": round(pg_g.area / 1e6, 2),
        "islands": _count_islands(pg_g),
    }


def _reproject_geom(geom: Any, src_crs: str, dst_crs: str) -> Any:
    if not geom or geom.is_empty or src_crs == dst_crs:
        return geom
    tf = pyproj.Transformer.from_crs(src_crs, dst_crs, always_xy=True).transform
    return shp_transform(tf, geom)


def _count_tentacles_safe(line: LineString, guide: LineString, crs: str) -> int:
    if line.is_empty or guide.is_empty:
        return 0
    try:
        cnt, _ = count_utm_tentacles(line, guide, src_crs=crs)
        return int(cnt)
    except Exception:
        return -1


def _segment_index(line: LineString) -> Tuple[List[LineString], STRtree]:
    coords = list(line.coords)
    segs = [LineString([coords[i], coords[i + 1]]) for i in range(len(coords) - 1) if coords[i] != coords[i + 1]]
    return segs, STRtree(segs)


def _sword_eval(rid: str, core: Dict[str, Any], max_half_ray_m: float = 20000.0) -> Dict[str, Any]:
    """Compute SWORD v17c (lakeflag==0) coverage, width error, and centerline offset at 500 m stations."""
    stn_geojson = V1_EXP / "polylines" / f"{rid}_stations_500m.geojson"
    sw_csv = V1_EXP / "polylines" / f"{rid}_sword_ref.csv"
    guide_geojson = V1_EXP / "polylines" / f"{rid}_full_wgs84.geojson"
    if not stn_geojson.exists() or not sw_csv.exists():
        return {}

    crs = core["crs"]
    tf = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform

    # Load SWORD reference widths by station_km
    sw_rows: List[Tuple[float, float, int]] = []
    with open(sw_csv, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sw_rows.append((float(r["station_km"]), float(r["width_m"]), int(float(r.get("lakeflag") or 0))))
    sw_rows.sort(key=lambda x: x[0])
    sw_stns = np.array([x[0] for x in sw_rows], dtype=float)
    sw_widths = np.array([x[1] for x in sw_rows], dtype=float)
    sw_lakes = np.array([x[2] for x in sw_rows], dtype=int)

    # Load 500 m stations
    st_data = json.loads(stn_geojson.read_text(encoding="utf-8"))
    pts_xy: List[Tuple[float, float]] = []
    pts_km: List[float] = []
    for feat in st_data.get("features", []):
        props = feat.get("properties") or {}
        coords = feat["geometry"]["coordinates"]
        x, y = tf(float(coords[0]), float(coords[1]))
        pts_xy.append((x, y))
        skm = props.get("station_km")
        if skm is None:
            skm = float(props.get("station_m", 0.0)) / 1000.0
        pts_km.append(float(skm))

    if len(pts_xy) < 3:
        return {}

    env_filled = _fill_holes(core["env"])
    env_prep = _as_polys(env_filled)
    env_tree = STRtree(env_prep) if env_prep else None
    wet_polys = _as_polys(core["poly"])
    wet_tree = STRtree(wet_polys) if wet_polys else None

    lb_segs, lb_tree = _segment_index(core["lb"])
    rb_segs, rb_tree = _segment_index(core["rb"])
    cl_line = core["cl"]

    n_total = len(pts_xy)
    in_env_flags = np.zeros(n_total, dtype=bool)
    in_wet_flags = np.zeros(n_total, dtype=bool)
    cl_offsets: List[float] = []
    rel_errs: List[float] = []
    biases: List[float] = []
    w_preds: List[float] = []
    w_sws: List[float] = []

    def _side_dist(pt: Point, tr: LineString, tree: STRtree, segs: List[LineString], sign: int, nx: float, ny: float) -> Optional[float]:
        best = float("inf")
        for idx in tree.query(tr):
            inter = tr.intersection(segs[int(idx)])
            if inter.is_empty:
                continue
            cand_pts = [inter] if inter.geom_type == "Point" else (
                list(inter.geoms) if inter.geom_type == "MultiPoint" else [inter.representative_point()]
            )
            for p in cand_pts:
                proj = (p.x - pt.x) * nx + (p.y - pt.y) * ny
                if proj * sign >= -1.0:
                    d = math.hypot(p.x - pt.x, p.y - pt.y)
                    if d < best:
                        best = d
        return best if math.isfinite(best) else None

    # Use local ray length scaled generously for braided corridors
    ray_half = max_half_ray_m
    if rid in ("amazon", "brahmaputra", "ganga", "yangtze"):
        ray_half = 30000.0

    for i, (x, y) in enumerate(pts_xy):
        pt = Point(x, y)
        in_e = False
        if env_tree is not None:
            for j in env_tree.query(pt):
                if env_prep[int(j)].covers(pt):
                    in_e = True
                    break
        in_env_flags[i] = in_e
        if in_e and wet_tree is not None:
            for j in wet_tree.query(pt):
                if wet_polys[int(j)].covers(pt):
                    in_wet_flags[i] = True
                    break

        if not in_e:
            continue

        # Match nearest SWORD station
        skm = pts_km[i]
        sw_idx = int(np.searchsorted(sw_stns, skm))
        if sw_idx >= len(sw_stns):
            sw_idx = len(sw_stns) - 1
        elif sw_idx > 0 and abs(sw_stns[sw_idx - 1] - skm) < abs(sw_stns[sw_idx] - skm):
            sw_idx -= 1
        if int(sw_lakes[sw_idx]) != 0:
            continue
        sw_w = float(sw_widths[sw_idx])
        if sw_w <= 0:
            continue

        cl_off = float(cl_line.distance(pt))
        cl_offsets.append(cl_off)

        # Tangent from neighbors
        p_prev = pts_xy[max(0, i - 1)]
        p_next = pts_xy[min(n_total - 1, i + 1)]
        dx, dy = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
        norm = math.hypot(dx, dy)
        if norm < 1e-6:
            continue
        tx, ty = dx / norm, dy / norm
        nx, ny = -ty, tx
        tr = LineString([(x - nx * ray_half, y - ny * ray_half), (x + nx * ray_half, y + ny * ray_half)])
        d_l = _side_dist(pt, tr, lb_tree, lb_segs, +1, nx, ny)
        d_r = _side_dist(pt, tr, rb_tree, rb_segs, -1, nx, ny)
        if d_l is None or d_r is None:
            d_l2 = _side_dist(pt, tr, lb_tree, lb_segs, -1, nx, ny)
            d_r2 = _side_dist(pt, tr, rb_tree, rb_segs, +1, nx, ny)
            if d_l2 is not None and d_r2 is not None:
                d_l, d_r = d_l2, d_r2
        if d_l is None or d_r is None:
            continue
        w_pred = d_l + d_r
        w_preds.append(w_pred)
        w_sws.append(sw_w)
        biases.append(w_pred - sw_w)
        rel_errs.append(abs(w_pred - sw_w) / sw_w * 100.0)

    # Headwater truncation (leading uncovered stations)
    cov_idx = np.flatnonzero(in_env_flags)
    hw_trunc_km = round(float(cov_idx[0]) * 0.5, 1) if cov_idx.size > 0 else round(n_total * 0.5, 1)
    mouth_trunc_km = round(float(n_total - 1 - cov_idx[-1]) * 0.5, 1) if cov_idx.size > 0 else 0.0
    interior_gap_km = (
        round(float((~in_env_flags[cov_idx[0]: cov_idx[-1] + 1]).sum()) * 0.5, 1)
        if cov_idx.size > 0
        else 0.0
    )

    return {
        "longitudinal_cov_pct": round(float(in_env_flags.mean()) * 100.0, 2),
        "in_wetted_channel_pct": round(float(in_wet_flags.mean()) * 100.0, 2),
        "headwater_trunc_km": hw_trunc_km,
        "mouth_trunc_km": mouth_trunc_km,
        "interior_gap_km": interior_gap_km,
        "river0_covered_n": len(w_preds),
        "river0_sword_w_p50_m": round(float(np.median(w_sws)), 1) if w_sws else None,
        "river0_wetted_w_p50_m": round(float(np.median(w_preds)), 1) if w_preds else None,
        "river0_wetted_bias_m": round(float(np.median(biases)), 1) if biases else None,
        "river0_wetted_rel_err_pct": round(float(np.median(rel_errs)), 1) if rel_errs else None,
        "river0_cl_offset_p50_m": round(float(np.median(cl_offsets)), 1) if cl_offsets else None,
        "river0_cl_offset_p90_m": round(float(np.percentile(cl_offsets, 90)), 1) if cl_offsets else None,
    }


def _metrics_dict(obs: np.ndarray, pred: np.ndarray) -> Dict[str, Any]:
    n = int(obs.size)
    if n < 2:
        return {"n": n}
    err = pred - obs
    abs_err = np.abs(err)
    ape = abs_err / np.where(obs > 0, obs, np.nan) * 100.0
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mae = float(np.mean(abs_err))
    med_ae = float(np.median(abs_err))
    med_bias = float(np.median(err))
    mean_bias = float(np.mean(err))
    med_ape = float(np.nanmedian(ape))
    r = float(np.corrcoef(obs, pred)[0, 1]) if np.std(obs) > 0 and np.std(pred) > 0 else float("nan")
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((obs - np.mean(obs)) ** 2))
    nse = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    within_20 = float(np.mean(ape <= 20.0) * 100.0)
    within_50m = float(np.mean(abs_err <= 50.0) * 100.0)
    return {
        "n": n,
        "obs_med_m": round(float(np.median(obs)), 1),
        "pred_med_m": round(float(np.median(pred)), 1),
        "mean_bias_m": round(mean_bias, 1),
        "med_bias_m": round(med_bias, 1),
        "mae_m": round(mae, 1),
        "med_ae_m": round(med_ae, 1),
        "rmse_m": round(rmse, 1),
        "med_ape_pct": round(med_ape, 1),
        "r": round(r, 3),
        "r2_ols": round(r * r, 3) if math.isfinite(r) else None,
        "nse_1to1": round(nse, 3),
        "pct_within_20pct": round(within_20, 1),
        "pct_within_50m": round(within_50m, 1),
    }


def _evaluate_usgs_mississippi(v2_gpkg: Path, usgs_csv: Path) -> Dict[str, Any]:
    """Re-score Mississippi global_v2 against the exact QC-deduplicated USGS ADCP stations."""
    if not v2_gpkg.exists() or not usgs_csv.exists():
        return {"available": False}

    core = _load_gpkg_core(v2_gpkg)
    src_crs = core["crs"]
    # Prepare reprojected geometries for EPSG:32615 and EPSG:32616 (matching usgs_validation_report.md)
    geom_by_epsg: Dict[int, Dict[str, Any]] = {}
    for epsg in (32615, 32616):
        dst = f"EPSG:{epsg}"
        geom_by_epsg[epsg] = {
            "cl": _reproject_geom(core["cl"], src_crs, dst),
            "lb": _reproject_geom(core["lb"], src_crs, dst),
            "rb": _reproject_geom(core["rb"], src_crs, dst),
            "poly": _reproject_geom(core["poly"], src_crs, dst),
        }

    station_rows: List[Dict[str, Any]] = []
    with open(usgs_csv, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            lat = float(row["lat"])
            lon = float(row["lon"])
            epsg = int(row["utm_epsg"])
            tf = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True).transform
            x, y = tf(lon, lat)
            pt = Point(x, y)
            gm = geom_by_epsg[epsg]
            cl = gm["cl"]
            s_proj = cl.project(pt)
            p_cl = cl.interpolate(s_proj)
            dist_cl = float(pt.distance(p_cl))
            # Tangent on centerline
            ds = 50.0
            p0 = cl.interpolate(max(0.0, s_proj - ds))
            p1 = cl.interpolate(min(cl.length, s_proj + ds))
            dx, dy = p1.x - p0.x, p1.y - p0.y
            norm = math.hypot(dx, dy)
            nx, ny = (-dy / norm, dx / norm) if norm > 1e-6 else (0.0, 1.0)
            ray_half = 4000.0
            tr = LineString([(p_cl.x - nx * ray_half, p_cl.y - ny * ray_half), (p_cl.x + nx * ray_half, p_cl.y + ny * ray_half)])

            def _nearest_on_side(line: LineString) -> Tuple[Optional[float], Optional[float]]:
                inter = tr.intersection(line)
                if inter.is_empty:
                    return None, None
                cands = [inter] if inter.geom_type == "Point" else (
                    list(inter.geoms) if inter.geom_type == "MultiPoint" else [inter.representative_point()]
                )
                best_d, best_s = float("inf"), None
                for cp in cands:
                    s_off = (cp.x - p_cl.x) * nx + (cp.y - p_cl.y) * ny
                    d = abs(s_off)
                    if d < best_d:
                        best_d = d
                        best_s = s_off
                return best_s, best_d

            s_lb, d_lb = _nearest_on_side(gm["lb"])
            s_rb, d_rb = _nearest_on_side(gm["rb"])
            # Guard: require left and right bank crossings on opposite sides of centerline
            if s_lb is not None and s_rb is not None and (s_lb * s_rb < 0.0):
                lo_s, hi_s = min(s_lb, s_rb), max(s_lb, s_rb)
                normal_w = hi_s - lo_s
                seg = LineString([
                    (p_cl.x + nx * lo_s, p_cl.y + ny * lo_s),
                    (p_cl.x + nx * hi_s, p_cl.y + ny * hi_s),
                ])
                eff_w = float(seg.intersection(gm["poly"]).length)
            else:
                normal_w = float("nan")
                eff_w = float("nan")

            def _opt_float(k: str) -> Optional[float]:
                v = row.get(k)
                return float(v) if v not in (None, "") else None

            station_rows.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "lakeflag": int(float(row["sword_lakeflag"])),
                    "dist_cl_m": round(dist_cl, 1),
                    "median_offset_m": _opt_float("median_offset_m"),
                    "sword_w_m": _opt_float("sword_w_m"),
                    "s22_w_med": _opt_float("s22_w_med"),
                    "s20_24_w_med": _opt_float("s20_24_w_med"),
                    "v1_normal_w_m": _opt_float("normal_w_m"),
                    "v1_effective_w_m": _opt_float("effective_w_m"),
                    "v2_normal_w_m": round(normal_w, 2) if math.isfinite(normal_w) else None,
                    "v2_effective_w_m": round(eff_w, 2) if math.isfinite(eff_w) else None,
                }
            )

    def _subset_metrics(obs_key: str, pred_key: str, pred_filter) -> Dict[str, Any]:
        pairs = [
            (r[obs_key], r[pred_key])
            for r in station_rows
            if r[obs_key] is not None and r[pred_key] is not None and pred_filter(r)
        ]
        if not pairs:
            return {"n": 0}
        obs = np.array([p[0] for p in pairs], dtype=float)
        pred = np.array([p[1] for p in pairs], dtype=float)
        return _metrics_dict(obs, pred)

    f_t0 = lambda r: True
    f_t0_no_far3 = lambda r: r["id"] not in {"USGS-05355250", "USGS-07024175", "USGS-05420500"}
    f_t1 = lambda r: r["lakeflag"] == 0
    f_t1_no_keokuk = lambda r: f_t1(r) and r["id"] != "USGS-05474500"
    f_t2 = lambda r: r["lakeflag"] == 0 and r["id"] != "USGS-05587498"
    f_t3 = lambda r: f_t2(r) and r["dist_cl_m"] <= 500.0
    f_t4 = lambda r: f_t2(r) and r["median_offset_m"] is not None and abs(r["median_offset_m"]) <= 1000.0
    f_t4_no_keokuk = lambda r: f_t4(r) and r["id"] != "USGS-05474500"
    f_t5 = lambda r: f_t0(r) and (r["s22_w_med"] or 0.0) >= 150.0
    f_t6 = lambda r: f_t4(r) and r["dist_cl_m"] <= 500.0 and (r["s22_w_med"] or 0.0) >= 150.0
    f_t6_2024 = lambda r: f_t4(r) and r["dist_cl_m"] <= 500.0 and (r["s20_24_w_med"] or 0.0) >= 150.0

    tiers = {
        "T0_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t0),
        "T0_2022s_v2_norm": _subset_metrics("s22_w_med", "v2_normal_w_m", f_t0),
        "T0_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t0),
        "T0_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t0),
        "T0_no_far3_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t0_no_far3),
        "T0_no_far3_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t0_no_far3),
        "T0_no_far3_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t0_no_far3),
        "T1_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t1),
        "T1_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t1),
        "T1_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t1),
        "T1_no_keokuk_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t1_no_keokuk),
        "T1_no_keokuk_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t1_no_keokuk),
        "T1_no_keokuk_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t1_no_keokuk),
        "T3_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t3),
        "T3_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t3),
        "T3_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t3),
        "T4_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t4),
        "T4_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t4),
        "T4_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t4),
        "T4_no_keokuk_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t4_no_keokuk),
        "T4_no_keokuk_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t4_no_keokuk),
        "T4_no_keokuk_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t4_no_keokuk),
        "T5_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t5),
        "T5_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t5),
        "T5_2022s_sword": _subset_metrics("s22_w_med", "sword_w_m", f_t5),
        "T6_2022s_v2_eff": _subset_metrics("s22_w_med", "v2_effective_w_m", f_t6),
        "T6_2022s_v1_eff": _subset_metrics("s22_w_med", "v1_effective_w_m", f_t6),
        "T0_2020_24s_v2_eff": _subset_metrics("s20_24_w_med", "v2_effective_w_m", f_t0),
        "T0_2020_24s_v1_eff": _subset_metrics("s20_24_w_med", "v1_effective_w_m", f_t0),
        "T6_2020_24s_v2_eff": _subset_metrics("s20_24_w_med", "v2_effective_w_m", f_t6_2024),
        "T6_2020_24s_v1_eff": _subset_metrics("s20_24_w_med", "v1_effective_w_m", f_t6_2024),
    }
    return {
        "available": True,
        "v2_gpkg": str(v2_gpkg.relative_to(REPO_ROOT)),
        "v2_date_attr": core["date_attr"],
        "v2_uncy_m": core["uncy_attr"],
        "tiers": tiers,
        "stations": station_rows,
    }


def _tex_escape_num(val: Any, fmt: str = "{}") -> str:
    if val is None or val == "":
        return "TBD"
    try:
        return fmt.format(val)
    except Exception:
        return str(val)


def _write_tex_macros(tex_path: Path, prog: Dict[str, Any], comp_rows: List[Dict[str, Any]], usgs: Dict[str, Any]) -> None:
    tex_path.parent.mkdir(parents=True, exist_ok=True)
    done_cnt = sum(1 for r in comp_rows if r["v2_status"] in ("ok", "skipped_ok"))
    total_cnt = int(prog.get("total_rivers", 10))
    lines = [
        "% Auto-generated by experiments/global_v2_full_rivers/scripts/analyze_global_v2.py",
        "% Do not edit by hand; re-run analyze_global_v2.py as additional rivers complete.",
        f"\\newcommand{{\\GlobalVTwoCompletedCount}}{{{done_cnt}}}",
        f"\\newcommand{{\\GlobalVTwoTotalCount}}{{{total_cnt}}}",
        f"\\newcommand{{\\GlobalVTwoGitHead}}{{{prog.get('git_head', 'unknown')}}}",
        f"\\newcommand{{\\GlobalVTwoCumWallHours}}{{{round(float(prog.get('cumulative_wall_seconds', 0.0)) / 3600.0, 2)}}}",
    ]
    for r in comp_rows:
        tag = r["river_id"].capitalize()
        ok = r["v2_status"] in ("ok", "skipped_ok")
        lines.append(f"\\newcommand{{\\GVTwo{tag}ResM}}{{{_tex_escape_num(r.get('v2_res_m'), '{:.0f}')}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}WallS}}{{{_tex_escape_num(r.get('v2_wall_s'), '{:.1f}') if ok else 'TBD'}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}Speedup}}{{{_tex_escape_num(r.get('speedup_x'), '{:.2f}') if ok else 'TBD'}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}AreaKmSq}}{{{_tex_escape_num(r.get('v2_area_km2'), '{:.1f}') if ok else 'TBD'}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}CovPct}}{{{_tex_escape_num(r.get('v2_longitudinal_cov_pct'), '{:.1f}') if ok else 'TBD'}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}Tentacles}}{{{_tex_escape_num(r.get('v2_tentacles_total')) if ok else 'TBD'}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}DateMed}}{{{(r.get('v2_date_med') or r.get('v2_date_attr')) if ok else 'TBD'}}}")
        lines.append(f"\\newcommand{{\\GVTwo{tag}DateIQR}}{{{_tex_escape_num(r.get('v2_date_iqr_days')) if ok else 'TBD'}}}")

    if usgs.get("available"):
        t = usgs["tiers"]
        lines.extend([
            f"\\newcommand{{\\GVTwoUSGSTZeroRMSE}}{{{t['T0_2022s_v2_eff'].get('rmse_m', 'TBD')}}}",
            f"\\newcommand{{\\GVTwoUSGSTZeroMedAPE}}{{{t['T0_2022s_v2_eff'].get('med_ape_pct', 'TBD')}}}",
            f"\\newcommand{{\\GVTwoUSGSTZeroNSE}}{{{t['T0_2022s_v2_eff'].get('nse_1to1', 'TBD')}}}",
            f"\\newcommand{{\\GVTwoUSGSTOneRMSE}}{{{t['T1_2022s_v2_eff'].get('rmse_m', 'TBD')}}}",
            f"\\newcommand{{\\GVTwoUSGSTOneNSE}}{{{t['T1_2022s_v2_eff'].get('nse_1to1', 'TBD')}}}",
            f"\\newcommand{{\\GVTwoUSGSTFourRMSE}}{{{t['T4_2022s_v2_eff'].get('rmse_m', 'TBD')}}}",
            f"\\newcommand{{\\GVTwoUSGSTFourNSE}}{{{t['T4_2022s_v2_eff'].get('nse_1to1', 'TBD')}}}",
        ])
    tex_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(dict.fromkeys(k for r in rows for k in r.keys()))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def _write_summary_md(path: Path, prog: Dict[str, Any], comp_rows: List[Dict[str, Any]], usgs: Dict[str, Any]) -> None:
    done = [r for r in comp_rows if r["v2_status"] in ("ok", "skipped_ok")]
    pending = [r["river_id"] for r in comp_rows if r["v2_status"] not in ("ok", "skipped_ok")]
    lines = [
        f"# Global v2 Interim Comparative Analysis ({len(done)}/10 Completed)",
        "",
        f"- **Updated (UTC):** `{prog.get('updated_utc')}` | **Git HEAD:** `{prog.get('git_head')}` | **Running:** `{prog.get('running_river')}`",
        f"- **Cumulative v2 Wall Time ({len(done)} rivers):** `{float(prog.get('cumulative_wall_seconds', 0.0))/3600.0:.2f} h` | **Errors:** `{prog.get('error_rivers', 0)}`",
        f"- **Pending/Running:** {', '.join(f'`{x}`' for x in pending) if pending else 'none'}",
        f"- **Hardware Profile:** `experiments/hardware_profile.json` (Ryzen 5 5600H 6C/12T, 24 GB DDR4-3200, KIOXIA NVMe)",
        "",
        "## 1. Completed Rivers — `global_v1` vs `global_v2` Side-by-Side",
        "",
        "| River | Res (m) `v1→v2` | Wall (min) `v1→v2` | Speedup | Peak RSS (GB) | Layers `v1→v2` | Area (km²) `v1→v2` | Islands `v1→v2` | Tentacles `v1→v2` | Max Seg LB/RB (km) `v1→v2` | Cross | `Date` / `Uncy_m` | IQR (d) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|",
    ]
    for r in done:
        lines.append(
            f"| `{r['river_id']}` | `20→{r['v2_res_m']:.0f}` | "
            f"`{r['v1_wall_s']/60:.1f}→{r['v2_wall_s']/60:.1f}` | **`{r['speedup_x']:.2f}×`** | "
            f"`{r['v2_peak_rss_mb']/1024:.2f}` | `{r['v1_layers']}→{r['v2_layers']}` | "
            f"`{r['v1_area_km2']:.1f}→{r['v2_area_km2']:.1f}` | `{r['v1_islands']}→{r['v2_islands']}` | "
            f"`{r['v1_tentacles_total']}→{r['v2_tentacles_total']}` | "
            f"`{r['v1_max_seg_lb_km']:.2f}/{r['v1_max_seg_rb_km']:.2f}→{r['v2_max_seg_lb_km']:.2f}/{r['v2_max_seg_rb_km']:.2f}` | "
            f"`{r['v2_cross']}` | `{r.get('v2_date_med') or r['v2_date_attr']}` / `{r['v2_uncy_m']} m` | `{r['v2_date_iqr_days']}` |"
        )

    lines.extend([
        "",
        "## 2. SWORD v17c (`lakeflag == 0`) Coverage, Width & Centerline Offset (`v1 → v2`)",
        "",
        "| River | Cov % `v1→v2` | HW Trunc (km) `v1→v2` | Rel Err % `v1→v2` | CL P50 (m) `v1→v2` | CL P90 (m) `v2` |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for r in done:
        lines.append(
            f"| `{r['river_id']}` | `{r['v1_cov_pct']}→{r['v2_longitudinal_cov_pct']}` | "
            f"`{r['v1_hw_trunc_km']}→{r['v2_headwater_trunc_km']}` | "
            f"`{r['v1_rel_err_pct']}→{r['v2_river0_wetted_rel_err_pct']}` | "
            f"`{r['v1_cl_p50_m']}→{r['v2_river0_cl_offset_p50_m']}` | "
            f"`{r['v2_river0_cl_offset_p90_m']}` |"
        )

    if usgs.get("available"):
        t = usgs["tiers"]
        lines.extend([
            "",
            "## 3. Mississippi (2022) — Independent USGS ADCP Re-Score (`v1` vs `v2` vs `SWORD v17c`)",
            "",
            f"- **v2 `Date`:** `{usgs['v2_date_attr']}` | **`Uncy_m`:** `{usgs['v2_uncy_m']} m` | Season window locked to `2022-07-01..2022-10-15`.",
            "",
            "| Tier / Metric | `n` | Bias Med (m) | MAE (m) | Med AE (m) | RMSE (m) | Med APE (%) | `r` | `NSE (1:1)` | `≤20%` |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for label, key in [
            ("**T0 (2022s) `v2` Effective**", "T0_2022s_v2_eff"),
            ("T0 (2022s) `v2` Outer Wetted", "T0_2022s_v2_norm"),
            ("T0 (2022s) `v1` Effective", "T0_2022s_v1_eff"),
            ("T0 (2022s) SWORD v17c", "T0_2022s_sword"),
            ("**T1 (2022s, excl. Red Wing) `v2` Eff**", "T1_2022s_v2_eff"),
            ("T1 (2022s) `v1` Effective", "T1_2022s_v1_eff"),
            ("T1 (2022s) SWORD v17c", "T1_2022s_sword"),
            ("**T4 (2022s, \\|off\\|≤1 km) `v2` Eff**", "T4_2022s_v2_eff"),
            ("T4 (2022s) `v1` Effective", "T4_2022s_v1_eff"),
            ("T4 (2022s) SWORD v17c", "T4_2022s_sword"),
            ("T6 (2022s, strict) `v2` Eff", "T6_2022s_v2_eff"),
            ("T6 (2022s, strict) `v1` Eff", "T6_2022s_v1_eff"),
            ("T0 (2020–24s) `v2` Eff", "T0_2020_24s_v2_eff"),
            ("T6 (2020–24s) `v2` Eff", "T6_2020_24s_v2_eff"),
        ]:
            m = t[key]
            lines.append(
                f"| {label} | {m['n']} | {m.get('med_bias_m')} | {m.get('mae_m')} | {m.get('med_ae_m')} | "
                f"{m.get('rmse_m')} | {m.get('med_ape_pct')} | {m.get('r')} | {m.get('nse_1to1')} | {m.get('pct_within_20pct')}% |"
            )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--usgs-csv",
        type=Path,
        default=DEFAULT_USGS_CSV,
        help="Optional path to mississippi_usgs_vs_extracted_qc_final.csv for USGS ADCP re-scoring.",
    )
    ap.add_argument(
        "--summary-md",
        type=Path,
        default=DEFAULT_SUMMARY_MD,
        help="Optional path to write an interim markdown comparative summary.",
    )
    ap.add_argument("--tex-out", type=Path, default=DEFAULT_TEX_OUT)
    args = ap.parse_args()

    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    prog = json.loads((V2_OUT / "PROGRESS.json").read_text(encoding="utf-8"))

    # Load v1 baseline summary
    v1_summary: Dict[str, Dict[str, Any]] = {}
    with open(V1_EXP / "analysis" / "global_v1_summary.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            v1_summary[row["river_id"]] = row

    v2_rows: List[Dict[str, Any]] = []
    comp_rows: List[Dict[str, Any]] = []

    for rprog in prog["rivers"]:
        rid = rprog["river_id"]
        v1s = v1_summary[rid]
        v1_gpkg = V1_OUT / rid / "2022" / f"{rid}_2022_v1.gpkg"
        v2_gpkg = V2_OUT / rid / "2022" / f"{rid}_2022_v2.gpkg"
        v2_meta_path = V2_OUT / rid / "2022" / f"{rid}_2022_meta.json"

        row_base: Dict[str, Any] = {
            "river_id": rid,
            "v2_status": rprog["status"],
            "v2_res_m": rprog["target_resolution_m"],
            "v1_wall_s": float(v1s["wall_s"]),
            "v1_area_km2": float(v1s["area_km2"]),
            "v1_islands": int(v1s["islands"]),
            "v1_cov_pct": float(v1s["longitudinal_cov_pct"]),
            "v1_hw_trunc_km": float(v1s["headwater_trunc_km"]),
            "v1_rel_err_pct": float(v1s["river0_bankfull_rel_err_pct"]),
            "v1_cl_p50_m": float(v1s["river0_cl_offset_p50_m"]),
        }

        if rprog["status"] not in ("ok", "skipped_ok") or not v2_gpkg.exists() or not v2_meta_path.exists():
            comp_rows.append(row_base)
            continue

        print(f"[EVAL] Analyzing {rid} (v1 vs v2)...", flush=True)
        meta2 = json.loads(v2_meta_path.read_text(encoding="utf-8"))
        c1 = _load_gpkg_core(v1_gpkg)
        c2 = _load_gpkg_core(v2_gpkg)

        # Reproject v1 guide centerline into each dataset's CRS for tentacle count
        guide_v1_g = c1["cl"]
        t1_lb = _count_tentacles_safe(c1["lb"], guide_v1_g, c1["crs"])
        t1_rb = _count_tentacles_safe(c1["rb"], guide_v1_g, c1["crs"])
        guide_v2_g = _reproject_geom(c2["cl"], c2["crs"], c2["crs"])
        t2_lb = _count_tentacles_safe(c2["lb"], guide_v2_g, c2["crs"])
        t2_rb = _count_tentacles_safe(c2["rb"], guide_v2_g, c2["crs"])

        v1_lb_max, v1_lb_1k, v1_lb_5k = _segment_stats(c1["lb"])
        v1_rb_max, v1_rb_1k, v1_rb_5k = _segment_stats(c1["rb"])
        v2_lb_max, v2_lb_1k, v2_lb_5k = _segment_stats(c2["lb"])
        v2_rb_max, v2_rb_1k, v2_rb_5k = _segment_stats(c2["rb"])

        sw2 = _sword_eval(rid, c2)
        ds = meta2.get("selected_dates_summary") or {}
        qa2 = meta2.get("qa_summary") or {}
        wall2 = float(meta2["wall_seconds"])
        speedup = round(float(v1s["wall_s"]) / wall2, 2) if wall2 > 0 else None

        v2_row = {
            "river_id": rid,
            "res_m": rprog["target_resolution_m"],
            "wall_s": wall2,
            "peak_rss_mb": meta2.get("peak_rss_mb"),
            "run_dir_mb": meta2.get("run_dir_mb"),
            "gpkg_mb": meta2.get("gpkg_mb"),
            "n_layers": c2["n_layers"],
            "date_attr": c2["date_attr"],
            "uncy_m": c2["uncy_attr"],
            "date_min": ds.get("min_date"),
            "date_med": ds.get("median_date"),
            "date_max": ds.get("max_date"),
            "date_iqr_days": ds.get("iqr_days"),
            "lb_km": c2["lb_len_km"],
            "rb_km": c2["rb_len_km"],
            "cl_km": c2["cl_len_km"],
            "area_km2": qa2.get("area_utm_km2", c2["area_km2_crs"]),
            "islands": c2["islands"],
            "cross": qa2.get("cross_bank_intersections", 0),
            "tentacles_lb": t2_lb,
            "tentacles_rb": t2_rb,
            "tentacles_total": t2_lb + t2_rb,
            "max_seg_lb_km": round(v2_lb_max / 1000.0, 2),
            "max_seg_rb_km": round(v2_rb_max / 1000.0, 2),
            "n_seg_gt5km_lb": v2_lb_5k,
            "n_seg_gt5km_rb": v2_rb_5k,
            **sw2,
        }
        v2_rows.append(v2_row)

        comp = {
            **row_base,
            "v2_wall_s": wall2,
            "speedup_x": speedup,
            "v2_peak_rss_mb": meta2.get("peak_rss_mb"),
            "v1_layers": c1["n_layers"],
            "v2_layers": c2["n_layers"],
            "v1_date_attr": c1["date_attr"],
            "v2_date_attr": c2["date_attr"],
            "v2_date_med": ds.get("median_date"),
            "v1_uncy_m": c1["uncy_attr"],
            "v2_uncy_m": c2["uncy_attr"],
            "v2_date_iqr_days": ds.get("iqr_days"),
            "v1_lb_km": c1["lb_len_km"],
            "v2_lb_km": c2["lb_len_km"],
            "v1_rb_km": c1["rb_len_km"],
            "v2_rb_km": c2["rb_len_km"],
            "v2_area_km2": qa2.get("area_utm_km2", c2["area_km2_crs"]),
            "v2_islands": c2["islands"],
            "v2_cross": qa2.get("cross_bank_intersections", 0),
            "v1_tentacles_total": t1_lb + t1_rb,
            "v2_tentacles_total": t2_lb + t2_rb,
            "v1_max_seg_lb_km": round(v1_lb_max / 1000.0, 2),
            "v1_max_seg_rb_km": round(v1_rb_max / 1000.0, 2),
            "v2_max_seg_lb_km": round(v2_lb_max / 1000.0, 2),
            "v2_max_seg_rb_km": round(v2_rb_max / 1000.0, 2),
            "v1_n_seg_gt5km": v1_lb_5k + v1_rb_5k,
            "v2_n_seg_gt5km": v2_lb_5k + v2_rb_5k,
            **{f"v2_{k}": v for k, v in sw2.items()},
        }
        comp_rows.append(comp)

    _write_csv(ANALYSIS_DIR / "global_v2_summary.csv", v2_rows)
    _write_csv(ANALYSIS_DIR / "global_v1_vs_v2_comparison.csv", comp_rows)

    print("[EVAL] Re-scoring Mississippi v2 vs USGS ADCP...", flush=True)
    if args.usgs_csv is None:
        print("[SKIP] --usgs-csv not provided; skipping USGS ADCP re-scoring.", flush=True)
        usgs = {"available": False}
    else:
        usgs_path = Path(args.usgs_csv)
        if not usgs_path.exists():
            raise FileNotFoundError(
                f"USGS validation CSV not found: {usgs_path}. "
                "Pass --usgs-csv <path> pointing to mississippi_usgs_vs_extracted_qc_final.csv."
            )
        usgs = _evaluate_usgs_mississippi(
            V2_OUT / "mississippi" / "2022" / "mississippi_2022_v2.gpkg",
            usgs_path,
        )
    (ANALYSIS_DIR / "global_v2_usgs_mississippi.json").write_text(json.dumps(usgs, indent=2), encoding="utf-8")

    _write_tex_macros(Path(args.tex_out), prog, comp_rows, usgs)
    if args.summary_md is not None:
        _write_summary_md(Path(args.summary_md), prog, comp_rows, usgs)

    print(f"[DONE] Analyzed {len(v2_rows)}/{len(comp_rows)} completed rivers.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
