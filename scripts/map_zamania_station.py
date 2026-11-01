import arcpy
from shapely.wkt import loads as load_wkt
import matplotlib.pyplot as plt

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

guide_line = None
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

# Zamania is at station ~1225 to 1235 km
# Let's project each point of rb onto guide_line:
coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

zam_indices = []
for idx, (x, y) in enumerate(coords):
    from shapely.geometry import Point
    s = guide_line.project(Point(x, y))
    if 1225_000 <= s <= 1238_000:
        zam_indices.append((idx, x, y, s))

print(f"Points in station [1225 km, 1238 km]: {len(zam_indices)}")
print(f"Index range: {zam_indices[0][0]} to {zam_indices[-1][0]}")

# Print points
for i in range(0, len(zam_indices), max(1, len(zam_indices)//20)):
    idx, x, y, s = zam_indices[i]
    print(f"Idx {idx:5d}: X={x:10.1f}, Y={y:10.1f}, Station={s/1000.0:7.2f} km")
