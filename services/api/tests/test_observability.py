"""Request ids, access logs, metrics, and JSON log format for the API."""

import io
import json
import logging

import pytest
from spendguard_api import jsonlog

from .conftest import auth


@pytest.fixture
def log_lines():
    """Capture JSON log lines written by the api.access and spendguard loggers."""
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(jsonlog.JsonFormatter("api"))
    root = logging.getLogger()
    root.addHandler(handler)
    old_level = root.level
    root.setLevel(logging.INFO)
    yield lambda: [json.loads(line) for line in buf.getvalue().splitlines()]
    root.removeHandler(handler)
    root.setLevel(old_level)


def test_request_id_is_created_and_returned(unit_client):
    resp = unit_client.get("/auth/me")
    assert len(resp.headers["X-Request-ID"]) == 16


def test_caller_request_id_is_kept(unit_client):
    resp = unit_client.get("/auth/me", headers={"X-Request-ID": "trace-abc"})
    assert resp.headers["X-Request-ID"] == "trace-abc"


def test_access_log_is_json_with_request_id_and_user(unit_client, log_lines):
    unit_client.get("/auth/me", headers={**auth("analyst"), "X-Request-ID": "trace-xyz"})
    access = [x for x in log_lines() if x["logger"] == "api.access"][-1]
    assert access["request_id"] == "trace-xyz"
    assert access["user"] == "analyst"
    assert access["status"] == 200
    assert access["endpoint"] == "/auth/me"
    assert access["duration_ms"] >= 0


def test_metrics_use_route_patterns_not_raw_ids(unit_client):
    # An analyst may not update users, so this fails with 403 before any query.
    unit_client.patch("/users/usr_does_not_exist", json={}, headers=auth("analyst"))
    body = unit_client.get("/metrics").get_data(as_text=True)
    assert 'endpoint="/users/<user_id>"' in body
    assert "usr_does_not_exist" not in body
    assert "spendguard_api_request_duration_seconds_bucket" in body


def test_metrics_endpoint_is_not_timed(unit_client):
    unit_client.get("/metrics")
    body = unit_client.get("/metrics").get_data(as_text=True)
    assert 'endpoint="/metrics"' not in body


def test_log_context_is_scoped():
    fmt = jsonlog.JsonFormatter("test")
    rec = logging.LogRecord("x", logging.INFO, "", 0, "hello %s", ("world",), None)
    with jsonlog.log_context(run_id="r1"):
        inside = json.loads(fmt.format(rec))
    outside = json.loads(fmt.format(rec))
    assert inside["run_id"] == "r1"
    assert inside["msg"] == "hello world"
    assert "run_id" not in outside


def test_extra_fields_and_errors_are_included():
    fmt = jsonlog.JsonFormatter("test")
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        rec = logging.LogRecord("x", logging.ERROR, "", 0, "failed", (), sys.exc_info())
    rec.rows = 5
    line = json.loads(fmt.format(rec))
    assert line["rows"] == 5
    assert "ValueError: boom" in line["error"]
    assert line["ts"].endswith("Z")
    assert line["level"] == "error"
