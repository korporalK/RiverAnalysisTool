# -*- coding: utf-8 -*-
"""
river_analysis
==============

100% open-source, zero-ArcPy Python library for multi-temporal river bankline
extraction, DSAS bank change analysis, morphometrics, fluvial regime
classification, machine-learning migration forecasting, and reporting.
"""

from __future__ import annotations

from river_analysis.change import (
    BankChangeResult,
    analyze_bank_change,
    calculate_custom_period_change,
    compute_fixed_datum_migration,
)
from river_analysis.credentials import CredentialsConfig
from river_analysis.datum import build_static_datum
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import ExtractionResult, extract_banklines
from river_analysis.forecasting import ForecastResult, forecast_migration
from river_analysis.morphometrics import compute_morphometrics
from river_analysis.pipeline import RiverPipeline
from river_analysis.reporting import generate_insight_plots, generate_summary_statistics

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "RiverPipeline",
    "CredentialsConfig",
    "BankChangeResult",
    "ExtractionResult",
    "ForecastResult",
    "build_static_datum",
    "extract_banklines",
    "analyze_bank_change",
    "calculate_custom_period_change",
    "compute_fixed_datum_migration",
    "compute_morphometrics",
    "classify_channel_dynamics",
    "forecast_migration",
    "generate_summary_statistics",
    "generate_insight_plots",
]
