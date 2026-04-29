#!/bin/bash
# stop.sh — Stop the TradeLab server
PORT=8765

if command -v lsof &>/dev/null; then
  PID=$(lsof -ti tcp:$PORT 2>/dev/null)
elif command -v ss &>/dev/null; then
  PID=$(ss -tlnp 2>/dev/null | grep ":$PORT " | grep -oP 'pid=\K\d+')
else
  echo "Cannot detect running server."
  exit 1
fi

if [ -z "$PID" ]; then
  echo "TradeLab is not running."
  exit 0
fi

kill $PID 2>/dev/null
echo "TradeLab stopped."
