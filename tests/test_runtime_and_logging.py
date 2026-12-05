# -*- coding: utf-8 -*-
"""
Unit tests for centralized logging, diagnostics (`doctor`), GeoPackage `main.`
schema prefix handling, and `RiverAnalysisTools.pyt` runtime bootstrap guards.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import logging
import os
import sys
import types
from pathlib import Path

import pytest
from shapely.geometry import LineString

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _load_pyt_module(name: str = "RiverAnalysisTools_runtime_test"):
    pyt_path = str(REPO_ROOT / "RiverAnalysisTools.pyt")
    loader = importlib.machinery.SourceFileLoader(name, pyt_path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_configure_logging_dedup_and_arcpy_forwarding(tmp_path):
    from river_analysis._logging import configure_logging

    messages = {"info": [], "warn": [], "err": []}
    fake_arcpy = types.SimpleNamespace(
        AddMessage=lambda m: messages["info"].append(str(m)),
        AddWarning=lambda m: messages["warn"].append(str(m)),
        AddError=lambda m: messages["err"].append(str(m)),
    )
    log_file = tmp_path / "test_run.log"

    # Calling twice must not duplicate handlers
    configure_logging(level="INFO", log_file=str(log_file), arcpy_module=fake_arcpy, logger_name="ra_test_logger")
    logger, resolved = configure_logging(
        level="INFO", log_file=str(log_file), arcpy_module=fake_arcpy, logger_name="ra_test_logger"
    )
    try:
        managed = [h for h in logger.handlers if getattr(h, "_ra_managed", False)]
        assert len(managed) == 2  # ArcPy handler + FileHandler

        logger.info("hello info")
        logger.warning("hello warn")
        logger.error("hello error")

        assert len(messages["info"]) == 1 and "hello info" in messages["info"][0]
        assert len(messages["warn"]) == 1 and "hello warn" in messages["warn"][0]
        assert len(messages["err"]) == 1 and "hello error" in messages["err"][0]
    finally:
        for h in list(logger.handlers):
            logger.removeHandler(h)
            h.close()

    txt = Path(resolved).read_text(encoding="utf-8")
    assert "hello info" in txt
    assert "hello warn" in txt
    assert "hello error" in txt


def test_preflight_checks_pass():
    from river_analysis._logging import run_preflight_checks

    report = run_preflight_checks(check_network=False)
    assert report["ok"] is True
    assert report["missing_required"] if "missing_required" in report else report["environment"]["missing_required"] == []
    assert report["ogr_drivers"]["GPKG"] is True
    assert report["ogr_drivers"]["OpenFileGDB"] is True


def test_gpkg_main_schema_prefix_read_and_write(tmp_path):
    from river_analysis.io import get_crs, read_vector, split_vector_target, write_vector

    gpkg_path = tmp_path / "guide_test.gpkg"
    line = LineString([(710000.0, 3190000.0), (710500.0, 3192000.0)])
    write_vector(str(gpkg_path), [line], records=[{"Name": "g1"}], crs=32643, layer="Annual_Centerlines")

    c, lyr, drv = split_vector_target(rf"{gpkg_path}\main.Annual_Centerlines")
    assert drv == "GPKG"
    assert lyr == "Annual_Centerlines"
    assert os.path.normpath(c) == os.path.normpath(str(gpkg_path))

    vl = read_vector(rf"{gpkg_path}\main.Annual_Centerlines")
    assert len(vl) == 1
    assert vl.layer_name == "Annual_Centerlines"
    assert get_crs(rf"{gpkg_path}\main.Annual_Centerlines").to_epsg() == 32643

    with pytest.raises(RuntimeError, match="Available layers"):
        read_vector(str(gpkg_path), layer="NonExistentLayer")


def test_toolbox_runtime_bootstrap_and_default_output_container(monkeypatch, tmp_path):
    mod = _load_pyt_module()
    assert mod._try_import_river_analysis() is not None

    monkeypatch.setattr(mod.arcpy.env, "workspace", None, raising=False)
    monkeypatch.setattr(mod.arcpy.env, "scratchGDB", None, raising=False)
    resolved = mod._resolve_default_output_container(None, "unit_fallback.gpkg")
    assert os.path.basename(resolved) == "unit_fallback.gpkg"
    assert os.path.isabs(resolved)
    assert os.path.normpath(os.path.dirname(resolved)) != os.path.normpath(r"C:\Program Files\ArcGIS\Pro\bin")

    # Explicit GDB workspace should be honored
    fake_gdb = tmp_path / "ws.gdb"
    fake_gdb.mkdir()
    monkeypatch.setattr(mod.arcpy.env, "workspace", str(fake_gdb), raising=False)
    assert os.path.normpath(mod._resolve_default_output_container(None, "unit_fallback.gpkg")) == os.path.normpath(
        str(fake_gdb)
    )
