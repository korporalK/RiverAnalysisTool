import os
import sys
import math
import arcpy
import pyproj
from shapely import wkt
from shapely.geometry import LineString, MultiLineString, Point

arcpy.env.overwriteOutput = True

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.insert(0, os.path.join(repo_root, "scripts"))

from RiverBodyExtractor import (
    prune_dimensionless_confluence_loops,
    prune_hairpin_loops,
    smooth_bankline_two_step,
    enforce_non_crossing_banks,
)

gdb_cur = os.path.join(repo_root, "Ganga_Current_Banklines.gdb")
gdb_gan = os.path.join(repo_root, "Ganga.gdb")

to_wgs = pyproj.Transformer.from_crs(3857, 4326, always_xy=True).transform
to_utm44 = pyproj.Transformer.from_crs(3857, 32644, always_xy=True).transform
to_utm45 = pyproj.Transformer.from_crs(3857, 32645, always_xy=True).transform


def get_single_line(geom):
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        pts = [c for g in geom.geoms for c in g.coords]
        return LineString(pts)
    return geom


def compute_total_utm_km(line: LineString) -> float:
    coords = list(line.coords)
    total_m = 0.0
    for k in range(len(coords) - 1):
        lon_mid, _ = to_wgs(0.5 * (coords[k][0] + coords[k + 1][0]), 0.5 * (coords[k][1] + coords[k + 1][1]))
        tf = to_utm44 if lon_mid < 84.0 else to_utm45
        p0 = tf(*coords[k])
        p1 = tf(*coords[k + 1])
        total_m += math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    return total_m / 1000.0


def backup_if_needed(gdb_path, src_name, backup_name):
    src = os.path.join(gdb_path, src_name)
    dst = os.path.join(gdb_path, backup_name)
    if arcpy.Exists(src) and not arcpy.Exists(dst):
        arcpy.management.CopyFeatures(src, dst)
        print(f"Backed up {gdb_path}\\{src_name} -> {backup_name}")


def update_stage3_fc(gdb_path, fc_name, line_wm: LineString, bank_label: str):
    fc_path = os.path.join(gdb_path, fc_name)
    fields = [f.name for f in arcpy.ListFields(fc_path)]
    len_wm_km = line_wm.length / 1000.0
    try:
        arcpy.management.DeleteRows(fc_path)
        if "Length_km" in fields and "Bank" in fields and "Year" in fields:
            with arcpy.da.InsertCursor(fc_path, ["SHAPE@WKT", "Year", "Length_km", "Bank"]) as cur:
                cur.insertRow([line_wm.wkt, 2022, len_wm_km, bank_label])
        elif "Length_km" in fields and "Bank" in fields:
            with arcpy.da.InsertCursor(fc_path, ["SHAPE@WKT", "Length_km", "Bank"]) as cur:
                cur.insertRow([line_wm.wkt, len_wm_km, bank_label])
        else:
            with arcpy.da.InsertCursor(fc_path, ["SHAPE@WKT"]) as cur:
                cur.insertRow([line_wm.wkt])
        print(f"Updated {fc_path} via DeleteRows + InsertCursor (WM len={len_wm_km:.2f} km)")
    except Exception as e:
        print(f"DeleteRows failed on {fc_path} ({e}); recreating...")
        sr_wm = arcpy.SpatialReference(3857)
        if arcpy.Exists(fc_path):
            arcpy.management.Delete(fc_path)
        arcpy.management.CreateFeatureclass(gdb_path, fc_name, "POLYLINE", spatial_reference=sr_wm)
        arcpy.management.AddField(fc_path, "Year", "SHORT")
        arcpy.management.AddField(fc_path, "Length_km", "DOUBLE")
        arcpy.management.AddField(fc_path, "Bank", "TEXT")
        with arcpy.da.InsertCursor(fc_path, ["SHAPE@WKT", "Year", "Length_km", "Bank"]) as cur:
            cur.insertRow([line_wm.wkt, 2022, len_wm_km, bank_label])
        print(f"Recreated {fc_path} (WM len={len_wm_km:.2f} km)")


def main():
    print("=" * 80)
    print("STEP 3: SYSTEMATIC TENTACLE PRUNING ON STAGE 3 & CURRENTBEST REBUILD")
    print("=" * 80)

    # Backups
    for gdb in (gdb_cur, gdb_gan):
        backup_if_needed(gdb, "Ganga_2022_Left_Bank_Stage3", "Ganga_2022_Left_Bank_Stage3_pre_fix_backup")
        backup_if_needed(gdb, "Ganga_2022_Right_Bank_Stage3", "Ganga_2022_Right_Bank_Stage3_pre_fix_backup")

    backup_if_needed(gdb_cur, "Ganga_2022_Banklines_CurrentBest_L_v0", "Ganga_2022_Banklines_CurrentBest_L_v0_pre_fix_backup")
    backup_if_needed(gdb_cur, "Ganga_2022_Banklines_CurrentBest_R_v0", "Ganga_2022_Banklines_CurrentBest_R_v0_pre_fix_backup")

    with arcpy.da.SearchCursor(os.path.join(gdb_gan, "Ganga_Centerline_Simplified"), ["SHAPE@WKT"]) as cur:
        guide = get_single_line(wkt.loads(next(cur)[0]))

    # Load from pre_fix_backup so re-runs are idempotent and always measure from clean pre-fix baseline
    with arcpy.da.SearchCursor(os.path.join(gdb_cur, "Ganga_2022_Left_Bank_Stage3_pre_fix_backup"), ["SHAPE@WKT"]) as cur:
        lb_orig = get_single_line(wkt.loads(next(cur)[0]))
    with arcpy.da.SearchCursor(os.path.join(gdb_cur, "Ganga_2022_Right_Bank_Stage3_pre_fix_backup"), ["SHAPE@WKT"]) as cur:
        rb_orig = get_single_line(wkt.loads(next(cur)[0]))

    print(f"Loaded Stage3 Pre-Fix: LB={compute_total_utm_km(lb_orig):.2f} km UTM ({lb_orig.length/1000.0:.2f} km WM) | RB={compute_total_utm_km(rb_orig):.2f} km UTM ({rb_orig.length/1000.0:.2f} km WM)")

    # Pass 1: Dimensionless Confluence & Side-Channel Mouth Pruning (step_val=1, tightest-pinch-first)
    lb_p1, lb_details = prune_dimensionless_confluence_loops(
        bankline=lb_orig,
        guide_line=guide,
        opposite_bank=rb_orig,
        xi_threshold=0.18,
        eta_threshold=0.18,
        min_loop_length_m=500.0,
        max_loop_length_m=65000.0,
        max_mouth_width_m=900.0,
        step_val=1,
    )
    rb_p1, rb_details = prune_dimensionless_confluence_loops(
        bankline=rb_orig,
        guide_line=guide,
        opposite_bank=lb_p1,
        xi_threshold=0.18,
        eta_threshold=0.18,
        min_loop_length_m=500.0,
        max_loop_length_m=65000.0,
        max_mouth_width_m=900.0,
        step_val=1,
    )

    # Pass 2: Iterative Multi-Pass Hairpin Pruning (catches any remaining nested or tight-neck tentacles,
    # including wide-mouth farmland/pond dead-ends up to ~860 m WM / ~780 m UTM neck such as 85.0449E)
    lb_p2 = prune_hairpin_loops(
        lb_p1,
        max_neck_width=860.0,
        min_loop_length=350.0,
        max_loop_length=25000.0,
        opposite_bank=rb_p1,
        guide_line=guide,
        max_passes=4,
    )
    rb_p2 = prune_hairpin_loops(
        rb_p1,
        max_neck_width=860.0,
        min_loop_length=350.0,
        max_loop_length=25000.0,
        opposite_bank=lb_p2,
        guide_line=guide,
        max_passes=4,
    )

    # Smooth & Enforce Non-Crossing
    lb_clean = smooth_bankline_two_step(lb_p2, cell_size=10.0, prune_hairpins=False, prune_confluence_loops=False, opposite_bank=rb_p2)
    rb_clean = smooth_bankline_two_step(rb_p2, cell_size=10.0, prune_hairpins=False, prune_confluence_loops=False, opposite_bank=lb_clean)

    lb_fin, rb_fin = enforce_non_crossing_banks(lb_clean, rb_clean, lb_p2, rb_p2)
    lb_fin = get_single_line(lb_fin)
    rb_fin = get_single_line(rb_fin)

    print(f"FINAL Stage3 Clean: LB={compute_total_utm_km(lb_fin):.2f} km UTM ({lb_fin.length/1000.0:.2f} km WM), is_simple={lb_fin.is_simple} | RB={compute_total_utm_km(rb_fin):.2f} km UTM ({rb_fin.length/1000.0:.2f} km WM), is_simple={rb_fin.is_simple}")
    print(f"Cross-bank intersections: {lb_fin.intersects(rb_fin)}")

    # Update Stage3 in both GDBs
    for gdb in (gdb_cur, gdb_gan):
        update_stage3_fc(gdb, "Ganga_2022_Left_Bank_Stage3", lb_fin, "Left")
        update_stage3_fc(gdb, "Ganga_2022_Right_Bank_Stage3", rb_fin, "Right")


if __name__ == "__main__":
    main()
