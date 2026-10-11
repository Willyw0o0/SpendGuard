"""Structured JSON logging, one JSON object per line on stdout.

Every Python service has an identical copy of this file (each Docker image
is built from its own folder). tests/test_foundations.py fails if the copies
drift apart.

Usage:
    setup_logging("api")                  # once, at process start
    with log_context(request_id="abc"):   # fields added to every line inside
        log.info("loaded", extra={"rows": 5})

Output:
    {"ts": "2026-12-01T12:00:00.123Z", "level": "info", "service": "api",
     "logger": "loader", "msg": "loaded", "request_id": "abc", "rows": 5}

Set LOG_FORMAT=text for plain lines when reading logs by eye.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import sys
import uuid
from datetime import UTC, datetime

# Fields bound with log_context(). A ContextVar keeps them separate per thread
# and per request, so two requests never see each other's ids.
# The default is None, not {}, because a shared mutable default is a classic bug.
_context: contextvars.ContextVar[dict | None] = contextvars.ContextVar("log_context", default=None)


def _fields() -> dict:
    return _context.get() or {}


# Attributes every LogRecord has. Anything else came from extra={...}.
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


def new_id() -> str:
    """Short random id for a request or a run."""
    return uuid.uuid4().hex[:16]


@contextlib.contextmanager
def log_context(**fields):
    """Add fields to every log line written inside the with block."""
    token = _context.set({**_fields(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def bind(**fields) -> None:
    """Add fields for the rest of the current context (a request or a thread)."""
    _context.set({**_fields(), **fields})


def start_context(**fields) -> None:
    """Replace all bound fields. Call at the start of each request, because a
    worker thread is reused and must not keep the last request's fields."""
    _context.set(dict(fields))


def current(field: str):
    return _fields().get(field)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str = "") -> None:
        super().__init__()
        self.service = service or os.environ.get("SERVICE_NAME", "spendguard")

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")[
                :-6
            ]
            + "Z",
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        entry.update(_fields())
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD})
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(service: str, level: str | None = None) -> None:
    """Send all logs to stdout as JSON (or text if LOG_FORMAT=text)."""
    handler = logging.StreamHandler(sys.stdout)
    if os.environ.get("LOG_FORMAT") == "text":
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    else:
        handler.setFormatter(JsonFormatter(service))
    handler._spendguard = True  # marks our handler so a second call replaces it
    root = logging.getLogger()
    # Keep handlers added by others (for example pytest's log capture).
    root.handlers[:] = [h for h in root.handlers if not getattr(h, "_spendguard", False)]
    root.addHandler(handler)
    root.setLevel((level or os.environ.get("LOG_LEVEL") or "INFO").upper())
    # Kafka and HTTP libraries are chatty at INFO.
    for noisy in ("urllib3", "kafka", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
