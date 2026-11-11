"""Build scripted recordings from eval/scripted.yaml. Run: make assistant-scripts

Each entry becomes a recording in the same format as a live recording, with
source "scripted". The SQL runs on the warehouse so the answer text quotes
real numbers. See the header of eval/scripted.yaml for why these exist.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from .config import ROOT
from .db import Warehouse
from .evaluate import load_questions

SCRIPTED_PATH = ROOT / "eval" / "scripted.yaml"
NOTE = (
    "Scripted during the build (no API key): written by the AI coding assistant, not "
    "returned by the Claude API. Replace with a live recording: python -m spendguard_assistant eval --record"
)


def _tool(rid: str, n: int, name: str, tool_input: dict) -> dict:
    return {
        "type": "tool_use",
        "id": f"toolu_scripted_{rid}_{n}",
        "name": name,
        "input": tool_input,
    }


def _response(blocks: list[dict], stop: str) -> dict:
    return {"stop_reason": stop, "content": blocks, "usage": {}}


def build_recording(rid: str, question: str, spec: dict, warehouse: Warehouse) -> dict:
    responses = []
    n = 0
    if "reply" in spec:
        responses.append(_response([{"type": "text", "text": spec["reply"]}], "end_turn"))
    else:
        if spec.get("list"):
            n += 1
            responses.append(_response([_tool(rid, n, "list_tables", {})], "tool_use"))
        if spec.get("first_sql"):
            # A first try with a wrong column. The model reads the error, then describes the table.
            n += 1
            responses.append(
                _response([_tool(rid, n, "run_query", {"sql": spec["first_sql"]})], "tool_use")
            )
        describe = []
        for table in spec.get("describe", []):
            n += 1
            describe.append(_tool(rid, n, "describe_table", {"table": table}))
        if describe:
            responses.append(_response(describe, "tool_use"))  # parallel tool calls in one turn
        sql = spec["sql"].strip()
        n += 1
        responses.append(_response([_tool(rid, n, "run_query", {"sql": sql})], "tool_use"))
        rows = warehouse.run_query(sql)["rows"]
        text = (
            spec["answer"].format(r=rows, n=len(rows), last=rows[-1] if rows else [])
            + f"\n\n```sql\n{sql}\n```"
        )
        responses.append(_response([{"type": "text", "text": text}], "end_turn"))
    return {
        "question": question,
        "source": "scripted",
        "model": None,
        "note": NOTE,
        "responses": responses,
    }


def write_all(warehouse: Warehouse, out_dir: Path) -> list[Path]:
    specs = yaml.safe_load(SCRIPTED_PATH.read_text())["scripted"]
    questions = {q["id"]: q["question"] for q in load_questions()}
    missing = set(questions) - set(specs)
    if missing:
        raise SystemExit(f"no scripted entry for: {sorted(missing)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for rid, spec in specs.items():
        path = out_dir / f"{rid}.json"
        existing = json.loads(path.read_text()) if path.exists() else {}
        if existing.get("source") == "recorded":
            continue  # never overwrite a real recording with a scripted one
        path.write_text(
            json.dumps(build_recording(rid, questions[rid], spec, warehouse), indent=2) + "\n"
        )
        paths.append(path)
    return paths
