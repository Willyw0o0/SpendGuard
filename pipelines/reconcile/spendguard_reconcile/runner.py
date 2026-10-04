"""Load checks.yaml, run both sides of every check, and compare them."""

from __future__ import annotations

import os
import re
from decimal import Decimal
from pathlib import Path

import psycopg
import yaml
from psycopg.rows import dict_row

from .compare import Check, Result, compare

ROOT = Path(__file__).resolve().parents[3]
CHECKS_FILE = Path(__file__).resolve().parents[1] / "checks.yaml"
LEGACY_DIR = ROOT / "pipelines" / "legacy_sql"

# Only schema.table names, so a typo in checks.yaml cannot inject SQL.
MODEL_NAME = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")


def load_checks(path: Path = CHECKS_FILE) -> tuple[list[Check], Decimal]:
    config = yaml.safe_load(path.read_text())
    checks = []
    for c in config["checks"]:
        if not MODEL_NAME.match(c["model"]):
            raise ValueError(f"bad model name in checks.yaml: {c['model']!r}")
        checks.append(Check(**c))
    return checks, Decimal(str(config.get("tolerance", "0.01")))


def dsn(db_var: str, default_db: str) -> str:
    env = os.environ.get
    return (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env(db_var, default_db)} user={env('POSTGRES_USER', 'spendguard')} "
        f"password={env('POSTGRES_PASSWORD', '')}"
    )


def fetch(conn: psycopg.Connection, sql: str) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql)
        return cur.fetchall()


def run_checks(
    checks: list[Check], tolerance: Decimal, app_dsn: str, wh_dsn: str
) -> tuple[list[Result], dict]:
    results = []
    # Read only sessions: the reconcile job must never change data.
    with psycopg.connect(app_dsn) as app, psycopg.connect(wh_dsn) as wh:
        app.read_only = True
        wh.read_only = True
        snapshot = {
            "app_txns": fetch(app, "SELECT count(*) AS n FROM transactions")[0]["n"],
            "wh_txns": fetch(wh, "SELECT count(*) AS n FROM marts.fct_transactions")[0]["n"],
        }
        for check in checks:
            legacy_sql = (LEGACY_DIR / f"{check.name}.sql").read_text()
            legacy = fetch(app, legacy_sql)
            new = fetch(wh, f"SELECT * FROM {check.model}")  # noqa: S608 (name validated above)
            results.append(compare(check, legacy, new, tolerance))
    return results, snapshot
