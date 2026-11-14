import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString
from shapely.ops import transform, substring

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from test_chunk1_bridging import cl_sub_utm, d1_geoms

# Let's check distance from cl_sub_utm to d1_geoms near end of reach
print(f"cl_sub_utm length: {cl_sub_utm.length/1000:.2f} km")

# Find features in d1_geoms that are beyond 125 km along cl_sub_utm
for i, g in enumerate(d1_geoms):
    st = cl_sub_utm.project(g.centroid)
    if st >= 125000.0:
        print(f"Geom {i}: centroid st along cl_sub = {st/1000:.2f} km, area = {g.area/10000:.1f} ha, dist_to_guide = {g.distance(cl_sub_utm):.1f} m")
