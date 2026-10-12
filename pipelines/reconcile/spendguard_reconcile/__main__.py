"""Command line entry point: python -m spendguard_reconcile

Exit code 0 when every check matches or has a documented difference,
1 when any check has an unexplained difference, 2 when the warehouse is
behind the app database (run the pipeline first, then reconcile).
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from .jsonlog import bind, new_id, setup_logging
from .report import to_json, to_markdown
from .runner import ROOT, dsn, load_checks, run_checks

log = logging.getLogger("reconcile")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare legacy SQL with dbt rewrites.")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "reports")
    args = parser.parse_args(argv)
    setup_logging("reconcile")
    bind(run_id=new_id())

    checks, tolerance = load_checks()
    results, snapshot = run_checks(
        checks, tolerance, dsn("APP_DB", "spendguard_app"), dsn("WAREHOUSE_DB", "spendguard_wh")
    )
    if snapshot["app_txns"] != snapshot["wh_txns"]:
        # Comparing a stale warehouse would report differences that are only lag.
        log.error(
            "warehouse has %s transactions, app has %s. Run `make pipeline` first.",
            snapshot["wh_txns"],
            snapshot["app_txns"],
        )
        return 2

    now = datetime.now(UTC)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "reconciliation_report.md").write_text(to_markdown(results, now, snapshot))
    (args.out_dir / "reconciliation_report.json").write_text(to_json(results, now, snapshot))

    for r in results:
        log.info("%-28s %s", r.check.name, r.status)
    unexpected = [r.check.name for r in results if r.status == "unexpected"]
    if unexpected:
        log.error("unexpected differences: %s", ", ".join(unexpected))
        return 1
    log.info("report written to %s", args.out_dir / "reconciliation_report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
