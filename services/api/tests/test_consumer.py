"""Unit tests for consumer retry and dead letter logic, with fakes for Kafka and Postgres."""

import json

import psycopg
import pytest
from spendguard_api import consumer
from spendguard_api.config import Settings

from .conftest import FakePublisher
from .test_validation import VALID_TXN

SETTINGS = Settings(jwt_secret="x" * 20, consumer_max_retries=3)


class FakeMessage:
    """Mimics the few methods of confluent_kafka.Message we use."""

    def __init__(self, value: bytes, key: bytes = b"crd_00001_1", headers=None):
        self._value, self._key, self._headers = value, key, headers

    def headers(self):
        return self._headers

    def value(self):
        return self._value

    def key(self):
        return self._key

    def topic(self):
        return "transactions.raw"

    def partition(self):
        return 0

    def offset(self):
        return 7


def msg_for(payload) -> FakeMessage:
    return FakeMessage(json.dumps(payload).encode())


def test_parse_event_accepts_valid_payload():
    event = consumer.parse_event(json.dumps(VALID_TXN).encode())
    assert event["card_id"] == "crd_00001_1"
    assert isinstance(event["transaction_id"], str)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"{not json", "invalid_json"),
        (b"[1, 2]", "invalid_json"),
        (b"\xff\xfe", "invalid_json"),
        (json.dumps({**VALID_TXN, "amount": "-3"}).encode(), "validation_error"),
    ],
)
def test_parse_event_rejects_bad_payloads(raw, reason):
    with pytest.raises(consumer.PermanentError, match=reason):
        consumer.parse_event(raw)


def test_with_retries_recovers_from_transient_errors():
    calls, sleeps = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise psycopg.OperationalError("connection lost")
        return True

    assert consumer.with_retries(flaky, max_retries=5, sleep=sleeps.append) is True
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]  # exponential backoff


def test_with_retries_gives_up_after_max_attempts():
    sleeps = []

    def always_down():
        raise psycopg.OperationalError("db down")

    with pytest.raises(consumer.PermanentError, match="retries_exhausted"):
        consumer.with_retries(always_down, max_retries=3, sleep=sleeps.append)
    assert sleeps == [0.5, 1.0]  # no sleep after the last attempt


def test_with_retries_does_not_retry_other_errors():
    calls = []

    def bug():
        calls.append(1)
        raise KeyError("oops")

    with pytest.raises(KeyError):
        consumer.with_retries(bug, max_retries=5, sleep=lambda s: None)
    assert len(calls) == 1


def test_bad_message_goes_to_dead_letter_topic():
    pub = FakePublisher()
    outcome = consumer.handle_message(
        FakeMessage(b"garbage"), db=None, publisher=pub, settings=SETTINGS
    )
    assert outcome == "dead_lettered"
    topic, key, payload = pub.events[0]
    assert topic == "transactions.dlq"
    assert key == "crd_00001_1"
    assert payload["error"].startswith("invalid_json")
    assert payload["original"] == "garbage"
    assert payload["source_offset"] == 7


def test_exhausted_retries_go_to_dead_letter_topic(monkeypatch):
    def db_down(db, event, score=None):
        raise psycopg.OperationalError("db down")

    monkeypatch.setattr(consumer, "write_event", db_down)
    pub = FakePublisher()
    outcome = consumer.handle_message(msg_for(VALID_TXN), None, pub, SETTINGS, sleep=lambda s: None)
    assert outcome == "dead_lettered"
    assert "retries_exhausted" in pub.events[0][2]["error"]


@pytest.mark.parametrize(("is_new", "expected"), [(True, "written"), (False, "duplicate")])
def test_successful_write_outcomes(monkeypatch, is_new, expected):
    monkeypatch.setattr(consumer, "write_event", lambda db, event, score=None: is_new)
    pub = FakePublisher()
    assert consumer.handle_message(msg_for(VALID_TXN), None, pub, SETTINGS) == expected
    assert pub.events == []  # nothing dead lettered


def metric(name: str, labels: dict | None = None) -> float:
    from prometheus_client import REGISTRY

    return REGISTRY.get_sample_value(name, labels or {}) or 0.0


def test_outcomes_and_retries_are_counted(monkeypatch):
    calls = []

    def flaky(db, event, score=None):
        calls.append(1)
        if len(calls) == 1:
            raise psycopg.OperationalError("blip")
        return True

    monkeypatch.setattr(consumer, "write_event", flaky)
    written = metric("spendguard_consumer_messages_total", {"outcome": "written"})
    retries = metric("spendguard_consumer_retries_total")
    consumer.handle_message(
        msg_for(VALID_TXN), None, FakePublisher(), SETTINGS, sleep=lambda s: None
    )
    assert metric("spendguard_consumer_messages_total", {"outcome": "written"}) == written + 1
    assert metric("spendguard_consumer_retries_total") == retries + 1
    assert metric("spendguard_consumer_last_message_timestamp_seconds") > 0


def test_request_id_from_kafka_header_is_logged():
    import io
    import logging

    from spendguard_api.jsonlog import JsonFormatter

    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(JsonFormatter("consumer"))
    logger = logging.getLogger("consumer")
    logger.addHandler(handler)
    try:
        msg = FakeMessage(b"garbage", headers=[("request_id", b"req-123")])
        consumer.handle_message(msg, None, FakePublisher(), SETTINGS)
    finally:
        logger.removeHandler(handler)
    line = json.loads(buf.getvalue().splitlines()[-1])
    assert line["request_id"] == "req-123"  # same id the API logged
    assert line["offset"] == 7
    assert line["level"] == "error"
    assert line["service"] == "consumer"


def test_message_request_id_falls_back_to_new_id():
    assert consumer.message_request_id(FakeMessage(b"x", headers=[("request_id", b"abc")])) == "abc"
    assert len(consumer.message_request_id(FakeMessage(b"x"))) == 16


def test_score_is_fetched_once_and_passed_to_the_write(monkeypatch):
    """The consumer scores before the retry loop and writes the score columns."""
    scored, writes = [], []

    def fake_score(event, request_id=None):
        scored.append(event["transaction_id"])
        return {"score": 0.91, "is_alert": True, "model_version": "test-v1",
                "reasons": [{"feature": "card_txns_10m"}]}  # fmt: skip

    def flaky(db, event, score=None):
        writes.append(score)
        if len(writes) == 1:
            raise psycopg.OperationalError("blip")
        return True

    monkeypatch.setattr(consumer, "score_event", fake_score)
    monkeypatch.setattr(consumer, "write_event", flaky)
    outcome = consumer.handle_message(
        msg_for(VALID_TXN), None, FakePublisher(), SETTINGS, sleep=lambda s: None
    )
    assert outcome == "written"
    assert len(scored) == 1  # not again on the retry
    assert writes[1]["fraud_score"] == 0.91
    assert writes[1]["model_alert"] is True
    assert writes[1]["score_reasons"] == ["card_txns_10m"]
