@echo off
chcp 65001 >nul
echo === Mektep.edu.kz калибрлеу ===
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo Алдымен setup_windows.bat файлын іске қосыңыз!
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
python main.py calibrate
pause
