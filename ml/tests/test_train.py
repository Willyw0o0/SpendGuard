"""End to end training on synthetic data. No database, nothing written to disk."""

import pandas as pd
import pytest
from spendguard_ml.train import LIVE_START, make_splits, train


@pytest.fixture(scope="module")
def metrics(synthetic_txns):
    return train(synthetic_txns, write=False)


def test_splits_are_in_time_order_and_end_at_go_live(synthetic_txns):
    s = make_splits(synthetic_txns["occurred_at"].min())
    assert s["train"].end == s["valid"].start and s["valid"].end == s["test"].start
    assert s["test"].end == LIVE_START
    assert s["train"].start == synthetic_txns["occurred_at"].min().normalize() + __import__(
        "pandas"
    ).Timedelta(days=14)


def test_compares_all_model_families(metrics):
    assert set(metrics["models"]) == {
        "logistic_regression", "random_forest", "gradient_boosting", "gradient_boosting_unweighted"
    }  # fmt: skip
    assert metrics["model"] in {"logistic_regression", "random_forest", "gradient_boosting"}


def test_reports_the_required_metrics(metrics):
    test = metrics["test"]["model"]
    for key in ("precision", "recall", "f1", "tp", "fp", "fn", "tn", "alerts_per_day"):
        assert key in test
    assert 0 <= metrics["test"]["pr_auc"] <= 1
    assert test["tp"] + test["fn"] == metrics["splits"]["test"]["fraud"]


def test_clear_signal_is_learned(metrics):
    assert metrics["test"]["pr_auc"] > 0.9
    assert metrics["test"]["model"]["recall"] > 0.8


def test_threshold_respects_review_capacity(metrics):
    valid = metrics["models"][metrics["model"]]["valid"]
    assert valid["alerts_per_day"] <= metrics["capacity_alerts_per_day"] + 1e-9
    assert 0 < metrics["threshold"] <= 1


def test_isolation_forest_gets_the_same_alert_budget(metrics):
    assert metrics["test"]["isolation_forest"]["alerts"] == metrics["test"]["model"]["alerts"]
    o = metrics["overlap"]
    assert o["both"] + o["model_only"] == metrics["test"]["model"]["alerts"]


def test_live_data_is_never_used(synthetic_txns):
    late = synthetic_txns.iloc[:5].copy()
    late["occurred_at"] = LIVE_START + pd.Timedelta(days=1)
    late["transaction_id"] = [f"late{i}" for i in range(5)]
    with_late = pd.concat([synthetic_txns, late], ignore_index=True)
    a = train(synthetic_txns, write=False)
    b = train(with_late, write=False)
    assert a["splits"] == b["splits"]
    assert a["test"]["model"] == b["test"]["model"]
