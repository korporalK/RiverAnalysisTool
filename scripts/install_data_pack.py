#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/install_data_pack.py
============================
Drop-in installer for RiverAnalysisTool Google Drive result packs.

Finds a downloaded Results Pack ZIP (or extracted folder) in ``~/Downloads``
(or via ``--source``), verifies SHA-256 checksums against ``DRIVE_MANIFEST.json``,
places ``outputs/`` geodatabases/GeoPackages and ``River_Migration.aprx`` into
their exact repository locations, and relinks ``River_Migration.aprx`` data
connections and ``toolbox/RiverAnalysisTools.pyt`` to the local clone root.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]

_ALLOWED_TOP_DIRS = ("outputs",)
_ALLOWED_ROOT_FILES = ("River_Migration.aprx",)

_WIN_ABS_OUTPUTS_RE = re.compile(r"(?:[A-Za-z]:)?[\\/].*?[\\/](outputs[\\/].+)", flags=re.IGNORECASE)
_OLD_GLOBAL_RUNS_RE = re.compile(
    r"(?:\.[\\/]|(?:[A-Za-z]:)?[\\/].*?[\\/])?experiments[\\/]global_v1_full_rivers[\\/]runs[\\/]",
    flags=re.IGNORECASE,
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _default_downloads_dirs() -> List[Path]:
    dirs: List[Path] = []
    home_dl = Path.home() / "Downloads"
    if home_dl.is_dir():
        dirs.append(home_dl)
    up = os.environ.get("USERPROFILE")
    if up:
        up_dl = Path(up) / "Downloads"
        if up_dl.is_dir() and up_dl not in dirs:
            dirs.append(up_dl)
    return dirs


def find_data_pack_in_downloads(downloads_dirs: Optional[Sequence[Path]] = None) -> Path:
    """Locate the newest RiverAnalysisTool Data/Results Pack in Downloads."""
    search_dirs = list(downloads_dirs) if downloads_dirs is not None else _default_downloads_dirs()
    candidates: List[Path] = []
    for d in search_dirs:
        if not d.is_dir():
            continue
        for p in d.iterdir():
            low = p.name.lower()
            if p.is_file() and low.endswith(".zip") and (
                "riveranalysistool" in low or "river_analysis" in low or "resultspack" in low or "datapack" in low
            ):
                candidates.append(p)
            elif p.is_dir() and (p / "DRIVE_MANIFEST.json").is_file():
                candidates.append(p)
    if not candidates:
        searched = ", ".join(str(d) for d in search_dirs) or "<no Downloads directory found>"
        raise FileNotFoundError(
            f"No RiverAnalysisTool Data Pack (.zip or extracted folder with DRIVE_MANIFEST.json) "
            f"found in: {searched}. Download the pack from Google Drive or pass --source <path>."
        )
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def _normalize_aprx_workspace_path(raw: str) -> str:
    """Normalize a layer workspace path inside `.aprx` JSON to repo-relative form."""
    if not raw:
        return raw
    txt = str(raw)
    txt = _OLD_GLOBAL_RUNS_RE.sub(lambda _: ".\\outputs\\global_v1\\", txt)
    txt = re.sub(
        r"(^|DATABASE=)(?:\.[\\/]|(?:[A-Za-z]:)?[\\/][^;\"]*?[\\/])?(?:outputs[\\/]arcgis_pro[\\/])?River_Migration\.gdb\b",
        lambda m: m.group(1) + ".\\outputs\\arcgis_pro\\River_Migration.gdb",
        txt,
        flags=re.IGNORECASE,
    )
    txt = re.sub(
        r"(^|DATABASE=)(?:[A-Za-z]:)[\\/][^;\"]*[\\/](outputs[\\/][^;\"]+)",
        lambda m: m.group(1) + ".\\" + m.group(2).replace("/", "\\"),
        txt,
        flags=re.IGNORECASE,
    )
    return txt


def _extract_database_path(wcs: str) -> Optional[str]:
    """Return local ``DATABASE=...`` workspace path from a connection string, if present."""
    if not wcs or "URL=" in wcs.upper():
        return None
    m = re.search(r"(?:^|;)DATABASE=([^;]+)", wcs, flags=re.IGNORECASE)
    return m.group(1).strip() if m else None


def relink_arcgis_project(aprx_path: Path, repo_root: Path) -> Dict[str, Any]:
    """
    Update ``River_Migration.aprx`` JSON internally so the toolbox, default GDB,
    project folder connections, and map layer workspaces point cleanly to the
    local ``repo_root`` (``toolbox/RiverAnalysisTools.pyt`` and ``outputs/``),
    pruning layers and project items whose local FileGDB/GeoPackage targets were removed.
    """
    if not aprx_path.is_file():
        raise FileNotFoundError(f"ArcGIS Pro project not found: {aprx_path}")

    repo_win = str(repo_root.resolve()).replace("/", "\\")
    changed_entries = 0
    removed_layers: List[str] = []

    with zipfile.ZipFile(aprx_path, "r") as zin:
        entries = [(info, zin.read(info.filename)) for info in zin.infolist()]

    # First pass: identify missing local layer targets and normalize layer JSONs
    drop_filenames = {"Map4/centerline_test.json"}
    normalized_layers: Dict[str, bytes] = {}
    for info, raw_bytes in entries:
        fname = info.filename
        if fname in drop_filenames or not fname.endswith(".json") or fname == "GISProject.json":
            continue
        try:
            obj = json.loads(raw_bytes.decode("utf-8"))
        except Exception:
            continue
        ft = obj.get("featureTable") if isinstance(obj, dict) else None
        if not (isinstance(ft, dict) and isinstance(ft.get("dataConnection"), dict)):
            continue
        dc = ft["dataConnection"]
        wcs = dc.get("workspaceConnectionString")
        if not isinstance(wcs, str):
            continue
        updated_wcs = _normalize_aprx_workspace_path(wcs)
        db_val = _extract_database_path(updated_wcs)
        if db_val:
            db_rel = db_val[2:] if db_val.startswith(".\\") else db_val
            target = (repo_root / db_rel.replace("\\", "/")) if db_val.startswith(".\\") else Path(db_val)
            if not target.exists():
                drop_filenames.add(fname)
                continue
        if updated_wcs != wcs:
            dc["workspaceConnectionString"] = updated_wcs
            normalized_layers[fname] = json.dumps(obj, separators=(",", ":")).encode("utf-8")

    drop_cimpaths = {f"CIMPATH={p}" for p in drop_filenames}
    updated_entries: List[Tuple[zipfile.ZipInfo, bytes]] = []

    for info, raw_bytes in entries:
        fname = info.filename
        if fname in drop_filenames:
            removed_layers.append(fname)
            changed_entries += 1
            continue

        if fname in normalized_layers:
            raw_bytes = normalized_layers[fname]
            changed_entries += 1

        elif fname == "GISProject.json":
            gp = json.loads(raw_bytes.decode("utf-8"))
            gp["defaultGeoDatabase"] = ".\\outputs\\arcgis_pro\\River_Migration.gdb"
            gp["defaultToolbox"] = ".\\toolbox\\RiverAnalysisTools.pyt"
            gp["defaultFolder"] = "."

            new_items: List[Dict[str, Any]] = []
            for item in gp.get("projectItems", []):
                itype = item.get("itemType")
                if itype == "GPHistory":
                    new_items.append(item)
                    continue
                name = str(item.get("name") or "")
                cat = str(item.get("catalogPath") or "")

                if itype == "FolderConnection" and name == "RiverAnalysisTool":
                    item["catalogPath"] = "."
                    item["pathHint"] = repo_win
                    item["pathSaveRelative"] = True
                elif itype == "GP" and "RiverAnalysisTools.pyt" in cat:
                    item["catalogPath"] = ".\\toolbox\\RiverAnalysisTools.pyt"
                    item["pathHint"] = f"{repo_win}\\toolbox\\RiverAnalysisTools.pyt"
                    item["pathSaveRelative"] = True
                elif itype == "GDB" and name == "River_Migration.gdb":
                    item["catalogPath"] = ".\\outputs\\arcgis_pro\\River_Migration.gdb"
                    item["pathHint"] = f"{repo_win}\\outputs\\arcgis_pro\\River_Migration.gdb"
                    item["pathSaveRelative"] = True
                elif itype == "FolderConnection" and ("global_v1" in cat or name == "runs"):
                    item["name"] = "global_v1"
                    item["catalogPath"] = ".\\outputs\\global_v1"
                    item["pathHint"] = f"{repo_win}\\outputs\\global_v1"
                    item["pathSaveRelative"] = True
                elif itype in ("GDB", "RasterFunctionTemplates", "RFxHistory"):
                    if not cat:
                        continue
                    norm_cat = _normalize_aprx_workspace_path(cat)
                    if norm_cat.startswith(".\\outputs\\"):
                        rel_target = repo_root / norm_cat[2:].replace("\\", "/")
                        if not rel_target.exists():
                            continue
                        item["catalogPath"] = norm_cat
                        item["pathHint"] = f"{repo_win}\\{norm_cat[2:]}"
                        item["pathSaveRelative"] = True
                    else:
                        # Drop stale root .gdb / machine-specific items when missing locally
                        rel_probe = repo_root / cat[2:].replace("\\", "/") if cat.startswith(".\\") else Path(cat)
                        if not rel_probe.exists():
                            continue
                new_items.append(item)

            # Deduplicate identical projectItems (e.g., duplicate River_Migration.gdb entry)
            seen_keys = set()
            deduped: List[Dict[str, Any]] = []
            for item in new_items:
                if item.get("itemType") == "GPHistory":
                    deduped.append(item)
                    continue
                key = (item.get("itemType"), str(item.get("catalogPath") or "").lower())
                if key not in seen_keys:
                    seen_keys.add(key)
                    deduped.append(item)
            gp["projectItems"] = deduped
            raw_bytes = json.dumps(gp, separators=(",", ":")).encode("utf-8")
            changed_entries += 1

        elif fname.endswith(".json"):
            try:
                map_obj = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(map_obj, dict) and isinstance(map_obj.get("layers"), list):
                    old_layers = list(map_obj["layers"])
                    new_layers = [lyr for lyr in old_layers if str(lyr) not in drop_cimpaths]
                    if new_layers != old_layers:
                        map_obj["layers"] = new_layers
                        raw_bytes = json.dumps(map_obj, separators=(",", ":")).encode("utf-8")
                        changed_entries += 1
            except Exception:
                pass

        updated_entries.append((info, raw_bytes))

    tmp_path = aprx_path.with_suffix(".aprx.tmp")
    with zipfile.ZipFile(tmp_path, "w") as zout:
        for orig_info, payload in updated_entries:
            new_info = zipfile.ZipInfo(filename=orig_info.filename, date_time=orig_info.date_time)
            new_info.compress_type = orig_info.compress_type
            new_info.external_attr = orig_info.external_attr
            zout.writestr(new_info, payload)
    os.replace(tmp_path, aprx_path)

    return {
        "aprx": str(aprx_path),
        "updated_entries": changed_entries,
        "removed_broken_layers": removed_layers,
        "default_toolbox": str(repo_root / "toolbox" / "RiverAnalysisTools.pyt"),
        "default_gdb": str(repo_root / "outputs" / "arcgis_pro" / "River_Migration.gdb"),
    }


def _strip_root_prefix(rel_posix: str, manifest_files: Optional[Sequence[str]] = None) -> Optional[str]:
    """Strip an optional single top-level wrapper folder from archive paths."""
    parts = [p for p in PurePosixPath(rel_posix).parts if p and p != "."]
    if not parts or ".." in parts:
        return None
    joined = "/".join(parts)
    if parts[0] in _ALLOWED_TOP_DIRS or joined in _ALLOWED_ROOT_FILES or parts[0] == "DRIVE_MANIFEST.json":
        return joined
    if len(parts) >= 2 and (
        parts[1] in _ALLOWED_TOP_DIRS or "/".join(parts[1:]) in _ALLOWED_ROOT_FILES or parts[1] == "DRIVE_MANIFEST.json"
    ):
        return "/".join(parts[1:])
    if manifest_files and joined in manifest_files:
        return joined
    return None


def _is_allowed_rel(rel_posix: str) -> bool:
    parts = PurePosixPath(rel_posix).parts
    if not parts or ".." in parts:
        return False
    if parts[0] in _ALLOWED_TOP_DIRS:
        return True
    return rel_posix in _ALLOWED_ROOT_FILES


def install_data_pack(
    source: Optional[Path] = None,
    repo_root: Path = REPO_ROOT,
    *,
    dry_run: bool = False,
    verify_checksums: bool = True,
    relink_aprx: bool = True,
) -> Dict[str, Any]:
    """Install a Drive Results Pack (.zip or directory) into ``repo_root``."""
    src = Path(source) if source is not None else find_data_pack_in_downloads()
    if not src.exists():
        raise FileNotFoundError(f"Data pack source not found: {src}")

    manifest: Optional[Dict[str, Any]] = None
    planned: List[Tuple[str, Optional[bytes], Optional[Path]]] = []

    if src.is_file() and src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src, "r") as zf:
            members = [i for i in zf.infolist() if not i.is_dir()]
            for info in members:
                rel = _strip_root_prefix(info.filename)
                if rel == "DRIVE_MANIFEST.json":
                    manifest = json.loads(zf.read(info.filename).decode("utf-8"))
                    break
            manifest_paths = {f["path"] for f in (manifest or {}).get("files", [])}
            expected_hashes = {f["path"]: f.get("sha256") for f in (manifest or {}).get("files", [])}
            for info in members:
                rel = _strip_root_prefix(info.filename, list(manifest_paths))
                if not rel or rel == "DRIVE_MANIFEST.json" or not _is_allowed_rel(rel):
                    continue
                data = zf.read(info.filename)
                if manifest is not None and verify_checksums:
                    if rel not in expected_hashes:
                        raise ValueError(f"Unlisted file not in DRIVE_MANIFEST.json: {rel}")
                    if expected_hashes[rel]:
                        actual = _sha256_bytes(data)
                        if actual != expected_hashes[rel]:
                            raise ValueError(f"Checksum mismatch for {rel}: expected {expected_hashes[rel]}, got {actual}")
                planned.append((rel, None if dry_run else data, None))
    elif src.is_dir():
        mpath = src / "DRIVE_MANIFEST.json"
        if mpath.is_file():
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        expected_hashes = {f["path"]: f.get("sha256") for f in (manifest or {}).get("files", [])}
        for fp in sorted(src.rglob("*")):
            if not fp.is_file():
                continue
            rel = _strip_root_prefix(fp.relative_to(src).as_posix())
            if not rel or rel == "DRIVE_MANIFEST.json" or not _is_allowed_rel(rel):
                continue
            if manifest is not None and verify_checksums:
                if rel not in expected_hashes:
                    raise ValueError(f"Unlisted file not in DRIVE_MANIFEST.json: {rel}")
                if expected_hashes[rel]:
                    actual = _sha256_file(fp)
                    if actual != expected_hashes[rel]:
                        raise ValueError(f"Checksum mismatch for {rel}: expected {expected_hashes[rel]}, got {actual}")
            planned.append((rel, None, fp))
    else:
        raise ValueError(f"Unsupported data pack source (expected .zip or folder): {src}")

    if not planned:
        raise ValueError(f"No valid outputs/ or River_Migration.aprx entries found inside {src}")

    installed_paths: List[str] = []
    if not dry_run:
        for rel, raw_bytes, src_file in planned:
            dest = (repo_root / rel).resolve()
            dest.relative_to(repo_root.resolve())
            dest.parent.mkdir(parents=True, exist_ok=True)
            if raw_bytes is not None:
                dest.write_bytes(raw_bytes)
            elif src_file is not None:
                shutil.copy2(src_file, dest)
            installed_paths.append(rel)
    else:
        installed_paths = [rel for rel, _, _ in planned]

    relink_info: Optional[Dict[str, Any]] = None
    aprx_target = repo_root / "River_Migration.aprx"
    if not dry_run and relink_aprx and aprx_target.is_file():
        relink_info = relink_arcgis_project(aprx_target, repo_root)

    return {
        "source": str(src),
        "repo_root": str(repo_root),
        "dry_run": dry_run,
        "installed_count": len(installed_paths),
        "manifest_version": (manifest or {}).get("version"),
        "relink": relink_info,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(
        description="Install a downloaded Google Drive RiverAnalysisTool Results Pack and relink ArcGIS Pro paths."
    )
    p.add_argument("--source", default=None, help="Path to downloaded .zip or extracted folder (default: auto-search ~/Downloads).")
    p.add_argument("--repo-root", default=str(REPO_ROOT), help="Target RiverAnalysisTool repository root.")
    p.add_argument("--dry-run", action="store_true", help="Verify pack and list target file count without writing.")
    p.add_argument("--no-verify", action="store_true", help="Skip SHA-256 verification against DRIVE_MANIFEST.json.")
    p.add_argument("--skip-aprx-relink", action="store_true", help="Do not rewrite River_Migration.aprx connection paths.")
    p.add_argument("--relink-only", action="store_true", help="Only relink an already-present River_Migration.aprx cleanly.")
    args = p.parse_args(argv)

    root = Path(args.repo_root).resolve()
    if args.relink_only:
        res = relink_arcgis_project(root / "River_Migration.aprx", root)
        print(json.dumps(res, indent=2))
        return 0

    summary = install_data_pack(
        source=Path(args.source) if args.source else None,
        repo_root=root,
        dry_run=args.dry_run,
        verify_checksums=not args.no_verify,
        relink_aprx=not args.skip_aprx_relink,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
