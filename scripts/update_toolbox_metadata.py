# -*- coding: utf-8 -*-
"""
scripts/update_toolbox_metadata.py
==================================
Synchronizes and enriches the ArcGIS Pro metadata XML files for `RiverAnalysisTools.pyt`
and ALL 7 tools across 3 Parts:
  - Part 1: RiverBodyExtractor (1.1)
  - Part 2: RiverBankChangeAnalysis (2.1), CustomPeriodChangeCalculator (2.2),
            BanklineMorphometricsCalculator (2.3), ChannelDynamicsCalculator (2.4)
  - Part 3: RiverMigrationForecaster (3.1), RiverSummaryStatistics (3.2)

Loads `RiverAnalysisTools.pyt` directly and asserts 100% 1-to-1 correspondence on
parameter `name`, `displayname`, `type`, `direction`, and `datatype`, while writing
human-first `dialogReference` (ArcGIS Pro GUI) and `commandReference` (ArcPy / CLI)
documentation explaining purpose, valid types/units/ranges, defaults, effect on results,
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
        f"<p><b>What Changes When Adjusted:</b> {html.escape(effect)}</p>"
        f"<p><b>Example:</b> <code>{html.escape(example)}</code></p>"
        "</div>"
    )
    cmd_ref = (
        f"{meaning} "
        f"Valid: {valid_spec}. "
        f"Default: {default_val}. "
        f"What changes when adjusted: {effect} "
        f"Example: {example}"
    )
    return {"dialogReference": dialog_html, "commandReference": cmd_ref}


# =============================================================================
# TOOL SUMMARIES & HUMAN-FIRST PARAMETER DOCUMENTATION (ALL 7 TOOLS)
# =============================================================================

TOOL_SUMMARIES: Dict[str, str] = {
    "RiverBodyExtractor": (
        "<div><p><b>1.1 Automated River Bankline, Polygon &amp; Centerline Extractor</b> delineates clean, "
        "non-crossing annual River Polygons, Left and Right banklines, and medial-axis centerlines from a "
        "river guide polyline and satellite imagery using a 9-step polygon-first corridor engine.</p>"
        "<p><b>Cloud STAC (Default):</b> Streams free public Sentinel-2 L2A Cloud-Optimized GeoTIFFs from "
        "Element 84 Earth Search (AWS) and fills residual cloud gaps with free public Landsat-8/9 Collection 2 "
        "Level-2 imagery from Microsoft Planetary Computer. No login or API token is required (supplying an "
        "optional Planetary Computer subscription key raises rate limits for very large runs). Direct Download "
        "(Copernicus CDSE + USGS M2M) and Local Imagery Folder modes are also supported.</p>"
        "<p><b>River Configuration (Optional):</b> Customize seasonal window, cloud cap, adaptive Otsu water "
        "threshold rails, exclusion polygons, and minimum bank clearance directly in the dialog—no YAML file "
        "required—or load/export a reusable YAML config for repeat runs.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, <code>parallelProcessingFactor</code> (when CPU Cores is -1), and "
        "<code>outputCoordinateSystem</code>. Ignores <code>extent</code>, <code>mask</code>, "
        "<code>cellSize</code>, and <code>snapRaster</code> because corridor extent and native sensor "
        "resolution (10 m / 30 m) are managed automatically.</p></div>"
    ),
    "RiverBankChangeAnalysis": (
        "<div><p><b>2.1 River Bank Change Analysis</b> generates automatically sized, strictly non-crossing "
        "orthogonal transects along your multi-temporal Left and Right river banklines and computes Net Bankline "
        "Movement (NBM, m), End Point Rate (EPR, m/yr), Linear Regression Rate (LRR, m/yr &amp; R2), "
        "inverse-variance Weighted Linear Regression (WLR, m/yr, R2 &amp; SE), and annual channel widths.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code>. Ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "CustomPeriodChangeCalculator": (
        "<div><p><b>2.2 Custom Period Change Calculator</b> computes Net Bankline Movement (NBM, m) and "
        "End Point Rate (EPR, m/yr) across preset or user-chosen historical epoch pairs (such as pre-dam vs. "
        "post-dam or flood-year intervals) without regenerating the baseline or transect geometries.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code> and <code>scratchGDB</code>. "
        "Appends new fields to the input transects layer in place; ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "BanklineMorphometricsCalculator": (
        "<div><p><b>2.3 Bankline Morphometrics &amp; Kinematics</b> computes 29 physical and kinematic "
        "descriptors on each transect, including centerline curvature, Hickin-Nanson bend tightness ratio "
        "(Rc/W), migration velocity, acceleration, upstream spatial lags, local reach sinuosity, bank "
        "asymmetry, and meander neck-cutoff proximity.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code> (when writing to a new "
        "output feature class). Ignores <code>extent</code>, <code>mask</code>, and raster environments.</p></div>"
    ),
    "ChannelDynamicsCalculator": (
        "<div><p><b>2.4 Fluvial Regime &amp; Channel Dynamics</b> classifies each transect and period into "
        "width-normalized channel behaviors, 14 fluvial regimes, 5-tier Bank Stability Hazard levels, "
        "outer-bank meander attack zones (Rc/W between 2.0 and 3.2), and active neck-cutoff threats.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code> and <code>scratchGDB</code>. "
        "Appends classification fields to the input transects layer in place; ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "RiverMigrationForecaster": (
        "<div><p><b>3.1 River Channel Migration Forecaster</b> predicts future banklines, centerlines, "
        "active river polygons, and calibrated 68%/95% uncertainty corridors using coupled Centerline + "
        "log-Width machine-learning models (zero bankline inversions) trained with strict causal predictors "
        "and spatio-temporal blocked cross-validation.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code>. Ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "RiverSummaryStatistics": (
        "<div><p><b>3.2 Summary Statistics &amp; Visual Insights</b> compiles 5 reach-level summary tables "
        "(Historical Rates &amp; Widths, Morphometrics &amp; Kinematics, Regimes &amp; Stability Hazards, "
        "Multi-Horizon Forecasts, and Master Executive Summary) into a geodatabase or GeoPackage, optionally "
        "exports CSV spreadsheets, and optionally renders 8 high-resolution 300 DPI analytical charts.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, and "
        "<code>overwriteOutput</code>. Ignores <code>extent</code>, <code>mask</code>, and raster "
        "environments.</p></div>"
    ),
}

PARAM_DOCS: Dict[str, Dict[str, Dict[str, str]]] = {
    "RiverBodyExtractor": {
        "in_guide_polyline": _make_doc(
            "Polyline feature layer roughly tracing the river from upstream to downstream. This is the only spatial input needed for a quick run.",
            "Polyline feature layer in a Projected Coordinate System (metric units, e.g., UTM). Optional only if a River Config YAML is supplied.",
            "None (required unless Declarative River Config YAML is provided)",
            "Sets flow direction (which determines Left vs. Right bank), centers the search corridor, and filters out disconnected off-channel water bodies.",
            "in_guide_polyline='River.gdb/Guide_Line_UTM'",
        ),
        "extraction_mode": _make_doc(
            "Chooses where satellite imagery comes from. Cloud STAC streams free public Sentinel-2 L2A COGs from Element 84 Earth Search (AWS) and fills cloud gaps with free Landsat-8/9 imagery from Microsoft Planetary Computer—no login or API token needed (an optional Planetary Computer key raises rate limits).",
            "Choice list: Cloud STAC (Sentinel-2 & Landsat) | Direct Download (Copernicus CDSE + USGS M2M) | Local Imagery Folder.",
            "Cloud STAC (Sentinel-2 & Landsat)",
            "Cloud STAC requires zero credentials and streams only pixels inside the river corridor; Direct Download downloads full scenes using your CDSE/USGS accounts; Local Imagery Folder processes pre-downloaded GeoTIFFs offline.",
            "extraction_mode='Cloud STAC (Sentinel-2 & Landsat)'",
        ),
        "imagery_source": _make_doc(
            "Folder containing pre-downloaded satellite GeoTIFFs (for Local Imagery Folder mode) or the local cache folder where downloaded scenes are stored (for Direct Download mode).",
            "Folder, raster layer, or file path. Automatically disabled in Cloud STAC mode.",
            "None (disabled in Cloud STAC mode)",
            "Provides offline imagery inputs in Local mode or controls where Direct Download caches downloaded satellite bands on disk.",
            "imagery_source='D:/Satellite_Archive/Ganga'",
        ),
        "start_year": _make_doc(
            "First calendar year to extract river polygons, banklines, and centerlines.",
            "Integer year from 1972 through next calendar year, less than or equal to End Year.",
            "2020",
            "Sets the earliest epoch in your output time series. Years before 2016 automatically use Landsat (30 m) when Sensor Type is set to Auto.",
            "start_year=2020",
        ),
        "end_year": _make_doc(
            "Last calendar year to extract river polygons, banklines, and centerlines (inclusive).",
            "Integer year from 1972 through next calendar year, greater than or equal to Start Year.",
            "2023",
            "Sets the latest epoch in your output time series. Set equal to Start Year to extract a single year.",
            "end_year=2023",
        ),
        "sensor_type": _make_doc(
            "Optical satellite sensor used to classify active river water.",
            "Choice list: Auto (Sentinel-2 >=2016, Landsat <2016) | Sentinel-2 L2A (10m) | Landsat 8/9 C2 L2 (30m).",
            "Auto (Sentinel-2 >=2016, Landsat <2016)",
            "Sentinel-2 gives sharper 10 m banklines from 2016 onward; Landsat provides 30 m historical continuity back to earlier decades; Auto picks the best sensor for each year automatically.",
            "sensor_type='Auto (Sentinel-2 >=2016, Landsat <2016)'",
        ),
        "out_gdb": _make_doc(
            "Output File Geodatabase (.gdb) or GeoPackage (.gpkg) where extracted banklines, polygons, centerlines, and diagnostic layers are saved.",
            "Workspace path (.gdb, .gpkg, or folder). Optional; defaults to ArcGIS Pro Current Workspace or a local outputs GeoPackage.",
            "Current ArcGIS Pro workspace (or outputs/river_banklines.gpkg)",
            "Determines where all extracted vector layers are stored so they can be passed directly into Tool 2.1.",
            "out_gdb='C:/Projects/River.gdb'",
        ),
        "out_left_bank": _make_doc(
            "Layer name for the extracted annual Left Bank polylines (left side when looking downstream).",
            "Valid feature class / layer name (string).",
            "Annual_Left_Banks",
            "Names the Left Bank output layer used as Input Left Bank in Tool 2.1 (River Bank Change Analysis).",
            "out_left_bank='Annual_Left_Banks'",
        ),
        "out_right_bank": _make_doc(
            "Layer name for the extracted annual Right Bank polylines (right side when looking downstream).",
            "Valid feature class / layer name (string).",
            "Annual_Right_Banks",
            "Names the Right Bank output layer used as Input Right Bank in Tool 2.1 (River Bank Change Analysis).",
            "out_right_bank='Annual_Right_Banks'",
        ),
        "out_polygon": _make_doc(
            "Optional layer name for the extracted annual active River Polygons (closed channel belt envelope).",
            "Valid feature class / layer name (string).",
            "Annual_River_Polygons",
            "Saves the cleaned closed water polygon per year for area calculations, mapping, and island tracking.",
            "out_polygon='Annual_River_Polygons'",
        ),
        "out_centerline": _make_doc(
            "Optional layer name for the extracted annual medial-axis Centerlines.",
            "Valid feature class / layer name (string).",
            "Annual_Centerlines",
            "Saves the smoothed centerline positioned symmetrically between the extracted Left and Right banks.",
            "out_centerline='Annual_Centerlines'",
        ),
        "save_monthly": _make_doc(
            "Writes intermediate step-by-step diagnostic layers (raw water polygons, reach-filtered polygons, pruned channel envelope) alongside the final banklines.",
            "Boolean (True / False).",
            "True",
            "Helpful for visually checking how clouds, tributaries, or braids were handled; turn off to save disk space and slightly reduce runtime.",
            "save_monthly=True",
        ),
        "river_config_yaml": _make_doc(
            "Optional YAML file defining multi-regime river settings (per-reach corridor widths, seasonal window, Otsu rails, and exclusion masks). Not required for standard runs—you can also set key options directly below.",
            "Existing .yaml or .yml file.",
            "None (optional)",
            "Loads a reusable river profile. Any native River Configuration field filled in below overrides the corresponding YAML value for this run.",
            "river_config_yaml='rivers/ganga/config.yaml'",
        ),
        "season_start": _make_doc(
            "Start of the seasonal satellite search window as month-day (MM-DD), typically the start of the low-flow dry season when riverbanks are clearest.",
            "String in MM-DD format (01-01 through 12-31). Leave blank to inherit from YAML or use built-in default.",
            "None (built-in default: '10-15')",
            "Shifts which months of satellite imagery are composited each year. Choose a dry-season window to avoid monsoon clouds and temporary flood inundation.",
            "season_start='11-01'",
        ),
        "season_end": _make_doc(
            "End of the seasonal satellite search window as month-day (MM-DD). Supports windows that wrap across New Year (e.g., 11-15 to 02-15).",
            "String in MM-DD format (01-01 through 12-31). Leave blank to inherit from YAML or use built-in default.",
            "None (built-in default: '11-30')",
            "Wider windows find more cloud-free scenes; narrower windows keep river stage more consistent across years.",
            "season_end='12-31'",
        ),
        "max_cloud_cover_pct": _make_doc(
            "Maximum scene-level cloud cover percentage allowed when querying satellite imagery.",
            "Number from 0.0 to 100.0 (%). Leave blank to inherit from YAML or use built-in default.",
            "None (built-in default: 60.0%)",
            "Lower values (e.g., 20%) select only very clear scenes; higher values (e.g., 60-80%) help cloudy tropical basins find enough partial-clear scenes to composite.",
            "max_cloud_cover_pct=40.0",
        ),
        "otsu_rail_min": _make_doc(
            "Lower safety bound on the automatic Otsu water-index threshold so dark wet sand or shadows are not misclassified as open water.",
            "Number from -1.0 to 1.0, strictly less than Adaptive Otsu Upper Rail. Leave blank to inherit from YAML or use built-in default.",
            "None (built-in default: -0.08)",
            "Raising this value (e.g., toward 0.0) makes water detection stricter in turbid or shadowy reaches; lowering it captures shallow or sediment-heavy water.",
            "otsu_rail_min=-0.05",
        ),
        "otsu_rail_max": _make_doc(
            "Upper safety bound on the automatic Otsu water-index threshold so bright sediment plumes do not push the threshold too high and drop real water.",
            "Number from -1.0 to 1.0, strictly greater than Adaptive Otsu Lower Rail. Leave blank to inherit from YAML or use built-in default.",
            "None (built-in default: 0.15)",
            "Lowering this cap keeps turbid water included even when the scene contains very bright sandbars; raising it allows stricter thresholds on clear water.",
            "otsu_rail_max=0.20",
        ),
        "exclusion_polygons": _make_doc(
            "Optional polygon layer masking out water features that should never be merged into the main river (such as off-channel reservoirs, aquaculture ponds, or parallel canals).",
            "Polygon feature layer (GeoJSON, Shapefile, GeoPackage, or File Geodatabase feature class).",
            "None (optional)",
            "Erases masked areas from the raw water classification before bankline extraction so nearby lakes or canals never pull the river boundary outward.",
            "exclusion_polygons='River.gdb/Canal_Exclusions'",
        ),
        "min_channel_clearance_m": _make_doc(
            "Minimum allowed separation distance in meters between the extracted Left and Right banklines to prevent zero-width pinches on narrow or braided constrictions.",
            "Number >= 0.0 meters. Leave blank to inherit from YAML or use built-in default.",
            "None (built-in default: 30.0 m)",
            "Ensures Left and Right banks stay cleanly separated with zero crossings; lower it for narrow streams (< 30 m wide) or raise it for wide alluvial rivers.",
            "min_channel_clearance_m=20.0",
        ),
        "export_config_yaml": _make_doc(
            "Optional output path to save the resolved River Configuration (including any overrides entered above) as a reusable YAML file.",
            "Output .yaml or .yml file path.",
            "None (optional)",
            "Creates a clean, documented YAML profile you can share with colleagues or reload in future GUI, CLI, or Python runs for exact reproducibility.",
            "export_config_yaml='C:/Projects/my_river_config.yaml'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks expert controls for corridor buffer geometry, spectral water thresholds, optional 3D DEM valley barriers, CPU parallelism, and optional Cloud STAC keys.",
            "Boolean (True / False).",
            "False",
            "Keep unchecked for standard runs where automatic defaults work well; check only when you need to fine-tune expert parameters.",
            "show_advanced_options=False",
        ),
        "enable_landsat_infill": _make_doc(
            "When extracting Sentinel-2 years (2016 onward), automatically fills remaining cloudy or missing corridor pixels using Landsat 8/9 imagery.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "True",
            "Heals persistent cloud gaps without altering clear 10 m Sentinel-2 pixels. Turn off only if you require pure 10 m Sentinel-2 pixels everywhere.",
            "enable_landsat_infill=True",
        ),
        "buffer_km": _make_doc(
            "Half-width search distance (in kilometers on each side of the guide polyline) used to clip satellite imagery and restrict water extraction.",
            "Number > 0.0 km (typical 5-25 km, enabled when Show Advanced Options is checked).",
            "10.0 km",
            "Increase for very wide braided belts or large meander bends that migrate far from the guide line; decrease for narrow valleys to speed up processing and exclude floodplain lakes.",
            "buffer_km=12.0",
        ),
        "trim_km": _make_doc(
            "Distance (in kilometers) trimmed off both upstream and downstream ends of the extracted banklines to remove corridor-boundary end-cap artifacts.",
            "Number >= 0.0 km (typical 0.5-2.0 km, enabled when Show Advanced Options is checked).",
            "1.0 km",
            "Larger values remove terminal hooks more aggressively at the cost of a slightly shorter reach; set to 0.0 to keep the full guide span.",
            "trim_km=1.0",
        ),
        "metric_crs_mode": _make_doc(
            "Projected metric coordinate system strategy used internally for accurate distance and area calculations along the corridor.",
            "Choice list: dynamic_utm | central_utm | corridor_tmerc | corridor_omerc | corridor_albers | epsg:3857 (enabled when Show Advanced Options is checked).",
            "dynamic_utm",
            "dynamic_utm automatically selects the best local UTM zone or continuous corridor projection to avoid Web Mercator distance/area distortion.",
            "metric_crs_mode='dynamic_utm'",
        ),
        "voronoi_step_m": _make_doc(
            "Vertex sampling spacing (meters) used when building the medial-axis centerline skeleton. Leave blank to auto-scale from channel width.",
            "Number > 0.0 meters or blank (enabled when Show Advanced Options is checked).",
            "Blank (auto-scaled to channel width)",
            "Smaller spacing resolves fine bends on narrow rivers but uses more memory; auto-scaling balances accuracy and speed automatically.",
            "voronoi_step_m=None",
        ),
        "snap_search_dist_m": _make_doc(
            "Maximum search radius (meters) used to snap bankline endpoints cleanly to the outer river polygon boundary. Leave blank to auto-scale.",
            "Number > 0.0 meters or blank (enabled when Show Advanced Options is checked).",
            "Blank (auto-scaled)",
            "Controls how far bank endpoints can search to close small gaps at corridor ends.",
            "snap_search_dist_m=None",
        ),
        "corridor_chunk_km": _make_doc(
            "Splits very long continental rivers (> 1,000 km) into overlapping chunks of this length and splices them seamlessly to keep memory usage low. Leave blank to disable chunking.",
            "Number > 0.0 km or blank (enabled when Show Advanced Options is checked).",
            "1000.0 km",
            "Prevents out-of-memory errors on multi-thousand-kilometer reaches while preserving continuous, non-crossing banklines.",
            "corridor_chunk_km=1000.0",
        ),
        "water_offset": _make_doc(
            "Manual shift added to the automatic Otsu water-index threshold for fine-tuning water sensitivity.",
            "Number typically in [-0.25, +0.25] (enabled when Show Advanced Options is checked).",
            "0.0",
            "Positive values (e.g., +0.05) make water classification stricter to exclude wet sandbars; negative values (e.g., -0.05) include shallower or more turbid water.",
            "water_offset=0.0",
        ),
        "min_area_ha": _make_doc(
            "Smallest contiguous water polygon (in hectares) kept during initial vectorization.",
            "Number > 0.0 hectares (typical 1.0-5.0 ha, enabled when Show Advanced Options is checked).",
            "2.0 ha",
            "Raising this removes small farm ponds and noise speckles faster; lowering it retains narrow headwater channels.",
            "min_area_ha=1.5",
        ),
        "water_index_method": _make_doc(
            "Spectral water index formula used to separate open water from land.",
            "Choice list: Ensemble Consensus (MNDWI + AWEI + NDWI) | MNDWI (Green - SWIR1) / (Green + SWIR1) | AWEIsh (Shadow-Penetrating Multi-Band) | AWEInsh (Non-Shadow Multi-Band) | NDWI (Green - NIR) / (Green + NIR).",
            "Ensemble Consensus (MNDWI + AWEI + NDWI)",
            "Ensemble Consensus balances urban shadow rejection and turbid water detection; AWEIsh is helpful in steep canyon shadows; MNDWI is fast for clear alluvial channels.",
            "water_index_method='Ensemble Consensus (MNDWI + AWEI + NDWI)'",
        ),
        "hls_harmonize": _make_doc(
            "Applies NASA Harmonized Landsat-Sentinel (HLS) bandpass adjustment when filling Sentinel-2 cloud gaps with Landsat pixels.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "True",
            "Prevents brightness jumps or seam lines where Landsat infill meets Sentinel-2 pixels.",
            "hls_harmonize=True",
        ),
        "min_corridor_missing_pct": _make_doc(
            "Minimum percentage of missing or clouded pixels inside the active river corridor required before triggering Landsat cloud infill.",
            "Number from 0.0 to 100.0 % (enabled when Show Advanced Options is checked).",
            "0.5%",
            "Lower values infill even tiny cloud patches over the river; higher values skip Landsat infill when Sentinel-2 coverage is already nearly complete.",
            "min_corridor_missing_pct=0.5",
        ),
        "kernel_radius": _make_doc(
            "Morphological closing radius in pixels used to bridge tiny 1-2 pixel water breaks. Leave blank to auto-scale by satellite resolution.",
            "Integer >= 1 pixel or blank (enabled when Show Advanced Options is checked).",
            "Blank (auto-scaled: 1 px for 30 m Landsat, 2 px for 10 m Sentinel-2)",
            "Larger radii smooth jagged water edges and close narrow sandbar gaps but can over-widen narrow streams.",
            "kernel_radius=None",
        ),
        "use_dem_barrier": _make_doc(
            "Enables an optional 3D elevation barrier that stops channel closing from crossing steep valley walls or high terraces.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "False (recommended for flat alluvial floodplains; enable for mountain gorges)",
            "Confines the extracted channel inside incised valley walls; leave off on unconfined floodplains to avoid unnecessary DEM streaming.",
            "use_dem_barrier=False",
        ),
        "dem_path": _make_doc(
            "Optional local Digital Elevation Model (GeoTIFF or VRT). If left blank while the 3D DEM barrier is enabled, Copernicus GLO-30 (30 m) elevation tiles are streamed automatically.",
            "Raster file or layer (enabled when Show Advanced Options and 3D DEM Barrier are checked).",
            "None (auto-streams free Copernicus GLO-30)",
            "Supplies higher-resolution local terrain data (such as LiDAR) when available for gorge confinement.",
            "dem_path='DEM_Cache/valley_dem.tif'",
        ),
        "barrier_relief_m": _make_doc(
            "Height above the local riverbed (in meters) treated as an impenetrable valley wall when the 3D DEM barrier is active.",
            "Number > 0.0 meters (typical 15-50 m, enabled when 3D DEM Barrier is checked).",
            "30.0 m",
            "Lower values confine the channel tightly to low terraces; higher values block only tall canyon walls.",
            "barrier_relief_m=30.0",
        ),
        "relief_mode": _make_doc(
            "Method used to measure valley-wall height above the riverbed when the 3D DEM barrier is active.",
            "Choice list: hand | euclidean (enabled when 3D DEM Barrier is checked).",
            "hand",
            "hand (Height Above Nearest Drainage) follows hydrological flow paths for accurate terrace heights; euclidean compares directly to the nearest centerline elevation.",
            "relief_mode='hand'",
        ),
        "parallel_cores": _make_doc(
            "Number of CPU workers used for parallel tile processing. Set to -1 to auto-detect (also honors ArcGIS Pro's parallelProcessingFactor environment when -1).",
            "Integer: -1 (auto) or >= 1 (enabled when Show Advanced Options is checked).",
            "-1 (auto)",
            "More workers speed up multi-tile corridors; lower the count (e.g., 2 or 4) on machines with limited RAM.",
            "parallel_cores=4",
        ),
        "raster_storage_mode": _make_doc(
            "Controls how much temporary raster data is kept on disk for each tile.",
            "Choice list: full | compact | stream_cleanup (enabled when Show Advanced Options is checked).",
            "full",
            "full saves full multi-band rasters; compact saves tiny 2-band water masks (~1-4 MB/tile); stream_cleanup vectorizes immediately and deletes temp GeoTIFFs for minimal disk use.",
            "raster_storage_mode='compact'",
        ),
        "early_stop_coverage_pct": _make_doc(
            "Stops streaming additional Cloud STAC scenes once the river corridor reaches this percentage of cloud-free coverage (after at least 2 clear scenes).",
            "Number in (0.0, 100.0] % (enabled when Show Advanced Options is checked).",
            "99.0%",
            "Speeds up Cloud STAC runs 2x-3x by skipping redundant satellite passes once the river is already clear.",
            "early_stop_coverage_pct=99.0",
        ),
        "credentials_json_file": _make_doc(
            "Optional path to a JSON file containing your satellite API credentials (only needed for Direct Download mode or an optional Planetary Computer key).",
            "Existing .json file (modeled after scripts/api_credentials.json.example).",
            "None (not needed for Cloud STAC)",
            "Loads credentials without typing secrets into the dialog. Explicit parameter fields below override values in this file.",
            "credentials_json_file='C:/secure/api_credentials.json'",
        ),
        "cdse_client_id": _make_doc(
            "Copernicus Data Space Ecosystem (CDSE) OAuth2 Client ID for Direct Download mode (Sentinel-2).",
            "String (or set CDSE_CLIENT_ID environment variable). Not needed for Cloud STAC.",
            "None",
            "Authenticates Sentinel-2 scene downloads when Direct Download mode is selected.",
            "cdse_client_id='sh-xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'",
        ),
        "cdse_client_secret": _make_doc(
            "Copernicus CDSE OAuth2 Client Secret (masked in the UI and hidden from Geoprocessing History and logs).",
            "Hidden string (or set CDSE_CLIENT_SECRET environment variable). Not needed for Cloud STAC.",
            "None",
            "Paired with CDSE Client ID for OAuth2 authentication in Direct Download mode.",
            "cdse_client_secret='***REDACTED***'",
        ),
        "cdse_username": _make_doc(
            "Copernicus CDSE account email/username (alternative login when not using an OAuth Client ID/Secret).",
            "String (or set CDSE_USERNAME environment variable). Not needed for Cloud STAC.",
            "None",
            "Used with CDSE Password to obtain download tokens in Direct Download mode.",
            "cdse_username='user@example.org'",
        ),
        "cdse_password": _make_doc(
            "Copernicus CDSE account password (masked in the UI and hidden from Geoprocessing History and logs).",
            "Hidden string (or set CDSE_PASSWORD environment variable). Not needed for Cloud STAC.",
            "None",
            "Paired with CDSE Username when OAuth client credentials are not supplied.",
            "cdse_password='***REDACTED***'",
        ),
        "usgs_username": _make_doc(
            "USGS EROS Registration System (ERS) username for Direct Download mode (Landsat).",
            "String (or set USGS_USERNAME environment variable). Not needed for Cloud STAC.",
            "None",
            "Required in Direct Download mode when downloading Landsat scenes (< 2016 or infill).",
            "usgs_username='my_usgs_user'",
        ),
        "usgs_app_token": _make_doc(
            "USGS M2M Application Token (masked in the UI and hidden from Geoprocessing History and logs).",
            "Hidden string (or set USGS_APP_TOKEN environment variable). Not needed for Cloud STAC.",
            "None",
            "Authenticates USGS M2M sessions for Landsat Collection 2 Level-2 downloads in Direct Download mode.",
            "usgs_app_token='***REDACTED***'",
        ),
        "pc_subscription_key": _make_doc(
            "Optional Microsoft Planetary Computer subscription key for higher STAC rate limits during very large Cloud STAC runs.",
            "Hidden string (optional; Cloud STAC works anonymously with zero key).",
            "None (optional)",
            "Raises request rate limits on continental-scale runs; leave blank for normal use.",
            "pc_subscription_key='***REDACTED***'",
        ),
    },
    "RiverBankChangeAnalysis": {
        "in_left_bank": _make_doc(
            "Multi-temporal Left Bank polyline layer (from Tool 1.1 or manual digitization) with a date or year attribute.",
            "Polyline feature layer in a Projected Coordinate System (metric units).",
            "Required input",
            "Defines the left channel boundary at each survey year for migration rate (NBM, EPR, LRR, WLR) and channel width calculations.",
            "in_left_bank='River.gdb/Annual_Left_Banks'",
        ),
        "in_right_bank": _make_doc(
            "Multi-temporal Right Bank polyline layer with a date or year attribute.",
            "Polyline feature layer in a Projected Coordinate System (metric units).",
            "Required input",
            "Defines the right channel boundary and guides automatic placement of the outer reference baseline.",
            "in_right_bank='River.gdb/Annual_Right_Banks'",
        ),
        "date_field": _make_doc(
            "Attribute field containing the survey year (e.g., 2020) or date string (e.g., 2020-11-15).",
            "Field name from the input bank layers (auto-populated dropdown).",
            "Auto-detected (DSAS_date, Date, or Year)",
            "Orders banklines chronologically and sets the time intervals used to compute annual erosion/accretion rates (m/yr).",
            "date_field='Year'",
        ),
        "transect_spacing": _make_doc(
            "Distance along the baseline between adjacent orthogonal measurement transects.",
            "Linear unit > 0 (e.g., '100 Meters', '250 Meters').",
            "100 Meters",
            "Smaller spacing (50-100 m) captures sharp bend erosion hotspots; larger spacing (250-500 m) runs faster on very long rivers.",
            "transect_spacing='100 Meters'",
        ),
        "out_baseline": _make_doc(
            "Output polyline feature class for the automatically generated reference baseline.",
            "Output polyline feature class (.gdb or .gpkg).",
            "baseline",
            "Required downstream by Tools 2.2, 2.3, and 3.1 to order transects upstream-to-downstream and measure bank distances.",
            "out_baseline='River.gdb/baseline'",
        ),
        "out_transects": _make_doc(
            "Primary output polyline feature class containing non-crossing transects populated with NBM, EPR, LRR, WLR, and annual Width fields.",
            "Output polyline feature class (.gdb or .gpkg).",
            "river_change_statistics",
            "Core analytical layer consumed by Tools 2.2, 2.3, 2.4, 3.1, and 3.2.",
            "out_transects='River.gdb/river_change_statistics'",
        ),
        "out_intersects": _make_doc(
            "Output point feature class recording every transect-bankline intersection with Bank_Side and date attributes.",
            "Output point feature class (.gdb or .gpkg).",
            "intersects",
            "Required downstream by Tools 2.2, 2.3, and 3.1 to reconstruct historical bank positions at every epoch.",
            "out_intersects='River.gdb/intersects'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks dimensionless channel-width multipliers for baseline offset/smoothing, transect span, default uncertainty, and multi-hit tie-breaking.",
            "Boolean (True / False).",
            "False",
            "Keep unchecked to use width-scaled defaults that adapt automatically from narrow creeks to wide braided rivers.",
            "show_advanced_options=False",
        ),
        "offset_w_mult": _make_doc(
            "Distance to offset the reference baseline outside the outermost banklines, expressed as a multiple of mean channel width (W).",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "1.35",
            "Increase if extreme meander bends cross the baseline; decrease to keep the baseline closer to the channel.",
            "offset_w_mult=1.35",
        ),
        "baseline_smooth_w_mult": _make_doc(
            "Smoothing tolerance applied to the reference baseline, expressed as a multiple of mean channel width (W).",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "4.0",
            "Larger values create a smoother valley-following baseline that reduces transect crowding on sharp bends.",
            "baseline_smooth_w_mult=4.0",
        ),
        "length_w_p95_mult": _make_doc(
            "Multiplier applied to the 95th-percentile historical migration corridor width when sizing transect length.",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "1.45",
            "Increase if transects stop short of very wide historical avulsions or cutoff loops.",
            "length_w_p95_mult=1.45",
        ),
        "transect_smooth_w_mult": _make_doc(
            "Orientation smoothing window (multiples of mean width W) used to align transects smoothly along the valley axis without crossings.",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "15.0",
            "Higher values produce more parallel transects around tight bends; lower values follow local bend angles more closely.",
            "transect_smooth_w_mult=15.0",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty in meters used for Weighted Linear Regression (WLR) and Level of Detection (LoD) when banklines lack an Uncy field.",
            "Number >= 0.0 meters (enabled when Show Advanced Options is checked).",
            "10.0 m (typical Sentinel-2 pixel scale)",
            "Larger uncertainty raises the threshold required to classify bank movement as statistically significant.",
            "default_uncy_m=10.0",
        ),
        "auto_orient_banks": _make_doc(
            "Automatically checks and aligns all bankline epochs to run consistently from upstream to downstream.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "True",
            "Prevents accidental erosion/accretion sign flips when combining banklines digitized in mixed directions.",
            "auto_orient_banks=True",
        ),
        "multi_hit_policy": _make_doc(
            "Rule used to pick a single bank intersection when a transect crosses a tightly looped bend more than once in the same year.",
            "Choice list: continuity | outer_envelope (enabled when Show Advanced Options is checked).",
            "continuity",
            "continuity tracks smooth trajectories from neighboring single-hit transects; outer_envelope always picks the outermost channel edge.",
            "multi_hit_policy='continuity'",
        ),
    },
    "CustomPeriodChangeCalculator": {
        "in_transects": _make_doc(
            "Transects feature class created by Tool 2.1 (River Bank Change Analysis).",
            "Polyline feature layer in a Projected Coordinate System.",
            "Required input",
            "New sub-period NBM and EPR columns are appended directly to this layer.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Intersection points feature class created by Tool 2.1.",
            "Point or Multipoint feature layer.",
            "Required input",
            "Provides the exact bank positions along each transect for every historical survey date.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline feature class created by Tool 2.1.",
            "Polyline feature layer.",
            "Required input",
            "Serves as the zero-distance reference line for measuring bank movement between dates.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the intersection points layer.",
            "Field name (auto-populated dropdown).",
            "Auto-detected from intersects",
            "Determines which historical dates appear in the period selection table.",
            "date_field='Year'",
        ),
        "period_mode": _make_doc(
            "Preset rule for choosing which Start Date -> End Date pairs to calculate.",
            "Choice list: Custom Selection (Specify in Table Below) | All Consecutive Periods (Step-by-Step) | All Historical Periods to Most Recent | All Possible Pairwise Combinations.",
            "Custom Selection (Specify in Table Below)",
            "Consecutive periods reveal flood-by-flood pulses; All Pairwise builds a full matrix of every historical transition; Custom lets you pick specific epochs.",
            "period_mode='All Consecutive Periods (Step-by-Step)'",
        ),
        "period_combinations": _make_doc(
            "Table of Start Date -> End Date pairs to evaluate (Start must be earlier than End). Enabled when Period Combination Mode is Custom Selection.",
            "Two-column table of dates/years (Start Date / Year, End Date / Year).",
            "Auto-populated from available dates",
            "Adds NBM_<t1>_<t2>_L_m, NBM_<t1>_<t2>_R_m, EPR_<t1>_<t2>_L_m_yr, and EPR_<t1>_<t2>_R_m_yr fields for each listed period.",
            "period_combinations=[['2000', '2012'], ['2012', '2024']]",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks multi-hit disambiguation and positional uncertainty overrides.",
            "Boolean (True / False).",
            "False",
            "Keep unchecked for standard runs; check only to override multi-hit behavior or default positional uncertainty.",
            "show_advanced_options=False",
        ),
        "multi_hit_policy": _make_doc(
            "Rule for selecting one intersection when a transect crosses a sinuous bankline multiple times in the same year.",
            "Choice list: continuity | outer_envelope (enabled when Show Advanced Options is checked).",
            "continuity",
            "Keeps sub-period NBM/EPR values consistent around sharp hairpin meanders.",
            "multi_hit_policy='continuity'",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty in meters used for sub-period Level of Detection (LoD) significance checks.",
            "Number >= 0.0 meters (enabled when Show Advanced Options is checked).",
            "10.0 m",
            "Controls the minimum movement threshold required to separate real bank change from mapping noise.",
            "default_uncy_m=10.0",
        ),
    },
    "BanklineMorphometricsCalculator": {
        "in_transects": _make_doc(
            "Transects feature class created by Tool 2.1 (or enriched by Tool 2.2).",
            "Polyline feature layer in a Projected Coordinate System.",
            "Required input",
            "Supplies transect geometry along which centerline and width time series are reconstructed.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Multi-epoch bankline intersection points created by Tool 2.1.",
            "Point or Multipoint feature layer.",
            "Required input",
            "Supplies multi-year Left and Right bank positions for curvature, migration velocity, acceleration, and neck-cutoff calculations.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline created by Tool 2.1.",
            "Polyline feature layer.",
            "Required input",
            "Orders transects from upstream to downstream so upstream spatial lags and curvature gradients are oriented correctly.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the intersection points layer.",
            "Field name (auto-populated dropdown).",
            "DSAS_date",
            "Orders historical epochs chronologically to compute migration velocity, acceleration, and volatility.",
            "date_field='Year'",
        ),
        "out_transects": _make_doc(
            "Optional output feature class for the enriched transects. Leave blank to append all 29 morphometric fields to the input transects in place.",
            "Output polyline feature class (.gdb or .gpkg).",
            "Blank (updates input transects in place)",
            "Specify a new path to keep a clean backup of the original transects; leave blank to enrich in place.",
            "out_transects='River.gdb/river_transects_morphometrics'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks channel-width-normalized (x W) smoothing and rolling-window settings plus multi-hit options.",
            "Boolean (True / False).",
            "False",
            "Keep unchecked for scale-invariant defaults that work across small streams and large rivers.",
            "show_advanced_options=False",
        ),
        "curvature_smooth_window_w": _make_doc(
            "Gaussian smoothing window applied to the centerline before calculating bend curvature, expressed in multiples of mean channel width (W).",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "1.0",
            "Larger values suppress pixel-level noise; smaller values preserve very sharp local bend apexes.",
            "curvature_smooth_window_w=1.0",
        ),
        "sinuosity_window_w": _make_doc(
            "Rolling reach length window (in multiples of mean channel width W) used to compute local reach sinuosity.",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "10.0",
            "Shorter windows measure single-bend sinuosity; longer windows measure multi-bend reach sinuosity.",
            "sinuosity_window_w=10.0",
        ),
        "spatial_var_window_w": _make_doc(
            "Rolling along-channel half-window (in multiples of W) for measuring spatial variability and upstream lag statistics.",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "5.0",
            "Controls how far upstream/downstream neighboring transects influence spatial variability metrics.",
            "spatial_var_window_w=5.0",
        ),
        "neck_min_arc_w": _make_doc(
            "Minimum along-channel distance (in multiples of W) required before two nearby bends are evaluated as a potential meander neck cutoff.",
            "Number > 0.0 (enabled when Show Advanced Options is checked).",
            "4.0",
            "Prevents adjacent stations on a normal gentle bend from triggering false neck-cutoff alerts.",
            "neck_min_arc_w=4.0",
        ),
        "multi_hit_policy": _make_doc(
            "Rule used when a transect crosses a convoluted bend more than once in the same epoch.",
            "Choice list: continuity | outer_envelope (enabled when Show Advanced Options is checked).",
            "continuity",
            "Keeps centerline and channel-width trajectories smooth around tight bends.",
            "multi_hit_policy='continuity'",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty in meters when intersection points do not carry an Uncy field.",
            "Number >= 0.0 meters (enabled when Show Advanced Options is checked).",
            "10.0 m",
            "Sets baseline uncertainty used in morphodynamic signal-to-noise calculations.",
            "default_uncy_m=10.0",
        ),
    },
    "ChannelDynamicsCalculator": {
        "in_transects": _make_doc(
            "Transects feature class containing NBM_<period>_L_m and NBM_<period>_R_m fields from Tool 2.1/2.2 (and optionally Tool 2.3 morphometrics).",
            "Polyline feature layer.",
            "Required input",
            "Appends Width_Change, Migration, Dominant_Activity, Fluvial_Regime (14 classes), Stability_Hazard (5 tiers), and Planform_Mech fields.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "period_mode": _make_doc(
            "Selects which NBM time periods found in the transects layer are classified.",
            "Choice list: All Available NBM Periods (from layer) | All Consecutive Periods (Step-by-Step) | All Historical Periods to Most Recent | All Possible Pairwise Combinations | Custom Selection (Specify in Table Below).",
            "All Available NBM Periods (from layer)",
            "Controls how many epoch periods receive fluvial regime and bank stability hazard classifications.",
            "period_mode='All Available NBM Periods (from layer)'",
        ),
        "period_combinations": _make_doc(
            "Explicit Start Date -> End Date pairs to classify when Period Combination Mode is set to Custom Selection.",
            "Two-column table of dates/years (enabled only in Custom Selection mode).",
            "Auto-detected from NBM fields",
            "Limits regime classification strictly to the chosen period pairs.",
            "period_combinations=[['2000', '2024']]",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks optional intersection-point uncertainty input and custom JSON threshold overrides.",
            "Boolean (True / False).",
            "False",
            "Keep unchecked for standard dimensionless regime thresholds; check to attach empirical Uncy values or customize regime cutoffs.",
            "show_advanced_options=False",
        ),
        "in_intersects": _make_doc(
            "Optional intersection points layer used to compute epoch-specific Level of Detection (LoD) from recorded Uncy values.",
            "Point or Multipoint feature layer (enabled when Show Advanced Options is checked).",
            "None (optional)",
            "Replaces default LoD assumptions with measured per-epoch positional uncertainty when available.",
            "in_intersects='River.gdb/intersects'",
        ),
        "date_field": _make_doc(
            "Date or year field in the optional intersection points layer.",
            "Field name (enabled when Show Advanced Options is checked).",
            "DSAS_date",
            "Matches intersection timestamps to NBM period columns for LoD uncertainty propagation.",
            "date_field='Year'",
        ),
        "dynamics_config": _make_doc(
            "Optional JSON object overriding dimensionless regime thresholds (such as high_rate_w_yr, w_change_norm_thr, or hickin_rc_w_min).",
            "Valid JSON object string {...} (enabled when Show Advanced Options is checked).",
            "None (uses physical defaults)",
            "Lets you calibrate stability hazard and regime cutoffs to a specific river basin without editing code.",
            'dynamics_config=\'{"high_rate_w_yr": 0.05}\'',
        ),
    },
    "RiverMigrationForecaster": {
        "in_transects": _make_doc(
            "Morphometrically enriched transects feature class produced by Tool 2.3.",
            "Polyline feature layer in a Projected Coordinate System.",
            "Required input",
            "Provides physical predictors (curvature, bend ratio Rc/W, spatial lags, neck ratio) used to train the migration models.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "in_intersects": _make_doc(
            "Multi-temporal intersection points feature class produced by Tool 2.1.",
            "Point or Multipoint feature layer.",
            "Required input",
            "Supplies historical centerline and channel-width transitions across epochs for model training and hindcast validation.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline feature class produced by Tool 2.1.",
            "Polyline feature layer.",
            "Required input",
            "Anchors spatial coordinate reconstruction when converting predicted distances back into future bankline geometries.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the intersection points layer.",
            "Field name (auto-populated dropdown).",
            "DSAS_date",
            "Orders historical epochs and identifies the most recent epoch for hindcast accuracy benchmarking.",
            "date_field='Year'",
        ),
        "forecast_horizons": _make_doc(
            "Future calendar years to forecast, separated by semicolons (or commas).",
            "String of integer years between 1950 and 2200 separated by ';' (e.g., '2026;2030;2040').",
            "2026;2030;2035;2040;2050",
            "Generates predicted banklines, centerlines, polygons, and uncertainty corridors for every listed horizon year.",
            "forecast_horizons='2026;2030;2040;2050'",
        ),
        "model_family": _make_doc(
            "Machine-learning or kinematic model architecture used for the final future projection (all core models are still benchmarked on the hindcast).",
            "Choice list: Gradient Boosting (HistGBR) | Kinematic Kalman Filter (KF) | Random Forest | Multi-Layer Perceptron (MLP) | Ridge Regression.",
            "Gradient Boosting (HistGBR)",
            "HistGBR captures nonlinear bend-curvature migration thresholds; Kalman Filter tracks smooth inertia; Ridge provides a conservative linear baseline.",
            "model_family='Gradient Boosting (HistGBR)'",
        ),
        "out_forecast_banklines": _make_doc(
            "Output polyline feature class containing forecasted Left and Right banklines for every horizon year.",
            "Output polyline feature class (.gdb or .gpkg).",
            "Required output",
            "Built from coupled Centerline +/- Width/2 predictions so Left and Right banks never cross or invert.",
            "out_forecast_banklines='River.gdb/Forecast_Banklines'",
        ),
        "out_forecast_centerlines": _make_doc(
            "Optional output polyline feature class for forecasted active channel centerlines.",
            "Output polyline feature class (.gdb or .gpkg).",
            "None (optional)",
            "Shows predicted shift of the main river axis separately from channel widening or narrowing.",
            "out_forecast_centerlines='River.gdb/Forecast_Centerlines'",
        ),
        "out_forecast_polygons": _make_doc(
            "Optional output polygon feature class enclosing the predicted active river channel footprint for each horizon year.",
            "Output polygon feature class (.gdb or .gpkg).",
            "None (optional)",
            "Useful for mapping future inundated/eroded land area and infrastructure exposure.",
            "out_forecast_polygons='River.gdb/Forecast_Polygons'",
        ),
        "out_hazard_corridor": _make_doc(
            "Optional output polygon feature class showing calibrated 68% and 95% forecast uncertainty envelopes and multi-tier erosion risk zones.",
            "Output polygon feature class (.gdb or .gpkg).",
            "None (optional)",
            "Provides statistically calibrated setback corridors for flood-plain planning and infrastructure protection.",
            "out_hazard_corridor='River.gdb/Forecast_Hazard_Corridor'",
        ),
        "out_metrics_table": _make_doc(
            "Optional output table saving hindcast accuracy metrics (Centerline RMSE, Width RMSE, Hausdorff95, R2) across all benchmarked models.",
            "Output table (.gdb table, .gpkg table, or .csv).",
            "None (optional)",
            "Documents out-of-sample model performance on the held-out historical epoch.",
            "out_metrics_table='River.gdb/Model_Benchmark_Metrics'",
        ),
        "out_figures_dir": _make_doc(
            "Optional output folder for 300 DPI diagnostic charts showing model benchmarks, error scaling, and feature importance.",
            "Output folder path.",
            "None (optional)",
            "Creates ready-to-use visual figures summarizing forecast accuracy and key physical drivers.",
            "out_figures_dir='outputs/figures/forecast'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks expert forecasting controls for causal predictor recomputation, width floor, uncertainty calibration, spatial CV folds, and sample weighting.",
            "Boolean (True / False).",
            "False",
            "Keep unchecked for validated defaults; check only when customizing modeling methodology.",
            "show_advanced_options=False",
        ),
        "strict_causal_features": _make_doc(
            "Recomputes morphometric predictors strictly using data up to t1 for every (t1 -> t2) training interval.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "True",
            "Prevents future information from leaking into historical hindcast benchmarks.",
            "strict_causal_features=True",
        ),
        "min_width_m": _make_doc(
            "Optional hard minimum forecasted channel width in meters. Leave blank or 0 to auto-scale safely from observed channel width.",
            "Number >= 0.0 meters or blank (enabled when Show Advanced Options is checked).",
            "Blank (auto-scaled via Minimum Width Ratio)",
            "Prevents unrealistic zero-width channel collapse without imposing an arbitrary fixed floor on narrow streams.",
            "min_width_m=None",
        ),
        "min_width_ratio": _make_doc(
            "Fraction of the 5th-percentile historical channel width used as the dynamic width floor when Minimum Forecast Channel Width Floor is blank or 0.",
            "Number in (0.0, 1.0) (enabled when Show Advanced Options is checked).",
            "0.10",
            "Keeps forecasted channels positive and proportional across both small creeks and wide rivers.",
            "min_width_ratio=0.10",
        ),
        "uncertainty_method": _make_doc(
            "Statistical method used to calibrate the 68% and 95% forecast uncertainty corridors.",
            "Choice list: Conformal Quantile (CQR) | EKF Hybrid | Kalman / Empirical (enabled when Show Advanced Options is checked).",
            "Conformal Quantile (CQR)",
            "Conformal Quantile (CQR) produces distribution-free calibrated intervals from spatial CV residuals; EKF Hybrid blends Kalman covariance with conformal scaling; Kalman / Empirical uses diffusive residual bands.",
            "uncertainty_method='Conformal Quantile (CQR)'",
        ),
        "spatial_cv_folds": _make_doc(
            "Number of contiguous along-reach blocks used in spatial cross-validation for CQR calibration and unbiased evaluation.",
            "Integer >= 2 (enabled when Show Advanced Options is checked).",
            "5",
            "Controls spatial validation granularity; use fewer folds (e.g., 3) on very short reaches with few transects.",
            "spatial_cv_folds=5",
        ),
        "spatial_buffer_transects": _make_doc(
            "Number of guard transects excluded on each side of a spatial CV block boundary so adjacent transects do not leak information across folds.",
            "Integer >= 0 (enabled when Show Advanced Options is checked).",
            "5",
            "Larger buffers enforce stricter spatial independence during cross-validation.",
            "spatial_buffer_transects=5",
        ),
        "include_extended_models": _make_doc(
            "Benchmarks additional candidate machine-learning models alongside the core comparative suite during hindcast validation.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "False",
            "Expands the model comparison table at modest extra compute time.",
            "include_extended_models=False",
        ),
        "sample_weight_mode": _make_doc(
            "Controls how multi-epoch training intervals (t1 -> t2) are weighted during model fitting.",
            "Choice list: inverse_dt_overlap | inverse_dt | uniform (enabled when Show Advanced Options is checked).",
            "inverse_dt_overlap",
            "inverse_dt_overlap down-weights overlapping intervals so repeated years are not double-counted; uniform weights every pair equally.",
            "sample_weight_mode='inverse_dt_overlap'",
        ),
        "use_log_width": _make_doc(
            "Models channel width changes in logarithmic space (log(w2 / w1)) instead of raw meters.",
            "Boolean (True / False, enabled when Show Advanced Options is checked).",
            "True",
            "Guarantees strictly positive forecasted widths and handles rivers with wide reach-to-reach width variation cleanly.",
            "use_log_width=True",
        ),
    },
    "RiverSummaryStatistics": {
        "in_transects": _make_doc(
            "Enriched transects feature class containing historical bank-change rates, morphometrics, fluvial regimes, and/or forecast fields.",
            "Polyline feature layer in a Projected Coordinate System.",
            "Required input",
            "Supplies all transect-level measurements aggregated into the 5 reach-level summary tables.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "out_tables_gdb": _make_doc(
            "Optional target File Geodatabase (.gdb) or GeoPackage (.gpkg) where the 5 summary tables are written. Defaults to the input layer's workspace.",
            "Workspace path (.gdb or .gpkg).",
            "Same workspace as Input Enriched Transects",
            "Controls where Summary_Stats_* native tables are stored inside your project.",
            "out_tables_gdb='River.gdb'",
        ),
        "out_csv_folder": _make_doc(
            "Optional folder where CSV spreadsheet versions of all 5 summary tables are exported.",
            "Output folder path.",
            "None (optional)",
            "Makes summary tables easy to open in Excel, pandas, R, or reporting tools.",
            "out_csv_folder='outputs/tables/summary_csv'",
        ),
        "out_figures_dir": _make_doc(
            "Optional folder where 8 high-resolution 300 DPI analytical charts are saved.",
            "Output folder path.",
            "None (optional)",
            "Generates visual summary plots of reach rates, bend curvature dynamics, and model performance.",
            "out_figures_dir='outputs/figures/summary'",
        ),
    },
}


def build_master_toolbox_xml(tool_count: int = 7) -> str:
    """Builds the master `RiverAnalysisTools.pyt.xml` metadata file."""
    root = ET.Element("metadata", {"xml:lang": "en"})

    esri = ET.SubElement(root, "Esri")
    ET.SubElement(esri, "CreaDate").text = "20261127"
    ET.SubElement(esri, "CreaTime").text = "18000000"
    ET.SubElement(esri, "ArcGISFormat").text = "1.0"
    ET.SubElement(esri, "SyncOnce").text = "TRUE"
    ET.SubElement(esri, "ArcGISProfile").text = "ItemDescription"
    ET.SubElement(esri, "ModDate").text = "20261206"
    ET.SubElement(esri, "ModTime").text = "143000"

    toolbox = ET.SubElement(root, "toolbox", {"name": "RiverAnalysisTools", "alias": "RiverAnalysisTools"})
    ET.SubElement(toolbox, "arcToolboxHelpPath").text = r"c:\program files\arcgis\pro\Resources\Help\gp"
    ET.SubElement(toolbox, "toolsets")

    data_id_info = ET.SubElement(root, "dataIdInfo")
    id_citation = ET.SubElement(data_id_info, "idCitation")
    ET.SubElement(id_citation, "resTitle").text = (
        "RiverAnalysisTools: 3-Part River Extraction, Morphometric Analysis & Migration Forecasting Toolbox"
    )
    ET.SubElement(data_id_info, "idPurp").text = (
        "Unified ArcGIS Pro 3.x+ toolbox, command-line interface, and zero-ArcPy `river_analysis` Python library "
        "organized into 3 Parts and 7 Tools: Part 1 extracts river polygons, banklines, and centerlines from free "
        "public Sentinel-2 & Landsat Cloud STAC imagery; Part 2 quantifies historical bank change, 29-field "
        "morphometrics, and 14 fluvial regimes; Part 3 forecasts future channel migration and compiles summary "
        "tables and 300 DPI charts."
    )
    ET.SubElement(data_id_info, "idAbs").text = (
        f"RiverAnalysisTools comprises {tool_count} interconnected geoprocessing tools organized into 3 Parts:\n"
        "Part 1 - River Bankline & Polygon Extraction:\n"
        "   - 1.1 Automated River Bankline, Polygon & Centerline Extractor (RiverBodyExtractor)\n"
        "Part 2 - Historical Change & Morphometric Analysis:\n"
        "   - 2.1 River Bank Change Analysis (RiverBankChangeAnalysis)\n"
        "   - 2.2 Custom Period Change Calculator (CustomPeriodChangeCalculator)\n"
        "   - 2.3 Bankline Morphometrics & Kinematics (BanklineMorphometricsCalculator)\n"
        "   - 2.4 Fluvial Regime & Channel Dynamics (ChannelDynamicsCalculator)\n"
        "Part 3 - Channel Migration Forecasting & Reporting:\n"
        "   - 3.1 River Channel Migration Forecaster (RiverMigrationForecaster)\n"
        "   - 3.2 Summary Statistics & Visual Insights (RiverSummaryStatistics)\n\n"
        "Author: Raihan Ahmad Khan (raihanahmadkhan@gmail.com)"
    )

    search_keys = ET.SubElement(data_id_info, "searchKeys")
    for tag in [
        "River Migration",
        "Geomorphology",
        "Bankline Extraction",
        "Cloud STAC",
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
    ET.SubElement(esri, "ModDate").text = "20261206"
    ET.SubElement(esri, "ModTime").text = "143000"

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
    """Generates synchronized metadata XMLs for the master toolbox and all 7 tools."""
    print("=" * 75)
    print("  UPDATING RIVER ANALYSIS TOOLS METADATA XML SPECIFICATIONS (7 TOOLS)")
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
