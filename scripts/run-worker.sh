#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec .venv/bin/python -m uvicorn gesture_game.worker:app --app-dir src --host 127.0.0.1 --port 18765
