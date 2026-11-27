# `river_analysis` — Open-Source Python Library & CLI Guide

`river_analysis` is a 100% open-source, **zero-ArcPy** Python library and unified CLI for multi-temporal river bankline extraction, DSAS-style erosion/accretion change analysis, morphodynamics, regime classification, machine-learning migration forecasting, and automated summary reporting.

It delivers full mathematical and schema parity with the ArcGIS Pro `RiverAnalysisTools.pyt` toolbox (Stage 0 + Tools 0–6) using `osgeo.ogr`/`osgeo.osr` (GDAL), `shapely`, `pyproj`, `numpy`, `scipy`, `pandas`, `scikit-learn`, `matplotlib`, and `click`.

---

## 1. Installation

### Core Open-Source Package
Requires Python **3.9 – 3.13** and GDAL (`osgeo.gdal` / `osgeo.ogr`).

```bash
pip install -e .
```

### Optional Extras

| Extra | Purpose | Command |
| :--- | :--- | :--- |
| `[ml]` | Machine learning forecasting (`scikit-learn >= 1.2`, `joblib`) | `pip install -e ".[ml]"` |
| `[gee]` | Google Earth Engine export integration (`earthengine-api`) | `pip install -e ".[gee]"` |
| `[dev]` | Automated testing (`pytest`) | `pip install -e ".[dev]"` |
| `[docs]` | Documentation tooling (`markdown`, `pymdown-extensions`) | `pip install -e ".[docs]"` |

Install everything for development:

```bash
pip install -e ".[ml,gee,dev]"
```

> **Windows / Conda / ArcGIS Pro Clone Note**: If using `osgeo.gdal` from conda-forge or an existing ArcGIS Pro Python environment, pass `--no-build-isolation --no-deps` when installing into an isolated `.venv` seeded with `--system-site-packages` so GDAL binary bindings are preserved.

---

## 2. Quickstart (Python API)

### Option A: End-to-End via `RiverPipeline`

```python
from river_analysis import RiverPipeline, CredentialsConfig

creds = CredentialsConfig.resolve()  # Reads env vars or ~/.config/river_analysis/api_credentials.json
pipe = RiverPipeline(
    workspace_dir="./outputs/my_river",
    credentials=creds,
    output_format="gpkg",  # Supports "gpkg" (GeoPackage) or "gdb" (OpenFileGDB)
)

# Run Tools 1 -> 2 -> 3 -> 4 -> 5 -> 6 on bankline shapefiles/layers
results = pipe.run_post_extraction_suite(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    date_field="DSAS_date",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
)

print("Transects layer:", results["change"].transects_path)
print("Summary tables:", list(results["reporting"]["tables"].keys()))
print("Insight figures:", list(results["reporting"]["figures"].keys()))
```

### Option B: Modular Function Calls (Tools 0–6)

```python
from river_analysis import (
    analyze_bank_change,
    calculate_custom_period_change,
    compute_morphometrics,
    classify_channel_dynamics,
    forecast_migration,
    generate_summary_statistics,
    generate_insight_plots,
)

# Tool 1: Bank Change & DSAS Rates (NBM, EPR, LRR, WLR, Width_*)
change_res = analyze_bank_change(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    date_field="DSAS_date",
    transect_spacing=200.0,
    out_transects="outputs/river_stats.gpkg",
    out_baseline="outputs/river_stats.gpkg",
    out_intersects="outputs/river_stats.gpkg",
    transects_layer="Transects",
    baseline_layer="Baseline",
    intersects_layer="Intersects",
)

# Tool 2: Custom Pairwise Period Change (NBM_<y1>_<y2>_{L,R}_m, EPR_*)
calculate_custom_period_change(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    transects_layer="Transects",
    intersects_layer="Intersects",
    baseline_layer="Baseline",
)

# Tool 3: All 29 Bankline Morphometric Fields across 7 Families
compute_morphometrics(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    transects_layer="Transects",
    intersects_layer="Intersects",
    baseline_layer="Baseline",
)

# Tool 4: Channel Dynamics & Fluvial Regime Classification
classify_channel_dynamics(
    transects="outputs/river_stats.gpkg",
    transects_layer="Transects",
)

# Tool 5: 6-Model ML Hindcast Benchmark + Coupled Centerline/Width Forecast
fc_res = forecast_migration(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    forecast_horizons="2026;2030;2035",
    out_forecast_banklines="outputs/forecast.gpkg",
    out_forecast_centerlines="outputs/forecast.gpkg",
    out_forecast_polygons="outputs/forecast.gpkg",
    out_hazard_corridor="outputs/forecast.gpkg",
    out_metrics_table="outputs/forecast_benchmark.csv",
    out_figures_dir="outputs/figures",
    transects_layer="Transects",
    intersects_layer="Intersects",
    baseline_layer="Baseline",
)

# Tool 6: Summary Statistics (5 tables) & 8 Insight Plots (300 DPI)
tables = generate_summary_statistics(
    transects="outputs/river_stats.gpkg",
    out_tables_path="outputs/river_stats.gpkg",
    out_csv_dir="outputs/tables",
    transects_layer="Transects",
    forecast_result=fc_res,
)
figures = generate_insight_plots(
    out_figures_dir="outputs/figures",
    benchmark_df=fc_res.benchmark_df,
    forecast_result=fc_res,
)
```

---

## 3. Unified CLI Reference (`river-analysis`)

Installing the package exposes the `river-analysis` console command (and `python -m river_analysis`).

```bash
river-analysis --help
```

### Subcommands

| Subcommand | Stage / Tool | Description |
| :--- | :--- | :--- |
| `river-analysis datum` | Stage 0 | Build static centerline & 500 m station datum (WorldCover + GLO-30 DEM) |
| `river-analysis extract` | Tool 0 | Extract multi-temporal banklines (`nogee_stac`, `m2m_download`, `gee`, `local_tiles`) |
| `river-analysis change` | Tool 1 | Compute PAEK smoothing, baseline, non-crossing transects, and DSAS rates |
| `river-analysis custom-period` | Tool 2 | Compute pairwise custom-period `NBM_*` and `EPR_*` rates |
| `river-analysis morphometrics` | Tool 3 | Populate all 29 morphodynamic & kinematic fields across 7 families |
| `river-analysis dynamics` | Tool 4 | Classify `Fluvial_Regime_*`, `Stability_Hazard_*`, and `Planform_Mech_*` |
| `river-analysis forecast` | Tool 5 | Run 6-model hindcast benchmark & generate future banklines/corridors/risk zones |
| `river-analysis summarize` | Tool 6 | Export 5 structured summary tables (CSV + GPKG/GDB) and 8 300-DPI charts |
| `river-analysis check-credentials` | Config | Inspect redacted provider status and validate credentials for a provider |

Example CLI workflow:

```bash
river-analysis check-credentials
river-analysis change --left-bank sample_data/left_bank.shp --right-bank sample_data/right_bank.shp --date-field DSAS_date --spacing 200 --out-transects outputs/river.gpkg/Transects --out-baseline outputs/river.gpkg/Baseline --out-intersects outputs/river.gpkg/Intersects
river-analysis custom-period --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --date-field DSAS_date
river-analysis morphometrics --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --date-field DSAS_date
river-analysis dynamics --transects outputs/river.gpkg/Transects
river-analysis forecast --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --horizons "2026;2030;2035" --out-banklines outputs/forecast.gpkg --out-centerlines outputs/forecast.gpkg --out-polygons outputs/forecast.gpkg --out-corridor outputs/forecast.gpkg --out-metrics outputs/benchmark.csv
river-analysis summarize --transects outputs/river.gpkg/Transects --out-tables-db outputs/river.gpkg --out-csv-dir outputs/tables --out-figures-dir outputs/figures
```

---

## 4. Credentials Management (`CredentialsConfig`)

`river_analysis.credentials.CredentialsConfig` unifies authentication across all satellite/cloud providers without ever printing or leaking secrets in logs or `repr()`.

### Supported Providers & Environment Variables

| Provider | Fields | Environment Variables |
| :--- | :--- | :--- |
| **Copernicus CDSE** | `cdse_client_id`, `cdse_client_secret`, `cdse_username`, `cdse_password` | `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD` |
| **USGS EarthExplorer M2M** | `usgs_username`, `usgs_token`, `usgs_password` | `USGS_USERNAME`, `USGS_TOKEN`, `USGS_PASSWORD` |
| **Planetary Computer** | `pc_subscription_key` | `PC_SDK_SUBSCRIPTION_KEY` |
| **Google Earth Engine** | `gee_project`, `gee_service_account`, `gee_key_file` | `GEE_PROJECT`, `GEE_SERVICE_ACCOUNT`, `GEE_KEY_FILE` |
| **Credentials JSON Path** | `credentials_file` | `RIVER_ANALYSIS_CREDS` |

### Resolution Precedence (Highest to Lowest)
1. Explicit keyword arguments passed to `CredentialsConfig.resolve(...)`
2. Environment variables (`CDSE_*`, `USGS_*`, `PC_SDK_SUBSCRIPTION_KEY`, `GEE_*`)
3. Explicit `credentials_file` JSON path (if provided)
4. `RIVER_ANALYSIS_CREDS` JSON file path (if set)
5. User config file `~/.config/river_analysis/api_credentials.json`

### Safe Logging & Validation

```python
from river_analysis import CredentialsConfig

creds = CredentialsConfig.resolve()
print(creds)                  # Secrets automatically masked as "***REDACTED***"
print(creds.redacted_dict())  # Safe for structured JSON logging
creds.validate_for_provider("cdse")  # Raises clear ValueError if required fields are missing
```

---

## 5. Module Reference & Open-Source vs ArcGIS Pro Parity Matrix

| Stage / Tool | ArcGIS Pro Tool (`RiverAnalysisTools.pyt`) | Open-Source Function (`river_analysis`) | Notes & Enhancements |
| :--- | :--- | :--- | :--- |
| **Stage 0** | `GenerateStaticDatum` | `datum.build_static_datum` | WorldCover water mask + Dijkstra centerline + GLO-30 DEM flow direction + 500 m stations |
| **Tool 0** | `RiverBodyExtractor` | `extraction.extract_banklines` | Supports `nogee_stac`, `m2m_download` (pure-OGR bbox + `CredentialsConfig`), `gee`, `local_tiles` |
| **Tool 1** | `RiverBankChangeAnalysis` | `change.analyze_bank_change` | Pure-Python PAEK smoothing, migration envelope right-bank baseline, greedy max-degree non-crossing transects, DSAS rates (`NBM`, `EPR`, `LRR`, `WLR`, `Width_*`) |
| **Tool 2** | `CustomPeriodChangeCalculator` | `change.calculate_custom_period_change` | Dynamic pairwise `NBM_<y1>_<y2>_{L,R}_m` and `EPR_<y1>_<y2>_{L,R}_m_yr` |
| **Fixed Datum** | CLI fixed-datum workflow | `change.compute_fixed_datum_migration` | Fixed 500 m perpendicular station migration vector calculation |
| **Tool 3** | `BanklineMorphometrics` | `morphometrics.compute_morphometrics` | All 29 morphodynamic & kinematic fields across 7 families; fixes `pandas.pivot` duplicate-hit crash |
| **Tool 4** | `ChannelDynamicsCalculator` | `dynamics.classify_channel_dynamics` | Dynamic period discovery, bank states, `Fluvial_Regime_*`, `Stability_Hazard_*`, `Planform_Mech_*` |
| **Tool 5** | `RiverMigrationForecaster` | `forecasting.forecast_migration` | 6-model hindcast benchmark (`Persistence`, `Ridge`, `RandomForest`, `HistGBR`, `KinematicKalmanFilter`, `MLP`), coupled Centerline+Width (0 bank inversions), 95% CI corridors, 3-tier risk zones, optional `strict_causal_features=True` |
| **Tool 6a** | `RiverSummaryStatistics` | `reporting.generate_summary_statistics` | Fully dynamic field/year discovery (no hardcoded `2000_2024`); 5 tables exported to CSV + GPKG/GDB |
| **Tool 6b** | `ModelInsightPlotter` | `reporting.generate_insight_plots` | 8 300-DPI analytical & diagnostic charts |
| **Vector I/O** | `arcpy` cursor / FGDB | `io.read_vector`, `write_vector`, `read_table`, `write_table` | Open-source GDAL `OGR`/`OSR` supporting `.gpkg`, `.gdb` (`OpenFileGDB`), `.shp`, `.geojson`, `.csv`, `.json` |
