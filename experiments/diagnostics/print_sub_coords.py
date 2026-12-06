import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

b = box(9485000, 2935000, 9510000, 2955000)
sub_lb = lb.intersection(b)
sub_rb = rb.intersection(b)

print("=== LB parts in Screenshot 4 box ===")
if sub_lb.geom_type == 'LineString':
    pts = list(sub_lb.coords)
    print(f"Single part, {len(pts)} pts. Start=({pts[0][0]:.1f}, {pts[0][1]:.1f}), End=({pts[-1][0]:.1f}, {pts[-1][1]:.1f})")
elif sub_lb.geom_type == 'MultiLineString':
    for idx, p in enumerate(sub_lb.geoms):
        pts = list(p.coords)
        print(f"Part {idx}: {len(pts)} pts, len={p.length:.1f} m. Start=({pts[0][0]:.1f}, {pts[0][1]:.1f}), End=({pts[-1][0]:.1f}, {pts[-1][1]:.1f})")

print("\n=== RB parts in Screenshot 4 box ===")
if sub_rb.geom_type == 'LineString':
    pts = list(sub_rb.coords)
    print(f"Single part, {len(pts)} pts. Start=({pts[0][0]:.1f}, {pts[0][1]:.1f}), End=({pts[-1][0]:.1f}, {pts[-1][1]:.1f})")
elif sub_rb.geom_type == 'MultiLineString':
    for idx, p in enumerate(sub_rb.geoms):
        pts = list(p.coords)
        print(f"Part {idx}: {len(pts)} pts, len={p.length:.1f} m. Start=({pts[0][0]:.1f}, {pts[0][1]:.1f}), End=({pts[-1][0]:.1f}, {pts[-1][1]:.1f})")
