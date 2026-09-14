"""Settings read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


@dataclass(frozen=True)
class Settings:
    db_user: str = field(default_factory=lambda: _env("POSTGRES_USER", "spendguard"))
    db_password: str = field(default_factory=lambda: _env("POSTGRES_PASSWORD", ""))
    db_host: str = field(default_factory=lambda: _env("POSTGRES_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: int(_env("POSTGRES_PORT", "5432")))
    db_name: str = field(default_factory=lambda: _env("APP_DB", "spendguard_app"))
    brokers: str = field(default_factory=lambda: _env("REDPANDA_BROKERS", "localhost:19092"))
    topic: str = field(default_factory=lambda: _env("TRANSACTIONS_TOPIC", "transactions.raw"))
    dlq_topic: str = field(default_factory=lambda: _env("DEAD_LETTER_TOPIC", "transactions.dlq"))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", ""))
    jwt_expires_minutes: int = field(default_factory=lambda: int(_env("JWT_EXPIRES_MINUTES", "60")))
    consumer_max_retries: int = field(
        default_factory=lambda: int(_env("CONSUMER_MAX_RETRIES", "5"))
    )

    @property
    def dsn(self) -> str:
        return (
            f"host={self.db_host} port={self.db_port} dbname={self.db_name} "
            f"user={self.db_user} password={self.db_password}"
        )

    def validate(self) -> None:
        # A short or empty secret makes tokens easy to forge. Fail fast instead.
        if len(self.jwt_secret) < 16:
            raise RuntimeError("JWT_SECRET must be set and at least 16 characters long")
