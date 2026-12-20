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

    # Tool 1: Bank Change & Migration Rates (500 m spacing keeps sample test crisp & fast)
    change_res = analyze_bank_change(
        left_bank=SAMPLE_LEFT,
        right_bank=SAMPLE_RIGHT,
        date_field="Date",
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
        date_field="Date",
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
        date_field="Date",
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
        date_field="Date",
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
        "Zero-Change Persistence",
        "Velocity Extrapolation (1-Step)",
        "CMZ Historical Envelope (HMZ)",
        "Ridge Regression",
        "Random Forest",
        "Gradient Boosting (HistGBR)",
        "Kinematic Kalman Filter (KF)",
        "Multi-Layer Perceptron (MLP)",
    }
    assert "Skill_Score_vs_ZeroChange" in fc_res.benchmark_df.columns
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
        date_field="Date",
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
    assert "Part 1" in res.output and "Part 2" in res.output and "Part 3" in res.output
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
        if sub == "forecast":
            assert "--min-width-m" in sub_res.output
            assert "--strict-causal-features" in sub_res.output
        if sub == "extract":
            assert "--raster-storage-mode" in sub_res.output
            assert "--corridor-chunk-km" in sub_res.output
            assert "--early-stop-coverage-pct" in sub_res.output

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
            "Date",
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
            "Date",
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


# ---------------------------------------------------------------------------
# 6. V1.2 Scientific Bugfix Unit Tests
# ---------------------------------------------------------------------------


def test_stac_ingest_v12_boa_resampling_and_otsu() -> None:
    """Verify BOA -0.1 double-subtraction guard, NearestNeighbour mask resampling, and water-seeded Otsu."""
    import numpy as np
    from osgeo import gdal
    from river_analysis._stac_ingest import (
        GridSpec,
        _resample_alg_for_band,
        compute_water_seeded_otsu_mask,
        harmonize_s2_reflectance,
    )

    dn = np.array([[0, 500, 2500, 12000]], dtype=np.uint16)
    already_applied = harmonize_s2_reflectance(
        dn,
        asset_meta={"raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
        feat_props={"earthsearch:boa_offset_applied": True, "s2:processing_baseline": "04.00"},
        dt_str="2023-10-20",
    )
    assert np.isnan(already_applied[0, 0])
    assert np.isclose(already_applied[0, 1], 0.05, atol=1e-6)
    assert np.isclose(already_applied[0, 2], 0.25, atol=1e-6)

    unharmonized = harmonize_s2_reflectance(
        dn,
        asset_meta={"raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
        feat_props={"earthsearch:boa_offset_applied": False, "s2:processing_baseline": "04.00"},
        dt_str="2023-10-20",
    )
    assert np.isclose(unharmonized[0, 1], 0.0001, atol=1e-6)
    assert np.isclose(unharmonized[0, 2], 0.15, atol=1e-6)

    scaled_floats = np.array([[0.0, 0.05, 0.25]], dtype=np.float32)
    res_scaled = harmonize_s2_reflectance(
        scaled_floats,
        asset_meta={"raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
        feat_props={"earthsearch:boa_offset_applied": False, "s2:processing_baseline": "04.00"},
    )
    assert np.isnan(res_scaled[0, 0])
    assert np.isclose(res_scaled[0, 1], 0.05, atol=1e-6)
    assert np.isclose(res_scaled[0, 2], 0.25, atol=1e-6)

    for cat_band in ("scl", "qa_pixel", "water", "dw_label"):
        assert _resample_alg_for_band(cat_band) == gdal.GRA_NearestNeighbour
    assert _resample_alg_for_band("green", is_categorical=False) == gdal.GRA_Bilinear
    assert _resample_alg_for_band("green", is_categorical=True) == gdal.GRA_NearestNeighbour

    h, w = 60, 60
    grid = GridSpec(crs_epsg=32644, gt=(250000.0, 10.0, 0.0, 3330600.0, 0.0, -10.0), width=w, height=h, res_m=10.0)
    mndwi = np.full((h, w), -0.25, dtype=np.float32)
    ndvi = np.full((h, w), 0.45, dtype=np.float32)
    b11 = np.full((h, w), 0.22, dtype=np.float32)
    n_obs = np.full((h, w), 3, dtype=np.int16)
    mndwi[:, 22:38] = 0.45
    ndvi[:, 22:38] = -0.15
    b11[:, 22:38] = 0.03

    water, t_raw, t_used = compute_water_seeded_otsu_mask(mndwi, ndvi, b11, n_obs, grid=grid)
    assert -0.08 <= t_used <= 0.15
    assert np.all(water[:, 22:38] == 1)
    assert np.all(water[:, :18] == 0)


def test_v12_wlr_se_units() -> None:
    """Verify WLR_SE matches OLS stderr in m/yr when uncertainties are uniform (no sigma inflation)."""
    import datetime
    from scipy.stats import linregress
    from shapely.geometry import Point
    from river_analysis.change import _compute_bank_rates

    baseline = LineString([(0.0, 0.0), (0.0, 1000.0)])
    dates = [datetime.date(2014, 1, 1), datetime.date(2016, 1, 1), datetime.date(2018, 1, 1), datetime.date(2020, 1, 1)]
    dists = [100.0, 125.0, 130.0, 165.0]
    intersections = [
        {"date": d, "point": Point(dist, 500.0), "uncy": 10.0}
        for d, dist in zip(dates, dists)
    ]
    res = _compute_bank_rates(intersections, "R", baseline, "NBM_2014_2020_R_m")
    ols = linregress([d.toordinal() for d in dates], dists)
    assert abs(res["WLR_R_SE"] - ols.stderr * 365.25) < 1e-9

    # Scaling all uncertainties by a constant must leave WLR_SE invariant
    intersections_scaled = [
        {"date": d, "point": Point(dist, 500.0), "uncy": 50.0}
        for d, dist in zip(dates, dists)
    ]
    res_scaled = _compute_bank_rates(intersections_scaled, "R", baseline, "NBM_2014_2020_R_m")
    assert abs(res_scaled["WLR_R_SE"] - res["WLR_R_SE"]) < 1e-9


def test_v12_morphometrics_asymmetry_2epoch_accel_and_mercator_warning(tmp_path: Path) -> None:
    """Verify fixed Asymmetry_Ratio, NaN/None 2-epoch Accel_C_m_yr2, and EPSG:3857 warning."""
    import numpy as np
    from shapely.geometry import Point
    from river_analysis.io import read_vector, write_vector
    from river_analysis.morphometrics import compute_morphometrics

    t_geoms = [LineString([(0.0, i * 100.0), (300.0, i * 100.0)]) for i in range(1, 5)]
    t_recs = [{"TransectID": i} for i in range(1, 5)]
    t_gpkg = tmp_path / "t_utm.gpkg"
    write_vector(t_gpkg, t_geoms, t_recs, crs="EPSG:32644", layer="Transects")

    # 2 epochs (2018 & 2022):
    # TID 1: pure lateral shift left +20m (p_left: 120->140, p_right: 20->40) -> Asymmetry_Ratio == +1.0
    # TID 2: pure symmetrical widening (p_left: 120->140, p_right: 20->0) -> Asymmetry_Ratio == 0.0
    i_geoms = []
    i_recs = []
    for tid in range(1, 5):
        y = tid * 100.0
        if tid == 2:
            coords = [(2018, "Left", 120.0), (2018, "Right", 20.0), (2022, "Left", 140.0), (2022, "Right", 0.0)]
        else:
            coords = [(2018, "Left", 120.0), (2018, "Right", 20.0), (2022, "Left", 140.0), (2022, "Right", 40.0)]
        for yr, side, x in coords:
            i_geoms.append(Point(x, y))
            i_recs.append({"TransectID": tid, "Bank_Side": side, "Date": f"{yr}-10-15", "Uncy_m": 3.0})
    write_vector(t_gpkg, i_geoms, i_recs, crs="EPSG:32644", layer="Intersects")

    res = compute_morphometrics(
        transects=t_gpkg,
        intersects=t_gpkg,
        date_field="Date",
        transects_layer="Transects",
        intersects_layer="Intersects",
    )
    assert np.all(np.isnan(res["accel"]))
    df = read_vector(t_gpkg, layer="Transects").to_dataframe(include_geometry=False).sort_values("TransectID")
    assert df["Accel_C_m_yr2"].isna().all()
    asym_vals = df["Asymmetry_Ratio"].to_numpy()
    assert asym_vals[0] > 0.99
    assert abs(asym_vals[1]) < 1e-3

    # EPSG:3857 Web Mercator warning check
    t_3857 = tmp_path / "t_3857.gpkg"
    t_geoms_wm = [LineString([(8500000.0, 3000000.0 + i * 100.0), (8500500.0, 3000000.0 + i * 100.0)]) for i in range(1, 5)]
    write_vector(t_3857, t_geoms_wm, t_recs, crs="EPSG:3857", layer="Transects")
    i_geoms_wm = []
    i_recs_wm = []
    for tid in range(1, 5):
        y = 3000000.0 + tid * 100.0
        for yr, side, dx in ((2018, "Left", 120.0), (2018, "Right", 20.0), (2022, "Left", 140.0), (2022, "Right", 40.0)):
            i_geoms_wm.append(Point(8500000.0 + dx, y))
            i_recs_wm.append({"TransectID": tid, "Bank_Side": side, "Date": f"{yr}-10-15", "Uncy_m": 3.0})
    write_vector(t_3857, i_geoms_wm, i_recs_wm, crs="EPSG:3857", layer="Intersects")

    with pytest.warns(UserWarning, match="3857"):
        res_wm = compute_morphometrics(
            transects=t_3857,
            intersects=t_3857,
            date_field="Date",
            transects_layer="Transects",
            intersects_layer="Intersects",
        )
    df_wm = res_wm["records_df"]
    if res_wm.get("reprojected_from_3857"):
        # True local UTM point scale factor k is within ~0.2% of 1.0 (e.g. 0.999828 in EPSG:32643)
        assert ((df_wm["Scale_Correction_k"] - 1.0).abs() < 1e-2).all()
        assert res_wm["pre_reprojection_scale_k"] < 1.0
    else:
        assert (df_wm["Scale_Correction_k"] < 1.0).all()


def test_v12_kalman_min_width_and_forecast_insight_plots(tmp_path: Path) -> None:
    """Verify KF avoids double-counting measurements[1], configurable min_width_m, and ForecastResult insight plots."""
    import math
    import numpy as np
    from river_analysis.change import analyze_bank_change
    from river_analysis.forecasting import KinematicKalmanFilter, forecast_migration
    from river_analysis.io import read_vector, write_vector

    kf = KinematicKalmanFilter(q_var=4.0, r_var=400.0)
    pos, vel, std = kf.filter_and_forecast([2016.0, 2020.0], [100.0, 140.0], forecast_dt=4.0)
    assert abs(pos - 180.0) < 1e-9
    assert abs(vel - 10.0) < 1e-9
    # Verify P at t=2020 was not shrunk by assimilating measurements[1] twice
    dt0 = 4.0
    p0 = np.diag([400.0, max(50.0, 2.0 * 400.0 / (dt0 * dt0))])
    f_fore = np.array([[1.0, 4.0], [0.0, 1.0]])
    q_fore = 4.0 * np.array([[4.0 ** 3 / 3.0, 4.0 ** 2 / 2.0], [4.0 ** 2 / 2.0, 4.0]])
    expected_std = math.sqrt((f_fore @ p0 @ f_fore.T + q_fore)[0, 0])
    assert abs(std - expected_std) < 1e-9

    # Narrow 25m synthetic river across 3 epochs to test min_width_m < 100.0 & ForecastResult plots
    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    ys = np.linspace(0.0, 1000.0, 11)
    for yr, shift in ((2016, 0.0), (2019, 6.0), (2022, 12.0)):
        dt_str = f"15/10/{yr}"
        rb_geoms.append(LineString([(500.0 + shift, float(y)) for y in ys]))
        rb_recs.append({"Date": dt_str, "Uncy_m": 3.0})
        lb_geoms.append(LineString([(525.0 + shift, float(y)) for y in ys]))
        lb_recs.append({"Date": dt_str, "Uncy_m": 3.0})

    lb_path = tmp_path / "narrow_lb.gpkg"
    rb_path = tmp_path / "narrow_rb.gpkg"
    write_vector(lb_path, lb_geoms, lb_recs, crs="EPSG:32644", layer="LB")
    write_vector(rb_path, rb_geoms, rb_recs, crs="EPSG:32644", layer="RB")

    store = tmp_path / "narrow_run.gpkg"
    analyze_bank_change(
        left_bank=str(lb_path),
        right_bank=str(rb_path),
        left_layer="LB",
        right_layer="RB",
        transect_spacing=100.0,
        out_transects=str(store),
        out_baseline=str(store),
        out_intersects=str(store),
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )

    fig_dir = tmp_path / "narrow_figs"
    fc_store = tmp_path / "narrow_fc.gpkg"
    fc_res = forecast_migration(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        date_field="Date",
        forecast_horizons="2026;2040",
        model_family="Gradient Boosting (HistGBR)",
        out_forecast_banklines=str(fc_store),
        out_forecast_centerlines=str(fc_store),
        out_forecast_polygons=str(fc_store),
        out_hazard_corridor=str(fc_store),
        out_figures_dir=str(fig_dir),
        strict_causal_features=True,
        min_width_m=15.0,
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert fc_res.horizon_summary_df["Mean_Width_m"].max() < 100.0
    assert (fc_res.horizon_summary_df["Mean_Width_m"] >= 15.0).all()
    assert len(fc_res.train_scores) > 0 and all(s >= 0.0 for s in fc_res.train_scores)
    assert len(fc_res.val_scores) > 0 and all(s >= 0.0 for s in fc_res.val_scores)
    assert len(fc_res.figures) == 8

    # Reconcile cumulative envelope RMSE with horizon RMSE (no 1.25 mismatch)
    corr_df = read_vector(str(fc_store), layer="Forecast_Uncertainty_Corridors").to_dataframe(include_geometry=False)
    cum_row = corr_df[corr_df["Hazard_Zone"].astype(str).str.contains("Cumulative")].iloc[0]
    assert abs(float(cum_row["RMSE_m"]) - float(fc_res.horizon_summary_df["RMSE_m"].max())) < 0.2

    # Standalone generate_insight_plots(None args) renders 8 honest Data Unavailable PNGs (no np.random mocks)
    from river_analysis.reporting import generate_insight_plots
    reporting_src = (SRC_PKG_DIR / "reporting.py").read_text(encoding="utf-8")
    assert "np.random" not in reporting_src
    assert "Data Unavailable" in reporting_src
    standalone_figs = generate_insight_plots(out_figures_dir=str(tmp_path / "standalone_figs"))
    assert len(standalone_figs) == 8
    for png_path in standalone_figs.values():
        p = Path(png_path)
        assert p.exists() and p.stat().st_size > 1000


def test_v1_part3_causal_cqr_scale_invariance_and_spatial_cv(tmp_path: Path) -> None:
    """Verify V1 Part 3: causal defaults, scale-relative width/buffer, CQR growing horizons, spatial CV, and clean reporting."""
    import inspect
    import numpy as np
    import pandas as pd
    from river_analysis.change import analyze_bank_change
    from river_analysis.forecasting import (
        build_training_matrix,
        forecast_migration,
    )
    from river_analysis.io import read_table, write_vector
    from river_analysis.pipeline import RiverPipeline
    from river_analysis.reporting import generate_summary_statistics

    # 1. Default strict_causal_features=True & nullable min_width_m across APIs
    sig_fc = inspect.signature(forecast_migration)
    sig_bm = inspect.signature(build_training_matrix)
    sig_pipe = inspect.signature(RiverPipeline.run_post_extraction_suite)
    assert sig_fc.parameters["strict_causal_features"].default is True
    assert sig_bm.parameters["strict_causal_features"].default is True
    assert sig_pipe.parameters["strict_causal_features"].default is True
    assert sig_fc.parameters["min_width_m"].default is None
    assert sig_fc.parameters["uncertainty_method"].default == "cqr"

    # 2. Zero synthetic mocks / Ghaghra literals in reporting & scripts
    for rel_path in (
        "src/river_analysis/reporting.py",
        "scripts/arcpy_engines/ModelInsightPlotter.py",
        "scripts/arcpy_engines/RiverSummaryStatistics.py",
    ):
        txt = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        assert "np.random" not in txt, f"Found np.random in {rel_path}"
        assert "1642.5" not in txt and "Pitapur" not in txt, f"Found Ghaghra literal in {rel_path}"

    # 3. Narrow 30m meandering channel across 4 epochs (2014, 2017, 2020, 2023)
    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    ys = np.linspace(0.0, 1500.0, 31)
    for yr, shift in ((2014, 0.0), (2017, 4.0), (2020, 9.0), (2023, 15.0)):
        dt_str = f"15/10/{yr}"
        wiggle = 5.0 * np.sin(ys / 200.0)
        rb_geoms.append(LineString([(500.0 + shift + wiggle[k], float(ys[k])) for k in range(len(ys))]))
        rb_recs.append({"Date": dt_str, "Uncy_m": 3.0})
        lb_geoms.append(LineString([(530.0 + shift + wiggle[k], float(ys[k])) for k in range(len(ys))]))
        lb_recs.append({"Date": dt_str, "Uncy_m": 3.0})

    lb_path = tmp_path / "n30_lb.gpkg"
    rb_path = tmp_path / "n30_rb.gpkg"
    store = tmp_path / "n30_run.gpkg"
    fc_store = tmp_path / "n30_fc.gpkg"
    write_vector(lb_path, lb_geoms, lb_recs, crs="EPSG:32644", layer="LB")
    write_vector(rb_path, rb_geoms, rb_recs, crs="EPSG:32644", layer="RB")

    analyze_bank_change(
        left_bank=str(lb_path),
        right_bank=str(rb_path),
        left_layer="LB",
        right_layer="RB",
        transect_spacing=50.0,
        out_transects=str(store),
        out_baseline=str(store),
        out_intersects=str(store),
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )

    fc_res = forecast_migration(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        date_field="Date",
        forecast_horizons="2030;2040;2050",
        model_family="Gradient Boosting (HistGBR)",
        out_forecast_banklines=str(fc_store),
        out_forecast_centerlines=str(fc_store),
        out_forecast_polygons=str(fc_store),
        out_hazard_corridor=str(fc_store),
        out_figures_dir=str(tmp_path / "n30_figs"),
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )

    # Scale invariance on 30m river: width stays ~30m (not 100m), buffer stays proportional (not 300m)
    hs = fc_res.horizon_summary_df.sort_values("Year").reset_index(drop=True)
    assert fc_res.min_width_used_m < 10.0
    assert (hs["Mean_Width_m"] < 50.0).all()
    assert (hs["Mean_Width_m"] > 15.0).all()
    assert (hs["Buf_95_m"] < 50.0).all()

    # Uncertainty must grow physically across 2030 -> 2040 -> 2050 (no >= 13.2 yr freeze!)
    bufs = hs["Buf_95_m"].to_numpy(dtype=float)
    rmses = hs["RMSE_m"].to_numpy(dtype=float)
    assert rmses[1] > rmses[0] and rmses[2] > rmses[1], f"Horizons froze: {rmses}"
    assert bufs[1] > bufs[0] and bufs[2] > bufs[1], f"Buffers froze: {bufs}"

    # Bilateral & Polygon IoU metrics in benchmark_df
    for col in ("Left_Bank_RMSE_m", "Right_Bank_RMSE_m", "Modified_Hausdorff_m", "Polygon_IoU"):
        assert col in fc_res.benchmark_df.columns
    assert (fc_res.benchmark_df["Polygon_IoU"] >= 0.0).all()
    assert (fc_res.benchmark_df["Polygon_IoU"] <= 1.0).all()

    # Spatio-Temporal Blocked CV metrics populated & persisted
    assert not fc_res.spatial_cv_df.empty
    assert {"Spatial_Block_CV", "Rolling_Temporal_CV", "SpatioTemporal_Block_CV"}.issubset(
        set(fc_res.spatial_cv_df["CV_Axis"].tolist())
    )
    assert fc_res.validation_summary.get("spatial_buffer_transects", 0) >= 5
    assert "cqr_empirical_coverage_95" in fc_res.validation_summary
    assert not read_table(str(fc_store), "Spatial_Temporal_CV_Metrics").empty

    # Reporting Table 4 disk reconstruction (forecast_result=None must NOT write 0.0 for widths/shifts!)
    from river_analysis.morphometrics import compute_morphometrics
    compute_morphometrics(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        date_field="Date",
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    tables_disk = generate_summary_statistics(
        transects=str(store),
        out_tables_path=str(fc_store),
        out_csv_dir=str(tmp_path / "n30_csv"),
        transects_layer="Transects",
        forecast_result=None,
    )
    t4_disk = tables_disk["forecast"]
    assert not t4_disk.empty
    assert (t4_disk["Mean_Width_m"] > 15.0).all()
    assert (t4_disk["Mean_Width_m"] < 50.0).all()
    assert (t4_disk["Mean_Shift_m"] > 0.0).all()

    # Table 5 must not overload "m / sq km"
    t5_disk = tables_disk["executive"]
    assert "m / sq km" not in t5_disk["Unit"].astype(str).tolist()

    # EKF-Hybrid uncertainty mode also grows across 2030 -> 2040 -> 2050
    fc_ekf = forecast_migration(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        date_field="Date",
        forecast_horizons="2030;2040;2050",
        uncertainty_method="ekf_hybrid",
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    ekf_rmses = fc_ekf.horizon_summary_df.sort_values("Year")["RMSE_m"].to_numpy(dtype=float)
    assert ekf_rmses[1] > ekf_rmses[0] and ekf_rmses[2] > ekf_rmses[1]


def test_v1_complementary_bank_epoch_pairing_and_subannual_preservation(tmp_path: Path) -> None:
    """
    Verify:
      (a) 1-day L/R survey offset (2022-05-06 Left vs 2022-05-07 Right) pairs cleanly
          into one shared 2022 epoch across Tool 2.1, Tool 2.3, and Tool 3.1 with zero NaNs.
      (b) True sub-annual repeat surveys carrying both Left+Right banks (both >30d and <30d)
          remain distinct fractional-year epochs.
    """
    from shapely.geometry import Point
    import math
    from river_analysis.change import analyze_bank_change
    from river_analysis.forecasting import forecast_migration
    from river_analysis.io import write_vector
    from river_analysis.morphometrics import compute_morphometrics

    # Case (a): 5-epoch river where 2022 has Left on 2022-05-06 and Right on 2022-05-07
    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    epochs = [
        (2014, "2014-05-01", "2014-05-01", 0.0),
        (2018, "2018-05-01", "2018-05-01", 12.0),
        (2020, "2020-05-01", "2020-05-01", 20.0),
        (2022, "2022-05-06", "2022-05-07", 30.0),
        (2024, "2024-05-01", "2024-05-01", 40.0),
    ]
    ys = [i * 100.0 for i in range(18)]
    for _, l_dt, r_dt, shift in epochs:
        lb_geoms.append(LineString([(200.0 + shift + 8.0 * math.sin(y / 300.0), y) for y in ys]))
        lb_recs.append({"Date": l_dt, "Uncy_m": 3.0})
        rb_geoms.append(LineString([(100.0 + shift + 8.0 * math.sin(y / 300.0), y) for y in ys]))
        rb_recs.append({"Date": r_dt, "Uncy_m": 3.0})

    store_a = tmp_path / "pair_1day.gpkg"
    write_vector(store_a, lb_geoms, lb_recs, crs="EPSG:32644", layer="LB")
    write_vector(store_a, rb_geoms, rb_recs, crs="EPSG:32644", layer="RB")

    res1 = analyze_bank_change(
        left_bank=str(store_a),
        right_bank=str(store_a),
        left_layer="LB",
        right_layer="RB",
        date_field="Date",
        transect_spacing=100.0,
        out_transects=str(store_a),
        out_baseline=str(store_a),
        out_intersects=str(store_a),
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )
    assert res1.years == [2014, 2018, 2020, 2022, 2024]
    assert "Width_2022_m" in res1.transects_df.columns
    assert res1.transects_df["Width_2022_m"].notna().all()

    morph_a = compute_morphometrics(
        transects=str(store_a),
        intersects=str(store_a),
        baseline=str(store_a),
        date_field="Date",
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert morph_a["years"] == [2014, 2018, 2020, 2022, 2024]
    assert not morph_a["p_center"].isna().any().any()
    assert not morph_a["p_width"].isna().any().any()

    fc_a = forecast_migration(
        transects=str(store_a),
        intersects=str(store_a),
        baseline=str(store_a),
        date_field="Date",
        forecast_horizons="2028;2032",
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert not fc_a.benchmark_df.empty
    assert fc_a.benchmark_df["Centerline_RMSE_m"].notna().all()

    # Case (b): True sub-annual repeat surveys carrying BOTH L+R remain distinct epochs
    t_geoms = [LineString([(0.0, i * 100.0), (400.0, i * 100.0)]) for i in range(1, 6)]
    t_recs = [{"TransectID": i} for i in range(1, 6)]
    store_b = tmp_path / "subannual_lr.gpkg"
    write_vector(store_b, t_geoms, t_recs, crs="EPSG:32644", layer="Transects")

    i_geoms, i_recs = [], []
    # Include both >30d (2022-03-01 vs 2022-10-15) and <30d (2022-03-01 vs 2022-03-15) full L+R surveys
    for dt_str, shift in (("2021-05-01", 0.0), ("2022-03-01", 10.0), ("2022-03-15", 13.0), ("2022-10-15", 22.0)):
        for tid in range(1, 6):
            y = tid * 100.0
            i_geoms.append(Point(220.0 + shift, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Left", "Date": dt_str, "Uncy_m": 3.0})
            i_geoms.append(Point(100.0 + shift, y))
            i_recs.append({"TransectID": tid, "Bank_Side": "Right", "Date": dt_str, "Uncy_m": 3.0})
    write_vector(store_b, i_geoms, i_recs, crs="EPSG:32644", layer="Intersects")

    morph_b = compute_morphometrics(
        transects=str(store_b),
        intersects=str(store_b),
        date_field="Date",
        transects_layer="Transects",
        intersects_layer="Intersects",
    )
    assert len(morph_b["years"]) == 4
    assert len(morph_b["dates"]) == 4


def test_mega_corridor_chunk_stitching_and_parallel_vectorization(tmp_path: Path) -> None:
    """
    Verify:
      1. Pe.plan_station_chunks + pe.splice_corridor_chunks stitches a 6,200 km
         (7-chunk, 1000 km / 40 km overlap) sinuous river corridor into ONE continuous
         Polygon, Left Bank, Right Bank, and Centerline with is_simple=True and 0 crossings.
      2. run_9step_corridor_pure_python automatically triggers overlapping station-chunked
         execution when guide_work.length > corridor_chunk_km * 1000, parallelizes
         tile vectorization across workers, and outputs continuous simple non-crossing banks.
    """
    import math
    import numpy as np
    from osgeo import gdal, osr
    from shapely.geometry import MultiLineString, Polygon
    from shapely.ops import substring, transform as shp_tf
    import pyproj

    from river_analysis import _polygon_engine as pe
    from river_analysis._stac_ingest import GridSpec, _write_2band_compact_mask_tif
    from river_analysis.config import (
        CoordinateSystemsConfig, DatumConfig, GeomorphicRegimeConfig,
        RiverConfig, RiverMetaConfig, SpatialFiltersConfig, YearDefaultsConfig,
    )
    from river_analysis.extraction import run_9step_corridor_pure_python
    from river_analysis.io import write_vector

    # 1. Direct 6,200 km 7-chunk sinuous seam splicer benchmark
    xs = np.linspace(0.0, 6_200_000.0, 2481)
    ys = 4_000.0 * np.sin(xs / 80_000.0)
    guide_6200 = LineString(list(zip(xs, ys)))
    intervals, seams = pe.plan_station_chunks(guide_6200.length, chunk_m=1_000_000.0, overlap_m=40_000.0)
    assert len(intervals) >= 6 and len(seams) == len(intervals) - 1

    chunks = []
    for idx, (s0, s1) in enumerate(intervals):
        g_sub = substring(guide_6200, s0, s1)
        poly_c = g_sub.buffer(300.0 + 10.0 * (idx % 2), cap_style=2)
        lb_c = g_sub.parallel_offset(300.0 + 5.0 * (idx % 2), "left")
        rb_c = g_sub.parallel_offset(300.0 + 5.0 * (idx % 2), "right")
        if isinstance(lb_c, MultiLineString):
            lb_c = max(lb_c.geoms, key=lambda g: g.length)
        if isinstance(rb_c, MultiLineString):
            rb_c = max(rb_c.geoms, key=lambda g: g.length)
        chunks.append({
            "polygon": poly_c,
            "left_bank": lb_c,
            "right_bank": rb_c,
            "centerline": g_sub,
        })

    spliced = pe.splice_corridor_chunks(chunks, guide_line=guide_6200, seams=seams, min_clearance_m=10.0)
    assert isinstance(spliced["polygon"], Polygon) and spliced["polygon"].is_valid
    assert isinstance(spliced["left_bank"], LineString) and spliced["left_bank"].is_simple
    assert isinstance(spliced["right_bank"], LineString) and spliced["right_bank"].is_simple
    assert isinstance(spliced["centerline"], LineString) and spliced["centerline"].is_simple
    assert not spliced["left_bank"].intersects(spliced["right_bank"])
    assert spliced["left_bank"].length > 5_800_000.0
    assert spliced["right_bank"].length > 5_800_000.0

    # 2. Full end-to-end run_9step_corridor_pure_python on a multi-tile 60 km corridor
    #    with corridor_chunk_km=25.0 (3 overlapping chunks) & 3 parallel compact tiles
    bbox_all = (78.20, 29.80, 78.80, 29.92)
    guide_wgs = LineString([(78.22 + 0.014 * i, 29.86 + 0.012 * math.sin(i * 0.4)) for i in range(41)])
    tf_4326_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    tf_4326_utm = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True).transform
    guide_3857 = shp_tf(tf_4326_3857, guide_wgs)
    guide_utm = shp_tf(tf_4326_utm, guide_wgs)
    assert guide_utm.length > 50_000.0

    tiles_dir = tmp_path / "mega_tiles"
    tiles_dir.mkdir()
    poly_utm = guide_utm.buffer(260.0)

    # Rasterize 3 overlapping compact 2-band tiles covering the corridor (res=30m for fast CI execution)
    lon_edges = [(78.20, 78.44), (78.40, 78.64), (78.60, 78.80)]
    for t_i, (lo0, lo1) in enumerate(lon_edges, start=1):
        g_t = GridSpec(
            crs_epsg=32644,
            gt=(
                math.floor(tf_4326_utm(lo0, 29.80)[0] / 30.0) * 30.0,
                30.0,
                0.0,
                math.ceil(tf_4326_utm(lo1, 29.92)[1] / 30.0) * 30.0,
                0.0,
                -30.0,
            ),
            width=max(20, int(round((tf_4326_utm(lo1, 29.92)[0] - tf_4326_utm(lo0, 29.80)[0]) / 30.0))),
            height=max(20, int(round((tf_4326_utm(lo1, 29.92)[1] - tf_4326_utm(lo0, 29.80)[1]) / 30.0))),
            res_m=30.0,
        )
        xs_px = g_t.gt[0] + (np.arange(g_t.width) + 0.5) * g_t.gt[1]
        ys_px = g_t.gt[3] + (np.arange(g_t.height) + 0.5) * g_t.gt[5]
        xm, ym = np.meshgrid(xs_px, ys_px)
        # Fast distance-to-guide mask inside UTM tile matching ~520m channel width
        water_arr = np.zeros((g_t.height, g_t.width), dtype=np.uint8)
        g_coords = np.asarray(guide_utm.coords)
        for k_s in range(len(g_coords) - 1):
            x0, y0 = g_coords[k_s]
            x1, y1 = g_coords[k_s + 1]
            dx, dy = x1 - x0, y1 - y0
            l2 = dx * dx + dy * dy
            if l2 <= 1e-6:
                continue
            t_proj = np.clip(((xm - x0) * dx + (ym - y0) * dy) / l2, 0.0, 1.0)
            px_d = np.hypot(xm - (x0 + t_proj * dx), ym - (y0 + t_proj * dy))
            water_arr[px_d <= 260.0] = 1
        n_obs_arr = np.full((g_t.height, g_t.width), 3, dtype=np.uint8)
        _write_2band_compact_mask_tif(
            str(tiles_dir / f"tile_{t_i:02d}_2022_nogee_masks.tif"),
            g_t,
            water=water_arr,
            n_obs=n_obs_arr,
        )

    guide_geojson = str(tmp_path / "mega_guide.geojson")
    write_vector(guide_geojson, [guide_wgs], [{"id": 1}], crs="EPSG:4326")
    cfg = RiverConfig(
        river=RiverMetaConfig("mega_test", "Mega Test", "Test", "upstream-to-downstream", [1.0, 0.0], 90.0),
        datum=DatumConfig(guide_geojson, "", "", round(guide_utm.length / 1000.0, 2), CoordinateSystemsConfig(4326, 3857, [32644])),
        geomorphic_regimes=[
            GeomorphicRegimeConfig(
                "Alluvial", 0.0, float("inf"), "alluvial",
                2500.0, 700.0, 1200.0, 2500.0, 2500.0, 150.0, 40.0, 1_000_000.0, 400.0, 400.0, False,
            )
        ],
        spatial_filters=SpatialFiltersConfig(5000.0, 20.0, 0.15, None),
        year_defaults=YearDefaultsConfig("10-15", "11-30", 60.0, "SENTINEL_2", [-0.08, 0.15]),
    )

    rep = run_9step_corridor_pure_python(
        cfg,
        guide_3857,
        2022,
        "TEST",
        str(tiles_dir),
        str(tmp_path / "mega_out.gpkg"),
        write_intermediate_layers=False,
        guide_wgs84=guide_wgs,
        corridor_chunk_km=25.0,
        corridor_overlap_km=6.0,
        max_workers=3,
    )
    assert rep["chunked"] is True
    assert rep["n_chunks"] >= 3
    assert rep["cross_bank_intersections"] == 0
    assert rep["min_clearance_m"] > 50.0
    assert rep["qa_left"]["is_simple"] is True
    assert rep["qa_right"]["is_simple"] is True
    assert rep["centerline"].is_simple is True


def test_legacy_dsas_date_and_uncy_backward_compat(tmp_path: Path) -> None:
    """Verify legacy shapefiles with DSAS_date/DSAS_uncy work seamlessly with default date_field='Date'."""
    from shapely.geometry import LineString
    from river_analysis.change import analyze_bank_change, calculate_custom_period_change
    from river_analysis.io import read_vector, write_vector
    from river_analysis.morphometrics import compute_morphometrics
    from river_analysis.dynamics import classify_channel_dynamics

    ys = [i * 100.0 for i in range(11)]
    lb_geoms, lb_recs, rb_geoms, rb_recs = [], [], [], []
    for yr, shift in ((2016, 0.0), (2020, 12.0), (2024, 24.0)):
        rb_geoms.append(LineString([(500.0 + shift, y) for y in ys]))
        rb_recs.append({"DSAS_date": f"15/10/{yr}", "DSAS_uncy": 4.0})
        lb_geoms.append(LineString([(620.0 + shift, y) for y in ys]))
        lb_recs.append({"DSAS_date": f"15/10/{yr}", "DSAS_uncy": 4.0})

    store = tmp_path / "legacy.gpkg"
    write_vector(store, lb_geoms, lb_recs, crs="EPSG:32644", layer="LB")
    write_vector(store, rb_geoms, rb_recs, crs="EPSG:32644", layer="RB")

    res = analyze_bank_change(
        left_bank=str(store),
        right_bank=str(store),
        left_layer="LB",
        right_layer="RB",
        transect_spacing=200.0,
        out_transects=str(store),
        out_baseline=str(store),
        out_intersects=str(store),
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )
    assert res.years == [2016, 2020, 2024]
    assert res.n_transects >= 3

    cp = calculate_custom_period_change(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert cp["n_transects"] == res.n_transects

    mp = compute_morphometrics(
        transects=str(store),
        intersects=str(store),
        baseline=str(store),
        transects_layer="Transects",
        intersects_layer="Intersects",
        baseline_layer="Baseline",
    )
    assert len(mp["fields_populated"]) == 29

    dyn = classify_channel_dynamics(
        transects=str(store),
        intersects=str(store),
        transects_layer="Transects",
        intersects_layer="Intersects",
    )
    assert dyn["n_transects"] == res.n_transects
    i_df = read_vector(store, layer="Intersects").to_dataframe(include_geometry=False)
    assert "Uncy_m" in i_df.columns
    assert (i_df["Uncy_m"] == 4.0).all()


def test_right_bank_baseline_wide_migration_selects_outer_flank_and_chunks(tmp_path):
    """
    When multi-year migration widens the buffered right-bank corridor at mid-reach
    so a single midpoint probe falls closer to the inner corridor wall, the
    baseline must still select the outer right flank and chunk long polylines cleanly.
    """
    import math
    import numpy as np
    from river_analysis.change import analyze_bank_change
    from river_analysis.io import read_vector, write_vector

    ys = np.linspace(0.0, 2000.0, 201)  # >64 vertices to exercise chunking
    # Flowing North (+y): Left bank is West (lower x), Right bank is East (higher x).
    # In 2010 Right bank bows far East (+350 m at mid-reach) while 2024 sits at x=600,
    # placing the 2024 +100 m midpoint probe closer to the inner corridor edge (x~500)
    # than the outer right corridor edge (x~1050).
    rb_2010 = LineString([(600.0 + 350.0 * math.exp(-((float(y) - 1000.0) / 350.0) ** 2), float(y)) for y in ys])
    lb_2010 = LineString([(420.0, float(y)) for y in ys])
    rb_2024 = LineString([(600.0, float(y)) for y in ys])
    lb_2024 = LineString([(460.0, float(y)) for y in ys])

    store = tmp_path / "wide_mig.gpkg"
    write_vector(store, [lb_2010, lb_2024], [{"Date": "2010-01-15", "Uncy_m": 5.0}, {"Date": "2024-01-15", "Uncy_m": 5.0}], crs="EPSG:32645", layer="LB")
    write_vector(store, [rb_2010, rb_2024], [{"Date": "2010-01-15", "Uncy_m": 5.0}, {"Date": "2024-01-15", "Uncy_m": 5.0}], crs="EPSG:32645", layer="RB")

    res = analyze_bank_change(
        left_bank=str(store),
        right_bank=str(store),
        left_layer="LB",
        right_layer="RB",
        date_field="Date",
        transect_spacing=200.0,
        baseline_offset_m=100.0,
        baseline_smoothing_m=200.0,
        transect_length_m=700.0,
        out_transects=str(store),
        out_baseline=str(store),
        out_intersects=str(store),
        transects_layer="Transects",
        baseline_layer="Baseline",
        intersects_layer="Intersects",
    )
    assert res.n_transects >= 6
    assert res.years == [2010, 2024]
    bl_vl = read_vector(store, layer="Baseline")
    mid_bl = bl_vl.geometries[0].interpolate(bl_vl.geometries[0].length * 0.5)
    assert mid_bl.x > 950.0, f"Baseline picked inner flank instead of outer right flank: x={mid_bl.x}"





