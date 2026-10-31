"""Fraud scoring service.

POST /score    one transaction in, a score, alert flag, and top reasons out
GET  /health   model version (used by the Compose health check)
GET  /metrics  Prometheus metrics

The API's stream consumer calls /score for every new purchase before it
writes the purchase to the database (see spendguard_api/scoring.py).
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime

from flask import Flask, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from .history import HistoryStore
from .jsonlog import log_context, setup_logging
from .model import FraudModel

log = logging.getLogger("scorer")

REQUESTS = Counter("spendguard_scorer_requests_total", "Score requests", ["outcome"])
ALERTS = Counter(
    "spendguard_scorer_alerts_total", "Purchases scored at or above the alert threshold"
)
LATENCY = Histogram(
    "spendguard_scorer_duration_seconds",
    "Time to score one transaction, history query included",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
)
for outcome in ("scored", "not_scored", "invalid", "error"):
    REQUESTS.labels(outcome)

REQUIRED = (
    "transaction_id",
    "card_id",
    "user_id",
    "amount",
    "category",
    "country",
    "device",
    "occurred_at",
)


class InvalidRequest(ValueError):
    pass


def parse(body: dict | None) -> tuple[dict, datetime]:
    """Check the fields the features need. Return the purchase and its time."""
    if not isinstance(body, dict):
        raise InvalidRequest("body must be a JSON object")
    missing = [f for f in REQUIRED if body.get(f) in (None, "")]
    if missing:
        raise InvalidRequest(f"missing fields: {', '.join(missing)}")
    try:
        when = datetime.fromisoformat(str(body["occurred_at"]).replace("Z", "+00:00"))
        amount = float(body["amount"])
    except ValueError as exc:
        raise InvalidRequest(f"bad value: {exc}") from exc
    if when.tzinfo is None:
        raise InvalidRequest("occurred_at must include a timezone")
    if amount <= 0:
        raise InvalidRequest("amount must be positive")
    purchase = {f: body[f] for f in REQUIRED} | {"amount": amount, "occurred_at": when}
    return purchase, when


def create_app(model: FraudModel | None = None, store: HistoryStore | None = None) -> Flask:
    setup_logging("scorer")
    app = Flask(__name__)
    model = model or FraudModel.load()
    if store is None:
        env = os.environ.get
        store = HistoryStore(
            f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
            f"dbname={env('APP_DB', 'spendguard_app')} user={env('POSTGRES_USER', 'spendguard')} "
            f"password={env('POSTGRES_PASSWORD', '')}"
        )
    log.info("model loaded", extra={"model_version": model.version, "threshold": model.threshold})

    @app.get("/health")
    def health():
        return {"status": "ok", "model_version": model.version, "threshold": model.threshold}

    @app.get("/metrics")
    def metrics():
        return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}

    @app.post("/score")
    def score():
        started = time.perf_counter()
        body = request.get_json(silent=True)
        request_id = request.headers.get("X-Request-ID")
        with log_context(**({"request_id": request_id} if request_id else {})):
            # Refunds give money back to the cardholder: nothing to score.
            if isinstance(body, dict) and body.get("txn_type", "purchase") != "purchase":
                REQUESTS.labels("not_scored").inc()
                return {
                    "transaction_id": body.get("transaction_id"),
                    "score": None,
                    "reason": "only purchases are scored",
                }
            try:
                purchase, when = parse(body)
            except InvalidRequest as exc:
                REQUESTS.labels("invalid").inc()
                return jsonify(error="invalid_request", message=str(exc)), 400
            try:
                home, history = store.load(purchase, when)
                result = model.score(purchase | {"home_country": home}, history)
            except Exception:
                REQUESTS.labels("error").inc()
                log.exception(
                    "scoring failed", extra={"transaction_id": purchase["transaction_id"]}
                )
                return jsonify(error="scoring_failed"), 500
            REQUESTS.labels("scored").inc()
            if result["is_alert"]:
                ALERTS.inc()
            LATENCY.observe(time.perf_counter() - started)
            log.info(
                "scored",
                extra={
                    "transaction_id": result["transaction_id"],
                    "score": result["score"],
                    "is_alert": result["is_alert"],
                    "history_rows": len(history),
                },
            )
            return result

    return app
