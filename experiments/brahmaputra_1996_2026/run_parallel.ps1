$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $RepoRoot
New-Item -ItemType Directory -Force -Path "outputs\brahmaputra_1996_2026" | Out-Null

$CondaEnv = Join-Path $env:LOCALAPPDATA "ESRI\conda\envs\arcgispro-py3-clone"
if (Test-Path (Join-Path $CondaEnv "Library\share\proj")) {
    $env:PROJ_LIB = Join-Path $CondaEnv "Library\share\proj"
    $env:PROJ_DATA = $env:PROJ_LIB
}
if (Test-Path (Join-Path $CondaEnv "Library\share\gdal")) {
    $env:GDAL_DATA = Join-Path $CondaEnv "Library\share\gdal"
}
$env:PYTHONPATH = Join-Path $RepoRoot "src"

$py = Join-Path $CondaEnv "python.exe"
if (-not (Test-Path $py)) { $py = "python" }
& $py -u experiments\brahmaputra_1996_2026\run_brahmaputra_30yr.py `
    --start-year 1996 `
    --end-year 2025 `
    --parallel-years 5 `
    --max-pc-years 3 `
    --max-s2-years 2 `
    --max-tile-workers 5 `
    --max-workers 5 `
    @args *> outputs\brahmaputra_1996_2026\run.log
