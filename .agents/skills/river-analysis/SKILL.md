---
name: river-analysis
description: Run or troubleshoot the River Analysis suite via the `river-analysis` CLI, `river_analysis` Python library, or `toolbox/RiverAnalysisTools.pyt` ArcGIS Pro toolbox. Use for satellite river bankline/centerline/polygon extraction (Cloud STAC Sentinel-2/Landsat, M2M, local tiles), bankline change analysis, custom periods, planform morphometrics, fluvial regime dynamics, ML/KF migration forecasting, summary tables/insight plots, or environment/credential diagnostics.
---

# River Analysis Skill

Canonical workflow for the zero-ArcPy `river_analysis` library, `river-analysis` CLI, and `toolbox/RiverAnalysisTools.pyt` ArcGIS Pro toolbox.

## Pre-Flight

Verify the runtime before running extraction or analysis:

```bash
river-analysis doctor
river-analysis doctor --check-network   # when using Cloud STAC (nogee_stac)
```

Exit code `0` (`Overall status: PASS`) confirms Python, GDAL/OGR drivers (`GPKG`, `OpenFileGDB`, `ESRI Shapefile`, `GeoJSON`), required packages, writable temp storage, and (with `--check-network`) STAC reachability. If `doctor` fails or a run errors, read [`references/troubleshooting.md`](references/troubleshooting.md).

## End-to-End Workflow

Execute parts in order; each part produces the layers consumed by the next.

1. **Part 1 — Extract (`river-analysis extract` / `extract_banklines` / Tool 1.1)**
   - Input: guide polyline (`--guide`) or declarative river config (`--config`), plus year range (`--start-year`, `--end-year`).
   - Output container (`.gpkg` or `.gdb`) with 4 layers: `Annual_River_Polygons` (seasonal median-composite wetted polygon with small bars filled and large islands kept), `Annual_Left_Banks`, `Annual_Right_Banks`, `Annual_Centerlines` (with `Date` recording the median scene acquisition date or effective season-window midpoint fallback).
   - Done when: all target years appear in the JSON summary (`years`) and all 4 output layers exist with non-empty geometry.
   - Read [`references/extraction.md`](references/extraction.md) for Cloud STAC sources, native River Config options vs YAML, raster storage modes, DEM barrier, and mega-corridor chunking.

2. **Part 2 — Historical Change, Morphometrics, Dynamics & Planform Budgets (Tools 2.1–2.5)**
   - Run in sequence:
     1. `river-analysis change` (`analyze_bank_change`) -> creates `transects`, `baseline`, `intersects` with migration rates (`NBM`, `EPR`, `LRR`, `WLR`, `TheilSen`, `SCE`, HAC SE), `min_dates` screening, local `Scale_Correction_k`, and widths.
     2. `river-analysis custom-period` (`calculate_custom_period_change`) -> appends pairwise or explicit period `NBM`/`EPR`/`EPR_unc`/`LoD` fields (with `lod_multiplier`; pre-validates Shapefile ~250 / GPKG ~1,950 field limits).
     3. `river-analysis morphometrics` (`compute_morphometrics`) -> appends planform morphodynamic/kinematic fields + `Normal_Wetted_Width_m`, `Accel_Speed_m_yr2`, `Cross_Bank_Flag`, and `Reach_Planform_Hint`.
     4. `river-analysis dynamics` (`classify_channel_dynamics`) -> appends honest fluvial regime, stability hazard, and planform mechanism classifications with physical LoD propagation.
     5. `river-analysis planform-budget` (`analyze_planform_budget`) -> optional polygon-first planform budget (envelope/wetted/island area, effective width, braiding intensity, erosion/accretion/reworked polygons, turnover rate with `lod_m` sliver filter).
   - Done when: enriched `transects` layer contains bank migration rates, `NBM_*` period fields, morphometric fields, and `Fluvial_Regime_*` / `Stability_Hazard_*` / `Planform_Mech_*` columns (and optional Tool 2.5 budget table/change polygons).
   - Read [`references/analysis.md`](references/analysis.md) for flags, period modes, width-normalized parameterization, and the 29-field schema.

3. **Part 3 — Forecasting & Reporting (Tools 3.1–3.2)**
   - Run `river-analysis forecast` (`forecast_migration`) on `transects` + `intersects` (+ optional `baseline`) to benchmark 8 base models (incl. `Zero-Change Persistence`, `Velocity Extrapolation (1-Step)`, `CMZ Historical Envelope (HMZ)`) + 2 optional extended models (`Conformal Quantile (CQR)`, `EKF-Hybrid (KF + HistGBR)`) using blocked spatio-temporal and multi-step rolling-origin CV, projecting future banklines, centerlines, polygons, indicative 68%/95% Prediction Interval (PI) corridors, `Multi_Horizon_CV_Metrics`, and `forecast_diagnostics.json`.
   - Run `river-analysis summarize` (`generate_summary_statistics` + `generate_insight_plots`) on the enriched `transects` (auto-discovers `forecast_diagnostics.json` or pass `--forecast-diagnostics`) to write summary tables (CSV and/or `.gpkg`/`.gdb`) and 8 300-DPI PNG insight plots.
   - Done when: forecast vectors/metrics and summary tables + PNG plots are written and non-empty.
   - Read [`references/forecasting.md`](references/forecasting.md) for model families, horizons, causal/CQR options, predictability limits, and exact table/figure filenames.

## Python Orchestration Shortcut

For scripted end-to-end runs, use `RiverPipeline` (zero ArcPy):

```python
from river_analysis import RiverPipeline

pipe = RiverPipeline("outputs/my_river", output_format="gpkg")
ext = pipe.extract(guide_polyline="guide.geojson", start_year=2018, end_year=2024)
chg = pipe.analyze_change(ext.left_bank_path, ext.right_bank_path, transect_spacing=100.0)
pipe.custom_period_change(chg.transects_path, chg.intersects_path, chg.baseline_path)
pipe.morphometrics(chg.transects_path, chg.intersects_path, chg.baseline_path)
pipe.dynamics(chg.transects_path)
fc = pipe.forecast(chg.transects_path, chg.intersects_path, chg.baseline_path)
pipe.summarize(chg.transects_path, forecast_result=fc)
```

## Cross-Cutting Conventions

- **Vector & table compatibility:** `river_analysis.io` reads/writes `.gpkg` (`data.gpkg/layer`, `data.gpkg|layername=layer`, and ArcGIS Pro `main.layer`), `.gdb/layer`, `.sqlite`/`.spatialite`, `.shp` (and zipped `.zip`/`.shp.zip`), `.geojson`, `.fgb`, `.kml`/`.kmz`, `.parquet`, `.gml`, `.gpx`, plus `.csv`/`.tsv`/`.json`/`.xlsx`/`.parquet` tables, and automatically strips `Z`/`M` coordinates to 2D on read.
- **Automatic UTM CRS:** `EPSG:3857` (Web Mercator) and geographic (`EPSG:4326` / lat-lon) inputs are automatically reprojected to local metric UTM via `DynamicUTMTransformer` so distances and migration rates are geodetically accurate.
- **Global CLI logging:** Pass `--log-level DEBUG --log-file run.log` before the subcommand (`river-analysis --log-level DEBUG extract ...`).

## Disclosed References

Load only the reference matching your current branch:

- **Extraction (`extract`, Tool 1.1, STAC, River Config, storage/tiling):** [`references/extraction.md`](references/extraction.md)
- **Historical Analysis (`change`, `custom-period`, `morphometrics`, `dynamics`, `planform-budget`, Tools 2.1–2.5):** [`references/analysis.md`](references/analysis.md)
- **Forecasting & Reporting (`forecast`, `summarize`, Tools 3.1–3.2):** [`references/forecasting.md`](references/forecasting.md)
- **Diagnostics & Fixes (`doctor`, `check-credentials`, credentials, GeoPackage `main.`, memory/tiling, `GpMessages/`):** [`references/troubleshooting.md`](references/troubleshooting.md)
- **Google Drive Results Packs (install from Downloads, relink ArcGIS Pro `.aprx`, package results):** [`references/data-packs.md`](references/data-packs.md)
