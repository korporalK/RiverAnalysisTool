# Project Decision Chronology and Architecture Decision Records (ADRs)

> **Scope & Provenance:** Retrospective reconstruction compiled strictly from repository `git` history (`92ac32e`–`688540c`), committed technical specifications (`docs/*.md`, `docs/user_guide/**`, `docs/architecture/GLOBAL_BANKLINE_GENERATION_RULES_AND_ARCHITECTURE.md`), and read-only Antigravity AI session transcripts/artifacts (`C:\Users\aadil\.gemini\antigravity\brain\*`).

---

## 1. Macro-Evolution Timeline (May 2026 – November 2026)

| Phase | Period | Key Commits / Sessions | Dominant Paradigm | Catalyst for Transition |
| :--- | :--- | :--- | :--- | :--- |
| **Phase I: ArcGIS DSAS & Pure `.pyt` Toolbox** | May 2–3, 2026 & Aug 23 – Sep 4, 2026 | `92ac32e`..`e6408d3`; sessions `23297e8e`, `8ff41e43`, `11bc35bf`, `3a1bd6b6`, `f1955c07`, `9e7da120` | DSAS-style transects + Coupled Centerline–Width forecasting (`RiverAnalysisTools.pyt`) on 13-epoch Ghaghra `Banklines.gdb` (668 transects, 2000–2024). | Need to generalize beyond pre-digitized shapefiles to raw satellite-derived continental river banklines. |
| **Phase II: Honesty Audit & Topographic Pillars** | Sep 4 – Sep 14, 2026 | `65abc5d6`; `299ce4f`..`4ce1796`, `5b242f1`, `042347d`, `9b39f84` | Exorcism of synthetic buffer fallbacks (`P0-1`..`P0-5`), raster-first annual union, DEM $\Delta Z \ge 30\text{ m}$ constraint, Four Universal Fluvial Pillars. | Audit uncovered silent synthetic geometry generation, flood-peak OR inflation, and hard-coded spatial fixes. |
| **Phase III: Ganga Corridor Taming & `41bf493` Baseline** | Sep 24 – Nov 1, 2026 | `3b604f20`; `ff6aac3`..`41bf493` | Multi-index fusion + Landsat M2M infill, `REACH_TABLE` 6 reaches, $O(N \log N)$ sweep, GEOS `shapely.node` + Dijkstra, `<80 km / >1930 km` distributary gating. | Upstream mountain shadows, distributary slicing across Patna braids, and self-crossing bankline loops. |
| **Phase IV: Phase 2/v3 Regressions, Reversions & Mock-Purge** | Nov 1 – Nov 8, 2026 | `4ae5175`, `52d259e`; `3b604f20` audit reports (`v1..v4`) | *Dead-ends:* `FluvialChannelClassifier` over-pruning, Frozen v3 (`R=1200 m` closing, dropped DEM), unmodified full-corridor `max(geoms)` drop, `np.random` mocks in `v2/v3` audit scripts. | Visual inspection in ArcGIS Pro showed spur cuts & town expansion; user mandated hard reversion to `41bf493` + real CSV truth (`v4`). |
| **Phase V: Deterministic Topology Cure & Full Ganga Splice** | Nov 9 – Nov 15, 2026 | `dbc6f4e`, `1ce7d89`; `PHASE_1B*`, `STAGE3*`, `PRAYAGRAJ*`, `KACHHLA*` | Phase 0 (`\eta, \Pi, \Omega`) anomaly detector, Phase 1b `v1.8` Rejoin (`<=4B` else `Omega<=0.25 & eta<0.15`), Water-First Dehradun fix, zero-gap `0.000 m` FullCorridor splice + Farakka trim. | 10 localized defects, Dehradun `23.39 km` dry-land shortcut, and Bijnor/Munger-Farakka tile gaps. |
| **Phase VI: Zero-GEE Liberation & Dynamic UTM Generalization** | Nov 15 – Nov 19, 2026 | `b051f09`, `c29cbb1`, `47e41f7`, `05891ef`, `af52673`, `e59239e` | Track 1 Zero-GEE pipeline (WorldCover + Earth Search STAC + Planetary Computer Landsat infill + Copernicus GLO-30), YAML configs + Dynamic UTM QA (`0.000000e+00 m` parity), Ganga 2020 & Brahmaputra 2022/2024. | GEE EECU exhaustion (150 EECU-hr tier ceiling), Web Mercator (`EPSG:3857`) $\sec\phi$ distortion, and Brahmaputra braid failures. |
| **Phase VII: Dual-Track 9-Step Restoration & Continental Scaling** | Nov 20 – Nov 28, 2026 | `6d1b224`, `abd18ed`, `b9c129c`, `5b12384`, `d734b3a`, `688540c` | User rejected per-tile polyline splicing; restored **9-step polygon-first whole-corridor engine** (24-layer GDB) across Brahmaputra (`9,486.98 km²`), Yangtze (`1,402.00 km` via `.lyrx` + Gezhouba weld), and Southern-Hemisphere Ucayali (`1,278.60 km`). | Per-tile polyline splice degraded visual quality to ~75–80% and omitted intermediate raw water layers needed for auditability. |

---

## 2. Master Architecture Decision Record (ADR) Register

| ID | Date / Phase | Title | Status | Key Drivers & Quantitative Basis |
| :--- | :--- | :--- | :--- | :--- |
| **ADR-001** | May–Aug 2026 (`e6408d3`, `3a1bd6b6`) | Pure Python `.pyt` Toolbox & Coupled Centerline–Width (`C ± W/2`) Forecasting | Adopted | `.atbx` binary fragility; independent LB/RB prediction caused bankline crossing; coupled `EKF RMSE=586.76 m` / `HistGBR RMSE=591.15 m` vs `Persistence=1528.21 m`. |
| **ADR-002** | Aug–Sep 2026 (`3a1bd6b6`) | Self-Contained 29-Morphometric Feature Space with 11-Transect Window & Sublinear $\Delta t^{0.22}$ Scaling | Adopted | Excluded discharge/soil/DEM inputs to keep tool self-contained; 5-window ablation selected `w=11` (`±5` transects); multi-horizon power law (`R²=0.9999`) outperformed linear extrapolation. |
| **ADR-003** | Sep 4–14, 2026 (`65abc5d6`, `299ce4f`) | Zero-Fabrication Honesty Contract & Raster-First Annual Water Union | Adopted | Audit exposed `P0-1` synthetic sinusoidal buffers (`guide.buffer(120+(year%5)*15)`), `P0-2` annual OR inundation inflation, and `P0-3/P0-4` stubs; enforced hard failure on missing data. |
| **ADR-004** | Sep 11–14, 2026 (`5b242f1`, `042347d`) | Four Universal Fluvial Pillars over Spot-Hardcoding | Adopted | User rejected site-specific patches; instituted 3D DEM barrier ($\Delta Z \ge 30\text{ m}$), hydraulic width gate ($W_{char} \ge 75\text{ m}$), mainstem energy axis, and root-snapping. |
| **ADR-005** | Sep 24 – Nov 1, 2026 (`41bf493`) | Planar Topology Untangling (`shapely.node` + Dijkstra) & Distributary Gating (`<80 km`, `>1930 km`) | Adopted (Baseline) | Eliminated corridor-wide self-crossings (`0` crossings), protected `114 km²` Patna north braid and `5 km` wide braids from false bifurcation cuts. |
| **ADR-006** | Nov 1–3, 2026 (`4ae5175`, `52d259e`) | Rejection of `FluvialChannelClassifier`, Frozen v3 (`R=1200 m`), and Unmodified Full-Corridor `41bf493` Run | Rejected / Reverted | Seed matrix (`800–3500 m`) collapsed Domain 0; Frozen v3 sheared `1.4 km` mountain spurs & bled `1.2 km` into Raiwala/Motichur; unmodified `41bf493` dropped `424.68 km` via `max(geoms)`. |
| **ADR-007** | Nov 3–8, 2026 (`3b604f20` v4 audit) | Bounded Hysteresis Water Mask, Bare-Bar/HAND Filtering & Mock-Purge Enforcement | Adopted | Unconstrained Otsu (`-0.098`) bled `+68.15 km²` farmland at Patna (`142.68 km²` vs `52.27 km²` bounded hysteresis); purged 21 `np.random` mocks (`v2/v3` -> `v4` CSV truth). |
| **ADR-008** | Nov 9–14, 2026 (`dbc6f4e`, `1ce7d89`) | Phase 1b `v1.8` Rejoin Criterion (`<=4B`, `Omega<=0.25 & eta<0.15`), Water-First Dehradun Fix & 0-Gap Splice | Adopted | Reverted `v1.2–v1.4` zigzag/apex cuts; retired `\Pi`; achieved `6/6 TP, 3/3 TN` on labeled anomalies, cured `23.39 km` Dehradun shortcut, spliced `LB 2,087.87 / RB 2,004.45 km` at `0.000 m`. |
| **ADR-009** | Nov 15–16, 2026 (`b051f09`, `GEE_PARTNER_TIER`) | Zero-GEE Multi-Provider STAC + Planetary Computer Landsat Infill Architecture | Adopted | Bypassed 150 EECU-hr GEE bottleneck; matched GEE across 4 reaches (`0.0 m` shift, IoU `0.8270–0.9695`, agreement `98.45–99.91%`, P50 `1.64–18.27 m`). |
| **ADR-010** | Nov 16–19, 2026 (`c29cbb1`, `47e41f7`, `05891ef`) | YAML River Configs (`rivers/*/config.yaml`), Dynamic UTM QA & Phase 5 Parity Certification | Adopted | Eliminated 74 hardcoded Ganga constants (`5` OID overrides, `14` `lon>=84.0`, `3` `km<45.0`); dynamic metric UTM eliminated `-0.05 km` length error and certified `0.000000e+00 m` Hausdorff parity. |
| **ADR-011** | Nov 18–20, 2026 (`e59239e`, `6d1b224`) | Unilateral Flank Relief (Majuli Protection) & Restoration of 9-Step Polygon-First Engine | Adopted | Protected `460.15 km²` Majuli island from terrain-barrier deletion; rejected Phase 7 per-tile polyline splicing (~75–80% quality) in favor of 9-step whole-corridor 24-layer GDB engine. |
| **ADR-012** | Nov 20–28, 2026 (`abd18ed`, `b9c129c`, `5b12384`, `688540c`) | Continental Generalization: Dijkstra Pond Immunity + Gezhouba Dam Weld (Yangtze) & Southern UTM `32718` (Ucayali) | Adopted | Solved Yangtze Paizhouwan shortcut (`closing_iterations=1, dry_land_cost=2000, belt_cost_scale=80`) + Longgan/Tangxun avoid-boxes + `.lyrx` datum (`1,402.00 km`); Section 5 mainstem weld cured Gezhouba Dam `32.75 km²` disconnect. |

---

## 3. Detailed Architectural Decision Records & Rejected Alternatives

### ADR-001: Pure Python `.pyt` Toolbox & Coupled Centerline–Width Forecasting (`C ± W/2`)
- **Context & Rationale:** Early May 2026 commits (`92ac32e`–`e6408d3`) established ArcGIS DSAS transect casting, fixing scratch shapefile name errors (`03c7b74`) and `50 km+` corridor truncation (`baa0912`). During August–September 2026 (`3a1bd6b6`, `23297e8e`), the user evaluated forecasting future banklines on the Ghaghra Ayodhya reach (`Banklines.gdb`, 668 transects, 13 epochs 2000–2024).
- **Alternatives Considered & Rejected:**
  1. *Legacy `.atbx` ArcGIS Pro toolbox:* Rejected due to binary instability and friction when shipping standalone scripts; converted to pure Python `RiverAnalysisTools.pyt` + 6 tool `.pyt.xml` metadata files (`README.md`, `RiverAnalysisTools_CreatorGuide_v1.md`).
  2. *Independent Left Bank & Right Bank regression:* Rejected because independent nonlinear predictors allow predicted left and right banklines to cross physically, violating channel continuity.
- **Decision & Outcome:** Reparameterized forecasting into coupled **Centerline (`C`) + Channel Width (`W`)** dynamics, reconstructing banklines symmetrically/asymmetrically as $C \pm W/2$. On the 668-transect Ghaghra benchmark (`52,104` pairwise transitions), `EKF` achieved `RMSE = 586.76 m` and `HistGBR` achieved `RMSE = 591.15 m` (`Hausdorff = 1,929.05 m`), reducing error by >61% relative to `Persistence` (`1,528.21 m`).

### ADR-002: Self-Contained Morphometrics (29 Fields, `w=11`) & Sublinear Power-Law Horizon Scaling ($\Delta t^{0.22}$)
- **Context & Rationale:** Considered adding external hydrological discharge (`Q`), sediment load, soil erodibility, and DEM slope/aspect into `RiverMigrationForecaster.py`.
- **Decision & Trade-off:** The user explicitly ruled against external hydrometric/soil dependencies so that `RiverAnalysisTools.pyt` operates solely from multi-epoch bankline geometry (`26` base fields / `29` documented tool fields, `21` active `MORPH_FIELDS` in `tests/toolbox_legacy/run_advanced_experimental_suite.py`). Spatial context ablation across windows `{1, 3, 5, 11, 21}` (`3a1bd6b6/walkthrough.md`) selected `11` transects (`±5` neighbors). Multi-horizon evaluation (`Δt` from 2 to 24 years) revealed sublinear migration displacement scaling proportional to $\Delta t^{0.22}$ (`R² = 0.9999`), explaining why linear rate extrapolation (`EPR`/`LRR`) systematically over-predicts multi-decadal migration.
- **Technical Debt Recorded (`D8`):** Post-hoc audit (`docs/PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md` §7.2) documented temporal leakage in `scripts/RiverMigrationForecaster.py:97-100`, where `build_training_matrix` supplies destination-epoch `MORPH_FIELDS` rather than strictly causal origin-epoch features—flagged for V1.5 remediation.

### ADR-003: Zero-Fabrication Honesty Contract & Raster-First Annual Water Union
- **Context & Rationale:** The Sep 2026 deep audit (`docs/plan/river-extraction-audit-and-improvement-plan.md`, session `65abc5d6`) uncovered five critical (`P0`) flaws:
  - `P0-1`: Synthetic sinusoidal fallback banklines generated via `guide.buffer(120 + (year % 5) * 15)` when satellite data was missing.
  - `P0-2`: Annual `OR` compositing treated seasonal peak floods as perennial river banks.
  - `P0-3` & `P0-4`: Unimplemented monthly stub returning zeros and mock selective/SAR/Auto-Detect download paths.
  - `P0-5`: Multi-kilometer (`>25 km`) straight-line bridge gaps passing silently without QA flags.
- **Decision & Outcome:** Enforced a strict **zero-fabrication contract** (explicit error / abort rather than synthetic geometry; `299ce4f`..`4ce1796`) and shifted from vector-first stitching to **raster-first temporal compositing** prior to vector extraction.

### ADR-004: Four Universal Fluvial Pillars over Site-Specific Hardcoding
- **Context & Rationale:** Early Ganga bankline extraction (`ff6aac3`..`fcaeec0`) accumulated ad-hoc spatial overrides. The user rejected localized spot-hardcoding as scientifically non-transferable.
- **Decision (`5b242f1`, `042347d`, `9b39f84`):** Replaced spot patches with four physical principles: (1) **3D Topographic Barrier** via DEM ($\Delta Z \ge 30\text{ m}$ cliff/hillside guard); (2) **Hydraulic Geometry Gatekeeper** enforcing minimum characteristic width $W_{char} \ge 75\text{ m}$; (3) **Mainstem Energy Axis** continuity ranking; and (4) **Root-Snapping** to prune blind dead-end tributary stubs (`658 m` and `2.5 km` stubs eliminated at OID 77).

### ADR-005: Commit `41bf493` Pre-Classifier Baseline (Planar Topology & Distributary Gating)
- **Context & Rationale:** Across commits `c3faf03`, `feea4cf`, and `92f6b53`, mountain shadow excision, `REACH_TABLE` (6 reaches), $O(N \log N)$ interval-union sweeping, and GEOS planar `shapely.node` + Dijkstra shortest-path untangling were introduced. However, unrestricted distributary slicing severed valid anastomosing braids.
- **Decision (`41bf493`, Nov 1, 2026):** Restricted distributary bifurcation slicing to `<80 km` (upstream fans) and `>1,930 km` (Farakka deltaic distributaries). This preserved the `114 km²` Patna north braid and `5 km`-wide multi-channel braids while achieving `0` bankline crossings corridor-wide. Commit `41bf493` became the immutable pre-classifier golden baseline.

### ADR-006: Dead-Ends & Reversions — `FluvialChannelClassifier`, Frozen v3, and Unmodified `41bf493` Drop
- **Failure 1 (`FluvialChannelClassifier`, `4ae5175`, `52d259e`):** Introduced morphological distance/area pruning. An 18-cell seed matrix (`3b604f20/LEGACY_HISTORY_AND_WHAT_WORKED.md`) revealed that `800 m / 5 ha` kept `899` regions (`1,683.74 km²`), while raising tolerance to `3,500 m` collapsed Domain 0 entirely. Superseded by 50 m gap thalweg-continuity (`PHASE_0_VISUALS_AND_FACTS_REPORT.md`).
- **Failure 2 (Frozen v3, Nov 2–3, 2026):** Attempted `R=1,200 m` isotropic morphological closing with blind hole-filling while dropping DEM constraints and `REACH_TABLE`. On Chunk 1 (`126.42 / 134.03 km` active), visual inspection in ArcGIS Pro proved v3 sliced `1.4 km` straight through Himalayan horseshoe rock spurs and bled `1.2 km` into Raiwala and Motichur towns (`ARCGIS_PRO_VISUALIZATION_INSPECTION_RESULTS.md`). User **rejected v3** and ordered reversion to `41bf493` (archiving v3 in `_experimental_v3/`).
- **Failure 3 (Unmodified Full-Corridor `41bf493` Run):** Selecting `max(solid_channel.geoms)` dropped `193.67 km` upstream + `231.01 km` downstream (`424.68 km` total); outputs tagged `_REJECTED`.

### ADR-007: Bounded Hysteresis Water Mask, HAND/Bare-Bar Filtering & Mock-Purge Enforcement
- **Context & Rationale:** Four candidate water-mask recipes were tested at Patna (`AUDIT_AND_IMPLEMENTATION_OF_MASK_RECIPES.md`):
  - GEE Strict (`>= 0.185`): `35.62 km²` (under-segmented turbid margins).
  - Fixed `0.0`: `74.53 km²`.
  - **Bounded Hysteresis (`t_low = 0.0`, `t_high >= 0.12` + 256-bin seeded Otsu):** `52.27 km²` (clean active channel).
  - Unconstrained Otsu (`-0.098`): `142.68 km²` (`+68.15 km²` agricultural flood-plain bleed).
  Combining bare-bar adjacency + Copernicus HAND (`<= 3.5–4.0 m`) purged `59.8%` Haridwar, `30.2%` Patna, and `75.3%` Varanasi non-river fields (`CHANNEL_SCALE_MEASUREMENT_AND_MASK_FIXES.md`), matching manual Stn `80 km` ground truth (`1,280 m` automated vs `1,320 m` measured, `+3.1%`).
- **Mock-Purge Crisis (`v2/v3` -> `v4`):** Pre-envelope audit script `reconcile_pre_envelope_audit.py` was found to contain **21 `np.random` synthetic calls** fabricating 294-station diagnostics (`FINAL_SCALE_AND_ACTIVE_MASK_AUDIT_PRE_ENVELOPE_v4.md`). Purged completely, locked to real `ganga_294_stations_scale_master_v4.csv`, and guarded by `test_no_mocks_and_tables_tied_to_csv.py`.

### ADR-008: Phase 1b `v1.8` Rejoin Criterion, Water-First Dehradun Fix & 0-Gap Corridor Splice
- **Context & Rationale:** Phase 0 (`\eta, \Pi, \Omega` ratio detector) pinpointed 10 defect hot-spots and 2 coverage gaps. Phase 1b iterations `v1.2–v1.4` introduced ray-zigzag crossings, Web Mercator metric mixing, and meander apex shearing—all rolled back.
- **Decision (`v1.5–v1.8`, `dbc6f4e`, `1ce7d89`):** Retired `\Pi`, enforced deterministic **Rejoin `<= 4B` else prune if `Omega <= 0.25 & eta < 0.15`** (`6/6 TP`, `3/3 TN` on 9 user-labeled features), cleared Prayagraj-Sirsa (`70.67 m` clearance) and Kachhla OID 340 (`2.02 km` off-channel pond). `Upstream_v1_8` fixed the `23.39 km` Dehradun valley shortcut plus Rawasan (`32.7 km`) and Chandi (`27.0 km`) gravel fans using Water-First + Copernicus DSM. `join_full_corridor_banklines.py` (`1ce7d89`) stitched `Upstream_v1_8 -> Oct15_fill(Bijnor) -> Stage3 -> Oct15_fill(Munger-Farakka)` with **`0.000 m` junction gaps** and a Farakka barrage `7.162 km` cap trim (`LB 2,087.87 km`, `RB 2,004.45 km`, `0` tentacles, `0` crossings).

### ADR-009: Zero-GEE Multi-Provider STAC Architecture
- **Context & Rationale:** Google Earth Engine Community Tier (`mystic-planet-456910-j8`) capped execution at **150 EECU-hrs/month** (`docs/GEE_PARTNER_TIER_APPLICATION.md`), stalling >250 river-epoch stacks and hitting 32 MB REST payload limits (`2048x2048` chunking required).
- **Decision (`b051f09`, Nov 15–16, 2026):** Built a completely GEE-free stack (`scripts/run_nogee_corridor.py`, `scripts/nogee_pipeline/*`):
  - **Baseline water:** ESA WorldCover 2021 (`v200`) 3x3° mosaic (`_worldcover_tile_ids`).
  - **Optical:** AWS Earth Search Sentinel-2 L2A STAC (`S2_BANDS=("blue","green","red","nir","swir16","scl")`), nearest-neighbor resampling (`GRA_NearestNeighbour`) to lock grid phase, BOA `+1000` offset detection, `green >= 0.02` glint/shadow guard.
  - **Gap infill:** Planetary Computer `landsat-c2-l2` triggered whenever missing-data exceeds `min_missing_pct = 2.0%` (`max_cloud_pct = 40.0%`, `max_scenes = 2`).
  - **DEM:** Copernicus GLO-30 (`cog_30m`).
  - **Parity:** Validated across 4 Ganga test reaches (`gorge_test`, `piedmont_test`, `zamania_test`, `patna_wide`; `outputs/tables/nogee_vs_gee_parity_metrics.csv`) with `0.0 m` grid shift, IoU `0.8270–0.9695`, agreement `98.45–99.91%`, and P50 LB/RB boundary offsets `1.64–18.27 m`.

### ADR-010: YAML Config Externalization, Dynamic UTM QA & Phase 5 Parity Certification
- **Context & Rationale:** An audit of 10 scripts (`8,742` LOC, `docs/GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md`) uncovered **74 hardcoded Ganga constants**, including `5` OID site overrides (Narora `292`, Haridwar `87`, Buxar `1510`, Mokama `2036/2251/2265`, Zamania `1217/1538`), `14` `lon >= 84.0` zone hacks, and `3` `km < 45.0` checks. Furthermore, `EPSG:3857` (Web Mercator) inflated lengths by $\sec(\phi)$ and caused Web-Mercator-vs-ground station drift (`D5`).
- **Decision (`c29cbb1`, `47e41f7`, `05891ef`):** Externalized all corridor parameters into `rivers/<river>/config.yaml` and enforced Dynamic UTM projection in QA (`stage04_qa_gate.py`). Dynamic UTM corrected Zone 44N/45N length bias by `-0.05 km`, and Phase 5 Ganga 2022 parity certification (`docs/GANGA_2022_PARITY_CERTIFICATION.md`) proved **`Hausdorff = 0.000000e+00 m`** and **`0.0 m` vertex delta** across `23,966` LB / `22,988` RB vertices (`42` unit tests passing).

### ADR-011: Unilateral Flank Relief (Majuli Protection) & Restoration of 9-Step Polygon-First Engine
- **Context & Rationale:** On Brahmaputra 2022/2024 (`e59239e`), global highland masks threatened large mid-channel islands (Majuli) and Phase 7 initially tried splicing extracted per-tile polylines across `7` GEE tiles.
- **Decision (`e59239e`, `6d1b224`):**
  1. **Unilateral Flank Relief (`C_L(s), C_R(s)`):** Restricted terrain barriers to outer valley flanks while masking Majuli's `460.15 km²` core explicitly as an internal island rather than valley margin.
  2. **Rejection of Per-Tile Polyline Splice:** User rejected Phase 7's per-tile polyline output (~75–80% visual quality; lacked Step 1 raw water FileGDB intermediates). Commit `6d1b224` restored the **9-step polygon-first whole-corridor engine** producing a canonical **24-layer FileGDB** (`01_raw_water` through `24_final_centerline`) across both GEE and No-GEE tracks.

### ADR-012: Continental Generalization — Dijkstra Pond Immunity (Yangtze) & Southern UTM `32718` (Ucayali)
- **Context & Rationale:** Scaling outside South Asia surfaced two distinct failure modes:
  1. **Yangtze (`b9c129c` -> `688540c`):** Near Paizhouwan, aquaculture ponds along the floodplain induced Dijkstra's shortest-path thalweg to shortcut across pond grids; Longgan Lake and Wuhan's Tangxun/Liangzi Lakes threatened lateral capture. Parameter tuning (`closing_iterations=1`, `dry_land_cost=2000`, `belt_cost_scale=80`, `corridor_radius_deg=0.09`) plus avoid-boxes stabilized the reach, though `b9c129c` (`1,487.30 km`) experienced a `32.75 km²` upstream disconnection at Gezhouba Dam / Xiling Gorge (`D6`). Commit `688540c` resolved both via the ArcGIS `.lyrx` guide (`1,402.00 km`, Three Gorges Dam -> Zhenjiang, `27` tiles) and Section 5 generalized mainstem component welding in `bridge_channel_gaps()` (bypassing DEM barrier clipping across `<= 1,500 m` dam spillways; `LB 1,745.85 km / RB 1,597.17 km`, `P50 12.11 / 12.30 m`, `0/0/0` QA).
  2. **Ucayali (`5b12384`):** High-sinuosity anabranching in the Southern Hemisphere (`-11.2°` to `-4.4°`) required explicit Southern UTM Zone 18S (`EPSG:32718`) support and multi-zone handling (`1,278.60 km`, `24` tiles, `0` spikes/`0` crossings/`0` touches).
