# 008: Incremental loads with updated_at watermarks

**Status:** Accepted, 2026-12-01

## Problem

The warehouse must stay within 15 minutes of the app database. Copying every table in full on each run wastes time and grows with data. Reruns after a failure must never create duplicates.

## Options

1. **Full reload each run.** Simple and always correct. Cost grows with table size.
2. **Log based CDC** (Debezium reading the Postgres write ahead log). Captures deletes and every change. Needs Kafka Connect, replication slots, and more operations work.
3. **Watermark based CDC** on `updated_at`. Each run copies rows changed since the last run.

## Decision

Option 3, in `pipelines/loader`.

- Every app table has `updated_at`, set by a trigger on every UPDATE (Phase 1 migration).
- The warehouse stores one high watermark per table in `raw._load_watermarks`.
- A run reads rows with `watermark < updated_at <= now() - safety lag`, streams them with a server side cursor, and COPYs them into a temp stage table.
- It upserts the stage into `raw.<table>` on the primary key, but only replaces a row with a newer version (`WHERE existing.updated_at < new.updated_at`).
- The upsert and the new watermark commit in one transaction. A crash leaves neither. Each run is logged in `raw._load_runs`.
- The safety lag (default 10 seconds) covers rows whose transaction committed after a later row was already loaded.

## Tradeoffs

- **Gain:** Fast runs that only touch changed rows. Tested: reruns add nothing, a lost watermark reloads without duplicates, a crash mid-load leaves no partial rows.
- **Gain:** Same pattern ports to Snowflake (MERGE) and to the AWS Lambda version.
- **Cost:** Hard deletes are invisible. The app never deletes rows today. If it starts, add a `deleted_at` soft delete column.
- **Cost:** Correctness depends on every writer updating `updated_at`. The trigger enforces this in the database, not in app code.
- **Cost:** Rows are only as fresh as the schedule plus the safety lag.
- **Revisit when:** deletes matter or freshness under a minute is needed. Then move to log based CDC.
