"""Request ids, access logs, and Prometheus metrics for the Flask API.

For every request:
1. Take the caller's X-Request-ID header, or make a new id.
2. Bind it to the log context, so every log line in the request carries it.
3. Time the request and record it in a Prometheus histogram.
4. Write one JSON access log line and return the id in X-Request-ID.

The id also travels to the stream as a Kafka header (see routes.py), so the
consumer's log lines for that transaction carry the same request_id.

Gunicorn runs several worker processes. Each has its own memory, so
prometheus_client's multiprocess mode is used: workers write metric values to
files in PROMETHEUS_MULTIPROC_DIR and /metrics adds them up. Without that
directory (tests, flask run) the normal single process registry is used.
"""

from __future__ import annotations

import logging
import os
import time

from flask import Flask, Response, g, request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)

from .jsonlog import new_id, start_context

log = logging.getLogger("api.access")

# Buckets in seconds. Most API calls should finish in 5 to 100 ms. The 0.5 s
# bucket matches the latency alert threshold in dashboards/prometheus/alerts.yml.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)

REQUEST_LATENCY = Histogram(
    "spendguard_api_request_duration_seconds",
    "API request duration by method, route, and status code.",
    ["method", "endpoint", "status"],
    buckets=LATENCY_BUCKETS,
)
EVENTS_PUBLISHED = Counter(
    "spendguard_api_events_published_total",
    "Events the API published to the stream, by topic and outcome.",
    ["topic", "outcome"],
)

# Paths we do not time or log: scrapes and health checks run every few
# seconds and would drown out real traffic.
SKIP_PATHS = {"/metrics", "/health"}


def endpoint_label() -> str:
    """Use the route pattern (/transactions/<transaction_id>), not the real path.

    Real paths contain ids, and one label value per id would create millions
    of time series in Prometheus.
    """
    return request.url_rule.rule if request.url_rule else "unmatched"


def metrics_response() -> Response:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
    else:
        registry = REGISTRY
    return Response(generate_latest(registry), mimetype=CONTENT_TYPE_LATEST)


def init_app(app: Flask) -> None:
    @app.before_request
    def _start():
        g.request_id = request.headers.get("X-Request-ID") or new_id()
        g.started = time.perf_counter()
        start_context(request_id=g.request_id)

    @app.after_request
    def _finish(response):
        response.headers["X-Request-ID"] = g.get("request_id", "")
        if request.path in SKIP_PATHS or "started" not in g:
            return response
        seconds = time.perf_counter() - g.started
        REQUEST_LATENCY.labels(request.method, endpoint_label(), str(response.status_code)).observe(
            seconds
        )
        log.info(
            "request",
            extra={
                "method": request.method,
                "path": request.path,
                "endpoint": endpoint_label(),
                "status": response.status_code,
                "duration_ms": round(seconds * 1000, 1),
            },
        )
        return response

    app.add_url_rule("/metrics", "metrics", metrics_response)
