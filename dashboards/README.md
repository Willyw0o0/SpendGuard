# Dashboards

| Folder | What | Phase |
| --- | --- | --- |
| `prometheus/` | Scrape config, recording rules, alert rules, and alert unit tests | 4 |
| `grafana/` | Data source and dashboards, loaded by Grafana at startup | 4 |
| `superset/` | Superset image, init script, dashboard builder, and the exported dashboard | 5 |
| `excel/` | Weekly summary workbook builder (openpyxl) | 5 |
| `tableau/` | Executive dashboard SQL, CSV extract script, and sample extract | 5 |
| `tableau_or_powerbi.md` | Steps to build the executive dashboard yourself | 5 |

## Business dashboards and reports (Phase 5)

```bash
make demo              # data in the warehouse, review queue simulated
make up-bi             # Superset at http://localhost:8088, dashboard imported
make check-bi          # dashboard has 11 charts, datasets have rows, bi_reader has no PII access
make excel-report      # docs/reports/weekly_summary.xlsx
make tableau-extract   # dashboards/tableau/extract/*.csv
```

Everything reads the warehouse marts as the read only `bi_reader` login. Metric logic lives in dbt, not in the BI tools. See [design doc 017](../docs/design/017-bi-and-reporting.md).

### Superset: SpendGuard operations

Log in with `SUPERSET_ADMIN_USERNAME` and `SUPERSET_ADMIN_PASSWORD` from `.env`. Dashboards > SpendGuard operations.

| Row | Charts |
| --- | --- |
| 1 | Transactions, net spend, fraud rate, open reviews |
| 2 | Daily transactions and fraud transactions; fraud rate by category |
| 3 | Review queue added, resolved, backlog; open reviews by age; hours to decision (median, p90) |
| 4 | Review rule precision and recall; top merchants by volume |

To change it, edit `CHARTS` or `LAYOUT` in `superset/build_dashboard.py`, then `make superset-build`. That rebuilds the dashboard and rewrites `superset/export/`. Commit the export. Edits made in the Superset UI are lost on the next build.

### Weekly Excel report

`excel/weekly_report.py` covers the 7 days ending at the newest transaction (`--week-end YYYY-MM-DD` to pick another week). Sheets:

| Sheet | Contents |
| --- | --- |
| Summary | 18 headline numbers, each an Excel formula over the other sheets |
| Daily | One row per day: volume, spend, refunds, fraud, review counts. Fraud rate and totals are formulas. Line chart. |
| Categories | Spend and fraud by category, share of spend formula, bar chart |
| Top merchants | Top 10 merchants by transactions this week |
| Review queue | Backlog trend (line chart), time to decision by queue day, open queue by age |

### Program health SQL

Three dbt models in `pipelines/dbt/models/marts/program_health/` track the review program. "Now" is the newest transaction time, so results do not drift with the wall clock.

| Model | Question |
| --- | --- |
| `ph_review_queue_age` | How old are the items still waiting? (0-4h, 4-24h, 1-3d, 3d+) |
| `ph_review_resolution_daily` | For items queued each day, how many hours to a decision? (avg, median, p90, max, share within 24h) |
| `ph_review_backlog_daily` | Per day: items added, items resolved, backlog at end of day |

The review history comes from a simulation of today's process ([design doc 018](../docs/design/018-review-queue-simulation.md)).

### Tableau Public or Power BI

Follow [tableau_or_powerbi.md](tableau_or_powerbi.md).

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
