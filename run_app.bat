@echo off
setlocal
cd /d "%~dp0"
title NTU Campus WebGIS Server

if not defined PORT set "PORT=5000"
if not defined HOST set "HOST=127.0.0.1"
set "OPEN_HOST=%HOST%"
if /i "%HOST%"=="0.0.0.0" set "OPEN_HOST=127.0.0.1"

if not exist "app.py" (
    echo [LOI] Khong tim thay tep app.py trong thu muc 03_WebGIS_UngDung.
    pause
    exit /b 1
)
if not exist "ntu_campus.gpkg" (
    echo [LOI] Khong tim thay CSDL "ntu_campus.gpkg" trong thu muc 03_WebGIS.
    pause
    exit /b 1
)

set "PY_CMD="
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>&1 && set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import sys" >nul 2>&1 && set "PY_CMD=python"
    )
)
if not defined PY_CMD if exist "%LOCALAPPDATA%\Python\bin\python.exe" (
    set PY_CMD="%LOCALAPPDATA%\Python\bin\python.exe"
)

if not defined PY_CMD (
    echo [LOI] Khong tim thay Python 3 tren may nay.
    echo Vui long cai dat Python 3 va chay: pip install -r requirements.txt
    pause
    exit /b 1
)

%PY_CMD% -c "import flask, networkx" >nul 2>&1
if errorlevel 1 (
    echo [LOI] Thieu thu vien Python ^(can Flask va NetworkX^).
    echo Hay mo PowerShell/CMD tai thu muc goc va chay: pip install -r requirements.txt
    pause
    exit /b 1
)

echo ============================================================
echo   DANG KHOI DONG UNG DUNG WEBGIS KHUON VIEN DH NHA TRANG
echo   CSDL: ntu_campus.gpkg (EPSG:32649)
echo   Lang nghe: http://%HOST%:%PORT%  ^|  Trinh duyet: http://%OPEN_HOST%:%PORT%
echo ============================================================

start "" /b cmd /c "timeout /t 2 /nobreak >nul & start "" "http://%OPEN_HOST%:%PORT%""
%PY_CMD% app.py
if errorlevel 1 (
    echo.
    echo [LOI] May chu WebGIS dung dot ngot. Kiem tra thong bao o tren hoac thu doi cong: set PORT=5050
    pause
    exit /b 1
)
pause
