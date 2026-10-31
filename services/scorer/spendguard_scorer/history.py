"""Read a cardholder's recent purchases from the app database.

The scorer computes features at request time, so it needs the same 90 days
of history the model saw in training. It connects read only: a bug here can
never change data.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from psycopg_pool import ConnectionPool
from spendguard_ml.features import HISTORY_WINDOW, INPUT_COLUMNS

HISTORY_SQL = """
SELECT t.transaction_id::text, t.card_id, t.user_id, t.occurred_at, t.amount::float8 AS amount,
       t.category, t.country, u.home_country, t.device
FROM transactions t
JOIN users u USING (user_id)
WHERE t.user_id = %(user_id)s
  AND t.txn_type = 'purchase'
  AND t.occurred_at >= %(since)s
  AND t.occurred_at <= %(until)s
  AND t.transaction_id <> %(transaction_id)s::uuid
"""

HOME_SQL = "SELECT home_country FROM users WHERE user_id = %s"


class HistoryStore:
    def __init__(self, dsn: str) -> None:
        # Every session is read only, enforced by Postgres.
        self.pool = ConnectionPool(
            dsn, min_size=1, max_size=4, open=False,
            kwargs={"options": "-c default_transaction_read_only=on"},
        )  # fmt: skip
        self._opened = False

    def _conn(self):
        if not self._opened:
            self.pool.open(wait=True, timeout=10)
            self._opened = True
        return self.pool.connection()

    def load(self, purchase: dict, occurred_at: datetime) -> tuple[str | None, pd.DataFrame]:
        """Return (home_country, history frame) for this purchase's user."""
        with self._conn() as conn:
            home = conn.execute(HOME_SQL, (purchase["user_id"],)).fetchone()
            rows = conn.execute(
                HISTORY_SQL,
                {
                    "user_id": purchase["user_id"],
                    "since": occurred_at - HISTORY_WINDOW.to_pytimedelta(),
                    "until": occurred_at,
                    "transaction_id": str(purchase["transaction_id"]),
                },
            ).fetchall()
        return (home[0] if home else None), pd.DataFrame(rows, columns=INPUT_COLUMNS)
