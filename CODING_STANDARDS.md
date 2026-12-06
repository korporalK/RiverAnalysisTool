# Coding Standards

Concise standards checked during development and `/code-review`.

## 1. Zero-ArcPy Separation & Dual-Track Parity

- Keep `src/river_analysis/` 100% free of `arcpy` imports (`test_pylib_zero_arcpy.py` enforces this via AST checks).
- Place ArcGIS Pro GUI parameter wiring and `.pyt` adapters exclusively in `toolbox/RiverAnalysisTools.pyt` and engine/pipeline scripts under `scripts/arcpy_engines/` and `scripts/pipelines/`.
- Any parameter addition or rename in `toolbox/RiverAnalysisTools.pyt` must keep all 7 tools (`119` parameters) synchronized with the 8 `toolbox/RiverAnalysisTools*.pyt.xml` files by re-running `scripts/dev/update_toolbox_metadata.py`.

## 2. Geodetic & Domain Conventions

- All linear distances, widths, curvatures, and rates operate strictly in projected metric coordinates (local UTM via `DynamicUTMTransformer`). Auto-reproject `EPSG:3857` and geographic (`EPSG:4326`) inputs internally before planar geometry calculations.
- Use `CONTEXT.md` terminology: write canonical `Date` and `Uncy_m` attributes and resolve legacy attributes (`DSAS_date`, `DSAS_uncy`, `Year`) silently via `resolve_date_field` / `resolve_uncy_field`.
- Forecasting models must remain strictly leakage-free (`strict_causal_features=True`) with coupled Centerline + Log-Width reconstruction preventing bank inversions.

## 3. Single Source of Truth for Versioning & Releases

- `pyproject.toml` `[project].version` is the single authoritative version string (`0.x.y` alpha until `1.0.0` production release; see `docs/VERSIONING.md`).
- Packaging (`scripts/dev/package_release.py`) and static docs (`scripts/dev/build_docs_site.py`) must read version dynamically from `pyproject.toml` rather than hardcoding stale versions.

## 4. Documentation & Accessibility

- Never use emojis inside `docs_site/` HTML/CSS/JS, `toolbox/RiverAnalysisTools*.pyt.xml`, or user manuals; use bundled Esri Calcite UI SVGs (`docs_site/content/icons.json`).
- Keep `docs_site/` compliant with WCAG 2.1 AA (skip-link, landmarks, `aria-current`, keyboard-navigable tabs, verified contrast ratios, `prefers-reduced-motion`).

## 5. Testing Discipline

- Always keep tests categorized with `pyproject.toml` markers (`fast`, `docs`, `toolbox`, `io`, `extraction`, `analysis`, `forecast`, `parity`, `slow`, `local_data`).
- During iteration, run the smallest affected subset using `python scripts/dev/run_tests.py --affected` or `--group fast`.
- Run the full non-local CI suite (`pytest -n auto -m "not local_data"`) automatically on pull requests in GitHub Actions.
