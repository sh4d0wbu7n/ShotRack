@echo off
setlocal
cd /d "%~dp0"
set "VIRTUAL_ENV=%~dp0.venv"
set "PATH=%VIRTUAL_ENV%\Scripts;%PATH%"
set "TMP=%~dp0.tmp"
set "TEMP=%TMP%"
if not exist "%TMP%" mkdir "%TMP%"
if not exist "%VIRTUAL_ENV%\Scripts\pythonw.exe" (
    echo Bitte zuerst setup_shotrack.ps1 -WithMcp ausfuehren.
    pause
    exit /b 1
)
start "" "%VIRTUAL_ENV%\Scripts\pythonw.exe" -B -m shotrack.manager
