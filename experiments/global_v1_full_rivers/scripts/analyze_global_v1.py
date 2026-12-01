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
from shapely.geometry import LineString, MultiLineString, MultiPoint, Point, Polygon
from shapely.ops import transform as shp_transform, unary_union
from shapely.strtree import STRtree

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_ROOT = REPO_ROOT / "experiments" / "global_v1_full_rivers"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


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


def _nearest_transect_dist(pt: Point, transect: LineString, tree: STRtree, segs: List[LineString], side_sign: int, nx: float, ny: float) -> Tuple[float, bool]:
    """Return distance along normal/nearest segment on one side of station."""
    cand_idx = tree.query(transect)
    best_d = float("inf")
    hit = False
    for idx in cand_idx:
        seg = segs[int(idx)]
        inter = transect.intersection(seg)
        if inter.is_empty:
            continue
        pts = []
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
                    hit = True
    if hit:
        return best_d, True
    # Fallback to nearest point on bankline
    near_idx = tree.nearest(pt)
    return float(pt.distance(segs[int(near_idx)])), False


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


def _summarize_subset(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not records:
        return {
            "n_valid": 0,
            "sword_w_p50_m": None,
            "ext_w_p50_m": None,
            "median_abs_err_m": None,
            "bias_m": None,
            "p90_abs_err_m": None,
            "rel_pct_err_p50": None,
            "cl_offset_p50_m": None,
            "cl_offset_p90_m": None,
            "poly_cov_pct": None,
        }
    sw = np.array([r["sword_w_m"] for r in records], dtype=float)
    ew = np.array([r["ext_w_m"] for r in records], dtype=float)
    err = ew - sw
    abs_err = np.abs(err)
    rel_pct = np.where(sw > 0, (abs_err / sw) * 100.0, np.nan)
    cl_off = np.array([r["cl_offset_m"] for r in records], dtype=float)
    in_env = np.array([1.0 if r["in_envelope"] else 0.0 for r in records], dtype=float)
    return {
        "n_valid": int(len(records)),
        "sword_w_p50_m": round(float(np.nanmedian(sw)), 1),
        "ext_w_p50_m": round(float(np.nanmedian(ew)), 1),
        "median_abs_err_m": round(float(np.nanmedian(abs_err)), 1),
        "bias_m": round(float(np.nanmedian(err)), 1),
        "p90_abs_err_m": round(float(np.nanpercentile(abs_err, 90)), 1),
        "rel_pct_err_p50": round(float(np.nanmedian(rel_pct)), 1),
        "cl_offset_p50_m": round(float(np.nanmedian(cl_off)), 1),
        "cl_offset_p90_m": round(float(np.nanpercentile(cl_off, 90)), 1),
        "poly_cov_pct": round(float(np.mean(in_env) * 100.0), 2),
    }


def evaluate_river(rid: str, manifest_entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from river_analysis.config import load_river_config
    from river_analysis.io import read_vector

    run_dir = EXP_ROOT / "runs" / rid / "2022"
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

    work_crs = lb_vl.crs
    lb = _as_single_linestring(lb_vl.geometries[0])
    rb = _as_single_linestring(rb_vl.geometries[0])
    cl = _as_single_linestring(cl_vl.geometries[0])
    env_geom = unary_union([g for g in env_vl.geometries if g is not None and not g.is_empty])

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
    env_buf = env_geom.buffer(5.0) if not env_geom.is_empty else None
    if env_buf is not None:
        shapely.prepare(env_buf)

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

        d_l, hit_l = _nearest_transect_dist(pt, tr_line, lb_tree, lb_segs, +1, nx, ny)
        d_r, hit_r = _nearest_transect_dist(pt, tr_line, rb_tree, rb_segs, -1, nx, ny)
        ext_w = d_l + d_r

        cl_idx = cl_tree.nearest(pt)
        cl_off = float(pt.distance(cl_segs[int(cl_idx)]))
        in_env = bool(env_buf.contains(pt)) if env_buf is not None else False

        wet_err = float("nan")
        if s2_tree is not None:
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
                "ext_w_m": ext_w,
                "d_l_m": d_l,
                "d_r_m": d_r,
                "orth_both": bool(hit_l and hit_r),
                "cl_offset_m": cl_off,
                "in_envelope": in_env,
                "wet_edge_m": wet_err,
            }
        )

    river_only = [r for r in station_records if r["lakeflag"] == 0]
    lake_only = [r for r in station_records if r["lakeflag"] > 0]

    # 50 km reach isolation
    reach_bins: Dict[int, List[Dict[str, Any]]] = {}
    for r in station_records:
        reach_bins.setdefault(r["reach_50km"], []).append(r)

    reach_rows: List[Dict[str, Any]] = []
    for rk in sorted(reach_bins.keys()):
        recs = reach_bins[rk]
        sw = np.array([x["sword_w_m"] for x in recs], dtype=float)
        ew = np.array([x["ext_w_m"] for x in recs], dtype=float)
        abs_e = np.abs(ew - sw)
        rel_e = np.where(sw > 0, (abs_e / sw) * 100.0, np.nan)
        wet = np.array([x["wet_edge_m"] for x in recs], dtype=float)
        cl_o = np.array([x["cl_offset_m"] for x in recs], dtype=float)
        gap_pct = 100.0 * (1.0 - float(np.mean([1.0 if x["in_envelope"] else 0.0 for x in recs])))
        lake_pct = 100.0 * float(np.mean([1.0 if x["lakeflag"] > 0 else 0.0 for x in recs]))
        reach_rows.append(
            {
                "river_id": rid,
                "reach_start_km": rk,
                "reach_end_km": rk + 50,
                "n_stations": len(recs),
                "lake_pct": round(lake_pct, 1),
                "sword_w_med_m": round(float(np.nanmedian(sw)), 1),
                "ext_w_med_m": round(float(np.nanmedian(ew)), 1),
                "w_abs_err_med_m": round(float(np.nanmedian(abs_e)), 1),
                "w_rel_err_med_pct": round(float(np.nanmedian(rel_e)), 1),
                "cl_offset_med_m": round(float(np.nanmedian(cl_o)), 1),
                "wet_edge_p50_m": round(float(np.nanmedian(wet)), 1),
                "wet_edge_p90_m": round(float(np.nanpercentile(wet, 90)), 1),
                "poly_gap_pct": round(gap_pct, 1),
            }
        )

    pure_reaches = [rr for rr in reach_rows if rr["lake_pct"] < 50.0] or reach_rows
    sorted_by_err = sorted(pure_reaches, key=lambda x: x["w_rel_err_med_pct"])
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
        "wet_lb_le50_pct": al.get("pct_within_50m"),
        "wet_rb_le50_pct": ar.get("pct_within_50m"),
        "river_only": _summarize_subset(river_only),
        "lake_only": _summarize_subset(lake_only),
        "all_reaches": _summarize_subset(station_records),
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
            f"[EVAL] {rid:12s} | simple={s['is_simple_lb'] and s['is_simple_rb']} cross={s['cross_intersections']} clr={s['min_clearance_m']:.1f}m | "
            f"wetP50={s['wet_lb_p50_m']}/{s['wet_rb_p50_m']}m | "
            f"SWORD(lake0 n={ro['n_valid']}): sw={ro['sword_w_p50_m']}m ext={ro['ext_w_p50_m']}m "
            f"absErr={ro['median_abs_err_m']}m ({ro['rel_pct_err_p50']}%) bias={ro['bias_m']}m clOff={ro['cl_offset_p50_m']}m",
            flush=True,
        )

    # Write flat summary CSV
    if summaries:
        sum_csv = out_dir / "global_v1_summary.csv"
        flat_rows = []
        for s in summaries:
            ro = s["river_only"]
            al = s["all_reaches"]
            flat_rows.append(
                {
                    "river_id": s["river_id"],
                    "continent": s["continent"],
                    "sword_km": s["sword_km"],
                    "wall_s": s["wall_s"],
                    "disk_mb": s["disk_mb"],
                    "area_km2": s["area_km2"],
                    "islands": s["islands"],
                    "lb_km": s["lb_km"],
                    "rb_km": s["rb_km"],
                    "is_simple_lb": s["is_simple_lb"],
                    "is_simple_rb": s["is_simple_rb"],
                    "cross_intersections": s["cross_intersections"],
                    "min_clearance_m": s["min_clearance_m"],
                    "tentacles_lb": s["tentacles_lb"],
                    "tentacles_rb": s["tentacles_rb"],
                    "wet_lb_p50_m": s["wet_lb_p50_m"],
                    "wet_lb_p90_m": s["wet_lb_p90_m"],
                    "wet_rb_p50_m": s["wet_rb_p50_m"],
                    "wet_rb_p90_m": s["wet_rb_p90_m"],
                    "river0_n": ro["n_valid"],
                    "river0_sword_w_p50_m": ro["sword_w_p50_m"],
                    "river0_ext_w_p50_m": ro["ext_w_p50_m"],
                    "river0_med_abs_err_m": ro["median_abs_err_m"],
                    "river0_bias_m": ro["bias_m"],
                    "river0_p90_abs_err_m": ro["p90_abs_err_m"],
                    "river0_rel_pct_err_p50": ro["rel_pct_err_p50"],
                    "river0_cl_offset_p50_m": ro["cl_offset_p50_m"],
                    "river0_poly_cov_pct": ro["poly_cov_pct"],
                    "all_n": al["n_valid"],
                    "all_med_abs_err_m": al["median_abs_err_m"],
                    "all_rel_pct_err_p50": al["rel_pct_err_p50"],
                    "worst_50km_stn": f"{s['worst_50km']['reach_start_km']}-{s['worst_50km']['reach_end_km']}km",
                    "worst_50km_rel_pct": s["worst_50km"]["w_rel_err_med_pct"],
                    "best_50km_stn": f"{s['best_50km']['reach_start_km']}-{s['best_50km']['reach_end_km']}km",
                    "best_50km_rel_pct": s["best_50km"]["w_rel_err_med_pct"],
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
