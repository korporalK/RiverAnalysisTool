# -*- coding: utf-8 -*-
"""
Shared pytest configuration, Windows GDAL/PROJ environment isolation, and
deterministic category markers (`fast`, `docs`, `toolbox`, `io`, `extraction`,
`analysis`, `forecast`, `parity`, `slow`, `local_data`).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, Set, Tuple

import pytest

# Ensure src-layout `river_analysis` and `scripts` packages resolve without editable install
_REPO_ROOT = Path(__file__).resolve().parent.parent
for _p in (
    str(_REPO_ROOT / "src"),
    str(_REPO_ROOT / "scripts" / "arcpy_engines"),
    str(_REPO_ROOT / "scripts" / "pipelines"),
    str(_REPO_ROOT),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Fix ArcGIS Pro vs PostGIS PROJ database conflict on Windows before osgeo/pyproj import
_ARCGIS_GDALDATA = Path(r"C:\Program Files\ArcGIS\Pro\Resources\pedata\gdaldata")
if os.name == "nt" and _ARCGIS_GDALDATA.is_dir():
    os.environ["PROJ_DATA"] = str(_ARCGIS_GDALDATA)
    os.environ["PROJ_LIB"] = str(_ARCGIS_GDALDATA)

# Module filename -> category markers applied automatically during collection
_FILE_MARKERS: Dict[str, Tuple[str, ...]] = {
    "test_docs_site_build.py": ("fast", "docs"),
    "test_toolbox_metadata_and_validation.py": ("fast", "toolbox"),
    "test_io_compatibility_and_packaging.py": ("fast", "io"),
    "test_data_pack.py": ("fast", "io"),
    "test_runtime_and_logging.py": ("fast", "toolbox"),
    "test_utils_config.py": ("fast", "extraction"),
    "test_utils_crs.py": ("fast", "analysis"),
    "test_native_config_and_ux.py": ("extraction",),
    "test_nogee_pipeline.py": ("extraction",),
    "test_dual_track_9step.py": ("extraction", "parity"),
    "test_international_rivers_9step.py": ("extraction", "slow"),
    "test_phase6_phase7_extractions.py": ("extraction", "slow"),
    "test_benchmark_parity.py": ("parity", "slow", "local_data"),
    "test_pylib_zero_arcpy.py": ("extraction", "analysis", "forecast", "slow"),
    "test_pylib_vs_toolbox_parity.py": ("parity", "analysis", "forecast", "slow"),
    "test_brahmaputra_static_datum.py": ("extraction", "analysis"),
}

_LOCAL_DEM_TEST_NAMES: Set[str] = {
    "test_ganga_2020_dem_vrt_and_gee_script",
    "test_brahmaputra_centerline_qa_and_majuli_exclusion",
    "test_brahmaputra_stations_and_dem_vrts",
}

_SLOW_TEST_NAMES: Set[str] = {
    "test_extract_banklines_inline_config_and_export_yaml",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Applies category markers uniformly so dev runs and CI select cleanly."""
    for item in items:
        fname = Path(str(item.fspath)).name
        for mark_name in _FILE_MARKERS.get(fname, ()):
            item.add_marker(getattr(pytest.mark, mark_name))

        base_name = item.name.split("[", 1)[0]
        if base_name in _LOCAL_DEM_TEST_NAMES:
            item.add_marker(pytest.mark.local_data)
        if base_name in _SLOW_TEST_NAMES:
            item.add_marker(pytest.mark.slow)
        elif fname == "test_native_config_and_ux.py":
            item.add_marker(pytest.mark.fast)
