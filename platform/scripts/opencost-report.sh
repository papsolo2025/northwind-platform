#!/usr/bin/env bash
# Lab 10: the cluster's cost by namespace (or team), from OpenCost.
#
#   bash platform/scripts/opencost-report.sh                  # by namespace, last 24 hours
#   bash platform/scripts/opencost-report.sh 24h label:team   # by the pods' team label
#   bash platform/scripts/opencost-report.sh 1h               # the last hour only
#
# Opens a port-forward to OpenCost for the length of the report, then closes it. OpenCost has
# no data until Prometheus has a few minutes of metrics, so the first report can be empty.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
WINDOW=${1:-24h}
AGGREGATE=${2:-namespace}

kubectl -n opencost port-forward svc/opencost 9003:9003 >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null' EXIT
for _ in $(seq 1 20); do
  curl -s -o /dev/null localhost:9003/healthz && break
  sleep 0.5
done
python3 finops/opencost/report.py --window "$WINDOW" --aggregate "$AGGREGATE"
