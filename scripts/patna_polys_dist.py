import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

s3_geoms = []
with arcpy.da.SearchCursor('Step3_Solid_Bankfull_Polygons', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s3_geoms.append(load_wkt(row[0]))

# Guide line
with arcpy.da.SearchCursor('Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: guide_line = load_wkt(row[0])

# Patna box: X in [9480000, 9510000], Y in [2935000, 2960000]
patna_box = box(9480000, 2935000, 9510000, 2960000)
patna_s3 = [g for g in s3_geoms if g.intersects(patna_box)]
patna_s3 = sorted(patna_s3, key=lambda x: -x.area)

poly0 = patna_s3[0] # 424 km2 main stem
print(f"Main stem Poly 0 area: {poly0.area/1e6:.2f} km2")

for i in range(1, min(25, len(patna_s3))):
    p = patna_s3[i]
    d_poly0 = p.distance(poly0)
    c = p.centroid
    s = guide_line.project(c)
    d_guide = guide_line.distance(c)
    print(f"Poly {i:2d}: area={p.area/1e6:5.2f} km2, dist_to_Poly0={d_poly0:6.1f} m, dist_to_guide={d_guide:6.1f} m, station={s/1000.0:6.2f} km")
