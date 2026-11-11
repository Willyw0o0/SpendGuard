"""HTTP API for the assistant. The web portal's chat panel calls it (Phase 8).

  GET  /health      liveness, and which mode is on
  GET  /questions   questions that have recordings (what recorded mode can answer)
  POST /ask         {"question": "..."} with a JWT from the main API (analyst or admin)
  GET  /metrics     Prometheus metrics

It accepts the same JWTs as services/api (same JWT_SECRET), so a user logs in
once. The token only proves who is asking. Data access is still limited by the
assistant_reader database login.
"""

from __future__ import annotations

import os
import time

import jwt
from flask import Flask, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Histogram, generate_latest

from .agent import Assistant
from .config import Settings
from .db import Warehouse
from .jsonlog import setup_logging
from .llm import ReplayModel, make_model

ROLES = ("analyst", "admin")
MAX_QUESTION_CHARS = 500
MAX_ROWS_RETURNED = 50  # the portal shows a preview; the model already saw up to 200

DURATION = Histogram(
    "spendguard_assistant_duration_seconds",
    "Time to answer one question.",
    buckets=(0.05, 0.25, 1, 2.5, 5, 10, 20, 40, 80),
)


def error(status: int, code: str, message: str):
    return jsonify({"error": code, "message": message}), status


def create_app(
    assistant: Assistant | None = None, jwt_secret: str | None = None, mode: str | None = None
) -> Flask:
    setup_logging("assistant")
    settings = Settings()
    if assistant is None:
        warehouse = Warehouse(settings.dsn, settings.max_rows)
        assistant = Assistant(make_model(settings), warehouse, settings.max_turns)
    secret = jwt_secret or os.environ.get("JWT_SECRET", "")
    mode = mode or settings.mode
    app = Flask(__name__)

    def claims_or_error():
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None, error(401, "unauthorized", "Missing Authorization: Bearer <token> header.")
        try:
            claims = jwt.decode(
                header.removeprefix("Bearer ").strip(), secret,
                algorithms=["HS256"], options={"require": ["exp", "sub"]},
            )  # fmt: skip
        except jwt.InvalidTokenError:
            return None, error(401, "invalid_token", "Token is invalid or expired. Log in again.")
        if claims.get("role") not in ROLES:
            return None, error(403, "forbidden", "The assistant needs role analyst or admin.")
        return claims, None

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": mode}

    @app.get("/metrics")
    def metrics():
        return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}

    @app.get("/questions")
    def questions():
        _, err = claims_or_error()
        if err:
            return err
        model = assistant.model
        saved = (
            sorted(r["question"] for r in model.recordings.values())
            if isinstance(model, ReplayModel)
            else []
        )
        return {"mode": mode, "questions": saved}

    @app.post("/ask")
    def ask():
        _, err = claims_or_error()
        if err:
            return err
        body = request.get_json(silent=True) or {}
        question = body.get("question")
        if not isinstance(question, str) or not question.strip():
            return error(400, "invalid_input", "Send JSON with a non empty string field: question.")
        if len(question) > MAX_QUESTION_CHARS:
            return error(
                400, "invalid_input", f"Questions are limited to {MAX_QUESTION_CHARS} characters."
            )
        started = time.perf_counter()
        answer = assistant.ask(question.strip())
        DURATION.observe(time.perf_counter() - started)
        out = answer.as_dict()
        out["rows"] = out["rows"][:MAX_ROWS_RETURNED]
        out["mode"] = mode
        return out

    return app
