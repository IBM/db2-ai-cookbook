#!/usr/bin/env bash
# Check every piece the recipe needs, restart what a restart can fix, record the result.
# Run hourly (and 5 min after boot) by rag-haystack-health.timer — see ./run.sh install.
# Writes health.json (latest result) and appends one line to health.log.
# Exit status is 0 only if every check passed.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-8000}"
. "$HOME/sqllib/db2profile"

checks=()   # "name|ok|detail"
record() { checks+=("$1|$2|$3"); }
installed() { [[ -f /etc/systemd/system/rag-haystack-ui.service ]]; }

# Restart one piece: through systemd once installed, otherwise through run.sh.
restart() {
  if installed; then sudo -n systemctl restart "$1"; else "$APP_DIR/run.sh" start >/dev/null 2>&1; fi
}
# $1=url — poll for up to 3 min (the chat model takes a while to load).
wait_up() { for _ in $(seq 90); do curl -sf -m 10 -o /dev/null "$1" && return 0; sleep 2; done; return 1; }

# 1. Db2 instance — start it if it is down.
if ! db2pd - 2>/dev/null | grep -q Active; then db2start >/dev/null 2>&1; fi
db2pd - 2>/dev/null | grep -q Active && record "Db2 instance" true "up" || record "Db2 instance" false "down"

# 2-3. The two llama.cpp servers.
for pair in "Embedding server|8081|rag-haystack-embed" "Chat server|8080|rag-haystack-chat"; do
  IFS='|' read -r name port unit <<<"$pair"
  url="http://127.0.0.1:$port/health"
  if curl -sf -m 10 -o /dev/null "$url"; then
    record "$name" true ":$port up"
  else
    restart "$unit"
    wait_up "$url" && record "$name" true ":$port restarted" || record "$name" false ":$port down after restart"
  fi
done

# 4. The web UI.
status_url="http://127.0.0.1:$PORT/api/status"
if curl -sf -m 30 -o /dev/null "$status_url"; then
  record "Web UI" true ":$PORT up"
else
  restart rag-haystack-ui
  wait_up "$status_url" && record "Web UI" true ":$PORT restarted" || record "Web UI" false ":$PORT down after restart"
fi

# 5. Db2 table, read through the app itself (same credentials and driver it uses).
#    An empty table is reported, not fixed: re-ingesting drops the table, so it stays manual.
index=$(curl -sf -m 30 "$status_url" | python3 -c '
import sys, json
i = json.load(sys.stdin)["index"]
if "error" in i: print("false|" + i["error"].replace("|", "/").replace("\"", "")[:150])
elif i.get("chunks", 0) > 0: print("true|%d chunks in %s" % (i["chunks"], i["table"]))
else: print("false|%s is empty: run ingest" % i["table"])
' 2>/dev/null)
if [[ -n "$index" ]]; then record "Db2 index" "${index%%|*}" "${index#*|}"
else record "Db2 index" false "could not read /api/status"; fi

# Write health.json, then log one line.
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
all=true; json=""
for c in "${checks[@]}"; do
  IFS='|' read -r name ok detail <<<"$c"
  [[ "$ok" == true ]] || all=false
  json+="{\"name\":\"$name\",\"ok\":$ok,\"detail\":\"$detail\"},"
done
echo "{\"checked_at\":\"$now\",\"ok\":$all,\"checks\":[${json%,}]}" >"$APP_DIR/health.json"
echo "$now ok=$all $(printf '%s; ' "${checks[@]}")" >>"$APP_DIR/health.log"
$all
