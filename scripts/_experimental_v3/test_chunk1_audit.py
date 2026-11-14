import os, sys, arcpy, pyproj, math
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import Point, LineString, Polygon, MultiPolygon
from shapely.ops import transform, unary_union, substring, split, linemerge

repo_root = r"C:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))
from test_chunk1_unified import split_pieces, start_list, end_list, t_start_utm, t_end_utm, cl_sub_utm, cl_wm, to_utm, to_wgs, to_wm
from execute_v3_reaches_and_generate_artifacts import prune_one_ended_pegs, audit_metrics, find_departures

gdb = os.path.join(repo_root, "Ganga.gdb")
lb_leg_fc = f"{gdb}/Ganga_2022_Left_Bank"
rb_leg_fc = f"{gdb}/Ganga_2022_Right_Bank"

def get_single_line(geom):
    if isinstance(geom, LineString): return geom
    if hasattr(geom, 'geoms'): return max(geom.geoms, key=lambda g: g.length)
    return geom

with arcpy.da.SearchCursor(lb_leg_fc, ['SHAPE@WKT']) as cur:
    lb_leg = get_single_line(wkt.loads(next(cur)[0]))
with arcpy.da.SearchCursor(rb_leg_fc, ['SHAPE@WKT']) as cur:
    rb_leg = get_single_line(wkt.loads(next(cur)[0]))

lb_leg_utm = transform(to_utm, lb_leg)
rb_leg_utm = transform(to_utm, rb_leg)

def is_pt_on(pt, pt_list, tol=2.0):
    return any(pt.distance(p) <= tol for p in pt_list)

caps = []
bank_pieces = []
for g in split_pieces.geoms:
    p0, p1 = Point(g.coords[0]), Point(g.coords[-1])
    if (is_pt_on(p0, start_list) and is_pt_on(p1, start_list)) or (is_pt_on(p0, end_list) and is_pt_on(p1, end_list)):
        caps.append(g)
    else:
        bank_pieces.append(g)

merged = linemerge(bank_pieces)
merged_lines = list(merged.geoms) if hasattr(merged, 'geoms') else [merged]

# Orient from start to end
oriented = []
for line in merged_lines:
    p0 = Point(line.coords[0])
    if not is_pt_on(p0, start_list):
        line = LineString(list(line.coords)[::-1])
    oriented.append(line)

# Determine Left vs Right:
# Looking downstream along cl_sub_utm at start:
# t_start_utm: p0 is Left, p1 is Right (nx, ny points Left)
p_t0 = Point(t_start_utm.coords[0]) # Left side of transect
oriented.sort(key=lambda line: Point(line.coords[0]).distance(p_t0))
lb_raw = oriented[0] # closest to left side
rb_raw = oriented[-1] # closest to right side

lb_v3_utm = lb_raw.simplify(30.0, preserve_topology=True)
rb_v3_utm = rb_raw.simplify(30.0, preserve_topology=True)

# Prune one-ended pegs
lb_pruned, lb_chords = prune_one_ended_pegs(lb_v3_utm)
rb_pruned, rb_chords = prune_one_ended_pegs(rb_v3_utm)

print("=" * 60)
print("CHUNK 1 METRICS AUDIT")
print("=" * 60)
metrics = audit_metrics(lb_pruned, rb_pruned, cl_sub_utm)
for k, v in metrics.items():
    print(f"  {k}: {v}")

print(f"\nSynthetic Cutoff Chords: LB={len(lb_chords)}, RB={len(rb_chords)}")
for ch in lb_chords:
    print(f"  LB Cutoff Chord: gap={ch['gap_length_m']} m, loop={ch['loop_length_m']} m, ratio={ch['ratio']}")
for ch in rb_chords:
    print(f"  RB Cutoff Chord: gap={ch['gap_length_m']} m, loop={ch['loop_length_m']} m, ratio={ch['ratio']}")

# Check departures from legacy banklines (> 300 m for > 2.0 km)
print("\nAuditing departures from legacy banklines (>300m for >2km)...")
dep_lb = find_departures(lb_pruned, lb_leg_utm, cl_sub_utm, to_wgs, dist_thresh=300.0, len_thresh=2000.0)
dep_rb = find_departures(rb_pruned, rb_leg_utm, cl_sub_utm, to_wgs, dist_thresh=300.0, len_thresh=2000.0)

print(f"Departures: LB={len(dep_lb)}, RB={len(dep_rb)}")
print("\nLeft Bank Departures:")
for i, d in enumerate(dep_lb):
    print(f"  LB Dep {i+1}: len={d['run_len_km']} km, max_dist={d['max_dist_m']} m, station={d['cl_station_start_km']} - {d['cl_station_end_km']} km, peak_coord={d['peak_coord']}")

print("\nRight Bank Departures:")
for i, d in enumerate(dep_rb):
    print(f"  RB Dep {i+1}: len={d['run_len_km']} km, max_dist={d['max_dist_m']} m, station={d['cl_station_start_km']} - {d['cl_station_end_km']} km, peak_coord={d['peak_coord']}")
