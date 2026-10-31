"""Backfill tests: valid rows load once, bad rows are counted, reruns add nothing."""

import json
import uuid

import pytest
from spendguard_api.backfill import backfill

from .test_api_db import seeded, txn  # noqa: F401  (seeded is a fixture)

pytestmark = pytest.mark.db


def lines(*events) -> list[str]:
    base = {"currency": "USD", "txn_type": "purchase", "original_transaction_id": None}
    return [json.dumps({**base, **e}) for e in events]


def test_backfill_inserts_once_and_rejects_bad_rows(seeded, db_settings, conn):  # noqa: F811
    good = [
        txn(),
        txn(amount="900.00", label={"is_fraud": True, "fraud_pattern": "round_amount_testing"}),
    ]
    unknown_card = txn(card_id="crd_missing")
    not_json = "{oops"
    rows = lines(*good, unknown_card) + [not_json, ""]

    first = backfill(db_settings.dsn, rows)
    assert first == {"inserted": 2, "duplicate": 0, "rejected": 2}

    again = backfill(db_settings.dsn, rows)  # rerun: nothing new
    assert again == {"inserted": 0, "duplicate": 2, "rejected": 2}

    ids = [g["transaction_id"] for g in good]
    rows = conn.execute(
        "SELECT transaction_id::text, fraud_score FROM transactions WHERE transaction_id = ANY(%s::uuid[])",
        (ids,),
    ).fetchall()
    assert len(rows) == 2
    assert all(r["fraud_score"] is None for r in rows)  # history is never scored
    label = conn.execute(
        "SELECT fraud_pattern FROM fraud_labels WHERE transaction_id = %s", (ids[1],)
    ).fetchone()
    assert label["fraud_pattern"] == "round_amount_testing"


def test_backfill_applies_the_review_rules(seeded, db_settings, conn):  # noqa: F811
    big = txn(transaction_id=str(uuid.uuid4()), amount="4999.00", country="BR")
    backfill(db_settings.dsn, lines(big))
    row = conn.execute(
        "SELECT review_status, review_reasons FROM transactions WHERE transaction_id = %s",
        (big["transaction_id"],),
    ).fetchone()
    assert row["review_status"] == "pending"
    assert "large_amount" in row["review_reasons"]
