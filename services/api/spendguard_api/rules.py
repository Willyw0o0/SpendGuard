"""Simple review rules that decide which transactions go to the review queue.

These are the "before machine learning" baseline. Phase 6 adds a model score,
and the DMAIC analysis in Phase 10 compares the two.
"""

from __future__ import annotations

from decimal import Decimal

from .constants import HIGH_RISK_CATEGORIES

LARGE_AMOUNT = Decimal("1000.00")


def review_reasons(txn: dict, home_country: str | None) -> list[str]:
    """Return the list of rules this transaction trips. Empty means no review."""
    reasons = []
    if Decimal(str(txn["amount"])) >= LARGE_AMOUNT:
        reasons.append("large_amount")
    if txn["category"] in HIGH_RISK_CATEGORIES:
        reasons.append("high_risk_category")
    if home_country and txn["country"] != home_country:
        reasons.append("foreign_country")
    # Refunds move money back to the cardholder, so they never need fraud review.
    if txn.get("txn_type") == "refund":
        return []
    return reasons
