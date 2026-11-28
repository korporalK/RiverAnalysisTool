"""Phase 6-7 verification tests: Ganga 2020 DEM/GEE prep and Brahmaputra-Jamuna static datum."""

import json
import os
import re
import sys

from osgeo import gdal
from shapely.geometry import shape

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from experiments.legacy.stage0_worldcover_datum.generate_river_static_datum import (
    BRAHMAPUTRA_SPEC,
    validate_centerline_qa,
)
from scripts.utils_config import load_river_config
from scripts.utils_corridor import generate_corridor_tiles
from scripts.utils_crs import enforce_upstream_to_downstream


def _open_vrt_bounds(vrt_path: str):
    """Returns `(min_lon, min_lat, max_lon, max_lat)` and dimensions from a GDAL VRT."""
    ds = gdal.Open(vrt_path, gdal.GA_ReadOnly)
    assert ds is not None, f"Failed to open VRT: {vrt_path}"
    gt = ds.GetGeoTransform()
    x_size, y_size = ds.RasterXSize, ds.RasterYSize
    assert x_size > 0 and y_size > 0
    ds = None
    min_lon = gt[0]
    max_lon = gt[0] + x_size * gt[1]
    max_lat = gt[3]
    min_lat = gt[3] + y_size * gt[5]
    return min_lon, min_lat, max_lon, max_lat, x_size, y_size


def test_ganga_2020_dem_vrt_and_gee_script():
    """Verify local Copernicus GLO-30 VRT covers all 17 Ganga 2020 tiles and Option A JS skips terrain."""
    cfg = load_river_config(os.path.join(REPO_ROOT, "rivers", "ganga", "config.yaml"))
    tiles = generate_corridor_tiles(
        cfg=cfg,
        tile_length_km=120.0,
        overlap_km=10.0,
    )
    assert len(tiles) == 17

    vrt_2020 = os.path.join(REPO_ROOT, "data", "ganga", "2020", "dem", "ganga_corridor_dem_30m.vrt")
    assert os.path.exists(vrt_2020), f"Missing Ganga 2020 VRT: {vrt_2020}"
    vmin_lon, vmin_lat, vmax_lon, vmax_lat, _, _ = _open_vrt_bounds(vrt_2020)

    for tile in tiles:
        tmin_lon, tmin_lat, tmax_lon, tmax_lat = tile["bbox"]
        assert vmin_lon <= tmin_lon and tmax_lon <= vmax_lon, f"{tile['label']} X outside VRT bounds"
        assert vmin_lat <= tmin_lat and tmax_lat <= vmax_lat, f"{tile['label']} Y outside VRT bounds"

    js_path = os.path.join(REPO_ROOT, "experiments", "legacy", "gee_comparison", "RiverInputExport_ganga.js")
    assert os.path.exists(js_path)
    with open(js_path, "r", encoding="utf-8") as f:
        js_text = f.read()

    assert "var riverId = 'ganga';" in js_text
    assert "var years = [2020];" in js_text
    assert "var seasonStart = '10-15';" in js_text
    assert "var seasonEnd   = '11-30';" in js_text
    assert "var exportTerrain = false;" in js_text
    assert len(re.findall(r"label: 'tile_\d{2}_stn", js_text)) == 17
    assert "driveFolder = 'river_inputs_ganga_' + year;" in js_text


def test_brahmaputra_centerline_qa_and_majuli_exclusion():
    """Verify Brahmaputra centerline invariants, flow orientation, and Majuli south-channel routing."""
    cl_path = os.path.join(REPO_ROOT, BRAHMAPUTRA_SPEC.centerline_out_rel)
    neg_path = os.path.join(REPO_ROOT, BRAHMAPUTRA_SPEC.neg_ctrl_out_rel)
    dem_vrt = os.path.join(REPO_ROOT, BRAHMAPUTRA_SPEC.dem_vrt_rel)

    assert os.path.exists(cl_path)
    assert os.path.exists(neg_path)
    assert os.path.exists(dem_vrt)

    with open(cl_path, "r", encoding="utf-8") as f:
        cl_fc = json.load(f)
    with open(neg_path, "r", encoding="utf-8") as f:
        neg_fc = json.load(f)

    assert len(cl_fc["features"]) == 1
    centerline = shape(cl_fc["features"][0]["geometry"])

    qa = validate_centerline_qa(centerline, BRAHMAPUTRA_SPEC, neg_fc)
    assert qa["is_simple"] is True
    assert qa["is_valid"] is True
    assert qa["max_step_m"] <= 500.0
    assert qa["start_offset_km"] <= 2.0
    assert qa["end_offset_km"] <= 2.0
    assert qa["majuli_south_max_lat_obs"] < 27.08
    assert qa["majuli_mask_area_km2"] > 100.0

    # Confirm upstream-to-downstream orientation against Copernicus GLO-30 DEM and SW flow vector
    coords = [(float(c[0]), float(c[1])) for c in centerline.coords]
    oriented = enforce_upstream_to_downstream(
        coords,
        dem_vrt_path=dem_vrt,
        expected_flow_vector=BRAHMAPUTRA_SPEC.expected_flow_vector,
    )
    assert oriented[0] == coords[0] and oriented[-1] == coords[-1]


def test_brahmaputra_stations_and_dem_vrts():
    """Verify monotonic 500 m stations across UTM 45N/46N and complete DEM VRT coverage."""
    cfg = load_river_config(os.path.join(REPO_ROOT, "rivers", "brahmaputra_jamuna", "config.yaml"))
    st_path = os.path.join(REPO_ROOT, cfg.datum.stations_500m_geojson)
    assert os.path.exists(st_path)

    with open(st_path, "r", encoding="utf-8") as f:
        st_fc = json.load(f)

    feats = st_fc["features"]
    assert len(feats) > 1500
    st_ms = [f["properties"]["station_m"] for f in feats]
    assert st_ms[0] == 0.0
    assert all(st_ms[i] < st_ms[i + 1] for i in range(len(st_ms) - 1))

    zones = {f["properties"]["utm_zone"] for f in feats}
    epsgs = {f["properties"]["utm_epsg"] for f in feats}
    assert zones == {45, 46}
    assert epsgs == {32645, 32646}

    # Verify config length was synced cleanly to measured UTM length
    measured_km = feats[-1]["properties"]["station_km"]
    assert abs(cfg.datum.reference_ground_length_km - measured_km) <= 1.0

    # Verify all Brahmaputra DEM VRTs open and span every tile
    tiles = generate_corridor_tiles(
        cfg=cfg,
        tile_length_km=150.0,
        overlap_km=15.0,
    )
    assert len(tiles) == 7

    for rel_vrt in (
        "DEM_Cache/brahmaputra_dem_mosaic.vrt",
        "data/brahmaputra_jamuna/2022/dem/brahmaputra_corridor_dem_30m.vrt",
        "data/brahmaputra_jamuna/2024/dem/brahmaputra_corridor_dem_30m.vrt",
    ):
        vrt_abs = os.path.join(REPO_ROOT, rel_vrt)
        assert os.path.exists(vrt_abs), f"Missing VRT: {vrt_abs}"
        vmin_lon, vmin_lat, vmax_lon, vmax_lat, _, _ = _open_vrt_bounds(vrt_abs)
        for tile in tiles:
            tmin_lon, tmin_lat, tmax_lon, tmax_lat = tile["bbox"]
            assert vmin_lon <= tmin_lon and tmax_lon <= vmax_lon
            assert vmin_lat <= tmin_lat and tmax_lat <= vmax_lat


def test_brahmaputra_option_a_gee_script():
    """Verify generated Option A GEE script for Brahmaputra-Jamuna 2022 & 2024 requires zero manual edits."""
    js_path = os.path.join(REPO_ROOT, "experiments", "legacy", "gee_comparison", "RiverInputExport_brahmaputra_jamuna.js")
    assert os.path.exists(js_path)
    with open(js_path, "r", encoding="utf-8") as f:
        js_text = f.read()

    assert "var riverId = 'brahmaputra_jamuna';" in js_text
    assert "var years = [2022, 2024];" in js_text
    assert "var seasonStart = '12-01';" in js_text
    assert "var seasonEnd   = '02-15';" in js_text
    assert "var railMNDWI = [-0.2, 0.25];" in js_text
    assert "var seedRadiusM = 1000;" in js_text
    assert "var exportTerrain = true;" in js_text
    assert "EPSG:32646" in js_text and "EPSG:32645" in js_text
    assert len(re.findall(r"label: 'tile_\d{2}_stn", js_text)) == 7
    assert "driveFolder = 'river_inputs_brahmaputra_jamuna_' + year;" in js_text
    assert "folder: 'river_inputs_' + riverId + '_dem'" in js_text
