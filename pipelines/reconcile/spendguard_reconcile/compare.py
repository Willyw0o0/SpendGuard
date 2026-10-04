"""Compare two query results: the legacy query and its dbt rewrite.

This module has no database code. It takes rows as lists of dicts, so the
comparison logic is easy to unit test.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

Row = dict[str, Any]

MAX_SAMPLES = 5  # how many example mismatches to keep per check


@dataclass
class Check:
    """One legacy query and the dbt model that replaces it (from checks.yaml)."""

    name: str
    model: str
    key: list[str]
    measures: list[str]
    totals: list[str] = field(default_factory=list)
    known_difference: str | None = None
    # Totals that the known difference is allowed to change. Any other total
    # that differs is unexpected, even when the check has an explanation.
    totals_may_differ: list[str] = field(default_factory=list)


@dataclass
class Result:
    check: Check
    legacy_rows: int
    new_rows: int
    totals: dict[str, tuple[Decimal, Decimal]]  # column -> (legacy, new)
    total_mismatches: list[str]  # columns whose totals differ
    only_in_legacy: list[str]
    only_in_new: list[str]
    duplicate_keys_legacy: list[str]
    duplicate_keys_new: list[str]
    mismatched_keys: int  # keys present on both sides with a different measure
    samples: list[str]  # human readable examples

    @property
    def has_differences(self) -> bool:
        return bool(
            self.legacy_rows != self.new_rows
            or self.total_mismatches
            or self.only_in_legacy
            or self.only_in_new
            or self.duplicate_keys_legacy
            or self.duplicate_keys_new
            or self.mismatched_keys
        )

    @property
    def status(self) -> str:
        """match, explained, or unexpected. Only unexpected fails the run."""
        if not self.has_differences:
            return "match"
        if not self.check.known_difference:
            return "unexpected"
        if set(self.total_mismatches) - set(self.check.totals_may_differ):
            return "unexpected"
        return "explained"


def key_of(row: Row, key: list[str]) -> str:
    """Turn the key columns into one string, so dates and UUIDs compare the same way."""
    return "|".join(str(row[k]) for k in key)


def values_equal(a: Any, b: Any, tolerance: Decimal) -> bool:
    """Numbers match within the tolerance. Anything else must be equal."""
    if a is None or b is None:
        return a is b
    if isinstance(a, int | float | Decimal) and isinstance(b, int | float | Decimal):
        # bool is an int in Python, but True vs 1 is not a meaningful match here.
        if isinstance(a, bool) or isinstance(b, bool):
            return type(a) is type(b) and a == b
        return abs(Decimal(str(a)) - Decimal(str(b))) <= tolerance
    return a == b


def total(rows: list[Row], column: str) -> Decimal:
    return sum((Decimal(str(r[column])) for r in rows if r[column] is not None), Decimal(0))


def compare(check: Check, legacy: list[Row], new: list[Row], tolerance: Decimal) -> Result:
    """Compare row counts, column totals, keys, and each measure per key."""
    totals = {c: (total(legacy, c), total(new, c)) for c in check.totals}
    total_mismatches = [c for c, (a, b) in totals.items() if not values_equal(a, b, tolerance)]

    legacy_counts = Counter(key_of(r, check.key) for r in legacy)
    new_counts = Counter(key_of(r, check.key) for r in new)
    dup_legacy = sorted(k for k, n in legacy_counts.items() if n > 1)
    dup_new = sorted(k for k, n in new_counts.items() if n > 1)

    only_legacy = sorted(set(legacy_counts) - set(new_counts))
    only_new = sorted(set(new_counts) - set(legacy_counts))

    # Row by row comparison only makes sense for keys that are unique on both sides.
    legacy_by_key = {
        key_of(r, check.key): r for r in legacy if legacy_counts[key_of(r, check.key)] == 1
    }
    new_by_key = {key_of(r, check.key): r for r in new if new_counts[key_of(r, check.key)] == 1}

    samples: list[str] = []
    mismatched = 0
    for k in sorted(set(legacy_by_key) & set(new_by_key)):
        diffs = [
            f"{m}: legacy={legacy_by_key[k][m]} new={new_by_key[k][m]}"
            for m in check.measures
            if not values_equal(legacy_by_key[k][m], new_by_key[k][m], tolerance)
        ]
        if diffs:
            mismatched += 1
            if len(samples) < MAX_SAMPLES:
                samples.append(f"{k}: " + ", ".join(diffs))

    for k in only_legacy[:MAX_SAMPLES]:
        if len(samples) < MAX_SAMPLES * 2:
            samples.append(f"{k}: only in legacy")
    for k in only_new[:MAX_SAMPLES]:
        if len(samples) < MAX_SAMPLES * 2:
            samples.append(f"{k}: only in new")

    return Result(
        check=check,
        legacy_rows=len(legacy),
        new_rows=len(new),
        totals=totals,
        total_mismatches=total_mismatches,
        only_in_legacy=only_legacy,
        only_in_new=only_new,
        duplicate_keys_legacy=dup_legacy,
        duplicate_keys_new=dup_new,
        mismatched_keys=mismatched,
        samples=samples,
    )
