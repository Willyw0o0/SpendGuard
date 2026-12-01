# CLAUDE.md

Rules and context for AI coding assistants working in this repo. Humans should read it too.

## Project

SpendGuard is a portfolio data platform: synthetic card transactions, a Flask API, Redpanda streaming, an incremental warehouse load, dbt models, Airflow, a fraud model, an LLM SQL assistant, and a React portal. Scope and phases are in docs/requirements.md and docs/tickets.md.

## Rules

1. **Never commit secrets.** Read every key from environment variables. Add every new variable to `.env.example` with a safe default or a blank value.
2. **Local first.** Everything runs in Docker Compose with no cloud account. Cloud targets (Snowflake, AWS) go behind a config switch such as `WAREHOUSE_TARGET`.
3. **Explainable code.** The owner must explain every file in an interview. Prefer plain code over clever code. Comment the why when logic is not obvious.
4. **Tests with every change.** pytest for Python, Jest for TypeScript, go test for Go.
5. **Design doc for every major decision** in `docs/design/NNN-title.md`, one page, sections: problem, options, decision, tradeoffs. Add it to the index in `docs/design/README.md`.
6. **One branch per phase** named `phase-N-short-name`. Merge to main only after the owner approves the phase.
7. **Idempotent pipelines.** Every load must be safe to rerun without duplicates.
8. **Synthetic data only.** Never add real card numbers or personal data.

## Commands

| Command | What it does |
| --- | --- |
| `make setup` | Install dev tools and pre-commit hooks |
| `make up` | Start the core stack and wait for health checks |
| `make up-full` | Start every service |
| `make down` / `make reset` | Stop services / stop and delete volumes |
| `make lint` / `make fmt` | Check / fix ruff and black |
| `make test` | Run all pytest tests (db and integration skip if the stack is down) |
| `make test-unit` | Run tests that need no services |
| `make demo` | End to end: stack, seed, 61 days of history, stream 2000 scored, reviews, loader, dbt build, checks |
| `make history` | Backfill Sept 1 to Oct 31 into the app database (safe to rerun) |
| `make train` | Train and evaluate the fraud model, write `ml/models` and `ml/reports` |
| `make ask Q="..."` | Ask the LLM assistant one question (`MODE=live` to call the API) |
| `make assistant-eval` | Run the 37 question eval, write `assistant/reports` (fails under 80%) |
| `make assistant-scripts` | Rebuild scripted recordings from `assistant/eval/scripted.yaml` |
| `make web-test` | Typecheck the portal and run its Jest tests (needs Node 22 and `make web-install`) |
| `make web-dev` | Portal with hot reload at http://localhost:5173 |
| `make check-web` | Assert the portal container serves the app and proxies API, GraphQL, and assistant |
| `make dmaic` | Review queue DMAIC study: run `analysis/sql`, simulate designs, write `docs/reports/dmaic_results.json`, fill `docs/dmaic.md` |
| `make merchants` | Merchant description embeddings report (needs `ml/requirements-nlp.txt`) |
| `make up-pipelines` | Core stack plus Airflow (UI on port 8081) |
| `make pipeline` | Run loader and dbt build once, in the Airflow image |
| `make check-warehouse` | Assert no duplicates and marts match raw |
| `make test-dags` | DAG integrity tests inside the Airflow image |
| `make reconcile` | Compare legacy SQL with dbt rewrites, write the report (needs `make setup`) |
| `make data-dictionary` | Regenerate `docs/data_dictionary.md`, fail on undocumented columns |
| `make up-telemetry` | Core stack plus collector, Prometheus (9090), Grafana (3000) |
| `make check-telemetry` | Assert every scrape target is up and every dashboard query runs |
| `make test-go` | Go tests for the collector (in a Go container) |
| `make test-alerts` | promtool config check and alert rule unit tests |
| `make up-bi` | Core stack plus Superset (8088) with the operations dashboard imported |
| `make check-bi` | Assert the dashboard, its datasets, and that bi_reader cannot read PII |
| `make superset-build` | Rebuild the Superset dashboard from code and rewrite its export |
| `make excel-report` | Write `docs/reports/weekly_summary.xlsx` |
| `make tableau-extract` | Write the executive dashboard CSVs to `dashboards/tableau/extract` |
| `make tf-check` | terraform fmt, validate, and `terraform test` with mocked AWS (needs Terraform 1.17) |
| `make tf-scan` | checkov security scan of `infra/terraform` |
| `make lambda-zip` | Build the extract Lambda package `build/extract.zip` |
| `make tf-plan ENV=dev TF_STATE_BUCKET=...` | Plan against real AWS (owner only, needs credentials, never applies) |
| `make compose-check` | Validate docker-compose.yml |
| `pre-commit run --all-files` | Run every git hook by hand |

## Layout

| Path | Purpose |
| --- | --- |
| `services/api` | Flask REST, GraphQL, JWT, stream consumer |
| `services/generator` | Seedable synthetic transaction producer |
| `services/scorer` | Fraud scoring API |
| `services/collector-go` | Prometheus metrics agent in Go |
| `pipelines/airflow` | DAGs |
| `pipelines/dbt` | dbt project |
| `pipelines/legacy_sql`, `pipelines/reconcile` | Old queries and comparison script |
| `ml` | Shared features, training, evaluation, model file, model card |
| `analysis` | DMAIC SQL (`analysis/sql`) and the review queue simulator |
| `assistant` | NL to SQL agent and eval set |
| `web` | React and TypeScript portal |
| `dashboards` | Superset, Grafana, Tableau notes, Excel report |
| `infra` | Postgres init, Terraform |
| `docs` | Requirements, tickets, design docs |
| `tests` | Repo level tests (config, docs, secrets) |

## Conventions

- Python 3.12, line length 100, ruff plus black.
- Databases: `spendguard_app` (operational) and `spendguard_wh` (warehouse) on one Postgres server.
- Topics: `transactions.raw` and `transactions.dlq`.
- Test markers: `db` (needs Postgres), `integration` (needs the core stack). Unmarked tests need nothing.
- SQL lives in `services/api/spendguard_api/repository.py`. Schema changes are new numbered files in `migrations/`. Never edit an applied migration.
- After changing the generator, run `make reset` so seeded rows match the new code.
- Warehouse schemas: `raw` (loader), `staging`, `intermediate`, `marts`, `reports`, `pii` (dbt), `ops` (alerts, publish log).
- PII: card numbers are hashed with `PII_HASH_SALT` at load and never stored in the warehouse. Marts hold masked names and emails only. Raw values go in the `pii` schema. Tag sensitive columns with `meta: {pii: ...}`. See docs/governance.md.
- Every mart, report, and pii column needs a description in the dbt yml files, or `make data-dictionary` fails.
- A new difference between a legacy query and its rewrite needs a `known_difference` in `pipelines/reconcile/checks.yaml`.
- After a loader schema change (for example Phase 3 card hashing), run `make reset` so the warehouse tables are recreated.
- dbt models must use cross database macros so they run on Postgres and Snowflake. Changing incremental model logic needs `dbt build --full-refresh` once.
- Logging: call `setup_logging("<service>")` from `jsonlog.py` at startup. Never `logging.basicConfig`. Pass fields with `extra={...}` and ids with `log_context(...)`. The six `jsonlog.py` copies must stay identical.
- Metrics: names start with `spendguard_`, counters end in `_total`, units in the name (`_seconds`). Label with route patterns, never raw ids. New alerts need a promtool test in `dashboards/prometheus/alerts_test.yml`.
- Dashboards are JSON files in `dashboards/grafana/dashboards`. Edits in the Grafana UI are not saved.
- Superset is code too: change `dashboards/superset/build_dashboard.py`, run `make superset-build`, commit the export. Superset datasets are mart tables, never custom SQL. Metric logic belongs in dbt.
- BI tools and reports connect as `bi_reader` (read only, no PII), never as the pipeline user.
- Fraud features live only in `ml/spendguard_ml/features.py`. Training and the scorer both call it. Never compute a feature anywhere else.
- After `make train`, rebuild the scorer (`docker compose up -d --build scorer`) and update `ml/MODEL_CARD.md`. A test fails if the card and `ml/reports/metrics.json` disagree.
- The assistant runs SQL only as `assistant_reader` (marts, read only, 5 second timeout). Never give it the pipeline user. New assistant tools need a test in `assistant/tests`.
- Assistant recordings marked `scripted` are AI written, not API output. Never present their pass rate as model accuracy. A live `--record` run replaces them.
- Log notable AI help, fixes, and rejected ideas in `AI_USAGE.md`.
- The portal (`web/`) only calls `/api` and `/assistant-api` on its own origin. nginx and the Vite proxy forward them. Never hard code `localhost:8000` in the app or add CORS to the API.
- Portal API calls go through `src/api/client.ts`. Every page needs a test in `web/tests` that checks what it shows and the request it sends.
- Pin npm packages exactly (`--save-exact`) and commit `package-lock.json`. CI fails on high npm audit findings.
- Never run `terraform apply` against AWS. Deploys go through `.github/workflows/deploy.yml` with approval. `terraform test` here uses a mocked provider and creates nothing.
- Terraform: dev and prod differ only in `infra/terraform/envs/*.tfvars`. A new setting needs a variable, a value in both files, and a test in `infra/terraform/tests`.
- IAM policies are `jsonencode` in Terraform, one role per service, no wildcard actions (tested). A new `checkov:skip` needs a reason on the same line and a row in docs/design/028.
- `pipelines/aws/step_functions/ingest.asl.json` is a Terraform template: never write `${` or `%{` in it except the four placeholders.
- `docs/dmaic.md` tables between `<!-- dmaic:name -->` markers are generated. Edit the prose, never the tables. After `make demo` or `make train`, run `make dmaic` and commit both the doc and `docs/reports/dmaic_results.json` (a test checks they agree).
- The queue simulator (`analysis/spendguard_dmaic/queue_sim.py`) imports its process knobs from `review_sim.py`. Change the process there, so design A always equals the recorded history.
- Keep `SKILLS.md` paths real. A test fails on a missing file.
- The consumer fails open: if the scorer is down, transactions are stored without a score.
- Timestamps are UTC, stored as `timestamptz`.
- Money is `numeric(12,2)`, never float.
