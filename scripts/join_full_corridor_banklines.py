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
GEOD = Geod(ellps="WGS84")
TF_3857_TO_4326 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
TF_3857_TO_UTM44 = Transformer.from_crs("EPSG:3857", "EPSG:32644", always_xy=True).transform
TF_3857_TO_UTM45 = Transformer.from_crs("EPSG:3857", "EPSG:32645", always_xy=True).transform

USER_CHECKED_WINDOWS = {
    "Left": [
        (401.94, 408.72, "user-checked", "User-checked Win 4 (Budaun-Kasganj LB): inner chute cut in Stage3 (remediated)"),
        (1299.98, 1310.60, "user-checked", "User-checked Case 2 (Chapra-Revelganj LB): remediated (Ghaghara off-channel loop severed)"),
    ],
    "Right": [
        (897.58, 909.45, "user-checked", "User-checked Case 1 (Mirzapur-Sirsa RB): remediated (off-channel excursion severed)"),
        (1308.05, 1319.90, "user-checked", "User-checked Case 3 (Danapur-Arrah RB): remediated (Sone intrusion severed)"),
        (1340.18, 1348.67, "user-checked", "User-checked Case 4 (Patna Digha RB): remediated (urban drainage hook severed)"),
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
    if line_3857 is None or line_3857.is_empty:
        return 0.0
    total_m = 0.0
    coords = list(line_3857.coords)
    for i in range(len(coords) - 1):
        lon0, lat0 = TF_3857_TO_4326(coords[i][0], coords[i][1])
        lon1, lat1 = TF_3857_TO_4326(coords[i + 1][0], coords[i + 1][1])
        _, _, d_m = GEOD.inv(lon0, lat0, lon1, lat1)
        total_m += float(d_m)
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
    # (negative longitude step or sustained cross-channel turn), trim at the peak downstream vertex
    # right before the cross-channel return.
    tail_at_end = [k for k, sv in enumerate(s_vals) if (g_len - sv) < 10.0]
    if len(tail_at_end) >= 4:
        # Look for peak easting (downstream in Farakka eastbound reach) before cross-channel wrap
        k_first_end = tail_at_end[0]
        # Walk forward while segment aligns roughly with east/southeast downstream travel
        # or find where backtracking begins (dx < -500 m total back toward guide_end)
        max_lon_k = max(range(max(0, k_first_end - 5), len(lons)), key=lambda k: lons[k])
        # Verify the remainder actually backtracks upstream/across (> 1000 m back west or > 1500 m cross)
        backtrack_lon = lons[max_lon_k] - lons[-1]
        if backtrack_lon > 0.015:  # > ~1.5 km backtracking upstream
            cut_idx = start_idx + max_lon_k
            # Walk back 1-2 steps if that point was already turning steeply north across the barrage
            while cut_idx > start_idx + 2:
                lon_prev, lat_prev = TF_3857_TO_4326(*coords[cut_idx - 1])
                lon_curr, lat_curr = TF_3857_TO_4326(*coords[cut_idx])
                dlon_m = (lon_curr - lon_prev) * 101000.0
                dlat_m = (lat_curr - lat_prev) * 111000.0
                if dlat_m > 400.0 and abs(dlon_m) < 0.3 * dlat_m:
                    cut_idx -= 1
                else:
                    break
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


def chainage_bounds_ground_km(line_3857: LineString, guide_3857: LineString, guide_cum_ground_km: List[float]) -> Tuple[float, float]:
    """Projects endpoints of line onto guide_3857 and interpolates cumulative WGS84 ground km."""
    s0 = float(guide_3857.project(Point(line_3857.coords[0])))
    s1 = float(guide_3857.project(Point(line_3857.coords[-1])))
    if s0 > s1:
        s0, s1 = s1, s0

    def s_to_gkm(s_m: float) -> float:
        # Compute fraction along guide in 3857 and convert using exact geodetic cumulative vertices
        g_coords = list(guide_3857.coords)
        g_cum_wm = [0.0]
        for i in range(1, len(g_coords)):
            g_cum_wm.append(
                g_cum_wm[-1] + math.hypot(g_coords[i][0] - g_coords[i - 1][0], g_coords[i][1] - g_coords[i - 1][1])
            )
        if s_m <= 0.0:
            return 0.0
        if s_m >= g_cum_wm[-1]:
            return guide_cum_ground_km[-1]
        for i in range(1, len(g_cum_wm)):
            if g_cum_wm[i] >= s_m:
                denom = max(1e-9, g_cum_wm[i] - g_cum_wm[i - 1])
                f = (s_m - g_cum_wm[i - 1]) / denom
                return guide_cum_ground_km[i - 1] + f * (guide_cum_ground_km[i] - guide_cum_ground_km[i - 1])
        return guide_cum_ground_km[-1]

    return s_to_gkm(s0), s_to_gkm(s1)


def compute_guide_cum_ground_km(guide_3857: LineString) -> List[float]:
    coords = list(guide_3857.coords)
    cum = [0.0]
    for i in range(1, len(coords)):
        lon0, lat0 = TF_3857_TO_4326(*coords[i - 1])
        lon1, lat1 = TF_3857_TO_4326(*coords[i])
        _, _, dm = GEOD.inv(lon0, lat0, lon1, lat1)
        cum.append(cum[-1] + float(dm) / 1000.0)
    return cum


def ground_km_to_guide_s_m(gkm: float, guide_3857: LineString, guide_cum_ground_km: List[float]) -> float:
    g_coords = list(guide_3857.coords)
    g_cum_wm = [0.0]
    for i in range(1, len(g_coords)):
        g_cum_wm.append(
            g_cum_wm[-1] + math.hypot(g_coords[i][0] - g_coords[i - 1][0], g_coords[i][1] - g_coords[i - 1][1])
        )
    if gkm <= 0.0:
        return 0.0
    if gkm >= guide_cum_ground_km[-1]:
        return g_cum_wm[-1]
    for i in range(1, len(guide_cum_ground_km)):
        if guide_cum_ground_km[i] >= gkm:
            denom = max(1e-9, guide_cum_ground_km[i] - guide_cum_ground_km[i - 1])
            f = (gkm - guide_cum_ground_km[i - 1]) / denom
            return g_cum_wm[i - 1] + f * (g_cum_wm[i] - g_cum_wm[i - 1])
    return g_cum_wm[-1]


def split_stage3_with_provenance(
    s3_spliced: LineString,
    bank_label: str,
    guide_3857: LineString,
    guide_cum_ground_km: List[float],
) -> List[Dict[str, Any]]:
    """Splits seamless Stage3 segment at exact ground-km user-checked windows with 0.000 m gaps."""
    s_start_km, s_end_km = chainage_bounds_ground_km(s3_spliced, guide_3857, guide_cum_ground_km)
    cum = [0.0]
    coords = list(s3_spliced.coords)
    for i in range(1, len(coords)):
        cum.append(cum[-1] + math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1]))

    # Find exact local chainage along s3_spliced corresponding to each ground km cut point
    def find_local_s_for_gkm(target_gkm: float) -> float:
        target_guide_s = ground_km_to_guide_s_m(target_gkm, guide_3857, guide_cum_ground_km)
        best_idx = 0
        best_err = float("inf")
        for idx, c in enumerate(coords):
            gs = float(guide_3857.project(Point(c)))
            err = abs(gs - target_guide_s)
            if err < best_err:
                best_err = err
                best_idx = idx
        return cum[best_idx]

    breaks = [(0.0, s_start_km)]
    win_defs = USER_CHECKED_WINDOWS[bank_label]
    for w0, w1, rev, note in win_defs:
        s_a = find_local_s_for_gkm(w0)
        s_b = find_local_s_for_gkm(w1)
        breaks.append((s_a, w0))
        breaks.append((s_b, w1))
    breaks.append((s3_spliced.length, s_end_km))

    rows = []
    # Pair consecutive break intervals
    win_map = {(round(w0, 2), round(w1, 2)): (rev, note) for w0, w1, rev, note in win_defs}
    for k in range(len(breaks) - 1):
        sa, gkm0 = breaks[k]
        sb, gkm1 = breaks[k + 1]
        if sb - sa < 1.0:
            continue
        sub = substring(s3_spliced, sa, sb)
        key = (round(gkm0, 2), round(gkm1, 2))
        if key in win_map:
            rev, note = win_map[key]
        else:
            rev = "unreviewed"
            note = "Stage3 active-belt boundary (seamlessly spliced; unreviewed outside inspected windows)"
        rows.append({
            "Bank": bank_label,
            "Source": "Stage3",
            "Station_from_km": gkm0,
            "Station_to_km": gkm1,
            "Review": rev,
            "Is_Synthetic": 0,
            "geom": sub,
            "Notes": note,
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
    guide_cum_km: List[float],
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

    # Pick exact intersection splices
    j1 = pick_best_splice(up, gap1, prefer="end_of_a", min_cos=0.50, max_rem_a_m=2000.0)
    j2 = pick_best_splice(gap1, s3, prefer="start_of_b", min_cos=0.50)
    j3 = pick_best_splice(s3, gap2, prefer="end_of_a", min_cos=0.50, max_rem_a_m=5000.0)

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
    guide_cum_km = compute_guide_cum_ground_km(guide)
    total_ground_km = guide_cum_km[-1]
    print(f"Guide ground length (Ganga_Centerline_Simplified): {total_ground_km:.3f} km")

    res_l = build_bank_pipeline(
        "Left",
        os.path.join(GDB_CUR, "Ganga_2022_Left_Bank_Upstream_v1_8"),
        os.path.join(GDB_CUR, "Ganga_2022_Left_Bank_Stage3"),
        os.path.join(GDB_GAN, "Annual_Left_Banks_Backup_Original"),
        guide,
        guide_cum_km,
    )
    res_r = build_bank_pipeline(
        "Right",
        os.path.join(GDB_CUR, "Ganga_2022_Right_Bank_Upstream_v1_8"),
        os.path.join(GDB_CUR, "Ganga_2022_Right_Bank_Stage3"),
        os.path.join(GDB_GAN, "Annual_Right_Banks_Backup_Original"),
        guide,
        guide_cum_km,
    )

    jl = res_l["joined"]
    jr = res_r["joined"]

    # Check if any cross-bank crossing or tentacle exists before doing any full-line rewrite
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

    # Verify QA metrics on continuous joined lines
    n_t_l, qa_l = count_utm_tentacles(jl, guide)
    n_t_r, qa_r = count_utm_tentacles(jr, guide)
    n_cross = 1 if jl.intersects(jr) else 0
    print(f"QA Joined_L: {qa_l}")
    print(f"QA Joined_R: {qa_r}")
    print(f"Cross-bank intersections (Joined_L vs Joined_R): {n_cross}, min_clearance={jl.distance(jr):.2f} m")

    # Build CurrentBest_L_v0 and CurrentBest_R_v0 rows with exact 0.000 m gaps between extracted pieces
    all_cb_rows = {"Left": [], "Right": []}
    all_csv_rows = []
    cov_csv_rows = []
    joined_summary_rows = []

    for label, res, jline, qa_res in [
        ("Left", res_l, jl, qa_l),
        ("Right", res_r, jr, qa_r),
    ]:
        # Re-check station bounds of each seamlessly spliced sub-segment
        s_up0, s_up1 = chainage_bounds_ground_km(res["seg_up"], guide, guide_cum_km)
        s_g1_0, s_g1_1 = chainage_bounds_ground_km(res["seg_gap1"], guide, guide_cum_km)
        # Note: s_g1_0 == s_up1 numerically if evaluated directly, enforce exact equality to shared vertex ground km
        s_g1_0 = s_up1
        s_s3_0, s_s3_1 = chainage_bounds_ground_km(res["seg_s3"], guide, guide_cum_km)
        s_g1_1 = s_s3_0
        s_g2_0, s_g2_1 = chainage_bounds_ground_km(res["seg_gap2"], guide, guide_cum_km)
        s_s3_1 = s_g2_0

        # Force Stage3 end match and construct rows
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
                "Notes": "Headwater tip at Devprayag north of confluence before Upstream_v1_8 start (Ganga_Centerline_Simplified starts ~1.0 km north of Devprayag)",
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
            "Station_from_km": s_up1,
            "Station_to_km": s_s3_0,
            "Review": "legacy fill",
            "Is_Synthetic": 1,
            "geom": res["seg_gap1"],
            "Notes": f"Bijnor coverage gap filled by cleaned Oct 15 legacy backup; 0.00 m intersection splices at J1 & J2",
        })

        # Split seg_s3 preserving Stage3 user-checked windows
        s3_pieces = split_stage3_with_provenance(res["seg_s3"], label, guide, guide_cum_km)
        # Ensure exact boundary continuity with J2 & J3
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

        # Verify zero physical transition gaps across all adjacent geometry rows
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

        # Export segments CSV records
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

        # Export coverage summary rows (including Stage4_v1_8 priority 2 explicit 0 km record)
        by_src = {}
        for r in rows_b:
            src = r["Source"]
            by_src.setdefault(src, []).append(r)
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

        # Write CurrentBest & Joined layers to GDBs
        cb_name = f"Ganga_2022_Banklines_CurrentBest_{'L' if label == 'Left' else 'R'}_v0"
        write_current_best_fc(GDB_CUR, cb_name, rows_b)

        j_name = f"Ganga_2022_Banklines_FullCorridor_Joined_{'L' if label == 'Left' else 'R'}"
        s_j0, s_j1 = chainage_bounds_ground_km(jline, guide, guide_cum_km)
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
        joined_summary_rows.append({
            k: v for k, v in j_meta.items()
        })
        print(f"Saved {j_name} to {GDB_CUR} and {GDB_GAN}")

    # Save CSVs to outputs/tables and artifact dir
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

    print("DONE joining full-corridor banklines!")


if __name__ == "__main__":
    main()
