# Multi-River Benchmark Compendium

**Purpose:** Profiles every river corridor and benchmark reach processed by `RiverAnalysisTool` (`5,390.12 km` of configured continental static datum across 4 major rivers, plus `sample_data/` and the Ghaghra forecasting dataset), linking each geography to its verified YAML config, extraction QA metrics, migration statistics, and proof figures.  
**Audience:** Co-authors writing the study-area and experimental-setup sections, and engineers validating changes against existing corridors. Companion YAML index: [`river_inventory.yaml`](./river_inventory.yaml).

---

## Why These Four Continental Rivers Were Chosen

Testing a river extraction engine on a single meandering floodplain hides almost every failure mode that matters globally. The four continental corridors in `rivers/` were selected to break different assumptions in sequence:

- **Ganga (`1,770.80 km`, India & Bangladesh):** Exercises the steepest morphological gradient in one continuous run—from confined Himalayan bedrock gorges at Devprayag (`250 m` wide) across piedmont gravel fans at Haridwar, alluvial meanders past Kanpur and Varanasi, wide multi-thread braidplains at Patna and Kahalgaon, down to Farakka.
- **Brahmaputra–Jamuna (`938.72 km`, India & Bangladesh):** Stress-tests hyper-braided channel belts up to `22 km` wide (`corridor_half_width_m = 22,000 m`), rapid monsoon bar reworking, asymmetric valley confinement near Guwahati, and mid-river island protection around Majuli Island (`460.15 km²`). Also serves as the continental dual-track (Zero-GEE vs. GEE) benchmark.
- **Middle–Lower Yangtze (`1,402.00 km`, China):** Tests human-modified floodplains with dense aquaculture ponds near Paizhouwan, lateral lake junctions (Dongting, Poyang, Longgan, Tangxun/Liangzi), and transverse concrete hydraulic infrastructure (Gezhouba Dam below Three Gorges).
- **Ucayali–Upper Amazon (`1,278.60 km`, Peru):** Validates Southern Hemisphere projection handling (`EPSG:32718`), persistent tropical cloud cover requiring Landsat void-infill, and hyper-sinuous oxbow-rich meandering transitioning into Upper Amazon anabranching near Iquitos.

![Cross-Continental Bankline Extraction Benchmark](../figures/doc_01_continental_4river_overview.png)

---

## 1. Continental River Summary Matrix (`padawan` / `688540c`)

| River Key | Config File | Hemisphere / UTM EPSG | Configured Datum (km) | Tile Grid | Verified Tracks | LB / RB UTM Length (km) | Wet-Edge P50 LB / RB (m) | Topological QA (Tent / Cross / Simple) |
| :--- | :--- | :--- | ---: | :--- | :--- | :---: | :---: | :---: |
| **`ganga`** | [`rivers/ganga/config.yaml`](../../rivers/ganga/config.yaml) | North / `32644`, `32645` | **1,770.80** *(full host geojson: `2,010.55`)* | 17 GEE tiles (2020) | GEE 2022 Golden + Phase 5 Parity; GEE 2020; Track 1 4-reach | 2022: `2,087.87 / 2,004.45`<br/>2020: `1,985.68 / 1,912.89` | Track-1 4-reach: `1.64–18.27`<br/>2022 Parity: `0.00` (`Hausdorff=0`) | `0 / 0 / True` |
| **`brahmaputra_jamuna`** | [`rivers/brahmaputra_jamuna/config.yaml`](../../rivers/brahmaputra_jamuna/config.yaml) | North / `32645`, `32646`, `32647` | **938.72** | 22 No-GEE / 7 GEE tiles | Dual-Track 9-Step (2022); GEE 2024 & Migration | 2022 No-GEE: `1,180.19 / 1,204.89`<br/>2022 GEE: `1,197.77 / 1,208.55` | No-GEE: `13.24 / 12.90`<br/>GEE: `13.48 / 13.39` | `0 / 0 / True` (`0` Majuli viol.) |
| **`yangtze`** | [`rivers/yangtze/config.yaml`](../../rivers/yangtze/config.yaml) | North / `32649`, `32650`, `32651` | **1,402.00** | 27 No-GEE tiles (`60x6 km`) | No-GEE 9-Step (`688540c`, Gezhouba welded) | `1,745.85 / 1,597.17` | `12.11 / 12.30` (`85.34% / 86.79% <= 50 m`) | `0 / 0 / True` (`0` neg-ctrl) |
| **`ucayali`** | [`rivers/ucayali/config.yaml`](../../rivers/ucayali/config.yaml) | South / `32718` | **1,278.60** | 24 No-GEE tiles (`60x6 km`) | No-GEE 9-Step (`5b12384`) | `1,764.67 / 1,737.41` | `11.57 / 11.71` (`93.70% / 92.45% <= 50 m`) | `0 / 0 / True` (`0` neg-ctrl) |
| **Total** | — | 7 UTM zones | **5,390.12** | — | — | — | — | — |

---

## 2. Detailed River & Reach Profiles

### 2.1 Ganga River (`ganga`) — India & Bangladesh

- **Static Datum & Config:** [`rivers/ganga/config.yaml`](../../rivers/ganga/config.yaml) (`reference_ground_length_km: 1770.80`) defines 6 geomorphic regimes across UTM Zones `44N` (`EPSG:32644`) and `45N` (`EPSG:32645`). An older untracked full-extent GeoJSON (`2,010.55 km`, `1,374` vertices) is preserved in `local_archive/stray_geojson/Ganga_Centerline_WGS84.geojson`.
- **Golden 2022 Extraction & Phase 5 Parity:** Four audited corridor segments (`Upstream_v1_8 -> Oct15_fill(Bijnor) -> Stage3 -> Oct15_fill(Munger-Farakka)`) spliced across `3` junctions (`max gap = 4.66e-10 m` LB / `0.0 m` RB, `7.162 km` Farakka trim) to **`LB 2,087.87 km / RB 2,004.45 km`** ([`outputs/ganga/2022/tables/full_corridor_joined_summary.csv`](../../outputs/ganga/2022/tables/full_corridor_joined_summary.csv)). Phase 5 YAML + Dynamic UTM generalization matched that golden baseline with **`Hausdorff = 0.000000e+00 m`** and **`0.0 m` vertex delta** across `23,966` LB / `22,988` RB vertices (`41.55 m` min clearance; verified in [`tests/test_benchmark_parity.py`](../../tests/test_benchmark_parity.py)).
- **Track 1 Four-Reach Parity ([`outputs/tables/nogee_vs_gee_parity_metrics.csv`](../../outputs/tables/nogee_vs_gee_parity_metrics.csv)):** `gorge_test` (`IoU=0.8753`, `P50 18.27/13.84 m`), `piedmont_test` (`IoU=0.8270`, `P50 4.28/3.86 m`), `zamania_test` (`IoU=0.9695`, `P50 4.26/1.64 m`), `patna_wide` (`IoU=0.8489`, `P50 5.10/5.14 m`) — all at `0.0 m` grid phase shift.
- **2020 Extraction & 2020–2022 Migration:** 2020 GEE (`17` tiles) yielded `LB 1,985.68 km / RB 1,912.89 km`. Fixed-datum `500 m` migration across `3,325 / 3,591` valid transects (`92.59%`) recorded median EPR `+6.90 m/yr` (LB) / `+4.54 m/yr` (RB), with mean belt width contracting from `1,830.5 m` (2020) to `1,572.2 m` (2022; `-258.3 m` mean; [`outputs/ganga/migration_2020_2022/migration_summary.json`](../../outputs/ganga/migration_2020_2022/migration_summary.json)).

![Ganga 2020 vs 2022 Banklines and Migration](../../outputs/figures/ganga_2020_vs_2022_banklines_and_migration.png)

### 2.2 Brahmaputra–Jamuna River (`brahmaputra_jamuna`) — India & Bangladesh

- **Static Datum & Config:** [`rivers/brahmaputra_jamuna/config.yaml`](../../rivers/brahmaputra_jamuna/config.yaml) (`938.72 km`, `EPSG:32645/32646/32647`) incorporates a **`460.15 km²` Majuli Island core protection mask** inside [`negative_control_masks.geojson`](../../rivers/brahmaputra_jamuna/negative_control_masks.geojson) so mid-channel agricultural terraces are preserved cleanly without triggering valley-wall clipping.
- **2022 Dual-Track 9-Step Parity ([`brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json`](../../outputs/brahmaputra_jamuna/2022/tables/brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json)):** Compares `22` No-GEE tiles against `7` GEE tiles under the identical 9-step engine: Step 5 channel belt `9,486.98 km²` (No-GEE) vs. `9,432.26 km²` (GEE); `LB/RB` UTM length `1,180.19 / 1,204.89 km` (No-GEE) vs. `1,197.77 / 1,208.55 km` (GEE); cross-track No-GEE vs. GEE median offset **`10.81 m` LB / `8.44 m` RB**; `0` tentacles, `0` crossings, `0` Majuli violations.
- **2024 Extraction & 2022–2024 Migration:** 2024 GEE (`7` tiles) produced `LB 1,108.90 km / RB 1,159.01 km`. Across `1,832 / 1,878` valid `500 m` transects (`97.55%`), median EPR reached `+33.11 m/yr` (LB) / `+23.66 m/yr` (RB) (`mean +177.86 / +124.40 m/yr`), while mean belt width widened from `7,467.1 m` to `8,071.6 m` (`+604.5 m`; [`outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json`](../../outputs/brahmaputra_jamuna/migration_2022_2024/migration_summary.json)).

![Brahmaputra 2022 Dual-Track Overlay](../../outputs/figures/brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png)

![Ganga and Brahmaputra Multi-Epoch Migration Comparison](../figures/doc_03_multi_epoch_migration_comparison.png)

### 2.3 Middle–Lower Yangtze River (`yangtze`) — China

- **Static Datum & Config (`688540c`):** [`rivers/yangtze/config.yaml`](../../rivers/yangtze/config.yaml) (`1,402.00 km`, Three Gorges Dam to Zhenjiang across `EPSG:32649/32650/32651`) uses the ArcGIS `.lyrx`-derived guide ([`yangtze_arcgis_lyrx_middle_lower_wgs84.geojson`](../../rivers/yangtze/centerline/yangtze_arcgis_lyrx_middle_lower_wgs84.geojson)), Dijkstra pond-immunity settings (`closing_iterations=1, dry_land_cost=2000, belt_cost_scale=80, corridor_radius_deg=0.09`), and 5 avoid-boxes excluding Dongting, Honghu, Paizhouwan, Longgan, and Tangxun/Liangzi lakes.
- **2022 No-GEE 9-Step QA (`Yangtze_2022_NoGEE.gdb`, `2,386.5 s`):** Across `27` tiles (`60x6 km`), Step 1 extracted `7,195.58 km²` (`17,443` polygons), Step 2 retained `3,644.12 km²` (`2,072` active polygons), and Step 5 formed a `5,420.11 km²` corridor belt yielding **`LB = 1,745.85 km`** and **`RB = 1,597.17 km`**. Median wet-edge offsets are **`12.11 m LB / 12.30 m RB`** (`P90: 95.22 / 79.12 m`; `85.34% / 86.79% <= 50 m`), min clearance `278.16 m`, `0` tentacles, `0` crossings, and `0` negative-control violations ([`outputs/yangtze/2022/tables/nogee_9step_qa_report.json`](../../outputs/yangtze/2022/tables/nogee_9step_qa_report.json)). Section 5 mainstem component welding in `bridge_channel_gaps()` resolved the earlier `32.75 km²` Gezhouba Dam upstream disconnection seen in `b9c129c`.

![Yangtze 2022 No-GEE 9-Step Extraction](../../outputs/figures/yangtze_2022_nogee_9step_over_raw_water.png)

### 2.4 Ucayali–Upper Amazon River (`ucayali`) — Peru

- **Static Datum & Config:** [`rivers/ucayali/config.yaml`](../../rivers/ucayali/config.yaml) (`1,278.60 km`, Southern Hemisphere **`EPSG:32718`**) spans from Atalaya across hyper-active meander belts (`Pucallpa–Contamana–Orellana–Requena`) to Upper Amazon anabranching near Iquitos (`24` tiles).
- **2022 No-GEE 9-Step QA (`Ucayali_2022_NoGEE.gdb`, `3,743.42 s`):** Step 1 `1,835.09 km²` (`1,385` polys) -> Step 2 `1,588.23 km²` (`575` polys) -> Step 5 `2,419.03 km²`, yielding **`LB = 1,764.67 km / RB = 1,737.41 km`**, wet-edge offsets **`11.57 m LB / 11.71 m RB`** (`P90: 21.85 / 22.94 m`; **`93.70% / 92.45% <= 50 m`**), `69.77 m` min clearance, `0` tentacles, `0` crossings, and `0` negative-control violations ([`outputs/ucayali/2022/tables/nogee_9step_qa_report.json`](../../outputs/ucayali/2022/tables/nogee_9step_qa_report.json)).

![Ucayali 2022 No-GEE 9-Step Extraction](../../outputs/figures/ucayali_2022_nogee_9step_over_raw_water.png)

---

## 3. Toolbox Sample Data & Auxiliary Benchmarks

- **Packaged Toolbox Test Reach (`sample_data/left_bank.shp`, `right_bank.shp`):** Projected in `EPSG:32643` (UTM Zone `43N`, Yamuna reach north of Delhi; `77.1216°E–77.2445°E, 28.7876°N–29.1665°N`). Contains **4 epochs** (`26/11/2013`, `17/10/2016`, `24/11/2019`, `15/10/2022`, `DSAS_uncy = 3.0 m`), bank lengths `55.81–59.00 km` (LB) and `54.81–59.36 km` (RB). Drives both [`tests/test_pylib_zero_arcpy.py`](../../tests/test_pylib_zero_arcpy.py) and [`tests/test_pylib_vs_toolbox_parity.py`](../../tests/test_pylib_vs_toolbox_parity.py) (`89` non-crossing transects at `500 m` spacing). *(Note: [`sample_data/README.md`](../../sample_data/README.md) references a 13-epoch `2000–2024` span from the larger Ghaghra study rather than the 4-epoch Yamuna shapefiles.)*
- **Ghaghra Ayodhya ML Benchmark (`Banklines.gdb`):** External `668`-transect, `13`-epoch (`2000–2024`) dataset (`52,104` pairwise transitions) used to generate [`docs/benchmarks/benchmark_model_comparison.csv`](../benchmarks/benchmark_model_comparison.csv) and [`docs/benchmarks/data_scaling_curves.csv`](../benchmarks/data_scaling_curves.csv).
- **Auxiliary Artifact (`kulgam_osm.geojson`):** Archived empty GeoJSON (`0` features) moved to `local_archive/stray_geojson/kulgam_osm.geojson`.
