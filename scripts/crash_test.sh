#!/usr/bin/env bash
# Crash test: hard-kill the API in the middle of a load test, restart it,
# and check that no accepted reading was lost.
#
# Usage: bash scripts/crash_test.sh sqlite|postgres
#
# Needs Docker (with compose) and Locust (pip install -r requirements-dev.txt).
# Exits with code 1 if any accepted reading is missing after the restart.

set -euo pipefail

mode="${1:-sqlite}"
case "$mode" in
  sqlite)   service="api-sqlite";   port=8000 ;;
  postgres) service="api-postgres"; port=8001 ;;
  *) echo "Usage: $0 sqlite|postgres" >&2; exit 2 ;;
esac

# Settings (can be changed with environment variables)
USERS="${USERS:-20}"
RUN_TIME="${RUN_TIME:-40s}"
KILL_AFTER="${KILL_AFTER:-15}"
MAX_RESTART_SECONDS="${MAX_RESTART_SECONDS:-10}"

cd "$(dirname "$0")/.."
LOCUST="${LOCUST:-$(command -v locust || echo .venv/bin/locust)}"
compose=(docker compose --profile "$mode")
base="http://localhost:$port"
key="x-api-key: training-key"
out="$(mktemp -d)"

now() { python3 -c 'import time; print(f"{time.time():.3f}")'; }

wait_until_up() {
  for _ in $(seq 1 600); do
    curl -fsS "$base/docs" > /dev/null 2>&1 && return 0
    sleep 0.05
  done
  echo "API did not come back" >&2
  "${compose[@]}" logs "$service" >&2
  exit 1
}

stored() { curl -fsS -H "$key" "$base/api/stats" | python3 -c 'import json,sys; print(json.load(sys.stdin)["readings"])'; }

echo "== Crash test: $mode =="
"${compose[@]}" up -d --build --wait > /dev/null 2>&1
wait_until_up
before=$(stored)

# 1. Start the load test in the background
# Only camera users (writers) are needed: we count accepted readings.
"$LOCUST" -f locustfile.py CameraUser --headless -H "$base" -u "$USERS" -r 5 \
  -t "$RUN_TIME" --csv "$out/run" > "$out/locust.log" 2>&1 &
locust_pid=$!

# 2. Hard-kill the API in the middle of the load (like a power cut)
sleep "$KILL_AFTER"
"${compose[@]}" kill "$service" > /dev/null 2>&1
echo "killed $service while under load"

# 3. Start it again and time how long until it answers
start=$(now)
"${compose[@]}" start "$service" > /dev/null 2>&1
wait_until_up
restart=$(python3 -c "print(f'{$(now) - $start:.2f}')")

# Locust exits with code 1 when some requests failed (expected during the
# crash), so do not stop the script on that
wait "$locust_pid" || true

# 4. Compare what Locust saw accepted with what the database holds
accepted=$(awk -F, '$1 == "POST" {print $3 - $4}' "$out/run_stats.csv")
after=$(stored)
saved=$((after - before))
lost=$(( accepted > saved ? accepted - saved : 0 ))

echo "accepted: $accepted  stored: $saved  lost: $lost  restart: ${restart}s"
# A request that was cut off by the kill can still have been stored, so
# "stored" can be a little higher than "accepted". Only missing data counts.

"${compose[@]}" down > /dev/null 2>&1
rm -rf "$out"

if (( lost > 0 )); then
  echo "FAIL: $lost accepted readings were lost" >&2
  exit 1
fi
if python3 -c "import sys; sys.exit(0 if $restart <= $MAX_RESTART_SECONDS else 1)"; then
  echo "PASS: no data lost, restart ${restart}s (limit ${MAX_RESTART_SECONDS}s)"
else
  echo "FAIL: restart took ${restart}s (limit ${MAX_RESTART_SECONDS}s)" >&2
  exit 1
fi
