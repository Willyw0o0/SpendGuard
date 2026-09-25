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

## Deploy (steps you run yourself)

Phase 9 adds Terraform for all of this. Until then, by hand with the AWS CLI:

1. Package the Lambda with the loader code and psycopg built for Lambda's Linux:
   ```bash
   mkdir -p build/lambda
   pip install "psycopg[binary]==3.2.3" --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.12 -t build/lambda
   cp -r pipelines/aws/lambda_extract pipelines/loader/spendguard_loader build/lambda/
   (cd build/lambda && zip -qr ../extract.zip .)
   ```
2. Store the RDS connection string in Secrets Manager:
   `aws secretsmanager create-secret --name spendguard/source-dsn --secret-string 'host=... dbname=spendguard_app user=... password=...'`
3. Create the S3 bucket, an IAM role for the Lambda (S3 read and write on the bucket, Secrets Manager read, VPC access to RDS), and the function with handler `lambda_extract.handler.lambda_handler` and env `BUCKET`, `SOURCE_DSN_SECRET_ARN`.
4. Upload `glue/dedupe_raw_job.py` to S3 and create a Glue 4.0 job pointing at it.
5. Create an SNS topic for alerts.
6. Replace the four `${...}` values in `ingest.asl.json` and create the state machine.
7. Start an execution with input `{"tables": ["users", "cards", "merchants", "transactions", "fraud_labels"]}`.

This costs money on a real account. Delete the resources when done.
