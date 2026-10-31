"""Tests for the metric and threshold helpers."""

import numpy as np
import pytest
from spendguard_ml.evaluate import REVIEW_COST, alert_metrics, choose_threshold, pr_auc, round_score


def test_alert_metrics_counts():
    y = [1, 1, 0, 0, 0]
    alert = [1, 0, 1, 0, 0]
    amount = [100, 50, 10, 10, 10]
    m = alert_metrics(y, alert, amount, days=2)
    assert (m.tp, m.fn, m.fp, m.tn) == (1, 1, 1, 2)
    assert m.precision == 0.5 and m.recall == 0.5 and m.f1 == 0.5
    assert m.alerts_per_day == 1.0
    assert m.fraud_dollars_caught == 100
    assert m.net_value == pytest.approx(100 - 2 * REVIEW_COST)


def test_no_alerts_gives_zero_not_an_error():
    m = alert_metrics([1, 0], [0, 0], [10, 10], days=1)
    assert m.precision == 0 and m.recall == 0 and m.f1 == 0


def test_pr_auc_perfect_and_random():
    assert pr_auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == 1.0
    rng = np.random.default_rng(0)
    y = rng.random(5000) < 0.02
    assert pr_auc(y, rng.random(5000)) < 0.1  # random scores land near the fraud rate


def test_threshold_stays_within_capacity():
    rng = np.random.default_rng(1)
    y = rng.random(1000) < 0.05
    score = np.where(y, rng.uniform(0.3, 1, 1000), rng.uniform(0, 0.7, 1000))
    amount = np.full(1000, 200.0)
    t = choose_threshold(y, score, amount, days=10, max_alerts_per_day=4)
    assert (round_score(score) >= t).sum() / 10 <= 4


def test_threshold_prefers_value_when_capacity_is_loose():
    y = np.array([1, 1, 0, 0])
    score = np.array([0.9, 0.6, 0.5, 0.1])
    amount = np.array([500.0, 500.0, 5.0, 5.0])
    # Catching the second fraud ($500) is worth far more than one extra review.
    assert choose_threshold(y, score, amount, days=1, max_alerts_per_day=10) == 0.6


def test_scores_round_to_four_decimals():
    assert round_score([0.123456])[0] == 0.1235
