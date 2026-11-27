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
PYT_PATH = os.path.join(REPO_ROOT, "RiverAnalysisTools.pyt")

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

    field_names = fields or ["OBJECTID", "Shape", "Year", "DSAS_date", "NBM_2000_2024_L_m", "NBM_2000_2024_R_m"]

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
    assert len(tb.tools) == 8

    expected = [
        ("RiverStaticDatumBuilder", "0a. Build River Static Reference Datum", "1. Data Acquisition & Bankline Extraction"),
        ("RiverBodyExtractor", "0b. Automated River Bankline Extractor (9-Step Engine)", "1. Data Acquisition & Bankline Extraction"),
        ("RiverBankChangeAnalysis", "1. River Bank Change Analysis", "2. Historical Change & Morphodynamics"),
        ("CustomPeriodChangeCalculator", "2. Custom Period Change Calculator", "2. Historical Change & Morphodynamics"),
        ("BanklineMorphometricsCalculator", "3. Bankline Morphometrics & Kinematics Calculator", "2. Historical Change & Morphodynamics"),
        ("ChannelDynamicsCalculator", "4. Fluvial Regime & Channel Dynamics Classifier", "2. Historical Change & Morphodynamics"),
        ("RiverMigrationForecaster", "5. River Channel Migration Forecaster", "3. Forecasting & Reporting"),
        ("RiverSummaryStatistics", "6. River Summary Statistics & Visual Insights Generator", "3. Forecasting & Reporting"),
    ]
    actual = [(cls.__name__, cls().label, cls().category) for cls in tb.tools]
    assert actual == expected


def test_all_xml_metadata_100_percent_parameter_correspondence(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tb = pyt.Toolbox()

    master_xml = os.path.join(REPO_ROOT, "RiverAnalysisTools.pyt.xml")
    assert os.path.isfile(master_xml)
    master_tree = ET.parse(master_xml)
    assert master_tree.getroot().find(".//toolbox").attrib["alias"] == "RiverAnalysisTools"

    for tool_cls in tb.tools:
        tool_name = tool_cls.__name__
        tool = tool_cls()
        params = tool.getParameterInfo()

        xml_path = os.path.join(REPO_ROOT, f"RiverAnalysisTools.{tool_name}.pyt.xml")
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


def test_tool0b_secret_parameters_use_gpstringhidden_and_sar_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()
    tool = pyt.RiverBodyExtractor()
    pm = {p.name: p for p in tool.getParameterInfo()}

    for secret_name in ("cdse_client_secret", "cdse_password", "usgs_app_token", "pc_subscription_key"):
        assert secret_name in pm
        assert pm[secret_name].datatype == "GPStringHidden"
        assert pm[secret_name].category == "API Credentials & Authentication"

    for non_secret in ("credentials_json_file", "cdse_client_id", "cdse_username", "usgs_username", "gee_project_id"):
        assert non_secret in pm
        assert pm[non_secret].category == "API Credentials & Authentication"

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


def test_tool0b_update_parameters_and_messages_modes_and_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    _install_mock_arcpy(monkeypatch)
    # Clear any ambient credential env vars for deterministic testing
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
        "GEE_PROJECT_ID",
        "EARTHENGINE_PROJECT",
        "GOOGLE_CLOUD_PROJECT",
    ):
        monkeypatch.delenv(var, raising=False)

    pyt = _load_pyt()
    tool = pyt.RiverBodyExtractor()
    params = tool.getParameterInfo()
    pm = {p.name: p for p in params}

    # 1. Zero-GEE STAC mode: requires no credentials; works with river_config_yaml alone
    yaml_file = tmp_path / "river.yaml"
    yaml_file.write_text("river:\n  id: test\n", encoding="utf-8")
    pm["river_config_yaml"].value = str(yaml_file)
    pm["extraction_mode"].value = "Zero-GEE Cloud STAC (Recommended - No Token Required)"
    tool.updateParameters(params)
    assert pm["imagery_source"].enabled is False
    assert pm["cdse_client_secret"].enabled is False
    assert pm["gee_project_id"].enabled is False
    assert pm["pc_subscription_key"].enabled is True
    tool.updateMessages(params)
    assert not any(p.hasError() for p in params)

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
    assert pm["gee_project_id"].enabled is False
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

    # 5. GEE mode requires gee_project_id (explicit, JSON, or env var)
    pm["credentials_json_file"].value = None
    pm["extraction_mode"].value = "Google Earth Engine (GEE Cloud)"
    tool.updateParameters(params)
    assert pm["gee_project_id"].enabled is True
    assert pm["cdse_client_id"].enabled is False
    tool.updateMessages(params)
    assert pm["gee_project_id"].hasError()

    monkeypatch.setenv("GEE_PROJECT_ID", "ee-test-project")
    tool.updateMessages(params)
    assert not pm["gee_project_id"].hasError()

    # 6. Local mode requires imagery_source and disables all credential fields
    pm["extraction_mode"].value = "Local Pre-Downloaded Imagery Folder"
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
    pm["barrier_relief_m"].value = -10.0
    tool.updateMessages(params)
    assert pm["start_year"].hasError()
    assert pm["buffer_km"].hasError()
    assert pm["trim_km"].hasError()
    assert pm["min_area_ha"].hasError()
    assert pm["barrier_relief_m"].hasError()


def test_tool0a_and_tools1_to_6_validation_and_updates(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_arcpy(monkeypatch)
    pyt = _load_pyt()

    # Tool 0a: RiverStaticDatumBuilder
    t0a = pyt.RiverStaticDatumBuilder()
    p0a = t0a.getParameterInfo()
    pm0a = {p.name: p for p in p0a}
    pm0a["river_preset"].value = "brahmaputra_jamuna"
    pm0a["river_preset"].altered = True
    t0a.updateParameters(p0a)
    assert pm0a["river_id"].value == "brahmaputra_jamuna"
    assert pm0a["start_lonlat"].enabled is False
    pm0a["overlap_km"].value = 80.0
    pm0a["tile_length_km"].value = 60.0
    t0a.updateMessages(p0a)
    assert pm0a["overlap_km"].hasError()

    # Tool 1: RiverBankChangeAnalysis
    t1 = pyt.RiverBankChangeAnalysis()
    p1 = t1.getParameterInfo()
    p1[1].value = "right_bank.shp"
    t1.updateParameters(p1)
    assert "Year" in p1[2].filter.list
    assert p1[2].value == "DSAS_date"

    # Also verify fallback to 'Year' when DSAS_date is absent
    _install_mock_arcpy(monkeypatch, fields=["OBJECTID", "Shape", "Year"])
    pyt_yr = _load_pyt()
    t1_yr = pyt_yr.RiverBankChangeAnalysis()
    p1_yr = t1_yr.getParameterInfo()
    p1_yr[1].value = "right_bank.shp"
    t1_yr.updateParameters(p1_yr)
    assert p1_yr[2].value == "Year"

    # Tool 2: CustomPeriodChangeCalculator
    t2 = pyt.CustomPeriodChangeCalculator()
    p2 = t2.getParameterInfo()
    p2[0].value = "transects.shp"
    p2[1].value = "intersects.shp"
    p2[4].value = "All Consecutive Periods (Step-by-Step)"
    p2[4].altered = True
    t2.updateParameters(p2)
    assert p2[5].values == [["2000", "2012"], ["2012", "2024"]]
    t2.updateMessages(p2)
    assert not p2[5].hasError()
    p2[5].values = [["2024", "2000"]]
    t2.updateMessages(p2)
    assert p2[5].hasError()

    # Tool 5: RiverMigrationForecaster invalid horizon
    t5 = pyt.RiverMigrationForecaster()
    p5 = t5.getParameterInfo()
    p5[4].value = "1800;2050"
    t5.updateMessages(p5)
    assert p5[4].hasError()


def test_cli_help_and_validate_only(tmp_path: Any) -> None:
    cli_path = os.path.join(REPO_ROOT, "scripts", "run_toolbox_cli.py")
    res_help = subprocess.run([sys.executable, cli_path, "--help"], capture_output=True, text=True, check=False)
    assert res_help.returncode == 0
    assert "RiverAnalysisTools CLI" in res_help.stdout

    res_list = subprocess.run([sys.executable, cli_path, "--list-tools"], capture_output=True, text=True, check=False)
    assert res_list.returncode == 0
    assert "RiverStaticDatumBuilder" in res_list.stdout
    assert "RiverBodyExtractor" in res_list.stdout

    for subcmd in ("static-datum", "extract", "bank-change", "custom-period", "morphometrics", "dynamics", "forecast", "summary"):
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
            "Zero-GEE Cloud STAC (Recommended - No Token Required)",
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


def test_all_8_tools_delegate_to_river_analysis_signatures(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Verifies thin adapter execute() across all 8 tools against exact river_analysis signatures."""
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

    from dataclasses import dataclass

    @dataclass(frozen=True)
    class _FakeRiverDatumSpec:
        river_id: str
        river_name: str
        start_lonlat: Any
        end_lonlat: Any
        bounds_wgs84: Any
        waypoints_lonlat: Any
        expected_flow_vector: Any
        expected_flow_direction_deg: float
        closing_iterations: int = 4
        dry_land_cost: float = 150.0
        belt_cost_scale: float = 2.5

    ra_pkg = types.ModuleType("river_analysis")
    ra_creds = types.ModuleType("river_analysis.credentials")
    ra_creds.CredentialsConfig = _FakeCredsCls
    ra_datum = types.ModuleType("river_analysis.datum")
    ra_datum.RiverDatumSpec = _FakeRiverDatumSpec
    ra_datum.build_static_datum = _rec("build_static_datum", {"centerline_geojson": str(tmp_path / "cl.geojson")})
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
    ra_morph.compute_morphometrics = _rec("compute_morphometrics", {"out_transects": "morph.gpkg"})
    ra_dyn = types.ModuleType("river_analysis.dynamics")
    ra_dyn.classify_channel_dynamics = _rec("classify_channel_dynamics", {"periods": ["2000_2024"]})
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
        ("river_analysis.datum", ra_datum),
        ("river_analysis.extraction", ra_ext),
        ("river_analysis.change", ra_chg),
        ("river_analysis.morphometrics", ra_morph),
        ("river_analysis.dynamics", ra_dyn),
        ("river_analysis.forecasting", ra_fc),
        ("river_analysis.reporting", ra_rep),
    ):
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)

    pyt = _load_pyt()

    # 0a preset & custom RiverDatumSpec check
    t0a = pyt.RiverStaticDatumBuilder()
    p0a = t0a.getParameterInfo()
    p0a[0].value = "brahmaputra_jamuna"
    p0a[1].value = "brahmaputra_jamuna"
    t0a.execute(p0a, None)
    assert calls["build_static_datum"]["kwargs"]["river_id"] == "brahmaputra_jamuna"
    assert calls["build_static_datum"]["kwargs"]["station_spacing_m"] == 500.0

    p0a_c = t0a.getParameterInfo()
    pm0a_c = {p.name: p for p in p0a_c}
    pm0a_c["river_id"].value = "custom_test"
    pm0a_c["start_lonlat"].value = "80.0, 25.0"
    pm0a_c["end_lonlat"].value = "82.0, 24.5"
    t0a.execute(p0a_c, None)
    assert isinstance(calls["build_static_datum"]["kwargs"]["spec"], _FakeRiverDatumSpec)
    assert calls["build_static_datum"]["kwargs"]["spec"].river_id == "custom_test"

    # 0b source_mode mapping check
    assert set(pyt.EXTRACTION_MODE_TO_SOURCE_MODE.values()) == {"nogee_stac", "m2m_download", "gee", "local_tiles"}
    t0b = pyt.RiverBodyExtractor()
    p0b = t0b.getParameterInfo()
    pm0b = {p.name: p for p in p0b}
    pm0b["in_guide_polyline"].value = "guide.shp"
    pm0b["extraction_mode"].value = pyt.EXTRACTION_MODES[1]
    pm0b["usgs_app_token"].value = "secret-tok"
    pm0b["gee_project_id"].value = "ee-proj"
    t0b.execute(p0b, None)
    assert calls["CredentialsConfig.resolve"]["usgs_token"] == "secret-tok"
    assert calls["CredentialsConfig.resolve"]["gee_project"] == "ee-proj"
    assert calls["extract_banklines"]["kwargs"]["source_mode"] == "m2m_download"
    assert calls["extract_banklines"]["kwargs"]["guide_polyline"] == "guide.shp"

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

    # 3
    t3 = pyt.BanklineMorphometricsCalculator()
    p3 = t3.getParameterInfo()
    p3[0].value = "tr.gpkg"
    p3[1].value = "int.gpkg"
    p3[2].value = "bl.gpkg"
    p3[3].value = "Year"
    t3.execute(p3, None)
    assert calls["compute_morphometrics"]["kwargs"]["out_transects"] == "tr.gpkg"

    # 4
    t4 = pyt.ChannelDynamicsCalculator()
    p4 = t4.getParameterInfo()
    p4[0].value = "tr.gpkg"
    p4[2].values = [["2000", "2024"]]
    t4.execute(p4, None)
    assert calls["classify_channel_dynamics"]["kwargs"]["period_combinations"] == [("2000", "2024")]

    # 5
    t5 = pyt.RiverMigrationForecaster()
    p5 = t5.getParameterInfo()
    p5[0].value = "tr.gpkg"
    p5[1].value = "int.gpkg"
    p5[2].value = "bl.gpkg"
    p5[3].value = "Year"
    p5[6].value = "fb.gpkg"
    t5.execute(p5, None)
    assert calls["forecast_migration"]["kwargs"]["forecast_horizons"] == "2026;2030;2035;2040;2050"
    assert calls["forecast_migration"]["kwargs"]["out_forecast_banklines"] == "fb.gpkg"

    # 6
    t6 = pyt.RiverSummaryStatistics()
    p6 = t6.getParameterInfo()
    p6[0].value = "tr.gpkg"
    p6[2].value = str(tmp_path / "csv")
    p6[3].value = str(tmp_path / "figs")
    t6.execute(p6, None)
    assert calls["generate_summary_statistics"]["kwargs"]["out_tables_path"] == "tr.gpkg"
    assert calls["generate_insight_plots"]["kwargs"]["out_figures_dir"] == str(tmp_path / "figs")

