# Legacy SQL

Ten report queries from the "old reporting server". They run straight against
the app database tables (`spendguard_app`), the way reports were built before
the warehouse existed.

Each one has a dbt rewrite in `pipelines/dbt/models/reports/rpt_<same name>.sql`
that reads from the tested warehouse marts. `pipelines/reconcile` runs both
and compares them.

Four of these queries contain bugs that real legacy reports often have. They
are kept on purpose so the reconciliation has something to find:

| Query | Legacy bug |
| --- | --- |
| q01_daily_volume | Groups by US Eastern date. The warehouse uses UTC. |
| q02_spend_by_category | Adds refunds to spend instead of subtracting them. |
| q03_top_merchants | Groups by merchant name, so chains with many stores merge into one row. |
| q05_fraud_rate_by_category | Integer division: fraud count / transaction count is always 0. |

The rewrites fix these. The reconcile report explains each difference.
