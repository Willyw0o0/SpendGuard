# Reconcile

Proves the dbt rewrites in `pipelines/dbt/models/reports` give the same answers
as the legacy queries in `pipelines/legacy_sql`, or explains why not.

```bash
make demo        # load data and build the warehouse
make reconcile   # writes docs/reports/reconciliation_report.md and .json
```

## How it works

1. `checks.yaml` lists each legacy query, its dbt model, the key columns, the
   measures to compare per key, and the totals to compare overall.
2. `runner.py` runs the legacy SQL on the app database and reads the model from
   the warehouse, both in read only sessions. It stops with exit code 2 if the
   warehouse has a different number of transactions than the app, because lag
   would look like a bug.
3. `compare.py` checks row counts, totals, keys found on one side only,
   duplicate keys, and every measure per key (tolerance 0.01).
4. Each check ends as:
   - `match`: no differences.
   - `explained`: differences, and `known_difference` says why. A total that
     changes is still unexpected unless it is listed in `totals_may_differ`.
   - `unexpected`: anything else. The run exits with code 1 and CI fails.
5. `report.py` writes Markdown for people and JSON for tools.

## Files

| File | Purpose |
| --- | --- |
| `checks.yaml` | What to compare and the documented differences |
| `spendguard_reconcile/compare.py` | Comparison logic, no database code |
| `spendguard_reconcile/runner.py` | Loads config, runs both queries |
| `spendguard_reconcile/report.py` | Markdown and JSON output |
| `spendguard_reconcile/__main__.py` | Command line entry point and exit codes |
| `tests/test_compare.py` | Unit tests |
| `tests/test_reconcile_db.py` | Runs the real check against the demo warehouse |

Design notes: [docs/design/014-legacy-reconciliation.md](../../docs/design/014-legacy-reconciliation.md).
