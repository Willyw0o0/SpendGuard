# 010: Orchestration with Airflow datasets

**Status:** Accepted, 2026-12-01

## Problem

Ingest, transform, and publish must run in order, retry on transient errors, alert on real failures, and never publish data that failed tests.

## Options

1. **Cron jobs** calling scripts. No dependencies, retries, or history.
2. **One big Airflow DAG** with every step.
3. **Three Airflow DAGs linked by datasets.** Ingest on a schedule. Transform runs when raw data changes. Publish runs when marts change.

## Decision

Option 3, in `pipelines/airflow/dags`.

- `spendguard_ingest` every 15 minutes. Five load tasks run in parallel (the warehouse has no foreign keys between raw tables). `max_active_runs=1` stops two runs loading the same table.
- `spendguard_transform` on the `raw` dataset: source freshness, run staging, test staging, run marts, then test marts and generate docs in parallel.
- `spendguard_publish` on the `marts` dataset: export each mart to CSV in parallel. An empty mart fails the task (quality gate).
- Every task retries 3 times with exponential backoff (30s, 60s, 120s). After the last retry, `on_failure` logs the alert, writes it to `ops.pipeline_alerts`, and posts to `ALERT_WEBHOOK_URL` if set.
- dbt runs in its own virtualenv inside the Airflow image, because dbt and Airflow pin conflicting dependencies.
- `make pipeline` runs the same steps once without the scheduler, for demos and CI.

## Tradeoffs

- **Gain:** Each DAG is small and can be rerun alone. Transform never runs on a failed ingest.
- **Gain:** Alerts land in a table that Grafana reads in Phase 4.
- **Cost:** Airflow needs about 1.5 GB of memory, so it sits behind the `pipelines` Compose profile.
- **Cost:** Calling dbt through BashOperator shows one task per layer, not one per model. Cosmos (dbt models as Airflow tasks) would give finer retries but adds a dependency.
- **Revisit when:** the team needs per model retries or lineage inside Airflow.
