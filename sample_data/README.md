# Sample Data: Multi-Temporal Historical River Banklines

This directory contains pre-processed, topologically validated multi-epoch historical river bankline shapefiles ready for immediate testing with **RiverAnalysisTools**.

---

## 🗺️ Spatial & Coordinate Reference
* **Projected Coordinate System**: `WGS_1984_UTM_Zone_43N`
* **Projection**: Transverse Mercator
* **Geographic Coordinate System**: `GCS_WGS_1984` (Datum: D_WGS_1984)
* **Linear Unit**: Meter ($1.0\text{ m}$)
* **EPSG Code**: `32643`

---

## 📂 Included Shapefiles

### 1. `left_bank.shp`
* **Geometry Type**: Polyline (`LineString`)
* **Description**: Multi-epoch digitized left bank boundaries from upstream to downstream.
* **Epochs Covered**: 13 temporal survey intervals spanning 2000 to 2024.
* **Key Attribute Fields**: `Date` (Text `DD/MM/YYYY`, e.g., `26/11/2013`) and `Uncy_m` (Double, positional uncertainty in meters).

### 2. `right_bank.shp`
* **Geometry Type**: Polyline (`LineString`)
* **Description**: Multi-epoch digitized right bank boundaries from upstream to downstream.
* **Epochs Covered**: 13 temporal survey intervals matching the left bank epochs.
* **Key Attribute Fields**: `Date` (Text `DD/MM/YYYY`, e.g., `26/11/2013`) and `Uncy_m` (Double, positional uncertainty in meters).

---

## 🚀 Quick Execution with Tool 1 (`RiverBankChangeAnalysis`)

To test the toolset immediately without preparing custom data:
1. Open ArcGIS Pro and navigate to **RiverAnalysisTools.pyt**.
2. Open **1. River Bank Change Analysis**.
3. Set the parameters:
   * **Input Left Bank**: `sample_data/left_bank.shp`
   * **Input Right Bank**: `sample_data/right_bank.shp`
   * **Date Field**: `Date`
   * **Transect Spacing**: `100.0` (meters)
   * **Transect Length**: `3000.0` (meters)
   * **Baseline Placement**: `Left of River Channel`
   * **Output Workspace**: Your target `.gdb`
4. Click **Run**.
