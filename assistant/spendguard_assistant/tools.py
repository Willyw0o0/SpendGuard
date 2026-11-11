"""Tool definitions the model sees, and the code that runs each tool.

The model never touches the database directly. It asks for a tool by name,
this file runs it against the Warehouse, and the result goes back as JSON.
Errors go back too (is_error), so the model can read them and fix its SQL.
"""

from __future__ import annotations

import json

from .db import QueryError, Warehouse
from .guard import UnsafeQuery

# strict: the API guarantees the input matches the schema exactly.
TOOLS = [
    {
        "name": "list_tables",
        "description": (
            "List every table you can query, with a one line description and an approximate "
            "row count. All tables are in the marts schema of the SpendGuard warehouse."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "describe_table",
        "description": (
            "Show the columns of one table: name, type, and what the column means. "
            "Call this before writing SQL against a table you have not described yet."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "table": {
                    "type": "string",
                    "description": "Table name, for example marts.fct_transactions",
                }
            },
            "required": ["table"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "run_query",
        "description": (
            "Run one read only PostgreSQL SELECT on the marts schema and get the rows back. "
            "At most 200 rows are returned; truncated is true when there were more, so "
            "aggregate in SQL instead of reading raw rows. Queries time out after 5 seconds."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "A single SELECT statement"}},
            "required": ["sql"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

TOOL_NAMES = [t["name"] for t in TOOLS]


def run_tool(warehouse: Warehouse, name: str, tool_input: dict) -> tuple[dict, bool]:
    """Run one tool. Return (result, is_error). Never raises for model mistakes."""
    try:
        if name == "list_tables":
            return {"tables": warehouse.list_tables()}, False
        if name == "describe_table":
            return warehouse.describe_table(str(tool_input.get("table", ""))), False
        if name == "run_query":
            return warehouse.run_query(str(tool_input.get("sql", ""))), False
        return {"error": f"Unknown tool {name}. Use one of {TOOL_NAMES}."}, True
    except UnsafeQuery as exc:
        return {"error": f"Query rejected: {exc}"}, True
    except QueryError as exc:
        return {"error": f"Database error: {exc}"}, True


def as_text(result: dict) -> str:
    """Tool results go to the model as compact JSON text."""
    return json.dumps(result, separators=(",", ":"), default=str)
