# -*- coding: utf-8 -*-
"""
Seamlessly joins all Ganga 2022 bankline sections (Upstream_v1_8 -> Oct15_fill_Bijnor ->
Stage3 -> Oct15_fill_Munger_Farakka) at exact geometric intersections (0.000 m gap, zero
synthetic bridge chords) and exports:
  1. Single-feature continuous layers:
     - Ganga_2022_Banklines_FullCorridor_Joined_L / _R
       in both Ganga_Current_Banklines.gdb and Ganga.gdb.
  2. Provenance-segmented seamless layers:
     - Ganga_2022_Banklines_CurrentBest_L_v0 / _R_v0
       in Ganga_Current_Banklines.gdb (matching original schema, 0.000 m junction gaps).
  3. Updated coverage & junction summary CSVs in outputs/tables/.
"""

import csv
import math
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import arcpy
from pyproj import Geod, Transformer
from shapely.geometry import LineString, MultiPoint, Point
from shapely.ops import substring, transform

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "scripts"))

from RiverBodyExtractor import (
    enforce_non_crossing_banks,
    prune_dimensionless_confluence_loops,
    prune_hairpin_loops,
    untangle_bankline_self_intersections,
)

GDB_CUR = os.path.join(REPO_DIR, "Ganga_Current_Banklines.gdb")
GDB_GAN = os.path.join(REPO_DIR, "Ganga.gdb")
OUT_TBL = os.path.join(REPO_DIR, "outputs", "tables")
ART_DIR = (
    r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"
)

SR_WM = arcpy.SpatialReference(3857)
TOTAL_GROUND_KM = 1770.80
TF_3857_TO_4326 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
TF_4326_TO_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
TF_3857_TO_UTM44 = Transformer.from_crs("EPSG:3857", "EPSG:32644", always_xy=True).transform
TF_3857_TO_UTM45 = Transformer.from_crs("EPSG:3857", "EPSG:32645", always_xy=True).transform

USER_CHECKED_WINDOW_SPECS = {
    "Left": [
        (78.9770, 27.8400, "User-checked Win 4 (Budaun-Kasganj LB): inner chute cut in Stage3 (remediated)"),
        (84.6335, 25.7799, "User-checked Case 2 (Chapra-Revelganj LB): remediated (Ghaghara off-channel loop severed)"),
    ],
    "Right": [
        (82.0561, 25.2562, "User-checked Case 1 (Mirzapur-Sirsa RB): remediated (off-channel excursion severed)"),
        (84.7364, 25.6983, "User-checked Case 3 (Danapur-Arrah RB): remediated (Sone intrusion severed)"),
        (85.0261, 25.6392, "User-checked Case 4 (Patna Digha RB): remediated (urban drainage hook severed)"),
    ],
}


def load_single_line(fc_path: str, oid_filter: Optional[int] = None) -> LineString:
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if oid_filter is not None and oid != oid_filter:
                continue
            if geom is None:
                continue
            pts = [(p.X, p.Y) for part in geom.getPart() for p in part if p]
            if len(pts) >= 2:
                return LineString(pts)
    raise RuntimeError(f"No valid line found in {fc_path} (oid_filter={oid_filter})")


def line_to_arcpy_polyline(line: LineString) -> arcpy.Polyline:
    arr = arcpy.Array([arcpy.Point(x, y) for x, y in line.coords])
    return arcpy.Polyline(arr, SR_WM)


def compute_utm_length_km(line_3857: LineString) -> float:
    """Computes UTM metric polyline length matching build_current_best_v0_and_coverage.py."""
    if line_3857 is None or line_3857.is_empty:
        return 0.0
    coords = list(line_3857.coords)
    if len(coords) < 2:
        return 0.0
    mid_pt = coords[len(coords) // 2]
    lon_mid, _ = TF_3857_TO_4326(mid_pt[0], mid_pt[1])
    trans = TF_3857_TO_UTM44 if lon_mid < 84.0 else TF_3857_TO_UTM45
    utm_pts = [trans(x, y) for x, y in coords]
    total_m = 0.0
    for i in range(len(utm_pts) - 1):
        total_m += math.hypot(utm_pts[i + 1][0] - utm_pts[i][0], utm_pts[i + 1][1] - utm_pts[i][1])
    return total_m / 1000.0


def extract_sub_by_chainage(line: LineString, s0: float, s1: float) -> LineString:
    s0_c = max(0.0, min(line.length, s0))
    s1_c = max(0.0, min(line.length, s1))
    seg = substring(line, s0_c, s1_c)
    if not isinstance(seg, LineString) or seg.length <= 0:
        raise RuntimeError(f"Invalid substring [{s0_c}, {s1_c}]")
    return seg


def clean_oct15_fill(seg: LineString, guide: LineString) -> LineString:
    c1, _ = prune_dimensionless_confluence_loops(
        seg,
        guide,
        xi_threshold=0.18,
        eta_threshold=0.18,
        min_loop_length_m=500.0,
        max_loop_length_m=65000.0,
        max_mouth_width_m=900.0,
        step_val=1,
    )
    c2 = prune_hairpin_loops(
        c1,
        max_neck_width=860.0,
        min_loop_length=350.0,
        max_loop_length=25000.0,
        guide_line=guide,
        max_passes=4,
    )
    return untangle_bankline_self_intersections(c2)


def trim_terminal_cross_channel_cap(line: LineString, guide: LineString) -> Tuple[LineString, Dict[str, Any]]:
    """
    Removes terminal AOI/barrage end-cap wrap-arounds where a bankline turns >= 90 deg
    away from the downstream guide direction past the terminal guide projection and loops
    back upstream toward the opposite bank (e.g., Farakka right-bank barrage traverse).
    """
    coords = list(line.coords)
    if len(coords) < 20:
        return line, {"trimmed": False, "reason": "too_short"}

    # Check only the terminal 25 km
    cum = [0.0]
    for i in range(1, len(coords)):
        cum.append(cum[-1] + math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1]))
    total_len = cum[-1]
    start_idx = next((i for i, d in enumerate(cum) if d >= total_len - 25000.0), 0)

    # Identify vertices strictly projected onto the terminal endpoint of guide_line (rem < 50m)
    g_len = guide.length
    s_vals = [float(guide.project(Point(c))) for c in coords[start_idx:]]
    lons = [TF_3857_TO_4326(c[0], c[1])[0] for c in coords[start_idx:]]

    # If the tail overshoots the guide end AND then climbs sharply northward / backtracks west
    # (negative longitude step or sustained cross-channel turn), trim right before the tail
    # enters the terminal cl_end cross-channel return loop.
    tail_at_end = [k for k, sv in enumerate(s_vals) if (g_len - sv) < 10.0]
    if len(tail_at_end) >= 4:
        k_first_end = tail_at_end[0]
        max_lon_k = max(range(max(0, k_first_end - 5), len(lons)), key=lambda k: lons[k])
        backtrack_lon = lons[max_lon_k] - lons[-1]
        if backtrack_lon > 0.015:  # > ~1.5 km backtracking upstream
            cut_idx = start_idx + max(0, k_first_end - 1)
            trimmed = LineString(coords[: cut_idx + 1])
            return trimmed, {
                "trimmed": True,
                "removed_km": (total_len - trimmed.length) / 1000.0,
                "cut_ll": TF_3857_TO_4326(*coords[cut_idx]),
                "old_end_ll": TF_3857_TO_4326(*coords[-1]),
            }
    return line, {"trimmed": False, "reason": "clean_tail"}


def unit_tangent_at(line: LineString, s: float, delta: float = 250.0) -> Tuple[float, float]:
    s0 = max(0.0, s - delta)
    s1 = min(line.length, s + delta)
    p0 = line.interpolate(s0)
    p1 = line.interpolate(s1)
    dx, dy = p1.x - p0.x, p1.y - p0.y
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (1.0, 0.0)


def extract_intersection_points(a: LineString, b: LineString) -> List[Point]:
    inter = a.intersection(b)
    if inter.is_empty:
        return []
    pts: List[Point] = []
    if inter.geom_type == "Point":
        pts.append(inter)
    elif inter.geom_type in ("MultiPoint", "GeometryCollection"):
        for g in inter.geoms:
            if g.geom_type == "Point":
                pts.append(g)
            elif g.geom_type == "LineString" and len(g.coords) >= 1:
                pts.append(Point(g.coords[len(g.coords) // 2]))
    elif inter.geom_type == "LineString" and len(inter.coords) >= 1:
        pts.append(Point(inter.coords[len(inter.coords) // 2]))
    return pts


def pick_best_splice(
    a: LineString,
    b: LineString,
    prefer: str,
    min_cos: float = 0.50,
    max_rem_a_m: Optional[float] = None,
) -> Dict[str, Any]:
    """
    prefer='end_of_a': near end of A / start of B (J1: Up->Gap1, J3: Stage3->Gap2)
    prefer='start_of_b': near start of B (J2: Gap1->Stage3)
    """
    pts = extract_intersection_points(a, b)
    cands = []
    for p in pts:
        sa = float(a.project(p))
        sb = float(b.project(p))
        rem_a = float(a.length - sa)
        if max_rem_a_m is not None and rem_a > max_rem_a_m:
            continue
        ta = unit_tangent_at(a, sa)
        tb = unit_tangent_at(b, sb)
        cos_ang = ta[0] * tb[0] + ta[1] * tb[1]
        if cos_ang < min_cos:
            continue
        cands.append({
            "pt": p,
            "sa": sa,
            "sb": sb,
            "rem_a": rem_a,
            "cos": cos_ang,
            "ll": TF_3857_TO_4326(p.x, p.y),
        })
    if not cands:
        raise RuntimeError(f"No valid splice intersection found (prefer={prefer}, min_cos={min_cos}, n_raw={len(pts)})")
    if prefer == "end_of_a":
        cands.sort(key=lambda c: (c["rem_a"], -c["cos"]))
    elif prefer == "start_of_b":
        cands.sort(key=lambda c: (c["sb"], -c["cos"]))
    else:
        raise ValueError(prefer)
    return cands[0]


def dedup_coords(coords: List[Tuple[float, float]], tol: float = 1e-4) -> List[Tuple[float, float]]:
    out = []
    for c in coords:
        if not out or math.hypot(c[0] - out[-1][0], c[1] - out[-1][1]) > tol:
            out.append(c)
    return out


def splice_two(a: LineString, b: LineString, sa: float, sb: float, p: Point) -> Tuple[LineString, LineString, LineString]:
    seg_a = substring(a, 0.0, sa)
    seg_b = substring(b, sb, b.length)
    ca = dedup_coords(list(seg_a.coords) + [(p.x, p.y)])
    cb = dedup_coords([(p.x, p.y)] + list(seg_b.coords))
    joined = LineString(dedup_coords(ca + cb))
    return LineString(ca), LineString(cb), joined


def wm_pt_to_ground_stn(x: float, y: float, guide: LineString, scale_ground: float) -> float:
    return (float(guide.project(Point(x, y))) / 1000.0) * scale_ground


def chainage_bounds_ground_km(line_3857: LineString, guide_3857: LineString, scale_ground: float) -> Tuple[float, float]:
    """Projects endpoints of line onto guide_3857 using exact 1,770.80 km ground scale."""
    s0 = wm_pt_to_ground_stn(line_3857.coords[0][0], line_3857.coords[0][1], guide_3857, scale_ground)
    s1 = wm_pt_to_ground_stn(line_3857.coords[-1][0], line_3857.coords[-1][1], guide_3857, scale_ground)
    if s0 > s1:
        s0, s1 = s1, s0
    return s0, s1


def split_stage3_with_provenance(
    s3_spliced: LineString,
    bank_label: str,
    guide_3857: LineString,
    scale_ground: float,
) -> List[Dict[str, Any]]:
    """Splits seamless Stage3 segment at exact +/-6 km user-checked windows matching build_current_best_v0_and_coverage.py."""
    s_min_total, s_max_total = chainage_bounds_ground_km(s3_spliced, guide_3857, scale_ground)
    coords = list(s3_spliced.coords)
    stns = [wm_pt_to_ground_stn(x, y, guide_3857, scale_ground) for x, y in coords]

    win_idx_ranges = []
    for lon, lat, note in USER_CHECKED_WINDOW_SPECS[bank_label]:
        cx, cy = TF_4326_TO_3857(lon, lat)
        stn_c = wm_pt_to_ground_stn(cx, cy, guide_3857, scale_ground)
        w_start, w_end = stn_c - 6.0, stn_c + 6.0
        inside_indices = [i for i, s in enumerate(stns) if w_start <= s <= w_end]
        if inside_indices:
            win_idx_ranges.append((min(inside_indices), max(inside_indices), note))
    win_idx_ranges.sort(key=lambda x: x[0])

    rows: List[Dict[str, Any]] = []
    curr_idx = 0
    curr_stn = s_min_total
    for i0, i1, note in win_idx_ranges:
        if i0 > curr_idx:
            seg_coords = coords[curr_idx : i0 + 1]
            s_to = stns[i0]
            rows.append({
                "Bank": bank_label,
                "Source": "Stage3",
                "Station_from_km": curr_stn,
                "Station_to_km": s_to,
                "Review": "unreviewed",
                "Is_Synthetic": 0,
                "geom": LineString(seg_coords),
                "Notes": "Stage3 active-belt boundary (seamlessly spliced; unreviewed outside inspected windows)",
            })
            curr_stn = s_to
        seg_coords = coords[i0 : i1 + 1]
        s_to = stns[i1]
        rows.append({
            "Bank": bank_label,
            "Source": "Stage3",
            "Station_from_km": curr_stn,
            "Station_to_km": s_to,
            "Review": "user-checked",
            "Is_Synthetic": 0,
            "geom": LineString(seg_coords),
            "Notes": note,
        })
        curr_stn = s_to
        curr_idx = i1

    if curr_idx < len(coords) - 1:
        seg_coords = coords[curr_idx:]
        rows.append({
            "Bank": bank_label,
            "Source": "Stage3",
            "Station_from_km": curr_stn,
            "Station_to_km": s_max_total,
            "Review": "unreviewed",
            "Is_Synthetic": 0,
            "geom": LineString(seg_coords),
            "Notes": "Stage3 active-belt boundary (seamlessly spliced; unreviewed outside inspected windows)",
        })
    return rows


def write_current_best_fc(gdb_path: str, fc_name: str, rows: List[Dict[str, Any]]) -> None:
    out_fc = os.path.join(gdb_path, fc_name)
    arcpy.env.overwriteOutput = True
    if arcpy.Exists(out_fc):
        arcpy.management.Delete(out_fc)
    arcpy.management.CreateFeatureclass(gdb_path, fc_name, "POLYLINE", spatial_reference=SR_WM)
    fields = [
        ("Source", "TEXT", 32),
        ("Station_from_km", "DOUBLE", None),
        ("Station_to_km", "DOUBLE", None),
        ("Review", "TEXT", 32),
        ("Is_Synthetic", "SHORT", None),
    ]
    for fname, ftype, flen in fields:
        if flen is not None:
            arcpy.management.AddField(out_fc, fname, ftype, field_length=flen)
        else:
            arcpy.management.AddField(out_fc, fname, ftype)

    ins_fields = ["SHAPE@", "Source", "Station_from_km", "Station_to_km", "Review", "Is_Synthetic"]
    with arcpy.da.InsertCursor(out_fc, ins_fields) as cur:
        for r in rows:
            shp = line_to_arcpy_polyline(r["geom"]) if r["geom"] is not None else None
            cur.insertRow([
                shp,
                r["Source"],
                round(float(r["Station_from_km"]), 4),
                round(float(r["Station_to_km"]), 4),
                r["Review"],
                int(r["Is_Synthetic"]),
            ])


def write_joined_fc(gdb_path: str, fc_name: str, meta: Dict[str, Any], line: LineString) -> None:
    out_fc = os.path.join(gdb_path, fc_name)
    arcpy.env.overwriteOutput = True
    if arcpy.Exists(out_fc):
        arcpy.management.Delete(out_fc)
    arcpy.management.CreateFeatureclass(gdb_path, fc_name, "POLYLINE", spatial_reference=SR_WM)
    schema = [
        ("Bank", "TEXT", 16),
        ("Source_Chain", "TEXT", 128),
        ("Station_from_km", "DOUBLE", None),
        ("Station_to_km", "DOUBLE", None),
        ("Span_ground_km", "DOUBLE", None),
        ("Length_UTM_km", "DOUBLE", None),
        ("N_Splice_Junctions", "SHORT", None),
        ("Max_Transition_Gap_m", "DOUBLE", None),
        ("Is_Simple", "SHORT", None),
        ("N_Tentacles", "SHORT", None),
        ("Cross_Bank_Intersections", "SHORT", None),
        ("Notes", "TEXT", 255),
    ]
    for fname, ftype, flen in schema:
        if flen is not None:
            arcpy.management.AddField(out_fc, fname, ftype, field_length=flen)
        else:
            arcpy.management.AddField(out_fc, fname, ftype)

    fields = ["SHAPE@"] + [s[0] for s in schema]
    with arcpy.da.InsertCursor(out_fc, fields) as cur:
        cur.insertRow([
            line_to_arcpy_polyline(line),
            meta["Bank"],
            meta["Source_Chain"],
            round(float(meta["Station_from_km"]), 4),
            round(float(meta["Station_to_km"]), 4),
            round(float(meta["Span_ground_km"]), 4),
            round(float(meta["Length_UTM_km"]), 4),
            int(meta["N_Splice_Junctions"]),
            round(float(meta["Max_Transition_Gap_m"]), 6),
            int(meta["Is_Simple"]),
            int(meta["N_Tentacles"]),
            int(meta["Cross_Bank_Intersections"]),
            meta["Notes"][:255],
        ])


def count_utm_tentacles(line_wm: LineString, guide_wm: LineString) -> int:
    from shapely.ops import unary_union
    # Split along 84.0E just like validate_global_banklines_qa.analyze_line_qa
    from validate_global_banklines_qa import analyze_line_qa
    res = analyze_line_qa([line_wm], guide_wm)
    return int(res["n_tentacles"]), res


def build_bank_pipeline(
    bank_label: str,
    up_fc: str,
    s3_fc: str,
    o15_fc: str,
    guide: LineString,
    scale_ground: float,
) -> Dict[str, Any]:
    up = load_single_line(up_fc)
    s3 = load_single_line(s3_fc)
    o15 = load_single_line(o15_fc, oid_filter=2)

    gap1_raw = extract_sub_by_chainage(o15, 65000.0, 220000.0)
    gap2_raw = extract_sub_by_chainage(o15, 1850000.0, o15.length)
    gap1 = clean_oct15_fill(gap1_raw, guide)
    gap2_clean = clean_oct15_fill(gap2_raw, guide)
    gap2, cap_info = trim_terminal_cross_channel_cap(gap2_clean, guide)

    print(f"[{bank_label}] Farakka cap check: {cap_info}")

    # Pick exact intersection splices (Left J3 uses high tangent alignment cos>=0.90 to avoid minor downstream bump)
    j1 = pick_best_splice(up, gap1, prefer="end_of_a", min_cos=0.50, max_rem_a_m=2000.0)
    j2 = pick_best_splice(gap1, s3, prefer="start_of_b", min_cos=0.50)
    j3_min_cos = 0.90 if bank_label == "Left" else 0.45
    j3 = pick_best_splice(s3, gap2, prefer="end_of_a", min_cos=j3_min_cos, max_rem_a_m=5000.0)

    print(f"[{bank_label}] J1 (Up->Oct15_gap1):   {j1['ll']} rem_a={j1['rem_a']:.1f}m sb={j1['sb']:.1f}m cos={j1['cos']:+.3f}")
    print(f"[{bank_label}] J2 (Oct15_gap1->S3):   {j2['ll']} sa={j2['sa']:.1f}m sb={j2['sb']:.1f}m cos={j2['cos']:+.3f}")
    print(f"[{bank_label}] J3 (S3->Oct15_gap2):   {j3['ll']} rem_a={j3['rem_a']:.1f}m sb={j3['sb']:.1f}m cos={j3['cos']:+.3f}")

    # Trim each section strictly at exact intersection points [J1, J2, J3]
    seg_up = LineString(dedup_coords(list(substring(up, 0.0, j1["sa"]).coords) + [(j1["pt"].x, j1["pt"].y)]))
    seg_gap1 = LineString(dedup_coords([(j1["pt"].x, j1["pt"].y)] + list(substring(gap1, j1["sb"], j2["sa"]).coords) + [(j2["pt"].x, j2["pt"].y)]))
    seg_s3 = LineString(dedup_coords([(j2["pt"].x, j2["pt"].y)] + list(substring(s3, j2["sb"], j3["sa"]).coords) + [(j3["pt"].x, j3["pt"].y)]))
    seg_gap2 = LineString(dedup_coords([(j3["pt"].x, j3["pt"].y)] + list(substring(gap2, j3["sb"], gap2.length).coords)))

    joined_raw = LineString(dedup_coords(
        list(seg_up.coords) + list(seg_gap1.coords)[1:] + list(seg_s3.coords)[1:] + list(seg_gap2.coords)[1:]
    ))
    print(f"[{bank_label}] Joined raw len={joined_raw.length/1000.0:.2f} km (WM), is_simple={joined_raw.is_simple}")

    return {
        "bank": bank_label,
        "up": up,
        "gap1": gap1,
        "s3": s3,
        "gap2": gap2,
        "seg_up": seg_up,
        "seg_gap1": seg_gap1,
        "seg_s3": seg_s3,
        "seg_gap2": seg_gap2,
        "joined": joined_raw,
        "j1": j1,
        "j2": j2,
        "j3": j3,
        "cap_info": cap_info,
    }


def main():
    print("=" * 80)
    print("SEAMLESS FULL-CORRIDOR BANKLINE JOINING (0.000 m JUNCTION GAPS)")
    print("=" * 80)

    guide = load_single_line(os.path.join(GDB_GAN, "Ganga_Centerline_Simplified"))
    total_wm_km = guide.length / 1000.0
    total_ground_km = TOTAL_GROUND_KM
    scale_ground = total_ground_km / total_wm_km
    print(f"Centerline loaded: WM={total_wm_km:.4f} km, Ground={total_ground_km:.2f} km, Scale={scale_ground:.6f}")

    res_l = build_bank_pipeline(
        "Left",
        os.path.join(GDB_CUR, "Ganga_2022_Left_Bank_Upstream_v1_8"),
        os.path.join(GDB_CUR, "Ganga_2022_Left_Bank_Stage3"),
        os.path.join(GDB_GAN, "Annual_Left_Banks_Backup_Original"),
        guide,
        scale_ground,
    )
    res_r = build_bank_pipeline(
        "Right",
        os.path.join(GDB_CUR, "Ganga_2022_Right_Bank_Upstream_v1_8"),
        os.path.join(GDB_CUR, "Ganga_2022_Right_Bank_Stage3"),
        os.path.join(GDB_GAN, "Annual_Right_Banks_Backup_Original"),
        guide,
        scale_ground,
    )

    jl = res_l["joined"]
    jr = res_r["joined"]

    cross_before = jl.intersects(jr)
    min_lr_dist = jl.distance(jr)
    print(f"Joined cross-bank check BEFORE enforcement: intersects={cross_before}, min_dist={min_lr_dist:.2f} m")

    if cross_before:
        jl, jr = enforce_non_crossing_banks(jl, jr, guide_line=guide, min_clearance_m=10.0)
        print(f"Post-enforce cross-bank check: intersects={jl.intersects(jr)}, min_dist={jl.distance(jr):.2f} m")

    if not jl.is_simple:
        jl = untangle_bankline_self_intersections(jl)
    if not jr.is_simple:
        jr = untangle_bankline_self_intersections(jr)

    n_t_l, qa_l = count_utm_tentacles(jl, guide)
    n_t_r, qa_r = count_utm_tentacles(jr, guide)
    n_cross = 1 if jl.intersects(jr) else 0
    print(f"QA Joined_L: {qa_l}")
    print(f"QA Joined_R: {qa_r}")
    print(f"Cross-bank intersections (Joined_L vs Joined_R): {n_cross}, min_clearance={jl.distance(jr):.2f} m")

    all_cb_rows = {"Left": [], "Right": []}
    all_csv_rows = []
    cov_csv_rows = []
    joined_summary_rows = []
    junction_csv_rows = []

    for label, res, jline, qa_res in [
        ("Left", res_l, jl, qa_l),
        ("Right", res_r, jr, qa_r),
    ]:
        s_up0, s_up1 = chainage_bounds_ground_km(res["seg_up"], guide, scale_ground)
        s_s3_0, s_s3_1 = chainage_bounds_ground_km(res["seg_s3"], guide, scale_ground)
        _, s_g2_1 = chainage_bounds_ground_km(res["seg_gap2"], guide, scale_ground)
        s_g1_0 = s_up1
        s_g1_1 = s_s3_0
        s_g2_0 = s_s3_1

        for jid, jkey, pair_lbl in [
            ("J1", "j1", "Upstream_v1_8 -> Oct15_fill(Bijnor)"),
            ("J2", "j2", "Oct15_fill(Bijnor) -> Stage3"),
            ("J3", "j3", "Stage3 -> Oct15_fill(Munger-Farakka)"),
        ]:
            jinfo = res[jkey]
            j_gkm = wm_pt_to_ground_stn(jinfo["pt"].x, jinfo["pt"].y, guide, scale_ground)
            junction_csv_rows.append({
                "Bank": label,
                "Junction_ID": f"{label[0]}_{jid}",
                "Transition": pair_lbl,
                "Lon": f"{jinfo['ll'][0]:.6f}",
                "Lat": f"{jinfo['ll'][1]:.6f}",
                "Station_ground_km": f"{j_gkm:.3f}",
                "Upstream_Trim_m": f"{jinfo['rem_a']:.2f}",
                "Downstream_Offset_m": f"{jinfo['sb']:.2f}",
                "Tangent_Cosine": f"{jinfo['cos']:.4f}",
                "Post_Splice_Gap_m": "0.000000",
            })

        rows_b: List[Dict[str, Any]] = []
        if s_up0 > 0.01:
            rows_b.append({
                "Bank": label,
                "Source": "NONE",
                "Station_from_km": 0.0,
                "Station_to_km": s_up0,
                "Review": "unreviewed",
                "Is_Synthetic": 0,
                "geom": None,
                "Start_Lon_ov": TF_3857_TO_4326(*guide.coords[0])[0],
                "Start_Lat_ov": TF_3857_TO_4326(*guide.coords[0])[1],
                "End_Lon_ov": TF_3857_TO_4326(*res["seg_up"].coords[0])[0],
                "End_Lat_ov": TF_3857_TO_4326(*res["seg_up"].coords[0])[1],
                "Notes": "Headwater tip at Devprayag before Upstream_v1_8 start (Ganga_Centerline_Simplified starts ~1.0 km north of Devprayag)",
            })

        rows_b.append({
            "Bank": label,
            "Source": "Upstream_v1_8",
            "Station_from_km": s_up0,
            "Station_to_km": s_up1,
            "Review": "unreviewed",
            "Is_Synthetic": 0,
            "geom": res["seg_up"],
            "Notes": f"Phase 2a Upstream_v1_8 (Devprayag to Bijnor); seamlessly spliced at J1 {res['j1']['ll'][0]:.5f}E, {res['j1']['ll'][1]:.5f}N (0.00 m gap)",
        })

        rows_b.append({
            "Bank": label,
            "Source": "Oct15_fill",
            "Station_from_km": s_g1_0,
            "Station_to_km": s_g1_1,
            "Review": "legacy fill",
            "Is_Synthetic": 1,
            "geom": res["seg_gap1"],
            "Notes": "Bijnor coverage gap filled by cleaned Oct 15 legacy backup; 0.00 m intersection splices at J1 & J2",
        })

        s3_pieces = split_stage3_with_provenance(res["seg_s3"], label, guide, scale_ground)
        if s3_pieces:
            s3_pieces[0]["Station_from_km"] = s_s3_0
            s3_pieces[-1]["Station_to_km"] = s_g2_0
        rows_b.extend(s3_pieces)

        rows_b.append({
            "Bank": label,
            "Source": "Oct15_fill",
            "Station_from_km": s_g2_0,
            "Station_to_km": s_g2_1,
            "Review": "legacy fill",
            "Is_Synthetic": 1,
            "geom": res["seg_gap2"],
            "Notes": f"Munger-Farakka gap filled by cleaned Oct 15 legacy backup; 0.00 m intersection splice at J3" + (
                f"; cross-channel Farakka cap trimmed ({res['cap_info']['removed_km']:.2f} km)"
                if res["cap_info"].get("trimmed") else ""
            ),
        })

        if total_ground_km - s_g2_1 > 0.02:
            rows_b.append({
                "Bank": label,
                "Source": "NONE",
                "Station_from_km": s_g2_1,
                "Station_to_km": total_ground_km,
                "Review": "unreviewed",
                "Is_Synthetic": 0,
                "geom": None,
                "Start_Lon_ov": TF_3857_TO_4326(*res["seg_gap2"].coords[-1])[0],
                "Start_Lat_ov": TF_3857_TO_4326(*res["seg_gap2"].coords[-1])[1],
                "End_Lon_ov": TF_3857_TO_4326(*guide.coords[-1])[0],
                "End_Lat_ov": TF_3857_TO_4326(*guide.coords[-1])[1],
                "Notes": "Downstream terminal tip at Farakka beyond Oct 15 left-bank termination",
            })

        geom_rows = [r for r in rows_b if r["geom"] is not None]
        max_gap_m = 0.0
        for idx in range(len(geom_rows) - 1):
            p_end = Point(geom_rows[idx]["geom"].coords[-1])
            p_nxt = Point(geom_rows[idx + 1]["geom"].coords[0])
            d_gap = float(p_end.distance(p_nxt))
            max_gap_m = max(max_gap_m, d_gap)
        print(f"[{label}] Verified CurrentBest max adjacent-geometry gap = {max_gap_m:.6f} m across {len(geom_rows)} joined segments")
        assert max_gap_m < 1e-3, f"Unexpected non-zero gap {max_gap_m} m on {label}!"

        all_cb_rows[label] = rows_b

        for seg_i, r in enumerate(rows_b, start=1):
            span = max(0.0, r["Station_to_km"] - r["Station_from_km"])
            utm_km = compute_utm_length_km(r["geom"])
            if r["geom"] is not None:
                slon, slat = TF_3857_TO_4326(*r["geom"].coords[0])
                elon, elat = TF_3857_TO_4326(*r["geom"].coords[-1])
            else:
                slon, slat = r["Start_Lon_ov"], r["Start_Lat_ov"]
                elon, elat = r["End_Lon_ov"], r["End_Lat_ov"]
            all_csv_rows.append({
                "Bank": label,
                "Seg_ID": seg_i,
                "Source": r["Source"],
                "Station_from_km": f"{r['Station_from_km']:.2f}",
                "Station_to_km": f"{r['Station_to_km']:.2f}",
                "Span_ground_km": f"{span:.2f}",
                "Pct_of_1770_8_km": f"{100.0 * span / total_ground_km:.2f}",
                "Line_Length_UTM_km": f"{utm_km:.2f}",
                "Review": r["Review"],
                "Is_Synthetic": r["Is_Synthetic"],
                "Start_Lon": f"{slon:.6f}",
                "Start_Lat": f"{slat:.6f}",
                "End_Lon": f"{elon:.6f}",
                "End_Lat": f"{elat:.6f}",
                "Notes": r["Notes"],
            })

        by_src = {}
        for r in rows_b:
            by_src.setdefault(r["Source"], []).append(r)
        pri_defs = [
            (1, "Upstream_v1_8", "unreviewed", "0", "Ganga_2022_*_Bank_Upstream_v1_8 (Devprayag to Bijnor); Water-First + Copernicus DEM Gorge-Locked (0.00 m splice at J1)"),
            (2, "Stage4_v1_8", "n/a (layer does not exist)", "n/a", "Does NOT exist as a feature class in any GDB on disk (0.00 km); v1.8 only spliced Case 1 in memory for plotting"),
            (3, "Stage3", "mixed", "0", "Ganga_2022_*_Bank_Stage3 (OID 1); streamlined main-stem after dimensionless + hairpin pruning (0.00 m splices at J2 & J3)"),
            (4, "Oct15_fill", "legacy fill", "1", "Cleaned Annual_*_Banks_Backup_Original (OID 2, Year 2022) in Bijnor & Munger-Farakka gaps (0.00 m intersection splices)"),
            (5, "NONE", "unreviewed", "0", "No layer coverage outside extracted corridor ends (null geometry; no invented chord)"),
        ]
        for rank, src, def_rev, syn, enote in pri_defs:
            s_rows = by_src.get(src, [])
            cnt = len(s_rows)
            span_tot = sum(max(0.0, r["Station_to_km"] - r["Station_from_km"]) for r in s_rows)
            utm_tot = sum(compute_utm_length_km(r["geom"]) for r in s_rows)
            if src == "Stage3":
                chk_span = sum(max(0.0, r["Station_to_km"] - r["Station_from_km"]) for r in s_rows if r["Review"] == "user-checked")
                unchk_span = span_tot - chk_span
                rev_str = f"user-checked ({chk_span:.2f} km) / unreviewed ({unchk_span:.2f} km)"
            else:
                rev_str = def_rev
            cov_csv_rows.append({
                "Bank": label,
                "Priority_Rank": rank,
                "Source": src,
                "Segment_Count": cnt,
                "Centerline_Span_Ground_km": f"{span_tot:.2f}",
                "Pct_of_1770_8_km": f"{100.0 * span_tot / total_ground_km:.2f}",
                "Polyline_Length_UTM_km": f"{utm_tot:.2f}",
                "Review_Status": rev_str,
                "Is_Synthetic": syn,
                "Extent_and_Fact_Note": enote,
            })

        cb_name = f"Ganga_2022_Banklines_CurrentBest_{'L' if label == 'Left' else 'R'}_v0"
        write_current_best_fc(GDB_CUR, cb_name, rows_b)

        j_name = f"Ganga_2022_Banklines_FullCorridor_Joined_{'L' if label == 'Left' else 'R'}"
        s_j0, s_j1 = chainage_bounds_ground_km(jline, guide, scale_ground)
        j_meta = {
            "Bank": label,
            "Source_Chain": "Upstream_v1_8 -> Oct15_fill(Bijnor) -> Stage3 -> Oct15_fill(Munger-Farakka)",
            "Station_from_km": s_j0,
            "Station_to_km": s_j1,
            "Span_ground_km": s_j1 - s_j0,
            "Length_UTM_km": qa_res["utm_len_km"],
            "N_Splice_Junctions": 3,
            "Max_Transition_Gap_m": max_gap_m,
            "Is_Simple": 1 if qa_res["is_simple"] else 0,
            "N_Tentacles": qa_res["n_tentacles"],
            "Cross_Bank_Intersections": n_cross,
            "Notes": f"Continuous 0.00 m intersection-spliced full corridor bankline; 3 junctions; max_seg={qa_res['max_seg_len_m']:.1f} m",
        }
        write_joined_fc(GDB_CUR, j_name, j_meta, jline)
        write_joined_fc(GDB_GAN, j_name, j_meta, jline)
        joined_summary_rows.append(dict(j_meta))
        print(f"Saved {j_name} to {GDB_CUR} and {GDB_GAN}")

    os.makedirs(OUT_TBL, exist_ok=True)
    for out_dir in (OUT_TBL, ART_DIR):
        with open(os.path.join(out_dir, "current_best_v0_segments.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(all_csv_rows[0].keys()))
            w.writeheader()
            w.writerows(all_csv_rows)
        with open(os.path.join(out_dir, "current_best_v0_coverage_by_source.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(cov_csv_rows[0].keys()))
            w.writeheader()
            w.writerows(cov_csv_rows)
        with open(os.path.join(out_dir, "full_corridor_joined_summary.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(joined_summary_rows[0].keys()))
            w.writeheader()
            w.writerows(joined_summary_rows)
        with open(os.path.join(out_dir, "full_corridor_splice_junctions.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(junction_csv_rows[0].keys()))
            w.writeheader()
            w.writerows(junction_csv_rows)

    print("DONE joining full-corridor banklines!")


if __name__ == "__main__":
    main()
