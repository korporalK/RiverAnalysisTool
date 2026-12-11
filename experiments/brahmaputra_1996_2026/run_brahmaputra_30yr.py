#!/usr/bin/env python3
"""Resumable, zero-imagery-accumulation 30-year Brahmaputra runner (1996-2025)."""

from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
import gc
import json
import logging
import os
import shutil
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

CONFIG_PATH = REPO_ROOT / "experiments" / "global_v1_full_rivers" / "configs" / "brahmaputra.yaml"
EXCLUSION_PATH = REPO_ROOT / "rivers" / "brahmaputra_jamuna" / "negative_control_masks.geojson"
OUT_ROOT = REPO_ROOT / "outputs" / "brahmaputra_1996_2026"
TILES_ROOT = REPO_ROOT / "data" / "tiles" / "brahmaputra_1996_2026"
DEM_CACHE_DIR = REPO_ROOT / "data" / "dem" / "brahmaputra_copernicus_glo30"
DEM_VRT_PATH = REPO_ROOT / "data" / "dem" / "brahmaputra_copernicus_glo30.vrt"
ANNUAL_LAYERS = (
    "Annual_River_Polygons",
    "Annual_Left_Banks",
    "Annual_Right_Banks",
    "Annual_Centerlines",
)


def _free_disk_gb(anchor: Path) -> float:
    probe = anchor
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(str(probe))
    return usage.free / (1024.0 ** 3)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _year_profile(year: int) -> Dict[str, Any]:
    if year < 2016:
        era = "Landsat 5/7" if year <= 2012 else "Landsat 8/7"
    elif year == 2016:
        era = "Landsat 8/7 (30m)"
    else:
        era = "Sentinel-2 + LS"

    if year <= 2016:
        return {
            "era": era,
            "sensor_type": "Landsat",
            "target_resolution_m": 30.0,
            "max_dates": 6 if year == 2012 else 5,
            "min_scenes_early_stop": 3 if year == 2012 else 2,
        }
    return {
        "era": era,
        "sensor_type": "Auto (Sentinel-2 >=2016, Landsat <2016)",
        "target_resolution_m": 20.0,
        "max_dates": 5,
        "min_scenes_early_stop": 1,
    }


def _ensure_local_dem_vrt(
    cfg: Any,
    cache_dir: Path = DEM_CACHE_DIR,
    vrt_path: Path = DEM_VRT_PATH,
    max_workers: int = 8,
) -> Optional[str]:
    """Pre-cache Copernicus GLO-30 DEM tiles along the corridor and build a local VRT."""
    from osgeo import gdal
    from shapely.ops import linemerge, unary_union
    from river_analysis._terrain import (
        download_copernicus_tile,
        get_copernicus_tile_id,
        get_tiles_along_polyline,
    )
    from river_analysis.io import read_vector

    gdal.UseExceptions()
    cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
    vl = read_vector(cl_path, target_crs="EPSG:4326")
    geoms = [g for g in vl.geometries if g is not None and not g.is_empty]
    if not geoms:
        return None
    guide_wgs = unary_union(geoms)
    if hasattr(guide_wgs, "geoms"):
        guide_wgs = linemerge(guide_wgs)

    tiles = get_tiles_along_polyline(guide_wgs, buffer_deg=0.08)
    if not tiles:
        return None

    cache_dir.mkdir(parents=True, exist_ok=True)
    specs = [get_copernicus_tile_id(lat_f, lon_f) for lat_f, lon_f in tiles]

    def _fetch_one(spec: tuple[str, str]) -> Optional[str]:
        tid, url = spec
        return download_copernicus_tile(tid, url, str(cache_dir))

    tile_files: List[str] = []
    with ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), len(specs)))) as pool:
        for res in pool.map(_fetch_one, specs):
            if res and os.path.isfile(res):
                tile_files.append(res)

    if not tile_files:
        return None

    tile_files = sorted(set(tile_files))
    vrt_path.parent.mkdir(parents=True, exist_ok=True)
    max_tile_mtime = max(os.path.getmtime(p) for p in tile_files)
    if vrt_path.is_file() and vrt_path.stat().st_mtime >= max_tile_mtime and vrt_path.stat().st_size > 0:
        return str(vrt_path)

    tmp_vrt = vrt_path.with_name(f"{vrt_path.name}.tmp.{os.getpid()}.vrt")
    ds = gdal.BuildVRT(str(tmp_vrt), tile_files)
    if ds is None:
        return None
    ds.FlushCache()
    ds = None
    os.replace(tmp_vrt, vrt_path)
    return str(vrt_path)


def merge_completed_years(
    out_root: Path,
    start_year: int,
    end_year: int,
    out_gpkg: Optional[Path] = None,
) -> Optional[Path]:
    """Merge completed annual GeoPackages into one multi-epoch GeoPackage for Tools 2/3."""
    from river_analysis.io import read_vector, write_vector

    year_gpkgs: List[tuple[int, Path]] = []
    for yr in range(int(start_year), int(end_year) + 1):
        yr_dir = out_root / str(yr)
        gpkg_path = yr_dir / f"brahmaputra_{yr}.gpkg"
        meta_path = yr_dir / f"brahmaputra_{yr}_meta.json"
        if _is_completed_ok(gpkg_path, meta_path) is not None:
            year_gpkgs.append((yr, gpkg_path))

    if not year_gpkgs:
        print(f"[MERGE] No completed years found in {start_year}-{end_year}.", flush=True)
        return None

    target_gpkg = out_gpkg or (out_root / f"brahmaputra_{start_year}_{end_year}_merged.gpkg")
    tmp_gpkg = target_gpkg.with_name(f"{target_gpkg.stem}.tmp.{os.getpid()}.gpkg")
    if tmp_gpkg.exists():
        tmp_gpkg.unlink()

    ref_crs = None
    counts: Dict[str, int] = {}
    for layer_name in ANNUAL_LAYERS:
        geoms_all: List[Any] = []
        recs_all: List[Dict[str, Any]] = []
        for yr, gp in year_gpkgs:
            try:
                vl = read_vector(str(gp), layer=layer_name, target_crs=ref_crs)
            except Exception as exc:
                print(f"[MERGE][WARN] Skipping {gp.name}/{layer_name}: {exc}", flush=True)
                continue
            if ref_crs is None and vl.crs is not None:
                ref_crs = vl.crs
            for g, r in zip(vl.geometries, vl.records):
                if g is None or g.is_empty:
                    continue
                rec = dict(r)
                rec.setdefault("Year", int(yr))
                rec.setdefault("Date", f"15/10/{yr}")
                geoms_all.append(g)
                recs_all.append(rec)
        if not geoms_all:
            raise RuntimeError(f"Merged layer {layer_name} has 0 geometries across {len(year_gpkgs)} year(s).")
        write_vector(str(tmp_gpkg), geoms_all, recs_all, crs=ref_crs, layer=layer_name)
        counts[layer_name] = len(geoms_all)

    os.replace(tmp_gpkg, target_gpkg)
    print(
        f"[MERGE] Consolidated {len(year_gpkgs)} year(s) ({year_gpkgs[0][0]}-{year_gpkgs[-1][0]}) -> "
        f"{target_gpkg} | counts={counts}",
        flush=True,
    )
    return target_gpkg


def _is_completed_ok(gpkg_path: Path, meta_path: Path) -> Optional[Dict[str, Any]]:
    if not gpkg_path.is_file() or not meta_path.is_file():
        return None
    try:
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        if str(payload.get("status", "")).lower() == "ok":
            return payload
    except Exception:
        return None
    return None


def _write_progress(out_root: Path, records: Dict[int, Dict[str, Any]], start_year: int, end_year: int) -> None:
    ordered = [records[y] for y in range(start_year, end_year + 1) if y in records]
    done_cnt = sum(1 for r in ordered if r.get("status") == "ok")
    err_cnt = sum(1 for r in ordered if r.get("status") in ("error", "qa_failed"))
    run_cnt = sum(1 for r in ordered if r.get("status") == "running")
    free_gb = round(_free_disk_gb(out_root), 2)
    total_gpkg_mb = round(sum(float(r.get("gpkg_mb") or 0.0) for r in ordered), 2)

    summary = {
        "river_id": "brahmaputra",
        "start_year": int(start_year),
        "end_year": int(end_year),
        "updated_utc": _utc_now(),
        "completed_years": done_cnt,
        "running_years": run_cnt,
        "error_years": err_cnt,
        "total_years": len(ordered),
        "total_gpkg_mb": total_gpkg_mb,
        "free_disk_gb": free_gb,
        "years": ordered,
    }
    _atomic_write_text(out_root / "PROGRESS.json", json.dumps(summary, indent=2))

    lines = [
        f"# Brahmaputra {len(ordered)}-Year Extraction Progress (`{start_year}-{end_year}`)",
        "",
        f"- **Updated (UTC):** `{summary['updated_utc']}`",
        f"- **Completed:** `{done_cnt}/{len(ordered)}` | **Running:** `{run_cnt}` | **Errors:** `{err_cnt}`",
        f"- **Accumulated Outputs (`*.gpkg`):** `{total_gpkg_mb:.2f} MB` | **Free Disk Space:** `{free_gb:.2f} GB`",
        "",
        "| Year | Era | Res (m) | Status | Wall (min) | GPKG (MB) | Area (km2) | LB / RB (km) | Cross | Free Disk (GB) |",
        "|---:|---|---:|---|---:|---:|---:|---|---:|---:|",
    ]
    for r in ordered:
        wall_min = f"{float(r['wall_seconds']) / 60.0:.1f}" if r.get("wall_seconds") is not None else "-"
        gpkg_mb = f"{float(r['gpkg_mb']):.2f}" if r.get("gpkg_mb") is not None else "-"
        area_km2 = f"{float(r['area_km2']):.1f}" if r.get("area_km2") is not None else "-"
        lb_km = r.get("lb_km")
        rb_km = r.get("rb_km")
        lb_rb = f"{float(lb_km):.1f} / {float(rb_km):.1f}" if (lb_km is not None and rb_km is not None) else "-"
        cross = str(r.get("cross_intersections")) if r.get("cross_intersections") is not None else "-"
        fg = f"{float(r['free_gb']):.1f}" if r.get("free_gb") is not None else "-"
        lines.append(
            f"| {r['year']} | {r['era']} | {int(float(r['res_m']))} | {r['status']} | "
            f"{wall_min} | {gpkg_mb} | {area_km2} | {lb_rb} | {cross} | {fg} |"
        )
    lines.append("")
    _atomic_write_text(out_root / "PROGRESS.md", "\n".join(lines))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run multi-year Brahmaputra bankline extraction (default: 1996-2025).")
    p.add_argument("--start-year", type=int, default=1996, help="First season year (default: 1996)")
    p.add_argument("--end-year", type=int, default=2025, help="Last season year (default: 2025)")
    p.add_argument("--parallel-years", type=int, default=5, help="Max simultaneous year worker processes (default: 5)")
    p.add_argument("--max-pc-years", type=int, default=3, help="Max simultaneous Planetary Computer (<=2016) processes (default: 3)")
    p.add_argument("--max-s2-years", type=int, default=2, help="Max simultaneous Element84 S2 (>=2017) processes (default: 2)")
    p.add_argument("--max-tile-workers", type=int, default=5, help="Parallel tile workers per year process (default: 5)")
    p.add_argument("--max-workers", type=int, default=5, help="Parallel COG band/vectorize workers per tile (default: 5)")
    p.add_argument("--min-free-gb", type=float, default=15.0, help="Abort safely below free disk GB (default: 15.0)")
    p.add_argument("--min-area-km2", type=float, default=2000.0, help="QA floor for corridor water polygon area (km2)")
    p.add_argument("--max-seg-km", type=float, default=80.0, help="QA warning ceiling for max bankline segment jump (km)")
    p.add_argument("--keep-tiles", action="store_true", help="Retain temporary tile cache after year completion")
    p.add_argument("--write-intermediate", action="store_true", help="Write Step1/Step2/Step5 intermediate GPKG layers")
    p.add_argument(
        "--auto-merge",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Merge completed annual GPKGs into a single multi-epoch GPKG when finished (default: True)",
    )
    p.add_argument("--merge-only", action="store_true", help="Only merge already-completed annual GPKGs and exit")
    p.add_argument("--skip-dem-cache", action="store_true", help="Skip local Copernicus DEM caching and use config VRT")
    p.add_argument("--force", action="store_true", help="Re-run years even if GPKG and status=='ok' meta exist")
    return p


def _run_single_year_worker(job: Dict[str, Any]) -> Dict[str, Any]:
    """Windows-spawn-safe worker executing extraction for a single epoch year."""
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))

    from river_analysis.config import load_river_config
    from river_analysis.extraction import extract_banklines

    yr = int(job["year"])
    prof = _year_profile(yr)
    yr_dir = OUT_ROOT / str(yr)
    yr_tiles = TILES_ROOT / str(yr)
    gpkg_path = yr_dir / f"brahmaputra_{yr}.gpkg"
    meta_path = yr_dir / f"brahmaputra_{yr}_meta.json"
    log_path = yr_dir / f"run_{yr}.log"

    yr_dir.mkdir(parents=True, exist_ok=True)
    yr_tiles.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for h in list(root_logger.handlers):
        root_logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    fh = logging.FileHandler(str(log_path), mode="w", encoding="utf-8")
    fh.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    )
    root_logger.addHandler(fh)

    t0 = time.perf_counter()
    started = _utc_now()
    cfg = load_river_config(str(job["config_path"]))
    local_dem_vrt = job.get("dem_path")
    keep_tiles = bool(job.get("keep_tiles", False))
    write_intermediate = bool(job.get("write_intermediate", False))
    max_tile_workers = int(job["max_tile_workers"])
    max_workers = int(job["max_workers"])
    excl_arg = job.get("excl_arg")
    min_area_km2 = float(job.get("min_area_km2", 2000.0))
    max_seg_km = float(job.get("max_seg_km", 80.0))

    try:
        res = extract_banklines(
            river_config=cfg,
            source_mode="nogee_stac",
            start_year=yr,
            end_year=yr,
            sensor_type=str(prof["sensor_type"]),
            out_path=str(gpkg_path),
            tiles_dir=str(yr_tiles),
            dem_path=local_dem_vrt,
            use_dem_barrier=True,
            relief_mode="hand",
            barrier_relief_m=30.0,
            tile_length_km=50.0,
            overlap_km=5.0,
            corridor_chunk_km=1000.0,
            early_stop_coverage_pct=99.0,
            min_scenes_early_stop=int(prof["min_scenes_early_stop"]),
            max_dates=int(prof["max_dates"]),
            target_resolution_m=float(prof["target_resolution_m"]),
            raster_storage_mode="stream_cleanup",
            metric_crs_mode="dynamic_utm",
            write_intermediate_layers=write_intermediate,
            max_tile_workers=max_tile_workers,
            max_workers=max_workers,
            exclusion_polygons=excl_arg,
        )
        wall_s = round(time.perf_counter() - t0, 2)
        qa = (res.qa_reports or {}).get(yr) or {}
        gpkg_mb = round(gpkg_path.stat().st_size / (1024.0 ** 2), 3) if gpkg_path.is_file() else 0.0

        area_km2 = float(qa.get("area_utm_km2") or 0.0)
        max_seg_m = max(
            float((qa.get("qa_left") or {}).get("max_seg_len_m") or 0.0),
            float((qa.get("qa_right") or {}).get("max_seg_len_m") or 0.0),
        )
        cross = int(qa.get("cross_bank_intersections") or 0)
        qa_flags: List[str] = []
        if area_km2 < min_area_km2:
            qa_flags.append(f"low_area:{area_km2:.1f}<{min_area_km2:.1f}km2")
        if max_seg_m > max_seg_km * 1000.0:
            qa_flags.append(f"huge_jump:{max_seg_m/1000.0:.1f}>{max_seg_km:.1f}km")
        if cross > 0:
            qa_flags.append(f"cross_bank:{cross}")

        status = "qa_failed" if area_km2 < min_area_km2 else "ok"
        if status == "ok" and not keep_tiles and yr_tiles.exists():
            shutil.rmtree(yr_tiles, ignore_errors=True)
        free_after = _free_disk_gb(OUT_ROOT)

        payload = {
            "river_id": "brahmaputra",
            "year": yr,
            "era": prof["era"],
            "status": status,
            "qa_flags": qa_flags,
            "started_utc": started,
            "finished_utc": _utc_now(),
            "wall_seconds": wall_s,
            "gpkg_mb": gpkg_mb,
            "tiles_deleted": (status == "ok" and not keep_tiles),
            "free_gb_after": round(free_after, 2),
            "params": {
                "source_mode": "nogee_stac",
                "sensor_type": prof["sensor_type"],
                "raster_storage_mode": "stream_cleanup",
                "target_resolution_m": prof["target_resolution_m"],
                "max_dates": prof["max_dates"],
                "min_scenes_early_stop": prof["min_scenes_early_stop"],
                "max_tile_workers": max_tile_workers,
                "max_workers": max_workers,
                "use_dem_barrier": True,
                "dem_path": local_dem_vrt,
                "relief_mode": "hand",
                "barrier_relief_m": 30.0,
                "write_intermediate_layers": write_intermediate,
            },
            "metadata": res.metadata,
            "qa_summary": qa,
        }
        _atomic_write_text(meta_path, json.dumps(payload, indent=2, default=str))
        return {
            "year": yr,
            "status": status,
            "qa_flags": qa_flags,
            "wall_seconds": wall_s,
            "gpkg_mb": round(gpkg_mb, 2),
            "area_km2": qa.get("area_utm_km2"),
            "lb_km": (qa.get("qa_left") or {}).get("utm_len_km"),
            "rb_km": (qa.get("qa_right") or {}).get("utm_len_km"),
            "cross_intersections": qa.get("cross_bank_intersections"),
            "free_gb": round(free_after, 2),
            "error_summary": (", ".join(qa_flags) if status == "qa_failed" else None),
        }
    except Exception as exc:
        wall_s = round(time.perf_counter() - t0, 2)
        free_after = _free_disk_gb(OUT_ROOT)
        err_payload = {
            "river_id": "brahmaputra",
            "year": yr,
            "era": prof["era"],
            "status": "error",
            "started_utc": started,
            "finished_utc": _utc_now(),
            "wall_seconds": wall_s,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }
        _atomic_write_text(meta_path, json.dumps(err_payload, indent=2, default=str))
        return {
            "year": yr,
            "status": "error",
            "wall_seconds": wall_s,
            "gpkg_mb": None,
            "area_km2": None,
            "lb_km": None,
            "rb_km": None,
            "cross_intersections": None,
            "free_gb": round(free_after, 2),
            "error_summary": f"{type(exc).__name__}: {exc}",
        }
    finally:
        root_logger.removeHandler(fh)
        try:
            fh.close()
        except Exception:
            pass
        gc.collect()


def run_sequence(args: argparse.Namespace) -> int:
    from river_analysis.config import load_river_config

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    if not args.keep_tiles:
        TILES_ROOT.mkdir(parents=True, exist_ok=True)

    records: Dict[int, Dict[str, Any]] = {}
    for yr in range(int(args.start_year), int(args.end_year) + 1):
        prof = _year_profile(yr)
        yr_dir = OUT_ROOT / str(yr)
        gpkg_path = yr_dir / f"brahmaputra_{yr}.gpkg"
        meta_path = yr_dir / f"brahmaputra_{yr}_meta.json"
        existing = None if args.force else _is_completed_ok(gpkg_path, meta_path)
        if existing:
            qa = existing.get("qa_summary") or {}
            records[yr] = {
                "year": yr,
                "era": prof["era"],
                "res_m": prof["target_resolution_m"],
                "status": "ok",
                "wall_seconds": existing.get("wall_seconds"),
                "gpkg_mb": round(gpkg_path.stat().st_size / (1024.0 ** 2), 2),
                "area_km2": qa.get("area_utm_km2"),
                "lb_km": (qa.get("qa_left") or {}).get("utm_len_km"),
                "rb_km": (qa.get("qa_right") or {}).get("utm_len_km"),
                "cross_intersections": qa.get("cross_bank_intersections"),
                "free_gb": round(_free_disk_gb(OUT_ROOT), 2),
            }
        else:
            records[yr] = {
                "year": yr,
                "era": prof["era"],
                "res_m": prof["target_resolution_m"],
                "status": "pending",
                "wall_seconds": None,
                "gpkg_mb": None,
                "area_km2": None,
                "lb_km": None,
                "rb_km": None,
                "cross_intersections": None,
                "free_gb": None,
            }

    _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
    if args.merge_only:
        merge_completed_years(OUT_ROOT, args.start_year, args.end_year)
        return 0

    cfg = load_river_config(str(CONFIG_PATH))
    local_dem_vrt: Optional[str] = None
    if not args.skip_dem_cache:
        print("[DEM] Ensuring local Copernicus GLO-30 DEM cache & VRT...", flush=True)
        local_dem_vrt = _ensure_local_dem_vrt(cfg, max_workers=max(4, int(args.max_workers)))
        print(f"[DEM] Using DEM VRT: {local_dem_vrt or 'config fallback'}", flush=True)
    excl_arg = str(EXCLUSION_PATH) if EXCLUSION_PATH.is_file() else None

    pending: List[int] = []
    for yr in range(int(args.start_year), int(args.end_year) + 1):
        if records[yr]["status"] == "ok":
            print(f"[SKIP] {yr} already completed -> outputs/brahmaputra_1996_2026/{yr}/", flush=True)
        else:
            pending.append(yr)

    def _make_job(yr: int) -> Dict[str, Any]:
        return {
            "year": yr,
            "config_path": str(CONFIG_PATH),
            "dem_path": local_dem_vrt,
            "excl_arg": excl_arg,
            "max_tile_workers": int(args.max_tile_workers),
            "max_workers": int(args.max_workers),
            "keep_tiles": bool(args.keep_tiles),
            "write_intermediate": bool(args.write_intermediate),
            "min_area_km2": float(args.min_area_km2),
            "max_seg_km": float(args.max_seg_km),
        }

    def _record_result(res_dict: Dict[str, Any]) -> bool:
        yr = int(res_dict["year"])
        status = str(res_dict["status"])
        records[yr].update(
            {
                "status": status,
                "wall_seconds": res_dict.get("wall_seconds"),
                "gpkg_mb": res_dict.get("gpkg_mb"),
                "area_km2": res_dict.get("area_km2"),
                "lb_km": res_dict.get("lb_km"),
                "rb_km": res_dict.get("rb_km"),
                "cross_intersections": res_dict.get("cross_intersections"),
                "free_gb": res_dict.get("free_gb"),
            }
        )
        _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
        wall_m = float(res_dict.get("wall_seconds") or 0.0) / 60.0
        if status == "ok":
            flags_note = f" | flags={res_dict.get('qa_flags')}" if res_dict.get("qa_flags") else ""
            print(
                f"[OK] {yr} | wall={wall_m:.1f}min | gpkg={res_dict.get('gpkg_mb', 0):.2f}MB | "
                f"area={res_dict.get('area_km2', '?')}km2 | cross={res_dict.get('cross_intersections', '?')} | "
                f"free={res_dict.get('free_gb', '?')}GB{flags_note}",
                flush=True,
            )
            return False
        tag = "QA_FAIL" if status == "qa_failed" else "ERROR"
        print(
            f"[{tag}] {yr} | wall={wall_m:.1f}min | {res_dict.get('error_summary') or 'unknown error'}",
            flush=True,
        )
        return True

    had_error = False
    par_years = max(1, int(args.parallel_years))
    if par_years <= 1 or len(pending) <= 1:
        for yr in pending:
            free_before = _free_disk_gb(OUT_ROOT)
            if free_before < float(args.min_free_gb):
                print(
                    f"[ABORT] {yr} free disk {free_before:.2f} GB < safety threshold {args.min_free_gb:.2f} GB",
                    flush=True,
                )
                records[yr]["status"] = "aborted_low_disk"
                records[yr]["free_gb"] = round(free_before, 2)
                _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
                return 2
            prof = _year_profile(yr)
            records[yr]["status"] = "running"
            records[yr]["free_gb"] = round(free_before, 2)
            _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
            print(
                f"[DISPATCH] {yr} | era={prof['era']} | res={prof['target_resolution_m']}m | "
                f"tile_workers={args.max_tile_workers} | workers={args.max_workers} | free={free_before:.2f}GB",
                flush=True,
            )
            if _record_result(_run_single_year_worker(_make_job(yr))):
                had_error = True
    else:
        pc_queue: List[int] = [y for y in pending if y <= 2016]
        s2_queue: List[int] = [y for y in pending if y >= 2017]
        max_pc = max(1, min(par_years, int(args.max_pc_years)))
        max_s2 = max(1, min(par_years, int(args.max_s2_years)))
        active_futs: Dict[Any, tuple[int, str]] = {}
        active_pc = 0
        active_s2 = 0
        prefer_s2 = True
        low_disk_abort = False

        print(
            f"[POOL] Launching dual-provider ProcessPoolExecutor (parallel_years={par_years}, "
            f"max_pc={max_pc}, max_s2={max_s2}, tile_workers={args.max_tile_workers}, workers={args.max_workers}) "
            f"for {len(pending)} pending year(s) ({len(pc_queue)} Landsat + {len(s2_queue)} S2).",
            flush=True,
        )

        with ProcessPoolExecutor(max_workers=par_years) as pool:
            while pc_queue or s2_queue or active_futs:
                while not low_disk_abort and len(active_futs) < par_years:
                    eff_max_pc = max_pc if (pc_queue and s2_queue) else par_years
                    eff_max_s2 = max_s2 if (pc_queue and s2_queue) else par_years
                    can_pc = bool(pc_queue) and (active_pc < eff_max_pc)
                    can_s2 = bool(s2_queue) and (active_s2 < eff_max_s2)
                    if not can_pc and not can_s2:
                        break
                    if can_s2 and (prefer_s2 or not can_pc):
                        yr = s2_queue.pop(0)
                        provider = "s2"
                        prefer_s2 = False
                    elif can_pc:
                        yr = pc_queue.pop(0)
                        provider = "pc"
                        prefer_s2 = True
                    else:
                        yr = s2_queue.pop(0)
                        provider = "s2"
                        prefer_s2 = False

                    free_before = _free_disk_gb(OUT_ROOT)
                    if free_before < float(args.min_free_gb):
                        print(
                            f"[ABORT] {yr} free disk {free_before:.2f} GB < safety threshold {args.min_free_gb:.2f} GB; "
                            "draining active workers...",
                            flush=True,
                        )
                        if provider == "pc":
                            pc_queue.insert(0, yr)
                        else:
                            s2_queue.insert(0, yr)
                        low_disk_abort = True
                        break

                    prof = _year_profile(yr)
                    records[yr]["status"] = "running"
                    records[yr]["free_gb"] = round(free_before, 2)
                    fut = pool.submit(_run_single_year_worker, _make_job(yr))
                    active_futs[fut] = (yr, provider)
                    if provider == "pc":
                        active_pc += 1
                    else:
                        active_s2 += 1
                    _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
                    print(
                        f"[DISPATCH] {yr} ({provider.upper()}) | era={prof['era']} | res={prof['target_resolution_m']}m | "
                        f"active={len(active_futs)}/{par_years} (pc={active_pc}, s2={active_s2}) | free={free_before:.2f}GB",
                        flush=True,
                    )

                if not active_futs:
                    break

                done_set, _ = wait(list(active_futs.keys()), return_when=FIRST_COMPLETED)
                for fut in done_set:
                    yr, provider = active_futs.pop(fut)
                    if provider == "pc":
                        active_pc = max(0, active_pc - 1)
                    else:
                        active_s2 = max(0, active_s2 - 1)
                    try:
                        res_dict = fut.result()
                    except Exception as exc:
                        res_dict = {
                            "year": yr,
                            "status": "error",
                            "wall_seconds": 0.0,
                            "free_gb": round(_free_disk_gb(OUT_ROOT), 2),
                            "error_summary": f"{type(exc).__name__}: {exc}",
                        }
                    if _record_result(res_dict):
                        had_error = True

        if low_disk_abort:
            free_now = round(_free_disk_gb(OUT_ROOT), 2)
            for rem_yr in pc_queue + s2_queue:
                records[rem_yr]["status"] = "aborted_low_disk"
                records[rem_yr]["free_gb"] = free_now
            _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
            return 2

    if args.auto_merge:
        merge_completed_years(OUT_ROOT, args.start_year, args.end_year)

    return 1 if had_error else 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_sequence(args)


if __name__ == "__main__":
    raise SystemExit(main())
