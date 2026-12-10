#!/usr/bin/env bash
# Check every piece the app needs, fix what a restart can fix, record the result.
# Run hourly by shoe-health.timer; writes health.json, which the app header shows.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="http://localhost:${BACKEND_PORT:-5000}"
FRONTEND="http://${FRONTEND_HOST:-localhost}:${FRONTEND_PORT:-5173}"
. "$HOME/sqllib/db2profile"

checks=()   # "name|ok|detail"
record() { checks+=("$1|$2|$3"); }
# The db2 CLP keeps its connection per shell, so query here, not inside $(...).
q() { db2 -x "$1" >"$APP_DIR/.q" 2>&1; Q=$(tr -d ' \n' <"$APP_DIR/.q"); }
num_ok() { [[ "$1" =~ ^[0-9]+$ && "$1" -gt 0 ]]; }

# 1. Db2 instance — start it if it is down.
if ! db2pd - | grep -q Active; then db2start >/dev/null; fi
db2pd - | grep -q Active && record "Db2 instance" true "up" || record "Db2 instance" false "down"

# 2-5. Database, tables, vector search — all over one connection.
if db2 connect to SAMPLE >/dev/null; then
  record "Database SAMPLE" true "connected"
  q "SELECT COUNT(*) FROM S1.SQ_SHOES WHERE EMBEDDING IS NOT NULL"
  num_ok "$Q" && record "S1.SQ_SHOES" true "$Q shoes with embeddings" || record "S1.SQ_SHOES" false "missing or no embeddings"
  q "SELECT COUNT(*) FROM S1.SHOE_COLOR_SIZES"
  num_ok "$Q" && record "S1.SHOE_COLOR_SIZES" true "$Q variants" || record "S1.SHOE_COLOR_SIZES" false "missing or empty"
  q "SELECT COUNT(*) FROM (SELECT VECTOR_DISTANCE((SELECT EMBEDDING FROM S1.SQ_SHOES WHERE SKU='ZEN-5999'),
       EMBEDDING, EUCLIDEAN) AS D FROM S1.SQ_SHOES WHERE SKU <> 'ZEN-5999' ORDER BY D FETCH FIRST 8 ROWS ONLY)"
  [[ "$Q" == 8 ]] && record "Vector search" true "8 similar shoes for ZEN-5999" || record "Vector search" false "VECTOR_DISTANCE query failed"
  db2 connect reset >/dev/null; rm -f "$APP_DIR/.q"
else
  record "Database SAMPLE" false "cannot connect"
fi

# 6. Backend — restart it if the recommendations API does not answer.
backend_ok() { curl -s -m 20 "$BACKEND/api/products/ZEN-5999/recommendations" | grep -q '"SKU"'; }
if ! backend_ok; then sudo -n systemctl restart shoe-backend; sleep 3; fi
backend_ok && record "Backend (Flask)" true "$BACKEND" || record "Backend (Flask)" false "no answer at $BACKEND"

# 7. Frontend — the page, and the API through its proxy. Set FRONTEND_HOST to test a
#    host name instead of localhost; Vite must allow it (ALLOWED_HOSTS).
frontend_ok() { curl -s -m 20 "$FRONTEND/" | grep -q 'id="root"' && curl -s -m 20 "$FRONTEND/api/products" | grep -q '"SKU"'; }
if ! frontend_ok; then sudo -n systemctl restart shoe-frontend; sleep 5; fi
frontend_ok && record "Frontend (Vite)" true "$FRONTEND" || record "Frontend (Vite)" false "no answer at $FRONTEND"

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
