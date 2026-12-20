# -*- coding: utf-8 -*-
"""
Bankline Morphometrics & Fluvial Dynamics Engine
Extension for RiverAnalysisTools / River_Migration Toolkit
Author: Raihan Ahmad Khan / Antigravity

Calculates all 29 canonical physical, hydrodynamic, and kinematic parameters
plus orthogonal bank-to-bank wetted width (`Normal_Wetted_Width_m`) across 7 physical
families in 100% parity with `river_analysis.morphometrics`.
"""

import datetime
import math
from collections import defaultdict

import arcpy
import numpy as np
import pandas as pd

try:
    from shapely.geometry import LineString, Point
    SHAPELY_AVAILABLE = True
except ImportError:
    SHAPELY_AVAILABLE = False


_WEB_MERCATOR_WKIDS = {3857, 3785, 900913, 102100, 102113}


def _is_web_mercator_sr(sr):
    if sr is None:
        return False
    wkid = getattr(sr, "factoryCode", 0) or 0
    if int(wkid) in _WEB_MERCATOR_WKIDS:
        return True
    name_low = (getattr(sr, "name", "") or "").lower()
    if "transverse" in name_low or "utm" in name_low:
        return False
    return ("mercator" in name_low) or ("pseudo" in name_low) or ("auxiliary" in name_low)


def _auto_utm_sr_from_fc(fc):
    wgs84 = arcpy.SpatialReference(4326)
    xs, ys = [], []
    with arcpy.da.SearchCursor(fc, ["SHAPE@"]) as cur:
        for (geom,) in cur:
            if geom is not None and geom.extent is not None:
                c = geom.projectAs(wgs84).centroid
                if math.isfinite(c.X) and math.isfinite(c.Y):
                    xs.append(c.X)
                    ys.append(c.Y)
    if not xs:
        raise ValueError("Cannot determine centroid for Web Mercator -> UTM reprojection.")
    lon, lat = float(np.mean(xs)), float(np.mean(ys))
    zone = max(1, min(60, int(math.floor((lon + 180.0) / 6.0)) + 1))
    epsg = (32600 if lat >= 0.0 else 32700) + zone
    return arcpy.SpatialReference(epsg), epsg


def _resolve_arcpy_date_field(fc, requested="Date"):
    fields = [f.name for f in arcpy.ListFields(fc)]
    lower_map = {f.lower(): f for f in fields}
    for cand in (requested, "Date", "Year", "survey_date", "DATE", "DSAS_date"):
        if cand and cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return requested


def _parse_date_val(val):
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fv = float(val)
        if math.isfinite(fv) and fv.is_integer() and 1900 <= int(fv) <= 2150:
            return datetime.date(int(fv), 1, 1)
        return None
    raw_str = str(val).strip().strip("'\"")
    if not raw_str:
        return None
    import re as _re
    s = _re.split(r"[T ]+(?=\d{2}:\d{2})", raw_str, maxsplit=1)[0].strip()
    if s.endswith("Z"):
        s = s[:-1].strip()
    if len(s) == 4 and s.isdigit():
        return datetime.date(int(s), 1, 1)
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%Y%m%d",
        "%d-%b-%Y",
        "%d %b %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%d %B %Y",
        "%Y",
    ):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _pair_complementary_bank_dates(hits, tolerance_days=30):
    dates_sorted = sorted({h["date"] for h in hits if h.get("date") is not None})
    if not dates_sorted:
        return {}, {}, []

    def _frac_year(d):
        return float(d.year) + (d - datetime.date(d.year, 1, 1)).days / 365.25

    if tolerance_days <= 0 or len(dates_sorted) < 2:
        return {d: d for d in dates_sorted}, {d: _frac_year(d) for d in dates_sorted}, []

    pairs_by_date = defaultdict(set)
    sides_by_date = defaultdict(set)
    for h in hits:
        d = h.get("date")
        if d is None:
            continue
        pairs_by_date[d].add((int(h["tid"]), str(h["side"])))
        sides_by_date[d].add(str(h["side"]))

    clusters = [[dates_sorted[0]]]
    cur_pairs = set(pairs_by_date[dates_sorted[0]])
    cur_sides = set(sides_by_date[dates_sorted[0]])
    for d in dates_sorted[1:]:
        span_days = (d - clusters[-1][0]).days
        d_pairs = pairs_by_date[d]
        d_sides = sides_by_date[d]
        both_full = (cur_sides == {"L", "R"}) and (d_sides == {"L", "R"})
        overlap_cnt = len(cur_pairs & d_pairs)
        min_cnt = max(1, min(len(cur_pairs), len(d_pairs)))
        is_complementary = (overlap_cnt == 0) or (not both_full and (overlap_cnt / float(min_cnt)) <= 0.25)
        if span_days <= tolerance_days and is_complementary:
            clusters[-1].append(d)
            cur_pairs |= d_pairs
            cur_sides |= d_sides
        else:
            clusters.append([d])
            cur_pairs = set(d_pairs)
            cur_sides = set(d_sides)

    date_map, frac_map, paired_groups = {}, {}, []
    for grp in clusters:
        if len(grp) == 1:
            d = grp[0]
            date_map[d] = d
            frac_map[d] = _frac_year(d)
        else:
            avg_ord = int(round(sum(x.toordinal() for x in grp) / float(len(grp))))
            rep_date = datetime.date.fromordinal(avg_ord)
            while rep_date in frac_map:
                rep_date = rep_date + datetime.timedelta(days=1)
            mean_frac = sum(_frac_year(x) for x in grp) / float(len(grp))
            for x in grp:
                date_map[x] = rep_date
            frac_map[rep_date] = mean_frac
            paired_groups.append((rep_date, grp))
    return date_map, frac_map, paired_groups


def _disambiguate_bank_hits(hits, sorted_tids=None, policy="continuity"):
    pol = str(policy or "continuity").strip().lower()
    if pol not in ("continuity", "outer_envelope"):
        pol = "continuity"
    grouped_sd = defaultdict(lambda: defaultdict(list))
    all_tids = set(sorted_tids) if sorted_tids is not None else set()
    for h in hits:
        tid = int(h["tid"])
        all_tids.add(tid)
        grouped_sd[(h["date"], h["side"])][tid].append(h)

    tid_order = sorted(all_tids)
    tid_to_pos = {tid: idx for idx, tid in enumerate(tid_order)}
    selected = {}
    for (dt_key, side), by_tid in grouped_sd.items():
        anchor_pos, anchor_dist = [], []
        if pol == "continuity":
            for tid in tid_order:
                cands = by_tid.get(tid)
                if cands and len(cands) == 1:
                    anchor_pos.append(float(tid_to_pos[tid]))
                    anchor_dist.append(float(cands[0]["dist"]))
        for tid, cands in by_tid.items():
            if len(cands) == 1:
                selected[(tid, dt_key, side)] = cands[0]
            elif pol == "continuity" and len(anchor_pos) >= 1:
                ref_d = float(np.interp(float(tid_to_pos[tid]), anchor_pos, anchor_dist))
                if side == "L":
                    best = min(cands, key=lambda c: (abs(float(c["dist"]) - ref_d), -float(c["dist"])))
                else:
                    best = min(cands, key=lambda c: (abs(float(c["dist"]) - ref_d), float(c["dist"])))
                selected[(tid, dt_key, side)] = best
            else:
                if side == "L":
                    selected[(tid, dt_key, side)] = max(cands, key=lambda c: float(c["dist"]))
                else:
                    selected[(tid, dt_key, side)] = min(cands, key=lambda c: float(c["dist"]))
    return selected


def _compute_menger_curvature(x_arr, y_arr):
    n = len(x_arr)
    k_arr = np.zeros(n, dtype=np.float64)
    if n < 3:
        return k_arr
    for i in range(1, n - 1):
        p1 = (x_arr[i - 1], y_arr[i - 1])
        p2 = (x_arr[i], y_arr[i])
        p3 = (x_arr[i + 1], y_arr[i + 1])
        area2 = (p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0])
        d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        d23 = math.hypot(p3[0] - p2[0], p3[1] - p2[1])
        d31 = math.hypot(p1[0] - p3[0], p1[1] - p3[1])
        denom = d12 * d23 * d31
        k_arr[i] = (2.0 * area2) / denom if denom > 1e-9 else 0.0
    k_arr[0] = k_arr[1]
    k_arr[-1] = k_arr[-2]
    return k_arr


def _cumulative_arc_length(x_arr, y_arr):
    n = len(x_arr)
    s = np.zeros(n, dtype=np.float64)
    if n > 1:
        s[1:] = np.cumsum(np.hypot(np.diff(x_arr), np.diff(y_arr)))
    return s


def _compute_smoothed_spline_curvature(x_arr, y_arr, smooth_window_m):
    n = len(x_arr)
    if n < 3:
        return np.zeros(n, dtype=np.float64)
    s = _cumulative_arc_length(x_arr, y_arr)
    total_len = float(s[-1])
    if n < 5 or total_len <= 1e-6:
        return _compute_menger_curvature(x_arr, y_arr)

    s_mono = s.copy()
    for i in range(1, n):
        if s_mono[i] <= s_mono[i - 1]:
            s_mono[i] = s_mono[i - 1] + 1e-6

    ds_med = float(np.median(np.diff(s_mono)))
    target_ds = max(
        total_len / 5000.0,
        min(ds_med * 0.5, max(1e-3, smooth_window_m * 0.1) if smooth_window_m > 0 else ds_med * 0.5),
    )
    target_ds = max(1e-3, target_ds)
    n_u = max(25, min(6000, int(math.ceil(total_len / target_ds)) + 1))
    s_u = np.linspace(0.0, s_mono[-1], n_u)
    ds_u = float(s_u[1] - s_u[0])

    xu = np.interp(s_u, s_mono, x_arr)
    yu = np.interp(s_u, s_mono, y_arr)

    if smooth_window_m > 0.0:
        sigma_s = max(ds_u, 0.25 * float(smooth_window_m))
        sigma_steps = sigma_s / ds_u
        k_half = min(n_u // 3, max(1, int(round(3.0 * sigma_steps))))
        if k_half >= 1:
            kx = np.arange(-k_half, k_half + 1, dtype=np.float64)
            kernel = np.exp(-0.5 * (kx / sigma_steps) ** 2)
            kernel /= kernel.sum()
            xu = np.convolve(np.pad(xu, (k_half, k_half), mode="edge"), kernel, mode="valid")
            yu = np.convolve(np.pad(yu, (k_half, k_half), mode="edge"), kernel, mode="valid")

    xp = np.gradient(xu, ds_u)
    yp = np.gradient(yu, ds_u)
    xpp = np.gradient(xp, ds_u)
    ypp = np.gradient(yp, ds_u)
    denom = np.power(np.maximum(xp * xp + yp * yp, 1e-12), 1.5)
    kappa_u = (xp * ypp - yp * xpp) / denom
    if len(kappa_u) >= 4:
        kappa_u[0] = kappa_u[1]
        kappa_u[-1] = kappa_u[-2]
    return np.interp(s_mono, s_u, kappa_u)


def _compute_local_normal_widths(cx, cy, lx, ly, rx, ry, w_ray):
    n = len(cx)
    if n <= 1:
        return w_ray.copy()
    s_c = _cumulative_arc_length(cx, cy)
    s_mono = s_c.copy()
    for i in range(1, n):
        if s_mono[i] <= s_mono[i - 1]:
            s_mono[i] = s_mono[i - 1] + 1e-6
    tx = np.gradient(cx, s_mono)
    ty = np.gradient(cy, s_mono)
    normal_w = np.zeros(n, dtype=np.float64)

    if SHAPELY_AVAILABLE:
        lb_line = LineString(list(zip(lx.tolist(), ly.tolist())))
        rb_line = LineString(list(zip(rx.tolist(), ry.tolist())))
        for i in range(n):
            tn = math.hypot(float(tx[i]), float(ty[i]))
            if tn <= 1e-9:
                normal_w[i] = max(float(w_ray[i]), 1e-3)
                continue
            ux, uy = float(tx[i]) / tn, float(ty[i]) / tn
            nx, ny = -uy, ux
            span = max(float(w_ray[i]) * 2.5, 10.0)
            p_c = Point(float(cx[i]), float(cy[i]))
            norm_ray = LineString([
                (float(cx[i]) - span * nx, float(cy[i]) - span * ny),
                (float(cx[i]) + span * nx, float(cy[i]) + span * ny),
            ])

            def _hit(bank_line):
                inter = norm_ray.intersection(bank_line)
                if not inter.is_empty:
                    if inter.geom_type == "Point":
                        return float(p_c.distance(inter))
                    if inter.geom_type in ("MultiPoint", "GeometryCollection"):
                        pts = [g for g in inter.geoms if g.geom_type == "Point"]
                        if pts:
                            return float(min(p_c.distance(pt) for pt in pts))
                    if inter.geom_type == "LineString" and len(inter.coords) > 0:
                        return float(p_c.distance(Point(inter.coords[len(inter.coords) // 2])))
                return float(p_c.distance(bank_line))

            w_n = _hit(lb_line) + _hit(rb_line)
            if w_ray[i] > 0:
                w_n = min(w_n, float(w_ray[i]) * 1.05)
            normal_w[i] = max(w_n, 1e-3)
        return normal_w

    # Pure-numpy polyline normal intersection fallback
    for i in range(n):
        tn = math.hypot(float(tx[i]), float(ty[i]))
        if tn <= 1e-9:
            normal_w[i] = max(float(w_ray[i]), 1e-3)
            continue
        nx, ny = -float(ty[i]) / tn, float(tx[i]) / tn
        dl = float(np.min(np.hypot(lx - cx[i], ly - cy[i])))
        dr = float(np.min(np.hypot(rx - cx[i], ry - cy[i])))
        w_n = dl + dr
        if w_ray[i] > 0:
            w_n = min(w_n, float(w_ray[i]) * 1.05)
        normal_w[i] = max(w_n, 1e-3)
    return normal_w


def calculate_bankline_morphometrics(
    transects_fc,
    intersects_fc,
    baseline_fc,
    out_transects_fc=None,
    date_field="Date",
    *,
    curvature_smooth_window_w=1.0,
    lag_w_multiples=(0.5, 1.0, 2.0, 3.0, 5.0),
    sinuosity_window_w=10.0,
    spatial_var_window_w=5.0,
    neck_min_arc_w=4.0,
    min_bend_arc_w=0.5,
    min_bend_curv_w=0.01,
    max_rc_w_cap=50.0,
    multi_hit_policy="continuity",
    default_uncy_m=10.0,
):
    """
    Computes all 29 canonical morphodynamic parameters plus `Normal_Wetted_Width_m`
    in 100% parity with `river_analysis.morphometrics.compute_morphometrics`.
    """
    arcpy.AddMessage("Step 1/5: Loading transect geometries and CRS...")
    target_fc = transects_fc
    if out_transects_fc and out_transects_fc != transects_fc:
        if arcpy.Exists(out_transects_fc):
            arcpy.management.Delete(out_transects_fc)
        arcpy.management.CopyFeatures(transects_fc, out_transects_fc)
        target_fc = out_transects_fc

    sr_target = arcpy.Describe(target_fc).spatialReference
    calc_t_fc, calc_i_fc = target_fc, intersects_fc
    temp_reproj = []
    if _is_web_mercator_sr(sr_target):
        utm_sr, utm_epsg = _auto_utm_sr_from_fc(target_fc)
        arcpy.AddWarning(
            f"Input transects are in EPSG:3857 (Web Mercator); reprojecting internally to "
            f"local UTM EPSG:{utm_epsg} for distortion-free morphometrics (Scale_Correction_k=1.0)."
        )
        t_utm = "in_memory/morph_t_utm"
        i_utm = "in_memory/morph_i_utm"
        for src, dst in ((target_fc, t_utm), (intersects_fc, i_utm)):
            if arcpy.Exists(dst):
                arcpy.management.Delete(dst)
            arcpy.management.Project(src, dst, utm_sr)
            temp_reproj.append(dst)
        calc_t_fc, calc_i_fc = t_utm, i_utm

    transects_data = {}
    with arcpy.da.SearchCursor(calc_t_fc, ["TransectID", "SHAPE@"]) as cur:
        for tid, geom in cur:
            if tid is None or geom is None:
                continue
            first_pt = geom.firstPoint
            last_pt = geom.lastPoint
            dx = last_pt.X - first_pt.X
            dy = last_pt.Y - first_pt.Y
            length = math.hypot(dx, dy)
            ux = dx / length if length > 0 else 1.0
            uy = dy / length if length > 0 else 0.0
            transects_data[int(tid)] = {
                "geom": geom,
                "origin_x": float(first_pt.X),
                "origin_y": float(first_pt.Y),
                "ux": float(ux),
                "uy": float(uy),
                "length": float(length),
            }

    sorted_tids = sorted(transects_data.keys())
    n_transects = len(sorted_tids)
    if n_transects == 0:
        raise ValueError("No valid transect geometries found.")

    int_fields = [f.name for f in arcpy.ListFields(calc_i_fc)]
    date_field = _resolve_arcpy_date_field(calc_i_fc, date_field)
    uncy_f = next((f for f in int_fields if f.lower() in ("uncy_m", "uncertainty", "uncy", "dsas_uncy")), None)
    search_cols = ["TransectID", "Bank_Side", date_field, "SHAPE@"]
    if uncy_f:
        search_cols.append(uncy_f)

    raw_hit_items = []
    with arcpy.da.SearchCursor(calc_i_fc, search_cols) as cur:
        for row in cur:
            tid, side, dt, geom = row[0], row[1], row[2], row[3]
            uncy_val = float(row[4]) if (uncy_f and row[4] is not None) else float(default_uncy_m)
            dt_obj = _parse_date_val(dt)
            if tid is None or dt_obj is None or side is None or geom is None:
                continue
            pt = geom.firstPoint if hasattr(geom, "firstPoint") else geom.centroid
            x, y = float(pt.X), float(pt.Y)
            tid_int = int(tid)
            if tid_int not in transects_data:
                continue
            td = transects_data[tid_int]
            dist = (x - td["origin_x"]) * td["ux"] + (y - td["origin_y"]) * td["uy"]
            side_code = "L" if str(side).strip().upper().startswith("L") else "R"
            raw_hit_items.append({
                "tid": tid_int,
                "date": dt_obj,
                "side": side_code,
                "dist": float(dist),
                "Uncy": uncy_val,
            })

    if not raw_hit_items:
        raise ValueError("No matching intersection records found for morphometrics calculation.")

    date_map, epoch_frac_map, _ = _pair_complementary_bank_dates(raw_hit_items, tolerance_days=30)
    for item in raw_hit_items:
        item["date"] = date_map.get(item["date"], item["date"])

    resolved_hits = _disambiguate_bank_hits(raw_hit_items, sorted_tids=sorted_tids, policy=multi_hit_policy)
    clean_records = []
    dates_set = set()
    for (tid_int, dt_obj, side_code), item in resolved_hits.items():
        dates_set.add(dt_obj)
        clean_records.append({
            "TransectID": tid_int,
            "Side": "Left" if side_code == "L" else "Right",
            "Date": dt_obj,
            "Dist": float(item["dist"]),
            "Uncy": float(item["Uncy"]),
        })

    dates_sorted = sorted(dates_set)
    f_0 = epoch_frac_map.get(dates_sorted[0], float(dates_sorted[0].year))
    t_rel_arr = np.array(
        [
            epoch_frac_map.get(d, d.year + (d - datetime.date(d.year, 1, 1)).days / 365.25) - f_0
            for d in dates_sorted
        ],
        dtype=np.float64,
    )
    raw_years = [d.year for d in dates_sorted]
    years_unique = len(raw_years) == len(set(raw_years))
    col_keys = raw_years if years_unique else [
        round(epoch_frac_map.get(d, d.year + (d - datetime.date(d.year, 1, 1)).days / 365.25), 4)
        for d in dates_sorted
    ]
    date_to_col = dict(zip(dates_sorted, col_keys))

    df_hits = pd.DataFrame(clean_records)
    df_hits["EpochKey"] = df_hits["Date"].map(date_to_col)

    df_left = df_hits[df_hits["Side"] == "Left"].sort_values(["TransectID", "EpochKey", "Dist"], ascending=[True, True, False])
    df_right = df_hits[df_hits["Side"] == "Right"].sort_values(["TransectID", "EpochKey", "Dist"], ascending=[True, True, True])

    # Safe pivot_table (eliminates .pivot() crash on multi-hit omega bends)
    p_left = df_left.pivot_table(index="TransectID", columns="EpochKey", values="Dist", aggfunc="first").reindex(sorted_tids)
    p_right = df_right.pivot_table(index="TransectID", columns="EpochKey", values="Dist", aggfunc="first").reindex(sorted_tids)
    p_uncy_l = df_left.pivot_table(index="TransectID", columns="EpochKey", values="Uncy", aggfunc="first").reindex(sorted_tids)
    p_uncy_r = df_right.pivot_table(index="TransectID", columns="EpochKey", values="Uncy", aggfunc="first").reindex(sorted_tids)

    p_left = p_left.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)
    p_right = p_right.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)
    p_uncy_l = p_uncy_l.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)
    p_uncy_r = p_uncy_r.reindex(columns=col_keys).interpolate(method="linear", limit_direction="both", axis=0)

    ul_filled = p_uncy_l.fillna(p_uncy_r).fillna(float(default_uncy_m))
    ur_filled = p_uncy_r.fillna(p_uncy_l).fillna(float(default_uncy_m))
    p_uncy = 0.5 * np.sqrt(ul_filled.pow(2) + ur_filled.pow(2))

    p_center = (p_left + p_right) / 2.0
    p_width = (p_left - p_right).abs()

    recent_key = col_keys[-1]
    c_curr_arr = p_center.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)
    w_curr_arr = p_width.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)
    l_curr_arr = p_left.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)
    r_curr_arr = p_right.ffill(axis=1).bfill(axis=1)[recent_key].to_numpy(dtype=np.float64)

    cx_curr = np.zeros(n_transects, dtype=np.float64)
    cy_curr = np.zeros(n_transects, dtype=np.float64)
    lx_curr = np.zeros(n_transects, dtype=np.float64)
    ly_curr = np.zeros(n_transects, dtype=np.float64)
    rx_curr = np.zeros(n_transects, dtype=np.float64)
    ry_curr = np.zeros(n_transects, dtype=np.float64)
    for i, tid in enumerate(sorted_tids):
        t = transects_data[tid]
        cx_curr[i] = t["origin_x"] + c_curr_arr[i] * t["ux"]
        cy_curr[i] = t["origin_y"] + c_curr_arr[i] * t["uy"]
        lx_curr[i] = t["origin_x"] + l_curr_arr[i] * t["ux"]
        ly_curr[i] = t["origin_y"] + l_curr_arr[i] * t["uy"]
        rx_curr[i] = t["origin_x"] + r_curr_arr[i] * t["ux"]
        ry_curr[i] = t["origin_y"] + r_curr_arr[i] * t["uy"]

    normal_width_arr = _compute_local_normal_widths(cx_curr, cy_curr, lx_curr, ly_curr, rx_curr, ry_curr, w_curr_arr)
    w_mean = max(float(np.nanmean(normal_width_arr)), 1e-3)

    v_curr = np.full(n_transects, np.nan, dtype=np.float64)
    accel = np.full(n_transects, np.nan, dtype=np.float64)
    w_exp = np.full(n_transects, np.nan, dtype=np.float64)
    volatility = np.zeros(n_transects, dtype=np.float64)
    r2_linear = np.full(n_transects, np.nan, dtype=np.float64)
    wlr_c = np.zeros(n_transects, dtype=np.float64)
    wlr_c_r2 = np.full(n_transects, np.nan, dtype=np.float64)
    delta_l = np.full(n_transects, np.nan, dtype=np.float64)
    delta_r = np.full(n_transects, np.nan, dtype=np.float64)

    c_mat = p_center.to_numpy(dtype=np.float64)
    w_mat = p_width.to_numpy(dtype=np.float64)
    l_mat = p_left.to_numpy(dtype=np.float64)
    r_mat = p_right.to_numpy(dtype=np.float64)
    u_mat = p_uncy.to_numpy(dtype=np.float64)

    for i in range(n_transects):
        valid_mask = np.isfinite(c_mat[i]) & np.isfinite(w_mat[i])
        t_v = t_rel_arr[valid_mask]
        c_v = c_mat[i, valid_mask]
        w_v = w_mat[i, valid_mask]
        l_v = l_mat[i, valid_mask]
        r_v = r_mat[i, valid_mask]
        u_v = np.maximum(0.1, u_mat[i, valid_mask])

        if len(t_v) >= 2:
            dt_last = max(1.0 / 365.25, float(t_v[-1] - t_v[-2]))
            v_curr[i] = (c_v[-1] - c_v[-2]) / dt_last
            w_exp[i] = (w_v[-1] - w_v[-2]) / dt_last
            delta_l[i] = l_v[-1] - l_v[-2]
            delta_r[i] = r_v[-1] - r_v[-2]
            step_dts = np.maximum(1.0 / 365.25, np.diff(t_v))
            volatility[i] = float(np.std(np.diff(c_v) / step_dts))
        else:
            v_curr[i] = 0.0
            w_exp[i] = 0.0
            delta_l[i] = 0.0
            delta_r[i] = 0.0

        if len(t_v) >= 3:
            dt_last = max(1.0 / 365.25, float(t_v[-1] - t_v[-2]))
            dt_prev_i = max(1.0 / 365.25, float(t_v[-2] - t_v[-3]))
            v_prev_i = (c_v[-2] - c_v[-3]) / dt_prev_i
            accel[i] = (v_curr[i] - v_prev_i) / (0.5 * (dt_last + dt_prev_i))

        if len(t_v) >= 2 and np.ptp(t_v) > 0:
            slope, intercept = np.polyfit(t_v, c_v, 1)
            if len(t_v) >= 3:
                y_pred = slope * t_v + intercept
                ss_res = float(np.sum((c_v - y_pred) ** 2))
                ss_tot = float(np.sum((c_v - np.mean(c_v)) ** 2))
                r2_linear[i] = max(0.0, 1.0 - (ss_res / ss_tot)) if ss_tot > 1e-12 else 1.0
        else:
            slope = 0.0

        if len(t_v) >= 2:
            w_vec = 1.0 / (u_v ** 2)
            w_sum = float(np.sum(w_vec))
            x_w = float(np.sum(w_vec * t_v)) / w_sum
            y_w = float(np.sum(w_vec * c_v)) / w_sum
            ss_xx = float(np.sum(w_vec * (t_v - x_w) ** 2))
            ss_xy = float(np.sum(w_vec * (t_v - x_w) * (c_v - y_w)))
            if ss_xx > 1e-12:
                w_slope = ss_xy / ss_xx
                w_intercept = y_w - w_slope * x_w
                wlr_c[i] = float(w_slope)
                if len(t_v) >= 3:
                    ss_tot_w = float(np.sum(w_vec * (c_v - y_w) ** 2))
                    ss_res_w = float(np.sum(w_vec * (c_v - (w_intercept + w_slope * t_v)) ** 2))
                    wlr_c_r2[i] = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-12 else 1.0
            else:
                wlr_c[i] = float(slope)
                if len(t_v) >= 3:
                    wlr_c_r2[i] = r2_linear[i]

    scale_k = np.ones(n_transects, dtype=np.float64)

    smooth_win_m = max(0.0, float(curvature_smooth_window_w) * w_mean)
    curv_center = _compute_smoothed_spline_curvature(cx_curr, cy_curr, smooth_win_m)
    curv_lb = _compute_smoothed_spline_curvature(lx_curr, ly_curr, smooth_win_m)
    curv_rb = _compute_smoothed_spline_curvature(rx_curr, ry_curr, smooth_win_m)

    rc_cap = float(max_rc_w_cap) * w_mean
    min_k = 1.0 / max(rc_cap, 1e-6)
    radius_rc = np.zeros(n_transects, dtype=np.float64)
    hickin_rc_w = np.zeros(n_transects, dtype=np.float64)
    for i in range(n_transects):
        abs_k = abs(float(curv_center[i]))
        rc = (1.0 / abs_k) if abs_k > min_k else rc_cap
        radius_rc[i] = min(rc_cap, rc)
        hickin_rc_w[i] = min(float(max_rc_w_cap), radius_rc[i] / max(float(normal_width_arr[i]), 1e-3))

    s_center = _cumulative_arc_length(cx_curr, cy_curr)
    s_mono = s_center.copy()
    for i in range(1, n_transects):
        if s_mono[i] <= s_mono[i - 1]:
            s_mono[i] = s_mono[i - 1] + 1e-3

    lags_m = [float(mult) * w_mean for mult in lag_w_multiples]
    while len(lags_m) < 5:
        lags_m.append((lags_m[-1] + w_mean) if lags_m else w_mean)
    lag_up1, lag_up2, lag_up3, lag_up4, lag_up5 = [
        np.interp(np.maximum(s_mono[0], s_mono - lm), s_mono, curv_center) for lm in lags_m[:5]
    ]
    curv_grad = np.gradient(curv_center, s_mono) if (n_transects >= 2 and s_mono[-1] > s_mono[0]) else np.zeros(n_transects, dtype=np.float64)

    sinuosity_local = np.ones(n_transects, dtype=np.float64)
    deflect_angle = np.zeros(n_transects, dtype=np.float64)
    half_sin_m = 0.5 * float(sinuosity_window_w) * w_mean
    for i in range(n_transects):
        s_lo = max(s_mono[0], s_mono[i] - half_sin_m)
        s_hi = min(s_mono[-1], s_mono[i] + half_sin_m)
        arc_span = s_hi - s_lo
        if arc_span <= 1e-6:
            continue
        x_lo, y_lo = float(np.interp(s_lo, s_mono, cx_curr)), float(np.interp(s_lo, s_mono, cy_curr))
        x_hi, y_hi = float(np.interp(s_hi, s_mono, cx_curr)), float(np.interp(s_hi, s_mono, cy_curr))
        sinuosity_local[i] = max(1.0, arc_span / max(math.hypot(x_hi - x_lo, y_hi - y_lo), 1e-3))
        v1x, v1y = float(cx_curr[i]) - x_lo, float(cy_curr[i]) - y_lo
        v2x, v2y = x_hi - float(cx_curr[i]), y_hi - float(cy_curr[i])
        m1, m2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if m1 > 1e-6 and m2 > 1e-6:
            deflect_angle[i] = math.degrees(math.acos(max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (m1 * m2)))))

    bend_rel_pos = np.full(n_transects, 0.5, dtype=np.float64)
    curv_deadband = float(min_bend_curv_w) / max(w_mean, 1e-3)
    min_bend_m = float(min_bend_arc_w) * w_mean
    inflections = [0]
    last_sig_sign = 0
    last_sig_idx = 0
    for j in range(n_transects):
        kj = float(curv_center[j])
        if abs(kj) >= curv_deadband:
            sgn = 1 if kj > 0.0 else -1
            if last_sig_sign != 0 and sgn != last_sig_sign:
                bracket = range(last_sig_idx, j + 1)
                j_inf = min(bracket, key=lambda idx_k: abs(float(curv_center[idx_k])))
                if (s_mono[j_inf] - s_mono[inflections[-1]]) >= min_bend_m and (s_mono[-1] - s_mono[j_inf]) >= min_bend_m:
                    inflections.append(j_inf)
            last_sig_sign = sgn
            last_sig_idx = j
    inflections.append(n_transects - 1)
    for b in range(len(inflections) - 1):
        i0, i1 = inflections[b], inflections[b + 1]
        s_span = max(float(s_mono[i1] - s_mono[i0]), 1e-3)
        for j in range(i0, i1 + 1):
            bend_rel_pos[j] = float(s_mono[j] - s_mono[i0]) / s_span

    norm_width = normal_width_arr / w_mean
    asymmetry_ratio = np.clip((delta_l + delta_r) / (np.abs(delta_l) + np.abs(delta_r) + 1e-3), -1.0, 1.0)

    min_neck_arc_m = float(neck_min_arc_w) * w_mean
    default_neck_m = float(max_rc_w_cap) * w_mean
    neck_dist = np.full(n_transects, default_neck_m, dtype=np.float64)
    neck_width_ratio = np.full(n_transects, float(max_rc_w_cap), dtype=np.float64)
    pts = np.column_stack([cx_curr, cy_curr])
    for i in range(n_transects):
        valid_mask = np.abs(s_mono - s_mono[i]) > min_neck_arc_m
        if np.any(valid_mask):
            diffs = pts[valid_mask] - pts[i]
            min_d = float(np.min(np.hypot(diffs[:, 0], diffs[:, 1])))
            neck_dist[i] = min_d
            neck_width_ratio[i] = min(float(max_rc_w_cap), min_d / max(float(normal_width_arr[i]), 1e-3))

    half_var_m = 0.5 * float(spatial_var_window_w) * w_mean
    spatial_var = np.zeros(n_transects, dtype=np.float64)
    for i in range(n_transects):
        win_mask = np.abs(s_mono - s_mono[i]) <= half_var_m
        if np.sum(win_mask) < 2:
            spatial_var[i] = float(np.nanvar(v_curr[max(0, i - 1):min(n_transects, i + 2)]))
        else:
            spatial_var[i] = float(np.nanvar(v_curr[win_mask]))

    field_defs = [
        ("C_curr_m", "DOUBLE", "Current Centerline Distance"),
        ("W_curr_m", "DOUBLE", "Current Channel Width"),
        ("Vel_C_m_yr", "DOUBLE", "Migration Velocity (m/yr)"),
        ("Accel_C_m_yr2", "DOUBLE", "Migration Acceleration (m/yr2)"),
        ("Vel_W_m_yr", "DOUBLE", "Width Expansion Rate (m/yr)"),
        ("Curv_Center_1_m", "DOUBLE", "Centerline Curvature (1/m)"),
        ("Radius_Rc_m", "DOUBLE", "Curvature Radius Rc (m)"),
        ("Hickin_Rc_W", "DOUBLE", "Hickin-Nanson Ratio (Rc/W)"),
        ("Curv_LB_1_m", "DOUBLE", "Left Bank Curvature (1/m)"),
        ("Curv_RB_1_m", "DOUBLE", "Right Bank Curvature (1/m)"),
        ("Curv_Lag_Up1", "DOUBLE", "Curvature Lag Upstream 1"),
        ("Curv_Lag_Up2", "DOUBLE", "Curvature Lag Upstream 2"),
        ("Curv_Lag_Up3", "DOUBLE", "Curvature Lag Upstream 3"),
        ("Curv_Lag_Up4", "DOUBLE", "Curvature Lag Upstream 4"),
        ("Curv_Lag_Up5", "DOUBLE", "Curvature Lag Upstream 5"),
        ("Curv_Grad", "DOUBLE", "Spatial Curvature Gradient (1/m2)"),
        ("Sinuosity_Local", "DOUBLE", "Local Sinuosity Index"),
        ("Deflect_Angle_deg", "DOUBLE", "Bend Deflection Angle (deg)"),
        ("Bend_Rel_Pos", "DOUBLE", "Relative Bend Position (0..1)"),
        ("Norm_Width", "DOUBLE", "Normalized Channel Width"),
        ("Asymmetry_Ratio", "DOUBLE", "Migration Asymmetry Ratio"),
        ("Neck_Dist_m", "DOUBLE", "Meander Neck Distance (m)"),
        ("Neck_Width_Ratio", "DOUBLE", "Neck-to-Width Ratio"),
        ("Disp_Volatility", "DOUBLE", "Velocity Volatility (m/yr)"),
        ("Historical_LRR_R2", "DOUBLE", "Historical Linearity R2"),
        ("Spatial_Var_Disp", "DOUBLE", "Spatial Variance of Velocity"),
        ("WLR_C_m_yr", "DOUBLE", "Weighted Centerline Migration Rate (m/yr)"),
        ("WLR_C_R2", "DOUBLE", "Weighted Migration Linearity R2"),
        ("Scale_Correction_k", "DOUBLE", "Geodetic Metric Scale Factor"),
        ("Normal_Wetted_Width_m", "DOUBLE", "Orthogonal Bank-to-Bank Wetted Width (m)"),
    ]

    existing_fields = [f.name for f in arcpy.ListFields(target_fc)]
    for f_name, f_type, f_alias in field_defs:
        if f_name not in existing_fields:
            arcpy.management.AddField(target_fc, f_name, f_type, field_alias=f_alias)

    arrays_ordered = [
        c_curr_arr, w_curr_arr, v_curr, accel, w_exp,
        curv_center, radius_rc, hickin_rc_w, curv_lb, curv_rb,
        lag_up1, lag_up2, lag_up3, lag_up4, lag_up5,
        curv_grad, sinuosity_local, deflect_angle, bend_rel_pos,
        norm_width, asymmetry_ratio, neck_dist, neck_width_ratio,
        volatility, r2_linear, spatial_var, wlr_c, wlr_c_r2, scale_k,
        normal_width_arr,
    ]
    update_fields = ["TransectID"] + [f[0] for f in field_defs]
    tid_to_idx = {tid: i for i, tid in enumerate(sorted_tids)}

    with arcpy.da.UpdateCursor(target_fc, update_fields) as cur:
        for row in cur:
            tid = int(row[0])
            if tid in tid_to_idx:
                i = tid_to_idx[tid]
                for k, arr in enumerate(arrays_ordered, start=1):
                    val = float(arr[i])
                    row[k] = None if math.isnan(val) else val
                cur.updateRow(row)

    for fc_mem in temp_reproj:
        if arcpy.Exists(fc_mem):
            arcpy.management.Delete(fc_mem)

    arcpy.AddMessage(f"Successfully populated 29 morphometrics + Normal_Wetted_Width_m across {n_transects} transects.")
    return {
        "output_fc": target_fc,
        "n_transects": n_transects,
        "years": col_keys,
        "dates": dates_sorted,
        "p_center": p_center,
        "p_width": p_width,
        "p_left": p_left,
        "p_right": p_right,
        "p_uncy": p_uncy,
        "transects_data": transects_data,
        "sorted_tids": sorted_tids,
        "c_curr_arr": c_curr_arr,
        "w_curr_arr": w_curr_arr,
        "normal_width_m": normal_width_arr,
        "v_curr": v_curr,
        "accel": accel,
        "curv_center": curv_center,
        "hickin_rc_w": hickin_rc_w,
        "sinuosity_local": sinuosity_local,
        "neck_dist": neck_dist,
        "neck_width_ratio": neck_width_ratio,
    }
