# RiverAnalysisTools & `river_analysis`

[![Platform: ArcGIS Pro 3.x+](https://img.shields.io/badge/Platform-ArcGIS%20Pro%203.x%2B-007AC2.svg)](https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview)
[![Docs: GitHub Pages](https://img.shields.io/badge/Docs-GitHub%20Pages%20(Calcite)-007AC2.svg)](https://korporalk.github.io/RiverAnalysisTool/)
[![Python: 3.9–3.13](https://img.shields.io/badge/Python-3.9%20%E2%80%93%203.13-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Open-Source Library: Zero ArcPy](https://img.shields.io/badge/river__analysis-Zero%20ArcPy%20v0.1.0%20Alpha-2E8B57.svg)](src/river_analysis/)
[![Toolbox: Pure .pyt](https://img.shields.io/badge/Toolbox-100%25%20Pure%20.pyt-green.svg)](RiverAnalysisTools.pyt)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL%20v3-blue.svg)](LICENSE)
[![Data & Docs: CC BY-SA 4.0](https://img.shields.io/badge/Data%20%26%20Docs-CC%20BY--SA%204.0-lightgrey.svg)](LICENSE-DATA)

> **Documentation Website:** Browse the full Esri Calcite / ArcGIS Pro-styled reference (all 7 tools, 119 searchable parameters, Cloud STAC & River Config guides, verified benchmarks, and the Shared Global River Corpus roadmap) at **[https://korporalk.github.io/RiverAnalysisTool/](https://korporalk.github.io/RiverAnalysisTool/)** — see **[CHANGELOG.md](CHANGELOG.md)** for release notes.

**RiverAnalysisTool (`v0.1.0` Alpha)** is a unified **3-Part / 7-Tool** fluvial geomorphology platform providing **100% mathematical and schema parity** between:
1. **Open-Source Python Library & CLI (`river_analysis` / `river-analysis`)** — completely **zero-ArcPy**, backed by GDAL (`osgeo.ogr`/`osr`), `shapely`, `pyproj`, `scipy`, `pandas`, `scikit-learn`, `matplotlib`, and `click`, outputting GeoPackage (`.gpkg`), OpenFileGDB (`.gdb`), Shapefile, GeoJSON, and CSV.
2. **ArcGIS Pro Python Toolbox (`RiverAnalysisTools.pyt`) & Headless CLI (`scripts/run_toolbox_cli.py`)** — 7 geoprocessing tools organized into 3 Parts (`1.1`, `2.1`–`2.4`, `3.1`–`3.2`) with expanded-by-default core parameters, synchronized `.pyt.xml` help metadata, `GPStringHidden` credential masking, and seamless delegation to `river_analysis`.

---

## 3-Part / 7-Tool Platform Architecture

![3-Part / 7-Tool Architecture](docs/figures/doc_00_3part_2article_architecture.png)

- **Part 1 — Bankline, Polygon & Centerline Extraction (Tool `1.1`):**  
  Given a user-supplied guide polyline and target year(s), streams free public **Sentinel-2 L2A (10 m)** and **Landsat-8/9 C2 L2 (30 m)** imagery via Cloud STAC (or uses Direct Download / Local Imagery, with optional Copernicus GLO-30 DEM **HAND** valley-wall barrier off by default). Its metric-projected (`dynamic_utm`) 9-Step Polygon-First Engine outputs annual **River Polygons** (preserving large islands), **Left Banks**, **Right Banks**, and **Centerlines** (`is_simple == True`, `0` cross-bank intersections), validated across 10 major global rivers (`34,200+ km`).
- **Part 2 — Historical Change & Morphometric Analysis (Tools `2.1`–`2.4`):**  
  Consumes Part 1's multi-year Left and Right banklines directly with automatic `EPSG:3857 → UTM` reprojection, complementary L/R epoch pairing, scale-invariant width-scaled baselines and non-crossing orthogonal transects (`Tool 2.1`), custom flood/barrage sub-period `NBM`/`EPR`/`LoD` (`Tool 2.2`), **29 morphodynamic & kinematic fields** including spline curvature, normal channel width, and Hickin–Nanson $R_c/W$ (`Tool 2.3`), and physical Level-of-Detection (`LoD`) 14-regime & 5-tier stability hazard classification (`Tool 2.4`).
- **Part 3 — Channel Migration Forecasting & Visual Insights (Tools `3.1`–`3.2`):**  
  Benchmarks strictly causal (`strict_causal_features=True`) coupled **Centerline + Log-Width ($C \pm W/2$)** ML & Kalman-Filter models (`Persistence`, `Ridge`, `Random Forest`, `HistGBR`, `Kinematic Kalman Filter`, `MLP`) with bilateral L+R / Polygon IoU evaluation, Spatio-Temporal Blocked Cross-Validation, **Conformalized Quantile Regression (`CQR`)** anisotropic setback corridors, 3-tier risk zoning (`Tool 3.1`), and 5 summary tables plus 8 publication-ready 300-DPI diagnostic figures (`Tool 3.2`).

---

## Repository Layout

```text
RiverAnalysisTool/
├── pyproject.toml                        # Open-source `river-analysis` v0.1.0 (Alpha) & CLI entry point
├── CONTEXT.md / CODING_STANDARDS.md      # Domain glossary & engineering standards for contributors & AI agents
├── src/river_analysis/                   # Zero-ArcPy Python library (extraction, _tiling, change, morphometrics, dynamics, forecasting, reporting, cli, config, credentials, pipeline)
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
├── .agents/skills/river-analysis/        # Canonical AI coding-agent skill (SKILL.md + progressive references/)
├── .claude/skills/river-analysis/        # Claude Code skill pointer shim
├── AGENTS.md / CLAUDE.md                 # Cross-agent discovery instructions (Codex, Antigravity, Claude Code)
├── .github/copilot-instructions.md       # GitHub Copilot repository instructions
├── rivers/                               # Sample guide polylines, negative-control masks & multi-regime YAMLs
├── sample_data/                          # Lightweight 4-epoch Yamuna benchmark shapefiles (EPSG:32643, 2013–2022)
├── outputs/                              # Tracked lightweight QA JSON/CSV tables & verification figures
├── docs/                                 # Documentation hub, user guides, API reference, benchmarks & audits
├── experiments/                          # Global benchmarks, archived diagnostics & legacy comparisons
└── tests/                                # Unified pytest suite (zero-ArcPy, native config, toolbox metadata & parity)
```

See [docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md](docs/REPO_STRUCTURE_AND_DATA_LAYOUT.md) for the full tracked vs. untracked local asset contract (`.gdb/`, `data/`, `data_nogee/`, `DEM_Cache/`, `*.aprx`, `*api_credentials.json`).

---

## Download, Installation & Quick Start

### Download & Distribution Channels

- **ArcGIS Pro Users:** Download the self-contained `RiverAnalysisTool-ArcGISPro-v*.zip` bundle from [GitHub Releases](https://github.com/korporalK/RiverAnalysisTool/releases) (includes `RiverAnalysisTools.pyt`, all 8 `.pyt.xml` help files, `src/river_analysis/`, runtime scripts, `sample_data/`, and setup scripts).
- **Python & CLI Users:** Install directly via `pip install "river-analysis[ml] @ git+https://github.com/korporalK/RiverAnalysisTool.git"`, download the release `.whl`/`.tar.gz` from GitHub Releases, or create the Conda environment via `conda env create -f environment.yml`.
- **Supported Formats & CRS:** Vectors in GeoPackage (`.gpkg`), File Geodatabase (`.gdb`), Shapefile (`.shp` and `.zip`/`.shp.zip`), GeoJSON, FlatGeobuf (`.fgb`), KML/KMZ, GeoParquet, GML, GPX, and SpatiaLite; tables in `.csv`, `.tsv`, `.json`, `.xlsx`, `.parquet`, and `.gpkg`/`.gdb` tables. Geographic (`EPSG:4326`) and Web Mercator (`EPSG:3857`) inputs auto-project to local metric UTM with automatic 2D (`Z`/`M`) normalization.

### Option A: Open-Source Python Library & CLI (`river_analysis` — Zero ArcPy)

Requires Python **3.9–3.13** with GDAL (`osgeo.gdal` / `osgeo.ogr`) and scientific Python dependencies (`numpy`, `scipy`, `pandas`, `shapely`, `pyproj`, `scikit-learn`, `matplotlib`, `click`).

```bash
git clone https://github.com/korporalK/RiverAnalysisTool.git
cd RiverAnalysisTool
pip install -e ".[ml,excel,dev]"
river-analysis doctor                  # Pre-flight check (packages, GDAL drivers, write access)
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
    date_field="Date",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
)
```

Full API and CLI documentation: [docs/api/PYTHON_LIBRARY_GUIDE.md](docs/api/PYTHON_LIBRARY_GUIDE.md).

### Option B: ArcGIS Pro Toolbox (`RiverAnalysisTools.pyt`) & Headless Toolbox CLI

1. **Environment:** Leave ArcGIS Pro on `arcgispro-py3` (with a matching-ABI local `.venv` at the repo root, auto-detected at runtime by [`RiverAnalysisTools.pyt`](RiverAnalysisTools.pyt)), **or** run `propy.bat scripts/setup_environment.py` once to clone a dedicated `river_analysis` conda environment.
2. In ArcGIS Pro **Catalog**, right-click **Toolboxes** → **Add Toolbox** → select [`RiverAnalysisTools.pyt`](RiverAnalysisTools.pyt).
3. **Expanded-by-Default GUI Layout:** Across all 7 tools, every essential parameter (Inputs, Extraction Mode, Years, Outputs, Horizons, Model Family) is displayed at the top level (`category=None`) immediately—no extra clicks needed to find core inputs. Only optional/expert groups (`River Configuration (Optional)`, `Advanced Options`, `API Credentials (Optional)`) start collapsed. Every run writes a full trace log to `GpMessages/<ToolName>_*.log`.
4. **ArcGIS Pro Environments:** All 7 tools honor `workspace` and `scratchGDB`; vector-writing tools also honor `overwriteOutput` and `outputCoordinateSystem`; Tool `1.1` honors `parallelProcessingFactor` when CPU Cores is set to `-1`. Raster/extent environments (`extent`, `mask`, `cellSize`, `snapRaster`) are ignored because corridor extent and native 10 m / 30 m sensor resolution are managed automatically.
5. Or execute any of the 7 `.pyt` tools from the terminal:

```powershell
python scripts/run_toolbox_cli.py --list-tools
python scripts/run_toolbox_cli.py bank-change --use-headless `
  --in-left-bank sample_data/left_bank.shp `
  --in-right-bank sample_data/right_bank.shp `
  --date-field Date --transect-spacing "200 Meters" `
  --out-baseline outputs/sample.gdb/Baseline `
  --out-transects outputs/sample.gdb/Transects `
  --out-intersects outputs/sample.gdb/Intersects
```

Full ArcGIS Pro, GUI layout, Environments & CLI guide: [docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md](docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md).

### Option C: Getting Started Using an AI Agent (Antigravity, Claude Code, Codex)

Paste this bootstrap prompt into a fresh agent session before even cloning the repo (full guide, global skill registration & task prompts at **[ai-agents.html](https://korporalk.github.io/RiverAnalysisTool/ai-agents.html)**):

```text
Clone https://github.com/korporalK/RiverAnalysisTool.git into ./RiverAnalysisTool, read AGENTS.md and .agents/skills/river-analysis/SKILL.md, set up Python + GDAL (`pip install -e "./RiverAnalysisTool[ml]"`), run `river-analysis doctor --check-network`, and run the Part 2-3 sample workflow on `sample_data/`.
```

---

## How Cloud STAC Works & Satellite Credentials

Tool `1.1` (`extract` / `RiverBodyExtractor`) defaults to **`Cloud STAC (Sentinel-2 & Landsat)`**, which requires **zero login, account, or API token**:

- **Primary Imagery — Sentinel-2 L2A (10 m):** Streamed directly as Cloud-Optimized GeoTIFFs (COGs) from the free public **Element 84 Earth Search** STAC catalog on AWS Open Data.
- **Automatic Void Infill — Landsat-8/9 C2 L2 (30 m):** When clouds or missing pixels cover $\ge 2\%$ of the river corridor, gaps are automatically filled using free public Landsat Collection 2 Level-2 COGs from **Microsoft Planetary Computer** via anonymous SAS tokens (no sign-in needed).
- **Optional Rate-Limit Boost:** For very large multi-year or continental runs, you can optionally supply a Planetary Computer subscription key (`PC_SDK_SUBSCRIPTION_KEY` / `pc_subscription_key`) to raise Planetary Computer SAS rate limits.

Alternative acquisition modes:
- **`Direct Download (Copernicus CDSE + USGS M2M)`:** Downloads selective spectral bands directly into a local folder using your CDSE and/or USGS M2M accounts.
- **`Local Imagery Folder`:** Runs completely offline against pre-downloaded Sentinel-2/Landsat GeoTIFFs.

When using **Direct Download** (or an optional Planetary Computer key), credentials are resolved in precedence order:
1. Explicit Python API kwargs / Tool `1.1` parameters (`GPStringHidden` masked in ArcGIS Pro GUI & history).
2. Environment variables (`CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`, `USGS_USERNAME`, `USGS_TOKEN` / `USGS_APP_TOKEN`, `PC_SDK_SUBSCRIPTION_KEY`).
3. Explicit JSON path passed via `credentials_file` / `RIVER_ANALYSIS_CREDS`.
4. User config `~/.config/river_analysis/api_credentials.json` (copy [`scripts/api_credentials.json.example`](scripts/api_credentials.json.example) outside the repository).

> Never commit `scripts/api_credentials.json` or raw API tokens to git. Both `.gitignore` and `river_analysis.credentials` enforce strict secret exclusion and `***REDACTED***` log masking.

---

## River Configuration (No YAML Required — Optional Reusable YAML)

You **do not need to hand-write a YAML file** to configure seasonal windows, cloud ceilings, Otsu water-threshold rails, exclusion masks, or channel clearance. Every river setting works natively across all three interfaces:

- **ArcGIS Pro GUI (Tool `1.1`):** Expand **`River Configuration (Optional)`** to set `Season Start` / `Season End` (`MM-DD`, defaults `10-15` / `11-30`), `Max Cloud Cover (%)` (default `60.0`), `Otsu Rail Min` / `Max` (`-0.08` / `0.15`), `Exclusion Polygons` (lakes/reservoirs/oxbows to exclude), and `Min Channel Clearance (m)` (default `30.0`).
- **CLI (`river-analysis extract`):** Pass inline flags directly:
  ```bash
  river-analysis extract \
    --guide-polyline my_river.shp --start-year 2022 --end-year 2022 \
    --season-start 11-01 --season-end 12-15 --max-cloud-cover-pct 45 \
    --otsu-rail-min -0.05 --otsu-rail-max 0.15 \
    --exclusion-polygons lakes.gpkg/reservoirs --min-channel-clearance-m 30 \
    --export-config-yaml my_river_config.yaml \
    --out-gdb outputs/my_river.gpkg
  ```
- **Python API (`extract_banklines`):** Pass the matching keyword arguments (`season_start`, `season_end`, `max_cloud_cover_pct`, `otsu_rail_min`, `otsu_rail_max`, `exclusion_polygons`, `min_channel_clearance_m`, `geomorphic_regimes`, `export_config_yaml`).
- **Reusable YAML Files (Optional):** Pass `export_config_yaml` (or `--export-config-yaml` / `Export River Config YAML` in Tool `1.1`) to save your resolved settings to a clean `.yaml` file for reproducibility or team sharing. Reload it later via `river_config` / `--river-config` / `river_config_yaml` — any inline parameter you specify overrides the YAML value.

---

## Using RiverAnalysisTool with AI Coding Agents

This repository ships a progressive-disclosure **AI Agent Skill package** so coding agents can inspect your environment, run `river-analysis doctor`, extract banklines, analyze change/morphometrics, forecast migration, and troubleshoot issues using verified CLI flags and Python APIs:

| AI Coding Agent | Discovery / Skill Path |
| :--- | :--- |
| **Antigravity** | [`.agents/skills/river-analysis/SKILL.md`](.agents/skills/river-analysis/SKILL.md) (canonical skill + [`references/`](.agents/skills/river-analysis/references/)) |
| **OpenAI Codex** | [`AGENTS.md`](AGENTS.md) → [`.agents/skills/river-analysis/SKILL.md`](.agents/skills/river-analysis/SKILL.md) |
| **Claude Code** | [`CLAUDE.md`](CLAUDE.md) and [`.claude/skills/river-analysis/SKILL.md`](.claude/skills/river-analysis/SKILL.md) (pointer shim) |
| **GitHub Copilot** | [`.github/copilot-instructions.md`](.github/copilot-instructions.md) |

The canonical skill uses progressive disclosure with four focused references under `.agents/skills/river-analysis/references/`:
- [`extraction.md`](.agents/skills/river-analysis/references/extraction.md) — Part 1 Cloud STAC, native River Config vs. YAML, storage modes & mega-corridors
- [`analysis.md`](.agents/skills/river-analysis/references/analysis.md) — Part 2 bank change, custom periods, 29-field morphometrics & fluvial dynamics
- [`forecasting.md`](.agents/skills/river-analysis/references/forecasting.md) — Part 3 coupled ML/Kalman forecasting, CQR corridors, summary tables & 300-DPI plots
- [`troubleshooting.md`](.agents/skills/river-analysis/references/troubleshooting.md) — `doctor`, credentials precedence, GeoPackage `main.` layers, memory/tiling & `GpMessages/` logs

---

## Documentation & Research Index

| Document | Scope |
| :--- | :--- |
| [docs/README.md](docs/README.md) | Documentation hub, architecture flowchart & reading guide |
| [docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md](docs/user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md) | ArcGIS Pro `.pyt` GUI layout, Cloud STAC, River Config, Environments, parameter tuning & CLI guide |
| [docs/api/PYTHON_LIBRARY_GUIDE.md](docs/api/PYTHON_LIBRARY_GUIDE.md) | Open-source `river_analysis` Python API, `river-analysis` CLI & parity matrix |
| [docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md](docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md) | Master technical reference across Parts 1–3, 24-layer GDB contract & known limitations (`D1–D14`) |
| [docs/article/PAPER_1_BANKLINE_EXTRACTION.md](docs/article/PAPER_1_BANKLINE_EXTRACTION.md) | Research manuscript blueprint — Part 1 global river extraction methodology, hyperparameters & continental proof |
| [docs/article/PAPER_2_CHANGE_AND_FORECASTING.md](docs/article/PAPER_2_CHANGE_AND_FORECASTING.md) | Research manuscript blueprint — Part 2 historical change/morphometrics & Part 3 ML migration forecasting |
| [docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md](docs/retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md) | Chronological Architecture Decision Records (`ADR-001`–`ADR-016`) |
| [docs/experiments/EXPERIMENT_LEDGER.md](docs/experiments/EXPERIMENT_LEDGER.md) | Verified ledger of strict-causal ML benchmarks, Before/After hardening proofs, water-mask recipes & continental runs ([`experiment_registry.csv`](docs/experiments/experiment_registry.csv)) |
| [docs/rivers/RIVER_BENCHMARK_COMPENDIUM.md](docs/rivers/RIVER_BENCHMARK_COMPENDIUM.md) | Inventory of Ganga, Brahmaputra–Jamuna, Yangtze, Ucayali & Yamuna `sample_data` ([`river_inventory.yaml`](docs/rivers/river_inventory.yaml)) |

### Scientific Defensibility Audits & Empirical Case-Study Gallery

| Report / Figure | Scope |
| :--- | :--- |
| [docs/audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md](docs/audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md) | Peer-review synthesis, 92-DOI verification scorecard, and Version 1 (Beta) verified resolution & Before/After proof matrix |
| [docs/audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md](docs/audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md) | Part 1 (Tool `1.1`) algorithmic, radiometric, HAND terrain, geomorphic & computational-geometry audit (Verified Fixed in V1) |
| [docs/audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md](docs/audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md) | Part 2 (Tools `2.1`–`2.4`) bankline change statistics, 29 morphometrics, scale-invariance & physical LoD regime audit (Verified Fixed in V1) |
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

Use the categorized parallel test runner so local development stays fast (full non-local suite runs automatically in PR CI — see [`docs/VERSIONING.md`](docs/VERSIONING.md) & [`CODING_STANDARDS.md`](CODING_STANDARDS.md)):

```bash
# Run only test groups matching files you changed locally
python scripts/run_tests.py --affected

# Run the fast unit, docs, I/O, and toolbox checks
python scripts/run_tests.py --group fast

# Run full PR CI matrix in parallel (excludes local-DEM cache tests)
python scripts/run_tests.py --group ci
```

To build the documentation site locally, build release archives, or tidy untracked root clutter safely:
```powershell
python scripts/build_docs_site.py --out _site                                # Static Calcite web docs
python scripts/package_release.py --with-python-dist                         # ArcGIS Pro .zip + .whl + SHA256SUMS
pwsh -NoProfile -File scripts/maintenance/organize_local_assets.ps1          # Dry-run preview (default)
pwsh -NoProfile -File scripts/maintenance/organize_local_assets.ps1 -Execute # Refuses if ArcGISPro/python is active
```

---

## License, Attribution & Citation

**RiverAnalysisTool** is open-source and **commercial use is permitted**, subject to the dual-license terms below:

- **Software & Source Code (`src/`, `scripts/`, `RiverAnalysisTools.pyt`, `tests/`):** Licensed under the **GNU Affero General Public License v3.0 (`AGPL-3.0-only`)** — see [`LICENSE`](LICENSE).
- **Datasets, Documentation, Figures & Benchmarks (`sample_data/`, `rivers/`, `docs/`, `docs_site/`, `outputs/`):** Licensed under **Creative Commons Attribution-ShareAlike 4.0 International (`CC BY-SA 4.0`)** — see [`LICENSE-DATA`](LICENSE-DATA).

### Mandatory Attribution & Modification Disclosure

1. **Attribute Both Tool and Data:** Any publication, report, service, or derivative product using RiverAnalysisTool or its bundled datasets must credit **Raihan Ahmad Khan** and **RiverAnalysisTool** (`https://github.com/korporalK/RiverAnalysisTool` and `https://korporalk.github.io/RiverAnalysisTool/`). See [`NOTICE`](NOTICE) and [`CITATION.cff`](CITATION.cff) for full details and third-party EO/DEM credits.
2. **Disclose & Share Modifications:** Under **AGPL-3.0** (including network/SaaS usage) and **CC BY-SA 4.0**, if you modify the tool or data you must clearly indicate your modifications and share the modified source/data under the same licenses.
3. **Report Changes Upstream:** Please open a Pull Request or submit the [**Report Downstream Modification**](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=downstream_modification.yml) form so improvements can be reviewed and integrated upstream.

### Governance, Support & Community

- **Report an Issue or Request a Feature:** [Open Issue Chooser](https://github.com/korporalK/RiverAnalysisTool/issues/new/choose) ([Bug Report](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=bug_report.yml) · [Feature Request](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=feature_request.yml) · [Docs / Dataset Issue](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=documentation_or_data_issue.yml) · [Methodology Question](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=scientific_question.yml) · [Report Downstream Modification](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=downstream_modification.yml))
- **What Proofs to Attach:** See the [Issue Reporting & Proofs Guide](https://korporalk.github.io/RiverAnalysisTool/support-and-issues.html) (attach redacted `GpMessages/*.log`, `river-analysis doctor` output, screenshots, and minimal configuration).
- **Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md)
- **Security Policy:** [`SECURITY.md`](SECURITY.md) (report vulnerabilities privately—never via public issues)
- **Code of Conduct:** [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)

### How to Cite

See [`CITATION.cff`](CITATION.cff) (also supported directly by GitHub's *Cite this repository* button):

```bibtex
@software{khan2026riveranalysistool,
  author       = {Khan, Raihan Ahmad},
  title        = {RiverAnalysisTool: Unified Fluvial Kinematics, Bankline Extraction & Machine Learning Migration Forecasting Platform},
  version      = {0.1.0},
  year         = {2026},
  url          = {https://github.com/korporalK/RiverAnalysisTool},
  license      = {AGPL-3.0-only}
}
```
