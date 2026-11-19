"""Tests for the consumer's scorer client. No scorer needed: failures must fail open."""

import pytest
from spendguard_api import scoring

from .test_validation import VALID_TXN


def calls(outcome: str) -> float:
    from prometheus_client import REGISTRY

    return REGISTRY.get_sample_value("spendguard_scorer_calls_total", {"outcome": outcome}) or 0.0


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


def test_explain_does_not_count_as_a_consumer_call(monkeypatch, scorer_server):
    url, seen = scorer_server
    monkeypatch.setenv("SCORER_URL", url)
    before = calls("scored")
    result = scoring.explain({**VALID_TXN, "transaction_id": "t-2", "txn_type": "purchase"})
    assert result["threshold"] == 0.43 and seen
    assert calls("scored") == before


def test_explain_returns_none_when_down_or_refund(monkeypatch):
    monkeypatch.setenv("SCORER_URL", "http://127.0.0.1:9")
    assert scoring.explain({**VALID_TXN, "transaction_id": "t-3", "txn_type": "purchase"}) is None
    assert scoring.explain({**VALID_TXN, "transaction_id": "t-4", "txn_type": "refund"}) is None
