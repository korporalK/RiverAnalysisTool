# `river_analysis` — Open-Source Python Library & CLI Guide

`river_analysis` is a 100% open-source, **zero-ArcPy** Python library (`v1.1.0`) and unified CLI organized cleanly into **3 Parts / 7 Tools**:
- **Part 1 (Tool `1.1`):** Automated extraction of **River Polygons, Left Banks, Right Banks, and Centerlines** from a user guide polyline + Sentinel-2 / Landsat imagery (+ optional DEM barrier, off by default).
- **Part 2 (Tools `2.1`–`2.4`):** Historical bank change analysis, custom period rates, 29-field morphometrics, and 14-regime fluvial dynamics fed directly by Part 1 banklines.
- **Part 3 (Tools `3.1`–`3.2`):** Coupled Centerline + Width ML migration forecasting and 5-table / 8-figure publication reporting.

It delivers full mathematical and schema parity with `RiverAnalysisTools.pyt` using `osgeo.ogr`/`osgeo.osr` (GDAL), `shapely`, `pyproj`, `numpy`, `scipy`, `pandas`, `scikit-learn`, `matplotlib`, and `click`.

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
| `[dev]` | Automated testing (`pytest`) | `pip install -e ".[dev]"` |
| `[docs]` | Documentation tooling (`markdown`, `pymdown-extensions`) | `pip install -e ".[docs]"` |

Install for development:

```bash
pip install -e ".[ml,dev]"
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

# Optional Part 1 (Tool 1.1): Extract Annual Polygons, Left/Right Banks & Centerlines from user polyline
# ext = pipe.extract(guide_polyline="my_river_guide_utm.shp", start_year=2020, end_year=2024)

# Part 2 -> Part 3 (Tools 2.1 -> 2.2 -> 2.3 -> 2.4 -> 3.1 -> 3.2) on multi-year banklines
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

### Option B: Modular Function Calls (Parts 1–3 / Tools 1.1–3.2)

```python
from river_analysis import (
    extract_banklines,
    analyze_bank_change,
    calculate_custom_period_change,
    compute_morphometrics,
    classify_channel_dynamics,
    forecast_migration,
    generate_summary_statistics,
    generate_insight_plots,
)

# Tool 1.1 (Part 1): Bankline, Polygon & Centerline Extraction
# ext_res = extract_banklines(
#     guide_polyline="my_river_guide_utm.shp",
#     start_year=2018,
#     end_year=2024,
#     out_path="outputs/my_river.gpkg",
#     use_dem_barrier=False,  # Off by default; enable for steep mountain gorges
# )

# Tool 2.1: Bank Change & DSAS Rates (NBM, EPR, LRR, WLR, Width_*)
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

# Tool 2.2: Custom Pairwise Period Change (NBM_<y1>_<y2>_{L,R}_m, EPR_*)
calculate_custom_period_change(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    transects_layer="Transects",
    intersects_layer="Intersects",
    baseline_layer="Baseline",
)

# Tool 2.3: All 29 Bankline Morphometric Fields across 7 Families
compute_morphometrics(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    transects_layer="Transects",
    intersects_layer="Intersects",
    baseline_layer="Baseline",
)

# Tool 2.4: Channel Dynamics & Fluvial Regime Classification
classify_channel_dynamics(
    transects="outputs/river_stats.gpkg",
    transects_layer="Transects",
)

# Tool 3.1: 6-Model ML Hindcast Benchmark + Coupled Centerline/Width Forecast
fc_res = forecast_migration(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    forecast_horizons="2026;2030;2035",
    strict_causal_features=False,  # Set True for leakage-free hindcasts using epochs <= t1
    min_width_m=100.0,             # Configurable minimum forecasted channel width floor (m)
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

# Tool 3.2: Summary Statistics (5 tables) & 8 Insight Plots (300 DPI)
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

Installing the package exposes the `river-analysis` console command (and `python -m river_analysis`). `river-analysis --help` groups all subcommands via `GroupedCommandGroup` across **Part 1**, **Part 2**, **Part 3**, and **Diagnostics**:

```bash
river-analysis --help
```

### Subcommands (Parts 1–3)

| Subcommand | Part / Tool | Description |
| :--- | :---: | :--- |
| `river-analysis extract` | **Part 1 — Tool `1.1`** | Extract annual River Polygons, Left/Right Banks & Centerlines from user polyline + Sentinel-2/Landsat (`nogee_stac`, `m2m_download`, `local_tiles`; opt-in `--use-dem-barrier`) |
| `river-analysis change` | **Part 2 — Tool `2.1`** | Compute PAEK smoothing, baseline, non-crossing transects, and DSAS rates |
| `river-analysis custom-period` | **Part 2 — Tool `2.2`** | Compute pairwise custom-period `NBM_*` and `EPR_*` rates |
| `river-analysis morphometrics` | **Part 2 — Tool `2.3`** | Populate all 29 morphodynamic & kinematic fields across 7 families |
| `river-analysis dynamics` | **Part 2 — Tool `2.4`** | Classify `Fluvial_Regime_*`, `Stability_Hazard_*`, and `Planform_Mech_*` |
| `river-analysis forecast` | **Part 3 — Tool `3.1`** | Run 6-model hindcast benchmark & generate future banklines/corridors/risk zones (`--min-width-m`, `--strict-causal-features` / `--strict-causal`) |
| `river-analysis summarize` | **Part 3 — Tool `3.2`** | Export 5 structured summary tables (CSV + GPKG/GDB) and 8 300-DPI charts |
| `river-analysis check-credentials` | Config | Inspect redacted Sentinel-2 / Landsat provider status and validate credentials |

Example CLI workflow:

```bash
river-analysis check-credentials
river-analysis change --left-bank sample_data/left_bank.shp --right-bank sample_data/right_bank.shp --date-field DSAS_date --spacing 200 --out-transects outputs/river.gpkg/Transects --out-baseline outputs/river.gpkg/Baseline --out-intersects outputs/river.gpkg/Intersects
river-analysis custom-period --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --date-field DSAS_date
river-analysis morphometrics --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --date-field DSAS_date
river-analysis dynamics --transects outputs/river.gpkg/Transects
river-analysis forecast --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --horizons "2026;2030;2035" --min-width-m 100.0 --strict-causal-features --out-banklines outputs/forecast.gpkg --out-centerlines outputs/forecast.gpkg --out-polygons outputs/forecast.gpkg --out-corridor outputs/forecast.gpkg --out-metrics outputs/benchmark.csv
river-analysis summarize --transects outputs/river.gpkg/Transects --out-tables-db outputs/river.gpkg --out-csv-dir outputs/tables --out-figures-dir outputs/figures
```

---

## 4. Credentials Management (`CredentialsConfig`)

`river_analysis.credentials.CredentialsConfig` unifies authentication across Sentinel-2 and Landsat providers without ever leaking secrets in logs or `repr()`.

### Supported Providers & Environment Variables

| Provider | Fields | Environment Variables |
| :--- | :--- | :--- |
| **Copernicus CDSE (Sentinel-2)** | `cdse_client_id`, `cdse_client_secret`, `cdse_username`, `cdse_password` | `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD` |
| **USGS EarthExplorer M2M (Landsat)** | `usgs_username`, `usgs_token`, `usgs_password` | `USGS_USERNAME`, `USGS_TOKEN`, `USGS_PASSWORD` |
| **Planetary Computer (Landsat STAC)** | `pc_subscription_key` | `PC_SDK_SUBSCRIPTION_KEY` |
| **Credentials JSON Path** | `credentials_file` | `RIVER_ANALYSIS_CREDS` |

### Resolution Precedence (Highest to Lowest)
1. Explicit keyword arguments passed to `CredentialsConfig.resolve(...)`
2. Environment variables (`CDSE_*`, `USGS_*`, `PC_SDK_SUBSCRIPTION_KEY`)
3. Explicit `credentials_file` JSON path (if provided)
4. `RIVER_ANALYSIS_CREDS` JSON file path (if set)
5. User config file `~/.config/river_analysis/api_credentials.json`

```python
from river_analysis import CredentialsConfig

creds = CredentialsConfig.resolve()
print(creds)                  # Secrets automatically masked as "***REDACTED***"
print(creds.redacted_dict())  # Safe for structured JSON logging
creds.validate_for_provider("cdse")  # Raises clear ValueError if required fields are missing
```

---

## 5. Module Reference & Open-Source vs. ArcGIS Pro Parity Matrix

| Tool | ArcGIS Pro Tool (`RiverAnalysisTools.pyt`) | Open-Source Function (`river_analysis`) | Notes & Guarantees (Including V1.2 Scientific Fixes) |
| :--- | :--- | :--- | :--- |
| **1.1** | `RiverBodyExtractor` | `extraction.extract_banklines` | User polyline tiling (`_tiling.py`), `nogee_stac` / `m2m_download` / `local_tiles`, optional `use_dem_barrier=False`, outputs **River Polygons + Left/Right Banks + Centerlines**. V1.2 `_stac_ingest.py` guards S2 PB 04.00+ BOA `-0.1` against double-subtraction (`_extract_s2_scale_offset`, `harmonize_s2_reflectance`), uses `GRA_NearestNeighbour` strictly for categorical/mask/QA bands vs. `GRA_Bilinear` for optical bands (`_resample_alg_for_band`), and aligns water-seeded Otsu (`compute_water_seeded_otsu_mask`) with `stage03`. |
| **2.1** | `RiverBankChangeAnalysis` | `change.analyze_bank_change` | Pure-Python PAEK smoothing, migration-envelope right-bank baseline, greedy max-degree non-crossing transects, DSAS rates (`NBM`, `EPR`, `LRR`, `WLR`, `Width_*`). V1.2 fixes `WLR_SE` to true `m/yr` units (`s2_w = ss_res_w / (n_pts - 2)`). |
| **2.2** | `CustomPeriodChangeCalculator` | `change.calculate_custom_period_change` | Dynamic pairwise `NBM_<y1>_<y2>_{L,R}_m` and `EPR_<y1>_<y2>_{L,R}_m_yr`. |
| **2.3** | `BanklineMorphometricsCalculator` | `morphometrics.compute_morphometrics` | All 29 morphodynamic & kinematic fields across 7 families; handles multi-hit meander loops via `pivot_table`. V1.2 fixes `Asymmetry_Ratio` lateral-shift dominance (`(delta_l + delta_r) / (\|delta_l\| + \|delta_r\| + 1e-3)`), suppresses fabricated 2-epoch `Accel_C_m_yr2` (`NaN`/`None` when `< 3` epochs), and warns on `EPSG:3857` secant-latitude distortion. |
| **2.4** | `ChannelDynamicsCalculator` | `dynamics.classify_channel_dynamics` | Dynamic period discovery, bank states, `Fluvial_Regime_*`, `Stability_Hazard_*`, `Planform_Mech_*`. |
| **3.1** | `RiverMigrationForecaster` | `forecasting.forecast_migration` | 6-model benchmark (`Persistence`, `Ridge`, `RandomForest`, `HistGBR`, `KinematicKalmanFilter`, `MLP`), coupled $C \pm W/2$ (`0` bank inversions), 95% CI corridors, 3-tier risk zones, `strict_causal_features: bool = False`, and `min_width_m: float = 100.0`. V1.2 fixes `KinematicKalmanFilter` `measurements[1]` double-counting, wraps `MLPRegressor` in `TransformedTargetRegressor(StandardScaler())`, reconciles cumulative envelope uncertainty metadata, and populates `ForecastResult.train_scores`/`val_scores`. |
| **3.2** | `RiverSummaryStatistics` | `reporting.generate_summary_statistics` & `generate_insight_plots` | Dynamic field/year discovery; 5 summary tables (CSV + GPKG/GDB) and 8 300-DPI charts. V1.2 removes all synthetic `np.random`/hardcoded plot fallbacks (rendering honest `"Data Unavailable"` panels when called standalone with `None` args) and safely handles negative sklearn scores in Fig. 1. |
| **I/O** | `arcpy` cursor / FGDB | `io.read_vector`, `write_vector`, `read_table`, `write_table` | Open-source GDAL `OGR`/`OSR` supporting `.gpkg`, `.gdb` (`OpenFileGDB`), `.shp`, `.geojson`, `.csv`, `.json` |
