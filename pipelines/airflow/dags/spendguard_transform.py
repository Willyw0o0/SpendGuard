"""Transform: run and test dbt models whenever new raw data lands.

Order matters for quality: staging models are tested before marts are built
on top of them. A failing staging test stops bad data from reaching the marts.
Docs generate alongside the mart tests to keep lineage current.
"""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.bash import BashOperator
from sg_pipeline.alerts import on_failure
from sg_pipeline.datasets import MARTS, RAW_DATA
from sg_pipeline.settings import DEFAULT_ARGS, dbt_command

with DAG(
    dag_id="spendguard_transform",
    description="dbt: staging -> tests -> marts -> tests -> docs",
    start_date=datetime(2026, 11, 1),
    schedule=[RAW_DATA],  # data aware: runs after each successful ingest
    catchup=False,
    max_active_runs=1,
    default_args={**DEFAULT_ARGS, "on_failure_callback": on_failure},
    tags=["spendguard", "dbt"],
) as dag:
    source_freshness = BashOperator(
        task_id="dbt_source_freshness",
        bash_command=dbt_command("source freshness"),
    )
    run_staging = BashOperator(
        task_id="dbt_run_staging",
        bash_command=dbt_command("run --select staging intermediate"),
    )
    test_staging = BashOperator(
        task_id="dbt_test_staging",
        bash_command=dbt_command("test --select staging intermediate"),
    )
    run_marts = BashOperator(
        task_id="dbt_run_marts",
        bash_command=dbt_command("run --select marts"),
    )
    test_marts = BashOperator(
        task_id="dbt_test_marts",
        bash_command=dbt_command("test --select marts"),
        outlets=[MARTS],
    )
    docs = BashOperator(
        task_id="dbt_docs_generate",
        bash_command=dbt_command("docs generate"),
        retries=0,  # docs are nice to have, not worth retrying
    )

    source_freshness >> run_staging >> test_staging >> run_marts >> [test_marts, docs]
