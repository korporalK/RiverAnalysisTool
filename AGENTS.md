# River Analysis Toolset — Agent Instructions

## Canonical Skill

For running or troubleshooting the 3-part River Analysis suite (`river-analysis` CLI, `river_analysis` Python library, or `RiverAnalysisTools.pyt` ArcGIS Pro toolbox — bankline extraction, bankline change analysis, morphometrics, fluvial dynamics, migration forecasting, summary reporting, or diagnostics), read [`.agents/skills/river-analysis/SKILL.md`](.agents/skills/river-analysis/SKILL.md) first and load its `references/` on demand.

## Repository Map & Domain Context

- **`CONTEXT.md`** — Domain glossary (read vocabulary before naming concepts or tickets).
- **`CODING_STANDARDS.md`** — Standards for code review, versioning (`docs/VERSIONING.md`), and testing.
- **`src/river_analysis/`** — Zero-ArcPy open-source library (`extraction.py`, `change.py`, `morphometrics.py`, `dynamics.py`, `forecasting.py`, `reporting.py`, `pipeline.py`, `config.py`, `credentials.py`, `io.py`, `cli.py`).
- **`toolbox/RiverAnalysisTools.pyt` + `toolbox/RiverAnalysisTools*.pyt.xml`** — ArcGIS Pro Python Toolbox wrapping `river_analysis` (Tools 1.1–3.2).
- **`scripts/`** — User helpers at root (`setup_env.bat`, `setup_environment.py`, `run_toolbox_cli.py`), ArcPy engine fallbacks in `scripts/arcpy_engines/`, multi-reach pipelines in `scripts/pipelines/`, and build/test/release tools in `scripts/dev/`.
- **`tests/`** — Categorized pytest suite (`python scripts/dev/run_tests.py --affected` or `--group fast` during local development; full parallel `ci` suite runs on PRs in GitHub Actions).
- **`GpMessages/`** — Per-run ArcGIS Pro execution debug logs (generated at runtime; do not commit).

## Conventions

- Keep `src/river_analysis/` strictly zero-ArcPy; ArcPy-specific glue belongs in `toolbox/RiverAnalysisTools.pyt` and `scripts/arcpy_engines/`.
- Run `river-analysis doctor` to validate dependencies and GDAL/OGR drivers before debugging runtime errors.
- During iteration, run only affected/fast tests (`python scripts/dev/run_tests.py --affected` or `--group fast`); reserve the full suite (`--group ci`) for final pre-PR checks and CI.
- Track issues on GitHub (`docs/agents/issue-tracker.md`) using `docs/agents/triage-labels.md` and `docs/agents/domain.md`.
