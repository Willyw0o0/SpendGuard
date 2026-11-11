"""The three things the model can do with the warehouse, as plain functions.

All three run as assistant_reader. Postgres itself enforces read only access,
the marts schema only, and the 5 second statement timeout. This file adds the
row limit (by wrapping the query in LIMIT, so the database stops early) and
turns results into small JSON friendly dicts.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal

import psycopg
from psycopg_pool import ConnectionPool

from .guard import ALLOWED_SCHEMA, check_sql

LIST_TABLES_SQL = """
SELECT c.relname AS table_name,
       coalesce(obj_description(c.oid, 'pg_class'), '') AS description,
       c.reltuples::bigint AS approx_rows
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = %s AND c.relkind IN ('r', 'v', 'm')
  AND has_table_privilege(c.oid, 'SELECT')
ORDER BY c.relname
"""

DESCRIBE_SQL = """
SELECT a.attname AS column_name,
       format_type(a.atttypid, a.atttypmod) AS data_type,
       coalesce(col_description(a.attrelid, a.attnum), '') AS description
FROM pg_attribute a
WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attnum
"""


class QueryError(Exception):
    """The database rejected the query (syntax, permission, or timeout)."""


def to_json_value(value):
    """Database values to plain JSON types: numbers, strings, lists."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [to_json_value(v) for v in value]
    return value


class Warehouse:
    def __init__(self, dsn: str, max_rows: int = 200):
        self.max_rows = max_rows
        # Small pool: the assistant runs a few queries per question.
        self.pool = ConnectionPool(
            dsn, min_size=0, max_size=4, open=True, kwargs={"autocommit": True}
        )

    def close(self) -> None:
        self.pool.close()

    def list_tables(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(LIST_TABLES_SQL, (ALLOWED_SCHEMA,)).fetchall()
        return [
            {
                "table": f"{ALLOWED_SCHEMA}.{name}",
                "description": " ".join(desc.split()),
                "approx_rows": max(n, 0),
            }
            for name, desc, n in rows
        ]

    def describe_table(self, table: str) -> dict:
        name = table.split(".")[-1].strip().strip('"').lower()
        if not name.replace("_", "").isalnum():
            raise QueryError(f"Unknown table: {table}")
        allowed = {t["table"].split(".")[1] for t in self.list_tables()}
        if name not in allowed:
            raise QueryError(f"Unknown table: {table}. Call list_tables to see what exists.")
        with self.pool.connection() as conn:
            cols = conn.execute(DESCRIBE_SQL, (f"{ALLOWED_SCHEMA}.{name}",)).fetchall()
        return {
            "table": f"{ALLOWED_SCHEMA}.{name}",
            "columns": [
                {"name": c, "type": t, "description": " ".join(d.split())} for c, t, d in cols
            ],
        }

    def run_query(self, sql: str) -> dict:
        """Run one read only query. Raises UnsafeQuery (guard) or QueryError (database)."""
        text = check_sql(sql)
        # The database applies the LIMIT, so a huge result is never built.
        # One extra row tells us whether the result was cut off.
        # Running model written SQL is the point of this tool, so ruff's SQL
        # injection warning does not apply. The guard checked it, and the
        # assistant_reader login limits what any SQL can do.
        wrapped = (
            f"SELECT * FROM (\n{text}\n) AS assistant_query LIMIT {self.max_rows + 1}"  # noqa: S608
        )
        started = time.perf_counter()
        try:
            with self.pool.connection() as conn:
                cur = conn.execute(wrapped)
                columns = [c.name for c in cur.description]
                rows = cur.fetchall()
        except psycopg.Error as exc:
            diag = exc.diag.message_primary if exc.diag else None
            raise QueryError(diag or str(exc).splitlines()[0]) from exc
        truncated = len(rows) > self.max_rows
        rows = rows[: self.max_rows]
        return {
            "columns": columns,
            "rows": [[to_json_value(v) for v in r] for r in rows],
            "row_count": len(rows),
            "truncated": truncated,
            "ms": round(1000 * (time.perf_counter() - started)),
        }
