"""Unit tests for the comparison logic. No database needed."""

from datetime import date
from decimal import Decimal

import pytest
from spendguard_reconcile.compare import Check, compare, values_equal
from spendguard_reconcile.report import to_json, to_markdown
from spendguard_reconcile.runner import LEGACY_DIR, load_checks

TOL = Decimal("0.01")


def check(**overrides) -> Check:
    base = dict(
        name="q_test",
        model="reports.rpt_test",
        key=["category"],
        measures=["txn_count", "amount"],
        totals=["txn_count", "amount"],
    )
    return Check(**{**base, **overrides})


ROWS = [
    {"category": "grocery", "txn_count": 3, "amount": Decimal("30.00")},
    {"category": "travel", "txn_count": 1, "amount": Decimal("500.00")},
]


def test_identical_outputs_match():
    r = compare(check(), ROWS, [dict(row) for row in ROWS], TOL)
    assert r.status == "match"
    assert not r.has_differences


def test_row_order_does_not_matter():
    r = compare(check(), ROWS, list(reversed(ROWS)), TOL)
    assert r.status == "match"


def test_rounding_inside_tolerance_matches():
    new = [dict(ROWS[0], amount=Decimal("30.004")), ROWS[1]]
    assert compare(check(), ROWS, new, TOL).status == "match"


def test_value_difference_without_explanation_is_unexpected():
    new = [dict(ROWS[0], amount=Decimal("31.00")), ROWS[1]]
    r = compare(check(), ROWS, new, TOL)
    assert r.status == "unexpected"
    assert r.mismatched_keys == 1
    assert r.total_mismatches == ["amount"]
    assert "grocery" in r.samples[0]


def test_missing_and_extra_keys_are_reported():
    new = [ROWS[0], {"category": "crypto", "txn_count": 1, "amount": Decimal("500.00")}]
    r = compare(check(), ROWS, new, TOL)
    assert r.only_in_legacy == ["travel"]
    assert r.only_in_new == ["crypto"]
    assert r.status == "unexpected"


def test_duplicate_keys_are_reported_and_skipped_row_by_row():
    new = ROWS + [dict(ROWS[0])]
    r = compare(check(totals=[]), ROWS, new, TOL)
    assert r.duplicate_keys_new == ["grocery"]
    assert r.mismatched_keys == 0  # duplicates are not compared row by row
    assert r.new_rows == 3


def test_known_difference_is_explained():
    new = [dict(ROWS[0], txn_count=2), ROWS[1]]
    r = compare(check(totals=[], known_difference="legacy counts twice"), ROWS, new, TOL)
    assert r.status == "explained"


def test_known_difference_still_fails_when_an_unlisted_total_changes():
    # q01 style: the explanation allows daily rows to move, not the total to change.
    new = [dict(ROWS[0], amount=Decimal("99.00")), ROWS[1]]
    r = compare(check(known_difference="timezone"), ROWS, new, TOL)
    assert r.status == "unexpected"


def test_listed_total_may_differ():
    new = [dict(ROWS[0], amount=Decimal("99.00")), ROWS[1]]
    r = compare(check(known_difference="refunds", totals_may_differ=["amount"]), ROWS, new, TOL)
    assert r.status == "explained"


def test_keys_compare_as_text_across_types():
    legacy = [{"date_day": date(2026, 11, 1), "n": 1}]
    new = [{"date_day": "2026-11-01", "n": 1}]
    r = compare(check(key=["date_day"], measures=["n"], totals=["n"]), legacy, new, TOL)
    assert r.status == "match"


@pytest.mark.parametrize(
    ("a", "b", "equal"),
    [
        (0, Decimal("0.0000"), True),
        (0, Decimal("0.0579"), False),  # the q05 integer division bug
        (None, None, True),
        (None, 0, False),
        ("x", "x", True),
        (True, 1, False),
    ],
)
def test_values_equal(a, b, equal):
    assert values_equal(a, b, TOL) is equal


def test_reports_render():
    r = compare(check(known_difference="x"), ROWS, ROWS[:1], TOL)
    from datetime import UTC, datetime

    snap = {"app_txns": 4, "wh_txns": 4}
    md = to_markdown([r], datetime(2026, 12, 1, tzinfo=UTC), snap)
    assert "| q_test | 2 | 1 | 1 | 0 | 0 |" in md
    assert '"status": "unexpected"' in to_json([r], datetime(2026, 12, 1, tzinfo=UTC), snap)


def test_checks_file_covers_every_legacy_query():
    checks, tol = load_checks()
    assert tol == Decimal("0.01")
    legacy = sorted(p.stem for p in LEGACY_DIR.glob("q*.sql"))
    assert sorted(c.name for c in checks) == legacy
    assert len(legacy) == 10
    # The four seeded legacy bugs are the only documented differences.
    explained = {c.name for c in checks if c.known_difference}
    assert explained == {
        "q01_daily_volume",
        "q02_spend_by_category",
        "q03_top_merchants",
        "q05_fraud_rate_by_category",
    }


def test_bad_model_name_is_refused(tmp_path):
    bad = tmp_path / "checks.yaml"
    bad.write_text(
        "checks:\n  - {name: q, model: 'reports.x; drop table y', key: [a], measures: [a]}\n"
    )
    with pytest.raises(ValueError, match="bad model name"):
        load_checks(bad)
