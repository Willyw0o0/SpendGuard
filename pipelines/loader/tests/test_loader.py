"""Tests for the incremental loader."""

from __future__ import annotations

import uuid
from datetime import timedelta

import psycopg
import pytest
from spendguard_loader.loader import extract_sql, load_table, run
from spendguard_loader.tables import TABLES
from spendguard_loader.targets import PostgresTarget, pg_merge_sql, sf_merge_sql

NO_LAG = timedelta(0)

# ---------- unit tests: SQL builders ----------


def test_extract_sql_uses_watermark_window():
    sql = extract_sql(TABLES["transactions"])
    assert "updated_at > %(low)s AND updated_at <= %(high)s" in sql
    assert "array_to_string(review_reasons, ',') AS review_reasons" in sql
    assert sql.endswith("ORDER BY updated_at")


def test_pg_merge_never_overwrites_newer_rows():
    sql = pg_merge_sql(TABLES["users"], "stage_users")
    assert "ON CONFLICT (user_id) DO UPDATE" in sql
    assert "WHERE raw.users.updated_at < EXCLUDED.updated_at" in sql
    assert "user_id = EXCLUDED.user_id" not in sql  # the key is never updated


def test_snowflake_merge_shape():
    sql = sf_merge_sql(TABLES["cards"], "STAGE_CARDS")
    assert sql.startswith("MERGE INTO RAW.CARDS AS t")
    assert "ON t.card_id = s.card_id" in sql
    assert "WHEN MATCHED AND s.updated_at > t.updated_at THEN UPDATE" in sql
    assert "WHEN NOT MATCHED THEN INSERT" in sql


def test_unknown_table_is_rejected():
    with pytest.raises(ValueError, match="Unknown tables"):
        run(["nope"])


# ---------- database tests ----------


def seed_source(conn, n_txns: int = 5) -> list[str]:
    conn.execute(
        "INSERT INTO users VALUES ('u1', 'Ann Lee', 'ann@example.com', 'US', '2025-01-01')"
    )
    conn.execute(
        "INSERT INTO cards (card_id, user_id, card_number, card_type, issued_at) "
        "VALUES ('c1', 'u1', '4000000000000002', 'credit', '2025-01-02')"
    )
    conn.execute(
        "INSERT INTO merchants (merchant_id, name, description, category, mcc, country) "
        "VALUES ('m1', 'Fresh Mart', 'FRESH MART #1', 'grocery', '5411', 'US')"
    )
    return [add_txn(conn) for _ in range(n_txns)]


def add_txn(conn, amount: str = "10.00", reasons: list[str] | None = None) -> str:
    tid = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO transactions (transaction_id, card_id, user_id, merchant_id, amount, category,
                                  country, device, occurred_at, review_reasons)
        VALUES (%s, 'c1', 'u1', 'm1', %s, 'grocery', 'US', 'ios_app', now(), %s)
        """,
        (tid, amount, reasons or []),
    )
    return tid


def count(wh_dsn: str, table: str) -> int:
    with psycopg.connect(wh_dsn) as c:
        return c.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]


def load_all(src_dsn, wh_dsn, lag=NO_LAG) -> dict[str, int]:
    target = PostgresTarget(wh_dsn)
    try:
        target.ensure_schema(TABLES.values())
        return {
            name: load_table(spec, src_dsn, target, safety_lag=lag).rows_loaded
            for name, spec in TABLES.items()
        }
    finally:
        target.close()


@pytest.mark.db
def test_first_load_copies_everything(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn, n_txns=5)
    loaded = load_all(src, wh)
    assert loaded == {"users": 1, "cards": 1, "merchants": 1, "transactions": 5, "fraud_labels": 0}
    assert count(wh, "transactions") == 5


@pytest.mark.db
def test_rerun_loads_nothing_and_creates_no_duplicates(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn)
    load_all(src, wh)
    second = load_all(src, wh)
    assert sum(second.values()) == 0
    assert count(wh, "transactions") == 5


@pytest.mark.db
def test_only_changed_rows_are_loaded(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        ids = seed_source(conn)
    load_all(src, wh)
    with psycopg.connect(src) as conn:
        conn.execute(
            "UPDATE transactions SET review_status = 'approved' WHERE transaction_id = %s",
            (ids[0],),
        )
        add_txn(conn, reasons=["large_amount", "foreign_country"])
    loaded = load_all(src, wh)
    assert loaded["transactions"] == 2  # one update, one insert
    with psycopg.connect(wh) as c:
        status = c.execute(
            "SELECT review_status FROM raw.transactions WHERE transaction_id = %s", (ids[0],)
        ).fetchone()[0]
        reasons = c.execute(
            "SELECT review_reasons FROM raw.transactions WHERE review_reasons <> ''"
        ).fetchone()[0]
    assert status == "approved"
    assert reasons == "large_amount,foreign_country"
    assert count(wh, "transactions") == 6


@pytest.mark.db
def test_full_reload_after_lost_watermark_is_still_idempotent(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn)
    load_all(src, wh)
    with psycopg.connect(wh) as c:
        c.execute("DELETE FROM raw._load_watermarks")  # simulate a lost watermark
    reloaded = load_all(src, wh)
    assert reloaded["transactions"] == 5  # read again...
    assert count(wh, "transactions") == 5  # ...but no duplicates


@pytest.mark.db
def test_older_copy_never_overwrites_newer_row(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        ids = seed_source(conn, n_txns=1)
    load_all(src, wh)
    with psycopg.connect(wh) as c:
        # Pretend the warehouse already holds a newer version of the row.
        c.execute(
            "UPDATE raw.transactions SET review_status = 'flagged', updated_at = updated_at + interval '1 hour'"
        )
        c.execute("DELETE FROM raw._load_watermarks")
    load_all(src, wh)
    with psycopg.connect(wh) as c:
        status = c.execute(
            "SELECT review_status FROM raw.transactions WHERE transaction_id = %s", (ids[0],)
        ).fetchone()[0]
    assert status == "flagged"


@pytest.mark.db
def test_failed_load_leaves_no_partial_rows_and_keeps_watermark(databases, monkeypatch):
    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn, n_txns=5)
    target = PostgresTarget(wh)
    target.ensure_schema(TABLES.values())
    original_load = target.load

    def crash_midway(spec, rows, wm_index):
        def rows_then_crash():
            for i, row in enumerate(rows):
                if i == 3:
                    raise RuntimeError("network dropped")
                yield row

        return original_load(spec, rows_then_crash(), wm_index)

    monkeypatch.setattr(target, "load", crash_midway)
    with pytest.raises(RuntimeError, match="network dropped"):
        load_table(TABLES["transactions"], src, target, safety_lag=NO_LAG)
    target.close()

    assert count(wh, "transactions") == 0  # 3 staged rows were rolled back
    with psycopg.connect(wh) as c:
        assert c.execute("SELECT count(*) FROM raw._load_watermarks").fetchone()[0] == 0
        run = c.execute(
            "SELECT status, error FROM raw._load_runs ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
    assert run == ("failed", "network dropped")
    # The next run recovers everything.
    assert load_all(src, wh)["transactions"] == 5


@pytest.mark.db
def test_safety_lag_skips_rows_that_may_still_be_committing(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn, n_txns=3)
    loaded = load_all(src, wh, lag=timedelta(hours=1))
    assert loaded["transactions"] == 0  # all rows are newer than now - 1 hour
    assert load_all(src, wh)["transactions"] == 3


@pytest.mark.db
def test_runs_are_logged(databases):
    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn, n_txns=2)
    load_all(src, wh)
    with psycopg.connect(wh) as c:
        rows = c.execute(
            "SELECT table_name, status, rows_loaded FROM raw._load_runs ORDER BY run_id"
        ).fetchall()
    assert ("transactions", "success", 2) in rows
    assert len(rows) == len(TABLES)


# ---------- PII ----------


def test_missing_salt_is_refused(monkeypatch):
    from spendguard_loader.loader import pii_salt

    monkeypatch.setenv("PII_HASH_SALT", "")
    with pytest.raises(RuntimeError, match="PII_HASH_SALT"):
        pii_salt()


@pytest.mark.db
def test_card_numbers_never_reach_the_warehouse(databases):
    import hashlib

    src, wh = databases
    with psycopg.connect(src) as conn:
        seed_source(conn, n_txns=1)
    load_all(src, wh)
    with psycopg.connect(wh) as c:
        cols = {
            r[0]
            for r in c.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'cards'"
            )
        }
        card_hash, last4 = c.execute(
            "SELECT card_number_hash, card_last4 FROM raw.cards"
        ).fetchone()
        # Search every text column in the warehouse for the full number.
        leaks = c.execute(
            "SELECT count(*) FROM raw.cards WHERE row_to_json(cards)::text LIKE '%4000000000000002%'"
        ).fetchone()[0]
    assert "card_number" not in cols
    assert last4 == "0002"
    assert card_hash == hashlib.sha256(b"4000000000000002test-salt-value").hexdigest()
    assert leaks == 0
