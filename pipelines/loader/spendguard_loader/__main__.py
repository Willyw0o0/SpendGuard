"""CLI: python -m spendguard_loader [table ...]

Loads every table when none are named. Prints a JSON summary.
"""

import json
import logging
import sys

from .loader import run


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    results = run(argv or None)
    print(json.dumps([r.as_dict() for r in results], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
