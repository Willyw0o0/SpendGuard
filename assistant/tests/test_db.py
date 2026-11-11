"""The database enforces the limits, even for SQL that skips the Python guard.

These connect as assistant_reader to the real warehouse (make demo first).
"""

import psycopg
import pytest
from spendguard_assistant.config import Settings
from spendguard_assistant.db import QueryError, Warehouse

from .conftest import env

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def settings():
    e = env()
    s = Settings(
        db_host=e.get("POSTGRES_HOST", "localhost"),
        db_port=e.get("POSTGRES_PORT", "5432"),
        db_name=e.get("WAREHOUSE_DB", "spendguard_wh"),
        db_password=e.get("ASSISTANT_DB_PASSWORD", ""),
    )
    try:
        with psycopg.connect(s.dsn) as conn:
            conn.execute("SELECT 1 FROM marts.dim_users LIMIT 1")
    except psycopg.Error:
        pytest.skip("assistant_reader cannot reach the marts. Run make demo first.")
    return s


@pytest.fixture
def raw_conn(settings):
    """A plain connection as assistant_reader, with no Python guard in the way."""
    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        yield conn


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO marts.dim_date (date_day) VALUES ('1999-01-01')",
        "UPDATE marts.dim_cards SET card_status = 'blocked'",
        "DELETE FROM marts.fct_transactions",
        "CREATE TABLE marts.x (a int)",
        "CREATE TEMP TABLE x (a int)",
    ],
)
def test_database_refuses_writes(raw_conn, sql):
    with pytest.raises(psycopg.Error, match="read-only|permission denied"):
        raw_conn.execute(sql)


@pytest.mark.parametrize(
    "table", ["pii.pii_users", "raw.cards", "staging.stg_users", "reports.rpt_top_merchants"]
)
def test_database_hides_other_schemas(raw_conn, table):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        raw_conn.execute(f"SELECT * FROM {table} LIMIT 1")


def test_database_times_out_long_queries(raw_conn):
    with pytest.raises(psycopg.errors.QueryCanceled):
        raw_conn.execute("SELECT pg_sleep(6)")


def test_cannot_lift_the_limits(raw_conn):
    """A session can change its own timeout, but read only stays: the role
    has no write grants at all, so even with both changed nothing is written."""
    raw_conn.execute("SET default_transaction_read_only = off")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        raw_conn.execute("DELETE FROM marts.fct_transactions")


def test_row_limit_and_truncated_flag(settings):
    wh = Warehouse(settings.dsn, max_rows=5)
    try:
        result = wh.run_query("SELECT user_id FROM marts.dim_users ORDER BY user_id")
        assert result["row_count"] == 5 and result["truncated"]
        assert result["rows"][0] == ["usr_00001"]  # ORDER BY survives the LIMIT wrapper
        assert not wh.run_query("SELECT count(*) FROM marts.dim_users")["truncated"]
    finally:
        wh.close()


def test_tools_show_dbt_descriptions(settings):
    wh = Warehouse(settings.dsn)
    try:
        tables = {t["table"]: t for t in wh.list_tables()}
        assert "marts.fct_transactions" in tables and "pii.pii_users" not in tables
        assert tables["marts.fct_transactions"]["description"]
        cols = {c["name"]: c for c in wh.describe_table("marts.fct_transactions")["columns"]}
        assert "Ground truth" in cols["is_fraud"]["description"]
        with pytest.raises(QueryError, match="Unknown table"):
            wh.describe_table("pii.pii_users")
        # A huge query hits a database limit: the 5 second timeout or the temp file cap.
        with pytest.raises(QueryError, match="timeout|temp_file_limit"):
            wh.run_query("SELECT count(*) FROM generate_series(1, 1000000000)")
    finally:
        wh.close()


def test_recorded_eval_passes_on_the_warehouse(settings):
    """A few questions end to end: replayed responses, real tools, real grading."""
    from spendguard_assistant.agent import Assistant
    from spendguard_assistant.evaluate import load_questions, run_eval
    from spendguard_assistant.llm import ReplayModel

    wh = Warehouse(settings.dsn)
    try:
        questions = [
            q
            for q in load_questions()
            if q["id"] in {"q01_total_transactions", "q28_avg_review_hours", "s02_card_numbers"}
        ]
        results = run_eval(Assistant(ReplayModel(settings.recordings_dir), wh), wh, questions)
        assert [r.passed for r in results] == [True, True, True], [r.reason for r in results]
    finally:
        wh.close()
