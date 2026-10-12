# Dashboards

| Folder | What | Phase |
| --- | --- | --- |
| `prometheus/` | Scrape config, recording rules, alert rules, and alert unit tests | 4 |
| `grafana/` | Data source and dashboards, loaded by Grafana at startup | 4 |

## Telemetry (Phase 4)

```bash
make demo              # data in the warehouse
make up-telemetry      # collector, Prometheus, Grafana
make check-telemetry   # all targets up, every dashboard query runs
```

- Grafana: http://localhost:3000 (view without login, admin login from `.env` to edit). Folder "SpendGuard":
  - **SpendGuard pipeline health:** lag against the 15 minute SLA, rows waiting, freshness, rows loaded, loader runs, failures, consumer throughput and dead letters, review queue, firing alerts.
  - **SpendGuard API latency:** request rate, p50, p95, p99, a latency heatmap, errors by status, slowest endpoints. Filter by endpoint at the top.
- Prometheus: http://localhost:9090. Alerts tab shows rule state.

Dashboards are files in `grafana/dashboards/*.json`. Changes made in the Grafana UI are not saved. To change a dashboard, edit it in the UI, use Share > Export > Save to file, and replace the JSON here.

### Alert rules (`prometheus/alerts.yml`)

| Alert | Fires when | Severity |
| --- | --- | --- |
| FreshnessSLABreach | Any table's lag is over 15 minutes for 5 minutes (NFR-1) | critical |
| PipelineFailureSpike | 3 or more pipeline failures within an hour | critical |
| PipelineFailed | Any loader run or Airflow task failed in the last 15 minutes | warning |
| LoaderNotRunning | No successful load for over an hour | warning |
| CollectorCannotReadDatabase | The collector cannot read a database for 2 minutes | critical |
| DeadLetterSpike | More than 10 events dead lettered in 15 minutes | warning |
| ConsumerStalled | API publishes but the consumer handled nothing for 10 minutes | critical |
| APIHighLatency | API p95 over 500 ms for 10 minutes (NFR-2) | warning |
| APIErrorRate | Over 5% of API requests return 5xx for 5 minutes | critical |
| TargetDown | Prometheus cannot scrape a service for 2 minutes | critical |

`make test-alerts` checks the config and runs the promtool tests in `prometheus/alerts_test.yml`. They feed made up series to the rules and assert which alerts fire and when.

### Try an alert

```bash
docker compose stop consumer
# About 2 minutes later TargetDown fires for job "consumer" (Prometheus Alerts tab).
docker compose start consumer
```

ConsumerStalled covers a different case: the consumer process is alive and
scraped, but stuck, while the API keeps publishing.
