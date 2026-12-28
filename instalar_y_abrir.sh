#!/bin/sh
# Linux: prepara el entorno la primera vez y abre la app.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
[ -f .venv/.instalado ] || { .venv/bin/python -m pip install -r requirements.txt; touch .venv/.instalado; }
exec .venv/bin/python main.py
