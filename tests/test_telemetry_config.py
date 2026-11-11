"""Static checks for Prometheus and Grafana config. No services needed."""

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DASHBOARDS = sorted((ROOT / "dashboards/grafana/dashboards").glob("*.json"))
PROM_DIR = ROOT / "dashboards/prometheus"


def exported_metrics() -> set[str]:
    """Metric names defined in code (Go collector and Python services)."""
    names = set()
    go = (ROOT / "services/collector-go/collector.go").read_text()
    names |= {"spendguard_" + m for m in re.findall(r'namespace\+"_(\w+)"', go)}
    for path in [
        ROOT / "services/api/spendguard_api/observability.py",
        ROOT / "services/api/spendguard_api/consumer.py",
        ROOT / "services/api/spendguard_api/scoring.py",
        ROOT / "services/scorer/spendguard_scorer/__init__.py",
        ROOT / "assistant/spendguard_assistant/agent.py",
        ROOT / "assistant/spendguard_assistant/server.py",
    ]:
        names |= set(re.findall(r'"(spendguard_\w+)"', path.read_text()))
    return names


def referenced_metrics(text: str) -> set[str]:
    """spendguard_* names used in queries, minus histogram suffixes."""
    # Skip recording rule names such as job:spendguard_x:rate5m (they follow a colon).
    found = set(re.findall(r"(?<![:\w])spendguard_\w+\b(?!:)", text))
    return {re.sub(r"_(bucket|count|sum)$", "", m) for m in found}


def test_code_exports_the_expected_metrics():
    names = exported_metrics()
    for required in [
        "spendguard_pipeline_lag_seconds",
        "spendguard_loader_rows_loaded_total",
        "spendguard_pipeline_failures_total",
        "spendguard_data_freshness_seconds",
        "spendguard_api_request_duration_seconds",
        "spendguard_consumer_messages_total",
    ]:
        assert required in names


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda p: p.name)
def test_dashboard_is_valid(path):
    dash = json.loads(path.read_text())
    assert dash["uid"].startswith("spendguard-")
    assert "spendguard" in dash["tags"]
    ids = [p["id"] for p in dash["panels"]]
    assert len(ids) == len(set(ids)), "panel ids must be unique"
    for panel in dash["panels"]:
        if panel["type"] == "row":
            continue
        assert panel["datasource"]["uid"] == "prometheus", panel["title"]
        assert panel["targets"], panel["title"]


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda p: p.name)
def test_dashboards_only_use_metrics_the_code_exports(path):
    unknown = referenced_metrics(path.read_text()) - exported_metrics()
    assert not unknown, f"{path.name} uses metrics nobody exports: {unknown}"


def test_alerts_only_use_metrics_the_code_exports():
    exprs = []
    for name in ("alerts.yml", "recording.yml"):
        rules = yaml.safe_load((PROM_DIR / name).read_text())
        exprs += [r["expr"] for g in rules["groups"] for r in g["rules"]]
    assert not referenced_metrics("\n".join(exprs)) - exported_metrics()


def test_every_alert_has_severity_summary_and_a_test():
    rules = yaml.safe_load((PROM_DIR / "alerts.yml").read_text())
    tests = (PROM_DIR / "alerts_test.yml").read_text()
    alerts = [r for g in rules["groups"] for r in g["rules"]]
    assert len(alerts) >= 10
    for rule in alerts:
        assert rule["labels"]["severity"] in {"critical", "warning"}, rule["alert"]
        assert rule["annotations"]["summary"], rule["alert"]
    # TargetDown, PipelineFailed, and LoaderNotRunning are simple thresholds; the
    # rest have promtool unit tests.
    tested = set(re.findall(r"alertname: (\w+)", tests))
    for name in [
        "FreshnessSLABreach",
        "PipelineFailureSpike",
        "APIErrorRate",
        "APIHighLatency",
        "DeadLetterSpike",
        "ConsumerStalled",
        "CollectorCannotReadDatabase",
    ]:
        assert name in tested


def test_freshness_alert_matches_the_requirement():
    """NFR-1 says 15 minutes. Keep the alert threshold in sync."""
    assert "15 minutes" in (ROOT / "docs/requirements.md").read_text()
    rules = yaml.safe_load((PROM_DIR / "alerts.yml").read_text())
    rule = next(
        r for g in rules["groups"] for r in g["rules"] if r["alert"] == "FreshnessSLABreach"
    )
    assert rule["expr"].strip().endswith("> 900")


def test_prometheus_scrapes_every_metrics_service():
    config = yaml.safe_load((PROM_DIR / "prometheus.yml").read_text())
    jobs = {s["job_name"]: s["static_configs"][0]["targets"][0] for s in config["scrape_configs"]}
    assert jobs["collector"] == "collector:9105"
    assert jobs["api"] == "api:8000"
    assert jobs["consumer"] == "consumer:9101"
    assert set(config["rule_files"]) == {"alerts.yml", "recording.yml"}
