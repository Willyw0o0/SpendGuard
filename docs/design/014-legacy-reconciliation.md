# 014: Migrating legacy reports with reconciliation

**Status:** Accepted, 2026-12-01

## Problem

Ten reports run as raw SQL against the app database. We want to move them to dbt models on the tested warehouse. Report users will not trust new numbers unless we can show where they match the old ones and explain every place they differ.

## Options

1. **Rewrite and switch over.** Fast. Any difference is found by a user after launch.
2. **Compare by hand** in a spreadsheet once. Catches problems once, then the reports drift.
3. **Automated reconciliation:** a script runs each legacy query and its rewrite, compares them, and fails on any unexplained difference.

## Decision

Option 3, in `pipelines/reconcile`.

- `checks.yaml` lists each legacy query with its dbt model, key columns, measures, and totals.
- For each check the script compares row counts, totals, keys present on only one side, duplicate keys, and each measure per key (tolerance 0.01).
- Each check ends as `match`, `explained` (a difference with a written `known_difference`), or `unexpected`. Unexpected fails the run. An explained check still fails if a total changes that the explanation does not allow (`totals_may_differ`).
- It refuses to run when the warehouse is behind the app, since lag would look like a bug.
- Output: `docs/reports/reconciliation_report.md` and a JSON copy. CI runs it after every demo build.

Four legacy queries keep real world bugs on purpose (Eastern time days, refunds added, chains merged by name, integer division). The report finds and explains all four. The other six match exactly.

## Tradeoffs

- **Gain:** Every number in the new reports is either proven equal or explained in writing.
- **Gain:** The check stays in CI, so a later model change that breaks parity fails the build.
- **Cost:** Only compares what is listed. A wrong key choice can hide a difference.
- **Cost:** Legacy queries run against the app database. On a large real system, run them on a replica.
- **Revisit when:** the legacy reports are retired. Then delete the legacy SQL and keep the dbt tests.
