# ArcGIS Pro Toolbox & CLI User Guide (`RiverAnalysisTools.pyt`)

**Compatible with:** ArcGIS Pro 3.x+, Python 3.9–3.13, Headless CLI (`scripts/run_toolbox_cli.py`), and the open-source `river_analysis` Python library.

---

## 1. Toolbox Architecture & Toolset Organization

`RiverAnalysisTools.pyt` organizes all **8 geoprocessing tools** into **3 logical categories** while preserving every legacy Python class name (`RiverBodyExtractor`, `RiverBankChangeAnalysis`, `CustomPeriodChangeCalculator`, `BanklineMorphometricsCalculator`, `ChannelDynamicsCalculator`, `RiverMigrationForecaster`, `RiverSummaryStatistics`) for 100% backward compatibility with existing ArcPy scripts and ModelBuilder models:

| Category | Tool Label | Python Class Name | Primary Role |
| :--- | :--- | :--- | :--- |
| **1. Data Acquisition & Bankline Extraction** | `0a. Build River Static Reference Datum` | `RiverStaticDatumBuilder` | WorldCover Dijkstra centerline, GLO-30 DEM slope verification, 500 m stations, tile plan |
| **1. Data Acquisition & Bankline Extraction** | `0b. Automated River Bankline Extractor (9-Step Engine)` | `RiverBodyExtractor` | Zero-GEE STAC / Direct CDSE+USGS / GEE / Local 9-step outer banklines & 24-layer GDB |
| **2. Historical Change & Morphodynamics** | `1. River Bank Change Analysis` | `RiverBankChangeAnalysis` | Auto-morphometry baseline, non-crossing transects, NBM, EPR, LRR, WLR, annual widths |
| **2. Historical Change & Morphodynamics** | `2. Custom Period Change Calculator` | `CustomPeriodChangeCalculator` | Pairwise, consecutive, baseline-to-recent, and custom sub-period NBM & EPR rates |
| **2. Historical Change & Morphodynamics** | `3. Bankline Morphometrics & Kinematics Calculator` | `BanklineMorphometricsCalculator` | 29 physical, curvature, Hickin–Nanson $R_c/W$, velocity, lag & neck-cutoff fields |
| **2. Historical Change & Morphodynamics** | `4. Fluvial Regime & Channel Dynamics Classifier` | `ChannelDynamicsCalculator` | 14 fluvial regimes, 5-tier stability hazard scores, outer-bank attack & process labels |
| **3. Forecasting & Reporting** | `5. River Channel Migration Forecaster` | `RiverMigrationForecaster` | Coupled Centerline + Width ML ensemble (0 inversions), 95% CI corridors, 3-tier zoning |
| **3. Forecasting & Reporting** | `6. River Summary Statistics & Visual Insights Generator` | `RiverSummaryStatistics` | 5 native FileGDB standalone tables, CSV exports, and 8 300 DPI insight charts |

---

## 2. ArcGIS Pro GUI Setup

1. Open **ArcGIS Pro** (3.x or later).
2. In the **Catalog** pane, right-click **Toolboxes** → **Add Toolbox** and select [`RiverAnalysisTools.pyt`](../../RiverAnalysisTools.pyt).
3. Ensure your ArcGIS Pro Python environment (or cloned conda environment) has `numpy`, `scipy`, `scikit-learn`, `shapely`, `pyproj`, `pandas`, `pyyaml`, and `matplotlib` installed (see `requirements.txt`).
4. Expand the 3 toolset folders under `RiverAnalysisTools.pyt`. Every tool includes embedded **Help / Tooltips** synchronized from the companion `RiverAnalysisTools.*.pyt.xml` files.

---

## 3. Satellite Acquisition Modes & API Credentials Setup (Tool 0b)

Tool 0b (`RiverBodyExtractor`) supports **4 acquisition modes** selected via `extraction_mode`:

1. **`Zero-GEE Cloud STAC (Recommended - No Token Required)`** *(Default)*
   - Streams **Sentinel-2 L2A (10 m)** COGs from AWS Earth Search STAC, performs automatic **Landsat 8/9 C2 L2 (30 m)** void-infill via Microsoft Planetary Computer STAC when missing pixels $\ge 2\%$, and streams **Copernicus GLO-30 (30 m)** DEMs.
   - **No API keys or tokens are required.** Optionally supply `pc_subscription_key` if you have a Planetary Computer key for higher rate limits.
2. **`Direct Download (Copernicus CDSE + USGS M2M)`**
   - Downloads selective spectral bands via Copernicus Data Space Ecosystem (CDSE) and USGS Machine-to-Machine (M2M) APIs into `imagery_source`.
   - Requires **CDSE credentials** (`cdse_client_id` + `cdse_client_secret`, or `cdse_username` + `cdse_password`) for Sentinel-2, and **USGS M2M credentials** (`usgs_username` + `usgs_app_token`) for Landsat.
3. **`Google Earth Engine (GEE Cloud)`**
   - Runs headless GEE sub-tile export (`scripts/gee_river_exporter.py` / `river_analysis` backend).
   - Requires **`gee_project_id`** (and an authenticated `earthengine authenticate` session).
4. **`Local Pre-Downloaded Imagery Folder`**
   - Runs offline against pre-downloaded `<Year>/<Month>/...` GeoTIFFs in `imagery_source` with all cloud credential fields disabled.

### Secure Credential Configuration (Three Supported Precedence Levels)

Credentials are resolved in strict precedence order:
1. **Explicit Toolbox Parameters** (under **API Credentials & Authentication**): All secret tokens (`cdse_client_secret`, `cdse_password`, `usgs_app_token`, `pc_subscription_key`) use ArcGIS Pro `GPStringHidden` so they are masked in the GUI and Geoprocessing History.
2. **External Credentials JSON File (`credentials_json_file`)**: Copy `scripts/api_credentials.json.example` to a **private directory outside the repository** (e.g., `~/.config/river_analysis/api_credentials.json`), fill in your credentials, and point `credentials_json_file` (or `RIVER_ANALYSIS_CREDS` environment variable) to it.
3. **Environment Variables**:
   - `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`
   - `USGS_USERNAME`, `USGS_APP_TOKEN` (or `USGS_APPLICATION_TOKEN`)
   - `PC_SDK_SUBSCRIPTION_KEY` (or `PC_SUBSCRIPTION_KEY`)
   - `GEE_PROJECT_ID` (or `EARTHENGINE_PROJECT`)

> [!CAUTION]
> **Never commit `api_credentials.json` or paste raw API secrets into scripts or git-tracked files.** Tool 0b automatically redacts all secrets (`***REDACTED***`) in log messages.

### Sensor Support & V2.0 Roadmap Note
- **Active in V1.0:** `Auto (Sentinel-2 >=2016, Landsat <2016)`, `Sentinel-2 L2A (10m)`, and `Landsat 8/9 C2 L2 (30m)`.
- **Scheduled for Version 2.0:** All-weather **Sentinel-1 C-band GRD SAR (10 m)** fusion has been removed from the active V1.0 dropdown to prevent silent no-op selection and is planned for V2.0.

---

## 4. Parameter Tuning Guide & Sensitivity Reference

| Tool | Key Parameters | Recommended Range / Default | Effect of Increasing / Decreasing |
| :--- | :--- | :--- | :--- |
| **0a. Static Datum** | `station_spacing_m` | `500.0 m` (250–1000 m) | Smaller spacing increases transect density and compute time; coarser spacing smooths reach statistics. |
| **0a. Static Datum** | `closing_iterations`, `dry_land_cost`, `belt_cost_scale` | `4`, `150.0`, `2.5` (Yangtze: `1`, `2000.0`, `80.0`) | Lower `closing_iterations` + higher `dry_land_cost` prevents Dijkstra routing from jumping across aquaculture pond levees or oxbows. |
| **0b. Extractor** | `river_config_yaml` vs `in_guide_polyline` + `buffer_km` | `buffer_km = 10.0 km` | Supplying `river_config_yaml` activates per-regime corridor widths, island caps, and negative-control masks; ad-hoc runs use a uniform `buffer_km` corridor. |
| **0b. Extractor** | `water_offset` | `0.0` (`-0.2` to `+0.2`) | Positive values tighten water masks against wet bare sandbars; negative values recover turbid/shallow water threads. |
| **0b. Extractor** | `barrier_relief_m` | `30.0 m` | Lower values enforce tighter bedrock/terrace valley walls; higher values permit wider floodplain inundation. |
| **1. Bank Change** | `transect_spacing` | `100 Meters` (50–500 m) | Finer spacing resolves sharp meander apices; coarser spacing reduces crossing-pruning overhead on long reaches. |
| **3. Morphometrics** | `out_transects` | Optional (blank = in-place) | Leaving blank appends all 29 morphometric/kinematic fields directly onto the input transect layer. |
| **5. Forecaster** | `forecast_horizons`, `model_family` | `2026;2030;2035;2040;2050`, `HistGBR` | `HistGBR` captures nonlinear Hickin–Nanson $R_c/W$ thresholds; `Kinematic Kalman Filter (KF)` tracks linear inertia with analytical uncertainty propagation. |

---

## 5. ArcPy Scripting Examples

```python
import arcpy

arcpy.ImportToolbox(r"C:\path\to\RiverAnalysisTools.pyt")
gdb = r"C:\data\SampleRiver.gdb"

# Step 1: Historical Bank Change Analysis (Tool 1)
arcpy.RiverAnalysisTools.RiverBankChangeAnalysis(
    in_left_bank=r"sample_data\left_bank.shp",
    in_right_bank=r"sample_data\right_bank.shp",
    date_field="Year",
    transect_spacing="100 Meters",
    out_baseline=f"{gdb}\\baseline",
    out_transects=f"{gdb}\\river_change_statistics",
    out_intersects=f"{gdb}\\intersects",
)

# Step 2: Morphometrics (Tool 3), Regimes (Tool 4), Forecast (Tool 5), Summary (Tool 6)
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

Any of the 8 tools can be validated or executed from the command line without an ArcGIS Pro GUI session:

```powershell
# List all 8 tools and subcommands
python scripts/run_toolbox_cli.py --list-tools

# Validate Tool 0b parameters & credentials without running (dry-run)
python scripts/run_toolbox_cli.py extract --validate-only `
  --river-config-yaml rivers/ganga/config.yaml `
  --extraction-mode "Zero-GEE Cloud STAC (Recommended - No Token Required)" `
  --start-year 2022 --end-year 2022

# Run Tool 1 through Tool 6 headlessly using river_analysis / utils_arcpy_shim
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

- **Geographic Coordinate System Error:** Tools 0b, 1, 2, 3, 5, and 6 require a **Projected Coordinate System (PCS)** (metric units such as UTM) on input polylines/transects. Reproject geographic (`EPSG:4326`) layers before running.
- **Missing Credentials Error in Tool 0b:** If using `Direct Download` or `Google Earth Engine`, verify either explicit toolbox fields, `credentials_json_file`, or environment variables (`CDSE_CLIENT_ID`, `USGS_USERNAME`, `GEE_PROJECT_ID`) are populated. Or switch to `Zero-GEE Cloud STAC (Recommended - No Token Required)`.
- **Automated Verification Without ArcGIS License:** Run `pytest -v tests/test_toolbox_metadata_and_validation.py` to verify `.pyt` parameter definitions, 100% XML correspondence across all 8 tools, `GPStringHidden` secret masking, and `updateParameters`/`updateMessages` validation rules.
