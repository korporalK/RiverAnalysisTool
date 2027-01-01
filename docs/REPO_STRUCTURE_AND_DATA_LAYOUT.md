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
│   ├── RiverAnalysisTools.pyt              # Master ArcGIS Pro Python Toolbox (3 Parts / 8 Tools: 1.1, 2.1-2.5, 3.1-3.2)
│   ├── RiverAnalysisTools.pyt.xml          # Master toolbox help XML
│   └── RiverAnalysisTools.<Tool>.pyt.xml   # 8 synchronized per-tool XMLs
│
├── src/
│   └── river_analysis/                     # Zero-ArcPy open-source Python library (24 modules)
│       ├── __init__.py                     # Top-level API re-exports & dynamic version from pyproject.toml
│       ├── __main__.py / cli.py            # Click CLI (`river-analysis`, 11 commands: extract -> anomalies, doctor)
│       ├── config.py                       # Declarative YAML schema & validator (`RiverConfig`)
│       ├── credentials.py                  # Sentinel-2/Landsat credential resolver & secret redaction
│       ├── crs.py                          # Dynamic UTM / `corridor_tmerc` transformer & local `Scale_Correction_k`
│       ├── io.py                           # Open-source GDAL/OGR + Shapely I/O (.gpkg, .gdb, .shp, .geojson, etc.)
│       ├── _logging.py                     # Structured logging & `river-analysis doctor` pre-flight diagnostics
│       ├── _resources.py                   # Adaptive memory budget & closed-loop AIMD provider controller
│       ├── _orchestrator.py                # Two-stage pipelined STAC + vector corridor orchestrator
│       ├── _tiling.py                      # Pure geometric guide-polyline corridor tiling
│       ├── _stac_ingest.py                 # Sentinel-2 STAC, Landsat void-infill, `exclude_months` & Otsu consensus
│       ├── _terrain.py                     # Optional Copernicus GLO-30 DEM fetch, valley confinement & HAND relief
│       ├── _auto_calibrate.py              # Geomorphic regime auto-calibration
│       ├── _polygon_engine.py              # Pure-Python 9-step polygon-first vector topology engine
│       ├── extraction.py                   # Tool 1.1: Polygons, Left/Right banks & centerlines (nogee_stac/m2m/local)
│       ├── change.py                       # Tools 2.1 & 2.2: PAEK smoothing, non-crossing transects, migration rates & custom periods
│       ├── morphometrics.py                # Tool 2.3: Scale-invariant morphodynamics (`Normal_Wetted_Width_m`, `Rc/W`)
│       ├── dynamics.py                     # Tool 2.4: Physical-LoD fluvial regime & stability hazard classifier
│       ├── planform.py                     # Tool 2.5: Polygon-first planform budgets, effective width, braiding & sensor-pair `LoD_m`
│       ├── anomalies.py                    # QA flags, Mann-Kendall/Sen trends, Getis-Ord `Gi*` (BH-FDR) & POI detection
│       ├── forecasting.py                  # Tool 3.1: 8 base + 2 extended models, monotonic CQR, Zero-Change fallback & Horizon_Tier
│       ├── reporting.py                    # Tool 3.2: 5 summary tables, 8 300-DPI PNG plots & `forecast_diagnostics.json`
│       └── pipeline.py                     # End-to-end `RiverPipeline` facade
│
├── scripts/                                # User helpers at root + organized runtime/pipeline/paper/dev subpackages
│   ├── setup_env.bat / setup_environment.py # One-click ArcGIS Pro environment setup helpers
│   ├── install_data_pack.py                # Auto-install & relink downloaded Google Drive Results Packs
│   ├── run_toolbox_cli.py                  # Dual-mode CLI exposing all 8 ArcGIS Pro tools (1.1..3.2)
│   ├── api_credentials.json.example        # Tracked template (copy outside git; never commit secrets)
│   ├── arcpy_engines/                      # ArcGIS Pro tool fallback engines, ArcPy shim & CRS/corridor utilities
│   │   ├── utils_config.py / utils_crs.py / utils_corridor.py / utils_arcpy_shim.py
│   │   ├── RiverBodyExtractor.py / RiverAnalysisTool.py / CustomPeriodChangeCalculator.py
│   │   ├── BanklineMorphometrics.py / ChannelDynamicsCalculator.py / RiverMigrationForecaster.py
│   │   ├── RiverSummaryStatistics.py / ModelInsightPlotter.py / TopographicConstraint.py
│   │   └── DEMManager.py / satellite_downloader.py
│   ├── pipelines/                          # Standalone multi-reach & 9-step extraction/splicing/analytics runners
│   │   ├── run_brahmaputra_4reach_analytics.py # Zero-ArcPy 4-reach (R1-R4) 1996-2025 Tools 2.1-3.2 + anomalies runner
│   │   ├── run_nogee_corridor.py / run_corridor_tile_extraction.py / extract_corridor_full_9step.py
│   │   ├── join_full_corridor_banklines.py / export_intermediate_layers.py
│   │   ├── validate_global_banklines_qa.py / validate_banklines.py
│   │   └── nogee_pipeline/                 # Modular Stage 1-4 scripts (`stage01`..`stage04`, `run_nogee_pipeline.py`)
│   ├── paper/                              # Reproducible publication figure scripts
│   │   └── fig_style.py                    # Unified color palette, typography & symbology across both articles
│   └── dev/                                # Contributor build, docs, metadata sync, packaging & test scripts
│       ├── update_toolbox_metadata.py      # Synchronizes all 9 `.pyt.xml` help files in `toolbox/`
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
├── outputs/                                # Consolidated outputs: tracked lightweight tables/figures + ignored local .gdb/.gpkg results
│   ├── figures/*.png                       # Continental & diagnostic verification figures (tracked)
│   ├── tables/*.csv                        # Cross-river parity & remediation CSVs (tracked)
│   ├── arcgis_pro/                         # Local ArcGIS Pro workspace store (`River_Migration.gdb`, ignored)
│   ├── global_v1/                          # Global full-river GeoPackages (`<river>/<year>/<river>_<year>_v1.gpkg`, ignored)
│   └── <river_id>/                         # Benchmark QA tables & migration summaries (`.csv`/`.json`, tracked)
│
├── data/                                   # Unified untracked raw satellite imagery, DEM tiles & caches (gitignored)
│   ├── tiles/                              # STAC / Sentinel-2 / Landsat corridor tile caches (`<river>_<year>_tiles/`)
│   ├── dem/                                # Cached Copernicus GLO-30 1-deg DEM tiles & VRT mosaics
│   └── nogee/                              # Optional standalone No-GEE multi-band tile masks & DEM outputs
│
├── tests/                                  # Unified automated test root (`pytest`)
│   ├── test_pylib_zero_arcpy.py            # AST zero-ArcPy, credentials & GPKG/GDB end-to-end tests
│   ├── test_toolbox_metadata_and_validation.py # 8-tool XML parity, GPStringHidden & CLI validation
│   ├── test_docs_site_build.py             # Docs site build, links, a11y, icons & jargon guard tests
│   ├── test_audit_remediation_fixes.py     # Regression tests for CQR monotonicity, LoD_m, reach_prefix & version SSoT
│   ├── test_planform_budgets.py / test_anomalies_and_reporting.py # Tool 2.5 & anomaly/POI tests
│   ├── test_pylib_vs_toolbox_parity.py     # Head-to-head pure `river_analysis` (.gpkg) vs `.pyt` (.gdb) parity
│   ├── test_international_rivers_9step.py  # Yangtze (`688540c` + Gezhouba weld) & Ucayali 9-step QA
│   ├── test_brahmaputra_static_datum.py / test_dual_track_9step.py / test_phase6_phase7_extractions.py
│   ├── test_nogee_pipeline.py / test_utils_config.py / test_utils_crs.py / test_benchmark_parity.py
│   └── toolbox_legacy/                     # Legacy ArcGIS toolbox unit & sensitivity test suites
│
├── papers/                                 # Active research manuscript workspaces (arXiv links TBD)
│   ├── shared/                             # Shared BibTeX references & arXiv preprint LaTeX template
│   ├── article1_bankline_extraction/       # Article 1 manuscript workspace
│   └── article2_brahmaputra_migration/     # Article 2 manuscript workspace
│
├── docs_site/                              # Esri Calcite static web documentation theme, CSS, JS, SVG icons & tool_meta.json
│
├── .agents/ & .claude/ & .github/          # Cross-agent skill modules, Copilot rules, PR/issue templates & CI/Pages/Release workflows
│   ├── .agents/skills/river-analysis/      # Canonical AI coding agent skill + 4 focused reference guides
│   └── .github/workflows/                  # `docs.yml` (Pages), `ci.yml` (PR/push validation), `release.yml` (GitHub Releases + optional PyPI)
│
├── docs/                                   # Documentation hubs, ADRs, benchmarks, figures & historical archive
│   ├── README.md                           # Documentation hub & live website pointer
│   ├── REPO_STRUCTURE_AND_DATA_LAYOUT.md   # This layout specification
│   ├── VERSIONING.md                       # SemVer & 0.x.y Alpha release lifecycle
│   ├── agents/                             # `operations.md`, `domain.md`, `issue-tracker.md`, `triage-labels.md`
│   ├── adr/                                # Architecture Decision Records (`README.md` + `ADR-XXXX-<slug>.md`)
│   ├── benchmarks/                         # Machine-readable CSV/JSON benchmarks read by docs site & tests
│   ├── figures/                            # Architecture diagrams & validation plots bundled into docs site
│   └── research/                           # Historical archive: early manuscript blueprints, experiment ledger & peer-review audits
│
└── experiments/                            # Archived experimental/legacy code & global benchmark harnesses
    ├── conftest.py                         # `collect_ignore = ["diagnostics"]`
    ├── global_v1_full_rivers/              # 10-river SWORD configs, centerlines, reports & batch runner -> writes to `outputs/global_v1/`
    ├── diagnostics/                        # 122 archived one-off reach scripts & diagnostic CSVs (`README.md`)
    └── legacy/                             # Retired Stage 0 WorldCover datum, GEE comparison track, unused modules & Ganga splices
        ├── stage0_worldcover_datum/        # Archived `generate_river_static_datum.py`
        ├── gee_comparison/                 # Archived `gee_river_exporter.py`, `generate_gee_script.py`, `RiverInputExport_*.js`
        ├── unused_modules/                 # Archived unwired `FluvialChannelClassifier.py`
        └── ganga_oneoffs/                  # Archived `merge_ganga_annual_banks.py`, `fuse_ganga_2022_reach.py`
```

---

## 2. Untracked Local Data, Caches & Consolidated Outputs

Heavy binary geospatial datasets, machine-local ArcGIS Pro projects, and secret files remain gitignored in predictable locations:

| Path Pattern | Purpose | Tracked? |
| :--- | :--- | :--- |
| `outputs/global_v1/<river_id>/<year>/*.gpkg` | Global full-river extraction GeoPackages and `*_meta.json` run summaries | No |
| `outputs/arcgis_pro/River_Migration.gdb` | Default File Geodatabase paired with `River_Migration.aprx` | No |
| `outputs/**/tables/*.{csv,json}` & `outputs/figures/*.png` | Lightweight QA reports, segment tables, parity metrics & proof figures | **Yes** |
| `data/tiles/`, `data/dem/`, `data/nogee/` | Unified local raw satellite tiles, Copernicus GLO-30 DEM tiles & No-GEE raster caches | No |
| `River_Migration.aprx` | Local ArcGIS Pro project relinked to `toolbox/RiverAnalysisTools.pyt` and `outputs/` | No |
| `scripts/api_credentials.json` | Private USGS M2M / Copernicus CDSE credentials | **Never tracked** |

---

## 3. Sharing & Installing Results Packs via Google Drive

Heavy extracted outputs (`outputs/global_v1/**/*.gpkg`, `outputs/arcgis_pro/River_Migration.gdb`, and `River_Migration.aprx`) exceed GitHub's file limits and are shared separately on Google Drive without raw satellite imagery:

```bash
# Maintainer: verify and build a compressed Drive Results Pack in dist/
python scripts/dev/package_data_pack.py --check
python scripts/dev/package_data_pack.py

# Recipient: auto-detect downloaded ZIP in ~/Downloads, verify SHA-256,
# extract into outputs/, and relink River_Migration.aprx to local paths
python scripts/install_data_pack.py
```

---

## 4. Keeping the Root Clean (`organize_local_assets.ps1`)

Use [`scripts/dev/maintenance/organize_local_assets.ps1`](../scripts/dev/maintenance/organize_local_assets.ps1) whenever stray root `.gdb`, `.tif`, `.aprx`, or backup files accumulate during ArcGIS Pro sessions:

```powershell
# Preview planned moves without modifying anything (default mode):
pwsh -NoProfile -File scripts/dev/maintenance/organize_local_assets.ps1

# Close ArcGIS Pro and Python processes first, then archive:
pwsh -NoProfile -File scripts/dev/maintenance/organize_local_assets.ps1 -Execute
```

The script refuses `-Execute` if any `ArcGISPro`, `python`, or `pythonw` process is running, and skips all git-tracked files, `scripts/api_credentials.json`, `.venv*/`, `toolbox/`, `docs_site/`, `rivers/`, `sample_data/`, `data/`, and `outputs/`.
