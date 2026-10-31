"""Gunicorn settings for the scorer.

One worker with 4 threads: the model loads once (about 2 MB in memory), and
Prometheus counters live in that one process, so no multiprocess setup is
needed. Gunicorn's own log lines use the same JSON format as the app.
"""

bind = "0.0.0.0:8100"
workers = 1
threads = 4
accesslog = None

logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "spendguard_scorer.jsonlog.JsonFormatter", "service": "scorer"}},
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "stream": "ext://sys.stdout",
        }
    },
    # No root handler: the app adds its own in setup_logging() (see services/api/gunicorn.conf.py).
    "root": {"handlers": [], "level": "INFO"},
    "loggers": {
        "gunicorn.error": {"handlers": ["stdout"], "level": "INFO", "propagate": False},
        "gunicorn.access": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
    },
}
