import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString
from shapely.ops import transform

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from test_chunk1_full_pipeline import belt_main, cl_wm, to_utm, get_transect_utm

for s in [50000.0, 51000.0, 51850.0, 52000.0, 52500.0, 53000.0]:
    t = get_transect_utm(cl_wm, s)
    inter = belt_main.intersection(t)
    print(f"Station {s/1000:.2f} km: inter is_empty = {inter.is_empty}, geom_type = {inter.geom_type}")
