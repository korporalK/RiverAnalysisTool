<#
.SYNOPSIS
    Safely organizes untracked local GIS/raster/backup clutter in the repository root
    into `local_archive/` without touching tracked files or active sessions.

.DESCRIPTION
    Defaults strictly to -DryRun mode. Nothing is moved unless -Execute is explicitly
    specified. Before moving anything in -Execute mode, the script verifies that no
    `ArcGISPro` or `python` processes are currently running and refuses to proceed
    if any are active (protecting live runs and open geodatabase locks).

    Never touches git-tracked files, `scripts/api_credentials.json`, `.git/`, `.venv*/`,
    `rivers/`, `sample_data/`, `outputs/`, `data/`, `data_nogee/`, or `DEM_Cache/`.

.PARAMETER RepoRoot
    Repository root directory. Defaults to two levels above this script.

.PARAMETER Execute
    Perform the actual file/directory moves. Without -Execute, runs in -DryRun mode.

.PARAMETER DryRun
    Preview planned moves without modifying the filesystem (default: $true unless -Execute is set).

.EXAMPLE
    pwsh -File scripts/dev/maintenance/organize_local_assets.ps1
    # Dry-run preview of all candidate local assets

.EXAMPLE
    pwsh -File scripts/dev/maintenance/organize_local_assets.ps1 -Execute
    # Moves untracked legacy root .gdb, .tif, river_inputs-*, .pyt.bak, and stray geojson into local_archive/
#>

[CmdletBinding()]
param(
    [Parameter()]
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path,

    [Parameter()]
    [switch]$Execute,

    [Parameter()]
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Strictly default to DryRun unless -Execute is explicitly passed.
if ($Execute -and $DryRun) {
    throw "Cannot specify both -Execute and -DryRun."
}
$IsDryRun = -not $Execute.IsPresent

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "  RiverAnalysisTool Local Asset Organizer" -ForegroundColor Cyan
Write-Host ("  Mode      : {0}" -f ($(if ($IsDryRun) { "DRY-RUN (no filesystem changes)" } else { "EXECUTE" }))) -ForegroundColor Cyan
Write-Host "  RepoRoot  : $RepoRoot" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $RepoRoot)) {
    throw "RepoRoot does not exist: $RepoRoot"
}

# 1. Active process safety gate (ArcGIS Pro & Python)
$activeProcs = @()
foreach ($procName in @("ArcGISPro", "python", "pythonw")) {
    $found = Get-Process -Name $procName -ErrorAction SilentlyContinue
    if ($found) {
        $activeProcs += $found
    }
}

if ($activeProcs.Count -gt 0) {
    $summary = ($activeProcs | ForEach-Object { "$($_.ProcessName) (PID $($_.Id))" }) -join ", "
    if (-not $IsDryRun) {
        Write-Error "ABORTED: Active ArcGISPro/python processes detected: $summary. Close active sessions before running -Execute."
        exit 2
    }
    Write-Warning "Active ArcGISPro/python processes detected ($summary). -Execute would refuse to run while these are active."
} else {
    Write-Host "[OK] No active ArcGISPro or python processes detected." -ForegroundColor Green
}

# 2. Load git-tracked paths so tracked files are NEVER moved
$trackedSet = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
$gitExe = Get-Command git -ErrorAction SilentlyContinue
if ($gitExe) {
    $trackedLines = & git -C $RepoRoot ls-files 2>$null
    if ($LASTEXITCODE -eq 0) {
        foreach ($line in $trackedLines) {
            if ($line) {
                $norm = ($line -replace '/', '\').TrimStart('\')
                [void]$trackedSet.Add($norm)
            }
        }
    }
}

# 3. Protected paths that must NEVER be touched
$protectedNames = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
foreach ($p in @(
    ".git", ".gitignore", ".venv", ".backups", ".agents",
    "data", "data_nogee", "DEM_Cache", "tile_cache",
    "docs", "docs_site", "experiments", "outputs", "rivers", "sample_data", "scripts", "src", "tests", "toolbox",
    "local_archive", "River_Migration.aprx"
)) {
    [void]$protectedNames.Add($p)
}

# 4. Classify untracked root items eligible for local_archive/
$archiveRoot = Join-Path $RepoRoot "local_archive"
$plannedMoves = [System.Collections.Generic.List[PSCustomObject]]::new()

$rootItems = Get-ChildItem -LiteralPath $RepoRoot -Force
foreach ($item in $rootItems) {
    $name = $item.Name

    # Never touch protected directories/files, secrets, or tracked files
    if ($protectedNames.Contains($name)) { continue }
    if ($name -like "*api_credentials.json*") { continue }
    if ($trackedSet.Contains($name)) { continue }

    $category = $null
    if ($item.PSIsContainer) {
        if ($name -like "*.gdb") {
            $category = "gdb"
        } elseif ($name -like "river_inputs-*") {
            $category = "river_inputs"
        }
    } else {
        if ($name -like "*.tif" -or $name -like "*.tif.ovr" -or $name -like "*.tif.aux.xml" -or $name -like "*.tfw") {
            $category = "rasters"
        } elseif ($name -like "*.pyt.bak" -or $name -like "*.aprx.bak" -or $name -like "*.bak") {
            $category = "backups"
        } elseif ($name -in @("kulgam_osm.geojson", "Ganga_Centerline_WGS84.geojson")) {
            $category = "stray_geojson"
        }
    }

    if ($category) {
        $destDir = Join-Path $archiveRoot $category
        $destPath = Join-Path $destDir $name
        if (Test-Path -LiteralPath $destPath) {
            $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
            $destPath = Join-Path $destDir "${name}.${stamp}"
        }
        $plannedMoves.Add([PSCustomObject]@{
            Category    = $category
            Source      = $item.FullName
            Destination = $destPath
            IsDir       = $item.PSIsContainer
        })
    }
}

if ($plannedMoves.Count -eq 0) {
    Write-Host "`nNo untracked root clutter found matching archive rules." -ForegroundColor Green
    exit 0
}

Write-Host ("`nPlanned moves ({0} items):" -f $plannedMoves.Count) -ForegroundColor Yellow
foreach ($m in $plannedMoves) {
    $kind = if ($m.IsDir) { "[DIR ]" } else { "[FILE]" }
    Write-Host ("  {0} [{1,-13}] {2} -> {3}" -f $kind, $m.Category, $m.Source, $m.Destination)
}

if ($IsDryRun) {
    Write-Host "`nDRY-RUN complete. Re-run with -Execute (after closing ArcGIS Pro / Python) to apply moves." -ForegroundColor Cyan
    exit 0
}

foreach ($m in $plannedMoves) {
    $parentDir = Split-Path -Parent $m.Destination
    if (-not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
    }
    Move-Item -LiteralPath $m.Source -Destination $m.Destination
    Write-Host ("  [MOVED] {0} -> {1}" -f (Split-Path -Leaf $m.Source), $m.Destination) -ForegroundColor Green
}

Write-Host "`nExecution complete. Archived $($plannedMoves.Count) items under $archiveRoot." -ForegroundColor Green
