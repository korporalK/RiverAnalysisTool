# RiverAnalysisTools & `river_analysis`

[![Platform: ArcGIS Pro 3.x+](https://img.shields.io/badge/Platform-ArcGIS%20Pro%203.x%2B-007AC2.svg)](https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview)
[![Python: 3.9–3.13](https://img.shields.io/badge/Python-3.9%20%E2%80%93%203.13-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Open-Source Library: Zero ArcPy](https://img.shields.io/badge/river__analysis-Zero%20ArcPy%20v1.0.0-2E8B57.svg)](src/river_analysis/)
[![Toolbox: Pure .pyt](https://img.shields.io/badge/Toolbox-100%25%20Pure%20.pyt-green.svg)](RiverAnalysisTools.pyt)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

**RiverAnalysisTool** is a dual-interface geospatial and machine-learning fluvial engineering platform providing **100% mathematical and schema parity** between:
1. **Open-Source Python Library & CLI (`river_analysis` / `river-analysis`)** — completely **zero-ArcPy**, backed by GDAL (`osgeo.ogr`/`osr`), `shapely`, `pyproj`, `scipy`, `pandas`, `scikit-learn`, `matplotlib`, and `click`, outputting GeoPackage (`.gpkg`), OpenFileGDB (`.gdb`), Shapefile, GeoJSON, and CSV.
2. **ArcGIS Pro Python Toolbox (`RiverAnalysisTools.pyt`) & Headless CLI (`scripts/run_toolbox_cli.py`)** — 8 geoprocessing tools organized into 3 categories with synchronized `.pyt.xml` metadata, `GPStringHidden` credential fields, and seamless delegation to `river_analysis` (or `scripts/utils_arcpy_shim.py` when run headlessly).

---

## Core Capabilities

- **Declarative Static Reference Datums (Tool 0a):** Builds WorldCover + Dijkstra thalweg centerlines, Copernicus GLO-30 DEM slope verification, 500 m fixed stations, and overlapping corridor tile schemas (`rivers/<river_id>/config.yaml`).
- **Dual-Track 9-Step Polygon-First Bankline Extraction (Tool 0b):** Supports **Zero-GEE Cloud STAC** (AWS Earth Search Sentinel-2 L2A + Planetary Computer Landsat void-infill + Copernicus GLO-30 DEM), **Direct Download** (Copernicus CDSE + USGS M2M), **Google Earth Engine**, and **Local Imagery**, producing knot-free, non-crossing Left and Right banklines (`is_simple == True`) across continental corridors (`Ganga`, `Brahmaputra–Jamuna`, `Yangtze`, `Ucayali`).
- **DSAS Migration Rates & Non-Crossing Transects (Tools 1–2):** PAEK-smoothed bank baselines, greedy max-degree non-crossing orthogonal transects, `NBM`, `EPR`, `LRR`, `WLR`, annual channel widths, and arbitrary pairwise sub-period rates.
- **29 Morphometrics & 14 Fluvial Regimes (Tools 3–4):** Curvature $\kappa$, Hickin–Nanson $R_c/W$, upstream momentum lags, local sinuosity, meander neck cut-off proximity, velocity/acceleration, 5-tier stability hazard indices, and planform mechanism labels.
- **Coupled Centerline + Width ML Forecasting (Tool 5):** 6-model hindcast benchmarking (`Persistence`, `Ridge`, `Random Forest`, `HistGBR`, `Kinematic Kalman Filter`, `MLP`) predicting Centerline shift $\Delta C$ and Channel Width $W_{\text{pred}} > 0$ (mathematically guaranteeing **zero bankline inversions**), dynamic 95% CI corridors ($\Delta t^{0.22}$ scaling), and 3-tier setback risk zoning.
- **Dynamic Summary Tables & 300 DPI Figures (Tool 6):** Automatically discovers available epochs and period columns (no hardcoded date strings) to emit 5 summary tables (CSV + GPKG/GDB) and 8 publication-ready 300 DPI diagnostic charts.

---

## Repository Layout

```text
RiverAnalysisTool/
├── pyproject.toml                        # Open-source `river-analysis` package & `river-analysis` CLI entry point
├── src/river_analysis/                   # Zero-ArcPy Python library (datum, extraction, change, morphometrics, dynamics, forecasting, reporting, cli, credentials, pipeline)
├── RiverAnalysisTools.pyt                # Master ArcGIS Pro Python Toolbox (Tools 0a, 0b, 1–6 across 3 categories)
├── RiverAnalysisTools*.pyt.xml           # 9 synchronized toolbox & per-tool XML metadata files (85 parameters)
├── scripts/                              # Core pipeline engines, STAC/No-GEE modules, CLI & maintenance scripts
│   ├── run_toolbox_cli.py                # Headless / ArcPy CLI wrapper for all 8 .pyt tools
│   ├── update_toolbox_metadata.py        # Synchronizes all 9 .pyt.xml files directly from getParameterInfo()
│   ├── utils_arcpy_shim.py               # OpenFileGDB + GDAL pure-Python ArcPy compatibility shim
│   ├── nogee_pipeline/                   # Zero-GEE STAC, Otsu hysteresis & 9-step QA stages
│   ├── maintenance/organize_local_assets.ps1  # Safe -DryRun/-Execute root cleanup utility
│   └── api_credentials.json.example      # Credential template (copy outside repo; never commit secrets)
├── rivers/                               # Declarative YAML configs, negative-control masks & 500 m station datums
├── sample_data/                          # Lightweight 4-epoch Yamuna benchmark shapefiles (EPSG:32643, 2013–2022)
├── outputs/                              # Tracked lightweight QA JSON/CSV tables & verification figures
├── docs/                                 # Consolidated manuals, retrospective ADRs, benchmarks & article foundation
│   ├── REPO_STRUCTURE_AND_DATA_LAYOUT.md # Tracked vs gitignored local data layout contract
│   ├── PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md
│   ├── api/PYTHON_LIBRARY_GUIDE.md       # Open-source Python API & `river-analysis` CLI reference
│   ├── user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md  # ArcGIS Pro GUI, GPStringHidden credentials & CLI guide
│   ├── user_guide/RiverAnalysisTools_UserGuide_v2.{md,docx,pdf}
│   ├── retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md
│   ├── experiments/{EXPERIMENT_LEDGER.md,experiment_registry.csv}
│   ├── rivers/{RIVER_BENCHMARK_COMPENDIUM.md,river_inventory.yaml}
│   ├── article/RESEARCH_ARTICLE_FOUNDATION.md
│   ├── architecture/, developer/, benchmarks/, figures/, plan/, legacy/
├── experiments/                          # Archived one-off reach diagnostic & inspection scripts (`conftest.py` excluded)
└── tests/                                # Unified pytest suite (zero-ArcPy, toolbox metadata, parity & legacy suites)
```

See [docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md](docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md) for the full tracked vs. untracked local asset contract (`.gdb/`, `data/`, `data_nogee/`, `DEM_Cache/`, `*.aprx`, `*api_credentials.json`).

---

## Quick Start

### Option A: Open-Source Python Library & CLI (`river_analysis` — Zero ArcPy)

Requires Python **3.9–3.13** with GDAL (`osgeo.gdal` / `osgeo.ogr`) and scientific Python dependencies (`numpy`, `scipy`, `pandas`, `shapely`, `pyproj`, `scikit-learn`, `matplotlib`, `click`).

```bash
# Install in editable mode (or add --no-build-isolation --no-deps inside a conda/ArcGIS system-site-packages venv)
pip install -e ".[ml,dev]"

# Verify CLI installation
river-analysis --help
river-analysis check-credentials
```

Run the full post-extraction suite (Tools 1–6) on `sample_data/` into a GeoPackage (`.gpkg`) or FileGDB (`.gdb`):

```python
from river_analysis import RiverPipeline

pipe = RiverPipeline(workspace_dir="./outputs/sample_run", output_format="gpkg")
results = pipe.run_post_extraction_suite(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    date_field="DSAS_date",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
)
```

Full API and CLI documentation: [docs/api/PYTHON_LIBRARY_GUIDE.md](docs/api/PYTHON_LIBRARY_GUIDE.md).

### Option B: ArcGIS Pro Toolbox (`RiverAnalysisTools.pyt`) & Headless Toolbox CLI

1. In ArcGIS Pro **Catalog**, right-click **Toolboxes** → **Add Toolbox** → select [`RiverAnalysisTools.pyt`](RiverAnalysisTools.pyt).
2. Tools are grouped into **1. Data Acquisition & Bankline Extraction** (`0a`, `0b`), **2. Historical Change & Morphodynamics** (`1`–`4`), and **3. Forecasting & Reporting** (`5`–`6`).
3. Or execute any of the 8 `.pyt` tools from the terminal (with ArcPy or headlessly via `river_analysis` + `utils_arcpy_shim`):

```powershell
python scripts/run_toolbox_cli.py --list-tools
python scripts/run_toolbox_cli.py bank-change --use-headless `
  --in-left-bank sample_data/left_bank.shp `
  --in-right-bank sample_data/right_bank.shp `
  --date-field DSAS_date --transect-spacing "200 Meters" `
  --out-baseline outputs/sample.gdb/Baseline `
  --out-transects outputs/sample.gdb/Transects `
  --out-intersects outputs/sample.gdb/Intersects
```

Full ArcGIS Pro & CLI guide: [docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md](docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md).

---

## Satellite API Credentials Setup

Tool 0b defaults to **Zero-GEE Cloud STAC**, which streams public Sentinel-2 L2A (AWS Earth Search), Landsat C2 L2 (Planetary Computer), and Copernicus GLO-30 DEM data with **no credentials required**.

When using **Direct Download (Copernicus CDSE + USGS M2M)** or **Google Earth Engine**, credentials are resolved in precedence order:
1. Explicit Python API kwargs / Tool 0b parameters (`GPStringHidden` masked in ArcGIS Pro GUI & history).
2. Environment variables (`CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`, `USGS_USERNAME`, `USGS_TOKEN` / `USGS_APP_TOKEN`, `PC_SDK_SUBSCRIPTION_KEY`, `GEE_PROJECT` / `GEE_PROJECT_ID`).
3. Explicit JSON path passed via `credentials_file` / `RIVER_ANALYSIS_CREDS`.
4. User config `~/.config/river_analysis/api_credentials.json` (copy [`scripts/api_credentials.json.example`](scripts/api_credentials.json.example) outside the repository).

> Never commit `scripts/api_credentials.json` or raw API tokens to git. Both `.gitignore` and `river_analysis.credentials` enforce strict secret exclusion and `***REDACTED***` log masking.

---

## Documentation & Research Index

| Document | Scope |
| :--- | :--- |
| [docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md](docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md) | Master V1 technical specification, 24-layer GDB contract & known limitations (`D1–D14`) |
| [docs/api/PYTHON_LIBRARY_GUIDE.md](docs/api/PYTHON_LIBRARY_GUIDE.md) | Open-source `river_analysis` Python API, `river-analysis` CLI & parity matrix |
| [docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md](docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md) | ArcGIS Pro `.pyt` GUI setup, parameter tuning & `scripts/run_toolbox_cli.py` |
| [docs/user_guide/RiverAnalysisTools_UserGuide_v2.md](docs/user_guide/RiverAnalysisTools_UserGuide_v2.md) | Comprehensive engineering user manual (also `.docx` and `.pdf`) |
| [docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md](docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md) | Chronological Architecture Decision Records (ADRs), rejected alternatives & lessons |
| [docs/experiments/EXPERIMENT_LEDGER.md](docs/experiments/EXPERIMENT_LEDGER.md) | Verified ledger of ML benchmarks, water-mask recipes & continental runs ([`experiment_registry.csv`](docs/experiments/experiment_registry.csv)) |
| [docs/rivers/RIVER_BENCHMARK_COMPENDIUM.md](docs/rivers/RIVER_BENCHMARK_COMPENDIUM.md) | Inventory of Ganga, Brahmaputra–Jamuna, Yangtze, Ucayali & Yamuna `sample_data` ([`river_inventory.yaml`](docs/rivers/river_inventory.yaml)) |
| [docs/article/RESEARCH_ARTICLE_FOUNDATION.md](docs/article/RESEARCH_ARTICLE_FOUNDATION.md) | IMRaD research manuscript blueprint linking every claim/table/figure to verified repo artifacts |

---

## Running Automated Tests

```bash
# Core open-source library, ArcGIS toolbox metadata/validation, and GPKG vs FGDB parity tests
pytest -v tests/test_pylib_zero_arcpy.py tests/test_toolbox_metadata_and_validation.py tests/test_pylib_vs_toolbox_parity.py

# Unit/config/CRS/No-GEE suites
pytest -v tests/test_utils_config.py tests/test_utils_crs.py tests/test_nogee_pipeline.py
```

To rebuild the Word/PDF user manual or tidy untracked root clutter safely:
```powershell
python scripts/build_documentation.py
pwsh -File scripts/maintenance/organize_local_assets.ps1            # Dry-run preview (default)
pwsh -File scripts/maintenance/organize_local_assets.ps1 -Execute   # Refuses if ArcGISPro/python is active
```
