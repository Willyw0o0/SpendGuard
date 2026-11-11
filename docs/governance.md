# Data governance

How SpendGuard classifies, protects, checks, and keeps its data. All data is synthetic, but the controls are built as if it were real cardholder data.

## Data classification

| Class | Examples | Where it may live |
| --- | --- | --- |
| Restricted | Full card number | App database only. Never loaded to the warehouse. |
| Confidential PII | Full name, email | App database, warehouse `raw` and `staging` (pipeline only), and `pii` schema |
| Masked or hashed PII | `email_masked`, `full_name_masked`, `card_number_hash`, `card_last4` | Marts, reports, dashboards, exports |
| Internal | Amounts, merchants, review status, fraud labels | Marts, reports, dashboards |

The data dictionary ([data_dictionary.md](data_dictionary.md)) labels every sensitive column. The label comes from `meta: {pii: ...}` in the dbt yml files.

## How PII is protected

1. **Card numbers are hashed at load.** The loader stores `sha256(card_number || PII_HASH_SALT)` and the last 4 digits. The full number never reaches the warehouse. The salt comes from an environment variable and the loader refuses to run without one, so nobody can rebuild the hash from a list of card numbers without the secret.
2. **Names and emails are masked in the marts.** `dim_users` has `J***` and `j****@example.com`. The unmasked values live only in `pii.pii_users`.
3. **Access is granted per schema.** dbt runs the `grant_access` macro after every build:

| Role | marts | reports | pii | raw, staging, intermediate |
| --- | --- | --- | --- | --- |
| `wh_analyst` | read | read | no | no |
| `wh_pii_reader` (fraud investigators) | read | read | read | no |
| `bi_reader` login (Superset, Excel report, Tableau extract) | read | read | no | no |
| `assistant_reader` login (LLM assistant) | read | no | no | no |
| pipeline user (`spendguard`) | owner | owner | owner | owner |

`bi_reader` is a login that holds `wh_analyst`. It is read only (`default_transaction_read_only`) and every query stops after 60 seconds (`statement_timeout`), so a bad dashboard query cannot block the warehouse. dbt creates it when `BI_READER_PASSWORD` is set. `make check-bi` proves it cannot read `pii`.

`assistant_reader` is the login the LLM assistant runs its SQL as. It reads `marts` only, is read only, stops queries after 5 seconds, and caps temp files at 100 MB. dbt creates it when `ASSISTANT_DB_PASSWORD` is set. `assistant/tests/test_db.py` proves it cannot write or read other schemas. See docs/design/024.

On Snowflake the same macro also attaches a masking policy to `pii.pii_users.email`.

4. **The app API masks too.** Analysts get masked emails from the REST and GraphQL APIs. Only admins see the full email.

Two dbt tests guard these rules on every build: `assert_no_card_numbers_in_warehouse` (no 16 digit number in any card column) and `assert_marts_have_no_raw_pii` (no mart value equals a raw email or name).

## Ownership

| Data | Owner | Steward duty |
| --- | --- | --- |
| App tables, API | Platform engineering | Schema changes through numbered migrations |
| `raw` load, `staging`, `intermediate`, dimensions, fact | Data platform | Loader and dbt tests stay green |
| `mart_spend_by_category`, reports | Finance analytics | Report definitions and reconciliation |
| `mart_spend_by_user` | Marketing analytics | Use only masked fields |
| `mart_merchant_risk`, `mart_fraud_review`, `pii` | Fraud operations | Grant `wh_pii_reader` to named investigators only |

## Quality checks and service levels

| Check | Where | Fails when |
| --- | --- | --- |
| Freshness | `dbt source freshness` on `raw` | Warn after 30 minutes, error after 2 hours without a load |
| Keys | `unique`, `not_null`, `relationships` tests | Duplicate or orphan keys |
| Allowed values | `accepted_values` tests | Unknown category, country, status, device, or pattern |
| Business rules | Singular tests in `pipelines/dbt/tests` | Non positive amounts, refunds without a purchase, refunds above the purchase or on another card, card not owned by the user, review times out of order, labels without a transaction |
| Load integrity | `make check-warehouse` | Duplicates in raw, marts not matching the fact table |
| Legacy parity | `make reconcile` | A legacy report differs from its rewrite with no documented reason |

A failing test stops the Airflow transform DAG, so dashboards keep the last good data and an alert lands in `ops.pipeline_alerts`.

## Retention

| Data | Kept | Why |
| --- | --- | --- |
| Transactions, labels | 7 years | Typical card network and tax record rules |
| `pii` schema | While the account is open plus 2 years | Fraud investigation window |
| Dead letter topic | 7 days (Redpanda default) | Long enough to replay bad events after a fix |
| Load logs (`raw._load_runs`), alerts | 1 year | Audits and incident reviews |

Retention is documented, not automated, in this project. A production version would run a scheduled purge job and log every deletion.

## Lineage

`app database -> loader (hash, mask) -> raw -> staging -> intermediate -> marts -> reports, dashboards, ML, assistant`. dbt keeps the model level lineage: run `dbt docs generate && dbt docs serve` in `pipelines/dbt` to browse the graph.

## Change rules

- A new column in a mart needs a description, or `make data-dictionary` fails in CI.
- A new PII column needs a `meta: {pii: ...}` label and a masked or hashed form in the marts.
- Changing a report definition needs a rerun of `make reconcile`, and any new difference needs an explanation in `pipelines/reconcile/checks.yaml`.
