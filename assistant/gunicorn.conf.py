"""Gunicorn settings for the assistant API.

One worker with 8 threads: a question mostly waits on the model API or the
database, so threads are enough, and Prometheus counters live in one process.
The timeout is long because a live answer can take several model calls.
"""

bind = "0.0.0.0:8200"
workers = 1
threads = 8
timeout = 120
accesslog = None

logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "spendguard_assistant.jsonlog.JsonFormatter", "service": "assistant"}
    },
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
