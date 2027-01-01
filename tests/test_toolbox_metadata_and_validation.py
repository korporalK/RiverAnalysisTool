# -*- coding: utf-8 -*-
"""
tests/test_toolbox_metadata_and_validation.py
=============================================
Comprehensive validation tests for `RiverAnalysisTools.pyt`, all companion
`RiverAnalysisTools*.pyt.xml` metadata files, `scripts/update_toolbox_metadata.py`,
and `scripts/run_toolbox_cli.py`.

Runs cleanly without an ArcGIS Pro license using mock `arcpy.Parameter` /
`arcpy.Describe` / `arcpy.ListFields` shims.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import types
import xml.etree.ElementTree as ET
from typing import Any, Dict, List

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLBOX_DIR = os.path.join(REPO_ROOT, "toolbox")
PYT_PATH = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.pyt")

if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def _install_mock_arcpy(monkeypatch: pytest.MonkeyPatch, *, crs_type: str = "Projected", fields: List[str] = None, rows: List[Any] = None) -> types.ModuleType:
    """Installs a clean mock `arcpy` module into sys.modules before loading `.pyt`."""
    mock_arcpy = types.ModuleType("arcpy")
    mock_arcpy.env = types.SimpleNamespace(overwriteOutput=True, workspace=None, scratchFolder=REPO_ROOT)
    mock_arcpy.AddMessage = lambda m: None
    mock_arcpy.AddWarning = lambda m: None
    mock_arcpy.AddError = lambda m: None

    class _SR:
        def __init__(self, t: str):
            self.type = t
            self.name = "WGS_1984_UTM_Zone_43N" if t == "Projected" else "GCS_WGS_1984"
            self.factoryCode = 32643 if t == "Projected" else 4326

    def _describe(path: Any) -> Any:
        sr_t = crs_type
        if isinstance(path, str) and "geo4326" in path.lower():
            sr_t = "Geographic"
        return types.SimpleNamespace(
            spatialReference=_SR(sr_t),
            path=os.path.dirname(str(path)),
            catalogPath=str(path),
        )

    field_names = fields or ["OBJECTID", "Shape", "Year", "Date", "NBM_2000_2024_L_m", "NBM_2000_2024_R_m"]

    def _list_fields(path: Any) -> List[Any]:
        out = []
        for fn in field_names:
            ftype = "OID" if fn == "OBJECTID" else ("Geometry" if fn == "Shape" else "String")
            out.append(types.SimpleNamespace(name=fn, type=ftype))
        return out

    row_vals = rows if rows is not None else [(2000,), (2012,), (2024,)]

    class _FakeCursor:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._rows = list(row_vals)

        def __enter__(self) -> "_FakeCursor":
            return self

        def __exit__(self, *args: Any) -> bool:
            return False

        def __iter__(self):
            return iter(self._rows)

    mock_arcpy.Describe = _describe
    mock_arcpy.ListFields = _list_fields
    mock_arcpy.da = types.SimpleNamespace(SearchCursor=_FakeCursor)
    monkeypatch.setitem(sys.modules, "arcpy", mock_arcpy)
    return mock_arcpy


def _load_pyt() -> Any:
    loader = importlib.machinery.SourceFileLoader("river_analysis_tools_pyt_test", PYT_PATH)
    spec = importlib.util.spec_from_loader("river_analysis_tools_pyt_test", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_toolbox_categories_and_backward_compatible_class_names(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    assert tb.alias == "RiverAnalysisTools"
    assert len(tb.tools) == 9
    assert not os.path.exists(os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.RiverStaticDatumBuilder.pyt.xml"))

    expected = [
        ("RiverBodyExtractor", "1.1 Automated River Bankline, Polygon & Centerline Extractor", "Part 1 - River Bankline & Polygon Extraction"),
        ("RiverBankChangeAnalysis", "2A.1 River Bank Change Analysis", "Part 2 - Track 2A: Transects"),
        ("CustomPeriodChangeCalculator", "2A.2 Custom Period Change Calculator", "Part 2 - Track 2A: Transects"),
        ("BanklineMorphometricsCalculator", "2A.3 Bankline Morphometrics & Kinematics", "Part 2 - Track 2A: Transects"),
        ("ChannelDynamicsCalculator", "2A.4 Fluvial Regime & Channel Dynamics", "Part 2 - Track 2A: Transects"),
        ("PlanformBudgetAnalyzer", "2B.1 Planform Budget & Braiding Analyzer", "Part 2 - Track 2B: Polygons"),
        ("RiverMigrationForecaster", "3.1 River Channel Migration Forecaster", "Part 3 - Channel Migration Forecasting, QA & Reporting"),
        ("AnomalyPOIDetector", "3.2 Anomaly, Hotspot & QA Screening", "Part 3 - Channel Migration Forecasting, QA & Reporting"),
        ("RiverSummaryStatistics", "3.3 Summary Statistics & Visual Insights", "Part 3 - Channel Migration Forecasting, QA & Reporting"),
    ]
    actual = [(cls.__name__, cls().label, cls().category) for cls in tb.tools]
    assert actual == expected


def test_all_xml_metadata_100_percent_parameter_correspondence(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    master_xml = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.pyt.xml")
    assert os.path.isfile(master_xml)
    master_tree = ET.parse(master_xml)
    assert master_tree.getroot().find(".//toolbox").attrib["alias"] == "RiverAnalysisTools"

    for tool_cls in tb.tools:
        tool_name = tool_cls.__name__
        tool = tool_cls()
        params = tool.getParameterInfo()

        xml_path = os.path.join(TOOLBOX_DIR, f"RiverAnalysisTools.{tool_name}.pyt.xml")
        assert os.path.isfile(xml_path), f"Missing metadata XML: {xml_path}"
        root = ET.parse(xml_path).getroot()
        tool_elem = root.find("tool")
        assert tool_elem is not None
        assert tool_elem.attrib["name"] == tool_name
        assert tool_elem.attrib["displayname"] == tool.label

        xml_params = tool_elem.findall("./parameters/param")
        assert len(xml_params) == len(params), f"{tool_name}: XML param count mismatch"

        for p, xp in zip(params, xml_params):
            expected_dt = ";".join(p.datatype) if isinstance(p.datatype, (list, tuple)) else str(p.datatype)
            assert xp.attrib["name"] == p.name
            assert xp.attrib["displayname"] == p.displayName
            assert xp.attrib["type"] == p.parameterType
            assert xp.attrib["direction"] == p.direction
            assert xp.attrib["datatype"] == expected_dt

            dref = xp.findtext("dialogReference") or ""
            cref = xp.findtext("commandReference") or ""
            assert len(dref.strip()) > 30, f"{tool_name}.{p.name}: dialogReference too short"
            assert len(cref.strip()) > 20, f"{tool_name}.{p.name}: commandReference too short"


def test_tool1_1_secret_parameters_use_gpstringhidden_and_sar_and_gee_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tool = pyt.RiverBodyExtractor()
    pm = {p.name: p for p in tool.getParameterInfo()}

    for secret_name in ("cdse_client_secret", "cdse_password", "usgs_app_token", "pc_subscription_key"):
        assert secret_name in pm
        assert pm[secret_name].datatype == "GPStringHidden"
        assert pm[secret_name].category == "API Credentials (Optional)"

    for non_secret in ("credentials_json_file", "cdse_client_id", "cdse_username", "usgs_username"):
        assert non_secret in pm
        assert pm[non_secret].category == "API Credentials (Optional)"

    assert "gee_project_id" not in pm
    assert "out_polygon" in pm and pm["out_polygon"].value == "Annual_River_Polygons"
    assert "out_centerline" in pm and pm["out_centerline"].value == "Annual_Centerlines"
    assert pm["use_dem_barrier"].value is False
    assert pm["show_advanced_options"].value is False
    assert pm["save_monthly"].name == "save_monthly"
    assert pm["save_monthly"].displayName == "Save Intermediate 9-Step Diagnostic Layers"

    # Sentinel-1 SAR must not be in the active V1 sensor dropdown
    sensor_choices = pm["sensor_type"].filter.list
    assert not any("sar" in s.lower() or "sentinel-1" in s.lower() for s in sensor_choices)
    assert sensor_choices == [
        "Auto (Sentinel-2 >=2016, Landsat <2016)",
        "Sentinel-2 L2A (10m)",
        "Landsat 8/9 C2 L2 (30m)",
    ]

    # Secret redaction helper must mask all secrets
    creds = pyt.resolve_credentials(
        cdse_client_id="my-id",
        cdse_client_secret="super-secret-cdse",
        usgs_username="usgs-u",
        usgs_app_token="super-secret-usgs",
        pc_subscription_key="super-secret-pc",
    )
    masked = pyt.redact_credentials(creds)
    dumped = json.dumps(masked)
    assert "super-secret-cdse" not in dumped
    assert "super-secret-usgs" not in dumped
    assert "super-secret-pc" not in dumped
    assert "***REDACTED***" in dumped


def test_tool1_1_update_parameters_and_messages_modes_and_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    _install_mock_arcpy(monkeypatch)
    for var in (
        "RIVER_ANALYSIS_CREDS",
        "CDSE_CLIENT_ID",
        "CDSE_CLIENT_SECRET",
        "CDSE_USERNAME",
        "CDSE_PASSWORD",
        "USGS_USERNAME",
        "USGS_APP_TOKEN",
        "USGS_APPLICATION_TOKEN",
        "USGS_TOKEN",
        "PC_SDK_SUBSCRIPTION_KEY",
        "PC_SUBSCRIPTION_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    pyt = _load_pyt()
    tool = pyt.RiverBodyExtractor()
    params = tool.getParameterInfo()
    pm = {p.name: p for p in params}

    # 1. Cloud STAC mode with show_advanced_options=False: all advanced & credential fields disabled
    yaml_file = tmp_path / "river.yaml"
    yaml_file.write_text("river:\n  id: test\n", encoding="utf-8")
    pm["river_config_yaml"].value = str(yaml_file)
    pm["extraction_mode"].value = "Cloud STAC (Sentinel-2 & Landsat)"
    tool.updateParameters(params)
    assert pm["imagery_source"].enabled is False
    assert pm["buffer_km"].enabled is False
    assert pm["metric_crs_mode"].enabled is False
    assert pm["metric_crs_mode"].value == "dynamic_utm"
    assert pm["hls_harmonize"].enabled is False
    assert pm["hls_harmonize"].value is True
    assert pm["min_corridor_missing_pct"].enabled is False
    assert pm["min_corridor_missing_pct"].value == 0.5
    assert pm["kernel_radius"].enabled is False
    assert pm["kernel_radius"].value is None
    assert pm["voronoi_step_m"].enabled is False
    assert pm["voronoi_step_m"].value is None
    assert pm["snap_search_dist_m"].enabled is False
    assert pm["snap_search_dist_m"].value is None
    assert pm["use_dem_barrier"].enabled is False
    assert pm["dem_path"].enabled is False
    assert pm["barrier_relief_m"].enabled is False
    assert pm["relief_mode"].enabled is False
    assert pm["relief_mode"].value == "hand"
    assert pm["raster_storage_mode"].enabled is False
    assert pm["raster_storage_mode"].value == "full"
    assert pm["corridor_chunk_km"].enabled is False
    assert pm["corridor_chunk_km"].value == 1000.0
    assert pm["early_stop_coverage_pct"].enabled is False
    assert pm["early_stop_coverage_pct"].value == 99.0
    assert pm["cdse_client_secret"].enabled is False
    assert pm["pc_subscription_key"].enabled is False
    tool.updateMessages(params)
    assert not any(p.hasError() for p in params)

    # Nested DEM gating stays disabled when show_advanced_options=False even if use_dem_barrier=True
    pm["use_dem_barrier"].value = True
    tool.updateParameters(params)
    assert pm["dem_path"].enabled is False
    assert pm["barrier_relief_m"].enabled is False
    assert pm["relief_mode"].enabled is False
    pm["use_dem_barrier"].value = False

    # Enabling show_advanced_options unlocks algorithmic overrides & STAC PC key, keeping DEM nested
    pm["show_advanced_options"].value = True
    tool.updateParameters(params)
    assert pm["buffer_km"].enabled is True
    assert pm["metric_crs_mode"].enabled is True
    assert pm["voronoi_step_m"].enabled is True
    assert pm["snap_search_dist_m"].enabled is True
    assert pm["water_index_method"].enabled is True
    assert pm["hls_harmonize"].enabled is True
    assert pm["min_corridor_missing_pct"].enabled is True
    assert pm["kernel_radius"].enabled is True
    assert pm["use_dem_barrier"].enabled is True
    assert pm["parallel_cores"].enabled is True
    assert pm["raster_storage_mode"].enabled is True
    assert pm["corridor_chunk_km"].enabled is True
    assert pm["early_stop_coverage_pct"].enabled is True
    assert pm["credentials_json_file"].enabled is True
    assert pm["pc_subscription_key"].enabled is True
    assert pm["cdse_client_secret"].enabled is False
    assert pm["dem_path"].enabled is False
    assert pm["barrier_relief_m"].enabled is False
    assert pm["relief_mode"].enabled is False

    # Nested DEM gating unlocks dem_path, barrier_relief_m, and relief_mode when both flags are True
    pm["use_dem_barrier"].value = True
    tool.updateParameters(params)
    assert pm["dem_path"].enabled is True
    assert pm["barrier_relief_m"].enabled is True
    assert pm["relief_mode"].enabled is True
    pm["use_dem_barrier"].value = False

    # 2. Missing both guide and YAML -> error
    pm["river_config_yaml"].value = None
    pm["in_guide_polyline"].value = None
    tool.updateMessages(params)
    assert pm["in_guide_polyline"].hasError()

    # 3. Geographic CRS on guide polyline -> error
    pm["in_guide_polyline"].value = "guide_geo4326.shp"
    tool.updateMessages(params)
    assert pm["in_guide_polyline"].hasError()

    # Valid projected guide polyline clears CRS error
    pm["in_guide_polyline"].value = "guide_utm43n.shp"
    tool.updateMessages(params)
    assert not pm["in_guide_polyline"].hasError()

    # 4. Direct Download mode without CDSE / USGS credentials -> error
    pm["extraction_mode"].value = "Direct Download (Copernicus CDSE + USGS M2M)"
    pm["start_year"].value = 2010
    pm["end_year"].value = 2022
    tool.updateParameters(params)
    assert pm["imagery_source"].enabled is True
    assert pm["cdse_client_secret"].enabled is True
    assert pm["usgs_app_token"].enabled is True
    tool.updateMessages(params)
    assert pm["cdse_client_id"].hasError()
    assert pm["usgs_username"].hasError()

    # Supplying credentials via JSON file satisfies Direct Download
    creds_json = tmp_path / "creds.json"
    creds_json.write_text(
        json.dumps(
            {
                "copernicus_cdse": {"client_id": "cid", "client_secret": "csec"},
                "usgs_m2m": {"username": "uuser", "application_token": "utok"},
            }
        ),
        encoding="utf-8",
    )
    pm["credentials_json_file"].value = str(creds_json)
    tool.updateMessages(params)
    assert not pm["cdse_client_id"].hasError()
    assert not pm["usgs_username"].hasError()

    # 5. Local mode requires imagery_source and disables all credential fields
    pm["extraction_mode"].value = "Local Imagery Folder"
    tool.updateParameters(params)
    assert pm["imagery_source"].enabled is True
    assert pm["credentials_json_file"].enabled is False
    tool.updateMessages(params)
    assert pm["imagery_source"].hasError()
    pm["imagery_source"].value = str(tmp_path)
    tool.updateMessages(params)
    assert not pm["imagery_source"].hasError()

    # 7. Year range & numeric bounds validation
    pm["start_year"].value = 2024
    pm["end_year"].value = 2020
    pm["buffer_km"].value = -5.0
    pm["trim_km"].value = -1.0
    pm["min_area_ha"].value = 0.0
    pm["voronoi_step_m"].value = -2.0
    pm["snap_search_dist_m"].value = 0.0
    pm["min_corridor_missing_pct"].value = 120.0
    pm["use_dem_barrier"].value = True
    pm["barrier_relief_m"].value = -10.0
    tool.updateMessages(params)
    assert pm["start_year"].hasError()
    assert pm["buffer_km"].hasError()
    assert pm["trim_km"].hasError()
    assert pm["min_area_ha"].hasError()
    assert pm["voronoi_step_m"].hasError()
    assert pm["snap_search_dist_m"].hasError()
    assert pm["min_corridor_missing_pct"].hasError()
    assert pm["barrier_relief_m"].hasError()


def test_tools_2_1_to_3_2_validation_and_updates(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()

    # Tool 2.1: RiverBankChangeAnalysis + advanced W-scaled parameters
    t1 = pyt.RiverBankChangeAnalysis()
    p1 = t1.getParameterInfo()
    pm1 = {p.name: p for p in p1}
    p1[1].value = "right_bank.shp"
    t1.updateParameters(p1)
    assert "Year" in p1[2].filter.list
    assert p1[2].value == "Date"
    assert pm1["show_advanced_options"].value is False
    assert pm1["offset_w_mult"].enabled is False
    assert pm1["multi_hit_policy"].enabled is False
    pm1["show_advanced_options"].value = True
    t1.updateParameters(p1)
    assert pm1["offset_w_mult"].enabled is True
    assert pm1["multi_hit_policy"].enabled is True

    # Also verify fallback to legacy 'DSAS_date' and 'Year' when Date is absent
    _install_mock_arcpy(monkeypatch, fields=["OBJECTID", "Shape", "DSAS_date"])
    pyt_legacy = _load_pyt()
    t1_leg = pyt_legacy.RiverBankChangeAnalysis()
    p1_leg = t1_leg.getParameterInfo()
    p1_leg[1].value = "right_bank.shp"
    t1_leg.updateParameters(p1_leg)
    assert p1_leg[2].value == "DSAS_date"

    _install_mock_arcpy(monkeypatch, fields=["OBJECTID", "Shape", "Year"])
    pyt_yr = _load_pyt()
    t1_yr = pyt_yr.RiverBankChangeAnalysis()
    p1_yr = t1_yr.getParameterInfo()
    p1_yr[1].value = "right_bank.shp"
    t1_yr.updateParameters(p1_yr)
    assert p1_yr[2].value == "Year"

    # Tool 2.2: CustomPeriodChangeCalculator + conditional period_combinations gating
    t2 = pyt.CustomPeriodChangeCalculator()
    p2 = t2.getParameterInfo()
    pm2 = {p.name: p for p in p2}
    assert p2[5].enabled is True  # initial mode is Custom Selection
    assert pm2["multi_hit_policy"].enabled is False
    p2[0].value = "transects.shp"
    p2[1].value = "intersects.shp"
    p2[4].value = "All Consecutive Periods (Step-by-Step)"
    p2[4].altered = True
    t2.updateParameters(p2)
    assert p2[5].enabled is False
    assert p2[5].values == [["2000", "2012"], ["2012", "2024"]]
    t2.updateMessages(p2)
    assert not p2[5].hasError()
    p2[4].value = "Custom Selection (Specify in Table Below)"
    t2.updateParameters(p2)
    assert p2[5].enabled is True
    p2[5].values = [["2024", "2000"]]
    t2.updateMessages(p2)
    assert p2[5].hasError()

    # Tool 2.3: BanklineMorphometricsCalculator advanced W-scaled parameters
    t3 = pyt.BanklineMorphometricsCalculator()
    p3 = t3.getParameterInfo()
    pm3 = {p.name: p for p in p3}
    assert pm3["curvature_smooth_window_w"].enabled is False
    pm3["show_advanced_options"].value = True
    t3.updateParameters(p3)
    assert pm3["curvature_smooth_window_w"].enabled is True

    # Tool 2.4: ChannelDynamicsCalculator conditional period_combinations & dynamics_config JSON validation
    t4 = pyt.ChannelDynamicsCalculator()
    p4 = t4.getParameterInfo()
    pm4 = {p.name: p for p in p4}
    assert p4[2].enabled is False  # initial mode is All Available NBM Periods
    assert pm4["dynamics_config"].enabled is False
    p4[1].value = "Custom Selection (Specify in Table Below)"
    pm4["show_advanced_options"].value = True
    t4.updateParameters(p4)
    assert p4[2].enabled is True
    assert pm4["dynamics_config"].enabled is True
    pm4["dynamics_config"].value = "{bad json"
    t4.updateMessages(p4)
    assert pm4["dynamics_config"].hasError()
    pm4["dynamics_config"].value = '{"high_rate_w_yr": 0.05}'
    t4.updateMessages(p4)
    assert not pm4["dynamics_config"].hasError()
    p4[1].value = "All Available NBM Periods (from layer)"
    pm4["show_advanced_options"].value = False
    t4.updateParameters(p4)
    assert p4[2].enabled is False
    assert pm4["dynamics_config"].enabled is False

    # Tool 2.4 updateMessages: geographic CRS warns (non-blocking), start > end errors
    p4[0].value = "transects_geo4326.shp"
    p4[1].value = "Custom Selection (Specify in Table Below)"
    p4[2].values = [["2024", "2000"]]
    t4.updateMessages(p4)
    assert not p4[0].hasError()
    assert getattr(p4[0], "_warning_message", None)
    assert p4[2].hasError()

    # Tool 2.5: PlanformBudgetAnalyzer validation & custom period gating
    t25 = pyt.PlanformBudgetAnalyzer()
    p25 = t25.getParameterInfo()
    pm25 = {p.name: p for p in p25}
    assert pm25["period_combinations"].enabled is False
    pm25["in_polygons"].value = "polys_geo4326.shp"
    pm25["period_mode"].value = "Custom"
    pm25["lod_m"].value = -5.0
    pm25["period_combinations"].values = [["2024", "2020"]]
    t25.updateParameters(p25)
    assert pm25["period_combinations"].enabled is True
    t25.updateMessages(p25)
    assert not pm25["in_polygons"].hasError()
    assert getattr(pm25["in_polygons"], "_warning_message", None)
    assert pm25["lod_m"].hasError()
    assert pm25["period_combinations"].hasError()

    # Date helper prefers DD/MM/YYYY, handles ISO T/Z and whole float years
    import datetime as _dt
    assert pyt._to_date_only_helper("05/06/2020") == _dt.date(2020, 6, 5)
    assert pyt._to_date_only_helper("2020-10-15T12:00:00Z") == _dt.date(2020, 10, 15)
    assert pyt._to_date_only_helper(1996.0) == _dt.date(1996, 1, 1)

    # Tool 3.1: RiverMigrationForecaster canonical 10-model ValueList, causal defaults & validation
    t5 = pyt.RiverMigrationForecaster()
    p5 = t5.getParameterInfo()
    pm5 = {p.name: p for p in p5}
    assert "Zero-Change Persistence" in pm5["model_family"].filter.list
    assert "Velocity Extrapolation (1-Step)" in pm5["model_family"].filter.list
    assert "CMZ Historical Envelope (HMZ)" in pm5["model_family"].filter.list
    assert "Conformal Quantile (CQR)" in pm5["model_family"].filter.list
    assert "EKF-Hybrid (KF + HistGBR)" in pm5["model_family"].filter.list
    assert len(pm5["model_family"].filter.list) == 10
    assert pm5["show_advanced_options"].value is False
    assert pm5["strict_causal_features"].value is True
    assert pm5["strict_causal_features"].enabled is False
    assert pm5["min_width_m"].value is None
    assert pm5["min_width_m"].enabled is False
    assert pm5["min_width_ratio"].value == 0.10
    assert pm5["uncertainty_method"].value == "Conformal Quantile (CQR)"
    assert pm5["uncertainty_method"].filter.list == ["Conformal Quantile (CQR)", "EKF Hybrid", "Kalman / Empirical"]
    assert pm5["spatial_cv_folds"].value == 5
    assert pm5["spatial_buffer_transects"].value == 5
    assert pm5["include_extended_models"].value is False
    assert pm5["sample_weight_mode"].value == "inverse_dt_overlap"
    assert pm5["use_log_width"].value is True
    pm5["show_advanced_options"].value = True
    t5.updateParameters(p5)
    for adv_k in (
        "strict_causal_features",
        "min_width_m",
        "min_width_ratio",
        "uncertainty_method",
        "spatial_cv_folds",
        "spatial_buffer_transects",
        "include_extended_models",
        "sample_weight_mode",
        "use_log_width",
    ):
        assert pm5[adv_k].enabled is True
    p5[4].value = "1800;2050"
    pm5["min_width_m"].value = -5.0
    pm5["spatial_cv_folds"].value = 1
    pm5["spatial_buffer_transects"].value = -1
    t5.updateMessages(p5)
    assert p5[4].hasError()
    assert pm5["min_width_m"].hasError()
    assert pm5["spatial_cv_folds"].hasError()
    assert pm5["spatial_buffer_transects"].hasError()


def test_cli_help_and_validate_only(tmp_path: Any) -> None:
    cli_path = os.path.join(REPO_ROOT, "scripts", "run_toolbox_cli.py")
    res_help = subprocess.run([sys.executable, cli_path, "--help"], capture_output=True, text=True, check=False)
    assert res_help.returncode == 0
    assert "RiverAnalysisTools CLI" in res_help.stdout

    res_list = subprocess.run([sys.executable, cli_path, "--list-tools"], capture_output=True, text=True, check=False)
    assert res_list.returncode == 0
    assert "RiverStaticDatumBuilder" not in res_list.stdout
    assert "RiverBodyExtractor" in res_list.stdout

    for subcmd in ("extract", "bank-change", "custom-period", "morphometrics", "dynamics", "planform-budget", "forecast", "summary"):
        res_sub = subprocess.run([sys.executable, cli_path, subcmd, "--help"], capture_output=True, text=True, check=False)
        assert res_sub.returncode == 0, f"{subcmd} --help failed: {res_sub.stderr}"

    yaml_file = tmp_path / "test_river.yaml"
    yaml_file.write_text("river:\n  id: test\n", encoding="utf-8")
    res_val = subprocess.run(
        [
            sys.executable,
            cli_path,
            "extract",
            "--use-headless",
            "--validate-only",
            "--river-config-yaml",
            str(yaml_file),
            "--extraction-mode",
            "Cloud STAC (Sentinel-2 & Landsat)",
            "--start-year",
            "2022",
            "--end-year",
            "2022",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_val.returncode == 0, res_val.stderr
    assert "[OK] RiverBodyExtractor" in res_val.stdout


def test_all_7_tools_delegate_to_river_analysis_signatures(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Verifies thin adapter execute() across all 7 tools against exact river_analysis signatures."""
    _install_mock_arcpy(monkeypatch)
    calls: Dict[str, Dict[str, Any]] = {}

    class _FakeCreds:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def redacted_dict(self) -> Dict[str, Any]:
            return {"status": "redacted"}

    class _FakeCredsCls:
        @classmethod
        def resolve(cls, **kwargs: Any) -> "_FakeCreds":
            calls["CredentialsConfig.resolve"] = kwargs
            return _FakeCreds(**kwargs)

    def _rec(name: str, ret: Any = None):
        def _fn(*args: Any, **kwargs: Any) -> Any:
            calls[name] = {"args": args, "kwargs": kwargs}
            return ret if ret is not None else {"ok": name}
        return _fn

    ra_pkg = types.ModuleType("river_analysis")
    ra_creds = types.ModuleType("river_analysis.credentials")
    ra_creds.CredentialsConfig = _FakeCredsCls
    ra_ext = types.ModuleType("river_analysis.extraction")
    ra_ext.extract_banklines = _rec(
        "extract_banklines",
        types.SimpleNamespace(left_count=2, right_count=2, years_extracted=[2022]),
    )
    ra_chg = types.ModuleType("river_analysis.change")
    ra_chg.analyze_bank_change = _rec(
        "analyze_bank_change",
        types.SimpleNamespace(baseline_path="bl.gpkg", transects_path="tr.gpkg", intersects_path="int.gpkg"),
    )
    ra_chg.calculate_custom_period_change = _rec("calculate_custom_period_change", {"periods": [("2000", "2024")]})
    ra_morph = types.ModuleType("river_analysis.morphometrics")
    ra_morph.compute_morphometrics = _rec("compute_morphometrics", {"output_path": "morph_real.gpkg"})
    ra_dyn = types.ModuleType("river_analysis.dynamics")
    ra_dyn.classify_channel_dynamics = _rec("classify_channel_dynamics", {"periods": ["2000_2024"]})
    ra_plan = types.ModuleType("river_analysis.planform")
    ra_plan.analyze_planform_budget = _rec(
        "analyze_planform_budget",
        types.SimpleNamespace(
            budget_table_path="pb_tbl.gpkg",
            change_polygons_path="pb_chg.gpkg",
            csv_path="pb.csv",
        ),
    )
    ra_fc = types.ModuleType("river_analysis.forecasting")
    ra_fc.forecast_migration = _rec(
        "forecast_migration",
        types.SimpleNamespace(
            banklines_path="fb.gpkg",
            centerlines_path=None,
            polygons_path=None,
            hazard_corridor_path=None,
            metrics_table_path=None,
        ),
    )
    ra_rep = types.ModuleType("river_analysis.reporting")
    ra_rep.generate_summary_statistics = _rec("generate_summary_statistics", {"Overall_Statistics": None})
    ra_rep.generate_insight_plots = _rec("generate_insight_plots", {"fig1": "f1.png"})

    for mod_name, mod_obj in (
        ("river_analysis", ra_pkg),
        ("river_analysis.credentials", ra_creds),
        ("river_analysis.extraction", ra_ext),
        ("river_analysis.change", ra_chg),
        ("river_analysis.morphometrics", ra_morph),
        ("river_analysis.dynamics", ra_dyn),
        ("river_analysis.planform", ra_plan),
        ("river_analysis.forecasting", ra_fc),
        ("river_analysis.reporting", ra_rep),
    ):
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)

    pyt = _load_pyt()

    # Tool 1.1 source_mode, outputs & optional DEM barrier check
    assert set(pyt.EXTRACTION_MODE_TO_SOURCE_MODE.values()) == {"nogee_stac", "m2m_download", "local_tiles"}
    t11 = pyt.RiverBodyExtractor()
    p11 = t11.getParameterInfo()
    pm11 = {p.name: p for p in p11}
    pm11["in_guide_polyline"].value = "guide.shp"
    pm11["extraction_mode"].value = pyt.EXTRACTION_MODES[1]
    pm11["usgs_app_token"].value = "secret-tok"
    t11.execute(p11, None)
    assert calls["CredentialsConfig.resolve"]["usgs_token"] == "secret-tok"
    assert calls["extract_banklines"]["kwargs"]["source_mode"] == "m2m_download"
    assert calls["extract_banklines"]["kwargs"]["guide_polyline"] == "guide.shp"
    assert calls["extract_banklines"]["kwargs"]["use_dem_barrier"] is False
    assert calls["extract_banklines"]["kwargs"]["relief_mode"] == "hand"
    assert calls["extract_banklines"]["kwargs"]["metric_crs_mode"] == "dynamic_utm"
    assert calls["extract_banklines"]["kwargs"]["hls_harmonize"] is True
    assert calls["extract_banklines"]["kwargs"]["min_corridor_missing_pct"] == 0.5
    assert calls["extract_banklines"]["kwargs"]["raster_storage_mode"] == "full"
    assert calls["extract_banklines"]["kwargs"]["corridor_chunk_km"] == 1000.0
    assert calls["extract_banklines"]["kwargs"]["early_stop_coverage_pct"] == 99.0
    assert calls["extract_banklines"]["kwargs"]["out_polygon"] == "Annual_River_Polygons"
    assert calls["extract_banklines"]["kwargs"]["out_centerline"] == "Annual_Centerlines"

    # 1
    t1 = pyt.RiverBankChangeAnalysis()
    p1 = t1.getParameterInfo()
    p1[0].value = "lb.shp"
    p1[1].value = "rb.shp"
    p1[2].value = "Year"
    p1[3].value = "150 Meters"
    t1.execute(p1, None)
    assert calls["analyze_bank_change"]["kwargs"]["transect_spacing"] == 150.0
    assert calls["analyze_bank_change"]["kwargs"]["date_field"] == "Year"

    # 2
    t2 = pyt.CustomPeriodChangeCalculator()
    p2 = t2.getParameterInfo()
    p2[0].value = "tr.gpkg"
    p2[1].value = "int.gpkg"
    p2[2].value = "bl.gpkg"
    p2[3].value = "Year"
    p2[5].values = [["2000", "2024"]]
    t2.execute(p2, None)
    assert calls["calculate_custom_period_change"]["kwargs"]["period_combinations"] == [("2000", "2024")]

    # 3 (verify output_path key is honored instead of stale out_transects)
    t3 = pyt.BanklineMorphometricsCalculator()
    p3 = t3.getParameterInfo()
    p3[0].value = "tr.gpkg"
    p3[1].value = "int.gpkg"
    p3[2].value = "bl.gpkg"
    p3[3].value = "Year"
    res3 = t3.execute(p3, None)
    assert calls["compute_morphometrics"]["kwargs"]["out_transects"] == "tr.gpkg"
    assert res3["output_path"] == "morph_real.gpkg"

    # 4
    t4 = pyt.ChannelDynamicsCalculator()
    p4 = t4.getParameterInfo()
    p4[0].value = "tr.gpkg"
    p4[2].values = [["2000", "2024"]]
    t4.execute(p4, None)
    assert calls["classify_channel_dynamics"]["kwargs"]["period_combinations"] == [("2000", "2024")]

    # 2.5 PlanformBudgetAnalyzer
    t25 = pyt.PlanformBudgetAnalyzer()
    p25 = t25.getParameterInfo()
    pm25 = {p.name: p for p in p25}
    pm25["in_polygons"].value = "polys.gpkg"
    pm25["date_field"].value = "Date"
    pm25["period_mode"].value = "Consecutive"
    pm25["lod_m"].value = 20.0
    pm25["out_csv_path"].value = str(tmp_path / "pb.csv")
    t25.execute(p25, None)
    assert calls["analyze_planform_budget"]["kwargs"]["river_polygons"] == "polys.gpkg"
    assert calls["analyze_planform_budget"]["kwargs"]["lod_m"] == 20.0
    assert calls["analyze_planform_budget"]["kwargs"]["period_mode"] == "Consecutive"

    # 5
    t5 = pyt.RiverMigrationForecaster()
    p5 = t5.getParameterInfo()
    pm5 = {p.name: p for p in p5}
    p5[0].value = "tr.gpkg"
    p5[1].value = "int.gpkg"
    p5[2].value = "bl.gpkg"
    p5[3].value = "Year"
    p5[6].value = "fb.gpkg"
    pm5["strict_causal_features"].value = True
    pm5["min_width_m"].value = 75.0
    t5.execute(p5, None)
    assert calls["forecast_migration"]["kwargs"]["forecast_horizons"] == "2026;2030;2035;2040;2050"
    assert calls["forecast_migration"]["kwargs"]["out_forecast_banklines"] == "fb.gpkg"
    assert calls["forecast_migration"]["kwargs"]["strict_causal_features"] is True
    assert calls["forecast_migration"]["kwargs"]["min_width_m"] == 75.0
    assert calls["forecast_migration"]["kwargs"]["uncertainty_method"] == "cqr"
    assert calls["forecast_migration"]["kwargs"]["spatial_cv_folds"] == 5
    assert calls["forecast_migration"]["kwargs"]["spatial_buffer_transects"] == 5
    assert calls["forecast_migration"]["kwargs"]["include_extended_models"] is False
    assert calls["forecast_migration"]["kwargs"]["sample_weight_mode"] == "inverse_dt_overlap"
    assert calls["forecast_migration"]["kwargs"]["use_log_width"] is True

    # 6 (verify Tool 3.2 does NOT load repo test JSON and forwards diagnostics_json_path when present)
    t6 = pyt.RiverSummaryStatistics()
    p6 = t6.getParameterInfo()
    p6[0].value = "tr.gpkg"
    p6[2].value = str(tmp_path / "csv")
    p6[3].value = str(tmp_path / "figs")
    t6.execute(p6, None)
    assert calls["generate_summary_statistics"]["kwargs"]["out_tables_path"] == "tr.gpkg"
    assert calls["generate_insight_plots"]["kwargs"]["out_figures_dir"] == str(tmp_path / "figs")
    assert "exp_json_path" not in calls["generate_insight_plots"]["kwargs"]
    assert calls["generate_insight_plots"]["kwargs"]["diagnostics_json_path"] is None

    diag_file = tmp_path / "figs" / "forecast_diagnostics.json"
    diag_file.parent.mkdir(parents=True, exist_ok=True)
    diag_file.write_text("{}", encoding="utf-8")
    t6.execute(p6, None)
    assert calls["generate_insight_plots"]["kwargs"]["diagnostics_json_path"] == str(diag_file)


def test_initial_enabled_parity_across_all_7_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Initial Parameter.enabled in getParameterInfo() must match updateParameters() on defaults."""
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    for tool_cls in tb.tools:
        tool = tool_cls()
        params = tool.getParameterInfo()
        initial_enabled = {p.name: bool(p.enabled) for p in params}
        tool.updateParameters(params)
        after_enabled = {p.name: bool(p.enabled) for p in params}
        assert after_enabled == initial_enabled, (
            f"{tool_cls.__name__} initial enabled state mismatch: {initial_enabled} vs {after_enabled}"
        )


def test_tool3_1_inspect_signature_forwarding_pre_and_post_v12(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tool 3.1 forwards strict_causal_features & min_width_m safely for both pre- and post-v12 signatures."""
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    captured: Dict[str, Dict[str, Any]] = {}

    def _fm_pre_v12(
        transects,
        intersects,
        baseline=None,
        date_field="Date",
        forecast_horizons="2026;2030",
        model_family="Gradient Boosting (HistGBR)",
        out_forecast_banklines=None,
        out_forecast_centerlines=None,
        out_forecast_polygons=None,
        out_hazard_corridor=None,
        out_metrics_table=None,
        out_figures_dir=None,
        *,
        strict_causal_features=False,
    ):
        captured["pre"] = {"strict_causal_features": strict_causal_features}
        return types.SimpleNamespace(banklines_path=out_forecast_banklines)

    def _fm_post_v12(
        transects,
        intersects,
        baseline=None,
        date_field="Date",
        forecast_horizons="2026;2030",
        model_family="Gradient Boosting (HistGBR)",
        out_forecast_banklines=None,
        out_forecast_centerlines=None,
        out_forecast_polygons=None,
        out_hazard_corridor=None,
        out_metrics_table=None,
        out_figures_dir=None,
        *,
        strict_causal_features=False,
        min_width_m=100.0,
    ):
        captured["post"] = {"strict_causal_features": strict_causal_features, "min_width_m": min_width_m}
        return types.SimpleNamespace(banklines_path=out_forecast_banklines)

    ra_pkg = types.ModuleType("river_analysis")
    ra_fc = types.ModuleType("river_analysis.forecasting")
    ra_fc.forecast_migration = _fm_pre_v12
    monkeypatch.setitem(sys.modules, "river_analysis", ra_pkg)
    monkeypatch.setitem(sys.modules, "river_analysis.forecasting", ra_fc)

    t5 = pyt.RiverMigrationForecaster()
    p5 = t5.getParameterInfo()
    pm5 = {p.name: p for p in p5}
    pm5["in_transects"].value = "tr.gpkg"
    pm5["in_intersects"].value = "int.gpkg"
    pm5["in_baseline"].value = "bl.gpkg"
    pm5["out_forecast_banklines"].value = "fb.gpkg"
    pm5["strict_causal_features"].value = True
    pm5["min_width_m"].value = 50.0
    t5.execute(p5, None)
    assert captured["pre"] == {"strict_causal_features": True}

    ra_fc.forecast_migration = _fm_post_v12
    t5.execute(p5, None)
    assert captured["post"] == {"strict_causal_features": True, "min_width_m": 50.0}


def test_cli_auto_enables_show_advanced_options(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Passing advanced CLI flags automatically enables show_advanced_options in run_toolbox_cli."""
    _install_mock_arcpy(monkeypatch)
    from scripts import run_toolbox_cli

    pyt = _load_pyt()
    seen_params: List[Dict[str, Any]] = []

    class _SpyExtractor(pyt.RiverBodyExtractor):
        def updateParameters(self, parameters):
            super().updateParameters(parameters)
            seen_params.append({p.name: (p.value, p.enabled) for p in parameters})

    class _SpyForecaster(pyt.RiverMigrationForecaster):
        def updateParameters(self, parameters):
            super().updateParameters(parameters)
            seen_params.append({p.name: (p.value, p.enabled) for p in parameters})

    yaml_file = tmp_path / "river.yaml"
    yaml_file.write_text("river:\n  id: test\n", encoding="utf-8")

    parser, _ = run_toolbox_cli.build_parser(pyt)
    args_ext = parser.parse_args(
        ["extract", "--use-headless", "--validate-only", "--river-config-yaml", str(yaml_file), "--buffer-km", "15"]
    )
    rc_ext = run_toolbox_cli.run_tool_from_namespace(pyt, _SpyExtractor, args_ext)
    assert rc_ext == 0
    assert seen_params[-1]["show_advanced_options"][0] is True
    assert seen_params[-1]["buffer_km"] == (15.0, True)

    args_fc = parser.parse_args(
        [
            "forecast",
            "--use-headless",
            "--validate-only",
            "--in-transects",
            "tr.gpkg",
            "--in-intersects",
            "int.gpkg",
            "--in-baseline",
            "bl.gpkg",
            "--out-forecast-banklines",
            "fb.gpkg",
            "--strict-causal-features",
            "true",
            "--min-width-m",
            "80",
        ]
    )
    rc_fc = run_toolbox_cli.run_tool_from_namespace(pyt, _SpyForecaster, args_fc)
    assert rc_fc == 0
    assert seen_params[-1]["show_advanced_options"][0] is True
    assert seen_params[-1]["strict_causal_features"] == (True, True)
    assert seen_params[-1]["min_width_m"] == (80.0, True)


def test_core_parameters_expanded_by_default_across_all_7_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """All core/primary parameters must have category=None so they are expanded by default in ArcGIS Pro."""
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    allowed_collapsed = {
        "River Configuration (Optional)",
        "Advanced Options",
        "API Credentials (Optional)",
    }

    expected_top_level = {
        "RiverBodyExtractor": {
            "in_guide_polyline",
            "extraction_mode",
            "imagery_source",
            "start_year",
            "end_year",
            "sensor_type",
            "out_gdb",
            "out_left_bank",
            "out_right_bank",
            "out_polygon",
            "out_centerline",
            "save_monthly",
        },
        "RiverBankChangeAnalysis": {
            "in_left_bank",
            "in_right_bank",
            "date_field",
            "transect_spacing",
            "out_baseline",
            "out_transects",
            "out_intersects",
        },
        "CustomPeriodChangeCalculator": {
            "in_transects",
            "in_intersects",
            "in_baseline",
            "date_field",
            "period_mode",
            "period_combinations",
        },
        "BanklineMorphometricsCalculator": {
            "in_transects",
            "in_intersects",
            "in_baseline",
            "date_field",
            "out_transects",
        },
        "ChannelDynamicsCalculator": {
            "in_transects",
            "period_mode",
            "period_combinations",
        },
        "PlanformBudgetAnalyzer": {
            "in_polygons",
            "date_field",
            "period_mode",
            "period_combinations",
            "in_centerlines",
            "in_reach_segments",
            "lod_m",
            "out_budget_table",
            "out_change_polygons",
            "out_csv_path",
        },
        "RiverMigrationForecaster": {
            "in_transects",
            "in_intersects",
            "in_baseline",
            "date_field",
            "forecast_horizons",
            "model_family",
            "out_forecast_banklines",
            "out_forecast_centerlines",
            "out_forecast_polygons",
            "out_hazard_corridor",
            "out_metrics_table",
            "out_figures_dir",
        },
        "AnomalyPOIDetector": {
            "in_transects",
            "in_intersects",
            "in_planform_budget",
            "in_forecast_diagnostics",
            "out_gpkg",
            "out_geojson",
            "out_csv_dir",
            "lod_multiplier",
            "fdr_q",
            "n_permutations",
            "seed",
        },
        "RiverSummaryStatistics": {
            "in_transects",
            "out_tables_gdb",
            "out_csv_folder",
            "out_figures_dir",
        },
    }

    for tool_cls in tb.tools:
        tool_name = tool_cls.__name__
        params = tool_cls().getParameterInfo()
        top_level_names = {p.name for p in params if p.category is None}
        assert top_level_names == expected_top_level[tool_name], (
            f"{tool_name} top-level expanded params mismatch: {top_level_names} vs {expected_top_level[tool_name]}"
        )
        for p in params:
            if p.category is not None:
                assert p.category in allowed_collapsed, (
                    f"{tool_name}.{p.name} uses disallowed collapsed category {p.category!r}"
                )


def test_zero_article_jargon_and_cloud_stac_documented_in_xml_and_descriptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """User-facing descriptions and all 8 XML metadata files must contain zero 'Article ' jargon."""
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    assert "Article " not in tb.description
    for tool_cls in tb.tools:
        tool = tool_cls()
        assert "Article " not in tool.description, f"{tool_cls.__name__}.description contains 'Article '"
        assert "Environments:" in tool.description, f"{tool_cls.__name__}.description should document Environments"

    xml_files = [os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.pyt.xml")] + [
        os.path.join(TOOLBOX_DIR, f"RiverAnalysisTools.{cls.__name__}.pyt.xml") for cls in tb.tools
    ]
    for xml_path in xml_files:
        content = open(xml_path, "r", encoding="utf-8").read()
        assert "Article " not in content, f"{os.path.basename(xml_path)} still contains 'Article ' reference"

    # Tool 1.1 XML must clearly explain Cloud STAC free sources & Environments
    rbe_xml = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.RiverBodyExtractor.pyt.xml")
    rbe_root = ET.parse(rbe_xml).getroot()
    summary_text = rbe_root.findtext(".//tool/summary") or ""
    assert "Element 84 Earth Search" in summary_text
    assert "Microsoft Planetary Computer" in summary_text
    assert "ArcGIS Pro Environments" in summary_text

    mode_param = rbe_root.find(".//parameters/param[@name='extraction_mode']")
    assert mode_param is not None
    mode_dref = mode_param.findtext("dialogReference") or ""
    assert "Element 84 Earth Search" in mode_dref
    assert "Microsoft Planetary Computer" in mode_dref
    assert "Cloud STAC (Sentinel-2 &amp; Landsat)" in mode_dref or "Cloud STAC (Sentinel-2 & Landsat)" in mode_dref

    # Every tool XML summary must document ArcGIS Pro Environments
    for tool_cls in tb.tools:
        xml_path = os.path.join(TOOLBOX_DIR, f"RiverAnalysisTools.{tool_cls.__name__}.pyt.xml")
        root = ET.parse(xml_path).getroot()
        summary = root.findtext(".//tool/summary") or ""
        assert "ArcGIS Pro Environments" in summary, f"{tool_cls.__name__} XML missing Environments documentation"


def test_tool1_1_clean_labels_legacy_compatibility_and_native_river_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Verifies clean dropdown labels, legacy string compatibility, and native River Config params."""
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tool = pyt.RiverBodyExtractor()
    params = tool.getParameterInfo()
    pm = {p.name: p for p in params}

    # Clean dropdown labels
    assert pm["extraction_mode"].filter.list == [
        "Cloud STAC (Sentinel-2 & Landsat)",
        "Direct Download (Copernicus CDSE + USGS M2M)",
        "Local Imagery Folder",
    ]

    # Backward-compatible mode normalization for legacy strings
    assert pyt._normalize_extraction_mode("Cloud STAC - Sentinel-2 & Landsat (Recommended - No Token Required)") == "nogee_stac"
    assert pyt._normalize_extraction_mode("Local Pre-Downloaded Imagery Folder") == "local_tiles"
    assert pyt._normalize_extraction_mode("Direct Download (Copernicus CDSE + USGS M2M)") == "m2m_download"
    assert pyt._normalize_extraction_mode("Cloud STAC (Sentinel-2 & Landsat)") == "nogee_stac"
    assert pyt._normalize_extraction_mode("Local Imagery Folder") == "local_tiles"

    # Native River Configuration parameters present under River Configuration (Optional) and enabled by default
    native_cfg_names = (
        "river_config_yaml",
        "season_start",
        "season_end",
        "exclude_months",
        "max_cloud_cover_pct",
        "otsu_rail_min",
        "otsu_rail_max",
        "exclusion_polygons",
        "min_channel_clearance_m",
        "export_config_yaml",
    )
    for cname in native_cfg_names:
        assert cname in pm, f"Missing native River Config parameter: {cname}"
        assert pm[cname].category == "River Configuration (Optional)"
        assert pm[cname].enabled is True

    assert pm["exclusion_polygons"].datatype == "GPFeatureLayer"
    assert pm["exclusion_polygons"].filter.list == ["Polygon"]
    assert pm["export_config_yaml"].datatype == "DEFile"
    assert pm["export_config_yaml"].direction == "Output"

    # Validation checks on native River Configuration fields
    pm["in_guide_polyline"].value = "guide_utm43n.shp"
    pm["season_start"].value = "13-45"
    pm["season_end"].value = "bad-date"
    pm["max_cloud_cover_pct"].value = 150.0
    pm["otsu_rail_min"].value = 0.25
    pm["otsu_rail_max"].value = 0.10
    pm["min_channel_clearance_m"].value = -5.0
    pm["export_config_yaml"].value = str(tmp_path / "config.txt")
    tool.updateMessages(params)
    assert pm["season_start"].hasError()
    assert pm["season_end"].hasError()
    assert pm["max_cloud_cover_pct"].hasError()
    assert pm["otsu_rail_min"].hasError()
    assert pm["min_channel_clearance_m"].hasError()
    assert pm["export_config_yaml"].hasError()

    # Valid values clear all errors and forward cleanly to extract_banklines
    pm["season_start"].value = "01-01"
    pm["season_end"].value = "12-31"
    pm["exclude_months"].value = "6,7,8,9"
    pm["max_cloud_cover_pct"].value = 35.0
    pm["otsu_rail_min"].value = -0.05
    pm["otsu_rail_max"].value = 0.20
    pm["exclusion_polygons"].value = "exclusions.shp"
    pm["min_channel_clearance_m"].value = 25.0
    pm["export_config_yaml"].value = str(tmp_path / "exported_river.yaml")
    tool.updateMessages(params)
    assert not any(p.hasError() for p in params)

    captured: Dict[str, Any] = {}

    class _FakeCreds:
        def redacted_dict(self) -> Dict[str, Any]:
            return {"status": "redacted"}

    class _FakeCredsCls:
        @classmethod
        def resolve(cls, **kwargs: Any) -> _FakeCreds:
            return _FakeCreds()

    def _fake_extract(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return types.SimpleNamespace(left_count=1, right_count=1, years_extracted=[2022])

    ra_pkg = types.ModuleType("river_analysis")
    ra_creds = types.ModuleType("river_analysis.credentials")
    ra_creds.CredentialsConfig = _FakeCredsCls
    ra_ext = types.ModuleType("river_analysis.extraction")
    ra_ext.extract_banklines = _fake_extract
    monkeypatch.setitem(sys.modules, "river_analysis", ra_pkg)
    monkeypatch.setitem(sys.modules, "river_analysis.credentials", ra_creds)
    monkeypatch.setitem(sys.modules, "river_analysis.extraction", ra_ext)

    tool.execute(params, None)
    assert captured["source_mode"] == "nogee_stac"
    assert captured["season_start"] == "01-01"
    assert captured["season_end"] == "12-31"
    assert captured["exclude_months"] == "6,7,8,9"
    assert captured["max_cloud_cover_pct"] == 35.0
    assert captured["otsu_rail_min"] == -0.05
    assert captured["otsu_rail_max"] == 0.20
    assert captured["exclusion_polygons"] == "exclusions.shp"
    assert captured["min_channel_clearance_m"] == 25.0
    assert captured["export_config_yaml"] == str(tmp_path / "exported_river.yaml")


def test_arcgis_pro_environments_support(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Verifies parallelProcessingFactor, overwriteOutput, and outputCoordinateSystem env helpers."""
    mock_arcpy = _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()

    # parallelProcessingFactor honored when parallel_cores == -1
    mock_arcpy.env.parallelProcessingFactor = "0"
    assert pyt._resolve_parallel_workers(-1) == 1
    mock_arcpy.env.parallelProcessingFactor = "3"
    assert pyt._resolve_parallel_workers(-1) == 3
    mock_arcpy.env.parallelProcessingFactor = "50%"
    assert pyt._resolve_parallel_workers(-1) >= 1
    # Explicit parallel_cores overrides env
    assert pyt._resolve_parallel_workers(6) == 6

    # overwriteOutput=False blocks overwriting existing file
    existing = tmp_path / "existing.yaml"
    existing.write_text("ok", encoding="utf-8")
    mock_arcpy.env.overwriteOutput = False
    with pytest.raises(FileExistsError):
        pyt._check_overwrite_output([str(existing)])
    mock_arcpy.env.overwriteOutput = True
    pyt._check_overwrite_output([str(existing)])

    # outputCoordinateSystem extraction
    mock_arcpy.env.outputCoordinateSystem = types.SimpleNamespace(factoryCode=32644)
    assert pyt._get_env_output_crs() == "EPSG:32644"
    mock_arcpy.env.outputCoordinateSystem = None
    assert pyt._get_env_output_crs() is None


def test_every_valuelist_option_and_local_imagery_formats_documented_in_xml(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every static ValueList dropdown option across all 7 tools must be explained in its XML dialogReference,
    and Local Imagery Folder / imagery_source must clearly document supported local .tif formats."""
    import html as _html

    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    checked_valuelist_params = []
    for tool_cls in tb.tools:
        tool_name = tool_cls.__name__
        xml_path = os.path.join(TOOLBOX_DIR, f"RiverAnalysisTools.{tool_name}.pyt.xml")
        root = ET.parse(xml_path).getroot()

        for p in tool_cls().getParameterInfo():
            flt = getattr(p, "filter", None)
            if getattr(flt, "type", None) == "ValueList" and getattr(flt, "list", None):
                checked_valuelist_params.append(f"{tool_name}.{p.name}")
                xp = root.find(f".//parameters/param[@name='{p.name}']")
                assert xp is not None, f"Missing XML param node for {tool_name}.{p.name}"
                dref_raw = xp.findtext("dialogReference") or ""
                dref = _html.unescape(dref_raw)
                assert "<ul>" in dref_raw and "<li>" in dref_raw, (
                    f"{tool_name}.{p.name} dialogReference should list dropdown choices with <ul>/<li>"
                )
                for option in flt.list:
                    assert str(option) in dref, (
                        f"Dropdown option {option!r} missing from {tool_name}.{p.name} dialogReference"
                    )

    # Sanity check: all 14 static ValueList parameters across the 7 tools were inspected
    assert len(checked_valuelist_params) >= 14, (
        f"Expected at least 14 ValueList parameters across 7 tools, found {checked_valuelist_params}"
    )

    # Verify Local Imagery Folder and imagery_source clearly document all modes and supported local .tif formats
    rbe_root = ET.parse(
        os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.RiverBodyExtractor.pyt.xml")
    ).getroot()
    ext_mode_dref = _html.unescape(
        rbe_root.findtext(".//parameters/param[@name='extraction_mode']/dialogReference") or ""
    )
    img_src_dref = _html.unescape(
        rbe_root.findtext(".//parameters/param[@name='imagery_source']/dialogReference") or ""
    )

    for text_label, text_val in (("extraction_mode", ext_mode_dref), ("imagery_source", img_src_dref)):
        assert "Local Imagery Folder" in text_val, f"{text_label} must explain Local Imagery Folder"
        assert "1-band binary" in text_val and "1 = water" in text_val, (
            f"{text_label} must explain 1-band binary water mask format (1 = water)"
        )
        assert "multi-band optical" in text_val, f"{text_label} must explain multi-band optical GeoTIFFs"
        assert "*_masks.tif" in text_val and "*_nogee_polys.geojson" in text_val, (
            f"{text_label} must explain pre-generated *_masks.tif / *_nogee_polys.geojson caches"
        )

    assert ".tif" in img_src_dref
    assert "Cloud STAC (Sentinel-2 & Landsat)" in img_src_dref
    assert "Direct Download (Copernicus CDSE + USGS M2M)" in img_src_dref


def test_river_body_extractor_forwards_hardware_auto_and_env_workers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Verifies parallel_cores=-1 forwards None (auto) when parallelProcessingFactor is unset, and 1 when '0'."""
    mock_arcpy = _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tool = pyt.RiverBodyExtractor()
    params = tool.getParameterInfo()
    pm = {p.name: p for p in params}
    pm["in_guide_polyline"].value = "guide_utm43n.shp"
    pm["out_gdb"].value = str(tmp_path / "out.gpkg")
    pm["start_year"].value = 2018
    pm["end_year"].value = 2020
    pm["parallel_cores"].value = -1

    captured: Dict[str, Any] = {}

    class _FakeCreds:
        def redacted_dict(self) -> Dict[str, Any]:
            return {"status": "ok"}

    class _FakeCredsCls:
        @classmethod
        def resolve(cls, **kwargs: Any) -> _FakeCreds:
            return _FakeCreds()

    def _fake_extract(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return types.SimpleNamespace(left_count=1, right_count=1, years_extracted=[2018, 2019, 2020])

    ra_pkg = types.ModuleType("river_analysis")
    ra_creds = types.ModuleType("river_analysis.credentials")
    ra_creds.CredentialsConfig = _FakeCredsCls
    ra_ext = types.ModuleType("river_analysis.extraction")
    ra_ext.extract_banklines = _fake_extract
    monkeypatch.setitem(sys.modules, "river_analysis", ra_pkg)
    monkeypatch.setitem(sys.modules, "river_analysis.credentials", ra_creds)
    monkeypatch.setitem(sys.modules, "river_analysis.extraction", ra_ext)

    mock_arcpy.env.parallelProcessingFactor = None
    captured.clear()
    tool.execute(params, None)
    assert captured["max_workers"] is None
    assert captured["max_tile_workers"] is None
    assert captured["max_chunk_workers"] is None
    assert captured["parallel_years"] is None

    mock_arcpy.env.parallelProcessingFactor = "0"
    captured.clear()
    tool.execute(params, None)
    assert captured["max_workers"] == 1
    assert captured["max_tile_workers"] == 1
    assert captured["max_chunk_workers"] == 1
    assert captured["parallel_years"] == 1


def test_tool1_1_exclude_months_validation_and_empty_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validates exclude_months parsing, error messages, and empty effective window rejection."""
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()

    # Direct helper checks
    assert pyt._validate_exclude_months_text("") is None
    assert pyt._validate_exclude_months_text("6,7,8,9") is None
    assert pyt._validate_exclude_months_text("Jun, July, sep") is None
    assert pyt._parse_exclude_months_text("9, 6, Jun, 12")[0] == [6, 9, 12]
    assert pyt._validate_exclude_months_text("0") is not None
    assert pyt._validate_exclude_months_text("13") is not None
    assert pyt._validate_exclude_months_text("-1") is not None
    assert pyt._validate_exclude_months_text("invalid_month") is not None

    assert pyt._months_in_season_window("10-15", "11-30") == [10, 11]
    assert pyt._months_in_season_window("11-15", "02-15") == [11, 12, 1, 2]
    assert pyt._months_in_season_window("03-15", "03-14") == list(range(1, 13))

    tool = pyt.RiverBodyExtractor()
    params = tool.getParameterInfo()
    pm = {p.name: p for p in params}
    pm["in_guide_polyline"].value = "guide_utm43n.shp"

    # Invalid token rejected
    pm["exclude_months"].value = "6,15"
    tool.updateMessages(params)
    assert pm["exclude_months"].hasError()

    # Same-year empty effective window rejected
    pm["season_start"].value = "06-01"
    pm["season_end"].value = "08-31"
    pm["exclude_months"].value = "6,7,8"
    tool.updateMessages(params)
    assert pm["exclude_months"].hasError()

    # Cross-year empty effective window rejected
    pm["season_start"].value = "11-15"
    pm["season_end"].value = "02-15"
    pm["exclude_months"].value = "11,12,1,2"
    tool.updateMessages(params)
    assert pm["exclude_months"].hasError()

    # Bimodal exclusion over full year leaves active months -> valid
    pm["season_start"].value = "01-01"
    pm["season_end"].value = "12-31"
    pm["exclude_months"].value = "3,4,5,10,11,12"
    tool.updateMessages(params)
    assert not pm["exclude_months"].hasError()

    # Excluding months outside window is allowed (no-op)
    pm["season_start"].value = "10-15"
    pm["season_end"].value = "11-30"
    pm["exclude_months"].value = "6,7,8,9"
    tool.updateMessages(params)
    assert not pm["exclude_months"].hasError()

    # XML metadata must include exclude_months
    rbe_xml = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.RiverBodyExtractor.pyt.xml")
    root = ET.parse(rbe_xml).getroot()
    xp = root.find(".//parameters/param[@name='exclude_months']")
    assert xp is not None
    assert xp.attrib["datatype"] == "GPString"
    assert xp.attrib["type"] == "Optional"



