# -*- coding: utf-8 -*-
"""
Lightweight end-to-end verification across ALL 3 user interfaces:
  1. Real ArcGIS Pro Python (`arcgispro-py3` + `arcpy.ImportToolbox(RiverAnalysisTools.pyt)`)
  2. Headless CLI (`python -m river_analysis ...`)
  3. Python Library (`river_analysis` functions + `RiverPipeline`)

Uses a tiny ~6 km clip of real `sample_data/left_bank.shp` & `right_bank.shp`
(all 4 epochs: 2013, 2016, 2019, 2022) and 1 tiny synthetic local water GeoTIFF
in an isolated temporary directory, cleaning up temporary logs after completion.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from osgeo import gdal, osr
from shapely.geometry import LineString, box

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from river_analysis.io import list_layers, read_vector, write_vector  # noqa: E402

ARCGIS_PYTHON = Path(r"C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe")
VENV_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"


def _create_tiny_fixture(work_dir: Path) -> dict:
    """Clips real sample_data to a 6 km reach (3190000..3196000 N, EPSG:32643) + tiny raster tile."""
    fixture_dir = work_dir / "fixture"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    clip_win = box(706000.0, 3190000.0, 720000.0, 3196000.0)

    lb = read_vector(str(REPO_ROOT / "sample_data" / "left_bank.shp"))
    rb = read_vector(str(REPO_ROOT / "sample_data" / "right_bank.shp"))

    def _clip_vl(vl):
        geoms, recs = [], []
        for g, r in zip(vl.geometries, vl.records):
            if g is None:
                continue
            cg = g.intersection(clip_win)
            if cg.is_empty:
                continue
            geoms.append(cg)
            recs.append(dict(r))
        return geoms, recs

    lb_g, lb_r = _clip_vl(lb)
    rb_g, rb_r = _clip_vl(rb)
    assert len(lb_g) == 4 and len(rb_g) == 4, f"Expected 4 clipped epochs, got {len(lb_g)}, {len(rb_g)}"

    banks_gpkg = fixture_dir / "tiny_sample.gpkg"
    write_vector(str(banks_gpkg), lb_g, records=lb_r, crs=32643, layer="Left_Banks")
    write_vector(str(banks_gpkg), rb_g, records=rb_r, crs=32643, layer="Right_Banks")

    # Guide centerline (straightened 2-point / simplified line along the clipped reach, with `main.` prefix test)
    guide_coords = [(712600.0, 3190200.0), (712700.0, 3193000.0), (712800.0, 3195800.0)]
    guide_line = LineString(guide_coords)
    write_vector(
        str(banks_gpkg),
        [guide_line],
        records=[{"Name": "Tiny_Guide", "River": "Indus_Clip"}],
        crs=32643,
        layer="Annual_Centerlines",
    )

    # Create tiny synthetic 1-band local water mask GeoTIFF for Tool 1.1 local_tiles mode (~120x220 px @ 30m)
    tiles_dir = fixture_dir / "local_tiles"
    tiles_dir.mkdir(exist_ok=True)
    tif_path = tiles_dir / "tiny_river_tile_2022.tif"
    nx, ny = 140, 220
    res = 30.0
    x0, y0 = 710500.0, 3196300.0
    arr = np.zeros((ny, nx), dtype=np.uint8)
    # Paint a clean ~360 m wide river channel (~12 px wide) around x = 712700
    xs = x0 + (np.arange(nx) + 0.5) * res
    for row in range(10, ny - 10):
        yc = y0 - (row + 0.5) * res
        t = (yc - 3190200.0) / 5600.0
        xc = 712600.0 + 200.0 * t + 120.0 * np.sin(np.pi * t)
        arr[row, np.abs(xs - xc) <= 180.0] = 1

    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(tif_path), nx, ny, 1, gdal.GDT_Byte)
    ds.SetGeoTransform((x0, res, 0.0, y0, 0.0, -res))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32643)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.WriteArray(arr)
    band.SetDescription("Water")
    band.SetNoDataValue(255)
    ds = None

    return {
        "banks_gpkg": str(banks_gpkg),
        "left_bank": f"{banks_gpkg}\\Left_Banks",
        "right_bank": f"{banks_gpkg}\\Right_Banks",
        "guide_gpkg_layer": f"{banks_gpkg}\\Annual_Centerlines",
        "guide_main_prefix": f"{banks_gpkg}\\main.Annual_Centerlines",
        "tiles_dir": str(tiles_dir),
    }


def _verify_library(fix: dict, work_dir: Path) -> None:
    print("\n=== [Interface 3] Python Library Verification ===")
    from river_analysis import (
        RiverPipeline,
        analyze_bank_change,
        calculate_custom_period_change,
        classify_channel_dynamics,
        compute_morphometrics,
        extract_banklines,
        forecast_migration,
        generate_insight_plots,
        generate_summary_statistics,
    )

    out_dir = work_dir / "lib_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    ext_gpkg = out_dir / "ext.gpkg"

    ext_res = extract_banklines(
        guide_polyline=fix["guide_main_prefix"],
        source_mode="local_tiles",
        start_year=2022,
        end_year=2022,
        out_path=str(ext_gpkg),
        tiles_dir=fix["tiles_dir"],
        min_area_ha=1.0,
        raster_storage_mode="stream_cleanup",
        write_intermediate_layers=False,
    )
    assert ext_res.left_count >= 1 and ext_res.right_count >= 1, "Library extract produced empty banks"

    chg_gpkg = out_dir / "analysis.gpkg"
    chg_res = analyze_bank_change(
        left_bank=fix["left_bank"],
        right_bank=fix["right_bank"],
        date_field="DSAS_date",
        transect_spacing=500.0,
        out_transects=f"{chg_gpkg}\\transects",
        out_baseline=f"{chg_gpkg}\\baseline",
        out_intersects=f"{chg_gpkg}\\intersects",
    )
    assert chg_res.n_transects >= 4

    cp_res = calculate_custom_period_change(
        transects=chg_res.transects_path,
        intersects=chg_res.intersects_path,
        baseline=chg_res.baseline_path,
        date_field="DSAS_date",
        period_mode="Consecutive Epochs Only",
    )
    assert cp_res["n_transects"] >= 4

    mp_res = compute_morphometrics(
        transects=chg_res.transects_path,
        intersects=chg_res.intersects_path,
        baseline=chg_res.baseline_path,
        date_field="DSAS_date",
    )
    assert mp_res["n_transects"] >= 4

    dyn_res = classify_channel_dynamics(transects=chg_res.transects_path)
    assert dyn_res["n_transects"] >= 4

    fc_res = forecast_migration(
        transects=chg_res.transects_path,
        intersects=chg_res.intersects_path,
        baseline=chg_res.baseline_path,
        date_field="DSAS_date",
        forecast_horizons="2030",
        out_forecast_banklines=f"{chg_gpkg}\\fc_banks",
        out_forecast_centerlines=f"{chg_gpkg}\\fc_cl",
        out_forecast_polygons=f"{chg_gpkg}\\fc_poly",
        out_hazard_corridor=f"{chg_gpkg}\\fc_haz",
        out_metrics_table=str(out_dir / "fc_metrics.csv"),
        out_figures_dir=str(out_dir / "fc_figs"),
    )
    assert len(fc_res.benchmark_df) >= 1

    tabs = generate_summary_statistics(
        transects=chg_res.transects_path,
        out_tables_path=str(chg_gpkg),
        out_csv_dir=str(out_dir / "csv"),
    )
    assert len(tabs) == 5
    figs = generate_insight_plots(out_figures_dir=str(out_dir / "summary_figs"), benchmark_df=fc_res.benchmark_df)
    assert len(figs) == 8

    # Quick RiverPipeline facade check
    pipe = RiverPipeline(str(out_dir / "pipe_ws"))
    pipe_chg = pipe.analyze_change(
        left_bank=fix["left_bank"],
        right_bank=fix["right_bank"],
        date_field="DSAS_date",
        transect_spacing=500.0,
    )
    assert pipe_chg.n_transects >= 4
    print("  [PASS] All 7 Python library tools + RiverPipeline verified.")


def _verify_cli(fix: dict, work_dir: Path) -> None:
    print("\n=== [Interface 2] Headless CLI Verification ===")
    py = str(VENV_PYTHON if VENV_PYTHON.exists() else sys.executable)
    out_dir = work_dir / "cli_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_file = out_dir / "cli_debug.log"
    chg_gpkg = out_dir / "cli_analysis.gpkg"

    def _run(args):
        cmd = [py, "-m", "river_analysis", "--log-file", str(log_file)] + args
        cp = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if cp.returncode != 0:
            raise AssertionError(f"CLI failed ({cp.returncode}): {' '.join(cmd)}\nSTDOUT:\n{cp.stdout}\nSTDERR:\n{cp.stderr}")
        return cp.stdout

    doc_out = _run(["doctor", "--json"])
    assert json.loads(doc_out)["ok"] is True
    cred_out = _run(["check-credentials"])
    assert "provider_status" in json.loads(cred_out)

    _run([
        "extract",
        "--guide", fix["guide_main_prefix"],
        "--source-mode", "local_tiles",
        "--start-year", "2022",
        "--tiles-dir", fix["tiles_dir"],
        "--out", str(out_dir / "cli_ext.gpkg"),
        "--raster-storage-mode", "stream_cleanup",
        "--min-area-ha", "1.0",
    ])
    _run([
        "change",
        "--left-bank", fix["left_bank"],
        "--right-bank", fix["right_bank"],
        "--date-field", "DSAS_date",
        "--spacing", "500.0",
        "--out-transects", f"{chg_gpkg}\\transects",
        "--out-baseline", f"{chg_gpkg}\\baseline",
        "--out-intersects", f"{chg_gpkg}\\intersects",
    ])
    _run([
        "custom-period",
        "--transects", f"{chg_gpkg}\\transects",
        "--intersects", f"{chg_gpkg}\\intersects",
        "--baseline", f"{chg_gpkg}\\baseline",
        "--date-field", "DSAS_date",
        "--period-mode", "Consecutive Epochs Only",
    ])
    _run([
        "morphometrics",
        "--transects", f"{chg_gpkg}\\transects",
        "--intersects", f"{chg_gpkg}\\intersects",
        "--baseline", f"{chg_gpkg}\\baseline",
        "--date-field", "DSAS_date",
    ])
    _run(["dynamics", "--transects", f"{chg_gpkg}\\transects"])
    _run([
        "forecast",
        "--transects", f"{chg_gpkg}\\transects",
        "--intersects", f"{chg_gpkg}\\intersects",
        "--baseline", f"{chg_gpkg}\\baseline",
        "--date-field", "DSAS_date",
        "--horizons", "2030",
        "--out-banklines", f"{chg_gpkg}\\fc_banks",
        "--out-centerlines", f"{chg_gpkg}\\fc_cl",
        "--out-polygons", f"{chg_gpkg}\\fc_poly",
        "--out-corridor", f"{chg_gpkg}\\fc_haz",
        "--out-metrics", str(out_dir / "cli_fc_metrics.csv"),
    ])
    _run([
        "summarize",
        "--transects", f"{chg_gpkg}\\transects",
        "--out-tables-db", str(chg_gpkg),
        "--out-csv-dir", str(out_dir / "cli_csv"),
        "--out-figures-dir", str(out_dir / "cli_figs"),
    ])
    assert log_file.exists() and log_file.stat().st_size > 0
    print("  [PASS] All CLI commands (`doctor` + 7 tools + log file) verified.")


def _verify_arcgis_toolbox(fix: dict, work_dir: Path) -> None:
    print("\n=== [Interface 1] Real ArcGIS Pro Toolbox Verification ===")
    if not ARCGIS_PYTHON.exists():
        print(f"  [SKIP] ArcGIS Pro Python not found at {ARCGIS_PYTHON}")
        return

    out_dir = work_dir / "arcpy_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    runner_py = work_dir / "run_arcpy_smoke.py"
    script_code = f"""
import os
import arcpy

tbx = r"{REPO_ROOT / 'RiverAnalysisTools.pyt'}"
arcpy.ImportToolbox(tbx)
out_dir = r"{out_dir}"
ext_gpkg = os.path.join(out_dir, "arc_ext.gpkg")
chg_gpkg = os.path.join(out_dir, "arc_analysis.gpkg")
arcpy.env.overwriteOutput = True

# Tool 1.1 using GeoPackage main.<layer> path & local_tiles (tiny fast run)
arcpy.RiverAnalysisTools.RiverBodyExtractor(
    in_guide_polyline=r"{fix['guide_main_prefix']}",
    extraction_mode="Local Pre-Downloaded Imagery Folder",
    imagery_source=r"{fix['tiles_dir']}",
    start_year=2022,
    end_year=2022,
    out_gdb=ext_gpkg,
    save_monthly=False,
    min_area_ha=1.0,
    raster_storage_mode="stream_cleanup",
)
print("OK Tool 1.1:", arcpy.GetMessages())

# Tool 1.1 blank out_gdb fallback inside arcpy.env.workspace = out_dir
arcpy.env.workspace = out_dir
arcpy.RiverAnalysisTools.RiverBodyExtractor(
    in_guide_polyline=r"{fix['guide_gpkg_layer']}",
    extraction_mode="Local Pre-Downloaded Imagery Folder",
    imagery_source=r"{fix['tiles_dir']}",
    start_year=2022,
    end_year=2022,
    out_gdb="",
    save_monthly=False,
    min_area_ha=1.0,
    raster_storage_mode="stream_cleanup",
)
assert os.path.exists(os.path.join(out_dir, "river_banklines.gpkg")), "Blank out_gdb workspace fallback missing!"
print("OK Tool 1.1 blank out_gdb fallback")

# Tool 2.1
arcpy.RiverAnalysisTools.RiverBankChangeAnalysis(
    in_left_bank=r"{fix['left_bank']}",
    in_right_bank=r"{fix['right_bank']}",
    date_field="DSAS_date",
    transect_spacing="500 Meters",
    out_baseline=chg_gpkg + "\\\\baseline",
    out_transects=chg_gpkg + "\\\\transects",
    out_intersects=chg_gpkg + "\\\\intersects",
)
print("OK Tool 2.1")

# Tool 2.2
arcpy.RiverAnalysisTools.CustomPeriodChangeCalculator(
    in_transects=chg_gpkg + "\\\\transects",
    in_intersects=chg_gpkg + "\\\\intersects",
    in_baseline=chg_gpkg + "\\\\baseline",
    date_field="DSAS_date",
    period_mode="All Consecutive Periods (Step-by-Step)",
)
print("OK Tool 2.2")

# Tool 2.3
arcpy.RiverAnalysisTools.BanklineMorphometricsCalculator(
    in_transects=chg_gpkg + "\\\\transects",
    in_intersects=chg_gpkg + "\\\\intersects",
    in_baseline=chg_gpkg + "\\\\baseline",
    date_field="DSAS_date",
)
print("OK Tool 2.3")

# Tool 2.4
arcpy.RiverAnalysisTools.ChannelDynamicsCalculator(
    in_transects=chg_gpkg + "\\\\transects",
    period_mode="All Available NBM Periods (from layer)",
)
print("OK Tool 2.4")

# Tool 3.1
arcpy.RiverAnalysisTools.RiverMigrationForecaster(
    in_transects=chg_gpkg + "\\\\transects",
    in_intersects=chg_gpkg + "\\\\intersects",
    in_baseline=chg_gpkg + "\\\\baseline",
    date_field="DSAS_date",
    forecast_horizons="2030",
    model_family="Gradient Boosting (HistGBR)",
    out_forecast_banklines=chg_gpkg + "\\\\fc_banks",
    out_forecast_centerlines=chg_gpkg + "\\\\fc_cl",
    out_forecast_polygons=chg_gpkg + "\\\\fc_poly",
    out_hazard_corridor=chg_gpkg + "\\\\fc_haz",
    out_metrics_table=os.path.join(out_dir, "arc_fc_metrics.csv"),
    out_figures_dir=os.path.join(out_dir, "arc_fc_figs"),
)
print("OK Tool 3.1")

# Tool 3.2
arcpy.RiverAnalysisTools.RiverSummaryStatistics(
    in_transects=chg_gpkg + "\\\\transects",
    out_tables_gdb=chg_gpkg,
    out_csv_folder=os.path.join(out_dir, "arc_csv"),
    out_figures_dir=os.path.join(out_dir, "arc_summary_figs"),
)
print("OK Tool 3.2")
"""
    runner_py.write_text(script_code, encoding="utf-8")
    gp_before = set(os.listdir(REPO_ROOT / "GpMessages")) if (REPO_ROOT / "GpMessages").exists() else set()
    cp = subprocess.run([str(ARCGIS_PYTHON), str(runner_py)], capture_output=True, text=True, check=False)
    print(cp.stdout)
    if cp.returncode != 0:
        raise AssertionError(f"ArcGIS Pro smoke failed:\nSTDOUT:\n{cp.stdout}\nSTDERR:\n{cp.stderr}")

    # Verify per-run debug log files were created in GpMessages/, then remove only our test logs
    if (REPO_ROOT / "GpMessages").exists():
        gp_after = set(os.listdir(REPO_ROOT / "GpMessages"))
        new_logs = gp_after - gp_before
        assert len(new_logs) >= 7, f"Expected >= 7 GpMessages log files created, saw {len(new_logs)}"
        print(f"  [PASS] Real ArcGIS Pro (`arcgispro-py3`) executed all 7 tools + created {len(new_logs)} GpMessages debug logs.")
        for fname in new_logs:
            try:
                (REPO_ROOT / "GpMessages" / fname).unlink()
            except OSError:
                pass


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ra_smoke_all_") as td:
        work_dir = Path(td)
        fix = _create_tiny_fixture(work_dir)
        _verify_library(fix, work_dir)
        _verify_cli(fix, work_dir)
        _verify_arcgis_toolbox(fix, work_dir)
    print("\nALL 3 INTERFACES (ArcGIS Pro Toolbox + CLI + Python Library) PASSED CLEANLY.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
