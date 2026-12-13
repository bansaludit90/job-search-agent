#!/usr/bin/env bash
# One-time setup on macOS. Run from the repository root: ./scripts/setup_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null || { echo "Install Python 3.11+ first (https://www.python.org/downloads/ or 'brew install python')"; exit 1; }
command -v npm >/dev/null || { echo "Install Node.js 20+ first (https://nodejs.org or 'brew install node')"; exit 1; }
python3 -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r backend/requirements.txt
# Optional whole-database encryption. Skipped quietly if no wheel exists for this Mac.
pip install -q sqlcipher3-binary 2>/dev/null && echo "SQLCipher enabled" || echo "SQLCipher not available; using field-level encryption"
(cd frontend && npm install --silent && npm run build --silent)
(cd backend && python -m pytest -q)
echo
echo "Setup complete. Start it with: ./scripts/start.sh"
echo "To start automatically at login (needed for the 12 AM email scan): ./scripts/install_launch_agent.sh"
