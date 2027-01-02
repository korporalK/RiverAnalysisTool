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
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLBOX_DIR = os.path.join(REPO_ROOT, "toolbox")
PYT_PATH = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.pyt")
DOCS_BASE_URL = "https://korporalk.github.io/RiverAnalysisTool"
GITHUB_ISSUES_BASE = "https://github.com/korporalK/RiverAnalysisTool/issues/new"
SUPPORT_DOCS_URL = f"{DOCS_BASE_URL}/support-and-issues.html"
TOOL_DOC_SLUGS: Dict[str, str] = {
    "RiverBodyExtractor": "1-1-river-body-extractor",
    "RiverBankChangeAnalysis": "2-1-river-bank-change-analysis",
    "CustomPeriodChangeCalculator": "2-2-custom-period-change-calculator",
    "BanklineMorphometricsCalculator": "2-3-bankline-morphometrics-calculator",
    "ChannelDynamicsCalculator": "2-4-channel-dynamics-calculator",
    "PlanformBudgetAnalyzer": "2-5-planform-budget-analyzer",
    "RiverMigrationForecaster": "3-1-river-migration-forecaster",
    "AnomalyPOIDetector": "3-2-anomaly-poi-detector",
    "RiverSummaryStatistics": "3-2-river-summary-statistics",
}


def _load_pyt_module(pyt_path: str = PYT_PATH) -> Any:
    """Loads `RiverAnalysisTools.pyt` cleanly with canonical GP parameter datatypes."""
    import types

    prev_arcpy = sys.modules.get("arcpy")
    shim_arcpy = types.ModuleType("arcpy")
    shim_arcpy.env = types.SimpleNamespace(overwriteOutput=True, workspace=None, scratchFolder=None)
    shim_arcpy.AddMessage = lambda m: None
    shim_arcpy.AddWarning = lambda m: None
    shim_arcpy.AddError = lambda m: None
    sys.modules["arcpy"] = shim_arcpy
    try:
        loader = importlib.machinery.SourceFileLoader("river_analysis_tools_pyt", pyt_path)
        spec = importlib.util.spec_from_loader("river_analysis_tools_pyt", loader)
        if spec is None:
            raise RuntimeError(f"Could not create module spec for {pyt_path}")
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        if prev_arcpy is None:
            sys.modules.pop("arcpy", None)
        else:
            sys.modules["arcpy"] = prev_arcpy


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
    options: Optional[Sequence[Tuple[str, str]]] = None,
    options_heading: str = "Options",
) -> Dict[str, str]:
    """Builds paired HTML `dialogReference` and plain-text `commandReference` blocks."""
    opts_html = ""
    opts_cmd = ""
    if options:
        items_html = "".join(
            f"<li><b>{html.escape(label)}:</b> {html.escape(desc)}</li>"
            for label, desc in options
        )
        opts_html = f"<p><b>{html.escape(options_heading)}:</b></p><ul>{items_html}</ul>"
        opts_cmd = (
            f" {options_heading}: "
            + " | ".join(f"{label}: {desc}" for label, desc in options)
            + "."
        )

    dialog_html = (
        "<div>"
        f"<p>{html.escape(meaning)}</p>"
        f"{opts_html}"
        f'<p class="param-meta-line"><b>Accepted:</b> {html.escape(valid_spec)} &middot; '
        f"<b>Default:</b> {html.escape(default_val)}</p>"
        f"<p><b>Effect:</b> {html.escape(effect)}</p>"
        f"<p><b>Example:</b> <code>{html.escape(example)}</code></p>"
        "</div>"
    )
    cmd_ref = (
        f"{meaning}"
        f"{opts_cmd} "
        f"Accepted: {valid_spec}. "
        f"Default: {default_val}. "
        f"Effect: {effect} "
        f"Example: {example}"
    )
    return {"dialogReference": dialog_html, "commandReference": cmd_ref}


# =============================================================================
# TOOL SUMMARIES & HUMAN-FIRST PARAMETER DOCUMENTATION (ALL 8 TOOLS)
# =============================================================================

TOOL_SUMMARIES: Dict[str, str] = {
    "RiverBodyExtractor": (
        "<div><p><b>1.1 Automated River Bankline, Polygon &amp; Centerline Extractor</b> extracts seasonal "
        "median-composite wetted River Polygons (small mid-channel bars/holes filled up to "
        "<code>max_island_area_m2</code>, large islands preserved; not hydraulic bankfull stage), "
        "outer non-crossing Left and Right Banklines, and medial Centerlines from a river guide line "
        "and satellite imagery.</p>"
        "<p><b>Cloud STAC (Default):</b> Streams free public Sentinel-2 (10 m) imagery from Element 84 Earth Search (AWS) "
        "and fills cloud gaps with free Landsat 8/9 (30 m) imagery from Microsoft Planetary Computer. "
        "No login or API key is required. Direct agency download (Copernicus CDSE + USGS M2M) and offline "
        "Local Imagery Folder modes are also supported.</p>"
        "<p><b>River Configuration (Optional):</b> Set dry-season dates (default <code>10-15</code> to "
        "<code>11-30</code>, cross-year wrap supported), excluded months (<code>exclude_months</code>, e.g., "
        "South Asian monsoon <code>6,7,8,9</code>, East African bimodal rains <code>3,4,5,10,11,12</code>, "
        "or Arctic ice <code>11,12,1,2,3,4</code>), cloud limits, Otsu water thresholds, "
        "exclusion polygons, and minimum bank clearance directly in the dialog—no YAML file needed—or "
        "load/export a reusable YAML file.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, <code>parallelProcessingFactor</code> (when CPU Cores is -1), and "
        "<code>outputCoordinateSystem</code>. Ignores <code>extent</code>, <code>mask</code>, "
        "<code>cellSize</code>, and <code>snapRaster</code> because search corridor extent and native sensor "
        "resolution (10 m / 30 m) are handled automatically.</p></div>"
    ),
    "RiverBankChangeAnalysis": (
        "<div><p><b>2A.1 River Bank Change Analysis</b> creates automatically sized, non-crossing transects "
        "across multi-year Left and Right banklines and calculates Net Bankline Movement (NBM, m), "
        "End Point Rate (EPR, m/yr), Linear Regression Rate (LRR, m/yr &amp; R2), Weighted Linear "
        "Regression (WLR, m/yr, R2 &amp; SE), and epoch bank-to-bank wetted widths (not hydraulic bankfull width).</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code>. Ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "CustomPeriodChangeCalculator": (
        "<div><p><b>2A.2 Custom Period Change Calculator</b> computes Net Bankline Movement (NBM, m) and "
        "End Point Rate (EPR, m/yr) for preset or custom time intervals (such as before vs. after a dam "
        "or flood year) without rebuilding the baseline or transects.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code> and <code>scratchGDB</code>. "
        "Adds new fields to the input transects layer in place; ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "BanklineMorphometricsCalculator": (
        "<div><p><b>2A.3 Bankline Morphometrics &amp; Kinematics</b> computes channel shape and movement "
        "metrics on each transect, including orthogonal bank-to-bank wetted width "
        "(<code>Normal_Wetted_Width_m</code>, including enclosed islands/bars; not hydraulic bankfull width "
        "or island-excluded effective flow width), centerline curvature, bend tightness ratio (Rc/W), "
        "migration speed, acceleration, upstream spatial lags, local sinuosity, bank asymmetry, and "
        "meander neck-cutoff distance.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code> (when writing a new "
        "output layer). Ignores <code>extent</code>, <code>mask</code>, and raster environments.</p></div>"
    ),
    "ChannelDynamicsCalculator": (
        "<div><p><b>2A.4 Fluvial Regime &amp; Channel Dynamics</b> classifies each transect and time period "
        "into fluvial process regimes and 5 bank stability hazard ratings using Physical LoD propagation "
        "and Reach_Planform_Hint gating, with honest labels (elevated cut-off potential, overbank "
        "channeling indicator, high-curvature active bend, and planform quasi-equilibrium). "
        "All-Pairwise format limits: Shapefiles support up to 250 fields and GeoPackages up to 1,950 fields.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code> and <code>scratchGDB</code>. "
        "Adds classification fields to the input transects layer in place; ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "PlanformBudgetAnalyzer": (
        "<div><p><b>2B.1 Planform Budget &amp; Braiding Analyzer</b> computes polygon-first planform budgets "
        "directly from multi-epoch wetted river channel polygons with true local areal and linear "
        "projection scale correction: envelope, wetted, and island areas, island-excluded effective width, "
        "braiding intensity, erosion/accretion/reworked area budgets, lateral mobility, turnover rate, "
        "and optional LoD sliver filtering.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code>. Ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "RiverMigrationForecaster": (
        "<div><p><b>3.1 River Channel Migration Forecaster</b> benchmarks baseline, ML, and Kalman models "
        "with blocked spatio-temporal and multi-step rolling-origin CV, and predicts future banklines, "
        "centerlines, wetted channel polygons, and indicative 68%/95% Prediction Interval (PI) migration "
        "corridors (screen-level; requires hydraulic/geotechnical and embankment review).</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, "
        "<code>overwriteOutput</code>, and <code>outputCoordinateSystem</code>. Ignores <code>extent</code>, "
        "<code>mask</code>, and raster environments.</p></div>"
    ),
    "AnomalyPOIDetector": (
        "<div><p><b>3.2 Anomaly, Hotspot &amp; QA Screening</b> checks multi-epoch transects, intersection "
        "points, planform budgets, and forecast diagnostics for QA flags, systemic interval shifts, "
        "trend and spatial-cluster hotspots, abrupt single-interval jumps, reach-scale change points, "
        "and prediction-interval exceedances.</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code> and <code>overwriteOutput</code>. "
        "Ignores <code>extent</code>, <code>mask</code>, and raster environments.</p></div>"
    ),
    "RiverSummaryStatistics": (
        "<div><p><b>3.3 Summary Statistics &amp; Visual Insights</b> compiles 5 reach-level summary tables "
        "(Historical Rates, Morphometrics, Channel Regimes, Forecasts, and Reach Overview) in a "
        "geodatabase or GeoPackage, with optional CSV exports and 8 diagnostic charts (300 DPI).</p>"
        "<p><b>ArcGIS Pro Environments:</b> Honors <code>workspace</code>, <code>scratchGDB</code>, and "
        "<code>overwriteOutput</code>. Ignores <code>extent</code>, <code>mask</code>, and raster "
        "environments.</p></div>"
    ),
}

PARAM_DOCS: Dict[str, Dict[str, Dict[str, str]]] = {
    "RiverBodyExtractor": {
        "in_guide_polyline": _make_doc(
            "Single polyline roughly tracing the river centerline from upstream to downstream. This is the only spatial input required for a quick run; it defines flow direction (Left vs. Right bank) and centers the satellite search corridor.",
            "Polyline layer in a projected metric CRS (such as UTM). Geographic CRS (lat/lon) is rejected. Leave blank only if you supply a River Config YAML that defines a guide line.",
            "None (required unless River Config YAML is provided)",
            "Controls which bank is labeled Left vs. Right (looking downstream), centers the search corridor, and filters out disconnected off-channel lakes and ponds.",
            "in_guide_polyline='River.gdb/Guide_Line_UTM'",
        ),
        "extraction_mode": _make_doc(
            "Selects where satellite imagery comes from for river water extraction.",
            "Choice list (3 modes). Controls whether Input Imagery Source or Download Cache Folder and API Credentials are enabled.",
            "Cloud STAC (Sentinel-2 & Landsat)",
            "Determines whether scenes are streamed anonymously from free cloud catalogs, downloaded directly from space-agency APIs, or read completely offline from local GeoTIFFs.",
            "extraction_mode='Cloud STAC (Sentinel-2 & Landsat)'",
            options=[
                (
                    "Cloud STAC (Sentinel-2 & Landsat)",
                    "Recommended default. Streams free public Sentinel-2 L2A Cloud-Optimized GeoTIFFs (10 m) from Element 84 Earth Search (AWS) and fills cloud gaps with free Landsat-8/9 Collection 2 Level-2 (30 m) from Microsoft Planetary Computer. Requires zero login or API key and downloads only pixels inside your river corridor. Pick this for almost all runs.",
                ),
                (
                    "Direct Download (Copernicus CDSE + USGS M2M)",
                    "Downloads satellite imagery directly from Copernicus Data Space Ecosystem (Sentinel-2) and/or USGS M2M (Landsat) into your cache folder. Requires free CDSE and/or USGS credentials in API Credentials (Optional). Pick this if your network blocks public STAC endpoints or you prefer direct agency archive downloads.",
                ),
                (
                    "Local Imagery Folder",
                    "Runs 100% offline using GeoTIFFs or cached masks already stored on disk in Input Imagery Source or Download Cache Folder. Supports 1-band binary water masks (1 = water, 0 = land), multi-band optical Sentinel-2/Landsat GeoTIFFs, or pre-generated *_masks.tif / *_nogee_polys.geojson caches from a prior run. Pick this for offline workflows, custom classified/UAV rasters, or re-running extraction without re-downloading.",
                ),
            ],
        ),
        "imagery_source": _make_doc(
            "Folder path for offline input imagery (Local Imagery Folder mode) or downloaded scene caching (Direct Download mode). Behavior depends on the selected Extraction Mode:",
            "Folder path containing .tif files (or single GeoTIFF/raster layer). Required in Local Imagery Folder mode; optional in Direct Download mode; automatically disabled in Cloud STAC mode.",
            "None (disabled in Cloud STAC; auto-creates <river_id>_<year>_tiles next to output in Direct Download)",
            "In Local Imagery Folder mode, every raw .tif in the folder is converted to a water mask on first run (and cached as *_masks.tif or *_nogee_polys.geojson for fast re-runs). In Direct Download mode, sets where downloaded agency scenes and masks are stored on disk.",
            "imagery_source='D:/Satellite_Archive/Ganga_2022'",
            options=[
                (
                    "Cloud STAC (Sentinel-2 & Landsat)",
                    "Disabled in the GUI—Cloud STAC automatically creates a per-year tile cache folder (<river_id>_<year>_tiles) next to your output file (in CLI/Python, tiles_dir can optionally override that cache path).",
                ),
                (
                    "Direct Download (Copernicus CDSE + USGS M2M)",
                    "Optional download target folder where Copernicus CDSE Sentinel-2 and USGS M2M Landsat scenes and generated masks are saved. Leave blank to auto-create <river_id>_<year>_tiles next to your output.",
                ),
                (
                    "Local Imagery Folder",
                    "Required folder containing one or more .tif files for the river corridor. Supported formats: (1) 1-band binary water mask GeoTIFFs where pixel value 1 = water and 0 = land; (2) multi-band optical Sentinel-2 or Landsat GeoTIFFs (Green + SWIR1 + optional Blue/NIR/SWIR2 bands), which are automatically thresholded with adaptive Otsu MNDWI/Ensemble; or (3) pre-generated *_masks.tif (*_s2_masks.tif, *_ls_masks.tif, *_nogee_masks.tif) or *_nogee_polys.geojson cache files from a prior run.",
                ),
            ],
            options_heading="Behavior by Extraction Mode & Supported Local Formats",
        ),
        "start_year": _make_doc(
            "First calendar year to extract river polygons, banklines, and centerlines (inclusive).",
            "Integer year from 1972 through next calendar year, less than or equal to End Year.",
            "2020",
            "Sets the earliest epoch in your output time series. Years before 2016 automatically query free 30 m Landsat 5/7/8/9 Collection 2 Level-2 imagery (with multi-date median Landsat-7 SLC-off scan-stripe healing) when Sensor Type is set to Auto.",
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
            "Optical satellite sensor used to classify active river water across the requested years.",
            "Choice list (3 options). Sentinel-2 L2A begins in mid-2015; selecting Sentinel-2 for End Year < 2015 triggers a validation error.",
            "Auto (Sentinel-2 >=2016, Landsat <2016)",
            "Controls spatial resolution (10 m vs. 30 m) and multi-decade sensor continuity across your time series.",
            "sensor_type='Auto (Sentinel-2 >=2016, Landsat <2016)'",
            options=[
                (
                    "Auto (Sentinel-2 >=2016, Landsat <2016)",
                    "Recommended default. Automatically uses 10 m Sentinel-2 L2A from 2016 onward (with optional Landsat cloud infill) and 30 m Landsat 5/7/8/9 Collection 2 Level-2 (with multi-date Landsat-7 SLC-off scan-stripe healing) for years before 2016.",
                ),
                (
                    "Sentinel-2 L2A (10m)",
                    "Forces 10 m Sentinel-2 L2A optical imagery for every requested year (requires years >= 2015). Pick this when you want the sharpest 10 m banklines on narrow or tightly meandering channels from 2016 onward.",
                ),
                (
                    "Landsat 8/9 C2 L2 (30m)",
                    "Forces primary 30 m Landsat Collection 2 Level-2 optical imagery (Landsat 5/7/8/9) without querying Sentinel-2. Pick this when you want uniform 30 m pixel resolution across pre-2016 and post-2016 epochs, or faster processing on very wide rivers.",
                ),
            ],
        ),
        "out_gdb": _make_doc(
            "Output File Geodatabase (.gdb) or GeoPackage (.gpkg) where extracted banklines, polygons, centerlines, and diagnostic layers are saved.",
            "Workspace path (.gdb, .gpkg, or folder). Leave blank to save into ArcGIS Pro's Current Workspace (or a default outputs/river_banklines.gpkg).",
            "Current ArcGIS Pro workspace (or outputs/river_banklines.gpkg)",
            "Determines the container where all extracted vector layers are written so they can be passed directly into Tool 2.1 (River Bank Change Analysis).",
            "out_gdb='C:/Projects/River.gdb'",
        ),
        "out_left_bank": _make_doc(
            "Output layer name for the extracted annual Left Bank polylines (left side of the river when looking downstream along the guide line).",
            "Valid feature class / layer name (letters, numbers, underscores; no spaces).",
            "Annual_Left_Banks",
            "Names the Left Bank output layer (with Year and Date attributes) passed as Input Left Bank in Tool 2.1.",
            "out_left_bank='Annual_Left_Banks'",
        ),
        "out_right_bank": _make_doc(
            "Output layer name for the extracted annual Right Bank polylines (right side of the river when looking downstream along the guide line).",
            "Valid feature class / layer name (letters, numbers, underscores; no spaces).",
            "Annual_Right_Banks",
            "Names the Right Bank output layer (with Year and Date attributes) passed as Input Right Bank in Tool 2.1.",
            "out_right_bank='Annual_Right_Banks'",
        ),
        "out_polygon": _make_doc(
            "Optional output layer name for the extracted annual seasonal median-composite wetted River Polygons (closed channel-belt water envelope).",
            "Valid feature class / layer name, or leave blank to skip writing river polygons.",
            "Annual_River_Polygons",
            "Saves the seasonal median-composite wetted river polygon per year (small bars/holes filled, large islands preserved; not hydraulic bankfull stage) for surface-area budgets, mapping, and bar/island tracking. Output Date records the median scene acquisition date (or effective season-window midpoint fallback).",
            "out_polygon='Annual_River_Polygons'",
        ),
        "out_centerline": _make_doc(
            "Optional output layer name for the extracted annual medial-axis Centerlines.",
            "Valid feature class / layer name, or leave blank to skip writing centerlines.",
            "Annual_Centerlines",
            "Saves the smoothed centerline positioned symmetrically between the extracted Left and Right banklines.",
            "out_centerline='Annual_Centerlines'",
        ),
        "save_monthly": _make_doc(
            "Writes intermediate step-by-step diagnostic layers (raw water polygons, corridor-filtered polygons, selectively hole-filled polygons Step3_HoleFilled_Channel_Polygons with small holes filled and large islands preserved, and pruned channel envelope) alongside the final banklines.",
            "Boolean (Checked = True, Unchecked = False).",
            "True (Checked)",
            "Keep checked to visually inspect how clouds, tributaries, or braids were handled at each cleaning stage; uncheck to save disk space and slightly reduce runtime.",
            "save_monthly=True",
        ),
        "river_config_yaml": _make_doc(
            "Optional YAML configuration file defining reusable river settings (per-reach corridor widths, seasonal window, excluded months, Otsu water-threshold rails, and exclusion masks). Not required for standard runs—you can also enter key overrides directly in the fields below.",
            "Existing .yaml or .yml file. Leave blank to auto-build a configuration from your guide polyline and the fields below.",
            "None (optional)",
            "Loads a saved multi-regime river profile. Any River Configuration field filled in below overrides the matching YAML value for this run.",
            "river_config_yaml='rivers/ganga/config.yaml'",
        ),
        "season_start": _make_doc(
            "Start date of the annual satellite search window in month-day (MM-DD) format—typically the start of the dry/low-flow season when riverbanks are clearest and clouds are fewest.",
            "String in MM-DD format (01-01 through 12-31). Leave blank to inherit from River Config YAML or use the built-in default (10-15).",
            "Blank (built-in default: '10-15')",
            "Shifts which calendar months are composited each year. Choosing a consistent low-flow dry-season window avoids monsoon clouds and temporary flood inundation. Pair with Exclude Months for full-year or bimodal climates.",
            "season_start='11-01'",
        ),
        "season_end": _make_doc(
            "End date of the annual satellite search window in month-day (MM-DD) format. Supports windows that wrap across New Year (e.g., 11-15 to 02-15).",
            "String in MM-DD format (01-01 through 12-31). Leave blank to inherit from River Config YAML or use the built-in default (11-30).",
            "Blank (built-in default: '11-30')",
            "Wider windows collect more cloud-free satellite passes; narrower windows keep water stage more uniform from year to year.",
            "season_end='12-31'",
        ),
        "exclude_months": _make_doc(
            "Optional comma-separated calendar months to exclude from satellite queries and compositing (useful for wet seasons, bimodal rains, or river-ice months anywhere globally). Examples: South Asian monsoon '6,7,8,9', East African bimodal rains '3,4,5,10,11,12', Arctic ice-bound months '11,12,1,2,3,4'.",
            "Comma-separated month numbers (1-12) or English month names (e.g., '6,7,8,9' or 'Jun,Jul,Aug,Sep'). Must leave at least one active month inside the season window.",
            "Blank (inherits from YAML or no months excluded)",
            "Splits the annual search window into clean sub-windows so excluded months never consume STAC/M2M query caps or contaminate the seasonal median composite.",
            "exclude_months='6,7,8,9'",
        ),
        "max_cloud_cover_pct": _make_doc(
            "Maximum scene-level cloud cover percentage allowed when querying satellite imagery.",
            "Number from 0.0 to 100.0 (%). Leave blank to inherit from River Config YAML or use the built-in default (60.0%).",
            "Blank (built-in default: 60.0%)",
            "Decreasing (e.g., 20%) restricts queries to very clear scenes; increasing (e.g., 70–80%) helps cloudy tropical basins find enough partially clear passes to composite.",
            "max_cloud_cover_pct=40.0",
        ),
        "otsu_rail_min": _make_doc(
            "Lower safety clamp on the automatic Otsu water-index threshold so dark wet sand, charred soil, or shadows are not misclassified as open water.",
            "Number from -1.0 to 1.0, strictly less than Adaptive Otsu Upper Rail. Leave blank to inherit from YAML or use built-in default (-0.08).",
            "Blank (built-in default: -0.08)",
            "Increasing toward 0.0 makes water detection stricter in shadowy or wet-sand reaches; decreasing captures shallower or more sediment-laden water.",
            "otsu_rail_min=-0.05",
        ),
        "otsu_rail_max": _make_doc(
            "Upper safety clamp on the automatic Otsu water-index threshold so bright dry sandbars or sediment plumes do not push the threshold too high and drop real river water.",
            "Number from -1.0 to 1.0, strictly greater than Adaptive Otsu Lower Rail. Leave blank to inherit from YAML or use built-in default (0.15).",
            "Blank (built-in default: 0.15)",
            "Decreasing keeps turbid water included when bright sandbars dominate the scene; increasing allows stricter thresholds on very clear water.",
            "otsu_rail_max=0.20",
        ),
        "exclusion_polygons": _make_doc(
            "Optional polygon layer masking out off-channel water bodies that should never be merged into the main river (such as parallel irrigation canals, aquaculture ponds, oxbow lakes, or reservoirs).",
            "Polygon feature layer (File Geodatabase feature class, GeoPackage, Shapefile, or GeoJSON). Leave blank if no mask is needed.",
            "None (optional)",
            "Erases masked polygons from raw water classifications and the search corridor before bankline extraction so adjacent water features never pull banklines outward.",
            "exclusion_polygons='River.gdb/Canal_Exclusions'",
        ),
        "min_channel_clearance_m": _make_doc(
            "Minimum allowed separation distance in meters between the extracted Left and Right banklines to prevent zero-width pinches at narrow constrictions or bridges.",
            "Number >= 0.0 meters. Leave blank to inherit from YAML or use built-in default (30.0 m).",
            "Blank (built-in default: 30.0 m)",
            "Ensures Left and Right banks stay cleanly separated with zero crossings; decrease for narrow streams (< 30 m wide) or increase for wide alluvial rivers.",
            "min_channel_clearance_m=20.0",
        ),
        "export_config_yaml": _make_doc(
            "Optional output path to save the resolved River Configuration (combining any loaded YAML plus your dialog overrides) as a reusable YAML file.",
            "Output file path ending in .yaml or .yml. Leave blank to skip exporting.",
            "None (optional)",
            "Writes a clean, shareable YAML profile you can reload in future ArcGIS Pro, CLI, or Python runs for exact reproducibility.",
            "export_config_yaml='C:/Projects/my_river_config.yaml'",
        ),
        "auto_calibrate_regimes": _make_doc(
            "Automatically discovers optimal river reach widths, braiding thresholds, bridging distances, and mountain gorge confinement directly from the observed water channel and optional DEM.",
            "Value list: 'auto', 'always', or 'off'.",
            "auto",
            "Adapts extraction settings dynamically to any river size or morphology without manual YAML tuning while keeping explicit user overrides intact.",
            "auto_calibrate_regimes='auto'",
            options=[
                ("auto", "Auto-discover optimal regimes when running from a guide polyline without a YAML config (keeps explicit YAML/overrides unchanged)."),
                ("always", "Auto-discover and refine geomorphic regimes from observed water & DEM even when a River Config YAML is loaded."),
                ("off", "Disable auto-discovery and use only explicit YAML or fixed corridor defaults."),
            ],
        ),
        "show_advanced_options": _make_doc(
            "Unlocks expert controls below for corridor geometry, metric CRS, spectral water indices, optional 3D DEM valley barriers, CPU parallelism, raster storage, and optional Planetary Computer keys.",
            "Boolean (Checked = True, Unchecked = False).",
            "False (Unchecked)",
            "Leave unchecked for standard runs where automatic defaults work well; check only when you need to fine-tune expert parameters.",
            "show_advanced_options=False",
        ),
        "enable_landsat_infill": _make_doc(
            "When extracting Sentinel-2 years (2016 onward), automatically fills remaining cloudy or missing corridor pixels using Landsat 8/9 Collection 2 Level-2 imagery.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked.",
            "True (Checked)",
            "Heals persistent cloud gaps without altering clear 10 m Sentinel-2 pixels. Uncheck only if you require strictly pure 10 m Sentinel-2 pixels everywhere.",
            "enable_landsat_infill=True",
        ),
        "buffer_km": _make_doc(
            "Half-width search distance (in kilometers on each side of the guide polyline) used to clip satellite imagery and bound water extraction.",
            "Number > 0.0 km (typical 5–25 km). Enabled when Show Advanced Options is checked.",
            "10.0 km",
            "Increase for very wide braided belts or large historical meander loops that wander far from the guide line; decrease for narrow valleys to speed up streaming and exclude floodplain lakes.",
            "buffer_km=12.0",
        ),
        "trim_km": _make_doc(
            "Distance (in kilometers) trimmed off both upstream and downstream ends of the extracted banklines to remove corridor-boundary end-cap artifacts.",
            "Number >= 0.0 km (typical 0.5–2.0 km). Enabled when Show Advanced Options is checked.",
            "1.0 km",
            "Increasing trims terminal hooks more aggressively at the cost of a slightly shorter reach; set to 0.0 to keep the entire guide span.",
            "trim_km=1.0",
        ),
        "metric_crs_mode": _make_doc(
            "Projected metric coordinate system strategy used internally for accurate corridor distance, width, and polygon-area calculations.",
            "Choice list (6 modes). Enabled when Show Advanced Options is checked.",
            "dynamic_utm",
            "Controls how the river corridor is projected into meters to eliminate Web Mercator latitude distortion.",
            "metric_crs_mode='dynamic_utm'",
            options=[
                (
                    "dynamic_utm",
                    "Recommended default. Automatically uses the standard central UTM zone EPSG when the river spans <= 6.5 degrees of longitude, or switches to a continuous corridor-centered Transverse Mercator (k=0.9998) for wider multi-zone continental rivers. Pick this for almost all rivers.",
                ),
                (
                    "central_utm",
                    "Always projects the entire corridor into the single UTM zone EPSG of the river's midpoint, even if it crosses UTM zone boundaries. Pick this when you need a standard EPSG UTM code for downstream GIS layers on moderate-length rivers.",
                ),
                (
                    "corridor_tmerc",
                    "Always builds a custom Transverse Mercator centered on the river's midpoint (k=0.9998). Pick this for long north-south or multi-zone corridors where you want uniform scale without UTM zone seams.",
                ),
                (
                    "corridor_omerc",
                    "Hotine Oblique Mercator rotated to align with the river's upstream-to-downstream azimuth. Pick this for very long diagonal rivers (e.g., NW-SE) to minimize linear scale distortion along the entire channel.",
                ),
                (
                    "corridor_albers",
                    "Corridor-centered Albers Equal-Area conic projection fitted to the river's latitude span. Pick this when exact water/island surface area preservation matters more than conformal local angles.",
                ),
                (
                    "epsg:3857",
                    "Legacy Web Mercator projection (emits a distortion warning because lengths inflate by sec(lat) and areas by sec^2(lat)). Pick only for backward compatibility with legacy Web Mercator tile caches; avoid for metric analysis.",
                ),
            ],
        ),
        "voronoi_step_m": _make_doc(
            "Vertex sampling spacing (in meters) used when constructing the medial-axis centerline skeleton. Leave blank to auto-scale cleanly from channel width.",
            "Number > 0.0 meters or blank. Enabled when Show Advanced Options is checked.",
            "Blank (auto-scaled to channel width)",
            "Decreasing resolves sharper bends on narrow streams at higher memory/CPU cost; leaving blank balances speed and centerline smoothness automatically.",
            "voronoi_step_m=None",
        ),
        "snap_search_dist_m": _make_doc(
            "Maximum search radius (in meters) used to snap bankline endpoints cleanly to the outer river polygon boundary. Leave blank to auto-scale.",
            "Number > 0.0 meters or blank. Enabled when Show Advanced Options is checked.",
            "Blank (auto-scaled)",
            "Increasing allows bank endpoints to bridge wider end-cap gaps; leaving blank scales automatically to channel width.",
            "snap_search_dist_m=None",
        ),
        "corridor_chunk_km": _make_doc(
            "Splits very long continental rivers (> 1,000 km) into overlapping chunks of this length and splices them seamlessly to keep RAM usage bounded. Leave blank to disable chunking.",
            "Number > 0.0 km or blank. Enabled when Show Advanced Options is checked.",
            "1000.0 km",
            "Decreasing (e.g., 300–500 km) lowers peak memory usage on machines with limited RAM; leaving blank processes the entire corridor in one pass.",
            "corridor_chunk_km=1000.0",
        ),
        "water_offset": _make_doc(
            "Manual shift added directly to the automatic Otsu water-index threshold for fine-tuning water sensitivity.",
            "Number typically in [-0.25, +0.25]. Enabled when Show Advanced Options is checked.",
            "0.0",
            "Positive values (e.g., +0.05) make water classification stricter to exclude wet sandbars or dark soil; negative values (e.g., -0.05) capture shallower or more turbid water.",
            "water_offset=0.0",
        ),
        "min_area_ha": _make_doc(
            "Smallest contiguous water polygon (in hectares) retained during initial raster-to-polygon vectorization.",
            "Number > 0.0 hectares (typical 1.0–5.0 ha). Enabled when Show Advanced Options is checked.",
            "2.0 ha",
            "Increasing removes small farm ponds and pixel speckles faster; decreasing retains narrow headwater channels and small side braids.",
            "min_area_ha=1.5",
        ),
        "water_index_method": _make_doc(
            "Spectral water index formula used to separate open river water from land, sandbars, and shadows.",
            "Choice list (5 methods). Enabled when Show Advanced Options is checked.",
            "Ensemble Consensus (MNDWI + AWEI + NDWI)",
            "Controls the trade-off between rejecting dark terrain/urban shadows and capturing bright, sediment-heavy turbid river water.",
            "water_index_method='Ensemble Consensus (MNDWI + AWEI + NDWI)'",
            options=[
                (
                    "Ensemble Consensus (MNDWI + AWEI + NDWI)",
                    "Recommended default. Combines adaptive-Otsu MNDWI with an AWEIsh shadow guard and NDWI check (overridden where MNDWI is strongly positive). Best overall balance—suppresses mountain/urban shadows while preserving turbid alluvial water.",
                ),
                (
                    "MNDWI (Green - SWIR1) / (Green + SWIR1)",
                    "Classic Modified Normalized Difference Water Index with adaptive Otsu thresholding. Fast and reliable on open alluvial floodplains without steep shadows; pick if Ensemble is slightly too strict on bright turbid water.",
                ),
                (
                    "AWEIsh (Shadow-Penetrating Multi-Band)",
                    "Automated Water Extraction Index (shadow-resistant variant) using Blue, Green, NIR, SWIR1, and SWIR2. Pick in deep mountain gorges, dense urban areas, or low-sun winter scenes where dark shadows mimic water.",
                ),
                (
                    "AWEInsh (Non-Shadow Multi-Band)",
                    "Automated Water Extraction Index (non-shadow variant) tuned for bright open landscapes without deep topographic shadows. Pick on flat arid or sandy floodplains with minimal shadow interference.",
                ),
                (
                    "NDWI (Green - NIR) / (Green + NIR)",
                    "Classic McFeeters Green-NIR water index. Pick only for legacy comparisons or 4-band imagery that lacks SWIR bands (more sensitive to built-up surfaces and turbid sediment than MNDWI/Ensemble).",
                ),
            ],
        ),
        "hls_harmonize": _make_doc(
            "Applies NASA Harmonized Landsat-Sentinel (HLS) bandpass adjustment when filling Sentinel-2 cloud gaps with Landsat pixels.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked.",
            "True (Checked)",
            "Prevents brightness jumps or seam lines where Landsat infill meets Sentinel-2 pixels; uncheck only for raw unharmonized diagnostics.",
            "hls_harmonize=True",
        ),
        "min_corridor_missing_pct": _make_doc(
            "Minimum percentage of missing or clouded pixels inside the active river corridor required before triggering Landsat cloud infill.",
            "Number from 0.0 to 100.0 %. Enabled when Show Advanced Options is checked.",
            "0.5%",
            "Decreasing (e.g., 0.1%) infills even tiny cloud patches over the river; increasing (e.g., 5.0%) skips Landsat queries when Sentinel-2 coverage is already nearly complete.",
            "min_corridor_missing_pct=0.5",
        ),
        "kernel_radius": _make_doc(
            "Morphological closing radius in pixels used to bridge tiny 1–2 pixel water breaks (such as narrow bridges or speckle gaps). Leave blank to auto-scale by satellite resolution.",
            "Integer >= 1 pixel or blank. Enabled when Show Advanced Options is checked.",
            "Blank (auto-scaled: 1 px for 30 m Landsat, 2 px for 10 m Sentinel-2)",
            "Increasing smooths jagged water edges and closes wider bar gaps, but can over-widen very narrow streams.",
            "kernel_radius=None",
        ),
        "use_dem_barrier": _make_doc(
            "Enables an optional 3D elevation barrier that stops channel closing from crossing steep valley walls, canyon rims, or high river terraces.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked; unlocks DEM Path, Barrier Relief Threshold, and DEM Valley Relief Mode.",
            "False (Unchecked — recommended for flat alluvial floodplains; check for mountain gorges)",
            "Confines the extracted channel inside incised valley walls; leave unchecked on unconfined floodplains to avoid unnecessary DEM streaming.",
            "use_dem_barrier=False",
        ),
        "dem_path": _make_doc(
            "Optional local Digital Elevation Model (GeoTIFF or VRT) used when 3D DEM Barrier is enabled. Leave blank to stream free 30 m Copernicus GLO-30 elevation tiles automatically.",
            "Raster file or layer (.tif, .vrt). Enabled when Show Advanced Options and 3D DEM Barrier are checked.",
            "Blank (auto-streams free Copernicus GLO-30 30 m DEM)",
            "Supplies higher-resolution local terrain data (such as LiDAR or national DEMs) when available for steep gorge confinement.",
            "dem_path='data/dem/valley_dem.tif'",
        ),
        "barrier_relief_m": _make_doc(
            "Height above the local riverbed (in meters) treated as an impenetrable valley wall when the 3D DEM barrier is active.",
            "Number > 0.0 meters (typical 15–50 m). Enabled when Show Advanced Options and 3D DEM Barrier are checked.",
            "30.0 m",
            "Decreasing confines the channel tightly to low terraces; increasing blocks only tall canyon walls.",
            "barrier_relief_m=30.0",
        ),
        "relief_mode": _make_doc(
            "Method used to measure valley-wall height above the riverbed when the 3D DEM barrier is active.",
            "Choice list (2 modes). Enabled when Show Advanced Options and 3D DEM Barrier are checked.",
            "hand",
            "Controls whether valley-wall elevation is measured hydrologically along drainage paths or geometrically from the nearest centerline point.",
            "relief_mode='hand'",
            options=[
                (
                    "hand",
                    "Recommended default. Computes Height Above Nearest Drainage (HAND) along hydrological flow paths so terraces and incised gorges are measured accurately relative to the local riverbed. Pick for mountain gorges and terraced valleys.",
                ),
                (
                    "euclidean",
                    "Compares each pixel's elevation directly to the nearest centerline point elevation without hydrological flow routing. Faster and simpler; pick for quick tests or gentle valleys where flow-path routing is unnecessary.",
                ),
            ],
        ),
        "parallel_cores": _make_doc(
            "Hardware-aware worker cap for multi-year, corridor chunk, and tile/raster extraction pools. Set to -1 to auto-size all pools from live CPU cores and RAM (honors ArcGIS Pro's parallelProcessingFactor environment when set).",
            "Integer: -1 (hardware-aware auto) or >= 1. Enabled when Show Advanced Options is checked.",
            "-1 (hardware-aware auto)",
            "Auto-sizing (-1) saturates available CPU cores across parallel years and corridor chunks while capping remote STAC downloads safely; lowering (e.g., 2 or 4) reduces RAM usage on memory-constrained machines.",
            "parallel_cores=4",
        ),
        "raster_storage_mode": _make_doc(
            "Controls how much temporary raster data is kept on disk for each processed tile.",
            "Choice list (3 modes). Enabled when Show Advanced Options is checked.",
            "full",
            "Balances disk-space usage against keeping diagnostic spectral rasters for inspection or re-runs.",
            "raster_storage_mode='compact'",
            options=[
                (
                    "full",
                    "Default. Saves full 10-band diagnostic GeoTIFF stacks (MNDWI, NDVI, BSI, water, veg, bare, built, dw_bare, dw_label, n_obs) per tile. Largest disk footprint, but lets you inspect spectral indices in ArcGIS Pro and reuse cached tiles without re-streaming.",
                ),
                (
                    "compact",
                    "Saves lightweight 2-band GeoTIFFs (water + n_obs, typically 1–4 MB/tile). Pick for multi-year or long-river projects where you want fast local re-runs and low disk usage without raw spectral bands.",
                ),
                (
                    "stream_cleanup",
                    "Vectorizes each tile immediately to *_nogee_polys.geojson and deletes temporary GeoTIFFs on the fly. Minimal disk usage; pick for continental-scale runs or drives with limited free space when you only need vector outputs.",
                ),
            ],
        ),
        "early_stop_coverage_pct": _make_doc(
            "Stops streaming additional Cloud STAC scenes once the river corridor reaches this percentage of cloud-free coverage (after at least 2 clear scenes).",
            "Number in (0.0, 100.0] %. Enabled when Show Advanced Options is checked.",
            "99.0%",
            "Lower values (e.g., 95%) finish faster by stopping sooner; 100.0% streams all matching scenes in the seasonal window.",
            "early_stop_coverage_pct=99.0",
        ),
        "credentials_json_file": _make_doc(
            "Optional JSON file containing satellite API credentials (only required for Direct Download mode, or for an optional Planetary Computer key in Cloud STAC mode).",
            "Existing .json file (structured like scripts/api_credentials.json.example). Leave blank for standard anonymous Cloud STAC runs.",
            "None (not needed for Cloud STAC)",
            "Loads credentials without typing secrets into the dialog. Any explicit credential field filled in below overrides the corresponding entry in this JSON file.",
            "credentials_json_file='C:/secure/api_credentials.json'",
        ),
        "cdse_client_id": _make_doc(
            "Copernicus Data Space Ecosystem (CDSE) OAuth2 Client ID for Direct Download mode (Sentinel-2).",
            "String (or set CDSE_CLIENT_ID environment variable). Enabled only in Direct Download mode; not needed for Cloud STAC.",
            "None",
            "Authenticates Sentinel-2 downloads when Direct Download mode is selected.",
            "cdse_client_id='sh-xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'",
        ),
        "cdse_client_secret": _make_doc(
            "Copernicus CDSE OAuth2 Client Secret (masked in the UI and automatically redacted from Geoprocessing History and logs).",
            "Hidden string (or set CDSE_CLIENT_SECRET environment variable). Enabled only in Direct Download mode; not needed for Cloud STAC.",
            "None",
            "Paired with CDSE Client ID for OAuth2 authentication in Direct Download mode.",
            "cdse_client_secret='***REDACTED***'",
        ),
        "cdse_username": _make_doc(
            "Copernicus CDSE account email/username (alternative login when not using an OAuth Client ID/Secret).",
            "String (or set CDSE_USERNAME environment variable). Enabled only in Direct Download mode; not needed for Cloud STAC.",
            "None",
            "Used with CDSE Password to obtain download tokens in Direct Download mode.",
            "cdse_username='user@example.org'",
        ),
        "cdse_password": _make_doc(
            "Copernicus CDSE account password (masked in the UI and automatically redacted from Geoprocessing History and logs).",
            "Hidden string (or set CDSE_PASSWORD environment variable). Enabled only in Direct Download mode; not needed for Cloud STAC.",
            "None",
            "Paired with CDSE Username when OAuth client credentials are not supplied.",
            "cdse_password='***REDACTED***'",
        ),
        "usgs_username": _make_doc(
            "USGS EROS Registration System (ERS) username for Direct Download mode (Landsat).",
            "String (or set USGS_USERNAME environment variable). Enabled only in Direct Download mode; not needed for Cloud STAC.",
            "None",
            "Required in Direct Download mode when downloading Landsat scenes (< 2016 or infill).",
            "usgs_username='my_usgs_user'",
        ),
        "usgs_app_token": _make_doc(
            "USGS M2M Application Token (masked in the UI and automatically redacted from Geoprocessing History and logs).",
            "Hidden string (or set USGS_APP_TOKEN environment variable). Enabled only in Direct Download mode; not needed for Cloud STAC.",
            "None",
            "Authenticates USGS M2M sessions for Landsat Collection 2 Level-2 downloads in Direct Download mode.",
            "usgs_app_token='***REDACTED***'",
        ),
        "pc_subscription_key": _make_doc(
            "Optional Microsoft Planetary Computer subscription key for higher STAC rate limits during very large Cloud STAC runs.",
            "Hidden string (optional; Cloud STAC works anonymously with zero key). Enabled when Show Advanced Options is checked in Cloud STAC mode.",
            "None (optional)",
            "Raises request rate limits on continental-scale runs; leave blank for normal use.",
            "pc_subscription_key='***REDACTED***'",
        ),
    },
    "RiverBankChangeAnalysis": {
        "in_left_bank": _make_doc(
            "Multi-year Left Bank polyline layer (from Tool 1.1 or manual digitization) with one feature per survey year or date.",
            "Polyline feature layer in a Projected Coordinate System (metric units) with a date/year attribute field (and optional Uncy positional-uncertainty field in meters).",
            "Required input",
            "Defines the left channel boundary at each survey epoch for Net Bankline Movement (NBM), End Point Rate (EPR), Linear Regression Rate (LRR), Weighted Linear Regression (WLR), and annual channel width calculations.",
            "in_left_bank='River.gdb/Annual_Left_Banks'",
        ),
        "in_right_bank": _make_doc(
            "Multi-year Right Bank polyline layer (from Tool 1.1 or manual digitization) matching the dates in Input Left Bank.",
            "Polyline feature layer in a Projected Coordinate System (metric units) with a date/year attribute field (and optional Uncy field in meters).",
            "Required input",
            "Defines the right channel boundary and guides automatic placement of the outer reference baseline.",
            "in_right_bank='River.gdb/Annual_Right_Banks'",
        ),
        "date_field": _make_doc(
            "Attribute field containing the survey year (e.g., 2020) or date string (e.g., 2020-11-15 or 11/15/2020).",
            "Field name from the input bank layers (auto-populated dropdown).",
            "Auto-detected (prefers Date or Year)",
            "Orders banklines chronologically and sets the time intervals (in years) used to calculate annual erosion and accretion rates (m/yr).",
            "date_field='Year'",
        ),
        "transect_spacing": _make_doc(
            "Along-baseline spacing between consecutive orthogonal measurement transects.",
            "Linear unit > 0 (e.g., '50 Meters', '100 Meters', '250 Meters').",
            "100 Meters",
            "Decreasing (e.g., 50 m) resolves sharp bend erosion hotspots at higher detail; increasing (e.g., 250–500 m) reduces feature count and speeds up processing on long rivers.",
            "transect_spacing='100 Meters'",
        ),
        "out_baseline": _make_doc(
            "Output polyline feature class for the automatically generated outer reference baseline.",
            "Output polyline feature class (.gdb or .gpkg). Leave default name to save in the current workspace.",
            "baseline",
            "Required downstream by Tools 2.2, 2.3, and 3.1 to order transects upstream-to-downstream and measure signed bank distances.",
            "out_baseline='River.gdb/baseline'",
        ),
        "out_transects": _make_doc(
            "Primary output polyline feature class containing strictly non-crossing transects populated with NBM, EPR, LRR, WLR, Level of Detection (LoD), and annual Width fields.",
            "Output polyline feature class (.gdb or .gpkg).",
            "river_change_statistics",
            "Core analytical layer consumed by Tools 2.2, 2.3, 2.4, 3.1, and 3.2.",
            "out_transects='River.gdb/river_change_statistics'",
        ),
        "out_intersects": _make_doc(
            "Output point feature class recording every transect-bankline intersection with Bank_Side (L/R), TransectID, and date attributes.",
            "Output point feature class (.gdb or .gpkg). Leave default name to save in the current workspace.",
            "intersects",
            "Required downstream by Tools 2.2, 2.3, and 3.1 to reconstruct historical bank positions at every epoch.",
            "out_intersects='River.gdb/intersects'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks channel-width multipliers for baseline offset and smoothing, transect length, default uncertainty, auto-orientation, and multi-hit crossing rules.",
            "Boolean (Checked = True, Unchecked = False).",
            "False (Unchecked)",
            "Leave unchecked to use width-scaled defaults that adapt automatically from narrow creeks to wide braided rivers.",
            "show_advanced_options=False",
        ),
        "offset_w_mult": _make_doc(
            "Distance to offset the reference baseline outside the outermost historical banklines, expressed as a multiple of mean channel width (W).",
            "Number > 0.0 (dimensionless multiple of W). Enabled when Show Advanced Options is checked.",
            "1.35",
            "Increase if extreme meander bends cross the reference baseline; decrease to keep the baseline tighter to the channel belt.",
            "offset_w_mult=1.35",
        ),
        "baseline_smooth_w_mult": _make_doc(
            "Smoothing tolerance applied to the reference baseline, expressed as a multiple of mean channel width (W).",
            "Number > 0.0 (dimensionless multiple of W). Enabled when Show Advanced Options is checked.",
            "4.0",
            "Increasing creates a smoother valley-following baseline that prevents transect crowding on tight bends; decreasing tracks local channel bends more closely.",
            "baseline_smooth_w_mult=4.0",
        ),
        "length_w_p95_mult": _make_doc(
            "Multiplier applied to the 95th-percentile historical migration corridor width when sizing orthogonal transect length.",
            "Number > 0.0 (dimensionless multiplier). Enabled when Show Advanced Options is checked.",
            "1.45",
            "Increase if transects fall short of wide historical avulsions or cutoff loops; decrease to keep transects compact.",
            "length_w_p95_mult=1.45",
        ),
        "transect_smooth_w_mult": _make_doc(
            "Orientation smoothing window (multiples of mean channel width W) used to align transects smoothly along the valley axis with zero crossings.",
            "Number > 0.0 (dimensionless multiple of W). Enabled when Show Advanced Options is checked.",
            "15.0",
            "Increasing produces more parallel transects around sharp bends; decreasing follows local bend normals more closely.",
            "transect_smooth_w_mult=15.0",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty in meters used for Weighted Linear Regression (WLR) weights and Level of Detection (LoD) significance checks when input banklines lack an Uncy field.",
            "Number >= 0.0 meters. Enabled when Show Advanced Options is checked.",
            "10.0 m (typical 10 m Sentinel-2 pixel scale)",
            "Increasing raises the minimum bank shift required to be flagged as statistically significant above mapping noise; set to 30.0 m for pure Landsat studies if no Uncy field is present.",
            "default_uncy_m=10.0",
        ),
        "auto_orient_banks": _make_doc(
            "Automatically checks and aligns all Left and Right bankline epochs to run consistently from upstream to downstream.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked.",
            "True (Checked)",
            "Prevents accidental erosion/accretion sign flips when combining banklines digitized in mixed directions; uncheck only if your input lines are already strictly pre-oriented.",
            "auto_orient_banks=True",
        ),
        "multi_hit_policy": _make_doc(
            "Tie-breaking rule used to select a single bank intersection when a transect crosses a tightly looped bend more than once in the same year.",
            "Choice list (2 policies). Enabled when Show Advanced Options is checked.",
            "continuity",
            "Controls how bank positions are resolved on convoluted hairpin bends where a transect intersects the same bankline twice.",
            "multi_hit_policy='continuity'",
            options=[
                (
                    "continuity",
                    "Recommended default. Uses unambiguous single-hit neighboring transects as anchors and interpolates the smooth bank trajectory across multi-hit transects (falling back to outer_envelope if no single-hit anchors exist). Pick this for meandering or hairpin-bend rivers to keep rates smooth and physically continuous.",
                ),
                (
                    "outer_envelope",
                    "Deterministically picks the outermost channel edge (maximum distance for Left bank, minimum distance for Right bank) whenever multiple intersections occur. Pick this if you strictly want the outer meander envelope regardless of neighboring transect continuity.",
                ),
            ],
        ),
    },
    "CustomPeriodChangeCalculator": {
        "in_transects": _make_doc(
            "Transects feature class created by Tool 2.1 (River Bank Change Analysis).",
            "Polyline feature layer in a Projected Coordinate System containing TransectID.",
            "Required input",
            "New sub-period NBM and EPR fields are appended directly to this layer in place without regenerating transect geometries.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Intersection points feature class created by Tool 2.1.",
            "Point or Multipoint feature layer with TransectID, Bank_Side, and date attributes.",
            "Required input",
            "Provides exact historical bank positions along each transect for every survey date.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline feature class created by Tool 2.1.",
            "Polyline feature layer.",
            "Required input",
            "Serves as the zero-distance reference line for measuring signed bank movement between Start and End dates.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the intersection points layer.",
            "Field name (auto-populated dropdown from Input Intersection Points).",
            "Auto-detected from intersects (prefers Date or Year)",
            "Determines which historical dates populate the Period Combinations table below.",
            "date_field='Year'",
        ),
        "period_mode": _make_doc(
            "Preset rule for choosing which Start Date -> End Date epoch pairs to compute NBM (m) and EPR (m/yr) across.",
            "Choice list (4 modes). Non-custom modes automatically populate and lock the Period Combinations table below.",
            "Custom Selection (Specify in Table Below)",
            "Controls how many sub-period NBM/EPR field sets are added to your transects layer.",
            "period_mode='All Consecutive Periods (Step-by-Step)'",
            options=[
                (
                    "Custom Selection (Specify in Table Below)",
                    "Default. Evaluates only the exact Start Date -> End Date pairs you enter in the table below (e.g., pre-dam vs. post-dam or specific flood intervals). Pick this to focus on specific historical milestones without cluttering the attribute table.",
                ),
                (
                    "All Consecutive Periods (Step-by-Step)",
                    "Automatically pairs each epoch with the immediately following epoch (e.g., 2000->2005, 2005->2010, 2010->2015). Pick this to track flood-by-flood or step-by-step migration pulses.",
                ),
                (
                    "All Historical Periods to Most Recent",
                    "Pairs every earlier epoch with the single most recent epoch (e.g., 2000->2024, 2010->2024, 2020->2024). Pick this to compare cumulative net change from multiple historical baselines up to the present.",
                ),
                (
                    "All Possible Pairwise Combinations",
                    "Computes every chronological Start < End pair across all available dates. Pick this for exhaustive multi-scale analysis (note: creates N*(N-1)/2 period sets, which can add many columns when N is large).",
                ),
            ],
        ),
        "period_combinations": _make_doc(
            "Two-column table of Start Date -> End Date pairs to evaluate (Start must be strictly earlier than End). Editable when Period Combination Mode is Custom Selection; auto-filled and locked for preset modes.",
            "Value table with columns [Start Date / Year, End Date / Year].",
            "Auto-populated from available dates",
            "Appends NBM_<t1>_<t2>_L_m, NBM_<t1>_<t2>_R_m, EPR_<t1>_<t2>_L_m_yr, and EPR_<t1>_<t2>_R_m_yr fields for each listed pair.",
            "period_combinations=[['2000', '2012'], ['2012', '2024']]",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks multi-hit disambiguation policy and default positional uncertainty overrides.",
            "Boolean (Checked = True, Unchecked = False).",
            "False (Unchecked)",
            "Leave unchecked to match Tool 2.1 defaults; check only if you want to override multi-hit tie-breaking or fallback uncertainty.",
            "show_advanced_options=False",
        ),
        "multi_hit_policy": _make_doc(
            "Tie-breaking rule for selecting one intersection when a transect crosses a tightly looped bankline more than once in the same year.",
            "Choice list (2 policies). Enabled when Show Advanced Options is checked.",
            "continuity",
            "Keeps sub-period NBM and EPR measurements consistent around sharp hairpin meanders.",
            "multi_hit_policy='continuity'",
            options=[
                (
                    "continuity",
                    "Recommended default. Interpolates smooth bank trajectories from neighboring single-hit transects (falling back to outer_envelope if no anchors exist). Pick this to match Tool 2.1's smooth continuity tracking.",
                ),
                (
                    "outer_envelope",
                    "Always selects the outermost channel edge (max distance for Left bank, min distance for Right bank). Pick this if you strictly want outer meander bounds.",
                ),
            ],
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty in meters used for sub-period Level of Detection (LoD) significance checks when points lack an Uncy field.",
            "Number >= 0.0 meters. Enabled when Show Advanced Options is checked.",
            "10.0 m",
            "Increasing raises the minimum sub-period shift required to distinguish real bank migration from mapping noise.",
            "default_uncy_m=10.0",
        ),
    },
    "BanklineMorphometricsCalculator": {
        "in_transects": _make_doc(
            "Transects feature class created by Tool 2.1 (or enriched by Tool 2.2).",
            "Polyline feature layer in a Projected Coordinate System containing TransectID.",
            "Required input",
            "Supplies transect geometry along which historical centerline and channel-width time series are reconstructed.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Multi-epoch bankline intersection points feature class created by Tool 2.1.",
            "Point or Multipoint feature layer with TransectID, Bank_Side, and date attributes.",
            "Required input",
            "Supplies multi-year Left and Right bank positions used to compute curvature, Rc/W bend tightness, migration velocity, acceleration, and neck-cutoff proximity.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline feature class created by Tool 2.1.",
            "Polyline feature layer.",
            "Required input",
            "Orders transects strictly upstream-to-downstream so upstream spatial lags and along-channel curvature gradients are oriented accurately.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the intersection points layer.",
            "Field name (auto-populated dropdown).",
            "Date",
            "Orders historical epochs chronologically to compute migration velocity, acceleration, and temporal volatility.",
            "date_field='Year'",
        ),
        "out_transects": _make_doc(
            "Optional output feature class for the morphometrically enriched transects. Leave blank to append all 29 morphometric fields directly to the input transects layer in place.",
            "Output polyline feature class (.gdb or .gpkg), or leave blank for in-place update.",
            "Blank (updates Input Transects in place)",
            "Specify a new path to preserve an unmodified copy of the original transects; leave blank to enrich the existing layer directly.",
            "out_transects='River.gdb/river_transects_morphometrics'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks channel-width-normalized (x W) smoothing/rolling-window controls, multi-hit policy, and default positional uncertainty.",
            "Boolean (Checked = True, Unchecked = False).",
            "False (Unchecked)",
            "Leave unchecked for scale-invariant defaults that automatically adapt across narrow streams and wide alluvial rivers.",
            "show_advanced_options=False",
        ),
        "curvature_smooth_window_w": _make_doc(
            "Gaussian smoothing window applied to the reconstructed centerline before calculating bend curvature and radius of curvature (Rc), expressed in multiples of mean channel width (W).",
            "Number > 0.0 (multiples of W). Enabled when Show Advanced Options is checked.",
            "1.0",
            "Increasing suppresses pixel-level digitization jitter; decreasing preserves sharp, tight local bend apexes.",
            "curvature_smooth_window_w=1.0",
        ),
        "sinuosity_window_w": _make_doc(
            "Rolling reach length window (in multiples of mean channel width W) used to compute local reach sinuosity.",
            "Number > 0.0 (multiples of W). Enabled when Show Advanced Options is checked.",
            "10.0",
            "Decreasing measures single-bend sinuosity; increasing measures broader multi-bend reach sinuosity.",
            "sinuosity_window_w=10.0",
        ),
        "spatial_var_window_w": _make_doc(
            "Rolling along-channel half-window (in multiples of mean channel width W) for computing spatial variability and upstream lag descriptors.",
            "Number > 0.0 (multiples of W). Enabled when Show Advanced Options is checked.",
            "5.0",
            "Controls how far upstream and downstream neighboring transects influence local variability and lag statistics.",
            "spatial_var_window_w=5.0",
        ),
        "neck_min_arc_w": _make_doc(
            "Minimum along-channel arc distance (in multiples of mean channel width W) required before two nearby channel bends are evaluated as a potential meander neck cutoff.",
            "Number > 0.0 (multiples of W). Enabled when Show Advanced Options is checked.",
            "4.0",
            "Increasing prevents gentle bends from triggering false neck-cutoff proximity alerts; decreasing detects tighter small-loop cutoffs.",
            "neck_min_arc_w=4.0",
        ),
        "multi_hit_policy": _make_doc(
            "Tie-breaking rule used when a transect crosses a convoluted bend more than once in the same epoch.",
            "Choice list (2 policies). Enabled when Show Advanced Options is checked.",
            "continuity",
            "Controls how centerline and width trajectories are reconstructed around tight hairpin bends.",
            "multi_hit_policy='continuity'",
            options=[
                (
                    "continuity",
                    "Recommended default. Interpolates smooth bank trajectories from neighboring single-hit transects (falling back to outer_envelope if no anchors exist). Pick this for smooth curvature and velocity derivatives.",
                ),
                (
                    "outer_envelope",
                    "Always selects the outermost channel edge (max distance for Left bank, min distance for Right bank). Pick this only if you strictly want outer meander bounds.",
                ),
            ],
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty in meters when intersection points do not carry an Uncy field.",
            "Number >= 0.0 meters. Enabled when Show Advanced Options is checked.",
            "10.0 m",
            "Sets baseline positional uncertainty used in morphodynamic signal-to-noise calculations.",
            "default_uncy_m=10.0",
        ),
    },
    "ChannelDynamicsCalculator": {
        "in_transects": _make_doc(
            "Transects feature class containing NBM_<t1>_<t2>_L_m and NBM_<t1>_<t2>_R_m fields from Tool 2.1/2.2 (and optionally Tool 2.3 morphometrics for bend-attack and neck-cutoff flags).",
            "Polyline feature layer.",
            "Required input",
            "Appends Width_Change, Migration, Dominant_Activity, Fluvial_Regime (14 classes), Stability_Hazard (5 tiers), and Planform_Mech fields in place.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "period_mode": _make_doc(
            "Selects which historical NBM period columns already present in the transects layer are classified into fluvial regimes and bank stability hazard tiers.",
            "Choice list (5 modes). The Period Combinations table below is enabled only when Custom Selection is chosen.",
            "All Available NBM Periods (from layer)",
            "Controls how many epoch intervals receive regime, mechanism, and 5-tier stability hazard classifications.",
            "period_mode='All Available NBM Periods (from layer)'",
            options=[
                (
                    "All Available NBM Periods (from layer)",
                    "Recommended default. Automatically detects and classifies every NBM_<t1>_<t2>_L_m / R_m period column found in the input transects layer. Pick this for standard runs right after Tools 2.1 or 2.2.",
                ),
                (
                    "All Consecutive Periods (Step-by-Step)",
                    "Classifies only consecutive epoch-to-epoch NBM periods present in the layer. Pick this to focus regime and hazard mapping on step-by-step temporal evolution.",
                ),
                (
                    "All Historical Periods to Most Recent",
                    "Classifies only NBM periods ending at the most recent available year. Pick this to compare cumulative regime shifts from earlier baselines to today.",
                ),
                (
                    "All Possible Pairwise Combinations",
                    "Classifies every chronological NBM period pair present in the layer. Pick this if you computed all pairwise NBM periods in Tool 2.2 and want full regime coverage.",
                ),
                (
                    "Custom Selection (Specify in Table Below)",
                    "Classifies only the specific Start -> End period pairs you specify in the Period Combinations table below. Pick this to limit new classification fields to a few target intervals.",
                ),
            ],
        ),
        "period_combinations": _make_doc(
            "Explicit Start Date -> End Date pairs to classify when Period Combination Mode is set to Custom Selection (must match NBM period columns present in the layer).",
            "Two-column table [Start Date / Year, End Date / Year]. Enabled only in Custom Selection mode.",
            "Auto-detected from existing NBM fields",
            "Restricts regime and hazard classification strictly to the listed period pairs.",
            "period_combinations=[['2000', '2024']]",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks optional intersection-point uncertainty input and custom JSON threshold overrides.",
            "Boolean (Checked = True, Unchecked = False).",
            "False (Unchecked)",
            "Leave unchecked for standard dimensionless regime thresholds; check to attach empirical Uncy values or customize regime cutoffs.",
            "show_advanced_options=False",
        ),
        "in_intersects": _make_doc(
            "Optional intersection points layer used to compute epoch-specific Level of Detection (LoD) from recorded Uncy values. Leave blank to use default LoD thresholds.",
            "Point or Multipoint feature layer. Enabled when Show Advanced Options is checked.",
            "None (optional)",
            "Replaces default LoD assumptions with measured per-epoch positional uncertainty so stable vs. active bank movement is calibrated to your sensor accuracy.",
            "in_intersects='River.gdb/intersects'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the optional intersection points layer.",
            "Field name (auto-populated when Input Intersection Points is provided). Enabled when Show Advanced Options is checked.",
            "Date",
            "Matches intersection timestamps to NBM period columns for LoD uncertainty propagation.",
            "date_field='Year'",
        ),
        "dynamics_config": _make_doc(
            "Optional JSON object overriding dimensionless fluvial regime and hazard thresholds (e.g., high_rate_w_yr, w_change_norm_thr, hickin_rc_w_min, hickin_rc_w_max). Leave blank to use physical defaults.",
            "Valid JSON object string {...}. Enabled when Show Advanced Options is checked.",
            "Blank (uses built-in physical defaults)",
            "Lets you calibrate stability hazard and regime classification cutoffs to a specific river basin without modifying code.",
            'dynamics_config=\'{"high_rate_w_yr": 0.05}\'',
        ),
    },
    "PlanformBudgetAnalyzer": {
        "in_polygons": _make_doc(
            "Multi-epoch wetted river channel polygon feature class (e.g., Annual_River_Polygons from Tool 1.1) containing a date or year attribute.",
            "Polygon feature layer. Geographic CRS inputs trigger a warning and are auto-reprojected to a local metric corridor CRS by the open-source engine.",
            "Required input",
            "Defines the planform wetted envelope, enclosed islands, and multi-epoch channel footprints used for polygon-based erosion, accretion, and turnover budgets.",
            "in_polygons='River.gpkg/Annual_River_Polygons'",
        ),
        "date_field": _make_doc(
            "Attribute field identifying the observation date or calendar year of each river channel polygon.",
            "Field name (auto-populated dropdown when Input Multi-Epoch River Polygons is set).",
            "Date",
            "Groups polygons into chronological epochs so period budgets and annual turnover rates use exact elapsed time.",
            "date_field='Date'",
        ),
        "period_mode": _make_doc(
            "Controls which epoch pairs are compared when computing erosion, accretion, and reworked planform budgets.",
            "Choice list: Consecutive, To Recent, All Pairwise, or Custom.",
            "Consecutive",
            "Selects step-by-step intervals, comparisons to the latest epoch, all possible pairs, or explicit rows from the custom table.",
            "period_mode='Consecutive'",
            options=[
                ("Consecutive", "Compares each epoch to the immediately following epoch (default)."),
                ("To Recent", "Compares every earlier epoch directly against the most recent epoch."),
                ("All Pairwise", "Evaluates every start-end combination of epochs."),
                ("Custom", "Uses only the explicit Start Date -> End Date rows entered below."),
            ],
        ),
        "period_combinations": _make_doc(
            "Explicit table of Start Date -> End Date epoch pairs evaluated when Period Pairing Mode is set to Custom.",
            "Value table with two string/date columns (Start Date / Year, End Date / Year). Enabled only in Custom mode.",
            "Empty (disabled unless Custom mode is chosen)",
            "Focuses polygon change budgets on targeted flood seasons, dam closures, or multi-decadal benchmark spans.",
            "period_combinations=[['2015', '2024']]",
        ),
        "in_centerlines": _make_doc(
            "Optional multi-epoch medial centerlines polyline layer used to compute reach centerline length and sinuosity metrics alongside polygon budgets.",
            "Polyline feature layer matching the epoch date field. Leave blank to compute polygon-only metrics.",
            "None (optional)",
            "Adds centerline length, sinuosity, and centerline-normalized braiding/effective-width metrics.",
            "in_centerlines='River.gpkg/Annual_Centerlines'",
        ),
        "in_reach_segments": _make_doc(
            "Optional reach-segmentation polygon layer used to partition planform budgets into sub-reaches.",
            "Polygon feature layer defining reach boundaries. Leave blank for a single whole-corridor budget.",
            "None (optional)",
            "Supports comparing braiding intensity, turnover rate, and erosion/accretion budgets across distinct geomorphic sub-reaches.",
            "in_reach_segments='reaches.gpkg/SubReaches'",
        ),
        "lod_m": _make_doc(
            "Minimum planform sliver width (in meters) removed by morphological opening before summarizing erosion and accretion area budgets.",
            "Non-negative floating-point number in meters (0 disables sliver filtering).",
            "15.0",
            "Suppresses registration noise and narrow pixel-edge slivers so reported erosion, accretion, and lateral mobility reflect physical planform change.",
            "lod_m=15.0",
        ),
        "out_budget_table": _make_doc(
            "Optional output geodatabase or GeoPackage table storing per-period (and per-reach) planform budget metrics.",
            "Output table path (.gdb/table or .gpkg/table). Leave blank to skip writing a DB table.",
            "None (optional)",
            "Persists area-corrected envelope, wetted, island, effective-width, braiding, erosion/accretion, mobility, and turnover statistics.",
            "out_budget_table='River.gpkg/Planform_Budget_Table'",
        ),
        "out_change_polygons": _make_doc(
            "Optional output polygon feature class classifying eroded, accreted, persistent, and reworked planform zones per period.",
            "Output polygon feature class (.gdb or .gpkg). Leave blank to skip writing change polygons.",
            "None (optional)",
            "Provides map-ready spatial polygons showing exactly where the river eroded floodplain, deposited bars, or shifted laterally.",
            "out_change_polygons='River.gpkg/Planform_Change_Polygons'",
        ),
        "out_csv_path": _make_doc(
            "Optional CSV file path exporting the period planform budget table for spreadsheets, R, or Python notebooks.",
            "Output .csv file path. Leave blank to skip CSV export.",
            "None (optional)",
            "Simplifies downstream statistical checks and manuscript tables without opening a GIS database.",
            "out_csv_path='outputs/planform_budget.csv'",
        ),
    },
    "RiverMigrationForecaster": {
        "in_transects": _make_doc(
            "Morphometrically enriched transects feature class produced by Tool 2.3 (Bankline Morphometrics & Kinematics).",
            "Polyline feature layer in a Projected Coordinate System.",
            "Required input",
            "Supplies physical predictors (curvature, Hickin-Nanson bend tightness Rc/W, spatial lags, neck ratio) used to train the migration models.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "in_intersects": _make_doc(
            "Multi-year bankline intersection points created by Tool 2.1.",
            "Point or Multipoint feature layer with TransectID, Bank_Side, and date attributes.",
            "Required input",
            "Supplies historical centerline and channel-width transitions across epochs for model training and out-of-sample hindcast validation.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline feature class produced by Tool 2.1.",
            "Polyline feature layer.",
            "Required input",
            "Anchors spatial coordinate reconstruction when converting predicted signed distances back into future Left/Right bankline geometries.",
            "in_baseline='River.gdb/baseline'",
        ),
        "date_field": _make_doc(
            "Date or year attribute field in the intersection points layer.",
            "Field name (auto-populated dropdown).",
            "Date",
            "Orders historical epochs chronologically and identifies the latest epoch for hindcast accuracy benchmarking.",
            "date_field='Year'",
        ),
        "forecast_horizons": _make_doc(
            "Future calendar years to forecast, separated by semicolons (or commas).",
            "String of integer years between 1950 and 2200 separated by ';' (e.g., '2026;2030;2040').",
            "2026;2030;2035;2040;2050",
            "Generates predicted banklines, centerlines, active polygons, and calibrated uncertainty corridors for every listed horizon year.",
            "forecast_horizons='2026;2030;2040;2050'",
        ),
        "model_family": _make_doc(
            "Model type used for the final future river forecast (benchmarking compares baseline, statistical, ML, and Kalman models using blocked spatio-temporal CV and reports Skill Score vs Zero-Change Persistence).",
            "Choice list (8 base models + 2 extended models).",
            "Gradient Boosting (HistGBR)",
            "Controls how historical centerline shift and log-width changes are projected forward to your requested forecast horizons.",
            "model_family='Gradient Boosting (HistGBR)'",
            options=[
                (
                    "Gradient Boosting (HistGBR)",
                    "Recommended default. Histogram-based gradient boosted decision trees modeling nonlinear curvature, bend-tightness (Rc/W), and upstream spatial lags.",
                ),
                (
                    "Zero-Change Persistence",
                    "Null benchmark assuming zero net future migration or width change; reference baseline for Skill Score evaluation.",
                ),
                (
                    "Velocity Extrapolation (1-Step)",
                    "Constant-velocity kinematic extrapolation of the most recent observed centerline and width rate.",
                ),
                (
                    "CMZ Historical Envelope (HMZ)",
                    "Empirical channel migration zone baseline derived from historical lateral movement envelopes.",
                ),
                (
                    "Ridge Regression",
                    "L2-regularized linear model with blocked-alpha cross-validation; fast and conservative when data are sparse.",
                ),
                (
                    "Random Forest",
                    "Ensemble of bagged decision trees resistant to outliers as a stable nonlinear alternative to HistGBR.",
                ),
                (
                    "Kinematic Kalman Filter (KF)",
                    "State-space tracker with Joseph-form covariance updates and per-epoch positional uncertainty weighting.",
                ),
                (
                    "Multi-Layer Perceptron (MLP)",
                    "Feed-forward neural network modeling smooth nonlinear interactions across standardized morphometric predictors.",
                ),
                (
                    "Conformal Quantile (CQR)",
                    "Extended quantile-based model providing non-exchangeable horizon-stratified conformal prediction intervals.",
                ),
                (
                    "EKF-Hybrid (KF + HistGBR)",
                    "Extended hybrid combining kinematic Kalman state tracking with HistGBR residual correction.",
                ),
            ],
        ),
        "out_forecast_banklines": _make_doc(
            "Output polyline feature class containing forecasted Left and Right banklines for every requested horizon year.",
            "Output polyline feature class (.gdb or .gpkg).",
            "Required output",
            "Constructed from coupled Centerline +/- Width/2 predictions so forecasted Left and Right banks never cross or invert.",
            "out_forecast_banklines='River.gdb/Forecast_Banklines'",
        ),
        "out_forecast_centerlines": _make_doc(
            "Optional output polyline feature class for forecasted channel centerlines. Leave blank to skip.",
            "Output polyline feature class (.gdb or .gpkg).",
            "None (optional)",
            "Visualizes predicted lateral shift of the river axis separately from channel widening or narrowing.",
            "out_forecast_centerlines='River.gdb/Forecast_Centerlines'",
        ),
        "out_forecast_polygons": _make_doc(
            "Optional output polygon feature class enclosing the predicted outer wetted river channel footprint for each horizon year. Leave blank to skip.",
            "Output polygon feature class (.gdb or .gpkg).",
            "None (optional)",
            "Useful for mapping future channel footprint, land-loss area, and infrastructure exposure.",
            "out_forecast_polygons='River.gdb/Forecast_Polygons'",
        ),
        "out_hazard_corridor": _make_doc(
            "Optional output polygon feature class showing indicative 68% and 95% Prediction Interval (PI) migration corridors and companion multi-tier risk zoning (screen-level; requires hydraulic/geotechnical and embankment review). Leave blank to skip.",
            "Output polygon feature class (.gdb or .gpkg).",
            "None (optional)",
            "Provides statistically calibrated setback corridors for floodplain planning and infrastructure protection.",
            "out_hazard_corridor='River.gdb/Forecast_Hazard_Corridor'",
        ),
        "out_metrics_table": _make_doc(
            "Optional output table saving hindcast accuracy metrics (Centerline RMSE, Width RMSE, Hausdorff95, R2, and CQR empirical coverage) across all benchmarked models. Leave blank to skip.",
            "Output table (.gdb table, .gpkg table, or .csv).",
            "None (optional)",
            "Documents out-of-sample model performance on the held-out historical epoch for model selection and reporting.",
            "out_metrics_table='River.gdb/Model_Benchmark_Metrics'",
        ),
        "out_figures_dir": _make_doc(
            "Optional output folder for 300 DPI diagnostic charts showing model benchmarks, error scaling with horizon, and feature importance. Leave blank to skip.",
            "Output folder path.",
            "None (optional)",
            "Creates ready-to-use visual figures summarizing forecast accuracy and key physical drivers.",
            "out_figures_dir='outputs/figures/forecast'",
        ),
        "show_advanced_options": _make_doc(
            "Unlocks expert forecasting controls for causal predictor recomputation, channel width floor, uncertainty calibration method, spatial CV folds/buffer, extended model benchmarks, sample weighting, and log-width modeling.",
            "Boolean (Checked = True, Unchecked = False).",
            "False (Unchecked)",
            "Leave unchecked for validated defaults; check only when customizing forecasting methodology.",
            "show_advanced_options=False",
        ),
        "strict_causal_features": _make_doc(
            "Recomputes morphometric predictors strictly using historical data available up to time t1 for every (t1 -> t2) training interval.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked.",
            "True (Checked)",
            "Prevents future information from leaking into historical hindcast benchmarks; uncheck only for legacy ablation comparisons.",
            "strict_causal_features=True",
        ),
        "min_width_m": _make_doc(
            "Optional hard minimum forecasted channel width in meters. Leave blank or set to 0 to auto-scale safely from observed channel width using Minimum Width Ratio.",
            "Number >= 0.0 meters or blank. Enabled when Show Advanced Options is checked.",
            "Blank (auto-scaled via Minimum Width Ratio)",
            "Prevents unrealistic zero-width channel collapse; enter an explicit meter value only if you want a fixed physical minimum width.",
            "min_width_m=None",
        ),
        "min_width_ratio": _make_doc(
            "Fraction of the 5th-percentile historical channel width used as the dynamic width floor whenever Minimum Forecast Channel Width Floor is blank or 0.",
            "Number in (0.0, 1.0). Enabled when Show Advanced Options is checked.",
            "0.10",
            "Increasing sets a higher minimum width floor relative to historical low widths; keeps channels positive and proportional from small streams to wide rivers.",
            "min_width_ratio=0.10",
        ),
        "uncertainty_method": _make_doc(
            "Statistical method used to compute and calibrate the 68% and 95% forecast uncertainty corridors.",
            "Choice list (3 methods). Enabled when Show Advanced Options is checked.",
            "Conformal Quantile (CQR)",
            "Controls whether uncertainty corridors vary spatially by local bend risk (CQR / EKF Hybrid) or apply a uniform diffusive band.",
            "uncertainty_method='Conformal Quantile (CQR)'",
            options=[
                (
                    "Conformal Quantile (CQR)",
                    "Recommended default. Distribution-free Conformalized Quantile Regression calibrated on spatially blocked cross-validation residuals. Adapts corridor width locally to high- vs. low-risk bends and provides statistically calibrated 68%/95% coverage.",
                ),
                (
                    "EKF Hybrid",
                    "Propagates state-space Kalman Filter forecast covariance scaled against holdout RMSE. Pick when you want smooth, physics-driven temporal error growth coupled with local state uncertainty.",
                ),
                (
                    "Kalman / Empirical",
                    "Uniform diffusive RMSE scaling (base_rmse * sqrt(dt_fut / dt_ref)) producing constant-width 68% (1.0x) and 95% (1.96x) bands along the reach. Pick as a simple, transparent baseline.",
                ),
            ],
        ),
        "spatial_cv_folds": _make_doc(
            "Number of contiguous along-reach spatial blocks used in cross-validation for CQR uncertainty calibration and unbiased evaluation.",
            "Integer >= 2. Enabled when Show Advanced Options is checked.",
            "5",
            "Controls spatial validation granularity; decrease (e.g., 3) on short reaches with few transects, or increase on very long reaches.",
            "spatial_cv_folds=5",
        ),
        "spatial_buffer_transects": _make_doc(
            "Number of guard transects excluded on each side of a spatial CV block boundary so adjacent correlated transects do not leak information across folds.",
            "Integer >= 0. Enabled when Show Advanced Options is checked.",
            "5",
            "Increasing enforces stricter spatial independence during cross-validation; decreasing retains more training transects on short reaches.",
            "spatial_buffer_transects=5",
        ),
        "include_extended_models": _make_doc(
            "Benchmarks additional extended architectures (Conformal Quantile CQR and EKF-Hybrid KF + HistGBR) alongside the 6 core models during hindcast validation.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked.",
            "False (Unchecked)",
            "Expands the model comparison metrics table at modest extra compute time.",
            "include_extended_models=False",
        ),
        "sample_weight_mode": _make_doc(
            "Controls how multi-epoch training intervals (t1 -> t2) are weighted during model fitting.",
            "Choice list (3 modes). Enabled when Show Advanced Options is checked.",
            "inverse_dt_overlap",
            "Prevents overlapping multi-year intervals from dominating model training over shorter consecutive transitions.",
            "sample_weight_mode='inverse_dt_overlap'",
            options=[
                (
                    "inverse_dt_overlap",
                    "Recommended default. Weights each (t1 -> t2) training pair by 1 / (dt * span_steps) so long overlapping intervals do not double-count intermediate years already represented in shorter intervals. Pick this for multi-epoch pairwise training.",
                ),
                (
                    "inverse_dt",
                    "Weights each training pair by 1 / dt (shorter time spans receive higher weight than longer spans, without adjusting for step overlap). Pick if you want short-horizon transitions emphasized regardless of overlap.",
                ),
                (
                    "uniform",
                    "Assigns equal weight (1.0) to every training pair. Pick only for ablation studies or when training solely on non-overlapping, equal-length intervals.",
                ),
            ],
        ),
        "use_log_width": _make_doc(
            "Models channel width evolution in logarithmic space (log(w2 / w1)) instead of raw meter differences.",
            "Boolean (True / False). Enabled when Show Advanced Options is checked.",
            "True (Checked)",
            "Guarantees strictly positive forecasted widths and handles rivers with large reach-to-reach width variation cleanly; uncheck only for linear-meter width ablation.",
            "use_log_width=True",
        ),
    },
    "AnomalyPOIDetector": {
        "in_transects": _make_doc(
            "Enriched transects layer produced by Track 2A containing stationing, quality flags, and migration attributes.",
            "Polyline feature layer in a projected metric coordinate system.",
            "Required input",
            "Provides transect geometry, reach identifiers, and QA flags screened across all detectors.",
            "in_transects='outputs/river.gpkg/Transects'",
        ),
        "in_intersects": _make_doc(
            "Optional multi-epoch bank-transect intersection points from Tool 2A.1 enabling trend tests, systemic-shift checks, and abrupt jump screening.",
            "Point feature layer with date and uncertainty attributes.",
            "None (optional)",
            "When supplied, runs Mann-Kendall/Sen trend tests, systemic shift checks, and MAD jump screening.",
            "in_intersects='outputs/river.gpkg/Intersects'",
        ),
        "in_planform_budget": _make_doc(
            "Optional planform budget CSV exported by Tool 2B.1 enabling reach-scale Pettitt change-point tests.",
            "Path to a CSV file containing epoch or period budget rows.",
            "None (optional)",
            "Adds reach-scale structural break detection for area, effective width, and braiding series.",
            "in_planform_budget='outputs/planform_budget.csv'",
        ),
        "in_forecast_diagnostics": _make_doc(
            "Optional forecast diagnostics JSON emitted by Tool 3.1 enabling prediction-interval exceedance checks.",
            "Path to forecast_diagnostics.json.",
            "None (optional)",
            "Flags holdout or forecast intervals falling outside calibrated prediction intervals.",
            "in_forecast_diagnostics='outputs/forecast_diagnostics.json'",
        ),
        "out_gpkg": _make_doc(
            "Optional output GeoPackage receiving hotspot/anomaly point and segment layers and QA summary tables.",
            "GeoPackage file path (.gpkg).",
            "None (optional)",
            "Writes map-ready anomaly layers for GIS review and visualization.",
            "out_gpkg='outputs/hotspots_and_anomalies.gpkg'",
        ),
        "out_geojson": _make_doc(
            "Optional EPSG:4326 GeoJSON output path for hotspot and anomaly points.",
            "GeoJSON file path (.geojson).",
            "None (optional)",
            "Exports lightweight web-map-ready point features with QA and statistical attributes.",
            "out_geojson='outputs/hotspots_and_anomalies.geojson'",
        ),
        "out_csv_dir": _make_doc(
            "Optional output folder receiving Summary_Stats_POIs_And_Anomalies.csv and QA_Flag_Summary.csv.",
            "Folder path (created automatically if missing).",
            "None (optional)",
            "Writes tabular summaries for spreadsheet review and automated QA reporting.",
            "out_csv_dir='outputs/tables'",
        ),
        "lod_multiplier": _make_doc(
            "Multiplier applied to combined pairwise positional uncertainty (sigma_pair = hypot(u1, u2)) to define Level of Detection (LoD) for systemic-shift, trend, and jump screening.",
            "Positive number (> 0.0).",
            "1.96",
            "Setting 1.96 enforces LoD_95 = 1.96 * sigma_pair; larger values make screening more conservative.",
            "lod_multiplier=1.96",
        ),
        "fdr_q": _make_doc(
            "Target Benjamini-Hochberg false discovery rate (FDR) applied to control multiple testing across transects and reaches.",
            "Number strictly between 0 and 1.",
            "0.05",
            "Lower values tighten statistical significance criteria for trend and cluster flags.",
            "fdr_q=0.05",
        ),
        "n_permutations": _make_doc(
            "Number of conditional permutations used to estimate empirical p-values for Getis-Ord Gi* spatial clustering.",
            "Integer >= 19.",
            "499",
            "Higher permutation counts improve p-value resolution at modest extra runtime.",
            "n_permutations=499",
        ),
        "seed": _make_doc(
            "Random seed controlling permutation draws for reproducible spatial clustering results.",
            "Integer.",
            "42",
            "Keep constant across runs to reproduce identical p-values.",
            "seed=42",
        ),
    },
    "RiverSummaryStatistics": {
        "in_transects": _make_doc(
            "Enriched transects feature class containing historical bank-change rates (Tool 2.1/2.2), morphometrics (Tool 2.3), fluvial regimes (Tool 2.4), and/or forecast fields (Tool 3.1).",
            "Polyline feature layer in a Projected Coordinate System.",
            "Required input",
            "Supplies transect measurements summarized into 5 reach tables (Historical Rates, Morphometrics, Channel Regimes, Forecasts, and Reach Overview).",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "out_tables_gdb": _make_doc(
            "Optional target File Geodatabase (.gdb) or GeoPackage (.gpkg) where the 5 native summary tables are written. Leave blank to write into the same workspace as Input Enriched Transects.",
            "Workspace path (.gdb or .gpkg), or leave blank to default to the input layer's workspace.",
            "Same workspace as Input Enriched Transects",
            "Controls where Summary_Stats_* native attribute tables are saved inside your GIS project.",
            "out_tables_gdb='River.gdb'",
        ),
        "out_csv_folder": _make_doc(
            "Optional folder where CSV spreadsheet versions of all 5 summary tables are exported. Leave blank to skip CSV export.",
            "Output folder path (created automatically if it does not exist).",
            "None (optional — skips CSV export)",
            "Exports clean CSV files ready for Excel, pandas, R, or manuscript tables.",
            "out_csv_folder='outputs/tables/summary_csv'",
        ),
        "out_figures_dir": _make_doc(
            "Optional folder where 8 high-resolution 300 DPI analytical charts are rendered and saved. Leave blank to skip plot generation.",
            "Output folder path (created automatically if it does not exist).",
            "None (optional — skips plot generation)",
            "Generates publication-ready PNG charts of historical rates, channel widths, bend curvature dynamics, hazard tiers, and forecast benchmarks.",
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
    ET.SubElement(esri, "ModDate").text = "20261206"
    ET.SubElement(esri, "ModTime").text = "143000"

    toolbox = ET.SubElement(root, "toolbox", {"name": "RiverAnalysisTools", "alias": "RiverAnalysisTools"})
    ET.SubElement(toolbox, "arcToolboxHelpPath").text = r"c:\program files\arcgis\pro\Resources\Help\gp"
    ET.SubElement(toolbox, "toolsets")

    data_id_info = ET.SubElement(root, "dataIdInfo")
    id_citation = ET.SubElement(data_id_info, "idCitation")
    ET.SubElement(id_citation, "resTitle").text = (
        "RiverAnalysisTools: River Extraction, Morphometric Analysis & Migration Forecasting Toolbox"
    )
    ET.SubElement(data_id_info, "idPurp").text = (
        "ArcGIS Pro 3.x+ toolbox, CLI, and standalone Python library (`river_analysis`): "
        "Part 1 extracts seasonal median-composite wetted river polygons (small bars filled, large islands preserved), "
        "outer banklines, and centerlines from free Sentinel-2 and Landsat imagery; Part 2 measures historical bank erosion, "
        "bank-to-bank wetted width and shape metrics, and fluvial regimes; Part 3 forecasts future migration and outputs summary tables and charts."
    )
    ET.SubElement(data_id_info, "idAbs").text = (
        "RiverAnalysisTools organizes geoprocessing tools into sequential workflow stages:\n"
        "Part 1 - River Bankline & Polygon Extraction:\n"
        "   - 1.1 Automated River Bankline, Polygon & Centerline Extractor (RiverBodyExtractor)\n"
        "Part 2 - Historical Change & Morphometric Analysis:\n"
        "   Track 2A - Transects:\n"
        "   - 2A.1 River Bank Change Analysis (RiverBankChangeAnalysis)\n"
        "   - 2A.2 Custom Period Change Calculator (CustomPeriodChangeCalculator)\n"
        "   - 2A.3 Bankline Morphometrics & Kinematics (BanklineMorphometricsCalculator)\n"
        "   - 2A.4 Fluvial Regime & Channel Dynamics (ChannelDynamicsCalculator)\n"
        "   Track 2B - Polygons:\n"
        "   - 2B.1 Planform Budget & Braiding Analyzer (PlanformBudgetAnalyzer)\n"
        "Part 3 - Channel Migration Forecasting, QA & Reporting:\n"
        "   - 3.1 River Channel Migration Forecaster (RiverMigrationForecaster)\n"
        "   - 3.2 Anomaly, Hotspot & QA Screening (AnomalyPOIDetector)\n"
        "   - 3.3 Summary Statistics & Visual Insights (RiverSummaryStatistics)\n\n"
        f"Online Documentation: {DOCS_BASE_URL}/\n"
        f"Report an Issue / Feature Request: {GITHUB_ISSUES_BASE}/choose\n"
        f"Support & Proofs Guide: {SUPPORT_DOCS_URL}\n"
        "License & Attribution: Code under GNU AGPL-3.0 (LICENSE); bundled datasets & docs under CC BY-SA 4.0 (LICENSE-DATA).\n"
        "Authors: Aadil Hamid Ganie (aadilhamid3079@gmail.com), Raihan Ahmad Khan (raihanahmadkhan@gmail.com)"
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
    xml_path = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.pyt.xml")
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
    slug = TOOL_DOC_SLUGS[tool_name]
    tool_url = f"{DOCS_BASE_URL}/tools/{slug}.html"
    issue_url = f"{GITHUB_ISSUES_BASE}?template=bug_report.yml&title=[Bug]%20{tool_name}:%20"
    summary_online_block = (
        '<p class="rat-online-doc"><b>Online Documentation &amp; Support:</b> '
        f'<a href="{html.escape(tool_url)}" target="_blank">Open full {html.escape(display_name)} reference, workflow diagrams &amp; examples</a> '
        f'&middot; <a href="{html.escape(DOCS_BASE_URL)}/workflow.html" target="_blank">End-to-End Workflow Guide</a> '
        f'&middot; <a href="{html.escape(issue_url)}" target="_blank">Report an Issue for this Tool</a> '
        f'&middot; <a href="{html.escape(SUPPORT_DOCS_URL)}" target="_blank">Issue &amp; Proofs Guide</a></p>'
    )
    summary_html = TOOL_SUMMARIES[tool_name]
    if summary_html.endswith("</div>"):
        summary_html = summary_html[:-6] + summary_online_block + "</div>"
    else:
        summary_html = summary_html + summary_online_block
    ET.SubElement(tool_elem, "summary").text = summary_html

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
        param_url = f"{tool_url}#param-{p.name}"
        param_online_block = (
            f'<p class="rat-online-doc"><a href="{html.escape(param_url)}" target="_blank">'
            f"Open {html.escape(p.displayName)} in Online Documentation</a></p>"
        )
        dialog_ref = p_doc["dialogReference"]
        if dialog_ref.endswith("</div>"):
            dialog_ref = dialog_ref[:-6] + param_online_block + "</div>"
        else:
            dialog_ref = dialog_ref + param_online_block
        ET.SubElement(p_elem, "dialogReference").text = dialog_ref
        ET.SubElement(p_elem, "commandReference").text = (
            f"{p_doc['commandReference']} Online documentation: {param_url}"
        )

    _indent_xml(root)
    xml_path = os.path.join(TOOLBOX_DIR, f"RiverAnalysisTools.{tool_name}.pyt.xml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8"))
    print(f"Updated: {xml_path} ({len(params)} parameters)")
    return xml_path


def generate_all_metadata() -> List[str]:
    """Generates synchronized metadata XMLs for the master toolbox and all 7 tools."""
    print("=" * 75)
    print("  UPDATING RIVER ANALYSIS TOOLS METADATA XML SPECIFICATIONS (9 TOOLS)")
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
