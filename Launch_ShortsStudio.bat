@echo off
title Shorts Studio Launcher
setlocal

set "PROJECT_DIR=%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%PROJECT_DIR%"
if not exist "%PROJECT_DIR%data" mkdir "%PROJECT_DIR%data"

echo ============================================================
echo   Shorts Studio - One-Click Launcher
echo ============================================================
echo.

:: 1. Verify Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found on PATH.
    echo Please install Python 3.11+ from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

:: 2. Check if required packages are installed; install automatically if missing
python -c "import uvicorn, fastapi, edge_tts, mutagen, requests, pydantic" >nul 2>&1
if errorlevel 1 (
    echo Installing required Python packages ^(first-time setup^)...
    echo This may take a minute. Please wait...
    echo.
    python -m pip install -r "%PROJECT_DIR%requirements.txt"
    if errorlevel 1 (
        echo.
        echo [ERROR] Failed to install packages from requirements.txt.
        pause
        exit /b 1
    )
    echo.
)

:: 3. Check if server is already running
curl.exe -sf http://127.0.0.1:8000/api/status >nul 2>&1
if not errorlevel 1 (
    echo Server is already running! Opening browser...
    start "" "http://localhost:8000"
    exit /b 0
)

:: 4. Start server in a minimized console window so it stays running
echo Starting Shorts Studio server...
start "Shorts Studio Server" /MIN cmd /k python run.py

:: 5. Wait up to 30 seconds for the server to become ready
set /a TRIES=0
:wait_loop
ping -n 2 127.0.0.1 >nul
curl.exe -sf http://127.0.0.1:8000/api/status >nul 2>&1
if not errorlevel 1 goto server_ready
set /a TRIES+=1
if %TRIES% LSS 30 goto wait_loop

echo.
echo [ERROR] Server did not respond on port 8000 after 30 seconds.
echo Check the minimized "Shorts Studio Server" window for details.
pause
exit /b 1

:server_ready
echo Server is ready! Opening http://localhost:8000 ...
start "" "http://localhost:8000"
exit /b 0
