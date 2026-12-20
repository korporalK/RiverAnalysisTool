# Part 1 — River Bankline, Polygon & Centerline Extraction (Tool 1.1)

CLI command: `river-analysis extract`
Python API: `river_analysis.extract_banklines(...)` / `RiverPipeline.extract(...)`
ArcGIS Pro Tool: `1.1 Automated River Bankline, Polygon & Centerline Extractor` (`RiverBodyExtractor`)

## Imagery Acquisition Modes (`--source-mode` / `source_mode`)

`normalize_source_mode()` maps canonical names, GUI labels, and aliases to three active modes:

| Canonical Mode | Aliases / GUI Labels | Data Sources | Credentials |
| :--- | :--- | :--- | :--- |
| `nogee_stac` *(default)* | `cloud_stac`, `Cloud STAC (Sentinel-2 & Landsat)` | Free public Sentinel-2 L2A COGs via Element 84 Earth Search (AWS) + free Landsat-8/9 C2 L2 void infill via Microsoft Planetary Computer (anonymous SAS token) | **None required.** Optional `PC_SDK_SUBSCRIPTION_KEY` raises Planetary Computer rate limits. |
| `m2m_download` | `direct_download`, `Direct Download (Copernicus CDSE + USGS M2M)` | Copernicus CDSE + USGS EarthExplorer M2M API | CDSE OAuth (`CDSE_CLIENT_ID`/`CDSE_CLIENT_SECRET`) or username/password, and/or USGS M2M (`USGS_USERNAME` + `USGS_TOKEN`) |
| `local_tiles` | `local`, `Local Imagery Folder`, `Local Pre-Downloaded Imagery` | User-provided GeoTIFF tiles in `--tiles-dir` | None |

> `source_mode="gee"` is archived in `experiments/legacy/gee_comparison/` and raises `ValueError` in the active suite.

## Core CLI Flags & Python `extract_banklines()` Parameters

| CLI Flag | Python kwarg | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `--guide` | `guide_polyline` | `None` | Guide polyline (`.shp`, `.gpkg/layer`, `.gdb/layer`, `.geojson`). Required unless `--config` provides `datum.centerline_geojson`. |
| `--config` | `river_config` | `None` | River ID (`rivers/<id>/config.yaml`), explicit `.yaml` path, or `RiverConfig` object. |
| `--source-mode` | `source_mode` | `nogee_stac` | Imagery acquisition backend (`nogee_stac`, `m2m_download`, `local_tiles`). |
| `--start-year` / `--end-year` | `start_year` / `end_year` | `2022` / `start_year` | Inclusive calendar year range. |
| `--sensor` | `sensor_type` | `Auto (Sentinel-2 >=2016, Landsat <2016)` | Sensor selection rule. |
| `--buffer-km` | `buffer_km` | `10.0` | Corridor half-width buffer around guide (km). |
| `--water-offset` | `water_offset` | `0.0` | MNDWI Otsu threshold offset. |
| `--min-area-ha` | `min_area_ha` | `1.5` | Minimum water polygon area (hectares). |
| `--out` *(required)* | `out_path` | — | Output `.gpkg` or `.gdb` container path. |
| `--out-left-bank` / `--out-right-bank` / `--out-centerline` / `--out-polygon` | `out_left_bank` / `out_right_bank` / `out_centerline` / `out_polygon` | `Annual_Left_Banks`, `Annual_Right_Banks`, `Annual_Centerlines`, `Annual_River_Polygons` | Output layer names inside `--out`. |
| `--tiles-dir` | `tiles_dir` | `None` | Directory for local or cached raster tiles. |
| `--dem` / `--use-dem-barrier` | `dem_path` / `use_dem_barrier` | `None` / `False` | Optional 3D DEM topographic barrier for mountain/gorge rivers (off by default). |
| `--credentials-file` | `credentials` | `None` | Path to `api_credentials.json` (CLI) or `CredentialsConfig` (Python). |

## Native River Configuration (No YAML Required)

Override seasonal window, cloud ceiling, Otsu rails, exclusion masks, and clearance directly via CLI flags, Python kwargs, or ArcGIS Pro Tool 1.1's `River Configuration (Optional)` section. When a `--config` YAML is also supplied, inline values override the YAML (`apply_river_config_overrides`).

| CLI Flag | Python kwarg | Built-in Default | Constraint / Notes |
| :--- | :--- | :--- | :--- |
| `--season-start` | `season_start` | `"10-15"` | `MM-DD` start of dry/low-flow acquisition window (supports cross-year wrap) |
| `--season-end` | `season_end` | `"11-30"` | `MM-DD` end of acquisition window |
| `--exclude-months` | `exclude_months` | `None` / `[]` | Comma-separated months (`1-12` or names) excluded from satellite queries and compositing (e.g. South Asian monsoon `6,7,8,9`, East African bimodal `3,4,5,10,11,12`, Arctic ice `11,12,1,2,3,4`) |
| `--max-cloud-cover-pct` | `max_cloud_cover_pct` | `60.0` | `0.0..100.0` scene cloud cover ceiling |
| `--otsu-rail-min` | `otsu_rail_min` | `-0.08` | `-1.0..1.0` lower MNDWI Otsu clamp |
| `--otsu-rail-max` | `otsu_rail_max` | `0.15` | `-1.0..1.0`, must be `> otsu_rail_min` |
| `--exclusion-polygons` | `exclusion_polygons` | `None` | Polygon vector path (`.geojson`, `.shp`, `.gpkg/layer`, `.gdb/layer`) masking reservoirs/canals/lakes |
| `--min-channel-clearance-m` | `min_channel_clearance_m` | `30.0` | `>= 0.0` meters |
| *(Python only)* | `geomorphic_regimes` | `None` | Sequence of regime dicts or `GeomorphicRegimeConfig` |
| `--export-config-yaml` | `export_config_yaml` | `None` | Saves the resolved `RiverConfig` to a reusable `.yaml` file |

Config helpers exported from `river_analysis` and `river_analysis.config`: `RiverConfig`, `load_river_config`, `save_river_config`, `apply_river_config_overrides`.

## Storage Modes, Resolution & Mega-Corridors

| CLI Flag | Python kwarg | Default | Guidance |
| :--- | :--- | :--- | :--- |
| `--raster-storage-mode` | `raster_storage_mode` | `full` | `full` (10-band Int16 cache), `compact` (2-band Byte), or `stream_cleanup` (0 MB raster retention — best for long reaches or tight disks). |
| `--corridor-chunk-km` | `corridor_chunk_km` | `1000.0` | Automatic overlapping station chunking for mega-corridors; set `<= 0` (CLI) or `None` (Python) to disable. |
| `--resolution-m` | `target_resolution_m` | `10.0` | Target pixel size in meters (`10.0`, `20.0`, `30.0`) or `adaptive`. |
| `--early-stop-coverage-pct` | `early_stop_coverage_pct` | `99.0` | Stop scanning STAC dates once valid corridor coverage reaches this %. |
| `--min-scenes-early-stop` | `min_scenes_early_stop` | `2` | Minimum clear scenes fetched before early-stop check triggers. |

Python-only tuning kwargs on `extract_banklines()`: `tile_length_km=50.0`, `overlap_km=6.0`, `max_dates=5`, `max_workers=8`, `max_tile_workers=3`, `enable_landsat_infill=True`, `hls_harmonize=True`, `water_index_method="Ensemble Consensus (MNDWI + AWEI + NDWI)"`, `metric_crs_mode="dynamic_utm"`, `barrier_relief_m=30.0`, `relief_mode="hand"`.

## Example

```bash
river-analysis extract \
  --guide data/guide.geojson \
  --source-mode nogee_stac \
  --start-year 2020 --end-year 2024 \
  --season-start 01-01 --season-end 12-31 --exclude-months 6,7,8,9 \
  --max-cloud-cover-pct 40 \
  --raster-storage-mode stream_cleanup \
  --export-config-yaml outputs/my_river_config.yaml \
  --out outputs/river.gpkg
```

## Outputs (`ExtractionResult`)

- Container layers: `Annual_River_Polygons` (seasonal median-composite wetted polygon; small holes `<= max_island_area_m2` filled, large islands kept; diagnostic Step 3 layer is `Step3_HoleFilled_Channel_Polygons`—not hydraulic bankfull stage or bare-bar active channel), `Annual_Left_Banks`, `Annual_Right_Banks`, `Annual_Centerlines` (all carrying `Date`, reflecting median scene acquisition date or effective season-window midpoint fallback).
- Terminology references: optical wetted width (Pavelsky & Smith, 2008; Allen & Pavelsky, 2018; Yang et al., 2020); bank-to-bank vs. island-excluded effective width (Yamazaki et al., 2014); hydraulic bankfull width (Leopold et al., 1964; Williams, 1978); bare-bar active channel (Boothroyd et al., 2021).
- `ExtractionResult` properties: `.polygon_path`, `.left_bank_path`, `.right_bank_path`, `.centerline_path`, `.years`, `.qa_reports`.
