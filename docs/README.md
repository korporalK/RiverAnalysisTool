# RiverAnalysisTool Documentation Hub

**Purpose:** Entry point and reading guide for the RiverAnalysisTool codebase, validation records, architectural history, and user interfaces.  
**Audience:** Researchers preparing the software and case-study papers, engineers maintaining or extending the extraction and forecasting engines, and practitioners running the tools in Python or ArcGIS Pro.

---

## How the Project Fits Together

RiverAnalysisTool solves two connected problems in fluvial geomorphology:

1. **Part 1 — Extracting continuous, non-crossing river banklines from satellite imagery.**  
   A fixed center-axis datum (`Stage 0`) anchors overlapping corridor tiles across Sentinel-2 and Landsat archives (`Stages 1–3`), then a 9-step polygon-first vector engine (`extract_corridor_full_9step.py` / `river_analysis._polygon_engine`) isolates the active channel belt and splits out topologically simple Left and Right banklines (`Steps 1–9`) inside a 24-layer auditable File Geodatabase.
2. **Part 2 — Measuring migration, morphometrics, regimes, and future channel positions.**  
   Either along fixed 500 m datum stations or an envelope-derived right-bank baseline, the analytical suite casts non-crossing orthogonal transects (`Tool 1`), evaluates custom epoch pairs (`Tool 2`), derives 29 planform morphometrics (`Tool 3`), classifies fluvial regimes and cutoff hazards (`Tool 4`), runs a 6-model hindcast benchmark and coupled Centerline + Width multi-horizon forecast (`Tool 5`), and builds 5 summary tables plus 8 diagnostic figures (`Tool 6`).

Both parts run through two synchronized interfaces backed by the same core algorithms:
- **Open-Source Python Library & CLI (`src/river_analysis/`, `river-analysis`):** Pure Python, zero `arcpy`, built on GDAL/OGR, Shapely, PyProj, NumPy, SciPy, Pandas, and scikit-learn. Supports `.gpkg`, `.gdb`, `.shp`, and `.geojson`.
- **ArcGIS Pro Python Toolbox ([`RiverAnalysisTools.pyt`](../RiverAnalysisTools.pyt)):** 8 tools organized into 3 toolset categories (`RiverStaticDatumBuilder` [0a], `RiverBodyExtractor` [0b], plus Tools 1–6), with `GPStringHidden` credential parameters, synchronized XML help files, and a dual-mode CLI wrapper ([`scripts/run_toolbox_cli.py`](../scripts/run_toolbox_cli.py)).

```mermaid
flowchart LR
    subgraph Inputs["Inputs & Declarative Config"]
        CFG["rivers/&lt;river&gt;/config.yaml"]
        SAT["Sentinel-2 L2A + Landsat C2 L2 + GLO-30 DEM"]
        SHP["Multi-Epoch Bankline Polylines"]
    end

    subgraph Part1["Part 1: Datum & 9-Step Extraction"]
        S0["Stage 0: Static Datum (500 m Stations)"]
        S13["Stages 1-3: STAC / M2M / GEE Water Masking"]
        S9["Steps 1-9: Polygon-First Banklines (24 GDB Layers)"]
        S0 --> S13 --> S9
    end

    subgraph Part2["Part 2: Kinematics & Forecasting"]
        T12["Tools 1-2: Non-Crossing Transects & DSAS Rates"]
        T34["Tools 3-4: 29 Morphometrics & Regime Classifier"]
        T56["Tools 5-6: Coupled C+/-W/2 ML & Summary Tables"]
        T12 --> T34 --> T56
    end

    subgraph Interfaces["User Interfaces"]
        PY["Python API &amp; CLI (src/river_analysis)"]
        ARC["ArcGIS Pro .pyt (8 Tools, 3 Toolsets)"]
    end

    CFG --> S0
    SAT --> S13
    S9 --> T12
    SHP --> T12
    PY -. "100% parity" .- ARC
```

---

## Recommended Reading Order

Read in this order if you are reviewing the system from scratch before writing the research article:

| Order | Document | What You Will Learn | Primary Grounding |
| :-: | :--- | :--- | :--- |
| 1 | [`REPO_STRUCTURE_AND_DATA_LAYOUT.md`](./REPO_STRUCTURE_AND_DATA_LAYOUT.md) | Where source code, configs, tests, outputs, and archived local datasets live | Repository tree & `.gitignore` |
| 2 | [`PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md`](./PIPELINE_AND_TOOL_MASTER_DOCUMENTATION.md) | Exact Stage 0–3, Step 1–9, and Tool 1–6 algorithms, equations, active vs. dormant parameters, and V1 vs. V2 scope | `src/river_analysis/`, `scripts/`, `RiverAnalysisTools.pyt` |
| 3 | [`rivers/RIVER_BENCHMARK_COMPENDIUM.md`](./rivers/RIVER_BENCHMARK_COMPENDIUM.md) | The 4 continental rivers (`5,390.12 km` total datum), `sample_data/`, and Ghaghra `Banklines.gdb`, with QA maps | `rivers/*/config.yaml`, `outputs/**/tables/*` |
| 4 | [`experiments/EXPERIMENT_LEDGER.md`](./experiments/EXPERIMENT_LEDGER.md) | All 34 recorded experiments: mask recipes, Patna/Ganga topology ablations, No-GEE vs. GEE parity, and ML benchmarks | `docs/benchmarks/*.csv`, `outputs/**/*.csv` |
| 5 | [`retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md`](./retrospective/PROJECT_DECISION_CHRONOLOGY_AND_ADRS.md) | Chronological ADRs (`ADR-001`–`ADR-013`), rejected prototypes, and why each architectural turn happened | `git` history & session logs |
| 6 | [`article/RESEARCH_ARTICLE_FOUNDATION.md`](./article/RESEARCH_ARTICLE_FOUNDATION.md) | IMRaD manuscript structure, figure/table mapping, and open pre-submission editorial decisions | Verified codebase & outputs |
| 7 | [`api/PYTHON_LIBRARY_GUIDE.md`](./api/PYTHON_LIBRARY_GUIDE.md) & [`user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md`](./user_guide/ARCGIS_PRO_TOOLBOX_GUIDE.md) | Practical installation, credentials setup, Python/CLI calls, and ArcGIS Pro GUI parameter reference | `src/river_analysis/`, `RiverAnalysisTools.pyt` |

---

## Supporting Technical Archive

Earlier specifications, parity audits, and legacy manuals remain available for provenance:
- [`GANGA_2022_PARITY_CERTIFICATION.md`](./GANGA_2022_PARITY_CERTIFICATION.md) — Phase 5 Ganga 2022 zero-delta certification (`Hausdorff = 0.000000e+00 m`).
- [`GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md`](./GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md) — Audit that eliminated 74 hardcoded Ganga constants.
- [`GEE_PARTNER_TIER_APPLICATION.md`](./GEE_PARTNER_TIER_APPLICATION.md) — EECU budget justification behind Track 1 (Zero-GEE).
- `architecture/`, `developer/`, `benchmarks/`, `plan/`, `user_guide/`, and `legacy/` — Historical design specs, CSV benchmarks, and compiled `.docx`/`.pdf` user manuals.
