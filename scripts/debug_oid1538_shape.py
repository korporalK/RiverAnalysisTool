# -*- coding: utf-8 -*-
import arcpy, pyproj
import matplotlib.pyplot as plt
from shapely import wkt
from shapely.geometry import MultiPolygon

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
raw_fc = f'{gdb}/Ganga_2022_Stage1_Raw_Water_Polygons'

with arcpy.da.SearchCursor(raw_fc, ['OBJECTID', 'SHAPE@WKT'], 'OBJECTID = 1538') as cur:
    geom = wkt.loads(next(cur)[1])
    poly = geom.geoms[0] if isinstance(geom, MultiPolygon) else geom

fig, ax = plt.subplots(figsize=(8, 8))
x, y = poly.exterior.xy
ax.plot(x, y, 'b-', label='OID 1538 Boundary')
ax.fill(x, y, 'cyan', alpha=0.3)
ax.set_aspect('equal')
ax.set_title("OID 1538 Geometry Shape")
fig.savefig("outputs/figures/debug_oid1538_shape.png", dpi=100)
plt.close(fig)
print("Saved outputs/figures/debug_oid1538_shape.png")
