@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0iniciar_aero_studio.ps1" %*
if errorlevel 1 pause
