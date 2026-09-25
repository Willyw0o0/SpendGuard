"""Publish: export tested marts for downstream consumers.

Triggered by the MARTS dataset, so it only runs after dbt tests pass.
Each mart exports in parallel. An empty mart fails its task (quality gate),
which fires the failure alert instead of publishing a blank file.
"""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator
from sg_pipeline.alerts import on_failure
from sg_pipeline.datasets import MARTS
from sg_pipeline.publish import export_mart
from sg_pipeline.settings import DEFAULT_ARGS, PUBLISH_MARTS

with DAG(
    dag_id="spendguard_publish",
    description="Quality gate and CSV export of marts",
    start_date=datetime(2026, 11, 1),
    schedule=[MARTS],
    catchup=False,
    max_active_runs=1,
    default_args={**DEFAULT_ARGS, "on_failure_callback": on_failure},
    tags=["spendguard", "publish"],
) as dag:
    for mart in PUBLISH_MARTS:
        PythonOperator(
            task_id=f"export_{mart}",
            python_callable=export_mart,
            op_kwargs={"mart": mart, "run_date": "{{ ds }}"},
        )
