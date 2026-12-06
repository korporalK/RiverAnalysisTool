# Changelog

All notable changes to **RiverAnalysisTool** (`toolbox/RiverAnalysisTools.pyt`, `river_analysis`, and `river-analysis` CLI) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) under the pre-1.0 alpha policy defined in [`docs/VERSIONING.md`](docs/VERSIONING.md).

## [Unreleased]

### Added
- **Documentation Consolidation (`docs/`):** Removed obsolete Creator Guide PDF/ATBX docs, duplicate guides, personal-path logs, and superseded pre-refactor plans; organized ADRs into `docs/adr/` and manuscript/audit archives into `docs/research/`.
- **Agent Operations & Plain-Language Policy:** Added concise agent runbook (`docs/agents/operations.md`), streamlined `AGENTS.md` / `CLAUDE.md` routers, and enforced plain-language documentation rules in `CODING_STANDARDS.md`.
- **Co-Author Attribution:** Attributed **Aadil Hamid Ganie** alongside **Raihan Ahmad Khan** across `CITATION.cff`, `pyproject.toml`, `NOTICE`, `LICENSE-DATA`, `README.md`, toolbox metadata, and docs site.
- **Directory Organization:** Moved ArcGIS Pro toolbox files into `toolbox/` and organized `scripts/` into `arcpy_engines/`, `pipelines/`, and `dev/` while keeping `src/river_analysis/` zero-ArcPy.
- **Tooling & Contributor Docs:** Added `CONTEXT.md`, `CODING_STANDARDS.md`, `docs/agents/` GitHub issue-tracking guides, and updated `CLAUDE.md`/`AGENTS.md`.
- **Alpha Versioning Policy (`docs/VERSIONING.md`):** Synced all manifests, metadata, and generated docs dynamically to `0.1.0` Alpha.
- **Docs Icons, Favicon, Readability & Diagrams:** Fixed all 28 SVG icons in `docs_site/content/icons.json`, added `favicon.svg`, improved WCAG 2.1 AA accessibility, pinned code-block copy buttons, refined typography and wrapping, removed jargon across docs and tooltips, and redesigned all workflow diagrams.
- **Categorized & Parallel Test Suite:** Added pytest markers, `scripts/run_tests.py` (`--group`, `--affected`, `--workers`), and parallel full-suite PR checks in CI.

---

## [0.1.0] - 2026-12-06 (Alpha)

Initial unified alpha release delivering **100% mathematical and schema parity** across the ArcGIS Pro Python Toolbox (`RiverAnalysisTools.pyt`), zero-ArcPy open-source Python library (`river_analysis`), headless CLI (`river-analysis`), and cross-agent AI Skills package.

### Added
- **End-to-End River Analysis Workflow (`RiverBodyExtractor` through `RiverSummaryStatistics`):**
  - **Part 1 — Bankline, Polygon & Centerline Extraction (`Tool 1.1: RiverBodyExtractor`):** Metric-projected (`dynamic_utm`) 9-Step Polygon-First Corridor Engine extracting annual River Polygons (preserving large islands), non-crossing Left/Right Banklines, and medial-axis Centerlines (`is_simple == True`, `0` cross-bank intersections), with optional Copernicus GLO-30 flow-conditioned HAND topographic valley-wall barriers (`use_dem_barrier=False` by default).
  - **Part 2 — Historical Change & Morphometric Analysis (`Tools 2.1–2.4`):**
    - `2.1 RiverBankChangeAnalysis`: Automatic `EPSG:3857 -> UTM` reprojection, complementary L/R epoch pairing, scale-invariant width-scaled baselines, strictly non-crossing orthogonal transects, and bankline migration statistics (`NBM`, `EPR`, `LRR`, `WLR` with true `m/yr` weighted standard errors).
    - `2.2 CustomPeriodChangeCalculator`: Event-driven custom sub-period and pairwise `NBM`/`EPR`/physical `LoD` change rates with unified multi-hit Omega disambiguation.
    - `2.3 BanklineMorphometricsCalculator`: 29 scale-invariant morphodynamic & kinematic fields including spline curvature, `Normal_Width_m`, Hickin–Nanson $R_c/W$, upstream/downstream spatial lags, and true signed lateral migration asymmetry.
    - `2.4 ChannelDynamicsCalculator`: Physical Level-of-Detection (`LoD`) 14-regime fluvial dynamics classification and 5-tier bank stability hazard scoring.
  - **Part 3 — Channel Migration Forecasting & Visual Insights (`Tools 3.1–3.2`):**
    - `3.1 RiverMigrationForecaster`: Strictly causal (`strict_causal_features=True`) coupled Centerline + Log-Width ($C \pm W/2$) ML & Kinematic Kalman Filter benchmarking (`Persistence`, `Ridge`, `Random Forest`, `HistGBR`, `Kinematic Kalman Filter`, `MLP`), bilateral L+R / Polygon IoU evaluation, 5-fold Spatio-Temporal Blocked Cross-Validation, Conformalized Quantile Regression (`CQR`) anisotropic 95% setback corridors, and 3-tier risk zoning.
    - `3.2 RiverSummaryStatistics`: 5 summary tables and 8 diagnostic figures (300 DPI).
- **Zero-ArcPy Open-Source Python Library (`src/river_analysis/`) & Headless CLI (`river-analysis`):**
  - Pure open-source geospatial stack (`osgeo.ogr`/`osr`, `shapely`, `pyproj`, `scipy`, `pandas`, `scikit-learn`, `matplotlib`, `click`) reading and writing GeoPackage (`.gpkg`), OpenFileGDB (`.gdb`), Shapefile, GeoJSON, and CSV.
  - High-level `RiverPipeline` orchestrator (`extract`, `analyze_change`, `custom_period_change`, `morphometrics`, `dynamics`, `forecast`, `summarize`, `run_post_extraction_suite`).
  - Grouped Click CLI (`river-analysis`) covering every extraction, analysis, and forecasting command plus `doctor` and `check-credentials`.
- **Zero-Login Cloud STAC Imagery Streaming:**
  - Default `Cloud STAC (Sentinel-2 & Landsat)` backend streaming 10 m Sentinel-2 L2A COGs from Element 84 Earth Search (AWS Open Data) with automatic 30 m Landsat-8/9 C2 L2 cloud/void infill from Microsoft Planetary Computer via anonymous SAS tokens.
  - Alternative `Direct Download (Copernicus CDSE + USGS M2M)` and 100% offline `Local Imagery Folder` modes with hierarchical credential resolution and `GPStringHidden` / `***REDACTED***` secret masking.
- **Native River Configuration (No YAML Required + Optional Reusable YAML):**
  - First-class seasonal window (`season_start`, `season_end`), `max_cloud_cover_pct`, adaptive Otsu rails (`otsu_rail_min`, `otsu_rail_max`), `exclusion_polygons`, and `min_channel_clearance_m` controls across ArcGIS Pro GUI, CLI, and Python API, plus one-step `export_config_yaml` export and YAML reload with inline override precedence.
- **Expanded-by-Default ArcGIS Pro GUI & Synchronized Metadata:**
  - All essential parameters promoted to top-level (`category=None`) across all tools; optional/expert groups (`River Configuration (Optional)`, `Advanced Options`, `API Credentials (Optional)`) cleanly collapsed by default.
  - 8 synchronized `RiverAnalysisTools*.pyt.xml` metadata files with full HTML tooltips, explicit ValueList option explanations, valid ranges, defaults, and examples.
- **ArcGIS Pro Environments Support:**
  - Tools honor `workspace` and `scratchGDB`; vector-writing tools honor `overwriteOutput` and `outputCoordinateSystem`; Tool `1.1` honors `parallelProcessingFactor` when CPU Cores is `-1`; raster/extent environments (`extent`, `mask`, `cellSize`, `snapRaster`) are explicitly documented as ignored because corridor extent and native sensor resolution are managed automatically.
- **Structured Logging & Pre-Flight Diagnostics (`river-analysis doctor`):**
  - Centralized `river_analysis` logger with `--log-level`, `--log-file`, automatic per-run `GpMessages/<ToolName>_*.log` trace logs in ArcGIS Pro, and `river-analysis doctor [--check-network] [--json]` pre-flight verification.
- **AI Coding Agent Skills:**
  - Skill files for Antigravity (`.agents/skills/river-analysis/`), OpenAI Codex (`AGENTS.md`), Claude Code (`CLAUDE.md` + `.claude/skills/river-analysis/SKILL.md`), and GitHub Copilot (`.github/copilot-instructions.md`).
- **Centralized Esri Calcite / ArcGIS Pro Documentation Website:**
  - Pure-Python static documentation site generator (`scripts/build_docs_site.py`) auto-parsing `RiverAnalysisTools.pyt` and all 8 `RiverAnalysisTools*.pyt.xml` files with GitHub Pages deployment (`.github/workflows/docs.yml`).

### Fixed (Version 1 Scientific Defensibility Hardening)
- Eliminated Web Mercator area/length distortion in Part 1 (`Brahmaputra +26.15% -> 0.0%`, `Yangtze +35.88% -> 0.0%`) and Part 2 (`45°N +41.72% -> 0.0%`) via continuous metric `dynamic_utm` execution.
- Fixed Sentinel-2 BOA `-0.1` double-subtraction, separated bilinear optical vs. nearest-neighbor QA resampling, wired `water_index_method` & `trim_km`, removed hardcoded `10.5 km` / `2 km²` / `40 m` snap caps, and preserved Step 3 islands in `Annual_River_Polygons`.
- Fixed `WLR_SE` weighted variance formula to true `m/yr`, fractional-date `EPR` bias (`+33.38% -> 0.0%`), 2-epoch `Accel_C` / `LRR_R2` NaN guards, signed lateral `Asymmetry_Ratio`, and Tool `2.1` vs `2.2` multi-hit Omega disambiguation (`147.01 m -> 0.0 m`).
- Enforced `strict_causal_features=True` by default in Part 3, eliminated the hardcoded `100 m` mega-river width floor (`40 m` river `+150% -> 0.0%` width inflation), replaced capped forecast uncertainty with growing CQR horizons (`95.01%` empirical coverage on Ghaghra), and removed all synthetic `np.random` mocks from reporting.
