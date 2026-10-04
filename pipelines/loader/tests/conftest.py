"""Fixtures: a throwaway app database (source) and warehouse database per test."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[3]


def env_defaults() -> dict[str, str]:
    values = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k] = v
    values.update(os.environ)
    return values


ENV = env_defaults()


def dsn(dbname: str) -> str:
    return (
        f"host={ENV.get('POSTGRES_HOST', 'localhost')} port={ENV.get('POSTGRES_PORT', '5432')} "
        f"user={ENV['POSTGRES_USER']} password={ENV['POSTGRES_PASSWORD']} dbname={dbname} connect_timeout=3"
    )


@pytest.fixture
def databases():
    """Yield (source_dsn, warehouse_dsn) for two fresh databases. Dropped afterwards."""
    from spendguard_api.migrate import apply_migrations

    try:
        admin = psycopg.connect(dsn(ENV["APP_DB"]), autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable. Run `make up` first.")
    suffix = uuid.uuid4().hex[:8]
    src, wh = f"loader_src_{suffix}", f"loader_wh_{suffix}"
    admin.execute(f'CREATE DATABASE "{src}"')
    admin.execute(f'CREATE DATABASE "{wh}"')
    try:
        apply_migrations(dsn(src))
        yield dsn(src), dsn(wh)
    finally:
        admin.execute(f'DROP DATABASE "{src}" WITH (FORCE)')
        admin.execute(f'DROP DATABASE "{wh}" WITH (FORCE)')
        admin.close()


@pytest.fixture(autouse=True)
def pii_salt(monkeypatch):
    monkeypatch.setenv("PII_HASH_SALT", "test-salt-value")
    return "test-salt-value"
