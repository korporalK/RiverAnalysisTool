# `river_analysis` — Open-Source Python Library & CLI Guide (Version 1 Beta)

`river_analysis` (`v1.0.0` Beta) is a 100% open-source, **zero-ArcPy** Python library and unified CLI organized cleanly into **3 Parts / 7 Tools**:
- **Part 1 (Tool `1.1`):** Metric-projected (`dynamic_utm`) automated extraction of **River Polygons (preserving large islands), Left Banks, Right Banks, and Centerlines** from a user guide polyline + Sentinel-2 / Landsat imagery (HLS-harmonized, wired `water_index_method` & `trim_km`, optional flow-conditioned **HAND** DEM barrier off by default).
- **Part 2 (Tools `2.1`–`2.4`):** Historical bank change analysis (`EPSG:3857 → UTM` auto-reprojection, complementary L/R epoch pairing, scale-free $\bar{W}$-multipliers, `continuity` multi-hit policy), custom period rates & `LoD`, 29 scale-invariant morphometrics (`Normal_Width_m`, arc-length/spline curvature), and physical-`LoD` 14-regime fluvial dynamics fed directly by Part 1 banklines.
- **Part 3 (Tools `3.1`–`3.2`):** Strictly causal (`strict_causal_features=True`) coupled Centerline + Log-Width ML migration forecasting with **CQR** anisotropic uncertainty corridors, Spatio-Temporal Blocked CV, bilateral L+R / `Polygon_IoU` evaluation, and zero-mock 5-table / 8-figure publication reporting.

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

# Tool 3.1: 6-Model Causal ML Benchmark + Coupled Centerline/Log-Width Forecast + CQR
fc_res = forecast_migration(
    transects="outputs/river_stats.gpkg",
    intersects="outputs/river_stats.gpkg",
    baseline="outputs/river_stats.gpkg",
    date_field="DSAS_date",
    forecast_horizons="2026;2030;2035",
    strict_causal_features=True,   # Default: leakage-free causal predictors (<= t1)
    min_width_m=None,              # None auto-scales to min_width_ratio * P05(W)
    min_width_ratio=0.10,
    use_log_width=True,
    uncertainty_method="cqr",      # "cqr", "ekf_hybrid", or "empirical"
    spatial_cv_folds=5,
    spatial_buffer_transects=5,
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
| `river-analysis forecast` | **Part 3 — Tool `3.1`** | Run strictly causal 6-model benchmark, Spatio-Temporal CV, and generate future banklines/CQR corridors (`--min-width-m`, `--min-width-ratio`, `--uncertainty-method`, `--spatial-cv-folds`, `--sample-weight-mode`, `--use-log-width/--no-log-width`, `--strict-causal-features/--no-strict-causal-features`) |
| `river-analysis summarize` | **Part 3 — Tool `3.2`** | Export 5 summary tables (CSV + GPKG/GDB) and 8 zero-mock 300-DPI charts |
| `river-analysis check-credentials` | Config | Inspect redacted Sentinel-2 / Landsat provider status and validate credentials |

Example CLI workflow:

```bash
river-analysis check-credentials
river-analysis change --left-bank sample_data/left_bank.shp --right-bank sample_data/right_bank.shp --date-field DSAS_date --spacing 200 --out-transects outputs/river.gpkg/Transects --out-baseline outputs/river.gpkg/Baseline --out-intersects outputs/river.gpkg/Intersects
river-analysis custom-period --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --date-field DSAS_date
river-analysis morphometrics --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --date-field DSAS_date
river-analysis dynamics --transects outputs/river.gpkg/Transects
river-analysis forecast --transects outputs/river.gpkg/Transects --intersects outputs/river.gpkg/Intersects --baseline outputs/river.gpkg/Baseline --horizons "2026;2030;2035" --uncertainty-method cqr --spatial-cv-folds 5 --out-banklines outputs/forecast.gpkg --out-centerlines outputs/forecast.gpkg --out-polygons outputs/forecast.gpkg --out-corridor outputs/forecast.gpkg --out-metrics outputs/benchmark.csv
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

| Tool | ArcGIS Pro Tool (`RiverAnalysisTools.pyt`) | Open-Source Function (`river_analysis`) | Version 1 (Beta) Contract & Guarantees |
| :--- | :--- | :--- | :--- |
| **1.1** | `RiverBodyExtractor` | `extraction.extract_banklines` | Executes in `CorridorMetricCRS` (`metric_crs_mode="dynamic_utm"`), sensor-scaled opening (`kernel_radius=None`), `hls_harmonize=True`, `min_corridor_missing_pct=0.5%`, wired `water_index_method` & `trim_km`, opt-in flow-conditioned **HAND** DEM barrier (`use_dem_barrier=False`, `relief_mode="hand"`), width-adaptive `voronoi_step_m`, uncapped exterior wet snap (`snap_search_dist_m=None`), preserved Step 3 islands, gooseneck bend guard, and exact UTM `Area_km2`/`Length_km`. |
| **2.1** | `RiverBankChangeAnalysis` | `change.analyze_bank_change` | Auto-reprojects `EPSG:3857 → UTM`, pairs complementary L/R bank dates (`epoch_pair_tolerance_days=30`), auto-orients banks (`auto_orient_banks=True`), scales baseline/smoothing via contemporary $\bar{W}$ multipliers (`offset_w_mult=1.35`, `baseline_smooth_w_mult=4.0`, `length_w_p95_mult=1.45`, `transect_smooth_w_mult=15.0`), uses `smooth_polyline_gaussian` + `multi_hit_policy="continuity"`, preserves full fractional dates, and reports `WLR_SE` in true `m/yr`. |
| **2.2** | `CustomPeriodChangeCalculator` | `change.calculate_custom_period_change` | Dynamic pairwise `NBM_<y1>_<y2>_{L,R}_m`, `EPR_*`, and `LoD_<period>_{L,R}_m` with `multi_hit_policy="continuity"` and complementary L/R epoch pairing. |
| **2.3** | `BanklineMorphometricsCalculator` | `morphometrics.compute_morphometrics` | All 29 canonical fields plus `Normal_Width_m`; arc-length/spline curvature (`curvature_smooth_window_w=1.0`), $\bar{W}$-scaled `Curv_Lag` (`0.5..5.0 W`) & `Neck_Dist_m` (`neck_min_arc_w=4.0`), lateral-shift `Asymmetry_Ratio`, velocity `Disp_Volatility`, `<3` epoch suppression for `Accel_C_m_yr2` & `Historical_LRR_R2`, and `Scale_Correction_k=1.0` after UTM auto-reprojection. |
| **2.4** | `ChannelDynamicsCalculator` | `dynamics.classify_channel_dynamics` | Physical `LoD = hypot(uncy_1, uncy_2)`, $\bar{W}$/$\Delta t$-normalized 14-regime & 5-tier hazard scoring (`dynamics_config`), narrowing excluded from erosion hazard points, `"Symmetrical Channel Narrowing / Constriction"`. |
| **3.1** | `RiverMigrationForecaster` | `forecasting.forecast_migration` | `strict_causal_features=True` default, `Has_Prior_Vel` (32 features), `sample_weight_mode="inverse_dt_overlap"`, `use_log_width=True`, scale-relative `min_width_m=None` (`min_width_ratio=0.10`), 6-model bilateral L+R + `Polygon_IoU` benchmark (`KF` `k=2` + `DSAS_uncy^2`, `MLP` target scaling), `Conformal Quantile (CQR)` growing anisotropic corridors (`uncertainty_method="cqr"`), and 5-fold buffered `run_spatiotemporal_cv`. |
| **3.2** | `RiverSummaryStatistics` | `reporting.generate_summary_statistics` & `generate_insight_plots` | Dynamic epoch discovery; 5 schema-clean tables (`Uncapped_Share_Pct`, Table 4 layer reconstruction) and 8 zero-mock 300-DPI charts (`"Data Unavailable"` panels when omitted, safe sklearn loss sign). |
| **I/O** | `arcpy` cursor / FGDB | `io.read_vector`, `write_vector`, `read_table`, `write_table` | Open-source GDAL `OGR`/`OSR` supporting `.gpkg`, `.gdb` (`OpenFileGDB`), `.shp`, `.geojson`, `.csv`, `.json` |
