"""Unit tests for request validation. No database needed."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from spendguard_api.schemas import CardIn, TransactionFilter, TransactionIn, UserIn, UserPatch

from .conftest import auth

VALID_TXN = {
    "card_id": "crd_00001_1",
    "user_id": "usr_00001",
    "merchant_id": "mer_00001",
    "amount": "42.50",
    "category": "grocery",
    "country": "US",
    "device": "ios_app",
    "occurred_at": "2026-11-01T12:00:00Z",
}


def fields_in_error(exc: ValidationError) -> set[str]:
    return {".".join(str(p) for p in e["loc"]) for e in exc.errors()}


def test_valid_transaction_gets_defaults():
    txn = TransactionIn.model_validate(VALID_TXN)
    assert txn.amount == Decimal("42.50")
    assert txn.currency == "USD"
    assert txn.txn_type == "purchase"
    assert txn.transaction_id is not None  # generated when the client sends none
    assert txn.occurred_at == datetime(2026, 11, 1, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("change", "bad_field"),
    [
        ({"amount": "-5"}, "amount"),
        ({"amount": "0"}, "amount"),
        ({"amount": "10.999"}, "amount"),  # more than 2 decimal places
        ({"amount": "1000000"}, "amount"),
        ({"category": "pets"}, "category"),
        ({"country": "usa"}, "country"),
        ({"device": "fax"}, "device"),
        ({"currency": "us"}, "currency"),
        ({"card_id": "bad id!"}, "card_id"),
        ({"occurred_at": "2026-11-01T12:00:00"}, "occurred_at"),  # no timezone
        ({"occurred_at": "not a date"}, "occurred_at"),
        ({"transaction_id": "123"}, "transaction_id"),
        ({"ammount": "5"}, "ammount"),  # typo: unknown fields are rejected
    ],
)
def test_invalid_transaction_fields(change, bad_field):
    with pytest.raises(ValidationError) as info:
        TransactionIn.model_validate({**VALID_TXN, **change})
    assert bad_field in fields_in_error(info.value)


def test_missing_required_fields_are_all_reported():
    with pytest.raises(ValidationError) as info:
        TransactionIn.model_validate({"amount": "5"})
    assert {"card_id", "user_id", "merchant_id", "category", "occurred_at"} <= fields_in_error(
        info.value
    )


def test_refund_requires_original_transaction():
    with pytest.raises(ValidationError, match="refund needs original_transaction_id"):
        TransactionIn.model_validate({**VALID_TXN, "txn_type": "refund"})


def test_purchase_must_not_reference_original():
    with pytest.raises(ValidationError, match="only refunds"):
        TransactionIn.model_validate(
            {**VALID_TXN, "original_transaction_id": "6f1c1a52-1111-4c6e-9b5a-0d6f1c1a5211"}
        )


def test_valid_refund():
    txn = TransactionIn.model_validate(
        {
            **VALID_TXN,
            "txn_type": "refund",
            "original_transaction_id": "6f1c1a52-1111-4c6e-9b5a-0d6f1c1a5211",
        }
    )
    assert txn.to_event()["original_transaction_id"] == "6f1c1a52-1111-4c6e-9b5a-0d6f1c1a5211"


def test_event_is_json_safe():
    event = TransactionIn.model_validate(VALID_TXN).to_event()
    assert event["amount"] == "42.50"  # string, not float
    assert isinstance(event["transaction_id"], str)


def test_card_number_must_pass_luhn():
    base = {"card_id": "c1", "user_id": "u1", "card_type": "credit", "issued_at": "2026-01-01"}
    CardIn.model_validate({**base, "card_number": "4111111111111111"})
    with pytest.raises(ValidationError, match="Luhn"):
        CardIn.model_validate({**base, "card_number": "4111111111111112"})
    with pytest.raises(ValidationError):
        CardIn.model_validate({**base, "card_number": "4111"})


def test_email_is_checked_and_lowercased():
    base = {"user_id": "u1", "full_name": "A B", "home_country": "US", "signup_date": "2026-01-01"}
    assert UserIn.model_validate({**base, "email": "Ann@Example.com"}).email == "ann@example.com"
    with pytest.raises(ValidationError):
        UserIn.model_validate({**base, "email": "not-an-email"})
    with pytest.raises(ValidationError):
        UserPatch.model_validate({"email": "nope"})


def test_filter_rejects_inverted_ranges():
    with pytest.raises(ValidationError, match="min_amount"):
        TransactionFilter.model_validate({"min_amount": "10", "max_amount": "5"})
    with pytest.raises(ValidationError, match="start"):
        TransactionFilter.model_validate(
            {"start": "2026-11-02T00:00:00Z", "end": "2026-11-01T00:00:00Z"}
        )


def test_filter_caps_page_size():
    with pytest.raises(ValidationError):
        TransactionFilter.model_validate({"limit": "5000"})


# ---------- the same rules through HTTP ----------


def test_http_validation_error_shape(unit_client):
    resp = unit_client.post(
        "/transactions", json={**VALID_TXN, "amount": "-1"}, headers=auth("admin")
    )
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["error"] == "validation_error"
    assert body["details"][0]["field"] == "amount"
    assert "greater than 0" in body["details"][0]["message"]


def test_http_rejects_non_json_body(unit_client):
    resp = unit_client.post("/transactions", data="hello", headers=auth("admin"))
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "invalid_json"


def test_http_rejects_bad_query_string(unit_client):
    resp = unit_client.get("/transactions?limit=abc", headers=auth("analyst"))
    assert resp.status_code == 400
    assert resp.get_json()["details"][0]["field"] == "limit"


def test_http_unknown_route_is_json_404(unit_client):
    resp = unit_client.get("/nope")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not_found"
