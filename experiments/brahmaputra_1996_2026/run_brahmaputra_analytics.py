#!/usr/bin/env python3
"""End-to-end Tool 2 (2.1-2.4) & Tool 3 (3.1-3.2) analytics runner for the merged Brahmaputra GPKG."""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

DEFAULT_MERGED_GPKG = REPO_ROOT / "outputs" / "brahmaputra_1996_2026" / "brahmaputra_1996_2025_merged.gpkg"
DEFAULT_OUT_DIR = REPO_ROOT / "outputs" / "brahmaputra_1996_2026" / "analytics"
DECADE_ANCHOR_PAIRS: Tuple[Tuple[int, int], ...] = (
    (1996, 2005),
    (2005, 2015),
    (2015, 2025),
    (1996, 2010),
    (2010, 2025),
    (1996, 2025),
    (2017, 2025),
)


def build_sqlite_safe_periods(available_dates: Sequence[datetime.date]) -> List[Tuple[datetime.date, datetime.date]]:
    """
    Build consecutive annual pairs plus key decadal/multi-decadal intervals.

    Avoids Tool 2.2's `all_pairwise` explosion (30 years -> 435 pairs -> >3,900
    columns, exceeding SQLite's 2,000-column limit in GeoPackage tables).
    """
    ordered = sorted(set(available_dates))
    if len(ordered) < 2:
        raise ValueError("At least two distinct epoch dates are required for period analysis.")

    by_year: Dict[int, datetime.date] = {}
    for d in ordered:
        by_year.setdefault(d.year, d)

    pairs: List[Tuple[datetime.date, datetime.date]] = []
    seen = set()

    for i in range(len(ordered) - 1):
        pair = (ordered[i], ordered[i + 1])
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)

    for y1, y2 in DECADE_ANCHOR_PAIRS:
        if y1 in by_year and y2 in by_year and by_year[y1] < by_year[y2]:
            pair = (by_year[y1], by_year[y2])
            if pair not in seen:
                seen.add(pair)
                pairs.append(pair)

    full_span = (ordered[0], ordered[-1])
    if full_span[0] < full_span[1] and full_span not in seen:
        seen.add(full_span)
        pairs.append(full_span)

    return pairs


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run Tools 2.1-2.4 and 3.1-3.2 on merged Brahmaputra banklines.")
    p.add_argument("--merged-gpkg", type=Path, default=DEFAULT_MERGED_GPKG, help="Merged multi-year GeoPackage path")
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for analytics GPKG, CSVs, figures")
    p.add_argument("--spacing", type=float, default=500.0, help="Transect spacing in meters (default: 500.0)")
    p.add_argument("--horizons", type=str, default="2030;2035;2040;2050", help="Semicolon-separated forecast horizons")
    p.add_argument("--model", type=str, default="Gradient Boosting (HistGBR)", help="Forecast model family")
    p.add_argument("--uncertainty-method", type=str, default="cqr", help="Uncertainty method: cqr | ekf_hybrid | empirical")
    p.add_argument("--spatial-cv-folds", type=int, default=5, help="Spatio-temporal blocked CV folds (default: 5)")
    return p


def run_analytics(args: argparse.Namespace) -> int:
    from river_analysis.change import analyze_bank_change, calculate_custom_period_change, resolve_date_field
    from river_analysis.dynamics import classify_channel_dynamics
    from river_analysis.forecasting import forecast_migration
    from river_analysis.io import parse_date_value, read_vector
    from river_analysis.morphometrics import compute_morphometrics
    from river_analysis.reporting import generate_insight_plots, generate_summary_statistics

    merged_gpkg = Path(args.merged_gpkg).resolve()
    if not merged_gpkg.is_file():
        raise FileNotFoundError(f"Merged GeoPackage not found: {merged_gpkg}")

    out_dir = Path(args.out_dir).resolve()
    tables_dir = out_dir / "tables"
    figures_dir = out_dir / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    tables_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    analytics_gpkg = out_dir / "brahmaputra_analytics.gpkg"
    transects_path = f"{analytics_gpkg}/transects"
    baseline_path = f"{analytics_gpkg}/baseline"
    intersects_path = f"{analytics_gpkg}/intersects"

    t0 = time.perf_counter()
    print(f"[2.1] Running analyze_bank_change (spacing={args.spacing}m)...", flush=True)
    chg = analyze_bank_change(
        left_bank=f"{merged_gpkg}/Annual_Left_Banks",
        right_bank=f"{merged_gpkg}/Annual_Right_Banks",
        date_field="Date",
        transect_spacing=float(args.spacing),
        out_transects=transects_path,
        out_baseline=baseline_path,
        out_intersects=intersects_path,
    )
    print(f"[2.1] Done: {chg.n_transects} transects across years {chg.years[0]}..{chg.years[-1]}", flush=True)

    i_vl = read_vector(intersects_path)
    i_cols = list(i_vl.records[0].keys()) if i_vl.records else []
    d_field = resolve_date_field(i_cols, "Date")
    avail_dates = sorted({d for r in i_vl.records if (d := parse_date_value(r.get(d_field))) is not None})
    period_pairs = build_sqlite_safe_periods(avail_dates)

    print(f"[2.2] Running calculate_custom_period_change ({len(period_pairs)} SQLite-safe periods)...", flush=True)
    cp = calculate_custom_period_change(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        baseline=chg.baseline_path,
        date_field="Date",
        period_mode="Custom",
        period_combinations=period_pairs,
    )
    print(f"[2.2] Done: added {len(cp.get('fields_added', []))} NBM/EPR fields", flush=True)

    print("[2.3] Running compute_morphometrics (29 canonical fields + Normal_Width_m)...", flush=True)
    morph = compute_morphometrics(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        baseline=chg.baseline_path,
        date_field="Date",
    )
    print(f"[2.3] Done: {morph.get('n_transects', chg.n_transects)} transects enriched", flush=True)

    print("[2.4] Running classify_channel_dynamics (width-normalized LoD physics)...", flush=True)
    dyn = classify_channel_dynamics(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        date_field="Date",
        period_mode="All Available NBM Periods (from layer)",
    )
    print(f"[2.4] Done: classified {len(dyn.get('periods', []))} periods", flush=True)

    print(f"[3.1] Running forecast_migration (model={args.model}, horizons={args.horizons})...", flush=True)
    fc = forecast_migration(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        baseline=chg.baseline_path,
        date_field="Date",
        forecast_horizons=args.horizons,
        model_family=args.model,
        out_forecast_banklines=f"{analytics_gpkg}/Forecast_Banklines",
        out_forecast_centerlines=f"{analytics_gpkg}/Forecast_Centerlines",
        out_forecast_polygons=f"{analytics_gpkg}/Forecast_River_Polygons",
        out_hazard_corridor=f"{analytics_gpkg}/Forecast_Uncertainty_Corridors",
        out_metrics_table=str(tables_dir / "Model_Comparative_Benchmark_Metrics.csv"),
        out_figures_dir=str(figures_dir),
        uncertainty_method=args.uncertainty_method,
        spatial_cv_folds=int(args.spatial_cv_folds),
        use_log_width=True,
        strict_causal_features=True,
    )
    print(f"[3.1] Done: best_rmse_c={fc.best_rmse_c:.2f}m | horizons={fc.horizons}", flush=True)

    print("[3.2] Running generate_summary_statistics + generate_insight_plots...", flush=True)
    tables = generate_summary_statistics(
        transects=chg.transects_path,
        out_tables_path=str(analytics_gpkg),
        out_csv_dir=str(tables_dir),
        forecast_result=fc,
    )
    df_t = read_vector(chg.transects_path).to_dataframe(include_geometry=False)
    figures = generate_insight_plots(
        out_figures_dir=str(figures_dir),
        benchmark_df=fc.benchmark_df,
        forecast_result=fc,
        transects_df=df_t,
    )

    wall_s = round(time.perf_counter() - t0, 2)
    summary: Dict[str, Any] = {
        "merged_gpkg": str(merged_gpkg),
        "analytics_gpkg": str(analytics_gpkg),
        "n_transects": int(chg.n_transects),
        "years": [int(y) for y in chg.years],
        "n_periods": len(period_pairs),
        "spacing_m": float(args.spacing),
        "horizons": [int(h) for h in fc.horizons],
        "model_family": args.model,
        "best_rmse_c_m": round(float(fc.best_rmse_c), 3),
        "tables_dir": str(tables_dir),
        "figures_dir": str(figures_dir),
        "n_tables": len(tables) if isinstance(tables, dict) else None,
        "n_figures": len(figures) if isinstance(figures, dict) else None,
        "wall_seconds": wall_s,
    }
    summary_path = out_dir / "analytics_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"[DONE] Analytics pipeline complete in {wall_s:.1f}s -> {summary_path}", flush=True)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_analytics(args)


if __name__ == "__main__":
    raise SystemExit(main())
