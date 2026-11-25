"""AWS Lambda: serverless version of the ingest step for one table.

Local pipeline:  Postgres app DB -> loader -> Postgres warehouse (raw schema)
AWS pipeline:    RDS Postgres -> this Lambda -> S3 raw zone (JSON Lines)
                 -> Glue job (dedupe to latest version) -> S3 curated zone (Parquet)
                 -> Snowflake external stage / COPY INTO

Same watermark idea as pipelines/loader, with state kept in S3:
1. Read the watermark object s3://<bucket>/state/watermarks/<table>.json.
2. Extract rows with watermark < updated_at <= now - safety lag.
3. Write them to s3://<bucket>/raw/<table>/load_date=YYYY-MM-DD/<run_id>.jsonl
4. Only then move the watermark.
If the Lambda dies between steps 3 and 4, the next run extracts the same
rows again. The Glue job keeps only the latest version of each key, so the
duplicate file is harmless. That makes retries safe.

Step Functions calls this once per table, in parallel (see step_functions/).
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from spendguard_loader.loader import EPOCH, extract_sql, pii_salt
from spendguard_loader.tables import TABLES

FetchRows = Callable[[str, dict], Iterable[dict]]


def watermark_key(table: str) -> str:
    return f"state/watermarks/{table}.json"


def json_default(value):
    """JSON cannot hold datetimes or Decimals natively. Use ISO strings and exact strings."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"cannot serialize {type(value)}")


def read_watermark(s3, bucket: str, table: str) -> datetime:
    try:
        body = s3.get_object(Bucket=bucket, Key=watermark_key(table))["Body"].read()
    except s3.exceptions.NoSuchKey:
        return EPOCH
    return datetime.fromisoformat(json.loads(body)["high_watermark"])


def write_watermark(s3, bucket: str, table: str, value: datetime) -> None:
    body = json.dumps(
        {
            "table": table,
            "high_watermark": value.isoformat(),
            "updated_at": datetime.now(UTC).isoformat(),
        }
    )
    s3.put_object(
        Bucket=bucket, Key=watermark_key(table), Body=body.encode(), ContentType="application/json"
    )


def extract_to_s3(
    table: str,
    s3,
    bucket: str,
    fetch_rows: FetchRows,
    now: datetime | None = None,
    safety_lag: timedelta = timedelta(seconds=10),
) -> dict:
    """Core logic, with S3 and the database passed in so tests can fake them."""
    if table not in TABLES:
        raise ValueError(f"Unknown table: {table}")
    spec = TABLES[table]
    now = now or datetime.now(UTC)
    low = read_watermark(s3, bucket, table)
    high = now - safety_lag

    params = {"low": low, "high": high, "pii_salt": pii_salt()}
    rows = list(fetch_rows(extract_sql(spec), params))
    if not rows:
        return {"table": table, "rows": 0, "key": None, "watermark": low.isoformat()}

    run_id = uuid.uuid4().hex
    key = f"raw/{table}/load_date={now.date().isoformat()}/{run_id}.jsonl"
    body = "\n".join(json.dumps(r, default=json_default) for r in rows) + "\n"
    s3.put_object(Bucket=bucket, Key=key, Body=body.encode(), ContentType="application/x-ndjson")

    newest = max(r[spec.watermark_column] for r in rows)
    write_watermark(s3, bucket, table, newest)  # only after the data file is safely written
    return {"table": table, "rows": len(rows), "key": key, "watermark": newest.isoformat()}


def postgres_fetcher(dsn: str) -> FetchRows:  # pragma: no cover (needs RDS; logic tested via fakes)
    def fetch(sql: str, params: dict) -> Iterable[dict]:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            yield from conn.execute(sql, params)

    return fetch


def load_secrets_into_env(secrets) -> None:
    """Copy the PII salt from Secrets Manager into PII_HASH_SALT, where the
    shared loader code reads it. Terraform passes only the secret's ARN, so the
    salt never appears in the Lambda configuration or Terraform state."""
    arn = os.environ.get("PII_SALT_SECRET_ARN")
    if arn and not os.environ.get("PII_HASH_SALT"):
        os.environ["PII_HASH_SALT"] = secrets.get_secret_value(SecretId=arn)["SecretString"]


def lambda_handler(event: dict, context) -> dict:  # pragma: no cover (thin AWS wiring)
    """Entry point. Event: {"table": "transactions"}.
    Env: BUCKET, SOURCE_DSN_SECRET_ARN, PII_SALT_SECRET_ARN (all set by Terraform)."""
    import boto3

    secrets = boto3.client("secretsmanager")
    load_secrets_into_env(secrets)
    secret = secrets.get_secret_value(SecretId=os.environ["SOURCE_DSN_SECRET_ARN"])
    return extract_to_s3(
        event["table"],
        boto3.client("s3"),
        os.environ["BUCKET"],
        postgres_fetcher(secret["SecretString"]),
        safety_lag=timedelta(seconds=float(os.environ.get("SAFETY_LAG_SECONDS", "10"))),
    )
