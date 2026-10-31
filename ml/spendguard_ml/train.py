"""Train, compare, and save the fraud model. Run: make train

Steps
  1. Load purchases and fraud labels from the warehouse (marts.fct_transactions).
  2. Build features with features.compute_features (the scorer uses the same code).
  3. Split by time: warm-up, train, validation, test. Never shuffle: a model
     must be judged on days after the ones it learned from, like in production.
  4. Train logistic regression, random forest, and gradient boosting, each with
     class weights for the 2% fraud rate. Pick the best PR AUC on validation.
  5. Pick the alert threshold on validation (net value within review capacity).
  6. Report on the untouched test days, next to the current rules and an
     isolation forest. Write ml/reports/ and the model file in ml/models/.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .evaluate import (
    REVIEW_COST,
    alert_metrics,
    choose_threshold,
    pr_auc,
    round_score,
    threshold_table,
)
from .features import FEATURE_NAMES, FEATURES, compute_features

ML_DIR = Path(__file__).resolve().parents[1]
MODEL_PATH = ML_DIR / "models" / "fraud_model.joblib"
MODEL_INFO_PATH = ML_DIR / "models" / "fraud_model.json"
REPORT_PATH = ML_DIR / "reports" / "evaluation.md"
METRICS_PATH = ML_DIR / "reports" / "metrics.json"

SEED = 42
LIVE_START = pd.Timestamp(
    "2026-11-01", tz="UTC"
)  # the model goes live here; later data is never used
WARMUP_DAYS = 14  # first days only build history (90 day features need a past)
VALID_DAYS = 8
TEST_DAYS = 9


@dataclass
class Split:
    name: str
    start: pd.Timestamp
    end: pd.Timestamp  # exclusive

    @property
    def days(self) -> float:
        return (self.end - self.start) / pd.Timedelta(days=1)


def make_splits(first_day: pd.Timestamp) -> dict[str, Split]:
    """Consecutive date ranges, oldest first, ending at LIVE_START."""
    test_start = LIVE_START - pd.Timedelta(days=TEST_DAYS)
    valid_start = test_start - pd.Timedelta(days=VALID_DAYS)
    train_start = first_day.normalize() + pd.Timedelta(days=WARMUP_DAYS)
    if train_start >= valid_start:
        raise ValueError("not enough history: run make history first")
    return {
        "train": Split("train", train_start, valid_start),
        "valid": Split("valid", valid_start, test_start),
        "test": Split("test", test_start, LIVE_START),
    }


def candidate_models() -> dict:
    """The three model families the brief asks for, plus one without class weights.

    class_weight="balanced" makes each fraud row count about 50 times as much
    as a legitimate row, so the model cannot ignore the rare class.
    """
    return {
        "logistic_regression": make_pipeline(
            StandardScaler(),
            LogisticRegression(class_weight="balanced", max_iter=2000, random_state=SEED),
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=300,
            min_samples_leaf=3,
            class_weight="balanced_subsample",
            n_jobs=-1,
            random_state=SEED,
        ),
        "gradient_boosting": HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, class_weight="balanced", random_state=SEED
        ),
        # Same as above without class weights, to show what imbalance handling buys.
        "gradient_boosting_unweighted": HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, random_state=SEED
        ),
    }


def build_dataset(txns: pd.DataFrame) -> pd.DataFrame:
    """Features plus labels for every purchase before LIVE_START."""
    purchases = txns[(txns["txn_type"] == "purchase") & (txns["occurred_at"] < LIVE_START)]
    feats = compute_features(purchases)
    meta = purchases.set_index("transaction_id")[
        ["occurred_at", "amount", "is_fraud", "fraud_pattern", "is_rule_flagged"]
    ]
    return feats.join(meta)


def train(txns: pd.DataFrame, write: bool = True) -> dict:
    data = build_dataset(txns)
    splits = make_splits(data["occurred_at"].min())
    parts = {
        name: data[(data["occurred_at"] >= s.start) & (data["occurred_at"] < s.end)]
        for name, s in splits.items()
    }
    X = {k: v[FEATURE_NAMES] for k, v in parts.items()}
    y = {k: v["is_fraud"].astype(bool).to_numpy() for k, v in parts.items()}

    # Today's rules set the review workload. The model may not exceed it.
    rules_valid = alert_metrics(
        y["valid"],
        parts["valid"]["is_rule_flagged"],
        parts["valid"]["amount"],
        splits["valid"].days,
    )
    capacity = rules_valid.alerts_per_day

    results, fitted = {}, {}
    for name, model in candidate_models().items():
        model.fit(X["train"], y["train"])
        fitted[name] = model
        p_valid = model.predict_proba(X["valid"])[:, 1]
        p_test = model.predict_proba(X["test"])[:, 1]
        t = choose_threshold(
            y["valid"], p_valid, parts["valid"]["amount"], splits["valid"].days, capacity
        )
        results[name] = {
            "valid_pr_auc": pr_auc(y["valid"], p_valid),
            "test_pr_auc": pr_auc(y["test"], p_test),
            "threshold": t,
            "valid": alert_metrics(
                y["valid"],
                round_score(p_valid) >= t,
                parts["valid"]["amount"],
                splits["valid"].days,
            ).as_dict(),
            "test": alert_metrics(
                y["test"], round_score(p_test) >= t, parts["test"]["amount"], splits["test"].days
            ).as_dict(),
        }

    # The unweighted model is a comparison only, never the pick.
    best = max(
        (n for n in results if n != "gradient_boosting_unweighted"),
        key=lambda n: results[n]["valid_pr_auc"],
    )
    model = fitted[best]
    threshold = results[best]["threshold"]
    p_valid = model.predict_proba(X["valid"])[:, 1]
    p_test = model.predict_proba(X["test"])[:, 1]
    alert_test = round_score(p_test) >= threshold
    rules_test_alert = parts["test"]["is_rule_flagged"].to_numpy().astype(bool)

    # Isolation forest: no labels. It learns what normal purchases look like
    # and scores how easy a purchase is to isolate. To compare fairly, it gets
    # the same number of alerts as the classifier on the test days.
    iso = IsolationForest(n_estimators=300, random_state=SEED, n_jobs=-1).fit(X["train"])
    anomaly = -iso.score_samples(X["test"])  # higher = more unusual
    k = int(alert_test.sum())
    iso_alert = np.zeros(len(anomaly), dtype=bool)
    iso_alert[np.argsort(-anomaly)[:k]] = True

    patterns = parts["test"]["fraud_pattern"].fillna("legitimate")
    by_pattern = []
    for pattern in sorted(patterns[y["test"]].unique()):
        mask = (patterns == pattern).to_numpy()
        by_pattern.append(
            {
                "pattern": pattern,
                "fraud": int(mask.sum()),
                "model_recall": float(alert_test[mask].mean()),
                "rules_recall": float(rules_test_alert[mask].mean()),
                "isolation_forest_recall": float(iso_alert[mask].mean()),
            }
        )

    importance = permutation_importance(
        model,
        X["valid"],
        y["valid"],
        scoring="average_precision",
        n_repeats=5,
        random_state=SEED,
        n_jobs=-1,
    )
    importances = sorted(
        (
            {"feature": f, "importance": float(m)}
            for f, m in zip(FEATURE_NAMES, importance.importances_mean, strict=True)
        ),
        key=lambda r: -r["importance"],
    )

    metrics = {
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": best,
        "version": f"{best}-{(LIVE_START - pd.Timedelta(days=1)):%Y%m%d}",
        "threshold": threshold,
        "review_cost": REVIEW_COST,
        "capacity_alerts_per_day": round(capacity, 2),
        "splits": {
            name: {
                "start": f"{s.start:%Y-%m-%d}",
                "end": f"{s.end - pd.Timedelta(days=1):%Y-%m-%d}",
                "purchases": int(len(parts[name])),
                "fraud": int(y[name].sum()),
                "fraud_rate": round(float(y[name].mean()), 4),
            }
            for name, s in splits.items()
        },
        "models": results,
        "test": {
            "model": alert_metrics(
                y["test"], alert_test, parts["test"]["amount"], splits["test"].days
            ).as_dict(),
            "rules": alert_metrics(
                y["test"], rules_test_alert, parts["test"]["amount"], splits["test"].days
            ).as_dict(),
            "isolation_forest": {
                **alert_metrics(
                    y["test"], iso_alert, parts["test"]["amount"], splits["test"].days
                ).as_dict(),
                "pr_auc": pr_auc(y["test"], anomaly),
            },
            "pr_auc": results[best]["test_pr_auc"],
        },
        "overlap": {
            "both": int((alert_test & iso_alert).sum()),
            "model_only": int((alert_test & ~iso_alert).sum()),
            "isolation_forest_only": int((~alert_test & iso_alert).sum()),
            "fraud_caught_by_both": int((alert_test & iso_alert & y["test"]).sum()),
            "fraud_caught_by_model_only": int((alert_test & ~iso_alert & y["test"]).sum()),
            "fraud_caught_by_isolation_forest_only": int(
                (~alert_test & iso_alert & y["test"]).sum()
            ),
        },
        "by_pattern": by_pattern,
        "threshold_table": threshold_table(
            y["valid"],
            p_valid,
            parts["valid"]["amount"],
            splits["valid"].days,
            sorted({0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, threshold}),
        ),
        "feature_importance": importances,
    }

    if write:
        medians = X["train"].median().to_dict()
        artifact = {
            "model": model,
            "features": FEATURE_NAMES,
            "threshold": threshold,
            "medians": medians,
            "version": metrics["version"],
            "trained_at": metrics["trained_at"],
        }
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(artifact, MODEL_PATH, compress=3)
        info = {k: v for k, v in artifact.items() if k != "model"}
        MODEL_INFO_PATH.write_text(json.dumps({**info, "test": metrics["test"]}, indent=2) + "\n")
        METRICS_PATH.write_text(json.dumps(metrics, indent=2) + "\n")
        REPORT_PATH.write_text(render(metrics))
    return metrics


# ---------- report ----------


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def render(m: dict) -> str:
    t = m["test"]
    lines = [
        "# Fraud model evaluation",
        "",
        f"Generated by `make train` on {m['trained_at']}. Do not edit by hand. "
        "Synthetic data, so real world results would be lower.",
        "",
        "## Data",
        "",
        "Purchases from `marts.fct_transactions`, split by time. The first "
        f"{WARMUP_DAYS} days only provide history for the 90 day features.",
        "",
        "| Split | Days | Purchases | Fraud | Fraud rate |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, s in m["splits"].items():
        lines.append(
            f"| {name} | {s['start']} to {s['end']} | {s['purchases']:,} | {s['fraud']} | {pct(s['fraud_rate'])} |"
        )
    lines += [
        "",
        "## Model comparison",
        "",
        "Each model gets its own threshold, chosen on validation (see below). Test numbers use that threshold.",
        "",
        "| Model | Valid PR AUC | Test PR AUC | Test precision | Test recall | Test F1 | Alerts per day |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, r in m["models"].items():
        mark = " (chosen)" if name == m["model"] else ""
        lines.append(
            f"| {name}{mark} | {r['valid_pr_auc']:.3f} | {r['test_pr_auc']:.3f} | {pct(r['test']['precision'])} | "
            f"{pct(r['test']['recall'])} | {r['test']['f1']:.3f} | {r['test']['alerts_per_day']:.1f} |"
        )
    w, u = m["models"]["gradient_boosting"], m["models"]["gradient_boosting_unweighted"]
    lines += [
        "",
        "Class imbalance: class weights tell a model that a missed fraud matters about 50 times more than a "
        f"false alarm. Gradient boosting with weights: test PR AUC {w['test_pr_auc']:.3f}, recall {pct(w['test']['recall'])}. "
        f"Without: PR AUC {u['test_pr_auc']:.3f}, recall {pct(u['test']['recall'])}. "
        + (
            "Here the fraud signals are strong, so weights did not improve the ranking. They mostly push scores "
            "up, and the capacity based threshold absorbs that. On weaker signals, weights usually matter more."
            if u["test_pr_auc"] >= w["test_pr_auc"]
            else "Weights improved the ranking of rare fraud cases."
        ),
        "",
        "## Threshold",
        "",
        f"The model gives each purchase a score from 0 to 1. Purchases at or above the threshold go to review. "
        f"Each review costs about ${m['review_cost']:.2f} of analyst time; each fraud caught saves its amount. "
        f"The threshold maximizes fraud dollars caught minus review cost on the validation days, "
        f"without more alerts per day than today's rules send ({m['capacity_alerts_per_day']} per day). "
        f"Chosen: **{m['threshold']}**.",
        "",
        "| Threshold | Alerts per day | Precision | Recall | F1 | Net value |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in m["threshold_table"]:
        mark = " (chosen)" if r["threshold"] == m["threshold"] else ""
        lines.append(
            f"| {r['threshold']}{mark} | {r['alerts_per_day']:.1f} | {pct(r['precision'])} | {pct(r['recall'])} | "
            f"{r['f1']:.3f} | ${r['net_value']:,.0f} |"
        )
    lines += [
        "",
        "Lower thresholds catch more fraud but send more legitimate purchases to review. Higher thresholds "
        "waste less analyst time but let more fraud through. Missing a $1,000 gift card fraud costs far more "
        "than one 9 minute review, so the pick leans toward recall until the queue is full.",
        "",
        "## Test results (untouched days)",
        "",
        f"Chosen model: `{m['model']}`, threshold {m['threshold']}, test PR AUC {t['pr_auc']:.3f}.",
        "",
        "| | Predicted fraud | Predicted legitimate |",
        "| --- | --- | --- |",
        f"| Actual fraud | {t['model']['tp']} (true positive) | {t['model']['fn']} (missed) |",
        f"| Actual legitimate | {t['model']['fp']} (false alarm) | {t['model']['tn']:,} (true negative) |",
        "",
        "| Approach | Alerts per day | Precision | Recall | F1 | Fraud $ caught | Net value |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for label, key in [
        ("Model", "model"),
        ("Current rules", "rules"),
        ("Isolation forest (same alert count)", "isolation_forest"),
    ]:
        r = t[key]
        lines.append(
            f"| {label} | {r['alerts_per_day']:.1f} | {pct(r['precision'])} | {pct(r['recall'])} | {r['f1']:.3f} | "
            f"${r['fraud_dollars_caught']:,.0f} | ${r['net_value']:,.0f} |"
        )
    lines += [
        "",
        "## Recall by fraud pattern (test)",
        "",
        "| Pattern | Fraud purchases | Model | Rules | Isolation forest |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in m["by_pattern"]:
        lines.append(
            f"| {r['pattern']} | {r['fraud']} | {pct(r['model_recall'])} | {pct(r['rules_recall'])} | {pct(r['isolation_forest_recall'])} |"
        )
    o = m["overlap"]
    lines += [
        "",
        "## Isolation forest vs classifier",
        "",
        f"The isolation forest never sees a label. Its anomaly score has a test PR AUC of {t['isolation_forest']['pr_auc']:.3f} "
        f"(the classifier: {t['pr_auc']:.3f}). With the same number of alerts:",
        "",
        f"- Flagged by both: {o['both']} (fraud: {o['fraud_caught_by_both']})",
        f"- Classifier only: {o['model_only']} (fraud: {o['fraud_caught_by_model_only']})",
        f"- Isolation forest only: {o['isolation_forest_only']} (fraud: {o['fraud_caught_by_isolation_forest_only']})",
        "",
        "Unusual is not the same as fraud: big travel bookings and first visits abroad look odd but are legitimate. "
        "The isolation forest is still useful for patterns that have no labels yet. Its alerts can go to a "
        "separate, low volume queue for analysts to label.",
        "",
        "## What drives the model",
        "",
        "Permutation importance on validation: how much PR AUC drops when one feature is shuffled.",
        "",
        "| Feature | Meaning | PR AUC drop |",
        "| --- | --- | --- |",
    ]
    for r in m["feature_importance"]:
        lines.append(f"| `{r['feature']}` | {FEATURES[r['feature']]} | {r['importance']:.3f} |")
    return "\n".join(lines) + "\n"
