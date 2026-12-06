import arcpy
import os
from shapely.geometry import shape, Point, box, LineString, MultiLineString, Polygon, MultiPolygon
from shapely.ops import substring

gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"
gdb_inter1 = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"

cx, cy = 9124180, 2914928
w = 16000
h = 10000
bbox = box(cx - w, cy - h, cx + w, cy + h)

# Centerline guide
raw_guide = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_Centerline_Simplified"), ["SHAPE@"]))[0].__geo_interface__)
guide = LineString([c for g in raw_guide.geoms for c in g.coords]) if isinstance(raw_guide, MultiLineString) else raw_guide
sub_guide = guide.intersection(bbox)

# Water polygons in Step 1 and Step 2
s1_fc = os.path.join(gdb_prod, "Ganga_2022_Stage1_Raw_Water_Polygons")
s2_fc = os.path.join(gdb_inter, "Step2_Reach_Span_Filtered")

s1_polys = []
with arcpy.da.SearchCursor(s1_fc, ["SHAPE@"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if g.intersects(bbox):
            s1_polys.append(g)

s2_polys = []
with arcpy.da.SearchCursor(s2_fc, ["SHAPE@"]) as cur:
    for row in cur:
        g = shape(row[0].__geo_interface__)
        if g.intersects(bbox):
            s2_polys.append(g)

print(f"Number of Step 1 polys: {len(s1_polys)}, total area in bbox: {sum(p.intersection(bbox).area for p in s1_polys)/1e6:.2f} sq km")
print(f"Number of Step 2 polys: {len(s2_polys)}, total area in bbox: {sum(p.intersection(bbox).area for p in s2_polys)/1e6:.2f} sq km")

# Envelope
env_fc = os.path.join(gdb_inter1, "test_jordan_water_envelope")
env = shape(next(arcpy.da.SearchCursor(env_fc, ["SHAPE@"]))[0].__geo_interface__)
env_inter = env.intersection(bbox)
print(f"test_jordan_water_envelope area in bbox: {env_inter.area/1e6:.2f} sq km")

# Check where the water envelope boundaries are relative to Step 1 water
j_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_lb"), ["SHAPE@"]))[0].__geo_interface__)
j_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_inter1, "test_jordan_rb"), ["SHAPE@"]))[0].__geo_interface__)

print(f"test_jordan_lb length in bbox: {j_lb.intersection(bbox).length/1000.0:.2f} km")
print(f"test_jordan_rb length in bbox: {j_rb.intersection(bbox).length/1000.0:.2f} km")

# Let's inspect each major water polygon in bbox
for idx, p in enumerate(sorted(s1_polys, key=lambda x: -x.intersection(bbox).area)[:5]):
    p_inter = p.intersection(bbox)
    print(f"\nWater poly #{idx+1}: Area = {p_inter.area/1e6:.2f} sq km")
    print(f"  Center/Centroid: ({p_inter.centroid.x:.1f}, {p_inter.centroid.y:.1f})")
    print(f"  Distance to guide line: {guide.distance(p_inter):.1f} m")
    print(f"  Distance to test_jordan_lb: {j_lb.distance(p_inter):.1f} m")
    print(f"  Distance to test_jordan_rb: {j_rb.distance(p_inter):.1f} m")
    print(f"  Distance to test_jordan_envelope: {env.distance(p_inter):.1f} m")
    # Check if inside envelope
    in_env = env.intersection(p_inter).area / p_inter.area * 100.0
    print(f"  Percent area inside test_jordan_envelope: {in_env:.1f}%")

# Now check Ganga_2022_Left_Bank and Right_Bank
g_lb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_2022_Left_Bank"), ["SHAPE@"]))[0].__geo_interface__)
g_rb = shape(next(arcpy.da.SearchCursor(os.path.join(gdb_prod, "Ganga_2022_Right_Bank"), ["SHAPE@"]))[0].__geo_interface__)

print("\n--- Production Ganga_2022 banks ---")
for idx, p in enumerate(sorted(s1_polys, key=lambda x: -x.intersection(bbox).area)[:5]):
    p_inter = p.intersection(bbox)
    print(f"Water poly #{idx+1} ({p_inter.area/1e6:.2f} sq km):")
    print(f"  Distance to Ganga_2022_LB: {g_lb.distance(p_inter):.1f} m")
    print(f"  Distance to Ganga_2022_RB: {g_rb.distance(p_inter):.1f} m")
