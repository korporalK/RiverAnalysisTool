# ---------------------------------------------------------------------------
# RiverAnalysisTool.py
#
# Description:
#   An ArcGIS Pro tool for analyzing riverbank migration over time. It
#   automatically detects channel scale from contemporary bank pairs, constructs
#   a right-flank baseline, casts non-crossing orthogonal transects, and computes
#   transect change statistics (NBM, EPR, LRR, WLR, WLR_SE, Mean_Width_m, Mean_Uncy_m)
#   in 100% parity with `river_analysis.change`.
#
# Author: Raihan Ahmad Khan (Enhanced with Scale-Invariant Auto-Morphometry Engine)
# Contact: raihanahmadkhan@gmail.com
# Version: 1.0
# ---------------------------------------------------------------------------

import datetime
import math
import os
import time
from collections import defaultdict

import arcpy
import numpy as np

arcpy.env.overwriteOutput = True

try:
    import geopandas as gpd
    from joblib import Parallel, delayed
    import shapely
    from shapely.geometry import LineString, Point, shape
    from shapely.ops import nearest_points, substring, unary_union
    GEOPANDAS_AVAILABLE_MAIN = True
except ImportError:
    GEOPANDAS_AVAILABLE_MAIN = False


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
    """Determines local UTM SpatialReference from feature class centroid in WGS84."""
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
    lon = float(np.mean(xs))
    lat = float(np.mean(ys))
    zone = max(1, min(60, int(math.floor((lon + 180.0) / 6.0)) + 1))
    epsg = (32600 if lat >= 0.0 else 32700) + zone
    return arcpy.SpatialReference(epsg), epsg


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
    """
    Deterministic multi-hit disambiguation shared across Tools 2.1, 2.2, and 2.3.
    Each item in `hits` must provide `tid`, `date`, `side` ('L'|'R'), and `dist`.
    """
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

    def _outer_best(cands, side):
        if side == "L":
            return max(cands, key=lambda c: float(c["dist"]))
        return min(cands, key=lambda c: float(c["dist"]))

    for (dt_key, side), by_tid in grouped_sd.items():
        anchor_pos = []
        anchor_dist = []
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
                selected[(tid, dt_key, side)] = _outer_best(cands, side)

    return selected


def smooth_polyline_gaussian(geom, tolerance_m):
    """Scale-invariant arc-length Gaussian convolution smoothing (Shapely)."""
    if geom is None or geom.is_empty or float(tolerance_m) <= 0.0:
        return geom
    if geom.geom_type == "MultiLineString":
        from shapely.geometry import MultiLineString
        return MultiLineString([smooth_polyline_gaussian(g, tolerance_m) for g in geom.geoms])
    total_len = float(geom.length)
    if total_len <= 1e-3 or len(geom.coords) < 3:
        return geom
    step = max(0.05, min(100.0, max(float(tolerance_m) / 20.0, total_len / 4000.0)))
    n_pts = max(5, min(8000, int(math.ceil(total_len / step)) + 1))
    s_grid = np.linspace(0.0, total_len, n_pts)
    pts = np.asarray([geom.interpolate(float(s)).coords[0][:2] for s in s_grid], dtype=np.float64)
    ds = max(total_len / max(n_pts - 1, 1), 1e-6)
    sigma_steps = max(1.0, (float(tolerance_m) * 0.25) / ds)
    k_half = min(n_pts // 2, max(2, int(round(3.0 * sigma_steps))))
    if k_half < 2 or len(pts) <= 4:
        return geom
    kx = np.arange(-k_half, k_half + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (kx / sigma_steps) ** 2)
    kernel /= kernel.sum()
    pad = np.pad(pts, ((k_half, k_half), (0, 0)), mode="edge")
    sm_x = np.convolve(pad[:, 0], kernel, mode="valid")
    sm_y = np.convolve(pad[:, 1], kernel, mode="valid")
    taper_n = max(2.0, min(8.0, float(n_pts) * 0.1))
    idx = np.arange(n_pts, dtype=np.float64)
    taper = np.minimum(1.0, idx / taper_n) * np.minimum(1.0, (n_pts - 1.0 - idx) / taper_n)
    out_x = taper * sm_x + (1.0 - taper) * pts[:, 0]
    out_y = taper * sm_y + (1.0 - taper) * pts[:, 1]
    out_x[0], out_y[0] = pts[0, 0], pts[0, 1]
    out_x[-1], out_y[-1] = pts[-1, 0], pts[-1, 1]
    out_line = LineString(list(zip(out_x.tolist(), out_y.tolist())))
    simp_tol = max(1e-3, min(10.0, float(tolerance_m) * 0.002))
    return out_line.simplify(simp_tol, preserve_topology=True)


smooth_polyline_paek = smooth_polyline_gaussian


def parallel_offset(gdf, distance, n_jobs=-1, quad_segs=8, join_style="round", mitre_limit=2.0, threshold=100):
    if len(gdf) < threshold:
        offsets = gdf.geometry.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
    else:
        def _offset(geom):
            return geom.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
        offsets = Parallel(n_jobs=n_jobs, prefer="processes")(
            delayed(_offset)(geom) for geom in gdf.geometry
        )
    return gpd.GeoDataFrame(gdf.drop(columns="geometry"), geometry=offsets, crs=gdf.crs)


def _resolve_arcpy_date_field(fc, requested="Date"):
    fields = [f.name for f in arcpy.ListFields(fc)]
    lower_map = {f.lower(): f for f in fields}
    for cand in (requested, "Date", "Year", "survey_date", "DATE", "DSAS_date"):
        if cand and cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return requested


def parse_date_field(date_val):
    if isinstance(date_val, datetime.datetime):
        return date_val.date()
    if isinstance(date_val, datetime.date):
        return date_val
    if date_val is None:
        return None
    if isinstance(date_val, (int, float)) and not isinstance(date_val, bool):
        fv = float(date_val)
        if math.isfinite(fv) and fv.is_integer() and 1900 <= int(fv) <= 2150:
            return datetime.date(int(fv), 1, 1)
        return None
    raw_s = str(date_val).strip().strip("'\"")
    if not raw_s:
        return None
    import re as _re
    s = _re.split(r"[T ]+(?=\d{2}:\d{2})", raw_s, maxsplit=1)[0].strip()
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
        except (ValueError, TypeError):
            continue
    arcpy.AddWarning(f"Could not parse date '{date_val}'. Skipping.")
    return None


def get_most_recent_bank(bank_fc, date_field):
    arcpy.AddMessage(f"Identifying most recent bankline from '{os.path.basename(str(bank_fc))}'...")
    eff_df = _resolve_arcpy_date_field(bank_fc, date_field)
    latest_date, latest_oids = None, []
    desc = arcpy.Describe(bank_fc)
    oid_field_name = desc.OIDFieldName

    with arcpy.da.SearchCursor(bank_fc, ["OID@", eff_df]) as cursor:
        for oid, date_val in cursor:
            current_date = parse_date_field(date_val)
            if not current_date:
                continue
            if latest_date is None or current_date > latest_date:
                latest_date = current_date
                latest_oids = [oid]
            elif current_date == latest_date:
                latest_oids.append(oid)

    if not latest_oids:
        raise ValueError("Could not find any valid dates in the specified date field.")
    arcpy.AddMessage(f"Most recent date found: {latest_date.strftime('%Y-%m-%d')}. Found {len(latest_oids)} segments.")

    where_clause = f"{arcpy.AddFieldDelimiters(bank_fc, oid_field_name)} IN ({','.join(map(str, latest_oids))})"
    bank_layer = "most_recent_bank_layer"
    arcpy.management.MakeFeatureLayer(bank_fc, bank_layer, where_clause)
    in_memory_feature = "in_memory/most_recent_bank_fc"
    if arcpy.Exists(in_memory_feature):
        arcpy.management.Delete(in_memory_feature)
    arcpy.management.CopyFeatures(bank_layer, in_memory_feature)
    arcpy.management.Delete(bank_layer)
    return in_memory_feature


def parse_linear_unit(param_text, default_val=100.0):
    if param_text is None or str(param_text).strip() == "":
        return default_val
    if isinstance(param_text, (int, float)):
        return float(param_text)
    if isinstance(param_text, str):
        try:
            return float(param_text.split()[0])
        except (ValueError, IndexError):
            return default_val
    return default_val


def _reverse_arcpy_polyline(poly, sr):
    parts = arcpy.Array()
    for p_idx in range(poly.partCount):
        part = poly.getPart(p_idx)
        pts = [part.getObject(k) for k in range(part.count)]
        parts.add(arcpy.Array(list(reversed(pts))))
    return arcpy.Polyline(parts, sr)


def enforce_upstream_to_downstream_banks_arcpy(left_fc, right_fc, date_field, sr):
    """
    Automatic bank vertex-ordering guard (fluvial right-hand rule) for ArcPy inputs.
    Copies and aligns into in_memory feature classes only if reversal is required.
    """
    if not right_fc or not left_fc:
        return left_fc, right_fc
    most_rec_r = get_most_recent_bank(right_fc, date_field)
    r_geoms = [r[0] for r in arcpy.da.SearchCursor(most_rec_r, ["SHAPE@"]) if r[0]]
    most_rec_l = get_most_recent_bank(left_fc, date_field)
    l_geoms = [r[0] for r in arcpy.da.SearchCursor(most_rec_l, ["SHAPE@"]) if r[0]]
    if not r_geoms or not l_geoms:
        return left_fc, right_fc

    def _merge(gs):
        arr = arcpy.Array()
        for g in gs:
            for p in g:
                arr.add(p)
        return arcpy.Polyline(arr, sr)

    ref_r = _merge(r_geoms)
    ref_l = _merge(l_geoms)
    if ref_r.length <= 0 or ref_l.length <= 0:
        return left_fc, right_fc

    eps = min(max(1e-3, ref_r.length * 0.005), 25.0)
    crosses = []
    for d in np.linspace(0.1 * ref_r.length, 0.9 * ref_r.length, 21):
        p_r = ref_r.positionAlongLine(float(d)).firstPoint
        p_b = ref_r.positionAlongLine(max(0.0, float(d) - eps)).firstPoint
        p_a = ref_r.positionAlongLine(min(ref_r.length, float(d) + eps)).firstPoint
        tx, ty = p_a.X - p_b.X, p_a.Y - p_b.Y
        tn = math.hypot(tx, ty)
        if tn <= 1e-9:
            continue
        tx /= tn
        ty /= tn
        # Query closest point on left bank
        _, _, q_l, _ = ref_l.queryPointAndDistance(p_r)
        q_pt = q_l.firstPoint if hasattr(q_l, "firstPoint") else q_l
        crosses.append(tx * (q_pt.Y - p_r.Y) - ty * (q_pt.X - p_r.X))

    need_flip = bool(crosses and float(np.median(crosses)) < 0.0)
    if not need_flip:
        return left_fc, right_fc

    arcpy.AddWarning(
        "Bank vertex-ordering guard detected downstream-to-upstream digitization; "
        "auto-reversing banklines to upstream-to-downstream."
    )
    out_r = "in_memory/oriented_right_banks"
    out_l = "in_memory/oriented_left_banks"
    for fc_out in (out_r, out_l):
        if arcpy.Exists(fc_out):
            arcpy.management.Delete(fc_out)

    arcpy.management.CopyFeatures(right_fc, out_r)
    with arcpy.da.UpdateCursor(out_r, ["SHAPE@"]) as cur:
        for (geom,) in cur:
            if geom:
                cur.updateRow([_reverse_arcpy_polyline(geom, sr)])

    arcpy.management.CopyFeatures(left_fc, out_l)
    r_start = ref_r.lastPoint
    with arcpy.da.UpdateCursor(out_l, ["SHAPE@"]) as cur:
        for (geom,) in cur:
            if geom:
                d_s = math.hypot(geom.firstPoint.X - r_start.X, geom.firstPoint.Y - r_start.Y)
                d_e = math.hypot(geom.lastPoint.X - r_start.X, geom.lastPoint.Y - r_start.Y)
                if d_e < d_s:
                    cur.updateRow([_reverse_arcpy_polyline(geom, sr)])

    return out_l, out_r


def auto_detect_optimal_morphometry(
    left_fc,
    right_fc,
    date_field,
    sr,
    *,
    offset_w_mult=1.35,
    baseline_smooth_w_mult=4.0,
    length_w_p95_mult=1.45,
    length_margin_w_mult=0.50,
    transect_smooth_w_mult=15.0,
    baseline_offset_m=None,
    baseline_smoothing_m=None,
    transect_length_m=None,
    transect_smoothing_m=None,
):
    """
    Scale-invariant morphometric parameterization computed strictly on contemporary
    same-epoch bank pairs (`W_mean`, `W_p95`) with zero hardcoded mega-river floors.
    """
    arcpy.AddMessage("\n--- Scale-Invariant Multi-Temporal Morphometric Engine ---")
    try:
        def make_poly(geoms):
            parts = arcpy.Array()
            for g in geoms:
                if g:
                    for p in g:
                        parts.add(p)
            return arcpy.Polyline(parts, sr) if parts.count > 0 else None

        r_by_date = defaultdict(list)
        l_by_date = defaultdict(list)
        if right_fc:
            r_df = _resolve_arcpy_date_field(right_fc, date_field)
            with arcpy.da.SearchCursor(right_fc, [r_df, "SHAPE@"]) as cur:
                for dv, g in cur:
                    d_obj = parse_date_field(dv)
                    if d_obj and g and g.length > 0:
                        r_by_date[d_obj].append(g)
        if left_fc:
            l_df = _resolve_arcpy_date_field(left_fc, date_field)
            with arcpy.da.SearchCursor(left_fc, [l_df, "SHAPE@"]) as cur:
                for dv, g in cur:
                    d_obj = parse_date_field(dv)
                    if d_obj and g and g.length > 0:
                        l_by_date[d_obj].append(g)

        common_dates = sorted(set(r_by_date.keys()) & set(l_by_date.keys()))
        epoch_pairs = []
        if common_dates:
            for d in common_dates:
                pr = make_poly(r_by_date[d])
                pl = make_poly(l_by_date[d])
                if pr and pl and pr.length > 0:
                    epoch_pairs.append((pr, pl))
        else:
            r_by_yr = defaultdict(list)
            l_by_yr = defaultdict(list)
            for d, gs in r_by_date.items():
                r_by_yr[d.year].extend(gs)
            for d, gs in l_by_date.items():
                l_by_yr[d.year].extend(gs)
            for yr in sorted(set(r_by_yr.keys()) & set(l_by_yr.keys())):
                pr = make_poly(r_by_yr[yr])
                pl = make_poly(l_by_yr[yr])
                if pr and pl and pr.length > 0:
                    epoch_pairs.append((pr, pl))

        all_r = [g for gs in r_by_date.values() for g in gs]
        primary_poly = make_poly(all_r)
        reach_length = float(primary_poly.length) if primary_poly else 100.0

        widths = []
        for pr, pl in epoch_pairs:
            for d in np.linspace(0.0, float(pr.length), 200):
                pt = pr.positionAlongLine(float(d)).firstPoint
                dist_w = float(pl.distanceTo(pt))
                if dist_w > 0.0:
                    widths.append(dist_w)

        if widths:
            w_mean = float(np.mean(widths))
            w_p95 = float(np.percentile(widths, 95))
            w_max = float(np.max(widths))
        else:
            w_mean = max(1.0, reach_length * 0.05)
            w_p95 = w_mean * 1.5
            w_max = w_mean * 2.0

        opt_offset = float(baseline_offset_m) if baseline_offset_m is not None else round(w_mean * float(offset_w_mult), 2)
        opt_b_smooth = float(baseline_smoothing_m) if baseline_smoothing_m is not None else round(w_mean * float(baseline_smooth_w_mult), 2)
        opt_length = float(transect_length_m) if transect_length_m is not None else round(opt_offset + w_p95 * float(length_w_p95_mult) + w_mean * float(length_margin_w_mult), 2)
        opt_t_smooth = float(transect_smoothing_m) if transect_smoothing_m is not None else round(w_mean * float(transect_smooth_w_mult), 2)

        arcpy.AddMessage(f"  - River Reach Length: {reach_length / 1000.0:.2f} km")
        arcpy.AddMessage(f"  - Contemporary Channel Width: Mean = {w_mean:.1f} m, P95 = {w_p95:.1f} m, Max = {w_max:.1f} m")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Baseline Offset: {opt_offset:.2f} m | Smooth: {opt_b_smooth:.2f} m")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Transect Length: {opt_length:.2f} m | Smooth: {opt_t_smooth:.2f} m\n")

        return {
            "offset": float(opt_offset),
            "b_smooth": float(opt_b_smooth),
            "length": float(opt_length),
            "t_smooth": float(opt_t_smooth),
            "w_mean": w_mean,
            "w_p95": w_p95,
            "w_max": w_max,
        }
    except Exception as e:
        arcpy.AddWarning(f"Automatic morphometry detection fallback: {e}")
        w_mean = 50.0
        opt_offset = float(baseline_offset_m) if baseline_offset_m is not None else round(w_mean * float(offset_w_mult), 2)
        opt_b_smooth = float(baseline_smoothing_m) if baseline_smoothing_m is not None else round(w_mean * float(baseline_smooth_w_mult), 2)
        opt_length = float(transect_length_m) if transect_length_m is not None else round(opt_offset + w_mean * (1.5 * float(length_w_p95_mult) + float(length_margin_w_mult)), 2)
        opt_t_smooth = float(transect_smoothing_m) if transect_smoothing_m is not None else round(w_mean * float(transect_smooth_w_mult), 2)
        return {
            "offset": opt_offset,
            "b_smooth": opt_b_smooth,
            "length": opt_length,
            "t_smooth": opt_t_smooth,
            "w_mean": w_mean,
            "w_p95": w_mean * 1.5,
            "w_max": w_mean * 2.0,
        }


def shapely_to_arcpy(geom, spatial_ref):
    if geom is None or geom.is_empty:
        return None
    geom_type = geom.geom_type
    if geom_type == "LineString":
        return arcpy.Polyline(arcpy.Array([arcpy.Point(*c) for c in geom.coords]), spatial_ref)
    if geom_type == "MultiLineString":
        parts = arcpy.Array()
        for part in geom.geoms:
            parts.add(arcpy.Array([arcpy.Point(*c) for c in part.coords]))
        return arcpy.Polyline(parts, spatial_ref)
    return None


def get_start_end_points(geom):
    if geom.geom_type == "LineString":
        return Point(geom.coords[0]), Point(geom.coords[-1])
    if geom.geom_type == "MultiLineString":
        return Point(geom.geoms[0].coords[0]), Point(geom.geoms[-1].coords[-1])
    raise ValueError(f"Unsupported geometry type: {geom.geom_type}")


def generate_arcpy_native_offset(bank_geom, offset, smoothing, sr):
    temp_smooth = "in_memory/native_smooth_bank"
    if arcpy.Exists(temp_smooth):
        arcpy.management.Delete(temp_smooth)
    arcpy.cartography.SmoothLine(bank_geom, temp_smooth, "PAEK", smoothing)
    smooth_geom = [row[0] for row in arcpy.da.SearchCursor(temp_smooth, ["SHAPE@"])][0]

    step = max(1.0, min(50.0, float(offset) * 0.25))
    total_len = smooth_geom.length
    pts = []
    for d in np.arange(0.0, total_len, step):
        p_curr = smooth_geom.positionAlongLine(float(d)).firstPoint
        eps = min(1.0, total_len * 0.01)
        p1 = smooth_geom.positionAlongLine(max(0.0, float(d) - eps)).firstPoint
        p2 = smooth_geom.positionAlongLine(min(total_len, float(d) + eps)).firstPoint
        dx = p2.X - p1.X
        dy = p2.Y - p1.Y
        seg_len = math.sqrt(dx ** 2 + dy ** 2)
        if seg_len == 0:
            continue
        nx = (dy / seg_len) * offset
        ny = (-dx / seg_len) * offset
        pts.append(arcpy.Point(p_curr.X + nx, p_curr.Y + ny))

    return arcpy.Polyline(arcpy.Array(pts), sr)


def generate_geopandas_baseline(all_banks_fc, ref_bank_fc, offset=None, smoothing=None, sr=None, left_fc=None):
    arcpy.AddMessage("Step 1/6: Generating automatic baseline on the absolute right of river...")
    try:
        if sr is None and isinstance(ref_bank_fc, (int, float)):
            actual_all_banks = all_banks_fc
            actual_ref_bank = all_banks_fc
            actual_offset = float(ref_bank_fc)
            actual_smoothing = float(offset if offset is not None else 100.0)
            actual_sr = smoothing
            actual_left_fc = None
        else:
            actual_all_banks = all_banks_fc
            actual_ref_bank = ref_bank_fc if ref_bank_fc else all_banks_fc
            actual_offset = float(offset)
            actual_smoothing = float(smoothing if smoothing is not None else 100.0)
            actual_sr = sr
            actual_left_fc = left_fc

        if GEOPANDAS_AVAILABLE_MAIN:
            bank_geoms = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(actual_all_banks, ["SHAPE@"]) if r[0]]
            ref_geoms = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(actual_ref_bank, ["SHAPE@"]) if r[0]]
            if not bank_geoms:
                raise ValueError("No valid bankline features found for baseline generation.")

            def to_single_line(g):
                if g.geom_type == "MultiLineString":
                    return max(g.geoms, key=lambda p: p.length)
                return g

            ref_line = to_single_line(ref_geoms[0] if len(ref_geoms) == 1 else unary_union(ref_geoms))
            start_pt, _ = get_start_end_points(ref_line)

            ref_lb = None
            if actual_left_fc:
                try:
                    left_geoms = [shape(r[0].__geo_interface__) for r in arcpy.da.SearchCursor(actual_left_fc, ["SHAPE@"]) if r[0]]
                    if left_geoms:
                        ref_lb = to_single_line(left_geoms[0] if len(left_geoms) == 1 else unary_union(left_geoms))
                        if Point(ref_lb.coords[-1]).distance(start_pt) < Point(ref_lb.coords[0]).distance(start_pt):
                            ref_lb = shapely.reverse(ref_lb)
                except Exception:
                    pass

            sample_dist = min(max(actual_offset * 2.0, 1.0), ref_line.length * 0.1)
            rb_p0 = ref_line.coords[0]
            rb_p_ref = ref_line.interpolate(sample_dist)
            if ref_lb:
                lb_p0 = ref_lb.coords[0]
                lb_p_ref = ref_lb.interpolate(min(sample_dist, ref_lb.length * 0.1))
                v_entry = (
                    (rb_p_ref.x - rb_p0[0] + lb_p_ref.x - lb_p0[0]) / 2.0,
                    (rb_p_ref.y - rb_p0[1] + lb_p_ref.y - lb_p0[1]) / 2.0,
                )
            else:
                v_entry = (rb_p_ref.x - rb_p0[0], rb_p_ref.y - rb_p0[1])
            len_entry = math.hypot(v_entry[0], v_entry[1]) or 1.0
            t_entry = (v_entry[0] / len_entry, v_entry[1] / len_entry)
            n_entry = (t_entry[1], -t_entry[0])

            rb_pn = ref_line.coords[-1]
            rb_pn_ref = ref_line.interpolate(max(0.0, ref_line.length - sample_dist))
            if ref_lb:
                lb_pn = ref_lb.coords[-1]
                lb_pn_ref = ref_lb.interpolate(max(0.0, ref_lb.length - sample_dist))
                v_exit = (
                    (rb_pn[0] - rb_pn_ref.x + lb_pn[0] - lb_pn_ref.x) / 2.0,
                    (rb_pn[1] - rb_pn_ref.y + lb_pn[1] - lb_pn_ref.y) / 2.0,
                )
            else:
                v_exit = (rb_pn[0] - rb_pn_ref.x, rb_pn[1] - rb_pn_ref.y)
            len_exit = math.hypot(v_exit[0], v_exit[1]) or 1.0
            t_exit = (v_exit[0] / len_exit, v_exit[1] / len_exit)
            n_exit = (t_exit[1], -t_exit[0])

            p_start_flank = Point(rb_p0[0] + actual_offset * n_entry[0], rb_p0[1] + actual_offset * n_entry[1])
            p_end_flank = Point(rb_pn[0] + actual_offset * n_exit[0], rb_pn[1] + actual_offset * n_exit[1])

            simp_tol = min(25.0, max(0.05, actual_offset * 0.02))
            buffers = [to_single_line(g).simplify(simp_tol).buffer(actual_offset) for g in bank_geoms]
            corridor = unary_union(buffers)
            if corridor.geom_type == "MultiPolygon":
                corridor = max(corridor.geoms, key=lambda p: p.area)
            boundary = LineString(corridor.exterior.coords)

            d_start = boundary.project(p_start_flank)
            d_end = boundary.project(p_end_flank)
            if d_start < d_end:
                path_a = substring(boundary, d_start, d_end)
                p_b1 = substring(boundary, d_end, boundary.length)
                p_b2 = substring(boundary, 0, d_start)
                path_b = LineString(list(p_b1.coords) + list(p_b2.coords))
            else:
                path_a = substring(boundary, d_end, d_start)
                p_b1 = substring(boundary, d_start, boundary.length)
                p_b2 = substring(boundary, 0, d_end)
                path_b = LineString(list(p_b1.coords) + list(p_b2.coords))

            mid_dist = ref_line.length * 0.5
            eps_mid = min(10.0, ref_line.length * 0.01)
            p_mid = ref_line.interpolate(mid_dist)
            p_before = ref_line.interpolate(max(0.0, mid_dist - eps_mid))
            p_after = ref_line.interpolate(min(ref_line.length, mid_dist + eps_mid))
            dx, dy = p_after.x - p_before.x, p_after.y - p_before.y
            length = math.hypot(dx, dy) or 1.0
            nx, ny = dy / length, -dx / length
            probe = Point(p_mid.x + actual_offset * nx, p_mid.y + actual_offset * ny)

            chosen = path_a if path_a.distance(probe) < path_b.distance(probe) else path_b
            if Point(chosen.coords[0]).distance(p_start_flank) > Point(chosen.coords[-1]).distance(p_start_flank):
                chosen = shapely.reverse(chosen)

            filtered_pts = [chosen.coords[0]]
            for k in range(1, len(chosen.coords) - 1):
                p_prev, p_curr, p_next = filtered_pts[-1], chosen.coords[k], chosen.coords[k + 1]
                v1 = (p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
                v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
                len1, len2 = math.hypot(*v1), math.hypot(*v2)
                if len1 > 0 and len2 > 0 and ((v1[0] * v2[0] + v1[1] * v2[1]) / (len1 * len2)) < -0.2:
                    continue
                filtered_pts.append(p_curr)
            filtered_pts.append(chosen.coords[-1])

            ext_len = min(actual_offset * 0.5, max(5.0, actual_offset * 0.5))
            c0, cn = filtered_pts[0], filtered_pts[-1]
            p_ext_start = (c0[0] - ext_len * t_entry[0], c0[1] - ext_len * t_entry[1])
            p_ext_end = (cn[0] + ext_len * t_exit[0], cn[1] + ext_len * t_exit[1])
            raw_bl = LineString([p_ext_start] + filtered_pts + [p_ext_end])
            sm_bl = smooth_polyline_gaussian(raw_bl, actual_smoothing) if actual_smoothing > 0 else raw_bl

            poly = shapely_to_arcpy(sm_bl, actual_sr)
            baseline_fc = "in_memory/corridor_smooth_bl"
            if arcpy.Exists(baseline_fc):
                arcpy.management.Delete(baseline_fc)
            arcpy.management.CreateFeatureclass("in_memory", "corridor_smooth_bl", "POLYLINE", spatial_reference=actual_sr)
            with arcpy.da.InsertCursor(baseline_fc, ["SHAPE@"]) as cur:
                cur.insertRow([poly])
            return baseline_fc

        smoothed_bank_arcpy = "in_memory/smoothed_bank_for_gpd"
        if arcpy.Exists(smoothed_bank_arcpy):
            arcpy.management.Delete(smoothed_bank_arcpy)
        arcpy.cartography.SmoothLine(actual_all_banks, smoothed_bank_arcpy, "PAEK", actual_smoothing)
        bank_geom = [row[0] for row in arcpy.da.SearchCursor(smoothed_bank_arcpy, ["SHAPE@"])][0]
        offset_poly = generate_arcpy_native_offset(bank_geom, actual_offset, actual_smoothing, actual_sr)

        baseline_fc = arcpy.management.CreateFeatureclass("in_memory", "baseline", "POLYLINE", spatial_reference=actual_sr)[0]
        with arcpy.da.InsertCursor(baseline_fc, ["SHAPE@"]) as cursor:
            cursor.insertRow([offset_poly])
        return baseline_fc
    except Exception as e:
        arcpy.AddError(f"Error generating baseline: {e}")
        raise


def create_parallel_transects(baseline_fc, left_fc, spacing, default_length, smoothing_dist, sr):
    """Generates scale-invariant adaptive full-spanning orthogonal transects."""
    arcpy.AddMessage("Step 2/6: Generating adaptive full-spanning orthogonal transects...")
    try:
        import uuid
        uid = str(uuid.uuid4())[:8]
        temp_transects = os.path.join(arcpy.env.scratchFolder, f"transects_{uid}.shp")

        macro_smooth_dist = max(0.0, float(smoothing_dist))
        raw_bl_geoms = [r[0] for r in arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"]) if r[0]]
        if not raw_bl_geoms:
            raise ValueError("Baseline geometry is empty.")

        if GEOPANDAS_AVAILABLE_MAIN and macro_smooth_dist > 0:
            bl_shp = unary_union([shape(g.__geo_interface__) for g in raw_bl_geoms])
            ori_shp = smooth_polyline_gaussian(bl_shp, macro_smooth_dist)
            combined_orientation_geom = shapely_to_arcpy(ori_shp, sr)
        else:
            orientation_baseline_fc = "in_memory/orientation_baseline"
            if arcpy.Exists(orientation_baseline_fc):
                arcpy.management.Delete(orientation_baseline_fc)
            if macro_smooth_dist > 0:
                arcpy.cartography.SmoothLine(baseline_fc, orientation_baseline_fc, "PAEK", f"{macro_smooth_dist} Meters")
                orientation_geoms = [row[0] for row in arcpy.da.SearchCursor(orientation_baseline_fc, ["SHAPE@"])]
            else:
                orientation_geoms = raw_bl_geoms
            parts = arcpy.Array()
            for g in orientation_geoms:
                if g:
                    for part in g:
                        parts.add(part)
            combined_orientation_geom = arcpy.Polyline(parts, sr)

        all_lb_geoms = [r[0] for r in arcpy.da.SearchCursor(left_fc, ["SHAPE@"]) if r[0]] if left_fc else []
        all_transect_geoms = []
        all_stations = []
        step_s = max(1e-3, float(spacing))
        extend_margin = min(100.0, max(1.0, float(default_length) * 0.05))
        max_test_len = max(float(default_length) * 2.0, 1.0)

        for _, row in enumerate(arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"])):
            baseline_geom = row[0]
            if not baseline_geom or baseline_geom.type != "polyline" or baseline_geom.length == 0:
                continue
            bl_len = float(baseline_geom.length)
            span = max(0.5, min(500.0, macro_smooth_dist * 0.15, bl_len * 0.1)) if macro_smooth_dist > 0 else max(0.5, min(step_s, bl_len * 0.05))

            for dist in np.arange(0.0, bl_len, step_s):
                center_point = baseline_geom.positionAlongLine(float(dist))
                query_point = center_point.centroid

                _, near_dist, _, _ = combined_orientation_geom.queryPointAndDistance(query_point)
                p1 = combined_orientation_geom.positionAlongLine(max(0.0, near_dist - span)).centroid
                p2 = combined_orientation_geom.positionAlongLine(min(combined_orientation_geom.length, near_dist + span)).centroid

                tangent_rad = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
                perp_angle_rad = tangent_rad + (math.pi / 2.0)

                test_tip = arcpy.Point(
                    query_point.X + max_test_len * math.cos(perp_angle_rad),
                    query_point.Y + max_test_len * math.sin(perp_angle_rad),
                )
                test_ray = arcpy.Polyline(arcpy.Array([query_point, test_tip]), sr)

                farthest_lb_dist = 0.0
                for lb_g in all_lb_geoms:
                    if not test_ray.disjoint(lb_g):
                        int_geom = test_ray.intersect(lb_g, 1)
                        if int_geom and int_geom.pointCount > 0:
                            for pt_idx in range(int_geom.pointCount):
                                d_hit = test_ray.measureOnLine(int_geom.getPart(pt_idx))
                                if d_hit > farthest_lb_dist:
                                    farthest_lb_dist = d_hit

                actual_length = (farthest_lb_dist + extend_margin) if farthest_lb_dist > 0 else float(default_length)
                end_x = query_point.X + actual_length * math.cos(perp_angle_rad)
                end_y = query_point.Y + actual_length * math.sin(perp_angle_rad)

                transect_line = arcpy.Polyline(arcpy.Array([query_point, arcpy.Point(end_x, end_y)]), sr)
                all_transect_geoms.append(transect_line)
                all_stations.append(float(dist))

        arcpy.management.CopyFeatures(all_transect_geoms, temp_transects)
        arcpy.management.AddField(temp_transects, "TransectID", "LONG")
        arcpy.management.AddField(temp_transects, "Station_m", "DOUBLE")
        with arcpy.da.UpdateCursor(temp_transects, ["TransectID", "Station_m"]) as up_cursor:
            for j, _ in enumerate(up_cursor):
                up_cursor.updateRow([j + 1, all_stations[j] if j < len(all_stations) else 0.0])

        count = int(arcpy.management.GetCount(temp_transects)[0])
        arcpy.AddMessage(f"Generated {count} adaptive full-spanning orthogonal transects.")
        return temp_transects
    except Exception as e:
        arcpy.AddError(f"Error generating transects: {e}")
        raise


def pre_intersection_checks(transects_fc, left_fc, right_fc, date_field):
    arcpy.AddMessage("Step 3/6: Performing pre-intersection checks...")
    transects_sr = arcpy.Describe(transects_fc).spatialReference
    for fc, name in [(left_fc, "Left Bank"), (right_fc, "Right Bank")]:
        if fc:
            sr = arcpy.Describe(fc).spatialReference
            if transects_sr.factoryCode != sr.factoryCode:
                raise ValueError(f"Spatial reference mismatch: Transects and {name} do not have the same WKID.")
            eff_df = _resolve_arcpy_date_field(fc, date_field)
            if eff_df not in [f.name for f in arcpy.ListFields(fc)]:
                raise ValueError(f"Date field '{date_field}' not found in {name}.")
    arcpy.AddMessage("  - Pre-flight checks passed.")


def calculate_intersections(transects, banks, date_field, sr):
    try:
        arcpy.env.overwriteOutput = True
        bank_name = arcpy.ValidateTableName(os.path.basename(str(banks)), arcpy.env.scratchGDB)
        scratch_gdb = arcpy.env.scratchGDB
        uid = f"{os.getpid()}_{int(time.time() * 1000) % 1000000}"

        clean_transects_template_path = os.path.join(scratch_gdb, f"clean_transects_template_{bank_name}_{uid}")
        clean_banks_template_path = os.path.join(scratch_gdb, f"clean_banks_template_{bank_name}_{uid}")
        pure_2d_transects = os.path.join(scratch_gdb, f"pure_2d_transects_{bank_name}_{uid}")
        pure_2d_banks = os.path.join(scratch_gdb, f"pure_2d_banks_{bank_name}_{uid}")
        sanitized_banks = os.path.join(scratch_gdb, f"sanitized_banks_{bank_name}_{uid}")
        intersections_temp_fc = os.path.join(scratch_gdb, f"intersections_{bank_name}_{uid}")

        for fc_path in (
            clean_transects_template_path,
            clean_banks_template_path,
            pure_2d_transects,
            pure_2d_banks,
            sanitized_banks,
            intersections_temp_fc,
        ):
            if arcpy.Exists(fc_path):
                try:
                    arcpy.management.Delete(fc_path)
                except Exception:
                    pass

        clean_transects_template = arcpy.management.CreateFeatureclass(
            scratch_gdb, f"clean_transects_template_{bank_name}_{uid}", "POLYLINE",
            template=transects, spatial_reference=sr, has_m="DISABLED", has_z="DISABLED"
        )[0]
        clean_banks_template = arcpy.management.CreateFeatureclass(
            scratch_gdb, f"clean_banks_template_{bank_name}_{uid}", "POLYLINE",
            template=banks, spatial_reference=sr, has_m="DISABLED", has_z="DISABLED"
        )[0]

        arcpy.management.CopyFeatures(clean_transects_template, pure_2d_transects)
        arcpy.management.CopyFeatures(clean_banks_template, pure_2d_banks)
        arcpy.management.Append(transects, pure_2d_transects, "NO_TEST")
        arcpy.management.Append(banks, pure_2d_banks, "NO_TEST")
        arcpy.management.MultipartToSinglepart(pure_2d_banks, sanitized_banks)

        arcpy.analysis.Intersect([pure_2d_transects, sanitized_banks], intersections_temp_fc, "ALL", "0.001 Meters", "POINT")
        count = int(arcpy.management.GetCount(intersections_temp_fc)[0])
        arcpy.AddMessage(f"Found {count} intersection points for '{bank_name}'.")
        return intersections_temp_fc if count > 0 else None
    except Exception as e:
        arcpy.AddError(f"Intersection error for {os.path.basename(str(banks))}: {e}")
        return None


def calculate_and_write_statistics(
    output_fc,
    left_intersects_fc,
    right_intersects_fc,
    date_field,
    baseline_geom,
    *,
    default_uncy_m=10.0,
    multi_hit_policy="continuity",
):
    try:
        if not left_intersects_fc and not right_intersects_fc:
            arcpy.AddWarning("Warning: No valid intersections were found. No statistics will be calculated.")
            return

        from scipy.stats import linregress
        arcpy.AddMessage("Step 5/6: Calculating and writing statistics...")

        transect_rays = {}
        sorted_tids = []
        with arcpy.da.SearchCursor(output_fc, ["TransectID", "SHAPE@"]) as cur:
            for tid, tg in cur:
                if tid is None or tg is None:
                    continue
                tid_int = int(tid)
                sorted_tids.append(tid_int)
                fp, lp = tg.firstPoint, tg.lastPoint
                tlen = math.hypot(lp.X - fp.X, lp.Y - fp.Y) or 1.0
                transect_rays[tid_int] = (fp.X, fp.Y, (lp.X - fp.X) / tlen, (lp.Y - fp.Y) / tlen)
        sorted_tids = sorted(set(sorted_tids))

        raw_hit_items = []
        unique_dates = set()

        def collect_hits(intersects_fc, side_char):
            all_fields = [f.name for f in arcpy.ListFields(intersects_fc)]
            t_id_field = next((f for f in all_fields if f.lower() == "transectid"), None) or next(
                (f for f in all_fields if "transectid" in f.lower()), None
            )
            eff_df = _resolve_arcpy_date_field(intersects_fc, date_field)
            d_field = next((f for f in all_fields if f.lower() == eff_df.lower()), None) or next(
                (f for f in all_fields if eff_df.lower() in f.lower()), None
            )
            u_field = next((f for f in all_fields if f.lower() in ("uncy_m", "uncertainty", "uncy", "dsas_uncy")), None)
            if not t_id_field or not d_field:
                raise RuntimeError(f"Missing TransectID or {date_field} in {intersects_fc}")

            cols = [t_id_field, d_field, "SHAPE@"]
            if u_field:
                cols.append(u_field)
            with arcpy.da.SearchCursor(intersects_fc, cols) as cursor:
                for row in cursor:
                    tid_v, date_val, geom = row[0], row[1], row[2]
                    uncy_val = float(row[3]) if (u_field and row[3] is not None) else float(default_uncy_m)
                    py_date = parse_date_field(date_val)
                    if py_date and tid_v is not None and geom is not None:
                        tid_int = int(tid_v)
                        unique_dates.add(py_date)
                        pt = geom.firstPoint if hasattr(geom, "firstPoint") else geom.centroid
                        if tid_int in transect_rays:
                            ox, oy, ux, uy = transect_rays[tid_int]
                            ray_dist = (pt.X - ox) * ux + (pt.Y - oy) * uy
                        else:
                            ray_dist = float(geom.distanceTo(baseline_geom))
                        raw_hit_items.append({
                            "tid": tid_int,
                            "date": py_date,
                            "orig_date": py_date,
                            "side": side_char,
                            "dist": float(ray_dist),
                            "point": geom,
                            "uncy": uncy_val,
                        })

        if left_intersects_fc:
            collect_hits(left_intersects_fc, "L")
        if right_intersects_fc:
            collect_hits(right_intersects_fc, "R")

        date_map, _, _ = _pair_complementary_bank_dates(raw_hit_items, tolerance_days=30)
        for item in raw_hit_items:
            item["date"] = date_map.get(item["date"], item["date"])
        unique_dates = {item["date"] for item in raw_hit_items}

        resolved = _disambiguate_bank_hits(raw_hit_items, sorted_tids=sorted_tids, policy=multi_hit_policy)
        all_intersects = defaultdict(lambda: defaultdict(dict))
        for (tid_int, d_obj, side_char), item in resolved.items():
            all_intersects[tid_int][d_obj][side_char] = {
                "point": item["point"],
                "uncy": item["uncy"],
                "orig_date": item.get("orig_date", d_obj),
            }

        sorted_dates = sorted(unique_dates)
        sorted_years = sorted({d.year for d in sorted_dates})
        years_unique = len(sorted_dates) == len(sorted_years)

        def _date_tag(d):
            return str(d.year) if years_unique else d.strftime("%Y%m%d")

        min_tag = _date_tag(sorted_dates[0]) if sorted_dates else None
        max_tag = _date_tag(sorted_dates[-1]) if sorted_dates else None
        nbm_l_field = f"NBM_{min_tag}_{max_tag}_L_m" if min_tag and max_tag else "NBM_L_m"
        nbm_r_field = f"NBM_{min_tag}_{max_tag}_R_m" if min_tag and max_tag else "NBM_R_m"

        existing_flds = {f.name for f in arcpy.ListFields(output_fc)}
        def _ensure_double(name):
            if name not in existing_flds:
                arcpy.management.AddField(output_fc, name, "DOUBLE")
                existing_flds.add(name)

        if left_intersects_fc:
            for fld in (nbm_l_field, "EPR_L_m_yr", "LRR_L_m_yr", "LRR_L_R2", "WLR_L_m_yr", "WLR_L_R2", "WLR_L_SE"):
                _ensure_double(fld)
        if right_intersects_fc:
            for fld in (nbm_r_field, "EPR_R_m_yr", "LRR_R_m_yr", "LRR_R_R2", "WLR_R_m_yr", "WLR_R_R2", "WLR_R_SE"):
                _ensure_double(fld)
        for d in sorted_dates:
            _ensure_double(f"Width_{_date_tag(d)}_m")
        _ensure_double("Mean_Width_m")
        _ensure_double("Mean_Uncy_m")

        update_fields = ["TransectID"] + [
            f.name for f in arcpy.ListFields(output_fc)
            if f.name.startswith(("NBM", "EPR", "LRR", "WLR", "Width", "Mean_Width", "Mean_Uncy"))
        ]
        with arcpy.da.UpdateCursor(output_fc, update_fields) as cursor:
            for row in cursor:
                tid = row[0]
                transect_intersects = all_intersects.get(tid)
                if not transect_intersects:
                    continue

                left_rate_data = [{"date": p["L"]["orig_date"], "point": p["L"]["point"], "uncy": p["L"]["uncy"]} for d, p in transect_intersects.items() if "L" in p]
                right_rate_data = [{"date": p["R"]["orig_date"], "point": p["R"]["point"], "uncy": p["R"]["uncy"]} for d, p in transect_intersects.items() if "R" in p]

                if left_rate_data:
                    process_bank_rates(row, left_rate_data, "L", update_fields, linregress, baseline_geom, nbm_l_field)
                if right_rate_data:
                    process_bank_rates(row, right_rate_data, "R", update_fields, linregress, baseline_geom, nbm_r_field)

                widths_row = []
                uncies_row = []
                for d in sorted_dates:
                    d_data = transect_intersects.get(d)
                    if d_data:
                        if "L" in d_data:
                            uncies_row.append(float(d_data["L"]["uncy"]))
                        if "R" in d_data:
                            uncies_row.append(float(d_data["R"]["uncy"]))
                        if "L" in d_data and "R" in d_data:
                            width = d_data["L"]["point"].distanceTo(d_data["R"]["point"])
                            row[update_fields.index(f"Width_{_date_tag(d)}_m")] = width
                            widths_row.append(width)
                if widths_row and "Mean_Width_m" in update_fields:
                    row[update_fields.index("Mean_Width_m")] = float(np.mean(widths_row))
                if uncies_row and "Mean_Uncy_m" in update_fields:
                    row[update_fields.index("Mean_Uncy_m")] = float(np.mean(uncies_row))

                cursor.updateRow(row)

        arcpy.AddMessage("Step 6/6: Analysis complete.")
    except ImportError:
        arcpy.AddError("'scipy' is required for LRR calculation.")
        raise
    except Exception as e:
        arcpy.AddError(f"Error calculating statistics: {e}")
        raise


def process_bank_rates(row, intersections, bank_suffix, fields, linregress, baseline_geom, nbm_field_name):
    if len(intersections) < 2:
        return

    all_distances = [
        {"date": item["date"], "distance": item["point"].distanceTo(baseline_geom), "uncy": float(item.get("uncy", 10.0))}
        for item in intersections
    ]
    all_distances.sort(key=lambda x: x["date"])
    oldest, newest = all_distances[0], all_distances[-1]

    nbm = newest["distance"] - oldest["distance"]
    if bank_suffix == "L":
        nbm = -nbm
    if nbm_field_name in fields:
        row[fields.index(nbm_field_name)] = nbm

    time_delta = (newest["date"] - oldest["date"]).days / 365.25
    if time_delta > 0 and f"EPR_{bank_suffix}_m_yr" in fields:
        row[fields.index(f"EPR_{bank_suffix}_m_yr")] = nbm / time_delta

    d_0 = oldest["date"]
    t_years = [(d["date"] - d_0).days / 365.25 for d in all_distances]
    distances = [d["distance"] for d in all_distances]
    uncies = [max(0.1, float(d["uncy"])) for d in all_distances]

    try:
        slope, _, r_val, _, _ = linregress(t_years, distances)
        lrr = float(slope)
        if bank_suffix == "L":
            lrr = -lrr
        if f"LRR_{bank_suffix}_m_yr" in fields:
            row[fields.index(f"LRR_{bank_suffix}_m_yr")] = lrr
        if f"LRR_{bank_suffix}_R2" in fields:
            row[fields.index(f"LRR_{bank_suffix}_R2")] = float(r_val ** 2)
    except Exception:
        pass

    try:
        weights = [1.0 / (u * u) for u in uncies]
        w_sum = sum(weights)
        x_w = sum(w * x for w, x in zip(weights, t_years)) / w_sum
        y_w = sum(w * y for w, y in zip(weights, distances)) / w_sum
        ss_xx_w = sum(w * (x - x_w) ** 2 for w, x in zip(weights, t_years))
        ss_xy_w = sum(w * (x - x_w) * (y - y_w) for w, x, y in zip(weights, t_years, distances))
        if ss_xx_w > 1e-12:
            w_slope = ss_xy_w / ss_xx_w
            w_intercept = y_w - w_slope * x_w
            wlr = w_slope
            if bank_suffix == "L":
                wlr = -wlr
            ss_tot_w = sum(w * (y - y_w) ** 2 for w, y in zip(weights, distances))
            ss_res_w = sum(w * (y - (w_intercept + w_slope * x)) ** 2 for w, x, y in zip(weights, t_years, distances))
            wlr_r2 = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-12 else 1.0
            n_pts = len(t_years)
            if n_pts > 2:
                s2_w = ss_res_w / (n_pts - 2)
                wlr_se = math.sqrt(max(0.0, s2_w / ss_xx_w))
            else:
                dt_yrs = abs(t_years[1] - t_years[0])
                wlr_se = math.hypot(uncies[0], uncies[1]) / max(1.0 / 365.25, dt_yrs)
            if f"WLR_{bank_suffix}_m_yr" in fields:
                row[fields.index(f"WLR_{bank_suffix}_m_yr")] = float(wlr)
            if f"WLR_{bank_suffix}_R2" in fields:
                row[fields.index(f"WLR_{bank_suffix}_R2")] = float(wlr_r2)
            if f"WLR_{bank_suffix}_SE" in fields:
                row[fields.index(f"WLR_{bank_suffix}_SE")] = float(wlr_se)
    except Exception:
        pass


def main(
    left_fc=None,
    right_fc=None,
    date_field=None,
    spacing=None,
    output_baseline_fc=None,
    output_fc=None,
    output_intersections_fc=None,
    *,
    offset_w_mult=1.35,
    baseline_smooth_w_mult=4.0,
    length_w_p95_mult=1.45,
    length_margin_w_mult=0.50,
    transect_smooth_w_mult=15.0,
    baseline_offset_m=None,
    baseline_smoothing_m=None,
    transect_length_m=None,
    transect_smoothing_m=None,
    default_uncy_m=10.0,
    auto_orient_banks=True,
    multi_hit_policy="continuity",
):
    temp_data_to_clean = []
    try:
        def get_catalog_path(fc):
            if not fc:
                return None
            try:
                return arcpy.Describe(fc).catalogPath
            except Exception:
                return fc

        if left_fc is None:
            left_fc = arcpy.GetParameterAsText(0)
        if right_fc is None:
            right_fc = arcpy.GetParameterAsText(1)
        if date_field is None:
            date_field = arcpy.GetParameterAsText(2)
        if spacing is None:
            spacing = arcpy.GetParameterAsText(3)
        if output_baseline_fc is None:
            output_baseline_fc = arcpy.GetParameterAsText(4)
        if output_fc is None:
            output_fc = arcpy.GetParameterAsText(5)
        if output_intersections_fc is None:
            output_intersections_fc = arcpy.GetParameterAsText(6)

        for fc in (left_fc, right_fc):
            if fc:
                try:
                    arcpy.management.SelectLayerByAttribute(fc, "CLEAR_SELECTION")
                except Exception:
                    pass

        left_fc = get_catalog_path(left_fc)
        right_fc = get_catalog_path(right_fc)
        output_baseline_fc = output_baseline_fc or None
        output_fc = output_fc or None
        output_intersections_fc = output_intersections_fc or None

        primary_input = right_fc if right_fc else left_fc
        if not primary_input:
            raise ValueError("At least one input bank must be provided.")

        desc = arcpy.Describe(primary_input)
        sr_raw = desc.spatialReference
        sr = arcpy.SpatialReference(sr_raw.factoryCode)
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS) "
                "(e.g., UTM) to calculate accurate linear distances."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")

        if _is_web_mercator_sr(sr):
            utm_sr, utm_epsg = _auto_utm_sr_from_fc(primary_input)
            arcpy.AddWarning(
                f"Input banklines are in EPSG:3857 (Web Mercator); auto-reprojecting internally to "
                f"local UTM EPSG:{utm_epsg} for distortion-free metric calculations."
            )
            if right_fc:
                r_utm = "in_memory/right_bank_utm"
                if arcpy.Exists(r_utm):
                    arcpy.management.Delete(r_utm)
                arcpy.management.Project(right_fc, r_utm, utm_sr)
                right_fc = r_utm
                temp_data_to_clean.append(r_utm)
            if left_fc:
                l_utm = "in_memory/left_bank_utm"
                if arcpy.Exists(l_utm):
                    arcpy.management.Delete(l_utm)
                arcpy.management.Project(left_fc, l_utm, utm_sr)
                left_fc = l_utm
                temp_data_to_clean.append(l_utm)
            sr = utm_sr

        arcpy.env.outputCoordinateSystem = sr
        arcpy.env.outputZFlag = "Disabled"
        arcpy.env.outputMFlag = "Disabled"
        arcpy.env.XYDomain = "-10000000 -10000000 20000000 20000000"
        arcpy.env.XYTolerance = "0.001"
        arcpy.env.XYResolution = "0.0001"
        arcpy.env.extent = None
        arcpy.env.overwriteOutput = True
        arcpy.env.parallelProcessingFactor = "100%"

        if not right_fc:
            raise ValueError("Right Bank is required for automatic baseline.")
        if not date_field:
            raise ValueError("Date Field must be provided.")

        if auto_orient_banks and left_fc:
            left_fc, right_fc = enforce_upstream_to_downstream_banks_arcpy(left_fc, right_fc, date_field, sr)

        opt_morph = auto_detect_optimal_morphometry(
            left_fc,
            right_fc,
            date_field,
            sr,
            offset_w_mult=offset_w_mult,
            baseline_smooth_w_mult=baseline_smooth_w_mult,
            length_w_p95_mult=length_w_p95_mult,
            length_margin_w_mult=length_margin_w_mult,
            transect_smooth_w_mult=transect_smooth_w_mult,
            baseline_offset_m=baseline_offset_m,
            baseline_smoothing_m=baseline_smoothing_m,
            transect_length_m=transect_length_m,
            transect_smoothing_m=transect_smoothing_m,
        )
        offset = opt_morph["offset"]
        b_smooth = opt_morph["b_smooth"]
        length = opt_morph["length"]
        t_smooth = opt_morph["t_smooth"]

        if spacing is None or str(spacing).strip().lower() == "auto":
            spacing_val = max(1.0, round(opt_morph["w_mean"] * 0.5, 2))
        else:
            spacing_val = parse_linear_unit(spacing, default_val=100.0)

        most_recent_bank = get_most_recent_bank(right_fc, date_field)
        temp_data_to_clean.append(most_recent_bank)

        baseline_fc = generate_geopandas_baseline(right_fc, most_recent_bank, offset, b_smooth, sr, left_fc=left_fc)
        temp_data_to_clean.append(baseline_fc)
        if output_baseline_fc:
            arcpy.management.CopyFeatures(baseline_fc, output_baseline_fc)
            arcpy.AddMessage(f"Generated baseline saved to: {output_baseline_fc}")

        transects_fc_temp = create_parallel_transects(baseline_fc, left_fc, spacing_val, length, t_smooth, sr)
        arcpy.management.CopyFeatures(transects_fc_temp, output_fc)
        transects_fc = output_fc

        existing_fields = {f.name.lower(): f.name for f in arcpy.ListFields(transects_fc)}
        if "transectid" in existing_fields:
            actual_name = existing_fields["transectid"]
            if actual_name != "TransectID":
                arcpy.management.AlterField(transects_fc, actual_name, "TransectID", "TransectID")
        else:
            raise RuntimeError(f"TransectID field is missing from generated transects. Fields found: {list(existing_fields.values())}")

        pre_intersection_checks(transects_fc, left_fc, right_fc, date_field)

        arcpy.AddMessage("Step 4/6: Calculating intersections...")
        arcpy.management.Dissolve(baseline_fc, "in_memory/dissolved_baseline")
        baseline_geom = [row[0] for row in arcpy.da.SearchCursor("in_memory/dissolved_baseline", ["SHAPE@"])][0]

        left_intersects_fc = calculate_intersections(transects_fc, left_fc, date_field, sr) if left_fc else None
        right_intersects_fc = calculate_intersections(transects_fc, right_fc, date_field, sr) if right_fc else None

        if left_intersects_fc:
            arcpy.management.AddField(left_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(left_intersects_fc, "Bank_Side", "'Left'", "PYTHON3")
            temp_data_to_clean.append(left_intersects_fc)
        if right_intersects_fc:
            arcpy.management.AddField(right_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(right_intersects_fc, "Bank_Side", "'Right'", "PYTHON3")
            temp_data_to_clean.append(right_intersects_fc)

        def get_distinct_dates(fc, df):
            if not fc:
                return set()
            eff_df = _resolve_arcpy_date_field(fc, df)
            dts = set()
            with arcpy.da.SearchCursor(fc, [eff_df]) as c:
                for r in c:
                    d = parse_date_field(r[0])
                    if d:
                        dts.add(d)
            return dts

        required_left_dates = get_distinct_dates(left_fc, date_field)
        required_right_dates = get_distinct_dates(right_fc, date_field)

        transect_hits = defaultdict(lambda: {"L": set(), "R": set()})
        if left_intersects_fc:
            li_df = _resolve_arcpy_date_field(left_intersects_fc, date_field)
            with arcpy.da.SearchCursor(left_intersects_fc, ["TransectID", li_df]) as cur:
                for tid, d_val in cur:
                    d = parse_date_field(d_val)
                    if d:
                        transect_hits[tid]["L"].add(d)
        if right_intersects_fc:
            ri_df = _resolve_arcpy_date_field(right_intersects_fc, date_field)
            with arcpy.da.SearchCursor(right_intersects_fc, ["TransectID", ri_df]) as cur:
                for tid, d_val in cur:
                    d = parse_date_field(d_val)
                    if d:
                        transect_hits[tid]["R"].add(d)

        all_candidate_geoms = {row[0]: row[1] for row in arcpy.da.SearchCursor(transects_fc, ["TransectID", "SHAPE@"])}
        full_coverage_tids = []
        for tid in sorted(all_candidate_geoms.keys()):
            l_ok = (len(transect_hits[tid]["L"]) >= len(required_left_dates)) if required_left_dates else True
            r_ok = (len(transect_hits[tid]["R"]) >= len(required_right_dates)) if required_right_dates else True
            if l_ok and r_ok:
                full_coverage_tids.append(tid)

        # Spatial grid bucket pruning avoids O(N^2) g1.crosses(g2) checks
        conflict_adj = defaultdict(set)
        extents = {}
        lens = []
        for tid in full_coverage_tids:
            g = all_candidate_geoms[tid]
            ext = g.extent
            extents[tid] = (ext.XMin, ext.YMin, ext.XMax, ext.YMax)
            lens.append(max(ext.XMax - ext.XMin, ext.YMax - ext.YMin))
        cell_size = max(1.0, float(np.median(lens)) * 1.5) if lens else 100.0
        grid = defaultdict(list)
        for tid in full_coverage_tids:
            xmin, ymin, xmax, ymax = extents[tid]
            gx0, gx1 = int(math.floor(xmin / cell_size)), int(math.floor(xmax / cell_size))
            gy0, gy1 = int(math.floor(ymin / cell_size)), int(math.floor(ymax / cell_size))
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    grid[(gx, gy)].append(tid)

        tested_pairs = set()
        for bucket in grid.values():
            bn = len(bucket)
            if bn < 2:
                continue
            for bi in range(bn):
                t1 = bucket[bi]
                x10, y10, x11, y11 = extents[t1]
                g1 = all_candidate_geoms[t1]
                for bj in range(bi + 1, bn):
                    t2 = bucket[bj]
                    pair_key = (t1, t2) if t1 < t2 else (t2, t1)
                    if pair_key in tested_pairs:
                        continue
                    tested_pairs.add(pair_key)
                    x20, y20, x21, y21 = extents[t2]
                    if x11 < x20 or x21 < x10 or y11 < y20 or y21 < y10:
                        continue
                    g2 = all_candidate_geoms[t2]
                    if g1.crosses(g2) or g1.overlaps(g2):
                        conflict_adj[t1].add(t2)
                        conflict_adj[t2].add(t1)

        surviving_tids = set(full_coverage_tids)
        while True:
            active_conflicts = {k: len(conflict_adj[k] & surviving_tids) for k in surviving_tids if conflict_adj[k] & surviving_tids}
            if not active_conflicts:
                break
            worst_tid = max(active_conflicts, key=active_conflicts.get)
            surviving_tids.remove(worst_tid)

        final_tids = sorted(list(surviving_tids))
        if not final_tids:
            raise ValueError("No transects met the full bankline coverage and non-crossing criteria.")

        old_to_new_tid = {old_tid: (idx + 1) for idx, old_tid in enumerate(final_tids)}

        with arcpy.da.UpdateCursor(output_fc, ["TransectID"]) as cur:
            for row in cur:
                old_id = row[0]
                if old_id in old_to_new_tid:
                    row[0] = old_to_new_tid[old_id]
                    cur.updateRow(row)
                else:
                    cur.deleteRow()

        def filter_and_remap_intersects(intersects_fc):
            if not intersects_fc:
                return
            with arcpy.da.UpdateCursor(intersects_fc, ["TransectID"]) as cur:
                for row in cur:
                    old_id = row[0]
                    if old_id in old_to_new_tid:
                        row[0] = old_to_new_tid[old_id]
                        cur.updateRow(row)
                    else:
                        cur.deleteRow()

        filter_and_remap_intersects(left_intersects_fc)
        filter_and_remap_intersects(right_intersects_fc)

        if output_intersections_fc:
            temp_intersects_to_merge = [fc for fc in [left_intersects_fc, right_intersects_fc] if fc]
            if temp_intersects_to_merge:
                field_mappings = arcpy.FieldMappings()
                output_fields = {"TransectID": "LONG", date_field: "DATE", "Bank_Side": "TEXT"}
                # Preserve uncertainty field if present on any intersects layer
                for temp_fc in temp_intersects_to_merge:
                    for f in arcpy.ListFields(temp_fc):
                        if f.name.lower() in ("uncy_m", "uncertainty", "uncy", "dsas_uncy"):
                            output_fields[f.name] = "DOUBLE"
                            break

                for out_name, out_type in output_fields.items():
                    fm = arcpy.FieldMap()
                    found_any = False
                    for temp_fc in temp_intersects_to_merge:
                        if out_name in [f.name for f in arcpy.ListFields(temp_fc)]:
                            fm.addInputField(temp_fc, out_name)
                            found_any = True
                    if found_any:
                        new_field = fm.outputField
                        new_field.name = out_name
                        new_field.aliasName = out_name.replace("_", " ")
                        new_field.type = out_type
                        fm.outputField = new_field
                        field_mappings.addFieldMap(fm)

                arcpy.management.Merge(temp_intersects_to_merge, output_intersections_fc, field_mappings)

        calculate_and_write_statistics(
            transects_fc,
            left_intersects_fc,
            right_intersects_fc,
            date_field,
            baseline_geom,
            default_uncy_m=default_uncy_m,
            multi_hit_policy=multi_hit_policy,
        )
        arcpy.AddMessage("Analysis complete.")
    except Exception as e:
        arcpy.AddError(str(e))
        raise
    finally:
        arcpy.Delete_management("memory")
        arcpy.Delete_management("in_memory")
        for item in temp_data_to_clean:
            if arcpy.Exists(item):
                arcpy.management.Delete(item)


run_river_analysis = main

if __name__ == "__main__":
    main()
