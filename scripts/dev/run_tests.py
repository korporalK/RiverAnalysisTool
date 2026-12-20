#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/run_tests.py
====================
Smart categorized & parallelized pytest runner for fast local development
and full CI execution.

Examples:
    python scripts/run_tests.py --group fast          # Quick dev checks (docs, toolbox, I/O, config, CRS)
    python scripts/run_tests.py --affected            # Run only test groups matching changed files
    python scripts/run_tests.py --group ci            # Full parallel non-local_data suite
"""

from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]

GROUP_FILES: Dict[str, Tuple[str, ...]] = {
    "fast": (
        "tests/test_docs_site_build.py",
        "tests/test_toolbox_metadata_and_validation.py",
        "tests/test_io_compatibility_and_packaging.py",
        "tests/test_data_pack.py",
        "tests/test_runtime_and_logging.py",
        "tests/test_utils_config.py",
        "tests/test_utils_crs.py",
        "tests/test_exclude_months.py",
        "tests/test_part2_audit_fixes.py",
        "tests/test_planform_budgets.py",
        "tests/test_part3_audit_fixes.py",
        "tests/test_anomalies_and_reporting.py",
    ),
    "docs": ("tests/test_docs_site_build.py",),
    "toolbox": (
        "tests/test_toolbox_metadata_and_validation.py",
        "tests/test_runtime_and_logging.py",
    ),
    "io": (
        "tests/test_io_compatibility_and_packaging.py",
        "tests/test_data_pack.py",
    ),
    "extraction": (
        "tests/test_utils_config.py",
        "tests/test_native_config_and_ux.py",
        "tests/test_nogee_pipeline.py",
    ),
    "analysis": (
        "tests/test_utils_crs.py",
        "tests/test_brahmaputra_static_datum.py",
        "tests/test_part2_audit_fixes.py",
        "tests/test_planform_budgets.py",
        "tests/test_pylib_zero_arcpy.py",
    ),
    "forecast": (
        "tests/test_part3_audit_fixes.py",
        "tests/test_anomalies_and_reporting.py",
        "tests/test_pylib_zero_arcpy.py",
        "tests/test_pylib_vs_toolbox_parity.py",
    ),
    "parity": (
        "tests/test_pylib_vs_toolbox_parity.py",
        "tests/test_dual_track_9step.py",
    ),
    "ci": (
        "tests/test_docs_site_build.py",
        "tests/test_io_compatibility_and_packaging.py",
        "tests/test_data_pack.py",
        "tests/test_toolbox_metadata_and_validation.py",
        "tests/test_runtime_and_logging.py",
        "tests/test_utils_config.py",
        "tests/test_utils_crs.py",
        "tests/test_exclude_months.py",
        "tests/test_native_config_and_ux.py",
        "tests/test_nogee_pipeline.py",
        "tests/test_brahmaputra_static_datum.py",
        "tests/test_part2_audit_fixes.py",
        "tests/test_planform_budgets.py",
        "tests/test_part3_audit_fixes.py",
        "tests/test_anomalies_and_reporting.py",
        "tests/test_pylib_zero_arcpy.py",
        "tests/test_pylib_vs_toolbox_parity.py",
    ),
    "all": (
        "tests/test_docs_site_build.py",
        "tests/test_io_compatibility_and_packaging.py",
        "tests/test_data_pack.py",
        "tests/test_toolbox_metadata_and_validation.py",
        "tests/test_runtime_and_logging.py",
        "tests/test_utils_config.py",
        "tests/test_utils_crs.py",
        "tests/test_exclude_months.py",
        "tests/test_native_config_and_ux.py",
        "tests/test_nogee_pipeline.py",
        "tests/test_brahmaputra_static_datum.py",
        "tests/test_part2_audit_fixes.py",
        "tests/test_planform_budgets.py",
        "tests/test_part3_audit_fixes.py",
        "tests/test_anomalies_and_reporting.py",
        "tests/test_pylib_zero_arcpy.py",
        "tests/test_pylib_vs_toolbox_parity.py",
        "tests/test_dual_track_9step.py",
        "tests/test_international_rivers_9step.py",
        "tests/test_phase6_phase7_extractions.py",
        "tests/test_benchmark_parity.py",
    ),
}


def _configure_env() -> Dict[str, str]:
    env = os.environ.copy()
    # Prevent OpenMP/BLAS N×N thread oversubscription and GNU libgomp futex thrashing under xdist/parallel workers
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    env["NUMEXPR_NUM_THREADS"] = "1"
    env["OMP_WAIT_POLICY"] = "PASSIVE"
    arcgis_gdaldata = Path(r"C:\Program Files\ArcGIS\Pro\Resources\pedata\gdaldata")
    if os.name == "nt" and arcgis_gdaldata.is_dir():
        env["PROJ_DATA"] = str(arcgis_gdaldata)
        env["PROJ_LIB"] = str(arcgis_gdaldata)
    return env


def _changed_files_from_git() -> List[str]:
    cmds = (
        ["git", "status", "--porcelain"],
        ["git", "diff", "--name-only", "origin/main...HEAD"],
    )
    changed: List[str] = []
    for cmd in cmds:
        try:
            cp = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
            if cp.returncode != 0:
                continue
            for line in cp.stdout.splitlines():
                line = line.strip()
                if not line:
                    continue
                if cmd[1] == "status" and len(line) > 3:
                    line = line[3:].strip().split(" -> ")[-1]
                changed.append(line.replace("\\", "/"))
        except Exception:
            continue
    return sorted(set(changed))


def detect_affected_files(changed_paths: Iterable[str]) -> Tuple[List[str], Optional[str]]:
    paths = [p.replace("\\", "/") for p in changed_paths]
    if not paths:
        return list(GROUP_FILES["fast"]), "not slow and not local_data"

    selected: List[str] = []
    for p in paths:
        if p.startswith("tests/") and p.endswith(".py") and Path(REPO_ROOT / p).is_file():
            selected.append(p)
        elif p.startswith(("docs_site/", "scripts/dev/build_docs_site.py", "CHANGELOG.md")):
            selected.append("tests/test_docs_site_build.py")
        elif p.startswith(("toolbox/", "scripts/dev/update_toolbox_metadata.py", "scripts/run_toolbox_cli.py")):
            selected.extend(GROUP_FILES["toolbox"])
        elif p.startswith(("src/river_analysis/io.py", "scripts/dev/package_release.py", "MANIFEST.in", "pyproject.toml")):
            selected.extend(["tests/test_io_compatibility_and_packaging.py", "tests/test_docs_site_build.py"])
        elif p in ("scripts/install_data_pack.py", "scripts/dev/package_data_pack.py"):
            selected.append("tests/test_data_pack.py")
        elif p.startswith(("src/river_analysis/extraction.py", "src/river_analysis/_polygon_engine.py", "src/river_analysis/_stac_ingest.py", "src/river_analysis/_terrain.py", "src/river_analysis/config.py", "scripts/arcpy_engines/", "scripts/pipelines/")):
            selected.extend(["tests/test_utils_config.py", "tests/test_native_config_and_ux.py", "tests/test_nogee_pipeline.py"])
        elif p.startswith(("src/river_analysis/change.py", "src/river_analysis/morphometrics.py", "src/river_analysis/dynamics.py", "src/river_analysis/planform.py", "src/river_analysis/crs.py")):
            selected.extend(["tests/test_utils_crs.py", "tests/test_brahmaputra_static_datum.py", "tests/test_part2_audit_fixes.py", "tests/test_planform_budgets.py"])
        elif p.startswith(("src/river_analysis/forecasting.py", "src/river_analysis/reporting.py", "src/river_analysis/anomalies.py", "src/river_analysis/pipeline.py")):
            selected.extend(["tests/test_part3_audit_fixes.py", "tests/test_anomalies_and_reporting.py", "tests/test_pylib_zero_arcpy.py", "tests/test_pylib_vs_toolbox_parity.py"])
        elif p.startswith(("src/river_analysis/_logging.py", "src/river_analysis/cli.py", "src/river_analysis/credentials.py")):
            selected.append("tests/test_runtime_and_logging.py")

    if not selected:
        return list(GROUP_FILES["fast"]), "not slow and not local_data"

    # Deduplicate preserving deterministic order and existing files
    seen = set()
    ordered: List[str] = []
    for f in selected:
        if f not in seen and (REPO_ROOT / f).is_file():
            seen.add(f)
            ordered.append(f)
    return ordered, "not local_data"


def _detect_physical_cpu_count() -> int:
    try:
        import psutil  # type: ignore

        phys = psutil.cpu_count(logical=False)
        if phys and int(phys) >= 1:
            return int(phys)
    except Exception:
        pass
    return max(1, int(os.cpu_count() or 2))


def _resolve_worker_count(raw_workers: str) -> int:
    if raw_workers == "auto":
        return max(1, min(6, _detect_physical_cpu_count()))
    return max(1, int(raw_workers))


def run_parallel_files(
    py_exe: str,
    test_files: Sequence[str],
    marker_expr: Optional[str],
    workers: int,
    extra_pytest_args: Sequence[str],
    env: Dict[str, str],
) -> int:
    """Runs independent test files across parallel subprocesses with isolated temp dirs."""
    has_xdist = importlib.util.find_spec("xdist") is not None
    if has_xdist and workers > 1:
        cmd = [py_exe, "-m", "pytest", "-n", str(workers), *test_files]
        if marker_expr:
            cmd.extend(["-m", marker_expr])
        cmd.extend(extra_pytest_args)
        return subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, check=False).returncode

    if workers <= 1 or len(test_files) <= 1:
        cmd = [py_exe, "-m", "pytest", *test_files]
        if marker_expr:
            cmd.extend(["-m", marker_expr])
        cmd.extend(extra_pytest_args)
        return subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, check=False).returncode

    def _run_one(rel_path: str) -> Tuple[str, int, float, str]:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="ra_pytest_") as tmp_dir:
            cmd = [py_exe, "-m", "pytest", rel_path, f"--basetemp={tmp_dir}"]
            if marker_expr:
                cmd.extend(["-m", marker_expr])
            cmd.extend(extra_pytest_args)
            cp = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=False)
            dt = time.perf_counter() - t0
            out = (cp.stdout or "") + (cp.stderr or "")
            return rel_path, cp.returncode, dt, out

    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(test_files))) as pool:
        futs = [pool.submit(_run_one, tf) for tf in test_files]
        for fut in concurrent.futures.as_completed(futs):
            rel_path, rc, dt, out = fut.result()
            status = "PASS" if rc == 0 else "FAIL"
            print(f"[{status}] {rel_path} ({dt:.1f}s)")
            if rc != 0:
                failed += 1
                print(out)
    return 1 if failed else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Categorized and parallelized RiverAnalysisTool test runner.")
    parser.add_argument(
        "--group",
        choices=sorted(GROUP_FILES.keys()),
        default="fast",
        help="Test category group to execute (default: fast).",
    )
    parser.add_argument(
        "--affected",
        action="store_true",
        help="Select only tests affected by uncommitted or branch changes vs origin/main.",
    )
    parser.add_argument(
        "--workers",
        default="auto",
        help="Parallel worker count or 'auto' (default: auto).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print resolved test files and marker expression without running pytest.",
    )
    parser.add_argument("pytest_args", nargs="*", help="Additional arguments forwarded to pytest.")
    args = parser.parse_args(argv)

    env = _configure_env()
    if args.affected:
        test_files, marker_expr = detect_affected_files(_changed_files_from_git())
    else:
        test_files = [f for f in GROUP_FILES[args.group] if (REPO_ROOT / f).is_file()]
        marker_expr = "not local_data" if args.group != "all" else None

    workers = _resolve_worker_count(args.workers)
    if args.list:
        print(f"Files ({len(test_files)}): {test_files}")
        print(f"Marker expr: {marker_expr} | Workers: {workers}")
        return 0

    t_start = time.perf_counter()
    print(f"Running {len(test_files)} test module(s) with workers={workers} (marker={marker_expr!r})...")
    rc = run_parallel_files(sys.executable, test_files, marker_expr, workers, args.pytest_args, env)
    print(f"Completed in {time.perf_counter() - t_start:.1f}s (exit={rc}).")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
