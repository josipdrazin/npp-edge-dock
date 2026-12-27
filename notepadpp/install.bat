@echo off
setlocal enabledelayedexpansion

:: Resolve repo directories relative to notepadpp\install.bat
set "NPP_PKG_DIR=%~dp0"
if "%NPP_PKG_DIR:~-1%"=="\" set "NPP_PKG_DIR=%NPP_PKG_DIR:~0,-1%"
for %%I in ("%NPP_PKG_DIR%\..") do set "REPO_ROOT=%%~fI"
set "CORE_DIR=%REPO_ROOT%\core"

if not exist "%CORE_DIR%\unified_viewer.py" (
    echo [ERROR] Could not find core\ directory at "%CORE_DIR%".
    pause
    exit /b 1
)

:: 1. Locate Notepad++ installation (64-bit, 32-bit, or user-provided)
set "NPP_DIR="
for %%P in (
    "%ProgramFiles%\Notepad++"
    "%ProgramFiles(x86)%\Notepad++"
    "%LOCALAPPDATA%\Programs\Notepad++"
    "%USERPROFILE%\apps\Notepad++"
) do (
    if exist "%%~P\notepad++.exe" (
        set "NPP_DIR=%%~P"
        goto :found_npp
    )
)

set /p "NPP_DIR=Enter your Notepad++ folder path: "
set "NPP_DIR=%NPP_DIR:"=%"
if not exist "%NPP_DIR%\notepad++.exe" (
    echo [ERROR] notepad++.exe not found in "%NPP_DIR%".
    pause
    exit /b 1
)

:found_npp
echo [OK] Found Notepad++ at: "%NPP_DIR%"

:: Detect 32-bit vs 64-bit architecture from native PE header of PythonScript.dll
set "PS_DIR=%NPP_DIR%\plugins\PythonScript"
if not exist "%PS_DIR%\PythonScript.dll" (
    echo [ERROR] PythonScript plugin not found at "%PS_DIR%".
    echo Please install PythonScript via Plugins -^> Plugins Admin first.
    pause
    exit /b 1
)

set "PIP_PLATFORM=win_amd64"
powershell -NoProfile -Command "$fs=[IO.File]::OpenRead('%PS_DIR%\PythonScript.dll'); $br=New-Object IO.BinaryReader($fs); $fs.Seek(0x3C,0)|Out-Null; $pe=$br.ReadInt32(); $fs.Seek($pe+4,0)|Out-Null; $m=$br.ReadUInt16(); $fs.Close(); if($m -eq 0x014c){exit 1}" 2>nul
if errorlevel 1 set "PIP_PLATFORM=win32"

:: Determine portable vs %APPDATA% PythonScript scripts path
if exist "%NPP_DIR%\doLocalConf.xml" (
    set "SCRIPTS_DIR=%NPP_DIR%\plugins\Config\PythonScript\scripts"
) else (
    set "SCRIPTS_DIR=%APPDATA%\Notepad++\plugins\Config\PythonScript\scripts"
)

set "TARGET_PKG_DIR=%SCRIPTS_DIR%\npp_edge_dock"
set "TARGET_CORE_DIR=%TARGET_PKG_DIR%\core"
set "SITE_PKGS=%PS_DIR%\lib\site-packages"

if not exist "%SCRIPTS_DIR%" mkdir "%SCRIPTS_DIR%"
if not exist "%TARGET_CORE_DIR%" mkdir "%TARGET_CORE_DIR%"
if not exist "%SITE_PKGS%" mkdir "%SITE_PKGS%"

:: 2. Install wxPython (auto-detect PythonScript 3 vs PythonScript 2.7)
if not exist "%SITE_PKGS%\wx\__init__.py" (
    if exist "%PS_DIR%\python3*.dll" (
        echo [INFO] Detected PythonScript 3 ^(%PIP_PLATFORM%^). Installing wxPython...
        python -m pip install --only-binary=:all: --platform %PIP_PLATFORM% --target "%SITE_PKGS%" wxPython
    ) else (
        echo [INFO] Detected PythonScript 2.7 ^(%PIP_PLATFORM%^). Installing wxPython ^<4.1...
        python -m pip install --only-binary=:all: --platform %PIP_PLATFORM% --python-version 27 --abi cp27m --target "%SITE_PKGS%" "wxPython<4.1"
    )
    if errorlevel 1 (
        echo [WARN] pip install failed. Ensure Python with pip is on PATH or install wxPython manually.
    )
) else (
    echo [OK] wxPython already installed in "%SITE_PKGS%".
)

:: 3. Copy package and core modules into scripts\npp_edge_dock\
echo [INFO] Copying npp_edge_dock package to "%TARGET_PKG_DIR%"...
if exist "%REPO_ROOT%\__init__.py" copy /Y "%REPO_ROOT%\__init__.py" "%TARGET_PKG_DIR%\__init__.py" >nul
copy /Y "%CORE_DIR%\*.py" "%TARGET_CORE_DIR%\" >nul

:: 4. Copy launcher into scripts\
echo [INFO] Copying launcher to "%SCRIPTS_DIR%"...
copy /Y "%NPP_PKG_DIR%\npp_edge_dock_launcher.py" "%SCRIPTS_DIR%\npp_edge_dock_launcher.py" >nul

echo.
echo [DONE] Installation complete!
echo Run "npp_edge_dock_launcher" from Plugins -^> PythonScript -^> Scripts in Notepad++.
pause
