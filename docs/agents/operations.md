# Agent Operations: Planning, Verification, Docs & Publishing

Operational runbook for contributors and AI agents modifying, verifying, documenting, or releasing RiverAnalysisTool.

## 1. Planning & Verification

- **Plan multi-file edits first:** Identify the touched files, single-source-of-truth owners, and exact verification commands before editing.
- **Fast local iteration:** Run only the smallest matching subset (`python scripts/dev/run_tests.py --affected` or `--group fast`) while iterating. Run `python scripts/dev/run_tests.py --group ci` once before opening a PR (in `arcgispro-py3` locally when ArcPy tests apply).
- **Pre-compile modified Python:** After bulk edits or refactors, run `python -m py_compile` across touched `.py` files and `toolbox/RiverAnalysisTools.pyt`.
- **Fact-checked reporting:** Cite only test counts, commit SHAs, PR numbers, CI run IDs, and live HTTP checks actually observed after the final edit.

## 2. Updating Toolbox Metadata, Packaging & Docs

Run only the checks matching what changed:

| Changed Surface | Required Commands | Done When |
| :--- | :--- | :--- |
| `toolbox/RiverAnalysisTools.pyt` or `scripts/dev/update_toolbox_metadata.py` | `python scripts/dev/update_toolbox_metadata.py`<br>`pytest tests/test_toolbox_metadata_and_validation.py` | Every `.pyt.xml` in `toolbox/` matches `.pyt`; no root `.pyt.xml` exists; tests pass. |
| `README.md`, `docs_site/`, `scripts/dev/build_docs_site.py`, or `.pyt.xml` | `python scripts/dev/build_docs_site.py --out _site`<br>`pytest tests/test_docs_site_build.py` | Plain-language rules in `CODING_STANDARDS.md` pass; zero broken links; remove `_site/` before commit. |
| Moved, added, or renamed tracked files | `python scripts/dev/package_release.py --check` | Manifest reports `0` missing files. |

## 3. Branching, PRs & Publishing

`main` is protected by `protect_main` (required checks: `build`, `Fast Docs, Toolbox & Packaging`, `Full Geospatial Suite (Parallel)`).

1. **Branch & Push:** Commit changes to a descriptive topic branch (e.g., `fix/...`, `feat/...`, `docs/...`) and push to `origin`.
2. **Open PR & Watch CI:** Create a PR targeting `main`, then watch triggered runs until green:
   ```bash
   gh run watch -R korporalK/RiverAnalysisTool <run_id> --exit-status
   ```
3. **Merge & Sync:** Squash-merge the PR once all required checks pass, fast-forward local `main`, and remove the merged topic branch.
4. **Verify Live Docs:** After merging to `main`, wait for `Deploy Documentation Site to GitHub Pages` to finish and confirm updated pages return HTTP `200` on `https://korporalk.github.io/RiverAnalysisTool/`.

## 4. Shipping a Release Tag

1. Bump version consistently across `pyproject.toml` (authoritative), `src/river_analysis/__init__.py`, `CITATION.cff`, and `CHANGELOG.md` via PR.
2. Push an annotated tag `vX.Y.Z` on `main` to trigger `.github/workflows/release.yml` (builds `.zip` toolbox bundle, wheel/sdist, and `SHA256SUMS.txt`). Mark `0.x.y` tags as pre-release.

## 5. Repo-Specific Conventions & Gotchas

- **Attribution order & equal-contribution notice:** Credit **Aadil Hamid Ganie** (`aadilhamid3079@gmail.com`) and **Raihan Ahmad Khan** (`raihanahmadkhan@gmail.com`) in that order across citations, licenses, notices, and repository metadata; both authors are **Independent Researchers**, contributed equally, and serve as **dual corresponding authors** on companion manuscripts.
- **ArcGIS Pro + WSL2 host environment:** When `git` is run via WSL2 on Windows, execute git commands via `wsl -e bash -c 'cd /mnt/d/Geo-Informatics/RiverAnalysisTool && ...'`; pass `-R korporalK/RiverAnalysisTool` to Windows `gh` commands.
- **Clean tree before commit:** Delete generated `_site/` and temporary test outputs before staging.
