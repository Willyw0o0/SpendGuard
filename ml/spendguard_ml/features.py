"""Fraud model features. One function for training and for live scoring.

compute_features() takes purchases (one row each) and returns one feature row
per purchase. Every feature uses only purchases that happened before it, in a
window of at most 90 days. Two callers use the exact same code:

- Training (ml/spendguard_ml/train.py) passes two months of warehouse data.
- The scorer (services/scorer) passes one user's last 90 days plus the new
  purchase, and keeps the last row.

Because both paths run this function on the same 90 day window, a purchase
gets the same features in training and in production. That avoids
"training/serving skew", a common reason models do worse live than in tests.
tests/test_features.py checks it.

Input columns: transaction_id, card_id, user_id, occurred_at (UTC timestamp),
amount, category, country, home_country, device. Each card belongs to one
user, so a user's history holds the full history of each of their cards.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .geo import country_km

HISTORY_WINDOW = pd.Timedelta(days=90)
HIGH_RISK_CATEGORIES = frozenset({"gift_cards", "crypto", "wire_transfer", "gambling"})
MAX_SPEED_KMH = 5000.0  # cap so one tiny time gap does not dominate

# Feature name -> plain English, used for model reasons and the model card.
FEATURES: dict[str, str] = {
    "log_amount": "purchase amount (log scale)",
    "is_round_amount": "round amount of $100 or more",
    "is_small_amount": "tiny amount of $5 or less, often a card test",
    "is_high_risk_category": "high risk category (gift cards, crypto, wire, gambling)",
    "is_foreign": "purchase outside the cardholder's home country",
    "is_night": "purchase between midnight and 6 AM UTC",
    "new_device": "device not used by this cardholder in 90 days",
    "new_category": "category not bought by this cardholder in 90 days",
    "card_txns_10m": "purchases on this card in the previous 10 minutes",
    "card_txns_1h": "purchases on this card in the previous hour",
    "card_amount_1h": "dollars spent on this card in the previous hour",
    "card_small_txns_1h": "tiny purchases on this card in the previous hour",
    "minutes_since_prev": "minutes since the card's previous purchase",
    "speed_kmh_from_prev": "travel speed needed since the card's previous purchase",
    "amount_vs_user_avg": "amount compared with the cardholder's 90 day average",
    "user_txns_90d": "cardholder purchases in the last 90 days",
}
FEATURE_NAMES = list(FEATURES)

INPUT_COLUMNS = [
    "transaction_id",
    "card_id",
    "user_id",
    "occurred_at",
    "amount",
    "category",
    "country",
    "home_country",
    "device",
]


def _prior(
    df: pd.DataFrame, keys: list[str], window: str | pd.Timedelta, values, how: str
) -> pd.Series:
    """Aggregate `values` over earlier rows of the same group inside `window`.

    closed="left" leaves out the current row and anything at the same instant,
    so a row never sees itself or the future.
    """
    tmp = df[[*keys, "occurred_at"]].assign(_v=np.asarray(values, dtype=float))
    grouped = tmp.groupby(keys, sort=False)
    rolled = getattr(grouped.rolling(window, on="occurred_at", closed="left")["_v"], how)()
    # The result comes out group by group, each group in row order, but its
    # index holds times, not row numbers. Put each value back on its row:
    # rank the groups in output order, then sort rows by (group rank, row).
    out_keys = rolled.index.droplevel(-1).unique()
    rank = pd.Series(np.arange(len(out_keys)), index=out_keys)
    row_keys = pd.MultiIndex.from_frame(tmp[keys]) if len(keys) > 1 else pd.Index(tmp[keys[0]])
    order = np.argsort(rank.reindex(row_keys).to_numpy(), kind="stable")
    if not (rolled.index.get_level_values(-1) == tmp["occurred_at"].to_numpy()[order]).all():
        raise AssertionError("rolling output is not in group order")  # should never happen
    result = pd.Series(np.empty(len(tmp)), index=df.index)
    result.iloc[order] = rolled.to_numpy()
    # An empty window gives NaN. For a count or a sum that means 0. A mean stays NaN.
    return result if how == "mean" else result.fillna(0)


def compute_features(purchases: pd.DataFrame) -> pd.DataFrame:
    """Return a frame indexed by transaction_id with one column per feature."""
    missing = set(INPUT_COLUMNS) - set(purchases.columns)
    if missing:
        raise ValueError(f"missing columns: {sorted(missing)}")
    df = purchases[INPUT_COLUMNS].copy()
    df["occurred_at"] = pd.to_datetime(df["occurred_at"], utc=True)
    # A stable order: time, then id, so ties break the same way every run.
    df = df.sort_values(["occurred_at", "transaction_id"], kind="mergesort").reset_index(drop=True)
    amount = df["amount"].astype(float)
    hour = df["occurred_at"].dt.hour

    f = pd.DataFrame(index=df.index)
    f["log_amount"] = np.log1p(amount)
    f["is_round_amount"] = ((amount >= 100) & (amount % 100 == 0)).astype(int)
    f["is_small_amount"] = (amount <= 5).astype(int)
    f["is_high_risk_category"] = df["category"].isin(HIGH_RISK_CATEGORIES).astype(int)
    f["is_foreign"] = (df["country"] != df["home_country"]).astype(int)
    f["is_night"] = (hour < 6).astype(int)

    ones = np.ones(len(df))
    f["new_device"] = (
        _prior(df, ["user_id", "device"], HISTORY_WINDOW, ones, "count") == 0
    ).astype(int)
    f["new_category"] = (
        _prior(df, ["user_id", "category"], HISTORY_WINDOW, ones, "count") == 0
    ).astype(int)

    f["card_txns_10m"] = _prior(df, ["card_id"], "10min", ones, "count")
    f["card_txns_1h"] = _prior(df, ["card_id"], "1h", ones, "count")
    f["card_amount_1h"] = _prior(df, ["card_id"], "1h", amount, "sum")
    f["card_small_txns_1h"] = _prior(df, ["card_id"], "1h", f["is_small_amount"], "sum")

    # The card's previous purchase: how long ago, and how fast you would need to
    # travel between the two countries. Ignore it if it is outside the window,
    # because the scorer only loads 90 days of history.
    prev_time = df.groupby("card_id", sort=False)["occurred_at"].shift(1)
    prev_country = df.groupby("card_id", sort=False)["country"].shift(1)
    gap = df["occurred_at"] - prev_time
    has_prev = gap.notna() & (gap < HISTORY_WINDOW)
    window_minutes = HISTORY_WINDOW.total_seconds() / 60
    minutes = (gap.dt.total_seconds() / 60).where(has_prev, window_minutes)
    f["minutes_since_prev"] = minutes
    km = pd.Series(
        [
            country_km(a, b) if ok else 0.0
            for a, b, ok in zip(prev_country, df["country"], has_prev, strict=True)
        ],
        index=df.index,
    )
    hours = (minutes / 60).clip(lower=1 / 60)  # at least one minute
    f["speed_kmh_from_prev"] = (km / hours).clip(upper=MAX_SPEED_KMH)

    user_avg = _prior(df, ["user_id"], HISTORY_WINDOW, amount, "mean")
    f["amount_vs_user_avg"] = (amount / user_avg).fillna(1.0)
    f["user_txns_90d"] = _prior(df, ["user_id"], HISTORY_WINDOW, ones, "count")

    f.index = df["transaction_id"].astype(str)
    return f[FEATURE_NAMES].fillna(0).astype(float)
