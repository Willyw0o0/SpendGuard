"""DAG integrity tests. Run inside the Airflow container:
    make test-dags
They check that every DAG imports cleanly and is wired the way the design says.
"""

from pathlib import Path

import pytest

# Airflow is only installed in the Airflow image. Elsewhere these tests skip.
airflow_models = pytest.importorskip("airflow.models")
DagBag = airflow_models.DagBag

DAGS_DIR = Path(__file__).resolve().parents[1] / "dags"


@pytest.fixture(scope="module")
def dagbag():
    return DagBag(dag_folder=str(DAGS_DIR), include_examples=False)


def test_no_import_errors(dagbag):
    assert dagbag.import_errors == {}


def test_expected_dags(dagbag):
    assert set(dagbag.dag_ids) == {
        "spendguard_ingest",
        "spendguard_transform",
        "spendguard_publish",
    }


def test_every_task_retries_and_alerts(dagbag):
    for dag in dagbag.dags.values():
        for task in dag.tasks:
            if task.task_id == "dbt_docs_generate":
                assert task.retries == 0
                continue
            if task.task_type == "EmptyOperator":
                continue
            assert task.retries >= 3, f"{dag.dag_id}.{task.task_id}"
            assert task.on_failure_callback is not None, f"{dag.dag_id}.{task.task_id}"


def test_ingest_loads_tables_in_parallel(dagbag):
    dag = dagbag.dags["spendguard_ingest"]
    loads = [t for t in dag.tasks if t.task_id.startswith("load_")]
    assert len(loads) == 5
    for t in loads:
        # Parallel: each load depends only on start, and feeds raw_updated.
        assert t.upstream_task_ids == {"start"}
        assert t.downstream_task_ids == {"raw_updated"}
    assert dag.max_active_runs == 1


def test_transform_tests_staging_before_building_marts(dagbag):
    dag = dagbag.dags["spendguard_transform"]
    assert "dbt_test_staging" in dag.get_task("dbt_run_marts").upstream_task_ids
    assert dag.get_task("dbt_test_marts").outlets  # emits the MARTS dataset


def test_dags_are_chained_by_datasets(dagbag):
    ingest_out = dagbag.dags["spendguard_ingest"].get_task("raw_updated").outlets[0]
    transform = dagbag.dags["spendguard_transform"]
    publish = dagbag.dags["spendguard_publish"]
    marts_out = transform.get_task("dbt_test_marts").outlets[0]
    assert ingest_out in transform.timetable.dataset_condition.objects
    assert marts_out in publish.timetable.dataset_condition.objects
