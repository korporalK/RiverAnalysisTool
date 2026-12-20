# -*- coding: utf-8 -*-
"""
tests/test_international_rivers_9step.py

Automated QA & regression verification for continental-scale (>1,000 km)
International Benchmark Rivers extracted on Track 1 (Zero-GEE STAC Sentinel-2
+ USGS Landsat void-infill + Copernicus GLO-30 DEM + Approved 9-Step 24-Layer Engine):
  - Middle-Lower Yangtze River (Three Gorges Dam -> Zhenjiang, ~1,402 km, ArcGIS .lyrx guide)
  - Ucayali-Upper Amazon River (Atalaya -> Iquitos, ~1,279 km, Southern Hemisphere UTM 18S)
"""

from __future__ import annotations

import json
import os

import pyproj
import pytest
from osgeo import ogr
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import transform as shp_transform

import scripts.arcpy_engines.RiverBodyExtractor as rbe
import scripts.pipelines.join_full_corridor_banklines as join_mod
from experiments.legacy.stage0_worldcover_datum.generate_river_static_datum import RIVER_SPECS, validate_centerline_qa
from scripts.arcpy_engines.utils_config import load_river_config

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


@pytest.mark.parametrize("river_id,min_utm_km", [("yangtze", 1350.0), ("ucayali", 1200.0)])
def test_international_river_static_datum_invariants(river_id: str, min_utm_km: float):
    spec = RIVER_SPECS[river_id]
    cfg = load_river_config(os.path.join(REPO_ROOT, spec.config_yaml_rel))
    assert cfg.river.id == river_id

    cl_path = os.path.join(REPO_ROOT, spec.centerline_out_rel)
    st_path = os.path.join(REPO_ROOT, spec.stations_out_rel)
    neg_path = os.path.join(REPO_ROOT, spec.neg_ctrl_out_rel)
    dem_vrt = os.path.join(REPO_ROOT, spec.dem_vrt_rel)
    for p in (cl_path, st_path, neg_path):
        assert os.path.exists(p), f"Missing static datum asset for {river_id}: {p}"
    if not os.path.exists(dem_vrt):
        pytest.skip(f"Local DEM VRT not present (raw data purged/not installed): {dem_vrt}")

    with open(cl_path, "r", encoding="utf-8") as f:
        cl_fc = json.load(f)
    with open(neg_path, "r", encoding="utf-8") as f:
        neg_fc = json.load(f)

    centerline = shape(cl_fc["features"][0]["geometry"])
    qa = validate_centerline_qa(centerline, spec, neg_fc)
    assert qa["is_simple"] is True
    assert qa["is_valid"] is True
    assert qa["total_utm_km"] >= min_utm_km
    assert qa["max_step_m"] <= 500.0
    assert qa["start_offset_km"] <= 2.0
    assert qa["end_offset_km"] <= 2.0


@pytest.mark.parametrize(
    "river_id,gdb_name,expected_tiles,min_bank_km,max_bank_km",
    [
        ("yangtze", "Yangtze_2022_NoGEE.gdb", 27, 1300.0, 2100.0),
        ("ucayali", "Ucayali_2022_NoGEE.gdb", 24, 1150.0, 2000.0),
    ],
)
def test_international_river_2022_full_9step_auditable_gdb(
    river_id: str,
    gdb_name: str,
    expected_tiles: int,
    min_bank_km: float,
    max_bank_km: float,
):
    gdb_path = os.path.join(REPO_ROOT, "outputs", river_id, "2022", gdb_name)
    qa_path = os.path.join(REPO_ROOT, "outputs", river_id, "2022", "tables", "nogee_9step_qa_report.json")
    fig_path = os.path.join(REPO_ROOT, "outputs", "figures", f"{river_id}_2022_nogee_9step_over_raw_water.png")

    if not os.path.isdir(gdb_path):
        pytest.skip(f"Regional {river_id} 2022 No-GEE FileGDB not kept locally: {gdb_path}")
    assert os.path.isfile(qa_path), f"Missing {river_id} 2022 QA report: {qa_path}"
    assert os.path.isfile(fig_path) and os.path.getsize(fig_path) > 100_000, f"Missing/empty figure: {fig_path}"

    layers = _list_gdb_layers(gdb_path)
    for lyr in REQUIRED_AUDITABLE_LAYERS:
        assert lyr in layers, f"{gdb_name} missing required auditable layer: {lyr}"

    assert layers["Tile_Footprints_and_Otsu_Stats"] == expected_tiles
    assert layers["Step1_Raw_Water_Polygons"] >= 200
    assert layers["Step2_Reach_Span_Filtered"] >= 1
    assert layers["Step5_Pruned_Channel_Envelope"] == 1
    assert layers["Step9_Final_Smoothed_LB"] == 1
    assert layers["Step9_Final_Smoothed_RB"] == 1

    with open(qa_path, "r", encoding="utf-8") as f:
        qa = json.load(f)

    assert qa["source_tag"] == "NoGEE"
    assert qa["n_tiles"] == expected_tiles
    assert qa["cross_bank_intersections"] == 0
    assert qa["neg_control_violations"] == 0
    assert qa["min_clearance_m"] >= 20.0

    for side_key, align_key in [("qa_left", "water_alignment_left"), ("qa_right", "water_alignment_right")]:
        assert qa[side_key]["is_simple"] is True
        assert qa[side_key]["n_tentacles"] == 0
        assert min_bank_km <= qa[side_key]["utm_len_km"] <= max_bank_km
        assert qa[align_key]["p50_m"] <= 25.0, f"{river_id} {align_key} P50={qa[align_key]['p50_m']}m > 25m"

    lb_fc = os.path.join(gdb_path, "Step9_Final_Smoothed_LB")
    rb_fc = os.path.join(gdb_path, "Step9_Final_Smoothed_RB")
    lb = join_mod.load_single_line(lb_fc)
    rb = join_mod.load_single_line(rb_fc)
    assert lb.is_simple and rb.is_simple
    assert not lb.intersects(rb)
    assert lb.distance(rb) >= 20.0

    # Verify zero terminal J-hooks in final 2% of both banks (projected into layer CRS)
    import arcpy
    import pyproj
    sr_str = arcpy.Describe(lb_fc).spatialReference.exportToString()
    tf_proj = pyproj.Transformer.from_crs("EPSG:4326", sr_str, always_xy=True).transform if sr_str else TF_4326_TO_3857
    spec = RIVER_SPECS[river_id]
    with open(os.path.join(REPO_ROOT, spec.centerline_out_rel), "r", encoding="utf-8") as f:
        guide_proj = shp_transform(tf_proj, shape(json.load(f)["features"][0]["geometry"]))
    for line in (lb, rb):
        coords = list(line.coords)
        s_vals = [float(guide_proj.project(Point(c))) for c in coords]
        k = max(20, int(0.02 * len(coords)))
        end_back = sum(1 for i in range(len(coords) - k - 1, len(coords) - 1) if s_vals[i + 1] < s_vals[i] - 50.0)
        assert end_back == 0, f"{river_id} bankline still has {end_back} downstream terminal J-hook reversals"

    # Strict geometric check against negative-control exclusion masks
    nc_path = os.path.join(REPO_ROOT, spec.neg_ctrl_out_rel)
    with open(nc_path, "r", encoding="utf-8") as f:
        nc_gj = json.load(f)
    for feat in nc_gj.get("features", []):
        nc_proj = shp_transform(tf_proj, shape(feat["geometry"]))
        assert not lb.intersects(nc_proj), f"{river_id} Left bank penetrated negative-control mask"
        assert not rb.intersects(nc_proj), f"{river_id} Right bank penetrated negative-control mask"


def test_bridge_channel_gaps_welds_offset_dam_gap():
    """
    Verify bridge_channel_gaps() welds two guide-intersecting mainstem reaches
    separated by a ~100 m dam whose nearest water tips are laterally offset from
    the guide centerline even if a 30 m DEM dam crest sits on the gap.
    """
    guide = LineString([(0.0, 0.0), (5000.0, 0.0)])
    # Upstream reservoir crosses guide at x=0..1800 and bends to y=120m tip at x=2000
    up_reservoir = Polygon([
        (0.0, -150.0),
        (1800.0, -150.0),
        (2000.0, 60.0),
        (2000.0, 200.0),
        (1600.0, 200.0),
        (0.0, 150.0),
    ])
    # Downstream river starts at x=2100, y=120m tip (100m dam gap, laterally 120m off guide!)
    # and rejoins guide at x=2400..5000 (spanning > 2000m s-overlap if needed, >= 100m gap)
    dn_channel = Polygon([
        (2100.0, 60.0),
        (2400.0, -150.0),
        (5000.0, -150.0),
        (5000.0, 150.0),
        (2400.0, 150.0),
        (2100.0, 200.0),
    ])
    # Simulate a narrow 30m DEM dam wall across the spillway (x=2025..2075)
    dam_barrier = box(2025.0, -300.0, 2075.0, 300.0)

    unified, connectors, records = rbe.bridge_channel_gaps(
        channel_polygons=[up_reservoir, dn_channel],
        guide_line=guide,
        bridge_width_m=80.0,
        welding_buffer_m=15.0,
        max_bridge_gap_m=35_000.0,
        max_island_area_m2=1_000_000.0,
        max_braid_gap_m=0.0,  # Force downstream Stage 3/4/5 longitudinal + dam weld path
        return_records=True,
        mountain_barrier=dam_barrier,
    )
    assert isinstance(unified, Polygon), f"Expected single welded Polygon, got {unified.geom_type}"
    assert unified.intersects(Point(100.0, 0.0))
    assert unified.intersects(Point(4900.0, 0.0))
    assert len(connectors) >= 1 and len(records) >= 1
