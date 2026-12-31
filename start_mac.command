#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "=== Mektep.edu.kz Баға Агенті (macOS/Linux) ==="
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
  source .venv/bin/activate
  pip install --upgrade pip
  pip install -r requirements.txt
  playwright install chromium
else
  source .venv/bin/activate
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo ".env файлы жасалды. Алдымен кілттерді толтырыңыз: $(pwd)/.env"
fi

(sleep 2 && (open http://127.0.0.1:8765 2>/dev/null || xdg-open http://127.0.0.1:8765 2>/dev/null || true)) &
python3 main.py run
