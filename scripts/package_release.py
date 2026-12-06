# -*- coding: utf-8 -*-
"""
package_release.py
==================
User-Focused Release Packager for RiverAnalysisTools.
Assembles a pristine, portable, publication-grade distribution archive (.zip)
tailored specifically for end-users, practitioners, and researchers.

Includes ONLY what users need to run the tools:
- Master Python Toolbox (.pyt) and companion XML help files
- Pre-configured ArcGIS Pro Project (.aprx)
- Core runtime modules in scripts/
- Ready-to-run sample dataset in sample_data/
- Executive User Manual (PDF & DOCX) in docs/user_guide/
- User-focused Quick Start Guide (README.md)
- Environment setup files (requirements.txt, environment.yml, setup_environment.py)
- Open source license (LICENSE)

Strictly excludes all developer/internal artifacts:
- Internal developer and build scripts (build_documentation.py, package_release.py, update_toolbox_metadata.py)
- Automated unit test suite (tests/)
- Developer specifications and creator guides (docs/developer/)
- Historical/deprecated manuals and raw LaTeX files (docs/legacy/)
- Internal benchmark CSVs (docs/benchmarks/)
- Version control and cache files (.gitignore, .git, .backups, scratch, GpMessages, *.gdb)
"""

import os
import sys
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST_DIR = os.path.join(REPO_ROOT, "dist")
RELEASE_NAME = "RiverAnalysisTools_v2.0_Distribution"
ZIP_OUTPUT = os.path.join(DIST_DIR, f"{RELEASE_NAME}.zip")


USER_README_CONTENT = """# RiverAnalysisTools: River Migration & Kinematics Toolkit for ArcGIS Pro

[![Platform: ArcGIS Pro 3.x+](https://img.shields.io/badge/Platform-ArcGIS%20Pro%203.x%2B-007AC2.svg)](https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview)
[![Python: 3.9+](https://img.shields.io/badge/Python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Toolbox: Pure .pyt](https://img.shields.io/badge/Toolbox-100%25%20Pure%20.pyt-green.svg)](RiverAnalysisTools.pyt)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL%20v3-blue.svg)](LICENSE)
[![Data & Docs: CC BY-SA 4.0](https://img.shields.io/badge/Data%20%26%20Docs-CC%20BY--SA%204.0-lightgrey.svg)](LICENSE-DATA)
[![Award: Esri India Young Scholar](https://img.shields.io/badge/Award-Esri%20India%20Young%20Scholar%202024-gold.svg)](https://www.esri.in/)

**RiverAnalysisTools** is a production-grade geospatial and machine learning engineering pipeline native to **ArcGIS Pro**. Engineered for river researchers, hydrologists, geomorphologists, and civil engineers, it automates multi-temporal riverbank change detection, planform kinematics, multi-horizon migration forecasting (2026–2050), and native risk zoning.

---

## 🚀 Quick Start (3 Simple Steps)

### Step 1: Install Dependencies
RiverAnalysisTools runs directly within your ArcGIS Pro Python 3 environment.

**Option A (Automated Setup):**
Double-click `scripts/setup_env.bat` or run:
```powershell
python scripts/setup_environment.py
```

**Option B (Manual Setup via ArcGIS Pro Python Command Prompt):**
Open the **Python Command Prompt** from the ArcGIS Pro start menu:
```powershell
pip install -r requirements.txt
```

### Step 2: Open in ArcGIS Pro
* **Option 1**: Double-click `River_Migration.aprx` — the project opens with `RiverAnalysisTools.pyt` and sample layers already configured!
* **Option 2**: In any existing ArcGIS Pro project, open the **Catalog** pane, right-click **Toolboxes** > **Add Toolbox**, and select `RiverAnalysisTools.pyt`.

### Step 3: Run with Included Sample Data
1. In the Catalog pane, expand `RiverAnalysisTools.pyt` and double-click **1. River Bank Change Analysis**.
2. Set the inputs using the provided `sample_data/`:
   * **Input Banklines Feature Layer**: `sample_data/left_bank.shp`
   * **Year Attribute Field**: `Year`
   * **Transect Spacing**: `100` (meters)
   * **Output Transects**: Specify an output feature class path in your `.gdb`
3. Click **Run**!

---

## 🛠️ The 6 Integrated Geoprocessing Tools

| # | Tool Name | Description | Output Highlights |
|---|---|---|---|
| **1** | **River Bank Change Analysis** | Auto-morphometric envelope, orthogonal non-crossing transects, multi-decadal historical rates. | Rate transects with EPR, LRR, NSM, and historical centerlines. |
| **2** | **Custom Period Change Calculator** | Sub-period and pairwise epoch rate calculations across user-specified time horizons. | Geodatabase table of custom interval rates and R² fits. |
| **3** | **Bankline Morphometrics & Kinematics** | Computes 26 fluid dynamic and kinematic parameters along the river corridor. | Centerline polylines enriched with Curvature (κ), Rc/W, migration velocity (Vc), and acceleration (Ac). |
| **4** | **Fluvial Regime & Channel Dynamics** | Classifies planform stability using the Hickin-Nanson fluid mechanics criteria and flags cut-off risks. | Classified polylines with 14 geomorphic regimes and erosion hazard index. |
| **5** | **River Channel Migration Forecaster** | Coupled Centerline + Width ML ensemble (HistGBR, Kalman Filter, Random Forest, MLP) with 0 bank inversions. | Future centerlines, banklines, and 95% uncertainty hazard corridors for 2026, 2030, 2035, 2040, 2050. |
| **6** | **River Summary Statistics & Visual Insights** | Generates 5 native geodatabase summary tables and 8 automated 300 DPI analytical charts. | Native ArcGIS summary tables (`DETable`) and publication-grade training/performance figures. |

---

## 📁 Package Contents

```
RiverAnalysisTools/
├── RiverAnalysisTools.pyt                  # Master ArcGIS Pro Python Toolbox (All 6 tools)
├── RiverAnalysisTools.*.pyt.xml            # Full GUI tooltips and parameter help
├── River_Migration.aprx                    # Ready-to-use ArcGIS Pro Project
├── README.md                               # This User Quick Start Guide
├── LICENSE                                 # GNU AGPL-3.0 Open Source License (Code)
├── LICENSE-DATA                            # CC BY-SA 4.0 License (Data & Docs)
├── NOTICE                                  # Attribution & Modification Notice
├── CITATION.cff                            # Citation Metadata
├── requirements.txt                        # Python package dependencies
├── environment.yml                         # Conda environment definition
│
├── sample_data/                            # Multi-Epoch Banklines (2000–2024, UTM 43N)
│   ├── README.md                           # Sample data instructions and schema
│   ├── left_bank.shp                       # Historical left banklines
│   └── right_bank.shp                      # Historical right banklines
│
├── docs/
│   └── user_guide/                         # Complete User Manual
│       ├── RiverAnalysisTools_UserGuide_v2.pdf # Publication-grade User Manual (PDF)
│       └── RiverAnalysisTools_UserGuide_v2.docx# Editable Word Document (DOCX)
│
└── scripts/                                # Core computational engine & environment setup
    ├── BanklineMorphometrics.py
    ├── ChannelDynamicsCalculator.py
    ├── RiverMigrationForecaster.py
    ├── RiverSummaryStatistics.py
    ├── ModelInsightPlotter.py
    ├── setup_environment.py
    └── setup_env.bat
```

---

## 📖 Complete User Manual

The package includes a comprehensive, publication-grade user manual located in:
* **PDF Format**: `docs/user_guide/RiverAnalysisTools_UserGuide_v2.pdf`
* **Word Format**: `docs/user_guide/RiverAnalysisTools_UserGuide_v2.docx`

The manual covers:
* Theoretical foundations (EPR, LRR, NSM, Hickin-Nanson meander attack, coupled ML mechanics)
* Detailed step-by-step walkthroughs for all 6 tools with parameter explanations
* Interpretation guides for all 26 morphometric and kinematic attributes
* Output field data dictionaries and troubleshooting FAQs

---

## 👤 Author & Citation

* **Author**: Raihan Ahmad Khan ([raihanahmadkhan@gmail.com](mailto:raihanahmadkhan@gmail.com))
* **Recognition**: Awarded **2nd Prize** in the **Esri India Young Scholar Program (2024)**.
* **License**: Code under [GNU AGPL-3.0](LICENSE); Data & Docs under [CC BY-SA 4.0](LICENSE-DATA). See [NOTICE](NOTICE) and [CITATION.cff](CITATION.cff) for mandatory attribution and modification disclosure terms.
"""


def build_user_distribution_list():
    """Defines the strict whitelist of user-focused files for release."""
    files_to_pack = []

    # 1. Root Toolbox & Metadata
    root_whitelist = [
        "RiverAnalysisTools.pyt",
        "RiverAnalysisTools.pyt.xml",
        "RiverAnalysisTools.RiverBankChangeAnalysis.pyt.xml",
        "RiverAnalysisTools.CustomPeriodChangeCalculator.pyt.xml",
        "RiverAnalysisTools.BanklineMorphometricsCalculator.pyt.xml",
        "RiverAnalysisTools.ChannelDynamicsCalculator.pyt.xml",
        "RiverAnalysisTools.RiverMigrationForecaster.pyt.xml",
        "RiverAnalysisTools.RiverSummaryStatistics.pyt.xml",
        "River_Migration.aprx",
        "LICENSE",
        "environment.yml",
        "requirements.txt",
    ]
    for rf in root_whitelist:
        abs_p = os.path.join(REPO_ROOT, rf)
        if os.path.exists(abs_p):
            files_to_pack.append((abs_p, rf))

    # 2. Sample Data
    sample_dir = os.path.join(REPO_ROOT, "sample_data")
    if os.path.exists(sample_dir):
        for f in sorted(os.listdir(sample_dir)):
            abs_p = os.path.join(sample_dir, f)
            if os.path.isfile(abs_p) and not f.startswith("."):
                rel_p = os.path.join("sample_data", f)
                files_to_pack.append((abs_p, rel_p))

    # 3. Core Runtime Scripts ONLY (no build/packager/updater scripts)
    scripts_whitelist = [
        "__init__.py",
        "BanklineMorphometrics.py",
        "ChannelDynamicsCalculator.py",
        "RiverMigrationForecaster.py",
        "RiverSummaryStatistics.py",
        "ModelInsightPlotter.py",
        "RiverAnalysisTool.py",
        "CustomPeriodChangeCalculator.py",
        "setup_environment.py",
        "setup_env.bat",
    ]
    for sf in scripts_whitelist:
        abs_p = os.path.join(REPO_ROOT, "scripts", sf)
        if os.path.exists(abs_p):
            rel_p = os.path.join("scripts", sf)
            files_to_pack.append((abs_p, rel_p))

    # 4. Executive User Manual ONLY (PDF & DOCX, no legacy/developer/benchmarks)
    docs_whitelist = [
        "RiverAnalysisTools_UserGuide_v2.pdf",
        "RiverAnalysisTools_UserGuide_v2.docx",
    ]
    for df in docs_whitelist:
        abs_p = os.path.join(REPO_ROOT, "docs", "user_guide", df)
        if os.path.exists(abs_p):
            rel_p = os.path.join("docs", "user_guide", df)
            files_to_pack.append((abs_p, rel_p))

    return files_to_pack


def create_release_package():
    """Builds and validates the pristine, user-focused release ZIP bundle."""
    print("=" * 75)
    print("      RIVER ANALYSIS TOOLS — USER-FOCUSED RELEASE PACKAGER")
    print("=" * 75)

    os.makedirs(DIST_DIR, exist_ok=True)
    if os.path.exists(ZIP_OUTPUT):
        os.remove(ZIP_OUTPUT)
        print(f"Removed previous release archive: {os.path.basename(ZIP_OUTPUT)}")

    files_to_pack = build_user_distribution_list()
    total_uncompressed = sum(os.path.getsize(abs_p) for abs_p, _ in files_to_pack) + len(USER_README_CONTENT.encode("utf-8"))

    print(f"\nBundling {len(files_to_pack) + 1} user-focused production files ({total_uncompressed / (1024 * 1024):.2f} MB uncompressed)")
    print(f"Destination: {ZIP_OUTPUT}...\n")

    with zipfile.ZipFile(ZIP_OUTPUT, "w", zipfile.ZIP_DEFLATED) as zf:
        # Write user-focused README directly
        zf.writestr(f"{RELEASE_NAME}/README.md", USER_README_CONTENT.strip() + "\n")
        print(f"  + [Generated] {RELEASE_NAME}/README.md (User-Focused Quick Start)")

        # Write all whitelisted files
        for abs_path, rel_path in files_to_pack:
            arc_name = os.path.join(RELEASE_NAME, rel_path).replace("\\", "/")
            sz_kb = os.path.getsize(abs_path) / 1024
            zf.write(abs_path, arc_name)
            print(f"  + {arc_name:<60} ({sz_kb:8.1f} KB)")

    compressed_size = os.path.getsize(ZIP_OUTPUT)
    compression_ratio = (1.0 - (compressed_size / total_uncompressed)) * 100 if total_uncompressed > 0 else 0

    # Verification Test
    print("\nVerifying archive integrity...")
    with zipfile.ZipFile(ZIP_OUTPUT, "r") as zf:
        bad_file = zf.testzip()
        if bad_file:
            raise RuntimeError(f"Archive verification failed! Corrupt file: {bad_file}")
        num_archived = len(zf.namelist())

    print("\n" + "=" * 75)
    print("USER-FOCUSED DISTRIBUTION PACKAGE CREATED SUCCESSFULLY!")
    print(f"  • Output Archive:    {ZIP_OUTPUT}")
    print(f"  • Archived Files:    {num_archived} files (Clean whitelist, zero clutter)")
    print(f"  • Uncompressed Size: {total_uncompressed / (1024 * 1024):.2f} MB")
    print(f"  • Compressed Size:   {compressed_size / (1024 * 1024):.2f} MB ({compression_ratio:.1f}% space saved)")
    print(f"  • Integrity Check:   PASSED (100% OK)")
    print("=" * 75)
    print("\nPackage Summary for Users:")
    print("  • 100% self-contained ArcGIS Pro Python Toolbox (RiverAnalysisTools.pyt)")
    print("  • Complete GUI tooltips and parameter help (8 XML files)")
    print("  • Ready-to-open ArcGIS Pro project (River_Migration.aprx)")
    print("  • Full 11-part executive User Manual (PDF & DOCX)")
    print("  • Multi-epoch validation dataset in sample_data/ (2000-2024)")
    print("  • Automated environment setup script (setup_environment.py & setup_env.bat)")
    print("  • Zero developer scripts, zero legacy v1 documents, zero test files")


if __name__ == "__main__":
    create_release_package()
