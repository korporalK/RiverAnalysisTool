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

### Progressive-Disclosure UI/UX, Outputs & Version 1 (Beta) Parameter Reference
- **Clean Default Dialog (`show_advanced_options`):** Tools `1.1`, `2.1`, `2.2`, `2.3`, `2.4`, and `3.1` each expose `show_advanced_options` (`GPBoolean`, default `False`, category `Advanced Options`). By default, algorithmic multipliers, metric CRS/DEM overrides, conformal calibration, and credential overrides remain disabled (`enabled = False`) so default dialogs show only essential inputs and outputs. Checking `show_advanced_options = True` unlocks all Version 1 controls cleanly.
- **Nested DEM & HAND Terrain Gating (Tool `1.1`, `39` total params):** `use_dem_barrier` defaults to **`False`** (alluvial floodplains). Under `show_advanced_options = True`, Tool `1.1` exposes `trim_km` (`1.0`), `metric_crs_mode` (`"dynamic_utm"` default, plus `"central_utm"`, `"corridor_tmerc"`, `"corridor_omerc"`, `"corridor_albers"`, `"epsg:3857"`), `voronoi_step_m` (`None` auto-scale), `snap_search_dist_m` (`None` auto-scale, uncapped exterior snap), `water_index_method` (`"Ensemble Consensus (MNDWI + AWEI + NDWI)"` vs `"MNDWI (Otsu)"`), `hls_harmonize` (`True`), `min_corridor_missing_pct` (`0.5%`), `kernel_radius` (`None` sensor-scaled), and nested `show_advanced_options and use_dem_barrier` gating for `dem_path`, `barrier_relief_m` (`30.0 m`), and **`relief_mode`** (`"hand"` flow-conditioned HAND default vs `"euclidean"`).
- **Diagnostic Layer Label (`save_monthly`):** Tool `1.1` displays `save_monthly` in the ArcGIS Pro GUI as **`"Save Intermediate 9-Step Diagnostic Layers"`** while preserving the underlying Python parameter name `save_monthly` for backward compatibility.
- **Scale-Free Part 2 Controls (Tools `2.1`–`2.4`, `15 / 9 / 12 / 7` params):**
  - **Tool `2.1` (`15` params):** `transect_spacing` accepts numeric distances or `'auto'`; `show_advanced_options` unlocks `offset_w_mult` (`1.35`), `baseline_smooth_w_mult` (`4.0`), `length_w_p95_mult` (`1.45`), `transect_smooth_w_mult` (`15.0`), `default_uncy_m` (`10.0`), `auto_orient_banks` (`True`), and `multi_hit_policy` (`"continuity"`).
  - **Tool `2.2` (`9` params):** `period_combinations` is dynamically gated (`"custom" in period_mode.lower()`); `show_advanced_options` unlocks `multi_hit_policy` (`"continuity"`) and `default_uncy_m` (`10.0`).
  - **Tool `2.3` (`12` params):** `show_advanced_options` unlocks width-normalized arc-length window parameters: `curvature_smooth_window_w` (`1.0`), `sinuosity_window_w` (`10.0`), `spatial_var_window_w` (`5.0`), `neck_min_arc_w` (`4.0`), `multi_hit_policy` (`"continuity"`), and `default_uncy_m` (`10.0`).
  - **Tool `2.4` (`7` params):** `period_combinations` is dynamically gated on `period_mode`; `show_advanced_options` unlocks optional `in_intersects` (for physical `LoD = hypot(uncy_1, uncy_2)`), `date_field` (`"DSAS_date"`), and JSON-validated `dynamics_config`.
- **Causal, Log-Width & Conformal Forecasting Controls (Tool `3.1`, `22` params):** Under `show_advanced_options = True`, Tool `3.1` exposes **`strict_causal_features`** (`GPBoolean`, default **`True`** to prevent look-ahead leakage), **`min_width_m`** (`GPDouble`, default `None` / `0` = auto-scale via **`min_width_ratio = 0.1`** of P5 width), **`uncertainty_method`** (`"Conformal Quantile (CQR)"` default, `"EKF Hybrid"`, `"Kalman / Empirical"`), **`spatial_cv_folds`** (`5`), **`spatial_buffer_transects`** (`5`), **`include_extended_models`** (`False`), **`sample_weight_mode`** (`"inverse_dt_overlap"`), and **`use_log_width`** (`True`). Tool `3.2` (`4` params) passes `transects_df` safely into `generate_insight_plots()` for genuine Hickin–Nanson diagnostics.
- **Outputs:** In addition to `out_left_bank` (`Annual_Left_Banks`) and `out_right_bank` (`Annual_Right_Banks`), Tool `1.1` exposes optional **`out_polygon`** (`Annual_River_Polygons`, preserving Step 3 large islands) and **`out_centerline`** (`Annual_Centerlines`) parameters across all `108` XML-synchronized parameters (`8` `.pyt.xml` files).

---

## 4. Parameter Tuning Guide & Sensitivity Reference

| Tool | Key Parameters | Recommended Range / Default | Effect of Increasing / Decreasing |
| :--- | :--- | :--- | :--- |
| **1.1 Extractor** | `in_guide_polyline` + `buffer_km` (or `river_config_yaml`) | `buffer_km = 10.0 km` | Supplying `in_guide_polyline` + `buffer_km` runs any custom river immediately; optional `river_config_yaml` enables multi-regime overrides along `1,000+ km` corridors. |
| **1.1 Extractor** | `metric_crs_mode`, `kernel_radius`, `voronoi_step_m`, `snap_search_dist_m` | `'dynamic_utm'`, `None`, `None`, `None` | Executes Steps 1–9 in continuous UTM (`0%` Web Mercator bias) and auto-scales morphological opening (`1 px` at 30 m, `2 px` at 10 m), Voronoi spacing, and exterior wet-edge snapping. |
| **1.1 Extractor** | `water_offset`, `water_index_method`, `hls_harmonize`, `min_corridor_missing_pct`, `trim_km` | `0.0`, `'Ensemble Consensus...'`, `True`, `0.5%`, `1.0 km` | Positive `water_offset` rejects wet sandbars; `Ensemble Consensus` invokes `AWEIsh`/`NDWI` shadow checks; `hls_harmonize` aligns Landsat infill to S2; `trim_km` trims terminal AOI caps. |
| **1.1 Extractor** | `use_dem_barrier`, `relief_mode`, `barrier_relief_m`, `dem_path` | `False`, `'hand'`, `30.0 m` | Off by default for floodplain rivers; enable `show_advanced_options` + `use_dem_barrier` on gorges/foothills using flow-conditioned HAND (`'hand'`) without pinching active water. |
| **1.1 Extractor** | `save_monthly` (*"Save Intermediate 9-Step Diagnostic Layers"*) | `True` | Exports the intermediate Step 1–9 and `Diff*` diagnostic polygons/polylines alongside the canonical Part 1 outputs. |
| **2.1 Bank Change** | `transect_spacing`, `offset_w_mult`, `baseline_smooth_w_mult`, `multi_hit_policy` | `'100 Meters'` (or `'auto'`), `1.35`, `4.0`, `'continuity'` | Scale-free $\bar{W}$-multipliers replace legacy km floors (supporting 40 m creeks to 15 km mega-braidplains); `'continuity'` resolves omega-bend double hits deterministically. |
| **2.2 / 2.4 Periods** | `period_mode`, `period_combinations`, `in_intersects`, `dynamics_config` | `Custom` (2.2) / `All` (2.4) | `period_combinations` gates automatically on `period_mode`; `in_intersects` supplies physical `DSAS_uncy` for `LoD = hypot(u1, u2)` in Tool `2.4`. |
| **2.3 Morphometrics** | `curvature_smooth_window_w`, `sinuosity_window_w`, `neck_min_arc_w` | `1.0`, `10.0`, `4.0` ($\times \bar{W}$) | Width-normalized arc-length windows replace fixed transect-index counts for scale-invariant spline curvature, advective lags, and neck-cutoff proximity. |
| **3.1 Forecaster** | `forecast_horizons`, `model_family`, `uncertainty_method` | `2026;2030;2035;2040;2050`, `HistGBR`, `'Conformal Quantile (CQR)'` | `CQR` builds calibrated growing anisotropic 68%/95% corridors (`95.01%` empirical coverage on Ghaghra); `EKF Hybrid` and `Kalman / Empirical` remain selectable. |
| **3.1 Forecaster** | `strict_causal_features`, `min_width_m`, `min_width_ratio`, `spatial_cv_folds`, `use_log_width` | `True`, `None` (`0.10 * P05`), `5`, `True` | Prevents future-epoch leakage by default, scales width positivity cleanly on narrow rivers, enforces log-width growth, and runs 5-fold spatially buffered CV. |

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
- **Automated Verification Without ArcGIS License:** Run `pytest -v tests/test_toolbox_metadata_and_validation.py` to verify all 7 `.pyt` tool definitions (`108` parameters across 8 `.pyt.xml` files), `GPStringHidden` secret masking, `show_advanced_options` / nested DEM / `period_combinations` gating parity, and `updateParameters`/`updateMessages` validation rules.
