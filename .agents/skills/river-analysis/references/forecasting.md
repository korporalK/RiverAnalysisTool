# Part 3 — Migration Forecasting & Summary Reporting (Tools 3.1–3.2)

## Tool 3.1 — River Channel Migration Forecaster (`forecast`)

CLI: `river-analysis forecast` | Python: `river_analysis.forecast_migration(...)` | ArcGIS Pro: `3.1 River Channel Migration Forecaster`

Benchmarks 6 hindcast models via spatio-temporal blocked cross-validation (contiguous reach blocks + spatial buffer gap + rolling-origin temporal splits) and projects multi-horizon banklines, centerlines, channel polygons, and 95% CI uncertainty/hazard corridors.

### Model Families (`--model` / `model_family`)

- `Gradient Boosting (HistGBR)` *(default)*
- `Persistence`
- `Ridge Regression`
- `Random Forest`
- `Kinematic Kalman Filter (KF)`
- `Multi-Layer Perceptron (MLP)`
- Optional extended models (Python `include_extended_models=True`): `Conformal Quantile (CQR)`, `EKF-Hybrid (KF + HistGBR)`

### CLI Flags & Python `forecast_migration()` Parameters

| CLI Flag | Python kwarg | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `--transects` *(req)* | `transects` | — | Enriched transects layer (Part 2) |
| `--intersects` *(req)* | `intersects` | — | Intersection points layer (Tool 2.1) |
| `--baseline` | `baseline` | `None` | Baseline layer |
| `--date-field` | `date_field` | `DSAS_date` | Date field in `intersects` |
| `--horizons` | `forecast_horizons` | `2026;2030;2035;2040;2050` | Semicolon-separated target years (or list of ints in Python) |
| `--model` | `model_family` | `Gradient Boosting (HistGBR)` | Model used to generate future projections |
| `--out-banklines` | `out_forecast_banklines` | `None` | Output forecast banklines vector path |
| `--out-centerlines` | `out_forecast_centerlines` | `None` | Output forecast centerlines vector path |
| `--out-polygons` | `out_forecast_polygons` | `None` | Output forecast channel polygons vector path |
| `--out-corridor` | `out_hazard_corridor` | `None` | Output 95% CI hazard corridors vector path |
| `--out-metrics` | `out_metrics_table` | `None` | Output benchmark metrics table (`.csv`, `.gpkg/layer`, or `.gdb/layer`) |
| `--out-figures-dir` | `out_figures_dir` | `None` | Optional directory for model/geomorphic insight PNGs |
| `--uncertainty-method` | `uncertainty_method` | `cqr` | `cqr` (Conformalized Quantile Regression), `ekf_hybrid`, or `empirical` |
| `--spatial-cv-folds` | `spatial_cv_folds` | `5` | Contiguous reach blocks for spatio-temporal CV |
| `--sample-weight-mode` | `sample_weight_mode` | `inverse_dt_overlap` | `inverse_dt_overlap`, `inverse_dt`, or `uniform` |
| `--min-width-m` / `--min-width-ratio` | `min_width_m` / `min_width_ratio` | `None` / `0.10` | Minimum channel width floor (auto-scaled to `min_width_ratio * P5(W)` when omitted) |
| `--use-log-width` / `--no-log-width` | `use_log_width` | `True` | Model width evolution in log-ratio space (`Delta ln W`) to guarantee positive widths |
| `--strict-causal-features` / `--no-strict-causal-features` | `strict_causal_features` | `True` | Compute historical morphometrics strictly causally (`<= t1`); alias `--strict-causal` |

```bash
river-analysis forecast \
  --transects outputs/river.gpkg/transects \
  --intersects outputs/river.gpkg/intersects \
  --baseline outputs/river.gpkg/baseline \
  --horizons "2028;2035;2050" \
  --out-banklines outputs/river.gpkg/Forecast_Banklines \
  --out-centerlines outputs/river.gpkg/Forecast_Centerlines \
  --out-polygons outputs/river.gpkg/Forecast_River_Polygons \
  --out-corridor outputs/river.gpkg/Forecast_Uncertainty_Corridors \
  --out-metrics outputs/benchmark_metrics.csv \
  --out-figures-dir outputs/figures
```

## Tool 3.2 — Summary Statistics & Visual Insights (`summarize`)

CLI: `river-analysis summarize` | Python: `generate_summary_statistics(...)` + `generate_insight_plots(...)` | ArcGIS Pro: `3.2 Summary Statistics & Visual Insights`

| CLI Flag | Python kwarg | Purpose |
| :--- | :--- | :--- |
| `--transects` *(req)* | `transects` | Enriched transects layer |
| `--out-tables-db` | `out_tables_path` | Optional `.gpkg` or `.gdb` container for summary tables |
| `--out-csv-dir` | `out_csv_dir` | Optional directory for CSV summary tables |
| `--out-figures-dir` | `out_figures_dir` | Optional directory for 8 300-DPI PNG figures |

### 5 Summary Tables Generated

1. `Summary_Stats_Historical_Rates_and_Widths` (`rates_widths`)
2. `Summary_Stats_Morphometrics_Kinematics` (`morphometrics`)
3. `Summary_Stats_Regimes_and_Hazards` (`regimes_hazards`)
4. `Summary_Stats_Forecast_Projections` (`forecast`)
5. `Master_Executive_Summary_Statistics` (`executive`)

### 8 Insight Figures Generated (300 DPI PNG)

1. `01_model_training_loss_curves.png`
2. `02_model_comparative_benchmark.png`
3. `03_observed_vs_predicted_regression.png`
4. `04_multi_horizon_error_scaling_profile.png`
5. `05_xai_feature_importance_ranking.png`
6. `06_hickin_nanson_fluid_dynamics_discovery.png`
7. `07_spatial_reach_error_distribution.png`
8. `08_spatial_context_reach_ablation.png`

> Pass `forecast_result=fc` in Python (or run `--out-figures-dir` from `forecast`) to populate ML diagnostic panels; omitted diagnostics render an explicit `Data Unavailable` panel rather than synthetic data.
