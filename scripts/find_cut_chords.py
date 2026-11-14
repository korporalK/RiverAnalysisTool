import arcpy, pyproj, numpy as np
from shapely import wkt
from shapely.geometry import Point, LineString

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_ganga = f"{workspace_dir}/Ganga.gdb"
gdb_clean = f"{workspace_dir}/Ganga_Current_Banklines.gdb"

tf44_to_wm = pyproj.Transformer.from_crs('EPSG:32644', 'EPSG:3857', always_xy=True).transform
tf45_to_wm = pyproj.Transformer.from_crs('EPSG:32645', 'EPSG:3857', always_xy=True).transform
tf_wm_to_44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_wm_to_45 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32645', always_xy=True).transform
tf_wm_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_wm = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

# Let's inspect the layers in Ganga.gdb and Ganga_Current_Banklines.gdb
print("Layers in Ganga.gdb:")
arcpy.env.workspace = gdb_ganga
fcs_ganga = arcpy.ListFeatureClasses()
for fc in fcs_ganga:
    if 'Bank' in fc: print(' ', fc)

print("\nLayers in Ganga_Current_Banklines.gdb:")
arcpy.env.workspace = gdb_clean
fcs_clean = arcpy.ListFeatureClasses()
for fc in fcs_clean:
    if 'Bank' in fc: print(' ', fc)
