#!/usr/bin/env python3
"""Cross-continent Phase 3 evaluator for global_v1_full_rivers."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pyproj
import shapely
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon
from shapely.ops import transform as shp_transform, unary_union
from shapely.strtree import STRtree

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_ROOT = REPO_ROOT / "experiments" / "global_v1_full_rivers"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _fill_polygon_holes(geom: Any) -> Any:
    """Return outer-ring (hole-filled) polygonal geometry for corridor coverage checks."""
    if geom is None or geom.is_empty:
        return geom
    if isinstance(geom, Polygon):
        return Polygon(geom.exterior)
    if isinstance(geom, MultiPolygon) or hasattr(geom, "geoms"):
        polys = [Polygon(g.exterior) for g in geom.geoms if isinstance(g, Polygon) and not g.is_empty]
        return unary_union(polys) if polys else geom
    return geom


def _as_single_linestring(geom: Any) -> LineString:
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        coords = [c for part in geom.geoms for c in part.coords]
        return LineString(coords)
    raise TypeError(f"Expected LineString/MultiLineString, got {type(geom)}")


def _segment_index_tree(line: LineString) -> Tuple[List[LineString], STRtree]:
    coords = list(line.coords)
    segs = [LineString([coords[i], coords[i + 1]]) for i in range(len(coords) - 1) if coords[i] != coords[i + 1]]
    return segs, STRtree(segs)


def _ray_transect_side_dist(
    pt: Point,
    transect: LineString,
    tree: STRtree,
    segs: List[LineString],
    side_sign: int,
    nx: float,
    ny: float,
) -> Optional[float]:
    """Return orthogonal intersection distance along ``transect`` on ``side_sign`` (no endpoint fallback)."""
    cand_idx = tree.query(transect)
    best_d = float("inf")
    for idx in cand_idx:
        seg = segs[int(idx)]
        inter = transect.intersection(seg)
        if inter.is_empty:
            continue
        if inter.geom_type == "Point":
            pts = [inter]
        elif inter.geom_type == "MultiPoint":
            pts = list(inter.geoms)
        elif hasattr(inter, "geoms"):
            pts = [g.representative_point() for g in inter.geoms]
        else:
            pts = [inter.representative_point()]
        for p in pts:
            proj_s = (p.x - pt.x) * nx + (p.y - pt.y) * ny
            if side_sign == 0 or (proj_s * side_sign >= -1.0):
                d = math.hypot(p.x - pt.x, p.y - pt.y)
                if d < best_d:
                    best_d = d
    return best_d if math.isfinite(best_d) else None


def _step2_water_transect_width(transect: LineString, s2_tree: Optional[STRtree], s2_polys: List[Any]) -> float:
    """Return total open-water wetted width (m) of Step 2 polygons intersected by ``transect``."""
    if s2_tree is None or not s2_polys:
        return float("nan")
    total_len = 0.0
    for idx in s2_tree.query(transect):
        pg = s2_polys[int(idx)]
        inter = transect.intersection(pg)
        if not inter.is_empty:
            total_len += float(inter.length)
    return total_len


def _load_sword_reaches(csv_path: Path) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    rows: List[Dict[str, Any]] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(
                {
                    "station_km": float(r["station_km"]),
                    "width_m": float(r["width_m"]),
                    "lakeflag": int(float(r.get("lakeflag") or 0)),
                    "reach_id": r.get("reach_id", ""),
                    "river_name": r.get("river_name", ""),
                }
            )
    rows.sort(key=lambda x: x["station_km"])
    stns = np.array([x["station_km"] for x in rows], dtype=float)
    return stns, rows


def _summarize_covered(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize orthogonal width accuracy on covered stations (separating Step2 open-water & wetted LB-RB envelope)."""
    cov = [r for r in records if r["in_envelope"] and r["bankfull_w_m"] is not None]
    if not cov:
        return {
            "n_covered": 0,
            "sword_w_p50_m": None,
            "step2_w_p50_m": None,
            "step2_abs_err_m": None,
            "step2_bias_m": None,
            "step2_rel_err_pct": None,
            "bankfull_w_p50_m": None,
            "bankfull_abs_err_m": None,
            "bankfull_bias_m": None,
            "bankfull_p90_err_m": None,
            "bankfull_rel_err_pct": None,
            "cl_offset_p50_m": None,
            "cl_offset_p90_m": None,
        }
    sw = np.array([r["sword_w_m"] for r in cov], dtype=float)
    bf = np.array([r["bankfull_w_m"] for r in cov], dtype=float)
    s2 = np.array([r["step2_w_m"] for r in cov], dtype=float)

    bf_err = bf - sw
    bf_abs = np.abs(bf_err)
    bf_rel = np.where(sw > 0, (bf_abs / sw) * 100.0, np.nan)

    s2_ok = np.isfinite(s2) & (s2 > 0)
    s2_err = s2[s2_ok] - sw[s2_ok]
    s2_abs = np.abs(s2_err)
    s2_rel = np.where(sw[s2_ok] > 0, (s2_abs / sw[s2_ok]) * 100.0, np.nan)

    cl_off = np.array([r["cl_offset_m"] for r in cov], dtype=float)
    return {
        "n_covered": int(len(cov)),
        "sword_w_p50_m": round(float(np.nanmedian(sw)), 1),
        "step2_w_p50_m": round(float(np.nanmedian(s2[s2_ok])), 1) if np.any(s2_ok) else None,
        "step2_abs_err_m": round(float(np.nanmedian(s2_abs)), 1) if np.any(s2_ok) else None,
        "step2_bias_m": round(float(np.nanmedian(s2_err)), 1) if np.any(s2_ok) else None,
        "step2_rel_err_pct": round(float(np.nanmedian(s2_rel)), 1) if np.any(s2_ok) else None,
        "bankfull_w_p50_m": round(float(np.nanmedian(bf)), 1),
        "bankfull_abs_err_m": round(float(np.nanmedian(bf_abs)), 1),
        "bankfull_bias_m": round(float(np.nanmedian(bf_err)), 1),
        "bankfull_p90_err_m": round(float(np.nanpercentile(bf_abs, 90)), 1),
        "bankfull_rel_err_pct": round(float(np.nanmedian(bf_rel)), 1),
        "cl_offset_p50_m": round(float(np.nanmedian(cl_off)), 1),
        "cl_offset_p90_m": round(float(np.nanpercentile(cl_off, 90)), 1),
    }


def _resolve_global_v1_run_dir(rid: str, year: str = "2022") -> Path:
    primary = REPO_ROOT / "outputs" / "global_v1" / rid / year
    legacy = EXP_ROOT / "runs" / rid / year
    return primary if primary.exists() or not legacy.exists() else legacy


def evaluate_river(rid: str, manifest_entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from river_analysis.config import load_river_config
    from river_analysis.io import read_vector

    run_dir = _resolve_global_v1_run_dir(rid, "2022")
    gpkg_path = run_dir / f"{rid}_2022_v1.gpkg"
    meta_path = run_dir / f"{rid}_2022_meta.json"
    if not gpkg_path.exists() or not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if str(meta.get("status", "")).lower() != "ok":
        return None

    cfg = load_river_config(str(REPO_ROOT / manifest_entry["config_yaml"]))
    lb_vl = read_vector(str(gpkg_path), layer="Annual_Left_Banks")
    rb_vl = read_vector(str(gpkg_path), layer="Annual_Right_Banks")
    cl_vl = read_vector(str(gpkg_path), layer="Annual_Centerlines")
    env_vl = read_vector(str(gpkg_path), layer="Annual_River_Polygons")
    s2_vl = read_vector(str(gpkg_path), layer="Step2_Reach_Span_Filtered")
    try:
        s5_vl = read_vector(str(gpkg_path), layer="Step5_Pruned_Channel_Envelope")
        s5_geom = unary_union([g for g in s5_vl.geometries if g is not None and not g.is_empty])
    except Exception:
        s5_geom = None

    work_crs = lb_vl.crs
    lb = _as_single_linestring(lb_vl.geometries[0])
    rb = _as_single_linestring(rb_vl.geometries[0])
    cl = _as_single_linestring(cl_vl.geometries[0])
    env_geom = unary_union([g for g in env_vl.geometries if g is not None and not g.is_empty])
    wetted_buf = env_geom.buffer(25.0) if not env_geom.is_empty else None
    if wetted_buf is not None:
        shapely.prepare(wetted_buf)

    corridor_base = s5_geom if (s5_geom is not None and not s5_geom.is_empty) else env_geom
    corridor_filled = _fill_polygon_holes(corridor_base)
    env_buf = corridor_filled.buffer(25.0) if (corridor_filled is not None and not corridor_filled.is_empty) else None
    if env_buf is not None:
        shapely.prepare(env_buf)

    s2_polys = [g for g in s2_vl.geometries if g is not None and not g.is_empty]
    s2_tree = STRtree(s2_polys) if s2_polys else None

    guide_wgs = _as_single_linestring(
        unary_union(read_vector(str(REPO_ROOT / manifest_entry["centerline_geojson"]), target_crs="EPSG:4326").geometries)
    )
    tf_wgs_to_work = pyproj.Transformer.from_crs("EPSG:4326", work_crs, always_xy=True).transform
    guide_work = shp_transform(tf_wgs_to_work, guide_wgs)

    stations_vl = read_vector(str(REPO_ROOT / manifest_entry["stations_500m_geojson"]), target_crs=work_crs)
    sword_stns_km, sword_rows = _load_sword_reaches(REPO_ROOT / manifest_entry["sword_ref_csv"])

    lb_segs, lb_tree = _segment_index_tree(lb)
    rb_segs, rb_tree = _segment_index_tree(rb)
    cl_segs, cl_tree = _segment_index_tree(cl)

    max_tr_hw = max(float(cfg.spatial_filters.max_transect_channel_width_m), 3000.0)
    guide_len = float(guide_work.length)

    station_records: List[Dict[str, Any]] = []
    for geom, props in zip(stations_vl.geometries, stations_vl.records):
        pt = geom if isinstance(geom, Point) else geom.representative_point()
        stn_km = float(props.get("station_km", 0.0))
        idx = int(np.searchsorted(sword_stns_km, stn_km))
        if idx <= 0:
            sw_row = sword_rows[0]
        elif idx >= len(sword_rows):
            sw_row = sword_rows[-1]
        else:
            sw_row = sword_rows[idx - 1] if abs(sword_stns_km[idx - 1] - stn_km) <= abs(sword_stns_km[idx] - stn_km) else sword_rows[idx]

        s_proj = float(guide_work.project(pt))
        p0 = guide_work.interpolate(max(0.0, s_proj - 150.0))
        p1 = guide_work.interpolate(min(guide_len, s_proj + 150.0))
        tx, ty = p1.x - p0.x, p1.y - p0.y
        nm = math.hypot(tx, ty)
        nx, ny = (-ty / nm, tx / nm) if nm > 1e-6 else (0.0, 1.0)

        half_tr = max(max_tr_hw, 2.0 * sw_row["width_m"], 2500.0)
        tr_line = LineString([(pt.x - nx * half_tr, pt.y - ny * half_tr), (pt.x + nx * half_tr, pt.y + ny * half_tr)])

        in_env = bool(env_buf.contains(pt)) if env_buf is not None else False
        in_wetted = bool(wetted_buf.contains(pt)) if wetted_buf is not None else False
        d_l = _ray_transect_side_dist(pt, tr_line, lb_tree, lb_segs, +1, nx, ny)
        d_r = _ray_transect_side_dist(pt, tr_line, rb_tree, rb_segs, -1, nx, ny)
        if d_l is None or d_r is None:
            # Check opposite sign convention if river orientation locally flips
            d_l2 = _ray_transect_side_dist(pt, tr_line, lb_tree, lb_segs, -1, nx, ny)
            d_r2 = _ray_transect_side_dist(pt, tr_line, rb_tree, rb_segs, +1, nx, ny)
            if d_l2 is not None and d_r2 is not None:
                d_l, d_r = d_l2, d_r2
        bankfull_w = (d_l + d_r) if (in_env and d_l is not None and d_r is not None) else None
        step2_w = _step2_water_transect_width(tr_line, s2_tree, s2_polys)

        cl_idx = cl_tree.nearest(pt)
        cl_off = float(pt.distance(cl_segs[int(cl_idx)])) if in_env else float("nan")

        wet_err = float("nan")
        if in_env and s2_tree is not None:
            lb_near = lb_segs[int(lb_tree.nearest(pt))].representative_point()
            rb_near = rb_segs[int(rb_tree.nearest(pt))].representative_point()
            w_l = float(lb_near.distance(s2_polys[int(s2_tree.nearest(lb_near))]))
            w_r = float(rb_near.distance(s2_polys[int(s2_tree.nearest(rb_near))]))
            wet_err = 0.5 * (w_l + w_r)

        station_records.append(
            {
                "station_km": stn_km,
                "reach_50km": int(stn_km // 50.0) * 50,
                "sword_w_m": sw_row["width_m"],
                "lakeflag": sw_row["lakeflag"],
                "bankfull_w_m": bankfull_w,
                "step2_w_m": step2_w,
                "cl_offset_m": cl_off,
                "in_envelope": in_env,
                "in_wetted": in_wetted,
                "wet_edge_m": wet_err,
            }
        )

    cov_stns = [r["station_km"] for r in station_records if r["in_envelope"]]
    first_cov_km = min(cov_stns) if cov_stns else 0.0
    last_cov_km = max(cov_stns) if cov_stns else 0.0
    n_total = len(station_records)
    n_cov = len(cov_stns)
    n_hw_trunc = sum(1 for r in station_records if not r["in_envelope"] and r["station_km"] < first_cov_km)
    n_mouth_trunc = sum(1 for r in station_records if not r["in_envelope"] and r["station_km"] > last_cov_km)
    n_int_gap = sum(1 for r in station_records if not r["in_envelope"] and first_cov_km <= r["station_km"] <= last_cov_km)

    longitudinal_cov_pct = round(100.0 * n_cov / max(1, n_total), 2)
    in_wetted_channel_pct = round(100.0 * sum(1 for r in station_records if r["in_wetted"]) / max(1, n_total), 2)
    headwater_trunc_km = round(n_hw_trunc * 0.5, 1)
    mouth_trunc_km = round(n_mouth_trunc * 0.5, 1)
    interior_gap_km = round(n_int_gap * 0.5, 1)

    river_only = [r for r in station_records if r["lakeflag"] == 0]
    lake_only = [r for r in station_records if r["lakeflag"] > 0]

    # 50 km reach isolation
    reach_bins: Dict[int, List[Dict[str, Any]]] = {}
    for r in station_records:
        reach_bins.setdefault(r["reach_50km"], []).append(r)

    reach_rows: List[Dict[str, Any]] = []
    for rk in sorted(reach_bins.keys()):
        recs = reach_bins[rk]
        cov_r = [x for x in recs if x["in_envelope"] and x["bankfull_w_m"] is not None]
        cov_pct = 100.0 * sum(1 for x in recs if x["in_envelope"]) / max(1, len(recs))
        lake_pct = 100.0 * sum(1 for x in recs if x["lakeflag"] > 0) / max(1, len(recs))
        sw_all = np.array([x["sword_w_m"] for x in recs], dtype=float)
        if cov_r:
            sw = np.array([x["sword_w_m"] for x in cov_r], dtype=float)
            bf = np.array([x["bankfull_w_m"] for x in cov_r], dtype=float)
            s2 = np.array([x["step2_w_m"] for x in cov_r], dtype=float)
            bf_rel = np.where(sw > 0, np.abs(bf - sw) / sw * 100.0, np.nan)
            s2_ok = np.isfinite(s2) & (s2 > 0)
            s2_rel = np.where(sw[s2_ok] > 0, np.abs(s2[s2_ok] - sw[s2_ok]) / sw[s2_ok] * 100.0, np.nan)
            wet = np.array([x["wet_edge_m"] for x in cov_r], dtype=float)
            cl_o = np.array([x["cl_offset_m"] for x in cov_r], dtype=float)
            bf_med = round(float(np.nanmedian(bf)), 1)
            s2_med = round(float(np.nanmedian(s2[s2_ok])), 1) if np.any(s2_ok) else None
            bf_rel_med = round(float(np.nanmedian(bf_rel)), 1)
            s2_rel_med = round(float(np.nanmedian(s2_rel)), 1) if np.any(s2_ok) else None
            cl_med = round(float(np.nanmedian(cl_o)), 1)
            wet_p50 = round(float(np.nanmedian(wet)), 1)
            wet_p90 = round(float(np.nanpercentile(wet, 90)), 1)
        else:
            bf_med = s2_med = bf_rel_med = s2_rel_med = cl_med = wet_p50 = wet_p90 = None

        reach_rows.append(
            {
                "river_id": rid,
                "reach_start_km": rk,
                "reach_end_km": rk + 50,
                "n_stations": len(recs),
                "covered_pct": round(cov_pct, 1),
                "lake_pct": round(lake_pct, 1),
                "sword_w_med_m": round(float(np.nanmedian(sw_all)), 1),
                "step2_w_med_m": s2_med,
                "bankfull_w_med_m": bf_med,
                "step2_rel_err_pct": s2_rel_med,
                "bankfull_rel_err_pct": bf_rel_med,
                "cl_offset_med_m": cl_med,
                "wet_edge_p50_m": wet_p50,
                "wet_edge_p90_m": wet_p90,
            }
        )

    cov_pure_reaches = [
        rr for rr in reach_rows
        if rr["lake_pct"] < 50.0 and rr["covered_pct"] >= 50.0 and rr["bankfull_rel_err_pct"] is not None
    ] or [rr for rr in reach_rows if rr["bankfull_rel_err_pct"] is not None]
    sorted_by_err = sorted(cov_pure_reaches, key=lambda x: x["bankfull_rel_err_pct"])
    best_reach = sorted_by_err[0]
    med_reach = sorted_by_err[len(sorted_by_err) // 2]
    worst_reach = sorted_by_err[-1]

    qa = meta.get("qa_summary") or {}
    ql = qa.get("qa_left") or {}
    qr = qa.get("qa_right") or {}
    al = qa.get("align_left") or {}
    ar = qa.get("align_right") or {}

    summary = {
        "river_id": rid,
        "continent": manifest_entry.get("continent", ""),
        "sword_km": manifest_entry.get("geod_km"),
        "wall_s": meta.get("wall_seconds"),
        "disk_mb": meta.get("run_dir_mb"),
        "area_km2": qa.get("area_utm_km2"),
        "islands": qa.get("n_islands_preserved"),
        "lb_km": ql.get("utm_len_km"),
        "rb_km": qr.get("utm_len_km"),
        "is_simple_lb": bool(lb.is_simple),
        "is_simple_rb": bool(rb.is_simple),
        "cross_intersections": 1 if lb.intersects(rb) else 0,
        "min_clearance_m": round(float(lb.distance(rb)), 2),
        "tentacles_lb": ql.get("n_tentacles"),
        "tentacles_rb": qr.get("n_tentacles"),
        "wet_lb_p50_m": al.get("p50_m"),
        "wet_lb_p90_m": al.get("p90_m"),
        "wet_rb_p50_m": ar.get("p50_m"),
        "wet_rb_p90_m": ar.get("p90_m"),
        "longitudinal_cov_pct": longitudinal_cov_pct,
        "in_wetted_channel_pct": in_wetted_channel_pct,
        "headwater_trunc_km": headwater_trunc_km,
        "mouth_trunc_km": mouth_trunc_km,
        "interior_gap_km": interior_gap_km,
        "river_only": _summarize_covered(river_only),
        "lake_only": _summarize_covered(lake_only),
        "all_reaches": _summarize_covered(station_records),
        "best_50km": best_reach,
        "median_50km": med_reach,
        "worst_50km": worst_reach,
    }
    return {"summary": summary, "reaches": reach_rows}


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze completed global_v1_full_rivers runs against SWORD v17c.")
    parser.add_argument("--rivers", nargs="+", default=None, help="Optional subset of river IDs")
    args = parser.parse_args()

    manifest = json.loads((EXP_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    rivers_dict = manifest.get("rivers") or {}
    target_ids = [r.lower() for r in args.rivers] if args.rivers else list(rivers_dict.keys())

    out_dir = EXP_ROOT / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)

    summaries: List[Dict[str, Any]] = []
    all_reaches: List[Dict[str, Any]] = []
    for rid in target_ids:
        entry = rivers_dict.get(rid)
        if not entry:
            continue
        res = evaluate_river(rid, entry)
        if res is None:
            print(f"[SKIP] {rid}: not yet completed", flush=True)
            continue
        s = res["summary"]
        ro = s["river_only"]
        summaries.append(s)
        all_reaches.extend(res["reaches"])
        print(
            f"[EVAL] {rid:12s} | cov={s['longitudinal_cov_pct']:5.1f}% (wet={s['in_wetted_channel_pct']:5.1f}% hw_trunc={s['headwater_trunc_km']}km gap={s['interior_gap_km']}km) | "
            f"SWORD(cov lake0 n={ro['n_covered']}): sw={ro['sword_w_p50_m']}m | "
            f"step2={ro['step2_w_p50_m']}m ({ro['step2_rel_err_pct']}%) | "
            f"wetted_env={ro['bankfull_w_p50_m']}m ({ro['bankfull_rel_err_pct']}%) clOff={ro['cl_offset_p50_m']}m",
            flush=True,
        )

    if summaries:
        sum_csv = out_dir / "global_v1_summary.csv"
        flat_rows = []
        for s in summaries:
            ro = s["river_only"]
            flat_rows.append(
                {
                    "river_id": s["river_id"],
                    "continent": s["continent"],
                    "sword_km": s["sword_km"],
                    "wall_s": s["wall_s"],
                    "disk_mb": s["disk_mb"],
                    "area_km2": s["area_km2"],
                    "islands": s["islands"],
                    "is_simple_lb": s["is_simple_lb"],
                    "is_simple_rb": s["is_simple_rb"],
                    "cross_intersections": s["cross_intersections"],
                    "min_clearance_m": s["min_clearance_m"],
                    "wet_lb_p50_m": s["wet_lb_p50_m"],
                    "wet_rb_p50_m": s["wet_rb_p50_m"],
                    "longitudinal_cov_pct": s["longitudinal_cov_pct"],
                    "in_wetted_channel_pct": s["in_wetted_channel_pct"],
                    "headwater_trunc_km": s["headwater_trunc_km"],
                    "mouth_trunc_km": s["mouth_trunc_km"],
                    "interior_gap_km": s["interior_gap_km"],
                    "river0_covered_n": ro["n_covered"],
                    "river0_sword_w_p50_m": ro["sword_w_p50_m"],
                    "river0_step2_w_p50_m": ro["step2_w_p50_m"],
                    "river0_step2_bias_m": ro["step2_bias_m"],
                    "river0_step2_rel_err_pct": ro["step2_rel_err_pct"],
                    "river0_wetted_w_p50_m": ro["bankfull_w_p50_m"],
                    "river0_wetted_bias_m": ro["bankfull_bias_m"],
                    "river0_wetted_rel_err_pct": ro["bankfull_rel_err_pct"],
                    "river0_bankfull_w_p50_m": ro["bankfull_w_p50_m"],
                    "river0_bankfull_bias_m": ro["bankfull_bias_m"],
                    "river0_bankfull_rel_err_pct": ro["bankfull_rel_err_pct"],
                    "river0_cl_offset_p50_m": ro["cl_offset_p50_m"],
                    "best_50km": f"{s['best_50km']['reach_start_km']}-{s['best_50km']['reach_end_km']}km",
                    "best_50km_rel_pct": s["best_50km"]["bankfull_rel_err_pct"],
                    "worst_50km": f"{s['worst_50km']['reach_start_km']}-{s['worst_50km']['reach_end_km']}km",
                    "worst_50km_rel_pct": s["worst_50km"]["bankfull_rel_err_pct"],
                }
            )
        with open(sum_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(flat_rows[0].keys()))
            w.writeheader()
            w.writerows(flat_rows)

        reaches_csv = out_dir / "global_v1_50km_reaches.csv"
        with open(reaches_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(all_reaches[0].keys()))
            w.writeheader()
            w.writerows(all_reaches)

        (out_dir / "global_v1_report.json").write_text(
            json.dumps({"summaries": summaries}, indent=2),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
