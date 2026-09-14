# One image runs three roles, chosen by the Compose command:
#   migrate   python -m spendguard_api.migrate
#   api       gunicorn (default)
#   consumer  python -m spendguard_api.consumer
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY spendguard_api ./spendguard_api

RUN useradd --create-home app
USER app

EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--access-logfile", "-", "spendguard_api:create_app()"]
