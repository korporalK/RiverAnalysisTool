# -*- coding: utf-8 -*-
"""
No-GEE Sentinel-2 + Copernicus DEM river analysis pipeline package.

Provides canonical benchmark reach definitions, UTM grid specification,
and Stage 1-2 ingestion, masking, and compositing modules.
"""

from dataclasses import dataclass
import os
from typing import Any, Dict, Tuple


_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_PACKAGE_DIR, "..", "..", ".."))
_RIVER_INPUTS_DIR = os.path.join(_REPO_ROOT, "river_inputs-20261109T053205Z-1-001", "river_inputs")


@dataclass
class GridSpec:
    """Snapped raster grid specification in a projected UTM CRS."""

    crs_epsg: int
    gt: Tuple[float, ...]
    width: int
    height: int
    res_m: float

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        """Return (xmin, ymin, xmax, ymax) in projected CRS units."""
        xmin = float(self.gt[0])
        ymax = float(self.gt[3])
        xmax = xmin + float(self.width) * float(self.gt[1])
        ymin = ymax + float(self.height) * float(self.gt[5])
        return (xmin, ymin, xmax, ymax)

    @property
    def epsg_str(self) -> str:
        """Return EPSG authority string (e.g. 'EPSG:32644')."""
        return f"EPSG:{self.crs_epsg}"


BENCHMARK_REACHES: Dict[str, Dict[str, Any]] = {
    "gorge_test": {
        "bbox_wgs84": (78.34, 29.99, 78.68, 30.20),
        "crs_epsg": 32644,
        "ref_mask_path": os.path.join(_RIVER_INPUTS_DIR, "gorge_test_2022_masks(1).tif"),
        "ref_dem_path": os.path.join(_RIVER_INPUTS_DIR, "gorge_test_dem.tif"),
        "ref_config_path": os.path.join(_RIVER_INPUTS_DIR, "gorge_test_2022_config(1).csv"),
    },
    "piedmont_test": {
        "bbox_wgs84": (78.06, 29.74, 78.42, 30.20),
        "crs_epsg": 32644,
        "ref_mask_path": os.path.join(_RIVER_INPUTS_DIR, "piedmont_test_2022_masks.tif"),
        "ref_dem_path": os.path.join(_RIVER_INPUTS_DIR, "piedmont_test_dem.tif"),
        "ref_config_path": os.path.join(_RIVER_INPUTS_DIR, "piedmont_test_2022_config(1).csv"),
    },
    "zamania_test": {
        "bbox_wgs84": (83.05, 25.25, 83.38, 25.62),
        "crs_epsg": 32644,
        "ref_mask_path": os.path.join(_RIVER_INPUTS_DIR, "zamania_test_2022_masks.tif"),
        "ref_dem_path": os.path.join(_RIVER_INPUTS_DIR, "zamania_test_dem.tif"),
        "ref_config_path": os.path.join(_RIVER_INPUTS_DIR, "zamania_test_2022_config(1).csv"),
    },
    "patna_wide": {
        "bbox_wgs84": (84.82, 25.50, 85.30, 25.82),
        "crs_epsg": 32645,
        "ref_mask_path": os.path.join(_RIVER_INPUTS_DIR, "patna_wide_2022_masks.tif"),
        "ref_dem_path": os.path.join(_RIVER_INPUTS_DIR, "patna_wide_dem.tif"),
        "ref_config_path": os.path.join(_RIVER_INPUTS_DIR, "patna_wide_2022_config.csv"),
    },
}

__all__ = ["BENCHMARK_REACHES", "GridSpec"]
