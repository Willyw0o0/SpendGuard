"""Ingest: copy changed rows from the app database into the warehouse raw schema.

Runs every 15 minutes (the freshness target in docs/requirements.md, NFR-1).
Each table loads in its own task, in parallel. The loader is incremental and
idempotent, so retries and reruns are always safe.
When every table succeeds, the RAW_DATA dataset is updated, which triggers
the transform DAG.
"""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.empty import EmptyOperator
from airflow.operators.python import PythonOperator
from sg_pipeline.alerts import on_failure
from sg_pipeline.datasets import RAW_DATA
from sg_pipeline.settings import DEFAULT_ARGS, LOAD_TABLES


def load_one_table(table: str) -> dict:
    # Imported inside the task so the scheduler can parse this file quickly.
    from spendguard_loader.loader import run

    [result] = run([table])
    return result.as_dict()  # shows up in XCom for debugging


with DAG(
    dag_id="spendguard_ingest",
    description="Incremental load: app database -> warehouse raw schema",
    start_date=datetime(2026, 11, 1),
    schedule="*/15 * * * *",
    catchup=False,
    max_active_runs=1,  # never let two loads of the same table overlap
    default_args={**DEFAULT_ARGS, "on_failure_callback": on_failure},
    tags=["spendguard", "ingest"],
) as dag:
    start = EmptyOperator(task_id="start")
    raw_updated = EmptyOperator(task_id="raw_updated", outlets=[RAW_DATA])

    for table in LOAD_TABLES:
        load = PythonOperator(
            task_id=f"load_{table}",
            python_callable=load_one_table,
            op_kwargs={"table": table},
        )
        start >> load >> raw_updated
