# Google Drive Results Packs (Share & Auto-Install)

Lightweight workflow for sharing extracted river results (GeoPackages, File Geodatabases, and `River_Migration.aprx`) without uploading raw satellite GeoTIFFs.

## When a User Downloads Results from Google Drive

When a user says they downloaded a RiverAnalysisTool Results Pack ZIP (or folder) from Google Drive into `Downloads` and asks to place it so ArcGIS Pro and Python tools work:

1. Run the installer from the repository root:
   ```bash
   python scripts/install_data_pack.py
   ```
   - Auto-searches `~/Downloads` for the newest `RiverAnalysisTool_ResultsPack_*.zip` (or extracted folder with `DRIVE_MANIFEST.json`).
   - Pass `--source "<path>"` if saved outside `Downloads`, or `--dry-run` to preview file counts first.
   - Verifies SHA-256 checksums against `DRIVE_MANIFEST.json` before writing.
   - Places outputs cleanly under `outputs/` (`outputs/global_v1/<river>/<year>/`, `outputs/arcgis_pro/River_Migration.gdb`) and places `River_Migration.aprx` at the repository root.
   - Automatically relinks `River_Migration.aprx` so its default geodatabase (`outputs/arcgis_pro/River_Migration.gdb`), default toolbox (`toolbox/RiverAnalysisTools.pyt`), folder connections, and map layers resolve to the local repository path with no broken data sources.
2. Verify installation before replying:
   ```bash
   river-analysis doctor
   ```
   Confirm `install_data_pack.py` reported `installed_count > 0` and non-empty `relink` paths, then let the user know they can open `River_Migration.aprx` directly in ArcGIS Pro.

## Repairing an Existing ArcGIS Pro Project Locally

If a user moves or clones the repository or renames folders and layers show broken red exclamation marks in ArcGIS Pro:

```bash
python scripts/install_data_pack.py --relink-only
```

## Packaging Results for Google Drive Upload (Maintainers)

To bundle consolidated `outputs/` results and a portable relinked `River_Migration.aprx` (excluding raw satellite imagery and `.lock` files):

```bash
python scripts/dev/package_data_pack.py --check   # preview file count and size
python scripts/dev/package_data_pack.py           # creates dist/RiverAnalysisTool_ResultsPack_v<ver>.zip
```

Upload the resulting ZIP from `dist/` to Google Drive and share the link. Collaborators only need to download it into `Downloads` and ask their coding agent to install it.
