# -*- coding: utf-8 -*-
"""
ModelInsightPlotter.py
======================
Automated Publication-Grade Visual Analytics Engine for River Migration Modeling.
Generates 8 high-resolution (300 DPI) diagnostic figures covering model training
convergence, multi-architecture comparative benchmarks, observed vs. predicted
holdout regressions, multi-horizon error scaling, Explainable AI (XAI) permutation
feature importance, the Hickin-Nanson curve, longitudinal holdout residuals,
and spatio-temporal cross-validation / ablation.

Zero synthetic mocks or hardcoded river literals: delegates to
`river_analysis.reporting.generate_insight_plots` and renders honest
"Data Unavailable" panels when inputs are omitted.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, Optional, Sequence

import matplotlib
import numpy as np
import pandas as pd

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SRC_DIR = os.path.join(_REPO_ROOT, "src")
if _SRC_DIR not in sys.path and os.path.isdir(_SRC_DIR):
    sys.path.insert(0, _SRC_DIR)

from river_analysis.reporting import _get_pyplot, generate_insight_plots  # noqa: E402


def ensure_dir(d: str) -> None:
    if d and not os.path.exists(d):
        os.makedirs(d)


def _render_unavailable_figure(out_path: str, title: str, detail: str = "Data Unavailable") -> None:
    plt = _get_pyplot()
    fig, ax = plt.subplots(figsize=(10, 5))
    try:
        ax.text(
            0.5,
            0.5,
            detail,
            ha="center",
            va="center",
            transform=ax.transAxes,
            fontsize=10,
            color="#555555",
            style="italic",
            bbox={"boxstyle": "round,pad=0.4", "facecolor": "#f5f5f5", "edgecolor": "#cccccc"},
        )
        ax.set_title(title)
        ax.set_xticks([])
        ax.set_yticks([])
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def plot_training_loss_curves(
    out_path: str,
    train_scores: Optional[Sequence[float]] = None,
    val_scores: Optional[Sequence[float]] = None,
) -> None:
    """Figure 1: Training & Validation Loss Dynamics across Boosting Iterations."""
    if train_scores is None or len(train_scores) == 0:
        _render_unavailable_figure(out_path, "Boosting Iterations vs. Predictive Loss (RMSE)", "Data Unavailable\n(No training loss scores provided)")
        return
    figs = generate_insight_plots(
        out_figures_dir=os.path.dirname(os.path.abspath(out_path)),
        train_scores=train_scores,
        val_scores=val_scores,
    )
    if os.path.abspath(figs["fig1"]) != os.path.abspath(out_path):
        os.replace(figs["fig1"], out_path)


def plot_comparative_model_benchmark(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 2: Comparative Model Performance Benchmark."""
    models_data = (exp_data or {}).get("Part1_Models_Benchmark", [])
    if not models_data:
        _render_unavailable_figure(out_path, "Comparative Model Benchmark", "Data Unavailable\n(No benchmark table provided)")
        return
    df = pd.DataFrame(models_data)
    figs = generate_insight_plots(out_figures_dir=os.path.dirname(os.path.abspath(out_path)), benchmark_df=df)
    if os.path.abspath(figs["fig2"]) != os.path.abspath(out_path):
        os.replace(figs["fig2"], out_path)


def plot_observed_vs_predicted(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 3: Observed vs. Predicted Holdout Displacement Regression & Residuals."""
    if not exp_data or not exp_data.get("Holdout_Observed_m"):
        _render_unavailable_figure(out_path, "Holdout Observed vs. Predicted Shift", "Data Unavailable\n(No holdout displacement arrays provided)")
        return
    plt = _get_pyplot()
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    try:
        y_obs_a = np.asarray(exp_data["Holdout_Observed_m"], dtype=float)
        y_prd_a = np.asarray(exp_data["Holdout_Predicted_m"], dtype=float)
        fin = np.isfinite(y_obs_a) & np.isfinite(y_prd_a)
        y_obs, y_prd = y_obs_a[fin], y_prd_a[fin]
        rmse_val = float(np.sqrt(np.mean((y_prd - y_obs) ** 2)))
        ax1.scatter(y_obs, y_prd, alpha=0.6, s=22, color="#1f77b4")
        lim = max(10.0, float(np.max(np.abs(np.concatenate([y_obs, y_prd])))) * 1.1)
        ax1.plot([-lim, lim], [-lim, lim], "r--", lw=1.5, label="1:1 Line")
        ax1.set_title(f"(A) Holdout Observed vs. Predicted (RMSE = {rmse_val:.1f} m)")
        ax1.set_xlabel("Observed Displacement (m)")
        ax1.set_ylabel("Predicted Displacement (m)")
        ax1.grid(True, ls="--", alpha=0.4)
        ax1.legend()
        res = y_prd - y_obs
        ax2.hist(res, bins=min(30, max(8, len(res) // 5)), color="#3498db", edgecolor="black", alpha=0.75)
        ax2.axvline(0.0, color="k", ls=":", lw=1.2)
        ax2.set_title("(B) Holdout Residual Error Distribution")
        ax2.set_xlabel("Residual (m)")
        ax2.set_ylabel("Count")
        ax2.grid(True, ls="--", alpha=0.4)
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def plot_multi_horizon_error_scaling(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 4: Multi-Horizon Error Profiling & Uncertainty Growth Curve."""
    horizons_data = (exp_data or {}).get("Part3_Multi_Horizon_Scaling", [])
    if not horizons_data:
        _render_unavailable_figure(out_path, "Multi-Horizon Uncertainty Scaling", "Data Unavailable\n(No forecast horizon scaling data provided)")
        return
    plt = _get_pyplot()
    df_h = pd.DataFrame(horizons_data)
    fig, ax = plt.subplots(figsize=(8, 5))
    try:
        ax.plot(df_h["Horizon_Years"], df_h["RMSE_m"], "o-", color="#2980b9", lw=2.0, label="Projected PI Half-Width")
        ax.set_xlabel("Horizon Δt (Years)")
        ax.set_ylabel("Half-Width / RMSE (m)")
        ax.set_title("Multi-Horizon Projected PI Half-Width")
        ax.grid(True, ls="--", alpha=0.4)
        ax.legend()
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def plot_xai_feature_importance(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 5: Explainable AI - Permutation Feature Importance Ranking."""
    feats = (exp_data or {}).get("Part5_XAI_Top_Features", [])
    if not feats:
        _render_unavailable_figure(out_path, "Explainable AI: Permutation Feature Importance", "Data Unavailable\n(No permutation importance results provided)")
        return
    plt = _get_pyplot()
    df_f = pd.DataFrame(feats)
    imp_col = "Importance" if "Importance" in df_f.columns else "Importance_Mean"
    df_f = df_f.sort_values(imp_col, ascending=True)
    fig, ax = plt.subplots(figsize=(10, 6))
    try:
        vals = pd.to_numeric(df_f[imp_col], errors="coerce").to_numpy(dtype=float)
        colors = ["#1f77b4" if v >= 0.0 else "#d62728" for v in vals]
        ax.barh(df_f["Feature"], vals, color=colors, edgecolor="black", lw=0.6)
        ax.axvline(0.0, color="k", lw=0.9, ls="--")
        ax.set_xlabel("Permutation Feature Importance")
        ax.set_title("Explainable AI: Global Permutation Feature Importance Ranking")
        ax.grid(True, axis="x", linestyle="--", alpha=0.5)
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def plot_hickin_nanson_discovery(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 6: Hickin-Nanson Bend Curvature Ratio (Rc/W) Relationship."""
    pdp_data = (exp_data or {}).get("Part6_Partial_Dependence_Hickin", {})
    if not pdp_data or not pdp_data.get("grid"):
        _render_unavailable_figure(out_path, "Hickin-Nanson Bend Curvature Law", "Data Unavailable\n(No Rc/W or partial dependence data provided)")
        return
    plt = _get_pyplot()
    rc_grid = np.asarray(pdp_data["grid"], dtype=float)
    pdp_values = np.asarray(pdp_data["values"], dtype=float)
    fig, ax = plt.subplots(figsize=(9.5, 5))
    try:
        ax.plot(rc_grid, pdp_values, color="#c0392b", lw=2.2, label="Partial Dependence f(Rc/W)")
        ax.axvspan(2.0, 3.8, color="#e74c3c", alpha=0.12, label="Meandering reference band (Hickin & Nanson, 1984)\nnon-diagnostic for braided/confined reaches")
        ax.set_xlabel("Rc / W")
        ax.set_ylabel("Partial Migration Effect (m)")
        ax.set_title("Curvature Ratio (Rc/W) Relationship")
        ax.grid(True, ls="--", alpha=0.4)
        ax.legend(fontsize=8)
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def plot_spatial_reach_residuals(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 7: Along-Reach Spatial Error Residuals."""
    tids = (exp_data or {}).get("Holdout_TransectIDs", [])
    obs = (exp_data or {}).get("Holdout_Observed_m", [])
    prd = (exp_data or {}).get("Holdout_Predicted_m", [])
    if not tids or len(tids) != len(obs) or len(obs) != len(prd):
        _render_unavailable_figure(out_path, "Along-Reach Holdout Spatial Residuals", "Data Unavailable\n(No holdout residual profile provided)")
        return
    plt = _get_pyplot()
    err = np.abs(np.asarray(prd, dtype=float) - np.asarray(obs, dtype=float))
    fig, ax = plt.subplots(figsize=(11, 4.8))
    try:
        ax.plot(tids, err, color="#2980b9", lw=1.2, label="Absolute Error (m)")
        ax.set_xlabel("Transect ID")
        ax.set_ylabel("Absolute Error (m)")
        ax.set_title("Along-Reach Holdout Absolute Prediction Error")
        ax.grid(True, ls="--", alpha=0.4)
        ax.legend()
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def plot_spatial_reach_ablation(out_path: str, exp_data: Optional[Dict[str, Any]] = None) -> None:
    """Figure 8: Spatio-Temporal CV / Spatial Context Ablation."""
    scenarios = (exp_data or {}).get("Part2_Spatial_Context_Ablation", [])
    if not scenarios:
        _render_unavailable_figure(out_path, "Spatio-Temporal Blocked CV / Reach Ablation", "Data Unavailable\n(No spatial CV or ablation data provided)")
        return
    plt = _get_pyplot()
    df_s = pd.DataFrame(scenarios)
    fig, ax = plt.subplots(figsize=(9.5, 5))
    try:
        ax.bar(range(len(df_s)), df_s["Centerline_RMSE_m"], color="#27ae60")
        ax.set_ylabel("Centerline RMSE (m)")
        ax.set_title("Spatial Context Reach Window Ablation")
        ax.grid(True, axis="y", ls="--", alpha=0.4)
        plt.tight_layout()
        fig.savefig(out_path, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)


def generate_all_model_insights(
    out_figures_dir: str,
    exp_json_path: Optional[str] = None,
    train_scores: Optional[Sequence[float]] = None,
    val_scores: Optional[Sequence[float]] = None,
    *,
    benchmark_df: Optional[pd.DataFrame] = None,
    forecast_result: Optional[Any] = None,
    transects_df: Optional[pd.DataFrame] = None,
    diagnostics_json_path: Optional[str] = None,
) -> Dict[str, str]:
    """Master driver: delegates directly to `river_analysis.reporting.generate_insight_plots`."""
    return generate_insight_plots(
        out_figures_dir=out_figures_dir,
        exp_json_path=exp_json_path,
        benchmark_df=benchmark_df,
        forecast_result=forecast_result,
        transects_df=transects_df,
        train_scores=train_scores,
        val_scores=val_scores,
        diagnostics_json_path=diagnostics_json_path,
    )


if __name__ == "__main__":
    test_out = os.path.join(_REPO_ROOT, "scratch", "figures")
    json_p = os.path.join(_REPO_ROOT, "scratch", "advanced_experiment_results.json")
    generate_all_model_insights(test_out, json_p if os.path.exists(json_p) else None)
