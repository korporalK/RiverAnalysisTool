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
# TOOL SUMMARIES & CONCISE PARAMETER DOCUMENTATION (ALL 7 TOOLS)
# =============================================================================

TOOL_SUMMARIES: Dict[str, str] = {
    "RiverBodyExtractor": (
        "<div><p><b>1.1 Automated River Bankline, Polygon &amp; Centerline Extractor</b> delineates clean, "
        "topologically simple (<code>is_simple == True</code>), non-crossing annual River Polygons, "
        "Left and Right banklines, and medial-axis centerlines from a guide polyline or YAML config "
        "using the <b>9-Step Polygon-First Engine</b> (Article 1).</p>"
        "<p><b>Modes:</b> Cloud STAC (Sentinel-2 + Landsat infill, no token required), Direct Download "
        "(CDSE + USGS M2M), or Local Imagery Folder. Enable <b>Show Advanced Options</b> for thresholds, "
        "optional 3D DEM valley barrier, parallelism, and credentials.</p></div>"
    ),
    "RiverBankChangeAnalysis": (
        "<div><p><b>2.1 River Bank Change Analysis</b> computes auto-sized orthogonal transects, "
        "NBM (m), EPR (m/yr), LRR (m/yr, R2), inverse-variance WLR (m/yr, R2, SE), and annual channel widths "
        "from Part 1 banklines (Article 2, Part A).</p></div>"
    ),
    "CustomPeriodChangeCalculator": (
        "<div><p><b>2.2 Custom Period Change Calculator</b> computes NBM (m) and EPR (m/yr) across "
        "preset or custom epoch pairs without regenerating baseline or transect geometries.</p></div>"
    ),
    "BanklineMorphometricsCalculator": (
        "<div><p><b>2.3 Bankline Morphometrics &amp; Kinematics</b> populates 29 physical and kinematic "
        "fields across 7 families (curvature, Hickin-Nanson Rc/W, velocity, acceleration, upstream lags, "
        "sinuosity, asymmetry, and meander neck proximity).</p></div>"
    ),
    "ChannelDynamicsCalculator": (
        "<div><p><b>2.4 Fluvial Regime &amp; Channel Dynamics</b> classifies 14 fluvial regimes, "
        "5-tier Bank Stability Hazards, outer-bank attack zones (Rc/W in 2.0-3.2), and cutoff threats.</p></div>"
    ),
    "RiverMigrationForecaster": (
        "<div><p><b>3.1 River Channel Migration Forecaster</b> forecasts future banklines, centerlines, "
        "wetted polygons, and calibrated 68%/95% uncertainty corridors (Conformal Quantile CQR or EKF/Empirical) "
        "via coupled Centerline + log-Width modeling with strict causal predictors and spatio-temporal blocked CV "
        "(zero bankline inversions; Article 2, Part B). Enable <b>Show Advanced Options</b> to customize causal "
        "isolation, width floor, CQR/EKF uncertainty, CV folds, and sample weighting.</p></div>"
    ),
    "RiverSummaryStatistics": (
        "<div><p><b>3.2 Summary Statistics &amp; Visual Insights</b> writes 5 summary tables "
        "(native geodatabase/GeoPackage + optional CSVs) and optionally renders 8 300-DPI charts.</p></div>"
    ),
}

PARAM_DOCS: Dict[str, Dict[str, Dict[str, str]]] = {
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
            "Selects the Sentinel-2 & Landsat imagery acquisition backend.",
            "ValueList GPString: Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required) | Direct Download (Copernicus CDSE + USGS M2M) | Local Pre-Downloaded Imagery Folder.",
            "Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)",
            "Cloud STAC streams Sentinel-2 L2A and Landsat C2 L2 COGs without tokens; Direct Download uses CDSE/USGS credentials; Local reads pre-downloaded GeoTIFFs.",
            "extraction_mode='Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)'",
        ),
        "imagery_source": _make_doc(
            "Folder containing pre-downloaded Sentinel-2/Landsat imagery or local staging folder for Direct Download mode.",
            "DEFolder;GPRasterLayer;DEFile (enabled for Local and Direct Download modes).",
            "None (disabled in Cloud STAC mode)",
            "Supplies offline raster inputs in Local mode or acts as the local download cache directory in Direct Download mode.",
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
            "Optical satellite sensor family used for water classification in Version 1 (Beta).",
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
        "metric_crs_mode": _make_doc(
            "Continuous projected metric coordinate system mode used for distortion-free Steps 1-9 corridor geometry.",
            "ValueList GPString: dynamic_utm | central_utm | corridor_tmerc | corridor_omerc | corridor_albers | epsg:3857 (enabled when show_advanced_options is True).",
            "dynamic_utm",
            "Eliminates Web Mercator sec(phi) length and sec^2(phi) area inflation across all latitudes; dynamic_utm automatically selects central UTM or continuous corridor Transverse Mercator for multi-zone reaches.",
            "metric_crs_mode='dynamic_utm'",
        ),
        "voronoi_step_m": _make_doc(
            "Optional centerline Voronoi densification step in meters. Leave empty to auto-scale cleanly from channel width.",
            "GPDouble > 0.0 meters or empty/None (enabled when show_advanced_options is True).",
            "None (auto-scaled to channel width)",
            "Controls Step 6 Voronoi skeleton sampling density; auto-scaling preserves narrow headwaters without excessive memory use on mega-rivers.",
            "voronoi_step_m=None",
        ),
        "snap_search_dist_m": _make_doc(
            "Optional bankline endpoint snap search distance in meters. Leave empty to auto-scale cleanly from corridor scale.",
            "GPDouble > 0.0 meters or empty/None (enabled when show_advanced_options is True).",
            "None (auto-scaled)",
            "Sets maximum wet-edge snapping radius when sealing extracted banks to polygon exteriors.",
            "snap_search_dist_m=None",
        ),
        "corridor_chunk_km": _make_doc(
            "Automatic overlapping station chunk length (km) for mega-corridors (> 1,000 km) spliced cleanly across 40 km overlap midpoints. Leave empty to disable chunking.",
            "GPDouble > 0.0 km or empty/None (enabled when show_advanced_options is True).",
            "1000.0",
            "Prevents Voronoi and polygon-union OOM/stalls on 2,000-6,650 km continental rivers while preserving 0 cross-bank intersections and continuous simple banklines.",
            "corridor_chunk_km=1000.0",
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
            "ValueList GPString: Ensemble Consensus (MNDWI + AWEI + NDWI) | MNDWI (Green - SWIR1) / (Green + SWIR1) | AWEIsh (Shadow-Penetrating Multi-Band) | AWEInsh (Non-Shadow Multi-Band) | NDWI (Green - NIR) / (Green + NIR).",
            "Ensemble Consensus (MNDWI + AWEI + NDWI)",
            "Ensemble Consensus balances urban shadow rejection and turbid river sensitivity; AWEIsh helps in steep canyon shadows.",
            "water_index_method='Ensemble Consensus (MNDWI + AWEI + NDWI)'",
        ),
        "hls_harmonize": _make_doc(
            "Applies NASA Harmonized Landsat-Sentinel (HLS) linear bandpass adjustment when infilling Sentinel-2 gaps with Landsat.",
            "GPBoolean (True / False, enabled when show_advanced_options is True).",
            "True",
            "Prevents spectral Otsu threshold jumps at Sentinel-2 / Landsat infill seam boundaries.",
            "hls_harmonize=True",
        ),
        "min_corridor_missing_pct": _make_doc(
            "Minimum percentage of corridor-clipped Sentinel-2 pixels missing/clouded required to trigger Landsat infill.",
            "GPDouble in [0.0, 100.0] percent (enabled when show_advanced_options is True).",
            "0.5",
            "Evaluates cloud voids strictly inside the active river corridor rather than full tile corners, triggering infill promptly when monsoon clouds obscure the channel.",
            "min_corridor_missing_pct=0.5",
        ),
        "kernel_radius": _make_doc(
            "Optional Step 1 morphological closing kernel radius in pixels. Leave empty to auto-scale by sensor GSD (e.g., 1 px at 30 m Landsat, 2 px at 10 m Sentinel-2).",
            "GPLong >= 1 or empty/None (enabled when show_advanced_options is True).",
            "None (auto-scaled by sensor GSD)",
            "Controls morphological noise smoothing without over-dilating narrow 30 m Landsat channels.",
            "kernel_radius=None",
        ),
        "dem_path": _make_doc(
            "Optional local DEM GeoTIFF/VRT raster. If omitted and 3D barrier is enabled, Copernicus GLO-30 30 m tiles are streamed automatically.",
            "DEFile;GPRasterLayer.",
            "None (auto-streams Copernicus GLO-30)",
            "Provides elevation constraints to prevent morphological closing from crossing valley ridges or high terraces.",
            "dem_path='DEM_Cache/yangtze_dem_mosaic.vrt'",
        ),
        "use_dem_barrier": _make_doc(
            "Optional 3D DEM relative-relief valley confinement barrier (Step 4b) carved by observed active water.",
            "GPBoolean (True / False).",
            "False (off by default; enable for incised mountain/gorge reaches)",
            "When enabled, prevents braid bridging or closing from crossing steep valley walls or terraces; leave False for unconfined alluvial floodplains.",
            "use_dem_barrier=False",
        ),
        "barrier_relief_m": _make_doc(
            "Relative elevation height (meters above local riverbed talweg) treated as an impenetrable valley wall.",
            "GPDouble > 0 meters (typical 15-50 m).",
            "30.0",
            "Lower thresholds confine the envelope tightly to incised channels; higher thresholds allow floodplain overbank terraces.",
            "barrier_relief_m=30.0",
        ),
        "relief_mode": _make_doc(
            "Terrain normalization method used to evaluate valley-wall relief when the optional 3D DEM barrier is enabled.",
            "ValueList GPString: hand | euclidean (enabled when show_advanced_options and use_dem_barrier are True).",
            "hand",
            "hand computes hydrological Height Above Nearest Drainage conditioned on observed water paths; euclidean falls back to raw nearest-station elevation differences.",
            "relief_mode='hand'",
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
            "Names the left-bank layer consumed directly by Tool 2.1 (River Bank Change Analysis).",
            "out_left_bank='Annual_Left_Banks'",
        ),
        "out_right_bank": _make_doc(
            "Output feature class name for extracted annual Right Bank polylines.",
            "GPString (valid FileGDB feature class name).",
            "Annual_Right_Banks",
            "Names the right-bank layer consumed directly by Tool 2.1 (River Bank Change Analysis).",
            "out_right_bank='Annual_Right_Banks'",
        ),
        "out_polygon": _make_doc(
            "Optional output feature class name for extracted annual active River Polygons (Step 5 belt envelope).",
            "GPString (valid FileGDB / GeoPackage feature class name).",
            "Annual_River_Polygons",
            "Writes the closed polygon representation of the active river channel per year alongside banklines.",
            "out_polygon='Annual_River_Polygons'",
        ),
        "out_centerline": _make_doc(
            "Optional output feature class name for extracted annual medial-axis Centerlines (Step 9 smoothed).",
            "GPString (valid FileGDB / GeoPackage feature class name).",
            "Annual_Centerlines",
            "Writes the derived centerlines computed symmetrically between the extracted Left and Right banks.",
            "out_centerline='Annual_Centerlines'",
        ),
        "save_monthly": _make_doc(
            "Saves intermediate Step 1-9 diagnostic layers (including per-epoch dry-reach segments) to the output workspace.",
            "GPBoolean (True / False).",
            "True",
            "Enables step-by-step QA auditing of masks, bridges, and dry gaps at minor extra storage/runtime cost.",
            "save_monthly=True",
        ),
        "show_advanced_options": _make_doc(
            "Reveals advanced corridor geometry, Otsu threshold, 3D DEM barrier, parallelism, and API credential parameters.",
            "GPBoolean (True / False).",
            "False",
            "Keeps the default GUI focused on core inputs/outputs; enable only when overriding defaults or entering credentials.",
            "show_advanced_options=False",
        ),
        "parallel_cores": _make_doc(
            "Number of CPU worker processes/threads (-1 uses all available logical cores).",
            "GPLong (-1 or >= 1).",
            "-1",
            "Controls parallel tile ingestion and compositing speed; reduce if memory is constrained on large corridors.",
            "parallel_cores=6",
        ),
        "raster_storage_mode": _make_doc(
            "Controls tile raster persistence: full (10-band Int16 LZW), compact (2-band Byte DEFLATE water+n_obs, ~1-4 MB/tile), or stream_cleanup (vectorizes immediately and deletes temp TIFFs for 0 MB raster accumulation).",
            "ValueList GPString: full | compact | stream_cleanup (enabled when show_advanced_options is True).",
            "full",
            "Enables running 2,000-6,650 km continental rivers within tight disk budgets without losing any vector extraction precision.",
            "raster_storage_mode='compact'",
        ),
        "early_stop_coverage_pct": _make_doc(
            "Stop scanning extra STAC dates once corridor valid coverage reaches this percentage after at least 2 clear scenes.",
            "GPDouble in (0.0, 100.0] percent (enabled when show_advanced_options is True).",
            "99.0",
            "Cuts redundant HTTP COG reads by 2x-3x on clear seasons once the active river corridor is >=99% covered.",
            "early_stop_coverage_pct=99.0",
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
            "Optional Microsoft Planetary Computer subscription key for higher STAC SAS rate limits in Cloud STAC mode.",
            "GPStringHidden (optional; Cloud STAC works anonymously without a key).",
            "None",
            "Reduces throttling on very large continental runs; Cloud STAC succeeds without it.",
            "pc_subscription_key='***REDACTED***'",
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
            "Saved baseline is required downstream by Tools 2.2, 2.3, and 3.1 for longitudinal stationing and normal vectors.",
            "out_baseline='River.gdb/baseline'",
        ),
        "out_transects": _make_doc(
            "Primary output polyline feature class containing non-crossing transects with NBM, EPR, LRR, WLR, and Width fields.",
            "DEFeatureClass (Polyline).",
            "river_change_statistics",
            "Serves as the core analytical layer consumed by Tools 2.2, 2.3, 2.4, 3.1, and 3.2.",
            "out_transects='River.gdb/river_change_statistics'",
        ),
        "out_intersects": _make_doc(
            "Optional output point feature class recording every transect-bankline intersection with Bank_Side and date attributes.",
            "DEFeatureClass (Point).",
            "intersects",
            "Required downstream by Tools 2.2, 2.3, and 3.1 to reconstruct multi-epoch positions along each transect.",
            "out_intersects='River.gdb/intersects'",
        ),
        "show_advanced_options": _make_doc(
            "Reveals advanced dimensionless W-scaled baseline/transect multipliers, positional uncertainty, and multi-hit options.",
            "GPBoolean (True / False).",
            "False",
            "Keeps standard runs auto-parameterized in channel-width units; enable to tune multipliers or uncertainty.",
            "show_advanced_options=False",
        ),
        "offset_w_mult": _make_doc(
            "Dimensionless baseline flank offset multiplier expressed as multiples of contemporary mean channel width W.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "1.35",
            "Controls how far outside the outermost banklines the smoothed reference baseline is placed.",
            "offset_w_mult=1.35",
        ),
        "baseline_smooth_w_mult": _make_doc(
            "Dimensionless baseline PAEK smoothing tolerance multiplier expressed as multiples of mean channel width W.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "4.0",
            "Larger multipliers produce smoother baselines across sharp meanders while remaining scale-invariant across small and wide rivers.",
            "baseline_smooth_w_mult=4.0",
        ),
        "length_w_p95_mult": _make_doc(
            "Dimensionless multiplier applied to the 95th-percentile migration corridor width when sizing orthogonal transects.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "1.45",
            "Ensures transects cleanly span the entire historical lateral migration envelope on wide or avulsing reaches.",
            "length_w_p95_mult=1.45",
        ),
        "transect_smooth_w_mult": _make_doc(
            "Dimensionless orientation smoothing multiplier (multiples of W) used to orient non-crossing transects along the valley axis.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "15.0",
            "Stabilizes transect angles around tight bends to eliminate cross-over intersections.",
            "transect_smooth_w_mult=15.0",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional bankline uncertainty (meters) used in inverse-variance WLR and LoD when no Uncy attribute exists.",
            "GPDouble >= 0.0 meters (enabled when show_advanced_options is True).",
            "10.0",
            "Scales Level-of-Detection (LoD) significance bands and inverse-variance weights for WLR.",
            "default_uncy_m=10.0",
        ),
        "auto_orient_banks": _make_doc(
            "Automatically enforces consistent upstream-to-downstream bankline vertex orientation against flow direction.",
            "GPBoolean (True / False, enabled when show_advanced_options is True).",
            "True",
            "Prevents flipped Left/Right bank sign inversions when mixing multi-source digitized banklines.",
            "auto_orient_banks=True",
        ),
        "multi_hit_policy": _make_doc(
            "Deterministic tie-breaking policy when a transect intersects a convoluted bend more than once per epoch.",
            "ValueList GPString: continuity | outer_envelope (enabled when show_advanced_options is True).",
            "continuity",
            "continuity tracks smooth along-reach trajectories from single-hit anchors; outer_envelope always picks the outermost channel boundary.",
            "multi_hit_policy='continuity'",
        ),
    },
    "CustomPeriodChangeCalculator": {
        "in_transects": _make_doc(
            "Transects feature class produced by Tool 2.1 (containing TransectID and Projected CRS).",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Sub-period NBM and EPR fields are appended directly onto this feature class.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Intersection points feature class produced by Tool 2.1.",
            "GPFeatureLayer (Point / Multipoint).",
            "Required input",
            "Provides historical bank distances relative to the baseline at every epoch.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline produced by Tool 2.1.",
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
        "show_advanced_options": _make_doc(
            "Reveals advanced multi-hit disambiguation and positional uncertainty parameters.",
            "GPBoolean (True / False).",
            "False",
            "Keeps standard sub-period calculations clean; enable to override multi-hit policy or positional uncertainty.",
            "show_advanced_options=False",
        ),
        "multi_hit_policy": _make_doc(
            "Deterministic tie-breaking policy when a transect crosses a sinuous bankline multiple times in an epoch.",
            "ValueList GPString: continuity | outer_envelope (enabled when show_advanced_options is True).",
            "continuity",
            "Ensures consistent multi-period NBM/EPR tracking around tight omega meanders.",
            "multi_hit_policy='continuity'",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional uncertainty (meters) used to compute sub-period Level of Detection (LoD) significance fields.",
            "GPDouble >= 0.0 meters (enabled when show_advanced_options is True).",
            "10.0",
            "Determines LoD thresholds separating real bank change from digitization/registration noise.",
            "default_uncy_m=10.0",
        ),
    },
    "BanklineMorphometricsCalculator": {
        "in_transects": _make_doc(
            "Transects polyline feature class from Tool 2.1 or Tool 2.2.",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Provides transect origin and unit ray vectors along which centerline and width timeseries are projected.",
            "in_transects='River.gdb/river_change_statistics'",
        ),
        "in_intersects": _make_doc(
            "Multi-epoch bankline intersection points from Tool 2.1.",
            "GPFeatureLayer (Point / Multipoint).",
            "Required input",
            "Supplies multi-temporal Left and Right bank positions for curvature, velocity, and neck-cutoff calculations.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline from Tool 2.1.",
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
        "show_advanced_options": _make_doc(
            "Reveals width-normalized (W-scaled) morphometric smoothing, window, and multi-hit options.",
            "GPBoolean (True / False).",
            "False",
            "Keeps standard runs dimensionless across small creeks and mega-rivers; enable to customize W-scaled windows.",
            "show_advanced_options=False",
        ),
        "curvature_smooth_window_w": _make_doc(
            "Centerline Gaussian smoothing window expressed in channel-width multiples (x W) before curvature estimation.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "1.0",
            "Suppresses pixel-staircase curvature noise without oversmoothing tight meander bends.",
            "curvature_smooth_window_w=1.0",
        ),
        "sinuosity_window_w": _make_doc(
            "Rolling reach arc window (in multiples of mean width W) for local reach sinuosity.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "10.0",
            "Shorter windows isolate individual bend sinuosity; longer windows capture multi-bend valley sinuosity.",
            "sinuosity_window_w=10.0",
        ),
        "spatial_var_window_w": _make_doc(
            "Rolling spatial neighborhood half-window (in multiples of W) for spatial migration variability metrics.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "5.0",
            "Controls local smoothing and upstream lag reach extent in spatial variability statistics.",
            "spatial_var_window_w=5.0",
        ),
        "neck_min_arc_w": _make_doc(
            "Minimum along-channel arc separation (in multiples of W) before two nearby points qualify as a meander neck.",
            "GPDouble > 0.0 (enabled when show_advanced_options is True).",
            "4.0",
            "Prevents adjacent stations on the same gentle bend from triggering false neck-cutoff proximity alerts.",
            "neck_min_arc_w=4.0",
        ),
        "multi_hit_policy": _make_doc(
            "Deterministic tie-breaking policy when transects intersect convoluted loops more than once per epoch.",
            "ValueList GPString: continuity | outer_envelope (enabled when show_advanced_options is True).",
            "continuity",
            "Keeps centerline & width trajectories smooth across sharp meander bends.",
            "multi_hit_policy='continuity'",
        ),
        "default_uncy_m": _make_doc(
            "Fallback positional uncertainty (meters) used when intersection points do not carry an explicit Uncy column.",
            "GPDouble >= 0.0 meters (enabled when show_advanced_options is True).",
            "10.0",
            "Sets baseline uncertainty estimates used in morphodynamic signal-to-noise checks.",
            "default_uncy_m=10.0",
        ),
    },
    "ChannelDynamicsCalculator": {
        "in_transects": _make_doc(
            "Transects feature class containing NBM_<period>_L_m / R_m fields (and optionally Tool 2.3 morphometrics).",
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
        "show_advanced_options": _make_doc(
            "Reveals optional intersection inputs for physical LoD uncertainty and custom JSON regime thresholds.",
            "GPBoolean (True / False).",
            "False",
            "Keeps standard runs streamlined; enable to attach an intersection layer for empirical LoD or customize dynamics thresholds.",
            "show_advanced_options=False",
        ),
        "in_intersects": _make_doc(
            "Optional intersection points layer used to compute physical epoch-pair Level of Detection (LoD) from Uncy fields.",
            "GPFeatureLayer (Point / Multipoint, enabled when show_advanced_options is True).",
            "None (optional)",
            "Replaces fallback LoD assumptions with sensor/epoch-specific propagated uncertainty when present.",
            "in_intersects='River.gdb/intersects'",
        ),
        "date_field": _make_doc(
            "Date/year attribute column in the optional intersection points layer.",
            "GPString (auto-populated ValueList, enabled when show_advanced_options is True).",
            "DSAS_date",
            "Matches intersection epoch timestamps to NBM period columns for LoD propagation.",
            "date_field='Year'",
        ),
        "dynamics_config": _make_doc(
            "Optional JSON object string overriding dimensionless dynamics thresholds (e.g. w_change_norm_thr, high_rate_w_yr, hickin_rc_w_min).",
            "GPString containing valid JSON object {...} (enabled when show_advanced_options is True).",
            "None (uses physical Version 1 defaults)",
            "Allows calibration of width-normalized fluvial regime and hazard cutoffs without editing source code.",
            'dynamics_config=\'{"high_rate_w_yr": 0.05}\'',
        ),
    },
    "RiverMigrationForecaster": {
        "in_transects": _make_doc(
            "Morphometrically enriched transects feature class from Tool 2.3.",
            "GPFeatureLayer (Polyline, Projected CRS).",
            "Required input",
            "Supplies the physical predictors (curvature, Hickin Rc/W, spatial lags, neck ratio) for ML training.",
            "in_transects='River.gdb/river_transects_morphometrics'",
        ),
        "in_intersects": _make_doc(
            "Multi-temporal intersection points feature class from Tool 2.1.",
            "GPFeatureLayer (Point / Multipoint).",
            "Required input",
            "Supplies historical centerline and width transitions (t1 -> t2) for training and hindcast validation.",
            "in_intersects='River.gdb/intersects'",
        ),
        "in_baseline": _make_doc(
            "Reference baseline polyline from Tool 2.1.",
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
            "Controls which future horizon polylines, channel polygons, and calibrated uncertainty corridors are generated.",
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
            "Optional output polygon feature class for calibrated 68%/95% uncertainty envelopes and MultiTier_Risk_Zoning.",
            "DEFeatureClass (Polygon).",
            "None (optional)",
            "Delineates statutory planning setback limits calibrated via Conformal Quantile (CQR) or diffusive EKF/Empirical propagation across horizons.",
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
        "show_advanced_options": _make_doc(
            "Reveals advanced modeling controls for strict causal feature computation and channel width floor clamping.",
            "GPBoolean (True / False).",
            "False",
            "Keeps standard forecast runs uncluttered; enable to customize causal predictor isolation or minimum width floor.",
            "show_advanced_options=False",
        ),
        "strict_causal_features": _make_doc(
            "Recomputes morphometric predictors strictly up to t1 for every (t1 -> t2) training interval.",
            "GPBoolean (True / False, enabled when show_advanced_options is True).",
            "True",
            "Eliminates temporal look-ahead leakage in multi-epoch hindcasts (enabled by default in Version 1).",
            "strict_causal_features=True",
        ),
        "min_width_m": _make_doc(
            "Optional explicit minimum forecasted channel width floor (meters). Leave blank or 0 to auto-scale cleanly from observed P5 width * min_width_ratio.",
            "GPDouble >= 0.0 meters or empty/None (enabled when show_advanced_options is True).",
            "None (auto-scaled via min_width_ratio)",
            "Prevents unrealistic channel collapse or degenerate polygons across any stream scale without imposing a fixed 100 m floor on small rivers.",
            "min_width_m=None",
        ),
        "min_width_ratio": _make_doc(
            "Dimensionless fraction of the 5th-percentile historical channel width used as the dynamic width floor when min_width_m is empty or 0.",
            "GPDouble in (0.0, 1.0) (enabled when show_advanced_options is True).",
            "0.10",
            "Maintains scale-invariance across narrow creeks and mega-rivers while preventing width inversion.",
            "min_width_ratio=0.10",
        ),
        "uncertainty_method": _make_doc(
            "Method used to calibrate predictive 68% and 95% forecast uncertainty corridors.",
            "ValueList GPString: Conformal Quantile (CQR) | EKF Hybrid | Kalman / Empirical (enabled when show_advanced_options is True).",
            "Conformal Quantile (CQR)",
            "Conformal Quantile (CQR) yields calibrated spatio-temporal cross-validated prediction intervals; EKF Hybrid couples Kalman covariance with conformal scaling; Kalman / Empirical uses unclipped diffusive residual bands.",
            "uncertainty_method='Conformal Quantile (CQR)'",
        ),
        "spatial_cv_folds": _make_doc(
            "Number of contiguous along-reach spatial cross-validation folds with buffer guards for CQR calibration and unbiased spatial evaluation.",
            "GPLong >= 2 (enabled when show_advanced_options is True).",
            "5",
            "Controls spatial generalization granularity and out-of-fold conformal residual calibration.",
            "spatial_cv_folds=5",
        ),
        "spatial_buffer_transects": _make_doc(
            "Number of buffer transects excluded on each side of a spatial CV block boundary to prevent along-reach spatial autocorrelation leakage.",
            "GPLong >= 0 (enabled when show_advanced_options is True).",
            "5",
            "Larger buffer guards enforce stricter spatial independence in Spatial_Block_CV and SpatioTemporal_Block_CV.",
            "spatial_buffer_transects=5",
        ),
        "include_extended_models": _make_doc(
            "Includes additional benchmark model variants alongside the 6 core comparative models during hindcast evaluation.",
            "GPBoolean (True / False, enabled when show_advanced_options is True).",
            "False",
            "Expands the comparative benchmark table when evaluating alternative learners at modest extra runtime.",
            "include_extended_models=False",
        ),
        "sample_weight_mode": _make_doc(
            "Weighting scheme applied to multi-epoch training intervals (t1 -> t2).",
            "ValueList GPString: inverse_dt_overlap | inverse_dt | uniform (enabled when show_advanced_options is True).",
            "inverse_dt_overlap",
            "inverse_dt_overlap down-weights overlapping multi-period pairs and unequal interval lengths to prevent sample double-counting.",
            "sample_weight_mode='inverse_dt_overlap'",
        ),
        "use_log_width": _make_doc(
            "Models channel width evolution in log-space (log(w2 / w1)) to preserve strictly positive, multiplicative scaling.",
            "GPBoolean (True / False, enabled when show_advanced_options is True).",
            "True",
            "Guarantees positive width predictions across heterogeneous reach widths and prevents linear overshoot.",
            "use_log_width=True",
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


def build_master_toolbox_xml(tool_count: int = 7) -> str:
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
        "RiverAnalysisTools: 3-Part River Extraction, Morphometric Analysis & Migration Forecasting Toolbox"
    )
    ET.SubElement(data_id_info, "idPurp").text = (
        "Unified ArcGIS Pro 3.x+ toolbox, headless CLI, and zero-ArcPy `river_analysis` Python library organized "
        "into 3 Parts and 7 Tools: Part 1 extracts river polygons, banklines, and centerlines from Sentinel-2 & Landsat "
        "using a user guide polyline; Part 2 quantifies historical bank change and 29-field morphometrics; "
        "Part 3 forecasts future channel migration and compiles publication summaries."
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
