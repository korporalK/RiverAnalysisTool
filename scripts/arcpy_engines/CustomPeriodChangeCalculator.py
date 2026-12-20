# ---------------------------------------------------------------------------
# CustomPeriodChangeCalculator.py
#
# Description:
#   An ArcGIS Pro tool that calculates Net Bankline Movement (NBM), End Point
#   Rate (EPR), and propagated uncertainty (LoD) for multiple user-selected
#   period combinations in 100% parity with `river_analysis.change`.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 1.0
# ---------------------------------------------------------------------------

import datetime
import math
import shlex
from collections import defaultdict

import arcpy
import numpy as np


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


def _pair_complementary_bank_dates(hits, tolerance_days=30):
    dates_sorted = sorted({h["date"] for h in hits if h.get("date") is not None})
    if not dates_sorted:
        return {}, {}, []
    if tolerance_days <= 0 or len(dates_sorted) < 2:
        return {d: d for d in dates_sorted}, {}, []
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
        d_pairs, d_sides = pairs_by_date[d], sides_by_date[d]
        both_full = (cur_sides == {"L", "R"}) and (d_sides == {"L", "R"})
        overlap_cnt = len(cur_pairs & d_pairs)
        min_cnt = max(1, min(len(cur_pairs), len(d_pairs)))
        is_comp = (overlap_cnt == 0) or (not both_full and (overlap_cnt / float(min_cnt)) <= 0.25)
        if span_days <= tolerance_days and is_comp:
            clusters[-1].append(d)
            cur_pairs |= d_pairs
            cur_sides |= d_sides
        else:
            clusters.append([d])
            cur_pairs, cur_sides = set(d_pairs), set(d_sides)
    date_map = {}
    used = set()
    for grp in clusters:
        if len(grp) == 1:
            date_map[grp[0]] = grp[0]
            used.add(grp[0])
        else:
            avg_ord = int(round(sum(x.toordinal() for x in grp) / float(len(grp))))
            rep = datetime.date.fromordinal(avg_ord)
            while rep in used:
                rep = rep + datetime.timedelta(days=1)
            used.add(rep)
            for x in grp:
                date_map[x] = rep
    return date_map, {}, []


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


# --- The Validator Class for ArcGIS Pro ---
class ToolValidator:
    def __init__(self):
        self.params = arcpy.GetParameterInfo()

    def initializeParameters(self):
        if len(self.params) > 5:
            p_periods = self.params[5]
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"],
            ]
            if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
                p_periods.filters[0].type = "ValueList"
                p_periods.filters[1].type = "ValueList"

    def updateParameters(self):
        if len(self.params) < 6:
            return
        p_intersects = self.params[1]
        p_date = self.params[3]
        p_mode = self.params[4]
        p_periods = self.params[5]

        if not p_periods.columns or len(p_periods.columns) < 2:
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"],
            ]
        if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
            p_periods.filters[0].type = "ValueList"
            p_periods.filters[1].type = "ValueList"

        pts_fc = p_intersects.valueAsText if p_intersects.value else None
        if pts_fc and arcpy.Exists(pts_fc):
            try:
                fields = [f.name for f in arcpy.ListFields(pts_fc) if f.type not in ("Geometry", "OID", "Blob", "Raster")]
                if fields:
                    p_date.filter.list = sorted(fields)
                    if not p_date.value or str(p_date.value) not in fields:
                        for cand in ["Date", "Year", "survey_date", "DATE", "DSAS_date"]:
                            if cand in fields:
                                p_date.value = cand
                                break

                d_field = str(p_date.value) if p_date.value else None
                if d_field and d_field in fields:
                    unique_dates = set()
                    with arcpy.da.SearchCursor(pts_fc, [d_field]) as cur:
                        for (row_val,) in cur:
                            d_obj = _to_date_only(row_val)
                            if d_obj:
                                unique_dates.add(d_obj)

                    if unique_dates:
                        date_strs = [_format_date(d) for d in sorted(unique_dates)]
                        p_periods.filters[0].list = date_strs
                        p_periods.filters[1].list = date_strs
                        mode = str(p_mode.value) if p_mode.value else "Custom Selection (Specify in Table Below)"

                        if p_mode.altered or not p_periods.values or len(p_periods.values) == 0:
                            if mode == "All Consecutive Periods (Step-by-Step)" and len(date_strs) >= 2:
                                p_periods.values = [[date_strs[i], date_strs[i + 1]] for i in range(len(date_strs) - 1)]
                            elif mode == "All Historical Periods to Most Recent" and len(date_strs) >= 2:
                                p_periods.values = [[date_strs[i], date_strs[-1]] for i in range(len(date_strs) - 1)]
                            elif mode == "All Possible Pairwise Combinations" and len(date_strs) >= 2:
                                p_periods.values = [
                                    [date_strs[i], date_strs[j]]
                                    for i in range(len(date_strs))
                                    for j in range(i + 1, len(date_strs))
                                ]
                            elif mode == "Custom Selection (Specify in Table Below)":
                                if (not p_periods.values or len(p_periods.values) == 0) and len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[0], date_strs[-1]]]
            except Exception:
                pass
        else:
            p_date.filter.list = []
            p_date.value = None
            if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
                p_periods.filters[0].list = []
                p_periods.filters[1].list = []
            p_periods.values = []

    def updateMessages(self):
        if len(self.params) < 6:
            return
        p_periods = self.params[5]
        pairs = _parse_period_combinations(p_periods.value, p_periods.valueAsText)
        if not pairs:
            p_periods.setErrorMessage("At least one period combination (Start Date and End Date) must be specified.")
            return
        for idx, (s_date, e_date) in enumerate(pairs):
            if s_date == e_date:
                p_periods.setErrorMessage(f"Row {idx + 1}: Start Date and End Date cannot be identical ({_format_date(s_date)}).")
                return
            if s_date > e_date:
                p_periods.setErrorMessage(f"Row {idx + 1}: End Date ({_format_date(e_date)}) must be later than Start Date ({_format_date(s_date)}).")
                return
        p_periods.clearMessage()


def _to_date_only(val):
    if val is None:
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fv = float(val)
        if math.isfinite(fv) and fv.is_integer() and 1900 <= int(fv) <= 2150:
            return datetime.date(int(fv), 1, 1)
        return None
    raw_str = str(val).strip().strip("'\"")
    if not raw_str:
        return None
    import re as _re
    date_string = _re.split(r"[T ]+(?=\d{2}:\d{2})", raw_str, maxsplit=1)[0].strip()
    if date_string.endswith("Z"):
        date_string = date_string[:-1].strip()
    if not date_string:
        return None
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
            return datetime.datetime.strptime(date_string, fmt).date()
        except ValueError:
            pass
    if len(date_string) == 4 and date_string.isdigit():
        return datetime.date(int(date_string), 1, 1)
    return None


def _format_date(d):
    if d is None:
        return ""
    if d.month == 1 and d.day == 1:
        return str(d.year)
    return d.strftime("%Y-%m-%d")


def _parse_period_combinations(param_val, param_text=None):
    pairs = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s_obj, e_obj = _to_date_only(row[0]), _to_date_only(row[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    elif hasattr(param_val, "rowCount"):
        for i in range(param_val.rowCount):
            row_items = param_val.getRow(i)
            if isinstance(row_items, (list, tuple)) and len(row_items) >= 2:
                s_obj, e_obj = _to_date_only(row_items[0]), _to_date_only(row_items[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
            elif isinstance(row_items, str):
                parts = row_items.split()
                if len(parts) >= 2:
                    s_obj, e_obj = _to_date_only(parts[0]), _to_date_only(parts[1])
                    if s_obj and e_obj:
                        pairs.append((s_obj, e_obj))
    elif param_text:
        for r in str(param_text).split(";"):
            r = r.strip()
            if not r:
                continue
            try:
                tokens = shlex.split(r)
            except Exception:
                tokens = r.split()
            if len(tokens) >= 2:
                s_obj, e_obj = _to_date_only(tokens[0]), _to_date_only(tokens[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    return pairs


def _bank_code(val):
    if val is None:
        return None
    s = str(val).strip().upper()
    if s in ("L", "LEFT", "LEFT BANK"):
        return "L"
    if s in ("R", "RIGHT", "RIGHT BANK"):
        return "R"
    return None


def _get_bank_field_name(fc):
    candidates = ["Bank_Side", "Bank Side", "Bank", "Side", "BANK", "BANK_SIDE"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields:
            return c
    for f in fc_fields:
        if "bank" in f.lower() or "side" in f.lower():
            return f
    raise ValueError("Could not find a bank side field (e.g. Bank_Side) in intersection points.")


def _get_transect_id_field_name(fc):
    candidates = ["TransectID", "Transect_ID", "TransectId", "TRANSECTID"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields:
            return c
    for f in fc_fields:
        if "transect" in f.lower():
            return f
    raise ValueError("Could not find a TransectID field in input feature class.")


def run_custom_period_calculation(
    transects_fc,
    intersects_fc,
    baseline_fc,
    date_field,
    period_combinations=None,
    *,
    period_mode="All Possible Pairwise Combinations",
    multi_hit_policy="continuity",
    default_uncy_m=10.0,
):
    sr = arcpy.Describe(transects_fc).spatialReference
    if sr.type != "Projected":
        error_msg = "CRITICAL ERROR: Input transects must be in a Projected Coordinate System (PCS)."
        arcpy.AddError(error_msg)
        raise ValueError(error_msg)

    calc_t_fc, calc_i_fc, calc_b_fc = transects_fc, intersects_fc, baseline_fc
    temp_reproj = []
    if _is_web_mercator_sr(sr):
        utm_sr, utm_epsg = _auto_utm_sr_from_fc(transects_fc)
        arcpy.AddWarning(
            f"Input transects are in EPSG:3857 (Web Mercator); computing distances in local UTM EPSG:{utm_epsg}."
        )
        for src_fc, mem_name in ((transects_fc, "in_memory/cp_t_utm"), (intersects_fc, "in_memory/cp_i_utm"), (baseline_fc, "in_memory/cp_b_utm")):
            if arcpy.Exists(mem_name):
                arcpy.management.Delete(mem_name)
            arcpy.management.Project(src_fc, mem_name, utm_sr)
            temp_reproj.append(mem_name)
        calc_t_fc, calc_i_fc, calc_b_fc = temp_reproj

    bank_field = _get_bank_field_name(calc_i_fc)
    date_field = _resolve_arcpy_date_field(calc_i_fc, date_field)
    tid_field = _get_transect_id_field_name(calc_i_fc)
    t_tid_field = _get_transect_id_field_name(transects_fc)
    uncy_field = next((f.name for f in arcpy.ListFields(calc_i_fc) if f.name.lower() in ("uncy_m", "uncertainty", "uncy", "dsas_uncy")), None)

    baseline_geom = [row[0] for row in arcpy.da.SearchCursor(calc_b_fc, ["SHAPE@"])][0]

    transect_rays = {}
    sorted_tids = []
    with arcpy.da.SearchCursor(calc_t_fc, [t_tid_field, "SHAPE@"]) as cur:
        for tid_v, tg in cur:
            if tid_v is None or tg is None:
                continue
            tid_int = int(tid_v)
            sorted_tids.append(tid_int)
            fp, lp = tg.firstPoint, tg.lastPoint
            tlen = math.hypot(lp.X - fp.X, lp.Y - fp.Y) or 1.0
            transect_rays[tid_int] = (fp.X, fp.Y, (lp.X - fp.X) / tlen, (lp.Y - fp.Y) / tlen)
    sorted_tids = sorted(set(sorted_tids))

    raw_hits_all = []
    cols = [tid_field, date_field, bank_field, "SHAPE@"]
    if uncy_field:
        cols.append(uncy_field)
    with arcpy.da.SearchCursor(calc_i_fc, cols) as cur:
        for row in cur:
            tid, dt_val, b_val, geom = row[0], row[1], row[2], row[3]
            uncy_val = float(row[4]) if (uncy_field and row[4] is not None) else float(default_uncy_m)
            if tid is None or geom is None:
                continue
            d_obj = _to_date_only(dt_val)
            b_code = _bank_code(b_val)
            if not d_obj or not b_code:
                continue
            tid_int = int(tid)
            base_dist = float(geom.distanceTo(baseline_geom))
            pt = geom.firstPoint if hasattr(geom, "firstPoint") else geom.centroid
            if tid_int in transect_rays:
                ox, oy, ux, uy = transect_rays[tid_int]
                ray_dist = (pt.X - ox) * ux + (pt.Y - oy) * uy
            else:
                ray_dist = base_dist
            raw_hits_all.append({
                "tid": tid_int,
                "date": d_obj,
                "side": b_code,
                "dist": float(ray_dist),
                "base_dist": base_dist,
                "uncy": uncy_val,
            })

    if not period_combinations and raw_hits_all:
        date_map, _, _ = _pair_complementary_bank_dates(raw_hits_all, tolerance_days=30)
        for item in raw_hits_all:
            item["date"] = date_map.get(item["date"], item["date"])

    available_dates = sorted({h["date"] for h in raw_hits_all})
    if len(available_dates) < 2:
        available_dates = sorted({
            d for (v,) in arcpy.da.SearchCursor(calc_i_fc, [date_field]) for d in (_to_date_only(v),) if d is not None
        })
    if len(available_dates) < 2:
        raise ValueError("At least two distinct survey dates are required in intersects.")

    if period_combinations:
        raw_pairs = _parse_period_combinations(period_combinations) if not (
            isinstance(period_combinations, list) and period_combinations and isinstance(period_combinations[0][0], datetime.date)
        ) else period_combinations
    else:
        m_low = str(period_mode or "").lower()
        if "consecutive" in m_low:
            raw_pairs = [(available_dates[i], available_dates[i + 1]) for i in range(len(available_dates) - 1)]
        elif "recent" in m_low:
            raw_pairs = [(d, available_dates[-1]) for d in available_dates[:-1]]
        else:
            raw_pairs = [
                (available_dates[i], available_dates[j])
                for i in range(len(available_dates))
                for j in range(i + 1, len(available_dates))
            ]

    unique_pairs = []
    seen = set()
    for s_d, e_d in raw_pairs:
        if s_d < e_d and (s_d, e_d) not in seen:
            seen.add((s_d, e_d))
            unique_pairs.append((s_d, e_d))
    if not unique_pairs:
        raise ValueError("No valid period combinations with Start Date < End Date were found.")

    all_needed_dates = {s_d for s_d, _ in unique_pairs} | {e_d for _, e_d in unique_pairs}
    raw_hits = [h for h in raw_hits_all if h["date"] in all_needed_dates]

    resolved = _disambiguate_bank_hits(raw_hits, sorted_tids=sorted_tids, policy=multi_hit_policy)
    data_by_transect = defaultdict(dict)
    for (tid_int, d_obj, b_code), item in resolved.items():
        data_by_transect[tid_int][(d_obj, b_code)] = (float(item["base_dist"]), float(item["uncy"]))

    years = [d.year for d in all_needed_dates]
    years_are_unique = len(years) == len(set(years))

    def _tag(d):
        if (d.month == 1 and d.day == 1) or years_are_unique:
            return str(d.year)
        return d.strftime("%Y%m%d")

    existing_fields = [f.name for f in arcpy.ListFields(transects_fc)]
    pair_specs = []
    for s_date, e_date in unique_pairs:
        s_tag, e_tag = _tag(s_date), _tag(e_date)
        nbm_l_f = f"NBM_{s_tag}_{e_tag}_L_m"
        nbm_r_f = f"NBM_{s_tag}_{e_tag}_R_m"
        epr_l_f = f"EPR_{s_tag}_{e_tag}_L_m_yr"
        epr_r_f = f"EPR_{s_tag}_{e_tag}_R_m_yr"
        lod_l_f = f"LoD_{s_tag}_{e_tag}_L_m"
        lod_r_f = f"LoD_{s_tag}_{e_tag}_R_m"
        for fld in (nbm_l_f, nbm_r_f, epr_l_f, epr_r_f, lod_l_f, lod_r_f):
            if fld not in existing_fields:
                arcpy.management.AddField(transects_fc, fld, "DOUBLE")
                existing_fields.append(fld)
        time_years = (e_date - s_date).days / 365.25
        pair_specs.append((s_date, e_date, time_years, nbm_l_f, epr_l_f, nbm_r_f, epr_r_f, lod_l_f, lod_r_f))

    cursor_fields = [t_tid_field]
    idx_map = []
    for s_date, e_date, time_years, nl, el, nr, er, ul, ur in pair_specs:
        i_nl = len(cursor_fields); cursor_fields.append(nl)
        i_el = len(cursor_fields); cursor_fields.append(el)
        i_nr = len(cursor_fields); cursor_fields.append(nr)
        i_er = len(cursor_fields); cursor_fields.append(er)
        i_ul = len(cursor_fields); cursor_fields.append(ul)
        i_ur = len(cursor_fields); cursor_fields.append(ur)
        idx_map.append((s_date, e_date, time_years, i_nl, i_el, i_nr, i_er, i_ul, i_ur))

    with arcpy.da.UpdateCursor(transects_fc, cursor_fields) as cur:
        for row in cur:
            t_dict = data_by_transect.get(row[0], {})
            for s_date, e_date, time_years, i_nl, i_el, i_nr, i_er, i_ul, i_ur in idx_map:
                if (s_date, "L") in t_dict and (e_date, "L") in t_dict:
                    d_s, u_s = t_dict[(s_date, "L")]
                    d_e, u_e = t_dict[(e_date, "L")]
                    nbm_l = -(d_e - d_s)
                    row[i_nl] = nbm_l
                    row[i_ul] = math.hypot(u_s, u_e)
                    if time_years > 0:
                        row[i_el] = nbm_l / time_years
                if (s_date, "R") in t_dict and (e_date, "R") in t_dict:
                    d_s, u_s = t_dict[(s_date, "R")]
                    d_e, u_e = t_dict[(e_date, "R")]
                    nbm_r = d_e - d_s
                    row[i_nr] = nbm_r
                    row[i_ur] = math.hypot(u_s, u_e)
                    if time_years > 0:
                        row[i_er] = nbm_r / time_years
            cur.updateRow(row)

    for fc_mem in temp_reproj:
        if arcpy.Exists(fc_mem):
            arcpy.management.Delete(fc_mem)

    arcpy.AddMessage(f"Custom period change calculation complete! Computed {len(unique_pairs)} combinations.")
    return [p[3] for p in pair_specs]


def main():
    try:
        transects_fc = arcpy.GetParameterAsText(0)
        intersects_fc = arcpy.GetParameterAsText(1)
        baseline_fc = arcpy.GetParameterAsText(2)
        date_field = arcpy.GetParameterAsText(3)
        period_mode = arcpy.GetParameterAsText(4)
        periods_param = arcpy.GetParameter(5)
        periods_text = arcpy.GetParameterAsText(5)
        period_combos = _parse_period_combinations(periods_param, periods_text)
        run_custom_period_calculation(
            transects_fc=transects_fc,
            intersects_fc=intersects_fc,
            baseline_fc=baseline_fc,
            date_field=date_field,
            period_combinations=period_combos or None,
            period_mode=period_mode,
        )
    except Exception as e:
        arcpy.AddError(f"Error in Custom Period Calculator: {e}")
        raise


if __name__ == "__main__":
    main()
