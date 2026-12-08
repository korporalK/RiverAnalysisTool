# -*- coding: utf-8 -*-
"""
Unit tests for scripts/utils_crs.py: DynamicUTMTransformer and enforce_upstream_to_downstream.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
import sys

import numpy as np
import pyproj
import pytest
from osgeo import gdal, osr
from shapely.geometry import LineString, Point

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer, enforce_upstream_to_downstream


def _write_synthetic_dem(
    path: str,
    lon_min: float,
    lat_max: float,
    pixel_deg: float,
    width: int,
    height: int,
    elev_grid: np.ndarray,
    nodata: float = -9999.0,
) -> None:
    gdal.UseExceptions()
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(path, width, height, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((lon_min, pixel_deg, 0.0, lat_max, 0.0, -pixel_deg))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    band.WriteArray(elev_grid.astype(np.float32))
    band.FlushCache()
    ds = None


def test_get_zone_and_epsg_ganga_84e_split():
    """Verify exact UTM 44N/45N split at 84.0E matching Ganga benchmark parity."""
    assert DynamicUTMTransformer.get_zone_and_epsg(78.5968, 30.1453) == (44, 32644)
    assert DynamicUTMTransformer.get_zone_and_epsg(83.999999, 25.5) == (44, 32644)
    assert DynamicUTMTransformer.get_zone_and_epsg(84.0, 25.5) == (45, 32645)
    assert DynamicUTMTransformer.get_zone_and_epsg(88.0448, 24.6516) == (45, 32645)


def test_get_zone_and_epsg_brahmaputra_and_global():
    """Verify UTM zoning across Brahmaputra (45N/46N/47N), Southern Hemisphere, and edge bounds."""
    assert DynamicUTMTransformer.get_zone_and_epsg(89.75, 23.82) == (45, 32645)
    assert DynamicUTMTransformer.get_zone_and_epsg(91.74, 26.18) == (46, 32646)
    assert DynamicUTMTransformer.get_zone_and_epsg(94.20, 26.95) == (46, 32646)
    assert DynamicUTMTransformer.get_zone_and_epsg(96.00, 28.00) == (47, 32647)
    assert DynamicUTMTransformer.get_zone_and_epsg(-60.0, -3.0) == (21, 32721)
    assert DynamicUTMTransformer.get_zone_and_epsg(-180.0, 0.0) == (1, 32601)
    assert DynamicUTMTransformer.get_zone_and_epsg(180.0, -10.0) == (60, 32760)

    with pytest.raises(ValueError):
        DynamicUTMTransformer.get_zone_and_epsg(float("nan"), 25.0)
    with pytest.raises(ValueError):
        DynamicUTMTransformer.get_zone_and_epsg(85.0, float("inf"))


def test_forward_inverse_and_geometry_projection_threadsafe():
    """Verify forward/inverse roundtrip, Shapely geometry projection, and thread safety."""
    transformer = DynamicUTMTransformer("EPSG:4326")
    test_pts = [(78.30, 30.10), (84.10, 25.60), (91.74, 26.18), (96.10, 28.10)]

    def _roundtrip(pt):
        lon, lat = pt
        fwd = transformer.get_forward_transform(lon, lat)
        inv = transformer.get_inverse_transform(lon, lat)
        x, y = fwd(lon, lat)
        lon2, lat2 = inv(x, y)
        assert math.isclose(lon2, lon, abs_tol=1e-7)
        assert math.isclose(lat2, lat, abs_tol=1e-7)
        buf_utm = transformer.project_geometry_to_local_utm(Point(lon, lat), lon, lat).buffer(500.0)
        assert math.isclose(buf_utm.area, math.pi * 500.0**2, rel_tol=0.01)
        back = transformer.project_geometry_from_local_utm(buf_utm, lon, lat)
        assert back.contains(Point(lon, lat))
        return True

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_roundtrip, test_pts * 3))
    assert all(results)


def test_compute_polyline_utm_length_across_84e_and_3857():
    """Verify cross-zone segmented UTM length in both EPSG:4326 and EPSG:3857."""
    coords_wgs84 = [
        (83.85, 25.55),
        (83.98, 25.56),
        (84.02, 25.57),
        (84.15, 25.58),
    ]
    tf4326 = DynamicUTMTransformer("EPSG:4326")
    len_4326 = tf4326.compute_polyline_utm_length_m(coords_wgs84)

    # Project identical vertices to EPSG:3857 and compare
    to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    coords_3857 = [to_3857(lon, lat) for lon, lat in coords_wgs84]
    tf3857 = DynamicUTMTransformer("EPSG:3857")
    len_3857 = tf3857.compute_polyline_utm_length_m(coords_3857)

    assert len_4326 > 25000.0
    assert math.isclose(len_4326, len_3857, rel_tol=1e-9, abs_tol=1e-6)
    assert tf4326.compute_polyline_utm_length_m([(84.0, 25.0)]) == 0.0

    # Verify exported Ganga centerline if present
    ganga_cl = os.path.join(REPO_ROOT, "rivers", "ganga", "centerline", "ganga_centerline_wgs84.geojson")
    if os.path.exists(ganga_cl):
        with open(ganga_cl, "r", encoding="utf-8") as f:
            gj = json.load(f)
        cl_coords = [tuple(c) for c in gj["features"][0]["geometry"]["coordinates"]]
        cl_len_km = tf4326.compute_polyline_utm_length_m(cl_coords) / 1000.0
        assert 1790.0 < cl_len_km < 1800.0


def test_enforce_upstream_to_downstream_dem_and_vector_fallback(tmp_path):
    """Verify DEM hydraulic slope check (via GDAL) and bulk flow vector fallback."""
    dem_path = str(tmp_path / "sloping_dem.tif")
    # Grid 64x64 from lon 90.0..90.64, lat 26.0..26.64 sloping down from NE (600m) to SW (40m)
    rows = 64
    cols = 64
    y_idx, x_idx = np.mgrid[0:rows, 0:cols]
    # Higher at row=0, col=63 (NE), lower at row=63, col=0 (SW)
    elev = 40.0 + (cols - 1 - x_idx) * -0.0 + (x_idx + (rows - 1 - y_idx)) * 4.5
    elev[0:5, 0:5] = -9999.0  # nodata patch
    _write_synthetic_dem(dem_path, 90.0, 26.64, 0.01, cols, rows, elev)

    # NE -> SW (upstream -> downstream)
    coords_fwd = [(90.58 - i * 0.02, 26.58 - i * 0.02) for i in range(25)]
    coords_rev = coords_fwd[::-1]

    res_fwd = enforce_upstream_to_downstream(coords_fwd, dem_vrt_path=dem_path)
    res_rev = enforce_upstream_to_downstream(coords_rev, dem_vrt_path=dem_path)
    assert res_fwd[0] == pytest.approx(coords_fwd[0])
    assert res_fwd[-1] == pytest.approx(coords_fwd[-1])
    assert res_rev[0] == pytest.approx(coords_fwd[0])
    assert res_rev[-1] == pytest.approx(coords_fwd[-1])

    # Flat delta DEM -> |delta_z| <= 5.0m -> falls through to flow vector / bearing
    flat_dem_path = str(tmp_path / "flat_dem.tif")
    _write_synthetic_dem(flat_dem_path, 90.0, 26.64, 0.01, cols, rows, np.full((rows, cols), 8.0, dtype=np.float32))
    res_vec = enforce_upstream_to_downstream(
        coords_rev,
        dem_vrt_path=flat_dem_path,
        expected_flow_vector=[-0.7071, -0.7071],
    )
    assert res_vec[0] == pytest.approx(coords_fwd[0])

    # Compass bearing fallback without DEM (110 deg = ESE)
    east_fwd = [(78.6 + i * 0.5, 30.1 - i * 0.3) for i in range(10)]
    east_rev = east_fwd[::-1]
    res_deg = enforce_upstream_to_downstream(east_rev, expected_flow_direction_deg=110.0)
    assert res_deg[0] == pytest.approx(east_fwd[0])


def test_enforce_upstream_to_downstream_on_real_ganga_vrt():
    """Verify real Ganga centerline & DEM VRT maintain exact upstream->downstream orientation."""
    cl_path = os.path.join(REPO_ROOT, "rivers", "ganga", "centerline", "ganga_centerline_wgs84.geojson")
    vrt_candidates = [
        os.path.join(REPO_ROOT, "data", "dem", "dem_corridor_mosaic_21_tiles.vrt"),
        os.path.join(REPO_ROOT, "DEM_Cache", "dem_corridor_mosaic_21_tiles.vrt"),
        r"c:\Attic\Projects\Spatial\RiverAnalysisTool\DEM_Cache\dem_corridor_mosaic_21_tiles.vrt",
    ]
    vrt_path = next((p for p in vrt_candidates if os.path.exists(p)), None)
    if not (os.path.exists(cl_path) and vrt_path):
        pytest.skip("Real Ganga centerline or DEM VRT not available")

    with open(cl_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    coords = [tuple(c) for c in gj["features"][0]["geometry"]["coordinates"]]

    out_fwd = enforce_upstream_to_downstream(
        coords, dem_vrt_path=vrt_path, expected_flow_vector=[0.94, -0.34]
    )
    out_rev = enforce_upstream_to_downstream(
        coords[::-1], dem_vrt_path=vrt_path, expected_flow_vector=[0.94, -0.34]
    )
    assert out_fwd == coords
    assert out_rev == coords
