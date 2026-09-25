# Airflow with the SpendGuard loader dependencies and dbt.
# Build context is pipelines/ (see docker-compose.yml), so this file can reach dbt/.
# dbt lives in its own virtualenv because its dependencies conflict with Airflow's.
FROM apache/airflow:2.10.3-python3.12

USER airflow
RUN pip install --no-cache-dir "psycopg[binary]==3.2.3" "pytest==8.3.3"

COPY --chown=airflow:root dbt/requirements.txt /tmp/dbt-requirements.txt
USER root
# Owned by airflow so tasks can write here. A new Docker volume copies this ownership.
RUN mkdir -p /opt/dbt-venv /opt/airflow/exports && chown airflow:root /opt/dbt-venv /opt/airflow/exports
USER airflow
RUN python -m venv /opt/dbt-venv \
    && /opt/dbt-venv/bin/pip install --no-cache-dir -r /tmp/dbt-requirements.txt
