"""The committed model file, its metrics, and the model card must agree."""

import json
import re
from pathlib import Path

import joblib
import pytest
from spendguard_ml.features import FEATURE_NAMES

ML = Path(__file__).resolve().parents[1]
MODEL = ML / "models" / "fraud_model.joblib"


@pytest.fixture(scope="module")
def artifact():
    return joblib.load(MODEL)


@pytest.fixture(scope="module")
def metrics():
    return json.loads((ML / "reports" / "metrics.json").read_text())


def test_model_file_has_everything_the_scorer_needs(artifact):
    assert set(artifact) >= {"model", "features", "threshold", "medians", "version"}
    assert artifact["features"] == FEATURE_NAMES
    assert set(artifact["medians"]) == set(FEATURE_NAMES)
    assert 0 < artifact["threshold"] < 1


def test_model_file_matches_the_report(artifact, metrics):
    assert artifact["version"] == metrics["version"]
    assert artifact["threshold"] == metrics["threshold"]


def test_model_card_quotes_the_current_numbers(metrics):
    card = (ML / "MODEL_CARD.md").read_text()
    assert metrics["version"] in card
    assert f"{metrics['test']['pr_auc']:.3f}" in card
    assert str(metrics["threshold"]) in card
    for key in ("precision", "recall"):
        assert f"{100 * metrics['test']['model'][key]:.1f}%" in card, key


def test_model_file_is_small_enough_for_git():
    assert MODEL.stat().st_size < 10_000_000


def test_report_has_no_unfilled_placeholders():
    text = (ML / "reports" / "evaluation.md").read_text()
    assert not re.search(r"\{[a-z_]+\}", text)
