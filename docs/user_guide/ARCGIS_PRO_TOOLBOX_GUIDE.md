# ArcGIS Pro Toolbox & CLI User Guide (`toolbox/RiverAnalysisTools.pyt`)

**Compatible with:** ArcGIS Pro 3.x+, Python 3.9–3.13, Headless CLI (`scripts/run_toolbox_cli.py`), and the open-source `river_analysis` Python library.

---

## 1. 3-Part / 7-Tool Overview

`RiverAnalysisTools.pyt` organizes all **7 geoprocessing tools** into **3 logical Parts** covering the complete workflow from raw satellite imagery to historical morphometrics and future migration forecasting. Every Python class name (`RiverBodyExtractor`, `RiverBankChangeAnalysis`, `CustomPeriodChangeCalculator`, `BanklineMorphometricsCalculator`, `ChannelDynamicsCalculator`, `RiverMigrationForecaster`, `RiverSummaryStatistics`) is preserved for backward compatibility with existing ArcPy scripts:

| Part (Toolset Folder) | Tool Label | Python Class Name | What It Does |
| :--- | :--- | :--- | :--- |
| **Part 1 - River Bankline & Polygon Extraction** | `1.1 Automated River Bankline, Polygon & Centerline Extractor` | `RiverBodyExtractor` | Takes a guide polyline + target years and streams free Sentinel-2/Landsat imagery (or local/downloaded data) to output annual **River Polygons, Left Banks, Right Banks & Centerlines** |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.1 River Bank Change Analysis` | `RiverBankChangeAnalysis` | Builds an automated smoothed baseline from multi-year Left/Right banks, casts non-crossing orthogonal transects, and computes `NBM`, `EPR`, `LRR`, `WLR`, and annual channel widths |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.2 Custom Period Change Calculator` | `CustomPeriodChangeCalculator` | Computes pairwise, consecutive, baseline-to-recent, and custom flood/barrage sub-period `NBM` & `EPR` change rates |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.3 Bankline Morphometrics & Kinematics` | `BanklineMorphometricsCalculator` | Calculates 29 physical and kinematic metrics per transect: spline curvature, Hickin–Nanson $R_c/W$, velocity, acceleration, upstream momentum lags, and neck cut-off proximity |
| **Part 2 - Historical Change & Morphometric Analysis** | `2.4 Fluvial Regime & Channel Dynamics` | `ChannelDynamicsCalculator` | Classifies each reach into 14 fluvial regimes, 5-tier stability hazard scores, outer-bank attack indices, and process labels using physical Level-of-Detection (`LoD`) |
| **Part 3 - Channel Migration Forecasting & Reporting** | `3.1 River Channel Migration Forecaster` | `RiverMigrationForecaster` | Trains coupled Centerline + Log-Width ML and Kalman-Filter models (`0` bank inversions) to project future banklines, calibrated `CQR` setback corridors, and 3-tier planning risk zones |
| **Part 3 - Channel Migration Forecasting & Reporting** | `3.2 Summary Statistics & Visual Insights` | `RiverSummaryStatistics` | Exports 5 native FileGDB standalone summary tables, CSVs, and 8 publication-ready 300-DPI diagnostic charts |

---

## 2. Quick Start in 5 Minutes (For New Users)

You do **not** need API keys, a YAML config file, or any `Advanced Options` checkboxes to get started:

1. **Pre-Flight Check (Terminal):** Verify Python dependencies, GDAL drivers, and write permissions in 2 seconds:
   ```powershell
   .\.venv\Scripts\python.exe -m river_analysis doctor
   # Optional: also verify live internet connectivity to Sentinel-2/Landsat STAC APIs
   .\.venv\Scripts\python.exe -m river_analysis doctor --check-network
   ```
2. **ArcGIS Pro Environment Setup:**
   - If you keep ArcGIS Pro on its default `arcgispro-py3` Python environment, [`toolbox/RiverAnalysisTools.pyt`](../../toolbox/RiverAnalysisTools.pyt) automatically detects and appends a matching-ABI local `.venv\Lib\site-packages` (keeping ArcGIS Pro's native `arcpy`, `osgeo`, and `numpy` intact).
   - Alternatively, create a dedicated cloned ArcGIS Pro conda environment once using:
     ```powershell
     & "C:\Program Files\ArcGIS\Pro\bin\Python\Scripts\propy.bat" scripts\setup_environment.py
     ```
3. **Add the Toolbox to ArcGIS Pro:**
   - Open **ArcGIS Pro** (3.x or later).
   - In the **Catalog** pane, right-click **Toolboxes** → **Add Toolbox** and select [`toolbox/RiverAnalysisTools.pyt`](../../toolbox/RiverAnalysisTools.pyt).
   - Expand **Part 1**, **Part 2**, and **Part 3** under `RiverAnalysisTools.pyt`. Every parameter displays plain-English GUI tooltips and examples synchronized from the companion `toolbox/RiverAnalysisTools.*.pyt.xml` files.
4. **Recommended Execution Order (Minimum Required Fields Only):**
   - **Step 1 (`1.1 Extractor`):** Supply your guide centerline polyline + Start/End Year (e.g., `2018`–`2020`). Leave `Extraction Mode` on **`Cloud STAC (Sentinel-2 & Landsat)`**. Specify an `Output Geodatabase` (`.gdb` or `.gpkg`) — or leave it blank to save automatically into your active ArcGIS `workspace` / `scratchGDB` / `outputs/river_banklines.gpkg`.
   - **Step 2 (`2.1 Bank Change`):** Feed `Annual_Left_Banks`, `Annual_Right_Banks`, choose `Date`, and set `Transect Spacing` (e.g., `100 Meters` or `auto`).
   - **Step 3 (`2.2` / `2.3` / `2.4`):** Optionally run `2.2` for custom flood/barrage windows, then `2.3 Morphometrics` and `2.4 Channel Dynamics` on the transects generated by `2.1`.
   - **Step 4 (`3.1 Forecaster` & `3.2 Summary Statistics`):** Forecast future migration horizons (e.g., `2026;2030;2035`) and export summary tables + 300-DPI charts.
5. **Logs:** Every tool run streams live progress to **ArcGIS Pro Messages** and saves a timestamped debug trace in `GpMessages/<ToolName>_<YYYYMMDD_HHMMSS>_<pid>.log`.

---

## 3. Expanded-by-Default GUI Layout (All 7 Tools)

In ArcGIS Pro Python Toolboxes, any parameter assigned to a `category` starts collapsed. To keep dialogs immediately approachable, **all essential parameters across all 7 tools are placed at the top level (`category=None`)** so you see every core input, mode selector, year/date field, and output immediately without clicking open nested accordions.

Only genuinely optional or expert parameter groups start collapsed:

| Tool | Visible Immediately (Top-Level) | Collapsed Optional Sections |
| :--- | :--- | :--- |
| **1.1 Extractor** | Guide Polyline, Corridor Buffer, Extraction Mode, Start/End Year, Sensor Type, Resolution, Output Geodatabase & Output Feature Classes | `River Configuration (Optional)` *(enabled by default)*, `Advanced Options` *(gated by `Show Advanced Options`)*, `API Credentials (Optional)` *(auto-unlocks CDSE/USGS fields when Direct Download is selected)* |
| **2.1 Bank Change** | Left Bank, Right Bank, Date Field, Transect Spacing, Output Baseline / Transects / Intersects | `Advanced Options` *(gated by `Show Advanced Options`)* |
| **2.2 Custom Period** | Input Transects, Input Intersects, Date Field, Period Mode, Period Combinations *(auto-gated)* | `Advanced Options` *(gated by `Show Advanced Options`)* |
| **2.3 Morphometrics** | Input Transects, Input Intersects, Input Baseline, Date Field, Output Transects | `Advanced Options` *(gated by `Show Advanced Options`)* |
| **2.4 Channel Dynamics** | Input Transects, Period Mode, Period Combinations *(auto-gated)* | `Advanced Options` *(gated by `Show Advanced Options`)* |
| **3.1 Forecaster** | Input Transects, Input Intersects, Input Baseline, Date Field, Forecast Horizons, Model Family, Output Banklines / Centerlines / Polygons / Hazard Corridor / Benchmark Table | `Advanced Options` *(gated by `Show Advanced Options`)* |
| **3.2 Summary Statistics** | All 4 parameters (Input Transects, Output GDB, Output CSV Folder, Optional Forecast Benchmark Table) | *(None — all parameters are top-level)* |

---

## 4. How Cloud STAC Works & Satellite Acquisition Modes (Tool 1.1)

Tool `1.1` (`RiverBodyExtractor`) supports **3 satellite acquisition modes** via `extraction_mode`:

1. **`Cloud STAC (Sentinel-2 & Landsat)`** *(Default — Zero Login Required)*
   - **Sentinel-2 L2A (10 m):** Streams free, public Cloud-Optimized GeoTIFFs (COGs) directly over HTTPS from **Element 84 Earth Search** (AWS Open Data). Only the spectral bands and tiles intersecting your river corridor are read—no full-scene zip downloads.
   - **Landsat-8/9 C2 L2 (30 m) Void Infill:** Whenever clouds or missing pixels cover $\ge 2\%$ of the river corridor in Sentinel-2, Tool `1.1` automatically streams free public Landsat Collection 2 Level-2 COGs from **Microsoft Planetary Computer** using anonymous SAS tokens to fill the gaps cleanly.
   - **No account, login, or API token is required.** For very large multi-year runs, you can optionally provide a Microsoft Planetary Computer subscription key (`pc_subscription_key` / `PC_SDK_SUBSCRIPTION_KEY`) to raise Planetary Computer SAS rate limits.
2. **`Direct Download (Copernicus CDSE + USGS M2M)`**
   - Downloads selective spectral bands via Copernicus Data Space Ecosystem (CDSE) and USGS Machine-to-Machine (M2M) APIs into `imagery_source`.
   - Selecting this mode immediately unlocks the CDSE and USGS credential fields under **`API Credentials (Optional)`** (even while `Show Advanced Options` is unchecked).
   - Requires **CDSE credentials** (`cdse_client_id` + `cdse_client_secret`, or `cdse_username` + `cdse_password`) for Sentinel-2, and **USGS M2M credentials** (`usgs_username` + `usgs_app_token`) for Landsat.
3. **`Local Imagery Folder`**
   - Runs completely offline against pre-downloaded Sentinel-2/Landsat GeoTIFFs in `imagery_source` with all cloud credential fields disabled.

*(Backward compatibility: legacy mode strings such as `"Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)"` and `"Local Pre-Downloaded Imagery Folder"` continue to be accepted automatically in scripts and CLI commands.)*

### Secure Credential Configuration (Precedence Order)

When using **Direct Download** or an optional Planetary Computer key, credentials are resolved in strict precedence order:
1. **Explicit Toolbox Parameters** (under **`API Credentials (Optional)`**): All secret tokens (`cdse_client_secret`, `cdse_password`, `usgs_app_token`, `pc_subscription_key`) use ArcGIS Pro `GPStringHidden` so they are masked in the GUI and Geoprocessing History.
2. **External Credentials JSON File (`credentials_json_file`)**: Copy `scripts/api_credentials.json.example` to a **private directory outside the repository** (e.g., `~/.config/river_analysis/api_credentials.json`), fill in your credentials, and point `credentials_json_file` (or `RIVER_ANALYSIS_CREDS` environment variable) to it.
3. **Environment Variables**:
   - `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`
   - `USGS_USERNAME`, `USGS_APP_TOKEN` (or `USGS_APPLICATION_TOKEN`)
   - `PC_SDK_SUBSCRIPTION_KEY` (or `PC_SUBSCRIPTION_KEY`)

> [!CAUTION]
> **Never commit `api_credentials.json` or paste raw API secrets into scripts or git-tracked files.** Tool `1.1` automatically redacts all secrets (`***REDACTED***`) in log messages.

---

## 5. River Configuration: Native GUI / CLI / Python vs. Optional YAML

You **do not need to create a YAML file** to customize how a river is extracted. All core river configuration settings are available natively in ArcGIS Pro (under Tool `1.1` → **`River Configuration (Optional)`**, enabled by default), in the CLI (`river-analysis extract`), and in the Python library (`extract_banklines()`).

| Setting | ArcGIS Pro Tool `1.1` Param | CLI Flag (`river-analysis extract`) | Python `extract_banklines()` Kwarg | Default | Purpose |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Season Start** | `season_start` | `--season-start` | `season_start` | `"10-15"` | Start of low-flow acquisition window (`MM-DD`) |
| **Season End** | `season_end` | `--season-end` | `season_end` | `"11-30"` | End of low-flow acquisition window (`MM-DD`) |
| **Max Cloud Cover (%)** | `max_cloud_cover_pct` | `--max-cloud-cover-pct` | `max_cloud_cover_pct` | `60.0` | Maximum scene cloud cover percentage (`0`–`100`) |
| **Otsu Rail Min** | `otsu_rail_min` | `--otsu-rail-min` | `otsu_rail_min` | `-0.08` | Lower MNDWI clamp for adaptive Otsu water thresholding (`-1.0` to `1.0`) |
| **Otsu Rail Max** | `otsu_rail_max` | `--otsu-rail-max` | `otsu_rail_max` | `0.15` | Upper MNDWI clamp for adaptive Otsu water thresholding (`> otsu_rail_min`) |
| **Exclusion Polygons** | `exclusion_polygons` (`GPFeatureLayer` Polygon) | `--exclusion-polygons` | `exclusion_polygons` | `None` | Polygon layer (`.geojson`, `.shp`, `.gpkg/layer`, `.gdb/layer`) of lakes, reservoirs, or oxbows to mask out |
| **Min Channel Clearance (m)** | `min_channel_clearance_m` | `--min-channel-clearance-m` | `min_channel_clearance_m` | `30.0` | Minimum bank-to-bank separation enforced during polygon/bankline cleanup (`>= 0`) |
| **Multi-Reach Regimes** | *(via YAML)* | *(via `--river-config` YAML)* | `geomorphic_regimes` | `None` | Optional reach-specific overrides along 1,000+ km continental corridors |
| **Input YAML (Optional)** | `river_config_yaml` | `--river-config` | `river_config` | `None` | Load a saved YAML config; any inline field above overrides the YAML value |
| **Export YAML (Optional)** | `export_config_yaml` (`DEFile` Output) | `--export-config-yaml` | `export_config_yaml` | `None` | Save the resolved configuration to a reusable `.yaml` file for future runs or sharing |

---

## 6. ArcGIS Pro Environments Support

ArcGIS Pro automatically displays the standard **Environments** tab on every Python Toolbox (`.pyt`) tool; neither ArcPy nor `.pyt.xml` metadata can hide or filter entries on that tab. Instead, RiverAnalysisTools explicitly honors the environments that apply to vector/parallel geoprocessing and documents the ones it ignores:

| Environment | Status | Tools | Behavior |
| :--- | :---: | :--- | :--- |
| **`workspace`** | **Honored** | All 7 tools (`1.1`–`3.2`) | Used as the default output geodatabase/folder when output paths are left blank or relative. |
| **`scratchGDB`** | **Honored** | All 7 tools (`1.1`–`3.2`) | Fallback geodatabase when `workspace` is unset or read-only. |
| **`overwriteOutput`** | **Honored** | `1.1`, `2.1`, `2.3` *(when writing new output)*, `3.1`, `3.2` | Prevents accidental overwrite when `False`; allows clean replacement when `True`. |
| **`parallelProcessingFactor`** | **Honored** | `1.1` | Controls tile worker count when Tool `1.1`'s `CPU Cores` (`parallel_cores`) parameter is left at `-1`. |
| **`outputCoordinateSystem`** | **Honored** | `1.1`, `2.1`, `2.3` *(when writing new output)*, `3.1` | Internal geometry runs in a metric projected CRS (`dynamic_utm` / UTM) for zero distortion, then final vector outputs are reprojected to `outputCoordinateSystem` if set. |
| **`extent`, `mask`, `cellSize`, `snapRaster`, raster storage** | **Ignored** | All 7 tools | Corridor extent and native 10 m (Sentinel-2) / 30 m (Landsat) sensor resolutions are determined automatically from your guide polyline and river configuration. |

---

## 7. Advanced Options & Parameter Tuning Reference

Checking **`Show Advanced Options`** (`show_advanced_options = True`) in Tools `1.1`–`3.1` unlocks algorithmic controls while keeping default dialogs clean:

- **Tool `1.1` (Nested DEM & Water Controls):** `use_dem_barrier` defaults to `False` (ideal for alluvial floodplains). Under `Show Advanced Options`, Tool `1.1` exposes `trim_km` (`1.0`), `metric_crs_mode` (`"dynamic_utm"` default, plus `"central_utm"`, `"corridor_tmerc"`, `"corridor_omerc"`, `"corridor_albers"`, `"epsg:3857"`), `voronoi_step_m` (`None` auto-scale), `snap_search_dist_m` (`None` auto-scale), `water_index_method` (`"Ensemble Consensus (MNDWI + AWEI + NDWI)"` vs `"MNDWI (Otsu)"`), `hls_harmonize` (`True`), `min_corridor_missing_pct` (`0.5%`), `kernel_radius` (`None` sensor-scaled), and—when `use_dem_barrier` is also enabled—`dem_path`, `barrier_relief_m` (`30.0 m`), and `relief_mode` (`"hand"` flow-conditioned HAND default vs `"euclidean"`).
- **Diagnostic Layers (`save_monthly`):** Displayed in the GUI as **`"Save Intermediate 9-Step Diagnostic Layers"`** while preserving the Python parameter name `save_monthly`.
- **Part 2 Scale-Free Controls (Tools `2.1`–`2.4`):** Width-normalized multipliers (`offset_w_mult`, `baseline_smooth_w_mult`, `length_w_p95_mult`, `transect_smooth_w_mult`, `curvature_smooth_window_w`, `sinuosity_window_w`, `spatial_var_window_w`, `neck_min_arc_w`), `multi_hit_policy` (`"continuity"`), `default_uncy_m` (`10.0`), and optional `in_intersects` / `dynamics_config` in Tool `2.4`.
- **Part 3 Causal & Conformal Controls (Tool `3.1`):** `strict_causal_features` (`True`), `min_width_m` (`None` = auto `0.1 × P5` width), `uncertainty_method` (`"Conformal Quantile (CQR)"` default, `"EKF Hybrid"`, `"Kalman / Empirical"`), `spatial_cv_folds` (`5`), `spatial_buffer_transects` (`5`), `include_extended_models` (`False`), `sample_weight_mode` (`"inverse_dt_overlap"`), and `use_log_width` (`True`).

| Tool | Key Parameters | Recommended Range / Default | Effect of Adjusting |
| :--- | :--- | :--- | :--- |
| **1.1 Extractor** | `in_guide_polyline` + `buffer_km` (or `river_config_yaml`) | `buffer_km = 10.0 km` | Supplying `in_guide_polyline` + `buffer_km` runs any custom river immediately; optional `river_config_yaml` enables multi-regime overrides along `1,000+ km` corridors. |
| **1.1 Extractor** | `season_start`, `season_end`, `max_cloud_cover_pct` | `"10-15"`, `"11-30"`, `60.0%` | Narrow the window to target a river's driest post-monsoon/low-flow season; raise `max_cloud_cover_pct` in persistently cloudy tropical basins. |
| **1.1 Extractor** | `water_offset`, `otsu_rail_min`, `otsu_rail_max`, `water_index_method` | `0.0`, `-0.08`, `0.15`, `'Ensemble Consensus...'` | Positive `water_offset` or higher `otsu_rail_min` rejects wet sandbars; `Ensemble Consensus` adds `AWEIsh`/`NDWI` shadow checks. |
| **1.1 Extractor** | `use_dem_barrier`, `relief_mode`, `barrier_relief_m`, `dem_path` | `False`, `'hand'`, `30.0 m` | Off by default for floodplain rivers; enable on gorges/foothills using flow-conditioned HAND (`'hand'`) without pinching active water. |
| **1.1 Extractor** | `save_monthly` (*"Save Intermediate 9-Step Diagnostic Layers"*) | `True` | Exports intermediate Step 1–9 diagnostic layers alongside `Annual_River_Polygons`, `Annual_Left_Banks`, `Annual_Right_Banks`, and `Annual_Centerlines`. |
| **2.1 Bank Change** | `transect_spacing`, `offset_w_mult`, `baseline_smooth_w_mult`, `multi_hit_policy` | `'100 Meters'` (or `'auto'`), `1.35`, `4.0`, `'continuity'` | Scale-free width multipliers support 40 m creeks to 15 km mega-braidplains; `'continuity'` resolves tight-bend double hits deterministically. |
| **2.2 / 2.4 Periods** | `period_mode`, `period_combinations`, `in_intersects`, `dynamics_config` | `Custom` (2.2) / `All` (2.4) | `period_combinations` gates automatically on `period_mode`; `in_intersects` supplies physical `Uncy_m` for `LoD = hypot(u1, u2)` in Tool `2.4`. |
| **2.3 Morphometrics** | `curvature_smooth_window_w`, `sinuosity_window_w`, `neck_min_arc_w` | `1.0`, `10.0`, `4.0` ($\times \bar{W}$) | Width-normalized arc-length windows provide scale-invariant spline curvature, advective lags, and neck-cutoff proximity. |
| **3.1 Forecaster** | `forecast_horizons`, `model_family`, `uncertainty_method` | `2026;2030;2035;2040;2050`, `HistGBR`, `'Conformal Quantile (CQR)'` | `CQR` builds calibrated growing anisotropic 68%/95% setback corridors; `EKF Hybrid` and `Kalman / Empirical` remain selectable. |
| **3.1 Forecaster** | `strict_causal_features`, `min_width_m`, `spatial_cv_folds`, `use_log_width` | `True`, `None` (`0.10 × P05`), `5`, `True` | Prevents future-epoch leakage by default, keeps narrow rivers positive, enforces log-width growth, and runs 5-fold spatially buffered CV. |

---

## 8. ArcPy Scripting & Headless CLI Usage

### ArcPy Scripting Example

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

### Headless Toolbox CLI (`scripts/run_toolbox_cli.py`) & Zero-ArcPy CLI (`river-analysis`)

Any of the 7 tools can be validated or executed from the command line using either readable names (`extract`, `bank-change`, ...) or Part/Tool numbers (`1.1`, `2.1`..`3.2`). When an advanced CLI flag is supplied, `run_toolbox_cli.py` automatically enables `show_advanced_options = True`:

```powershell
# List all 7 tools across Part 1, Part 2, and Part 3
python scripts/run_toolbox_cli.py --list-tools

# Validate Tool 1.1 parameters without running (dry-run)
python scripts/run_toolbox_cli.py extract --validate-only `
  --river-config-yaml rivers/ganga/config.yaml `
  --extraction-mode "Cloud STAC (Sentinel-2 & Landsat)" `
  --start-year 2022 --end-year 2022

# Extract using native inline River Config via the zero-ArcPy CLI (no YAML needed)
river-analysis extract `
  --guide-polyline rivers/ganga/guide.shp --start-year 2022 --end-year 2022 `
  --season-start 11-01 --season-end 12-15 --max-cloud-cover-pct 45 `
  --export-config-yaml outputs/my_ganga_config.yaml `
  --out-gdb outputs/ganga_2022.gpkg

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

## 9. Using RiverAnalysisTool with AI Coding Agents

If you work with AI coding agents, this repository includes a built-in progressive-disclosure skill package so your agent already knows the verified CLI commands, Python API, Cloud STAC defaults, and troubleshooting steps:

- **Antigravity & Codex (Canonical Skill):** [`.agents/skills/river-analysis/SKILL.md`](../../.agents/skills/river-analysis/SKILL.md) with modular guides in `.agents/skills/river-analysis/references/` (`extraction.md`, `analysis.md`, `forecasting.md`, `troubleshooting.md`).
- **Codex / General Agents:** [`AGENTS.md`](../../AGENTS.md)
- **Claude Code:** [`CLAUDE.md`](../../CLAUDE.md) and [`.claude/skills/river-analysis/SKILL.md`](../../.claude/skills/river-analysis/SKILL.md)
- **GitHub Copilot:** [`.github/copilot-instructions.md`](../../.github/copilot-instructions.md)

Simply ask your agent to run `river-analysis doctor`, extract banklines for your guide polyline, or run the Part 2–3 analysis and forecasting pipeline on your outputs.

---

## 10. Logging, Debugging & Common Issues

- **Where Debug Logs Are Saved:**
  - **ArcGIS Pro Toolbox:** Every run of Tools `1.1`–`3.2` streams progress to the Geoprocessing Messages pane AND writes a full timestamped log (including resolved paths and tracebacks on failure) under `GpMessages/<ToolName>_<timestamp>_<pid>.log`.
  - **Headless CLI:** Pass `--log-level DEBUG --log-file run_debug.log` before any subcommand (`river-analysis --log-level DEBUG --log-file run.log extract ...`).

| Symptom / Message | Cause | Fix |
| :--- | :--- | :--- |
| `ModuleNotFoundError` / missing dependency in ArcGIS Pro | Running `arcgispro-py3` without `.venv` or cloned conda packages | Ensure a matching-ABI `.venv` exists at the repository root (auto-detected by `RiverAnalysisTools.pyt`) or run `propy.bat scripts/setup_environment.py`, then check `river-analysis doctor`. |
| `Layer 'main.<Name>' not found` on GeoPackage input | ArcGIS Pro catalog paths prepend SQLite schema `main.` to GeoPackage layers | Supported automatically by `river_analysis.io` (`v1.1.0+`); update/pull latest or omit the `main.` prefix in CLI scripts. |
| Permission error when `Output Geodatabase` is left blank | Defaulting to ArcGIS Pro's read-only `bin/` working directory | `RiverBodyExtractor` resolves blank `out_gdb` safely to `arcpy.env.workspace` → `arcpy.env.scratchGDB` → `<repo>/outputs/river_banklines.gpkg`. |
| `must use a Projected Coordinate System` | Input guide polyline / banks / transects are in geographic lat/lon (`EPSG:4326`) | Reproject inputs to a local metric UTM zone before running Tools `2.1`–`3.2`. |
| Missing Credentials in `Direct Download` mode | `CDSE_*` / `USGS_*` secrets not supplied | Supply parameters under `API Credentials (Optional)`, `credentials_json_file`, or env vars — or switch Tool `1.1` to `Cloud STAC (Sentinel-2 & Landsat)`. |

- **Automated Verification Without ArcGIS License:** Run `pytest -v tests/test_toolbox_metadata_and_validation.py tests/test_native_config_and_ux.py tests/test_runtime_and_logging.py` (or `python tests/verify_all_interfaces.py` to test all 3 interfaces end-to-end on a tiny `sample_data/` clip).
