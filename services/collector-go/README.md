# collector-go

A Prometheus exporter, written in Go, for SpendGuard pipeline health. On every
scrape it runs read only queries against the app database and the warehouse.

```bash
make up-telemetry                      # starts it with Prometheus and Grafana
curl -s localhost:9105/metrics | grep spendguard_
make test-go                           # unit tests in a Go container
```

## Metrics

| Metric | Type | Labels | Meaning |
| --- | --- | --- | --- |
| `spendguard_pipeline_lag_seconds` | gauge | table | Age of the oldest app change not yet in the warehouse. 0 when nothing is pending. Alert above 900 (NFR-1). |
| `spendguard_pipeline_pending_rows` | gauge | table | App rows changed after the warehouse watermark |
| `spendguard_data_freshness_seconds` | gauge | table | Seconds since the last successful load |
| `spendguard_loader_rows_loaded_total` | counter | table | Rows written by successful loads |
| `spendguard_loader_runs_total` | counter | table, status | Loader runs by outcome |
| `spendguard_pipeline_failures_total` | counter | component, name | Failed loader runs (`loader`) and failed Airflow tasks (`airflow`) |
| `spendguard_review_queue_pending` | gauge | | Transactions waiting for review |
| `spendguard_review_queue_oldest_seconds` | gauge | | Age of the oldest pending review |
| `spendguard_collector_up` | gauge | database | 1 when the database could be read on this scrape |
| `spendguard_collector_scrape_duration_seconds` | gauge | | Time spent on the queries |

Go runtime and process metrics (`go_*`, `process_*`) come too.

## Where the numbers come from

| Source | Written by |
| --- | --- |
| `raw._load_watermarks`, `raw._load_runs` (warehouse) | `pipelines/loader` |
| `ops.pipeline_alerts` (warehouse) | Airflow `on_failure_callback` |
| `updated_at`, `review_status`, `queued_at` (app tables) | API and consumer |

## Files

| File | Purpose |
| --- | --- |
| `main.go` | Config from env, JSON logging with `log/slog`, HTTP server, `healthcheck` mode |
| `store.go` | `Store` interface and the Postgres queries (pgx) |
| `collector.go` | Turns store results into Prometheus metrics on each scrape |
| `collector_test.go` | Unit tests with a fake store and `prometheus/testutil` |
| `store_test.go` | Runs the real queries when `COLLECTOR_TEST_DB=1` |
| `Dockerfile` | Two stage build, static binary on distroless (about 23 MB) |

## Configuration

`POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `APP_DB`,
`WAREHOUSE_DB`, `COLLECTOR_PORT` (9105), `COLLECTOR_SCRAPE_TIMEOUT_SECONDS` (5), `LOG_LEVEL`.

Design notes: [docs/design/015-telemetry.md](../../docs/design/015-telemetry.md).
