import arcpy
from shapely.wkt import loads as load_wkt
import math

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

coords = list(rb.coords) if rb.geom_type == 'LineString' else []
if not coords:
    for g in rb.geoms: coords.extend(list(g.coords))

# Find the mouth:
# In Screenshot 5, the main river flows at Y ~ 2935000.
# The bankline is going along Y ~ 2935000, then it plunges SOUTH to Y ~ 2930000, loops around, and comes back up to Y ~ 2935000.
# Let's see the Y coordinates for each index around 10000 to 10100:
for i in range(9960, 10080, 5):
    print(f"Idx {i:5d}: X={coords[i][0]:10.1f}, Y={coords[i][1]:10.1f}")
