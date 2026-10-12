# 016: Structured JSON logs with request and run ids

**Status:** Accepted, 2026-12-01

## Problem

Logs were plain text lines from each service. To follow one transaction from the API call through the stream to the database write, you had to match timestamps across containers by eye. Log tools (Loki, CloudWatch Logs Insights, Elasticsearch) also work far better with fields than with free text.

## Options

1. **Keep text logs** and grep. Fine for one service, painful across five.
2. **A logging library** such as structlog in Python. Good features, but another dependency and API for each service.
3. **Python's standard logging with a small JSON formatter**, plus a context variable for ids. Go uses its standard `log/slog` JSON handler.

## Decision

Option 3.

- `jsonlog.py` (about 100 lines) formats every record as one JSON line: `ts`, `level`, `service`, `logger`, `msg`, any bound ids, and any `extra={...}` fields. `LOG_FORMAT=text` switches back to plain lines for reading by eye.
- Ids live in a `ContextVar`, so each request or thread keeps its own.
- **API:** each request gets a `request_id` (or keeps the caller's `X-Request-ID`), returned in the response header and written on one access log line with method, route, status, duration, and user.
- **Stream:** the API puts the `request_id` in the Kafka message headers. The consumer logs it with the offset, so one id links the API call to the database write.
- **Batch jobs** (generator, loader, reconcile) bind a `run_id` per run. The Go collector logs a `request_id` per scrape.
- Each Python image is built from its own folder, so each has a copy of `jsonlog.py`. A test fails if the copies differ.

## Tradeoffs

- **Gain:** One query (`request_id = "..."`) finds every line for a transaction across services.
- **Gain:** No new dependencies.
- **Cost:** Four copies of one file. The drift test keeps them equal, but a shared package would be cleaner once there is a private package index.
- **Cost:** Airflow writes its own task logs in its own format. Our code inside Airflow tasks still logs fields, but the outer line format is Airflow's.
- **Revisit when:** logs ship to a central store. Then add a log shipper (Promtail or Fluent Bit) to Compose.
