import arcpy, pyproj, numpy as np
from shapely import wkt
from shapely.geometry import Point, LineString

gdb_clean = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga_Current_Banklines.gdb'
gdb_ganga = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'
import sys
sys.path.append('scripts')
import detect_phase2a_tentacles as dpt

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
if hasattr(rb, 'geoms'): rb = max(rb.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
if hasattr(lb, 'geoms'): lb = max(lb.geoms, key=lambda g: g.length)

coords_lb = list(lb.coords)

# LB dead-end intervals to sever:
# LB: i=1895, j=1910, Neck=391.1 (Lateral wash)
# LB: i=1410, j=1785 (Rawasan fan wash + sub-branches)
# LB: i=1205, j=1455 (Chandi loop)
# Note that Chandi (1205-1455) and Rawasan (1410-1785) touch/overlap at the Haridwar braid junction.
# Let's inspect cutting 1895-1910, then 1410-1785, then 1205-1455:
coords_lb = coords_lb[:1895] + [coords_lb[1895], coords_lb[1910]] + coords_lb[1911:]
coords_lb = coords_lb[:1410] + [coords_lb[1410], coords_lb[1785]] + coords_lb[1786:]
coords_lb = coords_lb[:1205] + [coords_lb[1205], coords_lb[1410]] + coords_lb[1411:]
lb_clean = LineString(coords_lb)
t_lb = dpt.detect_tentacles(lb_clean, 'Left Bank')
print('LB tentacles remaining:', len(t_lb))
for t in t_lb:
    print("  LB: Loop={:.1f}m, Neck={:.1f}m, eta={:.4f}, Apex=({:.4f}, {:.4f})".format(
        t['loop_m'], t['neck_m'], t['eta'], t['apex_lon'], t['apex_lat']))

