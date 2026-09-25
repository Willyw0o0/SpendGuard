"""Unit and db tests for the DAG helpers (alerts and publish). No Airflow needed."""

from __future__ import annotations

import csv
import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from sg_pipeline import alerts, publish, settings

ROOT = Path(__file__).resolve().parents[3]


def env_values() -> dict[str, str]:
    values = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k] = v
    values.update(os.environ)
    return values


def dsn(dbname: str) -> str:
    v = env_values()
    return (
        f"host={v.get('POSTGRES_HOST', 'localhost')} port={v.get('POSTGRES_PORT', '5432')} "
        f"user={v['POSTGRES_USER']} password={v['POSTGRES_PASSWORD']} dbname={dbname} connect_timeout=3"
    )


def fake_context(error="boom"):
    ti = SimpleNamespace(
        dag_id="spendguard_ingest", task_id="load_users", try_number=4, log_url="http://airflow/log"
    )
    return {
        "task_instance": ti,
        "exception": RuntimeError(error),
        "run_id": "scheduled__2026-12-01",
    }


# ---------- alerts ----------


def test_build_alert_extracts_fields():
    alert = alerts.build_alert(fake_context())
    assert alert["dag_id"] == "spendguard_ingest"
    assert alert["task_id"] == "load_users"
    assert alert["try_number"] == 4
    assert alert["error"] == "boom"


def test_alert_text_is_readable():
    text = alerts.format_text(alerts.build_alert(fake_context()))
    assert "load_users" in text and "boom" in text and "http://airflow/log" in text


def test_on_failure_never_raises(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("warehouse down")

    monkeypatch.setattr(alerts, "record_alert", broken)
    monkeypatch.setattr(alerts, "post_webhook", broken)
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", "http://example.invalid/hook")
    alerts.on_failure(fake_context())  # must not raise


def test_on_failure_posts_webhook_when_configured(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "record_alert", lambda alert: None)
    monkeypatch.setattr(alerts, "post_webhook", lambda url, text: sent.append((url, text)))
    monkeypatch.setattr(settings, "ALERT_WEBHOOK_URL", "http://hooks.local/x")
    alerts.on_failure(fake_context())
    assert sent and sent[0][0] == "http://hooks.local/x"


def test_export_rejects_unknown_mart(tmp_path):
    with pytest.raises(ValueError):
        publish.export_mart("users; drop table x", "2026-12-01", export_dir=str(tmp_path))


def test_dbt_command_uses_project_dir():
    cmd = settings.dbt_command("run --select staging")
    assert cmd.endswith(f"run --select staging --profiles-dir {settings.DBT_PROJECT_DIR}")


# ---------- database ----------


@pytest.fixture
def temp_wh():
    """A throwaway database. Dropped after the test."""
    try:
        admin = psycopg.connect(dsn(env_values()["APP_DB"]), autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable. Run `make up` first.")
    name = f"publish_test_{uuid.uuid4().hex[:8]}"
    admin.execute(f'CREATE DATABASE "{name}"')
    try:
        yield dsn(name)
    finally:
        admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        admin.close()


@pytest.mark.db
def test_alert_is_recorded_in_warehouse(temp_wh):
    alerts.record_alert(alerts.build_alert(fake_context("disk full")), dsn=temp_wh)
    with psycopg.connect(temp_wh) as conn:
        row = conn.execute("SELECT task_id, error FROM ops.pipeline_alerts").fetchone()
    assert row == ("load_users", "disk full")


@pytest.mark.db
def test_export_writes_csv_and_logs(temp_wh, tmp_path):
    with psycopg.connect(temp_wh) as conn:
        conn.execute("CREATE SCHEMA marts")
        conn.execute("CREATE TABLE marts.mart_fraud_review (date_day date, txn_count int)")
        conn.execute(
            "INSERT INTO marts.mart_fraud_review VALUES ('2026-11-01', 10), ('2026-11-02', 12)"
        )
    result = publish.export_mart(
        "mart_fraud_review", "2026-12-01", export_dir=str(tmp_path), dsn=temp_wh
    )
    assert result["rows"] == 2
    with open(result["path"]) as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["date_day", "txn_count"]
    assert rows[1] == ["2026-11-01", "10"]
    with psycopg.connect(temp_wh) as conn:
        logged = conn.execute("SELECT mart, row_count FROM ops.publish_log").fetchone()
    assert logged == ("mart_fraud_review", 2)


@pytest.mark.db
def test_empty_mart_is_not_published(temp_wh, tmp_path):
    with psycopg.connect(temp_wh) as conn:
        conn.execute("CREATE SCHEMA marts")
        conn.execute("CREATE TABLE marts.mart_spend_by_user (user_id text)")
    with pytest.raises(publish.EmptyMartError):
        publish.export_mart(
            "mart_spend_by_user", "2026-12-01", export_dir=str(tmp_path), dsn=temp_wh
        )
