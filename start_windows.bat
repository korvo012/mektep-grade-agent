@echo off
title Mektep.edu.kz Grade Agent - Run
cd /d "%~dp0"

echo ========================================================
echo   Mektep.edu.kz Grade Agent - Bot + Web Panel
echo   Web Panel: http://127.0.0.1:8765
echo ========================================================
echo.

if not exist ".venv\Scripts\python.exe" goto NO_VENV

start "" http://127.0.0.1:8765
".venv\Scripts\python.exe" main.py run
echo.
pause
exit /b 0

:NO_VENV
echo [ERROR] Please run setup_windows.bat first!
echo.
pause
exit /b 1
