# -*- coding: utf-8 -*-
"""
tests/test_benchmark_parity.py

Automated 5-Tier Regression Test Suite for Ganga 2022 Benchmark Parity (Phase 5).
Implements Sections 5.1-5.3 and Phase 5 exit criteria from:
  docs/GENERALIZED_MULTI_YEAR_MULTI_RIVER_PIPELINE_PLAN.md

Strictly read-only against Ganga.gdb, Ganga_Current_Banklines.gdb,
outputs/tables/, and outputs/ganga/2022/.
"""

from __future__ import annotations

import csv
import math
import os
import sys
from typing import Any, Dict, List, Tuple

import numpy as np
import pyproj
import pytest
from shapely import wkt
from shapely.geometry import LineString, MultiLineString, Point, box
from shapely.ops import nearest_points

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer

BENCHMARK_GDB = os.path.join(REPO_ROOT, "Ganga_Current_Banklines.gdb")
REFERENCE_GAN_GDB = os.path.join(REPO_ROOT, "Ganga.gdb")
BASELINE_TABLES_DIR = os.path.join(REPO_ROOT, "outputs", "tables")

TEST_OUTPUT_GDB = os.path.join(REPO_ROOT, "outputs", "ganga", "2022", "Ganga_2022_Banklines.gdb")
TEST_OUTPUT_TABLES_DIR = os.path.join(REPO_ROOT, "outputs", "ganga", "2022", "tables")

TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
TF_3857_TO_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform


def _unwrap_single_part_line(geom: Any) -> LineString:
    """
    ArcGIS File Geodatabase Polyline WKT exports single-part lines as 1-part
    MultiLineString geometries. Unwrap cleanly to a single Shapely LineString.
    """
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString) or hasattr(geom, "geoms"):
        parts = [g for g in geom.geoms if isinstance(g, LineString) and len(g.coords) >= 2]
        assert len(parts) == 1, f"Expected single-part polyline, found {len(parts)} parts"
        return parts[0]
    raise TypeError(f"Unexpected geometry type: {type(geom).__name__}")


def _load_fc_lines(arcpy_mod: Any, gdb_path: str, fc_name: str, sr: Any) -> List[LineString]:
    fc_path = os.path.join(gdb_path, fc_name)
    out: List[LineString] = []
    with arcpy_mod.da.SearchCursor(fc_path, ["SHAPE@WKT"], spatial_reference=sr) as cur:
        for (wkt_str,) in cur:
            if not wkt_str:
                continue
            geom = wkt.loads(wkt_str)
            if isinstance(geom, LineString):
                if len(geom.coords) >= 2:
                    out.append(geom)
            elif hasattr(geom, "geoms"):
                for part in geom.geoms:
                    if isinstance(part, LineString) and len(part.coords) >= 2:
                        out.append(part)
    return out


def _load_fc_rows(
    arcpy_mod: Any, gdb_path: str, fc_name: str, sr: Any
) -> Tuple[List[str], List[Dict[str, Any]]]:
    fc_path = os.path.join(gdb_path, fc_name)
    fields = [f.name for f in arcpy_mod.ListFields(fc_path) if f.type != "Geometry"]
    rows: List[Dict[str, Any]] = []
    with arcpy_mod.da.SearchCursor(fc_path, fields + ["SHAPE@WKT"], spatial_reference=sr) as cur:
        for row in cur:
            rec = dict(zip(fields, row[:-1]))
            wkt_str = row[-1]
            rec["_geom"] = wkt.loads(wkt_str) if wkt_str else None
            rows.append(rec)
    return fields, rows


def _read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, "r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def parity_context() -> Dict[str, Any]:
    if not (os.path.exists(BENCHMARK_GDB) and os.path.exists(REFERENCE_GAN_GDB)):
        pytest.skip("Benchmark GDBs (Ganga_Current_Banklines.gdb / Ganga.gdb) not present")

    assert os.path.exists(TEST_OUTPUT_GDB), (
        f"Phase 5 output GDB missing: {TEST_OUTPUT_GDB}. "
        "Run scripts/join_full_corridor_banklines.py --river ganga --year 2022 first."
    )
    assert os.path.exists(TEST_OUTPUT_TABLES_DIR), (
        f"Phase 5 output tables directory missing: {TEST_OUTPUT_TABLES_DIR}."
    )

    arcpy = pytest.importorskip("arcpy")
    from scripts.pipelines.join_full_corridor_banklines import analyze_line_qa_dynamic
    from scripts.pipelines.validate_global_banklines_qa import analyze_line_qa

    sr_3857 = arcpy.SpatialReference(3857)

    guide = _unwrap_single_part_line(
        _load_fc_lines(arcpy, REFERENCE_GAN_GDB, "Ganga_Centerline_Simplified", sr_3857)[0]
    )

    bench_l = _unwrap_single_part_line(
        _load_fc_lines(arcpy, BENCHMARK_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_L", sr_3857)[0]
    )
    bench_r = _unwrap_single_part_line(
        _load_fc_lines(arcpy, BENCHMARK_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_R", sr_3857)[0]
    )
    gen_l = _unwrap_single_part_line(
        _load_fc_lines(arcpy, TEST_OUTPUT_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_L", sr_3857)[0]
    )
    gen_r = _unwrap_single_part_line(
        _load_fc_lines(arcpy, TEST_OUTPUT_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_R", sr_3857)[0]
    )

    joined_l_fields, joined_l_rows = _load_fc_rows(
        arcpy, TEST_OUTPUT_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_L", sr_3857
    )
    joined_r_fields, joined_r_rows = _load_fc_rows(
        arcpy, TEST_OUTPUT_GDB, "Ganga_2022_Banklines_FullCorridor_Joined_R", sr_3857
    )

    bench_cb_l_fields, bench_cb_l_rows = _load_fc_rows(
        arcpy, BENCHMARK_GDB, "Ganga_2022_Banklines_CurrentBest_L_v0", sr_3857
    )
    bench_cb_r_fields, bench_cb_r_rows = _load_fc_rows(
        arcpy, BENCHMARK_GDB, "Ganga_2022_Banklines_CurrentBest_R_v0", sr_3857
    )
    gen_cb_l_fields, gen_cb_l_rows = _load_fc_rows(
        arcpy, TEST_OUTPUT_GDB, "Ganga_2022_Banklines_CurrentBest_L_v0", sr_3857
    )
    gen_cb_r_fields, gen_cb_r_rows = _load_fc_rows(
        arcpy, TEST_OUTPUT_GDB, "Ganga_2022_Banklines_CurrentBest_R_v0", sr_3857
    )

    pre_sirsa_rb = _load_fc_lines(
        arcpy, BENCHMARK_GDB, "Ganga_2022_Right_Bank_Stage3_pre_fix_backup", sr_3857
    )
    pre_up_lb = _load_fc_lines(
        arcpy, BENCHMARK_GDB, "Ganga_2022_Left_Bank_Upstream_v1_8_pre_fix_backup", sr_3857
    )
    pre_up_rb = _load_fc_lines(
        arcpy, BENCHMARK_GDB, "Ganga_2022_Right_Bank_Upstream_v1_8_pre_fix_backup", sr_3857
    )

    qa_l = analyze_line_qa([gen_l], guide)
    qa_r = analyze_line_qa([gen_r], guide)
    qa_dyn_l = analyze_line_qa_dynamic([gen_l], guide)
    qa_dyn_r = analyze_line_qa_dynamic([gen_r], guide)

    gen_cb_l_geoms = [_unwrap_single_part_line(r["_geom"]) for r in gen_cb_l_rows if r["_geom"] is not None]
    gen_cb_r_geoms = [_unwrap_single_part_line(r["_geom"]) for r in gen_cb_r_rows if r["_geom"] is not None]
    bench_cb_l_geoms = [_unwrap_single_part_line(r["_geom"]) for r in bench_cb_l_rows if r["_geom"] is not None]
    bench_cb_r_geoms = [_unwrap_single_part_line(r["_geom"]) for r in bench_cb_r_rows if r["_geom"] is not None]

    qa_cb_l = analyze_line_qa(gen_cb_l_geoms, guide)
    qa_cb_r = analyze_line_qa(gen_cb_r_geoms, guide)

    return {
        "guide": guide,
        "bench_l": bench_l,
        "bench_r": bench_r,
        "gen_l": gen_l,
        "gen_r": gen_r,
        "joined_l_fields": joined_l_fields,
        "joined_l_rows": joined_l_rows,
        "joined_r_fields": joined_r_fields,
        "joined_r_rows": joined_r_rows,
        "bench_cb_l_fields": bench_cb_l_fields,
        "bench_cb_r_fields": bench_cb_r_fields,
        "gen_cb_l_fields": gen_cb_l_fields,
        "gen_cb_r_fields": gen_cb_r_fields,
        "bench_cb_l_rows": bench_cb_l_rows,
        "bench_cb_r_rows": bench_cb_r_rows,
        "gen_cb_l_rows": gen_cb_l_rows,
        "gen_cb_r_rows": gen_cb_r_rows,
        "gen_cb_l_geoms": gen_cb_l_geoms,
        "gen_cb_r_geoms": gen_cb_r_geoms,
        "bench_cb_l_geoms": bench_cb_l_geoms,
        "bench_cb_r_geoms": bench_cb_r_geoms,
        "pre_sirsa_rb": pre_sirsa_rb,
        "pre_up_lb": pre_up_lb,
        "pre_up_rb": pre_up_rb,
        "qa_l": qa_l,
        "qa_r": qa_r,
        "qa_dyn_l": qa_dyn_l,
        "qa_dyn_r": qa_dyn_r,
        "qa_cb_l": qa_cb_l,
        "qa_cb_r": qa_cb_r,
    }


def test_tier1_topological_invariants_and_zero_tentacles(parity_context: Dict[str, Any]):
    """Tier 1: Simplicity, zero cross-bank collisions, >= 10 m clearance, and zero tentacles."""
    gen_l: LineString = parity_context["gen_l"]
    gen_r: LineString = parity_context["gen_r"]

    assert gen_l.is_simple and gen_l.is_valid, "Generated Left Bank must be simple and valid"
    assert gen_r.is_simple and gen_r.is_valid, "Generated Right Bank must be simple and valid"
    assert not gen_l.intersects(gen_r), "Left and Right banks must not intersect (Cross_Bank_Intersections == 0)"

    min_clearance_3857 = float(gen_l.distance(gen_r))
    assert min_clearance_3857 >= 10.0, f"EPSG:3857 clearance {min_clearance_3857:.2f}m < 10.0m"

    pt_l, pt_r = nearest_points(gen_l, gen_r)
    mid_lon, mid_lat = TF_3857_TO_4326(0.5 * (pt_l.x + pt_r.x), 0.5 * (pt_l.y + pt_r.y))
    utm_3857 = DynamicUTMTransformer("EPSG:3857")
    tf = utm_3857.get_forward_transform(mid_lon, mid_lat)
    ul = tf(pt_l.x, pt_l.y)
    ur = tf(pt_r.x, pt_r.y)
    min_clearance_utm = math.hypot(ul[0] - ur[0], ul[1] - ur[1])
    assert min_clearance_utm >= 10.0, f"Local UTM clearance {min_clearance_utm:.2f}m < 10.0m"

    for side_key, qa_key, dyn_key, row_key in (
        ("Left", "qa_l", "qa_dyn_l", "joined_l_rows"),
        ("Right", "qa_r", "qa_dyn_r", "joined_r_rows"),
    ):
        qa = parity_context[qa_key]
        qa_dyn = parity_context[dyn_key]
        row = parity_context[row_key][0]
        assert qa["is_simple"] is True, f"{side_key} analyze_line_qa simplicity failed"
        assert qa["n_tentacles"] == 0, f"{side_key} remaining tentacles (legacy QA): {qa['tentacles_detail']}"
        assert qa_dyn["is_simple"] is True, f"{side_key} analyze_line_qa_dynamic simplicity failed"
        assert qa_dyn["n_tentacles"] == 0, f"{side_key} remaining tentacles (dynamic QA): {qa_dyn['tentacles_detail']}"
        assert row["Is_Simple"] == 1
        assert row["N_Tentacles"] == 0
        assert row["Cross_Bank_Intersections"] == 0


def test_tier1_local_windows_mirzapur_sirsa_and_upstream(parity_context: Dict[str, Any]):
    """
    Phase 5 local window zero-regression checks:
      - Mirzapur-Sirsa (82d3m29s E, 25d15m18s N): Case 1 tentacle remains severed & 0 mm parity.
      - Upstream (78d17m39s E, 30d5m10s N): Gorge-to-Piedmont bankfull lock & 0 mm parity.
    """
    guide: LineString = parity_context["guide"]
    gen_l: LineString = parity_context["gen_l"]
    gen_r: LineString = parity_context["gen_r"]
    bench_l: LineString = parity_context["bench_l"]
    bench_r: LineString = parity_context["bench_r"]

    def _bbox_3857(lon0: float, lat0: float, lon1: float, lat1: float):
        x0, y0 = TF_4326_TO_3857(lon0, lat0)
        x1, y1 = TF_4326_TO_3857(lon1, lat1)
        return box(x0, y0, x1, y1)

    # 1. Mirzapur-Sirsa (82°3'29"E, 25°15'18"N = 82.058056E, 25.255000N)
    sirsa_box = _bbox_3857(82.01, 25.21, 82.11, 25.30)
    sirsa_gl = gen_l.intersection(sirsa_box)
    sirsa_gr = gen_r.intersection(sirsa_box)
    sirsa_bl = bench_l.intersection(sirsa_box)
    sirsa_br = bench_r.intersection(sirsa_box)

    assert not sirsa_gl.is_empty and not sirsa_gr.is_empty
    assert sirsa_gl.is_simple and sirsa_gr.is_simple
    assert not sirsa_gl.intersects(sirsa_gr)
    assert sirsa_gl.distance(sirsa_gr) >= 10.0
    assert sirsa_gl.hausdorff_distance(sirsa_bl) <= 0.001
    assert sirsa_gr.hausdorff_distance(sirsa_br) <= 0.001

    pre_sirsa_rb_len = sum(
        g.intersection(sirsa_box).length
        for g in parity_context["pre_sirsa_rb"]
        if g.intersects(sirsa_box)
    )
    # Pre-fix RB detoured ~11.1 km into south branch (> 20 km inside window vs ~7.18 km cleaned)
    assert sirsa_gr.length < pre_sirsa_rb_len - 10_000.0

    sirsa_cb_notes = [r.get("Review") for r in parity_context["gen_cb_r_rows"]]
    assert "user-checked" in sirsa_cb_notes

    # 2. Upstream Rishikesh Gorge-to-Piedmont (78°17'39"E, 30°5'10"N = 78.294167E, 30.086111N)
    up_box = _bbox_3857(78.04, 29.85, 78.38, 30.18)
    up_gl = gen_l.intersection(up_box)
    up_gr = gen_r.intersection(up_box)
    up_bl = bench_l.intersection(up_box)
    up_br = bench_r.intersection(up_box)

    assert not up_gl.is_empty and not up_gr.is_empty
    assert up_gl.is_simple and up_gr.is_simple
    assert not up_gl.intersects(up_gr)
    assert up_gl.distance(up_gr) >= 10.0
    assert up_gl.hausdorff_distance(up_bl) <= 0.001
    assert up_gr.hausdorff_distance(up_br) <= 0.001

    pre_up_rb_len = sum(
        g.intersection(up_box).length
        for g in parity_context["pre_up_rb"]
        if g.intersects(up_box)
    )
    # Pre-fix Upstream RB drifted 27 km into Dehradun (> 130 km in window vs ~62.8 km cleaned)
    assert up_gr.length < pre_up_rb_len - 50_000.0

    # Check lateral offset from centerline in upstream window stays within bankfull ceiling (< 2.0 km)
    utm_3857 = DynamicUTMTransformer("EPSG:3857")
    for sub_geom in (up_gl, up_gr):
        parts = [sub_geom] if isinstance(sub_geom, LineString) else list(sub_geom.geoms)
        for part in parts:
            for cx, cy in part.coords:
                p_cl = guide.interpolate(guide.project(Point(cx, cy)))
                lon_k, lat_k = TF_3857_TO_4326(cx, cy)
                tf = utm_3857.get_forward_transform(lon_k, lat_k)
                ux, uy = tf(cx, cy)
                gx, gy = tf(p_cl.x, p_cl.y)
                assert math.hypot(ux - gx, uy - gy) <= 2000.0


def test_tier2_continuity_and_splice_junctions(parity_context: Dict[str, Any]):
    """Tier 2: Max_Transition_Gap_m == 0.000, N_Splice_Junctions == 3, exact junction parity."""
    for row in (parity_context["joined_l_rows"][0], parity_context["joined_r_rows"][0]):
        assert row["N_Splice_Junctions"] == 3
        assert row["Max_Transition_Gap_m"] == pytest.approx(0.0, abs=1e-6)

    # Verify adjacent geometry segments in CurrentBest_L_v0 and _R_v0 touch with 0.000 m gap
    for geoms_key in ("gen_cb_l_geoms", "gen_cb_r_geoms"):
        geoms: List[LineString] = parity_context[geoms_key]
        for idx in range(len(geoms) - 1):
            gap = Point(geoms[idx].coords[-1]).distance(Point(geoms[idx + 1].coords[0]))
            assert gap < 1e-6, f"Non-zero splice gap {gap:.9f}m between segment {idx} and {idx + 1}"

    base_junc = _read_csv(os.path.join(BASELINE_TABLES_DIR, "full_corridor_splice_junctions.csv"))
    gen_junc = _read_csv(os.path.join(TEST_OUTPUT_TABLES_DIR, "full_corridor_splice_junctions.csv"))
    assert len(gen_junc) == len(base_junc) == 6
    assert gen_junc == base_junc
    for row in gen_junc:
        assert float(row["Post_Splice_Gap_m"]) == 0.0


def test_tier3_bulk_geometric_metrics(parity_context: Dict[str, Any]):
    """Tier 3: Verify UTM lengths, ground chainage spans, and max centerline offsets."""
    gen_l: LineString = parity_context["gen_l"]
    gen_r: LineString = parity_context["gen_r"]

    utm_3857 = DynamicUTMTransformer("EPSG:3857")
    len_l_km = utm_3857.compute_polyline_utm_length_m(list(gen_l.coords)) / 1000.0
    len_r_km = utm_3857.compute_polyline_utm_length_m(list(gen_r.coords)) / 1000.0

    assert len_l_km == pytest.approx(2087.87, abs=1.0)
    assert len_r_km == pytest.approx(2004.45, abs=1.0)
    assert round(len_l_km, 2) == 2087.87
    assert round(len_r_km, 2) == 2004.45

    qa_l = parity_context["qa_l"]
    qa_r = parity_context["qa_r"]
    assert qa_l["utm_len_km"] == 2087.87
    assert qa_r["utm_len_km"] == 2004.45
    assert qa_l["max_dist_to_cl_km"] == pytest.approx(5.981, abs=0.05)
    assert qa_r["max_dist_to_cl_km"] == pytest.approx(5.865, abs=0.05)
    assert qa_l["max_seg_len_m"] == pytest.approx(2389.2, abs=0.2)
    assert qa_r["max_seg_len_m"] == pytest.approx(5155.3, abs=0.2)
    assert qa_l["n_seg_gt_1000m"] == 22
    assert qa_r["n_seg_gt_1000m"] == 29

    row_l = parity_context["joined_l_rows"][0]
    row_r = parity_context["joined_r_rows"][0]
    assert row_l["Span_ground_km"] == pytest.approx(1769.35, abs=0.1)
    assert row_r["Span_ground_km"] == pytest.approx(1769.69, abs=0.1)
    assert row_l["Station_from_km"] == pytest.approx(1.0059, abs=0.01)
    assert row_l["Station_to_km"] == pytest.approx(1770.3552, abs=0.01)
    assert row_r["Station_from_km"] == pytest.approx(0.9998, abs=0.01)
    assert row_r["Station_to_km"] == pytest.approx(1770.6938, abs=0.01)


def test_tier4_spatial_hausdorff_and_vertex_parity(parity_context: Dict[str, Any]):
    """Tier 4: Discrete Hausdorff <= 0.001 m (1 mm) and max vertex delta < 1e-4 m vs benchmark GDB."""
    bench_l: LineString = parity_context["bench_l"]
    bench_r: LineString = parity_context["bench_r"]
    gen_l: LineString = parity_context["gen_l"]
    gen_r: LineString = parity_context["gen_r"]

    h_dist_l = float(gen_l.hausdorff_distance(bench_l))
    h_dist_r = float(gen_r.hausdorff_distance(bench_r))
    assert h_dist_l <= 0.001, f"Left bank Hausdorff departure {h_dist_l:.6f}m exceeds 1mm"
    assert h_dist_r <= 0.001, f"Right bank Hausdorff departure {h_dist_r:.6f}m exceeds 1mm"

    assert len(gen_l.coords) == len(bench_l.coords) == 23966
    assert len(gen_r.coords) == len(bench_r.coords) == 22988

    arr_gl = np.asarray(gen_l.coords)
    arr_bl = np.asarray(bench_l.coords)
    arr_gr = np.asarray(gen_r.coords)
    arr_br = np.asarray(bench_r.coords)

    max_delta_l = float(np.max(np.hypot(arr_gl[:, 0] - arr_bl[:, 0], arr_gl[:, 1] - arr_bl[:, 1])))
    max_delta_r = float(np.max(np.hypot(arr_gr[:, 0] - arr_br[:, 0], arr_gr[:, 1] - arr_br[:, 1])))
    assert max_delta_l < 1e-4, f"Left bank max vertex delta {max_delta_l:.6e}m >= 1e-4m"
    assert max_delta_r < 1e-4, f"Right bank max vertex delta {max_delta_r:.6e}m >= 1e-4m"

    # Segment-by-segment geometry & attribute parity for CurrentBest_L_v0 (10 rows) and _R_v0 (12 rows)
    assert len(parity_context["gen_cb_l_geoms"]) == len(parity_context["bench_cb_l_geoms"]) == 8
    assert len(parity_context["gen_cb_r_geoms"]) == len(parity_context["bench_cb_r_geoms"]) == 10
    for idx, (g_seg, b_seg) in enumerate(
        zip(parity_context["gen_cb_l_geoms"], parity_context["bench_cb_l_geoms"])
    ):
        assert g_seg.hausdorff_distance(b_seg) <= 0.001, f"CurrentBest_L_v0 seg {idx} departed"
    for idx, (g_seg, b_seg) in enumerate(
        zip(parity_context["gen_cb_r_geoms"], parity_context["bench_cb_r_geoms"])
    ):
        assert g_seg.hausdorff_distance(b_seg) <= 0.001, f"CurrentBest_R_v0 seg {idx} departed"

    for side_tag, gf_key, bf_key, gr_key, br_key in (
        ("L", "gen_cb_l_fields", "bench_cb_l_fields", "gen_cb_l_rows", "bench_cb_l_rows"),
        ("R", "gen_cb_r_fields", "bench_cb_r_fields", "gen_cb_r_rows", "bench_cb_r_rows"),
    ):
        assert parity_context[gf_key] == parity_context[bf_key]
        gen_rows = parity_context[gr_key]
        bench_rows = parity_context[br_key]
        assert len(gen_rows) == len(bench_rows)
        for idx, (g_r, b_r) in enumerate(zip(gen_rows, bench_rows)):
            for fld in parity_context[bf_key]:
                va, vb = g_r[fld], b_r[fld]
                if isinstance(va, float):
                    assert va == pytest.approx(vb, abs=1e-6), f"CurrentBest_{side_tag}_v0 row {idx} {fld}"
                else:
                    assert va == vb, f"CurrentBest_{side_tag}_v0 row {idx} {fld}"

    # Verify Section 4.2 ESRI FGDB schema extensions on generated FullCorridor_Joined_*
    for side, fields_key, rows_key in (
        ("Left", "joined_l_fields", "joined_l_rows"),
        ("Right", "joined_r_fields", "joined_r_rows"),
    ):
        fields = set(parity_context[fields_key])
        for req in ("Bank", "River_ID", "Year", "Source_Chain", "Length_UTM_km", "Max_Transition_Gap_m"):
            assert req in fields, f"Missing Section 4.2 field '{req}' on {side}"
        row = parity_context[rows_key][0]
        assert row["Bank"] == side
        assert row["River_ID"] == "ganga"
        assert row["Year"] == 2022


def test_tier5_regression_qa_table_parity(parity_context: Dict[str, Any]):
    """Tier 5: Regression QA table parity between outputs/ganga/2022/tables/ and outputs/tables/."""
    # 1. full_corridor_joined_summary.csv (shared fields 100% match + River_ID/Year present)
    base_sum = _read_csv(os.path.join(BASELINE_TABLES_DIR, "full_corridor_joined_summary.csv"))
    gen_sum = _read_csv(os.path.join(TEST_OUTPUT_TABLES_DIR, "full_corridor_joined_summary.csv"))
    assert len(gen_sum) == len(base_sum) == 2
    shared_cols = list(base_sum[0].keys())
    for b_row, g_row in zip(base_sum, gen_sum):
        assert g_row["River_ID"] == "ganga"
        assert g_row["Year"] == "2022"
        for col in shared_cols:
            assert g_row[col] == b_row[col], f"Summary mismatch in {col}: {g_row[col]} != {b_row[col]}"

    # 2. full_corridor_splice_junctions.csv (100% match)
    base_junc = _read_csv(os.path.join(BASELINE_TABLES_DIR, "full_corridor_splice_junctions.csv"))
    gen_junc = _read_csv(os.path.join(TEST_OUTPUT_TABLES_DIR, "full_corridor_splice_junctions.csv"))
    assert gen_junc == base_junc

    # 3. current_best_v0_segments.csv (identical stations/spans/coords; DynamicUTM cross-84E <= 0.06 km)
    base_segs = _read_csv(os.path.join(BASELINE_TABLES_DIR, "current_best_v0_segments.csv"))
    gen_segs = _read_csv(os.path.join(TEST_OUTPUT_TABLES_DIR, "current_best_v0_segments.csv"))
    assert len(gen_segs) == len(base_segs) == 22
    for b_row, g_row in zip(base_segs, gen_segs):
        for col in b_row.keys():
            if col == "Line_Length_UTM_km":
                assert abs(float(g_row[col]) - float(b_row[col])) <= 0.06
            else:
                assert g_row[col] == b_row[col], f"Segment mismatch ({g_row['Bank']} {g_row['Seg_ID']} {col})"

    # 4. current_best_v0_coverage_by_source.csv
    base_cov = _read_csv(os.path.join(BASELINE_TABLES_DIR, "current_best_v0_coverage_by_source.csv"))
    gen_cov = _read_csv(os.path.join(TEST_OUTPUT_TABLES_DIR, "current_best_v0_coverage_by_source.csv"))
    assert len(gen_cov) == len(base_cov) == 10
    for b_row, g_row in zip(base_cov, gen_cov):
        for col in b_row.keys():
            if col == "Polyline_Length_UTM_km":
                assert abs(float(g_row[col]) - float(b_row[col])) <= 0.06
            else:
                assert g_row[col] == b_row[col], f"Coverage mismatch ({g_row['Bank']} {g_row['Source']} {col})"

    # 5. global_bankline_remediation_qa_metrics.csv AFTER rows match generated GDB layers exactly
    qa_csv = _read_csv(os.path.join(BASELINE_TABLES_DIR, "global_bankline_remediation_qa_metrics.csv"))
    by_key = {(r["Layer"], r["Stage"]): r for r in qa_csv}
    checks = [
        ("CurrentBest_L_v0", parity_context["qa_cb_l"]),
        ("CurrentBest_R_v0", parity_context["qa_cb_r"]),
        ("FullCorridor_Joined_L", parity_context["qa_l"]),
        ("FullCorridor_Joined_R", parity_context["qa_r"]),
    ]
    for layer_name, qa_res in checks:
        ref = by_key[(layer_name, "AFTER")]
        assert qa_res["utm_len_km"] == float(ref["UTM_Length_km"])
        assert qa_res["n_tentacles"] == int(ref["Remaining_Tentacles_Count"])
        assert qa_res["max_dist_to_cl_km"] == float(ref["Max_Lateral_Offset_CL_km"])
        assert qa_res["max_seg_len_m"] == float(ref["Max_Segment_Length_m"])
        assert qa_res["n_seg_gt_1000m"] == int(ref["Segments_Over_1000m"])
        assert str(qa_res["is_simple"]) == ref["All_Segments_Simple"]


def test_phase5_guardrails_reject_protected_gdbs_and_baseline_tables():
    """Confirm join_full_corridor_banklines guardrails refuse production GDBs and root tables."""
    from scripts.pipelines.join_full_corridor_banklines import (
        assert_safe_output_gdb,
        assert_safe_tables_dir,
    )

    for bad_gdb in (
        "Ganga.gdb",
        "Ganga_Current_Banklines.gdb",
        REFERENCE_GAN_GDB,
        BENCHMARK_GDB,
    ):
        with pytest.raises(ValueError, match="PROTECTED GDB GUARDRAIL"):
            assert_safe_output_gdb(bad_gdb)

    with pytest.raises(ValueError, match="PROTECTED TABLES GUARDRAIL"):
        assert_safe_tables_dir(BASELINE_TABLES_DIR)
