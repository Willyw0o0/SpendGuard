"""Command line entry point.

  python -m spendguard_ml train       fraud model, reports, model file (make train)
  python -m spendguard_ml merchants   merchant description embeddings (make merchants)
"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spendguard_ml", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("train", help="train and evaluate the fraud model")
    sub.add_parser("merchants", help="cluster and categorize merchant descriptions")
    args = parser.parse_args(argv)

    if args.command == "train":
        from .data import load_transactions
        from .train import METRICS_PATH, MODEL_PATH, REPORT_PATH, train

        m = train(load_transactions())
        t = m["test"]["model"]
        print(f"model {m['version']} threshold {m['threshold']}")
        print(
            f"test: PR AUC {m['test']['pr_auc']:.3f}, precision {t['precision']:.3f}, recall {t['recall']:.3f}"
        )
        print(f"wrote {MODEL_PATH}, {REPORT_PATH}, {METRICS_PATH}")
    else:
        from .merchants import main as merchants_main

        merchants_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
