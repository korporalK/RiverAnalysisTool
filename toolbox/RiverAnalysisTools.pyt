# -*- coding: utf-8 -*-
# ---------------------------------------------------------------------------
# RiverAnalysisTools.pyt
#
# Master ArcGIS Pro Python Toolbox for RiverAnalysisTool:
#   Part 1 - River Bankline & Polygon Extraction:
#     1.1 Automated River Bankline, Polygon & Centerline Extractor (RiverBodyExtractor)
#   Part 2 - Historical Change & Morphometric Analysis:
#     Track 2A - Transects:
#       2A.1 River Bank Change Analysis (RiverBankChangeAnalysis)
#       2A.2 Custom Period Change Calculator (CustomPeriodChangeCalculator)
#       2A.3 Bankline Morphometrics & Kinematics (BanklineMorphometricsCalculator)
#       2A.4 Fluvial Regime & Channel Dynamics (ChannelDynamicsCalculator)
#     Track 2B - Polygons:
#       2B.1 Planform Budget & Braiding Analyzer (PlanformBudgetAnalyzer)
#   Part 3 - Channel Migration Forecasting, QA & Reporting:
#     3.1 River Channel Migration Forecaster (RiverMigrationForecaster)
#     3.2 Anomaly, Hotspot & QA Screening (AnomalyPOIDetector)
#     3.3 Summary Statistics & Visual Insights (RiverSummaryStatistics)
#
# Compatible with Python 3.9 - 3.13, ArcGIS Pro 3.x+, and headless execution
# via the open-source `river_analysis` library + `utils_arcpy_shim`.
#
# Authors:
#   Aadil Hamid Ganie (aadilhamid3079@gmail.com)
#   Raihan Ahmad Khan (raihanahmadkhan@gmail.com)
# ---------------------------------------------------------------------------

from __future__ import annotations

import datetime
import inspect
import json
import math
import os
import shlex
import sys
import tempfile
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager
import logging
import traceback
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

# ---------------------------------------------------------------------------
# Path Setup: Expose `src/` (river_analysis), `scripts/`, & matching-ABI `.venv`
# ---------------------------------------------------------------------------
_TOOLBOX_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = (
    _TOOLBOX_DIR
    if os.path.isdir(os.path.join(_TOOLBOX_DIR, "src"))
    else os.path.dirname(_TOOLBOX_DIR)
)
_SRC_DIR = os.path.join(_REPO_ROOT, "src")
_SCRIPTS_DIR = os.path.join(_REPO_ROOT, "scripts")
_ENGINES_DIR = os.path.join(_SCRIPTS_DIR, "arcpy_engines")
_PIPELINES_DIR = os.path.join(_SCRIPTS_DIR, "pipelines")
_GITHUB_ISSUES_URL = "https://github.com/korporalK/RiverAnalysisTool/issues/new"
_SUPPORT_DOCS_URL = "https://korporalk.github.io/RiverAnalysisTool/support-and-issues.html"
_LAST_IMPORT_ERROR: Optional[str] = None


def _read_pyvenv_major_minor(venv_root: str) -> Optional[Tuple[int, int]]:
    cfg_path = os.path.join(venv_root, "pyvenv.cfg")
    if not os.path.isfile(cfg_path):
        return None
    try:
        with open(cfg_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                low = line.strip().lower()
                if low.startswith("version_info") or low.startswith("version"):
                    val = line.split("=", 1)[-1].strip()
                    parts = val.split(".")
                    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                        return int(parts[0]), int(parts[1])
    except Exception:
        return None
    return None


def _ensure_runtime_paths() -> None:
    """
    Ensures `src/`, `scripts/`, and (when present for ArcGIS Pro's base
    Python) a matching-ABI `.venv` site-packages directory are on `sys.path`.
    `.venv` site-packages are strictly appended so ArcGIS Pro native `arcpy`,
    `osgeo`, and `numpy` retain priority even if ArcGIS Pro resets `sys.path`
    between tool invocations.
    """
    for p in (_SRC_DIR, _ENGINES_DIR, _PIPELINES_DIR, _SCRIPTS_DIR, _REPO_ROOT, _TOOLBOX_DIR):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)

    candidates: List[str] = []
    extra = os.environ.get("RIVER_ANALYSIS_EXTRA_SITE_PACKAGES", "").strip()
    if extra:
        candidates.append(extra)

    venv_root = os.path.join(_REPO_ROOT, ".venv")
    if os.path.isdir(venv_root):
        venv_mm = _read_pyvenv_major_minor(venv_root)
        if venv_mm is None or venv_mm == sys.version_info[:2]:
            candidates.append(os.path.join(venv_root, "Lib", "site-packages"))
            candidates.append(
                os.path.join(
                    venv_root,
                    "lib",
                    f"python{sys.version_info.major}.{sys.version_info.minor}",
                    "site-packages",
                )
            )

    for sp in candidates:
        if sp and os.path.isdir(sp) and sp not in sys.path:
            sys.path.append(sp)


_ensure_runtime_paths()

# ---------------------------------------------------------------------------
# ArcPy Import with Headless Fallback Shim
# ---------------------------------------------------------------------------
class _ShimFilter:
    """Lightweight Parameter.filter compatible with ArcGIS Pro Parameter API."""

    def __init__(self) -> None:
        self.type: Optional[str] = None
        self.list: List[Any] = []


class _ShimParameter:
    """Fallback Parameter object when running outside ArcGIS Pro."""

    def __init__(
        self,
        displayName: str = "",
        name: str = "",
        datatype: Any = "GPString",
        parameterType: str = "Optional",
        direction: str = "Input",
        category: Optional[str] = None,
        multiValue: bool = False,
    ) -> None:
        self.displayName = displayName
        self.name = name
        self.datatype = datatype
        self.parameterType = parameterType
        self.direction = direction
        self.category = category
        self.multiValue = multiValue
        self.value: Any = None
        self.values: Any = None
        self.altered: bool = False
        self.enabled: bool = True
        self.filter = _ShimFilter()
        self.filters: List[_ShimFilter] = [_ShimFilter(), _ShimFilter()]
        self.columns: List[List[str]] = []
        self._error_message: Optional[str] = None
        self._warning_message: Optional[str] = None

    @property
    def valueAsText(self) -> Optional[str]:
        if self.value is None:
            return None
        return str(self.value)

    def setErrorMessage(self, msg: str) -> None:
        self._error_message = str(msg)

    def setWarningMessage(self, msg: str) -> None:
        self._warning_message = str(msg)

    def clearMessage(self) -> None:
        self._error_message = None
        self._warning_message = None

    def hasError(self) -> bool:
        return bool(self._error_message)

    def hasWarning(self) -> bool:
        return bool(self._warning_message)


try:
    import arcpy  # type: ignore
    ARCPY_NATIVE = True
    if not hasattr(arcpy, "Parameter"):
        arcpy.Parameter = _ShimParameter
except (ImportError, RuntimeError):
    ARCPY_NATIVE = False
    try:
        from scripts.arcpy_engines import utils_arcpy_shim as arcpy  # type: ignore
    except ImportError:
        import types

        arcpy = types.ModuleType("arcpy")  # type: ignore
        arcpy.env = types.SimpleNamespace(overwriteOutput=True, workspace=None, scratchFolder=tempfile.gettempdir())
        arcpy.AddMessage = lambda m: print(m)
        arcpy.AddWarning = lambda m: print(f"WARNING: {m}")
        arcpy.AddError = lambda m: print(f"ERROR: {m}", file=sys.stderr)
    if not hasattr(arcpy, "Parameter"):
        arcpy.Parameter = _ShimParameter

try:
    if getattr(arcpy.env, "overwriteOutput", None) is None:
        arcpy.env.overwriteOutput = True
except Exception:
    pass

try:
    import geopandas as gpd
    from joblib import Parallel, delayed
    import shapely
    from shapely.geometry import LineString, Point, shape
    from shapely.ops import unary_union, substring
    from scipy.stats import linregress
    GEOPANDAS_AVAILABLE = True
    GEOPANDAS_AVAILABLE_MAIN = True
except ImportError:
    GEOPANDAS_AVAILABLE = False
    GEOPANDAS_AVAILABLE_MAIN = False


# ---------------------------------------------------------------------------
# Shared Toolbox Constants, Security Redaction & Path / Credential Helpers
# ---------------------------------------------------------------------------
CAT_PART1 = "Part 1 - River Bankline & Polygon Extraction"
CAT_PART2 = "Part 2 - Historical Change & Morphometric Analysis"
CAT_PART2A = "Part 2 - Track 2A: Transects"
CAT_PART2B = "Part 2 - Track 2B: Polygons"
CAT_PART3 = "Part 3 - Channel Migration Forecasting, QA & Reporting"

EXTRACTION_MODES = [
    "Cloud STAC (Sentinel-2 & Landsat)",
    "Direct Download (Copernicus CDSE + USGS M2M)",
    "Local Imagery Folder",
]

SENSOR_CHOICES = [
    "Auto (Sentinel-2 >=2016, Landsat <2016)",
    "Sentinel-2 L2A (10m)",
    "Landsat 8/9 C2 L2 (30m)",
]

WATER_INDEX_CHOICES = [
    "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    "MNDWI (Green - SWIR1) / (Green + SWIR1)",
    "AWEIsh (Shadow-Penetrating Multi-Band)",
    "AWEInsh (Non-Shadow Multi-Band)",
    "NDWI (Green - NIR) / (Green + NIR)",
]

SECRET_PARAM_NAMES = frozenset({
    "cdse_client_secret",
    "cdse_password",
    "usgs_app_token",
    "pc_subscription_key",
})


def _param_map(parameters: Sequence[Any]) -> Dict[str, Any]:
    """Builds a name -> Parameter lookup dictionary."""
    return {p.name: p for p in parameters}


def _param_text(param: Any) -> str:
    """Safely extracts stripped text value from an ArcPy/shim Parameter."""
    if param is None:
        return ""
    val = getattr(param, "valueAsText", None)
    if val is None and getattr(param, "value", None) is not None:
        val = str(param.value)
    return str(val).strip() if val is not None else ""


def _filter_supported_kwargs(fn: Any, optional_kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Returns only the keys in `optional_kwargs` accepted by `fn`'s signature."""
    sig = inspect.signature(fn)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return dict(optional_kwargs)
    return {k: v for k, v in optional_kwargs.items() if k in sig.parameters}


def _set_advanced_enabled(pm: Dict[str, Any], names: Sequence[str], flag_name: str = "show_advanced_options") -> bool:
    """Toggles `enabled` on progressive-disclosure advanced parameters."""
    show_adv = bool(pm[flag_name].value) if flag_name in pm and pm[flag_name].value is not None else False
    for adv_name in names:
        if adv_name in pm:
            pm[adv_name].enabled = show_adv
    return show_adv


EXTRACTION_MODE_TO_SOURCE_MODE = {
    EXTRACTION_MODES[0]: "nogee_stac",
    EXTRACTION_MODES[1]: "m2m_download",
    EXTRACTION_MODES[2]: "local_tiles",
    # Backward-compatible legacy GUI labels
    "Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)": "nogee_stac",
    "Local Pre-Downloaded Imagery Folder": "local_tiles",
}


def _normalize_extraction_mode(mode_text: Optional[str]) -> str:
    """Maps clean GUI labels, legacy labels, or internal codes to canonical source_mode."""
    raw = str(mode_text or "").strip()
    if not raw:
        return "nogee_stac"
    if raw in EXTRACTION_MODE_TO_SOURCE_MODE:
        return EXTRACTION_MODE_TO_SOURCE_MODE[raw]
    low = raw.lower()
    if "local" in low:
        return "local_tiles"
    if "direct" in low or "m2m" in low or "cdse" in low:
        return "m2m_download"
    return "nogee_stac"


def _validate_mm_dd_text(val: str) -> Optional[str]:
    """Validates an 'MM-DD' seasonal date string; returns an error message or None."""
    s = str(val).strip()
    if len(s) != 5 or s[2] != "-" or not (s[:2].isdigit() and s[3:].isdigit()):
        return f"Expected 'MM-DD' format (for example '10-15'), got {val!r}."
    try:
        datetime.datetime.strptime(f"2020-{s}", "%Y-%m-%d")
    except ValueError:
        return f"Invalid calendar month/day '{s}'. Use 'MM-DD' (for example '11-30')."
    return None


_MONTH_NAME_TO_NUM: Dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def _parse_exclude_months_text(val: str) -> Tuple[List[int], Optional[str]]:
    """Parses comma-separated months (1-12 or month names) into sorted unique ints."""
    raw = str(val or "").strip()
    if not raw:
        return [], None
    months = set()
    for token in raw.split(","):
        tok = token.strip()
        if not tok:
            continue
        low = tok.lower()
        if low in _MONTH_NAME_TO_NUM:
            months.add(_MONTH_NAME_TO_NUM[low])
            continue
        if tok.isdigit():
            num = int(tok)
            if 1 <= num <= 12:
                months.add(num)
                continue
            return [], f"Invalid month '{tok}'. Use integers 1-12 or month names (e.g., '6,7,8,9' or 'Jun,Jul')."
        return [], f"Invalid month token '{tok}'. Use comma-separated integers 1-12 or month names (e.g., '6,7,8,9')."
    return sorted(months), None


def _validate_exclude_months_text(val: str) -> Optional[str]:
    """Validates a comma-separated month exclusion string; returns an error message or None."""
    _, err = _parse_exclude_months_text(val)
    return err


def _months_in_season_window(season_start: str, season_end: str) -> List[int]:
    """Returns calendar month numbers covered by an MM-DD window (supports cross-year wrap)."""
    sm, sd = int(season_start[:2]), int(season_start[3:])
    em, ed = int(season_end[:2]), int(season_end[3:])
    if (em, ed) < (sm, sd):
        if em == sm:
            return list(range(1, 13))
        return list(range(sm, 13)) + list(range(1, em + 1))
    return list(range(sm, em + 1))


def _check_overwrite_output(paths: Sequence[Optional[str]]) -> None:
    """Enforces `arcpy.env.overwriteOutput = False` when outputs already exist."""
    overwrite = getattr(arcpy.env, "overwriteOutput", True)
    if overwrite is not False:
        return
    for p in paths:
        if not p:
            continue
        p_str = str(p).strip()
        if not p_str:
            continue
        exists = False
        try:
            if ARCPY_NATIVE and hasattr(arcpy, "Exists"):
                exists = bool(arcpy.Exists(p_str))
            else:
                # Only treat concrete files (not container .gdb/.gpkg directories) as existing targets
                low = p_str.lower()
                if not low.endswith((".gdb", ".gpkg")):
                    exists = os.path.exists(p_str)
        except Exception:
            exists = False
        if exists:
            raise FileExistsError(
                f"Output already exists and arcpy.env.overwriteOutput is False: {p_str}"
            )


def _resolve_parallel_workers(
    explicit_cores: Optional[int],
    default_workers: Optional[int] = 8,
) -> Optional[int]:
    """
    Resolves worker count from explicit tool `parallel_cores` or ArcGIS Pro's
    `arcpy.env.parallelProcessingFactor` when `parallel_cores` is auto (-1 / None).
    Returns `default_workers` (which may be `None` for hardware auto-sizing)
    when neither explicit cores nor `parallelProcessingFactor` is set.
    """
    if explicit_cores is not None and int(explicit_cores) >= 1:
        return int(explicit_cores)
    ppf = getattr(arcpy.env, "parallelProcessingFactor", None)
    if ppf is not None:
        raw = str(ppf).strip()
        if raw:
            cpu_count = os.cpu_count() or 4
            if raw.endswith("%"):
                try:
                    pct = float(raw[:-1].strip())
                    if pct <= 0:
                        return 1
                    return max(1, int(round(cpu_count * pct / 100.0)))
                except ValueError:
                    pass
            else:
                try:
                    n = int(float(raw))
                    return 1 if n <= 0 else n
                except ValueError:
                    pass
    return default_workers


def _get_env_output_crs() -> Optional[str]:
    """Returns a CRS string from `arcpy.env.outputCoordinateSystem` if explicitly configured."""
    ocs = getattr(arcpy.env, "outputCoordinateSystem", None)
    if ocs is None:
        return None
    if isinstance(ocs, str):
        s = ocs.strip()
        return s if s else None
    fc = getattr(ocs, "factoryCode", None)
    if isinstance(fc, int) and fc > 0:
        return f"EPSG:{fc}"
    export_fn = getattr(ocs, "exportToString", None)
    if callable(export_fn):
        try:
            s = str(export_fn()).strip()
            return s if s else None
        except Exception:
            pass
    return None


def _reproject_outputs_if_env_crs(output_paths: Sequence[Optional[str]], tool_name: str) -> None:
    """Reprojects vector outputs when `arcpy.env.outputCoordinateSystem` is explicitly set."""
    target_crs = _get_env_output_crs()
    if not target_crs:
        return
    valid_paths = [str(p).strip() for p in output_paths if p and str(p).strip()]
    if not valid_paths:
        return
    if ARCPY_NATIVE and hasattr(arcpy, "management") and hasattr(arcpy.management, "Project"):
        ocs = getattr(arcpy.env, "outputCoordinateSystem", None)
        for p in valid_paths:
            try:
                if not arcpy.Exists(p):
                    continue
                desc = arcpy.Describe(p)
                cur_sr = getattr(desc, "spatialReference", None)
                if cur_sr and ocs and getattr(cur_sr, "factoryCode", None) and getattr(ocs, "factoryCode", None):
                    if cur_sr.factoryCode == ocs.factoryCode:
                        continue
                tmp_out = f"{p}_reproj_{uuid.uuid4().hex[:6]}"
                arcpy.management.Project(p, tmp_out, ocs)
                arcpy.management.Delete(p)
                arcpy.management.Rename(tmp_out, p)
                arcpy.AddMessage(f"[{tool_name}] Reprojected output to {target_crs}: {p}")
            except Exception as exc:
                arcpy.AddWarning(f"[{tool_name}] Could not apply outputCoordinateSystem ({target_crs}) to {p}: {exc}")
        return
    if GEOPANDAS_AVAILABLE:
        for p in valid_paths:
            if not os.path.isfile(p):
                continue
            try:
                gdf = gpd.read_file(p)
                if gdf.crs is not None:
                    gdf_out = gdf.to_crs(target_crs)
                    gdf_out.to_file(p)
                    arcpy.AddMessage(f"[{tool_name}] Reprojected output to {target_crs}: {p}")
            except Exception as exc:
                arcpy.AddWarning(f"[{tool_name}] Could not apply outputCoordinateSystem ({target_crs}) to {p}: {exc}")


def _resolve_arcgis_output_path(val: Any) -> Optional[str]:
    """Resolves a bare output layer name against `arcpy.env.workspace` if available."""
    if val is None:
        return None
    raw = str(val).strip()
    if not raw:
        return None
    low = raw.lower()
    if (
        os.path.isabs(raw)
        or "/" in raw
        or "\\" in raw
        or low.endswith((".gpkg", ".shp", ".geojson", ".gdb", ".csv"))
        or ".gdb" in low
        or ".gpkg" in low
    ):
        return raw
    ws = getattr(arcpy.env, "workspace", None)
    if ws:
        return os.path.join(str(ws), raw)
    return raw


def _notify_output_parameter(param_idx: int, out_path: Optional[str]) -> None:
    """Propagates output paths back to ArcGIS Pro so layers appear in the active map."""
    if not out_path or not hasattr(arcpy, "SetParameterAsText"):
        return
    try:
        arcpy.SetParameterAsText(param_idx, str(out_path))
    except Exception:
        pass


def _export_geojson_to_fc(src_geojson: Optional[str], dst_fc: Optional[str]) -> Optional[str]:
    """Copies a GeoJSON datum file into an ArcGIS feature class / vector path if requested."""
    if not src_geojson or not dst_fc or not os.path.exists(src_geojson):
        return dst_fc
    try:
        if hasattr(arcpy, "conversion") and hasattr(arcpy.conversion, "JSONToFeatures"):
            arcpy.conversion.JSONToFeatures(src_geojson, dst_fc)
            return dst_fc
    except Exception:
        pass
    try:
        from osgeo import gdal

        gdal.UseExceptions()
        gdal.VectorTranslate(dst_fc, src_geojson)
        return dst_fc
    except Exception:
        return src_geojson


def _resolve_arcgis_dataset_path(val: Any, scratch_dir: Optional[str] = None) -> Optional[str]:
    """
    Converts ArcGIS Pro layer names, `in_memory/...` layers, or catalog paths
    into a concrete filesystem / FileGDB path suitable for `river_analysis` or `scripts/`.
    """
    if val is None:
        return None
    raw = str(val).strip()
    if not raw:
        return None

    low = raw.replace("\\", "/").lower()
    if low.startswith("in_memory/") or low.startswith("memory/"):
        out_dir = scratch_dir or getattr(arcpy.env, "scratchGDB", None) or tempfile.gettempdir()
        safe_name = f"export_{uuid.uuid4().hex[:8]}"
        if str(out_dir).lower().endswith(".gdb"):
            dest = os.path.join(out_dir, safe_name)
        else:
            dest = os.path.join(out_dir, f"{safe_name}.shp")
        try:
            arcpy.management.CopyFeatures(raw, dest)
            return dest
        except Exception:
            return raw

    try:
        desc = arcpy.Describe(raw)
        cat_path = getattr(desc, "catalogPath", None)
        if cat_path:
            return str(cat_path)
    except Exception:
        pass
    return raw


def _read_json_credentials_file(json_path: Optional[str]) -> Dict[str, Any]:
    """
    Reads an explicit user-provided credentials JSON file.
    NOTE: Never auto-reads `scripts/api_credentials.json` inside the repository.
    """
    if not json_path:
        return {}
    p = os.path.abspath(os.path.expanduser(str(json_path).strip()))
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def resolve_credentials(
    credentials_json_file: Optional[str] = None,
    cdse_client_id: Optional[str] = None,
    cdse_client_secret: Optional[str] = None,
    cdse_username: Optional[str] = None,
    cdse_password: Optional[str] = None,
    usgs_username: Optional[str] = None,
    usgs_app_token: Optional[str] = None,
    pc_subscription_key: Optional[str] = None,
) -> Dict[str, Dict[str, str]]:
    """
    Resolves satellite API credentials with precedence:
      1. Explicit toolbox parameters
      2. Explicit `credentials_json_file` (or `RIVER_ANALYSIS_CREDS` env path)
      3. Standard environment variables
    Never touches or prints `scripts/api_credentials.json`.
    """
    file_path = (credentials_json_file or "").strip() or os.environ.get("RIVER_ANALYSIS_CREDS", "").strip()
    file_data = _read_json_credentials_file(file_path) if file_path else {}

    cdse_file = file_data.get("copernicus_cdse", {}) if isinstance(file_data.get("copernicus_cdse"), dict) else {}
    usgs_file = file_data.get("usgs_m2m", {}) if isinstance(file_data.get("usgs_m2m"), dict) else {}
    pc_file = file_data.get("planetary_computer", {}) if isinstance(file_data.get("planetary_computer"), dict) else {}

    def _pick(*candidates: Optional[str]) -> str:
        for c in candidates:
            if c is not None and str(c).strip():
                return str(c).strip()
        return ""

    return {
        "copernicus_cdse": {
            "client_id": _pick(cdse_client_id, cdse_file.get("client_id"), os.environ.get("CDSE_CLIENT_ID")),
            "client_secret": _pick(cdse_client_secret, cdse_file.get("client_secret"), os.environ.get("CDSE_CLIENT_SECRET")),
            "username": _pick(cdse_username, cdse_file.get("username"), os.environ.get("CDSE_USERNAME")),
            "password": _pick(cdse_password, cdse_file.get("password"), os.environ.get("CDSE_PASSWORD")),
        },
        "usgs_m2m": {
            "username": _pick(usgs_username, usgs_file.get("username"), os.environ.get("USGS_USERNAME")),
            "application_token": _pick(
                usgs_app_token,
                usgs_file.get("application_token"),
                usgs_file.get("app_token"),
                os.environ.get("USGS_APP_TOKEN"),
                os.environ.get("USGS_APPLICATION_TOKEN"),
                os.environ.get("USGS_TOKEN"),
            ),
        },
        "planetary_computer": {
            "subscription_key": _pick(
                pc_subscription_key,
                pc_file.get("subscription_key"),
                os.environ.get("PC_SDK_SUBSCRIPTION_KEY"),
                os.environ.get("PC_SUBSCRIPTION_KEY"),
            ),
        },
    }


def redact_credentials(creds: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, str]]:
    """Returns a copy of resolved credentials with all secret values masked for safe logging."""
    secret_keys = {"client_secret", "password", "application_token", "subscription_key"}
    masked: Dict[str, Dict[str, str]] = {}
    for section, mapping in creds.items():
        masked[section] = {}
        for k, v in mapping.items():
            if not v:
                masked[section][k] = "<unset>"
            elif k in secret_keys:
                masked[section][k] = "***REDACTED***"
            else:
                masked[section][k] = v
    return masked


def _parse_lonlat_pair(text: str, label: str) -> Tuple[float, float]:
    parts = [p.strip() for p in str(text).replace(";", ",").split(",") if p.strip()]
    if len(parts) != 2:
        raise ValueError(f"{label} must be 'lon, lat' (2 numbers), got {text!r}")
    lon, lat = float(parts[0]), float(parts[1])
    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        raise ValueError(f"{label} out of WGS84 bounds: ({lon}, {lat})")
    return lon, lat


def _parse_bounds_wgs84(text: str) -> Tuple[float, float, float, float]:
    parts = [p.strip() for p in str(text).replace(";", ",").split(",") if p.strip()]
    if len(parts) != 4:
        raise ValueError(f"bounds_wgs84 must be 'min_lon, min_lat, max_lon, max_lat' (4 numbers), got {text!r}")
    min_lon, min_lat, max_lon, max_lat = [float(x) for x in parts]
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError(f"Invalid bounds_wgs84 (min must be < max): {text!r}")
    if not (-180.0 <= min_lon <= 180.0 and -180.0 <= max_lon <= 180.0 and -90.0 <= min_lat <= 90.0 and -90.0 <= max_lat <= 90.0):
        raise ValueError(f"bounds_wgs84 outside WGS84 range: {text!r}")
    return min_lon, min_lat, max_lon, max_lat


def _parse_horizons(text: str) -> List[int]:
    tokens = [t.strip() for t in str(text).replace(",", ";").split(";") if t.strip()]
    if not tokens:
        raise ValueError("Forecast horizons cannot be empty.")
    years = [int(t) for t in tokens]
    for y in years:
        if y < 1950 or y > 2200:
            raise ValueError(f"Forecast horizon year {y} is outside valid range [1950, 2200].")
    return years


def _try_import_river_analysis():
    """Returns the open-source `river_analysis` package if available on sys.path."""
    global _LAST_IMPORT_ERROR
    _ensure_runtime_paths()
    try:
        import river_analysis  # type: ignore

        _LAST_IMPORT_ERROR = None
        return river_analysis
    except ImportError as exc:
        _LAST_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
        return None


def _resolve_log_path(tool_name: str) -> str:
    """Returns a writable per-run debug log path under `<repo>/GpMessages/` or temp."""
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"{tool_name}_{stamp}_{os.getpid()}.log"
    for base in (os.path.join(_REPO_ROOT, "GpMessages"), tempfile.gettempdir()):
        try:
            os.makedirs(base, exist_ok=True)
            probe = os.path.join(base, f".probe_{os.getpid()}")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
            return os.path.join(base, fname)
        except Exception:
            continue
    return os.path.join(tempfile.gettempdir(), fname)


def _resolve_default_output_container(
    explicit_out: Optional[str],
    fallback_filename: str,
) -> str:
    """Resolves output GDB/GPKG path safely without falling back to read-only CWD."""
    if explicit_out and str(explicit_out).strip():
        return str(explicit_out).strip()

    ws = getattr(arcpy.env, "workspace", None)
    if ws:
        ws_str = str(ws).strip()
        ws_low = ws_str.lower()
        if ws_low.endswith((".gdb", ".gpkg")) and os.path.exists(ws_str):
            return ws_str
        if os.path.isdir(ws_str):
            return os.path.join(ws_str, fallback_filename)

    scratch_gdb = getattr(arcpy.env, "scratchGDB", None)
    if scratch_gdb and str(scratch_gdb).strip():
        sg_str = str(scratch_gdb).strip()
        if os.path.exists(os.path.dirname(os.path.abspath(sg_str))):
            return sg_str

    for base in (os.path.join(_REPO_ROOT, "outputs"), tempfile.gettempdir()):
        try:
            os.makedirs(base, exist_ok=True)
            return os.path.join(base, fallback_filename)
        except Exception:
            continue
    return os.path.join(tempfile.gettempdir(), fallback_filename)


@contextmanager
def _tool_log_context(tool_name: str, summary_inputs: Optional[Dict[str, Any]] = None):
    """
    Sets up structured logging to both ArcGIS Pro Messages and a per-run
    debug log file inside `GpMessages/`, logging timing and tracebacks on failure.
    """
    _ensure_runtime_paths()
    log_path = _resolve_log_path(tool_name)
    t0 = time.perf_counter()
    ra = _try_import_river_analysis()
    logger: Optional[logging.Logger] = None
    fallback_fh: Optional[logging.FileHandler] = None

    if ra is not None:
        try:
            from river_analysis._logging import configure_logging  # type: ignore

            logger, log_path_res = configure_logging(
                level="INFO",
                log_file=log_path,
                arcpy_module=arcpy,
                logger_name="river_analysis",
            )
            if log_path_res:
                log_path = log_path_res
        except Exception:
            logger = None

    if logger is None:
        logger = logging.getLogger("river_analysis.toolbox")
        logger.setLevel(logging.INFO)
        try:
            fallback_fh = logging.FileHandler(log_path, mode="a", encoding="utf-8")
            fallback_fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s"))
            logger.addHandler(fallback_fh)
        except Exception:
            fallback_fh = None

    arcpy.AddMessage(f"[{tool_name}] Python: {sys.executable} | Log file: {log_path}")
    logger.info(
        "Starting %s | Python=%s | river_analysis=%s | ARCPY_NATIVE=%s",
        tool_name,
        sys.executable,
        getattr(ra, "__version__", "unavailable") if ra is not None else f"unavailable ({_LAST_IMPORT_ERROR})",
        ARCPY_NATIVE,
    )
    if ra is None and _LAST_IMPORT_ERROR:
        msg = (
            f"river_analysis package could not be imported ({_LAST_IMPORT_ERROR}); "
            "using scripts/ fallback. Run `river-analysis doctor` or `scripts/setup_environment.py` "
            "if missing dependencies occur."
        )
        arcpy.AddWarning(msg)
        logger.warning(msg)
    if summary_inputs:
        logger.info("Resolved inputs: %s", summary_inputs)

    try:
        yield log_path
    except Exception as exc:
        elapsed = time.perf_counter() - t0
        tb = traceback.format_exc()
        logger.error("%s FAILED after %.2fs: %s\n%s", tool_name, elapsed, exc, tb)
        arcpy.AddError(f"[{tool_name}] Failed after {elapsed:.2f}s: {exc}. Full trace saved to: {log_path}")
        issue_url = f"{_GITHUB_ISSUES_URL}?template=bug_report.yml&title=[Bug]%20{tool_name}:%20"
        arcpy.AddMessage(
            f"[{tool_name}] Need help or found a bug? Report an issue: {issue_url} "
            f"| Attach this redacted log ({log_path}) and a screenshot. "
            f"Proofs guide: {_SUPPORT_DOCS_URL}"
        )
        raise
    else:
        elapsed = time.perf_counter() - t0
        logger.info("%s completed cleanly in %.2fs", tool_name, elapsed)
        arcpy.AddMessage(
            f"[{tool_name}] Completed cleanly in {elapsed:.2f}s (log: {log_path}) "
            f"| Docs & Issue Reporting: {_SUPPORT_DOCS_URL}"
        )
    finally:
        if fallback_fh is not None and logger is not None:
            try:
                logger.removeHandler(fallback_fh)
                fallback_fh.close()
            except Exception:
                pass
        else:
            root_ra = logging.getLogger("river_analysis")
            for h in list(root_ra.handlers):
                if getattr(h, "_ra_managed", False):
                    try:
                        root_ra.removeHandler(h)
                        h.close()
                    except Exception:
                        pass


def _populate_date_field_choices(layer_param: Any, date_param: Any) -> None:
    """Scans input layer fields and populates ValueList + smart default on `date_field`."""
    if not getattr(layer_param, "value", None):
        date_param.filter.list = []
        date_param.value = None
        return
    try:
        fields = [
            f.name
            for f in arcpy.ListFields(layer_param.value)
            if getattr(f, "type", "") not in ("Geometry", "OID", "Blob", "Raster")
        ]
        if fields:
            date_param.filter.list = sorted(fields)
            if not date_param.value or str(date_param.value) not in fields:
                for cand in ("Date", "Year", "survey_date", "DATE", "DSAS_date"):
                    if cand in fields:
                        date_param.value = cand
                        break
                else:
                    date_cands = [f for f in fields if "date" in f.lower() or "year" in f.lower()]
                    if date_cands:
                        date_param.value = date_cands[0]
    except Exception:
        pass


def _validate_projected_crs(param: Any, label: str) -> bool:
    """Validates that a layer parameter uses a Projected Coordinate System (metric units)."""
    if not getattr(param, "value", None):
        return True
    try:
        desc = arcpy.Describe(param.value)
        sr = getattr(desc, "spatialReference", None)
        if sr and getattr(sr, "type", None) and sr.type != "Projected":
            param.setErrorMessage(
                f"{label} must use a Projected Coordinate System (e.g. UTM meters), "
                f"not {sr.type} ({getattr(sr, 'name', 'Unknown')})."
            )
            return False
    except Exception:
        pass
    return True


def _warn_non_projected_crs(param: Any, label: str) -> bool:
    """Warns when a layer uses a Geographic CRS that will be auto-reprojected to metric UTM."""
    if not getattr(param, "value", None):
        return True
    try:
        desc = arcpy.Describe(param.value)
        sr = getattr(desc, "spatialReference", None)
        if sr and getattr(sr, "type", None) and sr.type != "Projected":
            param.setWarningMessage(
                f"{label} uses {sr.type} CRS ({getattr(sr, 'name', 'Unknown')}). "
                "The open-source engine will auto-reproject it internally to a local metric corridor CRS."
            )
            return False
    except Exception:
        pass
    return True


# =============================================================================
# RIVER ANALYSIS CORE ENGINE & LEGACY ARCPY HELPERS (Tool 1 Fallback)
# =============================================================================

def parallel_offset(gdf, distance, n_jobs=-1, quad_segs=8, join_style="round", mitre_limit=2.0, threshold=100):
    if len(gdf) < threshold:
        offsets = gdf.geometry.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
    else:
        def _offset(geom):
            return geom.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
        offsets = Parallel(n_jobs=n_jobs, prefer="processes")(
            delayed(_offset)(geom) for geom in gdf.geometry
        )
    return gpd.GeoDataFrame(gdf.drop(columns="geometry"), geometry=offsets, crs=gdf.crs)


def parse_date_field(date_val):
    if isinstance(date_val, (datetime.datetime, datetime.date)):
        return date_val
    formats_to_try = ["%d/%m/%Y", "%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%d", "%Y"]
    for fmt in formats_to_try:
        try:
            return datetime.datetime.strptime(str(date_val).split(" ")[0], fmt)
        except (ValueError, TypeError):
            continue
    arcpy.AddWarning(f"Could not parse date '{date_val}'. Skipping.")
    return None


def get_most_recent_bank(bank_fc, date_field):
    arcpy.AddMessage(f"Identifying most recent bankline from '{os.path.basename(str(bank_fc))}'...")
    latest_date, latest_oids = None, []
    desc = arcpy.Describe(bank_fc)
    oid_field_name = desc.OIDFieldName

    with arcpy.da.SearchCursor(bank_fc, ["OID@", date_field]) as cursor:
        for oid, date_val in cursor:
            current_date = parse_date_field(date_val)
            if not current_date:
                continue
            if latest_date is None or current_date > latest_date:
                latest_date = current_date
                latest_oids = [oid]
            elif current_date == latest_date:
                latest_oids.append(oid)

    if not latest_oids:
        raise ValueError("Could not find any valid dates in the specified date field.")
    arcpy.AddMessage(f"Most recent date found: {latest_date.strftime('%Y-%m-%d')}. Found {len(latest_oids)} segments.")

    where_clause = f"{arcpy.AddFieldDelimiters(bank_fc, oid_field_name)} IN ({','.join(map(str, latest_oids))})"
    bank_layer = "most_recent_bank_layer"
    arcpy.management.MakeFeatureLayer(bank_fc, bank_layer, where_clause)
    in_memory_feature = "in_memory/most_recent_bank_fc"
    if arcpy.Exists(in_memory_feature):
        arcpy.management.Delete(in_memory_feature)
    arcpy.management.CopyFeatures(bank_layer, in_memory_feature)
    arcpy.management.Delete(bank_layer)
    return in_memory_feature


def parse_linear_unit(param_text, default_val=100.0):
    if param_text is None or str(param_text).strip() == "":
        return default_val
    if isinstance(param_text, (int, float)):
        return float(param_text)
    if isinstance(param_text, str):
        try:
            return float(param_text.split()[0])
        except (ValueError, IndexError):
            return default_val
    return default_val


def auto_detect_optimal_morphometry(left_fc, right_fc, date_field, sr):
    arcpy.AddMessage("\n--- Multi-Temporal Morphometric Optimization Engine ---")
    try:
        geoms_r = []
        if right_fc:
            most_rec_r = get_most_recent_bank(right_fc, date_field)
            geoms_r = [row[0] for row in arcpy.da.SearchCursor(most_rec_r, ["SHAPE@"])]

        geoms_l = []
        if left_fc:
            try:
                most_rec_l = get_most_recent_bank(left_fc, date_field)
                geoms_l = [row[0] for row in arcpy.da.SearchCursor(most_rec_l, ["SHAPE@"])]
            except Exception:
                geoms_l = [row[0] for row in arcpy.da.SearchCursor(left_fc, ["SHAPE@"])]

        def make_poly(geoms):
            parts = arcpy.Array()
            for g in geoms:
                if g:
                    for p in g:
                        parts.add(p)
            return arcpy.Polyline(parts, sr) if parts.count > 0 else None

        poly_r = make_poly(geoms_r)
        poly_l = make_poly(geoms_l)

        primary_poly = poly_r if poly_r else poly_l
        if not primary_poly or primary_poly.length == 0:
            return {"offset": 1500.0, "b_smooth": 4000.0, "length": 4500.0, "t_smooth": 5000.0}

        reach_length = primary_poly.length
        all_lb_geoms = [r[0] for r in arcpy.da.SearchCursor(left_fc, ["SHAPE@"])] if left_fc else []

        widths = []
        step = max(200.0, reach_length / 200.0)
        for d in range(0, int(reach_length), int(step)):
            pt = primary_poly.positionAlongLine(d).firstPoint
            for lb_g in all_lb_geoms:
                dist_w = lb_g.distanceTo(pt)
                if 20.0 < dist_w < 15000.0:
                    widths.append(dist_w)

        if widths:
            w_mean = float(np.mean(widths))
            w_p95 = float(np.percentile(widths, 95))
            w_max = float(np.max(widths))
        else:
            w_mean, w_p95, w_max = 800.0, 2200.0, 3200.0

        opt_offset = round(max(w_mean * 1.35, 1500.0), -2)
        opt_b_smooth = round(max(w_mean * 4.0, 4000.0), -2)
        opt_length = round(opt_offset + w_p95 * 1.45 + 500.0, -2)
        opt_t_smooth = round(max(w_mean * 15.0, 15000.0), -2)

        arcpy.AddMessage(f"  - River Reach Length: {reach_length / 1000.0:.2f} km")
        arcpy.AddMessage(
            f"  - Historical Migration Corridor Width: Mean = {w_mean:.1f} m, 95th Percentile = {w_p95:.1f} m, Max = {w_max:.1f} m"
        )
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Baseline Offset Distance:     {opt_offset:.0f} Meters")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Baseline Smoothing Tolerance: {opt_b_smooth:.0f} Meters")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Transect Length:              {opt_length:.0f} Meters")
        arcpy.AddMessage(f"  - [AUTO-OPTIMIZED] Transect Smoothing Distance:  {opt_t_smooth:.0f} Meters\n")

        return {
            "offset": float(opt_offset),
            "b_smooth": float(opt_b_smooth),
            "length": float(opt_length),
            "t_smooth": float(opt_t_smooth),
        }
    except Exception as e:
        arcpy.AddWarning(f"Automatic morphometry detection fallback: {e}")
        return {"offset": 1500.0, "b_smooth": 4000.0, "length": 4500.0, "t_smooth": 5000.0}


def shapely_to_arcpy(geom, spatial_ref):
    if geom is None or geom.is_empty:
        return None
    geom_type = geom.geom_type
    if geom_type == "LineString":
        return arcpy.Polyline(arcpy.Array([arcpy.Point(*c) for c in geom.coords]), spatial_ref)
    if geom_type == "MultiLineString":
        parts = arcpy.Array()
        for part in geom.geoms:
            parts.add(arcpy.Array([arcpy.Point(*c) for c in part.coords]))
        return arcpy.Polyline(parts, spatial_ref)
    return None


def get_start_end_points(geom):
    if geom.geom_type == "LineString":
        return Point(geom.coords[0]), Point(geom.coords[-1])
    elif geom.geom_type == "MultiLineString":
        return Point(geom.geoms[0].coords[0]), Point(geom.geoms[-1].coords[-1])
    raise ValueError(f"Unsupported geometry type: {geom.geom_type}")


def generate_arcpy_native_offset(bank_geom, offset, smoothing, sr):
    temp_smooth = "in_memory/native_smooth_bank"
    if arcpy.Exists(temp_smooth):
        arcpy.management.Delete(temp_smooth)
    arcpy.cartography.SmoothLine(bank_geom, temp_smooth, "PAEK", smoothing)
    smooth_geom = [row[0] for row in arcpy.da.SearchCursor(temp_smooth, ["SHAPE@"])][0]

    step = 50.0
    total_len = smooth_geom.length
    pts = []
    for d in range(0, int(total_len), int(step)):
        p_curr = smooth_geom.positionAlongLine(d).firstPoint
        p1 = smooth_geom.positionAlongLine(max(0, d - 1.0)).firstPoint
        p2 = smooth_geom.positionAlongLine(min(total_len, d + 1.0)).firstPoint
        dx = p2.X - p1.X
        dy = p2.Y - p1.Y
        seg_len = math.sqrt(dx**2 + dy**2)
        if seg_len == 0:
            continue
        nx = (dy / seg_len) * offset
        ny = (-dx / seg_len) * offset
        pts.append(arcpy.Point(p_curr.X + nx, p_curr.Y + ny))

    return arcpy.Polyline(arcpy.Array(pts), sr)


def generate_geopandas_baseline(all_banks_fc, ref_bank_fc, offset=None, smoothing=None, sr=None, left_fc=None):
    arcpy.AddMessage("Step 1/6: Generating automatic baseline on the absolute right of river...")
    try:
        if sr is None and isinstance(ref_bank_fc, (int, float)):
            actual_all_banks = all_banks_fc
            actual_ref_bank = all_banks_fc
            actual_offset = float(ref_bank_fc)
            actual_smoothing = float(offset if offset is not None else 1000.0)
            actual_sr = smoothing
            actual_left_fc = None
        else:
            actual_all_banks = all_banks_fc
            actual_ref_bank = ref_bank_fc if ref_bank_fc else all_banks_fc
            actual_offset = float(offset)
            actual_smoothing = float(smoothing if smoothing is not None else 1000.0)
            actual_sr = sr
            actual_left_fc = left_fc

        if GEOPANDAS_AVAILABLE_MAIN:
            arcpy.AddMessage("  - Constructing multi-temporal migration envelope across all bends...")
            bank_geoms = []
            with arcpy.da.SearchCursor(actual_all_banks, ["SHAPE@"]) as cur:
                for row in cur:
                    if row[0]:
                        bank_geoms.append(shape(row[0].__geo_interface__))

            ref_geoms = []
            with arcpy.da.SearchCursor(actual_ref_bank, ["SHAPE@"]) as cur:
                for row in cur:
                    if row[0]:
                        ref_geoms.append(shape(row[0].__geo_interface__))

            if not bank_geoms:
                raise ValueError("No valid bankline features found for baseline generation.")

            def to_single_line(g):
                if g.geom_type == "MultiLineString":
                    return max(g.geoms, key=lambda p: p.length)
                return g

            ref_line = to_single_line(ref_geoms[0] if len(ref_geoms) == 1 else unary_union(ref_geoms))
            start_pt, _ = get_start_end_points(ref_line)

            left_geoms = []
            ref_lb = None
            if actual_left_fc:
                try:
                    with arcpy.da.SearchCursor(actual_left_fc, ["SHAPE@"]) as cur:
                        for row in cur:
                            if row[0]:
                                left_geoms.append(shape(row[0].__geo_interface__))
                    if left_geoms:
                        ref_lb = to_single_line(left_geoms[0] if len(left_geoms) == 1 else unary_union(left_geoms))
                        if Point(ref_lb.coords[-1]).distance(start_pt) < Point(ref_lb.coords[0]).distance(start_pt):
                            ref_lb = shapely.reverse(ref_lb)
                except Exception:
                    pass

            sample_dist = min(3000.0, ref_line.length * 0.1)
            rb_p0 = ref_line.coords[0]
            rb_p_ref = ref_line.interpolate(sample_dist)

            if ref_lb:
                lb_p0 = ref_lb.coords[0]
                lb_p_ref = ref_lb.interpolate(min(sample_dist, ref_lb.length * 0.1))
                v_entry = (
                    (rb_p_ref.x - rb_p0[0] + lb_p_ref.x - lb_p0[0]) / 2.0,
                    (rb_p_ref.y - rb_p0[1] + lb_p_ref.y - lb_p0[1]) / 2.0,
                )
            else:
                v_entry = (rb_p_ref.x - rb_p0[0], rb_p_ref.y - rb_p0[1])

            len_entry = math.hypot(v_entry[0], v_entry[1]) or 1.0
            t_entry = (v_entry[0] / len_entry, v_entry[1] / len_entry)
            n_entry = (t_entry[1], -t_entry[0])

            rb_pn = ref_line.coords[-1]
            rb_pn_ref = ref_line.interpolate(max(0, ref_line.length - sample_dist))
            if ref_lb:
                lb_pn = ref_lb.coords[-1]
                lb_pn_ref = ref_lb.interpolate(max(0, ref_lb.length - sample_dist))
                v_exit = (
                    (rb_pn[0] - rb_pn_ref.x + lb_pn[0] - lb_pn_ref.x) / 2.0,
                    (rb_pn[1] - rb_pn_ref.y + lb_pn[1] - lb_pn_ref.y) / 2.0,
                )
            else:
                v_exit = (rb_pn[0] - rb_pn_ref.x, rb_pn[1] - rb_pn_ref.y)

            len_exit = math.hypot(v_exit[0], v_exit[1]) or 1.0
            t_exit = (v_exit[0] / len_exit, v_exit[1] / len_exit)
            n_exit = (t_exit[1], -t_exit[0])

            p_start_flank = Point(rb_p0[0] + actual_offset * n_entry[0], rb_p0[1] + actual_offset * n_entry[1])
            p_end_flank = Point(rb_pn[0] + actual_offset * n_exit[0], rb_pn[1] + actual_offset * n_exit[1])

            simplified = [to_single_line(g).simplify(25.0) for g in bank_geoms]
            buffers = [g.buffer(actual_offset) for g in simplified]
            corridor = unary_union(buffers)

            if corridor.geom_type == "MultiPolygon":
                corridor = max(corridor.geoms, key=lambda p: p.area)

            boundary = LineString(corridor.exterior.coords)
            d_start = boundary.project(p_start_flank)
            d_end = boundary.project(p_end_flank)

            if d_start < d_end:
                path_a = substring(boundary, d_start, d_end)
                p_b1 = substring(boundary, d_end, boundary.length)
                p_b2 = substring(boundary, 0, d_start)
                path_b = LineString(list(p_b1.coords) + list(p_b2.coords))
            else:
                path_a = substring(boundary, d_end, d_start)
                p_b1 = substring(boundary, d_start, boundary.length)
                p_b2 = substring(boundary, 0, d_end)
                path_b = LineString(list(p_b1.coords) + list(p_b2.coords))

            mid_dist = ref_line.length * 0.5
            p_mid = ref_line.interpolate(mid_dist)
            p_before = ref_line.interpolate(max(0, mid_dist - 10))
            p_after = ref_line.interpolate(min(ref_line.length, mid_dist + 10))

            dx = p_after.x - p_before.x
            dy = p_after.y - p_before.y
            length = math.hypot(dx, dy) or 1.0
            nx, ny = dy / length, -dx / length
            probe = Point(p_mid.x + actual_offset * nx, p_mid.y + actual_offset * ny)

            chosen = path_a if path_a.distance(probe) < path_b.distance(probe) else path_b
            if Point(chosen.coords[0]).distance(p_start_flank) > Point(chosen.coords[-1]).distance(p_start_flank):
                chosen = shapely.reverse(chosen)

            filtered_pts = [chosen.coords[0]]
            for k in range(1, len(chosen.coords) - 1):
                p_prev, p_curr, p_next = filtered_pts[-1], chosen.coords[k], chosen.coords[k + 1]
                v1 = (p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
                v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
                len1, len2 = math.hypot(v1[0], v1[1]), math.hypot(v2[0], v2[1])
                if len1 > 0 and len2 > 0:
                    dot = (v1[0] * v2[0] + v1[1] * v2[1]) / (len1 * len2)
                    if dot < -0.2:
                        continue
                filtered_pts.append(p_curr)
            filtered_pts.append(chosen.coords[-1])

            ext_len = min(actual_offset * 0.5, 500.0)
            c0, cn = filtered_pts[0], filtered_pts[-1]
            p_ext_start = (c0[0] - ext_len * t_entry[0], c0[1] - ext_len * t_entry[1])
            p_ext_end = (cn[0] + ext_len * t_exit[0], cn[1] + ext_len * t_exit[1])

            final_pts = [p_ext_start] + filtered_pts + [p_ext_end]
            poly = arcpy.Polyline(arcpy.Array([arcpy.Point(pt[0], pt[1]) for pt in final_pts]), actual_sr)

            raw_bl_fc = "in_memory/corridor_raw_bl"
            if arcpy.Exists(raw_bl_fc):
                arcpy.management.Delete(raw_bl_fc)
            arcpy.management.CreateFeatureclass("in_memory", "corridor_raw_bl", "POLYLINE", spatial_reference=actual_sr)
            with arcpy.da.InsertCursor(raw_bl_fc, ["SHAPE@"]) as cur:
                cur.insertRow([poly])

            if actual_smoothing > 0:
                smooth_bl_fc = "in_memory/corridor_smooth_bl"
                if arcpy.Exists(smooth_bl_fc):
                    arcpy.management.Delete(smooth_bl_fc)
                arcpy.cartography.SmoothLine(raw_bl_fc, smooth_bl_fc, "PAEK", f"{actual_smoothing} Meters")
                baseline_fc = smooth_bl_fc
            else:
                baseline_fc = raw_bl_fc

            total_baseline_len = sum([r[0].length for r in arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"])])
            arcpy.AddMessage(f"  - Total length of generated baseline: {total_baseline_len:.2f} meters")
            return baseline_fc

        arcpy.AddMessage("  - Generating baseline via native ArcPy geometric normal engine...")
        smoothed_bank_arcpy = "in_memory/smoothed_bank_for_gpd"
        if arcpy.Exists(smoothed_bank_arcpy):
            arcpy.management.Delete(smoothed_bank_arcpy)
        arcpy.cartography.SmoothLine(actual_all_banks, smoothed_bank_arcpy, "PAEK", actual_smoothing)
        bank_geom = [row[0] for row in arcpy.da.SearchCursor(smoothed_bank_arcpy, ["SHAPE@"])][0]
        offset_poly = generate_arcpy_native_offset(bank_geom, actual_offset, actual_smoothing, actual_sr)

        baseline_fc = arcpy.management.CreateFeatureclass(
            "in_memory", "baseline", "POLYLINE", spatial_reference=actual_sr
        )[0]
        with arcpy.da.InsertCursor(baseline_fc, ["SHAPE@"]) as cursor:
            cursor.insertRow([offset_poly])
        arcpy.AddMessage(f"  - Total length of generated baseline: {offset_poly.length:.2f} meters")
        return baseline_fc
    except Exception as e:
        arcpy.AddError(f"Error generating baseline: {e}")
        raise


def create_parallel_transects(baseline_fc, left_fc, spacing, default_length, smoothing_dist, sr):
    arcpy.AddMessage("Step 2/6: Generating adaptive full-spanning orthogonal transects...")
    try:
        uid = str(uuid.uuid4())[:8]
        temp_transects = os.path.join(arcpy.env.scratchFolder, f"transects_{uid}.shp")

        macro_smooth_dist = max(float(smoothing_dist), 15000.0)
        orientation_baseline_fc = "in_memory/orientation_baseline"
        if arcpy.Exists(orientation_baseline_fc):
            arcpy.management.Delete(orientation_baseline_fc)
        arcpy.cartography.SmoothLine(baseline_fc, orientation_baseline_fc, "PAEK", f"{macro_smooth_dist} Meters")

        orientation_geoms = [row[0] for row in arcpy.da.SearchCursor(orientation_baseline_fc, ["SHAPE@"])]
        if not orientation_geoms:
            raise ValueError("Smoothed orientation baseline is empty. Try reducing Transect Smoothing Distance.")

        parts = arcpy.Array()
        for g in orientation_geoms:
            if g:
                for part in g:
                    parts.add(part)
        combined_orientation_geom = arcpy.Polyline(parts, sr)

        all_lb_geoms = [r[0] for r in arcpy.da.SearchCursor(left_fc, ["SHAPE@"])] if left_fc else []
        all_transect_geoms = []

        for i, row in enumerate(arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"])):
            baseline_geom = row[0]
            if not baseline_geom or baseline_geom.type != "polyline" or baseline_geom.length == 0:
                continue

            segment_count = 0
            for dist in range(0, int(baseline_geom.length), int(spacing)):
                center_point = baseline_geom.positionAlongLine(dist)
                query_point = center_point.centroid

                _, near_dist, _, _ = combined_orientation_geom.queryPointAndDistance(query_point)
                span = min(500.0, macro_smooth_dist * 0.15) if macro_smooth_dist > 0 else 50.0
                p1 = combined_orientation_geom.positionAlongLine(max(0, near_dist - span)).centroid
                p2 = combined_orientation_geom.positionAlongLine(min(combined_orientation_geom.length, near_dist + span)).centroid

                tangent_rad = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
                perp_angle_rad = tangent_rad + (math.pi / 2.0)

                max_test_len = max(default_length * 1.5, 7500.0)
                test_tip = arcpy.Point(
                    center_point.centroid.X + max_test_len * math.cos(perp_angle_rad),
                    center_point.centroid.Y + max_test_len * math.sin(perp_angle_rad),
                )
                test_ray = arcpy.Polyline(arcpy.Array([center_point.centroid, test_tip]), sr)

                farthest_lb_dist = 0.0
                for lb_g in all_lb_geoms:
                    if not test_ray.disjoint(lb_g):
                        int_geom = test_ray.intersect(lb_g, 1)
                        if int_geom and int_geom.pointCount > 0:
                            for pt_idx in range(int_geom.pointCount):
                                d_hit = test_ray.measureOnLine(int_geom.getPart(pt_idx))
                                if d_hit > farthest_lb_dist:
                                    farthest_lb_dist = d_hit

                actual_length = (farthest_lb_dist + 100.0) if farthest_lb_dist > 0 else min(default_length, 3000.0)
                end_x = center_point.centroid.X + actual_length * math.cos(perp_angle_rad)
                end_y = center_point.centroid.Y + actual_length * math.sin(perp_angle_rad)

                transect_line = arcpy.Polyline(arcpy.Array([center_point.centroid, arcpy.Point(end_x, end_y)]), sr)
                all_transect_geoms.append(transect_line)
                segment_count += 1

            arcpy.AddMessage(f"    * Baseline segment {i + 1}: Generated {segment_count} transects.")

        arcpy.management.CopyFeatures(all_transect_geoms, temp_transects)
        arcpy.management.AddField(temp_transects, "TransectID", "LONG")
        with arcpy.da.UpdateCursor(temp_transects, ["TransectID"]) as up_cursor:
            for j, _ in enumerate(up_cursor):
                up_cursor.updateRow([j + 1])

        count = int(arcpy.management.GetCount(temp_transects)[0])
        arcpy.AddMessage(f"Generated {count} adaptive full-spanning orthogonal transects.")
        return temp_transects
    except Exception as e:
        arcpy.AddError(f"Error generating transects: {e}")
        raise


def pre_intersection_checks(transects_fc, left_fc, right_fc, date_field):
    arcpy.AddMessage("Step 3/6: Performing pre-intersection checks...")
    transects_sr = arcpy.Describe(transects_fc).spatialReference
    arcpy.AddMessage(f"  - Transects CRS: {transects_sr.name} (WKID: {transects_sr.factoryCode})")

    for fc, name in [(left_fc, "Left Bank"), (right_fc, "Right Bank")]:
        if fc:
            sr = arcpy.Describe(fc).spatialReference
            arcpy.AddMessage(f"  - {name} CRS: {sr.name} (WKID: {sr.factoryCode})")
            if transects_sr.factoryCode != sr.factoryCode:
                raise ValueError(f"Spatial reference mismatch: Transects and {name} do not have the same WKID.")
            if date_field not in [f.name for f in arcpy.ListFields(fc)]:
                raise ValueError(f"Date field '{date_field}' not found in {name}.")
    arcpy.AddMessage("  - Pre-flight checks passed.")


def calculate_intersections(transects, banks, date_field, sr):
    try:
        arcpy.env.overwriteOutput = True
        bank_name = arcpy.ValidateTableName(os.path.basename(str(banks)), arcpy.env.scratchGDB)
        scratch_gdb = arcpy.env.scratchGDB
        uid = f"{os.getpid()}_{int(time.time() * 1000) % 1000000}"

        clean_transects_template_path = os.path.join(scratch_gdb, f"clean_transects_template_{bank_name}_{uid}")
        clean_banks_template_path = os.path.join(scratch_gdb, f"clean_banks_template_{bank_name}_{uid}")
        pure_2d_transects = os.path.join(scratch_gdb, f"pure_2d_transects_{bank_name}_{uid}")
        pure_2d_banks = os.path.join(scratch_gdb, f"pure_2d_banks_{bank_name}_{uid}")
        sanitized_banks = os.path.join(scratch_gdb, f"sanitized_banks_{bank_name}_{uid}")
        intersections_temp_fc = os.path.join(scratch_gdb, f"intersections_{bank_name}_{uid}")

        for fc_path in [
            clean_transects_template_path,
            clean_banks_template_path,
            pure_2d_transects,
            pure_2d_banks,
            sanitized_banks,
            intersections_temp_fc,
        ]:
            if arcpy.Exists(fc_path):
                try:
                    arcpy.management.Delete(fc_path)
                except Exception:
                    pass

        clean_transects_template = arcpy.management.CreateFeatureclass(
            scratch_gdb,
            f"clean_transects_template_{bank_name}_{uid}",
            "POLYLINE",
            template=transects,
            spatial_reference=sr,
            has_m="DISABLED",
            has_z="DISABLED",
        )[0]
        clean_banks_template = arcpy.management.CreateFeatureclass(
            scratch_gdb,
            f"clean_banks_template_{bank_name}_{uid}",
            "POLYLINE",
            template=banks,
            spatial_reference=sr,
            has_m="DISABLED",
            has_z="DISABLED",
        )[0]

        arcpy.management.CopyFeatures(clean_transects_template, pure_2d_transects)
        arcpy.management.CopyFeatures(clean_banks_template, pure_2d_banks)
        arcpy.management.Append(transects, pure_2d_transects, "NO_TEST")
        arcpy.management.Append(banks, pure_2d_banks, "NO_TEST")

        arcpy.management.MultipartToSinglepart(pure_2d_banks, sanitized_banks)
        arcpy.analysis.Intersect([pure_2d_transects, sanitized_banks], intersections_temp_fc, "ALL", "0.001 Meters", "POINT")

        count = int(arcpy.management.GetCount(intersections_temp_fc)[0])
        arcpy.AddMessage(f"Found {count} intersection points for the '{bank_name}' bank.")
        return intersections_temp_fc if count > 0 else None
    except Exception as e:
        arcpy.AddError(f"Intersection error for {os.path.basename(str(banks))}: {e}")
        return None


def calculate_and_write_statistics(output_fc, left_intersects_fc, right_intersects_fc, date_field, baseline_geom):
    try:
        if not left_intersects_fc and not right_intersects_fc:
            arcpy.AddWarning("Warning: No valid intersections were found. No statistics will be calculated.")
            return

        from scipy.stats import linregress

        arcpy.AddMessage("Step 5/6: Calculating and writing statistics...")
        all_intersects = defaultdict(lambda: defaultdict(dict))
        unique_years = set()
        min_year, max_year = None, None

        def aggregate_data(intersects_fc, side_char):
            nonlocal min_year, max_year
            all_fields = [f.name for f in arcpy.ListFields(intersects_fc)]
            t_id_field = next((f for f in all_fields if f.lower() == "transectid"), None) or next(
                (f for f in all_fields if "transectid" in f.lower()), None
            )
            d_field = next((f for f in all_fields if f.lower() == date_field.lower()), None) or next(
                (f for f in all_fields if date_field.lower() in f.lower()), None
            )
            if not t_id_field:
                raise RuntimeError(f"Cannot find field 'TransectID' in {intersects_fc}")
            if not d_field:
                raise RuntimeError(f"Cannot find field '{date_field}' in {intersects_fc}")

            u_field = next((f for f in all_fields if f.lower() in ["uncy_m", "uncertainty", "uncy", "dsas_uncy"]), None)
            search_cols = [t_id_field, d_field, "SHAPE@"]
            if u_field:
                search_cols.append(u_field)

            with arcpy.da.SearchCursor(intersects_fc, search_cols) as cursor:
                for row in cursor:
                    tid, date_val, geom = row[0], row[1], row[2]
                    uncy_val = float(row[3]) if u_field and row[3] is not None else 10.0
                    py_date = parse_date_field(date_val)
                    if py_date:
                        year = py_date.year
                        unique_years.add(year)
                        if min_year is None or year < min_year:
                            min_year = year
                        if max_year is None or year > max_year:
                            max_year = year
                        all_intersects[tid][year][side_char] = {"point": geom, "uncy": uncy_val}

        if left_intersects_fc:
            aggregate_data(left_intersects_fc, "L")
        if right_intersects_fc:
            aggregate_data(right_intersects_fc, "R")

        nbm_l_field = f"NBM_{min_year}_{max_year}_L_m" if min_year and max_year else "NBM_L_m"
        nbm_r_field = f"NBM_{min_year}_{max_year}_R_m" if min_year and max_year else "NBM_R_m"

        if left_intersects_fc:
            for fld in (nbm_l_field, "EPR_L_m_yr", "LRR_L_m_yr", "LRR_L_R2", "WLR_L_m_yr", "WLR_L_R2", "WLR_L_SE"):
                arcpy.management.AddField(output_fc, fld, "DOUBLE")
        if right_intersects_fc:
            for fld in (nbm_r_field, "EPR_R_m_yr", "LRR_R_m_yr", "LRR_R_R2", "WLR_R_m_yr", "WLR_R_R2", "WLR_R_SE"):
                arcpy.management.AddField(output_fc, fld, "DOUBLE")

        sorted_years = sorted(list(unique_years))
        for year in sorted_years:
            arcpy.management.AddField(output_fc, f"Width_{year}_m", "DOUBLE")

        update_fields = ["TransectID"] + [
            f.name for f in arcpy.ListFields(output_fc) if f.name.startswith(("NBM", "EPR", "LRR", "WLR", "Width"))
        ]
        with arcpy.da.UpdateCursor(output_fc, update_fields) as cursor:
            for row in cursor:
                tid = row[0]
                transect_intersects = all_intersects.get(tid)
                if not transect_intersects:
                    continue

                left_rate_data = [
                    {"date": datetime.date(y, 1, 1), "point": p["L"]["point"], "uncy": p["L"]["uncy"]}
                    for y, p in transect_intersects.items()
                    if "L" in p
                ]
                right_rate_data = [
                    {"date": datetime.date(y, 1, 1), "point": p["R"]["point"], "uncy": p["R"]["uncy"]}
                    for y, p in transect_intersects.items()
                    if "R" in p
                ]

                if left_rate_data:
                    process_bank_rates(row, left_rate_data, "L", update_fields, linregress, baseline_geom, nbm_l_field)
                if right_rate_data:
                    process_bank_rates(row, right_rate_data, "R", update_fields, linregress, baseline_geom, nbm_r_field)

                for year in sorted_years:
                    year_data = transect_intersects.get(year)
                    if year_data and "L" in year_data and "R" in year_data:
                        width = year_data["L"]["point"].distanceTo(year_data["R"]["point"])
                        row[update_fields.index(f"Width_{year}_m")] = width

                cursor.updateRow(row)

        arcpy.AddMessage("Step 6/6: Analysis complete (EPR, LRR, WLR, and Width timeseries calculated).")
    except ImportError:
        arcpy.AddError("'scipy' is required for LRR calculation.")
        raise
    except Exception as e:
        arcpy.AddError(f"Error calculating statistics: {e}")
        raise


def process_bank_rates(row, intersections, bank_suffix, fields, linregress, baseline_geom, nbm_field_name):
    if len(intersections) < 2:
        return

    all_distances = [
        {"date": item["date"], "distance": item["point"].distanceTo(baseline_geom), "uncy": item.get("uncy", 10.0)}
        for item in intersections
    ]
    all_distances.sort(key=lambda x: x["date"])
    oldest, newest = all_distances[0], all_distances[-1]

    nbm = newest["distance"] - oldest["distance"]
    if bank_suffix == "L":
        nbm = -nbm
    if nbm_field_name in fields:
        row[fields.index(nbm_field_name)] = nbm

    time_delta = (newest["date"] - oldest["date"]).days / 365.25
    if time_delta > 0 and f"EPR_{bank_suffix}_m_yr" in fields:
        row[fields.index(f"EPR_{bank_suffix}_m_yr")] = nbm / time_delta

    dates = [d["date"].toordinal() for d in all_distances]
    distances = [d["distance"] for d in all_distances]
    uncies = [max(0.1, float(d.get("uncy", 10.0))) for d in all_distances]

    try:
        slope, _, r_val, _, _ = linregress(dates, distances)
        lrr = slope * 365.25
        if bank_suffix == "L":
            lrr = -lrr
        if f"LRR_{bank_suffix}_m_yr" in fields:
            row[fields.index(f"LRR_{bank_suffix}_m_yr")] = lrr
        if f"LRR_{bank_suffix}_R2" in fields:
            row[fields.index(f"LRR_{bank_suffix}_R2")] = r_val**2
    except Exception:
        pass

    try:
        weights = [1.0 / (u * u) for u in uncies]
        w_sum = sum(weights)
        x_w = sum(w * x for w, x in zip(weights, dates)) / w_sum
        y_w = sum(w * y for w, y in zip(weights, distances)) / w_sum

        ss_xx_w = sum(w * (x - x_w) ** 2 for w, x in zip(weights, dates))
        ss_xy_w = sum(w * (x - x_w) * (y - y_w) for w, x, y in zip(weights, dates, distances))

        if ss_xx_w > 1e-9:
            w_slope = ss_xy_w / ss_xx_w
            w_intercept = y_w - w_slope * x_w
            wlr = w_slope * 365.25
            if bank_suffix == "L":
                wlr = -wlr

            ss_tot_w = sum(w * (y - y_w) ** 2 for w, y in zip(weights, distances))
            ss_res_w = sum(w * (y - (w_intercept + w_slope * x)) ** 2 for w, x, y in zip(weights, dates, distances))
            wlr_r2 = max(0.0, min(1.0, 1.0 - (ss_res_w / ss_tot_w))) if ss_tot_w > 1e-9 else 1.0

            n_pts = len(dates)
            if n_pts > 2:
                s2_w = ss_res_w / (n_pts - 2)
                wlr_se = math.sqrt(max(0.0, s2_w / ss_xx_w)) * 365.25
            else:
                dt_days = abs(dates[1] - dates[0])
                wlr_se = (math.hypot(uncies[0], uncies[1]) / max(1.0, dt_days)) * 365.25

            if f"WLR_{bank_suffix}_m_yr" in fields:
                row[fields.index(f"WLR_{bank_suffix}_m_yr")] = wlr
            if f"WLR_{bank_suffix}_R2" in fields:
                row[fields.index(f"WLR_{bank_suffix}_R2")] = wlr_r2
            if f"WLR_{bank_suffix}_SE" in fields:
                row[fields.index(f"WLR_{bank_suffix}_SE")] = wlr_se
    except Exception:
        pass


def main(
    left_fc=None,
    right_fc=None,
    date_field=None,
    spacing=None,
    output_baseline_fc=None,
    output_fc=None,
    output_intersections_fc=None,
):
    """Legacy ArcPy implementation for Tool 1 (used as fallback if `river_analysis` is unavailable)."""
    temp_data_to_clean = []
    try:
        def get_catalog_path(fc):
            if not fc:
                return None
            try:
                return arcpy.Describe(fc).catalogPath
            except Exception:
                return fc

        if left_fc is None:
            left_fc = arcpy.GetParameterAsText(0)
        if right_fc is None:
            right_fc = arcpy.GetParameterAsText(1)
        if date_field is None:
            date_field = arcpy.GetParameterAsText(2)
        if spacing is None:
            spacing = arcpy.GetParameterAsText(3)
        if output_baseline_fc is None:
            output_baseline_fc = arcpy.GetParameterAsText(4)
        if output_fc is None:
            output_fc = arcpy.GetParameterAsText(5)
        if output_intersections_fc is None:
            output_intersections_fc = arcpy.GetParameterAsText(6)

        for fc in (left_fc, right_fc):
            if fc:
                try:
                    arcpy.management.SelectLayerByAttribute(fc, "CLEAR_SELECTION")
                except Exception:
                    pass

        left_fc = get_catalog_path(left_fc)
        right_fc = get_catalog_path(right_fc)
        spacing = parse_linear_unit(spacing, default_val=100.0)
        output_baseline_fc = output_baseline_fc or None
        output_fc = output_fc or None
        output_intersections_fc = output_intersections_fc or None

        primary_input = right_fc if right_fc else left_fc
        if not primary_input:
            raise ValueError("At least one input bank must be provided.")

        desc = arcpy.Describe(primary_input)
        sr_raw = desc.spatialReference
        sr = arcpy.SpatialReference(sr_raw.factoryCode)

        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS) "
                "(e.g., UTM) to calculate accurate linear distances."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")

        arcpy.env.outputCoordinateSystem = sr
        arcpy.env.outputZFlag = "Disabled"
        arcpy.env.outputMFlag = "Disabled"
        arcpy.env.XYDomain = "-10000000 -10000000 20000000 20000000"
        arcpy.env.XYTolerance = "0.001"
        arcpy.env.XYResolution = "0.0001"
        arcpy.env.extent = None
        arcpy.env.overwriteOutput = True
        arcpy.env.parallelProcessingFactor = "100%"

        opt_morph = auto_detect_optimal_morphometry(left_fc, right_fc, date_field, sr)
        offset = opt_morph["offset"]
        b_smooth = opt_morph["b_smooth"]
        length = opt_morph["length"]
        t_smooth = opt_morph["t_smooth"]

        if not right_fc:
            raise ValueError("Right Bank is required for automatic baseline.")
        if not date_field:
            raise ValueError("Date Field must be provided.")
        most_recent_bank = get_most_recent_bank(right_fc, date_field)
        temp_data_to_clean.append(most_recent_bank)

        bank_len = sum([row[0].length for row in arcpy.da.SearchCursor(most_recent_bank, ["SHAPE@"])])
        arcpy.AddMessage(f"  - Input bankline length: {bank_len:.2f} meters")

        baseline_fc = generate_geopandas_baseline(right_fc, most_recent_bank, offset, b_smooth, sr, left_fc=left_fc)
        temp_data_to_clean.append(baseline_fc)
        if output_baseline_fc:
            arcpy.management.CopyFeatures(baseline_fc, output_baseline_fc)
            arcpy.AddMessage(f"Generated baseline saved to: {output_baseline_fc}")

        transects_fc_temp = create_parallel_transects(baseline_fc, left_fc, spacing, length, t_smooth, sr)
        arcpy.management.CopyFeatures(transects_fc_temp, output_fc)
        transects_fc = output_fc

        existing_fields = {f.name.lower(): f.name for f in arcpy.ListFields(transects_fc)}
        if "transectid" in existing_fields:
            actual_name = existing_fields["transectid"]
            if actual_name != "TransectID":
                arcpy.management.AlterField(transects_fc, actual_name, "TransectID", "TransectID")
        else:
            raise RuntimeError(f"TransectID field is missing from generated transects. Fields found: {list(existing_fields.values())}")

        pre_intersection_checks(transects_fc, left_fc, right_fc, date_field)

        arcpy.AddMessage("Step 4/6: Calculating intersections...")
        arcpy.management.Dissolve(baseline_fc, "in_memory/dissolved_baseline")
        baseline_geom = [row[0] for row in arcpy.da.SearchCursor("in_memory/dissolved_baseline", ["SHAPE@"])][0]

        left_intersects_fc = calculate_intersections(transects_fc, left_fc, date_field, sr) if left_fc else None
        right_intersects_fc = calculate_intersections(transects_fc, right_fc, date_field, sr) if right_fc else None

        if left_intersects_fc:
            arcpy.management.AddField(left_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(left_intersects_fc, "Bank_Side", "'Left'", "PYTHON3")
            temp_data_to_clean.append(left_intersects_fc)

        if right_intersects_fc:
            arcpy.management.AddField(right_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(right_intersects_fc, "Bank_Side", "'Right'", "PYTHON3")
            temp_data_to_clean.append(right_intersects_fc)

        arcpy.AddMessage("Filtering transects: retaining only transects that cross all banklines with zero crossings...")

        def get_distinct_dates(fc, df):
            if not fc:
                return set()
            dts = set()
            with arcpy.da.SearchCursor(fc, [df]) as c:
                for r in c:
                    d = parse_date_field(r[0])
                    if d:
                        dts.add(d)
            return dts

        required_left_dates = get_distinct_dates(left_fc, date_field)
        required_right_dates = get_distinct_dates(right_fc, date_field)

        transect_hits = defaultdict(lambda: {"L": set(), "R": set()})
        if left_intersects_fc:
            with arcpy.da.SearchCursor(left_intersects_fc, ["TransectID", date_field]) as cur:
                for tid, d_val in cur:
                    d = parse_date_field(d_val)
                    if d:
                        transect_hits[tid]["L"].add(d)

        if right_intersects_fc:
            with arcpy.da.SearchCursor(right_intersects_fc, ["TransectID", date_field]) as cur:
                for tid, d_val in cur:
                    d = parse_date_field(d_val)
                    if d:
                        transect_hits[tid]["R"].add(d)

        all_candidate_geoms = {row[0]: row[1] for row in arcpy.da.SearchCursor(transects_fc, ["TransectID", "SHAPE@"])}
        full_coverage_tids = []
        for tid in sorted(all_candidate_geoms.keys()):
            l_ok = (len(transect_hits[tid]["L"]) >= len(required_left_dates)) if required_left_dates else True
            r_ok = (len(transect_hits[tid]["R"]) >= len(required_right_dates)) if required_right_dates else True
            if l_ok and r_ok:
                full_coverage_tids.append(tid)

        conflict_adj = defaultdict(set)
        for i in range(len(full_coverage_tids)):
            t1 = full_coverage_tids[i]
            g1 = all_candidate_geoms[t1]
            for j in range(i + 1, len(full_coverage_tids)):
                t2 = full_coverage_tids[j]
                g2 = all_candidate_geoms[t2]
                if g1.crosses(g2):
                    conflict_adj[t1].add(t2)
                    conflict_adj[t2].add(t1)

        surviving_tids = set(full_coverage_tids)
        while True:
            active_conflicts = {
                k: len(conflict_adj[k] & surviving_tids)
                for k in surviving_tids
                if len(conflict_adj[k] & surviving_tids) > 0
            }
            if not active_conflicts:
                break
            worst_tid = max(active_conflicts, key=active_conflicts.get)
            surviving_tids.remove(worst_tid)

        final_tids = sorted(list(surviving_tids))
        if not final_tids:
            raise ValueError("No transects met the full bankline coverage and non-crossing criteria.")

        old_to_new_tid = {old_tid: (idx + 1) for idx, old_tid in enumerate(final_tids)}

        with arcpy.da.UpdateCursor(output_fc, ["TransectID"]) as cur:
            for row in cur:
                old_id = row[0]
                if old_id in old_to_new_tid:
                    row[0] = old_to_new_tid[old_id]
                    cur.updateRow(row)
                else:
                    cur.deleteRow()

        transects_fc = output_fc

        def filter_and_remap_intersects(intersects_fc):
            if not intersects_fc:
                return
            with arcpy.da.UpdateCursor(intersects_fc, ["TransectID"]) as cur:
                for row in cur:
                    old_id = row[0]
                    if old_id in old_to_new_tid:
                        row[0] = old_to_new_tid[old_id]
                        cur.updateRow(row)
                    else:
                        cur.deleteRow()

        filter_and_remap_intersects(left_intersects_fc)
        filter_and_remap_intersects(right_intersects_fc)

        if output_intersections_fc:
            temp_intersects_to_merge = [fc for fc in [left_intersects_fc, right_intersects_fc] if fc]
            if temp_intersects_to_merge:
                field_mappings = arcpy.FieldMappings()
                output_fields = {"TransectID": "LONG", date_field: "DATE", "Bank_Side": "TEXT"}
                for out_name, out_type in output_fields.items():
                    fm = arcpy.FieldMap()
                    found_any = False
                    for temp_fc in temp_intersects_to_merge:
                        if out_name in [f.name for f in arcpy.ListFields(temp_fc)]:
                            fm.addInputField(temp_fc, out_name)
                            found_any = True
                    if found_any:
                        new_field = fm.outputField
                        new_field.name = out_name
                        new_field.aliasName = out_name.replace("_", " ")
                        new_field.type = out_type
                        fm.outputField = new_field
                        field_mappings.addFieldMap(fm)
                arcpy.management.Merge(temp_intersects_to_merge, output_intersections_fc, field_mappings)

        calculate_and_write_statistics(transects_fc, left_intersects_fc, right_intersects_fc, date_field, baseline_geom)
        arcpy.AddMessage("Analysis complete.")
    except Exception as e:
        arcpy.AddError(str(e))
        raise
    finally:
        try:
            arcpy.Delete_management("memory")
            arcpy.Delete_management("in_memory")
            for item in temp_data_to_clean:
                if arcpy.Exists(item):
                    arcpy.management.Delete(item)
        except Exception:
            pass


run_river_analysis = main


# =============================================================================
# MASTER TOOLBOX DEFINITION
# =============================================================================

class Toolbox(object):
    def __init__(self) -> None:
        self.label = "River Analysis Toolset"
        self.alias = "RiverAnalysisTools"
        self.description = (
            "ArcGIS Pro toolbox for river bankline extraction, historical bank change analysis, "
            "and channel migration forecasting: Part 1 extracts seasonal median-composite wetted "
            "river polygons (small bars filled, large islands preserved), outer banklines, and "
            "centerlines from Sentinel-2 and Landsat imagery; Part 2 measures bank erosion, "
            "bank-to-bank wetted width and shape metrics, and fluvial regimes; Part 3 forecasts "
            "future river positions and generates summary tables and charts."
        )
        self.tools = [
            RiverBodyExtractor,
            RiverBankChangeAnalysis,
            CustomPeriodChangeCalculator,
            BanklineMorphometricsCalculator,
            ChannelDynamicsCalculator,
            PlanformBudgetAnalyzer,
            RiverMigrationForecaster,
            AnomalyPOIDetector,
            RiverSummaryStatistics,
        ]



# =============================================================================
# TOOL 1.1: Automated River Bankline, Polygon & Centerline Extractor
# =============================================================================

class RiverBodyExtractor(object):
    def __init__(self) -> None:
        self.label = "1.1 Automated River Bankline, Polygon & Centerline Extractor"
        self.category = CAT_PART1
        self.description = (
            "Extracts seasonal median-composite wetted River Polygons (small bars/holes filled, "
            "large islands preserved; not hydraulic bankfull stage), outer Left and Right Banklines, "
            "and medial Centerlines from a river guide polyline and Sentinel-2 or Landsat satellite "
            "imagery. Default Cloud STAC mode streams free public Sentinel-2 (10 m) imagery and fills "
            "cloud gaps with free Landsat (30 m) imagery with no login required. Adjust seasonal dates "
            "(default 10-15 to 11-30), excluded months, cloud limits, Otsu water thresholds, exclusion "
            "polygons, and minimum bank clearance under River Configuration (Optional), or load/export "
            "a YAML file. Environments: honors workspace, scratchGDB, overwriteOutput, "
            "parallelProcessingFactor (when CPU Cores is -1), and outputCoordinateSystem; ignores "
            "extent, mask, cellSize, and snapRaster."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        # --- Primary parameters (top-level, expanded by default) ---
        p_guide = arcpy.Parameter(
            displayName="Input River Guide Polyline (Optional if Config YAML provided)",
            name="in_guide_polyline",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
        )
        p_guide.filter.list = ["Polyline"]

        p_mode = arcpy.Parameter(
            displayName="Extraction Mode",
            name="extraction_mode",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_mode.filter.type = "ValueList"
        p_mode.filter.list = EXTRACTION_MODES
        p_mode.value = EXTRACTION_MODES[0]

        p_imagery = arcpy.Parameter(
            displayName="Input Imagery Source or Download Cache Folder",
            name="imagery_source",
            datatype=["DEFolder", "GPRasterLayer", "DEFile"],
            parameterType="Optional",
            direction="Input",
        )
        p_imagery.enabled = False

        p_start_year = arcpy.Parameter(
            displayName="Start Year",
            name="start_year",
            datatype="GPLong",
            parameterType="Required",
            direction="Input",
        )
        p_start_year.value = 2020

        p_end_year = arcpy.Parameter(
            displayName="End Year",
            name="end_year",
            datatype="GPLong",
            parameterType="Required",
            direction="Input",
        )
        p_end_year.value = 2023

        p_sensor = arcpy.Parameter(
            displayName="Sensor Type",
            name="sensor_type",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_sensor.filter.type = "ValueList"
        p_sensor.filter.list = SENSOR_CHOICES
        p_sensor.value = SENSOR_CHOICES[0]

        p_out_gdb = arcpy.Parameter(
            displayName="Output Geodatabase or GeoPackage (Optional)",
            name="out_gdb",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
        )

        p_out_lb = arcpy.Parameter(
            displayName="Output Annual Left Bank Name",
            name="out_left_bank",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_out_lb.value = "Annual_Left_Banks"

        p_out_rb = arcpy.Parameter(
            displayName="Output Annual Right Bank Name",
            name="out_right_bank",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_out_rb.value = "Annual_Right_Banks"

        p_out_poly = arcpy.Parameter(
            displayName="Output Annual River Polygon Name (Optional)",
            name="out_polygon",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_out_poly.value = "Annual_River_Polygons"

        p_out_cl = arcpy.Parameter(
            displayName="Output Annual Centerline Name (Optional)",
            name="out_centerline",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_out_cl.value = "Annual_Centerlines"

        p_save_monthly = arcpy.Parameter(
            displayName="Save Intermediate 9-Step Diagnostic Layers",
            name="save_monthly",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        p_save_monthly.value = True

        # --- River Configuration (Optional, collapsed by default) ---
        p_yaml = arcpy.Parameter(
            displayName="River Config YAML (Optional)",
            name="river_config_yaml",
            datatype="DEFile",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_yaml.filter.list = ["yaml", "yml"]

        p_season_start = arcpy.Parameter(
            displayName="Dry-Season Window Start (MM-DD, Optional)",
            name="season_start",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_season_start.value = None

        p_season_end = arcpy.Parameter(
            displayName="Dry-Season Window End (MM-DD, Optional)",
            name="season_end",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_season_end.value = None

        p_exclude_months = arcpy.Parameter(
            displayName="Exclude Months (1-12, Comma-Separated, Optional)",
            name="exclude_months",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_exclude_months.value = None

        p_max_cloud = arcpy.Parameter(
            displayName="Max Scene Cloud Cover (%, Optional)",
            name="max_cloud_cover_pct",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_max_cloud.value = None

        p_otsu_min = arcpy.Parameter(
            displayName="Adaptive Otsu Lower Rail (Optional)",
            name="otsu_rail_min",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_otsu_min.value = None

        p_otsu_max = arcpy.Parameter(
            displayName="Adaptive Otsu Upper Rail (Optional)",
            name="otsu_rail_max",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_otsu_max.value = None

        p_excl_polys = arcpy.Parameter(
            displayName="Exclusion Polygons Mask (Optional)",
            name="exclusion_polygons",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_excl_polys.filter.list = ["Polygon"]

        p_min_clear = arcpy.Parameter(
            displayName="Minimum Channel Clearance (m, Optional)",
            name="min_channel_clearance_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_min_clear.value = None

        p_export_yaml = arcpy.Parameter(
            displayName="Export Resolved River Config YAML (Optional)",
            name="export_config_yaml",
            datatype="DEFile",
            parameterType="Optional",
            direction="Output",
            category="River Configuration (Optional)",
        )
        p_export_yaml.filter.list = ["yaml", "yml"]

        p_auto_cal = arcpy.Parameter(
            displayName="Auto-Discover Optimal Geomorphic Regimes",
            name="auto_calibrate_regimes",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="River Configuration (Optional)",
        )
        p_auto_cal.filter.type = "ValueList"
        p_auto_cal.filter.list = ["auto", "always", "off"]
        p_auto_cal.value = "auto"

        # --- Advanced Options (collapsed by default) ---
        p_show_adv = arcpy.Parameter(
            displayName="Show Advanced Options",
            name="show_advanced_options",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_show_adv.value = False

        p_infill = arcpy.Parameter(
            displayName="Enable Landsat Cloud/Void Infill (for Sentinel-2 >=2016)",
            name="enable_landsat_infill",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_infill.value = True
        p_infill.enabled = False

        p_buffer = arcpy.Parameter(
            displayName="Corridor Buffer Distance (km)",
            name="buffer_km",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_buffer.value = 10.0
        p_buffer.enabled = False

        p_trim = arcpy.Parameter(
            displayName="Start/End Trim Distance (km)",
            name="trim_km",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_trim.value = 1.0
        p_trim.enabled = False

        p_metric_crs = arcpy.Parameter(
            displayName="Corridor Metric CRS Mode",
            name="metric_crs_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_metric_crs.filter.type = "ValueList"
        p_metric_crs.filter.list = [
            "dynamic_utm",
            "central_utm",
            "corridor_tmerc",
            "corridor_omerc",
            "corridor_albers",
            "epsg:3857",
        ]
        p_metric_crs.value = "dynamic_utm"
        p_metric_crs.enabled = False

        p_voronoi_step = arcpy.Parameter(
            displayName="Centerline Voronoi Step (m, empty = Auto-Scale)",
            name="voronoi_step_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_voronoi_step.value = None
        p_voronoi_step.enabled = False

        p_snap_dist = arcpy.Parameter(
            displayName="Bank Snap Search Distance (m, empty = Auto-Scale)",
            name="snap_search_dist_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_snap_dist.value = None
        p_snap_dist.enabled = False

        p_offset = arcpy.Parameter(
            displayName="Water Index Sensitivity Offset",
            name="water_offset",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_offset.value = 0.0
        p_offset.enabled = False

        p_min_area = arcpy.Parameter(
            displayName="Minimum Water Body Area (Hectares)",
            name="min_area_ha",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_min_area.value = 2.0
        p_min_area.enabled = False

        p_water_index = arcpy.Parameter(
            displayName="Water Index Extraction Method",
            name="water_index_method",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_water_index.filter.type = "ValueList"
        p_water_index.filter.list = WATER_INDEX_CHOICES
        p_water_index.value = WATER_INDEX_CHOICES[0]
        p_water_index.enabled = False

        p_hls_harm = arcpy.Parameter(
            displayName="Harmonize Landsat Infill to Sentinel-2 Bandpass (HLS)",
            name="hls_harmonize",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_hls_harm.value = True
        p_hls_harm.enabled = False

        p_min_missing = arcpy.Parameter(
            displayName="Minimum Corridor Cloud/Void % to Trigger Infill",
            name="min_corridor_missing_pct",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_min_missing.value = 0.5
        p_min_missing.enabled = False

        p_kernel_rad = arcpy.Parameter(
            displayName="Morphological Kernel Radius (px, empty = Auto-Scale)",
            name="kernel_radius",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_kernel_rad.value = None
        p_kernel_rad.enabled = False

        p_use_barrier = arcpy.Parameter(
            displayName="Enforce Optional 3D DEM Valley-Wall Barrier (Off by Default)",
            name="use_dem_barrier",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_use_barrier.value = False
        p_use_barrier.enabled = False

        p_dem = arcpy.Parameter(
            displayName="Digital Elevation Model (DEM) Raster (Optional)",
            name="dem_path",
            datatype=["DEFile", "GPRasterLayer"],
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_dem.enabled = False

        p_relief = arcpy.Parameter(
            displayName="Barrier Relative Relief Threshold (m)",
            name="barrier_relief_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_relief.value = 30.0
        p_relief.enabled = False

        p_relief_mode = arcpy.Parameter(
            displayName="DEM Valley Relief Mode",
            name="relief_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_relief_mode.filter.type = "ValueList"
        p_relief_mode.filter.list = ["hand", "euclidean"]
        p_relief_mode.value = "hand"
        p_relief_mode.enabled = False

        p_cores = arcpy.Parameter(
            displayName="Parallel Processing (CPU Cores)",
            name="parallel_cores",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_cores.value = -1
        p_cores.enabled = False

        p_storage_mode = arcpy.Parameter(
            displayName="Raster Tile Storage Mode",
            name="raster_storage_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_storage_mode.filter.type = "ValueList"
        p_storage_mode.filter.list = ["full", "compact", "stream_cleanup"]
        p_storage_mode.value = "full"
        p_storage_mode.enabled = False

        p_chunk_km = arcpy.Parameter(
            displayName="Mega-Corridor Chunk Length (km, empty = Disable)",
            name="corridor_chunk_km",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_chunk_km.value = 1000.0
        p_chunk_km.enabled = False

        p_early_cov = arcpy.Parameter(
            displayName="STAC Early-Stop Corridor Coverage (%)",
            name="early_stop_coverage_pct",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_early_cov.value = 99.0
        p_early_cov.enabled = False

        # --- API Credentials (Optional, collapsed by default; all secrets use GPStringHidden) ---
        p_creds_json = arcpy.Parameter(
            displayName="Credentials JSON File (Optional)",
            name="credentials_json_file",
            datatype="DEFile",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_creds_json.filter.list = ["json"]
        p_creds_json.enabled = False

        p_cdse_cid = arcpy.Parameter(
            displayName="Copernicus CDSE OAuth Client ID (Optional)",
            name="cdse_client_id",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_cdse_cid.enabled = False

        p_cdse_csec = arcpy.Parameter(
            displayName="Copernicus CDSE OAuth Client Secret (Optional)",
            name="cdse_client_secret",
            datatype="GPStringHidden",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_cdse_csec.enabled = False

        p_cdse_user = arcpy.Parameter(
            displayName="Copernicus CDSE Username / Email (Optional)",
            name="cdse_username",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_cdse_user.enabled = False

        p_cdse_pass = arcpy.Parameter(
            displayName="Copernicus CDSE Password (Optional)",
            name="cdse_password",
            datatype="GPStringHidden",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_cdse_pass.enabled = False

        p_usgs_user = arcpy.Parameter(
            displayName="USGS M2M Username (Optional)",
            name="usgs_username",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_usgs_user.enabled = False

        p_usgs_tok = arcpy.Parameter(
            displayName="USGS M2M Application Token (Optional)",
            name="usgs_app_token",
            datatype="GPStringHidden",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_usgs_tok.enabled = False

        p_pc_key = arcpy.Parameter(
            displayName="Planetary Computer Subscription Key (Optional)",
            name="pc_subscription_key",
            datatype="GPStringHidden",
            parameterType="Optional",
            direction="Input",
            category="API Credentials (Optional)",
        )
        p_pc_key.enabled = False

        return [
            p_guide,
            p_mode,
            p_imagery,
            p_start_year,
            p_end_year,
            p_sensor,
            p_out_gdb,
            p_out_lb,
            p_out_rb,
            p_out_poly,
            p_out_cl,
            p_save_monthly,
            p_yaml,
            p_season_start,
            p_season_end,
            p_exclude_months,
            p_max_cloud,
            p_otsu_min,
            p_otsu_max,
            p_excl_polys,
            p_min_clear,
            p_export_yaml,
            p_auto_cal,
            p_show_adv,
            p_infill,
            p_buffer,
            p_trim,
            p_metric_crs,
            p_voronoi_step,
            p_snap_dist,
            p_offset,
            p_min_area,
            p_water_index,
            p_hls_harm,
            p_min_missing,
            p_kernel_rad,
            p_use_barrier,
            p_dem,
            p_relief,
            p_relief_mode,
            p_cores,
            p_storage_mode,
            p_chunk_km,
            p_early_cov,
            p_creds_json,
            p_cdse_cid,
            p_cdse_csec,
            p_cdse_user,
            p_cdse_pass,
            p_usgs_user,
            p_usgs_tok,
            p_pc_key,
        ]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        mode = _param_text(pm.get("extraction_mode")) or EXTRACTION_MODES[0]
        norm_mode = _normalize_extraction_mode(mode)

        is_stac = norm_mode == "nogee_stac"
        is_direct = norm_mode == "m2m_download"
        is_local = norm_mode == "local_tiles"

        show_adv = bool(pm["show_advanced_options"].value) if "show_advanced_options" in pm and pm["show_advanced_options"].value is not None else False
        use_barrier = bool(pm["use_dem_barrier"].value) if "use_dem_barrier" in pm and pm["use_dem_barrier"].value is not None else False

        pm["imagery_source"].enabled = is_direct or is_local
        for adv_name in (
            "enable_landsat_infill",
            "buffer_km",
            "trim_km",
            "metric_crs_mode",
            "voronoi_step_m",
            "snap_search_dist_m",
            "water_offset",
            "min_area_ha",
            "water_index_method",
            "hls_harmonize",
            "min_corridor_missing_pct",
            "kernel_radius",
            "use_dem_barrier",
            "parallel_cores",
            "raster_storage_mode",
            "corridor_chunk_km",
            "early_stop_coverage_pct",
        ):
            if adv_name in pm:
                pm[adv_name].enabled = show_adv

        pm["dem_path"].enabled = bool(show_adv and use_barrier)
        pm["barrier_relief_m"].enabled = bool(show_adv and use_barrier)
        if "relief_mode" in pm:
            pm["relief_mode"].enabled = bool(show_adv and use_barrier)

        # Direct Download requires credentials so unlock them immediately when Direct Download is chosen
        pm["credentials_json_file"].enabled = bool(is_direct or (show_adv and is_stac))
        pm["cdse_client_id"].enabled = bool(is_direct)
        pm["cdse_client_secret"].enabled = bool(is_direct)
        pm["cdse_username"].enabled = bool(is_direct)
        pm["cdse_password"].enabled = bool(is_direct)
        pm["usgs_username"].enabled = bool(is_direct)
        pm["usgs_app_token"].enabled = bool(is_direct)
        pm["pc_subscription_key"].enabled = bool(show_adv and is_stac)

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        for p in parameters:
            p.clearMessage()

        guide_val = _param_text(pm.get("in_guide_polyline"))
        yaml_val = _param_text(pm.get("river_config_yaml"))
        mode = _param_text(pm.get("extraction_mode")) or EXTRACTION_MODES[0]
        norm_mode = _normalize_extraction_mode(mode)
        imagery_val = _param_text(pm.get("imagery_source"))
        sensor = _param_text(pm.get("sensor_type")) or SENSOR_CHOICES[0]

        if not guide_val and not yaml_val:
            pm["in_guide_polyline"].setErrorMessage(
                "Provide either an Input River Guide Polyline or a River Config YAML file."
            )

        if guide_val:
            _validate_projected_crs(pm["in_guide_polyline"], "Input River Guide Polyline")

        if yaml_val:
            if not yaml_val.lower().endswith((".yaml", ".yml")):
                pm["river_config_yaml"].setErrorMessage("River Config YAML must be a .yaml or .yml file.")
            elif not os.path.isfile(yaml_val):
                pm["river_config_yaml"].setErrorMessage(f"River Config YAML file not found: {yaml_val}")

        # Native River Configuration validation
        mmdd_valid = {}
        for mmdd_name in ("season_start", "season_end"):
            if mmdd_name in pm:
                mmdd_val = _param_text(pm[mmdd_name])
                if mmdd_val:
                    err = _validate_mm_dd_text(mmdd_val)
                    if err:
                        pm[mmdd_name].setErrorMessage(err)
                    else:
                        mmdd_valid[mmdd_name] = mmdd_val

        if "exclude_months" in pm:
            excl_val = _param_text(pm["exclude_months"])
            if excl_val:
                excl_months, excl_err = _parse_exclude_months_text(excl_val)
                if excl_err:
                    pm["exclude_months"].setErrorMessage(excl_err)
                elif "season_start" in mmdd_valid and "season_end" in mmdd_valid:
                    win_months = _months_in_season_window(mmdd_valid["season_start"], mmdd_valid["season_end"])
                    remaining = [m for m in win_months if m not in set(excl_months)]
                    if not remaining:
                        pm["exclude_months"].setErrorMessage(
                            f"Exclude Months ({excl_val}) removes all months in the season window "
                            f"{mmdd_valid['season_start']} to {mmdd_valid['season_end']}. "
                            "Keep at least one month active."
                        )

        if "max_cloud_cover_pct" in pm and pm["max_cloud_cover_pct"].value is not None:
            mc_v = float(pm["max_cloud_cover_pct"].value)
            if mc_v < 0.0 or mc_v > 100.0:
                pm["max_cloud_cover_pct"].setErrorMessage("Max Scene Cloud Cover (%) must be between 0 and 100.")

        rail_min = pm["otsu_rail_min"].value if "otsu_rail_min" in pm else None
        rail_max = pm["otsu_rail_max"].value if "otsu_rail_max" in pm else None
        if rail_min is not None:
            rmin_f = float(rail_min)
            if rmin_f < -1.0 or rmin_f > 1.0:
                pm["otsu_rail_min"].setErrorMessage("Adaptive Otsu Lower Rail must be between -1.0 and 1.0.")
        if rail_max is not None:
            rmax_f = float(rail_max)
            if rmax_f < -1.0 or rmax_f > 1.0:
                pm["otsu_rail_max"].setErrorMessage("Adaptive Otsu Upper Rail must be between -1.0 and 1.0.")
        if rail_min is not None and rail_max is not None and float(rail_min) >= float(rail_max):
            pm["otsu_rail_min"].setErrorMessage("Adaptive Otsu Lower Rail must be strictly less than Upper Rail.")

        if "min_channel_clearance_m" in pm and pm["min_channel_clearance_m"].value is not None:
            if float(pm["min_channel_clearance_m"].value) < 0.0:
                pm["min_channel_clearance_m"].setErrorMessage("Minimum Channel Clearance (m) cannot be negative.")

        if "export_config_yaml" in pm:
            exp_val = _param_text(pm["export_config_yaml"])
            if exp_val and not exp_val.lower().endswith((".yaml", ".yml")):
                pm["export_config_yaml"].setErrorMessage("Export Resolved River Config YAML must end with .yaml or .yml.")

        # Temporal validation
        max_valid_year = datetime.datetime.now().year + 1
        s_yr = pm["start_year"].value
        e_yr = pm["end_year"].value
        if s_yr is not None:
            s_yr_i = int(s_yr)
            if s_yr_i < 1972 or s_yr_i > max_valid_year:
                pm["start_year"].setErrorMessage(f"Start Year must be between 1972 and {max_valid_year}.")
        if e_yr is not None:
            e_yr_i = int(e_yr)
            if e_yr_i < 1972 or e_yr_i > max_valid_year:
                pm["end_year"].setErrorMessage(f"End Year must be between 1972 and {max_valid_year}.")
        if s_yr is not None and e_yr is not None and int(s_yr) > int(e_yr):
            pm["start_year"].setErrorMessage("Start Year must be less than or equal to End Year.")
        if e_yr is not None and int(e_yr) < 2015 and "sentinel-2" in sensor.lower() and "auto" not in sensor.lower():
            pm["sensor_type"].setErrorMessage(
                "Sentinel-2 L2A imagery begins in mid-2015. Select 'Auto' or 'Landsat 8/9 C2 L2 (30m)' for years < 2015."
            )

        # Positive numeric bounds
        if pm["buffer_km"].value is not None and float(pm["buffer_km"].value) <= 0:
            pm["buffer_km"].setErrorMessage("Corridor Buffer Distance must be greater than 0 km.")
        if pm["trim_km"].value is not None and float(pm["trim_km"].value) < 0:
            pm["trim_km"].setErrorMessage("Start/End Trim Distance cannot be negative.")
        if pm["min_area_ha"].value is not None and float(pm["min_area_ha"].value) <= 0:
            pm["min_area_ha"].setErrorMessage("Minimum Water Body Area must be greater than 0 hectares.")
        if "voronoi_step_m" in pm and pm["voronoi_step_m"].value is not None and float(pm["voronoi_step_m"].value) <= 0:
            pm["voronoi_step_m"].setErrorMessage("Centerline Voronoi Step must be greater than 0 meters (or empty for auto).")
        if "snap_search_dist_m" in pm and pm["snap_search_dist_m"].value is not None and float(pm["snap_search_dist_m"].value) <= 0:
            pm["snap_search_dist_m"].setErrorMessage("Bank Snap Search Distance must be greater than 0 meters (or empty for auto).")
        if "min_corridor_missing_pct" in pm and pm["min_corridor_missing_pct"].value is not None:
            miss_v = float(pm["min_corridor_missing_pct"].value)
            if miss_v < 0.0 or miss_v > 100.0:
                pm["min_corridor_missing_pct"].setErrorMessage("Minimum Corridor Cloud/Void % must be in [0.0, 100.0].")
        if "kernel_radius" in pm and pm["kernel_radius"].value is not None and int(pm["kernel_radius"].value) < 1:
            pm["kernel_radius"].setErrorMessage("Morphological Kernel Radius must be >= 1 pixel (or empty for auto).")
        if "corridor_chunk_km" in pm and pm["corridor_chunk_km"].value is not None and float(pm["corridor_chunk_km"].value) <= 0:
            pm["corridor_chunk_km"].setErrorMessage("Mega-Corridor Chunk Length must be > 0 km (or empty to disable).")
        if "early_stop_coverage_pct" in pm and pm["early_stop_coverage_pct"].value is not None:
            cov_v = float(pm["early_stop_coverage_pct"].value)
            if cov_v <= 0.0 or cov_v > 100.0:
                pm["early_stop_coverage_pct"].setErrorMessage("STAC Early-Stop Corridor Coverage % must be in (0.0, 100.0].")
        if bool(pm["use_dem_barrier"].value) and pm["barrier_relief_m"].value is not None and float(pm["barrier_relief_m"].value) <= 0:
            pm["barrier_relief_m"].setErrorMessage("Barrier Relative Relief Threshold must be greater than 0 meters.")

        # Mode-specific source & credential validation
        creds_file = _param_text(pm.get("credentials_json_file"))
        if creds_file and not os.path.isfile(creds_file):
            pm["credentials_json_file"].setErrorMessage(f"Credentials JSON file not found: {creds_file}")
            return

        creds = resolve_credentials(
            credentials_json_file=creds_file,
            cdse_client_id=_param_text(pm.get("cdse_client_id")),
            cdse_client_secret=_param_text(pm.get("cdse_client_secret")),
            cdse_username=_param_text(pm.get("cdse_username")),
            cdse_password=_param_text(pm.get("cdse_password")),
            usgs_username=_param_text(pm.get("usgs_username")),
            usgs_app_token=_param_text(pm.get("usgs_app_token")),
            pc_subscription_key=_param_text(pm.get("pc_subscription_key")),
        )

        if norm_mode == "local_tiles":
            if not imagery_val:
                pm["imagery_source"].setErrorMessage(
                    "Local Imagery Folder mode requires 'Input Imagery Source or Download Cache Folder'."
                )
        elif norm_mode == "m2m_download":
            cdse_c = creds["copernicus_cdse"]
            usgs_c = creds["usgs_m2m"]
            has_cdse = bool(
                (cdse_c["client_id"] and cdse_c["client_secret"])
                or (cdse_c["username"] and cdse_c["password"])
            )
            has_usgs = bool(usgs_c["username"] and usgs_c["application_token"])

            s_low = sensor.lower()
            need_s2 = ("sentinel-2" in s_low) or ("auto" in s_low and (e_yr is None or int(e_yr) >= 2016))
            need_ls_primary = ("landsat" in s_low) or ("auto" in s_low and s_yr is not None and int(s_yr) < 2016)
            need_ls_infill = bool(pm["enable_landsat_infill"].value) and need_s2

            if need_s2 and not has_cdse:
                pm["cdse_client_id"].setErrorMessage(
                    "Direct Download with Sentinel-2 requires Copernicus CDSE credentials "
                    "(Client ID + Secret, or Username + Password) via parameters, Credentials JSON, or env vars."
                )
            if need_ls_primary and not has_usgs:
                pm["usgs_username"].setErrorMessage(
                    "Direct Download with Landsat requires USGS M2M credentials "
                    "(Username + Application Token) via parameters, Credentials JSON, or env vars."
                )
            elif need_ls_infill and not has_usgs:
                pm["usgs_username"].setWarningMessage(
                    "USGS M2M credentials not provided; Landsat cloud infill will be skipped during Direct Download."
                )

    def execute(self, parameters: List[Any], messages: Any) -> Dict[str, Any]:
        pm = _param_map(parameters)
        guide_fc = _resolve_arcgis_dataset_path(_param_text(pm["in_guide_polyline"]) or None)
        yaml_path = _param_text(pm["river_config_yaml"]) or None
        extraction_mode = _param_text(pm["extraction_mode"]) or EXTRACTION_MODES[0]
        source_mode = _normalize_extraction_mode(extraction_mode)
        imagery_source = _param_text(pm["imagery_source"]) or ""
        start_year = int(pm["start_year"].value)
        end_year = int(pm["end_year"].value)
        sensor_type = _param_text(pm["sensor_type"]) or SENSOR_CHOICES[0]
        enable_infill = bool(pm["enable_landsat_infill"].value) if pm["enable_landsat_infill"].value is not None else True
        buffer_km = float(pm["buffer_km"].value) if pm["buffer_km"].value is not None else 10.0
        trim_km = float(pm["trim_km"].value) if pm["trim_km"].value is not None else 1.0
        metric_crs_mode = _param_text(pm.get("metric_crs_mode")) or "dynamic_utm"
        raw_vstep = pm["voronoi_step_m"].value if "voronoi_step_m" in pm else None
        voronoi_step_m = float(raw_vstep) if raw_vstep is not None and str(raw_vstep).strip() != "" and float(raw_vstep) > 0 else None
        raw_snap = pm["snap_search_dist_m"].value if "snap_search_dist_m" in pm else None
        snap_search_dist_m = float(raw_snap) if raw_snap is not None and str(raw_snap).strip() != "" and float(raw_snap) > 0 else None
        water_offset = float(pm["water_offset"].value) if pm["water_offset"].value is not None else 0.0
        min_area_ha = float(pm["min_area_ha"].value) if pm["min_area_ha"].value is not None else 2.0
        water_index_method = _param_text(pm["water_index_method"]) or WATER_INDEX_CHOICES[0]
        hls_harmonize = bool(pm["hls_harmonize"].value) if "hls_harmonize" in pm and pm["hls_harmonize"].value is not None else True
        min_corridor_missing_pct = (
            float(pm["min_corridor_missing_pct"].value)
            if "min_corridor_missing_pct" in pm and pm["min_corridor_missing_pct"].value is not None
            else 0.5
        )
        raw_krad = pm["kernel_radius"].value if "kernel_radius" in pm else None
        kernel_radius = int(raw_krad) if raw_krad is not None and str(raw_krad).strip() != "" else None
        dem_path = _resolve_arcgis_dataset_path(_param_text(pm["dem_path"]) or None)
        use_dem_barrier = bool(pm["use_dem_barrier"].value) if pm["use_dem_barrier"].value is not None else False
        barrier_relief_m = float(pm["barrier_relief_m"].value) if pm["barrier_relief_m"].value is not None else 30.0
        relief_mode = _param_text(pm.get("relief_mode")) or "hand"
        raw_out_gdb = _resolve_arcgis_output_path(_param_text(pm["out_gdb"]))
        out_gdb = _resolve_default_output_container(raw_out_gdb, "river_banklines.gpkg")
        out_lb = _param_text(pm["out_left_bank"]) or "Annual_Left_Banks"
        out_rb = _param_text(pm["out_right_bank"]) or "Annual_Right_Banks"
        out_poly = _param_text(pm.get("out_polygon")) or "Annual_River_Polygons"
        out_cl = _param_text(pm.get("out_centerline")) or "Annual_Centerlines"
        save_monthly = bool(pm["save_monthly"].value) if pm["save_monthly"].value is not None else True
        parallel_cores = int(pm["parallel_cores"].value) if pm["parallel_cores"].value is not None else -1
        explicit_workers = _resolve_parallel_workers(parallel_cores, default_workers=None)
        n_years_req = max(1, int(end_year) - int(start_year) + 1)
        if explicit_workers is None:
            worker_opt_kwargs: Dict[str, Any] = {
                "max_tile_workers": None,
                "max_chunk_workers": None,
                "parallel_years": None,
            }
            worker_summary = "auto (hardware-aware)"
        elif explicit_workers == 1:
            worker_opt_kwargs = {
                "max_tile_workers": 1,
                "max_chunk_workers": 1,
                "parallel_years": 1,
            }
            worker_summary = "1"
        else:
            worker_opt_kwargs = {
                "max_chunk_workers": None,
                "parallel_years": min(int(explicit_workers), n_years_req),
            }
            worker_summary = str(explicit_workers)
        fallback_jobs = int(explicit_workers) if explicit_workers is not None else 8
        raster_storage_mode = _param_text(pm.get("raster_storage_mode")) or "full"
        raw_chunk_km = pm["corridor_chunk_km"].value if "corridor_chunk_km" in pm else 1000.0
        corridor_chunk_km = (
            float(raw_chunk_km)
            if raw_chunk_km is not None and str(raw_chunk_km).strip() != "" and float(raw_chunk_km) > 0
            else None
        )
        raw_early_cov = pm["early_stop_coverage_pct"].value if "early_stop_coverage_pct" in pm else 99.0
        early_stop_coverage_pct = float(raw_early_cov) if raw_early_cov is not None and str(raw_early_cov).strip() != "" else 99.0

        # Native River Configuration overrides (None = inherit YAML or built-in default)
        season_start = _param_text(pm.get("season_start")) or None
        season_end = _param_text(pm.get("season_end")) or None
        exclude_months = _param_text(pm.get("exclude_months")) or None
        raw_max_cloud = pm["max_cloud_cover_pct"].value if "max_cloud_cover_pct" in pm else None
        max_cloud_cover_pct = float(raw_max_cloud) if raw_max_cloud is not None and str(raw_max_cloud).strip() != "" else None
        raw_otsu_min = pm["otsu_rail_min"].value if "otsu_rail_min" in pm else None
        otsu_rail_min = float(raw_otsu_min) if raw_otsu_min is not None and str(raw_otsu_min).strip() != "" else None
        raw_otsu_max = pm["otsu_rail_max"].value if "otsu_rail_max" in pm else None
        otsu_rail_max = float(raw_otsu_max) if raw_otsu_max is not None and str(raw_otsu_max).strip() != "" else None
        exclusion_polygons = _resolve_arcgis_dataset_path(_param_text(pm.get("exclusion_polygons")) or None)
        raw_min_clear = pm["min_channel_clearance_m"].value if "min_channel_clearance_m" in pm else None
        min_channel_clearance_m = float(raw_min_clear) if raw_min_clear is not None and str(raw_min_clear).strip() != "" else None
        export_config_yaml = _param_text(pm.get("export_config_yaml")) or None
        auto_calibrate_regimes = _param_text(pm.get("auto_calibrate_regimes")) or "auto"

        _check_overwrite_output(
            [
                export_config_yaml,
                os.path.join(out_gdb, out_lb) if out_gdb.lower().endswith(".gdb") else None,
                os.path.join(out_gdb, out_rb) if out_gdb.lower().endswith(".gdb") else None,
            ]
        )

        creds = resolve_credentials(
            credentials_json_file=_param_text(pm["credentials_json_file"]),
            cdse_client_id=_param_text(pm["cdse_client_id"]),
            cdse_client_secret=_param_text(pm["cdse_client_secret"]),
            cdse_username=_param_text(pm["cdse_username"]),
            cdse_password=_param_text(pm["cdse_password"]),
            usgs_username=_param_text(pm["usgs_username"]),
            usgs_app_token=_param_text(pm["usgs_app_token"]),
            pc_subscription_key=_param_text(pm["pc_subscription_key"]),
        )
        with _tool_log_context(
            "RiverBodyExtractor",
            {
                "guide_fc": guide_fc,
                "yaml_path": yaml_path,
                "mode": extraction_mode,
                "source_mode": source_mode,
                "years": f"{start_year}-{end_year}",
                "out_gdb": out_gdb,
                "max_workers": worker_summary,
            },
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.credentials import CredentialsConfig  # type: ignore
                from river_analysis.extraction import extract_banklines  # type: ignore

                creds_cfg = CredentialsConfig.resolve(
                    cdse_client_id=_param_text(pm["cdse_client_id"]) or None,
                    cdse_client_secret=_param_text(pm["cdse_client_secret"]) or None,
                    cdse_username=_param_text(pm["cdse_username"]) or None,
                    cdse_password=_param_text(pm["cdse_password"]) or None,
                    usgs_username=_param_text(pm["usgs_username"]) or None,
                    usgs_token=_param_text(pm["usgs_app_token"]) or None,
                    pc_subscription_key=_param_text(pm["pc_subscription_key"]) or None,
                    credentials_file=_param_text(pm["credentials_json_file"]) or None,
                )
                arcpy.AddMessage(
                    f"Extraction mode: {extraction_mode} | Output container: {out_gdb} | Workers: {worker_summary} | Credentials summary: {creds_cfg.redacted_dict()}"
                )
                ext_opt_kwargs = _filter_supported_kwargs(
                    extract_banklines,
                    {
                        "kernel_radius": kernel_radius,
                        "metric_crs_mode": metric_crs_mode,
                        "hls_harmonize": hls_harmonize,
                        "min_corridor_missing_pct": min_corridor_missing_pct,
                        "voronoi_step_m": voronoi_step_m,
                        "relief_mode": relief_mode,
                        "snap_search_dist_m": snap_search_dist_m,
                        "raster_storage_mode": raster_storage_mode,
                        "corridor_chunk_km": corridor_chunk_km,
                        "early_stop_coverage_pct": early_stop_coverage_pct,
                        "season_start": season_start,
                        "season_end": season_end,
                        "exclude_months": exclude_months,
                        "max_cloud_cover_pct": max_cloud_cover_pct,
                        "otsu_rail_min": otsu_rail_min,
                        "otsu_rail_max": otsu_rail_max,
                        "exclusion_polygons": exclusion_polygons,
                        "min_channel_clearance_m": min_channel_clearance_m,
                        "export_config_yaml": export_config_yaml,
                        "auto_calibrate_regimes": auto_calibrate_regimes,
                        **worker_opt_kwargs,
                    },
                )
                result = extract_banklines(
                    guide_polyline=guide_fc,
                    river_config=yaml_path,
                    source_mode=source_mode,
                    start_year=start_year,
                    end_year=end_year,
                    sensor_type=sensor_type,
                    buffer_km=buffer_km,
                    trim_km=trim_km,
                    water_offset=water_offset,
                    min_area_ha=min_area_ha,
                    out_path=out_gdb,
                    out_left_bank=out_lb,
                    out_right_bank=out_rb,
                    out_centerline=out_cl,
                    out_polygon=out_poly,
                    tiles_dir=imagery_source or None,
                    dem_path=dem_path,
                    use_dem_barrier=use_dem_barrier,
                    barrier_relief_m=barrier_relief_m,
                    enable_landsat_infill=enable_infill,
                    water_index_method=water_index_method,
                    credentials=creds_cfg,
                    max_workers=explicit_workers,
                    write_intermediate_layers=save_monthly,
                    **ext_opt_kwargs,
                )
                _reproject_outputs_if_env_crs(
                    [
                        getattr(result, "left_bank_path", None),
                        getattr(result, "right_bank_path", None),
                        getattr(result, "polygon_path", None),
                        getattr(result, "centerline_path", None),
                    ],
                    "RiverBodyExtractor",
                )
                arcpy.AddMessage(
                    f"Extracted {getattr(result, 'left_count', '?')} Left & {getattr(result, 'right_count', '?')} "
                    f"Right banklines across years {getattr(result, 'years_extracted', getattr(result, 'years', []))}"
                    f" -> {getattr(result, 'out_path', out_gdb)}"
                )
                return result

            arcpy.AddMessage(f"Extraction mode: {extraction_mode} | Credentials summary: {redact_credentials(creds)}")

            if source_mode == "nogee_stac" and yaml_path:
                from scripts.pipelines.run_nogee_corridor import main as nogee_main
                from scripts.arcpy_engines.utils_config import load_river_config

                cfg = load_river_config(yaml_path)
                for yr in range(start_year, end_year + 1):
                    nogee_main(["--river", cfg.river.id, "--year", str(yr)])
                return {"status": "completed", "mode": extraction_mode, "river": cfg.river.id}

            if exclude_months:
                arcpy.AddWarning(
                    "exclude_months is only supported by the river_analysis backend; "
                    "ignoring exclude_months in legacy ArcPy fallback mode."
                )
            from RiverBodyExtractor import run_river_body_extractor

            return run_river_body_extractor(
                guide_fc=guide_fc,
                imagery_source=imagery_source,
                start_year=start_year,
                end_year=end_year,
                sensor_type=sensor_type,
                buffer_km=buffer_km,
                trim_km=trim_km,
                water_offset=water_offset,
                min_area_ha=min_area_ha,
                out_gdb=out_gdb,
                out_left_bank=out_lb,
                out_right_bank=out_rb,
                save_monthly=save_monthly,
                n_jobs=fallback_jobs,
                dem_path=dem_path,
                use_dem_barrier=use_dem_barrier,
                barrier_relief_m=barrier_relief_m,
                enable_landsat_infill=enable_infill,
                water_index_method=water_index_method,
            )


# =============================================================================
# TOOL 1: River Bank Change Analysis
# =============================================================================

class RiverBankChangeAnalysis(object):
    def __init__(self) -> None:
        self.label = "2A.1 River Bank Change Analysis"
        self.category = CAT_PART2A
        self.description = (
            "Measures historical bank movement (NBM, EPR, LRR, WLR, Theil-Sen, SCE, and HAC SE) and "
            "epoch bank-to-bank wetted widths (not hydraulic bankfull width) using automatically sized, "
            "non-crossing transects with true local projection Scale_Correction_k and min_dates screening. "
            "Environments: honors workspace, scratchGDB, overwriteOutput, and outputCoordinateSystem; "
            "ignores extent, mask, and raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_left = arcpy.Parameter(
            displayName="Input Left Bank Feature Class",
            name="in_left_bank",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_left.filter.list = ["Polyline"]

        p_right = arcpy.Parameter(
            displayName="Input Right Bank Feature Class",
            name="in_right_bank",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_right.filter.list = ["Polyline"]

        p_date = arcpy.Parameter(
            displayName="Date Field",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_date.filter.type = "ValueList"
        p_date.filter.list = []
        p_date.value = None

        p_spacing = arcpy.Parameter(
            displayName="Transect Spacing",
            name="transect_spacing",
            datatype="GPLinearUnit",
            parameterType="Required",
            direction="Input",
        )
        p_spacing.value = "100 Meters"

        p_out_baseline = arcpy.Parameter(
            displayName="Output Baseline",
            name="out_baseline",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )
        p_out_baseline.value = "baseline"

        p_out_transects = arcpy.Parameter(
            displayName="Output Transects Feature Class",
            name="out_transects",
            datatype="DEFeatureClass",
            parameterType="Required",
            direction="Output",
        )
        p_out_transects.value = "river_change_statistics"

        p_out_intersects = arcpy.Parameter(
            displayName="Output Intersection Points",
            name="out_intersects",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )
        p_out_intersects.value = "intersects"

        p_show_adv = arcpy.Parameter(
            displayName="Show Advanced Geodesy & Baseline Options",
            name="show_advanced_options",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_show_adv.value = False

        p_offset_mult = arcpy.Parameter(
            displayName="Baseline Offset Multiplier (x Mean Width)",
            name="offset_w_mult",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_offset_mult.value = 1.35
        p_offset_mult.enabled = False

        p_bsmooth_mult = arcpy.Parameter(
            displayName="Baseline Smoothing Multiplier (x Mean Width)",
            name="baseline_smooth_w_mult",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_bsmooth_mult.value = 4.0
        p_bsmooth_mult.enabled = False

        p_len_mult = arcpy.Parameter(
            displayName="Transect Span Envelope Multiplier (x P95 Width)",
            name="length_w_p95_mult",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_len_mult.value = 1.45
        p_len_mult.enabled = False

        p_tsmooth_mult = arcpy.Parameter(
            displayName="Orientation Smoothing Multiplier (x Mean Width)",
            name="transect_smooth_w_mult",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_tsmooth_mult.value = 15.0
        p_tsmooth_mult.enabled = False

        p_uncy = arcpy.Parameter(
            displayName="Default Positional Uncertainty (m)",
            name="default_uncy_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_uncy.value = 10.0
        p_uncy.enabled = False

        p_orient = arcpy.Parameter(
            displayName="Auto-Orient Banks Upstream-to-Downstream",
            name="auto_orient_banks",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_orient.value = True
        p_orient.enabled = False

        p_hit_pol = arcpy.Parameter(
            displayName="Multi-Hit Crossing Rule",
            name="multi_hit_policy",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_hit_pol.filter.type = "ValueList"
        p_hit_pol.filter.list = ["continuity", "outer_envelope"]
        p_hit_pol.value = "continuity"
        p_hit_pol.enabled = False

        return [
            p_left, p_right, p_date, p_spacing, p_out_baseline, p_out_transects, p_out_intersects,
            p_show_adv, p_offset_mult, p_bsmooth_mult, p_len_mult, p_tsmooth_mult,
            p_uncy, p_orient, p_hit_pol,
        ]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        active_bank = parameters[1] if getattr(parameters[1], "value", None) is not None else parameters[0]
        _populate_date_field_choices(active_bank, parameters[2])
        _set_advanced_enabled(
            pm,
            (
                "offset_w_mult",
                "baseline_smooth_w_mult",
                "length_w_p95_mult",
                "transect_smooth_w_mult",
                "default_uncy_m",
                "auto_orient_banks",
                "multi_hit_policy",
            ),
        )

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        for p in parameters:
            p.clearMessage()
        _warn_non_projected_crs(parameters[0], "Input Left Bank Feature Class")
        _warn_non_projected_crs(parameters[1], "Input Right Bank Feature Class")
        spacing_txt = _param_text(parameters[3])
        if spacing_txt.lower() != "auto":
            spacing_val = parse_linear_unit(spacing_txt, default_val=100.0)
            if spacing_val <= 0:
                parameters[3].setErrorMessage("Transect Spacing must be greater than 0 (or 'auto').")
        for pos_name in ("offset_w_mult", "baseline_smooth_w_mult", "length_w_p95_mult", "transect_smooth_w_mult"):
            if pos_name in pm and pm[pos_name].value is not None and float(pm[pos_name].value) <= 0:
                pm[pos_name].setErrorMessage(f"{pm[pos_name].displayName} must be greater than 0.")
        if "default_uncy_m" in pm and pm["default_uncy_m"].value is not None and float(pm["default_uncy_m"].value) < 0:
            pm["default_uncy_m"].setErrorMessage("Default Positional Uncertainty cannot be negative.")

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        pm = _param_map(parameters)
        left_fc = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        right_fc = _resolve_arcgis_dataset_path(_param_text(parameters[1]))
        date_field = _param_text(parameters[2])
        spacing_val = _param_text(parameters[3]) or "100 Meters"
        out_baseline = _resolve_arcgis_output_path(_param_text(parameters[4]))
        out_transects = _resolve_arcgis_output_path(_param_text(parameters[5]))
        if not out_transects:
            out_transects = _resolve_default_output_container(None, "river_change_statistics.gpkg")
        out_intersects = _resolve_arcgis_output_path(_param_text(parameters[6]))
        _check_overwrite_output([out_baseline, out_transects, out_intersects])

        with _tool_log_context(
            "RiverBankChangeAnalysis",
            {
                "left_fc": left_fc,
                "right_fc": right_fc,
                "date_field": date_field,
                "spacing": spacing_val,
                "out_transects": out_transects,
            },
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.change import analyze_bank_change  # type: ignore

                ts_arg: Any = "auto" if spacing_val.strip().lower() == "auto" else parse_linear_unit(spacing_val, 100.0)
                opt_kwargs = _filter_supported_kwargs(
                    analyze_bank_change,
                    {
                        "offset_w_mult": float(pm["offset_w_mult"].value) if pm["offset_w_mult"].value is not None else 1.35,
                        "baseline_smooth_w_mult": float(pm["baseline_smooth_w_mult"].value) if pm["baseline_smooth_w_mult"].value is not None else 4.0,
                        "length_w_p95_mult": float(pm["length_w_p95_mult"].value) if pm["length_w_p95_mult"].value is not None else 1.45,
                        "transect_smooth_w_mult": float(pm["transect_smooth_w_mult"].value) if pm["transect_smooth_w_mult"].value is not None else 15.0,
                        "default_uncy_m": float(pm["default_uncy_m"].value) if pm["default_uncy_m"].value is not None else 10.0,
                        "auto_orient_banks": bool(pm["auto_orient_banks"].value) if pm["auto_orient_banks"].value is not None else True,
                        "multi_hit_policy": _param_text(pm.get("multi_hit_policy")) or "continuity",
                    },
                )
                res = analyze_bank_change(
                    left_bank=left_fc,
                    right_bank=right_fc,
                    date_field=date_field,
                    transect_spacing=ts_arg,
                    out_transects=out_transects,
                    out_baseline=out_baseline,
                    out_intersects=out_intersects,
                    **opt_kwargs,
                )
                res_bl = getattr(res, "baseline_path", out_baseline)
                res_tr = getattr(res, "transects_path", out_transects)
                res_int = getattr(res, "intersects_path", out_intersects)
                _reproject_outputs_if_env_crs([res_bl, res_tr, res_int], "RiverBankChangeAnalysis")
                _notify_output_parameter(4, res_bl)
                _notify_output_parameter(5, res_tr)
                _notify_output_parameter(6, res_int)
                return res

            return run_river_analysis(
                left_fc=left_fc,
                right_fc=right_fc,
                date_field=date_field,
                spacing=spacing_val,
                output_baseline_fc=out_baseline,
                output_fc=out_transects,
                output_intersections_fc=out_intersects,
            )


# =============================================================================
# TOOL 2: Custom Period Change Calculator
# =============================================================================

def _parse_period_combinations_helper(param_val: Any, param_text: Optional[str] = None) -> List[Tuple[datetime.date, datetime.date]]:
    pairs = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s_obj = _to_date_only_helper(row[0])
                e_obj = _to_date_only_helper(row[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    elif hasattr(param_val, "rowCount"):
        for i in range(param_val.rowCount):
            row_items = param_val.getRow(i)
            if isinstance(row_items, (list, tuple)) and len(row_items) >= 2:
                s_obj = _to_date_only_helper(row_items[0])
                e_obj = _to_date_only_helper(row_items[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
            elif isinstance(row_items, str):
                parts = row_items.split()
                if len(parts) >= 2:
                    s_obj = _to_date_only_helper(parts[0])
                    e_obj = _to_date_only_helper(parts[1])
                    if s_obj and e_obj:
                        pairs.append((s_obj, e_obj))
    elif param_text:
        raw_rows = str(param_text).split(";")
        for r in raw_rows:
            r = r.strip()
            if not r:
                continue
            try:
                tokens = shlex.split(r)
            except Exception:
                tokens = r.split()
            if len(tokens) >= 2:
                s_obj = _to_date_only_helper(tokens[0])
                e_obj = _to_date_only_helper(tokens[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    return pairs


def _to_date_only_helper(val: Any) -> Optional[datetime.date]:
    if val is None:
        return None
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.date() if isinstance(val, datetime.datetime) else val
    if isinstance(val, (int, float)):
        try:
            fval = float(val)
            if abs(fval - round(fval)) < 1e-6 and 1800 <= round(fval) <= 2200:
                return datetime.date(int(round(fval)), 1, 1)
        except Exception:
            pass
    raw = str(val).strip().strip("'\"")
    if not raw:
        return None
    date_string = raw.split("T")[0].split(" ")[0].rstrip("Zz").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y"):
        try:
            return datetime.datetime.strptime(date_string, fmt).date()
        except ValueError:
            pass
    try:
        if len(date_string) == 4 and date_string.isdigit():
            return datetime.date(int(date_string), 1, 1)
        fval = float(date_string)
        if abs(fval - round(fval)) < 1e-6 and 1800 <= round(fval) <= 2200:
            return datetime.date(int(round(fval)), 1, 1)
    except Exception:
        pass
    return None


def _format_date_helper(d: Optional[datetime.date]) -> str:
    if d is None:
        return ""
    if d.month == 1 and d.day == 1:
        return str(d.year)
    return d.strftime("%Y-%m-%d")


def _bank_code_helper(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip().upper()
    if s in ("L", "LEFT", "LEFT BANK"):
        return "L"
    if s in ("R", "RIGHT", "RIGHT BANK"):
        return "R"
    return None


def _get_bank_field_helper(fc: str) -> str:
    candidates = ["Bank_Side", "Bank Side", "Bank", "Side", "BANK", "BANK_SIDE"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields:
            return c
    for f in fc_fields:
        if "bank" in f.lower() or "side" in f.lower():
            return f
    return "Bank_Side"


def _get_tid_field_helper(fc: str) -> str:
    candidates = ["TransectID", "Transect_ID", "TransectId", "TRANSECTID"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields:
            return c
    for f in fc_fields:
        if "transect" in f.lower():
            return f
    return "TransectID"


class CustomPeriodChangeCalculator(object):
    def __init__(self) -> None:
        self.label = "2A.2 Custom Period Change Calculator"
        self.category = CAT_PART2A
        self.description = (
            "Calculates Net Bankline Movement (NBM), End Point Rate (EPR), EPR uncertainty, and "
            "Level-of-Detection (LoD, scaled by lod_multiplier) for custom or preset historical time "
            "intervals without regenerating transects. Note on All-Pairwise format limits: Shapefiles "
            "support up to 250 fields and GeoPackages up to 1,950 fields (pre-validated before mutation). "
            "Environments: honors workspace and scratchGDB; updates the input transects layer in place "
            "and ignores extent, mask, and raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_transects = arcpy.Parameter(
            displayName="Input Transects with Statistics",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_transects.filter.list = ["Polyline"]

        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_intersects.filter.list = ["Point", "Multipoint"]

        p_baseline = arcpy.Parameter(
            displayName="Input Baseline Feature Class",
            name="in_baseline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_baseline.filter.list = ["Polyline"]

        p_date = arcpy.Parameter(
            displayName="Date Field",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_date.filter.type = "ValueList"
        p_date.filter.list = []
        p_date.value = None

        p_mode = arcpy.Parameter(
            displayName="Period Combination Mode",
            name="period_mode",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_mode.filter.type = "ValueList"
        p_mode.filter.list = [
            "Custom Selection (Specify in Table Below)",
            "All Consecutive Periods (Step-by-Step)",
            "All Historical Periods to Most Recent",
            "All Possible Pairwise Combinations",
        ]
        p_mode.value = "Custom Selection (Specify in Table Below)"

        p_periods = arcpy.Parameter(
            displayName="Period Combinations (Start Date -> End Date)",
            name="period_combinations",
            datatype="GPValueTable",
            parameterType="Required",
            direction="Input",
        )
        p_periods.columns = [
            ["GPString", "Start Date / Year"],
            ["GPString", "End Date / Year"],
        ]
        p_periods.filters[0].type = "ValueList"
        p_periods.filters[1].type = "ValueList"
        p_periods.enabled = True

        p_show_adv = arcpy.Parameter(
            displayName="Show Advanced Disambiguation Options",
            name="show_advanced_options",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_show_adv.value = False

        p_hit_pol = arcpy.Parameter(
            displayName="Multi-Hit Crossing Rule",
            name="multi_hit_policy",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_hit_pol.filter.type = "ValueList"
        p_hit_pol.filter.list = ["continuity", "outer_envelope"]
        p_hit_pol.value = "continuity"
        p_hit_pol.enabled = False

        p_uncy = arcpy.Parameter(
            displayName="Default Positional Uncertainty (m)",
            name="default_uncy_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_uncy.value = 10.0
        p_uncy.enabled = False

        return [p_transects, p_intersects, p_baseline, p_date, p_mode, p_periods, p_show_adv, p_hit_pol, p_uncy]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        p_intersects = parameters[1]
        p_date = parameters[3]
        p_mode = parameters[4]
        p_periods = parameters[5]
        _set_advanced_enabled(pm, ("multi_hit_policy", "default_uncy_m"))

        mode_str = _param_text(p_mode) or "Custom Selection (Specify in Table Below)"
        p_periods.enabled = "custom" in mode_str.lower()

        if not p_periods.columns or len(p_periods.columns) < 2:
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"],
            ]
        if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
            p_periods.filters[0].type = "ValueList"
            p_periods.filters[1].type = "ValueList"

        if p_intersects.value:
            try:
                _populate_date_field_choices(p_intersects, p_date)
                d_field = str(p_date.value) if p_date.value else None
                fields = [f.name for f in arcpy.ListFields(p_intersects.value)]
                if d_field and d_field in fields:
                    unique_dates = set()
                    with arcpy.da.SearchCursor(p_intersects.value, [d_field]) as cur:
                        for (val,) in cur:
                            d_obj = _to_date_only_helper(val)
                            if d_obj:
                                unique_dates.add(d_obj)

                    if unique_dates:
                        date_strs = [_format_date_helper(d) for d in sorted(list(unique_dates))]
                        p_periods.filters[0].list = date_strs
                        p_periods.filters[1].list = date_strs

                        mode = str(p_mode.value) if p_mode.value else "Custom Selection (Specify in Table Below)"
                        if p_mode.altered or not p_periods.values or len(p_periods.values) == 0:
                            if mode == "All Consecutive Periods (Step-by-Step)" and len(date_strs) >= 2:
                                p_periods.values = [[date_strs[i], date_strs[i + 1]] for i in range(len(date_strs) - 1)]
                            elif mode == "All Historical Periods to Most Recent" and len(date_strs) >= 2:
                                p_periods.values = [[date_strs[i], date_strs[-1]] for i in range(len(date_strs) - 1)]
                            elif mode == "All Possible Pairwise Combinations" and len(date_strs) >= 2:
                                p_periods.values = [
                                    [date_strs[i], date_strs[j]]
                                    for i in range(len(date_strs))
                                    for j in range(i + 1, len(date_strs))
                                ]
                            elif mode == "Custom Selection (Specify in Table Below)":
                                if (not p_periods.values or len(p_periods.values) == 0) and len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[0], date_strs[-1]]]
            except Exception:
                pass
        else:
            p_date.filter.list = []
            p_date.value = None
            if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
                p_periods.filters[0].list = []
                p_periods.filters[1].list = []
            p_periods.values = []

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        parameters[0].clearMessage()
        _warn_non_projected_crs(parameters[0], "Input Transects with Statistics")
        if "default_uncy_m" in pm:
            pm["default_uncy_m"].clearMessage()
            if pm["default_uncy_m"].value is not None and float(pm["default_uncy_m"].value) < 0:
                pm["default_uncy_m"].setErrorMessage("Default Positional Uncertainty cannot be negative.")

        mode_str = _param_text(parameters[4]) or "Custom Selection (Specify in Table Below)"
        p_periods = parameters[5]
        raw_val = p_periods.value if p_periods.value is not None else p_periods.values
        pairs = _parse_period_combinations_helper(raw_val, p_periods.valueAsText)
        if not pairs:
            if "custom" in mode_str.lower():
                p_periods.setErrorMessage("At least one period combination (Start Date and End Date) must be specified.")
            else:
                p_periods.clearMessage()
            return

        for idx, (s_date, e_date) in enumerate(pairs):
            if s_date == e_date:
                p_periods.setErrorMessage(
                    f"Row {idx + 1}: Start Date and End Date cannot be identical ({_format_date_helper(s_date)})."
                )
                return
            if s_date > e_date:
                p_periods.setErrorMessage(
                    f"Row {idx + 1}: End Date ({_format_date_helper(e_date)}) must be later than Start Date ({_format_date_helper(s_date)})."
                )
                return
        p_periods.clearMessage()

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        pm = _param_map(parameters)
        p_transects = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        p_points = _resolve_arcgis_dataset_path(_param_text(parameters[1]))
        p_baseline = _resolve_arcgis_dataset_path(_param_text(parameters[2]))
        date_field = _param_text(parameters[3]) or "Date"
        period_mode = _param_text(parameters[4]) or "Custom Selection (Specify in Table Below)"
        raw_val = parameters[5].value if parameters[5].value is not None else parameters[5].values
        period_combos = _parse_period_combinations_helper(raw_val, parameters[5].valueAsText)

        unique_pairs = []
        seen = set()
        for s_d, e_d in period_combos:
            if s_d < e_d and (s_d, e_d) not in seen:
                seen.add((s_d, e_d))
                unique_pairs.append((s_d, e_d))

        if not unique_pairs and "custom" in period_mode.lower():
            raise ValueError("No valid period combinations with Start Date < End Date were found.")

        with _tool_log_context(
            "CustomPeriodChangeCalculator",
            {
                "transects": p_transects,
                "intersects": p_points,
                "baseline": p_baseline,
                "period_mode": period_mode,
                "n_periods": len(unique_pairs),
            },
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.change import calculate_custom_period_change  # type: ignore

                formatted_pairs = (
                    [(_format_date_helper(s_d), _format_date_helper(e_d)) for s_d, e_d in unique_pairs]
                    if unique_pairs
                    else None
                )
                opt_kwargs = _filter_supported_kwargs(
                    calculate_custom_period_change,
                    {
                        "multi_hit_policy": _param_text(pm.get("multi_hit_policy")) or "continuity",
                        "default_uncy_m": float(pm["default_uncy_m"].value) if "default_uncy_m" in pm and pm["default_uncy_m"].value is not None else 10.0,
                    },
                )
                return calculate_custom_period_change(
                    transects=p_transects,
                    intersects=p_points,
                    baseline=p_baseline,
                    date_field=date_field,
                    period_mode=period_mode,
                    period_combinations=formatted_pairs,
                    out_transects=p_transects,
                    **opt_kwargs,
                )

            if not unique_pairs:
                raise ValueError("No period combinations were found for legacy ArcPy fallback.")

            from CustomPeriodChangeCalculator import run_custom_period_calculation

            fb_kwargs = _filter_supported_kwargs(
                run_custom_period_calculation,
                {
                    "period_mode": period_mode,
                    "multi_hit_policy": _param_text(pm.get("multi_hit_policy")) or "continuity",
                    "default_uncy_m": float(pm["default_uncy_m"].value) if "default_uncy_m" in pm and pm["default_uncy_m"].value is not None else 10.0,
                },
            )
            return run_custom_period_calculation(
                transects_fc=p_transects,
                intersects_fc=p_points,
                baseline_fc=p_baseline,
                date_field=date_field,
                period_combinations=unique_pairs,
                **fb_kwargs,
            )


# =============================================================================
# TOOL 3: Bankline Morphometrics & Kinematics Calculator
# =============================================================================

class BanklineMorphometricsCalculator(object):
    def __init__(self) -> None:
        self.label = "2A.3 Bankline Morphometrics & Kinematics"
        self.category = CAT_PART2A
        self.description = (
            "Calculates channel shape and movement metrics on each transect using true local "
            "Scale_Correction_k, including centerline curvature, bend tightness ratio (Rc/W), "
            "migration speed, acceleration magnitude (Accel_Speed_m_yr2), upstream lags, local "
            "sinuosity, Normal_Wetted_Width_m, Cross_Bank_Flag, Reach_Planform_Hint, and meander "
            "neck-cutoff distance. Environments: honors workspace, scratchGDB, overwriteOutput, and "
            "outputCoordinateSystem (when writing a new output layer); ignores extent, mask, and "
            "raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_transects = arcpy.Parameter(
            displayName="Input Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_transects.filter.list = ["Polyline"]

        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points Feature Class",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_intersects.filter.list = ["Point", "Multipoint"]

        p_baseline = arcpy.Parameter(
            displayName="Input Baseline Feature Class",
            name="in_baseline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_baseline.filter.list = ["Polyline"]

        p_date_field = arcpy.Parameter(
            displayName="Date Field in Intersects",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_date_field.filter.type = "ValueList"
        p_date_field.filter.list = []
        p_date_field.value = "Date"

        p_out_transects = arcpy.Parameter(
            displayName="Output Enriched Transects Feature Class (Optional)",
            name="out_transects",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )

        p_show_adv = arcpy.Parameter(
            displayName="Show Advanced Width-Normalized Window Options",
            name="show_advanced_options",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_show_adv.value = False

        p_curv_w = arcpy.Parameter(
            displayName="Curvature Smoothing Window (x W)",
            name="curvature_smooth_window_w",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_curv_w.value = 1.0
        p_curv_w.enabled = False

        p_sin_w = arcpy.Parameter(
            displayName="Local Sinuosity Window (x W)",
            name="sinuosity_window_w",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_sin_w.value = 10.0
        p_sin_w.enabled = False

        p_svar_w = arcpy.Parameter(
            displayName="Spatial Variability Window (x W)",
            name="spatial_var_window_w",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_svar_w.value = 5.0
        p_svar_w.enabled = False

        p_neck_w = arcpy.Parameter(
            displayName="Neck Cutoff Minimum Arc Separation (x W)",
            name="neck_min_arc_w",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_neck_w.value = 4.0
        p_neck_w.enabled = False

        p_hit_pol = arcpy.Parameter(
            displayName="Multi-Hit Crossing Rule",
            name="multi_hit_policy",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_hit_pol.filter.type = "ValueList"
        p_hit_pol.filter.list = ["continuity", "outer_envelope"]
        p_hit_pol.value = "continuity"
        p_hit_pol.enabled = False

        p_uncy = arcpy.Parameter(
            displayName="Default Positional Uncertainty (m)",
            name="default_uncy_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_uncy.value = 10.0
        p_uncy.enabled = False

        return [
            p_transects, p_intersects, p_baseline, p_date_field, p_out_transects,
            p_show_adv, p_curv_w, p_sin_w, p_svar_w, p_neck_w, p_hit_pol, p_uncy,
        ]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        _populate_date_field_choices(parameters[1], parameters[3])
        _set_advanced_enabled(
            pm,
            (
                "curvature_smooth_window_w",
                "sinuosity_window_w",
                "spatial_var_window_w",
                "neck_min_arc_w",
                "multi_hit_policy",
                "default_uncy_m",
            ),
        )

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        parameters[0].clearMessage()
        _warn_non_projected_crs(parameters[0], "Input Transects Feature Class")
        for pos_name in ("curvature_smooth_window_w", "sinuosity_window_w", "spatial_var_window_w", "neck_min_arc_w"):
            if pos_name in pm:
                pm[pos_name].clearMessage()
                if pm[pos_name].value is not None and float(pm[pos_name].value) <= 0:
                    pm[pos_name].setErrorMessage(f"{pm[pos_name].displayName} must be greater than 0.")
        if "default_uncy_m" in pm:
            pm["default_uncy_m"].clearMessage()
            if pm["default_uncy_m"].value is not None and float(pm["default_uncy_m"].value) < 0:
                pm["default_uncy_m"].setErrorMessage("Default Positional Uncertainty cannot be negative.")

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        pm = _param_map(parameters)
        in_transects = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        in_intersects = _resolve_arcgis_dataset_path(_param_text(parameters[1]))
        in_baseline = _resolve_arcgis_dataset_path(_param_text(parameters[2]))
        date_field = _param_text(parameters[3]) or "Date"
        out_transects = _resolve_arcgis_output_path(_param_text(parameters[4]))
        if out_transects and out_transects != in_transects:
            _check_overwrite_output([out_transects])

        with _tool_log_context(
            "BanklineMorphometricsCalculator",
            {
                "in_transects": in_transects,
                "in_intersects": in_intersects,
                "in_baseline": in_baseline,
                "out_transects": out_transects or in_transects,
            },
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.morphometrics import compute_morphometrics  # type: ignore

                opt_kwargs = _filter_supported_kwargs(
                    compute_morphometrics,
                    {
                        "curvature_smooth_window_w": float(pm["curvature_smooth_window_w"].value) if pm["curvature_smooth_window_w"].value is not None else 1.0,
                        "sinuosity_window_w": float(pm["sinuosity_window_w"].value) if pm["sinuosity_window_w"].value is not None else 10.0,
                        "spatial_var_window_w": float(pm["spatial_var_window_w"].value) if pm["spatial_var_window_w"].value is not None else 5.0,
                        "neck_min_arc_w": float(pm["neck_min_arc_w"].value) if pm["neck_min_arc_w"].value is not None else 4.0,
                        "multi_hit_policy": _param_text(pm.get("multi_hit_policy")) or "continuity",
                        "default_uncy_m": float(pm["default_uncy_m"].value) if pm["default_uncy_m"].value is not None else 10.0,
                    },
                )
                res = compute_morphometrics(
                    transects=in_transects,
                    intersects=in_intersects,
                    baseline=in_baseline,
                    date_field=date_field,
                    out_transects=out_transects or in_transects,
                    **opt_kwargs,
                )
                out_res_path = (
                    (res.get("output_path") or res.get("out_transects"))
                    if isinstance(res, dict)
                    else (out_transects or in_transects)
                )
                if out_transects and out_transects != in_transects:
                    _reproject_outputs_if_env_crs([out_res_path], "BanklineMorphometricsCalculator")
                _notify_output_parameter(4, out_res_path)
                return res

            from BanklineMorphometrics import calculate_bankline_morphometrics

            fb_kwargs = _filter_supported_kwargs(
                calculate_bankline_morphometrics,
                {
                    "curvature_smooth_window_w": float(pm["curvature_smooth_window_w"].value) if pm["curvature_smooth_window_w"].value is not None else 1.0,
                    "sinuosity_window_w": float(pm["sinuosity_window_w"].value) if pm["sinuosity_window_w"].value is not None else 10.0,
                    "spatial_var_window_w": float(pm["spatial_var_window_w"].value) if pm["spatial_var_window_w"].value is not None else 5.0,
                    "neck_min_arc_w": float(pm["neck_min_arc_w"].value) if pm["neck_min_arc_w"].value is not None else 4.0,
                    "multi_hit_policy": _param_text(pm.get("multi_hit_policy")) or "continuity",
                    "default_uncy_m": float(pm["default_uncy_m"].value) if pm["default_uncy_m"].value is not None else 10.0,
                },
            )
            return calculate_bankline_morphometrics(
                transects_fc=in_transects,
                intersects_fc=in_intersects,
                baseline_fc=in_baseline,
                out_transects_fc=out_transects,
                date_field=date_field,
                **fb_kwargs,
            )


# =============================================================================
# TOOL 4: Fluvial Regime & Channel Dynamics Classifier
# =============================================================================

class ChannelDynamicsCalculator(object):
    def __init__(self) -> None:
        self.label = "2A.4 Fluvial Regime & Channel Dynamics"
        self.category = CAT_PART2A
        self.description = (
            "Classifies each transect and period into fluvial process regimes and 5 bank stability "
            "hazard levels using Physical LoD propagation and Reach_Planform_Hint gating, with honest "
            "labels (e.g. elevated cut-off potential, overbank channeling indicator, high-curvature "
            "active bend, and planform quasi-equilibrium). Note on All-Pairwise format limits: "
            "Shapefiles support up to 250 fields and GeoPackages up to 1,950 fields (pre-validated "
            "before mutation). Environments: honors workspace and scratchGDB; updates the input "
            "transects layer in place and ignores extent, mask, and raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_transects = arcpy.Parameter(
            displayName="Input Transects with NBM Statistics",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_transects.filter.list = ["Polyline"]

        p_mode = arcpy.Parameter(
            displayName="Period Combination Mode",
            name="period_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_mode.filter.type = "ValueList"
        p_mode.filter.list = [
            "All Available NBM Periods (from layer)",
            "All Consecutive Periods (Step-by-Step)",
            "All Historical Periods to Most Recent",
            "All Possible Pairwise Combinations",
            "Custom Selection (Specify in Table Below)",
        ]
        p_mode.value = "All Available NBM Periods (from layer)"

        p_periods = arcpy.Parameter(
            displayName="Period Combinations (Start Date -> End Date)",
            name="period_combinations",
            datatype="GPValueTable",
            parameterType="Optional",
            direction="Input",
        )
        p_periods.columns = [
            ["GPString", "Start Date / Year"],
            ["GPString", "End Date / Year"],
        ]
        p_periods.filters[0].type = "ValueList"
        p_periods.filters[1].type = "ValueList"
        p_periods.enabled = False

        p_show_adv = arcpy.Parameter(
            displayName="Show Advanced Physical LoD & Regime Threshold Options",
            name="show_advanced_options",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_show_adv.value = False

        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points (Optional, for Physical LoD Uncertainty)",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_intersects.filter.list = ["Point", "Multipoint"]
        p_intersects.enabled = False

        p_date_field = arcpy.Parameter(
            displayName="Date Field in Intersects (Optional)",
            name="date_field",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_date_field.filter.type = "ValueList"
        p_date_field.filter.list = []
        p_date_field.value = "Date"
        p_date_field.enabled = False

        p_dyn_cfg = arcpy.Parameter(
            displayName="Custom Dynamics Config JSON (Optional)",
            name="dynamics_config",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_dyn_cfg.enabled = False

        return [p_transects, p_mode, p_periods, p_show_adv, p_intersects, p_date_field, p_dyn_cfg]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        p_transects = pm["in_transects"]
        p_mode = pm["period_mode"]
        p_periods = pm["period_combinations"]
        mode_str = _param_text(p_mode) or "All Available NBM Periods (from layer)"
        p_periods.enabled = "custom" in mode_str.lower()
        _set_advanced_enabled(pm, ("in_intersects", "date_field", "dynamics_config"))
        if "in_intersects" in pm and pm["in_intersects"].value and "date_field" in pm:
            _populate_date_field_choices(pm["in_intersects"], pm["date_field"])
        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                l_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_L_M")]
                r_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_R_M")]
                common_labels = [c for c in l_fields if c in r_fields]
                if common_labels:
                    unique_dates = set()
                    for lbl in common_labels:
                        parts = lbl.split("_")
                        if len(parts) == 2:
                            unique_dates.update(parts)
                        else:
                            unique_dates.add(lbl)
                    sorted_dates = sorted(list(unique_dates))
                    p_periods.filters[0].list = sorted_dates
                    p_periods.filters[1].list = sorted_dates
            except Exception:
                pass

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        p_transects = pm["in_transects"]
        p_periods = pm["period_combinations"]
        p_transects.clearMessage()
        p_periods.clearMessage()
        _warn_non_projected_crs(p_transects, "Input Transects with NBM Statistics")
        if "dynamics_config" in pm:
            pm["dynamics_config"].clearMessage()
            cfg_txt = _param_text(pm["dynamics_config"])
            if cfg_txt:
                try:
                    parsed_cfg = json.loads(cfg_txt)
                    if not isinstance(parsed_cfg, dict):
                        pm["dynamics_config"].setErrorMessage("Custom Dynamics Config JSON must be a JSON object ({...}).")
                except Exception as exc:
                    pm["dynamics_config"].setErrorMessage(f"Invalid Dynamics Config JSON: {exc}")

        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                l_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_L_M")]
                r_fields = [f[4:-4] for f in fields if f.upper().startswith("NBM_") and f.upper().endswith("_R_M")]
                if not [c for c in l_fields if c in r_fields]:
                    p_transects.setWarningMessage(
                        "Input transects layer lacks matching NBM_<period>_L_m and NBM_<period>_R_m fields. "
                        "Run Tool 2.1 or Tool 2.2 first."
                    )
            except Exception:
                pass

        raw_periods = p_periods.value if p_periods.value is not None else p_periods.values
        if raw_periods and isinstance(raw_periods, (list, tuple)):
            for i, r in enumerate(raw_periods):
                if isinstance(r, (list, tuple)) and len(r) >= 2:
                    s_txt, e_txt = str(r[0]).strip(), str(r[1]).strip()
                    if s_txt == e_txt:
                        p_periods.setErrorMessage(f"Row {i + 1}: Start Date and End Date cannot be identical ({r[0]}).")
                        break
                    s_dt = _to_date_only_helper(r[0])
                    e_dt = _to_date_only_helper(r[1])
                    if s_dt and e_dt and s_dt > e_dt:
                        p_periods.setErrorMessage(
                            f"Row {i + 1}: End Date ({e_txt}) must be later than Start Date ({s_txt})."
                        )
                        break

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        pm = _param_map(parameters)
        input_fc = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        period_mode = _param_text(parameters[1]) or "All Available NBM Periods (from layer)"
        period_combinations = parameters[2].value if parameters[2].value is not None else parameters[2].values
        period_combinations_text = parameters[2].valueAsText
        comb = period_combinations if period_combinations is not None else period_combinations_text

        with _tool_log_context(
            "ChannelDynamicsCalculator",
            {"input_fc": input_fc, "period_mode": period_mode},
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.dynamics import classify_channel_dynamics  # type: ignore

                parsed_comb = None
                if comb:
                    pairs = _parse_period_combinations_helper(period_combinations, period_combinations_text)
                    if pairs:
                        parsed_comb = [(_format_date_helper(s), _format_date_helper(e)) for s, e in pairs]
                intersects_path = _resolve_arcgis_dataset_path(_param_text(pm.get("in_intersects"))) if "in_intersects" in pm else None
                date_field = _param_text(pm.get("date_field")) or "Date"
                dyn_cfg_txt = _param_text(pm.get("dynamics_config"))
                dyn_cfg = json.loads(dyn_cfg_txt) if dyn_cfg_txt else None
                opt_kwargs = _filter_supported_kwargs(
                    classify_channel_dynamics,
                    {
                        "intersects": intersects_path or None,
                        "date_field": date_field,
                        "dynamics_config": dyn_cfg,
                    },
                )
                return classify_channel_dynamics(
                    transects=input_fc,
                    period_mode=period_mode,
                    period_combinations=parsed_comb,
                    out_transects=input_fc,
                    **opt_kwargs,
                )

            from ChannelDynamicsCalculator import calculate_channel_dynamics

            dyn_cfg_txt = _param_text(pm.get("dynamics_config"))
            dyn_cfg = json.loads(dyn_cfg_txt) if dyn_cfg_txt else None
            fb_kwargs = _filter_supported_kwargs(
                calculate_channel_dynamics,
                {"dynamics_config": dyn_cfg},
            )
            return calculate_channel_dynamics(
                input_fc=input_fc,
                param_mode=period_mode,
                param_combinations=comb,
                **fb_kwargs,
            )


# =============================================================================
# TOOL 2.5: Planform Budget & Braiding Analyzer
# =============================================================================

class PlanformBudgetAnalyzer(object):
    def __init__(self) -> None:
        self.label = "2B.1 Planform Budget & Braiding Analyzer"
        self.category = CAT_PART2B
        self.description = (
            "Computes polygon-first planform budgets directly from multi-epoch wetted river "
            "channel polygons using true local areal and linear projection scale correction, "
            "including envelope, wetted, and island areas, island-excluded effective width, "
            "braiding intensity, erosion/accretion/reworked area budgets, lateral mobility, "
            "turnover rate, and optional LoD sliver filtering. Environments: honors workspace, "
            "scratchGDB, overwriteOutput, and outputCoordinateSystem; ignores extent, mask, and "
            "raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_polygons = arcpy.Parameter(
            displayName="Input Multi-Epoch River Polygons",
            name="in_polygons",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_polygons.filter.list = ["Polygon"]

        p_date = arcpy.Parameter(
            displayName="Date Field",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_date.filter.type = "ValueList"
        p_date.filter.list = []
        p_date.value = "Date"

        p_mode = arcpy.Parameter(
            displayName="Period Pairing Mode",
            name="period_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        p_mode.filter.type = "ValueList"
        p_mode.filter.list = ["Consecutive", "To Recent", "All Pairwise", "Custom"]
        p_mode.value = "Consecutive"

        p_periods = arcpy.Parameter(
            displayName="Custom Period Combinations (Start Date -> End Date)",
            name="period_combinations",
            datatype="GPValueTable",
            parameterType="Optional",
            direction="Input",
        )
        p_periods.columns = [
            ["GPString", "Start Date / Year"],
            ["GPString", "End Date / Year"],
        ]
        p_periods.filters[0].type = "ValueList"
        p_periods.filters[1].type = "ValueList"
        p_periods.enabled = False

        p_centerlines = arcpy.Parameter(
            displayName="Input Multi-Epoch Centerlines (Optional)",
            name="in_centerlines",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
        )
        p_centerlines.filter.list = ["Polyline"]

        p_reaches = arcpy.Parameter(
            displayName="Input Reach Segments Polygons (Optional)",
            name="in_reach_segments",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
        )
        p_reaches.filter.list = ["Polygon"]

        p_lod = arcpy.Parameter(
            displayName="Level of Detection Sliver Filter (m)",
            name="lod_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        p_lod.value = 15.0

        p_out_table = arcpy.Parameter(
            displayName="Output Planform Budget Table (Optional)",
            name="out_budget_table",
            datatype="DETable",
            parameterType="Optional",
            direction="Output",
        )

        p_out_change = arcpy.Parameter(
            displayName="Output Planform Change Polygons (Optional)",
            name="out_change_polygons",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )

        p_out_csv = arcpy.Parameter(
            displayName="Output Planform Budget CSV (Optional)",
            name="out_csv_path",
            datatype="DEFile",
            parameterType="Optional",
            direction="Output",
        )

        return [
            p_polygons, p_date, p_mode, p_periods,
            p_centerlines, p_reaches, p_lod,
            p_out_table, p_out_change, p_out_csv,
        ]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        _populate_date_field_choices(pm["in_polygons"], pm["date_field"])
        mode_str = _param_text(pm["period_mode"]) or "Consecutive"
        pm["period_combinations"].enabled = "custom" in mode_str.lower()

        if pm["in_polygons"].value:
            try:
                d_field = _param_text(pm["date_field"]) or "Date"
                fields = [f.name for f in arcpy.ListFields(pm["in_polygons"].value)]
                if d_field in fields:
                    unique_dates = set()
                    with arcpy.da.SearchCursor(pm["in_polygons"].value, [d_field]) as cur:
                        for (val,) in cur:
                            d_obj = _to_date_only_helper(val)
                            if d_obj:
                                unique_dates.add(d_obj)
                    if unique_dates:
                        date_strs = [_format_date_helper(d) for d in sorted(unique_dates)]
                        pm["period_combinations"].filters[0].list = date_strs
                        pm["period_combinations"].filters[1].list = date_strs
            except Exception:
                pass

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        pm["in_polygons"].clearMessage()
        pm["lod_m"].clearMessage()
        pm["period_combinations"].clearMessage()
        _warn_non_projected_crs(pm["in_polygons"], "Input Multi-Epoch River Polygons")
        if pm["lod_m"].value is not None and float(pm["lod_m"].value) < 0:
            pm["lod_m"].setErrorMessage("Level of Detection Sliver Filter (m) cannot be negative.")
        mode_str = _param_text(pm["period_mode"]) or "Consecutive"
        raw_val = pm["period_combinations"].value if pm["period_combinations"].value is not None else pm["period_combinations"].values
        pairs = _parse_period_combinations_helper(raw_val, pm["period_combinations"].valueAsText)
        if "custom" in mode_str.lower() and not pairs:
            pm["period_combinations"].setErrorMessage("Specify at least one Start Date -> End Date row in Custom mode.")
            return
        for idx, (s_date, e_date) in enumerate(pairs):
            if s_date == e_date:
                pm["period_combinations"].setErrorMessage(
                    f"Row {idx + 1}: Start Date and End Date cannot be identical ({_format_date_helper(s_date)})."
                )
                return
            if s_date > e_date:
                pm["period_combinations"].setErrorMessage(
                    f"Row {idx + 1}: End Date ({_format_date_helper(e_date)}) must be later than Start Date ({_format_date_helper(s_date)})."
                )
                return

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        pm = _param_map(parameters)
        in_polygons = _resolve_arcgis_dataset_path(_param_text(pm["in_polygons"]))
        date_field = _param_text(pm["date_field"]) or "Date"
        period_mode = _param_text(pm["period_mode"]) or "Consecutive"
        raw_val = pm["period_combinations"].value if pm["period_combinations"].value is not None else pm["period_combinations"].values
        pairs = _parse_period_combinations_helper(raw_val, pm["period_combinations"].valueAsText)
        formatted_pairs = (
            [(_format_date_helper(s), _format_date_helper(e)) for s, e in pairs if s < e]
            if pairs
            else None
        )
        in_centerlines = _resolve_arcgis_dataset_path(_param_text(pm.get("in_centerlines"))) or None
        in_reaches = _resolve_arcgis_dataset_path(_param_text(pm.get("in_reach_segments"))) or None
        lod_m = float(pm["lod_m"].value) if pm["lod_m"].value is not None else 15.0
        out_table = _resolve_arcgis_output_path(_param_text(pm.get("out_budget_table"))) or None
        out_change = _resolve_arcgis_output_path(_param_text(pm.get("out_change_polygons"))) or None
        out_csv = _param_text(pm.get("out_csv_path")) or None
        _check_overwrite_output([out_table, out_change])

        with _tool_log_context(
            "PlanformBudgetAnalyzer",
            {
                "in_polygons": in_polygons,
                "date_field": date_field,
                "period_mode": period_mode,
                "lod_m": lod_m,
            },
        ):
            ra = _try_import_river_analysis()
            if ra is None:
                raise RuntimeError(
                    "PlanformBudgetAnalyzer requires the open-source `river_analysis` package. "
                    "Install it with `pip install -e .` or run scripts/setup_environment.py."
                )
            from river_analysis.planform import analyze_planform_budget  # type: ignore

            res = analyze_planform_budget(
                river_polygons=in_polygons,
                date_field=date_field,
                period_mode=period_mode,
                period_combinations=formatted_pairs,
                reach_segments=in_reaches,
                centerlines=in_centerlines,
                out_budget_table=out_table,
                out_change_polygons=out_change,
                out_csv_path=out_csv,
                lod_m=lod_m,
            )
            res_tbl = getattr(res, "budget_table_path", out_table)
            res_chg = getattr(res, "change_polygons_path", out_change)
            res_csv = getattr(res, "csv_path", out_csv)
            if res_chg:
                _reproject_outputs_if_env_crs([res_chg], "PlanformBudgetAnalyzer")
            _notify_output_parameter(7, res_tbl)
            _notify_output_parameter(8, res_chg)
            _notify_output_parameter(9, res_csv)
            return res


# =============================================================================
# TOOL 5: River Channel Migration Forecaster
# =============================================================================

class RiverMigrationForecaster(object):
    def __init__(self) -> None:
        self.label = "3.1 River Channel Migration Forecaster"
        self.category = CAT_PART3
        self.description = (
            "Benchmarks baseline, ML, and Kalman models using blocked spatio-temporal and multi-step "
            "rolling-origin CV, and forecasts future banklines, centerlines, channel polygons, and "
            "indicative 68%/95% Prediction Interval (PI) migration corridors (screen-level; requires "
            "hydraulic/geotechnical and embankment review). Environments: honors workspace, scratchGDB, "
            "overwriteOutput, and outputCoordinateSystem; ignores extent, mask, and raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_transects = arcpy.Parameter(
            displayName="Input Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_transects.filter.list = ["Polyline"]

        p_intersects = arcpy.Parameter(
            displayName="Input Intersection Points Feature Class",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_intersects.filter.list = ["Point", "Multipoint"]

        p_baseline = arcpy.Parameter(
            displayName="Input Baseline Feature Class",
            name="in_baseline",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_baseline.filter.list = ["Polyline"]

        p_date_field = arcpy.Parameter(
            displayName="Date Field in Intersects",
            name="date_field",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_date_field.filter.type = "ValueList"
        p_date_field.filter.list = []
        p_date_field.value = "Date"

        p_horizons = arcpy.Parameter(
            displayName="Forecast Horizon Years (Semicolon-Separated)",
            name="forecast_horizons",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_horizons.value = "2026;2030;2035;2040;2050"

        p_model = arcpy.Parameter(
            displayName="Forecast Model",
            name="model_family",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        p_model.filter.type = "ValueList"
        p_model.filter.list = [
            "Gradient Boosting (HistGBR)",
            "Zero-Change Persistence",
            "Velocity Extrapolation (1-Step)",
            "CMZ Historical Envelope (HMZ)",
            "Ridge Regression",
            "Random Forest",
            "Kinematic Kalman Filter (KF)",
            "Multi-Layer Perceptron (MLP)",
            "Conformal Quantile (CQR)",
            "EKF-Hybrid (KF + HistGBR)",
        ]
        p_model.value = "Gradient Boosting (HistGBR)"

        p_out_banklines = arcpy.Parameter(
            displayName="Output Forecast Banklines Feature Class",
            name="out_forecast_banklines",
            datatype="DEFeatureClass",
            parameterType="Required",
            direction="Output",
        )

        p_out_centerlines = arcpy.Parameter(
            displayName="Output Forecast Centerlines Feature Class (Optional)",
            name="out_forecast_centerlines",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )

        p_out_polygons = arcpy.Parameter(
            displayName="Output Forecast River Polygons Feature Class (Optional)",
            name="out_forecast_polygons",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )

        p_out_corridor = arcpy.Parameter(
            displayName="Output Indicative 95% PI Migration Corridor (Optional)",
            name="out_hazard_corridor",
            datatype="DEFeatureClass",
            parameterType="Optional",
            direction="Output",
        )

        p_out_metrics = arcpy.Parameter(
            displayName="Output Model Benchmark Metrics Table (Optional)",
            name="out_metrics_table",
            datatype="DETable",
            parameterType="Optional",
            direction="Output",
        )

        p_out_figures = arcpy.Parameter(
            displayName="Output Model Performance Insights Folder (Optional)",
            name="out_figures_dir",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output",
        )

        p_show_adv = arcpy.Parameter(
            displayName="Show Advanced Modeling Options",
            name="show_advanced_options",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_show_adv.value = False

        p_strict_causal = arcpy.Parameter(
            displayName="Strict Causal Features (Recompute Predictors per t1)",
            name="strict_causal_features",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_strict_causal.value = True
        p_strict_causal.enabled = False

        p_min_width = arcpy.Parameter(
            displayName="Minimum Forecast Channel Width Floor (m, 0 = Auto-Scale)",
            name="min_width_m",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_min_width.value = None
        p_min_width.enabled = False

        p_min_width_ratio = arcpy.Parameter(
            displayName="Minimum Width Ratio (Fraction of Median Width, used when min_width_m is 0 or empty)",
            name="min_width_ratio",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_min_width_ratio.value = 0.10
        p_min_width_ratio.enabled = False

        p_uncertainty = arcpy.Parameter(
            displayName="Uncertainty Method",
            name="uncertainty_method",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_uncertainty.filter.type = "ValueList"
        p_uncertainty.filter.list = [
            "Conformal Quantile (CQR)",
            "EKF Hybrid",
            "Kalman / Empirical",
        ]
        p_uncertainty.value = "Conformal Quantile (CQR)"
        p_uncertainty.enabled = False

        p_spatial_cv = arcpy.Parameter(
            displayName="Spatial Cross-Validation Folds",
            name="spatial_cv_folds",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_spatial_cv.value = 5
        p_spatial_cv.enabled = False

        p_spatial_buf = arcpy.Parameter(
            displayName="Spatial CV Buffer Guard (Transects)",
            name="spatial_buffer_transects",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_spatial_buf.value = 5
        p_spatial_buf.enabled = False

        p_ext_models = arcpy.Parameter(
            displayName="Include Extended Benchmark Models",
            name="include_extended_models",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_ext_models.value = False
        p_ext_models.enabled = False

        p_sample_weight = arcpy.Parameter(
            displayName="Sample Weighting Mode",
            name="sample_weight_mode",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_sample_weight.filter.type = "ValueList"
        p_sample_weight.filter.list = [
            "inverse_dt_overlap",
            "inverse_dt",
            "uniform",
        ]
        p_sample_weight.value = "inverse_dt_overlap"
        p_sample_weight.enabled = False

        p_use_log_width = arcpy.Parameter(
            displayName="Use Log-Transform for Width Modeling",
            name="use_log_width",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category="Advanced Options",
        )
        p_use_log_width.value = True
        p_use_log_width.enabled = False

        return [
            p_transects, p_intersects, p_baseline, p_date_field,
            p_horizons, p_model,
            p_out_banklines, p_out_centerlines, p_out_polygons,
            p_out_corridor, p_out_metrics, p_out_figures,
            p_show_adv, p_strict_causal, p_min_width,
            p_min_width_ratio, p_uncertainty, p_spatial_cv,
            p_spatial_buf, p_ext_models, p_sample_weight, p_use_log_width,
        ]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        _populate_date_field_choices(parameters[1], parameters[3])
        _set_advanced_enabled(
            pm,
            (
                "strict_causal_features",
                "min_width_m",
                "min_width_ratio",
                "uncertainty_method",
                "spatial_cv_folds",
                "spatial_buffer_transects",
                "include_extended_models",
                "sample_weight_mode",
                "use_log_width",
            ),
        )

    def updateMessages(self, parameters: List[Any]) -> None:
        pm = _param_map(parameters)
        parameters[0].clearMessage()
        parameters[4].clearMessage()
        for adv_num in ("min_width_m", "min_width_ratio", "spatial_cv_folds", "spatial_buffer_transects"):
            if adv_num in pm:
                pm[adv_num].clearMessage()
        _warn_non_projected_crs(parameters[0], "Input Transects Feature Class")
        horizons_txt = _param_text(parameters[4])
        if horizons_txt:
            try:
                _parse_horizons(horizons_txt)
            except ValueError as exc:
                parameters[4].setErrorMessage(str(exc))
        if "min_width_m" in pm and pm["min_width_m"].value is not None:
            if float(pm["min_width_m"].value) < 0:
                pm["min_width_m"].setErrorMessage("Minimum Forecast Channel Width Floor cannot be negative.")
        if "min_width_ratio" in pm and pm["min_width_ratio"].value is not None:
            ratio_v = float(pm["min_width_ratio"].value)
            if ratio_v <= 0 or ratio_v >= 1.0:
                pm["min_width_ratio"].setErrorMessage("Minimum Width Ratio must be in (0.0, 1.0).")
        if "spatial_cv_folds" in pm and pm["spatial_cv_folds"].value is not None:
            if int(pm["spatial_cv_folds"].value) < 2:
                pm["spatial_cv_folds"].setErrorMessage("Spatial Cross-Validation Folds must be at least 2.")
        if "spatial_buffer_transects" in pm and pm["spatial_buffer_transects"].value is not None:
            if int(pm["spatial_buffer_transects"].value) < 0:
                pm["spatial_buffer_transects"].setErrorMessage("Spatial CV Buffer Guard cannot be negative.")

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        pm = _param_map(parameters)
        in_transects = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        in_intersects = _resolve_arcgis_dataset_path(_param_text(parameters[1]))
        in_baseline = _resolve_arcgis_dataset_path(_param_text(parameters[2]))
        date_field = _param_text(parameters[3]) or "Date"
        forecast_horizons = _param_text(parameters[4]) or "2026;2030;2035;2040;2050"
        model_family = _param_text(parameters[5]) or "Gradient Boosting (HistGBR)"
        out_banklines = _resolve_arcgis_output_path(_param_text(parameters[6]))
        out_centerlines = _resolve_arcgis_output_path(_param_text(parameters[7]))
        out_polygons = _resolve_arcgis_output_path(_param_text(parameters[8]))
        out_corridor = _resolve_arcgis_output_path(_param_text(parameters[9]))
        out_metrics = _resolve_arcgis_output_path(_param_text(parameters[10]))
        out_figures = _param_text(parameters[11]) or None
        _check_overwrite_output([out_banklines, out_centerlines, out_polygons, out_corridor, out_metrics])
        if out_corridor:
            try:
                _h_list = _parse_horizons(forecast_horizons)
                if _h_list:
                    _max_h = max(_h_list)
                    _c_parent = os.path.dirname(out_corridor)
                    if _c_parent and _c_parent.lower().endswith((".gdb", ".gpkg")):
                        _check_overwrite_output([os.path.join(_c_parent, f"MultiTier_Risk_Zoning_{_max_h}")])
                    elif out_corridor.lower().endswith(".gpkg"):
                        _check_overwrite_output([f"{out_corridor}|layername=MultiTier_Risk_Zoning_{_max_h}"])
            except Exception:
                pass
        strict_causal = bool(pm["strict_causal_features"].value) if "strict_causal_features" in pm and pm["strict_causal_features"].value is not None else True
        raw_min_width = pm["min_width_m"].value if "min_width_m" in pm else None
        min_width_m: Optional[float] = None
        if raw_min_width is not None and str(raw_min_width).strip() != "":
            mw_val = float(raw_min_width)
            min_width_m = mw_val if mw_val > 0.0 else None
        min_width_ratio = float(pm["min_width_ratio"].value) if "min_width_ratio" in pm and pm["min_width_ratio"].value is not None else 0.10
        unc_raw = (_param_text(pm.get("uncertainty_method")) or "Conformal Quantile (CQR)").lower()
        if "ekf" in unc_raw:
            uncertainty_method = "ekf_hybrid"
        elif "kalman" in unc_raw or "empirical" in unc_raw:
            uncertainty_method = "empirical"
        else:
            uncertainty_method = "cqr"
        spatial_cv_folds = int(pm["spatial_cv_folds"].value) if "spatial_cv_folds" in pm and pm["spatial_cv_folds"].value is not None else 5
        spatial_buffer_transects = int(pm["spatial_buffer_transects"].value) if "spatial_buffer_transects" in pm and pm["spatial_buffer_transects"].value is not None else 5
        include_extended_models = bool(pm["include_extended_models"].value) if "include_extended_models" in pm and pm["include_extended_models"].value is not None else False
        sample_weight_mode = _param_text(pm.get("sample_weight_mode")) or "inverse_dt_overlap"
        use_log_width = bool(pm["use_log_width"].value) if "use_log_width" in pm and pm["use_log_width"].value is not None else True

        with _tool_log_context(
            "RiverMigrationForecaster",
            {
                "in_transects": in_transects,
                "in_intersects": in_intersects,
                "horizons": forecast_horizons,
                "model_family": model_family,
                "out_banklines": out_banklines,
            },
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.forecasting import forecast_migration  # type: ignore

                fm_kwargs: Dict[str, Any] = {
                    "transects": in_transects,
                    "intersects": in_intersects,
                    "baseline": in_baseline,
                    "date_field": date_field,
                    "forecast_horizons": forecast_horizons,
                    "model_family": model_family,
                    "out_forecast_banklines": out_banklines,
                    "out_forecast_centerlines": out_centerlines,
                    "out_forecast_polygons": out_polygons,
                    "out_hazard_corridor": out_corridor,
                    "out_metrics_table": out_metrics,
                    "out_figures_dir": out_figures,
                }
                optional_map: Dict[str, Any] = {
                    "strict_causal_features": strict_causal,
                    "min_width_ratio": min_width_ratio,
                    "uncertainty_method": uncertainty_method,
                    "spatial_cv_folds": spatial_cv_folds,
                    "spatial_buffer_transects": spatial_buffer_transects,
                    "include_extended_models": include_extended_models,
                    "sample_weight_mode": sample_weight_mode,
                    "use_log_width": use_log_width,
                }
                fm_sig = inspect.signature(forecast_migration)
                has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in fm_sig.parameters.values())
                mw_param = fm_sig.parameters.get("min_width_m")
                if min_width_m is not None:
                    optional_map["min_width_m"] = min_width_m
                elif has_var_kw or (mw_param is not None and mw_param.default is None):
                    optional_map["min_width_m"] = None
                fm_kwargs.update(_filter_supported_kwargs(forecast_migration, optional_map))

                res = forecast_migration(**fm_kwargs)
                out_fb = getattr(res, "banklines_path", getattr(res, "out_forecast_banklines", out_banklines))
                out_fc = getattr(res, "centerlines_path", getattr(res, "out_forecast_centerlines", out_centerlines))
                out_fp = getattr(res, "polygons_path", getattr(res, "out_forecast_polygons", out_polygons))
                out_hc = getattr(res, "hazard_corridor_path", getattr(res, "out_hazard_corridor", out_corridor))
                out_rz = getattr(res, "out_risk_zoning", None)
                out_mt = getattr(res, "metrics_table_path", getattr(res, "out_metrics_table", out_metrics))
                _reproject_outputs_if_env_crs([out_fb, out_fc, out_fp, out_hc, out_rz], "RiverMigrationForecaster")
                _notify_output_parameter(6, out_fb)
                _notify_output_parameter(7, out_fc)
                _notify_output_parameter(8, out_fp)
                _notify_output_parameter(9, out_hc)
                _notify_output_parameter(10, out_mt)
                return res

            from RiverMigrationForecaster import run_river_migration_forecaster

            fb_kwargs = _filter_supported_kwargs(
                run_river_migration_forecaster,
                {
                    "strict_causal_features": strict_causal,
                    "min_width_m": min_width_m,
                    "min_width_ratio": min_width_ratio,
                    "uncertainty_method": uncertainty_method,
                    "spatial_cv_folds": spatial_cv_folds,
                    "spatial_buffer_transects": spatial_buffer_transects,
                    "sample_weight_mode": sample_weight_mode,
                    "use_log_width": use_log_width,
                },
            )
            return run_river_migration_forecaster(
                in_transects=in_transects,
                in_intersects=in_intersects,
                in_baseline=in_baseline,
                date_field=date_field,
                forecast_horizons=forecast_horizons,
                model_family=model_family,
                out_forecast_banklines=out_banklines,
                out_forecast_centerlines=out_centerlines,
                out_forecast_polygons=out_polygons,
                out_hazard_corridor=out_corridor,
                out_metrics_csv=out_metrics,
                out_figures_dir=out_figures,
                **fb_kwargs,
            )


# =============================================================================
# TOOL 6: River Summary Statistics & Visual Insights Generator
# =============================================================================

# =============================================================================
# TOOL 3.2: Anomaly, Hotspot & QA Screening
# =============================================================================

class AnomalyPOIDetector(object):
    def __init__(self) -> None:
        self.label = "3.2 Anomaly, Hotspot & QA Screening"
        self.category = CAT_PART3
        self.description = (
            "Screens multi-epoch transects, intersection points, planform budgets, and forecast "
            "diagnostics for QA issues, systemic interval shifts, FDR-controlled trend and Gi* "
            "hotspots, abrupt single-interval bank jumps (3.0 x LoD and |Z_mod| > 3.5), reach-scale "
            "Pettitt break points, and forecast prediction-interval exceedances. Uses zero-ArcPy "
            "river_analysis.anomalies. Environments: honors workspace and overwriteOutput; ignores "
            "extent, mask, and raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_transects = arcpy.Parameter(
            displayName="Input Enriched Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_transects.filter.list = ["Polyline"]

        p_intersects = arcpy.Parameter(
            displayName="Input Multi-Epoch Intersection Points (Optional)",
            name="in_intersects",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
        )
        p_intersects.filter.list = ["Point"]

        p_planform = arcpy.Parameter(
            displayName="Input Planform Budget CSV (Optional)",
            name="in_planform_budget",
            datatype="DEFile",
            parameterType="Optional",
            direction="Input",
        )

        p_forecast_diag = arcpy.Parameter(
            displayName="Input Forecast Diagnostics JSON (Optional)",
            name="in_forecast_diagnostics",
            datatype="DEFile",
            parameterType="Optional",
            direction="Input",
        )

        p_out_gpkg = arcpy.Parameter(
            displayName="Output Hotspots & Anomalies GeoPackage (Optional)",
            name="out_gpkg",
            datatype="DEFile",
            parameterType="Optional",
            direction="Output",
        )

        p_out_geojson = arcpy.Parameter(
            displayName="Output Hotspots GeoJSON EPSG:4326 (Optional)",
            name="out_geojson",
            datatype="DEFile",
            parameterType="Optional",
            direction="Output",
        )

        p_out_csv_dir = arcpy.Parameter(
            displayName="Output Anomaly & QA Summary CSV Folder (Optional)",
            name="out_csv_dir",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output",
        )

        p_lod_mult = arcpy.Parameter(
            displayName="LoD Multiplier on Pairwise Uncertainty (sigma_pair)",
            name="lod_multiplier",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        p_lod_mult.value = 1.96

        p_fdr_q = arcpy.Parameter(
            displayName="Benjamini-Hochberg FDR Target (q)",
            name="fdr_q",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        p_fdr_q.value = 0.05

        p_n_perm = arcpy.Parameter(
            displayName="Gi* Conditional Permutations",
            name="n_permutations",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
        )
        p_n_perm.value = 499

        p_seed = arcpy.Parameter(
            displayName="Random Seed",
            name="seed",
            datatype="GPLong",
            parameterType="Optional",
            direction="Input",
        )
        p_seed.value = 42

        return [
            p_transects,
            p_intersects,
            p_planform,
            p_forecast_diag,
            p_out_gpkg,
            p_out_geojson,
            p_out_csv_dir,
            p_lod_mult,
            p_fdr_q,
            p_n_perm,
            p_seed,
        ]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        return

    def updateMessages(self, parameters: List[Any]) -> None:
        parameters[0].clearMessage()
        _warn_non_projected_crs(parameters[0], "Input Enriched Transects Feature Class")
        if parameters[7].value is not None and float(parameters[7].value) <= 0.0:
            parameters[7].setErrorMessage("LoD Multiplier must be > 0 (default 1.96 for LoD_95).")
        else:
            parameters[7].clearMessage()
        if parameters[8].value is not None and not (0.0 < float(parameters[8].value) < 1.0):
            parameters[8].setErrorMessage("FDR Target q must be strictly between 0 and 1.")
        else:
            parameters[8].clearMessage()
        if parameters[9].value is not None and int(parameters[9].value) < 19:
            parameters[9].setErrorMessage("Gi* Conditional Permutations must be >= 19.")
        else:
            parameters[9].clearMessage()

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        in_transects = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        in_intersects = _resolve_arcgis_dataset_path(_param_text(parameters[1])) or None
        in_planform = _param_text(parameters[2]) or None
        in_fc_diag = _param_text(parameters[3]) or None
        out_gpkg = _param_text(parameters[4]) or None
        out_geojson = _param_text(parameters[5]) or None
        out_csv_dir = _param_text(parameters[6]) or None
        lod_mult = float(parameters[7].value) if parameters[7].value is not None else 1.96
        fdr_q = float(parameters[8].value) if parameters[8].value is not None else 0.05
        n_perm = int(parameters[9].value) if parameters[9].value is not None else 499
        seed = int(parameters[10].value) if parameters[10].value is not None else 42

        fc_diag = None
        if in_fc_diag and os.path.isfile(in_fc_diag):
            with open(in_fc_diag, "r", encoding="utf-8") as f:
                fc_diag = json.load(f)

        with _tool_log_context(
            "AnomalyPOIDetector",
            {
                "in_transects": in_transects,
                "in_intersects": in_intersects,
                "in_planform": in_planform,
                "in_forecast_diagnostics": in_fc_diag,
                "out_gpkg": out_gpkg,
                "out_geojson": out_geojson,
                "out_csv_dir": out_csv_dir,
                "lod_multiplier": lod_mult,
                "fdr_q": fdr_q,
                "n_permutations": n_perm,
                "seed": seed,
            },
        ):
            from river_analysis.anomalies import detect_anomalies_and_pois  # type: ignore

            res = detect_anomalies_and_pois(
                transects=in_transects,
                intersects=in_intersects,
                planform_budget=in_planform,
                forecast_result=fc_diag,
                out_gpkg=out_gpkg,
                out_geojson=out_geojson,
                out_csv_dir=out_csv_dir,
                lod_multiplier=lod_mult,
                fdr_q=fdr_q,
                n_permutations=n_perm,
                seed=seed,
            )
            if out_gpkg:
                _notify_output_parameter(4, out_gpkg)
            if out_geojson:
                _notify_output_parameter(5, out_geojson)
            if out_csv_dir:
                _notify_output_parameter(6, out_csv_dir)
            return res


class RiverSummaryStatistics(object):
    def __init__(self) -> None:
        self.label = "3.3 Summary Statistics & Visual Insights"
        self.category = CAT_PART3
        self.description = (
            "Builds 5 summary tables (Historical Rates, Morphometrics, Channel Regimes, "
            "Forecasts, and Reach Overview) in a geodatabase or GeoPackage, with optional CSV "
            "exports and 8 diagnostic charts (300 DPI). Environments: honors workspace, scratchGDB, and "
            "overwriteOutput; ignores extent, mask, and raster environments."
        )
        self.canRunInBackground = False

    def getParameterInfo(self) -> List[Any]:
        p_transects = arcpy.Parameter(
            displayName="Input Enriched Transects Feature Class",
            name="in_transects",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        p_transects.filter.list = ["Polyline"]

        p_gdb = arcpy.Parameter(
            displayName="Target Geodatabase for Summary Tables (Optional)",
            name="out_tables_gdb",
            datatype="DEWorkspace",
            parameterType="Optional",
            direction="Input",
        )

        p_csv = arcpy.Parameter(
            displayName="Output Summary Statistics CSV Folder (Optional)",
            name="out_csv_folder",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output",
        )

        p_figures = arcpy.Parameter(
            displayName="Output Model Performance Insights Folder (Optional)",
            name="out_figures_dir",
            datatype="DEFolder",
            parameterType="Optional",
            direction="Output",
        )

        return [p_transects, p_gdb, p_csv, p_figures]

    def isLicensed(self) -> bool:
        return True

    def updateParameters(self, parameters: List[Any]) -> None:
        p_transects, p_gdb = parameters[0], parameters[1]
        if p_transects.value and not p_gdb.value:
            try:
                desc = arcpy.Describe(p_transects.value)
                p_gdb.value = desc.path if hasattr(desc, "path") else None
            except Exception:
                pass

    def updateMessages(self, parameters: List[Any]) -> None:
        parameters[0].clearMessage()
        _warn_non_projected_crs(parameters[0], "Input Enriched Transects Feature Class")

    def execute(self, parameters: List[Any], messages: Any) -> Any:
        in_transects = _resolve_arcgis_dataset_path(_param_text(parameters[0]))
        out_gdb = _param_text(parameters[1]) or None
        out_csv = _param_text(parameters[2]) or None
        out_figures = _param_text(parameters[3]) or None

        if not out_gdb and in_transects:
            if in_transects.lower().endswith(".gpkg"):
                out_gdb = in_transects
            else:
                parent = os.path.dirname(in_transects)
                if parent.lower().endswith((".gdb", ".gpkg")):
                    out_gdb = parent
                else:
                    ws = getattr(arcpy.env, "workspace", None)
                    out_gdb = str(ws) if ws and str(ws).lower().endswith((".gdb", ".gpkg")) else None
        if not out_gdb and not out_csv:
            out_gdb = _resolve_default_output_container(None, "summary_statistics.gpkg")

        diag_json = None
        for cand_root in (out_figures, out_csv, out_gdb, in_transects):
            if not cand_root:
                continue
            cand_dir = cand_root if os.path.isdir(cand_root) else os.path.dirname(os.path.abspath(cand_root))
            if not cand_dir:
                continue
            cand_file = os.path.join(cand_dir, "forecast_diagnostics.json")
            if os.path.isfile(cand_file):
                diag_json = cand_file
                break

        with _tool_log_context(
            "RiverSummaryStatistics",
            {"in_transects": in_transects, "out_gdb": out_gdb, "out_csv": out_csv, "out_figures": out_figures, "diagnostics_json": diag_json},
        ):
            ra = _try_import_river_analysis()
            if ra is not None:
                from river_analysis.reporting import generate_insight_plots, generate_summary_statistics  # type: ignore

                tables = generate_summary_statistics(
                    transects=in_transects,
                    out_tables_path=out_gdb,
                    out_csv_dir=out_csv,
                )
                if out_figures:
                    transects_df = None
                    try:
                        from river_analysis.io import read_vector  # type: ignore

                        transects_df = read_vector(in_transects).to_dataframe(include_geometry=False)
                    except Exception:
                        transects_df = None
                    plot_kwargs = _filter_supported_kwargs(
                        generate_insight_plots,
                        {
                            "diagnostics_json_path": diag_json,
                            "transects_df": transects_df,
                        },
                    )
                    generate_insight_plots(
                        out_figures_dir=out_figures,
                        **plot_kwargs,
                    )
                if out_csv:
                    _notify_output_parameter(2, out_csv)
                if out_figures:
                    _notify_output_parameter(3, out_figures)
                return tables

            from RiverSummaryStatistics import run_summary_statistics_pipeline

            res = run_summary_statistics_pipeline(in_transects, out_gdb, out_csv)
            if out_figures:
                from ModelInsightPlotter import generate_all_model_insights

                fb_plot_kwargs = _filter_supported_kwargs(
                    generate_all_model_insights,
                    {"diagnostics_json_path": diag_json},
                )
                generate_all_model_insights(out_figures, **fb_plot_kwargs)
            return res
