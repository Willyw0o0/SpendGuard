# Skills map

Each skill points to the files that prove it. Use it to back a resume line with a link. A test (`tests/test_skills_map.py`) fails if any path here stops existing.

| Skill | What I built | Files that prove it |
| --- | --- | --- |
| SQL | Warehouse models, legacy report rewrites, data quality tests, and the DMAIC queries (percentiles, window functions, time zones, control chart limits) | `analysis/sql/02_wait_parts.sql`, `analysis/sql/09_control_chart.sql`, `pipelines/dbt/models/marts/program_health/ph_review_backlog_daily.sql`, `pipelines/legacy_sql/q06_review_queue_status.sql`, `scripts/check_warehouse.sql`, `services/api/spendguard_api/repository.py` |
| Python | Flask API, stream consumer, generator, incremental loader, queue simulator, report writers | `services/api/spendguard_api/consumer.py`, `services/generator/spendguard_generator/generator.py`, `pipelines/loader/spendguard_loader/loader.py`, `analysis/spendguard_dmaic/queue_sim.py`, `dashboards/excel/weekly_report.py` |
| Snowflake | Loader and dbt targets behind `WAREHOUSE_TARGET`, MERGE based upserts, cross database dbt macros | `pipelines/loader/spendguard_loader/targets.py`, `pipelines/dbt/profiles.yml`, `pipelines/dbt/macros/date_series.sql`, `pipelines/dbt/README.md`, `docs/design/001-local-warehouse.md` |
| Airflow | Ingest, transform, and publish DAGs linked by datasets, with failure alerts and DAG integrity tests | `pipelines/airflow/dags/spendguard_ingest.py`, `pipelines/airflow/dags/spendguard_transform.py`, `pipelines/airflow/dags/sg_pipeline/alerts.py`, `pipelines/airflow/tests`, `docs/design/010-orchestration.md` |
| dbt | Staging, intermediate, marts, incremental fact table, PII masking, custom tests, documented columns | `pipelines/dbt/models/marts/core/fct_transactions.sql`, `pipelines/dbt/models/intermediate/int_transactions_enriched.sql`, `pipelines/dbt/macros/masking.sql`, `pipelines/dbt/tests/assert_review_timeline_is_ordered.sql`, `pipelines/dbt/models/marts/_marts.yml` |
| Terraform | Modules for KMS, data lake, alerts, and ingest, two environments, remote state, mocked `terraform test` | `infra/terraform/main.tf`, `infra/terraform/modules/ingest/iam.tf`, `infra/terraform/envs/prod.tfvars`, `infra/terraform/tests/modules.tftest.hcl`, `infra/terraform/bootstrap/main.tf`, `docs/design/027-terraform-layout.md` |
| AWS | Lambda extract, Step Functions, Glue dedupe job, S3, SQS, KMS, Secrets Manager, least privilege IAM, GitHub OIDC | `pipelines/aws/lambda_extract/handler.py`, `pipelines/aws/step_functions/ingest.asl.json`, `pipelines/aws/glue/dedupe_raw_job.py`, `infra/terraform/modules/data_lake/main.tf`, `docs/design/028-cloud-security.md` |
| Prometheus | Custom metrics in every service, recording rules, alert rules with promtool unit tests | `dashboards/prometheus/alerts.yml`, `dashboards/prometheus/alerts_test.yml`, `dashboards/prometheus/recording.yml`, `services/api/spendguard_api/observability.py` |
| Grafana | Provisioned datasource and dashboards as code | `dashboards/grafana/dashboards/pipeline-health.json`, `dashboards/grafana/dashboards/api-latency.json`, `dashboards/grafana/provisioning/datasources/prometheus.yml`, `scripts/check_telemetry.py` |
| Superset | Operations dashboard built from code and exported, read only BI role | `dashboards/superset/build_dashboard.py`, `dashboards/superset/export/dashboards/SpendGuard_operations.yaml`, `scripts/check_bi.py`, `docs/design/017-bi-and-reporting.md` |
| React | Analyst portal: login, transaction explorer, review queue, score details, assistant chat | `web/src/App.tsx`, `web/src/pages/ReviewQueuePage.tsx`, `web/src/pages/ScoreDetailsPage.tsx`, `web/src/auth/AuthContext.tsx` |
| TypeScript | Typed API client and responses, strict compiler settings | `web/src/api/client.ts`, `web/src/api/types.ts`, `web/tsconfig.json` |
| GraphQL | Strawberry schema with filters and a review mutation, called from the portal | `services/api/spendguard_api/graphql_api.py`, `web/src/api/queries.ts`, `services/api/tests/test_api_db.py`, `web/tests/ReviewQueuePage.test.tsx` |
| Go | Prometheus exporter that reads pipeline lag and queue age from Postgres | `services/collector-go/collector.go`, `services/collector-go/store.go`, `services/collector-go/collector_test.go` |
| ML | Shared feature code, three model families, threshold chosen by business value, isolation forest, model card, scorer service | `ml/spendguard_ml/features.py`, `ml/spendguard_ml/train.py`, `ml/spendguard_ml/evaluate.py`, `ml/MODEL_CARD.md`, `services/scorer/spendguard_scorer/model.py` |
| NLP | Merchant descriptions cleaned and categorized with sentence embeddings | `ml/spendguard_ml/merchants.py`, `ml/reports/merchant_categories.md`, `docs/design/022-merchant-embeddings.md` |
| LLMs | Claude tool use agent for read only SQL, guards against unsafe SQL and PII, 37 question eval, recorded mode | `assistant/spendguard_assistant/agent.py`, `assistant/spendguard_assistant/guard.py`, `assistant/spendguard_assistant/tools.py`, `assistant/eval/questions.yaml`, `assistant/reports/eval_report.md` |
| Testing | pytest, Jest, go test, terraform test, promtool, dbt tests, and contract tests across the repo | `services/api/tests`, `web/tests`, `services/collector-go/store_test.go`, `infra/terraform/tests`, `pipelines/dbt/tests`, `analysis/tests/test_queue_sim.py` |
| CI/CD | Lint, test, build, scan, and gated deploy workflows with OIDC and environment approval | `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`, `.github/workflows/terraform-apply.yml`, `tests/test_ci_cd.py`, `.pre-commit-config.yaml` |
| Git | One branch per phase, merged after review, pre-commit hooks (private key check), a test that scans the repo for secrets | `docs/design/004-branch-per-phase.md`, `.pre-commit-config.yaml`, `.gitignore`, `tests/test_foundations.py` |
| Documentation | Requirements, backlog, 30 design docs, data dictionary, governance, model card, DMAIC study | `docs/requirements.md`, `docs/tickets.md`, `docs/design/README.md`, `docs/data_dictionary.md`, `docs/governance.md`, `docs/dmaic.md` |

## Also shown

| Skill | Files |
| --- | --- |
| Process improvement (DMAIC, Six Sigma) | `docs/dmaic.md`, `analysis/spendguard_dmaic/study.py`, `docs/design/030-dmaic-queue-study.md` |
| Streaming (Kafka API) | `services/api/spendguard_api/events.py`, `services/api/spendguard_api/consumer.py`, `docs/design/005-stream-first-ingestion.md` |
| Data governance and PII | `docs/governance.md`, `pipelines/dbt/models/pii/pii_users.sql`, `pipelines/dbt/tests/assert_marts_have_no_raw_pii.sql` |
| Docker Compose | `docker-compose.yml`, `docs/design/002-compose-profiles.md` |
| Excel and Tableau reporting | `dashboards/excel/weekly_report.py`, `dashboards/tableau/executive.sql`, `dashboards/tableau_or_powerbi.md` |
| Data reconciliation | `pipelines/reconcile/spendguard_reconcile`, `docs/reports/reconciliation_report.md` |
