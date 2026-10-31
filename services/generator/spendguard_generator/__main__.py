"""Command line entry point.

Examples
  python -m spendguard_generator file --count 1000 --out-dir data/sample
  python -m spendguard_generator seed --api-url http://localhost:8000
  python -m spendguard_generator stream --api-url http://localhost:8000 --count 500
  python -m spendguard_generator simulate-reviews   (needs POSTGRES_* and APP_DB)
  python -m spendguard_generator history --days 61 --out data/history.jsonl

Settings default to environment variables from .env, so Compose can run it
without flags.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .client import ApiClient
from .generator import DEFAULT_START, TransactionGenerator
from .jsonlog import log_context, new_id, setup_logging

log = logging.getLogger("generator")


def parse_start(value: str) -> datetime:
    """Parse --start. A date without a timezone means UTC (the API rejects naive times)."""
    start = datetime.fromisoformat(value)
    return start if start.tzinfo else start.replace(tzinfo=UTC)


def cmd_simulate_reviews(args: argparse.Namespace) -> None:
    """Replay the current review process on pending transactions (see review_sim.py)."""
    from .review_sim import apply

    env = os.environ.get
    dsn = (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('APP_DB', 'spendguard_app')} user={env('POSTGRES_USER', 'spendguard')} "
        f"password={env('POSTGRES_PASSWORD', '')}"
    )
    print(json.dumps(apply(dsn, seed=args.seed), indent=2))


def build_generator(args: argparse.Namespace) -> TransactionGenerator:
    return TransactionGenerator(
        seed=args.seed,
        n_users=args.users,
        fraud_share=args.fraud_share,
        start=parse_start(args.start),
    )


def cmd_file(args: argparse.Namespace) -> None:
    """Write reference data and transactions as JSON Lines files."""
    gen = build_generator(args)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tables = {
        "users": [u.to_api() for u in gen.users],
        "cards": [c.to_api() for c in gen.cards],
        "merchants": [m.to_api() for m in gen.merchants],
        "transactions": list(gen.transactions(args.count)),
    }
    for name, rows in tables.items():
        with open(out / f"{name}.jsonl", "w") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")
        log.info("wrote %s rows to %s", len(rows), out / f"{name}.jsonl")


def client(args: argparse.Namespace) -> ApiClient:
    return ApiClient(args.api_url, args.username, args.password)


def cmd_history(args: argparse.Namespace) -> None:
    """Write past transactions to a JSON Lines file, for the backfill loader.

    The history covers the `days` before --start and stops right before it, so
    the live stream that starts at --start continues it without overlap. Same
    seed means the same users and cards, so a card's history and its live
    transactions belong together. The fraud model trains on this history.
    """
    end = parse_start(args.start)
    gen = TransactionGenerator(
        seed=args.seed, n_users=args.users, fraud_share=args.fraud_share,
        start=end - timedelta(days=args.days),
    )  # fmt: skip
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with out.open("w") as f:
        # The generator yields in time order, so stop at the first event past the end.
        for txn in gen.transactions(10**9):
            if datetime.fromisoformat(txn["occurred_at"]) >= end:
                break
            f.write(json.dumps(txn) + "\n")
            written += 1
    log.info("wrote history", extra={"transactions": written, "days": args.days, "out": str(out)})


def cmd_seed(args: argparse.Namespace) -> None:
    """Create users, cards, and merchants through the API. Safe to rerun."""
    gen = build_generator(args)
    api = client(args)
    for path, rows in [
        ("/merchants", [m.to_api() for m in gen.merchants]),
        ("/users", [u.to_api() for u in gen.users]),
        ("/cards", [c.to_api() for c in gen.cards]),
    ]:
        created = sum(api.post(path, row).get("status") != "exists" for row in rows)
        log.info("%s: %s created, %s already existed", path, created, len(rows) - created)


def cmd_stream(args: argparse.Namespace) -> None:
    """Send transactions to the API at a fixed rate. Rate 0 means as fast as possible."""
    gen = build_generator(args)
    api = client(args)
    pause = 1 / args.rate if args.rate > 0 else 0
    for i, txn in enumerate(gen.transactions(args.count), start=1):
        api.post("/transactions", txn)
        if i % 100 == 0:
            log.info("sent %s transactions", i)
        if pause:
            time.sleep(pause)
    log.info("done: sent %s transactions", args.count)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    env = os.environ.get
    parser = argparse.ArgumentParser(
        prog="spendguard_generator", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--seed", type=int, default=int(env("GENERATOR_SEED", "42")))
    parser.add_argument("--users", type=int, default=int(env("GENERATOR_USERS", "500")))
    parser.add_argument(
        "--fraud-share", type=float, default=float(env("GENERATOR_FRAUD_SHARE", "0.02"))
    )
    parser.add_argument("--start", default=env("GENERATOR_START", DEFAULT_START.isoformat()))
    sub = parser.add_subparsers(dest="command", required=True)

    p_file = sub.add_parser("file", help="write JSON Lines files")
    p_file.add_argument("--count", type=int, default=1000)
    p_file.add_argument("--out-dir", default="data/sample")
    p_file.set_defaults(func=cmd_file)

    for name, func, help_text in [
        ("seed", cmd_seed, "create reference data through the API"),
        ("stream", cmd_stream, "send transactions to the API"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--api-url", default=env("API_URL", "http://localhost:8000"))
        p.add_argument("--username", default=env("ADMIN_USERNAME", "admin"))
        p.add_argument("--password", default=env("ADMIN_PASSWORD", ""))
        if name == "stream":
            p.add_argument("--count", type=int, default=1000)
            p.add_argument("--rate", type=float, default=float(env("GENERATOR_RATE_PER_SEC", "0")))
        p.set_defaults(func=func)

    p_hist = sub.add_parser("history", help="write past transactions to a JSON Lines file")
    p_hist.add_argument("--days", type=int, default=int(env("HISTORY_DAYS", "61")))
    p_hist.add_argument("--out", default="data/history.jsonl")
    p_hist.set_defaults(func=cmd_history)

    p_sim = sub.add_parser(
        "simulate-reviews", help="give pending transactions a realistic review history"
    )
    p_sim.set_defaults(func=cmd_simulate_reviews)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    setup_logging("generator")
    args = parse_args(argv)
    # One run id per invocation, on every log line, so a run can be found in the logs.
    with log_context(run_id=new_id(), command=args.command):
        args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
