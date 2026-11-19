"""Shared fixtures for API tests.

Three levels of tests:
- unit (no marker): no database or broker needed.
- db: needs Postgres from `make up`. Uses a throwaway database per test run.
- integration: needs the whole core stack from `make up`.
Tests that need a service skip with a clear reason when it is not reachable.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import psycopg
import pytest
from spendguard_api import create_app
from spendguard_api.auth import create_token
from spendguard_api.config import Settings

ROOT = Path(__file__).resolve().parents[3]
SECRET = "test-secret-that-is-long-enough"


def env_defaults() -> dict[str, str]:
    """Values from .env.example, overridden by real environment variables."""
    values = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    values.update(os.environ)
    return values


ENV = env_defaults()


class FakePublisher:
    """Stands in for Redpanda. Records what would have been published."""

    def __init__(self):
        self.events: list[tuple[str, str, dict]] = []

    def publish(self, topic, key, value, headers=None, timeout=10):
        self.events.append((topic, key, value))


def make_token(role: str, username: str | None = None, secret: str = SECRET) -> str:
    return create_token(username or role, role, secret, expires_minutes=5)


def auth(role: str) -> dict:
    return {"Authorization": f"Bearer {make_token(role)}"}


@pytest.fixture
def publisher():
    return FakePublisher()


@pytest.fixture
def unit_app(publisher):
    """App whose database points nowhere. Fine for tests that fail before any query."""
    settings = Settings(jwt_secret=SECRET, db_host="127.0.0.1", db_port=1)
    return create_app(settings, publisher=publisher)


@pytest.fixture
def unit_client(unit_app):
    return unit_app.test_client()


# ---------- database fixtures ----------


def admin_dsn(dbname: str) -> str:
    return (
        f"host={ENV.get('POSTGRES_HOST', 'localhost')} port={ENV.get('POSTGRES_PORT', '5432')} "
        f"user={ENV['POSTGRES_USER']} password={ENV['POSTGRES_PASSWORD']} dbname={dbname} connect_timeout=3"
    )


@pytest.fixture(scope="session")
def test_db():
    """Create a fresh database with the schema applied, drop it after the run."""
    from spendguard_api.migrate import apply_migrations

    try:
        maintenance = psycopg.connect(admin_dsn(ENV["APP_DB"]), autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable. Run `make up` first.")
    name = f"spendguard_test_{uuid.uuid4().hex[:8]}"
    maintenance.execute(f'CREATE DATABASE "{name}"')
    try:
        apply_migrations(admin_dsn(name))
        yield name
    finally:
        maintenance.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        maintenance.close()


@pytest.fixture(scope="session")
def db_settings(test_db):
    return Settings(
        jwt_secret=SECRET,
        db_host=ENV.get("POSTGRES_HOST", "localhost"),
        db_port=int(ENV.get("POSTGRES_PORT", "5432")),
        db_user=ENV["POSTGRES_USER"],
        db_password=ENV["POSTGRES_PASSWORD"],
        db_name=test_db,
    )


@pytest.fixture
def db_app(db_settings, publisher):
    app = create_app(db_settings, publisher=publisher)
    yield app
    app.config["DB"].close()


@pytest.fixture
def client(db_app):
    return db_app.test_client()


@pytest.fixture
def conn(db_settings):
    with psycopg.connect(db_settings.dsn, row_factory=psycopg.rows.dict_row) as c:
        yield c


@pytest.fixture
def scorer_server():
    """A tiny local HTTP server that answers like the scorer and records requests."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 (http.server naming)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body, self.headers.get("X-Request-ID")))
            answer = {"transaction_id": body["transaction_id"], "score": 0.8123, "is_alert": True,
                      "threshold": 0.43, "model_version": "test-v1",
                      "reasons": [{"feature": "card_txns_10m"}, {"feature": "is_foreign"}]}  # fmt: skip
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()
