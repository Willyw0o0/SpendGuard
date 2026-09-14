"""Apply SQL migrations, create Kafka topics, and create the login accounts.

Runs once at startup (the `migrate` service in docker-compose.yml) before the
API and consumer start. Every step is safe to run again.

Run: python -m spendguard_api.migrate
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import psycopg

from . import repository as repo
from .auth import hash_password
from .config import Settings

log = logging.getLogger("migrate")
MIGRATIONS = Path(__file__).parent / "migrations"


def apply_migrations(dsn: str) -> list[str]:
    """Run each migrations/NNN_name.sql file once, in order. Return new versions applied."""
    applied = []
    with psycopg.connect(dsn) as conn:
        # A lock stops two migrators (for example two containers) racing.
        # It is held until this transaction commits.
        conn.execute("SELECT pg_advisory_xact_lock(42)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.stem in done:
                continue
            log.info("applying %s", path.name)
            conn.execute(path.read_text())
            conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
            applied.append(path.stem)
    return applied


def ensure_topics(brokers: str, topics: list[str], partitions: int = 3) -> None:
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": brokers})
    existing = set(admin.list_topics(timeout=10).topics)
    new = [
        NewTopic(t, num_partitions=partitions, replication_factor=1)
        for t in topics
        if t not in existing
    ]
    for topic, future in admin.create_topics(new).items() if new else []:
        future.result()
        log.info("created topic %s", topic)


def ensure_accounts(dsn: str) -> None:
    """Create or update the admin and analyst logins from environment variables."""
    with psycopg.connect(dsn) as conn:
        for role in ("admin", "analyst"):
            username = os.environ.get(f"{role.upper()}_USERNAME", role)
            password = os.environ.get(f"{role.upper()}_PASSWORD", "")
            if not password:
                log.warning("%s_PASSWORD is empty, skipping account %s", role.upper(), username)
                continue
            repo.upsert_account(conn, username, hash_password(password), role)
            log.info("account ready: %s (%s)", username, role)


def wait_for_db(dsn: str, attempts: int = 30) -> None:
    for i in range(attempts):
        try:
            psycopg.connect(dsn).close()
            return
        except psycopg.OperationalError:
            log.info("waiting for database (%s/%s)", i + 1, attempts)
            time.sleep(1)
    raise RuntimeError("database not reachable")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    wait_for_db(settings.dsn)
    applied = apply_migrations(settings.dsn)
    log.info("migrations applied: %s", applied or "none (up to date)")
    ensure_topics(settings.brokers, [settings.topic, settings.dlq_topic])
    ensure_accounts(settings.dsn)


if __name__ == "__main__":
    main()
