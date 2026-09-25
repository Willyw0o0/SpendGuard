"""Warehouse targets: local Postgres (default) and Snowflake.

Both targets do the same three steps inside one warehouse transaction:
1. Bulk load the changed rows into a temporary stage table.
2. Merge the stage into raw.<table> on the primary key. A row is only
   overwritten by a newer version (higher updated_at), never an older one.
3. Move the watermark to the newest updated_at that was loaded.
Because all three commit together, a failed run leaves no partial data and no
moved watermark. The next run simply tries again. That is what makes reruns safe.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from .tables import TableSpec

SCHEMA = "raw"
WATERMARKS = f"{SCHEMA}._load_watermarks"
RUNS = f"{SCHEMA}._load_runs"


# ---------- SQL builders (pure functions, unit tested) ----------


def pg_create_table_sql(spec: TableSpec) -> str:
    cols = ",\n    ".join(f"{c.name} {c.pg_type}" for c in spec.columns)
    return (
        f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{spec.name} (\n    {cols},\n"
        f"    _loaded_at timestamptz NOT NULL DEFAULT now(),\n"
        f"    PRIMARY KEY ({spec.primary_key})\n)"
    )


def pg_merge_sql(spec: TableSpec, stage: str) -> str:
    """INSERT ... ON CONFLICT DO UPDATE is Postgres' upsert."""
    cols = ", ".join(spec.column_names)
    updates = ",\n    ".join(
        f"{c} = EXCLUDED.{c}" for c in spec.column_names if c != spec.primary_key
    )
    wm = spec.watermark_column
    return (
        f"INSERT INTO {SCHEMA}.{spec.name} ({cols}, _loaded_at)\n"
        f"SELECT {cols}, now() FROM {stage}\n"
        f"ON CONFLICT ({spec.primary_key}) DO UPDATE SET\n    {updates},\n"
        f"    _loaded_at = EXCLUDED._loaded_at\n"
        # Guard: never replace a newer row with an older copy.
        f"WHERE {SCHEMA}.{spec.name}.{wm} < EXCLUDED.{wm}"
    )


def sf_merge_sql(spec: TableSpec, stage: str) -> str:
    """Snowflake has no ON CONFLICT, so it uses the standard MERGE statement."""
    table = f"{SCHEMA.upper()}.{spec.name.upper()}"
    pk = spec.primary_key
    wm = spec.watermark_column
    non_key = [c for c in spec.column_names if c != pk]
    set_sql = ", ".join(f"t.{c} = s.{c}" for c in non_key)
    cols = ", ".join(spec.column_names)
    vals = ", ".join(f"s.{c}" for c in spec.column_names)
    return (
        f"MERGE INTO {table} AS t\n"
        f"USING {stage} AS s\n"
        f"ON t.{pk} = s.{pk}\n"
        f"WHEN MATCHED AND s.{wm} > t.{wm} THEN UPDATE SET {set_sql}, t._loaded_at = CURRENT_TIMESTAMP()\n"
        f"WHEN NOT MATCHED THEN INSERT ({cols}, _loaded_at) VALUES ({vals}, CURRENT_TIMESTAMP())"
    )


def sf_create_table_sql(spec: TableSpec) -> str:
    cols = ",\n    ".join(f"{c.name} {c.sf_type}" for c in spec.columns)
    return (
        f"CREATE TABLE IF NOT EXISTS {SCHEMA.upper()}.{spec.name.upper()} (\n    {cols},\n"
        f"    _loaded_at TIMESTAMP_TZ DEFAULT CURRENT_TIMESTAMP(),\n"
        f"    PRIMARY KEY ({spec.primary_key})\n)"
    )


# ---------- Postgres target ----------


class PostgresTarget:
    name = "postgres"

    def __init__(self, dsn: str) -> None:
        import psycopg

        self.conn = psycopg.connect(dsn)

    def ensure_schema(self, specs: Iterable[TableSpec]) -> None:
        with self.conn.transaction():
            self.conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            self.conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {WATERMARKS} (
                    table_name     text PRIMARY KEY,
                    high_watermark timestamptz NOT NULL,
                    updated_at     timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            self.conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {RUNS} (
                    run_id           bigserial PRIMARY KEY,
                    table_name       text NOT NULL,
                    started_at       timestamptz NOT NULL,
                    finished_at      timestamptz NOT NULL DEFAULT now(),
                    status           text NOT NULL CHECK (status IN ('success', 'failed')),
                    rows_loaded      integer NOT NULL DEFAULT 0,
                    watermark_before timestamptz,
                    watermark_after  timestamptz,
                    error            text
                )
                """
            )
            for spec in specs:
                self.conn.execute(pg_create_table_sql(spec))

    def get_watermark(self, table: str) -> datetime | None:
        row = self.conn.execute(
            f"SELECT high_watermark FROM {WATERMARKS} WHERE table_name = %s", (table,)
        ).fetchone()
        self.conn.commit()
        return row[0] if row else None

    def load(
        self, spec: TableSpec, rows: Iterable[tuple], watermark_index: int
    ) -> tuple[int, datetime | None]:
        """Stage, merge, and move the watermark in one transaction."""
        stage = f"stage_{spec.name}"
        count = 0
        newest: datetime | None = None
        with self.conn.transaction():
            # Temp table: private to this session, dropped at commit.
            self.conn.execute(
                f"CREATE TEMP TABLE {stage} (LIKE {SCHEMA}.{spec.name} INCLUDING DEFAULTS) ON COMMIT DROP"
            )
            cols = ", ".join(spec.column_names)
            # COPY is Postgres' bulk load path, far faster than row by row INSERTs.
            with self.conn.cursor().copy(f"COPY {stage} ({cols}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)
                    count += 1
                    wm = row[watermark_index]
                    if newest is None or wm > newest:
                        newest = wm
            if count:
                self.conn.execute(pg_merge_sql(spec, stage))
                self.conn.execute(
                    f"""
                    INSERT INTO {WATERMARKS} (table_name, high_watermark) VALUES (%s, %s)
                    ON CONFLICT (table_name) DO UPDATE
                    SET high_watermark = EXCLUDED.high_watermark, updated_at = now()
                    """,
                    (spec.name, newest),
                )
        return count, newest

    def record_run(
        self, table: str, started_at, status: str, rows: int, before, after, error=None
    ) -> None:
        with self.conn.transaction():
            self.conn.execute(
                f"""
                INSERT INTO {RUNS} (table_name, started_at, status, rows_loaded,
                                    watermark_before, watermark_after, error)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (table, started_at, status, rows, before, after, error),
            )

    def close(self) -> None:
        self.conn.close()


# ---------- Snowflake target ----------


class SnowflakeTarget:  # pragma: no cover (needs a Snowflake account; SQL is unit tested)
    """Same contract as PostgresTarget, using MERGE. Install snowflake-connector-python to use it."""

    name = "snowflake"

    def __init__(self, settings: dict) -> None:
        import snowflake.connector

        self.conn = snowflake.connector.connect(
            account=settings["SNOWFLAKE_ACCOUNT"],
            user=settings["SNOWFLAKE_USER"],
            password=settings["SNOWFLAKE_PASSWORD"],
            role=settings["SNOWFLAKE_ROLE"],
            warehouse=settings["SNOWFLAKE_WAREHOUSE"],
            database=settings["SNOWFLAKE_DATABASE"],
            autocommit=False,
        )

    def _exec(self, sql: str, params=None):
        cur = self.conn.cursor()
        cur.execute(sql, params)
        return cur

    def ensure_schema(self, specs: Iterable[TableSpec]) -> None:
        self._exec(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA.upper()}")
        self._exec(
            f"CREATE TABLE IF NOT EXISTS {WATERMARKS.upper()} "
            "(table_name VARCHAR PRIMARY KEY, high_watermark TIMESTAMP_TZ, updated_at TIMESTAMP_TZ)"
        )
        self._exec(
            f"CREATE TABLE IF NOT EXISTS {RUNS.upper()} (run_id INTEGER AUTOINCREMENT, table_name VARCHAR, "
            "started_at TIMESTAMP_TZ, finished_at TIMESTAMP_TZ DEFAULT CURRENT_TIMESTAMP(), status VARCHAR, "
            "rows_loaded INTEGER, watermark_before TIMESTAMP_TZ, watermark_after TIMESTAMP_TZ, error VARCHAR)"
        )
        for spec in specs:
            self._exec(sf_create_table_sql(spec))
        self.conn.commit()

    def get_watermark(self, table: str):
        row = self._exec(
            f"SELECT high_watermark FROM {WATERMARKS.upper()} WHERE table_name = %s", (table,)
        ).fetchone()
        return row[0] if row else None

    def load(self, spec: TableSpec, rows: Iterable[tuple], watermark_index: int):
        stage = f"STAGE_{spec.name.upper()}"
        rows = list(rows)
        if not rows:
            return 0, None
        newest = max(r[watermark_index] for r in rows)
        cols = ", ".join(spec.column_names)
        marks = ", ".join(["%s"] * len(spec.columns))
        try:
            self._exec(f"CREATE TEMPORARY TABLE {stage} LIKE {SCHEMA.upper()}.{spec.name.upper()}")
            self.conn.cursor().executemany(f"INSERT INTO {stage} ({cols}) VALUES ({marks})", rows)
            self._exec(sf_merge_sql(spec, stage))
            self._exec(
                f"MERGE INTO {WATERMARKS.upper()} w USING (SELECT %s AS t, %s AS h) s ON w.table_name = s.t "
                "WHEN MATCHED THEN UPDATE SET high_watermark = s.h, updated_at = CURRENT_TIMESTAMP() "
                "WHEN NOT MATCHED THEN INSERT (table_name, high_watermark, updated_at) "
                "VALUES (s.t, s.h, CURRENT_TIMESTAMP())",
                (spec.name, newest),
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return len(rows), newest

    def record_run(self, table, started_at, status, rows, before, after, error=None) -> None:
        self._exec(
            f"INSERT INTO {RUNS.upper()} (table_name, started_at, status, rows_loaded, "
            "watermark_before, watermark_after, error) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (table, started_at, status, rows, before, after, error),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
