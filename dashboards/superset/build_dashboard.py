"""Build the SpendGuard operations dashboard in Superset through its REST API,
then export it to dashboards/superset/export.

This is the source of the dashboard. The exported YAML in export/ is what
superset-init imports on a fresh stack, so nobody has to click it together.

Run (Superset up with `make up-bi`, warehouse built with `make demo`):
    make superset-build

It replaces any existing objects with the same names, so it is safe to rerun.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

import requests
import yaml

HERE = Path(__file__).resolve().parent
EXPORT_DIR = HERE / "export"
BASE = f"http://localhost:{os.environ.get('SUPERSET_PORT', '8088')}"
DB_NAME = "SpendGuard warehouse"
TITLE = "SpendGuard operations"
SLUG = "spendguard-operations"

# ---------- what the dashboard shows ----------


def sql_metric(expr: str, label: str) -> dict:
    return {"expressionType": "SQL", "sqlExpression": expr, "label": label}


TXNS = sql_metric("SUM(txn_count)", "Transactions")
NET = sql_metric("SUM(net_spend)", "Net spend")
FRAUD = sql_metric("SUM(fraud_count)", "Fraud transactions")
# Rate of sums, not an average of daily rates: small days must not count as much as big ones.
FRAUD_RATE = sql_metric("SUM(fraud_count) * 1.0 / NULLIF(SUM(txn_count), 0)", "Fraud rate")

DATASETS = [
    "mart_spend_by_category",
    "mart_merchant_risk",
    "mart_fraud_review",
    "ph_review_queue_age",
    "ph_review_backlog_daily",
    "ph_review_resolution_daily",
]


def big_number(name, dataset, metric, fmt="SMART_NUMBER"):
    return (
        name,
        dataset,
        {
            "viz_type": "big_number_total",
            "metric": metric,
            "adhoc_filters": [],
            "header_font_size": 0.4,
            "subheader_font_size": 0.15,
            "y_axis_format": fmt,
        },
    )


def line(name, dataset, x, metrics, fmt="SMART_NUMBER"):
    return (
        name,
        dataset,
        {
            "viz_type": "echarts_timeseries_line",
            "x_axis": x,
            "time_grain_sqla": "P1D",
            "metrics": metrics,
            "groupby": [],
            "adhoc_filters": [],
            "row_limit": 10000,
            "x_axis_time_format": "%b %d",
            "y_axis_format": fmt,
            "show_legend": True,
            "rich_tooltip": True,
            "markerEnabled": True,
        },
    )


def day_label(column: str) -> dict:
    """A date as YYYY-MM-DD text, so a bar chart shows one labeled bar per day."""
    return {
        "expressionType": "SQL",
        "sqlExpression": f"CAST({column} AS VARCHAR(10))",
        "label": "Day",
    }


def bar(name, dataset, x, metrics, fmt="SMART_NUMBER", sort_by=None, horizontal=False):
    params = {
        "viz_type": "echarts_timeseries_bar",
        "x_axis": x,
        "metrics": metrics,
        "groupby": [],
        "adhoc_filters": [],
        "row_limit": 100,
        "y_axis_format": fmt,
        "show_legend": len(metrics) > 1,
        "rich_tooltip": True,
        "orientation": "horizontal" if horizontal else "vertical",
        "show_value": True,
        "xAxisForceCategorical": True,  # one bar per value, not a continuous axis
    }
    if sort_by:
        params.update({"x_axis_sort": sort_by, "x_axis_sort_asc": False})
    else:
        label = x["label"] if isinstance(x, dict) else x
        params.update({"x_axis_sort": label, "x_axis_sort_asc": True})
    return name, dataset, params


def table(name, dataset, groupby, metrics, limit=15):
    """Aggregated table: one row per groupby value, sorted by the first metric."""
    return (
        name,
        dataset,
        {
            "viz_type": "table",
            "query_mode": "aggregate",
            "groupby": groupby,
            "metrics": metrics,
            "timeseries_limit_metric": metrics[0],
            "order_desc": True,
            "row_limit": limit,
            "adhoc_filters": [],
            "include_search": False,
            "show_cell_bars": True,
            "column_config": {
                "Fraud rate": {"d3NumberFormat": ".1%"},
                "Spend": {"d3NumberFormat": "$,.0f"},
            },
        },
    )


CHARTS = [
    # Row 1: headline numbers
    big_number("Transactions", "mart_spend_by_category", TXNS),
    big_number("Net spend", "mart_spend_by_category", NET, "$,.0f"),
    big_number("Fraud rate", "mart_spend_by_category", FRAUD_RATE, ".2%"),
    big_number(
        "Open reviews", "ph_review_queue_age", sql_metric("SUM(open_items)", "Open reviews")
    ),
    # Row 2: volume and fraud over time
    line("Daily transactions", "mart_spend_by_category", "date_day", [TXNS, FRAUD]),
    bar(
        "Fraud rate by category",
        "mart_spend_by_category",
        "category",
        [FRAUD_RATE],
        ".1%",
        sort_by="Fraud rate",
        horizontal=True,
    ),
    # Row 3: review queue (program health)
    bar(
        "Review queue: added, resolved, backlog",
        "ph_review_backlog_daily",
        day_label("date_day"),
        [
            sql_metric("SUM(added)", "Added"),
            sql_metric("SUM(resolved)", "Resolved"),
            sql_metric("SUM(backlog_end_of_day)", "Backlog"),
        ],
    ),
    bar(
        "Open reviews by age",
        "ph_review_queue_age",
        "age_bucket",
        [sql_metric("SUM(open_items)", "Open items")],
    ),
    bar(
        "Hours to decision by queue day",
        "ph_review_resolution_daily",
        day_label("queued_date"),
        [
            sql_metric("AVG(median_hours)", "Median hours"),
            sql_metric("AVG(p90_hours)", "P90 hours"),
        ],
    ),
    # Row 4: rules and merchants
    line(
        "Review rule precision and recall",
        "mart_fraud_review",
        "date_day",
        [
            sql_metric("SUM(true_positives) * 1.0 / NULLIF(SUM(queued_count), 0)", "Precision"),
            sql_metric("SUM(true_positives) * 1.0 / NULLIF(SUM(fraud_count), 0)", "Recall"),
        ],
        ".0%",
    ),
    # Merchant names repeat across locations (one merchant_id per store), so group by name.
    table(
        "Top merchants by volume",
        "mart_merchant_risk",
        ["merchant_name", "merchant_category"],
        [
            sql_metric("SUM(total_amount)", "Spend"),
            sql_metric("SUM(txn_count)", "Transactions"),
            sql_metric("COUNT(*)", "Locations"),
            FRAUD_RATE,
        ],
    ),
]

# Rows of (chart name, width). The grid is 12 columns wide.
LAYOUT = [
    [("Transactions", 3), ("Net spend", 3), ("Fraud rate", 3), ("Open reviews", 3)],
    [("Daily transactions", 7), ("Fraud rate by category", 5)],
    [
        ("Review queue: added, resolved, backlog", 4),
        ("Open reviews by age", 4),
        ("Hours to decision by queue day", 4),
    ],
    [("Review rule precision and recall", 5), ("Top merchants by volume", 7)],
]
HEIGHTS = [30, 60, 60, 70]


# ---------- Superset API client ----------


class Superset:
    def __init__(self, base: str, username: str, password: str) -> None:
        self.base = base
        self.s = requests.Session()
        token = self.s.post(
            f"{base}/api/v1/security/login",
            json={"username": username, "password": password, "provider": "db", "refresh": True},
            timeout=30,
        ).json()["access_token"]
        self.s.headers.update({"Authorization": f"Bearer {token}", "Referer": base})
        csrf = self.s.get(f"{base}/api/v1/security/csrf_token/", timeout=30).json()["result"]
        self.s.headers["X-CSRFToken"] = csrf

    def call(self, method: str, path: str, **kw):
        resp = self.s.request(method, f"{self.base}/api/v1/{path}", timeout=60, **kw)
        if resp.status_code >= 400:
            raise RuntimeError(f"{method} {path}: {resp.status_code} {resp.text[:500]}")
        return resp

    def find(self, kind: str, column: str, value: str) -> list[int]:
        q = json.dumps(
            {"filters": [{"col": column, "opr": "eq", "value": value}], "page_size": 100}
        )
        return [r["id"] for r in self.call("GET", f"{kind}/", params={"q": q}).json()["result"]]

    def delete_all(self, kind: str, column: str, value: str) -> None:
        for obj_id in self.find(kind, column, value):
            self.call("DELETE", f"{kind}/{obj_id}")


def position_json(chart_ids: dict[str, int]) -> dict:
    pos = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": TITLE}},
    }
    for r, (row, height) in enumerate(zip(LAYOUT, HEIGHTS, strict=True)):
        row_id = f"ROW-{r}"
        pos["GRID_ID"]["children"].append(row_id)
        pos[row_id] = {
            "type": "ROW",
            "id": row_id,
            "children": [],
            "parents": ["ROOT_ID", "GRID_ID"],
            "meta": {"background": "BACKGROUND_TRANSPARENT"},
        }
        for c, (name, width) in enumerate(row):
            chart_key = f"CHART-{r}-{c}"
            pos[row_id]["children"].append(chart_key)
            pos[chart_key] = {
                "type": "CHART",
                "id": chart_key,
                "children": [],
                "parents": ["ROOT_ID", "GRID_ID", row_id],
                "meta": {
                    "width": width,
                    "height": height,
                    "chartId": chart_ids[name],
                    "sliceName": name,
                },
            }
    return pos


def build(api: Superset, bi_password: str, warehouse_db: str) -> int:
    # Start clean: dashboard, then charts, then datasets, then the database.
    api.delete_all("dashboard", "dashboard_title", TITLE)
    for name, _, _ in CHARTS:
        api.delete_all("chart", "slice_name", name)
    for ds in DATASETS:
        api.delete_all("dataset", "table_name", ds)
    api.delete_all("database", "database_name", DB_NAME)

    db_id = api.call(
        "POST",
        "database/",
        json={
            "database_name": DB_NAME,
            "sqlalchemy_uri": f"postgresql+psycopg2://bi_reader:{bi_password}@postgres:5432/{warehouse_db}",
            "expose_in_sqllab": True,
            "allow_dml": False,
        },
    ).json()["id"]

    ds_ids = {
        ds: api.call(
            "POST", "dataset/", json={"database": db_id, "schema": "marts", "table_name": ds}
        ).json()["id"]
        for ds in DATASETS
    }

    dash_id = api.call(
        "POST", "dashboard/", json={"dashboard_title": TITLE, "slug": SLUG, "published": True}
    ).json()["id"]

    chart_ids = {}
    for name, ds, params in CHARTS:
        params = {**params, "datasource": f"{ds_ids[ds]}__table"}
        chart_ids[name] = api.call(
            "POST",
            "chart/",
            json={
                "slice_name": name,
                "viz_type": params["viz_type"],
                "datasource_id": ds_ids[ds],
                "datasource_type": "table",
                "params": json.dumps(params),
                "dashboards": [dash_id],
            },
        ).json()["id"]

    api.call(
        "PUT",
        f"dashboard/{dash_id}",
        json={
            "position_json": json.dumps(position_json(chart_ids)),
            "json_metadata": json.dumps(
                {"color_scheme": "supersetColors", "refresh_frequency": 300}
            ),
        },
    )
    return dash_id


def export(api: Superset, dash_id: int) -> None:
    """Save the dashboard as YAML files, the format `superset import-dashboards` reads."""
    data = api.call("GET", "dashboard/export/", params={"q": f"!({dash_id})"}).content
    shutil.rmtree(EXPORT_DIR, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for member in zf.namelist():
            # Drop the dated top folder: dashboard_export_20261201T.../charts/x.yaml -> charts/x.yaml
            rel = Path(*Path(member).parts[1:])
            target = EXPORT_DIR / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(member))
    tidy_export()
    print(f"exported to {EXPORT_DIR.relative_to(HERE.parent.parent)}")


def tidy_export() -> None:
    """Fix two quirks of the exported files so imports and diffs stay clean.

    1. The layout made through the REST API names charts by chartId only.
       Superset's export matches charts by uuid, decides none of them are
       placed, and appends a ROW-N-... row with every chart again. Here we add
       each chart's uuid to our layout and drop that extra row.
    2. File names end in the database id (Net_spend_24.yaml), which changes on
       every rebuild. Drop the suffix so a rebuild rewrites the same files.
    """
    uuids = {}
    for path in sorted((EXPORT_DIR / "charts").glob("*.yaml")):
        chart = yaml.safe_load(path.read_text())
        uuids[chart["slice_name"]] = chart["uuid"]
        path.rename(path.with_name(re.sub(r"_\d+\.yaml$", ".yaml", path.name)))

    (dash_path,) = (EXPORT_DIR / "dashboards").glob("*.yaml")
    dash = yaml.safe_load(dash_path.read_text())
    pos = dash["position"]
    for row_id in [k for k in pos if k.startswith("ROW-N-")]:
        for child in pos.pop(row_id)["children"]:
            pos.pop(child)
        pos["GRID_ID"]["children"].remove(row_id)
    for node in pos.values():
        if isinstance(node, dict) and node.get("type") == "CHART":
            node["meta"]["uuid"] = uuids[node["meta"]["sliceName"]]
    dash_path.unlink()
    (EXPORT_DIR / "dashboards" / "SpendGuard_operations.yaml").write_text(
        yaml.safe_dump(dash, sort_keys=False, allow_unicode=True)
    )


def main() -> int:
    api = Superset(
        BASE, os.environ["SUPERSET_ADMIN_USERNAME"], os.environ["SUPERSET_ADMIN_PASSWORD"]
    )
    dash_id = build(
        api, os.environ["BI_READER_PASSWORD"], os.environ.get("WAREHOUSE_DB", "spendguard_wh")
    )
    print(f"dashboard {dash_id}: {BASE}/superset/dashboard/{SLUG}/")
    export(api, dash_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
