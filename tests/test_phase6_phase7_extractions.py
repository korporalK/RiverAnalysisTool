# -*- coding: utf-8 -*-
"""
tests/test_phase6_phase7_extractions.py

Automated QA & regression verification for:
  - Phase 6: Ganga 2020 full-corridor N-tile extraction & 2020–2022 migration kinematics
  - Phase 7: Brahmaputra–Jamuna 2022 & 2024 mega-braidplain extraction, Majuli Island
             negative-control exclusion, & 2022–2024 migration kinematics
"""

from __future__ import annotations

import csv
import json
import os

import pytest
import pyproj
from shapely.geometry import shape
from shapely.ops import transform as shp_transform

import scripts.pipelines.join_full_corridor_banklines as join_mod

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform


def _read_csv_rows(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _read_json(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_phase6_ganga_2020_banklines_and_qa_invariants():
    gdb = os.path.join(REPO_ROOT, "outputs", "ganga", "2020", "Ganga_2020_Banklines.gdb")
    tables_dir = os.path.join(REPO_ROOT, "outputs", "ganga", "2020", "tables")
    if not os.path.isdir(gdb):
        pytest.skip(f"Regional Ganga 2020 GDB not kept locally: {gdb}")

    summary_rows = _read_csv_rows(os.path.join(tables_dir, "full_corridor_joined_summary.csv"))
    assert len(summary_rows) == 2
    for row in summary_rows:
        assert int(row["Is_Simple"]) == 1
        assert int(row["N_Tentacles"]) == 0
        assert int(row["Cross_Bank_Intersections"]) == 0
        assert float(row["Max_Transition_Gap_m"]) < 1e-3
        assert int(row["N_Splice_Junctions"]) == 16
        assert 1800.0 <= float(row["Length_UTM_km"]) <= 2200.0

    qa = _read_json(os.path.join(tables_dir, "phase_qa_report.json"))
    assert qa["min_clearance_m"] >= 10.0
    assert qa["cross_bank_intersections"] == 0
    assert qa["qa_left"]["is_simple"] is True
    assert qa["qa_right"]["is_simple"] is True
    assert qa["qa_left"]["n_tentacles"] == 0
    assert qa["qa_right"]["n_tentacles"] == 0

    # Verify geometries directly from GDB
    jl = join_mod.load_single_line(os.path.join(gdb, "Ganga_2020_Banklines_FullCorridor_Joined_L"))
    jr = join_mod.load_single_line(os.path.join(gdb, "Ganga_2020_Banklines_FullCorridor_Joined_R"))
    assert jl.is_simple and jr.is_simple
    assert not jl.intersects(jr)
    assert jl.distance(jr) >= 10.0


def test_phase6_ganga_2020_2022_migration_and_figure():
    mig_dir = os.path.join(REPO_ROOT, "outputs", "ganga", "migration_2020_2022")
    mig_sum = _read_json(os.path.join(mig_dir, "migration_summary.json"))
    assert mig_sum["river_id"] == "ganga"
    assert mig_sum["year1"] == 2020 and mig_sum["year2"] == 2022
    assert mig_sum["n_transects_valid"] >= 3000
    assert mig_sum["coverage_pct"] >= 90.0
    assert 500.0 <= mig_sum["mean_width_2020_m"] <= 4000.0
    assert 500.0 <= mig_sum["mean_width_2022_m"] <= 4000.0

    csv_rows = _read_csv_rows(os.path.join(mig_dir, "migration_transects_500m.csv"))
    assert len(csv_rows) == mig_sum["n_transects_valid"]
    assert os.path.isfile(os.path.join(mig_dir, "migration_transects_500m.geojson"))

    fig = os.path.join(REPO_ROOT, "outputs", "figures", "ganga_2020_vs_2022_banklines_and_migration.png")
    assert os.path.isfile(fig) and os.path.getsize(fig) > 50_000


@pytest.mark.parametrize("year", [2022, 2024])
def test_phase7_brahmaputra_banklines_qa_and_majuli_exclusion(year: int):
    gdb = os.path.join(
        REPO_ROOT, "outputs", "brahmaputra_jamuna", str(year), f"Brahmaputra_Jamuna_{year}_Banklines.gdb"
    )
    tables_dir = os.path.join(REPO_ROOT, "outputs", "brahmaputra_jamuna", str(year), "tables")
    if not os.path.isdir(gdb):
        pytest.skip(f"Regional Brahmaputra {year} GDB not kept locally: {gdb}")

    summary_rows = _read_csv_rows(os.path.join(tables_dir, "full_corridor_joined_summary.csv"))
    assert len(summary_rows) == 2
    for row in summary_rows:
        assert int(row["Is_Simple"]) == 1
        assert int(row["N_Tentacles"]) == 0
        assert int(row["Cross_Bank_Intersections"]) == 0
        assert float(row["Max_Transition_Gap_m"]) < 1e-3
        assert int(row["N_Splice_Junctions"]) == 6
        assert 950.0 <= float(row["Length_UTM_km"]) <= 1400.0

    qa = _read_json(os.path.join(tables_dir, "phase_qa_report.json"))
    assert qa["min_clearance_m"] >= 20.0
    assert qa["cross_bank_intersections"] == 0
    assert qa["neg_control_violations"] == 0
    assert qa["qa_left"]["is_simple"] is True
    assert qa["qa_right"]["is_simple"] is True
    assert qa["qa_left"]["n_tentacles"] == 0
    assert qa["qa_right"]["n_tentacles"] == 0

    jl = join_mod.load_single_line(os.path.join(gdb, f"Brahmaputra_{year}_Banklines_FullCorridor_Joined_L"))
    jr = join_mod.load_single_line(os.path.join(gdb, f"Brahmaputra_{year}_Banklines_FullCorridor_Joined_R"))
    assert jl.is_simple and jr.is_simple
    assert not jl.intersects(jr)
    assert jl.distance(jr) >= 20.0

    # Strict geometric verification against Majuli Island negative control polygon
    nc_gj = _read_json(os.path.join(REPO_ROOT, "rivers", "brahmaputra_jamuna", "negative_control_masks.geojson"))
    for feat in nc_gj["features"]:
        nc_3857 = shp_transform(TF_4326_TO_3857, shape(feat["geometry"]))
        assert not jl.intersects(nc_3857), f"Brahmaputra {year} Left bank penetrated Majuli exclusion mask"
        assert not jr.intersects(nc_3857), f"Brahmaputra {year} Right bank penetrated Majuli exclusion mask"


def test_phase7_brahmaputra_2022_2024_migration_and_figure():
    mig_dir = os.path.join(REPO_ROOT, "outputs", "brahmaputra_jamuna", "migration_2022_2024")
    mig_sum = _read_json(os.path.join(mig_dir, "migration_summary.json"))
    assert mig_sum["river_id"] == "brahmaputra_jamuna"
    assert mig_sum["year1"] == 2022 and mig_sum["year2"] == 2024
    assert mig_sum["n_transects_valid"] >= 1700
    assert mig_sum["coverage_pct"] >= 90.0
    assert 3000.0 <= mig_sum["mean_width_2022_m"] <= 15000.0
    assert 3000.0 <= mig_sum["mean_width_2024_m"] <= 15000.0

    csv_rows = _read_csv_rows(os.path.join(mig_dir, "migration_transects_500m.csv"))
    assert len(csv_rows) == mig_sum["n_transects_valid"]
    assert os.path.isfile(os.path.join(mig_dir, "migration_transects_500m.geojson"))

    fig = os.path.join(REPO_ROOT, "outputs", "figures", "brahmaputra_2022_vs_2024_banklines_and_proof_windows.png")
    assert os.path.isfile(fig) and os.path.getsize(fig) > 50_000
