"""Assistant settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # the assistant/ folder


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


@dataclass(frozen=True)
class Settings:
    # recorded: replay saved responses, no network. live: call the Anthropic API.
    mode: str = field(default_factory=lambda: _env("ASSISTANT_MODE", "recorded"))
    model: str = field(default_factory=lambda: _env("ASSISTANT_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: _env("ASSISTANT_EFFORT", "medium"))
    max_rows: int = field(default_factory=lambda: int(_env("ASSISTANT_MAX_ROWS", "200")))
    # Model calls per question. Stops a confused model from looping forever.
    max_turns: int = 8
    db_host: str = field(default_factory=lambda: _env("POSTGRES_HOST", "localhost"))
    db_port: str = field(default_factory=lambda: _env("POSTGRES_PORT", "5432"))
    db_name: str = field(default_factory=lambda: _env("WAREHOUSE_DB", "spendguard_wh"))
    db_password: str = field(default_factory=lambda: os.environ.get("ASSISTANT_DB_PASSWORD", ""))
    recordings_dir: Path = ROOT / "recordings"

    @property
    def dsn(self) -> str:
        # Always the restricted login. The assistant never gets the pipeline user.
        return (
            f"host={self.db_host} port={self.db_port} dbname={self.db_name} "
            f"user=assistant_reader password={self.db_password} connect_timeout=5 "
            "application_name=spendguard-assistant"
        )
