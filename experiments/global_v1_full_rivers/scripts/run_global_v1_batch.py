#!/usr/bin/env python3
"""Reusable batch runner for global Version 1 full-river extraction experiments."""

from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_ROOT = REPO_ROOT / "experiments" / "global_v1_full_rivers"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _dir_size_bytes(path: Path) -> int:
    """Return recursive byte size of ``path``."""
    total = 0
    if not path.exists():
        return 0
    for root, _, files in os.walk(path):
        for fname in files:
            fpath = os.path.join(root, fname)
            try:
                total += os.path.getsize(fpath)
            except OSError:
                pass
    return total


def _resolve_river_ids(rivers: Optional[List[str]], run_all: bool) -> List[str]:
    """Resolve ordered river IDs from CLI args or ``MANIFEST.json``."""
    manifest_path = EXP_ROOT / "MANIFEST.json"
    if run_all:
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            return list((manifest.get("rivers") or {}).keys())
        return sorted(p.stem for p in (EXP_ROOT / "configs").glob("*.yaml"))
    if not rivers:
        raise SystemExit("Specify --rivers <id1> [<id2> ...] or --all.")
    seen = set()
    ordered: List[str] = []
    for rid in rivers:
        key = rid.strip().lower()
        if key and key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered


def _is_completed_ok(out_path: Path, meta_path: Path) -> bool:
    """Return True when both output GPKG and status=='ok' metadata JSON exist."""
    if not out_path.exists() or not meta_path.exists():
        return False
    try:
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        return str(payload.get("status", "")).lower() == "ok"
    except Exception:
        return False


def _free_disk_gb(anchor_path: Path) -> float:
    """Return free disk space in GiB for the drive containing ``anchor_path``."""
    probe = anchor_path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(str(probe))
    return usage.free / (1024.0 ** 3)


def _format_ok_line(rid: str, year: int, wall_s: float, size_mb: float, free_gb: float, qa: Dict[str, Any]) -> str:
    """Format a compact single-line summary for a completed river."""
    area = qa.get("area_utm_km2", "?")
    ql = qa.get("qa_left") or {}
    qr = qa.get("qa_right") or {}
    al = qa.get("align_left") or {}
    ar = qa.get("align_right") or {}
    cross = qa.get("cross_bank_intersections", "?")
    chunks = qa.get("n_chunks", "?")
    return (
        f"[OK] {rid} ({year}) | wall={wall_s:.1f}s | disk={size_mb:.2f}MB | free={free_gb:.2f}GB | "
        f"area={area}km2 | LB={ql.get('utm_len_km', '?')}km (P50={al.get('p50_m', '?')}m/P90={al.get('p90_m', '?')}m) | "
        f"RB={qr.get('utm_len_km', '?')}km (P50={ar.get('p50_m', '?')}m/P90={ar.get('p90_m', '?')}m) | "
        f"cross={cross} | chunks={chunks}"
    )


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for global Version 1 batch runs."""
    p = argparse.ArgumentParser(
        description="Run Version 1 nogee_stac + HAND DEM bankline extraction for global rivers."
    )
    p.add_argument("--rivers", nargs="+", default=None, help="River IDs matching configs/<id>.yaml")
    p.add_argument("--all", action="store_true", help="Run all rivers listed in MANIFEST.json")
    p.add_argument("--year", type=int, default=2022, help="Target extraction year (default: 2022)")
    p.add_argument("--max-tile-workers", type=int, default=2, help="Parallel STAC tile workers (default: 2)")
    p.add_argument("--max-workers", type=int, default=4, help="Workers for COG read/vectorize (default: 4)")
    p.add_argument(
        "--storage-mode",
        choices=["full", "compact", "stream_cleanup"],
        default="stream_cleanup",
        help="Raster tile storage mode (default: stream_cleanup)",
    )
    p.add_argument("--tile-length-km", type=float, default=50.0, help="Corridor tile length in km (default: 50.0)")
    p.add_argument("--overlap-km", type=float, default=5.0, help="Corridor tile overlap in km (default: 5.0)")
    p.add_argument(
        "--corridor-chunk-km",
        type=float,
        default=1000.0,
        help="Station chunk length in km for mega-corridors; <=0 disables (default: 1000.0)",
    )
    p.add_argument(
        "--early-stop-coverage-pct",
        type=float,
        default=99.0,
        help="Early-stop STAC date scan coverage %% (default: 99.0)",
    )
    p.add_argument(
        "--min-scenes-early-stop",
        type=int,
        default=2,
        help="Minimum clear scenes/dates required before early-stop triggers (default: 2)",
    )
    p.add_argument(
        "--resolution-m",
        type=str,
        default="10.0",
        help="Target tile raster resolution in meters or 'adaptive' (20m/40m) (default: 10.0)",
    )
    p.add_argument("--max-dates", type=int, default=5, help="Max STAC dates per tile (default: 5)")
    p.add_argument("--barrier-relief-m", type=float, default=30.0, help="DEM HAND barrier relief in m (default: 30.0)")
    p.add_argument("--min-free-gb", type=float, default=5.0, help="Abort safely if free disk < threshold (default: 5.0)")
    p.add_argument(
        "--out-root",
        default=str(REPO_ROOT / "outputs" / "global_v1"),
        help="Consolidated output root for extracted GeoPackages (default: outputs/global_v1).",
    )
    p.add_argument(
        "--tiles-root",
        default=str(REPO_ROOT / "data" / "tiles" / "global_v1"),
        help="Temporary raster/tile cache directory outside outputs/ (default: data/tiles/global_v1).",
    )
    p.add_argument("--force", action="store_true", help="Re-run even if output GPKG and status=='ok' meta exist")
    return p


def run_batch(args: argparse.Namespace) -> int:
    """Execute extraction for each requested river and persist per-river metadata."""
    from river_analysis.config import load_river_config
    from river_analysis.extraction import extract_banklines

    river_ids = _resolve_river_ids(args.rivers, args.all)
    chunk_km: Optional[float] = float(args.corridor_chunk_km) if float(args.corridor_chunk_km) > 0.0 else None
    had_error = False

    for rid in river_ids:
        cfg_path = EXP_ROOT / "configs" / f"{rid}.yaml"
        if not cfg_path.exists():
            print(f"[ERROR] {rid} ({args.year}) | missing config: {cfg_path}", flush=True)
            had_error = True
            continue

        out_root = Path(args.out_root)
        tiles_root = Path(args.tiles_root)
        run_dir = out_root / rid / str(args.year)
        tiles_dir = tiles_root / rid / str(args.year) / "tiles"
        out_path = run_dir / f"{rid}_{args.year}_v1.gpkg"
        meta_path = run_dir / f"{rid}_{args.year}_meta.json"

        if not args.force and _is_completed_ok(out_path, meta_path):
            print(f"[SKIP] {rid} ({args.year}) | already completed ({out_path.name})", flush=True)
            continue

        free_gb = _free_disk_gb(run_dir)
        if free_gb < float(args.min_free_gb):
            print(
                f"[ABORT] {rid} ({args.year}) | free disk {free_gb:.2f} GB < {args.min_free_gb:.2f} GB safety floor",
                flush=True,
            )
            return 2

        run_dir.mkdir(parents=True, exist_ok=True)
        tiles_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        try:
            cfg = load_river_config(str(cfg_path))
            res = extract_banklines(
                river_config=cfg,
                source_mode="nogee_stac",
                start_year=int(args.year),
                end_year=None,
                out_path=str(out_path),
                tiles_dir=str(tiles_dir),
                dem_path=None,
                use_dem_barrier=True,
                barrier_relief_m=float(args.barrier_relief_m),
                tile_length_km=float(args.tile_length_km),
                overlap_km=float(args.overlap_km),
                max_dates=int(args.max_dates),
                max_workers=int(args.max_workers),
                write_intermediate_layers=True,
                metric_crs_mode="dynamic_utm",
                relief_mode="hand",
                raster_storage_mode=str(args.storage_mode),
                corridor_chunk_km=chunk_km,
                early_stop_coverage_pct=float(args.early_stop_coverage_pct),
                max_tile_workers=int(args.max_tile_workers),
                target_resolution_m=(
                    "adaptive"
                    if str(args.resolution_m).strip().lower() == "adaptive"
                    else float(args.resolution_m)
                ),
                min_scenes_early_stop=int(args.min_scenes_early_stop),
            )
            wall_s = round(time.perf_counter() - t0, 2)
            size_bytes = _dir_size_bytes(run_dir)
            size_mb = round(size_bytes / (1024.0 ** 2), 3)
            qa_summary = res.qa_reports.get(int(args.year), {})
            meta_payload: Dict[str, Any] = {
                "river_id": rid,
                "year": int(args.year),
                "status": "ok",
                "started_utc": started_utc,
                "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "wall_seconds": wall_s,
                "run_dir_bytes": size_bytes,
                "run_dir_mb": size_mb,
                "config_path": str(cfg_path.relative_to(REPO_ROOT)),
                "out_path": str(out_path.relative_to(REPO_ROOT)),
                "tiles_dir": str(tiles_dir.relative_to(REPO_ROOT)),
                "params": {
                    "source_mode": "nogee_stac",
                    "use_dem_barrier": True,
                    "barrier_relief_m": float(args.barrier_relief_m),
                    "tile_length_km": float(args.tile_length_km),
                    "overlap_km": float(args.overlap_km),
                    "max_dates": int(args.max_dates),
                    "max_workers": int(args.max_workers),
                    "max_tile_workers": int(args.max_tile_workers),
                    "raster_storage_mode": str(args.storage_mode),
                    "corridor_chunk_km": chunk_km,
                    "early_stop_coverage_pct": float(args.early_stop_coverage_pct),
                    "min_scenes_early_stop": int(args.min_scenes_early_stop),
                    "target_resolution_m": (
                        "adaptive"
                        if str(args.resolution_m).strip().lower() == "adaptive"
                        else float(args.resolution_m)
                    ),
                    "metric_crs_mode": "dynamic_utm",
                    "relief_mode": "hand",
                    "write_intermediate_layers": True,
                },
                "metadata": res.metadata,
                "qa_summary": qa_summary,
            }
            meta_path.write_text(json.dumps(meta_payload, indent=2, default=str), encoding="utf-8")
            free_after_gb = _free_disk_gb(run_dir)
            print(_format_ok_line(rid, int(args.year), wall_s, size_mb, free_after_gb, qa_summary), flush=True)
        except Exception as exc:
            had_error = True
            wall_s = round(time.perf_counter() - t0, 2)
            size_bytes = _dir_size_bytes(run_dir)
            size_mb = round(size_bytes / (1024.0 ** 2), 3)
            err_payload = {
                "river_id": rid,
                "year": int(args.year),
                "status": "error",
                "started_utc": started_utc,
                "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "wall_seconds": wall_s,
                "run_dir_bytes": size_bytes,
                "run_dir_mb": size_mb,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc(),
            }
            meta_path.write_text(json.dumps(err_payload, indent=2, default=str), encoding="utf-8")
            print(f"[ERROR] {rid} ({args.year}) | wall={wall_s:.1f}s | {type(exc).__name__}: {exc}", flush=True)
        finally:
            gc.collect()

    return 1 if had_error else 0


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_batch(args)


if __name__ == "__main__":
    raise SystemExit(main())
