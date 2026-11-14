import os
import sys
import csv
import math
import arcpy
from shapely.geometry import LineString, Point
from pyproj import Transformer

sys.path.insert(0, os.path.join(r"c:\Attic\Projects\Spatial\RiverAnalysisTool", "scripts"))
from RiverBodyExtractor import prune_dimensionless_confluence_loops, prune_hairpin_loops

arcpy.env.overwriteOutput = True

WORKSPACE_DIR = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
GDB_CURRENT = os.path.join(WORKSPACE_DIR, "Ganga_Current_Banklines.gdb")
GDB_GANGA = os.path.join(WORKSPACE_DIR, "Ganga.gdb")
OUT_TABLES_DIR = os.path.join(WORKSPACE_DIR, "outputs", "tables")
ARTIFACT_DIR = r"C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d"

os.makedirs(OUT_TABLES_DIR, exist_ok=True)

to_wgs = Transformer.from_crs(3857, 4326, always_xy=True)
to_3857 = Transformer.from_crs(4326, 3857, always_xy=True)
to_utm44 = Transformer.from_crs(3857, 32644, always_xy=True)
to_utm45 = Transformer.from_crs(3857, 32645, always_xy=True)

def utm_length_km(coords_3857):
    if not coords_3857 or len(coords_3857) < 2:
        return 0.0
    mid_pt = coords_3857[len(coords_3857) // 2]
    lon_mid, _ = to_wgs.transform(mid_pt[0], mid_pt[1])
    trans = to_utm44 if lon_mid < 84.0 else to_utm45
    utm_pts = [trans.transform(x, y) for x, y in coords_3857]
    total_m = 0.0
    for i in range(len(utm_pts) - 1):
        dx = utm_pts[i+1][0] - utm_pts[i][0]
        dy = utm_pts[i+1][1] - utm_pts[i][1]
        total_m += math.hypot(dx, dy)
    return total_m / 1000.0

def load_shapely_line(fc_path, oid=None):
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for row in cur:
            if oid is None or row[0] == oid:
                geom = row[1]
                parts = []
                for part in geom:
                    pts = [(p.X, p.Y) for p in part if p]
                    if len(pts) >= 2:
                        parts.append(pts)
                if not parts:
                    return None
                # Return longest part if single-part expected, plus all parts
                parts_sorted = sorted(parts, key=lambda p: LineString(p).length, reverse=True)
                return parts_sorted[0], parts
    return None, []

# 1. Load Centerline and establish exact 1,770.80 km ground station scale
cl_path = os.path.join(GDB_GANGA, "Ganga_Centerline_Simplified")
cl_coords, _ = load_shapely_line(cl_path)
cl_line = LineString(cl_coords)
TOTAL_WM_KM = cl_line.length / 1000.0
TOTAL_GROUND_KM = 1770.80
SCALE_GROUND = TOTAL_GROUND_KM / TOTAL_WM_KM

def wm_pt_to_ground_stn(x, y):
    return (cl_line.project(Point(x, y)) / 1000.0) * SCALE_GROUND

def ground_stn_to_lonlat(stn_ground_km):
    wm_dist = (stn_ground_km / SCALE_GROUND) * 1000.0
    wm_dist = max(0.0, min(cl_line.length, wm_dist))
    pt = cl_line.interpolate(wm_dist)
    return to_wgs.transform(pt.x, pt.y)

print(f"Centerline loaded: WM={TOTAL_WM_KM:.4f} km, Ground={TOTAL_GROUND_KM:.2f} km, Scale={SCALE_GROUND:.6f}")

# 2. Check existence of Stage4_v1_8 across all GDBs
stage4_exists = arcpy.Exists(os.path.join(GDB_CURRENT, "Ganga_2022_Left_Bank_Stage4_v1_8")) or \
                arcpy.Exists(os.path.join(GDB_CURRENT, "Ganga_2022_Right_Bank_Stage4_v1_8"))
print(f"Stage4_v1_8 exists in GDB: {stage4_exists}")

# 3. Load Source Layers
up_l_coords, _ = load_shapely_line(os.path.join(GDB_CURRENT, "Ganga_2022_Left_Bank_Upstream_v1_8"))
up_r_coords, _ = load_shapely_line(os.path.join(GDB_CURRENT, "Ganga_2022_Right_Bank_Upstream_v1_8"))

s3_l_coords, _ = load_shapely_line(os.path.join(GDB_CURRENT, "Ganga_2022_Left_Bank_Stage3"))
s3_r_coords, _ = load_shapely_line(os.path.join(GDB_CURRENT, "Ganga_2022_Right_Bank_Stage3"))

_, oct15_l_parts = load_shapely_line(os.path.join(GDB_GANGA, "Annual_Left_Banks_Backup_Original"), oid=2)
_, oct15_r_parts = load_shapely_line(os.path.join(GDB_GANGA, "Annual_Right_Banks_Backup_Original"), oid=2)
oct15_l_coords = [pt for part in oct15_l_parts for pt in part]
oct15_r_coords = [pt for part in oct15_r_parts for pt in part]

# User-checked window station bounds (ground km) on Stage3:
# Left Bank user-checked windows:
# - Win 4 / Case 5: Budaun-Kasganj Left Bank (78.9770E, 27.8400N) -> ~Stn 350.0 to 362.0 km ground
# - Case 2: Chapra-Revelganj Left Bank (84.6335E, 25.7799N) -> ~Stn 1192.0 to 1208.0 km ground
# Right Bank user-checked windows:
# - Case 1: Mirzapur-Sirsa Right Bank (82.0561E, 25.2562N) -> ~Stn 858.0 to 872.0 km ground
# - Case 3: Danapur-Arrah Right Bank (84.7364E, 25.6983N) -> ~Stn 1205.0 to 1220.0 km ground
# - Case 4: Patna Digha Right Bank (85.0261E, 25.6392N) -> ~Stn 1236.0 to 1248.0 km ground

def get_center_stn(lon, lat):
    x, y = to_3857.transform(lon, lat)
    return wm_pt_to_ground_stn(x, y)

stn_budaun = get_center_stn(78.9770, 27.8400)
stn_chapra = get_center_stn(84.6335, 25.7799)
stn_mirzapur = get_center_stn(82.0561, 25.2562)
stn_danapur = get_center_stn(84.7364, 25.6983)
stn_patna = get_center_stn(85.0261, 25.6392)

print(f"Flagged Case Center Ground Stations (km):")
print(f"  Case 5 / Win 4 Budaun-Kasganj LB : {stn_budaun:.2f} km")
print(f"  Case 2 Chapra-Revelganj LB       : {stn_chapra:.2f} km")
print(f"  Case 1 Mirzapur-Sirsa RB         : {stn_mirzapur:.2f} km")
print(f"  Case 3 Danapur-Arrah RB          : {stn_danapur:.2f} km")
print(f"  Case 4 Patna Digha RB            : {stn_patna:.2f} km")

USER_CHECKED_LB = [
    (stn_budaun - 6.0, stn_budaun + 6.0, "User-checked Win 4 (Budaun-Kasganj LB): inner chute cut in Stage3 (remediated)"),
    (stn_chapra - 6.0, stn_chapra + 6.0, "User-checked Case 2 (Chapra-Revelganj LB): remediated (Ghaghara off-channel loop severed)"),
]

USER_CHECKED_RB = [
    (stn_mirzapur - 6.0, stn_mirzapur + 6.0, "User-checked Case 1 (Mirzapur-Sirsa RB): remediated (off-channel excursion severed)"),
    (stn_danapur - 6.0, stn_danapur + 6.0, "User-checked Case 3 (Danapur-Arrah RB): remediated (Sone intrusion severed)"),
    (stn_patna - 6.0, stn_patna + 6.0, "User-checked Case 4 (Patna Digha RB): remediated (urban drainage hook severed)"),
]

def split_stage3_by_checked_windows(coords, checked_windows, s_min_total, s_max_total):
    """
    Splits Stage3 vertex list into contiguous vertex sub-lists (sharing boundary vertices so zero gaps/chords are introduced)
    according to whether vertices fall inside user-checked windows or unreviewed stretches.
    """
    stns = [wm_pt_to_ground_stn(x, y) for x, y in coords]
    # Find index ranges for each checked window
    # Since banklines progress downstream monotonically at the window scale, find first and last vertex in [w_start, w_end]
    win_idx_ranges = []
    for w_start, w_end, note in checked_windows:
        inside_indices = [i for i, s in enumerate(stns) if w_start <= s <= w_end]
        if inside_indices:
            i0 = min(inside_indices)
            i1 = max(inside_indices)
            win_idx_ranges.append((i0, i1, w_start, w_end, note))
    win_idx_ranges.sort(key=lambda x: x[0])

    segments = []
    curr_idx = 0
    curr_stn = s_min_total
    for i0, i1, w_start, w_end, note in win_idx_ranges:
        if i0 > curr_idx:
            seg_coords = coords[curr_idx:i0+1]
            s_to = stns[i0]
            segments.append({
                "coords": seg_coords,
                "stn_from": curr_stn,
                "stn_to": s_to,
                "review": "unreviewed",
                "is_synthetic": 0,
                "notes": "Stage3 active-belt boundary (unreviewed outside inspected windows)"
            })
            curr_stn = s_to
        seg_coords = coords[i0:i1+1]
        s_to = stns[i1]
        segments.append({
            "coords": seg_coords,
            "stn_from": curr_stn,
            "stn_to": s_to,
            "review": "user-checked",
            "is_synthetic": 0,
            "notes": note
        })
        curr_stn = s_to
        curr_idx = i1

    if curr_idx < len(coords) - 1:
        seg_coords = coords[curr_idx:]
        segments.append({
            "coords": seg_coords,
            "stn_from": curr_stn,
            "stn_to": s_max_total,
            "review": "unreviewed",
            "is_synthetic": 0,
            "notes": "Stage3 active-belt boundary (unreviewed outside inspected windows)"
        })
    return segments

def slice_oct15_in_gap(oct15_coords, stn_min, stn_max, guide_line=None, opp_line=None):
    """
    Extracts contiguous vertex sequences of Oct 15 (OID 2, Year 2022) whose station falls inside [stn_min, stn_max].
    Applies systematic tentacle pruning if guide_line is provided, with no stitching chords to adjacent sources.
    """
    pts = [pt for pt in oct15_coords if stn_min <= wm_pt_to_ground_stn(pt[0], pt[1]) <= stn_max]
    if guide_line is not None and len(pts) >= 8:
        ln = LineString(pts)
        ln_p, _ = prune_dimensionless_confluence_loops(
            ln, guide_line, opposite_bank=opp_line,
            max_mouth_width_m=900.0, xi_threshold=0.18, eta_threshold=0.18, step_val=1
        )
        ln_p = prune_hairpin_loops(
            ln_p, max_neck_width=650.0, min_loop_length=350.0, max_loop_length=25000.0,
            opposite_bank=opp_line, guide_line=guide_line, max_passes=3
        )
        pts = list(ln_p.coords)
    return pts

def build_bank_segments(bank_label, up_coords, s3_coords, oct15_coords, checked_windows, opp_oct_line=None):
    up_stns = [wm_pt_to_ground_stn(x, y) for x, y in up_coords]
    s3_stns = [wm_pt_to_ground_stn(x, y) for x, y in s3_coords]
    oct_stns = [wm_pt_to_ground_stn(x, y) for x, y in oct15_coords]

    up_s_min, up_s_max = min(up_stns), max(up_stns)
    s3_s_min, s3_s_max = min(s3_stns), max(s3_stns)
    oct_s_max = min(TOTAL_GROUND_KM, max(oct_stns))

    all_records = []

    # 1. Headwater tip NONE (0.00 -> up_s_min), since Oct15 starts at ~48.2 km
    if up_s_min > 0.0:
        lon0, lat0 = ground_stn_to_lonlat(0.0)
        lon1, lat1 = to_wgs.transform(up_coords[0][0], up_coords[0][1])
        all_records.append({
            "Bank": bank_label,
            "Source": "NONE",
            "Station_from_km": 0.0,
            "Station_to_km": up_s_min,
            "Review": "unreviewed",
            "Is_Synthetic": 0,
            "coords": None,
            "Start_Lon": lon0,
            "Start_Lat": lat0,
            "End_Lon": lon1,
            "End_Lat": lat1,
            "Notes": "Headwater tip at Devprayag before Upstream_v1_8 start (Oct 15 starts at ~48.2 km)"
        })

    # 2. Priority 1: Upstream_v1_8 (up_s_min -> up_s_max)
    lon0, lat0 = to_wgs.transform(up_coords[0][0], up_coords[0][1])
    lon1, lat1 = to_wgs.transform(up_coords[-1][0], up_coords[-1][1])
    all_records.append({
        "Bank": bank_label,
        "Source": "Upstream_v1_8",
        "Station_from_km": up_s_min,
        "Station_to_km": up_s_max,
        "Review": "unreviewed",
        "Is_Synthetic": 0,
        "coords": up_coords,
        "Start_Lon": lon0,
        "Start_Lat": lat0,
        "End_Lon": lon1,
        "End_Lat": lat1,
        "Notes": "Phase 2a Upstream_v1_8 (Devprayag to Bijnor); Water-First + Copernicus DEM Gorge-Locked rebuild"
    })

    # 3. Bijnor gap (up_s_max -> s3_s_min): filled by Oct15_fill (Priority 4, since Stage4_v1_8 and Stage3 absent here)
    gap1_pts = slice_oct15_in_gap(oct15_coords, up_s_max, s3_s_min, guide_line=cl_line, opp_line=opp_oct_line)
    lon0, lat0 = to_wgs.transform(gap1_pts[0][0], gap1_pts[0][1])
    lon1, lat1 = to_wgs.transform(gap1_pts[-1][0], gap1_pts[-1][1])
    all_records.append({
        "Bank": bank_label,
        "Source": "Oct15_fill",
        "Station_from_km": up_s_max,
        "Station_to_km": s3_s_min,
        "Review": "legacy fill",
        "Is_Synthetic": 1,
        "coords": gap1_pts,
        "Start_Lon": lon0,
        "Start_Lat": lat0,
        "End_Lon": lon1,
        "End_Lat": lat1,
        "Notes": "Bijnor coverage gap filled by Oct 15 legacy backup (no Sentinel-2 2022 mask export; no stitching chords)"
    })

    # 4. Priority 3: Stage3 (s3_s_min -> s3_s_max), segmented into user-checked windows vs unreviewed stretches
    s3_segs = split_stage3_by_checked_windows(s3_coords, checked_windows, s3_s_min, s3_s_max)
    for seg in s3_segs:
        c = seg["coords"]
        lon0, lat0 = to_wgs.transform(c[0][0], c[0][1])
        lon1, lat1 = to_wgs.transform(c[-1][0], c[-1][1])
        all_records.append({
            "Bank": bank_label,
            "Source": "Stage3",
            "Station_from_km": seg["stn_from"],
            "Station_to_km": seg["stn_to"],
            "Review": seg["review"],
            "Is_Synthetic": seg["is_synthetic"],
            "coords": c,
            "Start_Lon": lon0,
            "Start_Lat": lat0,
            "End_Lon": lon1,
            "End_Lat": lat1,
            "Notes": seg["notes"]
        })

    # 5. Downstream Munger-Farakka gap (s3_s_max -> oct_s_max): filled by Oct15_fill
    gap2_pts = slice_oct15_in_gap(oct15_coords, s3_s_max, TOTAL_GROUND_KM + 5.0, guide_line=cl_line, opp_line=opp_oct_line)
    lon0, lat0 = to_wgs.transform(gap2_pts[0][0], gap2_pts[0][1])
    lon1, lat1 = to_wgs.transform(gap2_pts[-1][0], gap2_pts[-1][1])
    all_records.append({
        "Bank": bank_label,
        "Source": "Oct15_fill",
        "Station_from_km": s3_s_max,
        "Station_to_km": oct_s_max,
        "Review": "legacy fill",
        "Is_Synthetic": 1,
        "coords": gap2_pts,
        "Start_Lon": lon0,
        "Start_Lat": lat0,
        "End_Lon": lon1,
        "End_Lat": lat1,
        "Notes": "Downstream Munger-Farakka gap filled by Oct 15 legacy backup (no Sentinel-2 2022 mask export; no stitching chords)"
    })

    # 6. Tail NONE (oct_s_max -> 1770.80) if Oct15 ends short of 1770.80 km
    if oct_s_max < TOTAL_GROUND_KM - 1e-4:
        lon0, lat0 = to_wgs.transform(gap2_pts[-1][0], gap2_pts[-1][1])
        lon1, lat1 = ground_stn_to_lonlat(TOTAL_GROUND_KM)
        all_records.append({
            "Bank": bank_label,
            "Source": "NONE",
            "Station_from_km": oct_s_max,
            "Station_to_km": TOTAL_GROUND_KM,
            "Review": "unreviewed",
            "Is_Synthetic": 0,
            "coords": None,
            "Start_Lon": lon0,
            "Start_Lat": lat0,
            "End_Lon": lon1,
            "End_Lat": lat1,
            "Notes": "Downstream terminal tip at Farakka beyond Oct 15 left-bank termination"
        })

    return all_records

records_L = build_bank_segments("Left", up_l_coords, s3_l_coords, oct15_l_coords, USER_CHECKED_LB, opp_oct_line=LineString(oct15_r_coords))
records_R = build_bank_segments("Right", up_r_coords, s3_r_coords, oct15_r_coords, USER_CHECKED_RB, opp_oct_line=LineString(oct15_l_coords))

def create_current_best_fc(fc_name, records):
    fc_path = os.path.join(GDB_CURRENT, fc_name)
    sr = arcpy.SpatialReference(3857)
    if arcpy.Exists(fc_path):
        try:
            arcpy.management.Delete(fc_path)
        except Exception as e:
            print(f"Delete failed ({e}), using DeleteRows + InsertCursor...")
            arcpy.management.DeleteRows(fc_path)
            fields = [
                "SHAPE@", "Source", "Station_from_km", "Station_to_km", "Span_ground_km",
                "Line_Length_UTM_km", "Review", "Is_Synthetic",
                "Start_Lon", "Start_Lat", "End_Lon", "End_Lat", "Notes"
            ]
            with arcpy.da.InsertCursor(fc_path, fields) as cur:
                for r in records:
                    span_km = r["Station_to_km"] - r["Station_from_km"]
                    coords = r["coords"]
                    if coords and len(coords) >= 2:
                        arr = arcpy.Array([arcpy.Point(x, y) for x, y in coords])
                        shape = arcpy.Polyline(arr, sr)
                        utm_km = utm_length_km(coords)
                    else:
                        shape = None
                        utm_km = 0.0
                    r["Span_ground_km"] = span_km
                    r["Line_Length_UTM_km"] = utm_km
                    cur.insertRow([
                        shape, r["Source"], round(r["Station_from_km"], 4), round(r["Station_to_km"], 4),
                        round(span_km, 4), round(utm_km, 4), r["Review"], r["Is_Synthetic"],
                        round(r["Start_Lon"], 6), round(r["Start_Lat"], 6),
                        round(r["End_Lon"], 6), round(r["End_Lat"], 6), r["Notes"]
                    ])
            print(f"Updated {fc_path} with {len(records)} segmented rows.")
            return
    arcpy.management.CreateFeatureclass(GDB_CURRENT, fc_name, "POLYLINE", spatial_reference=sr)
    arcpy.management.AddField(fc_path, "Source", "TEXT", field_length=32)
    arcpy.management.AddField(fc_path, "Station_from_km", "DOUBLE")
    arcpy.management.AddField(fc_path, "Station_to_km", "DOUBLE")
    arcpy.management.AddField(fc_path, "Span_ground_km", "DOUBLE")
    arcpy.management.AddField(fc_path, "Line_Length_UTM_km", "DOUBLE")
    arcpy.management.AddField(fc_path, "Review", "TEXT", field_length=32)
    arcpy.management.AddField(fc_path, "Is_Synthetic", "SHORT")
    arcpy.management.AddField(fc_path, "Start_Lon", "DOUBLE")
    arcpy.management.AddField(fc_path, "Start_Lat", "DOUBLE")
    arcpy.management.AddField(fc_path, "End_Lon", "DOUBLE")
    arcpy.management.AddField(fc_path, "End_Lat", "DOUBLE")
    arcpy.management.AddField(fc_path, "Notes", "TEXT", field_length=255)

    fields = [
        "SHAPE@", "Source", "Station_from_km", "Station_to_km", "Span_ground_km",
        "Line_Length_UTM_km", "Review", "Is_Synthetic",
        "Start_Lon", "Start_Lat", "End_Lon", "End_Lat", "Notes"
    ]
    with arcpy.da.InsertCursor(fc_path, fields) as cur:
        for r in records:
            span_km = r["Station_to_km"] - r["Station_from_km"]
            coords = r["coords"]
            if coords and len(coords) >= 2:
                arr = arcpy.Array([arcpy.Point(x, y) for x, y in coords])
                shape = arcpy.Polyline(arr, sr)
                utm_km = utm_length_km(coords)
            else:
                shape = None
                utm_km = 0.0
            r["Span_ground_km"] = span_km
            r["Line_Length_UTM_km"] = utm_km
            cur.insertRow([
                shape,
                r["Source"],
                round(r["Station_from_km"], 4),
                round(r["Station_to_km"], 4),
                round(span_km, 4),
                round(utm_km, 4),
                r["Review"],
                r["Is_Synthetic"],
                round(r["Start_Lon"], 6),
                round(r["Start_Lat"], 6),
                round(r["End_Lon"], 6),
                round(r["End_Lat"], 6),
                r["Notes"]
            ])
    print(f"Created {fc_path} with {len(records)} segmented rows.")

create_current_best_fc("Ganga_2022_Banklines_CurrentBest_L_v0", records_L)
create_current_best_fc("Ganga_2022_Banklines_CurrentBest_R_v0", records_R)

# Save full segments CSV
seg_csv_paths = [
    os.path.join(OUT_TABLES_DIR, "current_best_v0_segments.csv"),
    os.path.join(ARTIFACT_DIR, "current_best_v0_segments.csv")
]
for p in seg_csv_paths:
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "Bank", "Seg_ID", "Source", "Station_from_km", "Station_to_km",
            "Span_ground_km", "Pct_of_1770_8_km", "Line_Length_UTM_km",
            "Review", "Is_Synthetic", "Start_Lon", "Start_Lat", "End_Lon", "End_Lat", "Notes"
        ])
        for bank_recs in (records_L, records_R):
            for idx, r in enumerate(bank_recs, 1):
                pct = (r["Span_ground_km"] / TOTAL_GROUND_KM) * 100.0
                w.writerow([
                    r["Bank"], idx, r["Source"],
                    f"{r['Station_from_km']:.2f}", f"{r['Station_to_km']:.2f}",
                    f"{r['Span_ground_km']:.2f}", f"{pct:.2f}",
                    f"{r['Line_Length_UTM_km']:.2f}",
                    r["Review"], r["Is_Synthetic"],
                    f"{r['Start_Lon']:.6f}", f"{r['Start_Lat']:.6f}",
                    f"{r['End_Lon']:.6f}", f"{r['End_Lat']:.6f}",
                    r["Notes"]
                ])

# Save Coverage Summary by Source CSV (including explicit 0.00 km row for Stage4_v1_8)
SOURCES_ORDER = ["Upstream_v1_8", "Stage4_v1_8", "Stage3", "Oct15_fill", "NONE"]
cov_csv_paths = [
    os.path.join(OUT_TABLES_DIR, "current_best_v0_coverage_by_source.csv"),
    os.path.join(ARTIFACT_DIR, "current_best_v0_coverage_by_source.csv")
]
for p in cov_csv_paths:
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "Bank", "Priority_Rank", "Source", "Segment_Count",
            "Centerline_Span_Ground_km", "Pct_of_1770_8_km",
            "Polyline_Length_UTM_km", "Review_Status", "Is_Synthetic", "Extent_and_Fact_Note"
        ])
        for bank_label, recs in (("Left", records_L), ("Right", records_R)):
            for rank, src in enumerate(SOURCES_ORDER, 1):
                matching = [r for r in recs if r["Source"] == src]
                span_sum = sum(r["Span_ground_km"] for r in matching)
                utm_sum = sum(r["Line_Length_UTM_km"] for r in matching)
                pct = (span_sum / TOTAL_GROUND_KM) * 100.0
                if src == "Stage4_v1_8":
                    rev_str = "n/a (layer does not exist)"
                    syn_str = "n/a"
                    note_str = "Does NOT exist as a feature class in any GDB on disk (0.00 km); v1.8 only spliced Case 1 in memory for plotting"
                elif src == "Stage3":
                    checked_km = sum(r["Span_ground_km"] for r in matching if r["Review"] == "user-checked")
                    unrev_km = sum(r["Span_ground_km"] for r in matching if r["Review"] == "unreviewed")
                    rev_str = f"user-checked ({checked_km:.2f} km) / unreviewed ({unrev_km:.2f} km)"
                    syn_str = "0"
                    note_str = "Ganga_2022_*_Bank_Stage3 (OID 1); streamlined main-stem after dimensionless + hairpin pruning"
                elif src == "Upstream_v1_8":
                    rev_str = "unreviewed"
                    syn_str = "0"
                    note_str = "Ganga_2022_*_Bank_Upstream_v1_8 (Devprayag to Bijnor); Water-First + Copernicus DEM Gorge-Locked"
                elif src == "Oct15_fill":
                    rev_str = "legacy fill"
                    syn_str = "1"
                    note_str = "Annual_*_Banks_Backup_Original (OID 2, Year 2022) in Bijnor & Munger-Farakka coverage gaps"
                else:
                    rev_str = "unreviewed"
                    syn_str = "0"
                    note_str = "No layer coverage (null geometry; no invented chord)"
                w.writerow([
                    bank_label, rank, src, len(matching),
                    f"{span_sum:.2f}", f"{pct:.2f}", f"{utm_sum:.2f}",
                    rev_str, syn_str, note_str
                ])

print("Saved CSV tables successfully.")
