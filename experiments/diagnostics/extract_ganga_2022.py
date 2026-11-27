# -*- coding: utf-8 -*-
"""
extract_ganga_2022.py

Automated Pipeline for 2022 Ganga River Bankline Extraction.
- Slices 2,010 km Ganga Centerline into overlapping 25 km tiles.
- Fetches Sentinel-2 L2A 4-band GeoTIFFs (Green B03, SWIR B11, SCL, dataMask) via Copernicus CDSE Sentinel Hub Process API.
- Computes local MNDWI and Otsu thresholding per tile with SCL cloud/shadow filtering.
- Seamlessly dissolves water bodies across the river corridor.
- Applies 5-Tier River Cleaning Engine (hole elimination, reach-span filter, bottleneck pruning).
- Derives Medial Axis Voronoi Centerline and Left/Right Banklines.
- Exports directly to Ganga.gdb (Ganga_2022_Left_Bank, Ganga_2022_Right_Bank, etc.).
"""

import os
import sys
import json
import math
import argparse
import datetime
import numpy as np
from typing import Dict, List, Optional, Tuple, Any

import arcpy
import pyproj
from shapely.geometry import Polygon, MultiPolygon, LineString, MultiLineString, Point, box
from shapely.ops import transform, unary_union, substring
from concurrent.futures import ThreadPoolExecutor, as_completed

from satellite_downloader import (
    CopernicusCDSEClient,
    load_credentials,
    tile_corridor_bbox_list,
    download_sentinel2_tiles
)
from RiverBodyExtractor import (
    calculate_mndwi,
    calculate_otsu_threshold,
    mask_sentinel2_scl,
    compute_binary_water_mask_raster,
    mosaic_binary_water_masks,
    vectorize_water_mask_single_pass,
    tier1_bottleneck_pruning,
    tier2_reach_span_filter,
    tier3_eradicate_holes,
    bridge_channel_gaps,
    tier4_prune_tributary_stubs,
    close_channel_belt_envelope,
    derive_medial_axis_centerline,
    split_banks_from_polygon,
    derive_banklines_transverse_cross_sections,
    tier5_trim_end_caps,
    prune_dimensionless_confluence_loops,
    smooth_bankline_two_step,
    enforce_non_crossing_banks,
    export_bankline_feature,
    ensure_feature_class
)
from DEMManager import fetch_or_load_dem
from TopographicConstraint import build_topographic_barrier_polygon, detect_valley_confinement


def log_msg(msg: str, level: str = "INFO"):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    formatted = f"[{ts}] [Ganga2022] {msg}"
    print(formatted)
    if level == "ERROR":
        arcpy.AddError(formatted)
    elif level == "WARNING":
        arcpy.AddWarning(formatted)
    else:
        arcpy.AddMessage(formatted)


def run_ganga_2022_pipeline(
    guide_path: str,
    out_gdb: str,
    tiles_cache_dir: str,
    start_tile: int = 1,
    end_tile: Optional[int] = None,
    tile_size_km: float = 25.0,
    overlap_km: float = 2.0,
    buffer_km: float = 5.0,
    workers: int = 4
) -> Dict[str, Any]:
    """
    Full automated extraction for Ganga 2022.
    """
    arcpy.env.overwriteOutput = True
    log_msg("=" * 80)
    log_msg("GANGA RIVER 2022 BANKLINE EXTRACTION PIPELINE")
    log_msg(f"Guide Feature: {guide_path}")
    log_msg(f"Target Geodatabase: {out_gdb}")
    log_msg("=" * 80)

    # 1. Load Guide Polyline
    guide_wgs84_coords = []
    if guide_path.endswith(".geojson") or guide_path.endswith(".json"):
        with open(guide_path, "r", encoding="utf-8") as f:
            gj = json.load(f)
        feat = gj["features"][0] if "features" in gj else gj
        geom = feat["geometry"] if "geometry" in feat else feat
        guide_wgs84_coords = geom["coordinates"]
        guide_line_wgs84 = LineString(guide_wgs84_coords)
    else:
        desc = arcpy.Describe(guide_path)
        sr = desc.spatialReference
        with arcpy.da.SearchCursor(guide_path, ["SHAPE@"]) as cur:
            for row in cur:
                geom = row[0]
                pts = [(p.X, p.Y) for p in geom[0] if p]
                if sr.name.lower().startswith("wgs_1984_web_mercator") or sr.factoryCode in [3857, 102100]:
                    to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
                    guide_line_wgs84 = transform(to_4326, LineString(pts))
                else:
                    guide_line_wgs84 = LineString(pts)
                guide_wgs84_coords = list(guide_line_wgs84.coords)
                break

    to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
    guide_line_3857 = transform(to_3857, guide_line_wgs84)
    total_km = guide_line_3857.length / 1000.0

    log_msg(f"Ganga Guide Centerline loaded: Total Length = {total_km:.2f} km")

    # 2. Generate Linear Corridor Tiles
    all_tiles = tile_corridor_bbox_list(
        coords=guide_wgs84_coords,
        tile_size_m=tile_size_km * 1000.0,
        overlap_m=overlap_km * 1000.0,
        buffer_corridor_m=buffer_km * 1000.0
    )
    log_msg(f"Corridor sliced into {len(all_tiles)} overlapping {tile_size_km:.0f} km tiles.")

    # Filter tiles by user range
    if end_tile is None or end_tile > len(all_tiles):
        end_tile = len(all_tiles)
    active_tiles = [t for t in all_tiles if start_tile <= t["tile_idx"] <= end_tile]
    log_msg(f"Active processing range: Tile {start_tile} to {end_tile} ({len(active_tiles)} tiles).")

    # 3. Authenticate with Copernicus CDSE
    creds = load_credentials()
    cdse_client = CopernicusCDSEClient(
        client_id=creds["copernicus_cdse"]["client_id"],
        client_secret=creds["copernicus_cdse"]["client_secret"]
    )
    if not cdse_client.login():
        raise RuntimeError("Failed to authenticate with Copernicus CDSE OAuth.")

    # Post-monsoon window: October 1 - November 30, 2022
    start_date = "2022-10-01"
    end_date = "2022-11-30"

    # 4. Divide active tiles into RAM-safe contiguous reach batches (batch_size = 10 tiles, 1-tile overlap)
    batch_size = 10
    batches = []
    curr = start_tile
    while curr <= end_tile:
        b_end = min(end_tile, curr + batch_size - 1)
        batches.append((curr, b_end))
        if b_end == end_tile:
            break
        curr = b_end

    log_msg(f"Processing {len(active_tiles)} tiles across {len(batches)} reach batches (batch size: {batch_size} tiles)...")

    mask_dir = os.path.join(tiles_cache_dir, "masks")
    os.makedirs(mask_dir, exist_ok=True)
    all_batch_channel_polys = []

    for b_idx, (b_start, b_end) in enumerate(batches, 1):
        b_tiles = [t for t in all_tiles if b_start <= t["tile_idx"] <= b_end]
        log_msg(f"\n{'='*40}")
        log_msg(f"BATCH [{b_idx}/{len(batches)}]: Tiles {b_start} to {b_end} ({len(b_tiles)} tiles)")
        log_msg(f"{'='*40}")

        # Phase 1: Download missing tiles
        b_files = download_sentinel2_tiles(
            client=cdse_client,
            tiles=b_tiles,
            start_date=start_date,
            end_date=end_date,
            out_dir=tiles_cache_dir,
            max_workers=workers
        )
        if not b_files:
            log_msg(f"Warning: No tiles downloaded for batch {b_start}-{b_end}. Skipping.", "WARNING")
            continue

        # Phase 2: Compute local binary masks
        b_mask_tifs = []
        for idx, tif in enumerate(b_files, 1):
            m_name = f"mask_{os.path.splitext(os.path.basename(tif))[0]}.tif"
            m_path = os.path.join(mask_dir, m_name)
            res = compute_binary_water_mask_raster(tif, m_path)
            if res:
                b_mask_tifs.append(res)

        if not b_mask_tifs:
            log_msg(f"Warning: No masks computed for batch {b_start}-{b_end}. Skipping.", "WARNING")
            continue

        # Phase 3: Mosaic masks for this reach batch
        b_mosaic_name = f"mosaicked_water_mask_tiles_{b_start}_to_{b_end}.tif"
        b_mosaic_out = os.path.join(tiles_cache_dir, b_mosaic_name)
        mosaic_binary_water_masks(
            mask_rasters=b_mask_tifs,
            out_mosaic_path=b_mosaic_out,
            mosaic_method="MAXIMUM"
        )

        # Phase 4: Tier 1 Cleaning & Single-Pass Vectorization
        b_polys = vectorize_water_mask_single_pass(
            mosaicked_raster_path=b_mosaic_out,
            min_area_m2=20000.0,
            kernel_radius=2,
            to_metric_transform=to_3857
        )

        if not b_polys:
            log_msg(f"Warning: No polygons extracted for batch {b_start}-{b_end}.", "WARNING")
            continue

        # Sub-guide for this reach batch
        b_s_start = (b_start - 1) * (tile_size_km - overlap_km) * 1000.0
        b_s_end = min(guide_line_3857.length, b_end * (tile_size_km - overlap_km) * 1000.0 + overlap_km * 1000.0)
        b_sub_guide = substring(guide_line_3857, b_s_start, b_s_end)

        # Tier 2 & Tier 3: Keep river polygons intersecting corridor sub-guide with span >= 300m
        kept_polys = []
        sub_corridor = b_sub_guide.buffer(2000.0)
        for p in b_polys:
            if p.intersects(sub_corridor):
                coords = list(p.exterior.coords)
                step = max(1, len(coords) // 50)
                st = [b_sub_guide.project(Point(pt)) for pt in coords[::step]]
                if st and (max(st) - min(st)) >= 300.0:
                    kept_polys.append(tier3_eradicate_holes(p, max_island_area_m2=1_000_000.0))
        if not kept_polys:
            kept_polys = [tier3_eradicate_holes(max(b_polys, key=lambda p: p.area), max_island_area_m2=1_000_000.0)]

        all_batch_channel_polys.extend(kept_polys)
        b_area = sum(p.area for p in kept_polys)
        log_msg(f"Batch [{b_idx}/{len(batches)}] Complete: {len(kept_polys)} channel polygons, Area = {b_area / 1e6:.2f} km^2")

    if not all_batch_channel_polys:
        raise RuntimeError("No river channel polygons were extracted across any batch.")

    # Active reach guide line for the entire selected range
    # Active reach guide line for the entire selected range
    active_start_m = (start_tile - 1) * (tile_size_km - overlap_km) * 1000.0
    active_end_m = min(guide_line_3857.length, end_tile * (tile_size_km - overlap_km) * 1000.0 + overlap_km * 1000.0)
    active_guide = substring(guide_line_3857, active_start_m, active_end_m)
    log_msg(f"Total Corridor Guide Line Length: {active_guide.length / 1000.0:.2f} km")

    # Topographic Constraint Engine Initialization (Static physical barrier boundary)
    log_msg("\n--- Initializing Topographic Constraint Engine (DEM Hard Barrier) ---")
    mountain_barrier = None
    is_mountain_gorge = False
    regime_name = "Alluvial_Plain"
    try:
        dem_path = fetch_or_load_dem(
            guide_line_wgs84=guide_line_wgs84,
            target_crs="EPSG:3857",
            prefer_cloud=True
        )
        if dem_path:
            regime_info = detect_valley_confinement(active_guide, dem_path, proj_crs="EPSG:3857")
            regime_name = regime_info.get("regime", "Alluvial_Plain")
            is_mountain_gorge = bool(regime_info.get("is_mountain_gorge", False))
            log_msg(f"Geomorphic Regime Detected: {regime_name} (Mean Valley Relief = {regime_info.get('mean_relief_m', 0.0):.1f}m, Is Gorge = {is_mountain_gorge})")

            mountain_barrier = build_topographic_barrier_polygon(
                guide_line=active_guide,
                dem_path=dem_path,
                proj_crs="EPSG:3857",
                barrier_relief_m=30.0
            )
            if mountain_barrier:
                log_msg(f"Topographic Hard Barrier Active: Area = {mountain_barrier.area/1e6:.2f} km^2.")
    except Exception as dem_e:
        log_msg(f"Topographic constraint setup encountered an issue (falling back to unconstrained): {dem_e}", level="WARNING")

    # 5. Whole-River Vector Fusion with Localized Gap Bridging
    log_msg(f"\n--- Phase 5: Fusing {len(all_batch_channel_polys)} River Channel Polygons into Continuous Corridor ---")
    solid_channel, gap_connectors = bridge_channel_gaps(
        channel_polygons=all_batch_channel_polys,
        guide_line=active_guide,
        bridge_width_m=70.0,
        welding_buffer_m=15.0,
        max_bridge_gap_m=25000.0,
        max_island_area_m2=1_000_000.0,
        min_braid_char_width_m=75.0,
        max_braid_dist_from_guide_m=2000.0
    )
    log_msg(f"Fused Solid River Channel Envelope Area: {solid_channel.area / 1e6:.2f} km^2 (injected {len(gap_connectors)} localized gap connectors)")

    # Solidify Channel Belt Envelope with Topographic Barrier Constraint
    clean_poly = close_channel_belt_envelope(
        poly=solid_channel,
        guide_line=active_guide,
        closing_radius_m=800.0,
        max_corridor_width_m=6500.0,
        mountain_barrier=mountain_barrier
    )
    if not clean_poly.is_valid:
        clean_poly = clean_poly.buffer(0)
    log_msg(f"Solidified Channel Belt Envelope Area: {clean_poly.area / 1e6:.2f} km^2 (constrained against mountain barriers)")

    # 6. Medial Axis Centerline & Bankline Generation
    log_msg("\n--- Phase 6: Medial Axis Centerline & Bankline Generation ---")
    lb_raw, rb_raw, c_raw = derive_banklines_transverse_cross_sections(
        river_poly=clean_poly,
        guide_line=active_guide,
        step_m=100.0,
        corridor_width_m=8000.0,
        solidify_envelope=False
    )
    log_msg("Derived Left Bank, Right Bank, and Centerline via Medial Axis & Jordan Curve Boundary Splitting.")

    # Tier 5: Boundary End-Cap Trimming (1.0 km)
    trim_dist_m = 1000.0
    lb_trimmed = tier5_trim_end_caps(lb_raw, trim_dist_m)
    rb_trimmed = tier5_trim_end_caps(rb_raw, trim_dist_m)
    c_trimmed = tier5_trim_end_caps(c_raw, trim_dist_m)

    # Phase 6b: Scale-Invariant Confluence & Canal Loop Pruning
    log_msg("\n--- Phase 6b: Scale-Invariant Confluence & Canal Loop Pruning ---")
    lb_pruned, lb_pruned_loops = prune_dimensionless_confluence_loops(
        bankline=lb_trimmed,
        guide_line=active_guide,
        opposite_bank=rb_trimmed,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        max_mouth_width_m=2500.0
    )
    rb_pruned, rb_pruned_loops = prune_dimensionless_confluence_loops(
        bankline=rb_trimmed,
        guide_line=active_guide,
        opposite_bank=lb_pruned,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
        regime=regime_name,
        max_mouth_width_m=2500.0
    )

    # Two-step Smoothing (Geomorphic Regime Adaptive)
    cell_size = 10.0
    lb_clean = smooth_bankline_two_step(lb_pruned, cell_size=cell_size, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name, opposite_bank=rb_pruned, mountain_barrier=mountain_barrier)
    rb_clean = smooth_bankline_two_step(rb_pruned, cell_size=cell_size, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name, opposite_bank=lb_pruned, mountain_barrier=mountain_barrier)
    c_clean = smooth_bankline_two_step(c_trimmed, cell_size=cell_size, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name)

    # Topological Invariant Enforcement: Guarantees LB ∩ RB = ∅
    lb_clean, rb_clean = enforce_non_crossing_banks(lb_clean, rb_clean, lb_trimmed, rb_trimmed)
    assert not lb_clean.crosses(rb_clean), "Topological violation: Banks must not cross!"

    log_msg(f"Final Smoothed Left Bank Length:  {lb_clean.length / 1000.0:.2f} km")
    log_msg(f"Final Smoothed Right Bank Length: {rb_clean.length / 1000.0:.2f} km")
    log_msg(f"Final Smoothed Centerline Length: {c_clean.length / 1000.0:.2f} km")

    # 9. Export to Geodatabase
    log_msg(f"\n--- Phase 7: Exporting to Geodatabase ({out_gdb}) ---")
    sr_3857 = arcpy.SpatialReference(3857)

    bank_fields = [
        ("Year", "SHORT"),
        ("Date", "TEXT"),
        ("Months_Count", "SHORT"),
        ("Sensor", "TEXT"),
        ("Length_km", "DOUBLE"),
        ("DSAS_date", "TEXT"),
        ("DSAS_uncy", "DOUBLE")
    ]

    fc_lb_name = "Ganga_2022_Left_Bank"
    fc_rb_name = "Ganga_2022_Right_Bank"
    fc_c_name = "Ganga_2022_Centerline"
    fc_poly_name = "Ganga_2022_Water_Envelope"

    fc_lb = ensure_feature_class(out_gdb, fc_lb_name, "POLYLINE", sr_3857, bank_fields)
    fc_rb = ensure_feature_class(out_gdb, fc_rb_name, "POLYLINE", sr_3857, bank_fields)
    fc_c = ensure_feature_class(out_gdb, fc_c_name, "POLYLINE", sr_3857, [("Year", "SHORT"), ("Length_km", "DOUBLE")])
    fc_poly = ensure_feature_class(out_gdb, fc_poly_name, "POLYGON", sr_3857, [("Year", "SHORT"), ("Area_sqkm", "DOUBLE")])

    # Feature classes for pruned loops & identified canals
    loop_fields = [
        ("Bank", "TEXT"),
        ("Length_km", "DOUBLE"),
        ("Mouth_m", "DOUBLE"),
        ("DeltaGuide_m", "DOUBLE"),
        ("Xi", "DOUBLE"),
        ("Eta", "DOUBLE"),
        ("Description", "TEXT")
    ]
    fc_pruned_lb = ensure_feature_class(out_gdb, "Ganga_2022_Pruned_Tributary_Canal_Loops_LB", "POLYLINE", sr_3857, loop_fields)
    fc_pruned_rb = ensure_feature_class(out_gdb, "Ganga_2022_Pruned_Tributary_Canal_Loops_RB", "POLYLINE", sr_3857, loop_fields)
    fc_pruned_polys = ensure_feature_class(out_gdb, "Ganga_2022_Identified_Canals_and_Tributaries", "POLYGON", sr_3857, loop_fields)

    # Clear existing rows before inserting new features
    for target_fc in [fc_lb, fc_rb, fc_c, fc_poly, fc_pruned_lb, fc_pruned_rb, fc_pruned_polys]:
        with arcpy.da.UpdateCursor(target_fc, ["OID@"]) as u_cur:
            for _ in u_cur:
                u_cur.deleteRow()

    date_str = "2022-10-15"
    sensor_name = "Sentinel-2 L2A (10m)"

    export_bankline_feature(fc_lb, lb_clean, 2022, date_str, 2, sensor_name, sr_3857)
    export_bankline_feature(fc_rb, rb_clean, 2022, date_str, 2, sensor_name, sr_3857)

    # Insert Centerline
    c_pts = [arcpy.Point(x, y) for x, y in c_clean.coords]
    with arcpy.da.InsertCursor(fc_c, ["SHAPE@", "Year", "Length_km"]) as cur:
        cur.insertRow([arcpy.Polyline(arcpy.Array(c_pts), sr_3857), 2022, round(c_clean.length / 1000.0, 3)])

    # Insert Water Polygon
    poly_pts = [arcpy.Point(x, y) for x, y in clean_poly.exterior.coords]
    with arcpy.da.InsertCursor(fc_poly, ["SHAPE@", "Year", "Area_sqkm"]) as cur:
        cur.insertRow([arcpy.Polygon(arcpy.Array(poly_pts), sr_3857), 2022, round(clean_poly.area / 1e6, 3)])

    # Insert Pruned Confluence & Canal Loops
    for bank_label, loops, fc_line in [
        ("Left Bank", lb_pruned_loops, fc_pruned_lb),
        ("Right Bank", rb_pruned_loops, fc_pruned_rb)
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

    with arcpy.da.InsertCursor(fc_pruned_polys, ["SHAPE@", "Bank", "Length_km", "Mouth_m", "DeltaGuide_m", "Xi", "Eta", "Description"]) as cur:
        for bank_label, loops in [("Left Bank", lb_pruned_loops), ("Right Bank", rb_pruned_loops)]:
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
                    except Exception:
                        pass

    log_msg("=" * 80)
    log_msg("GANGA 2022 BANKLINE EXTRACTION COMPLETED SUCCESSFULLY!")
    log_msg(f"Left Bank:       {fc_lb}")
    log_msg(f"Right Bank:      {fc_rb}")
    log_msg(f"Centerline:      {fc_c}")
    log_msg(f"Water Envelope:  {fc_poly}")
    log_msg("=" * 80)

    return {
        "left_bank": fc_lb,
        "right_bank": fc_rb,
        "centerline": fc_c,
        "water_envelope": fc_poly
    }


if __name__ == "__main__":
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description="Ganga River 2022 Bankline Extraction Pipeline")
    parser.add_argument("--guide", default=os.path.join(repo_root, "Ganga.gdb", "Ganga_Centerline_Simplified"))
    parser.add_argument("--out-gdb", default=os.path.join(repo_root, "Ganga.gdb"))
    parser.add_argument("--tiles-dir", default=os.path.join(repo_root, "scratch", "Ganga_2022_Tiles"))
    parser.add_argument("--start-tile", type=int, default=1)
    parser.add_argument("--end-tile", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)

    args = parser.parse_args()
    run_ganga_2022_pipeline(
        guide_path=args.guide,
        out_gdb=args.out_gdb,
        tiles_cache_dir=args.tiles_dir,
        start_tile=args.start_tile,
        end_tile=args.end_tile,
        workers=args.workers
    )
