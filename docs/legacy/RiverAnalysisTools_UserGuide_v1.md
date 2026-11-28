# RiverAnalysisTools: Comprehensive User & Reference Manual

**Version 2.0 (Updated September 2026)**  
**Author:** Raihan Ahmad Khan (`raihanahmadkhan@gmail.com`) — *River Migration Toolkit*  
**Platform:** ArcGIS Pro 3.x+ / Python 3.9+ (`arcgispro-py3` conda environment)  
**Toolbox Architecture:** `RiverAnalysisTools.pyt` (Pure Python Toolbox — `.atbx` deprecated and removed)

---

## Table of Contents
1. [Part 1: Overview & Architectural Philosophy](#part-1-overview--architectural-philosophy)
2. [Part 2: Quick Start Guide (End-to-End in 15 Minutes)](#part-2-quick-start-guide-end-to-end-in-15-minutes)
3. [Part 3: Installation, Dependencies & Environment Setup](#part-3-installation-dependencies--environment-setup)
4. [Part 4: Data Preparation & Digitizing Standards](#part-4-data-preparation--digitizing-standards)
5. [Part 5: Exhaustive Tool Reference & Parameter Guide](#part-5-exhaustive-tool-reference--parameter-guide)
   - [Tool 1: River Bank Change Analysis](#tool-1-river-bank-change-analysis)
   - [Tool 2: Custom Period Change Calculator](#tool-2-custom-period-change-calculator)
   - [Tool 3: Bankline Morphometrics & Kinematics Calculator](#tool-3-bankline-morphometrics--kinematics-calculator)
   - [Tool 4: Fluvial Regime & Channel Dynamics Classifier](#tool-4-fluvial-regime--channel-dynamics-classifier)
   - [Tool 5: River Channel Migration Forecaster](#tool-5-river-channel-migration-forecaster)
   - [Tool 6: River Summary Statistics & Visual Insights Generator](#tool-6-river-summary-statistics--visual-insights-generator)
6. [Part 6: Deep Dive into Core Scientific Techniques](#part-6-deep-dive-into-core-scientific-techniques)
   - [6.1 Baseline Geometry & Non-Crossing Orthogonal Transects](#61-baseline-geometry--non-crossing-orthogonal-transects)
   - [6.2 The 26 Bankline Morphometrics & Kinematics](#62-the-26-bankline-morphometrics--kinematics)
   - [6.3 Fluvial Regimes, Hickin-Nanson Law & Stability Hazards](#63-fluvial-regimes-hickin-nanson-law--stability-hazards)
   - [6.4 Coupled Centerline + Width ML Formulation (Zero Inversions)](#64-coupled-centerline--width-ml-formulation-zero-inversions)
   - [6.5 9-Model Benchmark Suite & Kinematic Kalman Filtering](#65-9-model-benchmark-suite--kinematic-kalman-filtering)
   - [6.6 Dynamic Sub-Linear Error Scaling & 95% CI Uncertainty Corridors](#66-dynamic-sub-linear-error-scaling--95-ci-uncertainty-corridors)
   - [6.7 Multi-Tier Planning Risk Zoning (2050 Civil Setback Limits)](#67-multi-tier-planning-risk-zoning-2050-civil-setback-limits)
   - [6.8 Native Geodatabase Standalone Tables vs. CSV Exports](#68-native-geodatabase-standalone-tables-vs-csv-exports)
   - [6.9 Automated 300 DPI Model Performance Insights Gallery](#69-automated-300-dpi-model-performance-insights-gallery)
7. [Part 7: Visualization, Symbology & Cartographic Standards](#part-7-visualization-symbology--cartographic-standards)
8. [Part 8: Geomorphic Interpretation & Diagnostic Workflows](#part-8-geomorphic-interpretation--diagnostic-workflows)
9. [Part 9: Troubleshooting, FAQ & Best Practices](#part-9-troubleshooting-faq--best-practices)
10. [Part 10: Complete Data Dictionary of All Output Fields](#part-10-complete-data-dictionary-of-all-output-fields)
11. [Part 11: Scientific Glossary of Terms](#part-11-scientific-glossary-of-terms)

---

## Part 1: Overview & Architectural Philosophy

The **River Analysis Toolset (RiverAnalysisTools)** is a comprehensive, production-grade geospatial engineering pipeline designed specifically for **fluvial geomorphologists, hydraulic modelers, flood hazard planners, and civil infrastructure engineers**.

Originally conceptualized in 2024 and awarded 2nd prize in the **Esri India Young Scholar Program**, the toolset has evolved into a state-of-the-art machine learning, hydrodynamic kinematic, and geostatistical framework native to **ArcGIS Pro**.

```mermaid
flowchart TD
    subgraph Inputs["1. Raw Historical Banklines"]
        LB["Left Bank Multi-Epoch Lines<br/>(Upstream to Downstream)"]
        RB["Right Bank Multi-Epoch Lines<br/>(Upstream to Downstream)"]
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

### Core Architectural Principles
1. **100% Self-Contained Geospatial Workflow**: Strictly zero requirement for external DEM elevation grids, satellite precipitation rasters, soil erodibility rasters, or stream gauge discharge records. All fluid dynamic momentum, cross-sectional expansion, and shear stress proxies are derived purely from multi-temporal planform geometry.
2. **Coupled Target Formulation (Zero Bank Inversions)**: Rather than forecasting Left and Right banks independently (which causes fatal channel inversions where banks cross each other), the forecaster predicts **Centerline Lateral Displacement ($\Delta C$)** and **Active Channel Width ($W_{\text{pred}} > 0$)**, mathematically guaranteeing that Left and Right banklines can never invert.
3. **Native ArcGIS Geodatabase Architecture**: All outputs are generated directly inside your File Geodatabase (`.gdb`) as native Feature Classes and native Standalone Tables (`DETable`). They appear immediately in the ArcGIS Pro Contents and Catalog panes, support native Pro charting (bar charts, line graphs, scatter plots), and maintain strict ESRI field data types (`DOUBLE`, `TEXT`, `LONG`).
4. **Exclusive Python Toolbox (`.pyt`) Architecture**: The toolkit is built and maintained exclusively as **`RiverAnalysisTools.pyt`**, completely retiring the legacy `.atbx` format:
   - **Version Control & Transparency**: `.pyt` files are 100% human-readable Python code, enabling clean Git versioning, pull request diffs, and direct script auditing.
   - **Zero Lock Collisions**: Eliminates internal zip corruption and schema lock collisions that often afflict compiled `.atbx` packages when used across multi-user network shares.
   - **Universal ArcGIS Pro Compatibility**: Runs seamlessly across all ArcGIS Pro 3.x releases without binary version mismatches.

---

## Part 2: Quick Start Guide (End-to-End in 15 Minutes)

Follow this rapid workflow to process raw banklines and generate multi-decadal forecasts and summary tables:

### Step 1: Add the Toolbox to ArcGIS Pro
1. Open ArcGIS Pro. In the **Catalog pane**, expand **Project**, right-click **Toolboxes**, and click **Add Toolbox**.
2. Browse to your project directory and select **`RiverAnalysisTools.pyt`**.
3. Expand the toolbox to view all 6 tools.

### Step 2: Run Tool 1 (River Bank Change Analysis)
* **Input Left Bank**: Your historical Left Bank feature class (e.g., `LB_MERGE2000_24_SimplifyLine_500mrcb`).
* **Input Right Bank**: Your historical Right Bank feature class (e.g., `RB_MERGE2000_24_SimplifyLine_500mrcb`).
* **Date Field**: `DSAS_date` (or Year field).
* **Transect Spacing**: `100 Meters`.
* **Output Transects**: `.../Banklines.gdb/river_change_statistics`.
* Click **Run**. Generates orthogonal non-crossing transects and foundational EPR, LRR, and NBM statistics.

### Step 3: Run Tool 3 (Bankline Morphometrics Calculator)
* **Input Transects**: Select `river_change_statistics` from Step 2.
* **Input Intersects**: Select the `intersects` layer from Step 2.
* **Input Baseline**: Select the `baseline` layer from Step 2.
* Click **Run**. Appends 26 hydrodynamic and kinematic metrics directly to your transects table.

### Step 4: Run Tool 4 (Fluvial Regime Classifier)
* **Input Transects**: Select the enriched transects layer.
* **Period Mode**: `All Available NBM Periods` (or `All Consecutive Periods`).
* Click **Run**. Appends geomorphic classifications, meander cut-off threat flags, and the composite `Bank_Stability_Hazard_Index`.

### Step 5: Run Tool 5 (River Channel Migration Forecaster)
* **Input Transects**: Select the enriched transects.
* **Forecast Horizons**: `2026;2030;2035;2040;2050`.
* **Predictive Model**: `Gradient Boosting (HistGBR)`.
* **Output Forecast Banklines**: `.../Banklines.gdb/Forecast_Banklines_2026_2050`.
* **Output Uncertainty Corridors**: `.../Banklines.gdb/Forecast_Uncertainty_Corridors`.
* **Output Benchmark Metrics Table**: `.../Banklines.gdb/Model_Comparative_Benchmark_Metrics`.
* **Output Insights Folder**: `.../Model_Performance_Insights`.
* Click **Run**. Produces future banklines, centerlines, channel polygons, dynamic 95% CI corridors, 3-tier risk zones, and 8 high-res analytical figures.

### Step 6: Run Tool 6 (River Summary Statistics & Visual Insights)
* **Input Transects**: Select the fully enriched transects.
* **Target Geodatabase**: `.../Banklines.gdb`.
* **Output CSV Folder (Optional Export)**: `.../summary_statistics`.
* Click **Run**. Compiles all 5 publication-ready standalone tables directly into your geodatabase.

---

## Part 3: Installation, Dependencies & Environment Setup

The toolkit runs within the standard ArcGIS Pro Python 3 environment (`arcgispro-py3` or any clone thereof).

### System Requirements
* **ArcGIS Pro**: Version 3.0, 3.1, 3.2, 3.3, or 3.4+.
* **Operating System**: Windows 10 / 11 / Windows Server (64-bit).
* **Python Version**: Python 3.9, 3.10, or 3.11 (included with ArcGIS Pro).
* **Required Scientific Libraries**:
  - `numpy` (v1.22+)
  - `scipy` (v1.8+)
  - `pandas` (v1.4+)
  - `scikit-learn` (v1.0+)
  - `matplotlib` (v3.5+)
  - `arcpy` (provided natively with ArcGIS Pro)

### Verifying or Cloning Your ArcGIS Pro Python Environment
1. In ArcGIS Pro, navigate to **Project** > **Package Manager**.
2. If your active environment is locked (the default `arcgispro-py3`), click **Manage Environments**, then click **Clone** next to `arcgispro-py3`.
3. Name your clone `arcgispro-py3-river` and click **OK**.
4. Once cloned and activated, verify that `scikit-learn`, `scipy`, `pandas`, and `matplotlib` are installed. (These are included by default in all modern ArcGIS Pro distributions).

---

## Part 4: Data Preparation & Digitizing Standards

Strict adherence to data preparation rules guarantees mathematically valid transects and accurate machine learning training matrices.

### 1. Digitizing Flow Direction (Upstream to Downstream)
* **Critical Requirement**: All polyline banklines **must** be digitized following the direction of streamflow (from upstream headwaters to downstream outlet).
* **Why This Matters**: The automated baseline generator computes lateral normal vectors using the polyline vertex sequence. If a bankline is digitized backwards (downstream to upstream), the baseline will be generated on the wrong side of the valley, and transect normal vectors will point backwards.
* **How to Check in ArcGIS Pro**: Symbologize your bankline layer with an arrow symbol to inspect vertex order. If inverted, use the **Flip Line** geoprocessing tool.

### 2. Standardized Definition of Left vs. Right Bank
* Following international fluvial standards, bank orientation is defined looking **downstream** along the direction of flow:
  - **Left Bank (LB)**: The river boundary to the left of an observer looking downstream.
  - **Right Bank (RB)**: The river boundary to the right of an observer looking downstream.

### 3. Projected Coordinate System (PCS) Mandatory
* **Strict Rule**: All input feature classes must be projected in a **Projected Coordinate System (PCS)** that uses linear measurement units (Meters or US Survey Feet), such as UTM (e.g., *WGS 1984 UTM Zone 45N*).
* **Prohibited**: Geographic Coordinate Systems (GCS) using angular units (Decimal Degrees / Lat-Long) are strictly prohibited because Euclidean distance and curvature calculations are mathematically invalid on spherical degree units.

### 4. Consistent Date Field Attribution
* Each bankline segment must store its acquisition date in a dedicated attribute field (e.g., `DSAS_date`).
* **Supported Formats**:
  - `YYYY` (e.g., `2000`, `2004`, `2024`)
  - `YYYY-MM-DD` or `YYYY/MM/DD` (e.g., `2024-11-15`)
  - `DD/MM/YYYY` or `MM/DD/YYYY`
  - Native ESRI `Date` attribute fields.

### 5. Baseline Placement & The "No-Crossing" Rule
* The reference baseline must be established far enough inland along the right valley margin that the river channel has **never crossed it** during the entire historical record, and will not cross it during the forecast period.
* Crossing the baseline flips the sign of distance measurements, leading to mathematical discontinuity.

---

## Part 5: Exhaustive Tool Reference & Parameter Guide

---

### Tool 1: River Bank Change Analysis
**Internal Name:** `RiverBankChangeAnalysis`  
**Purpose:** Foundational geometry generator. Extracts an adaptive macro-valley baseline, casts orthogonal non-crossing transects across the river reach, intersects all historical bankline epochs, and calculates multi-decadal erosion rates and channel widths.

#### Parameters
| Parameter Display Name | Name | Type | Direction | Requirement | Default | Description & Technical Rationale |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Input Left Bank Feature Class** | `input_left_bank` | GPFeatureLayer | Input | Required | None | Polyline layer containing historical Left Bank survey lines digitized upstream to downstream. |
| **Input Right Bank Feature Class** | `input_right_bank` | GPFeatureLayer | Input | Required | None | Polyline layer containing historical Right Bank survey lines digitized upstream to downstream. Used as seed for automatic baseline offset. |
| **Date Field** | `date_field` | GPString | Input | Required | `DSAS_date` | Field storing survey date or year. Auto-populates from input layer fields. |
| **Transect Spacing** | `transect_spacing` | GPLinearUnit | Input | Required | `100 Meters` | Distance interval along the baseline between adjacent orthogonal measurement transects. |
| **Output Baseline** | `output_baseline` | DEFeatureClass | Output | Optional | None | Optional polyline feature class saving the generated macro-valley reference baseline. |
| **Output Transects Feature Class** | `output_transects` | DEFeatureClass | Output | Required | None | Primary polyline output containing measurement transects populated with historical EPR, LRR, NBM, and annual widths. |
| **Output Intersection Points** | `output_intersects` | DEFeatureClass | Output | Optional | None | Point feature class storing every geometric intersection between transects and banklines. |

#### Generated Primary Fields
* `TransectID`: Sequential integer identifier (1 to $N$) ordered from upstream to downstream chainage.
* `EPR_L_m_yr` / `EPR_R_m_yr`: End Point Rate (meters/year) for Left and Right banks:
  $$\text{EPR} = \frac{D_{\text{recent}} - D_{\text{earliest}}}{t_{\text{recent}} - t_{\text{earliest}}}$$
* `LRR_L_m_yr` / `LRR_R_m_yr`: Linear Regression Rate (meters/year), representing the least-squares slope through all survey dates.
* `LRR_L_R2` / `LRR_R_R2`: Coefficient of determination ($R^2 \in [0, 1]$) indicating trajectory linearity.
* `NBM_{Start}_{End}_L_m` / `NBM_{Start}_{End}_R_m`: Net Bankline Movement (meters) over the multi-decadal baseline period.
* `Width_{Year}_m`: Measured active channel width at each transect for each survey year.

---

### Tool 2: Custom Period Change Calculator
**Internal Name:** `CustomPeriodChangeCalculator`  
**Purpose:** Calculates interval-specific migration rates and net movements for custom historical sub-periods, consecutive step-by-step epochs, or pairwise dates without re-generating transect geometries.

#### Parameters
| Parameter Display Name | Name | Type | Direction | Requirement | Default | Description & Technical Rationale |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Input Transects Feature Class** | `input_transects` | GPFeatureLayer | Input | Required | None | Polyline transect layer from Tool 1 containing baseline attributes and `TransectID`. |
| **Input Intersection Points** | `input_intersects` | GPFeatureLayer | Input | Required | None | Intersection points layer produced by Tool 1 containing date and bank side attribution. |
| **Date Field in Intersects** | `date_field` | GPString | Input | Required | `DSAS_date` | Attribute column storing survey date or year. |
| **Period Selection Mode** | `period_mode` | GPString | Input | Required | `All Available NBM Periods` | Selection mode: `All Available NBM Periods`, `All Consecutive Periods`, `All Historical to Most Recent`, `All Pairwise Combinations`, or `Custom Selection`. |
| **Custom Period Combinations** | `custom_periods` | GPValueTable | Input | Optional | None | Table defining Start Date and End Date pairs for custom interval calculations. |

#### Generated Primary Fields
* `NBM_{Start}_{End}_L_m` / `NBM_{Start}_{End}_R_m`: Net Bank Movement for the specific sub-period.
* `EPR_{Start}_{End}_L_m_yr` / `EPR_{Start}_{End}_R_m_yr`: Annual migration rate for the specific sub-period.

---

### Tool 3: Bankline Morphometrics & Kinematics Calculator
**Internal Name:** `BanklineMorphometricsCalculator`  
**Purpose:** Computes an expanded suite of 26 physical, hydrodynamic, and kinematic parameters per transect: Menger curvature ($\kappa$), circumscribed bend radius ($R_c$), Hickin-Nanson ratio ($R_c/W$), lateral velocity ($V_C$), acceleration ($A_C$), upstream momentum advection lags, sinuosity, and meander neck cut-off proximity.

#### Parameters
| Parameter Display Name | Name | Type | Direction | Requirement | Default | Description & Technical Rationale |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Input Transects Feature Class** | `input_transects` | GPFeatureLayer | Input | Required | None | Polyline transects layer (output of Tool 1). |
| **Input Intersection Points** | `input_intersects` | GPFeatureLayer | Input | Required | None | Point intersections feature class with date and bank side attribution. |
| **Input Baseline Feature Class** | `input_baseline` | GPFeatureLayer | Input | Required | None | Polyline reference baseline used to extract normal vectors and chainage coordinates. |
| **Date Field in Intersects** | `date_field` | GPString | Input | Required | `DSAS_date` | Column storing survey date/year. |
| **Output Enriched Transects** | `output_transects` | DEFeatureClass | Output | Optional | None | Optional destination feature class. If omitted, fields are appended directly to input transects. |

#### The 26 Generated Physical Parameters
1. `Curv_Center_1_m`: Centerline Menger curvature ($\kappa = 1/R_c$ in $1/\text{m}$).
2. `Radius_Rc_m`: Circumscribed bend radius of curvature ($R_c$ in meters).
3. `Hickin_Rc_W`: Hickin-Nanson hydrodynamic scaling ratio ($R_c / W$).
4. `Curv_LB_1_m`: Outer/inner Left Bank curvature ($1/\text{m}$).
5. `Curv_RB_1_m`: Outer/inner Right Bank curvature ($1/\text{m}$).
6. `Curv_Lag_Up1`: Upstream curvature lag 1 step upstream ($100\text{ m}$).
7. `Curv_Lag_Up2`: Upstream curvature lag 2 steps upstream ($200\text{ m}$).
8. `Curv_Lag_Up3`: Upstream curvature lag 3 steps upstream ($300\text{ m}$).
9. `Curv_Lag_Up4`: Upstream curvature lag 4 steps upstream ($400\text{ m}$).
10. `Curv_Lag_Up5`: Upstream curvature lag 5 steps upstream ($500\text{ m}$).
11. `Curv_Grad`: Longitudinal spatial curvature gradient along channel ($\Delta \kappa / \Delta s$).
12. `Sinuosity_Local`: Local reach sinuosity (channel length / chord valley distance).
13. `Deflect_Angle_deg`: Transect deflection angle relative to reach normal (degrees).
14. `Norm_Width`: Normalized channel width ($W / \tilde{W}_{\text{reach}}$).
15. `Asymmetry_Ratio`: Cross-sectional asymmetry ratio ($(W_L - W_R) / W$).
16. `Neck_Dist_m`: Meander neck loop chord distance ($D_{\text{neck}}$ in meters).
17. `Neck_Width_Ratio`: Meander neck constriction ratio ($D_{\text{neck}} / W$).
18. `Disp_Volatility`: Multi-decadal historical positional volatility ($\sigma_{\text{hist}}$ in meters).
19. `Historical_LRR_R2`: Goodness-of-fit of historical linear trend line.
20. `Vel_C_m_yr`: Centerline lateral migration velocity ($m/\text{yr}$).
21. `Accel_C_m_yr2`: Centerline lateral migration acceleration ($m/\text{yr}^2$).
22. `Vel_W_m_yr`: Channel width adjustment expansion/contraction rate ($m/\text{yr}$).
23. `Bank_Erosion_Ratio`: Outer-bank retreat vs inner-bank accretion ratio.
24. `Momentum_Flux_Proxy`: Advective fluid momentum flux proxy ($V_C \cdot \kappa$).
25. `Chainage_m`: Downstream distance along reach from transect 1 (meters).
26. `Channel_Bearing_deg`: Azimuth bearing angle of the channel centerline (0–360°).

---

### Tool 4: Fluvial Regime & Channel Dynamics Classifier
**Internal Name:** `ChannelDynamicsCalculator`  
**Purpose:** Classifies geomorphic channel dynamics, bank stability hazards, and advanced fluvial regimes (Hickin-Nanson optimal erosion, meander neck cut-off threat, tight bend flow separation, accelerating erosion hotspots, braided widening, and incision).

#### Parameters
| Parameter Display Name | Name | Type | Direction | Requirement | Default | Description & Technical Rationale |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Input Transects with NBM** | `in_transects` | GPFeatureLayer | Input | Required | None | Transects populated with NBM fields and morphometric parameters from Tool 3. |
| **Period Mode** | `period_mode` | GPString | Input | Required | `All Available NBM Periods` | Combination mode for computing dynamic classifications. |
| **Period Combinations** | `period_comb` | GPValueTable | Input | Optional | None | Table defining explicit pairs of Start Date and End Date. |

#### Generated Classification Fields
* `WidthChange_{Period}_m`: Net channel width change (Positive = Widening; Negative = Narrowing).
* `Migration_{Period}_m`: Net lateral centerline displacement (Positive = Rightward; Negative = Leftward).
* `Process_{Period}`: Primary descriptive geomorphic summary (e.g., *Active Bend Migration (Hickin-Nanson Peak Erosion to Left)*).
* `Regime_{Period}`: Advanced hydrodynamic regime (e.g., *Tight Bend Retardation*, *Critical Meander Cut-off Threat*, *Accelerating Outer-Bank Attack Hotspot*).
* `Hazard_Index_{Period}`: Categorical bank stability rating: `Critical Hazard`, `High Hazard`, `Moderate Hazard`, or `Stable`.
* `Planform_Mech_{Period}`: Governing planform evolution mechanism: `Meander Neck Choking / Cut-off`, `Lateral Bank Shift`, `Translational Meander Sweep`, `Rotational Bend Expansion`, or `Uniform Channel Constriction`.

---

### Tool 5: River Channel Migration Forecaster
**Internal Name:** `RiverMigrationForecaster`  
**Purpose:** Trains machine learning ensembles and Kalman filter state-space tracking models to project future banklines, centerlines, channel polygons, dynamic 95% CI uncertainty corridors, and multi-tier planning risk zones across user-specified planning horizons (2026–2050).

#### Parameters
| Parameter Display Name | Name | Type | Direction | Requirement | Default | Description & Technical Rationale |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Input Transects Feature Class** | `in_transects` | GPFeatureLayer | Input | Required | None | Polyline transects layer populated with morphometrics and kinematics (from Tool 3). |
| **Input Intersection Points** | `in_intersects` | GPFeatureLayer | Input | Required | None | Point intersections feature class with multi-temporal date attribution. |
| **Input Baseline Feature Class** | `in_baseline` | GPFeatureLayer | Input | Required | None | Polyline baseline layer used for origin coordinates and normal vector calculation. |
| **Date Field in Intersects** | `date_field` | GPString | Input | Required | `DSAS_date` | Column storing survey date/year. |
| **Forecast Horizon Years** | `forecast_horizons` | GPString | Input | Required | `2026;2030;2035;2040;2050` | Semicolon-separated list of future calendar years to forecast. |
| **Predictive Model Architecture** | `model_family` | GPString | Input | Required | `Gradient Boosting (HistGBR)` | Machine learning architecture: `Gradient Boosting (HistGBR)`, `Kinematic Kalman Filter (KF)`, `Random Forest`, `Multi-Layer Perceptron (MLP)`, or `Ridge Regression`. |
| **Output Forecast Banklines** | `out_forecast_banklines` | DEFeatureClass | Output | Required | None | Polyline feature class saving projected Left and Right banklines for each horizon ($W_{\text{pred}} > 0$). |
| **Output Forecast Centerlines** | `out_forecast_centerlines` | DEFeatureClass | Output | Optional | None | Polyline feature class saving projected active channel centerlines. |
| **Output Forecast River Polygons** | `out_forecast_polygons` | DEFeatureClass | Output | Optional | None | Polygon feature class representing the wetted active channel footprint and area. |
| **Output Forecast Uncertainty Corridors** | `out_hazard_corridor` | DEFeatureClass | Output | Optional | None | Polygon feature class representing horizon-specific 95% CI corridors and the master cumulative setback envelope. |
| **Output Model Benchmark Metrics Table** | `out_metrics_table` | DETable | Output | Optional | None | Destination native ArcGIS Standalone Table (or CSV) saving comparative model evaluation metrics. |
| **Output Insights Folder** | `out_figures_dir` | DEFolder | Output | Optional | None | Optional folder where 8 high-resolution 300 DPI analytical performance figures are rendered. |

---

### Tool 6: River Summary Statistics & Visual Insights Generator
**Internal Name:** `RiverSummaryStatistics`  
**Purpose:** Automatically compiles 10 distributional parameters across 5 native standalone geodatabase tables (with optional CSV export) and renders 8 publication-grade 300 DPI diagnostic figures summarizing model convergence, benchmarks, XAI feature rankings, and longitudinal error profiles.

#### Parameters
| Parameter Display Name | Name | Type | Direction | Requirement | Default | Description & Technical Rationale |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Input Enriched Transects** | `in_transects` | GPFeatureLayer | Input | Required | None | Polyline transects layer populated with historical rates, morphometrics, and classifications. |
| **Target Geodatabase for Standalone Tables** | `out_tables_gdb` | DEWorkspace | Input | Optional | Same as Transects GDB | Target File Geodatabase to store the 5 native standalone summary tables. |
| **Output Summary Statistics CSV Folder** | `out_csv_folder` | DEFolder | Output | Optional | None | Optional external folder where CSV versions of all summary tables are exported for Excel/R. |
| **Output Model Performance Insights Folder** | `out_figures_dir` | DEFolder | Output | Optional | None | Optional folder where 8 high-resolution (300 DPI) analytical figures are rendered. |

---

## Part 6: Deep Dive into Core Scientific Techniques

---

### 6.1 Baseline Geometry & Non-Crossing Orthogonal Transects

To eliminate geometric distortion and **hypotenuse bias**, measurement transects must be cast strictly perpendicular to the reach-scale valley trend rather than to localized, high-frequency bank scallops.

#### 1. Macro-Valley Smoothing via PAEK Kernel
The baseline is derived from the outer right valley bank and smoothed using the **Polynomial Approximation with Exponential Kernel (PAEK)** algorithm:
$$w(d) = \exp\left(-\frac{d^2}{2\sigma^2}\right)$$
where $\sigma$ is the user-defined smoothing tolerance. This preserves macro-scale meander valley loops while removing digitization jitter.

#### 2. Decoupled Tangent Sampling Orientation Guide
In sharp bends, naive perpendicular vectors drawn from adjacent baseline vertices converge and cross each other. To prevent crossing:
1. **Origin Point**: The transect origin $P(x, y)$ is anchored at exact linear chainage intervals along the baseline.
2. **Tangent Vector**: The angle $\theta$ is sampled from an **Orientation Guide** (a heavily smoothed centroid line) at points $\pm 0.1\text{ m}$ forward and backward:
   $$\theta = \operatorname{atan2}(y_{\text{next}} - y_{\text{prev}}, x_{\text{next}} - x_{\text{prev}})$$
3. **Orthogonal Normal**: The transect is cast along the normal vector $\vec{n} = (-\sin\theta, \cos\theta)$.
* **Result**: Transects fan out smoothly around meander bends with **strictly 0 crossings**, preserving independent longitudinal sampling.

---

### 6.2 The 26 Bankline Morphometrics & Kinematics

Tool 3 calculates a comprehensive suite of 26 physical planform metrics per transect:

#### 1. Menger Curvature ($\kappa$) and Bend Radius ($R_c$)
For any three consecutive centerline points along the channel $(P_{i-1}, P_i, P_{i+1})$, the Menger curvature $\kappa$ is defined by the circumscribed circle:
$$\kappa_i = \frac{4 \cdot A(P_{i-1}, P_i, P_{i+1})}{\|P_{i-1} - P_i\| \cdot \|P_i - P_{i+1}\| \cdot \|P_{i+1} - P_{i-1}\|}, \quad R_{c, i} = \frac{1}{\kappa_i}$$
where $A(\cdot)$ denotes the planar triangle area.

#### 2. Hickin-Nanson Hydrodynamic Scaling Ratio ($R_c / W$)
The dimensionless ratio of bend radius to active channel width:
$$\xi_i = \frac{R_{c, i}}{W_i}$$
Governs the location of maximum boundary shear stress and turbulent secondary helical flow.

#### 3. Spatial Curvature Lags & Longitudinal Gradients
Fluid momentum carries energy downstream. The toolkit computes upstream curvature lags ($\kappa_{\text{up1}}$ through $\kappa_{\text{up5}}$ at $100\text{ m}$ increments) and the spatial curvature gradient:
$$\frac{\partial \kappa}{\partial s} \approx \frac{\kappa_i - \kappa_{i-1}}{\Delta s}$$

#### 4. Kinematic Derivatives (Velocity & Acceleration)
* **Centerline Lateral Velocity ($V_C$)**:
  $$V_{C, i} = \frac{C_i(t) - C_i(t - \Delta t)}{\Delta t} \quad [\text{m/yr}]$$
* **Centerline Lateral Acceleration ($A_C$)**:
  $$A_{C, i} = \frac{V_{C, i}(t) - V_{C, i}(t - \Delta t)}{\Delta t} \quad [\text{m/yr}^2]$$
* **Channel Width Expansion Rate ($V_W$)**:
  $$V_{W, i} = \frac{W_i(t) - W_i(t - \Delta t)}{\Delta t} \quad [\text{m/yr}]$$

#### 5. Meander Neck Cut-Off Proximity ($D_{\text{neck}} / W$)
The chord distance $D_{\text{neck}}$ across meander loops is scanned upstream and downstream. When $D_{\text{neck}} / W < 2.0$, the bend is flagged as an imminent avulsion oxbow threat.

---

### 6.3 Fluvial Regimes, Hickin-Nanson Law & Stability Hazards

Tool 4 synthesizes migration rates with physical morphometrics to classify advanced geomorphic regimes:

```
          Peak Boundary Shear Stress
               (Max Erosion)
                   ▲
                   │            ╭─────╮
    Migration      │           ╭╯     ╰╮
      Rate         │          ╭╯       ╰╮
      (m/yr)       │         ╭╯         ╰───────── Steady Bend Sweep
                   │        ╭╯                    (Rc/W > 4.5)
                   │  ─────╯
                   │  Flow Separation
                   │  (Rc/W < 2.0)
                   └──────────────────────────────────────►
                     0     1     2     3     4     5     6
                                Hickin-Nanson Ratio (Rc / W)
```

1. **Tight Bend Retardation ($R_c/W < 2.0$)**: Severe curvature causes flow separation along the outer bank and turbulent eddy damping, retarding migration ($V_C \approx 0$).
2. **Hickin-Nanson Optimal Erosion ($2.0 \le R_c/W \le 3.8$)**: The core of maximum boundary shear stress impinges directly on the outer bank, producing peak lateral retreat.
3. **Mild Curvature Sweep ($R_c/W > 4.5$)**: Moderate shear stress drives progressive translational meander migration.
4. **Composite Bank Stability Hazard Index**:
   A weighted non-linear index combining migration velocity, lateral acceleration, neck constriction, and proximity to the Hickin-Nanson peak:
   $$\text{BSHI} = 0.35 \cdot \left|\frac{V_C}{\sigma_V}\right| + 0.25 \cdot \left|\frac{A_C}{\sigma_A}\right| + 0.25 \cdot \left(\frac{2.5}{R_c/W}\right) + 0.15 \cdot \left(\frac{2.0}{D_{\text{neck}}/W}\right)$$
   - **Critical Hazard**: $\text{BSHI} \ge 2.5$ or $D_{\text{neck}}/W < 1.0$.
   - **High Hazard**: $1.5 \le \text{BSHI} < 2.5$.
   - **Moderate Hazard**: $0.8 \le \text{BSHI} < 1.5$.
   - **Stable**: $\text{BSHI} < 0.8$.

---

### 6.4 Coupled Centerline + Width ML Formulation (Zero Inversions)

Independent models for Left Bank and Right Bank frequently fail because they can predict overlapping trajectories in narrowing reaches:
$$D_{L, \text{pred}} < D_{R, \text{pred}} \implies \text{Channel Inversion (Banks Cross)!}$$

Our toolkit resolves this by formulating prediction around the **coupled channel state**:
$$\vec{Y} = [\Delta C_i, W_{\text{pred}, i}]$$

```
                   Left Bank:   P_L = P_C + (W_pred / 2) * n
                                ▲
                                │   W_pred / 2
                                │
                   Centerline:  P_C = P_0 + (C_current + ΔC) * n
                                │
                                │   W_pred / 2
                                ▼
                   Right Bank:  P_R = P_C - (W_pred / 2) * n
```

* **Centerline Displacement ($\Delta C$)**: Models how the channel center shifts laterally across the valley.
* **Positive Predicted Width ($W_{\text{pred}} > 0$)**: Constrained by a strictly positive softplus/ReLU lower bound ($W_{\text{pred}} \ge \max(10.0, \hat{W})$).
* **Guaranteed Theorem**: As long as $W_{\text{pred}} > 0$, the Left Bank and Right Bank **can never cross each other under any scenario**.

---

### 6.5 9-Model Benchmark Suite & Kinematic Kalman Filtering

Tool 5 implements and benchmarks 9 distinct modeling paradigms on unseen out-of-sample data:

| # | Architecture Name | Mathematical Formulation & Characteristics | Strengths & Computational Cost |
| :-: | :--- | :--- | :--- |
| **1** | **Linear Persistence** | $C(t+\Delta t) = C(t) + \text{LRR} \cdot \Delta t$ | Simple historical baseline; severe error overshoot at meander apexes. (0.001 s) |
| **2** | **Kinematic Kalman Filter (KF)** | State: $\vec{x} = [C, V_C]^T$; updates state via transition matrix $F$ and Kalman gain $K$ | Filters satellite digitization noise; halves persistence error (863 m vs 1,528 m). (0.46 s) |
| **3** | **Ridge Regression ($L_2$)** | $\min_{\beta} \|Y - X\beta\|_2^2 + \lambda \|\beta\|_2^2$ | Stable regularized linear baseline; prevents extreme collinearity. (0.03 s) |
| **4** | **Random Forest Regressor** | Ensemble of 100 decorrelated decision trees with bootstrap aggregation | Robust to outliers; captures non-linear step thresholds. (7.71 s) |
| **5** | **Gradient Boosting (`HistGBR`)** | Histogram-binned gradient boosted regression trees with $L_2$ regularization | **Planform Champion**: Lowest Hausdorff distance (1,929 m) and best width RMSE (963 m). (2.79 s) |
| **6** | **Multi-Layer Perceptron (MLP)** | Deep neural network (100x50 hidden layers, ReLU activation, Adam optimizer) | High non-linear capacity; captures complex interactions. (55.99 s) |
| **7** | **Gaussian Process (GPR)** | Non-parametric Bayesian model with Matérn $5/2$ spatiotemporal kernel | Full analytical predictive distribution; computationally intensive. (1.85 s) |
| **8** | **Extended Hybrid ML-Kalman (EKF)** | Blends non-linear ML spatial prediction $\hat{C}_{\text{ML}}$ with Kalman dynamic state-space tracking | **Accuracy Champion**: Lowest Centerline RMSE (586.76 m) and highest $R^2$ (+0.46). (2.59 s) |
| **9** | **Stacking Meta-Regressor** | Ridge meta-learner stacking out-of-fold predictions from HistGBR, RF, and MLP | Blends multiple model families into a unified ensemble. (29.38 s) |

---

### 6.6 Dynamic Sub-Linear Error Scaling & 95% CI Uncertainty Corridors

In traditional modeling, errors are assumed to compound exponentially or linearly over time ($\Delta t^1$). However, comprehensive empirical multi-horizon profiling ($\Delta t = 2$ to $24\text{ years}$) reveals that river planform error scales **sub-linearly**:

$$\text{RMSE}(\Delta t) = \text{RMSE}_{\text{base}} \cdot \min\left(1.30, \max\left(0.70, \left(\frac{\Delta t}{4}\right)^{0.22}\right)\right)$$

* **Why Sub-Linear Scaling Occurs**: River meanders do not grow indefinitely. Negative geomorphic feedback loops (tight bend flow separation, eddy retardation, and meander neck cut-offs) naturally bound channel displacement.
* **Calibrated 95% Confidence Interval Buffer**:
  $$\text{Buffer}_{95\%}(\Delta t) = 1.96 \cdot \text{RMSE}(\Delta t)$$
  - For $+2\text{ yrs}$ (2026): $\text{RMSE} = 509.5\text{ m} \implies \text{Buffer} = 998.6\text{ m}$.
  - For $+6\text{ yrs}$ (2030): $\text{RMSE} = 648.8\text{ m} \implies \text{Buffer} = 1,271.6\text{ m}$.
  - For $+26\text{ yrs}$ (2050): $\text{RMSE} = 771.4\text{ m} \implies \text{Buffer} = 1,512.0\text{ m}$.

---

### 6.7 Multi-Tier Planning Risk Zoning (2050 Civil Setback Limits)

Designed specifically for river basin engineering authorities, municipal setback enforcement, and infrastructure protection:

| Planning Tier | Tier Name | Buffer Offset | Footprint Area | Regulatory Planning Description |
| :---: | :--- | :---: | :---: | :--- |
| **Tier 1** | **Active Predicted Channel** | $0.0\text{ m}$ | $110.51\text{ km}^2$ | **Core Inundation Footprint**: Projected active wetted river channel boundary by 2050. Zero permanent infrastructure permitted. |
| **Tier 2** | **Moderate Hazard (68% CI)** | $+771.4\text{ m}$ ($1\sigma$) | $232.53\text{ km}^2$ | **Active Bank Failure Zone**: High probability of lateral erosion and structural destabilization by 2050. Agricultural zoning and revetment works only. |
| **Tier 3** | **Statutory Setback Limit (95% CI)**| $+1,512.0\text{ m}$ ($2\sigma$) | $344.65\text{ km}^2$ | **Statutory Regulatory Clearance**: Extreme planning boundary where all permanent settlements, highways, bridges, and industrial assets must maintain clearance. |

---

### 6.8 Native Geodatabase Standalone Tables vs. CSV Exports

The toolkit treats **native ArcGIS File Geodatabase Standalone Tables** as the primary storage medium.

#### Why Native Standalone Tables are Superior in ArcGIS Pro
1. **Catalog & Contents Integration**: Tables appear directly under **Standalone Tables** in the Contents pane and within `Banklines.gdb` in the Catalog pane.
2. **Native Charting**: Right-clicking a table allows users to click **Create Chart** to build native bar charts, histograms, scatter plots, and box plots.
3. **Joins and Relates**: Native tables can be joined directly to transect layers (`Add Join`) without schema lock errors.
4. **Strict Schema Integrity**: Native tables enforce explicit ESRI field definitions (`DOUBLE`, `TEXT`, `LONG`) and descriptive **Field Aliases**, eliminating CSV truncation or type misinterpretation.
* **Note on CSVs**: CSV files are exported solely as an optional secondary convenience for opening in Microsoft Excel or R outside ArcGIS Pro.

---

### 6.9 Automated 300 DPI Model Performance Insights Gallery

Whenever Tool 5 or Tool 6 runs, 8 analytical figures are rendered automatically at **300 DPI** using Matplotlib's non-interactive `Agg` backend. These figures provide executive-level forensic diagnostic proof of model convergence, kinematic accuracy, uncertainty bounds, and explainable AI rankings:

#### Figure 1: Model Training & Validation Loss Convergence
![Figure 1: Model Training & Validation Loss Convergence](../figures/01_model_training_loss_curves.png)
*Figure 1: Training ($L_2$ deviance) vs. validation loss across 250 boosting iterations, illustrating monotonic convergence with zero overfitting.*

#### Figure 2: 9-Model Architecture Comparative Benchmark
![Figure 2: 9-Model Architecture Comparative Benchmark](../figures/02_model_comparative_benchmark.png)
*Figure 2: Grouped bar chart comparing 9 architectures on Centerline RMSE, Width RMSE, Mean Bank Error, and 95th Percentile Hausdorff Distance.*

#### Figure 3: Observed vs. Predicted Centerline Displacement & Width Regression
![Figure 3: Observed vs. Predicted Centerline Displacement & Width Regression](../figures/03_observed_vs_predicted_regression.png)
*Figure 3: 1:1 regression scatter plot and zero-mean residual error histogram for both Centerline Displacement ($\Delta C$) and Channel Width ($W$).*

#### Figure 4: Multi-Horizon Sub-Linear Error Scaling Profile
![Figure 4: Multi-Horizon Sub-Linear Error Scaling Profile](../figures/04_multi_horizon_error_scaling_profile.png)
*Figure 4: Empirical sub-linear scaling curve ($\Delta t^{0.22}$) contrasted against Brownian diffusion ($\Delta t^{0.5}$) and linear compounding ($\Delta t^{1.0}$).*

#### Figure 5: Explainable AI Permutation Feature Importance Ranking
![Figure 5: Explainable AI Permutation Feature Importance Ranking](../figures/05_xai_feature_importance_ranking.png)
*Figure 5: Permutation feature importance ranking of the top 15 physical predictors with 95% bootstrap confidence intervals.*

#### Figure 6: Fluvial Dynamics & Hickin-Nanson Curvature Scaling Discovery
![Figure 6: Fluvial Dynamics & Hickin-Nanson Curvature Scaling Discovery](../figures/06_hickin_nanson_fluid_dynamics_discovery.png)
*Figure 6: Partial dependence curve demonstrating the autonomous recovery of the classic Hickin-Nanson (1984) hydrodynamic law peaking at $R_c / W \approx 2.5$.*

#### Figure 7: Longitudinal Spatial Transect Error Distribution
![Figure 7: Longitudinal Spatial Transect Error Distribution](../figures/07_spatial_reach_error_distribution.png)
*Figure 7: Along-channel longitudinal error profile across all 668 transects showing spatially uniform predictive performance.*

#### Figure 8: Spatial Context Reach Window Ablation Benchmark
![Figure 8: Spatial Context Reach Window Ablation Benchmark](../figures/08_spatial_context_reach_ablation.png)
*Figure 8: Comparative evaluation of 5 upstream/downstream reach context windows ($0\text{ m}$ to $1,000\text{ m}$) demonstrating the predictive power of multi-scale fluvial momentum.*

---

## Part 7: Visualization, Symbology & Cartographic Standards

### 1. Visualizing Historical Migration Rates (EPR / LRR)
* **Layer**: `river_change_statistics` (output of Tool 1).
* **Symbology Type**: **Graduated Colors**.
* **Field**: `EPR_L_m_yr` or `EPR_R_m_yr`.
* **Color Ramp**: **Cold-to-Hot Diverging** (Blue to Red).
* **Critical Setting**: Set the **Center Value** of the color ramp to `0.0`.
  - **Red Values (< 0)**: Severe outer-bank erosion / retreat away from the channel center.
  - **Blue Values (> 0)**: Point bar accretion / sediment deposition into the channel.

### 2. Visualizing Fluvial Regimes & Stability Hazards
* **Layer**: Output of Tool 4.
* **Symbology Type**: **Unique Values**.
* **Field**: `Hazard_Index_{Period}`.
  - **Critical Hazard**: Dark Red (`#B30000`), line width `2.0 pt`.
  - **High Hazard**: Orange (`#F27405`), line width `1.5 pt`.
  - **Moderate Hazard**: Yellow (`#F2C805`), line width `1.0 pt`.
  - **Stable**: Light Gray (`#A6A6A6`), line width `0.75 pt`.

### 3. Visualizing Multi-Horizon Forecasts & Uncertainty Envelopes
* **Active Channel Polygons (`Forecast_River_Polygons_2026_2050`)**:
  - Unique Values on `Year`.
  - Use a graduated blue-to-teal color ramp with **30% transparency**.
* **Uncertainty Corridors (`Forecast_Uncertainty_Corridors`)**:
  - Unique Values on `Year`.
  - Symbologize with a semi-transparent amber/red fill (**50% transparency**) and dashed border outline.
* **Multi-Tier Risk Zoning (`MultiTier_Risk_Zoning_2050`)**:
  - **Tier 1 (Core Channel)**: Solid Blue fill (`#1F77B4`), 40% transparency.
  - **Tier 2 (Moderate Hazard)**: Hatch / diagonal stripe Orange fill (`#FF7F0E`), 30% transparency.
  - **Tier 3 (Setback Limit)**: Outline Red border (`#D62728`), line width `2.5 pt`, transparent interior.

---

## Part 8: Geomorphic Parameter Interpretation & Forensic Analysis Handbook

This section provides a rigorous scientific guide for researchers, fluvial geomorphologists, and river engineers to interpret every parameter, sign convention, numerical magnitude, and statistical indicator produced across the 6-tool pipeline.

---

### 8.1 Historical Change Parameters (EPR, LRR, NBM, Channel Widths)

#### 1. Sign Convention: The "Accretion (+) vs. Erosion (-)" Universal Standard
In raw coordinate space, distance from a right-margin baseline increases as a bank moves westward (inland for the right bank, but toward the channel for the left bank). To eliminate confusion, the toolkit applies an automatic mathematical sign normalization:
* **Left Bank (`NBM_L`, `EPR_L`, `LRR_L`) & Right Bank (`NBM_R`, `EPR_R`, `LRR_R`)**:
  - **Negative (-) Values = EROSION**: Indicates that the bank has retreated **away from the active channel** and into the floodplain. Higher negative magnitudes signify severe bank failure, outer-bank retreat, or catastrophic slumping.
  - **Positive (+) Values = ACCRETION**: Indicates that the bank has advanced **into the active channel**, reflecting point bar growth, sediment deposition, vegetation colonization, or floodplain recovery.
  - **Zero ($0.0\pm 0.25\sigma$) = DYNAMIC EQUILIBRIUM**: The bank position is stable within normal sensor and digitization noise.

#### 2. Centerline Lateral Migration Sign Convention (`Migration_{Period}_m`)
* **Positive (+) Values = RIGHTWARD SHIFT**: The entire channel center axis has migrated toward the **right valley margin** (looking downstream).
* **Negative (-) Values = LEFTWARD SHIFT**: The entire channel center axis has migrated toward the **left valley margin** (looking downstream).

#### 3. Forensic Comparison: EPR vs. LRR vs. Goodness-of-Fit ($R^2$)
Do not rely on a single rate metric. Combining End Point Rate (EPR) with Linear Regression Rate (LRR) and its coefficient of determination ($R^2$) reveals whether migration is continuous or episodic:

| Metric Combination | Statistical Pattern | Geomorphic Interpretation & Physical Reality |
| :--- | :--- | :--- |
| **High Negative LRR + High $R^2$ ($> 0.70$)** | Linear, continuous retreat | **Steady Meander Migration**: The outer bank is retreating continuously year-after-year at a predictable rate under standard annual flood stages. Standard setback models apply. |
| **High Negative EPR + Very Low $R^2$ ($< 0.15$)** | Non-linear, single shock jump | **Episodic Flood Shock**: The bank experienced a single catastrophic failure or avulsion during an extreme 100-year flood event, but has remained stable before and after. Using LRR here would understate risk. |
| **$|\text{LRR}| \gg |\text{EPR}|$** | Slope steeper than endpoint chord | **Accelerating Modern Migration**: The rate of bank retreat has accelerated markedly in recent survey decades compared to early baseline years. Priority engineering intervention required. |
| **$|\text{LRR}| \ll |\text{EPR}|$** | Slope flatter than endpoint chord | **Decelerating / Stabilizing Reach**: A historical erosion surge has slowed or stabilized, often reflecting point bar maturation, bend flow separation, or artificial revetment installation. |

#### 4. Active Channel Width ($W$) & Width Adjustment Rate ($V_W$)
* **`WidthChange_{Period}_m` ($> 0$) & $V_W > +20\text{ m/yr}$ $\implies$ Severe Active Widening**:
  - Indicates simultaneous bank collapse on both flanks, sediment overload, braided multi-thread bifurcation, or loss of cohesive bank vegetation.
* **`WidthChange_{Period}_m` ($< 0$) & $V_W < -20\text{ m/yr}$ $\implies$ Severe Active Narrowing / Incision**:
  - Indicates bed degradation (entrenchment), point bar expansion, drought stage consolidation, or upstream reservoir flow trapping.

---

### 8.2 Exhaustive Guide to the 26 Bankline Morphometrics & Kinematics

Tool 3 calculates 26 physical parameters at 100% per-transect granularity. Below is the detailed interpretation guide for each:

#### 1. Centerline Menger Curvature (`Curv_Center_1_m`, $\kappa$)
* **Formula**: $\kappa = 1 / R_c$ (derived from the circumscribed circle through adjacent centerline nodes).
* **Units**: $\text{m}^{-1}$ (inverse meters).
* **Typical Range**: $-0.015$ to $+0.015\text{ m}^{-1}$.
* **Interpretation**:
  - $\kappa = 0.0$: Perfectly straight channel reach.
  - $\kappa > 0$: Centerline is convex to the right (curving toward the left looking downstream).
  - $\kappa < 0$: Centerline is convex to the left (curving toward the right looking downstream).
  - $|\kappa| > 0.002\text{ m}^{-1}$: Severe sharp meander loop with intense centrifugal secondary circulation.

#### 2. Circumscribed Bend Radius of Curvature (`Radius_Rc_m`, $R_c$)
* **Formula**: $R_c = 1 / |\kappa|$.
* **Units**: Meters ($m$).
* **Typical Range**: $50\text{ m}$ (tight apex) to $> 50,000\text{ m}$ (straight reaches).
* **Thresholds**:
  - $R_c < 500\text{ m}$: Critical tight bend; flow separation and eddy damping occur.
  - $500\text{ m} \le R_c \le 2,500\text{ m}$: Active meander bend; highly dynamic lateral migration.
  - $R_c > 5,000\text{ m}$: Mild curvature / quasi-straight reach.

#### 3. Hickin-Nanson Hydrodynamic Scaling Ratio (`Hickin_Rc_W`, $R_c / W$)
* **Formula**: $\xi = R_c / W$ (dimensionless ratio of bend radius to active channel width).
* **Significance**: The universal governing parameter of meander fluid dynamics (Hickin & Nanson, 1984).
* **Zonal Interpretation**:
  - **Zone 1: Severe Tight Bend ($R_c / W < 2.0$)**: Flow separation occurs along the outer bank; secondary reverse eddies dissipate kinetic energy, causing **migration retardation** ($V_C \to 0$). However, this zone has the highest risk of catastrophic **chute cut-off avulsion**.
  - **Zone 2: Peak Erosion Hotspot ($2.0 \le R_c / W \le 3.8$)**: The core of high-velocity boundary shear stress impinges directly on the outer bank. Produces the **maximum lateral retreat rate** in the entire river system. **Never locate permanent civil infrastructure in this zone.**
  - **Zone 3: Stable Meander Sweep ($3.8 < R_c / W \le 6.0$)**: Boundary shear stress decays smoothly; the bend translates downstream in a predictable, uniform sweep.
  - **Zone 4: Low-Curvature Reach ($R_c / W > 6.0$)**: Insufficient centrifugal force to drive accelerated bank erosion.

#### 4. Bankline Curvatures (`Curv_LB_1_m`, `Curv_RB_1_m`)
* Independent curvature measurements along Left and Right banklines.
* **Asymmetry Diagnostics**: When $|\kappa_{\text{LB}}| \gg |\kappa_{\text{RB}}|$, the channel is expanding asymmetrically, creating localized scallop failures on the outer bank while the opposite bank remains planar.

#### 5. Upstream Advective Momentum Lags (`Curv_Lag_Up1` to `Curv_Lag_Up5`)
* **Physical Reality**: Water has mass and inertia. When high-velocity fluid exits an upstream bend, it does not immediately adjust to the downstream curvature; it carries an **advective momentum memory** downstream.
* **Interpretation**:
  - `Curv_Lag_Up1` ($100\text{ m}$ upstream), `Curv_Lag_Up2` ($200\text{ m}$), `Curv_Lag_Up3` ($300\text{ m}$), `Curv_Lag_Up4` ($400\text{ m}$), `Curv_Lag_Up5` ($500\text{ m}$).
  - If `Curv_Lag_Up3` is strongly curved in the opposite direction to local curvature $\kappa$, the transect is situated in a **hydraulic inflection zone (crossover)**, where the high-velocity thread is crossing the channel bed, creating extreme turbulence and bed scour.

#### 6. Longitudinal Spatial Curvature Gradient (`Curv_Grad`)
* **Formula**: $\frac{\partial \kappa}{\partial s} \approx \frac{\kappa_i - \kappa_{i-1}}{\Delta s}$ (in $1/\text{m}^2$).
* **Interpretation**: High spatial curvature gradients indicate a rapidly tightening or opening meander loop. Sharp transitions from straight reaches into tight bends trigger severe localized vortex shedding.

#### 7. Local Meander Sinuosity (`Sinuosity_Local`)
* **Formula**: Channel centerline path distance divided by straight-line chord distance across a 1 km reach window.
* **Classification**:
  - $1.00 - 1.05$: Straight, non-sinuous channel.
  - $1.05 - 1.25$: Sinuous / wandering channel.
  - $1.25 - 1.50$: Meandering channel.
  - $> 1.50$: Tortuous meander; high probability of loop neck cut-off and oxbow formation.

#### 8. Transect Deflection Angle (`Deflect_Angle_deg`)
* **Units**: Degrees ($0^{\circ}$ to $90^{\circ}$).
* **Interpretation**: Angle between the orthogonal transect and the regional macro-valley axis. High angles ($> 30^{\circ}$) occur at meander apexes where the channel is flowing transverse to the general valley trend.

#### 9. Normalized Channel Width (`Norm_Width`)
* **Formula**: $W_i / \tilde{W}_{\text{reach}}$ (local width divided by reach median width).
* **Interpretation**:
  - $\text{Norm\_Width} > 1.5$: Extreme local channel expansion (braided node, island bifurcation, or lake expansion).
  - $\text{Norm\_Width} < 0.6$: Localized channel bottleneck or bedrock gorge confinement.

#### 10. Cross-Sectional Width Asymmetry Ratio (`Asymmetry_Ratio`)
* **Formula**: $(W_{L} - W_{R}) / W$.
* **Range**: $-1.0$ to $+1.0$.
* **Interpretation**:
  - Near $0.0$: Symmetrical channel (centerline is centered between banks).
  - Strongly Positive ($> +0.3$): Left-bank dominant cross-section (active widening to the left).
  - Strongly Negative ($< -0.3$): Right-bank dominant cross-section.

#### 11. Meander Neck Chord Distance (`Neck_Dist_m`, $D_{\text{neck}}$)
* **Units**: Meters ($m$).
* **Physical Reality**: The shortest Euclidean distance across the narrow land neck between the upstream and downstream limbs of a meander loop.
* **Interpretation**: When $D_{\text{neck}}$ approaches the channel width ($D_{\text{neck}} \approx W$), the neck of the loop has pinched down to a thin sliver of floodplain.

#### 12. Meander Neck Constriction Ratio (`Neck_Width_Ratio`, $D_{\text{neck}} / W$)
* **Thresholds & Danger Zones**:
  - $D_{\text{neck}} / W > 5.0$: Healthy, mature meander loop with negligible cut-off risk.
  - $2.0 < D_{\text{neck}} / W \le 5.0$: Developing meander constriction; moderate monitoring required.
  - $1.0 < D_{\text{neck}} / W \le 2.0$: **Critical Meander Cut-Off Threat**; high risk of neck breach during seasonal overbank flooding.
  - $D_{\text{neck}} / W \le 1.0$: **Imminent Avulsion Oxbow Breach**; river will short-circuit through the neck, abandoning the meander loop.

#### 13. Historical Positional Volatility (`Disp_Volatility`, $\sigma_{\text{hist}}$)
* **Formula**: Sample standard deviation of centerline coordinate positions across all historical survey dates ($m$).
* **Interpretation**:
  - $\sigma_{\text{hist}} < 150\text{ m}$: Structurally pinned or geologically confined channel with low lateral mobility.
  - $150\text{ m} \le \sigma_{\text{hist}} \le 450\text{ m}$: Typical alluvial wandering channel.
  - $\sigma_{\text{hist}} > 450\text{ m}$: Highly volatile, unstable migration corridor with frequent multi-decadal swings.

#### 14. Centerline Lateral Velocity (`Vel_C_m_yr`, $V_C$)
* **Units**: Meters per year ($m/\text{yr}$).
* **Formula**: $V_C = \Delta C / \Delta t$.
* **Interpretation**: The instantaneous rate of channel axis shift. Negative indicates westward/leftward migration; positive indicates eastward/rightward migration.

#### 15. Centerline Lateral Acceleration (`Accel_C_m_yr2`, $A_C$)
* **Units**: Meters per year squared ($m/\text{yr}^2$).
* **Formula**: $A_C = \Delta V_C / \Delta t$.
* **Critical Dynamic Thresholds**:
  - $A_C > +10\text{ m/yr}^2$ (with $V_C > 0$): **Accelerating Right Bank Attack Hotspot**.
  - $A_C < -10\text{ m/yr}^2$ (with $V_C < 0$): **Accelerating Left Bank Attack Hotspot**.
  - $A_C \approx 0$: Constant-velocity steady migration.
  - $A_C$ opposite in sign to $V_C$: Decelerating or stabilizing bend.

#### 16. Channel Width Adjustment Rate (`Vel_W_m_yr`, $V_W$)
* **Units**: Meters per year ($m/\text{yr}$).
* **Formula**: $V_W = \Delta W / \Delta t$.
* **Interpretation**: Rate of channel widening ($> 0$) or narrowing ($< 0$) over the most recent observation epoch.

---

### 8.3 Interpreting Fluvial Regimes & Stability Hazards (Tool 4)

Tool 4 assigns each transect to one of 14 advanced geomorphic regimes and computes the **Bank Stability Hazard Index**:

#### 1. The 14 Fluvial Regime Classifications
1. **Tight Bend Retardation (Flow Separation & Eddy Damping)**:
   - *Criteria*: $R_c / W < 2.0$.
   - *Behavior*: Boundary layer separates from the outer bank, forming large reverse circulation eddies that damp flow momentum. Lateral migration slows down ($V_C \approx 0$).
   - *Risk*: High risk of chute cut-off across the inner point bar during high overbank flood stages.
2. **Critical Meander Cut-off Threat (Imminent Avulsion)**:
   - *Criteria*: $D_{\text{neck}} / W < 2.0$.
   - *Behavior*: Neck loop has narrowed to less than twice the channel width.
   - *Action*: Imminent loop abandonment; ban permanent infrastructure across the neck chord.
3. **Active Bend Migration (Hickin-Nanson Peak Erosion to Left/Right)**:
   - *Criteria*: $2.0 \le R_c / W \le 3.8$ with high negative or positive velocity.
   - *Behavior*: Core of maximum boundary shear stress impinges directly on the outer cutbank.
   - *Action*: Highest priority for rip-rap revetment and erosion control works.
4. **Mild Curvature Bend Sweep (Translational Migration to Left/Right)**:
   - *Criteria*: $3.8 < R_c / W \le 6.0$.
   - *Behavior*: Steady, uniform downstream translation of the bend apex along the valley axis.
5. **Quasi-Equilibrium / Stable Reach**:
   - *Criteria*: Rates and width changes within $\pm 0.25\sigma$.
   - *Behavior*: Sediment inflow equals sediment transport capacity; banks are stable.
6. **Symmetrical Braided Widening (Floodplain Aggradation)**:
   - *Criteria*: $V_W > +2\sigma$ with minimal centerline shift.
   - *Behavior*: Overload of coarse bedload causes mid-channel bar deposition, forcing the river to widen symmetrically on both banks.
7. **Symmetrical Channel Incision / Entrenchment**:
   - *Criteria*: $V_W < -2\sigma$ with minimal centerline shift.
   - *Behavior*: Channel bed is degrading and deepening, leaving old floodplains as abandoned terraces. Banks are steep and prone to mass slumping.
8. **Accelerating Outer-Bank Attack Hotspot (Left/Right Bank)**:
   - *Criteria*: $|A_C| > 1.5\sigma$ in the direction of active migration.
   - *Behavior*: Lateral erosion is actively accelerating year-over-year.

#### 2. Bank Stability Hazard Index Tiers
* **Critical Hazard (Tier 4)**: Immediate threat of catastrophic bank collapse or cut-off within 2–5 years. Demands immediate structural intervention and mandatory civil setback.
* **High Hazard (Tier 3)**: Active outer-bank retreat ($> 20\text{ m/yr}$) or severe acceleration. Annual drone/satellite survey monitoring required.
* **Moderate Hazard (Tier 2)**: Episodic erosion during 10-year to 25-year flood stages. Agricultural land use permitted; no heavy permanent buildings.
* **Stable (Tier 1)**: Reach is in dynamic equilibrium. Standard riparian buffer guidelines apply.

---

### 8.4 Interpreting Summary Statistics Distributional Parameters (Tool 6)

The Summary Statistics Engine compiles **10 distributional parameters** across 5 native geodatabase standalone tables. Fluvial geomorphologists must understand how to interpret these metrics:

#### 1. Why the Median ($Q_2$) Trumps the Mean ($\mu$) in River Science
* **Fluvial Non-Gaussian Skewness**: River erosion is almost never normally distributed. A reach of 600 transects typically contains 500 calm, slow-moving sections and 100 extreme meander apexes where erosion is massive.
* **Interpretation Rule**:
  - When $|\text{Skewness}| > 1.0$, the **Mean ($\mu$) is artificially inflated** by a few extreme apexes.
  - The **Median ($Q_2$)** represents the **true typical behavior** experienced by the majority of the river reach.
  - Always report both: *"The reach median retreat rate was $-7.78\text{ m/yr}$ (IQR = $72.39\text{ m/yr}$), while the mean was $-23.19\text{ m/yr}$ driven by apex extremes up to $-189.95\text{ m/yr}$."*

#### 2. Interquartile Range ($\text{IQR} = Q_{75} - Q_{25}$)
* Measures the spread of the central 50% of the river corridor. A narrow IQR with a high maximum indicates that erosion is highly localized to specific bends, whereas a wide IQR indicates broad, reach-wide instability.

#### 3. Standard Deviation ($\sigma$) & Variance ($\sigma^2$)
* Measures reach-scale spatial heterogeneity. High variance in channel width indicates a highly braided or wandering planform with alternating nodes and bottlenecks. Low variance indicates a uniform, canalized, or bedrock-controlled reach.

#### 4. Range Span ($\Delta = \text{Max} - \text{Min}$)
* Establishes the full physical operating envelope of the river system over the observation window.

---

### 8.5 Interpreting Machine Learning Forecast Outputs (Tool 5)

#### 1. Mean Shift vs. Maximum Shift Across Future Horizons
In `Summary_Stats_Forecast_Projections`:
* **`Mean_Shift_m`**: The reach-averaged expected lateral centerline drift. (e.g., $115.4\text{ m}$ by 2026; $640.2\text{ m}$ by 2050).
* **`Max_Shift_m`**: The peak displacement projected at the most active meander apex. (e.g., $420.5\text{ m}$ by 2026; $1,395.0\text{ m}$ by 2050).
* **Planning Rule**: Infrastructure sited near meander apexes must be designed for `Max_Shift_m`, whereas reach-scale setback policies can utilize the 95% CI buffer.

#### 2. Dynamic 95% Confidence Interval Buffer Width (`Buf_95_m`)
* Calibrated as $\text{Buffer}_{95\%} = 1.96 \cdot \text{RMSE}(\Delta t)$.
* Because error scales sub-linearly ($\Delta t^{0.22}$), buffer width grows gradually:
  - **2026 (+2 yr)**: $\text{RMSE} = 509.5\text{ m} \implies \text{Buffer} = 998.6\text{ m}$.
  - **2035 (+11 yr)**: $\text{RMSE} = 741.3\text{ m} \implies \text{Buffer} = 1,453.0\text{ m}$.
  - **2050 (+26 yr)**: $\text{RMSE} = 771.4\text{ m} \implies \text{Buffer} = 1,512.0\text{ m}$.
* The buffer width asymptotically flattens because meander loops reach geomorphic cut-off limits, preventing infinite lateral wandering.

#### 3. The 3 Multi-Tier Planning Risk Zones (`MultiTier_Risk_Zoning_2050`)
1. **Tier 1 (Core Wetted Channel Footprint - $110.51\text{ km}^2$)**:
   - Projected wetted channel boundary by 2050.
   - **Bylaw**: Absolute zero construction; water jurisdiction only.
2. **Tier 2 (Moderate Hazard Zone - $232.53\text{ km}^2$, $1\sigma$ / 68% CI Buffer)**:
   - High probability of bank failure and lateral inundation within the 26-year planning horizon.
   - **Bylaw**: Temporary agricultural leases, riparian forestry, and recreational parks only. All permanent residential or industrial buildings prohibited.
3. **Tier 3 (Statutory Setback Corridor - $344.65\text{ km}^2$, $2\sigma$ / 95% CI Buffer)**:
   - Extreme boundary envelope accounting for statistical uncertainty.
   - **Bylaw**: Statutory infrastructure clearance limit. Highways, bridges, transmission towers, and wastewater plants must locate their foundations outside this line or incorporate deep scour pilings.

---

### 8.6 Master Parameter Quick-Reference Matrix

| Parameter Field | Physical Concept | Unit | Sign Meaning | Danger / Hotspot Threshold | Key Planning Action |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **`EPR_L` / `EPR_R`** | Annual Migration Rate | m/yr | (-) Erosion, (+) Accretion | $< -20.0\text{ m/yr}$ | Design rip-rap revetment; establish building setbacks. |
| **`LRR_R2`** | Trajectory Linearity | — | $0 \to 1$ (Goodness of fit) | $< 0.20$ with high EPR | Investigate episodic flood shocks; inspect historical flood dates. |
| **`Hickin_Rc_W`** | Curvature Scaling | — | Dimensionless | $2.0 \le R_c/W \le 3.8$ | **Peak boundary shear stress**. Strict prohibition of bridge piers. |
| **`Neck_Width_Ratio`** | Meander Neck Choking | — | Dimensionless | $D_{\text{neck}}/W < 2.0$ | **Imminent meander cut-off**. Prepare avulsion response plan. |
| **`Accel_C_m_yr2`** | Migration Acceleration | $\text{m/yr}^2$ | (+) Accelerating right, (-) left | $|A_C| > 10.0\text{ m/yr}^2$ | Expand static setback buffers by $1.5\times$ to prevent overtopping. |
| **`Vel_W_m_yr`** | Width Expansion Rate | m/yr | (+) Widening, (-) Narrowing | $|V_W| > 40.0\text{ m/yr}$ | Inspect for braided aggradation ($>0$) or channel incision ($<0$). |
| **`Disp_Volatility`** | Historical Mobility | m | Standard deviation $\sigma$ | $> 500.0\text{ m}$ | Highly unstable wandering corridor; wide setbacks mandatory. |
| **`Buf_95_m`** | 95% CI Hazard Buffer | m | Radius from centerline | Saturated at $1,512\text{ m}$ | Statutory civil infrastructure planning limit by 2050. |

---
## Part 9: Troubleshooting, FAQ & Best Practices

| Symptom / Error | Root Cause | Solution |
| :--- | :--- | :--- |
| **`ERROR 000464: Cannot get exclusive schema lock`** | Output feature class or table is currently open in an active map or attribute table viewer in ArcGIS Pro. | Close the open attribute table or remove the layer from the map before re-running. The toolset includes automated fallback truncation cursors to minimize this. |
| **Transects cross or converge in bends** | Baseline smoothing tolerance is too low, or transect spacing is finer than the imagery resolution. | Increase baseline smoothing distance or increase transect spacing in Tool 1. |
| **Baseline generated inside river channel** | Banklines were digitized downstream-to-upstream. | Use the **Flip Line** tool on input banklines to ensure upstream-to-downstream digitizing. |
| **Negative distance values in NBM** | The river channel has migrated across the baseline. | Increase the baseline offset distance so the baseline sits safely outside the maximum historical meander belt. |
| **`ImportError: No module named 'scikit-learn'`** | The active ArcGIS Pro Python environment is missing required packages. | Clone the default environment via **Package Manager** and verify `scikit-learn`, `scipy`, and `matplotlib` are installed. |
| **Forecast banklines have jagged vertices** | Discrete transect points connected without topological smoothing. | Run the **Smooth Line (PAEK)** geoprocessing tool on output forecast banklines with a tolerance equal to $1.5\times$ transect spacing. |

---

## Part 10: Complete Data Dictionary of All Output Fields

### A. Transect Feature Class (`river_change_statistics`)
| Field Name | Type | Unit | Description |
| :--- | :---: | :---: | :--- |
| `TransectID` | Long | — | Unique integer identifier ordered from upstream to downstream chainage (1 to $N$). |
| `EPR_L_m_yr` | Double | m/yr | End Point Rate for Left Bank (earliest to latest survey). |
| `EPR_R_m_yr` | Double | m/yr | End Point Rate for Right Bank (earliest to latest survey). |
| `LRR_L_m_yr` | Double | m/yr | Linear Regression Rate slope for Left Bank. |
| `LRR_R_m_yr` | Double | m/yr | Linear Regression Rate slope for Right Bank. |
| `LRR_L_R2` | Double | — | Goodness of fit ($R^2$) for Left Bank linear trend. |
| `LRR_R_R2` | Double | — | Goodness of fit ($R^2$) for Right Bank linear trend. |
| `NBM_{Period}_L_m` | Double | m | Net Bankline Movement for Left Bank over specified period. |
| `NBM_{Period}_R_m` | Double | m | Net Bankline Movement for Right Bank over specified period. |
| `Width_{Year}_m` | Double | m | Measured channel width at transect in given year. |
| `Curv_Center_1_m` | Double | 1/m | Centerline Menger curvature ($\kappa$). |
| `Radius_Rc_m` | Double | m | Bend radius of curvature ($R_c$). |
| `Hickin_Rc_W` | Double | — | Dimensionless Hickin-Nanson ratio ($R_c / W$). |
| `Sinuosity_Local` | Double | — | Local meander sinuosity ratio. |
| `Neck_Dist_m` | Double | m | Chord distance across meander loop neck. |
| `Neck_Width_Ratio` | Double | — | Constriction ratio ($D_{\text{neck}} / W$). |
| `Disp_Volatility` | Double | m | Historical multi-decadal positional volatility ($\sigma$). |
| `Vel_C_m_yr` | Double | m/yr | Centerline lateral migration velocity. |
| `Accel_C_m_yr2` | Double | $\text{m/yr}^2$ | Centerline lateral migration acceleration. |
| `Vel_W_m_yr` | Double | m/yr | Channel width adjustment rate. |
| `Hazard_Index` | Text | — | Bank Stability Hazard Index (`Critical`, `High`, `Moderate`, `Stable`). |
| `Regime` | Text | — | Advanced fluvial geomorphic regime classification. |

### B. Standalone Tables in `Banklines.gdb`
1. **`Master_Executive_Summary_Statistics`**: 10 rows synthesizing reach-wide mean rates, 2024 width, cut-off threat share, calibrated RMSE, and 2050 setback area.
2. **`Summary_Stats_Historical_Rates_and_Widths`**: 15 rows detailing 10 distributional parameters for historical rates and multi-decadal channel widths.
3. **`Summary_Stats_Morphometrics_Kinematics`**: 20 rows detailing distributional metrics for curvature, $R_c/W$, sinuosity, velocities, and acceleration.
4. **`Summary_Stats_Regimes_and_Hazards`**: 26 rows detailing transect counts and percentage shares across geomorphic regimes and stability hazard tiers.
5. **`Summary_Stats_Forecast_Projections`**: 5 rows detailing projected widths, drift, wetted areas, RMSE, and 95% CI buffer widths for 2026, 2030, 2035, 2040, 2050.
6. **`Model_Comparative_Benchmark_Metrics`**: 9 rows comparing out-of-sample performance across all 9 evaluated model architectures.

---

## Part 11: Scientific Glossary of Terms

* **Advective Momentum Coupling**: The downstream propagation of hydrodynamic momentum whereby curvature in upstream bends governs flow velocity and outer-bank attack in downstream bends.
* **Bankline Inversion**: A fatal geometric modeling error where separately predicted Left and Right banklines intersect or cross each other ($W_{\text{pred}} \le 0$). Eliminated by the coupled Centerline + Width formulation.
* **Circumscribed Bend Radius ($R_c$)**: The radius of the unique osculating circle passing through three consecutive centerline points along a meander bend.
* **End Point Rate (EPR)**: Annual rate of lateral bank movement calculated by dividing net displacement by elapsed time between earliest and latest observations.
* **Hickin-Nanson Ratio ($R_c / W$)**: Dimensionless ratio of bend radius of curvature to channel width; values between 2.0 and 3.8 produce maximum boundary shear stress and peak lateral erosion.
* **Linear Regression Rate (LRR)**: Annual migration rate determined by fitting an ordinary least-squares regression line through all historical coordinate observations.
* **Menger Curvature ($\kappa$)**: The reciprocal of the circumscribed bend radius ($\kappa = 1/R_c$), representing localized spatial curvature in units of $1/\text{m}$.
* **Net Bankline Movement (NBM)**: The total horizontal Euclidean distance a riverbank has shifted along an orthogonal transect between two survey dates.
* **PAEK (Polynomial Approximation with Exponential Kernel)**: A smoothing algorithm that calculates weighted polynomial averages within an exponential window, used to derive smooth macro-valley baselines.
* **Sub-Linear Error Scaling**: The physical phenomenon where multi-horizon prediction error scales with time according to a fractional power ($\Delta t^{0.22}$) rather than compounding exponentially, caused by negative geomorphic feedback mechanisms.
