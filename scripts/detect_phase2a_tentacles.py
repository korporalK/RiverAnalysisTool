import arcpy, pyproj, numpy as np
from shapely import wkt
from shapely.geometry import Point

gdb_clean = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga_Current_Banklines.gdb'
gdb_ganga = 'C:/Attic/Projects/Spatial/RiverAnalysisTool/Ganga.gdb'

tf_3857_to_utm44 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:32644', always_xy=True).transform
tf_3857_to_4326 = pyproj.Transformer.from_crs('EPSG:3857', 'EPSG:4326', always_xy=True).transform

with arcpy.da.SearchCursor(f'{gdb_ganga}/Ganga_Centerline_Simplified', ['SHAPE@WKT']) as cur:
    cl = wkt.loads(next(cur)[0])
if hasattr(cl, 'geoms'): cl = max(cl.geoms, key=lambda g: g.length)

def detect_tentacles(line, bank_name, max_neck_m=2500.0, min_loop_m=1000.0):
    coords = list(line.coords)
    pts_utm = [tf_3857_to_utm44(c[0], c[1]) for c in coords]
    n = len(coords)
    tentacles = []
    # Scan vertex pairs
    for i in range(0, n - 10, 5):
        for j in range(i + 10, min(i + 350, n), 5):
            neck = np.hypot(pts_utm[i][0] - pts_utm[j][0], pts_utm[i][1] - pts_utm[j][1])
            if neck < max_neck_m:
                # compute arc length
                arc = sum(np.hypot(pts_utm[k+1][0] - pts_utm[k][0], pts_utm[k+1][1] - pts_utm[k][1]) for k in range(i, j))
                if arc > min_loop_m and arc / max(neck, 1.0) > 3.0:
                    s_i = cl.project(Point(coords[i]))
                    s_j = cl.project(Point(coords[j]))
                    delta_s = abs(s_i - s_j) * 0.8660
                    eta = delta_s / arc
                    p_mid = coords[(i+j)//2]
                    p_mid_ll = tf_3857_to_4326(p_mid[0], p_mid[1])
                    tentacles.append({
                        'bank': bank_name,
                        'i': i, 'j': j,
                        'neck_m': neck,
                        'loop_m': arc,
                        'ratio_pi': arc / neck,
                        'eta': eta,
                        'apex_lon': p_mid_ll[0],
                        'apex_lat': p_mid_ll[1],
                        'stn_km': ((s_i + s_j)/2.0)/1000.0
                    })
    if not tentacles: return []
    unique = []
    tentacles.sort(key=lambda x: x['ratio_pi'], reverse=True)
    for t in tentacles:
        is_sub = False
        for u in unique:
            dist = np.hypot(t['apex_lon'] - u['apex_lon'], t['apex_lat'] - u['apex_lat'])
            if dist < 0.05: # within ~5 km
                is_sub = True
                break
        if not is_sub:
            unique.append(t)
    return unique

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Left_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    lb = wkt.loads(next(cur)[0])
if hasattr(lb, 'geoms'): lb = max(lb.geoms, key=lambda g: g.length)

with arcpy.da.SearchCursor(f'{gdb_clean}/Ganga_2022_Right_Bank_Upstream_v1_5', ['SHAPE@WKT']) as cur:
    rb = wkt.loads(next(cur)[0])
if hasattr(rb, 'geoms'): rb = max(rb.geoms, key=lambda g: g.length)

t_lb = detect_tentacles(lb, 'Left Bank')
t_rb = detect_tentacles(rb, 'Right Bank')

print(f"Tentacles found on Phase 2a Left Bank: {len(t_lb)}")
for t in t_lb:
    print(f"  LB Stn {t['stn_km']:.1f} km (Apex {t['apex_lon']:.4f}E, {t['apex_lat']:.4f}N): Loop={t['loop_m']:.1f}m, Neck={t['neck_m']:.1f}m, Pi={t['ratio_pi']:.1f}, eta={t['eta']:.4f}")

print(f"\nTentacles found on Phase 2a Right Bank: {len(t_rb)}")
for t in t_rb:
    print(f"  RB Stn {t['stn_km']:.1f} km (Apex {t['apex_lon']:.4f}E, {t['apex_lat']:.4f}N): Loop={t['loop_m']:.1f}m, Neck={t['neck_m']:.1f}m, Pi={t['ratio_pi']:.1f}, eta={t['eta']:.4f}")
