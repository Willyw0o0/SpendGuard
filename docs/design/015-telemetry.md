# 015: Pipeline telemetry with a Go exporter, Prometheus, and Grafana

**Status:** Accepted, 2026-12-01

## Problem

Before Phase 4, the only way to know the warehouse was late or a load had failed was to query the databases by hand or wait for a report to look wrong. On call engineers need lag, freshness, failures, and API latency on a dashboard, and an alert when the freshness SLA (NFR-1, 15 minutes) or the latency target (NFR-2) is at risk.

## Options

1. **Push metrics from each job** (Pushgateway or StatsD). Each pipeline step sends numbers when it runs. A job that never starts sends nothing, so silence looks like health.
2. **Pull with an exporter.** A small service reads pipeline state from the databases on every Prometheus scrape. The loader already records every run in `raw._load_runs` and Airflow writes failures to `ops.pipeline_alerts`.
3. **A hosted tool** (Datadog, CloudWatch). Rich, but needs an account and money.

## Decision

Option 2, plus direct instrumentation of the long running services.

- `services/collector-go` exports lag, pending rows, freshness, rows loaded, loader runs, failures, and review queue size. It is stateless: each scrape runs read only queries, so a restart loses nothing and numbers match the database.
- **Lag** is the age of the oldest app change not yet in the warehouse. It is 0 when nothing is pending, so a quiet night does not page anyone. **Freshness** is the time since the last successful load.
- The Flask API exports a latency histogram labeled by route pattern (never raw ids, to keep series count small). Gunicorn workers share values through prometheus_client multiprocess mode. The consumer serves its own `/metrics`.
- Prometheus (scrape every 15 s, 7 day retention) holds recording and alert rules. promtool unit tests cover every important alert.
- Grafana loads the data source and two dashboards from files in `dashboards/grafana`, so they live in git and review like code.

Go fits the exporter: one static 23 MB image, low memory, and the official Prometheus client library.

## Tradeoffs

- **Gain:** A stopped pipeline shows up as growing lag or freshness, not as missing data.
- **Gain:** Alert rules have unit tests, so threshold changes are reviewed and tested.
- **Cost:** The collector adds a few queries per scrape to both databases. They use indexed `updated_at` columns and run every 15 s, which is cheap here. On a big system, point it at a replica.
- **Cost:** No Alertmanager yet. Alerts show in Prometheus and Grafana, and Airflow failures still post to the webhook. Routing to Slack or PagerDuty is the next step.
- **Cost:** `/metrics` on the API has no auth. Fine inside the Compose network. In production, serve it on an internal port only.
- **Revisit when:** there are several environments. Then add Alertmanager, remote storage, and per environment labels.
