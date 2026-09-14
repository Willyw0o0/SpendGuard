"""Unit tests for the review queue rules."""

from spendguard_api.rules import review_reasons


def txn(**kw):
    base = {"amount": "50.00", "category": "grocery", "country": "US", "txn_type": "purchase"}
    return {**base, **kw}


def test_normal_purchase_needs_no_review():
    assert review_reasons(txn(), "US") == []


def test_each_rule():
    assert review_reasons(txn(amount="1000.00"), "US") == ["large_amount"]
    assert review_reasons(txn(category="crypto"), "US") == ["high_risk_category"]
    assert review_reasons(txn(country="NG"), "US") == ["foreign_country"]


def test_rules_stack():
    reasons = review_reasons(txn(amount="2500.00", category="gift_cards", country="JP"), "US")
    assert reasons == ["large_amount", "high_risk_category", "foreign_country"]


def test_refunds_never_queue():
    assert review_reasons(txn(amount="5000.00", txn_type="refund"), "US") == []


def test_unknown_home_country_skips_country_rule():
    assert review_reasons(txn(country="FR"), None) == []
