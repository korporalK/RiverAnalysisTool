import arcpy
import numpy as np
import math
from shapely.wkt import loads as load_wkt
from shapely.geometry import box, LineString, Polygon, Point
from shapely.strtree import STRtree
from shapely.ops import substring, unary_union

gdb_path = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediate1.gdb'
arcpy.env.workspace = gdb_path

with arcpy.da.SearchCursor('test_jordan_rb', ['SHAPE@WKT']) as cur:
    for row in cur: rb = load_wkt(row[0])

with arcpy.da.SearchCursor('test_jordan_lb', ['SHAPE@WKT']) as cur:
    for row in cur: lb = load_wkt(row[0])

guide_line = None
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step9_Final_Smoothed_Centerline', ['SHAPE@WKT']) as cur:
    for row in cur: guide_line = load_wkt(row[0])

step2_geoms = []
with arcpy.da.SearchCursor(r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb\Step2_Reach_Span_Filtered', ['SHAPE@WKT']) as cur:
    for row in cur:
        if row[0]: step2_geoms.append(load_wkt(row[0]))

water_tree = STRtree(step2_geoms)

def custom_prune(bankline, guide_line, opposite_bank, step1_water):
    coords = list(bankline.coords) if bankline.geom_type == 'LineString' else []
    if not coords:
        for g in bankline.geoms: coords.extend(list(g.coords))
        
    g_coords = list(guide_line.coords) if guide_line.geom_type == 'LineString' else []
    if not g_coords:
        for g in guide_line.geoms: g_coords.extend(list(g.coords))
    guide_line = LineString(g_coords)
    bankline = LineString(coords)

    total_guide_len = guide_line.length
    curr_s = 0.0
    chunks = []
    chunk_size_m = 50000.0
    overlap_m = 5000.0
    while curr_s < total_guide_len:
        s_end = min(total_guide_len, curr_s + chunk_size_m + overlap_m)
        chunks.append((curr_s, s_end))
        if s_end == total_guide_len: break
        curr_s += chunk_size_m

    identified_cuts = []
    step_val = 4
    min_loop_length_m = 1000.0
    max_loop_length_m = 25000.0
    max_mouth_width_m = 800.0
    xi_threshold = 0.18
    eta_threshold = 0.18

    for s_start, s_end in chunks:
        sub_guide = substring(guide_line, s_start, s_end)
        p_start = guide_line.interpolate(s_start)
        p_end = guide_line.interpolate(s_end)
        b_s1 = max(0.0, bankline.project(p_start) - 5000.0)
        b_s2 = min(bankline.length, bankline.project(p_end) + 5000.0)
        if b_s2 - b_s1 < min_loop_length_m: continue

        sub_bank = substring(bankline, b_s1, b_s2)
        c_sub = list(sub_bank.coords)
        n = len(c_sub)
        if n < 10: continue

        cum_lens = np.zeros(n)
        for k in range(1, n):
            cum_lens[k] = cum_lens[k-1] + math.hypot(c_sub[k][0]-c_sub[k-1][0], c_sub[k][1]-c_sub[k-1][1])

        st_sub = np.array([sub_guide.project(Point(c)) + s_start for c in c_sub])
        min_idx_gap = max(10, int(min_loop_length_m / (step_val * 10.0)))

        for i in range(0, n, step_val):
            ci = np.array(c_sub[i])
            for j in range(i + min_idx_gap, n, step_val):
                path_len = cum_lens[j] - cum_lens[i]
                if path_len < min_loop_length_m: continue
                if path_len > max_loop_length_m: break

                cj = np.array(c_sub[j])
                chord_dist = math.hypot(cj[0]-ci[0], cj[1]-ci[1])
                if chord_dist > max_mouth_width_m: continue

                glob_s_i = st_sub[i]
                glob_s_j = st_sub[j]
                delta_guide = abs(glob_s_j - glob_s_i)
                xi = chord_dist / path_len
                eta = delta_guide / path_len

                if xi < xi_threshold and eta < eta_threshold:
                    chord = LineString([c_sub[i], c_sub[j]])
                    if opposite_bank and (chord.crosses(opposite_bank) or chord.distance(opposite_bank) < 30.0):
                        continue

                    # Water check
                    loop_sub = LineString(c_sub[i:j+1])
                    l_poly = Polygon(list(loop_sub.coords) + [c_sub[i]])
                    if not l_poly.is_valid: l_poly = l_poly.buffer(0)
                    
                    w_area = 0.0
                    rho_loop = 0.0
                    if l_poly.area > 0:
                        matches = water_tree.query(l_poly)
                        if len(matches) > 0:
                            inters = [l_poly.intersection(step2_geoms[int(m)]) for m in matches]
                            w_area = unary_union([g for g in inters if not g.is_empty and g.area > 0]).area
                            rho_loop = w_area / l_poly.area

                    # Refined Invariant:
                    is_longitudinal = (eta >= 0.15 or xi >= 0.18)
                    is_massive = (w_area >= 3_000_000.0 and eta >= 0.08)
                    if (is_longitudinal and (w_area >= 500_000.0 or (rho_loop >= 0.15 and w_area >= 200_000.0))) or is_massive:
                        continue # Legitimate meander bend carrying discharge

                    identified_cuts.append((b_s1 + cum_lens[i], b_s1 + cum_lens[j], path_len, chord_dist, delta_guide, xi, eta, c_sub[i], c_sub[j], glob_s_i, w_area))

    print(f"Total candidate cuts found: {len(identified_cuts)}")
    # Sort and pick non-overlapping
    identified_cuts.sort(key=lambda x: x[2], reverse=True)
    selected = []
    for cut in identified_cuts:
        s_i, s_j = cut[0], cut[1]
        overlap = False
        for sel in selected:
            if not (s_j <= sel[0] or s_i >= sel[1]):
                overlap = True
                break
        if not overlap:
            selected.append(cut)

    selected.sort(key=lambda x: x[0])
    print(f"Selected non-overlapping cuts: {len(selected)}")
    for idx, c in enumerate(selected):
        print(f"Cut {idx+1}: station={c[9]/1000.0:.2f} km, loop_len={c[2]:.1f} m, chord={c[3]:.1f} m, xi={c[5]:.3f}, eta={c[6]:.3f}, w_area={c[10]/1e6:.2f} km2")

custom_prune(rb, guide_line, lb, step2_geoms)
