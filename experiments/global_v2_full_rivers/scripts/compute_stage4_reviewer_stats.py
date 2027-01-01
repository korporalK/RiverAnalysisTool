#!/usr/bin/env python3
"""Compute Stage 3/4 reviewer-requested Article 1 diagnostics (read-only).

Covers:
1. USGS Mississippi: T0, T1, T2, T4, T6 with paired bootstrap 95% CIs (10,000 resamples)
   and Wilcoxon signed-rank p-values (|err_Weff| vs |err_SWORD|) for both v1 and v2;
   station-by-station delta explaining v2 T4 Med AE & T0 RMSE changes; Brainerd check.
2. Runtime & Memory: cold-fetch vs cached-tile v1 breakdown, exact wall_s sum, v2 peak RSS.
3. Per-river A_max (max_island_area_m2), preserved island area (km2), all 10 v1 max_seg
   lengths (incl. yangtze, nile, amazon), and Ganga 57.5% gap + trimmed delta-loop audit.
"""

from __future__ import annotations

import csv
import glob
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pyproj
import yaml
from scipy.stats import wilcoxon
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon
from shapely.ops import transform as shp_transform, unary_union
from shapely.strtree import STRtree

REPO_ROOT = Path(__file__).resolve().parents[3]
V1_EXP = REPO_ROOT / "experiments" / "global_v1_full_rivers"
V2_EXP = REPO_ROOT / "experiments" / "global_v2_full_rivers"
V1_OUT = REPO_ROOT / "outputs" / "global_v1"
V2_OUT = REPO_ROOT / "outputs" / "global_v2"
OUT_JSON = V2_EXP / "analysis" / "global_v2_stage4_reviewer_stats.json"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from river_analysis.io import read_vector

CACHED_V1_RIVERS = {"mississippi", "brahmaputra", "nile"}


def _as_polys(geom: Any) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon) or hasattr(geom, "geoms"):
        return [g for g in geom.geoms if isinstance(g, Polygon) and not g.is_empty]
    return []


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


def _seg_stats(geoms: List[Any]) -> Tuple[float, int, int]:
    max_m = 0.0
    n1 = 0
    n5 = 0
    for g in geoms:
        for ln in _as_lines(g):
            arr = np.asarray(ln.coords, dtype=float)
            if len(arr) < 2:
                continue
            d = np.hypot(np.diff(arr[:, 0]), np.diff(arr[:, 1]))
            if d.size == 0:
                continue
            m = float(d.max())
            if m > max_m:
                max_m = m
            n1 += int((d > 1000.0).sum())
            n5 += int((d > 5000.0).sum())
    return round(max_m / 1000.0, 2), n1, n5


def _island_area_stats(geoms: List[Any]) -> Tuple[int, float, float, float]:
    polys = [p for g in geoms for p in _as_polys(g)]
    areas_ha = [Polygon(r).area / 1e4 for p in polys for r in p.interiors]
    if not areas_ha:
        return 0, 0.0, 0.0, 0.0
    a = np.asarray(areas_ha, dtype=float)
    return len(areas_ha), round(float(a.sum()) / 100.0, 3), round(float(a.min()), 2), round(float(np.median(a)), 2)


def _boot_ci_median_diff(a: np.ndarray, b: np.ndarray, n_boot: int = 10000, seed: int = 42) -> Tuple[float, float, float]:
    """Paired bootstrap 95% CI for median(a - b), plus point estimate."""
    rng = np.random.default_rng(seed)
    diff = a - b
    n = diff.size
    if n < 2:
        val = float(np.median(diff)) if n == 1 else float("nan")
        return val, val, val
    idx = rng.integers(0, n, size=(n_boot, n))
    boots = np.median(diff[idx], axis=1)
    return (
        round(float(np.median(diff)), 2),
        round(float(np.percentile(boots, 2.5)), 2),
        round(float(np.percentile(boots, 97.5)), 2),
    )


def _boot_ci_rmse_diff(obs: np.ndarray, pred_a: np.ndarray, pred_b: np.ndarray, n_boot: int = 10000, seed: int = 42) -> Tuple[float, float, float]:
    """Paired bootstrap 95% CI for RMSE(a) - RMSE(b)."""
    rng = np.random.default_rng(seed)
    ea2 = (pred_a - obs) ** 2
    eb2 = (pred_b - obs) ** 2
    n = obs.size
    pt = float(np.sqrt(ea2.mean()) - np.sqrt(eb2.mean()))
    if n < 2:
        return round(pt, 2), round(pt, 2), round(pt, 2)
    idx = rng.integers(0, n, size=(n_boot, n))
    boots = np.sqrt(ea2[idx].mean(axis=1)) - np.sqrt(eb2[idx].mean(axis=1))
    return round(pt, 2), round(float(np.percentile(boots, 2.5)), 2), round(float(np.percentile(boots, 97.5)), 2)


def _usgs_block() -> Dict[str, Any]:
    raw_usgs = json.loads((V2_EXP / "analysis" / "global_v2_usgs_mississippi.json").read_text(encoding="utf-8"))
    stns = raw_usgs["stations"]

    def _get(pred_filter, obs_k: str, pred_k: str, sw_k: str = "sword_w_m"):
        rows = [
            r for r in stns
            if r[obs_k] is not None and r[pred_k] is not None and r[sw_k] is not None and pred_filter(r)
        ]
        obs = np.array([r[obs_k] for r in rows], dtype=float)
        pred = np.array([r[pred_k] for r in rows], dtype=float)
        sw = np.array([r[sw_k] for r in rows], dtype=float)
        return obs, pred, sw, rows

    def _stats(obs, pred, sw):
        n = obs.size
        err_p = np.abs(pred - obs)
        err_s = np.abs(sw - obs)
        diff_med, diff_lo, diff_hi = _boot_ci_median_diff(err_p, err_s)
        rmse_d, rmse_lo, rmse_hi = _boot_ci_rmse_diff(obs, pred, sw)
        try:
            w_res = wilcoxon(err_p, err_s, zero_method="wilcox")
            w_stat, w_p = round(float(w_res.statistic), 1), round(float(w_res.pvalue), 4)
        except Exception:
            w_stat, w_p = None, None
        rmse_p = float(np.sqrt(np.mean((pred - obs) ** 2)))
        med_ae_p = float(np.median(err_p))
        med_ape_p = float(np.median(err_p / obs * 100.0))
        ss_tot = float(np.sum((obs - obs.mean()) ** 2))
        nse_p = 1.0 - float(np.sum((pred - obs) ** 2)) / ss_tot if ss_tot > 0 else float("nan")
        r_p = float(np.corrcoef(obs, pred)[0, 1]) if n > 1 else float("nan")
        return {
            "n": int(n),
            "rmse_m": round(rmse_p, 1),
            "med_ae_m": round(med_ae_p, 1),
            "med_ape_pct": round(med_ape_p, 1),
            "r": round(r_p, 3),
            "nse_1to1": round(nse_p, 3),
            "med_abs_err_diff_vs_sword_m": diff_med,
            "med_abs_err_diff_ci95_m": [diff_lo, diff_hi],
            "rmse_diff_vs_sword_m": rmse_d,
            "rmse_diff_ci95_m": [rmse_lo, rmse_hi],
            "wilcoxon_stat": w_stat,
            "wilcoxon_p": w_p,
        }

    f_t0 = lambda r: True
    f_t1 = lambda r: r["lakeflag"] == 0
    f_t2 = lambda r: r["lakeflag"] == 0 and r["id"] != "USGS-05587498"
    f_t4 = lambda r: f_t2(r) and r["median_offset_m"] is not None and abs(r["median_offset_m"]) <= 1000.0
    f_t6 = lambda r: f_t4(r) and r["dist_cl_m"] <= 500.0 and (r["s22_w_med"] or 0.0) >= 150.0

    tiers_out: Dict[str, Any] = {}
    for tname, flt in [("T0", f_t0), ("T1", f_t1), ("T2", f_t2), ("T4", f_t4), ("T6", f_t6)]:
        obs1, p1, sw1, _ = _get(flt, "s22_w_med", "v1_effective_w_m")
        obs2, p2, sw2, rows2 = _get(flt, "s22_w_med", "v2_effective_w_m")
        obs_s, ps, sw_s, _ = _get(flt, "s22_w_med", "sword_w_m")
        tiers_out[tname] = {
            "v1_eff": _stats(obs1, p1, sw1),
            "v2_eff": _stats(obs2, p2, sw2),
            "sword": {
                "n": int(obs_s.size),
                "rmse_m": round(float(np.sqrt(np.mean((ps - obs_s) ** 2))), 1),
                "med_ae_m": round(float(np.median(np.abs(ps - obs_s))), 1),
                "med_ape_pct": round(float(np.median(np.abs(ps - obs_s) / obs_s * 100.0)), 1),
                "nse_1to1": round(1.0 - float(np.sum((ps - obs_s) ** 2)) / float(np.sum((obs_s - obs_s.mean()) ** 2)), 3),
            },
        }
        if tname == "T4":
            # Station-level v1 vs v2 delta for diagnosing Med AE 30.2 -> 51.8 m
            deltas = []
            for r in rows2:
                e1 = abs(r["v1_effective_w_m"] - r["s22_w_med"])
                e2 = abs(r["v2_effective_w_m"] - r["s22_w_med"])
                deltas.append({
                    "id": r["id"],
                    "name": r["name"],
                    "usgs_22s_m": round(r["s22_w_med"], 1),
                    "v1_eff_m": round(r["v1_effective_w_m"], 1),
                    "v2_eff_m": round(r["v2_effective_w_m"], 1),
                    "v1_abs_err_m": round(e1, 1),
                    "v2_abs_err_m": round(e2, 1),
                    "delta_abs_err_m": round(e2 - e1, 1),
                })
            deltas.sort(key=lambda x: -abs(x["delta_abs_err_m"]))
            tiers_out["T4_station_deltas"] = deltas

    # Brainerd check (2022s vs 2020-24s)
    br = [r for r in stns if r["id"] == "USGS-05242300"][0]
    br_info = {
        "v1_eff_m": br["v1_effective_w_m"],
        "v2_eff_m": br["v2_effective_w_m"],
        "s22_w_med_m": br["s22_w_med"],
        "s20_24_w_med_m": br["s20_24_w_med"],
        "v1_pct_err_vs_2022s": round((br["v1_effective_w_m"] - br["s22_w_med"]) / br["s22_w_med"] * 100.0, 1),
        "v1_pct_err_vs_2020_24s": round((br["v1_effective_w_m"] - br["s20_24_w_med"]) / br["s20_24_w_med"] * 100.0, 1),
        "v2_pct_err_vs_2022s": round((br["v2_effective_w_m"] - br["s22_w_med"]) / br["s22_w_med"] * 100.0, 1),
    }

    # Biggest T0 v2 vs v1 shifts
    t0_deltas = []
    for r in stns:
        if r["s22_w_med"] is None or r["v1_effective_w_m"] is None or r["v2_effective_w_m"] is None:
            continue
        e1 = r["v1_effective_w_m"] - r["s22_w_med"]
        e2 = r["v2_effective_w_m"] - r["s22_w_med"]
        t0_deltas.append({
            "id": r["id"],
            "name": r["name"],
            "lakeflag": r["lakeflag"],
            "usgs_22s_m": round(r["s22_w_med"], 1),
            "v1_eff_m": round(r["v1_effective_w_m"], 1),
            "v2_eff_m": round(r["v2_effective_w_m"], 1),
            "v1_err_m": round(e1, 1),
            "v2_err_m": round(e2, 1),
            "v2_minus_v1_m": round(r["v2_effective_w_m"] - r["v1_effective_w_m"], 1),
        })
    t0_deltas.sort(key=lambda x: -abs(x["v2_minus_v1_m"]))

    return {
        "tiers": tiers_out,
        "brainerd_reconciliation": br_info,
        "t0_top_v2_vs_v1_shifts": t0_deltas[:6],
    }


def _runtime_and_geometry_block() -> Dict[str, Any]:
    v1_rows: Dict[str, Dict[str, Any]] = {}
    with open(V1_EXP / "analysis" / "global_v1_summary.csv", "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            v1_rows[r["river_id"]] = r

    prog = json.loads((V2_OUT / "PROGRESS.json").read_text(encoding="utf-8"))
    v2_prog = {r["river_id"]: r for r in prog["rivers"]}

    total_v1_s = sum(float(r["wall_s"]) for r in v1_rows.values())
    cold_v1_s = sum(float(r["wall_s"]) for k, r in v1_rows.items() if k not in CACHED_V1_RIVERS)
    cached_v1_s = sum(float(r["wall_s"]) for k, r in v1_rows.items() if k in CACHED_V1_RIVERS)

    per_river: List[Dict[str, Any]] = []
    for rid in [r["river_id"] for r in prog["rivers"]]:
        cfg = yaml.safe_load((V2_EXP / "configs" / f"{rid}.yaml").read_text(encoding="utf-8"))
        amax_vals = [float(reg["max_island_area_m2"]) / 1e6 for reg in cfg["geomorphic_regimes"]]

        # v1 geometry (all 10 rivers!)
        p1 = V1_OUT / rid / "2022" / f"{rid}_2022_v1.gpkg"
        lb1 = read_vector(str(p1), layer="Annual_Left_Banks")
        rb1 = read_vector(str(p1), layer="Annual_Right_Banks")
        pg1 = read_vector(str(p1), layer="Annual_River_Polygons")
        lb1_max, _, lb1_5k = _seg_stats(lb1.geometries)
        rb1_max, _, rb1_5k = _seg_stats(rb1.geometries)
        h1_cnt, h1_km2, h1_min, h1_med = _island_area_stats(pg1.geometries)

        v1_w_s = float(v1_rows[rid]["wall_s"])
        v1_mode = "cached_reassembly" if rid in CACHED_V1_RIVERS else "cold_fetch"

        item: Dict[str, Any] = {
            "river_id": rid,
            "v1_fetch_mode": v1_mode,
            "v1_wall_s": round(v1_w_s, 2),
            "v1_wall_min": round(v1_w_s / 60.0, 1),
            "a_max_km2_min": round(min(amax_vals), 3),
            "a_max_km2_max": round(max(amax_vals), 3),
            "v1_max_seg_lb_km": lb1_max,
            "v1_max_seg_rb_km": rb1_max,
            "v1_n_seg_gt5km": lb1_5k + rb1_5k,
            "v1_islands_n": h1_cnt,
            "v1_island_area_km2": h1_km2,
            "v1_island_min_ha": h1_min,
            "v1_island_med_ha": h1_med,
            "v2_status": v2_prog[rid]["status"],
        }

        p2 = V2_OUT / rid / "2022" / f"{rid}_2022_v2.gpkg"
        if v2_prog[rid]["status"] == "ok" and p2.exists():
            pg2 = read_vector(str(p2), layer="Annual_River_Polygons")
            h2_cnt, h2_km2, h2_min, h2_med = _island_area_stats(pg2.geometries)
            v2_w_s = float(v2_prog[rid]["wall_seconds"])
            item.update({
                "v2_res_m": v2_prog[rid]["target_resolution_m"],
                "v2_wall_s": round(v2_w_s, 2),
                "v2_wall_min": round(v2_w_s / 60.0, 1),
                "speedup_x": round(v1_w_s / v2_w_s, 2) if v2_w_s > 0 else None,
                "v2_peak_rss_gb": round(float(v2_prog[rid]["peak_rss_mb"]) / 1024.0, 2),
                "v2_islands_n": h2_cnt,
                "v2_island_area_km2": h2_km2,
                "v2_island_area_pct_of_v1": round(h2_km2 / h1_km2 * 100.0, 1) if h1_km2 > 0 else None,
                "v2_island_min_ha": h2_min,
                "v2_island_med_ha": h2_med,
            })
        per_river.append(item)

    return {
        "v1_wall_total_s": round(total_v1_s, 2),
        "v1_wall_total_min": round(total_v1_s / 60.0, 1),
        "v1_wall_total_h": round(total_v1_s / 3600.0, 2),
        "v1_cold_fetch_7rivers_min": round(cold_v1_s / 60.0, 1),
        "v1_cached_3rivers_min": round(cached_v1_s / 60.0, 1),
        "per_river": per_river,
    }


def _ganga_gap_audit() -> Dict[str, Any]:
    """Diagnose Ganga v2 57.5% coverage gaps & locate the 1,368.5 km2 trimmed deltaic loop."""
    p2 = V2_OUT / "ganga" / "2022" / "ganga_2022_v2.gpkg"
    env_u = read_vector(str(p2), layer="Step5_Unpruned_Channel_Envelope")
    env_p = read_vector(str(p2), layer="Step5_Pruned_Channel_Envelope")
    crs = str(env_p.crs)
    u_geom = unary_union([g for g in env_u.geometries if g is not None and not g.is_empty])
    p_geom = unary_union([g for g in env_p.geometries if g is not None and not g.is_empty])

    # Difference: trimmed outer delta/off-stem loop
    diff = u_geom.difference(p_geom)
    diff_polys = sorted(_as_polys(diff), key=lambda x: -x.area)
    tf_inv = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
    top_trimmed = []
    for pg in diff_polys[:5]:
        cx, cy = tf_inv(pg.centroid.x, pg.centroid.y)
        b = pg.bounds
        minx, miny = tf_inv(b[0], b[1])
        maxx, maxy = tf_inv(b[2], b[3])
        top_trimmed.append({
            "area_km2": round(pg.area / 1e6, 2),
            "centroid_lon_lat": [round(cx, 3), round(cy, 3)],
            "bbox_wgs84": [round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3)],
        })

    # Per-station coverage comparison on 500 m Ganga stations
    stn_geo = json.loads((V1_EXP / "polylines" / "ganga_stations_500m.geojson").read_text(encoding="utf-8"))
    tf = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    p_filled = unary_union([Polygon(x.exterior) for x in _as_polys(p_geom)])
    u_filled = unary_union([Polygon(x.exterior) for x in _as_polys(u_geom)])

    v1_pg = read_vector(str(V1_OUT / "ganga" / "2022" / "ganga_2022_v1.gpkg"), layer="Annual_River_Polygons")
    v1_crs = str(v1_pg.crs)
    v1_g = unary_union([Polygon(x.exterior) for g in v1_pg.geometries for x in _as_polys(g)])
    tf_v1 = pyproj.Transformer.from_crs("EPSG:4326", v1_crs, always_xy=True).transform

    bins: Dict[str, Dict[str, int]] = {}
    for feat in stn_geo.get("features", []):
        props = feat.get("properties") or {}
        lon, lat = map(float, feat["geometry"]["coordinates"][:2])
        skm = float(props.get("station_km") if props.get("station_km") is not None else float(props.get("station_m", 0.0)) / 1000.0)
        b_lo = int(skm // 500) * 500
        b_lbl = f"{b_lo}-{b_lo+500}km"
        b = bins.setdefault(b_lbl, {"n": 0, "v1_cov": 0, "v2_unpruned_cov": 0, "v2_pruned_cov": 0})
        b["n"] += 1
        pt2 = Point(*tf(lon, lat))
        pt1 = Point(*tf_v1(lon, lat))
        if v1_g.covers(pt1):
            b["v1_cov"] += 1
        if u_filled.covers(pt2):
            b["v2_unpruned_cov"] += 1
        if p_filled.covers(pt2):
            b["v2_pruned_cov"] += 1

    # Check Ganga v2 tile stats for cloud/missing voids & MNDWI thresholds
    stats_files = sorted(glob.glob(str(V2_OUT / "ganga" / "2022" / "tiles" / "*_2022_nogee_stats.json")))
    miss_pcts = []
    n_high_miss = 0
    for sf in stats_files:
        d = json.loads(Path(sf).read_text(encoding="utf-8"))
        mp = float(d.get("missing_pct") or 0.0)
        miss_pcts.append(mp)
        if mp >= 5.0:
            n_high_miss += 1

    return {
        "step5_unpruned_km2": round(u_geom.area / 1e6, 2),
        "step5_pruned_km2": round(p_geom.area / 1e6, 2),
        "trimmed_total_km2": round(diff.area / 1e6, 2),
        "top_trimmed_regions": top_trimmed,
        "coverage_by_500km_bin": bins,
        "n_stats_tiles": len(stats_files),
        "tiles_missing_ge5pct": n_high_miss,
        "max_tile_missing_pct": round(max(miss_pcts), 2) if miss_pcts else None,
        "med_tile_missing_pct": round(float(np.median(miss_pcts)), 2) if miss_pcts else None,
    }


def main() -> int:
    print("[1/3] Computing USGS Mississippi T0/T1/T2/T4/T6 bootstrap & Wilcoxon...", flush=True)
    usgs = _usgs_block()
    print("[2/3] Computing runtime, A_max, island area & all 10 v1 max_seg...", flush=True)
    rt_geom = _runtime_and_geometry_block()
    print("[3/3] Auditing Ganga v2 57.5% gap & trimmed deltaic loop...", flush=True)
    ganga = _ganga_gap_audit()

    out = {"usgs_mississippi": usgs, "runtime_and_geometry": rt_geom, "ganga_gap_audit": ganga}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"[DONE] Wrote {OUT_JSON}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
