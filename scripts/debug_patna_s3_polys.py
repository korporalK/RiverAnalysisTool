import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

s3_geoms = []
with arcpy.da.SearchCursor('Step3_Solid_Bankfull_Polygons', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s3_geoms.append(load_wkt(row[0]))

s4_geom = None
with arcpy.da.SearchCursor('Step4_Unified_Corridor_Envelope', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s4_geom = load_wkt(row[0])

# Guide line
guide_line = None
with arcpy.da.SearchCursor('Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: guide_line = load_wkt(row[0])

# Patna box: X in [9480000, 9510000], Y in [2935000, 2955000]
patna_box = box(9480000, 2935000, 9510000, 2955000)

print(f"Total S3 polygons: {len(s3_geoms)}")
patna_s3 = [g for g in s3_geoms if g.intersects(patna_box)]
print(f"S3 polygons intersecting Patna box: {len(patna_s3)}")

for i, g in enumerate(sorted(patna_s3, key=lambda x: -x.area)):
    inter = g.intersection(patna_box)
    c = g.centroid
    s = guide_line.project(c)
    d = guide_line.distance(c)
    # Check if g is inside s4
    inside_s4 = g.intersection(s4_geom).area / g.area
    print(f"Poly {i}: area={g.area/1e6:.2f} km2 (in box: {inter.area/1e6:.2f} km2), centroid=({c.x:.1f}, {c.y:.1f}), station={s/1000.0:.2f} km, dist_to_guide={d:.1f} m, inside_S4={inside_s4*100:.1f}%")
