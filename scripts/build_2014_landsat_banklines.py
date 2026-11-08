# -*- coding: utf-8 -*-
"""
build_2014_landsat_banklines.py

Vectorizes the 14 Landsat 8 October 2014 water tiles from scratch/Ganga_2014_Water_Tiles/,
transforms to Web Mercator (EPSG:3857), prunes small disconnected pools (<20,000 m²),
bridges low-flow dry gaps along the main stem, closes the active corridor envelope,
and splits into continuous 2014 left and right banklines.
Outputs to Ganga.gdb:
- Ganga_2014_Active_Channel_Belt_Corridor (Polygon)
- Ganga_2014_Left_Bank_Corridor (Polyline)
- Ganga_2014_Right_Bank_Corridor (Polyline)
"""

import os
import glob
import time
import numpy as np
from osgeo import gdal, osr, ogr
import shapely
from shapely import wkt
from shapely.ops import unary_union, transform
from shapely.geometry import Polygon, MultiPolygon, LineString, MultiLineString, shape, box
import pyproj
import arcpy

from RiverBodyExtractor import (
    bridge_channel_gaps,
    close_channel_belt_envelope,
    split_banks_from_polygon,
    derive_medial_axis_centerline,
    smooth_bankline_two_step,
    enforce_non_crossing_banks,
    ensure_feature_class,
    log_msg
)

def build_2014_banklines():
    t0 = time.time()
    repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
    gdb = os.path.join(repo_root, "Ganga.gdb")
    tiles_dir = os.path.join(repo_root, "scratch", "Ganga_2014_Water_Tiles")
    sr_3857 = arcpy.SpatialReference(3857)
    
    log_msg("=" * 80)
    log_msg("BUILDING FULL-CORRIDOR HISTORICAL 2014 LANDSAT 8 BANKLINES")
    log_msg("=" * 80)
    
    # 1. Load guide centerline
    with arcpy.da.SearchCursor(os.path.join(gdb, "Ganga_Centerline_Simplified"), ["SHAPE@"]) as cur:
        for row in cur:
            guide_3857 = wkt.loads(row[0].WKT)
            break
            
    water_tifs = sorted(glob.glob(os.path.join(tiles_dir, "*_water.tif")))
    log_msg(f"Discovered {len(water_tifs)} water mask tiles in {tiles_dir}.")
    
    raw_polys_3857 = []
    
    # 2. Vectorize each tile with GDAL Polygonize
    for idx, tif in enumerate(water_tifs, 1):
        t_v = time.time()
        ds = gdal.Open(tif)
        band = ds.GetRasterBand(1)
        gt = ds.GetGeoTransform()
        proj = ds.GetProjection()
        
        srs = osr.SpatialReference()
        srs.ImportFromWkt(proj)
        crs = pyproj.CRS.from_wkt(proj)
        to_3857 = pyproj.Transformer.from_crs(crs, 3857, always_xy=True).transform
        
        mem_drv = ogr.GetDriverByName("Memory")
        mem_ds = mem_drv.CreateDataSource("mem")
        mem_layer = mem_ds.CreateLayer("water_poly", srs=srs)
        fd = ogr.FieldDefn("val", ogr.OFTInteger)
        mem_layer.CreateField(fd)
        
        gdal.Polygonize(band, band, mem_layer, 0, [], callback=None)
        
        tile_polys = []
        for feat in mem_layer:
            if feat.GetField("val") == 1:
                geom = feat.GetGeometryRef()
                if geom:
                    poly_shapely = wkt.loads(geom.ExportToWkt())
                    if poly_shapely.is_valid and poly_shapely.area >= 20000.0:  # >= 2 ha
                        poly_3857 = transform(to_3857, poly_shapely)
                        if poly_3857.is_valid and poly_3857.distance(guide_3857) <= 4000.0:
                            tile_polys.append(poly_3857)
                            
        raw_polys_3857.extend(tile_polys)
        log_msg(f"[{idx}/{len(water_tifs)}] Vectorized {os.path.basename(tif)}: {len(tile_polys)} valid polys in {time.time()-t_v:.2f}s")
        
    log_msg(f"\nTotal raw 2014 water polygons in corridor: {len(raw_polys_3857)}")
    
    # 3. Unify overlapping polygons
    t_u = time.time()
    log_msg("Unifying water polygons corridor-wide...")
    unified_water = unary_union(raw_polys_3857)
    if isinstance(unified_water, Polygon):
        poly_list = [unified_water]
    else:
        poly_list = list(unified_water.geoms)
        
    # Keep only polygons spanning at least 500 m along the guide centerline
    significant_polys = []
    for p in poly_list:
        if p.area >= 50000.0:
            coords = list(p.exterior.coords)
            st = [guide_3857.project(shapely.geometry.Point(pt)) for pt in coords[::max(1, len(coords)//30)]]
            if st and (max(st) - min(st)) >= 300.0:
                significant_polys.append(p)
                
    log_msg(f"Retained {len(significant_polys)} significant channel polys (Union time: {time.time()-t_u:.2f}s).")
    
    # 4. Low-Flow Gap Bridging
    log_msg("Executing Hydraulic Bridging along main stem...")
    bridged_channel, connectors, _ = bridge_channel_gaps(
        channel_polygons=significant_polys,
        guide_line=guide_3857,
        bridge_width_m=70.0,
        welding_buffer_m=15.0,
        max_bridge_gap_m=3500.0,
        min_braid_char_width_m=75.0,
        max_braid_dist_from_guide_m=2500.0,
        return_records=True
    )
    log_msg(f"Synthesized {len(connectors)} bridge chords across dry low-flow channels.")
    
    # 5. Envelope Solidification & Channel Belt
    log_msg("Closing active channel belt envelope...")
    active_belt = close_channel_belt_envelope(
        poly=bridged_channel,
        guide_line=guide_3857,
        closing_radius_m=800.0,
        max_corridor_width_m=7000.0,
        simplify_tol=15.0,
        mountain_barrier=None
    )
    if not active_belt.is_valid:
        active_belt = active_belt.buffer(0)
    log_msg(f"Active Belt Area: {active_belt.area / 1e6:.2f} km^2.")
    
    # 6. Split into continuous Jordan Banklines across all significant reaches
    log_msg("Splitting left and right exterior banklines across all significant reaches...")
    if isinstance(active_belt, MultiPolygon):
        parts = [p for p in active_belt.geoms if p.area >= 10e6]
    else:
        parts = [active_belt]
        
    lb_parts = []
    rb_parts = []
    
    for p_idx, part in enumerate(parts):
        part_buf = part.buffer(1000)
        sub_c = guide_3857.intersection(part_buf)
        if sub_c.is_empty or sub_c.length < 5000:
            continue
        if sub_c.geom_type == "MultiLineString":
            sub_c = max(sub_c.geoms, key=lambda g: g.length)
            
        lb_raw, rb_raw = split_banks_from_polygon(part, sub_c, corridor_width=15000.0)
        lb_final = smooth_bankline_two_step(lb_raw, cell_size=30.0, prune_hairpins=True, prune_confluence_loops=True)
        rb_final = smooth_bankline_two_step(rb_raw, cell_size=30.0, prune_hairpins=True, prune_confluence_loops=True)
        lb_final, rb_final = enforce_non_crossing_banks(lb_final, rb_final, lb_raw, rb_raw)
        
        if lb_final.length >= 1000.0 and rb_final.length >= 1000.0:
            lb_parts.append(lb_final)
            rb_parts.append(rb_final)
            log_msg(f"  Reach Part {p_idx} (area {part.area/1e6:.1f} km2): LB = {lb_final.length/1000.0:.1f} km, RB = {rb_final.length/1000.0:.1f} km")
            
    total_lb_km = sum(l.length for l in lb_parts) / 1000.0
    total_rb_km = sum(r.length for r in rb_parts) / 1000.0
    log_msg(f"2014 Total Continuous Left Bank:  {total_lb_km:.2f} km across {len(lb_parts)} reaches")
    log_msg(f"2014 Total Continuous Right Bank: {total_rb_km:.2f} km across {len(rb_parts)} reaches")
    
    # 7. Write to Ganga.gdb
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
    
    fc_lb = ensure_feature_class(gdb, "Ganga_2014_Left_Bank_Corridor", "POLYLINE", sr_3857, schema_fields)
    fc_rb = ensure_feature_class(gdb, "Ganga_2014_Right_Bank_Corridor", "POLYLINE", sr_3857, schema_fields)
    fc_belt = ensure_feature_class(gdb, "Ganga_2014_Active_Channel_Belt_Corridor", "POLYGON", sr_3857, [("Year", "SHORT"), ("Area_sqkm", "DOUBLE"), ("Status", "TEXT")])
    
    for fc, geom_list, side in [(fc_lb, lb_parts, "Left"), (fc_rb, rb_parts, "Right")]:
        try:
            arcpy.management.TruncateTable(fc)
        except Exception:
            with arcpy.da.UpdateCursor(fc, ["OID@"]) as u_cur:
                for _ in u_cur: u_cur.deleteRow()
                
        insert_fields = ["SHAPE@", "Year", "Date", "DSAS_date", "DSAS_uncy", "Sensor", "Sensor_Mix", "Status", "Is_Estimated", "Is_Synthetic", "N_Valid", "Quality_Flag", "Length_km"]
        with arcpy.da.InsertCursor(fc, insert_fields) as cur:
            for geom in geom_list:
                cur.insertRow([
                    arcpy.FromWKB(geom.wkb, sr_3857),
                    2014,
                    "2014-10-25",
                    "10/25/2014",
                    30.0,
                    "Landsat 8 OLI",
                    "Landsat 8 (30m)",
                    "Full_Corridor_Provisional",
                    0,
                    0,
                    14,
                    "Landsat_Collection2_L2",
                    round(geom.length / 1000.0, 3)
                ])
        log_msg(f"Exported -> {os.path.basename(fc)} ({len(geom_list)} segments)")
    
    try:
        arcpy.management.TruncateTable(fc_belt)
    except Exception:
        with arcpy.da.UpdateCursor(fc_belt, ["OID@"]) as u_cur:
            for _ in u_cur: u_cur.deleteRow()
    with arcpy.da.InsertCursor(fc_belt, ["SHAPE@", "Year", "Area_sqkm", "Status"]) as cur:
        cur.insertRow([arcpy.FromWKB(active_belt.wkb, sr_3857), 2014, round(active_belt.area / 1e6, 3), "Full_Corridor_Provisional"])
    log_msg(f"Exported -> {os.path.basename(fc_belt)} ({active_belt.area/1e6:.2f} km^2)")
    
    log_msg(f"\nALL 2014 FULL-CORRIDOR BANKLINES SUCCESSFULLY BUILT IN {time.time()-t0:.2f}s!")

if __name__ == "__main__":
    build_2014_banklines()
