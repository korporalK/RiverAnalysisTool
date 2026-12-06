# Coding Standards

Concise standards checked during development and `/code-review`.

## 1. Zero-ArcPy Separation & Dual-Track Parity

- Keep `src/river_analysis/` 100% free of `arcpy` imports (`test_pylib_zero_arcpy.py` enforces this via AST checks).
- Place ArcGIS Pro GUI parameter wiring and `.pyt` adapters exclusively in `toolbox/RiverAnalysisTools.pyt` and engine/pipeline scripts under `scripts/arcpy_engines/` and `scripts/pipelines/`.
- Any parameter addition or rename in `toolbox/RiverAnalysisTools.pyt` must keep every tool parameter synchronized with its `toolbox/RiverAnalysisTools*.pyt.xml` file by running `python scripts/dev/update_toolbox_metadata.py`.

## 2. Geodetic & Domain Conventions

- All linear distances, widths, curvatures, and rates operate strictly in projected metric coordinates (local UTM via `DynamicUTMTransformer`). Auto-reproject `EPSG:3857` and geographic (`EPSG:4326`) inputs internally before planar geometry calculations.
- Use `CONTEXT.md` terminology: write canonical `Date` and `Uncy_m` attributes and resolve legacy attributes (`DSAS_date`, `DSAS_uncy`, `Year`) silently via `resolve_date_field` / `resolve_uncy_field`.
- Forecasting models must remain strictly leakage-free (`strict_causal_features=True`) with coupled Centerline + Log-Width reconstruction preventing bank inversions.

## 3. Single Source of Truth for Versioning & Releases

- `pyproject.toml` `[project].version` is the single authoritative version string (`0.x.y` alpha until `1.0.0` production release; see `docs/VERSIONING.md`).
- Packaging (`scripts/dev/package_release.py`) and static docs (`scripts/dev/build_docs_site.py`) must read version dynamically from `pyproject.toml` rather than hardcoding stale versions.

## 4. Documentation, Plain Language & Accessibility

- **Plain Language & User Value:** Write user-facing docs, tooltips, `README.md`, and issue templates for end users—explain what a tool does, what inputs it needs, and what outputs it writes. Omit internal inventory counts (e.g., `"3 parts, 7 tools, 119 parameters"`, `"29-field"`, `"14 regimes"`) and marketing filler (`"Alpha Foundation"`, `"unified platform"`, `"seamless"`) from user-facing headlines, summaries, and tooltips. Keep exact counts only in automated tests or concrete output enumerations.
- **Single Source of Help:** Edit parameter/tool help in `toolbox/RiverAnalysisTools.pyt` and `scripts/dev/update_toolbox_metadata.py`, then regenerate `.pyt.xml` files and rebuild the site with `scripts/dev/build_docs_site.py`.
- **Icons & Accessibility:** Never use emojis inside `docs_site/`, `toolbox/RiverAnalysisTools*.pyt.xml`, or user manuals; use bundled Esri Calcite SVGs (`docs_site/content/icons.json`). Keep `docs_site/` compliant with WCAG 2.1 AA (single `<h1>`, skip-link, landmarks, `aria-current`, image `alt` text, and accessible contrast).

## 5. Testing Discipline

- Always keep tests categorized with `pyproject.toml` markers (`fast`, `docs`, `toolbox`, `io`, `extraction`, `analysis`, `forecast`, `parity`, `slow`, `local_data`).
- During iteration, run the smallest affected subset using `python scripts/dev/run_tests.py --affected` or `--group fast`.
- Run the full non-local CI suite (`pytest -n auto -m "not local_data"`) automatically on pull requests in GitHub Actions.
