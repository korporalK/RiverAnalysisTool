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
