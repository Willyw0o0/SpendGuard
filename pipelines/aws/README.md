# Serverless ingest on AWS

Design notes: [docs/design/011-serverless-ingest.md](../../docs/design/011-serverless-ingest.md).

```
Step Functions
  Map (5 parallel): Lambda extract per table -> s3://<bucket>/raw/<table>/load_date=.../*.jsonl
  Glue job: newest version per key            -> s3://<bucket>/curated/<table>/*.parquet
  On any failure: SNS alert
```

| File | Job |
| --- | --- |
| `lambda_extract/handler.py` | Incremental extract with an S3 watermark. Reuses `spendguard_loader`. |
| `step_functions/ingest.asl.json` | State machine. `${...}` values are filled in by Terraform. |
| `glue/dedupe_raw_job.py` | PySpark dedupe to Parquet. |
| `tests/` | moto S3 tests, state machine graph checks, Spark test |

## Test locally

```bash
python -m pytest pipelines/aws               # Lambda and state machine tests (no AWS account)
pip install pyspark==3.5.3                    # optional, needs Java 17+
PYSPARK_PYTHON=$(which python) python -m pytest pipelines/aws/tests/test_glue_job.py
```

## Deploy

Terraform in [infra/terraform](../../infra/terraform/README.md) creates all of this (bucket, Lambda, Glue job, state machine, schedule, alerts, IAM, KMS). `make lambda-zip` builds the Lambda package. The Lambda reads two secrets: the RDS connection string (`SOURCE_DSN_SECRET_ARN`) and the PII salt (`PII_SALT_SECRET_ARN`, copied into `PII_HASH_SALT` at start).
