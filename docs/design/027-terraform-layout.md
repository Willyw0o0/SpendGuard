# 027: Terraform layout, environments, and testing without an account

**Status:** Accepted, 2026-12-01

## Problem

The serverless ingest (design 011) needs infrastructure as code for S3, Lambda, Step Functions, Glue, IAM, and SQS or Kinesis, in dev and prod. The rules: no AWS account, no spend, no apply. The code still has to be checked, not just written.

## Options

1. **Layout:** one flat folder; a folder per environment with copied code; or one root module with child modules and a variable file per environment.
2. **State:** local files; S3 with a DynamoDB lock table; S3 with the S3 lock file (Terraform 1.10+).
3. **Queue:** SQS or Kinesis.
4. **Checks without an account:** `fmt` and `validate` only; LocalStack (Glue and Scheduler need the paid edition); `terraform test` with a mocked AWS provider (Terraform 1.7+).

## Decision

- **One root module, four child modules** (`kms`, `data_lake`, `alerts`, `ingest`) and `envs/dev.tfvars` and `envs/prod.tfvars`. dev and prod run the same code, so they cannot drift. Only values differ, and a pytest checks both files set the same variables.
- **State in S3 with `use_lockfile`**, one key per environment. A small `bootstrap/` folder creates the state bucket and the GitHub deploy roles once, with local state.
- **SQS, not Kinesis.** The cloud path is batch (extract every 15 minutes), so there is no stream to carry. Kinesis would bill per shard hour for nothing. SQS holds failures: every alert, plus failed asynchronous Lambda runs with their original event, for 14 days, with a dead letter queue behind it.
- **The state machine JSON stays in `pipelines/aws`** and Terraform fills its four placeholders with `templatefile`. The Python graph tests and Terraform read the same file.
- **Checks:** `fmt`, `validate`, 15 `terraform test` runs with a mocked provider, and checkov (design 028). The tests check behaviour, not syntax: no wildcard IAM actions, the Lambda can only touch `raw/` and `state/`, Glue can only write `curated/`, the state machine has no unfilled placeholders, prod keeps data and runs every 15 minutes. A mutation check (adding `s3:*` to a policy) made the IAM test fail as expected.

## Tradeoffs

- Mocked tests prove the configuration says what we mean. They cannot prove AWS accepts it (a missing permission only shows on a real apply). The first real deploy goes to dev for that reason.
- The test files use `command = apply` against the mock, because some values (ARNs inside policies) are unknown during a plan. Nothing is created, but the word needs explaining.
- Running Glue on every 15 minute extract is the main cost (about $250 a month in prod). If cost matters more than curated freshness, run Glue hourly from a second schedule and keep the extract at 15 minutes.
- The provider lock file was written in a sandbox that could not reach the Terraform registry. It holds the signed checksums for every platform, so `terraform init` verifies the download on any machine.
