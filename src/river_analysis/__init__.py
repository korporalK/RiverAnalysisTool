# -*- coding: utf-8 -*-
"""
river_analysis
==============

100% open-source, zero-ArcPy Python library for the 3-Part River Analysis suite:
  - Part 1 (Tool 1.1): Automated multi-temporal river bankline, polygon & centerline extraction
  - Part 2 Track 2A (Tools 2A.1-2A.4): Transect-based bank change, custom periods, morphometrics & regime dynamics
  - Part 2 Track 2B (Tool 2B.1): Polygon-first planform area budgets, effective width & braiding
  - Part 3 (Tools 3.1-3.3): ML channel migration forecasting, anomaly/POI screening & publication summary reporting
"""

from __future__ import annotations

from river_analysis._logging import (
    collect_environment_diagnostics,
    configure_logging,
    run_preflight_checks,
)
from river_analysis.anomalies import AnomalyPOIResult, detect_anomalies_and_pois
from river_analysis.change import (
    BankChangeResult,
    analyze_bank_change,
    calculate_custom_period_change,
)
from river_analysis.config import (
    GeomorphicRegimeConfig,
    RiverConfig,
    apply_river_config_overrides,
    load_river_config,
    save_river_config,
)
from river_analysis.credentials import CredentialsConfig
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import ExtractionResult, extract_banklines, normalize_source_mode
from river_analysis.forecasting import ForecastResult, forecast_migration
from river_analysis.io import VectorLayer, list_layers, read_vector, write_vector
from river_analysis.morphometrics import MORPHOMETRIC_FIELDS, compute_morphometrics
from river_analysis.pipeline import RiverPipeline
from river_analysis.planform import PlanformBudgetResult, analyze_planform_budget
from river_analysis.reporting import (
    generate_insight_plots,
    generate_summary_statistics,
)

def _resolve_version() -> str:
    """Resolve package version from pyproject.toml (source checkout) or distribution metadata."""
    import pathlib
    import re

    pyproject = pathlib.Path(__file__).resolve().parents[2] / "pyproject.toml"
    if pyproject.is_file():
        try:
            text = pyproject.read_text(encoding="utf-8")
            m = re.search(r'(?ms)^\[project\]\s.*?^version\s*=\s*"([^"]+)"', text)
            if m:
                return m.group(1)
        except Exception:
            pass
    try:
        from importlib import metadata as importlib_metadata

        return importlib_metadata.version("river-analysis")
    except Exception:
        return "0.1.0"


__version__ = _resolve_version()

__all__ = [
    "__version__",
    "configure_logging",
    "collect_environment_diagnostics",
    "run_preflight_checks",
    "CredentialsConfig",
    "RiverConfig",
    "GeomorphicRegimeConfig",
    "load_river_config",
    "save_river_config",
    "apply_river_config_overrides",
    "normalize_source_mode",
    "ExtractionResult",
    "BankChangeResult",
    "ForecastResult",
    "AnomalyPOIResult",
    "RiverPipeline",
    "VectorLayer",
    "read_vector",
    "write_vector",
    "list_layers",
    "extract_banklines",
    "analyze_bank_change",
    "calculate_custom_period_change",
    "MORPHOMETRIC_FIELDS",
    "compute_morphometrics",
    "classify_channel_dynamics",
    "PlanformBudgetResult",
    "analyze_planform_budget",
    "forecast_migration",
    "generate_summary_statistics",
    "generate_insight_plots",
    "detect_anomalies_and_pois",
]
