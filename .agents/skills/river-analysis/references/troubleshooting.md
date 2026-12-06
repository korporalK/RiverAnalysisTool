# Troubleshooting & Runtime Diagnostics

## 1. Pre-Flight Diagnostics (`doctor`)

Run `doctor` first whenever an environment or extraction fails:

```bash
river-analysis doctor --check-network
river-analysis doctor --check-network --json
```

Checks:
- Python executable & `river_analysis` package path/version
- Native ArcPy availability (informational — CLI and library require zero ArcPy)
- Required packages (`numpy`, `scipy`, `pandas`, `shapely`, `pyproj`, `yaml`, `requests`, `click`, `matplotlib`, `osgeo.gdal`, `osgeo.ogr`) and optional packages (`sklearn`, `seaborn`, `networkx`, `joblib`)
- GDAL/OGR drivers (`GPKG`, `OpenFileGDB`, `ESRI Shapefile`, `GeoJSON`)
- Temp directory write access
- With `--check-network`: HTTP reachability of Element 84 Earth Search (`earth-search.aws.element84.com/v1/search`) and Microsoft Planetary Computer (`planetarycomputer.microsoft.com/api/stac/v1/search`)

## 2. Credentials & Resolution Precedence

Inspect redacted status and validate a specific provider before running `m2m_download`:

```bash
river-analysis check-credentials
river-analysis check-credentials --provider m2m_download --credentials-file path/to/api_credentials.json
```

Valid `--provider` values: `nogee_stac`, `local_tiles`, `cdse`, `usgs_m2m`, `m2m_download`, `planetary_computer`.

**Resolution precedence (highest to lowest):**
1. Explicit Python kwargs (`CredentialsConfig.resolve(...)`)
2. Environment variables:
   - Copernicus CDSE: `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `CDSE_USERNAME`, `CDSE_PASSWORD`
   - USGS M2M: `USGS_USERNAME`, `USGS_TOKEN` (aliases `USGS_APPLICATION_TOKEN`, `USGS_APP_TOKEN`), `USGS_PASSWORD`
   - Planetary Computer (optional rate-limit boost): `PC_SDK_SUBSCRIPTION_KEY` (alias `PLANETARY_COMPUTER_API_KEY`)
   - Credentials file pointer: `RIVER_ANALYSIS_CREDS`
3. Explicit `--credentials-file` JSON
4. Default user file: `~/.config/river_analysis/api_credentials.json`

> `nogee_stac` (default) and `local_tiles` require **zero credentials**. Never print raw tokens; `CredentialsConfig.__repr__()` and `check-credentials` automatically redact secrets.

## 3. GeoPackage `main.` Layer Paths & CRS Gotchas

- **GeoPackage `main.` prefix:** ArcGIS Pro catalog paths often pass `data.gpkg/main.Annual_Left_Banks`. `river_analysis.io.split_vector_target()` strips the SQLite `main.` schema prefix automatically; both `data.gpkg/layer`, `data.gpkg/main.layer`, and `data.gpkg|layername=layer` work.
- **Geographic CRS error in Part 2/3:** Tools 2.1–3.1 raise `ValueError` on unprojected geographic layers (`EPSG:4326`). Reproject to a local UTM PCS first. (`EPSG:3857` Web Mercator is accepted and auto-reprojected to local UTM internally.)
- **FileGDB lock/write issues:** Prefer `.gpkg` for pure-Python CLI workflows; use `.gdb` when exchanging directly with ArcGIS Pro projects.

## 4. Memory, Disk & STAC Rate-Limit Tips

- **Disk space on multi-year or long reaches:** Use `--raster-storage-mode stream_cleanup` (0 MB retained rasters) or `compact` (2-band Byte) instead of `full`.
- **Mega-corridors (> 1000 km):** Keep `--corridor-chunk-km 1000` (or lower, e.g. `500`) so the 9-step polygon engine processes overlapping station chunks cleanly without OOM.
- **Slow STAC scans / high cloud cover:** Adjust `--season-start` / `--season-end` to the local dry season, raise `--max-cloud-cover-pct`, or tune `--early-stop-coverage-pct` (default `99.0`) and `--resolution-m 20.0` (or `adaptive`).
- **Planetary Computer 429 throttling:** Set `PC_SDK_SUBSCRIPTION_KEY` or reduce `max_tile_workers` / `max_workers` in Python.

## 5. ArcGIS Pro `GpMessages/` Debug Logs

Every ArcGIS Pro execution of `toolbox/RiverAnalysisTools.pyt` writes a timestamped per-run debug log (with full tracebacks and step timings) into `<repo>/GpMessages/` (falling back to the OS temp directory if `<repo>/GpMessages/` is not writable).
- Check the newest file in `GpMessages/` first when an ArcGIS Pro tool fails.
- For CLI runs, pass `river-analysis --log-level DEBUG --log-file debug.log <command> ...`.
