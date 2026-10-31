"""Load past transactions from a JSON Lines file straight into the app database.

Why this exists: the fraud model needs weeks of history with enough fraud to
learn from. Streaming 48,000 events one by one through the API and Redpanda
takes a long time and proves nothing new. Real teams backfill history in bulk.

The rows go through the same code as the stream consumer: the same validation
(parse_event), the same review rules, and the same idempotent insert. Only
Kafka is skipped. Rerunning the backfill inserts nothing twice.

Backfilled rows are not scored. The model "launches" after the history ends,
so only live transactions get a fraud_score (see services/scorer).

Run: python -m spendguard_api.backfill data/history.jsonl
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from . import repository as repo
from .config import Settings
from .consumer import PermanentError, parse_event
from .jsonlog import log_context, new_id, setup_logging
from .rules import review_reasons

log = logging.getLogger("backfill")
BATCH = 1000  # rows per database transaction


def backfill(dsn: str, lines, batch: int = BATCH) -> dict:
    """Insert every valid line. Return counts of inserted, duplicate, and rejected rows."""
    counts = {"inserted": 0, "duplicate": 0, "rejected": 0}
    home: dict[str, str | None] = {}  # card_id -> owner's home country (cached)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        for n, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                event = parse_event(line.encode() if isinstance(line, str) else line)
            except PermanentError as exc:
                counts["rejected"] += 1
                log.warning("rejected line %s: %s", n, exc)
                continue
            card = event["card_id"]
            if card not in home:
                owner = repo.card_owner(conn, card)
                home[card] = owner["home_country"] if owner else None
            # A savepoint per row, so one bad row (for example an unknown card)
            # is rejected without losing the rest of the batch.
            try:
                with conn.transaction():
                    new = repo.insert_transaction(conn, event, review_reasons(event, home[card]))
            except (psycopg.errors.IntegrityError, psycopg.errors.DataError) as exc:
                counts["rejected"] += 1
                log.warning("rejected line %s: %s", n, exc.diag.message_primary)
                continue
            counts["inserted" if new else "duplicate"] += 1
            if n % batch == 0:
                conn.commit()
                log.info("progress", extra={"lines": n, **counts})
        conn.commit()
    return counts


def main(argv: list[str] | None = None) -> int:
    setup_logging("backfill")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    started = time.perf_counter()
    with log_context(run_id=new_id()), args.path.open() as f:
        counts = backfill(Settings().dsn, f)
        log.info(
            "backfill done",
            extra={**counts, "seconds": round(time.perf_counter() - started, 1)},
        )
    return 1 if counts["rejected"] else 0


if __name__ == "__main__":
    sys.exit(main())
