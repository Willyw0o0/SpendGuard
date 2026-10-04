"""Run the real reconciliation against the demo stack.

Needs Postgres with data loaded by `make demo` (or `make pipeline`).
Skips when the databases or the reports schema are not there.
"""

import os
from pathlib import Path

import psycopg
import pytest
from spendguard_reconcile.runner import dsn, load_checks, run_checks

pytestmark = pytest.mark.db

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def env():
    values = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            values[k] = v
    values.update(os.environ)
    old = dict(os.environ)
    os.environ.update(values)
    yield
    os.environ.clear()
    os.environ.update(old)


def test_reconciliation_has_no_unexpected_differences(env):
    app, wh = dsn("APP_DB", "spendguard_app"), dsn("WAREHOUSE_DB", "spendguard_wh")
    try:
        with psycopg.connect(wh, connect_timeout=3) as conn:
            built = conn.execute("SELECT to_regclass('reports.rpt_daily_volume')").fetchone()[0]
            wh_n = conn.execute("SELECT count(*) FROM marts.fct_transactions").fetchone()[0]
        with psycopg.connect(app, connect_timeout=3) as conn:
            app_n = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    except psycopg.Error:
        pytest.skip("warehouse not built, run make demo")
    if built is None or wh_n == 0 or wh_n != app_n:
        pytest.skip("warehouse missing or behind the app database, run make pipeline")

    checks, tol = load_checks()
    results, snapshot = run_checks(checks, tol, app, wh)
    statuses = {r.check.name: r.status for r in results}
    assert "unexpected" not in statuses.values(), statuses
    # Every seeded legacy bug must be found, or the check is not doing its job.
    for name in ("q01_daily_volume", "q03_top_merchants", "q05_fraud_rate_by_category"):
        assert statuses[name] == "explained"
    assert snapshot["app_txns"] == snapshot["wh_txns"]
