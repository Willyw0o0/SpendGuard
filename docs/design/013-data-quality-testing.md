# 013: Data quality testing strategy

**Status:** Accepted, 2026-12-01

## Problem

Bad data reaches dashboards quietly. A duplicate load doubles spend. An orphan refund makes net spend wrong. A stale table looks fine but is a day old. We need checks that run every time the data changes and stop bad data before people see it.

## Options

1. **Manual spot checks** in SQL. Cheap to start, never run consistently.
2. **A separate tool** such as Great Expectations or Soda. Rich features, but a second config language and another service.
3. **dbt tests** next to the models, plus a few Python checks for things dbt cannot see.

## Decision

Option 3, in layers:

| Layer | What | Examples |
| --- | --- | --- |
| Source | Freshness and keys on `raw` | Warn at 30 minutes, error at 2 hours. Unique ids. |
| Staging | Generic tests on every column that has rules | `not_null`, `unique`, `relationships`, `accepted_values` (lists live in `dbt_project.yml` vars), custom `positive_value`, `value_between`, `is_hex_of_length` |
| Marts | Grain and ranges | Unique keys, rates between 0 and 1, `unique_combination` |
| Business rules | Singular SQL tests in `pipelines/dbt/tests` | Refund links to a purchase, refund not above its purchase, same card, card owned by the user, review timeline ordered, no PII in marts |
| Pipeline | Python | `make check-warehouse` (no duplicates, marts match fact), `make reconcile` (legacy parity) |

`dbt build` runs tests right after each model, so a failing test skips everything downstream. The Airflow transform DAG then fails and writes an alert.

## Tradeoffs

- **Gain:** Tests live in the same repo and pull request as the SQL they protect. 125 tests run in about 4 seconds on the demo data.
- **Gain:** One failing test blocks bad data from reaching marts and dashboards.
- **Cost:** dbt tests check rules we thought of. They do not find new kinds of problems (no anomaly detection on volumes).
- **Cost:** All tests are hard failures. A minor problem stops the whole build. Severity `warn` is available for tests that should not block.
- **Revisit when:** volumes grow and we need anomaly checks on row counts and amounts. Then add volume tests or a tool built for it.
