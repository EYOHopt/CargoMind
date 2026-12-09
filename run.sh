#!/usr/bin/env sh
# CargoMind launcher for macOS / Linux:  sh run.sh
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt || exit 1
[ -f .env ] || cp .env.example .env
echo "CargoMind is starting at http://localhost:8000 (your API key goes in .env; Ctrl+C stops it)"
exec .venv/bin/python -m uvicorn app.main:app --port 8000
