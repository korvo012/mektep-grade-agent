@echo off
chcp 65001 >nul
echo === Mektep.edu.kz Баға Агенті — Бірінші орнату ===
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [ҚАТЕ] Python табылмады! https://www.python.org/downloads/ сайтынан Python орнатыңыз ("Add Python to PATH" белгілеңіз).
    pause
    exit /b 1
)

if not exist ".venv" (
    echo 1/4 Виртуалды орта жасалуда...
    python -m venv .venv
)

call .venv\Scripts\activate.bat
echo 2/4 Кітапханалар орнатылуда...
python -m pip install --upgrade pip
pip install -r requirements.txt

echo 3/4 Chromium браузері орнатылуда...
playwright install chromium

if not exist ".env" (
    echo 4/4 .env файлы жасалуда...
    copy .env.example .env >nul
    echo Енді .env файлын Блокнотпен ашып, 3 кілтті толтырыңыз!
    notepad .env
)

echo.
echo [ДАЙЫН] Енді start_windows.bat файлын екі рет шертіп іске қосыңыз!
pause
