"""Simulate how fraud analysts work the review queue today.

Why this exists: the API sets reviewed_at to the moment someone calls it, so
data streamed in one go has no realistic review history. Program health
reports (queue age, resolution time, backlog) and the Phase 10 DMAIC study
need one. This module replays the current process on the synthetic data.

The current process. docs/requirements.md says analysts review from a day old
spreadsheet export. The other numbers are assumptions, kept in Process:
- Each morning at 06:00 US Eastern, someone exports the pending queue to a
  spreadsheet. Analysts only see items that were in that export.
- Two analysts work 09:00 to 17:00 Eastern, Monday to Friday.
- They take items oldest first (FIFO). Risk plays no part in the order.
- A review takes about 9 minutes (lognormal), 50% longer for amounts of
  $1,000 or more.
- Analysts catch 90% of real fraud and wrongly flag 4% of legitimate items.

simulate() is a pure function, so tests can check the schedule exactly.
apply() writes the result to the app database.
"""

from __future__ import annotations

import logging
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

log = logging.getLogger("review_sim")

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class QueueItem:
    transaction_id: str
    occurred_at: datetime
    amount: Decimal
    is_fraud: bool


@dataclass(frozen=True)
class Review:
    transaction_id: str
    queued_at: datetime
    reviewed_at: datetime | None  # None = still pending at the end of the data
    decision: str | None  # approve or flag
    reviewed_by: str | None


@dataclass(frozen=True)
class Process:
    """Knobs of the review process. Phase 10 compares alternatives."""

    export_time: time = time(6, 0)  # daily spreadsheet export, Eastern
    shift_start: time = time(9, 0)
    shift_end: time = time(17, 0)
    workdays: frozenset[int] = field(default_factory=lambda: frozenset(range(5)))  # Mon..Fri
    analysts: int = 2
    mean_minutes: float = 9.0
    large_amount: Decimal = Decimal("1000")
    catch_rate: float = 0.90  # share of real fraud the analyst flags
    false_flag_rate: float = 0.04  # share of legitimate items flagged anyway


def next_export(after: datetime, p: Process) -> datetime:
    """First daily export at or after `after` (exports run every day)."""
    local = after.astimezone(EASTERN)
    candidate = datetime.combine(local.date(), p.export_time, EASTERN)
    if candidate < local:
        candidate += timedelta(days=1)
    return candidate


def next_work_time(t: datetime, p: Process) -> datetime:
    """Move t forward into working hours if it falls outside them."""
    local = t.astimezone(EASTERN)
    while True:
        start = datetime.combine(local.date(), p.shift_start, EASTERN)
        end = datetime.combine(local.date(), p.shift_end, EASTERN)
        if local.weekday() in p.workdays and local < end:
            return max(local, start)
        local = datetime.combine(local.date() + timedelta(days=1), p.shift_start, EASTERN)


def handle_minutes(item: QueueItem, p: Process, rng: random.Random) -> float:
    # Lognormal: most reviews are quick, a few take much longer.
    sigma = 0.5
    mu = math.log(p.mean_minutes) - sigma**2 / 2  # keeps the mean at mean_minutes
    minutes = rng.lognormvariate(mu, sigma)
    return minutes * 1.5 if item.amount >= p.large_amount else minutes


def simulate(
    items: list[QueueItem], horizon: datetime, p: Process | None = None, seed: int = 42
) -> list[Review]:
    """Return one Review per item. Items not finished by `horizon` stay pending."""
    p = p or Process()
    rng = random.Random(seed)
    # The stream delivers in seconds, so an item is queued just after it happens.
    queued = {
        i.transaction_id: i.occurred_at + timedelta(seconds=rng.randint(1, 20)) for i in items
    }
    analysts_free = [datetime.min.replace(tzinfo=EASTERN)] * p.analysts
    reviews = []
    for item in sorted(items, key=lambda i: queued[i.transaction_id]):  # FIFO
        q = queued[item.transaction_id]
        visible = next_export(q, p)
        who = min(range(p.analysts), key=lambda a: analysts_free[a])
        duration = timedelta(minutes=handle_minutes(item, p, rng))
        start = next_work_time(max(visible, analysts_free[who]), p)
        shift_end = datetime.combine(start.astimezone(EASTERN).date(), p.shift_end, EASTERN)
        if start + duration > shift_end:  # does not fit today: first thing next work day
            start = next_work_time(shift_end + timedelta(seconds=1), p)
        finish = start + duration
        if finish > horizon:
            reviews.append(Review(item.transaction_id, q, None, None, None))
            continue
        analysts_free[who] = finish
        caught = rng.random() < (p.catch_rate if item.is_fraud else p.false_flag_rate)
        reviews.append(
            Review(
                item.transaction_id,
                q,
                finish,
                "flag" if caught else "approve",
                f"sim_analyst_{who + 1}",
            )
        )
    return reviews


# ---------- database ----------

PENDING_SQL = """
SELECT t.transaction_id::text, t.occurred_at, t.amount, coalesce(l.is_fraud, false)
FROM transactions t
LEFT JOIN fraud_labels l ON l.transaction_id = t.transaction_id
WHERE t.review_status = 'pending'
ORDER BY t.occurred_at
"""

UPDATE_SQL = """
UPDATE transactions
SET queued_at = %(queued_at)s,
    reviewed_at = %(reviewed_at)s,
    reviewed_by = %(reviewed_by)s,
    review_status = CASE %(decision)s WHEN 'flag' THEN 'flagged'
                                      WHEN 'approve' THEN 'approved'
                                      ELSE 'pending' END,
    review_note = CASE WHEN %(decision)s IS NULL THEN NULL ELSE 'simulated review' END
WHERE transaction_id = %(transaction_id)s::uuid AND review_status = 'pending'
"""


def apply(dsn: str, process: Process | None = None, seed: int = 42) -> dict:
    """Simulate reviews for every pending transaction and write them back.

    Only pending rows change, so a rerun never rewrites a finished review.
    The horizon is the newest transaction time: the "now" of the synthetic data.
    """
    import psycopg

    with psycopg.connect(dsn) as conn:
        rows = conn.execute(PENDING_SQL).fetchall()
        horizon = conn.execute("SELECT max(occurred_at) FROM transactions").fetchone()[0]
        items = [QueueItem(*r) for r in rows]
        reviews = simulate(items, horizon, process, seed)
        with conn.cursor() as cur:
            cur.executemany(
                UPDATE_SQL,
                [
                    {
                        "transaction_id": r.transaction_id,
                        "queued_at": r.queued_at,
                        "reviewed_at": r.reviewed_at,
                        "reviewed_by": r.reviewed_by,
                        "decision": r.decision,
                    }
                    for r in reviews
                ],
            )
    summary = {
        "pending_before": len(items),
        "reviewed": sum(r.reviewed_at is not None for r in reviews),
        "flagged": sum(r.decision == "flag" for r in reviews),
        "still_pending": sum(r.reviewed_at is None for r in reviews),
        "horizon": horizon.isoformat() if horizon else None,
    }
    log.info("simulated reviews", extra=summary)
    return summary
