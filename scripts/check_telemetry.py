"""Check the telemetry stack end to end: make check-telemetry

1. Prometheus scrapes every target (collector, api, consumer, prometheus).
2. Key SpendGuard metrics have data.
3. Alert and recording rules are loaded.
4. Every query in the Grafana dashboards runs without error in Prometheus.
5. Grafana serves both provisioned dashboards.

Exit code 1 on the first failed check. Uses only the standard library.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROM = f"http://localhost:{os.environ.get('PROMETHEUS_PORT', '9090')}"
GRAFANA = f"http://localhost:{os.environ.get('GRAFANA_PORT', '3000')}"
JOBS = {"collector", "api", "consumer", "scorer", "assistant", "prometheus"}
KEY_METRICS = [
    "spendguard_pipeline_lag_seconds",
    "spendguard_data_freshness_seconds",
    "spendguard_loader_rows_loaded_total",
    "spendguard_review_queue_pending",
    "spendguard_api_request_duration_seconds_count",
    "spendguard_consumer_messages_total",
]
# Histograms only show up in Prometheus after the next scrape, so wait for them.
WAIT_FOR = "spendguard_api_request_duration_seconds_count"


def get(url: str) -> dict:
    # Only fixed localhost URLs built above, never user input.
    with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310
        return json.loads(resp.read())


def send_api_traffic() -> None:
    """A few real API calls, so the latency histogram has data even right after a restart."""
    api = os.environ.get("API_URL", "http://localhost:8000")
    if not api.startswith(("http://", "https://")):
        raise ValueError(f"API_URL must be http(s), got {api!r}")
    body = json.dumps(
        {"username": os.environ["ANALYST_USERNAME"], "password": os.environ["ANALYST_PASSWORD"]}
    ).encode()
    # S310: the scheme is checked above, so file: and other schemes cannot get here.
    login = urllib.request.Request(  # noqa: S310
        f"{api}/auth/login", data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(login, timeout=10) as resp:  # noqa: S310
        token = json.loads(resp.read())["access_token"]
    for path in ("/transactions?limit=5", "/users?limit=5", "/merchants?limit=5"):
        headers = {"Authorization": f"Bearer {token}"}
        req = urllib.request.Request(api + path, headers=headers)  # noqa: S310
        with urllib.request.urlopen(req, timeout=10):  # noqa: S310
            pass


def query(expr: str) -> list:
    data = get(f"{PROM}/api/v1/query?" + urllib.parse.urlencode({"query": expr}))
    if data["status"] != "success":
        raise RuntimeError(f"{expr}: {data}")
    return data["data"]["result"]


def dashboard_queries() -> list[tuple[str, str, str]]:
    """(dashboard, panel title, expr) for every panel query, with Grafana variables filled in."""
    out = []
    for path in sorted((ROOT / "dashboards/grafana/dashboards").glob("*.json")):
        dash = json.loads(path.read_text())
        for panel in dash["panels"]:
            for t in panel.get("targets", []):
                expr = t["expr"].replace("$endpoint", ".*").replace("$__rate_interval", "1m")
                out.append((dash["title"], panel["title"], expr))
    return out


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'OK  ' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}")
    if not ok:
        sys.exit(1)


def main() -> int:
    send_api_traffic()
    # Targets need a scrape or two after startup, so wait up to a minute.
    for _ in range(30):
        targets = get(f"{PROM}/api/v1/targets")["data"]["activeTargets"]
        up = {t["labels"]["job"] for t in targets if t["health"] == "up"}
        if JOBS <= up and query(WAIT_FOR):
            break
        time.sleep(2)
    check("all scrape targets up", JOBS <= up, f"up={sorted(up)}")

    for metric in KEY_METRICS:
        series = query(metric)
        check(f"metric {metric}", bool(series), f"{len(series)} series")

    lag = query("max(spendguard_pipeline_lag_seconds)")
    print(f"     worst pipeline lag: {float(lag[0]['value'][1]):.0f}s")
    rows = query("sum(spendguard_loader_rows_loaded_total)")
    print(f"     rows loaded (all tables): {float(rows[0]['value'][1]):.0f}")

    groups = get(f"{PROM}/api/v1/rules")["data"]["groups"]
    alerts = [r for g in groups for r in g["rules"] if r["type"] == "alerting"]
    records = [r for g in groups for r in g["rules"] if r["type"] == "recording"]
    check(
        "rules loaded",
        len(alerts) >= 10 and len(records) >= 4,
        f"{len(alerts)} alerts, {len(records)} recording rules",
    )
    firing = [a["labels"]["alertname"] for a in query('ALERTS{alertstate="firing"}')]
    print(f"     firing alerts: {', '.join(firing) or 'none'}")

    for dash, panel, expr in dashboard_queries():
        try:
            query(expr)
        except Exception as exc:  # report which panel broke
            check(f"query in {dash} / {panel}", False, str(exc))
    check("every dashboard query runs", True, f"{len(dashboard_queries())} queries")

    found = get(f"{GRAFANA}/api/search?tag=spendguard")
    titles = sorted(d["title"] for d in found)
    check("grafana dashboards provisioned", len(titles) == 2, ", ".join(titles))
    return 0


if __name__ == "__main__":
    sys.exit(main())
