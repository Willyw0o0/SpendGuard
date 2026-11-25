"""Tests for the serverless extract Lambda, using moto's in-memory S3."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import boto3
import pytest
from lambda_extract.handler import extract_to_s3, load_secrets_into_env, read_watermark
from moto import mock_aws

BUCKET = "spendguard-test"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def no_localstack(monkeypatch):
    """moto must intercept boto3 calls. AWS_ENDPOINT_URL from .env would send them to LocalStack."""
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)


def t(minutes_ago: int) -> datetime:
    return NOW - timedelta(minutes=minutes_ago)


class FakeSource:
    """Stands in for Postgres: applies the same watermark window the SQL would."""

    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def __call__(self, sql, params):
        self.queries.append((sql, params))
        return [r for r in self.rows if params["low"] < r["updated_at"] <= params["high"]]


def txn(tid: str, minutes_ago: int, status: str = "none") -> dict:
    return {
        "transaction_id": tid,
        "amount": Decimal("12.50"),
        "review_status": status,
        "occurred_at": t(minutes_ago),
        "updated_at": t(minutes_ago),
    }


@pytest.fixture
def s3():
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield client


def read_jsonl(s3, key):
    body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()
    return [json.loads(line) for line in body.splitlines()]


def test_first_run_extracts_all_rows_and_sets_watermark(s3):
    source = FakeSource([txn("a", 30), txn("b", 20)])
    result = extract_to_s3("transactions", s3, BUCKET, source, now=NOW)
    assert result["rows"] == 2
    assert result["key"].startswith("raw/transactions/load_date=2026-12-01/")
    rows = read_jsonl(s3, result["key"])
    assert [r["transaction_id"] for r in rows] == ["a", "b"]
    assert rows[0]["amount"] == "12.50"  # exact money, not a float
    assert read_watermark(s3, BUCKET, "transactions") == t(20)


def test_second_run_only_takes_new_rows(s3):
    source = FakeSource([txn("a", 30)])
    extract_to_s3("transactions", s3, BUCKET, source, now=NOW)
    source.rows.append(txn("b", 5))
    result = extract_to_s3("transactions", s3, BUCKET, source, now=NOW)
    assert result["rows"] == 1
    assert read_jsonl(s3, result["key"])[0]["transaction_id"] == "b"


def test_no_new_rows_writes_nothing(s3):
    source = FakeSource([txn("a", 30)])
    extract_to_s3("transactions", s3, BUCKET, source, now=NOW)
    result = extract_to_s3("transactions", s3, BUCKET, source, now=NOW)
    assert result == {
        "table": "transactions",
        "rows": 0,
        "key": None,
        "watermark": t(30).isoformat(),
    }
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET, Prefix="raw/")["Contents"]]
    assert len(keys) == 1


def test_safety_lag_holds_back_very_recent_rows(s3):
    source = FakeSource([txn("old", 30), txn("fresh", 0)])
    result = extract_to_s3(
        "transactions", s3, BUCKET, source, now=NOW, safety_lag=timedelta(minutes=1)
    )
    assert result["rows"] == 1
    assert source.queries[0][1]["high"] == NOW - timedelta(minutes=1)


def test_watermark_does_not_move_if_upload_fails(s3, monkeypatch):
    source = FakeSource([txn("a", 30)])
    real_put = s3.put_object

    def failing_put(**kwargs):
        if kwargs["Key"].startswith("raw/"):
            raise RuntimeError("S3 unavailable")
        return real_put(**kwargs)

    monkeypatch.setattr(s3, "put_object", failing_put)
    with pytest.raises(RuntimeError):
        extract_to_s3("transactions", s3, BUCKET, source, now=NOW)
    monkeypatch.setattr(s3, "put_object", real_put)
    # The retry starts from the beginning, so no row is skipped.
    assert extract_to_s3("transactions", s3, BUCKET, source, now=NOW)["rows"] == 1


def test_uses_the_loader_extract_sql(s3):
    source = FakeSource([])
    extract_to_s3("fraud_labels", s3, BUCKET, source, now=NOW)
    sql = source.queries[0][0]
    assert sql.startswith("SELECT transaction_id::text AS transaction_id")
    assert "FROM fraud_labels" in sql


def test_unknown_table(s3):
    with pytest.raises(ValueError):
        extract_to_s3("secrets", s3, BUCKET, FakeSource([]), now=NOW)


class FakeSecrets:
    def __init__(self):
        self.asked = []

    def get_secret_value(self, SecretId):  # noqa: N803 (boto3 argument name)
        self.asked.append(SecretId)
        return {"SecretString": "salt-from-secrets-manager"}


def test_pii_salt_comes_from_secrets_manager(monkeypatch):
    monkeypatch.delenv("PII_HASH_SALT", raising=False)
    monkeypatch.setenv("PII_SALT_SECRET_ARN", "arn:aws:secretsmanager:us-east-1:1:secret:salt")
    secrets = FakeSecrets()
    load_secrets_into_env(secrets)
    assert os.environ["PII_HASH_SALT"] == "salt-from-secrets-manager"
    assert secrets.asked == ["arn:aws:secretsmanager:us-east-1:1:secret:salt"]


def test_existing_salt_is_kept(monkeypatch):
    monkeypatch.setenv("PII_HASH_SALT", "local-salt-123")
    monkeypatch.setenv("PII_SALT_SECRET_ARN", "arn:x")
    secrets = FakeSecrets()
    load_secrets_into_env(secrets)
    assert secrets.asked == []
