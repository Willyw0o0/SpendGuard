"""End to end: generator -> API -> Redpanda -> consumer -> Postgres, plus the DLQ path.

Needs the core stack: `make up`. Skips when the API is not reachable.
"""

from __future__ import annotations

import json
import time
import uuid

import psycopg
import pytest
import requests
from spendguard_generator.client import ApiClient
from spendguard_generator.generator import TransactionGenerator

from .conftest import ENV, admin_dsn
from .test_validation import VALID_TXN

pytestmark = pytest.mark.integration

API = ENV.get("API_URL", "http://localhost:8000")
BROKERS = ENV.get("REDPANDA_BROKERS", "localhost:19092")


@pytest.fixture(scope="module")
def stack():
    try:
        requests.get(f"{API}/health", timeout=2).raise_for_status()
    except requests.RequestException:
        pytest.skip("API not reachable. Run `make up` first.")


@pytest.fixture(scope="module")
def generator():
    return TransactionGenerator(
        seed=int(ENV["GENERATOR_SEED"]), n_users=int(ENV["GENERATOR_USERS"])
    )


@pytest.fixture(scope="module")
def api(stack, generator):
    client = ApiClient(API, ENV["ADMIN_USERNAME"], ENV["ADMIN_PASSWORD"])
    # Seeding is idempotent: existing rows come back as 409 and are skipped.
    for path, rows in [
        ("/merchants", [m.to_api() for m in generator.merchants]),
        ("/users", [u.to_api() for u in generator.users]),
        ("/cards", [c.to_api() for c in generator.cards]),
    ]:
        for row in rows:
            client.post(path, row)
    return client


def wait_for(check, timeout: float = 30, interval: float = 0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(interval)
    return check()


def fresh_ids(events: list[dict]) -> list[dict]:
    """Give events new ids so the test can run again on the same database.

    Refunds whose purchase is not in this batch are dropped. Pointing them at a
    made up id would leave orphan refunds that fail the warehouse data tests.
    """
    mapping = {e["transaction_id"]: str(uuid.uuid4()) for e in events}
    out = []
    for e in events:
        original = e["original_transaction_id"]
        if original and original not in mapping:
            continue
        e = {**e, "transaction_id": mapping[e["transaction_id"]]}
        if original:
            e["original_transaction_id"] = mapping[original]
        out.append(e)
    return out


def test_generator_events_reach_postgres(api, generator):
    events = fresh_ids(list(generator.transactions(60)))
    for e in events:
        api.post("/transactions", e)
    ids = [e["transaction_id"] for e in events]

    with psycopg.connect(admin_dsn(ENV["APP_DB"]), autocommit=True) as conn:

        def all_written():
            n = conn.execute(
                "SELECT count(*) FROM transactions WHERE transaction_id = ANY(%s::uuid[])", (ids,)
            ).fetchone()[0]
            return n == len(ids)

        assert wait_for(all_written), "consumer did not write every event in time"
        labels = conn.execute(
            "SELECT count(*) FROM fraud_labels WHERE transaction_id = ANY(%s::uuid[])", (ids,)
        ).fetchone()[0]
        assert labels == len(ids)
        amounts = dict(
            conn.execute(
                "SELECT transaction_id::text, amount::text FROM transactions WHERE transaction_id = ANY(%s::uuid[])",
                (ids,),
            ).fetchall()
        )
    assert amounts == {e["transaction_id"]: e["amount"] for e in events}


def test_bad_events_land_in_dead_letter_topic(stack):
    from confluent_kafka import Consumer, Producer

    run = uuid.uuid4().hex[:8]
    bad = {
        f"badjson-{run}": b"{this is not json",
        # Valid shape, but the card does not exist: Postgres rejects the foreign key.
        f"badcard-{run}": json.dumps(
            {**VALID_TXN, "transaction_id": str(uuid.uuid4()), "card_id": f"crd_missing_{run}"}
        ).encode(),
    }
    producer = Producer({"bootstrap.servers": BROKERS})
    for key, value in bad.items():
        producer.produce(ENV["TRANSACTIONS_TOPIC"], key=key.encode(), value=value)
    assert producer.flush(10) == 0

    consumer = Consumer(
        {
            "bootstrap.servers": BROKERS,
            "group.id": f"dlq-test-{run}",
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe([ENV["DEAD_LETTER_TOPIC"]])
    found: dict[str, dict] = {}
    deadline = time.monotonic() + 40
    try:
        while time.monotonic() < deadline and len(found) < len(bad):
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            key = msg.key().decode()
            if key in bad:
                found[key] = json.loads(msg.value())
    finally:
        consumer.close()

    assert set(found) == set(bad), "not every bad event reached the DLQ"
    assert found[f"badjson-{run}"]["error"].startswith("invalid_json")
    assert found[f"badcard-{run}"]["error"].startswith("db_rejected")
    assert found[f"badjson-{run}"]["original"] == "{this is not json"
