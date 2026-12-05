# RiverAnalysisTools & `river_analysis`

[![Platform: ArcGIS Pro 3.x+](https://img.shields.io/badge/Platform-ArcGIS%20Pro%203.x%2B-007AC2.svg)](https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview)
[![Python: 3.9–3.13](https://img.shields.io/badge/Python-3.9%20%E2%80%93%203.13-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Open-Source Library: Zero ArcPy](https://img.shields.io/badge/river__analysis-Zero%20ArcPy%20v1.0.0%20Beta-2E8B57.svg)](src/river_analysis/)
[![Toolbox: Pure .pyt](https://img.shields.io/badge/Toolbox-100%25%20Pure%20.pyt-green.svg)](RiverAnalysisTools.pyt)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

**RiverAnalysisTool (Version 1 Beta)** is a unified **3-Part / 7-Tool** fluvial geomorphology platform providing **100% mathematical and schema parity** between:
1. **Open-Source Python Library & CLI (`river_analysis` / `river-analysis`)** — completely **zero-ArcPy**, backed by GDAL (`osgeo.ogr`/`osr`), `shapely`, `pyproj`, `scipy`, `pandas`, `scikit-learn`, `matplotlib`, and `click`, outputting GeoPackage (`.gpkg`), OpenFileGDB (`.gdb`), Shapefile, GeoJSON, and CSV.
2. **ArcGIS Pro Python Toolbox (`RiverAnalysisTools.pyt`) & Headless CLI (`scripts/run_toolbox_cli.py`)** — 7 geoprocessing tools organized into 3 Parts (`1.1`, `2.1`–`2.4`, `3.1`–`3.2`) with synchronized `.pyt.xml` metadata, `GPStringHidden` credential fields, and seamless delegation to `river_analysis` (or `scripts/utils_arcpy_shim.py` when run headlessly).

---

## 3-Part Architecture & Two-Article Structure

![3-Part / 7-Tool Architecture & 2-Article Map](docs/figures/doc_00_3part_2article_architecture.png)

- **Part 1 — Bankline, Polygon & Centerline Extraction (Tool `1.1`) → *Article 1*:**  
  Given only a user-supplied guide polyline, target year(s), **Sentinel-2 L2A (10 m)** / **Landsat C2 L2 (30 m)** imagery (via Cloud STAC, Direct CDSE/USGS M2M Download, or Local Folder — with Copernicus GLO-30 DEM flow-conditioned **HAND** valley-wall barrier off by default), and tunable hyperparameters, the metric-projected (`dynamic_utm`) 9-Step Polygon-First Engine outputs annual **River Polygons** (preserving large islands), **Left Banks**, **Right Banks**, and **Centerlines** (`is_simple == True`, `0` cross-bank intersections), validated globally across `Ganga`, `Brahmaputra–Jamuna`, `Yangtze`, and `Ucayali`.
- **Part 2 — Historical Change & Morphometric Analysis (Tools `2.1`–`2.4`) → *Article 2 (First Half)*:**  
  Consumes Part 1's multi-year Left and Right banklines directly with automatic `EPSG:3857 → UTM` reprojection, complementary L/R epoch pairing, scale-invariant $\bar{W}$-scaled right-bank envelope baselines and non-crossing transects (`Tool 2.1`), custom flood/barrage sub-period `NBM`/`EPR`/`LoD` (`Tool 2.2`), **29 morphodynamic & kinematic fields** including arc-length/spline curvature, normal channel width, and Hickin–Nanson $R_c/W$ (`Tool 2.3`), and physical Level-of-Detection (`LoD`) 14-regime & 5-tier stability hazard classification (`Tool 2.4`).
- **Part 3 — Channel Migration Forecasting & Visual Insights (Tools `3.1`–`3.2`) → *Article 2 (Second Half)*:**  
  Benchmarks strictly causal (`strict_causal_features=True`) coupled **Centerline + Log-Width ($C \pm W/2$)** ML & Kalman-Filter models (`Persistence`, `Ridge`, `Random Forest`, `HistGBR`, `Kinematic Kalman Filter`, `MLP`) with bilateral L+R / Polygon IoU evaluation, Spatio-Temporal Blocked Cross-Validation, **Conformalized Quantile Regression (`CQR`)** anisotropic setback corridors, 3-tier risk zoning (`Tool 3.1`), and 5 summary tables plus 8 zero-mock 300-DPI diagnostic figures (`Tool 3.2`).

---

## Repository Layout

```text
RiverAnalysisTool/
├── pyproject.toml                        # Open-source `river-analysis` v1.0.0 & CLI entry point
├── src/river_analysis/                   # Zero-ArcPy Python library (extraction, _tiling, change, morphometrics, dynamics, forecasting, reporting, cli, credentials, pipeline)
├── RiverAnalysisTools.pyt                # Master ArcGIS Pro Python Toolbox (3 Parts / 7 Tools: 1.1, 2.1-2.4, 3.1-3.2)
├── RiverAnalysisTools*.pyt.xml           # 8 synchronized toolbox & per-tool XML metadata files
├── scripts/                              # Core extraction runners, STAC modules, CLI & maintenance scripts
│   ├── utils_corridor.py                 # Pure-Python guide-polyline tiling & season-window helper
│   ├── run_toolbox_cli.py                # Headless / ArcPy CLI wrapper for all 7 .pyt tools
│   ├── update_toolbox_metadata.py        # Synchronizes all 8 .pyt.xml files directly from getParameterInfo()
│   ├── utils_arcpy_shim.py               # OpenFileGDB + GDAL pure-Python ArcPy compatibility shim
│   ├── nogee_pipeline/                   # Cloud STAC Sentinel-2 + Landsat Otsu & 9-step QA stages
│   ├── maintenance/                      # `organize_local_assets.ps1` & `generate_doc_charts.py`
│   └── api_credentials.json.example      # Credential template (copy outside repo; never commit secrets)
├── rivers/                               # Sample guide polylines, negative-control masks & multi-regime YAMLs
├── sample_data/                          # Lightweight 4-epoch Yamuna benchmark shapefiles (EPSG:32643, 2013–2022)
├── outputs/                              # Tracked lightweight QA JSON/CSV tables & verification figures
├── docs/                                 # Documentation hub, 2-article blueprints, benchmarks & ADRs
├── experiments/                          # Archived diagnostics & legacy experiments (Stage 0 WorldCover, GEE comparison track)
└── tests/                                # Unified pytest suite (zero-ArcPy, toolbox metadata, parity & legacy suites)
```

See [docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md](docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md) for the full tracked vs. untracked local asset contract (`.gdb/`, `data/`, `data_nogee/`, `DEM_Cache/`, `*.aprx`, `*api_credentials.json`).

---

## Quick Start

### Option A: Open-Source Python Library & CLI (`river_analysis` — Zero ArcPy)

Requires Python **3.9–3.13** with GDAL (`osgeo.gdal` / `osgeo.ogr`) and scientific Python dependencies (`numpy`, `scipy`, `pandas`, `shapely`, `pyproj`, `scikit-learn`, `matplotlib`, `click`).

```bash
pip install -e ".[ml,dev]"
river-analysis doctor                # Pre-flight check (packages, GDAL drivers, write access)
river-analysis doctor --check-network  # Also verify public STAC endpoints
river-analysis --help
river-analysis check-credentials
```

For step-by-step debugging in the CLI or Python:
```bash
river-analysis --log-level DEBUG --log-file gp_debug.log doctor
```

Run Part 2–3 end-to-end (`Tools 2.1–3.2`) on `sample_data/` into a GeoPackage (`.gpkg`) or FileGDB (`.gdb`):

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

1. **Environment:** Leave ArcGIS Pro on `arcgispro-py3` (with a matching-ABI local `.venv` at the repo root, auto-detected at runtime by [`RiverAnalysisTools.pyt`](RiverAnalysisTools.pyt)), **or** run `propy.bat scripts/setup_environment.py` once to clone a dedicated `river_analysis` conda environment.
2. In ArcGIS Pro **Catalog**, right-click **Toolboxes** → **Add Toolbox** → select [`RiverAnalysisTools.pyt`](RiverAnalysisTools.pyt).
3. Tools are grouped cleanly into **Part 1 - River Bankline & Polygon Extraction** (`1.1`), **Part 2 - Historical Change & Morphometric Analysis** (`2.1`–`2.4`), and **Part 3 - Channel Migration Forecasting & Reporting** (`3.1`–`3.2`). Every run writes a full trace log to `GpMessages/<ToolName>_*.log`.
4. Or execute any of the 7 `.pyt` tools from the terminal:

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

Tool `1.1` defaults to **Cloud STAC (Sentinel-2 & Landsat)**, which streams public Sentinel-2 L2A (AWS Earth Search) and Landsat C2 L2 (Planetary Computer) data with **no credentials required**.

When using **Direct Download (Copernicus CDSE + USGS M2M)**, credentials are resolved in precedence order:
1. Explicit Python API kwargs / Tool `1.1` parameters (`GPStringHidden` masked in ArcGIS Pro GUI & history).
2. Environment variables (`CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`, `USGS_USERNAME`, `USGS_TOKEN` / `USGS_APP_TOKEN`, `PC_SDK_SUBSCRIPTION_KEY`).
3. Explicit JSON path passed via `credentials_file` / `RIVER_ANALYSIS_CREDS`.
4. User config `~/.config/river_analysis/api_credentials.json` (copy [`scripts/api_credentials.json.example`](scripts/api_credentials.json.example) outside the repository).

> Never commit `scripts/api_credentials.json` or raw API tokens to git. Both `.gitignore` and `river_analysis.credentials` enforce strict secret exclusion and `***REDACTED***` log masking.

---

## Documentation & Research Index

| Document | Scope |
| :--- | :--- |
| [docs/README.md](docs/README.md) | Documentation hub, architecture flowchart & reading guide |
| [docs/article/PAPER_1_BANKLINE_EXTRACTION.md](docs/article/PAPER_1_BANKLINE_EXTRACTION.md) | **Article 1 Blueprint** — Part 1 global river extraction steps, alternatives, hyperparameters & continental proof |
| [docs/article/PAPER_2_CHANGE_AND_FORECASTING.md](docs/article/PAPER_2_CHANGE_AND_FORECASTING.md) | **Article 2 Blueprint** — Part 2 single-river change & historical event validation + Part 3 ML forecasting |
| [docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md](docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md) | Master technical reference across Parts 1–3, 24-layer GDB contract & known limitations (`D1–D14`) |
| [docs/api/PYTHON_LIBRARY_GUIDE.md](docs/api/PYTHON_LIBRARY_GUIDE.md) | Open-source `river_analysis` Python API, `river-analysis` CLI & parity matrix |
| [docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md](docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md) | ArcGIS Pro `.pyt` GUI setup, parameter tuning & `scripts/run_toolbox_cli.py` |
| [docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md](docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md) | Chronological Architecture Decision Records (`ADR-001`–`ADR-016`) |
| [docs/experiments/EXPERIMENT_LEDGER.md](docs/experiments/EXPERIMENT_LEDGER.md) | Verified ledger of strict-causal ML benchmarks, Before/After hardening proofs, water-mask recipes & continental runs ([`experiment_registry.csv`](docs/experiments/experiment_registry.csv)) |
| [docs/rivers/RIVER_BENCHMARK_COMPENDIUM.md](docs/rivers/RIVER_BENCHMARK_COMPENDIUM.md) | Inventory of Ganga, Brahmaputra–Jamuna, Yangtze, Ucayali & Yamuna `sample_data` ([`river_inventory.yaml`](docs/rivers/river_inventory.yaml)) |

### Scientific Defensibility Audits & Empirical Case-Study Gallery

| Report / Figure | Scope |
| :--- | :--- |
| [docs/audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md](docs/audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md) | Peer-Reviewer #2 synthesis, 92-DOI verification scorecard, and Version 1 (Beta) verified resolution & Before/After proof matrix |
| [docs/audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md](docs/audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md) | Part 1 (Tool `1.1`) algorithmic, radiometric, HAND terrain, geomorphic & computational-geometry audit (Verified Fixed in V1) |
| [docs/audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md](docs/audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md) | Part 2 (Tools `2.1`–`2.4`) DSAS statistics, 29 morphometrics, scale-invariance & physical LoD regime audit (Verified Fixed in V1) |
| [docs/audit/AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md](docs/audit/AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md) | Part 3 (Tools `3.1`–`3.2`) causal ML, Kalman filter, CQR conformal uncertainty, spatial CV & reporting audit (Verified Fixed in V1) |
| [docs/audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md](docs/audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md) | Step-by-step good, challenging & edge-case atlas across Brahmaputra, Yangtze, Ucayali & `sample_data` |

- **Version 1 (Beta) Before vs. After Proof Figures & Empirical Audit Gallery (`docs/figures/audit/`):**
  - [Version 1 Part 1 Proof: CRS Bias Elimination, HAND Barrier & Wet-Edge Adherence (`v1_before_after_part1_extraction`)](docs/figures/audit/v1_before_after_part1_extraction.png)
  - [Version 1 Part 2 Proof: Scale-Invariance, UTM Reprojection, LoD & Omega Disambiguation (`v1_before_after_part2_morphometrics`)](docs/figures/audit/v1_before_after_part2_morphometrics.png)
  - [Version 1 Part 3 Proof: Causal ML, Growing CQR Horizons, Narrow-River Scaling & Spatial CV (`v1_before_after_part3_forecasting`)](docs/figures/audit/v1_before_after_part3_forecasting.png)
  - [Version 1 Ghaghra Strict-Causal Benchmark & Scaling Curves (`v1_before_after_ghaghra_ml_and_scaling`)](docs/figures/audit/v1_before_after_ghaghra_ml_and_scaling.png)
  - [Steps 1–2: Floodplain Pond Rejection vs. Edge Pockets (`audit_fig01`)](docs/figures/audit/audit_fig01_step1_step2_ponds_good_vs_edge.png)
  - [Steps 3–4: Majuli Mega-Islands, Bridges & Gezhouba Dam Weld (`audit_fig02`)](docs/figures/audit/audit_fig02_step3_step4_islands_bridges_dam_weld.png)
  - [Steps 5–8: Wuhan Confluence Resection & Ucayali Loop Pruning (`audit_fig03`)](docs/figures/audit/audit_fig03_step5_step6_step8_loop_pruning.png)
  - [Step 9: Wet-Edge Alignment & Dual-Track Divergence (`audit_fig04`)](docs/figures/audit/audit_fig04_step9_wet_edge_good_vs_bad.png)
  - [Parts 2–3: Transects, Regimes & Coupled Forecasting on `sample_data/` (`audit_fig05`)](docs/figures/audit/audit_fig05_part2_part3_transects_regimes_forecast.png)

---

## Running Automated Tests

```bash
# Core open-source library, ArcGIS toolbox metadata/validation, and GPKG vs FGDB parity tests
pytest -v tests/test_pylib_zero_arcpy.py tests/test_toolbox_metadata_and_validation.py tests/test_pylib_vs_toolbox_parity.py

# Unit/config/CRS/STAC/continental suites
pytest -v tests/test_utils_config.py tests/test_utils_crs.py tests/test_nogee_pipeline.py
```

To rebuild the Word/PDF user manual or tidy untracked root clutter safely:
```powershell
python scripts/build_documentation.py
pwsh -NoProfile -File scripts/maintenance/organize_local_assets.ps1            # Dry-run preview (default)
pwsh -NoProfile -File scripts/maintenance/organize_local_assets.ps1 -Execute   # Refuses if ArcGISPro/python is active
```
