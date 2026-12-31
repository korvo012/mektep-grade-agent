@echo off
title Mektep.edu.kz Grade Agent - Calibrate
cd /d "%~dp0"

echo ========================================================
echo   Mektep.edu.kz Selector Calibration Helper
echo ========================================================
echo.

if not exist ".venv\Scripts\python.exe" goto NO_VENV

".venv\Scripts\python.exe" main.py calibrate
echo.
pause
exit /b 0

:NO_VENV
echo [ERROR] Please run setup_windows.bat first!
echo.
pause
exit /b 1
