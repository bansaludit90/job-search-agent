#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
. .venv/bin/activate
cd backend
( sleep 2; open "http://127.0.0.1:8765" ) &
exec python -m app.main
