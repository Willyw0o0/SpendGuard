# Design Docs

One page per major decision. Each doc uses the same four sections:

1. **Problem:** what needs deciding and why it matters.
2. **Options:** the realistic choices considered.
3. **Decision:** what we picked.
4. **Tradeoffs:** what we gave up and when we would revisit.

| # | Title | Phase | Status |
| --- | --- | --- | --- |
| 001 | [Local warehouse on Postgres](001-local-warehouse.md) | 0 | Accepted |
| 002 | [Docker Compose profiles](002-compose-profiles.md) | 0 | Accepted |
| 003 | [Configuration and secrets](003-config-and-secrets.md) | 0 | Accepted |
| 004 | [Branch per phase workflow](004-branch-per-phase.md) | 0 | Accepted |
| 005 | [Stream first ingestion with a dead letter topic](005-stream-first-ingestion.md) | 1 | Accepted |
| 006 | [API stack](006-api-stack.md) | 1 | Accepted |
| 007 | [Synthetic data design](007-synthetic-data-design.md) | 1 | Accepted |
| 008 | [Incremental loads with updated_at watermarks](008-incremental-watermark-loads.md) | 2 | Accepted |
| 009 | [dbt layers and incremental models](009-dbt-modeling.md) | 2 | Accepted |
| 010 | [Orchestration with Airflow datasets](010-orchestration.md) | 2 | Accepted |
| 011 | [Serverless ingest on AWS](011-serverless-ingest.md) | 2 | Accepted |
| 012 | [PII handling in the warehouse](012-pii-handling.md) | 3 | Accepted |
| 013 | [Data quality testing strategy](013-data-quality-testing.md) | 3 | Accepted |
| 014 | [Migrating legacy reports with reconciliation](014-legacy-reconciliation.md) | 3 | Accepted |
| 015 | [Pipeline telemetry with a Go exporter, Prometheus, and Grafana](015-telemetry.md) | 4 | Accepted |
| 016 | [Structured JSON logs with request and run ids](016-structured-logging.md) | 4 | Accepted |
| 017 | [BI as code: Superset, an Excel report, and file extracts for Tableau](017-bi-and-reporting.md) | 5 | Accepted |
| 018 | [Simulating the current review process](018-review-queue-simulation.md) | 5 | Accepted |
| 019 | [Training history and one feature function for training and serving](019-history-and-shared-features.md) | 6 | Accepted |
| 020 | [Choosing the fraud model and its alert threshold](020-fraud-model-and-threshold.md) | 6 | Accepted |
| 021 | [Serving the model in a scorer service that fails open](021-scorer-service.md) | 6 | Accepted |
| 022 | [Categorizing merchant descriptions with sentence embeddings](022-merchant-embeddings.md) | 6 | Accepted |
| 023 | [The LLM assistant as a small tool use loop with recorded mode](023-assistant-agent.md) | 7 | Accepted |
| 024 | [Keeping model written SQL safe](024-assistant-sql-safety.md) | 7 | Accepted |
| 025 | [Evaluating the assistant by execution accuracy](025-assistant-eval.md) | 7 | Accepted |
| 026 | [The analyst portal: Vite, one origin, and GraphQL for the queue](026-web-portal.md) | 8 | Accepted |
| 027 | [Terraform layout, environments, and testing without an account](027-terraform-layout.md) | 9 | Accepted |
| 028 | [Cloud security: one KMS key, narrow roles, and written exceptions](028-cloud-security.md) | 9 | Accepted |
| 029 | [Deploy pipeline: OIDC, one plan per approval, dev before prod](029-deploy-pipeline.md) | 9 | Accepted |
| 030 | [Measuring review queue changes with a replay simulation](030-dmaic-queue-study.md) | 10 | Accepted |
