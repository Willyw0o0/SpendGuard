#!/usr/bin/env bash
# One-shot setup for Superset, run by the superset-init service.
#   1. Create the metadata database if it does not exist.
#   2. Migrate it, create the admin login, and load default roles.
#   3. Import the SpendGuard dashboard from dashboards/superset/export.
# Safe to run again: every step skips work that is already done.
set -euo pipefail

python - <<'PY'
import os
import psycopg2

conn = psycopg2.connect(
    host=os.environ.get("POSTGRES_HOST", "postgres"), dbname="postgres",
    user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
)
conn.autocommit = True
cur = conn.cursor()
cur.execute("SELECT 1 FROM pg_database WHERE datname = 'superset'")
if cur.fetchone() is None:
    cur.execute("CREATE DATABASE superset")
    print("created database superset")
PY

superset db upgrade
superset fab create-admin \
  --username "$SUPERSET_ADMIN_USERNAME" --password "$SUPERSET_ADMIN_PASSWORD" \
  --firstname Admin --lastname User --email admin@example.com || true
superset init

if [ ! -f /app/spendguard_export/metadata.yaml ]; then
  echo "no dashboard export yet, skipping import (run make superset-build)"
  exit 0
fi

# The export stores the warehouse connection without a password. Fill in the
# read only bi_reader login from the environment, zip, and import.
work=$(mktemp -d)
cp -r /app/spendguard_export "$work/spendguard_dashboard"
uri="postgresql+psycopg2://bi_reader:${BI_READER_PASSWORD}@postgres:5432/${WAREHOUSE_DB}"
sed -i "s|^sqlalchemy_uri: .*|sqlalchemy_uri: ${uri}|" "$work"/spendguard_dashboard/databases/*.yaml
(cd "$work" && python -m zipfile -c spendguard_dashboard.zip spendguard_dashboard)
superset import-dashboards --path "$work/spendguard_dashboard.zip" --username "$SUPERSET_ADMIN_USERNAME"
rm -rf "$work"
echo "superset ready"
