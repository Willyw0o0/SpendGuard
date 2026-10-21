"""Write the executive dashboard data to CSV files for Tableau Public.

Tableau Public (the free desktop app) reads files, not databases. This script
runs each query in executive.sql as the read only bi_reader login and writes
one CSV per query to dashboards/tableau/extract/. Open those files in Tableau.

Usage (stack up, dbt built):  make tableau-extract
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SQL_FILE = HERE / "executive.sql"
DEFAULT_OUT = HERE / "extract"

# Columns that must never leave the warehouse in a file. The queries only read
# marts, which hold masked values, but this is a second guard.
BLOCKED_COLUMNS = {
    "full_name",
    "email",
    "card_number",
    "card_number_hash",
    "full_name_masked",
    "email_masked",
}


def parse_queries(text: str) -> dict[str, str]:
    """Split executive.sql into {name: sql} on "-- name: <name>" lines."""
    queries: dict[str, str] = {}
    parts = re.split(r"^-- name: (\w+)\s*$", text, flags=re.MULTILINE)
    # parts = [preamble, name1, body1, name2, body2, ...]
    for name, body in zip(parts[1::2], parts[2::2], strict=True):
        if name in queries:
            raise ValueError(f"duplicate query name {name}")
        queries[name] = body.strip().rstrip(";")
    return queries


def dsn() -> str:
    env = os.environ.get
    return (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('WAREHOUSE_DB', 'spendguard_wh')} user=bi_reader "
        f"password={env('BI_READER_PASSWORD', '')}"
    )


def write_csv(path: Path, columns: list[str], rows: list[tuple]) -> None:
    blocked = BLOCKED_COLUMNS.intersection(columns)
    if blocked:
        raise ValueError(f"{path.name}: refusing to export {sorted(blocked)}")
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)


def extract(conninfo: str, out_dir: Path, queries: dict[str, str]) -> dict[str, int]:
    """Run every query and write <name>.csv. Return {name: row count}."""
    import psycopg

    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    with psycopg.connect(conninfo) as conn:
        for name, sql in queries.items():
            cur = conn.execute(sql)
            columns = [c.name for c in cur.description]
            rows = cur.fetchall()
            write_csv(out_dir / f"{name}.csv", columns, rows)
            counts[name] = len(rows)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    counts = extract(dsn(), args.out, parse_queries(SQL_FILE.read_text()))
    for name, n in counts.items():
        print(f"{args.out / (name + '.csv')}: {n} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
