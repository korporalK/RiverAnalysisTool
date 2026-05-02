# **River Analysis Toolset: User Guide**

**Version 1 (Updated May 2026)**

This guide provides comprehensive instructions for setting up, executing, and interpreting the results of the **River Analysis Toolset** within ArcGIS Pro. 

---

### **Table of Contents**
1.  [**Part 1: Scope, Use Cases, and Theoretical Foundation**](#part-1-scope-use-cases-and-theoretical-foundation)
2.  [**Part 2: Introduction to the Toolset**](#part-2-introduction-to-the-toolset)
3.  [**Part 3: System Requirements & Setup**](#part-3-system-requirements-setup)
4.  [**Part 4: Loading the Toolbox**](#part-4-loading-the-toolbox)
5.  [**Part 5: Tool Reference & Parameters**](#part-5-tool-reference-parameters)
    *   [Tool 1: River Bank Change Analysis](#tool-1-river-bank-change-analysis)
    *   [Tool 2: Custom Period Change Calculator](#tool-2-custom-period-change-calculator)
    *   [Tool 3: Channel Dynamics Calculator](#tool-3-channel-dynamics-calculator)
6.  [**Part 6: Algorithmic Implementation Details**](#part-6-algorithmic-implementation-details)
7.  [**Part 7: Geomorphic Interpretation Guide**](#part-7-geomorphic-interpretation-guide)
8.  [**Part 8: Critical Limitations & User Guidance**](#part-8-critical-limitations-user-guidance)

---

### **Part 1: Scope, Use Cases, and Theoretical Foundation**

The River Analysis Toolset is a specialized planimetric analysis suite designed for **fluvial geomorphologists**, **river engineers**, **environmental consultants**, and **GIS researchers**. It provides a quantitative framework for assessing how river channels shift, widen, or narrow over time.

#### **1. Scope & Target Audience**
This toolset is ideal for anyone working with historical spatial data (satellite imagery, aerial photos, or cadastral maps) who needs to move beyond visual assessment to rigorous, data-driven geomorphic classification. It is particularly useful for:
*   **Government Agencies**: For floodplain zoning and land-use planning.
*   **Infrastructure Engineers**: For assessing the risk of river-bank erosion to bridges, roads, and embankments.
*   **Ecologists**: For monitoring the loss or gain of riparian habitats.
*   **Legal Professionals**: For resolving land ownership disputes related to river boundary changes (alluvion and avulsion).

#### **2. Practical Use Cases**
*   **Reach-Scale Monitoring**: Quantifying the annual migration rates of a specific river reach to identify "hotspots" of erosion.
*   **Impact Assessment**: Isolating the geomorphic impact of an upstream dam or a major flood event using targeted temporal analysis.
*   **Channel Stability Analysis**: Classifying a river into "Stable," "Widening," or "Narrowing" reaches to prioritize river training works.
*   **Historical Reconstruction**: Creating a long-term (multi-decadal) record of river behavior for academic research or environmental baselining.

#### **3. Theoretical Foundation**
Geomorphologically, river channels are dynamic systems that seek an equilibrium between sediment load and discharge. The **Baseline and Transect Method** used in this toolset is a planimetric (2D) approach to "Planform Change." 

While many researchers use centerlines for migration analysis, bankline analysis provides a more granular view of **Channel Asymmetry**. By measuring the movement of individual banks, we can distinguish between **Parallel Migration** (where both banks shift in one direction) and **Channel Expansion** (where banks move apart). This toolset uses the "Reference Frame" theory—placing a stable baseline outside the active floodplain to act as a fixed spatial benchmark, similar to how the USGS Digital Shoreline Analysis System (DSAS) operates in coastal environments.

---

### **Part 2: Introduction to the Toolset**

The River Analysis Toolset provides a robust, three-part geoprocessing pipeline for the analysis of historical river channel dynamics. By leveraging multi-temporal bankline data, the toolset converts raw spatial geometries into actionable geomorphic statistics.

#### **Author and Vision**

Developed by **Raihan Ahmad Khan** (**raihanahmadkhan@gmail.com**), this toolset originated in 2024 as part of the **Esri India Young Scholar Program**, where it was awarded second prize for its innovative adaptation of shoreline analysis principles to river systems.

Since its inception, the project has evolved from a novel workflow into a high-performance, standalone toolset for ArcGIS Pro. The long-term vision includes the integration of advanced forecasting models (Kalman Filtering, LSTM) and automated bankline extraction from satellite imagery to enable global-scale monitoring of river course evolution.


#### **Acknowledgments**

The methodology and core statistical concepts are inspired by the foundational work of the U.S. Geological Survey's **Digital Shoreline Analysis System (DSAS)**. We acknowledge their pioneering contributions to the field of boundary change analysis.

*Himmelstoss, E.A., Henderson, R.E., Kratzmann, M.G., and Farris, A.S., 2021, Digital Shoreline Analysis System (DSAS) version 5.1 user guide: U.S. Geological Survey Open-File Report 2021-1091, 104 p., https://doi.org/10.3133/ofr20211091.*

#### **The Three-Tool Pipeline**

The toolset is organized into a logical workflow, though each tool can be used independently if the required input fields are present.

1.  **River Bank Change Analysis**: The foundational engine. It generates transects, calculates basic bank movement statistics (**NBM**, **EPR**, **LRR**), and measures **annual river widths**.
2.  **Custom Period Change Calculator**: A precision tool for temporal subsets. It calculates **NBM** and **EPR** between any two specific dates, allowing for the isolation of event-based impacts (e.g., specific flood years or post-dam construction).
3.  **Channel Dynamics Calculator**: The synthesis engine. It integrates movement data from both banks to classify the river's behavior into geomorphic categories (e.g., "High Asymmetrical Widening," "Slight Lateral Migration") using a data-driven statistical regime.

### **Part 3: System Requirements & Setup**

Before you begin, you must ensure your system and ArcGIS Pro environment are correctly configured.

#### **1\. System Requirements**

* **ArcGIS Pro:** Version 3.x or later.  
* **Required Python Libraries:** geopandas, joblib, scipy, numpy.

#### **2\. Environment Setup**

The toolset requires a specific Python environment with the libraries listed above. It is a best practice to clone the default environment to avoid conflicts. You only need to do this once.

**Method 1: Using the ArcGIS Pro GUI (Recommended)**

1. **Open ArcGIS Pro** and go to the **Project** tab, then select **Package Manager**.  
2. **Clone the Default Environment:**  
   * Click the **Manage Environments** button (wrench icon).  
   * In the Manage Environments window, click **Clone**.  
   * Give the new environment a name (e.g., arcgispro-py3-clone) and click **OK**. This process may take several minutes.  
   * Once cloning is complete, ensure the new environment (arcgispro-py3-clone) is **activated** (it should have a checkmark next to it).  
3. **Install the Required Packages:**  
   * With the new environment active, click the **Add Packages** button (+ icon).  
   * In the search bar, type geopandas and press Enter.  
   * Select geopandas from the list and click **Install**. Accept the confirmation to install dependencies.  
   * Repeat this search-and-install process for joblib, scipy, and numpy.  
4. **Restart ArcGIS Pro** when prompted to complete the setup.

**Method 2: Using the Command Prompt**

1. **Close ArcGIS Pro.**  
2. Open the **Python Command Prompt** (found in the Windows Start Menu under the ArcGIS folder).  
3. **Clone the Default Environment:** Run the command: conda create \--name arcgispro-py3-clone \--clone arcgispro-py3  
4. **Activate the New Environment:** activate arcgispro-py3-clone  
5. **Install the Required Libraries:** conda install \--channel conda-forge geopandas joblib scipy numpy  
6. **Switch ArcGIS Pro to the New Environment:** Open ArcGIS Pro, go to Project \> Package Manager, select arcgispro-py3-clone from the "Active Environment" dropdown, and restart.

### **Part 4: Loading the Toolbox**

1. **Save the Toolbox:** Save the RiverTools.atbx file to a known location on your computer.  
2. **Add Toolbox Connection:** In the ArcGIS Pro **Catalog** pane, right-click on Toolboxes and select Add Toolbox. Browse to and select the RiverTools.atbx file.

### **Part 5: Tool Reference & Parameters**

This section details the inputs, parameters, and outputs for the three core tools in the pipeline.

## **Tool 1: River Bank Change Analysis**

This is the primary tool for generating transects and calculating foundational statistics. It performs spatial intersections between measurement transects and multi-temporal bank lines.

#### **Data Preparation**

*   **Coordinate System**: All input bank lines must be in a **projected coordinate system** (e.g., UTM). The tool calculates distances in the units of this system (e.g., meters). Geographical systems (Latitude/Longitude) are not supported as they do not provide accurate linear measurements.
*   **Digitizing Direction**: The right bank line **must be digitized from upstream to downstream**. This is critical for the automatic baseline generation algorithm, which uses the line's direction to determine the "right" side (inland) for the offset.

##### **Detailed Parameters & Technical Rationale**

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

The tool appends four new fields to your transects attribute table:
*   **NBM_YYYY_YYYY_[L/R]_m**: Net movement for the specific period.
*   **EPR_YYYY_YYYY_[L/R]_m_yr**: Annual rate of change for the period.

## **Tool 3: Channel Dynamics Calculator**

The final synthesis engine. This tool integrates the movement data from both the left and right banks to classify the overall geomorphic behavior of the channel. It uses a data-driven statistical approach to determine the magnitude of change.

#### **Detailed Parameters**

| Parameter | Description |
| :--- | :--- |
| **Input Transects with NBM Statistics** | The transect layer containing NBM fields for both banks for the same period. |
| **Input Left/Right Bank NBM Field** | Select the pair of NBM fields (e.g., `NBM_1984_2022_L_m` and `NBM_1984_2022_R_m`). |

#### **The Classification Regime**

The tool moves beyond simple rates by decomposing bank movement into two fundamental components: **Width Change** and **Lateral Migration**.

1.  **Width Change**: The net change in the channel's width.
    *   `Width_Change = -(NBM_L + NBM_R)`
    *   **Positive (+)**: Widening (banks moving away from each other).
    *   **Negative (-)**: Narrowing (banks moving towards each other).
2.  **Lateral Migration**: The net shift of the channel's centerline.
    *   `Migration = (NBM_L - NBM_R) / 2`
    *   **Positive (+)**: Shift towards the Right.
    *   **Negative (-)**: Shift towards the Left.

#### **Statistical Thresholds (The Magnitude of Change)**

The tool calculates the **Standard Deviation (σ)** for NBM, Width Change, and Migration across your entire dataset. This ensures the classification is tailored to the specific energy and scale of your river.

*   **Stability Threshold**: A bank is considered "Stable" if its movement is less than **0.25σ** of the total NBM.
*   **Degree of Change**:
    *   **Slight**: Change < 1σ.
    *   **Moderate**: 1σ ≤ Change < 2σ.
    *   **High**: Change ≥ 2σ.

#### **Geomorphic Process Scenarios**

The tool generates a descriptive **Process** field based on the following logic:

| Scenario | Classification Example | Geomorphic Indication |
| :--- | :--- | :--- |
| Both Banks Stable | **Stable Channel** | The channel is in a state of dynamic equilibrium. |
| One Bank Stable, One Eroding | **Moderate Asymmetrical Widening (Right Bank Erosion)** | Typical of outer-bank erosion in meander bends or localized bank failure. |
| One Bank Stable, One Accreting | **Slight Asymmetrical Narrowing (Left Bank Accretion)** | Indicates point bar development or vegetation encroachment on one side. |
| Both Banks Active (Widening/Narrowing + Migration) | **High Channel Widening with Slight Lateral Migration to the Right** | A complex state indicating massive bank retreat on both sides with a dominant shift in one direction. Common during major flood events. |

#### **Results**

The tool appends the following fields:
*   **WidthChange_[period]_m**: Numerical net change in width.
*   **Migration_[period]_m**: Numerical net lateral shift.
*   **Process_[period]**: The rich, descriptive geomorphic classification.
*   **WidthChange_Degree_[period]**: Magnitude of widening/narrowing (Slight, Moderate, High).
*   **Migration_Degree_[period]**: Magnitude of lateral shift.

### **Part 6: Algorithmic Implementation Details**

This section provides the mathematical and computational logic behind the toolset's core functions.

#### **1. Baseline Engineering: PAEK + Shapely Offset**

The quality of the baseline determines the accuracy of every subsequent measurement. The "Automatic Baseline" workflow is implemented as follows:

1.  **PAEK Smoothing**: The input bankline is generalized using the **Polynomial Approximation with Exponential Kernel (PAEK)** algorithm. This calculates a smoothed path by applying a weighted average to coordinates within a sliding window. This is critical because raw digitized lines often contain high-frequency noise that would result in a "jagged" baseline.
2.  **Vector Offset**: The smoothed line is converted to a `shapely` geometry. The `offset_curve` function is called with a specific `join_style='round'`. 
    *   **Math**: The algorithm calculates the normal vector for every point on the line and moves the point along that vector by the `Baseline Offset Distance`.
    *   **Directionality**: Because the Right Bank is digitized upstream-to-downstream, a negative distance in `offset_curve` consistently places the line on the "right" side of the vector path—which is inland and away from the river channel.

#### **2. Transect Orientation: The Tangent Sampling Method**

Simply casting transects at 90° from a curved baseline leads to the "crossing problem" in tight meanders. To solve this, the tool uses a **Smoothed Orientation Guide**:

1.  **Sampling**: For every transect origin point (Point $P$), the tool identifies the corresponding location on the heavily smoothed **Orientation Guide** (Point $P_{guide}$).
2.  **Tangent Calculation**: The tool samples two points on the guide: $P_{prev}$ (at distance $-0.1m$) and $P_{next}$ (at distance $+0.1m$).
3.  **Normal Vector**: 
    *   The tangent angle $\theta$ is calculated as $\operatorname{atan2}(y_{next} - y_{prev}, x_{next} - x_{prev})$.
    *   The transect angle is then defined as $\theta + \pi/2$.
4.  **Result**: This ensures that all transects in a local reach are oriented based on the **reach-scale trend** rather than local curvature noise, effectively keeping them parallel even in sharp bends.

#### **3. Geometry Sanitization & Data Integrity**

River bankline data from different sources (Landsat, Sentinel, Digitized Maps) often has inconsistent geometry types. The tool performs a multi-stage sanitization before calculating intersections:

1.  **Coordinate Stripping**: All $Z$ (elevation) and $M$ (measure) coordinates are stripped to force a pure 2D Euclidean plane analysis.
2.  **Multipart-to-Singlepart**: Complex geometries (MultiLines) are exploded into individual segments. This prevents "skipping" of intersections in cases where a bankline segment might be non-contiguous.
3.  **Global Selection Clearing**: The tool automatically clears any active selections on input layers. This prevents the common "subset error" where only a few transects are processed because the user forgot to clear a selection in ArcGIS Pro.

#### **4. Statistical Foundation: σ-Based Thresholding**

The tool moves away from "absolute" thresholds (e.g., "5m is High") because river dynamics are scale-dependent. A 10m shift is massive for a small stream but negligible for the Brahmaputra.

1.  **Standard Deviation (σ)**: The tool calculates the $\sigma$ of the **entire dataset distribution** for each specific metric (NBM, Width Change, Migration).
2.  **The 0.25σ Stability Filter**: To account for digitizing errors and sensor noise, any movement within $\pm0.25\sigma$ is classified as **Stable**. This ensures that the results highlight geomorphically significant changes rather than statistical noise.
3.  **Classification Matrix**:
    *   **Slight**: $|Change| < 1\sigma$
    *   **Moderate**: $1\sigma \le |Change| < 2\sigma$
    *   **High**: $|Change| \ge 2\sigma$

### **Part 7: Geomorphic Interpretation Guide**

This section translates the numerical outputs into geomorphic insights.

#### **Reach-Scale Dynamics**

The relationship between **Width Change** and **Migration** reveals the dominant regime of the reach:

| Metric Relationship | Interpretation | Geomorphic Indication |
| :--- | :--- | :--- |
| **High Widening + Zero Migration** | Channel Expansion | Indicates bank retreat on both sides, common in unstable braided systems or during extreme flood events. |
| **Zero Widening + High Migration** | Reach Migration | The classic meander shift. Erosion on the outer bank is perfectly balanced by accretion on the inner bank. |
| **High Narrowing + High Migration** | Avulsion/Abandonment | Often seen when a channel is being abandoned or a point bar is growing aggressively, pushing the channel into a narrower path. |

#### **Bank-Level Scenarios**

*   **Asymmetrical Widening**: Only one bank is eroding while the other remains stable. This is common in "incised" reaches where the channel is eating into a high terrace on one side.
*   **Asymmetrical Narrowing**: One bank is stable while the other is accreting. This often indicates the gradual stabilization of a reach, perhaps due to vegetation growth or human intervention (e.g., embankments).
*   **LRR vs. EPR**: If $LRR \gg EPR$, it indicates that the rate of change is **accelerating** over time. If $LRR \ll EPR$, the change may have been caused by a single historical event followed by stabilization.

### **Part 8: Critical Limitations & User Guidance**

While the River Analysis Toolset is a powerful analytical engine, its results are only as good as the input data and the user's understanding of its limitations. 

#### **1. Potential Limitations**

*   **Planimetric (2D) Limitation**: This toolset measures **lateral shift only**. It does not capture changes in bank height, bathymetry, or sediment volume. A "narrowing" result in the tool does not necessarily mean the river is carrying less water; it could be deepening (incising).
*   **Measurement Aliasing**: If the time interval between your bankline captures is too large (e.g., 20 years), the tool may miss significant meander "cutoff" events or complex oscillatory behavior, leading to an underestimation of the true cumulative movement.
*   **The "Braided River" Challenge**: The baseline/transect logic is designed for single-threaded channels. In highly braided systems with multiple islands and anabranches, the tool will only measure the outermost banklines. Users should analyze individual threads as separate features if needed.
*   **Geometric Smoothing Trade-off**: High smoothing for the baseline and orientation guide prevents transect crossing but can also "dampen" the detection of very localized, sharp bank failure events.

#### **2. Critical Warnings & Guidance**

> [!WARNING]
> **Source Error Propagation**: Always remember that your results include the combined error of your source imagery (RMSE) and your digitizing precision. If your imagery has a 30m resolution, an "Erosion" result of 5m is statistically meaningless and should be treated as "Stable."

> [!IMPORTANT]
> **Seasonal Consistency**: Ensure that all banklines in a single analysis were captured during the same hydrological season (e.g., always use post-monsoon imagery). Comparing a dry-season bankline (narrow) with a monsoon-season bankline (wide) will result in false "Width Change" values that do not reflect actual geomorphic movement.

> [!CAUTION]
> **Baseline Proximity**: If a river migrates **across** your baseline, the distance values will flip from positive to negative (or vice versa), which can cause catastrophic errors in the NBM and Rate calculations. Always place your baseline far enough into the floodplain that the river is unlikely to reach it during the analysis period.

#### **3. Final Advice**
Always use **Tool 1 (Intersections)** to visually inspect your measurement points before relying on the final statistics. If the points are "missing" the bank in certain bends, it is a sign that your `Baseline Smoothing` or `Transect Length` needs adjustment.