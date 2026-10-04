"""Check the warehouse roles from the grant_access dbt macro.

Needs the demo warehouse (make demo). Skips when it is not built.
"""

import os
from pathlib import Path

import psycopg
import pytest

pytestmark = pytest.mark.db

ROOT = Path(__file__).resolve().parents[1]


def warehouse_dsn() -> str:
    env = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v
    env.update(os.environ)
    return (
        f"host={env['POSTGRES_HOST']} port={env['POSTGRES_PORT']} dbname={env['WAREHOUSE_DB']} "
        f"user={env['POSTGRES_USER']} password={env['POSTGRES_PASSWORD']}"
    )


@pytest.fixture
def conn():
    try:
        c = psycopg.connect(warehouse_dsn(), connect_timeout=3, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("warehouse not reachable, run make demo")
    roles = c.execute("SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wh\\_%'").fetchone()[0]
    if roles < 2 or c.execute("SELECT to_regclass('pii.pii_users')").fetchone()[0] is None:
        c.close()
        pytest.skip("dbt has not built the warehouse yet, run make demo")
    yield c
    c.close()


def can_read(conn, role: str, table: str) -> bool:
    try:
        with conn.transaction():
            conn.execute(f"SET LOCAL ROLE {role}")
            conn.execute(f"SELECT 1 FROM {table} LIMIT 1")
        return True
    except psycopg.errors.InsufficientPrivilege:
        return False


@pytest.mark.parametrize(
    ("role", "table", "allowed"),
    [
        ("wh_analyst", "marts.dim_users", True),
        ("wh_analyst", "reports.rpt_daily_volume", True),
        ("wh_analyst", "pii.pii_users", False),
        ("wh_analyst", "raw.users", False),
        ("wh_analyst", "staging.stg_users", False),
        ("wh_pii_reader", "marts.dim_users", True),
        ("wh_pii_reader", "pii.pii_users", True),
        ("wh_pii_reader", "raw.users", False),
    ],
)
def test_role_access(conn, role, table, allowed):
    assert can_read(conn, role, table) is allowed


def test_marts_hold_only_masked_values(conn):
    row = conn.execute(
        "SELECT full_name_masked, email_masked FROM marts.dim_users LIMIT 1"
    ).fetchone()
    assert row[0].endswith("***")
    assert "****@" in row[1]
    cols = {
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' "
            "AND table_name = 'cards'"
        )
    }
    assert "card_number" not in cols
    assert {"card_number_hash", "card_last4"} <= cols
