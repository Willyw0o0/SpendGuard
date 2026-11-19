"""REST endpoints.

Roles
- analyst: read everything, review transactions.
- admin: everything an analyst can do, plus create and update records.

List endpoints accept ?limit=&offset= and return {items, total, limit, offset}.
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from . import repository as repo
from . import scoring
from .auth import ANY_ROLE, check_login, create_token, require_role
from .errors import ApiError
from .events import PublishError
from .observability import EVENTS_PUBLISHED
from .schemas import (
    CardIn,
    CardPatch,
    LoginIn,
    MerchantIn,
    Page,
    ReviewIn,
    TransactionFilter,
    TransactionIn,
    UserIn,
    UserPatch,
)

bp = Blueprint("api", __name__)


def db():
    return current_app.config["DB"]


def body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    return data


def query_args() -> dict:
    return request.args.to_dict()


def not_found(kind: str, key: str):
    raise ApiError(404, "not_found", f"{kind} {key} does not exist.")


def mask_email(email: str) -> str:
    """j.doe@example.com -> j****@example.com. Analysts do not need full emails."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}****@{domain}"


def present_user(user: dict) -> dict:
    if g.user["role"] != "admin":
        user = {**user, "email": mask_email(user["email"])}
    return user


# ---------- health and auth ----------


@bp.get("/health")
def health():
    return {"status": "ok"}


@bp.post("/auth/login")
def login():
    creds = LoginIn.model_validate(body())
    with db().connection() as conn:
        account = repo.get_account(conn, creds.username)
    if not check_login(account, creds.password):
        raise ApiError(401, "invalid_credentials", "Username or password is wrong.")
    settings = current_app.config["SETTINGS"]
    token = create_token(
        account["username"], account["role"], settings.jwt_secret, settings.jwt_expires_minutes
    )
    return {
        "access_token": token,
        "token_type": "Bearer",
        "role": account["role"],
        "expires_in": settings.jwt_expires_minutes * 60,
    }


@bp.get("/auth/me")
@require_role(*ANY_ROLE)
def me():
    return {"username": g.user["sub"], "role": g.user["role"]}


# ---------- users ----------


@bp.get("/users")
@require_role(*ANY_ROLE)
def list_users():
    args = query_args()
    country = args.pop("country", None)
    page = Page.model_validate(args)
    with db().connection() as conn:
        result = repo.list_users(conn, page.limit, page.offset, country)
    result["items"] = [present_user(u) for u in result["items"]]
    return result


@bp.get("/users/<user_id>")
@require_role(*ANY_ROLE)
def get_user(user_id: str):
    with db().connection() as conn:
        user = repo.get_user(conn, user_id)
    return present_user(user) if user else not_found("User", user_id)


@bp.post("/users")
@require_role("admin")
def create_user():
    user = UserIn.model_validate(body())
    with db().connection() as conn:
        return repo.insert_user(conn, user.model_dump()), 201


@bp.patch("/users/<user_id>")
@require_role("admin")
def update_user(user_id: str):
    changes = UserPatch.model_validate(body()).model_dump(exclude_unset=True)
    with db().connection() as conn:
        user = repo.update_user(conn, user_id, changes)
    return user if user else not_found("User", user_id)


# ---------- cards ----------


@bp.get("/cards")
@require_role(*ANY_ROLE)
def list_cards():
    args = query_args()
    user_id = args.pop("user_id", None)
    page = Page.model_validate(args)
    with db().connection() as conn:
        return repo.list_cards(conn, page.limit, page.offset, user_id)


@bp.get("/cards/<card_id>")
@require_role(*ANY_ROLE)
def get_card(card_id: str):
    with db().connection() as conn:
        card = repo.get_card(conn, card_id)
    return card if card else not_found("Card", card_id)


@bp.post("/cards")
@require_role("admin")
def create_card():
    card = CardIn.model_validate(body())
    with db().connection() as conn:
        return repo.insert_card(conn, card.model_dump()), 201


@bp.patch("/cards/<card_id>")
@require_role("admin")
def update_card(card_id: str):
    changes = CardPatch.model_validate(body()).model_dump()
    with db().connection() as conn:
        card = repo.update_card(conn, card_id, changes)
    return card if card else not_found("Card", card_id)


# ---------- merchants ----------


@bp.get("/merchants")
@require_role(*ANY_ROLE)
def list_merchants():
    args = query_args()
    category = args.pop("category", None)
    page = Page.model_validate(args)
    with db().connection() as conn:
        return repo.list_merchants(conn, page.limit, page.offset, category)


@bp.get("/merchants/<merchant_id>")
@require_role(*ANY_ROLE)
def get_merchant(merchant_id: str):
    with db().connection() as conn:
        merchant = repo.get_merchant(conn, merchant_id)
    return merchant if merchant else not_found("Merchant", merchant_id)


@bp.post("/merchants")
@require_role("admin")
def create_merchant():
    merchant = MerchantIn.model_validate(body())
    with db().connection() as conn:
        return repo.insert_merchant(conn, merchant.model_dump()), 201


# ---------- transactions ----------


@bp.get("/transactions")
@require_role(*ANY_ROLE)
def list_transactions():
    f = TransactionFilter.model_validate(query_args())
    with db().connection() as conn:
        return repo.list_transactions(conn, f)


@bp.get("/transactions/<uuid:transaction_id>")
@require_role(*ANY_ROLE)
def get_transaction(transaction_id):
    with db().connection() as conn:
        txn = repo.get_transaction(conn, str(transaction_id))
    return txn if txn else not_found("Transaction", str(transaction_id))


@bp.get("/transactions/<uuid:transaction_id>/score")
@require_role(*ANY_ROLE)
def transaction_score(transaction_id):
    """The stored fraud score, plus each reason's value, typical value, and impact.

    The stored row keeps only the reason names. For the details the API asks
    the scorer to recompute the score (same model, same history up to the
    purchase time). If the scorer is down, the stored values are returned alone.
    """
    with db().connection() as conn:
        txn = repo.get_transaction(conn, str(transaction_id))
    if not txn:
        return not_found("Transaction", str(transaction_id))
    out = {
        "transaction_id": str(txn["transaction_id"]),
        "fraud_score": txn["fraud_score"],
        "model_version": txn["model_version"],
        "model_alert": txn["model_alert"],
        "scored_at": txn["scored_at"],
        "threshold": None,
        "reasons": [{"feature": f} for f in txn["score_reasons"] or []],
        "details_from": "stored",
    }
    if txn["fraud_score"] is None:
        return out
    live = scoring.explain(txn, request_id=g.get("request_id"))
    # Only use the recomputed reasons if the scorer still runs the same model.
    if live and live.get("model_version") == txn["model_version"]:
        out.update(threshold=live["threshold"], reasons=live["reasons"], details_from="scorer")
    return out


@bp.post("/transactions")
@require_role("admin")
def create_transaction():
    """Validate, then publish to the stream. The consumer writes to Postgres.

    Returns 202 Accepted (not 201 Created) because the row is written a moment
    later by the consumer.
    """
    txn = TransactionIn.model_validate(body())
    # Check references now so the client gets a clear error, instead of the
    # event failing later in the consumer and landing in the dead letter topic.
    with db().connection() as conn:
        if repo.transaction_exists(conn, str(txn.transaction_id)):
            raise ApiError(409, "conflict", "Transaction already exists.")
        owner = repo.card_owner(conn, txn.card_id)
        merchant = repo.get_merchant(conn, txn.merchant_id)
    details = []
    if owner is None:
        details.append({"field": "card_id", "message": "card does not exist"})
    elif owner["user_id"] != txn.user_id:
        details.append({"field": "user_id", "message": "card does not belong to this user"})
    if merchant is None:
        details.append({"field": "merchant_id", "message": "merchant does not exist"})
    if details:
        raise ApiError(422, "invalid_reference", "Transaction references unknown records.", details)

    settings = current_app.config["SETTINGS"]
    try:
        # Key by card id: Kafka keeps order within a key, so one card's
        # events are always processed in the order they happened.
        # The request id rides along as a header so the consumer can log it.
        current_app.config["PUBLISHER"].publish(
            settings.topic,
            txn.card_id,
            txn.to_event(),
            headers={"request_id": g.get("request_id", "")},
        )
        EVENTS_PUBLISHED.labels(settings.topic, "ok").inc()
    except PublishError as exc:
        EVENTS_PUBLISHED.labels(settings.topic, "error").inc()
        raise ApiError(
            503, "stream_unavailable", "Could not queue the transaction. Try again."
        ) from exc
    return jsonify({"transaction_id": str(txn.transaction_id), "status": "accepted"}), 202


@bp.post("/transactions/<uuid:transaction_id>/review")
@require_role(*ANY_ROLE)
def review_transaction(transaction_id):
    review = ReviewIn.model_validate(body())
    status = "approved" if review.decision == "approve" else "flagged"
    with db().connection() as conn:
        txn = repo.review_transaction(conn, str(transaction_id), status, g.user["sub"], review.note)
    return txn if txn else not_found("Transaction", str(transaction_id))
