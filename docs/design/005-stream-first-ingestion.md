# 005: Stream first ingestion with a dead letter topic

**Status:** Accepted, 2026-12-01

## Problem

New transactions arrive through the API. They must reach Postgres without loss, even when Postgres is slow, restarting, or rejects a bad record. One bad event must not block the rest.

## Options

1. **API writes to Postgres directly.** Simplest. If Postgres is down, the API fails and the client must retry. No buffer.
2. **API publishes to Redpanda, a consumer writes to Postgres.** The topic buffers events. Retries and failures are handled in one place.
3. **Change data capture from the API database** (Debezium). Good for replication, but it still needs a direct write first.

## Decision

Option 2. The API validates the request, checks that the card and merchant exist, then publishes to `transactions.raw` keyed by `card_id` and returns 202 Accepted. A consumer group reads the topic and writes to Postgres.

- **At least once delivery.** The consumer commits the offset only after the write (or after dead lettering). A crash means the event is read again.
- **Idempotent write.** Clients may send their own `transaction_id`. The insert uses `ON CONFLICT DO NOTHING`, so a repeat delivery changes nothing.
- **Retries.** Transient database errors retry with exponential backoff (0.5s, 1s, 2s, ...) up to `CONSUMER_MAX_RETRIES`.
- **Dead letter topic.** Bad JSON, failed validation, and rows Postgres rejects go to `transactions.dlq` at once, with the error, the source offset, and the original payload. Events that exhaust retries go there too.
- **Ordering.** Keying by `card_id` keeps each card's events in order within a partition, which later velocity features depend on.

## Tradeoffs

- **Gain:** The API survives database outages. Failed events are kept and explained, never lost.
- **Gain:** Redpanda is Kafka compatible, so the same code works on Confluent Cloud or Amazon MSK.
- **Cost:** Eventual consistency. A client that reads right after a 202 may not see its row for a moment.
- **Cost:** More moving parts: broker, consumer, and DLQ to monitor. Phase 4 adds lag and DLQ metrics.
- **Cost:** The API checks references before publishing, which adds two small reads per request. Worth it for clear 422 errors.
- **Revisit when:** throughput needs batching. The consumer writes one row per event today. Batched inserts would raise throughput if the stream grows.
