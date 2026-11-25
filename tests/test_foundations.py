"""Repo level checks for Phase 0.

These tests guard the foundations that every later phase depends on:
the Compose file, the env template, the docs, and the no-secrets rule.
They run fast and need no running services.
"""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]

# Matches ${VAR} and ${VAR:-default} in the Compose file.
VAR_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::?-[^}]*)?\}")


def env_example_keys() -> set[str]:
    """Return the variable names defined in .env.example."""
    keys = set()
    for line in (ROOT / ".env.example").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0])
    return keys


# ---------- docker-compose.yml ----------


def test_every_compose_variable_is_documented_in_env_example():
    used = set(VAR_PATTERN.findall((ROOT / "docker-compose.yml").read_text()))
    missing = used - env_example_keys()
    assert not missing, f"Add these to .env.example: {sorted(missing)}"


@pytest.mark.parametrize("name", sorted(SERVICES))
def test_service_image_is_pinned(name):
    image = SERVICES[name].get("image")
    if image is None:  # built from a local Dockerfile
        return
    assert ":" in image and not image.endswith(":latest"), f"{name} must pin a version tag"


@pytest.mark.parametrize("name", sorted(SERVICES))
def test_long_running_service_has_healthcheck(name):
    # `make up` waits on health checks, so a service without one breaks the wait.
    # One-shot jobs (restart: "no") exit when done, so they are exempt.
    if SERVICES[name].get("restart") == "no":
        return
    assert "healthcheck" in SERVICES[name], f"{name} needs a healthcheck"


@pytest.mark.parametrize("name", sorted(SERVICES))
def test_optional_services_are_in_full_profile(name):
    profiles = SERVICES[name].get("profiles")
    if profiles:
        assert "full" in profiles, f"{name} has profiles {profiles} but not 'full'"


def test_no_literal_passwords_in_compose():
    for name, svc in SERVICES.items():
        env = svc.get("environment") or {}
        for key, value in env.items():
            if "PASSWORD" in key or "SECRET" in key:
                assert str(value).startswith("${"), f"{name}.{key} must come from .env"


def test_postgres_init_creates_warehouse_database():
    script = (ROOT / "infra/postgres/init/01-create-databases.sh").read_text()
    assert "CREATE DATABASE ${WAREHOUSE_DB}" in script
    assert SERVICES["postgres"]["environment"]["WAREHOUSE_DB"] == "${WAREHOUSE_DB}"


# ---------- secrets ----------

SECRET_PATTERNS = {
    "Anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    "AWS access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "Private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def tracked_files() -> list[Path]:
    """Files git tracks or would track (respects .gitignore)."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [ROOT / p for p in out.splitlines() if (ROOT / p).is_file()]


def test_no_secrets_in_repo():
    hits = []
    for path in tracked_files():
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue  # binary file
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                hits.append(f"{label} in {path.relative_to(ROOT)}")
    assert not hits, hits


def test_env_files_are_gitignored():
    ignore = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in ignore
    assert "!.env.example" in ignore


def test_anthropic_key_is_blank_in_env_example():
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line.startswith("ANTHROPIC_API_KEY="):
            assert line == "ANTHROPIC_API_KEY="
            return
    pytest.fail("ANTHROPIC_API_KEY missing from .env.example")


# ---------- docs ----------


def test_requirements_doc_has_required_sections():
    text = (ROOT / "docs/requirements.md").read_text()
    for heading in [
        "Users and stakeholders",
        "Goals",
        "Functional requirements",
        "Non-functional requirements",
        "Success metrics",
    ]:
        assert heading in text, f"requirements.md missing section: {heading}"


def parse_tickets() -> list[dict]:
    """Split tickets.md into one dict per '### SG-N: title' block."""
    text = (ROOT / "docs/tickets.md").read_text()
    blocks = re.split(r"^### (SG-\d+): (.+)$", text, flags=re.MULTILINE)
    # re.split gives [preamble, id1, title1, body1, id2, title2, body2, ...]
    tickets = []
    for i in range(1, len(blocks), 3):
        body = blocks[i + 2]
        phase = re.search(r"\*\*Phase:\*\* (\d+)", body)
        estimate = re.search(r"\*\*Estimate:\*\* (\d+)", body)
        tickets.append(
            {
                "id": blocks[i],
                "title": blocks[i + 1].strip(),
                "phase": int(phase.group(1)) if phase else None,
                "estimate": int(estimate.group(1)) if estimate else None,
                "has_description": "**Description:**" in body,
                "criteria": len(re.findall(r"^  - ", body, flags=re.MULTILINE)),
            }
        )
    return tickets


def test_backlog_has_25_complete_tickets():
    tickets = parse_tickets()
    assert len(tickets) == 25
    assert [t["id"] for t in tickets] == [f"SG-{n}" for n in range(1, 26)]
    for t in tickets:
        assert t["title"], t["id"]
        assert t["has_description"], f"{t['id']} has no description"
        assert t["criteria"] >= 2, f"{t['id']} needs at least 2 acceptance criteria"
        assert t["estimate"] in {1, 2, 3, 5, 8, 13}, f"{t['id']} estimate not Fibonacci"


def test_every_phase_has_a_ticket():
    phases = {t["phase"] for t in parse_tickets()}
    assert phases == set(range(0, 11))


def test_backlog_point_total_matches_tickets():
    text = (ROOT / "docs/tickets.md").read_text()
    stated = int(re.search(r"\*\*25 tickets\*\* \| \*\*(\d+)\*\*", text).group(1))
    assert stated == sum(t["estimate"] for t in parse_tickets())


def test_design_docs_follow_template():
    docs = sorted((ROOT / "docs/design").glob("[0-9][0-9][0-9]-*.md"))
    assert docs, "no design docs found"
    index = (ROOT / "docs/design/README.md").read_text()
    for doc in docs:
        text = doc.read_text()
        for section in ["## Problem", "## Options", "## Decision", "## Tradeoffs"]:
            assert section in text, f"{doc.name} missing {section}"
        assert doc.name in index, f"{doc.name} not listed in docs/design/README.md"


def test_no_em_dashes_in_docs():
    # House style: plain punctuation only.
    for path in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")]:
        assert "—" not in path.read_text(), f"em dash in {path.relative_to(ROOT)}"


def test_json_logging_module_copies_are_identical():
    """Each Python image has its own copy of jsonlog.py. They must not drift."""
    found = [*ROOT.glob("*/*/spendguard_*/jsonlog.py"), *ROOT.glob("*/spendguard_*/jsonlog.py")]
    # build/ holds packaged copies (make lambda-zip), not source.
    copies = sorted(p for p in found if p.relative_to(ROOT).parts[0] != "build")
    assert len(copies) == 6, copies
    first = copies[0].read_text()
    for path in copies[1:]:
        assert path.read_text() == first, f"{path} differs from {copies[0]}, copy the change"


def test_services_use_json_logging():
    """No entry point should fall back to plain basicConfig logging."""
    for path in ROOT.glob("*/*/spendguard_*/*.py"):
        assert "logging.basicConfig" not in path.read_text(), path
