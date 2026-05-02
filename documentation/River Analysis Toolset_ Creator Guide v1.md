# **River Analysis Toolset: Creator Guide**

**Version 1.0**

This technical guide provides step-by-step instructions for a GIS analyst or developer to create the entire three-tool **River Analysis Toolset** and embed the scripts into a single, self-contained toolbox file (.atbx).

### **Part 1: System Requirements & Environment Setup**

Before creating the tool, you or any end-user must complete the one-time environment setup.

#### **1\. System Requirements**

* **ArcGIS Pro:** Version 3.x or later.  
* **Required Python Libraries:** geopandas, joblib, scipy, numpy.

#### **2\. Environment Setup**

This step is critical and must be completed before the tool can be run. It is a one-time setup.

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

### **Part 2: Creating the Self-Contained Toolbox**

1. **Save the Scripts:** Save all three Python scripts to a known location.  
2. **Create a New Toolbox:** In the ArcGIS Pro **Catalog** pane, right-click on a folder and select New \> Toolbox (.atbx). Name it RiverTools.atbx.

### **Tool 1: River Bank Change Analysis**

1. **Add Script Tool:** Right-click on RiverTools.atbx and select New \> Script.  
2. **General Tab:**  
   * **Name:** RiverBankChangeAnalysis  
   * **Label:** 1\. River Bank Change Analysis  
   * **Summary:** Calculates historical rates of change (NBM, EPR, LRR) and widths for riverbanks.  
   * **Description:** This is the primary tool in the workflow. It takes multi-temporal bank line data and generates a series of parallel, orthogonal transects. It then calculates foundational statistics including Net Bankline Movement (NBM), End Point Rate (EPR), Linear Regression Rate (LRR), and the river width for each unique year in the dataset. The outputs of this tool are the required inputs for the other tools in the toolset.  
3. **Parameters Tab:** Add the 13 parameters exactly as listed in the table below.

| Label | Category | Data Type | Type | Default Value | Dependencies | Description |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| Input Left Bank Feature Class | Input Data | Feature Layer | Optional | (none) |  | (Optional) The feature layer containing the historical polylines for the left bank of the river. |
| Input Right Bank Feature Class | Input Data | Feature Layer | Optional | (none) |  | The feature layer for the right bank. This is **required** if "Generate Baseline Automatically?" is checked and must be digitized upstream to downstream. |
| Date Field | Input Data | String | Required | (none) |  | The name of the field in the bank line layers that contains the date of each feature. |
| Generate Baseline Automatically? | Baseline Configuration | Boolean | Required | true |  | If checked, the tool generates a smooth baseline by offsetting the most recent right bank line. |
| Input Manual Baseline Feature Class | Baseline Configuration | Feature Layer | Derived | (none) | Generate... \= false | A user-provided line feature to serve as the baseline. |
| Baseline Offset Distance | Baseline Configuration | Linear Unit | Derived | 2000 Meters | Generate... \= true | The distance to offset the baseline from the smoothed right bank. |
| Baseline Smoothing Tolerance | Baseline Configuration | Linear Unit | Derived | 1000 Meters | Generate... \= true | Controls the generalization of the right bank before the offset is created. Higher values give a smoother baseline. |
| Output Baseline | Output | Feature Class | Optional | baseline | Generate... \= true | (Optional) Provide a path to save the automatically generated baseline. |
| Output Transects Feature Class | Output | Feature Class | Required | river\_change\_statistics |  | The main output of the tool, containing transects and all calculated statistics. |
| Transect Spacing | Transect Configuration | Linear Unit | Required | 50 Meters |  | The interval distance between each measurement transect along the baseline. Smaller values lead to more transects and more processing time. Choose a value that is consistent with your base imagery/data for the bank lines. For example, if banklines were derived from Landsat 8 which has 30m resolution, using 10 Meters is not very useful. |
| Transect Length | Transect Configuration | Linear Unit | Required | 3000 Meters |  | The length of each transect. Must be long enough to cross all historical bank lines. This value will always have to be higher than Baseline Offset Distance. |
| Transect Smoothing Distance | Transect Configuration | Linear Unit | Required | 6000 Meters |  | **Critical parameter.** Ensures transects are parallel on curves. A good starting value is 1.5 to 2 times the width of the tightest river meander. |
| Output Intersection Points | Output | Feature Class | Optional | intersects |  | (Optional) Saves every measurement point. **Required** by the "Custom Period Change Calculator" tool. |

4. **Execution Tab:** Copy the **entire contents** of RiverAnalysisTool.py and paste it into the Expression code block.  
5. **Validation Tab:** Copy **only the ToolValidator class** from RiverAnalysisTool.py and paste it into the Code Block.

### **Tool 2: Custom Period Change Calculator**

1. **Add Script Tool** to RiverTools.atbx.  
2. **General Tab:**  
   * **Name:** CustomPeriodChangeCalculator  
   * **Label:** 2\. Custom Period Change Calculator  
   * **Summary:** Calculates Net Bankline Movement (NBM) and End Point Rate (EPR) between two user-specified dates.  
   * **Description:** This tool performs a targeted analysis for a specific period of interest. It uses the raw intersection points and the original baseline to calculate the NBM and EPR for both banks between any two user-selected dates. The results are added as new, dynamically named fields to the main transects feature class.  
3. **Parameters Tab:** Add the following **6 parameters**.

| Label | Category | Data Type | Type | Dependencies | Description |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Input Transects with Statistics | Input Data | Feature Layer | Required |  | The transect feature class produced by the **1\. River Bank Change Analysis** tool. The new calculated fields will be added to this layer. |
| Input Intersection Points | Input Data | Feature Layer | Required |  | The intersection points feature class produced by the **1\. River Bank Change Analysis** tool. This contains the raw data needed for the calculation. |
| Input Baseline Feature Class | Input Data | Feature Layer | Required |  | The baseline feature class that was used to generate the transects in Tool 1\. Providing this directly ensures all measurements are consistent. |
| Date Field | Input Data | String | Required |  | The name of the field in the Input Intersection Points layer that contains the bank line dates. |
| Start Date | Analysis Period | Date | Required |  | Use the calendar widget to select the start of the analysis period. Ignore the time component; it will be handled by the tool. Ensure the date exactly matches the date in your Input Intersection Points . |
| End Date | Analysis Period | Date | Required |  | Use the calendar widget to select the end of the analysis period. Ignore the time component; it will be handled by the tool. Ensure the date exactly matches the date in your Input Intersection Points . |

4. **Execution and Validation:**  
   * **Execution Tab:** Copy the **entire contents** of CustomPeriodChangeCalculator.py into the Expression code block.  
   * **Validation Tab:** Copy **only the ToolValidator class** from CustomPeriodChangeCalculator.py into the Code Block. Add the helper functions used by the validator class in the validation tab as well otherwise an error will be raised.

### **Tool 3: Channel Dynamics Calculator**

1. **Add Script Tool** to RiverTools.atbx.  
2. **General Tab:**  
   * **Name:** ChannelDynamicsCalculator  
   * **Label:** 3\. Channel Dynamics Calculator  
   * **Summary:** Calculates and classifies channel width change, lateral migration, and the dominant geomorphic process from any pair of NBM fields.  
   * **Description:** This is the final synthesis engine. It takes any pair of Net Bankline Movement (NBM) fields and calculates higher-level statistics, classifying the dominant geomorphic process (e.g., "Asymmetrical Widening") for each transect. It creates fields for the raw numerical change, the classified degree of change, and a final descriptive summary.  
3. **Parameters Tab:** Add the following 3 parameters.

| Label | Category | Data Type | Type | Dependencies | Description |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Input Transects with NBM Statistics | Input Data | Feature Layer | Required |  | The transect feature class produced by the **1\. River Bank Change Analysis** tool. The new calculated fields will be added to this layer. Must contain at least one pair of NBM fields. |
| Input Left Bank NBM Field | Field Selection | String | Required | Input Transects... | A dropdown list of available Left Bank NBM fields. Choose the time period you want to analyze. |
| Input Right Bank NBM Field | Field Selection | String | Required | Input Transects... | A dropdown list of available Right Bank NBM fields. Choose the time period you want to analyze. |

4. **Execution and Validation:**  
   * **Execution Tab:** Copy the **entire contents** of ChannelDynamicsCalculator.py into the Expression code block.  
   * **Validation Tab:** Copy **only the ToolValidator class** from ChannelDynamicsCalculator.py into the Code Block.

After completing these steps, your RiverTools.atbx file will be a complete, self-contained, three-part toolset.