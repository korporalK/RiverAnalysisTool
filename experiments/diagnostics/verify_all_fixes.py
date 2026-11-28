import arcpy
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, LineString, Point
import math

gdb1 = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
gdbi = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'

def load_fc(gdb, fc):
    with arcpy.da.SearchCursor(f"{gdb}\\{fc}", ['SHAPE@WKT']) as cur:
        for row in cur:
            if row[0]: return load_wkt(row[0])
    return None

t_lb = load_fc(gdb1, 'test_jordan_lb')
t_rb = load_fc(gdb1, 'test_jordan_rb')
t_env = load_fc(gdb1, 'test_jordan_water_envelope')
w_lb = load_fc(gdb1, 'walkthrough_jordan_lb')
w_rb = load_fc(gdb1, 'walkthrough_jordan_rb')
w_env = load_fc(gdb1, 'walkthrough_water_envelope')

guide_line = load_fc(gdbi, 'Step9_Final_Smoothed_Centerline')

step2_geoms = []
with arcpy.da.SearchCursor(f"{gdbi}\\Step2_Reach_Span_Filtered", ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

print("=================================================================")
print("1. TOPOLOGICAL INVARIANTS & LAYER SYNCHRONIZATION")
print("=================================================================")
print(f"test_jordan_lb:        Length = {t_lb.length/1000.0:.3f} km, is_simple = {t_lb.is_simple}")
print(f"test_jordan_rb:        Length = {t_rb.length/1000.0:.3f} km, is_simple = {t_rb.is_simple}")
print(f"walkthrough_jordan_lb: Length = {w_lb.length/1000.0:.3f} km, is_simple = {w_lb.is_simple}")
print(f"walkthrough_jordan_rb: Length = {w_rb.length/1000.0:.3f} km, is_simple = {w_rb.is_simple}")

crosses = t_lb.crosses(t_rb)
clearance = t_lb.distance(t_rb)
print(f"Mutual Bank Crossing:  {crosses}")
print(f"Minimum Bank Clearance: {clearance:.2f} m (Requirement: >= 30.0 m)")

print("\n=================================================================")
print("2. PATNA / RAGHOPUR REACH (Station 1530 - 1565 km)")
print("=================================================================")
# Pop-up point from Screenshot 4: 9500129.0, 2946263.2
b_patna = box(9480000, 2935000, 9510000, 2960000)
w_tot_patna = sum(wg.intersection(b_patna).area for wg in step2_geoms if wg.intersects(b_patna))
w_out_patna = sum(wg.intersection(b_patna).difference(t_env).area for wg in step2_geoms if wg.intersects(b_patna))
print(f"Patna Water Total in Box:     {w_tot_patna/1e6:.2f} km2")
print(f"Patna Water Outside Envelope: {w_out_patna/1e6:.4f} km2 ({w_out_patna/max(w_tot_patna,1)*100:.3f}%)")

# Cross-section checks across Patna braidplain:
xs = [9488000, 9490000, 9492000, 9494000, 9496000, 9498000, 9500000]
print(f"{'X':10s} | {'LB_Y':12s} | {'RB_Y':12s} | {'Channel Width (m)':18s}")
print("-" * 60)
for x in xs:
    v = LineString([(x, 2930000), (x, 2965000)])
    i_lb = t_lb.intersection(v)
    i_rb = t_rb.intersection(v)
    y_lb = f"{i_lb.y:.1f}" if i_lb.geom_type == 'Point' else (f"{[round(p.y,1) for p in i_lb.geoms]}" if i_lb.geom_type == 'MultiPoint' else "None")
    y_rb = f"{i_rb.y:.1f}" if i_rb.geom_type == 'Point' else (f"{[round(p.y,1) for p in i_rb.geoms]}" if i_rb.geom_type == 'MultiPoint' else "None")
    cw = f"{abs(i_lb.y - i_rb.y):.1f}" if (i_lb.geom_type == 'Point' and i_rb.geom_type == 'Point') else "Multi/Complex"
    print(f"{x:10d} | {y_lb:12s} | {y_rb:12s} | {cw:18s}")

print("\n=================================================================")
print("3. U-LOOP SCAN ACROSS CORRIDOR")
print("=================================================================")
rb_coords = list(t_rb.coords) if t_rb.geom_type == 'LineString' else []
if not rb_coords:
    for g in t_rb.geoms: rb_coords.extend(list(g.coords))

n = len(rb_coords)
cum_len = [0.0]
for k in range(1, n):
    cum_len.append(cum_len[-1] + math.hypot(rb_coords[k][0]-rb_coords[k-1][0], rb_coords[k][1]-rb_coords[k-1][1]))

u_loops = []
for i in range(0, n, 5):
    for j in range(i + 20, min(n, i + 300), 5):
        L = cum_len[j] - cum_len[i]
        if L < 1500.0: continue
        if L > 15000.0: break
        d = math.hypot(rb_coords[j][0] - rb_coords[i][0], rb_coords[j][1] - rb_coords[i][1])
        if d <= 800.0:
            xi = d / L
            if xi <= 0.18:
                p_chord = (rb_coords[j][0] - rb_coords[i][0], rb_coords[j][1] - rb_coords[i][1])
                c_len = math.hypot(*p_chord)
                nx, ny = -p_chord[1] / c_len, p_chord[0] / c_len
                max_depth = max(abs((rb_coords[k][0] - rb_coords[i][0]) * nx + (rb_coords[k][1] - rb_coords[i][1]) * ny) for k in range(i, j))
                s_mid = guide_line.project(Point(rb_coords[(i+j)//2]))
                u_loops.append((i, j, d, L, xi, max_depth, s_mid, rb_coords[i], rb_coords[j]))

u_loops.sort(key=lambda x: x[5], reverse=True)
distinct = []
for loop in u_loops:
    i, j = loop[0], loop[1]
    overlap = False
    for d in distinct:
        if not (j <= d[0] or i >= d[1]):
            overlap = True
            break
    if not overlap:
        distinct.append(loop)

print(f"Remaining deep U-loops on Right Bank: {len(distinct)}")
for idx, d in enumerate(sorted(distinct, key=lambda x: x[6])):
    print(f"  Loop {idx+1}: Station={d[6]/1000.0:.2f} km, Depth={d[5]:.1f} m, Mouth={d[2]:.1f} m, Length={d[3]:.1f} m, xi={d[4]:.3f}")
