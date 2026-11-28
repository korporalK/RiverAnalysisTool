# ArcGIS Pro Toolbox & CLI User Guide (`RiverAnalysisTools.pyt`)

**Compatible with:** ArcGIS Pro 3.x+, Python 3.9–3.13, Headless CLI (`scripts/run_toolbox_cli.py`), and the open-source `river_analysis` Python library.

---

## 1. 3-Part / 7-Tool Architecture

`RiverAnalysisTools.pyt` organizes all **7 geoprocessing tools** into **3 explicit Parts** (mapped cleanly onto Article 1 and Article 2) while preserving every legacy Python class name (`RiverBodyExtractor`, `RiverBankChangeAnalysis`, `CustomPeriodChangeCalculator`, `BanklineMorphometricsCalculator`, `ChannelDynamicsCalculator`, `RiverMigrationForecaster`, `RiverSummaryStatistics`) for backward compatibility with existing ArcPy scripts:

| Part (Toolset Category) | Tool Label | Python Class Name | Primary Role | Article |
| :--- | :--- | :--- | :--- | :---: |
| **Part 1 - River Bankline & Polygon Extraction** | `1.1 Automated River Bankline, Polygon & Centerline Extractor` | `RiverBodyExtractor` | From a user guide polyline + Sentinel-2/Landsat (+ optional DEM barrier, off by default), extracts annual **River Polygons, Left Banks, Right Banks & Centerlines** | **Article 1** |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.1 River Bank Change Analysis` | `RiverBankChangeAnalysis` | Auto-morphometry baseline from Part 1 banks, non-crossing orthogonal transects, `NBM`, `EPR`, `LRR`, `WLR`, annual widths | **Article 2 (Part A)** |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.2 Custom Period Change Calculator` | `CustomPeriodChangeCalculator` | Pairwise, consecutive, baseline-to-recent, and flood/barrage sub-period `NBM` & `EPR` rates | **Article 2 (Part A)** |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.3 Bankline Morphometrics & Kinematics` | `BanklineMorphometricsCalculator` | 29 physical, curvature, Hickin–Nanson $R_c/W$, velocity, upstream lag & neck cut-off fields | **Article 2 (Part A)** |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.4 Fluvial Regime & Channel Dynamics` | `ChannelDynamicsCalculator` | 14 fluvial regimes, 5-tier stability hazard scores, outer-bank attack & process labels | **Article 2 (Part A)** |
| **Part 3 - Channel Migration Forecasting & Reporting** | `3.1 River Channel Migration Forecaster` | `RiverMigrationForecaster` | Coupled Centerline + Width ML ensemble (`0` inversions), 95% CI corridors, 3-tier zoning | **Article 2 (Part B)** |
| **Part 3 - Channel Migration Forecasting & Reporting** | `3.2 Summary Statistics & Visual Insights` | `RiverSummaryStatistics` | 5 native FileGDB standalone tables, CSV exports, and 8 300-DPI diagnostic charts | **Article 2 (Part B)** |

---

## 2. ArcGIS Pro GUI Setup

1. Open **ArcGIS Pro** (3.x or later).
2. In the **Catalog** pane, right-click **Toolboxes** → **Add Toolbox** and select [`RiverAnalysisTools.pyt`](../../RiverAnalysisTools.pyt).
3. Ensure your ArcGIS Pro Python environment (or cloned conda environment) has `numpy`, `scipy`, `scikit-learn`, `shapely`, `pyproj`, `pandas`, `pyyaml`, and `matplotlib` installed (see `requirements.txt`).
4. Expand the 3 toolset folders (**Part 1**, **Part 2**, **Part 3**) under `RiverAnalysisTools.pyt`. Every parameter displays rich GUI tooltips and command syntax synchronized from the companion `RiverAnalysisTools.*.pyt.xml` files.

---

## 3. Satellite Acquisition Modes & API Credentials Setup (Tool 1.1)

Tool `1.1` (`RiverBodyExtractor`) uses **Sentinel-2 (10 m)** and **Landsat (30 m)** imagery across **3 acquisition modes** selected via `extraction_mode`:

1. **`Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)`** *(Default)*
   - Streams **Sentinel-2 L2A (10 m)** COGs from AWS Earth Search STAC and performs automatic **Landsat 8/9 C2 L2 (30 m)** void-infill via Microsoft Planetary Computer STAC when missing pixels $\ge 2\%$.
   - **No API keys or tokens are required.** Optionally supply `pc_subscription_key` for higher Planetary Computer SAS rate limits.
2. **`Direct Download (Copernicus CDSE + USGS M2M)`**
   - Downloads selective spectral bands via Copernicus Data Space Ecosystem (CDSE) and USGS Machine-to-Machine (M2M) APIs into `imagery_source`.
   - Requires **CDSE credentials** (`cdse_client_id` + `cdse_client_secret`, or `cdse_username` + `cdse_password`) for Sentinel-2, and **USGS M2M credentials** (`usgs_username` + `usgs_app_token`) for Landsat.
3. **`Local Pre-Downloaded Imagery Folder`**
   - Runs offline against pre-downloaded Sentinel-2/Landsat GeoTIFFs in `imagery_source` with all cloud credential fields disabled.

*(Note: Historical Google Earth Engine reference scripts remain archived in `experiments/legacy/gee_comparison/` solely for benchmark comparison in Article 1.)*

### Secure Credential Configuration (Three Supported Precedence Levels)

Credentials are resolved in strict precedence order:
1. **Explicit Toolbox Parameters** (under **API Credentials & Authentication**): All secret tokens (`cdse_client_secret`, `cdse_password`, `usgs_app_token`, `pc_subscription_key`) use ArcGIS Pro `GPStringHidden` so they are masked in the GUI and Geoprocessing History.
2. **External Credentials JSON File (`credentials_json_file`)**: Copy `scripts/api_credentials.json.example` to a **private directory outside the repository** (e.g., `~/.config/river_analysis/api_credentials.json`), fill in your credentials, and point `credentials_json_file` (or `RIVER_ANALYSIS_CREDS` environment variable) to it.
3. **Environment Variables**:
   - `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`
   - `USGS_USERNAME`, `USGS_APP_TOKEN` (or `USGS_APPLICATION_TOKEN`)
   - `PC_SDK_SUBSCRIPTION_KEY` (or `PC_SUBSCRIPTION_KEY`)

> [!CAUTION]
> **Never commit `api_credentials.json` or paste raw API secrets into scripts or git-tracked files.** Tool `1.1` automatically redacts all secrets (`***REDACTED***`) in log messages.

### Progressive-Disclosure UI/UX, Outputs & Optional DEM Barrier (V1.2)
- **Clean Default Dialog (`show_advanced_options`):** Both Tool `1.1` (`RiverBodyExtractor`) and Tool `3.1` (`RiverMigrationForecaster`) expose `show_advanced_options` (`GPBoolean`, default `False`, category `Advanced Options`). By default, algorithmic tuning overrides, parallel-worker controls, credential overrides, and experimental flags remain disabled (`enabled = False`) so the default dialog shows only essential inputs, acquisition mode, years/horizons, and outputs. Checking `show_advanced_options = True` unlocks the advanced controls cleanly.
- **Nested DEM Gating (Tool `1.1`):** `use_dem_barrier` defaults to **`False`** (alluvial floodplains). In Tool `1.1`, `dem_path` and `barrier_relief_m` (`30.0 m`) use nested gating (`enabled = bool(show_advanced_options and use_dem_barrier)`), keeping terrain overrides hidden/disabled until both advanced options and the DEM barrier are enabled.
- **Diagnostic Layer Label (`save_monthly`):** Tool `1.1` displays `save_monthly` in the ArcGIS Pro GUI as **`"Save Intermediate 9-Step Diagnostic Layers"`** while preserving the underlying Python parameter name `save_monthly` for full ArcPy/CLI backward compatibility.
- **Conditional `period_combinations` (Tools `2.2` & `2.4`):** `period_combinations.enabled` is gated dynamically on `period_mode` (`"custom" in mode.lower()`), matching initial `getParameterInfo()` state (`True` by default in Tool `2.2`, `False` in Tool `2.4`) with `updateParameters()`.
- **Causal & Scale-Aware Forecasting Controls (Tool `3.1`):** Under `show_advanced_options = True`, Tool `3.1` exposes **`strict_causal_features`** (`GPBoolean`, default `False` for backward parity; set `True` to recompute morphometric features strictly from epochs $\le t_1$ without future leakage) and **`min_width_m`** (`GPDouble`, default `100.0`, validated $\ge 0$, controlling the minimum predicted channel width floor).
- **Outputs:** In addition to `out_left_bank` (`Annual_Left_Banks`) and `out_right_bank` (`Annual_Right_Banks`), Tool `1.1` exposes optional **`out_polygon`** (`Annual_River_Polygons`) and **`out_centerline`** (`Annual_Centerlines`) parameters so users get all four canonical Part 1 geometries per extracted year.

---

## 4. Parameter Tuning Guide & Sensitivity Reference

| Tool | Key Parameters | Recommended Range / Default | Effect of Increasing / Decreasing |
| :--- | :--- | :--- | :--- |
| **1.1 Extractor** | `in_guide_polyline` + `buffer_km` (or `river_config_yaml`) | `buffer_km = 10.0 km` | Supplying `in_guide_polyline` + `buffer_km` runs any custom river immediately; optional `river_config_yaml` enables multi-regime overrides along `1,000+ km` corridors. |
| **1.1 Extractor** | `show_advanced_options`, `water_offset` | `False`, `0.0` (`-0.2` to `+0.2`) | Enable `show_advanced_options` to tune `water_offset`: positive values tighten masks against wet sandbars; negative values recover turbid/shallow threads. |
| **1.1 Extractor** | `use_dem_barrier`, `barrier_relief_m`, `dem_path` | `False`, `30.0 m` | Off by default for floodplain rivers; enable both `show_advanced_options` and `use_dem_barrier` on gorges/foothills to block valley-wall bleed without pinching active water. |
| **1.1 Extractor** | `save_monthly` (*"Save Intermediate 9-Step Diagnostic Layers"*) | `False` | Exports the intermediate Step 1–9 and `Diff*` diagnostic polygons/polylines alongside the canonical Part 1 outputs. |
| **2.1 Bank Change** | `transect_spacing` | `100 Meters` (50–500 m) | Finer spacing resolves sharp meander apices; coarser spacing reduces crossing-pruning overhead on long reaches. |
| **2.2 / 2.4 Periods** | `period_mode`, `period_combinations` | `Custom` (2.2) / `All` (2.4) | `period_combinations` is enabled automatically whenever `period_mode` selects custom period pairs (`"custom" in mode.lower()`). |
| **2.3 Morphometrics** | `out_transects` | Optional (blank = in-place) | Leaving blank appends all 29 morphometric/kinematic fields directly onto the input transect layer. |
| **3.1 Forecaster** | `forecast_horizons`, `model_family` | `2026;2030;2035;2040;2050`, `HistGBR` | `HistGBR` captures nonlinear Hickin–Nanson $R_c/W$ thresholds; `Kinematic Kalman Filter (KF)` tracks linear inertia with analytical uncertainty propagation. |
| **3.1 Forecaster** | `show_advanced_options`, `strict_causal_features`, `min_width_m` | `False`, `False`, `100.0 m` | Under `show_advanced_options = True`, `strict_causal_features = True` prevents look-ahead leakage in hindcasts and `min_width_m` adjusts the width floor for narrow or mega-rivers. |

---

## 5. ArcPy Scripting Examples

```python
import arcpy

arcpy.ImportToolbox(r"C:\path\to\RiverAnalysisTools.pyt")
gdb = r"C:\data\SampleRiver.gdb"

# Part 2 — Tool 2.1: Historical Bank Change Analysis from extracted banklines
arcpy.RiverAnalysisTools.RiverBankChangeAnalysis(
    in_left_bank=r"sample_data\left_bank.shp",
    in_right_bank=r"sample_data\right_bank.shp",
    date_field="Year",
    transect_spacing="100 Meters",
    out_baseline=f"{gdb}\\baseline",
    out_transects=f"{gdb}\\river_change_statistics",
    out_intersects=f"{gdb}\\intersects",
)

# Part 2 — Tools 2.3 & 2.4 -> Part 3 — Tools 3.1 & 3.2
arcpy.RiverAnalysisTools.BanklineMorphometricsCalculator(
    in_transects=f"{gdb}\\river_change_statistics",
    in_intersects=f"{gdb}\\intersects",
    in_baseline=f"{gdb}\\baseline",
    date_field="Year",
    out_transects=f"{gdb}\\river_transects_morphometrics",
)
arcpy.RiverAnalysisTools.ChannelDynamicsCalculator(
    in_transects=f"{gdb}\\river_transects_morphometrics",
    period_mode="All Available NBM Periods (from layer)",
)
arcpy.RiverAnalysisTools.RiverMigrationForecaster(
    in_transects=f"{gdb}\\river_transects_morphometrics",
    in_intersects=f"{gdb}\\intersects",
    in_baseline=f"{gdb}\\baseline",
    date_field="Year",
    forecast_horizons="2026;2030;2035;2040;2050",
    model_family="Gradient Boosting (HistGBR)",
    out_forecast_banklines=f"{gdb}\\Forecast_Banklines",
    out_hazard_corridor=f"{gdb}\\Forecast_Hazard_Corridor",
)
arcpy.RiverAnalysisTools.RiverSummaryStatistics(
    in_transects=f"{gdb}\\river_transects_morphometrics",
    out_tables_gdb=gdb,
    out_csv_folder=r"C:\data\summary_csv",
)
```

---

## 6. Headless CLI Usage (`scripts/run_toolbox_cli.py`)

Any of the 7 tools can be validated or executed from the command line using either readable names (`extract`, `bank-change`, ...) or Part/Tool numbers (`1.1`, `2.1`..`3.2`). When any initially disabled advanced CLI flag (excluding `imagery_source` and `period_combinations`) is supplied, `run_toolbox_cli.py` automatically sets `show_advanced_options = True` so progressive-disclosure gating never blocks explicit CLI overrides:

```powershell
# List all 7 tools across Part 1, Part 2, and Part 3
python scripts/run_toolbox_cli.py --list-tools

# Validate Tool 1.1 parameters without running (dry-run)
python scripts/run_toolbox_cli.py extract --validate-only `
  --river-config-yaml rivers/ganga/config.yaml `
  --extraction-mode "Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)" `
  --start-year 2022 --end-year 2022

# Run Part 2 & Part 3 tools headlessly using river_analysis / utils_arcpy_shim
python scripts/run_toolbox_cli.py bank-change --use-headless `
  --in-left-bank sample_data/left_bank.shp `
  --in-right-bank sample_data/right_bank.shp `
  --date-field Year --transect-spacing "100 Meters" `
  --out-baseline outputs/sample.gdb/baseline `
  --out-transects outputs/sample.gdb/transects `
  --out-intersects outputs/sample.gdb/intersects

python scripts/run_toolbox_cli.py morphometrics --use-headless `
  --in-transects outputs/sample.gdb/transects `
  --in-intersects outputs/sample.gdb/intersects `
  --in-baseline outputs/sample.gdb/baseline `
  --date-field Year

python scripts/run_toolbox_cli.py forecast --use-headless `
  --in-transects outputs/sample.gdb/transects `
  --in-intersects outputs/sample.gdb/intersects `
  --in-baseline outputs/sample.gdb/baseline `
  --date-field Year --forecast-horizons "2026;2030;2040;2050" `
  --out-forecast-banklines outputs/sample.gdb/forecast_banklines
```

---

## 7. Troubleshooting & Validation Checks

- **Geographic Coordinate System Error:** Tools `1.1`, `2.1`, `2.2`, `2.3`, `3.1`, and `3.2` require a **Projected Coordinate System (PCS)** (metric units such as UTM) on input polylines/transects. Reproject geographic (`EPSG:4326`) layers before running.
- **Missing Credentials Error in Tool `1.1`:** If using `Direct Download (Copernicus CDSE + USGS M2M)`, verify explicit toolbox parameters, `credentials_json_file`, or environment variables (`CDSE_CLIENT_ID`, `USGS_USERNAME`) are populated—or switch to `Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)`.
- **Automated Verification Without ArcGIS License:** Run `pytest -v tests/test_toolbox_metadata_and_validation.py` to verify all 7 `.pyt` tool definitions, 100% XML parameter correspondence across all 8 `.pyt.xml` files, `GPStringHidden` secret masking, `show_advanced_options` / nested DEM / `period_combinations` gating parity, and `updateParameters`/`updateMessages` validation rules.
