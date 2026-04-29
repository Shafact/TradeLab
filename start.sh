#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT=8765
URL="http://localhost:${PORT}"

# Detect python command
if command -v python3 &>/dev/null; then
  PY=python3
elif command -v python &>/dev/null; then
  PY=python
else
  echo "Error: python not found"
  exit 1
fi

# Check if server is already running
already_running=false
if command -v lsof &>/dev/null; then
  lsof -ti tcp:${PORT} &>/dev/null && already_running=true
elif command -v ss &>/dev/null; then
  ss -tlnp 2>/dev/null | grep -q ":${PORT} " && already_running=true
elif command -v netstat &>/dev/null; then
  netstat -an 2>/dev/null | grep -q ":${PORT} .*LISTEN" && already_running=true
else
  curl -s --max-time 1 "${URL}" &>/dev/null && already_running=true
fi

if $already_running; then
  echo "TradeLab already running at ${URL}"
else
  $PY "${DIR}/server.py" "${PORT}" &>/dev/null &
  disown 2>/dev/null || true
  echo "TradeLab started at ${URL}"
  for i in {1..10}; do
    curl -s --max-time 1 "${URL}" &>/dev/null && break
    sleep 0.3
  done
fi

# Open browser (cross-platform)
if command -v xdg-open &>/dev/null; then
  xdg-open "${URL}"
elif command -v open &>/dev/null; then
  open "${URL}"
elif command -v start &>/dev/null; then
  start "${URL}"
elif [ -n "${MSYSTEM:-}" ] || [ -n "${MINGW_PREFIX:-}" ]; then
  # Git Bash / MSYS2 on Windows
  cmd.exe //c start "${URL}" 2>/dev/null
else
  echo "Open ${URL} in your browser."
fi
