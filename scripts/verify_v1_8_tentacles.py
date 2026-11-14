import arcpy, pyproj, numpy as np, pandas as pd
from shapely import wkt
from shapely.geometry import Point

gdb_clean = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga_Current_Banklines.gdb'
gdb_ganga = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'

import sys
sys.path.append('scripts')
import detect_phase2a_tentacles as dpt

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_8', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
if hasattr(lb, 'geoms'): lb = max(lb.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_8', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
if hasattr(rb, 'geoms'): rb = max(rb.geoms, key=lambda g: g.length)

t_lb = dpt.detect_tentacles(lb, 'Left Bank')
t_rb = dpt.detect_tentacles(rb, 'Right Bank')

print(f"Tentacles found on Rebuilt Left Bank (v1.8): {len(t_lb)}")
for t in t_lb:
    print(f"  LB Stn {t['stn_km']:.1f} km (Apex {t['apex_lon']:.4f}E, {t['apex_lat']:.4f}N): Loop={t['loop_m']:.1f}m, Neck={t['neck_m']:.1f}m, Pi={t['ratio_pi']:.1f}, eta={t['eta']:.4f}")

print(f"\nTentacles found on Rebuilt Right Bank (v1.8): {len(t_rb)}")
for t in t_rb:
    print(f"  RB Stn {t['stn_km']:.1f} km (Apex {t['apex_lon']:.4f}E, {t['apex_lat']:.4f}N): Loop={t['loop_m']:.1f}m, Neck={t['neck_m']:.1f}m, Pi={t['ratio_pi']:.1f}, eta={t['eta']:.4f}")

# Dead ends:
dead_ends_lb = [t for t in t_lb if t['eta'] < 0.15]
dead_ends_rb = [t for t in t_rb if t['eta'] < 0.15]
print(f"\nTotal Dead-End Tentacles Remaining (eta < 0.15): LB = {len(dead_ends_lb)} | RB = {len(dead_ends_rb)}")
