# -*- coding: utf-8 -*-
"""
river_analysis.cli
==================

Unified Click CLI (`river-analysis`) covering Part 1 (Tool 1.1) through
Part 3 (Tool 3.2) plus credential diagnostics, with zero ArcPy dependency.
"""

from __future__ import annotations

import json
import sys
from typing import Optional, Tuple, Union

import click

from river_analysis._logging import configure_logging, run_preflight_checks
from river_analysis.change import analyze_bank_change, calculate_custom_period_change
from river_analysis.credentials import CredentialsConfig
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import extract_banklines
from river_analysis.forecasting import forecast_migration
from river_analysis.io import read_vector
from river_analysis.morphometrics import compute_morphometrics
from river_analysis.reporting import generate_insight_plots, generate_summary_statistics


class GroupedCommandGroup(click.Group):
    """Click group rendering commands cleanly grouped across Parts 1-3."""

    _COMMAND_GROUPS = (
        ("Part 1 (Extraction)", ("extract",)),
        ("Part 2 (Change & Morphometrics)", ("change", "custom-period", "morphometrics", "dynamics")),
        ("Part 3 (Forecasting & Reporting)", ("forecast", "summarize")),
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


@click.group(cls=GroupedCommandGroup, help="River Analysis Open-Source CLI (ZERO ArcPy): Part 1 (1.1) -> Part 3 (3.2).")
@click.option(
    "--log-level",
    default="INFO",
    show_default=True,
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"], case_sensitive=False),
    help="Console/file logging verbosity.",
)
@click.option("--log-file", default=None, help="Optional path to write a detailed debug log file.")
@click.version_option(version="1.1.0", prog_name="river-analysis")
def main(log_level: str = "INFO", log_file: Optional[str] = None) -> None:
    """Top-level `river-analysis` command group."""
    configure_logging(level=log_level, log_file=log_file)


@main.command("extract", help="Tool 1.1: Extract annual river polygons, banklines, and centerlines via 9-Step Engine.")
@click.option("--guide", default=None, help="Path to user river guide polyline (.shp, .gpkg, .gdb/layer, .geojson).")
@click.option("--config", "river_config", default=None, help="River ID or path to declarative config YAML.")
@click.option(
    "--source-mode",
    default="nogee_stac",
    show_default=True,
    type=click.Choice(["nogee_stac", "m2m_download", "local_tiles"]),
    help="Sentinel-2 + Landsat imagery acquisition backend.",
)
@click.option("--start-year", default=2022, type=int, show_default=True, help="First calendar year.")
@click.option("--end-year", default=None, type=int, help="Last calendar year (defaults to start-year).")
@click.option("--sensor", default="Auto (Sentinel-2 >=2016, Landsat <2016)", show_default=True, help="Sensor selection rule.")
@click.option("--buffer-km", default=10.0, type=float, show_default=True, help="Corridor half-width buffer in km.")
@click.option("--water-offset", default=0.0, type=float, show_default=True, help="MNDWI Otsu threshold offset.")
@click.option("--min-area-ha", default=1.5, type=float, show_default=True, help="Minimum water polygon area in hectares.")
@click.option("--out", "out_path", required=True, help="Output GeoPackage (.gpkg) or FileGDB (.gdb) path.")
@click.option("--out-left-bank", default="Annual_Left_Banks", show_default=True, help="Output Left Bank layer name.")
@click.option("--out-right-bank", default="Annual_Right_Banks", show_default=True, help="Output Right Bank layer name.")
@click.option("--out-centerline", default="Annual_Centerlines", show_default=True, help="Output Centerline layer name.")
@click.option("--out-polygon", default="Annual_River_Polygons", show_default=True, help="Output River Polygon layer name.")
@click.option("--tiles-dir", default=None, help="Directory of local or pre-downloaded raster tiles.")
@click.option("--dem", "dem_path", default=None, help="Optional Copernicus GLO-30 / local DEM raster/VRT path.")
@click.option(
    "--use-dem-barrier",
    is_flag=True,
    default=False,
    help="Enable optional 3D DEM topographic barrier for mountain/gorge rivers (off by default).",
)
@click.option(
    "--raster-storage-mode",
    default="full",
    show_default=True,
    type=click.Choice(["full", "compact", "stream_cleanup"]),
    help="Raster tile storage mode: full (10-band Int16), compact (2-band Byte), or stream_cleanup (0 MB raster retention).",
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
    help="Stop scanning extra STAC dates once corridor valid coverage reaches this % after >=2 clear scenes.",
)
@click.option(
    "--resolution-m",
    default="10.0",
    show_default=True,
    help="Target raster resolution in meters (e.g. 10.0, 20.0, 30.0) or 'adaptive'.",
)
@click.option(
    "--min-scenes-early-stop",
    default=2,
    type=int,
    show_default=True,
    help="Minimum scenes fetched before STAC early-stop coverage check triggers.",
)
@click.option("--credentials-file", default=None, help="Path to api_credentials.json.")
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
    credentials_file: Optional[str],
) -> None:
    creds = CredentialsConfig.resolve(credentials_file=credentials_file)
    eff_chunk_km = None if corridor_chunk_km is None or float(corridor_chunk_km) <= 0.0 else float(corridor_chunk_km)
    res_arg: Union[float, str] = (
        "adaptive" if str(resolution_m).strip().lower() == "adaptive" else float(resolution_m)
    )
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
        credentials=creds,
    )
    click.echo(json.dumps({
        "output_path": res.output_path,
        "years": res.years,
        "polygon_layer": res.polygon_layer,
        "left_bank_layer": res.left_bank_layer,
        "right_bank_layer": res.right_bank_layer,
        "centerline_layer": res.centerline_layer,
        "qa_reports": res.qa_reports,
    }, indent=2))


@main.command("change", help="Tool 2.1: Compute baseline, orthogonal transects, and DSAS bank change rates.")
@click.option("--left-bank", required=True, help="Input multi-year Left Bank vector path.")
@click.option("--right-bank", required=True, help="Input multi-year Right Bank vector path.")
@click.option("--date-field", default="DSAS_date", show_default=True, help="Date or year attribute field name.")
@click.option("--spacing", default="100.0", show_default=True, help="Transect spacing (e.g. 100.0 or '100 Meters').")
@click.option("--out-transects", required=True, help="Output transects path (.gpkg/layer, .gdb/layer, or .shp).")
@click.option("--out-baseline", default=None, help="Optional output baseline path.")
@click.option("--out-intersects", default=None, help="Optional output intersection points path.")
def cmd_change(
    left_bank: str,
    right_bank: str,
    date_field: str,
    spacing: str,
    out_transects: str,
    out_baseline: Optional[str],
    out_intersects: Optional[str],
) -> None:
    res = analyze_bank_change(
        left_bank=left_bank,
        right_bank=right_bank,
        date_field=date_field,
        transect_spacing=spacing,
        out_transects=out_transects,
        out_baseline=out_baseline,
        out_intersects=out_intersects,
    )
    click.echo(json.dumps({
        "transects_path": res.transects_path,
        "baseline_path": res.baseline_path,
        "intersects_path": res.intersects_path,
        "n_transects": res.n_transects,
        "years": res.years,
        "morphometry": res.morphometry,
    }, indent=2))


@main.command("custom-period", help="Tool 2.2: Calculate NBM and EPR for custom or pairwise period combinations.")
@click.option("--transects", required=True, help="Input transects layer.")
@click.option("--intersects", required=True, help="Input intersection points layer.")
@click.option("--baseline", required=True, help="Input baseline layer.")
@click.option("--date-field", default="DSAS_date", show_default=True, help="Date attribute field in intersects.")
@click.option(
    "--period-mode",
    default="All Possible Pairwise Combinations",
    show_default=True,
    help="Period pairing mode: consecutive, to_recent, all_pairwise, or full ArcGIS label.",
)
@click.option(
    "--period",
    "periods",
    multiple=True,
    help="Explicit start:end period pair (repeatable, e.g. --period 2013:2022).",
)
@click.option("--out-transects", default=None, help="Optional output path (defaults to updating input).")
def cmd_custom_period(
    transects: str,
    intersects: str,
    baseline: str,
    date_field: str,
    period_mode: str,
    periods: Tuple[str, ...],
    out_transects: Optional[str],
) -> None:
    combos = None
    if periods:
        combos = [tuple(p.replace(",", ":").split(":", 1)) for p in periods if ":" in p or "," in p]
    res = calculate_custom_period_change(
        transects=transects,
        intersects=intersects,
        baseline=baseline,
        date_field=date_field,
        period_mode=period_mode,
        period_combinations=combos,
        out_transects=out_transects,
    )
    click.echo(json.dumps(res, indent=2))


@main.command("morphometrics", help="Tool 2.3: Compute all 29 morphodynamic & kinematic transect parameters.")
@click.option("--transects", required=True, help="Input transects layer.")
@click.option("--intersects", required=True, help="Input intersection points layer.")
@click.option("--baseline", default=None, help="Optional input baseline layer.")
@click.option("--date-field", default="DSAS_date", show_default=True, help="Date attribute field in intersects.")
@click.option("--out-transects", default=None, help="Optional output path (defaults to updating input).")
def cmd_morphometrics(
    transects: str,
    intersects: str,
    baseline: Optional[str],
    date_field: str,
    out_transects: Optional[str],
) -> None:
    res = compute_morphometrics(
        transects=transects,
        intersects=intersects,
        baseline=baseline,
        date_field=date_field,
        out_transects=out_transects,
    )
    click.echo(json.dumps({
        "output_path": res["output_path"],
        "n_transects": res["n_transects"],
        "years": res["years"],
    }, indent=2))


@main.command("dynamics", help="Tool 2.4: Classify fluvial regimes, stability hazards, and planform mechanisms.")
@click.option("--transects", required=True, help="Input transects layer with NBM fields.")
@click.option("--period-mode", default="All Available NBM Periods (from layer)", show_default=True, help="Period selection mode.")
@click.option("--out-transects", default=None, help="Optional output path (defaults to updating input).")
def cmd_dynamics(transects: str, period_mode: str, out_transects: Optional[str]) -> None:
    res = classify_channel_dynamics(
        transects=transects,
        period_mode=period_mode,
        out_transects=out_transects,
    )
    click.echo(json.dumps(res, indent=2))


@main.command("forecast", help="Tool 3.1: Benchmark 6 ML/KF models and project future banklines & hazard corridors.")
@click.option("--transects", required=True, help="Input transects layer.")
@click.option("--intersects", required=True, help="Input intersection points layer.")
@click.option("--baseline", default=None, help="Optional input baseline layer.")
@click.option("--date-field", default="DSAS_date", show_default=True, help="Date attribute field in intersects.")
@click.option("--horizons", default="2026;2030;2035;2040;2050", show_default=True, help="Semicolon-separated forecast years.")
@click.option("--model", "model_family", default="Gradient Boosting (HistGBR)", show_default=True, help="Predictive model architecture.")
@click.option("--out-banklines", default=None, help="Output forecast banklines vector path.")
@click.option("--out-centerlines", default=None, help="Output forecast centerlines vector path.")
@click.option("--out-polygons", default=None, help="Output forecast channel polygons vector path.")
@click.option("--out-corridor", default=None, help="Output 95% CI uncertainty corridors vector path.")
@click.option("--out-metrics", default=None, help="Output benchmark metrics table (.csv or .gpkg/.gdb).")
@click.option("--out-figures-dir", default=None, help="Optional output folder for insight figures.")
@click.option("--min-width-m", default=None, type=float, help="Optional minimum channel width floor in meters (auto-scaled when omitted or 0).")
@click.option("--min-width-ratio", default=0.10, type=float, show_default=True, help="Scale-relative P5 width ratio when --min-width-m is auto-scaled.")
@click.option(
    "--uncertainty-method",
    default="cqr",
    show_default=True,
    type=click.Choice(["cqr", "ekf_hybrid", "empirical"]),
    help="Uncertainty quantification method (cqr, ekf_hybrid, or empirical).",
)
@click.option("--spatial-cv-folds", default=5, type=int, show_default=True, help="Number of contiguous reach blocks for spatio-temporal CV.")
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
    uncertainty_method: str,
    spatial_cv_folds: int,
    sample_weight_mode: str,
    use_log_width: bool,
    strict_causal_features: bool,
) -> None:
    """Run Tool 3.1 comparative ML/KF benchmark and multi-horizon forecasting."""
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
        uncertainty_method=uncertainty_method,
        spatial_cv_folds=spatial_cv_folds,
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
    }, indent=2))


@main.command("summarize", help="Tool 3.2: Generate 5 summary statistics tables and 8 300-DPI insight figures.")
@click.option("--transects", required=True, help="Input enriched transects layer.")
@click.option("--out-tables-db", default=None, help="Optional .gpkg or .gdb container for summary tables.")
@click.option("--out-csv-dir", default=None, help="Optional directory for CSV summary tables.")
@click.option("--out-figures-dir", default=None, help="Optional directory for 300-DPI PNG insight figures.")
def cmd_summarize(
    transects: str,
    out_tables_db: Optional[str],
    out_csv_dir: Optional[str],
    out_figures_dir: Optional[str],
) -> None:
    tables = generate_summary_statistics(
        transects=transects,
        out_tables_path=out_tables_db,
        out_csv_dir=out_csv_dir,
    )
    figs = {}
    if out_figures_dir:
        df_t = read_vector(transects).to_dataframe(include_geometry=False)
        figs = generate_insight_plots(out_figures_dir=out_figures_dir, transects_df=df_t)
    click.echo(json.dumps({
        "tables_generated": {k: len(v) for k, v in tables.items()},
        "figures_generated": figs,
    }, indent=2))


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
        click.echo("\nOGR drivers:")
        for drv, ok in report["ogr_drivers"].items():
            click.echo(f"  [{'OK  ' if ok else 'MISS'}] {drv}")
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
