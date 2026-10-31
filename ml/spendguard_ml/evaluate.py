"""Metrics and threshold choice for the fraud model.

Accuracy is useless here: 98% of purchases are legitimate, so a model that
never flags anything is 98% accurate. We report precision, recall, F1, and
PR AUC instead, and count alerts per day because analysts review every alert.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from sklearn.metrics import average_precision_score, confusion_matrix

# What one review costs: about 9 minutes of analyst time at $45 an hour,
# salary plus overhead. Used to put alerts and caught fraud on one scale.
REVIEW_COST = 9 / 60 * 45  # $6.75


@dataclass
class AlertMetrics:
    alerts: int
    alerts_per_day: float
    precision: float
    recall: float
    f1: float
    tp: int
    fp: int
    fn: int
    tn: int
    fraud_dollars_caught: float
    net_value: float  # fraud dollars caught minus the cost of all reviews

    def as_dict(self) -> dict:
        return {k: round(v, 4) if isinstance(v, float) else v for k, v in asdict(self).items()}


def alert_metrics(y, alert, amount, days: float) -> AlertMetrics:
    """Score a set of yes/no alerts against the fraud labels."""
    y = np.asarray(y, dtype=bool)
    alert = np.asarray(alert, dtype=bool)
    amount = np.asarray(amount, dtype=float)
    tn, fp, fn, tp = confusion_matrix(y, alert, labels=[False, True]).ravel()
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    caught = float(amount[y & alert].sum())
    alerts = int(alert.sum())
    return AlertMetrics(
        alerts=alerts,
        alerts_per_day=alerts / days,
        precision=float(precision),
        recall=float(recall),
        f1=float(f1),
        tp=int(tp),
        fp=int(fp),
        fn=int(fn),
        tn=int(tn),
        fraud_dollars_caught=caught,
        net_value=caught - REVIEW_COST * alerts,
    )


def pr_auc(y, score) -> float:
    """Area under the precision recall curve (average precision). 1.0 is perfect.

    A random model scores about the fraud rate (0.02 here), not 0.5.
    """
    return float(average_precision_score(np.asarray(y, dtype=bool), score))


def round_score(p) -> np.ndarray:
    """Scores are stored as numeric(5,4), so every comparison uses 4 decimals."""
    return np.round(np.asarray(p, dtype=float), 4)


def choose_threshold(y, score, amount, days: float, max_alerts_per_day: float) -> float:
    """Pick the threshold with the highest net value that fits review capacity.

    Net value = fraud dollars caught - REVIEW_COST x alerts. A lower threshold
    catches more fraud but sends more legitimate purchases to review. Capacity
    caps how low we can go: analysts can only review so much per day.
    """
    score = round_score(score)
    best_t, best_value = 1.0, -np.inf
    for t in np.unique(score):
        alert = score >= t
        if alert.sum() / days > max_alerts_per_day:
            continue  # over capacity
        value = alert_metrics(y, alert, amount, days).net_value
        if value > best_value:
            best_t, best_value = float(t), value
    return best_t


def threshold_table(y, score, amount, days: float, thresholds) -> list[dict]:
    score = round_score(score)
    return [
        {"threshold": t, **alert_metrics(y, score >= t, amount, days).as_dict()} for t in thresholds
    ]
