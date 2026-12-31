@echo off
chcp 65001 >nul
echo === Mektep.edu.kz Баға Агенті — WATCH режимі ===
echo Telegram-да "Кезекке қосу" басқан сәтте агент өзі браузерде толтыруды бастайды.
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo Алдымен setup_windows.bat файлын іске қосыңыз!
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
start "" http://127.0.0.1:8765
python main.py watch
pause
