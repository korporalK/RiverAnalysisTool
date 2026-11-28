# -*- coding: utf-8 -*-
"""
river_analysis.cli
==================

Unified Click CLI (`river-analysis`) covering Stage 0 through Tool 6 plus
credential diagnostics, with zero ArcPy dependency.
"""

from __future__ import annotations

import json
from typing import Optional, Tuple

import click

from river_analysis.change import analyze_bank_change, calculate_custom_period_change
from river_analysis.credentials import CredentialsConfig
from river_analysis.datum import RIVER_SPECS, build_static_datum
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import extract_banklines
from river_analysis.forecasting import forecast_migration
from river_analysis.io import read_vector
from river_analysis.morphometrics import compute_morphometrics
from river_analysis.reporting import generate_insight_plots, generate_summary_statistics


@click.group(help="River Analysis Open-Source CLI (ZERO ArcPy): Stage 0 through Tool 6.")
@click.version_option(version="1.0.0", prog_name="river-analysis")
def main() -> None:
    """Top-level `river-analysis` command group."""


@main.command("datum", help="Stage 0: Build static hydrographic river datum, 500 m stations, and DEM VRT.")
@click.option("--river", required=True, type=click.Choice(sorted(RIVER_SPECS.keys())), help="Preset river ID.")
@click.option("--output-dir", default=".", show_default=True, help="Root directory for generated datum assets.")
@click.option("--dem-cache-dir", default=None, help="Directory for Copernicus GLO-30 DEM tiles.")
@click.option("--station-spacing", default=500.0, type=float, show_default=True, help="Station spacing in meters.")
@click.option("--tile-length-km", default=60.0, type=float, show_default=True, help="Corridor tile length in km.")
@click.option("--overlap-km", default=6.0, type=float, show_default=True, help="Adjacent tile overlap in km.")
def cmd_datum(
    river: str,
    output_dir: str,
    dem_cache_dir: Optional[str],
    station_spacing: float,
    tile_length_km: float,
    overlap_km: float,
) -> None:
    res = build_static_datum(
        river_id=river,
        output_dir=output_dir,
        dem_cache_dir=dem_cache_dir,
        station_spacing_m=station_spacing,
        tile_length_km=tile_length_km,
        overlap_km=overlap_km,
    )
    click.echo(json.dumps(res, indent=2))


@main.command("extract", help="Tool 0: Extract annual river banklines via 9-Step Polygon-First Engine.")
@click.option("--guide", default=None, help="Path to river guide polyline (.shp, .gpkg, .gdb/layer, .geojson).")
@click.option("--config", "river_config", default=None, help="River ID or path to declarative config YAML.")
@click.option(
    "--source-mode",
    default="nogee_stac",
    show_default=True,
    type=click.Choice(["nogee_stac", "m2m_download", "gee", "local_tiles"]),
    help="Imagery acquisition backend.",
)
@click.option("--start-year", default=2022, type=int, show_default=True, help="First calendar year.")
@click.option("--end-year", default=None, type=int, help="Last calendar year (defaults to start-year).")
@click.option("--sensor", default="Auto (Sentinel-2 >=2016, Landsat <2016)", show_default=True, help="Sensor selection rule.")
@click.option("--buffer-km", default=10.0, type=float, show_default=True, help="Corridor half-width buffer in km.")
@click.option("--water-offset", default=0.0, type=float, show_default=True, help="MNDWI Otsu threshold offset.")
@click.option("--min-area-ha", default=1.5, type=float, show_default=True, help="Minimum water polygon area in hectares.")
@click.option("--out", "out_path", required=True, help="Output GeoPackage (.gpkg) or FileGDB (.gdb) path.")
@click.option("--tiles-dir", default=None, help="Directory of local or pre-downloaded raster tiles.")
@click.option("--dem", "dem_path", default=None, help="Optional DEM raster/VRT path.")
@click.option("--no-dem-barrier", is_flag=True, help="Disable 3D topographic barrier constraints.")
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
    tiles_dir: Optional[str],
    dem_path: Optional[str],
    no_dem_barrier: bool,
    credentials_file: Optional[str],
) -> None:
    creds = CredentialsConfig.resolve(credentials_file=credentials_file)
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
        tiles_dir=tiles_dir,
        dem_path=dem_path,
        use_dem_barrier=not no_dem_barrier,
        credentials=creds,
    )
    click.echo(json.dumps({"output_path": res.output_path, "years": res.years, "qa_reports": res.qa_reports}, indent=2))


@main.command("change", help="Tool 1: Compute baseline, orthogonal transects, and DSAS bank change rates.")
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


@main.command("custom-period", help="Tool 2: Calculate NBM and EPR for custom or pairwise period combinations.")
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


@main.command("morphometrics", help="Tool 3: Compute all 29 morphodynamic & kinematic transect parameters.")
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


@main.command("dynamics", help="Tool 4: Classify fluvial regimes, stability hazards, and planform mechanisms.")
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


@main.command("forecast", help="Tool 5: Benchmark 6 ML/KF models and project future banklines & hazard corridors.")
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
@click.option("--strict-causal", is_flag=True, help="Compute historical morphometrics strictly causally (<= t1).")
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
    strict_causal: bool,
) -> None:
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
        strict_causal_features=strict_causal,
    )
    click.echo(json.dumps({
        "model_family": res.model_family,
        "best_rmse_c": res.best_rmse_c,
        "horizons": res.horizons,
        "out_forecast_banklines": res.out_forecast_banklines,
        "out_hazard_corridor": res.out_hazard_corridor,
        "out_risk_zoning": res.out_risk_zoning,
        "out_metrics_table": res.out_metrics_table,
    }, indent=2))


@main.command("summarize", help="Tool 6: Generate 5 summary statistics tables and 8 300-DPI insight figures.")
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


@main.command("check-credentials", help="Inspect redacted credential status across providers.")
@click.option("--credentials-file", default=None, help="Optional path to api_credentials.json.")
@click.option(
    "--provider",
    default=None,
    help="Optional provider to validate (cdse, usgs_m2m, m2m_download, planetary_computer, gee, nogee_stac).",
)
def cmd_check_credentials(credentials_file: Optional[str], provider: Optional[str]) -> None:
    creds = CredentialsConfig.resolve(credentials_file=credentials_file)
    if provider:
        creds.validate_for_provider(provider)
    click.echo(json.dumps({
        "provider_status": creds.provider_status(),
        "credentials": creds.redacted_dict(),
    }, indent=2))
