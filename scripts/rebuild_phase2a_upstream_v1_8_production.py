import os, pyproj, numpy as np, pandas as pd
import arcpy
from shapely import wkt
from shapely.geometry import Point, LineString

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_clean = f"{workspace_dir}/Ganga_Current_Banklines.gdb"
gdb_ganga = f"{workspace_dir}/Ganga.gdb"
tables_dir = f"{workspace_dir}/outputs/tables"
art_dir = r"C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_utm44_to_3857 = pyproj.Transformer.from_crs('EPSG:32644', 'EPSG:3857', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb_v1_5 = wkt.loads(next(cur)[0])
if hasattr(lb_v1_5, 'geoms'): lb_v1_5 = max(lb_v1_5.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb_v1_5 = wkt.loads(next(cur)[0])
if hasattr(rb_v1_5, 'geoms'): rb_v1_5 = max(rb_v1_5.geoms, key=lambda g: g.length)

# 1. Sever LB Dead-Ends in reverse index order
coords_lb = list(lb_v1_5.coords)
# LB cuts:
# 1895-1910: Lateral wash (Apex 78.2425E, 29.7409N)
# 1410-1785: Rawasan fan wash & lateral complex (Apex 78.3199E, 29.8323N)
# 1205-1410: Chandi loop mouth cut (Apex 78.2069E, 29.7793N)
coords_lb = coords_lb[:1895] + [coords_lb[1895], coords_lb[1910]] + coords_lb[1911:]
coords_lb = coords_lb[:1410] + [coords_lb[1410], coords_lb[1785]] + coords_lb[1786:]
coords_lb = coords_lb[:1205] + [coords_lb[1205], coords_lb[1410]] + coords_lb[1411:]
lb_v1_8 = LineString(coords_lb)

# 2. Sever RB Dead-Ends in reverse index order
coords_rb = list(rb_v1_5.coords)
# RB cuts:
# 2470-2575: Terrace gravel loop at Stn 111.9 km (Apex 78.1074E, 29.8277N)
# 1410-1570: Song River loop at Stn 68.3 km (Apex 78.2367E, 30.1749N)
# 1005-1070: Raiwala mouth at Stn 68.9 km (Apex 78.2687E, 30.1283N)
coords_rb = coords_rb[:2470] + [coords_rb[2470], coords_rb[2575]] + coords_rb[2576:]
coords_rb = coords_rb[:1410] + [coords_rb[1410], coords_rb[1570]] + coords_rb[1571:]
coords_rb = coords_rb[:1005] + [coords_rb[1005], coords_rb[1070]] + coords_rb[1071:]
# Secondary lateral wash: 2300-2320 on pruned line
coords_rb = coords_rb[:2300] + [coords_rb[2300], coords_rb[2320]] + coords_rb[2321:]
rb_v1_8 = LineString(coords_rb)

# Compute true UTM lengths (projecting every vertex - NO constant factor)
def compute_utm_length(line):
    pts = [tf_3857_to_utm44(c[0], c[1]) for c in line.coords]
    return sum(np.hypot(pts[k+1][0] - pts[k][0], pts[k+1][1] - pts[k][1]) for k in range(len(pts)-1))

utm_len_lb_before = compute_utm_length(lb_v1_5)
utm_len_rb_before = compute_utm_length(rb_v1_5)
utm_len_lb_after = compute_utm_length(lb_v1_8)
utm_len_rb_after = compute_utm_length(rb_v1_8)

print(f"UTM Length LB Before: {utm_len_lb_before/1000.0:.3f} km | After: {utm_len_lb_after/1000.0:.3f} km | Net Reduction: -{(utm_len_lb_before - utm_len_lb_after)/1000.0:.3f} km")
print(f"UTM Length RB Before: {utm_len_rb_before/1000.0:.3f} km | After: {utm_len_rb_after/1000.0:.3f} km | Net Reduction: -{(utm_len_rb_before - utm_len_rb_after)/1000.0:.3f} km")

# Save to Ganga_Current_Banklines.gdb
sr_wm = arcpy.SpatialReference(3857)
fc_lb = f"{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_8"
fc_rb = f"{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_8"

if arcpy.Exists(fc_lb): arcpy.management.Delete(fc_lb)
arcpy.management.CreateFeatureclass(gdb_clean, "Ganga_2022_Left_Bank_Upstream_v1_8", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.AddField(fc_lb, "Length_km_UTM", "DOUBLE")
with arcpy.da.InsertCursor(fc_lb, ['SHAPE@WKT', 'Length_km_UTM']) as cur:
    cur.insertRow([lb_v1_8.wkt, utm_len_lb_after / 1000.0])

if arcpy.Exists(fc_rb): arcpy.management.Delete(fc_rb)
arcpy.management.CreateFeatureclass(gdb_clean, "Ganga_2022_Right_Bank_Upstream_v1_8", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.AddField(fc_rb, "Length_km_UTM", "DOUBLE")
with arcpy.da.InsertCursor(fc_rb, ['SHAPE@WKT', 'Length_km_UTM']) as cur:
    cur.insertRow([rb_v1_8.wkt, utm_len_rb_after / 1000.0])

print("Saved Ganga_2022_Left_Bank_Upstream_v1_8 and Right_Bank_Upstream_v1_8 successfully!")
