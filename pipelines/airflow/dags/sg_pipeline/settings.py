"""Paths and connection settings for the DAGs, read from environment variables."""

from __future__ import annotations

import os
from datetime import timedelta

DBT_PROJECT_DIR = os.environ.get("DBT_PROJECT_DIR", "/opt/spendguard/dbt")
DBT_BIN = os.environ.get("DBT_BIN", "/opt/dbt-venv/bin/dbt")
EXPORT_DIR = os.environ.get("EXPORT_DIR", "/opt/airflow/exports")
ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL", "")

# Tables to load, in no particular order: the warehouse has no foreign keys,
# so they can load in parallel.
LOAD_TABLES = ["users", "cards", "merchants", "transactions", "fraud_labels"]

# Marts the publish DAG exports for downstream consumers.
PUBLISH_MARTS = [
    "mart_spend_by_category",
    "mart_spend_by_user",
    "mart_merchant_risk",
    "mart_fraud_review",
]

DEFAULT_ARGS = {
    "owner": "data-platform",
    "retries": 3,
    "retry_delay": timedelta(seconds=30),
    # 30s, 60s, 120s... so a brief outage gets time to recover.
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=10),
    "execution_timeout": timedelta(minutes=20),
}


def warehouse_dsn() -> str:
    env = os.environ.get
    return (
        f"host={env('POSTGRES_HOST', 'postgres')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('WAREHOUSE_DB', 'spendguard_wh')} user={env('POSTGRES_USER', 'spendguard')} "
        f"password={env('POSTGRES_PASSWORD', '')}"
    )


def dbt_command(args: str) -> str:
    """Shell command that runs dbt in its own venv against the project."""
    return f"cd {DBT_PROJECT_DIR} && {DBT_BIN} {args} --profiles-dir {DBT_PROJECT_DIR}"
