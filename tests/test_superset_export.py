"""Checks on the Superset dashboard export in dashboards/superset/export.

The export is what superset-init imports on a fresh install, so it must be
complete, point every chart at a marts dataset, and never hold a password.
"""

from pathlib import Path

import pytest
import yaml

EXPORT = Path(__file__).resolve().parents[1] / "dashboards" / "superset" / "export"


def load(folder: str) -> list[dict]:
    return [yaml.safe_load(p.read_text()) for p in sorted((EXPORT / folder).rglob("*.yaml"))]


@pytest.fixture(scope="module")
def export() -> dict:
    return {
        "databases": load("databases"),
        "datasets": load("datasets"),
        "charts": load("charts"),
        "dashboards": load("dashboards"),
    }


def test_metadata_says_dashboard_export():
    meta = yaml.safe_load((EXPORT / "metadata.yaml").read_text())
    assert meta["type"] == "Dashboard"


def test_one_database_using_the_read_only_login_without_a_password(export):
    (db,) = export["databases"]
    uri = db["sqlalchemy_uri"]
    assert uri.startswith("postgresql+psycopg2://bi_reader:XXXXXXXXXX@")
    assert db["allow_dml"] is False
    for path in EXPORT.rglob("*.yaml"):
        assert "change-me" not in path.read_text(), path


def test_datasets_read_marts_only(export):
    db_uuid = export["databases"][0]["uuid"]
    names = set()
    for ds in export["datasets"]:
        assert ds["schema"] == "marts", ds["table_name"]
        assert ds["sql"] is None, "virtual datasets hide SQL from the dbt docs"
        assert ds["database_uuid"] == db_uuid
        names.add(ds["table_name"])
    assert {"mart_spend_by_category", "ph_review_backlog_daily", "ph_review_queue_age"} <= names


def test_every_chart_uses_an_exported_dataset(export):
    dataset_uuids = {ds["uuid"] for ds in export["datasets"]}
    assert len(export["charts"]) == 11
    for chart in export["charts"]:
        assert chart["dataset_uuid"] in dataset_uuids, chart["slice_name"]


def test_dashboard_places_every_chart(export):
    (dash,) = export["dashboards"]
    assert dash["slug"] == "spendguard-operations"
    placed = {
        node["meta"]["uuid"]
        for node in dash["position"].values()
        if isinstance(node, dict) and node.get("type") == "CHART"
    }
    assert placed == {chart["uuid"] for chart in export["charts"]}
    # A ROW-N-... row means Superset found charts outside the layout (see tidy_export).
    assert not [key for key in dash["position"] if key.startswith("ROW-N-")]


def test_brief_topics_are_covered(export):
    """Volume, fraud rate, review queue, top merchants (the Phase 5 brief)."""
    titles = " ".join(c["slice_name"].lower() for c in export["charts"])
    for topic in ("transactions", "fraud rate", "review", "merchants"):
        assert topic in titles, topic
