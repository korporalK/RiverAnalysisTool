# -*- coding: utf-8 -*-
"""
package_release.py
==================
Unified release packager for RiverAnalysisTool.

Produces:
  1. `RiverAnalysisTool-ArcGISPro-v<version>.zip` — self-contained bundle with
     `RiverAnalysisTools.pyt`, all 9 `.pyt.xml` help files, `src/river_analysis/`,
     runtime `scripts/`, `sample_data/`, AI coding agent skills, manifests, and
     licenses (zero developer/test clutter).
  2. Optional Python source & wheel distributions (`.tar.gz`, `.whl`) via
     `--with-python-dist`.
  3. `SHA256SUMS.txt` covering all release artifacts in `--out-dir`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]

USER_HELPERS: Tuple[str, ...] = (
    "__init__.py",
    "install_data_pack.py",
    "run_toolbox_cli.py",
    "setup_environment.py",
    "setup_env.bat",
    "api_credentials.json.example",
)

ENGINE_SCRIPTS: Tuple[str, ...] = (
    "__init__.py",
    "RiverBodyExtractor.py",
    "RiverAnalysisTool.py",
    "CustomPeriodChangeCalculator.py",
    "BanklineMorphometrics.py",
    "ChannelDynamicsCalculator.py",
    "RiverMigrationForecaster.py",
    "RiverSummaryStatistics.py",
    "ModelInsightPlotter.py",
    "TopographicConstraint.py",
    "DEMManager.py",
    "satellite_downloader.py",
    "utils_arcpy_shim.py",
    "utils_config.py",
    "utils_corridor.py",
    "utils_crs.py",
)

ROOT_FILES: Tuple[str, ...] = (
    "toolbox/RiverAnalysisTools.pyt",
    "toolbox/RiverAnalysisTools.pyt.xml",
    "toolbox/RiverAnalysisTools.RiverBodyExtractor.pyt.xml",
    "toolbox/RiverAnalysisTools.RiverBankChangeAnalysis.pyt.xml",
    "toolbox/RiverAnalysisTools.CustomPeriodChangeCalculator.pyt.xml",
    "toolbox/RiverAnalysisTools.BanklineMorphometricsCalculator.pyt.xml",
    "toolbox/RiverAnalysisTools.ChannelDynamicsCalculator.pyt.xml",
    "toolbox/RiverAnalysisTools.PlanformBudgetAnalyzer.pyt.xml",
    "toolbox/RiverAnalysisTools.RiverMigrationForecaster.pyt.xml",
    "toolbox/RiverAnalysisTools.AnomalyPOIDetector.pyt.xml",
    "toolbox/RiverAnalysisTools.RiverSummaryStatistics.pyt.xml",
    "LICENSE",
    "LICENSE-DATA",
    "NOTICE",
    "CITATION.cff",
    "CHANGELOG.md",
    "AGENTS.md",
    "CLAUDE.md",
    "pyproject.toml",
    "requirements.txt",
    "environment.yml",
)


def read_package_version() -> str:
    """Reads `[project].version` from `pyproject.toml` using stdlib only."""
    pyproj_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib

        return str(tomllib.loads(pyproj_text)["project"]["version"])
    except Exception:
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproj_text, flags=re.MULTILINE)
        return m.group(1) if m else "1.0.0"


def _render_bundle_readme(version: str) -> str:
    return f"""# RiverAnalysisTool v{version} (ArcGIS Pro & Python / CLI Bundle)

River bankline extraction, historical migration analysis, and channel forecasting with mathematical and schema parity between the ArcGIS Pro Python Toolbox (`toolbox/RiverAnalysisTools.pyt`) and the zero-ArcPy open-source Python library and CLI (`river_analysis` / `river-analysis`).

- **Live Documentation:** https://korporalk.github.io/RiverAnalysisTool/
- **Source & Issues:** https://github.com/korporalK/RiverAnalysisTool

---

## Quick Start — ArcGIS Pro Toolbox

1. **Dependencies (once per machine):**
   Double-click `scripts/setup_env.bat` or run from the ArcGIS Pro Python Command Prompt:
   ```powershell
   propy.bat scripts/setup_environment.py
   ```
   *(Or install directly inside a cloned environment: `pip install -e ".[ml]"`.)*
2. **Add the Toolbox:**
   In ArcGIS Pro **Catalog**, right-click **Toolboxes -> Add Toolbox** and select `toolbox/RiverAnalysisTools.pyt`.
3. **Verify with Included Sample Data:**
   Run **2.1 River Bank Change Analysis** on `sample_data/left_bank.shp` and `sample_data/right_bank.shp` (attribute field `Date`), or start from raw Sentinel-2/Landsat imagery with **1.1 Automated River Bankline, Polygon & Centerline Extractor** using default zero-login **Cloud STAC**.

---

## Quick Start — Zero-ArcPy Python Library & CLI

```bash
pip install -e ".[ml]"
river-analysis doctor --check-network
river-analysis change --left-bank sample_data/left_bank.shp --right-bank sample_data/right_bank.shp --date-field Date --spacing 200 --out-transects outputs/run.gpkg/Transects --out-baseline outputs/run.gpkg/Baseline --out-intersects outputs/run.gpkg/Intersects
```

---

## Quick Start — Using an AI Coding Agent

Open this folder in **Antigravity**, **Claude Code**, **OpenAI Codex**, or **Cursor**. The repository already bundles `.agents/skills/river-analysis/SKILL.md`, `AGENTS.md`, and `CLAUDE.md`. Ask your agent:

> Read AGENTS.md and .agents/skills/river-analysis/SKILL.md, run `river-analysis doctor --check-network`, and run the Part 2-3 sample workflow on `sample_data/`.

---

## Included Tools

| Part | Tool | Purpose |
| :---: | :--- | :--- |
| 1 | `1.1 RiverBodyExtractor` | Metric extraction of seasonal-composite wetted river polygons, outer banklines, and centerlines |
| 2 | `2A.1 RiverBankChangeAnalysis` | Auto-UTM reprojection, non-crossing transects, NBM, EPR, LRR, and WLR |
| 2 | `2A.2 CustomPeriodChangeCalculator` | Pairwise and event-driven sub-period change rates with physical LoD |
| 2 | `2A.3 BanklineMorphometricsCalculator` | Planform shape, curvature, velocity, and Normal_Wetted_Width_m (bank-to-bank wetted width) |
| 2 | `2A.4 ChannelDynamicsCalculator` | Physical-LoD fluvial regime and bank stability hazard classification |
| 2 | `2B.1 PlanformBudgetAnalyzer` | Polygon-first planform budgets, effective width, braiding intensity, and turnover |
| 3 | `3.1 RiverMigrationForecaster` | Strictly causal coupled C+/-W/2 ML/Kalman forecast & indicative 95% PI corridors |
| 3 | `3.2 AnomalyPOIDetector` | QA flags, systemic shift checks, trend/Gi* hotspots, MAD jumps, and Pettitt breaks |
| 3 | `3.3 RiverSummaryStatistics` | Native summary tables and 300-DPI diagnostic charts |

---

## Attribution & Licensing

- **Code & Toolbox (`*.py`, `*.pyt`, `*.pyt.xml`):** GNU AGPL-3.0 (`LICENSE`). Modifications distributed or run over a network must disclose changes cleanly.
- **Bundled Sample Data & Figures (`sample_data/`, docs):** CC BY-SA 4.0 (`LICENSE-DATA`).
- **Citation & Mandatory Attribution:** See `NOTICE` and `CITATION.cff`.
"""


def collect_arcgis_bundle_files() -> List[Tuple[Path, str]]:
    """Collects verified `(abs_path, rel_path)` pairs for the ArcGIS Pro release bundle."""
    files: List[Tuple[Path, str]] = []
    missing: List[str] = []

    for rel in ROOT_FILES:
        abs_p = REPO_ROOT / rel
        if abs_p.is_file():
            files.append((abs_p, rel))
        else:
            missing.append(rel)

    for script_name in USER_HELPERS:
        rel = f"scripts/{script_name}"
        abs_p = REPO_ROOT / "scripts" / script_name
        if abs_p.is_file():
            files.append((abs_p, rel))
        else:
            missing.append(rel)

    for script_name in ENGINE_SCRIPTS:
        rel = f"scripts/arcpy_engines/{script_name}"
        abs_p = REPO_ROOT / "scripts" / "arcpy_engines" / script_name
        if abs_p.is_file():
            files.append((abs_p, rel))
        else:
            missing.append(rel)

    pkg_dir = REPO_ROOT / "src" / "river_analysis"
    if not pkg_dir.is_dir():
        missing.append("src/river_analysis/")
    else:
        for abs_p in sorted(pkg_dir.rglob("*")):
            if abs_p.is_file() and "__pycache__" not in abs_p.parts and abs_p.suffix != ".pyc":
                files.append((abs_p, abs_p.relative_to(REPO_ROOT).as_posix()))

    sample_dir = REPO_ROOT / "sample_data"
    if not sample_dir.is_dir():
        missing.append("sample_data/")
    else:
        for abs_p in sorted(sample_dir.iterdir()):
            if abs_p.is_file() and not abs_p.name.startswith("."):
                files.append((abs_p, abs_p.relative_to(REPO_ROOT).as_posix()))

    skill_dir = REPO_ROOT / ".agents" / "skills" / "river-analysis"
    if not skill_dir.is_dir():
        missing.append(".agents/skills/river-analysis/")
    else:
        for abs_p in sorted(skill_dir.rglob("*")):
            if abs_p.is_file() and "__pycache__" not in abs_p.parts:
                files.append((abs_p, abs_p.relative_to(REPO_ROOT).as_posix()))

    if missing:
        raise FileNotFoundError(f"Release manifest missing required files: {missing}")

    return files


def _write_sha256_sums(out_dir: Path) -> Path:
    artifacts = sorted(
        p for p in out_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".zip", ".whl", ".gz")
    )
    lines: List[str] = []
    for art in artifacts:
        h = hashlib.sha256()
        with art.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        lines.append(f"{h.hexdigest()}  {art.name}")
    sums_path = out_dir / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sums_path


def create_release_package(
    *,
    version: Optional[str] = None,
    out_dir: Optional[Path] = None,
    with_python_dist: bool = False,
    check_only: bool = False,
) -> Optional[Path]:
    ver = (version or read_package_version()).lstrip("v").strip()
    files_to_pack = collect_arcgis_bundle_files()
    readme_text = _render_bundle_readme(ver)

    if check_only:
        print(
            f"Release manifest check PASSED for v{ver}: "
            f"{len(files_to_pack) + 1} files verified (zero missing entries)."
        )
        return None

    dest_dir = Path(out_dir) if out_dir else (REPO_ROOT / "dist")
    dest_dir.mkdir(parents=True, exist_ok=True)

    root_folder = f"RiverAnalysisTool-v{ver}"
    zip_path = dest_dir / f"RiverAnalysisTool-ArcGISPro-v{ver}.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{root_folder}/README.md", readme_text)
        for abs_p, rel_p in files_to_pack:
            zf.write(abs_p, f"{root_folder}/{rel_p}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad:
            raise RuntimeError(f"Release archive failed integrity check on: {bad}")
        total_entries = len(zf.namelist())

    if with_python_dist:
        subprocess.run(
            [sys.executable, "-m", "build", "--outdir", str(dest_dir)],
            cwd=str(REPO_ROOT),
            check=True,
        )

    sums_path = _write_sha256_sums(dest_dir)
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Created {zip_path.name} ({total_entries} files, {size_mb:.2f} MB) + {sums_path.name}")
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Package RiverAnalysisTool ArcGIS Pro & Python releases.")
    parser.add_argument("--version", default=None, help="Release version string (defaults to pyproject.toml).")
    parser.add_argument("--out-dir", default=None, help="Output directory (defaults to dist/).")
    parser.add_argument("--with-python-dist", action="store_true", help="Also build .whl and .tar.gz via python -m build.")
    parser.add_argument("--check", action="store_true", help="Verify manifest files only without creating archives.")
    args = parser.parse_args()

    create_release_package(
        version=args.version,
        out_dir=Path(args.out_dir) if args.out_dir else None,
        with_python_dist=args.with_python_dist,
        check_only=args.check,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
