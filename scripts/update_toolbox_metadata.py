# -*- coding: utf-8 -*-
"""
scripts/update_toolbox_metadata.py
==================================
Synchronizes and enriches the ArcGIS Pro metadata XML files for `RiverAnalysisTools.pyt`
and ALL 8 tools:
  - RiverStaticDatumBuilder (0a)
  - RiverBodyExtractor (0b)
  - RiverBankChangeAnalysis (1)
  - CustomPeriodChangeCalculator (2)
  - BanklineMorphometricsCalculator (3)
  - ChannelDynamicsCalculator (4)
  - RiverMigrationForecaster (5)
  - RiverSummaryStatistics (6)

Loads `RiverAnalysisTools.pyt` directly and asserts 100% 1-to-1 correspondence on
parameter `name`, `displayname`, `type`, `direction`, and `datatype`, while writing
rich `dialogReference` (ArcGIS Pro GUI) and `commandReference` (ArcPy / CLI) docs
explaining meaning, valid types/units/ranges, defaults, sensitivity/effect on results,
and concrete usage examples.
"""

from __future__ import annotations

import html
import importlib.machinery
import importlib.util
import os
import sys
import xml.etree.ElementTree as ET
from typing import Any, Dict, List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYT_PATH = os.path.join(REPO_ROOT, "RiverAnalysisTools.pyt")


def _load_pyt_module(pyt_path: str = PYT_PATH) -> Any:
    """Loads `RiverAnalysisTools.pyt` cleanly with Python 3.9-3.13 compatibility."""
    loader = importlib.machinery.SourceFileLoader("river_analysis_tools_pyt", pyt_path)
    spec = importlib.util.spec_from_loader("river_analysis_tools_pyt", loader)
    if spec is None:
        raise RuntimeError(f"Could not create module spec for {pyt_path}")
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _format_datatype(dt: Any) -> str:
    if isinstance(dt, (list, tuple)):
        return ";".join(str(x) for x in dt)
    return str(dt)


def _indent_xml(elem: ET.Element) -> None:
    if hasattr(ET, "indent"):
        ET.indent(elem, space="  ")


def _make_doc(
    meaning: str,
    valid_spec: str,
    default_val: str,
    effect: str,
    example: str,
) -> Dict[str, str]:
    """Builds paired HTML `dialogReference` and plain-text `commandReference` blocks."""
    dialog_html = (
        "<div>"
        f"<p>{html.escape(meaning)}</p>"
        f"<p><b>Valid Types / Units / Range:</b> {html.escape(valid_spec)}<br/>"
        f"<b>Default:</b> {html.escape(default_val)}</p>"
        f"<p><b>Effect on Results:</b> {html.escape(effect)}</p>"
        f"<p><b>Example:</b> <code>{html.escape(example)}</code></p>"
        "</div>"
    )
    cmd_ref = (
        f"{meaning} "
        f"Valid: {valid_spec}. "
        f"Default: {default_val}. "
        f"Effect on results: {effect} "
        f"Example: {example}"
    )
    return {"dialogReference": dialog_html, "commandReference": cmd_ref}


# =============================================================================
# TOOL SUMMARIES & EXHAUSTIVE PARAMETER DOCUMENTATION (ALL 8 TOOLS)
# =============================================================================

TOOL_SUMMARIES: Dict[str, str] = {
    "RiverStaticDatumBuilder": (
        "<div><p><b>0a. Build River Static Reference Datum</b> constructs a permanent, "
        "upstream-to-downstream reference datum for any global river using ESA WorldCover v200 "
        "permanent water Dijkstra routing, Copernicus GLO-30 DEM slope verification, uniform "
        "500 m longitudinal stations, negative-control exclusion masks, and corridor tile plans.</p>"
        "<p><b>Outputs:</b> Centerline GeoJSON/FeatureClass, 500 m Stations GeoJSON/FeatureClass, "
        "Copernicus GLO-30 DEM Mosaic VRT, Negative-Control GeoJSON, and synced YAML config.</p></div>"
    ),
    "RiverBodyExtractor": (
        "<div><p><b>0b. Automated River Bankline Extractor (9-Step Engine)</b> delineates clean, "
        "topologically simple (<code>is_simple == True</code>), non-crossing annual Left and Right "
        "river banklines, medial-axis centerlines, and 24-layer auditable FileGDBs using the "
        "<b>9-Step Polygon-First Whole-Corridor Engine</b>.</p>"
        "<p><b>Supported Acquisition Modes:</b><ul>"
        "<li><b>Zero-GEE Cloud STAC (Recommended - No Token Required):</b> Streams Sentinel-2 L2A (10 m) "
        "from AWS Earth Search + automatic Landsat 8/9 C2 L2 (30 m) void-infill from Microsoft Planetary Computer + Copernicus GLO-30 DEM.</li>"
        "<li><b>Direct Download (Copernicus CDSE + USGS M2M):</b> Selective band download using user CDSE &amp; USGS credentials.</li>"
        "<li><b>Google Earth Engine (GEE Cloud):</b> Headless cloud sub-tile export using user GEE Cloud Project ID.</li>"
        "<li><b>Local Pre-Downloaded Imagery Folder:</b> Offline compositing and 9-step extraction from local GeoTIFFs.</li>"
        "</ul></p>"
        "<p><b>Roadmap Note:</b> Optical Sentinel-2 (10 m) and Landsat 8/9 (30 m) are active in V1.0. "
        "All-weather <b>Sentinel-1 SAR (10 m)</b> fusion is scheduled for <b>Version 2.0</b>.</p></div>"
    ),
    "RiverBankChangeAnalysis": (
        "<div><p><b>1. River Bank Change Analysis</b> quantifies multi-decadal historical riverbank "
        "migration rates, erosion/accretion dynamics, and annual channel widths from multi-temporal polyline banklines.</p>"
        "<p><b>Key Capabilities:</b> Auto-morphometry baseline &amp; ray sizing, strictly non-crossing orthogonal "
        "transects, NBM (m), EPR (m/yr), LRR (m/yr, R2), inverse-variance WLR (m/yr, R2, SE), and Width timeseries.</p></div>"
    ),
    "CustomPeriodChangeCalculator": (
        "<div><p><b>2. Custom Period Change Calculator</b> computes Net Bankline Movement (NBM, m) and "
        "End Point Rate (EPR, m/yr) across user-selected or preset historical epoch pairs without "
        "regenerating baseline or transect geometries.</p></div>"
    ),
    "BanklineMorphometricsCalculator": (
        "<div><p><b>3. Bankline Morphometrics &amp; Kinematics Calculator</b> enriches transects with "
        "29 physical, hydrodynamic, and kinematic fields across 7 families: Centerline/Bank Curvatures, "
        "Radius of Curvature (Rc), Hickin-Nanson Rc/W ratio, Velocity, Acceleration, Upstream Phase Lags (1-5), "
        "Local Sinuosity, Asymmetry Ratio, Meander Neck Proximity, and Spatial Variability.</p></div>"
    ),
    "ChannelDynamicsCalculator": (
        "<div><p><b>4. Fluvial Regime &amp; Channel Dynamics Classifier</b> classifies 14 geomorphic fluvial "
        "regimes, 5-tier Bank Stability Hazard scores, Hickin-Nanson outer-bank attack zones (Rc/W in 2.0-3.2), "
        "cutoff threats, and dominant bank activity processes across NBM periods.</p></div>"
    ),
    "RiverMigrationForecaster": (
        "<div><p><b>5. River Channel Migration Forecaster</b> forecasts future river banklines, centerlines, "
        "wetted polygons, and dynamic 95% CI setback corridors (scaling with dt^0.22) using the coupled "
        "Centerline + Width formulation (guaranteeing zero bankline inversions) across 6 ML/state-space models.</p></div>"
    ),
    "RiverSummaryStatistics": (
        "<div><p><b>6. River Summary Statistics &amp; Visual Insights Generator</b> compiles 5 native "
        "geodatabase standalone summary tables (plus CSV exports) and optionally renders 8 high-resolution "
        "300 DPI forensic analytical charts.</p></div>"
    ),
}

PARAM_DOCS: Dict[str, Dict[str, Dict[str, str]]] = {
    "RiverStaticDatumBuilder": {
        "river_preset": _make_doc(
            "Selects either a built-in continental river preset (ganga, brahmaputra_jamuna, yangtze, ucayali) or Custom mode.",
            "ValueList string: Custom (Guide Polyline / Config YAML) | brahmaputra_jamuna | yangtze | ucayali | ganga.",
            "Custom (Guide Polyline / Config YAML)",
            "Presets auto-populate verified hydrographic waypoints, avoid-boxes, and flow vectors; Custom mode reads your YAML config, guide polyline, or coordinates.",
            "river_preset='brahmaputra_jamuna'",
        ),
        "river_id": _make_doc(
            "Short lowercase slug identifying the river and output folder under rivers/<river_id>/.",
            "GPString (alphanumeric and underscores, non-empty).",
            "custom_river",
            "Determines output filenames (<river_id>_centerline_wgs84.geojson, <river_id>_stations_500m.geojson) and config lookup.",
            "river_id='kosi_bihar'",
        ),
        "river_config_yaml": _make_doc(
            "Optional declarative YAML specification defining datum CRS, geomorphic regimes, and spatial filters.",
            "DEFile (.yaml or .yml).",
            "None (optional)",
            "When provided, regime corridor widths and UTM zones are loaded from YAML and validated by utils_config.",
            "river_config_yaml='rivers/yangtze/config.yaml'",
        ),
        "in_guide_polyline": _make_doc(
            "Optional guide polyline approximating the river course in Custom mode.",
            "GPFeatureLayer (Polyline).",
            "None (optional)",
            "Constrains the Dijkstra search corridor and stationing geometry when no preset or coordinate pair is supplied.",
            "in_guide_polyline='data/kosi_guide.shp'",
        ),
        "start_lonlat": _make_doc(
            "Upstream origin point in WGS84 decimal degrees (lon, lat) for Custom Dijkstra routing.",
            "GPString 'lon, lat' with lon in [-180, 180], lat in [-90, 90].",
            "None (optional)",
            "Anchors station 0.0 km at the upstream headwater inlet.",
            "start_lonlat='95.35, 28.05'",
        ),
        "end_lonlat": _make_doc(
            "Downstream terminus point in WGS84 decimal degrees (lon, lat) for Custom Dijkstra routing.",
            "GPString 'lon, lat' with lon in [-180, 180], lat in [-90, 90].",
            "None (optional)",
            "Anchors the downstream outlet of the hydrographic mainstem centerline.",
            "end_lonlat='89.75, 23.82'",
        ),
        "bounds_wgs84": _make_doc(
            "WGS84 bounding box (min_lon, min_lat, max_lon, max_lat) used to stream ESA WorldCover water tiles.",
            "GPString of 4 comma-separated floats in WGS84 degrees.",
            "None (derived from guide/preset if omitted)",
            "Defines the spatial domain of the WorldCover mosaic; overly tight bounds clip meander bends while huge bounds increase tile I/O.",
            "bounds_wgs84='89.40, 23.60, 95.70, 28.30'",
        ),
        "expected_flow_direction_deg": _make_doc(
            "Expected bulk downstream compass bearing in degrees (0=North, 90=East, 180=South, 270=West).",
            "GPDouble in [-360, 360] degrees.",
            "90.0",
            "Used as the fallback flow-orientation check if Copernicus GLO-30 DEM slope trend is flatter than 5 m.",
            "expected_flow_direction_deg=225.0",
        ),
        "station_spacing_m": _make_doc(
            "Uniform longitudinal distance interval between static reference station points in local UTM meters.",
            "GPDouble > 0 meters (recommended 250-1000 m).",
            "500.0",
            "Smaller spacing increases cross-section density for downstream migration kinematics; larger spacing reduces output size.",
            "station_spacing_m=500.0",
        ),
        "tile_length_km": _make_doc(
            "Target along-river length of each processing tile in kilometers.",
            "GPDouble > 0 km (recommended 50-120 km).",
            "60.0",
            "Shorter tiles keep peak RAM low and align tighter to local UTM zones; longer tiles reduce tile count.",
            "tile_length_km=60.0",
        ),
        "overlap_km": _make_doc(
            "Longitudinal overlap between adjacent corridor tiles in kilometers.",
            "GPDouble >= 0 and < tile_length_km (recommended 5-10 km).",
            "6.0",
            "Ensures seamless polygon dissolution across tile seams and eliminates edge cloud gaps.",
            "overlap_km=6.0",
        ),
        "closing_iterations": _make_doc(
            "Number of 4-connected morphological closing steps applied to the 100 m WorldCover water mask before Dijkstra routing.",
            "GPLong >= 0 (1 for pond-dense corridors like Yangtze, 4 for braided/bridged corridors).",
            "4",
            "Higher values bridge narrow dams/weirs during routing; lower values prevent jumping across narrow pond levees.",
            "closing_iterations=1",
        ),
        "dry_land_cost": _make_doc(
            "Dijkstra pixel traversal cost penalty for crossing dry land outside the water/braid belt.",
            "GPDouble > 0 (150.0 default; 2000.0 for pond-dense floodplains).",
            "150.0",
            "Higher dry land cost forces routing strictly along permanent water even around tortuous meanders.",
            "dry_land_cost=2000.0",
        ),
        "belt_cost_scale": _make_doc(
            "Cost multiplier applied to non-water pixels inside the dilated braid belt during Dijkstra routing.",
            "GPDouble > 0 (2.5 default; 80.0 for strict channel-stay).",
            "2.5",
            "Increasing belt_cost_scale discourages shortcuts across emergent sandbars or floodplain lakes.",
            "belt_cost_scale=80.0",
        ),
        "out_datum_dir": _make_doc(
            "Target directory where datum GeoJSONs and verification plots are saved.",
            "DEFolder path.",
            "rivers/<river_id>/",
            "Controls where persistent static datum assets are stored for reuse across multiple extraction years.",
            "out_datum_dir='rivers/brahmaputra_jamuna'",
        ),
        "out_centerline": _make_doc(
            "Optional ArcGIS feature class destination for the extracted upstream-to-downstream centerline.",
            "DEFeatureClass (Polyline).",
            "None (optional)",
            "Exports the static centerline directly into a FileGDB for immediate visualization in ArcGIS Pro.",
            "out_centerline='River.gdb/Static_Centerline'",
        ),
        "out_stations": _make_doc(
            "Optional ArcGIS feature class destination for the uniform longitudinal station points.",
            "DEFeatureClass (Point).",
            "None (optional)",
            "Exports the 500 m station datum into a FileGDB for GIS inspection and transect anchoring.",
            "out_stations='River.gdb/Stations_500m'",
        ),
        "out_dem_vrt": _make_doc(
            "Optional output path for the mosaicked Copernicus GLO-30 30 m DEM Virtual Raster (VRT).",
            "DEFile (.vrt).",
            "DEM_Cache/<river_id>_dem_mosaic.vrt",
            "Provides a local-first DEM cache that speeds up subsequent Tool 0b runs and valley-barrier carving.",
            "out_dem_vrt='DEM_Cache/yangtze_dem_mosaic.vrt'",
        ),
    },
    "RiverBodyExtractor": {
        "in_guide_polyline": _make_doc(
            "Polyline feature layer tracing the approximate upstream-to-downstream river course for quick ad-hoc runs.",
            "GPFeatureLayer (Polyline, Projected Coordinate System required). Optional if Declarative River Config YAML is provided.",
            "None (required unless river_config_yaml is provided)",
            "Defines flow direction (Left vs. Right bank split), corridor buffer center, and longitudinal reach-span filtering.",
            "in_guide_polyline='River.gdb/Guide_Line_UTM'",
        ),
        "river_config_yaml": _make_doc(
            "Declarative multi-regime YAML configuration file specifying reach brackets, corridor half-widths, Otsu rails, and negative-control masks.",
            "DEFile (.yaml or .yml).",
            "None (optional)",
            "Enables full multi-regime 9-step corridor extraction (varying width, island caps, and closing radii per station km) without hardcoded river constants.",
            "river_config_yaml='rivers/ganga/config.yaml'",
        ),
        "extraction_mode": _make_doc(
            "Selects the imagery acquisition and processing backend.",
            "ValueList GPString: Zero-GEE Cloud STAC (Recommended - No Token Required) | Direct Download (Copernicus CDSE + USGS M2M) | Google Earth Engine (GEE Cloud) | Local Pre-Downloaded Imagery Folder.",
            "Zero-GEE Cloud STAC (Recommended - No Token Required)",
            "Zero-GEE STAC streams Sentinel-2/Landsat/GLO-30 COGs with zero credentials; Direct Download uses CDSE/USGS tokens; GEE uses cloud export; Local reads an offline folder.",
            "extraction_mode='Zero-GEE Cloud STAC (Recommended - No Token Required)'",
        ),
        "imagery_source": _make_doc(
            "Folder containing pre-downloaded imagery (<Year>/<Month>/...) or local staging folder for Direct Download / GEE modes.",
            "DEFolder;GPRasterLayer;DEFile (enabled for Local, Direct Download, and GEE modes).",
            "None (disabled in Zero-GEE STAC mode)",
            "Supplies offline raster inputs in Local mode or acts as the local download cache directory in Direct Download / GEE modes.",
            "imagery_source='D:/Satellite_Archive/Ganga'",
        ),
        "start_year": _make_doc(
            "First calendar year to extract annual river banklines.",
            "GPLong in [1972, current_year + 1], <= end_year.",
            "2020",
            "Determines the earliest epoch in the extracted time series; years < 2016 automatically trigger Landsat selection in Auto mode.",
            "start_year=2020",
        ),
        "end_year": _make_doc(
            "Last calendar year to extract annual river banklines.",
            "GPLong in [1972, current_year + 1], >= start_year.",
            "2023",
            "Sets the final epoch in the extracted multi-temporal bankline output.",
            "end_year=2023",
        ),
        "sensor_type": _make_doc(
            "Optical satellite sensor family used for water classification. (Note: Sentinel-1 SAR 10 m is planned for Version 2.0 and removed from V1 active choices.)",
            "ValueList GPString: Auto (Sentinel-2 >=2016, Landsat <2016) | Sentinel-2 L2A (10m) | Landsat 8/9 C2 L2 (30m).",
            "Auto (Sentinel-2 >=2016, Landsat <2016)",
            "Sentinel-2 yields 10 m detail (>=2015); Landsat yields 30 m historical continuity; Auto selects the optimal primary optical sensor per year.",
            "sensor_type='Auto (Sentinel-2 >=2016, Landsat <2016)'",
        ),
        "enable_landsat_infill": _make_doc(
            "When enabled for epochs >= 2016, automatically infills residual Sentinel-2 cloud/void pixels (>=2% missing) using Landsat 8/9 C2 L2.",
            "GPBoolean (True / False).",
            "True",
            "Heals monsoon cloud gaps without corrupting clear 10 m Sentinel-2 pixels; disabling preserves pure 10 m resolution but may leave cloud voids.",
            "enable_landsat_infill=True",
        ),
        "buffer_km": _make_doc(
            "Lateral half-width corridor buffer (km) applied to each side of the guide polyline for ad-hoc runs.",
            "GPDouble > 0 km (typical 5-25 km).",
            "10.0",
            "Too small clips wide braidbelts or extreme meanders; overly large includes off-channel floodplain lakes and increases compute time.",
            "buffer_km=12.0",
        ),
        "trim_km": _make_doc(
            "Distance (km) trimmed from upstream and downstream corridor extremities to strip artificial buffer/tile end-caps.",
            "GPDouble >= 0 km (typical 0.5-2.0 km).",
            "1.0",
            "Larger trim values remove terminal J-hooks more aggressively at the expense of slightly shorter reach coverage.",
            "trim_km=1.0",
        ),
        "water_offset": _make_doc(
            "Manual sensitivity shift added to the dynamically computed corridor-seeded Otsu water threshold.",
            "GPDouble in [-0.25, +0.25].",
            "0.0",
            "Positive values (+0.05) make water classification stricter (less silt/wet-sand inclusion); negative values (-0.05) capture turbid or shallow water.",
            "water_offset=0.0",
        ),
        "min_area_ha": _make_doc(
            "Minimum contiguous water polygon area in hectares retained during Step 1 vectorization.",
            "GPDouble > 0 hectares (typical 1.0-5.0 ha).",
            "2.0",
            "Increasing min_area_ha removes small farm ponds and noise speckles faster; decreasing preserves narrow headwater threads.",
            "min_area_ha=1.5",
        ),
        "water_index_method": _make_doc(
            "Spectral water index formulation applied during classification.",
            "ValueList GPString: Ensemble Consensus (MNDWI + AWEI + NDWI) | MNDWI | AWEIsh | AWEInsh | NDWI.",
            "Ensemble Consensus (MNDWI + AWEI + NDWI)",
            "Ensemble Consensus balances urban shadow rejection and turbid river sensitivity; AWEIsh helps in steep canyon shadows.",
            "water_index_method='Ensemble Consensus (MNDWI + AWEI + NDWI)'",
        ),
        "dem_path": _make_doc(
            "Optional local DEM GeoTIFF/VRT raster. If omitted and 3D barrier is enabled, Copernicus GLO-30 30 m tiles are streamed automatically.",
            "DEFile;GPRasterLayer.",
            "None (auto-streams Copernicus GLO-30)",
            "Provides elevation constraints to prevent morphological closing from crossing valley ridges or high terraces.",
            "dem_path='DEM_Cache/yangtze_dem_mosaic.vrt'",
        ),
        "use_dem_barrier": _make_doc(
            "Enables 3D DEM relative-relief valley confinement barriers (Step 4b) carved by observed active water.",
            "GPBoolean (True / False).",
            "True",
            "Prevents braid bridging or channel closing from jumping over bedrock walls or alluvial terraces without pinching observed gorge water.",
            "use_dem_barrier=True",
        ),
        "barrier_relief_m": _make_doc(
            "Relative elevation height (meters above local riverbed talweg) treated as an impenetrable valley wall.",
            "GPDouble > 0 meters (typical 15-50 m).",
            "30.0",
            "Lower thresholds confine the envelope tightly to incised channels; higher thresholds allow floodplain overbank terraces.",
            "barrier_relief_m=30.0",
        ),
        "out_gdb": _make_doc(
            "Target File Geodatabase for extracted banklines and auditable 24-layer diagnostic feature classes.",
            "DEWorkspace (.gdb).",
            "Default project geodatabase or alongside guide polyline",
            "Determines where Annual_Left_Banks, Annual_Right_Banks, and Step1-Step9 audit layers are written.",
            "out_gdb='outputs/ganga/2022/Ganga_2022_NoGEE.gdb'",
        ),
        "out_left_bank": _make_doc(
            "Output feature class name for extracted annual Left Bank polylines.",
            "GPString (valid FileGDB feature class name).",
            "Annual_Left_Banks",
            "Names the left-bank layer consumed directly by Tool 1 (River Bank Change Analysis).",
            "out_left_bank='Annual_Left_Banks'",
        ),
        "out_right_bank": _make_doc(
            "Output feature class name for extracted annual Right Bank polylines.",
            "GPString (valid FileGDB feature class name).",
            "Annual_Right_Banks",
            "Names the right-bank layer consumed directly by Tool 1 (River Bank Change Analysis).",
            "out_right_bank='Annual_Right_Banks'",
        ),
        "save_monthly": _make_doc(
            "Saves per-epoch dry-reach stationing segments and intermediate diagnostics when enabled.",
            "GPBoolean (True / False).",
            "True",
            "Enables deeper QA auditing of seasonal dry gaps at minor extra storage/runtime cost.",
            "save_monthly=True",
        ),
        "parallel_cores": _make_doc(
            "Number of CPU worker processes/threads (-1 uses all available logical cores).",
            "GPLong (-1 or >= 1).",
            "-1",
            "Controls parallel tile ingestion and compositing speed; reduce if memory is constrained on large corridors.",
            "parallel_cores=6",
        ),
        "credentials_json_file": _make_doc(
            "Optional path to a user-managed JSON credentials file (modeled after scripts/api_credentials.json.example) containing cdse, usgs_m2m, pc, and gee keys.",
            "DEFile (.json).",
            "None (optional; falls back to explicit parameters or env vars)",
            "Supplies credentials cleanly without entering secrets into scripts; explicit GUI parameters override values from this file.",
            "credentials_json_file='C:/secure/my_api_credentials.json'",
        ),
        "cdse_client_id": _make_doc(
            "Copernicus Data Space Ecosystem (CDSE) OAuth2 Client ID for Direct Download mode.",
            "GPString (optional; or set CDSE_CLIENT_ID env var).",
            "None",
            "Authenticates Sentinel-2 L2A downloads when Direct Download mode is selected.",
            "cdse_client_id='sh-xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'",
        ),
        "cdse_client_secret": _make_doc(
            "Copernicus CDSE OAuth2 Client Secret (masked via GPStringHidden in GUI and Geoprocessing History).",
            "GPStringHidden (optional; or set CDSE_CLIENT_SECRET env var).",
            "None",
            "Paired with cdse_client_id for OAuth2 token exchange; never written to logs or history.",
            "cdse_client_secret='***REDACTED***'",
        ),
        "cdse_username": _make_doc(
            "Copernicus CDSE account email/username (alternative password grant when OAuth client secret is not used).",
            "GPString (optional; or set CDSE_USERNAME env var).",
            "None",
            "Used with cdse_password to obtain CDSE download tokens in Direct Download mode.",
            "cdse_username='user@example.org'",
        ),
        "cdse_password": _make_doc(
            "Copernicus CDSE account password (masked via GPStringHidden in GUI and Geoprocessing History).",
            "GPStringHidden (optional; or set CDSE_PASSWORD env var).",
            "None",
            "Used with cdse_username when OAuth client credentials are not provided.",
            "cdse_password='***REDACTED***'",
        ),
        "usgs_username": _make_doc(
            "USGS EROS Registration System (ERS) username for Landsat Collection 2 Level-2 M2M downloads.",
            "GPString (optional; or set USGS_USERNAME env var).",
            "None",
            "Required in Direct Download mode when Landsat is primary (<2016) or requested.",
            "usgs_username='my_usgs_user'",
        ),
        "usgs_app_token": _make_doc(
            "USGS M2M 64-character Application Token (masked via GPStringHidden in GUI and Geoprocessing History).",
            "GPStringHidden (optional; or set USGS_APP_TOKEN env var).",
            "None",
            "Authenticates USGS M2M API sessions for selective Landsat band downloads.",
            "usgs_app_token='***REDACTED***'",
        ),
        "pc_subscription_key": _make_doc(
            "Optional Microsoft Planetary Computer subscription key for higher STAC SAS rate limits in Zero-GEE mode.",
            "GPStringHidden (optional; Zero-GEE works anonymously without a key).",
            "None",
            "Reduces throttling on very large continental runs; Zero-GEE STAC succeeds without it.",
            "pc_subscription_key='***REDACTED***'",
        ),
        "gee_project_id": _make_doc(
            "Google Earth Engine Cloud Project ID required when Extraction Mode is Google Earth Engine (GEE Cloud).",
            "GPString (optional; or set GEE_PROJECT_ID / EARTHENGINE_PROJECT env var).",
            "None",
            "Bills and authorizes GEE REST/batch sub-tile exports under your Earth Engine Cloud project.",
            "gee_project_id='ee-my-river-project'",
        ),
    },
    "RiverBankChangeAnalysis": {
        "in_left_bank": _make_doc(
            "Multi-temporal Left Bank polyline layer digitized upstream-to-downstream with a date/year attribute.",
            "GPFeatureLayer (Polyline, Projected Coordinate System required).",
            "Required input",
            "Defines the left channel boundary across epochs for EPR/LRR/WLR migration and channel width calculations.",
            "in_left_bank='sample_data/left_bank.shp'",
        ),
        "in_right_bank": _make_doc(
            "Multi-temporal Right Bank polyline layer digitized upstream-to-downstream with a date/year attribute.",
            "GPFeatureLayer (Polyline, Projected Coordinate System required).",
            "Required input",
            "Defines the right channel boundary and guides automatic outer-flank baseline placement.",
            "in_right_bank='sample_data/right_bank.shp'",
        ),
        "date_field": _make_doc(
            "Attribute field containing survey year (e.g., 2000) or date string (YYYY-MM-DD).",
            "GPString (auto-populated ValueList from input layers).",
            "Auto-detected (DSAS_date / Year / Date)",
            "Determines temporal ordering and delta-t denominators for EPR, LRR, and WLR rate regressions.",
            "date_field='Year'",
        ),
        "transect_spacing": _make_doc(
            "Distance interval between adjacent orthogonal measurement transects cast along the smoothed baseline.",
            "GPLinearUnit (> 0, e.g. '100 Meters').",
            "100 Meters",
            "Finer spacing (50-100 m) resolves tight meander curvature and local hotspots; coarser spacing (250-500 m) speeds up continental reaches.",
            "transect_spacing='100 Meters'",
        ),
        "out_baseline": _make_doc(
            "Optional output polyline feature class for the automatically generated right-flank reference baseline.",
            "DEFeatureClass (Polyline).",
            "baseline",
            "Saved baseline is required downstream by Tools 2, 3, and 5 for longitudinal stationing and normal vectors.",
            "out_baseline='River.gdb/baseline'",
        ),
        "out_transects": _make_doc(
            "Primary output polyline feature class containing non-crossing transects with NBM, EPR, LRR, WLR, and Width fields.",
            "DEFeatureClass (Polyline).",
            "river_change_statistics",
            "Serves as the core analytical layer consumed by Tools 2, 3, 4, 5, and 6.",
            "out_transects='River.gdb/river_change_statistics'",
        ),
        "out_intersects": _make_doc(
            "Optional output point feature class recording every transect-bankline intersection with Bank_Side and date attributes.",
            "DEFeatureClass (Point).",
            "intersects",
            "Required downstream by Tools 2, 3, and 5 to reconstruct multi-epoch positions along each transect.",
            "out_intersects='River.gdb/intersects'",
        ),
    },
    "CustomPeriodChangeCalculator": {
        "in_transects": _make_doc(
            "Transects feature class produced by Tool 1 (containing TransectID and Projected CRS).",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Sub-period NBM and EPR fields are appended directly onto this feature class.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Intersection points feature class produced by Tool 1.",
            "GPFeatureLayer (Point / Multipoint).",
            "Required input",
            "Provides historical bank distances relative to the baseline at every epoch.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline produced by Tool 1.",
            "GPFeatureLayer (Polyline).",
            "Required input",
            "Measures orthogonal distance from the baseline to each intersection point.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date/year field inside the intersection points layer.",
            "GPString (auto-populated ValueList).",
            "Auto-detected from intersects",
            "Controls which survey epochs are discovered for period pairing.",
            "date_field='Year'",
        ),
        "period_mode": _make_doc(
            "Preset rule for automatically populating Start Date -> End Date pairs.",
            "ValueList GPString: Custom Selection | All Consecutive Periods | All Historical Periods to Most Recent | All Possible Pairwise Combinations.",
            "Custom Selection (Specify in Table Below)",
            "Consecutive periods isolate episodic flood pulses; Pairwise generates full transition matrices for regime shift detection.",
            "period_mode='All Consecutive Periods (Step-by-Step)'",
        ),
        "period_combinations": _make_doc(
            "Two-column table of Start Date / Year -> End Date / Year pairs to evaluate (Start < End).",
            "GPValueTable (GPString, GPString).",
            "Auto-populated from period_mode",
            "Adds NBM_<t1>_<t2>_{L,R}_m and EPR_<t1>_<t2>_{L,R}_m_yr columns for every specified row.",
            "period_combinations=[['2000', '2012'], ['2012', '2024']]",
        ),
    },
    "BanklineMorphometricsCalculator": {
        "in_transects": _make_doc(
            "Transects polyline feature class from Tool 1 or Tool 2.",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Provides transect origin and unit ray vectors along which centerline and width timeseries are projected.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Multi-epoch bankline intersection points from Tool 1.",
            "GPFeatureLayer (Point / Multipoint).",
            "Required input",
            "Supplies multi-temporal Left and Right bank positions for curvature, velocity, and neck-cutoff calculations.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline from Tool 1.",
            "GPFeatureLayer (Polyline).",
            "Required input",
            "Orders transects upstream-to-downstream for spatial lags and curvature gradients.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date/year attribute column in the intersection points layer.",
            "GPString (auto-populated ValueList).",
            "DSAS_date",
            "Orders epochs chronologically when computing centerline velocity, acceleration, and volatility.",
            "date_field='Year'",
        ),
        "out_transects": _make_doc(
            "Optional destination feature class for enriched transects. Leave blank to update input transects in-place.",
            "DEFeatureClass (Polyline).",
            "None (updates in-place)",
            "Preserves the original layer unmodified if a new output path is given; otherwise enriches in-place.",
            "out_transects='River.gdb/river_transects_morphometrics'",
        ),
    },
    "ChannelDynamicsCalculator": {
        "in_transects": _make_doc(
            "Transects feature class containing NBM_<period>_L_m / R_m fields (and optionally Tool 3 morphometrics).",
            "GPFeatureLayer (Polyline).",
            "Required input",
            "Receives appended Width_Change, Migration, Dominant_Activity, Fluvial_Regime, Stability_Hazard, and Planform_Mech fields.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "period_mode": _make_doc(
            "Selects which discovered NBM periods are classified.",
            "ValueList GPString: All Available NBM Periods (from layer) | All Consecutive | All Historical to Most Recent | All Pairwise | Custom Selection.",
            "All Available NBM Periods (from layer)",
            "Determines how many epoch periods receive regime and hazard classification columns.",
            "period_mode='All Available NBM Periods (from layer)'",
        ),
        "period_combinations": _make_doc(
            "Optional explicit Start -> End pairs when period_mode is Custom Selection.",
            "GPValueTable (GPString, GPString).",
            "Auto-detected from NBM fields",
            "Restricts classification output strictly to the selected date pairs.",
            "period_combinations=[['2000', '2024']]",
        ),
    },
    "RiverMigrationForecaster": {
        "in_transects": _make_doc(
            "Morphometrically enriched transects feature class from Tool 3.",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Supplies the physical predictors (curvature, Hickin Rc/W, spatial lags, neck ratio) for ML training.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "in_intersects": _make_doc(
            "Multi-temporal intersection points feature class from Tool 1.",
            "GPFeatureLayer (Point / Multipoint).",
            "Required input",
            "Supplies historical centerline and width transitions (t1 -> t2) for training and hindcast validation.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline from Tool 1.",
            "GPFeatureLayer (Polyline).",
            "Required input",
            "Provides spatial anchor geometry for reconstructing forecasted bankline coordinates.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date/year field in the intersection points layer.",
            "GPString (auto-populated ValueList).",
            "DSAS_date",
            "Defines historical epoch timestamps and holdout hindcast year.",
            "date_field='Year'",
        ),
        "forecast_horizons": _make_doc(
            "Semicolon-separated list of future calendar years to project.",
            "GPString of integer years in [1950, 2200] separated by ';' or ','.",
            "2026;2030;2035;2040;2050",
            "Controls which future horizon polylines, channel polygons, and dt^0.22 uncertainty corridors are generated.",
            "forecast_horizons='2026;2030;2040;2050'",
        ),
        "model_family": _make_doc(
            "Predictive architecture selected for final multi-horizon projection (all 6 models are still benchmarked during hindcast).",
            "ValueList GPString: Gradient Boosting (HistGBR) | Kinematic Kalman Filter (KF) | Random Forest | Multi-Layer Perceptron (MLP) | Ridge Regression.",
            "Gradient Boosting (HistGBR)",
            "HistGBR captures nonlinear Hickin-Nanson curvature thresholds; Kalman Filter tracks linear state-space inertia; Ridge gives smooth linear baseline.",
            "model_family='Gradient Boosting (HistGBR)'",
        ),
        "out_forecast_banklines": _make_doc(
            "Required output polyline feature class for forecasted Left and Right banklines at every horizon year.",
            "DEFeatureClass (Polyline).",
            "Required output",
            "Produces coupled Centerline +/- Width/2 banklines guaranteed to have zero bankline inversions.",
            "out_forecast_banklines='River.gdb/Forecast_Banklines'",
        ),
        "out_forecast_centerlines": _make_doc(
            "Optional output polyline feature class for forecasted active channel centerlines.",
            "DEFeatureClass (Polyline).",
            "None (optional)",
            "Visualizes predicted river axis evolution independently of channel widening/narrowing.",
            "out_forecast_centerlines='River.gdb/Forecast_Centerlines'",
        ),
        "out_forecast_polygons": _make_doc(
            "Optional output polygon feature class enclosing the predicted active river footprint per horizon.",
            "DEFeatureClass (Polygon).",
            "None (optional)",
            "Quantifies projected wetted/active channel area (sq km) across horizons.",
            "out_forecast_polygons='River.gdb/Forecast_Polygons'",
        ),
        "out_hazard_corridor": _make_doc(
            "Optional output polygon feature class for dynamic 95% CI uncertainty envelopes and MultiTier_Risk_Zoning.",
            "DEFeatureClass (Polygon).",
            "None (optional)",
            "Delineates statutory planning setback limits scaling sub-linearly with dt^0.22.",
            "out_hazard_corridor='River.gdb/Forecast_Hazard_Corridor'",
        ),
        "out_metrics_table": _make_doc(
            "Optional standalone table saving hindcast benchmark metrics (Centerline RMSE, Width RMSE, Hausdorff95, R2) across models.",
            "DETable.",
            "None (optional)",
            "Provides quantitative validation evidence comparing ML models on the held-out latest historical epoch.",
            "out_metrics_table='River.gdb/Model_Benchmark_Metrics'",
        ),
        "out_figures_dir": _make_doc(
            "Optional output folder for 300 DPI model insight and convergence plots.",
            "DEFolder.",
            "None (optional)",
            "Saves publication-ready figures illustrating training curves, error scaling, and feature importance.",
            "out_figures_dir='outputs/figures/forecast'",
        ),
    },
    "RiverSummaryStatistics": {
        "in_transects": _make_doc(
            "Enriched transects feature class containing historical rates, morphometrics, regimes, and/or forecast fields.",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Provides all transect-level measurements aggregated into the 5 summary tables.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "out_tables_gdb": _make_doc(
            "Optional target File Geodatabase (or GeoPackage/folder) for the 5 native summary tables. Defaults to input workspace.",
            "DEWorkspace.",
            "Derived from input transects workspace",
            "Controls where Summary_Stats_* native tables are written.",
            "out_tables_gdb='River.gdb'",
        ),
        "out_csv_folder": _make_doc(
            "Optional folder where CSV spreadsheet exports of all 5 summary tables are written.",
            "DEFolder.",
            "None (optional)",
            "Facilitates external tabular inspection in Excel, pandas, R, or LaTeX manuscripts.",
            "out_csv_folder='outputs/tables/summary_csv'",
        ),
        "out_figures_dir": _make_doc(
            "Optional folder where 8 high-resolution 300 DPI analytical charts are rendered.",
            "DEFolder.",
            "None (optional)",
            "Generates visual summary plots of model benchmarks, XAI rankings, and Hickin-Nanson curves.",
            "out_figures_dir='outputs/figures/summary'",
        ),
    },
}


def build_master_toolbox_xml(tool_count: int = 8) -> str:
    """Builds the master `RiverAnalysisTools.pyt.xml` metadata file."""
    root = ET.Element("metadata", {"xml:lang": "en"})

    esri = ET.SubElement(root, "Esri")
    ET.SubElement(esri, "CreaDate").text = "20261127"
    ET.SubElement(esri, "CreaTime").text = "18000000"
    ET.SubElement(esri, "ArcGISFormat").text = "1.0"
    ET.SubElement(esri, "SyncOnce").text = "TRUE"
    ET.SubElement(esri, "ArcGISProfile").text = "ItemDescription"
    ET.SubElement(esri, "ModDate").text = "20261127"
    ET.SubElement(esri, "ModTime").text = "180000"

    toolbox = ET.SubElement(root, "toolbox", {"name": "RiverAnalysisTools", "alias": "RiverAnalysisTools"})
    ET.SubElement(toolbox, "arcToolboxHelpPath").text = r"c:\program files\arcgis\pro\Resources\Help\gp"
    ET.SubElement(toolbox, "toolsets")

    data_id_info = ET.SubElement(root, "dataIdInfo")
    id_citation = ET.SubElement(data_id_info, "idCitation")
    ET.SubElement(id_citation, "resTitle").text = (
        "RiverAnalysisTools: Static Datum, 9-Step Satellite Bankline Extraction, Morphodynamics & ML Forecasting Pipeline"
    )
    ET.SubElement(data_id_info, "idPurp").text = (
        "A production-grade, open-source geospatial and machine learning engineering pipeline "
        "compatible with ArcGIS Pro 3.x+, headless CLI, and the `river_analysis` Python library for "
        "static river datum generation, 9-step Polygon-First satellite bankline extraction, DSAS change detection, "
        "29-field morphodynamics, regime classification, and multi-horizon channel migration forecasting."
    )
    ET.SubElement(data_id_info, "idAbs").text = (
        f"RiverAnalysisTools comprises {tool_count} interconnected geoprocessing tools organized into 3 toolsets:\n"
        "1. Data Acquisition & Bankline Extraction:\n"
        "   - 0a. Build River Static Reference Datum (RiverStaticDatumBuilder)\n"
        "   - 0b. Automated River Bankline Extractor (9-Step Engine) (RiverBodyExtractor)\n"
        "2. Historical Change & Morphodynamics:\n"
        "   - 1. River Bank Change Analysis (RiverBankChangeAnalysis)\n"
        "   - 2. Custom Period Change Calculator (CustomPeriodChangeCalculator)\n"
        "   - 3. Bankline Morphometrics & Kinematics Calculator (BanklineMorphometricsCalculator)\n"
        "   - 4. Fluvial Regime & Channel Dynamics Classifier (ChannelDynamicsCalculator)\n"
        "3. Forecasting & Reporting:\n"
        "   - 5. River Channel Migration Forecaster (RiverMigrationForecaster)\n"
        "   - 6. River Summary Statistics & Visual Insights Generator (RiverSummaryStatistics)\n\n"
        "Author: Raihan Ahmad Khan (raihanahmadkhan@gmail.com)"
    )

    search_keys = ET.SubElement(data_id_info, "searchKeys")
    for tag in [
        "River Migration",
        "Geomorphology",
        "Bankline Extraction",
        "Zero-GEE STAC",
        "Sentinel-2",
        "Landsat",
        "Machine Learning",
        "ArcGIS Pro",
        "Transects",
        "Hickin-Nanson",
    ]:
        ET.SubElement(search_keys, "keyword").text = tag

    _indent_xml(root)
    xml_path = os.path.join(REPO_ROOT, "RiverAnalysisTools.pyt.xml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8"))
    print(f"Updated: {xml_path}")
    return xml_path


def build_tool_xml_from_instance(tool_cls: Any) -> str:
    """
    Inspects a tool class from `RiverAnalysisTools.pyt` (`getParameterInfo()`),
    verifies every parameter has rich documentation, and writes `RiverAnalysisTools.<Tool>.pyt.xml`.
    """
    tool_obj = tool_cls()
    tool_name = tool_cls.__name__
    display_name = tool_obj.label
    params = tool_obj.getParameterInfo()

    if tool_name not in TOOL_SUMMARIES:
        raise KeyError(f"Missing TOOL_SUMMARIES entry for tool '{tool_name}'")
    if tool_name not in PARAM_DOCS:
        raise KeyError(f"Missing PARAM_DOCS entry for tool '{tool_name}'")

    doc_map = PARAM_DOCS[tool_name]
    actual_names = [p.name for p in params]
    missing_docs = [n for n in actual_names if n not in doc_map]
    extra_docs = [n for n in doc_map if n not in actual_names]
    if missing_docs or extra_docs:
        raise ValueError(
            f"Metadata/parameter mismatch for {tool_name}: missing_docs={missing_docs}, extra_docs={extra_docs}"
        )

    root = ET.Element("metadata", {"xml:lang": "en"})
    esri = ET.SubElement(root, "Esri")
    ET.SubElement(esri, "CreaDate").text = "20261127"
    ET.SubElement(esri, "CreaTime").text = "18000000"
    ET.SubElement(esri, "ArcGISFormat").text = "1.0"
    ET.SubElement(esri, "SyncOnce").text = "TRUE"
    ET.SubElement(esri, "ArcGISProfile").text = "ItemDescription"
    ET.SubElement(esri, "ModDate").text = "20261127"
    ET.SubElement(esri, "ModTime").text = "180000"

    tool_elem = ET.SubElement(
        root,
        "tool",
        {"name": tool_name, "displayname": display_name, "toolboxalias": "RiverAnalysisTools"},
    )
    ET.SubElement(tool_elem, "summary").text = TOOL_SUMMARIES[tool_name]

    params_elem = ET.SubElement(tool_elem, "parameters")
    for p in params:
        p_doc = doc_map[p.name]
        p_elem = ET.SubElement(
            params_elem,
            "param",
            {
                "name": p.name,
                "displayname": p.displayName,
                "type": p.parameterType,
                "direction": p.direction,
                "datatype": _format_datatype(p.datatype),
            },
        )
        ET.SubElement(p_elem, "dialogReference").text = p_doc["dialogReference"]
        ET.SubElement(p_elem, "commandReference").text = p_doc["commandReference"]

    _indent_xml(root)
    xml_path = os.path.join(REPO_ROOT, f"RiverAnalysisTools.{tool_name}.pyt.xml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8"))
    print(f"Updated: {xml_path} ({len(params)} parameters)")
    return xml_path


def generate_all_metadata() -> List[str]:
    """Generates synchronized metadata XMLs for the master toolbox and all 8 tools."""
    print("=" * 75)
    print("  UPDATING RIVER ANALYSIS TOOLS METADATA XML SPECIFICATIONS (8 TOOLS)")
    print("=" * 75)

    pyt_mod = _load_pyt_module(PYT_PATH)
    tb = pyt_mod.Toolbox()

    written = [build_master_toolbox_xml(tool_count=len(tb.tools))]
    for tool_cls in tb.tools:
        written.append(build_tool_xml_from_instance(tool_cls))

    print(f"\nAll {len(written)} Toolbox Metadata XML files successfully updated and verified!")
    return written


if __name__ == "__main__":
    generate_all_metadata()
