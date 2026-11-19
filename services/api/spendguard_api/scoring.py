"""Ask the scorer service for a fraud score.

Used by the stream consumer (score_event) and by the API's score details
endpoint (explain), which recomputes the reasons for a stored score.

Fail open: if the scorer is slow or down, the purchase is still written,
just without a score, and a metric counts the miss. A fraud score is useful
but must never stop transactions from being recorded. The review rules
still run either way.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from datetime import UTC, datetime

from prometheus_client import Counter

log = logging.getLogger("scoring")

CALLS = Counter(
    "spendguard_scorer_calls_total",
    "Consumer calls to the scorer, by outcome: scored, skipped (refund or no scorer), failed.",
    ["outcome"],
)
for _outcome in ("scored", "skipped", "failed"):
    CALLS.labels(_outcome)

SCORED_FIELDS = ("transaction_id", "card_id", "user_id", "merchant_id", "amount", "category",
                 "country", "device", "txn_type", "occurred_at")  # fmt: skip


def _request_body(txn: dict) -> dict:
    body = {k: txn[k] for k in SCORED_FIELDS if k in txn}
    body["transaction_id"] = str(body["transaction_id"])
    body["amount"] = str(body["amount"])
    if isinstance(body.get("occurred_at"), datetime):
        body["occurred_at"] = body["occurred_at"].isoformat()
    return body


def _post(url: str, body: dict, request_id: str | None) -> dict:
    """POST to the scorer. Raises on any network or HTTP error."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("SCORER_URL must be an http(s) URL")
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        f"{url.rstrip('/')}/score",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            **({"X-Request-ID": request_id} if request_id else {}),
        },
        method="POST",
    )
    timeout = float(os.environ.get("SCORER_TIMEOUT_SECONDS", "2"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read())


def score_event(event: dict, request_id: str | None = None) -> dict | None:
    """Return the scorer's answer for a purchase, or None if there is no score."""
    url = os.environ.get("SCORER_URL", "")
    if not url or event.get("txn_type", "purchase") != "purchase":
        CALLS.labels("skipped").inc()
        return None
    if not url.startswith(("http://", "https://")):
        raise ValueError("SCORER_URL must be an http(s) URL")
    try:
        result = _post(url, _request_body(event), request_id)
    except Exception as exc:  # any network or HTTP error: fail open
        CALLS.labels("failed").inc()
        log.warning("scorer unavailable, writing without a score: %s", exc)
        return None
    CALLS.labels("scored").inc()
    return result


def explain(txn: dict, request_id: str | None = None) -> dict | None:
    """Recompute a stored purchase's score with full reasons (value, typical value,
    impact). The scorer only reads history up to the purchase's own time, so the
    answer matches what was stored when it was scored. None if the scorer is down."""
    url = os.environ.get("SCORER_URL", "")
    if not url or txn.get("txn_type") != "purchase":
        return None
    try:
        return _post(url, _request_body(txn), request_id)
    except Exception as exc:
        log.warning("scorer unavailable for an explanation: %s", exc)
        return None


def score_columns(result: dict | None) -> dict:
    """Map a scorer answer to the transaction columns (all None when unscored)."""
    if not result or result.get("score") is None:
        return {"fraud_score": None, "model_version": None, "model_alert": None,
                "score_reasons": None, "scored_at": None}  # fmt: skip
    return {
        "fraud_score": result["score"],
        "model_version": result["model_version"],
        "model_alert": bool(result["is_alert"]),
        "score_reasons": [r["feature"] for r in result.get("reasons", [])],
        "scored_at": datetime.now(UTC),
    }
