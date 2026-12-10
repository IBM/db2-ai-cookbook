#!/usr/bin/env bash
# Start (or restart) the demo. ./run.sh --stop to stop it.
# If the gosales-app systemd service is installed, it is managed through systemctl.
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-$(sed -n 's/^PORT=//p' "$APP_DIR/.env" 2>/dev/null || true)}"   # same PORT app.py reads
PORT="${PORT:-5050}"
PIDFILE=/tmp/idax-demo.pid
LOG=/tmp/idax-demo.log

if systemctl cat gosales-app.service >/dev/null 2>&1; then
  case "${1:-}" in
    --stop)   sudo systemctl stop gosales-app; echo "stopped" ;;
    --status) systemctl is-active --quiet gosales-app \
                && echo "running (systemd, PID $(systemctl show -p MainPID --value gosales-app), port $PORT)" \
                || echo "not running" ;;
    *)        sudo systemctl restart gosales-app
              for _ in {1..25}; do
                curl -s -o /dev/null "http://localhost:$PORT/" && { echo "ready:  http://localhost:$PORT/"; exit 0; }
                sleep 0.4
              done
              echo "did not come up — see: journalctl -u gosales-app" >&2; exit 1 ;;
  esac
  exit 0
fi

stop() {
  if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true; sleep 1
    kill -9 "$(cat "$PIDFILE")" 2>/dev/null || true
  fi
  rm -f "$PIDFILE"
}

[[ "${1:-}" == "--stop" ]] && { stop; echo "stopped"; exit 0; }
[[ "${1:-}" == "--status" ]] && {
  if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
  then echo "running (PID $(cat "$PIDFILE"), port $PORT)"; else echo "not running"; fi; exit 0; }

stop
cd "$APP_DIR"
source .venv/bin/activate
nohup python app.py >"$LOG" 2>&1 &
echo $! >"$PIDFILE"
for _ in {1..25}; do
  curl -s -o /dev/null "http://localhost:$PORT/" && { echo "ready:  http://localhost:$PORT/"; exit 0; }
  sleep 0.4
done
echo "did not come up — see $LOG" >&2; exit 1
