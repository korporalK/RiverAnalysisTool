import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString
from shapely.ops import linemerge

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from test_chunk1_unified import split_pieces, start_list, end_list, t_start_utm, t_end_utm

def is_pt_on(pt, pt_list, tol=2.0):
    return any(pt.distance(p) <= tol for p in pt_list)

# Separate pieces:
# Pieces that lie along transects (both endpoints on start or both on end) are caps
caps = []
bank_pieces = []
for g in split_pieces.geoms:
    p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
    if (is_pt_on(p0, start_list) and is_pt_on(p1, start_list)) or (is_pt_on(p0, end_list) and is_pt_on(p1, end_list)):
        caps.append(g)
    else:
        bank_pieces.append(g)

print(f"Caps: {len(caps)}, Bank pieces: {len(bank_pieces)}")

# Merge bank pieces
merged = linemerge(bank_pieces)
merged_lines = list(merged.geoms) if hasattr(merged, 'geoms') else [merged]
print(f"Merged bank lines: {len(merged_lines)}")
for i, line in enumerate(merged_lines):
    p0, p1 = Point(line.coords[0]), Point(line.coords[-1])
    print(f"Bank {i}: length = {line.length/1000:.2f} km | p0 on start={is_pt_on(p0, start_list)}, on end={is_pt_on(p0, end_list)} | p1 on start={is_pt_on(p1, start_list)}, on end={is_pt_on(p1, end_list)}")
