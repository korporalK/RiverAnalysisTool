import pytest
import os
import pyproj
from shapely import wkt
from shapely.geometry import Point, box, LineString

def test_bankline_mainstem_adherence():
    """
    Verifies that Ganga_2022_Right_Bank_Stage3 and Ganga_2022_Active_Channel_Belt_Stage3
    in Ganga.gdb do not capture the isolated water patch OID 1135 (81.714°E, 25.500°N).
    Previous departure was 328.2 m, and OID 1135 was 100% swallowed by the active belt.
    
    Acceptance criteria:
    - Active Channel Belt must have 0.0 m2 intersection with OID 1135.
    - Active Channel Belt must not contain OID 1135 centroid.
    - Right Bank distance to OID 1135 centroid must be > 100.0 m.
    - Left Bank and Right Bank must be simple lines (no knots).
    - Left Bank and Right Bank must not intersect (clearance > 0).
    """
    import arcpy
    gdb = r"C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"

    # 1. Check Active Belt
    belt_fc = f"{gdb}\\Ganga_2022_Active_Channel_Belt_Stage3"
    assert arcpy.Exists(belt_fc), f"{belt_fc} does not exist"
    with arcpy.da.SearchCursor(belt_fc, ["SHAPE@WKT"]) as cur:
        belt_poly = wkt.loads(next(cur)[0])

    # 2. Check OID 1135
    water_fc = f"{gdb}\\Ganga_2022_Classified_Water_Features"
    assert arcpy.Exists(water_fc), f"{water_fc} does not exist"
    with arcpy.da.SearchCursor(water_fc, ["SHAPE@WKT"], "OBJECTID = 1135") as cur:
        p1135 = wkt.loads(next(cur)[0])

    # 3. Check Right Bank
    rb_fc = f"{gdb}\\Ganga_2022_Right_Bank_Stage3"
    assert arcpy.Exists(rb_fc), f"{rb_fc} does not exist"
    with arcpy.da.SearchCursor(rb_fc, ["SHAPE@WKT"]) as cur:
        rb_line = wkt.loads(next(cur)[0])

    # 4. Check Left Bank
    lb_fc = f"{gdb}\\Ganga_2022_Left_Bank_Stage3"
    assert arcpy.Exists(lb_fc), f"{lb_fc} does not exist"
    with arcpy.da.SearchCursor(lb_fc, ["SHAPE@WKT"]) as cur:
        lb_line = wkt.loads(next(cur)[0])

    # Verification 1: Zero intersection with OID 1135
    inter_area = belt_poly.intersection(p1135).area
    print(f"Intersection area of Active Belt with OID 1135: {inter_area:.2f} m2")
    assert inter_area == 0.0, f"Active Belt still contains {inter_area:.1f} m2 of OID 1135"

    # Verification 2: Active Belt does not contain centroid
    assert not belt_poly.contains(p1135.centroid), "Active Belt contains centroid of OID 1135"

    # Verification 3: Right Bank distance to centroid > 100m
    d_centroid = rb_line.distance(p1135.centroid)
    print(f"Right Bank distance to OID 1135 centroid: {d_centroid:.1f} m")
    assert d_centroid > 100.0, f"Right Bank is too close to OID 1135 centroid ({d_centroid:.1f} m <= 100 m)"

    # Verification 4: Line simplicity & non-crossing
    assert rb_line.is_simple, "Right Bank has self-intersections"
    assert lb_line.is_simple, "Left Bank has self-intersections"
    assert not lb_line.intersects(rb_line), "Left Bank and Right Bank intersect each other"

    print("PASS: Bankline adherence and topological invariant tests passed successfully!")
