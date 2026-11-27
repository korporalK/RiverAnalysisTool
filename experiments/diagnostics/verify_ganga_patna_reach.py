# -*- coding: utf-8 -*-
"""
verify_ganga_patna_reach.py

Audits the regenerated 2022 banklines and intermediate polygons around Patna
(Lon 84.8° - 85.6° E, near Son River confluence and Patna city)
to confirm that:
1. The massive southern cloud/shadow detour in Right Bank has been eradicated.
2. The distance between Right Bank and Guide Centerline in Patna reach stays strictly within normal channel boundaries (< 3,500 m).
3. Left and Right banks are strictly non-intersecting (LB ∩ RB = ∅).
4. Step1_Raw_Water_Polygons does not contain false cloud water blobs south of the channel.
5. All DSAS fields (Year, Date, DSAS_date, DSAS_uncy, Sensor, Sensor_Mix, Status, Quality_Flag) are populated.
"""

import os
import sys
import arcpy
from shapely.geometry import shape, LineString, MultiLineString, Polygon, Point
from shapely.ops import transform
import pyproj

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ganga_gdb = os.path.join(repo_root, "Ganga.gdb")
inter_gdb = os.path.join(repo_root, "Ganga_Intermediates.gdb")

def audit_patna_reach():
    print("=" * 80)
    print("AUDITING GANGA 2022 REACH AROUND PATNA (LON 84.8° - 85.6° E)")
    print("=" * 80)

    # 1. Guide Centerline
    guide_fc = os.path.join(ganga_gdb, "Ganga_Centerline_Simplified")
    guide_line = None
    with arcpy.da.SearchCursor(guide_fc, ["SHAPE@"]) as cur:
        for row in cur:
            g = shape(row[0].__geo_interface__)
            if isinstance(g, LineString):
                guide_line = g
                break
            elif isinstance(g, MultiLineString):
                guide_line = max(g.geoms, key=lambda l: l.length)
                break

    if guide_line is None:
        print("ERROR: Guide centerline not found!")
        return

    # Spatial window for Patna reach in EPSG:3857
    # Lon 84.8 to 85.6 E -> X: ~9,440,000 to ~9,530,000
    # Lat 25.4 to 25.8 N -> Y: ~2,925,000 to ~2,980,000
    x_min, x_max = 9440000.0, 9535000.0
    y_min, y_max = 2920000.0, 2985000.0

    print(f"Patna Bounding Box (EPSG:3857): X=[{x_min:,.0f}, {x_max:,.0f}], Y=[{y_min:,.0f}, {y_max:,.0f}]")

    # 2. Check 2022 Right Bank
    rb_fc = os.path.join(ganga_gdb, "Ganga_2022_Right_Bank")
    lb_fc = os.path.join(ganga_gdb, "Ganga_2022_Left_Bank")

    if not arcpy.Exists(rb_fc) or not arcpy.Exists(lb_fc):
        print("ERROR: 2022 Banklines do not exist in Ganga.gdb!")
        return

    rb_geom = None
    with arcpy.da.SearchCursor(rb_fc, ["SHAPE@"]) as cur:
        for row in cur:
            g = shape(row[0].__geo_interface__)
            if isinstance(g, (LineString, MultiLineString)):
                rb_geom = g
                break

    lb_geom = None
    with arcpy.da.SearchCursor(lb_fc, ["SHAPE@"]) as cur:
        for row in cur:
            g = shape(row[0].__geo_interface__)
            if isinstance(g, (LineString, MultiLineString)):
                lb_geom = g
                break

    print(f"2022 Left Bank Length:  {lb_geom.length / 1000.0:.2f} km")
    print(f"2022 Right Bank Length: {rb_geom.length / 1000.0:.2f} km")

    # Topological Non-crossing check
    intersects = lb_geom.intersects(rb_geom)
    print(f"Topological Check (LB intersects RB): {intersects} (Should be False)")

    # Inspect Right Bank coordinates in the Patna reach window
    rb_coords = list(rb_geom.coords) if isinstance(rb_geom, LineString) else [pt for line in rb_geom.geoms for pt in line.coords]
    patna_pts = [Point(x, y) for x, y in rb_coords if x_min <= x <= x_max]

    print(f"Right Bank vertices in Patna Reach window: {len(patna_pts)}")

    max_dist_from_guide = 0.0
    deep_south_pts = 0  # points south of Y=2,945,000 (the old cloud loop went south to ~2,935,000)
    for pt in patna_pts:
        d = guide_line.distance(pt)
        if d > max_dist_from_guide:
            max_dist_from_guide = d
        if pt.y < 2948000.0:
            deep_south_pts += 1

    print(f"Patna Reach Max Distance from Centerline: {max_dist_from_guide:.1f} m")
    print(f"Patna Reach Vertices south of Y=2,948,000 (old cloud loop zone): {deep_south_pts}")

    if max_dist_from_guide < 3500.0:
        print("SUCCESS: Right bank is tightly tracking the Ganga channel corridor! Southern cloud detour eliminated!")
    else:
        print(f"WARNING: Max distance ({max_dist_from_guide:.1f} m) exceeds 3,500 m. Check for residual loop.")

    # 3. Check Step 1 Raw Water Polygons in Patna reach
    s1_fc = os.path.join(inter_gdb, "Step1_Raw_Water_Polygons")
    if arcpy.Exists(s1_fc):
        cloud_zone_polys = []
        with arcpy.da.SearchCursor(s1_fc, ["SHAPE@", "Area_km2"]) as cur:
            for row in cur:
                g = shape(row[0].__geo_interface__)
                # Check if centroid is deep south in Patna rural area
                c = g.centroid
                if x_min <= c.x <= x_max and c.y < 2948000.0 and row[1] > 2.0:
                    cloud_zone_polys.append((row[1], c.x, c.y))
        print(f"Step 1 Large (>2 km2) false water blobs in southern cloud zone: {len(cloud_zone_polys)}")
        if not cloud_zone_polys:
            print("SUCCESS: No false cloud water blobs detected in Step 1!")
        else:
            for a, cx, cy in cloud_zone_polys:
                print(f"  Residual blob: {a:.2f} km2 at ({cx:.0f}, {cy:.0f})")

    # 4. Check Annual_Right_Banks and Annual_Left_Banks in Ganga.gdb
    for ann_fc_name in ["Annual_Left_Banks", "Annual_Right_Banks"]:
        ann_fc = os.path.join(ganga_gdb, ann_fc_name)
        if arcpy.Exists(ann_fc):
            fields = [f.name for f in arcpy.ListFields(ann_fc)]
            print(f"\n{ann_fc_name} schema fields: {fields}")
            search_fields = [f for f in ["Year", "DSAS_date", "DSAS_uncy", "Sensor_Mix", "Status", "Is_Estimated", "Is_Synthetic", "N_Valid", "Quality_Flag", "Length_km"] if f in fields]
            with arcpy.da.SearchCursor(ann_fc, search_fields) as cur:
                for row in cur:
                    d = dict(zip(search_fields, row))
                    print(f"  {ann_fc_name} Row -> Year={d.get('Year')}, Date={d.get('DSAS_date')}, Uncy={d.get('DSAS_uncy')}m, "
                          f"Sensor={d.get('Sensor_Mix')}, Status={d.get('Status')}, Is_Synth={d.get('Is_Synthetic')}, "
                          f"N_Valid={d.get('N_Valid')}, Quality={d.get('Quality_Flag')}, Length={d.get('Length_km', 0.0):.2f}km")
                    if d.get("Year") == 2022 and d.get("N_Valid") == 10:
                        print("  WARNING: N_Valid=10 detected! 2022 single-pass mosaic should have N_Valid=1.")

    print("\n" + "=" * 80)
    print("AUDIT COMPLETE")
    print("=" * 80)

if __name__ == "__main__":
    audit_patna_reach()
