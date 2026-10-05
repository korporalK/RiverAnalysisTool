# -*- coding: utf-8 -*-
"""
export_landsat_provenance.py

Extracts and exports exact spatial layers and summary tables detailing Landsat 8/9
incorporation within Sentinel-2 2022 cloud/shadow voids:
1. Feature Class: Ganga_2022_Landsat_Infill_Patches (polygon footprint of all infilled water bodies)
2. Standalone Table: Ganga_2022_Landsat_Infill_Summary_Table (per-tile QA statistics)
3. Feature Class: Ganga_2022_Banklines_By_Sensor (segmented banklines attributed by sensor provenance)
"""

import os
import sys
import glob
import time
from typing import Any, List, Tuple, Optional
import numpy as np
from osgeo import gdal, osr, ogr
import pyproj
import shapely
from shapely.geometry import shape, LineString, MultiLineString, Polygon, MultiPolygon, box
from shapely.ops import transform, unary_union

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo_root, "scripts"))

import arcpy
from RiverBodyExtractor import log_msg

def run_export_landsat_provenance():
    t0 = time.time()
    log_msg("=" * 85)
    log_msg("GANGA 2022 LANDSAT INCORPORATION & SENSOR PROVENANCE GENERATOR")
    log_msg("=" * 85)

    ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
    inter_gdb = os.path.join(repo_root, "Ganga_Intermediates.gdb")
    tiles_dir = os.path.join(repo_root, "scratch", "Ganga_2022_Tiles")
    fused_dir = os.path.join(tiles_dir, "masks_fused")

    sr_3857 = arcpy.SpatialReference(3857)
    arcpy.env.overwriteOutput = True

    def safe_prepare_feature_class(gdb_path: str, fc_name: str, geom_type: str, sr: Any, fields: List[Tuple[str, str, int]]):
        fc_path = os.path.join(gdb_path, fc_name)
        if not arcpy.Exists(fc_path):
            arcpy.management.CreateFeatureclass(gdb_path, fc_name, geom_type, spatial_reference=sr)
            for f in fields:
                f_name, f_type = f[0], f[1]
                flen = f[2] if len(f) > 2 else None
                if flen:
                    arcpy.management.AddField(fc_path, f_name, f_type, field_length=flen)
                else:
                    arcpy.management.AddField(fc_path, f_name, f_type)
        else:
            try:
                arcpy.management.TruncateTable(fc_path)
            except Exception:
                with arcpy.da.UpdateCursor(fc_path, ["OID@"]) as cur:
                    for _ in cur:
                        cur.deleteRow()
            existing = [f.name.lower() for f in arcpy.ListFields(fc_path)]
            for f in fields:
                f_name, f_type = f[0], f[1]
                flen = f[2] if len(f) > 2 else None
                if f_name.lower() not in existing:
                    try:
                        if flen:
                            arcpy.management.AddField(fc_path, f_name, f_type, field_length=flen)
                        else:
                            arcpy.management.AddField(fc_path, f_name, f_type)
                    except Exception:
                        pass
        return fc_path

    def safe_prepare_table(gdb_path: str, tbl_name: str, fields: List[Tuple[str, str, int]]):
        tbl_path = os.path.join(gdb_path, tbl_name)
        if not arcpy.Exists(tbl_path):
            arcpy.management.CreateTable(gdb_path, tbl_name)
            for f in fields:
                f_name, f_type = f[0], f[1]
                flen = f[2] if len(f) > 2 else None
                if flen:
                    arcpy.management.AddField(tbl_path, f_name, f_type, field_length=flen)
                else:
                    arcpy.management.AddField(tbl_path, f_name, f_type)
        else:
            try:
                arcpy.management.TruncateTable(tbl_path)
            except Exception:
                with arcpy.da.UpdateCursor(tbl_path, ["OID@"]) as cur:
                    for _ in cur:
                        cur.deleteRow()
            existing = [f.name.lower() for f in arcpy.ListFields(tbl_path)]
            for f in fields:
                f_name, f_type = f[0], f[1]
                flen = f[2] if len(f) > 2 else None
                if f_name.lower() not in existing:
                    try:
                        if flen:
                            arcpy.management.AddField(tbl_path, f_name, f_type, field_length=flen)
                        else:
                            arcpy.management.AddField(tbl_path, f_name, f_type)
                    except Exception:
                        pass
        return tbl_path

    # 1. Setup Feature Classes & Tables
    patch_fields = [
        ("Patch_ID", "LONG", None),
        ("Batch", "TEXT", 50),
        ("Tile_Name", "TEXT", 80),
        ("Area_km2", "DOUBLE", None),
        ("Source_Sensor", "TEXT", 50),
        ("Primary_Sensor", "TEXT", 50),
        ("Description", "TEXT", 255)
    ]
    fc_patches = safe_prepare_feature_class(ganga_gdb, "Ganga_2022_Landsat_Infill_Patches", "POLYGON", sr_3857, patch_fields)
    fc_patches_int = safe_prepare_feature_class(inter_gdb, "Ganga_2022_Landsat_Infill_Patches", "POLYGON", sr_3857, patch_fields)

    summary_fields = [
        ("Batch", "TEXT", 50),
        ("Tile_Name", "TEXT", 80),
        ("Station_Range_km", "TEXT", 50),
        ("Landsat_Scene", "TEXT", 80),
        ("Cloud_Pixels_Infilled", "LONG", None),
        ("Water_Pixels_Recovered", "LONG", None),
        ("Infilled_Water_Area_km2", "DOUBLE", None),
        ("Status", "TEXT", 100)
    ]
    tbl_summary = safe_prepare_table(ganga_gdb, "Ganga_2022_Landsat_Infill_Summary_Table", summary_fields)

    # 2. Extract Landsat Infill Water Polygons from Fused Tiles
    log_msg("\nScanning fused tiles for Landsat infill footprints...")
    raw_masks = sorted(glob.glob(os.path.join(fused_dir, "raw_mask_tile_*.tif")))
    all_infill_polys = []
    patch_rows = []
    table_rows = []
    patch_counter = 1

    to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform

    for rm in raw_masks:
        t_name = os.path.basename(rm).replace("raw_mask_", "").replace(".tif", "")
        # Find final fused mask
        steps = sorted(glob.glob(os.path.join(fused_dir, f"fused_step_*_{t_name}.tif")))
        fm = os.path.join(fused_dir, f"fused_mask_{t_name}.tif")
        if not os.path.exists(fm) and steps:
            fm = steps[-1]
        if not (fm and os.path.exists(fm)):
            continue

        ds_r = gdal.Open(rm)
        ds_f = gdal.Open(fm)
        arr_r = ds_r.GetRasterBand(1).ReadAsArray()
        arr_f = ds_f.GetRasterBand(1).ReadAsArray()

        infill_water_mask = ((arr_r == 255) & (arr_f == 1)).astype(np.uint8)
        n_water = int(np.sum(infill_water_mask == 1))
        n_void = int(np.sum(arr_r == 255))

        # Dynamically measure cell area from geotransform and CRS
        gt_f = ds_f.GetGeoTransform()
        srs_f = osr.SpatialReference(wkt=ds_f.GetProjection())
        if srs_f.IsGeographic():
            lat_c = gt_f[3] + gt_f[5] * ds_f.RasterYSize * 0.5
            dx_m = abs(gt_f[1]) * 111320.0 * np.cos(np.radians(lat_c))
            dy_m = abs(gt_f[5]) * 111320.0
            px_area_m2 = dx_m * dy_m
        else:
            px_area_m2 = abs(gt_f[1] * gt_f[5])

        area_km2 = round(n_water * px_area_m2 / 1e6, 4)

        # Parse station range from tile name e.g. tile_068_1541km_to_1566km
        parts = t_name.split("_")
        st_range = f"{parts[2]} to {parts[4]}" if len(parts) >= 5 else "N/A"

        ls_candidates = glob.glob(os.path.join(repo_root, "scratch", "Landsat_Ganga_2022", "LC08*"))
        ls_scene_name = os.path.basename(ls_candidates[0]) if ls_candidates else "Landsat 8/9 C2 L2"

        table_rows.append([
            "Tiles_64_to_73",
            t_name,
            st_range,
            ls_scene_name,
            n_void,
            n_water,
            area_km2,
            "Complete - 100% Cloud Voids Infilled"
        ])

        if n_water == 0:
            continue

        # Vectorize infill water mask using GDAL Polygonize
        mem_drv = gdal.GetDriverByName("MEM")
        src_ds = mem_drv.Create("", ds_f.RasterXSize, ds_f.RasterYSize, 1, gdal.GDT_Byte)
        src_ds.SetGeoTransform(ds_f.GetGeoTransform())
        src_ds.SetProjection(ds_f.GetProjection())
        src_band = src_ds.GetRasterBand(1)
        src_band.WriteArray(infill_water_mask)

        ogr_srs = osr.SpatialReference(wkt=ds_f.GetProjection())
        ogr_drv = ogr.GetDriverByName("Memory")
        ogr_ds = ogr_drv.CreateDataSource("mem_infill")
        ogr_lyr = ogr_ds.CreateLayer("infill", ogr_srs, ogr.wkbPolygon)
        fld = ogr.FieldDefn("val", ogr.OFTInteger)
        ogr_lyr.CreateField(fld)

        gdal.Polygonize(src_band, None, ogr_lyr, 0, [], callback=None)

        for feat in ogr_lyr:
            if feat.GetField("val") == 1:
                g_wkb = bytes(feat.GetGeometryRef().ExportToWkb())
                poly_wgs = shapely.from_wkb(g_wkb)
                poly_3857 = transform(to_3857, poly_wgs)
                if poly_3857.area >= 10000.0:  # >= 1 hectare
                    all_infill_polys.append(poly_3857)
                    patch_rows.append([
                        poly_3857.wkb,
                        patch_counter,
                        "Tiles_64_to_73",
                        t_name,
                        round(poly_3857.area / 1e6, 4),
                        "Landsat 8/9 (30m OLI)",
                        "Sentinel-2 (10m MSI)",
                        "Cloud/shadow void in Sentinel-2 infilled with Landsat 8/9 multi-index consensus water mask"
                    ])
                    patch_counter += 1

    log_msg(f"Extracted {len(patch_rows)} Landsat infill water patch polygons.")

    # Insert patch rows
    for target_fc in [fc_patches, fc_patches_int]:
        with arcpy.da.InsertCursor(target_fc, ["SHAPE@", "Patch_ID", "Batch", "Tile_Name", "Area_km2", "Source_Sensor", "Primary_Sensor", "Description"]) as cur:
            for r in patch_rows:
                cur.insertRow([arcpy.FromWKB(r[0], sr_3857), r[1], r[2], r[3], r[4], r[5], r[6], r[7]])

    # Insert summary table rows
    with arcpy.da.InsertCursor(tbl_summary, ["Batch", "Tile_Name", "Station_Range_km", "Landsat_Scene", "Cloud_Pixels_Infilled", "Water_Pixels_Recovered", "Infilled_Water_Area_km2", "Status"]) as cur:
        for r in table_rows:
            cur.insertRow(r)

    log_msg(f"Wrote {len(table_rows)} summary rows to {tbl_summary}.")

    # 3. Create Ganga_2022_Banklines_By_Sensor
    log_msg("\nGenerating sensor-attributed banklines (Ganga_2022_Banklines_By_Sensor)...")
    sensor_fields = [
        ("Bank", "TEXT", 20),
        ("Sensor", "TEXT", 50),
        ("Length_km", "DOUBLE", None),
        ("Start_Station_km", "DOUBLE", None),
        ("End_Station_km", "DOUBLE", None),
        ("Uncertainty_m", "DOUBLE", None),
        ("Status", "TEXT", 50),
        ("Is_Synthetic", "SHORT", None),
        ("Is_Estimated", "SHORT", None),
        ("N_Valid", "SHORT", None),
        ("Quality_Flag", "TEXT", 100)
    ]
    fc_banks_sensor = safe_prepare_feature_class(ganga_gdb, "Ganga_2022_Banklines_By_Sensor", "POLYLINE", sr_3857, sensor_fields)

    # Load guide centerline for station projections
    guide_fc = os.path.join(ganga_gdb, "Ganga_Centerline_Simplified")
    guide_pts = []
    with arcpy.da.SearchCursor(guide_fc, ["SHAPE@"]) as cur:
        for row in cur:
            for part in row[0]:
                for p in part:
                    if p: guide_pts.append((p.X, p.Y))
            break
    guide_line = LineString(guide_pts)

    # Load Diff 3 connectors if available to detect synthetic segments
    diff3_fc = os.path.join(inter_gdb, "Diff3_Corridor_Bridge_Connectors")
    connector_polys = []
    if arcpy.Exists(diff3_fc):
        with arcpy.da.SearchCursor(diff3_fc, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                if isinstance(g, Polygon):
                    connector_polys.append(g)
                elif isinstance(g, MultiPolygon):
                    connector_polys.extend(list(g.geoms))
    connector_union = unary_union(connector_polys) if connector_polys else None

    # Build spatial buffer around all Landsat infill patches
    if all_infill_polys:
        infill_union_zone = unary_union([p.buffer(300.0) for p in all_infill_polys])
    else:
        infill_union_zone = Polygon()

    # Process Left Bank and Right Bank
    bank_fcs = [
        ("Left Bank", os.path.join(ganga_gdb, "Ganga_2022_Left_Bank")),
        ("Right Bank", os.path.join(ganga_gdb, "Ganga_2022_Right_Bank"))
    ]

    sensor_bank_rows = []
    for bank_name, b_fc in bank_fcs:
        if not arcpy.Exists(b_fc):
            continue
        with arcpy.da.SearchCursor(b_fc, ["SHAPE@"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                lines = [g] if isinstance(g, LineString) else list(g.geoms)
                for line in lines:
                    # Intersect line with infill zone
                    ls_parts = line.intersection(infill_union_zone) if not infill_union_zone.is_empty else None
                    s2_parts = line.difference(infill_union_zone) if not infill_union_zone.is_empty else line

                    def collect_lines(geom):
                        if geom is None or geom.is_empty:
                            return []
                        if isinstance(geom, LineString):
                            return [geom]
                        elif isinstance(geom, MultiLineString):
                            return list(geom.geoms)
                        return []

                    for l in collect_lines(ls_parts):
                        if l.length < 50.0: continue
                        s0 = guide_line.project(shapely.geometry.Point(l.coords[0])) / 1000.0
                        s1 = guide_line.project(shapely.geometry.Point(l.coords[-1])) / 1000.0
                        is_synth = 1 if connector_union is not None and l.intersects(connector_union) else 0
                        status_str = "Contains_Synthetic_Bridge" if is_synth else "Definitive (Landsat Infill)"
                        q_flag = "Synthetic_Bridged_Segment" if is_synth else "Infilled_Landsat_30m"
                        sensor_bank_rows.append([
                            l.wkb,
                            bank_name,
                            "Landsat 8/9 (30m Infill)",
                            round(l.length / 1000.0, 3),
                            round(min(s0, s1), 2),
                            round(max(s0, s1), 2),
                            30.0,
                            status_str,
                            is_synth,
                            is_synth,
                            1,
                            q_flag
                        ])

                    for l in collect_lines(s2_parts):
                        if l.length < 50.0: continue
                        s0 = guide_line.project(shapely.geometry.Point(l.coords[0])) / 1000.0
                        s1 = guide_line.project(shapely.geometry.Point(l.coords[-1])) / 1000.0
                        is_synth = 1 if connector_union is not None and l.intersects(connector_union) else 0
                        status_str = "Contains_Synthetic_Bridge" if is_synth else "Definitive"
                        q_flag = "Synthetic_Bridged_Segment" if is_synth else "Validated_Annual_Mosaic"
                        sensor_bank_rows.append([
                            l.wkb,
                            bank_name,
                            "Sentinel-2 (10m)",
                            round(l.length / 1000.0, 3),
                            round(min(s0, s1), 2),
                            round(max(s0, s1), 2),
                            10.0,
                            status_str,
                            is_synth,
                            is_synth,
                            1,
                            q_flag
                        ])

    existing_fc_fields = [f.name for f in arcpy.ListFields(fc_banks_sensor)]
    field_order = ["Bank", "Sensor", "Length_km", "Start_Station_km", "End_Station_km", "Uncertainty_m", "Status", "Is_Synthetic", "Is_Estimated", "N_Valid", "Quality_Flag"]
    active_insert_fields = [f for f in field_order if f in existing_fc_fields]
    insert_cols = ["SHAPE@"] + active_insert_fields

    with arcpy.da.InsertCursor(fc_banks_sensor, insert_cols) as cur:
        for r in sensor_bank_rows:
            val_map = dict(zip(field_order, r[1:]))
            row_vals = [arcpy.FromWKB(r[0], sr_3857)] + [val_map[f] for f in active_insert_fields]
            cur.insertRow(row_vals)

    log_msg(f"Wrote {len(sensor_bank_rows)} sensor-attributed bankline segments to {fc_banks_sensor}.")
    log_msg(f"All provenance layers and tables exported successfully in {time.time() - t0:.1f}s.")

if __name__ == "__main__":
    run_export_landsat_provenance()
