"""Tests for the consumer's scorer client. No scorer needed: failures must fail open."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from spendguard_api import scoring

from .test_validation import VALID_TXN


def calls(outcome: str) -> float:
    from prometheus_client import REGISTRY

    return REGISTRY.get_sample_value("spendguard_scorer_calls_total", {"outcome": outcome}) or 0.0


@pytest.fixture
def scorer_server():
    """A tiny local HTTP server that answers like the scorer and records requests."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 (http.server naming)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body, self.headers.get("X-Request-ID")))
            answer = {"transaction_id": body["transaction_id"], "score": 0.8123, "is_alert": True,
                      "threshold": 0.43, "model_version": "test-v1",
                      "reasons": [{"feature": "card_txns_10m"}, {"feature": "is_foreign"}]}  # fmt: skip
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_purchase_is_scored(monkeypatch, scorer_server):
    url, seen = scorer_server
    monkeypatch.setenv("SCORER_URL", url)
    before = calls("scored")
    event = {**VALID_TXN, "transaction_id": "t-1", "label": {"is_fraud": True}}
    result = scoring.score_event(event, request_id="req-9")
    assert result["score"] == 0.8123
    assert calls("scored") == before + 1
    path, body, request_id = seen[0]
    assert path == "/score" and request_id == "req-9"
    assert body["amount"] == str(VALID_TXN["amount"])
    assert "label" not in body  # the scorer never sees the fraud label


def test_score_columns_maps_the_answer():
    cols = scoring.score_columns(
        {
            "score": 0.5,
            "is_alert": False,
            "model_version": "v",
            "reasons": [{"feature": "is_night"}],
        }
    )
    assert cols["fraud_score"] == 0.5 and cols["model_alert"] is False
    assert cols["score_reasons"] == ["is_night"] and cols["scored_at"] is not None
    assert set(scoring.score_columns(None).values()) == {None}
    assert set(scoring.score_columns({"score": None}).values()) == {None}


def test_refunds_and_missing_url_are_skipped(monkeypatch):
    monkeypatch.delenv("SCORER_URL", raising=False)
    before = calls("skipped")
    assert scoring.score_event(VALID_TXN) is None
    monkeypatch.setenv("SCORER_URL", "http://127.0.0.1:9")
    assert scoring.score_event({**VALID_TXN, "txn_type": "refund"}) is None
    assert calls("skipped") == before + 2


def test_scorer_down_fails_open(monkeypatch):
    monkeypatch.setenv("SCORER_URL", "http://127.0.0.1:9")  # nothing listens on port 9
    monkeypatch.setenv("SCORER_TIMEOUT_SECONDS", "0.5")
    before = calls("failed")
    assert scoring.score_event(VALID_TXN) is None
    assert calls("failed") == before + 1


def test_non_http_url_is_refused(monkeypatch):
    monkeypatch.setenv("SCORER_URL", "file:///etc/passwd")
    with pytest.raises(ValueError):
        scoring.score_event(VALID_TXN)
