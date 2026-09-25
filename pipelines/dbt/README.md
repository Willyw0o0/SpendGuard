# SpendGuard dbt project

```
raw (loader) -> staging (views) -> intermediate (view) -> marts (tables)
```

| Layer | Models |
| --- | --- |
| staging | stg_users, stg_cards, stg_merchants, stg_transactions, stg_fraud_labels |
| intermediate | int_transactions_enriched |
| marts/core | dim_users, dim_cards, dim_merchants, dim_date, fct_transactions (incremental) |
| marts/reporting | mart_spend_by_category (incremental), mart_spend_by_user, mart_merchant_risk, mart_fraud_review |

Design notes: [docs/design/009-dbt-modeling.md](../../docs/design/009-dbt-modeling.md).

## Run it

Easiest, using the Airflow image (no local dbt install):

```bash
make pipeline          # loader + dbt build
make check-warehouse   # no duplicates, marts match raw
```

With a local install:

```bash
python -m venv .dbt-venv && .dbt-venv/bin/pip install -r pipelines/dbt/requirements.txt
set -a; . ./.env; set +a
cd pipelines/dbt
../../.dbt-venv/bin/dbt build --profiles-dir .
../../.dbt-venv/bin/dbt docs generate --profiles-dir . && ../../.dbt-venv/bin/dbt docs serve --profiles-dir . --port 8082
```

`dbt docs serve` shows the lineage graph at http://localhost:8082.

## Switch to Snowflake

The profile in `profiles.yml` picks its target from `WAREHOUSE_TARGET`. Nothing in the models changes.

Steps you run yourself (a Snowflake trial account works):

1. In Snowflake, create the objects (as ACCOUNTADMIN or a role that can):
   ```sql
   CREATE WAREHOUSE IF NOT EXISTS COMPUTE_WH WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60;
   CREATE DATABASE IF NOT EXISTS SPENDGUARD;
   CREATE ROLE IF NOT EXISTS TRANSFORMER;
   GRANT USAGE ON WAREHOUSE COMPUTE_WH TO ROLE TRANSFORMER;
   GRANT ALL ON DATABASE SPENDGUARD TO ROLE TRANSFORMER;
   CREATE USER IF NOT EXISTS SPENDGUARD_DBT PASSWORD = '<choose one>' DEFAULT_ROLE = TRANSFORMER;
   GRANT ROLE TRANSFORMER TO USER SPENDGUARD_DBT;
   ```
2. In `.env` (never commit it), set:
   ```
   WAREHOUSE_TARGET=snowflake
   SNOWFLAKE_ACCOUNT=<account identifier, for example abc12345.us-east-1>
   SNOWFLAKE_USER=SPENDGUARD_DBT
   SNOWFLAKE_PASSWORD=<the password>
   ```
3. Install the adapters: `pip install dbt-snowflake==1.8.4 snowflake-connector-python==3.12.3`.
4. Load raw data: `python -m spendguard_loader` (the loader's SnowflakeTarget uses MERGE).
5. Build: `cd pipelines/dbt && dbt build --profiles-dir .`
6. Switch back with `WAREHOUSE_TARGET=local`.

Known dialect gaps, handled in code: `dim_date` uses `adapter.dispatch` (generate_series vs GENERATOR), and day of week uses `isodow` vs `dayofweekiso`. The Snowflake path is written but not yet run against a live account.
