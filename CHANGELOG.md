# Changelog

All notable changes to **RiverAnalysisTool** (`toolbox/RiverAnalysisTools.pyt`, `river_analysis`, and `river-analysis` CLI) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) under the pre-1.0 alpha policy defined in [`docs/VERSIONING.md`](docs/VERSIONING.md).

## [Unreleased]

> **Pre-release notice:** The repository remains at **`0.1.0` Alpha** (see [`docs/VERSIONING.md`](docs/VERSIONING.md)). **`v1.0.0`** is reserved for the final publication release; no version bump or GitHub release has been published yet.

### Added
- **Tool 2.5 — Planform Budget & Braiding (`src/river_analysis/planform.py`, `planform-budget` CLI, `PlanformBudgetAnalyzer` in `.pyt`) (#27):** Added polygon-first wetted/island area budgets, island-excluded effective width, braiding intensity, erosion/accretion/reworking, lateral mobility, annual turnover, and `lod_m` morphological-opening sliver filtering.
- **Anomaly, QA & Hotspot Detection (`src/river_analysis/anomalies.py`, `anomalies` CLI) (#27):** Added QA screening flags (`QA_CROSS_BANK`, `QA_LOW_N`, `QA_OBLIQUE`, `QA_SCALE_K`, `QA_CENSORED`, `QA_SYSTEMIC_SHIFT`), Hamed–Rao Mann–Kendall/Sen trends, gap-broken Getis-Ord `Gi*` (BH-FDR), Pettitt breaks, spatial MAD jumps, and forecast PI exceedances.
- **4-Reach Brahmaputra Analytics Runner & Publication Plot Style:** Added tracked zero-ArcPy `scripts/pipelines/run_brahmaputra_4reach_analytics.py` matching the 30-year 4-reach (`R1–R4`) configuration with parent `Reach_ID` tracking, sensor-pair `Uncy_m` extraction, and duplicate-`POI_ID` guards, plus unified `scripts/paper/fig_style.py` plotting theme for both manuscripts.
- **Closed-Loop AIMD & Two-Stage Pipelined Orchestrator (`_resources.py`, `_orchestrator.py`) (#24):** Added adaptive memory/provider AIMD throttling and two-stage pipelined STAC + vector corridor processing.
- **Full 9-Step Intermediate Layer Emission (#25):** Emits all 9-Step intermediate extraction layers with deduplication and multi-year support.
- **Global `exclude_months`, Dynamic Epoch Dates & Wetted Terminology (#26):** Added `--exclude-months` seasonal filtering (monsoon/ice/bimodal rain windows), dynamic median scene acquisition `Date` stamps, and aligned bank-to-bank wetted width terminology (`Normal_Wetted_Width_m`).
- **Unified `data/` Layout, Drive Pack Installer & 30-Year STAC Runner (#20, #22):** Consolidated raw imagery/DEM caches under `data/`, added `scripts/install_data_pack.py`, scaled the resumable 1996–2025 Landsat/Sentinel-2 STAC pipeline, and improved polygon splicing and Tool 2.1 transects.
- **Documentation Consolidation (`docs/`) (#19):** Removed obsolete Creator Guide PDF/ATBX docs, duplicate guides, personal-path logs, and superseded pre-refactor plans; organized ADRs into `docs/adr/` and historical manuscript/audit archives into `docs/research/`.
- **Agent Operations & Plain-Language Policy (#18):** Added concise agent runbook (`docs/agents/operations.md`), streamlined `AGENTS.md` / `CLAUDE.md` routers, and enforced plain-language documentation rules in `CODING_STANDARDS.md`.
- **Co-Author Attribution (#18):** Attributed **Aadil Hamid Ganie** alongside **Raihan Ahmad Khan** across `CITATION.cff`, `pyproject.toml`, `NOTICE`, `LICENSE-DATA`, `README.md`, toolbox metadata, and docs site.
- **Directory Organization (#17):** Moved ArcGIS Pro toolbox files into `toolbox/` and organized `scripts/` into `arcpy_engines/`, `pipelines/`, and `dev/` while keeping `src/river_analysis/` zero-ArcPy (`24` modules, `11` Click CLI commands, `8` ArcGIS Pro `.pyt` tools).
- **Tooling & Contributor Docs:** Added `CONTEXT.md`, `CODING_STANDARDS.md`, `docs/agents/` GitHub issue-tracking guides, and updated `CLAUDE.md`/`AGENTS.md`.
- **Alpha Versioning Policy (`docs/VERSIONING.md`):** Synced all manifests, metadata, and generated docs dynamically to `0.1.0` Alpha.
- **Docs Icons, Favicon, Readability & Diagrams:** Fixed all 28 SVG icons in `docs_site/content/icons.json`, added `favicon.svg`, improved WCAG 2.1 AA accessibility, pinned code-block copy buttons, refined typography and wrapping, removed jargon across docs and tooltips, and redesigned all workflow diagrams.
- **Categorized & Parallel Test Suite:** Added pytest markers, `scripts/run_tests.py` (`--group`, `--affected`, `--workers`), and parallel full-suite PR checks in CI.

### Changed & Fixed
- **Forecasting Hardening & Skill Benchmarks (#27 + Audit Fixes):** Expanded Tool 3.1 to 8 base + 2 extended models (including `Zero-Change Persistence`, `CMZ Historical Envelope (HMZ)`, `Conformal Quantile (CQR)`, and `EKF-Hybrid`) with `Skill_Score_vs_ZeroChange` and `forecast_diagnostics.json`. Added isotonic (non-decreasing) CQR intervals across ascending forecast horizons, isolated single-step (`dt <= 1.25 yr`) `horizon_bins` and per-bin `sigma_w_cal` to fix the `2050` dip and `2026` vs. holdout RMSE pooling gap, enabled automatic `Zero-Change Persistence` fallback (`apply_persistence_fallback=True`) when holdout `Skill_Score_vs_ZeroChange <= 0`, and added `Horizon_Tier` gating (`<=2050` primary vs. `>2050` exploratory).
- **Sensor-Pair `LoD_m` & Cross-Reach ID Isolation (Audit Fixes):** Added `compute_sensor_pair_lod_m(u1, u2, lod_multiplier)` (`41.58 m` L–L, `35.33 m` L–S2, `27.72 m` S2–S2 at `1.96×`), parent `reach_label` tracking in `analyze_planform_budget`, and `reach_prefix` in `anomalies.py` to prevent cross-reach `POI_ID`/`Reach_ID` collisions.
- **Version Single Source of Truth (Audit Fix):** Updated `river_analysis.__version__` and `_logging._probe_module()` to read `pyproject.toml` `[project].version` directly so `river-analysis doctor` reports `0.1.0` accurately even with stale site-packages metadata.
- **Post-Splice Tentacle Excision & Wetted Terminology Cleanup (Audit Fixes):** Wired `excise_utm_tentacles` + crossing repair into `splice_corridor_chunks()`, and replaced remaining `"V1 Bankfull"` display labels in `experiments/global_v1_full_rivers/scripts/` with `"Wetted Envelope LB-RB"`.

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
