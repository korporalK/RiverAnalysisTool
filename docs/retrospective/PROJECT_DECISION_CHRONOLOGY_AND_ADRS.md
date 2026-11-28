# Project Decision Chronology and Architecture Decision Records (ADRs)

**Purpose:** Honest retrospective tracing how `RiverAnalysisTool` evolved from an ArcGIS Pro DSAS toolbox into a continental 9-step extraction engine and dual-interface open-source library—including every major pivot, dead-end, and agent reversion.  
**Provenance:** Compiled directly from repository `git` history (`92ac32e`–`49fb36e`), source modules, and archived Antigravity session records (`C:\Users\aadil\.gemini\antigravity\brain\*`).

---

## 1. Eight Phases of Development (May 2026 – November 2026)

| Phase | Period | Key Commits / Sessions | Dominant Architecture | What Forced the Next Shift |
| :--- | :--- | :--- | :--- | :--- |
| **I. ArcGIS DSAS & `.pyt` Toolbox** | May 2–3 & Aug 23 – Sep 4, 2026 | `92ac32e`..`e6408d3`; `3a1bd6b6` | Pure `.pyt` DSAS transects + coupled $C \pm W/2$ forecasting on 13-epoch Ghaghra `Banklines.gdb` (`668` transects). | Needed raw satellite-to-bankline automation for multi-thousand-km rivers without manual digitization. |
| **II. Honesty Audit & Four Pillars** | Sep 4 – Sep 14, 2026 | `65abc5d6`; `299ce4f`..`9b39f84` | Purged synthetic buffer fallbacks (`P0-1`..`P0-5`), moved to raster-first compositing, DEM barriers, and Four Fluvial Pillars. | Deep audit caught silent synthetic buffers, flood-peak OR inflation, and brittle spot patches. |
| **III. Ganga Corridor & `41bf493` Baseline** | Sep 24 – Nov 1, 2026 | `3b604f20`; `ff6aac3`..`41bf493` | 6-reach `REACH_TABLE`, $O(N\log N)$ bridging, GEOS `shapely.node` + Dijkstra, and `<80 / >1930 km` distributary gating. | Upstream mountain fans, Patna braids, and figure-8 self-intersections. |
| **IV. Phase 2 / v3 Regressions & Mock-Purge** | Nov 1 – Nov 8, 2026 | `4ae5175`, `52d259e`; `3b604f20` (`v1..v4`) | *Dead-ends:* `FluvialChannelClassifier` over-pruning, Frozen v3 (`R=1200 m`), naive `max(geoms)` drop, `np.random` mocks in `v2/v3`. | Visual inspection showed sheared spurs & urban bleed; reverted to `41bf493` and locked `v4` to measured CSVs. |
| **V. Topology Cure & Ganga Splice** | Nov 9 – Nov 15, 2026 | `dbc6f4e`, `1ce7d89`; `PHASE_1B*` | Phase 0/1b anomaly detector (`v1.8` Rejoin rule), Water-First Dehradun fix, zero-gap `FullCorridor` splice + Farakka trim. | 10 localized defects, `23.39 km` Dehradun shortcut, and Bijnor/Munger-Farakka coverage gaps. |
| **VI. Zero-GEE STAC & Dynamic UTM** | Nov 15 – Nov 19, 2026 | `b051f09`..`e59239e` | Track 1 Zero-GEE STAC + PC Landsat infill + GLO-30 DEM, YAML river configs, Dynamic UTM QA (`0.0 m` Ganga parity). | GEE `150` EECU-hr ceiling, `EPSG:3857` $\sec\phi$ distortion, and 74 hardcoded Ganga checks. |
| **VII. 9-Step Restoration & Continental Scale** | Nov 20 – Nov 28, 2026 | `6d1b224`..`688540c` | Rejected per-tile polyline splicing; restored 9-step polygon-first 24-layer FileGDB across Brahmaputra, Yangtze (`.lyrx` + Gezhouba weld), and Ucayali. | Per-tile polyline splice dropped visual fidelity (~75–80%) and omitted intermediate water polygons. |
| **VIII. Reorganization, `.pyt` Overhaul & Zero-ArcPy Library** | Nov 27 – Nov 28, 2026 | `5fde00d`, `1da56c8`, `49fb36e` | Consolidated repo layout, built zero-ArcPy `src/river_analysis/` + `river-analysis` CLI, overhauled 8-tool `.pyt` with `GPStringHidden` secrets & parity tests. | Needed Esri-independent execution, clean credential exposure, full parameter docs, and publication hygiene. |
| **IX. 3-Part / 7-Tool / 2-Article Realignment** | Nov 28, 2026 | `V1.1` on `padawan` | Retired Stage 0 WorldCover auto-polyline builder (`0a`) & duplicate 500 m CLI migration, set GLO-30 DEM barrier to opt-in (`False`), archived GEE to comparison track, exposed Polygon+LB+RB+Centerline outputs (`1.1`..`3.2`), split manuscript blueprint into Article 1 & Article 2. | Audit against creator design caught crept-in Stage 0 dependencies, redundant workflows, and mixed 1-paper scope. |

---

## 2. Master Architecture Decision Record (ADR) Ledger

| ID | Phase / Commits | Decision | Status | Quantitative Basis & Impact |
| :--- | :--- | :--- | :---: | :--- |
| **ADR-001** | Phase I (`e6408d3`) | Pure `.pyt` Toolbox & Coupled $C \pm W/2$ Forecasting | Adopted | `.atbx` binary instability; independent LB/RB prediction crossed banks; `EKF RMSE=586.76 m` / `HistGBR RMSE=591.15 m` vs `Persistence=1528.21 m`. |
| **ADR-002** | Phase I (`3a1bd6b6`) | Self-Contained 29-Morphometric Space (`w=11`) & $\Delta t^{0.22}$ Scaling | Adopted | Kept tool free of gauge/soil inputs; `±5` transect context and $\Delta t^{0.22}$ damping (`R²=0.9999`) outperformed linear extrapolation. |
| **ADR-003** | Phase II (`65abc5d6`, `299ce4f`) | Zero-Fabrication Contract & Raster-First Union | Adopted | Eliminated `P0-1` sinusoidal dummy lines and `P0-2` flood-peak OR inflation. |
| **ADR-004** | Phase II (`5b242f1`, `042347d`) | Four Universal Fluvial Pillars over Spot Patches | Adopted | Instituted DEM relief ($\Delta Z \ge 30\text{ m}$), hydraulic width ($W_{char} \ge 75\text{ m}$), mainstem axis, and root-snapping. |
| **ADR-005** | Phase III (`41bf493`) | Planar Topology (`shapely.node` + Dijkstra) & Reach-Gated Slicing | Adopted | Preserved `114 km²` Patna north braid and `5 km` braids at `0` crossings. |
| **ADR-006** | Phase IV (`4ae5175`, `52d259e`) | Rejection of `FluvialChannelClassifier`, Frozen v3 & Naive `max(geoms)` | Reverted | Seed matrix collapsed Domain 0; Frozen v3 sheared `1.4 km` spurs & bled `1.2 km` into towns; `max(geoms)` dropped `424.68 km`. |
| **ADR-007** | Phase IV (`3b604f20` `v4`) | Bounded Hysteresis, HAND Filtering & Mock-Purge | Adopted | Unconstrained Otsu bled `+68.15 km²` at Patna (`142.68` vs `52.27 km²`); purged 21 `np.random` audit mocks. |
| **ADR-008** | Phase V (`dbc6f4e`, `1ce7d89`) | Phase 1b `v1.8` Rejoin, Water-First Dehradun Cure & 0-Gap Splice | Adopted | Reverted `v1.2–v1.4` zigzag bugs; cured `23.39 km` Dehradun shortcut; spliced `LB 2,087.87 / RB 2,004.45 km` at `0.000 m`. |
| **ADR-009** | Phase VI (`b051f09`) | Zero-GEE Multi-Provider STAC + PC Landsat Infill | Adopted | Bypassed 150 EECU-hr GEE limit; matched GEE across 4 reaches (`0.0 m` shift, IoU `0.8270–0.9695`, P50 `1.64–18.27 m`). |
| **ADR-010** | Phase VI (`c29cbb1`..`05891ef`) | Declarative YAML Configs & Dynamic UTM QA | Adopted | Purged 74 Ganga-specific constants; fixed `-0.05 km` zone length error (`Hausdorff = 0.000000e+00 m` vs golden Ganga). |
| **ADR-011** | Phase VII (`e59239e`, `6d1b224`) | Majuli Core Exclusion & 9-Step Polygon-First Restoration | Adopted | Protected `460.15 km²` Majuli Island; rejected Phase 7 per-tile polyline splice (~75–80% quality) in favor of 24-layer FileGDB. |
| **ADR-012** | Phase VII (`abd18ed`..`688540c`) | Continental Generalization (Yangtze `.lyrx` + Dam Weld, Ucayali `32718`) | Adopted | Cured Paizhouwan pond shortcut (`closing=1, dry=2000, belt=80`), welded `32.75 km²` Gezhouba Dam gap (`<= 1,500 m`), verified Peru South UTM. |
| **ADR-013** | Phase VIII (`5fde00d`, `49fb36e`) | Zero-ArcPy `river_analysis` Library + `.pyt` Overhaul | Adopted | Removed Esri license lock-in (`0` `arcpy` imports across 18 modules), exposed `GPStringHidden` API credentials, and locked parity (`test_pylib_vs_toolbox_parity.py`). |
| **ADR-014** | Phase IX (`V1.1`) | Retire WorldCover Stage 0, Isolate GEE Comparison & Split 2 Articles | Adopted | User guide polyline replaces WorldCover auto-datum; Sentinel-2 + Landsat STAC/M2M/Local primary; GEE moved to `experiments/legacy/gee_comparison/`; DEM barrier off by default; 3 Parts / 7 Tools (`1.1`, `2.1`–`2.4`, `3.1`–`3.2`) aligned cleanly to Paper 1 + Paper 2. |

---

## 3. Selected Decision Narratives & Lessons Learned

### Why Frozen v3 and `FluvialChannelClassifier` Were Reverted (`ADR-006`)
When multi-channel reaches in Bihar fragmented under early masks, two shortcuts were attempted in early November 2026: tuning `FluvialChannelClassifier` over an 18-cell morphological distance/area grid (`4ae5175`, `52d259e`), and testing a "Frozen v3" prototype that applied a blanket `R = 1,200 m` isotropic closing while removing DEM valley barriers and `REACH_TABLE`. Both failed hard when inspected visually in ArcGIS Pro: `3,500 m` distance thresholds collapsed the active channel mask entirely, while Frozen v3 cut `1.4 km` across Himalayan horseshoe rock spurs and expanded `1.2 km` into Raiwala and Motichur settlements. Those failures established two lasting rules: (1) morphological closing radii must vary by geomorphic regime, and (2) terrain barriers (`Step4b_Topographic_Barrier`) cannot be dropped.

### Why Per-Tile Polyline Splicing Was Replaced by the 9-Step Polygon-First Engine (`ADR-011`)
During Phase 7 (`e59239e`), extracting Left and Right polylines separately on each Brahmaputra tile and joining endpoints across tile overlaps dropped visual quality to ~75–80% and obscured why a bank turned at a junction because intermediate `Step1`–`Step5` polygons were discarded. Commit `6d1b224` restored the **9-step polygon-first whole-corridor engine** ([`extract_corridor_full_9step.py`](../../scripts/extract_corridor_full_9step.py)), dissolving all tiles in polygon space first and writing all 24 auditable layers (`Tile_Footprints_and_Otsu_Stats`, `Step1_Raw_Water_Polygons` .. `Step9_Final_Smoothed_{LB,RB,Centerline}`) so every pruning cut (`Diff1`, `Diff2`, `Diff3`, `Diff4`, `Diff6`, `Diff8`) can be inspected over raw imagery.

### How Diagnostic Experiments (`v1.8` & Patna Recipes) Transitioned into Production Code (`ADR-007`, `ADR-008`)
The November Ganga remediation loop produced two key prototypes that were later generalized for global deployment:
- At Patna (`EXP-MASK-01`), bounded hysteresis (`t_low = 0.0, t_high >= 0.12`) stopped unconstrained Otsu (`-0.098`) from absorbing `+68.15 km²` of irrigated cropland. In production Stage 3 (`stage03_adaptive_otsu_and_terrain.py`), that fixed pair became **corridor-seeded 256-bin Otsu** clamped inside YAML `adaptive_otsu_rails` with lower hysteresis `max(rail_min, T_w - 0.05)`.
- Similarly, the Phase 1b `v1.8` diagnostic rule (`Rejoin <= 4B`, else prune if `Omega <= 0.25 & eta < 0.15`) cleared Ganga defects cleanly (`6/6 TP, 3/3 TN`) and evolved into production **Step 8a** (`xi <= 0.18 & eta <= 0.18` confluence loop pruning), **Step 8b** ($\rho_{\text{water}} < 0.15$ macro-paleochannel resection), and **Step 8c** (hairpin, streamline-momentum, and dry-bulge pruning).

### How Gezhouba Dam, Aquaculture Ponds & Esri Lock-In Were Solved (`ADR-012`, `ADR-013`)
On the Yangtze (`b9c129c`), floodplain aquaculture levees at Paizhouwan tricked WorldCover Dijkstra into cutting away from the mainstem (`solved via closing_iterations=1, dry_land_cost=2000, belt_cost_scale=80` + avoid-boxes), while Gezhouba Dam severed `32.75 km²` of upstream Xiling Gorge channel because `Step4b` DEM walls sat across the dam spillway. Commit `688540c` added **Section 5 Generalized Mainstem Component Welding** (`bridge_channel_gaps()`, bypassing DEM clipping across `<= 1,500 m` spillways) alongside the ArcGIS `.lyrx` guide (`1,402.00 km`). Finally, `ADR-013` unified the codebase into [`src/river_analysis/`](../../src/river_analysis/__init__.py) (zero `arcpy`, supporting `.gpkg`/`.gdb`/`.shp`/`.geojson`) and updated all 8 tools in [`RiverAnalysisTools.pyt`](../../RiverAnalysisTools.pyt) to delegate to it while exposing `GPStringHidden` API credentials.
