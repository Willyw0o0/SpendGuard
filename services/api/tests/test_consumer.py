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

    def __init__(self, value: bytes, key: bytes = b"crd_00001_1"):
        self._value, self._key = value, key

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
    def db_down(db, event):
        raise psycopg.OperationalError("db down")

    monkeypatch.setattr(consumer, "write_event", db_down)
    pub = FakePublisher()
    outcome = consumer.handle_message(msg_for(VALID_TXN), None, pub, SETTINGS, sleep=lambda s: None)
    assert outcome == "dead_lettered"
    assert "retries_exhausted" in pub.events[0][2]["error"]


@pytest.mark.parametrize(("is_new", "expected"), [(True, "written"), (False, "duplicate")])
def test_successful_write_outcomes(monkeypatch, is_new, expected):
    monkeypatch.setattr(consumer, "write_event", lambda db, event: is_new)
    pub = FakePublisher()
    assert consumer.handle_message(msg_for(VALID_TXN), None, pub, SETTINGS) == expected
    assert pub.events == []  # nothing dead lettered
