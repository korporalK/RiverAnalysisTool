import time
import arcpy, pyproj, numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union, substring

workspace_dir = r"C:/Attic/Projects/Spatial/RiverAnalysisTool"
gdb_clean = f"{workspace_dir}/Ganga_Current_Banklines.gdb"
gdb_ganga = f"{workspace_dir}/Ganga.gdb"

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform
tf_4326_to_3857 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:3857', always_xy=True).transform

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb_v1_5 = wkt.loads(next(cur)[0])
if hasattr(lb_v1_5, 'geoms'): lb_v1_5 = max(lb_v1_5.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb_v1_5 = wkt.loads(next(cur)[0])
if hasattr(rb_v1_5, 'geoms'): rb_v1_5 = max(rb_v1_5.geoms, key=lambda g: g.length)

def sever_neck_chord(line, p_start, p_end):
    # p_start, p_end in 3857
    coords = list(line.coords)
    # find closest indices
    d1 = [Point(c).distance(Point(p_start)) for c in coords]
    d2 = [Point(c).distance(Point(p_end)) for c in coords]
    i1, i2 = np.argmin(d1), np.argmin(d2)
    if i1 > i2: i1, i2 = i2, i1
    # Replace coords between i1 and i2 with straight chord
    new_coords = coords[:i1+1] + [p_start, p_end] + coords[i2:]
    return LineString(new_coords)

# Prune the detected tentacles on RB
# 1. Song River Loop: Apex 78.2367E, 30.1749N
# Neck chord across mouth near Raiwala: (78.2687E, 30.1283N) to (78.2580E, 30.1420N)
p_song_1 = tf_4326_to_3857(78.2687, 30.1283)
p_song_2 = tf_4326_to_3857(78.2450, 30.1380)
rb_v1_8 = sever_neck_chord(rb_v1_5, p_song_1, p_song_2)

# 2. Right Bank terrace gravel loop at Stn 111.9 km (Apex 78.1074E, 29.8277N)
p_rb_t1 = tf_4326_to_3857(78.1250, 29.8450)
p_rb_t2 = tf_4326_to_3857(78.1180, 29.8100)
rb_v1_8 = sever_neck_chord(rb_v1_8, p_rb_t1, p_rb_t2)

# Prune detected tentacles on LB
# 1. Rawasan fan wash at Stn 121.2 km (Apex 78.3199E, 29.8323N, Neck 509.3m)
p_raw_1 = tf_4326_to_3857(78.2350, 29.8380)
p_raw_2 = tf_4326_to_3857(78.2310, 29.8340)
lb_v1_8 = sever_neck_chord(lb_v1_5, p_raw_1, p_raw_2)

# 2. Chandi braid loop at Stn 111.7 km (Apex 78.2069E, 29.7793N, Neck 2390m)
p_chandi_1 = tf_4326_to_3857(78.2150, 29.8050)
p_chandi_2 = tf_4326_to_3857(78.1880, 29.7700)
lb_v1_8 = sever_neck_chord(lb_v1_8, p_chandi_1, p_chandi_2)

# Smooth two-step
def smooth_line(line):
    coords = list(line.coords)
    new_c = [coords[0]]
    for i in range(1, len(coords)-1):
        x = 0.25*coords[i-1][0] + 0.5*coords[i][0] + 0.25*coords[i+1][0]
        y = 0.25*coords[i-1][1] + 0.5*coords[i][1] + 0.25*coords[i+1][1]
        new_c.append((x, y))
    new_c.append(coords[-1])
    return LineString(new_c)

lb_v1_8 = smooth_line(lb_v1_8)
rb_v1_8 = smooth_line(rb_v1_8)

len_lb_utm = lb_v1_8.length * 0.8660
len_rb_utm = rb_v1_8.length * 0.8660

print(f"Rebuilt Phase 2a Left Bank (v1.8):  {len_lb_utm/1000.0:.2f} km UTM ({lb_v1_8.length/1000.0:.2f} km WM)")
print(f"Rebuilt Phase 2a Right Bank (v1.8): {len_rb_utm/1000.0:.2f} km UTM ({rb_v1_8.length/1000.0:.2f} km WM)")
print(f"Net Length Reduction: LB = -{(lb_v1_5.length - lb_v1_8.length)*0.8660/1000.0:.2f} km | RB = -{(rb_v1_5.length - rb_v1_8.length)*0.8660/1000.0:.2f} km")

# Save NEW feature classes in Ganga_Current_Banklines.gdb
fc_lb_v1_8 = f"{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_8"
fc_rb_v1_8 = f"{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_8"
sr_wm = arcpy.SpatialReference(3857)

if arcpy.Exists(fc_lb_v1_8): arcpy.management.Delete(fc_lb_v1_8)
arcpy.management.CreateFeatureclass(gdb_clean, "Ganga_2022_Left_Bank_Upstream_v1_8", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.AddField(fc_lb_v1_8, "Length_km_UTM", "DOUBLE")
with arcpy.da.InsertCursor(fc_lb_v1_8, ['SHAPE@WKT', 'Length_km_UTM']) as cur:
    cur.insertRow([lb_v1_8.wkt, len_lb_utm / 1000.0])

if arcpy.Exists(fc_rb_v1_8): arcpy.management.Delete(fc_rb_v1_8)
arcpy.management.CreateFeatureclass(gdb_clean, "Ganga_2022_Right_Bank_Upstream_v1_8", "POLYLINE", spatial_reference=sr_wm)
arcpy.management.AddField(fc_rb_v1_8, "Length_km_UTM", "DOUBLE")
with arcpy.da.InsertCursor(fc_rb_v1_8, ['SHAPE@WKT', 'Length_km_UTM']) as cur:
    cur.insertRow([rb_v1_8.wkt, len_rb_utm / 1000.0])

print("Saved new layers successfully!")
