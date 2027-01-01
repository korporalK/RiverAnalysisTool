# -*- coding: utf-8 -*-
"""
river_analysis.cli
==================

Unified Click CLI (`river-analysis`) covering Part 1 (Tool 1.1) through
Part 3 (Tool 3.2) plus credential diagnostics, with zero ArcPy dependency.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Optional, Tuple, Union

import click

import river_analysis
from river_analysis._logging import configure_logging, run_preflight_checks
from river_analysis._resources import parse_auto_int
from river_analysis.anomalies import detect_anomalies_and_pois
from river_analysis.change import analyze_bank_change, calculate_custom_period_change
from river_analysis.credentials import CredentialsConfig
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import extract_banklines, normalize_source_mode
from river_analysis.forecasting import (
    BASE_MODEL_NAMES,
    EXTENDED_MODEL_NAMES,
    forecast_migration,
    parse_forecast_horizons,
)
from river_analysis.io import read_vector
from river_analysis.morphometrics import compute_morphometrics
from river_analysis.planform import analyze_planform_budget
from river_analysis.reporting import generate_insight_plots, generate_summary_statistics


class GroupedCommandGroup(click.Group):
    """Click group rendering commands cleanly grouped across Parts 1-3."""

    _COMMAND_GROUPS = (
        ("Part 1 - Extraction", ("extract",)),
        ("Part 2 - Track 2A: Transects", ("change", "custom-period", "morphometrics", "dynamics")),
        ("Part 2 - Track 2B: Polygons", ("planform-budget",)),
        ("Part 3 - Forecasting, QA & Reporting", ("forecast", "anomalies", "summarize")),
        ("Diagnostics", ("doctor", "check-credentials")),
    )

    def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        commands = {name: self.get_command(ctx, name) for name in self.list_commands(ctx)}
        commands = {k: v for k, v in commands.items() if v is not None and not v.hidden}
        if not commands:
            return
        limit = formatter.width - 6 - max(len(cmd) for cmd in commands)
        seen = set()
        with formatter.section("Commands"):
            for group_label, names in self._COMMAND_GROUPS:
                rows = []
                for name in names:
                    cmd = commands.get(name)
                    if cmd is not None:
                        seen.add(name)
                        rows.append((name, cmd.get_short_help_str(limit)))
                if rows:
                    formatter.write_text(f"[{group_label}]")
                    formatter.write_dl(rows)
            extra_rows = [
                (name, cmd.get_short_help_str(limit))
                for name, cmd in commands.items()
                if name not in seen
            ]
            if extra_rows:
                formatter.write_text("[Other]")
                formatter.write_dl(extra_rows)


def _parse_source_mode_option(ctx: click.Context, param: click.Parameter, value: str) -> str:
    try:
        return normalize_source_mode(value)
    except ValueError as exc:
        raise click.BadParameter(str(exc), ctx=ctx, param=param) from exc


@click.group(
    cls=GroupedCommandGroup,
    help=(
        "River Analysis Open-Source CLI (zero ArcPy): end-to-end river bankline extraction "
        "(Part 1), historical bank change & morphometrics (Part 2), and migration forecasting "
        "& reporting (Part 3)."
    ),
)
@click.option(
    "--log-level",
    default="INFO",
    show_default=True,
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"], case_sensitive=False),
    help="Console/file logging verbosity.",
)
@click.option("--log-file", default=None, help="Optional path to write a detailed debug log file.")
@click.version_option(version=river_analysis.__version__, prog_name="river-analysis")
def main(log_level: str = "INFO", log_file: Optional[str] = None) -> None:
    """Top-level `river-analysis` command group."""
    configure_logging(level=log_level, log_file=log_file)


@main.command(
    "extract",
    help=(
        "Tool 1.1: Extract annual river polygons, left/right banklines, and centerlines "
        "from Sentinel-2 & Landsat imagery via the 9-Step Polygon-First Engine."
    ),
)
@click.option("--guide", default=None, help="River guide polyline (.shp, .gpkg, .gdb/layer, or .geojson) digitized upstream-to-downstream.")
@click.option("--config", "river_config", default=None, help="Optional river ID or path to a declarative river configuration YAML.")
@click.option(
    "--source-mode",
    default="nogee_stac",
    show_default=True,
    callback=_parse_source_mode_option,
    help=(
        "Imagery source backend: 'nogee_stac' (free public Cloud STAC Sentinel-2 + Landsat infill, no login required), "
        "'m2m_download' (Copernicus CDSE + USGS M2M), or 'local_tiles' (local GeoTIFF folder). "
        "Also accepts GUI labels such as 'Cloud STAC (Sentinel-2 & Landsat)'."
    ),
)
@click.option("--start-year", default=2022, type=int, show_default=True, help="First calendar year to extract.")
@click.option("--end-year", default=None, type=int, help="Last calendar year to extract (defaults to --start-year).")
@click.option("--sensor", default="Auto (Sentinel-2 >=2016, Landsat <2016)", show_default=True, help="Optical sensor selection rule.")
@click.option("--buffer-km", default=10.0, type=float, show_default=True, help="Corridor search half-width around the guide polyline in kilometers.")
@click.option("--water-offset", default=0.0, type=float, show_default=True, help="Manual offset added to the adaptive MNDWI Otsu water threshold (negative = more water).")
@click.option("--min-area-ha", default=1.5, type=float, show_default=True, help="Minimum contiguous water polygon area in hectares to retain.")
@click.option("--out", "out_path", required=True, help="Output GeoPackage (.gpkg) or File Geodatabase (.gdb) path.")
@click.option("--out-left-bank", default="Annual_Left_Banks", show_default=True, help="Output layer name for extracted left banklines.")
@click.option("--out-right-bank", default="Annual_Right_Banks", show_default=True, help="Output layer name for extracted right banklines.")
@click.option("--out-centerline", default="Annual_Centerlines", show_default=True, help="Output layer name for extracted centerlines.")
@click.option("--out-polygon", default="Annual_River_Polygons", show_default=True, help="Output layer name for extracted river channel polygons.")
@click.option("--tiles-dir", default=None, help="Directory of local GeoTIFFs or persistent tile cache folder.")
@click.option("--dem", "dem_path", default=None, help="Optional DEM raster/VRT path (or 'auto_vsicurl' for Copernicus GLO-30) used when --use-dem-barrier is set.")
@click.option(
    "--use-dem-barrier",
    is_flag=True,
    default=False,
    help="Enable optional 3D DEM valley-wall barrier for confined mountain/gorge reaches (off by default).",
)
@click.option(
    "--raster-storage-mode",
    default="full",
    show_default=True,
    type=click.Choice(["full", "compact", "stream_cleanup"]),
    help="Raster cache retention: 'full' (10-band Int16), 'compact' (2-band Byte), or 'stream_cleanup' (vectorize & delete rasters for ~0 MB disk use).",
)
@click.option(
    "--corridor-chunk-km",
    default=1000.0,
    type=float,
    show_default=True,
    help="Automatic overlapping station chunk length in km for mega-corridors (<=0 disables chunking).",
)
@click.option(
    "--early-stop-coverage-pct",
    default=99.0,
    type=float,
    show_default=True,
    help="Stop fetching extra STAC dates once corridor valid coverage reaches this percentage after --min-scenes-early-stop clear scenes.",
)
@click.option(
    "--resolution-m",
    default="10.0",
    show_default=True,
    help="Target processing resolution in meters (e.g. 10.0, 20.0, 30.0) or 'adaptive'.",
)
@click.option(
    "--min-scenes-early-stop",
    default=2,
    type=int,
    show_default=True,
    help="Minimum clear scenes fetched per tile before STAC early-stop coverage check triggers.",
)
@click.option(
    "--season-start",
    default=None,
    help="Seasonal imagery window start in MM-DD format (overrides YAML; default: 10-15).",
)
@click.option(
    "--season-end",
    default=None,
    help="Seasonal imagery window end in MM-DD format (overrides YAML; default: 11-30).",
)
@click.option(
    "--exclude-months",
    default=None,
    help="Comma-separated calendar months (1-12 or names, e.g. '6,7,8,9') to exclude from imagery search; pass '' to clear YAML exclusions.",
)
@click.option(
    "--max-cloud-cover-pct",
    default=None,
    type=float,
    help="Maximum scene cloud cover percentage 0-100 (overrides YAML; default: 60.0).",
)
@click.option(
    "--otsu-rail-min",
    default=None,
    type=float,
    help="Lower bound for adaptive MNDWI Otsu threshold in [-1.0, 1.0] (overrides YAML; default: -0.08).",
)
@click.option(
    "--otsu-rail-max",
    default=None,
    type=float,
    help="Upper bound for adaptive MNDWI Otsu threshold in [-1.0, 1.0] (overrides YAML; default: 0.15).",
)
@click.option(
    "--exclusion-polygons",
    default=None,
    help="Optional polygon vector layer (.geojson, .shp, .gpkg/layer, .gdb/layer) of lakes, reservoirs, or oxbows to exclude.",
)
@click.option(
    "--min-channel-clearance-m",
    default=None,
    type=float,
    help="Minimum non-crossing clearance between left and right banklines in meters (overrides YAML; default: 30.0).",
)
@click.option(
    "--export-config-yaml",
    default=None,
    help="Optional output path (.yaml) to save the resolved River Configuration for reproducibility.",
)
@click.option(
    "--auto-calibrate-regimes",
    default="auto",
    show_default=True,
    type=click.Choice(["auto", "always", "off"], case_sensitive=False),
    help="Auto-discover optimal geomorphic regimes from corridor imagery/DEM ('auto', 'always', or 'off').",
)
@click.option(
    "--parallel-years",
    default="auto",
    show_default=True,
    help="Max parallel year processes ('auto' or positive integer).",
)
@click.option(
    "--chunk-workers",
    default="auto",
    show_default=True,
    help="Max parallel chunk subprocesses per year ('auto' or positive integer).",
)
@click.option(
    "--tile-workers",
    default="auto",
    show_default=True,
    help="Parallel tile workers per year process ('auto' or positive integer).",
)
@click.option(
    "--workers",
    default="auto",
    show_default=True,
    help="Parallel raster band/vectorize workers ('auto' or positive integer).",
)
@click.option(
    "--dem-barrier-cache",
    default=None,
    help="Optional directory to cache static DEM valley-wall barrier polygons across multi-year runs.",
)
@click.option(
    "--save-stage-rasters",
    is_flag=True,
    default=False,
    help="Opt-in debug export writing Stage 1-3 diagnostic GeoTIFFs (raw_rgb, scl_qa, n_obs, hls_infill_mask, mndwi, awei_sh, otsu_global, otsu_clamped) per tile.",
)
@click.option("--credentials-file", default=None, help="Optional path to api_credentials.json (only needed for CDSE/USGS M2M or optional Planetary Computer key).")
def cmd_extract(
    guide: Optional[str],
    river_config: Optional[str],
    source_mode: str,
    start_year: int,
    end_year: Optional[int],
    sensor: str,
    buffer_km: float,
    water_offset: float,
    min_area_ha: float,
    out_path: str,
    out_left_bank: str,
    out_right_bank: str,
    out_centerline: str,
    out_polygon: str,
    tiles_dir: Optional[str],
    dem_path: Optional[str],
    use_dem_barrier: bool,
    raster_storage_mode: str,
    corridor_chunk_km: float,
    early_stop_coverage_pct: float,
    resolution_m: str,
    min_scenes_early_stop: int,
    season_start: Optional[str],
    season_end: Optional[str],
    exclude_months: Optional[str],
    max_cloud_cover_pct: Optional[float],
    otsu_rail_min: Optional[float],
    otsu_rail_max: Optional[float],
    exclusion_polygons: Optional[str],
    min_channel_clearance_m: Optional[float],
    export_config_yaml: Optional[str],
    auto_calibrate_regimes: str,
    parallel_years: str,
    chunk_workers: str,
    tile_workers: str,
    workers: str,
    dem_barrier_cache: Optional[str],
    save_stage_rasters: bool,
    credentials_file: Optional[str],
) -> None:
    creds = CredentialsConfig.resolve(credentials_file=credentials_file)
    try:
        par_years_val = parse_auto_int(parallel_years)
        chunk_workers_val = parse_auto_int(chunk_workers)
        tile_workers_val = parse_auto_int(tile_workers)
        band_workers_val = parse_auto_int(workers)
    except ValueError as exc:
        raise click.BadParameter(str(exc)) from exc
    eff_chunk_km = None if corridor_chunk_km is None or float(corridor_chunk_km) <= 0.0 else float(corridor_chunk_km)
    if str(resolution_m).strip().lower() == "adaptive":
        res_arg: Union[float, str] = "adaptive"
    else:
        try:
            res_arg = float(resolution_m)
        except ValueError as exc:
            raise click.BadParameter(
                f"Expected a positive number in meters or 'adaptive', got {resolution_m!r}.",
                param_hint="'--resolution-m'",
            ) from exc
    try:
        res = extract_banklines(
            guide_polyline=guide,
            river_config=river_config,
            source_mode=source_mode,
            start_year=start_year,
            end_year=end_year,
            sensor_type=sensor,
            buffer_km=buffer_km,
            water_offset=water_offset,
            min_area_ha=min_area_ha,
            out_path=out_path,
            out_left_bank=out_left_bank,
            out_right_bank=out_right_bank,
            out_centerline=out_centerline,
            out_polygon=out_polygon,
            tiles_dir=tiles_dir,
            dem_path=dem_path,
            use_dem_barrier=use_dem_barrier,
            raster_storage_mode=raster_storage_mode,
            corridor_chunk_km=eff_chunk_km,
            early_stop_coverage_pct=early_stop_coverage_pct,
            target_resolution_m=res_arg,
            min_scenes_early_stop=int(min_scenes_early_stop),
            season_start=season_start,
            season_end=season_end,
            exclude_months=exclude_months,
            max_cloud_cover_pct=max_cloud_cover_pct,
            otsu_rail_min=otsu_rail_min,
            otsu_rail_max=otsu_rail_max,
            exclusion_polygons=exclusion_polygons,
            min_channel_clearance_m=min_channel_clearance_m,
            export_config_yaml=export_config_yaml,
            auto_calibrate_regimes=str(auto_calibrate_regimes).lower(),
            parallel_years=par_years_val,
            max_chunk_workers=chunk_workers_val,
            max_tile_workers=tile_workers_val,
            max_workers=band_workers_val,
            barrier_cache_dir=dem_barrier_cache,
            save_stage_rasters=save_stage_rasters,
            credentials=creds,
        )
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="'--exclude-months'" if "exclude_months" in str(exc) else None) from exc
    payload = {
        "output_path": res.output_path,
        "years": res.years,
        "polygon_layer": res.polygon_layer,
        "left_bank_layer": res.left_bank_layer,
        "right_bank_layer": res.right_bank_layer,
        "centerline_layer": res.centerline_layer,
        "qa_reports": res.qa_reports,
    }
    if res.metadata.get("exported_config_yaml"):
        payload["exported_config_yaml"] = res.metadata["exported_config_yaml"]
    click.echo(json.dumps(payload, indent=2))


def _parse_period_tuples(periods: Tuple[str, ...]) -> Optional[list[Tuple[str, str]]]:
    if not periods:
        return None
    combos = []
    for p in periods:
        if ":" in p:
            a, b = p.split(":", 1)
            combos.append((a.strip(), b.strip()))
        elif "," in p:
            a, b = p.split(",", 1)
            combos.append((a.strip(), b.strip()))
        else:
            raise click.BadParameter(
                f"Expected 'START:END' (e.g. 2013:2022), got {p!r}.",
                param_hint="'--period'",
            )
    return combos


def _discover_forecast_diagnostics(
    explicit_path: Optional[str],
    *search_paths: Optional[str],
) -> Optional[str]:
    if explicit_path:
        return explicit_path
    seen = set()
    for p in search_paths:
        if not p:
            continue
        base = str(p)
        dirs = [base] if os.path.isdir(base) else [os.path.dirname(os.path.abspath(base))]
        for d in dirs:
            if not d or d in seen:
                continue
            seen.add(d)
            cand = os.path.join(d, "forecast_diagnostics.json")
            if os.path.isfile(cand):
                return cand
    return None


@main.command("change", help="Tool 2A.1 (Track 2A): Build a river baseline, cast orthogonal transects, and compute bankline migration rates (NBM, EPR, LRR, WLR).")
@click.option("--left-bank", required=True, help="Multi-year Left Bank polyline layer (.gpkg/layer, .gdb/layer, or .shp).")
@click.option("--right-bank", required=True, help="Multi-year Right Bank polyline layer (.gpkg/layer, .gdb/layer, or .shp).")
@click.option("--date-field", default="Date", show_default=True, help="Attribute field storing survey date (DD/MM/YYYY) or 4-digit year.")
@click.option("--spacing", default="100.0", show_default=True, help="Along-channel transect spacing in meters (e.g. 100.0 or '100 Meters').")
@click.option("--out-transects", required=True, help="Output transects layer path (.gpkg/layer, .gdb/layer, or .shp).")
@click.option("--out-baseline", default=None, help="Optional output baseline layer path.")
@click.option("--out-intersects", default=None, help="Optional output bank-transect intersection points layer path.")
@click.option("--min-dates", default=2, type=int, show_default=True, help="Minimum number of valid epoch dates required per bank regression.")
@click.option("--default-uncy-m", default=10.0, type=float, show_default=True, help="Fallback positional uncertainty in meters when Uncy_m is absent.")
@click.option("--auto-orient-banks/--no-auto-orient-banks", default=True, show_default=True, help="Auto-orient banks upstream-to-downstream before casting transects.")
@click.option("--multi-hit-policy", default="continuity", show_default=True, type=click.Choice(["continuity", "outer_envelope"]), help="Rule for resolving multiple transect-bank intersections.")
@click.option("--epoch-pair-tolerance-days", default=30, type=int, show_default=True, help="Maximum day offset allowed when pairing Left and Right bank epochs.")
def cmd_change(
    left_bank: str,
    right_bank: str,
    date_field: str,
    spacing: str,
    out_transects: str,
    out_baseline: Optional[str],
    out_intersects: Optional[str],
    min_dates: int,
    default_uncy_m: float,
    auto_orient_banks: bool,
    multi_hit_policy: str,
    epoch_pair_tolerance_days: int,
) -> None:
    res = analyze_bank_change(
        left_bank=left_bank,
        right_bank=right_bank,
        date_field=date_field,
        transect_spacing=spacing,
        out_transects=out_transects,
        out_baseline=out_baseline,
        out_intersects=out_intersects,
        min_dates=min_dates,
        default_uncy_m=default_uncy_m,
        auto_orient_banks=auto_orient_banks,
        multi_hit_policy=multi_hit_policy,
        epoch_pair_tolerance_days=epoch_pair_tolerance_days,
    )
    click.echo(json.dumps({
        "transects_path": res.transects_path,
        "baseline_path": res.baseline_path,
        "intersects_path": res.intersects_path,
        "n_transects": res.n_transects,
        "years": res.years,
        "morphometry": res.morphometry,
    }, indent=2))


@main.command("custom-period", help="Tool 2A.2 (Track 2A): Compute Net Bank Movement (NBM) and End Point Rate (EPR) across custom or pairwise time periods.")
@click.option("--transects", required=True, help="Input transects layer from Tool 2A.1.")
@click.option("--intersects", required=True, help="Input bank-transect intersection points layer from Tool 2A.1.")
@click.option("--baseline", required=True, help="Input river baseline layer from Tool 2A.1.")
@click.option("--date-field", default="Date", show_default=True, help="Date or year attribute field in the intersects layer.")
@click.option(
    "--period-mode",
    default="All Possible Pairwise Combinations",
    show_default=True,
    help="Period pairing mode: 'consecutive', 'to_recent', 'all_pairwise', or full descriptive label.",
)
@click.option(
    "--period",
    "periods",
    multiple=True,
    help="Explicit start:end year pair (repeatable, e.g. --period 2013:2022 --period 2018:2024).",
)
@click.option("--out-transects", default=None, help="Optional output layer path (defaults to updating the input transects layer in place).")
@click.option("--multi-hit-policy", default="continuity", show_default=True, type=click.Choice(["continuity", "outer_envelope"]), help="Rule for resolving multiple transect-bank intersections.")
@click.option("--default-uncy-m", default=10.0, type=float, show_default=True, help="Fallback positional uncertainty in meters when Uncy_m is absent.")
@click.option("--epoch-pair-tolerance-days", default=30, type=int, show_default=True, help="Maximum day offset allowed when pairing Left and Right bank epochs.")
@click.option("--lod-multiplier", default=1.0, type=float, show_default=True, help="Multiplier applied to Level of Detection (LoD) significance thresholds.")
def cmd_custom_period(
    transects: str,
    intersects: str,
    baseline: str,
    date_field: str,
    period_mode: str,
    periods: Tuple[str, ...],
    out_transects: Optional[str],
    multi_hit_policy: str,
    default_uncy_m: float,
    epoch_pair_tolerance_days: int,
    lod_multiplier: float,
) -> None:
    combos = _parse_period_tuples(periods)
    res = calculate_custom_period_change(
        transects=transects,
        intersects=intersects,
        baseline=baseline,
        date_field=date_field,
        period_mode=period_mode,
        period_combinations=combos,
        out_transects=out_transects,
        multi_hit_policy=multi_hit_policy,
        default_uncy_m=default_uncy_m,
        epoch_pair_tolerance_days=epoch_pair_tolerance_days,
        lod_multiplier=lod_multiplier,
    )
    click.echo(json.dumps({k: v for k, v in res.items() if not k.endswith("_vl")}, indent=2))


@main.command("morphometrics", help="Tool 2A.3 (Track 2A): Compute reach-scale morphodynamic and kinematic parameters per transect.")
@click.option("--transects", required=True, help="Input transects layer from Tool 2A.1 or 2A.2.")
@click.option("--intersects", required=True, help="Input intersection points layer from Tool 2A.1.")
@click.option("--baseline", default=None, help="Optional input river baseline layer.")
@click.option("--date-field", default="Date", show_default=True, help="Date or year attribute field in the intersects layer.")
@click.option("--out-transects", default=None, help="Optional output layer path (defaults to updating the input transects layer in place).")
@click.option("--left-banks", default=None, help="Optional multi-year Left Bank polyline layer for normal wetted width calculation.")
@click.option("--right-banks", default=None, help="Optional multi-year Right Bank polyline layer for normal wetted width calculation.")
@click.option("--epoch-pair-tolerance-days", default=30, type=int, show_default=True, help="Maximum day offset allowed when pairing Left and Right bank epochs.")
def cmd_morphometrics(
    transects: str,
    intersects: str,
    baseline: Optional[str],
    date_field: str,
    out_transects: Optional[str],
    left_banks: Optional[str],
    right_banks: Optional[str],
    epoch_pair_tolerance_days: int,
) -> None:
    res = compute_morphometrics(
        transects=transects,
        intersects=intersects,
        baseline=baseline,
        date_field=date_field,
        out_transects=out_transects,
        left_banks=left_banks,
        right_banks=right_banks,
        epoch_pair_tolerance_days=epoch_pair_tolerance_days,
    )
    click.echo(json.dumps({
        "output_path": res["output_path"],
        "n_transects": res["n_transects"],
        "years": res["years"],
    }, indent=2))


@main.command("dynamics", help="Tool 2A.4 (Track 2A): Classify fluvial change regimes, erosion hazard zones, and channel adjustment mechanisms.")
@click.option("--transects", required=True, help="Input transects layer enriched with NBM fields from Tools 2A.1-2A.3.")
@click.option("--period-mode", default="All Available NBM Periods (from layer)", show_default=True, help="Period selection mode for regime classification.")
@click.option("--period", "periods", multiple=True, help="Explicit start:end period pair (repeatable, e.g. --period 2013:2022).")
@click.option("--intersects", default=None, help="Optional intersection points layer for physical LoD uncertainty lookup.")
@click.option("--date-field", default="Date", show_default=True, help="Date or year attribute field in --intersects.")
@click.option("--out-transects", default=None, help="Optional output layer path (defaults to updating the input transects layer in place).")
def cmd_dynamics(
    transects: str,
    period_mode: str,
    periods: Tuple[str, ...],
    intersects: Optional[str],
    date_field: str,
    out_transects: Optional[str],
) -> None:
    combos = _parse_period_tuples(periods)
    res = classify_channel_dynamics(
        transects=transects,
        period_mode=period_mode,
        period_combinations=combos,
        intersects=intersects,
        date_field=date_field,
        out_transects=out_transects,
    )
    click.echo(json.dumps({k: v for k, v in res.items() if not k.endswith("_vl")}, indent=2))


@main.command("planform-budget", help="Tool 2B.1 (Track 2B): Compute polygon-first planform budgets, effective width, braiding intensity, erosion/accretion area, and turnover rates.")
@click.option("--polygons", required=True, help="Multi-epoch river channel polygon layer (.gpkg/layer, .gdb/layer, or .shp).")
@click.option("--date-field", default="Date", show_default=True, help="Date or year attribute field on river polygons.")
@click.option("--period-mode", default="Consecutive", show_default=True, help="Period pairing mode ('Consecutive', 'To Recent', 'All Pairwise', or 'Custom').")
@click.option("--period", "periods", multiple=True, help="Explicit start:end period pair (repeatable, e.g. --period 2013:2022).")
@click.option("--centerlines", default=None, help="Optional multi-epoch medial centerlines layer for sinuosity/length metrics.")
@click.option("--reach-segments", default=None, help="Optional reach segmentation polygon layer for sub-reach budgets.")
@click.option("--lod-m", default=15.0, type=float, show_default=True, help="Level of Detection sliver filter size in meters (morphological opening).")
@click.option("--out-budget-table", default=None, help="Optional output vector/table path (.gpkg/layer or .gdb/layer) for period budget metrics.")
@click.option("--out-change-polygons", default=None, help="Optional output polygon layer path for erosion/accretion/reworked change zones.")
@click.option("--out-csv", default=None, help="Optional output CSV path for period budget table.")
def cmd_planform_budget(
    polygons: str,
    date_field: str,
    period_mode: str,
    periods: Tuple[str, ...],
    centerlines: Optional[str],
    reach_segments: Optional[str],
    lod_m: float,
    out_budget_table: Optional[str],
    out_change_polygons: Optional[str],
    out_csv: Optional[str],
) -> None:
    combos = _parse_period_tuples(periods)
    res = analyze_planform_budget(
        river_polygons=polygons,
        date_field=date_field,
        period_mode=period_mode,
        period_combinations=combos,
        reach_segments=reach_segments,
        centerlines=centerlines,
        out_budget_table=out_budget_table,
        out_change_polygons=out_change_polygons,
        out_csv_path=out_csv,
        lod_m=lod_m,
    )
    click.echo(json.dumps({
        "budget_table_path": res.budget_table_path,
        "change_polygons_path": res.change_polygons_path,
        "csv_path": res.csv_path,
        "crs_epsg": res.crs_epsg,
        "dates": [str(d) for d in res.dates],
        "periods": [f"{a}_{b}" for a, b in res.periods],
        "epoch_rows": len(res.epoch_metrics_df),
        "budget_rows": len(res.period_budgets_df),
    }, indent=2))


_MODEL_CHOICES_TEXT = ", ".join(repr(m) for m in (BASE_MODEL_NAMES + EXTENDED_MODEL_NAMES))


@main.command("forecast", help="Tool 3.1: Benchmark baseline, ML, and Kalman models and forecast future banklines, polygons, and indicative 95% PI corridors.")
@click.option("--transects", required=True, help="Input enriched transects layer from Part 2.")
@click.option("--intersects", required=True, help="Input multi-year intersection points layer from Tool 2A.1.")
@click.option("--baseline", default=None, help="Optional input river baseline layer.")
@click.option("--date-field", default="Date", show_default=True, help="Date or year attribute field in the intersects layer.")
@click.option("--horizons", default="2026;2030;2035;2040;2050", show_default=True, help="Semicolon-separated target forecast years (e.g. '2026;2030;2040').")
@click.option("--model", "model_family", default="Gradient Boosting (HistGBR)", show_default=True, help=f"Forecasting model family. Choices: {_MODEL_CHOICES_TEXT}.")
@click.option("--out-banklines", default=None, help="Output forecast banklines vector path.")
@click.option("--out-centerlines", default=None, help="Output forecast centerlines vector path.")
@click.option("--out-polygons", default=None, help="Output forecast channel polygons vector path.")
@click.option("--out-corridor", default=None, help="Output indicative 95% Prediction Interval (PI) migration corridor vector path.")
@click.option("--out-metrics", default=None, help="Output benchmark metrics table (.csv or .gpkg/.gdb).")
@click.option("--out-figures-dir", default=None, help="Optional output folder for insight figures.")
@click.option("--min-width-m", default=None, type=float, help="Optional minimum channel width floor in meters (auto-scaled when omitted or 0).")
@click.option("--min-width-ratio", default=0.10, type=float, show_default=True, help="Scale-relative P5 width ratio when --min-width-m is auto-scaled.")
@click.option("--min-buffer-m", default=None, type=float, help="Optional minimum prediction interval half-width floor in meters.")
@click.option("--min-buffer-ratio", default=0.10, type=float, show_default=True, help="Scale-relative minimum buffer ratio when --min-buffer-m is auto-scaled.")
@click.option(
    "--uncertainty-method",
    default="cqr",
    show_default=True,
    type=click.Choice(["cqr", "ekf_hybrid", "empirical"]),
    help="Uncertainty quantification method (cqr, ekf_hybrid, or empirical).",
)
@click.option("--spatial-cv-folds", default=5, type=int, show_default=True, help="Number of contiguous reach blocks for spatio-temporal CV.")
@click.option("--spatial-buffer-transects", default=5, type=int, show_default=True, help="Minimum transect buffer guard between train and validation reach blocks.")
@click.option("--include-extended-models", is_flag=True, default=False, help="Include extended benchmark models (Conformal Quantile CQR, EKF-Hybrid).")
@click.option("--max-training-pairs-per-transect", default=120, type=int, show_default=True, help="Maximum horizon-stratified training epoch pairs retained per transect.")
@click.option(
    "--sample-weight-mode",
    default="inverse_dt_overlap",
    show_default=True,
    type=click.Choice(["inverse_dt_overlap", "inverse_dt", "uniform"]),
    help="Sample weighting scheme across multi-interval training pairs.",
)
@click.option(
    "--use-log-width/--no-log-width",
    default=True,
    show_default=True,
    help="Model width evolution in log-ratio space (Delta ln W) to guarantee positive widths.",
)
@click.option(
    "--strict-causal-features/--no-strict-causal-features",
    "--strict-causal/--no-strict-causal",
    "strict_causal_features",
    default=True,
    show_default=True,
    help="Compute historical morphometrics strictly causally (<= t1).",
)
def cmd_forecast(
    transects: str,
    intersects: str,
    baseline: Optional[str],
    date_field: str,
    horizons: str,
    model_family: str,
    out_banklines: Optional[str],
    out_centerlines: Optional[str],
    out_polygons: Optional[str],
    out_corridor: Optional[str],
    out_metrics: Optional[str],
    out_figures_dir: Optional[str],
    min_width_m: Optional[float],
    min_width_ratio: float,
    min_buffer_m: Optional[float],
    min_buffer_ratio: float,
    uncertainty_method: str,
    spatial_cv_folds: int,
    spatial_buffer_transects: int,
    include_extended_models: bool,
    max_training_pairs_per_transect: int,
    sample_weight_mode: str,
    use_log_width: bool,
    strict_causal_features: bool,
) -> None:
    """Run Tool 3.1 comparative ML/KF benchmark and multi-horizon forecasting."""
    try:
        parse_forecast_horizons(horizons)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="'--horizons'") from exc
    res = forecast_migration(
        transects=transects,
        intersects=intersects,
        baseline=baseline,
        date_field=date_field,
        forecast_horizons=horizons,
        model_family=model_family,
        out_forecast_banklines=out_banklines,
        out_forecast_centerlines=out_centerlines,
        out_forecast_polygons=out_polygons,
        out_hazard_corridor=out_corridor,
        out_metrics_table=out_metrics,
        out_figures_dir=out_figures_dir,
        strict_causal_features=strict_causal_features,
        min_width_m=min_width_m,
        min_width_ratio=min_width_ratio,
        min_buffer_m=min_buffer_m,
        min_buffer_ratio=min_buffer_ratio,
        uncertainty_method=uncertainty_method,
        spatial_cv_folds=spatial_cv_folds,
        spatial_buffer_transects=spatial_buffer_transects,
        include_extended_models=include_extended_models,
        max_training_pairs_per_transect=max_training_pairs_per_transect,
        sample_weight_mode=sample_weight_mode,
        use_log_width=use_log_width,
    )
    click.echo(json.dumps({
        "model_family": res.model_family,
        "best_rmse_c": res.best_rmse_c,
        "uncertainty_method": res.uncertainty_method,
        "min_width_used_m": res.min_width_used_m,
        "validation_summary": res.validation_summary,
        "horizons": res.horizons,
        "out_forecast_banklines": res.out_forecast_banklines,
        "out_hazard_corridor": res.out_hazard_corridor,
        "out_risk_zoning": res.out_risk_zoning,
        "out_metrics_table": res.out_metrics_table,
        "out_diagnostics_json": res.out_diagnostics_json,
    }, indent=2))


@main.command("summarize", help="Tool 3.3: Generate summary statistics tables and publication-ready 300-DPI insight figures.")
@click.option("--transects", required=True, help="Input enriched transects layer from Part 2.")
@click.option("--out-tables-db", default=None, help="Optional .gpkg or .gdb container to store summary tables.")
@click.option("--out-csv-dir", default=None, help="Optional output directory for CSV summary tables.")
@click.option("--out-figures-dir", default=None, help="Optional output directory for 300-DPI PNG insight figures.")
@click.option("--forecast-diagnostics", default=None, help="Optional path to forecast_diagnostics.json emitted by Tool 3.1 (auto-discovered when omitted).")
def cmd_summarize(
    transects: str,
    out_tables_db: Optional[str],
    out_csv_dir: Optional[str],
    out_figures_dir: Optional[str],
    forecast_diagnostics: Optional[str],
) -> None:
    diag_path = _discover_forecast_diagnostics(
        forecast_diagnostics,
        out_figures_dir,
        out_csv_dir,
        out_tables_db,
        transects,
    )
    df_t = read_vector(transects).to_dataframe(include_geometry=False)
    tables = generate_summary_statistics(
        transects=transects,
        out_tables_path=out_tables_db,
        out_csv_dir=out_csv_dir,
        transects_df=df_t,
    )
    figs = {}
    if out_figures_dir:
        figs = generate_insight_plots(
            out_figures_dir=out_figures_dir,
            transects_df=df_t,
            diagnostics_json_path=diag_path,
        )
    click.echo(json.dumps({
        "tables_generated": {k: len(v) for k, v in tables.items()},
        "figures_generated": figs,
        "diagnostics_json_used": diag_path,
    }, indent=2))


@main.command(
    "anomalies",
    help="Tool 3.2: Detect QA anomalies, FDR-controlled trend/Gi* hotspots, MAD jumps, Pettitt breaks, and forecast PI exceedances.",
)
@click.option("--transects", required=True, help="Input enriched transects layer from Part 2.")
@click.option("--intersects", default=None, help="Optional multi-epoch intersection points layer (enables MK/Sen, systemic shift & jump detectors).")
@click.option("--planform-budget", default=None, help="Optional Tool 2B.1 planform budget CSV path (enables Pettitt reach-scale break tests).")
@click.option("--forecast-diagnostics", default=None, help="Optional forecast_diagnostics.json path (enables MODEL_FORECAST_OUTSIDE_PI diagnostics).")
@click.option("--out-gpkg", default=None, help="Optional output GeoPackage path for Hotspots_And_Anomalies layers & tables.")
@click.option("--out-geojson", default=None, help="Optional output EPSG:4326 GeoJSON path for Hotspots_And_Anomalies points.")
@click.option("--out-csv-dir", default=None, help="Optional output directory for Summary_Stats_POIs_And_Anomalies.csv and QA_Flag_Summary.csv.")
@click.option("--lod-multiplier", default=1.96, type=float, show_default=True, help="LoD materiality multiplier for Mann-Kendall/Sen trend gating.")
@click.option("--fdr-q", default=0.05, type=float, show_default=True, help="Benjamini-Hochberg FDR target.")
@click.option("--n-permutations", default=499, type=int, show_default=True, help="Conditional permutations for Getis-Ord Gi* inference.")
@click.option("--seed", default=42, type=int, show_default=True, help="Random seed for reproducible Gi* permutation p-values.")
def cmd_anomalies(
    transects: str,
    intersects: Optional[str],
    planform_budget: Optional[str],
    forecast_diagnostics: Optional[str],
    out_gpkg: Optional[str],
    out_geojson: Optional[str],
    out_csv_dir: Optional[str],
    lod_multiplier: float,
    fdr_q: float,
    n_permutations: int,
    seed: int,
) -> None:
    fc_diag = None
    if forecast_diagnostics and os.path.isfile(forecast_diagnostics):
        with open(forecast_diagnostics, "r", encoding="utf-8") as f:
            fc_diag = json.load(f)
    res = detect_anomalies_and_pois(
        transects=transects,
        intersects=intersects,
        planform_budget=planform_budget,
        forecast_result=fc_diag,
        out_gpkg=out_gpkg,
        out_geojson=out_geojson,
        out_csv_dir=out_csv_dir,
        lod_multiplier=lod_multiplier,
        fdr_q=fdr_q,
        n_permutations=n_permutations,
        seed=seed,
    )
    payload = {k: v for k, v in res.metadata.items() if not str(k).endswith("_vl")}
    payload.update({
        "out_gpkg": res.out_gpkg,
        "out_geojson": res.out_geojson,
        "summary_csv_path": res.summary_csv_path,
        "qa_csv_path": res.qa_csv_path,
    })
    click.echo(json.dumps(payload, indent=2))


@main.command("doctor", help="Run runtime pre-flight diagnostics (dependencies, GDAL/OGR drivers, scratch write access, STAC).")
@click.option("--check-network", is_flag=True, default=False, help="Also test HTTP reachability of public Earth Search & Planetary Computer STAC APIs.")
@click.option("--json", "as_json", is_flag=True, default=False, help="Output diagnostics report as JSON.")
def cmd_doctor(check_network: bool, as_json: bool) -> None:
    report = run_preflight_checks(check_network=check_network)
    if as_json:
        click.echo(json.dumps(report, indent=2))
    else:
        env = report["environment"]
        click.echo(f"Python:         {env['python_executable']} ({env['python_version']})")
        click.echo(f"river_analysis: {env['river_analysis']['version']} ({env['river_analysis']['path']})")
        click.echo(f"ArcPy native:   {env['arcpy_real']} (version={env['arcpy_version']})")
        click.echo("\nRequired packages:")
        for mod in env["required_modules"]:
            tag = "OK  " if mod["ok"] else "MISS"
            detail = mod["version"] if mod["ok"] else mod["error"]
            click.echo(f"  [{tag}] {mod['name']:<12} {detail}")
        click.echo("\nOptional packages:")
        for mod in env["optional_modules"]:
            tag = "OK  " if mod["ok"] else "--  "
            detail = mod["version"] if mod["ok"] else "not installed"
            click.echo(f"  [{tag}] {mod['name']:<12} {detail}")
        click.echo("\nOGR drivers (core):")
        for drv, ok in report["ogr_drivers"].items():
            click.echo(f"  [{'OK  ' if ok else 'MISS'}] {drv}")
        if report.get("extended_ogr_drivers"):
            click.echo("\nOGR drivers (extended):")
            for drv, ok in report["extended_ogr_drivers"].items():
                click.echo(f"  [{'OK  ' if ok else '--  '}] {drv}")
        click.echo(f"\nTemp dir writable: {report['temp_dir']['writable']} ({report['temp_dir']['path']})")
        if report["network_checks"]:
            click.echo("\nNetwork STAC endpoints:")
            for nc in report["network_checks"]:
                tag = "OK  " if nc["ok"] else "FAIL"
                click.echo(f"  [{tag}] {nc['name']} -> status={nc['status']} err={nc['error']}")
        click.echo(f"\nOverall status: {'PASS' if report['ok'] else 'FAIL'}")
    sys.exit(0 if report["ok"] else 1)


@main.command("check-credentials", help="Inspect redacted credential status across Sentinel-2 and Landsat providers.")
@click.option("--credentials-file", default=None, help="Optional path to api_credentials.json.")
@click.option(
    "--provider",
    default=None,
    help="Optional provider to validate (cdse, usgs_m2m, m2m_download, planetary_computer, nogee_stac, local_tiles).",
)
def cmd_check_credentials(credentials_file: Optional[str], provider: Optional[str]) -> None:
    creds = CredentialsConfig.resolve(credentials_file=credentials_file)
    if provider:
        creds.validate_for_provider(provider)
    click.echo(json.dumps({
        "provider_status": creds.provider_status(),
        "credentials": creds.redacted_dict(),
    }, indent=2))


if __name__ == "__main__":
    main()
