#!/usr/bin/env bash
# Runs the agent in the background whenever you are logged in, so scheduled
# discovery and the 12:00 AM email scan happen. Remove with:
#   launchctl unload ~/Library/LaunchAgents/com.jobagent.plist && rm ~/Library/LaunchAgents/com.jobagent.plist
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.jobagent.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jobagent</string>
  <key>ProgramArguments</key><array>
    <string>$ROOT/.venv/bin/python</string><string>-m</string><string>app.main</string></array>
  <key>WorkingDirectory</key><string>$ROOT/backend</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/jobagent.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/jobagent.log</string>
</dict></plist>
PL
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed. Dashboard: http://127.0.0.1:8765"
echo "Tip: to scan at midnight even when the lid is closed, keep the Mac on power and allow wake for network access, or schedule a wake: sudo pmset repeat wakeorpoweron MTWRFSU 23:58:00"
