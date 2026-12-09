#!/usr/bin/env python3
"""Resumable, zero-imagery-accumulation 31-year Brahmaputra runner (1996-2026)."""

from __future__ import annotations

import argparse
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
        era = "Landsat 8 + S2 (30m)"
    else:
        era = "Sentinel-2 + LS"

    if year <= 2016:
        return {
            "era": era,
            "target_resolution_m": 30.0,
            "max_dates": 6 if year == 2012 else 5,
            "min_scenes_early_stop": 3 if year == 2012 else 2,
        }
    return {
        "era": era,
        "target_resolution_m": 20.0,
        "max_dates": 5,
        "min_scenes_early_stop": 1,
    }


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
    err_cnt = sum(1 for r in ordered if r.get("status") == "error")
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
        "# Brahmaputra 31-Year Extraction Progress (`1996-2026`)",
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
    p = argparse.ArgumentParser(description="Run 31-year Brahmaputra bankline extraction (1996-2026).")
    p.add_argument("--start-year", type=int, default=1996, help="First season year (default: 1996)")
    p.add_argument("--end-year", type=int, default=2026, help="Last season year (default: 2026)")
    p.add_argument("--max-tile-workers", type=int, default=3, help="Parallel tile workers per year (default: 3)")
    p.add_argument("--max-workers", type=int, default=4, help="Parallel COG band/vectorize workers (default: 4)")
    p.add_argument("--min-free-gb", type=float, default=15.0, help="Abort safely below free disk GB (default: 15.0)")
    p.add_argument("--keep-tiles", action="store_true", help="Retain temporary tile cache after year completion")
    p.add_argument("--force", action="store_true", help="Re-run years even if GPKG and status=='ok' meta exist")
    return p


def run_sequence(args: argparse.Namespace) -> int:
    from river_analysis.config import load_river_config
    from river_analysis.extraction import extract_banklines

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

    cfg = load_river_config(str(CONFIG_PATH))
    excl_arg = str(EXCLUSION_PATH) if EXCLUSION_PATH.is_file() else None
    had_error = False

    for yr in range(int(args.start_year), int(args.end_year) + 1):
        if records[yr]["status"] == "ok":
            print(f"[SKIP] {yr} already completed -> outputs/brahmaputra_1996_2026/{yr}/", flush=True)
            continue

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
        yr_dir = OUT_ROOT / str(yr)
        yr_tiles = TILES_ROOT / str(yr)
        gpkg_path = yr_dir / f"brahmaputra_{yr}.gpkg"
        meta_path = yr_dir / f"brahmaputra_{yr}_meta.json"
        yr_dir.mkdir(parents=True, exist_ok=True)
        yr_tiles.mkdir(parents=True, exist_ok=True)

        records[yr]["status"] = "running"
        records[yr]["free_gb"] = round(free_before, 2)
        _write_progress(OUT_ROOT, records, args.start_year, args.end_year)

        t0 = time.perf_counter()
        started = _utc_now()
        print(
            f"[START] {yr} | era={prof['era']} | res={prof['target_resolution_m']}m | "
            f"tile_workers={args.max_tile_workers} | workers={args.max_workers} | free={free_before:.2f}GB",
            flush=True,
        )

        try:
            res = extract_banklines(
                river_config=cfg,
                source_mode="nogee_stac",
                start_year=yr,
                end_year=yr,
                out_path=str(gpkg_path),
                tiles_dir=str(yr_tiles),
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
                write_intermediate_layers=True,
                max_tile_workers=int(args.max_tile_workers),
                max_workers=int(args.max_workers),
                exclusion_polygons=excl_arg,
            )
            wall_s = round(time.perf_counter() - t0, 2)
            qa = (res.qa_reports or {}).get(yr) or {}
            gpkg_mb = round(gpkg_path.stat().st_size / (1024.0 ** 2), 3) if gpkg_path.is_file() else 0.0

            if not args.keep_tiles and yr_tiles.exists():
                shutil.rmtree(yr_tiles, ignore_errors=True)
            free_after = _free_disk_gb(OUT_ROOT)

            payload = {
                "river_id": "brahmaputra",
                "year": yr,
                "era": prof["era"],
                "status": "ok",
                "started_utc": started,
                "finished_utc": _utc_now(),
                "wall_seconds": wall_s,
                "gpkg_mb": gpkg_mb,
                "tiles_deleted": not args.keep_tiles,
                "free_gb_after": round(free_after, 2),
                "params": {
                    "source_mode": "nogee_stac",
                    "raster_storage_mode": "stream_cleanup",
                    "target_resolution_m": prof["target_resolution_m"],
                    "max_dates": prof["max_dates"],
                    "min_scenes_early_stop": prof["min_scenes_early_stop"],
                    "max_tile_workers": int(args.max_tile_workers),
                    "max_workers": int(args.max_workers),
                    "use_dem_barrier": True,
                    "relief_mode": "hand",
                    "barrier_relief_m": 30.0,
                },
                "metadata": res.metadata,
                "qa_summary": qa,
            }
            _atomic_write_text(meta_path, json.dumps(payload, indent=2, default=str))

            records[yr].update(
                {
                    "status": "ok",
                    "wall_seconds": wall_s,
                    "gpkg_mb": round(gpkg_mb, 2),
                    "area_km2": qa.get("area_utm_km2"),
                    "lb_km": (qa.get("qa_left") or {}).get("utm_len_km"),
                    "rb_km": (qa.get("qa_right") or {}).get("utm_len_km"),
                    "cross_intersections": qa.get("cross_bank_intersections"),
                    "free_gb": round(free_after, 2),
                }
            )
            _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
            print(
                f"[OK] {yr} | wall={wall_s/60.0:.1f}min | gpkg={gpkg_mb:.2f}MB | "
                f"area={qa.get('area_utm_km2', '?')}km2 | cross={qa.get('cross_bank_intersections', '?')} | free={free_after:.2f}GB",
                flush=True,
            )
        except Exception as exc:
            had_error = True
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
            records[yr].update(
                {
                    "status": "error",
                    "wall_seconds": wall_s,
                    "free_gb": round(free_after, 2),
                }
            )
            _write_progress(OUT_ROOT, records, args.start_year, args.end_year)
            print(f"[ERROR] {yr} | wall={wall_s/60.0:.1f}min | {type(exc).__name__}: {exc}", flush=True)
        finally:
            gc.collect()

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
