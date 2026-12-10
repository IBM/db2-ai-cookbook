#!/usr/bin/env bash
# Check every piece the app needs, fix what a restart can fix, record the result.
# Run hourly by gosales-health.timer; writes health.json, which the app shows.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-$(sed -n 's/^PORT=//p' "$APP_DIR/.env" 2>/dev/null || true)}"   # same PORT app.py reads
URL="http://localhost:${PORT:-5050}"
. "$HOME/sqllib/db2profile"

checks=()   # "name|ok|detail"
record() { checks+=("$1|$2|$3"); }
# The db2 CLP keeps its connection per shell, so query here, not inside $(...).
q() { db2 -x "$1" >"$APP_DIR/.q" 2>&1; Q=$(tr -d ' \n' <"$APP_DIR/.q"); }

# 1. Db2 instance — start it if it is down.
if ! db2pd - | grep -q Active; then db2start >/dev/null; fi
db2pd - | grep -q Active && record "Db2 instance" true "up" || record "Db2 instance" false "down"

# 2-5. Database, IDAX, tables, model — all over one connection.
if db2 connect to DB2AI >/dev/null; then
  record "Database DB2AI" true "connected"
  q "SELECT COUNT(*) FROM SYSCAT.ROUTINES WHERE ROUTINEMODULENAME='IDAX'"; n=$Q
  [[ "$n" =~ ^[0-9]+$ && "$n" -gt 0 ]] && record "IDAX procedures" true "$n installed" || record "IDAX procedures" false "none found"
  bad=""
  for t in GOSALES GOSALES_TRAIN GOSALES_TEST GOSALES_TEST_PREDICTIONS; do
    q "SELECT COUNT(*) FROM $t"; c=$Q
    [[ "$c" =~ ^[0-9]+$ && "$c" -gt 0 ]] || bad+="$t "
  done
  [[ -z "$bad" ]] && record "GOSALES tables" true "4 tables with rows" || record "GOSALES tables" false "missing or empty: $bad"
  q "SELECT COUNT(*) FROM SYSCAT.TABLES WHERE TABNAME='GOSALES_LINREG_MODEL'"; m=$Q
  [[ "$m" =~ ^[0-9]+$ && "$m" -gt 0 ]] && record "Model GOSALES_LINREG" true "trained" || record "Model GOSALES_LINREG" false "not found"
  db2 connect reset >/dev/null; rm -f "$APP_DIR/.q"
else
  record "Database DB2AI" false "cannot connect"
fi

# 6. The app — restart it if it does not answer.
app_ok() { curl -s -m 20 "$URL/api/metrics" | grep -q '"ok":true'; }
if ! app_ok; then sudo -n systemctl restart gosales-app; sleep 3; fi
app_ok && record "Web app" true "$URL" || record "Web app" false "no answer at $URL"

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
