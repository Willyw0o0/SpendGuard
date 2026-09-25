# 009: dbt layers and incremental models

**Status:** Accepted, 2026-12-01

## Problem

Analysts, dashboards, the fraud model, and the LLM assistant all need clean, consistent tables. Rebuilding everything on each run is wasteful, but incremental logic is where most warehouse bugs hide.

## Options

1. **One SQL script per report.** Fast to start. Logic is copied between reports and drifts.
2. **Layered dbt project** with staging, intermediate, and marts, and tests at each layer.
3. **Full refresh only** for every model.

## Decision

Option 2, in `pipelines/dbt`.

- **staging** (views): one model per raw table. Rename, cast, standardize case. `signed_amount` makes refunds negative.
- **intermediate** (view): `int_transactions_enriched` joins transactions to labels, merchants, and users once.
- **marts** (tables): `dim_users`, `dim_cards`, `dim_merchants`, `dim_date`, `fct_transactions`, and four reporting marts: spend by category, spend by user, merchant risk, fraud review.
- **fct_transactions** is incremental with `delete+insert` on `transaction_id`. It picks up rows by `_loaded_at` (when the loader wrote them), so late arriving rows are never missed.
- **mart_spend_by_category** is incremental at day grain. It finds days with new facts and rebuilds those whole days. A late refund updates its own old day.
- Small marts (spend by user, merchant risk, fraud review) rebuild fully. They are cheap, and full builds avoid window function bugs (ranks, 30 day totals).
- Only cross database macros (`dbt.datediff`, `dbt.dateadd`, `dbt.date_trunc`) and one `adapter.dispatch` macro (`date_series`), so the same models run on Postgres and Snowflake. No package downloads.

## Tradeoffs

- **Gain:** Tested in practice: a rerun with one updated and 300 new transactions rebuilt 301 fact rows and only the 2 affected days.
- **Gain:** Lineage in `dbt docs`, and tests between layers (the transform DAG tests staging before building marts).
- **Cost:** `delete+insert` rewrites changed rows instead of updating in place. Fine at this scale.
- **Cost:** If a dbt model's logic changes, incremental tables need `dbt build --full-refresh` once.
- **Revisit when:** facts pass tens of millions of rows. Then partition `fct_transactions` by date and use `merge` with a date predicate.
