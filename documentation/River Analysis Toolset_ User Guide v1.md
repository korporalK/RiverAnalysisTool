# **River Analysis Toolset: User Guide**

**Version 1.0**

This guide provides all the necessary information for an end-user to set up, run, and interpret the results from the **River Analysis Toolset** in ArcGIS Pro.

### **Part 1: Introduction to the Toolset**

This toolset provides a powerful, three-part pipeline for the comprehensive analysis of historical river channel change. It is designed to move from raw data to insightful, quantitative results in a logical workflow.

#### **About the Author and Project**

This toolset was created and developed by **Raihan Ahmad Khan**. For questions, feedback, or collaboration inquiries, please contact: **raihanahmadkhan@gmail.com**.

The project was first envisioned in 2024 as part of the **Esri India Young Scholar Program**. It began as a novel workflow that adapted the powerful capabilities of the USGS Digital Shoreline Analysis System (DSAS)—an extension for the older ArcMap software—to the unique challenges of river course analysis. This innovative workflow earned second prize in the prestigious competition.

Building on that success, the project has evolved. In September 2025, it was re-engineered and released as this independent, standalone toolbox for the modern ArcGIS Pro environment, specifically designed from the ground up for robust and efficient river analysis.

The vision for this toolset is to continue expanding its capabilities. Future versions aim to incorporate advanced forecasting features (such as Kalman Filtering and LSTM models) and to build an automated pipeline for extracting historical bank lines from global satellite imagery. The ultimate goal is to create a massive, open dataset of historical river banks to enable global-scale analysis of river course changes.

#### **Acknowledgments**

The methodology and core statistical concepts of this toolset are inspired by and built upon the foundational work of the U.S. Geological Survey's **Digital Shoreline Analysis System (DSAS)**. We gratefully acknowledge their pioneering contributions to the field of shoreline and boundary change analysis.

*Himmelstoss, E.A., Henderson, R.E., Kratzmann, M.G., and Farris, A.S., 2021, Digital Shoreline Analysis System (DSAS) version 5.1 user guide: U.S. Geological Survey Open-File Report 2021-1091, 104 p., https://doi.org/10.3133/ofr20211091.*

#### **The Three-Tool Workflow**

1. **1\. River Bank Change Analysis**: The foundational tool. It takes your raw, multi-temporal bank line data and calculates the fundamental statistics for bank movement (**Net Bankline Movement \- NBM**, End Point Rate \- EPR, Linear Regression Rate \- LRR) and **annual river widths**.  
2. **2\. Custom Period Change Calculator**: A targeted analysis tool. It allows you to calculate the **NBM** and **EPR** between any two specific dates of your choice, which is perfect for isolating the impact of specific events (like a major flood or a new dam).  
3. **3\. Channel Dynamics Calculator**: The final synthesis engine. It takes the NBM data calculated by either of the first two tools and classifies the river's behavior into detailed geomorphic categories (e.g., "High Asymmetrical Widening," "Slight Lateral Migration"), complete with a measure of the change's magnitude.

### **Part 2: System Requirements & Setup**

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

### **Part 3: Loading the Toolbox**

1. **Save the Toolbox:** Save the RiverTools.atbx file to a known location on your computer.  
2. **Add Toolbox Connection:** In the ArcGIS Pro **Catalog** pane, right-click on Toolboxes and select Add Toolbox. Browse to and select the RiverTools.atbx file.

## **Tool 1: River Bank Change Analysis**

This is the primary tool for generating transects and calculating foundational statistics.

#### **Data Preparation**

* **Coordinate System:** All input bank lines must be in a **projected coordinate system** (e.g., UTM). The tool calculates distances in the units of this system (e.g., meters).  
* **Digitizing Direction:** The right bank line **must be digitized from upstream to downstream**. This is critical for automatic baseline generation.

#### **Interpreting the Results**

The primary output (river\_change\_statistics) will contain:

* **NBM (Net Bankline Movement) Fields:** The total bank movement between the earliest and latest dates, with the years in the field name (e.g., NBM\_1984\_2022\_L\_m). A **negative (-)** value signifies **Erosion**, and a **positive (+)** value signifies **Accretion**.  
* **EPR & LRR Fields:** The rate of change for each bank (in meters/year).  
* **Width Fields:** A separate field for each unique year in your data, showing the measured river width (e.g., Width\_2010\_m).

## **Tool 2: Custom Period Change Calculator**

Use this tool to analyze change over a specific time period. This is useful for isolating the impact of a single flood event or comparing different decades of change.

#### **Understanding the Parameters**

* **Input Transects with Statistics:** Select the main transect feature class that was created by the **1\. River Bank Change Analysis** tool. The new statistics for your custom period will be added as new fields to this layer.  
* **Input Intersection Points:** Select the intersection points feature class that was created by the **1\. River Bank Change Analysis** tool. This layer contains the raw measurement data needed to perform the new calculations.  
* **Date Field:** The dropdown list is automatically populated with date-compatible fields from your Input Intersection Points layer. Select the field that contains the bank line dates.  
* **Input Baseline Feature Class:** Select the same baseline feature class that was used to create the transects in Tool 1\. This ensures your new calculations are measured from the exact same reference, which is critical for consistency.  
* **Start Date & End Date:** Use the calendar widgets to define the time period you want to analyze. The tool is robust; for each transect, it will find the earliest and latest available bank lines that fall within this specified range and use them for the calculation.

#### **Results**

This tool adds **four new fields** to your river\_change\_statistics attribute table, named according to the years of the dates you selected (e.g., NBM\_2010\_2015\_L\_m and EPR\_2010\_2015\_L\_myr).

## **Tool 3: Channel Dynamics Calculator**

This is the final synthesis engine for classifying the overall behavior of the river channel.

#### **Understanding the Parameters**

* **Input Transects with NBM Statistics:** Select your river\_change\_statistics feature class. This layer should now contain one or more pairs of NBM fields from either Tool 1 or Tool 2\.  
* **Input Left Bank NBM Field / Input Right Bank NBM Field:** These dropdown lists are automatically populated with all the Net Bankline Movement (NBM) fields found in your input layer. Choose the specific pair of fields (representing a single time period) that you wish to analyze and classify.

#### **Results**

This tool adds five new fields to your transects file, with the analysis period in the field name:

* **WidthChange\_\[period\]\_m**: The net change in width for the chosen period. (+) is widening, (-) is narrowing.  
* **Migration\_\[period\]\_m**: The net lateral shift of the channel. (+) is a shift towards the right bank, (-) is a shift towards the left bank.  
* **WidthChange\_Degree\_\[period\]**: A text field classifying the magnitude of width change as "Slight," "Moderate," or "High" based on the statistical distribution of your data.  
* **Migration\_Degree\_\[period\]**: A text field classifying the magnitude of lateral migration as "Slight," "Moderate," or "High."  
* **Process\_\[period\]**: A rich, descriptive summary of the channel's behavior, complete with the magnitude of change (e.g., "High Asymmetrical Widening," "Slight Lateral Migration"). This field is perfect for creating powerful thematic maps.

### **Part 7: Methodological Concepts and Rationale**

This section provides a deeper look into the scientific and mathematical concepts that power the toolset. Understanding these principles will give you greater confidence in your results and help you make more informed decisions about your analysis parameters.

#### **Core Measurement Principle: The Baseline and Transect Method**

The entire toolset is built on a well-established geomorphic measurement technique.

1. **Baseline:** A stable reference line is created parallel to the general trend of the river, but offset into a location that the river has never occupied (the floodplain). This line acts as the "zero point" or the start of our ruler.  
2. **Transects:** A series of straight lines (transects) are cast at regular intervals, perpendicular to the baseline. These transects act as the measurement lines.  
3. **Intersections:** The tool finds the exact point where each transect crosses each historical bank line.  
4. **Measurement:** For each intersection point, the tool calculates the precise distance from the baseline. It is the **change in these distances over time** that allows us to quantify the river's movement.

#### **Automated Baseline Generation: Why it's Sophisticated**

Creating a clean, accurate baseline is critical. The "Generate Baseline Automatically?" option uses a powerful workflow to ensure a high-quality result.

* A simple offset of a raw bank line would be jagged and geometrically complex. The tool first **smooths** the most recent right bank line to capture its general trend. Then, it uses the advanced offset\_curve algorithm from the shapely library. This algorithm is designed to create a true, geometrically correct parallel line that correctly handles sharp river bends without creating the self-intersections or "knots" that simpler methods would.  
* **The Importance of Direction:** The entire concept of "right" is relative to the direction of flow. The tool assumes your right bank line is digitized **from upstream to downstream**. This allows it to consistently place the baseline on the correct side of the river.

#### **Transect Generation: The "Smoothed Orientation Guide" Method**

Simply casting transects at a 90-degree angle from a curved baseline causes them to "fan out" and cross each other, which is geometrically incorrect for analysis.

* **The Problem:** The angle of a curve changes at every point. Calculating a perpendicular from each point results in non-parallel transects.  
* **The Solution:** Our tool uses a more sophisticated **hybrid method**. It creates a heavily smoothed copy of your baseline in the background, which acts as an "orientation guide."  
  1. The starting point of each transect is placed on your **original, precise baseline** for accurate spacing.  
  2. The **angle** of the transect is then calculated by being perfectly perpendicular to the much smoother **orientation guide**.  
* **The Result:** This forces all transects within a curve to share a similar, stable orientation based on the river's average trend, guaranteeing that they are parallel and solving the crossing problem. This is controlled by the critical **Transect Smoothing Distance** parameter.

#### **Bankline Change Statistics (Tool 1\)**

* **NBM (Net Bankline Movement):** The most fundamental statistic. It is the total distance a bank has moved between the earliest and latest dates in your dataset. It is a direct measurement of the total change, but it doesn't describe the rate.  
  * **Convention:** A **negative (-)** value always signifies **Erosion** (the bank has moved away from the channel), and a **positive (+)** value always signifies **Accretion** (the bank has moved into the channel).  
* **EPR (End Point Rate):** The simplest rate calculation.  
  * **Formula:** EPR \= NBM / Time Elapsed  
  * It's easy to calculate and understand, but it only uses two data points (the first and the last) and ignores all the bank line data in between. It can be misleading if the river's behavior has changed over time.  
* **LRR (Linear Regression Rate):** A more statistically robust rate.  
  * This method uses **all** of the historical bank line positions for a given transect. It calculates a best-fit straight line (a linear regression) through all the data points and the slope of that line is the LRR. Because it uses all the data, it is less sensitive to unusual positions (outliers) at the start or end of your time period and often provides a better representation of the long-term average rate of change.  
* **River Width:** A direct and simple measurement. For each year where a transect crosses both the left and right bank, the tool calculates the direct Euclidean distance between the two intersection points.

#### **Channel Dynamics Classification (Tool 3\)**

This tool moves beyond simple rates to classify the river's behavior.

* **Core Concept:** The change at any transect can be decomposed into two fundamental components: a change in the channel's **width** and a **lateral shift** of the entire channel.  
* **Formulas:**  
  * Width\_Change \= \-(NBM\_L \+ NBM\_R)  
  * Migration \= (NBM\_L \- NBM\_R) / 2  
* **Statistical Classification:** To add a degree of magnitude (e.g., "Slight" vs. "High"), the tool uses a data-driven approach. It first calculates the **standard deviation (σ)** of all the NBM values in your dataset. This value represents the "normal" amount of change for your specific river.  
  * A bank is considered **"Stable"** if its movement is very small (within \+/- 0.25σ).  
  * The "degree" of change (Slight, Moderate, High) is then classified based on whether the movement falls within 1σ, between 1σ and 2σ, or is greater than 2σ.  
* **Final Synthesis:** The tool combines the state of each bank (Stable, Eroding, Accreting) with the classified degree of change to produce the final, rich Dominant\_Process description, giving you a powerful, single-statement summary of the river's behavior at every point.