# RiverAnalysisTool Agent Guide

## Route by Task

- **Run or troubleshoot the suite** (extraction, bank change, morphometrics, dynamics, forecasting, reporting, `doctor`): read [`.agents/skills/river-analysis/SKILL.md`](.agents/skills/river-analysis/SKILL.md).
- **Install or package a Google Drive Results Pack** (place Drive download from `Downloads`, relink `River_Migration.aprx`, bundle `outputs/`): read [`.agents/skills/river-analysis/references/data-packs.md`](.agents/skills/river-analysis/references/data-packs.md).
- **Plan, verify, update toolbox/docs, open PRs, or publish releases**: read [`docs/agents/operations.md`](docs/agents/operations.md).
- **Code, plain-language docs, versioning, and test markers**: read [`CODING_STANDARDS.md`](CODING_STANDARDS.md).
- **Domain glossary and canonical field names**: read [`CONTEXT.md`](CONTEXT.md).
- **GitHub issues and triage labels**: read [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md) and [`docs/agents/triage-labels.md`](docs/agents/triage-labels.md).

## Workspace Map

- `src/river_analysis/` — Zero-ArcPy open-source library and `river-analysis` CLI (`pyproject.toml` holds the authoritative version).
- `toolbox/` — ArcGIS Pro Python Toolbox (`RiverAnalysisTools.pyt`) and synchronized `.pyt.xml` help files.
- `scripts/` — Setup/CLI helpers at root; ArcPy fallback engines (`arcpy_engines/`), corridor runners (`pipelines/`), and docs/packaging/test tooling (`dev/`).
- `docs/` — Agent guides in `docs/agents/`, ADRs in `docs/adr/`, site benchmarks/figures in `docs/benchmarks/` and `docs/figures/`; treat `docs/research/` as manuscript/historical archive rather than runtime instructions.
- `tests/` — Pytest suite (`python scripts/dev/run_tests.py --affected` or `--group fast` while iterating).

## Core Boundary

Keep `src/river_analysis/` strictly free of `arcpy` imports; place ArcGIS Pro GUI adapters and ArcPy code in `toolbox/RiverAnalysisTools.pyt` and `scripts/arcpy_engines/`.
