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

Run: python -m spendguard_api.consumer
"""

from __future__ import annotations

import json
import logging
import signal
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from pydantic import ValidationError

from . import repository as repo
from .config import Settings
from .db import Database
from .errors import validation_details
from .rules import review_reasons
from .schemas import TransactionIn

log = logging.getLogger("consumer")

HEARTBEAT = Path("/tmp/consumer-heartbeat")  # noqa: S108 (container-local health file)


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


def write_event(db: Database, event: dict) -> bool:
    """Insert one event in a single database transaction. True if new."""
    try:
        with db.connection() as conn:
            owner = repo.card_owner(conn, event["card_id"])
            home = owner["home_country"] if owner else None
            return repo.insert_transaction(conn, event, review_reasons(event, home))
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


def handle_message(msg, db: Database, publisher, settings: Settings, sleep=time.sleep) -> str:
    """Process one message. Return 'written', 'duplicate', or 'dead_lettered'."""
    try:
        event = parse_event(msg.value())
        is_new = with_retries(
            lambda: write_event(db, event), settings.consumer_max_retries, sleep=sleep
        )
        return "written" if is_new else "duplicate"
    except PermanentError as exc:
        log.error("sending to DLQ (offset %s): %s", msg.offset(), exc)
        dead_letter(publisher, settings, msg, str(exc))
        return "dead_lettered"


def run() -> None:  # pragma: no cover (exercised by the integration test)
    from confluent_kafka import Consumer, KafkaError

    from .events import EventPublisher

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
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
            log.info("progress %s", counts)

    log.info("shutting down %s", counts)
    consumer.close()
    db.close()


if __name__ == "__main__":
    run()
