"""SKILLS.md must cover every skill from the brief and point only at real files."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = (ROOT / "SKILLS.md").read_text()

REQUIRED = [
    "SQL", "Python", "Snowflake", "Airflow", "dbt", "Terraform", "AWS", "Prometheus",
    "Grafana", "Superset", "React", "TypeScript", "GraphQL", "Go", "ML", "NLP", "LLMs",
    "Testing", "CI/CD", "Git", "Documentation",
]  # fmt: skip


def rows() -> dict[str, str]:
    """{skill: the files cell} for the main table."""
    out = {}
    for line in SKILLS.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0] not in ("Skill", "---"):
            out[cells[0]] = cells[2]
    return out


def test_every_required_skill_has_a_row():
    assert set(REQUIRED) <= set(rows())


def test_every_skill_lists_at_least_two_files():
    for skill in REQUIRED:
        assert len(re.findall(r"`([^`]+)`", rows()[skill])) >= 2, skill


def test_every_listed_path_exists():
    paths = {p for p in re.findall(r"`([^`]+)`", SKILLS) if "/" in p or "." in p}
    missing = sorted(p for p in paths if not (ROOT / p).exists())
    assert not missing, f"SKILLS.md points at missing files: {missing}"
