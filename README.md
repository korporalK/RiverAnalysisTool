# RiverAnalysisTools: Geospatial Fluvial Kinematics & Machine Learning Forecasting Pipeline

[![Platform: ArcGIS Pro 3.x+](https://img.shields.io/badge/Platform-ArcGIS%20Pro%203.x%2B-007AC2.svg)](https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview)
[![Python: 3.9+](https://img.shields.io/badge/Python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Toolbox: Pure .pyt](https://img.shields.io/badge/Toolbox-100%25%20Pure%20.pyt-green.svg)](RiverAnalysisTools.pyt)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Award: Esri India Young Scholar](https://img.shields.io/badge/Award-Esri%20India%20Young%20Scholar%202024-gold.svg)](https://www.esri.in/)

**RiverAnalysisTools** is an open-source, production-grade geospatial and machine learning engineering pipeline native to **ArcGIS Pro**. It is engineered specifically for fluvial geomorphologists, hydraulic modelers, flood hazard planners, and civil infrastructure engineers analyzing multi-temporal riverbank migration, planform kinematics, channel widths, and multi-horizon forward projections.

---

## 🌊 Core Capabilities & Highlights

* **Automated Satellite-to-Bankline Extraction Engine (Tool 0)**: Transforms raw multi-spectral satellite imagery (Sentinel-2 L2A & Landsat 8/9 OLI) across multi-thousand-kilometer corridors (e.g. 2,010 km Ganga Corridor) into topologically verified, knot-free Left and Right banklines through a 9-stage geomorphic pipeline.
* **100% Self-Contained Geospatial Engine**: Zero reliance on external elevation DEMs, stream gauges, or satellite rainfall rasters. All fluid dynamic momentum, cross-sectional expansion, and boundary shear stress proxies are derived purely from multi-temporal planform geometry.
* **Coupled Centerline + Width ML Engine (Zero Bank Inversions)**: Rather than forecasting Left and Right banks independently (which causes fatal channel inversions where banks cross each other), the forecaster predicts **Centerline Lateral Displacement ($\Delta C$)** and **Active Channel Width ($W_{\text{pred}} > 0$)**, mathematically guaranteeing that banklines never invert.
* **Autonomous Hydrodynamic Law Discovery**: In data-driven benchmarks, the ML ensemble autonomously rediscovers the classic **Hickin-Nanson (1984)** fluid mechanics law, identifying maximum outer-bank shear stress at $R_c / W \approx 2.5 - 3.2$.
* **Mathematical Topological Guarantees**: Banklines enforce `is_simple == True` via C-GEOS planar graph noding and Dijkstra shortest-path traversal (zero self-intersections or figure-8 knots), non-crossing banks (`LB ∩ RB = ∅`), and strict mutual bank clearance ($\ge 30.0\text{ m}$).
* **Native Geodatabase Standalone Tables (`DETable`)**: Generates 5 native geodatabase tables with descriptive aliases, full statistical distributions (mean, std dev, min, max, percentiles), and native ArcGIS Pro charting support.
* **8 High-Resolution 300 DPI Analytical Figures**: Automatically outputs training loss convergence curves, 9-model comparative benchmarks, 1:1 regression diagnostics, and explainable AI (XAI) feature rankings.
* **100% Pure Python Toolbox (`.pyt`)**: Built with universal cross-platform compatibility, zero binary lock collisions, and clean Git transparency.

---

## 🛠️ System Architecture

```mermaid
flowchart TD
    subgraph Inputs["1. Raw Historical Banklines"]
        LB["Left Bank Multi-Epoch Lines<br/>(sample_data/left_bank.shp)"]
        RB["Right Bank Multi-Epoch Lines<br/>(sample_data/right_bank.shp)"]
    end

    subgraph Tool1["Tool 1: River Bank Change Analysis"]
        BASE["Auto-Smoothed Baseline Offset<br/>(PAEK + Shapely Vector Offset)"]
        TRANS["Orthogonal Non-Crossing Transects<br/>(Decoupled Tangent Guide)"]
        HIST["Historical Rates & Channel Widths<br/>(EPR, LRR, NBM, Annual Widths)"]
    end

    subgraph Tool2["Tool 2: Custom Period Change Calculator"]
        EPOCHS["Sub-Period / Epoch Pairwise Rates<br/>(Consecutive, Baseline-to-Recent, Custom)"]
    end

    subgraph Tool3["Tool 3: Bankline Morphometrics Calculator"]
        MORPH["26 Physical & Kinematic Parameters<br/>(Curvature κ, Rc/W, Sinuosity, V_C, A_C, Momentum Lags)"]
    end

    subgraph Tool4["Tool 4: Fluvial Regime Classifier"]
        REGIME["Geomorphic Dynamics & Hazards<br/>(Hickin-Nanson Law, Neck Cut-offs, Stability Hazard Index)"]
    end

    subgraph Tool5["Tool 5: River Migration Forecaster"]
        ML["Coupled Centerline + Width ML Engine<br/>(HistGBR, Kalman Filter, Random Forest, MLP, Ridge)"]
        HORIZONS["Multi-Horizon Projections (2026–2050)<br/>(Banklines, Centerlines, Channel Polygons)"]
        UNCERT["Dynamic 95% CI Uncertainty Corridors<br/>(Sub-linear Δt^0.22 Scaling & Multi-Tier Setbacks)"]
        BENCH["Native Model Benchmark Table<br/>(Model_Comparative_Benchmark_Metrics)"]
    end

    subgraph Tool6["Tool 6: Summary Statistics & Visual Insights"]
        GDB_TBL["5 Native GDB Standalone Tables<br/>(Rates, Morphometrics, Regimes, Forecasts, Executive)"]
        FIGS["8 High-Resolution 300 DPI Figures<br/>(Loss Curves, Benchmarks, 1:1 Scatter, XAI Rankings)"]
    end

    Inputs --> Tool1
    Tool1 --> Tool2
    Tool1 --> Tool3
    Tool2 --> Tool4
    Tool3 --> Tool4
    Tool3 --> Tool5
    Tool4 --> Tool6
    Tool5 --> Tool6
```

---

## 📁 Repository Directory Structure

```
River_Migration/
├── RiverAnalysisTools.pyt                          <-- Master ArcGIS Pro Python Toolbox (All 6 tools)
├── RiverAnalysisTools.pyt.xml                      <-- Master Toolbox Metadata XML
├── RiverAnalysisTools.*.pyt.xml                    <-- 6 Tool Metadata XMLs (Tooltips & Parameters)
├── River_Migration.aprx                            <-- Pre-configured ArcGIS Pro Project File
├── README.md                                       <-- This Comprehensive Guide
├── LICENSE                                         <-- Apache 2.0 Open Source License
├── environment.yml                                 <-- Conda Environment Specification
├── requirements.txt                                <-- Pip Package Dependency Manifest
├── .gitignore                                      <-- Comprehensive GIS & Python Exclusions
│
├── sample_data/                                    <-- Ready-to-Use Multi-Epoch Banklines (2000–2024)
│   ├── README.md                                   <-- Dataset Guide (UTM 43N, Attributes, Testing)
│   ├── left_bank.shp                               <-- Multi-epoch left bank polyline shapefile
│   └── right_bank.shp                              <-- Multi-epoch right bank polyline shapefile
│
├── scripts/                                        <-- Core Computational Engine & Utilities
│   ├── RiverBodyExtractor.py                       <-- Tool 0: Automated Satellite-to-Bankline Extraction Engine
│   ├── export_intermediate_layers.py               <-- 9-Stage Corridor Pipeline & Difference Layers Exporter
│   ├── RiverAnalysisTool.py                        <-- Tool 1: Migration Rates & Baseline Transects
│   ├── CustomPeriodChangeCalculator.py             <-- Tool 2: Custom Period Calculator
│   ├── BanklineMorphometrics.py                    <-- Tool 3: 26 Morphometrics & Kinematics
│   ├── ChannelDynamicsCalculator.py                <-- Tool 4: Fluvial Regime Classifier
│   ├── RiverMigrationForecaster.py                 <-- Tool 5: Coupled Centerline+Width Forecaster
│   ├── RiverSummaryStatistics.py                   <-- Tool 6: Native Standalone Summary Tables
│   ├── ModelInsightPlotter.py                      <-- Tool 5/6: 300 DPI Analytical Plotter
│   ├── validate_banklines.py                       <-- Dual-Reference Invariant & Deviation Scanner
│   ├── build_documentation.py                      <-- Automated Word/PDF Manual Generator
│   ├── package_release.py                          <-- One-Click Release Distribution Packager
│   ├── setup_environment.py                        <-- Python Environment Setup Utility
│   └── setup_env.bat                               <-- Windows Environment Setup Batch Launcher
│
├── documentation/                                  <-- Publication Manuals & Technical Specifications
│   ├── RiverAnalysisTools_UserGuide_v2.pdf         <-- Executive User Manual (Print-Ready PDF)
│   ├── RiverAnalysisTools_UserGuide_v2.docx        <-- Executive User Manual (Editable Word DOCX)
│   ├── RiverAnalysisTools_UserGuide_v2.md          <-- Master Technical Manual Source (Markdown)
│   ├── FLUVIAL_EXTRACTION_WORKFLOW_AND_HEURISTICS.md <-- Ganga Bankline Extraction Engine Specification
│   ├── UNIFIED_FLUVIAL_ARCHITECTURE.md             <-- The Four Fluvial Pillars & Unified Contract
│   ├── convert_user_guide.py                       <-- Reusable Document Builder Script
│   ├── figures/                                    <-- High-Resolution Analytical Charts & Verification Proofs
│   ├── benchmarks/                                 <-- Empirical Model Benchmarks & Scaling Curves
│   ├── developer/                                  <-- Developer Specifications & Architecture
│   └── legacy/                                     <-- Historical v1 Documents & LaTeX Source
│
├── dev_tools/                                      <-- Advanced Diagnostic, Forensic & Inspection Tools
│   ├── diagnose_*.py                               <-- Reach-specific geomorphic anomaly diagnostic tools
│   ├── inspect_*.py                                <-- Stationing & topological cross-section inspection suites
│   ├── plot_*.py                                   <-- Analytical reach & comparison plotting scripts
│   └── test_*.py                                   <-- Algorithmic prototype & bridge validation scripts
│
├── scratch/                                        <-- Consolidated Scratch Directory
│   ├── scratch_*.png                               <-- Diagnostic audit charts & before/after visual proof plots
│   ├── *.tif / *.tfw                               <-- Temporary raster masks, test tiles & DEM validation subsets
│   └── test_*.py                                   <-- One-off scratch scripts & diagnostic snippets
│
├── test/                                           <-- Automated Test Suite & Benchmark Scripts
│   ├── test_*.py                                   <-- 12 Automated Unit Test Modules (74 Tests)
│   ├── run_advanced_experimental_suite.py          <-- 9-Model Benchmark Runner
│   └── analyze_combinations.py                     <-- Parameter Sensitivity Suite
│
└── dist/                                           <-- Packaged Distribution Archives
    └── RiverAnalysisTools_v2.0_Distribution.zip    <-- Portable Release Archive
```

---

## 🚀 Quick Start Guide (3 Simple Steps)

### Step 1: Environment Setup
RiverAnalysisTools requires Python 3.9+ with standard scientific libraries (`numpy`, `scipy`, `scikit-learn`, `shapely`, `matplotlib`, `seaborn`, `python-docx`).

**Option A: Clone ArcGIS Pro Default Environment (Recommended)**
Open the **Python Command Prompt** from your ArcGIS Pro start menu:
```powershell
# Clone the default arcgispro-py3 environment
conda create --name river-tools --clone arcgispro-py3 --yes
activate river-tools

# Install additional analytical dependencies
pip install -r requirements.txt
```

**Option B: Automated Setup Script**
Run the automated environment installer:
```powershell
python scripts/setup_environment.py
```

### Step 2: Open in ArcGIS Pro
1. Launch **ArcGIS Pro**.
2. In the **Catalog** pane, right-click **Toolboxes** > **Add Toolbox**.
3. Select [`RiverAnalysisTools.pyt`](RiverAnalysisTools.pyt) from this directory.
*(Alternatively, simply open `River_Migration.aprx` which already has the toolbox linked!)*

### Step 3: Run with Sample Data
1. Expand `RiverAnalysisTools.pyt` and open **1. River Bank Change Analysis**.
2. Configure parameters using the provided `sample_data/`:
   * **Left Bank**: `sample_data/left_bank.shp`
   * **Right Bank**: `sample_data/right_bank.shp`
   * **Date Field**: `Year`
   * **Transect Spacing**: `100` meters
   * **Output Workspace**: Your local `.gdb`
3. Click **Run**!

---

## 📖 Comprehensive Documentation

| Document | Format | Description |
| :--- | :---: | :--- |
| **[RiverAnalysisTools User Guide (v2.0)](documentation/RiverAnalysisTools_UserGuide_v2.pdf)** | **PDF** | Complete 11-part executive engineering manual & forensic interpretation handbook. |
| **[RiverAnalysisTools User Guide (v2.0)](documentation/RiverAnalysisTools_UserGuide_v2.docx)** | **DOCX** | Full Microsoft Word publication document with corporate styling. |
| **[Master Markdown Guide](documentation/RiverAnalysisTools_UserGuide_v2.md)** | **MD** | Raw technical reference markdown source. |

To rebuild the Word and PDF documents at any time, run:
```powershell
python scripts/build_documentation.py
```

---

## 📦 User-Focused Distribution Packaging

To generate a pristine, standalone, and shareable release ZIP tailored specifically for end-users, run:
```powershell
python scripts/package_release.py
```
This automatically produces `dist/RiverAnalysisTools_v2.0_Distribution.zip` (~5.5 MB), which bundles:
* **The Master ArcGIS Pro Python Toolbox** (`RiverAnalysisTools.pyt`) + 8 complete XML metadata files.
* **Pre-configured ArcGIS Pro Project** (`River_Migration.aprx`) ready for immediate execution.
* **Multi-epoch validation dataset** in `sample_data/` with clear setup instructions.
* **Full Executive User Manual** in `documentation/` (`RiverAnalysisTools_UserGuide_v2.pdf` and `.docx`).
* **Clean User Quick Start Guide** (`README.md`) and environment installers (`requirements.txt`, `environment.yml`).

All internal developer utilities (`package_release.py`, `build_documentation.py`, `update_toolbox_metadata.py`), automated test suites (`test/`), internal benchmarks, and legacy v1 documents are **strictly excluded** from the distribution package.

---

## 🧪 Automated Testing
All core algorithms, kinematic equations, and parameter validators are covered by automated unit tests:
```powershell
python -m unittest discover -s test -p "test_*.py"
```
*Current Status*: **74 passed, 0 failed (100% pass rate)**.

---

## 👤 Author & Acknowledgments
* **Author**: Raihan Ahmad Khan ([raihanahmadkhan@gmail.com](mailto:raihanahmadkhan@gmail.com)) | Aadil Hamid Ganie ([aadilhamid3079@gmail.com](mailto:aadilhamid3079@gmail.com))
* **Recognition**: Awarded **2nd Prize** in the **Esri India Young Scholar Program (2024)**.
* **License**: [Apache 2.0 Open Source License](LICENSE).
