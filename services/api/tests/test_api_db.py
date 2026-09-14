"""API tests against a real Postgres (fresh database per run). Kafka is faked.

Run `make up` first. These skip when Postgres is not reachable.
"""

import time
import uuid

import pytest
from spendguard_api import repository as repo
from spendguard_api.auth import hash_password
from spendguard_api.rules import review_reasons

from .conftest import auth

pytestmark = pytest.mark.db

USER = {
    "user_id": "usr_t1",
    "full_name": "Test Person",
    "email": "test.person@example.com",
    "home_country": "US",
    "signup_date": "2025-01-01",
}
CARD = {
    "card_id": "crd_t1",
    "user_id": "usr_t1",
    "card_number": "4000000000000002",
    "card_type": "credit",
    "issued_at": "2025-01-02",
}
MERCHANT = {
    "merchant_id": "mer_t1",
    "name": "Fresh Mart",
    "description": "SQ *FRESH MART #12 AUSTIN TX",
    "category": "grocery",
    "mcc": "5411",
    "country": "US",
}


def txn(**kw):
    base = {
        "transaction_id": str(uuid.uuid4()),
        "card_id": "crd_t1",
        "user_id": "usr_t1",
        "merchant_id": "mer_t1",
        "amount": "25.00",
        "category": "grocery",
        "country": "US",
        "device": "ios_app",
        "occurred_at": "2026-11-01T12:00:00+00:00",
    }
    return {**base, **kw}


@pytest.fixture
def seeded(client):
    """Create the reference rows once per test database (409 on later calls is fine)."""
    for path, row in [("/users", USER), ("/merchants", MERCHANT), ("/cards", CARD)]:
        resp = client.post(path, json=row, headers=auth("admin"))
        assert resp.status_code in (201, 409), resp.get_json()
    return client


def store(conn, event: dict, home="US") -> bool:
    """Write a transaction the way the consumer does."""
    event = {"currency": "USD", "txn_type": "purchase", "original_transaction_id": None, **event}
    return repo.insert_transaction(conn, event, review_reasons(event, home))


# ---------- login ----------


def test_login_success_and_failure(client, conn):
    repo.upsert_account(conn, "ann", hash_password("pw-123"), "analyst")
    conn.commit()
    ok = client.post("/auth/login", json={"username": "ann", "password": "pw-123"})
    assert ok.status_code == 200
    token = ok.get_json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.get_json() == {"username": "ann", "role": "analyst"}

    bad = client.post("/auth/login", json={"username": "ann", "password": "nope"})
    assert bad.status_code == 401
    unknown = client.post("/auth/login", json={"username": "ghost", "password": "x"})
    assert unknown.status_code == 401
    # Same message for both, so attackers cannot tell which usernames exist.
    assert bad.get_json() == unknown.get_json()


# ---------- reference data ----------


def test_create_and_read_reference_data(seeded):
    card = seeded.get("/cards/crd_t1", headers=auth("analyst")).get_json()
    assert card["card_last4"] == "0002"
    assert "card_number" not in card  # full number never leaves the database
    merchant = seeded.get("/merchants/mer_t1", headers=auth("analyst")).get_json()
    assert merchant["category"] == "grocery"


def test_duplicate_is_409(seeded):
    resp = seeded.post("/users", json=USER, headers=auth("admin"))
    assert resp.status_code == 409


def test_card_for_unknown_user_is_422(seeded):
    resp = seeded.post(
        "/cards",
        json={
            **CARD,
            "card_id": "crd_x",
            "user_id": "usr_ghost",
            "card_number": "4111111111111111",
        },
        headers=auth("admin"),
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"] == "invalid_reference"


def test_analyst_sees_masked_email_admin_sees_full(seeded):
    analyst = seeded.get("/users/usr_t1", headers=auth("analyst")).get_json()
    admin = seeded.get("/users/usr_t1", headers=auth("admin")).get_json()
    assert analyst["email"] == "t****@example.com"
    assert admin["email"] == "test.person@example.com"


def test_patch_updates_and_bumps_updated_at(seeded):
    before = seeded.get("/users/usr_t1", headers=auth("admin")).get_json()
    time.sleep(0.01)
    resp = seeded.patch("/users/usr_t1", json={"full_name": "New Name"}, headers=auth("admin"))
    after = resp.get_json()
    assert after["full_name"] == "New Name"
    # The trigger moved updated_at. Phase 2 incremental loads depend on this.
    assert after["updated_at"] > before["updated_at"]


def test_block_card(seeded):
    resp = seeded.patch("/cards/crd_t1", json={"status": "blocked"}, headers=auth("admin"))
    assert resp.get_json()["status"] == "blocked"
    seeded.patch("/cards/crd_t1", json={"status": "active"}, headers=auth("admin"))


def test_missing_records_are_404(seeded):
    assert seeded.get("/users/usr_none", headers=auth("analyst")).status_code == 404
    assert seeded.get(f"/transactions/{uuid.uuid4()}", headers=auth("analyst")).status_code == 404


# ---------- transactions ----------


def test_post_transaction_publishes_to_stream(seeded, publisher):
    body = txn()
    resp = seeded.post("/transactions", json=body, headers=auth("admin"))
    assert resp.status_code == 202
    assert resp.get_json() == {"transaction_id": body["transaction_id"], "status": "accepted"}
    topic, key, value = publisher.events[-1]
    assert (topic, key) == ("transactions.raw", "crd_t1")
    assert value["amount"] == "25.00"


def test_post_transaction_with_unknown_references(seeded, publisher):
    resp = seeded.post(
        "/transactions", json=txn(card_id="crd_none", merchant_id="mer_none"), headers=auth("admin")
    )
    assert resp.status_code == 422
    fields = {d["field"] for d in resp.get_json()["details"]}
    assert fields == {"card_id", "merchant_id"}
    assert publisher.events == []  # nothing reached the stream


def test_post_transaction_card_of_other_user(seeded):
    resp = seeded.post("/transactions", json=txn(user_id="usr_other"), headers=auth("admin"))
    assert resp.status_code == 422
    assert resp.get_json()["details"][0]["field"] == "user_id"


def test_insert_is_idempotent(seeded, conn):
    event = txn(label={"is_fraud": True, "fraud_pattern": "velocity_burst"})
    assert store(conn, event) is True
    assert store(conn, event) is False  # second delivery is ignored
    conn.commit()
    n = conn.execute(
        "SELECT count(*) AS n FROM transactions WHERE transaction_id = %s",
        (event["transaction_id"],),
    ).fetchone()["n"]
    assert n == 1
    label = conn.execute(
        "SELECT * FROM fraud_labels WHERE transaction_id = %s", (event["transaction_id"],)
    ).fetchone()
    assert label["fraud_pattern"] == "velocity_burst"


def test_resending_existing_transaction_is_409(seeded, conn):
    event = txn()
    store(conn, event)
    conn.commit()
    resp = seeded.post("/transactions", json=event, headers=auth("admin"))
    assert resp.status_code == 409


def test_rules_put_risky_transactions_in_queue(seeded, conn):
    risky = txn(amount="1500.00", category="crypto", country="NG")
    store(conn, risky)
    conn.commit()
    row = seeded.get(f"/transactions/{risky['transaction_id']}", headers=auth("analyst")).get_json()
    assert row["review_status"] == "pending"
    assert row["review_reasons"] == ["large_amount", "high_risk_category", "foreign_country"]
    assert row["queued_at"] is not None


def test_list_filters_and_pagination(seeded, conn):
    for amount in ["5.00", "50.00", "500.00"]:
        store(conn, txn(amount=amount, merchant_id="mer_t1"))
    conn.commit()
    resp = seeded.get(
        "/transactions?card_id=crd_t1&min_amount=40&max_amount=600&limit=1", headers=auth("analyst")
    )
    page = resp.get_json()
    assert page["limit"] == 1 and len(page["items"]) == 1
    assert page["total"] >= 2
    assert all(40 <= float(t["amount"]) <= 600 for t in page["items"])


def test_review_flow(seeded, conn):
    event = txn(amount="2000.00")
    store(conn, event)
    conn.commit()
    resp = seeded.post(
        f"/transactions/{event['transaction_id']}/review",
        json={"decision": "flag", "note": "customer confirmed fraud"},
        headers=auth("analyst"),
    )
    row = resp.get_json()
    assert row["review_status"] == "flagged"
    assert row["reviewed_by"] == "analyst"
    assert row["reviewed_at"] is not None


# ---------- GraphQL ----------


def test_graphql_nested_query(seeded, conn):
    event = txn(amount="77.00")
    store(conn, event)
    conn.commit()
    query = """
      query ($id: UUID!) {
        transaction(transactionId: $id) {
          amount
          merchant { name category }
          card { cardLast4 }
          user { email }
        }
      }
    """
    resp = seeded.post(
        "/graphql",
        json={"query": query, "variables": {"id": event["transaction_id"]}},
        headers=auth("analyst"),
    )
    data = resp.get_json()["data"]["transaction"]
    assert data["amount"] == "77.00"
    assert data["merchant"] == {"name": "Fresh Mart", "category": "grocery"}
    assert data["card"] == {"cardLast4": "0002"}
    assert data["user"]["email"] == "t****@example.com"  # masked for analysts here too


def test_graphql_filter_and_mutation(seeded, conn):
    event = txn(amount="3000.00")
    store(conn, event)
    conn.commit()
    listing = seeded.post(
        "/graphql",
        json={
            "query": '{ transactions(filter: {reviewStatus: "pending", minAmount: "2500"}, limit: 5) { total items { transactionId reviewReasons } } }'
        },
        headers=auth("analyst"),
    ).get_json()["data"]["transactions"]
    assert listing["total"] >= 1
    ids = [t["transactionId"] for t in listing["items"]]
    assert event["transaction_id"] in ids

    mutation = 'mutation ($id: UUID!) { reviewTransaction(transactionId: $id, decision: "approve") { reviewStatus reviewedBy } }'
    result = seeded.post(
        "/graphql",
        json={"query": mutation, "variables": {"id": event["transaction_id"]}},
        headers=auth("analyst"),
    ).get_json()
    assert result["data"]["reviewTransaction"] == {
        "reviewStatus": "approved",
        "reviewedBy": "analyst",
    }


def test_graphql_validation_errors_surface(seeded):
    resp = seeded.post(
        "/graphql",
        json={"query": "{ transactions(limit: 9999) { total } }"},
        headers=auth("analyst"),
    )
    body = resp.get_json()
    assert body["errors"] and "limit" in body["errors"][0]["message"]
