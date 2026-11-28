# Repository Structure and Local Data Layout

This document defines the canonical directory layout for **RiverAnalysisTool**, separating version-controlled source code, tests, documentation, and lightweight QA outputs from large untracked rasters, file geodatabases, and machine-local workspaces.

---

## 1. Tracked Repository Layout

```text
RiverAnalysisTool/
├── RiverAnalysisTools.pyt                  # Master ArcGIS Pro Python Toolbox
├── RiverAnalysisTools.*.pyt.xml            # Companion GUI metadata XMLs
├── README.md                               # Project overview & quick start
├── LICENSE                                 # Apache 2.0 license
├── environment.yml / requirements.txt      # Environment manifests
├── .gitignore                              # Hardened GIS/raster/secret exclusions
│
├── scripts/                                # Core computational & pipeline modules
│   ├── __init__.py
│   ├── RiverBodyExtractor.py               # Tool 0: 9-step polygon-first extractor
│   ├── RiverAnalysisTool.py                # Tool 1: Historical change & transects
│   ├── CustomPeriodChangeCalculator.py     # Tool 2: Pairwise sub-period rates
│   ├── BanklineMorphometrics.py            # Tool 3: Morphometrics & kinematics
│   ├── ChannelDynamicsCalculator.py        # Tool 4: Fluvial regimes & hazards
│   ├── RiverMigrationForecaster.py         # Tool 5: Coupled Centerline+Width ML
│   ├── RiverSummaryStatistics.py           # Tool 6: Summary tables & KPIs
│   ├── ModelInsightPlotter.py              # Tool 5/6: 300 DPI diagnostic charts
│   ├── TopographicConstraint.py            # DEM slope/terrace gating
│   ├── FluvialChannelClassifier.py         # Multi-criteria channel classifier
│   ├── DEMManager.py                       # Local DEM & VRT management
│   ├── satellite_downloader.py             # USGS M2M & Copernicus CDSE client
│   ├── utils_config.py / utils_crs.py      # River YAML & dynamic UTM helpers
│   ├── utils_arcpy_shim.py                 # Pure-Python ArcPy fallback shim
│   ├── nogee_pipeline/                     # Zero-GEE STAC + Otsu + QA stages
│   ├── maintenance/                        # Repo housekeeping utilities
│   │   └── organize_local_assets.ps1       # Safe -DryRun/-Execute asset archiver
│   ├── api_credentials.json.example        # Tracked credential template
│   └── *.js                                # Generated GEE export scripts
│
├── rivers/                                 # Declarative river datums & configs
│   └── <river_id>/
│       ├── config.yaml                     # Reach regimes, CRS, season & QA rules
│       ├── negative_control_masks.geojson  # Lakes/terraces excluded from river mask
│       └── centerline/
│           ├── <river>_centerline_wgs84.geojson
│           └── <river>_stations_500m.geojson
│
├── sample_data/                            # Lightweight multi-epoch test shapefiles
│
├── outputs/                                # Tracked lightweight QA tables & figures
│   ├── figures/*.png                       # Verification & comparison figures
│   ├── tables/*.csv                        # Cross-river parity & summary CSVs
│   └── <river_id>/
│       ├── <year>/tables/*.{csv,json}      # Per-year QA & segment summaries
│       └── migration_<y1>_<y2>/*.{csv,json}# Fixed-datum migration outputs
│
├── tests/                                  # Unified automated test root (pytest)
│   ├── test_*.py                           # Core, multi-river & No-GEE suites
│   └── toolbox_legacy/                     # Legacy ArcGIS toolbox unit suites
│
├── docs/                                   # Consolidated documentation root
│   ├── REPO_STRUCTURE_AND_DATA_LAYOUT.md   # This layout specification
│   ├── PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md
│   ├── GANGA_2022_PARITY_CERTIFICATION.md
│   ├── GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md
│   ├── GEE_PARTNER_TIER_APPLICATION.md
│   ├── user_guide/                         # User Manual (MD, DOCX, PDF, builder)
│   ├── architecture/                       # Rules, heuristics & unified contracts
│   ├── developer/                          # Creator guide & forecasting spec
│   ├── benchmarks/                         # Benchmark CSV tables
│   ├── figures/                            # User guide 300 DPI figures
│   ├── plan/                               # Audit & improvement plans
│   └── legacy/                             # Historical v1 manuals & LaTeX
│
└── experiments/                            # Archived experimental & diagnostic work
    ├── conftest.py                         # Excludes diagnostics/ from pytest
    └── diagnostics/                        # Archived one-off reach scripts & CSVs
        └── README.md                       # Index of all archived files
```

---

## 2. Untracked Local Data, Caches & Outputs

Large binary geospatial datasets and runtime caches remain **gitignored** and live in deterministic directories:

| Path Pattern | Purpose | Tracked? |
| :--- | :--- | :--- |
| `data/<river_id>/<year>/` | GEE/downloaded multispectral tiles & per-year DEM VRTs (`dem/`) | No (`data/`) |
| `data_nogee/<river_id>/<year>/` | Zero-GEE STAC COG composites, 10-band stacks & Landsat infills | No (`data_nogee/`) |
| `DEM_Cache/` | Shared Copernicus GLO-30 DEM tiles and regional VRT mosaics | No (`DEM_Cache/`) |
| `tile_cache/` | Temporary STAC/raster download and resampling cache | No (`tile_cache/`) |
| `outputs/<river_id>/<year>/*.gdb` | Heavy intermediate/final File Geodatabases | No (`outputs/**/*.gdb/`) |
| `outputs/**/tables/*.{csv,json}` | Lightweight QA reports, segment tables & parity metrics | **Yes** |
| `outputs/**/migration_*/*.{csv,json}` | Fixed-datum 500 m migration tables & summaries | **Yes** |
| `outputs/figures/*.png` | Verification proof figures & before/after plots | **Yes** |
| `summary_statistics/` | Ad-hoc local Tool 6 CSV exports | No (`summary_statistics/`) |
| `scratch/`, `dev_tools/` | Scratch rasters, diagnostic screenshots & ad-hoc prototypes | No |
| `*.aprx`, `*.lyrx` | Machine-local ArcGIS Pro project & layer files | No |
| `scripts/api_credentials.json` | Private USGS M2M / Copernicus CDSE credentials | **Never tracked** |

---

## 3. Archiving Legacy Root Clutter (`local_archive/`)

Historically, root-level `.gdb` workspaces (`Ganga*.gdb`, `River_Migration.gdb`, `scratch.gdb`), ad-hoc test `.tif`/`.ovr`/`.aux.xml` rasters, Drive export folders (`river_inputs-*`), `.pyt.bak` backups, and stray GeoJSONs accumulated at the repository root.

Use [`scripts/maintenance/organize_local_assets.ps1`](../scripts/maintenance/organize_local_assets.ps1) to tidy those untracked root items into `local_archive/` (`gdb/`, `rasters/`, `river_inputs/`, `backups/`, `stray_geojson/`):

```powershell
# 1. Always preview first (DryRun is the default):
pwsh -File scripts/maintenance/organize_local_assets.ps1

# 2. Close ArcGIS Pro and all Python processes, then execute:
pwsh -File scripts/maintenance/organize_local_assets.ps1 -Execute
```

Safety guarantees enforced by `organize_local_assets.ps1`:
- Defaults to `-DryRun` unless `-Execute` is explicitly passed.
- Refuses `-Execute` if any `ArcGISPro`, `python`, or `pythonw` process is running.
- Skips all git-tracked files, `scripts/api_credentials.json`, `.venv*/`, `rivers/`, `sample_data/`, `data/`, `data_nogee/`, `DEM_Cache/`, and `outputs/`.
