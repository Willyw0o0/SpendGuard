"""Publish step: quality gate and CSV export of each mart.

Exports land in EXPORT_DIR/<run date>/<mart>.csv. Locally that is a Docker
volume. In AWS the same files would go to S3 (see pipelines/aws).
"""

from __future__ import annotations

import csv
from pathlib import Path

import psycopg

from . import settings

CREATE_PUBLISH_LOG_SQL = """
CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.publish_log (
    publish_id   bigserial PRIMARY KEY,
    mart         text NOT NULL,
    run_date     date NOT NULL,
    row_count    integer NOT NULL,
    file_path    text NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now()
)
"""


class EmptyMartError(RuntimeError):
    pass


def export_mart(
    mart: str, run_date: str, export_dir: str | None = None, dsn: str | None = None
) -> dict:
    """Check the mart has rows, write it to CSV, and log the export. Return a summary."""
    if mart not in settings.PUBLISH_MARTS:
        raise ValueError(f"{mart} is not a publishable mart")
    out_dir = Path(export_dir or settings.EXPORT_DIR) / run_date
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{mart}.csv"
    with psycopg.connect(dsn or settings.warehouse_dsn()) as conn:
        # mart is checked against a fixed list above, so it is safe in the SQL text.
        cur = conn.execute(f"SELECT * FROM marts.{mart}")  # noqa: S608
        rows = cur.fetchall()
        if not rows:
            # Quality gate: never publish an empty mart. Failing alerts someone.
            raise EmptyMartError(f"marts.{mart} is empty, refusing to publish")
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([d.name for d in cur.description])
            writer.writerows(rows)
        conn.execute(CREATE_PUBLISH_LOG_SQL)
        conn.execute(
            "INSERT INTO ops.publish_log (mart, run_date, row_count, file_path) VALUES (%s, %s, %s, %s)",
            (mart, run_date, len(rows), str(path)),
        )
    return {"mart": mart, "rows": len(rows), "path": str(path)}
