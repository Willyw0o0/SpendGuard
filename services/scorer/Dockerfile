# Fraud scoring service. Built from the repo root (see docker-compose.yml)
# because it needs three folders: this service, the shared feature code in
# ml/spendguard_ml, and the trained model file from ml/models.
FROM python:3.12-slim

WORKDIR /app
COPY services/scorer/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ml/spendguard_ml ./spendguard_ml
COPY ml/models/fraud_model.joblib ./models/fraud_model.joblib
COPY services/scorer/gunicorn.conf.py ./
COPY services/scorer/spendguard_scorer ./spendguard_scorer

RUN useradd --create-home app
USER app

ENV MODEL_PATH=/app/models/fraud_model.joblib
EXPOSE 8100
CMD ["gunicorn", "--config", "gunicorn.conf.py", "spendguard_scorer:create_app()"]
