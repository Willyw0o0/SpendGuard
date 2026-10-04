# 012: PII handling in the warehouse

**Status:** Accepted, 2026-12-01

## Problem

The app database holds full card numbers, names, and emails. Analysts, dashboards, the ML model, and the LLM assistant all read the warehouse. None of them need raw PII, and every copy of it is a breach risk. Fraud investigators sometimes need the real name and email.

## Options

1. **Copy everything, restrict the whole warehouse.** Simple, but every analyst then needs PII access, or no access.
2. **Mask in views on top of raw tables.** Works, but the raw values still sit in tables most tools can reach.
3. **Hash or drop the most sensitive fields at load, mask the rest in the models, and grant access per schema.**
4. **Column level masking policies only** (Snowflake). Strong, but Postgres has no equivalent, so the local stack would not show it.

## Decision

Option 3, with option 4 added on Snowflake.

- **Card number:** never loaded. The loader writes a salted SHA-256 hash (`card_number_hash`) and the last 4 digits. The salt is `PII_HASH_SALT` from the environment. The hash still lets you join or count distinct cards.
- **Name and email:** loaded to `raw`, masked in `dim_users` with the `mask_name` and `mask_email` macros. Unmasked copies live only in `pii.pii_users`.
- **Access:** the `grant_access` on-run-end macro creates `wh_analyst` (marts, reports) and `wh_pii_reader` (adds pii). `raw`, `staging`, and `intermediate` stay private to the pipeline user.
- **Guards:** dbt tests fail the build if a 16 digit number or a raw email or name shows up in the marts.

## Tradeoffs

- **Gain:** The most dangerous field cannot leak from the warehouse because it is not there.
- **Gain:** Analysts get everything they need from one schema with one role.
- **Cost:** A hash is stable, so the same card always has the same hash. Without the salt this would allow a lookup table attack on the small card number space. The salt must stay secret and must not change, or old and new hashes will not match.
- **Cost:** Masking in models means a new PII column is unsafe until someone masks it. The data dictionary check and the `assert_marts_have_no_raw_pii` test reduce this risk, but do not remove it.
- **Revisit when:** moving to Snowflake for real. Then use tag based masking policies on every PII column and drop the masked copies.
