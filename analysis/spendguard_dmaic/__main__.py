"""python -m spendguard_dmaic: run the DMAIC study and print the design table."""

from __future__ import annotations

import sys

from .study import DOC_PATH, RESULTS_PATH, run


def main() -> int:
    report = run()
    for r in report["policies"]:
        print(
            f"{r['policy']['name']:<48} median {r['median_hours']:>5} h  "
            f"p90 {r['p90_hours']:>5} h  fraud caught {r['fraud_caught']:>3}  "
            f"analyst {r['analyst_hours']:>5} h"
        )
    print(f"wrote {RESULTS_PATH.relative_to(DOC_PATH.parents[1])} and filled {DOC_PATH.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
