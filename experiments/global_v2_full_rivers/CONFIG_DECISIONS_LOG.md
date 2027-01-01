# Global v2 (2022) — River-Specific Geomorphological Configuration Decisions Log

**Experiment ID:** `global_v2_full_rivers`  
**Machine-Readable Manifest:** [`run_manifest.json`](run_manifest.json)  
**Hardware Profile:** [`../hardware_profile.json`](../hardware_profile.json) ([`../HARDWARE_DISCLOSURE.md`](../HARDWARE_DISCLOSURE.md))  
**Runner Script:** [`scripts/run_global_v2.py`](scripts/run_global_v2.py)  
**Output Directory:** `outputs/global_v2/` *(keeping `outputs/global_v1/` untouched for direct before/after comparison)*

---

## 1. Why Global v2 Differs from Global v1

Every change below responds directly to audited `global_v1` findings (`global_v1_rerun_assessment.md`) and the 3-scientist lab consensus (`lab_consensus_narrative.md`):

1. **Upgraded `HEAD` Engine:** Incorporates PR #22 (valley-following chunk splice eliminating `9–19 km` straight-line chord seams, `constrain_polygon_to_pruned_banks`, sensor-resolution `Uncy_m = 10.0 m` floor at 20 m S2), PR #24 (AIMD + `PipelinedCorridorOrchestrator`), PR #25 (**full 9-Step intermediate diagnostic layers**), PR #26 (real median scene acquisition `Date`, `exclude_months`, honest wetted-envelope terminology), and post-splice `excise_utm_tentacles`.
2. **Eliminating Monsoon `early_stop` Recession-Stage Bias (`N2` Discovery):** In `N2`, pure Landsat-8 jumped **`+57.13%`** between Jan–Feb low flow and Nov post-flood high stage inside wide `11-01..02-28` windows. Global v2 applies `exclude_months` on monsoon/Blue-Nile rivers (`brahmaputra`, `ganga` → `Jan 1–Feb 20`; `yangtze` → `Dec 1–Feb 28`; `nile` → `Dec 1–Feb 20`) and enforces **`min_scenes_early_stop = 2`** across all 10 rivers.
3. **10 m Sentinel-2 Resolution for Narrow Headwater/Semi-Arid Rivers:** Global v1 revealed Mode A sub-pixel truncation at `20 m` on `murray` (`1,018 km` truncated, P50 `125 m`), `loire` (`181.5 km`, P50 `226 m`), and narrow upper `po` (P50 `213 m`). Global v2 upgrades these three smaller rivers (`13`, `19`, `50` tiles) to **`10.0 m`** with scaled `min_area_ha` (`0.6–0.8 ha`), while keeping `20.0 m` on the 7 large/mega rivers.
4. **Full Intermediate Preservation for Reproducibility & Figures:** `stream_cleanup` removes only transient GeoTIFFs *after* writing `*_nogee_polys.geojson`, **`*_nogee_stats.json` (incl. `selected_dates`)**, and `*_nogee_config.csv` into `outputs/global_v2/<river>/2022/tiles/`. All intermediate 9-Step GPKG layers and chunk checkpoints (`chunks/chunk_*.json`) are retained. `run_global_v2.py` also records per-river `selected_dates` dispersion (`min / Q1 / median / Q3 / max / IQR days`).
5. **Hardware-Tuned Execution Order:** Smallest-to-largest (`po → loire → danube → murray → mississippi → ganga → brahmaputra → yangtze → nile → amazon`) provides rapid early verification on this **AMD Ryzen 5 5600H (6C/12T), 24 GB DDR4-3200, KIOXIA 512 GB NVMe** workstation (`GDAL_CACHEMAX = 1024 MiB`, `workers(T/B/C) = 6/4/2` on `20 m` and `4/6/1` on `10 m`).

---

## 2. Shared Baseline Parameters (All 10 Rivers)

| Parameter | Value | Justification |
|---|---|---|
| `source_mode` | `nogee_stac` | Zero-ArcPy, zero-GEE Sentinel-2 L2A STAC COGs + Copernicus GLO-30 DEM |
| `year` | `2022` | Matches `global_v1` & 2022 USGS Mississippi validation cohort |
| `use_dem_barrier` / `relief_mode` | `True` / `hand` | Flow-conditioned Height Above Nearest Drainage valley walls |
| `tile_length_km` / `overlap_km` | `50.0` / `5.0` | Matches `global_v1` 764-tile geometry for apples-to-apples comparison |
| `corridor_chunk_km` | `1000.0` | Resumable mega-corridor chunking with atomic WKB checkpoints |
| `max_dates` | `5` | Up to 5 clear acquisition dates per tile median composite |
| `early_stop_coverage_pct` / `min_scenes_early_stop` | `99.0` / `2` | Prevents single-scene snapshots (`N2` mitigation) |
| `raster_storage_mode` | `stream_cleanup` | Drops raw GeoTIFFs only; **keeps all `*_nogee_stats.json`, `*_nogee_config.csv`, `*_nogee_polys.geojson`, and chunk checkpoints** |
| `write_intermediate_layers` | `True` | Saves full deduped 9-Step intermediate GPKG layers |
| `metric_crs_mode` | `dynamic_utm` | Local UTM or `corridor_tmerc` for >6.5° longitude corridors |
| `gdal_cachemax_mb` | `1024` | 1 GiB GDAL block cache tuned for 24 GB RAM / NVMe I/O |

*(All `geomorphic_regimes` station bounds, `corridor_half_width_m`, and `max_island_area_m2` arrays are inherited verbatim from SWORD v17c-derived `experiments/global_v1_full_rivers/configs/<river>.yaml`, including `brahmaputra`'s `Segment_5b_guwahati_narrows` and `Segment_4_gorge`.)*

---

## 3. Per-River Geomorphological Overrides (`v1 → v2`)

| Rank | River | Length / Tiles | Effective Window (`year=2022`) | Res (m) `v1→v2` | `min_area_ha` `v1→v2` | HAND (m) `v1→v2` | Cloud (%) | Workers `T/B/C` | Key Geomorphological Justification |
|---:|---|---:|---|---:|---:|---:|---:|:---:|---|
| 1 | `po` | 588 km / 13 | `2022-07-01..2022-10-15` | `20→10` | `1.5→0.8` | `30→30` | `50` | `4/6/1` | Narrow Alpine-fed alluvial/wandering channel (P50 `213 m`); 10 m + 80 px filter sharpens upper Po & Turin–Piacenza braids. |
| 2 | `loire` | 835 km / 19 | `2022-07-01..2022-10-15` | `20→10` | `1.5→0.8` | `30→25` | `50` | `4/6/1` | Addresses `v1`'s `181.5 km` headwater truncation & `Wet P90=618 m`; `25 m` HAND hugs incised Massif Central upper valley. |
| 3 | `danube` | 2,604 km / 58 | `2022-07-01..2022-10-15` | `20→20` | `1.5→1.5` | `30→30` | `50` | `6/4/2` | Top `v1` performer (`17.0%` rel err, `95.8%` cov, P50 `520 m` = 26 px); retain proven baseline on `HEAD` with full intermediate layers. |
| 4 | `murray` | 2,217 km / 50 | `2022-06-01..2022-09-30` | `20→10` | `1.5→0.6` | `30→20` | `50` | `4/6/1` | Narrowest river (P50 `125 m`, `v1` `1,018 km` truncated!). `10 m` + `0.6 ha` (60 px) + `20 m` Riverland bluff HAND + ends `09-30` to skip Oct 2022 La Niña floods. |
| 5 | `mississippi` | 3,277 km / 73 | `2022-07-01..2022-10-15` | `20→20` | `1.5→1.5` | `30→30` | `50` | `6/4/2` | **Locked to 2022 USGS ADCP validation season** (`usgs_validation_report.md`) for exact apples-to-apples comparison. |
| 6 | `ganga` | 2,529 km / 57 | `2023-01-01..2023-02-20` *(excl `[11,12]`)* | `20→20` | `1.5→1.5` | `30→30` | `60` | `6/4/2` | Excludes Nov–Dec monsoon recession (`early_stop` bias); retains Haridwar `30 m` HAND walls & `60%` fog allowance. |
| 7 | `brahmaputra` | 3,093 km / 69 | `2023-01-01..2023-02-20` *(excl `[11,12]`)* | `20→20` | `1.5→1.5` | `30→35` | `60` | `6/4/2` | Fixes `v1` `19.3/19.5 km` chord seams (`HEAD` valley-following splice) & `N2` Nov `+57.13%` stage jump; `35 m` HAND stabilizes Tsangpo–Siang gorge margins. |
| 8 | `yangtze` | 6,103 km / 136 | `2022-12-01..2023-02-28` *(excl `[11]`)* | `20→20` | `1.5→1.5` | `30→35` | `65` | `6/4/2` | Excludes Nov recession while retaining Dec for Sichuan/Middle Yangtze winter stratus (`65%` cloud cap); `35 m` HAND for Jinsha/Three Gorges canyons. |
| 9 | `nile` | 6,895 km / 154 | `2022-12-01..2023-02-20` *(excl `[11]`)* | `20→20` | `1.5→1.2` | `30→30` | `60` | `6/4/2` | Excludes Nov Blue Nile flood tail; keeps Dec–Feb for equatorial Kagera cloud clearance; gentle `1.2 ha` filter aids upper headwaters without Sudd speckle. |
| 10 | `amazon` | 6,061 km / 135 | `2022-07-01..2022-10-31` | `20→20` | `1.5→1.5` | `30→30` | `65` | `6/4/2` | Equatorial/Southern dry low-water season (`07-01..10-31`, distinct from Asian winter monsoon); `89 px` median width at `20 m`; `65%` rainforest cloud cap. |

---

## 4. Reproducible Framing Caveat (Binding per Lab Consensus RL-2)

Even with narrowed dry-season windows and `min_scenes_early_stop = 2`, outputs across all 10 rivers remain **date-stamped optical seasonal composites from a single target year (`2022` cycle)** — NOT constant-discharge or bankfull channel geometries. Always report each river's actual `selected_dates_summary` (`min_date`, `median_date`, `max_date`, `iqr_days`) from `outputs/global_v2/<river>/2022/<river>_2022_meta.json` alongside width and area statistics in Article 1.
