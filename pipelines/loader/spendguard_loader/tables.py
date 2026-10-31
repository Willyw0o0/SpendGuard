"""Which tables to copy and what their columns look like.

The loader copies each table as is into the warehouse `raw` schema. Cleaning
and modeling happen later in dbt. Keeping raw data unchanged means dbt models
can always be rebuilt from it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    name: str
    pg_type: str  # type in the Postgres warehouse
    sf_type: str  # type in Snowflake
    # SQL used to read the column from the source. Defaults to the column name.
    source_expr: str | None = None

    @property
    def select_sql(self) -> str:
        return f"{self.source_expr} AS {self.name}" if self.source_expr else self.name


def _audit() -> list[Column]:
    return [
        Column("created_at", "timestamptz", "TIMESTAMP_TZ"),
        Column("updated_at", "timestamptz", "TIMESTAMP_TZ"),
    ]


@dataclass(frozen=True)
class TableSpec:
    name: str
    primary_key: str
    columns: list[Column]
    # Column the watermark tracks. Every source table keeps it current with a trigger.
    watermark_column: str = "updated_at"

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


TABLES: dict[str, TableSpec] = {
    t.name: t
    for t in [
        TableSpec(
            "users",
            "user_id",
            [
                Column("user_id", "text", "VARCHAR"),
                Column("full_name", "text", "VARCHAR"),
                Column("email", "text", "VARCHAR"),
                Column("home_country", "text", "VARCHAR(2)"),
                Column("signup_date", "date", "DATE"),
                *_audit(),
            ],
        ),
        TableSpec(
            "cards",
            "card_id",
            [
                Column("card_id", "text", "VARCHAR"),
                Column("user_id", "text", "VARCHAR"),
                # PII: the full card number never reaches the warehouse. We keep a salted
                # SHA-256 hash (lets analysts count or join on a card number without seeing it)
                # and the last 4 digits (what a customer support screen shows).
                Column(
                    "card_number_hash",
                    "text",
                    "VARCHAR(64)",
                    "encode(sha256(convert_to(card_number || %(pii_salt)s, 'UTF8')), 'hex')",
                ),
                Column("card_last4", "text", "VARCHAR(4)", "right(card_number, 4)"),
                Column("card_type", "text", "VARCHAR"),
                Column("status", "text", "VARCHAR"),
                Column("issued_at", "date", "DATE"),
                *_audit(),
            ],
        ),
        TableSpec(
            "merchants",
            "merchant_id",
            [
                Column("merchant_id", "text", "VARCHAR"),
                Column("name", "text", "VARCHAR"),
                Column("description", "text", "VARCHAR"),
                Column("category", "text", "VARCHAR"),
                Column("mcc", "text", "VARCHAR(4)"),
                Column("country", "text", "VARCHAR(2)"),
                *_audit(),
            ],
        ),
        TableSpec(
            "transactions",
            "transaction_id",
            [
                Column("transaction_id", "text", "VARCHAR(36)", "transaction_id::text"),
                Column("card_id", "text", "VARCHAR"),
                Column("user_id", "text", "VARCHAR"),
                Column("merchant_id", "text", "VARCHAR"),
                Column("amount", "numeric(12,2)", "NUMBER(12,2)"),
                Column("currency", "text", "VARCHAR(3)"),
                Column("category", "text", "VARCHAR"),
                Column("country", "text", "VARCHAR(2)"),
                Column("device", "text", "VARCHAR"),
                Column("txn_type", "text", "VARCHAR"),
                Column(
                    "original_transaction_id",
                    "text",
                    "VARCHAR(36)",
                    "original_transaction_id::text",
                ),
                Column("occurred_at", "timestamptz", "TIMESTAMP_TZ"),
                Column("review_status", "text", "VARCHAR"),
                # Arrays differ between warehouses, so ship a comma separated string.
                Column("review_reasons", "text", "VARCHAR", "array_to_string(review_reasons, ',')"),
                Column("queued_at", "timestamptz", "TIMESTAMP_TZ"),
                Column("reviewed_at", "timestamptz", "TIMESTAMP_TZ"),
                Column("reviewed_by", "text", "VARCHAR"),
                Column("review_note", "text", "VARCHAR"),
                Column("fraud_score", "numeric(5,4)", "NUMBER(5,4)"),
                # Phase 6: which model scored the purchase, did it alert, and why.
                Column("model_version", "text", "VARCHAR"),
                Column("model_alert", "boolean", "BOOLEAN"),
                Column("score_reasons", "text", "VARCHAR", "array_to_string(score_reasons, ',')"),
                Column("scored_at", "timestamptz", "TIMESTAMP_TZ"),
                *_audit(),
            ],
        ),
        TableSpec(
            "fraud_labels",
            "transaction_id",
            [
                Column("transaction_id", "text", "VARCHAR(36)", "transaction_id::text"),
                Column("is_fraud", "boolean", "BOOLEAN"),
                Column("fraud_pattern", "text", "VARCHAR"),
                Column("labeled_at", "timestamptz", "TIMESTAMP_TZ"),
                *_audit(),
            ],
        ),
    ]
}
