# SpendGuard Backlog

25 tickets in Jira style, mapped to the build phases in [requirements.md](requirements.md).

Estimates are story points on a Fibonacci scale. 1 point is about half a day of focused work.

| Phase | Tickets | Points |
| --- | --- | --- |
| 0 Foundations | SG-1 to SG-3 | 6 |
| 1 Ingestion and API | SG-4 to SG-7 | 18 |
| 2 Warehouse and pipelines | SG-8 to SG-11 | 18 |
| 3 Data quality and reconciliation | SG-12 to SG-14 | 11 |
| 4 Telemetry | SG-15 to SG-16 | 8 |
| 5 Dashboards and reports | SG-17 to SG-18 | 8 |
| 6 Machine learning | SG-19 to SG-21 | 16 |
| 7 LLM assistant | SG-22 | 8 |
| 8 Web portal | SG-23 | 8 |
| 9 Infrastructure and CI/CD | SG-24 | 5 |
| 10 Process analysis and polish | SG-25 | 5 |
| **Total** | **25 tickets** | **111** |

---

## Phase 0: Foundations

### SG-1: Create repository skeleton and local stack
- **Phase:** 0
- **Type:** Task
- **Estimate:** 2
- **Description:** As a developer, I want one repo with a standard layout and a Compose file, so every service starts the same way on any machine.
- **Acceptance criteria:**
  - README, CLAUDE.md, .env.example, Makefile, and docker-compose.yml exist.
  - `make up` starts Postgres and Redpanda and both pass health checks.
  - Postgres has two databases: the app database and the warehouse database.
  - No secret values appear in tracked files.

### SG-2: Write requirements document and backlog
- **Phase:** 0
- **Type:** Task
- **Estimate:** 2
- **Description:** As a stakeholder, I want a requirements document that states users, goals, and success metrics, so the team builds the right thing and knows when it is done.
- **Acceptance criteria:**
  - docs/requirements.md lists users, goals, functional and non-functional requirements, and success metrics.
  - docs/tickets.md holds 25 tickets with title, description, acceptance criteria, and estimate.
  - Every phase has at least one ticket.

### SG-3: Set up pre-commit and CI
- **Phase:** 0
- **Type:** Task
- **Estimate:** 2
- **Description:** As a developer, I want lint and tests to run on every commit and push, so broken code never reaches main.
- **Acceptance criteria:**
  - pre-commit runs ruff and black.
  - A GitHub Actions workflow runs lint, tests, and a Compose health check.
  - The workflow passes on the Phase 0 branch.

## Phase 1: Ingestion and API

### SG-4: Build seedable synthetic transaction generator
- **Phase:** 1
- **Type:** Story
- **Estimate:** 5
- **Description:** As a data engineer, I want realistic synthetic card transactions with labeled fraud, so every downstream component has data to work with.
- **Acceptance criteria:**
  - Each event has merchant, amount, category, timestamp, card id, user id, country, and device.
  - Fraud patterns: velocity bursts, impossible travel, unusual merchant category, round amount testing.
  - Fraud share is configurable. Default is 2%.
  - Two runs with the same seed produce identical output.
  - Unit tests cover each fraud pattern.

### SG-5: Build REST API with JWT roles
- **Phase:** 1
- **Type:** Story
- **Estimate:** 5
- **Description:** As an analyst, I want a secure API for transactions, users, cards, and merchants, so applications read and write data through one controlled entry point.
- **Acceptance criteria:**
  - CRUD style endpoints for the four resources, with pagination.
  - Login returns a JWT. Analyst role reads and reviews. Admin role does everything.
  - Invalid input returns 400 with a field level message. Missing or bad token returns 401. Wrong role returns 403.
  - Unit tests cover validation and auth.

### SG-6: Add GraphQL endpoint
- **Phase:** 1
- **Type:** Story
- **Estimate:** 3
- **Description:** As a front end developer, I want a GraphQL endpoint, so the portal fetches exactly the fields each page needs in one request.
- **Acceptance criteria:**
  - /graphql exposes transactions, users, cards, and merchants with filters.
  - The same JWT rules apply as REST.
  - Tests cover a query with filters and an unauthorized query.

### SG-7: Stream transactions through Redpanda with dead letter handling
- **Phase:** 1
- **Type:** Story
- **Estimate:** 5
- **Description:** As a data engineer, I want transactions to flow through a stream, so ingestion is decoupled from storage and survives short outages.
- **Acceptance criteria:**
  - The API publishes each new transaction to the transactions topic.
  - A consumer writes to Postgres with exponential backoff retries.
  - Events that fail after retries go to the dead letter topic with the error reason.
  - An integration test sends generator events end to end and finds them in Postgres.

## Phase 2: Warehouse and pipelines

### SG-8: Build incremental watermark loader
- **Phase:** 2
- **Type:** Story
- **Estimate:** 5
- **Description:** As a data engineer, I want incremental loads from Postgres to the warehouse, so loads are fast and reruns are safe.
- **Acceptance criteria:**
  - Loads select rows with updated_at greater than the stored watermark.
  - Loads upsert on primary key. Running a load twice gives the same row count.
  - The watermark advances only after a successful load.
  - Tests prove idempotency and late updates.

### SG-9: Build dbt models and warehouse profiles
- **Phase:** 2
- **Type:** Story
- **Estimate:** 5
- **Description:** As an analyst, I want modeled tables for spend and fraud, so I query clean, documented data instead of raw tables.
- **Acceptance criteria:**
  - Staging, dimension, fact, and mart models exist.
  - Marts: spend by category, spend by user, merchant risk, fraud review metrics.
  - Fact models are incremental.
  - Profiles exist for local Postgres and Snowflake, switched by WAREHOUSE_TARGET.
  - dbt docs generate with lineage.

### SG-10: Orchestrate pipelines with Airflow
- **Phase:** 2
- **Type:** Story
- **Estimate:** 5
- **Description:** As a data engineer, I want scheduled DAGs with retries and alerts, so pipelines run without manual steps and failures get attention.
- **Acceptance criteria:**
  - DAGs for ingest, transform (dbt run and test), and publish.
  - Retries with delay on every task. Failure callback sends an alert.
  - Independent loads run in parallel.
  - DAG import test passes in CI.

### SG-11: Add AWS serverless version of one ingestion step
- **Phase:** 2
- **Type:** Spike
- **Estimate:** 3
- **Description:** As a platform engineer, I want a serverless version of one ingestion step, so the design shows how the pipeline moves to AWS.
- **Acceptance criteria:**
  - Lambda handler, Step Functions definition, and Glue job script exist.
  - Logic is unit tested locally with LocalStack or mocks.
  - A doc lists the deploy steps.

## Phase 3: Data quality and reconciliation

### SG-12: Add dbt data quality tests
- **Phase:** 3
- **Type:** Story
- **Estimate:** 3
- **Description:** As a data consumer, I want automated quality checks, so bad data is caught before it reaches a dashboard.
- **Acceptance criteria:**
  - Generic tests for not null, unique, accepted values, relationships, and source freshness.
  - Custom tests: amount is positive, every refund links to a purchase.
  - `dbt test` runs in the transform DAG and fails it on error.

### SG-13: Migrate legacy SQL and reconcile results
- **Phase:** 3
- **Type:** Story
- **Estimate:** 5
- **Description:** As a data engineer, I want to prove the new dbt models match the old queries, so stakeholders trust the migration.
- **Acceptance criteria:**
  - 10 legacy queries against raw Postgres tables.
  - Each has a dbt model rewrite.
  - The reconcile script compares row counts, sums, and key measures and writes a report.
  - Seeded differences appear in the report with an explanation.

### SG-14: Add data dictionary, PII masking, and governance doc
- **Phase:** 3
- **Type:** Story
- **Estimate:** 3
- **Description:** As a compliance officer, I want sensitive fields masked and data documented, so analysts use data safely.
- **Acceptance criteria:**
  - docs/data_dictionary.md covers every mart column.
  - Card numbers and user personal fields are masked in the warehouse.
  - docs/governance.md covers ownership, access roles, retention, and masking.

## Phase 4: Telemetry

### SG-15: Build Go metrics collector
- **Phase:** 4
- **Type:** Story
- **Estimate:** 5
- **Description:** As an on call engineer, I want pipeline metrics in Prometheus, so I see lag and freshness without querying databases by hand.
- **Acceptance criteria:**
  - Go agent exposes pipeline lag, rows loaded, failures, and data freshness.
  - go test covers metric collection.
  - Prometheus scrapes the agent in Compose.

### SG-16: Add Grafana dashboards, alerts, and structured logging
- **Phase:** 4
- **Type:** Story
- **Estimate:** 3
- **Description:** As an on call engineer, I want dashboards and alerts, so I learn about problems before stakeholders do.
- **Acceptance criteria:**
  - Grafana dashboards for pipeline health and API latency, provisioned from files.
  - Alert rules for freshness SLA breach and failure spikes.
  - Every service writes JSON logs with a request or run id.

## Phase 5: Dashboards and reports

### SG-17: Build Superset operations dashboard and Tableau guide
- **Phase:** 5
- **Type:** Story
- **Estimate:** 5
- **Description:** As a fraud operations manager, I want an operations dashboard, so I track volume, fraud rate, and the review queue in one place.
- **Acceptance criteria:**
  - Superset connects to the warehouse. Dashboard shows volume, fraud rate, review queue, and top merchants.
  - Config is exported to dashboards/superset.
  - dashboards/tableau_or_powerbi.md gives exact steps and SQL for an executive dashboard in Tableau Public.

### SG-18: Build weekly Excel report and program health SQL
- **Phase:** 5
- **Type:** Story
- **Estimate:** 3
- **Description:** As a manager, I want a weekly workbook and queue health queries, so I report progress without manual work.
- **Acceptance criteria:**
  - A Python script builds an xlsx with summary tables, formulas, and charts.
  - SQL for queue age, resolution time, and backlog trend.
  - Tests check workbook sheets and formulas.

## Phase 6: Machine learning

### SG-19: Train and evaluate fraud classifier
- **Phase:** 6
- **Type:** Story
- **Estimate:** 8
- **Description:** As a fraud analyst, I want a risk score for each transaction, so I review the riskiest cases first.
- **Acceptance criteria:**
  - Features built from the warehouse.
  - Compare logistic regression, random forest, and gradient boosting with class imbalance handling.
  - Report precision, recall, F1, PR AUC, and confusion matrix.
  - Chosen threshold with a written tradeoff.
  - Isolation forest trained and compared with the classifier.

### SG-20: Categorize merchant descriptions with embeddings
- **Phase:** 6
- **Type:** Story
- **Estimate:** 3
- **Description:** As a finance analyst, I want messy merchant names mapped to categories, so spend reports group correctly.
- **Acceptance criteria:**
  - sentence-transformers embeddings cluster merchant descriptions.
  - Accuracy against known categories is reported.

### SG-21: Serve the model and write a model card
- **Phase:** 6
- **Type:** Story
- **Estimate:** 5
- **Description:** As a platform engineer, I want the model behind an API, so every new transaction gets a score.
- **Acceptance criteria:**
  - Scorer service returns a score and top reasons.
  - The main API calls the scorer for each new transaction. Scores land in the warehouse.
  - Model card covers data, metrics, limits, and risks.

## Phase 7: LLM assistant

### SG-22: Build natural language to SQL assistant with eval
- **Phase:** 7
- **Type:** Story
- **Estimate:** 8
- **Description:** As a business user, I want to ask questions in plain English, so I get answers without writing SQL.
- **Acceptance criteria:**
  - Anthropic API tool use with tools: list tables, describe table, run read only query.
  - Read only database role, row limit, and statement timeout enforced in the database.
  - Eval set of 30 or more questions with known answers. Eval script reports accuracy and failures.
  - Recorded mode runs tests without an API key.
  - AI_USAGE.md logs AI tool use in the build.

## Phase 8: Web portal

### SG-23: Build React portal
- **Phase:** 8
- **Type:** Story
- **Estimate:** 8
- **Description:** As a fraud analyst, I want one web app for my daily work, so I stop switching between tools.
- **Acceptance criteria:**
  - Pages: login, transaction explorer with filters, review queue with approve and flag, score details, assistant chat.
  - At least one page uses GraphQL.
  - Jest and React Testing Library tests for each page.

## Phase 9: Infrastructure and CI/CD

### SG-24: Define AWS infrastructure and deploy pipeline
- **Phase:** 9
- **Type:** Story
- **Estimate:** 5
- **Description:** As a platform engineer, I want infrastructure as code and gated deploys, so environments are repeatable and changes are reviewed.
- **Acceptance criteria:**
  - Terraform for S3, Lambda, Step Functions, Glue, IAM, and SQS or Kinesis with dev and prod tfvars.
  - terraform fmt and validate pass. No apply.
  - CI builds images, validates Terraform, and has dev and prod deploy jobs behind manual approval.

## Phase 10: Process analysis and polish

### SG-25: Run DMAIC on review queue time and finish docs
- **Phase:** 10
- **Type:** Story
- **Estimate:** 5
- **Description:** As a fraud operations manager, I want a data backed plan to cut review time, so the team clears the queue faster.
- **Acceptance criteria:**
  - docs/dmaic.md with define, measure, analyze, improve (simulated score based routing), and control, backed by warehouse SQL.
  - SKILLS.md maps each skill to proving files.
  - README has a Mermaid architecture diagram, setup in under 10 commands, and a next steps section.
