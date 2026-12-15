@echo off
rem Always launch the current source checkout.
set "ROOT=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%run_shotrack.ps1"
exit /b %errorlevel%
