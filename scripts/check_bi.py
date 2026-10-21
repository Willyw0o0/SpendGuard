"""Check the BI stack end to end: make check-bi

1. Superset serves the SpendGuard operations dashboard with all 11 charts.
2. Every dataset the dashboard uses has rows, queried through Superset as bi_reader.
3. bi_reader cannot read the pii schema.

Exit code 1 on the first failed check.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboards" / "superset"))
from build_dashboard import BASE, CHARTS, DB_NAME, SLUG, Superset  # noqa: E402

EXPORT = ROOT / "dashboards" / "superset" / "export"


def fail(msg: str) -> None:
    print(f"FAIL {msg}")
    sys.exit(1)


def run_sql(api: Superset, db_id: int, sql: str) -> dict:
    """Run SQL in SQL Lab. Returns the JSON response, or {"error": ...}."""
    resp = api.s.post(
        f"{BASE}/api/v1/sqllab/execute/",
        json={"database_id": db_id, "sql": sql, "schema": "marts", "runAsync": False},
        timeout=60,
    )
    body = resp.json()
    if resp.status_code >= 400:
        return {"error": body.get("message") or body.get("errors") or resp.text[:300]}
    return body


def main() -> int:
    api = Superset(
        BASE, os.environ["SUPERSET_ADMIN_USERNAME"], os.environ["SUPERSET_ADMIN_PASSWORD"]
    )

    charts = api.call("GET", f"dashboard/{SLUG}/charts").json()["result"]
    names = {c["slice_name"] for c in charts}
    expected = {name for name, _, _ in CHARTS}
    if names != expected:
        fail(f"dashboard charts differ: missing {expected - names}, extra {names - expected}")
    print(f"OK   dashboard {SLUG} has {len(names)} charts")

    db_ids = api.find("database", "database_name", DB_NAME)
    if len(db_ids) != 1:
        fail(f"expected one database named {DB_NAME}, found {len(db_ids)}")
    db_id = db_ids[0]

    tables = sorted(
        yaml.safe_load(p.read_text())["table_name"] for p in (EXPORT / "datasets").rglob("*.yaml")
    )
    for table in tables:
        result = run_sql(api, db_id, f"SELECT count(*) AS n FROM marts.{table}")  # noqa: S608
        if "error" in result:
            fail(f"{table}: {result['error']}")
        n = result["data"][0]["n"]
        if n == 0:
            fail(f"{table} is empty; run make demo first")
        print(f"OK   marts.{table}: {n} rows")

    denied = run_sql(api, db_id, "SELECT count(*) FROM pii.pii_users")
    if "permission denied" not in str(denied.get("error", "")):
        fail(f"bi_reader was not denied pii.pii_users: {denied}")
    print("OK   bi_reader is denied pii.pii_users")
    return 0


if __name__ == "__main__":
    sys.exit(main())
