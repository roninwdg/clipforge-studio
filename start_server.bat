@echo off
:: Shorts Studio - Auto Start Script
:: Starts the web server + Cloudflare tunnel silently in the background

set "PROJECT_DIR=%~dp0"
set "PYTHON=python"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

cd /d "%PROJECT_DIR%"
if not exist "%PROJECT_DIR%data" mkdir "%PROJECT_DIR%data"

:: Start the web server (background, hidden window)
start "" /B %PYTHON% run.py > "%PROJECT_DIR%data\server.log" 2>&1

:: Wait 4 seconds for server to boot before starting tunnel
timeout /t 4 /nobreak >nul

:: Start the Cloudflare tunnel (background, hidden window)
start "" /B %PYTHON% tunnel.py >> "%PROJECT_DIR%data\tunnel.log" 2>&1

exit
