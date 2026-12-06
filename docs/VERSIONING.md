# Versioning Policy & Release Lifecycle

RiverAnalysisTool follows **Semantic Versioning 2.0.0** (`MAJOR.MINOR.PATCH`) and **PEP 440** Python packaging conventions.

---

## 1. Current Stage: Pre-1.0.0 Alpha (`0.1.0`)

RiverAnalysisTool is currently in **`0.x.y` Alpha** starting at **`0.1.0`**. While the core 3-Part / 7-Tool pipeline operates end-to-end across ArcGIS Pro, CLI, and Python, pre-1.0.0 versions communicate explicitly that schemas, extension APIs, and distribution formats are still maturing before locking long-term stability at **`1.0.0`**.

| Version Range | Stage | Meaning & Compatibility Rules | Git Tag / PyPI Form |
| :--- | :--- | :--- | :--- |
| `0.1.0` – `0.9.x` | **Alpha / Early Adopter** | Active feature additions, schema hardening, and I/O expansion. Minor bumps (`0.MINOR.0`) may include controlled breaking refinements documented in `CHANGELOG.md`. Patch bumps (`0.MINOR.PATCH`) fix bugs safely. | `v0.1.0`, `v0.1.0-alpha.1` / `0.1.0a1` |
| `0.9.x-beta.*` | **Release Candidate / Beta** | Public APIs, CLI flags, and `.pyt` parameter contracts frozen for final validation. Only bug fixes and doc updates allowed. | `v1.0.0-rc.1` / `1.0.0rc1` |
| `1.0.0` | **First Production Release** | Full API, CLI, and 7-tool ArcGIS Pro contract locked under strict SemVer backward compatibility (requires closing all `v1.0.0` Milestone blockers). | `v1.0.0` / `1.0.0` |
| `MAJOR.MINOR.PATCH` (`>= 1.0.0`) | **Production SemVer** | `MAJOR`: incompatible API/schema changes. `MINOR`: backward-compatible new tools, parameters, or formats. `PATCH`: backward-compatible bug fixes. | `v1.1.0`, `v1.1.1`, `v2.0.0` |

---

## 2. Single Source of Truth

1. **`pyproject.toml`** (`[project].version`) is the single authoritative version in source control.
2. Runtime code (`src/river_analysis/__init__.py` `__version__`), citation metadata (`CITATION.cff`), changelog headers (`CHANGELOG.md`), release archives (`scripts/package_release.py`), and the Calcite documentation site (`scripts/build_docs_site.py`) must stay synchronized to `pyproject.toml`.
3. Tagged GitHub Releases (`git tag v0.x.y`) trigger `.github/workflows/release.yml` automatically, generating the ArcGIS Pro bundle (`RiverAnalysisTool-ArcGISPro-v<version>.zip`), Python wheel/sdist (`.whl`, `.tar.gz`), and `SHA256SUMS.txt`.

---

## 3. Graduation Checklist (`0.x.y` → `1.0.0`)

Before tagging **`v1.0.0`**:
- All open issues in the **`v1.0.0 — First Production Release`** GitHub Milestone are closed.
- The full non-`local_data` test suite passes in CI across Python 3.9–3.12 with GDAL.
- All public Python function signatures, CLI options, and `.pyt` tool parameters are frozen without deprecated aliases removed mid-cycle.
- Release artifacts (`ArcGIS Pro .zip`, `.whl`, `.tar.gz`, `SHA256SUMS.txt`) and PyPI Trusted Publishing are verified.
