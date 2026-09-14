"""One error format for every endpoint.

Every error response looks like:
  {"error": "validation_error", "message": "...", "details": [{"field": "amount", "message": "..."}]}
Clients can switch on "error" and show "details" next to form fields.
"""

from __future__ import annotations

import logging

import psycopg.errors
from flask import Flask, jsonify
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: list | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []


def validation_details(exc: ValidationError) -> list[dict]:
    """Turn pydantic errors into [{field, message}] using dotted field paths."""
    details = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err["loc"]) or "body"
        details.append({"field": field, "message": err["msg"]})
    return details


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def handle_api_error(exc: ApiError):
        body = {"error": exc.code, "message": exc.message}
        if exc.details:
            body["details"] = exc.details
        return jsonify(body), exc.status

    @app.errorhandler(ValidationError)
    def handle_validation(exc: ValidationError):
        return (
            jsonify(
                {
                    "error": "validation_error",
                    "message": "Request is invalid.",
                    "details": validation_details(exc),
                }
            ),
            400,
        )

    @app.errorhandler(psycopg.errors.UniqueViolation)
    def handle_unique(exc):
        return jsonify({"error": "conflict", "message": "Record already exists."}), 409

    @app.errorhandler(psycopg.errors.ForeignKeyViolation)
    def handle_fk(exc):
        detail = exc.diag.message_detail or "A referenced record does not exist."
        return jsonify({"error": "invalid_reference", "message": detail}), 422

    @app.errorhandler(HTTPException)
    def handle_http(exc: HTTPException):
        code = (exc.name or "error").lower().replace(" ", "_")
        return jsonify({"error": code, "message": exc.description}), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        # Log the full stack trace, but never leak internals to the client.
        log.exception("unhandled error")
        return jsonify({"error": "internal_error", "message": "Something went wrong."}), 500
