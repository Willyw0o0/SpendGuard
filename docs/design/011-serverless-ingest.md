# 011: Serverless ingest on AWS

**Status:** Accepted, 2026-12-01

## Problem

The brief asks for an AWS serverless version of one ingestion step. It must work without an AWS account during development, and reuse the local logic instead of a second copy.

## Options

1. **AWS DMS** (Database Migration Service) from RDS to S3. Managed CDC, but always on and billed hourly.
2. **Lambda + Step Functions + Glue.** Pay per run. Lambda extracts, Glue dedupes, Step Functions coordinates.
3. **Glue only** with a JDBC connection. Simpler graph, but Glue starts slowly and costs more per small run.

## Decision

Option 2, in `pipelines/aws`.

- **Lambda** `lambda_extract/handler.py` reuses `spendguard_loader` (same table specs and extract SQL). It keeps the watermark in S3, writes changed rows as JSON Lines to `raw/<table>/load_date=.../`, and moves the watermark only after the data file is written.
- **Step Functions** `step_functions/ingest.asl.json` runs the Lambda for all tables in parallel (Map, 5 at a time), retries with backoff, then runs the Glue job with `.sync` so it waits. Any failure goes to an SNS alert.
- **Glue** `glue/dedupe_raw_job.py` keeps the newest version of each key and writes Parquet to `curated/`. Duplicate files from retries are harmless.
- **Tests run locally:** moto fakes S3 for the Lambda, the state machine is checked as a graph (every Next exists, every task retries, failures notify), and the Glue logic runs on local Spark when pyspark is installed.

## Tradeoffs

- **Gain:** Near zero cost when idle. Same watermark logic as local, so one design to explain.
- **Cost:** Lambda has a 15 minute limit and holds a batch in memory. Fine for incremental batches, not for a first load of a huge table.
- **Cost:** Not run against real AWS yet. Phase 9 Terraform defines the resources. Deploy steps are in `pipelines/aws/README.md`.
- **Revisit when:** batches outgrow Lambda memory. Then extract with Glue or DMS directly.
