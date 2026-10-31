"""Synthetic transactions with a clear fraud signal, for fast training tests."""

import numpy as np
import pandas as pd
import pytest


@pytest.fixture(scope="session")
def synthetic_txns() -> pd.DataFrame:
    """Sept 1 to Oct 31 2026: 40 users, about 4,900 purchases, 3% fraud.

    Fraud here is a burst of high risk purchases on one card within minutes,
    so velocity and category features separate it well.
    """
    rng = np.random.default_rng(7)
    start = pd.Timestamp("2026-09-01", tz="UTC")
    rows, i = [], 0
    for day in range(61):
        for user in range(40):
            for _ in range(rng.poisson(2)):
                i += 1
                rows.append({
                    "transaction_id": f"n{i:06d}", "card_id": f"c{user}", "user_id": f"u{user}",
                    "occurred_at": start + pd.Timedelta(days=day, minutes=float(rng.uniform(0, 1440))),
                    "amount": float(rng.lognormal(3.5, 0.6)), "category": str(rng.choice(["grocery", "gas", "restaurants"])),
                    "country": "US", "home_country": "US", "device": "ios_app", "txn_type": "purchase",
                    "is_fraud": False, "fraud_pattern": None, "is_rule_flagged": bool(rng.random() < 0.04),
                })  # fmt: skip
        if rng.random() < 0.8:  # a fraud burst most days
            user = int(rng.integers(40))
            t = start + pd.Timedelta(days=day, hours=float(rng.uniform(0, 23)))
            for _ in range(int(rng.integers(4, 8))):
                i += 1
                t += pd.Timedelta(seconds=float(rng.uniform(10, 60)))
                rows.append({
                    "transaction_id": f"f{i:06d}", "card_id": f"c{user}", "user_id": f"u{user}",
                    "occurred_at": t, "amount": float(rng.uniform(100, 400)), "category": "gift_cards",
                    "country": "US", "home_country": "US", "device": "web_desktop", "txn_type": "purchase",
                    "is_fraud": True, "fraud_pattern": "velocity_burst", "is_rule_flagged": True,
                })  # fmt: skip
    return pd.DataFrame(rows).sort_values("occurred_at", ignore_index=True)
