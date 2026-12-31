@echo off
title Mektep.edu.kz Grade Agent - Setup
cd /d "%~dp0"

echo ========================================================
echo   Mektep.edu.kz Grade Agent - First-time Setup
echo ========================================================
echo.

set "PY_CMD="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto FOUND_PY

python --version >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto FOUND_PY

goto NO_PYTHON

:FOUND_PY
echo [OK] Python found: %PY_CMD%
%PY_CMD% --version
echo.

if exist ".venv\Scripts\python.exe" goto VENV_OK
echo [1/4] Creating virtual environment .venv ...
%PY_CMD% -m venv .venv
if errorlevel 1 goto FAIL
goto INSTALL_DEPS

:VENV_OK
echo [1/4] .venv already exists, skipping...

:INSTALL_DEPS
echo.
echo [2/4] Installing Python packages ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto FAIL
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto FAIL

echo.
echo [3/4] Installing Chromium browser ...
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto FAIL

echo.
if exist ".env" goto ENV_OK
echo [4/4] Creating .env from .env.example ...
copy ".env.example" ".env" >nul
echo Now fill in 3 keys in Notepad:
echo   TELEGRAM_BOT_TOKEN
echo   TELEGRAM_ALLOWED_USER_IDS
echo   GEMINI_API_KEY
start "" notepad.exe ".env"
goto DONE

:ENV_OK
echo [4/4] .env already exists, skipping...

:DONE
echo.
echo ========================================================
echo   [DONE] Setup finished successfully!
echo   Next steps:
echo     1. Fill keys in .env and save it.
echo     2. Double-click calibrate_windows.bat once.
echo     3. Double-click watch_windows.bat to run!
echo ========================================================
echo.
pause
exit /b 0

:NO_PYTHON
echo [ERROR] Python 3 not found on this PC!
echo.
echo Please download and install Python from:
echo   https://www.python.org/downloads/
echo.
echo IMPORTANT: Check the box "Add Python to PATH" during install!
echo Then run setup_windows.bat again.
echo.
pause
exit /b 1

:FAIL
echo.
echo [ERROR] Setup failed. Please read the error message above.
echo.
pause
exit /b 1
