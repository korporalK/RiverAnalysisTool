# -*- coding: utf-8 -*-
"""
scripts/maintenance/run_v1_before_after_benchmarks.py
=====================================================
Reproducible Two-Phase Scientific Benchmark & Proof Harness for Version 1.

Phases:
  --phase before   Run on unmodified baseline (70b18a1) and save raw baseline JSON + CSVs.
  --phase after    Run on updated Version 1 codebase, optionally with --compare to generate
                   Before-vs-After CSVs, regenerated Ghaghra benchmark_model_comparison.csv,
                   data_scaling_curves.csv, and 300-DPI audit comparison PNG figures.
  --phase compare  Rebuild comparison CSVs and 300-DPI figures from existing Before/After JSONs.

Zero ArcPy. Read-only access to local datasets; all temporary outputs live in TemporaryDirectory.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import inspect
import json
import math
import os
import shutil
import sys
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyproj
import shapely
from osgeo import gdal, ogr
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box
from shapely.ops import nearest_points, transform as shp_transform, unary_union

REPO_ROOT = Path(__file__).resolve().parents[3]
MAIN_REPO_FALLBACK = Path(r"C:\Attic\Projects\Spatial\RiverAnalysisTool")
BENCH_DIR = REPO_ROOT / "docs" / "benchmarks"
FIG_DIR = REPO_ROOT / "docs" / "figures" / "audit"
GHAGHRA_GDB_DEFAULT = Path(r"C:\Users\aadil\Documents\ArcGIS\Projects\Banklines\Banklines.gdb")

BEFORE_JSON = BENCH_DIR / "v1_before_baseline.json"
AFTER_JSON = BENCH_DIR / "v1_after_results.json"

ogr.DontUseExceptions()

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9.0,
        "axes.titlesize": 10.2,
        "axes.titleweight": "bold",
        "axes.labelsize": 9.0,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.facecolor": "white",
        "axes.facecolor": "#f8fafc",
        "axes.grid": True,
        "grid.alpha": 0.28,
        "grid.linestyle": "--",
        "savefig.dpi": 300,
    }
)


def _resolve_data_path(rel_path: str) -> Path:
    """Resolve read-only dataset path in current worktree or primary repo fallback."""
    cand = REPO_ROOT / rel_path
    if cand.exists():
        if cand.is_dir():
            if any(cand.iterdir()):
                return cand
        else:
            return cand
    fb = MAIN_REPO_FALLBACK / rel_path
    if fb.exists():
        return fb
    return cand


def _filter_kwargs(fn: Any, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    sig = inspect.signature(fn)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return kwargs
    return {k: v for k, v in kwargs.items() if k in sig.parameters}


def _iter_polys(geom: Any) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type == "MultiPolygon":
        return list(geom.geoms)
    if geom.geom_type == "GeometryCollection":
        out: List[Polygon] = []
        for g in geom.geoms:
            out.extend(_iter_polys(g))
        return out
    return []


def _iter_lines(geom: Any) -> List[LineString]:
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "LineString":
        return [geom]
    if geom.geom_type == "MultiLineString":
        return list(geom.geoms)
    if geom.geom_type == "GeometryCollection":
        out: List[LineString] = []
        for g in geom.geoms:
            out.extend(_iter_lines(g))
        return out
    return []


def _link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _true_utm_area_and_length_from_geom(
    geom: Any, src_epsg: int, target_utm_epsg: int
) -> Tuple[float, float]:
    """Computes true metric area (km2) and exterior/line length (km) in target UTM."""
    if geom is None or geom.is_empty:
        return 0.0, 0.0
    if src_epsg != target_utm_epsg:
        tf = pyproj.Transformer.from_crs(
            f"EPSG:{src_epsg}", f"EPSG:{target_utm_epsg}", always_xy=True
        ).transform
        g_utm = shp_transform(tf, geom)
    else:
        g_utm = geom
    if g_utm.geom_type in ("Polygon", "MultiPolygon"):
        return float(g_utm.area) / 1e6, float(g_utm.length) / 1000.0
    return 0.0, float(g_utm.length) / 1000.0


def _wet_edge_offsets_utm(
    bank_line: LineString,
    step2_polys: Sequence[Polygon],
    src_epsg: int,
    target_utm_epsg: int,
    sample_step_m: float = 100.0,
) -> Dict[str, float]:
    """Measures true-UTM wet-edge offset quantiles (P50, P90, Max, % <= 50 m)."""
    if bank_line is None or bank_line.is_empty or not step2_polys:
        return {"p50_m": float("nan"), "p90_m": float("nan"), "max_m": float("nan"), "pct_le_50m": 0.0}

    if src_epsg != target_utm_epsg:
        tf = pyproj.Transformer.from_crs(
            f"EPSG:{src_epsg}", f"EPSG:{target_utm_epsg}", always_xy=True
        ).transform
        b_utm = shp_transform(tf, bank_line)
        water_utm = unary_union([shp_transform(tf, p) for p in step2_polys])
    else:
        b_utm = bank_line
        water_utm = unary_union(list(step2_polys))

    if b_utm.length <= 0 or water_utm.is_empty:
        return {"p50_m": float("nan"), "p90_m": float("nan"), "max_m": float("nan"), "pct_le_50m": 0.0}

    water_bnd = water_utm.boundary
    n_pts = max(20, int(math.ceil(b_utm.length / sample_step_m)))
    dists = np.array(
        [b_utm.interpolate(f, normalized=True).distance(water_bnd) for f in np.linspace(0.0, 1.0, n_pts)],
        dtype=np.float64,
    )
    return {
        "p50_m": round(float(np.percentile(dists, 50)), 2),
        "p90_m": round(float(np.percentile(dists, 90)), 2),
        "max_m": round(float(np.max(dists)), 2),
        "pct_le_50m": round(float(np.mean(dists <= 50.0) * 100.0), 2),
    }


def _read_layer_geoms_and_epsg(path: str, layer_name: str) -> Tuple[List[Any], List[Dict[str, Any]], int]:
    from river_analysis.io import read_vector

    vl = read_vector(path, layer=layer_name)
    epsg = vl.epsg or 3857
    return vl.geometries, vl.records, int(epsg)


def _build_tile_sub_config(cfg: Any, guide_full_3857: LineString, tile_tif: Path) -> Tuple[Any, LineString, int]:
    """Clips guide polyline to tile extent and maps tile station range into a cloned RiverConfig."""
    from river_analysis.crs import DynamicUTMTransformer
    from river_analysis.extraction import _ensure_single_linestring

    ds = gdal.Open(str(tile_tif))
    gt = ds.GetGeoTransform()
    w, h = ds.RasterXSize, ds.RasterYSize
    proj_wkt = ds.GetProjection()
    ds = None

    tile_box_native = box(gt[0], gt[3] + h * gt[5], gt[0] + w * gt[1], gt[3])
    tf_to_3857 = pyproj.Transformer.from_crs(proj_wkt, "EPSG:3857", always_xy=True).transform
    tf_to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
    tile_box_3857 = shp_transform(tf_to_3857, tile_box_native).buffer(2500.0)

    g_sub = _ensure_single_linestring(guide_full_3857.intersection(tile_box_3857))
    if g_sub.is_empty or g_sub.length < 1000.0:
        g_sub = guide_full_3857

    # Compute ground station offset and UTM length of g_sub
    total_wm_km = max(0.001, guide_full_3857.length / 1000.0)
    scale_full = float(cfg.datum.reference_ground_length_km) / total_wm_km
    s0_wm = float(guide_full_3857.project(Point(g_sub.coords[0])))
    s1_wm = float(guide_full_3857.project(Point(g_sub.coords[-1])))
    s_start_km = min(s0_wm, s1_wm) / 1000.0 * scale_full

    utm_tf = DynamicUTMTransformer("EPSG:3857")
    g_sub_wgs = shp_transform(tf_to_4326, g_sub)
    mid = g_sub_wgs.interpolate(0.5, normalized=True)
    _, tile_utm_epsg = DynamicUTMTransformer.get_zone_and_epsg(mid.x, mid.y)
    sub_utm_km = utm_tf.compute_polyline_utm_length_m(list(g_sub.coords)) / 1000.0

    shifted_regimes = [
        dataclasses.replace(
            r,
            station_start_km=float(r.station_start_km) - s_start_km,
            station_end_km=float(r.station_end_km) - s_start_km,
        )
        for r in cfg.geomorphic_regimes
    ]
    new_datum = dataclasses.replace(
        cfg.datum,
        reference_ground_length_km=round(max(1.0, sub_utm_km), 2),
    )
    cfg_sub = dataclasses.replace(cfg, datum=new_datum, geomorphic_regimes=shifted_regimes)
    return cfg_sub, g_sub, int(tile_utm_epsg)


# ---------------------------------------------------------------------------
# PART 1: EXTRACTION & INGESTION BENCHMARKS
# ---------------------------------------------------------------------------
def run_part1_benchmarks() -> Dict[str, Any]:
    from river_analysis import _polygon_engine as pe
    from river_analysis.config import load_river_config
    from river_analysis.extraction import (
        TF_4326_TO_3857,
        _ensure_single_linestring,
        extract_banklines,
        run_9step_corridor_pure_python,
    )
    from river_analysis.io import read_vector
    from river_analysis._terrain import detect_valley_confinement, build_topographic_barrier_polygon

    results: Dict[str, Any] = {"tiles": {}, "unit_probes": {}}

    tile_specs = [
        {
            "key": "brahmaputra_tile06",
            "label": "Brahmaputra Tile 06 (Majuli Braidplain, 26.8N)",
            "config_rel": "rivers/brahmaputra_jamuna/config.yaml",
            "tile_rel": "data_nogee/brahmaputra_jamuna/2022/tiles/tile_06_stn0220_0270_2022_nogee_masks.tif",
            "dem_rel": "DEM_Cache/brahmaputra_dem_mosaic.vrt",
            "run_dem_comparison": False,
            "run_trim_test": False,
        },
        {
            "key": "yangtze_tile01",
            "label": "Yangtze Tile 01 (Three Gorges Exit, 30.7N)",
            "config_rel": "rivers/yangtze/config.yaml",
            "tile_rel": "data_nogee/yangtze/2022/tiles/tile_01_stn0000_0060_2022_nogee_masks.tif",
            "dem_rel": "DEM_Cache/yangtze_dem_mosaic.vrt",
            "run_dem_comparison": True,
            "run_trim_test": False,
        },
        {
            "key": "ucayali_tile12",
            "label": "Ucayali Tile 12 (Amazon Meander Belt, 6.5S)",
            "config_rel": "rivers/ucayali/config.yaml",
            "tile_rel": "data_nogee/ucayali/2022/tiles/tile_12_stn0594_0654_2022_nogee_masks.tif",
            "dem_rel": "DEM_Cache/ucayali_dem_mosaic.vrt",
            "run_dem_comparison": False,
            "run_trim_test": True,
        },
    ]

    for spec in tile_specs:
        cfg_path = _resolve_data_path(spec["config_rel"])
        tile_path = _resolve_data_path(spec["tile_rel"])
        dem_path = _resolve_data_path(spec["dem_rel"])
        if not tile_path.exists():
            print(f"[Part 1] Skipping missing tile: {tile_path}", flush=True)
            continue

        print(f"[Part 1] Running 9-step benchmark on {spec['key']} ({tile_path.name})...", flush=True)
        cfg = load_river_config(str(cfg_path))
        cl_path = _resolve_data_path(cfg.datum.centerline_geojson)
        vl = read_vector(str(cl_path), target_crs="EPSG:4326")
        guide_wgs = _ensure_single_linestring(unary_union([g for g in vl.geometries if g is not None]))
        guide_3857 = shp_transform(TF_4326_TO_3857, guide_wgs)

        cfg_sub, g_sub, tile_utm_epsg = _build_tile_sub_config(cfg, guide_3857, tile_path)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tdir = Path(tmp) / "tiles"
            tdir.mkdir(parents=True, exist_ok=True)
            _link_or_copy(tile_path, tdir / tile_path.name)

            out_gpkg = str(Path(tmp) / f"{spec['key']}.gpkg")
            kw = _filter_kwargs(
                run_9step_corridor_pure_python,
                {
                    "cfg": cfg_sub,
                    "guide_3857": g_sub,
                    "year": 2022,
                    "source_tag": "NOGEE",
                    "tiles_dir": str(tdir),
                    "out_path": out_gpkg,
                    "dem_path": str(dem_path) if dem_path.exists() else None,
                    "use_dem_barrier": False,
                    "write_intermediate_layers": True,
                },
            )
            rep = run_9step_corridor_pure_python(**kw)

            # Inspect output layer CRS & step-by-step geometries
            s1_geoms, _, s1_epsg = _read_layer_geoms_and_epsg(out_gpkg, "Step1_Raw_Water_Polygons")
            s2_geoms, _, s2_epsg = _read_layer_geoms_and_epsg(out_gpkg, "Step2_Reach_Span_Filtered")
            s5_geoms, s5_recs, s5_epsg = _read_layer_geoms_and_epsg(out_gpkg, "Step5_Pruned_Channel_Envelope")

            poly_rep = rep["polygon"]
            lb_rep = rep["left_bank"]
            rb_rep = rep["right_bank"]
            cl_rep = rep["centerline"]
            mc_raw = rep.get("metric_crs")
            if mc_raw and ":" in str(mc_raw):
                work_epsg = int(str(mc_raw).split(":")[-1])
            else:
                work_epsg = int(rep.get("work_epsg") or s5_epsg or 3857)

            # Reported planar area/length vs true UTM area/length
            reported_area_km2 = float(rep["area_utm_km2"]) if "area_utm_km2" in rep else float(poly_rep.area) / 1e6
            true_area_km2, _ = _true_utm_area_and_length_from_geom(poly_rep, work_epsg, tile_utm_epsg)
            area_bias_pct = ((reported_area_km2 - true_area_km2) / max(1e-6, true_area_km2)) * 100.0

            reported_cl_km = float(cl_rep.length) / 1000.0
            _, true_cl_km = _true_utm_area_and_length_from_geom(cl_rep, work_epsg, tile_utm_epsg)
            len_bias_pct = ((reported_cl_km - true_cl_km) / max(1e-6, true_cl_km)) * 100.0

            s1_true_km2 = sum(_true_utm_area_and_length_from_geom(g, s1_epsg, tile_utm_epsg)[0] for g in s1_geoms)
            s2_true_km2 = sum(_true_utm_area_and_length_from_geom(g, s2_epsg, tile_utm_epsg)[0] for g in s2_geoms)

            # Preserved islands (interiors in final polygon)
            n_islands = 0
            island_area_km2 = 0.0
            for pg in _iter_polys(poly_rep):
                for ring in pg.interiors:
                    n_islands += 1
                    ring_poly = Polygon(ring)
                    island_area_km2 += _true_utm_area_and_length_from_geom(ring_poly, work_epsg, tile_utm_epsg)[0]

            # Wet-edge alignment in true UTM against Step 2 polygons
            s2_polys = []
            for g in s2_geoms:
                s2_polys.extend(_iter_polys(g))
            if s2_epsg != work_epsg:
                tf_s2_w = pyproj.Transformer.from_crs(
                    f"EPSG:{s2_epsg}", f"EPSG:{work_epsg}", always_xy=True
                ).transform
                s2_polys_in_work = [shp_transform(tf_s2_w, p) for p in s2_polys]
            else:
                s2_polys_in_work = s2_polys

            wet_l = _wet_edge_offsets_utm(lb_rep, s2_polys_in_work, work_epsg, tile_utm_epsg)
            wet_r = _wet_edge_offsets_utm(rb_rep, s2_polys_in_work, work_epsg, tile_utm_epsg)

            tile_rec: Dict[str, Any] = {
                "label": spec["label"],
                "utm_epsg": tile_utm_epsg,
                "work_epsg": work_epsg,
                "elapsed_s": float(rep["elapsed_seconds"]),
                "step1_area_utm_km2": round(s1_true_km2, 2),
                "step2_area_utm_km2": round(s2_true_km2, 2),
                "step5_area_utm_km2": round(true_area_km2, 2),
                "reported_area_km2": round(reported_area_km2, 2),
                "area_crs_bias_pct": round(area_bias_pct, 2),
                "reported_cl_km": round(reported_cl_km, 2),
                "true_cl_utm_km": round(true_cl_km, 2),
                "length_crs_bias_pct": round(len_bias_pct, 2),
                "preserved_island_count": int(n_islands),
                "preserved_island_area_utm_km2": round(island_area_km2, 2),
                "lb_utm_len_km": float(rep["qa_left"]["utm_len_km"]),
                "rb_utm_len_km": float(rep["qa_right"]["utm_len_km"]),
                "wet_lb_p50_m": wet_l["p50_m"],
                "wet_lb_p90_m": wet_l["p90_m"],
                "wet_lb_max_m": wet_l["max_m"],
                "wet_rb_p50_m": wet_r["p50_m"],
                "wet_rb_p90_m": wet_r["p90_m"],
                "wet_rb_max_m": wet_r["max_m"],
                "wet_pct_le_50m": round(0.5 * (wet_l["pct_le_50m"] + wet_r["pct_le_50m"]), 2),
                "min_clearance_m": float(rep["min_clearance_m"]),
                "cross_bank_intersections": int(rep["cross_bank_intersections"]),
            }

            if spec["run_dem_comparison"] and dem_path.exists():
                out_dem_gpkg = str(Path(tmp) / f"{spec['key']}_dem.gpkg")
                dem_sig = inspect.signature(build_topographic_barrier_polygon)
                has_hand = "relief_mode" in dem_sig.parameters
                kw_dem = _filter_kwargs(
                    run_9step_corridor_pure_python,
                    {
                        "cfg": cfg_sub,
                        "guide_3857": g_sub,
                        "year": 2022,
                        "source_tag": "NOGEE_DEM",
                        "tiles_dir": str(tdir),
                        "out_path": out_dem_gpkg,
                        "dem_path": str(dem_path),
                        "use_dem_barrier": True,
                        "relief_mode": "hand",
                        "write_intermediate_layers": True,
                    },
                )
                rep_dem = run_9step_corridor_pure_python(**kw_dem)
                dem_work_epsg = int(rep_dem.get("work_epsg") or work_epsg)
                dem_poly_area_utm, _ = _true_utm_area_and_length_from_geom(
                    rep_dem["polygon"], dem_work_epsg, tile_utm_epsg
                )
                # Direct terrain relief check
                g_for_dem = g_sub
                if dem_work_epsg != 3857:
                    tf_d = pyproj.Transformer.from_crs(
                        "EPSG:3857", f"EPSG:{dem_work_epsg}", always_xy=True
                    ).transform
                    g_for_dem = shp_transform(tf_d, g_sub)
                b_kw = _filter_kwargs(
                    build_topographic_barrier_polygon,
                    {
                        "guide_line": g_for_dem,
                        "dem_path": str(dem_path),
                        "proj_crs": f"EPSG:{dem_work_epsg}",
                        "barrier_relief_m": 30.0,
                        "relief_mode": "hand",
                    },
                )
                b_poly = build_topographic_barrier_polygon(**b_kw)
                b_area_utm, _ = _true_utm_area_and_length_from_geom(b_poly, dem_work_epsg, tile_utm_epsg)
                conf_info = detect_valley_confinement(
                    g_for_dem, str(dem_path), proj_crs=f"EPSG:{dem_work_epsg}"
                )
                tile_rec.update(
                    {
                        "dem_relief_mode": "hand" if has_hand else "euclidean_ckdtree",
                        "dem_regime": str(conf_info.get("regime", "")),
                        "dem_mean_relief_m": float(conf_info.get("mean_relief_m", 0.0)),
                        "dem_barrier_area_utm_km2": round(b_area_utm, 2),
                        "dem_step5_area_utm_km2": round(dem_poly_area_utm, 2),
                        "dem_lb_utm_len_km": float(rep_dem["qa_left"]["utm_len_km"]),
                        "dem_rb_utm_len_km": float(rep_dem["qa_right"]["utm_len_km"]),
                        "dem_elapsed_s": float(rep_dem["elapsed_seconds"]),
                    }
                )

            if spec["run_trim_test"]:
                # Test whether trim_km actually trims the corridor in extract_banklines
                sub_cl_geojson = Path(tmp) / "sub_guide.geojson"
                tf_inv = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
                g_sub_wgs = shp_transform(tf_inv, g_sub)
                with open(sub_cl_geojson, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "type": "FeatureCollection",
                            "features": [
                                {
                                    "type": "Feature",
                                    "properties": {"id": 1},
                                    "geometry": shapely.geometry.mapping(g_sub_wgs),
                                }
                            ],
                        },
                        f,
                    )
                cfg_trim = dataclasses.replace(
                    cfg_sub,
                    datum=dataclasses.replace(cfg_sub.datum, centerline_geojson=str(sub_cl_geojson)),
                )
                ex_0 = extract_banklines(
                    river_config=cfg_trim,
                    source_mode="local_tiles",
                    start_year=2022,
                    tiles_dir=str(tdir),
                    out_path=str(Path(tmp) / "trim0.gpkg"),
                    trim_km=0.0,
                    write_intermediate_layers=False,
                )
                ex_5 = extract_banklines(
                    river_config=cfg_trim,
                    source_mode="local_tiles",
                    start_year=2022,
                    tiles_dir=str(tdir),
                    out_path=str(Path(tmp) / "trim5.gpkg"),
                    trim_km=5.0,
                    write_intermediate_layers=False,
                )
                lb0 = ex_0.qa_reports[2022]["qa_left"]["utm_len_km"]
                lb5 = ex_5.qa_reports[2022]["qa_left"]["utm_len_km"]
                tile_rec["trim_km_5_lb_delta_km"] = round(float(lb0 - lb5), 2)

            results["tiles"][spec["key"]] = tile_rec

    # Synthetic / unit probes for Part 1 invariants
    # 1) Snap search 200 m gap probe (40 m cap vs unbounded/requested search)
    guide_s = LineString([(0.0, 0.0), (2000.0, 0.0)])
    water_s = [Polygon([(0.0, 200.0), (2000.0, 200.0), (2000.0, 600.0), (0.0, 600.0)])]
    bank_s = LineString([(0.0, 80.0), (2000.0, 80.0)])  # 120 m away from wet edge y=200
    opp_s = LineString([(0.0, 700.0), (2000.0, 700.0)])
    snapped_s, snap_counts = pe.snap_bankline_to_outer_wet_boundary(
        bank_s,
        water_s,
        guide_s,
        opposite_bank=opp_s,
        bank_side="right",
        tolerance_m=15.0,
        max_search_dist_m=250.0,
        densify_step_m=50.0,
    )
    mid_y = float(snapped_s.interpolate(0.5, normalized=True).y)
    results["unit_probes"]["snap_120m_gap_remaining_m"] = round(abs(200.0 - mid_y), 2)
    results["unit_probes"]["snap_120m_points_snapped"] = int(snap_counts.get("snapped", 0))

    # 2) Close channel belt envelope >10.5 km braid retention + >2 km2 island retention
    g_wide = LineString([(0.0, 0.0), (10000.0, 0.0)])
    main_arm = box(0.0, -500.0, 10000.0, 500.0)
    far_braid = box(1000.0, 13000.0, 9000.0, 14000.0)  # 13 km from guide!
    big_island_ring = box(2000.0, 2000.0, 5000.0, 3500.0)  # 4.5 km2 interior hole
    wide_belt = unary_union([main_arm, far_braid, box(1500.0, -500.0, 8500.0, 14000.0).difference(big_island_ring)])
    if hasattr(cfg, "geomorphic_regimes"):
        cfg_wide = dataclasses.replace(
            cfg,
            geomorphic_regimes=[
                dataclasses.replace(
                    cfg.geomorphic_regimes[0],
                    corridor_half_width_m=22000.0,
                    max_island_area_m2=50_000_000.0,
                )
            ]
            + list(cfg.geomorphic_regimes[1:]),
        )
        pe.set_active_river_config(cfg_wide)
        belt_kw = _filter_kwargs(
            pe.close_channel_belt_envelope,
            {
                "poly": wide_belt,
                "guide_line": g_wide,
                "closing_radius_m": "adaptive",
                "max_corridor_width_m": g_wide.buffer(22000.0),
                "simplify_tol": 15.0,
                "corridor_half_width_m": 22000.0,
                "max_island_area_m2": 50_000_000.0,
                "config": cfg_wide,
                "preserve_large_islands": True,
            },
        )
        closed_wide = pe.close_channel_belt_envelope(**belt_kw)
        far_retained = closed_wide.intersects(far_braid)
        island_holes = sum(len(pg.interiors) for pg in _iter_polys(closed_wide))
        results["unit_probes"]["wide_13km_braid_retained"] = int(bool(far_retained))
        results["unit_probes"]["wide_4p5km2_island_holes_retained"] = int(island_holes)

    # 3) 30 m Landsat morphological opening kernel scaling check
    if hasattr(pe, "compute_sensor_scaled_params"):
        sp30 = pe.compute_sensor_scaled_params(30.0)
        results["unit_probes"]["sensor_scaled_30m_kernel_r"] = int(sp30.get("opening_radius", sp30.get("kernel_radius", 2)))
    else:
        results["unit_probes"]["sensor_scaled_30m_kernel_r"] = 2

    # 4) BOA offset check in _stac_ingest
    from river_analysis import _stac_ingest as stac_mod

    if hasattr(stac_mod, "harmonize_s2_reflectance"):
        arr_dn = np.array([[1500.0, 2500.0]], dtype=np.float32)
        refl_applied = stac_mod.harmonize_s2_reflectance(
            arr_dn, feat_props={"earthsearch:boa_offset_applied": True}, dt_str="2022-11-01"
        )
        results["unit_probes"]["stac_s2_water_refl_when_boa_applied"] = round(float(refl_applied[0, 0]), 4)
    else:
        dn_pre_offset = 500.0
        results["unit_probes"]["stac_s2_water_refl_when_boa_applied"] = round(
            max(0.0001, min(1.0, (dn_pre_offset - 1000.0) / 10000.0)), 4
        )
    results["unit_probes"]["stac_supports_water_index_method"] = int(
        "water_index_method" in inspect.signature(stac_mod.run_nogee_stac_tile).parameters
    )

    return results


# ---------------------------------------------------------------------------
# PART 2: MORPHOMETRICS & DYNAMICS BENCHMARKS
# ---------------------------------------------------------------------------
def _write_synthetic_river_gpkg(
    out_gpkg: Path,
    crs_epsg: int,
    left_lines: List[Tuple[str, LineString, float]],
    right_lines: List[Tuple[str, LineString, float]],
) -> Tuple[str, str]:
    from river_analysis.io import write_vector

    l_geoms = [g for _, g, _ in left_lines]
    l_recs = [{"DSAS_date": d, "DSAS_uncy": u} for d, _, u in left_lines]
    r_geoms = [g for _, g, _ in right_lines]
    r_recs = [{"DSAS_date": d, "DSAS_uncy": u} for d, _, u in right_lines]
    lb_p = write_vector(str(out_gpkg), l_geoms, l_recs, crs=f"EPSG:{crs_epsg}", layer="left_bank")
    rb_p = write_vector(str(out_gpkg), r_geoms, r_recs, crs=f"EPSG:{crs_epsg}", layer="right_bank")
    return lb_p, rb_p


def run_part2_benchmarks() -> Dict[str, Any]:
    from river_analysis.change import (
        analyze_bank_change,
        auto_detect_optimal_morphometry,
        calculate_custom_period_change,
    )
    from river_analysis.dynamics import classify_channel_dynamics
    from river_analysis.io import read_vector
    from river_analysis.morphometrics import compute_morphometrics
    from river_analysis.pipeline import RiverPipeline

    results: Dict[str, Any] = {}

    # 1) Real Yamuna sample_data (4 epochs 2013-2022, 100 m spacing)
    print("[Part 2] Running sample_data Yamuna suite...", flush=True)
    sample_l = _resolve_data_path("sample_data/left_bank.shp")
    sample_r = _resolve_data_path("sample_data/right_bank.shp")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        pipe = RiverPipeline(tmp, output_format="gpkg")
        ch = pipe.analyze_change(str(sample_l), str(sample_r), date_field="DSAS_date", transect_spacing=100.0)
        cp = pipe.custom_period_change(
            ch.transects_path, ch.intersects_path, ch.baseline_path, date_field="DSAS_date", period_mode="Consecutive"
        )
        m_res = pipe.morphometrics(ch.transects_path, ch.intersects_path, ch.baseline_path, date_field="DSAS_date")
        dyn = pipe.dynamics(ch.transects_path, period_mode="All Available NBM Periods (from layer)")
        t_df = read_vector(ch.transects_path, layer="river_change_statistics").to_dataframe(include_geometry=False)

        wlr_se_l = pd.to_numeric(t_df.get("WLR_L_SE"), errors="coerce").dropna()
        narrow_mask = pd.to_numeric(t_df.get("WidthChange_2013_2022_m"), errors="coerce") < -20.0
        haz_col = t_df.get("Stability_Hazard_2013_2022", pd.Series(dtype=str))
        narrow_high_pct = (
            float((haz_col[narrow_mask].isin(["High Hazard", "Critical Hazard"])).mean() * 100.0)
            if narrow_mask.sum() > 0
            else 0.0
        )
        reg_col = t_df.get("Fluvial_Regime_2013_2022", pd.Series(dtype=str)).astype(str)
        has_incision_label = int(reg_col.str.contains("Incision / Entrenchment", na=False).any())

        # Check stable threshold used in dynamics (Tool 2.4)
        nbm_vals = pd.concat(
            [pd.to_numeric(t_df["NBM_2013_2022_L_m"], errors="coerce"), pd.to_numeric(t_df["NBM_2013_2022_R_m"], errors="coerce")]
        ).dropna()
        nbm_vals = nbm_vals[nbm_vals != 0.0]
        obs_quarter_sd = float(0.25 * np.std(nbm_vals)) if len(nbm_vals) else 0.0
        # Physical LoD = sqrt(10^2 + 3^2) = 10.44 m for 2013 (10m) vs 2022 (3m)
        results["sample_data_yamuna"] = {
            "n_transects": int(ch.n_transects),
            "mean_width_m": round(float(t_df["Mean_Width_m"].mean()), 2),
            "wlr_se_l_mean_m_yr": round(float(wlr_se_l.mean()), 3) if len(wlr_se_l) else float("nan"),
            "wlr_se_l_max_m_yr": round(float(wlr_se_l.max()), 3) if len(wlr_se_l) else float("nan"),
            "quarter_std_threshold_m": round(obs_quarter_sd, 2),
            "dynamics_lod_supported": int("lod" in str(dyn).lower() or "lod_m" in dyn),
            "lod_2013_2022_m": round(float((dyn.get("lod_by_period_m") or {}).get("2013_2022", float("nan"))), 3),
            "narrowing_high_crit_hazard_pct": round(narrow_high_pct, 2),
            "legacy_incision_label_present": has_incision_label,
            "has_normal_width_field": int("Normal_Wetted_Width_m" in t_df.columns or "Normal_Width_m" in t_df.columns),
            "has_curv_grad_field": int("Curv_Grad" in t_df.columns),
            "curv_grad_median": round(float(pd.to_numeric(t_df["Curv_Grad"], errors="coerce").abs().median()), 6)
            if "Curv_Grad" in t_df.columns
            else float("nan"),
        }

    # 2) Narrow 40 m meandering river test
    print("[Part 2] Running narrow 40 m synthetic river test...", flush=True)
    xs = np.linspace(0.0, 2000.0, 201)
    y_center = 60.0 * np.sin(2.0 * np.pi * xs / 600.0)
    epochs_narrow = [("15/10/2016", 0.0, 3.0), ("15/10/2018", 8.0, 3.0), ("15/10/2020", 16.0, 3.0), ("15/10/2022", 24.0, 3.0)]
    l_lines_n, r_lines_n = [], []
    for dstr, shift, uncy in epochs_narrow:
        l_lines_n.append((dstr, LineString(np.column_stack([xs, y_center + shift + 20.0])), uncy))
        r_lines_n.append((dstr, LineString(np.column_stack([xs, y_center + shift - 20.0])), uncy))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        gpkg_n = Path(tmp) / "narrow40.gpkg"
        lb_p, rb_p = _write_synthetic_river_gpkg(gpkg_n, 32643, l_lines_n, r_lines_n)
        l_vl = read_vector(str(gpkg_n), layer="left_bank")
        r_vl = read_vector(str(gpkg_n), layer="right_bank")
        auto_m = auto_detect_optimal_morphometry(l_vl, r_vl, "DSAS_date")
        out_n = Path(tmp) / "narrow_out.gpkg"
        ch_n = analyze_bank_change(
            str(gpkg_n), str(gpkg_n),
            left_layer="left_bank", right_layer="right_bank",
            date_field="DSAS_date", transect_spacing=25.0,
            out_transects=str(out_n), out_baseline=str(out_n), out_intersects=str(out_n),
            transects_layer="transects", baseline_layer="baseline", intersects_layer="intersects",
        )
        t_n = read_vector(str(out_n), layer="transects").to_dataframe(include_geometry=False)
        mean_w_n = float(t_n["Mean_Width_m"].mean()) if len(t_n) else float("nan")

        # Tighter 40 m sinuous channel (amp=80 m, L=700 m) which fails under 15,000 m floor
        y_tight = 80.0 * np.sin(2.0 * np.pi * xs / 700.0)
        gpkg_nt = Path(tmp) / "narrow40_tight.gpkg"
        _write_synthetic_river_gpkg(
            gpkg_nt, 32643,
            [(dstr, LineString(np.column_stack([xs, y_tight + sh + 20.0])), u) for dstr, sh, u in epochs_narrow],
            [(dstr, LineString(np.column_stack([xs, y_tight + sh - 20.0])), u) for dstr, sh, u in epochs_narrow],
        )
        tight_ok = 0
        tight_n = 0
        try:
            out_nt = Path(tmp) / "narrow_tight_out.gpkg"
            ch_nt = analyze_bank_change(
                str(gpkg_nt), str(gpkg_nt),
                left_layer="left_bank", right_layer="right_bank",
                date_field="DSAS_date", transect_spacing=25.0,
                out_transects=str(out_nt), out_baseline=str(out_nt), out_intersects=str(out_nt),
                transects_layer="transects", baseline_layer="baseline", intersects_layer="intersects",
            )
            tight_ok = 1
            tight_n = int(ch_nt.n_transects)
        except Exception:
            tight_ok = 0
            tight_n = 0

        results["narrow_river_40m"] = {
            "opt_offset_m": round(float(auto_m.get("offset", 0.0)), 1),
            "opt_b_smooth_m": round(float(auto_m.get("b_smooth", 0.0)), 1),
            "opt_t_smooth_m": round(float(auto_m.get("t_smooth", 0.0)), 1),
            "n_transects": int(ch_n.n_transects),
            "true_width_m": 40.0,
            "measured_mean_width_m": round(mean_w_n, 2),
            "width_error_pct": round(abs(mean_w_n - 40.0) / 40.0 * 100.0, 2) if np.isfinite(mean_w_n) else float("nan"),
            "tight_40m_bend_succeeded": tight_ok,
            "tight_40m_bend_transects": tight_n,
        }

    # 3) High-latitude 45N Web Mercator (EPSG:3857) vs true UTM (EPSG:32632)
    print("[Part 2] Running 45N Web Mercator CRS bias test...", flush=True)
    # Build 200 m wide channel with +50 m shift in UTM 32N (lon~9E, lat~45N -> x~500000, y~4983000)
    tf_utm_to_3857 = pyproj.Transformer.from_crs("EPSG:32632", "EPSG:3857", always_xy=True).transform
    x_u = np.linspace(500000.0, 504000.0, 81)
    y_u0 = np.full_like(x_u, 4983000.0)
    l_wm = [
        ("15/10/2018", shp_transform(tf_utm_to_3857, LineString(np.column_stack([x_u, y_u0 + 100.0]))), 3.0),
        ("15/10/2020", shp_transform(tf_utm_to_3857, LineString(np.column_stack([x_u, y_u0 + 125.0]))), 3.0),
        ("15/10/2022", shp_transform(tf_utm_to_3857, LineString(np.column_stack([x_u, y_u0 + 150.0]))), 3.0),
    ]
    r_wm = [
        ("15/10/2018", shp_transform(tf_utm_to_3857, LineString(np.column_stack([x_u, y_u0 - 100.0]))), 3.0),
        ("15/10/2020", shp_transform(tf_utm_to_3857, LineString(np.column_stack([x_u, y_u0 - 75.0]))), 3.0),
        ("15/10/2022", shp_transform(tf_utm_to_3857, LineString(np.column_stack([x_u, y_u0 - 50.0]))), 3.0),
    ]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        gpkg_wm = Path(tmp) / "wm45n.gpkg"
        _write_synthetic_river_gpkg(gpkg_wm, 3857, l_wm, r_wm)
        out_wm = Path(tmp) / "wm45n_out.gpkg"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ch_wm = analyze_bank_change(
                str(gpkg_wm), str(gpkg_wm),
                left_layer="left_bank", right_layer="right_bank",
                date_field="DSAS_date", transect_spacing=100.0,
                out_transects=str(out_wm), out_baseline=str(out_wm), out_intersects=str(out_wm),
                transects_layer="transects", baseline_layer="baseline", intersects_layer="intersects",
            )
            m_wm = compute_morphometrics(
                str(out_wm), str(out_wm), str(out_wm),
                date_field="DSAS_date",
                transects_layer="transects", intersects_layer="intersects", baseline_layer="baseline",
            )
        t_vl_wm = read_vector(str(out_wm), layer="transects")
        t_df_wm = t_vl_wm.to_dataframe(include_geometry=False)
        rep_w = float(t_df_wm["Mean_Width_m"].mean())
        nbm_l_col = [c for c in t_df_wm.columns if c.startswith("NBM_") and c.endswith("_L_m")][0]
        rep_mig = float(t_df_wm[nbm_l_col].abs().mean())
        results["high_lat_45n_web_mercator"] = {
            "true_width_m": 200.0,
            "reported_width_m": round(rep_w, 2),
            "width_bias_pct": round((rep_w - 200.0) / 200.0 * 100.0, 2),
            "true_shift_m": 50.0,
            "reported_shift_m": round(rep_mig, 2),
            "shift_bias_pct": round((rep_mig - 50.0) / 50.0 * 100.0, 2),
            "output_epsg": int(t_vl_wm.epsg or 0),
            "scale_correction_k_mean": round(float(t_df_wm["Scale_Correction_k"].mean()), 4),
            "reprojected_from_3857": int(bool(m_wm.get("reprojected_from_3857", False))),
        }

    # 4) 2-epoch series, fractional date, Asymmetry, and Omega multi-hit parity
    print("[Part 2] Running 2-epoch, fractional-date, asymmetry, and omega parity checks...", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        # 2-epoch + fractional date: 01/03/2020 -> 01/11/2022 = 2.67 yr, shift = 100 m -> true EPR = 37.43 m/yr
        x_f = np.linspace(0.0, 2000.0, 41)
        l_2ep = [
            ("01/03/2020", LineString(np.column_stack([x_f, np.full_like(x_f, 200.0)])), 3.0),
            ("01/11/2022", LineString(np.column_stack([x_f, np.full_like(x_f, 300.0)])), 3.0),
        ]
        r_2ep = [
            ("01/03/2020", LineString(np.column_stack([x_f, np.full_like(x_f, 0.0)])), 3.0),
            ("01/11/2022", LineString(np.column_stack([x_f, np.full_like(x_f, 100.0)])), 3.0),
        ]
        gpkg_2ep = Path(tmp) / "two_ep.gpkg"
        _write_synthetic_river_gpkg(gpkg_2ep, 32643, l_2ep, r_2ep)
        out_2ep = Path(tmp) / "two_ep_out.gpkg"
        analyze_bank_change(
            str(gpkg_2ep), str(gpkg_2ep),
            left_layer="left_bank", right_layer="right_bank",
            date_field="DSAS_date", transect_spacing=100.0,
            out_transects=str(out_2ep), out_baseline=str(out_2ep), out_intersects=str(out_2ep),
            transects_layer="transects", baseline_layer="baseline", intersects_layer="intersects",
        )
        m_2ep = compute_morphometrics(
            str(out_2ep), str(out_2ep), str(out_2ep),
            date_field="DSAS_date",
            transects_layer="transects", intersects_layer="intersects", baseline_layer="baseline",
        )
        t_2ep = read_vector(str(out_2ep), layer="transects").to_dataframe(include_geometry=False)
        true_epr = 100.0 / ((2022 - 2020) + (245.0 / 365.25))  # 01/03/2020 to 01/11/2022 = 975 days = 2.6694 yr -> 37.46 m/yr
        exact_dt = (pd.Timestamp("2022-11-01") - pd.Timestamp("2020-03-01")).days / 365.25
        true_epr = 100.0 / exact_dt
        epr_r_meas = float(t_2ep["EPR_R_m_yr"].mean())
        accel_nan_pct = float(pd.to_numeric(t_2ep["Accel_C_m_yr2"], errors="coerce").isna().mean() * 100.0)
        r2_nan_pct = float(pd.to_numeric(t_2ep["Historical_LRR_R2"], errors="coerce").isna().mean() * 100.0)
        asym_shift = float(pd.to_numeric(t_2ep["Asymmetry_Ratio"], errors="coerce").mean())

        # Omega multi-hit bend check: S-bend on Left bank where vertical transect intersects LB 3 times!
        # Bank parametric loop: x goes 0 -> 500 -> 300 -> 1000 while y rises 200 -> 350 -> 500 -> 650
        omega_l_pts_18 = [(0, 200), (500, 200), (700, 300), (350, 380), (700, 480), (1000, 500)]
        omega_l_pts_22 = [(0, 220), (500, 220), (760, 320), (350, 400), (760, 500), (1000, 520)]
        # Make X increase along valley (y is lateral, x is along-channel? Wait: baseline is along X, rays go in +Y!)
        # For a ray at x=500 going +Y, omega loop in (x,y) crossing x=500 3 times:
        omega_l_18 = LineString([(0, 250), (300, 250), (650, 320), (380, 420), (700, 520), (1000, 520)])
        omega_l_22 = LineString([(0, 270), (300, 270), (650, 360), (380, 460), (700, 560), (1000, 560)])
        omega_r_18 = LineString([(0, 50), (1000, 50)])
        omega_r_22 = LineString([(0, 60), (1000, 60)])
        gpkg_om = Path(tmp) / "omega.gpkg"
        _write_synthetic_river_gpkg(
            gpkg_om, 32643,
            [("15/10/2018", omega_l_18, 3.0), ("15/10/2022", omega_l_22, 3.0)],
            [("15/10/2018", omega_r_18, 3.0), ("15/10/2022", omega_r_22, 3.0)],
        )
        out_om = Path(tmp) / "omega_out.gpkg"
        ch_om = analyze_bank_change(
            str(gpkg_om), str(gpkg_om),
            left_layer="left_bank", right_layer="right_bank",
            date_field="DSAS_date", transect_spacing=50.0,
            out_transects=str(out_om), out_baseline=str(out_om), out_intersects=str(out_om),
            transects_layer="transects", baseline_layer="baseline", intersects_layer="intersects",
        )
        t_om_21 = read_vector(str(out_om), layer="transects").to_dataframe(include_geometry=False)
        t21_col = "NBM_2018_2022_L_m"
        t21_vals = pd.to_numeric(t_om_21[t21_col], errors="coerce")
        calculate_custom_period_change(
            str(out_om), str(out_om), str(out_om),
            date_field="DSAS_date", period_mode="Consecutive",
            transects_layer="transects", intersects_layer="intersects", baseline_layer="baseline",
        )
        t_om = read_vector(str(out_om), layer="transects").to_dataframe(include_geometry=False)
        t22_col = next((c for c in t_om.columns if c.startswith("NBM_2018") and c.endswith("_L_m") and c != t21_col), t21_col)
        t22_vals = pd.to_numeric(t_om[t22_col], errors="coerce")
        om_diff_21_22 = float((t21_vals - t22_vals).abs().max())

        results["two_epoch_and_omega"] = {
            "true_fractional_epr_m_yr": round(true_epr, 2),
            "measured_epr_m_yr": round(epr_r_meas, 2),
            "fractional_epr_bias_pct": round(abs(epr_r_meas - true_epr) / true_epr * 100.0, 2),
            "two_epoch_accel_nan_pct": round(accel_nan_pct, 1),
            "two_epoch_lrr_r2_nan_pct": round(r2_nan_pct, 1),
            "asymmetry_pure_shift": round(asym_shift, 3),
            "omega_tool21_vs_22_max_diff_m": round(om_diff_21_22, 2),
        }

    return results


# ---------------------------------------------------------------------------
# PART 3: FORECASTING & REPORTING BENCHMARKS
# ---------------------------------------------------------------------------
def _compute_ghaghra_scaling_curves(
    df_samples: pd.DataFrame, morph_res: Dict[str, Any]
) -> pd.DataFrame:
    """Computes 25%/50%/75%/100% training data scaling curves on Ghaghra."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
    import river_analysis.forecasting as fc_mod

    sorted_years = sorted(morph_res["years"])
    t_test_end = sorted_years[-1]
    t_test_start = sorted_years[-2]
    train_df = df_samples[df_samples["t2"] <= t_test_start].reset_index(drop=True)
    test_df = df_samples[(df_samples["t2"] == t_test_end) & (df_samples["t1"] == t_test_start)]
    if test_df.empty:
        test_df = df_samples[df_samples["t2"] == t_test_end]

    X_test = np.nan_to_num(np.array(list(test_df["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    c_true = test_df["c2"].to_numpy(dtype=np.float64)
    w_true = test_df["w2"].to_numpy(dtype=np.float64)
    c_init = test_df["c1"].to_numpy(dtype=np.float64)
    w_init = test_df["w1"].to_numpy(dtype=np.float64)
    w_floor = max(1.0, 0.10 * float(np.nanpercentile(morph_res["w_curr_arr"], 5)))
    use_log_w = "y_log_w" in train_df.columns
    w_col = "y_log_w" if use_log_w else "y_w"
    compute_sw = getattr(fc_mod, "_compute_sample_weights", None)
    reconstruct_w = getattr(fc_mod, "_reconstruct_width", None)
    fit_w = getattr(fc_mod, "_fit_with_optional_weight", None)

    rng = np.random.default_rng(42)
    perm = rng.permutation(len(train_df))
    rows = []
    for pct in (25, 50, 75, 100):
        n_sub = max(10, int(round(len(train_df) * pct / 100.0)))
        sub = train_df.iloc[perm[:n_sub]]
        X_tr = np.nan_to_num(np.array(list(sub["X"]), dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        yc_tr = sub["y_c"].to_numpy(dtype=np.float64)
        yw_tr = sub[w_col].to_numpy(dtype=np.float64)
        sw = compute_sw(sub, "inverse_dt_overlap") if compute_sw else None
        min_leaf = min(30, max(2, len(X_tr) // 8))
        t0 = time.perf_counter()
        mc = HistGradientBoostingRegressor(
            learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
            min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
        )
        mw = HistGradientBoostingRegressor(
            learning_rate=0.06, max_iter=250, max_leaf_nodes=15,
            min_samples_leaf=min_leaf, l2_regularization=10.0, random_state=42,
        )
        if fit_w is not None:
            fit_w(mc, X_tr, yc_tr, sw)
            fit_w(mw, X_tr, yw_tr, sw)
        else:
            mc.fit(X_tr, yc_tr)
            mw.fit(X_tr, yw_tr)
        dt_s = time.perf_counter() - t0
        c_pred = c_init + mc.predict(X_test)
        if reconstruct_w is not None:
            w_pred = reconstruct_w(w_init, mw.predict(X_test), w_floor, use_log_w)
        else:
            w_pred = np.maximum(w_floor, w_init + mw.predict(X_test))
        rows.append(
            {
                "Training_Data_Pct": f"{pct}%",
                "Sample_Count": int(n_sub),
                "Train_Time_s": round(dt_s, 2),
                "Centerline_RMSE_m": round(math.sqrt(mean_squared_error(c_true, c_pred)), 2),
                "Centerline_MAE_m": round(float(mean_absolute_error(c_true, c_pred)), 2),
                "Centerline_R2": round(float(r2_score(c_true, c_pred)), 4),
                "Width_RMSE_m": round(math.sqrt(mean_squared_error(w_true, w_pred)), 2),
                "Width_MAE_m": round(float(mean_absolute_error(w_true, w_pred)), 2),
            }
        )
    return pd.DataFrame(rows)


def run_part3_benchmarks() -> Dict[str, Any]:
    from river_analysis.change import analyze_bank_change
    from river_analysis.forecasting import build_training_matrix, forecast_migration
    from river_analysis.morphometrics import compute_morphometrics
    from river_analysis.pipeline import RiverPipeline
    from river_analysis.reporting import generate_insight_plots

    results: Dict[str, Any] = {}
    sig_fc = inspect.signature(forecast_migration)
    default_strict_causal = bool(sig_fc.parameters["strict_causal_features"].default)
    results["api_defaults"] = {
        "strict_causal_features": default_strict_causal,
        "min_width_m": str(sig_fc.parameters["min_width_m"].default),
        "has_uncertainty_method": "uncertainty_method" in sig_fc.parameters,
        "has_spatial_cv": "spatial_cv_folds" in sig_fc.parameters or hasattr(forecast_migration, "__wrapped__"),
    }

    # 1) Ghaghra Banklines.gdb (668 transects, 13 epochs 2000-2024)
    if GHAGHRA_GDB_DEFAULT.exists():
        print("[Part 3] Running Ghaghra Banklines.gdb benchmark (668 transects, 13 epochs)...", flush=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            fc_gpkg = str(Path(tmp) / "ghaghra_fc.gpkg")
            fig_dir = Path(tmp) / "figs"
            res_g = forecast_migration(
                transects=str(GHAGHRA_GDB_DEFAULT),
                intersects=str(GHAGHRA_GDB_DEFAULT),
                baseline=str(GHAGHRA_GDB_DEFAULT),
                transects_layer="river_transects_morphometrics",
                intersects_layer="intersects",
                baseline_layer="baseline",
                date_field="DSAS_date",
                forecast_horizons="2026;2030;2035;2040;2050",
                model_family="Gradient Boosting (HistGBR)",
                out_forecast_banklines=fc_gpkg,
                out_forecast_centerlines=fc_gpkg,
                out_forecast_polygons=fc_gpkg,
                out_hazard_corridor=fc_gpkg,
                out_figures_dir=str(fig_dir),
            )
            bdf = res_g.benchmark_df.copy()
            hdf = res_g.horizon_summary_df.copy()
            h_map = {int(r["Year"]): r for _, r in hdf.iterrows()}

            # Scaling curves using default causal mode
            m_g = compute_morphometrics(
                transects=str(GHAGHRA_GDB_DEFAULT),
                intersects=str(GHAGHRA_GDB_DEFAULT),
                baseline=str(GHAGHRA_GDB_DEFAULT),
                transects_layer="river_transects_morphometrics",
                intersects_layer="intersects",
                baseline_layer="baseline",
                date_field="DSAS_date",
                out_transects=None,
            )
            df_samp = build_training_matrix(m_g, m_g["records_df"])
            scaling_df = _compute_ghaghra_scaling_curves(df_samp, m_g)

            # Extract HistGBR & Spatial CV stats
            hg = bdf[bdf["Model"].str.contains("HistGBR", na=False)].iloc[0]
            spatial_cv_df = getattr(res_g, "spatial_cv_df", None)
            val_summary = getattr(res_g, "validation_summary", None) or {}
            sp_cv_rmse = float("nan")
            if isinstance(val_summary, dict) and "spatial_block_cv_rmse_c" in val_summary:
                sp_cv_rmse = round(float(val_summary["spatial_block_cv_rmse_c"]), 2)
            elif isinstance(spatial_cv_df, pd.DataFrame) and not spatial_cv_df.empty and "Centerline_RMSE_m" in spatial_cv_df.columns:
                if "CV_Axis" in spatial_cv_df.columns:
                    sub_sp = spatial_cv_df[spatial_cv_df["CV_Axis"] == "Spatial_Block_CV"]
                    if not sub_sp.empty:
                        sp_cv_rmse = round(float(sub_sp["Centerline_RMSE_m"].mean()), 2)

            r_2030 = h_map.get(2030, {})
            r_2040 = h_map.get(2040, {})
            r_2050 = h_map.get(2050, {})
            buf_delta_40_50 = float(r_2050.get("Buf_95_m", 0.0)) - float(r_2040.get("Buf_95_m", 0.0))

            results["ghaghra_ayodhya"] = {
                "default_strict_causal": default_strict_causal,
                "n_training_rows": int(len(df_samp)),
                "histgbr_centerline_rmse_m": float(hg["Centerline_RMSE_m"]),
                "histgbr_centerline_r2": float(hg["Centerline_R2"]),
                "histgbr_width_rmse_m": float(hg["Width_RMSE_m"]),
                "histgbr_width_r2": float(hg["Width_R2"]),
                "histgbr_bank_mean_err_m": float(hg["Bankline_Mean_Error_m"]),
                "histgbr_left_bank_rmse_m": float(hg["Left_Bank_RMSE_m"]) if "Left_Bank_RMSE_m" in hg else float("nan"),
                "histgbr_right_bank_rmse_m": float(hg["Right_Bank_RMSE_m"]) if "Right_Bank_RMSE_m" in hg else float("nan"),
                "histgbr_hausdorff_m": float(hg["Hausdorff_Distance_m"]),
                "histgbr_polygon_iou": float(hg["Polygon_IoU"]) if "Polygon_IoU" in hg else float("nan"),
                "has_right_bank_eval": int(any("right" in c.lower() or "bilateral" in c.lower() or "iou" in c.lower() for c in bdf.columns)),
                "rmse_2030_m": float(r_2030.get("RMSE_m", float("nan"))),
                "rmse_2040_m": float(r_2040.get("RMSE_m", float("nan"))),
                "rmse_2050_m": float(r_2050.get("RMSE_m", float("nan"))),
                "buf95_2030_m": float(r_2030.get("Buf_95_m", float("nan"))),
                "buf95_2040_m": float(r_2040.get("Buf_95_m", float("nan"))),
                "buf95_2050_m": float(r_2050.get("Buf_95_m", float("nan"))),
                "uncertainty_2040_2050_delta_m": round(buf_delta_40_50, 2),
                "spatial_cv_rmse_m": sp_cv_rmse,
                "rolling_temporal_cv_rmse_m": round(float(val_summary.get("rolling_temporal_cv_rmse_c", float("nan"))), 2),
                "spatiotemporal_cv_rmse_m": round(float(val_summary.get("spatiotemporal_block_cv_rmse_c", float("nan"))), 2),
                "cqr_empirical_cov95_pct": round(float(val_summary.get("cqr_empirical_coverage_95", float("nan"))) * 100.0, 2),
                "cqr_empirical_cov68_pct": round(float(val_summary.get("cqr_empirical_coverage_68", float("nan"))) * 100.0, 2),
                "min_width_used_m": float(getattr(res_g, "min_width_used_m", float("nan"))),
                "benchmark_records": bdf.to_dict(orient="records"),
                "horizon_records": hdf.to_dict(orient="records"),
                "scaling_records": scaling_df.to_dict(orient="records"),
                "spatial_cv_records": spatial_cv_df.to_dict(orient="records") if isinstance(spatial_cv_df, pd.DataFrame) else [],
            }
    else:
        print(f"[Part 3] Ghaghra GDB not found at {GHAGHRA_GDB_DEFAULT}", flush=True)

    # 2) sample_data Yamuna (4 epochs 2013-2022 -> 2026..2050) + reporting none-input check
    print("[Part 3] Running sample_data Yamuna forecasting + reporting checks...", flush=True)
    sample_l = _resolve_data_path("sample_data/left_bank.shp")
    sample_r = _resolve_data_path("sample_data/right_bank.shp")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        pipe = RiverPipeline(tmp, output_format="gpkg")
        suite = pipe.run_post_extraction_suite(
            left_bank=str(sample_l),
            right_bank=str(sample_r),
            date_field="DSAS_date",
            transect_spacing=100.0,
            forecast_horizons="2026;2030;2035;2040;2050",
            model_family="Gradient Boosting (HistGBR)",
        )
        fc_y = suite["forecast"]
        hdf_y = fc_y.horizon_summary_df
        hy = {int(r["Year"]): r for _, r in hdf_y.iterrows()}
        hg_y = fc_y.benchmark_df[fc_y.benchmark_df["Model"].str.contains("HistGBR", na=False)].iloc[0]

        # Standalone generate_insight_plots(None) -> should produce 8 non-empty honest Data Unavailable PNGs
        none_fig_dir = Path(tmp) / "none_figs"
        none_figs = generate_insight_plots(str(none_fig_dir))

        val_y = getattr(fc_y, "validation_summary", None) or {}
        results["yamuna_sample"] = {
            "histgbr_centerline_rmse_m": float(hg_y["Centerline_RMSE_m"]),
            "histgbr_centerline_r2": float(hg_y["Centerline_R2"]),
            "histgbr_width_rmse_m": float(hg_y["Width_RMSE_m"]),
            "histgbr_hausdorff_m": float(hg_y["Hausdorff_Distance_m"]),
            "buf95_2030_m": float(hy[2030]["Buf_95_m"]),
            "buf95_2040_m": float(hy[2040]["Buf_95_m"]),
            "buf95_2050_m": float(hy[2050]["Buf_95_m"]),
            "uncertainty_2040_2050_delta_m": round(float(hy[2050]["Buf_95_m"]) - float(hy[2040]["Buf_95_m"]), 2),
            "spatial_cv_rmse_m": round(float(val_y.get("spatial_block_cv_rmse_c", float("nan"))), 2),
            "cqr_empirical_cov95_pct": round(float(val_y.get("cqr_empirical_coverage_95", float("nan"))) * 100.0, 2),
            "min_width_used_m": float(getattr(fc_y, "min_width_used_m", float("nan"))),
            "has_real_holdout_arrays": int(len(getattr(fc_y, "holdout_y_true", []) or []) > 0),
            "train_scores_len": int(len(getattr(fc_y, "train_scores", []) or [])),
            "none_figs_generated": int(len(none_figs)),
        }

    # 3) Narrow 40 m curved river multi-epoch forecast (tests 100 m floor & 150/300 m setback floors)
    print("[Part 3] Running narrow 40 m 6-epoch forecasting test...", flush=True)
    from river_analysis.io import write_vector

    n_tr_n = 80
    xs_n = np.linspace(0.0, 2000.0, n_tr_n)
    y_base_n = np.zeros(n_tr_n)
    ep_6 = [
        ("15/10/2012", 2012, 0.0, 10.0),
        ("15/10/2014", 2014, 6.0, 10.0),
        ("15/10/2016", 2016, 12.0, 3.0),
        ("15/10/2018", 2018, 18.0, 3.0),
        ("15/10/2020", 2020, 24.0, 3.0),
        ("15/10/2022", 2022, 30.0, 3.0),
    ]
    # Curved centerline at y = 200 + 80*sin(2*pi*x/700) + shift, width = 40 m
    y_curve = 200.0 + 80.0 * np.sin(2.0 * np.pi * xs_n / 700.0)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        out_6 = Path(tmp) / "narrow6_out.gpkg"
        write_vector(
            str(out_6),
            [LineString(np.column_stack([xs_n, y_base_n]))],
            [{"Name": "Right_Bank_Baseline", "Length_m": 2000.0}],
            crs="EPSG:32643",
            layer="baseline",
        )
        tr_geoms, tr_recs = [], []
        int_geoms, int_recs = [], []
        for idx in range(n_tr_n):
            tid = idx + 1
            x0 = float(xs_n[idx])
            tr_geoms.append(LineString([(x0, 0.0), (x0, 450.0)]))
            c_0 = float(y_curve[idx])
            c_f = float(y_curve[idx] + 30.0)
            tr_recs.append(
                {
                    "TransectID": tid,
                    "NBM_2012_2022_L_m": -30.0,
                    "NBM_2012_2022_R_m": 30.0,
                    "EPR_L_m_yr": -3.0,
                    "EPR_R_m_yr": 3.0,
                    "LRR_L_m_yr": -3.0,
                    "LRR_R_m_yr": 3.0,
                    "WLR_L_m_yr": -3.0,
                    "WLR_R_m_yr": 3.0,
                    "Mean_Width_m": 40.0,
                    "C_curr_m": c_f,
                    "W_curr_m": 40.0,
                }
            )
            for dstr, _, sh, uncy in ep_6:
                c_t = float(y_curve[idx] + sh)
                int_geoms.append(Point(x0, c_t + 20.0))
                int_recs.append({"TransectID": tid, "DSAS_date": dstr, "Bank_Side": "Left", "DSAS_uncy": uncy})
                int_geoms.append(Point(x0, c_t - 20.0))
                int_recs.append({"TransectID": tid, "DSAS_date": dstr, "Bank_Side": "Right", "DSAS_uncy": uncy})
        write_vector(str(out_6), tr_geoms, tr_recs, crs="EPSG:32643", layer="transects")
        write_vector(str(out_6), int_geoms, int_recs, crs="EPSG:32643", layer="intersects")
        compute_morphometrics(
            str(out_6), str(out_6), str(out_6),
            date_field="DSAS_date",
            transects_layer="transects", intersects_layer="intersects", baseline_layer="baseline",
        )
        fc_n_gpkg = str(Path(tmp) / "narrow6_fc.gpkg")
        fc_n = forecast_migration(
            transects=str(out_6), intersects=str(out_6), baseline=str(out_6),
            date_field="DSAS_date",
            forecast_horizons="2026;2030;2040;2050",
            model_family="Gradient Boosting (HistGBR)",
            out_forecast_banklines=fc_n_gpkg,
            out_hazard_corridor=fc_n_gpkg,
            transects_layer="transects", intersects_layer="intersects", baseline_layer="baseline",
        )
        w_2030 = float(fc_n.horizon_summary_df.loc[fc_n.horizon_summary_df["Year"] == 2030, "Mean_Width_m"].iloc[0])
        buf95_2030 = float(fc_n.horizon_summary_df.loc[fc_n.horizon_summary_df["Year"] == 2030, "Buf_95_m"].iloc[0])
        buf95_2040 = float(fc_n.horizon_summary_df.loc[fc_n.horizon_summary_df["Year"] == 2040, "Buf_95_m"].iloc[0])
        buf95_2050 = float(fc_n.horizon_summary_df.loc[fc_n.horizon_summary_df["Year"] == 2050, "Buf_95_m"].iloc[0])
        hg_n = fc_n.benchmark_df[fc_n.benchmark_df["Model"].str.contains("HistGBR", na=False)].iloc[0]
        results["narrow_river_40m_forecast"] = {
            "true_width_m": 40.0,
            "min_width_used_m": float(getattr(fc_n, "min_width_used_m", 100.0)),
            "pred_mean_width_2030_m": round(w_2030, 2),
            "width_inflation_pct": round((w_2030 - 40.0) / 40.0 * 100.0, 2),
            "histgbr_width_rmse_m": float(hg_n["Width_RMSE_m"]),
            "buf95_2030_m": round(buf95_2030, 2),
            "buf95_2040_m": round(buf95_2040, 2),
            "buf95_2050_m": round(buf95_2050, 2),
            "uncertainty_2040_2050_delta_m": round(buf95_2050 - buf95_2040, 2),
        }

    return results


# ---------------------------------------------------------------------------
# COMPARISON TABLES & 300-DPI CHARTS
# ---------------------------------------------------------------------------
def _fmt_delta(b_val: Any, a_val: Any) -> str:
    try:
        bf, af = float(b_val), float(a_val)
        if not (math.isfinite(bf) and math.isfinite(af)):
            return "N/A"
        d = af - bf
        pct = (d / abs(bf) * 100.0) if abs(bf) > 1e-9 else 0.0
        return f"{d:+.3f} ({pct:+.1f}%)"
    except Exception:
        return "N/A"


def _build_comparison_rows_part1(before: Dict[str, Any], after: Optional[Dict[str, Any]]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    b_tiles = before.get("tiles", {})
    a_tiles = (after or {}).get("tiles", {})
    metrics = [
        ("area_crs_bias_pct", "Area CRS Bias vs UTM (%)"),
        ("length_crs_bias_pct", "Length CRS Bias vs UTM (%)"),
        ("preserved_island_count", "Preserved Islands (count)"),
        ("preserved_island_area_utm_km2", "Preserved Island Area (km2)"),
        ("step5_area_utm_km2", "Step 5 Envelope Area (UTM km2)"),
        ("wet_lb_p50_m", "LB Wet-Edge P50 (m)"),
        ("wet_lb_p90_m", "LB Wet-Edge P90 (m)"),
        ("wet_rb_p90_m", "RB Wet-Edge P90 (m)"),
        ("wet_pct_le_50m", "Vertices <= 50 m of Water (%)"),
        ("dem_barrier_area_utm_km2", "DEM Barrier Area (UTM km2)"),
        ("dem_step5_area_utm_km2", "DEM-Guided Step 5 Area (UTM km2)"),
        ("trim_km_5_lb_delta_km", "trim_km=5 km Trimmed LB Delta (km)"),
    ]
    for tkey, brec in b_tiles.items():
        arec = a_tiles.get(tkey, {})
        for mkey, mlabel in metrics:
            if mkey not in brec and mkey not in arec:
                continue
            bv = brec.get(mkey, np.nan)
            av = arec.get(mkey, np.nan) if after else np.nan
            rows.append(
                {
                    "Case": brec.get("label", tkey),
                    "Metric": mlabel,
                    "Before_70b18a1": bv,
                    "After_V1": av,
                    "Delta": _fmt_delta(bv, av) if after else "pending",
                }
            )
    b_up = before.get("unit_probes", {})
    a_up = (after or {}).get("unit_probes", {})
    probe_labels = {
        "snap_120m_gap_remaining_m": "Snap 120 m Gap Remaining Offset (m)",
        "wide_13km_braid_retained": "13 km Braid Branch Retained (0/1)",
        "wide_4p5km2_island_holes_retained": "4.5 km2 Island Holes Retained (count)",
        "sensor_scaled_30m_kernel_r": "Landsat 30 m Opening Kernel Radius (px)",
        "stac_s2_water_refl_when_boa_applied": "S2 Water Reflectance (BOA Applied=True)",
        "stac_supports_water_index_method": "STAC Ingestion Wires water_index_method (0/1)",
    }
    for k, lbl in probe_labels.items():
        bv = b_up.get(k, np.nan)
        av = a_up.get(k, np.nan) if after else np.nan
        rows.append(
            {
                "Case": "Unit / Invariant Probe",
                "Metric": lbl,
                "Before_70b18a1": bv,
                "After_V1": av,
                "Delta": _fmt_delta(bv, av) if after else "pending",
            }
        )
    return pd.DataFrame(rows)


def _build_comparison_rows_part2(before: Dict[str, Any], after: Optional[Dict[str, Any]]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    sections = [
        ("sample_data_yamuna", "Yamuna Sample (4-Epoch, UTM 43N)"),
        ("narrow_river_40m", "Narrow River (40 m Width)"),
        ("high_lat_45n_web_mercator", "High-Latitude 45N Web Mercator"),
        ("two_epoch_and_omega", "2-Epoch / Fractional Date / Omega"),
    ]
    for skey, slbl in sections:
        bsec = before.get(skey, {})
        asec = (after or {}).get(skey, {})
        keys = list(bsec.keys()) + [k for k in asec.keys() if k not in bsec]
        for k in keys:
            bv = bsec.get(k, np.nan)
            av = asec.get(k, np.nan) if after else np.nan
            rows.append(
                {
                    "Case": slbl,
                    "Metric": k,
                    "Before_70b18a1": bv,
                    "After_V1": av,
                    "Delta": _fmt_delta(bv, av) if after else "pending",
                }
            )
    return pd.DataFrame(rows)


def _build_comparison_rows_part3(before: Dict[str, Any], after: Optional[Dict[str, Any]]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    sections = [
        ("api_defaults", "API Defaults & Capabilities"),
        ("ghaghra_ayodhya", "Ghaghra Ayodhya (668 Transects, 13 Epochs)"),
        ("yamuna_sample", "Yamuna Sample (442 Transects, 4 Epochs)"),
        ("narrow_river_40m_forecast", "Narrow River Forecast (40 m Width, 6 Epochs)"),
    ]
    skip_keys = {"benchmark_records", "horizon_records", "scaling_records", "spatial_cv_records"}
    for skey, slbl in sections:
        bsec = before.get(skey, {})
        asec = (after or {}).get(skey, {})
        keys = [k for k in bsec.keys() if k not in skip_keys] + [
            k for k in asec.keys() if k not in bsec and k not in skip_keys
        ]
        for k in keys:
            bv = bsec.get(k, np.nan)
            av = asec.get(k, np.nan) if after else np.nan
            rows.append(
                {
                    "Case": slbl,
                    "Metric": k,
                    "Before_70b18a1": bv,
                    "After_V1": av,
                    "Delta": _fmt_delta(bv, av) if after else "pending",
                }
            )
    return pd.DataFrame(rows)


def generate_before_after_figures(before: Dict[str, Any], after: Dict[str, Any]) -> List[Path]:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    generated: List[Path] = []

    # ---- Figure 1: Part 1 Extraction Before vs After ----
    p1_b, p1_a = before["part1"], after["part1"]
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.8), dpi=300)

    # Panel A: CRS Area Bias (%) across latitudes
    t_keys = [k for k in ("ucayali_tile12", "brahmaputra_tile06", "yangtze_tile01") if k in p1_b["tiles"]]
    t_lbls = [
        k.replace("ucayali_tile12", "Ucayali\n(6.5°S)")
        .replace("brahmaputra_tile06", "Brahmaputra\n(26.8°N)")
        .replace("yangtze_tile01", "Yangtze\n(30.7°N)")
        for k in t_keys
    ]
    x = np.arange(len(t_keys))
    w = 0.34
    b_bias = [p1_b["tiles"][k]["area_crs_bias_pct"] for k in t_keys]
    a_bias = [p1_a["tiles"][k]["area_crs_bias_pct"] for k in t_keys]
    b1 = axes[0].bar(x - w / 2, b_bias, w, label="Before (70b18a1 EPSG:3857)", color="#ef4444")
    a1 = axes[0].bar(x + w / 2, a_bias, w, label="After (V1 Dynamic UTM)", color="#10b981")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(t_lbls)
    axes[0].set_ylabel("Polygon Area Bias vs. True UTM (%)")
    axes[0].set_ylim(0, max(b_bias) * 1.24)
    axes[0].set_title("A. Web Mercator Area Distortion Eliminated")
    axes[0].legend(frameon=False, fontsize=7.5, loc="upper left")
    for bar in list(b1) + list(a1):
        v = bar.get_height()
        axes[0].text(bar.get_x() + bar.get_width() / 2, v + 0.8, f"{abs(v):.1f}%", ha="center", va="bottom", fontsize=7.5)

    # Panel B: Wet-Edge <= 50 m Capture (%) across real continental tiles
    b_cap = [p1_b["tiles"][k]["wet_pct_le_50m"] for k in t_keys]
    a_cap = [p1_a["tiles"][k]["wet_pct_le_50m"] for k in t_keys]
    axes[1].bar(x - w / 2, b_cap, w, label="Before (70b18a1 40 m Cap)", color="#f97316")
    axes[1].bar(x + w / 2, a_cap, w, label="After (V1 Uncapped Wet Snap)", color="#0284c7")
    axes[1].set_xticks(x)
    axes[1].set_xticklabels(t_lbls)
    axes[1].set_ylabel("Vertices Within 50 m of Water (%)")
    axes[1].set_ylim(55, 108)
    axes[1].set_title("B. Wet-Edge Capture Within 50 m (%)")
    axes[1].legend(frameon=False, fontsize=7.5, loc="lower right")
    for xi, (bv, av) in enumerate(zip(b_cap, a_cap)):
        axes[1].text(xi - w / 2, bv + 0.8, f"{bv:.1f}%", ha="center", fontsize=7.3)
        axes[1].text(xi + w / 2, av + 0.8, f"{av:.1f}%", ha="center", fontsize=7.3)

    # Panel C: Wet-Edge P90 Offset (m) + 120 m Snap Probe
    b_p90 = [max(p1_b["tiles"][k]["wet_lb_p90_m"], p1_b["tiles"][k]["wet_rb_p90_m"]) for k in t_keys] + [
        float(p1_b["unit_probes"]["snap_120m_gap_remaining_m"])
    ]
    a_p90 = [max(p1_a["tiles"][k]["wet_lb_p90_m"], p1_a["tiles"][k]["wet_rb_p90_m"]) for k in t_keys] + [
        float(p1_a["unit_probes"]["snap_120m_gap_remaining_m"])
    ]
    xc_p1 = np.arange(len(t_lbls) + 1)
    c_lbls = t_lbls + ["120 m Snap\nProbe"]
    axes[2].bar(xc_p1 - w / 2, b_p90, w, label="Before (40 m Snap Cap)", color="#dc2626")
    axes[2].bar(xc_p1 + w / 2, a_p90, w, label="After (V1 Uncapped Wet Snap)", color="#059669")
    axes[2].set_xticks(xc_p1)
    axes[2].set_xticklabels(c_lbls)
    axes[2].set_ylabel("Worst-Bank P90 / Remaining Gap (m)")
    axes[2].set_ylim(0, max(b_p90) * 1.24)
    axes[2].set_title("C. Wet-Edge P90 Adherence & Snap Closure")
    axes[2].legend(frameon=False, fontsize=7.5, loc="upper right")
    for xi, (bv, av) in enumerate(zip(b_p90, a_p90)):
        axes[2].text(xi - w / 2, bv + 3.0, f"{bv:.1f}", ha="center", fontsize=7.3)
        axes[2].text(xi + w / 2, av + 3.0, f"{av:.1f}", ha="center", fontsize=7.3)

    fig.suptitle("Version 1 Proof (Part 1 Extraction): CRS Bias, Wet-Edge Capture & Snap Adherence", fontsize=11.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    f1 = FIG_DIR / "v1_before_after_part1_extraction.png"
    fig.savefig(f1, dpi=300, bbox_inches="tight")
    plt.close(fig)
    generated.append(f1)

    # ---- Figure 2: Part 2 Morphometrics & Dynamics Before vs After ----
    p2_b, p2_a = before["part2"], after["part2"]
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.8), dpi=300)

    # Panel A: Scale-Invariance (Narrow 40 m floors + Width error)
    cats_a = ["Offset\n(m/10)", "B_Smooth\n(m/10)", "T_Smooth\n(m/100)"]
    b_n = p2_b["narrow_river_40m"]
    a_n = p2_a["narrow_river_40m"]
    vals_bn = [b_n["opt_offset_m"] / 10.0, b_n["opt_b_smooth_m"] / 10.0, b_n["opt_t_smooth_m"] / 100.0]
    vals_an = [a_n["opt_offset_m"] / 10.0, a_n["opt_b_smooth_m"] / 10.0, a_n["opt_t_smooth_m"] / 100.0]
    xa = np.arange(len(cats_a))
    axes[0].bar(xa - w / 2, vals_bn, w, label="Before (Mega-River Floors)", color="#ef4444")
    axes[0].bar(xa + w / 2, vals_an, w, label="After (V1 W-Scaled)", color="#10b981")
    axes[0].set_xticks(xa)
    axes[0].set_xticklabels(cats_a)
    axes[0].set_ylabel("Scaled Morphometry Parameter")
    axes[0].set_title("A. Narrow 40 m River Scale-Invariance")
    axes[0].legend(frameon=False, fontsize=7.5)

    # Panel B: 45N Web Mercator Width & Migration Bias (%)
    b_wm, a_wm = p2_b["high_lat_45n_web_mercator"], p2_a["high_lat_45n_web_mercator"]
    b_fr, a_fr = p2_b["two_epoch_and_omega"], p2_a["two_epoch_and_omega"]
    cats_b = ["45N Width\nBias (%)", "45N Shift\nBias (%)", "Frac-Date\nEPR Bias (%)"]
    vb = [b_wm["width_bias_pct"], b_wm["shift_bias_pct"], b_fr["fractional_epr_bias_pct"]]
    va = [a_wm["width_bias_pct"], a_wm["shift_bias_pct"], a_fr["fractional_epr_bias_pct"]]
    xb = np.arange(len(cats_b))
    axes[1].bar(xb - w / 2, vb, w, label="Before (70b18a1)", color="#f97316")
    axes[1].bar(xb + w / 2, va, w, label="After (V1 Auto-UTM + Exact Dates)", color="#0284c7")
    axes[1].set_xticks(xb)
    axes[1].set_xticklabels(cats_b)
    axes[1].set_ylabel("Systematic Measurement Bias (%)")
    axes[1].set_title("B. Geodetic & Temporal Rate Bias Eliminated")
    axes[1].legend(frameon=False, fontsize=7.5)
    for xi, (v1, v2) in enumerate(zip(vb, va)):
        axes[1].text(xi - w / 2, v1 + 0.8, f"{v1:.1f}%", ha="center", fontsize=7.5)
        axes[1].text(xi + w / 2, v2 + 0.8, f"{v2:.1f}%", ha="center", fontsize=7.5)

    # Panel C: Yamuna & 2-Epoch Diagnostics
    b_y, a_y = p2_b["sample_data_yamuna"], p2_a["sample_data_yamuna"]
    cats_c = ["2-Epoch R2\nSuppressed (%)", "Narrowing High\nHazard (%)", "Omega 2.1 vs 2.2\nMax Diff (m)"]
    vc_b = [b_fr["two_epoch_lrr_r2_nan_pct"], b_y["narrowing_high_crit_hazard_pct"], b_fr["omega_tool21_vs_22_max_diff_m"]]
    vc_a = [a_fr["two_epoch_lrr_r2_nan_pct"], a_y["narrowing_high_crit_hazard_pct"], a_fr["omega_tool21_vs_22_max_diff_m"]]
    xc = np.arange(len(cats_c))
    axes[2].bar(xc - w / 2, vc_b, w, label="Before (70b18a1)", color="#dc2626")
    axes[2].bar(xc + w / 2, vc_a, w, label="After (V1 Hardened)", color="#059669")
    axes[2].set_xticks(xc)
    axes[2].set_xticklabels(cats_c)
    axes[2].set_ylabel("Percentage (%) or Discrepancy (m)")
    axes[2].set_title("C. Statistical Guardrails & Omega Parity")
    axes[2].legend(frameon=False, fontsize=7.5)

    fig.suptitle("Version 1 Proof (Part 2 Morphometrics & Dynamics): Scale Invariance, Auto-UTM & Statistical Hygiene", fontsize=11.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    f2 = FIG_DIR / "v1_before_after_part2_morphometrics.png"
    fig.savefig(f2, dpi=300, bbox_inches="tight")
    plt.close(fig)
    generated.append(f2)

    # ---- Figure 3: Part 3 Forecasting & Uncertainty Before vs After ----
    p3_b, p3_a = before["part3"], after["part3"]
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.8), dpi=300)

    # Panel A: Ghaghra Causal vs Leaky HistGBR + Spatial CV
    bg = p3_b.get("ghaghra_ayodhya", {})
    ag = p3_a.get("ghaghra_ayodhya", {})
    if bg and ag:
        m_lbls = ["Centerline\nRMSE (m)", "Width\nRMSE (m)", "Hausdorff\n(m)"]
        vb_g = [bg["histgbr_centerline_rmse_m"], bg["histgbr_width_rmse_m"], bg["histgbr_hausdorff_m"]]
        va_g = [ag["histgbr_centerline_rmse_m"], ag["histgbr_width_rmse_m"], ag["histgbr_hausdorff_m"]]
        xg = np.arange(len(m_lbls))
        axes[0].bar(xg - w / 2, vb_g, w, label=f"Before (Causal={bg['default_strict_causal']})", color="#f97316")
        axes[0].bar(xg + w / 2, va_g, w, label=f"After (V1 Causal={ag['default_strict_causal']})", color="#2563eb")
        axes[0].set_xticks(xg)
        axes[0].set_xticklabels(m_lbls)
        axes[0].set_ylabel("Ghaghra Holdout Error (m)")
        axes[0].set_title("A. Ghaghra Leaky vs. V1 Strict-Causal Holdout")
        axes[0].legend(frameon=False, fontsize=7.5)

        # Panel B: 2030 -> 2040 -> 2050 Uncertainty Buffer Growth (No 1.30 Freeze!)
        yrs_h = [2030, 2040, 2050]
        hb = [bg["buf95_2030_m"], bg["buf95_2040_m"], bg["buf95_2050_m"]]
        ha = [ag["buf95_2030_m"], ag["buf95_2040_m"], ag["buf95_2050_m"]]
        axes[1].plot(yrs_h, hb, "o--", lw=2.0, color="#dc2626", label="Before (Frozen >=13.2 yr @ 1.30)")
        axes[1].plot(yrs_h, ha, "s-", lw=2.2, color="#059669", label="After (V1 Adaptive Horizon Uncertainty)")
        axes[1].set_xticks(yrs_h)
        axes[1].set_ylim(min(hb) * 0.90, max(ha) * 1.12)
        axes[1].set_ylabel("95% CI Setback Buffer (m)")
        axes[1].set_title("B. Multi-Decadal Uncertainty Growth (2030–2050)")
        axes[1].legend(frameon=False, fontsize=7.5, loc="upper left")
        for yr, v1, v2 in zip(yrs_h, hb, ha):
            axes[1].text(yr, v1 - 48, f"{v1:.0f}m", ha="center", fontsize=7.5, color="#991b1b")
            axes[1].text(yr, v2 + 28, f"{v2:.0f}m", ha="center", fontsize=7.5, color="#065f46")

    # Panel C: Narrow 40 m River 100 m Floor Inflation Eliminated
    bnf = p3_b["narrow_river_40m_forecast"]
    anf = p3_a["narrow_river_40m_forecast"]
    cats_f = ["Pred Width\n2030 (m)", "Width\nRMSE (m)", "95% CI\nBuffer (m)"]
    vf_b = [bnf["pred_mean_width_2030_m"], bnf["histgbr_width_rmse_m"], bnf["buf95_2030_m"]]
    vf_a = [anf["pred_mean_width_2030_m"], anf["histgbr_width_rmse_m"], anf["buf95_2030_m"]]
    xf = np.arange(len(cats_f))
    axes[2].bar(xf - w / 2, vf_b, w, label="Before (100 m / 300 m Floors)", color="#ef4444")
    axes[2].bar(xf + w / 2, vf_a, w, label="After (V1 Scale-Relative)", color="#10b981")
    axes[2].axhline(40.0, color="#1e293b", ls=":", lw=1.2, label="True Width = 40 m")
    axes[2].set_xticks(xf)
    axes[2].set_xticklabels(cats_f)
    axes[2].set_ylabel("Meters (m)")
    axes[2].set_title("C. Narrow 40 m River Width & Setback Scaling")
    axes[2].legend(frameon=False, fontsize=7.2)

    fig.suptitle("Version 1 Proof (Part 3 Forecasting): Strict Causal ML, Growing CQR/Adaptive CI & Scale-Free Width", fontsize=11.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    f3 = FIG_DIR / "v1_before_after_part3_forecasting.png"
    fig.savefig(f3, dpi=300, bbox_inches="tight")
    plt.close(fig)
    generated.append(f3)

    # ---- Figure 4: Regenerated V1 Strict-Causal Ghaghra 6-Model Benchmark & Scaling ----
    if ag.get("benchmark_records") and ag.get("scaling_records"):
        df_b = pd.DataFrame(ag["benchmark_records"])
        df_s = pd.DataFrame(ag["scaling_records"])
        fig, axes = plt.subplots(1, 2, figsize=(14.5, 4.9), dpi=300)

        short_m = [
            m.replace("Persistence (Velocity Extrapolation)", "Persistence")
            .replace("Ridge Regression", "Ridge")
            .replace("Gradient Boosting (HistGBR)", "HistGBR")
            .replace("Kinematic Kalman Filter (KF)", "Kalman Filter")
            .replace("Multi-Layer Perceptron (MLP)", "MLP")
            for m in df_b["Model"]
        ]
        xm = np.arange(len(short_m))
        wm = 0.25
        bc = axes[0].bar(xm - wm, df_b["Centerline_RMSE_m"], wm, label="Centerline RMSE (m)", color="#2563eb")
        bw = axes[0].bar(xm, df_b["Width_RMSE_m"], wm, label="Width RMSE (m)", color="#f97316")
        bh = axes[0].bar(xm + wm, df_b["Hausdorff_Distance_m"], wm, label="Hausdorff Distance (m)", color="#7c3aed")
        if np.isfinite(ag.get("spatial_cv_rmse_m", float("nan"))):
            axes[0].axhline(ag["spatial_cv_rmse_m"], color="#059669", ls="--", lw=1.6, label=f"HistGBR Spatial-Block CV ({ag['spatial_cv_rmse_m']:.1f} m)")
        axes[0].set_xticks(xm)
        axes[0].set_xticklabels(short_m, fontsize=8.3, rotation=12, ha="right")
        axes[0].set_ylabel("Error (m)")
        axes[0].set_title("A. V1 Strict-Causal Ghaghra Holdout & Spatial CV")
        axes[0].set_ylim(0, float(df_b["Hausdorff_Distance_m"].max()) * 1.18)
        axes[0].legend(frameon=False, fontsize=7.5, loc="upper right")
        for bars in (bc, bw, bh):
            for bar in bars:
                axes[0].text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 30, f"{bar.get_height():.0f}", ha="center", va="bottom", fontsize=6.6)

        samp_k = df_s["Sample_Count"].to_numpy(dtype=float) / 1000.0
        l1 = axes[1].plot(samp_k, df_s["Centerline_RMSE_m"], "o-", lw=2.2, color="#2563eb", label="Centerline RMSE (m)")
        l2 = axes[1].plot(samp_k, df_s["Width_RMSE_m"], "s-", lw=2.2, color="#f97316", label="Width RMSE (m)")
        axes[1].set_xlabel("Training Sample Count (thousands, causal transitions)")
        axes[1].set_ylabel("RMSE (m)")
        axes[1].set_title("B. V1 Strict-Causal Ghaghra Data Scaling Curve (25%–100%)")
        axr = axes[1].twinx()
        axr.spines["top"].set_visible(False)
        l3 = axr.plot(samp_k, df_s["Centerline_R2"], "^--", lw=1.8, color="#059669", label="Centerline R2")
        axr.set_ylabel("Centerline R2", color="#059669")
        axr.grid(False)
        lines = l1 + l2 + l3
        axes[1].legend(lines, [ln.get_label() for ln in lines], frameon=False, fontsize=7.5, loc="center right")

        fig.suptitle("Version 1 Regenerated Ghaghra Causal ML Benchmark (668 Transects, 13 Epochs 2000–2024)", fontsize=11.5, fontweight="bold", y=1.02)
        fig.tight_layout()
        f4 = FIG_DIR / "v1_before_after_ghaghra_ml_and_scaling.png"
        fig.savefig(f4, dpi=300, bbox_inches="tight")
        plt.close(fig)
        generated.append(f4)

    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description="Version 1 Two-Phase Before/After Benchmark Suite")
    parser.add_argument("--phase", choices=["before", "after", "compare"], required=True)
    parser.add_argument("--compare", action="store_true", help="Also generate Before-vs-After comparison CSVs and figures")
    args = parser.parse_args()

    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    if args.phase in ("before", "after"):
        payload = {
            "phase": args.phase,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "part1": run_part1_benchmarks(),
            "part2": run_part2_benchmarks(),
            "part3": run_part3_benchmarks(),
        }
        out_json = BEFORE_JSON if args.phase == "before" else AFTER_JSON
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, default=str)
        print(f"Saved {args.phase} JSON -> {out_json}", flush=True)

        if args.phase == "before":
            _build_comparison_rows_part1(payload["part1"], None).to_csv(
                BENCH_DIR / "v1_before_after_part1_extraction.csv", index=False
            )
            _build_comparison_rows_part2(payload["part2"], None).to_csv(
                BENCH_DIR / "v1_before_after_part2_morphometrics.csv", index=False
            )
            _build_comparison_rows_part3(payload["part3"], None).to_csv(
                BENCH_DIR / "v1_before_after_part3_forecasting.csv", index=False
            )
            print("Saved Phase A baseline CSVs (awaiting Wave 1 merge for --phase after --compare).", flush=True)
            return

    if args.phase == "compare" or args.compare:
        if not BEFORE_JSON.exists() or not AFTER_JSON.exists():
            raise FileNotFoundError(f"Both {BEFORE_JSON} and {AFTER_JSON} must exist to run compare.")
        with open(BEFORE_JSON, "r", encoding="utf-8") as f:
            before = json.load(f)
        with open(AFTER_JSON, "r", encoding="utf-8") as f:
            after = json.load(f)

        _build_comparison_rows_part1(before["part1"], after["part1"]).to_csv(
            BENCH_DIR / "v1_before_after_part1_extraction.csv", index=False
        )
        _build_comparison_rows_part2(before["part2"], after["part2"]).to_csv(
            BENCH_DIR / "v1_before_after_part2_morphometrics.csv", index=False
        )
        _build_comparison_rows_part3(before["part3"], after["part3"]).to_csv(
            BENCH_DIR / "v1_before_after_part3_forecasting.csv", index=False
        )

        # Regenerate docs/benchmarks/benchmark_model_comparison.csv and data_scaling_curves.csv from After Ghaghra run
        gh = after["part3"].get("ghaghra_ayodhya", {})
        if gh.get("benchmark_records"):
            pd.DataFrame(gh["benchmark_records"]).to_csv(BENCH_DIR / "benchmark_model_comparison.csv", index=False)
        if gh.get("scaling_records"):
            pd.DataFrame(gh["scaling_records"]).to_csv(BENCH_DIR / "data_scaling_curves.csv", index=False)

        figs = generate_before_after_figures(before, after)
        for fp in figs:
            print(f"Generated figure: {fp.relative_to(REPO_ROOT)} ({fp.stat().st_size:,} bytes)", flush=True)


if __name__ == "__main__":
    main()
