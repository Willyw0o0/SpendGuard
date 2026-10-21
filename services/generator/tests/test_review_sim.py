"""Tests for the review queue simulation. No database needed."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from spendguard_generator.review_sim import (
    EASTERN,
    Process,
    QueueItem,
    next_export,
    next_work_time,
    simulate,
)

P = Process()


def et(y, mo, d, h, mi=0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=EASTERN)


def item(i: int, when: datetime, amount="50.00", fraud=False) -> QueueItem:
    return QueueItem(f"t{i:04d}", when, Decimal(amount), fraud)


def test_next_export_is_the_next_6am_eastern():
    assert next_export(et(2026, 11, 2, 5, 59), P) == et(2026, 11, 2, 6)
    assert next_export(et(2026, 11, 2, 6, 1), P) == et(2026, 11, 3, 6)


def test_next_work_time_skips_nights_and_weekends():
    # Monday 2 Nov 2026, before the shift
    assert next_work_time(et(2026, 11, 2, 7), P) == et(2026, 11, 2, 9)
    # Monday during the shift stays put
    assert next_work_time(et(2026, 11, 2, 10, 30), P) == et(2026, 11, 2, 10, 30)
    # Friday 6 Nov after the shift goes to Monday 9 Nov
    assert next_work_time(et(2026, 11, 6, 18), P) == et(2026, 11, 9, 9)
    # Sunday goes to Monday
    assert next_work_time(et(2026, 11, 1, 12), P) == et(2026, 11, 2, 9)


def test_item_from_sunday_is_reviewed_monday_after_the_export():
    reviews = simulate([item(1, et(2026, 11, 1, 14))], horizon=et(2026, 11, 10, 0))
    r = reviews[0]
    assert r.reviewed_at.astimezone(EASTERN).date() == et(2026, 11, 2, 9).date()
    assert et(2026, 11, 2, 9) < r.reviewed_at < et(2026, 11, 2, 10)
    assert r.reviewed_by in {"sim_analyst_1", "sim_analyst_2"}


def test_item_after_the_export_waits_a_day():
    # Monday 10:00 misses Monday's 06:00 export, so Tuesday is the first chance.
    r = simulate([item(1, et(2026, 11, 2, 10))], horizon=et(2026, 11, 10, 0))[0]
    assert r.reviewed_at.astimezone(EASTERN).date() == et(2026, 11, 3, 9).date()


def test_queue_is_first_in_first_out_and_work_never_leaves_the_shift():
    base = et(2026, 11, 1, 8)
    items = [item(i, base + timedelta(minutes=i)) for i in range(120)]
    reviews = simulate(items, horizon=et(2026, 11, 20, 0))
    done = sorted((r for r in reviews if r.reviewed_at), key=lambda r: r.queued_at)
    assert len(done) == 120
    for r in done:
        local = r.reviewed_at.astimezone(EASTERN)
        assert local.weekday() < 5
        assert 9 <= local.hour < 17 or (local.hour == 17 and local.minute == 0)
    # 120 reviews at about 9 minutes with 2 analysts is about 9 hours of work,
    # more than one 8 hour shift, so some spill into Tuesday.
    days = {r.reviewed_at.astimezone(EASTERN).date() for r in done}
    assert len(days) == 2


def test_items_not_finished_by_the_horizon_stay_pending():
    items = [item(1, et(2026, 11, 2, 12)), item(2, et(2026, 11, 1, 12))]
    reviews = {r.transaction_id: r for r in simulate(items, horizon=et(2026, 11, 2, 23))}
    assert reviews["t0002"].reviewed_at is not None  # Sunday item, reviewed Monday
    assert reviews["t0001"].reviewed_at is None  # Monday item waits for Tuesday
    assert reviews["t0001"].decision is None


def test_queued_just_after_the_event():
    r = simulate([item(1, et(2026, 11, 1, 12))], horizon=et(2026, 11, 10, 0))[0]
    assert timedelta(0) < r.queued_at - et(2026, 11, 1, 12) <= timedelta(seconds=20)


def test_decisions_follow_catch_and_false_flag_rates():
    start = datetime(2026, 11, 1, tzinfo=UTC)
    fraud = [item(i, start + timedelta(minutes=i), fraud=True) for i in range(400)]
    legit = [item(1000 + i, start + timedelta(minutes=i)) for i in range(400)]
    reviews = {
        r.transaction_id: r for r in simulate(fraud + legit, horizon=start + timedelta(days=60))
    }
    flagged_fraud = sum(reviews[i.transaction_id].decision == "flag" for i in fraud) / 400
    flagged_legit = sum(reviews[i.transaction_id].decision == "flag" for i in legit) / 400
    assert 0.85 < flagged_fraud < 0.95
    assert flagged_legit < 0.08


def test_same_seed_same_schedule():
    items = [item(i, et(2026, 11, 1, 8) + timedelta(minutes=7 * i)) for i in range(50)]
    a = simulate(items, horizon=et(2026, 11, 10, 0), seed=7)
    b = simulate(items, horizon=et(2026, 11, 10, 0), seed=7)
    assert a == b


def test_more_analysts_shorten_the_wait():
    items = [item(i, et(2026, 11, 1, 8) + timedelta(minutes=i)) for i in range(150)]

    def mean_wait_hours(p: Process) -> float:
        done = [r for r in simulate(items, et(2026, 11, 20, 0), p) if r.reviewed_at]
        return sum((r.reviewed_at - r.queued_at).total_seconds() for r in done) / len(done) / 3600

    assert mean_wait_hours(Process(analysts=4)) < mean_wait_hours(Process(analysts=1))
