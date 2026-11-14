import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from test_chunk1_unified import split_pieces, start_list, end_list, t_start_utm, t_end_utm

print(f"Total split pieces: {len(split_pieces.geoms)}")
for i, g in enumerate(split_pieces.geoms):
    p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
    d_s0 = min(p0.distance(sp) for sp in start_list) if start_list else 9999
    d_s1 = min(p1.distance(sp) for sp in start_list) if start_list else 9999
    d_e0 = min(p0.distance(ep) for ep in end_list) if end_list else 9999
    d_e1 = min(p1.distance(ep) for ep in end_list) if end_list else 9999
    print(f"Piece {i}: len={g.length/1000:.2f} km | p0: d_start={d_s0:.1f}m, d_end={d_e0:.1f}m | p1: d_start={d_s1:.1f}m, d_end={d_e1:.1f}m")
