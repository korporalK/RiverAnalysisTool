# Repository Structure and Local Data Layout

**Purpose:** Authoritative map of where source code, Python library modules, ArcGIS Pro toolbox files, river configurations, archived legacy comparisons, tests, documentation, and large untracked datasets live on `padawan`.  
**Audience:** Developers, researchers preparing Articles 1 & 2, and automated tooling maintainers.

---

## 1. Tracked Repository Layout

```text
RiverAnalysisTool/
├── pyproject.toml                          # PEP 621 package metadata for `river-analysis` & CLI
├── README.md                               # Project overview, 3-Part workflow & quickstart
├── LICENSE                                 # GNU AGPL-3.0 license (code & toolbox)
├── LICENSE-DATA                            # CC BY-SA 4.0 license (data, docs & figures)
├── NOTICE                                  # Attribution & modification disclosure notice
├── CITATION.cff                            # Machine-readable software & data citation
├── CONTRIBUTING.md / SECURITY.md           # Contribution workflow & security reporting policy
├── environment.yml / requirements.txt      # Conda & pip dependency manifests
├── .gitignore                              # Exclusions for local .gdb/.tif/.aprx/.lyrx, caches & secrets
│
├── toolbox/                                # ArcGIS Pro Python Toolbox bundle (add from Catalog -> Add Toolbox)
│   ├── RiverAnalysisTools.pyt              # Master ArcGIS Pro Python Toolbox (3 Parts / 7 Tools: 1.1, 2.1-2.4, 3.1-3.2)
│   ├── RiverAnalysisTools.pyt.xml          # Master toolbox help XML
│   └── RiverAnalysisTools.<Tool>.pyt.xml   # 7 synchronized per-tool XMLs
│
├── src/
│   └── river_analysis/                     # Zero-ArcPy open-source Python library (18 modules)
│       ├── __init__.py                     # Top-level API re-exports
│       ├── __main__.py / cli.py            # Click CLI (`river-analysis`, Part 1 extract -> Part 3 summarize)
│       ├── config.py                       # Declarative YAML schema & validator (`RiverConfig`)
│       ├── credentials.py                  # Sentinel-2/Landsat credential resolver & secret redaction
│       ├── crs.py                          # Dynamic UTM zone transformer & DEM flow-direction check
│       ├── io.py                           # Open-source GDAL/OGR + Shapely I/O (.gpkg, .gdb, .shp, .geojson)
│       ├── _tiling.py                      # Pure geometric guide-polyline corridor tiling
│       ├── _stac_ingest.py                 # Sentinel-2 STAC, Landsat void-infill & Stage 3 Otsu hysteresis
│       ├── _terrain.py                     # Optional Copernicus GLO-30 DEM fetch, valley confinement & HAND relief
│       ├── _polygon_engine.py              # Pure-Python 9-step polygon-first vector topology engine
│       ├── extraction.py                   # Tool 1.1: Polygons, Left/Right banks & centerlines (nogee_stac/m2m/local)
│       ├── change.py                       # Tools 2.1 & 2.2: PAEK smoothing, non-crossing transects, migration rates & custom periods
│       ├── morphometrics.py                # Tool 2.3: 29 morphodynamic & kinematic fields
│       ├── dynamics.py                     # Tool 2.4: Fluvial regime, stability hazard & mechanism classifier
│       ├── forecasting.py                  # Tool 3.1: 6-model hindcast, coupled C+/-W/2 horizons & `strict_causal_features`
│       ├── reporting.py                    # Tool 3.2: Dynamic 5 summary tables & 8 300-DPI PNG plots
│       └── pipeline.py                     # End-to-end `RiverPipeline` facade
│
├── scripts/                                # User helpers at root + organized runtime/pipeline/dev subpackages
│   ├── setup_env.bat / setup_environment.py # One-click ArcGIS Pro environment setup helpers
│   ├── run_toolbox_cli.py                  # Dual-mode CLI exposing all 7 ArcGIS Pro tools (1.1..3.2)
│   ├── api_credentials.json.example        # Tracked template (copy outside git; never commit secrets)
│   ├── arcpy_engines/                      # ArcGIS Pro tool fallback engines, ArcPy shim & CRS/corridor utilities
│   │   ├── utils_config.py / utils_crs.py / utils_corridor.py / utils_arcpy_shim.py
│   │   ├── RiverBodyExtractor.py / RiverAnalysisTool.py / CustomPeriodChangeCalculator.py
│   │   ├── BanklineMorphometrics.py / ChannelDynamicsCalculator.py / RiverMigrationForecaster.py
│   │   ├── RiverSummaryStatistics.py / ModelInsightPlotter.py / TopographicConstraint.py
│   │   └── DEMManager.py / satellite_downloader.py
│   ├── pipelines/                          # Standalone multi-reach & 9-step extraction/splicing runners
│   │   ├── run_nogee_corridor.py / run_corridor_tile_extraction.py / extract_corridor_full_9step.py
│   │   ├── join_full_corridor_banklines.py / export_intermediate_layers.py
│   │   ├── validate_global_banklines_qa.py / validate_banklines.py
│   │   └── nogee_pipeline/                 # Modular Stage 1-4 scripts (`stage01`..`stage04`, `run_nogee_pipeline.py`)
│   └── dev/                                # Contributor build, docs, metadata sync, packaging & test scripts
│       ├── update_toolbox_metadata.py      # Synchronizes all 8 `.pyt.xml` help files in `toolbox/`
│       ├── build_docs_site.py / package_release.py / run_tests.py
│       └── maintenance/                    # `organize_local_assets.ps1`, chart & benchmark generators
│
├── rivers/                                 # User-style sample guide polylines & multi-regime YAMLs (4 rivers)
│   └── <river_id>/
│       ├── config.yaml
│       ├── negative_control_masks.geojson
│       └── centerline/
│           └── <river>_centerline_wgs84.geojson
│
├── sample_data/                            # Packaged 4-epoch Yamuna reach (`EPSG:32643`, 2013-2022)
│
├── outputs/                                # Tracked lightweight QA tables, migration CSV/GeoJSON & figures
│   ├── figures/*.png                       # Continental & diagnostic verification figures
│   ├── tables/*.csv                        # Cross-river parity & remediation CSVs
│   └── <river_id>/
│       ├── <year>/tables/*.{csv,json}      # Per-year QA & segment summaries
│       └── migration_<y1>_<y2>/*.{csv,json,geojson}
│
├── tests/                                  # Unified automated test root (`pytest`)
│   ├── test_pylib_zero_arcpy.py            # AST zero-ArcPy, credentials & GPKG/GDB end-to-end tests
│   ├── test_toolbox_metadata_and_validation.py # 7-tool XML parity, GPStringHidden & CLI validation
│   ├── test_pylib_vs_toolbox_parity.py     # Head-to-head pure `river_analysis` (.gpkg) vs `.pyt` (.gdb) parity
│   ├── test_international_rivers_9step.py  # Yangtze (`688540c` + Gezhouba weld) & Ucayali 9-step QA
│   ├── test_brahmaputra_static_datum.py / test_dual_track_9step.py / test_phase6_phase7_extractions.py
│   ├── test_nogee_pipeline.py / test_utils_config.py / test_utils_crs.py / test_benchmark_parity.py
│   └── toolbox_legacy/                     # Legacy ArcGIS toolbox unit & sensitivity test suites
│
├── docs_site/                              # Esri Calcite static web documentation theme, CSS, JS, SVG icons & tool_meta.json
│
├── .agents/ & .claude/ & .github/          # Cross-agent skill modules, Copilot rules, PR/issue templates & CI/Pages/Release workflows
│   ├── .agents/skills/river-analysis/      # Canonical AI coding agent skill + 4 focused reference guides
│   └── .github/workflows/                  # `docs.yml` (Pages), `ci.yml` (PR/push validation), `release.yml` (GitHub Releases + optional PyPI)
│
├── docs/                                   # Consolidated technical archive, audits & figures
│   ├── README.md                           # Hub & 3-Part / 2-Article overview
│   ├── REPO_STRUCTURE_AND_DATA_LAYOUT.md   # This layout specification
│   ├── PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md
│   ├── GANGA_2022_PARITY_CERTIFICATION.md / GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md / GEE_PARTNER_TIER_APPLICATION.md
│   ├── api/                                # `PYTHON_LIBRARY_GUIDE.md`
│   ├── architecture/                       # Rules, heuristics & unified fluvial contracts
│   ├── article/                            # `RESEARCH_ARTICLE_FOUNDATION.md`, `PAPER_1_BANKLINE_EXTRACTION.md`, `PAPER_2_CHANGE_AND_FORECASTING.md`
│   ├── audit/                              # Scientific defensibility audits & empirical case studies
│   ├── benchmarks/                         # `benchmark_model_comparison.csv`, `data_scaling_curves.csv`, V1 before/after JSON/CSVs
│   ├── developer/                          # Creator guide & forecasting specification
│   ├── experiments/                        # `EXPERIMENT_LEDGER.md` & `experiment_registry.csv`
│   ├── figures/                            # Generated architecture & summary figures (`doc_00`..`doc_04`) + insight plots (`01`..`08`)
│   ├── plan/                               # Early audit & improvement plan
│   ├── retrospective/                      # `PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md`
│   ├── rivers/                             # `RIVER_BENCHMARK_COMPENDIUM.md` & `river_inventory.yaml`
│   └── user_guide/                         # `ARCGIS_PRO_TOOLBOX_GUIDE.md` (web docs published at https://korporalk.github.io/RiverAnalysisTool/)
│
└── experiments/                            # Archived experimental/legacy code excluded from pytest & active pipeline
    ├── conftest.py                         # `collect_ignore = ["diagnostics"]`
    ├── diagnostics/                        # 122 archived one-off reach scripts & diagnostic CSVs (`README.md`)
    └── legacy/                             # Retired Stage 0 WorldCover datum, GEE comparison track, unused modules & Ganga splices
        ├── stage0_worldcover_datum/        # Archived `generate_river_static_datum.py`
        ├── gee_comparison/                 # Archived `gee_river_exporter.py`, `generate_gee_script.py`, `RiverInputExport_*.js`
        ├── unused_modules/                 # Archived unwired `FluvialChannelClassifier.py`
        └── ganga_oneoffs/                  # Archived `merge_ganga_annual_banks.py`, `fuse_ganga_2022_reach.py`
```

---

## 2. Untracked Local Data, Caches & Archived Clutter

Heavy binary geospatial datasets, machine-local ArcGIS Pro projects, and secret files remain gitignored in predictable locations:

| Path Pattern | Purpose | Tracked? |
| :--- | :--- | :--- |
| `data/<river_id>/<year>/` | Pre-exported multispectral reference tiles & per-year DEM VRTs (`dem/`) | No |
| `data_nogee/<river_id>/<year>/` | Sentinel-2 STAC COG composites, 10-band stacks & Landsat infills | No |
| `DEM_Cache/` | Optional Copernicus GLO-30 DEM tiles and regional VRT mosaics | No |
| `tile_cache/` | Temporary STAC/raster download and resampling cache | No |
| `outputs/<river_id>/<year>/*.gdb` | Heavy intermediate and final 24-layer File Geodatabases | No |
| `outputs/**/tables/*.{csv,json}` & `outputs/figures/*.png` | Lightweight QA reports, segment tables, parity metrics & proof figures | **Yes** |
| `local_archive/` | Archived legacy root `.gdb`s, `.tif`s, `.aprx`/`.lyrx`, `river_inputs-*`, backups & scratch PNGs | No |
| `scratch/`, `dev_tools/` | Scratch rasters and ad-hoc diagnostic workspaces | No |
| `River_Migration.aprx` | Active local ArcGIS Pro project (ignored by `.gitignore`) | No |
| `scripts/api_credentials.json` | Private USGS M2M / Copernicus CDSE credentials | **Never tracked** |

---

## 3. Keeping the Root Clean (`organize_local_assets.ps1`)

Use [`scripts/dev/maintenance/organize_local_assets.ps1`](../scripts/dev/maintenance/organize_local_assets.ps1) whenever stray root `.gdb`, `.tif`, `.aprx`, or backup files accumulate during ArcGIS Pro sessions:

```powershell
# Preview planned moves without modifying anything (default mode):
pwsh -NoProfile -File scripts/dev/maintenance/organize_local_assets.ps1

# Close ArcGIS Pro and Python processes first, then archive:
pwsh -NoProfile -File scripts/dev/maintenance/organize_local_assets.ps1 -Execute
```

The script refuses `-Execute` if any `ArcGISPro`, `python`, or `pythonw` process is running, and skips all git-tracked files, `scripts/api_credentials.json`, `.venv*/`, `toolbox/`, `docs_site/`, `rivers/`, `sample_data/`, `data/`, `data_nogee/`, `DEM_Cache/`, and `outputs/`.
