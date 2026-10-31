"""Unit tests for the synthetic transaction generator."""

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from spendguard_generator.generator import (
    FRAUD_PATTERNS,
    TransactionGenerator,
    is_luhn_valid,
    luhn_check_digit,
)
from spendguard_generator.geo import haversine_km
from spendguard_generator.reference import COUNTRIES, HIGH_RISK_CATEGORIES

REQUIRED_FIELDS = {
    "transaction_id",
    "merchant_id",
    "amount",
    "category",
    "occurred_at",
    "card_id",
    "user_id",
    "country",
    "device",
}


@pytest.fixture(scope="module")
def gen():
    return TransactionGenerator(seed=7, n_users=200, fraud_share=0.03)


@pytest.fixture(scope="module")
def events(gen):
    return list(gen.transactions(15000))


def by_pattern(events, pattern):
    return [e for e in events if e["label"]["fraud_pattern"] == pattern]


# ---------- determinism ----------


def test_same_seed_gives_identical_output():
    a = TransactionGenerator(seed=123, n_users=50)
    b = TransactionGenerator(seed=123, n_users=50)
    assert [u.to_api() for u in a.users] == [u.to_api() for u in b.users]
    assert [c.to_api() for c in a.cards] == [c.to_api() for c in b.cards]
    assert list(a.transactions(500)) == list(b.transactions(500))


def test_different_seed_gives_different_output():
    a = list(TransactionGenerator(seed=1, n_users=50).transactions(100))
    b = list(TransactionGenerator(seed=2, n_users=50).transactions(100))
    assert a != b


def test_new_start_time_gives_new_transactions_for_same_users():
    a = TransactionGenerator(seed=5, n_users=50)
    b = TransactionGenerator(seed=5, n_users=50, start=datetime(2026, 12, 1, tzinfo=UTC))
    assert [c.to_api() for c in a.cards] == [c.to_api() for c in b.cards]
    ids_a = {e["transaction_id"] for e in a.transactions(200)}
    ids_b = {e["transaction_id"] for e in b.transactions(200)}
    assert not ids_a & ids_b


def test_rejects_bad_fraud_share():
    with pytest.raises(ValueError):
        TransactionGenerator(fraud_share=0.9)


# ---------- shape ----------


def test_every_event_has_required_fields(events):
    for e in events:
        assert REQUIRED_FIELDS <= e.keys()
        assert Decimal(e["amount"]) > 0
        assert Decimal(e["amount"]).as_tuple().exponent == -2  # always cents


def test_events_come_out_in_time_order(events):
    times = [datetime.fromisoformat(e["occurred_at"]) for e in events]
    assert times == sorted(times)


def test_ids_are_unique(events):
    ids = [e["transaction_id"] for e in events]
    assert len(ids) == len(set(ids))


def test_card_numbers_pass_luhn_and_use_test_bin(gen):
    for card in gen.cards:
        assert len(card.card_number) == 16
        assert card.card_number.startswith("400000")
        assert is_luhn_valid(card.card_number)


def test_luhn_known_value():
    # 4111 1111 1111 1111 is the classic Visa test number.
    assert luhn_check_digit("411111111111111") == "1"
    assert not is_luhn_valid("4111111111111112")


def test_references_point_to_real_entities(gen, events):
    users = {u.user_id for u in gen.users}
    cards = {c.card_id: c.user_id for c in gen.cards}
    merchants = {m.merchant_id: m for m in gen.merchants}
    for e in events:
        assert e["user_id"] in users
        assert cards[e["card_id"]] == e["user_id"]  # card belongs to the user
        m = merchants[e["merchant_id"]]
        assert (m.category, m.country) == (e["category"], e["country"])


# ---------- fraud share and patterns ----------


def test_fraud_share_is_close_to_target(events):
    share = sum(e["label"]["is_fraud"] for e in events) / len(events)
    assert 0.025 <= share <= 0.035


def test_all_four_patterns_appear(events):
    seen = {e["label"]["fraud_pattern"] for e in events if e["label"]["is_fraud"]}
    assert seen == set(FRAUD_PATTERNS)


def test_velocity_burst_is_many_events_in_minutes(events):
    per_card = defaultdict(list)
    for e in by_pattern(events, "velocity_burst"):
        per_card[e["card_id"]].append(datetime.fromisoformat(e["occurred_at"]))
    # The busiest burst on any card: at least 6 events within 15 minutes.
    best = 0
    for times in per_card.values():
        times.sort()
        for i, t in enumerate(times):
            best = max(best, sum(1 for u in times[i:] if u - t <= timedelta(minutes=15)))
    assert best >= 6


def test_impossible_travel_is_far_and_fast(gen, events):
    for e in by_pattern(events, "impossible_travel"):
        home = gen.user(e["user_id"]).home_country
        assert haversine_km(COUNTRIES[home], COUNTRIES[e["country"]]) > 5000
    # Each fraud event follows a same-card event in another country within 3 hours.
    by_card = defaultdict(list)
    for e in events:
        by_card[e["card_id"]].append(e)
    checked = 0
    for e in by_pattern(events, "impossible_travel"):
        t = datetime.fromisoformat(e["occurred_at"])
        prior = [
            p
            for p in by_card[e["card_id"]]
            if p["country"] != e["country"]
            and timedelta(0) < t - datetime.fromisoformat(p["occurred_at"]) <= timedelta(hours=3)
        ]
        checked += bool(prior)
    assert checked >= 0.9 * len(by_pattern(events, "impossible_travel"))


def test_unusual_category_is_high_risk_at_night(gen, events):
    rows = by_pattern(events, "unusual_category")
    assert rows
    for e in rows:
        assert e["category"] in HIGH_RISK_CATEGORIES
        assert e["category"] not in gen.user(e["user_id"]).favorite_categories
        assert 1 <= datetime.fromisoformat(e["occurred_at"]).hour <= 6


def test_round_amount_testing_has_small_tests_then_round_big(events):
    rows = by_pattern(events, "round_amount_testing")
    small = [e for e in rows if Decimal(e["amount"]) <= 5]
    big = [e for e in rows if Decimal(e["amount"]) >= 500]
    assert small and big
    assert len(small) + len(big) == len(rows)
    for e in big:
        assert Decimal(e["amount"]) % 100 == 0


def test_legit_events_include_decoys(events):
    """Normal data must contain events that look risky, or the model learns a shortcut."""
    legit = [e for e in events if not e["label"]["is_fraud"]]
    assert any(e["country"] != "US" for e in legit)  # real travel
    assert any(Decimal(e["amount"]) % 10 == 0 for e in legit)  # round bills


# ---------- refunds ----------


def test_refunds_link_to_an_earlier_purchase_and_never_exceed_it(events):
    by_id = {e["transaction_id"]: e for e in events}
    refunds = [e for e in events if e["txn_type"] == "refund"]
    assert refunds
    for r in refunds:
        original = by_id[r["original_transaction_id"]]
        assert original["txn_type"] == "purchase"
        assert original["card_id"] == r["card_id"]
        assert original["occurred_at"] < r["occurred_at"]
        assert Decimal(r["amount"]) <= Decimal(original["amount"])


def test_start_without_timezone_means_utc():
    from datetime import UTC, datetime

    from spendguard_generator.__main__ import parse_start

    assert parse_start("2026-11-10") == datetime(2026, 11, 10, tzinfo=UTC)
    assert parse_start("2026-11-10T05:00:00+00:00").tzinfo is not None


def test_history_ends_right_before_the_live_start(tmp_path):
    """The history file covers the days before --start, in order, with no overlap."""
    from spendguard_generator.__main__ import main

    out = tmp_path / "history.jsonl"
    main(["--users", "20", "--start", "2026-11-01T00:00:00+00:00", "history", "--days", "3", "--out", str(out)])  # fmt: skip
    times = [
        datetime.fromisoformat(json.loads(line)["occurred_at"])
        for line in out.read_text().splitlines()
    ]
    end = datetime(2026, 11, 1, tzinfo=UTC)
    assert times and times == sorted(times)
    assert times[0] >= end - timedelta(days=3)
    assert times[-1] < end
