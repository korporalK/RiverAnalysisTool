"""
End-to-End No-GEE Sentinel-2 + Copernicus DEM River Bankline Pipeline (Stages 1 -> 4).

Orchestrates:
  Stage 1: STAC Sentinel-2 L2A + Copernicus GLO-30 DEM ingestion snapped to UTM
  Stage 2: SCL + optical + Landsat fallback Void-Infill & Spectral Composites
  Stage 3: Local Water-Seeded Otsu Thresholding + Terrain Derivatives (10-band Int16 + DEM)
  Stage 4: Vector Bankline Extraction -> Test FGDB (EPSG:3857), UTM QA Gate, Parity CSV & Figure

Enforces strict read-only protection on `Ganga.gdb` and `Ganga_Current_Banklines.gdb`.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence

from scripts.pipelines.nogee_pipeline import BENCHMARK_REACHES
from scripts.pipelines.nogee_pipeline.stage01_ingest_and_snap import ingest_and_snap_reach
from scripts.pipelines.nogee_pipeline.stage02_mask_and_composite import mask_and_composite
from scripts.pipelines.nogee_pipeline.stage03_adaptive_otsu_and_terrain import export_stage3_products
from scripts.pipelines.nogee_pipeline.stage04_qa_gate import (
    COORDINATOR_ARTIFACT_DIR,
    DEFAULT_CENTERLINE_FC,
    DEFAULT_PARITY_CSV,
    DEFAULT_PARITY_FIG,
    DEFAULT_TEST_GDB,
    REPO_ROOT,
    aggregate_nogee_banklines_to_gdb,
    assert_safe_gdb,
    compute_parity_and_qa_metrics,
    ensure_gdb,
    extract_reach_banklines_to_gdb,
    load_full_centerline_3857,
    render_parity_comparison_figure,
)


DEFAULT_OUT_DIR = os.path.join(REPO_ROOT, "scratch", "nogee_2022_outputs")
DEFAULT_CACHE_DIR = os.path.join(REPO_ROOT, "scratch", "nogee_stac_cache")
DEFAULT_LANDSAT_DIR = os.path.join(REPO_ROOT, "scratch", "Landsat_Ganga_2022")


def run_nogee_pipeline(
    reaches: Optional[Sequence[str]] = None,
    out_gdb: str = DEFAULT_TEST_GDB,
    out_dir: str = DEFAULT_OUT_DIR,
    cache_dir: str = DEFAULT_CACHE_DIR,
    landsat_dir: str = DEFAULT_LANDSAT_DIR,
    centerline_fc: str = DEFAULT_CENTERLINE_FC,
    out_csv: str = DEFAULT_PARITY_CSV,
    out_fig: str = DEFAULT_PARITY_FIG,
    copy_artifact_dir: Optional[str] = COORDINATOR_ARTIFACT_DIR,
    year: int = 2022,
    start_date: str = "2022-10-15",
    end_date: str = "2022-11-30",
    max_cloud_pct: float = 60.0,
    max_dates: int = 6,
    max_workers: int = 8,
    skip_figure: bool = False,
) -> Dict[str, Any]:
    """
    Execute the complete No-GEE pipeline (Stages 1-4) across the requested reaches.
    Immediately rejects protected production GDBs (`Ganga.gdb`, `Ganga_Current_Banklines.gdb`).
    """
    safe_gdb = assert_safe_gdb(out_gdb)
    ensure_gdb(safe_gdb)

    reach_list = list(reaches) if reaches else list(BENCHMARK_REACHES.keys())
    unknown = [r for r in reach_list if r not in BENCHMARK_REACHES]
    if unknown:
        raise ValueError(
            f"Unknown benchmark reach(es): {unknown}. Available: {list(BENCHMARK_REACHES.keys())}"
        )

    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)

    guide_3857 = load_full_centerline_3857(centerline_fc)
    reach_specs: List[Dict[str, Any]] = []
    reach_results: Dict[str, Dict[str, Any]] = {}

    t_all = time.perf_counter()
    for reach in reach_list:
        t0 = time.perf_counter()
        cfg = BENCHMARK_REACHES[reach]
        print(f"\n=== [{reach}] Stage 1: STAC Sentinel-2 + DEM Ingest & Snap ===", flush=True)
        stage1 = ingest_and_snap_reach(
            reach_name=reach,
            bbox_wgs84=cfg["bbox_wgs84"],
            target_grid_10m=None,
            target_grid_30m=None,
            cache_dir=cache_dir,
            start_date=start_date,
            end_date=end_date,
            max_cloud_pct=max_cloud_pct,
            max_dates=max_dates,
            max_workers=max_workers,
        )
        print(
            f"    Scenes total={stage1['n_stac_scenes_total']}, dates_used={stage1['n_dates_used']}, "
            f"elapsed={stage1['ingest_seconds']:.1f}s",
            flush=True,
        )

        print(f"=== [{reach}] Stage 2: SCL Masking, Landsat Void-Infill & Composite ===", flush=True)
        stage2 = mask_and_composite(
            stage1,
            landsat_dir=landsat_dir,
            mask_cirrus=True,
        )
        print(f"    Stats: {stage2['stats']}", flush=True)

        print(f"=== [{reach}] Stage 3: Water-Seeded Otsu + Terrain Derivatives ===", flush=True)
        reach_out_dir = os.path.join(out_dir, reach)
        os.makedirs(reach_out_dir, exist_ok=True)
        stage3 = export_stage3_products(
            reach_name=reach,
            stage2_data=stage2,
            guide_line_wgs84_or_proj=(guide_3857, "EPSG:3857"),
            out_dir=reach_out_dir,
        )
        print(f"    Thresholds: {stage3['thresholds']}", flush=True)

        print(f"=== [{reach}] Stage 4a: Bankline Extraction -> {os.path.basename(safe_gdb)} ===", flush=True)
        stage4_ext = extract_reach_banklines_to_gdb(
            reach_name=reach,
            nogee_masks_tif=stage3["masks_tif"],
            nogee_dem_tif=stage3["dem_tif"],
            ref_masks_tif=cfg["ref_mask_path"],
            ref_dem_tif=cfg["ref_dem_path"],
            bbox_wgs84=cfg["bbox_wgs84"],
            crs_epsg=cfg["crs_epsg"],
            out_gdb=safe_gdb,
            centerline_fc=centerline_fc,
            year=year,
            update_aggregates=False,
        )
        print(
            f"    NoGEE QA: {stage4_ext['nogee_qa']} | Reach elapsed={time.perf_counter()-t0:.1f}s",
            flush=True,
        )

        spec = {
            "reach_name": reach,
            "nogee_masks_tif": stage3["masks_tif"],
            "nogee_dem_tif": stage3["dem_tif"],
            "nogee_config_csv": stage3["config_csv"],
            "ref_masks_tif": cfg["ref_mask_path"],
            "ref_dem_tif": cfg["ref_dem_path"],
            "ref_config_csv": cfg["ref_config_path"],
            "extraction_result": stage4_ext,
        }
        reach_specs.append(spec)
        reach_results[reach] = {
            "stage1": stage1,
            "stage2": stage2,
            "stage3": stage3,
            "stage4": stage4_ext,
        }

    agg_lb, agg_rb = aggregate_nogee_banklines_to_gdb(safe_gdb, year=year)
    print(f"\n=== Stage 4b: Parity Metrics & QA Gate ===", flush=True)
    parity_df = compute_parity_and_qa_metrics(
        reach_specs=reach_specs,
        out_csv_path=out_csv,
        copy_artifact_dir=copy_artifact_dir,
    )
    print(parity_df.to_string(index=False), flush=True)

    fig_path: Optional[str] = None
    if not skip_figure:
        print(f"\n=== Stage 4c: Visual Comparison Figure ===", flush=True)
        fig_path = render_parity_comparison_figure(
            reach_specs=reach_specs,
            parity_df=parity_df,
            out_png_path=out_fig,
            copy_artifact_dir=copy_artifact_dir,
        )
        print(f"    Figure written: {fig_path}", flush=True)

    print(
        f"\nCompleted No-GEE pipeline across {reach_list} in {time.perf_counter()-t_all:.1f}s "
        f"(GDB={safe_gdb}, agg_LB={os.path.basename(agg_lb)}, agg_RB={os.path.basename(agg_rb)}).",
        flush=True,
    )
    return {
        "out_gdb": safe_gdb,
        "agg_lb": agg_lb,
        "agg_rb": agg_rb,
        "parity_df": parity_df,
        "parity_csv": out_csv,
        "figure_png": fig_path,
        "reach_results": reach_results,
    }


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run end-to-end No-GEE Sentinel-2 + Copernicus DEM bankline pipeline (Stages 1-4)."
    )
    parser.add_argument(
        "--reaches",
        nargs="+",
        default=list(BENCHMARK_REACHES.keys()),
        choices=list(BENCHMARK_REACHES.keys()),
        help="Subset of benchmark reaches to process (default: all 4).",
    )
    parser.add_argument(
        "--out-gdb",
        default=DEFAULT_TEST_GDB,
        help="Target FileGDB (must NOT be Ganga.gdb or Ganga_Current_Banklines.gdb).",
    )
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR)
    parser.add_argument("--landsat-dir", default=DEFAULT_LANDSAT_DIR)
    parser.add_argument("--centerline-fc", default=DEFAULT_CENTERLINE_FC)
    parser.add_argument("--out-csv", default=DEFAULT_PARITY_CSV)
    parser.add_argument("--out-fig", default=DEFAULT_PARITY_FIG)
    parser.add_argument("--year", type=int, default=2022)
    parser.add_argument("--start-date", default="2022-10-15")
    parser.add_argument("--end-date", default="2022-11-30")
    parser.add_argument("--max-cloud-pct", type=float, default=60.0)
    parser.add_argument("--max-dates", type=int, default=6)
    parser.add_argument("--max-workers", type=int, default=8)
    parser.add_argument("--skip-figure", action="store_true")
    parser.add_argument("--no-artifact-copy", action="store_true")
    parser.add_argument(
        "--strict-qa",
        action="store_true",
        help="Exit non-zero if any reach fails qa_gate_passed.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    # Enforce protected-GDB check immediately on CLI startup before any work
    assert_safe_gdb(args.out_gdb)
    res = run_nogee_pipeline(
        reaches=args.reaches,
        out_gdb=args.out_gdb,
        out_dir=args.out_dir,
        cache_dir=args.cache_dir,
        landsat_dir=args.landsat_dir,
        centerline_fc=args.centerline_fc,
        out_csv=args.out_csv,
        out_fig=args.out_fig,
        copy_artifact_dir=None if args.no_artifact_copy else COORDINATOR_ARTIFACT_DIR,
        year=args.year,
        start_date=args.start_date,
        end_date=args.end_date,
        max_cloud_pct=args.max_cloud_pct,
        max_dates=args.max_dates,
        max_workers=args.max_workers,
        skip_figure=args.skip_figure,
    )
    if args.strict_qa and not bool(res["parity_df"]["qa_gate_passed"].all()):
        print("ERROR: One or more reaches failed qa_gate_passed.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
