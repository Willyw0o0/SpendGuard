"""AWS Glue (PySpark) job: turn the append-only raw zone into a clean curated zone.

The Lambda may write the same row more than once (retries) and writes every
new version of a changed row. This job keeps only the newest version of each
primary key and writes Parquet, which Snowflake or Athena read efficiently.

Glue arguments: --BUCKET my-bucket --TABLES '["users", "transactions"]'
"""

from __future__ import annotations

import json
import sys

# Primary keys per table. Mirrors pipelines/loader/spendguard_loader/tables.py.
PRIMARY_KEYS = {
    "users": "user_id",
    "cards": "card_id",
    "merchants": "merchant_id",
    "transactions": "transaction_id",
    "fraud_labels": "transaction_id",
}


def latest_per_key(df, key: str, version_col: str = "updated_at"):
    """Keep one row per key: the one with the newest version_col.

    row_number() over (partition by key order by version desc) numbers each
    key's versions from newest (1) to oldest. Keeping row 1 drops the rest.
    """
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    w = Window.partitionBy(key).orderBy(F.col(version_col).desc())
    return df.withColumn("_rn", F.row_number().over(w)).filter(F.col("_rn") == 1).drop("_rn")


def main(argv: list[str]) -> None:  # pragma: no cover (runs inside AWS Glue)
    from awsglue.context import GlueContext
    from awsglue.utils import getResolvedOptions
    from pyspark.context import SparkContext

    args = getResolvedOptions(argv, ["BUCKET", "TABLES"])
    spark = GlueContext(SparkContext.getOrCreate()).spark_session
    bucket = args["BUCKET"]
    for table in json.loads(args["TABLES"]):
        raw = spark.read.json(f"s3://{bucket}/raw/{table}/")
        curated = latest_per_key(raw, PRIMARY_KEYS[table])
        curated.write.mode("overwrite").parquet(f"s3://{bucket}/curated/{table}/")


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv)
