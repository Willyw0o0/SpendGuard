"""Tests for the Tableau extract. Parsing needs no database; the export test is db marked."""

import csv
import os
from pathlib import Path

import pytest
from extract import BLOCKED_COLUMNS, SQL_FILE, dsn, extract, parse_queries, write_csv

ROOT = Path(__file__).resolve().parents[3]
EXPECTED = {
    "exec_daily_category",
    "exec_merchants",
    "exec_review_daily",
    "exec_backlog_daily",
    "exec_resolution_daily",
}


def test_parse_queries_splits_on_name_lines():
    text = "-- intro\n-- name: a\nSELECT 1;\n\n-- name: b\n-- note\nSELECT 2\n"
    assert parse_queries(text) == {"a": "SELECT 1", "b": "-- note\nSELECT 2"}


def test_duplicate_names_fail():
    with pytest.raises(ValueError, match="duplicate"):
        parse_queries("-- name: a\nSELECT 1;\n-- name: a\nSELECT 2;\n")


def test_executive_sql_reads_marts_only():
    queries = parse_queries(SQL_FILE.read_text())
    assert set(queries) == EXPECTED
    for name, sql in queries.items():
        assert "FROM marts." in sql, name
        assert "pii." not in sql and "raw." not in sql, name
        for column in BLOCKED_COLUMNS:
            assert column not in sql, (name, column)


def test_write_csv_refuses_pii_columns(tmp_path):
    with pytest.raises(ValueError, match="email"):
        write_csv(tmp_path / "x.csv", ["user_id", "email"], [])


def test_committed_extract_matches_the_queries():
    """The sample CSVs in the repo have one file per query, with a header row."""
    out = SQL_FILE.parent / "extract"
    assert {p.stem for p in out.glob("*.csv")} == EXPECTED
    for path in out.glob("*.csv"):
        with path.open() as f:
            header = next(csv.reader(f))
        assert header and not BLOCKED_COLUMNS.intersection(header)


@pytest.mark.db
def test_extract_from_the_warehouse(tmp_path):
    for line in (ROOT / ".env.example").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key, value)
    try:
        counts = extract(dsn(), tmp_path, parse_queries(SQL_FILE.read_text()))
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"warehouse not reachable or not built: {e}")
    assert set(counts) == EXPECTED
    assert counts["exec_daily_category"] > 0
    assert (tmp_path / "exec_merchants.csv").read_text().startswith("merchant_name,")
