# -*- coding: utf-8 -*-
"""
export_intermediate_layers.py

Exports all intermediate spatial representations from raster-to-polygon conversion
to final banklines, along with exact spatial difference layers between consecutive steps:

INTERMEDIATE LAYERS:
  Step1_Raw_Water_Polygons            - Direct polygonization of water mask rasters
  Step2_Reach_Span_Filtered           - Channel polygons filtered by longitudinal corridor span (holes preserved)
  Step3_HoleFilled_Channel_Polygons   - Hole-filled wetted channel polygons with interior island/sandbar holes filled
  Step4_Unified_Corridor_Envelope     - Fused 2,010 km continuous envelope with 120m thalweg bridging ribbon
  Step5_Pruned_Channel_Envelope       - Solid corridor envelope after Tier 4 tributary stub & spike pruning
  Step6_Raw_Centerline                - Unsmoothed Medial Axis Voronoi Centerline
  Step6_Raw_Left_Bank                 - Unsmoothed Left Bankline (Jordan curve boundary split)
  Step6_Raw_Right_Bank                - Unsmoothed Right Bankline (Jordan curve boundary split)
  Step7_Trimmed_Centerline            - Centerline after 1.0 km terminal end-cap trimming
  Step7_Trimmed_Left_Bank             - Left Bank after 1.0 km terminal end-cap trimming
  Step7_Trimmed_Right_Bank            - Right Bank after 1.0 km terminal end-cap trimming
  Step8_Pruned_Left_Bank              - Left Bank after dead-end cul-de-sac & hairpin loop pruning
  Step8_Pruned_Right_Bank             - Right Bank after dead-end cul-de-sac & hairpin loop pruning
  Step9_Final_Smoothed_LB             - Final smoothed Left Bank (Douglas-Peucker + Chaikin)
  Step9_Final_Smoothed_RB             - Final smoothed Right Bank (Douglas-Peucker + Chaikin)
  Step9_Final_Smoothed_Centerline     - Final smoothed Centerline

SPATIAL DIFFERENCE LAYERS:
  Diff1_Discarded_OffChannel_Ponds    - (Step 1 - Step 2) Discarded off-channel ponds, oxbows, tanks
  Diff2_Filled_Islands_and_Sandbars   - (Step 3 - Step 2) Mid-channel islands and sandbars filled
  Diff3_Corridor_Bridge_Connectors    - (Step 4 - Step 3) Connectors bridging dry reaches, sandbars & barrages
  Diff4_Pruned_Lateral_Stubs          - (Step 4 - Step 5) Lateral agricultural ditches & spurs pruned
  Diff5_Trimmed_Terminal_EndCaps      - (Step 6 - Step 7) 1.0 km trimmed entrance & exit caps
  Diff6_Snipped_Hairpin_Loops_LB      - (Step 7 - Step 8) Exact snipped cul-de-sacs on Left Bank
  Diff6_Snipped_Hairpin_Loops_RB      - (Step 7 - Step 8) Exact snipped cul-de-sacs on Right Bank
  Diff7_Smoothing_Deviation_LB        - (Step 8 vs 9) Smoothing deviation heatmap ribbon for Left Bank
  Diff7_Smoothing_Deviation_RB        - (Step 8 vs 9) Smoothing deviation heatmap ribbon for Right Bank

Target GDB: Ganga_Intermediates.gdb
"""

import os
import sys
import json
import math
import time
import datetime
from typing import Dict, List, Tuple, Any, Optional, Union

import arcpy
import pyproj
import numpy as np
from osgeo import gdal
from shapely.geometry import Polygon, MultiPolygon, LineString, MultiLineString, Point, box, shape
from shapely.ops import transform, unary_union, substring
from shapely.strtree import STRtree
from shapely import wkt
import shapely

# Add scripts/arcpy_engines directory to path
script_dir = os.path.dirname(os.path.abspath(__file__))
_engines_dir = os.path.join(os.path.dirname(script_dir), "arcpy_engines")
for _p in (_engines_dir, script_dir):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from RiverBodyExtractor import (
    tier1_bottleneck_pruning,
    tier2_reach_span_filter,
    tier3_eradicate_holes,
    bridge_channel_gaps,
    tier4_prune_tributary_stubs,
    close_channel_belt_envelope,
    slice_distributary_mouths,
    derive_banklines_transverse_cross_sections,
    split_banks_from_polygon,
    tier5_trim_end_caps,
    prune_dimensionless_confluence_loops,
    prune_macro_paleochannel_loops,
    enforce_streamline_momentum_bankline,
    prune_dry_tentacle_spikes,
    snap_bankline_to_outer_wet_boundary,
    get_corridor_half_width,
    get_max_braid_proximity,
    get_max_braid_gap,
    get_max_braid_dist_from_guide,
    get_macro_loop_departure_ceiling,
    build_adaptive_corridor_polygon,
    smooth_bankline_two_step,
    enforce_non_crossing_banks,
    untangle_bankline_self_intersections,
    ensure_feature_class,
    log_msg,
    REACH_TABLE,
    ReachDefinition,
    get_reach_config,
    VALIDATION_MODE
)
from DEMManager import fetch_or_load_dem
from TopographicConstraint import build_topographic_barrier_polygon, detect_valley_confinement


def extract_polygons_from_raster(
    raster_path: str,
    min_area_m2: float = 10000.0,
    to_metric_transform: Any = None,
    kernel_radius: int = 2
) -> List[Polygon]:
    """
    Direct single-pass polygonization of a water mask GeoTIFF.
    If kernel_radius > 0 (default 2 = 20m disk element / 40m neck width), applies Tier 1 morphological
    bottleneck pruning (opening) to sever single-pixel agricultural ditch contacts before vectorization.
    """
    target_raster = raster_path
    if kernel_radius > 0:
        clean_tif = raster_path.replace(".tif", f"_clean_r{kernel_radius}.tif")
        if not os.path.exists(clean_tif) or os.path.getmtime(clean_tif) < os.path.getmtime(raster_path):
            ds = gdal.Open(raster_path)
            gt = ds.GetGeoTransform()
            proj = ds.GetProjection()
            arr = ds.GetRasterBand(1).ReadAsArray()
            clean_arr = tier1_bottleneck_pruning(arr, kernel_radius=kernel_radius, min_neck_width_m=40.0 if kernel_radius == 2 else None)
            driver = gdal.GetDriverByName("GTiff")
            out_ds = driver.Create(clean_tif, ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte, options=["COMPRESS=LZW"])
            out_ds.SetGeoTransform(gt)
            out_ds.SetProjection(proj)
            out_ds.GetRasterBand(1).WriteArray(clean_arr)
            out_ds.FlushCache()
            out_ds = None
            ds = None
        target_raster = clean_tif


    temp_fc = f"in_memory/poly_raw_{os.getpid()}_{int(time.time()*1000)%100000}"
    if arcpy.Exists(temp_fc):
        arcpy.management.Delete(temp_fc)

    arcpy.conversion.RasterToPolygon(target_raster, temp_fc, "SIMPLIFY", "Value")

    polys = []
    with arcpy.da.SearchCursor(temp_fc, ["gridcode", "SHAPE@"]) as cur:
        for row in cur:
            if row[0] == 1:
                geom = row[1]
                try:
                    s_poly = shape(geom.__geo_interface__)
                except Exception:
                    try:
                        s_poly = wkt.loads(geom.WKT)
                    except Exception:
                        s_poly = None
                if s_poly is None or s_poly.is_empty:
                    continue
                if to_metric_transform:
                    s_poly = transform(to_metric_transform, s_poly)
                if not s_poly.is_valid:
                    s_poly = shapely.make_valid(s_poly)
                if isinstance(s_poly, Polygon):
                    if s_poly.area >= min_area_m2:
                        polys.append(s_poly)
                elif hasattr(s_poly, "geoms"):
                    for sub_p in s_poly.geoms:
                        if isinstance(sub_p, Polygon) and sub_p.area >= min_area_m2:
                            polys.append(sub_p)

    if arcpy.Exists(temp_fc):
        try:
            arcpy.management.Delete(temp_fc)
        except Exception:
            pass

    return polys


def prune_hairpin_loops_with_diff(
    line: LineString,
    max_neck_width: float = 250.0,
    min_loop_length: float = 400.0,
    max_loop_length: float = 5000.0,
    opposite_bank: Optional[LineString] = None,
    mountain_barrier: Optional[Union[Polygon, MultiPolygon]] = None,
    guide_line: Optional[LineString] = None
) -> Tuple[LineString, List[Dict[str, Any]]]:
    """
    Detects and prunes dead-end cul-de-sac chutes and hairpin loops,
    and returns both the cleaned line and the list of exact snipped loops.
    Limits loop length to max_loop_length (5.0 km) to prevent snipping major anastomosing channels.
    Prevents shortcuts from ever intersecting the opposite bankline.
    """
    if line is None or line.is_empty:
        return line, []

    simp = line.simplify(10.0, preserve_topology=True)
    coords = list(simp.coords)
    n = len(coords)
    if n < 4:
        return line, []

    dists = [0.0]
    for i in range(1, n):
        dists.append(dists[-1] + math.hypot(coords[i][0] - coords[i-1][0], coords[i][1] - coords[i-1][1]))

    segments = [LineString([coords[i], coords[i+1]]) for i in range(n-1)]
    try:
        tree = STRtree(segments)
    except Exception:
        return line, []

    i = 0
    cleaned_coords = []
    snipped_loops = []
    while i < n:
        cleaned_coords.append(coords[i])
        if i >= n - 2:
            i += 1
            continue

        seg_i = segments[i]
        minx, miny, maxx, maxy = seg_i.bounds
        query_box = box(minx - max_neck_width, miny - max_neck_width, maxx + max_neck_width, maxy + max_neck_width)
        candidate_indices = tree.query(query_box)

        best_j = -1
        max_loop = 0
        best_neck = 0.0
        for j in candidate_indices:
            if j > i + 3:
                loop_len = dists[j] - dists[i]
                if min_loop_length <= loop_len <= max_loop_length:
                    # In mountain gorge (< 80 km), bedrock meander loops are sacred and must not be snipped
                    if guide_line is not None and float(guide_line.project(Point(coords[i]))) < 80000.0:
                        continue
                    neck_d = seg_i.distance(segments[j])
                    if neck_d <= max_neck_width:
                        shortcut = LineString([coords[i], coords[j]])
                        s_box = box(*shortcut.bounds)
                        crosses_other = False
                        for k in tree.query(s_box):
                            if k < i - 1 or k > j + 1:
                                if shortcut.crosses(segments[k]):
                                    crosses_other = True
                                    break
                        if not crosses_other:
                            if opposite_bank is not None and (shortcut.crosses(opposite_bank) or shortcut.intersects(opposite_bank)):
                                continue
                            if mountain_barrier is not None and not mountain_barrier.is_empty:
                                if shortcut.intersects(mountain_barrier):
                                    continue
                            if loop_len > max_loop:
                                max_loop = loop_len
                                best_j = j
                                best_neck = neck_d
        if best_j != -1:
            loop_geom = LineString(coords[i:best_j+1])
            snipped_loops.append({
                "geom": loop_geom,
                "length_m": round(max_loop, 1),
                "neck_width_m": round(best_neck, 1)
            })
            i = best_j
        else:
            i += 1

    res = LineString(cleaned_coords)
    # Sanitize any acute pinch crossings created by boundary corner turns
    coords_res = list(res.coords)
    n_res = len(coords_res)
    cleaned_res = []
    k = 0
    while k < n_res:
        cleaned_res.append(coords_res[k])
        if k + 3 < n_res:
            s1 = LineString([coords_res[k], coords_res[k+1]])
            s2 = LineString([coords_res[k+2], coords_res[k+3]])
            if s1.crosses(s2):
                cleaned_res.append(coords_res[k+3])
                k += 4
                continue
        k += 1
    res = LineString(cleaned_res)
    if not res.is_simple:
        res = res.simplify(5.0, preserve_topology=True)
    return res, snipped_loops


def run_intermediate_export(
    guide_fc: str = None,
    tiles_dir: str = None,
    out_gdb: str = None,
    start_step: int = 1,
    sync_target: str = "intermediate1"
):
    """Generates and exports all intermediate and difference layers to Ganga_Intermediates.gdb."""
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if guide_fc is None:
        guide_fc = os.path.join(repo_root, "Ganga.gdb", "Ganga_Centerline_Simplified")
    if tiles_dir is None:
        tiles_dir = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles")
    if out_gdb is None:
        out_gdb = os.path.join(repo_root, "Ganga_Intermediates.gdb")
    ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
    t_start = time.time()
    log_msg("=" * 85)
    log_msg("GANGA INTERMEDIATE & SPATIAL DIFFERENCE LAYERS GENERATOR")
    log_msg(f"Guide Centerline: {guide_fc}")
    log_msg(f"Target GDB:       {out_gdb}")
    log_msg("=" * 85)

    arcpy.env.overwriteOutput = True
    sr_3857 = arcpy.SpatialReference(3857)

    # 1. Create Target Geodatabase
    gdb_dir = os.path.dirname(out_gdb)
    gdb_name = os.path.basename(out_gdb)
    if not arcpy.Exists(out_gdb):
        arcpy.management.CreateFileGDB(gdb_dir, gdb_name)
        log_msg(f"Created dedicated Geodatabase: {out_gdb}")
    else:
        log_msg(f"Using existing Geodatabase: {out_gdb}")

    # 2. Load River Guide Polyline
    guide_pts = []
    with arcpy.da.SearchCursor(guide_fc, ["SHAPE@"]) as cur:
        for row in cur:
            for part in row[0]:
                for p in part:
                    if p:
                        guide_pts.append((p.X, p.Y))
            break
    guide_line_3857 = LineString(guide_pts)
    total_km = guide_line_3857.length / 1000.0
    log_msg(f"Ganga Guide Centerline loaded: Total Length = {total_km:.2f} km")

    to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform

    # 3. Discover Mosaicked Water Mask GeoTIFFs
    batches = [
        (1, 10), (10, 19), (19, 28), (28, 37), (37, 46),
        (46, 55), (55, 64), (64, 73), (73, 82), (82, 88)
    ]
    tile_size_km = 25.0
    overlap_km = 2.0

    # 4. Setup Intermediate Feature Classes
    fc_s1 = ensure_feature_class(out_gdb, "Step1_Raw_Water_Polygons", "POLYGON", sr_3857, [("Batch", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    fc_s2 = ensure_feature_class(out_gdb, "Step2_Reach_Span_Filtered", "POLYGON", sr_3857, [("Batch", "TEXT"), ("Area_km2", "DOUBLE"), ("Span_m", "DOUBLE"), ("Description", "TEXT")])
    fc_s3 = ensure_feature_class(out_gdb, "Step3_HoleFilled_Channel_Polygons", "POLYGON", sr_3857, [("Batch", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    fc_s4 = ensure_feature_class(out_gdb, "Step4_Unified_Corridor_Envelope", "POLYGON", sr_3857, [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    fc_s4b = ensure_feature_class(out_gdb, "Step4b_Topographic_Barrier", "POLYGON", sr_3857, [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    fc_s4c = ensure_feature_class(out_gdb, "Step4c_Identified_Canals_and_Tributaries", "POLYGON", sr_3857, [("Bank", "TEXT"), ("Length_km", "DOUBLE"), ("Mouth_m", "DOUBLE"), ("DeltaGuide_m", "DOUBLE"), ("Xi", "DOUBLE"), ("Eta", "DOUBLE"), ("Description", "TEXT")])
    fc_s5 = ensure_feature_class(out_gdb, "Step5_Pruned_Channel_Envelope", "POLYGON", sr_3857, [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    
    fc_s6_c  = ensure_feature_class(out_gdb, "Step6_Raw_Centerline", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s6_lb = ensure_feature_class(out_gdb, "Step6_Raw_Left_Bank", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s6_rb = ensure_feature_class(out_gdb, "Step6_Raw_Right_Bank", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])

    fc_s7_c  = ensure_feature_class(out_gdb, "Step7_Trimmed_Centerline", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s7_lb = ensure_feature_class(out_gdb, "Step7_Trimmed_Left_Bank", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s7_rb = ensure_feature_class(out_gdb, "Step7_Trimmed_Right_Bank", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])

    fc_s8_lb = ensure_feature_class(out_gdb, "Step8_Pruned_Left_Bank", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s8_rb = ensure_feature_class(out_gdb, "Step8_Pruned_Right_Bank", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])

    fc_s9_lb = ensure_feature_class(out_gdb, "Step9_Final_Smoothed_LB", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s9_rb = ensure_feature_class(out_gdb, "Step9_Final_Smoothed_RB", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])
    fc_s9_c  = ensure_feature_class(out_gdb, "Step9_Final_Smoothed_Centerline", "POLYLINE", sr_3857, [("Name", "TEXT"), ("Length_km", "DOUBLE"), ("Description", "TEXT")])

    # Setup Spatial Difference Feature Classes
    fc_d1 = ensure_feature_class(out_gdb, "Diff1_Discarded_OffChannel_Ponds", "POLYGON", sr_3857, [("Batch", "TEXT"), ("Area_km2", "DOUBLE"), ("Reason", "TEXT")])
    fc_d2 = ensure_feature_class(out_gdb, "Diff2_Filled_Islands_and_Sandbars", "POLYGON", sr_3857, [("Batch", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    fc_d3 = ensure_feature_class(out_gdb, "Diff3_Corridor_Bridge_Connectors", "POLYGON", sr_3857, [
        ("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT"),
        ("Is_Synthetic", "SHORT"), ("Connector_Type", "TEXT"),
        ("Station_Start_m", "DOUBLE"), ("Station_End_m", "DOUBLE"), ("Gap_Length_m", "DOUBLE")
    ])
    fc_d4 = ensure_feature_class(out_gdb, "Diff4_Pruned_Lateral_Stubs", "POLYGON", sr_3857, [("Name", "TEXT"), ("Area_km2", "DOUBLE"), ("Description", "TEXT")])
    fc_d5 = ensure_feature_class(out_gdb, "Diff5_Trimmed_Terminal_EndCaps", "POLYLINE", sr_3857, [("Feature_Name", "TEXT"), ("End_Type", "TEXT"), ("Length_m", "DOUBLE")])
    fc_d6_lb = ensure_feature_class(out_gdb, "Diff6_Snipped_Hairpin_Loops_LB", "POLYLINE", sr_3857, [("Bank", "TEXT"), ("Loop_Length_m", "DOUBLE"), ("Neck_Width_m", "DOUBLE"), ("Description", "TEXT")])
    fc_d6_rb = ensure_feature_class(out_gdb, "Diff6_Snipped_Hairpin_Loops_RB", "POLYLINE", sr_3857, [("Bank", "TEXT"), ("Loop_Length_m", "DOUBLE"), ("Neck_Width_m", "DOUBLE"), ("Description", "TEXT")])
    fc_d7_lb = ensure_feature_class(out_gdb, "Diff7_Smoothing_Deviation_LB", "POLYGON", sr_3857, [("Bank", "TEXT"), ("Area_m2", "DOUBLE"), ("Description", "TEXT")])
    fc_d7_rb = ensure_feature_class(out_gdb, "Diff7_Smoothing_Deviation_RB", "POLYGON", sr_3857, [("Bank", "TEXT"), ("Area_m2", "DOUBLE"), ("Description", "TEXT")])
    loop_fields = [("Bank", "TEXT"), ("Length_km", "DOUBLE"), ("Mouth_m", "DOUBLE"), ("DeltaGuide_m", "DOUBLE"), ("Xi", "DOUBLE"), ("Eta", "DOUBLE"), ("Description", "TEXT")]
    fc_d8_lb = ensure_feature_class(out_gdb, "Diff8_Pruned_Tributary_Canal_Loops_LB", "POLYLINE", sr_3857, loop_fields)
    fc_d8_rb = ensure_feature_class(out_gdb, "Diff8_Pruned_Tributary_Canal_Loops_RB", "POLYLINE", sr_3857, loop_fields)

    # Clear target feature classes before writing
    if start_step <= 1:
        fcs_to_clear = [
            fc_s1, fc_s2, fc_s3, fc_s4, fc_s4c, fc_s5,
            fc_s6_c, fc_s6_lb, fc_s6_rb,
            fc_s7_c, fc_s7_lb, fc_s7_rb,
            fc_s8_lb, fc_s8_rb,
            fc_s9_lb, fc_s9_rb, fc_s9_c,
            fc_d1, fc_d2, fc_d3, fc_d4, fc_d5, fc_d6_lb, fc_d6_rb, fc_d7_lb, fc_d7_rb,
            fc_d8_lb, fc_d8_rb
        ]
    elif start_step <= 2:
        fcs_to_clear = [
            fc_s2, fc_s3, fc_s4, fc_s4c, fc_s5,
            fc_s6_c, fc_s6_lb, fc_s6_rb,
            fc_s7_c, fc_s7_lb, fc_s7_rb,
            fc_s8_lb, fc_s8_rb,
            fc_s9_lb, fc_s9_rb, fc_s9_c,
            fc_d1, fc_d2, fc_d3, fc_d4, fc_d5, fc_d6_lb, fc_d6_rb, fc_d7_lb, fc_d7_rb,
            fc_d8_lb, fc_d8_rb
        ]
    elif start_step <= 4:
        fcs_to_clear = [
            fc_s4, fc_s4c, fc_s5,
            fc_s6_c, fc_s6_lb, fc_s6_rb,
            fc_s7_c, fc_s7_lb, fc_s7_rb,
            fc_s8_lb, fc_s8_rb,
            fc_s9_lb, fc_s9_rb, fc_s9_c,
            fc_d3, fc_d4, fc_d5, fc_d6_lb, fc_d6_rb, fc_d7_lb, fc_d7_rb,
            fc_d8_lb, fc_d8_rb
        ]
    elif start_step == 9:
        fcs_to_clear = [
            fc_s9_lb, fc_s9_rb, fc_s9_c,
            fc_d7_lb, fc_d7_rb
        ]
    else:
        fcs_to_clear = [
            fc_s4c, fc_s5,
            fc_s6_c, fc_s6_lb, fc_s6_rb,
            fc_s7_c, fc_s7_lb, fc_s7_rb,
            fc_s8_lb, fc_s8_rb,
            fc_s9_lb, fc_s9_rb, fc_s9_c,
            fc_d4, fc_d5, fc_d6_lb, fc_d6_rb, fc_d7_lb, fc_d7_rb,
            fc_d8_lb, fc_d8_rb
        ]

    for fc in fcs_to_clear:
        with arcpy.da.UpdateCursor(fc, ["OID@"]) as u_cur:
            for _ in u_cur:
                u_cur.deleteRow()

    log_msg(f"Cleared {len(fcs_to_clear)} target feature classes for start_step={start_step}.")

    if start_step <= 2:
        # 5. Process Each Reach Batch
        all_s1_rows = []
        all_s2_rows = []
        all_s3_rows = []
        all_d2_rows = []
        all_s3_polys = []
        all_kept_polys = []
        candidate_discarded = []

        # If resuming from Step 2, load existing Step 1 raw polygons by batch
        s1_by_batch = {}
        if start_step == 2 and arcpy.Exists(fc_s1) and int(arcpy.management.GetCount(fc_s1)[0]) > 0:
            log_msg("Loading Step 1 raw vectorized polygons from existing GDB layer...")
            with arcpy.da.SearchCursor(fc_s1, ["SHAPE@", "Batch"]) as cur:
                for row in cur:
                    g = shape(row[0].__geo_interface__)
                    b_lbl = row[1]
                    s1_by_batch.setdefault(b_lbl, []).append(g)

        log_msg(f"\n--- Processing 10 Reach Batches (start_step={start_step}) ---")
        for b_idx, (b_start, b_end) in enumerate(batches, 1):
            batch_label = f"Tiles_{b_start}_to_{b_end}"
            b_s_start = (b_start - 1) * (tile_size_km - overlap_km) * 1000.0
            b_s_end = min(guide_line_3857.length, b_end * (tile_size_km - overlap_km) * 1000.0 + overlap_km * 1000.0)
            b_sub_guide = substring(guide_line_3857, b_s_start, b_s_end)

            if start_step <= 1:
                mosaic_path = os.path.join(tiles_dir, f"mosaicked_water_mask_tiles_{b_start}_to_{b_end}.tif")
                if not os.path.exists(mosaic_path):
                    log_msg(f"Warning: Mosaic {mosaic_path} not found. Skipping batch.", "WARNING")
                    continue
                # Step 1: Raw Vectorized Polygons (direct from water mask raster with Level 1 opening)
                b_raw_polys = extract_polygons_from_raster(mosaic_path, min_area_m2=10000.0, to_metric_transform=to_3857, kernel_radius=2)
                for p in b_raw_polys:
                    all_s1_rows.append((p.wkb, batch_label, round(p.area / 1e6, 4), "Raw vectorized water polygon directly from Sentinel-2 MNDWI mask"))

                # Cross-Resolution Fusion: Ingest Landsat Infill Patches for cloud voids
                landsat_fc = os.path.join(ganga_gdb, "Ganga_2022_Landsat_Infill_Patches")
                if arcpy.Exists(landsat_fc):
                    infill_cnt = 0
                    with arcpy.da.SearchCursor(landsat_fc, ["SHAPE@"]) as l_cur:
                        for l_row in l_cur:
                            lp = shape(l_row[0].__geo_interface__)
                            s_lp = guide_line_3857.project(lp.centroid)
                            if b_s_start <= s_lp < b_s_end and lp.area >= 10000.0:
                                b_raw_polys.append(lp)
                                all_s1_rows.append((lp.wkb, batch_label, round(lp.area / 1e6, 4), "Infilled water polygon from Landsat 8/9 Collection-2 (cloud QA void)"))
                                infill_cnt += 1
                    if infill_cnt > 0:
                        log_msg(f"Batch {batch_label}: Incorporated {infill_cnt} Landsat cloud-infill water patches.")
            else:
                b_raw_polys = s1_by_batch.get(batch_label, [])

            # Step 2: Wetted Channel Network & Reach Span Filter (ZERO BUFFER ANALYSIS)
            # Evaluates natural water polygons directly without arbitrary centerline buffer clipping
            b_clean_polys = []
            for p in b_raw_polys:
                if p.is_empty:
                    continue
                if isinstance(p, MultiPolygon):
                    b_clean_polys.extend([g for g in p.geoms if isinstance(g, Polygon) and not g.is_empty])
                elif isinstance(p, Polygon):
                    b_clean_polys.append(p)

            b_kept = []
            b_discarded = []

            # Identify primary river mainstem in this batch
            # Mountain Gorge: All channel segments within gorge (<= 80km) within 250m of guide line
            # Alluvial: substantial channels intersecting guide line (span >= 500m or area >= 75,000 m2)
            #           or within corridor (span >= 800m or area >= 150,000 m2)
            intersecting_substantial = []
            for p in b_clean_polys:
                coords = list(p.exterior.coords) if hasattr(p, "exterior") else []
                step = max(1, len(coords) // 50)
                st = [b_sub_guide.project(Point(pt)) for pt in coords[::step]]
                p_span = (max(st) - min(st)) if st else 0.0
                s_poly_centroid = guide_line_3857.project(p.centroid)
                lat_dist_centroid = guide_line_3857.distance(p.centroid)
                w_ceiling = get_corridor_half_width(s_poly_centroid)

                if s_poly_centroid <= 80000.0:
                    if p.intersects(b_sub_guide) or lat_dist_centroid <= 250.0:
                        intersecting_substantial.append(p)
                else:
                    if (p.intersects(b_sub_guide) or b_sub_guide.distance(p) <= 100.0) and (p_span >= 300.0 or p.area >= 50_000.0):
                        intersecting_substantial.append(p)

            if intersecting_substantial:
                primary_water = unary_union(intersecting_substantial)
            elif b_clean_polys:
                primary_water = max(b_clean_polys, key=lambda p: p.area)
            else:
                primary_water = None

            for p in b_clean_polys:
                if p.area < 10000.0:
                    continue

                coords = list(p.exterior.coords) if hasattr(p, "exterior") else []
                step = max(1, len(coords) // 50)
                st = [b_sub_guide.project(Point(pt)) for pt in coords[::step]]
                span = (max(st) - min(st)) if st else 0.0

                s_poly_centroid = guide_line_3857.project(p.centroid)
                w_ceiling = get_corridor_half_width(s_poly_centroid)
                lat_dist_centroid = guide_line_3857.distance(p.centroid)

                # 1. Mountain Gorge Reach (<= 80 km / Uttarakhand bedrock canyon):
                if s_poly_centroid <= 80000.0:
                    if p.intersects(guide_line_3857) or guide_line_3857.distance(p) <= 300.0:
                        b_kept.append((p, span))
                        continue
                    else:
                        b_discarded.append(p)
                        continue

                # 2. Primary River Mainstem: intersects guide line or immediately adjacent (<= 150m)
                # NEVER discard mainstem polygons based on centroid distance, as large serpentine meandering
                # reaches (>50 km long) have centroids that sit kilometers away from the centerline.
                if p.intersects(guide_line_3857) or guide_line_3857.distance(p) <= 150.0:
                    if span >= 250.0 or p.area >= 50_000.0:
                        b_kept.append((p, span))
                        continue

                # 3. Off-Corridor Discard for Secondary Features:
                # Any secondary feature whose closest point exceeds corridor ceiling is discarded
                if lat_dist_centroid > w_ceiling and guide_line_3857.distance(p) > (w_ceiling * 0.7):
                    b_discarded.append(p)
                    continue

                # 4. Braided Anabranches & Side Channels (MUST be hydrologically proximate to primary water):
                if primary_water is not None:
                    dist_to_primary = p.distance(primary_water)
                    # Strict proximity ceiling: prevents swallowing off-channel ponds and town reservoirs (from REACH_TABLE)
                    max_allowed_dist = get_reach_config(s_poly_centroid).step2_max_prox_m

                    p_char_width = (2.0 * p.area / p.length) if p.length > 0 else 0.0
                    p_elongation = p.length / max(1.0, p_char_width) if p_char_width > 0 else 0.0

                    if dist_to_primary <= max_allowed_dist and (span >= 250.0 or p.area >= 50_000.0):
                        # Reject narrow elongated artificial canals & ditches
                        if p_char_width < 35.0 and (p_elongation > 40.0 or p.length > 3000.0):
                            b_discarded.append(p)
                            continue
                        b_kept.append((p, span))
                        continue

                # 5. Off-Channel: isolated ponds, city tanks, and agricultural depressions far from the river
                b_discarded.append(p)


            if not b_kept and b_clean_polys:
                max_p = max(b_clean_polys, key=lambda p: p.area)
                b_kept = [(max_p, 500.0)]
                b_discarded = [p for p in b_clean_polys if p is not max_p]

            for p, span in b_kept:
                all_kept_polys.append((p, span, batch_label))
                all_s2_rows.append((p.wkb, batch_label, round(p.area / 1e6, 4), round(span, 1), "Filtered wetted channel polygon with interior island/sandbar holes preserved"))

            for p in b_discarded:
                candidate_discarded.append((p, batch_label))
    
            # Step 3: Hole-Filled Channel Polygons (Holes Filled) & Diff 2: Filled Islands
            num_islands = 0
            for p, _ in b_kept:
                solid_p = tier3_eradicate_holes(p, max_island_area_m2=1_000_000.0)
                all_s3_rows.append((solid_p.wkb, batch_label, round(solid_p.area / 1e6, 4), "Hole-filled wetted channel polygon with interior sandbars/islands <= 1 km2 eradicated"))
                all_s3_polys.append(solid_p)
    
                # Diff 2: Interior islands and sandbars (holes <= 1 km2 filled)
                for ring in p.interiors:
                    island_poly = Polygon(ring)
                    if 100.0 <= island_poly.area <= 1_000_000.0:
                        all_d2_rows.append((island_poly.wkb, batch_label, round(island_poly.area / 1e6, 4), "Mid-channel island, sandbar, or char absorbed into hole-filled channel polygon"))
                        num_islands += 1
    
            log_msg(f"  Batch [{b_idx}/10] {batch_label}: Step1={len(b_raw_polys)}, Step2={len(b_kept)}, Candidates Discarded={len(b_discarded)}, Diff2(Islands)={num_islands}")
    
        # Cross-Batch Deduplication for Diff 1 (Step 1 - Step 2)
        log_msg("\n--- Global Cross-Batch Deduplication for Diff 1 (Discarded Ponds) ---")
        s2_geoms = [p for p, _, _ in all_kept_polys]
        tree_s2 = STRtree(s2_geoms)
        from shapely.prepared import prep
        prep_s2 = [prep(p) for p in s2_geoms]
    
        truly_discarded_polys = []
        all_d1_rows = []
        overlap_dropped = 0
    
        for p, b_label in candidate_discarded:
            c_matches = tree_s2.query(p)
            is_channel = False
            for idx in c_matches:
                try:
                    if prep_s2[idx].intersects(p):
                        inter_a = p.intersection(s2_geoms[idx]).area
                        if inter_a > 100.0 or (p.area > 0 and inter_a / p.area > 0.05):
                            is_channel = True
                            break
                except Exception:
                    p_v = shapely.make_valid(p)
                    k_v = shapely.make_valid(s2_geoms[idx])
                    if p_v.intersects(k_v):
                        inter_a = p_v.intersection(k_v).area
                        if inter_a > 100.0 or (p_v.area > 0 and inter_a / p_v.area > 0.05):
                            is_channel = True
                            break
            if is_channel:
                overlap_dropped += 1
                continue
            truly_discarded_polys.append((p, b_label))
    
        log_msg(f"Excluded {overlap_dropped} candidate features from Diff 1 that connect to active river channels in adjacent reach batches.")
    
        # Deduplicate overlapping discarded ponds between adjacent batches (1-tile overlap)
        unique_d1_polys = []
        if truly_discarded_polys:
            disc_geoms = [p for p, _ in truly_discarded_polys]
            tree_disc = STRtree(disc_geoms)
            is_dup = np.zeros(len(truly_discarded_polys), dtype=bool)
    
            for i, (p, b_label) in enumerate(truly_discarded_polys):
                if is_dup[i]:
                    continue
                matches = tree_disc.query(p)
                for j in matches:
                    if j > i and not is_dup[j]:
                        pj = disc_geoms[j]
                        try:
                            if p.intersects(pj):
                                inter_area = p.intersection(pj).area
                                if inter_area / min(p.area, pj.area) > 0.5:
                                    is_dup[j] = True
                        except Exception:
                            p_v = shapely.make_valid(p)
                            pj_v = shapely.make_valid(pj)
                            if p_v.intersects(pj_v):
                                inter_area = p_v.intersection(pj_v).area
                                if inter_area / min(p_v.area, pj_v.area) > 0.5:
                                    is_dup[j] = True
    
            for i, (p, b_label) in enumerate(truly_discarded_polys):
                if not is_dup[i]:
                    unique_d1_polys.append((p, b_label))
                    all_d1_rows.append((p.wkb, b_label, round(p.area / 1e6, 4), "Off-channel pond/oxbow/tank discarded (span < 300m or outside corridor)"))
    
        log_msg(f"Diff 1 Final Deduplicated Count: {len(all_d1_rows)} truly off-channel ponds (0 overlaps with Step 2).")
    
        # 6. Insert Stages 1, 2, 3 and Diff 1, 2 into GDB
        if start_step <= 1:
            log_msg(f"\nWriting Step 1 ({len(all_s1_rows)} features)...")
            with arcpy.da.InsertCursor(fc_s1, ["SHAPE@", "Batch", "Area_km2", "Description"]) as cur:
                for wkb_data, b_label, a_km2, desc in all_s1_rows:
                    cur.insertRow([arcpy.FromWKB(wkb_data, sr_3857), b_label, a_km2, desc])
    
        log_msg(f"Writing Diff 1 ({len(all_d1_rows)} features)...")
        with arcpy.da.InsertCursor(fc_d1, ["SHAPE@", "Batch", "Area_km2", "Reason"]) as cur:
            for wkb_data, b_label, a_km2, desc in all_d1_rows:
                cur.insertRow([arcpy.FromWKB(wkb_data, sr_3857), b_label, a_km2, desc])
    
        log_msg(f"Writing Step 2 ({len(all_s2_rows)} features)...")
        with arcpy.da.InsertCursor(fc_s2, ["SHAPE@", "Batch", "Area_km2", "Span_m", "Description"]) as cur:
            for wkb_data, b_label, a_km2, span, desc in all_s2_rows:
                cur.insertRow([arcpy.FromWKB(wkb_data, sr_3857), b_label, a_km2, span, desc])
    
        log_msg(f"Writing Diff 2 ({len(all_d2_rows)} features)...")
        with arcpy.da.InsertCursor(fc_d2, ["SHAPE@", "Batch", "Area_km2", "Description"]) as cur:
            for wkb_data, b_label, a_km2, desc in all_d2_rows:
                cur.insertRow([arcpy.FromWKB(wkb_data, sr_3857), b_label, a_km2, desc])
    
        log_msg(f"Writing Step 3 ({len(all_s3_rows)} features)...")
        with arcpy.da.InsertCursor(fc_s3, ["SHAPE@", "Batch", "Area_km2", "Description"]) as cur:
            for wkb_data, b_label, a_km2, desc in all_s3_rows:
                cur.insertRow([arcpy.FromWKB(wkb_data, sr_3857), b_label, a_km2, desc])
    
    # 7. Step 4: Unified Corridor Envelope (Bridged with Localized Gap Connectors)
    active_guide = guide_line_3857

    # Topographic Constraint Engine (DEM Hard Barrier)
    log_msg("\n--- Initializing Topographic Constraint Engine (DEM Hard Barrier) ---")
    mountain_barrier = None
    is_mountain_gorge = (active_guide.length <= 80000.0)
    regime_name = "Mountain_Gorge" if is_mountain_gorge else "Alluvial_Plain"
    if arcpy.Exists(fc_s4b) and int(arcpy.management.GetCount(fc_s4b)[0]) > 0:
        log_msg(f"Loading cached Topographic Barrier from {fc_s4b}...")
        barrier_parts = []
        with arcpy.da.SearchCursor(fc_s4b, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if isinstance(g, Polygon):
                    barrier_parts.append(g)
                elif isinstance(g, MultiPolygon):
                    barrier_parts.extend(list(g.geoms))
        if barrier_parts:
            mountain_barrier = unary_union(barrier_parts)
            log_msg(f"Loaded {len(barrier_parts)} cached barrier polygons (Area = {mountain_barrier.area/1e6:.2f} km^2).")

    if mountain_barrier is None:
        try:
            to_wgs84_conv = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
            guide_wgs84_corr = transform(to_wgs84_conv, active_guide)
            b_corr = active_guide.buffer(4000.0).bounds
            dem_corr = fetch_or_load_dem(guide_line_wgs84=guide_wgs84_corr, target_crs="EPSG:3857", prefer_cloud=True)
            if dem_corr:
                regime_info = detect_valley_confinement(active_guide, dem_corr, proj_crs="EPSG:3857")
                regime_name = regime_info.get("regime", "Alluvial_Plain")
                is_mountain_gorge = bool(regime_info.get("is_mountain_gorge", False))
                log_msg(f"Geomorphic Regime Detected: {regime_name} (Mean Valley Relief = {regime_info.get('mean_relief_m', 0.0):.1f}m, Is Gorge = {is_mountain_gorge})")

                mountain_barrier = build_topographic_barrier_polygon(
                    guide_line=active_guide,
                    dem_path=dem_corr,
                    corridor_bbox_proj=None if active_guide.length > 80000.0 else b_corr,
                    barrier_relief_m=30.0
                )
                if mountain_barrier:
                    log_msg(f"Topographic Hard Barrier Active: Area = {mountain_barrier.area/1e6:.2f} km^2.")
                    with arcpy.da.InsertCursor(fc_s4b, ["SHAPE@", "Name", "Area_km2", "Description"]) as cur:
                        if mountain_barrier.geom_type == 'Polygon':
                            cur.insertRow([arcpy.FromWKB(mountain_barrier.wkb, sr_3857), "Topographic_Barrier", round(mountain_barrier.area/1e6, 3), "Impassable mountain ridge barrier (Delta Z >= 30m)"])
                        elif mountain_barrier.geom_type == 'MultiPolygon':
                            for idx, p in enumerate(mountain_barrier.geoms, 1):
                                cur.insertRow([arcpy.FromWKB(p.wkb, sr_3857), f"Topographic_Barrier_Part_{idx}", round(p.area/1e6, 3), "Impassable mountain ridge barrier (Delta Z >= 30m)"])
        except Exception as dem_e:
            log_msg(f"Topographic constraint setup encountered an issue: {dem_e}", level="WARNING")

    if start_step <= 8:
        log_msg("\n--- Generating Step 4: Unified Corridor Envelope ---")
        # Truncate downstream layers to prevent appending duplicate/stale records
        downstream_fcs = [
            fc_s4, fc_d3, fc_s5, fc_d4, fc_s6_c, fc_s6_lb, fc_s6_rb,
            fc_s7_c, fc_s7_lb, fc_s7_rb, fc_d5, fc_s4c, fc_d8_lb, fc_d8_rb,
            fc_s8_lb, fc_s8_rb, fc_d6_lb, fc_d6_rb, fc_s9_lb, fc_s9_rb, fc_s9_c,
            fc_d7_lb, fc_d7_rb
        ]
        for dfc in downstream_fcs:
            if arcpy.Exists(dfc):
                try:
                    arcpy.management.TruncateTable(dfc)
                except Exception:
                    try:
                        arcpy.management.DeleteRows(dfc)
                    except Exception as del_err:
                        log_msg(f"Notice: Could not clear downstream feature class {os.path.basename(dfc)}: {del_err}", level="WARNING")
                        if VALIDATION_MODE:
                            raise

        # Read Step 2 filtered active water polygons to anchor braid-aware slicing
        s2_water_geoms = []
        if arcpy.Exists(fc_s2) and int(arcpy.management.GetCount(fc_s2)[0]) > 0:
            with arcpy.da.SearchCursor(fc_s2, ["SHAPE@"]) as cur:
                for row in cur:
                    geom_s2 = shape(row[0].__geo_interface__)
                    if isinstance(geom_s2, Polygon):
                        s2_water_geoms.append(geom_s2)
                    elif isinstance(geom_s2, MultiPolygon):
                        s2_water_geoms.extend(list(geom_s2.geoms))
        s2_water_tree = STRtree(s2_water_geoms) if s2_water_geoms else None

        # Read clean snapped polygons from fc_s3 for robust topological precision
        clean_s3_polys = []
        with arcpy.da.SearchCursor(fc_s3, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if g.is_empty:
                    continue
                # Braid-aware distributary slicing on major channel polygons:
                # Restrict to artificial canal intakes (e.g. Upper Ganga Canal < 80 km) and delta distributaries (> 1930 km).
                # Alluvial plain braidplains (450 km - 1930 km) consist of natural anabranches and multi-thread braids that must NOT be sliced.
                poly_station = float(active_guide.project(g.centroid))
                is_braidplain = (450_000.0 <= poly_station <= 1930_000.0)
                if g.area >= 500_000.0 and not is_braidplain:
                    g_sliced = slice_distributary_mouths(
                        g,
                        active_guide,
                        primary_water=s2_water_tree if s2_water_tree is not None else s2_water_geoms,
                        max_mouth_width_m=280.0,
                        min_divergence_angle_deg=30.0,
                        reconvergence_lookahead_km=15.0,
                        min_branch_water_area_sqkm=1.0,
                        preserve_holes=True
                    )
                else:
                    g_sliced = g
                if isinstance(g_sliced, Polygon):
                    clean_s3_polys.append(g_sliced)
                elif isinstance(g_sliced, MultiPolygon):
                    clean_s3_polys.extend(list(g_sliced.geoms))

        def get_reach_bridge_width(station_m: float) -> float:
            if station_m < 80_000.0:
                return 80.0
            return get_reach_config(station_m).bridge_width_m

        solid_channel, gap_connectors, connector_records = bridge_channel_gaps(
            channel_polygons=clean_s3_polys,
            guide_line=active_guide,
            bridge_width_m=get_reach_bridge_width,
            welding_buffer_m=15.0,
            max_bridge_gap_m=35000.0,
            max_island_area_m2=1_000_000.0,
            max_braid_gap_m=get_max_braid_gap,
            min_braid_area_m2=30_000.0,
            min_braid_char_width_m=25.0,
            max_braid_dist_from_guide_m=get_max_braid_dist_from_guide,
            return_records=True,
            mountain_barrier=mountain_barrier,
            is_mountain_gorge=is_mountain_gorge
        )
        log_msg(f"Step 4 Area: {solid_channel.area / 1e6:.2f} km^2 (injected {len(gap_connectors)} localized gap connectors)")

        with arcpy.da.InsertCursor(fc_s4, ["SHAPE@", "Name", "Area_km2", "Description"]) as cur:
            cur.insertRow([
                arcpy.FromWKB(solid_channel.wkb, sr_3857),
                "Ganga_Unified_Corridor_Envelope",
                round(solid_channel.area / 1e6, 3),
                "Fused 2,010 km continuous river corridor envelope with localized gap connectors bridging barrages & dry reaches"
            ])

        # Diff 3: Corridor Bridge Connectors (Directly from bridge_channel_gaps)
        log_msg(f"Writing Diff 3 ({len(connector_records)} bridge connectors with synthetic attribution)...")
        if connector_records:
            d3_fields = ["SHAPE@", "Name", "Area_km2", "Description", "Is_Synthetic", "Connector_Type", "Station_Start_m", "Station_End_m", "Gap_Length_m"]
            with arcpy.da.InsertCursor(fc_d3, d3_fields) as cur:
                for idx, cr in enumerate(connector_records, 1):
                    cur.insertRow([
                        arcpy.FromWKB(cr["geom"].wkb, sr_3857),
                        f"Bridge_Connector_{idx}",
                        round(cr["area_m2"] / 1e6, 4),
                        "Localized connective ribbon strictly spanning barrages, bridges, and dry sandbars",
                        int(cr["is_synthetic"]),
                        cr["connector_type"],
                        cr["station_start_m"],
                        cr["station_end_m"],
                        cr["gap_length_m"]
                    ])
    else:
        log_msg("\n--- Resuming from Step 5: Loading Step 4 Corridor Envelope from GDB ---")
        if 's2_water_geoms' not in locals() or not s2_water_geoms:
            s2_water_geoms = []
            if arcpy.Exists(fc_s2):
                with arcpy.da.SearchCursor(fc_s2, ["SHAPE@"]) as cur:
                    for row in cur:
                        geom_s2 = shape(row[0].__geo_interface__)
                        if isinstance(geom_s2, Polygon):
                            s2_water_geoms.append(geom_s2)
                        elif isinstance(geom_s2, MultiPolygon):
                            s2_water_geoms.extend(list(geom_s2.geoms))
            s2_water_tree = STRtree(s2_water_geoms) if s2_water_geoms else None
        with arcpy.da.SearchCursor(fc_s4, ["SHAPE@"]) as cur:
            for row in cur:
                solid_channel = shape(row[0].__geo_interface__)
                break
        log_msg(f"Loaded Step 4 Envelope (Area={solid_channel.area/1e6:.2f} km2), Barrier={'Present' if mountain_barrier else 'None'}")

    # 8. Step 5: Pruned Channel Envelope (Solid Channel Belt Closing & Lateral Pruning)
    log_msg("\n--- Generating Step 5: Pruned Channel Envelope ---")
    adaptive_corridor_poly = build_adaptive_corridor_polygon(active_guide)
    main_solid = max(solid_channel.geoms, key=lambda p: (p.intersection(active_guide).length, p.area)) if isinstance(solid_channel, MultiPolygon) else solid_channel
    clean_poly = close_channel_belt_envelope(
        poly=main_solid,
        guide_line=active_guide,
        closing_radius_m="adaptive",
        max_corridor_width_m=adaptive_corridor_poly,
        simplify_tol=15.0,
        mountain_barrier=mountain_barrier,
        primary_water=s2_water_tree if s2_water_tree is not None else s2_water_geoms
    )
    if not clean_poly.is_valid:
        clean_poly = clean_poly.buffer(0)
    if isinstance(clean_poly, MultiPolygon):
        clean_poly = max(clean_poly.geoms, key=lambda p: (p.intersection(active_guide).length, p.area))
    if hasattr(clean_poly, "exterior") and clean_poly.exterior:
        clean_poly = Polygon(clean_poly.exterior)
    if not clean_poly.is_valid:
        clean_poly = clean_poly.buffer(0)
    log_msg(f"Step 5 Area: {clean_poly.area / 1e6:.2f} km^2")

    with arcpy.da.InsertCursor(fc_s5, ["SHAPE@", "Name", "Area_km2", "Description"]) as cur:
        cur.insertRow([
            arcpy.FromWKB(clean_poly.wkb, sr_3857),
            "Ganga_Pruned_Channel_Envelope",
            round(clean_poly.area / 1e6, 3),
            "Outer solid corridor polygon after channel belt closing, sandbar fusion, and tributary pruning"
        ])

    # Diff 4: Pruned Lateral Stubs (Step 4 - Step 5)
    log_msg("Computing Diff 4: Pruned Lateral Stubs (Step 4 - Step 5) via chunked spatial index...")
    valid_clean = shapely.make_valid(clean_poly)
    minx, miny, maxx, maxy = solid_channel.bounds
    step_x = 50000.0
    x_cuts = np.arange(minx, maxx + step_x, step_x)
    diff4_polys = []
    for i in range(len(x_cuts) - 1):
        c_box = box(x_cuts[i], miny - 2000, x_cuts[i+1], maxy + 2000)
        if not solid_channel.intersects(c_box):
            continue
        p4 = shapely.make_valid(solid_channel.intersection(c_box))
        p5 = shapely.make_valid(valid_clean.intersection(c_box))
        if p4.is_empty:
            continue
        if p5.is_empty:
            diff_c = p4
        else:
            diff_c = shapely.make_valid(p4.difference(p5))
        if not diff_c.is_empty:
            if hasattr(diff_c, "geoms"):
                for g in diff_c.geoms:
                    if isinstance(g, Polygon) and g.area >= 100.0:
                        diff4_polys.append(g)
            elif isinstance(diff_c, Polygon) and diff_c.area >= 100.0:
                diff4_polys.append(diff_c)

    log_msg(f"Writing Diff 4 ({len(diff4_polys)} pruned lateral stubs)...")
    if diff4_polys:
        with arcpy.da.InsertCursor(fc_d4, ["SHAPE@", "Name", "Area_km2", "Description"]) as cur:
            for idx, p in enumerate(diff4_polys, 1):
                cur.insertRow([
                    arcpy.FromWKB(p.wkb, sr_3857),
                    f"Pruned_Stub_{idx}",
                    round(p.area / 1e6, 4),
                    "Lateral agricultural ditch, side drainage spur, or boundary spike pruned"
                ])

    # 9. Step 6: Raw Centerline & Banklines (Jordan Curve Boundary Split)
    log_msg("\n--- Generating Step 6: Raw Centerline & Banklines ---")
    lb_raw, rb_raw = split_banks_from_polygon(
        river_poly=clean_poly,
        centerline=active_guide,
        corridor_width=15000.0
    )
    c_raw = active_guide
    log_msg(f"Step 6 Raw Left Bank:  {lb_raw.length / 1000.0:.2f} km (is_simple={lb_raw.is_simple})")
    log_msg(f"Step 6 Raw Right Bank: {rb_raw.length / 1000.0:.2f} km (is_simple={rb_raw.is_simple})")
    log_msg(f"Step 6 Raw Centerline: {c_raw.length / 1000.0:.2f} km")

    for fc, geom, name in [
        (fc_s6_lb, lb_raw, "Ganga_2022_Raw_Left_Bank"),
        (fc_s6_rb, rb_raw, "Ganga_2022_Raw_Right_Bank"),
        (fc_s6_c,  c_raw,  "Ganga_2022_Raw_Centerline")
    ]:
        with arcpy.da.InsertCursor(fc, ["SHAPE@", "Name", "Length_km", "Description"]) as cur:
            cur.insertRow([arcpy.FromWKB(geom.wkb, sr_3857), name, round(geom.length / 1000.0, 3), "Raw unsmoothed bankline/centerline from 4-point Jordan split"])

    # 10. Step 7: Trimmed Banklines & Diff 5: End-Caps (1.0 km)
    log_msg("\n--- Generating Step 7: Trimmed Banklines & Diff 5 End-Caps ---")
    trim_dist_m = 1000.0
    lb_trimmed = tier5_trim_end_caps(lb_raw, trim_dist_m)
    rb_trimmed = tier5_trim_end_caps(rb_raw, trim_dist_m)
    c_trimmed  = tier5_trim_end_caps(c_raw, trim_dist_m)

    log_msg(f"Step 7 Trimmed Left Bank:  {lb_trimmed.length / 1000.0:.2f} km")
    log_msg(f"Step 7 Trimmed Right Bank: {rb_trimmed.length / 1000.0:.2f} km")
    log_msg(f"Step 7 Trimmed Centerline: {c_trimmed.length / 1000.0:.2f} km")

    for fc, geom, name in [
        (fc_s7_lb, lb_trimmed, "Ganga_2022_Trimmed_Left_Bank"),
        (fc_s7_rb, rb_trimmed, "Ganga_2022_Trimmed_Right_Bank"),
        (fc_s7_c,  c_trimmed,  "Ganga_2022_Trimmed_Centerline")
    ]:
        with arcpy.da.InsertCursor(fc, ["SHAPE@", "Name", "Length_km", "Description"]) as cur:
            cur.insertRow([arcpy.FromWKB(geom.wkb, sr_3857), name, round(geom.length / 1000.0, 3), "Bankline/centerline after 1.0 km boundary end-cap trimming"])

    # Diff 5: Trimmed Terminal End-Caps
    diff5_caps = [
        ("Left Bank", "Upstream", substring(lb_raw, 0, trim_dist_m)),
        ("Left Bank", "Downstream", substring(lb_raw, max(0, lb_raw.length - trim_dist_m), lb_raw.length)),
        ("Right Bank", "Upstream", substring(rb_raw, 0, trim_dist_m)),
        ("Right Bank", "Downstream", substring(rb_raw, max(0, rb_raw.length - trim_dist_m), rb_raw.length)),
        ("Centerline", "Upstream", substring(c_raw, 0, trim_dist_m)),
        ("Centerline", "Downstream", substring(c_raw, max(0, c_raw.length - trim_dist_m), c_raw.length))
    ]
    with arcpy.da.InsertCursor(fc_d5, ["SHAPE@", "Feature_Name", "End_Type", "Length_m"]) as cur:
        for feat_name, end_type, cap_geom in diff5_caps:
            cur.insertRow([arcpy.FromWKB(cap_geom.wkb, sr_3857), feat_name, end_type, round(cap_geom.length, 1)])
    log_msg(f"Written {len(diff5_caps)} terminal end-caps to Diff 5.")

    # 10b. Confluence & Canal Loop Pruning (Diff 8 & Step 4c)
    log_msg("\n--- Generating Diff 8: Pruned Tributary & Canal Loops & Step 4c ---")
    step1_water_polys = []
    if 'clean_s2_polys' in locals() and clean_s2_polys:
        step1_water_polys = clean_s2_polys
    elif arcpy.Exists(fc_s2) and int(arcpy.management.GetCount(fc_s2)[0]) > 0:
        with arcpy.da.SearchCursor(fc_s2, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if isinstance(g, Polygon):
                    step1_water_polys.append(g)
                elif isinstance(g, MultiPolygon):
                    step1_water_polys.extend(list(g.geoms))
    elif 'all_s1_polys' in locals() and all_s1_polys:
        step1_water_polys = all_s1_polys
    elif arcpy.Exists(fc_s1) and int(arcpy.management.GetCount(fc_s1)[0]) > 0:
        with arcpy.da.SearchCursor(fc_s1, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if isinstance(g, Polygon):
                    step1_water_polys.append(g)
                elif isinstance(g, MultiPolygon):
                    step1_water_polys.extend(list(g.geoms))

    if is_mountain_gorge:
        lb_stem_pruned = lb_trimmed
        rb_stem_pruned = rb_trimmed
        lb_confluence_loops = []
        rb_confluence_loops = []
    else:
        lb_stem_pruned, lb_confluence_loops = prune_dimensionless_confluence_loops(
            bankline=lb_trimmed,
            guide_line=active_guide,
            opposite_bank=rb_trimmed,
            mountain_barrier=mountain_barrier,
            is_mountain_gorge=is_mountain_gorge,
            regime=regime_name,
            max_mouth_width_m=1200.0,
            step1_water=step1_water_polys
        )
        rb_stem_pruned, rb_confluence_loops = prune_dimensionless_confluence_loops(
            bankline=rb_trimmed,
            guide_line=active_guide,
            opposite_bank=lb_stem_pruned,
            mountain_barrier=mountain_barrier,
            is_mountain_gorge=is_mountain_gorge,
            regime=regime_name,
            max_mouth_width_m=1200.0,
            step1_water=step1_water_polys
        )

    # Export Diff 8 & Step 4c
    for bank_label, loops, fc_line in [
        ("Left Bank", lb_confluence_loops, fc_d8_lb),
        ("Right Bank", rb_confluence_loops, fc_d8_rb)
    ]:
        with arcpy.da.InsertCursor(fc_line, ["SHAPE@", "Bank", "Length_km", "Mouth_m", "DeltaGuide_m", "Xi", "Eta", "Description"]) as cur:
            for item in loops:
                pts = [arcpy.Point(x, y) for x, y in item["geom"].coords]
                cur.insertRow([
                    arcpy.Polyline(arcpy.Array(pts), sr_3857),
                    bank_label,
                    round(item["length_m"] / 1000.0, 3),
                    round(item["mouth_m"], 1),
                    round(item["delta_guide_m"], 1),
                    round(item["xi"], 3),
                    round(item["eta"], 3),
                    f"Severed off-stem confluence loop (xi={item['xi']:.3f}, eta={item['eta']:.3f})"
                ])

    with arcpy.da.InsertCursor(fc_s4c, ["SHAPE@", "Bank", "Length_km", "Mouth_m", "DeltaGuide_m", "Xi", "Eta", "Description"]) as cur:
        for bank_label, loops in [("Left Bank", lb_confluence_loops), ("Right Bank", rb_confluence_loops)]:
            for item in loops:
                poly = item.get("poly")
                if poly and not poly.is_empty and poly.is_valid:
                    try:
                        cur.insertRow([
                            arcpy.FromWKB(poly.wkb, sr_3857),
                            bank_label,
                            round(item["length_m"] / 1000.0, 3),
                            round(item["mouth_m"], 1),
                            round(item["delta_guide_m"], 1),
                            round(item["xi"], 3),
                            round(item["eta"], 3),
                            f"Identified canal / tributary polygon (xi={item['xi']:.3f}, eta={item['eta']:.3f})"
                        ])
                    except Exception as ins_err:
                        st_m = item.get("delta_guide_m", 0.0)
                        log_msg(f"Failed to insert Diff 8 row at station {st_m/1000.0:.2f}km: {ins_err}", level="WARNING")
                        if VALIDATION_MODE:
                            raise
    log_msg(f"Diff 8 & Step 4c: Written {len(lb_confluence_loops)} loops on LB and {len(rb_confluence_loops)} loops on RB.")

    # 11. Step 8: Macro-Paleochannel Pruning & Hairpin Loop Pruning & Diff 6
    log_msg("\n--- Generating Step 8: Macro-Paleochannel Pruning & Hairpin Pruning & Diff 6 ---")
    if is_mountain_gorge:
        log_msg("Mountain Gorge Regime active: Bypassing hairpin & macro pruning (bedrock meander loops are sacred and must not be snipped).")
        lb_pruned = lb_stem_pruned
        rb_pruned = rb_stem_pruned
        lb_macro_loops = []
        rb_macro_loops = []
        lb_snipped = []
        rb_snipped = []
    else:
        # Step 1 water polygons for the Water Density Discrimination Invariant (rho < 15%)
        if not step1_water_polys:
            if 'all_s1_polys' in locals() and all_s1_polys:
                step1_water_polys = all_s1_polys
            elif arcpy.Exists(fc_s1) and int(arcpy.management.GetCount(fc_s1)[0]) > 0:
                with arcpy.da.SearchCursor(fc_s1, ["SHAPE@"]) as cur:
                    for row in cur:
                        g = shape(row[0].__geo_interface__)
                        if isinstance(g, Polygon):
                            step1_water_polys.append(g)
                        elif isinstance(g, MultiPolygon):
                            step1_water_polys.extend(list(g.geoms))

        # Levels 4 & 5: Macro-Paleochannel Pruner with Curvilinear Corridor Resection
        log_msg("Executing Levels 4 & 5 Macro-Paleochannel Pruner (departure > 4000m, rho < 15%)...")
        lb_macro_pruned, lb_macro_loops = prune_macro_paleochannel_loops(
            bankline=lb_stem_pruned,
            guide_line=active_guide,
            opposite_bank=rb_stem_pruned,
            step1_water=step1_water_polys,
            max_departure_m=4000.0,
            min_water_density=0.15,
            clearance_m=150.0,
            bank_side="left"
        )
        rb_macro_pruned, rb_macro_loops = prune_macro_paleochannel_loops(
            bankline=rb_stem_pruned,
            guide_line=active_guide,
            opposite_bank=lb_macro_pruned,
            step1_water=step1_water_polys,
            max_departure_m=4000.0,
            min_water_density=0.15,
            clearance_m=150.0,
            bank_side="right"
        )

        lb_pruned, lb_snipped = prune_hairpin_loops_with_diff(
            lb_macro_pruned,
            max_neck_width=250.0,
            min_loop_length=400.0,
            max_loop_length=5000.0,
            opposite_bank=rb_macro_pruned,
            mountain_barrier=mountain_barrier,
            guide_line=active_guide
        )
        rb_pruned, rb_snipped = prune_hairpin_loops_with_diff(
            rb_macro_pruned,
            max_neck_width=250.0,
            min_loop_length=400.0,
            max_loop_length=5000.0,
            opposite_bank=lb_pruned,
            mountain_barrier=mountain_barrier,
            guide_line=active_guide
        )

    # Enforce forward streamline momentum and eliminate inward hooks / sandbar wrap-arounds
    lb_pruned, lb_streamline_cuts = enforce_streamline_momentum_bankline(
        lb_pruned, active_guide, opposite_bank=rb_pruned, max_throat_width_m=800.0
    )
    rb_pruned, rb_streamline_cuts = enforce_streamline_momentum_bankline(
        rb_pruned, active_guide, opposite_bank=lb_pruned, max_throat_width_m=800.0
    )

    lb_pruned = untangle_bankline_self_intersections(lb_pruned)
    rb_pruned = untangle_bankline_self_intersections(rb_pruned)

    # Eliminate acute needle spikes and dry self-retracing tentacle excursions
    lb_spikes, rb_spikes = [], []
    if step1_water_polys:
        lb_pruned, lb_spikes = prune_dry_tentacle_spikes(lb_pruned, step1_water_polys, opposite_bank=rb_pruned)
        rb_pruned, rb_spikes = prune_dry_tentacle_spikes(rb_pruned, step1_water_polys, opposite_bank=lb_pruned)

    log_msg(f"Step 8 Pruned Left Bank:  {lb_pruned.length / 1000.0:.2f} km (is_simple={lb_pruned.is_simple}, {len(lb_macro_loops)} macro-loops, {len(lb_snipped)} hairpins, {len(lb_streamline_cuts)} streamline hooks, {len(lb_spikes)} dry spikes snipped)")
    log_msg(f"Step 8 Pruned Right Bank: {rb_pruned.length / 1000.0:.2f} km (is_simple={rb_pruned.is_simple}, {len(rb_macro_loops)} macro-loops, {len(rb_snipped)} hairpins, {len(rb_streamline_cuts)} streamline hooks, {len(rb_spikes)} dry spikes snipped)")

    with arcpy.da.InsertCursor(fc_s8_lb, ["SHAPE@", "Name", "Length_km", "Description"]) as cur:
        cur.insertRow([arcpy.FromWKB(lb_pruned.wkb, sr_3857), "Ganga_2022_Pruned_Left_Bank", round(lb_pruned.length / 1000.0, 3), "Left bankline after macro-paleochannel resection and hairpin loop pruning"])

    with arcpy.da.InsertCursor(fc_s8_rb, ["SHAPE@", "Name", "Length_km", "Description"]) as cur:
        cur.insertRow([arcpy.FromWKB(rb_pruned.wkb, sr_3857), "Ganga_2022_Pruned_Right_Bank", round(rb_pruned.length / 1000.0, 3), "Right bankline after macro-paleochannel resection and hairpin loop pruning"])

    # Diff 6: Snipped Macro & Hairpin Loops
    all_snipped_lb = []
    if lb_macro_loops:
        for m in lb_macro_loops:
            all_snipped_lb.append((m["geom"], m["length_m"], m["peak_departure_m"], f"Macro-paleochannel loop severed via curvilinear resection (rho={m['water_density']*100:.1f}%, resected_len={m['resect_length_m']/1000.0:.2f}km)"))
    if lb_snipped:
        for s in lb_snipped:
            all_snipped_lb.append((s["geom"], s["length_m"], s["neck_width_m"], "Dead-end cul-de-sac chute snipped across narrow neck"))
    if lb_streamline_cuts:
        for s in lb_streamline_cuts:
            all_snipped_lb.append((s["geom"], s["length_m"], s["chord_m"], f"Inward sandbar hook / backward fold-back snipped across throat (mouth={s['chord_m']:.0f}m, xi={s['xi']:.3f}, eta={s['eta']:.3f})"))

    if all_snipped_lb:
        with arcpy.da.InsertCursor(fc_d6_lb, ["SHAPE@", "Bank", "Loop_Length_m", "Neck_Width_m", "Description"]) as cur:
            for geom, l_m, n_m, desc in all_snipped_lb:
                cur.insertRow([arcpy.FromWKB(geom.wkb, sr_3857), "Left Bank", round(l_m, 1), round(n_m, 1), desc])

    all_snipped_rb = []
    if rb_macro_loops:
        for m in rb_macro_loops:
            all_snipped_rb.append((m["geom"], m["length_m"], m["peak_departure_m"], f"Macro-paleochannel loop severed via curvilinear resection (rho={m['water_density']*100:.1f}%, resected_len={m['resect_length_m']/1000.0:.2f}km)"))
    if rb_snipped:
        for s in rb_snipped:
            all_snipped_rb.append((s["geom"], s["length_m"], s["neck_width_m"], "Dead-end cul-de-sac chute snipped across narrow neck"))
    if rb_streamline_cuts:
        for s in rb_streamline_cuts:
            all_snipped_rb.append((s["geom"], s["length_m"], s["chord_m"], f"Inward sandbar hook / backward fold-back snipped across throat (mouth={s['chord_m']:.0f}m, xi={s['xi']:.3f}, eta={s['eta']:.3f})"))

    if all_snipped_rb:
        with arcpy.da.InsertCursor(fc_d6_rb, ["SHAPE@", "Bank", "Loop_Length_m", "Neck_Width_m", "Description"]) as cur:
            for geom, l_m, n_m, desc in all_snipped_rb:
                cur.insertRow([arcpy.FromWKB(geom.wkb, sr_3857), "Right Bank", round(l_m, 1), round(n_m, 1), desc])
    log_msg(f"Written {len(all_snipped_lb)} loops to Diff 6 Left Bank, {len(all_snipped_rb)} loops to Diff 6 Right Bank.")

    # 12. Step 9: Final Smoothed Banklines & Diff 7: Smoothing Deviations
    log_msg("\n--- Generating Step 9: Final Smoothed Banklines & Diff 7 ---")
    if start_step == 9:
        log_msg("Loading Step 8 pruned banklines and Step 7 centerline for Step 9...")
        with arcpy.da.SearchCursor(fc_s8_lb, ["SHAPE@"]) as cur:
            g = shape(next(cur)[0].__geo_interface__)
            lb_pruned = LineString([c for part in g.geoms for c in part.coords]) if isinstance(g, MultiLineString) else g
        with arcpy.da.SearchCursor(fc_s8_rb, ["SHAPE@"]) as cur:
            g = shape(next(cur)[0].__geo_interface__)
            rb_pruned = LineString([c for part in g.geoms for c in part.coords]) if isinstance(g, MultiLineString) else g
        with arcpy.da.SearchCursor(fc_s7_c, ["SHAPE@"]) as cur:
            g = shape(next(cur)[0].__geo_interface__)
            c_trimmed = LineString([c for part in g.geoms for c in part.coords]) if isinstance(g, MultiLineString) else g
        regime_name = "Alluvial Plain"
        is_mountain_gorge = False
        mountain_barrier = None
        active_guide = guide_line_3857

    cell_size = 10.0
    lb_final = smooth_bankline_two_step(lb_pruned, cell_size=cell_size, prune_hairpins=False, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name, opposite_bank=rb_pruned, mountain_barrier=mountain_barrier)
    rb_final = smooth_bankline_two_step(rb_pruned, cell_size=cell_size, prune_hairpins=False, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name, opposite_bank=lb_pruned, mountain_barrier=mountain_barrier)
    c_final  = smooth_bankline_two_step(c_trimmed, cell_size=cell_size, prune_hairpins=False, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name)

    # Topological Invariant Enforcement: Guarantees LB ∩ RB = ∅ and is_simple == True
    lb_final = untangle_bankline_self_intersections(lb_final)
    rb_final = untangle_bankline_self_intersections(rb_final)
    lb_final, rb_final = enforce_non_crossing_banks(lb_final, rb_final, lb_pruned, rb_pruned, guide_line=active_guide)
    lb_final = untangle_bankline_self_intersections(lb_final)
    rb_final = untangle_bankline_self_intersections(rb_final)

    # Step 2 Filtered Water Reference for Snapping (Prompt 3 Requirement a)
    step2_water_polys = []
    if 's2_geoms' in locals() and s2_geoms:
        step2_water_polys = s2_geoms
    elif arcpy.Exists(fc_s2) and int(arcpy.management.GetCount(fc_s2)[0]) > 0:
        with arcpy.da.SearchCursor(fc_s2, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if isinstance(g, Polygon):
                    step2_water_polys.append(g)
                elif isinstance(g, MultiPolygon):
                    step2_water_polys.extend(list(g.geoms))

    if step2_water_polys:
        lb_final, _ = prune_dry_tentacle_spikes(lb_final, step2_water_polys, opposite_bank=rb_final)
        rb_final, _ = prune_dry_tentacle_spikes(rb_final, step2_water_polys, opposite_bank=lb_final)

        # Symmetric Pre-Snap Opposite Bank Assignment (Prompt 3 Requirement e)
        pre_snap_lb = lb_final
        pre_snap_rb = rb_final

        # Snap LB and RB against the same pre-snap opposite bank (20m densification, 40m safe local cap)
        lb_final, lb_counts = snap_bankline_to_outer_wet_boundary(
            lb_final, step2_water_polys, active_guide, opposite_bank=pre_snap_rb,
            bank_side="left", tolerance_m=20.0, max_search_dist_m=40.0, densify_step_m=20.0
        )
        rb_final, rb_counts = snap_bankline_to_outer_wet_boundary(
            rb_final, step2_water_polys, active_guide, opposite_bank=pre_snap_lb,
            bank_side="right", tolerance_m=20.0, max_search_dist_m=40.0, densify_step_m=20.0
        )

        # Check mutual clearance once afterwards (Prompt 3 Requirement e)
        post_snap_clearance = float(lb_final.distance(rb_final))
        log_msg(f"Post-snap mutual bank clearance check: distance = {post_snap_clearance:.2f} m (threshold >= 30.0 m)")
        if post_snap_clearance < 30.0:
            log_msg(f"Post-snap bank clearance warning: {post_snap_clearance:.2f} m < 30.0 m", level="WARNING")

    lb_final, rb_final = enforce_non_crossing_banks(lb_final, rb_final, lb_pruned, rb_pruned, guide_line=active_guide)
    lb_final = untangle_bankline_self_intersections(lb_final)
    rb_final = untangle_bankline_self_intersections(rb_final)

    log_msg(f"Step 9 Final Left Bank:  {lb_final.length / 1000.0:.2f} km (is_simple={lb_final.is_simple})")
    log_msg(f"Step 9 Final Right Bank: {rb_final.length / 1000.0:.2f} km (is_simple={rb_final.is_simple})")
    log_msg(f"Step 9 Final Centerline: {c_final.length / 1000.0:.2f} km")

    for fc, geom, name in [
        (fc_s9_lb, lb_final, "Ganga_2022_Final_Smoothed_Left_Bank"),
        (fc_s9_rb, rb_final, "Ganga_2022_Final_Smoothed_Right_Bank"),
        (fc_s9_c,  c_final,  "Ganga_2022_Final_Smoothed_Centerline")
    ]:
        with arcpy.da.InsertCursor(fc, ["SHAPE@", "Name", "Length_km", "Description"]) as cur:
            cur.insertRow([arcpy.FromWKB(geom.wkb, sr_3857), name, round(geom.length / 1000.0, 3), "Final Douglas-Peucker & Chaikin smoothed bankline/centerline"])

    # Diff 7: Smoothing Deviation Heatmap Ribbon
    log_msg("Computing Diff 7: Smoothing Deviation Envelopes via chunked spatial slices...")
    for bank_label, p_line, s_line, target_fc in [
        ("Left Bank", lb_pruned, lb_final, fc_d7_lb),
        ("Right Bank", rb_pruned, rb_final, fc_d7_rb)
    ]:
        p_valid = shapely.make_valid(p_line)
        s_valid = shapely.make_valid(s_line)
        minx, miny, maxx, maxy = p_valid.bounds
        step_x = 50000.0
        x_cuts = np.arange(minx, maxx + step_x, step_x)

        dev_polys = []
        for i in range(len(x_cuts) - 1):
            c_box = box(x_cuts[i], miny - 5000, x_cuts[i+1], maxy + 5000)
            if not p_valid.intersects(c_box):
                continue
            sub_p = shapely.make_valid(p_valid.intersection(c_box))
            sub_s = shapely.make_valid(s_valid.intersection(c_box))
            if sub_p.is_empty or sub_s.is_empty:
                continue

            sub_p_simp = sub_p.simplify(3.0, preserve_topology=True)
            sub_s_simp = sub_s.simplify(3.0, preserve_topology=True)
            buf_p = sub_p_simp.buffer(5.0)
            buf_s = sub_s_simp.buffer(5.0)
            dev_chunk = shapely.make_valid(buf_p.symmetric_difference(buf_s))

            if hasattr(dev_chunk, "geoms"):
                for g in dev_chunk.geoms:
                    if isinstance(g, Polygon) and g.area >= 50.0:
                        dev_polys.append(g)
            elif isinstance(dev_chunk, Polygon) and dev_chunk.area >= 50.0:
                dev_polys.append(dev_chunk)

        if dev_polys:
            with arcpy.da.InsertCursor(target_fc, ["SHAPE@", "Bank", "Area_m2", "Description"]) as cur:
                for p in dev_polys:
                    cur.insertRow([
                        arcpy.FromWKB(p.wkb, sr_3857),
                        bank_label,
                        round(p.area, 1),
                        "Corner-rounding and staircase-straightening deviation ribbon"
                    ])
        log_msg(f"Written {len(dev_polys)} deviation ribbons for {bank_label} to Diff 7.")

    # 13. Synchronize Final Products
    if sync_target == "intermediate1":
        int1_gdb = os.path.join(repo_root, "Ganga_Intermediate1.gdb")
        if os.path.exists(int1_gdb):
            log_msg(f"\n--- Synchronizing Test Products to Ganga_Intermediate1.gdb ({int1_gdb}) ---")
            sync_layers = [
                (fc_s9_lb, os.path.join(int1_gdb, "test_jordan_lb")),
                (fc_s9_rb, os.path.join(int1_gdb, "test_jordan_rb")),
                (fc_s5,    os.path.join(int1_gdb, "test_jordan_water_envelope")),
                (fc_s9_lb, os.path.join(int1_gdb, "walkthrough_jordan_lb")),
                (fc_s9_rb, os.path.join(int1_gdb, "walkthrough_jordan_rb")),
                (fc_s5,    os.path.join(int1_gdb, "walkthrough_water_envelope")),
            ]
            for src, dst in sync_layers:
                if arcpy.Exists(src):
                    try:
                        if not arcpy.Exists(dst):
                            arcpy.management.CopyFeatures(src, dst)
                        else:
                            try:
                                with arcpy.da.UpdateCursor(dst, ["OID@"]) as cur:
                                    for _ in cur:
                                        cur.deleteRow()
                            except Exception:
                                try:
                                    arcpy.management.TruncateTable(dst)
                                except Exception as trunc_err:
                                    log_msg(f"Could not clear sync target {os.path.basename(dst)}: {trunc_err}", level="WARNING")
                                    if VALIDATION_MODE:
                                        raise
                            arcpy.management.Append(src, dst, "NO_TEST")
                        cnt = int(arcpy.management.GetCount(dst)[0])
                        log_msg(f"  Synchronized -> {os.path.basename(dst)} ({cnt} features)")
                    except Exception as sync_err:
                        log_msg(f"  Warning: Could not sync {os.path.basename(dst)}: {sync_err}", level="WARNING")
    elif sync_target == "ganga_prod":
        ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
        if os.path.exists(ganga_gdb):
            log_msg(f"\n--- Synchronizing Final Products to Production Geodatabase ({ganga_gdb}) ---")
            sync_layers = [
                (fc_s1,    os.path.join(ganga_gdb, "Ganga_2022_Stage1_Raw_Water_Polygons")),
                (fc_s9_lb, os.path.join(ganga_gdb, "Ganga_2022_Left_Bank")),
                (fc_s9_rb, os.path.join(ganga_gdb, "Ganga_2022_Right_Bank")),
                (fc_s9_c,  os.path.join(ganga_gdb, "Ganga_2022_Centerline")),
                (fc_s5,    os.path.join(ganga_gdb, "Ganga_2022_Water_Envelope")),
                (fc_d8_lb, os.path.join(ganga_gdb, "Ganga_2022_Pruned_Tributary_Canal_Loops_LB")),
                (fc_d8_rb, os.path.join(ganga_gdb, "Ganga_2022_Pruned_Tributary_Canal_Loops_RB")),
                (fc_s4c,   os.path.join(ganga_gdb, "Ganga_2022_Identified_Canals_and_Tributaries")),
            ]
            for src, dst in sync_layers:
                if arcpy.Exists(src):
                    try:
                        if not arcpy.Exists(dst):
                            arcpy.management.CopyFeatures(src, dst)
                        else:
                            try:
                                arcpy.management.TruncateTable(dst)
                            except Exception:
                                with arcpy.da.UpdateCursor(dst, ["OID@"]) as cur:
                                    for _ in cur:
                                        cur.deleteRow()
                            arcpy.management.Append(src, dst, "NO_TEST")
                        cnt = int(arcpy.management.GetCount(dst)[0])
                        log_msg(f"  Synchronized -> {os.path.basename(dst)} ({cnt} features)")

                        # Populate standardized date, uncertainty, and quality attributes for banklines
                        if "Bank" in os.path.basename(dst):
                            # Union of bridge connectors to detect synthetic bankline segments
                            connectors_union = None
                            if 'gap_connectors' in locals() and gap_connectors:
                                try:
                                    connectors_union = unary_union(gap_connectors)
                                except Exception as u_err:
                                    log_msg(f"Could not unary_union gap_connectors: {u_err}", "WARNING")
                                    if VALIDATION_MODE:
                                        raise
                                    connectors_union = None
                            elif arcpy.Exists(fc_d3):
                                try:
                                    connectors_union = unary_union([shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(fc_d3, ["SHAPE@"])])
                                except Exception as u_err:
                                    log_msg(f"Could not unary_union fc_d3: {u_err}", "WARNING")
                                    if VALIDATION_MODE:
                                        raise
                                    connectors_union = None

                            std_field_defs = [
                                ("Year", "SHORT"),
                                ("Date", "TEXT"),
                                ("Uncy_m", "DOUBLE"),
                                ("Sensor", "TEXT"),
                                ("Sensor_Mix", "TEXT"),
                                ("Status", "TEXT"),
                                ("Is_Estimated", "SHORT"),
                                ("Is_Synthetic", "SHORT"),
                                ("N_Valid", "SHORT"),
                                ("Quality_Flag", "TEXT")
                            ]
                            existing_fields = [f.name for f in arcpy.ListFields(dst)]
                            for fname, ftype in std_field_defs:
                                if fname not in existing_fields:
                                    arcpy.management.AddField(dst, fname, ftype)
                            
                            fnames = ["SHAPE@", "Year", "Date", "Uncy_m", "Sensor", "Sensor_Mix", "Status", "Is_Estimated", "Is_Synthetic", "N_Valid", "Quality_Flag"]
                            with arcpy.da.UpdateCursor(dst, fnames) as u_cur:
                                for row in u_cur:
                                    geom = row[0]
                                    is_synth = 0
                                    if connectors_union is not None and geom is not None:
                                        try:
                                            shp_l = shape(geom.__geo_interface__)
                                            if shp_l.intersects(connectors_union):
                                                is_synth = 1
                                        except Exception as synth_err:
                                            log_msg(f"Error checking synthetic bridge connector intersection: {synth_err}", level="WARNING")
                                            if VALIDATION_MODE:
                                                raise

                                    status_str = "Contains_Synthetic_Bridge" if is_synth else "Definitive"
                                    q_flag = "Synthetic_Bridged_Segment" if is_synth else "Validated_Annual_Mosaic"

                                    row[1] = 2022
                                    row[2] = "2022-10-15"
                                    row[3] = 10.0  # Primary Sentinel-2 baseline uncertainty
                                    row[4] = "Sentinel-2"
                                    row[5] = "Sentinel-2 (10m) + Landsat Infill"
                                    row[6] = status_str
                                    row[7] = is_synth
                                    row[8] = is_synth
                                    row[9] = 1  # Measured observation count: 1 post-monsoon Sentinel-2 mosaic pass
                                    row[10] = q_flag
                                    u_cur.updateRow(row)
                    except Exception as sync_err:
                        log_msg(f"  Warning: Could not sync {os.path.basename(dst)}: {sync_err}", level="WARNING")

    elapsed = time.time() - t_start
    log_msg("\n" + "=" * 85)
    log_msg(f"ALL 9 INTERMEDIATE STAGES & 7 SPATIAL DIFFERENCE LAYERS EXPORTED SUCCESSFULLY IN {elapsed:.1f}s ({elapsed/60.0:.2f} min)!")
    log_msg(f"Target Database: {out_gdb}")
    log_msg("=" * 85)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Export Ganga Intermediate Layers")
    parser.add_argument("--start-step", type=int, default=1, help="Start step (1=from raw rasters, 4=from Step 3 hole-filled channel, 5=from Step 4 corridor envelope, 9=Step 9 smoothing/snapping)")
    parser.add_argument("--sync-target", choices=["intermediate1", "ganga_prod", "none"], default="intermediate1", help="Target GDB for synchronization (default: intermediate1)")
    args = parser.parse_args()
    run_intermediate_export(start_step=args.start_step, sync_target=args.sync_target)
