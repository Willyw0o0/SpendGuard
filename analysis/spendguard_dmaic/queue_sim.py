"""A review queue simulator that can compare process designs.

The demo's review history comes from spendguard_generator.review_sim, which
models today's process: a daily 06:00 export, two analysts, oldest first.
That code is a simple FIFO loop. To compare other designs we need analysts
who pick the next item by a rule (oldest first or highest score first) and a
queue they can see live. This module does that, with the same working hours,
review durations, and analyst accuracy (it imports them from review_sim).

Fair comparison: every policy sees the same items with the same review
duration and the same analyst decision per item ("common random numbers").
A difference between two policies therefore comes from the policy, not luck.
"""

from __future__ import annotations

import hashlib
import heapq
import random
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal

from spendguard_generator.review_sim import (
    EASTERN,
    Process,
    QueueItem,
    handle_minutes,
    next_export,
    next_work_time,
)


@dataclass(frozen=True)
class Item:
    transaction_id: str
    queued_at: datetime  # when the item entered the queue
    amount: Decimal
    is_fraud: bool
    score: float | None  # model score, None for refunds (never scored)
    by_rule: bool = True  # queued by today's rules (False: added by the model)


@dataclass(frozen=True)
class Policy:
    name: str
    live_queue: bool = False  # False: analysts only see the 06:00 export
    order: str = "fifo"  # "fifo" oldest first, or "score" highest score first
    auto_approve_below: float | None = None  # rule items under this score skip people
    add_model_alerts_at: float | None = None  # also queue unflagged items at or above this score
    analysts: int = 2
    weekend_analysts: int = 0  # analysts who work Saturday and Sunday, same hours

    def shift_hours_per_week(self, p: Process) -> float:
        day = (
            datetime.combine(datetime.min, p.shift_end)
            - datetime.combine(datetime.min, p.shift_start)
        ).total_seconds() / 3600
        return day * (self.analysts * len(p.workdays) + self.weekend_analysts * 2)


@dataclass(frozen=True)
class Outcome:
    transaction_id: str
    queued_at: datetime
    decided_at: datetime | None  # None: still waiting at the end of the data
    decision: str | None  # approve or flag
    by: str | None  # analyst name, or "auto"
    amount: Decimal
    is_fraud: bool


def _item_rng(seed: int, transaction_id: str) -> random.Random:
    """One random stream per item, the same in every policy."""
    digest = hashlib.sha256(f"{seed}:{transaction_id}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def draws(item: Item, p: Process, seed: int) -> tuple[timedelta, bool]:
    """Review duration and whether the analyst flags it. Fixed per item."""
    rng = _item_rng(seed, item.transaction_id)
    q = QueueItem(item.transaction_id, item.queued_at, item.amount, item.is_fraud)
    minutes = handle_minutes(q, p, rng)
    flagged = rng.random() < (p.catch_rate if item.is_fraud else p.false_flag_rate)
    return timedelta(minutes=minutes), flagged


def select_items(candidates: list[Item], policy: Policy) -> tuple[list[Item], list[Item]]:
    """Split candidates into (for people, auto approved). Unflagged items below
    the model alert line are not in the queue at all and are dropped here."""
    people, auto = [], []
    for it in candidates:
        if it.by_rule:
            low = (
                policy.auto_approve_below is not None
                and it.score is not None  # refunds are never auto approved
                and it.score < policy.auto_approve_below
            )
            (auto if low else people).append(it)
        elif (
            policy.add_model_alerts_at is not None and (it.score or 0) >= policy.add_model_alerts_at
        ):
            people.append(it)
    return people, auto


def simulate(
    candidates: list[Item],
    horizon: datetime,
    policy: Policy,
    p: Process | None = None,
    seed: int = 7,
) -> list[Outcome]:
    """Run one policy. Returns an Outcome for every item that entered the queue."""
    p = p or Process()
    people, auto = select_items(candidates, policy)
    out = [
        Outcome(i.transaction_id, i.queued_at, i.queued_at, "approve", "auto", i.amount, i.is_fraud)
        for i in auto
    ]

    def visible_at(it: Item) -> datetime:
        return it.queued_at if policy.live_queue else next_export(it.queued_at, p)

    weekday = replace(p, analysts=policy.analysts)
    weekend = replace(p, workdays=frozenset({5, 6}))  # Saturday and Sunday
    staff = [("weekday", weekday)] * policy.analysts + [
        ("weekend", weekend)
    ] * policy.weekend_analysts

    waiting = sorted(people, key=lambda i: (visible_at(i), i.queued_at, i.transaction_id))
    nxt = 0  # waiting[nxt:] are not visible yet
    ready: list[tuple] = []  # heap of (priority, item) for visible items, best first

    def priority(it: Item) -> tuple:
        if policy.order == "score":
            # Unscored refunds rank like an item exactly at the alert line.
            s = it.score if it.score is not None else (policy.add_model_alerts_at or 0.5)
            return (-s, it.queued_at, it.transaction_id)
        return (it.queued_at, it.transaction_id)  # ids are unique, so Items never compare

    if not waiting:
        return out
    # Each analyst: (time free, index). Always serve the analyst free first.
    first = visible_at(waiting[0])
    free = [(first, a) for a in range(len(staff))]
    heapq.heapify(free)
    done: set[str] = set()
    while free:
        t, a = heapq.heappop(free)
        hours = staff[a][1]
        at_work = next_work_time(t, hours)
        if at_work > horizon:
            continue  # the data ends before this analyst is back
        if at_work != t:
            # Off shift now. Requeue at the shift start so an analyst who is
            # working earlier (for example on a weekend) gets the item first.
            heapq.heappush(free, (at_work, a))
            continue
        # Make every item visible by t available.
        while nxt < len(waiting) and visible_at(waiting[nxt]) <= t:
            it = waiting[nxt]
            heapq.heappush(ready, (priority(it), it))
            nxt += 1
        if not ready:
            if nxt < len(waiting):
                heapq.heappush(free, (visible_at(waiting[nxt]), a))  # wait for the next item
            continue
        _, it = heapq.heappop(ready)
        duration, flagged = draws(it, p, seed)
        shift_end = datetime.combine(t.astimezone(EASTERN).date(), hours.shift_end, EASTERN)
        shift_start = datetime.combine(t.astimezone(EASTERN).date(), hours.shift_start, EASTERN)
        if t + duration > shift_end and t > shift_start:
            # Does not fit today. Put it back and come in next work day, when
            # a more urgent item may be waiting.
            heapq.heappush(ready, (priority(it), it))
            heapq.heappush(free, (shift_end + timedelta(seconds=1), a))
            continue
        finish = t + duration
        if finish > horizon:
            heapq.heappush(ready, (priority(it), it))  # still open when the data ends
            continue
        out.append(
            Outcome(
                it.transaction_id, it.queued_at, finish, "flag" if flagged else "approve",
                f"{staff[a][0]}_analyst_{a + 1}", it.amount, it.is_fraud,
            )
        )  # fmt: skip
        done.add(it.transaction_id)
        heapq.heappush(free, (finish, a))

    for it in people:
        if it.transaction_id not in done:
            out.append(
                Outcome(it.transaction_id, it.queued_at, None, None, None, it.amount, it.is_fraud)
            )
    return out
