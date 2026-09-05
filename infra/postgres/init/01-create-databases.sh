#!/bin/bash
# Runs once, the first time the Postgres container starts with an empty volume.
# The official postgres image already created $POSTGRES_DB (the app database).
# Here we add the second database that acts as the local warehouse.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
    CREATE DATABASE ${WAREHOUSE_DB};
SQL

echo "Created warehouse database: ${WAREHOUSE_DB}"
