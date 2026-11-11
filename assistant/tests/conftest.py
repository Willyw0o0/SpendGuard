"""Fakes for assistant tests: a model that returns canned replies and a
warehouse that records calls. Database tests use the real warehouse."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from spendguard_assistant.llm import Reply

ROOT = Path(__file__).resolve().parents[2]


def env() -> dict[str, str]:
    """Settings from .env, overridden by the real environment."""
    values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    values.update(os.environ)
    return values


def tool_use(i: int, name: str, **tool_input) -> dict:
    return {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": tool_input}


def text(t: str) -> dict:
    return {"type": "text", "text": t}


class FakeModel:
    """Returns the given replies in order and keeps every request it got."""

    source = "fake"

    def __init__(self, replies: list[Reply]):
        self.replies = list(replies)
        self.requests: list[list[dict]] = []

    def create(self, messages):
        self.requests.append([dict(m) for m in messages])
        return self.replies.pop(0)


class FakeWarehouse:
    def __init__(self, rows=None, fail_sql: set[str] | None = None):
        self.rows = rows if rows is not None else [[42]]
        self.fail_sql = fail_sql or set()
        self.queries: list[str] = []

    def list_tables(self):
        return [{"table": "marts.dim_users", "description": "cardholders", "approx_rows": 500}]

    def describe_table(self, table):
        return {
            "table": table,
            "columns": [{"name": "user_id", "type": "text", "description": "id"}],
        }

    def run_query(self, sql):
        from spendguard_assistant.db import QueryError
        from spendguard_assistant.guard import check_sql

        check_sql(sql)
        self.queries.append(sql)
        if sql in self.fail_sql:
            raise QueryError('column "nope" does not exist')
        return {
            "columns": ["n"],
            "rows": self.rows,
            "row_count": len(self.rows),
            "truncated": False,
            "ms": 1,
        }


@pytest.fixture
def warehouse():
    return FakeWarehouse()
