import arcpy, pyproj, numpy as np
from shapely import wkt
from shapely.geometry import Point

gdb_clean = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga_Current_Banklines.gdb'
gdb_ganga = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'

import sys
sys.path.append('scripts')
import detect_phase2a_tentacles as dpt

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
if hasattr(lb, 'geoms'): lb = max(lb.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
if hasattr(rb, 'geoms'): rb = max(rb.geoms, key=lambda g: g.length)

t_lb = dpt.detect_tentacles(lb, 'Left Bank')
t_rb = dpt.detect_tentacles(rb, 'Right Bank')

print('LB Dead-ends:')
for t in t_lb:
    if t['eta'] < 0.15:
        print("LB: i={}, j={}, Neck={:.1f}, Loop={:.1f}, Apex=({:.4f}, {:.4f})".format(
            t['i'], t['j'], t['neck_m'], t['loop_m'], t['apex_lon'], t['apex_lat']))

print('RB Dead-ends:')
for t in t_rb:
    if t['eta'] < 0.15:
        print("RB: i={}, j={}, Neck={:.1f}, Loop={:.1f}, Apex=({:.4f}, {:.4f})".format(
            t['i'], t['j'], t['neck_m'], t['loop_m'], t['apex_lon'], t['apex_lat']))
