"""Tests for the shared feature code. No database needed."""

import numpy as np
import pandas as pd
import pytest
from spendguard_ml.features import FEATURE_NAMES, HISTORY_WINDOW, compute_features

T0 = pd.Timestamp("2026-10-01 12:00", tz="UTC")


def txn(
    i,
    minutes,
    card="c1",
    user="u1",
    amount=50.0,
    category="grocery",
    country="US",
    device="ios_app",
):
    return {
        "transaction_id": f"t{i:03d}",
        "card_id": card,
        "user_id": user,
        "occurred_at": T0 + pd.Timedelta(minutes=minutes),
        "amount": amount,
        "category": category,
        "country": country,
        "home_country": "US",
        "device": device,
    }


def feats(rows) -> pd.DataFrame:
    return compute_features(pd.DataFrame(rows))


def test_one_row_per_purchase_with_every_feature():
    f = feats([txn(1, 0), txn(2, 5)])
    assert list(f.columns) == FEATURE_NAMES
    assert list(f.index) == ["t001", "t002"]
    assert not f.isna().any().any()


def test_velocity_counts_only_earlier_purchases_on_the_same_card():
    rows = [txn(i, i) for i in range(5)] + [txn(9, 3, card="c2")]
    f = feats(rows)
    assert f.loc["t000", "card_txns_10m"] == 0  # nothing before it
    assert f.loc["t004", "card_txns_10m"] == 4
    assert f.loc["t004", "card_amount_1h"] == 200.0
    assert f.loc["t009", "card_txns_10m"] == 0  # other card


def test_window_edges():
    f = feats([txn(1, 0), txn(2, 11), txn(3, 61)])
    assert f.loc["t002", "card_txns_10m"] == 0  # 11 minutes is outside 10
    assert f.loc["t002", "card_txns_1h"] == 1
    assert f.loc["t003", "card_txns_1h"] == 1  # t001 is 61 minutes back


def test_new_device_and_category():
    f = feats([txn(1, 0), txn(2, 60, device="web_desktop", category="gambling"), txn(3, 120)])
    assert f.loc["t001", "new_device"] == 1  # first ever
    assert f.loc["t002", "new_device"] == 1 and f.loc["t002", "new_category"] == 1
    assert f.loc["t003", "new_device"] == 0 and f.loc["t003", "new_category"] == 0
    assert f.loc["t002", "is_high_risk_category"] == 1


def test_impossible_travel_speed():
    f = feats(
        [txn(1, 0, country="US"), txn(2, 30, country="JP")]
    )  # New York to Tokyo in 30 minutes
    assert f.loc["t002", "speed_kmh_from_prev"] == 5000.0  # capped
    assert f.loc["t002", "is_foreign"] == 1
    assert f.loc["t002", "minutes_since_prev"] == 30
    assert f.loc["t001", "speed_kmh_from_prev"] == 0


def test_amount_flags_and_ratio():
    f = feats(
        [
            txn(1, 0, amount=50),
            txn(2, 600, amount=50),
            txn(3, 1200, amount=1000),
            txn(4, 1300, amount=1.0),
        ]
    )
    assert f.loc["t003", "is_round_amount"] == 1
    assert f.loc["t003", "amount_vs_user_avg"] == pytest.approx(20.0)
    assert f.loc["t001", "amount_vs_user_avg"] == 1.0  # no history: neutral
    assert f.loc["t004", "is_small_amount"] == 1


def test_features_never_use_the_future():
    rows = [txn(i, 7 * i, amount=10 + i) for i in range(20)]
    full = feats(rows)
    early = feats(rows[:10])
    pd.testing.assert_frame_equal(full.loc[early.index], early)


def test_training_and_serving_give_the_same_features():
    """The scorer passes 90 days of one user's history plus the new purchase.
    That must match the features the same purchase got in training."""
    rng = np.random.default_rng(1)
    rows = []
    for i in range(400):
        minutes = float(rng.uniform(0, 200 * 24 * 60))  # 200 days, longer than the window
        user = f"u{rng.integers(2)}"
        rows.append(
            # Each card belongs to one user, as in the app database.
            txn(i, minutes, card=f"{user}-c{rng.integers(2)}", user=user,
                amount=float(rng.uniform(1, 500)), country=str(rng.choice(["US", "US", "GB"])),
                device=str(rng.choice(["ios_app", "web_desktop"])), category=str(rng.choice(["grocery", "travel"])))
        )  # fmt: skip
    df = pd.DataFrame(rows)
    full = compute_features(df)
    for target in df.sample(25, random_state=3).itertuples():
        history = df[
            (df["user_id"] == target.user_id)
            & (df["occurred_at"] >= target.occurred_at - HISTORY_WINDOW)
            & (df["occurred_at"] <= target.occurred_at)
            & (df["transaction_id"] != target.transaction_id)
        ]
        serving_frame = pd.concat([history, df[df["transaction_id"] == target.transaction_id]])
        served = compute_features(serving_frame).loc[target.transaction_id]
        pd.testing.assert_series_equal(served, full.loc[target.transaction_id], check_names=False)


def test_missing_columns_fail_clearly():
    with pytest.raises(ValueError, match="home_country"):
        compute_features(pd.DataFrame([txn(1, 0)]).drop(columns="home_country"))
