@echo off
setlocal enabledelayedexpansion

echo ============================================================
echo      River Analysis Toolset: One-Click Installer
echo ============================================================
echo.

:: Check if we are already in an ArcGIS Pro environment
conda info >nul 2>&1
if %errorlevel% equ 0 (
    echo [INFO] Conda detected. Proceeding with setup...
    python "%~dp0setup_environment.py"
    goto end
)

:: Try to find proenv.bat
set "PRO_PATH=C:\Program Files\ArcGIS\Pro\bin\Python\Scripts\proenv.bat"
if exist "!PRO_PATH!" (
    echo [INFO] Found ArcGIS Pro environment at !PRO_PATH!
    echo [INFO] Initializing environment and running setup...
    call "!PRO_PATH!" python "%~dp0setup_environment.py"
    goto end
)

:: If not found, ask user to run from Python Command Prompt
echo [ERROR] Could not automatically find the ArcGIS Pro Python environment.
echo.
echo Please follow these steps:
echo 1. Open the Windows Start Menu.
echo 2. Search for "Python Command Prompt" (it has an ArcGIS icon).
echo 3. In that window, navigate to this folder and run:
echo    python setup_environment.py
echo.
pause

:end
if %errorlevel% neq 0 (
    echo.
    echo [FAILED] Setup did not complete successfully.
) else (
    echo.
    echo [SUCCESS] Setup process finished.
)
pause
