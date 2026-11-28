# -*- coding: utf-8 -*-
"""
river_analysis.pipeline
=======================

High-level `RiverPipeline` facade tying Stage 0 through Tool 6 together cleanly.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, Sequence, Union

from river_analysis.change import (
    BankChangeResult,
    analyze_bank_change,
    calculate_custom_period_change,
    compute_fixed_datum_migration,
)
from river_analysis.config import RiverConfig, load_river_config
from river_analysis.credentials import CredentialsConfig
from river_analysis.datum import build_static_datum
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import ExtractionResult, extract_banklines
from river_analysis.forecasting import ForecastResult, forecast_migration
from river_analysis.morphometrics import compute_morphometrics
from river_analysis.reporting import generate_insight_plots, generate_summary_statistics


class RiverPipeline:
    """
    Unified high-level orchestrator for the 100% open-source, zero-ArcPy
    River Analysis pipeline (Stage 0 -> Tool 6).
    """

    def __init__(
        self,
        workspace_dir: str,
        *,
        river_config: Optional[Union[str, RiverConfig]] = None,
        credentials: Optional[CredentialsConfig] = None,
        output_format: str = "gpkg",
    ):
        self.workspace_dir = os.path.abspath(workspace_dir)
        os.makedirs(self.workspace_dir, exist_ok=True)
        self.output_format = output_format.lower().lstrip(".")
        if self.output_format not in ("gpkg", "gdb"):
            raise ValueError(f"output_format must be 'gpkg' or 'gdb', got {output_format!r}")

        self.config: Optional[RiverConfig] = (
            river_config
            if isinstance(river_config, RiverConfig)
            else (load_river_config(river_config) if river_config else None)
        )
        self.credentials = credentials or CredentialsConfig.resolve()
        self.default_container = os.path.join(self.workspace_dir, f"river_analysis.{self.output_format}")

    def build_datum(self, river_id: Optional[str] = None, **kwargs: Any) -> Dict[str, Any]:
        return build_static_datum(
            river_id=river_id or (self.config.river.id if self.config else None),
            output_dir=kwargs.pop("output_dir", self.workspace_dir),
            **kwargs,
        )

    def extract(
        self,
        guide_polyline: Optional[str] = None,
        *,
        source_mode: str = "nogee_stac",
        start_year: int = 2022,
        end_year: Optional[int] = None,
        out_path: Optional[str] = None,
        **kwargs: Any,
    ) -> ExtractionResult:
        return extract_banklines(
            guide_polyline=guide_polyline,
            river_config=self.config,
            source_mode=source_mode,
            start_year=start_year,
            end_year=end_year,
            out_path=out_path or self.default_container,
            credentials=self.credentials,
            **kwargs,
        )

    def analyze_change(
        self,
        left_bank: str,
        right_bank: str,
        date_field: str = "DSAS_date",
        transect_spacing: Union[float, str] = 100.0,
        *,
        out_transects: Optional[str] = None,
        out_baseline: Optional[str] = None,
        out_intersects: Optional[str] = None,
        **kwargs: Any,
    ) -> BankChangeResult:
        c = self.default_container
        return analyze_bank_change(
            left_bank=left_bank,
            right_bank=right_bank,
            date_field=date_field,
            transect_spacing=transect_spacing,
            out_transects=out_transects or os.path.join(c, "river_change_statistics"),
            out_baseline=out_baseline or os.path.join(c, "baseline"),
            out_intersects=out_intersects or os.path.join(c, "intersects"),
            **kwargs,
        )

    def custom_period_change(
        self,
        transects: str,
        intersects: str,
        baseline: str,
        date_field: str = "DSAS_date",
        period_mode: str = "All Possible Pairwise Combinations",
        period_combinations: Optional[Sequence[Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        return calculate_custom_period_change(
            transects=transects,
            intersects=intersects,
            baseline=baseline,
            date_field=date_field,
            period_mode=period_mode,
            period_combinations=period_combinations,
            **kwargs,
        )

    def morphometrics(
        self,
        transects: str,
        intersects: str,
        baseline: Optional[str] = None,
        date_field: str = "DSAS_date",
        **kwargs: Any,
    ) -> Dict[str, Any]:
        return compute_morphometrics(
            transects=transects,
            intersects=intersects,
            baseline=baseline,
            date_field=date_field,
            **kwargs,
        )

    def dynamics(
        self,
        transects: str,
        period_mode: str = "All Available NBM Periods (from layer)",
        period_combinations: Optional[Any] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        return classify_channel_dynamics(
            transects=transects,
            period_mode=period_mode,
            period_combinations=period_combinations,
            **kwargs,
        )

    def forecast(
        self,
        transects: str,
        intersects: str,
        baseline: Optional[str] = None,
        date_field: str = "DSAS_date",
        forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
        model_family: str = "Gradient Boosting (HistGBR)",
        **kwargs: Any,
    ) -> ForecastResult:
        c = self.default_container
        return forecast_migration(
            transects=transects,
            intersects=intersects,
            baseline=baseline,
            date_field=date_field,
            forecast_horizons=forecast_horizons,
            model_family=model_family,
            out_forecast_banklines=kwargs.pop("out_forecast_banklines", os.path.join(c, "Forecast_Banklines")),
            out_forecast_centerlines=kwargs.pop("out_forecast_centerlines", os.path.join(c, "Forecast_Centerlines")),
            out_forecast_polygons=kwargs.pop("out_forecast_polygons", os.path.join(c, "Forecast_River_Polygons")),
            out_hazard_corridor=kwargs.pop("out_hazard_corridor", os.path.join(c, "Forecast_Uncertainty_Corridors")),
            out_metrics_table=kwargs.pop("out_metrics_table", os.path.join(c, "Model_Comparative_Benchmark_Metrics")),
            **kwargs,
        )

    def summarize(
        self,
        transects: str,
        *,
        out_tables_path: Optional[str] = None,
        out_csv_dir: Optional[str] = None,
        out_figures_dir: Optional[str] = None,
        forecast_result: Optional[ForecastResult] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        csv_dir = out_csv_dir or os.path.join(self.workspace_dir, "tables")
        fig_dir = out_figures_dir or os.path.join(self.workspace_dir, "figures")
        tables = generate_summary_statistics(
            transects=transects,
            out_tables_path=out_tables_path or self.default_container,
            out_csv_dir=csv_dir,
            forecast_result=forecast_result,
            **kwargs,
        )
        from river_analysis.io import read_vector

        df_t = read_vector(transects).to_dataframe(include_geometry=False)
        figures = generate_insight_plots(
            out_figures_dir=fig_dir,
            benchmark_df=forecast_result.benchmark_df if forecast_result is not None else None,
            forecast_result=forecast_result,
            transects_df=df_t,
        )
        return {"tables": tables, "figures": figures}

    def run_post_extraction_suite(
        self,
        left_bank: str,
        right_bank: str,
        *,
        date_field: str = "DSAS_date",
        transect_spacing: Union[float, str] = 100.0,
        forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
        model_family: str = "Gradient Boosting (HistGBR)",
        strict_causal_features: bool = False,
        out_csv_dir: Optional[str] = None,
        out_figures_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Runs Tools 1 -> 2 -> 3 -> 4 -> 5 -> 6 end-to-end on banklines."""
        change_res = self.analyze_change(
            left_bank=left_bank,
            right_bank=right_bank,
            date_field=date_field,
            transect_spacing=transect_spacing,
        )
        custom_res = self.custom_period_change(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            baseline=change_res.baseline_path,
            date_field=date_field,
        )
        morph_res = self.morphometrics(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            baseline=change_res.baseline_path,
            date_field=date_field,
        )
        dyn_res = self.dynamics(transects=change_res.transects_path)
        fc_res = self.forecast(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            baseline=change_res.baseline_path,
            date_field=date_field,
            forecast_horizons=forecast_horizons,
            model_family=model_family,
            strict_causal_features=strict_causal_features,
        )
        rep_res = self.summarize(
            transects=change_res.transects_path,
            out_csv_dir=out_csv_dir,
            out_figures_dir=out_figures_dir,
            forecast_result=fc_res,
        )
        return {
            "change": change_res,
            "custom_period": custom_res,
            "morphometrics": morph_res,
            "dynamics": dyn_res,
            "forecast": fc_res,
            "reporting": rep_res,
        }

    run_analytics_suite = run_post_extraction_suite
