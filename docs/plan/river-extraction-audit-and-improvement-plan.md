# River Extraction Pipeline — Audit & Improvement Plan

> **Tool:** 0. Automated River Body and Bankline Extractor (`RiverBodyExtractor`)
> **Goal:** Allow users to extract annual river *bankfull* banklines easily.
> **Status:** Audit + independent verification + solution research + lightweight validation complete. No core code changed.
> **Date:** 2026-09-14 (research update: 2026-09-14)
> **Sources:** `RiverAnalysisTools.pyt` (Tool 0<!--ev :978-1185-->), `scripts/RiverBodyExtractor.py` (~2148 lines), `scripts/satellite_downloader.py` (~813 lines), `scripts/DEMManager.py`, `scripts/TopographicConstraint.py`, `scripts/extract_ganga_2022.py`, `scripts/export_intermediate_layers.py`, `test/test_end_to_end_extractor.py`, `test/test_river_extractor_algorithms.py`, `test/test_satellite_downloader.py`
> **Method:** 5 parallel audit tracks → 6 independent verification tracks (confirm/reject each claim with exact `file:line` + quote) → 4 parallel solution-research tracks (water detection, temporal/SAR, geometry, perf/UX) → 5 lightweight stdlib validation experiments → 1 cross-linkage cohesion pass.
> **Evidence:** exact `file:line` pointers live in hidden `ev:` HTML comments — invisible in the rendered view, present in the markdown source for implementing agents.
> **Reading guide:** every finding below is written so a newcomer can understand it without prior context. Each finding follows the same shape: *What happens today* (plain language) → *Why this hurts you* (concrete consequence) → *Alternatives we considered* (with honest pros/cons) → *Recommended fix and why it is the most robust* → *How to verify the fix worked*.

---

## How to read this document

- **Section 1–2** — What the pipeline is supposed to do and how it actually flows. Start here if you are new.
- **Section 3–4** — What we checked and what must be fixed first (P0). Start here if you only have 10 minutes. Section 4 is now written in full sentences with a worked example per P0.
- **Section 5–7** — Verified findings by theme + full edge-case catalog. Use as reference. Each finding now explains the issue from scratch and compares candidate fixes.
- **Section 8** — Cross-linkages: where widths, enums, dates, and branch logic contradict each other. Read before fixing anything — fixes in isolation will conflict.
- **Section 9** — Decisions you (owners) must make before anyone codes (bankfull definition, etc.).
- **Section 10–13** — Phased improvement plan with tasks, acceptance criteria, and dependencies + testing, UX/docs, and performance sub-plans.
- Conventions: exact `file:line` evidence is embedded as hidden `ev:` comments (read the markdown source to see it; it does not render). Severity: **Critical** = wrong output that looks right / crash / data fabrication; **High** = major bias, silent loss, or unusable on common inputs; **Med** = waste, confusion, or narrow breakage; **Low** = polish.

---

## Table of contents

1. [Goals, scope, non-goals](#1-goals-scope-non-goals)
2. [Pipeline map (as built)](#2-pipeline-map-as-built)
3. [Method](#3-method)
4. [Executive summary + Must-fix-first](#4-executive-summary--must-fix-first)
5. [Verification scorecard](#5-verification-scorecard)
6. [Verified findings by theme](#6-verified-findings-by-theme)
7. [Edge-case catalog](#7-edge-case-catalog)
8. [Cross-linkage & cohesion](#8-cross-linkage--cohesion)
9. [Unanswered questions / decision log](#9-unanswered-questions--decision-log)
10. [Improvement plan (phased, dependency-ordered)](#10-improvement-plan-phased-dependency-ordered)
11. [Testing plan](#11-testing-plan)
12. [UX, parameters & docs plan](#12-ux-parameters--docs-plan)
13. [Performance, memory, storage & machine-adaptivity plan](#13-performance-memory-storage--machine-adaptivity-plan)
14. [Risks & assumptions](#14-risks--assumptions)
15. [Appendix A — Key file:line index](#appendix-a--key-fileline-index)
16. [Appendix B — Param reference (current behavior)](#appendix-b--param-reference-current-behavior)
17. [Appendix C — Validation experiments (lightweight, no core changes)](#appendix-c--validation-experiments-lightweight-no-core-changes)

---

## 1. Goals, scope, non-goals

### Goals

1. A novice can extract **annual bankfull** left/right banklines for any year range with minimal manual steps. *Bankfull* means the stable outer channel that carries the channel-forming flow (roughly the 1.5-year flood), not the low-water line in the dry season and not the outer edge of a once-a-year flash flood.
2. Advanced users can tune thresholds and inspect provenance (what is observed vs bridged vs dry).
3. The pipeline respects the host machine: fast on high-end systems, safe (no OOM/crash, clear degradation) on modest laptops.
4. Outputs feed **Tool 1 (River Bank Change Analysis)** without manual repair.

### Scope of this audit

- Tool 0 end-to-end: guide → imagery discovery → water mask (MNDWI + Otsu + hysteresis) → mosaic/union → Tier 1–5 cleaning → bridging/closing → centerline → bank split → smoothing/trim → GDB export.
- Supporting systems: `satellite_downloader.py` (M2M + CDSE Process API + tiling), `DEMManager.py` (GLO-30 COGs/VRT/Warp), `TopographicConstraint.py` (HAND/barrier, gorge classifier).
- Toolbox UX (14 params), docs, tests, downstream contract to Tool 1.

### Non-goals

- No code changes in this phase (audit + plan only). Validation experiments in Appendix C ran in throwaway stdlib scripts, never in the core pipeline.
- No re-tuning of numeric thresholds (only identifying what must be unified/exposed and how to validate).
- No new sensor science (e.g. full SAR physics) — only whether current claims hold and what the honest options are.

---

## 2. Pipeline map (as built)

```mermaid
flowchart TD
    Guide[Guide polyline<br/>first feature only] --> Buf[Buffer buffer_km x 1000]
    Buf --> Disc{Imagery found?}
    Disc -- YYYY/MM dirs + recursive tif files --> Masks[Per-raster MNDWI + bounded Otsu + hysteresis]
    Masks --> Mosaic[Mosaic MAXIMUM]
    Mosaic --> Vect[Vectorize single-pass + Tier1 opening]
    Vect --> T2[Tier2 span 4000 / 0.10]
    T2 --> T3[Tier3 holes 1km2]
    T3 --> Bridge[Bridge gaps 60m / 25km]
    Bridge --> Close[Close 800m / clip 6500]
    Close --> CL[Voronoi centerline]
    CL --> Split[Split left/right banks]
    Split --> Smooth[Smooth Chaikin x2 + hairpin + confluence]
    Smooth --> Trim[Trim 1km + non-crossing]
    Trim --> GDB[(GDB Annual_Left/Right<br/>Centerlines/Envelopes<br/>Masks)]
    Disc -- no rasters --> Zeros[Monthly worker - zeros stub]
    Zeros --> OR[OR of zeros]
    OR --> Synth[Synthetic guide.buffer 120+year%5*15]
    Synth --> T2b[Tier2 0.25]
    T2b --> T3b[Tier3]
    T3b --> Close2[Close 800/6500]
    Close2 --> CL2[Centerline approx guide]
    CL2 --> Smooth2[Smooth without guide_line]
    Smooth2 --> GDB
    GDB --> Tool1[Tool 1 Change Analysis<br/>needs PCS + DSAS_date]
```
<!--ev diagram function-to-line map: Guide first-feature RiverBodyExtractor.py:1768-1783; Buf worker grid :1698, DEM bbox :1798; Disc discovery :1856-1877; Masks compute_binary_water_mask_raster:189-278; Mosaic mosaic_binary_water_masks:313-376; Vect vectorize_water_mask_single_pass:379-461; T2 :1915 span 4000/0.10; T3 :1918; Bridge :1919; Close :1920 + :2028; CL derive_medial_axis:853-927; Split split_banks:930-1064; Smooth smooth_two_step:1445-1533; Trim tier5:723 + enforce:1190; Zeros _process_single_month_worker:1684-1706; OR :2006; Synth :2016; T2b :2019; T3b :2025; Smooth2 :2040-2042; export :1937-1957; synthetic path :1960-2070-->

**Side systems (verified):**

- Downloader: M2M Landsat (selective, correct) vs CDSE S2 ZIP (full-product, not selective) vs Process API tiles (selective, tiled, capped 2500px). Only the ZIP path is wired to `download_satellite_pipeline`<!--ev :707-790-->.
- DEM: polyline-corridor tile select → cache forever → VRT if >4 tiles else Warp. Single correct windowing example is `TopographicConstraint.py`<!--ev :390--> DEM window read.
- Topo: talweg profile → HAND `ΔZ>=30m` barrier (50km chunked) + gorge classifier (global, not per-reach in production).

---

## 3. Method

| Phase | What | Output |
|---|---|---|
| Audit (5 tracks) | A: water/remote-sensing. B: cleaning/geometry. C: perf/memory/storage/adaptivity. D: UX/params/docs. E: robustness/failures/tests | Unverified findings with `file:line` |
| Verification (6 tracks) | V1: P0 integrity. V2: sensor/downloader. V3: geometry params. V4: perf/storage. V5: UX/docs. V6: cross-linkage cohesion (spot-check, no re-verify) | CONFIRMED / PARTIALLY / REJECTED + quote per claim |
| Solution research (4 tracks) | W: water detection literature + alternatives. T: temporal/SAR honesty. G: geometry scalability. P: perf/UX deployability | Winner + robustness argument per issue |
| Lightweight validation | 5 stdlib-only experiments (no numpy, no core edits): Otsu separability, OR-vs-vote, `year%5` artifact, memory math, Chaikin shrinkage | Numbers in Appendix C |

> No verification track rejected a High/Critical claim. Two refinements: closing/hairpin call-sites repeat (not diverge from) defaults; DEM chunk-bypass is possible by API but not taken by current caller.

---

## 4. Executive summary + Must-fix-first

### The pipeline works for the happy path, fails honestly nowhere else

If you give the tool Sentinel-2 imagery at 10 metre resolution, a wide alluvial reach like the middle Ganga, a clean projected guide line, and a folder already staged as `YYYY/MM/*.tif`, you will get plausible-looking left and right bank lines. The problem is that every other situation — no imagery, one cloudy month, a narrow headwater, a gorge, a reversed guide line — also produces plausible-looking bank lines, but those lines are wrong. The tool almost never stops with a clear error message. That is the single most important sentence in this document.

### P0 — Do these before calling anything “bankfull”

Each P0 below is written so you can understand it without opening the code. The table is the summary; the paragraphs underneath are the full explanation.

| # | Issue in one line | Evidence | Why P0 |
|---|---|---|---|
| P0-1 | **Synthetic fallback fabricates banklines.** `guide.buffer(120+(year%5)*15)` exported as Annual with `m_count=12`, `Date=YYYY-12-31`, success log. Inter-annual “change” is `year%5` artifact. | `scripts/RiverBodyExtractor.py`<!--ev :2016,2048-2049,2070-->, branch <!--ev :1960-1963--> never raises | Data fabrication; defeats Tool 1 coverage filter; test asserts it |
| P0-2 | **Annual OR = max inundation, not bankfull.** Cell-wise OR across months + MAXIMUM across tiles. One flood/cloud-leak permanently widens year. No persistence, no monsoon rule, no per-pixel count. | `scripts/RiverBodyExtractor.py`<!--ev :285-296,1892-1903-->, `mosaic`<!--ev :359--> | Systematic over-estimation; contradicts bankfull |
| P0-3 | **Monthly worker is zeros stub.** `m_water=zeros` never reads imagery; joblib parallelizes nothing real; real mask loop serial. | `scripts/RiverBodyExtractor.py`<!--ev :1684-1719,1885-1890,1969-1983--> | Perf claims invalid; dry detection on zeros |
| P0-4 | **Selective-download / SAR / Auto-Detect claims false.** S2 ZIP full-product despite “ONLY B03/B11/SCL”; S1 via S2 handler, no VV path; Auto-Detect downloads nothing. | `scripts/satellite_downloader.py`<!--ev :451-485,781-786,746-787-->, `.pyt`<!--ev :1036-->, extractor <!--ev :1846--> | 40–55 GB staging; monsoon gap unhandled; SAR misuse |
| P0-5 | **Bridging fabricates up to 25km with no flag.** 60–70m ribbons + 80m chords + 800m closing; no `Is_Synthetic` in GDB; `DSAS_uncy` hardcoded 10/30. | `scripts/RiverBodyExtractor.py`<!--ev :553-702,745-846,1654-1680--> | Observed vs hallucinated indistinguishable downstream |

#### P0-1 — The tool invents a river when it has no imagery. (Critical)

**What happens today, in plain language.** When the imagery folder for a year is empty or missing, the code does not stop with an error. Instead it takes your guide line (the rough centre line you drew), widens it by a fixed amount — 120 metres plus 15 metres times the remainder of the year divided by 5 — and then exports that widened ribbon as if it were the observed river for that year. It labels the row with `Months_Count=12` (as if twelve months of satellite data went into it) and `Date=YYYY-12-31`, and it logs success.

**Why this hurts you.** Imagine you run 2020–2025 and 2024 had no usable imagery. Your change analysis will show a big “migration” step into or out of 2024, but that step is pure arithmetic: 2023 gets `165 m` half-width, 2024 gets `180 m`, 2025 wraps back to `120 m`. Our validation experiment reproduced this exactly (see Appendix C): 2023 → 330 m full width, 2024 → 360 m, 2025 → 240 m, a 120 m fake narrowing. Because the row claims twelve months of data, Tool 1’s coverage filter cannot exclude it. Worse, the end-to-end test currently *asserts* this fabrication, so CI teaches newcomers that invention is correct.

**Alternatives we considered.** (a) Keep synthesising but flag it as `Is_Synthetic=1`. This is still fabrication — downstream users routinely ignore flags, and Tool 1 does not read the flag. (b) Interpolate from neighbouring years. This hides the difference between “no observation” and “no change” and invents migration timing. (c) Fail loudly: write a `Dry_Segments` gap record, export zero bank rows for that year, log an ERROR with a folder-tree dump, and return a non-zero exit. **We recommend (c).** It is the only option that keeps migration science honest: a gap stays a gap instead of becoming a fake data point.

**How to fix it.** Delete the `guide.buffer(120+(year%5)*15)` path, replace the empty-imagery branch with an ERROR + `Dry_Segments` write + `continue` (skip bank export), count contributing masks honestly (zero here), and rewrite the end-to-end test to stage two tiny real GeoTIFFs (one wet year, one dry year) and assert zero bank rows plus a dry record for the dry year.

#### P0-2 — The “annual” line is really the high-water line. (Critical)

**What happens today, in plain language.** In the happy path the tool builds a water-or-not map per raster tile and combines all of a year's tiles with the MAXIMUM rule, which on binary (0/1) inputs is identical to a logical OR: if *any* tile says “water here”, the annual map says “water here” (verified `mosaic_binary_water_masks` uses MAXIMUM). The monthly-worker → cell-wise-OR path (`raster_first_annual_union`) only runs in the fallback/synthetic branch. Either way there is no requirement that water appear in more than one month, no exclusion of monsoon flood months, and no per-pixel count of how many months agreed. *(Correction 2026-09-23: earlier wording said the happy path ORs twelve monthly maps — verified the happy path MAXIMUM-mosaics tiles; effect identical.)*

**Why this hurts you.** A single bad month — one monsoon overbank flood, one paddy-field flush, one cloud-shadow leak, one failed threshold — permanently widens that year’s bank. Because the tool’s stated goal is *bankfull* (the stable channel, not the flood), every year is systematically biased outward, and erosion/accretion rates computed in Tool 1 inherit that bias. Our OR-vs-vote experiment shows the mechanism: 5,000 floodplain cells wet in exactly one month survive OR forever, but vanish under any persistence vote.

**Alternatives we considered.** (a) Keep OR. Simple and never misses water, but equals maximum inundation by definition — wrong target variable. (b) Median composite (median reflectance, then detect water; or median of masks). Median reflectance needs a full band stack that is not implemented; median-of-masks with only 3–4 valid months collapses to dry-season low flow. (c) **Persistence (occurrence) vote: keep a pixel only if water appears in at least 2–3 months or about 25–30% of valid months, and store the per-pixel count.** Keep OR only as a separate QA raster called `Annual_Max_Inundation`, never as the bank source. **We recommend (c).** It matches the scientific definition of bankfull/channel-forming flow and the Pekel Global Surface Water “occurrence” practice, rejects single-month transients, and still tolerates monsoon-gappy years (8–9 optical months are enough for a 30% rule, while a 50% rule would bias toward low flow).

**How to fix it.** Accumulate a count raster (`sum(masks)/N_valid`), threshold at `max(2, ceil(0.30*N_valid))`, require `N_valid>=3` (otherwise fail loud per P0-1), add a monsoon toggle (exclude June–September for the bankfull product, keep a separate max-inundation product), and write the count raster so users can weight or filter by it.

#### P0-3 — The “parallel monthly worker” does no work. (High)

**What happens today, in plain language.** The function whose docstring says “computes monthly water mask, MNDWI, Otsu…” actually just returns an array of zeros the same size as the grid. It never opens any imagery file. The `joblib` parallel loop that supposedly speeds up monthly processing therefore parallelises nothing — it runs the zero-stub in parallel — while the real per-raster mask loop runs serially elsewhere and ignores the `parallel_cores` setting.

**Why this hurts you.** Performance claims and logs are meaningless, dry-reach detection runs on zeros instead of data, and any future attempt to “tune parallelism” will tune the wrong loop. It also means the zeros flow into the annual OR (P0-2) and then into the synthetic path (P0-1), compounding two other P0s.

**Alternatives we considered.** (a) Delete the stub and keep everything serial. Correct but slow on long rivers. (b) Full multiprocess including ArcPy/GDB writes. Maximally parallel in theory, but ArcPy is single-threaded-apartment (STA): concurrent GDB writes corrupt or crash with `999999` errors. (c) **Tile-parallel, ArcPy-free workers with years serial on the main thread.** Workers (spawned processes, no `arcpy` import) do pure numpy/rasterio/scipy/shapely work — MNDWI, Otsu, opening, labelling, tile union — while the main thread keeps all ArcPy calls (mosaic metadata, dissolve, GDB writes). **We recommend (c).** It bypasses the Python GIL, isolates crashes, and honours `n_jobs` everywhere instead of only over the stub.

**How to fix it.** Remove the zeros stub, route the real mask function through the worker pool, keep per-year GDB export serial, and add a heartbeat log so silent 20-minute runs become visible.

#### P0-4 — The downloader promises selective, SAR, and Auto-Detect behaviour it does not have. (High)

**What happens today, in plain language.** Three claims in the UI, XML, and docstrings are not true in the code. (1) “Only B03/B11/SCL are downloaded” — but the wired Sentinel-2 path downloads the full product ZIP (~1 GB) and the band-filter variables are unused. (2) “Sentinel-1 SAR fills monsoon gaps” — but there is no VV backscatter code anywhere (zero hits for VV/speckle/calibration), and the one S1 branch feeds S1 product IDs into the S2 band-download function, which cannot work. A single-band SAR file that does arrive falls into a 2-D passthrough that returns it as if it were already a water mask. (3) “Auto-Detect sensor” — downloads nothing and silently behaves as 30 m cells, erasing narrow rivers.

**Why this hurts you.** Four years of monthly data stage at 40–55 GB instead of ~8 GB, monsoon months stay gappy with no honest warning, and anyone who selects SAR gets optical processing applied to radar data. Oldest-first ordering (labelled “least-cloudy”) compounds the waste.

**Alternatives we considered.** For downloads: (a) keep full ZIPs (simple, but 85% waste); (b) **route through the already-written tiled Process API path** (selective bands, capped tiles) — recommended, ~85% saving, already in the file but unwired. For SAR: (a) build a real VV path now (calibration + speckle filter + terrain correction + −16…−18 dB threshold, 3–6 weeks + ROC validation) — correct long-term but not shippable now; (b) **optical-only with an explicit monsoon include/exclude toggle plus deleting SAR claims from code/XML/docs now, real VV later, fused only where optical is cloudy** — recommended. For Auto-Detect: implement a real resolver (inspect band metadata/resolution) or remove the option; shipping a dead option is worse than no option.

**How to fix it.** Wire `download_satellite_pipeline` to the tiled path, fix the S1 branch to raise `NotImplemented` until the VV path lands, add `include_monsoon` + `min_valid_months=3`, and scrub SAR/Auto-Detect wording until the capability exists.

#### P0-5 — Gaps up to 25 km are bridged with invented ribbons and no provenance. (Critical)

**What happens today, in plain language.** Where water observations have a gap along the guide (a dry reach, a barrage pond, a cloud gap), the tool draws a straight ribbon, typically 60–70 m wide, across the gap — up to 25 km long — then inflates everything with an 800 m morphological closing and 80 m chord patches. The invented pieces are merged into the same polygon as real observations, exported to the same feature classes, with no `Is_Synthetic` column. The uncertainty column `DSAS_uncy` is hardcoded to 10 or 30 based on the sensor *name string*, not on data.

**Why this hurts you.** Downstream you cannot tell what the satellite saw from what the algorithm hallucinated. A 25 km × 60 m ribbon is ~1.5 km² of invented water. Length and area statistics, and DSAS migration rates, treat it as real. An 800 m closing also welds tributaries and cuts 900 m necks at three separate stages, so the same constant both invents and destroys channels.

**Alternatives we considered.** (a) Keep 25 km unflagged bridging (100% connectivity, but hallucinates dry reaches). (b) No bridging at all (zero invention, but fragments envelopes and breaks the centreline splitter’s assumption of a single ring). (c) **Distance-limited, width-proportional bridging with provenance: cap each connector at e.g. `min(3× local width, 1–2 km)`, estimate local width from `2×area/length`, keep the existing `all_connectors` list through export as `Is_Synthetic=1` / `Connector_Len` / `Water_Frac`, and derive `DSAS_uncy` from contributing resolution.** **We recommend (c).** It heals plausible barrage/shoal gaps, refuses 10–25 km dry-reach invention, and lets analysts and Tool 1 filter connectors out.

**How to fix it.** Cap bridge length, compute per-gap width, thread connector flags through `bridge → close → export → GDB schema`, and replace the hardcoded uncy with a data-derived value. Long gaps become `Dry_Segments` records instead of ribbons.

### P1 themes (fix next, in §8 order)

The following are written as one-line reminders here and as full findings in Section 6: the water index uses MNDWI alone with a circular cloud-unmask, Otsu collapses silently, and hysteresis is too permissive; kernels, ratios, widths, and dates each have two disagreeing values; the guide line is a single point of failure with no CRS, direction, or multipart check and a missing `import pyproj`; rasters are read whole into RAM and Voronoi runs unchunked; `parallel_cores` is honoured once; Tool 0 is undocumented; `save_monthly` creates tables but never writes rows; DEM options are hidden; caches reuse stale masks.

---

## 5. Verification scorecard

| Track | Verdict |
|---|---|
| V1 P0 integrity (7 claims) | **7/7 CONFIRMED**, lines exact.<!--ev V1: synthetic :2016, zeros stub :1684-1706, dir-months :1859-1867, counts :1938 vs :2049, dates :1937 vs :2048, 2-D passthrough :214-215 to :1888-1903, OR :285-296 vs :2006, silent :146-148/:182-185/:262-263--> |
| V2 Sensor/downloader (10 claims) | **10/10 CONFIRMED**.<!--ev V2: ZIP :451-485, S1-via-S2 :781-786, Auto-Detect empty, cell :1846, 2500px :514-520, oldest-first :274/406/436 to :753/776, 401-only :574-577, SAR 0 hits, helpers 0 calls, QA bits :112-117--> |
| V3 Geometry (15 claims) | **15/15 CONFIRMED**. Kernel, ratio, dead Tier 4, bridge, closing/hairpin repeats, confluence, trim, hole-fill, Voronoi chain, Chaikin plus gorge bypass, crosses-only guard, guide break plus concat stitching, regime enum mismatch, dead metric transform.<!--ev V3: kernel 20:1910 vs 30:2012; ratio 0.10:1915 vs 0.25:468/2019; Tier4 0 calls; bridge 60:1919 vs 70:556; confluence 0.18:1224; trim 1.0:1729 + 10%:735-739; hole-fill :776-780/:840-841; Voronoi :866/:870/:881/:896 to :901-919; Chaikin :1512-1523 + gorge :1474-1504; crosses-only :1205; guide :1768-1783 + concat :599/769; Alluvial_Plain:1790 vs Unconfined:233, detect_longitudinal:245 0 calls; to_metric_transform dead :1907-1911--> |
| V4 Perf/storage (12 claims) | **11 CONFIRMED + 1 PARTIALLY**. Full-raster reads with triple-load fallback, flatten/label temporaries, year union holding all months, reload-plus-polygonise with orphan temp files, unchunked Voronoi, per-braid index rebuilds, DEM key problems, serial loops, hardcoded workers, missing progress, single-use cores, no resource probing, undeclared deps.<!--ev V4: RasterToNumPyArray:209, 3x loads :220-223, astype :228-230, flatten :232, label :257-261; union :1852/:1986/:2002 to :2006; RasterToPolygon :396/:424, _clean.tif :406-414, no-finally :450-459; STRtree :692, hairpin :1137/:1149; DEM :70/:221-230/:239/:242; intermediates :1882/:1895/:362-374/:417; serial :1885/:732-741, login :747-770, workers 6:326/4:671, Tool1 100%:749 vs Tool0; cores :1966-1971--> **PARTIALLY:** chunk guard bypassable by API but respected by the current caller.<!--ev :313 vs :1812-1815--> |
| V5 UX/docs (12 claims) | **12/12 CONFIRMED**. Undocumented Tool 0, empty monthly tables, hidden DEM options, missing CRS guard, XML/engine downloader mismatch, schema gaps, dead Auto-Detect cell rule, minimal validation, append-on-rerun outputs, ambiguous imagery tree, placeholder credentials.<!--ev V5: docs 0 hits; Monthly/Dry 0 InsertCursor; DEM sig :1737-1739 vs .pyt :1169-1184; CRS 0 hits vs Tool1 :733; XML :18 vs engine 0 hits; schema :1661-1677 + dates :1937/:2048; Auto-Detect to 30m :1846; updateMessages start<=end :1137-1144; out_gdb :1753-1763 + append :1633-1651; imagery walk :1856-1877; creds :9--> |
| V6 Cohesion | Widths W1–W15 disagree; D1–D11 duplications; flow breaks at every stage; tests exercise synthetic; Tool0→Tool1 OK iff PCS + single-branch (see §8) |

---

## 6. Verified findings by theme

> Each finding below follows the five-part shape promised above. “Alternatives” lists are genuine — the recommended fix won against the others for the stated robustness reason, informed by literature (Xu 2006 MNDWI; Feyisa et al. 2014 AWEI; Pekel et al. 2016 Global Surface Water; Otsu 1979) and by the lightweight experiments in Appendix C.

### 6.1 Water detection & remote sensing (Track A — all CONFIRMED)

#### A1. The tool uses one water index (MNDWI) with no backup checks. — High

**What happens today.** The function `calculate_mndwi` <!--ev scripts/RiverBodyExtractor.py:121-132--> computes a single number per pixel, `(Green − SWIR)/(Green + SWIR)`. Water is then decided from that number alone. Turbid or shallow water scores near zero and falls below the seed threshold (`seed=max(0.02,otsu)`<!--ev at :251-->); wet sand, moist soil, and burn scars score between −0.08 and 0.02 and are admitted by the candidate threshold (`cand=min(-0.08,otsu-0.08)`<!--ev at :252-->). Snow, bright urban roofs, algae-covered chars, and shadows also confuse a single ratio. The downloader locks this in: only Green (B03), SWIR (B11), SCL, and QA are ever fetched <!--ev scripts/satellite_downloader.py:305,465,548-->, so near-infrared (B08) and SWIR2 (B12) needed for any second opinion were never downloaded.

**Why this hurts you.** Overbank bias from wet soil is baked into every month and then made permanent by the annual OR (P0-2). Vegetated chars and turbid headwaters are missed and later “healed” by invented bridging (P0-5), so spectral errors become geometric fabrications.

**Alternatives we considered.** Keeping MNDWI-only is cheapest (two bands) but cannot separate shadow from water — this is exactly why Xu 2006, Feyisa 2014, and the Pekel Global Surface Water expert system all moved beyond a single index. A single fixed threshold (e.g. always 0.0) is deterministic but wrong across seasons and turbidity regimes. **We recommend a multi-index vote once re-acquisition is possible: `water = (MNDWI > otsu OR AWEIsh > 0) AND NDVI < 0.1 AND SWIR < cap`, plus a snow guard.** AWEIsh (`Blue + 2.5·Green − 1.5·(NIR+SWIR1) − 0.25·SWIR2`, Feyisa et al. 2014) was designed to reject shadow and dark surfaces and roughly halves commission/omission versus MNDWI; NDVI vetoes vegetation and wet fields; the SWIR cap vetoes cloud and bright soil. The failures are orthogonal, so they cancel instead of stacking.

**How to fix it (Phase 2).** Extend the CDSE Process evalscript and the M2M band list to fetch S2 B08/B12 (Landsat `SR_B4/B5/B7`), harmonise reflectance scaling per ingest path, and implement the vote rule. Until then, document MNDWI-only as a known limitation.

**How you will know it worked.** Commission on shadow/urban tiles and omission on turbid tiles both fall on a hand-labelled regression set; per-tile Otsu/AWEI agreement is logged.

#### A2. The Landsat cloud mask uses the wrong bits and is never called. — Latent (blocked: no USGS key; S2-only ops unaffected)

**What happens today.** The helper `mask_landsat_qa_pixel` <!--ev scripts/RiverBodyExtractor.py:102-118--> says in its docstring that bit 5 is snow and bit 7 is cirrus, but the code masks bits 1, 3, 4, and 7 (dilated, cloud, shadow, and bit 7). In the USGS Collection 2 spec, bit 7 is *water* and bit 2 is high-confidence cirrus — so the helper as written would throw away real water, never mask snow, and ignore fill/saturation bits. `QA_RADSAT` is never downloaded <!--ev scripts/satellite_downloader.py:305-->. Both helpers have zero callers: the main mask function <!--ev compute_binary_water_mask_raster:237-245--> inlines its own Sentinel-2 SCL logic and is called with the default `scl_band=3` <!--ev :1950-->. *(Correction 2026-09-23: earlier wording said “Landsat QA integers are misread as SCL labels”. Verified this does NOT happen in current ops — with no USGS key the Landsat download branch is inert (login returns False, zero scenes) and the helper is dead code. If Landsat tiles were ever hand-staged, the real failure modes would be: (a) separate single-band files such as `QA_PIXEL.TIF` hit the 2-D passthrough <!--ev :214-215--> and are returned as if already a water mask; (b) a multiband stack would have band 3 (Red for Landsat, not QA) read as SCL. Both are wrong, but neither is “QA read as SCL”.)* **Status: latent — S2-only ops unaffected; gated on a USGS key + one staged Landsat sample.**

**Why this hurts you.** *If* Landsat is ever staged, the dead helper plus the S2-only mask branch plus the 2-D passthrough would corrupt that year (lost water / invented water), and P0-2 would freeze it into the annual line. Today, with no USGS key and no staged Landsat, there is no Landsat year — so this finding is dormant, not active.

**Alternatives we considered.** Patching the bit constants in place is necessary but not sufficient, because the single SCL-shaped branch cannot serve two sensors. **We recommend a dedicated Landsat branch — but only once Landsat is actually used: correct C2 mapping (mask bits 0,1,2,3,4,5 plus medium/high confidence bits 8–15; never mask bit 7 = water), ingest `QA_RADSAT`, add a sensor dispatch plus a 2-D-input guard so single-band files can never passthrough as masks, and actually call the helpers.** This is more robust than a constant patch because it removes the type confusion and the dead-code trap — but it stays *blocked* until then.

**How to fix it (deferred — blocked on USGS key + staged Landsat sample; NOT Phase 1).** Immediate (no key needed): make `sensor_type=Landsat` fail loudly when no Landsat data is staged, and keep the 2-D guard so single-band files ERROR instead of passing through as masks. Later, when Landsat is wired: correct the map, add the branch, ingest the missing band, wire the calls, and add a unit test that feeds synthetic QA values (water, snow, cirrus, fill) and asserts the right keep/mask decision.

#### A3. The cloud mask lets clouds back in by asking the water signal. — High

**What happens today.** Lines <!--ev :242-245--> say: SCL classes 8/9 (cloud) with SWIR ≤ 0.15 become “clear”; SCL 3 (shadow) with MNDWI > 0 becomes “clear”; SCL 10 (cirrus) is kept whenever MNDWI > 0. In other words, the same MNDWI/SWIR signal that decides water is allowed to overrule the cloud label. Classes 1, 2, 7, and 11 (saturated, dark-area, unclassified, snow-adjacent) are never masked, and `dataMask` (fetched at `scripts/satellite_downloader.py`<!--ev :548-->) is never used.

**Why this hurts you.** Real clouds and haze over water re-enter as water, and the annual OR makes each leak permanent. Monsoon months are the worst affected — exactly when the tool claims SAR gap-filling (which does not exist).

**Alternatives we considered.** Blindly trusting SCL is simple but wrong in the other direction: Sen2Cor is known to mislabel turbid water as cloud/shadow, which would sever rivers. Keeping the current override recovers those pixels but re-admits real cloud. **We recommend an agreement rule: an opaque SCL/QA label (cloud, shadow, cirrus, snow) can only be overruled when two independent signals agree (e.g. SWIR absorption *and* brightness *and* NDVI), never by MNDWI alone; mask cirrus in monsoon; project shadows from solar geometry; dilate the final cloud mask by one pixel.** This keeps turbid-water recovery (via a validated branch) while ending the circular logic where water votes for itself.

**How to fix it (Phase 2).** Implement the agreement gate, consume `dataMask`, add the dilation, and log per-tile cloud fraction so monsoon-gappy years are visible.

#### A4. The automatic threshold fails silently on uniform scenes. — High

**What happens today.** Otsu’s method <!--ev scripts/RiverBodyExtractor.py:135-186--> assumes the histogram has two humps (land and water) and picks the valley between them. On a land-only tile (or an all-water tile) there is no valley, so the raw value is meaningless. The code clamps to [−0.08, 0.15] and otherwise returns 0.00 <!--ev :184-186-->, or returns 0.00 when fewer than 50 pixels are valid <!--ev :147-148-->. The caller <!--ev :232--> receives a bare number and cannot tell “confident valley at 0.03” from “collapsed default 0.00”. The user offset `water_offset` then shifts both cases blindly.

**Why this hurts you.** A confident threshold and a collapse look identical downstream. Dry-season tiles get a fabricated water level, wet-season tiles get shifted the same way, and nobody can diagnose it from logs.

**Alternatives we considered.** A global fixed threshold is predictable but wrong per regime. Local/adaptive Otsu handles gradients but is expensive, creates seams, and still collapses inside uniform windows. **We recommend returning `(threshold, confidence, unimodal_flag)` from the Otsu function, computed from between-class variance effectiveness (the standard Otsu quality metric), water fraction, and peak separation; on low confidence, fall back to the adjacent-month median or the corridor-global prior instead of 0.00, and log threshold + effectiveness per tile.** Our stdlib experiment (Appendix C) confirms the signal exists: land-only effectiveness ≈ 0.64 versus bimodal ≈ 0.88 on the same code shape. This preserves per-tile adaptation where it is valid and refuses to lie where it is not — strictly more robust than either fixed or local Otsu alone.

**How to fix it (Phase 1).** Change the return type, add the fallback chain, expose the clamp bounds in the UI (not just `water_offset`), and add a land-only collapse regression test.

#### A5. The region-growing step floods the floodplain. — Medium-High

**What happens today.** Hysteresis <!--ev :251-261--> grows water outward from high-confidence seeds (`seed=max(0.02,otsu)`) into low-confidence candidates (`cand=min(-0.08,otsu-0.08)`) using connected components (`scipy.ndimage.label`). With a typical Otsu near zero, the candidate floor is −0.08 — the documented wet-soil band — so one true seed connected to damp fields floods the whole connected damp area. If there are no seeds at all, the result is silently all-zero with no minimum-seed check (the `except`<!--ev at :263--> only catches exceptions).

**Why this hurts you.** Single seeds become kilometre-scale overbank sheets, which OR then freezes. Empty-seed scenes masquerade as confident dry scenes.

**Alternatives we considered.** A single threshold avoids flooding but fragments shallow edges and braids. A region-size filter alone removes ponds but cannot fix spectral confusion and kills narrow reaches. **We recommend tightening the candidate floor to `cand=max(-0.03,otsu-0.05)`, gating growth with the SWIR absorption ceiling (and NDVI when available), requiring a minimum seed area, and falling back to single-threshold mode when seeds are absent.** −0.03 keeps the shallow fringe (edge recall) while cutting the wet-soil tail (commission); SWIR provides the independent physical veto that size alone cannot.

**How to fix it (Phase 1).** Change the two constants, add the gate + seed-area check + fallback, and add a shadow-adjacent hysteresis test.

#### A6. The green-floor check cuts both ways. — Medium

**What happens today.** Pixels with Green < 0.03 are forced to land <!--ev :235,246-->, with no harmonisation of what 0.03 means across ingest paths (Process FLOAT32 reflectance vs M2M integers vs user GeoTIFFs). Dark gorge water is discarded as land (and later reinvented by bridging<!--ev at :649-->); bright snow and urban roofs pass. A code comment<!--ev at :239--> mentions a SWIR ceiling (`B11 ≤ 0.15`) that is never enforced except inside the cloud branch.

**Why this hurts you.** Headwaters and gorges are systematically erased, then synthetically rebuilt — the worst combination: lose the observation, keep the hallucination.

**Alternatives we considered.** Removing the floor admits noise; keeping it admits scale errors. **We recommend harmonising scaling per ingest path first, then pairing the green floor with the documented SWIR ceiling as a companion check.** Two independent physical tests (green brightness + SWIR absorption) are strictly harder to fool than one.

**How to fix it (Phase 2).** Add per-path scale factors, enforce the SWIR ceiling, and gate gorge behaviour on the DEM barrier rather than brightness.

#### A7–A8. There is no SAR and no median; the annual composite is a flood map. — High/Critical (SAR gap-fill design agreed 2026-09-15)

**What happens today.** The module docstring <!--ev :10--> promises “median cloud-free reflectance & Sentinel-1 SAR gap fill”. Neither exists: there are zero code hits for VV, speckle, VH, or calibration, and the monthly worker never reads imagery. Monsoon S1 handling is nested inside the `All` branch <!--ev :764--> and calls the S2 band function <!--ev :786--> with an S1 product ID. A single-band SAR file falls into the 2-D passthrough <!--ev :214-215--> and is returned as if it were already a water mask. The annual composite (<!--ev :285-296--> cell-wise OR plus <!--ev :359--> MAXIMUM mosaic) plus synthetic fallback<!--ev :2016--> plus fictional dates/counts<!--ev :1937/:2048 and :1859-1867/:1938/:2049--> complete the picture: maximum inundation labelled as bankfull. See P0-2–P0-4 for full plain-language versions, alternatives, and winners.

**Agreed SAR gap-fill design (mask-first, gap-only, era-native snap).** Optical stays primary. For any month, build `water_opt + valid_opt` from the optical vote first. Build `water_sar` independently from Sentinel-1 (VV/VH backscatter — there are no spectral indices on SAR; `VV < −16…−18 dB` tuned + Lee speckle + terrain correction + VH veto for wind-roughened water + VV/VH ratio, Otsu on VV with confidence, HAND mask), then resample **the SAR water mask** (not backscatter) onto the native optical grid and fuse with a strict no-overwrite rule:

```
water_fused = where(valid_opt == 1, water_opt, water_sar_resampled)
N_optical / N_SAR counted separately per pixel; Pct_SAR logged per year
```

Resampling contract: `snapRaster = native optical mosaic`, SAR mask with `NEAREST`, SAR reflectance (if ever used) with `BILINEAR`. Native grid is era-dependent: pre-Sentinel-2 science data (before ~2015-06-23 launch / July 2015 first usable) native = 30 m Landsat; post = 10 m Sentinel-2. S1 IW GRD is 10 m spacing (~20 m resolution) so snap loss is minimal, but never downsample optical to SAR. The 2-D guard (Phase 0) must therefore allow single-band input **only** on the explicit SAR path (`sensor==S1` + VV/VH metadata present), and ERROR elsewhere.

**Pre-April-2014 SAR (S1A launch April 2014 is a hard gate).** No free drop-in replacement. Practical free options are all separate pipelines with their own thresholds (C-band S1 thresholds do NOT transfer): ALOS PALSAR/2 L-band (2006–2011, 2014–, ASF RTC free, 25 m/10 m, best under vegetation, HH/HV ~−20…−25 dB) is the only one worth wiring for critical monsoon gaps; Envisat ASAR (2002–2012, ESA EO CAT) and ERS-1/2 (1991–2011, ASF) have patchy coverage. RADARSAT/TerraSAR-X/COSMO-SkyMed are commercial and out of scope. Default pre-2014 behaviour: Landsat-5 TM (1984–2013) + Landsat-7 ETM+ (1999–, SLC-off after 2003) + Landsat-8 (2013–) + persistence vote + monsoon-excluded bankfull + graduated warning (see Phase 0). Only task ALOS RTC for named gap years.

**Efficiency gating (no unnecessary SAR).** Era-gate queries (never query S2 `<2015-06`, S1 `<2014-10`); query/download S1 **only** for months where optical is missing or `cloud_frac > thresh`, or monsoon months under the monsoon toggle; intersect all queries with `guide.buffer(buffer_km)` tile footprints; short-circuit months once `N_valid` target is met. Full-ZIP S2 path stays deprecated in favour of tiled Process API.

The Phase 0–1 fix is: persistence vote with per-pixel counts (`N_optical`, `N_SAR`), a monsoon toggle (exclude 06–09 or SAR-only for bankfull; separate flood product), a 2-D input guard with SAR-path exception, gated/deleted synthesis replaced by graduated warning + `Is_Estimated` (see §9.2/Phase 0), a unified `YYYY-10-15` date, and contributing-mask counts.

#### A9–A11. Mixed grids, wrong uncertainty, and stale caches. — High/Medium

**What happens today.** Auto-Detect downloads nothing yet sets 30 m cells <!--ev :1846-->, erasing sub-40 m rivers. Mixed 10/30 m inputs take their grid from whichever raster comes first (`cellsize=first`<!--ev at :357-->), so output depends on file order. `DSAS_uncy` is derived from the sensor *name string* <!--ev :1677-->, not data. S2 20 m B11/SCL bands are forced onto a 2500 px grid <!--ev :514-520-->, and tile overlaps resolve water-wins, baking the most permissive tile’s false positives into the mosaic. Any cache entry larger than 1000 bytes is reused<!--ev :204-205 plus downloader :507/:318-->, resurrecting stale or truncated masks.

**Why this hurts you.** Narrow rivers vanish or survive based on folder listing order; uncertainty values mislead DSAS users; reruns silently reuse last month’s mistakes.

**Alternatives we considered.** Documenting “don’t mix resolutions” pushes the burden onto novices — the exact users the tool promises to serve. **We recommend an era-native grid contract plus honest caching: target grid is era-dependent (30 m Landsat-native before usable S2 ~July 2015; 10 m S2-native after), never order-dependent (`cellsize=first` deleted); declared resampling (bilinear for reflectance, nearest for QA/SCL and for resampled SAR masks, `snapRaster` = native optical mosaic so lower-res SAR snaps to higher-res optical with perfect pixel alignment and no native-pixel overwrite); per-pixel sensor/res provenance (`N_optical`, `N_SAR`, res); `DSAS_uncy` from contributing resolution, consensus (not MAXIMUM) over tile overlaps, a global Otsu prior ±δ, an `Auto-Detect ≡ All` resolver or removal of the option, and hash-plus-mtime-plus-params-plus-version cache keys with `force_recompute` passthrough.** Deterministic grids and content-addressed caches are more robust than order-dependent behaviour and size-based reuse by construction.

**PAN-sharpening / upscaling verdict (decided 2026-09-15, not a TODO).** No true PAN-sharpening for Sentinel-2 (no pan band) — the real need is `20 m B11/SCL → 10 m` harmonisation inside the grid contract (bilinear reflectance, nearest SCL/QA; Sen2Res/DSen2-class super-resolution optional later). No Landsat 30 m → 10 m upscaling by default: bilinear/cubic upsampling fabricates precision and corrupts DSAS rates and `DSAS_uncy` honesty. Landsat stays 30 m era-native. Optional 15 m Landsat-pan (B8 Gram-Schmidt/Brovey) product is allowed only as opt-in experimental output flagged `Is_Estimated=1`, never as the bankfull source. Rationale: one physical pixel size per era beats fake resolution; narrow-river (<40 m) recall is handled by the estimator flag + `DSAS_uncy`, not by inventing pixels.

**How to fix it (Phase 1–2).** Implement the era-native target grid, the resolver, consensus overlap, provenance fields (`N_optical/N_SAR/res`, `Primary_Tile/All_Tiles`, `Is_Estimated`), and the new cache keys; add mixed-grid and stale-cache regression tests. Do not implement PAN-sharpen/upscale paths beyond 20 m → native harmonisation.

---

### 6.2 Cleaning engine & geometry (Track B — all CONFIRMED)

> Reading note: “Tier” means a cleaning stage. Tier 1 removes thin ditches (morphological opening). Tier 2 drops ponds and oxbows shorter than a reach-span rule. Tier 3 fills interior holes (islands). Tier 4 was supposed to prune tributary stubs (it only simplifies lines today — the numbering is misleading). Tier 5 trims 1 km off each end where the corridor clips the river.

**Hardcoded-parameter table (only `buffer_km/trim_km/water_offset/min_area_ha` are exposed in the UI):**

| Parameter | Defined | Called with | Effect on you |
|---|---|---|---|
| Tier1 kernel | <!--ev :299,379:2--> | <!--ev :1910--> 2px S2/1px L30 vs <!--ev :2012--> 3px/1px | Headwaters narrower than ~40 m are erased; two openings in the same tool disagree |
| Tier2 span | <!--ev :464-471--> 4000/0.25/1000/500/500k | <!--ev :1915--> 0.10 vs <!--ev :2019--> 0.25 | Oxbows longer than 500 m are dropped; canals pass; kept set depends on processing order |
| Tier3 island | <!--ev :525--> 1km² | <!--ev :1918/:2025--> | A 1×1 km vegetated char still counts as “sandbar” and is filled |
| Bridge | <!--ev :553-563--> 70/15/25km/1500/500k/75/2000 | <!--ev :1919--> 60, rest default | A 25 km dry reach can be hallucinated as river |
| Closing | <!--ev :745-751--> 800/6500/15 | <!--ev :1920/:2028--> repeats | Necks narrower than 1600 m are cut; everything beyond 6.5 km radius is clipped |
| Hairpin | <!--ev :1092-1096--> 250/400-5000 | <!--ev :1492-1498--> repeats | Same thresholds for 10 m Sentinel and 30 m Landsat, for headwaters and the Ganga |
| Confluence | <!--ev :1224-1238--> 0.18/1500-65000/2500 | pass-through | Never validated against Gandak-scale tributaries |
| Trim | <!--ev :723-725--> 1000 | <!--ev :1847--> km→m, <!--ev :1926/:2035--> | 40% of a 5 km study reach is deleted; the 10% short-line fallback is hidden |
| Tier4 | <!--ev :705--> simplify-only | 0 calls | Dead code; the “5-tier” story is really 4 tiers |

#### B1. Bridging, closing, and braid handling invent and destroy channels. (Critical/High)

**What happens today.** Bridging <!--ev bridge:619-651--> takes each uncovered guide segment and draws `substring(s0−200, s1+200).buffer(30–35)` plus a 15 m weld <!--ev :606-->. Closing <!--ev close:803--> inflates by +800 m and deflates by −800 m, then unions the result with the pre-simplified polygon (`unified([simp_pre,closed])`<!--ev at :810-->, which can create figure-8 self-touching rings) and patches junctions with `chord.buffer(80)` <!--ev :828-->. Braid width is estimated as `2·area/length` <!--ev :667-->, which mis-measures tanks and ponds, and `largest-wins` <!--ev :699-700--> drops real anabranches. Tier 3 plus closing replaces every ring by its exterior (`Polygon(exterior)`<!--ev at :778/:841-->), which solidifies the entire braidplain — a 2–5× width bias in diara (braided) reaches.

**Alternatives we considered.** Unflagged 25 km bridging maximises connectivity but hallucinates; no bridging is honest but fragments the polygon the splitter expects. Fixed 800 m closing is one number for all rivers — far too big for headwaters, arbitrary for a 2000 km river. **We recommend width-proportional, flagged bridging (B-cap `min(3× local width, 1–2 km)` + `Is_Synthetic` provenance, per P0-5) and per-reach adaptive closing (`800/200/60 m` by local width/regime, reusing the existing mountain-barrier and `60/−40` canyon-fallback logic<!--ev at :800-819-->).** A wide braidplain keeps 800 m; a medium reach uses 200 m; a gorge uses 60 m. Same code shape, but the radius follows hydraulic geometry instead of ignoring it. Tier 1’s kernel should likewise become a physical radius (`25 m / cell_size`, unifying the `20/cell` vs `30/cell` split), and Tier 2 should unify on one ratio plus its existing anchor/lateral guards.

**How you will know it worked.** Gap-healing rate on barrage test reaches stays high while invented-area on dry test reaches falls to near zero; braidplain width error on diara reaches drops; connector fraction is queryable in the GDB.

#### B2. The centreline does not scale and its fallback is circular. (High)

**What happens today.** `n = length/50` <!--ev :866--> samples a boundary point every 50 m — about 80,000 points for a long Ganga reach — then runs a full Qhull Voronoi <!--ev :870-->, a per-ridge containment test <!--ev :881-->, a per-node guide projection <!--ev :892-893-->, and Dijkstra shortest path, all unchunked. The result must reach 70% of the guide length (`0.7×guide`<!--ev at :896/904/908/913/917-->, an arbitrary constant) or the code falls back to returning the guide line itself <!--ev :901-919--> — which is circular when the input was already the synthetic guide buffer. Splitting <!--ev split:996-1020--> pairs extreme points and breaks on pinched or braided rings; its correctness guarantees <!--ev :939-942/:1081--> require a simple ring after `make_valid/buffer(0)` repairs <!--ev :789/805/811/843-->.

**Alternatives we considered.** A raster distance-transform skeleton is O(N) and fast but pixel-staircased and imprecise on 800 m-closed polygons, with hard hole handling. Unchunked Voronoi is the most accurate where it fits but blows memory and time on long rivers and drops braids to a single component. **We recommend chunked Voronoi: reuse the file’s own 50 km chunk + 5 km overlap pattern (already used by the confluence pruner<!--ev at :1254-1255/:1296-1302-->), bound points per chunk, and stitch in station order.** Complexity drops from `n log n` on 80k points to `k·(n/k log n/k)` with constant memory, with no accuracy loss per chunk and a logged fallback rate instead of a silent 0.7× swap.

#### B3. Smoothing shrinks bends; the regime switch is unwired. (High)

**What happens today.** Two Chaikin iterations <!--ev :1512-1525--> cut every corner twice, which systematically moves banks inward at bends and corrupts metre-per-year migration signals (our Appendix C corner experiment shows the inward march explicitly). The gorge bypass <!--ev :1475-1504--> would mitigate this, but it keys off a global boolean whose default (`Alluvial_Plain`<!--ev at :1790-->) does not even match the classifier’s success string (`Unconfined_Alluvial_Plain`<!--ev at :233-->); the per-reach classifier `detect_longitudinal` <!--ev :245--> is never imported (<!--ev :60-64--> omits it) and never called, so a 2000 km mixed river gets one class. The non-crossing enforcer checks only `crosses` <!--ev :1205-->, and its revert can reintroduce pruned loops; the second bank is smoothed against the trimmed (not cleaned) opposite bank <!--ev :1930-1935 asymmetry-->.

**Alternatives we considered.** Keeping Chaikin×2 removes raster stair but guarantees shrinkage. Pure volume-preserving smoothing preserves area but leaves real chute spikes. **We recommend curvature-adaptive, volume-preserving smoothing gated by the wired per-reach regime: keep the gorge bypass for all confined reaches (DP-only), single-iteration compensated Chaikin or Gaussian/PAEK elsewhere, keep the `opposite_bank` guard and barrier checks, assert simplicity, check `intersects` (not just `crosses`), and iterate prune→smooth→check.** Smooth the noise, keep the cliffs.

**How to fix it (Phase 2).** Wire `detect_longitudinal_regimes` → per-reach closing/smoothing/pruning parameters, add area-delta logging, harden `split`, and add a bend-amplitude preservation test.

#### B4. The guide line is a single point of failure; CRS handling can crash. (Critical)

**What happens today.** Only the first feature of the guide feature class is read (`first-feature break`<!--ev at :1768-1783-->); multipart guides are silently truncated, and stitching elsewhere (`concat`<!--ev at :599/:769-->, plus Topo) concatenates in arbitrary order. Left/right assignment uses 29 samples <!--ev :1048-1062-->, so a reversed guide swaps the banks. The DEM talweg probe (350 m lateral at `Topo`<!--ev :153-->) sits inside a 3 km braidplain and therefore always votes “plain”. `to_metric_transform` <!--ev :383--> is dead because the caller <!--ev :1907-1911--> omits it. CRS is the sharpest edge: metre math (`×1000`<!--ev at :1698/:1798-->, `÷1000`<!--ev at :1668-->) assumes a projected system, but there is no PCS guard (compare Tool 1’s guard<!--ev at :733-->), and the TOPO path calls `pyproj.Transformer` <!--ev :1796--> without ever importing `pyproj` — a `NameError` on that path, swallowed by a broad `except` into silently unconstrained output. Only the satellite-bbox branch is CRS-safe.

**Alternatives we considered.** Documenting “please supply a clean single-part projected guide” preserves every silent failure for novices. **We recommend a preflight plus ordered stitch plus explicit CRS: check PCS/projected, single-part (or station-ordered `linemerge` with gap records), flow direction (DEM-downhill), vertex density, and AOI coverage; top-level `import pyproj` with `factoryCode` validation and loud failure.** Kilometre-scale stationing errors are eliminated by cheap checks.

#### B5. Trim and tributary clipping amputate in-scope channels. (Medium)

Trim <!--ev tier5:723--> unconditionally removes 1 km from each end (10% fallback for short lines<!--ev at :735-739-->), which deletes 40% of a 5 km AOI, and the 6.5 km circular clip (`intersection(guide.buffer(6500))`<!--ev at :785-->) amputates in-AOI confluences. **Recommendation:** keep the 1 km trim (it correctly removes corridor-clip caps) but document it, co-register it across left/right/centreline, and replace the radial clip with a junction-angle tributary test so real confluences survive.

**Small vs huge vs gorge (summary).** Streams under ~100 m are erased by Tier 1 plus `min_area 20000` <!--ev :379--> plus `min_span 1000` <!--ev :469-->; braidplains wider than ~3 km are clipped by the 4000/6500 caps plus `braid_gap 1500` <!--ev :560--> plus `braid_dist 2000` <!--ev :563-->; gorges need the DEM barrier or the 800 m weld fuses walls and necks (the `60/−40` fallback<!--ev at :801--> nets +20 m). The per-reach adaptive family in B1–B3 fixes all three arms at once.

---

### 6.3 Performance, memory, storage, adaptivity (Track C — 11 CONFIRMED + 1 PARTIALLY)

> Reference workload used throughout: **200 km × 20 km at 10 m = 40M pixels** (uint8 40 MB, float32 160 MB, 4-band 640 MB; buffered 88M px; 12 months uint8 ≈ 0.5 GB as held, ~1 GB with temporaries; 2500 px cap → 80 m cells on a full bbox; DEM 200×20 km at 30 m ≈ 4.4M cells ≈ 220 MB peak; observed `DEM_Cache` 1.11 GB; S2 ZIP ~1 GB vs selective ~0.15 GB per scene).

#### C1. Memory: the tool loads whole rasters and holds whole years. (High)

**What happens today, in plain language.** Every scene is read fully into memory (`RasterToNumPyArray`<!--ev at :209-->, no windowing), with three separate full reads as fallback <!--ev :220-223-->, then copied by `astype` <!--ev :228-230-->, copied again by `flatten` <!--ev :232-->, and labelled as int32 <!--ev :257-261--> — roughly 1.5 GB peak per call on the reference workload. All twelve monthly masks are then held at once <!--ev :1852/:1986/:2002→:2006-->, reloaded for opening, duplicated as `_clean.tif`, and polygonised whole (`RasterToPolygon`<!--ev at :396/:424-->, which can fail natively with `000426`). Voronoi holds 8–80k points plus ~120k graph objects plus Dijkstra, unchunked <!--ev :866-894-->; `buffer(800)` densifies boundaries ~50× <!--ev :803-->; the meshgrid+cKDTree path<!--ev :394-412--> (~220 MB if its guard were bypassed — possible by API, not taken by the current caller<!--ev at :1812-1815-->) and WKT round-trips <!--ev :424-459--> add more; STRtree is rebuilt per braid <!--ev :692--> and hairpin/confluence pruners are O(n²)/~1M GEOS ops per 200 km <!--ev :1137/:1149/:1313-->.

**Alternatives we considered.** Keeping full-raster ArcPy is simplest and preserves exact current thresholds, but peak RAM grows with reach length without bound. Lazy Dask/VRT is elegant but heavy in a Pro clone environment and still needs chunked vectorisation. **We recommend windowed rasterio I/O with streaming union: 2048×2048 tiles (≈4 MB uint8 / 17 MB float32 / 16 MB int32 label → under 128 MB peak per worker with temporaries), an on-disk `memmap` annual accumulator (peak O(tile), not O(12× raster)), per-tile Tier-1 + polygonise + dissolve (`unary_union`), sampled Otsu (no `flatten`), and tile-local labelling.** The repo already proves the pattern: `DEMManager` uses VRT zero-RAM mosaics and `TopographicConstraint` chunks beyond 80 km into 50 km pieces. Memory becomes independent of river length, runs survive laptops, and failed tiles become retryable.

#### C2. Disk: full ZIPs, orphan temp files, and cache collisions. (High)

**What happens today.** The “selective” band filter <!--ev :464-465--> is unused — the `$value .zip` download <!--ev :471--> fetches full products, so 4 years × 12 months stage at 40–55 GB. Each year writes a mask plus a mosaic plus a GDB raster copy<!--ev :362-374--> (observed 148 MB GDB), orphans `_clean.tif` on crash (no `finally`<!--ev at :450-459-->), and collides in `in_memory/poly_{pid}` <!--ev :417-->. DEM caching keys on float-formatted bboxes <!--ev :239--> and tile counts <!--ev :221-->, with 10 KB vs 1 MB staleness checks <!--ev :70/:242-->, no TTL or manifest; resume (`.part` + `Range`) exists only for one download path <!--ev :155-211-->, not Process <!--ev :564-->.

**Recommendation (most robust).** Route through the tiled Process API (kills full ZIPs, ~85% saving), `finally`-cleanup temp files, cursor with `where=gridcode=1` + generators, hoist STRtree/simplify out of loops, fix DEM keys to tile-hash + CRS + res, add a `run_manifest.json` with resume, and declare hidden deps (`joblib/networkx/pyproj/GDAL/requests/geopandas` are imported but absent from `requirements.txt`/`environment.yml`).

#### C3. Speed: parallelism is wired to the wrong loop. (High)

**What happens today.** Threads run over the zeros stub<!--ev :1969-1983 over :1706-->; the real mask loop is serial <!--ev :1885-1890--> and ignores `n_jobs`; years × months are serial <!--ev :732-741--> with per-month logins <!--ev :747-770-->; workers are hardcoded <!--ev 6:326/4:671--> with no pipeline passthrough; Tool 1 reports `100%`/heartbeats<!--ev :749 and :510-511--> while Tool 0 goes silent for 20+ minutes; the 80 m downsample path erases the river before Tier 1 (→160 m effective).

**Recommendation (most robust).** Tile-parallel ArcPy-free process pool (years serial for STA GDB), `parallelProcessingFactor` plumbed for Tool 0, per-tile vectorise+dissolve, vectorised pruners (`query_bulk`, guide-KDTree, conditional barrier intersect), DEM LRU, checkpointed streaming union. See the STA argument in P0-3: years must stay serial for GDB writes; parallelism lives inside tiling and raster math.

#### C4. Adaptivity: none — the same constants run on 8 GB laptops and 128 GB workstations. (High)

Cores `-1` <!--ev pyt:1118→1160→1183→run:1736--> is honoured only<!--ev at :1966-1971-->; `psutil/virtual_memory/disk_usage/MemoryError` have zero hits; tiles are fixed 25/50 km. So 8 GB machines swap or OOM while 128 GB machines idle. **We recommend a small resource-aware orchestrator: probe `available RAM / cpu_count / free disk` with `psutil` at startup, size `tile_px` and `workers` from `per_worker ≈ 4·tile_float + label_int + overhead` as `workers = min(cpu−1, RAM//per_worker, io_cap)`, preflight expected staging versus free disk (else shrink tiles/workers, force the VRT path, or go sequential with a warning), and log the chosen plan.** The same binary then adapts from a 5 km test to the 200 km Ganga to a CI runner without manual tuning.

---

### 6.4 UX, params & docs (Track D — all CONFIRMED)

Each item below is a full sentence a first-time user can act on.

- **Empty folders produce fake rivers instead of errors (High).** An empty `YYYY/MM` tree still yields “COMPLETE” with Annual rows<!--ev :2016 + success :1957/:2070--> (no ERROR); directories count as months<!--ev :1859-1867--> — the end-to-end test even asserts `Months_Count==4` for four empty dirs<!--ev test_end_to_end_extractor.py:57-59-->. *Fix:* fail loud + tree dump + zero Annual rows (P0-1).
- **Almost no input validation (High).** `updateParameters` just returns and `updateMessages` checks only `start<=end` <!--ev :1137-1144-->. There are no checks for guide CRS, imagery existence, sensor era, disk space, or credentials. *Fix:* fail-fast list in §12 (guide exists/single-part/PCS, imagery globs, era gates `S2≥2015/L8≥2013/S1≥2014`, `buffer/trim>0`, `trim·2<length`, offset ±0.2, `min_area>0`, cores range, GDB writable).
- **Tool 0 is undocumented (High).** Zero hits for Extractor, bankfull, `Annual_Left`, `Months_Count`, or `DSAS_uncy` in the UserGuide/README/sample README; the TOC lists Tools 1–6 only. The GDB schema (`Year/Date/Months_Count/Sensor/Length_km/DSAS_date MM/DD/YYYY/DSAS_uncy 10|30`<!--ev at :1654-1680/:1825-1832-->, dual dates <!--ev :1937/:2048-->, dir counts <!--ev :1938/:2049-->) appears nowhere in UserGuide Part 10. *Fix:* write Part 5.0 + Part 10 rows, state that bankfull currently equals annual-OR until Phase 1 changes it.
- **`save_monthly` creates tables but never writes rows (High).** Three feature classes are created <!--ev :1839-1844--> but all five `InsertCursor` hits target annual/centre/envelope; `m_dry` is discarded <!--ev :1986/:1992-->. *Fix:* wire monthly + dry writes through (fix beats rename — see §6.4 research: rename hides the dry-reach value that `detect_dry_reaches` already computes).
- **DEM options exist in code but not in the toolbox (High).** The signature <!--ev :1737-1739--> takes `dem_path/use_dem_barrier/barrier_relief_m`, but `.pyt`<!--ev :1169-1184--> has zero DEM hits, so cloud DEM fetch <!--ev :1799-1818--> runs with no opt-out. *Fix:* expose the trio in the toolbox (file/boolean/double) and validate GDAL/pyproj presence instead of silently falling back.
- **CRS is assumed, never checked (High).** `sr=Describe` is reused <!--ev :1765-1766-->, `×1000`/`÷1000` assume metres, and there are zero `Projected|Geographic` hits — compare Tool 1’s guard <!--ev :733-->. A degree-based guide becomes a planet-scale buffer. *Fix:* mirror Tool 1’s PCS guard + `import pyproj` + `proj_id` fallback.
- **The XML advertises a downloader the engine never calls (High).** XML <!--ev :18--> (plus `.pyt`<!--ev :983-->) promises M2M/CDSE, but the engine has zero downloader hits — downloading lives only in `satellite_downloader`<!--ev :214/343/707--> plus `extract_ganga`<!--ev :31-->. Users stage folders by hand with no documented contract. *Fix:* document the 5-step handoff (downloader → folder → extractor → Tool 1) and the `YYYY/MM/*.tif` tree plus single-raster alternative.
- **Medium items:** `water_offset` is opaque (XML ±0.2 unenforced; Otsu bounds, hysteresis, and green floor hidden); hectares-to-m² (`2 ha=20000`<!--ev at :1909-->) is dwarfed by 50/100 ha braid/island internals <!--ev :471/:561/:527-->; `buffer 10 km` disagrees with 2–6.5 km internals; `cores −1` is XML-only; `trim 1 km` is Required with a hidden 10% fallback; the imagery tree is ambiguous<!--ev YYYY/MM walked :1856-1877--> (`YYYY/MM` layout assumed, sensor-subfolder level mythical, band order assumed); README/tree omit the extractor and Tool 1 params are stale; `out_gdb` fallback+append<!--ev :1753-1763 + :1633-1651--> without dedupe duplicates years on rerun; example credentials use a non-example domain <!--ev :9-->; progress shows no %, ETA, Otsu, or cloud fraction.
- **Low items:** unjustified 2020–2023 defaults, no era/month picker, unstated OR=bankfull equation, unvalidated `GPString` outputs plus undisclosed side outputs, unactionable error text.

Full 14-parameter reference: see [Appendix B](#appendix-b--param-reference-current-behavior). The research winner for reruns is **upsert, not append**: `DeleteFeatures WHERE Year=…` (or `UpdateCursor` if present, else `Insert`) inside a per-year edit session, logged as replaced-vs-inserted — crash-safe and DSAS-join-safe.

---

### 6.5 Robustness & tests (Track E — all CONFIRMED)

- **Guide fragility.** Multipart guides become chords, reversed guides swap left and right banks, self-intersecting guides fold stationing, Z/M values are dropped silently, a geographic (degrees) guide becomes a planet-scale buffer, antimeridian guides spawn 360° tiles, >2000 km guides OOM, <5 km reaches lose 40% to trim via the hidden 10% rule, braided reaches solidify, ephemeral reaches become perennial (25 km ribbon + OR), and tidal/stage, dam, and urban cases have no handling (<20 m urban channels are Tier-1-killed).
- **Data fragility.** Zero scenes are silent (<!--ev :751-787--> no else); “least-cloudy” is really oldest-first (`ASC`<!--ev :274-->, `$top5`<!--ev :406/436--> → `[0]`<!--ev :753/776-->); partial coverage is bridged with INFO only; corrupt rasters become `None` <!--ev :218-226--> and then synthetic output instead of an error; mixed grids resolve on `mask[0]` <!--ev :348-360-->; missing SCL degrades to green-only <!--ev :247-248-->; bad credentials warn and continue with empty lists <!--ev :227/374-->; only 401 on the Process path is handled <!--ev :574-577-->; resume (`.part`) covers one path <!--ev :155-211-->; `size>1000` resurrects truncated downloads; bad layouts end in `IndexError`<!--ev :2006--> or empty “COMPLETE”.
- **Temporal fragility.** Single-year runs work but counts diverge by branch; zero-month runs crash; one-month snapshots are labelled annual; sensor changes are unharmonised; dams and avulsions are OR-healed; large chars flip outcome by code path (Diff2<!--ev at :444-449--> audits only 100 m²–1 km²).
- **Silence inventory (§5 V1-7 +).** Otsu 0.00, 2-D passthrough, no-SCL, label failure, the `Polygon()/guide/(boundary,boundary)` chain <!--ev :583/:766/:862/:901/:952-->, canyon `60/−40` <!--ev :800-->, path-except→None→guide <!--ev :898-899-->, STRtree failure <!--ev :1122-->, crossing fallback <!--ev :1220-->, loop `buffer(10)` <!--ev :1411-->, DEM-failure unconstrained <!--ev :1821-->, Tier-2-empty→largest pond <!--ev :1916-1917-->, talweg NaN→0 <!--ev Topo:136-->, partial DEM subset <!--ev DEM:207-261-->, first-result wins, `Months_Count` substitution, `%5` width. Only per-file, GDB, crossing, DEM, credential, and HTTP-retry events emit WARNINGs.
- **Test gaps.** Eleven synthetic-array tests never touch collapse, shadow, SAR, DEM, gorge, closing, confluence, hairpin, crossing, empty-union, CRS, or the real compute→mosaic→vectorize chain; the end-to-end test stages empty dirs and asserts fabrication; downloader mocks test filter-copying, not targeting (`_SR_B5`<!--ev :305--> extra), ordering, auth, loops, leap years, `start>end`, or real HTTP; `test_all_scenarios` is unrelated; there is no IoU/regression GDB; `export_intermediate` is Ganga-hardcoded, unwired, and diverges in constants from production.

---

## 7. Edge-case catalog

> This is the checklist that must pass before the tool may be called “easy bankfull”. Each item is a full scenario, not a keyword. The Phase column points to the fix.

| # | Scenario (what you do) | What goes wrong today | Fix (phase) |
|---|---|---|---|
| 1 | Monsoon clouds persist June–September | Optical gaps; fake SAR claim; OR freezes leaks | Monsoon toggle + gap-only VV fusion (no-overwrite, era-native snap) + vote + WARNING/`Is_Estimated` where filled (0–2) |
| 2 | Dry reach with isolated pools | OR + 25 km bridge + 800 m close invent continuity | Vote + capped flagged bridging (0–1) |
| 3 | Turbid/shallow water below seed | Missed, then bridged synthetically | Multi-index + tighter hysteresis (1–2) |
| 4 | Snow, shadow, urban, algae in the −0.08 band | False water kept | AWEI/NDVI/SWIR vote + agreement cloud rule (1–2) |
| 5 | Dam release or flash flood in one month | Single-month inflation becomes annual | Persistence vote + separate flood product (1) |
| 6 | Mixed 10/30 m inputs | Grid follows first file (order-dependent) | Era-native target grid (30 m pre-July-2015, 10 m post) + snap contract, no upscale (1–2) |
| 7 | Full-water or all-land tile | Otsu collapses to silent 0.00 | `(thresh,conf,unimodal)` + fallback (1) |
| 8 | Auto-Detect selected | Nothing downloads; 30 m cells erase river | Resolver or remove option (1) |
| 9 | Cutoffs outside the 6–16 km auto buffer | Auto tiling ignores `buffer_km`, never called | Honour `buffer_km` / wire tiling (1) |
| 10 | Headwater under 40 m wide | Erased by Tier 1, or fabricated by synthetic branch | Physical kernel + honesty gate (0–2) |
| 11 | 4 km braidplain vs 2 km Tier-2 span | Clipped to half its width | Adaptive span/closing (2) |
| 12 | Barrage pond beside dry sand | Same output for opposite realities | Flagged bridging + Dry_Segments (0–1) |
| 13 | 900 m meander neck | Cut at three stages (bridge/close/hairpin) | Adaptive radii + area-delta log (2) |
| 14 | 0.8 km² vegetated char | Filled as “sandbar” | Vegetated-char rule (2, needs §9.9) |
| 15 | Guide 2 km off the thread | Wrong span/gaps/orientation | Preflight + coverage check (2) |
| 16 | Guide in degrees (GCS) | Planet-scale buffer | PCS guard (1) |
| 17 | Reach under 2.5 km | 1 km trim + 10% fallback eats it | Document + co-register trim (1–2) |
| 18 | Corner-touching polygons | Welded by `buffer(10)` fallback | `covers` + junction-angle test (2) |
| 19 | 60 m gorge with 800 m closing | Walls welded, necks cut | Per-reach 60 m + barrier (2) |
| 20 | Reversed / multipart / Z-M / antimeridian guide | Swapped banks / truncated / dropped / 360 tiles | Preflight + ordered stitch (1–2) |
| 21 | Corrupt / partial / missing-band raster | `None` → synthetic, not error | Fail loud + 2-D guard (0) |
| 22 | One-month “annual” | Snapshot labelled year | `N_valid>=3` gate (0–1) |
| 23 | Avulsion or dam between years | OR heals the topology break | Vote + break detection (1) |
| 24 | Rerun over cached masks | Stale masks reused by size check | Hash-keyed cache (1) |
| 25 | Reach over 2000 km | OOM (full raster + unchunked Voronoi) | Windowed I/O + chunked Voronoi (3) |
| 26 | Tiny-reach trim | 40% deleted | Trim rule + validation (1) |
| 27 | Anastomosing (multi-thread) reach | Collapsed to one thread | Largest-wins removal + braid-aware split (2) |
| 28 | Tidal / dammed / urban reach | No rule; urban <20 m killed | Scope-or-exclude decision (§9.9) + warning (2) |

---

## 8. Cross-linkage & cohesion

> Read this before fixing anything. Each row is a place where two parts of the code disagree, so fixing one side in isolation reintroduces the conflict through the other side.

### 8.1 Width / parameter cohesion — all disagree

| Constant | Values in code | Recommended canonical (why) |
|---|---|---|
| User corridor | `buffer_km 10.0` (.pyt) vs test/Ganga `5.0` | Keep the parameter; derive everything else from it |
| Worker/DEM/satellite bbox | `buffer*1000`<!--ev :1698/1798-->, `Buffer KM + projectAs`<!--ev :111-125--> ✅ | Keep — the one agreeing family |
| Tile auto | `6–16km` formula <!--ev :644-645-->, ignores `buffer_km`, never called from pipeline | Honour `buffer_km` or an explicit auto mode; wire tiling into the pipeline |
| DEM preselect | `0.05°`<!--ev :130-142--> fixed | Derive from `buffer_km` so narrow and wide reaches preselect correctly |
| Tier2 span | `4000` envelope | Keep; document that it is 2.5× narrower than a 10 km input corridor |
| Closing clip | `6500 radius` (=13 km wide, misnamed “width”) <!--ev :749/785--> | Rename to `clip_radius_m` to stop metre/diameter confusion |
| Split / transverse / intermediate search | `6000`<!--ev :933--> vs `8000`<!--ev :1071--> (production bypasses the wrapper<!--ev at :1925-->) vs `15000`<!--ev :export:731--> | Unify on one value; make the intermediate script call the orchestrator |
| Barrier/fallback widths | `3000`<!--ev :Topo:344-->, `60/-40`<!--ev :801-->, `80`<!--ev :828-->, `<1500`<!--ev :817--> | Unify into the 4000 family or document each exception |
| Synthetic width | `120–180m`<!--ev :2016--> | Delete via the honesty gate (P0-1) |
| Laterals | `500`<!--ev :470/1547--> vs probe `350`<!--ev :Topo:153--> vs braid `2000`<!--ev :563--> vs closing `3250` | Single lateral model `active_half_width(s)` deriving Tier2/braid/closing/dry |
| Trim | `1000` + 10% guard | Keep + document + co-register |
| Closing radius | `800` fixed, but `recommended 800/200/60` never passed | Wire per-reach recommendation into `close_*` |
| Sensor→cell→kernel→DP→uncy | <!--ev :1846/:1507/:1503/:1677--> inherits the Auto-Detect error | Resolver before cell size; `DSAS_uncy` from data, not name string |

Plus the CRS break: no PCS guard plus the missing `import pyproj` means a `NameError`<!--ev at :1796--> on the TOPO path — the satellite-bbox branch is the only CRS-safe branch today.

### 8.2 Flow breaks (months → Tool 1)

Directories are counted as months but files make masks; three combiners disagree (hysteresis grows, MAXIMUM mosaics, OR unions); the Tier stack differs by branch (real vs synthetic); the centreline is circular on synthetic input (guide derives guide); smoothing receives `guide_line` on the real path <!--ev :1930--> but not on the synthetic path <!--ev :2040-->, so confluence handling switches on/off by branch; trim diverges the moment a user changes it; dual dates (`10-15` vs `12-31`) distort every EPR/LRR time denominator downstream.

### 8.3 Naming / duplication → canonical

| Pair | A | B | Canonical (why) |
|---|---|---|---|
| Regime | `Alluvial_Plain` (fallback) | `Unconfined_Alluvial_Plain` (classifier) | 3-class Topo names; rename the fallback so the bypass actually triggers |
| Tier2 ratio | `0.10`<!--ev :1915--> | `0.25`<!--ev :468/2019--> | `0.10` or a parameter (0.25 drops braids) |
| Kernel | `20/cell`<!--ev :1910--> | `30/cell`<!--ev :2012--> | `max(1,20/cell)` + expose `ditch_width_m` (physical, not pixel) |
| Bridge width | `60`<!--ev :1919--> | `70`<!--ev :556--> + tests/intermediate | `70.0` (matches default + tests) |
| Date | `10-15`<!--ev :1937--> | `12-31`<!--ev :2048--> | `10-15` + provenance (post-monsoon bankfull proxy) |
| Months | directory count | file count / `12` sentinel | Contributing-mask count (only honest provenance) |
| Area | ha in UI | m² + intermediate 1 ha vs 2 ha | m² at call sites, document ha→m² |
| Sensor | `Auto-Detect` (.pyt) | `All` (downloader) + substring (extractor) | `Auto-Detect≡All` + real resolver |
| Combine | MAXIMUM | OR | Document that MAXIMUM≡OR on binary inputs |

Full D1–D11: two kernels, two ratios, two dates, two synthetics (zeros+OR vs `guide.buffer%5`), ZIP vs tiles, VRT vs Warp (unify CRS contract + key), barrier-chunk vs Voronoi-unchunked (chunk both at 50 km), intermediate vs orchestrator (thin logger over orchestrator), OR-vs-MAXIMUM wording, green-vs-helper (hysteresis canonical), dirs-vs-files.

### 8.4 Downstream contract (Tool0 → Tool1)

✅ `DSAS_date/Date/Year` are present<!--ev auto-pick :1293, defaults :1911/:2018-->; `MM/DD/YYYY`<!--ev :1671-1674--> parses <!--ev :59-65-->; PCS-inherited outputs feed Tool 1 **if and only if the guide was projected**. ⚠️ Mixed-branch dates distort rates; synthetic years defeat the all-dates coverage check <!--ev :806-831-->; `DSAS_uncy 10/30` is unused by Tool 1 (external-DSAS gap); Centerlines/Envelopes/Monthly are ignored — which is fine.

---

## 9. Unanswered questions / decision log

Owners must decide (blocking in parentheses). Suggested defaults follow each question; do not code until 1–3 are signed.

1. **Bankfull definition** (blocks P0-2, Tier3/closing, tests): channel-filling envelope / active wet / max inundation? Recurrence? Monsoon in or out? *Suggested: occurrence-vote bankfull (≥30% / ≥2–3 months, monsoon-excluded) + separate max-inundation QA raster.*
2. **Provenance — DECIDED 2026-09-15 (blocks P0-5, schema):** graduated honesty, not pure fail-loud. `ERROR + Dry_Segments + zero bank rows` only when `N_valid < min_valid (3)` with no fillable observation; otherwise `WARNING + Is_Estimated=1` on gap-filled/low-count segments. Bank schema gains `Is_Estimated, Fill_Frac, N_Optical, N_SAR, Cloud_Frac, Sensor_Mix, Primary_Tile, All_Tiles, DSAS_uncy(data-derived)`. Banks split into ~1 km station segments, each attributed by spatial join of its buffer against tile-footprint stack + per-pixel count/sensor rasters. `Primary_Tile` = subsuming/topmost water-wins tile shown on the line; `All_Tiles` = semicolon list of every tile covering that segment; full audit via preserved `Footprints` FC + count/sensor rasters in GDB. Reporting only the subsuming tile on the bankline is acceptable **iff** footprints + count rasters ship alongside. Connectors keep `Is_Synthetic/Connector_Len/Water_Frac`; fraction-gated `PROVISIONAL` status when estimated length fraction exceeds threshold (define in Phase 0, e.g. >20%).
3. **Units/scaling** (blocks A6): reflectance vs DN per ingest (Process FLOAT32 vs M2M integers vs user GeoTIFF) for `0.03/0.15`? *Suggested: per-path scale factors + SWIR companion.*
4. **Landsat/SAR intent — DECIDED 2026-09-15 (blocks A2/A7):** fix Landsat QA now; optical + monsoon toggle now, gap-only S1 VV later, scrub false SAR claims now. S1 VV rule = dual-pol `VV −16…−18 dB` tuned + Lee speckle + terrain correction + VH veto + HAND mask, fused gap-only with no-overwrite (§6.1-A7). Pre-Apr 2014: Landsat-only default (TM/ETM+/OLI); ALOS PALSAR RTC only for named critical gap years; Envisat/ERS noted but not wired; commercial SAR out of scope.
5. **Auto-Detect** (blocks A9): inspect metadata or remove from `.pyt`<!--ev :1036-->? *Suggested: real resolver or removal — no dead option.*
6. **Grid — DECIDED 2026-09-15 (blocks A9-10, §8):** era-native target (30 m pre-~July 2015, 10 m post), bilinear reflectance / nearest QA-SCL-SAR-mask, `snapRaster` = native optical mosaic, `DSAS_uncy` from contributing resolution. No Landsat→10 m upscaling by default; no S2 PAN-sharpen (no pan band — only 20 m → native harmonisation); optional 15 m Landsat-pan only as flagged experiment.
7. **Thresholds** (blocks B): `xi/eta 0.18`, `mouth 2500`, `neck 250`, `closing 800`, `bridge 60/25km`, `island 1km²`, `relief 30/50`, `span 0.10/0.25` — calibrated where? ROC vs hand-digitized? *Suggested: freeze + document + ROC on hand truth before any retune.*
8. **Regime** (blocks B/D): global vs per-50km (`detect_longitudinal` wired)? Reach length? Misclassification cost? *Suggested: per-50 km wired, cliff-preserving on misclassification.*
9. **Islands/tributaries/tidal/dam/urban** (blocks B): vegetated-char rule? Gandak guard? Tidal/dam/urban in scope or excluded with warning? *Suggested: explicit scope table + warnings.*
10. **Acceptance** (blocks §11): IoU/Dice vs manual, metre tolerance, omission/commission by regime? Dating rule? Rerun append vs upsert? Minimum preconditions? *Suggested: IoU target per regime + `YYYY-10-15` + upsert + `N_valid>=3` (optical + SAR-filled counted separately, `Pct_SAR` reported).*
11. **Efficiency (standing constraint, decided 2026-09-15):** era-gate all queries, gap-only SAR, footprint-intersected downloads, tiled selective bands, month short-circuit once `N_valid` met. No bulk pre-download of full years/tiles “just in case”.

---

## 10. Improvement plan (phased, dependency-ordered)

> Order rationale: honesty (0) → combination (1) → geometry (2) → values (3) → CRS/imports (4) → provenance (5) → speed (6) → proof (7). Reordering reintroduces §8 conflicts. Each task states *what to do*, *why this approach beats the alternatives*, and *how to accept it*.

### Phase 0 — Honesty gate (1–2 days, blocks everything)

- [ ] **Gate synthetic fabrication (graduated honesty, decided 2026-09-15).** Delete the `guide.buffer(120+(year%5)*15)` path. Replace with: (a) `N_valid==0 and no fillable SAR` → log ERROR + write `Dry_Segments` + `continue` (zero Annual bank rows, non-zero exit, folder-tree dump); (b) partially fillable / low-count but `N_valid>=min_valid` after SAR gap-fill → log WARNING + export banks with `Is_Estimated=1`, `Fill_Frac`, `N_Optical/N_SAR`, `Primary_Tile/All_Tiles` per ~1 km station segment (see §9.2). Never synthesise geometry. Fail loudly on `valid_months==[] + not arcpy.Exists(imagery)` instead of `IndexError`<!--ev :2006-->. *Why this way:* pure fail-loud loses partially observed years users can still use with a flag; pure flagging without the ERROR path fabricates migration timing (Appendix C3). Graduated honesty keeps DSAS honest both ways.
  - *Accept:* empty imagery → ERROR + tree dump, 0 Annual rows, non-zero exit; dry year → Dry rows, no LB/RB; SAR-filled year → WARNING + `Is_Estimated=1` segments + `Pct_SAR` in log.
- [ ] **Fix `Months_Count` and dates.** Count contributing masks (post-hysteresis masks with water pixels > 0), not directories; store `N_Optical` and `N_SAR` separately plus `Pct_SAR`. Unify `Date`/`DSAS_date` to `YYYY-10-15`. *Why:* dir counts and the `12` sentinel lie about confidence and shift rate denominators by ~2.5 months.
  - *Accept:* existing test updated to stage 2 tiny real GeoTIFFs (wet + dry) and assert counts/dates.
- [ ] **Add the 2-D guard (with SAR-path exception).** Single-band input → ERROR (not a mask), **unless** `allow_single_band` SAR path is set with VV/VH metadata present, in which case route to the SAR water-mask function (§6.1-A7), never the optical MNDWI path. *Why:* the passthrough currently mosaics SAR bytes as water; a blanket guard without the exception would block the future gap-fill.
  - *Accept:* S1 GRD no longer mosaicked as water via optical path; SAR-path unit test routes correctly.

### Phase 1 — Correctness quick wins (1–2 weeks)

- [ ] **Persistence composite with gap-only SAR fusion.** `min_months>=2–3` vote (`max(2,ceil(0.30·N_valid))`) + per-pixel count rasters (`count_optical`, `count_sar`, `sensor_mix`); monsoon toggle (exclude 06–09 or SAR-only for bankfull; separate max-inundation product). SAR fuses only where `valid_opt==0` with no-overwrite rule + era-native snap (NEAREST, `snapRaster` = native optical mosaic); native = 30 m pre-~July 2015, 10 m post (§6.1-A7). Scrub false SAR claims from UI/XML/docs until VV path lands. *Why vote beats OR/median:* OR is max-inundation by definition; median-of-masks collapses on gappy years; vote matches bankfull occurrence science and rejects single-month faults (validated Appendix C).
- [ ] **Landsat + Otsu + hysteresis.** Correct QA bits + dedicated branch + call helpers + mask SCL 7/11 + consume `dataMask`; Otsu returns `(thresh, conf, unimodal)` + adjacent/global fallback + per-tile log; expose clamp bounds (not just `water_offset`); `cand=max(-0.03,otsu-0.05)` + SWIR/NDVI gate + min seed area. *Why:* each sub-fix won its alternative comparison in §6.1 (dedicated branch beats constant patch; confidence+fallback beats fixed/local Otsu; gated tightening beats size-only filtering).
- [ ] **Cloud de-circularisation.** Agreement rule to override classes 3/8/9 (two independent signals, never MNDWI alone); cirrus masked in monsoon; shadow projection + 1 px dilation. *Why agreement beats blind trust or blind override:* it recovers turbid water without re-admitting real cloud.
- [ ] **Cache honesty.** Key on (content-hash + mtime + params + code version); propagate `force_recompute`; fix VRT (tile-hash key) + mosaic (CRS+res key) + DEM LRU; `_clean.tif` `finally`-cleanup; sampled Otsu (no `flatten`). *Why content keys beat size checks:* size-based reuse resurrects truncations by construction.
- [ ] **Parameter unification (no exposure yet).** Tier2 `0.10`, kernel `max(1,20/cell)`, bridge `70`, Date `10-15`, regime `Unconfined_*`, m² call-sites. Wire `recommended_closing` into `close_*`. *Why unify before exposing:* exposing two disagreeing values bakes the conflict into the UI contract.
- [ ] **CRS pre-flight + imports.** Reject/warn geographic CRS (mirror Tool 1 <!--ev :733-->), top-level `import pyproj`, `proj_id` fallback. *Why fail-fast beats documentation:* degree-input planet buffers are silent today.
  - *Accept per item:* unit test + before/after log diff on a Ganga subset.

### Phase 2 — Science + grid (2–4 weeks, needs §9.1–6)

- [ ] **Multi-index vote.** Ingest NIR/SWIR2 (Process evalscript + M2M `SR_B4/B5/B7`); `water=(MNDWI>otsu OR AWEIsh>0) AND NDVI<0.1 AND SWIR<cap` + snow guard; harmonise DN/reflectance per path. *Why vote beats single-index:* orthogonal failures (shadow vs turbidity vs vegetation) cancel; literature + GSW practice agree.
- [ ] **Era-native grid contract (decided 2026-09-15).** Target grid per year (30 m Landsat-native pre-~July 2015, 10 m S2-native post), never `cellsize=first`; resampling bilinear reflectance / nearest QA-SCL-SAR-mask with `snapRaster` = native optical mosaic; 20 m B11/SCL → native harmonisation only (no S2 PAN-sharpen — no pan band; no Landsat→10 m upscale by default; optional 15 m pan only as flagged experiment); per-pixel `N_optical/N_SAR/res` provenance, `DSAS_uncy` from contributing resolution (not name string); implement or remove Auto-Detect; consensus over tile overlap (not MAXIMUM); global Otsu prior ±δ. *Why contract beats conventions:* order-dependent grids and water-wins overlaps are non-reproducible by definition.
- [ ] **SAR path (gap-only VV, staged).** Step 1 (now): monsoon toggle + scrub SAR/monsoon-gap claims from code/XML/docs + 2-D-guard SAR exception + era/efficiency gates (never query S2 `<2015-06`, S1 `<2014-10`; S1 only for optical-missing/cloudy months). Step 2 (3–6 wks + ROC truth): real VV path — calibration/RTC + Lee speckle + terrain correction + `VV −16…−18 dB` tuned + VH veto + HAND mask, fused gap-only per §6.1-A7. Pre-2014: Landsat-only default; ALOS PALSAR RTC only for named gap years. *Why staged:* VV needs truth data; shipping the claim now is worse than shipping the gap honestly (with `Is_Estimated`).
- [ ] **Segment provenance + union transparency (decided 2026-09-15).** Split Annual banks into ~1 km station segments; per-segment spatial join against tile-footprint stack + count/sensor rasters → `Primary_Tile` (subsuming/topmost contributor shown on line) + `All_Tiles` (full semicolon list) + `N_Optical/N_SAR/Cloud_Frac/Sensor_Mix/Is_Estimated/Fill_Frac`; ship `Footprints` FC + count/sensor rasters in GDB alongside banks; connector flags `Is_Synthetic/Connector_Len/Water_Frac` threaded `bridge → close → export → GDB`; fraction-gated `PROVISIONAL` status. *Why this shape:* union necessarily subsumes contributors — subsuming-tile-on-line plus full-list-plus-rasters is the only design that stays readable and auditable.
- [ ] **Geometry adaptivity.** Wire `detect_longitudinal_regimes` → per-reach closing/smoothing/pruning; scale-aware Tier 1 (preserve `0.5×width` or oriented opening + erased-fraction log); single `active_half_width(s)` deriving Tier2/braid/closing/dry; volume-preserving smoothing + area-delta; harden `split` (assert simple, `intersects` not just `crosses`, iterate prune→smooth→check); curvature-adaptive + `covers` + chunked Voronoi with fallback-rate log; junction-angle tributary test (not radial clip). *Why adaptive beats fixed:* one radius cannot serve headwaters, braids, and gorges (§6.2 B1–B5 comparisons).
- [ ] **Guide preflight.** PCS/share, single-part picker, direction (DEM-downhill), vertex density, coverage vs AOI; ordered multipart stitch + gap records. *Why preflight beats docs:* kilometre-scale stationing errors are silent today.

### Phase 3 — Performance & adaptivity (2–4 weeks, after semantics frozen)

- [ ] Windowed rasterio I/O (<300 MB peak), tile-parallel ArcPy-free workers honouring `n_jobs` (+ `parallelProcessingFactor` for Tool 0), streaming OR via memmap + year checkpoints, per-tile vectorise+dissolve, vectorised pruners (`query_bulk`, guide-KDTree, conditional barrier intersect), DEM hygiene, `run_manifest.json` resume. *Why this architecture:* STA forbids concurrent GDB writes (years serial); GIL forbids threaded numpy speedups (processes); unbounded RAM forbids full rasters (tiles+memmap). Each constraint forces the corresponding choice.
- [ ] Resource-aware orchestrator: `psutil` probe → `tile_size/workers/chunk_rows` (e.g. 10/25/50 km), free-disk check, `MemoryError` graceful path, clear log line (not OOM).
- *Targets (200km×20km, 4yr, S2/10m, 16GB/8-core):* worker RSS <2 GB; fresh <2 h / resume <20 min; staging <8 GB; rerun cache-hit <5 min.

### Phase 4 — Proof (parallel with 1–3)

See [§11](#11-testing-plan) + [§12](#12-ux-parameters--docs-plan). No phase closes without its acceptance tests + docs.

---

## 11. Testing plan

### Regression (must pass to merge any phase)

- [ ] 2-tiny-GeoTIFF end-to-end (wet + dry year): asserts `Date==YYYY-10-15`, `Months_Count==nmasks`, `DSAS_date` parses, PCS, `is_simple`, `LB∩RB=∅`, dry year has 0 LB/RB + Dry rows (replaces current synthetic-asserting test). *This is the honesty-gate proof.* Extend to 3 asserts: SAR-filled year → `Is_Estimated=1` + `N_SAR>0` + WARNING (not ERROR); unfillable year → ERROR + Dry rows.
- [ ] Otsu-collapse (land-only → fallback + low confidence logged, not 0.00 asserted as water), SCL-shadow hysteresis, gorge-no-prune, closing-clip, confluence-prune, non-crossing, empty-union guard, GCS-guide rejection.
- [ ] SAR fusion: optical-valid pixels never overwritten by SAR (no-overwrite test on synthetic pair); SAR mask snapped (`snapRaster` = optical, NEAREST, pixel-aligned); era-native grid (30 m pre-July-2015 fixture, 10 m post); single-band optical input ERRORs, single-band SAR routes to VV path.
- [ ] Provenance: segmented banks carry `Primary_Tile/All_Tiles/N_Optical/N_SAR/Is_Estimated`; union-subsumed contributor still listed in `All_Tiles`; `Footprints` FC + count rasters present.
- [ ] Intermediate↔production parity (same constants produce same banks on subset). *Load-bearing: divergence today means audits do not reproduce production.*
- [ ] One real-raster IoU regression vs hand-digitised truth (define target in §9.10, e.g. IoU ≥ X on N reaches by regime — alluvial, braided, gorge separately).

### Coverage to add (from gaps)

SAR only if implemented (gap-only VV + no-overwrite + snap tests above); DEM barrier (gorge/alluvial/semi); hairpin/confluence sweeps; `compute/mosaic/vectorize` (arcpy-gated); downloader ordering/auth/loop/leap/`start>end`/real-HTTP (recorded) + era-gate (no S2 query `<2015-06`, no S1 `<2014-10`) + gap-only-SAR (S1 queried only for optical-missing/cloudy months); multipart/reversed/self-intersecting/Z-M/tiny/long/antimeridian guides; mixed-CRS/res rasters (era-native snap); corrupt/partial/missing-band; dam/avulsion topology-break.

---

## 12. UX, parameters & docs plan

### Immediate (docs + validation, no algorithm change)

- [ ] UserGuide Part 5.0 (Tool 0) + Part 10 schema rows (`Year/Date/Months_Count(N_Optical/N_SAR/Pct_SAR)/Sensor(Sensor_Mix)/Length_km/DSAS_date/DSAS_uncy(data-derived)`, `Is_Estimated/Fill_Frac/Cloud_Frac/Primary_Tile/All_Tiles`, Centerlines/Envelopes/Masks, Monthly/Dry/Footprints, count/sensor rasters); state bankfull=annual-OR (until Phase 1 changes it to occurrence vote with gap-only SAR fusion); era-native grid note (30 m pre-July-2015, 10 m post; no PAN-sharpen/upscale by default); `YYYY/MM/*.tif` tree + single-raster alt; downloader→folder→extractor→Tool 1 handoff (5 steps); link `api_credentials.json`.
- [ ] `updateMessages` fail-fast: guide exists/single/PCS, imagery exists + `*.tif` found, sensor-era (`S2≥2015-06/L8≥2013/S1≥2014-04`, `end≤current`; pre-2014 warns Landsat-only, no SAR), `buffer/trim>0`, `trim*2<length`, `offset ±0.2`, `min_area>0`, `cores -1..cpu`, GDB writable (+ disk/credential hints). Graduated run messages: ERROR only when `N_valid<3` unfillable; WARNING + `Is_Estimated` when SAR-filled/low-count. Re-check in `execute` (Pro can bypass the GUI).
- [ ] Relabel in `.pyt` + XML sync (units/ranges/effects; `-1=all` in dialog); fix `save_monthly` (implement monthly+dry writes — fix beats rename because the dry value already exists in code); sample imagery tree stub; fix stale sample README + synthetic test messaging; scrub example email (`you@example.com`); `SetProgressor` + Otsu/cloud/kept-dropped/ETA echo.
- [ ] Idempotent outputs: upsert (delete existing Year rows / update-else-insert) instead of append; validate GDB names; document side outputs.

### Advanced (small code + design)

- [ ] Expose DEM trio (`use_barrier/dem_path/relief_m=30`) — already in signature, just hidden.
- [ ] Collapsed Advanced category: Otsu min/max, hysteresis on/off, `closing_radius/bridge_width/max_island_ha/reach_span_m`, hairpin/confluence toggles, cloud-%, month include/exclude (monsoon), CRS auto-project. Pass-throughs first.
- [ ] Sensor: true Auto-Detect (band/res/metadata resolver) or drop; S1 branch (not MNDWI); era-guard years.

---

## 13. Performance, memory, storage & machine-adaptivity plan

Quick wins (≤1d): route pipeline through tiled Process API (kill full ZIPs, ~85% saving); era-gate + gap-only SAR + footprint-intersect + month short-circuit (never bulk-download full years/tiles “just in case”); 2500 px clamp WARNING + force-tiling; sampled Otsu; DEM key fixes; `finally` cleanup + `where=gridcode=1` cursor + generator; hoist STRtree/simplify; declare hidden deps (`joblib networkx pyproj GDAL requests geopandas`).

Medium (1–2w): windowed I/O; tile-parallel (years serial for GDB/STA, tiles parallel ArcPy-free); sparse streaming union + checkpoints; per-tile vectorise+dissolve; bounded pruners; DEM LRU.

Architectural: COG/VRT+Dask `map_overlap`; distance-transform skeleton vs chunked Voronoi (chunked Voronoi wins on accuracy — see §6.2 B2); resource-aware orchestrator + manifest resume. See targets in §10 Phase 3.

---

## 14. Risks & assumptions

- Thresholds (`xi/eta`, mouth/neck, closing, bridge, island, relief, span) are uncalibrated — any retune without IoU truth risks trading one regime’s accuracy for another’s. Freeze + document + ROC first.
- Monsoon bankfull is inherently ambiguous — the persistence rule + separate flood product is safer than any single composite. Gap-only SAR inherits C-band limits (wind-roughening false water, VV thresholds need per-scene ROC, pre-2014 thresholds do not transfer to L-band).
- Era-native grids mean pre/post-July-2015 banklines have different `DSAS_uncy` — Tool 1 rate comparisons across the era boundary must weight by `DSAS_uncy`, never treat 30 m and 10 m years as equal precision.
- ArcPy STA forbids true multiprocess GDB writes — years stay serial; parallelism lives inside tiling/raster (ArcPy-free workers).
- Fresh-env installs fail on undeclared deps — env files must be fixed before perf work is deployable.
- `export_intermediate_layers.py` divergence means audits don’t reproduce production — the parity test is load-bearing.

---

## Appendix A — Key file:line index

> Function order reads as prose; exact lines live in hidden source comments for implementing agents.

- Orchestrator (`scripts/RiverBodyExtractor.py`)<!--ev :1722-1740 sig-->: entry signature; guide read<!--ev :1765-1783-->; DEM/barrier<!--ev :1791-1820-->; cell rule<!--ev :1846-->; year loop<!--ev :1850-->; imagery discovery<!--ev :1856-1877-->; masks+mosaic<!--ev :1884-1903-->; vector-to-trim chain<!--ev :1907-1928-->; export<!--ev :1937-1957-->; synthetic path<!--ev :1960-2070--> (buffer<!--ev :2016-->, date<!--ev :2048-->); outputs<!--ev :2072-2086-->. (Line numbers drift ±~100 after inserts; content matches quoted evidence.)
- Water: helpers (dead)<!--ev :88/:102-->; MNDWI<!--ev :121-->; Otsu<!--ev :135-->; mask builder<!--ev :189--> (2-D passthrough<!--ev :214-->, Otsu+offset<!--ev :232-->, green floor<!--ev :235-->, SCL<!--ev :242-245-->, hysteresis<!--ev :251-263-->); annual OR<!--ev :285-->; mosaic<!--ev :313-->; vectorize<!--ev :379-->.
- Cleaning/geometry: T1<!--ev :299-->, T2<!--ev :464-->, T3<!--ev :525-->, bridge<!--ev :553-->, T4 dead<!--ev :705-->, T5<!--ev :723-->, close<!--ev :745-->, centerline<!--ev :853-->, split<!--ev :930-->, transverse wrapper<!--ev :1067-->, hairpin<!--ev :1092-->, non-crossing<!--ev :1190-->, confluence<!--ev :1224-->, smooth<!--ev :1445-->, dry<!--ev :1540-->, export<!--ev :1633/:1654-->.
- Downloader (`scripts/satellite_downloader.py`): creds<!--ev :53-->, bbox<!--ev :94-->, session/backoff<!--ev :136/:155-->, clients<!--ev :214/:343-->, M2M bands<!--ev :291-->, S2/S1 search<!--ev :390/:421-->, S2 bands ZIP<!--ev :451-->, Process API<!--ev :487-->, tiling<!--ev :595-->, tiled fetch<!--ev :665-->, pipeline<!--ev :707-->.
- DEM/Topo (`DEMManager.py`<!--ev :41/:57/:113/:130/:158/:221/:239-->; `TopographicConstraint.py`<!--ev :55/:79/:148/:225/:245/:280/:313/:394-->).
- Toolbox (`RiverAnalysisTools.pyt`<!--ev Tool 0 :978-1185-->): params<!--ev :1008-1126-->, validation<!--ev :1137-1144-->, execute<!--ev :1146-1184-->; Tool 1 guard<!--ev :733-739-->.
- Tests: `test/test_end_to_end_extractor.py`<!--ev :55-106-->, `test/test_river_extractor_algorithms.py`, `test/test_satellite_downloader.py`.

---

## Appendix B — Param reference (current behavior)

| # | Param (`name` / UI) | What it actually does (verified) | What confuses users |
|---|---|---|---|
| 1 | `in_guide_polyline` | Reads the first feature into a LineString <!--ev :1769-1780-->; anchors buffers, span, centre, split, trim | No PCS/direction/multipart check; degrees break all metre math |
| 2 | `imagery_source` | `YYYY/MM` dirs→`valid_months`; recursive tif→masks→MAXIMUM; single raster→composite; else synthetic | Sensor-subfolder level mythical; empty dirs count; band order assumed |
| 3–4 | `start_year` 2020 / `end_year` 2023 | `range(start,end+1)`<!--ev :1850--> | Era-blind (S2 before 2015!); huge ranges with no cost warning; only `start<=end` checked |
| 5 | `sensor_type` (S2/Landsat/S1/Auto) | Only sets `cell_size=10 if Sentinel else 30`<!--ev :1846--> + `Sensor` label + `DSAS_uncy` | Auto dead; SAR processed as optical |
| 6 | `buffer_km` 10.0 | Raster window <!--ev :1698--> + DEM bbox | Huge at 10 m; disagrees with 2–6.5 km internals; no sizing rule |
| 7 | `trim_km` 1.0 Required | `*1000`<!--ev :1847--> → `tier5`<!--ev :723--> | Jargon (“end-cap”); hidden 10% fallback; 0 disallowed |
| 8 | `water_offset` 0.0 | `otsu+offset`<!--ev :232--> → shifts both hysteresis thresholds | Most opaque dial; XML ±0.2 unenforced; hides Otsu bounds/green floor |
| 9 | `min_area_ha` 2.0 | `*10000`<!--ev :1909--> sieve | Dwarfed by 50/100 ha braid/island internals |
| 10 | `out_gdb` Optional | Fallback chain + auto-create <!--ev :1753-1763--> | Append-duplicates on rerun; vague XML |
| 11–12 | `out_left/right_bank` names | Feature-class names <!--ev :1834--> | String not path; side outputs (centre/envelope/masks) hidden |
| 13 | `save_monthly` True | Creates 3 tables, never writes rows | Label promises what code discards |
| 14 | `parallel_cores` -1 | Threads over the zeros stub <!--ev :1966--> | `-1` documented XML-only; honoured once |

**Code-supported but unexposed:** `dem_path/use_dem_barrier/barrier_relief_m=30`; Otsu bounds/hysteresis/green floor; all Tier radii/spans/widths; hairpin/confluence/closing/split/smoothing/dry/centreline/cloud-%/month/bankfull selectors.

---

## Appendix C — Validation experiments (lightweight, no core changes)

> These ran as throwaway stdlib-only scripts (`py -3 -c`, no numpy/scipy, no edits to `scripts/`). They validate mechanisms, not final thresholds. Full threshold ROC still needs hand-digitised truth (see §9.10).

**C1. Otsu collapse is detectable via effectiveness.** Pure-Python Otsu on 8,000 land-only draws (μ=−0.20, σ=0.05) vs 8,000 bimodal draws (7,000 land + 1,000 water μ=0.25, σ=0.08): land-only threshold ≈ −0.20 with effectiveness ≈ 0.64; bimodal threshold ≈ −0.00 with effectiveness ≈ 0.88. *Finding:* the standard between-class-variance effectiveness metric separates collapse from confidence on the same code shape, so returning `(thresh, conf, unimodal)` + adjacent/global fallback is strictly more honest than the current silent `0.00` and more adaptive than a fixed threshold.

**C2. OR freezes single-month faults; a 30% vote rejects them.** With N=12 months, a one-month flood wetting 5,000 extra floodplain cells survives OR forever but vanishes under any `≥2–3 month` vote. A 50% rule (`≥6`) would additionally lose braids wet in only 4 months, while `max(2, ceil(0.30·N))` (=4 of 12, 2–3 in gappy years) tolerates 8–9 optical months and still rejects single floods/clouds. *Finding:* the persistence vote is the bankfull-correct target; OR should survive only as a separate `Annual_Max_Inundation` QA raster.

**C3. `year%5` synthesis masquerades as migration.** `half-width = 120+(year%5)*15` gives full widths 240/270/300/330/360/240 m for 2020–2025; 2024→2025 drops 120 m with zero river change. *Finding:* the synthetic path must be gated, not flagged — any preserved synthesis contaminates DSAS time series.

**C4. Memory is O(river) today, O(tile) after fix.** 200 km × 20 km at 10 m = 40M px: uint8 40 MB, float32/int32 160 MB each; holding 12 months plus `flatten`/`astype`/`label` temporaries peaks ~1.5 GB per call → swap/OOM on 8 GB laptops. A 2048×2048 tile is 4.2 MB uint8 / 16.8 MB float32 → under 128 MB peak per worker with temporaries. *Finding:* windowed I/O + memmap streaming union + per-tile vectorise bounds memory independent of reach length.

**C5. Chaikin×2 measurably shrinks bends.** On a right-angle test bend (0,0)→(100,0)→(100,100), one Chaikin iteration pulls the corner from x=100 to 75–100, the second to ~62–94 (stdlib reproduction). *Finding:* two iterations systematically erode meander amplitude and bias migration rates inward; single-iteration compensated or curvature-adaptive smoothing preserves bends while still removing raster stair.

---

*End of plan. Next action: sign §9 decisions 1–3 (2, 4, 6, 11 pre-decided 2026-09-15 — confirm or amend), then execute §10 Phase 0.*
