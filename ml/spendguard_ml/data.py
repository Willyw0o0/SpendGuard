"""Read model data from the warehouse marts.

The model reads the warehouse, not the app database: marts are tested,
documented, and hold no PII. It connects as the read only bi_reader login.
"""

from __future__ import annotations

import os

import pandas as pd

TRANSACTIONS_SQL = """
SELECT transaction_id, card_id, user_id, occurred_at, amount::float8 AS amount,
       category, txn_country AS country, home_country, device, txn_type,
       is_fraud, fraud_pattern, is_rule_flagged, fraud_score::float8 AS fraud_score
FROM marts.fct_transactions
ORDER BY occurred_at, transaction_id
"""

MERCHANTS_SQL = """
SELECT merchant_id, merchant_name, merchant_description, merchant_category, merchant_country
FROM marts.dim_merchants
ORDER BY merchant_id
"""


def dsn() -> str:
    env = os.environ.get
    return (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('WAREHOUSE_DB', 'spendguard_wh')} user=bi_reader "
        f"password={env('BI_READER_PASSWORD', '')}"
    )


def read_sql(sql: str, conninfo: str | None = None) -> pd.DataFrame:
    import psycopg

    with psycopg.connect(conninfo or dsn()) as conn:
        cur = conn.execute(sql)
        columns = [c.name for c in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=columns)


def load_transactions(conninfo: str | None = None) -> pd.DataFrame:
    df = read_sql(TRANSACTIONS_SQL, conninfo)
    df["occurred_at"] = pd.to_datetime(df["occurred_at"], utc=True)
    df["transaction_id"] = df["transaction_id"].astype(str)
    return df


def load_merchants(conninfo: str | None = None) -> pd.DataFrame:
    return read_sql(MERCHANTS_SQL, conninfo)
