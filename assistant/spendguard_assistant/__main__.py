"""Command line entry point.

  python -m spendguard_assistant ask "How many cardholders do we have?"
  python -m spendguard_assistant eval [--record] [--only q01_total_transactions]
  python -m spendguard_assistant scripts     rebuild scripted recordings
"""

from __future__ import annotations

import argparse
import sys

from .agent import Assistant
from .config import Settings
from .db import Warehouse
from .jsonlog import setup_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="spendguard_assistant", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_ask = sub.add_parser("ask", help="answer one question")
    p_ask.add_argument("question")
    p_eval = sub.add_parser("eval", help="run the eval set and write assistant/reports")
    p_eval.add_argument(
        "--record", action="store_true", help="live mode: save each run as a recording"
    )
    p_eval.add_argument("--only", nargs="*", help="question ids to run")
    p_eval.add_argument(
        "--min-accuracy", type=float, default=0.8, help="exit 1 below this (default 0.8)"
    )
    sub.add_parser("scripts", help="rebuild scripted recordings from eval/scripted.yaml")
    args = parser.parse_args(argv)

    setup_logging("assistant")
    settings = Settings()
    warehouse = Warehouse(settings.dsn, settings.max_rows)
    try:
        if args.command == "scripts":
            from .scripted import write_all

            paths = write_all(warehouse, settings.recordings_dir)
            print(f"wrote {len(paths)} scripted recordings to {settings.recordings_dir}")
            return 0

        from .llm import make_model

        model = make_model(settings, record=getattr(args, "record", False))
        assistant = Assistant(model, warehouse, settings.max_turns)
        if args.command == "ask":
            answer = assistant.ask(args.question)
            print(answer.text)
            for row in answer.rows[:20]:
                print("  ", row)
            return 0 if answer.outcome == "answered" else 1
        return run_eval_command(args, settings, assistant, warehouse, model)
    finally:
        warehouse.close()


def run_eval_command(args, settings, assistant, warehouse, model) -> int:
    from collections import Counter

    from .evaluate import load_questions, now, run_eval, write_report

    questions = load_questions()
    if args.only:
        questions = [q for q in questions if q["id"] in args.only]

    def save(q, answer):
        if getattr(model, "save", None) and answer.outcome != "error":
            model.save(q["id"], q["question"])

    sources: Counter = Counter()
    if settings.mode == "recorded":
        for q in questions:
            if model.has(q["question"]):
                sources[model.recording_for(q["question"])["source"]] += 1
    results = run_eval(assistant, warehouse, questions, on_answer=save if args.record else None)
    meta = {"generated_at": now(), "mode": settings.mode, "model": settings.model,
            "effort": settings.effort, "sources": dict(sources)}  # fmt: skip
    s = write_report(results, meta)
    print(f"accuracy {s['passed']}/{s['total']} ({100 * s['accuracy']:.1f}%), mode {settings.mode}")
    for r in results:
        if not r.passed:
            print(f"  FAIL {r.id}: {r.reason}")
    return 0 if s["accuracy"] >= args.min_accuracy else 1


if __name__ == "__main__":
    sys.exit(main())
