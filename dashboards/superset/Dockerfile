# Superset plus the Postgres driver. The official image ships without one.
FROM apache/superset:4.1.1
USER root
RUN pip install --no-cache-dir psycopg2-binary==2.9.10
USER superset
