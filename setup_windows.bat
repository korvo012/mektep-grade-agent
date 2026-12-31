@echo off
title Mektep.edu.kz Grade Agent - Setup
cd /d "%~dp0"

echo ========================================================
echo   Mektep.edu.kz Grade Agent - First-time Setup
echo ========================================================
echo Folder: %CD%
echo.

echo %CD% | findstr /i "OneDrive" >nul
if not errorlevel 1 goto WARN_ONEDRIVE
goto FIND_PY

:WARN_ONEDRIVE
echo [WARNING] This folder is inside OneDrive!
echo OneDrive often locks .venv files and causes crash errors (0xC0000005).
echo RECOMMENDED: Move this folder to C:\mektep-grade-agent and run setup there.
echo.

:FIND_PY
set "PY_CMD="

py -3.12 --version >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3.12"
if defined PY_CMD goto FOUND_PY

py -3.13 --version >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3.13"
if defined PY_CMD goto FOUND_PY

py -3.11 --version >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3.11"
if defined PY_CMD goto FOUND_PY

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

if not exist ".venv" goto CREATE_VENV
".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if not errorlevel 1 goto VENV_OK
echo [INFO] Found broken .venv folder from previous run. Removing...
rmdir /s /q ".venv"

:CREATE_VENV
echo [1/4] Creating virtual environment .venv ...
%PY_CMD% -m venv .venv
if errorlevel 1 goto VENV_FAIL
goto INSTALL_DEPS

:VENV_OK
echo [1/4] .venv is already ready, skipping...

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

:VENV_FAIL
echo.
echo [ERROR] Failed to create .venv!
echo Common causes on Windows:
echo   1. Folder is inside OneDrive or has Cyrillic letters in path.
echo      FIX: Move folder to C:\mektep-grade-agent
echo   2. Python version is too new (e.g. 3.15).
echo      FIX: Install Python 3.12 from https://www.python.org/downloads/
echo           (check "Add Python to PATH")
echo.
pause
exit /b 1

:NO_PYTHON
echo [ERROR] Python 3 not found on this PC!
echo.
echo Please install Python 3.12 from:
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
echo If installing packages failed on Python 3.15, install Python 3.12!
echo.
pause
exit /b 1
