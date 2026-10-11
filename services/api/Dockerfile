# One image runs three roles, chosen by the Compose command:
#   migrate   python -m spendguard_api.migrate
#   api       gunicorn (default)
#   consumer  python -m spendguard_api.consumer
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gunicorn.conf.py ./
COPY spendguard_api ./spendguard_api

RUN useradd --create-home app
USER app

EXPOSE 8000
# Workers, JSON logging, and Prometheus multiprocess setup are in gunicorn.conf.py.
CMD ["gunicorn", "--config", "gunicorn.conf.py", "spendguard_api:create_app()"]
