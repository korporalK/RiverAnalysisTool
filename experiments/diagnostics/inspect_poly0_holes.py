import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, Polygon

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

s3_geoms = []
with arcpy.da.SearchCursor('Step3_Solid_Bankfull_Polygons', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s3_geoms.append(load_wkt(row[0]))

s3_geoms = sorted(s3_geoms, key=lambda x: -x.area)
poly0 = s3_geoms[0]

b_patna = box(9480000, 2938000, 9515000, 2958000)
p0_sub = poly0.intersection(b_patna)
part0 = p0_sub.geoms[0]

print(f"Holes in Part 0: {len(part0.interiors)}")
for hi, h in enumerate(part0.interiors):
    hp = Polygon(h)
    c = hp.centroid
    if hp.area > 500_000:
        print(f"Hole {hi}: area={hp.area/1e6:.2f} km2, centroid=({c.x:.1f}, {c.y:.1f})")
