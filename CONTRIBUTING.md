# Contributing to RiverAnalysisTool

Thank you for helping improve **RiverAnalysisTool** (`river_analysis`, `river-analysis` CLI, and `RiverAnalysisTools.pyt`)!

Because this repository is public and `main` is protected by branch rules, **all changes must go through a Pull Request**. Direct pushes to `main` are blocked.

---

## 1. Licensing, Attribution & Downstream Modifications

Before contributing or adapting this repository, please review:

- **[`LICENSE`](LICENSE)**: All source code, Python modules, scripts, and ArcGIS Pro `.pyt` tools are licensed under **GNU Affero General Public License v3.0 (`AGPL-3.0-only`)**.
- **[`LICENSE-DATA`](LICENSE-DATA)**: All bundled datasets (`sample_data/`, `rivers/`), documentation (`docs/`), figures, and benchmarks are licensed under **Creative Commons Attribution-ShareAlike 4.0 International (`CC BY-SA 4.0`)**.
- **[`NOTICE`](NOTICE)** & **[`CITATION.cff`](CITATION.cff)**: Commercial use is allowed, provided you give proper attribution for both the tool and the data, prominently mark any modifications you made, and share derivative source/data under the same licenses.

**Modified the tool or data?**
If you fix a bug, tune a river configuration, add a regional benchmark, or modify any component:
1. **Open a Pull Request** targeting `main` so your improvements benefit the community, **or**
2. **Notify us** using the [**Report Downstream Modification / Improvement**](https://github.com/korporalK/RiverAnalysisTool/issues/new?template=downstream_modification.yml) issue form with a link to your fork/repository or summary of changes.

---

## 2. Contribution Workflow

1. **Fork & Clone**
   ```bash
   git clone https://github.com/<your-username>/RiverAnalysisTool.git
   cd RiverAnalysisTool
   git checkout -b feat/<short-descriptive-name>
   ```

2. **Set Up a Local Dev Environment**
   ```bash
   pip install -e ".[ml,dev]"
   river-analysis doctor
   ```

3. **Keep Code, Toolbox & Docs in Sync**
   - Maintain **100% mathematical and schema parity** between `src/river_analysis/` and `toolbox/RiverAnalysisTools.pyt`.
   - If you change any tool parameter, default, ValueList, or docstring in `toolbox/RiverAnalysisTools.pyt`, regenerate all 8 synchronized `.pyt.xml` metadata files:
     ```bash
     python scripts/dev/update_toolbox_metadata.py
     ```
   - Never commit secrets (`scripts/api_credentials.json`, API keys, tokens) or large local GIS artifacts (`.gdb/`, `*.aprx`, `data/`, `DEM_Cache/`).

4. **Run Automated Tests & Verify Documentation Build**
   - Review [`CODING_STANDARDS.md`](CODING_STANDARDS.md), [`CONTEXT.md`](CONTEXT.md), and [`docs/VERSIONING.md`](docs/VERSIONING.md).
   - During development, run only the affected or fast tests locally (`python scripts/dev/run_tests.py --affected` or `python scripts/dev/run_tests.py --group fast`). Pull requests run the full parallel non-`local_data` test matrix automatically in GitHub Actions.
   ```bash
   # Fast affected tests while developing
   python scripts/dev/run_tests.py --affected

   # Fast core checks explicitly
   python scripts/dev/run_tests.py --group fast

   # Full CI non-local suite in parallel (requires GDAL)
   python scripts/dev/run_tests.py --group ci

   # Documentation site build check
   python scripts/dev/build_docs_site.py --out _site
   ```

5. **Open a Pull Request**
   - Push your branch to your fork and open a PR against `main`.
   - Complete the PR template checklist.
   - Ensure the GitHub Actions `build` check passes and all review threads are resolved before merge.

---

## 3. Reporting Issues & Attaching Proofs

Use the structured [GitHub Issue Chooser](https://github.com/korporalK/RiverAnalysisTool/issues/new/choose) (see also the [Issue Reporting & Proofs Guide](https://korporalk.github.io/RiverAnalysisTool/support-and-issues.html)):

- **Bug Report** (`bug_report.yml`) — Attach redacted `GpMessages/<ToolName>_*.log` (or `--log-level DEBUG` trace), `river-analysis doctor` output, screenshots of errors/map outputs, and minimal parameters/CRS. Never attach `api_credentials.json` or raw tokens.
- **Feature Request** (`feature_request.yml`) — Propose new capabilities, sensors, or geomorphic metrics.
- **Documentation or Dataset Issue** (`documentation_or_data_issue.yml`) — Flag broken links, unclear parameter tooltips, or `sample_data/` / `rivers/` discrepancies.
- **Methodology / Tuning Question** (`scientific_question.yml`) — Ask about river configuration, Otsu rails, physical `LoD`, or forecasting behavior.
- **Downstream Modification** (`downstream_modification.yml`) — Disclose modifications made under AGPL-3.0 / CC BY-SA 4.0 and link forks/PRs.

---

## 4. Code & Documentation Standards

- **Scientific Defensibility:** Keep all metric computations in projected metric CRS (`dynamic_utm`), avoid non-causal leakage in Part 3 forecasting (`strict_causal_features=True`), and back claims with empirical tests.
- **No Unmocked Secrets:** Use `river_analysis.credentials` and `GPStringHidden` for credentials; never log raw secrets.
- **Conduct:** All participants must follow [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- **Security Issues:** Never open a public issue for a vulnerability—follow [`SECURITY.md`](SECURITY.md).
