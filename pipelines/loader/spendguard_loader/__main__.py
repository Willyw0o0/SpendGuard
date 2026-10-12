"""CLI: python -m spendguard_loader [table ...]

Loads every table when none are named. Prints a JSON summary.
"""

import json
import sys

from .jsonlog import log_context, new_id, setup_logging
from .loader import run


def main(argv: list[str]) -> int:
    setup_logging("loader")
    with log_context(run_id=new_id()):
        results = run(argv or None)
    print(json.dumps([r.as_dict() for r in results], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
