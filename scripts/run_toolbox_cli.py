# -*- coding: utf-8 -*-
"""
scripts/run_toolbox_cli.py
==========================
Headless & ArcPy-compatible Command-Line Interface for ALL tools in
`RiverAnalysisTools.pyt`.

Automatically reflects every tool's `getParameterInfo()` into clean CLI flags,
supports `--validate-only` (running `updateParameters()` and `updateMessages()`),
and delegates execution cleanly through `RiverAnalysisTools.pyt` (using ArcPy if
available, or seamlessly falling back to `river_analysis` / `utils_arcpy_shim`).

Compatible with Python 3.9 - 3.13+.
"""

from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLBOX_DIR = os.path.join(REPO_ROOT, "toolbox")
PYT_PATH = os.path.join(TOOLBOX_DIR, "RiverAnalysisTools.pyt")
SRC_DIR = os.path.join(REPO_ROOT, "src")
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
ENGINES_DIR = os.path.join(SCRIPTS_DIR, "arcpy_engines")

for _p in (SRC_DIR, ENGINES_DIR, SCRIPTS_DIR, REPO_ROOT):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)


TOOL_ALIASES: Dict[str, str] = {
    "1.1": "RiverBodyExtractor",
    "extract": "RiverBodyExtractor",
    "RiverBodyExtractor": "RiverBodyExtractor",
    "2.1": "RiverBankChangeAnalysis",
    "2A.1": "RiverBankChangeAnalysis",
    "1": "RiverBankChangeAnalysis",
    "bank-change": "RiverBankChangeAnalysis",
    "RiverBankChangeAnalysis": "RiverBankChangeAnalysis",
    "2.2": "CustomPeriodChangeCalculator",
    "2A.2": "CustomPeriodChangeCalculator",
    "2": "CustomPeriodChangeCalculator",
    "custom-period": "CustomPeriodChangeCalculator",
    "CustomPeriodChangeCalculator": "CustomPeriodChangeCalculator",
    "2.3": "BanklineMorphometricsCalculator",
    "2A.3": "BanklineMorphometricsCalculator",
    "3": "BanklineMorphometricsCalculator",
    "morphometrics": "BanklineMorphometricsCalculator",
    "BanklineMorphometricsCalculator": "BanklineMorphometricsCalculator",
    "2.4": "ChannelDynamicsCalculator",
    "2A.4": "ChannelDynamicsCalculator",
    "4": "ChannelDynamicsCalculator",
    "dynamics": "ChannelDynamicsCalculator",
    "ChannelDynamicsCalculator": "ChannelDynamicsCalculator",
    "2.5": "PlanformBudgetAnalyzer",
    "2B.1": "PlanformBudgetAnalyzer",
    "planform-budget": "PlanformBudgetAnalyzer",
    "planform": "PlanformBudgetAnalyzer",
    "PlanformBudgetAnalyzer": "PlanformBudgetAnalyzer",
    "3.1": "RiverMigrationForecaster",
    "5": "RiverMigrationForecaster",
    "forecast": "RiverMigrationForecaster",
    "RiverMigrationForecaster": "RiverMigrationForecaster",
    "3.2": "AnomalyPOIDetector",
    "anomalies": "AnomalyPOIDetector",
    "AnomalyPOIDetector": "AnomalyPOIDetector",
    "3.3": "RiverSummaryStatistics",
    "6": "RiverSummaryStatistics",
    "summary": "RiverSummaryStatistics",
    "RiverSummaryStatistics": "RiverSummaryStatistics",
}

TOOL_PRIMARY_COMMAND: Dict[str, str] = {
    "RiverBodyExtractor": "extract",
    "RiverBankChangeAnalysis": "bank-change",
    "CustomPeriodChangeCalculator": "custom-period",
    "BanklineMorphometricsCalculator": "morphometrics",
    "ChannelDynamicsCalculator": "dynamics",
    "PlanformBudgetAnalyzer": "planform-budget",
    "RiverMigrationForecaster": "forecast",
    "AnomalyPOIDetector": "anomalies",
    "RiverSummaryStatistics": "summary",
}


def load_toolbox_module(use_headless: bool = False) -> Any:
    """Loads `RiverAnalysisTools.pyt` cleanly, optionally forcing headless shim mode."""
    if use_headless and "arcpy" not in sys.modules:
        try:
            from scripts.arcpy_engines import utils_arcpy_shim as shim  # type: ignore

            sys.modules["arcpy"] = shim  # type: ignore
        except ImportError:
            pass

    loader = importlib.machinery.SourceFileLoader("river_analysis_tools_pyt", PYT_PATH)
    spec = importlib.util.spec_from_loader("river_analysis_tools_pyt", loader)
    if spec is None:
        raise RuntimeError(f"Failed to load toolbox spec from {PYT_PATH}")
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _coerce_param_value(param: Any, raw: Any) -> Any:
    """Coerces CLI string values to the Parameter's expected Python type."""
    if raw is None:
        return None
    dt = param.datatype
    dt_str = ";".join(dt) if isinstance(dt, (list, tuple)) else str(dt)
    if "GPBoolean" in dt_str:
        if isinstance(raw, bool):
            return raw
        s = str(raw).strip().lower()
        if s in ("true", "1", "yes", "y", "on"):
            return True
        if s in ("false", "0", "no", "n", "off"):
            return False
        raise ValueError(f"Invalid boolean for --{param.name}: {raw!r}")
    if "GPLong" in dt_str:
        if str(raw).strip().lower() in ("", "none", "null"):
            return None
        return int(raw)
    if "GPDouble" in dt_str:
        if str(raw).strip().lower() in ("", "none", "null", "auto", "disable", "disabled", "off"):
            return None
        return float(raw)
    if "GPValueTable" in dt_str and isinstance(raw, str):
        # Accept JSON list or semicolon-separated pairs "2000 2010; 2010 2020"
        s = raw.strip()
        if s.startswith("["):
            return json.loads(s)
        rows = []
        for item in s.split(";"):
            parts = item.strip().split()
            if len(parts) >= 2:
                rows.append([parts[0], parts[1]])
        return rows
    return raw


class _CLIMessages:
    """Minimal ArcPy-compatible messages collector for tool `execute()`."""

    def addMessage(self, msg: str) -> None:
        print(msg, flush=True)

    def addWarningMessage(self, msg: str) -> None:
        print(f"WARNING: {msg}", flush=True)

    def addErrorMessage(self, msg: str) -> None:
        print(f"ERROR: {msg}", file=sys.stderr, flush=True)


PERIOD_MODE_ALIASES: Dict[str, str] = {
    "consecutive": "All Consecutive Periods (Step-by-Step)",
    "step_by_step": "All Consecutive Periods (Step-by-Step)",
    "to_recent": "All Historical Periods to Most Recent",
    "all_pairwise": "All Possible Pairwise Combinations",
    "pairwise": "All Possible Pairwise Combinations",
    "custom": "Custom Selection (Specify in Table Below)",
}

PLANFORM_PERIOD_MODE_ALIASES: Dict[str, str] = {
    "consecutive": "Consecutive",
    "to_recent": "To Recent",
    "all_pairwise": "All Pairwise",
    "pairwise": "All Pairwise",
    "custom": "Custom",
}


def build_parser(pyt_mod: Any) -> Tuple[argparse.ArgumentParser, Dict[str, Any]]:
    """Builds the top-level CLI parser with subcommands for all toolbox tools."""
    tb = pyt_mod.Toolbox()
    tool_classes: Dict[str, Any] = {cls.__name__: cls for cls in tb.tools}

    parser = argparse.ArgumentParser(
        prog="run_toolbox_cli.py",
        description=(
            "RiverAnalysisTools CLI: Run any ArcGIS Pro Toolbox tool from the command line "
            "(uses ArcPy when licensed, or delegates seamlessly to `river_analysis` / `utils_arcpy_shim`)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="List all toolbox tools, categories, and CLI subcommands, then exit.",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="<tool>")

    for cls in tb.tools:
        tool_name = cls.__name__
        tool_inst = cls()
        params = tool_inst.getParameterInfo()
        primary = TOOL_PRIMARY_COMMAND[tool_name]
        aliases = [k for k, v in TOOL_ALIASES.items() if v == tool_name and k != primary]

        sub = subparsers.add_parser(
            primary,
            aliases=aliases,
            help=f"[{tool_inst.category}] {tool_inst.label}",
            description=tool_inst.description,
        )
        sub.add_argument(
            "--validate-only",
            action="store_true",
            help="Validate parameters via updateParameters()/updateMessages() without executing.",
        )
        sub.add_argument(
            "--use-headless",
            action="store_true",
            help="Force headless `river_analysis` / `utils_arcpy_shim` mode instead of native ArcPy.",
        )

        for p in params:
            flag = f"--{p.name.replace('_', '-')}"
            alt_flag = f"--{p.name}"
            flags = [flag] if flag == alt_flag else [flag, alt_flag]

            dt = p.datatype
            dt_str = ";".join(dt) if isinstance(dt, (list, tuple)) else str(dt)
            help_parts = [f"{p.displayName} [{dt_str}, {p.parameterType}]"]
            if p.value is not None:
                help_parts.append(f"(default: {p.value!r})")
            if p.name in getattr(pyt_mod, "SECRET_PARAM_NAMES", set()):
                help_parts.append("[SECRET - masked in logs]")

            kwargs: Dict[str, Any] = {
                "dest": p.name,
                "default": None,
                "help": " ".join(help_parts).replace("%", "%%"),
            }
            if getattr(p.filter, "type", None) == "ValueList" and getattr(p.filter, "list", None):
                if p.name not in ("date_field",):  # date_field list is populated dynamically from layer fields
                    choices = list(p.filter.list)
                    if p.name == "period_mode":
                        alias_map = PLANFORM_PERIOD_MODE_ALIASES if tool_name == "PlanformBudgetAnalyzer" else PERIOD_MODE_ALIASES
                        for alias in alias_map:
                            if alias not in choices:
                                choices.append(alias)
                    kwargs["choices"] = choices
            sub.add_argument(*flags, **kwargs)

    return parser, tool_classes


def run_tool_from_namespace(
    pyt_mod: Any,
    tool_cls: Any,
    args: argparse.Namespace,
) -> int:
    """Binds CLI args onto `Parameter` objects, validates, and optionally executes."""
    tool = tool_cls()
    params = tool.getParameterInfo()
    initial_enabled = {p.name: bool(getattr(p, "enabled", True)) for p in params}
    show_adv_param = next((p for p in params if p.name == "show_advanced_options"), None)

    advanced_flag_passed = False
    for p in params:
        cli_val = getattr(args, p.name, None)
        if cli_val is not None:
            if p.name == "period_mode" and isinstance(cli_val, str):
                alias_map = PLANFORM_PERIOD_MODE_ALIASES if tool_cls.__name__ == "PlanformBudgetAnalyzer" else PERIOD_MODE_ALIASES
                cli_val = alias_map.get(cli_val.strip().lower(), cli_val)
            p.value = _coerce_param_value(p, cli_val)
            p.altered = True
            if not initial_enabled[p.name] and p.name not in ("imagery_source", "period_combinations"):
                advanced_flag_passed = True

    if (
        show_adv_param is not None
        and getattr(args, "show_advanced_options", None) is None
        and advanced_flag_passed
    ):
        show_adv_param.value = True
        show_adv_param.altered = True

    tool.updateParameters(params)
    tool.updateMessages(params)

    errors = [(p.name, p._error_message) for p in params if getattr(p, "_error_message", None)]
    warnings = [(p.name, p._warning_message) for p in params if getattr(p, "_warning_message", None)]

    for pname, wmsg in warnings:
        print(f"WARNING [{pname}]: {wmsg}", file=sys.stderr)

    if errors:
        for pname, emsg in errors:
            print(f"VALIDATION ERROR [{pname}]: {emsg}", file=sys.stderr)
        return 2

    if getattr(args, "validate_only", False):
        print(f"[OK] {tool_cls.__name__}: parameter validation passed ({len(params)} parameters checked).")
        return 0

    tool.execute(params, _CLIMessages())
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    use_headless = (
        "--use-headless" in raw_argv
        or "--help" in raw_argv
        or "-h" in raw_argv
        or "--list-tools" in raw_argv
        or "--validate-only" in raw_argv
    )
    pyt_mod = load_toolbox_module(use_headless=use_headless)
    parser, tool_classes = build_parser(pyt_mod)
    args = parser.parse_args(argv)

    if getattr(args, "list_tools", False) or not getattr(args, "command", None):
        tb = pyt_mod.Toolbox()
        if getattr(args, "list_tools", False):
            print(f"RiverAnalysisTools ({len(tb.tools)} Tools):")
            for cls in tb.tools:
                inst = cls()
                cmd = TOOL_PRIMARY_COMMAND[cls.__name__]
                print(f"  - {cmd:<15} | {cls.__name__:<32} | [{inst.category}] {inst.label}")
            return 0
        parser.print_help()
        return 0

    tool_name = TOOL_ALIASES.get(args.command, args.command)
    if tool_name not in tool_classes:
        parser.error(f"Unknown tool command: {args.command}")
    return run_tool_from_namespace(pyt_mod, tool_classes[tool_name], args)


if __name__ == "__main__":
    sys.exit(main())
