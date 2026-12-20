# -*- coding: utf-8 -*-
"""
tests/test_dual_track_9step.py

Checkpoint 1 Dual-Track QA & Auditability Tests for Brahmaputra-Jamuna 2022:
  - Track 2 (Corrected GEE): outputs/brahmaputra_jamuna/2022/Brahmaputra_2022_GEE.gdb
  - Track 1 (Original No-GEE Copernicus S2 + USGS Landsat + Local DEM):
    outputs/brahmaputra_jamuna/2022/Brahmaputra_2022_NoGEE.gdb
  - Head-to-head quantitative comparison CSV/JSON and raw-water overlay figure.
"""

from __future__ import annotations

import csv
import json
import os

import pyproj
import pytest
from osgeo import ogr
from shapely.geometry import shape
from shapely.ops import transform as shp_transform

import scripts.pipelines.join_full_corridor_banklines as join_mod

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform

REQUIRED_AUDITABLE_LAYERS = [
    "Tile_Footprints_and_Otsu_Stats",
    "Step1_Raw_Water_Polygons",
    "Diff1_Discarded_OffChannel_Ponds",
    "Step2_Reach_Span_Filtered",
    "Diff2_Filled_Islands_and_Sandbars",
    "Step3_HoleFilled_Channel_Polygons",
    "Step4b_Topographic_Barrier",
    "Step4_Unified_Corridor_Envelope",
    "Diff3_Corridor_Bridge_Connectors",
    "Step4c_Identified_Canals_Tributaries",
    "Step5_Pruned_Channel_Envelope",
    "Diff4_Pruned_Lateral_Stubs",
    "Step6_Raw_Left_Bank",
    "Step6_Raw_Right_Bank",
    "Step6_Raw_Centerline",
    "Diff8_Severed_Confluence_Loops_LB",
    "Diff8_Severed_Confluence_Loops_RB",
    "Diff6_Snipped_Hairpin_Macro_Loops_LB",
    "Diff6_Snipped_Hairpin_Macro_Loops_RB",
    "Step8_Pruned_Left_Bank",
    "Step8_Pruned_Right_Bank",
    "Step9_Final_Smoothed_LB",
    "Step9_Final_Smoothed_RB",
    "Step9_Final_Smoothed_Centerline",
]


def _list_gdb_layers(gdb_path: str) -> dict[str, int]:
    ds = ogr.Open(gdb_path, 0)
    assert ds is not None, f"Failed to open FileGDB via GDAL OpenFileGDB: {gdb_path}"
    try:
        return {
            ds.GetLayerByIndex(i).GetName(): ds.GetLayerByIndex(i).GetFeatureCount()
            for i in range(ds.GetLayerCount())
        }
    finally:
        ds = None


@pytest.mark.parametrize(
    "source_tag,gdb_name,expected_tiles",
    [
        ("GEE", "Brahmaputra_2022_GEE.gdb", 7),
        ("NoGEE", "Brahmaputra_2022_NoGEE.gdb", 22),
    ],
)
def test_brahmaputra_2022_dual_track_full_9step_auditable_gdb(
    source_tag: str,
    gdb_name: str,
    expected_tiles: int,
):
    gdb_path = os.path.join(REPO_ROOT, "outputs", "brahmaputra_jamuna", "2022", gdb_name)
    qa_path = os.path.join(
        REPO_ROOT, "outputs", "brahmaputra_jamuna", "2022", "tables", f"{source_tag.lower()}_9step_qa_report.json"
    )
    if not os.path.isdir(gdb_path):
        pytest.skip(f"Regional {source_tag} FileGDB not kept locally: {gdb_path}")
    assert os.path.isfile(qa_path), f"Missing {source_tag} QA report: {qa_path}"

    layers = _list_gdb_layers(gdb_path)
    for lyr in REQUIRED_AUDITABLE_LAYERS:
        assert lyr in layers, f"{gdb_name} missing required auditable layer: {lyr}"

    assert layers["Tile_Footprints_and_Otsu_Stats"] == expected_tiles
    assert layers["Step1_Raw_Water_Polygons"] >= 500, f"{gdb_name} Step1_Raw_Water_Polygons unexpectedly sparse"
    assert layers["Step2_Reach_Span_Filtered"] >= 100
    assert layers["Step5_Pruned_Channel_Envelope"] == 1
    assert layers["Step9_Final_Smoothed_LB"] == 1
    assert layers["Step9_Final_Smoothed_RB"] == 1

    with open(qa_path, "r", encoding="utf-8") as f:
        qa = json.load(f)

    assert qa["source_tag"] == source_tag
    assert qa["n_tiles"] == expected_tiles
    assert qa["cross_bank_intersections"] == 0
    assert qa["neg_control_violations"] == 0
    assert qa["min_clearance_m"] >= 20.0

    for side_key, align_key in [("qa_left", "water_alignment_left"), ("qa_right", "water_alignment_right")]:
        assert qa[side_key]["is_simple"] is True
        assert qa[side_key]["n_tentacles"] == 0
        assert 1050.0 <= qa[side_key]["utm_len_km"] <= 1500.0
        assert qa[align_key]["p50_m"] <= 25.0, f"{source_tag} {align_key} P50={qa[align_key]['p50_m']}m > 25m"
        assert qa[align_key]["pct_within_50m"] >= 65.0

    # Direct geometric check on Step9 banklines from GDB
    lb_fc = os.path.join(gdb_path, "Step9_Final_Smoothed_LB")
    rb_fc = os.path.join(gdb_path, "Step9_Final_Smoothed_RB")
    lb = join_mod.load_single_line(lb_fc)
    rb = join_mod.load_single_line(rb_fc)
    assert lb.is_simple and rb.is_simple
    assert not lb.intersects(rb)
    assert lb.distance(rb) >= 20.0

    # Strict geometric check against Majuli Island negative control polygon (projected into layer CRS)
    import arcpy
    import pyproj
    sr_str = arcpy.Describe(lb_fc).spatialReference.exportToString()
    tf_nc = pyproj.Transformer.from_crs("EPSG:4326", sr_str, always_xy=True).transform if sr_str else TF_4326_TO_3857
    nc_path = os.path.join(REPO_ROOT, "rivers", "brahmaputra_jamuna", "negative_control_masks.geojson")
    with open(nc_path, "r", encoding="utf-8") as f:
        nc_gj = json.load(f)
    for feat in nc_gj["features"]:
        nc_proj = shp_transform(tf_nc, shape(feat["geometry"]))
        assert not lb.intersects(nc_proj), f"{source_tag} Left bank penetrated Majuli exclusion mask"
        assert not rb.intersects(nc_proj), f"{source_tag} Right bank penetrated Majuli exclusion mask"


def test_brahmaputra_2022_nogee_vs_gee_comparison_outputs():
    tables_dir = os.path.join(REPO_ROOT, "outputs", "brahmaputra_jamuna", "2022", "tables")
    csv_path = os.path.join(tables_dir, "brahmaputra_jamuna_2022_nogee_vs_gee_comparison.csv")
    json_path = os.path.join(tables_dir, "brahmaputra_jamuna_2022_nogee_vs_gee_comparison.json")
    fig_path = os.path.join(
        REPO_ROOT, "outputs", "figures", "brahmaputra_jamuna_2022_nogee_vs_gee_over_raw_water.png"
    )

    assert os.path.isfile(csv_path), f"Missing comparison CSV: {csv_path}"
    assert os.path.isfile(json_path), f"Missing comparison JSON: {json_path}"
    assert os.path.isfile(fig_path) and os.path.getsize(fig_path) > 100_000, f"Missing/empty figure: {fig_path}"

    with open(csv_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    tracks = {r["Track"] for r in rows}
    assert tracks == {"NoGEE_Copernicus_USGS", "GEE_Corrected_9Step"}
    for r in rows:
        assert int(r["Tentacles_Total"]) == 0
        assert int(r["Cross_Bank_Intersections"]) == 0
        assert int(r["Majuli_Violations"]) == 0
        assert float(r["LB_WaterEdge_P50_m"]) <= 25.0
        assert float(r["RB_WaterEdge_P50_m"]) <= 25.0

    with open(json_path, "r", encoding="utf-8") as f:
        comp = json.load(f)
    assert comp["nogee_vs_gee_offset_lb"]["p50_m"] >= 0.0
    assert comp["nogee_vs_gee_offset_rb"]["p50_m"] >= 0.0
