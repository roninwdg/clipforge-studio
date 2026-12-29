@echo off
:: Shorts Studio - Stop Server Script
echo Stopping Shorts Studio server and tunnel...

:: Kill uvicorn / python processes running our server
for /f "tokens=1" %%p in ('wmic process where "name='python.exe' and commandline like '%%run.py%%'" get processid ^| findstr /r "[0-9]"') do (
    taskkill /PID %%p /F >nul 2>&1
)

:: Kill cloudflared
taskkill /IM cloudflared.exe /F >nul 2>&1

echo Done. Shorts Studio stopped.
pause
