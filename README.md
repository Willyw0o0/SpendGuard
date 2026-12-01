# SpendGuard

A card spend and fraud data platform for a fictional card issuer. Synthetic card transactions flow through an API and a stream into a warehouse. Pipelines clean and model the data. Dashboards and telemetry show business and pipeline health. A fraud model scores each transaction. An LLM assistant answers questions in plain English. A web portal ties it together.

All data is synthetic. The whole stack runs locally with Docker Compose and costs nothing. Cloud versions (Snowflake, AWS) sit behind config switches.

## Status

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Foundations: repo, requirements, backlog, CI | Done |
| 1 | Ingestion and API: generator, REST, GraphQL, JWT, Redpanda, DLQ | Done |
| 2 | Warehouse and pipelines: incremental loader, dbt, Airflow, AWS serverless | Done |
| 3 | Data quality and reconciliation: dbt tests, PII masking, legacy SQL parity | Done |
| 4 | Telemetry: Go metrics exporter, Prometheus, Grafana, alerts, JSON logs | Done |
| 5 | Dashboards and reports: Superset, weekly Excel report, Tableau guide, program health SQL | Done |
| 6 | Machine learning: fraud classifier, isolation forest, merchant embeddings, scorer API, model card | Done |
| 7 | LLM assistant: Claude tool use for read only SQL, database guards, 37 question eval, recorded mode | Done |
| 8 | Web portal: React and TypeScript, review queue on GraphQL, score details, assistant chat | Done |
| 9 | Infrastructure and CI/CD: Terraform for AWS (S3, Lambda, Step Functions, Glue, SQS, KMS), mocked tests, checkov, gated deploys | Done |
| 10 | Process analysis and polish: DMAIC study of review queue time, skills map, README | Done |

## Architecture

```mermaid
flowchart LR
    gen[Generator] --> api[Flask API<br/>REST + GraphQL]
    api --> rp[(Redpanda)]
    rp --> consumer[Consumer] --> app[(Postgres app DB)]
    rp -. failed events .-> dlq[(Dead letter topic)]
    consumer <--> scorer[Fraud scorer]
    scorer -. reads history .-> app
    app --> loader[Incremental loader] --> wh[(Warehouse<br/>Postgres or Snowflake)]
    airflow[Airflow] --> loader
    airflow --> dbt[dbt] --> wh
    wh --> superset[Superset]
    wh --> assistant[LLM assistant]
    assistant <-. tool use .-> claude[Claude API]
    wh --> ml[ML training]
    app --> collector[Go collector]
    wh --> collector
    collector --> prom[Prometheus] --> grafana[Grafana]
    api -. metrics .-> prom
    consumer -. metrics .-> prom
    scorer -. metrics .-> prom
    web[React portal<br/>nginx] -- /api --> api
    web -- /assistant-api --> assistant
    api -. score details .-> scorer
    wh --> dmaic[DMAIC study<br/>SQL + queue simulation]
```

Cloud versions of the same parts are Terraform in `infra/terraform`: the loader becomes a Lambda run by Step Functions, raw files land in S3, and a Glue job removes duplicates. Nothing runs in AWS until the owner applies it.

## Quick start

You need Docker with Compose v2, Python 3.12, and make. Setup takes 7 commands:

```bash
git clone <repo url> spendguard
cd spendguard
cp .env.example .env     # local settings, safe defaults, no real keys
make setup               # dev tools and git hooks
make demo                # stack up, seed, 61 days of history, stream 2000 scored transactions, load warehouse, build marts, check
make dmaic               # review queue study: warehouse SQL plus simulation, fills docs/dmaic.md
make test                # every test (db and integration tests use the running stack)
```

Then open the portal at http://localhost:8090 and log in with the analyst account from `.env`. Run `make help` to list every command.

After `make up`, the API is at http://localhost:8000. GraphiQL (a GraphQL editor) is at http://localhost:8000/graphql. Log in with the admin or analyst account from `.env`. See [services/api/README.md](services/api/README.md) for endpoints.

Run the scheduled pipelines with `make up-pipelines`, then open Airflow at http://localhost:8081. Warehouse details and the Snowflake switch are in [pipelines/dbt/README.md](pipelines/dbt/README.md).

Telemetry: `make up-telemetry`, then open Grafana at http://localhost:3000 (pipeline health and API latency dashboards) and Prometheus at http://localhost:9090. See [dashboards/README.md](dashboards/README.md).

Fraud model: `make train` retrains from the warehouse. Results are in the [model card](ml/MODEL_CARD.md) and the [evaluation report](ml/reports/evaluation.md). The scorer runs on port 8100 ([services/scorer/README.md](services/scorer/README.md)). Merchant categories from text: [report](ml/reports/merchant_categories.md).

LLM assistant: `make ask Q="What is the overall fraud rate?"` or `make assistant-eval`. It runs without an API key in recorded mode. See [assistant/README.md](assistant/README.md), the [eval report](assistant/reports/eval_report.md), and [AI_USAGE.md](AI_USAGE.md) for how AI was used to build this project.

Web portal: after `make demo`, open http://localhost:8090 and log in with the analyst account from `.env`. Pages: transaction explorer, fraud review queue (GraphQL), model score details, and the assistant chat. See [web/README.md](web/README.md).

Infrastructure: `make tf-check` runs Terraform fmt, validate, and tests with a mocked AWS provider. Nothing is deployed. Steps to deploy, costs, and the dev and prod differences are in [infra/terraform/README.md](infra/terraform/README.md). CI and gated deploys: [.github/workflows](.github/workflows).

Process analysis: [docs/dmaic.md](docs/dmaic.md) measures review queue time with warehouse SQL, finds the causes, and simulates score based routing. The median wait for items people review drops from 27.1 to 5.9 hours with score based routing, and to 2.6 hours with a weekend shift, using fewer paid hours. Rebuild it with `make dmaic`.

Data quality: the latest [reconciliation report](docs/reports/reconciliation_report.md), the [data dictionary](docs/data_dictionary.md), and the [governance doc](docs/governance.md) (PII, roles, retention).

## Screenshots

| View | Image |
| --- | --- |
| Portal review queue, ranked by model score | ![Review queue](docs/screenshots/portal-review-queue.png) |
| Portal score details with top reasons | ![Score details](docs/screenshots/portal-score-details.png) |
| Portal assistant chat | ![Assistant](docs/screenshots/portal-assistant.png) |
| Grafana pipeline health | Placeholder: `make up-telemetry`, open http://localhost:3000, save as `docs/screenshots/grafana-pipeline-health.png` |
| Superset operations dashboard | Placeholder: `make up-bi`, open http://localhost:8088, save as `docs/screenshots/superset-operations.png` |
| Airflow DAGs | Placeholder: `make up-pipelines`, open http://localhost:8081, save as `docs/screenshots/airflow-dags.png` |

## Repo layout

```
spendguard/
  docker-compose.yml    one file, services grouped by profile
  Makefile              common commands
  .env.example          every setting, with safe defaults
  infra/postgres/       database init scripts
  docs/                 requirements, backlog, design docs
  tests/                repo level tests
  services/             api, generator, scorer, collector-go       (Phases 1, 4, 6)
  pipelines/loader/     incremental app DB -> warehouse loader     (Phase 2)
  pipelines/dbt/        staging, dims, facts, marts                (Phase 2)
  pipelines/airflow/    ingest, transform, publish DAGs            (Phase 2)
  pipelines/aws/        Lambda, Step Functions, Glue               (Phase 2)
  pipelines/            legacy_sql, reconcile                      (Phase 3)
  ml/                   features, training, evaluation, model card (Phase 6)
  analysis/             DMAIC SQL and review queue simulator      (Phase 10)
  assistant/            natural language to SQL agent and eval     (Phase 7)
  web/                  React and TypeScript portal                (Phase 8)
  dashboards/           Superset, Grafana, Tableau notes, Excel    (Phases 4, 5)
  infra/terraform/      AWS resources                              (Phase 9)
```

## Docs

- [Requirements](docs/requirements.md)
- [Backlog: 25 tickets](docs/tickets.md)
- [Design docs](docs/design/README.md)
- [DMAIC study of review queue time](docs/dmaic.md)
- [Skills map: each skill and the files that prove it](SKILLS.md)
- [How AI was used to build this](AI_USAGE.md)

## What I would do next

1. **Run the new queue for real.** Turn on the live, score ranked queue in the portal for one analyst while the other keeps the old process, and compare actual times with the simulation in docs/dmaic.md.
2. **Deploy dev to AWS.** Apply the Terraform in a sandbox account through the gated workflow, load real files through Lambda and Step Functions, and record the actual monthly cost next to the estimate.
3. **Delayed labels.** Real fraud labels arrive weeks later from chargebacks. Model the delay in the generator and measure how it slows drift detection and the auto approve audit.
4. **Run dbt on Snowflake.** Use a trial account to run the same models with `WAREHOUSE_TARGET=snowflake` and add the reconciliation check against Postgres.
5. **Live assistant eval.** Run `make assistant-eval MODE=live ARGS=--record` with an API key to replace the scripted recordings with real model answers and report the real accuracy.
6. **Feedback loop.** Feed analyst decisions back as labels for retraining, with a review of label quality first, since analysts miss about 10% of fraud.
