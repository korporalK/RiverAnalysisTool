# -*- coding: utf-8 -*-
"""
river_analysis._logging
=======================

Centralized logging configuration, ArcPy message forwarding, and runtime
environment diagnostics (`doctor`) for the `river_analysis` library, CLI,
and `RiverAnalysisTools.pyt`.
"""

from __future__ import annotations

import contextlib
import datetime
import importlib
import importlib.util
import io
import logging
import os
import platform
from importlib import metadata as importlib_metadata
import sys
import tempfile
import threading
import warnings
from typing import Any, Dict, List, Optional, Sequence, Tuple

REQUIRED_MODULES: Tuple[str, ...] = (
    "numpy",
    "scipy",
    "shapely",
    "pyproj",
    "osgeo",
    "pandas",
    "yaml",
    "requests",
    "sklearn",
    "matplotlib",
    "click",
)

OPTIONAL_MODULES: Tuple[str, ...] = (
    "rasterio",
    "fiona",
    "geopandas",
    "arcpy",
)

REQUIRED_OGR_DRIVERS: Tuple[str, ...] = (
    "GPKG",
    "OpenFileGDB",
    "ESRI Shapefile",
    "GeoJSON",
)

EXTENDED_OGR_DRIVERS: Tuple[str, ...] = (
    "FlatGeobuf",
    "KML",
    "Parquet",
    "GML",
    "GPX",
    "SQLite",
)

_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class _ArcPyLogHandler(logging.Handler):
    """Forwards Python `logging` records to ArcGIS Pro Geoprocessing messages."""

    def __init__(self, arcpy_module: Any) -> None:
        super().__init__()
        self._arcpy = arcpy_module

    def emit(self, record: logging.LogRecord) -> None:
        if self._arcpy is None:
            return
        try:
            msg = self.format(record)
            if record.levelno >= logging.ERROR:
                fn = getattr(self._arcpy, "AddError", None)
            elif record.levelno >= logging.WARNING:
                fn = getattr(self._arcpy, "AddWarning", None)
            else:
                fn = getattr(self._arcpy, "AddMessage", None)
            if callable(fn):
                fn(msg)
        except Exception:
            if threading.current_thread() is threading.main_thread():
                self.handleError(record)


def _close_and_remove_handler(logger: logging.Logger, handler: logging.Handler) -> None:
    try:
        logger.removeHandler(handler)
    finally:
        try:
            handler.close()
        except Exception:
            pass


def configure_logging(
    level: str = "INFO",
    log_file: Optional[str] = None,
    arcpy_module: Any = None,
    logger_name: str = "river_analysis",
    stream: Any = None,
) -> Tuple[logging.Logger, Optional[str]]:
    """
    Configures structured logging for `river_analysis`.

    Safe to call repeatedly: tagged handlers (`_ra_managed`) are replaced cleanly
    so repeated toolbox or CLI calls never accumulate duplicate log lines.
    Returns `(logger, resolved_log_file_path)`.
    """
    logger = logging.getLogger(logger_name)
    lvl = getattr(logging, str(level or "INFO").upper(), logging.INFO)
    logger.setLevel(lvl)

    # Clear previously managed handlers without disturbing external handlers
    for existing in list(logger.handlers):
        if getattr(existing, "_ra_managed", False):
            _close_and_remove_handler(logger, existing)

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_LOG_DATE_FORMAT)

    # Console / stderr stream handler when not strictly using ArcPy message routing,
    # or when caller explicitly provides a stream.
    if stream is not None or arcpy_module is None:
        sh = logging.StreamHandler(stream if stream is not None else sys.stderr)
        sh.setLevel(lvl)
        sh.setFormatter(formatter)
        sh._ra_managed = True  # type: ignore[attr-defined]
        logger.addHandler(sh)

    if arcpy_module is not None:
        ah = _ArcPyLogHandler(arcpy_module)
        ah.setLevel(lvl)
        ah.setFormatter(logging.Formatter("%(name)s | %(message)s"))
        ah._ra_managed = True  # type: ignore[attr-defined]
        logger.addHandler(ah)

    resolved_log_path: Optional[str] = None
    if log_file:
        resolved_log_path = os.path.abspath(os.path.expanduser(str(log_file)))
        parent = os.path.dirname(resolved_log_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        fh = logging.FileHandler(resolved_log_path, mode="a", encoding="utf-8")
        fh.setLevel(min(lvl, logging.DEBUG))
        fh.setFormatter(formatter)
        fh._ra_managed = True  # type: ignore[attr-defined]
        logger.addHandler(fh)

    logger.propagate = False
    return logger, resolved_log_path


def _probe_module(mod_name: str) -> Dict[str, Any]:
    if mod_name == "arcpy":
        mod = sys.modules.get("arcpy")
        if mod is None:
            try:
                spec = importlib.util.find_spec("arcpy")
            except Exception as exc:
                return {
                    "name": mod_name,
                    "ok": False,
                    "version": None,
                    "path": None,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            if spec is None:
                return {
                    "name": mod_name,
                    "ok": False,
                    "version": None,
                    "path": None,
                    "error": "ModuleNotFoundError: No module named 'arcpy'",
                }
            return {
                "name": mod_name,
                "ok": True,
                "version": "installed",
                "path": spec.origin,
                "error": None,
            }
    try:
        mod = sys.modules.get(mod_name) or importlib.import_module(mod_name)
        ver = None
        if mod_name == "osgeo":
            try:
                from osgeo import gdal

                ver = gdal.VersionInfo("RELEASE_NAME")
            except Exception:
                ver = None
        if ver is None and mod_name == "river_analysis":
            # Prefer live module __version__ (sourced from pyproject.toml) over stale site-packages .dist-info
            ver = getattr(mod, "__version__", None)
        if ver is None:
            pkg_dist = {"yaml": "PyYAML", "sklearn": "scikit-learn", "river_analysis": "river-analysis"}.get(mod_name, mod_name)
            try:
                ver = importlib_metadata.version(pkg_dist)
            except Exception:
                ver = getattr(mod, "__version__", None)
        return {
            "name": mod_name,
            "ok": True,
            "version": str(ver) if ver is not None else "installed",
            "path": getattr(mod, "__file__", None),
            "error": None,
        }
    except Exception as exc:
        return {
            "name": mod_name,
            "ok": False,
            "version": None,
            "path": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def collect_environment_diagnostics() -> Dict[str, Any]:
    """Collects Python runtime, library, ArcPy, and dependency diagnostics."""
    ra_info = _probe_module("river_analysis")
    arcpy_info = _probe_module("arcpy")
    arcpy_is_real = False
    arcpy_version = None
    if arcpy_info["ok"]:
        try:
            arcpy_mod = sys.modules.get("arcpy")
            if arcpy_mod is not None and hasattr(arcpy_mod, "GetInstallInfo"):
                info = arcpy_mod.GetInstallInfo() or {}
                arcpy_version = info.get("Version")
                arcpy_is_real = True
        except Exception:
            arcpy_is_real = False

    required = [_probe_module(m) for m in REQUIRED_MODULES]
    optional = [_probe_module(m) for m in OPTIONAL_MODULES]
    missing_required = [r["name"] for r in required if not r["ok"]]

    return {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "platform": platform.platform(),
        "python_executable": sys.executable,
        "python_version": platform.python_version(),
        "river_analysis": ra_info,
        "arcpy_real": arcpy_is_real,
        "arcpy_version": arcpy_version,
        "required_modules": required,
        "optional_modules": optional,
        "missing_required": missing_required,
    }


def _check_ogr_drivers(drivers: Sequence[str] = REQUIRED_OGR_DRIVERS) -> Dict[str, bool]:
    out: Dict[str, bool] = {}
    try:
        from osgeo import ogr

        for drv_name in drivers:
            out[drv_name] = ogr.GetDriverByName(drv_name) is not None
    except Exception:
        for drv_name in drivers:
            out[drv_name] = False
    return out


def _check_writable_dir(path: str) -> Dict[str, Any]:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".ra_write_probe_{os.getpid()}.tmp")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        return {"path": path, "writable": True, "error": None}
    except Exception as exc:
        return {"path": path, "writable": False, "error": f"{type(exc).__name__}: {exc}"}


def run_preflight_checks(
    check_network: bool = False,
    timeout_s: float = 5.0,
) -> Dict[str, Any]:
    """
    Runs end-to-end pre-flight checks on runtime dependencies, GDAL/OGR drivers,
    writable scratch directory, and (optionally) public STAC API endpoints.
    """
    diag = collect_environment_diagnostics()
    ogr_drivers = _check_ogr_drivers(REQUIRED_OGR_DRIVERS)
    extended_ogr_drivers = _check_ogr_drivers(EXTENDED_OGR_DRIVERS)
    missing_drivers = [name for name, ok in ogr_drivers.items() if not ok]

    temp_check = _check_writable_dir(tempfile.gettempdir())
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    gpmessages_dir = os.path.join(repo_root, "GpMessages")
    gpmessages_check = _check_writable_dir(gpmessages_dir) if os.path.isdir(repo_root) else None

    network_checks: List[Dict[str, Any]] = []
    if check_network:
        endpoints = (
            ("Element84 Earth Search STAC", "https://earth-search.aws.element84.com/v1"),
            ("Microsoft Planetary Computer STAC", "https://planetarycomputer.microsoft.com/api/stac/v1"),
        )
        try:
            import requests

            for label, url in endpoints:
                try:
                    resp = requests.get(url, timeout=timeout_s)
                    network_checks.append(
                        {"name": label, "url": url, "ok": resp.status_code < 400, "status": resp.status_code, "error": None}
                    )
                except Exception as exc:
                    network_checks.append(
                        {"name": label, "url": url, "ok": False, "status": None, "error": f"{type(exc).__name__}: {exc}"}
                    )
        except Exception as exc:
            network_checks.append(
                {"name": "requests", "url": None, "ok": False, "status": None, "error": f"{type(exc).__name__}: {exc}"}
            )

    ok = (
        diag["river_analysis"]["ok"]
        and len(diag["missing_required"]) == 0
        and len(missing_drivers) == 0
        and temp_check["writable"]
        and (all(n["ok"] for n in network_checks) if check_network else True)
    )

    return {
        "ok": bool(ok),
        "environment": diag,
        "ogr_drivers": ogr_drivers,
        "extended_ogr_drivers": extended_ogr_drivers,
        "missing_drivers": missing_drivers,
        "temp_dir": temp_check,
        "gp_messages_dir": gpmessages_check,
        "network_checks": network_checks,
    }
