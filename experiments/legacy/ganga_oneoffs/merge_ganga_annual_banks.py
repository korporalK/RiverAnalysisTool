# -*- coding: utf-8 -*-
"""
merge_ganga_annual_banks.py

Combines Ganga 2014 (Provisional Landsat baseline) and Ganga 2022 (Definitive Sentinel-2 mosaic)
into master Annual_Left_Banks and Annual_Right_Banks feature classes in Ganga.gdb,
with complete DSAS and quality flag schema enforcement.
"""

import os
import sys
import arcpy

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from RiverBodyExtractor import ensure_feature_class, log_msg


def merge_annual_banklines(ganga_gdb: str = None):
    if ganga_gdb is None:
        ganga_gdb = os.path.join(repo_root, "Ganga.gdb")

    arcpy.env.overwriteOutput = True
    sr_3857 = arcpy.SpatialReference(3857)

    log_msg("=" * 80)
    log_msg("MERGING GANGA MULTI-EPOCH ANNUAL BANKLINES")
    log_msg(f"Target Database: {ganga_gdb}")
    log_msg("=" * 80)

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

    master_lb = ensure_feature_class(ganga_gdb, "Annual_Left_Banks", "POLYLINE", sr_3857, schema_fields)
    master_rb = ensure_feature_class(ganga_gdb, "Annual_Right_Banks", "POLYLINE", sr_3857, schema_fields)

    for master_fc, bank_type in [(master_lb, "Left"), (master_rb, "Right")]:
        try:
            arcpy.management.TruncateTable(master_fc)
        except Exception:
            with arcpy.da.UpdateCursor(master_fc, ["OID@"]) as u_cur:
                for _ in u_cur:
                    u_cur.deleteRow()

        master_fields = [f.name for f in arcpy.ListFields(master_fc)]
        candidate_fields = ["Year", "Date", "DSAS_date", "DSAS_uncy", "Sensor", "Sensor_Mix", "Status", "Is_Estimated", "Is_Synthetic", "N_Valid", "Quality_Flag", "Length_km"]
        active_f_names = [f for f in candidate_fields if f in master_fields]
        f_names = ["SHAPE@"] + active_f_names

        # Helper to dynamically read and transfer source attributes
        def append_source_bankline(src_fc, default_year, default_date, default_dsas_date, default_uncy, default_sensor, default_sensor_mix, default_status, default_is_est, default_is_synth, default_n_valid, default_q_flag):
            if not arcpy.Exists(src_fc):
                return
            src_fields = [f.name for f in arcpy.ListFields(src_fc)]
            
            with arcpy.da.SearchCursor(src_fc, ["SHAPE@"] + [f for f in candidate_fields if f in src_fields]) as s_cur:
                field_names = [f for f in candidate_fields if f in src_fields]
                with arcpy.da.InsertCursor(master_fc, f_names) as i_cur:
                    for row in s_cur:
                        val_map = dict(zip(field_names, row[1:]))
                        geom = row[0]
                        calc_len = round(geom.length / 1000.0, 3) if geom else 0.0

                        defaults = {
                            "Year": default_year,
                            "Date": default_date,
                            "DSAS_date": default_dsas_date,
                            "DSAS_uncy": default_uncy,
                            "Sensor": default_sensor,
                            "Sensor_Mix": default_sensor_mix,
                            "Status": default_status,
                            "Is_Estimated": default_is_est,
                            "Is_Synthetic": default_is_synth,
                            "N_Valid": default_n_valid,
                            "Quality_Flag": default_q_flag,
                            "Length_km": calc_len
                        }

                        row_vals = [geom]
                        for f in active_f_names:
                            row_vals.append(val_map.get(f, defaults.get(f)))

                        i_cur.insertRow(row_vals)

        # Append 2014 row
        src_2014 = os.path.join(ganga_gdb, f"Ganga_2014_{bank_type}_Bank")
        append_source_bankline(
            src_2014,
            default_year=2014,
            default_date="2014-10-27",
            default_dsas_date="10/27/2014",
            default_uncy=30.0,
            default_sensor="Landsat 8 OLI",
            default_sensor_mix="Landsat 8 (30m)",
            default_status="Provisional",
            default_is_est=1,
            default_is_synth=0,
            default_n_valid=1,
            default_q_flag="Provisional_Single_Snapshot_30m"
        )
        log_msg(f"Appended 2014 {bank_type} Bank (Provisional, 30m) to {os.path.basename(master_fc)}.")

        # Append 2022 row
        src_2022 = os.path.join(ganga_gdb, f"Ganga_2022_{bank_type}_Bank")
        append_source_bankline(
            src_2022,
            default_year=2022,
            default_date="2022-10-15",
            default_dsas_date="10/15/2022",
            default_uncy=10.0,
            default_sensor="Sentinel-2",
            default_sensor_mix="Sentinel-2 (10m)",
            default_status="Definitive",
            default_is_est=0,
            default_is_synth=0,
            default_n_valid=1,
            default_q_flag="Validated_Annual_Mosaic"
        )
        log_msg(f"Appended 2022 {bank_type} Bank to {os.path.basename(master_fc)}.")

        cnt = int(arcpy.management.GetCount(master_fc)[0])
        log_msg(f"Master {os.path.basename(master_fc)} total rows: {cnt}")

    log_msg("Multi-Epoch Master Banklines successfully created in Ganga.gdb.")


if __name__ == "__main__":
    merge_annual_banklines()
