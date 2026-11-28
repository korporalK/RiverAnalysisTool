# Repository Structure and Local Data Layout

**Purpose:** Authoritative map of where source code, Python library modules, ArcGIS Pro toolbox files, river configurations, tests, documentation, and large untracked datasets live on `padawan`.  
**Audience:** Developers, reviewers, and automated tooling maintainers.

---

## 1. Tracked Repository Layout

```text
RiverAnalysisTool/
├── pyproject.toml                          # PEP 621 package metadata for `river-analysis` & `river-analysis` CLI
├── RiverAnalysisTools.pyt                  # Master ArcGIS Pro Python Toolbox (8 tools in 3 toolset categories)
├── RiverAnalysisTools.pyt.xml              # Master toolbox help XML
├── RiverAnalysisTools.<Tool>.pyt.xml       # 8 synchronized per-tool XMLs (85 documented parameters)
├── README.md                               # Project overview, dual-interface quickstart & test instructions
├── LICENSE                                 # Apache 2.0 license
├── environment.yml / requirements.txt      # Conda & pip dependency manifests
├── .gitignore                              # Exclusions for local .gdb/.tif/.aprx/.lyrx, caches & secrets
│
├── src/
│   └── river_analysis/                     # Zero-ArcPy open-source Python library (18 modules)
│       ├── __init__.py                     # Top-level API re-exports (11 public symbols)
│       ├── __main__.py / cli.py            # Click CLI (`river-analysis`, 9 subcommands)
│       ├── config.py                       # Declarative YAML schema & validator (`RiverConfig`)
│       ├── credentials.py                  # Multi-provider credential resolver & secret redaction (`CredentialsConfig`)
│       ├── crs.py                          # Dynamic UTM zone transformer & DEM flow-direction check
│       ├── io.py                           # Open-source GDAL/OGR + Shapely I/O (.gpkg, .gdb, .shp, .geojson)
│       ├── datum.py                        # Stage 0: WorldCover Dijkstra static datum & 500 m stations
│       ├── _stac_ingest.py                 # Track 1 Sentinel-2 STAC, Landsat infill & Stage 3 Otsu hysteresis
│       ├── _terrain.py                     # Copernicus GLO-30 DEM fetch, valley confinement & HAND relief
│       ├── _polygon_engine.py              # Pure-Python 9-step polygon-first vector topology engine
│       ├── extraction.py                   # Tool 0b: Unified extractor (`nogee_stac`, `m2m_download`, `gee`, `local_tiles`)
│       ├── change.py                       # Tools 1 & 2: PAEK smoothing, non-crossing transects, DSAS & 500 m migration
│       ├── morphometrics.py                # Tool 3: 29 morphodynamic & kinematic fields (`pivot_table` multi-hit safe)
│       ├── dynamics.py                     # Tool 4: Fluvial regime, stability hazard & mechanism classifier
│       ├── forecasting.py                  # Tool 5: 6-model hindcast, coupled C+/-W/2 horizons & `strict_causal_features`
│       ├── reporting.py                    # Tool 6: Dynamic 5 summary tables & 8 300-DPI PNG plots
│       └── pipeline.py                     # End-to-end `RiverPipeline` facade
│
├── scripts/                                # Pipeline runners, ArcGIS/CLI wrappers & core helpers
│   ├── __init__.py
│   ├── generate_river_static_datum.py      # Stage 0 CLI builder (`RIVER_SPECS`, WorldCover + DEM)
│   ├── run_nogee_corridor.py               # Track 1 (Zero-GEE) parallel corridor runner
│   ├── gee_river_exporter.py / generate_gee_script.py / RiverInputExport_*.js
│   ├── extract_corridor_full_9step.py      # Approved 9-step whole-corridor engine -> 24-layer FileGDB
│   ├── run_corridor_tile_extraction.py     # Fixed-datum 500 m multi-year migration kinematics CLI
│   ├── join_full_corridor_banklines.py     # Dynamic UTM tentacle gate & N-tile bankline splicer
│   ├── validate_global_banklines_qa.py / validate_banklines.py
│   ├── run_toolbox_cli.py                  # Dual-mode CLI exposing all 8 ArcGIS Pro tools
│   ├── update_toolbox_metadata.py          # Synchronizes all 9 `.pyt.xml` help files from `RiverAnalysisTools.pyt`
│   ├── build_documentation.py / package_release.py / setup_environment.py / setup_env.bat
│   ├── utils_config.py / utils_crs.py / utils_arcpy_shim.py
│   ├── RiverBodyExtractor.py / RiverAnalysisTool.py / CustomPeriodChangeCalculator.py
│   ├── BanklineMorphometrics.py / ChannelDynamicsCalculator.py / RiverMigrationForecaster.py
│   ├── RiverSummaryStatistics.py / ModelInsightPlotter.py / TopographicConstraint.py
│   ├── FluvialChannelClassifier.py / DEMManager.py / satellite_downloader.py
│   ├── export_intermediate_layers.py / merge_ganga_annual_banks.py / fuse_ganga_2022_reach.py
│   ├── api_credentials.json.example        # Tracked template (copy outside git or keep local `scripts/api_credentials.json`)
│   ├── nogee_pipeline/                     # Modular Stage 1-4 scripts (`stage01`..`stage04`, `run_nogee_pipeline.py`)
│   └── maintenance/
│       ├── organize_local_assets.ps1       # Safe `-DryRun` / `-Execute` root clutter archiver
│       └── generate_doc_charts.py          # Reproducible 300-DPI chart builder from on-disk outputs
│
├── rivers/                                 # Declarative river datums & YAML configs (4 continental rivers)
│   └── <river_id>/
│       ├── config.yaml
│       ├── negative_control_masks.geojson
│       └── centerline/
│           ├── <river>_centerline_wgs84.geojson
│           └── <river>_stations_500m.geojson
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
│   ├── test_toolbox_metadata_and_validation.py # 85-param XML parity, GPStringHidden & CLI validation
│   ├── test_pylib_vs_toolbox_parity.py     # Head-to-head pure `river_analysis` (.gpkg) vs `.pyt` (.gdb) parity
│   ├── test_international_rivers_9step.py  # Yangtze (`688540c` + Gezhouba weld) & Ucayali 9-step QA
│   ├── test_brahmaputra_static_datum.py / test_dual_track_9step.py / test_phase6_phase7_extractions.py
│   ├── test_nogee_pipeline.py / test_utils_config.py / test_utils_crs.py / test_benchmark_parity.py
│   └── toolbox_legacy/                     # Legacy ArcGIS toolbox unit & sensitivity test suites
│
├── docs/                                   # Consolidated documentation hub
│   ├── README.md                           # Documentation hub & reading order
│   ├── REPO_STRUCTURE_AND_DATA_LAYOUT.md   # This layout specification
│   ├── PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md
│   ├── GANGA_2022_PARITY_CERTIFICATION.md / GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md / GEE_PARTNER_TIER_APPLICATION.md
│   ├── api/                                # `PYTHON_LIBRARY_GUIDE.md`
│   ├── architecture/                       # Rules, heuristics & unified fluvial contracts
│   ├── article/                            # `RESEARCH_ARTICLE_FOUNDATION.md`
│   ├── benchmarks/                         # `benchmark_model_comparison.csv`, `data_scaling_curves.csv`
│   ├── developer/                          # Creator guide & forecasting specification
│   ├── experiments/                        # `EXPERIMENT_LEDGER.md` & `experiment_registry.csv`
│   ├── figures/                            # User-guide & generated summary figures (`doc_01`..`doc_04`)
│   ├── legacy/                             # Historical v1 manuals & LaTeX source
│   ├── plan/                               # Early audit & improvement plan
│   ├── retrospective/                      # `PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md`
│   ├── rivers/                             # `RIVER_BENCHMARK_COMPENDIUM.md` & `river_inventory.yaml`
│   └── user_guide/                         # `ARCGIS_PRO_TOOLBOX_GUIDE.md`, `RiverAnalysisTools_UserGuide_v2.*`, `convert_user_guide.py`
│
└── experiments/                            # Archived diagnostic scripts & outputs excluded from pytest
    ├── conftest.py                         # `collect_ignore = ["diagnostics"]`
    └── diagnostics/                        # 122 archived one-off reach scripts & diagnostic CSVs (`README.md`)
```

---

## 2. Untracked Local Data, Caches & Archived Clutter

Heavy binary geospatial datasets, machine-local ArcGIS Pro projects, and secret files remain gitignored in predictable locations:

| Path Pattern | Purpose | Tracked? |
| :--- | :--- | :--- |
| `data/<river_id>/<year>/` | GEE multispectral tiles & per-year DEM VRTs (`dem/`) | No |
| `data_nogee/<river_id>/<year>/` | Zero-GEE STAC COG composites, 10-band stacks & Landsat infills | No |
| `DEM_Cache/` | Shared Copernicus GLO-30 DEM tiles and regional VRT mosaics | No |
| `tile_cache/` | Temporary STAC/raster download and resampling cache | No |
| `outputs/<river_id>/<year>/*.gdb` | Heavy intermediate and final 24-layer File Geodatabases | No |
| `outputs/**/tables/*.{csv,json}` & `outputs/figures/*.png` | Lightweight QA reports, segment tables, parity metrics & proof figures | **Yes** |
| `local_archive/` | Archived legacy root `.gdb`s, `.tif`s, `.aprx`/`.lyrx`, `river_inputs-*`, backups & scratch PNGs | No |
| `scratch/`, `dev_tools/` | Scratch rasters and ad-hoc diagnostic workspaces | No |
| `River_Migration.aprx` | Active local ArcGIS Pro project (ignored by `.gitignore`) | No |
| `scripts/api_credentials.json` | Private USGS M2M / Copernicus CDSE credentials | **Never tracked** |

---

## 3. Keeping the Root Clean (`organize_local_assets.ps1`)

Use [`scripts/maintenance/organize_local_assets.ps1`](../scripts/maintenance/organize_local_assets.ps1) whenever stray root `.gdb`, `.tif`, `.aprx`, or backup files accumulate during ArcGIS Pro sessions:

```powershell
# Preview planned moves without modifying anything (default mode):
pwsh -NoProfile -File scripts/maintenance/organize_local_assets.ps1

# Close ArcGIS Pro and Python processes first, then archive:
pwsh -NoProfile -File scripts/maintenance/organize_local_assets.ps1 -Execute
```

The script refuses `-Execute` if any `ArcGISPro`, `python`, or `pythonw` process is running, and skips all git-tracked files, `scripts/api_credentials.json`, `.venv*/`, `rivers/`, `sample_data/`, `data/`, `data_nogee/`, `DEM_Cache/`, and `outputs/`.
