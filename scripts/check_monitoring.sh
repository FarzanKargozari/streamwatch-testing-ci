#!/usr/bin/env bash
# Start the monitoring stack and check it from end to end:
# alert rules, Prometheus collecting, Grafana reading from Prometheus.
set -euo pipefail
cd "$(dirname "$0")/.."

PROMTOOL=(docker compose --profile monitoring run --rm --no-deps
  -v "$PWD/monitoring:/rules:ro" --entrypoint promtool prometheus)

echo "== Alert rules"
"${PROMTOOL[@]}" test rules /rules/alerts_test.yml
"${PROMTOOL[@]}" check config /etc/prometheus/prometheus.yml

echo "== Start"
docker compose --profile monitoring up -d --build

echo "== Grafana sees all 24 cameras"
query='count(streamwatch_packet_loss_percent)'
for _ in $(seq 1 60); do
  cameras=$(curl -fsSG "http://localhost:3001/api/datasources/proxy/uid/prometheus/api/v1/query" \
    --data-urlencode "query=$query" 2>/dev/null | jq -r '.data.result[0].value[1] // empty' || true)
  if [ "$cameras" = "24" ]; then
    curl -fsS http://localhost:3001/api/dashboards/uid/streamwatch | jq -er '.dashboard.title'
    echo "OK"
    exit 0
  fi
  sleep 2
done

echo "Grafana got '${cameras:-nothing}' instead of 24"
docker compose --profile monitoring logs --tail 50
exit 1
