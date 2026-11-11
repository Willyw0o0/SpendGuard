"""Check SQL from the model before it reaches the database.

This is the first of two safety layers. The second, and the one that really
counts, is the database itself: the assistant_reader login is read only, sees
only the marts schema, and has a 5 second statement timeout (see
pipelines/dbt/macros/grant_access.sql). Even if this check had a bug, the
database would still refuse to change data or read PII.

This check exists to give the model a clear error it can fix ("only SELECT
is allowed") instead of a raw Postgres error, and to reject obvious abuse
before it costs a round trip.
"""

from __future__ import annotations

import logging

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

ALLOWED_SCHEMA = "marts"

# sqlglot warns when it falls back to a generic Command. We reject those anyway.
logging.getLogger("sqlglot").setLevel(logging.ERROR)

# Functions that read files, sleep, change settings, or touch other sessions.
# The read only role blocks most of them anyway; listing them gives a clear error.
FORBIDDEN_FUNCTIONS = {
    "pg_sleep",
    "pg_sleep_for",
    "pg_sleep_until",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "lo_import",
    "lo_export",
    "dblink",
    "dblink_exec",
    "set_config",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "query_to_xml",
}

# Statement types that write or change anything. A plain SELECT never contains them.
WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,  # anything sqlglot does not model, such as COPY, GRANT, VACUUM
    exp.Into,  # SELECT ... INTO new_table
    exp.Lock,  # SELECT ... FOR UPDATE takes row locks
)


class UnsafeQuery(ValueError):
    """The SQL is not a single read only query on the marts schema."""


def check_sql(sql: str) -> str:
    """Return the SQL without a trailing semicolon, or raise UnsafeQuery with a reason."""
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise UnsafeQuery("The query is empty.")
    try:
        statements = [s for s in sqlglot.parse(text, read="postgres") if s is not None]
    except ParseError as exc:
        raise UnsafeQuery(f"Could not parse the SQL: {str(exc).splitlines()[0]}") from exc
    if len(statements) != 1:
        raise UnsafeQuery(
            "Send exactly one statement. Semicolons between statements are not allowed."
        )
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise UnsafeQuery("Only SELECT queries are allowed (WITH ... SELECT is fine).")
    for node in tree.walk():
        if isinstance(node, WRITE_NODES):
            raise UnsafeQuery(f"Only reading is allowed. Found: {type(node).__name__.upper()}.")

    for func in tree.find_all(exp.Func):
        name = (func.sql_name() if not isinstance(func, exp.Anonymous) else func.name).lower()
        if name in FORBIDDEN_FUNCTIONS:
            raise UnsafeQuery(f"The function {name} is not allowed.")

    # Every table must be in marts. Names defined by WITH are fine.
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        schema = (table.db or "").lower()
        name = table.name.lower()
        if table.catalog:
            raise UnsafeQuery("Do not name a database. Use marts.<table>.")
        if not schema and name in cte_names:
            continue
        if schema and schema != ALLOWED_SCHEMA:
            raise UnsafeQuery(
                f"Only the {ALLOWED_SCHEMA} schema is available. {schema}.{name} is not."
            )
        if not schema and name.startswith("pg_"):
            raise UnsafeQuery("System catalogs are not available. Use the describe_table tool.")
    return text
