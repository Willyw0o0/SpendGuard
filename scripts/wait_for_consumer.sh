#!/usr/bin/env bash
# Wait until the stream consumer has written the live transactions.
#
# Usage: scripts/wait_for_consumer.sh <expected count> <live start date>
# Counts app database transactions at or after the live start date, every 2
# seconds, for up to 5 minutes. Needs POSTGRES_USER and APP_DB (from .env).
set -euo pipefail

expected="$1"
since="$2"
for attempt in $(seq 1 150); do
  written=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$APP_DB" -Atc \
    "SELECT count(*) FROM transactions WHERE occurred_at >= '${since}'")
  if [ "$written" -ge "$expected" ]; then
    echo "consumer caught up: ${written} live transactions"
    exit 0
  fi
  if [ "$attempt" = 1 ] || [ $((attempt % 10)) = 0 ]; then
    echo "waiting for the consumer: ${written} of ${expected} written"
  fi
  sleep 2
done
echo "consumer still behind after 5 minutes (${written} of ${expected} written)" >&2
exit 1
