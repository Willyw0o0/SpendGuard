"""Glue job logic test. Needs pyspark, which is large, so it skips when missing.
Install with: pip install pyspark==3.5.3 (and Java 17)."""

import pytest

pyspark = pytest.importorskip("pyspark")

from glue.dedupe_raw_job import latest_per_key  # noqa: E402


def test_latest_version_wins():
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.master("local[1]").appName("test").getOrCreate()
    df = spark.createDataFrame(
        [
            ("a", "2026-11-01T10:00:00", "none"),
            ("a", "2026-11-01T11:00:00", "flagged"),
            ("b", "2026-11-01T09:00:00", "none"),
        ],
        ["transaction_id", "updated_at", "review_status"],
    )
    rows = {
        r.transaction_id: r.review_status for r in latest_per_key(df, "transaction_id").collect()
    }
    assert rows == {"a": "flagged", "b": "none"}
