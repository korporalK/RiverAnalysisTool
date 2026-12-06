# -*- coding: utf-8 -*-
"""
extract_ganga_2014_landsat.py

Dedicated extraction script for the 2014 Historical Landsat 8 baseline on the Ganga River.
- Uses corrected Landsat Collection 2 Level-2 QA_PIXEL bitmask (Bit 7 Water strictly preserved).
- Clips to the Middle Ganga reach intersecting the downloaded scene footprint (~405 km).
- Executes the synchronized 9-phase fluvial extraction engine.
- Flags the output with Provisional quality metadata (Status='Provisional', Is_Estimated=1, DSAS_uncy=30.0m).
- Exports directly to Ganga.gdb (Ganga_2014_Left_Bank, Ganga_2014_Right_Bank, etc.).
"""

import os
import sys
import time
import datetime
from typing import Dict, List, Tuple, Any, Optional

import arcpy
import pyproj
import numpy as np
import shapely
from shapely.geometry import Polygon, MultiPolygon, LineString, MultiLineString, Point, box, shape
from shapely.ops import transform, unary_union, substring
from shapely import wkt

# Add scripts directory to path
script_dir = os.path.dirname(os.path.abspath(__file__))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from RiverBodyExtractor import (
    tier1_bottleneck_pruning,
    tier2_reach_span_filter,
    tier3_eradicate_holes,
    bridge_channel_gaps,
    tier4_prune_tributary_stubs,
    close_channel_belt_envelope,
    split_banks_from_polygon,
    derive_medial_axis_centerline,
    tier5_trim_end_caps,
    prune_dimensionless_confluence_loops,
    smooth_bankline_two_step,
    enforce_non_crossing_banks,
    ensure_feature_class,
    log_msg
)
from DEMManager import fetch_or_load_dem
from TopographicConstraint import build_topographic_barrier_polygon, detect_valley_confinement


def extract_ganga_2014_landsat(
    mask_raster_path: str = None,
    guide_fc: str = None,
    out_gdb: str = None,
    buffer_corridor_km: float = 8.0
):
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if mask_raster_path is None:
        mask_raster_path = os.path.join(repo_root, "scratch", "test_landsat_download", "2014", "10", "test_water_mask_corrected.tif")
    if guide_fc is None:
        guide_fc = os.path.join(repo_root, "Ganga.gdb", "Ganga_Centerline_Simplified")
    if out_gdb is None:
        out_gdb = os.path.join(repo_root, "Ganga.gdb")

    arcpy.env.overwriteOutput = True
    sr_3857 = arcpy.SpatialReference(3857)

    log_msg("=" * 80)
    log_msg("GANGA 2014 HISTORICAL LANDSAT 8 EXTRACTION PIPELINE")
    log_msg(f"Mask Raster: {mask_raster_path}")
    log_msg(f"Guide Feature: {guide_fc}")
    log_msg(f"Target GDB: {out_gdb}")
    log_msg("=" * 80)

    # 1. Inspect Raster Extent and CRS
    r = arcpy.Raster(mask_raster_path)
    src_crs_code = r.spatialReference.factoryCode if r.spatialReference and r.spatialReference.factoryCode else 32644
    to_3857 = pyproj.Transformer.from_crs(src_crs_code, 3857, always_xy=True).transform
    from_3857 = pyproj.Transformer.from_crs(3857, src_crs_code, always_xy=True).transform

    minx_3857, miny_3857 = to_3857(r.extent.XMin, r.extent.YMin)
    maxx_3857, maxy_3857 = to_3857(r.extent.XMax, r.extent.YMax)
    scene_box_3857 = box(minx_3857, miny_3857, maxx_3857, maxy_3857)

    # 2. Load and Clip Ganga Guide Centerline to Scene Extent
    guide_pts = []
    with arcpy.da.SearchCursor(guide_fc, ["SHAPE@"]) as cur:
        for row in cur:
            for part in row[0]:
                guide_pts.extend([(pt.X, pt.Y) for pt in part if pt])
            break
    full_guide_line = LineString(guide_pts)
    log_msg(f"Full Ganga Guide Centerline: {full_guide_line.length / 1000.0:.2f} km")

    # Inset scene box slightly to avoid boundary tile edge artifacts
    safe_scene_box = scene_box_3857.buffer(-1000.0)
    reach_guide = full_guide_line.intersection(safe_scene_box)
    if hasattr(reach_guide, "geoms"):
        # Select the longest continuous segment
        reach_guide = max(reach_guide.geoms, key=lambda g: g.length)

    log_msg(f"Intersected Active Reach Guide Line: {reach_guide.length / 1000.0:.2f} km")

    # 3. Polygonize Water Mask (Value = 1)
    log_msg("\n--- Phase 1: Polygonizing Water Mask Raster ---")
    temp_poly_fc = "in_memory/temp_landsat_2014_poly"
    if arcpy.Exists(temp_poly_fc):
        arcpy.management.Delete(temp_poly_fc)

    arcpy.conversion.RasterToPolygon(mask_raster_path, temp_poly_fc, "SIMPLIFY", "Value")

    raw_polys = []
    corridor_envelope = reach_guide.buffer(buffer_corridor_km * 1000.0)
    with arcpy.da.SearchCursor(temp_poly_fc, ["gridcode", "SHAPE@"]) as cur:
        for row in cur:
            if row[0] == 1:
                geom = row[1]
                try:
                    s_p = shape(geom.__geo_interface__)
                except Exception:
                    try:
                        s_p = wkt.loads(geom.WKT)
                    except Exception:
                        s_p = None
                if s_p is None or s_p.is_empty:
                    continue
                s_p_3857 = transform(to_3857, s_p)
                if not s_p_3857.is_valid:
                    s_p_3857 = shapely.make_valid(s_p_3857)
                if s_p_3857.intersects(corridor_envelope):
                    inter = s_p_3857.intersection(corridor_envelope)
                    if hasattr(inter, "geoms"):
                        for sub_p in inter.geoms:
                            if isinstance(sub_p, Polygon) and sub_p.area >= 20000.0:
                                raw_polys.append(sub_p)
                    elif isinstance(inter, Polygon) and inter.area >= 20000.0:
                        raw_polys.append(inter)

    if arcpy.Exists(temp_poly_fc):
        arcpy.management.Delete(temp_poly_fc)

    log_msg(f"Extracted {len(raw_polys)} water polygons inside corridor envelope.")

    # 4. Geomorphic Cleaning (Tiers 2 & 3: Reach Span Filter & Hole Elimination)
    log_msg("\n--- Phase 2-4: Tiers 1-3 Cleaning (Reach Span & Hole Elimination) ---")
    sub_corridor = reach_guide.buffer(buffer_corridor_km * 1000.0)
    primary_candidates = [p for p in raw_polys if p.area >= 500_000.0 and p.intersects(sub_corridor)]
    if not primary_candidates and raw_polys:
        primary_candidates = [max(raw_polys, key=lambda p: p.area)]
    primary_anchor = unary_union(primary_candidates) if primary_candidates else None

    kept_polys = []
    for p in raw_polys:
        if p.intersects(sub_corridor):
            if primary_anchor is not None and p.area < 500_000.0:
                if p.distance(primary_anchor) > 1000.0:
                    continue
            coords = list(p.exterior.coords)
            step = max(1, len(coords) // 50)
            st = [reach_guide.project(Point(pt)) for pt in coords[::step]]
            if st:
                span = max(st) - min(st)
                if span >= 500.0:
                    kept_polys.append(p)

    if not kept_polys and raw_polys:
        kept_polys = [max(raw_polys, key=lambda p: p.area)]

    solid_polys = [tier3_eradicate_holes(p, max_island_area_m2=10_000_000.0) for p in kept_polys]
    log_msg(f"Retained {len(solid_polys)} solid channel polygons spanning reach.")

    # 5. Whole-Reach Bridging & Corridor Closing
    log_msg("\n--- Phase 5: Hydraulic Geometry Bridging & Corridor Closing ---")
    bridged_channel, gap_connectors, connector_records = bridge_channel_gaps(
        channel_polygons=solid_polys,
        guide_line=reach_guide,
        bridge_width_m=70.0,
        welding_buffer_m=15.0,
        max_bridge_gap_m=3000.0,
        min_braid_char_width_m=75.0,
        max_braid_dist_from_guide_m=2000.0,
        return_records=True
    )

    clean_poly = close_channel_belt_envelope(
        poly=bridged_channel,
        guide_line=reach_guide,
        closing_radius_m=800.0,
        max_corridor_width_m=6500.0,
        simplify_tol=15.0,
        mountain_barrier=None
    )
    if not clean_poly.is_valid:
        clean_poly = clean_poly.buffer(0)
    log_msg(f"Solidified Channel Belt Envelope Area: {clean_poly.area / 1e6:.2f} km^2.")

    # 6. Centerline & Jordan Split Banklines
    log_msg("\n--- Phase 6: Jordan Curve Boundary Split & Medial Axis ---")
    lb_raw, rb_raw = split_banks_from_polygon(clean_poly, reach_guide, corridor_width=15000.0)
    c_raw = derive_medial_axis_centerline(clean_poly, reach_guide, sample_spacing=60.0)

    # 7. Tier 5 Boundary End-Cap Trimming (1.0 km)
    log_msg("\n--- Phase 7: 1.0 km Boundary End-Cap Trimming ---")
    trim_dist_m = 1000.0
    lb_trimmed = tier5_trim_end_caps(lb_raw, trim_dist_m)
    rb_trimmed = tier5_trim_end_caps(rb_raw, trim_dist_m)
    c_trimmed = tier5_trim_end_caps(c_raw, trim_dist_m)

    # 8. Phase 8: Confluence Loop & Canal Pruning (Root-Snapping)
    log_msg("\n--- Phase 8: Confluence Loop & Canal Pruning ---")
    lb_pruned, _ = prune_dimensionless_confluence_loops(
        bankline=lb_trimmed,
        guide_line=reach_guide,
        opposite_bank=rb_trimmed,
        mountain_barrier=None,
        is_mountain_gorge=False,
        regime="Alluvial_Plain",
        max_mouth_width_m=2500.0
    )
    rb_pruned, _ = prune_dimensionless_confluence_loops(
        bankline=rb_trimmed,
        guide_line=reach_guide,
        opposite_bank=lb_pruned,
        mountain_barrier=None,
        is_mountain_gorge=False,
        regime="Alluvial_Plain",
        max_mouth_width_m=2500.0
    )

    # 9. Phase 9: Single-Pass Smoothing & Non-Crossing Invariant
    log_msg("\n--- Phase 9: Smoothing & Non-Crossing Invariant ---")
    cell_size = 30.0  # Native Landsat resolution
    lb_final = smooth_bankline_two_step(lb_pruned, cell_size=cell_size, prune_hairpins=False, prune_confluence_loops=False)
    rb_final = smooth_bankline_two_step(rb_pruned, cell_size=cell_size, prune_hairpins=False, prune_confluence_loops=False)
    c_final = smooth_bankline_two_step(c_trimmed, cell_size=cell_size, prune_hairpins=False, prune_confluence_loops=False)

    lb_final, rb_final = enforce_non_crossing_banks(lb_final, rb_final, lb_pruned, rb_pruned)
    log_msg(f"2014 Left Bank Length:  {lb_final.length / 1000.0:.2f} km")
    log_msg(f"2014 Right Bank Length: {rb_final.length / 1000.0:.2f} km")
    log_msg(f"2014 Centerline Length: {c_final.length / 1000.0:.2f} km")

    # 10. Write to Ganga.gdb with Provisional Quality Schema
    log_msg(f"\n--- Writing 2014 Features to {out_gdb} with Provisional Quality Schema ---")
    schema_fields = [
        ("Year", "SHORT"),
        ("Date", "TEXT"),
        ("DSAS_date", "TEXT"),
        ("DSAS_uncy", "DOUBLE"),
        ("Sensor", "TEXT"),
        ("Sensor_Mix", "TEXT"),
        ("Status", "TEXT"),
        ("Is_Estimated", "SHORT"),
        ("Is_Synthetic", "SHORT"),
        ("N_Valid", "SHORT"),
        ("Quality_Flag", "TEXT"),
        ("Length_km", "DOUBLE")
    ]

    fc_lb = ensure_feature_class(out_gdb, "Ganga_2014_Left_Bank", "POLYLINE", sr_3857, schema_fields)
    fc_rb = ensure_feature_class(out_gdb, "Ganga_2014_Right_Bank", "POLYLINE", sr_3857, schema_fields)
    fc_c  = ensure_feature_class(out_gdb, "Ganga_2014_Centerline", "POLYLINE", sr_3857, [("Year", "SHORT"), ("Length_km", "DOUBLE"), ("Status", "TEXT")])
    fc_env = ensure_feature_class(out_gdb, "Ganga_2014_Water_Envelope", "POLYGON", sr_3857, [("Year", "SHORT"), ("Area_sqkm", "DOUBLE"), ("Status", "TEXT")])

    connectors_union = None
    if gap_connectors:
        try:
            connectors_union = unary_union(gap_connectors)
        except Exception:
            connectors_union = None

    for fc, geom, length_km in [
        (fc_lb, lb_final, lb_final.length / 1000.0),
        (fc_rb, rb_final, rb_final.length / 1000.0)
    ]:
        try:
            arcpy.management.TruncateTable(fc)
        except Exception:
            with arcpy.da.UpdateCursor(fc, ["OID@"]) as u_cur:
                for _ in u_cur:
                    u_cur.deleteRow()
        
        is_synth = 0
        if connectors_union is not None and geom is not None:
            try:
                if geom.intersects(connectors_union):
                    is_synth = 1
            except Exception:
                pass

        status_str = "Contains_Synthetic_Bridge" if is_synth else "Provisional"
        q_flag = "Synthetic_Bridged_Segment" if is_synth else "Provisional_Single_Snapshot_30m"

        insert_fields = ["SHAPE@", "Year", "Date", "DSAS_date", "DSAS_uncy", "Sensor", "Sensor_Mix", "Status", "Is_Estimated", "Is_Synthetic", "N_Valid", "Quality_Flag", "Length_km"]
        with arcpy.da.InsertCursor(fc, insert_fields) as cur:
            cur.insertRow([
                arcpy.FromWKB(geom.wkb, sr_3857),
                2014,
                "2014-10-27",
                "10/27/2014",
                30.0,
                "Landsat 8 OLI",
                "Landsat 8 (30m)",
                status_str,
                1,
                is_synth,
                1,
                q_flag,
                round(length_km, 3)
            ])
        log_msg(f"Written -> {os.path.basename(fc)} (Status={status_str}, DSAS_uncy=30.0m, Is_Synthetic={is_synth})")

    # Centerline & Water Envelope
    try:
        arcpy.management.TruncateTable(fc_c)
    except Exception:
        with arcpy.da.UpdateCursor(fc_c, ["OID@"]) as u_cur:
            for _ in u_cur:
                u_cur.deleteRow()
    with arcpy.da.InsertCursor(fc_c, ["SHAPE@", "Year", "Length_km", "Status"]) as cur:
        cur.insertRow([arcpy.FromWKB(c_final.wkb, sr_3857), 2014, round(c_final.length / 1000.0, 3), "Provisional"])

    try:
        arcpy.management.TruncateTable(fc_env)
    except Exception:
        with arcpy.da.UpdateCursor(fc_env, ["OID@"]) as u_cur:
            for _ in u_cur:
                u_cur.deleteRow()
    with arcpy.da.InsertCursor(fc_env, ["SHAPE@", "Year", "Area_sqkm", "Status"]) as cur:
        cur.insertRow([arcpy.FromWKB(clean_poly.wkb, sr_3857), 2014, round(clean_poly.area / 1e6, 3), "Provisional"])

    log_msg("2014 Extraction completed successfully.")
    return {
        "left_bank": fc_lb,
        "right_bank": fc_rb,
        "centerline": fc_c,
        "water_envelope": fc_env
    }


if __name__ == "__main__":
    extract_ganga_2014_landsat()
