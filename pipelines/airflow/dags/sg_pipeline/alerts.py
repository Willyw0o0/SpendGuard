"""Failure alerts for every DAG task.

Airflow calls on_failure(context) when a task fails after its last retry.
The alert goes to three places:
1. The task log (always).
2. The warehouse table ops.pipeline_alerts (Grafana and the Go collector read it in Phase 4).
3. A webhook, if ALERT_WEBHOOK_URL is set. Slack and Teams accept this JSON shape.
An alert must never crash the pipeline itself, so each step catches its own errors.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from datetime import UTC, datetime

from . import settings

log = logging.getLogger("spendguard.alerts")

CREATE_ALERTS_SQL = """
CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.pipeline_alerts (
    alert_id   bigserial PRIMARY KEY,
    dag_id     text NOT NULL,
    task_id    text NOT NULL,
    run_id     text,
    try_number integer,
    error      text,
    log_url    text,
    created_at timestamptz NOT NULL DEFAULT now()
)
"""


def build_alert(context: dict) -> dict:
    """Pull the useful fields out of Airflow's context dict."""
    ti = context.get("task_instance")
    error = context.get("exception")
    return {
        "dag_id": getattr(ti, "dag_id", None) or context.get("dag").dag_id,
        "task_id": getattr(ti, "task_id", "unknown"),
        "run_id": context.get("run_id"),
        "try_number": getattr(ti, "try_number", None),
        "error": str(error)[:2000] if error else "unknown error",
        "log_url": getattr(ti, "log_url", None),
        "at": datetime.now(UTC).isoformat(),
    }


def format_text(alert: dict) -> str:
    return (
        f":rotating_light: SpendGuard pipeline failure\n"
        f"DAG: {alert['dag_id']}  Task: {alert['task_id']}  Try: {alert['try_number']}\n"
        f"Run: {alert['run_id']}\nError: {alert['error']}\nLogs: {alert['log_url']}"
    )


def record_alert(alert: dict, dsn: str | None = None) -> None:
    import psycopg

    with psycopg.connect(dsn or settings.warehouse_dsn()) as conn:
        conn.execute(CREATE_ALERTS_SQL)
        conn.execute(
            """
            INSERT INTO ops.pipeline_alerts (dag_id, task_id, run_id, try_number, error, log_url)
            VALUES (%(dag_id)s, %(task_id)s, %(run_id)s, %(try_number)s, %(error)s, %(log_url)s)
            """,
            alert,
        )


def post_webhook(url: str, text: str) -> None:
    # Only http(s). urlopen would also accept file:// URLs, which a webhook never needs.
    if not url.startswith(("https://", "http://")):
        raise ValueError("ALERT_WEBHOOK_URL must start with http:// or https://")
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url,
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10):  # noqa: S310 (scheme checked above)
        pass


def on_failure(context: dict) -> None:
    alert = build_alert(context)
    log.error(format_text(alert))
    try:
        record_alert(alert)
    except Exception:
        log.exception("could not record alert in the warehouse")
    if settings.ALERT_WEBHOOK_URL:
        try:
            post_webhook(settings.ALERT_WEBHOOK_URL, format_text(alert))
        except Exception:
            log.exception("could not send alert webhook")
