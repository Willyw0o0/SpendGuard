"""All SQL for the API lives here.

Routes and GraphQL resolvers call these functions instead of writing SQL
inline, so each query exists once and is easy to test and review.
Every query uses parameters (%s / %(name)s). Values are never pasted into the
SQL string, which prevents SQL injection.
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection, sql

from .schemas import TransactionFilter

# Columns the API returns. card_number is deliberately missing.
CARD_COLUMNS = "card_id, user_id, right(card_number, 4) AS card_last4, card_type, status, issued_at, created_at, updated_at"
TXN_COLUMNS = """
    transaction_id, card_id, user_id, merchant_id, amount, currency, category, country,
    device, txn_type, original_transaction_id, occurred_at, review_status, review_reasons,
    queued_at, reviewed_at, reviewed_by, review_note, fraud_score, model_version, model_alert,
    score_reasons, scored_at, created_at, updated_at
"""


# ---------- accounts ----------


def get_account(conn: Connection, username: str) -> dict | None:
    return conn.execute(
        "SELECT username, password_hash, role FROM api_accounts WHERE username = %s", (username,)
    ).fetchone()


def upsert_account(conn: Connection, username: str, password_hash: str, role: str) -> None:
    conn.execute(
        """
        INSERT INTO api_accounts (username, password_hash, role) VALUES (%s, %s, %s)
        ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role
        """,
        (username, password_hash, role),
    )


# ---------- generic helpers ----------


def _page(
    conn: Connection,
    base: str,
    where: list[sql.Composable],
    params: dict,
    order: str,
    limit: int,
    offset: int,
) -> dict:
    """Run a filtered, paginated SELECT and a matching COUNT(*)."""
    where_sql = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(where) if where else sql.SQL("")
    query = (
        sql.SQL(base) + where_sql + sql.SQL(f" ORDER BY {order} LIMIT %(limit)s OFFSET %(offset)s")
    )
    count_query = sql.SQL("SELECT count(*) AS n FROM ({}) AS q").format(sql.SQL(base) + where_sql)
    items = conn.execute(query, {**params, "limit": limit, "offset": offset}).fetchall()
    total = conn.execute(count_query, params).fetchone()["n"]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def _update(
    conn: Connection, table: str, key: str, key_value: Any, changes: dict, returning: str
) -> dict | None:
    """UPDATE only the given columns. Column names come from our pydantic models, never from users."""
    if not changes:
        return conn.execute(
            sql.SQL("SELECT {} FROM {} WHERE {} = %s").format(
                sql.SQL(returning), sql.Identifier(table), sql.Identifier(key)
            ),
            (key_value,),
        ).fetchone()
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(col), sql.Placeholder(col)) for col in changes
    )
    query = sql.SQL("UPDATE {} SET {} WHERE {} = %(_key)s RETURNING {}").format(
        sql.Identifier(table), assignments, sql.Identifier(key), sql.SQL(returning)
    )
    return conn.execute(query, {**changes, "_key": key_value}).fetchone()


# ---------- users ----------


def insert_user(conn: Connection, user: dict) -> dict:
    return conn.execute(
        """
        INSERT INTO users (user_id, full_name, email, home_country, signup_date)
        VALUES (%(user_id)s, %(full_name)s, %(email)s, %(home_country)s, %(signup_date)s)
        RETURNING *
        """,
        user,
    ).fetchone()


def get_user(conn: Connection, user_id: str) -> dict | None:
    return conn.execute("SELECT * FROM users WHERE user_id = %s", (user_id,)).fetchone()


def list_users(conn: Connection, limit: int, offset: int, country: str | None = None) -> dict:
    where, params = [], {}
    if country:
        where.append(sql.SQL("home_country = %(country)s"))
        params["country"] = country
    return _page(conn, "SELECT * FROM users", where, params, "user_id", limit, offset)


def update_user(conn: Connection, user_id: str, changes: dict) -> dict | None:
    return _update(conn, "users", "user_id", user_id, changes, "*")


# ---------- cards ----------


def insert_card(conn: Connection, card: dict) -> dict:
    return conn.execute(
        f"""
        INSERT INTO cards (card_id, user_id, card_number, card_type, issued_at)
        VALUES (%(card_id)s, %(user_id)s, %(card_number)s, %(card_type)s, %(issued_at)s)
        RETURNING {CARD_COLUMNS}
        """,
        card,
    ).fetchone()


def get_card(conn: Connection, card_id: str) -> dict | None:
    return conn.execute(
        f"SELECT {CARD_COLUMNS} FROM cards WHERE card_id = %s", (card_id,)
    ).fetchone()


def list_cards(conn: Connection, limit: int, offset: int, user_id: str | None = None) -> dict:
    where, params = [], {}
    if user_id:
        where.append(sql.SQL("user_id = %(user_id)s"))
        params["user_id"] = user_id
    return _page(conn, f"SELECT {CARD_COLUMNS} FROM cards", where, params, "card_id", limit, offset)


def update_card(conn: Connection, card_id: str, changes: dict) -> dict | None:
    return _update(conn, "cards", "card_id", card_id, changes, CARD_COLUMNS)


# ---------- merchants ----------


def insert_merchant(conn: Connection, merchant: dict) -> dict:
    return conn.execute(
        """
        INSERT INTO merchants (merchant_id, name, description, category, mcc, country)
        VALUES (%(merchant_id)s, %(name)s, %(description)s, %(category)s, %(mcc)s, %(country)s)
        RETURNING *
        """,
        merchant,
    ).fetchone()


def get_merchant(conn: Connection, merchant_id: str) -> dict | None:
    return conn.execute("SELECT * FROM merchants WHERE merchant_id = %s", (merchant_id,)).fetchone()


def list_merchants(conn: Connection, limit: int, offset: int, category: str | None = None) -> dict:
    where, params = [], {}
    if category:
        where.append(sql.SQL("category = %(category)s"))
        params["category"] = category
    return _page(conn, "SELECT * FROM merchants", where, params, "merchant_id", limit, offset)


# ---------- transactions ----------


def get_transaction(conn: Connection, transaction_id: str) -> dict | None:
    return conn.execute(
        f"SELECT {TXN_COLUMNS} FROM transactions WHERE transaction_id = %s", (transaction_id,)
    ).fetchone()


def transaction_exists(conn: Connection, transaction_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM transactions WHERE transaction_id = %s", (transaction_id,)
    ).fetchone()
    return row is not None


# Fixed ORDER BY clauses, picked by name, so no user text reaches the SQL.
# "score" puts the riskiest first (unscored last); "oldest" is first in, first out.
TXN_SORTS = {
    "newest": "occurred_at DESC, transaction_id",
    "oldest": "occurred_at, transaction_id",
    "score": "fraud_score DESC NULLS LAST, occurred_at, transaction_id",
}


def list_transactions(conn: Connection, f: TransactionFilter) -> dict:
    # Each filter adds one condition. Equality filters share a loop.
    where: list[sql.Composable] = []
    params: dict[str, Any] = {}
    for col in [
        "card_id",
        "user_id",
        "merchant_id",
        "category",
        "country",
        "txn_type",
        "review_status",
        "model_alert",
    ]:
        value = getattr(f, col)
        if value is not None:
            where.append(sql.SQL("{} = {}").format(sql.Identifier(col), sql.Placeholder(col)))
            params[col] = value
    ranges = [
        ("min_amount", "amount >= %(min_amount)s"),
        ("max_amount", "amount <= %(max_amount)s"),
        ("start", "occurred_at >= %(start)s"),
        ("end", "occurred_at < %(end)s"),
    ]
    for name, condition in ranges:
        value = getattr(f, name)
        if value is not None:
            where.append(sql.SQL(condition))
            params[name] = value
    return _page(
        conn, f"SELECT {TXN_COLUMNS} FROM transactions", where, params,
        TXN_SORTS[f.sort], f.limit, f.offset,
    )  # fmt: skip


def review_transaction(
    conn: Connection, transaction_id: str, status: str, reviewer: str, note: str | None
) -> dict | None:
    return conn.execute(
        f"""
        UPDATE transactions
        SET review_status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s
        WHERE transaction_id = %s
        RETURNING {TXN_COLUMNS}
        """,
        (status, reviewer, note, transaction_id),
    ).fetchone()


def card_owner(conn: Connection, card_id: str) -> dict | None:
    """Card owner and home country, for validation and review rules."""
    return conn.execute(
        """
        SELECT c.user_id, u.home_country
        FROM cards c JOIN users u USING (user_id)
        WHERE c.card_id = %s
        """,
        (card_id,),
    ).fetchone()


NO_SCORE = {"fraud_score": None, "model_version": None, "model_alert": None,
            "score_reasons": None, "scored_at": None}  # fmt: skip


def insert_transaction(
    conn: Connection, txn: dict, review_reasons: list[str], score: dict | None = None
) -> bool:
    """Insert one transaction and its label. Return False if it already existed.

    ON CONFLICT DO NOTHING makes the write idempotent. The stream delivers
    "at least once", so the same event can arrive twice after a crash.
    `score` holds the fraud model columns (see scoring.score_columns), or None.
    """
    status = "pending" if review_reasons else "none"
    row = conn.execute(
        """
        INSERT INTO transactions (
            transaction_id, card_id, user_id, merchant_id, amount, currency, category, country,
            device, txn_type, original_transaction_id, occurred_at,
            review_status, review_reasons, queued_at,
            fraud_score, model_version, model_alert, score_reasons, scored_at
        ) VALUES (
            %(transaction_id)s, %(card_id)s, %(user_id)s, %(merchant_id)s, %(amount)s, %(currency)s,
            %(category)s, %(country)s, %(device)s, %(txn_type)s, %(original_transaction_id)s,
            %(occurred_at)s, %(review_status)s, %(review_reasons)s,
            CASE WHEN %(review_status)s = 'pending' THEN now() END,
            %(fraud_score)s, %(model_version)s, %(model_alert)s, %(score_reasons)s, %(scored_at)s
        )
        ON CONFLICT (transaction_id) DO NOTHING
        RETURNING transaction_id
        """,
        {
            **txn,
            **NO_SCORE,
            **(score or {}),
            "review_status": status,
            "review_reasons": review_reasons,
        },
    ).fetchone()
    if row is None:
        return False
    label = txn.get("label")
    if label:
        conn.execute(
            """
            INSERT INTO fraud_labels (transaction_id, is_fraud, fraud_pattern)
            VALUES (%s, %s, %s) ON CONFLICT (transaction_id) DO NOTHING
            """,
            (txn["transaction_id"], label["is_fraud"], label.get("fraud_pattern")),
        )
    return True
