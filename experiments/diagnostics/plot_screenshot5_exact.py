import arcpy
import matplotlib.pyplot as plt
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

b = box(9253000, 2928000, 9260000, 2936000)

fig, ax = plt.subplots(figsize=(12, 10))

for wg in step2_geoms:
    if wg.intersects(b):
        c = wg.intersection(b)
        if not c.is_empty:
            if c.geom_type == 'Polygon': ax.fill(*c.exterior.xy, color='#1E4D8C', alpha=0.45)
            elif c.geom_type == 'MultiPolygon':
                for p in c.geoms: ax.fill(*p.exterior.xy, color='#1E4D8C', alpha=0.45)

c_rb = rb.intersection(b)
c_lb = lb.intersection(b)

if c_rb.geom_type == 'LineString': ax.plot(*c_rb.xy, color='purple', linewidth=3, label='test_jordan_rb')
elif c_rb.geom_type == 'MultiLineString':
    for l in c_rb.geoms: ax.plot(*l.xy, color='purple', linewidth=3, label='test_jordan_rb')

if c_lb.geom_type == 'LineString': ax.plot(*c_lb.xy, color='orange', linewidth=3, label='test_jordan_lb')
elif c_lb.geom_type == 'MultiLineString':
    for l in c_lb.geoms: ax.plot(*l.xy, color='orange', linewidth=3, label='test_jordan_lb')

# Mark pop-up
ax.plot(9256524.9, 2934852.2, 'r*', markersize=15, label='Popup Click')

ax.set_aspect('equal')
ax.set_title("Exact Plot of Screenshot 5 (Zamania)")
ax.legend(loc='lower left')
ax.grid(True)
out_png = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\screenshot5_exact_plot.png'
plt.savefig(out_png, dpi=150)
print(f"Saved {out_png}")
