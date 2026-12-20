#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/dev/package_data_pack.py
================================
Packages consolidated local experiment & benchmark results (without raw
satellite imagery) into a portable Google Drive Results Pack ZIP + manifest:
  - ``outputs/global_v1/<river>/2022/{*_v1.gpkg, *_meta.json}`` (10 rivers)
  - ``outputs/arcgis_pro/River_Migration.gdb`` (project default GDB)
  - ``River_Migration.aprx`` (relinked with relative paths when included)
  - ``DRIVE_MANIFEST.json`` (SHA-256 checksums + recipient instructions)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read_version() -> str:
    pyproj = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', pyproj, flags=re.MULTILINE)
    return m.group(1) if m else "0.1.0"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_data_pack_files(
    repo_root: Path = REPO_ROOT,
    *,
    include_aprx: bool = True,
) -> List[Tuple[Path, str]]:
    """Collect heavy consolidated outputs/ results and optional .aprx (zero raw imagery)."""
    collected: List[Tuple[Path, str]] = []
    outputs_dir = repo_root / "outputs"
    if not outputs_dir.is_dir():
        raise FileNotFoundError(f"Missing outputs/ directory: {outputs_dir}")

    # 1. FileGDBs under outputs/ (outputs/arcgis_pro/River_Migration.gdb, plus any local *.gdb)
    for gdb_dir in sorted(outputs_dir.rglob("*.gdb")):
        if not gdb_dir.is_dir():
            continue
        for f in sorted(gdb_dir.rglob("*")):
            if f.is_file() and not f.name.lower().endswith(".lock"):
                collected.append((f, f.relative_to(repo_root).as_posix()))

    # 2. Multi-river outputs/global_v1/ (10 rivers)
    global_dir = outputs_dir / "global_v1"
    if global_dir.is_dir():
        for f in sorted(global_dir.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".gpkg", ".json", ".csv", ".md"):
                collected.append((f, f.relative_to(repo_root).as_posix()))

    # 3. Consolidated 30-year Brahmaputra Tool 1 output (zero raw imagery/yearly subfolders)
    brahma_v3_dir = outputs_dir / "brahmaputra_1996_2026_v3"
    brahma_v3_merged = brahma_v3_dir / "brahmaputra_1996_2025_merged.gpkg"
    if brahma_v3_merged.is_file():
        for f in sorted(brahma_v3_dir.iterdir()):
            if f.is_file() and (
                f.suffix.lower() == ".gpkg" or f.name in ("PROGRESS.md", "PROGRESS.json")
            ):
                collected.append((f, f.relative_to(repo_root).as_posix()))
    else:
        brahma_legacy_dir = outputs_dir / "brahmaputra_1996_2026"
        if brahma_legacy_dir.is_dir():
            for f in sorted(brahma_legacy_dir.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".gpkg", ".json", ".csv", ".md"):
                    collected.append((f, f.relative_to(repo_root).as_posix()))

    # 4. Full Tools 2 & 3 Brahmaputra analysis outputs (4 reaches + basin_wide/)
    analysis_dir = outputs_dir / "brahmaputra_1996_2025_analysis_v1"
    if analysis_dir.is_dir():
        for f in sorted(analysis_dir.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".gpkg", ".csv", ".geojson", ".png", ".json", ".md"):
                collected.append((f, f.relative_to(repo_root).as_posix()))

    # 5. Optional pack guide README inside outputs/
    pack_readme = outputs_dir / "README_DATA_PACK.md"
    if pack_readme.is_file():
        collected.append((pack_readme, pack_readme.relative_to(repo_root).as_posix()))

    # 6. Root River_Migration.aprx project file
    aprx = repo_root / "River_Migration.aprx"
    if include_aprx and aprx.is_file():
        collected.append((aprx, "River_Migration.aprx"))

    return collected


def build_data_pack(
    out_zip: Optional[Path] = None,
    *,
    repo_root: Path = REPO_ROOT,
    include_aprx: bool = True,
    check_only: bool = False,
) -> Optional[Path]:
    """Create a compressed Google Drive Results Pack ZIP with DRIVE_MANIFEST.json."""
    version = _read_version()
    items = collect_data_pack_files(repo_root=repo_root, include_aprx=include_aprx)
    if not items:
        raise RuntimeError("No result .gdb / .gpkg / .aprx files found under outputs/ to package.")

    total_bytes = sum(p.stat().st_size for p, _ in items)
    if check_only:
        print(
            f"Data Pack check PASSED (v{version}): {len(items)} files "
            f"({total_bytes / (1024 ** 2):.2f} MB uncompressed, zero raw satellite imagery)."
        )
        return None

    target_zip = Path(out_zip) if out_zip else (repo_root / "dist" / f"RiverAnalysisTool_ResultsPack_v{version}.zip")
    target_zip.parent.mkdir(parents=True, exist_ok=True)
    if target_zip.exists():
        target_zip.unlink()

    # If bundling .aprx, work on a temp relinked copy so repo root is untouched
    aprx_override: Optional[Path] = None
    tmp_dir: Optional[tempfile.TemporaryDirectory] = None
    try:
        if include_aprx and (repo_root / "River_Migration.aprx").is_file():
            import sys
            scripts_dir = str(REPO_ROOT / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            from install_data_pack import relink_arcgis_project

            tmp_dir = tempfile.TemporaryDirectory(prefix="ra_aprx_pack_")
            aprx_override = Path(tmp_dir.name) / "River_Migration.aprx"
            aprx_override.write_bytes((repo_root / "River_Migration.aprx").read_bytes())
            relink_arcgis_project(aprx_override, repo_root)

        manifest_entries: List[Dict[str, object]] = []
        root_folder = f"RiverAnalysisTool_ResultsPack_v{version}"
        tmp_zip = target_zip.with_suffix(".zip.tmp")

        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for src_path, rel_posix in items:
                read_src = aprx_override if (rel_posix == "River_Migration.aprx" and aprx_override) else src_path
                sha = _sha256_file(read_src)
                sz = read_src.stat().st_size
                zf.write(read_src, f"{root_folder}/{rel_posix}")
                manifest_entries.append({"path": rel_posix, "size_bytes": sz, "sha256": sha})

            manifest = {
                "pack_type": "results_and_arcgis_pro",
                "version": version,
                "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "file_count": len(manifest_entries),
                "total_uncompressed_bytes": sum(int(e["size_bytes"]) for e in manifest_entries),
                "instructions": (
                    "Place downloaded ZIP in ~/Downloads and run `python scripts/install_data_pack.py` "
                    "(or tell your AI agent to install the RiverAnalysisTool Drive data pack from Downloads)."
                ),
                "files": manifest_entries,
            }
            zf.writestr(f"{root_folder}/DRIVE_MANIFEST.json", json.dumps(manifest, indent=2))

        os.replace(tmp_zip, target_zip)
        zip_mb = target_zip.stat().st_size / (1024 ** 2)
        print(
            f"Built Google Drive Results Pack -> {target_zip} "
            f"({len(manifest_entries)} files, {total_bytes / (1024 ** 2):.2f} MB -> {zip_mb:.2f} MB zipped)."
        )
        return target_zip
    finally:
        if tmp_dir is not None:
            tmp_dir.cleanup()


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Bundle local results & ArcGIS Pro project for Google Drive sharing.")
    p.add_argument("--out", default=None, help="Output ZIP path (default: dist/RiverAnalysisTool_ResultsPack_v<ver>.zip).")
    p.add_argument("--no-aprx", action="store_true", help="Exclude River_Migration.aprx.")
    p.add_argument("--check", action="store_true", help="Validate files and print size summary without creating a ZIP.")
    args = p.parse_args(argv)

    build_data_pack(
        out_zip=Path(args.out) if args.out else None,
        include_aprx=not args.no_aprx,
        check_only=args.check,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
