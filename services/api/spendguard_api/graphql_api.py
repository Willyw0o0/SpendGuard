"""GraphQL endpoint at /graphql (strawberry).

GraphQL lets the client ask for exactly the fields it needs, including nested
records, in one request. For example the portal can fetch a transaction with
its merchant name and card last 4 digits without three REST calls.

Auth matches REST: every field needs a valid JWT, and the review mutation and
reads are open to both roles. Emails are masked for analysts here too.

Known limit: nested fields (card, merchant, user) run one query per parent
row (the "N+1" problem). With page sizes capped at 500 this is acceptable.
A DataLoader would batch them if it ever matters.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import strawberry
from flask import current_app, request
from strawberry.flask.views import GraphQLView
from strawberry.permission import BasePermission
from strawberry.types import Info

from . import repository as repo
from .auth import current_user_from_header
from .errors import ApiError
from .routes import mask_email
from .schemas import TransactionFilter


def _db():
    return current_app.config["DB"]


class IsAuthenticated(BasePermission):
    message = "Unauthorized: send a valid Bearer token."

    def has_permission(self, source: Any, info: Info, **kwargs) -> bool:
        return info.context.get("user") is not None


AUTH = [IsAuthenticated]


@strawberry.type
class User:
    user_id: str
    full_name: str
    email: str
    home_country: str
    signup_date: dt.date


@strawberry.type
class Card:
    card_id: str
    user_id: str
    card_last4: str
    card_type: str
    status: str

    @strawberry.field
    def user(self, info: Info) -> User | None:
        with _db().connection() as conn:
            return _user(repo.get_user(conn, self.user_id), info)


@strawberry.type
class Merchant:
    merchant_id: str
    name: str
    description: str
    category: str
    mcc: str
    country: str


@strawberry.type
class Transaction:
    transaction_id: uuid.UUID
    card_id: str
    user_id: str
    merchant_id: str
    amount: Decimal
    currency: str
    category: str
    country: str
    device: str
    txn_type: str
    original_transaction_id: uuid.UUID | None
    occurred_at: dt.datetime
    review_status: str
    review_reasons: list[str]
    queued_at: dt.datetime | None
    reviewed_at: dt.datetime | None
    reviewed_by: str | None
    review_note: str | None
    fraud_score: Decimal | None
    model_version: str | None
    model_alert: bool | None
    score_reasons: list[str] | None
    scored_at: dt.datetime | None

    @strawberry.field
    def merchant(self) -> Merchant | None:
        with _db().connection() as conn:
            return _build(Merchant, repo.get_merchant(conn, self.merchant_id))

    @strawberry.field
    def card(self) -> Card | None:
        with _db().connection() as conn:
            return _build(Card, repo.get_card(conn, self.card_id))

    @strawberry.field
    def user(self, info: Info) -> User | None:
        with _db().connection() as conn:
            return _user(repo.get_user(conn, self.user_id), info)


@strawberry.type
class TransactionPage:
    items: list[Transaction]
    total: int
    limit: int
    offset: int


def _build(cls, row: dict | None):
    """Create a strawberry object from a DB row, keeping only the fields the type declares."""
    if row is None:
        return None
    names = {f.name for f in cls.__strawberry_definition__.fields if f.base_resolver is None}
    return cls(**{k: v for k, v in row.items() if k in names})


def _user(row: dict | None, info: Info) -> User | None:
    if row and info.context["user"]["role"] != "admin":
        row = {**row, "email": mask_email(row["email"])}
    return _build(User, row)


@strawberry.input
class TransactionFilterInput:
    card_id: str | None = None
    user_id: str | None = None
    merchant_id: str | None = None
    category: str | None = None
    country: str | None = None
    txn_type: str | None = None
    review_status: str | None = None
    model_alert: bool | None = None
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    start: dt.datetime | None = None
    end: dt.datetime | None = None
    sort: str | None = None  # newest (default), oldest, or score


@strawberry.type
class Query:
    @strawberry.field(permission_classes=AUTH)
    def transactions(
        self, filter: TransactionFilterInput | None = None, limit: int = 50, offset: int = 0
    ) -> TransactionPage:
        # Reuse the REST validation model, so both APIs enforce the same rules.
        values = {
            k: v for k, v in vars(filter or TransactionFilterInput()).items() if v is not None
        }
        f = TransactionFilter.model_validate({**values, "limit": limit, "offset": offset})
        with _db().connection() as conn:
            page = repo.list_transactions(conn, f)
        return TransactionPage(
            items=[_build(Transaction, r) for r in page["items"]],
            total=page["total"],
            limit=page["limit"],
            offset=page["offset"],
        )

    @strawberry.field(permission_classes=AUTH)
    def transaction(self, transaction_id: uuid.UUID) -> Transaction | None:
        with _db().connection() as conn:
            return _build(Transaction, repo.get_transaction(conn, str(transaction_id)))

    @strawberry.field(permission_classes=AUTH)
    def users(self, info: Info, limit: int = 50, offset: int = 0) -> list[User]:
        with _db().connection() as conn:
            rows = repo.list_users(conn, min(limit, 500), offset)["items"]
        return [_user(r, info) for r in rows]

    @strawberry.field(permission_classes=AUTH)
    def user(self, info: Info, user_id: str) -> User | None:
        with _db().connection() as conn:
            return _user(repo.get_user(conn, user_id), info)

    @strawberry.field(permission_classes=AUTH)
    def cards(self, user_id: str | None = None, limit: int = 50, offset: int = 0) -> list[Card]:
        with _db().connection() as conn:
            rows = repo.list_cards(conn, min(limit, 500), offset, user_id)["items"]
        return [_build(Card, r) for r in rows]

    @strawberry.field(permission_classes=AUTH)
    def merchants(
        self, category: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[Merchant]:
        with _db().connection() as conn:
            rows = repo.list_merchants(conn, min(limit, 500), offset, category)["items"]
        return [_build(Merchant, r) for r in rows]


@strawberry.type
class Mutation:
    @strawberry.mutation(permission_classes=AUTH)
    def review_transaction(
        self, info: Info, transaction_id: uuid.UUID, decision: str, note: str | None = None
    ) -> Transaction | None:
        if decision not in ("approve", "flag"):
            raise ValueError("decision must be 'approve' or 'flag'")
        status = "approved" if decision == "approve" else "flagged"
        with _db().connection() as conn:
            row = repo.review_transaction(
                conn, str(transaction_id), status, info.context["user"]["sub"], note
            )
        return _build(Transaction, row)


schema = strawberry.Schema(query=Query, mutation=Mutation)


class AuthGraphQLView(GraphQLView):
    """Adds the JWT claims (or None) to the resolver context."""

    def get_context(self, request_, response) -> dict:
        try:
            user = current_user_from_header(
                request.headers.get("Authorization"), current_app.config["SETTINGS"].jwt_secret
            )
        except ApiError:
            user = None
        return {"user": user, "request": request_, "response": response}
