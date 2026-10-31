"""Stream consumer: reads transactions.raw and writes to Postgres.

Delivery guarantee: at least once.
- Offsets are committed only after the row is written (or the event is sent
  to the dead letter topic). A crash before commit means the event is read
  again, and the idempotent insert (ON CONFLICT DO NOTHING) drops the repeat.

Error handling
- Transient errors (database down, connection lost): retry with exponential
  backoff, up to CONSUMER_MAX_RETRIES attempts.
- Permanent errors (bad JSON, failed validation, unknown card): retrying will
  never help, so the event goes to the dead letter topic (DLQ) at once with
  the error reason. Someone can inspect, fix, and replay it later.
- If retries run out, the event also goes to the DLQ, so one bad event never
  blocks the partition forever.

Fraud score (Phase 6)
- Before writing a purchase, the consumer asks the scorer service for a
  fraud score (see scoring.py). If the scorer is down, the purchase is
  written without a score (fail open).

Observability
- Prometheus metrics on CONSUMER_METRICS_PORT (default 9101): messages by
  outcome, retries, processing time, and the time of the last message.
- Each log line carries the message offset, the transaction id, and the
  request_id the API put in the Kafka headers, so one transaction can be
  traced from the API call to the database write.

Run: python -m spendguard_api.consumer
"""

from __future__ import annotations

import json
import logging
import os
import signal
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from prometheus_client import Counter, Gauge, Histogram, start_http_server
from pydantic import ValidationError

from . import repository as repo
from .config import Settings
from .db import Database
from .errors import validation_details
from .jsonlog import log_context, new_id, setup_logging
from .rules import review_reasons
from .schemas import TransactionIn
from .scoring import score_columns, score_event

log = logging.getLogger("consumer")

HEARTBEAT = Path("/tmp/consumer-heartbeat")  # noqa: S108 (container-local health file)

# Metrics live here, not in observability.py, because the consumer is a
# separate process with its own /metrics server.
MESSAGES = Counter(
    "spendguard_consumer_messages_total",
    "Stream messages handled, by outcome: written, duplicate, dead_lettered.",
    ["outcome"],
)
# Create every outcome series at 0, so increase() and rate() work from the
# first scrape instead of only after the first dead letter.
for _outcome in ("written", "duplicate", "dead_lettered"):
    MESSAGES.labels(_outcome)
RETRIES = Counter(
    "spendguard_consumer_retries_total", "Transient database errors that were retried."
)
PROCESS_SECONDS = Histogram(
    "spendguard_consumer_process_seconds",
    "Time to handle one message, including retries.",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 5.0),
)
LAST_MESSAGE = Gauge(
    "spendguard_consumer_last_message_timestamp_seconds",
    "Unix time of the last message handled. Alert when it stops moving and the topic has data.",
)


class PermanentError(Exception):
    """An event that will never succeed, no matter how often we retry."""


# Database errors worth retrying: connection problems and timeouts.
TRANSIENT_ERRORS = (psycopg.OperationalError, psycopg.errors.SerializationFailure)
# Database errors caused by the data itself.
PERMANENT_DB_ERRORS = (psycopg.errors.IntegrityError, psycopg.errors.DataError)


def parse_event(raw: bytes) -> dict:
    """Decode and validate one event. Raise PermanentError if it is malformed."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PermanentError(f"invalid_json: {exc}") from exc
    if not isinstance(data, dict):
        raise PermanentError("invalid_json: event must be a JSON object")
    try:
        txn = TransactionIn.model_validate(data)
    except ValidationError as exc:
        fields = ", ".join(f"{d['field']}: {d['message']}" for d in validation_details(exc))
        raise PermanentError(f"validation_error: {fields}") from exc
    event = txn.model_dump()
    event["transaction_id"] = str(txn.transaction_id)
    if txn.original_transaction_id:
        event["original_transaction_id"] = str(txn.original_transaction_id)
    return event


def write_event(db: Database, event: dict, score: dict | None = None) -> bool:
    """Insert one event in a single database transaction. True if new."""
    try:
        with db.connection() as conn:
            owner = repo.card_owner(conn, event["card_id"])
            home = owner["home_country"] if owner else None
            return repo.insert_transaction(conn, event, review_reasons(event, home), score)
    except PERMANENT_DB_ERRORS as exc:
        raise PermanentError(f"db_rejected: {exc.diag.message_primary}") from exc


def with_retries(
    func: Callable[[], bool],
    max_retries: int,
    base_delay: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Call func, retrying transient errors with exponential backoff (0.5s, 1s, 2s, ...)."""
    for attempt in range(1, max_retries + 1):
        try:
            return func()
        except TRANSIENT_ERRORS as exc:
            if attempt == max_retries:
                raise PermanentError(f"retries_exhausted: {exc}") from exc
            delay = base_delay * 2 ** (attempt - 1)
            RETRIES.inc()
            log.warning(
                "transient error (attempt %s/%s), retry in %.1fs: %s",
                attempt,
                max_retries,
                delay,
                exc,
            )
            sleep(delay)
    raise AssertionError("unreachable")


def dead_letter(publisher, settings: Settings, msg, reason: str) -> None:
    """Send the original event plus the failure reason to the DLQ topic."""
    raw = msg.value() or b""
    payload = {
        "error": reason,
        "failed_at": datetime.now(UTC).isoformat(),
        "source_topic": msg.topic(),
        "source_partition": msg.partition(),
        "source_offset": msg.offset(),
        "original": raw.decode("utf-8", errors="replace"),
    }
    key = (msg.key() or b"unknown").decode("utf-8", errors="replace")
    publisher.publish(settings.dlq_topic, key, payload, headers={"error": reason.split(":")[0]})


def message_request_id(msg) -> str:
    """The API's request id from the Kafka headers, or a new id if missing."""
    for key, value in msg.headers() or []:
        if key == "request_id" and value:
            return value.decode("utf-8", errors="replace")
    return new_id()


def handle_message(msg, db: Database, publisher, settings: Settings, sleep=time.sleep) -> str:
    """Process one message. Return 'written', 'duplicate', or 'dead_lettered'."""
    started = time.perf_counter()
    request_id = message_request_id(msg)
    with log_context(request_id=request_id, offset=msg.offset()):
        try:
            event = parse_event(msg.value())
            # Score once, before the retry loop. The score only reads history,
            # so a database retry does not need a new one.
            score = score_columns(score_event(event, request_id))
            is_new = with_retries(
                lambda: write_event(db, event, score), settings.consumer_max_retries, sleep=sleep
            )
            outcome = "written" if is_new else "duplicate"
            log.debug(outcome, extra={"transaction_id": event["transaction_id"]})
        except PermanentError as exc:
            log.error("sending to DLQ: %s", exc)
            dead_letter(publisher, settings, msg, str(exc))
            outcome = "dead_lettered"
    MESSAGES.labels(outcome).inc()
    PROCESS_SECONDS.observe(time.perf_counter() - started)
    LAST_MESSAGE.set_to_current_time()
    return outcome


def run() -> None:  # pragma: no cover (exercised by the integration test)
    from confluent_kafka import Consumer, KafkaError

    from .events import EventPublisher

    setup_logging("consumer")
    settings = Settings()
    start_http_server(int(os.environ.get("CONSUMER_METRICS_PORT", "9101")))
    db = Database(settings.dsn, max_size=2)
    publisher = EventPublisher(settings.brokers, client_id="spendguard-consumer")
    consumer = Consumer(
        {
            "bootstrap.servers": settings.brokers,
            "group.id": "spendguard-postgres-writer",
            "auto.offset.reset": "earliest",
            # We commit by hand after each write. See the module docstring.
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([settings.topic])

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    counts = {"written": 0, "duplicate": 0, "dead_lettered": 0}
    log.info("consuming %s", settings.topic)
    while running:
        HEARTBEAT.touch()
        msg = consumer.poll(1.0)
        if msg is None:
            continue
        if msg.error():
            if msg.error().code() != KafkaError._PARTITION_EOF:
                log.error("consumer error: %s", msg.error())
            continue
        outcome = handle_message(msg, db, publisher, settings)
        counts[outcome] += 1
        consumer.commit(message=msg, asynchronous=False)
        if sum(counts.values()) % 100 == 0:
            log.info("progress", extra=counts)

    log.info("shutting down", extra=counts)
    consumer.close()
    db.close()


if __name__ == "__main__":
    run()
