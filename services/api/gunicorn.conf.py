"""Gunicorn settings for the API container.

Two jobs beyond the basics:
1. JSON logs. Gunicorn's own messages (startup, worker restarts) use the same
   JSON format as the app. The access log is off because the app writes its
   own access line with a request_id (see spendguard_api/observability.py).
2. Prometheus multiprocess mode. Each worker writes metrics to files in
   PROMETHEUS_MULTIPROC_DIR. The folder is emptied at startup, and a dead
   worker's files are marked so its gauges stop counting.
"""

import os
import shutil

bind = f"0.0.0.0:{os.environ.get('API_INTERNAL_PORT', '8000')}"
workers = int(os.environ.get("API_WORKERS", "2"))
threads = 4
accesslog = None

logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "spendguard_api.jsonlog.JsonFormatter", "service": "api"},
    },
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "stream": "ext://sys.stdout",
        },
    },
    # Gunicorn merges this over its defaults, which point the root logger at a
    # "console" handler that we do not define, so the root is set here too. It
    # gets no handler: the app adds its own in setup_logging(), and a second one
    # here would print every app log line twice.
    "root": {"handlers": [], "level": "INFO"},
    "loggers": {
        "gunicorn.error": {"handlers": ["stdout"], "level": "INFO", "propagate": False},
        # Off (WARNING): the app writes its own access line with a request_id.
        "gunicorn.access": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
    },
}


def on_starting(server):
    metrics_dir = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if metrics_dir:
        shutil.rmtree(metrics_dir, ignore_errors=True)
        os.makedirs(metrics_dir, exist_ok=True)


def child_exit(server, worker):
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(worker.pid)
