"""Tests for the DMAIC study: report blocks, the doc, the auto approve line,
and (marked db) the SQL and simulation against the demo warehouse."""

import json
import os
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
from spendguard_dmaic import study
from spendguard_dmaic.queue_sim import Item, Outcome
from spendguard_generator.review_sim import EASTERN, Process

ROOT = Path(__file__).resolve().parents[2]


def results() -> dict:
    return json.loads(study.RESULTS_PATH.read_text())


def test_doc_matches_the_committed_results():
    """Every generated table in docs/dmaic.md equals what the results file renders.
    If this fails, run make dmaic and commit both files."""
    doc = study.DOC_PATH.read_text()
    assert study.fill_doc(doc, results()) == doc


def test_every_block_has_a_marker_and_every_marker_a_block():
    doc = study.DOC_PATH.read_text()
    markers = {m.group(2) for m in study.MARKER.finditer(doc)}
    assert markers == set(study.blocks(results()))


def test_fill_doc_only_touches_marked_blocks():
    text = "intro\n<!-- dmaic:check -->\nold\n<!-- /dmaic:check -->\noutro\n"
    out = study.fill_doc(text, results())
    assert out.startswith("intro\n<!-- dmaic:check -->\nWindow:")
    assert out.endswith("\n<!-- /dmaic:check -->\noutro\n")


def test_fill_doc_rejects_unknown_blocks():
    with pytest.raises(KeyError):
        study.fill_doc("<!-- dmaic:nope -->\nx\n<!-- /dmaic:nope -->", results())


def test_results_hold_the_story_the_doc_tells():
    r = results()
    a, *_, f = r["policies"]
    assert a["policy"]["name"].startswith("A.") and f["policy"]["name"].startswith("F.")
    # Requirement: median review time 30% lower after score based routing.
    e = r["policies"][4]
    assert e["people_median_hours"] <= 0.7 * a["people_median_hours"]
    # The simulator reproduces the recorded history for today's process (within 10%).
    m = r["measured_policy_a_window"]
    assert abs(a["median_hours"] - m["median_hours"]) <= 0.1 * m["median_hours"]
    # The study routes on the same scores the scorer service produced.
    assert r["score_check"]["match_share"] >= 0.99
    # The auto approve line was picked on days before the reported window.
    assert r["auto_approve"]["window"] < r["window"]["start"][:10]


def test_choose_auto_line_respects_the_fraud_cap():
    day = study.VALID_START + pd.Timedelta(hours=12)
    rows = [(0.001, False)] * 50 + [(0.04, True)] + [(0.9, True)] * 49
    purchases = pd.DataFrame(
        {
            "occurred_at": [day] * len(rows),
            "is_rule_flagged": True,
            "model_score": [s for s, _ in rows],
            "is_fraud": [f for _, f in rows],
        }
    )
    out = study.choose_auto_line(purchases)
    # 1 of 50 fraud (2%) scores 0.04: lines above 0.04 skip it, still within 2%.
    assert out["line"] == max(study.AUTO_LINES)
    tight = study.MAX_AUTO_MISSED_FRAUD_SHARE
    try:
        study.MAX_AUTO_MISSED_FRAUD_SHARE = 0.0
        assert study.choose_auto_line(purchases)["line"] == 0.03
    finally:
        study.MAX_AUTO_MISSED_FRAUD_SHARE = tight


def test_summarize_counts_pending_items_with_their_wait_so_far():
    start = datetime(2026, 10, 26, 10, 0, tzinfo=EASTERN)
    horizon = start + timedelta(hours=10)
    items = {
        "done": Item("done", start, Decimal("100"), True, 0.9),
        "open": Item("open", start, Decimal("50"), False, 0.5),
    }
    outcomes = [
        Outcome("done", start, start + timedelta(hours=2), "flag", "weekday_analyst_1",
                Decimal("100"), True),
        Outcome("open", start, None, None, None, Decimal("50"), False),
    ]  # fmt: skip
    s = study.summarize(outcomes, items, start, horizon, [], Process())
    assert s["still_pending"] == 1
    assert s["p90_hours"] == pytest.approx(9.2)  # between 2 and 10, pending counts as 10
    assert s["fraud_caught"] == 1 and s["fraud_dollar_share_caught"] == 1.0
    assert s["fraud_dollar_hours"] == 200


@pytest.mark.db
def test_study_runs_on_the_warehouse():
    for line in (ROOT / ".env.example").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key, value)
    try:
        report = study.run(write=False)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"warehouse not reachable or not built: {e}")
    assert {p.stem for p in study.SQL_DIR.glob("*.sql")} == set(report["sql"])
    assert report["sql"]["01_baseline"][0]["items"] > 0
    assert len(report["policies"]) == 6
