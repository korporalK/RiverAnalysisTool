# -*- coding: utf-8 -*-
"""Unit tests for Tool 2.5 (river_analysis.planform): polygon budgets & braiding."""
from __future__ import annotations

from pathlib import Path

import pyproj
import pytest
from shapely.geometry import LineString, Polygon

from river_analysis import PlanformBudgetResult, analyze_planform_budget
from river_analysis.crs import compute_local_scale_factors
from river_analysis.io import read_vector, write_vector


def test_planform_shifting_rectangle_with_island_hole_exact_math(tmp_path: Path) -> None:
    """
    Synthetic 1000 m x 200 m channel shifting right by 50 m over 2 years (with a 200 m x 50 m
    mid-channel island hole in epoch 1 and shifted island in epoch 2).
    """
    crs = "EPSG:32645"  # Centered at x=500,000 (k ~ 0.9996)
    x0 = 500000.0
    y0 = 2700000.0

    # Epoch 1 (2020): outer [x0, x0+200] x [y0, y0+1000], island [x0+75, x0+125] x [y0+400, y0+600]
    ext1 = [(x0, y0), (x0 + 200, y0), (x0 + 200, y0 + 1000), (x0, y0 + 1000)]
    hole1 = [(x0 + 75, y0 + 400), (x0 + 125, y0 + 400), (x0 + 125, y0 + 600), (x0 + 75, y0 + 600)]
    p1 = Polygon(ext1, holes=[hole1])

    # Epoch 2 (2022): shifted +50 m in X (outer [x0+50, x0+250], no island -> single thread)
    ext2 = [(x0 + 50, y0), (x0 + 250, y0), (x0 + 250, y0 + 1000), (x0 + 50, y0 + 1000)]
    p2 = Polygon(ext2)

    poly_gpkg = tmp_path / "river.gpkg"
    cl_gpkg = tmp_path / "cl.gpkg"
    write_vector(
        str(poly_gpkg),
        [p1, p2],
        [{"Date": "2020-01-01"}, {"Date": "2022-01-01"}],
        crs=crs,
        layer="polys",
    )
    write_vector(
        str(cl_gpkg),
        [
            LineString([(x0 + 100, y0), (x0 + 100, y0 + 1000)]),
            LineString([(x0 + 150, y0), (x0 + 150, y0 + 1000)]),
        ],
        [{"Date": "2020-01-01"}, {"Date": "2022-01-01"}],
        crs=crs,
        layer="cl",
    )

    out_chg = tmp_path / "change.gpkg"
    out_csv = tmp_path / "budget.csv"
    res = analyze_planform_budget(
        river_polygons=str(poly_gpkg),
        centerlines=str(cl_gpkg),
        polygons_layer="polys",
        centerlines_layer="cl",
        date_field="Date",
        period_mode="Consecutive",
        out_change_polygons=str(out_chg),
        out_csv_path=str(out_csv),
        lod_m=15.0,
    )
    assert isinstance(res, PlanformBudgetResult)
    assert out_csv.exists()
    chg_vl = read_vector(str(out_chg))
    assert {r["Change_Class"] for r in chg_vl.records} == {"Erosion", "Accretion", "Unchanged"}

    ep = res.epoch_metrics_df.set_index("Epoch")
    # Account for exact UTM central meridian scale factor (~0.9996 linear, ~0.9992 areal)
    lk, ak = compute_local_scale_factors([p1], pyproj.CRS.from_user_input(crs))
    exp_env_km2 = 0.200 / float(ak[0])
    exp_isl_km2 = 0.010 / float(ak[0])
    exp_wet1_km2 = 0.190 / float(ak[0])
    exp_len_km = 1.000 / float(lk[0])

    assert ep.loc["2020", "Envelope_Area_km2"] == pytest.approx(exp_env_km2, rel=1e-3)
    assert ep.loc["2020", "Island_Area_km2"] == pytest.approx(exp_isl_km2, rel=1e-3)
    assert ep.loc["2020", "Wetted_Water_Area_km2"] == pytest.approx(exp_wet1_km2, rel=1e-3)
    assert ep.loc["2020", "Island_Count"] == 1
    assert ep.loc["2020", "Island_Area_Fraction"] == pytest.approx(0.05, rel=1e-3)
    assert ep.loc["2020", "Reach_Length_km"] == pytest.approx(exp_len_km, rel=1e-3)
    assert ep.loc["2020", "Mean_Bank_to_Bank_Width_m"] == pytest.approx(200.0 / float(lk[0]), rel=1e-3)
    assert ep.loc["2020", "Mean_Effective_Width_m"] == pytest.approx(190.0 / float(lk[0]), rel=1e-3)
    # 2020 has an island across ~20% of reach -> BI > 1.0; 2022 has no island -> BI == 1.0
    assert ep.loc["2020", "Braiding_Intensity_Index"] > 1.1
    assert ep.loc["2022", "Braiding_Intensity_Index"] == pytest.approx(1.0, abs=1e-6)

    b = res.period_budgets_df.iloc[0]
    # Erosion = right 50m strip (0.050 km2) + vanished island (0.010 km2) = 0.060 km2 (scaled)
    # Accretion = left 50m strip (0.050 km2)
    # Unchanged = 0.140 km2
    assert b["Erosion_Area_km2"] == pytest.approx(0.060 / float(ak[0]), rel=1e-3)
    assert b["Accretion_Area_km2"] == pytest.approx(0.050 / float(ak[0]), rel=1e-3)
    assert b["Unchanged_Area_km2"] == pytest.approx(0.140 / float(ak[0]), rel=1e-3)
    assert b["Gross_Reworking_Area_km2"] == pytest.approx(b["Erosion_Area_km2"] + b["Accretion_Area_km2"], rel=1e-9)
    assert b["Net_Area_Change_km2"] == pytest.approx(b["Erosion_Area_km2"] - b["Accretion_Area_km2"], rel=1e-9)
    assert b["Channel_Turnover_Rate_per_yr"] > 0.0
    assert b["Mean_Lateral_Mobility_m_yr"] > 0.0


def test_planform_lod_sliver_filtering_and_local_areal_k(tmp_path: Path) -> None:
    """Sub-LoD 10 m sliver disappears under lod_m=15 m; off-meridian custom TM areal_k removes area inflation."""
    tm_crs = pyproj.CRS.from_proj4(
        "+proj=tmerc +lat_0=29.20357 +lon_0=94.121565 +k=0.9998 +x_0=500000 +y_0=0 +datum=WGS84 +units=m +no_defs"
    )
    tf = pyproj.Transformer.from_crs("EPSG:4326", tm_crs, always_xy=True).transform
    cx, cy = tf(82.44, 30.20)  # Far west where areal_k ~ 1.0313

    # 1000 x 200 rectangle shifting by only 10 m (< lod_m=15 m)
    p1 = Polygon([(cx, cy), (cx + 200, cy), (cx + 200, cy + 1000), (cx, cy + 1000)])
    p2 = Polygon([(cx + 10, cy), (cx + 210, cy), (cx + 210, cy + 1000), (cx + 10, cy + 1000)])
    _, ak = compute_local_scale_factors([p1], tm_crs)
    assert ak[0] > 1.03

    gpkg = tmp_path / "tm_sliver.gpkg"
    write_vector(
        str(gpkg),
        [p1, p2],
        [{"Date": "2020-01-01"}, {"Date": "2022-01-01"}],
        crs=tm_crs,
        layer="polys",
    )
    res = analyze_planform_budget(str(gpkg), polygons_layer="polys", lod_m=15.0)
    b = res.period_budgets_df.iloc[0]
    raw_ero_km2 = 0.010
    assert b["Erosion_Area_km2"] < raw_ero_km2 * 0.98  # corrected down by areal_k > 1.03
    assert b["Erosion_Area_km2"] == pytest.approx(raw_ero_km2 / float(ak[0]), rel=1e-3)
    assert b["LoD_Filtered_Erosion_km2"] == pytest.approx(0.0, abs=1e-9)
    assert b["LoD_Filtered_Accretion_km2"] == pytest.approx(0.0, abs=1e-9)


def test_lod_filter_slivers_exact_prefilter_equivalence() -> None:
    """Isoperimetric pre-filter matches naive buffer(-r).buffer(r).intersection(pg) exactly."""
    from shapely.geometry import MultiPolygon, Point
    from river_analysis.planform import _extract_polygonal, _lod_filter_slivers

    lod_m = 15.0
    half = 0.5 * lod_m
    tiny_disk = Point(0.0, 0.0).buffer(half * 0.85, resolution=32)  # area < pi * half^2
    thin_sliver = Polygon([(100, 0), (108, 0), (108, 500), (100, 500)])  # area > pi * half^2, width 8 < 15
    valid_block = Polygon([(200, 0), (260, 0), (260, 60), (200, 60)])  # survives opening
    l_shape = Polygon([(400, 0), (450, 0), (450, 20), (420, 20), (420, 60), (400, 60)])
    combo = MultiPolygon([tiny_disk, thin_sliver, valid_block, l_shape])

    for geom in (tiny_disk, thin_sliver, valid_block, l_shape, combo):
        got = _lod_filter_slivers(geom, lod_m, validated=True)
        opened = geom.buffer(-half, join_style=1).buffer(half, join_style=1)
        expected = None if opened.is_empty else _extract_polygonal(opened.intersection(geom))
        if expected is None:
            assert got is None
        else:
            assert got is not None
            assert got.area == pytest.approx(expected.area, rel=1e-9, abs=1e-9)
            assert got.symmetric_difference(expected).area == pytest.approx(0.0, abs=1e-7)


def test_compute_braiding_intensity_returns_nan_with_warning_on_empty_or_failed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Empty, degenerate, disjoint, or failing intersections must return NaN + warning, never 1.0."""
    import logging
    import math
    from unittest import mock

    from shapely.geometry import Polygon as ShpPolygon
    from river_analysis.planform import _compute_braiding_intensity

    valid_poly = Polygon([(0, 0), (100, 0), (100, 500), (0, 500)])
    valid_axis = LineString([(50, 0), (50, 500)])
    far_axis = LineString([(10000, 0), (10000, 500)])

    cases = [
        ("empty_wetted", ShpPolygon(), valid_axis),
        ("none_axis", valid_poly, None),
        ("zero_len_axis", valid_poly, LineString([(50, 0), (50, 0)])),
        ("disjoint_axis", valid_poly, far_axis),
    ]
    for label, wetted, axis in cases:
        with caplog.at_level(logging.WARNING, logger="river_analysis.planform"):
            caplog.clear()
            bi = _compute_braiding_intensity(wetted, axis, approx_width_m=50.0)
        assert math.isnan(bi), f"{label} returned {bi} instead of NaN"
        assert any("Braiding intensity unavailable" in rec.message for rec in caplog.records), (
            f"{label} did not emit a warning"
        )

    # Simulated intersection exception
    with (
        caplog.at_level(logging.WARNING, logger="river_analysis.planform"),
        mock.patch("river_analysis.planform.shapely.intersection", side_effect=RuntimeError("boom")),
    ):
        caplog.clear()
        bi_err = _compute_braiding_intensity(valid_poly, valid_axis, approx_width_m=50.0)
    assert math.isnan(bi_err)
    assert any("intersection failed" in rec.message for rec in caplog.records)


def test_compute_braiding_intensity_hairpin_switchback_uses_local_span() -> None:
    """
    A single-thread hairpin switchback (narrow channel bending sharply back parallel
    to itself) must report BI == 1.0 instead of inflating by casting reach-bbox-diagonal
    rays across the opposite limb.
    """
    from shapely.geometry import LineString as ShpLine
    from river_analysis.planform import _compute_braiding_intensity

    # U-shaped single-thread centerline: 20 km long legs separated by 4 km, width = 200 m.
    # Old bbox-diagonal * 0.5 span (~10.2 km) sliced straight across the opposite leg!
    axis = ShpLine([(0.0, 0.0), (0.0, 20000.0), (4000.0, 20000.0), (4000.0, 0.0)])
    wetted = axis.buffer(100.0, cap_style=2, join_style=2)  # 200 m wide single thread
    bi = _compute_braiding_intensity(wetted, axis, approx_width_m=200.0, n_samples=25)
    assert bi == pytest.approx(1.0, abs=1e-6)



def test_planform_year_only_period_combinations_and_errors(tmp_path: Path) -> None:
    """Year-only period_combinations resolve non-Jan-1 dates; ambiguous/unmatched raise ValueError."""
    x0, y0 = 500000.0, 2700000.0
    p1 = Polygon([(x0, y0), (x0 + 200, y0), (x0 + 200, y0 + 1000), (x0, y0 + 1000)])
    p2 = Polygon([(x0 + 50, y0), (x0 + 250, y0), (x0 + 250, y0 + 1000), (x0 + 50, y0 + 1000)])
    gpkg = tmp_path / "year_only_pf.gpkg"
    write_vector(
        str(gpkg),
        [p1, p2],
        [{"Date": "15/10/1996"}, {"Date": "15/10/2000"}],
        crs="EPSG:32645",
        layer="polys",
    )

    res = analyze_planform_budget(
        river_polygons=str(gpkg),
        polygons_layer="polys",
        date_field="Date",
        period_combinations=[("1996", "2000")],
    )
    assert len(res.period_budgets_df) == 1
    assert res.period_budgets_df.iloc[0]["Period"] == "1996_2000"
    assert res.period_budgets_df.iloc[0]["Start_Date"] == "1996-10-15"
    assert res.period_budgets_df.iloc[0]["End_Date"] == "2000-10-15"

    with pytest.raises(ValueError, match="Available survey dates"):
        analyze_planform_budget(
            river_polygons=str(gpkg),
            polygons_layer="polys",
            date_field="Date",
            period_combinations=[("1980", "1985")],
        )

    # Ambiguous year-only token (two dates in 2020)
    gpkg_amb = tmp_path / "ambig_pf.gpkg"
    write_vector(
        str(gpkg_amb),
        [p1, p2],
        [{"Date": "2020-03-15"}, {"Date": "2020-10-15"}],
        crs="EPSG:32645",
        layer="polys",
    )
    with pytest.raises(ValueError, match="Ambiguous year-only period token"):
        analyze_planform_budget(
            river_polygons=str(gpkg_amb),
            polygons_layer="polys",
            date_field="Date",
            period_combinations=[("2020", "2021")],
        )
