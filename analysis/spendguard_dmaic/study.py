"""DMAIC study of fraud review queue time. Run with `make dmaic`.

Steps:
1. Measure and Analyze: run every query in analysis/sql on the warehouse
   (as the read only bi_reader login) and keep the rows.
2. Score every purchase with the saved fraud model, so the study can route by
   score. Only live purchases have a stored score. The history was loaded by
   backfill, which skips the scorer.
3. Pick the auto approve line on the validation days, never on the days we
   report, so the result is out of sample.
4. Improve: replay the same queue under five process designs with
   queue_sim.simulate and compare them on the out of sample days.
5. Write docs/reports/dmaic_results.json and fill the generated tables in
   docs/dmaic.md (between the dmaic markers). A test checks they agree.
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import joblib
import pandas as pd
from spendguard_generator.review_sim import Process
from spendguard_ml import data as ml_data
from spendguard_ml.evaluate import round_score
from spendguard_ml.features import compute_features
from spendguard_ml.train import LIVE_START, MODEL_PATH, TEST_DAYS, VALID_DAYS

from .queue_sim import Item, Outcome, Policy, draws, simulate

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "analysis" / "sql"
RESULTS_PATH = ROOT / "docs" / "reports" / "dmaic_results.json"
DOC_PATH = ROOT / "docs" / "dmaic.md"

SEED = 7
TEST_START = LIVE_START - pd.Timedelta(days=TEST_DAYS)  # Oct 23: model never trained on it
VALID_START = TEST_START - pd.Timedelta(days=VALID_DAYS)  # Oct 15
# Auto approve may skip at most this share of the fraud the rules queue.
# Analysts already miss 10% of the fraud they see (Process.catch_rate).
MAX_AUTO_MISSED_FRAUD_SHARE = 0.02
AUTO_LINES = [0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.2]

QUEUE_SQL = """
SELECT transaction_id::text AS transaction_id, queued_at, reviewed_at, amount AS amount_exact
FROM marts.fct_transactions
WHERE txn_type = 'purchase'
"""


# ---------- 1. warehouse SQL ----------


def run_sql_files(conninfo: str) -> dict[str, list[dict]]:
    """Run each analysis/sql file, return {file stem: rows as dicts}."""
    import psycopg

    out = {}
    with psycopg.connect(conninfo) as conn:
        for path in sorted(SQL_DIR.glob("*.sql")):
            cur = conn.execute(path.read_text())
            cols = [c.name for c in cur.description]
            out[path.stem] = [_jsonable(dict(zip(cols, r, strict=True))) for r in cur.fetchall()]
    return out


def _jsonable(row: dict) -> dict:
    def conv(v):
        if isinstance(v, Decimal):
            return float(v)
        if isinstance(v, datetime):
            return v.isoformat()
        return v

    return {k: conv(v) for k, v in row.items()}


# ---------- 2. scores ----------


def load_purchases(conninfo: str) -> pd.DataFrame:
    """Purchases with labels, rule flags, queue time, and a model score."""
    txns = ml_data.load_transactions(conninfo)
    purchases = txns[txns["txn_type"] == "purchase"].copy()
    queue = ml_data.read_sql(QUEUE_SQL, conninfo)
    purchases = purchases.merge(queue, on="transaction_id", how="left")
    for col in ("queued_at", "reviewed_at"):
        purchases[col] = pd.to_datetime(purchases[col], utc=True)

    artifact = joblib.load(MODEL_PATH)
    feats = compute_features(purchases)
    scores = round_score(artifact["model"].predict_proba(feats[artifact["features"]])[:, 1])
    purchases["model_score"] = purchases["transaction_id"].map(pd.Series(scores, index=feats.index))
    purchases.attrs["threshold"] = artifact["threshold"]
    purchases.attrs["model_version"] = artifact["version"]
    return purchases


def score_check(purchases: pd.DataFrame) -> dict:
    """Live purchases were scored by the scorer service. Our batch scores
    should match them, or the study would route on different numbers."""
    live = purchases[purchases["fraud_score"].notna()]
    same = (live["model_score"] - live["fraud_score"]).abs() < 0.00005
    return {"live_scored": int(len(live)), "match_share": round(float(same.mean()), 4)}


# ---------- 3. auto approve line ----------


def choose_auto_line(purchases: pd.DataFrame) -> dict:
    """Highest line that skips no more than MAX_AUTO_MISSED_FRAUD_SHARE of
    queued fraud on the validation days. Returns the line and its effect."""
    days = purchases[
        (purchases["occurred_at"] >= VALID_START) & (purchases["occurred_at"] < TEST_START)
    ]
    queued = days[days["is_rule_flagged"]]
    fraud = queued[queued["is_fraud"]]
    table = []
    for line in AUTO_LINES:
        below = queued["model_score"] < line
        table.append(
            {
                "line": line,
                "auto_approved_share": round(float(below.mean()), 4),
                "fraud_skipped": int((fraud["model_score"] < line).sum()),
                "fraud_skipped_share": round(float((fraud["model_score"] < line).mean()), 4),
            }
        )
    ok = [r for r in table if r["fraud_skipped_share"] <= MAX_AUTO_MISSED_FRAUD_SHARE]
    chosen = max(ok, key=lambda r: r["line"]) if ok else None
    return {
        "window": f"{VALID_START:%Y-%m-%d} to {TEST_START - pd.Timedelta(days=1):%Y-%m-%d}",
        "queued": int(len(queued)),
        "queued_fraud": int(len(fraud)),
        "max_fraud_skipped_share": MAX_AUTO_MISSED_FRAUD_SHARE,
        "line": chosen["line"] if chosen else None,
        "table": table,
    }


# ---------- 4. simulate ----------


def policies(auto_line: float | None, alert_line: float) -> list[Policy]:
    """A is today. Each later design adds one change, so the table shows
    what each change buys."""
    return [
        Policy("A. Today: 06:00 export, oldest first"),
        Policy("B. Live queue, oldest first", live_queue=True),
        Policy("C. Live queue, highest score first", live_queue=True, order="score"),
        Policy(
            "D. C plus auto approve low scores",
            live_queue=True,
            order="score",
            auto_approve_below=auto_line,
        ),
        Policy(
            "E. D plus model alerts (score based routing)",
            live_queue=True,
            order="score",
            auto_approve_below=auto_line,
            add_model_alerts_at=alert_line,
        ),
        Policy(
            "F. E with one weekday and one weekend analyst",
            live_queue=True,
            order="score",
            auto_approve_below=auto_line,
            add_model_alerts_at=alert_line,
            analysts=1,
            weekend_analysts=1,
        ),
    ]


def build_items(purchases: pd.DataFrame) -> list[Item]:
    """Every purchase is a candidate. Rule flagged ones have a queued_at.
    Unflagged ones would enter at occurred_at if the model alerted on them."""
    items = []
    for r in purchases.itertuples(index=False):
        flagged = bool(r.is_rule_flagged)
        at = r.queued_at if flagged else r.occurred_at
        items.append(
            Item(
                transaction_id=r.transaction_id,
                queued_at=at.to_pydatetime(),
                amount=Decimal(str(r.amount_exact)),
                is_fraud=bool(r.is_fraud),
                score=float(r.model_score),
                by_rule=flagged,
            )
        )
    return items


def summarize(
    outcomes: list[Outcome],
    items: dict[str, Item],
    window_start: datetime,
    horizon: datetime,
    unqueued_fraud: list[Item],
    p: Process,
) -> dict:
    """Metrics for items that entered the queue on or after window_start.

    Items still pending at the end count with the hours they waited so far,
    a lower bound, so no design looks better by leaving work undone.
    """
    rows = [o for o in outcomes if o.queued_at >= window_start]

    def hours(o: Outcome) -> float:
        end = o.decided_at or horizon
        return (end - o.queued_at).total_seconds() / 3600

    def pct(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        if len(values) == 1:
            return round(values[0], 1)
        return round(statistics.quantiles(values, n=100, method="inclusive")[q - 1], 1)

    all_h = [hours(o) for o in rows]
    fraud = [o for o in rows if o.is_fraud]
    fraud_h = [hours(o) for o in fraud]
    by_people = [o for o in rows if o.by not in (None, "auto")]
    people_h = [hours(o) for o in rows if o.by != "auto"]
    minutes = sum(
        draws(items[o.transaction_id], p, SEED)[0].total_seconds() / 60 for o in by_people
    )
    caught = [o for o in fraud if o.decision == "flag"]
    missed_in_queue = [o for o in fraud if o.decision == "approve"]
    never_queued = [i for i in unqueued_fraud if i.queued_at >= window_start]
    all_fraud_dollars = sum(float(o.amount) for o in fraud) + sum(
        float(i.amount) for i in never_queued
    )
    return {
        "queued": len(rows),
        "auto_approved": sum(o.by == "auto" for o in rows),
        "reviewed_by_people": len(by_people),
        "still_pending": sum(o.decided_at is None for o in rows),
        "median_hours": pct(all_h, 50),
        "p90_hours": pct(all_h, 90),
        "share_within_4h": round(sum(h <= 4 for h in all_h) / len(all_h), 3) if all_h else 0.0,
        "people_median_hours": pct(people_h, 50),  # items a person had to review
        "fraud_median_hours": pct(fraud_h, 50),
        "fraud_p90_hours": pct(fraud_h, 90),
        "fraud_share_within_24h": (
            round(sum(h <= 24 for h in fraud_h) / len(fraud_h), 3) if fraud_h else 0.0
        ),
        "fraud_caught": len(caught),
        "fraud_missed": len(missed_in_queue) + len(never_queued),
        "fraud_dollars_caught": round(sum(float(o.amount) for o in caught), 2),
        "fraud_dollar_share_caught": (
            round(sum(float(o.amount) for o in caught) / all_fraud_dollars, 3)
            if all_fraud_dollars
            else 0.0
        ),
        "fraud_dollar_hours": round(sum(float(o.amount) * hours(o) for o in fraud)),
        "false_flags": sum(o.decision == "flag" and not o.is_fraud for o in rows),
        "analyst_hours": round(minutes / 60, 1),
    }


def measured_in_window(purchases: pd.DataFrame, window_start: datetime, horizon) -> dict:
    """The real (recorded) history for the same window, to check policy A."""
    q = purchases[purchases["is_rule_flagged"] & (purchases["queued_at"] >= window_start)]
    ends = q["reviewed_at"].fillna(horizon)
    h = ((ends - q["queued_at"]).dt.total_seconds() / 3600).tolist()
    return {
        "queued": len(h),
        "median_hours": round(statistics.median(h), 1),
        "p90_hours": round(statistics.quantiles(h, n=100, method="inclusive")[89], 1),
    }


def run(conninfo: str | None = None, write: bool = True) -> dict:
    conninfo = conninfo or ml_data.dsn()
    sql = run_sql_files(conninfo)
    purchases = load_purchases(conninfo)

    alert_line = float(purchases.attrs["threshold"])
    auto = choose_auto_line(purchases)
    horizon = purchases["occurred_at"].max().to_pydatetime()
    window_start = TEST_START.to_pydatetime()

    items = build_items(purchases)
    by_id = {i.transaction_id: i for i in items}
    p = Process()
    results = []
    weeks = (horizon - window_start).total_seconds() / (7 * 86400)
    for policy in policies(auto["line"], alert_line):
        outcomes = simulate(items, horizon, policy, p, SEED)
        queued_ids = {o.transaction_id for o in outcomes}
        unqueued_fraud = [i for i in items if i.is_fraud and i.transaction_id not in queued_ids]
        summary = summarize(outcomes, by_id, window_start, horizon, unqueued_fraud, p)
        shift = policy.shift_hours_per_week(p)
        results.append(
            {
                "policy": asdict(policy),
                "shift_hours_per_week": shift,
                **summary,
                # Share of paid shift time spent reviewing (the rest is idle).
                "utilization": round(summary["analyst_hours"] / (shift * weeks), 3),
            }
        )

    report = {
        "model_version": purchases.attrs["model_version"],
        "alert_line": alert_line,
        "window": {
            "start": window_start.isoformat(),
            "end": horizon.isoformat(),
            "note": "Model test days plus live days. The model never trained on them.",
        },
        "score_check": score_check(purchases),
        "auto_approve": auto,
        "measured_policy_a_window": measured_in_window(purchases, window_start, horizon),
        "sql": sql,
        "policies": results,
    }
    if write:
        RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        RESULTS_PATH.write_text(json.dumps(report, indent=2, default=str) + "\n")
        if DOC_PATH.exists():
            DOC_PATH.write_text(fill_doc(DOC_PATH.read_text(), report))
    return report


# ---------- 5. report blocks ----------


def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def blocks(report: dict) -> dict[str, str]:
    """Markdown for each generated block in docs/dmaic.md."""
    sql = report["sql"]
    b = {}
    b["baseline"] = _table(
        ["Population", "Items", "Decided", "Pending", "Median h", "P90 h", "Max h", "Within 24h"],
        [
            [
                r["population"], r["items"], r["decided"], r["still_pending"], r["median_hours"],
                r["p90_hours"], r["max_hours"], f"{r['share_within_24h']:.0%}",
            ]
            for r in sql["01_baseline"]
        ],
    )  # fmt: skip
    w = sql["02_wait_parts"][0]
    load = sql["08_daily_load"][0]
    b["wait_parts"] = _table(
        ["Measure", "Value"],
        [
            ["Mean hours waiting for the 06:00 export", w["mean_export_wait_hours"]],
            ["Mean hours from export to decision", w["mean_analyst_wait_hours"]],
            ["Mean hours in total", w["mean_total_hours"]],
            ["Share of wait spent before the export", f"{w['export_share_of_wait']:.0%}"],
            ["Items added per day (mean)", load["mean_added_per_day"]],
            ["Items resolved per weekday (mean)", load["mean_resolved_per_weekday"]],
            ["Largest end of day backlog", int(load["max_backlog"])],
        ],
    )
    b["by_day"] = _table(
        ["Entry day (Eastern)", "Items", "Median h", "P90 h"],
        [[r["entry_day"], r["items"], r["median_hours"], r["p90_hours"]] for r in sql["03_by_entry_day"]],
    )  # fmt: skip
    b["by_hour"] = _table(
        ["Entry time (Eastern)", "Items", "Median h"],
        [[r["entry_hours_eastern"][3:], r["items"], r["median_hours"]] for r in sql["04_by_entry_hour"]],
    )  # fmt: skip
    b["rules"] = _table(
        ["Rule", "Items", "Fraud", "Precision", "Fraud $"],
        [
            [r["rule"], r["items"], r["fraud"], f"{r['precision']:.1%}", f"{r['fraud_amount']:,.0f}"]
            for r in sql["05_rule_precision"]
        ],
    )  # fmt: skip
    c = sql["06_fraud_coverage"][0]
    b["coverage"] = _table(
        ["Measure", "Value"],
        [
            ["Fraud purchases", c["fraud_purchases"]],
            ["Fraud the rules queue", c["fraud_queued"]],
            ["Fraud never queued", c["fraud_never_queued"]],
            ["Fraud $ never queued", f"{c['fraud_amount_never_queued']:,.0f} of {c['fraud_amount']:,.0f}"],
            ["Queue precision (share of queued items that are fraud)", f"{c['queue_precision']:.1%}"],
            ["Fraud dollar hours waiting", f"{c['fraud_dollar_hours']:,.0f}"],
        ],
    )  # fmt: skip
    b["score_bands"] = _table(
        ["Score band (live queue)", "Queued items", "Fraud", "Fraud rate"],
        [
            [r["score_band"][3:], r["queued_items"], r["fraud"], f"{r['fraud_rate']:.1%}"]
            for r in sql["07_live_score_bands"]
        ],
    )
    a = report["auto_approve"]
    b["auto_line"] = _table(
        ["Line", "Queue auto approved", "Queued fraud skipped", "Share of queued fraud"],
        [
            [r["line"], f"{r['auto_approved_share']:.1%}", r["fraud_skipped"], f"{r['fraud_skipped_share']:.1%}"]
            for r in a["table"]
        ],
    ) + (
        f"\n\nValidation days {a['window']}: {a['queued']} queued purchases, "
        f"{a['queued_fraud']} of them fraud. Chosen line: **{a['line']}** "
        f"(the highest that skips at most {a['max_fraud_skipped_share']:.0%} of queued fraud)."
    )  # fmt: skip
    rows = report["policies"]
    b["policies_speed"] = _table(
        [
            "Design", "Queued", "Auto approved", "People median h", "Fraud median h",
            "Fraud P90 h", "Fraud decided within 24h", "Pending at end",
        ],
        [
            [
                r["policy"]["name"], r["queued"], r["auto_approved"], r["people_median_hours"],
                r["fraud_median_hours"], r["fraud_p90_hours"],
                f"{r['fraud_share_within_24h']:.0%}", r["still_pending"],
            ]
            for r in rows
        ],
    )  # fmt: skip
    b["policies_effect"] = _table(
        [
            "Design", "Fraud caught", "Fraud missed", "Fraud $ caught", "Fraud dollar hours",
            "False flags", "Review hours", "Shift hours per week", "Utilization",
        ],
        [
            [
                r["policy"]["name"][:2].strip(". "), r["fraud_caught"], r["fraud_missed"],
                f"{r['fraud_dollar_share_caught']:.0%}", f"{r['fraud_dollar_hours']:,}",
                r["false_flags"], r["analyst_hours"], f"{r['shift_hours_per_week']:.0f}",
                f"{r['utilization']:.0%}",
            ]
            for r in rows
        ],
    )  # fmt: skip
    a, e, f = rows[0], rows[-2], rows[-1]

    def lower(new: dict) -> str:
        return f"{1 - new['people_median_hours'] / a['people_median_hours']:.0%}"

    b["headline"] = "\n".join(
        [
            f"- Median hours to decision for items people review: {a['people_median_hours']} "
            f"today, {e['people_median_hours']} with score based routing (E, {lower(e)} lower), "
            f"{f['people_median_hours']} with F ({lower(f)} lower). Target: 30% lower.",
            f"- Fraud median hours to decision: {a['fraud_median_hours']} today, "
            f"{f['fraud_median_hours']} with design F.",
            f"- Fraud P90 hours: {a['fraud_p90_hours']} today, {f['fraud_p90_hours']} with F.",
            f"- Fraud decided within 24 hours: {a['fraud_share_within_24h']:.0%} today, "
            f"{f['fraud_share_within_24h']:.0%} with F.",
            f"- Fraud caught: {a['fraud_caught']} today, {f['fraud_caught']} with F "
            f"(fraud missed {a['fraud_missed']} to {f['fraud_missed']}).",
            f"- Paid analyst shift hours per week: {a['shift_hours_per_week']:.0f} today, "
            f"{f['shift_hours_per_week']:.0f} with F.",
        ]
    )
    chart = sql["09_control_chart"]
    above = [r["entry_day"] for r in chart if r["above_upper_limit"]]
    b["control_chart"] = _table(
        ["Measure", "Value"],
        [
            ["Days charted", f"{len(chart)} ({chart[0]['entry_day']} to {chart[-1]['entry_day']})"],
            ["Center line, daily P90 hours", chart[0]["center"]],
            ["Upper control limit", chart[0]["upper_limit"]],
            ["Lower control limit", chart[0]["lower_limit"]],
            ["Days above the upper limit", len(above)],
        ],
    )
    m = report["measured_policy_a_window"]
    s = report["score_check"]
    w = report["window"]
    b["check"] = (
        f"Window: {w['start'][:10]} to {w['end'][:10]}. Recorded history for the same window: "
        f"{m['queued']} queued, median {m['median_hours']} h, P90 {m['p90_hours']} h. "
        f"Design A (the simulator replaying today's process) gives median "
        f"{report['policies'][0]['median_hours']} h and P90 {report['policies'][0]['p90_hours']} h. "
        f"Batch scores match the scorer service on {s['match_share']:.1%} of "
        f"{s['live_scored']} live purchases. Model {report['model_version']}, "
        f"alert line {report['alert_line']}."
    )
    return b


MARKER = re.compile(r"(<!-- dmaic:(\w+) -->\n)(.*?)(\n<!-- /dmaic:\2 -->)", re.DOTALL)


def fill_doc(text: str, report: dict) -> str:
    """Replace the text between each pair of markers with its generated block."""
    generated = blocks(report)

    def sub(m: re.Match) -> str:
        name = m.group(2)
        if name not in generated:
            raise KeyError(f"docs/dmaic.md has an unknown block: {name}")
        return m.group(1) + generated[name] + m.group(4)

    return MARKER.sub(sub, text)
