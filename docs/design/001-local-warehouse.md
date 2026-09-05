# 001: Local warehouse on Postgres

**Status:** Accepted, 2026-12-01

## Problem

Snowflake is the production warehouse, but the project must run locally with no paid accounts. We need a local warehouse that dbt, Airflow, Superset, the ML code, and the LLM assistant all use at the same time.

## Options

1. **DuckDB.** Fast columnar engine in a single file. dbt-duckdb is mature. No server to run.
2. **Postgres, separate database.** A second database on the Postgres server the app already uses. dbt-postgres is mature.
3. **Snowflake trial.** Real target, but needs an account and expires after 30 days.

## Decision

Option 2. The local warehouse is a database named `spendguard_wh` on the same Postgres server as the app database `spendguard_app`. dbt targets it by default. Setting `WAREHOUSE_TARGET=snowflake` switches dbt to Snowflake.

## Tradeoffs

- **Gain:** Many readers and writers at once. DuckDB allows only one writer process per file, which breaks when Airflow loads while Superset and the assistant read.
- **Gain:** Real database roles. The assistant gets a read only role with a statement timeout, enforced by the database. DuckDB has no user roles.
- **Gain:** Superset, Grafana, and Tableau all have native Postgres connectors.
- **Cost:** Postgres is a row store. Aggregations on large tables are slower than DuckDB or Snowflake. At our data size (under 10 million rows) this does not matter.
- **Cost:** SQL dialect differs from Snowflake. dbt cross database macros hide most gaps. Known gaps go in the dbt README.
- **Cost:** App and warehouse share one server, so a heavy query affects the API. In production these are separate systems.
- **Revisit when:** data passes about 50 million rows, or the project needs columnar performance.
