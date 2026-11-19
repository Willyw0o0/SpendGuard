"""Request validation with pydantic.

Each model describes one request body or query string. pydantic checks types,
ranges, and formats, and raises ValidationError with every problem at once.
The error handler turns that into a 400 with field level messages.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .constants import CATEGORIES

Category = Literal[CATEGORIES]  # type: ignore[valid-type]
Device = Literal["ios_app", "android_app", "web_desktop", "web_mobile", "pos_terminal"]
Id = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
CountryCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$", description="ISO 3166 alpha-2")]
Money = Annotated[Decimal, Field(gt=0, le=100000, max_digits=12, decimal_places=2)]

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


class StrictModel(BaseModel):
    # Reject unknown fields, so typos like "ammount" fail loudly instead of being ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def luhn_valid(number: str) -> bool:
    digits = [int(c) for c in number]
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


# ---------- auth ----------


class LoginIn(StrictModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


# ---------- users ----------


class UserIn(StrictModel):
    user_id: Id
    full_name: str = Field(min_length=1, max_length=200)
    email: str = Field(max_length=254)
    home_country: CountryCode
    signup_date: date

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        if not EMAIL_RE.match(v):
            raise ValueError("must be a valid email address")
        return v.lower()


class UserPatch(StrictModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=254)
    home_country: CountryCode | None = None

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str | None) -> str | None:
        return None if v is None else UserIn.check_email(v)


# ---------- cards ----------


class CardIn(StrictModel):
    card_id: Id
    user_id: Id
    card_number: str = Field(pattern=r"^\d{16}$")
    card_type: Literal["credit", "debit"]
    issued_at: date

    @field_validator("card_number")
    @classmethod
    def check_luhn(cls, v: str) -> str:
        if not luhn_valid(v):
            raise ValueError("fails the Luhn checksum")
        return v


class CardPatch(StrictModel):
    status: Literal["active", "blocked"]


# ---------- merchants ----------


class MerchantIn(StrictModel):
    merchant_id: Id
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=500)
    category: Category
    mcc: str = Field(pattern=r"^\d{4}$")
    country: CountryCode


# ---------- transactions ----------


class LabelIn(StrictModel):
    """Synthetic ground truth. Only the generator sends this."""

    is_fraud: bool
    fraud_pattern: str | None = Field(default=None, max_length=50)


class TransactionIn(StrictModel):
    # Clients may send their own id. That makes retries safe: sending the
    # same id twice never creates two transactions (idempotency key).
    transaction_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    card_id: Id
    user_id: Id
    merchant_id: Id
    amount: Money
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    category: Category
    country: CountryCode
    device: Device
    txn_type: Literal["purchase", "refund"] = "purchase"
    original_transaction_id: uuid.UUID | None = None
    occurred_at: datetime
    label: LabelIn | None = None

    @field_validator("occurred_at")
    @classmethod
    def check_time(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("must include a timezone, for example 2026-11-01T12:00:00Z")
        if v > datetime.now(UTC) + timedelta(days=366):
            raise ValueError("is too far in the future")
        return v.astimezone(UTC)

    @model_validator(mode="after")
    def check_refund_link(self) -> TransactionIn:
        if self.txn_type == "refund" and self.original_transaction_id is None:
            raise ValueError("a refund needs original_transaction_id")
        if self.txn_type == "purchase" and self.original_transaction_id is not None:
            raise ValueError("only refunds may set original_transaction_id")
        return self

    def to_event(self) -> dict:
        """JSON-safe dict for the stream. Decimal and UUID become strings."""
        return self.model_dump(mode="json")


class ReviewIn(StrictModel):
    decision: Literal["approve", "flag"]
    note: str | None = Field(default=None, max_length=500)


# ---------- query strings ----------


class Page(StrictModel):
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class TransactionFilter(Page):
    card_id: Id | None = None
    user_id: Id | None = None
    merchant_id: Id | None = None
    category: Category | None = None
    country: CountryCode | None = None
    txn_type: Literal["purchase", "refund"] | None = None
    review_status: Literal["none", "pending", "approved", "flagged"] | None = None
    model_alert: bool | None = None
    min_amount: Decimal | None = Field(default=None, ge=0)
    max_amount: Decimal | None = Field(default=None, ge=0)
    start: datetime | None = None
    end: datetime | None = None
    sort: Literal["newest", "oldest", "score"] = "newest"

    @model_validator(mode="after")
    def check_ranges(self) -> TransactionFilter:
        if self.min_amount is not None and self.max_amount is not None:
            if self.min_amount > self.max_amount:
                raise ValueError("min_amount must not exceed max_amount")
        if self.start and self.end and self.start > self.end:
            raise ValueError("start must be before end")
        return self
