# SpendGuard Requirements

| Field | Value |
| --- | --- |
| Document owner | William (data platform lead) |
| Status | Approved for build, v1.0 |
| Last updated | 2026-12-01 |
| Related | [tickets.md](tickets.md), [design/](design/) |

## 1. Background

SpendGuard Inc. is a fictional card issuer with about 50,000 cardholders. Today, card transactions land in an operational database and nobody outside engineering can query them. Fraud analysts review flagged transactions from a spreadsheet export that is a day old. Leadership has no shared view of spend or fraud trends. Pipeline failures surface only when a report looks wrong.

SpendGuard is the data platform that fixes this. It ingests card transactions in near real time, models them in a warehouse, scores each one for fraud, and gives each team the view it needs.

## 2. Goals

1. Give fraud analysts a review queue that is current within 5 minutes, sorted by risk.
2. Give finance and leadership trusted spend metrics by category, user, and merchant.
3. Catch fraud earlier with a model score on every transaction.
4. Let non-technical staff ask data questions in plain English without writing SQL.
5. Make pipeline health visible, with alerts before stakeholders notice stale data.

### Non-goals

- Real payment processing or real cardholder data. All data is synthetic.
- Automatic card blocking. The model recommends, a human decides.
- Production cloud deployment in v1. Cloud code exists and is documented, but the reference environment is local.

## 3. Users and stakeholders

| User | Needs | Main surface |
| --- | --- | --- |
| Fraud analyst | Work the review queue, see why a transaction scored high, approve or flag | Web portal |
| Fraud operations manager | Queue size, age, and resolution time against targets | Superset, Excel weekly report |
| Finance analyst | Spend by category, user segment, and merchant | Superset, Tableau |
| Executive | One page view of volume, spend, fraud rate, and losses | Tableau dashboard |
| Data engineer | Pipeline lag, failures, freshness, reconciliation results | Grafana, Airflow, reconcile report |
| Data scientist | Clean features and labels, model metrics | Warehouse marts, ml/ |
| Business user | Quick answers without SQL | LLM assistant in the portal |
| Admin | Manage users and roles | API admin endpoints |

## 4. Functional requirements

Priority uses MoSCoW: M = must, S = should, C = could.

### 4.1 Ingestion

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-1 | The generator produces synthetic transactions with merchant, amount, category, timestamp, card id, user id, country, and device. | M |
| FR-2 | The generator injects labeled fraud patterns: velocity bursts, impossible travel, unusual merchant category, and round amount testing. | M |
| FR-3 | The same seed produces the same data. | M |
| FR-4 | Each accepted transaction is published to a Redpanda topic. | M |
| FR-5 | A consumer writes events to Postgres with retries. Events that still fail go to a dead letter topic. | M |

### 4.2 API

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-6 | REST endpoints for transactions, users, cards, and merchants. | M |
| FR-7 | A GraphQL endpoint exposes the same data. | M |
| FR-8 | JWT login with two roles: analyst (read and review) and admin (all actions). | M |
| FR-9 | Invalid input returns HTTP 400 with a field level error message. | M |
| FR-10 | The API requests a fraud score for each new transaction. | M |

### 4.3 Warehouse and pipelines

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-11 | Loads from Postgres to the warehouse are incremental, based on updated_at watermarks. | M |
| FR-12 | Rerunning any load never creates duplicate rows. | M |
| FR-13 | Airflow orchestrates ingest, transform, and publish with retries and failure alerts. | M |
| FR-14 | dbt builds staging, dimension, fact, and mart models for spend by category, spend by user, merchant risk, and fraud review metrics. | M |
| FR-15 | One config switch moves dbt between the local warehouse and Snowflake. | M |
| FR-16 | One ingestion step has an AWS serverless version (Lambda, Step Functions, Glue). | S |

### 4.4 Data quality and governance

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-17 | dbt tests cover nulls, uniqueness, accepted values, relationships, and freshness. | M |
| FR-18 | Custom tests enforce business rules: positive amounts, refunds link to a purchase. | M |
| FR-19 | A reconciliation job compares 10 legacy queries to their dbt rewrites and reports differences. | M |
| FR-20 | Card numbers and user personal data are masked in the warehouse. | M |
| FR-21 | A data dictionary documents every mart column. | M |

### 4.5 Analytics, ML, and assistant

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-22 | An operations dashboard shows volume, fraud rate, review queue, and top merchants. | M |
| FR-23 | A script builds a weekly Excel summary with charts and formulas. | S |
| FR-24 | A supervised classifier scores fraud risk. An isolation forest flags anomalies. | M |
| FR-25 | Merchant descriptions are categorized with sentence embeddings. | S |
| FR-26 | The assistant answers questions by generating read only SQL through tool use. | M |
| FR-27 | The portal offers login, transaction explorer, review queue, score details, and assistant chat. | M |

## 5. Non-functional requirements

| ID | Category | Requirement |
| --- | --- | --- |
| NFR-1 | Freshness | Warehouse marts are no more than 15 minutes behind the app database during normal operation. |
| NFR-2 | Latency | API p95 latency under 300 ms for single record reads, under 500 ms for create including scoring. |
| NFR-3 | Throughput | The ingestion path sustains 50 transactions per second on a laptop. |
| NFR-4 | Reliability | No event is lost. Every event lands in Postgres or the dead letter topic. |
| NFR-5 | Security | No secrets in git. Passwords hashed. JWT required for every data endpoint. Assistant uses a read only database role with a row limit and a timeout. |
| NFR-6 | Privacy | Full card numbers never reach the warehouse. Analysts see masked values only. |
| NFR-7 | Portability | `docker compose up` starts the full stack on a machine with 8 GB of Docker memory. |
| NFR-8 | Observability | Every service writes structured JSON logs. Pipeline metrics are in Prometheus. |
| NFR-9 | Maintainability | CI runs lint and tests on every push. Every major decision has a design doc. |
| NFR-10 | Cost | Zero cloud spend for the reference environment. |

## 6. Success metrics

| Metric | Target | How measured |
| --- | --- | --- |
| Review queue freshness | Under 5 minutes | Grafana freshness panel |
| Data freshness SLA met | 99% of hourly checks | Prometheus alert history |
| Reconciliation | 100% of known differences explained | reconcile report |
| Fraud model PR AUC | 0.80 or higher on held out data | ml evaluation report |
| Fraud recall at chosen threshold | 85% or higher at 50% precision or better | ml evaluation report |
| Assistant accuracy | 80% or higher on 30+ question eval set | assistant eval report |
| Median review time | 30% lower after score based routing (simulated) | docs/dmaic.md |
| Test suite | Passing in CI on every merge | GitHub Actions |

## 7. Assumptions and constraints

- All data is synthetic. No real card or personal data is used at any point.
- The stack must run locally without paid accounts. Snowflake, AWS, and Tableau steps are documented for the owner to run.
- No Anthropic API key is available during the build. The assistant ships with a recorded mode for tests.
- Python 3.12, Go, and TypeScript are the implementation languages.

## 8. Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Full stack exceeds laptop memory | Stack fails to start | Compose profiles start subsets |
| Synthetic fraud is too easy to detect | Inflated model metrics | Add noise and overlapping legitimate patterns, report limits in the model card |
| LLM writes unsafe SQL | Data change or leak | Read only role, statement timeout, row limit, SQL parser check |
| Local and Snowflake SQL differ | dbt breaks on switch | Use dbt cross database macros, document dialect gaps |

## 9. Release plan

Delivery follows the 11 phases in [tickets.md](tickets.md). Each phase ends with passing tests and a commit on its own branch.
