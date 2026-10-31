"""Tests for the scoring service, with a small real model and a fake history store."""

import joblib
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression
from spendguard_ml.features import FEATURE_NAMES, INPUT_COLUMNS
from spendguard_scorer import InvalidRequest, create_app, parse
from spendguard_scorer.model import FraudModel

PURCHASE = {
    "transaction_id": "8f4c2a6e-1111-4c1b-9a55-000000000001",
    "card_id": "crd_00001_1",
    "user_id": "usr_00001",
    "merchant_id": "mer_00001",
    "amount": "120.00",
    "category": "gift_cards",
    "country": "US",
    "device": "web_desktop",
    "txn_type": "purchase",
    "occurred_at": "2026-11-02T03:00:00+00:00",
}


@pytest.fixture(scope="module")
def model(tmp_path_factory) -> FraudModel:
    """A model that alerts on many purchases on one card in 10 minutes."""
    X = pd.DataFrame(0.0, index=range(200), columns=FEATURE_NAMES)
    X.loc[100:, "card_txns_10m"] = 6
    clf = LogisticRegression().fit(X, [0] * 100 + [1] * 100)
    path = tmp_path_factory.mktemp("model") / "m.joblib"
    joblib.dump(
        {"model": clf, "features": FEATURE_NAMES, "threshold": 0.5,
         "medians": dict.fromkeys(FEATURE_NAMES, 0.0), "version": "test-v1"},
        path,
    )  # fmt: skip
    return FraudModel.load(path)


class FakeStore:
    def __init__(self, history_rows=0, fail=False):
        self.history_rows, self.fail, self.calls = history_rows, fail, []

    def load(self, purchase, occurred_at):
        self.calls.append(purchase["transaction_id"])
        if self.fail:
            raise RuntimeError("database down")
        rows = [
            {"transaction_id": f"h{i}", "card_id": purchase["card_id"], "user_id": purchase["user_id"],
             "occurred_at": occurred_at - pd.Timedelta(minutes=i + 1), "amount": 50.0,
             "category": "grocery", "country": "US", "home_country": "US", "device": "ios_app"}
            for i in range(self.history_rows)
        ]  # fmt: skip
        return "US", pd.DataFrame(rows, columns=INPUT_COLUMNS)


def client(model, store):
    return create_app(model=model, store=store).test_client()


def test_quiet_card_scores_low(model):
    resp = client(model, FakeStore(history_rows=0)).post("/score", json=PURCHASE)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["score"] < 0.5 and body["is_alert"] is False
    assert body["model_version"] == "test-v1" and body["threshold"] == 0.5


def test_burst_on_card_alerts_with_a_reason(model):
    body = client(model, FakeStore(history_rows=6)).post("/score", json=PURCHASE).get_json()
    assert body["is_alert"] is True
    assert body["reasons"][0]["feature"] == "card_txns_10m"
    assert body["reasons"][0]["value"] == 6


def test_refunds_are_not_scored(model):
    store = FakeStore()
    body = client(model, store).post("/score", json={**PURCHASE, "txn_type": "refund"}).get_json()
    assert body["score"] is None
    assert store.calls == []  # no database read


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"amount": "-5"}, "positive"),
        ({"occurred_at": "2026-11-02T03:00:00"}, "timezone"),
        ({"user_id": ""}, "user_id"),
        ({"amount": "abc"}, "bad value"),
    ],
)
def test_bad_requests_get_400(model, change, message):
    resp = client(model, FakeStore()).post("/score", json={**PURCHASE, **change})
    assert resp.status_code == 400
    assert message in resp.get_json()["message"]


def test_non_object_body_is_rejected():
    with pytest.raises(InvalidRequest):
        parse([1, 2])


def test_database_failure_is_a_500_and_counted(model):
    c = client(model, FakeStore(fail=True))
    assert c.post("/score", json=PURCHASE).status_code == 500
    text = c.get("/metrics").get_data(as_text=True)
    assert 'spendguard_scorer_requests_total{outcome="error"}' in text


def test_health_reports_model_version(model):
    body = client(model, FakeStore()).get("/health").get_json()
    assert body == {"status": "ok", "model_version": "test-v1", "threshold": 0.5}
