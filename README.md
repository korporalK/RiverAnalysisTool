# RiverAnalysisTool

[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-006d9c.svg)](https://korporalk.github.io/RiverAnalysisTool/)
[![Version](https://img.shields.io/badge/Version-0.1.0%20Alpha-0f766e.svg)](CHANGELOG.md)
[![ArcGIS Pro 3.x+](https://img.shields.io/badge/ArcGIS%20Pro-3.x%2B-007AC2.svg)](toolbox/RiverAnalysisTools.pyt)
[![Python 3.9–3.13](https://img.shields.io/badge/Python-3.9%E2%80%933.13-3776AB.svg)](src/river_analysis/)
[![License: AGPL-3.0](https://img.shields.io/badge/Code-AGPL--3.0-blue.svg)](LICENSE)
[![Data & Docs: CC BY-SA 4.0](https://img.shields.io/badge/Data%20%26%20Docs-CC%20BY--SA%204.0-lightgrey.svg)](LICENSE-DATA)

**RiverAnalysisTool** extracts annual river banklines from satellite imagery, measures historical bank erosion and channel shape changes, and forecasts future river migration.

It runs with the same math and outputs in two ways:
- **ArcGIS Pro Toolbox (`toolbox/RiverAnalysisTools.pyt`)** — geoprocessing tools with built-in help and dialogs.
- **Standalone Python Library & CLI (`river_analysis` / `river-analysis`)** — zero ArcPy required, powered by GDAL, Shapely, scikit-learn, and Matplotlib.

**[Read the Full Documentation →](https://korporalk.github.io/RiverAnalysisTool/)** · **[How the Workflow Works →](https://korporalk.github.io/RiverAnalysisTool/workflow.html)** · **[Report an Issue →](https://github.com/korporalK/RiverAnalysisTool/issues/new/choose)**

---

## What It Does

Run the full workflow starting from a single river guide line, or start directly at historical change analysis if you already have banklines.

| Part | Tools | Inputs | Outputs |
| :--- | :--- | :--- | :--- |
| **Part 1: Extract** | **1.1** Automated River Extractor | Guide polyline + years | Seasonal median-composite River Polygons (small bars filled, large islands kept), outer Left & Right Banklines, Centerlines |
| **Part 2: Measure** | **2.1** Bank Change Analysis<br>**2.2** Custom Period Change<br>**2.3** Bankline Morphometrics<br>**2.4** Fluvial Regime & Dynamics<br>**2.5** Planform Budget & Braiding | Multi-year Left & Right banklines (and River Polygons for 2.5) | Non-crossing transects with NBM, EPR, LRR, WLR, local `Scale_Correction_k`, channel widths, shape/curvature metrics (`Rc/W`), honest fluvial regimes, stability hazard ratings, and polygon-first planform budgets/turnover |
| **Part 3: Forecast & Report** | **3.1** Migration Forecaster<br>**3.2** Summary & Visual Insights | Enriched transects + intersects + baseline | Future banklines, centerlines, channel polygons, indicative 68%/95% Prediction Interval (PI) migration corridors, Skill Score benchmarks (vs Zero-Change Persistence & HMZ), `forecast_diagnostics.json`, summary tables, and 300 DPI charts |

---

## Quick Start

### Option 1: ArcGIS Pro Desktop

1. Download `RiverAnalysisTool-ArcGISPro-v*.zip` from [GitHub Releases](https://github.com/korporalK/RiverAnalysisTool/releases) (or clone this repo).
2. Unzip and run `scripts/setup_env.bat` (or `propy.bat scripts/setup_environment.py`) once to install Python packages.
3. In ArcGIS Pro **Catalog**, right-click **Toolboxes → Add Toolbox → `toolbox/RiverAnalysisTools.pyt`**.
4. Open **Tool 1.1** to extract banklines from free Sentinel-2 & Landsat imagery (no login needed), or open **Tool 2.1** if you already have banklines.

### Option 2: Python & CLI (No ArcGIS Pro Required)

Requires **Python 3.9–3.13** with GDAL (`osgeo.gdal`, `osgeo.ogr`).

```bash
git clone https://github.com/korporalK/RiverAnalysisTool.git
cd RiverAnalysisTool

# Option A: Conda (installs Python + GDAL + all packages)
conda env create -f environment.yml
conda activate river_analysis

# Option B: Existing Python environment with GDAL
pip install -e ".[ml,excel]"

# Check packages, GDAL drivers, and satellite endpoints
river-analysis doctor --check-network
```

Run Parts 2–3 on the bundled sample river (`sample_data/`, 4 years of Yamuna banklines):

```python
from river_analysis import RiverPipeline

pipe = RiverPipeline(workspace_dir="./outputs/sample_run", output_format="gpkg")
results = pipe.run_post_extraction_suite(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    date_field="Date",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
)
```

Or extract banklines directly from the CLI:

```bash
river-analysis extract \
  --guide rivers/yamuna/guide_utm.shp \
  --start-year 2022 \
  --end-year 2023 \
  --out outputs/yamuna.gpkg
```

### Option 3: AI Coding Agents (Antigravity, Claude Code, Codex, Cursor)

Paste this prompt into a fresh agent session:

```text
Clone https://github.com/korporalK/RiverAnalysisTool.git into ./RiverAnalysisTool,
read AGENTS.md and .agents/skills/river-analysis/SKILL.md, set up Python + GDAL,
run `river-analysis doctor --check-network`, and run the Part 2-3 sample workflow
on `sample_data/`.
```

Full agent setup and task prompts: [AI Coding Agents Guide](https://korporalk.github.io/RiverAnalysisTool/ai-agents.html).

### Installing Shared Benchmark Results (Google Drive)

If you downloaded a shared **RiverAnalysisTool Results Pack** `.zip` from Google Drive into your `Downloads` folder, place everything into `outputs/` and relink `River_Migration.aprx` automatically by running:

```bash
python scripts/install_data_pack.py
```

Or simply tell your AI coding agent: *"I downloaded the RiverAnalysisTool data pack from Drive to Downloads — place it in the right locations."* Then open `River_Migration.aprx` in ArcGIS Pro.

---

## Satellite Data, Formats & Configuration

- **No Satellite Login Required (Default):** Tool 1.1 streams free 10 m **Sentinel-2 L2A** imagery (AWS Earth Search) and fills cloud gaps with free 30 m **Landsat 8/9** imagery (Microsoft Planetary Computer). Direct agency downloads (Copernicus CDSE / USGS M2M) and offline local GeoTIFF folders are also supported.
- **No YAML Required:** Set dry-season dates (default `10-15` to `11-30`, cross-year wrap supported), excluded months (`--exclude-months`, e.g. `6,7,8,9` for South Asian monsoon, `3,4,5,10,11,12` for East African bimodal rains, or `11,12,1,2,3,4` for Arctic ice), cloud limits, Otsu water thresholds, exclusion masks, and bank clearance directly in the ArcGIS Pro dialog, CLI flags, or Python arguments. Optionally export your settings to a reusable `.yaml` file.
- **What Widths Mean:** Extracted polygons and `Normal_Wetted_Width_m` represent **seasonal median-composite bank-to-bank wetted** footprints (small bars filled, large islands preserved in polygons)—not hydraulic **bankfull width** (Leopold et al., 1964; Williams, 1978), not island-excluded **effective flow width** (Yamazaki et al., 2014), and not bare-bar **active channel width** (Boothroyd et al., 2021). Output `Date` records the median scene acquisition date (or effective season-window midpoint fallback).
- **Wide Format, Column Limits & CRS Support:** Reads and writes GeoPackage (`.gpkg`, up to ~1,950 fields for All-Pairwise outputs), File Geodatabase (`.gdb`), Shapefile (`.shp`, `.shp.zip`, up to ~250 fields), GeoJSON, FlatGeobuf (`.fgb`), KML/KMZ, GeoParquet, CSV, and Excel (`.xlsx`). Automatically drops `Z`/`M` dimensions, projects geographic (`EPSG:4326`) or Web Mercator (`EPSG:3857`) layers into a local metric corridor CRS (auto-switching to `corridor_tmerc` beyond 6.5° longitude span), and applies true local `Scale_Correction_k` to distances, rates, and polygon areas.
- **Forecasting & Predictability Limits:** Tool 3.1 compares 8 base models (including `Zero-Change Persistence`, `Velocity Extrapolation (1-Step)`, and `CMZ Historical Envelope (HMZ)`) plus 2 optional extended models (`Conformal Quantile (CQR)`, `EKF-Hybrid (KF + HistGBR)`) using blocked spatio-temporal and multi-step rolling-origin CV with Skill Score vs Zero-Change Persistence. Multi-year 68%/95% Prediction Interval (PI) corridors are screen-level indicative envelopes; sudden avulsions, bank protection works, dam operations, and extreme floods limit statistical predictability and require hydraulic/geotechnical review.

---

## Documentation & Links

| Resource | What It Covers |
| :--- | :--- |
| [Live Documentation Website](https://korporalk.github.io/RiverAnalysisTool/) | Interactive guides, workflow diagrams, and searchable reference for every tool and parameter |
| [Getting Started & Compatibility](https://korporalk.github.io/RiverAnalysisTool/getting-started.html) | Install steps, supported file formats, Cloud STAC setup, and optional credentials |
| [How the Workflow Works](https://korporalk.github.io/RiverAnalysisTool/workflow.html) | Step-by-step data flow, the 9-step extraction process, and troubleshooting |
| [Benchmarks & Known Limitations](https://korporalk.github.io/RiverAnalysisTool/examples-and-benchmarks.html) | Accuracy numbers, river case studies, and physical limits of optical extraction and 1D forecasting |
| [Roadmap](https://korporalk.github.io/RiverAnalysisTool/roadmap.html) | Upcoming `v1.0.0` work and the planned Shared Global River Corpus Server |
| [Versioning Policy](docs/VERSIONING.md) & [Changelog](CHANGELOG.md) | Pre-release `0.1.0` Alpha rules (`v1.0.0` reserved for final publication release) and release history |
| [Repository Structure](docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md) | Tracked source directories vs. local untracked data folders |
| **Research Manuscripts (`papers/`)** | In-progress preprints (arXiv links will be added once published): [`papers/article1_bankline_extraction/`](papers/article1_bankline_extraction/) (automated multi-sensor bankline, polygon & centerline extraction) and [`papers/article2_brahmaputra_migration/`](papers/article2_brahmaputra_migration/) (30-year Brahmaputra–Yarlung Tsangpo–Jamuna migration, planform budgets & forecasting). Earlier blueprints and peer-review audits are archived in [`docs/research/`](docs/research/README.md). |

### Running Tests (Contributors)

```bash
python scripts/dev/run_tests.py --affected   # Only test groups matching changed files
python scripts/dev/run_tests.py --group fast # Quick docs, toolbox, I/O, and unit tests
python scripts/dev/run_tests.py --group ci   # Full parallel non-local suite (runs in PR CI)
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [CODING_STANDARDS.md](CODING_STANDARDS.md), and [SECURITY.md](SECURITY.md) for contributor guidelines and private security reporting.

---

## License, Attribution & Citation

**Commercial and academic use are both permitted**, under a dual license:

- **Code (`src/`, `toolbox/`, `scripts/`, `tests/`):** [GNU AGPL-3.0](LICENSE)
- **Datasets, Docs & Figures (`sample_data/`, `rivers/`, `docs/`, `docs_site/`, `outputs/`):** [CC BY-SA 4.0](LICENSE-DATA)

**Requirements when using or modifying RiverAnalysisTool:**
1. **Credit both the tool and data:** Cite **Aadil Hamid Ganie**, **Raihan Ahmad Khan**, and **RiverAnalysisTool** (`https://github.com/korporalK/RiverAnalysisTool`). See [NOTICE](NOTICE) for satellite/DEM data credits.
2. **Share modifications:** Under AGPL-3.0 (including hosted/network services) and CC BY-SA 4.0, mark your changes clearly and share modified code/data under the same licenses.
3. **Report changes upstream:** Open a Pull Request or use the [Downstream Modification Form](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=downstream_modification.yml).

```bibtex
@software{ganie2026riveranalysistool,
  author       = {Ganie, Aadil Hamid and Khan, Raihan Ahmad},
  title        = {RiverAnalysisTool: River Bankline Extraction, Morphometric Analysis, and Migration Forecasting},
  version      = {0.1.0},
  year         = {2026},
  url          = {https://github.com/korporalK/RiverAnalysisTool},
  license      = {AGPL-3.0-only}
}
```
