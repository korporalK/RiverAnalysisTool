# Multi-River Benchmark Compendium

> **Purpose:** Authoritative technical reference cataloging all four continental rivers (`ganga`, `brahmaputra_jamuna`, `yangtze`, `ucayali`; `5,390.12 km` total configured ground datum on `padawan`), the packaged `sample_data` benchmark reach, the ML forecasting `Banklines.gdb` benchmark (`ghaghra_ayodhya`), and auxiliary test artifacts (`kulgam_osm`). Companion machine-readable inventory: [`river_inventory.yaml`](./river_inventory.yaml).

---

## 1. Continental River Summary Matrix (`padawan` / `688540c`)

| River Key | Config File | Hemisphere / UTM EPSG | Configured Ground Datum (km) | Tile Grid | Primary Track(s) Verified | Bankline Lengths (km) | Boundary P50 Offset (m) | Topological QA |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- | :--- | :--- |
| **`ganga`** | `rivers/ganga/config.yaml` | North / `32644`, `32645` | **1,770.80** *(full host geojson: `2,010.55 km`)* | 17 GEE tiles (2020) | GEE 2022 Golden + YAML Parity; GEE 2020; Track 1 No-GEE 4-reach | 2022: LB `2,087.87` / RB `2,004.45`; 2020: LB `1,985.68` / RB `1,912.89` | Track-1 4-reach P50: `1.64–18.27 m`; 2022 Parity: `0.0 m` (`Hausdorff=0.000000e+00`) | `0` tentacles / `0` crossings / `1` simple |
| **`brahmaputra_jamuna`** | `rivers/brahmaputra_jamuna/config.yaml` | North / `32645`, `32646`, `32647` | **938.72** | 22 No-GEE / 7 GEE tiles | Dual-Track 9-Step (2022); GEE 2024 & 2022/2024 Migration | 2022 No-GEE: `1,180.19 / 1,204.89`; GEE: `1,197.77 / 1,208.55` | No-GEE `13.24 / 12.90`; GEE `13.48 / 13.39`; Cross-track `10.81 LB / 8.44 RB` | `0` tentacles / `0` crossings / `0` Majuli viol. |
| **`yangtze`** | `rivers/yangtze/config.yaml` | North / `32649`, `32650`, `32651` | **1,402.00** | 27 No-GEE tiles (`60x6 km`) | No-GEE 9-Step (`Yangtze_2022_NoGEE.gdb`, `688540c`) | LB `1,745.85` / RB `1,597.17` | `12.11 LB / 12.30 RB` (`85.34% / 86.79% <= 50 m`) | `0` tentacles / `0` crossings / `0` neg-ctrl (Gezhouba welded) |
| **`ucayali`** | `rivers/ucayali/config.yaml` | South / `32718` | **1,278.60** | 24 No-GEE tiles | No-GEE 9-Step (`Ucayali_2022_NoGEE.gdb`) | LB `1,764.67` / RB `1,737.41` | `11.57 LB / 11.71 RB` (`93.70% / 92.45% <= 50 m`) | `0` tentacles / `0` crossings / `0` neg-ctrl |
| **Total (`padawan`)** | — | — | **5,390.12** | — | — | — | — | — |

---

## 2. Detailed River & Reach Profiles

### 2.1 Ganga River (`ganga`) — India & Bangladesh
- **Configuration & Static Datum:** `rivers/ganga/config.yaml` specifies `reference_ground_length_km: 1770.80`, `datum.centerline_geojson: "rivers/ganga/centerline/ganga_centerline_wgs84.geojson"`, `REACH_TABLE` spanning 6 geomorphic reaches across UTM Zones `44N` (`EPSG:32644`) and `45N` (`EPSG:32645`). *(Note: the primary host directory also retains an untracked `Ganga_Centerline_WGS84.geojson` of `2,010.55 km` / `1,374` vertices extending beyond the 1,770.80 km Farakka-clipped corridor).*
- **Golden 2022 Baseline & Phase 5 Certification:** Spliced across `3` junctions (`max gap = 4.66e-10 m` LB / `0.0 m` RB, `7.162 km` Farakka trim) to **`LB 2,087.87 km` / `RB 2,004.45 km`** (`outputs/ganga/2022/tables/full_corridor_joined_summary.csv`). Stage 2 hydrologic audit retained `2,491` Domain-1 features (`1,777.51 km²`) while excluding `2,678` non-channel features (`290.53 km²`). Phase 5 YAML + DynamicUTM run certified **`Hausdorff = 0.000000e+00 m`** and **`0.0 m`** vertex delta across `23,966` LB / `22,988` RB vertices (`41.55 m` clearance, `-0.05 km` DynamicUTM length correction; `docs/GANGA_2022_PARITY_CERTIFICATION.md`).
- **Track 1 Zero-GEE 4-Reach Parity (`outputs/tables/nogee_vs_gee_parity_metrics.csv`):**
  - `gorge_test` (`EPSG:32644`): `0.0 m` shift, IoU `0.8753`, Agreement `99.91%`, LB/RB P50 `18.27 / 13.84 m`.
  - `piedmont_test` (`EPSG:32644`): `0.0 m` shift, IoU `0.8270`, Agreement `99.78%`, LB/RB P50 `4.28 / 3.86 m`.
  - `zamania_test` (`EPSG:32644`): `0.0 m` shift, IoU `0.9695`, Agreement `99.88%`, LB/RB P50 `4.26 / 1.64 m`.
  - `patna_wide` (`EPSG:32645`): `0.0 m` shift, IoU `0.8489`, Agreement `98.45%`, LB/RB P50 `5.10 / 5.14 m`.
- **2020 Extraction & 2020–2022 Migration (`outputs/ganga/2020/tables/full_corridor_joined_summary.csv`, `outputs/ganga/migration_2020_2022/migration_summary.json`):** `17` tiles (`30.0–1,755.0 km` station span), `LB 1,985.68 km` / `RB 1,912.89 km` (`16` junctions, `0` tentacles, `0` crossings). Across `3,591` cast transects, `3,325` (`92.59%`) yielded valid migration rates: mean EPR `-90.5 m/yr` LB (median `+6.9 m/yr`, P95 `1,086.86 m/yr`) and `-38.65 m/yr` RB (median `+4.54 m/yr`, P95 `808.42 m/yr`); mean channel width decreased from `1,830.5 m` (2020) to `1,572.2 m` (2022; `-258.3 m` mean, `+12.6 m` median).

### 2.2 Brahmaputra–Jamuna River (`brahmaputra_jamuna`) — India & Bangladesh
- **Configuration & Static Datum:** `rivers/brahmaputra_jamuna/config.yaml` (`reference_ground_length_km: 938.72`, `utm_zones: [32645, 32646, 32647]`), `BRAHMAPUTRA_SPEC` in `scripts/generate_river_static_datum.py`. Incorporates unilateral flank relief (`C_L(s), C_R(s)`) and an explicit **Majuli Island `460.15 km²` core protection mask** so mega-island terraces are not pruned as valley margins.
- **Dual-Track 9-Step Parity (`outputs/brahmaputra_jamuna/2022/tables/brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json`):** Compares `22` No-GEE tiles vs `7` GEE tiles under identical polygon-first 9-step extraction (24-layer FileGDB). Step 5 corridor envelope `9,486.98 km²` (No-GEE) vs `9,432.26 km²` (GEE); `LB/RB` UTM length `1,180.19 / 1,204.89 km` (No-GEE) vs `1,197.77 / 1,208.55 km` (GEE); water-edge P50 offset `13.24 / 12.90 m` (No-GEE) vs `13.48 / 13.39 m` (GEE); cross-track No-GEE vs GEE median discrepancy **`10.81 m LB / 8.44 m RB`**; `0` tentacles, `0` crossings, `0` Majuli violations.
- **2024 Extraction & 2022–2024 Migration (`outputs/brahmaputra_jamuna/2024/tables/full_corridor_joined_summary.csv`, `outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json`):** 2024 GEE: `7` tiles (`0–938.72 km`), `LB 1,108.9 km` / `RB 1,159.01 km`. Across `1,878` transects, `1,832` (`97.55%`) yielded valid rates: mean EPR `+177.86 m/yr` LB (median `+33.11 m/yr`, P95 `2,123.6 m/yr`) and `+124.4 m/yr` RB (median `+23.66 m/yr`, P95 `2,498.82 m/yr`); mean width widened from `7,467.1 m` (2022) to `8,071.6 m` (2024; `+604.5 m` mean, `+184.2 m` median). *(Earlier Phase 7 per-tile polyline splice rejected by user prior to 9-step restoration.)*

### 2.3 Yangtze River (`yangtze`) — China
- **Configuration & Static Datum (`688540c`):** `YANGTZE_SPEC` (`reference_ground_length_km: 1402.00`, Three Gorges Dam -> Zhenjiang terminus across `utm_zones: [32649, 32650, 32651]`, `27` No-GEE tiles `60x6 km`). Guided by the ArcGIS `.lyrx` centerline (`rivers/yangtze/centerline/yangtze_arcgis_lyrx_middle_lower_wgs84.geojson`) with Dijkstra pond-immunity settings (`closing_iterations=1, dry_land_cost=2000, belt_cost_scale=80, corridor_radius_deg=0.09`) plus avoid-boxes for Dongting Lake, Honghu, Paizhouwan, Longgan Lake, and Tangxun/Liangzi Lakes south of Wuhan.
- **Verified QA (`outputs/yangtze/2022/tables/nogee_9step_qa_report.json`):** `Yangtze_2022_NoGEE.gdb` (`2,386.5 s`, Step 1 `7,195.58 km²` -> Step 2 `3,644.12 km²` -> Step 5 `5,420.11 km²`) produced **`LB = 1,745.85 km`**, **`RB = 1,597.17 km`**, P50 boundary offsets **`12.11 m LB / 12.30 m RB`** (`P90: 95.22 / 79.12 m`; `85.34%` LB / `86.79%` RB within `50 m`), **`278.16 m`** min clearance, `0` tentacles, `0` crossings, and `0` negative-control violations.
- **Gezhouba Dam Gap Weld (`688540c`):** Replaced the earlier `1,487.30 km` baseline (`b9c129c`) that suffered a `32.75 km²` upstream disconnection at Gezhouba Dam / Xiling Gorge (`D6`). Adding Section 5 mainstem component welding in `bridge_channel_gaps()` (`gap_d <= 1,500 m` spillway DEM bypass) welded the upstream Xiling Gorge reach cleanly into the continuous whole-corridor envelope.

### 2.4 Ucayali–Upper Amazon River (`ucayali`) — Peru
- **Configuration & Static Datum:** `rivers/ucayali/config.yaml`, `UCAYALI_SPEC`, `reference_ground_length_km: 1278.60` in **Southern Hemisphere UTM Zone 18S (`EPSG:32718`)**, `24` No-GEE tiles. Chosen specifically to stress-test multi-oxbow high-sinuosity anabranching and Southern-Hemisphere UTM projection logic.
- **Committed QA (`outputs/ucayali/2022/tables/nogee_9step_qa_report.json`):** `Ucayali_2022_NoGEE.gdb` (`3,743.42 s`) produced `LB = 1,764.67 km`, `RB = 1,737.41 km`, P50 boundary offsets **`11.57 m LB / 11.71 m RB`**, **`93.70%` LB and `92.45%` RB within `<= 50 m`** of the water edge, `69.77 m` min clearance, `0` tentacles, `0` crossings, and `0` negative-control violations.

---

## 3. Auxiliary, Toolbox & Legacy Reaches

### 3.1 Packaged Toolbox Sample Reach (`sample_data/left_bank.shp`, `right_bank.shp`)
- **On-Disk Verified Truth:** Projected in `EPSG:32643` (`WGS_1984_UTM_Zone_43N`, bbox `707,086.8–718,292.0 E`, `3,186,295.7–3,228,516.2 N` -> WGS84 `77.1216°E–77.2445°E, 28.7876°N–29.1665°N`, Yamuna reach north of Delhi). DBFs contain **4 epochs**: `26/11/2013`, `17/10/2016`, `24/11/2019`, `15/10/2022` (`DSAS_uncy = 3.0`), with bankline lengths `55.81–59.00 km` (LB) and `54.81–59.36 km` (RB).
- **Documentation Discrepancy Alert:** `sample_data/README.md` describes `13` epochs spanning `2000–2024` (reflecting the larger Ghaghra `Banklines.gdb` research study rather than the 4-epoch Yamuna shapefile packaged in `sample_data/`).

### 3.2 Ghaghra Ayodhya ML Benchmark (`ghaghra_ayodhya` — External `Banklines.gdb`)
- Primary training/validation dataset for `RiverMigrationForecaster.py` and `tests/toolbox_legacy/run_advanced_experimental_suite.py`: `668` transects across `13` epochs (`2000–2024`), generating `52,104` multi-horizon migration observations (`3a1bd6b6/walkthrough.md`).

### 3.3 Minor Experimental Artifact (`kulgam_osm`)
- `kulgam_osm.geojson` exists on the primary host workspace as an empty GeoJSON FeatureCollection (`0` features); it is untracked in git and excluded from the continental benchmark suite.

---

## 4. Canonical 24-Layer Intermediate FileGDB Schema
Both GEE and Zero-GEE 9-step extraction tracks materialize an identical **24-layer FileGDB** (`scripts/extract_corridor_full_9step.py`), enabling pixel-to-vector auditability from raw WorldCover/Sentinel/Landsat masks through DEM/HAND clamping, morphological gap bridging, island preservation, Dijkstra centerline extraction, and final topologically clean Left/Right banklines.
