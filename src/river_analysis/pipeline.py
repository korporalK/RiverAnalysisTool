# -*- coding: utf-8 -*-
"""
river_analysis.pipeline
=======================

High-level `RiverPipeline` facade tying Part 1 (Tool 1.1) through Part 3 (Tool 3.2) together cleanly.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional, Sequence, Union

logger = logging.getLogger(__name__)

from river_analysis.anomalies import AnomalyPOIResult, detect_anomalies_and_pois
from river_analysis.change import (
    BankChangeResult,
    analyze_bank_change,
    calculate_custom_period_change,
)
from river_analysis.config import RiverConfig, load_river_config
from river_analysis.credentials import CredentialsConfig
from river_analysis.dynamics import classify_channel_dynamics
from river_analysis.extraction import ExtractionResult, extract_banklines
from river_analysis.forecasting import ForecastResult, forecast_migration
from river_analysis.morphometrics import compute_morphometrics
from river_analysis.planform import PlanformBudgetResult, analyze_planform_budget
from river_analysis.reporting import generate_insight_plots, generate_summary_statistics


class RiverPipeline:
    """
    Unified high-level orchestrator for the 100% open-source, zero-ArcPy
    River Analysis pipeline (Part 1 Tool 1.1 -> Part 2 Tools 2.1-2.5 -> Part 3 Tools 3.1-3.2).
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

    def extract(
        self,
        guide_polyline: Optional[str] = None,
        *,
        source_mode: str = "nogee_stac",
        start_year: int = 2022,
        end_year: Optional[int] = None,
        use_dem_barrier: bool = False,
        out_path: Optional[str] = None,
        **kwargs: Any,
    ) -> ExtractionResult:
        return extract_banklines(
            guide_polyline=guide_polyline,
            river_config=self.config,
            source_mode=source_mode,
            start_year=start_year,
            end_year=end_year,
            use_dem_barrier=use_dem_barrier,
            out_path=out_path or self.default_container,
            credentials=self.credentials,
            **kwargs,
        )

    def analyze_change(
        self,
        left_bank: str,
        right_bank: str,
        date_field: str = "Date",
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
        date_field: str = "Date",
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
        date_field: str = "Date",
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

    def planform_budget(
        self,
        river_polygons: str,
        date_field: str = "Date",
        period_mode: str = "Consecutive",
        period_combinations: Optional[Sequence[Any]] = None,
        *,
        reach_segments: Optional[str] = None,
        centerlines: Optional[str] = None,
        out_budget_table: Optional[str] = None,
        out_change_polygons: Optional[str] = None,
        out_csv_path: Optional[str] = None,
        lod_m: float = 15.0,
        **kwargs: Any,
    ) -> PlanformBudgetResult:
        """Tool 2.5: Polygon-first planform budgets, effective width, braiding intensity, and turnover."""
        c = self.default_container
        return analyze_planform_budget(
            river_polygons=river_polygons,
            date_field=date_field,
            period_mode=period_mode,
            period_combinations=period_combinations,
            reach_segments=reach_segments,
            centerlines=centerlines,
            out_budget_table=out_budget_table or os.path.join(c, "Planform_Budget_Table"),
            out_change_polygons=out_change_polygons or os.path.join(c, "Planform_Change_Polygons"),
            out_csv_path=out_csv_path or os.path.join(self.workspace_dir, "tables", "planform_budget.csv"),
            lod_m=lod_m,
            **kwargs,
        )

    def forecast(
        self,
        transects: str,
        intersects: str,
        baseline: Optional[str] = None,
        date_field: str = "Date",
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
        diagnostics_json_path: Optional[str] = None,
        transects_df: Optional[Any] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        csv_dir = out_csv_dir or os.path.join(self.workspace_dir, "tables")
        fig_dir = out_figures_dir or os.path.join(self.workspace_dir, "figures")
        diag_path = diagnostics_json_path
        if diag_path is None and forecast_result is not None:
            diag_path = getattr(forecast_result, "out_diagnostics_json", None)
        if diag_path is None:
            for candidate_dir in (
                fig_dir,
                csv_dir,
                os.path.dirname(os.path.abspath(transects)),
                self.workspace_dir,
            ):
                if not candidate_dir:
                    continue
                cand = os.path.join(candidate_dir, "forecast_diagnostics.json")
                if os.path.isfile(cand):
                    diag_path = cand
                    break

        df_t = transects_df
        if df_t is None:
            from river_analysis.io import read_vector

            df_t = read_vector(
                transects, layer=kwargs.get("transects_layer")
            ).to_dataframe(include_geometry=False)

        tables = generate_summary_statistics(
            transects=transects,
            out_tables_path=out_tables_path or self.default_container,
            out_csv_dir=csv_dir,
            forecast_result=forecast_result,
            transects_df=df_t,
            **kwargs,
        )
        figures = generate_insight_plots(
            out_figures_dir=fig_dir,
            benchmark_df=forecast_result.benchmark_df if forecast_result is not None else None,
            forecast_result=forecast_result,
            transects_df=df_t,
            diagnostics_json_path=diag_path,
        )
        return {"tables": tables, "figures": figures}

    def detect_anomalies(
        self,
        transects: str,
        *,
        intersects: Optional[str] = None,
        planform_budget: Optional[Any] = None,
        forecast_result: Optional[Any] = None,
        out_gpkg: Optional[str] = None,
        out_geojson: Optional[str] = None,
        out_csv_dir: Optional[str] = None,
        lod_multiplier: float = 1.96,
        fdr_q: float = 0.05,
        n_permutations: int = 499,
        seed: int = 42,
        transects_vl: Optional[Any] = None,
        **kwargs: Any,
    ) -> AnomalyPOIResult:
        """Runs the zero-fabrication QA gate and statistical Anomaly & POI detector."""
        csv_dir = out_csv_dir or os.path.join(self.workspace_dir, "tables")
        return detect_anomalies_and_pois(
            transects=transects,
            intersects=intersects,
            planform_budget=planform_budget,
            forecast_result=forecast_result,
            out_gpkg=out_gpkg or self.default_container,
            out_geojson=out_geojson or os.path.join(self.workspace_dir, "Hotspots_And_Anomalies.geojson"),
            out_csv_dir=csv_dir,
            lod_multiplier=lod_multiplier,
            fdr_q=fdr_q,
            n_permutations=n_permutations,
            seed=seed,
            transects_vl=transects_vl,
            **kwargs,
        )

    def run_post_extraction_suite(
        self,
        left_bank: str,
        right_bank: str,
        *,
        date_field: str = "Date",
        transect_spacing: Union[float, str] = 100.0,
        forecast_horizons: Union[str, Sequence[int]] = "2026;2030;2035;2040;2050",
        model_family: str = "Gradient Boosting (HistGBR)",
        strict_causal_features: bool = True,
        min_width_m: Optional[float] = None,
        uncertainty_method: str = "cqr",
        out_csv_dir: Optional[str] = None,
        out_figures_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Runs Part 2 -> Part 3 (Tools 2.1 -> 2.2 -> 2.3 -> 2.4 -> 3.1 -> 3.2) end-to-end on banklines."""
        change_res = self.analyze_change(
            left_bank=left_bank,
            right_bank=right_bank,
            date_field=date_field,
            transect_spacing=transect_spacing,
        )
        t_vl = change_res.transects_vl
        i_vl = change_res.intersects_vl
        b_vl = change_res.baseline_vl

        custom_res = self.custom_period_change(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            baseline=change_res.baseline_path,
            date_field=date_field,
            write_output=False,
            _transects_vl=t_vl,
            _intersects_vl=i_vl,
            _baseline_vl=b_vl,
        )
        if custom_res.get("transects_vl") is not None:
            t_vl = custom_res["transects_vl"]

        morph_res = self.morphometrics(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            baseline=change_res.baseline_path,
            date_field=date_field,
            write_output=False,
            _transects_vl=t_vl,
            _intersects_vl=i_vl,
        )
        if morph_res.get("transects_vl") is not None:
            t_vl = morph_res["transects_vl"]

        dyn_res = self.dynamics(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            date_field=date_field,
            write_output=True,
            _transects_vl=t_vl,
            _intersects_vl=i_vl,
        )
        if dyn_res.get("transects_vl") is not None:
            t_vl = dyn_res["transects_vl"]

        causal_cache: Dict[Any, Any] = {}
        fc_res = self.forecast(
            transects=change_res.transects_path,
            intersects=change_res.intersects_path,
            baseline=change_res.baseline_path,
            date_field=date_field,
            forecast_horizons=forecast_horizons,
            model_family=model_family,
            strict_causal_features=strict_causal_features,
            min_width_m=min_width_m,
            uncertainty_method=uncertainty_method,
            morph_res=morph_res,
            causal_cache=causal_cache,
        )
        df_t = t_vl.to_dataframe(include_geometry=False) if t_vl is not None else None
        rep_res = self.summarize(
            transects=change_res.transects_path,
            out_csv_dir=out_csv_dir,
            out_figures_dir=out_figures_dir,
            forecast_result=fc_res,
            transects_df=df_t,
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
