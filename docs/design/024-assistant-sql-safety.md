# 024: Keeping model written SQL safe

**Status:** Accepted, 2026-12-01

## Problem

The assistant runs SQL that a language model wrote. A wrong or manipulated query could change data, read PII, or run for an hour. Prompt rules ("only read") are not a security boundary.

## Options

1. **Prompt rules only.** Free, and not enforceable.
2. **Check the SQL in Python** with a parser. Clear error messages, but a parser bug or an unknown function lets something through.
3. **Limit the database login** so the database refuses anything outside the rules, whatever SQL arrives.

## Decision

Option 3 as the real boundary, option 2 in front of it for clear errors, option 1 so the model rarely hits either.

The database (`assistant_reader`, created by `pipelines/dbt/macros/grant_access.sql`):

- `SELECT` on the `marts` schema only. No `pii`, `raw`, `staging`, or `reports`. No write grants anywhere.
- `default_transaction_read_only = on`, `statement_timeout = 5s`, `idle_in_transaction_session_timeout = 10s`, `temp_file_limit = 100MB`, connection limit 10.
- The assistant gets only this password. It never sees the pipeline user.

The row limit: every query is wrapped as `SELECT * FROM (<query>) LIMIT 201`, so the database stops after 201 rows. The model gets 200 and a `truncated` flag.

The Python guard (`guard.py`, sqlglot): exactly one statement, a SELECT or WITH ... SELECT, no write nodes anywhere in the tree (including `WITH ... DELETE` and `SELECT INTO`), no `FOR UPDATE`, only `marts` tables, and no functions such as `pg_sleep`, `pg_read_file`, `dblink`, or `set_config`.

`assistant/tests/test_db.py` connects as `assistant_reader` with no guard in the way and proves writes, other schemas, and long queries fail.

## Tradeoffs

- A 5 second timeout stops some honest heavy questions. The marts are pre aggregated, so real questions finish in milliseconds.
- Masked columns in the marts (`email_masked`, `card_last4`) are visible to the assistant. That matches what any analyst sees.
- On Snowflake the same idea needs a role (created by the macro) and a user with `STATEMENT_TIMEOUT_IN_SECONDS`, created once by hand.
