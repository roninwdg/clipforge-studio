@echo off
:: ============================================================
::  Shorts Studio — Pack & Upload to Oracle Cloud Server
::  Run this on your Windows PC to zip and upload the app.
::  Usage: upload_to_server.bat YOUR_SERVER_IP
:: ============================================================

set "SERVER_IP=%1"
for %%I in ("%~dp0..") do set "APP_DIR=%%~fI"
set "ZIP_NAME=shortsstudio.zip"

if "%SERVER_IP%"=="" (
    echo ERROR: Provide your server IP as argument.
    echo Usage: upload_to_server.bat 123.456.789.0
    pause
    exit /b 1
)

echo Packing Shorts Studio...

:: Create zip excluding data, binaries, cache
cd /d "%APP_DIR%\.."
powershell -Command "Compress-Archive -Path '.\ShortsStudio\backend', '.\ShortsStudio\frontend', '.\ShortsStudio\tests', '.\ShortsStudio\run.py', '.\ShortsStudio\tunnel.py', '.\ShortsStudio\requirements.txt', '.\ShortsStudio\deploy' -DestinationPath '.\%ZIP_NAME%' -Force"

echo Uploading to Oracle server at %SERVER_IP%...
scp "%APP_DIR%\..\%ZIP_NAME%" ubuntu@%SERVER_IP%:/home/ubuntu/shortsstudio.zip

echo Running setup script on server...
ssh ubuntu@%SERVER_IP% "bash /home/ubuntu/shortsstudio.zip && bash <(cat /home/ubuntu/shortsstudio.zip | python3 -c 'import zipfile,sys,io; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); z.extract(\"deploy/setup.sh\", \"/home/ubuntu/\")') && bash /home/ubuntu/deploy/setup.sh"

echo.
echo Upload complete! Visit: http://%SERVER_IP%:8000
pause
