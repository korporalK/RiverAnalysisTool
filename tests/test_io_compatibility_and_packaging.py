# -*- coding: utf-8 -*-
"""
Tests for expanded vector/table I/O compatibility, geographic CRS auto-UTM
reprojection in Part 2, 3D geometry 2D normalization, and release packaging.
"""

from __future__ import annotations

import datetime
import sys
import warnings
import zipfile
from pathlib import Path

import pandas as pd
import pytest
from shapely.geometry import LineString, Point

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts" / "dev"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def test_vector_formats_3d_stripping_shapefile_warning_and_zip(tmp_path: Path) -> None:
    from river_analysis.io import parse_date_value, read_vector, split_vector_target, write_vector

    line_2d = LineString([(500000.0, 3000000.0), (500500.0, 3000400.0)])
    line_3d = LineString([(500000.0, 3000000.0, 42.5), (500500.0, 3000400.0, 45.0)])
    recs = [{"Date": "2022-10-15", "Uncy_m": 3.0}]

    # GeoPackage, FlatGeobuf, GeoJSON round-trips
    for ext, layer in ((".gpkg", "banks"), (".fgb", None), (".geojson", None)):
        out = tmp_path / f"sample{ext}"
        written = write_vector(str(out), [line_2d], recs, crs=32644, layer=layer)
        vl = read_vector(written)
        assert len(vl) == 1
        assert vl.geometries[0].is_empty is False
        assert parse_date_value(vl.records[0]["Date"]) == datetime.date(2022, 10, 15)

    # KML auto-reprojection from projected CRS -> WGS84 and round-trip read
    kml_path = tmp_path / "sample.kml"
    write_vector(str(kml_path), [line_2d], [{"Name": "reach_1"}], crs=32644)
    assert kml_path.is_file()
    kml_vl = read_vector(str(kml_path))
    assert len(kml_vl) == 1
    assert kml_vl.epsg == 4326

    # 3D Z geometry normalization to 2D on read
    gpkg_3d = tmp_path / "z_test.gpkg"
    write_vector(str(gpkg_3d), [line_3d], [{"Name": "zline"}], crs=32644, layer="z_banks")
    vl_2d = read_vector(str(gpkg_3d), layer="z_banks", force_2d=True)
    assert not vl_2d.geometries[0].has_z

    # Shapefile >10 char field warning + zipped shapefile /vsizip/ read
    shp_path = tmp_path / "warn_test.shp"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        write_vector(str(shp_path), [line_2d], [{"VeryLongFieldName": "val", "Date": "2022-10-15"}], crs=32644)
    assert any("10 characters" in str(w.message) for w in caught)

    zip_path = tmp_path / "bundled_bank.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for sidecar in tmp_path.glob("warn_test.*"):
            zf.write(sidecar, sidecar.name)
    vsi_target, _, _ = split_vector_target(str(zip_path))
    assert vsi_target.startswith("/vsizip/")
    zip_vl = read_vector(str(zip_path))
    assert len(zip_vl) == 1


def test_table_formats_and_extended_date_parsing(tmp_path: Path) -> None:
    from river_analysis.io import parse_date_value, read_table, write_table

    df = pd.DataFrame([{"Reach": "R1", "Rate_m_yr": 4.25}, {"Reach": "R2", "Rate_m_yr": -1.5}])
    for ext in (".csv", ".tsv", ".json"):
        p = tmp_path / f"tbl{ext}"
        write_table(df, str(p))
        loaded = read_table(str(p))
        assert list(loaded["Reach"]) == ["R1", "R2"]
        assert pytest.approx(float(loaded["Rate_m_yr"].iloc[0])) == 4.25

    assert parse_date_value(2020.0) == datetime.date(2020, 1, 1)
    assert parse_date_value("2020-10-15T12:00:00Z") == datetime.date(2020, 10, 15)
    assert parse_date_value("15-Oct-2020") == datetime.date(2020, 10, 15)
    assert parse_date_value("Oct 15, 2020") == datetime.date(2020, 10, 15)


def test_geographic_4326_geojson_auto_utm_in_part2(tmp_path: Path) -> None:
    from river_analysis.change import analyze_bank_change
    from river_analysis.io import write_vector
    from river_analysis.morphometrics import compute_morphometrics

    # Build simple river banks in geographic WGS84 (EPSG:4326) near 78.0E, 29.0N (~150m wide)
    lat_pts = [29.000 + i * 0.001 for i in range(12)]
    rb_geoms, rb_recs, lb_geoms, lb_recs = [], [], [], []
    for yr, lon_shift in ((2016, 0.0), (2020, 0.0002), (2024, 0.0004)):
        rb_geoms.append(LineString([(78.000 + lon_shift, lat) for lat in lat_pts]))
        rb_recs.append({"Date": f"{yr}-10-15", "Uncy_m": 3.0})
        lb_geoms.append(LineString([(78.0015 + lon_shift, lat) for lat in lat_pts]))
        lb_recs.append({"Date": f"{yr}-10-15", "Uncy_m": 3.0})

    lb_json = tmp_path / "lb_4326.geojson"
    rb_json = tmp_path / "rb_4326.geojson"
    write_vector(str(lb_json), lb_geoms, lb_recs, crs=4326)
    write_vector(str(rb_json), rb_geoms, rb_recs, crs=4326)

    out_gpkg = tmp_path / "geo4326_out.gpkg"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        res = analyze_bank_change(
            left_bank=str(lb_json),
            right_bank=str(rb_json),
            transect_spacing=150.0,
            out_transects=f"{out_gpkg}/Transects",
            out_baseline=f"{out_gpkg}/Baseline",
            out_intersects=f"{out_gpkg}/Intersects",
        )
    assert res.reprojected_from_geographic is True
    assert res.reprojected_from_3857 is False
    assert res.n_transects >= 4
    assert any("geographic CRS" in str(w.message) for w in caught)

    morph = compute_morphometrics(
        transects=f"{out_gpkg}/Transects",
        intersects=f"{out_gpkg}/Intersects",
        baseline=f"{out_gpkg}/Baseline",
    )
    assert len(morph["fields_populated"]) == 29


def test_package_release_bundle_contents(tmp_path: Path) -> None:
    import package_release

    ver = package_release.read_package_version()
    out_dir = tmp_path / "release_out"
    zip_path = package_release.create_release_package(version=ver, out_dir=out_dir)
    assert zip_path is not None and zip_path.is_file()
    sums_path = out_dir / "SHA256SUMS.txt"
    assert sums_path.is_file()
    assert zip_path.name in sums_path.read_text(encoding="utf-8")

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        prefix = f"RiverAnalysisTool-v{ver}/"
        for expected in (
            f"{prefix}README.md",
            f"{prefix}toolbox/RiverAnalysisTools.pyt",
            f"{prefix}toolbox/RiverAnalysisTools.pyt.xml",
            f"{prefix}toolbox/RiverAnalysisTools.RiverBodyExtractor.pyt.xml",
            f"{prefix}src/river_analysis/__init__.py",
            f"{prefix}src/river_analysis/io.py",
            f"{prefix}scripts/setup_environment.py",
            f"{prefix}scripts/arcpy_engines/utils_arcpy_shim.py",
            f"{prefix}sample_data/left_bank.shp",
            f"{prefix}LICENSE",
            f"{prefix}LICENSE-DATA",
            f"{prefix}NOTICE",
            f"{prefix}CITATION.cff",
            f"{prefix}.agents/skills/river-analysis/SKILL.md",
            f"{prefix}AGENTS.md",
        ):
            assert expected in names, f"Missing from release bundle: {expected}"

        readme_text = zf.read(f"{prefix}README.md").decode("utf-8").lower()
        assert "dsas" not in readme_text


def test_gpkg_fast_atomic_replace_rtree_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3
    from osgeo import gdal, ogr
    from river_analysis import io as io_mod

    gp = tmp_path / "atomic.gpkg"
    g1 = [LineString([(0.0, 0.0), (10.0, 0.0)]), LineString([(100.0, 100.0), (110.0, 100.0)])]
    r1 = [{"id": 1, "name": "a", "val": 1.5}, {"id": 2, "name": "b", "val": 2.5}]
    io_mod.write_vector(str(gp), g1, r1, crs=32645, layer="lines")

    # Overwrite should use fast SQLite atomic rename and rebuild spatial R-tree
    g2 = [
        LineString([(500.0, 500.0), (520.0, 500.0)]),
        LineString([(1000.0, 1000.0), (1050.0, 1050.0)]),
        LineString([(505.0, 505.0), (510.0, 510.0)]),
    ]
    r2 = [{"id": 10, "name": "x", "val": 10.5}, {"id": 20, "name": "y", "val": 20.5}, {"id": 30, "name": "z", "val": 30.5}]
    io_mod.write_vector(str(gp), g2, r2, crs=32645, layer="lines", overwrite=True)

    # Verify spatial index queries via OGR return the exact subset
    ds = gdal.OpenEx(str(gp), gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayerByName("lines")
    lyr.SetSpatialFilterRect(495.0, 495.0, 525.0, 525.0)
    hits = sorted(int(f.GetField("id")) for f in lyr)
    assert hits == [10, 30]
    lyr.SetSpatialFilter(None)

    # Subsequent OGR insert must execute renamed R-tree & feature-count triggers cleanly
    feat = ogr.Feature(lyr.GetLayerDefn())
    feat.SetField("id", 99)
    feat.SetField("name", "ins")
    feat.SetField("val", 99.0)
    feat.SetGeometry(ogr.CreateGeometryFromWkt("LINESTRING (501 501, 502 502)"))
    lyr.CreateFeature(feat)
    feat = None
    lyr.SyncToDisk()
    ds = None

    with sqlite3.connect(str(gp)) as conn:
        rt_count = conn.execute("SELECT COUNT(*) FROM rtree_lines_geom").fetchone()[0]
        assert rt_count == 4
        fc = conn.execute("SELECT feature_count FROM gpkg_ogr_contents WHERE table_name = 'lines'").fetchone()[0]
        assert fc == 4
        tmp_tables = [
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '__ra_tmp_%'").fetchall()
        ]
        assert tmp_tables == []
        stale_trigs = [
            row[0]
            for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
            if row[1] and "__ra_tmp_" in row[1]
        ]
        assert stale_trigs == []

    # Failed staging write must leave existing target layer untouched
    orig_write = io_mod._write_layer_contents

    def _boom(*args, **kwargs):
        raise RuntimeError("injected staging failure")

    monkeypatch.setattr(io_mod, "_write_layer_contents", _boom)
    with pytest.raises(RuntimeError, match="injected staging failure"):
        io_mod.write_vector(str(gp), g1, r1, crs=32645, layer="lines", overwrite=True)
    monkeypatch.setattr(io_mod, "_write_layer_contents", orig_write)

    vl_after = io_mod.read_vector(str(gp), layer="lines")
    assert len(vl_after) == 4
    assert sorted(int(r["id"]) for r in vl_after.records) == [10, 20, 30, 99]


def test_read_vectors_single_open_and_columnar_dataframe_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from river_analysis import io as io_mod

    gp = tmp_path / "multi.gpkg"
    df_pts = pd.DataFrame(
        {
            "tid": [1, 2, 3],
            "val": [1.5, float("nan"), 3.5],
            "flag": [True, False, True],
            "label": ["a", "b", "c"],
            "geometry": [Point(0.0, 0.0), Point(1.0, 1.0), Point(2.0, 2.0)],
        }
    )
    df_tbl = pd.DataFrame({"k": ["r1", "r2"], "score": [0.25, 0.75]})

    def _forbid_to_dict(*args, **kwargs):
        raise AssertionError("DataFrame.to_dict must not be called on columnar write path")

    monkeypatch.setattr(pd.DataFrame, "to_dict", _forbid_to_dict)
    io_mod.write_vector(str(gp), df_pts, crs=32645, layer="pts")
    io_mod.write_table(df_tbl, str(gp), layer="tbl")
    monkeypatch.undo()

    open_calls = 0
    orig_open = io_mod._open_ogr_ds

    def _counting_open(*args, **kwargs):
        nonlocal open_calls
        open_calls += 1
        return orig_open(*args, **kwargs)

    monkeypatch.setattr(io_mod, "_open_ogr_ds", _counting_open)
    layers = io_mod.read_vectors(str(gp), ["pts", "tbl"])
    assert open_calls == 1
    assert set(layers.keys()) == {"pts", "tbl"}
    assert len(layers["pts"]) == 3
    assert layers["pts"].records[1]["val"] is None
    assert len(layers["tbl"]) == 2
    assert layers["tbl"].records[0]["k"] == "r1"


def test_compute_local_scale_factors_caches_pyproj_objects() -> None:
    from river_analysis.crs import _get_scale_factor_objects, compute_local_scale_factors

    _get_scale_factor_objects.cache_clear()
    pts = [Point(500000.0, 3000000.0), Point(510000.0, 3005000.0)]
    lk1, ak1 = compute_local_scale_factors(pts, "EPSG:32645")
    info1 = _get_scale_factor_objects.cache_info()
    lk2, ak2 = compute_local_scale_factors(pts, "EPSG:32645")
    info2 = _get_scale_factor_objects.cache_info()
    assert info1.misses == 1
    assert info2.misses == 1
    assert info2.hits >= 1
    assert lk1.tolist() == pytest.approx(lk2.tolist())
    assert ak1.tolist() == pytest.approx(ak2.tolist())


def test_analytics_worker_plan_and_scoped_thread_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    from river_analysis._resources import (
        AnalyticsWorkerPlan,
        HardwareProfile,
        compute_analytics_worker_plan,
        scoped_thread_limits,
    )

    monkeypatch.delenv("RIVER_ANALYSIS_MAX_WORKERS", raising=False)
    monkeypatch.delenv("OMP_NUM_THREADS", raising=False)

    hw16 = HardwareProfile(
        physical_cores=16,
        logical_cores=32,
        total_ram_gb=64.0,
        available_ram_gb=50.0,
        free_disk_gb=100.0,
    )
    # No arbitrary min(6, ...) cap for thread_geos when cores & RAM allow
    p_geos = compute_analytics_worker_plan(n_tasks=12, mode="thread_geos", est_gb_per_worker=0.5, hw=hw16)
    assert isinstance(p_geos, AnalyticsWorkerPlan)
    assert p_geos.outer_workers == 12
    assert p_geos.inner_threads == 1

    # ml_cv small n_rows forces inner_threads=1
    p_ml_small = compute_analytics_worker_plan(n_tasks=8, n_rows=500, mode="ml_cv", hw=hw16)
    assert p_ml_small.outer_workers == 8
    assert p_ml_small.inner_threads == 1

    # ml_cv large n_rows splits outer*inner <= physical_cores
    p_ml_big = compute_analytics_worker_plan(n_tasks=4, n_rows=12000, mode="ml_cv", hw=hw16)
    assert p_ml_big.outer_workers == 4
    assert p_ml_big.inner_threads == 4
    assert p_ml_big.outer_workers * p_ml_big.inner_threads <= hw16.physical_cores

    # RAM headroom limits outer_workers cleanly
    hw_tight = HardwareProfile(
        physical_cores=16,
        logical_cores=32,
        total_ram_gb=16.0,
        available_ram_gb=3.2,
        free_disk_gb=50.0,
    )
    p_tight = compute_analytics_worker_plan(n_tasks=12, mode="thread_geos", est_gb_per_worker=0.5, hw=hw_tight)
    assert p_tight.outer_workers == 2  # (3.2 - max(2.0, 1.6)) // 0.5 == 2

    # Caller-pinned env vars honored
    monkeypatch.setenv("RIVER_ANALYSIS_MAX_WORKERS", "3")
    monkeypatch.setenv("OMP_NUM_THREADS", "2")
    p_env = compute_analytics_worker_plan(n_tasks=12, n_rows=12000, mode="ml_cv", hw=hw16)
    assert p_env.outer_workers == 3
    assert p_env.inner_threads == 2

    # Context manager is safe whether threadpoolctl is installed or not
    with scoped_thread_limits(1) as lim:
        assert lim == 1
