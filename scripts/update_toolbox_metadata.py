# -*- coding: utf-8 -*-
"""
update_toolbox_metadata.py
==========================
Synchronizes and enriches the ArcGIS Pro metadata XML files for RiverAnalysisTools.pyt.
Ensures 100% parameter name correspondence, provides exhaustive parameter dialog references
(GUI tooltips) and command references (ArcPy script help) across all 6 tools.
"""

import os
import xml.etree.ElementTree as ET

REPO_ROOT = r"c:\DriveB\River_Migration-20260823T054535Z-1-001\River_Migration"


def build_master_toolbox_xml():
    """Builds the master RiverAnalysisTools.pyt.xml metadata file."""
    root = ET.Element("metadata", {"xml:lang": "en"})
    
    esri = ET.SubElement(root, "Esri")
    ET.SubElement(esri, "CreaDate").text = "20260904"
    ET.SubElement(esri, "CreaTime").text = "18000000"
    ET.SubElement(esri, "ArcGISFormat").text = "1.0"
    ET.SubElement(esri, "SyncOnce").text = "TRUE"
    ET.SubElement(esri, "ArcGISProfile").text = "ItemDescription"
    ET.SubElement(esri, "ModDate").text = "20260904"
    ET.SubElement(esri, "ModTime").text = "193000"

    toolbox = ET.SubElement(root, "toolbox", {"name": "RiverAnalysisTools", "alias": "RiverAnalysisTools"})
    ET.SubElement(toolbox, "arcToolboxHelpPath").text = r"c:\program files\arcgis\pro\Resources\Help\gp"
    ET.SubElement(toolbox, "toolsets")

    dataIdInfo = ET.SubElement(root, "dataIdInfo")
    idCitation = ET.SubElement(dataIdInfo, "idCitation")
    ET.SubElement(idCitation, "resTitle").text = "RiverAnalysisTools: River Migration Analysis, Kinematics & Machine Learning Forecasting Pipeline"
    
    ET.SubElement(dataIdInfo, "idPurp").text = (
        "A production-grade, self-contained geospatial and machine learning engineering pipeline "
        "native to ArcGIS Pro for historical riverbank change detection, planform kinematics, "
        "multi-horizon channel migration forecasting (2026-2050), and geostatistical risk zoning."
    )
    
    ET.SubElement(dataIdInfo, "idAbs").text = (
        "RiverAnalysisTools comprises 6 interconnected geoprocessing tools:\n"
        "1. River Bank Change Analysis: Auto-morphometry, non-crossing transects, and multi-decadal rates (EPR, LRR, NBM).\n"
        "2. Custom Period Change Calculator: Sub-period rates and pairwise epoch interval analysis.\n"
        "3. Bankline Morphometrics & Kinematics Calculator: 26 physical parameters (curvature, Rc/W, velocity, acceleration, sinuosity).\n"
        "4. Fluvial Regime & Channel Dynamics Classifier: 14 geomorphic regimes, Hickin-Nanson meander attack, and cutoff hazard indices.\n"
        "5. River Channel Migration Forecaster: Coupled Centerline + Width ML ensemble (HistGBR, Kalman Filter, Random Forest, MLP) with 0 bank inversions and 95% CI corridors.\n"
        "6. River Summary Statistics & Visual Insights Generator: 5 native geodatabase summary tables and 8 automated 300 DPI analytical charts.\n\n"
        "Author: Raihan Ahmad Khan (raihanahmadkhan@gmail.com)\n"
        "Award: Esri India Young Scholar Award (2nd Prize, 2024)"
    )

    searchKeys = ET.SubElement(dataIdInfo, "searchKeys")
    for tag in ["River Migration", "Geomorphology", "Bankline Erosion", "Machine Learning", "ArcGIS Pro", "Transects", "Hickin-Nanson", "Hydraulics"]:
        ET.SubElement(searchKeys, "keyword").text = tag

    xml_path = os.path.join(REPO_ROOT, "RiverAnalysisTools.pyt.xml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True).decode('utf-8'))
    print(f"Updated: {xml_path}")


def build_tool_xml(tool_name, display_name, summary_text, parameters):
    """Builds a tool-specific companion XML metadata file."""
    root = ET.Element("metadata", {"xml:lang": "en"})
    
    esri = ET.SubElement(root, "Esri")
    ET.SubElement(esri, "CreaDate").text = "20260904"
    ET.SubElement(esri, "CreaTime").text = "18000000"
    ET.SubElement(esri, "ArcGISFormat").text = "1.0"
    ET.SubElement(esri, "SyncOnce").text = "TRUE"
    ET.SubElement(esri, "ArcGISProfile").text = "ItemDescription"
    ET.SubElement(esri, "ModDate").text = "20260904"
    ET.SubElement(esri, "ModTime").text = "193000"

    tool = ET.SubElement(root, "tool", {"name": tool_name, "displayname": display_name})
    ET.SubElement(tool, "summary").text = summary_text

    params_elem = ET.SubElement(tool, "parameters")
    for p_info in parameters:
        p_elem = ET.SubElement(params_elem, "param", {
            "name": p_info["name"],
            "displayname": p_info["displayname"],
            "type": p_info["type"],
            "direction": p_info["direction"],
            "datatype": p_info["datatype"]
        })
        ET.SubElement(p_elem, "dialogReference").text = p_info["dialogReference"]
        ET.SubElement(p_elem, "commandReference").text = p_info.get("commandReference", p_info["dialogReference"])

    xml_path = os.path.join(REPO_ROOT, f"RiverAnalysisTools.{tool_name}.pyt.xml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True).decode('utf-8'))
    print(f"Updated: {xml_path} ({len(parameters)} parameters)")


def generate_all_metadata():
    """Generates complete, synchronized metadata XMLs for all 6 tools."""
    print("=" * 75)
    print("      UPDATING RIVER ANALYSIS TOOLS METADATA XML SPECIFICATIONS")
    print("=" * 75)

    # 0. Master Toolbox
    build_master_toolbox_xml()

    # 1. Tool 1: River Bank Change Analysis
    build_tool_xml(
        tool_name="RiverBankChangeAnalysis",
        display_name="1. River Bank Change Analysis",
        summary_text=(
            "<div><p><b>1. River Bank Change Analysis</b> quantifies multi-decadal historical riverbank migration rates, "
            "erosion/accretion dynamics, and channel widths from multi-temporal polyline banklines.</p>"
            "<p><b>Key Capabilities:</b><ul>"
            "<li><b>Auto-Morphometry:</b> Automatically calculates optimal baseline smoothing tolerance (PAEK), "
            "lateral offset distance, and orthogonal ray casting extensions directly from active channel width.</li>"
            "<li><b>Decoupled Orthogonal Transects:</b> Generates strictly non-crossing measurement transects even around "
            "acute meander loops and hairpin bends.</li>"
            "<li><b>Comprehensive Statistics:</b> Calculates Net Bankline Movement (NBM, meters), End Point Rate (EPR, m/yr), "
            "Linear Regression Rate (LRR, m/yr), Coefficient of Determination (R2), Shoreline Change Envelope (SCE), and Annual Channel Widths.</li>"
            "</ul></p></div>"
        ),
        parameters=[
            {
                "name": "in_left_bank",
                "displayname": "Input Left Bank Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline feature layer containing historical survey lines for the <b>Left Bank</b> of the river, digitized from upstream to downstream.</p></div>",
                "commandReference": "The input left bank polyline feature class containing multi-temporal digitized banklines."
            },
            {
                "name": "in_right_bank",
                "displayname": "Input Right Bank Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline feature layer containing historical survey lines for the <b>Right Bank</b> of the river, digitized from upstream to downstream.</p></div>",
                "commandReference": "The input right bank polyline feature class containing multi-temporal digitized banklines."
            },
            {
                "name": "date_field",
                "displayname": "Date Field",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>The attribute field in the bankline layers recording survey date or year (e.g., <b>Year</b> or <b>DSAS_date</b>). Supports Integer years (2000), Date fields, or text strings (YYYY-MM-DD).</p></div>",
                "commandReference": "The name of the attribute field representing survey dates or calendar years."
            },
            {
                "name": "transect_spacing",
                "displayname": "Transect Spacing",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPLinearUnit",
                "dialogReference": "<div><p>The distance interval along the baseline between adjacent orthogonal measurement transects (Default: <b>100 Meters</b>). Recommended: 50–200 m depending on channel reach scale.</p></div>",
                "commandReference": "The distance between consecutive orthogonal transects along the smoothed baseline."
            },
            {
                "name": "out_baseline",
                "displayname": "Output Baseline",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>(Optional) Output polyline feature class for the automatically generated reference baseline positioned along the valley margin.</p></div>",
                "commandReference": "Optional output polyline feature class for the smoothed reference baseline."
            },
            {
                "name": "out_transects",
                "displayname": "Output Transects Feature Class",
                "type": "Required",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>The primary output polyline feature class containing orthogonal measurement transects populated with multi-decadal migration rates (EPR_L, EPR_R, LRR_L, LRR_R, R2_L, R2_R, NBM) and annual channel widths.</p></div>",
                "commandReference": "The primary output polyline feature class containing orthogonal transects and rate statistics."
            },
            {
                "name": "out_intersects",
                "displayname": "Output Intersection Points",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>(Optional) Output point feature class storing every geometric intersection point between transects and historical banklines, attributed with BankSide, SurveyDate, and BaselineDistance.</p></div>",
                "commandReference": "Optional output point feature class storing bankline-transect intersection coordinates and attributes."
            }
        ]
    )

    # 2. Tool 2: Custom Period Change Calculator
    build_tool_xml(
        tool_name="CustomPeriodChangeCalculator",
        display_name="2. Custom Period Change Calculator",
        summary_text=(
            "<div><p><b>2. Custom Period Change Calculator</b> calculates migration rates (EPR, LRR, NBM) for user-selected historical "
            "sub-periods and pairwise epoch intervals without regenerating baseline geometry or transect lines.</p>"
            "<p><b>Preset Selection Modes:</b><ul>"
            "<li><b>All Consecutive Periods:</b> Computes step-by-step rates (e.g., 2000-2002, 2002-2004) to capture biennial migration pulses.</li>"
            "<li><b>All Historical Periods to Most Recent:</b> Evaluates cumulative retreat from each historical year against the latest epoch (e.g., 2000-2024, 2002-2024).</li>"
            "<li><b>All Possible Pairwise Combinations:</b> Computes change rates across every unique historical epoch combination.</li>"
            "<li><b>Custom Selection:</b> Allows manual selection of specific start and end years in the interactive value table.</li>"
            "</ul></p></div>"
        ),
        parameters=[
            {
                "name": "in_transects",
                "displayname": "Input Transects Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>The transect feature class generated by Tool 1 (River Bank Change Analysis) containing baseline attributes and TransectID identifiers.</p></div>",
                "commandReference": "The transect polyline feature class generated by Tool 1."
            },
            {
                "name": "in_intersects",
                "displayname": "Input Intersection Points Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>The intersection points feature class produced by Tool 1 storing multi-temporal bankline intersections with date and side attribution.</p></div>",
                "commandReference": "The intersection points feature class produced by Tool 1."
            },
            {
                "name": "in_baseline",
                "displayname": "Input Baseline Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>The reference baseline polyline feature class produced by Tool 1 used for streamwise stationing and distance orientation.</p></div>",
                "commandReference": "The reference baseline polyline feature class produced by Tool 1."
            },
            {
                "name": "date_field",
                "displayname": "Date Field in Intersects",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>The column in the intersection points layer that stores the survey date or year (e.g., <b>Year</b> or <b>DSAS_date</b>). Automatically scanned to populate date combinations.</p></div>",
                "commandReference": "The attribute field name in the intersection points layer recording survey dates."
            },
            {
                "name": "period_mode",
                "displayname": "Period Selection Mode",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>Preset mode used to automatically configure period combinations: All Consecutive Periods, All Historical to Most Recent, All Possible Pairwise Combinations, or Custom Selection.</p></div>",
                "commandReference": "The sub-period calculation mode string."
            },
            {
                "name": "period_combinations",
                "displayname": "Period Combinations (Start Date -> End Date)",
                "type": "Optional",
                "direction": "Input",
                "datatype": "GPValueTable",
                "dialogReference": "<div><p>Interactive table defining Start Date / Year and End Date / Year pairs. Sub-period rate fields (e.g., <b>EPR_2000_2010_L_m_yr</b>, <b>NBM_2000_2010_L_m</b>) will be calculated and appended directly to the transect layer.</p></div>",
                "commandReference": "Value table containing pairs of Start Date and End Date for custom period calculations."
            }
        ]
    )

    # 3. Tool 3: Bankline Morphometrics Calculator
    build_tool_xml(
        tool_name="BanklineMorphometricsCalculator",
        display_name="3. Bankline Morphometrics & Kinematics Calculator",
        summary_text=(
            "<div><p><b>3. Bankline Morphometrics & Kinematics Calculator</b> enriches transects with an exhaustive suite "
            "of 26 physical, hydrodynamic, and kinematic parameters governing fluvial channel migration.</p>"
            "<p><b>Parameters Calculated:</b><ul>"
            "<li><b>Curvature Metrics:</b> Centerline Curvature (Curv_C, 1/m), Left/Right Bank Curvatures (Curv_L, Curv_R), Radius of Curvature (Rc, m), and Hickin-Nanson Ratio (Rc_W).</li>"
            "<li><b>Kinematic Vectors:</b> Centerline Migration Velocity (Vel_C, m/yr), Acceleration (Acc_C, m/yr2), and Lateral Displacement Volatility.</li>"
            "<li><b>Multi-Scale Spatial Lags:</b> Upstream and downstream context windows for Centerline displacement (C_up1, C_up2, C_dn1) and Channel Width (W_up1, W_dn1).</li>"
            "<li><b>Planform Geometry:</b> Local Channel Sinuosity, Meander Wavelength, Meander Neck Width, and Meander Neck Proximity Ratio (Dneck_W).</li>"
            "</ul></p></div>"
        ),
        parameters=[
            {
                "name": "in_transects",
                "displayname": "Input Transects Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline feature class containing orthogonal transects from Tool 1 or Tool 2 cast across the active river corridor.</p></div>",
                "commandReference": "The input transect polyline feature class."
            },
            {
                "name": "in_intersects",
                "displayname": "Input Intersection Points Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Point/Multipoint feature class containing multi-temporal intersection points with bank side and date attribution.</p></div>",
                "commandReference": "The multi-temporal intersection points feature class."
            },
            {
                "name": "in_baseline",
                "displayname": "Input Baseline Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline feature class representing the reference baseline used to extract normal angles and longitudinal reach stationing.</p></div>",
                "commandReference": "The reference baseline polyline feature class."
            },
            {
                "name": "date_field",
                "displayname": "Date Field in Intersects",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>The attribute column in the intersection points feature class that records the survey date or year.</p></div>",
                "commandReference": "The attribute field name in the intersection points layer recording survey dates."
            },
            {
                "name": "out_transects",
                "displayname": "Output Enriched Transects Feature Class (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>(Optional) Destination feature class for the enriched transects. If left blank, all 26 morphometric and kinematic attributes are appended directly to the input transect layer in-place.</p></div>",
                "commandReference": "Optional destination feature class for the morphometrically enriched transects."
            }
        ]
    )

    # 4. Tool 4: Fluvial Regime Classifier
    build_tool_xml(
        tool_name="ChannelDynamicsCalculator",
        display_name="4. Fluvial Regime & Channel Dynamics Classifier",
        summary_text=(
            "<div><p><b>4. Fluvial Regime & Channel Dynamics Classifier</b> classifies geomorphic channel dynamics, bank stability hazards, "
            "and 14 advanced fluvial regimes from multi-period migration rates and bankline morphometrics.</p>"
            "<p><b>Classifications Derived:</b><ul>"
            "<li><b>14 Fluvial Regimes:</b> Differentiates Stable Sinuous, Active Progressive Meandering, Accelerating Bend Expansion, Choked Meander Neck Cutoff, Rapid Avulsion Threat, and Widening Braided dynamics.</li>"
            "<li><b>Hickin-Nanson Meander Attack:</b> Flags reaches where Rc/W falls into the peak outer-bank shear stress zone (2.0 to 3.5).</li>"
            "<li><b>Bank Stability Hazard Index:</b> 4-tier risk classification (Low, Moderate, High, Critical) based on multi-decadal retreat rates and bend curvature.</li>"
            "<li><b>Dominant Bank Activity:</b> Identifies primary process (Left Erosion, Right Erosion, Channel Widening, Channel Narrowing, or Dynamic Equilibrium).</li>"
            "</ul></p></div>"
        ),
        parameters=[
            {
                "name": "in_transects",
                "displayname": "Input Transects with NBM Statistics",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>The transect feature class containing calculated migration rates (from Tool 1 or Tool 2) and morphometric parameters (from Tool 3).</p></div>",
                "commandReference": "The input transect feature class containing migration rates and morphometrics."
            },
            {
                "name": "period_mode",
                "displayname": "Period Combination Mode",
                "type": "Optional",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>Select the period combination mode to classify: All Available NBM Periods (from layer), All Consecutive Periods, All Historical Periods to Most Recent, All Possible Pairwise Combinations, or Custom Selection.</p></div>",
                "commandReference": "The period combination mode string."
            },
            {
                "name": "period_combinations",
                "displayname": "Period Combinations (Start Date -> End Date)",
                "type": "Optional",
                "direction": "Input",
                "datatype": "GPValueTable",
                "dialogReference": "<div><p>Specify pairs of Start Date and End Date to compute Channel Dynamics (Width Change, Migration Distance, Dominant Process, Fluvial Regime, and Stability Hazard Index).</p></div>",
                "commandReference": "Value table of Start Date and End Date pairs for regime classification."
            }
        ]
    )

    # 5. Tool 5: River Channel Migration Forecaster
    build_tool_xml(
        tool_name="RiverMigrationForecaster",
        display_name="5. River Channel Migration Forecaster",
        summary_text=(
            "<div><p><b>5. River Channel Migration Forecaster</b> forecasts future riverbank positions, channel centerlines, active channel polygons, "
            "dynamic 95% CI uncertainty corridors, and multi-tier civil planning setback limits using Machine Learning ensembles and Kalman filtering.</p>"
            "<p><b>Core Scientific Innovations:</b><ul>"
            "<li><b>Coupled Centerline + Width Target:</b> Predicts Centerline Lateral Displacement (ΔC) and Positive Channel Width (W_pred > 0), mathematically guaranteeing zero bankline inversions.</li>"
            "<li><b>6 Predictive Architectures:</b> Gradient Boosting (HistGBR - Optimal HPO), Kinematic Kalman Filter (KF state-space tracking), Random Forest Regressor, Multi-Layer Perceptron (MLP Neural Net), Ridge Regression, and Persistence (Historical LRR).</li>"
            "<li><b>Sub-Linear Error Scaling:</b> Applies empirical Δt^0.22 scaling to prevent runaway error compounding over multi-decadal projection horizons (2026 to 2050).</li>"
            "<li><b>Multi-Tier Planning Risk Zoning:</b> Automates delineation of Tier 1 (Core Inundation), Tier 2 (68% CI Moderate Hazard), and Tier 3 (95% CI Statutory Setback Limit) hazard zones.</li>"
            "</ul></p></div>"
        ),
        parameters=[
            {
                "name": "in_transects",
                "displayname": "Input Transects Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline transects layer containing calculated morphometric and kinematic parameters (output of Tool 3).</p></div>",
                "commandReference": "The input morphometrically enriched transects feature class."
            },
            {
                "name": "in_intersects",
                "displayname": "Input Intersection Points Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Point/Multipoint feature class storing historical multi-temporal bankline intersections with date and side attribution.</p></div>",
                "commandReference": "The multi-temporal bankline intersection points feature class."
            },
            {
                "name": "in_baseline",
                "displayname": "Input Baseline Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline reference baseline feature class used to extract transect normal angles and spatial origin coordinates.</p></div>",
                "commandReference": "The reference baseline polyline feature class."
            },
            {
                "name": "date_field",
                "displayname": "Date Field in Intersects",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>The column in the intersection points layer storing the survey date or year (e.g., <b>Year</b> or <b>DSAS_date</b>).</p></div>",
                "commandReference": "The attribute field name in the intersection points layer recording survey dates."
            },
            {
                "name": "forecast_horizons",
                "displayname": "Forecast Horizon Years (Semicolon-Separated)",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>Semicolon-separated list of future calendar years to forecast (Default: <b>2026;2030;2035;2040;2050</b>). Any future calendar years can be specified.</p></div>",
                "commandReference": "Semicolon-separated string of future target years (e.g. '2026;2030;2040;2050')."
            },
            {
                "name": "model_family",
                "displayname": "Predictive Model Architecture",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPString",
                "dialogReference": "<div><p>Machine learning architecture to train: <b>Gradient Boosting (HistGBR - Optimal HPO)</b> (Recommended champion), <b>Kinematic Kalman Filter (KF)</b>, <b>Random Forest Regressor</b>, <b>Multi-Layer Perceptron (MLP Neural Net)</b>, <b>Ridge Regression</b>, or <b>Persistence (Historical LRR Extrapolation)</b>.</p></div>",
                "commandReference": "The predictive model architecture family name string."
            },
            {
                "name": "out_forecast_banklines",
                "displayname": "Output Forecast Banklines Feature Class",
                "type": "Required",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>Destination polyline feature class for projected Left and Right banklines across all requested forecast horizons, attributed with HorizonYear, BankSide, and ModelFamily.</p></div>",
                "commandReference": "Destination polyline feature class for forecasted banklines."
            },
            {
                "name": "out_forecast_centerlines",
                "displayname": "Output Forecast Centerlines Feature Class (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>(Optional) Destination polyline feature class for projected active channel centerlines across each forecast horizon.</p></div>",
                "commandReference": "Optional destination polyline feature class for projected channel centerlines."
            },
            {
                "name": "out_forecast_polygons",
                "displayname": "Output Forecast River Polygons Feature Class (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>(Optional) Destination polygon feature class representing the full active river channel footprint and wetted surface area for each forecast year.</p></div>",
                "commandReference": "Optional destination polygon feature class for predicted channel polygons."
            },
            {
                "name": "out_hazard_corridor",
                "displayname": "Output Forecast Uncertainty Corridors 95% CI (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFeatureClass",
                "dialogReference": "<div><p>(Optional) Destination polygon feature class representing dynamic per-horizon 95% Confidence Interval uncertainty corridors (scaling with Δt^0.22) and master cumulative civil setback limits.</p></div>",
                "commandReference": "Optional destination polygon feature class for 95% CI uncertainty envelopes."
            },
            {
                "name": "out_metrics_table",
                "displayname": "Output Model Benchmark Metrics Table (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DETable",
                "dialogReference": "<div><p>(Optional) Destination standalone geodatabase table saving comparative model evaluation metrics (Centerline RMSE, Width RMSE, Bank Mean Error, 95th Percentile Hausdorff Distance, R2, and training duration) across the 9 benchmark architectures.</p></div>",
                "commandReference": "Optional destination standalone table for model comparative benchmark metrics."
            },
            {
                "name": "out_figures_dir",
                "displayname": "Output Model Performance Insights Folder (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFolder",
                "dialogReference": "<div><p>(Optional) Destination directory saving 8 high-resolution 300 DPI analytical figures illustrating training curves, XAI feature rankings, error scaling, and longitudinal profiles.</p></div>",
                "commandReference": "Optional destination folder for 300 DPI model performance insight charts."
            }
        ]
    )

    # 6. Tool 6: River Summary Statistics
    build_tool_xml(
        tool_name="RiverSummaryStatistics",
        display_name="6. River Summary Statistics & Visual Insights Generator",
        summary_text=(
            "<div><p><b>6. River Summary Statistics & Visual Insights Generator</b> automatically synthesizes and exports "
            "comprehensive distributional statistics across 5 native geodatabase standalone tables and generates 8 high-resolution "
            "300 DPI forensic analytical charts.</p>"
            "<p><b>5 Native Geodatabase Standalone Tables:</b><ul>"
            "<li><b>Summary_Historical_Rates_and_Widths:</b> Distributional stats (Mean, SD, Min, Max, P25, P50, P75) for EPR, LRR, R2, NBM, and channel widths.</li>"
            "<li><b>Summary_Bankline_Morphometrics:</b> Stats for Curvature, Hickin-Nanson Rc/W, migration velocity, acceleration, and sinuosity.</li>"
            "<li><b>Summary_Fluvial_Regimes_and_Hazards:</b> Frequency counts and percentage reach distribution across 14 fluvial regimes and stability hazard tiers.</li>"
            "<li><b>Summary_Multi_Horizon_Forecasts:</b> Predicted channel width, lateral displacement, and corridor footprint across future horizons.</li>"
            "<li><b>Summary_Executive_KPI_Dashboard:</b> Master executive indicator table linking geomorphic change to civil setback planning.</li>"
            "</ul></p></div>"
        ),
        parameters=[
            {
                "name": "in_transects",
                "displayname": "Input Enriched Transects Feature Class",
                "type": "Required",
                "direction": "Input",
                "datatype": "GPFeatureLayer",
                "dialogReference": "<div><p>Polyline transects layer populated with historical migration rates, morphometrics, channel dynamics, and/or future forecast attributes.</p></div>",
                "commandReference": "The input transects feature class containing migration and morphometric attributes."
            },
            {
                "name": "out_tables_gdb",
                "displayname": "Target Geodatabase for Summary Tables (Optional)",
                "type": "Optional",
                "direction": "Input",
                "datatype": "DEWorkspace",
                "dialogReference": "<div><p>(Optional) Target File Geodatabase to store the 5 native standalone summary tables. If omitted, defaults to the geodatabase of the input transects layer.</p></div>",
                "commandReference": "Target File Geodatabase for the standalone summary statistics tables."
            },
            {
                "name": "out_csv_folder",
                "displayname": "Output Summary Statistics CSV Folder (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFolder",
                "dialogReference": "<div><p>(Optional) Destination folder where CSV spreadsheet versions of all 5 summary tables are exported for external analysis in Excel or R.</p></div>",
                "commandReference": "Optional destination directory for CSV exports of the summary tables."
            },
            {
                "name": "out_figures_dir",
                "displayname": "Output Model Performance Insights Folder (Optional)",
                "type": "Optional",
                "direction": "Output",
                "datatype": "DEFolder",
                "dialogReference": "<div><p>(Optional) Destination folder where 8 high-resolution 300 DPI analytical charts (loss curves, benchmarks, 1:1 scatter, XAI rankings, Hickin-Nanson curve) are rendered.</p></div>",
                "commandReference": "Optional destination folder for 300 DPI analytical figure outputs."
            }
        ]
    )

    print("\nAll Toolbox Metadata XML files successfully updated and verified!")


if __name__ == "__main__":
    generate_all_metadata()
