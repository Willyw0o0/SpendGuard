"""Unit tests for the policy queue simulator. No database needed."""

from datetime import datetime, timedelta
from decimal import Decimal

from spendguard_dmaic.queue_sim import Item, Policy, draws, select_items, simulate
from spendguard_generator.review_sim import EASTERN, Process

MON_10AM = datetime(2026, 10, 26, 10, 0, tzinfo=EASTERN)  # a Monday
FAR = datetime(2026, 12, 31, tzinfo=EASTERN)


def item(tid: str, at: datetime = MON_10AM, score: float | None = 0.5, **kw) -> Item:
    defaults = {"amount": Decimal("50"), "is_fraud": False, "by_rule": True}
    return Item(tid, at, score=score, **{**defaults, **kw})


def by_id(outcomes):
    return {o.transaction_id: o for o in outcomes}


def test_baseline_waits_for_the_next_morning_export():
    out = by_id(simulate([item("a")], FAR, Policy("baseline")))["a"]
    duration, _ = draws(item("a"), Process(), seed=7)
    # Queued Monday 10:00, exported Tuesday 06:00, worked Tuesday 09:00.
    assert out.decided_at == datetime(2026, 10, 27, 9, 0, tzinfo=EASTERN) + duration


def test_live_queue_is_worked_right_away():
    out = by_id(simulate([item("a")], FAR, Policy("live", live_queue=True)))["a"]
    duration, _ = draws(item("a"), Process(), seed=7)
    assert out.decided_at == MON_10AM + duration


def test_score_order_takes_the_riskiest_item_first():
    items = [item("low", score=0.1), item("high", score=0.9, at=MON_10AM + timedelta(minutes=1))]
    fifo = by_id(simulate(items, FAR, Policy("f", live_queue=False, analysts=1)))
    ranked = by_id(simulate(items, FAR, Policy("s", order="score", analysts=1)))
    assert fifo["low"].decided_at < fifo["high"].decided_at
    assert ranked["high"].decided_at < ranked["low"].decided_at


def test_auto_approve_skips_people_but_never_refunds():
    policy = Policy("auto", auto_approve_below=0.2)
    people, auto = select_items([item("low", score=0.05), item("refund", score=None)], policy)
    assert [i.transaction_id for i in auto] == ["low"]
    assert [i.transaction_id for i in people] == ["refund"]
    out = by_id(simulate([item("low", score=0.05)], FAR, policy))["low"]
    assert out.by == "auto" and out.decision == "approve" and out.decided_at == MON_10AM


def test_model_alerts_add_only_high_scores():
    policy = Policy("alerts", add_model_alerts_at=0.4)
    candidates = [item("hot", score=0.8, by_rule=False), item("cold", score=0.1, by_rule=False)]
    people, auto = select_items(candidates, policy)
    assert [i.transaction_id for i in people] == ["hot"] and auto == []
    # Without the switch, unflagged items never enter the queue.
    assert select_items(candidates, Policy("rules only")) == ([], [])


def test_items_not_finished_by_the_horizon_stay_pending():
    horizon = MON_10AM + timedelta(hours=1)
    out = by_id(simulate([item("a")], horizon, Policy("baseline")))["a"]
    assert out.decided_at is None and out.decision is None


def test_each_item_gets_the_same_draws_in_every_policy():
    it = item("same", is_fraud=True, amount=Decimal("1500"))
    assert draws(it, Process(), 7) == draws(it, Process(), 7)
    a = by_id(simulate([it], FAR, Policy("a")))["same"]
    b = by_id(simulate([it], FAR, Policy("b", live_queue=True)))["same"]
    assert a.decision == b.decision


def test_weekend_analyst_works_saturday():
    saturday = datetime(2026, 10, 31, 11, 0, tzinfo=EASTERN)
    weekdays_only = by_id(simulate([item("a", at=saturday)], FAR, Policy("w", live_queue=True)))
    with_weekend = by_id(
        simulate([item("a", at=saturday)], FAR, Policy("w", live_queue=True, weekend_analysts=1))
    )
    assert weekdays_only["a"].decided_at.date() == datetime(2026, 11, 2).date()  # Monday
    assert with_weekend["a"].decided_at.date() == saturday.date()
    assert with_weekend["a"].by.startswith("weekend")


def test_review_that_does_not_fit_moves_to_the_next_day():
    late = datetime(2026, 10, 26, 16, 59, tzinfo=EASTERN)
    out = by_id(simulate([item("a", at=late)], FAR, Policy("live", live_queue=True)))["a"]
    assert out.decided_at.astimezone(EASTERN).date() == datetime(2026, 10, 27).date()


def test_two_analysts_share_the_work():
    items = [item(f"t{i}", at=MON_10AM + timedelta(seconds=i)) for i in range(10)]
    out = simulate(items, FAR, Policy("live", live_queue=True))
    assert {o.by for o in out} == {"weekday_analyst_1", "weekday_analyst_2"}
    assert all(o.decided_at is not None for o in out)
