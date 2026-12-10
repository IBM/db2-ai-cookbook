#!/usr/bin/env bash
# Run the whole recipe — both llama.cpp servers and the web UI — with one command.
#
#   ./run.sh              start everything and wait until the UI answers (default)
#   ./run.sh stop         stop everything
#   ./run.sh status       one line per piece
#   ./run.sh install      install systemd units: start on boot, restart on crash, and an
#                         hourly health check (healthcheck.sh) that brings back anything down
#   ./run.sh uninstall    remove those units
#
# Once installed, start/stop/status go through systemctl; before that, start runs the
# pieces as plain background processes (lost on reboot).
#
# Env: PORT (UI, default 8000), HOST (UI bind, default 127.0.0.1 — see ui/run.sh before
# changing it: the UI has no authentication). Once installed, both default to the values
# in the installed unit.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR=/etc/systemd/system
# Defaults come from the installed UI unit, so a bare re-install keeps its bind address.
unit_env() { [[ -f "$UNIT_DIR/rag-haystack-ui.service" ]] && \
  grep -oP "(?<=[ =])$1=\K\S+" "$UNIT_DIR/rag-haystack-ui.service" | head -1; }
PORT="${PORT:-$(unit_env PORT || true)}"; PORT="${PORT:-8000}"
HOST="${HOST:-$(unit_env HOST || true)}"; HOST="${HOST:-127.0.0.1}"
SERVICES=(rag-haystack-embed rag-haystack-chat rag-haystack-ui)
UI_LOG="$APP_DIR/logs/ui.log"
UI_URL="http://127.0.0.1:$PORT/api/status"

installed() { [[ -f "$UNIT_DIR/rag-haystack-ui.service" ]]; }

wait_ui() {
  for _ in $(seq 180); do
    if curl -sf -m 10 -o /dev/null "$UI_URL"; then
      local shown=$HOST; [[ "$HOST" == 0.0.0.0 ]] && shown=$(hostname -f)
      echo "ready:  http://$shown:$PORT/"; return 0
    fi
    sleep 1
  done
  echo "UI did not come up on :$PORT — see $(installed && echo 'journalctl -u rag-haystack-ui' || echo "$UI_LOG")" >&2
  return 1
}

install_units() {
  local user; user="$(id -un)"
  sudo tee "$UNIT_DIR/rag-haystack-embed.service" >/dev/null <<EOF
[Unit]
Description=Haystack RAG recipe: embedding server (bge-small-en-v1.5, :8081)
After=network-online.target
Wants=network-online.target

[Service]
User=$user
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/scripts/llama-servers.sh serve embeddings
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  sudo tee "$UNIT_DIR/rag-haystack-chat.service" >/dev/null <<EOF
[Unit]
Description=Haystack RAG recipe: chat server (Qwen2.5-3B-Instruct, :8080)
After=network-online.target
Wants=network-online.target

[Service]
User=$user
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/scripts/llama-servers.sh serve chat
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  sudo tee "$UNIT_DIR/rag-haystack-ui.service" >/dev/null <<EOF
[Unit]
Description=Haystack RAG recipe: web UI (:$PORT)
After=network-online.target db2fmcd.service rag-haystack-embed.service rag-haystack-chat.service
Wants=network-online.target rag-haystack-embed.service rag-haystack-chat.service

[Service]
User=$user
WorkingDirectory=$APP_DIR
Environment=PORT=$PORT HOST=$HOST
ExecStart=$APP_DIR/ui/run.sh
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  sudo tee "$UNIT_DIR/rag-haystack-health.service" >/dev/null <<EOF
[Unit]
Description=Health check for the Haystack RAG recipe and its Db2 pieces

[Service]
Type=oneshot
User=$user
Environment=PORT=$PORT
ExecStart=$APP_DIR/healthcheck.sh
EOF
  sudo tee "$UNIT_DIR/rag-haystack-health.timer" >/dev/null <<EOF
[Unit]
Description=Run the Haystack RAG health check hourly

[Timer]
OnBootSec=5min
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
EOF
  # Stop any copies started by hand, so the services can bind the ports.
  "$APP_DIR/scripts/llama-servers.sh" stop >/dev/null || true
  fuser -k "$PORT/tcp" >/dev/null 2>&1 || true
  sudo systemctl daemon-reload
  sudo systemctl enable --now "${SERVICES[@]}" rag-haystack-health.timer
  echo "installed: ${SERVICES[*]} + rag-haystack-health.timer"
  wait_ui
}

uninstall_units() {
  sudo systemctl disable --now "${SERVICES[@]}" rag-haystack-health.timer 2>/dev/null || true
  for u in "${SERVICES[@]}" rag-haystack-health; do sudo rm -f "$UNIT_DIR/$u.service"; done
  sudo rm -f "$UNIT_DIR/rag-haystack-health.timer"
  sudo systemctl daemon-reload
  echo "uninstalled"
}

start() {
  if installed; then
    sudo systemctl start "${SERVICES[@]}" rag-haystack-health.timer
  else
    "$APP_DIR/scripts/llama-servers.sh" start
    if ! curl -sf -m 10 -o /dev/null "$UI_URL"; then
      mkdir -p "$APP_DIR/logs"
      PORT="$PORT" HOST="$HOST" nohup "$APP_DIR/ui/run.sh" >"$UI_LOG" 2>&1 &
    fi
  fi
  wait_ui
}

stop() {
  if installed; then
    # The timer too, or the next health check would start everything again.
    sudo systemctl stop rag-haystack-health.timer "${SERVICES[@]}"
  else
    "$APP_DIR/scripts/llama-servers.sh" stop
    fuser -k "$PORT/tcp" >/dev/null 2>&1 && echo "  stopped UI :$PORT" || echo "  nothing on :$PORT"
  fi
}

status() {
  "$APP_DIR/scripts/llama-servers.sh" status
  if curl -sf -m 10 -o /dev/null "$UI_URL"; then echo "  ui  :$PORT  up"; else echo "  ui  :$PORT  down"; fi
  if installed; then
    echo "  systemd: $(for s in "${SERVICES[@]}"; do printf '%s=%s ' "$s" "$(systemctl is-active "$s")"; done)"
    echo "  next health check: $(systemctl show -p NextElapseUSecRealtime --value rag-haystack-health.timer)"
  else
    echo "  systemd units not installed (./run.sh install)"
  fi
  [[ -f "$APP_DIR/health.json" ]] && echo "  last health check: $(cat "$APP_DIR/health.json")"
  return 0
}

case "${1:-start}" in
  start)     start ;;
  stop)      stop ;;
  status)    status ;;
  install)   install_units ;;
  uninstall) uninstall_units ;;
  *) echo "usage: $0 {start|stop|status|install|uninstall}" >&2; exit 2 ;;
esac
