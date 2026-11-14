import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from test_chunk1_bridging import solid, cl_sub_utm

comps = list(solid.geoms) if hasattr(solid, 'geoms') else [solid]
print(f"Total components in solid: {len(comps)}")
for i, c in enumerate(comps):
    sts = [cl_sub_utm.project(Point(pt)) for pt in c.exterior.coords[::20]]
    min_st, max_st = min(sts), max(sts)
    print(f"Comp {i}: area={c.area/10000:.1f} ha, st={min_st/1000:.2f} km to {max_st/1000:.2f} km")
