"""Database connection pool.

A pool keeps a few open connections and lends them to requests, which is much
faster than opening a new connection per request. The pool opens lazily, so
code paths that never touch the database (for example input validation) work
without one.
"""

from __future__ import annotations

from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class Database:
    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 10) -> None:
        self.pool = ConnectionPool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            open=False,
            kwargs={"row_factory": dict_row},
        )
        self._opened = False

    @contextmanager
    def connection(self):
        """Borrow a connection. Commits on success, rolls back on error."""
        if not self._opened:
            self.pool.open(wait=True, timeout=10)
            self._opened = True
        with self.pool.connection() as conn:
            yield conn

    def close(self) -> None:
        if self._opened:
            self.pool.close()
