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

## Tests, PII, and access (Phase 3)

- Generic tests on sources, staging, and marts: `not_null`, `unique`, `relationships`, `accepted_values`, plus custom `positive_value`, `value_between`, and `is_hex_of_length` in `macros/tests`.
- Business rule tests in `tests/` (refunds link to a purchase, refund not above its purchase, no PII in marts, and more).
- Freshness on `raw` sources: `dbt source freshness --profiles-dir .`
- `models/reports` holds the dbt rewrites of `pipelines/legacy_sql`. `make reconcile` compares them.
- `models/pii/pii_users` keeps unmasked names and emails. The `grant_access` macro runs after every build and limits the `pii` schema to the `wh_pii_reader` role. Analysts get `wh_analyst` (marts and reports only).
- On Snowflake, the same macro also creates an email masking policy. Run the build with a role that can create roles and policies.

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
