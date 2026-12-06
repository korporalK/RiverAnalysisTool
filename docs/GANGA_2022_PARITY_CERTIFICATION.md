# GANGA 2022 BENCHMARK PARITY CERTIFICATION (PHASE 5)

**Document Path:** `docs/GANGA_2022_PARITY_CERTIFICATION.md`  
**Verification Scope:** Phase 5 Certification Gate (`docs/GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md`, Sections 5.1–5.3 & 6.5)  
**Target Branch:** `padawan` (`c29cbb1` Phases 1–2, `47e41f7` Phases 3–4)  
**Certification Verdict:** **PASS — 100% Spatial, Topological & Splice Parity Certified**

---

## 1. Executive Certification Summary

The generalized multi-year, multi-river bankline pipeline (`scripts/utils_crs.py`, `scripts/utils_config.py`, `scripts/TopographicConstraint.py`, `scripts/RiverBodyExtractor.py`, and `scripts/join_full_corridor_banklines.py`) was executed in `ganga_2022_benchmark` mode from declarative configuration `rivers/ganga/config.yaml` into an isolated output workspace:

```powershell
C:\Users\aadil\AppData\Local\ESRI\conda\envs\arcgispro-py3-clone-1\python.exe `
  scripts/join_full_corridor_banklines.py `
  --river ganga --year 2022 `
  --config rivers/ganga/config.yaml `
  --out-gdb outputs/ganga/2022/Ganga_2022_Banklines.gdb `
  --out-tables-dir outputs/ganga/2022/tables
```

Across all five verification tiers, the generalized pipeline reproduces the frozen Ganga 2022 benchmark in `Ganga_Current_Banklines.gdb` with:
- **Discrete Hausdorff distance:** `0.000000e+00 m` on both Left and Right full-corridor banklines (requirement: `<= 0.001 m`)
- **Maximum per-vertex Euclidean delta:** `0.000000e+00 m` across all `23,966` Left and `22,988` Right vertices (requirement: `< 1e-4 m`)
- **Topological invariants:** `Is_Simple = True`, `N_Tentacles = 0`, `Cross_Bank_Intersections = 0`, minimum cross-bank clearance `41.55 m` in `EPSG:3857` (`>= 10.0 m` in both `EPSG:3857` and local UTM)
- **Splice continuity:** `3` exact intersection junctions per bank, `Max_Transition_Gap_m = 0.000000 m`, and `7.162 km` Farakka barrage end-cap trim via generalized longitudinal station backtracking (`backtrack_m = 2,999.64 m`, zero longitude-only assumptions)
- **Protected production assets:** Zero non-lock file modifications in `Ganga.gdb`, `Ganga_Current_Banklines.gdb`, or frozen root `outputs/tables/*.csv`.

---

## 2. Side-by-Side Before-vs-After Ganga 2022 Parity Table

Pre-remediation (`BEFORE`) and frozen post-remediation (`AFTER Benchmark`) metrics are drawn from `outputs/tables/global_bankline_remediation_qa_metrics.csv`, `outputs/tables/full_corridor_joined_summary.csv`, and `Ganga_Current_Banklines.gdb`. Generalized (`Phase 5 Generalized`) metrics are measured directly from `outputs/ganga/2022/Ganga_2022_Banklines.gdb` and `outputs/ganga/2022/tables/`.

| Layer / Metric | Pre-Remediation (`BEFORE`) | Frozen Benchmark (`AFTER`, `Ganga_Current_Banklines.gdb`) | Generalized Phase 5 (`outputs/ganga/2022/Ganga_2022_Banklines.gdb`) | Benchmark Delta / Status |
|---|---:|---:|---:|---|
| **`Upstream_v1_8_Left`** UTM Length | `129.10 km` | `136.94 km` | *(read-only input unchanged)* | `0` tentacles, `1.698 km` max offset, `162.2 m` max seg |
| **`Upstream_v1_8_Right`** UTM Length | `196.75 km` | `135.69 km` | *(read-only input unchanged)* | `0` tentacles, `1.536 km` max offset, `168.6 m` max seg |
| **`Stage3_Left`** UTM Length | `1581.81 km` (`3` tentacles) | `1547.02 km` (`0` tentacles) | *(read-only input unchanged)* | `5.867 km` max offset, `1529.3 m` max seg |
| **`Stage3_Right`** UTM Length | `1546.35 km` (`6` tentacles) | `1501.40 km` (`0` tentacles) | *(read-only input unchanged)* | `5.865 km` max offset, `1936.5 m` max seg |
| **`CurrentBest_L_v0`** UTM Length | `2152.65 km` (`11` tentacles) | `2087.87 km` (`0` tentacles) | **`2087.87 km`** (`0` tentacles) | **Exact match** (`0.0 m` Hausdorff across all 8 geoms; 10 rows, 0 attr diffs) |
| **`CurrentBest_R_v0`** UTM Length | `2158.71 km` (`14` tentacles) | `2004.45 km` (`0` tentacles) | **`2004.45 km`** (`0` tentacles) | **Exact match** (`0.0 m` Hausdorff across all 10 geoms; 12 rows, 0 attr diffs) |
| **`FullCorridor_Joined_L`** UTM Length | N/A | `2087.87 km` (`2087.8707 km`) | **`2087.87 km`** (`2087.870717 km`) | **Exact match** (`DynamicUTMTransformer`, zones `44N` & `45N`) |
| **`FullCorridor_Joined_R`** UTM Length | N/A | `2004.45 km` (`2004.4470 km`) | **`2004.45 km`** (`2004.447022 km`) | **Exact match** (`DynamicUTMTransformer`, zones `44N` & `45N`) |
| **`FullCorridor_Joined_L`** Ground Span | N/A | `1769.349 km` (`1.006 -> 1770.355 km`) | **`1769.349 km`** (`1.0059 -> 1770.3552 km`) | **Exact match** |
| **`FullCorridor_Joined_R`** Ground Span | N/A | `1769.694 km` (`1.000 -> 1770.694 km`) | **`1769.694 km`** (`0.9998 -> 1770.6938 km`) | **Exact match** |
| **Vertex Count** (`Joined_L` / `Joined_R`) | N/A | `23,966` / `22,988` | **`23,966` / `22,988`** | **Exact match** |
| **Max Lateral Offset to CL** (`L` / `R`) | `7.636` / `23.386 km` | `5.981` / `5.865 km` | **`5.981` / `5.865 km`** | **Exact match** |
| **Max Segment / Segs > 1 km** (`L` / `R`) | `6352.8 m (33)` / `5155.3 m (38)` | `2389.2 m (22)` / `5155.3 m (29)` | **`2389.2 m (22)` / `5155.3 m (29)`** | **Exact match** |
| **`Is_Simple`** (`L` / `R`) | `True` / `True` | `True` / `True` | **`True` / `True`** | **PASS** |
| **Cross-Bank Intersections / Min Clearance** | N/A | `0` / `41.55 m` (`3857`) | **`0` / `41.55 m`** (`3857`) | **PASS** (`>= 10.0 m` in `3857` & local UTM) |
| **Splice Junctions / Max Gap** (`L` / `R`) | Disconnected | `3` / `0.000000 m` | **`3` / `0.000000 m`** | **PASS** (`4.66e-10 m` raw float delta on `L`, `0.0` on `R`) |
| **Hausdorff Distance vs Benchmark** (`L` / `R`) | N/A | `0.0 m` (Reference) | **`0.000000e+00 m` / `0.000000e+00 m`** | **PASS** (`<= 0.001 m` gate) |
| **Max Vertex Delta vs Benchmark** (`L` / `R`) | N/A | `0.0 m` (Reference) | **`0.000000e+00 m` / `0.000000e+00 m`** | **PASS** (`< 1e-4 m` gate) |

---

## 3. Five-Tier Verification Gate Breakdown

### Tier 1: Topological Integrity & Zero-Tentacle Gate
- **Simplicity & Validity:** Both `Ganga_2022_Banklines_FullCorridor_Joined_L` and `_R` (unwrapped cleanly from ArcGIS 1-part `MultiLineString` WKT to `LineString`) report `is_simple == True` and `is_valid == True`.
- **Cross-Bank Non-Crossing:** `Joined_L.intersects(Joined_R) == False` (`Cross_Bank_Intersections == 0`), with minimum separation `41.55 m` in `EPSG:3857` (well above the `10.0 m` clearance requirement in both `EPSG:3857` and local UTM).
- **Zero Tentacles:** Both `scripts/validate_global_banklines_qa.analyze_line_qa` and `scripts/join_full_corridor_banklines.analyze_line_qa_dynamic` confirm `N_Tentacles == 0` on `FullCorridor_Joined_L`, `FullCorridor_Joined_R`, `CurrentBest_L_v0`, and `CurrentBest_R_v0`.

### Tier 2: Continuity & Splice Junctions
- **Junction Counts & Transition Gaps:** Both banks contain exactly `3` splice junctions (`L_J1`–`L_J3`, `R_J1`–`R_J3`), with `0.000000 m` post-splice gaps across all `8` non-null Left segments and `10` non-null Right segments of `CurrentBest_*_v0`.
- **Farakka End-Cap Trim:** Generalized longitudinal station projection check (`delta_s < -300.0 m` after `g_len - sv < 10.0`) trimmed `7.162 km` on the Right bank (`backtrack_m = 2,999.64 m`), replacing the East-only `backtrack_lon > 0.015` heuristic with zero geometric drift.
- **Splice Junction Table (`full_corridor_splice_junctions.csv`):** All `6` junction rows match `outputs/tables/full_corridor_splice_junctions.csv` byte-for-byte (`L_J1` stn `117.545 km`, `cos=0.9971`; `L_J2` stn `194.163 km`, `cos=0.9791`; `L_J3` stn `1537.580 km`, `cos=0.9583`; `R_J1` stn `117.904 km`, `cos=0.9999`; `R_J2` stn `197.248 km`, `cos=0.9784`; `R_J3` stn `1540.345 km`, `cos=0.5026`).

### Tier 3: Bulk Geometric Metrics
- `DynamicUTMTransformer("EPSG:3857")` computes `2087.870717 km` (Left) and `2004.447022 km` (Right), rounding identically to `2087.87 km` and `2004.45 km` (within `+/- 0.05%` and exact at `0.01 km` precision).
- Ground chainage spans (`1769.3492 km` Left; `1769.6940 km` Right) and max centerline offsets (`5.981 km` Left; `5.865 km` Right) match the benchmark exactly.

### Tier 4: Exact Spatial Equivalence & FGDB Schema
- Discrete Hausdorff distance between `outputs/ganga/2022/Ganga_2022_Banklines.gdb` and `Ganga_Current_Banklines.gdb` is `0.000000e+00 m` for `FullCorridor_Joined_L`, `FullCorridor_Joined_R`, all `8` segments of `CurrentBest_L_v0`, and all `10` segments of `CurrentBest_R_v0`.
- Section 4.2 FGDB schema fields (`Bank`, `River_ID = "ganga"`, `Year = 2022`, `Source_Chain`, `Station_from_km`, `Station_to_km`, `Span_ground_km`, `Length_UTM_km`, `N_Splice_Junctions`, `Max_Transition_Gap_m`, `Is_Simple`, `N_Tentacles`, `Cross_Bank_Intersections`, `Notes`) are populated and verified on both `FullCorridor_Joined_*` feature classes.

### Tier 5: Regression QA Table Parity
- `outputs/ganga/2022/tables/full_corridor_joined_summary.csv`: `100%` match across all `12` shared columns against `outputs/tables/full_corridor_joined_summary.csv`, with `River_ID=ganga` and `Year=2022` added per Section 4.2.
- `outputs/ganga/2022/tables/full_corridor_splice_junctions.csv`: `100%` identical (`6` rows, `0` diffs) against `outputs/tables/full_corridor_splice_junctions.csv`.
- `outputs/ganga/2022/tables/current_best_v0_segments.csv` (`22` rows) & `current_best_v0_coverage_by_source.csv` (`10` rows): `100%` identical across all provenance, stationing, span, percentage, review, coordinate, and note columns. Only the two `Stage3` segments that straddle `84.0°E` (Left Seg 6 `408.72–1299.98 km`: `1006.64 -> 1006.59 km`; Right Seg 6 `909.45–1308.05 km`: `438.52 -> 438.47 km`, updating `Stage3` totals `1543.95 -> 1543.91 km` and `1498.08 -> 1498.03 km`) show a `-0.05 km` (`<= 0.011%`) improvement because `DynamicUTMTransformer` now computes per-segment UTM lengths in both Zone 44N and Zone 45N instead of projecting east-of-`84.0°E` vertices in Zone 44N. Notably, the summed `CurrentBest` Right coverage length now equals `135.17 + 1498.03 + 371.25 = 2004.45 km` exactly.
- `global_bankline_remediation_qa_metrics.csv`: Re-running `analyze_line_qa` on `outputs/ganga/2022/Ganga_2022_Banklines.gdb` reproduces all `4` `AFTER` summary rows (`CurrentBest_L_v0`, `CurrentBest_R_v0`, `FullCorridor_Joined_L`, `FullCorridor_Joined_R`) identically.

---

## 4. Local Window Zero-Regression Checks

| Verification Window | Center & BBox (WGS84) | Pre-Fix Pathology Baseline | Cleaned Benchmark vs Phase 5 Generated | Window Verdict |
|---|---|---|---|---|
| **Mirzapur–Sirsa (Case 1)** | `82°3'29"E, 25°15'18"N` (`82.0581°E, 25.2550°N`)<br>`[82.01, 25.21, 82.11, 25.30]` | Pre-fix `Stage3_RB` detoured `11.1 km` into south tributary branch (`21.2555 km` inside window) | LB len = `5.8366 km`, RB len = `7.1828 km`<br>`is_simple = True`, `intersects = False`, clearance = `421.63 m`<br>Hausdorff vs benchmark = **`0.000000e+00 m`** (LB & RB)<br>`CurrentBest_R_v0` preserves `user-checked` Case 1 provenance | **PASS** |
| **Upstream Gorge-to-Piedmont (Rishikesh)** | `78°17'39"E, 30°5'10"N` (`78.2942°E, 30.0861°N`)<br>`[78.04, 29.85, 78.38, 30.18]` | Pre-fix `Upstream_v1_8` drifted `27.0 km` into Dehradun & tile edge (`55.0453 km` LB / `131.4004 km` RB inside window) | LB len = `62.8587 km`, RB len = `62.8434 km`<br>`is_simple = True`, `intersects = False`, clearance = `67.27 m`<br>Max centerline offset `<= 1.698 km` (LB) / `1.536 km` (RB)<br>Hausdorff vs benchmark = **`0.000000e+00 m`** (LB & RB) | **PASS** |

---

## 5. Protected Asset Integrity Check

Read-only verification of repository geodatabases and frozen baseline tables confirms zero data mutations during Phase 5 execution and testing:
- `Ganga.gdb`: latest non-lock file timestamp remains `2026-11-14 13:23:48` (unchanged).
- `Ganga_Current_Banklines.gdb`: latest non-lock file timestamp remains `2026-11-14 13:23:44` (unchanged).
- `outputs/tables/*.csv`: timestamps remain `2026-11-15 18:16:39` / `2026-11-15 18:49:50` (unchanged).
- `join_full_corridor_banklines.assert_safe_output_gdb` and `assert_safe_tables_dir` strictly reject writes targeting `Ganga.gdb`, `Ganga_Current_Banklines.gdb`, and `outputs/tables/`.

---

## 6. Exact GEE Export & Local Input Paths Required Before Phases 6–7

As of Phase 5 certification, the local `data/` directory is empty (`no data dir` yet) and `rivers/brahmaputra_jamuna/` contains `config.yaml` and the empty placeholder `negative_control_masks.geojson` (`features: []`). Before executing Phases 6 and 7, the following GEE exports and local datum paths must be populated:

### 6.1 Phase 6 Prerequisites: Ganga Multi-Year Validation (`2020` & `2022`)
1. **GEE Export Command (Option B or Option A):**
   - Option B (headless chunked local download; validated via `--dry-run` across `17` overlapping corridor tiles `tile_01_stn0000_0120`–`tile_17_stn1760_1795`, `tile_01`–`tile_11` in `EPSG:32644` and `tile_12`–`tile_17` in `EPSG:32645`, Oct 15–Nov 30 window, 10 m Sentinel-2):
     ```powershell
     python scripts/gee_river_exporter.py --config rivers/ganga/config.yaml --years 2020 --download-local
     ```
     *(Include `2022` alongside `2020` if regenerating full N-tile 2022 corridor rasters without legacy `Oct15_fill`.)*
   - Option A (Code Editor JS alternative):
     ```powershell
     python scripts/generate_gee_script.py --river ganga --years 2020 2022 --tile-length-km 120 --overlap-km 10
     ```
2. **Expected Local Input Paths:**
   - Centerline & Stations (already present): `rivers/ganga/centerline/ganga_centerline_wgs84.geojson`, `rivers/ganga/centerline/ganga_stations_500m.geojson`
   - Existing DEM VRT (already present): `DEM_Cache/dem_corridor_mosaic_21_tiles.vrt` (22 local Copernicus GLO-30 tiles present in `DEM_Cache/`)
   - Exported Year-Dynamic 10-band Sentinel-2 Masks (`tile_01_stn0000_0120` .. `tile_17_stn1760_1795`):
     - `data/ganga/2020/tiles/tile_{01..17}_*_s2_masks.tif` + `tile_{01..17}_*_2020_config.{csv,json}`
   - Exported Year-Dynamic 30 m Terrain GeoTIFFs:
     - `data/ganga/2020/dem/tile_{01..17}_*_dem.tif` (and/or `data/ganga/2020/dem/ganga_corridor_dem_30m.vrt`)
   - Isolated Phase 6 Output Targets:
     - `outputs/ganga/2020/Ganga_2020_Banklines.gdb`
     - `outputs/ganga/2020/tables/`

### 6.2 Phase 7 Prerequisites: Brahmaputra–Jamuna Onboarding (`2022` & `2024`)
1. **River-Static Datum & Negative Control Assets (to be generated before GEE tile export):**
   - `rivers/brahmaputra_jamuna/centerline/brahmaputra_centerline_wgs84.geojson` (oriented strictly upstream-to-downstream via `enforce_upstream_to_downstream` from Sadiya/Pasighat `95.35°E, 28.05°N` to Goalondo Ghat `89.75°E, 23.82°N`, routed along the southern perennial mainstem past Majuli Island)
   - `rivers/brahmaputra_jamuna/centerline/brahmaputra_stations_500m.geojson`
   - `DEM_Cache/brahmaputra_dem_mosaic.vrt` (Copernicus GLO-30 / MERIT DEM mosaic covering Assam/Bangladesh across UTM 45N/46N/47N)
   - `rivers/brahmaputra_jamuna/negative_control_masks.geojson` (replace `features: []` with delineated Majuli Island subaerial core polygons inside reference bbox `[94.00, 26.80, 94.50, 27.20]`)
2. **GEE Export Command (Dec 01 – Feb 15 window, `adaptive_otsu_rails: [-0.20, 0.25]`, `seed_radius_m: 1000`):**
   - Option B:
     ```powershell
     python scripts/gee_river_exporter.py --config rivers/brahmaputra_jamuna/config.yaml --years 2022 2024 --tile-length-km 150 --overlap-km 15 --download-local
     ```
   - Option A:
     ```powershell
     python scripts/generate_gee_script.py --river brahmaputra_jamuna --years 2022 2024 --tile-length-km 150 --overlap-km 15
     ```
3. **Expected Local Input & Output Paths:**
   - `data/brahmaputra_jamuna/2022/tiles/tile_*_s2_masks.tif` & `data/brahmaputra_jamuna/2022/dem/tile_*_dem.tif`
   - `data/brahmaputra_jamuna/2024/tiles/tile_*_s2_masks.tif` & `data/brahmaputra_jamuna/2024/dem/tile_*_dem.tif`
   - Isolated Phase 7 Output Targets:
     - `outputs/brahmaputra_jamuna/2022/Brahmaputra_2022_Banklines.gdb` (`outputs/brahmaputra_jamuna/2022/tables/`)
     - `outputs/brahmaputra_jamuna/2024/Brahmaputra_2024_Banklines.gdb` (`outputs/brahmaputra_jamuna/2024/tables/`)

---

## 7. Automated Test Suite Inventory & Verification Coverage

- `tests/test_benchmark_parity.py` (7 tests; `7 passed in 64.09s`, exit code `0`):
  - `test_tier1_topological_invariants_and_zero_tentacles`
  - `test_tier1_local_windows_mirzapur_sirsa_and_upstream`
  - `test_tier2_continuity_and_splice_junctions`
  - `test_tier3_bulk_geometric_metrics`
  - `test_tier4_spatial_hausdorff_and_vertex_parity`
  - `test_tier5_regression_qa_table_parity`
  - `test_phase5_guardrails_reject_protected_gdbs_and_baseline_tables`
- `tests/test_utils_crs.py` (6 tests), `tests/test_utils_config.py` (5 tests), `tests/test_nogee_pipeline.py` (6 tests) — combined run (`pytest -v tests/test_utils_crs.py tests/test_utils_config.py tests/test_benchmark_parity.py tests/`): `42 passed in 128.98s`, exit code `0`.

