# -*- coding: utf-8 -*-
"""
build_full_corridor_2022_banklines.py

Stitches Chunk 1 (Haridwar/Piedmont, km 50 to 145) with Stage 3 (km 145 to 1724)
to produce seamless, full-corridor 2022 bankline feature classes:
- Ganga_2022_Left_Bank_FullCorridor
- Ganga_2022_Right_Bank_FullCorridor
"""

import os
import time
import arcpy
from shapely import wkt
from shapely.geometry import Point, LineString
from shapely.ops import substring

def main():
    t0 = time.time()
    repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
    gdb = os.path.join(repo_root, "Ganga.gdb")
    sr_3857 = arcpy.SpatialReference(3857)
    
    print("=" * 80)
    print("STITCHING 2022 FULL-CORRIDOR BANKLINES (CHUNK 1 + STAGE 3)")
    print("=" * 80)
    
    # 1. Load geometries
    print("Loading Chunk 1 and Stage 3 Left and Right banks...")
    c1_lb = wkt.loads([row[0].WKT for row in arcpy.da.SearchCursor(os.path.join(gdb, "Ganga_2022_Banklines_Left_v3_chunk1"), ["SHAPE@"])][0]).geoms[0]
    s3_lb = wkt.loads([row[0].WKT for row in arcpy.da.SearchCursor(os.path.join(gdb, "Ganga_2022_Left_Bank_Stage3"), ["SHAPE@"])][0]).geoms[0]

    c1_rb = wkt.loads([row[0].WKT for row in arcpy.da.SearchCursor(os.path.join(gdb, "Ganga_2022_Banklines_Right_v3_chunk1"), ["SHAPE@"])][0]).geoms[0]
    s3_rb = wkt.loads([row[0].WKT for row in arcpy.da.SearchCursor(os.path.join(gdb, "Ganga_2022_Right_Bank_Stage3"), ["SHAPE@"])][0]).geoms[0]

    # 2. Stitch Left Bank
    s3_lb_start = Point(s3_lb.coords[0])
    d_lb = c1_lb.project(s3_lb_start)
    sub_c1_lb = substring(c1_lb, 0, d_lb)
    stitched_lb = LineString(list(sub_c1_lb.coords) + list(s3_lb.coords))
    print(f"Stitched LB: Total {stitched_lb.length/1000.0:.2f} km (Chunk 1: {sub_c1_lb.length/1000.0:.2f} km + Stage 3: {s3_lb.length/1000.0:.2f} km)")

    # 3. Stitch Right Bank
    s3_rb_start = Point(s3_rb.coords[0])
    d_rb = c1_rb.project(s3_rb_start)
    sub_c1_rb = substring(c1_rb, 0, d_rb)
    stitched_rb = LineString(list(sub_c1_rb.coords) + list(s3_rb.coords))
    print(f"Stitched RB: Total {stitched_rb.length/1000.0:.2f} km (Chunk 1: {sub_c1_rb.length/1000.0:.2f} km + Stage 3: {s3_rb.length/1000.0:.2f} km)")

    # 4. Save to Ganga.gdb
    out_lb = os.path.join(gdb, "Ganga_2022_Left_Bank_FullCorridor")
    out_rb = os.path.join(gdb, "Ganga_2022_Right_Bank_FullCorridor")

    for fc in [out_lb, out_rb]:
        if arcpy.Exists(fc):
            arcpy.management.Delete(fc)
        arcpy.management.CreateFeatureclass(gdb, os.path.basename(fc), "POLYLINE", spatial_reference=sr_3857)
        arcpy.management.AddField(fc, "DSAS_date", "DATE")
        arcpy.management.AddField(fc, "Year", "LONG")
        arcpy.management.AddField(fc, "BankSide", "TEXT", field_length=10)

    # Insert Left Bank
    arcpy_lb = arcpy.FromWKT(stitched_lb.wkt, sr_3857)
    with arcpy.da.InsertCursor(out_lb, ["SHAPE@", "DSAS_date", "Year", "BankSide"]) as cur:
        cur.insertRow([arcpy_lb, "2022-10-15", 2022, "Left"])
    print(f"Saved: {out_lb}")

    # Insert Right Bank
    arcpy_rb = arcpy.FromWKT(stitched_rb.wkt, sr_3857)
    with arcpy.da.InsertCursor(out_rb, ["SHAPE@", "DSAS_date", "Year", "BankSide"]) as cur:
        cur.insertRow([arcpy_rb, "2022-10-15", 2022, "Right"])
    print(f"Saved: {out_rb}")

    print(f"Full-Corridor 2022 banklines created in {time.time()-t0:.2f}s!")

if __name__ == "__main__":
    main()
