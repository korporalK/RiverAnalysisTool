# -*- coding: utf-8 -*-
"""
tests/test_data_pack.py
=======================
Tests for Google Drive Results Pack packaging (`scripts/dev/package_data_pack.py`),
recipient drop-in installation (`scripts/install_data_pack.py`), SHA-256 verification,
and portable ArcGIS Pro `.aprx` relinking.
"""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pytest

from scripts.dev.package_data_pack import build_data_pack, collect_data_pack_files
from scripts.install_data_pack import (
    find_data_pack_in_downloads,
    install_data_pack,
    relink_arcgis_project,
)


def _create_fake_aprx(aprx_path: Path) -> None:
    gp_json = {
        "type": "CIMProject",
        "defaultGeoDatabase": ".\\River_Migration.gdb",
        "defaultToolbox": ".\\RiverAnalysisTools.pyt",
        "defaultFolder": ".",
        "projectItems": [
            {
                "itemType": "FolderConnection",
                "name": "RiverAnalysisTool",
                "catalogPath": ".",
                "pathHint": r"C:\OldMachine\RiverAnalysisTool",
                "pathSaveRelative": True,
            },
            {
                "itemType": "GP",
                "name": "RiverAnalysisTools",
                "catalogPath": ".\\RiverAnalysisTools.pyt",
                "pathHint": r"C:\OldMachine\RiverAnalysisTool\RiverAnalysisTools.pyt",
                "pathSaveRelative": True,
            },
            {
                "itemType": "GDB",
                "name": "River_Migration.gdb",
                "catalogPath": ".\\River_Migration.gdb",
                "pathHint": r"C:\OldMachine\RiverAnalysisTool\River_Migration.gdb",
                "pathSaveRelative": True,
            },
            {
                "itemType": "FolderConnection",
                "name": "runs",
                "catalogPath": ".\\experiments\\global_v1_full_rivers\\runs",
                "pathHint": r"C:\OldMachine\RiverAnalysisTool\experiments\global_v1_full_rivers\runs",
                "pathSaveRelative": True,
            },
            {
                "itemType": "GDB",
                "name": "gui_tool_test.gdb",
                "catalogPath": ".\\gui_tool_test.gdb",
                "pathHint": r"C:\OldMachine\RiverAnalysisTool\gui_tool_test.gdb",
                "pathSaveRelative": True,
            },
        ],
    }
    m4_json = {
        "layers": [
            "CIMPATH=Map4/main_Annual_Centerlines.json",
            "CIMPATH=Map4/centerline_test.json",
        ]
    }
    m1_json = {
        "layers": [
            "CIMPATH=Map/Removed_Regional.json",
        ]
    }
    removed_regional = {
        "featureTable": {
            "dataConnection": {
                "workspaceConnectionString": "DATABASE=.\\outputs\\brahmaputra_jamuna\\2022\\Brahmaputra_2022_NoGEE.gdb"
            }
        }
    }
    m2_layer = {
        "featureTable": {
            "dataConnection": {
                "workspaceConnectionString": "AUTHENTICATION_MODE=OSA;DATABASE=.\\experiments\\global_v1_full_rivers\\runs\\po\\2022\\po_2022_v1.gpkg"
            }
        }
    }
    m5_layer = {
        "featureTable": {
            "dataConnection": {
                "workspaceConnectionString": "DATABASE=.\\River_Migration.gdb"
            }
        }
    }
    aprx_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(aprx_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("GISProject.json", json.dumps(gp_json))
        zf.writestr("Map/Map.json", json.dumps(m1_json))
        zf.writestr("Map/Removed_Regional.json", json.dumps(removed_regional))
        zf.writestr("Map4/Map4.json", json.dumps(m4_json))
        zf.writestr("Map4/centerline_test.json", json.dumps({"name": "centerline_test"}))
        zf.writestr("Map2/main_Annual_Centerlines.json", json.dumps(m2_layer))
        zf.writestr("Map5/Annual_Left_Banks.json", json.dumps(m5_layer))


def test_package_and_install_data_pack_end_to_end(tmp_path: Path):
    src_repo = tmp_path / "src_repo"
    (src_repo / "pyproject.toml").parent.mkdir(parents=True, exist_ok=True)
    (src_repo / "pyproject.toml").write_text('[project]\nversion = "0.1.0"\n', encoding="utf-8")
    (src_repo / "toolbox").mkdir(parents=True, exist_ok=True)
    (src_repo / "toolbox" / "RiverAnalysisTools.pyt").write_text("# pyt", encoding="utf-8")

    # Populate synthetic results (no raw satellite imagery)
    gdb_file = src_repo / "outputs" / "ganga" / "2020" / "Ganga.gdb" / "a00000001.gdbtable"
    gdb_file.parent.mkdir(parents=True, exist_ok=True)
    gdb_file.write_bytes(b"gdbtable-bytes")
    lock_file = src_repo / "outputs" / "ganga" / "2020" / "Ganga.gdb" / "a.lock"
    lock_file.write_bytes(b"lock")

    rm_gdb = src_repo / "outputs" / "arcgis_pro" / "River_Migration.gdb" / "a00000001.gdbtable"
    rm_gdb.parent.mkdir(parents=True, exist_ok=True)
    rm_gdb.write_bytes(b"rmgdb-bytes")

    gpkg = src_repo / "outputs" / "global_v1" / "po" / "2022" / "po_2022_v1.gpkg"
    gpkg.parent.mkdir(parents=True, exist_ok=True)
    gpkg.write_bytes(b"SQLite format 3\x00po")

    raw_tif = src_repo / "data" / "tiles" / "ignored_raw.tif"
    raw_tif.parent.mkdir(parents=True, exist_ok=True)
    raw_tif.write_bytes(b"tif")

    _create_fake_aprx(src_repo / "River_Migration.aprx")

    items = collect_data_pack_files(repo_root=src_repo)
    rels = {rel for _, rel in items}
    assert "outputs/ganga/2020/Ganga.gdb/a00000001.gdbtable" in rels
    assert "outputs/arcgis_pro/River_Migration.gdb/a00000001.gdbtable" in rels
    assert "outputs/global_v1/po/2022/po_2022_v1.gpkg" in rels
    b_gpkg = src_repo / "outputs" / "brahmaputra_1996_2026" / "1996" / "brahmaputra_1996.gpkg"
    b_gpkg.parent.mkdir(parents=True, exist_ok=True)
    b_gpkg.write_bytes(b"SQLite format 3\x00brahmaputra")
    items = collect_data_pack_files(repo_root=src_repo)
    rels = {rel for _, rel in items}
    assert "outputs/brahmaputra_1996_2026/1996/brahmaputra_1996.gpkg" in rels
    assert "River_Migration.aprx" in rels
    assert not any(r.endswith(".lock") or r.endswith(".tif") for r in rels)

    dl_dir = tmp_path / "Downloads"
    dl_dir.mkdir()
    zip_out = dl_dir / "RiverAnalysisTool_ResultsPack_v0.1.0.zip"
    built = build_data_pack(out_zip=zip_out, repo_root=src_repo)
    assert built is not None and built.is_file()

    # Simulate recipient machine with cloned repo + pack sitting in Downloads
    found = find_data_pack_in_downloads([dl_dir])
    assert found == zip_out

    dest_repo = tmp_path / "recipient_clone"
    (dest_repo / "toolbox").mkdir(parents=True)
    (dest_repo / "toolbox" / "RiverAnalysisTools.pyt").write_text("# pyt", encoding="utf-8")

    dry = install_data_pack(source=found, repo_root=dest_repo, dry_run=True)
    assert dry["installed_count"] == 5
    assert not (dest_repo / "outputs").exists()

    summary = install_data_pack(source=found, repo_root=dest_repo)
    assert summary["installed_count"] == 5
    assert (dest_repo / "outputs" / "ganga" / "2020" / "Ganga.gdb" / "a00000001.gdbtable").is_file()
    assert (dest_repo / "outputs" / "global_v1" / "po" / "2022" / "po_2022_v1.gpkg").is_file()
    assert (dest_repo / "outputs" / "brahmaputra_1996_2026" / "1996" / "brahmaputra_1996.gpkg").is_file()
    assert (dest_repo / "outputs" / "arcgis_pro" / "River_Migration.gdb" / "a00000001.gdbtable").is_file()

    # Verify APRX relinking against recipient machine root
    relink_info = relink_arcgis_project(dest_repo / "River_Migration.aprx", dest_repo)
    assert isinstance(summary["relink"]["removed_broken_layers"], list)
    assert relink_info["default_gdb"].endswith(os.path.join("outputs", "arcgis_pro", "River_Migration.gdb"))

    with zipfile.ZipFile(dest_repo / "River_Migration.aprx") as zf:
        assert "Map4/centerline_test.json" not in zf.namelist()
        assert "Map/Removed_Regional.json" not in zf.namelist()
        gp = json.loads(zf.read("GISProject.json").decode("utf-8"))
        assert gp["defaultGeoDatabase"] == ".\\outputs\\arcgis_pro\\River_Migration.gdb"
        assert gp["defaultToolbox"] == ".\\toolbox\\RiverAnalysisTools.pyt"
        m1 = json.loads(zf.read("Map/Map.json").decode("utf-8"))
        assert m1["layers"] == []
        m4 = json.loads(zf.read("Map4/Map4.json").decode("utf-8"))
        assert m4["layers"] == ["CIMPATH=Map4/main_Annual_Centerlines.json"]
        m2 = json.loads(zf.read("Map2/main_Annual_Centerlines.json").decode("utf-8"))
        assert ".\\outputs\\global_v1\\po\\2022\\po_2022_v1.gpkg" in m2["featureTable"]["dataConnection"]["workspaceConnectionString"]
        m5 = json.loads(zf.read("Map5/Annual_Left_Banks.json").decode("utf-8"))
        assert m5["featureTable"]["dataConnection"]["workspaceConnectionString"] == "DATABASE=.\\outputs\\arcgis_pro\\River_Migration.gdb"


def test_install_data_pack_rejects_corrupted_checksum(tmp_path: Path):
    dl = tmp_path / "dl"
    dl.mkdir()
    zip_path = dl / "RiverAnalysisTool_ResultsPack_bad.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("outputs/global_v1/po/2022/po_2022_v1.gpkg", b"tampered")
        zf.writestr(
            "DRIVE_MANIFEST.json",
            json.dumps({"version": "0.1.0", "files": [{"path": "outputs/global_v1/po/2022/po_2022_v1.gpkg", "sha256": "0" * 64}]}),
        )
    with pytest.raises(ValueError, match="Checksum mismatch"):
        install_data_pack(source=zip_path, repo_root=tmp_path / "repo")


def test_install_data_pack_rejects_unlisted_file_when_manifest_present(tmp_path: Path):
    dl = tmp_path / "dl"
    dl.mkdir()
    zip_path = dl / "RiverAnalysisTool_ResultsPack_unlisted.zip"
    payload = b"ok"
    import hashlib
    sha = hashlib.sha256(payload).hexdigest()
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("outputs/global_v1/po/2022/po_2022_v1.gpkg", payload)
        zf.writestr("outputs/global_v1/po/2022/sneaky.gpkg", b"extra")
        zf.writestr(
            "DRIVE_MANIFEST.json",
            json.dumps({"version": "0.1.0", "files": [{"path": "outputs/global_v1/po/2022/po_2022_v1.gpkg", "sha256": sha}]}),
        )
    with pytest.raises(ValueError, match="Unlisted file not in DRIVE_MANIFEST.json"):
        install_data_pack(source=zip_path, repo_root=tmp_path / "repo")


def test_package_data_pack_consolidated_v3_analysis_and_readme(tmp_path: Path):
    src_repo = tmp_path / "src_repo"
    src_repo.mkdir(parents=True, exist_ok=True)
    (src_repo / "pyproject.toml").write_text('[project]\nversion = "0.2.0"\n', encoding="utf-8")
    (src_repo / "toolbox").mkdir(parents=True, exist_ok=True)
    (src_repo / "toolbox" / "RiverAnalysisTools.pyt").write_text("# pyt", encoding="utf-8")

    # 10-river global_v1
    g1 = src_repo / "outputs" / "global_v1" / "po" / "2022" / "po_2022_v1.gpkg"
    g1.parent.mkdir(parents=True, exist_ok=True)
    g1.write_bytes(b"g1")

    # Legacy brahmaputra_1996_2026 must be skipped when v3 merged exists
    legacy = src_repo / "outputs" / "brahmaputra_1996_2026" / "old.gpkg"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(b"old")

    # Consolidated v3 (include merged gpkg + PROGRESS files; skip yearly subfolders, .tif, .vrt, .wkb, .log)
    v3 = src_repo / "outputs" / "brahmaputra_1996_2026_v3"
    v3.mkdir(parents=True, exist_ok=True)
    (v3 / "brahmaputra_1996_2025_merged.gpkg").write_bytes(b"merged")
    (v3 / "PROGRESS.md").write_text("# ok", encoding="utf-8")
    (v3 / "PROGRESS.json").write_text("{}", encoding="utf-8")
    (v3 / "launcher_daemon.log").write_text("log", encoding="utf-8")
    yr_dir = v3 / "1996"
    yr_dir.mkdir()
    (yr_dir / "brahmaputra_1996.gpkg").write_bytes(b"yearly")
    (yr_dir / "mask.tif").write_bytes(b"tif")
    (yr_dir / "mask.vrt").write_bytes(b"vrt")
    cache_dir = v3 / "_dem_barrier_cache"
    cache_dir.mkdir()
    (cache_dir / "tile.wkb").write_bytes(b"wkb")

    # Tools 2 & 3 analysis_v1 (include gpkg, csv, geojson, png, json, md; skip log)
    an = src_repo / "outputs" / "brahmaputra_1996_2025_analysis_v1" / "R4"
    an.mkdir(parents=True, exist_ok=True)
    for fn in ("a.gpkg", "b.csv", "c.geojson", "d.png", "e.json", "f.md", "run.log"):
        (an / fn).write_bytes(b"x")

    # Pack README
    (src_repo / "outputs" / "README_DATA_PACK.md").write_text("# Pack README", encoding="utf-8")
    _create_fake_aprx(src_repo / "River_Migration.aprx")

    items = collect_data_pack_files(repo_root=src_repo)
    rels = {rel for _, rel in items}

    assert "outputs/global_v1/po/2022/po_2022_v1.gpkg" in rels
    assert "outputs/brahmaputra_1996_2026_v3/brahmaputra_1996_2025_merged.gpkg" in rels
    assert "outputs/brahmaputra_1996_2026_v3/PROGRESS.md" in rels
    assert "outputs/brahmaputra_1996_2026_v3/PROGRESS.json" in rels
    assert "outputs/brahmaputra_1996_2026/old.gpkg" not in rels
    assert not any("/1996/" in r or r.endswith((".tif", ".vrt", ".wkb", ".log", ".lock")) for r in rels)
    for fn in ("a.gpkg", "b.csv", "c.geojson", "d.png", "e.json", "f.md"):
        assert f"outputs/brahmaputra_1996_2025_analysis_v1/R4/{fn}" in rels
    assert "outputs/README_DATA_PACK.md" in rels

    zip_out = tmp_path / "dist" / "RiverAnalysisTool_ResultsPack_v0.2.0.zip"
    build_data_pack(out_zip=zip_out, repo_root=src_repo)
    dest_repo = tmp_path / "dest"
    (dest_repo / "toolbox").mkdir(parents=True)
    (dest_repo / "toolbox" / "RiverAnalysisTools.pyt").write_text("# pyt", encoding="utf-8")
    summary = install_data_pack(source=zip_out, repo_root=dest_repo)
    assert summary["installed_count"] == len(rels)
    assert (dest_repo / "outputs" / "README_DATA_PACK.md").is_file()
    assert (dest_repo / "outputs" / "brahmaputra_1996_2026_v3" / "brahmaputra_1996_2025_merged.gpkg").is_file()
