"""Build the weekly summary Excel workbook from the warehouse marts.

The workbook is for people who live in Excel: a program manager, a finance
partner, an ops lead. It has one Summary sheet of headline numbers and one
sheet per detail table. Summary numbers are Excel formulas that point at the
detail sheets, so a reader can click a cell and see where a number comes from.

Steps:
  1. fetch() reads seven days of data, ending at the newest transaction date
     (the "data clock", the same rule the program health models use).
  2. build() turns that data into a workbook. It is a pure function, so tests
     run it on fixture data without a database.
  3. main() saves the file, by default to docs/reports/weekly_summary.xlsx.

Usage (stack up, dbt built):  make excel-report
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "docs" / "reports" / "weekly_summary.xlsx"
DAYS = 7
TOP_MERCHANTS = 10

# Excel number formats
COUNT = "#,##0"
MONEY = '"$"#,##0.00'
PCT = "0.0%"
HOURS = "0.0"
DAY = "yyyy-mm-dd"

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FONT = Font(bold=True)


@dataclass
class WeekData:
    """Everything the workbook shows. Each list holds one dict per row."""

    week_start: date
    week_end: date
    generated_at: datetime
    daily: list[dict]
    categories: list[dict]
    merchants: list[dict]
    backlog: list[dict]
    resolution: list[dict]
    queue_age: list[dict]


# ---------- reading the warehouse ----------

# One row per day of the week, zero filled, so the Daily sheet always has 7 rows.
DAILY_SQL = """
WITH days AS (
    SELECT d::date AS date_day
    FROM generate_series(%(start)s::date, %(end)s::date, interval '1 day') AS d
), spend AS (
    SELECT date_day, sum(txn_count) AS txn_count, sum(purchase_count) AS purchase_count,
           sum(refund_count) AS refund_count, sum(gross_spend) AS gross_spend,
           sum(refund_amount) AS refund_amount, sum(net_spend) AS net_spend,
           sum(fraud_count) AS fraud_count
    FROM marts.mart_spend_by_category
    WHERE date_day BETWEEN %(start)s AND %(end)s
    GROUP BY date_day
)
SELECT days.date_day,
       coalesce(s.txn_count, 0) AS txn_count,
       coalesce(s.purchase_count, 0) AS purchase_count,
       coalesce(s.refund_count, 0) AS refund_count,
       coalesce(s.gross_spend, 0) AS gross_spend,
       coalesce(s.refund_amount, 0) AS refund_amount,
       coalesce(s.net_spend, 0) AS net_spend,
       coalesce(s.fraud_count, 0) AS fraud_count,
       coalesce(r.queued_count, 0) AS queued_count,
       coalesce(r.reviewed_count, 0) AS reviewed_count,
       coalesce(r.flagged_count, 0) AS flagged_count
FROM days
LEFT JOIN spend s ON s.date_day = days.date_day
LEFT JOIN marts.mart_fraud_review r ON r.date_day = days.date_day
ORDER BY days.date_day
"""

CATEGORY_SQL = """
SELECT category, sum(txn_count) AS txn_count, sum(net_spend) AS net_spend,
       sum(fraud_count) AS fraud_count, sum(fraud_amount) AS fraud_amount
FROM marts.mart_spend_by_category
WHERE date_day BETWEEN %(start)s AND %(end)s
GROUP BY category
ORDER BY net_spend DESC, category
"""

# Merchant names repeat across locations (one merchant_id per store), so group by name.
MERCHANT_SQL = """
SELECT m.merchant_name, m.merchant_category AS category,
       count(DISTINCT f.merchant_id) AS locations,
       count(*) AS txn_count, sum(f.signed_amount) AS net_spend,
       sum(CASE WHEN f.is_fraud THEN 1 ELSE 0 END) AS fraud_count
FROM marts.fct_transactions f
JOIN marts.dim_merchants m ON m.merchant_id = f.merchant_id
WHERE f.date_day BETWEEN %(start)s AND %(end)s
GROUP BY m.merchant_name, m.merchant_category
ORDER BY txn_count DESC, net_spend DESC, m.merchant_name
LIMIT %(top)s
"""

BACKLOG_SQL = """
SELECT date_day, added, resolved, backlog_end_of_day
FROM marts.ph_review_backlog_daily
WHERE date_day BETWEEN %(start)s AND %(end)s
ORDER BY date_day
"""

RESOLUTION_SQL = """
SELECT queued_date, reviewed_count, median_hours, p90_hours, within_24h_share
FROM marts.ph_review_resolution_daily
WHERE queued_date BETWEEN %(start)s AND %(end)s
ORDER BY queued_date
"""

QUEUE_AGE_SQL = """
SELECT age_bucket, open_items, open_amount, oldest_hours
FROM marts.ph_review_queue_age
ORDER BY bucket_order
"""


def dsn() -> str:
    """Connect as bi_reader: read only, marts only, no PII."""
    env = os.environ.get
    return (
        f"host={env('POSTGRES_HOST', 'localhost')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('WAREHOUSE_DB', 'spendguard_wh')} user=bi_reader "
        f"password={env('BI_READER_PASSWORD', '')}"
    )


def fetch(conninfo: str, week_end: date | None = None) -> WeekData:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(conninfo, row_factory=dict_row) as conn:
        if week_end is None:
            week_end = conn.execute(
                "SELECT max(date_day) AS d FROM marts.fct_transactions"
            ).fetchone()["d"]
        if week_end is None:
            raise SystemExit("the warehouse has no transactions yet; run make demo first")
        params = {
            "start": week_end - timedelta(days=DAYS - 1),
            "end": week_end,
            "top": TOP_MERCHANTS,
        }

        def rows(sql: str) -> list[dict]:
            return conn.execute(sql, params).fetchall()

        return WeekData(
            week_start=params["start"],
            week_end=week_end,
            generated_at=datetime.now().astimezone(),
            daily=rows(DAILY_SQL),
            categories=rows(CATEGORY_SQL),
            merchants=rows(MERCHANT_SQL),
            backlog=rows(BACKLOG_SQL),
            resolution=rows(RESOLUTION_SQL),
            queue_age=rows(QUEUE_AGE_SQL),
        )


# ---------- building the workbook ----------


@dataclass
class Column:
    header: str
    key: str | None  # dict key in the data row, or None for a formula column
    fmt: str | None = None
    width: int = 14
    formula: str | None = None  # uses {r} for the row number, e.g. "=IFERROR(H{r}/B{r},0)"


def straight_lines(chart: LineChart) -> None:
    """Draw straight segments between days. Smoothed curves invent values between points."""
    for series in chart.series:
        series.smooth = False


def write_table(ws: Worksheet, columns: list[Column], rows: list[dict], first_row: int = 1) -> int:
    """Write a header and data rows. Return the last data row number."""
    for c, col in enumerate(columns, start=1):
        cell = ws.cell(first_row, c, col.header)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = col.width
    r = first_row
    for r, row in enumerate(rows, start=first_row + 1):
        for c, col in enumerate(columns, start=1):
            value = col.formula.format(r=r) if col.formula else row[col.key]
            if isinstance(value, Decimal):
                value = float(value)  # Excel stores numbers as floats
            cell = ws.cell(r, c, value)
            if col.fmt:
                cell.number_format = col.fmt
    ws.freeze_panes = ws.cell(first_row + 1, 1)
    return r


def total_row(ws: Worksheet, row: int, first: int, last: int, sums: dict[int, str]) -> None:
    """Add a bold Total row. sums maps column number -> number format."""
    ws.cell(row, 1, "Total").font = TOTAL_FONT
    for c, fmt in sums.items():
        letter = get_column_letter(c)
        cell = ws.cell(row, c, f"=SUM({letter}{first}:{letter}{last})")
        cell.font, cell.number_format = TOTAL_FONT, fmt


def add_daily(wb: Workbook, data: WeekData) -> int:
    ws = wb.create_sheet("Daily")
    columns = [
        Column("Date", "date_day", DAY, 12),
        Column("Transactions", "txn_count", COUNT),
        Column("Purchases", "purchase_count", COUNT),
        Column("Refunds", "refund_count", COUNT),
        Column("Gross spend", "gross_spend", MONEY, 16),
        Column("Refund amount", "refund_amount", MONEY, 16),
        Column("Net spend", "net_spend", MONEY, 16),
        Column("Fraud txns", "fraud_count", COUNT),
        Column("Fraud rate", None, PCT, formula="=IFERROR(H{r}/B{r},0)"),
        Column("Queued for review", "queued_count", COUNT),
        Column("Reviewed", "reviewed_count", COUNT),
        Column("Flagged by analyst", "flagged_count", COUNT),
    ]
    last = write_table(ws, columns, data.daily)
    total_row(
        ws,
        last + 1,
        2,
        last,
        {
            2: COUNT,
            3: COUNT,
            4: COUNT,
            5: MONEY,
            6: MONEY,
            7: MONEY,
            8: COUNT,
            10: COUNT,
            11: COUNT,
            12: COUNT,
        },
    )
    ws.cell(last + 1, 9, f"=IFERROR(H{last + 1}/B{last + 1},0)").number_format = PCT
    ws.cell(last + 1, 9).font = TOTAL_FONT

    chart = LineChart()
    chart.title, chart.y_axis.title, chart.height, chart.width = (
        "Transactions per day",
        "Count",
        8,
        18,
    )
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=last), titles_from_data=True)
    chart.add_data(Reference(ws, min_col=8, min_row=1, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=last))
    chart.x_axis.number_format = "mmm d"
    straight_lines(chart)
    ws.add_chart(chart, f"A{last + 4}")
    return last


def add_categories(wb: Workbook, data: WeekData) -> int:
    ws = wb.create_sheet("Categories")
    last = max(len(data.categories) + 1, 2)
    columns = [
        Column("Category", "category", None, 18),
        Column("Transactions", "txn_count", COUNT),
        Column("Net spend", "net_spend", MONEY, 16),
        Column("Share of net spend", None, PCT, formula=f"=IFERROR(C{{r}}/SUM(C$2:C${last}),0)"),
        Column("Fraud txns", "fraud_count", COUNT),
        Column("Fraud amount", "fraud_amount", MONEY, 16),
        Column("Fraud rate", None, PCT, formula="=IFERROR(E{r}/B{r},0)"),
    ]
    last = write_table(ws, columns, data.categories)
    chart = BarChart()
    chart.type, chart.title, chart.height, chart.width = "bar", "Net spend by category", 9, 18
    chart.add_data(Reference(ws, min_col=3, min_row=1, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=last))
    chart.y_axis.number_format = '"$"#,##0'
    chart.x_axis.scaling.orientation = "maxMin"  # biggest category on top
    chart.legend = None
    ws.add_chart(chart, "I2")
    return last


def add_merchants(wb: Workbook, data: WeekData) -> int:
    ws = wb.create_sheet("Top merchants")
    columns = [
        Column("Merchant", "merchant_name", None, 24),
        Column("Category", "category", None, 16),
        Column("Locations", "locations", COUNT, 10),
        Column("Transactions", "txn_count", COUNT),
        Column("Net spend", "net_spend", MONEY, 16),
        Column("Fraud txns", "fraud_count", COUNT),
        Column("Fraud rate", None, PCT, formula="=IFERROR(F{r}/D{r},0)"),
    ]
    return write_table(ws, columns, data.merchants)


def add_review_queue(wb: Workbook, data: WeekData) -> dict[str, int]:
    """Program health: backlog trend, time to decision, and open queue age."""
    ws = wb.create_sheet("Review queue")
    ws.cell(1, 1, "Backlog trend").font = TOTAL_FONT
    backlog_last = write_table(
        ws,
        [
            Column("Date", "date_day", DAY, 12),
            Column("Added", "added", COUNT),
            Column("Resolved", "resolved", COUNT),
            Column("Backlog end of day", "backlog_end_of_day", COUNT),
            Column("Net change", None, COUNT, formula="=B{r}-C{r}"),
        ],
        data.backlog,
        first_row=2,
    )
    ws.freeze_panes = None

    res_title = backlog_last + 2
    ws.cell(res_title, 1, "Time to decision, by day queued").font = TOTAL_FONT
    res_first = res_title + 2
    res_last = write_table(
        ws,
        [
            Column("Queue day", "queued_date", DAY, 12),
            Column("Reviewed", "reviewed_count", COUNT),
            Column("Median hours", "median_hours", HOURS),
            Column("P90 hours", "p90_hours", HOURS),
            Column("Decided within 24h", "within_24h_share", PCT),
        ],
        data.resolution,
        first_row=res_title + 1,
    )

    age_title = res_last + 2
    ws.cell(age_title, 1, f"Open queue by age (as of {data.week_end:%Y-%m-%d})").font = TOTAL_FONT
    age_first = age_title + 2
    age_last = write_table(
        ws,
        [
            Column("Age", "age_bucket", None, 12),
            Column("Open items", "open_items", COUNT),
            Column("Open amount", "open_amount", MONEY, 16),
            Column("Oldest hours", "oldest_hours", HOURS),
        ],
        data.queue_age,
        first_row=age_title + 1,
    )
    ws.freeze_panes = None

    chart = LineChart()
    chart.title, chart.height, chart.width = "Review backlog", 8, 18
    chart.add_data(
        Reference(ws, min_col=2, max_col=4, min_row=2, max_row=backlog_last), titles_from_data=True
    )
    chart.set_categories(Reference(ws, min_col=1, min_row=3, max_row=backlog_last))
    chart.x_axis.number_format = "mmm d"
    straight_lines(chart)
    ws.add_chart(chart, "H2")
    return {
        "backlog_first": 3,
        "backlog_last": backlog_last,
        "res_first": res_first,
        "res_last": res_last,
        "age_first": age_first,
        "age_last": age_last,
    }


# Summary rows: (key, label, formula, number format, note). key None = section heading.
# Formulas name other metrics as {key}; add_summary() swaps in their cell address.
SUMMARY = [
    (None, "Spend", None, None, None),
    ("txns", "Transactions", "=SUM({d_B})", COUNT, "Purchases and refunds"),
    ("gross", "Gross spend", "=SUM({d_E})", MONEY, "Purchases only"),
    ("refunds", "Refunds", "=SUM({d_F})", MONEY, None),
    ("net", "Net spend", "={gross}-{refunds}", MONEY, "Gross spend minus refunds"),
    ("avg", "Average purchase", "=IFERROR({gross}/SUM({d_C}),0)", MONEY, "Gross spend / purchases"),
    ("busiest", "Busiest day", "=INDEX({d_A},MATCH(MAX({d_B}),{d_B},0))", DAY, "Most transactions"),
    ("top_cat", "Top category by net spend", "=INDEX({c_A},MATCH(MAX({c_C}),{c_C},0))", None, None),
    (None, "Fraud", None, None, None),
    ("fraud", "Fraud transactions", "=SUM({d_H})", COUNT, "Confirmed by fraud labels"),
    (
        "fraud_rate",
        "Fraud rate",
        "=IFERROR({fraud}/{txns},0)",
        PCT,
        "Fraud transactions / transactions",
    ),
    ("fraud_amt", "Fraud amount", "=SUM({c_F})", MONEY, None),
    (None, "Review queue", None, None, None),
    ("queued", "Queued for review", "=SUM({d_J})", COUNT, "Flagged by rules this week"),
    ("reviewed", "Reviewed", "=SUM({d_K})", COUNT, "Of the items queued this week"),
    ("flagged", "Flagged by analysts", "=SUM({d_L})", COUNT, None),
    (
        "backlog",
        "Backlog at end of week",
        "=IFERROR(INDEX({b_D},COUNT({b_D})),0)",
        COUNT,
        "Last day of the backlog trend",
    ),
    ("open", "Open items now", "=SUM({a_B})", COUNT, "Sum of the queue age table"),
    ("oldest", "Oldest open item, hours", "=MAX({a_D})", HOURS, None),
    (
        "within_24h",
        "Decided within 24h",
        "=IFERROR(SUMPRODUCT({r_B},{r_E})/SUM({r_B}),0)",
        PCT,
        "Weighted by items reviewed",
    ),
    ("worst_p90", "Worst day P90 hours", "=MAX({r_D})", HOURS, "Target is 24 hours"),
]
SUMMARY_FIRST_ROW = 5


def summary_cell(key: str) -> str:
    """Cell address of a Summary metric, such as summary_cell("net") -> "B9"."""
    keys = [row[0] for row in SUMMARY]
    return f"B{keys.index(key) + SUMMARY_FIRST_ROW}"


def column_ranges(prefix: str, sheet: str, first: int, last: int, letters: str) -> dict[str, str]:
    """{"d_B": "Daily!B2:B8", ...}: names for whole data columns of a detail table."""
    return {f"{prefix}_{c}": f"{sheet}!{c}{first}:{c}{last}" for c in letters}


def add_summary(
    ws: Worksheet, data: WeekData, daily_last: int, cat_last: int, q: dict[str, int]
) -> None:
    """Headline numbers. Every value is a formula over the detail sheets."""
    ws.title = "Summary"
    ws["A1"] = "SpendGuard weekly summary"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = (
        f"Week {data.week_start:%Y-%m-%d} to {data.week_end:%Y-%m-%d} (7 days ending at the newest transaction)"
    )
    ws["A3"] = (
        f"Generated {data.generated_at:%Y-%m-%d %H:%M %Z} from the warehouse marts. Synthetic data."
    )
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 34, 18
    ws.column_dimensions["C"].width = 40

    names = {key: summary_cell(key) for key, *_ in SUMMARY if key}
    names |= column_ranges("d", "Daily", 2, daily_last, "ABCEFHJKL")
    names |= column_ranges("c", "Categories", 2, cat_last, "ACF")
    rq = "'Review queue'"
    names |= column_ranges("b", rq, q["backlog_first"], q["backlog_last"], "D")
    names |= column_ranges("r", rq, q["res_first"], q["res_last"], "BDE")
    names |= column_ranges("a", rq, q["age_first"], q["age_last"], "BD")

    for row, (key, label, formula, fmt, note) in enumerate(SUMMARY, start=SUMMARY_FIRST_ROW):
        ws.cell(row, 1, label)
        if key is None:  # section heading
            ws.cell(row, 1).font = Font(bold=True, color="1F3A5F")
            continue
        cell = ws.cell(row, 2, formula.format(**names))
        if fmt:
            cell.number_format = fmt
        if note:
            ws.cell(row, 3, note).font = Font(italic=True, color="666666")


def build(data: WeekData) -> Workbook:
    wb = Workbook()
    summary = wb.active
    daily_last = add_daily(wb, data)
    cat_last = add_categories(wb, data)
    add_merchants(wb, data)
    queue_rows = add_review_queue(wb, data)
    add_summary(summary, data, daily_last, cat_last, queue_rows)
    for ws in wb.worksheets:  # print each sheet landscape, one page wide
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToHeight = 0
    # openpyxl writes formulas without results. This tells Excel to calculate on open.
    wb.calculation.fullCalcOnLoad = True
    return wb


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--week-end", type=date.fromisoformat, help="last day, YYYY-MM-DD (default: newest data)"
    )
    args = parser.parse_args(argv)
    data = fetch(dsn(), args.week_end)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    build(data).save(args.out)
    print(f"wrote {args.out} for {data.week_start} to {data.week_end}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
