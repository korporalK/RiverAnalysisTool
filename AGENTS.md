# River Analysis Toolset — Agent Instructions

## Canonical Skill

For running or troubleshooting the 3-part River Analysis suite (`river-analysis` CLI, `river_analysis` Python library, or `RiverAnalysisTools.pyt` ArcGIS Pro toolbox — bankline extraction, bankline change analysis, morphometrics, fluvial dynamics, migration forecasting, summary reporting, or diagnostics), read [`.agents/skills/river-analysis/SKILL.md`](.agents/skills/river-analysis/SKILL.md) first and load its `references/` on demand.

## Repository Map

- `src/river_analysis/` — Zero-ArcPy open-source library (`extraction.py`, `change.py`, `morphometrics.py`, `dynamics.py`, `forecasting.py`, `reporting.py`, `pipeline.py`, `config.py`, `credentials.py`, `io.py`, `cli.py`).
- `RiverAnalysisTools.pyt` + `RiverAnalysisTools*.pyt.xml` — ArcGIS Pro Python Toolbox wrapping `river_analysis` (Tools 1.1–3.2).
- `tests/` — Pytest suite (`pytest -v tests/ --ignore=tests/toolbox_legacy`) and cross-interface verifier (`tests/verify_all_interfaces.py`).
- `GpMessages/` — Per-run ArcGIS Pro execution debug logs (generated at runtime; do not commit).

## Conventions

- Keep `src/river_analysis/` strictly zero-ArcPy; ArcPy-specific glue belongs in `RiverAnalysisTools.pyt`.
- Run `river-analysis doctor` to validate environment dependencies and GDAL/OGR drivers before debugging runtime errors.
- Keep agent workflow documentation in `.agents/skills/river-analysis/` as the single source of truth.
