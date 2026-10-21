"""Tests for the weekly Excel workbook.

Most tests build the workbook from fixture data, so they need no database.
One test recalculates the formulas in LibreOffice (skipped if it is not
installed) and one reads the real warehouse (db marker).
"""

import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart
from weekly_report import SUMMARY, WeekData, build, dsn, fetch, summary_cell

ROOT = Path(__file__).resolve().parents[3]
END = date(2026, 11, 3)
START = END - timedelta(days=6)


def day(i: int) -> date:
    return START + timedelta(days=i)


@pytest.fixture
def data() -> WeekData:
    daily = []
    for i in range(7):
        n = 100 + 10 * i
        daily.append(
            {
                "date_day": day(i),
                "txn_count": n,
                "purchase_count": n - 1,
                "refund_count": 1,
                "gross_spend": Decimal("1000.00") + i,
                "refund_amount": Decimal("10.00"),
                "net_spend": Decimal("990.00") + i,
                "fraud_count": i,
                "queued_count": 5,
                "reviewed_count": 4,
                "flagged_count": 1,
            }
        )
    categories = [
        {"category": "travel", "txn_count": 400, "net_spend": Decimal("5000.00"),
         "fraud_count": 2, "fraud_amount": Decimal("300.00")},
        {"category": "grocery", "txn_count": 510, "net_spend": Decimal("1951.00"),
         "fraud_count": 19, "fraud_amount": Decimal("150.50")},
    ]  # fmt: skip
    merchants = [
        {"merchant_name": f"Shop {i}", "category": "grocery", "locations": 2,
         "txn_count": 50 - i, "net_spend": Decimal("100.00"), "fraud_count": i}
        for i in range(10)
    ]  # fmt: skip
    backlog = [
        {"date_day": day(i), "added": 5, "resolved": 4, "backlog_end_of_day": Decimal(i + 1)}
        for i in range(7)
    ]
    resolution = [
        {"queued_date": day(0), "reviewed_count": 10, "median_hours": Decimal("20.0"),
         "p90_hours": Decimal("30.0"), "within_24h_share": Decimal("0.5")},
        {"queued_date": day(1), "reviewed_count": 30, "median_hours": Decimal("10.0"),
         "p90_hours": Decimal("12.0"), "within_24h_share": Decimal("1.0")},
    ]  # fmt: skip
    queue_age = [
        {
            "age_bucket": "00-04h",
            "open_items": 3,
            "open_amount": Decimal("120.00"),
            "oldest_hours": 3.5,
        },
        {
            "age_bucket": "04-24h",
            "open_items": 4,
            "open_amount": Decimal("80.00"),
            "oldest_hours": 20.0,
        },
        {"age_bucket": "1-3d", "open_items": 0, "open_amount": Decimal("0"), "oldest_hours": None},
        {"age_bucket": "3d+", "open_items": 0, "open_amount": Decimal("0"), "oldest_hours": None},
    ]
    return WeekData(START, END, datetime(2026, 11, 4, 8, 0), daily, categories, merchants,
                    backlog, resolution, queue_age)  # fmt: skip


@pytest.fixture
def saved(data, tmp_path) -> Path:
    path = tmp_path / "weekly.xlsx"
    build(data).save(path)
    return path


def test_sheets_in_reading_order(saved):
    wb = load_workbook(saved)
    assert wb.sheetnames == ["Summary", "Daily", "Categories", "Top merchants", "Review queue"]
    assert wb.active.title == "Summary"


def test_summary_metrics_are_formulas_over_the_detail_sheets(saved):
    ws = load_workbook(saved)["Summary"]
    assert ws[summary_cell("txns")].value == "=SUM(Daily!B2:B8)"
    assert ws[summary_cell("net")].value == f"={summary_cell('gross')}-{summary_cell('refunds')}"
    assert ws[summary_cell("fraud_rate")].value == (
        f"=IFERROR({summary_cell('fraud')}/{summary_cell('txns')},0)"
    )
    assert ws[summary_cell("fraud_amt")].value == "=SUM(Categories!F2:F3)"
    assert ws[summary_cell("within_24h")].value == (
        "=IFERROR(SUMPRODUCT('Review queue'!B13:B14,'Review queue'!E13:E14)"
        "/SUM('Review queue'!B13:B14),0)"
    )
    for key, label, *_ in SUMMARY:
        if key:
            cell = ws[summary_cell(key)]
            assert ws.cell(cell.row, 1).value == label
            assert str(cell.value).startswith("="), label


def test_summary_ranges_point_at_data_rows(saved):
    """Each range in a Summary formula starts below a header and ends on a filled row."""
    wb = load_workbook(saved)
    ref = re.compile(r"(?:'([^']+)'|(\w+))!([A-Z])(\d+):([A-Z])(\d+)")
    for row in wb["Summary"].iter_rows(min_col=2, max_col=2):
        for quoted, plain, col, first, _, last in ref.findall(str(row[0].value or "")):
            ws = wb[quoted or plain]
            header = ws[f"{col}{int(first) - 1}"]
            assert header.fill.fgColor.rgb.endswith("1F3A5F"), f"{ws.title}!{col}{first}"
            assert ws[f"A{last}"].value is not None
            assert ws[f"A{int(last) + 1}"].value in (None, "Total")


def test_daily_sheet_has_row_formulas_and_totals(saved):
    ws = load_workbook(saved)["Daily"]
    assert [ws.cell(r, 1).value.date() for r in range(2, 9)] == [day(i) for i in range(7)]
    assert ws["I2"].value == "=IFERROR(H2/B2,0)"
    assert ws["A9"].value == "Total"
    assert ws["B9"].value == "=SUM(B2:B8)"
    assert ws["G9"].value == "=SUM(G2:G8)"
    assert ws["E2"].number_format == '"$"#,##0.00'
    assert ws["I2"].number_format == "0.0%"


def test_decimals_are_written_as_numbers(saved):
    ws = load_workbook(saved)["Daily"]
    assert ws["E2"].value == 1000
    assert ws["E2"].data_type == "n"  # a number cell, not text


def test_categories_share_formula_covers_all_rows(saved):
    ws = load_workbook(saved)["Categories"]
    assert ws["D2"].value == "=IFERROR(C2/SUM(C$2:C$3),0)"
    assert ws["G3"].value == "=IFERROR(E3/B3,0)"
    merchants = load_workbook(saved)["Top merchants"]
    assert merchants["G2"].value == "=IFERROR(F2/D2,0)"
    assert merchants.max_row == 11  # header plus top 10


def test_charts(data):
    wb = build(data)
    charts = {ws.title: ws._charts for ws in wb.worksheets}
    assert [type(c) for c in charts["Daily"]] == [LineChart]
    assert [type(c) for c in charts["Categories"]] == [BarChart]
    assert [type(c) for c in charts["Review queue"]] == [LineChart]
    daily = charts["Daily"][0]
    assert [s.val.numRef.f for s in daily.series] == ["'Daily'!$B$2:$B$8", "'Daily'!$H$2:$H$8"]
    assert all(s.smooth is False for s in daily.series)
    backlog = charts["Review queue"][0]
    assert len(backlog.series) == 3  # added, resolved, backlog


def test_excel_recalculates_on_open(data):
    assert build(data).calculation.fullCalcOnLoad is True


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice not installed")
def test_formulas_evaluate_to_the_expected_numbers(saved, tmp_path):
    """Let LibreOffice calculate the workbook, then read the cached results."""
    out = tmp_path / "calc"
    subprocess.run(
        ["soffice", "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(out), str(saved)],
        check=True, capture_output=True, timeout=120,
        env={**os.environ, "HOME": str(tmp_path)},  # private LibreOffice profile
    )  # fmt: skip
    ws = load_workbook(out / saved.name, data_only=True)["Summary"]
    value = lambda key: ws[summary_cell(key)].value  # noqa: E731

    assert value("txns") == sum(100 + 10 * i for i in range(7))  # 910
    assert value("net") == pytest.approx(7000 + 21 - 70)
    assert value("fraud_rate") == pytest.approx(21 / 910)
    assert value("busiest").date() == day(6)
    assert value("top_cat") == "travel"
    assert value("backlog") == 7
    assert value("open") == 7
    assert value("oldest") == 20.0
    assert value("within_24h") == pytest.approx((10 * 0.5 + 30 * 1.0) / 40)
    assert value("worst_p90") == 30.0
    for row in ws.iter_rows(min_col=2, max_col=2, values_only=True):
        assert not str(row[0]).startswith("#"), row  # no #REF!, #NAME?, #DIV/0!


@pytest.mark.db
def test_real_warehouse_week(tmp_path):
    for line in (ROOT / ".env.example").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key, value)
    try:
        week = fetch(dsn())
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"warehouse not reachable or not built: {e}")
    assert len(week.daily) == 7
    assert week.daily[-1]["date_day"] == week.week_end
    assert sum(d["txn_count"] for d in week.daily) > 0
    assert len(week.merchants) <= 10
    build(week).save(tmp_path / "weekly.xlsx")
