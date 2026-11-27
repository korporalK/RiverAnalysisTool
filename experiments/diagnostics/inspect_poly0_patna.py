import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box
import matplotlib.pyplot as plt

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
arcpy.env.workspace = gdb_path

s3_geoms = []
with arcpy.da.SearchCursor('Step3_Solid_Bankfull_Polygons', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: s3_geoms.append(load_wkt(row[0]))

s3_geoms = sorted(s3_geoms, key=lambda x: -x.area)
poly0 = s3_geoms[0]

# Patna box around Screenshot 4:
# Pop-up was at 85°20'28"E, 25°34'22"N -> X=9500129.0, Y=2946263.2
b_patna = box(9480000, 2938000, 9515000, 2958000)

p0_sub = poly0.intersection(b_patna)
print(f"Poly 0 in Patna box: area={p0_sub.area/1e6:.2f} km2, type={p0_sub.geom_type}")
if p0_sub.geom_type == 'MultiPolygon':
    for idx, p in enumerate(p0_sub.geoms):
        c = p.centroid
        print(f"  Part {idx}: area={p.area/1e6:.2f} km2, centroid=({c.x:.1f}, {c.y:.1f})")
elif p0_sub.geom_type == 'Polygon':
    print(f"  Single polygon, holes count={len(p0_sub.interiors)}")
    for hi, h in enumerate(p0_sub.interiors):
        from shapely.geometry import Polygon
        h_poly = Polygon(h)
        if h_poly.area > 1e6:
            c = h_poly.centroid
            print(f"  Big hole {hi}: area={h_poly.area/1e6:.2f} km2, centroid=({c.x:.1f}, {c.y:.1f})")
