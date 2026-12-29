#!/usr/bin/env python3
"""Resumable hardware-tuned runner for the Global v2 10-river extraction benchmark.

Features:
- Reads river-specific extraction parameters and execution order from run_manifest.json.
- Copies exact YAML configs into outputs/global_v2/configs_used/ for archival provenance.
- Preserves FULL 9-Step intermediate GPKG layers AND per-tile *_nogee_stats.json,
  *_nogee_config.csv, *_nogee_polys.geojson, and chunk checkpoints inside
  outputs/global_v2/<river>/<year>/tiles/.
- Computes per-river selected_dates dispersion (min / Q1 / median / Q3 / max / IQR days)
  from *_nogee_stats.json files to quantify intra-seasonal stage sampling spread.
- Logs per-river and cumulative wall-clock runtime, worker configuration, peak RSS memory
  (parent + child worker tree via psutil), and disk usage into PROGRESS.json & PROGRESS.md.
- Supports --dry-run, --rivers, --all, --max-workers, --max-tile-workers,
  --max-chunk-workers, --gdal-cachemax-mb, and --force.
"""

from __future__ import annotations

import argparse
import gc
import glob
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psutil

REPO_ROOT = Path(__file__).resolve().parents[3]
V2_ROOT = REPO_ROOT / "experiments" / "global_v2_full_rivers"
MANIFEST_PATH = V2_ROOT / "run_manifest.json"
HW_PROFILE_PATH = REPO_ROOT / "experiments" / "hardware_profile.json"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_head_short() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def _dir_size_bytes(path: Path) -> int:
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


def _free_disk_gb(anchor: Path) -> float:
    probe = anchor
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return round(shutil.disk_usage(str(probe)).free / (1024.0 ** 3), 2)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class PeakRSSMonitor:
    """Background sampler tracking peak RSS of current process + all child worker processes."""

    def __init__(self, interval_s: float = 1.5) -> None:
        self.interval_s = interval_s
        self.peak_rss_bytes = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc = psutil.Process(os.getpid())

    def _sample(self) -> int:
        total = 0
        try:
            total += self._proc.memory_info().rss
            for child in self._proc.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        return total

    def _loop(self) -> None:
        while not self._stop.is_set():
            rss = self._sample()
            if rss > self.peak_rss_bytes:
                self.peak_rss_bytes = rss
            self._stop.wait(self.interval_s)

    def start(self) -> None:
        self.peak_rss_bytes = self._sample()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> float:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        rss = self._sample()
        if rss > self.peak_rss_bytes:
            self.peak_rss_bytes = rss
        return round(self.peak_rss_bytes / (1024.0 ** 2), 2)


def _summarize_selected_dates(tiles_dir: Path, year: int) -> Dict[str, Any]:
    """Aggregate per-tile *_nogee_stats.json selected_dates dispersion metrics."""
    stats_files = sorted(glob.glob(str(tiles_dir / f"*_{year}_nogee_stats.json")))
    all_dates: List[date] = []
    tile_date_counts: List[int] = []
    tiles_with_missing_dates = 0
    for sf in stats_files:
        try:
            data = json.loads(Path(sf).read_text(encoding="utf-8"))
        except Exception:
            continue
        raw_dates = data.get("selected_dates") or []
        parsed_tile: List[date] = []
        for raw in raw_dates:
            s = str(raw).strip()[:10]
            try:
                parsed_tile.append(date.fromisoformat(s))
            except ValueError:
                continue
        if parsed_tile:
            all_dates.extend(parsed_tile)
            tile_date_counts.append(len(set(parsed_tile)))
        else:
            tiles_with_missing_dates += 1

    if not all_dates:
        return {
            "n_stats_files": len(stats_files),
            "n_date_obs": 0,
            "n_unique_dates": 0,
            "tiles_without_dates": tiles_with_missing_dates,
        }

    all_dates.sort()
    ordinals = [d.toordinal() for d in all_dates]

    def _pct(p: float) -> date:
        idx = (len(ordinals) - 1) * p
        lo = int(idx)
        hi = min(lo + 1, len(ordinals) - 1)
        val = int(round(ordinals[lo] + (ordinals[hi] - ordinals[lo]) * (idx - lo)))
        return date.fromordinal(val)

    d_min, d_q1, d_med, d_q3, d_max = all_dates[0], _pct(0.25), _pct(0.50), _pct(0.75), all_dates[-1]
    return {
        "n_stats_files": len(stats_files),
        "n_date_obs": len(all_dates),
        "n_unique_dates": len(set(all_dates)),
        "tiles_without_dates": tiles_with_missing_dates,
        "min_date": d_min.isoformat(),
        "q1_date": d_q1.isoformat(),
        "median_date": d_med.isoformat(),
        "q3_date": d_q3.isoformat(),
        "max_date": d_max.isoformat(),
        "iqr_days": (d_q3 - d_q1).days,
        "span_days": (d_max - d_min).days,
        "mean_dates_per_tile": round(sum(tile_date_counts) / max(1, len(tile_date_counts)), 2),
    }


def _count_gpkg_layers(gpkg_path: Path) -> Tuple[int, List[str]]:
    if not gpkg_path.exists():
        return 0, []
    try:
        con = sqlite3.connect(str(gpkg_path))
        try:
            rows = con.execute("SELECT table_name FROM gpkg_contents ORDER BY table_name").fetchall()
            layers = [str(r[0]) for r in rows]
            return len(layers), layers
        finally:
            con.close()
    except Exception:
        return 0, []


def _is_completed_ok(out_path: Path, meta_path: Path) -> bool:
    if not out_path.exists() or not meta_path.exists():
        return False
    try:
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        return str(payload.get("status", "")).lower() == "ok"
    except Exception:
        return False


def _render_progress_md(progress: Dict[str, Any]) -> str:
    lines = [
        "# Global v2 (10-River) Extraction Progress",
        "",
        f"- **Updated (UTC):** `{progress['updated_utc']}`",
        f"- **Git HEAD:** `{progress['git_head']}` | **PID:** `{progress['pid']}` | **Status:** `{progress['overall_status']}`",
        f"- **Completed:** `{progress['completed_rivers']}/{progress['total_rivers']}` | "
        f"**Running:** `{progress['running_river'] or 'none'}` | **Errors:** `{progress['error_rivers']}`",
        f"- **Cumulative Wall Time:** `{progress['cumulative_wall_seconds']:.1f} s` "
        f"(`{progress['cumulative_wall_seconds']/3600.0:.2f} h`) | "
        f"**Free Disk:** `{progress['free_disk_gb']:.2f} GiB`",
        f"- **Hardware Profile:** [`experiments/hardware_profile.json`](../../experiments/hardware_profile.json)",
        "",
        "| # | River | Res (m) | Workers (T/B/C) | Status | Wall (min) | Peak RSS (MB) | Disk (MB) | Layers | Area (km²) | Cross | Date IQR (d) |",
        "|---:|---|---:|:---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in progress["rivers"]:
        workers = f"{r['max_tile_workers']}/{r['max_workers']}/{r['max_chunk_workers']}"
        wall_min = f"{r['wall_seconds']/60.0:.1f}" if r.get("wall_seconds") is not None else "—"
        rss = f"{r['peak_rss_mb']:.0f}" if r.get("peak_rss_mb") is not None else "—"
        disk = f"{r['run_dir_mb']:.1f}" if r.get("run_dir_mb") is not None else "—"
        layers = str(r["n_gpkg_layers"]) if r.get("n_gpkg_layers") is not None else "—"
        area = f"{r['area_km2']:.1f}" if isinstance(r.get("area_km2"), (int, float)) else "—"
        cross = str(r["cross_intersections"]) if r.get("cross_intersections") is not None else "—"
        iqr = str(r["date_iqr_days"]) if r.get("date_iqr_days") is not None else "—"
        lines.append(
            f"| {r['rank']} | `{r['river_id']}` | {r['target_resolution_m']:.0f} | {workers} | "
            f"`{r['status']}` | {wall_min} | {rss} | {disk} | {layers} | {area} | {cross} | {iqr} |"
        )
    lines.append("")
    return "\n".join(lines)


def _copy_configs_used(manifest: Dict[str, Any], out_root: Path) -> None:
    dst_dir = out_root / "configs_used"
    dst_dir.mkdir(parents=True, exist_ok=True)
    for rid in manifest["execution_order"]:
        src = REPO_ROOT / manifest["rivers"][rid]["config_yaml"]
        if src.exists():
            shutil.copy2(src, dst_dir / f"{rid}.yaml")
    shutil.copy2(MANIFEST_PATH, dst_dir / "run_manifest.json")
    if HW_PROFILE_PATH.exists():
        shutil.copy2(HW_PROFILE_PATH, dst_dir / "hardware_profile.json")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run Global v2 10-river extraction on HEAD.")
    p.add_argument("--rivers", nargs="+", default=None, help="Subset of river IDs to run (default: manifest order)")
    p.add_argument("--all", action="store_true", help="Run all 10 rivers in manifest execution_order")
    p.add_argument("--out-root", default=str(REPO_ROOT / "outputs" / "global_v2"), help="Output root directory")
    p.add_argument("--max-workers", type=int, default=None, help="Override per-river band workers")
    p.add_argument("--max-tile-workers", type=int, default=None, help="Override per-river STAC tile workers")
    p.add_argument("--max-chunk-workers", type=int, default=None, help="Override per-river chunk vectorization workers")
    p.add_argument("--gdal-cachemax-mb", type=int, default=1024, help="GDAL_CACHEMAX in MiB (default: 1024)")
    p.add_argument("--min-free-gb", type=float, default=10.0, help="Safe abort disk floor in GiB (default: 10.0)")
    p.add_argument("--dry-run", action="store_true", help="Validate all configs and print resolved plan without fetching STAC")
    p.add_argument("--force", action="store_true", help="Re-run rivers even if status=='ok' metadata already exists")
    p.add_argument("--log-file", default=None, help="Optional file path to mirror stdout/stderr and river_analysis INFO logs")
    return p


def _resolve_river_ids(manifest: Dict[str, Any], rivers: Optional[List[str]], run_all: bool) -> List[str]:
    valid = manifest["execution_order"]
    if run_all or not rivers:
        return list(valid)
    seen = set()
    chosen: List[str] = []
    for raw in rivers:
        rid = raw.strip().lower()
        if rid not in manifest["rivers"]:
            raise SystemExit(f"Unknown river '{rid}'. Valid IDs: {', '.join(valid)}")
        if rid not in seen:
            seen.add(rid)
            chosen.append(rid)
    return chosen


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    os.environ["GDAL_CACHEMAX"] = str(max(64, int(args.gdal_cachemax_mb)))

    if args.log_file:
        log_path = Path(args.log_file).resolve()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_fh = open(log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = log_fh
        sys.stderr = log_fh
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            stream=log_fh,
            force=True,
        )
    else:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            stream=sys.stdout,
        )

    from river_analysis.config import load_river_config
    from river_analysis.extraction import compute_season_window, extract_banklines, split_date_window_excluding_months

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    target_year = int(manifest["target_year"])
    out_root = Path(args.out_root).resolve()
    river_ids = _resolve_river_ids(manifest, args.rivers, args.all)
    git_head = _git_head_short()

    print(
        f"[INIT] Global v2 | git={git_head} | pid={os.getpid()} | rivers={len(river_ids)} | "
        f"year={target_year} | GDAL_CACHEMAX={os.environ['GDAL_CACHEMAX']}MB | out={out_root}",
        flush=True,
    )

    # Validate every selected YAML & centerline asset before doing any work
    plan_rows: List[Dict[str, Any]] = []
    for idx, rid in enumerate(river_ids, start=1):
        entry = manifest["rivers"][rid]
        ep = dict(entry["extraction_params"])
        if args.max_workers is not None:
            ep["max_workers"] = int(args.max_workers)
        if args.max_tile_workers is not None:
            ep["max_tile_workers"] = int(args.max_tile_workers)
        if args.max_chunk_workers is not None:
            ep["max_chunk_workers"] = int(args.max_chunk_workers)
        ep["gdal_cachemax_mb"] = int(os.environ["GDAL_CACHEMAX"])

        cfg_path = REPO_ROOT / entry["config_yaml"]
        if not cfg_path.exists():
            raise SystemExit(f"Missing config: {cfg_path}")
        cfg = load_river_config(str(cfg_path))
        cl_path = Path(cfg.resolve_path(cfg.datum.centerline_geojson))
        if not cl_path.exists():
            raise SystemExit(f"Missing centerline GeoJSON for {rid}: {cl_path}")
        w_start, w_end = compute_season_window(
            target_year, cfg.year_defaults.season_start_mm_dd, cfg.year_defaults.season_end_mm_dd
        )
        eff_segs = split_date_window_excluding_months(w_start, w_end, cfg.year_defaults.exclude_months)
        plan_rows.append(
            {
                "rank": idx,
                "river_id": rid,
                "cfg_path": cfg_path,
                "ep": ep,
                "eff_segs": eff_segs,
                "tiles_50km": entry["tiles_50km"],
                "geod_km": entry["geod_km"],
            }
        )
        print(
            f"[PLAN] {idx:2d}. {rid:12s} | {entry['geod_km']:7.1f} km | {entry['tiles_50km']:3d} tiles | "
            f"res={ep['target_resolution_m']:4.1f}m | min_area={ep['min_area_ha']:.1f}ha | "
            f"HAND={ep['barrier_relief_m']:.0f}m | workers(T/B/C)={ep['max_tile_workers']}/{ep['max_workers']}/{ep['max_chunk_workers']} | "
            f"dates={eff_segs}",
            flush=True,
        )

    if args.dry_run:
        print(f"[DRY-RUN OK] All {len(plan_rows)} river configs, centerlines, and date windows validated.", flush=True)
        return 0

    out_root.mkdir(parents=True, exist_ok=True)
    _copy_configs_used(manifest, out_root)
    progress_json = out_root / "PROGRESS.json"
    progress_md = out_root / "PROGRESS.md"

    river_statuses: Dict[str, Dict[str, Any]] = {}
    for row in plan_rows:
        rid = row["river_id"]
        ep = row["ep"]
        river_statuses[rid] = {
            "rank": row["rank"],
            "river_id": rid,
            "target_resolution_m": ep["target_resolution_m"],
            "max_tile_workers": ep["max_tile_workers"],
            "max_workers": ep["max_workers"],
            "max_chunk_workers": ep["max_chunk_workers"],
            "status": "pending",
            "wall_seconds": None,
            "peak_rss_mb": None,
            "run_dir_mb": None,
            "n_gpkg_layers": None,
            "area_km2": None,
            "cross_intersections": None,
            "date_iqr_days": None,
        }

    def _flush_progress(overall_status: str, running_river: Optional[str]) -> None:
        done_cnt = sum(1 for v in river_statuses.values() if v["status"] in ("ok", "skipped_ok"))
        err_cnt = sum(1 for v in river_statuses.values() if v["status"] == "error")
        cum_wall = round(sum(float(v["wall_seconds"] or 0.0) for v in river_statuses.values()), 2)
        payload = {
            "experiment_id": "global_v2_full_rivers",
            "target_year": target_year,
            "git_head": git_head,
            "pid": os.getpid(),
            "updated_utc": _utc_now(),
            "overall_status": overall_status,
            "total_rivers": len(plan_rows),
            "completed_rivers": done_cnt,
            "error_rivers": err_cnt,
            "running_river": running_river,
            "cumulative_wall_seconds": cum_wall,
            "gdal_cachemax_mb": int(os.environ["GDAL_CACHEMAX"]),
            "free_disk_gb": _free_disk_gb(out_root),
            "hardware_profile_json": "experiments/hardware_profile.json",
            "rivers": [river_statuses[r["river_id"]] for r in plan_rows],
        }
        _atomic_write_json(progress_json, payload)
        _atomic_write_text(progress_md, _render_progress_md(payload))

    had_error = False
    _flush_progress("running", None)

    for row in plan_rows:
        rid = row["river_id"]
        ep = row["ep"]
        run_dir = out_root / rid / str(target_year)
        tiles_dir = run_dir / "tiles"
        out_path = run_dir / f"{rid}_{target_year}_v2.gpkg"
        meta_path = run_dir / f"{rid}_{target_year}_meta.json"

        if not args.force and _is_completed_ok(out_path, meta_path):
            prev = json.loads(meta_path.read_text(encoding="utf-8"))
            qa = prev.get("qa_summary") or {}
            dd = prev.get("selected_dates_summary") or {}
            river_statuses[rid].update(
                {
                    "status": "skipped_ok",
                    "wall_seconds": prev.get("wall_seconds"),
                    "peak_rss_mb": prev.get("peak_rss_mb"),
                    "run_dir_mb": prev.get("run_dir_mb"),
                    "n_gpkg_layers": prev.get("n_gpkg_layers"),
                    "area_km2": qa.get("area_utm_km2"),
                    "cross_intersections": qa.get("cross_bank_intersections"),
                    "date_iqr_days": dd.get("iqr_days"),
                }
            )
            print(f"[SKIP] {rid} ({target_year}) | already completed ({out_path.name})", flush=True)
            _flush_progress("running", None)
            continue

        free_gb = _free_disk_gb(out_root)
        if free_gb < float(args.min_free_gb):
            print(
                f"[ABORT] {rid} | free disk {free_gb:.2f} GiB < {args.min_free_gb:.2f} GiB safety floor",
                flush=True,
            )
            river_statuses[rid]["status"] = "aborted_disk"
            _flush_progress("aborted_disk", None)
            return 2

        run_dir.mkdir(parents=True, exist_ok=True)
        tiles_dir.mkdir(parents=True, exist_ok=True)
        river_statuses[rid]["status"] = "running"
        _flush_progress("running", rid)

        started_utc = _utc_now()
        t0 = time.perf_counter()
        rss_mon = PeakRSSMonitor(interval_s=1.5)
        rss_mon.start()
        print(
            f"[START] {rid} ({target_year}) | res={ep['target_resolution_m']}m | "
            f"min_area={ep['min_area_ha']}ha | HAND={ep['barrier_relief_m']}m | "
            f"workers(T/B/C)={ep['max_tile_workers']}/{ep['max_workers']}/{ep['max_chunk_workers']} | "
            f"free={free_gb:.2f} GiB",
            flush=True,
        )

        try:
            cfg = load_river_config(str(row["cfg_path"]))
            res = extract_banklines(
                river_config=cfg,
                source_mode=ep["source_mode"],
                start_year=target_year,
                end_year=None,
                min_area_ha=float(ep["min_area_ha"]),
                out_path=str(out_path),
                tiles_dir=str(tiles_dir),
                dem_path=None,
                use_dem_barrier=bool(ep["use_dem_barrier"]),
                barrier_relief_m=float(ep["barrier_relief_m"]),
                tile_length_km=float(ep["tile_length_km"]),
                overlap_km=float(ep["overlap_km"]),
                max_dates=int(ep["max_dates"]),
                max_workers=int(ep["max_workers"]),
                write_intermediate_layers=bool(ep["write_intermediate_layers"]),
                metric_crs_mode=str(ep["metric_crs_mode"]),
                relief_mode=str(ep["relief_mode"]),
                raster_storage_mode=str(ep["raster_storage_mode"]),
                corridor_chunk_km=float(ep["corridor_chunk_km"]),
                early_stop_coverage_pct=float(ep["early_stop_coverage_pct"]),
                max_tile_workers=int(ep["max_tile_workers"]),
                max_chunk_workers=int(ep["max_chunk_workers"]),
                target_resolution_m=float(ep["target_resolution_m"]),
                min_scenes_early_stop=int(ep["min_scenes_early_stop"]),
            )
            wall_s = round(time.perf_counter() - t0, 2)
            peak_rss_mb = rss_mon.stop()
            size_bytes = _dir_size_bytes(run_dir)
            size_mb = round(size_bytes / (1024.0 ** 2), 3)
            gpkg_bytes = out_path.stat().st_size if out_path.exists() else 0
            n_layers, layer_names = _count_gpkg_layers(out_path)
            dates_summary = _summarize_selected_dates(tiles_dir, target_year)
            qa_summary = res.qa_reports.get(target_year, {})

            meta_payload: Dict[str, Any] = {
                "experiment_id": "global_v2_full_rivers",
                "git_head": git_head,
                "river_id": rid,
                "year": target_year,
                "status": "ok",
                "started_utc": started_utc,
                "finished_utc": _utc_now(),
                "wall_seconds": wall_s,
                "peak_rss_mb": peak_rss_mb,
                "gpkg_bytes": gpkg_bytes,
                "gpkg_mb": round(gpkg_bytes / (1024.0 ** 2), 3),
                "run_dir_bytes": size_bytes,
                "run_dir_mb": size_mb,
                "n_gpkg_layers": n_layers,
                "gpkg_layers": layer_names,
                "config_path": str(row["cfg_path"].relative_to(REPO_ROOT)),
                "out_path": str(out_path.relative_to(REPO_ROOT)),
                "tiles_dir": str(tiles_dir.relative_to(REPO_ROOT)),
                "hardware_profile_json": "experiments/hardware_profile.json",
                "params": ep,
                "selected_dates_summary": dates_summary,
                "metadata": res.metadata,
                "qa_summary": qa_summary,
            }
            _atomic_write_json(meta_path, meta_payload)
            river_statuses[rid].update(
                {
                    "status": "ok",
                    "wall_seconds": wall_s,
                    "peak_rss_mb": peak_rss_mb,
                    "run_dir_mb": size_mb,
                    "n_gpkg_layers": n_layers,
                    "area_km2": qa_summary.get("area_utm_km2"),
                    "cross_intersections": qa_summary.get("cross_bank_intersections"),
                    "date_iqr_days": dates_summary.get("iqr_days"),
                }
            )
            print(
                f"[OK] {rid} ({target_year}) | wall={wall_s:.1f}s | peak_rss={peak_rss_mb:.0f}MB | "
                f"disk={size_mb:.1f}MB | layers={n_layers} | area={qa_summary.get('area_utm_km2', '?')}km2 | "
                f"cross={qa_summary.get('cross_bank_intersections', '?')} | "
                f"dates={dates_summary.get('min_date', '?')}..{dates_summary.get('max_date', '?')} "
                f"(IQR={dates_summary.get('iqr_days', '?')}d)",
                flush=True,
            )
        except Exception as exc:
            had_error = True
            wall_s = round(time.perf_counter() - t0, 2)
            peak_rss_mb = rss_mon.stop()
            size_bytes = _dir_size_bytes(run_dir)
            size_mb = round(size_bytes / (1024.0 ** 2), 3)
            err_payload = {
                "experiment_id": "global_v2_full_rivers",
                "git_head": git_head,
                "river_id": rid,
                "year": target_year,
                "status": "error",
                "started_utc": started_utc,
                "finished_utc": _utc_now(),
                "wall_seconds": wall_s,
                "peak_rss_mb": peak_rss_mb,
                "run_dir_bytes": size_bytes,
                "run_dir_mb": size_mb,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc(),
            }
            _atomic_write_json(meta_path, err_payload)
            river_statuses[rid].update(
                {
                    "status": "error",
                    "wall_seconds": wall_s,
                    "peak_rss_mb": peak_rss_mb,
                    "run_dir_mb": size_mb,
                }
            )
            print(
                f"[ERROR] {rid} ({target_year}) | wall={wall_s:.1f}s | peak_rss={peak_rss_mb:.0f}MB | "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
        finally:
            gc.collect()
            _flush_progress("running", None)

    final_status = "completed_with_errors" if had_error else "completed_ok"
    _flush_progress(final_status, None)
    print(f"[DONE] Global v2 finished with status={final_status}", flush=True)
    return 1 if had_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
