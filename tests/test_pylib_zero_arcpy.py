"""Comprehensive automated tests for the zero-ArcPy ``river_analysis`` library."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import List

import pytest
from click.testing import CliRunner
from shapely.geometry import LineString

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_PKG_DIR = REPO_ROOT / "src" / "river_analysis"
SAMPLE_LEFT = REPO_ROOT / "sample_data" / "left_bank.shp"
SAMPLE_RIGHT = REPO_ROOT / "sample_data" / "right_bank.shp"


# ---------------------------------------------------------------------------
# 1. Zero-ArcPy AST verification
# ---------------------------------------------------------------------------


def test_zero_arcpy_imports_ast() -> None:
    """Every module in src/river_analysis/ must contain zero arcpy imports."""
    py_files = sorted(SRC_PKG_DIR.rglob("*.py"))
    assert len(py_files) >= 15, f"Expected >= 15 package files, got {len(py_files)}"

    violations: List[str] = []
    for py_path in py_files:
        source = py_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "arcpy" or alias.name.startswith("arcpy."):
                        violations.append(f"{py_path.name}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "arcpy" or mod.startswith("arcpy."):
                    violations.append(f"{py_path.name}:{node.lineno} from {mod} import ...")
            elif isinstance(node, ast.Call):
                # Guard against __import__("arcpy") or importlib.import_module("arcpy")
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr
                if func_name in ("__import__", "import_module") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        if arg0.value == "arcpy" or arg0.value.startswith("arcpy."):
                            violations.append(
                                f"{py_path.name}:{node.lineno} dynamic {func_name}({arg0.value!r})"
                            )

    assert not violations, f"Found forbidden arcpy imports: {violations}"


# ---------------------------------------------------------------------------
# 2. Credentials precedence, validation & redaction
# ---------------------------------------------------------------------------


def test_credentials_precedence_and_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from river_analysis.credentials import CredentialsConfig

    # Clear provider env vars so test is deterministic
    for env_key in (
        "CDSE_CLIENT_ID",
        "CDSE_CLIENT_SECRET",
        "CDSE_USERNAME",
        "CDSE_PASSWORD",
        "USGS_USERNAME",
        "USGS_TOKEN",
        "USGS_PASSWORD",
        "PC_SDK_SUBSCRIPTION_KEY",
        "GEE_PROJECT",
        "GEE_SERVICE_ACCOUNT",
        "GEE_KEY_FILE",
        "RIVER_ANALYSIS_CREDS",
    ):
        monkeypatch.delenv(env_key, raising=False)

    # Create lower-priority default config and explicit JSON config
    fake_home = tmp_path / "home"
    default_cfg_dir = fake_home / ".config" / "river_analysis"
    default_cfg_dir.mkdir(parents=True)
    (default_cfg_dir / "api_credentials.json").write_text(
        json.dumps(
            {
                "cdse": {"client_id": "home-id", "client_secret": "home-secret-value"},
                "usgs": {"username": "home-usgs", "token": "home-token-value"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    explicit_json = tmp_path / "creds.json"
    explicit_json.write_text(
        json.dumps(
            {
                "cdse_client_id": "json-id",
                "cdse_client_secret": "json-secret-value",
                "pc_subscription_key": "json-pc-secret-key",
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("CDSE_CLIENT_ID", "env-id")
    monkeypatch.setenv("USGS_TOKEN", "env-usgs-secret-token")

    creds = CredentialsConfig.resolve(
        cdse_client_id="explicit-id",
        credentials_file=str(explicit_json),
    )

    # Precedence checks: explicit > env > explicit JSON > ~/.config
    assert creds.cdse_client_id == "explicit-id"
    assert creds.cdse_client_secret == "json-secret-value"
    assert creds.usgs_username == "home-usgs"
    assert creds.usgs_token == "env-usgs-secret-token"
    assert creds.pc_subscription_key == "json-pc-secret-key"

    # Redaction checks
    rep = repr(creds)
    redacted = creds.redacted_dict()
    for secret in ("json-secret-value", "env-usgs-secret-token", "json-pc-secret-key"):
        assert secret not in rep
        assert secret not in json.dumps(redacted)
    assert redacted["cdse_client_secret"] == "***REDACTED***"
    assert redacted["usgs_token"] == "***REDACTED***"
    assert redacted["pc_subscription_key"] == "***REDACTED***"

    # Validation checks
    creds.validate_for_provider("cdse")
    creds.validate_for_provider("usgs")
    creds.validate_for_provider("planetary_computer")
    with pytest.raises(ValueError, match="GEE"):
        creds.validate_for_provider("gee")


# ---------------------------------------------------------------------------
# 3. Helpers & pure-Python datum / config / CRS utilities
# ---------------------------------------------------------------------------


def test_config_crs_tiling_and_io_helpers() -> None:
    import inspect
    from river_analysis._tiling import generate_corridor_tiles
    from river_analysis.config import RiverConfig, load_river_config
    from river_analysis.crs import DynamicUTMTransformer
    from river_analysis.extraction import extract_banklines
    from river_analysis.io import parse_date_value, parse_linear_unit

    sig = inspect.signature(extract_banklines)
    assert sig.parameters["use_dem_barrier"].default is False
    assert sig.parameters["out_polygon"].default == "Annual_River_Polygons"
    with pytest.raises(ValueError, match="archived"):
        extract_banklines(guide_polyline="dummy.shp", source_mode="gee")

    cfg_path = REPO_ROOT / "rivers" / "brahmaputra_jamuna" / "config.yaml"
    if cfg_path.exists():
        cfg = load_river_config(str(cfg_path))
        assert isinstance(cfg, RiverConfig)
        assert cfg.river.id == "brahmaputra_jamuna"
        tiles = generate_corridor_tiles(cfg, tile_length_km=150.0, overlap_km=15.0)
        assert len(tiles) == 7

    utm = DynamicUTMTransformer("EPSG:4326")
    assert utm.get_zone_and_epsg(75.0, 30.0) == (43, 32643)

    assert abs(parse_linear_unit("250 Meters") - 250.0) < 1e-9
    assert abs(parse_linear_unit("0.5 Kilometers") - 500.0) < 1e-9
    dt = parse_date_value("26/11/2013")
    assert dt is not None and dt.year == 2013 and dt.month == 11 and dt.day == 26


# ---------------------------------------------------------------------------
# 4. End-to-End Tools 1 -> 2 -> 3 -> 4 -> 5 -> 6 on sample_data (GPKG & GDB)
# ---------------------------------------------------------------------------


def _assert_non_crossing(transects_geoms: List[LineString]) -> None:
    """Verify no two transect geometries strictly cross each other."""
    n = len(transects_geoms)
    for i in range(n):
        gi = transects_geoms[i]
        for j in range(i + 1, n):
            gj = transects_geoms[j]
            assert not gi.crosses(gj), f"Transects {i} and {j} cross!"


@pytest.mark.parametrize("ext", [".gpkg", ".gdb"])
def test_end_to_end_tools_1_to_6(tmp_path: Path, ext: str) -> None:
    assert SAMPLE_LEFT.exists() and SAMPLE_RIGHT.exists()

    from river_analysis import (
        analyze_bank_change,
        calculate_custom_period_change,
        classify_channel_dynamics,
        compute_morphometrics,
        forecast_migration,
        generate_insight_plots,
        generate_summary_statistics,
    )
    from river_analysis.io import list_layers, read_vector
    from river_analysis.morphometrics import MORPHOMETRIC_FIELDS

    store_path = tmp_path / f"sample_river{ext}"
    out_tables_store = tmp_path / f"sample_tables{ext}"
    fc_store = tmp_path / f"sample_forecast{ext}"
    csv_dir = tmp_path / f"csv_{ext.lstrip('.')}"
    fig_dir = tmp_path / f"figs_{ext.lstrip('.')}"
    metrics_csv = tmp_path / f"benchmark_{ext.lstrip('.')}.csv"

    # Tool 1: Bank Change & DSAS Rates (500 m spacing keeps sample test crisp & fast)
    change_res = analyze_bank_change(
        left_bank=SAMPLE_LEFT,
        right_bank=SAMPLE_RIGHT,
        date_field="DSAS_date",
        transect_spacing=500.0,
        out_transects=store_path,
        out_baseline=store_path,
        out_intersects=store_path,
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )
    assert change_res.n_transects > 10
    assert change_res.years == [2013, 2016, 2019, 2022]

    t_layer = read_vector(store_path, layer="Transects")
    _assert_non_crossing(t_layer.geometries)
    t_df = t_layer.to_dataframe(include_geometry=False)
    for required_col in (
        "NBM_2013_2022_L_m",
        "NBM_2013_2022_R_m",
        "EPR_L_m_yr",
        "EPR_R_m_yr",
        "LRR_L_m_yr",
        "LRR_R_m_yr",
        "WLR_L_m_yr",
        "WLR_R_m_yr",
        "Mean_Width_m",
    ):
        assert required_col in t_df.columns
    for yr in (2013, 2016, 2019, 2022):
        assert f"Width_{yr}_m" in t_df.columns

    # Tool 2: Custom Pairwise Periods
    cp_res = calculate_custom_period_change(
        transects=store_path,
        intersects=store_path,
        baseline=store_path,
        date_field="DSAS_date",
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert ("2013-11-26", "2022-10-15") in cp_res["periods"]
    t_df2 = read_vector(store_path, layer="Transects").to_dataframe(include_geometry=False)
    assert "NBM_2013_2022_L_m" in t_df2.columns
    assert "EPR_2013_2022_R_m_yr" in t_df2.columns

    # Tool 3: All 29 Morphometric Fields
    m_res = compute_morphometrics(
        transects=store_path,
        intersects=store_path,
        baseline=store_path,
        date_field="DSAS_date",
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert len(m_res["fields_populated"]) == 29
    t_df3 = read_vector(store_path, layer="Transects").to_dataframe(include_geometry=False)
    for field_name, _, _ in MORPHOMETRIC_FIELDS:
        assert field_name in t_df3.columns

    # Tool 4: Channel Dynamics Classification
    d_res = classify_channel_dynamics(
        transects=store_path,
        transects_layer="Transects",
    )
    assert d_res["periods"]
    t_df4 = read_vector(store_path, layer="Transects").to_dataframe(include_geometry=False)
    assert any(c.startswith("Fluvial_Regime_") for c in t_df4.columns)
    assert any(c.startswith("Stability_Hazard_") for c in t_df4.columns)
    assert any(c.startswith("Planform_Mech_") for c in t_df4.columns)

    # Tool 5: ML Forecasting + 6-Model Benchmark + 0 Bank Inversions
    fc_res = forecast_migration(
        transects=store_path,
        intersects=store_path,
        baseline=store_path,
        date_field="DSAS_date",
        forecast_horizons="2026;2030",
        model_family="Gradient Boosting (HistGBR)",
        out_forecast_banklines=fc_store,
        out_forecast_centerlines=fc_store,
        out_forecast_polygons=fc_store,
        out_hazard_corridor=fc_store,
        out_metrics_table=metrics_csv,
        out_figures_dir=fig_dir,
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert metrics_csv.exists()
    assert set(fc_res.benchmark_df["Model"].tolist()) == {
        "Persistence (Velocity Extrapolation)",
        "Ridge Regression",
        "Random Forest",
        "Gradient Boosting (HistGBR)",
        "Kinematic Kalman Filter (KF)",
        "Multi-Layer Perceptron (MLP)",
    }
    assert fc_res.horizons == [2026, 2030]
    assert (fc_res.horizon_summary_df["Mean_Width_m"] > 0).all()
    for yr, f_dict in fc_res.forecast_outputs.items():
        assert (f_dict["w_future"] > 0).all(), f"Bank inversion detected for horizon {yr}"
        assert f_dict["poly_geom"].is_valid

    fc_layers = set(list_layers(fc_store))
    assert "Forecast_Banklines" in fc_layers
    assert "Forecast_Centerlines" in fc_layers
    assert "Forecast_River_Polygons" in fc_layers
    assert "Forecast_Uncertainty_Corridors" in fc_layers
    assert "MultiTier_Risk_Zoning_2030" in fc_layers

    # Tool 6a: Dynamic Summary Statistics (5 tables, no hardcoded 2000_2024 on 2013..2022 data)
    tables = generate_summary_statistics(
        transects=store_path,
        out_tables_path=out_tables_store,
        out_csv_dir=csv_dir,
        transects_layer="Transects",
        forecast_result=fc_res,
    )
    expected_keys = {
        "rates_widths",
        "morphometrics",
        "regimes_hazards",
        "forecast",
        "executive",
    }
    expected_csvs = [
        "Summary_Stats_Historical_Rates_and_Widths.csv",
        "Summary_Stats_Morphometrics_Kinematics.csv",
        "Summary_Stats_Regimes_and_Hazards.csv",
        "Summary_Stats_Forecast_Projections.csv",
        "Master_Executive_Summary_Statistics.csv",
    ]
    assert set(tables.keys()) == expected_keys
    for key in expected_keys:
        assert not tables[key].empty
    for csv_name in expected_csvs:
        assert (csv_dir / csv_name).exists(), f"Missing {csv_name}"
    assert "2000_2024" not in json.dumps(tables["executive"].to_dict())

    # Tool 6b: 8 Insight Plots
    figs = generate_insight_plots(
        out_figures_dir=fig_dir,
        benchmark_df=fc_res.benchmark_df,
        forecast_result=fc_res,
        transects_df=t_df4,
    )
    assert len(figs) == 8
    for png_path in figs.values():
        p = Path(png_path)
        assert p.exists() and p.stat().st_size > 1000


def test_river_pipeline_facade_and_strict_causal(tmp_path: Path) -> None:
    from river_analysis import RiverPipeline

    pipe = RiverPipeline(workspace_dir=tmp_path / "pipe_run", output_format="gpkg")
    out = pipe.run_post_extraction_suite(
        left_bank=SAMPLE_LEFT,
        right_bank=SAMPLE_RIGHT,
        date_field="DSAS_date",
        transect_spacing=600.0,
        forecast_horizons="2026;2030",
        strict_causal_features=True,
    )
    assert out["change"].n_transects > 10
    assert len(out["reporting"]["figures"]) == 8
    assert len(out["reporting"]["tables"]) == 5


# ---------------------------------------------------------------------------
# 5. Unified Click CLI tests
# ---------------------------------------------------------------------------


def test_cli_help_and_commands(tmp_path: Path) -> None:
    from river_analysis.cli import main

    runner = CliRunner()
    res = runner.invoke(main, ["--help"])
    assert res.exit_code == 0, res.output

    assert "datum" not in res.output.split("Commands:")[-1]
    subcommands = [
        "extract",
        "change",
        "custom-period",
        "morphometrics",
        "dynamics",
        "forecast",
        "summarize",
        "check-credentials",
    ]
    for sub in subcommands:
        sub_res = runner.invoke(main, [sub, "--help"])
        assert sub_res.exit_code == 0, f"{sub} --help failed: {sub_res.output}"

    cred_res = runner.invoke(main, ["check-credentials"])
    assert cred_res.exit_code == 0
    assert "cdse" in cred_res.output

    gpkg = tmp_path / "cli_run.gpkg"
    c1 = runner.invoke(
        main,
        [
            "change",
            "--left-bank",
            str(SAMPLE_LEFT),
            "--right-bank",
            str(SAMPLE_RIGHT),
            "--date-field",
            "DSAS_date",
            "--spacing",
            "600",
            "--out-transects",
            f"{gpkg}/Transects",
            "--out-baseline",
            f"{gpkg}/Baseline",
            "--out-intersects",
            f"{gpkg}/Intersects",
        ],
    )
    assert c1.exit_code == 0, c1.output
    assert gpkg.exists()

    c2 = runner.invoke(
        main,
        [
            "morphometrics",
            "--transects",
            f"{gpkg}/Transects",
            "--intersects",
            f"{gpkg}/Intersects",
            "--baseline",
            f"{gpkg}/Baseline",
            "--date-field",
            "DSAS_date",
        ],
    )
    assert c2.exit_code == 0, c2.output

    c3 = runner.invoke(main, ["dynamics", "--transects", f"{gpkg}/Transects"])
    assert c3.exit_code == 0, c3.output

    csv_dir = tmp_path / "cli_csv"
    fig_dir = tmp_path / "cli_figs"
    c4 = runner.invoke(
        main,
        [
            "summarize",
            "--transects",
            f"{gpkg}/Transects",
            "--out-tables-db",
            str(gpkg),
            "--out-csv-dir",
            str(csv_dir),
            "--out-figures-dir",
            str(fig_dir),
        ],
    )
    assert c4.exit_code == 0, c4.output
    assert (csv_dir / "Master_Executive_Summary_Statistics.csv").exists()
    assert len(list(fig_dir.glob("*.png"))) == 8
