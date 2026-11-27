import arcpy, os, sys, math
import pyproj
import matplotlib.pyplot as plt
from shapely.geometry import shape, Point, LineString, Polygon, MultiPolygon, MultiLineString, box
import numpy as np

to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

gdb_test = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb"
gdb_inter = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb"
gdb_prod = r"c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb"

# 1. Load guide line
guide_fc = os.path.join(gdb_prod, "Ganga_Centerline_Simplified")
guide_pts = []
with arcpy.da.SearchCursor(guide_fc, ["SHAPE@"]) as cur:
    for row in cur:
        for part in row[0]:
            for p in part:
                if p:
                    guide_pts.append((p.X, p.Y))
        break
guide_line = LineString(guide_pts)

# Stations of interest: 1040 km to 1120 km
sub_guide = guide_line

# Bounding box for reach 1050km to 1110km
# P4: (9152503, 2897391), P3: (9171798, 2907884)
bbox_mirzapur = box(9145000, 2890000, 9180000, 2920000)

print("Querying layers in Mirzapur-Chunar reach (bbox: 9145000-9180000, 2890000-2920000)...")

def load_geoms_in_bbox(fc_path, bbox_geom):
    geoms = []
    if not arcpy.Exists(fc_path):
        print(f"Layer does not exist: {fc_path}")
        return geoms
    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
        for row in cur:
            g = shape(row[0].__geo_interface__)
            if g.intersects(bbox_geom):
                inter = g.intersection(bbox_geom)
                if not inter.is_empty:
                    geoms.append(inter)
    return geoms

s1_polys = load_geoms_in_bbox(os.path.join(gdb_inter, "Step1_Raw_Water_Polygons"), bbox_mirzapur)
s2_polys = load_geoms_in_bbox(os.path.join(gdb_inter, "Step2_Reach_Span_Filtered"), bbox_mirzapur)
s3_polys = load_geoms_in_bbox(os.path.join(gdb_inter, "Step3_Solid_Bankfull_Polygons"), bbox_mirzapur)
s4_polys = load_geoms_in_bbox(os.path.join(gdb_inter, "Step4_Unified_Corridor_Envelope"), bbox_mirzapur)
s5_polys = load_geoms_in_bbox(os.path.join(gdb_inter, "Step5_Pruned_Channel_Envelope"), bbox_mirzapur)

lb_lines = load_geoms_in_bbox(os.path.join(gdb_test, "test_jordan_lb"), bbox_mirzapur)
rb_lines = load_geoms_in_bbox(os.path.join(gdb_test, "test_jordan_rb"), bbox_mirzapur)
env_polys = load_geoms_in_bbox(os.path.join(gdb_test, "test_jordan_water_envelope"), bbox_mirzapur)

print(f"Step 1 geoms: {len(s1_polys)}")
print(f"Step 2 geoms: {len(s2_polys)}")
print(f"Step 3 geoms: {len(s3_polys)}")
print(f"Step 4 geoms: {len(s4_polys)}")
print(f"Step 5 geoms: {len(s5_polys)}")
print(f"LB lines: {len(lb_lines)}")
print(f"RB lines: {len(rb_lines)}")
print(f"Envelope geoms: {len(env_polys)}")

# Analyze specific locations:
# Location 3 (Screenshot 3): 82°23'30"E 25°15'41"N -> X=9171798.4, Y=2907884.7
pt3 = Point(9171798.4, 2907884.7)
# Location 4 (Screenshot 4): 82°13'6"E 25°10'34"N -> X=9152503.0, Y=2897391.5
pt4 = Point(9152503.0, 2897391.5)

print("\n--- AUDIT AT SCREENSHOT 4 (Mirzapur Island: 82°13'6\"E 25°10'34\"N) ---")
# Check distance from pt4 to water polys and banklines
print("Checking features within 3km of Screenshot 4...")
box4 = box(pt4.x - 3000, pt4.y - 3000, pt4.x + 3000, pt4.y + 3000)
s1_near_4 = [p for p in s1_polys if p.intersects(box4)]
s3_near_4 = [p for p in s3_polys if p.intersects(box4)]
s5_near_4 = [p for p in s5_polys if p.intersects(box4)]
lb_near_4 = [l for l in lb_lines if l.intersects(box4)]
rb_near_4 = [l for l in rb_lines if l.intersects(box4)]

print(f"Near pt4: s1={len(s1_near_4)}, s3={len(s3_near_4)}, s5={len(s5_near_4)}, lb={len(lb_near_4)}, rb={len(rb_near_4)}")

# Plot local detail around Screenshot 4
fig, ax = plt.subplots(figsize=(12, 10))
for p in s1_near_4:
    if isinstance(p, (Polygon, MultiPolygon)):
        geoms = [p] if isinstance(p, Polygon) else p.geoms
        for g in geoms:
            x, y = g.exterior.xy
            ax.fill(x, y, alpha=0.4, fc='blue', ec='navy', label='Step 1 Raw Water' if 'Step 1' not in ax.get_legend_handles_labels()[1] else "")

for p in s5_near_4:
    if isinstance(p, (Polygon, MultiPolygon)):
        geoms = [p] if isinstance(p, Polygon) else p.geoms
        for g in geoms:
            x, y = g.exterior.xy
            ax.plot(x, y, color='green', linewidth=1.5, linestyle='--', label='Step 5 Envelope' if 'Step 5' not in ax.get_legend_handles_labels()[1] else "")

for l in lb_near_4:
    geoms = [l] if isinstance(l, LineString) else l.geoms
    for g in geoms:
        x, y = g.xy
        ax.plot(x, y, color='orange', linewidth=2.5, label='LB (test_jordan_lb)' if 'LB' not in ax.get_legend_handles_labels()[1] else "")

for l in rb_near_4:
    geoms = [l] if isinstance(l, LineString) else l.geoms
    for g in geoms:
        x, y = g.xy
        ax.plot(x, y, color='purple', linewidth=2.5, label='RB (test_jordan_rb)' if 'RB' not in ax.get_legend_handles_labels()[1] else "")

ax.plot(pt4.x, pt4.y, 'r*', markersize=15, label='Screenshot 4 Point')
ax.set_title("Audit at Screenshot 4 (Mirzapur Island - 82°13'6\"E 25°10'34\"N)")
ax.legend(loc='upper right')
ax.axis('equal')
plt.savefig("scratch_audit_screenshot4.png", dpi=200, bbox_inches='tight')
plt.close()
print("Saved scratch_audit_screenshot4.png")

# Now audit at Screenshot 3 / Screenshot 2
print("\n--- AUDIT AT SCREENSHOT 2/3 (Mirzapur-Chunar: 82°23'30\"E 25°15'41\"N) ---")
box3 = box(pt3.x - 6000, pt3.y - 6000, pt3.x + 6000, pt3.y + 6000)
s1_near_3 = [p for p in s1_polys if p.intersects(box3)]
s3_near_3 = [p for p in s3_polys if p.intersects(box3)]
s5_near_3 = [p for p in s5_polys if p.intersects(box3)]
lb_near_3 = [l for l in lb_lines if l.intersects(box3)]
rb_near_3 = [l for l in rb_lines if l.intersects(box3)]

print(f"Near pt3: s1={len(s1_near_3)}, s3={len(s3_near_3)}, s5={len(s5_near_3)}, lb={len(lb_near_3)}, rb={len(rb_near_3)}")

fig, ax = plt.subplots(figsize=(14, 10))
for p in s1_near_3:
    if isinstance(p, (Polygon, MultiPolygon)):
        geoms = [p] if isinstance(p, Polygon) else p.geoms
        for g in geoms:
            x, y = g.exterior.xy
            ax.fill(x, y, alpha=0.4, fc='blue', ec='navy', label='Step 1 Raw Water' if 'Step 1' not in ax.get_legend_handles_labels()[1] else "")

for p in s5_near_3:
    if isinstance(p, (Polygon, MultiPolygon)):
        geoms = [p] if isinstance(p, Polygon) else p.geoms
        for g in geoms:
            x, y = g.exterior.xy
            ax.plot(x, y, color='green', linewidth=1.5, linestyle='--', label='Step 5 Envelope' if 'Step 5' not in ax.get_legend_handles_labels()[1] else "")

for l in lb_near_3:
    geoms = [l] if isinstance(l, LineString) else l.geoms
    for g in geoms:
        x, y = g.xy
        ax.plot(x, y, color='orange', linewidth=2.5, label='LB (test_jordan_lb)' if 'LB' not in ax.get_legend_handles_labels()[1] else "")

for l in rb_near_3:
    geoms = [l] if isinstance(l, LineString) else l.geoms
    for g in geoms:
        x, y = g.xy
        ax.plot(x, y, color='purple', linewidth=2.5, label='RB (test_jordan_rb)' if 'RB' not in ax.get_legend_handles_labels()[1] else "")

ax.plot(pt3.x, pt3.y, 'r*', markersize=15, label='Screenshot 3 Point')
ax.set_title("Audit at Screenshot 2/3 (Mirzapur-Chunar - 82°23'30\"E 25°15'41\"N)")
ax.legend(loc='upper right')
ax.axis('equal')
plt.savefig("scratch_audit_screenshot3.png", dpi=200, bbox_inches='tight')
plt.close()
print("Saved scratch_audit_screenshot3.png")
