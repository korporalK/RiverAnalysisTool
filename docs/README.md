# RiverAnalysisTool Documentation Hub

**Purpose:** Entry point and reading guide for the RiverAnalysisTool codebase, validation records, architectural history, and user interfaces.  
**Audience:** Researchers preparing Article 1 and Article 2, engineers maintaining the extraction and forecasting engines, and practitioners running the tools in Python or ArcGIS Pro.

---

## How the Project Fits Together (3 Parts, 7 Tools, 2 Articles)

RiverAnalysisTool unifies three sequential capabilities across one **zero-ArcPy open-source Python library (`src/river_analysis/`, `river-analysis` CLI)** and one **ArcGIS Pro Python Toolbox ([`RiverAnalysisTools.pyt`](../RiverAnalysisTools.pyt))**:

1. **Part 1 — Automated River Bankline, Polygon & Centerline Extraction (Tool `1.1`) → *Article 1*:**  
   Starting from a user-supplied river guide polyline, target year(s), **Sentinel-2 (10 m)** and/or **Landsat (30 m)** imagery (via Cloud STAC, Direct CDSE/USGS M2M Download, or Local folder, with Copernicus GLO-30 DEM available as an optional valley-wall barrier off by default), and tunable hyperparameters, the 9-Step Polygon-First Engine outputs clean annual **River Polygons, Left Banks, Right Banks, and Centerlines** (`is_simple == True`, `0` cross-bank intersections).
2. **Part 2 — Historical Change & Morphometric Analysis (Tools `2.1`–`2.4`) → *Article 2, First Half*:**  
   Consumes Part 1's multi-year Left and Right banklines directly via an auto-sized right-bank envelope baseline and strictly non-crossing orthogonal transects (`Tool 2.1`), computes pairwise/custom period rates (`Tool 2.2`), derives 29 planform morphometrics (`Tool 2.3`), and classifies 14 fluvial regimes & 5-tier stability hazards (`Tool 2.4`) suitable for historical event validation on a long-span single river.
3. **Part 3 — Channel Migration Forecasting & Visual Insights (Tools `3.1`–`3.2`) → *Article 2, Second Half*:**  
   Predicts future banklines, centerlines, wetted polygons, $\Delta t^{0.22}$-scaled 95% confidence corridors, and 3-tier risk zones with coupled Centerline + Width ($C \pm W/2$) ML models (`Tool 3.1`) and compiles 5 native summary tables + 8 300-DPI diagnostic charts (`Tool 3.2`).

![3-Part / 7-Tool Architecture & 2-Article Map](./figures/doc_00_3part_2article_architecture.png)

```mermaid
flowchart LR
    subgraph P1["Part 1: Extraction  [Article 1]"]
        IN["User Guide Polyline + Years\nSentinel-2 &amp; Landsat (+ Opt. DEM)"]
        T11["Tool 1.1: Automated River Extractor\n(9-Step Polygon-First Engine)"]
        OUT1["Annual River Polygons,\nLeft Banks, Right Banks &amp; Centerlines"]
        IN --> T11 --> OUT1
    end

    subgraph P2["Part 2: Change &amp; Morphometrics  [Article 2A]"]
        T21["Tools 2.1-2.2: Non-Crossing Transects\n&amp; DSAS (NBM, EPR, LRR, WLR)"]
        T23["Tool 2.3: 29 Morphometrics (Rc/W, Lags)"]
        T24["Tool 2.4: 14 Regimes &amp; Hazards"]
        OUT1 --> T21 --> T23 --> T24
    end

    subgraph P3["Part 3: Forecasting &amp; Reporting  [Article 2B]"]
        T31["Tool 3.1: Coupled C+/-W/2 ML Forecaster\n(6+ Benchmarked Models &amp; Risk Zones)"]
        T32["Tool 3.2: 5 Summary Tables + 8 Charts"]
        T23 --> T31
        T24 --> T31 --> T32
    end
```

---

## Recommended Reading Order

| Order | Document | What You Will Learn | Primary Grounding |
| :-: | :--- | :--- | :--- |
| 1 | [`REPO_STRUCTURE_AND_DATA_LAYOUT.md`](./REPO_STRUCTURE_AND_DATA_LAYOUT.md) | Source modules (`src/river_analysis/`), 7-tool `.pyt` + 8 `.pyt.xml` files, archived `experiments/legacy/`, and gitignored data | Repository tree & `.gitignore` |
| 2 | [`PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md`](./PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md) | Complete algorithms, equations, active vs. dormant parameters, and empirical benchmarks across Parts 1–3 | `src/river_analysis/`, `scripts/`, `RiverAnalysisTools.pyt` |
| 3 | [`article/PAPER_1_BANKLINE_EXTRACTION.md`](./article/PAPER_1_BANKLINE_EXTRACTION.md) | **Article 1 Blueprint:** Step-by-step Part 1 algorithm justification, alternatives compared, hyperparameters & multi-continent rivers | Part 1 code & 4-river QA reports |
| 4 | [`article/PAPER_2_CHANGE_AND_FORECASTING.md`](./article/PAPER_2_CHANGE_AND_FORECASTING.md) | **Article 2 Blueprint:** Long-span single-river Part 2 analysis, historical event validation, causal ML benchmarks & Part 3 forecasting | Part 2–3 code & Ghaghra benchmarks |
| 5 | [`rivers/RIVER_BENCHMARK_COMPENDIUM.md`](./rivers/RIVER_BENCHMARK_COMPENDIUM.md) | Multi-continent benchmark rivers (`5,390.12 km` total configured reaches), `sample_data/`, and Ghaghra `Banklines.gdb` | `rivers/*/config.yaml`, `outputs/**/tables/*` |
| 6 | [`experiments/EXPERIMENT_LEDGER.md`](./experiments/EXPERIMENT_LEDGER.md) | All 34 recorded experiments: water-mask recipes, topology ablations, No-GEE vs. GEE parity, and ML benchmarks | `docs/benchmarks/*.csv`, `outputs/**/*.csv` |
| 7 | [`retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md`](./retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md) | Chronological ADRs (`ADR-001`–`ADR-015`), including WorldCover retirement, GEE separation & V1.2 audit/UX overhaul | `git` history & session logs |
| 8 | [`api/PYTHON_LIBRARY_GUIDE.md`](./api/PYTHON_LIBRARY_GUIDE.md) & [`user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md`](./user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md) | Installation, credentials setup (`CDSE`/`USGS`), Python API, `river-analysis` CLI & ArcGIS Pro GUI parameter reference | `src/river_analysis/`, `RiverAnalysisTools.pyt` |
| 9 | [`audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md) | Independent Peer-Reviewer #2 synthesis, 92-DOI verification scorecard, and V1.2 / V2.0 action matrix | `src/`, `scripts/`, `docs/audit/` |

---

## Scientific Defensibility Audits & Empirical Case-Study Gallery

| Report | Scope |
| :--- | :--- |
| [`audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md`](./audit/MASTER_AUDIT_SYNTHESIS_AND_ACTION_MATRIX.md) | Master synthesis, Reviewer #2 Q&A, test-contract guardrails, and prioritized V1.2 / V2.0 roadmap |
| [`audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART1_EXTRACTION_SCIENTIFIC_DEFENSIBILITY.md) | Part 1 (`Tool 1.1`) STAC radiometry, Otsu seeding, and 9-step polygon topology audit |
| [`audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART2_MORPHOMETRICS_SCIENTIFIC_DEFENSIBILITY.md) | Part 2 (`Tools 2.1`–`2.4`) DSAS statistics, 29 morphometric fields, and regime/hazard audit |
| [`audit/AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md`](./audit/AUDIT_PART3_FORECASTING_SCIENTIFIC_DEFENSIBILITY.md) | Part 3 (`Tools 3.1`–`3.2`) causal ML features, Kalman filter, uncertainty scaling & reporting audit |
| [`audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md`](./audit/EMPIRICAL_STEP_BY_STEP_CASE_STUDIES.md) | Cross-continental empirical atlas across Brahmaputra, Yangtze, Ucayali, and Yamuna `sample_data/` |

**Case-Study Audit Figures (`docs/figures/audit/`):**
- [Figure 1 — Steps 1–2: Yangtze Pond Rejection vs. Floodplain Edge Pockets](./figures/audit/audit_fig01_step1_step2_ponds_good_vs_edge.png)
- [Figure 2 — Steps 3–4: Majuli Mega-Islands, Bridges & Gezhouba Dam Weld](./figures/audit/audit_fig02_step3_step4_islands_bridges_dam_weld.png)
- [Figure 3 — Steps 5–8: Wuhan Confluence Resection & Ucayali Loop Pruning](./figures/audit/audit_fig03_step5_step6_step8_loop_pruning.png)
- [Figure 4 — Step 9: Wet-Edge Adherence & Jamuna Dual-Track Divergence](./figures/audit/audit_fig04_step9_wet_edge_good_vs_bad.png)
- [Figure 5 — Parts 2–3: Non-Crossing Transects, Regimes & Coupled Forecasting (`sample_data/`)](./figures/audit/audit_fig05_part2_part3_transects_regimes_forecast.png)

---

## Supporting Technical Archive

- [`article/RESEARCH_ARTICLE_FOUNDATION.md`](./article/RESEARCH_ARTICLE_FOUNDATION.md) — Two-article split index linking Paper 1 and Paper 2 blueprints.
- [`GANGA_2022_PARITY_CERTIFICATION.md`](./GANGA_2022_PARITY_CERTIFICATION.md) — Phase 5 Ganga 2022 zero-delta certification (`Hausdorff = 0.000000e+00 m`).
- [`GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md`](./GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md) — Audit that eliminated 74 hardcoded Ganga constants.
- [`GEE_PARTNER_TIER_APPLICATION.md`](./GEE_PARTNER_TIER_APPLICATION.md) — EECU quota analysis explaining why Sentinel-2 + Landsat Cloud STAC replaced GEE as the primary extraction backend.
- `architecture/`, `developer/`, `benchmarks/`, `plan/`, `user_guide/`, and `legacy/` — Historical design specs, CSV benchmarks, and compiled `.docx`/`.pdf` user manuals.
