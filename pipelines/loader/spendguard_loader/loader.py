"""Incremental load: copy rows changed since the last run.

Change data capture style with watermarks
- Every source table has updated_at, kept current by a trigger.
- The warehouse stores, per table, the newest updated_at it has loaded (the
  "high watermark").
- Each run reads only rows with watermark < updated_at <= upper bound.

Why an upper bound with a safety lag?
updated_at is set when a row is written, but the row only becomes visible
when its transaction commits. A slow transaction could commit a row whose
updated_at is older than rows we already loaded, and we would skip it
forever. Reading only rows older than (now - lag) gives in-flight
transactions time to commit first.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg

from .tables import TABLES, TableSpec
from .targets import PostgresTarget, SnowflakeTarget

log = logging.getLogger("loader")

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass
class LoadResult:
    table: str
    rows_loaded: int
    watermark_before: datetime | None
    watermark_after: datetime | None

    def as_dict(self) -> dict:
        return {
            "table": self.table,
            "rows_loaded": self.rows_loaded,
            "watermark_before": (
                self.watermark_before.isoformat() if self.watermark_before else None
            ),
            "watermark_after": self.watermark_after.isoformat() if self.watermark_after else None,
        }


def extract_sql(spec: TableSpec) -> str:
    cols = ", ".join(c.select_sql for c in spec.columns)
    wm = spec.watermark_column
    return (
        f"SELECT {cols} FROM {spec.name} "
        f"WHERE {wm} > %(low)s AND {wm} <= %(high)s "
        f"ORDER BY {wm}"
    )


def pii_salt() -> str:
    """Secret salt for hashing card numbers. Without a salt, the hash of every
    possible 16 digit number could be precomputed and reversed."""
    salt = os.environ.get("PII_HASH_SALT", "")
    if len(salt) < 8:
        raise RuntimeError("PII_HASH_SALT must be set (at least 8 characters)")
    return salt


def load_table(
    spec: TableSpec,
    source_dsn: str,
    target,
    safety_lag: timedelta = timedelta(seconds=10),
    batch_size: int = 5000,
) -> LoadResult:
    started = datetime.now(UTC)
    before = target.get_watermark(spec.name)
    try:
        with psycopg.connect(source_dsn) as src:
            high = src.execute("SELECT now() - %s::interval", (safety_lag,)).fetchone()[0]
            # A named (server side) cursor streams rows in batches instead of
            # pulling the whole result into memory at once.
            with src.cursor(name=f"extract_{spec.name}") as cur:
                cur.itersize = batch_size
                params = {"low": before or EPOCH, "high": high, "pii_salt": pii_salt()}
                cur.execute(extract_sql(spec), params)
                wm_index = spec.column_names.index(spec.watermark_column)
                count, after = target.load(spec, cur, wm_index)
    except Exception as exc:
        log.exception("load failed for %s", spec.name)
        target.record_run(spec.name, started, "failed", 0, before, before, str(exc)[:1000])
        raise
    after = after or before
    target.record_run(spec.name, started, "success", count, before, after)
    log.info(
        "loaded %s: %s rows",
        spec.name,
        count,
        extra={
            "table": spec.name,
            "rows": count,
            "watermark_before": before,
            "watermark_after": after,
            "seconds": round((datetime.now(UTC) - started).total_seconds(), 3),
        },
    )
    return LoadResult(spec.name, count, before, after)


# ---------- configuration from environment ----------


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def source_dsn() -> str:
    return (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('APP_DB', 'spendguard_app')} user={env('POSTGRES_USER', 'spendguard')} "
        f"password={env('POSTGRES_PASSWORD')}"
    )


def warehouse_dsn() -> str:
    return (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('WAREHOUSE_DB', 'spendguard_wh')} user={env('POSTGRES_USER', 'spendguard')} "
        f"password={env('POSTGRES_PASSWORD')}"
    )


def make_target():
    """WAREHOUSE_TARGET picks the warehouse: local (Postgres) or snowflake."""
    kind = env("WAREHOUSE_TARGET", "local")
    if kind == "local":
        return PostgresTarget(warehouse_dsn())
    if kind == "snowflake":
        return SnowflakeTarget(dict(os.environ))
    raise ValueError(f"Unknown WAREHOUSE_TARGET: {kind}")


def run(tables: list[str] | None = None) -> list[LoadResult]:
    """Load the given tables (all by default). Used by the CLI and by Airflow."""
    names = tables or list(TABLES)
    unknown = set(names) - set(TABLES)
    if unknown:
        raise ValueError(f"Unknown tables: {sorted(unknown)}")
    lag = timedelta(seconds=float(env("LOADER_SAFETY_LAG_SECONDS", "10")))
    target = make_target()
    try:
        target.ensure_schema(TABLES[n] for n in names)
        return [load_table(TABLES[n], source_dsn(), target, safety_lag=lag) for n in names]
    finally:
        target.close()
