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
    pyt_path = str(REPO_ROOT / "toolbox" / "RiverAnalysisTools.pyt")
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

    fake_env = types.SimpleNamespace(
        workspace=None,
        scratchGDB=None,
        scratchFolder=str(tmp_path),
        overwriteOutput=True,
    )
    monkeypatch.setattr(mod.arcpy, "env", fake_env, raising=False)
    resolved = mod._resolve_default_output_container(None, "unit_fallback.gpkg")
    assert os.path.basename(resolved) == "unit_fallback.gpkg"
    assert os.path.isabs(resolved)
    assert os.path.normpath(os.path.dirname(resolved)) != os.path.normpath(r"C:\Program Files\ArcGIS\Pro\bin")

    # Explicit GDB workspace should be honored
    fake_gdb = tmp_path / "ws.gdb"
    fake_gdb.mkdir()
    fake_env.workspace = str(fake_gdb)
    assert os.path.normpath(mod._resolve_default_output_container(None, "unit_fallback.gpkg")) == os.path.normpath(
        str(fake_gdb)
    )


def test_chunked_nanmedian_matches_numpy_with_nans():
    import warnings
    from concurrent.futures import ThreadPoolExecutor
    import numpy as np
    from river_analysis._stac_ingest import _chunked_nanmedian

    rng = np.random.default_rng(42)
    arrays = [rng.uniform(0.0, 1.0, size=(37, 29)).astype(np.float32) for _ in range(7)]
    for a in arrays:
        mask = rng.random((37, 29)) < 0.3
        a[mask] = np.nan
    # Force an all-NaN strip [4:9] plus single all-NaN pixel
    for a in arrays:
        a[4:9, :] = np.nan
        a[20, 11] = np.nan

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        expected = np.nanmedian(np.stack(arrays, axis=0), axis=0).astype(np.float32)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        actual_strip = _chunked_nanmedian(arrays, chunk_rows=5)
        actual_budget = _chunked_nanmedian(arrays, max_elements_per_chunk=500)
        with ThreadPoolExecutor(max_workers=4) as pool:
            par_results = list(pool.map(lambda _: _chunked_nanmedian(arrays, chunk_rows=4), range(4)))
    assert not caught, f"Unexpected RuntimeWarnings: {[str(w.message) for w in caught]}"

    assert actual_strip.dtype == np.float32
    assert actual_strip.shape == expected.shape
    np.testing.assert_allclose(actual_strip, expected, rtol=1e-6, atol=1e-6, equal_nan=True)
    np.testing.assert_allclose(actual_budget, expected, rtol=1e-6, atol=1e-6, equal_nan=True)
    for res in par_results:
        np.testing.assert_allclose(res, expected, rtol=1e-6, atol=1e-6, equal_nan=True)

    single = _chunked_nanmedian([arrays[0]])
    np.testing.assert_allclose(single, arrays[0], equal_nan=True)

    with pytest.raises(ValueError, match="shape mismatch"):
        _chunked_nanmedian([arrays[0], np.zeros((10, 10), dtype=np.float32)])


def test_adhoc_corridor_tiling_from_coords():
    from river_analysis._tiling import generate_corridor_tiles_from_coords

    # ~240 km reach along Po valley (lon 9.0 -> 12.1 at ~45.05 N) should split into overlapping 50 km tiles
    long_coords = [(9.0 + 0.31 * i, 45.05 + 0.01 * ((-1) ** i)) for i in range(11)]
    tiles = generate_corridor_tiles_from_coords(
        long_coords, tile_length_km=50.0, overlap_km=6.0, corridor_buffer_km=10.0
    )
    assert len(tiles) >= 4
    assert all(t["bbox"][2] - t["bbox"][0] < 1.2 for t in tiles)

    # Short ~5 km reach stays a single tight tile
    short_coords = [(10.0, 45.05), (10.06, 45.05)]
    short_tiles = generate_corridor_tiles_from_coords(
        short_coords, tile_length_km=50.0, overlap_km=6.0, corridor_buffer_km=10.0
    )
    assert len(short_tiles) == 1


def test_stac_and_extraction_progress_logging(caplog, monkeypatch):
    import logging
    from river_analysis import _stac_ingest, extraction

    monkeypatch.setattr(logging.getLogger("river_analysis"), "propagate", True)
    with caplog.at_level(logging.INFO, logger="river_analysis"):
        _stac_ingest.logger.info("[STAC test_tile 2022] Selected 2 date(s)")
        extraction.logger.info("Tool 1.1 extract_banklines starting: river=test")

    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "[STAC test_tile 2022] Selected 2 date(s)" in joined
    assert "Tool 1.1 extract_banklines starting: river=test" in joined
