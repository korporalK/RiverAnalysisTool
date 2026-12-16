#!/usr/bin/env python3
"""Resumable, zero-imagery-accumulation 30-year Brahmaputra runner (1996-2025)."""

from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
import gc
import json
import logging
import multiprocessing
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
    p.add_argument("--config", type=str, default=str(CONFIG_PATH), help="RiverConfig YAML path override (or 'none' for guide-only auto-discovery)")
    p.add_argument("--guide", type=str, default=None, help="Optional guide polyline path when --config is 'none'")
    p.add_argument(
        "--source-mode",
        type=str,
        default="nogee_stac",
        choices=("nogee_stac", "local_tiles"),
        help="Input source mode (nogee_stac or local_tiles to reuse saved water masks)",
    )
    p.add_argument(
        "--auto-calibrate-regimes",
        type=str,
        default="auto",
        choices=("auto", "always", "off"),
        help="Dynamic geomorphic regime auto-discovery mode (auto, always, or off)",
    )
    p.add_argument("--max-chunk-workers", type=str, default="auto", help="Parallel chunk workers inside each year ('auto' or positive integer)")
    p.add_argument("--start-year", type=int, default=1996, help="First season year (default: 1996)")
    p.add_argument("--end-year", type=int, default=2025, help="Last season year (default: 2025)")
    p.add_argument("--parallel-years", type=str, default="auto", help="Max simultaneous year worker processes ('auto' or positive integer)")
    p.add_argument("--max-pc-years", type=str, default="auto", help="Max simultaneous Planetary Computer (<=2016) download slots ('auto' or positive integer)")
    p.add_argument("--max-s2-years", type=str, default="auto", help="Max simultaneous Element84 S2 (>=2017) download slots ('auto' or positive integer)")
    p.add_argument("--max-tile-workers", type=str, default="auto", help="Parallel tile workers per year process ('auto' or positive integer)")
    p.add_argument("--max-workers", type=str, default="auto", help="Parallel COG band/vectorize workers per tile ('auto' or positive integer)")
    p.add_argument("--min-free-gb", type=float, default=15.0, help="Abort safely below free disk GB (default: 15.0)")
    p.add_argument("--min-area-km2", type=float, default=2000.0, help="QA floor for corridor water polygon area (km2)")
    p.add_argument("--max-seg-km", type=float, default=80.0, help="QA warning ceiling for max bankline segment jump (km)")
    p.add_argument("--keep-tiles", action="store_true", help="Retain temporary tile cache after year completion")
    p.add_argument(
        "--keep-water-masks",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Archive compact 2-band (water, n_obs) GeoTIFFs + GDAL VRTs in outputs/<yr>/water_masks (default: True)",
    )
    p.add_argument(
        "--write-intermediate",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write Step1/Step2/Step5_Unpruned/Step5_Pruned intermediate GPKG layers (default: True)",
    )
    p.add_argument(
        "--auto-merge",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Merge completed annual GPKGs into a single multi-epoch GPKG when finished (default: True)",
    )
    p.add_argument("--merge-only", action="store_true", help="Only merge already-completed annual GPKGs and exit")
    p.add_argument("--skip-dem-cache", action="store_true", help="Skip local Copernicus DEM caching and use config VRT")
    p.add_argument("--out-root", type=str, default=None, help="Override output root directory (default: outputs/brahmaputra_1996_2026)")
    p.add_argument("--tiles-root", type=str, default=None, help="Override temporary tiles root directory (default: data/tiles/brahmaputra_1996_2026)")
    p.add_argument("--force", action="store_true", help="Re-run years even if GPKG and status=='ok' meta exist")
    return p


def _archive_water_masks_and_build_vrts(yr_tiles: Path, yr_dir: Path, yr: int) -> Dict[str, Any]:
    """Archive compact water-mask TIFFs/CSVs to ``yr_dir/water_masks`` and build per-EPSG VRTs."""
    from osgeo import gdal, osr

    gdal.UseExceptions()
    masks_dir = yr_dir / "water_masks"
    masks_dir.mkdir(parents=True, exist_ok=True)

    mask_tifs = sorted(
        p for p in yr_tiles.glob("*_masks.tif")
        if p.is_file() and "_tmp_masks" not in p.name.lower()
    )
    moved_tifs: List[Path] = []
    for src in mask_tifs:
        dst = masks_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.move(str(src), str(dst))
        moved_tifs.append(dst)

    for src_csv in sorted(yr_tiles.glob("*_nogee_stats.csv")):
        if src_csv.is_file():
            dst_csv = masks_dir / src_csv.name
            if src_csv.resolve() != dst_csv.resolve():
                shutil.move(str(src_csv), str(dst_csv))

    by_epsg: Dict[str, List[str]] = {}
    for tif_p in moved_tifs:
        epsg_key = "unknown"
        ds = gdal.Open(str(tif_p), gdal.GA_ReadOnly)
        if ds is not None:
            try:
                wkt = ds.GetProjection()
                if wkt:
                    epsg_num = None
                    try:
                        import pyproj

                        epsg_num = pyproj.CRS.from_wkt(wkt).to_epsg()
                    except Exception:
                        epsg_num = None
                    if epsg_num is None:
                        srs = osr.SpatialReference(wkt=wkt)
                        try:
                            srs.AutoIdentifyEPSG()
                        except Exception:
                            pass
                        code = srs.GetAuthorityCode("PROJCS") or srs.GetAuthorityCode(None)
                        if code:
                            epsg_num = int(code)
                    if epsg_num is not None:
                        epsg_key = str(epsg_num)
            finally:
                ds = None
        by_epsg.setdefault(epsg_key, []).append(str(tif_p))

    vrt_names: List[str] = []
    for epsg_key, tif_list in sorted(by_epsg.items()):
        vrt_path = masks_dir / f"brahmaputra_{yr}_water_mask_epsg{epsg_key}.vrt"
        tmp_vrt = masks_dir / f"{vrt_path.stem}.tmp.{os.getpid()}.vrt"
        opts = gdal.BuildVRTOptions(resolution="highest", resampleAlg="nearest")
        vds = gdal.BuildVRT(str(tmp_vrt), sorted(tif_list), options=opts)
        if vds is not None:
            vds.FlushCache()
            vds = None
            os.replace(tmp_vrt, vrt_path)
            vrt_names.append(vrt_path.name)

    total_bytes = sum(f.stat().st_size for f in masks_dir.rglob("*") if f.is_file())
    return {
        "water_masks_dir": str(masks_dir),
        "water_mask_tifs": len(moved_tifs),
        "water_masks_mb": round(total_bytes / (1024.0 ** 2), 3),
        "water_masks_vrts": vrt_names,
    }


def _run_single_year_worker(job: Dict[str, Any]) -> Dict[str, Any]:
    """Windows-spawn-safe worker executing extraction for a single epoch year."""
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))

    from river_analysis._resources import apply_worker_thread_limits
    from river_analysis.config import load_river_config
    from river_analysis.extraction import extract_banklines

    apply_worker_thread_limits(int(job.get("inner_threads", 2)))
    yr = int(job["year"])
    prof = _year_profile(yr)
    source_mode = str(job.get("source_mode") or "nogee_stac")
    out_root = Path(job.get("out_root") or OUT_ROOT)
    tiles_root = Path(job.get("tiles_root") or TILES_ROOT)
    yr_dir = out_root / str(yr)
    if source_mode == "local_tiles":
        if (tiles_root / str(yr)).is_dir():
            yr_tiles = tiles_root / str(yr)
        elif tiles_root.is_dir():
            yr_tiles = tiles_root
        else:
            yr_tiles = tiles_root / str(yr)
    else:
        yr_tiles = tiles_root / str(yr)
    gpkg_path = yr_dir / f"brahmaputra_{yr}.gpkg"
    meta_path = yr_dir / f"brahmaputra_{yr}_meta.json"
    log_path = yr_dir / f"run_{yr}.log"

    yr_dir.mkdir(parents=True, exist_ok=True)
    if source_mode != "local_tiles":
        yr_tiles.mkdir(parents=True, exist_ok=True)
    had_chunks_before = (yr_tiles / "chunks").exists() if source_mode == "local_tiles" else False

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
    cfg_arg = job.get("config_path")
    cfg = load_river_config(str(cfg_arg)) if cfg_arg else None
    guide_arg = job.get("guide_path")
    local_dem_vrt = job.get("dem_path")
    keep_tiles = bool(job.get("keep_tiles", False))
    keep_water_masks = bool(job.get("keep_water_masks", True))
    write_intermediate = bool(job.get("write_intermediate", True))
    storage_mode = "compact" if (keep_water_masks and source_mode != "local_tiles") else "stream_cleanup"
    max_tile_workers = int(job["max_tile_workers"])
    max_workers = int(job["max_workers"])
    max_chunk_workers = job.get("max_chunk_workers")
    download_semaphore = job.get("download_semaphore")
    phase_tracker = job.get("phase_tracker")
    auto_calibrate_regimes = str(job.get("auto_calibrate_regimes") or "auto")
    barrier_cache_dir = job.get("barrier_cache_dir")
    excl_arg = job.get("excl_arg")
    min_area_km2 = float(job.get("min_area_km2", 2000.0))
    max_seg_km = float(job.get("max_seg_km", 80.0))

    try:
        res = extract_banklines(
            guide_polyline=guide_arg,
            river_config=cfg,
            source_mode=source_mode,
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
            raster_storage_mode=storage_mode,
            metric_crs_mode="dynamic_utm",
            write_intermediate_layers=write_intermediate,
            max_tile_workers=max_tile_workers,
            max_workers=max_workers,
            exclusion_polygons=excl_arg,
            auto_calibrate_regimes=auto_calibrate_regimes,
            max_chunk_workers=max_chunk_workers,
            barrier_cache_dir=barrier_cache_dir,
            parallel_years=1,
            download_semaphore=download_semaphore,
            phase_tracker=phase_tracker,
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
        mask_info: Dict[str, Any] = {}
        if status == "ok" and source_mode != "local_tiles":
            if keep_water_masks:
                mask_info = _archive_water_masks_and_build_vrts(yr_tiles, yr_dir, yr)
            if not keep_tiles and yr_tiles.exists():
                shutil.rmtree(yr_tiles, ignore_errors=True)
        elif source_mode == "local_tiles" and not had_chunks_before and (yr_tiles / "chunks").exists():
            shutil.rmtree(yr_tiles / "chunks", ignore_errors=True)
        free_after = _free_disk_gb(out_root)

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
            "tiles_deleted": (status == "ok" and not keep_tiles and source_mode != "local_tiles"),
            "free_gb_after": round(free_after, 2),
            "water_masks_mb": mask_info.get("water_masks_mb"),
            "water_masks_vrts": mask_info.get("water_masks_vrts"),
            "params": {
                "config_path": str(job["config_path"]),
                "source_mode": source_mode,
                "sensor_type": prof["sensor_type"],
                "raster_storage_mode": storage_mode,
                "keep_water_masks": keep_water_masks,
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
        free_after = _free_disk_gb(out_root)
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
        if phase_tracker is not None:
            try:
                phase_tracker.pop(yr, None)
            except Exception:
                pass
        root_logger.removeHandler(fh)
        try:
            fh.close()
        except Exception:
            pass
        gc.collect()


def run_sequence(args: argparse.Namespace) -> int:
    from river_analysis._resources import (
        DynamicDispatchGovernor,
        apply_worker_thread_limits,
        compute_tail_chunk_workers,
        compute_worker_plan,
        get_worker_mp_context,
        make_process_pool,
        parse_auto_int,
    )
    from river_analysis.config import load_river_config

    out_root = Path(args.out_root).resolve() if getattr(args, "out_root", None) else OUT_ROOT
    tiles_root = Path(args.tiles_root).resolve() if getattr(args, "tiles_root", None) else TILES_ROOT

    raw_cfg_arg = getattr(args, "config", None)
    use_no_config = raw_cfg_arg is not None and str(raw_cfg_arg).strip().lower() in ("none", "null", "")
    config_path = None if use_no_config else (Path(raw_cfg_arg).resolve() if raw_cfg_arg else CONFIG_PATH)
    guide_override = str(Path(args.guide).resolve()) if getattr(args, "guide", None) else None
    source_mode = str(getattr(args, "source_mode", "nogee_stac") or "nogee_stac")
    out_root.mkdir(parents=True, exist_ok=True)
    if source_mode != "local_tiles" and not args.keep_tiles:
        tiles_root.mkdir(parents=True, exist_ok=True)

    records: Dict[int, Dict[str, Any]] = {}
    for yr in range(int(args.start_year), int(args.end_year) + 1):
        prof = _year_profile(yr)
        yr_dir = out_root / str(yr)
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
                "free_gb": round(_free_disk_gb(out_root), 2),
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

    _write_progress(out_root, records, args.start_year, args.end_year)
    if args.merge_only:
        merge_completed_years(out_root, args.start_year, args.end_year)
        return 0

    req_par_years = parse_auto_int(getattr(args, "parallel_years", "auto"))
    req_chunk_workers = parse_auto_int(getattr(args, "max_chunk_workers", "auto"))
    req_pc_dl = parse_auto_int(getattr(args, "max_pc_years", "auto"))
    req_s2_dl = parse_auto_int(getattr(args, "max_s2_years", "auto"))
    req_tile_workers = parse_auto_int(getattr(args, "max_tile_workers", "auto"))
    req_band_workers = parse_auto_int(getattr(args, "max_workers", "auto"))

    cfg = load_river_config(str(config_path)) if config_path else None
    local_dem_vrt: Optional[str] = None
    if not args.skip_dem_cache:
        if cfg is not None:
            print("[DEM] Ensuring local Copernicus GLO-30 DEM cache & VRT...", flush=True)
            local_dem_vrt = _ensure_local_dem_vrt(
                cfg,
                max_workers=max(4, int(req_band_workers if req_band_workers is not None else 4)),
            )
            print(f"[DEM] Using DEM VRT: {local_dem_vrt or 'config fallback'}", flush=True)
        elif DEM_VRT_PATH.is_file():
            local_dem_vrt = str(DEM_VRT_PATH)
            print(f"[DEM] Using cached DEM VRT: {local_dem_vrt}", flush=True)
        else:
            local_dem_vrt = "auto_vsicurl"
    excl_arg = str(EXCLUSION_PATH) if EXCLUSION_PATH.is_file() else None
    barrier_cache_dir = str(out_root / "_dem_barrier_cache")

    pending: List[int] = []
    for yr in range(int(args.start_year), int(args.end_year) + 1):
        if records[yr]["status"] == "ok":
            print(f"[SKIP] {yr} already completed -> {out_root / str(yr)}/", flush=True)
        else:
            pending.append(yr)

    rep_res_m = (
        max(float(_year_profile(y)["target_resolution_m"]) for y in pending)
        if pending and all(y <= 2016 for y in pending)
        else 20.0
    )
    plan = compute_worker_plan(
        n_years=max(1, len(pending)),
        n_chunks=4,
        source_mode=source_mode,
        target_resolution_m=rep_res_m,
        work_dir=str(out_root),
        requested_parallel_years=req_par_years,
        requested_chunk_workers=req_chunk_workers,
        requested_pc_downloads=req_pc_dl,
        requested_s2_downloads=req_s2_dl,
        requested_tile_workers=req_tile_workers,
        requested_band_workers=req_band_workers,
    )
    print(
        f"[RESOURCES] CPU={plan.hw.physical_cores}P/{plan.hw.logical_cores}L | "
        f"RAM={plan.hw.available_ram_gb:.1f}/{plan.hw.total_ram_gb:.1f}GB | "
        f"plan: parallel_years={plan.parallel_years}, chunk_workers={plan.chunk_workers}, "
        f"dl_slots=(pc={plan.max_pc_downloads}, s2={plan.max_s2_downloads}), "
        f"tile_workers={plan.tile_workers}, band_workers={plan.band_workers}, "
        f"inner_threads={plan.inner_threads}",
        flush=True,
    )

    par_years = int(plan.parallel_years)
    eff_tile_workers = int(plan.tile_workers)
    eff_band_workers = int(plan.band_workers)

    def _make_job(
        yr: int,
        chunk_workers_override: Optional[int] = None,
        inner_threads_override: Optional[int] = None,
        tile_workers_override: Optional[int] = None,
        band_workers_override: Optional[int] = None,
        dl_semaphore: Optional[Any] = None,
        phase_tracker: Optional[Any] = None,
    ) -> Dict[str, Any]:
        eff_cw = (
            int(req_chunk_workers)
            if req_chunk_workers is not None
            else int(chunk_workers_override if chunk_workers_override is not None else plan.chunk_workers)
        )
        eff_it = int(inner_threads_override if inner_threads_override is not None else plan.inner_threads)
        eff_tw = int(tile_workers_override if tile_workers_override is not None else eff_tile_workers)
        eff_bw = int(band_workers_override if band_workers_override is not None else eff_band_workers)
        return {
            "year": yr,
            "config_path": (str(config_path) if config_path else None),
            "guide_path": guide_override,
            "source_mode": source_mode,
            "out_root": str(out_root),
            "tiles_root": str(tiles_root),
            "dem_path": local_dem_vrt,
            "excl_arg": excl_arg,
            "max_tile_workers": eff_tw,
            "max_workers": eff_bw,
            "max_chunk_workers": eff_cw,
            "inner_threads": eff_it,
            "download_semaphore": dl_semaphore,
            "phase_tracker": phase_tracker,
            "auto_calibrate_regimes": str(getattr(args, "auto_calibrate_regimes", "auto")),
            "barrier_cache_dir": barrier_cache_dir,
            "keep_tiles": bool(args.keep_tiles),
            "keep_water_masks": bool(args.keep_water_masks),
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
        _write_progress(out_root, records, args.start_year, args.end_year)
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
    if par_years <= 1 or len(pending) <= 1:
        apply_worker_thread_limits(plan.inner_threads)
        for yr in pending:
            free_before = _free_disk_gb(out_root)
            if free_before < float(args.min_free_gb):
                print(
                    f"[ABORT] {yr} free disk {free_before:.2f} GB < safety threshold {args.min_free_gb:.2f} GB",
                    flush=True,
                )
                records[yr]["status"] = "aborted_low_disk"
                records[yr]["free_gb"] = round(free_before, 2)
                _write_progress(out_root, records, args.start_year, args.end_year)
                return 2
            prof = _year_profile(yr)
            records[yr]["status"] = "running"
            records[yr]["free_gb"] = round(free_before, 2)
            _write_progress(out_root, records, args.start_year, args.end_year)
            cw_single = req_chunk_workers if req_chunk_workers is not None else plan.chunk_workers
            print(
                f"[DISPATCH] {yr} | era={prof['era']} | res={prof['target_resolution_m']}m | "
                f"chunk_workers={cw_single} | tile_workers={eff_tile_workers} | band_workers={eff_band_workers} | free={free_before:.2f}GB",
                flush=True,
            )
            if _record_result(_run_single_year_worker(_make_job(yr, chunk_workers_override=cw_single))):
                had_error = True
    else:
        pc_queue: List[int] = sorted([y for y in pending if y <= 2016], reverse=True)
        s2_queue: List[int] = sorted([y for y in pending if y >= 2017], reverse=True)
        governor = DynamicDispatchGovernor(
            work_dir=str(out_root),
            source_mode=source_mode,
            requested_parallel_years=req_par_years,
            requested_pc_downloads=req_pc_dl,
            requested_s2_downloads=req_s2_dl,
            requested_tile_workers=req_tile_workers,
            requested_band_workers=req_band_workers,
            requested_chunk_workers=req_chunk_workers,
        )
        active_futs: Dict[Any, int] = {}
        active_state: Dict[int, tuple[str, str]] = {}
        low_disk_abort = False

        init_pc_cap, init_s2_cap = governor.download_caps(plan.hw, len(pc_queue), len(s2_queue))
        print(
            f"[POOL] Launching live DynamicDispatchGovernor (max_pool={governor.max_pool_workers}, "
            f"init_dl_caps=(pc={init_pc_cap}, s2={init_s2_cap}), headroom={governor.min_headroom_gb(plan.hw):.1f}GB) "
            f"for {len(pending)} pending year(s) ({len(pc_queue)} Landsat + {len(s2_queue)} S2).",
            flush=True,
        )

        ctx = get_worker_mp_context()
        mgr = ctx.Manager() if ctx is not None else None
        phase_map = mgr.dict() if mgr is not None else None
        try:
            with make_process_pool(governor.max_pool_workers, max_tasks_per_child=1) as pool:
                while pc_queue or s2_queue or active_futs:
                    if phase_map is not None:
                        for act_yr, (act_prov, prev_ph) in list(active_state.items()):
                            try:
                                cur_ph = phase_map.get(act_yr)
                                if cur_ph in ("downloading", "extracting") and cur_ph != prev_ph:
                                    active_state[act_yr] = (act_prov, cur_ph)
                                    if cur_ph == "extracting":
                                        print(
                                            f"[PHASE] {act_yr} ({act_prov.upper()}) finished STAC download -> entering CPU extraction",
                                            flush=True,
                                        )
                            except Exception:
                                pass

                    while not low_disk_abort and (pc_queue or s2_queue):
                        dec = governor.pick_next_dispatch(
                            s2_queue,
                            pc_queue,
                            active_state,
                            max_chunks=4,
                            s2_res_m=20.0,
                            pc_res_m=30.0,
                        )
                        if dec is None:
                            break

                        free_before = _free_disk_gb(out_root)
                        if free_before < float(args.min_free_gb):
                            print(
                                f"[ABORT] free disk {free_before:.2f} GB < safety threshold {args.min_free_gb:.2f} GB; "
                                "draining active workers...",
                                flush=True,
                            )
                            low_disk_abort = True
                            break

                        if dec.provider == "s2" or (dec.provider == "local" and s2_queue):
                            yr = s2_queue.pop(0)
                            prov = "s2" if dec.provider != "local" else "local"
                        else:
                            yr = pc_queue.pop(0)
                            prov = "pc" if dec.provider != "local" else "local"

                        init_phase = "extracting" if source_mode == "local_tiles" else "downloading"
                        if phase_map is not None:
                            phase_map[int(yr)] = init_phase

                        prof = _year_profile(yr)
                        records[yr]["status"] = "running"
                        records[yr]["free_gb"] = round(free_before, 2)
                        fut = pool.submit(
                            _run_single_year_worker,
                            _make_job(
                                yr,
                                chunk_workers_override=dec.chunk_workers,
                                inner_threads_override=dec.inner_threads,
                                tile_workers_override=dec.tile_workers,
                                band_workers_override=dec.band_workers,
                                dl_semaphore=None,
                                phase_tracker=phase_map,
                            ),
                        )
                        active_futs[fut] = int(yr)
                        active_state[int(yr)] = (prov, init_phase)
                        governor.record_dispatch(int(yr), dec.est_ram_gb)
                        _write_progress(out_root, records, args.start_year, args.end_year)
                        s2_dl_now = sum(1 for p, ph in active_state.values() if p == "s2" and ph == "downloading")
                        pc_dl_now = sum(1 for p, ph in active_state.values() if p == "pc" and ph == "downloading")
                        cpu_now = sum(1 for _, ph in active_state.values() if ph == "extracting")
                        print(
                            f"[DISPATCH] {yr} ({prov.upper()}) | era={prof['era']} | "
                            f"active={len(active_futs)}/{governor.max_pool_workers} "
                            f"(dl: s2={s2_dl_now}/{dec.s2_dl_cap}, pc={pc_dl_now}/{dec.pc_dl_cap}, cpu={cpu_now}) | "
                            f"tile_w={dec.tile_workers} | band_w={dec.band_workers} | chunk_w={dec.chunk_workers} | "
                            f"avail_ram={dec.avail_ram_gb:.1f}GB | free={free_before:.2f}GB",
                            flush=True,
                        )

                    if not active_futs:
                        break

                    done_set, _ = wait(list(active_futs.keys()), timeout=2.0, return_when=FIRST_COMPLETED)
                    for fut in done_set:
                        yr = active_futs.pop(fut)
                        active_state.pop(yr, None)
                        governor.clear_reservation(yr)
                        if phase_map is not None:
                            try:
                                phase_map.pop(yr, None)
                            except Exception:
                                pass
                        try:
                            res_dict = fut.result()
                        except Exception as exc:
                            res_dict = {
                                "year": yr,
                                "status": "error",
                                "wall_seconds": 0.0,
                                "free_gb": round(_free_disk_gb(out_root), 2),
                                "error_summary": f"{type(exc).__name__}: {exc}",
                            }
                        if _record_result(res_dict):
                            had_error = True
        finally:
            if mgr is not None:
                try:
                    mgr.shutdown()
                except Exception:
                    pass

        if low_disk_abort:
            free_now = round(_free_disk_gb(out_root), 2)
            for rem_yr in pc_queue + s2_queue:
                records[rem_yr]["status"] = "aborted_low_disk"
                records[rem_yr]["free_gb"] = free_now
            _write_progress(out_root, records, args.start_year, args.end_year)
            return 2

    if args.auto_merge:
        merge_completed_years(out_root, args.start_year, args.end_year)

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
