# **RiverAnalysisTools: User Guide**

**Version 1 (Updated May 2026)**

This guide provides comprehensive instructions for setting up, executing, and interpreting the results of the **River Analysis Toolset** within ArcGIS Pro. 

---

### **Table of Contents**
1.  [**Part 1: Welcome & Overview**](#part-1-welcome--overview)
2.  [**Part 2: Getting Started (Installation & Setup)**](#part-2-getting-started-installation--setup)
3.  [**Part 3: Scope, Use Cases, & Theoretical Foundation**](#part-3-scope-use-cases--theoretical-foundation)
4.  [**Part 4: Data Preparation & Digitizing Standards**](#part-4-data-preparation--digitizing-standards)
5.  [**Part 5: Tool Reference & Parameters**](#part-5-tool-reference--parameters)
    *   [Tool 1: River Bank Change Analysis](#tool-1-river-bank-change-analysis)
    *   [Tool 2: Custom Period Change Calculator](#tool-2-custom-period-change-calculator)
    *   [Tool 3: Channel Dynamics Calculator](#tool-3-channel-dynamics-calculator)
6.  [**Part 6: Geomorphic Interpretation Guide**](#part-6-geomorphic-interpretation-guide)
7.  [**Part 7: Algorithmic Implementation Details**](#part-7-algorithmic-implementation-details)
8.  [**Part 8: Critical Limitations & Best Practices**](#part-8-critical-limitations--best-practices)

---

### **Part 1: Welcome & Overview**

The River Analysis Toolset provides a robust, three-part geoprocessing pipeline for the analysis of historical river channel dynamics. By leveraging multi-temporal bankline data, the toolset converts raw spatial geometries into actionable geomorphic statistics.

#### **Author and Vision**
Developed by **Raihan Ahmad Khan** (**raihanahmadkhan@gmail.com**), this toolset originated in 2024 as part of the **Esri India Young Scholar Program**, where it was awarded second prize for its innovative adaptation of shoreline analysis principles to river systems.

Since its inception, the project has evolved from a novel workflow into a high-performance, standalone toolset for ArcGIS Pro. The long-term vision includes the integration of advanced forecasting models (Kalman Filtering, LSTM) and automated bankline extraction from satellite imagery to enable global-scale monitoring of river course evolution.

#### **The Three-Tool Pipeline**

```mermaid
graph TD
    A[Raw Multi-Temporal Banklines] --> B[Tool 1: Bank Change Analysis]
    B --> C["(Transects with Statistics)"]
    B --> D["(Intersection Points)"]
    C --> E[Tool 3: Channel Dynamics Calculator]
    D --> F[Tool 2: Custom Period Calculator]
    F --> G[Updated Transect Statistics]
    G --> E
    E --> H[Geomorphic Classification & Mapping]
```

1.  **River Bank Change Analysis**: The foundational engine. It generates transects, calculates basic bank movement statistics (**NBM**, **EPR**, **LRR**), and measures **annual river widths**.
2.  **Custom Period Change Calculator**: A precision tool for temporal subsets. It calculates **NBM** and **EPR** between any two specific dates, allowing for the isolation of event-based impacts (e.g., specific flood years).
3.  **Channel Dynamics Calculator**: The synthesis engine. It integrates movement data from both banks to classify the river's behavior into geomorphic categories using a data-driven statistical regime.

#### **Acknowledgments**
The methodology and core statistical concepts are inspired by the foundational work of the U.S. Geological Survey's **Digital Shoreline Analysis System (DSAS)**. We acknowledge their pioneering contributions to the field of boundary change analysis.

*Himmelstoss, E.A., Henderson, R.E., Kratzmann, M.G., and Farris, A.S., 2021, Digital Shoreline Analysis System (DSAS) version 5.1 user guide: U.S. Geological Survey Open-File Report 2021-1091, 104 p., https://doi.org/10.3133/ofr20211091.*

---

### **Part 2: Getting Started (Installation & Setup)**

Before you begin, you must ensure your system and ArcGIS Pro environment are correctly configured.

#### **1. System Requirements**
* **ArcGIS Pro:** Version 3.x or later.  
* **Required Python Libraries:** `geopandas`, `joblib`, `scipy`, `numpy`.

#### **2. Environment Setup**
The toolset requires a specific Python environment. It is a best practice to clone the default environment.

**Method 1: Using the ArcGIS Pro GUI (Recommended)**
1. **Open ArcGIS Pro** > **Project** > **Package Manager**.  
2. **Clone Environment:** Click **Manage Environments** > **Clone**. Name it (e.g., `arcgispro-py3-clone`) and click **OK**. This may take several minutes.  
3. **Install Packages:** Once the new environment is **activated**, click **Add Packages** (+ icon). Search for and install: `geopandas`, `joblib`, `scipy`, and `numpy`.
4. **Restart ArcGIS Pro** when prompted.

**Method 2: Using the Command Prompt**
1. Close ArcGIS Pro.  
2. Open the **Python Command Prompt**.  
3. **Clone:** `conda create --name arcgispro-py3-clone --clone arcgispro-py3`
4. **Activate:** `activate arcgispro-py3-clone`
5. **Install:** `conda install --channel conda-forge geopandas joblib scipy numpy`
6. **Switch ArcGIS Pro** to the new environment in Package Manager and restart.

#### **3. Loading the Toolbox**
1. **Save the Toolbox:** Save the `RiverAnalysisTools.atbx` file to a known location.  
2. **Add Toolbox Connection:** In the **Catalog** pane, right-click **Toolboxes** > **Add Toolbox**. Browse and select `RiverAnalysisTools.atbx`.

---

### **Part 3: Scope, Use Cases, & Theoretical Foundation**

#### **1. Scope & Target Audience**
The River Analysis Toolset is designed for professional **fluvial geomorphologists**, **hydraulic engineers**, **environmental consultants**, and **academic researchers**. While the tools are built on a robust geoprocessing engine, they are optimized for:
*   **Alluvial Rivers**: Best suited for single-thread meandering or wandering rivers where lateral migration is the dominant geomorphic process.
*   **Infrastructure Management**: Essential for assessing risk to bridges, roads, and pipelines situated within active floodplains.
*   **Policy & Planning**: Providing data for land-use zoning, riparian buffer enforcement, and flood risk mapping.
*   **Legal Evidence**: Supporting claims of land loss (erosion) or gain (accretion) in cadastral and riparian boundary disputes.

#### **2. Detailed Geomorphic Use Cases**
*   **Meander Migration Modeling**: Long-term tracking of meander bend translation and rotation to predict future channel positions.
*   **Channel Capacity Analysis**: Using width-change statistics as a proxy for identifying reaches prone to aggradation (narrowing) or degradation (widening).
*   **Restoration Monitoring**: Evaluating the success of river restoration or bank stabilization projects (e.g., comparing "Before" and "After" erosion rates).
*   **Post-Event Forensic Analysis**: Quantifying the exact geomorphic impact of an extreme flood event by comparing banklines from immediately before and after the flood.

#### **3. Theoretical Foundation: The Planimetric Reference Frame**
The toolset is built upon the **Baseline and Transect Method**, a standard in planimetric (2D) boundary analysis popularized by the USGS for coastal shoreline studies (DSAS). 

##### **Why Banklines Instead of Centerlines?**
Traditional river migration analysis often relies on **Centerline Shift**. While useful for general reach-scale trends, centerline analysis masks **Channel Asymmetry**. For example:
*   A channel can widen without the centerline moving (Both banks eroding).
*   A channel can migrate laterally while narrowing or widening at different rates.
By analyzing individual banklines, this toolset allows you to calculate **Net Bank Movement (NBM)** for each side independently. This reveals the true nature of the change: is the river migrating parallel, or is it expanding?

##### **The Reference Frame Concept**
In fluvial systems, everything is moving. To measure movement, you need a fixed **Reference Frame**. This toolset implements this by placing a stable **Baseline** outside the active floodplain. This baseline acts as a geometric "ruler." Transects cast from this baseline intersect historical banklines, converting complex 2D shapes into a 1D coordinate system of "distances from baseline." This mathematical transformation allows for the application of robust linear statistics (EPR, LRR) that are otherwise difficult to calculate on irregular spatial paths.

---

### **Part 4: Data Preparation & Digitizing Standards**

To ensure the toolset functions correctly, your input data must adhere to strict spatial and geometric standards. **Failure to follow these rules will result in incorrect measurements or tool failure.**

#### **1. The Concept of the Baseline**
The baseline is a stable reference line placed outside the active river channel. 
*   **Why it's used**: It acts as the "zero-point" or "starting line" for all measurements. By measuring the distance from a fixed baseline to the moving banklines over time, we can calculate the exact rate of change.
*   **Placement**: It should be placed inland, roughly parallel to the general trend of the river. 
*   **The "No Crossing" Rule**: The river bank should **never** cross the baseline. If it does, the tool will return negative distances, which will break the NBM and Rate calculations.

#### **2. Digitizing Your Banklines**
*   **Direction Matters**: You **must** digitize all banklines in the direction of the river's flow (**Upstream to Downstream**). 
*   **The Right Bank Requirement**: The "Automatic Baseline" tool specifically uses the **Right Bank** (looking downstream) as its template. It offsets the line to the "right" of the digitizing direction. If you digitize downstream-to-upstream, the baseline will be placed *inside* the river channel instead of inland.
*   **Defining Left and Right**: In this toolset, "Left" and "Right" are always defined relative to an observer looking **downstream**.

#### **3. Critical Spatial Requirements**
*   **Projected Coordinate Systems (PCS)**: You **must** use a projected system (e.g., UTM). The tool calculates linear distances. If your data is in a Geographic System (Decimal Degrees), the results will be mathematically invalid.
*   **Consistent Dating**: Your bankline features must have a **Date Field**. Ensure the dates are consistent across layers (e.g., all YYYY format or all DD/MM/YYYY).

---

### **Part 5: Tool Reference & Parameters**

## **Tool 1: River Bank Change Analysis**

This is the primary tool for generating transects and calculating foundational statistics. It performs spatial intersections between measurement transects and multi-temporal bank lines.

#### **Detailed Parameters & Technical Rationale**

| Parameter | Type | Rationale & Implementation Details | Recommended Range |
| :--- | :--- | :--- | :--- |
| **Input Left/Right Bank** | Feature Layer | Input polyline geometries. The tool requires at least one. The **Right Bank** is used as the seed for automatic baseline generation. | N/A |
| **Date Field** | String | Used to temporalize the data. The tool parses strings and dates to identify the "Earliest" and "Latest" banklines for NBM calculation. | N/A |
| **Generate Baseline Automatically?** | Boolean | Uses the **most recent** Right Bank line. Implementation: `PAEK` smoothing followed by `shapely.offset_curve`. | `true` (usually) |
| **Baseline Offset Distance** | Linear Unit | Defines the "Zero-Point" of your ruler. **Technical Note**: Must be large enough so the river never crosses the baseline, otherwise distances become negative or zero. | 1.5x max channel width |
| **Baseline Smoothing** | Linear Unit | Tolerance for the `PAEK` algorithm. High values remove meander noise; low values preserve it. **Warning**: Too much smoothing can lead to transects that miss the bank entirely. | 500m - 2000m |
| **Transect Spacing** | Linear Unit | The density of your analysis. **Note**: Should be consistent with the resolution of your imagery (e.g., don't use 5m spacing for 30m Landsat data). | 25m - 200m |
| **Transect Length** | Linear Unit | The reach of your "ruler." **Requirement**: Must be greater than the `Baseline Offset Distance` to ensure it crosses all historical positions. | > Offset + max migration |
| **Transect Smoothing Distance** | Linear Unit | Controls the "Orientation Guide." The tool samples the baseline at this distance to calculate the average perpendicular vector. **Crucial for preventing transect crossing in bends.** | 2x - 3x meander width |

#### **Interpreting the Results**

The primary output (**river_change_statistics**) contains the transects with the following fields:

*   **NBM_YYYY_YYYY_[L/R]_m**: Net Bankline Movement. The total lateral shift between the earliest and latest available dates.
    *   **Positive (+)**: **Accretion** (The bank moved into the channel).
    *   **Negative (-)**: **Erosion** (The bank moved away from the channel).
*   **EPR_[L/R]_m_yr**: End Point Rate. The total NBM divided by the time elapsed between the first and last measurements.
*   **LRR_[L/R]_m_yr**: Linear Regression Rate. The slope of a best-fit line through all available measurement points. Statistically more robust for datasets with >2 years.
*   **LRR_[L/R]_R2**: The R-squared value for the linear regression, indicating how well the trend fits the data points.
*   **Width_YYYY_m**: The Euclidean distance between the left and right bank intersections for that specific year.

---

## **Tool 2: Custom Period Change Calculator**

This tool allows for targeted analysis between any two specific dates. It is ideal for quantifying the impact of extreme weather events or comparing multi-decadal trends.

#### **Core Requirements**

To run this tool, you must have already executed Tool 1 and saved the **Output Intersection Points**. These points contain the raw distance data required for the new calculations.

#### **Detailed Parameters**

| Parameter | Description |
| :--- | :--- |
| **Input Transects with Statistics** | The transect layer from Tool 1. New fields will be appended here. |
| **Input Intersection Points** | The point layer generated by Tool 1 containing all historical intersections. |
| **Input Baseline** | The same baseline used in Tool 1 to ensure measurement consistency. |
| **Date Field** | The field in the intersection points layer containing the dates. |
| **Start Date & End Date** | Select the exact dates you wish to compare. The tool will find the corresponding bank positions for every transect. |

#### **Results**

The tool appends new fields to your transects attribute table:
*   **NBM_YYYY_YYYY_[L/R]_m**: Net movement for the specific period.
*   **EPR_YYYY_YYYY_[L/R]_m_yr**: Annual rate of change for the period.

---

## **Tool 3: Channel Dynamics Calculator**

The final synthesis engine. This tool integrates the movement data from both the left and right banks to classify the overall geomorphic behavior of the channel.

#### **Detailed Parameters**

| Parameter | Description |
| :--- | :--- |
| **Input Transects with NBM Statistics** | The transect layer containing NBM fields for both banks for the same period. |
| **Input Left/Right Bank NBM Field** | Select the pair of NBM fields (e.g., `NBM_1984_2022_L_m` and `NBM_1984_2022_R_m`). |

#### **The Classification Regime**

The tool decomposes bank movement into two reach-scale metrics:

1.  **Width Change**: `Width_Change = -(NBM_L + NBM_R)`
    *   **Positive (+)**: Widening (banks moving away from each other).
    *   **Negative (-)**: Narrowing (banks moving towards each other).
2.  **Lateral Migration**: `Migration = (NBM_L - NBM_R) / 2`
    *   **Positive (+)**: Shift towards the Right.
    *   **Negative (-)**: Shift towards the Left.

#### **Geomorphic Process Scenarios**

| Scenario | Classification Example | Geomorphic Indication |
| :--- | :--- | :--- |
| Both Banks Stable | **Stable Channel** | The channel is in a state of dynamic equilibrium. |
| One Bank Stable, One Eroding | **Moderate Asymmetrical Widening (Right Bank Erosion)** | Typical of outer-bank erosion in meander bends or localized bank failure. |
| One Bank Stable, One Accreting | **Slight Asymmetrical Narrowing (Left Bank Accretion)** | Indicates point bar development or vegetation encroachment on one side. |
| Both Banks Active | **High Channel Widening with Slight Lateral Migration to the Right** | Complex state indicating massive bank retreat on both sides with a dominant shift. |

---

### **Part 6: Geomorphic Interpretation Guide**

This section translates numerical outputs into geomorphic insights.

```mermaid
graph TD
    nbm["Input: NBM_L & NBM_R"] --> width["Width Change: -(NBM_L + NBM_R)"]
    nbm --> mig["Migration: (NBM_L - NBM_R)/2"]
    
    width --> w_deg["Calculate σ_Width"]
    mig --> m_deg["Calculate σ_Migration"]
    
    w_deg --> process[Geomorphic Process Classification]
    m_deg --> process
    
    process --> stable[Stable Channel]
    process --> asymmetric["Asymmetrical Widening/Narrowing"]
    process --> complex["Complex Migration & Expansion"]
```

#### **Reach-Scale Dynamics**

| Metric Relationship | Interpretation | Geomorphic Indication |
| :--- | :--- | :--- |
| **High Widening + Zero Migration** | Channel Expansion | Indicates bank retreat on both sides, common in unstable braided systems. |
| **Zero Widening + High Migration** | Reach Migration | The classic meander shift. Erosion perfectly balanced by accretion. |
| **High Narrowing + High Migration** | Avulsion/Abandonment | Point bar growing aggressively, pushing the channel into a narrower path. |

#### **Bank-Level Scenarios**
*   **Asymmetrical Widening**: Only one bank is eroding while the other remains stable. Common in "incised" reaches.
*   **LRR vs. EPR**: If $LRR \gg EPR$, the rate of change is **accelerating** over time. If $LRR \ll EPR$, the change may have been caused by a single historical event followed by stabilization.

---

### **Part 7: Algorithmic Implementation Details**

```mermaid
flowchart LR
    subgraph Baseline_Gen [Baseline Engineering]
    A[Input Right Bank] --> B[PAEK Smoothing]
    B --> C[Shapely Vector Offset]
    end
    
    subgraph Transect_Gen [Measurement Engine]
    C --> D[Orientation Guide]
    D --> E["Tangent Sampling +/- 0.1m"]
    E --> F[Orthogonal Transects]
    end
    
    subgraph Statistics [Rate Math]
    F --> G[Bank Intersections]
    G --> H[LRR: Linear Regression]
    G --> I[EPR: End Point Rate]
    end
```

#### **1. Baseline Engineering: Parallel Offset Engine**
The quality of the baseline determines the accuracy of every subsequent measurement. The tool uses a high-performance geometric engine:
*   **PAEK Smoothing**: The input bankline is generalized using the **Polynomial Approximation with Exponential Kernel (PAEK)** algorithm. 
    *   **The Math**: PAEK calculates a smoothed position $P'$ for every point by applying a weighted average to neighboring coordinates within a sliding window. The weight $w$ for each neighbor at distance $d$ is determined by an **Exponential Kernel**:
      $$w = e^{-\frac{d^2}{2\sigma^2}}$$
      where $\sigma$ is the user-defined **Smoothing Tolerance**.
    *   **Technical Rationale**: This specific algorithm is used because it preserves the macro-scale curvature of river meanders while eliminating high-frequency noise from manual digitizing or sensor resolution limits. Without this smoothing, the resulting baseline would be "jagged," causing measurement transects to intersect or cross each other in tight bends.
*   **Parallel Offset Logic**: The smoothed line is converted to a `shapely` geometry.
    *   **Join Style**: Uses a `round` join style with `quad_segs=8`. This ensures that as the baseline curves around meanders, the offset remains continuous and geometrically valid without sharp "mitre" spikes.
    *   **High Performance**: The tool leverages multi-core processing (`joblib`) when reaches exceed 100 segments.

#### **2. Transect Orientation: The Tangent Sampling Method**
The orientation of a transect is the single most critical factor in determining the accuracy of migration rates. 

*   **Why Orientation Matters**: To measure true lateral shift, a transect must act as a perfectly orthogonal "ruler" relative to the river's path. If a transect is skewed (not perpendicular), it will measure a diagonal path, resulting in an overestimation of the actual movement—a geometric error known as the **Hypotenuse Bias**.
*   **The Danger of Crossing Transects**: In sharp meander bends, simple perpendiculars calculated from a raw baseline often converge and cross each other. 
    *   **Geomorphic Distortion**: Crossing transects result in "Double-Counting," where the same physical bank location is measured twice from different angles, while neighboring sections of the bank are missed entirely.
    *   **Statistical Invalidity**: Crossing violates the assumption of independent longitudinal sampling, rendering reach-scale averages and standard deviations mathematically unreliable.

##### **Implementation: The Smoothed Orientation Guide**
To solve these issues, the tool decouples the **Transect Origin** from the **Transect Angle**:
1.  **Origin**: The transect starts at Point $P$ on the baseline (at the user-defined `Spacing`).
2.  **Angle Logic**: The tool identifies the corresponding location on a heavily smoothed **Orientation Guide** (Point $P_{guide}$). 
3.  **Tangent Sampling**: It samples two points on the guide at $\pm0.1m$ around $P_{guide}$.
    *   The tangent angle $\theta$ is calculated as $\operatorname{atan2}(y_{next} - y_{prev}, x_{next} - x_{prev})$.
    *   The transect is cast at $\theta + \pi/2$.
4.  **Result**: This ensures that transects remain parallel to their neighbors and perpendicular to the **reach-scale trend** of the river, effectively "fanning out" correctly without crossing, even in complex bends.

#### **3. Temporal Logic & Rate Math**
*   **Date Support**: The tool supports a variety of date formats, including `DD/MM/YYYY`, `YYYY/MM/DD`, `MM/DD/YYYY`, `YYYY-MM-DD`, and pure `YYYY` strings.
*   **LRR Calculation**: The Linear Regression Rate is calculated using `scipy.stats.linregress`. 
    *   Dates are converted to **Ordinal Days** (days since Year 1). 
    *   The resulting slope (meters/day) is multiplied by **365.25** to provide a scientifically accurate annual rate.
*   **Sign Convention (Left Bank Inversion)**: Geometrically, a bank moving "inland" has an increasing distance from the baseline. However, for the Left Bank, the tool **inverts** this signal (`NBM = -NBM`). This ensures that **Positive (+)** always represents **Accretion** (movement towards the channel) and **Negative (-)** always represents **Erosion** for both banks.

#### **4. Geometry Sanitization & Data Integrity**
1.  **Coordinate Stripping**: All $Z$ (elevation) and $M$ (measure) coordinates are stripped to force a pure 2D Euclidean analysis.
2.  **Multipart-to-Singlepart**: Complex geometries (MultiLines) are exploded into individual segments to ensure every part of a fragmented bankline is captured.
3.  **Global Selection Clearing**: The tool automatically clears any active selections on input layers to prevent accidental data truncation.

#### **5. Statistical Foundation: Contextual σ-Thresholding**
The tool uses a scale-independent approach where magnitudes are relative to the specific river's behavior:
*   **The Stability Filter**: A bank is classified as **Stable** if its movement is within $\pm0.25\sigma_{NBM}$ (Standard Deviation of the entire bank movement population).
*   **Independent Degree Mapping**: Unlike simple classifiers, the magnitude of "Widening" or "Migration" (Slight, Moderate, High) is calculated using the **specific $\sigma$ for that metric** ($\sigma_{Width}$ or $\sigma_{Migration}$). This ensures that a "High Widening" classification is statistically significant relative to the widening trends of that specific reach.

---

### **Part 8: Critical Limitations & Best Practices**

While the River Analysis Toolset provides a high-performance quantitative framework, users must be aware of its inherent scientific and geometric limitations.

#### **1. Mathematical & Statistical Limitations**
*   **The Linearity Assumption (LRR)**: The Linear Regression Rate (LRR) assumes that river migration is a continuous, constant process. In reality, fluvial dynamics are often **episodic**—a river may remain stable for years and then shift 50 meters in a single monsoon season. LRR "smooths" these events into a decadal average, which may mask the true intensity of short-term hazards.
*   **Temporal Resolution Error**: If your `Date` field only contains years (e.g., `2010`, `2020`), the tool assumes a mid-year or start-of-year position for its ordinal math. This can introduce a potential error of up to $\pm1$ year in the rate calculation, which is significant for short-period studies (< 5 years).
*   **The σ-Threshold Sensitivity**: The stability thresholds (0.25σ) are data-driven. While this makes them scale-independent, it also means that in a **highly active** river system, a "Stable" classification might still represent several meters of movement that simply fall within the lower quartile of the distribution.

#### **2. Geomorphic & Spatial Limitations**
*   **Planform (2D) Bias**: This is a **planimetric** tool. It measures lateral shift only. It cannot account for **vertical changes** (incision or aggradation). A channel that is deepening significantly but staying laterally stable will be classified as "Stable," missing a critical geomorphic signal.
*   **Braided River Complexity**: The "Left/Right Bank" model is optimized for single-thread (alluvial) channels. In highly **braided systems** with multiple active channels and mid-channel islands, the tool's 2-bank approach may oversimplify the geomorphic reality.
*   **Smoothing Trade-offs**: High PAEK smoothing is required to prevent transect crossing, but excessive smoothing can "clip" the peaks of sharp meanders or mask small-scale features like localized bank failures or "scallops."

#### **3. Best Practices & Warnings**
> [!WARNING]
> **Source Error Propagation**: Your results include the combined error of source imagery (RMSE) and digitizing precision. If imagery has a 30m resolution, an "Erosion" of 5m is statistically meaningless (sub-pixel noise).

> [!IMPORTANT]
> **Seasonal Consistency**: Always compare banklines captured during the same hydrological stage (e.g., post-monsoon low flow). Comparing a high-flow bankline with a low-flow bankline will result in false "Widening" or "Narrowing" signals.

> [!CAUTION]
> **Baseline Proximity**: If a river migrates **across** your baseline, distance values will flip sign, causing catastrophic calculation errors. Always place your baseline significantly inland of the maximum historical flood limit.

**Final Advice**: The toolset is a **decision-support system**, not a replacement for field observation. Numerical results should always be validated against high-resolution imagery and, where possible, ground-truthed field data.