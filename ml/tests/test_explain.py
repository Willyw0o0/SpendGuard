"""Tests for the top reasons behind a score."""

import pandas as pd
from sklearn.linear_model import LogisticRegression
from spendguard_ml.explain import top_reasons
from spendguard_ml.features import FEATURE_NAMES


def test_reason_is_the_feature_that_drives_the_score():
    # A model that only looks at card_txns_10m.
    X = pd.DataFrame(0.0, index=range(200), columns=FEATURE_NAMES)
    X.loc[100:, "card_txns_10m"] = 8
    y = [0] * 100 + [1] * 100
    model = LogisticRegression().fit(X, y)
    medians = dict.fromkeys(FEATURE_NAMES, 0.0)
    row = X.iloc[[150]]
    reasons = top_reasons(model, row, medians)
    assert reasons[0]["feature"] == "card_txns_10m"
    assert reasons[0]["value"] == 8 and reasons[0]["typical"] == 0
    assert "10 minutes" in reasons[0]["description"]
    assert all(r["feature"] != "is_night" for r in reasons)  # no effect, so not a reason


def test_normal_purchase_has_no_reasons():
    X = pd.DataFrame(0.0, index=range(200), columns=FEATURE_NAMES)
    X.loc[100:, "card_txns_10m"] = 8
    model = LogisticRegression().fit(X, [0] * 100 + [1] * 100)
    assert top_reasons(model, X.iloc[[5]], dict.fromkeys(FEATURE_NAMES, 0.0)) == []
