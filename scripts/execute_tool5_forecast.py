# -*- coding: utf-8 -*-
"""
Execution of Tool 5: River Channel Migration Forecaster on Stage 3 Transects
"""

import os
import sys
import arcpy

repo_root = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
sys.path.append(os.path.join(repo_root, "scripts"))

from RiverMigrationForecaster import run_river_migration_forecaster

gdb = os.path.join(repo_root, "Ganga.gdb")
arcpy.env.workspace = gdb
arcpy.env.overwriteOutput = True

in_transects = os.path.join(gdb, "Ganga_Morphometrics_Stage3")
in_intersects = os.path.join(gdb, "Ganga_Intersects_Stage3")
in_baseline = os.path.join(gdb, "Ganga_Baseline_Stage3")

out_banklines = os.path.join(gdb, "Ganga_Forecast_Banklines_Stage3")
out_centerlines = os.path.join(gdb, "Ganga_Forecast_Centerlines_Stage3")
out_polygons = os.path.join(gdb, "Ganga_Forecast_Polygons_Stage3")
out_hazard = os.path.join(gdb, "Ganga_Forecast_Hazard_Corridor_Stage3")
out_csv = os.path.join(repo_root, "outputs", "tables", "forecast_model_benchmark_metrics.csv")
out_fig_dir = os.path.join(repo_root, "outputs", "figures")

print("="*80)
print("RUNNING TOOL 5: RIVER MIGRATION FORECASTER")
print("="*80)

run_river_migration_forecaster(
    in_transects=in_transects,
    in_intersects=in_intersects,
    in_baseline=in_baseline,
    date_field="DSAS_date",
    forecast_horizons="2026;2030;2035",
    model_family="Gradient Boosting (HistGBR)",
    out_forecast_banklines=out_banklines,
    out_forecast_centerlines=out_centerlines,
    out_forecast_polygons=out_polygons,
    out_hazard_corridor=out_hazard,
    out_metrics_csv=out_csv,
    out_figures_dir=out_fig_dir
)

print("\nTOOL 5 EXECUTION COMPLETED SUCCESSFULLY!")
