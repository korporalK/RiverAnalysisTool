#!/usr/bin/env python3
"""Reproducible 4-reach Brahmaputra analytics runner (Tools 2.1-2.5 & 3.1-3.2).

Matches `outputs/brahmaputra_1996_2025_analysis_v1/run_config.json` and replaces
the untracked external runner (`d:\\Geo-Informatics\\...`) with repository-tracked,
zero-ArcPy code incorporating all Phase 1 audit fixes:
  - Sensor-pair LoD (`lod_multiplier * hypot(u1, u2)`) derived from layer `Uncy_m`
    (15.0 m Landsat 1996-2016, 10.0 m Sentinel-2 2017-2025 -> 41.58 / 35.33 / 27.72 m at 1.96x)
  - Preserved parent `Reach_ID` in per-reach and basin-wide planform CSVs
  - Reach-prefixed `POI_ID` and auto-blocked `Reach_ID` preventing cross-reach collisions
  - Horizon-stratified, monotone CQR uncertainty envelopes with single-step `dt` isolation
  - Automatic Zero-Change Persistence fallback when holdout `Skill_Score_vs_ZeroChange <= 0` OR `ST-Block CV` mean/median skill `<= 0`
  - Explicit `Horizon_Tier` gating (`Observed_Span_Indicative` <= 2050 vs `Exploratory_Speculative`)
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd
from shapely.geometry import LineString
from shapely.ops import linemerge, substring

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

DEFAULT_SOURCE_GPKG = (
    REPO_ROOT / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg"
)
DEFAULT_OUT_DIR = REPO_ROOT / "outputs" / "brahmaputra_1996_2025_analysis_v2"

REACH_DEFINITIONS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "R1_Yarlung_Plateau",
        "prefix": "R1",
        "s_start_km": 0.0,
        "s_end_km": 1680.0,
        "desc": "Yarlung Tsangpo Plateau & high-altitude reaches (km 0-1680)",
    },
    {
        "id": "R2_Tsangpo_Siang_Gorge",
        "prefix": "R2",
        "s_start_km": 1680.0,
        "s_end_km": 2285.0,
        "desc": "Tsangpo Great Bend & Siang Gorge (km 1680-2285)",
    },
    {
        "id": "R3_Assam_Valley",
        "prefix": "R3",
        "s_start_km": 2285.0,
        "s_end_km": 2970.0,
        "desc": "Assam alluvial braided valley (km 2285-2970)",
    },
    {
        "id": "R4_Bangladesh_Jamuna",
        "prefix": "R4",
        "s_start_km": 2970.0,
        "s_end_km": 9999.0,
        "desc": "Bangladesh Jamuna mega-braided reach (km 2970-end)",
    },
)

EXECUTION_ORDER: Tuple[str, ...] = (
    "R4_Bangladesh_Jamuna",
    "R2_Tsangpo_Siang_Gorge",
    "R3_Assam_Valley",
    "R1_Yarlung_Plateau",
)

# 39 SQLite-safe period pairs matching run_config.json (29 annual + 6 5-yr + 3 10-yr + 1 full-span)
DEFAULT_PERIOD_PAIRS: Tuple[Tuple[str, str], ...] = (
    tuple((str(y), str(y + 1)) for y in range(1996, 2025))
    + (
        ("1996", "2000"),
        ("2000", "2005"),
        ("2005", "2010"),
        ("2010", "2015"),
        ("2015", "2020"),
        ("2020", "2025"),
        ("1996", "2005"),
        ("2005", "2015"),
        ("2015", "2025"),
        ("1996", "2025"),
    )
)

DEFAULT_FORECAST_HORIZONS = "2026;2030;2035;2040;2050;2075;2100"
DEFAULT_TRANSECT_SPACING_M = 200.0
DEFAULT_LOD_MULTIPLIER = 1.96
DEFAULT_PRIMARY_MODEL = "Conformal Quantile (CQR)"
DEFAULT_UNCERTAINTY_METHOD = "cqr"
DEFAULT_MAX_TEMPORAL_FOLDS = 8
DEFAULT_MAX_TRAINING_PAIRS = 120
DEFAULT_PRIMARY_MAX_YEAR = 2050


def build_run_config(
    source_gpkg: Path,
    *,
    transect_spacing_m: float = DEFAULT_TRANSECT_SPACING_M,
    lod_multiplier: float = DEFAULT_LOD_MULTIPLIER,
    forecast_horizons: str = DEFAULT_FORECAST_HORIZONS,
    primary_model: str = DEFAULT_PRIMARY_MODEL,
    include_extended_models: bool = True,
    uncertainty_method: str = DEFAULT_UNCERTAINTY_METHOD,
    strict_causal_features: bool = True,
    max_temporal_folds: int = DEFAULT_MAX_TEMPORAL_FOLDS,
    max_training_pairs_per_transect: int = DEFAULT_MAX_TRAINING_PAIRS,
    apply_persistence_fallback: bool = True,
    primary_max_horizon_year: int = DEFAULT_PRIMARY_MAX_YEAR,
) -> Dict[str, Any]:
    """Builds the reproducible run_config.json payload."""
    return {
        "source_gpkg": str(source_gpkg),
        "reaches": [
            {
                "id": r["id"],
                "s_start_km": r["s_start_km"],
                "s_end_km": r["s_end_km"],
                "desc": r["desc"],
            }
            for r in REACH_DEFINITIONS
        ],
        "execution_order": list(EXECUTION_ORDER),
        "transect_spacing_m": float(transect_spacing_m),
        "n_period_pairs": len(DEFAULT_PERIOD_PAIRS),
        "period_pairs": [list(p) for p in DEFAULT_PERIOD_PAIRS],
        "lod_multiplier": float(lod_multiplier),
        "lod_mode": "sensor_pair_hypot_uncy",
        "forecast_horizons": str(forecast_horizons),
        "primary_max_horizon_year": int(primary_max_horizon_year),
        "primary_model": str(primary_model),
        "include_extended_models": bool(include_extended_models),
        "uncertainty_method": str(uncertainty_method),
        "strict_causal_features": bool(strict_causal_features),
        "apply_persistence_fallback": bool(apply_persistence_fallback),
        "enforce_monotone_envelope": True,
        "max_temporal_folds": int(max_temporal_folds),
        "max_training_pairs_per_transect": int(max_training_pairs_per_transect),
    }


def extract_epoch_uncy_map(source_gpkg: Path) -> Dict[int, float]:
    """Reads per-year 1-sigma positional uncertainty (`Uncy_m`) from bankline layers."""
    from river_analysis.io import parse_date_value, read_vector

    year_vals: Dict[int, List[float]] = {}
    for layer_name in ("Annual_Left_Banks", "Annual_Right_Banks"):
        vl = read_vector(str(source_gpkg), layer=layer_name)
        for rec in vl.records:
            yr = rec.get("Year")
            if yr is None:
                dt = parse_date_value(rec.get("Date"))
                yr = dt.year if dt is not None else None
            u = rec.get("Uncy_m")
            if yr is not None and u is not None:
                try:
                    uf = float(u)
                    if uf > 0:
                        year_vals.setdefault(int(yr), []).append(uf)
                except (TypeError, ValueError):
                    continue
    if not year_vals:
        raise ValueError(f"Could not read any valid Uncy_m values from {source_gpkg}")
    return {yr: float(sum(vs) / len(vs)) for yr, vs in sorted(year_vals.items())}


def _load_reach_polygon_from_gpkg(reach_segments_gpkg: Path, reach_id: str) -> Any:
    """Loads an exact reach clip polygon from a pre-built reach_segments.gpkg."""
    from river_analysis.io import read_vector

    vl = read_vector(str(reach_segments_gpkg))
    for g, r in zip(vl.geometries, vl.records):
        rid_val = r.get("Reach_ID") or r.get("reach_id") or r.get("Name")
        if str(rid_val) == str(reach_id):
            return g
    raise ValueError(f"Reach_ID {reach_id!r} not found in {reach_segments_gpkg}")


def _build_reach_clip_polygon(
    source_gpkg: Path,
    s_start_km: float,
    s_end_km: float,
    buffer_m: float = 25000.0,
) -> Tuple[Any, Any]:
    """Builds a station-window corridor clip polygon along the latest reference centerline."""
    from river_analysis.io import read_vector

    cl_vl = read_vector(str(source_gpkg), layer="Annual_Centerlines")
    if not cl_vl.geometries:
        raise ValueError(f"No centerlines found in {source_gpkg}")
    # Select the longest centerline (latest clean full-basin epoch) as stationing guide
    ref_idx = max(range(len(cl_vl.geometries)), key=lambda i: cl_vl.geometries[i].length)
    ref_geom = cl_vl.geometries[ref_idx]
    if ref_geom.geom_type == "MultiLineString":
        merged = linemerge(ref_geom)
        ref_line = merged if isinstance(merged, LineString) else max(ref_geom.geoms, key=lambda g: g.length)
    else:
        ref_line = ref_geom

    total_m = float(ref_line.length)
    s0_m = max(0.0, min(total_m, float(s_start_km) * 1000.0))
    s1_m = max(s0_m + 1000.0, min(total_m, float(s_end_km) * 1000.0))
    sub = substring(ref_line, s0_m, s1_m)
    clip_poly = sub.buffer(buffer_m, cap_style=2, join_style=2)
    return clip_poly, cl_vl.crs


def _clip_layer_to_polygon(
    source_gpkg: Path,
    layer_name: str,
    clip_poly: Any,
    out_gpkg: Path,
    out_layer: str,
) -> str:
    from river_analysis.io import read_vector, write_vector

    vl = read_vector(str(source_gpkg), layer=layer_name)
    geoms, recs = [], []
    for g, r in zip(vl.geometries, vl.records):
        if g is None or g.is_empty:
            continue
        inter = g.intersection(clip_poly)
        if inter is not None and not inter.is_empty:
            geoms.append(inter)
            recs.append(dict(r))
    return write_vector(str(out_gpkg), geoms, recs, crs=vl.crs, layer=out_layer)


def _aggregate_basin_outputs(
    out_dir: Path,
    reach_ids: Sequence[str],
) -> None:
    """Concatenates per-reach outputs while preserving parent Reach_ID and unique POI_IDs."""
    basin_dir = out_dir / "basin_wide"
    basin_dir.mkdir(parents=True, exist_ok=True)

    table_specs = (
        ("tables", "{rid}_forecast_benchmark.csv", "All_Reaches_Forecast_Benchmark.csv", True),
        ("tables", "{rid}_planform_budget.csv", "Basin_Planform_Budget.csv", False),
        ("tables", "{rid}_planform_epochs.csv", "Basin_Planform_Epochs.csv", False),
        ("anomalies", "Summary_Stats_POIs_And_Anomalies.csv", "All_Reaches_POIs_And_Anomalies.csv", True),
        ("anomalies", "QA_Flag_Summary.csv", "All_Reaches_QA_Flag_Summary.csv", True),
        ("tables", "Master_Executive_Summary_Statistics.csv", "All_Reaches_Executive_Summary.csv", True),
    )
    for subdir, pattern, out_name, add_parent in table_specs:
        frames: List[pd.DataFrame] = []
        for rid in reach_ids:
            fp = out_dir / rid / subdir / pattern.format(rid=rid)
            if not fp.is_file():
                continue
            df = pd.read_csv(fp, low_memory=False)
            if add_parent and "Reach_ID" not in df.columns:
                df.insert(0, "Reach_ID", rid)
            elif "Parent_Reach_ID" not in df.columns:
                df.insert(0, "Parent_Reach_ID", rid)
            frames.append(df)
        if frames:
            merged = pd.concat(frames, ignore_index=True)
            if out_name == "All_Reaches_POIs_And_Anomalies.csv" and "POI_ID" in merged.columns:
                dups = int(merged["POI_ID"].duplicated().sum())
                if dups > 0:
                    raise RuntimeError(f"Detected {dups} duplicate POI_IDs across concatenated reaches!")
            merged.to_csv(basin_dir / out_name, index=False)


def run_reach(
    reach_spec: Dict[str, Any],
    *,
    source_gpkg: Path,
    out_dir: Path,
    epoch_uncy_m: Dict[int, float],
    cfg: Dict[str, Any],
    reach_segments_gpkg: Optional[Path] = None,
) -> Dict[str, Any]:
    from river_analysis.anomalies import detect_anomalies_and_pois
    from river_analysis.change import analyze_bank_change, calculate_custom_period_change
    from river_analysis.dynamics import classify_channel_dynamics
    from river_analysis.forecasting import forecast_migration
    from river_analysis.morphometrics import compute_morphometrics
    from river_analysis.planform import analyze_planform_budget
    from river_analysis.reporting import generate_insight_plots, generate_summary_statistics

    rid = reach_spec["id"]
    r_prefix = reach_spec["prefix"]
    r_dir = out_dir / rid
    tables_dir = r_dir / "tables"
    figs_dir = r_dir / "figures"
    anom_dir = r_dir / "anomalies"
    for d in (r_dir, tables_dir, figs_dir, anom_dir):
        d.mkdir(parents=True, exist_ok=True)

    clip_gpkg = r_dir / f"{rid}_clipped.gpkg"
    analytics_gpkg = r_dir / f"{rid}_analytics.gpkg"
    t0 = time.perf_counter()

    if reach_segments_gpkg is not None:
        print(f"[{rid}] Loading exact reach polygon from {reach_segments_gpkg}...", flush=True)
        clip_poly = _load_reach_polygon_from_gpkg(reach_segments_gpkg, rid)
    else:
        print(f"[{rid}] Clipping km {reach_spec['s_start_km']}-{reach_spec['s_end_km']}...", flush=True)
        clip_poly, _ = _build_reach_clip_polygon(
            source_gpkg, reach_spec["s_start_km"], reach_spec["s_end_km"]
        )
    for lyr in ("Annual_Left_Banks", "Annual_Right_Banks", "Annual_Centerlines", "Annual_River_Polygons"):
        _clip_layer_to_polygon(source_gpkg, lyr, clip_poly, clip_gpkg, lyr)

    print(f"[{rid}] Tool 2.1 analyze_bank_change (spacing={cfg['transect_spacing_m']}m)...", flush=True)
    chg = analyze_bank_change(
        left_bank=f"{clip_gpkg}/Annual_Left_Banks",
        right_bank=f"{clip_gpkg}/Annual_Right_Banks",
        date_field="Date",
        transect_spacing=float(cfg["transect_spacing_m"]),
        out_transects=f"{analytics_gpkg}/transects",
        out_baseline=f"{analytics_gpkg}/baseline",
        out_intersects=f"{analytics_gpkg}/intersects",
    )

    period_pairs = [(p[0], p[1]) for p in cfg["period_pairs"]]
    print(f"[{rid}] Tool 2.2 calculate_custom_period_change ({len(period_pairs)} pairs)...", flush=True)
    calculate_custom_period_change(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        baseline=chg.baseline_path,
        date_field="Date",
        period_mode="Custom",
        period_combinations=period_pairs,
        lod_multiplier=float(cfg["lod_multiplier"]),
    )

    print(f"[{rid}] Tool 2.3 compute_morphometrics...", flush=True)
    compute_morphometrics(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        baseline=chg.baseline_path,
        date_field="Date",
    )

    print(f"[{rid}] Tool 2.4 classify_channel_dynamics (lod_multiplier={cfg['lod_multiplier']})...", flush=True)
    classify_channel_dynamics(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        date_field="Date",
        period_mode="All Available NBM Periods (from layer)",
        dynamics_config={"lod_multiplier": float(cfg["lod_multiplier"])},
    )

    print(f"[{rid}] Tool 2.5 analyze_planform_budget (sensor-pair LoD, reach_label={rid})...", flush=True)
    pb = analyze_planform_budget(
        river_polygons=str(clip_gpkg),
        centerlines=str(clip_gpkg),
        polygons_layer="Annual_River_Polygons",
        centerlines_layer="Annual_Centerlines",
        date_field="Date",
        period_combinations=period_pairs,
        reach_label=rid,
        epoch_uncy_m=epoch_uncy_m,
        lod_multiplier=float(cfg["lod_multiplier"]),
        out_budget_table=str(analytics_gpkg),
        out_csv_path=str(tables_dir / f"{rid}_planform_budget.csv"),
    )
    if not pb.epoch_metrics_df.empty:
        pb.epoch_metrics_df.to_csv(tables_dir / f"{rid}_planform_epochs.csv", index=False)

    print(f"[{rid}] Tool 3.1 forecast_migration ({cfg['primary_model']})...", flush=True)
    fc = forecast_migration(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        baseline=chg.baseline_path,
        date_field="Date",
        forecast_horizons=cfg["forecast_horizons"],
        model_family=cfg["primary_model"],
        out_forecast_banklines=f"{analytics_gpkg}/Forecast_Banklines",
        out_forecast_centerlines=f"{analytics_gpkg}/Forecast_Centerlines",
        out_forecast_polygons=f"{analytics_gpkg}/Forecast_River_Polygons",
        out_hazard_corridor=f"{analytics_gpkg}/Forecast_Uncertainty_Corridors",
        out_metrics_table=str(tables_dir / f"{rid}_forecast_benchmark.csv"),
        out_figures_dir=str(figs_dir),
        uncertainty_method=cfg["uncertainty_method"],
        include_extended_models=bool(cfg["include_extended_models"]),
        strict_causal_features=bool(cfg["strict_causal_features"]),
        max_temporal_folds=int(cfg["max_temporal_folds"]),
        max_training_pairs_per_transect=int(cfg["max_training_pairs_per_transect"]),
        apply_persistence_fallback=bool(cfg["apply_persistence_fallback"]),
        primary_max_horizon_year=int(cfg["primary_max_horizon_year"]),
        enforce_monotone_envelope=bool(cfg["enforce_monotone_envelope"]),
    )
    if not fc.spatial_cv_df.empty:
        fc.spatial_cv_df.to_csv(tables_dir / f"{rid}_spatiotemporal_cv.csv", index=False)
    if not fc.horizon_cv_df.empty:
        fc.horizon_cv_df.to_csv(tables_dir / f"{rid}_multi_horizon_cv.csv", index=False)
    if not fc.pi_coverage_df.empty:
        fc.pi_coverage_df.to_csv(tables_dir / f"{rid}_pi_coverage_and_winkler.csv", index=False)

    print(f"[{rid}] Tool 3.2 summary stats + plots + anomalies (prefix={r_prefix})...", flush=True)
    generate_summary_statistics(
        transects=chg.transects_path,
        out_tables_path=str(analytics_gpkg),
        out_csv_dir=str(tables_dir),
        forecast_result=fc,
    )
    generate_insight_plots(
        out_figures_dir=str(figs_dir),
        benchmark_df=fc.benchmark_df,
        forecast_result=fc,
    )
    detect_anomalies_and_pois(
        transects=chg.transects_path,
        intersects=chg.intersects_path,
        planform_budget=pb,
        forecast_result=fc,
        out_gpkg=str(anom_dir / f"{rid}_anomalies.gpkg"),
        out_geojson=str(anom_dir / f"{rid}_anomalies.geojson"),
        out_csv_dir=str(anom_dir),
        lod_multiplier=float(cfg["lod_multiplier"]),
        reach_prefix=r_prefix,
    )

    wall_s = round(time.perf_counter() - t0, 2)
    return {
        "reach_id": rid,
        "n_transects": int(chg.n_transects),
        "best_rmse_c_m": round(float(fc.best_rmse_c), 3),
        "effective_model_name": fc.model_metadata.get("effective_model_name"),
        "persistence_fallback_applied": bool(fc.model_metadata.get("persistence_fallback_applied")),
        "persistence_fallback_reason": fc.model_metadata.get("persistence_fallback_reason"),
        "st_block_cv_skill_mean": fc.validation_summary.get("spatiotemporal_block_cv_rmse_c_skill"),
        "st_block_cv_skill_median": fc.validation_summary.get("spatiotemporal_block_cv_rmse_c_skill_median"),
        "wall_seconds": wall_s,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Reproducible 4-reach Brahmaputra analytics runner.")
    p.add_argument("--source-gpkg", type=Path, default=DEFAULT_SOURCE_GPKG, help="Merged 1996-2025 Brahmaputra GeoPackage")
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for R1-R4 and basin_wide results")
    p.add_argument("--reaches", type=str, default=",".join(EXECUTION_ORDER), help="Comma-separated reach IDs to run")
    p.add_argument("--spacing", type=float, default=DEFAULT_TRANSECT_SPACING_M, help="Transect spacing in meters")
    p.add_argument("--lod-multiplier", type=float, default=DEFAULT_LOD_MULTIPLIER, help="LoD multiplier (default: 1.96)")
    p.add_argument("--horizons", type=str, default=DEFAULT_FORECAST_HORIZONS, help="Semicolon-separated forecast horizons")
    p.add_argument("--dry-run", action="store_true", help="Validate config & sensor-pair LoD without executing analytics")
    p.add_argument(
        "--reach-segments-gpkg",
        type=Path,
        default=None,
        help="Optional pre-built reach_segments.gpkg for exact apples-to-apples reach clipping",
    )
    return p


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    args = build_parser().parse_args(argv)
    source_gpkg = Path(args.source_gpkg).resolve()
    out_dir = Path(args.out_dir).resolve()
    cfg = build_run_config(
        source_gpkg,
        transect_spacing_m=args.spacing,
        lod_multiplier=args.lod_multiplier,
        forecast_horizons=args.horizons,
    )

    spec_by_id = {r["id"]: r for r in REACH_DEFINITIONS}
    requested = [x.strip() for x in args.reaches.split(",") if x.strip()]
    unknown = [x for x in requested if x not in spec_by_id]
    if unknown:
        raise ValueError(f"Unknown reach ID(s): {unknown}. Valid: {sorted(spec_by_id)}")

    if args.dry_run:
        from river_analysis.planform import compute_sensor_pair_lod_m

        uncy_info = {}
        if source_gpkg.is_file():
            uncy_info = extract_epoch_uncy_map(source_gpkg)
        payload = {
            "dry_run": True,
            "source_gpkg_exists": source_gpkg.is_file(),
            "requested_reaches": requested,
            "n_period_pairs": cfg["n_period_pairs"],
            "sensor_pair_lod_m_examples": {
                "landsat_landsat_15_15": round(compute_sensor_pair_lod_m(15.0, 15.0, args.lod_multiplier), 4),
                "landsat_s2_15_10": round(compute_sensor_pair_lod_m(15.0, 10.0, args.lod_multiplier), 4),
                "s2_s2_10_10": round(compute_sensor_pair_lod_m(10.0, 10.0, args.lod_multiplier), 4),
            },
            "epoch_uncy_years_detected": len(uncy_info),
            "config": cfg,
        }
        print(json.dumps(payload, indent=2), flush=True)
        return 0

    if not source_gpkg.is_file():
        raise FileNotFoundError(f"Merged GeoPackage not found: {source_gpkg}")

    reach_seg_gpkg = Path(args.reach_segments_gpkg).resolve() if args.reach_segments_gpkg else None
    if reach_seg_gpkg is not None and not reach_seg_gpkg.is_file():
        raise FileNotFoundError(f"reach_segments.gpkg not found: {reach_seg_gpkg}")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run_config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    epoch_uncy_m = extract_epoch_uncy_map(source_gpkg)

    summaries = []
    status_path = out_dir / "reach_status.json"
    status_map: Dict[str, Any] = {}
    if status_path.is_file():
        try:
            status_map = json.loads(status_path.read_text(encoding="utf-8"))
        except Exception:
            status_map = {}

    for rid in requested:
        res_r = run_reach(
            spec_by_id[rid],
            source_gpkg=source_gpkg,
            out_dir=out_dir,
            epoch_uncy_m=epoch_uncy_m,
            cfg=cfg,
            reach_segments_gpkg=reach_seg_gpkg,
        )
        summaries.append(res_r)
        status_map[rid] = {"status": "DONE", **res_r}
        status_path.write_text(json.dumps(status_map, indent=2), encoding="utf-8")

    _aggregate_basin_outputs(out_dir, requested)
    (out_dir / "run_summary.json").write_text(
        json.dumps(
            {
                "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "reaches": summaries,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[DONE] 4-reach Brahmaputra analytics complete -> {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
