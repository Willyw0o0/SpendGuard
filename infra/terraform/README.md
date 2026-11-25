# infra/terraform: SpendGuard on AWS

Terraform for the serverless ingest in `pipelines/aws`. Nothing here has been applied. Every check below runs without an AWS account.

```
EventBridge Scheduler (rate per env)
  -> Step Functions  spendguard-<env>-ingest
       Map, 5 at a time: Lambda spendguard-<env>-extract   -> s3://spendguard-<env>-lake-<account>/raw/
       Glue job spendguard-<env>-dedupe-raw (.sync)        -> .../curated/ (Parquet)
       on failure: SNS spendguard-<env>-alerts -> email (optional) and SQS spendguard-<env>-failures
CloudWatch alarms: run failed, Lambda errors, no successful run in an hour -> SNS
KMS key alias/spendguard-<env> encrypts the bucket, secrets, logs, Lambda env, SNS, and Glue output
```

## Layout

| Path | What it holds |
| --- | --- |
| `versions.tf`, `providers.tf` | Terraform and AWS provider versions, S3 backend, default tags |
| `variables.tf`, `envs/*.tfvars` | Every setting that differs between dev and prod |
| `envs/*.backend.hcl` | Where each environment keeps its state (one file per env, S3 lock file) |
| `main.tf`, `outputs.tf` | Wires the modules together |
| `modules/kms` | One customer managed key per environment |
| `modules/data_lake` | The S3 bucket: private, versioned, encrypted, HTTPS only, lifecycle rules |
| `modules/alerts` | SNS topic, failure queue, and its dead letter queue |
| `modules/ingest` | Secrets, Lambda, Glue job, state machine, schedule, IAM roles (`iam.tf`), alarms (`alarms.tf`) |
| `bootstrap/` | One time setup: state bucket, GitHub OIDC provider, a deploy role per environment |
| `tests/` | `terraform test` files. AWS is mocked, so nothing is created |
| `.checkov.yaml` | Security scan settings |

## dev vs prod

| Setting | dev | prod | Why |
| --- | --- | --- | --- |
| Schedule | every hour | every 15 minutes | prod meets the 15 minute freshness requirement (NFR-1) |
| Lambda memory / timeout | 512 MB / 5 min | 1024 MB / 15 min | bigger batches in prod |
| Glue workers | 2 | 4 | |
| raw/ retention | 30 days | 400 days | a year over year comparison needs 13 months |
| Log retention | 14 days | 90 days | |
| Delete protection | bucket and secrets can be destroyed | bucket kept, secrets 30 day recovery, key 30 day window | |

Both start with the schedule off. Turn it on after the secrets have values.

## Checks (no AWS account)

```bash
make tf-check     # fmt, validate, terraform test (modules, dev, prod, bootstrap)
make tf-scan      # checkov security scan (pip install -r infra/terraform/requirements-scan.txt)
make lambda-zip   # build build/extract.zip
```

`terraform test` uses a mocked AWS provider. The test files say `command = apply`, but with a mock that only fills in fake ids and ARNs so the assertions can read the rendered IAM policies and state machine. No request reaches AWS.

Accepted scan findings are skipped next to the resource with a reason (search `checkov:skip`). `docs/design/028-cloud-security.md` explains each one.

## Deploying (steps you run yourself)

This creates billable resources. Rough estimates from published us-east-1 prices (check the AWS pricing calculator before you apply):

- Idle, per environment: about $2 a month (KMS key $1, two secrets $0.40 each, a little S3).
- Glue is the big cost: $0.44 per DPU hour. A 3 minute run on 2 workers is about $0.05. Prod at 4 workers every 15 minutes is about 96 runs a day, roughly $8 a day or $250 a month.
- Lambda and Step Functions add cents per day at these volumes.

Keep the schedule off when you are not using it. Running Glue less often than the extract (for example hourly) is the first cost lever, see docs/design/027.

1. **Bootstrap once**, with admin credentials:
   ```bash
   cd infra/terraform/bootstrap
   terraform init
   terraform apply -var="github_repository=<owner>/<repo>"
   ```
   Note the outputs `state_bucket` and `deploy_role_arns`. Keep `terraform.tfstate` from this folder somewhere safe.
2. **GitHub settings** (repository, Settings):
   - Environments: create `dev` and `prod`. Under each, add yourself as a required reviewer. For `prod`, also limit deployment branches to `main`.
   - In each environment, add the variable `AWS_DEPLOY_ROLE_ARN` with that environment's role ARN.
   - Repository variable `TF_STATE_BUCKET` with the state bucket name.
3. **First deploy:** merge to main. After CI passes, the deploy workflow builds the Lambda zip and the images, then waits for you to approve dev. Approve, read the plan in the job summary, and it applies. Prod waits for a second approval.
   - Or plan from your machine: `make tf-plan ENV=dev TF_STATE_BUCKET=<bucket>` (never applies).
4. **Fill the secrets** (names are in the `secrets_to_fill` output):
   ```bash
   aws secretsmanager put-secret-value --secret-id spendguard/dev/source-dsn \
     --secret-string 'host=<rds host> dbname=spendguard_app user=<read only user> password=<...> sslmode=require'
   aws secretsmanager put-secret-value --secret-id spendguard/dev/pii-hash-salt --secret-string '<same value as PII_HASH_SALT>'
   ```
   The Lambda must reach RDS: set `lambda_subnet_ids` and `lambda_security_group_ids` in the tfvars to private subnets with a route to the database, plus VPC endpoints or a NAT for S3 and Secrets Manager.
5. **Turn on the schedule:** set `schedule_enabled = true` in the tfvars and deploy again. Or start one run by hand:
   ```bash
   aws stepfunctions start-execution --state-machine-arn <state_machine_arn output> \
     --input '{"tables": ["users", "cards", "merchants", "transactions", "fraud_labels"]}'
   ```
6. **Tear down dev** when done: `terraform destroy -var-file=envs/dev.tfvars` (after `init` with the dev backend). Prod refuses to delete a bucket with files in it.

## Provider lock file

`.terraform.lock.hcl` pins AWS provider 6.70.0 with checksums for every platform (Linux, macOS, Windows), taken from HashiCorp's signed SHA256SUMS file. After changing the provider version, run `terraform providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64 -platform=windows_amd64`.
