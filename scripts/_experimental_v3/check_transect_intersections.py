import os, sys, arcpy, pyproj
from shapely import wkt
from shapely.geometry import Point, LineString
import numpy as np

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))

# Let's inspect what stations belt_main spans
# In test_chunk1_full_pipeline.py:
from test_chunk1_full_pipeline import belt_main, t_start_utm, t_end_utm, cl_sub_utm

print(f"belt_main bounds: {belt_main.bounds}")
print(f"t_start_utm bounds: {t_start_utm.bounds}")
print(f"t_end_utm bounds: {t_end_utm.bounds}")

inter_start = belt_main.intersection(t_start_utm)
inter_end = belt_main.intersection(t_end_utm)

print(f"Inter start: is_empty={inter_start.is_empty}, geom_type={inter_start.geom_type}")
print(f"Inter end: is_empty={inter_end.is_empty}, geom_type={inter_end.geom_type}")
