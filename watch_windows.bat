@echo off
title Mektep.edu.kz Grade Agent - Watch Mode
cd /d "%~dp0"

echo ========================================================
echo   Mektep.edu.kz Grade Agent - WATCH Mode
echo   Bot + Web Panel (http://127.0.0.1:8765) + Auto-Watcher
echo ========================================================
echo.

if not exist ".venv\Scripts\python.exe" goto NO_VENV

if not exist ".env" echo [WARNING] .env file not found! Copy .env.example to .env and fill keys.
echo.

start "" http://127.0.0.1:8765
".venv\Scripts\python.exe" main.py watch
echo.
pause
exit /b 0

:NO_VENV
echo [ERROR] Please run setup_windows.bat first!
echo.
pause
exit /b 1
