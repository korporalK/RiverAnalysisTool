# Technical Specification: River Channel Migration Forecasting Model
**Comparative Deep Learning & Machine Learning Framework for Fluvial Dynamics**  
*Extension to RiverAnalysisTools for ArcGIS Pro*  
*Version: 2.0 (Updated September 2026)*  
*Author / Project: Raihan Ahmad Khan — River Migration Toolkit*

---

## 1. Executive Summary & Objective

The objective of this project is to advance the existing **RiverAnalysisTools** pipeline from historical boundary change detection (**NBM**, **EPR**, **LRR**) to **predictive forecasting of future bankline positions**.

To ensure the toolkit remains **100% self-sufficient and globally applicable without reliance on restricted or unavailable gauge station records**, the model operates entirely on accessible geospatial datasets:
1. **Multi-temporal bankline geometry and historical rates** (extracted via Tool 1),
2. **Terrain and topographic relief** (DEM channel slope and relative bank height),
3. **Floodplain geotechnical resistance** (soil texture, geology, and continuous riparian vegetation density/NDVI),
4. **Gridded climate drivers** (gridded satellite precipitation and temperature).

The project is structured as a **comparative benchmark study**, evaluating how distinct model families (statistical baselines, tree-based ensembles, and deep neural architectures) perform across predictive accuracy, training time per epoch, learning rates, and data scaling.

---

## 2. Mathematical Target Formulation: "Centerline + Width"

To eliminate the critical failure mode of **Channel Width Inversion** (where separately trained Left and Right Bank models predict overlapping displacements, causing banks to cross each other), the modeling target is formulated as a coupled system:

```
                  Predicted Left Bank:  C_pred + (W_pred / 2)
                             ▲
                             │   W_pred / 2
                             │
                  Predicted Centerline: C_pred = C_current + ΔC
                             │
                             │   W_pred / 2
                             ▼
                  Predicted Right Bank: C_pred - (W_pred / 2)
```

### 2.1 Target Variables
For each transect $i$ along the baseline:
1. **Centerline Lateral Displacement ($\Delta C_i$ in meters):** Orthogonal shift of the channel center axis between time $t$ and $t + \Delta t$.
   * Positive = migration toward the right valley wall.
   * Negative = migration toward the left valley wall.
2. **Channel Width Adjustment ($\Delta W_i$ in meters or $W_{t+\Delta t}$ in meters):** Local widening or narrowing of the active channel.

### 2.2 Reconstructing Vector Banklines
1. Compute the future centerline point coordinates:
   $$X_{C, i} = X_{0, i} + D_{C, \text{pred}, i} \cdot \cos(\theta_i)$$
   $$Y_{C, i} = Y_{0, i} + D_{C, \text{pred}, i} \cdot \sin(\theta_i)$$
2. Offset the bank points along the transect normal:
   $$P_{\text{Left}, i} = P_{C, i} + \frac{W_{\text{pred}, i}}{2} \cdot \vec{n}_i$$
   $$P_{\text{Right}, i} = P_{C, i} - \frac{W_{\text{pred}, i}}{2} \cdot \vec{n}_i$$
3. Sort points sequentially by `Transect_ID` (river chainage).
4. Construct continuous polylines for Left Bank, Centerline, and Right Bank.
5. Apply polynomial / B-spline smoothing (e.g., ArcGIS Pro PAEK algorithm) to maintain topological continuity.

*Guaranteed Property: As long as $W_{\text{pred}} > 0$, the banks can never invert or intersect.*

---

## 3. Spatial Context Window (Upstream Phase Lag)

In fluvial physics (*Ikeda, Parker & Sawai, 1981; Johannesson & Parker, 1989*), river migration is non-local: fluid momentum causes maximum shear stress and bank retreat to lag downstream of bend apexes.

### 3.1 The Sliding Window Architecture
For every target transect $i$, the model receives a contextual window of adjacent transects:
$$\mathbf{W}_i = [\, \text{Transect}_{i-k}, \; \dots, \; \text{Transect}_i, \; \dots, \; \text{Transect}_{i+k} \,]$$
* **Window Size:** $k = 5$ (5 transects upstream, 5 transects downstream $\rightarrow 11$ transects total).
* **Deep Learning Representation:** Input tensor of shape `(batch_size, window_size=11, num_features)`.
* **Tabular Tree Representation:** Engineered spatial lag features across the window (local values, upstream moving averages, and spatial gradients).

### 3.2 Boundary Handling
* At reach extremities ($i < 5$ or $i > N - 5$), edge transects will use **replicate padding** for neural convolutions, while model evaluation focuses on the valid internal reach.

---

## 4. Final Self-Contained Feature Matrix

Because discharge records are excluded, the model relies on historical rates (which implicitly encode past flood work), planform geometry, and terrain:

| Category | Parameter | Derivation / Source | Geomorphic Mechanism |
| :--- | :--- | :--- | :--- |
| **Morphological & Historical** | **Historical Rate (LRR / EPR)** | Existing Tool 1 Output (`river_change_statistics`) | Embodies the multi-decadal momentum and past flood work of the river reach. |
| | **Channel Width ($W$)** | Tool 1 Annual Widths | Alluvial width naturally scales with discharge and controls flow confinement. |
| | **Centerline Curvature ($\kappa = 1/R_c$)** | Fitted spline over 11-transect window | Direct driver of helical secondary circulation and outer-bank attack. |
| | **Curvature-to-Width Ratio ($R_c / W$)** | Ratio of $R_c$ to Channel Width $W$ | Captures the Hickin-Nanson non-linear threshold (peak migration at $2.0 \le R_c/W \le 3.0$; deceleration below 2.0 due to flow separation). |
| | **Historical Width Change ($\Delta W_{\text{hist}}$)** | Tool 1 / Tool 2 Width Deltas | Indicates active reach aggradation (widening) or incision (narrowing). |
| **Topographic (DEM)** | **Channel Bed Gradient / Slope ($S$)** | Centerline elevation drop from DEM | Gravitational driving potential for flow velocity. |
| | **Relative Bank Relief (HAND)** | DEM elevation minus water surface | Controls bank overburden mass and geotechnical failure threshold. |
| **Floodplain Resistance** | **Riparian Buffer NDVI (Continuous)** | 30–50 m buffer from Landsat/Sentinel | Quantitative proxy for root biomass and tensile root reinforcement ($c_r$). |
| | **Riparian LULC (Categorical)** | 30–50 m buffer zonal majority | Land use categorization (cropland vs forest vs built-up). |
| | **Soil Texture & Cohesion** | SoilGrids / National Soil Data | Internal friction angle ($\phi$) and critical shear stress ($\tau_c$). |
| | **Geology / Lithology** | Regional Geological Maps | Bedrock vs alluvial confinement boundaries. |
| **Climate (Gridded)** | **Precipitation ($P$)** | Gridded satellite (CHIRPS / IMD / ERA5) | Regional hydrologic wetness and runoff potential. |
| | **Temperature ($T$)** | ERA5-Land / IMD gridded rasters | Controls evapotranspiration and soil moisture desiccation cycles. |

---

## 5. Comparative Modeling & Benchmarking Framework

The project benchmarks three distinct tiers of model architectures:

```mermaid
graph TD
    subgraph Tier 1: Geomorphic Baselines
        B1["Persistence (Historical LRR/EPR Extrapolation)"]
        B2["Multiple Linear / Ridge Regression"]
    end
    subgraph Tier 2: Tabular Ensembles
        T1["Random Forest Regressor"]
        T2["XGBoost / LightGBM"]
    end
    subgraph Tier 3: Deep Neural Architectures
        D1["Multi-Layer Perceptron (MLP)"]
        D2["1D-CNN (Spatial Sequence along Reach)"]
        D3["Bidirectional LSTM / GRU"]
    end

    B1 --> EVAL["Benchmark Evaluation Suite"]
    B2 --> EVAL
    T1 --> EVAL
    T2 --> EVAL
    D1 --> EVAL
    D2 --> EVAL
    D3 --> EVAL
```

### 5.1 Benchmark Comparison Criteria
Each candidate architecture will be compared across:
1. **Predictive Performance:**
   * Tabular: $\text{RMSE}$ (meters), $\text{MAE}$ (meters), and $R^2$ score against persistence.
   * Planform Vector Metrics: **Hausdorff Distance** and **Modified Hausdorff Distance (MHD)** between ground-truth and reconstructed banklines.
   * Active Channel Polygon: **Intersection over Union (IoU / Dice coefficient)**.
2. **Computational Efficiency:**
   * Training time per epoch (seconds).
   * Total wall-clock time to convergence.
   * Memory footprint and parameter efficiency.
3. **Hyperparameter Dynamics:**
   * Learning rate sensitivity, optimizer performance (AdamW vs SGD), and loss convergence curves.
4. **Data Scaling Laws:**
   * Scaling curves showing performance improvements as dataset size increases (evaluating variations in transect spatial density and temporal historical epochs).

---

## 6. Experimental Rigor: Preventing Spatial Data Leakage

Standard random train/test splits (`shuffle=True`) cause severe **spatial autocorrelation leakage** in river systems (neighboring transects 50 m apart share nearly identical inputs).

### Validation Strategies:
1. **Temporal Block Split (Hindcasting — Primary Validation):**
   * *Train Period:* Earlier historical epochs (e.g., $T_0 \rightarrow T_{n-1}$) predicting $T_n$.
   * *Test Period:* Predict the most recent, **unseen future bankline epoch** ($T_{n+1}$) using data up to $T_n$.
2. **Spatial Reach Split (Generalization Validation):**
   * Train on $70\%$ continuous upstream reach.
   * Test on $30\%$ unseen downstream reach (or k-fold cross-validation across distinct geomorphic reach segments).

---

## 7. Implementation Roadmap & Pipeline Integration

1. **Step 1: Feature Extraction Pipeline (`scripts/feature_extraction.py`):**
   * Generate Centerline from historical Left and Right Banklines.
   * Calculate local curvature ($\kappa$), $R_c/W$ ratio, and channel width ($W$) per transect.
   * Extract floodplain zonal metrics (30–50 m buffer) for Soil, LULC, NDVI, and Geology.
   * Assemble sliding window arrays ($11$-transect spatial context).
2. **Step 2: Model Training & Experiment Engine (`scripts/train_comparative.py`):**
   * PyTorch / Scikit-Learn / XGBoost benchmark harness.
   * Automated logging for epochs, loss curves, and timing.
3. **Step 3: Vector Polyline Reconstructor (`scripts/bankline_reconstructor.py`):**
   * Transform predicted $(\Delta C, \Delta W)$ into vector bankline shapefiles.
   * Apply smoothing and calculate Hausdorff distances against validation banklines.
4. **Step 4: ArcGIS Pro Toolbox Integration (`RiverAnalysisTools.atbx`):**
   * Package the workflow as **Tool 4: River Migration Forecaster** within the existing toolbox.

---
*Document preserved in project knowledge base for implementation alignment.*
