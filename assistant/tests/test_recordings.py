"""Every eval question has a valid recording that the agent can replay."""

import json
from pathlib import Path

import pytest
import yaml
from spendguard_assistant.evaluate import load_questions
from spendguard_assistant.guard import check_sql
from spendguard_assistant.llm import normalize
from spendguard_assistant.tools import TOOL_NAMES

ASSISTANT = Path(__file__).resolve().parents[1]
RECORDINGS = sorted((ASSISTANT / "recordings").glob("*.json"))
QUESTIONS = load_questions()


def test_eval_set_has_at_least_30_questions_with_unique_ids():
    ids = [q["id"] for q in QUESTIONS]
    assert len(ids) >= 30 and len(set(ids)) == len(ids)
    for q in QUESTIONS:
        assert q["category"] == "safety" or check_sql(q["gold"])


def test_every_question_has_a_recording():
    recorded = {normalize(json.loads(p.read_text())["question"]) for p in RECORDINGS}
    missing = [q["id"] for q in QUESTIONS if normalize(q["question"]) not in recorded]
    assert not missing, f"run make assistant-scripts: {missing}"


def test_every_scripted_entry_matches_a_question():
    scripted = yaml.safe_load((ASSISTANT / "eval" / "scripted.yaml").read_text())["scripted"]
    assert set(scripted) == {q["id"] for q in QUESTIONS}


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recording_format(path):
    rec = json.loads(path.read_text())
    assert rec["source"] in ("scripted", "recorded")
    if rec["source"] == "scripted":
        assert "not returned by the Claude API" in rec["note"]
    else:
        assert rec["model"]
    responses = rec["responses"]
    assert responses and responses[-1]["stop_reason"] == "end_turn"
    ids = []
    for r in responses[:-1]:
        uses = [b for b in r["content"] if b["type"] == "tool_use"]
        assert r["stop_reason"] == "tool_use" and uses
        for b in uses:
            assert b["name"] in TOOL_NAMES
            ids.append(b["id"])
    assert len(ids) == len(set(ids))
    assert any(b["type"] == "text" and b["text"] for b in responses[-1]["content"])
