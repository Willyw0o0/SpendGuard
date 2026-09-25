"""Airflow Datasets connect the DAGs: when ingest updates raw data, transform
runs. When transform updates the marts, publish runs. No fixed clock times
between them, so nothing runs on stale inputs.

The URIs are labels, not connection strings. A custom "spendguard://" scheme
keeps Airflow from validating them as real Postgres URIs."""

from airflow.datasets import Dataset

RAW_DATA = Dataset("spendguard://warehouse/raw")
MARTS = Dataset("spendguard://warehouse/marts")
